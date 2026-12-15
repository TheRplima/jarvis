"""Testes da voz mais natural (agente E): buffer de reproducao, teste de som e persona falada.

- ``buffer_fala``: bytes/ms, alinhamento de amostras, fade-in, taxa do mime;
- ``LiveAssistant._speak`` com uma placa de som falsa que consome em tempo real e uma fonte
  de audio irregular (pedacos atrasados): sem "buracos" depois do pre-buffer;
- interrupcao e fim de fala limpam o buffer; pedaco impar nunca desalinha o audio;
- ``ApiJs.testar_som`` (normal, sem amostra, sem placa, clique duplo, mudo durante o teste);
- persona com as regras de fala.
"""

from __future__ import annotations

import array
import asyncio
import logging
import threading
import time
import warnings
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from google.genai import types

from jarvis import mudo
from jarvis.assistants import buffer_fala
from jarvis.assistants import live_assistant as live
from jarvis.assistants.observer import NullObserver
from jarvis.config import PREBUFFER_MAX_MS, Settings
from jarvis.persona import build_system_prompt
from jarvis.tools import ToolRegistry
from jarvis.ui.api_config import (
    MSG_SOM_FALHOU,
    MSG_SOM_OUVIU,
    MSG_SOM_SEM_AMOSTRA,
    MSG_SOM_TOCANDO,
    ApiJs,
)

BYTES_POR_S = 48_000  # PCM16 mono 24 kHz
PEDACO_40MS = b"\x10\x05" * 960  # audio "de verdade" (nunca e silencio)
TOLERANCIA_BURACO_S = 0.008


# ------------------------------------------------------------------ buffer_fala
def test_bytes_de_ms_e_ms_de_bytes() -> None:
    assert buffer_fala.bytes_de_ms(1000) == BYTES_POR_S
    assert buffer_fala.bytes_de_ms(160) == 7_680
    assert buffer_fala.bytes_de_ms(0) == 0
    assert buffer_fala.bytes_de_ms(-50) == 0
    assert buffer_fala.bytes_de_ms(0.03) % 2 == 0  # sempre par
    assert buffer_fala.ms_de_bytes(48_000) == pytest.approx(1000)


def test_alinhar_guarda_byte_solto_para_o_proximo_pedaco() -> None:
    parte, sobra = buffer_fala.alinhar(b"", b"\x01\x02\x03")
    assert (parte, sobra) == (b"\x01\x02", b"\x03")
    parte, sobra = buffer_fala.alinhar(sobra, b"\x04\x05\x06\x07")
    assert (parte, sobra) == (b"\x03\x04\x05\x06", b"\x07")
    assert buffer_fala.alinhar(b"", b"") == (b"", b"")


def test_suavizar_inicio_faz_rampa_sem_mexer_no_resto() -> None:
    amostras = array.array("h", [10_000] * 1000)
    dados = amostras.tobytes()
    suave = buffer_fala.suavizar_inicio(dados)
    saida = array.array("h")
    saida.frombytes(suave)
    rampa = int(buffer_fala.TAXA_SAIDA * buffer_fala.FADE_IN_MS / 1000)
    assert len(suave) == len(dados)
    assert saida[0] == 0
    assert all(saida[i] <= saida[i + 1] for i in range(rampa))  # sobe sem pulo
    assert list(saida[rampa:]) == [10_000] * (1000 - rampa)
    assert buffer_fala.suavizar_inicio(b"") == b""
    assert buffer_fala.suavizar_inicio(b"\x01") == b"\x01"  # meia amostra: nada a fazer


def test_taxa_do_mime() -> None:
    assert buffer_fala.taxa_do_mime("audio/pcm;rate=24000") == 24_000
    assert buffer_fala.taxa_do_mime("audio/pcm; RATE = 16000") == 16_000
    assert buffer_fala.taxa_do_mime("audio/pcm") is None
    assert buffer_fala.taxa_do_mime(None) is None
    assert buffer_fala.taxa_do_mime(24000) is None


