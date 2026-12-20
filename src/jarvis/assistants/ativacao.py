"""Palavra de ativacao: o Jarvis so manda audio ao Google depois de ouvir "Hey Jarvis".

Com a opcao ligada, o microfone continua aberto, mas o audio fica NO PC: um detector local
(openWakeWord, roda na CPU, sem internet) escuta a palavra. Ate ela aparecer, nada vai para o
Google (nem silencio). Ouvindo a palavra:

- manda tambem os ultimos ``PRE_S`` segundos guardados ("Hey Jarvis, que horas sao" de uma
  vez so funciona: a frase chega inteira);
- abre a "janela de conversa": enquanto o senhor fala, o Jarvis responde ou uma acao roda, ela
  fica aberta; ``janela_s`` segundos depois da ultima atividade ela fecha e o Jarvis volta a
  esperar a palavra. Ao fechar, o Google recebe ``audio_stream_end`` (fim do audio);
- a janela tem teto: ``teto_s`` segundos depois da palavra ela fecha na primeira pausa, mesmo
  que alguem continue falando (TV ligada nao vira conversa sem fim). Dizer a palavra de novo,
  com a janela aberta, renova o teto.

Contra disparo falso (TV, video): o detector exige ``seguidas`` quadros de 80 ms seguidos com
nota acima do ``limiar``, e a nota fica no log (disparos e quase-disparos) para ajustar.
Dormindo, o Jarvis so acorda sem a palavra quando ELE mesmo puxa conversa (lembrete,
reconexao, botao da tela: ``chamar``). A resposta do Google ao resto de audio que chegou
quando a janela fechou NAO reabre a janela (antes, isso encadeava conversas com a TV).

A sessao Live continua conectada enquanto ele dorme, entao a conversa nao perde o contexto.
O detector e trocavel: ``modelo`` aceita o nome de um modelo pronto do openWakeWord (padrao
``hey_jarvis``) ou o caminho de um ``.onnx`` treinado (ex.: so "Jarvis").
"""

from __future__ import annotations

import io
import logging
import math
import struct
import sys
import threading
import time
import wave
from collections import deque
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

logger = logging.getLogger(__name__)

MODELO_PADRAO = "hey_jarvis"
LIMIAR_PADRAO = 0.7
SEGUIDAS_PADRAO = 1
JANELA_PADRAO_S = 15.0
TETO_PADRAO_S = 120.0
# Quadro do openWakeWord: 1280 amostras (80 ms a 16 kHz), em bytes PCM16.
QUADRO_BYTES = 1280 * 2
# Nota de quase-disparo que vale registrar no log (fracao do limiar).
QUASE_FRACAO = 0.6
# Audio guardado antes da deteccao: a propria palavra (~0,8 s) + o comeco do pedido.
PRE_S = 1.5


BIP_HZ = 880.0
BIP_S = 0.12
_bip_wav: bytes | None = None


def _gerar_bip() -> bytes:
    """WAV curto (880 Hz, 120 ms, com rampa para nao estalar), gerado uma vez."""
    taxa = 22_050
    total = int(taxa * BIP_S)
    rampa = int(taxa * 0.01)
    quadros = bytearray()
    for i in range(total):
        envelope = min(1.0, i / rampa, (total - i) / rampa)
        valor = 0.3 * envelope * math.sin(2 * math.pi * BIP_HZ * i / taxa)
        quadros += struct.pack("<h", int(valor * 32767))
    saida = io.BytesIO()
    with wave.open(saida, "wb") as arquivo:
        arquivo.setnchannels(1)
        arquivo.setsampwidth(2)
        arquivo.setframerate(taxa)
        arquivo.writeframes(bytes(quadros))
    return saida.getvalue()


def tocar_bip() -> None:
    """Bip curto de "estou ouvindo" (so no Windows; nao bloqueia, nunca derruba nada)."""
    if sys.platform != "win32":
        return
    global _bip_wav
    if _bip_wav is None:
        _bip_wav = _gerar_bip()
    dados = _bip_wav

    def tocar() -> None:
        try:
            import winsound

            winsound.PlaySound(dados, winsound.SND_MEMORY)
        except Exception:  # noqa: BLE001 - som do sistema indisponivel: segue sem bip
            logger.debug("falha ao tocar o bip de ativação", exc_info=True)

    threading.Thread(target=tocar, name="bip-ativacao", daemon=True).start()


class Detector(Protocol):
    """Recebe pedacos PCM16 mono 16 kHz e diz se a palavra apareceu."""

    def detectou(self, pcm: bytes) -> bool: ...

    def reiniciar(self) -> None: ...


