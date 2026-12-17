"""Idioma travado (padrao pt-BR, 4 opcoes) e modo "ambiente barulhento" (portao de ruido)."""

from __future__ import annotations

import os
import warnings
from pathlib import Path
from typing import Any

import pytest
from google.genai import types

from jarvis import config, idiomas
from jarvis.assistants import live_assistant as live
from jarvis.assistants.audio import CHUNK, MIC_RATE
from jarvis.assistants.observer import NullObserver
from jarvis.assistants.portao_ruido import LIMIAR_MIN, PortaoRuido
from jarvis.config import Settings
from jarvis.persona import build_system_prompt
from jarvis.tools import ToolRegistry
from jarvis.ui import preferencias
from jarvis.ui.api_config import MSG_BARULHO, MSG_IDIOMA, ApiJs

PASSO = CHUNK / MIC_RATE
PEDACO = b"\x01\x02" * CHUNK


@pytest.fixture
def pastas(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Path]:
    usuario = tmp_path / "AppData" / "Jarvis"
    projeto = tmp_path / "projeto"
    projeto.mkdir()
    monkeypatch.setattr(preferencias, "caminho_preferencias", lambda: usuario / "preferencias.json")
    monkeypatch.setattr(config, "raiz_projeto", lambda: projeto)
    for var in ("JARVIS_IDIOMA", "JARVIS_AMBIENTE_BARULHENTO"):
        monkeypatch.delenv(var, raising=False)
    return {"usuario": usuario, "projeto": projeto}


def _settings() -> Settings:
    return Settings.from_env(exigir_chave=False)


def _assistente(settings: Settings) -> live.LiveAssistant:
    registry = ToolRegistry(settings, confirm=lambda title, message: False)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return live.LiveAssistant(settings, registry, observer=NullObserver())


def _api() -> ApiJs:
    return ApiJs(carregar_settings=_settings, abrir_url=lambda u: True, abrir_pasta=lambda p: True)


# ------------------------------------------------------------------ idiomas
def test_quatro_idiomas_e_pt_br_primeiro() -> None:
    assert [i["id"] for i in idiomas.lista_para_janela()] == ["pt-BR", "pt-PT", "es-ES", "en-US"]
    assert idiomas.IDIOMA_PADRAO == "pt-BR"


@pytest.mark.parametrize("ruim", [None, "", "pt", "PT-BR", "fr-FR", 3, ["pt-BR"], "pt-BR\n"])
def test_idioma_invalido_vira_pt_br(ruim: object) -> None:
    assert not idiomas.idioma_valido(ruim)
    assert idiomas.normalizar(ruim) == "pt-BR"


def test_persona_trava_pt_br_no_comeco_e_no_fim() -> None:
    texto = build_system_prompt({}, [])
    trava = "YOU MUST RESPOND UNMISTAKABLY IN BRAZILIAN PORTUGUESE (pt-BR)"
    assert texto.startswith("RESPOND IN BRAZILIAN PORTUGUESE (pt-BR).")
    assert texto.count(trava) == 2 and texto.rstrip().endswith("in BRAZILIAN PORTUGUESE (pt-BR).")
    assert "Never guess another language" in texto
    assert "portugues do BRASIL" in texto and "ficheiro" in texto  # regra antiga continua


@pytest.mark.parametrize(
    ("codigo", "nome"),
    [
        ("pt-PT", "EUROPEAN PORTUGUESE (pt-PT)"),
        ("es-ES", "SPANISH (es-ES)"),
        ("en-US", "ENGLISH (en-US)"),
    ],
)
def test_persona_em_outro_idioma(codigo: str, nome: str) -> None:
    texto = build_system_prompt({}, [], idioma=codigo)
    assert texto.startswith(f"RESPOND IN {nome}.")
    assert texto.count(f"YOU MUST RESPOND UNMISTAKABLY IN {nome}") == 2
    assert "BRAZILIAN" not in texto
    assert "Nunca use portugues de Portugal" not in texto