# ------------------------------------------------------------------ config
def test_prebuffer_padrao_e_limites(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    arquivo = tmp_path / ".env"
    arquivo.write_text("GEMINI_API_KEY=abc123\n", encoding="utf-8")
    assert Settings.from_env(arquivo).audio_prebuffer_ms == 160
    for valor, esperado in (("200", 200), ("0", 0), ("-5", 0), ("99999", PREBUFFER_MAX_MS)):
        monkeypatch.setenv("JARVIS_PREBUFFER_MS", valor)
        assert Settings.from_env(arquivo).audio_prebuffer_ms == esperado
    monkeypatch.setenv("JARVIS_PREBUFFER_MS", "lixo")
    assert Settings.from_env(arquivo).audio_prebuffer_ms == 160


# ------------------------------------------------------------------ placa de som falsa
class PlacaFalsa:
    """Alto-falante que consome em TEMPO REAL, com ~40 ms de buffer (como uma placa de som).

    ``write_speaker`` bloqueia ate sobrar so o buffer, como o PyAudio. Se a placa ficou sem
    dados antes de uma escrita, registra um "buraco" (a voz engasgaria).
    """

    BUFFER_S = 0.04

    def __init__(self) -> None:
        self.trava = threading.Lock()
        self.fim: float | None = None
        self.escritas: list[tuple[bytes, float]] = []  # (dados, buraco antes desta escrita)

    def open_speaker(self) -> None:
        pass

    def close_speaker(self) -> None:
        pass

    def write_speaker(self, data: bytes) -> None:
        with self.trava:
            agora = time.monotonic()
            buraco = 0.0
            if self.fim is not None and agora > self.fim + TOLERANCIA_BURACO_S:
                buraco = agora - self.fim
            self.fim = max(agora, self.fim or agora) + len(data) / BYTES_POR_S
            self.escritas.append((data, buraco))
            espera = self.fim - self.BUFFER_S - agora
        if espera > 0:
            time.sleep(espera)

    # -------------------------------------------------------------- medidas
    def reais(self) -> list[int]:
        """Indices das escritas com audio de verdade (nao silencio)."""
        return [i for i, (d, _) in enumerate(self.escritas) if any(d)]

    def falhas_no_meio(self) -> tuple[int, list[float]]:
        """(fatias de silencio entre o 1o e o ultimo audio real, buracos nesse trecho)."""
        reais = self.reais()
        if not reais:
            return 0, []
        trecho = self.escritas[reais[0] : reais[-1] + 1]
        silencios = sum(1 for d, _ in trecho if not any(d))
        buracos = [b for _, b in trecho[1:] if b > 0]
        return silencios, buracos

    def bytes_reais(self) -> int:
        return sum(len(d) for d, _ in self.escritas if any(d))


class Gravador(NullObserver):
    def __init__(self) -> None:
        self.estados: list[str] = []

    def on_state(self, state: str) -> None:  # type: ignore[override]
        self.estados.append(state)


def _assistente(tmp_path: Path, **ajustes: Any) -> live.LiveAssistant:
    settings = Settings(api_key="x", project_root=tmp_path, **ajustes)
    registry = ToolRegistry(settings, confirm=lambda title, message: False)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return live.LiveAssistant(settings, registry, observer=Gravador())


async def _esperar(condicao: Callable[[], bool], timeout: float = 5.0) -> None:
    limite = time.monotonic() + timeout
    while not condicao():
        if time.monotonic() > limite:
            raise AssertionError("a condicao nao ficou verdadeira a tempo")
        await asyncio.sleep(0.01)


async def _fonte_irregular(fila: asyncio.Queue[bytes], horarios: list[float]) -> None:
    """Entrega um pedaco de 40 ms em cada horario (segundos desde o comeco), sem acumular atraso."""
    inicio = time.monotonic()
    for horario in horarios:
        espera = inicio + horario - time.monotonic()
        if espera > 0:
            await asyncio.sleep(espera)
        fila.put_nowait(PEDACO_40MS)


# 1 s de fala: 1o pedaco na hora, depois a internet trava 120 ms e entrega o resto em rajadas
# mais rapidas que o tempo real (como o Gemini faz).
HORARIOS_IRREGULARES = [0.0, 0.12] + [0.12 + 0.025 * i for i in range(1, 24)]


def _tocar_fala(tmp_path: Path, prebuffer_ms: int) -> tuple[PlacaFalsa, Gravador]:
    jarvis = _assistente(tmp_path, audio_prebuffer_ms=prebuffer_ms)
    placa = PlacaFalsa()
    jarvis.audio = placa  # type: ignore[assignment]
    observador: Gravador = jarvis.observer  # type: ignore[assignment]

    async def cenario() -> None:
        tarefa = asyncio.create_task(jarvis._speak())
        await _fonte_irregular(jarvis.audio_queue, HORARIOS_IRREGULARES)
        await _esperar(lambda: observador.estados[-1:] == ["listening"])
        tarefa.cancel()
        with pytest.raises(asyncio.CancelledError):
            await tarefa

    asyncio.run(cenario())
    assert not jarvis.speaking
    return placa, observador


def test_pre_buffer_tira_os_buracos_da_fala_irregular(tmp_path: Path) -> None:
    placa, observador = _tocar_fala(tmp_path, prebuffer_ms=160)
    silencios, buracos = placa.falhas_no_meio()
    assert silencios == 0 and buracos == []  # depois do pre-buffer, a voz nao engasga
    assert placa.bytes_reais() == len(PEDACO_40MS) * len(HORARIOS_IRREGULARES)  # nada perdido
    assert observador.estados == ["speaking", "listening"]  # uma fala so, sem "piscar"


def test_sem_pre_buffer_a_mesma_fonte_engasga(tmp_path: Path) -> None:
    """Controle: prova que o cenario e dificil (sem pre-buffer a placa fica sem audio)."""
    placa, _ = _tocar_fala(tmp_path, prebuffer_ms=0)
    silencios, buracos = placa.falhas_no_meio()
    assert silencios > 0 or buracos
    # mesmo engasgando, nenhum audio se perde e o silencio e limpo (zeros), nunca lixo
    assert placa.bytes_reais() == len(PEDACO_40MS) * len(HORARIOS_IRREGULARES)
    assert all(not any(d) or len(d) % 2 == 0 for d, _ in placa.escritas)


def test_falta_no_meio_toca_silencio_limpo_e_volta_suave(tmp_path: Path) -> None:
    jarvis = _assistente(tmp_path, audio_prebuffer_ms=40)
    placa = PlacaFalsa()
    jarvis.audio = placa  # type: ignore[assignment]
    observador: Gravador = jarvis.observer  # type: ignore[assignment]

    async def cenario() -> None:
        tarefa = asyncio.create_task(jarvis._speak())
        jarvis.audio_queue.put_nowait(PEDACO_40MS)
        await asyncio.sleep(0.15)  # a internet trava (menos que a folga do eco)
        jarvis.audio_queue.put_nowait(PEDACO_40MS)
        await _esperar(lambda: observador.estados[-1:] == ["listening"])
        tarefa.cancel()
        with pytest.raises(asyncio.CancelledError):
            await tarefa

    asyncio.run(cenario())
    silencios, _ = placa.falhas_no_meio()
    assert silencios > 0  # a placa recebeu silencio no buraco (nao ficou sem dados)
    assert observador.estados == ["speaking", "listening"]  # continuou sendo a mesma fala
    reais = [d for d, _ in placa.escritas if any(d)]
    volta = array.array("h")
    volta.frombytes(reais[-1])
    assert volta[0] == 0  # voltou com fade-in (sem estalo)
    assert placa.bytes_reais() >= len(PEDACO_40MS) * 2 - 4


def test_interrupcao_corta_na_hora_e_limpa_o_buffer(tmp_path: Path) -> None:
    jarvis = _assistente(tmp_path, audio_prebuffer_ms=160)
    placa = PlacaFalsa()
    jarvis.audio = placa  # type: ignore[assignment]
    observador: Gravador = jarvis.observer  # type: ignore[assignment]
    fala_longa = PEDACO_40MS * 50  # 2 s num pedaco so

    async def cenario() -> None:
        tarefa = asyncio.create_task(jarvis._speak())
        jarvis.audio_queue.put_nowait(fala_longa)
        for _ in range(10):
            jarvis.audio_queue.put_nowait(PEDACO_40MS)
        await _esperar(lambda: placa.bytes_reais() > 0)
        await asyncio.sleep(0.1)
        jarvis._clear_queue()  # o que o _receive faz quando o senhor fala por cima
        await _esperar(lambda: observador.estados[-1:] == ["listening"])
        assert jarvis.audio_queue.empty()
        cortado_em = placa.bytes_reais()
        # resposta nova depois da interrupcao: fala nova, com pre-buffer de novo
        jarvis.audio_queue.put_nowait(b"\x20\x05" * 960)
        await _esperar(lambda: len(observador.estados) >= 4)
        tarefa.cancel()
        with pytest.raises(asyncio.CancelledError):
            await tarefa
        assert cortado_em < len(fala_longa) // 3  # parou bem antes dos 2 s

    asyncio.run(cenario())
    assert observador.estados == ["speaking", "listening", "speaking", "listening"]
    assert any(d[:2] == b"\x20\x05" for d, _ in placa.escritas)
    assert not jarvis.speaking and jarvis._sobra == b""


def test_interrupcao_durante_o_pre_buffer_descarta_o_audio_velho(tmp_path: Path) -> None:
    jarvis = _assistente(tmp_path, audio_prebuffer_ms=400)
    placa = PlacaFalsa()
    jarvis.audio = placa  # type: ignore[assignment]

    async def cenario() -> list[bytes]:
        jarvis.audio_queue.put_nowait(b"\x01\x01" * 100)  # audio velho
        tarefa = asyncio.create_task(jarvis._pre_buffer(b"\x01\x01" * 100, 10_000))
        await asyncio.sleep(0.02)
        jarvis._clear_queue()
        jarvis.audio_queue.put_nowait(b"\x02\x02" * 100)  # resposta nova
        return await tarefa

    partes = asyncio.run(cenario())
    assert partes == [b"\x02\x02" * 100]


def test_fim_da_fala_libera_o_microfone_e_nao_toca_silencio_demais(tmp_path: Path) -> None:
    jarvis = _assistente(tmp_path)
    placa = PlacaFalsa()
    jarvis.audio = placa  # type: ignore[assignment]
    observador: Gravador = jarvis.observer  # type: ignore[assignment]

    async def cenario() -> None:
        tarefa = asyncio.create_task(jarvis._speak())
        jarvis.audio_queue.put_nowait(PEDACO_40MS)
        await _esperar(lambda: observador.estados[-1:] == ["listening"])
        tarefa.cancel()
        with pytest.raises(asyncio.CancelledError):
            await tarefa

    asyncio.run(cenario())
    silencio = sum(len(d) for d, _ in placa.escritas if not any(d))
    assert silencio <= buffer_fala.bytes_de_ms(live.ECHO_GAP_S * 1000 + 40)
    assert not jarvis.speaking


def test_pedaco_impar_nunca_desalinha_o_audio(tmp_path: Path) -> None:
    jarvis = _assistente(tmp_path, audio_prebuffer_ms=0)
    placa = PlacaFalsa()
    jarvis.audio = placa  # type: ignore[assignment]
    observador: Gravador = jarvis.observer  # type: ignore[assignment]
    sinal = b"\x10\x05" * 500
    pedacos = [sinal[:333], sinal[333:701], sinal[701:]]  # cortes no meio das amostras

    async def cenario() -> None:
        tarefa = asyncio.create_task(jarvis._speak())
        for pedaco in pedacos:
            jarvis.audio_queue.put_nowait(pedaco)
        await _esperar(lambda: observador.estados[-1:] == ["listening"])
        tarefa.cancel()
        with pytest.raises(asyncio.CancelledError):
            await tarefa

    asyncio.run(cenario())
    reais = b"".join(d for d, _ in placa.escritas if any(d))
    assert all(len(d) % 2 == 0 for d, _ in placa.escritas)
    assert reais == sinal  # cada amostra inteira, na ordem


def test_audio_fora_de_24khz_avisa_uma_vez(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    jarvis = _assistente(tmp_path)

    def mensagem(mime: str) -> types.LiveServerMessage:
        parte = types.Part(inline_data=types.Blob(data=b"\x00\x00", mime_type=mime))
        return types.LiveServerMessage(
            server_content=types.LiveServerContent(model_turn=types.Content(parts=[parte]))
        )

    with caplog.at_level(logging.WARNING):
        jarvis._conferir_taxa(mensagem("audio/pcm;rate=24000"))
        assert "Hz" not in caplog.text
        jarvis._conferir_taxa(mensagem("audio/pcm;rate=16000"))
        jarvis._conferir_taxa(mensagem("audio/pcm;rate=16000"))
    assert caplog.text.count("16000 Hz") == 1
    jarvis._conferir_taxa(object())  # mensagem estranha: nao levanta


def test_settings_antigo_sem_prebuffer_usa_o_padrao(tmp_path: Path) -> None:
    jarvis = _assistente(tmp_path)
    jarvis.settings = type("Velho", (), {})()  # type: ignore[assignment]
    assert jarvis._prebuffer_bytes == buffer_fala.bytes_de_ms(160)


# ------------------------------------------------------------------ teste de som (engrenagem)
class _Controlador:
    def __init__(self, rodando: bool) -> None:
        self.rodando = rodando


def _api(tmp_path: Path, tocar: Callable[[bytes], None], **kwargs: Any) -> ApiJs:
    settings = Settings(api_key="", project_root=tmp_path, voice=kwargs.pop("voz", "Puck"))
    return ApiJs(
        carregar_settings=lambda: settings,
        tocar=tocar,
        abrir_url=lambda url: True,
        abrir_pasta=lambda pasta: True,
        **kwargs,
    )


def test_testar_som_toca_a_frase_da_voz_escolhida(tmp_path: Path) -> None:
    tocados: list[bytes] = []
    api = _api(tmp_path, tocados.append)
    resposta = api.testar_som()
    assert resposta == {"ok": True, "mensagem": MSG_SOM_OUVIU}
    assert MSG_SOM_OUVIU == "Ouviu a frase? Se não, confira o volume e o fone."
    from jarvis import avisos, vozes

    assert tocados == [avisos.ler_pcm(vozes.caminho_amostra("Puck"))]  # type: ignore[arg-type]


def test_testar_som_sem_amostra_e_sem_placa(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def sem_placa(_dados: bytes) -> None:
        raise OSError(-9996, "Invalid output device")

    assert _api(tmp_path, sem_placa).testar_som() == {"ok": False, "mensagem": MSG_SOM_FALHOU}
    from jarvis import vozes

    monkeypatch.setattr(vozes, "pasta_amostras", lambda: tmp_path / "nada")
    tocados: list[bytes] = []
    resposta = _api(tmp_path, tocados.append).testar_som()
    assert resposta == {"ok": False, "mensagem": MSG_SOM_SEM_AMOSTRA} and tocados == []


def test_testar_som_amostra_estragada_ou_gigante_nao_toca(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from jarvis import vozes

    pasta = tmp_path / "amostras"
    pasta.mkdir()
    (pasta / "Puck.wav").write_bytes(b"RIFF lixo")  # nao e WAV
    (pasta / "Charon.wav").write_bytes(b"\x00" * 6_000_000)  # grande demais
    monkeypatch.setattr(vozes, "pasta_amostras", lambda: pasta)
    tocados: list[bytes] = []
    assert _api(tmp_path, tocados.append).testar_som()["ok"] is False
    assert tocados == []


def test_testar_som_um_por_vez_e_mudo_so_durante_o_teste(tmp_path: Path) -> None:
    soltar = threading.Event()
    durante: list[bool] = []

    def tocar_devagar(_dados: bytes) -> None:
        durante.append(mudo.ativo())
        soltar.wait(5)

    api = _api(tmp_path, tocar_devagar, controlador=_Controlador(rodando=True))
    caixa: dict[str, Any] = {}
    primeiro = threading.Thread(target=lambda: caixa.update(r=api.testar_som()))
    primeiro.start()
    limite = time.monotonic() + 5
    while not durante and time.monotonic() < limite:
        time.sleep(0.01)
    assert api.testar_som() == {"ok": False, "mensagem": MSG_SOM_TOCANDO}  # clique duplo
    soltar.set()
    primeiro.join(5)
    assert caixa["r"]["ok"] is True
    assert durante == [True]  # o Jarvis nao ouve a propria frase
    assert mudo.ativo() is False  # e volta a ouvir depois


def test_testar_som_respeita_o_mudo_que_o_senhor_ligou(tmp_path: Path) -> None:
    mudo.definir(True)
    api = _api(tmp_path, lambda _d: None, controlador=_Controlador(rodando=True))
    assert api.testar_som()["ok"] is True
    assert mudo.ativo() is True  # ja estava no mudo: continua


def test_testar_som_ignora_argumentos_do_js(tmp_path: Path) -> None:
    tocados: list[bytes] = []
    api = _api(tmp_path, tocados.append)
    resposta = api.testar_som("../../.env")  # type: ignore[call-arg]
    assert resposta["ok"] is False and tocados == []  # a pagina nao escolhe o arquivo


# ------------------------------------------------------------------ persona
def test_persona_pede_fala_natural_e_mantem_as_regras() -> None:
    texto = build_system_prompt({}, [])
    assert "voce e ouvido, nao lido" in texto
    assert "Nada de listas" in texto and "por extenso" in texto
    assert "no passado" in texto  # confirma o que ja aconteceu
    assert "Nunca use outra ferramenta para contornar" in texto
    assert "Respostas CURTAS" in texto
