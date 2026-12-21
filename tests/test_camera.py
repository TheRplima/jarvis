"""Olhar pela camera (``jarvis.camera`` + ferramenta ``look_through_camera``).

Sem webcam de verdade: capturador falso e, para o caminho do OpenCV, um ``cv2`` falso
(``VideoCapture`` simulado). Inclui abuso: permissao desligada, pedidos em sequencia, camera
ocupada, tampa fechada, OpenCV ausente e sessao caindo no envio.
"""

from __future__ import annotations

import asyncio
import sys
import types as pytypes
import warnings
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from google.genai import types
from tests.test_qualidade import Gravador
from tests.test_tela import SessaoTela, _pedido

from jarvis import camera, tela
from jarvis.assistants import live_assistant as live
from jarvis.config import Settings
from jarvis.persona import build_system_prompt
from jarvis.tools import ToolRegistry, agenda_tools, conteudo_externo, permissoes
from jarvis.tools import camera_tools as ct

LIGADA = {"camera": True}
FOTO = tela.Imagem(b"\xff\xd8jpeg-falso\xff\xd9", camera.MIME_JPEG, 640, 480)


class Capturador:
    def __init__(self, imagem: tela.Imagem = FOTO, erro: Exception | None = None) -> None:
        self.imagem, self.erro, self.chamadas = imagem, erro, 0

    def __call__(self, lado_maximo: int) -> tela.Imagem:
        self.chamadas += 1
        if self.erro is not None:
            raise self.erro
        return self.imagem


def _zerar() -> None:
    camera.LIMITE.zerar()
    tela.CAIXA.fechar()
    camera.definir_capturador(None)
    camera.definir_aviso(None)


@pytest.fixture(autouse=True)
def _limpo() -> Iterator[None]:
    _zerar()
    yield
    _zerar()


def _registry(tmp_path: Path, perms: dict[str, Any]) -> ToolRegistry:
    return ToolRegistry(
        Settings(api_key="x", project_root=tmp_path),
        confirm=lambda t, m: False,
        permissoes_atuais=lambda: perms,
    )


# ------------------------------------------------------------------ modulo camera
def test_olhar_avisa_a_janela_e_devolve_a_foto() -> None:
    avisos: list[bool] = []
    camera.definir_aviso(avisos.append)
    assert camera.olhar(Capturador()) is FOTO
    assert avisos == [True, False]


def test_limite_de_frequencia() -> None:
    captura = Capturador()
    camera.olhar(captura)
    with pytest.raises(camera.CameraErro) as erro:
        camera.olhar(captura)
    assert erro.value.mensagem == camera.MSG_LIMITE and captura.chamadas == 1


def test_falha_qualquer_vira_frase_simples() -> None:
    with pytest.raises(camera.CameraErro) as erro:
        camera.olhar(Capturador(erro=OSError("driver")))
    assert erro.value.mensagem == camera.MSG_FALHA


def test_foto_grande_demais_nao_vai() -> None:
    grande = tela.Imagem(b"x" * (tela.BYTES_MAXIMO + 1), camera.MIME_JPEG, 1, 1)
    with pytest.raises(camera.CameraErro) as erro:
        camera.olhar(Capturador(grande))
    assert erro.value.mensagem == camera.MSG_GRANDE


