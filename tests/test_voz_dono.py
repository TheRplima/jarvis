"""Voz do dono: calculo das bandas, verificador, cadastro e o portao da palavra de ativacao."""

from __future__ import annotations

import asyncio
import hashlib
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from tests.test_ativacao import (
    PASSO,
    AudioFalso,
    DetectorComTrecho,
    DetectorFalso,
    Relogio,
    SessaoFalsa,
    _assistente,
)

from jarvis import cadastrar_voz
from jarvis.assistants import aprendizado_ativacao as ap
from jarvis.assistants import ativacao as at
from jarvis.assistants import live_assistant as live
from jarvis.assistants import voz_dono as vd
from jarvis.config import Settings

TAXA = vd.TAXA


def _voz(freq: float, segundos: float = 2.5, ruido: float = 0.0, semente: int = 0) -> np.ndarray:
    """ "Voz" sintetica: um tom com harmonicos (cada locutor = uma frequencia)."""
    t = np.arange(int(segundos * TAXA)) / TAXA
    sinal = sum(np.sin(2 * np.pi * freq * k * t) / k for k in range(1, 6))
    gerador = np.random.default_rng(semente)
    sinal = sinal + ruido * gerador.standard_normal(len(t))
    return (0.2 * sinal / np.max(np.abs(sinal))).astype(np.float32)


def embutir_falso(audio: np.ndarray) -> np.ndarray:
    """Impressao falsa: o espectro medio (vozes de tom parecido ficam parecidas)."""
    espectro = np.abs(np.fft.rfft(audio, 4096))[:1600]
    media = espectro.reshape(80, 20).mean(axis=1)
    return (media / np.linalg.norm(media)).astype(np.float32)


