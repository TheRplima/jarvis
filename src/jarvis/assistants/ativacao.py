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

Modelo pessoal (etapa 2): por cima do modelo pronto roda um classificador treinado com o audio
desta casa (``ativacao_pessoal``), que o Jarvis junta e refaz sozinho com o uso
(``aprendizado_ativacao``). No modo ``pessoal`` ele decide sozinho (chamada so "Jarvis"); no
modo ``verificar`` o modelo pronto dispara e o pessoal confirma. Enquanto o pessoal nao passa
na validacao, vale o modelo pronto, e as ativacoes dele ja viram amostras.

Voz do dono (``voz_dono``): com o cadastro feito, a palavra nao acorda na hora. O portao
segura ~1,5 s depois dela (o comeco do pedido), compara a voz da chamada + pedido com a do
dono e so entao abre a janela, mandando ao Google tudo o que segurou (o pedido chega inteiro).
Outra voz (TV, video, visita): volta a dormir sem mandar nada. Fala curta demais para julgar
(so "Jarvis" e silencio): deixa passar.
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
# Audio que o detector guarda para o aprendizado (~3 s em quadros de 80 ms).
ANEL_QUADROS = 38
# De quanto em quanto tempo o detector confere se o treino gravou um modelo pessoal novo.
CONFERIR_PESSOAL_S = 30.0
AQUECER_QUADROS = 18
# Modelo pessoal sozinho: 2 quadros seguidos (no teste com voz sintetica, 1 quadro deixava
# passar fala sem a chamada; 2 nao perderam nenhuma chamada).
SEGUIDAS_PESSOAL = 2
MODOS = ("pessoal", "verificar")
MODO_PADRAO = "pessoal"
# Voz do dono: audio julgado = o fim do que veio antes do disparo (a propria chamada) + o
# comeco do pedido. Enquanto isso, nada vai ao Google. Quem chama costuma esperar o bip antes de
# falar: com tempo fixo (1,5 s), o trecho ficava quase so com "Jarvis" e a voz do dono caia de
# 0,7-0,9 para 0,3-0,5 (21/12). Agora ele espera ``VOZ_FALA_S`` de fala depois da palavra
# (minimo ``VOZ_MIN_S``, maximo ``VOZ_MAX_S``; sem fala bastante, o verificador nao julga).
VOZ_ANTES_S = 1.0
VOZ_MIN_S = 1.0
VOZ_FALA_S = 1.2
VOZ_MAX_S = 4.0
# Pedaco com voz: RMS acima de 15% do mais alto do trecho (a chamada) e acima do piso.
VOZ_FRACAO_PICO = 0.15
VOZ_PISO_RMS = 0.004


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


