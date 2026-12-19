"""Olhar pela camera (webcam): tira UMA foto, so quando o senhor pede.

Mesmas regras de privacidade do "olhar a tela" (``jarvis.tela``):
- nada vai para o disco: a foto existe so na memoria e vai para a mesma caixa da tela
  (``tela.CAIXA``), que entrega ao Gemini Live uma vez e solta a referencia;
- a camera e aberta so para a foto e fechada logo depois (a luz da webcam acende e apaga);
- nunca captura sozinho nem em laco: cada foto e um pedido, com limite de frequencia;
- enquanto captura, a janela mostra "olhando pela câmera…" (``definir_aviso``).

A captura usa o OpenCV (extra opcional ``[camera]``: ``pip install -e .[camera]``). Sem ele,
a ferramenta explica como instalar. Qual camera usar: ``JARVIS_CAMERA`` (numero, padrao 0).
"""

from __future__ import annotations

import logging
import os
import sys
import threading
from collections.abc import Callable

from jarvis import tela
from jarvis.tela import Imagem, LimiteDeFrequencia

logger = logging.getLogger(__name__)

LADO_MAXIMO = 1280  # lado maior da foto enviada (pixels)
LADOS_RESERVA: tuple[int, ...] = (960, 640)  # se o JPEG passar do limite, tenta menor
QUALIDADE_JPEG = 85
QUADROS_AQUECIMENTO = 8  # a webcam ajusta luz e foco nos primeiros quadros
BRILHO_MINIMO = 2.0  # media abaixo disso = imagem toda preta (tampa fechada ou camera off)
INTERVALO_MINIMO_S = 3.0
MAX_POR_MINUTO = 6
MIME_JPEG = "image/jpeg"
VARIAVEL_INDICE = "JARVIS_CAMERA"

MSG_LIMITE = "Acabei de olhar pela câmera. Espere alguns segundos e peça de novo."
MSG_OCUPADA = "Já estou olhando pela câmera agora."
MSG_SEM_OPENCV = (
    "A câmera ainda não está instalada no Jarvis. Diga ao senhor, em uma frase simples, que "
    "falta instalar o complemento da câmera (comando: pip install -e .[camera])."
)
MSG_SEM_CAMERA = (
    "ERRO: não encontrei a câmera ou ela está em uso por outro programa. Avise o senhor em "
    "uma frase simples: confira se a webcam está ligada, se outro programa (como Teams ou "
    "Zoom) não está usando, e se o Windows permite apps acessarem a câmera "
    "(Configurações > Privacidade > Câmera)."
)
MSG_ESCURA = (
    "A foto da câmera veio toda preta. Avise o senhor que a tampa da webcam pode estar fechada "
    "ou a câmera desligada, sem inventar o que estaria na imagem."
)
MSG_FALHA = (
    "ERRO: não consegui tirar a foto pela câmera agora. Avise o senhor em uma frase simples, "
    "sem termos técnicos."
)
MSG_GRANDE = "A foto da câmera ficou grande demais para enviar. Tente de novo."


class CameraErro(Exception):
    """Nao deu para olhar pela camera. ``mensagem`` e a frase simples para a IA."""

    def __init__(self, mensagem: str) -> None:
        super().__init__(mensagem)
        self.mensagem = mensagem


def indice_da_camera() -> int:
    """Qual webcam abrir (``JARVIS_CAMERA``; valor invalido ou ausente = 0)."""
    valor = os.environ.get(VARIAVEL_INDICE, "").strip()
    if valor.isdigit() and int(valor) < 10:
        return int(valor)
    return 0


