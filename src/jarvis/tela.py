"""Olhar a tela: tira UMA foto da tela principal, so quando o senhor pede.

Regras de privacidade (valem para a ferramenta da IA e para o botao do olho na janela):
- nada vai para o disco: a imagem existe so na memoria, e a referencia e solta logo depois
  de enviada ao Google (ou quando a sessao cai, ou depois de ``VALIDADE_S``);
- nunca captura sozinho nem em laco: cada foto e um pedido, com limite de frequencia
  (``INTERVALO_MINIMO_S`` entre fotos e no maximo ``MAX_POR_MINUTO`` por minuto);
- enquanto captura, a janela mostra "olhando a tela…" (``definir_aviso``).

Captura no Windows sem dependencia nova: ``ctypes`` + GDI (``StretchBlt``, o ``BitBlt`` que
ja reduz o tamanho, e ``GetDIBits``). O resultado e convertido em PNG com ``zlib`` puro
(o Gemini Live aceita PNG e JPEG; JPEG exigiria um codificador externo como o Pillow).
Fora do Windows nao ha captura (os testes usam um capturador falso).
"""

from __future__ import annotations

import logging
import struct
import sys
import threading
import time
import zlib
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)

LADO_MAXIMO = 1280  # lado maior da imagem enviada (pixels)
LADOS_RESERVA: tuple[int, ...] = (960, 720)  # se o PNG passar do limite, tenta menor
BYTES_MAXIMO = 2_000_000  # PNG maior que isso nao e enviado (mensagem do WebSocket)
PIXELS_MAXIMO = 40_000_000  # quadro bruto acima disso e recusado (memoria)
INTERVALO_MINIMO_S = 4.0  # entre duas fotos
MAX_POR_MINUTO = 6
VALIDADE_S = 30.0  # imagem nao retirada ate la e descartada
MIME_PNG = "image/png"

MSG_LIMITE = "Acabei de olhar a tela. Espere alguns segundos e peça de novo."
MSG_OCUPADA = "Já estou olhando a tela agora."
MSG_FALHA = (
    "ERRO: não consegui ver a tela agora. Avise o senhor em uma frase simples, sem termos técnicos."
)
MSG_FORA_WINDOWS = "Olhar a tela só funciona no Windows."
MSG_GRANDE = "A imagem da tela ficou grande demais para enviar. Tente de novo."


class TelaErro(Exception):
    """Nao deu para olhar a tela. ``mensagem`` e a frase simples para a IA ou a janela."""

    def __init__(self, mensagem: str) -> None:
        super().__init__(mensagem)
        self.mensagem = mensagem


@dataclass(frozen=True)
class Quadro:
    """Pixels crus da tela: ``rgb`` tem 3 bytes por pixel, linha por linha, de cima para baixo."""

    largura: int
    altura: int
    rgb: bytes = field(repr=False)


@dataclass(frozen=True)
class Imagem:
    """Imagem pronta para enviar (o conteudo nunca aparece no log: ``repr=False``)."""

    dados: bytes = field(repr=False)
    mime: str
    largura: int
    altura: int


# ------------------------------------------------------------------ tamanho e PNG
def tamanho_alvo(largura: int, altura: int, lado_maximo: int = LADO_MAXIMO) -> tuple[int, int]:
    """Tamanho reduzido (mantendo a proporcao) com o lado maior <= ``lado_maximo``."""
    maior = max(largura, altura)
    if maior <= lado_maximo:
        return largura, altura
    escala = lado_maximo / maior
    return max(1, round(largura * escala)), max(1, round(altura * escala))


def _validar(quadro: Quadro) -> None:
    largura, altura = quadro.largura, quadro.altura
    if not isinstance(largura, int) or not isinstance(altura, int):
        raise ValueError("dimensoes invalidas")
    if largura <= 0 or altura <= 0 or largura * altura > PIXELS_MAXIMO:
        raise ValueError(f"tamanho de tela fora do normal: {largura}x{altura}")
    if not isinstance(quadro.rgb, bytes | bytearray) or len(quadro.rgb) != largura * altura * 3:
        raise ValueError("quantidade de pixels nao bate com o tamanho")


