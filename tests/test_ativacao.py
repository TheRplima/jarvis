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
    assert len(detector.ouvidos) == ouvidos + 1  # acordado, ainda escuta (renova o teto)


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


def test_ocupado_dormindo_nao_acorda() -> None:
    """A resposta do Google ao resto de audio (janela ja fechada) nao reabre a janela.

    Era a cadeia da TV: janela fecha, o Google responde ao ultimo trecho, ele fala, e o
    "ocupado" reabria a janela 0,3 s depois, de novo e de novo.
    """
    ocupado = [False]
    portao, _, relogio = _portao(ocupado=ocupado)
    portao.processar(b"HJ", [b"HJ"])
    relogio.agora += 11
    assert portao.processar(b"a", [b"a"]) == ([], "dormiu")
    ocupado[0] = True  # ele respondendo ao resto da TV
    for _ in range(5):
        assert portao.processar(b"a", [b"a"]) == ([], "")
    assert not portao.acordado


def test_chamar_acorda_sem_palavra() -> None:
    """Lembrete anunciado, reconexao ou botao da tela: o senhor pode responder sem a palavra."""
    portao, detector, _ = _portao()
    portao.chamar()
    enviar, evento = portao.processar(b"a", [b"silencio"])
    assert (enviar, evento) == ([b"silencio"], "chamado")
    assert portao.acordado
    assert detector.ouvidos == []
    assert portao.nota is None


def test_chamar_acordado_renova_o_teto() -> None:
    """Lembrete aos 119 s de uma conversa: a resposta do senhor ainda cabe na janela."""
    portao, _, relogio = _portao()
    portao.processar(b"HJ", [b"HJ"])
    relogio.agora += 119
    portao.atividade()
    portao.chamar()
    assert portao.processar(b"a", [b"a"]) == ([b"a"], "")
    relogio.agora += 6  # 125 s da palavra, 6 s do chamado
    assert portao.processar(b"a", [b"a"]) == ([b"a"], "")


def test_dormir_cancela_chamado_pendente() -> None:
    portao, _, _ = _portao()
    portao.chamar()
    portao.dormir()  # ex.: mudo
    assert portao.processar(b"a", [b"a"]) == ([], "")


def test_teto_fecha_na_primeira_pausa_mesmo_com_fala() -> None:
    """TV falando sem parar: a transcricao adia a janela, mas o teto fecha mesmo assim."""
    ocupado = [False]
    portao, _, relogio = _portao(ocupado=ocupado)
    portao.processar(b"HJ", [b"HJ"])
    for _ in range(12):  # 12 x 9 s = 108 s de "conversa"
        relogio.agora += 9
        portao.atividade()
        assert portao.processar(b"a", [b"a"]) == ([b"a"], "")
    relogio.agora += 13  # passou dos 120 s
    portao.atividade()
    ocupado[0] = True  # ele no meio de uma resposta: nao corta
    assert portao.processar(b"a", [b"a"]) == ([b"a"], "")
    ocupado[0] = False  # primeira pausa
    assert portao.processar(b"a", [b"a"]) == ([], "dormiu")


