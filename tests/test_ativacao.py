"""Palavra de ativacao: o portao (sem openWakeWord) e a ligacao com o LiveAssistant."""

from __future__ import annotations

import asyncio
import json
import warnings
from pathlib import Path
from typing import Any

import pytest
from google.genai import types

from jarvis.assistants import ativacao as at
from jarvis.assistants import live_assistant as live
from jarvis.config import Settings
from jarvis.tools import ToolRegistry

PASSO = 512 / 16_000  # 32 ms por pedaco


class DetectorFalso:
    """Dispara quando o pedaco e exatamente ``gatilho``."""

    def __init__(self, gatilho: bytes = b"HJ") -> None:
        self.gatilho = gatilho
        self.ouvidos: list[bytes] = []
        self.reinicios = 0

    def detectou(self, pcm: bytes) -> bool:
        self.ouvidos.append(pcm)
        return pcm == self.gatilho

    def reiniciar(self) -> None:
        self.reinicios += 1


class Relogio:
    def __init__(self) -> None:
        self.agora = 100.0

    def __call__(self) -> float:
        return self.agora


def _portao(
    detector: DetectorFalso | None = None, ocupado: list[bool] | None = None
) -> tuple[at.PortaoAtivacao, DetectorFalso, Relogio]:
    detector = detector or DetectorFalso()
    relogio = Relogio()
    estado = ocupado if ocupado is not None else [False]
    portao = at.PortaoAtivacao(
        detector, PASSO, janela_s=10.0, ocupado=lambda: estado[0], relogio=relogio
    )
    return portao, detector, relogio


# ----------------------------------------------------------------------- portao
def test_dormindo_nada_vai_ao_google() -> None:
    portao, detector, _ = _portao()
    for _ in range(5):
        assert portao.processar(b"aa", [b"aa"]) == ([], "")
    assert not portao.acordado
    assert len(detector.ouvidos) == 5


def test_palavra_acorda_e_manda_o_audio_guardado() -> None:
    portao, detector, _ = _portao()
    portao.processar(b"p1", [b"p1"])
    portao.processar(b"p2", [b"p2"])
    enviar, evento = portao.processar(b"HJ", [b"HJ"])
    assert evento == "acordou"
    assert enviar == [b"p1", b"p2", b"HJ"]  # o comeco da frase vai junto
    assert portao.acordado
    assert detector.reinicios >= 1  # nao dispara de novo com o mesmo audio


def test_audio_guardado_tem_limite() -> None:
    portao, _, _ = _portao()
    maximo = round(at.PRE_S / PASSO)
    for i in range(maximo + 20):
        portao.processar(bytes([i % 256]) * 2, [])
    enviar, _ = portao.processar(b"HJ", [b"HJ"])
    assert len(enviar) == maximo


def test_acordado_repassa_o_que_iria_ao_google() -> None:
    portao, detector, _ = _portao()
    portao.processar(b"HJ", [b"HJ"])
    ouvidos = len(detector.ouvidos)
    assert portao.processar(b"xx", [b"yy", b"zz"]) == ([b"yy", b"zz"], "")
    assert len(detector.ouvidos) == ouvidos  # acordado, o detector descansa


def test_janela_fecha_depois_do_silencio() -> None:
    portao, _, relogio = _portao()
    portao.processar(b"HJ", [b"HJ"])
    relogio.agora += 9.9
    assert portao.processar(b"a", [b"a"]) == ([b"a"], "")
    relogio.agora += 0.2
    assert portao.processar(b"a", [b"a"]) == ([], "dormiu")
    assert not portao.acordado
    assert portao.processar(b"a", [b"a"]) == ([], "")


def test_atividade_adia_o_fechamento() -> None:
    portao, _, relogio = _portao()
    portao.processar(b"HJ", [b"HJ"])
    relogio.agora += 8
    portao.atividade()  # o senhor continuou falando
    relogio.agora += 8
    assert portao.processar(b"a", [b"a"]) == ([b"a"], "")


def test_ocupado_segura_a_janela_aberta() -> None:
    ocupado = [False]
    portao, _, relogio = _portao(ocupado=ocupado)
    portao.processar(b"HJ", [b"HJ"])
    ocupado[0] = True  # ele respondendo por muito tempo
    relogio.agora += 60
    assert portao.processar(b"a", [b"s"]) == ([b"s"], "")
    ocupado[0] = False
    relogio.agora += 9
    assert portao.processar(b"a", [b"s"]) == ([b"s"], "")  # conta do fim da resposta
    relogio.agora += 2
    assert portao.processar(b"a", [b"s"])[1] == "dormiu"