def capturar_opencv(lado_maximo: int = LADO_MAXIMO) -> Imagem:
    """Abre a webcam, descarta os quadros de aquecimento, tira UMA foto e fecha a camera.

    Raises:
        CameraErro: OpenCV ausente, camera inexistente/ocupada, foto preta ou grande demais.
    """
    try:
        import cv2  # type: ignore[import-not-found]
    except ImportError:
        raise CameraErro(MSG_SEM_OPENCV) from None

    indice = indice_da_camera()
    # No Windows o DirectShow abre bem mais rapido que o padrao (Media Foundation).
    backend = cv2.CAP_DSHOW if sys.platform == "win32" else cv2.CAP_ANY
    captura = cv2.VideoCapture(indice, backend)
    try:
        if not captura.isOpened():
            raise CameraErro(MSG_SEM_CAMERA)
        captura.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
        captura.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
        ok, quadro = False, None
        for _ in range(QUADROS_AQUECIMENTO):
            ok, quadro = captura.read()
        if not ok or quadro is None:
            raise CameraErro(MSG_SEM_CAMERA)
    finally:
        captura.release()  # a luz da webcam apaga aqui

    if float(quadro.mean()) < BRILHO_MINIMO:
        raise CameraErro(MSG_ESCURA)
    altura, largura = quadro.shape[:2]
    for lado in (lado_maximo, *LADOS_RESERVA):
        alvo_l, alvo_a = tela.tamanho_alvo(largura, altura, lado)
        menor = quadro
        if (alvo_l, alvo_a) != (largura, altura):
            menor = cv2.resize(quadro, (alvo_l, alvo_a), interpolation=cv2.INTER_AREA)
        ok, dados = cv2.imencode(".jpg", menor, [cv2.IMWRITE_JPEG_QUALITY, QUALIDADE_JPEG])
        if not ok:
            raise CameraErro(MSG_FALHA)
        if len(dados) <= tela.BYTES_MAXIMO:
            return Imagem(dados.tobytes(), MIME_JPEG, alvo_l, alvo_a)
    raise CameraErro(MSG_GRANDE)


LIMITE = LimiteDeFrequencia(INTERVALO_MINIMO_S, MAX_POR_MINUTO)
_trava_captura = threading.Lock()
_capturador: Callable[[int], Imagem] = capturar_opencv
_aviso: Callable[[bool], None] | None = None


def definir_capturador(capturador: Callable[[int], Imagem] | None) -> None:
    """Troca a funcao de captura (testes). None volta ao OpenCV."""
    global _capturador
    _capturador = capturador or capturar_opencv


def definir_aviso(aviso: Callable[[bool], None] | None) -> None:
    """Quem mostra "olhando pela câmera…" (a janela). True ao comecar, False ao terminar."""
    global _aviso
    _aviso = aviso


def _avisar(ativo: bool) -> None:
    aviso = _aviso
    if aviso is None:
        return
    try:
        aviso(ativo)
    except Exception:  # noqa: BLE001 - a janela nunca derruba a captura
        logger.debug("falha ao avisar a janela sobre a camera", exc_info=True)


def olhar(capturador: Callable[[int], Imagem] | None = None) -> Imagem:
    """Tira UMA foto pela webcam (com o aviso na janela) e devolve o JPEG em memoria.

    Raises:
        CameraErro: cedo demais, outra foto em andamento, sem OpenCV/camera, foto preta ou
            falha na captura. ``mensagem`` explica em linguagem simples.
    """
    if not _trava_captura.acquire(blocking=False):
        raise CameraErro(MSG_OCUPADA)
    try:
        if not LIMITE.tentar():
            logger.info("olhar pela camera recusado: limite de frequencia")
            raise CameraErro(MSG_LIMITE)
        _avisar(True)
        try:
            imagem = (capturador or _capturador)(LADO_MAXIMO)
        except CameraErro:
            raise
        except Exception as erro:  # noqa: BLE001 - qualquer falha vira frase simples
            logger.warning("falha ao usar a camera: %s", type(erro).__name__, exc_info=True)
            raise CameraErro(MSG_FALHA) from None
        finally:
            _avisar(False)
        if len(imagem.dados) > tela.BYTES_MAXIMO:
            raise CameraErro(MSG_GRANDE)
        logger.info(
            "foto da camera so na memoria: %dx%d, %d bytes",
            imagem.largura,
            imagem.altura,
            len(imagem.dados),
        )
        return imagem
    finally:
        _trava_captura.release()