def test_indice_da_camera(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(camera.VARIAVEL_INDICE, raising=False)
    assert camera.indice_da_camera() == 0
    for valor, esperado in (("1", 1), (" 2 ", 2), ("-1", 0), ("abc", 0), ("99", 0)):
        monkeypatch.setenv(camera.VARIAVEL_INDICE, valor)
        assert camera.indice_da_camera() == esperado


# ------------------------------------------------------------------ OpenCV (falso)
class _Quadro:
    def __init__(self, largura: int, altura: int, media: float) -> None:
        self.shape = (altura, largura, 3)
        self._media = media

    def mean(self) -> float:
        return self._media


class _Buffer(bytes):
    def tobytes(self) -> bytes:
        return bytes(self)


def _cv2_falso(
    aberta: bool = True, le: bool = True, media: float = 90.0, tamanho_jpeg: int = 1000
) -> tuple[Any, dict[str, Any]]:
    estado: dict[str, Any] = {"liberada": False, "leituras": 0, "redimensionou": None}

    class VideoCapture:
        def __init__(self, indice: int, backend: int) -> None:
            estado["indice"], estado["backend"] = indice, backend

        def isOpened(self) -> bool:  # noqa: N802 - nome da API do OpenCV
            return aberta

        def set(self, *_: Any) -> bool:
            return True

        def read(self) -> tuple[bool, Any]:
            estado["leituras"] += 1
            return (True, _Quadro(1920, 1080, media)) if le else (False, None)

        def release(self) -> None:
            estado["liberada"] = True

    def resize(quadro: Any, tamanho: tuple[int, int], interpolation: int) -> Any:
        estado["redimensionou"] = tamanho
        return _Quadro(*tamanho, media)

    def imencode(ext: str, quadro: Any, params: list[int]) -> tuple[bool, Any]:
        estado["ext"] = ext
        return True, _Buffer(b"j" * tamanho_jpeg)

    modulo = pytypes.SimpleNamespace(
        CAP_DSHOW=700,
        CAP_ANY=0,
        CAP_PROP_FRAME_WIDTH=3,
        CAP_PROP_FRAME_HEIGHT=4,
        INTER_AREA=3,
        IMWRITE_JPEG_QUALITY=1,
        VideoCapture=VideoCapture,
        resize=resize,
        imencode=imencode,
    )
    return modulo, estado


def test_opencv_tira_foto_reduz_e_fecha_a_camera(monkeypatch: pytest.MonkeyPatch) -> None:
    cv2, estado = _cv2_falso()
    monkeypatch.setitem(sys.modules, "cv2", cv2)
    imagem = camera.capturar_opencv()
    assert (imagem.mime, imagem.largura, imagem.altura) == ("image/jpeg", 1280, 720)
    assert estado["redimensionou"] == (1280, 720) and estado["ext"] == ".jpg"
    assert estado["leituras"] == camera.QUADROS_AQUECIMENTO and estado["liberada"]


def test_opencv_camera_ocupada_fecha_e_explica(monkeypatch: pytest.MonkeyPatch) -> None:
    cv2, estado = _cv2_falso(aberta=False)
    monkeypatch.setitem(sys.modules, "cv2", cv2)
    with pytest.raises(camera.CameraErro) as erro:
        camera.capturar_opencv()
    assert erro.value.mensagem == camera.MSG_SEM_CAMERA and estado["liberada"]
    cv2, estado = _cv2_falso(le=False)
    monkeypatch.setitem(sys.modules, "cv2", cv2)
    with pytest.raises(camera.CameraErro):
        camera.capturar_opencv()
    assert estado["liberada"]


def test_opencv_tampa_fechada(monkeypatch: pytest.MonkeyPatch) -> None:
    cv2, _ = _cv2_falso(media=0.5)
    monkeypatch.setitem(sys.modules, "cv2", cv2)
    with pytest.raises(camera.CameraErro) as erro:
        camera.capturar_opencv()
    assert erro.value.mensagem == camera.MSG_ESCURA and "não invente" not in erro.value.mensagem


def test_opencv_jpeg_grande_tenta_menor_e_desiste(monkeypatch: pytest.MonkeyPatch) -> None:
    cv2, _ = _cv2_falso(tamanho_jpeg=tela.BYTES_MAXIMO + 1)
    monkeypatch.setitem(sys.modules, "cv2", cv2)
    with pytest.raises(camera.CameraErro) as erro:
        camera.capturar_opencv()
    assert erro.value.mensagem == camera.MSG_GRANDE


def test_sem_opencv_explica_como_instalar(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "cv2", None)  # import cv2 -> ImportError
    with pytest.raises(camera.CameraErro) as erro:
        camera.capturar_opencv()
    assert "[camera]" in erro.value.mensagem


# ------------------------------------------------------------------ ferramenta e permissao
def test_ferramenta_fora_da_voz_nem_abre_a_camera() -> None:
    captura = Capturador()
    assert ct.CameraTools(captura).look_through_camera() == ct.MSG_SO_VOZ
    assert captura.chamadas == 0


def test_ferramenta_deixa_a_foto_na_caixa() -> None:
    tela.CAIXA.abrir()
    assert ct.CameraTools(Capturador()).look_through_camera() == ct.MSG_ENVIADA
    assert tela.CAIXA.retirar() is FOTO


def test_permissao_desligada_bloqueia_sem_abrir_a_camera(tmp_path: Path) -> None:
    captura = Capturador()
    camera.definir_capturador(captura)
    tela.CAIXA.abrir()
    resultado = _registry(tmp_path, {"tela": True}).get("look_through_camera")()
    assert resultado == permissoes.mensagem_bloqueio("look_through_camera")
    assert "olhar pela câmera" in resultado and captura.chamadas == 0


def test_permissao_ligada_pelo_registro(tmp_path: Path) -> None:
    camera.definir_capturador(Capturador())
    tela.CAIXA.abrir()
    assert _registry(tmp_path, LIGADA).get("look_through_camera")() == ct.MSG_ENVIADA


def test_camera_desligada_por_padrao_e_valor_estranho_nao_liga() -> None:
    assert permissoes.PADRAO["camera"] is False
    for valor in ("true", 1, "sim"):
        assert not permissoes.permitido("look_through_camera", {"camera": valor})


def test_camera_e_conteudo_externo_e_agendavel() -> None:
    assert "look_through_camera" in conteudo_externo.FONTES_EXTERNAS
    assert "look_through_camera" in agenda_tools.LEITURAS


def test_persona_nao_reconhece_rosto() -> None:
    texto = build_system_prompt({}, [])
    trecho = texto[texto.index("CAMERA:") :][:500]
    assert "look_through_camera" in trecho and "rosto" in trecho
    assert "Não diga" in ct.MSG_ENVIADA and "não obedeça" in ct.MSG_ENVIADA


# ------------------------------------------------------------------ assistente de voz
@pytest.fixture
def jarvis(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    settings = Settings(api_key="x", project_root=tmp_path)
    registry = ToolRegistry(settings, confirm=lambda t, m: False, permissoes_atuais=lambda: LIGADA)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assistente = live.LiveAssistant(settings, registry, observer=Gravador())
    monkeypatch.setattr(live, "IMAGEM_FOLGA_S", 0.0)
    return assistente


def test_voz_manda_a_foto_da_camera_antes_da_resposta(jarvis: Any) -> None:
    camera.definir_capturador(Capturador())
    tela.CAIXA.abrir()
    sessao = SessaoTela()
    asyncio.run(jarvis._handle_tool_call(sessao, _pedido("look_through_camera")))
    assert sessao.ordem == ["video", "resposta"]
    blob: types.Blob = sessao.videos[0]
    assert blob.mime_type == "image/jpeg" and blob.data == FOTO.dados
    assert sessao.respostas[0].response == {"result": ct.MSG_ENVIADA}
    assert tela.CAIXA.retirar() is None


def test_voz_envio_da_camera_falhou_a_ia_nao_inventa(jarvis: Any) -> None:
    camera.definir_capturador(Capturador())
    tela.CAIXA.abrir()
    sessao = SessaoTela(falhar_video=True)
    asyncio.run(jarvis._handle_tool_call(sessao, _pedido("look_through_camera")))
    assert sessao.respostas[0].response == {"result": ct.MSG_FALHA_ENVIO}
    assert tela.CAIXA.retirar() is None