def test_palavra_de_novo_renova_o_teto() -> None:
    portao, detector, relogio = _portao()
    portao.processar(b"HJ", [b"HJ"])
    relogio.agora += 100
    portao.atividade()
    assert portao.processar(b"HJ", [b"HJ"]) == ([b"HJ"], "renovou")
    reinicios = detector.reinicios
    relogio.agora += 50  # 150 s da primeira palavra, 50 s da segunda
    portao.atividade()
    assert portao.processar(b"a", [b"a"]) == ([b"a"], "")
    assert detector.reinicios == reinicios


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
        "JARVIS_ATIVACAO_SEGUIDAS",
        "JARVIS_JANELA_CONVERSA_S",
        "JARVIS_TETO_CONVERSA_S",
        "JARVIS_BIP_ATIVACAO",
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
        0.7,
        15.0,
    )
    assert (s.seguidas_ativacao, s.teto_conversa_s, s.bip_ativacao) == (1, 120.0, True)
    env = tmp_path / "proj.env"
    env.write_text(
        "JARVIS_PALAVRA_ATIVACAO=nao\nJARVIS_MODELO_ATIVACAO=C:/m/jarvis.onnx\n"
        "JARVIS_LIMIAR_ATIVACAO=2\nJARVIS_JANELA_CONVERSA_S=1\n"
        "JARVIS_ATIVACAO_SEGUIDAS=9\nJARVIS_TETO_CONVERSA_S=5\nJARVIS_BIP_ATIVACAO=nao\n",
        "utf-8",
    )
    s = Settings.from_env(env, exigir_chave=False, env_usuario=vazio, preferencias_arquivo=prefs)
    assert s.palavra_ativacao is False  # o .env manda
    assert s.modelo_ativacao == "C:/m/jarvis.onnx"
    assert s.limiar_ativacao == 0.95  # limitado
    assert s.janela_conversa_s == 5.0
    assert (s.seguidas_ativacao, s.teto_conversa_s, s.bip_ativacao) == (6, 30.0, False)


# --------------------------------------------------------------- detector (quadros)
class ModeloFalso:
    """Faz o papel do openWakeWord: devolve as notas da fila, uma por quadro de 1280."""

    def __init__(self, notas: list[float]) -> None:
        self.notas = list(notas)
        self.tamanhos: list[int] = []
        self.resets = 0

    def predict(self, amostras: Any) -> dict[str, float]:
        self.tamanhos.append(int(amostras.size))
        return {"hey_jarvis": self.notas.pop(0) if self.notas else 0.0}

    def reset(self) -> None:
        self.resets += 1


def _detector(notas: list[float], seguidas: int = 2) -> tuple[Any, ModeloFalso]:
    np = pytest.importorskip("numpy")
    detector = object.__new__(at.DetectorOpenWakeWord)
    detector._np = np
    detector.limiar = 0.7
    detector.seguidas = seguidas
    detector.ultima_nota = 0.0
    detector._resto = b""
    detector._acima = 0
    detector._pico = 0.0
    detector._desde_pico = 0
    detector._base_disparou = False
    detector.modo = "pessoal"
    detector.limiar_pessoal = 0.0
    detector.ultima_info = {}
    detector._ao_evento = None
    detector._anel = at.deque(maxlen=at.ANEL_QUADROS)
    detector._trava_anel = at.threading.Lock()
    detector._caminho_pessoal = None
    detector._pessoal = None
    detector._aquecendo = 0
    modelo = ModeloFalso(notas)
    detector._modelo = modelo
    return detector, modelo


def test_detector_junta_quadros_inteiros() -> None:
    detector, modelo = _detector([0.0] * 10)
    for _ in range(5):  # 5 x 512 = 2560 amostras = 2 quadros
        assert detector.detectou(bytes(1024)) is False
    assert modelo.tamanhos == [1280, 1280]


def test_detector_um_quadro_alto_nao_basta() -> None:
    detector, _ = _detector([0.95, 0.1, 0.9, 0.2])
    resultados = [detector.detectou(bytes(at.QUADRO_BYTES)) for _ in range(4)]
    assert resultados == [False] * 4


def test_detector_quadros_seguidos_disparam_e_guardam_a_nota() -> None:
    detector, _ = _detector([0.5, 0.75, 0.91, 0.3])
    resultados = [detector.detectou(bytes(at.QUADRO_BYTES)) for _ in range(3)]
    assert resultados == [False, False, True]
    assert detector.ultima_nota == pytest.approx(0.91)


def test_detector_registra_quase(caplog: pytest.LogCaptureFixture) -> None:
    detector, _ = _detector([0.5, 0.8, 0.3])
    with caplog.at_level("INFO", logger=at.logger.name):
        for _ in range(3):
            detector.detectou(bytes(at.QUADRO_BYTES))
    assert "quase (nota 0.80" in caplog.text


