"""Palavra de ativacao: o Jarvis so manda audio ao Google depois de ouvir "Hey Jarvis".

Com a opcao ligada, o microfone continua aberto, mas o audio fica NO PC: um detector local
(openWakeWord, roda na CPU, sem internet) escuta a palavra. Ate ela aparecer, nada vai para o
Google (nem silencio). Ouvindo a palavra:

- manda tambem os ultimos ``PRE_S`` segundos guardados ("Hey Jarvis, que horas sao" de uma
  vez so funciona: a frase chega inteira);
- abre a "janela de conversa": enquanto o senhor fala, o Jarvis responde ou uma acao roda, ela
  fica aberta; ``janela_s`` segundos depois da ultima atividade ela fecha e o Jarvis volta a
  esperar a palavra. Ao fechar, o Google recebe ``audio_stream_end`` (fim do audio).

A sessao Live continua conectada enquanto ele dorme, entao a conversa nao perde o contexto.
O detector e trocavel: ``modelo`` aceita o nome de um modelo pronto do openWakeWord (padrao
``hey_jarvis``) ou o caminho de um ``.onnx`` treinado (ex.: so "Jarvis").
"""

from __future__ import annotations

import logging
import time
from collections import deque
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

logger = logging.getLogger(__name__)

MODELO_PADRAO = "hey_jarvis"
LIMIAR_PADRAO = 0.5
JANELA_PADRAO_S = 15.0
# Audio guardado antes da deteccao: a propria palavra (~0,8 s) + o comeco do pedido.
PRE_S = 1.5


class Detector(Protocol):
    """Recebe pedacos PCM16 mono 16 kHz e diz se a palavra apareceu."""

    def detectou(self, pcm: bytes) -> bool: ...

    def reiniciar(self) -> None: ...


class ErroAtivacao(RuntimeError):
    """O detector nao carregou (pacote ausente, modelo nao baixou, arquivo invalido)."""


class DetectorOpenWakeWord:
    """Detector local com openWakeWord (ONNX na CPU).

    Args:
        modelo: nome de modelo pronto (``hey_jarvis``) ou caminho de um arquivo ``.onnx``.
        limiar: pontuacao (0..1) a partir da qual conta como palavra dita.

    Raises:
        ErroAtivacao: openWakeWord nao instalado ou modelo indisponivel.
    """

    def __init__(self, modelo: str = MODELO_PADRAO, limiar: float = LIMIAR_PADRAO) -> None:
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
        amostras = self._np.frombuffer(pcm[: len(pcm) - len(pcm) % 2], dtype=self._np.int16)
        if amostras.size == 0:
            return False
        notas = self._modelo.predict(amostras)
        return any(float(nota) >= self.limiar for nota in notas.values())

    def reiniciar(self) -> None:
        self._modelo.reset()


class PortaoAtivacao:
    """Decide, pedaco a pedaco, o que vai ao Google no modo palavra de ativacao.

    Args:
        detector: quem reconhece a palavra.
        segundos_por_pedaco: duracao de cada bloco do microfone (ex.: 512 / 16000).
        janela_s: segundos sem atividade ate voltar a dormir.
        ocupado: True enquanto ha conversa em andamento (ele falando, esperando resposta,
            acao rodando). Ocupado mantem a janela aberta e acorda o portao (ex.: lembrete
            anunciado em voz: o senhor pode responder sem dizer a palavra).
        relogio: relogio monotonic (testes trocam).
    """

    def __init__(
        self,
        detector: Detector,
        segundos_por_pedaco: float,
        janela_s: float = JANELA_PADRAO_S,
        ocupado: Callable[[], bool] = lambda: False,
        relogio: Callable[[], float] = time.monotonic,
    ) -> None:
        passo = max(segundos_por_pedaco, 1e-3)
        self._detector = detector
        self._pre: deque[bytes] = deque(maxlen=max(1, round(PRE_S / passo)))
        self._janela = max(1.0, float(janela_s))
        self._ocupado = ocupado
        self._relogio = relogio
        self._acordado = False
        self._ultima = 0.0

    @property
    def acordado(self) -> bool:
        return self._acordado

    def atividade(self) -> None:
        """Algo aconteceu na conversa (o senhor falou, o modelo respondeu): adia o fechamento."""
        self._ultima = self._relogio()

    def acordar(self) -> None:
        """Abre a janela sem a palavra (ex.: botao "olhar a tela")."""
        self._acordado = True
        self._pre.clear()
        self.atividade()

    def dormir(self) -> None:
        """Fecha a janela e esquece o audio guardado (ex.: botao de mudo)."""
        self._acordado = False
        self._pre.clear()
        try:
            self._detector.reiniciar()
        except Exception:  # noqa: BLE001 - reiniciar o detector nunca derruba o microfone
            logger.debug("falha ao reiniciar o detector de ativação", exc_info=True)

    def processar(self, bruto: bytes, a_enviar: list[bytes]) -> tuple[list[bytes], str]:
        """Recebe o pedaco do microfone e devolve ``(o que enviar, evento)``.

        Args:
            bruto: PCM16 do microfone (o que o detector escuta).
            a_enviar: o que iria ao Google sem a palavra de ativacao (ja com mudo, anti-eco e
                portao de ruido aplicados).

        Returns:
            ``evento`` e ``"acordou"``, ``"dormiu"`` ou ``""``. Dormindo: lista vazia (nada
            vai ao Google). Acordando pela palavra: o audio guardado + o pedaco atual.
        """
        ocupado = self._ocupado()
        if self._acordado:
            if ocupado:
                self.atividade()
            elif self._relogio() - self._ultima >= self._janela:
                self.dormir()
                return [], "dormiu"
            return list(a_enviar), ""
        if ocupado:  # o Jarvis falou sozinho (lembrete, reconexao): ouve a resposta
            self.acordar()
            return list(a_enviar), "acordou"
        self._pre.append(bruto)
        try:
            ouviu = self._detector.detectou(bruto)
        except Exception:  # noqa: BLE001 - detector com problema: continua dormindo
            logger.warning("falha no detector de ativação", exc_info=True)
            ouviu = False
        if not ouviu:
            return [], ""
        guardado = list(self._pre)
        self.acordar()
        try:
            self._detector.reiniciar()  # nao dispara de novo com o mesmo audio
        except Exception:  # noqa: BLE001
            logger.debug("falha ao reiniciar o detector de ativação", exc_info=True)
        return guardado, "acordou"