# ------------------------------------------------------------------ calculo
def test_bandas_tem_80_colunas_e_media_zero() -> None:
    feats = vd.bandas(_voz(150))
    assert feats.shape == (1 + (int(2.5 * TAXA) - 400) // 160, 80)
    assert np.allclose(feats.mean(axis=0), 0, atol=1e-3)


def test_bandas_de_audio_curto_da_erro() -> None:
    with pytest.raises(ValueError):
        vd.bandas(np.zeros(100, np.float32))


def test_segundos_de_fala_ignora_silencio() -> None:
    fala = np.concatenate([np.zeros(TAXA, np.float32), _voz(150, 0.5)])
    assert 0.4 <= vd.segundos_de_fala(fala) <= 0.6
    assert vd.segundos_de_fala(np.zeros(TAXA, np.float32)) == 0.0


def test_pcm_para_float() -> None:
    pcm = np.array([0, 16384, -32768], dtype=np.int16)
    assert np.allclose(vd.pcm_para_float(pcm.tobytes()), [0, 0.5, -1])
    assert np.allclose(vd.pcm_para_float(pcm), [0, 0.5, -1])


# ------------------------------------------------------------------ verificador
def _verificador(limiar: float = 0.9) -> vd.VerificadorVoz:
    dono = vd.impressao(embutir_falso, [_voz(150, semente=i, ruido=0.05) for i in range(3)])
    return vd.VerificadorVoz(embutir_falso, dono, limiar)


def test_verificador_reconhece_o_dono_e_recusa_outra_voz() -> None:
    verificador = _verificador()
    assert verificador.e_dono(_voz(150, ruido=0.05, semente=9)) is True
    assert verificador.e_dono(_voz(410, ruido=0.05)) is False
    assert verificador.ultima_nota is not None


def test_verificador_nao_julga_fala_curta() -> None:
    verificador = _verificador()
    curta = np.concatenate([np.zeros(2 * TAXA, np.float32), _voz(410, 0.4)])
    assert verificador.e_dono(curta) is None


def test_verificador_com_erro_deixa_passar() -> None:
    def quebrado(audio: np.ndarray) -> np.ndarray:
        raise RuntimeError("onnx")

    verificador = vd.VerificadorVoz(quebrado, np.ones(80, np.float32), 0.5)
    assert verificador.e_dono(_voz(150)) is None


def test_carregar_sem_cadastro_e_none(tmp_path: Path) -> None:
    assert vd.VerificadorVoz.carregar(tmp_path) is None


def test_carregar_com_cadastro_sem_modelo_da_erro(tmp_path: Path) -> None:
    vd.salvar(tmp_path, np.ones(4, np.float32), {"limiar": 0.4})
    with pytest.raises(vd.ErroVoz):
        vd.VerificadorVoz.carregar(tmp_path)


def test_esquecer(tmp_path: Path) -> None:
    vd.salvar(tmp_path, np.ones(4, np.float32), {"limiar": 0.4})
    assert vd.ler_perfil(tmp_path)["limiar"] == 0.4
    assert vd.esquecer(tmp_path) is True
    assert vd.esquecer(tmp_path) is False
    assert vd.ler_perfil(tmp_path) == {}


def test_escolher_limiar() -> None:
    limiar, motivo = vd.escolher_limiar([0.5, 0.55, 0.6], [0.05, 0.1, 0.15])
    assert 0.15 < limiar < 0.5 and "separou" in motivo
    limiar, motivo = vd.escolher_limiar([0.3, 0.4], [0.35, 0.5])
    assert limiar > 0.5 and "misturou" in motivo
    assert vd.escolher_limiar([], [0.1])[0] == vd.LIMIAR_PADRAO


def test_baixar_modelo_confere_sha(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    bom = b"modelo"
    monkeypatch.setattr(vd, "SHA256_MODELO", hashlib.sha256(bom).hexdigest())
    caminho = vd.baixar_modelo(tmp_path, obter=lambda url: bom)
    assert caminho.read_bytes() == bom
    # ja existe e confere: nao baixa de novo
    assert vd.baixar_modelo(tmp_path, obter=lambda url: pytest.fail("baixou")) == caminho
    caminho.write_bytes(b"adulterado")
    with pytest.raises(vd.ErroVoz):
        vd.baixar_modelo(tmp_path, obter=lambda url: b"outro")
    assert not (tmp_path / "voxceleb_resnet34_LM.part").exists()


# ------------------------------------------------------------------ cadastro
def _salvar_wav(raiz: Path, origem: str, audio: np.ndarray) -> None:
    pcm = (audio * 32767).astype(np.int16).tobytes()
    ap.salvar_amostra(raiz, ap.NEGATIVAS, origem, pcm, {"alinhamento": "todas"})


def test_cadastro_das_gravacoes_calibra_com_a_tv(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raiz, pasta = tmp_path / "ativ", tmp_path / "voz"
    for i in range(8):
        _salvar_wav(raiz, "gravacao_fala", _voz(150 + i, 3.0, ruido=0.05, semente=i))
    for i in range(6):
        _salvar_wav(raiz, "gravacao_tv", _voz(400 + 20 * i, 3.0, ruido=0.05, semente=50 + i))
    _salvar_wav(raiz, "gravacao_fala", np.zeros(3 * TAXA, np.float32))  # silencio: ignorado
    monkeypatch.setattr(cadastrar_voz, "_modelo", lambda p: embutir_falso)
    assert (
        cadastrar_voz.main(["--pasta", str(pasta), "--amostras", str(raiz), "das-gravacoes"]) == 0
    )
    perfil = vd.ler_perfil(pasta)
    assert perfil["trechos_dono"] == 8 and perfil["trechos_outros"] == 6
    assert "separou" in perfil["motivo"]
    dono = np.load(pasta / vd.ARQUIVO_IMPRESSAO)
    verificador = vd.VerificadorVoz(embutir_falso, dono, perfil["limiar"])
    assert verificador.e_dono(_voz(152, ruido=0.05, semente=77)) is True
    assert verificador.e_dono(_voz(430, ruido=0.05, semente=78)) is False


def test_cadastro_sem_gravacoes_pede_para_gravar(tmp_path: Path, capsys: Any) -> None:
    codigo = cadastrar_voz.main(
        ["--pasta", str(tmp_path / "v"), "--amostras", str(tmp_path / "a"), "das-gravacoes"]
    )
    assert codigo == 1
    assert "gravar" in capsys.readouterr().out


def test_status_e_esquecer(tmp_path: Path, capsys: Any) -> None:
    assert cadastrar_voz.main(["--pasta", str(tmp_path), "status"]) == 0
    assert "Sem cadastro" in capsys.readouterr().out
    vd.salvar(tmp_path, np.ones(4, np.float32), {"limiar": 0.42, "origem": "x"})
    cadastrar_voz.main(["--pasta", str(tmp_path), "status"])
    assert "0.42" in capsys.readouterr().out
    cadastrar_voz.main(["--pasta", str(tmp_path), "esquecer"])
    assert "apagado" in capsys.readouterr().out


# ------------------------------------------------------------------ portao
AMOSTRAS = 512  # PASSO = 32 ms


def _pcm(nivel: float, marca: int = 0) -> bytes:
    """Pedaco PCM16 de 32 ms com RMS ~``nivel`` (0 = silencio); ``marca`` distingue pedacos."""
    valor = int(nivel * 32767)
    amostras = np.full(AMOSTRAS, valor, dtype=np.int16)
    amostras[1::2] = -valor
    amostras[0] = marca
    return amostras.tobytes()


FALA = _pcm(0.3)
SILENCIO = _pcm(0.0)
GATILHO = _pcm(0.3, marca=7)
ATE_FALA = round(at.VOZ_FALA_S / PASSO)  # pedacos de fala corrida ate julgar
ATE_MAX = round(at.VOZ_MAX_S / PASSO)


class DetectorPcm(DetectorComTrecho):
    def __init__(self) -> None:
        super().__init__(gatilho=GATILHO)


def _portao_voz(veredito: list[bool | None], julgados: list[bytes]):
    detector = DetectorPcm()

    def verificar(pcm: bytes) -> bool | None:
        julgados.append(pcm)
        return veredito[0]

    portao = at.PortaoAtivacao(
        detector, PASSO, janela_s=10.0, relogio=Relogio(), verificador=verificar
    )
    return portao, detector


def _ate_evento(portao: at.PortaoAtivacao, pedaco: bytes, limite: int = 400):
    """Manda ``pedaco`` ate sair um evento; devolve (quantos, enviar, evento)."""
    for n in range(1, limite):
        enviar, evento = portao.processar(pedaco, [pedaco])
        if evento:
            return n, enviar, evento
        assert enviar == []
    raise AssertionError("nenhum evento")


def test_portao_segura_ate_conferir_a_voz_do_dono() -> None:
    julgados: list[bytes] = []
    portao, _ = _portao_voz([True], julgados)
    portao.processar(SILENCIO, [SILENCIO])
    assert portao.processar(GATILHO, [GATILHO]) == ([], "verificando")
    assert portao.verificando and not portao.acordado
    assert portao.trecho_disparo == SILENCIO + GATILHO  # audio do disparo, para o aprendizado
    n, enviar, evento = _ate_evento(portao, FALA)
    assert evento == "acordou" and portao.acordado and not portao.verificando
    assert n == max(ATE_FALA, round(at.VOZ_MIN_S / PASSO))  # fala corrida: julga logo
    # vai tudo ao Google: o guardado + o que iria durante a espera
    assert enviar[:2] == [SILENCIO, GATILHO] and len(enviar) == 2 + n
    assert julgados[0].startswith(SILENCIO + GATILHO)


def test_portao_espera_o_pedido_depois_da_pausa_do_bip() -> None:
    """Quem chama espera o bip: a pausa nao conta, ele espera a fala do pedido."""
    julgados: list[bytes] = []
    portao, _ = _portao_voz([True], julgados)
    portao.processar(GATILHO, [GATILHO])
    pausa = round(0.8 / PASSO)
    for _ in range(pausa):
        assert portao.processar(SILENCIO, [SILENCIO]) == ([], "")
    n, _, evento = _ate_evento(portao, FALA)
    assert evento == "acordou"
    assert n == ATE_FALA  # depois da pausa, ainda junta 1,2 s de fala
    assert julgados[0].count(FALA) == ATE_FALA


def test_portao_so_a_palavra_julga_no_maximo() -> None:
    julgados: list[bytes] = []
    portao, _ = _portao_voz([None], julgados)
    portao.processar(GATILHO, [GATILHO])
    n, _, evento = _ate_evento(portao, SILENCIO)
    assert evento == "acordou" and n == ATE_MAX  # nao deu para julgar: deixa passar


def test_portao_ruido_baixo_nao_conta_como_fala() -> None:
    portao, _ = _portao_voz([None], [])
    portao.processar(GATILHO, [GATILHO])
    n, _, _ = _ate_evento(portao, _pcm(0.002))  # abaixo do piso
    assert n == ATE_MAX


def test_portao_recusa_outra_voz_e_volta_a_dormir() -> None:
    portao, detector = _portao_voz([False], [])
    portao.processar(GATILHO, [GATILHO])
    _, enviar, evento = _ate_evento(portao, FALA)
    assert (enviar, evento) == ([], "recusou")
    assert not portao.acordado and not portao.verificando
    assert portao.processar(FALA, [FALA]) == ([], "")  # dormindo de novo
    assert detector.reinicios >= 2


def test_portao_verificador_com_erro_deixa_passar() -> None:
    def quebra(pcm: bytes) -> bool | None:
        raise RuntimeError("x")

    portao = at.PortaoAtivacao(DetectorPcm(), PASSO, verificador=quebra)
    portao.processar(GATILHO, [GATILHO])
    assert _ate_evento(portao, FALA)[2] == "acordou"


def test_portao_chamado_durante_verificacao_manda_o_segurado() -> None:
    portao, _ = _portao_voz([False], [])
    portao.processar(GATILHO, [GATILHO])
    portao.processar(FALA, [b"a"])
    portao.chamar()
    enviar, evento = portao.processar(FALA, [b"b"])
    assert evento == "chamado" and enviar == [GATILHO, b"a", b"b"] and portao.acordado


def test_portao_dormir_cancela_verificacao() -> None:
    portao, _ = _portao_voz([True], [])
    portao.processar(GATILHO, [GATILHO])
    portao.dormir()
    assert not portao.verificando
    assert portao.processar(FALA, [FALA]) == ([], "")


def test_portao_sem_verificador_acorda_na_hora() -> None:
    portao = at.PortaoAtivacao(DetectorFalso(b"HJ"), PASSO)
    assert portao.processar(b"HJ", [b"HJ"]) == ([b"HJ"], "acordou")
    assert not portao.confere_voz and portao.trecho_disparo is None


def test_rms_do_portao() -> None:
    assert at._rms(SILENCIO) == 0.0
    assert at._rms(FALA) == pytest.approx(0.3, abs=0.01)
    assert at._rms(b"") == 0.0


# ------------------------------------------------------------------ LiveAssistant
class VozFalsa:
    def __init__(self, veredito: bool | None, nota: float | None = 0.12) -> None:
        self.veredito = veredito
        self.ultima_nota = nota
        self.limiar = 0.3

    def e_dono(self, pcm: bytes) -> bool | None:
        return self.veredito


def _com_voz(tmp_path: Path, voz: VozFalsa) -> live.LiveAssistant:
    jarvis = _assistente(tmp_path)
    jarvis._detector = DetectorFalso(gatilho=GATILHO)
    jarvis._voz = voz  # type: ignore[assignment]
    jarvis._voz_carregada = True
    return jarvis


def test_listen_tv_nao_acorda(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    bips: list[int] = []
    monkeypatch.setattr(live, "tocar_bip", lambda: bips.append(1))
    jarvis = _com_voz(tmp_path, VozFalsa(False))
    jarvis.audio = AudioFalso([GATILHO] + [FALA] * (ATE_FALA + 2))  # type: ignore[assignment]
    sessao = SessaoFalsa()
    with caplog.at_level("INFO"), pytest.raises(ConnectionError):
        asyncio.run(jarvis._listen(sessao))
    assert sessao.enviados == []
    assert bips == [1]  # o bip sai na hora da palavra
    assert "não é a voz do senhor (voz 0.12)" in caplog.text
    assert jarvis.observer.estados[-1] == "idle"  # type: ignore[attr-defined]


def test_listen_dono_acorda_e_manda_tudo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    bips: list[int] = []
    monkeypatch.setattr(live, "tocar_bip", lambda: bips.append(1))
    jarvis = _com_voz(tmp_path, VozFalsa(True, 0.5))
    blocos = [SILENCIO, GATILHO] + [FALA] * ATE_FALA + [_pcm(0.3, marca=5)]
    jarvis.audio = AudioFalso(blocos)  # type: ignore[assignment]
    sessao = SessaoFalsa()
    with pytest.raises(ConnectionError):
        asyncio.run(jarvis._listen(sessao))
    assert sessao.enviados == blocos
    assert bips == [1]  # um bip so, nao dois


def test_listen_carrega_a_voz_uma_vez(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    chamadas: list[Any] = []

    def carregar(pasta: Any, limiar: float) -> None:
        chamadas.append(limiar)

    monkeypatch.setattr(vd.VerificadorVoz, "carregar", staticmethod(carregar))
    jarvis = _assistente(tmp_path, limiar_voz=0.45)
    jarvis._detector = DetectorFalso()
    for _ in range(2):
        jarvis.audio = AudioFalso([b"aaaa"])  # type: ignore[assignment]
        with pytest.raises(ConnectionError):
            asyncio.run(jarvis._listen(SessaoFalsa()))
    assert chamadas == [0.45]


def test_listen_voz_desligada_nao_carrega(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        vd.VerificadorVoz, "carregar", staticmethod(lambda *a: pytest.fail("carregou"))
    )
    jarvis = _assistente(tmp_path, voz_dono=False)
    jarvis._detector = DetectorFalso()
    jarvis.audio = AudioFalso([b"aaaa"])  # type: ignore[assignment]
    with pytest.raises(ConnectionError):
        asyncio.run(jarvis._listen(SessaoFalsa()))


def test_configuracao_da_voz(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JARVIS_VOZ_DONO", "0")
    monkeypatch.setenv("JARVIS_LIMIAR_VOZ", "0,42")
    vazio = tmp_path / "vazio.env"
    vazio.write_text("", encoding="utf-8")
    settings = Settings.from_env(
        vazio, exigir_chave=False, env_usuario=vazio, preferencias_arquivo=tmp_path / "p.json"
    )
    assert settings.voz_dono is False and settings.limiar_voz == pytest.approx(0.42)


def test_jarvis_abre_sem_numpy() -> None:
    """Instalacao basica (sem o extra [ativacao]) nao tem numpy: o Jarvis precisa abrir."""
    import subprocess
    import sys

    codigo = (
        "import sys; sys.modules['numpy'] = None\n"
        "import jarvis.assistants, jarvis.assistants.live_assistant\n"
    )
    resultado = subprocess.run([sys.executable, "-c", codigo], capture_output=True, text=True)
    assert resultado.returncode == 0, resultado.stderr


def test_so_fala_tira_o_silencio() -> None:
    voz = _voz(150, 1.0)
    com_pausa = np.concatenate([voz[:8000], np.zeros(TAXA, np.float32), voz[8000:]])
    assert len(vd.so_fala(com_pausa)) < len(voz) + 0.2 * TAXA
    assert len(vd.so_fala(np.zeros(TAXA, np.float32))) == TAXA  # sem voz: devolve igual


def test_nota_nao_cai_com_pausa_depois_da_palavra() -> None:
    verificador = _verificador()
    voz = _voz(150, 2.0, ruido=0.05, semente=3)
    corrida = verificador.nota(voz)
    com_pausa = verificador.nota(
        np.concatenate([voz[:12000], np.zeros(int(1.5 * TAXA), np.float32), voz[12000:]])
    )
    assert corrida is not None and com_pausa is not None
    assert abs(corrida - com_pausa) < 0.02


def test_guarda_os_ultimos_trechos(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(vd, "MAX_ULTIMAS", 3)
    dono = vd.impressao(embutir_falso, [_voz(150)])
    verificador = vd.VerificadorVoz(embutir_falso, dono, 0.9, guardar_em=tmp_path / "ult")
    for i in range(5):
        verificador.e_dono(_voz(150 + i))
    verificador.e_dono(np.zeros(TAXA, np.float32))  # curta: guarda com "curta" no nome
    nomes = sorted(p.name for p in (tmp_path / "ult").glob("*.wav"))
    assert len(nomes) == 3 and nomes[-1].endswith("_curta.wav")


def test_cadastro_ignora_tv_que_era_o_dono(tmp_path: Path) -> None:
    pasta = tmp_path / "amostras" / ap.NEGATIVAS
    for nome, freq in (
        ("20261220-180254-1_gravacao_tv.wav", 150),
        ("20261220-185031-1_gravacao_tv.wav", 430),
    ):
        ap.gravar_wav(pasta / nome, (_voz(freq, 3.0) * 32767).astype(np.int16).tobytes())
    assert len(cadastrar_voz._ler_pasta(tmp_path, "gravacao_tv")) == 2
    assert len(cadastrar_voz._ler_pasta(tmp_path, "gravacao_tv", ("20261220-1802",))) == 1
