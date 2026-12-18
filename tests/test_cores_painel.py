"""Cores do painel: escolha na engrenagem, validada e salva nas preferências."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from jarvis import config
from jarvis.config import Settings
from jarvis.ui import preferencias
from jarvis.ui.api_config import MSG_CORES, ApiJs, estado_config

ORB = Path(__file__).resolve().parents[1] / "src" / "jarvis" / "ui" / "orb.html"


@pytest.fixture
def pastas(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    projeto = tmp_path / "projeto"
    projeto.mkdir()
    monkeypatch.setattr(
        preferencias, "caminho_preferencias", lambda: tmp_path / "Jarvis" / "preferencias.json"
    )
    monkeypatch.setattr(config, "raiz_projeto", lambda: projeto)
    return projeto


def _settings() -> Settings:
    return Settings.from_env(exigir_chave=False)


def _api() -> ApiJs:
    return ApiJs(carregar_settings=_settings, abrir_url=lambda u: True, abrir_pasta=lambda p: True)


def test_padrao_e_automatica(pastas: Path) -> None:
    estado = estado_config(_settings())
    assert estado["cores_painel"] == "auto"
    ids = [c["id"] for c in estado["cores_paineis"]]
    assert ids[0] == "auto"
    assert {"petroleo", "brasil", "rubi", "grafite"} <= set(ids)


def test_ponte_salva_e_recusa(pastas: Path) -> None:
    api = _api()
    assert api.salvar_preferencias({"cores_painel": "brasil"})["ok"] is True
    assert preferencias.carregar()["cores_painel"] == "brasil"
    assert estado_config(_settings())["cores_painel"] == "brasil"
    for ruim in ("rosa-choque", "", None, 1, ["rubi"]):
        resposta = api.salvar_preferencias({"cores_painel": ruim})
        assert resposta == {"ok": False, "mensagem": MSG_CORES}
    assert preferencias.carregar()["cores_painel"] == "brasil"


def test_preferencia_corrompida_vira_automatica(pastas: Path) -> None:
    assert preferencias.atualizar({"cores_painel": "nao-existe"})
    assert estado_config(_settings())["cores_painel"] == "auto"


def test_toda_cor_existe_no_css_e_no_js() -> None:
    html = ORB.read_text(encoding="utf-8")
    for cor in preferencias.CORES_PAINEL:
        if cor == "auto":
            continue
        assert f'body[data-paleta="{cor}"]' in html or cor == "petroleo", cor
        assert re.search(rf"\n    {cor}: {{", html), cor