def test_bip_fora_do_windows_nao_faz_nada(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(at.sys, "platform", "linux")
    at.tocar_bip()  # sem erro e sem som


def test_bip_e_um_wav_valido() -> None:
    import io
    import wave

    with wave.open(io.BytesIO(at._gerar_bip())) as arquivo:
        assert arquivo.getframerate() == 22_050
        assert arquivo.getnframes() == int(22_050 * at.BIP_S)


def test_persona_ignora_tv_so_com_ativacao() -> None:
    from jarvis.persona import build_system_prompt

    assert "FALA QUE NAO E COM VOCE" in build_system_prompt({}, [], palavra_ativacao=True)
    assert "FALA QUE NAO E COM VOCE" not in build_system_prompt({}, [])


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


def test_chamar_antes_do_portao_fica_pendente(tmp_path: Path) -> None:
    """Reconexao: ele avisa em voz antes de o microfone (e o portao) comecar."""
    jarvis = _assistente(tmp_path)
    jarvis._detector = DetectorFalso()
    jarvis._chamar_ativacao()
    jarvis.audio = AudioFalso([b"aaaa", b"bbbb"])  # type: ignore[assignment]
    sessao = SessaoFalsa()
    with pytest.raises(ConnectionError):
        asyncio.run(jarvis._listen(sessao))
    assert sessao.enviados == [b"aaaa", b"bbbb"]
    assert jarvis.observer.estados[:2] == ["idle", "listening"]  # type: ignore[attr-defined]


def test_listen_bip_ao_ouvir_a_palavra(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    bips: list[int] = []
    monkeypatch.setattr(live, "tocar_bip", lambda: bips.append(1))
    jarvis = _assistente(tmp_path)
    jarvis._detector = DetectorFalso(gatilho=b"HJHJ")
    jarvis.audio = AudioFalso([b"aaaa", b"HJHJ", b"cccc"])  # type: ignore[assignment]
    with pytest.raises(ConnectionError):
        asyncio.run(jarvis._listen(SessaoFalsa()))
    assert bips == [1]


class DetectorComTrecho(DetectorFalso):
    """Como o openWakeWord com o aprendizado: guarda o audio e a nota do disparo."""

    ultima_info = {"nota": 0.9}

    def trecho(self) -> bytes:
        return b"".join(self.ouvidos[-3:])


def test_listen_passa_disparo_e_fim_da_janela_ao_aprendizado(tmp_path: Path) -> None:
    from jarvis.assistants import aprendizado_ativacao as ap

    jarvis = _assistente(tmp_path, janela_conversa_s=5.0)
    relogio = Relogio()
    jarvis._clock = relogio
    jarvis._detector = DetectorComTrecho(gatilho=b"HJHJ")
    eventos: list[str] = []

    class ColetorEspiao(ap.Coletor):
        def disparo(self, audio: bytes, info: dict[str, Any]) -> None:
            eventos.append(f"disparo {audio!r} {info['nota']}")

        def dormiu(self) -> None:
            eventos.append("dormiu")

        def fundo(self, trecho: Any) -> None:
            eventos.append("fundo")

    jarvis._coletor = ColetorEspiao(tmp_path / "ativ", sincrono=True)
    audio = AudioFalso([b"aaaa", b"HJHJ", b"bbbb", b"cccc"])
    original = audio.read_mic

    def ler() -> bytes:
        dado = original()
        if dado == b"cccc":
            relogio.agora += 6
        return dado

    audio.read_mic = ler  # type: ignore[method-assign]
    jarvis.audio = audio  # type: ignore[assignment]
    with pytest.raises(ConnectionError):
        asyncio.run(jarvis._listen(SessaoFalsa()))
    assert eventos == ["fundo", "disparo b'aaaaHJHJ' 0.9", "dormiu"]