def test_persona_com_idioma_estranho_fica_em_pt_br() -> None:
    assert build_system_prompt({}, [], idioma="klingon") == build_system_prompt({}, [])


# ------------------------------------------------------------------ configuracao
def test_padrao_pt_br_e_sem_barulho(pastas: dict[str, Path]) -> None:
    s = _settings()
    assert (s.idioma, s.ambiente_barulhento) == ("pt-BR", False)


def test_preferencias_escolhem_idioma_e_barulho(pastas: dict[str, Path]) -> None:
    assert preferencias.atualizar({"idioma": "es-ES", "ambiente_barulhento": True})
    s = _settings()
    assert (s.idioma, s.ambiente_barulhento) == ("es-ES", True)


def test_preferencia_corrompida_volta_ao_pt_br(pastas: dict[str, Path]) -> None:
    preferencias.atualizar({"idioma": "fr-FR", "ambiente_barulhento": "sim"})
    s = _settings()
    assert (s.idioma, s.ambiente_barulhento) == ("pt-BR", False)


def test_env_do_projeto_ganha(pastas: dict[str, Path]) -> None:
    preferencias.atualizar({"idioma": "es-ES", "ambiente_barulhento": False})
    (pastas["projeto"] / ".env").write_text(
        "JARVIS_IDIOMA=en-US\nJARVIS_AMBIENTE_BARULHENTO=sim\n", "utf-8"
    )
    s = _settings()
    assert (s.idioma, s.ambiente_barulhento) == ("en-US", True)
    os.environ.pop("JARVIS_IDIOMA", None)


def test_env_com_idioma_invalido_usa_a_preferencia(pastas: dict[str, Path]) -> None:
    preferencias.atualizar({"idioma": "pt-PT"})
    (pastas["projeto"] / ".env").write_text("JARVIS_IDIOMA=zz\n", "utf-8")
    assert _settings().idioma == "pt-PT"


# ------------------------------------------------------------------ ponte JS
def test_salvar_idioma_e_barulho(pastas: dict[str, Path]) -> None:
    api = _api()
    assert api.salvar_preferencias({"idioma": "en-US", "ambiente_barulhento": True})["ok"] is True
    prefs = preferencias.carregar()
    assert (prefs["idioma"], prefs["ambiente_barulhento"]) == ("en-US", True)
    assert _settings().idioma == "en-US"


@pytest.mark.parametrize("ruim", ["fr-FR", "", None, 1, ["pt-BR"], "pt-BR; rm -rf"])
def test_salvar_recusa_idioma_invalido(pastas: dict[str, Path], ruim: object) -> None:
    assert _api().salvar_preferencias({"idioma": ruim}) == {"ok": False, "mensagem": MSG_IDIOMA}
    assert "idioma" not in preferencias.carregar()


@pytest.mark.parametrize("ruim", ["sim", 1, None, "true"])
def test_salvar_recusa_barulho_invalido(pastas: dict[str, Path], ruim: object) -> None:
    resposta = _api().salvar_preferencias({"ambiente_barulhento": ruim})
    assert resposta == {"ok": False, "mensagem": MSG_BARULHO}


def test_estado_da_janela_traz_idioma_e_lista(pastas: dict[str, Path]) -> None:
    from jarvis.ui.api_config import estado_config

    estado = estado_config(_settings())
    assert estado["idioma"] == "pt-BR" and estado["ambiente_barulhento"] is False
    assert [i["id"] for i in estado["idiomas"]] == ["pt-BR", "pt-PT", "es-ES", "en-US"]


# ------------------------------------------------------------------ sessao Live
def test_sessao_manda_dica_de_idioma_e_persona_travada(tmp_path: Path) -> None:
    jarvis = _assistente(Settings(api_key="x", project_root=tmp_path, idioma="pt-BR"))
    assert jarvis.config.input_audio_transcription.language_codes == ["pt-BR"]
    instrucao = str(jarvis.config.system_instruction)
    assert "RESPOND IN BRAZILIAN PORTUGUESE (pt-BR)" in instrucao
    # Sem language_code na voz: os modelos de audio nativo recusam (erro 1007).
    assert jarvis.config.speech_config.language_code is None


