"""Teclas de midia do Windows (volume e musica) enviadas com ``keybd_event`` (ctypes).

E o mesmo que apertar as teclas de volume/musica do teclado: funciona com qualquer
programa que respeite essas teclas (Spotify, YouTube no navegador, player do Windows) e
mostra o indicador de volume do proprio Windows. Nenhuma dependencia nova, nenhum terminal.

Tudo que depende de ``ctypes.windll`` fica dentro da funcao: o modulo importa normalmente
no Linux (onde os testes rodam com um "enviador" falso).
"""

from __future__ import annotations

import logging
import sys
import threading
import time

logger = logging.getLogger(__name__)

# Codigos de tecla virtual (Win32, winuser.h).
VK_VOLUME_MUTE = 0xAD
VK_VOLUME_DOWN = 0xAE
VK_VOLUME_UP = 0xAF
VK_MEDIA_NEXT_TRACK = 0xB0
VK_MEDIA_PREV_TRACK = 0xB1
VK_MEDIA_PLAY_PAUSE = 0xB3

# Lista FECHADA de teclas que este modulo aceita enviar.
TECLAS_PERMITIDAS: frozenset[int] = frozenset(
    {
        VK_VOLUME_MUTE,
        VK_VOLUME_DOWN,
        VK_VOLUME_UP,
        VK_MEDIA_NEXT_TRACK,
        VK_MEDIA_PREV_TRACK,
        VK_MEDIA_PLAY_PAUSE,
    }
)
MAX_TOQUES = 60  # zerar o volume pede 50 toques; nada passa disso
PAUSA_ENTRE_TOQUES_S = 0.004

_KEYEVENTF_EXTENDEDKEY = 0x0001
_KEYEVENTF_KEYUP = 0x0002

# Um "definir volume" (50 toques para baixo + N para cima) nao pode se misturar com outro.
_trava = threading.Lock()


def pressionar(tecla: int, vezes: int = 1) -> None:
    """Aperta e solta a tecla de midia ``vezes`` vezes (so no Windows).

    Args:
        tecla: uma das teclas de ``TECLAS_PERMITIDAS``.
        vezes: quantos toques (1 a ``MAX_TOQUES``).

    Raises:
        ValueError: tecla fora da lista ou quantidade fora do limite.
        NotImplementedError: fora do Windows.
    """
    if tecla not in TECLAS_PERMITIDAS:
        raise ValueError("tecla de midia fora da lista")
    if isinstance(vezes, bool) or not isinstance(vezes, int) or not 1 <= vezes <= MAX_TOQUES:
        raise ValueError("quantidade de toques fora do limite")
    if sys.platform != "win32":
        raise NotImplementedError("teclas de midia so no Windows")
    import ctypes

    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    with _trava:
        for _ in range(vezes):
            user32.keybd_event(tecla, 0, _KEYEVENTF_EXTENDEDKEY, 0)
            user32.keybd_event(tecla, 0, _KEYEVENTF_EXTENDEDKEY | _KEYEVENTF_KEYUP, 0)
            if vezes > 1:
                time.sleep(PAUSA_ENTRE_TOQUES_S)
    logger.debug("tecla de midia 0x%X enviada %d vez(es)", tecla, vezes)