def _nota_do(detector: Detector) -> float | None:
    """Nota do ultimo disparo, se o detector informa (o openWakeWord informa)."""
    nota = getattr(detector, "ultima_nota", None)
    return float(nota) if isinstance(nota, int | float) else None


class ErroAtivacao(RuntimeError):
    """O detector nao carregou (pacote ausente, modelo nao baixou, arquivo invalido)."""


class DetectorOpenWakeWord:
    """Detector local com openWakeWord (ONNX na CPU).

    Args:
        modelo: nome de modelo pronto (``hey_jarvis``) ou caminho de um arquivo ``.onnx``.
        limiar: pontuacao (0..1) a partir da qual o quadro conta como palavra dita.
        seguidas: quantos quadros de 80 ms seguidos precisam passar do limiar. O audio e
            juntado em quadros inteiros de 1280 amostras antes de ir ao modelo, para cada
            nota ser de um quadro novo (com pedacos menores o openWakeWord repete a nota
            anterior e a contagem sairia errada).

    Raises:
        ErroAtivacao: openWakeWord nao instalado ou modelo indisponivel.
    """

    def __init__(
        self,
        modelo: str = MODELO_PADRAO,
        limiar: float = LIMIAR_PADRAO,
        seguidas: int = SEGUIDAS_PADRAO,
    ) -> None:
        try:
            import numpy as np
            import openwakeword
            from openwakeword import utils
            from openwakeword.model import Model
        except ImportError as erro:
            raise ErroAtivacao(
                "openWakeWord não está instalado. Rode: python -m pip install -e .[ativacao]"
            ) from erro
        self._np = np
        self.limiar = float(limiar)
        self.seguidas = max(1, int(seguidas))
        self.ultima_nota = 0.0  # nota maxima do ultimo disparo (vai para o log)
        self._resto = b""
        self._acima = 0  # quadros seguidos acima do limiar
        self._pico = 0.0  # maior nota do trecho atual (disparo ou quase)
        arquivo = Path(modelo)
        try:
            if arquivo.suffix.lower() == ".onnx":
                if not arquivo.is_file():
                    raise ErroAtivacao(f"modelo de ativação não encontrado: {arquivo}")
                # So os modelos de base (espectrograma e embedding); a palavra vem do arquivo.
                utils.download_models(model_names=["__nenhum__"])
                caminho = str(arquivo)
            else:
                if modelo not in openwakeword.MODELS:
                    raise ErroAtivacao(f"modelo de ativação desconhecido: {modelo}")
                utils.download_models(model_names=[modelo])
                caminho = modelo
            self._modelo: Any = Model(wakeword_models=[caminho], inference_framework="onnx")
        except ErroAtivacao:
            raise
        except Exception as erro:  # noqa: BLE001 - rede, arquivo corrompido, onnxruntime
            raise ErroAtivacao(f"não consegui carregar o modelo de ativação: {erro}") from erro

    def detectou(self, pcm: bytes) -> bool:
        self._resto += pcm
        disparou = False
        while len(self._resto) >= QUADRO_BYTES and not disparou:
            quadro, self._resto = self._resto[:QUADRO_BYTES], self._resto[QUADRO_BYTES:]
            amostras = self._np.frombuffer(quadro, dtype=self._np.int16)
            notas = self._modelo.predict(amostras)
            disparou = self._contar(max((float(n) for n in notas.values()), default=0.0))
        return disparou

    def _contar(self, nota: float) -> bool:
        """Conta quadros seguidos acima do limiar; registra quase-disparos no log.

        Um "trecho" e uma sequencia de quadros com nota de pelo menos ``QUASE_FRACAO`` do
        limiar. Quando o trecho acaba sem disparar, a maior nota dele vai para o log.
        """
        piso = self.limiar * QUASE_FRACAO
        if nota < piso:
            if self._pico > 0.0:
                logger.info(
                    "palavra de ativação: quase (nota %.2f, limiar %.2f)", self._pico, self.limiar
                )
            self._acima, self._pico = 0, 0.0
            return False
        self._pico = max(self._pico, nota)
        self._acima = self._acima + 1 if nota >= self.limiar else 0
        if self._acima < self.seguidas:
            return False
        self.ultima_nota = self._pico
        self._acima, self._pico = 0, 0.0
        return True

    def reiniciar(self) -> None:
        self._modelo.reset()
        self._resto = b""
        self._acima, self._pico = 0, 0.0