def test_sessao_em_espanhol(tmp_path: Path) -> None:
    jarvis = _assistente(Settings(api_key="x", project_root=tmp_path, idioma="es-ES"))
    assert jarvis.config.input_audio_transcription.language_codes == ["es-ES"]
    assert "RESPOND IN SPANISH (es-ES)" in str(jarvis.config.system_instruction)


@pytest.mark.parametrize(
    "erro",
    [
        ConnectionError("received 1007 (invalid frame payload data) Unsupported language code"),
        ValueError("400 INVALID_ARGUMENT: language_codes is not supported for this model"),
    ],
)
def test_reconhece_recusa_da_dica_de_idioma(erro: BaseException) -> None:
    assert live._recusou_dica_idioma(erro)
    assert live._recusou_dica_idioma(ExceptionGroup("grupo", [erro]))  # noqa: F821


@pytest.mark.parametrize(
    "erro",
    [ConnectionError("1006 conexao caiu"), TimeoutError(), ValueError("API key not valid")],
)
def test_outras_quedas_nao_tiram_a_dica(erro: BaseException) -> None:
    assert not live._recusou_dica_idioma(erro)


def test_se_o_modelo_recusar_a_dica_reconecta_sem_ela(tmp_path: Path) -> None:
    import asyncio

    jarvis = _assistente(Settings(api_key="x", project_root=tmp_path))
    tentativas: list[Any] = []

    async def sessao_falsa() -> None:
        tentativas.append(jarvis.config.input_audio_transcription.language_codes)
        if len(tentativas) == 1:
            raise ConnectionError("1007 Unsupported language code 'pt-BR' for model")
        raise asyncio.CancelledError

    class _AudioFalso:
        def close(self) -> None:
            pass

    async def fechar() -> None:
        pass

    jarvis._session = sessao_falsa  # type: ignore[method-assign]
    jarvis.voice.close = fechar  # type: ignore[method-assign]
    live.AudioIO, original = (lambda: _AudioFalso()), live.AudioIO  # type: ignore[assignment]
    try:
        with pytest.raises(asyncio.CancelledError):
            asyncio.run(jarvis.run())
    finally:
        live.AudioIO = original  # type: ignore[misc]
    assert tentativas == [["pt-BR"], None]  # 2a tentativa ja sem a dica, sem esperar backoff
    assert "RESPOND IN BRAZILIAN PORTUGUESE" in str(jarvis.config.system_instruction)
    assert jarvis.failures == 0


def test_sensibilidade_so_baixa_no_ambiente_barulhento(tmp_path: Path) -> None:
    normal = _assistente(Settings(api_key="x", project_root=tmp_path))
    barulho = _assistente(Settings(api_key="x", project_root=tmp_path, ambiente_barulhento=True))
    vad_normal = normal.config.realtime_input_config.automatic_activity_detection
    vad_barulho = barulho.config.realtime_input_config.automatic_activity_detection
    assert vad_normal.start_of_speech_sensitivity is None
    assert vad_barulho.start_of_speech_sensitivity == types.StartSensitivity.START_SENSITIVITY_LOW
    assert vad_barulho.end_of_speech_sensitivity == types.EndSensitivity.END_SENSITIVITY_HIGH


# ------------------------------------------------------------------ portao de ruido
def _ruido(portao: PortaoRuido, nivel: float, vezes: int) -> list[list[bytes]]:
    return [portao.processar(PEDACO, nivel) for _ in range(vezes)]


def test_ruido_de_fundo_vira_silencio() -> None:
    portao = PortaoRuido(PASSO)
    for saida in _ruido(portao, 0.005, 100):
        assert saida == [bytes(len(PEDACO))]
    assert not portao.aberto