def test_ocupado_acorda_sem_palavra() -> None:
    """Lembrete anunciado ou reconexao: ele fala sozinho e o senhor pode responder."""
    ocupado = [True]
    portao, detector, _ = _portao(ocupado=ocupado)
    enviar, evento = portao.processar(b"a", [b"silencio"])
    assert (enviar, evento) == ([b"silencio"], "acordou")
    assert detector.ouvidos == []


def test_detector_com_erro_continua_dormindo() -> None:
    class Quebrado(DetectorFalso):
        def detectou(self, pcm: bytes) -> bool:
            raise RuntimeError("onnx caiu")

    portao, _, _ = _portao(detector=Quebrado())
    assert portao.processar(b"a", [b"a"]) == ([], "")
    assert not portao.acordado


def test_dormir_esquece_o_audio_guardado() -> None:
    portao, _, _ = _portao()
    portao.processar(b"segredo", [])
    portao.dormir()
    enviar, _ = portao.processar(b"HJ", [b"HJ"])
    assert enviar == [b"HJ"]


def test_detector_sem_openwakeword_da_erro_claro(monkeypatch: pytest.MonkeyPatch) -> None:
    import builtins

    original = builtins.__import__

    def sem_oww(nome: str, *args: Any, **kwargs: Any) -> Any:
        if nome.startswith("openwakeword"):
            raise ImportError(nome)
        return original(nome, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", sem_oww)
    with pytest.raises(at.ErroAtivacao, match="ativacao"):
        at.DetectorOpenWakeWord()


# ------------------------------------------------------------------ configuracao
def test_configuracao_da_ativacao(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for var in (
        "JARVIS_PALAVRA_ATIVACAO",
        "JARVIS_MODELO_ATIVACAO",
        "JARVIS_LIMIAR_ATIVACAO",
        "JARVIS_JANELA_CONVERSA_S",
    ):
        monkeypatch.delenv(var, raising=False)
    vazio = tmp_path / "vazio.env"
    vazio.write_text("", "utf-8")
    prefs = tmp_path / "prefs.json"
    prefs.write_text(json.dumps({"palavra_ativacao": True}), "utf-8")
    s = Settings.from_env(vazio, exigir_chave=False, env_usuario=vazio, preferencias_arquivo=prefs)
    assert s.palavra_ativacao is True
    assert (s.modelo_ativacao, s.limiar_ativacao, s.janela_conversa_s) == (
        "hey_jarvis",
        0.5,
        15.0,
    )
    env = tmp_path / "proj.env"
    env.write_text(
        "JARVIS_PALAVRA_ATIVACAO=nao\nJARVIS_MODELO_ATIVACAO=C:/m/jarvis.onnx\n"
        "JARVIS_LIMIAR_ATIVACAO=2\nJARVIS_JANELA_CONVERSA_S=1\n",
        "utf-8",
    )
    s = Settings.from_env(env, exigir_chave=False, env_usuario=vazio, preferencias_arquivo=prefs)
    assert s.palavra_ativacao is False  # o .env manda
    assert s.modelo_ativacao == "C:/m/jarvis.onnx"
    assert s.limiar_ativacao == 0.95  # limitado
    assert s.janela_conversa_s == 5.0


# ------------------------------------------------------------------ LiveAssistant
class Gravador:
    def __init__(self) -> None:
        self.estados: list[str] = []

    def on_state(self, state: str) -> None:
        self.estados.append(state)

    def on_level(self, level: float) -> None:
        pass


class AudioFalso:
    def __init__(self, blocos: list[bytes]) -> None:
        self.blocos = list(blocos)

    def open_mic(self) -> None:
        pass

    def read_mic(self) -> bytes:
        if not self.blocos:
            raise ConnectionError("fim do teste")
        return self.blocos.pop(0)

    def close_mic(self) -> None:
        pass


class SessaoFalsa:
    def __init__(self) -> None:
        self.enviados: list[Any] = []

    async def send_realtime_input(
        self, audio: types.Blob | None = None, audio_stream_end: bool | None = None
    ) -> None:
        if audio_stream_end:
            self.enviados.append("FIM")
        else:
            assert audio is not None
            self.enviados.append(audio.data)


def _assistente(tmp_path: Path, **extra: Any) -> live.LiveAssistant:
    settings = Settings(api_key="x", project_root=tmp_path, palavra_ativacao=True, **extra)
    registry = ToolRegistry(settings, confirm=lambda title, message: False)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return live.LiveAssistant(settings, registry, observer=Gravador())


def test_listen_so_envia_depois_da_palavra(tmp_path: Path) -> None:
    jarvis = _assistente(tmp_path)
    jarvis._detector = DetectorFalso(gatilho=b"HJHJ")
    jarvis.audio = AudioFalso([b"aaaa", b"bbbb", b"HJHJ", b"cccc"])  # type: ignore[assignment]
    sessao = SessaoFalsa()
    with pytest.raises(ConnectionError):
        asyncio.run(jarvis._listen(sessao))
    assert sessao.enviados == [b"aaaa", b"bbbb", b"HJHJ", b"cccc"]
    estados = jarvis.observer.estados  # type: ignore[attr-defined]
    assert estados[:2] == ["idle", "listening"]


def test_listen_sem_palavra_nao_envia_nada(tmp_path: Path) -> None:
    jarvis = _assistente(tmp_path)
    jarvis._detector = DetectorFalso()
    jarvis.audio = AudioFalso([b"aaaa"] * 10)  # type: ignore[assignment]
    sessao = SessaoFalsa()
    with pytest.raises(ConnectionError):
        asyncio.run(jarvis._listen(sessao))
    assert sessao.enviados == []


def test_listen_janela_fecha_com_fim_do_audio(tmp_path: Path) -> None:
    jarvis = _assistente(tmp_path, janela_conversa_s=5.0)
    relogio = Relogio()
    jarvis._clock = relogio
    jarvis._detector = DetectorFalso(gatilho=b"HJHJ")
    blocos = [b"HJHJ", b"aaaa", b"bbbb"]
    audio = AudioFalso(blocos)
    original = audio.read_mic

    def ler() -> bytes:
        dado = original()
        if dado == b"bbbb":
            relogio.agora += 6  # silencio longo
        return dado

    audio.read_mic = ler  # type: ignore[method-assign]
    jarvis.audio = audio  # type: ignore[assignment]
    sessao = SessaoFalsa()
    with pytest.raises(ConnectionError):
        asyncio.run(jarvis._listen(sessao))
    assert sessao.enviados == [b"HJHJ", b"aaaa", "FIM"]
    assert jarvis.observer.estados[-1] == "idle"  # type: ignore[attr-defined]


def test_listen_mudo_com_ativacao_nao_manda_nem_silencio(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    jarvis = _assistente(tmp_path)
    jarvis._detector = DetectorFalso(gatilho=b"HJHJ")
    jarvis.audio = AudioFalso([b"HJHJ", b"aaaa"])  # type: ignore[assignment]
    monkeypatch.setattr(live.mudo, "ativo", lambda: True)
    sessao = SessaoFalsa()
    with pytest.raises(ConnectionError):
        asyncio.run(jarvis._listen(sessao))
    assert sessao.enviados == []


def test_listen_sem_detector_volta_a_ouvir_tudo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def falha(*args: Any, **kwargs: Any) -> Any:
        raise at.ErroAtivacao("sem pacote")

    monkeypatch.setattr(live, "DetectorOpenWakeWord", falha)
    jarvis = _assistente(tmp_path)
    jarvis.audio = AudioFalso([b"aaaa"])  # type: ignore[assignment]
    sessao = SessaoFalsa()
    with pytest.raises(ConnectionError):
        asyncio.run(jarvis._listen(sessao))
    assert sessao.enviados == [b"aaaa"]
    assert jarvis._detector_falhou


def test_listen_desligada_nao_carrega_detector(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def nao_pode(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("nao devia carregar")

    monkeypatch.setattr(live, "DetectorOpenWakeWord", nao_pode)
    jarvis = _assistente(tmp_path)
    jarvis.settings = Settings(api_key="x", project_root=tmp_path)
    jarvis.audio = AudioFalso([b"aaaa"])  # type: ignore[assignment]
    sessao = SessaoFalsa()
    with pytest.raises(ConnectionError):
        asyncio.run(jarvis._listen(sessao))
    assert sessao.enviados == [b"aaaa"]
