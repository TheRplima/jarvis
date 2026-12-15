"""Notificacao do Windows (balao da bandeja, que o Windows 10/11 mostra como notificacao).

So ``ctypes`` + ``Shell_NotifyIconW``, sem dependencia nova: cria uma janela invisivel, poe um
icone temporario na bandeja com o balao, espera alguns segundos (processando mensagens, para
nao travar o Explorer) e tira o icone. Tudo numa thread propria: quem chama nunca espera.

Fora do Windows nao faz nada (os testes trocam ``_mostrar_windows`` por um falso).
Nunca levanta excecao: falhou, so registra no log.
"""

from __future__ import annotations

import logging
import sys
import threading
import time

logger = logging.getLogger(__name__)

IS_WINDOWS = sys.platform == "win32"
DURACAO_S = 12.0  # tempo que o icone fica na bandeja (o balao some antes, sozinho)
MAX_SIMULTANEAS = 3  # nunca abre uma enxurrada de threads/janelas
MAX_TITULO = 63
MAX_TEXTO = 255

_vagas = threading.BoundedSemaphore(MAX_SIMULTANEAS)
_contador_ids = iter(range(1, 1_000_000))
_contador_trava = threading.Lock()


def _curto(texto: str, limite: int) -> str:
    texto = " ".join(str(texto).replace("\x00", " ").split())
    return texto if len(texto) <= limite else texto[: limite - 1] + "…"


def notificar(titulo: str, texto: str) -> bool:
    """Mostra a notificacao em segundo plano.

    Args:
        titulo: titulo curto (ate 63 caracteres).
        texto: mensagem (ate 255 caracteres).

    Returns:
        True se a notificacao foi pedida; False fora do Windows ou se ja ha notificacoes
        demais abertas.
    """
    titulo, texto = _curto(titulo, MAX_TITULO), _curto(texto, MAX_TEXTO)
    if not IS_WINDOWS:
        logger.info("notificacao (so no Windows): %s", titulo)
        return False
    if not _vagas.acquire(blocking=False):
        logger.warning("notificacoes demais ao mesmo tempo; esta ficou so no log")
        return False
    with _contador_trava:
        ident = next(_contador_ids, 1)

    def rodar() -> None:
        try:
            _mostrar_windows(titulo, texto, ident)
        except Exception:  # noqa: BLE001 - notificacao nunca derruba o Jarvis
            logger.warning("nao consegui mostrar a notificacao do Windows", exc_info=True)
        finally:
            _vagas.release()

    try:
        threading.Thread(target=rodar, name="jarvis-notificacao", daemon=True).start()
    except RuntimeError:
        _vagas.release()
        logger.warning("nao consegui abrir a thread da notificacao", exc_info=True)
        return False
    return True


def _mostrar_windows(titulo: str, texto: str, ident: int) -> None:  # pragma: no cover - Windows
    """Balao da bandeja via Shell_NotifyIconW (bloqueia esta thread por ``DURACAO_S``)."""
    import ctypes
    from ctypes import wintypes

    class GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", wintypes.DWORD),
            ("Data2", wintypes.WORD),
            ("Data3", wintypes.WORD),
            ("Data4", ctypes.c_ubyte * 8),
        ]

    class NOTIFYICONDATAW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("hWnd", wintypes.HWND),
            ("uID", wintypes.UINT),
            ("uFlags", wintypes.UINT),
            ("uCallbackMessage", wintypes.UINT),
            ("hIcon", wintypes.HICON),
            ("szTip", wintypes.WCHAR * 128),
            ("dwState", wintypes.DWORD),
            ("dwStateMask", wintypes.DWORD),
            ("szInfo", wintypes.WCHAR * 256),
            ("uVersion", wintypes.UINT),  # union com uTimeout
            ("szInfoTitle", wintypes.WCHAR * 64),
            ("dwInfoFlags", wintypes.DWORD),
            ("guidItem", GUID),
            ("hBalloonIcon", wintypes.HICON),
        ]

    class MSG(ctypes.Structure):
        _fields_ = [
            ("hwnd", wintypes.HWND),
            ("message", wintypes.UINT),
            ("wParam", wintypes.WPARAM),
            ("lParam", wintypes.LPARAM),
            ("time", wintypes.DWORD),
            ("pt", wintypes.POINT),
            ("lPrivate", wintypes.DWORD),
        ]

    nim_add, nim_delete = 0x0, 0x2
    nif_icon, nif_tip, nif_info = 0x2, 0x4, 0x10
    niif_info = 0x1
    idi_information = 32516
    pm_remove = 0x1

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.CreateWindowExW.argtypes = [
        wintypes.DWORD,
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        wintypes.DWORD,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.HWND,
        wintypes.HMENU,
        wintypes.HINSTANCE,
        wintypes.LPVOID,
    ]
    user32.DestroyWindow.argtypes = [wintypes.HWND]
    user32.LoadIconW.restype = wintypes.HICON
    user32.LoadIconW.argtypes = [wintypes.HINSTANCE, wintypes.LPVOID]
    user32.PeekMessageW.argtypes = [
        ctypes.POINTER(MSG),
        wintypes.HWND,
        wintypes.UINT,
        wintypes.UINT,
        wintypes.UINT,
    ]
    user32.TranslateMessage.argtypes = [ctypes.POINTER(MSG)]
    user32.DispatchMessageW.argtypes = [ctypes.POINTER(MSG)]
    shell32.Shell_NotifyIconW.restype = wintypes.BOOL
    shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]

    # "STATIC" ja existe no Windows: nao precisa registrar classe. A janela nunca aparece.
    hwnd = user32.CreateWindowExW(0, "STATIC", "Jarvis", 0, 0, 0, 0, 0, None, None, None, None)
    if not hwnd:
        raise OSError(ctypes.get_last_error(), "CreateWindowExW falhou")
    dados = NOTIFYICONDATAW()
    dados.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
    dados.hWnd = hwnd
    dados.uID = ident
    dados.uFlags = nif_icon | nif_tip | nif_info
    dados.hIcon = user32.LoadIconW(None, ctypes.c_void_p(idi_information))
    dados.szTip = "Jarvis"
    dados.szInfo = texto
    dados.szInfoTitle = titulo
    dados.dwInfoFlags = niif_info
    adicionado = False
    try:
        adicionado = bool(shell32.Shell_NotifyIconW(nim_add, ctypes.byref(dados)))
        if not adicionado:
            raise OSError(ctypes.get_last_error(), "Shell_NotifyIconW falhou")
        mensagem = MSG()
        fim = time.monotonic() + DURACAO_S
        while time.monotonic() < fim:
            while user32.PeekMessageW(ctypes.byref(mensagem), None, 0, 0, pm_remove):
                user32.TranslateMessage(ctypes.byref(mensagem))
                user32.DispatchMessageW(ctypes.byref(mensagem))
            time.sleep(0.1)
    finally:
        if adicionado:
            shell32.Shell_NotifyIconW(nim_delete, ctypes.byref(dados))
        user32.DestroyWindow(hwnd)