def test_voz_abre_e_manda_o_comeco_guardado() -> None:
    portao = PortaoRuido(PASSO)
    _ruido(portao, 0.004, 50)
    saida = portao.processar(b"VOZ!" * (CHUNK // 2), 0.08)
    assert portao.aberto
    assert saida[-1] == b"VOZ!" * (CHUNK // 2)
    assert len(saida) == 1 + round(0.25 / PASSO)  # 250 ms de "comeco" + o pedaco atual


def test_segura_aberto_um_pouco_depois_da_voz() -> None:
    portao = PortaoRuido(PASSO)
    _ruido(portao, 0.004, 30)
    portao.processar(PEDACO, 0.08)
    segura = round(0.7 / PASSO)
    for saida in _ruido(portao, 0.004, segura):
        assert saida == [PEDACO]  # fim da palavra passa inteiro
    assert portao.processar(PEDACO, 0.004) == [bytes(len(PEDACO))]


def test_tv_alta_sobe_o_piso_e_voz_normal_nao_abre_com_ruido_parecido() -> None:
    portao = PortaoRuido(PASSO)
    _ruido(portao, 0.03, 400)  # TV alta direto por ~13 s
    assert portao.piso > 0.02
    assert portao.processar(PEDACO, 0.03) == [bytes(len(PEDACO))]  # a TV ja virou "fundo"
    assert portao.processar(PEDACO, 0.04) == [bytes(len(PEDACO))]  # parecido com a TV: nao abre
    assert portao.processar(PEDACO, 0.2)[-1] == PEDACO  # voz bem acima: abre


def test_som_muito_baixo_nunca_abre() -> None:
    portao = PortaoRuido(PASSO)
    _ruido(portao, 0.0, 200)
    assert portao.processar(PEDACO, LIMIAR_MIN * 0.9) == [bytes(len(PEDACO))]


@pytest.mark.parametrize("nivel", [-5.0, float("nan"), 99.0])
def test_nivel_estranho_nao_quebra(nivel: float) -> None:
    portao = PortaoRuido(PASSO)
    saida = portao.processar(PEDACO, nivel)
    assert all(len(p) == len(PEDACO) for p in saida)


def test_reiniciar_fecha_e_esquece() -> None:
    portao = PortaoRuido(PASSO)
    _ruido(portao, 0.004, 20)
    portao.processar(PEDACO, 0.1)
    portao.reiniciar()
    assert not portao.aberto
    assert portao.processar(PEDACO, 0.1) == [PEDACO]  # nada guardado de antes


def test_fala_que_vai_e_volta_nao_sobe_o_piso() -> None:
    portao = PortaoRuido(PASSO)
    for _ in range(10):  # 10 frases de ~1 s com ~1 s de pausa
        _ruido(portao, 0.08, 30)
        _ruido(portao, 0.004, 30)
    assert portao.piso < 0.01
    assert portao.processar(PEDACO, 0.05)[-1] == PEDACO  # voz normal continua abrindo


def test_microfone_no_modo_barulhento_manda_silencio_no_ruido(tmp_path: Path) -> None:
    import asyncio

    settings = Settings(api_key="x", project_root=tmp_path, ambiente_barulhento=True)
    jarvis = _assistente(settings)
    ruido = b"\x10\x00" * CHUNK  # nivel baixo
    voz = b"\x00\x30" * CHUNK  # nivel alto
    entradas = [ruido] * 20 + [voz] * 3

    class _Audio:
        def open_mic(self) -> None:
            pass

        def close_mic(self) -> None:
            pass

        def read_mic(self) -> bytes:
            if not entradas:
                raise asyncio.CancelledError
            return entradas.pop(0)

    enviados: list[bytes] = []

    class _Sessao:
        async def send_realtime_input(self, *, audio: types.Blob) -> None:
            enviados.append(audio.data)

    jarvis.audio = _Audio()  # type: ignore[assignment]
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(jarvis._listen(_Sessao()))
    silencio = bytes(len(ruido))
    assert enviados[:20] == [silencio] * 20  # o ruido nao chega ao Google
    assert voz in enviados and enviados.count(ruido) == round(0.25 / PASSO)  # comeco guardado
