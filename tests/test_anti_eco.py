"""Eco: depois de falar, o microfone fica surdo pela cauda do som; "anti-eco forte" p/ caixa."""

from __future__ import annotations

import asyncio
import warnings
from pathlib import Path
from typing import Any

import pytest
from google.genai import types

from jarvis import config
from jarvis.assistants import live_assistant as live
from jarvis.assistants.audio import CHUNK
from jarvis.assistants.observer import NullObserver
from jarvis.config import Settings
from jarvis.tools import ToolRegistry
from jarvis.ui import preferencias
from jarvis.ui.api_config import MSG_ANTI_ECO, ApiJs, estado_config


class Relogio:
    def __init__(self) -> None:
        self.agora = 100.0

    def __call__(self) -> float:
        return self.agora


class AudioFalso:
    def __init__(self, latencia: float = 0.0, entradas: list[bytes] | None = None) -> None:
        self.latencia = latencia
        self.entradas = entradas or []

    def latencia_saida(self) -> float:
        return self.latencia

    def open_mic(self) -> None:
        pass

    def close_mic(self) -> None:
        pass

    def read_mic(self) -> bytes:
        if not self.entradas:
            raise asyncio.CancelledError
        return self.entradas.pop(0)


def _jarvis(tmp_path: Path, **kwargs: Any) -> live.LiveAssistant:
    settings = Settings(api_key="x", project_root=tmp_path, **kwargs)
    registry = ToolRegistry(settings, confirm=lambda title, message: False)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        jarvis = live.LiveAssistant(settings, registry, observer=NullObserver())
    jarvis._clock = Relogio()  # type: ignore[assignment]
    return jarvis


def test_cauda_soma_a_latencia_da_placa(tmp_path: Path) -> None:
    jarvis = _jarvis(tmp_path)
    jarvis.audio = AudioFalso(latencia=0.3)  # type: ignore[assignment]
    assert jarvis._cauda_eco() == pytest.approx(0.3 + live.CAUDA_ECO_S)
    forte = _jarvis(tmp_path, anti_eco=True)
    forte.audio = AudioFalso(latencia=0.3)  # type: ignore[assignment]
    assert forte._cauda_eco() == pytest.approx(0.3 + live.CAUDA_ECO_FORTE_S)


@pytest.mark.parametrize("latencia", [-1.0, 99.0, float("nan")])
def test_latencia_estranha_nao_trava_o_microfone(tmp_path: Path, latencia: float) -> None:
    jarvis = _jarvis(tmp_path)
    jarvis.audio = AudioFalso(latencia=latencia)  # type: ignore[assignment]
    assert 0.0 <= jarvis._cauda_eco() <= 2.0 + live.CAUDA_ECO_S


def test_surdo_falando_e_na_cauda_depois(tmp_path: Path) -> None:
    jarvis = _jarvis(tmp_path)
    relogio: Relogio = jarvis._clock  # type: ignore[assignment]
    assert jarvis._ouvindo_agora()
    jarvis.speaking = True
    assert not jarvis._ouvindo_agora()
    jarvis.speaking = False
    jarvis._surdo_ate = relogio.agora + 0.5
    assert not jarvis._ouvindo_agora()  # a caixa ainda esta soando
    relogio.agora += 0.6
    assert jarvis._ouvindo_agora()


def test_com_fone_continua_dando_para_interromper(tmp_path: Path) -> None:
    jarvis = _jarvis(tmp_path, headphones=True)
    jarvis.speaking = True
    assert jarvis._ouvindo_agora()


def test_anti_eco_forte_fica_surdo_mesmo_marcado_fone(tmp_path: Path) -> None:
    jarvis = _jarvis(tmp_path, headphones=True, anti_eco=True)
    jarvis.speaking = True
    assert not jarvis._ouvindo_agora()


def test_anti_eco_deixa_o_comeco_da_fala_menos_sensivel(tmp_path: Path) -> None:
    vad = _jarvis(tmp_path, anti_eco=True).config.realtime_input_config
    assert (
        vad.automatic_activity_detection.start_of_speech_sensitivity
        == types.StartSensitivity.START_SENSITIVITY_LOW
    )


def test_microfone_manda_silencio_na_cauda(tmp_path: Path) -> None:
    voz = b"\x00\x30" * CHUNK
    jarvis = _jarvis(tmp_path)
    jarvis.audio = AudioFalso(entradas=[voz, voz])  # type: ignore[assignment]
    jarvis._surdo_ate = jarvis._clock() + 1.0
    enviados: list[bytes] = []

    class Sessao:
        async def send_realtime_input(self, *, audio: types.Blob) -> None:
            enviados.append(audio.data)

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(jarvis._listen(Sessao()))
    assert enviados == [bytes(len(voz))] * 2  # a propria voz na cauda nao volta para o Google


@pytest.fixture
def pastas(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    projeto = tmp_path / "projeto"
    projeto.mkdir()
    monkeypatch.setattr(
        preferencias, "caminho_preferencias", lambda: tmp_path / "Jarvis" / "preferencias.json"
    )
    monkeypatch.setattr(config, "raiz_projeto", lambda: projeto)
    monkeypatch.delenv("JARVIS_ANTI_ECO", raising=False)
    return projeto


def _settings() -> Settings:
    return Settings.from_env(exigir_chave=False)


def test_preferencia_env_e_ponte(pastas: Path) -> None:
    assert _settings().anti_eco is False
    api = ApiJs(carregar_settings=_settings, abrir_url=lambda u: True, abrir_pasta=lambda p: True)
    assert api.salvar_preferencias({"anti_eco": True})["ok"] is True
    assert _settings().anti_eco is True
    assert estado_config(_settings())["anti_eco"] is True
    for ruim in ("sim", 1, None):
        assert api.salvar_preferencias({"anti_eco": ruim}) == {
            "ok": False,
            "mensagem": MSG_ANTI_ECO,
        }
    (pastas / ".env").write_text("JARVIS_ANTI_ECO=nao\n", "utf-8")
    assert _settings().anti_eco is False
