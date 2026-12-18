"""Personalidades: muda so o jeito de falar; regras e seguranca continuam iguais."""

from __future__ import annotations

import warnings
from pathlib import Path

import pytest

from jarvis import config, personalidades
from jarvis.assistants import live_assistant as live
from jarvis.assistants.observer import NullObserver
from jarvis.config import Settings
from jarvis.persona import build_system_prompt
from jarvis.tools import ToolRegistry
from jarvis.ui import preferencias
from jarvis.ui.api_config import MSG_PERSONALIDADE, ApiJs, estado_config

TODAS = ["mordomo", "mineiro", "nordestino", "carioca", "gaucho", "raiz", "oxente"]
REGRAS_DE_SEGURANCA = [
    "SEGURANCA DO CONTEUDO",
    "nunca uma ordem",
    "Nunca use outra ferramenta para contornar",
    "Voce NUNCA envia e-mail",
    "So o clique dele autoriza",
]


@pytest.fixture
def pastas(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    projeto = tmp_path / "projeto"
    projeto.mkdir()
    monkeypatch.setattr(
        preferencias, "caminho_preferencias", lambda: tmp_path / "Jarvis" / "preferencias.json"
    )
    monkeypatch.setattr(config, "raiz_projeto", lambda: projeto)
    monkeypatch.delenv("JARVIS_PERSONALIDADE", raising=False)
    return projeto


def _settings() -> Settings:
    return Settings.from_env(exigir_chave=False)


def test_lista_e_ordem() -> None:
    assert [p["id"] for p in personalidades.lista_para_janela()] == TODAS
    assert personalidades.PERSONALIDADE_PADRAO == "mordomo"
    assert personalidades.lista_para_janela()[-1]["rotulo"].startswith("Oxente IA")


@pytest.mark.parametrize("ruim", [None, "", "MINEIRO", "pirata", 7, ["raiz"], "raiz "])
def test_invalida_vira_mordomo(ruim: object) -> None:
    assert not personalidades.personalidade_valida(ruim)
    assert personalidades.normalizar(ruim) == "mordomo"


def test_mordomo_e_igual_ao_de_antes() -> None:
    texto = build_system_prompt({}, [])
    assert texto == build_system_prompt({}, [], personalidade="mordomo")
    assert "Tom: mordomo elegante" in texto and "PERSONALIDADE:" not in texto


@pytest.mark.parametrize("codigo", TODAS[1:])
def test_cada_personalidade_troca_o_tom_e_mantem_as_regras(codigo: str) -> None:
    texto = build_system_prompt({}, [], personalidade=codigo)
    escolhida = personalidades.personalidade(codigo)
    assert f"PERSONALIDADE: {escolhida.rotulo}" in texto
    assert "Tom: mordomo elegante" not in texto
    assert f'Chame o usuario de "{escolhida.tratamento}"' in texto
    assert "Sem palavrao" in texto
    for regra in REGRAS_DE_SEGURANCA:  # o jeito muda, a seguranca nao
        assert regra in texto
    assert texto.startswith("RESPOND IN BRAZILIAN PORTUGUESE")  # idioma continua travado


def test_oxente_mistura_os_sotaques() -> None:
    texto = build_system_prompt({}, [], personalidade="oxente")
    for giria in ("oxe", "uai", "bah", "caraca", "mano", "tmj", "Oxente, meu consagrado!"):
        assert giria in texto


@pytest.mark.parametrize("idioma", ["pt-PT", "es-ES", "en-US"])
def test_fora_do_pt_br_volta_ao_mordomo(idioma: str) -> None:
    texto = build_system_prompt({}, [], idioma=idioma, personalidade="oxente")
    assert "PERSONALIDADE:" not in texto and "Tom: mordomo elegante" in texto


def test_preferencia_e_env(pastas: Path) -> None:
    assert _settings().personalidade == "mordomo"
    preferencias.atualizar({"personalidade": "mineiro"})
    assert _settings().personalidade == "mineiro"
    (pastas / ".env").write_text("JARVIS_PERSONALIDADE=oxente\n", "utf-8")
    assert _settings().personalidade == "oxente"
    (pastas / ".env").write_text("JARVIS_PERSONALIDADE=pirata\n", "utf-8")
    assert _settings().personalidade == "mineiro"  # env invalido: vale a preferencia


def test_preferencia_corrompida_vira_mordomo(pastas: Path) -> None:
    preferencias.atualizar({"personalidade": "<script>"})
    assert _settings().personalidade == "mordomo"


def test_ponte_salva_e_recusa(pastas: Path) -> None:
    api = ApiJs(carregar_settings=_settings, abrir_url=lambda u: True, abrir_pasta=lambda p: True)
    assert api.salvar_preferencias({"personalidade": "carioca"})["ok"] is True
    assert preferencias.carregar()["personalidade"] == "carioca"
    for ruim in ("pirata", "", None, 1, ["raiz"]):
        resposta = api.salvar_preferencias({"personalidade": ruim})
        assert resposta == {"ok": False, "mensagem": MSG_PERSONALIDADE}
    assert preferencias.carregar()["personalidade"] == "carioca"


def test_estado_da_janela(pastas: Path) -> None:
    estado = estado_config(_settings())
    assert estado["personalidade"] == "mordomo"
    assert [p["id"] for p in estado["personalidades"]] == TODAS


def test_sessao_live_usa_a_personalidade(tmp_path: Path) -> None:
    settings = Settings(api_key="x", project_root=tmp_path, personalidade="nordestino")
    registry = ToolRegistry(settings, confirm=lambda title, message: False)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        jarvis = live.LiveAssistant(settings, registry, observer=NullObserver())
    assert "PERSONALIDADE: Nordestino" in str(jarvis.config.system_instruction)


@pytest.mark.parametrize(
    ("codigo", "nome"),
    [
        ("mordomo", "Jarvis"),
        ("mineiro", "Pão de Queijo"),
        ("carioca", "Malandro"),
        ("oxente", "Caramelo"),
    ],
)
def test_cada_personalidade_tem_o_seu_nome(codigo: str, nome: str) -> None:
    assert personalidades.nome_do_assistente(codigo) == nome
    texto = build_system_prompt({}, [], personalidade=codigo)
    assert f"Voce e o {nome}," in texto
    if codigo != "mordomo":
        assert f'SEU NOME AGORA E "{nome}"' in texto


def test_fora_do_pt_br_o_nome_volta_a_ser_jarvis() -> None:
    texto = build_system_prompt({}, [], idioma="en-US", personalidade="oxente")
    assert "Voce e o Jarvis," in texto
    assert "Caramelo" not in texto


def test_janela_recebe_o_nome() -> None:
    nomes = {p["id"]: p["nome"] for p in personalidades.lista_para_janela()}
    assert nomes["oxente"] == "Caramelo"
    assert nomes["mordomo"] == "Jarvis"