class PortaoAtivacao:
    """Decide, pedaco a pedaco, o que vai ao Google no modo palavra de ativacao.

    Args:
        detector: quem reconhece a palavra.
        segundos_por_pedaco: duracao de cada bloco do microfone (ex.: 512 / 16000).
        janela_s: segundos sem atividade ate voltar a dormir.
        ocupado: True enquanto ha conversa em andamento (ele falando, esperando resposta,
            acao rodando). Com a janela aberta, ocupado a mantem aberta (ate o teto). Dormindo,
            ocupado NAO acorda: so ``chamar`` acorda sem a palavra.
        teto_s: segundos maximos de uma janela desde a palavra (ou o chamado). Passado o
            teto, a janela fecha na primeira pausa (nada ocupado), mesmo com gente falando.
        relogio: relogio monotonic (testes trocam).
    """

    def __init__(
        self,
        detector: Detector,
        segundos_por_pedaco: float,
        janela_s: float = JANELA_PADRAO_S,
        ocupado: Callable[[], bool] = lambda: False,
        teto_s: float = TETO_PADRAO_S,
        relogio: Callable[[], float] = time.monotonic,
    ) -> None:
        passo = max(segundos_por_pedaco, 1e-3)
        self._detector = detector
        self._pre: deque[bytes] = deque(maxlen=max(1, round(PRE_S / passo)))
        self._janela = max(1.0, float(janela_s))
        self._teto = max(self._janela, float(teto_s))
        self._ocupado = ocupado
        self._relogio = relogio
        self._acordado = False
        self._chamado = False
        self._ultima = 0.0
        self._inicio = 0.0
        self.nota: float | None = None  # nota do ultimo disparo pela palavra (log)

    @property
    def acordado(self) -> bool:
        return self._acordado

    def atividade(self) -> None:
        """Algo aconteceu na conversa (o senhor falou, o modelo respondeu): adia o fechamento."""
        self._ultima = self._relogio()

    def acordar(self) -> None:
        """Abre a janela agora, sem a palavra (renovacao da sessao no meio da conversa)."""
        self._acordado = True
        self._chamado = False
        self._pre.clear()
        self._inicio = self._relogio()
        self.atividade()

    def chamar(self) -> None:
        """O Jarvis puxou conversa (lembrete, reconexao, botao da tela): o proximo pedaco abre
        a janela para o senhor responder sem a palavra. Pode vir de outra thread."""
        self._chamado = True

    def dormir(self) -> None:
        """Fecha a janela e esquece o audio guardado (ex.: botao de mudo)."""
        self._acordado = False
        self._chamado = False
        self._pre.clear()
        self._reiniciar_detector()

    def _reiniciar_detector(self) -> None:
        try:
            self._detector.reiniciar()
        except Exception:  # noqa: BLE001 - reiniciar o detector nunca derruba o microfone
            logger.debug("falha ao reiniciar o detector de ativação", exc_info=True)

    def _ouviu(self, bruto: bytes) -> bool:
        try:
            return self._detector.detectou(bruto)
        except Exception:  # noqa: BLE001 - detector com problema: segue como esta
            logger.warning("falha no detector de ativação", exc_info=True)
            return False

    def processar(self, bruto: bytes, a_enviar: list[bytes]) -> tuple[list[bytes], str]:
        """Recebe o pedaco do microfone e devolve ``(o que enviar, evento)``.

        Args:
            bruto: PCM16 do microfone (o que o detector escuta).
            a_enviar: o que iria ao Google sem a palavra de ativacao (ja com mudo, anti-eco e
                portao de ruido aplicados).

        Returns:
            ``evento``: ``"acordou"`` (palavra), ``"chamado"`` (ele puxou conversa),
            ``"renovou"`` (palavra dita de novo com a janela aberta), ``"dormiu"`` ou ``""``.
            Dormindo: lista vazia (nada vai ao Google). Acordando pela palavra: o audio
            guardado + o pedaco atual.
        """
        if self._acordado:
            agora = self._relogio()
            evento = ""
            if self._chamado:  # lembrete ou botao no meio da conversa: janela nova para a resposta
                self._chamado = False
                self._inicio = agora
                self.atividade()
            if self._ouviu(bruto):  # a palavra de novo: renova o teto
                self.nota = _nota_do(self._detector)
                self._reiniciar_detector()
                self._inicio = agora
                self.atividade()
                evento = "renovou"
            if self._ocupado():
                if agora - self._inicio < self._teto:
                    self.atividade()
                    return list(a_enviar), evento
            elif agora - self._ultima >= self._janela or agora - self._inicio >= self._teto:
                self.dormir()
                return [], "dormiu"
            return list(a_enviar), evento
        if self._chamado:  # lembrete, reconexao, botao da tela: o senhor pode responder
            self.acordar()
            return list(a_enviar), "chamado"
        self._pre.append(bruto)
        if not self._ouviu(bruto):
            return [], ""
        guardado = list(self._pre)
        self.nota = _nota_do(self._detector)
        self.acordar()
        self._reiniciar_detector()  # nao dispara de novo com o mesmo audio
        return guardado, "acordou"