def reduzir(quadro: Quadro, lado_maximo: int = LADO_MAXIMO) -> Quadro:
    """Reduz o quadro (vizinho mais proximo) ate o lado maior caber em ``lado_maximo``.

    No Windows a captura ja chega reduzida (o GDI reduz com qualidade); isto e a garantia
    para qualquer quadro grande demais.
    """
    _validar(quadro)
    largura, altura = tamanho_alvo(quadro.largura, quadro.altura, lado_maximo)
    if (largura, altura) == (quadro.largura, quadro.altura):
        return quadro
    origem = memoryview(quadro.rgb)
    passo = quadro.largura * 3
    colunas = [(x * quadro.largura // largura) * 3 for x in range(largura)]
    linhas: list[bytes] = []
    for y in range(altura):
        inicio = (y * quadro.altura // altura) * passo
        linha = origem[inicio : inicio + passo]
        linhas.append(b"".join(linha[c : c + 3] for c in colunas))
    return Quadro(largura, altura, b"".join(linhas))


def _pedaco(tipo: bytes, dados: bytes) -> bytes:
    return (
        struct.pack(">I", len(dados))
        + tipo
        + dados
        + struct.pack(">I", zlib.crc32(tipo + dados) & 0xFFFFFFFF)
    )


def codificar_png(quadro: Quadro) -> bytes:
    """PNG (RGB, 8 bits, sem filtro) feito so com ``zlib`` e ``struct``."""
    _validar(quadro)
    passo = quadro.largura * 3
    rgb = bytes(quadro.rgb)
    cru = b"".join(b"\x00" + rgb[y * passo : (y + 1) * passo] for y in range(quadro.altura))
    cabecalho = struct.pack(">IIBBBBB", quadro.largura, quadro.altura, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _pedaco(b"IHDR", cabecalho)
        + _pedaco(b"IDAT", zlib.compress(cru, 6))
        + _pedaco(b"IEND", b"")
    )


def comprimir(quadro: Quadro) -> Imagem:
    """Reduz e transforma em PNG; se ficar grande demais, tenta tamanhos menores.

    Raises:
        TelaErro: nem o menor tamanho coube em ``BYTES_MAXIMO``.
    """
    for lado in (LADO_MAXIMO, *LADOS_RESERVA):
        menor = reduzir(quadro, lado)
        dados = codificar_png(menor)
        if len(dados) <= BYTES_MAXIMO:
            return Imagem(dados, MIME_PNG, menor.largura, menor.altura)
        logger.info("PNG da tela com %d bytes no lado %d: tento menor", len(dados), lado)
    raise TelaErro(MSG_GRANDE)


# ------------------------------------------------------------------ captura no Windows
def _bgr_para_rgb(bruto: bytes, largura: int, altura: int, passo: int) -> bytes:
    """Linhas BGR do GDI (com sobra no fim de cada linha) -> RGB continuo."""
    util = largura * 3
    if passo != util:
        bruto = b"".join(bruto[y * passo : y * passo + util] for y in range(altura))
    rgb = bytearray(bruto)
    rgb[0::3], rgb[2::3] = bruto[2::3], bruto[0::3]
    return bytes(rgb)


def capturar_windows(lado_maximo: int = LADO_MAXIMO) -> Quadro:
    """Foto da tela principal ja reduzida pelo GDI (``StretchBlt`` + ``GetDIBits``)."""
    if sys.platform != "win32":
        raise TelaErro(MSG_FORA_WINDOWS)
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)  # type: ignore[attr-defined]
    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)  # type: ignore[attr-defined]
    # Handles sao do tamanho de um ponteiro: sem restype/argtypes, o 64 bits corta o valor.
    user32.GetDC.restype = wintypes.HDC
    user32.GetDC.argtypes = [wintypes.HWND]
    user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    user32.GetSystemMetrics.argtypes = [ctypes.c_int]
    gdi32.CreateCompatibleDC.restype = wintypes.HDC
    gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
    gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
    gdi32.SelectObject.restype = wintypes.HGDIOBJ
    gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    gdi32.SetStretchBltMode.argtypes = [wintypes.HDC, ctypes.c_int]
    gdi32.SetBrushOrgEx.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
    gdi32.StretchBlt.argtypes = [
        wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        wintypes.DWORD,
    ]  # fmt: skip
    gdi32.GetDIBits.argtypes = [
        wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT,
        ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT,
    ]  # fmt: skip
    gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi32.DeleteDC.argtypes = [wintypes.HDC]

    class _Cabecalho(ctypes.Structure):  # BITMAPINFOHEADER (40 bytes; tamanhos fixos)
        _fields_ = [
            ("biSize", ctypes.c_uint32),
            ("biWidth", ctypes.c_int32),
            ("biHeight", ctypes.c_int32),
            ("biPlanes", ctypes.c_uint16),
            ("biBitCount", ctypes.c_uint16),
            ("biCompression", ctypes.c_uint32),
            ("biSizeImage", ctypes.c_uint32),
            ("biXPelsPerMeter", ctypes.c_int32),
            ("biYPelsPerMeter", ctypes.c_int32),
            ("biClrUsed", ctypes.c_uint32),
            ("biClrImportant", ctypes.c_uint32),
        ]

    largura_tela, altura_tela = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
    if largura_tela <= 0 or altura_tela <= 0:
        raise OSError("tamanho da tela indisponivel")
    largura, altura = tamanho_alvo(largura_tela, altura_tela, lado_maximo)
    tela = user32.GetDC(None)
    if not tela:
        raise OSError("GetDC falhou")
    memoria = bitmap = antigo = None
    try:
        memoria = gdi32.CreateCompatibleDC(tela)
        bitmap = gdi32.CreateCompatibleBitmap(tela, largura, altura)
        if not memoria or not bitmap:
            raise OSError("sem memoria para a captura")
        antigo = gdi32.SelectObject(memoria, bitmap)
        gdi32.SetStretchBltMode(memoria, 4)  # HALFTONE: reduz sem serrilhar o texto
        gdi32.SetBrushOrgEx(memoria, 0, 0, None)
        srccopy_captureblt = 0x00CC0020 | 0x40000000  # inclui janelas em camadas
        if not gdi32.StretchBlt(
            memoria, 0, 0, largura, altura, tela, 0, 0, largura_tela, altura_tela,
            srccopy_captureblt,
        ):  # fmt: skip
            raise OSError("StretchBlt falhou")
        gdi32.SelectObject(memoria, antigo)  # GetDIBits exige o bitmap fora do DC
        antigo = None
        cabecalho = _Cabecalho()
        cabecalho.biSize = ctypes.sizeof(_Cabecalho)
        cabecalho.biWidth = largura
        cabecalho.biHeight = -altura  # negativo: linhas de cima para baixo
        cabecalho.biPlanes = 1
        cabecalho.biBitCount = 24
        cabecalho.biCompression = 0  # BI_RGB
        passo = (largura * 3 + 3) // 4 * 4
        # BITMAPINFO = cabecalho + tabela de cores (vazia em 24 bits); folga de 16 bytes.
        info = ctypes.create_string_buffer(ctypes.sizeof(_Cabecalho) + 16)
        ctypes.memmove(info, ctypes.byref(cabecalho), ctypes.sizeof(_Cabecalho))
        pixels = ctypes.create_string_buffer(passo * altura)
        linhas = gdi32.GetDIBits(memoria, bitmap, 0, altura, pixels, info, 0)
        if linhas != altura:
            raise OSError("GetDIBits falhou")
        return Quadro(largura, altura, _bgr_para_rgb(pixels.raw, largura, altura, passo))
    finally:
        if antigo:
            gdi32.SelectObject(memoria, antigo)
        if bitmap:
            gdi32.DeleteObject(bitmap)
        if memoria:
            gdi32.DeleteDC(memoria)
        user32.ReleaseDC(None, tela)


def _capturar_padrao(lado_maximo: int) -> Quadro:
    if sys.platform != "win32":
        raise TelaErro(MSG_FORA_WINDOWS)
    return capturar_windows(lado_maximo)  # pragma: no cover - Windows


# ------------------------------------------------------------------ limite e caixa
class LimiteDeFrequencia:
    """No maximo uma foto a cada ``intervalo_s`` e ``por_minuto`` fotos por minuto."""

    def __init__(
        self,
        intervalo_s: float = INTERVALO_MINIMO_S,
        por_minuto: int = MAX_POR_MINUTO,
        relogio: Callable[[], float] = time.monotonic,
    ) -> None:
        self.intervalo_s = intervalo_s
        self.por_minuto = por_minuto
        self.relogio = relogio
        self._fotos: deque[float] = deque()
        self._trava = threading.Lock()

    def tentar(self) -> bool:
        """True (e conta a foto) se pode olhar agora; False se esta cedo demais."""
        with self._trava:
            agora = self.relogio()
            while self._fotos and agora - self._fotos[0] >= 60.0:
                self._fotos.popleft()
            if self._fotos and agora - self._fotos[-1] < self.intervalo_s:
                return False
            if len(self._fotos) >= self.por_minuto:
                return False
            self._fotos.append(agora)
            return True

    def zerar(self) -> None:
        """Esquece as fotos contadas (testes e reinicio)."""
        with self._trava:
            self._fotos.clear()


class CaixaDeImagem:
    """Guarda NA MEMORIA a ultima foto pedida pela IA ate o assistente de voz envia-la.

    So aceita foto com a caixa aberta (sessao de voz conectada). Retirar entrega e esvazia;
    foto mais velha que ``VALIDADE_S`` e jogada fora. Fechar a caixa descarta tudo.
    """

    def __init__(self, relogio: Callable[[], float] = time.monotonic) -> None:
        self._relogio = relogio
        self._trava = threading.Lock()
        self._aberta = False
        self._imagem: Imagem | None = None
        self._quando = 0.0

    @property
    def aberta(self) -> bool:
        """True enquanto ha uma sessao de voz para receber a imagem."""
        return self._aberta

    def abrir(self) -> None:
        with self._trava:
            self._aberta, self._imagem = True, None

    def fechar(self) -> None:
        with self._trava:
            self._aberta, self._imagem = False, None

    def depositar(self, imagem: Imagem) -> bool:
        """Guarda a foto (troca a anterior). False se a caixa estiver fechada."""
        with self._trava:
            if not self._aberta:
                return False
            self._imagem, self._quando = imagem, self._relogio()
            return True

    def retirar(self) -> Imagem | None:
        """Entrega a foto e esvazia a caixa (None se vazia ou vencida)."""
        with self._trava:
            imagem, self._imagem = self._imagem, None
            if imagem is None or self._relogio() - self._quando > VALIDADE_S:
                return None
            return imagem


CAIXA = CaixaDeImagem()
LIMITE = LimiteDeFrequencia()
_trava_captura = threading.Lock()
_capturador: Callable[[int], Quadro] = _capturar_padrao
_aviso: Callable[[bool], None] | None = None


def definir_capturador(capturador: Callable[[int], Quadro] | None) -> None:
    """Troca a funcao de captura (testes). None volta a captura do Windows."""
    global _capturador
    _capturador = capturador or _capturar_padrao


def definir_aviso(aviso: Callable[[bool], None] | None) -> None:
    """Quem mostra "olhando a tela…" (a janela). Recebe True ao comecar e False ao terminar."""
    global _aviso
    _aviso = aviso


def _avisar(ativo: bool) -> None:
    aviso = _aviso
    if aviso is None:
        return
    try:
        aviso(ativo)
    except Exception:  # noqa: BLE001 - a janela nunca derruba a captura
        logger.debug("falha ao avisar a janela sobre a tela", exc_info=True)


def olhar(capturador: Callable[[int], Quadro] | None = None) -> Imagem:
    """Tira UMA foto da tela (com o aviso na janela) e devolve o PNG em memoria.

    Raises:
        TelaErro: cedo demais (limite), outra foto em andamento, fora do Windows, falha na
            captura ou imagem grande demais. ``mensagem`` explica em linguagem simples.
    """
    if not _trava_captura.acquire(blocking=False):
        raise TelaErro(MSG_OCUPADA)
    try:
        if not LIMITE.tentar():
            logger.info("olhar a tela recusado: limite de frequencia")
            raise TelaErro(MSG_LIMITE)
        _avisar(True)
        try:
            quadro = (capturador or _capturador)(LADO_MAXIMO)
            imagem = comprimir(quadro)
        except TelaErro:
            raise
        except Exception as erro:  # noqa: BLE001 - qualquer falha vira frase simples
            logger.warning("falha ao capturar a tela: %s", type(erro).__name__, exc_info=True)
            raise TelaErro(MSG_FALHA) from None
        finally:
            _avisar(False)
        logger.info(
            "tela capturada so na memoria: %dx%d, %d bytes",
            imagem.largura,
            imagem.altura,
            len(imagem.dados),
        )
        return imagem
    finally:
        _trava_captura.release()