def _rms(pcm: bytes) -> float:
    """RMS de 0 a 1 de um pedaco PCM16 (sem numpy: o portao roda sem o extra)."""
    n = len(pcm) // 2
    if n == 0:
        return 0.0
    amostras = struct.unpack(f"<{n}h", pcm[: n * 2])
    return math.sqrt(sum(a * a for a in amostras) / n) / 32768.0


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
    """Detector local com openWakeWord (ONNX na CPU), com o modelo pessoal por cima.

    Args:
        modelo: nome de modelo pronto (``hey_jarvis``) ou caminho de um arquivo ``.onnx``.
        limiar: pontuacao (0..1) a partir da qual o quadro conta como palavra dita.
        seguidas: quantos quadros de 80 ms seguidos precisam passar do limiar. O audio e
            juntado em quadros inteiros de 1280 amostras antes de ir ao modelo, para cada
            nota ser de um quadro novo (com pedacos menores o openWakeWord repete a nota
            anterior e a contagem sairia errada).
        modelo_pessoal: caminho do ``modelo_pessoal.npz`` (veja ``ativacao_pessoal``). Pode
            ainda nao existir: o detector confere o arquivo de tempos em tempos e passa a usar
            o modelo assim que o treino grava um aprovado (e o novo, quando e refeito).
        modo: com o modelo pessoal pronto, ``"pessoal"`` = ele decide sozinho (chamada so
            "Jarvis"); ``"verificar"`` = o modelo pronto dispara e o pessoal confirma.
            Sem modelo pessoal, vale o modelo pronto.
        limiar_pessoal: limiar do modelo pessoal; 0 usa o que o treino escolheu.
        ao_evento: ``(tipo, audio, info)`` para o aprendizado: ``"quase"`` (nota alta sem
            disparar) e ``"rejeitado"`` (o pronto disparou e o pessoal recusou).

    Raises:
        ErroAtivacao: openWakeWord nao instalado ou modelo indisponivel.
    """

    def __init__(
        self,
        modelo: str = MODELO_PADRAO,
        limiar: float = LIMIAR_PADRAO,
        seguidas: int = SEGUIDAS_PADRAO,
        modelo_pessoal: Path | None = None,
        modo: str = MODO_PADRAO,
        limiar_pessoal: float = 0.0,
        ao_evento: Callable[[str, bytes, dict[str, Any]], None] | None = None,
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
        self.modo = modo if modo in MODOS else MODO_PADRAO
        self.limiar_pessoal = float(limiar_pessoal)
        self.ultima_nota = 0.0  # nota maxima do ultimo disparo (vai para o log)
        self.ultima_info: dict[str, Any] = {}
        self._ao_evento = ao_evento
        self._resto = b""
        self._acima = 0  # quadros seguidos acima do limiar
        self._pico = 0.0  # maior nota do trecho atual (disparo ou quase)
        self._desde_pico = 0  # quadros desde o pico (para achar a palavra no trecho)
        self._base_disparou = False  # o modelo pronto passou do limiar neste trecho
        # Depois de reiniciar, o extrator enche a janela com ruido: o modelo pessoal so vale
        # quando a janela inteira ja e audio de verdade (16 quadros, 1,28 s).
        self._aquecendo = AQUECER_QUADROS
        self._anel: deque[bytes] = deque(maxlen=ANEL_QUADROS)
        self._trava_anel = threading.Lock()  # trecho() pode vir de outra thread
        self._caminho_pessoal = modelo_pessoal
        self._pessoal: Any = None
        self._mtime_pessoal = 0.0
        self._proxima_conferida = 0.0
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
        self._conferir_pessoal(forcar=True)

    # ------------------------------------------------------------ modelo pessoal
    @property
    def pessoal_ativo(self) -> bool:
        return self._pessoal is not None

    def _conferir_pessoal(self, forcar: bool = False) -> None:
        """Carrega (ou recarrega) o modelo pessoal quando o arquivo aparece ou muda."""
        if self._caminho_pessoal is None:
            return
        agora = time.monotonic()
        if not forcar and agora < self._proxima_conferida:
            return
        self._proxima_conferida = agora + CONFERIR_PESSOAL_S
        try:
            mtime = self._caminho_pessoal.stat().st_mtime
        except OSError:
            return
        if mtime == self._mtime_pessoal:
            return
        self._mtime_pessoal = mtime
        from jarvis.assistants.ativacao_pessoal import ModeloPessoal

        try:
            self._pessoal = ModeloPessoal.carregar(self._caminho_pessoal)
        except Exception:  # noqa: BLE001 - arquivo ruim: continua com o que tinha
            logger.warning("modelo pessoal de ativação inválido; mantive o anterior", exc_info=True)
            return
        logger.info(
            "modelo pessoal de ativação carregado (modo %s, limiar %.2f, %s)",
            self.modo,
            self._limiar_pessoal(),
            self._pessoal.info,
        )

    def _limiar_pessoal(self) -> float:
        if self.limiar_pessoal > 0:
            return self.limiar_pessoal
        return float(self._pessoal.limiar) if self._pessoal is not None else 1.0

    def _nota_pessoal(self) -> float | None:
        if self._pessoal is None:
            return None
        if self._aquecendo > 0:
            self._aquecendo -= 1
            return 0.0
        try:
            return self._pessoal.nota(self._modelo.preprocessor.get_features(16))
        except Exception:  # noqa: BLE001 - modelo pessoal com problema: segue sem ele
            logger.warning("falha no modelo pessoal de ativação; desliguei", exc_info=True)
            self._pessoal = None
            return None

    def trecho(self) -> bytes:
        """Os ultimos ~3 s de audio que o detector ouviu (para o aprendizado)."""
        with self._trava_anel:
            return b"".join(self._anel)

    def _avisar(self, tipo: str, info: dict[str, Any]) -> None:
        if self._ao_evento is None:
            return
        try:
            self._ao_evento(tipo, self.trecho(), info)
        except Exception:  # noqa: BLE001 - aprendizado nunca derruba o microfone
            logger.debug("falha ao avisar o aprendizado da ativação", exc_info=True)

    # ------------------------------------------------------------ deteccao
    def detectou(self, pcm: bytes) -> bool:
        self._conferir_pessoal()
        self._resto += pcm
        disparou = False
        while len(self._resto) >= QUADRO_BYTES and not disparou:
            quadro, self._resto = self._resto[:QUADRO_BYTES], self._resto[QUADRO_BYTES:]
            with self._trava_anel:
                self._anel.append(quadro)
            amostras = self._np.frombuffer(quadro, dtype=self._np.int16)
            notas = self._modelo.predict(amostras)
            base = max((float(n) for n in notas.values()), default=0.0)
            disparou = self._decidir(base, self._nota_pessoal())
        return disparou

    def _decidir(self, base: float, pessoal: float | None) -> bool:
        """Junta as duas notas conforme o modo e conta os quadros seguidos."""
        if pessoal is None:
            return self._contar(base, self.limiar, {"base": base})
        info = {"base": base, "pessoal": pessoal, "modo": self.modo}
        limiar_p = self._limiar_pessoal()
        if self.modo == "pessoal":
            disparou = self._contar(pessoal, limiar_p, info, max(self.seguidas, SEGUIDAS_PESSOAL))
            if base >= self.limiar and not disparou and not self._base_disparou:
                self._base_disparou = True
                logger.info(
                    "palavra de ativação: recusada pelo modelo pessoal (pronto %.2f, pessoal %.2f)",
                    base,
                    pessoal,
                )
                self._avisar("rejeitado", info)
            elif base < self.limiar * QUASE_FRACAO:
                self._base_disparou = False
            return disparou
        # verificar: o pronto dispara, o pessoal confirma
        if base >= self.limiar and pessoal < limiar_p:
            if not self._base_disparou:
                self._base_disparou = True
                logger.info(
                    "palavra de ativação: recusada pelo modelo pessoal (pronto %.2f, pessoal %.2f)",
                    base,
                    pessoal,
                )
                self._avisar("rejeitado", info)
            self._acima = 0
            return False
        if base < self.limiar * QUASE_FRACAO:
            self._base_disparou = False
        return self._contar(base, self.limiar, info)

    def _contar(
        self, nota: float, limiar: float, info: dict[str, Any], seguidas: int | None = None
    ) -> bool:
        """Conta quadros seguidos acima do limiar; registra quase-disparos no log.

        Um "trecho" e uma sequencia de quadros com nota de pelo menos ``QUASE_FRACAO`` do
        limiar. Quando o trecho acaba sem disparar, a maior nota dele vai para o log (e o
        audio vai para o aprendizado, caso o senhor repita a chamada logo depois).
        """
        piso = limiar * QUASE_FRACAO
        if nota < piso:
            if self._pico > 0.0:
                logger.info(
                    "palavra de ativação: quase (nota %.2f, limiar %.2f)", self._pico, limiar
                )
                self._avisar("quase", {"nota": self._pico, "recuo": self._desde_pico})
            self._acima, self._pico, self._desde_pico = 0, 0.0, 0
            return False
        if nota > self._pico:
            self._pico, self._desde_pico = nota, 0
        else:
            self._desde_pico += 1
        self._acima = self._acima + 1 if nota >= limiar else 0
        if self._acima < (seguidas or self.seguidas):
            return False
        self.ultima_nota = self._pico
        self.ultima_info = dict(info, nota=self._pico)
        self._acima, self._pico, self._desde_pico = 0, 0.0, 0
        return True

    def reiniciar(self) -> None:
        self._modelo.reset()
        self._resto = b""
        self._acima, self._pico, self._desde_pico = 0, 0.0, 0
        self._base_disparou = False
        self._aquecendo = AQUECER_QUADROS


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
        verificador: voz do dono. Recebe o PCM16 da chamada + comeco do pedido e devolve
            True (dono), False (outra voz: volta a dormir) ou None (nao deu para julgar: deixa
            passar). None = sem verificacao (acorda na hora, como antes).
    """

    def __init__(
        self,
        detector: Detector,
        segundos_por_pedaco: float,
        janela_s: float = JANELA_PADRAO_S,
        ocupado: Callable[[], bool] = lambda: False,
        teto_s: float = TETO_PADRAO_S,
        relogio: Callable[[], float] = time.monotonic,
        verificador: Callable[[bytes], bool | None] | None = None,
    ) -> None:
        passo = max(segundos_por_pedaco, 1e-3)
        self._verificador = verificador
        self._passo = passo
        self._voz_antes = max(1, round(VOZ_ANTES_S / passo))
        self._voz_min = max(1, round(VOZ_MIN_S / passo))
        self._voz_max = max(self._voz_min, round(VOZ_MAX_S / passo))
        self._pico_voz = 0.0  # maior RMS do trecho julgado (a chamada, em geral)
        self._niveis_depois: list[float] = []  # RMS de cada pedaco depois da palavra
        self._verificando = False
        self._voz: list[bytes] = []  # o que o verificador vai julgar (bruto)
        self._segurado: list[bytes] = []  # o que vai ao Google se for o dono
        self._depois = 0
        # Audio do detector no instante do disparo (o aprendizado espera a chamada no fim;
        # com a verificacao, o "acordou" sai ~1,5 s depois).
        self.trecho_disparo: bytes | None = None
        self.voz_resultado: bool | None = None  # ultimo veredito (log)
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

    @property
    def verificando(self) -> bool:
        """Ouviu a palavra e esta conferindo se a voz e a do dono (nada vai ao Google)."""
        return self._verificando

    @property
    def confere_voz(self) -> bool:
        return self._verificador is not None

    def _parar_verificacao(self) -> None:
        self._verificando = False
        self._voz, self._segurado, self._depois = [], [], 0
        self._pico_voz, self._niveis_depois = 0.0, []

    def atividade(self) -> None:
        """Algo aconteceu na conversa (o senhor falou, o modelo respondeu): adia o fechamento."""
        self._ultima = self._relogio()

    def acordar(self) -> None:
        """Abre a janela agora, sem a palavra (renovacao da sessao no meio da conversa)."""
        self._parar_verificacao()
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
        self._parar_verificacao()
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
            ``"renovou"`` (palavra dita de novo com a janela aberta), ``"dormiu"``,
            ``"verificando"`` (ouviu a palavra; conferindo a voz), ``"recusou"`` (nao era a
            voz do dono) ou ``""``.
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
            segurado = self._segurado if self._verificando else []
            self.acordar()
            return [*segurado, *a_enviar], "chamado"
        if self._verificando:
            return self._verificar(bruto, a_enviar)
        self._pre.append(bruto)
        if not self._ouviu(bruto):
            return [], ""
        guardado = list(self._pre)
        self.nota = _nota_do(self._detector)
        self.trecho_disparo = None
        if self._verificador is None:
            self.acordar()
            self._reiniciar_detector()  # nao dispara de novo com o mesmo audio
            return guardado, "acordou"
        trecho = getattr(self._detector, "trecho", None)
        try:
            self.trecho_disparo = trecho() if callable(trecho) else None
        except Exception:  # noqa: BLE001 - so serve ao aprendizado
            self.trecho_disparo = None
        self._reiniciar_detector()
        self._pre.clear()
        self._verificando = True
        self._voz = guardado[-self._voz_antes :]
        self._segurado = guardado
        self._depois = 0
        self._niveis_depois = []
        self._pico_voz = max((_rms(p) for p in self._voz), default=0.0)
        return [], "verificando"

    def _fala_depois_s(self) -> float:
        """Segundos com voz depois da palavra (pedacos acima de 15% do pico e do piso)."""
        corte = max(self._pico_voz * VOZ_FRACAO_PICO, VOZ_PISO_RMS)
        return sum(n >= corte for n in self._niveis_depois) * self._passo

    def _verificar(self, bruto: bytes, a_enviar: list[bytes]) -> tuple[list[bytes], str]:
        """Segura o audio ate ter o comeco do pedido; entao julga a voz e abre ou dorme."""
        self._voz.append(bruto)
        self._segurado.extend(a_enviar)
        self._depois += 1
        nivel = _rms(bruto)
        self._niveis_depois.append(nivel)
        self._pico_voz = max(self._pico_voz, nivel)
        if self._depois < self._voz_min:
            return [], ""
        if self._depois < self._voz_max and self._fala_depois_s() < VOZ_FALA_S:
            return [], ""
        assert self._verificador is not None
        try:
            resultado = self._verificador(b"".join(self._voz))
        except Exception:  # noqa: BLE001 - verificacao com problema nunca deixa o Jarvis surdo
            logger.warning("falha na verificação de voz", exc_info=True)
            resultado = None
        self.voz_resultado = resultado
        if resultado is False:
            self.dormir()
            return [], "recusou"
        segurado = self._segurado
        self.acordar()
        return segurado, "acordou"
