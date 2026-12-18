"""Renovacao da sessao Live: GoAway e inatividade viram reconexao silenciosa com retomada."""

from __future__ import annotations

import asyncio
import datetime
import warnings
from pathlib import Path
from typing import Any

import pytest
from google.genai import types

from jarvis.assistants import live_assistant as live
from jarvis.config import Settings
from jarvis.tools import ToolRegistry


class Gravador:
    def __init__(self) -> None:
        self.estados: list[str] = []

    def on_state(self, state: str) -> None:
        self.estados.append(state)


class Relogio:
    def __init__(self) -> None:
        self.agora = 1000.0

    def __call__(self) -> float:
        return self.agora


def _jarvis(tmp_path: Path, **extra: Any) -> live.LiveAssistant:
    settings = Settings(api_key="x", project_root=tmp_path, **extra)
    registry = ToolRegistry(settings, confirm=lambda title, message: False)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return live.LiveAssistant(settings, registry, observer=Gravador())


# ------------------------------------------------------------------ classificacao
@pytest.mark.parametrize(
    "erro",
    [
        live.SessaoRenovada("x"),
        RuntimeError("1008 None. Session closed due to client inactivity."),
        RuntimeError(
            "1008 None. Connection aborted because the client failed to close the connection "
            "after receiving a GoAway signal"
        ),
        ExceptionGroup("tarefas", [live.SessaoRenovada("x")]),
        ExceptionGroup("tarefas", [ExceptionGroup("dentro", [RuntimeError("1008 GoAway")])]),
    ],
)
def test_renovacao_reconhecida(erro: BaseException) -> None:
    assert live._so_renovacao(erro)


@pytest.mark.parametrize(
    "erro",
    [
        ConnectionError("conexao caiu"),
        RuntimeError("1011 internal error"),
        RuntimeError("1008 policy violation"),
        ExceptionGroup("tarefas", [OSError("rede")]),
    ],
)
def test_queda_de_verdade_nao_e_renovacao(erro: BaseException) -> None:
    assert not live._so_renovacao(erro)


def test_segundos_do_goaway() -> None:
    assert live._segundos("12s", 5) == 12
    assert live._segundos("1.5s", 5) == 1.5
    assert live._segundos(datetime.timedelta(seconds=30), 5) == 30
    assert live._segundos(None, 5) == 5
    assert live._segundos("lixo", 5) == 5


# ------------------------------------------------------------------ reconexao
def test_renovacao_silenciosa_zera_quedas_e_nao_avisa(tmp_path: Path) -> None:
    jarvis = _jarvis(tmp_path)
    relogio = Relogio()
    jarvis._clock = relogio
    jarvis._marcar_conectado()
    relogio.agora += 600
    jarvis.failures = 2
    assert jarvis._renovacao_silenciosa(RuntimeError("1008 client inactivity"))
    assert jarvis.failures == 0  # a proxima sessao nao fala "a conexao caiu"
    assert "offline" not in jarvis.observer.estados  # type: ignore[attr-defined]


def test_renovacao_logo_depois_de_conectar_e_queda_normal(tmp_path: Path) -> None:
    jarvis = _jarvis(tmp_path)
    relogio = Relogio()
    jarvis._clock = relogio
    jarvis._marcar_conectado()
    relogio.agora += 1
    assert not jarvis._renovacao_silenciosa(live.SessaoRenovada("x"))
    assert not jarvis._renovacao_silenciosa(ConnectionError("x"))


def test_config_da_sessao_leva_o_handle(tmp_path: Path) -> None:
    jarvis = _jarvis(tmp_path)
    assert jarvis._config_da_sessao().session_resumption is not None
    assert jarvis._config_da_sessao().session_resumption.handle is None
    jarvis._handle_retomada = "h-123"
    assert jarvis._config_da_sessao().session_resumption.handle == "h-123"
    assert jarvis.config.session_resumption is None  # a base nao muda


class SessaoFalsa:
    def __init__(self, mensagens: list[Any]) -> None:
        self.mensagens = mensagens
        self.recebimentos = 0
        self.enviados: list[bytes] = []

    async def send_realtime_input(self, audio: types.Blob | None = None, **_: Any) -> None:
        if audio is not None:
            self.enviados.append(audio.data or b"")

    async def receive(self) -> Any:
        self.recebimentos += 1
        if self.recebimentos > 1:
            raise ConnectionError("fim do teste")
        for mensagem in self.mensagens:
            yield mensagem


def test_receive_guarda_handle_e_pede_renovacao(tmp_path: Path) -> None:
    jarvis = _jarvis(tmp_path)
    relogio = Relogio()
    jarvis._clock = relogio
    mensagens = [
        types.LiveServerMessage(
            session_resumption_update=types.LiveServerSessionResumptionUpdate(
                new_handle="h-1", resumable=True
            )
        ),
        types.LiveServerMessage(
            session_resumption_update=types.LiveServerSessionResumptionUpdate(
                new_handle="h-ruim", resumable=False
            )
        ),
        types.LiveServerMessage(go_away=types.LiveServerGoAway(time_left="10s")),
    ]
    with pytest.raises(ConnectionError):
        asyncio.run(jarvis._receive(SessaoFalsa(mensagens)))
    assert jarvis._handle_retomada == "h-1"
    assert jarvis._renovar_ate == pytest.approx(relogio.agora + 10 - live.RENOVAR_FOLGA_S)


def test_renova_quando_fica_quieto(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(live, "WATCHDOG_STEP_S", 0)
    jarvis = _jarvis(tmp_path)
    relogio = Relogio()
    jarvis._clock = relogio
    jarvis._renovar_ate = relogio.agora + 30
    jarvis.speaking = True
    voltas = {"n": 0}
    original = jarvis._ocupado_na_conversa

    def ocupado() -> bool:
        voltas["n"] += 1
        if voltas["n"] == 3:
            jarvis.speaking = False  # terminou de falar
        return original()

    jarvis._ocupado_na_conversa = ocupado  # type: ignore[method-assign]
    with pytest.raises(live.SessaoRenovada):
        asyncio.run(jarvis._renovar_quando_puder())
    assert voltas["n"] >= 3  # esperou ele terminar a fala


def test_renova_no_prazo_mesmo_ocupado(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(live, "WATCHDOG_STEP_S", 0)
    jarvis = _jarvis(tmp_path)
    relogio = Relogio()
    jarvis._clock = relogio
    jarvis._renovar_ate = relogio.agora - 1
    jarvis.speaking = True
    with pytest.raises(live.SessaoRenovada):
        asyncio.run(jarvis._renovar_quando_puder())


# ------------------------------------------------------------------ manter viva
def test_em_espera_manda_silencio_de_tempos_em_tempos(tmp_path: Path) -> None:
    jarvis = _jarvis(tmp_path)
    relogio = Relogio()
    jarvis._clock = relogio
    sessao = SessaoFalsa([])
    jarvis._ultimo_envio = relogio.agora
    asyncio.run(jarvis._manter_viva(sessao))
    assert sessao.enviados == []
    relogio.agora += live.MANTER_VIVA_S
    asyncio.run(jarvis._manter_viva(sessao))
    assert sessao.enviados == [bytes(live.MANTER_VIVA_BYTES)]
    asyncio.run(jarvis._manter_viva(sessao))
    assert len(sessao.enviados) == 1
