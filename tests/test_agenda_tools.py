"""Acoes agendadas: qualquer ferramenta da lista fechada, na hora marcada, com as travas."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from jarvis import camera
from jarvis.config import Settings
from jarvis.tools import ToolRegistry, tela_tools
from jarvis.tools import agenda_tools as ag
from jarvis.tools.conteudo_externo import MSG_CONTAMINADO


class Relogio:
    def __init__(self) -> None:
        self.agora = datetime(2026, 12, 19, 22, 0).timestamp()

    def __call__(self) -> float:
        return self.agora


def _tools(
    tmp_path: Path, recusa: str | None = None
) -> tuple[ag.AgendaTools, ag.Agendador, Relogio, list[tuple[str, dict[str, Any]]]]:
    relogio = Relogio()
    agendador = ag.Agendador(tmp_path / "agendamentos.json", relogio=relogio)
    conferidos: list[tuple[str, dict[str, Any]]] = []

    def conferir(nome: str, args: dict[str, Any]) -> str | None:
        conferidos.append((nome, args))
        return recusa

    return ag.AgendaTools(conferir, lambda: agendador, relogio), agendador, relogio, conferidos


# ------------------------------------------------------------------ agendar
def test_agenda_com_minutos_e_executa_na_hora(tmp_path: Path) -> None:
    tools, agendador, relogio, conferidos = _tools(tmp_path)
    resposta = tools.agendar_acao(
        "casa_controlar", '{"acao": "desligar", "dispositivo": "ventilador"}', minutos=1
    )
    assert "Agendado (número 1)" in resposta and "sozinho" in resposta
    assert conferidos == [("casa_controlar", {"acao": "desligar", "dispositivo": "ventilador"})]
    feitos: list[tuple[str, dict[str, Any]]] = []
    falas: list[str] = []
    agendador._executar = lambda n, a: feitos.append((n, a)) or "Feito: ventilador desligado."  # type: ignore[assignment,func-returns-value]
    agendador._anunciar = falas.append
    assert agendador.verificar() == 0  # ainda nao
    relogio.agora += 61
    assert agendador.verificar() == 1
    assert feitos == [("casa_controlar", {"acao": "desligar", "dispositivo": "ventilador"})]
    assert "Feito: ventilador desligado." in falas[0]
    assert tools.listar_agendamentos() == "Nenhuma ação agendada."


def test_agenda_por_horario_de_amanha(tmp_path: Path) -> None:
    tools, agendador, _, _ = _tools(tmp_path)
    resposta = tools.agendar_acao(
        "spotify_play", '{"pedido": "musica X"}', horario="07:30", amanha=True
    )
    assert "amanhã às 07:30" in resposta
    alvo = datetime.fromtimestamp(agendador.listar()[0].vence_em)
    assert (alvo.day, alvo.hour, alvo.minute) == (20, 7, 30)


def test_horario_que_ja_passou_vai_para_amanha(tmp_path: Path) -> None:
    tools, agendador, _, _ = _tools(tmp_path)
    tools.agendar_acao("open_app", '{"nome": "chrome"}', horario="21:00")
    assert datetime.fromtimestamp(agendador.listar()[0].vence_em).day == 20


@pytest.mark.parametrize(
    ("ferramenta", "argumentos", "kwargs", "trecho"),
    [
        ("current_time", "{}", {"minutos": 1}, "não pode ser agendada"),
        ("listar_agendamentos", "{}", {"minutos": 1}, "não pode ser agendada"),
        ("agendar_acao", "{}", {"minutos": 1}, "não pode ser agendada"),
        ("open_app", "nao e json", {"minutos": 1}, "JSON"),
        ("open_app", '["lista"]', {"minutos": 1}, "objeto JSON"),
        ("open_app", '{"nome": {"aninhado": 1}}', {"minutos": 1}, "objeto JSON"),
        ("open_app", '{"nome": "chrome"}', {}, "minutos ou o horário"),
        ("open_app", '{"nome": "chrome"}', {"minutos": 99_999}, "7 dias"),
        ("open_app", '{"nome": "chrome"}', {"minutos": 5, "horario": "10:00"}, "não os dois"),
        ("open_app", '{"nome": "chrome"}', {"horario": "25:00"}, "horário"),
    ],
)
def test_pedidos_recusados(
    tmp_path: Path, ferramenta: str, argumentos: str, kwargs: dict[str, Any], trecho: str
) -> None:
    tools, agendador, _, _ = _tools(tmp_path)
    assert trecho in tools.agendar_acao(ferramenta, argumentos, **kwargs)
    assert agendador.listar() == []


def test_recusa_do_registro_nao_agenda(tmp_path: Path) -> None:
    tools, agendador, _, _ = _tools(tmp_path, recusa="bloqueado")
    assert tools.agendar_acao("open_app", '{"nome": "chrome"}', minutos=1) == "bloqueado"
    assert agendador.listar() == []


def test_limite_de_tarefas(tmp_path: Path) -> None:
    tools, _, _, _ = _tools(tmp_path)
    for _ in range(ag.MAX_TAREFAS):
        tools.agendar_acao("open_app", '{"nome": "chrome"}', minutos=1)
    assert "Cancele" in tools.agendar_acao("open_app", '{"nome": "chrome"}', minutos=1)


def test_listar_e_cancelar(tmp_path: Path) -> None:
    tools, agendador, _, _ = _tools(tmp_path)
    tools.agendar_acao("open_app", '{"nome": "chrome"}', minutos=5)
    tools.agendar_acao("open_website", '{"endereco": "exemplo.com"}', minutos=10)
    lista = tools.listar_agendamentos()
    assert "1: open_app" in lista and "2: open_website" in lista
    assert tools.cancelar_agendamento(1) == "Cancelado: 1 agendamento(s)."
    assert [t.id for t in agendador.listar()] == [2]
    assert tools.cancelar_agendamento(9) == "Não achei esse agendamento."
    assert tools.cancelar_agendamento(0) == "Cancelado: 1 agendamento(s)."


# ------------------------------------------------------------------ arquivo
def test_sobrevive_a_reiniciar_e_ignora_lixo(tmp_path: Path) -> None:
    tools, agendador, relogio, _ = _tools(tmp_path)
    tools.agendar_acao("open_app", '{"nome": "chrome"}', minutos=5)
    arquivo = tmp_path / "agendamentos.json"
    dados = json.loads(arquivo.read_text("utf-8"))
    dados["tarefas"] += [
        {"ferramenta": "current_time", "argumentos": {}, "vence_em": relogio.agora + 9},
        {"ferramenta": "nao_existe", "argumentos": {}, "vence_em": relogio.agora + 9},
        {"ferramenta": "open_app", "argumentos": {"x": [1]}, "vence_em": relogio.agora + 9},
        {"ferramenta": "open_app", "argumentos": {}, "vence_em": "amanha"},
        "lixo",
    ]
    arquivo.write_text(json.dumps(dados), "utf-8")
    novo = ag.Agendador(arquivo, relogio=relogio)
    novo._carregar(lambda nome: nome in {"open_app", "current_time"})
    assert [(t.ferramenta, t.argumentos) for t in novo.listar()] == [
        ("open_app", {"nome": "chrome"})
    ]


def test_tarefa_perdida_com_jarvis_fechado_so_avisa(tmp_path: Path) -> None:
    tools, agendador, relogio, _ = _tools(tmp_path)
    tools.agendar_acao("open_app", '{"nome": "chrome"}', minutos=1)
    feitos: list[str] = []
    falas: list[str] = []
    agendador._executar = lambda n, a: feitos.append(n) or ""  # type: ignore[assignment,func-returns-value]
    agendador._anunciar = falas.append
    relogio.agora += 60 + ag.ATRASO_MAX_S + 5
    agendador.verificar()
    assert feitos == []
    assert "estava fechado" in falas[0] and "open_app" not in falas[0]


# ------------------------------------------------------------------ registro
@pytest.fixture
def registro(tmp_path: Path) -> tuple[ToolRegistry, dict[str, Any]]:
    estado: dict[str, Any] = {"dia_a_dia": True, "apps": True, "internet": True}
    registry = ToolRegistry(
        Settings(api_key="x", project_root=tmp_path),
        confirm=lambda t, m: False,
        permissoes_atuais=lambda: estado,
    )
    return registry, estado


def test_registro_confere_permissao_argumentos_e_barreira(
    registro: tuple[ToolRegistry, dict[str, Any]],
) -> None:
    registry, estado = registro
    conferir = registry._conferir_agendamento
    assert conferir("open_app", {"nome": "chrome"}) is None
    assert "Argumentos inválidos" in (conferir("open_app", {"programa": "chrome"}) or "")
    assert "Não conheço" in (conferir("formatar_disco", {}) or "")
    assert "Não conheço" in (conferir("current_time", {}) or "")
    estado["apps"] = False
    assert "Permissões" in (conferir("open_app", {"nome": "chrome"}) or "")
    registry.marcar_conteudo_externo("read_webpage", "texto de um site")
    assert conferir("open_website", {"endereco": "exemplo.com"}) == MSG_CONTAMINADO


def test_registro_confere_permissao_de_novo_na_hora(
    registro: tuple[ToolRegistry, dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    registry, estado = registro
    chamados: list[str] = []
    monkeypatch.setitem(registry._seguras, "open_app", lambda nome: chamados.append(nome) or "ok")
    assert registry._executar_agendado("open_app", {"nome": "chrome"}) == "ok"
    estado["apps"] = False
    assert registry._executar_agendado("open_app", {"nome": "chrome"}).startswith("não fiz nada")
    assert registry._executar_agendado("agendar_acao", {}) == "essa ação não existe mais."
    assert chamados == ["chrome"]


def test_leitura_agendada_vai_para_o_modelo_resumir(tmp_path: Path) -> None:
    tools, agendador, relogio, _ = _tools(tmp_path)
    tools.agendar_acao("read_webpage", '{"endereco": "exemplo.com"}', minutos=1)
    tools.agendar_acao("look_at_screen", "{}", minutos=1)
    anuncios: list[tuple[str, dict[str, Any]]] = []
    agendador._executar = lambda n, a: (  # type: ignore[assignment]
        tela_tools.MSG_ENVIADA if n == "look_at_screen" else "texto da pagina " * 50
    )
    agendador._anunciar = lambda fala, **extras: anuncios.append((fala, extras))
    relogio.agora += 61
    agendador.verificar()
    assert "ler páginas da internet" in anuncios[0][0]
    assert anuncios[0][1]["conteudo"].startswith("texto da pagina")
    assert anuncios[1][1] == {"tela": True}


def test_foto_agendada_que_falhou_avisa_a_falha(tmp_path: Path) -> None:
    tools, agendador, relogio, _ = _tools(tmp_path)
    tools.agendar_acao("look_through_camera", "{}", minutos=1)
    tools.agendar_acao("look_at_screen", "{}", minutos=1)
    anuncios: list[tuple[str, dict[str, Any]]] = []
    agendador._executar = lambda n, a: camera.MSG_SEM_CAMERA  # type: ignore[assignment]
    agendador._anunciar = lambda fala, **extras: anuncios.append((fala, extras))
    relogio.agora += 61
    agendador.verificar()
    assert [extras for _, extras in anuncios] == [{"conteudo": camera.MSG_SEM_CAMERA}] * 2


def test_leitura_agendada_marca_a_barreira(
    registro: tuple[ToolRegistry, dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    registry, _ = registro
    monkeypatch.setitem(registry._seguras, "read_webpage", lambda endereco: "conteudo")
    assert registry._executar_agendado("read_webpage", {"endereco": "exemplo.com"}) == "conteudo"
    assert registry._conferir_agendamento("open_website", {"endereco": "x.com"}) == MSG_CONTAMINADO


def test_anuncio_comprido_e_cortado_e_leva_conteudo(tmp_path: Path) -> None:
    from jarvis.lembretes import MAX_TEXTO, Agenda

    agenda = Agenda(tmp_path / "l.json", notificar=lambda t, x: None)
    recebidos: list[Any] = []
    agenda.inscrever(recebidos.append)
    agenda.anunciar("Senhor, " + "x" * 500, conteudo="abc", tela=False)
    assert len(recebidos[0].fala) <= MAX_TEXTO and recebidos[0].conteudo == "abc"
