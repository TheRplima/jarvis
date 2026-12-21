"""Modelo pessoal da palavra de ativacao e aprendizado com o uso (sem openWakeWord)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

np = pytest.importorskip("numpy")

from jarvis.assistants import aprendizado_ativacao as ap  # noqa: E402
from jarvis.assistants import ativacao as at  # noqa: E402
from jarvis.assistants import ativacao_pessoal as P  # noqa: E402
from jarvis.config import Settings  # noqa: E402
from jarvis.tools.ativacao_tools import AtivacaoTools  # noqa: E402

FORMA = (P.QUADROS, P.DIM)


def _trechos(n: int, centro: float, semente: int, janelas: int = 3) -> list[Any]:
    gerador = np.random.default_rng(semente)
    return [(gerador.normal(0, 1, (janelas, *FORMA)) + centro).astype(np.float32) for _ in range(n)]


# --------------------------------------------------------------------------- modelo
def test_treina_aprova_e_separa() -> None:
    modelo, rel = P.treinar(_trechos(30, 1.0, 1), _trechos(80, -1.0, 2))
    assert rel.aprovado and modelo is not None, rel.resumo()
    assert P.LIMIAR_MIN <= modelo.limiar <= P.LIMIAR_MAX
    assert modelo.nota(np.full(FORMA, 1.0)) > modelo.limiar
    assert modelo.nota(np.full(FORMA, -1.0)) < 0.5


def test_poucas_amostras_nao_aprova() -> None:
    modelo, rel = P.treinar(_trechos(5, 1.0, 1), _trechos(80, -1.0, 2))
    assert modelo is None and not rel.aprovado
    assert "poucas amostras" in rel.motivo


def test_classes_misturadas_nao_aprova() -> None:
    # mesmos dados dos dois lados: nao da para separar, nao pode virar modelo em uso
    modelo, rel = P.treinar(_trechos(30, 0.0, 1), _trechos(80, 0.0, 2))
    assert modelo is None and not rel.aprovado


def test_salva_e_carrega_sem_pickle(tmp_path: Path) -> None:
    modelo, _ = P.treinar(_trechos(30, 1.0, 1), _trechos(80, -1.0, 2))
    assert modelo is not None
    caminho = tmp_path / "m.npz"
    modelo.salvar(caminho)
    lido = P.ModeloPessoal.carregar(caminho)
    janela = np.full(FORMA, 0.3, dtype=np.float32)
    assert lido.nota(janela) == pytest.approx(modelo.nota(janela), abs=1e-5)
    assert lido.limiar == pytest.approx(modelo.limiar, abs=1e-5)
    assert lido.info["positivos"] == 30
    assert list(tmp_path.iterdir()) == [caminho]  # sem temporario sobrando


def test_arquivo_com_objeto_python_e_recusado(tmp_path: Path) -> None:
    caminho = tmp_path / "m.npz"
    np.savez(caminho, versao=np.array(1), pesos=np.array([{"x": 1}], dtype=object))
    with pytest.raises(ValueError):
        P.ModeloPessoal.carregar(caminho)


def test_formato_errado_e_recusado(tmp_path: Path) -> None:
    caminho = tmp_path / "m.npz"
    np.savez(
        caminho,
        versao=np.array(1),
        pesos=np.zeros(10, np.float32),
        vies=np.array(0.0),
        media=np.zeros(10, np.float32),
        desvio=np.ones(10, np.float32),
        limiar=np.array(0.7),
        info=np.array("{}"),
    )
    with pytest.raises(ValueError):
        P.ModeloPessoal.carregar(caminho)


# --------------------------------------------------------------------------- selecao
def test_selecionar_por_alinhamento() -> None:
    janelas = np.arange(40, dtype=np.float32)[:, None, None] * np.ones((1, *FORMA), np.float32)
    pcm = np.zeros(40 * ap.QUADRO, np.int16)
    pcm[20 * ap.QUADRO : 25 * ap.QUADRO] = 8000  # voz termina no quadro 24
    fim = ap.selecionar(janelas, pcm, {"alinhamento": "fim"})
    assert [int(j[0, 0]) for j in fim] == [38, 39]
    pico = ap.selecionar(janelas, pcm, {"alinhamento": "pico", "recuo": 5})
    assert [int(j[0, 0]) for j in pico] == [33, 34, 35]
    energia = ap.selecionar(janelas, pcm, {"alinhamento": "energia"})
    assert [int(j[0, 0]) for j in energia] == [25, 26, 27]
    todas = ap.selecionar(janelas, pcm, {"alinhamento": "todas"})
    assert len(todas) == 40 - ap.PRIMEIRA_JANELA


# --------------------------------------------------------------------------- coletor
class Relogio:
    def __init__(self) -> None:
        self.agora = 1000.0

    def __call__(self) -> float:
        return self.agora


def _audio(nivel: int = 3000) -> bytes:
    return (np.ones(ap.CLIP_BYTES // 2, np.int16) * nivel).tobytes()


def _coletor(tmp_path: Path, relogio: Relogio, treinos: list[Path] | None = None) -> ap.Coletor:
    def treinar(raiz: Path) -> tuple[None, P.Relatorio]:
        if treinos is not None:
            treinos.append(raiz)
        return None, P.Relatorio(False, "teste")

    return ap.Coletor(tmp_path / "ativ", relogio=relogio, treinar=treinar, sincrono=True)


def _amostras(raiz: Path, rotulo: str) -> list[dict[str, Any]]:
    return [
        json.loads(j.read_text("utf-8"))
        for j in sorted((raiz / "amostras" / rotulo).glob("*.json"))
    ]


def test_uso_com_pedido_e_resposta_vira_positivo(tmp_path: Path) -> None:
    relogio = Relogio()
    col = _coletor(tmp_path, relogio)
    col.disparo(_audio(), {"nota": 0.9})
    relogio.agora += 1.0
    col.fala("que horas são", lambda: _audio())
    col.resposta()
    relogio.agora += 15
    col.dormiu()
    pos = _amostras(col.raiz, ap.POSITIVAS)
    assert [p["origem"] for p in pos] == ["uso"]
    assert pos[0]["alinhamento"] == "fim"
    perfil = col.perfil()
    assert perfil["gaps"] == [1.0]
    assert perfil["inicios"] == {"que horas": 1}


def test_ninguem_falou_vira_negativo(tmp_path: Path) -> None:
    relogio = Relogio()
    col = _coletor(tmp_path, relogio)
    col.disparo(_audio(), {})
    relogio.agora += 15
    col.dormiu()
    assert [n["origem"] for n in _amostras(col.raiz, ap.NEGATIVAS)] == ["silencio"]


def test_jarvis_ficou_quieto_vira_negativo(tmp_path: Path) -> None:
    relogio = Relogio()
    col = _coletor(tmp_path, relogio)
    col.disparo(_audio(), {})
    col.fala("a matéria escura compõe o universo", None)
    col.dormiu()
    assert [n["origem"] for n in _amostras(col.raiz, ap.NEGATIVAS)] == ["ignorada"]


def test_pedido_demorado_fica_de_fora(tmp_path: Path) -> None:
    relogio = Relogio()
    col = _coletor(tmp_path, relogio)
    col.disparo(_audio(), {})
    relogio.agora += 9.0  # bem depois do costume
    col.fala("abre o navegador", None)
    col.resposta()
    col.dormiu()
    assert _amostras(col.raiz, ap.POSITIVAS) == []
    assert _amostras(col.raiz, ap.NEGATIVAS) == []


def test_fala_depois_da_chamada_vira_negativo_da_voz_dele(tmp_path: Path) -> None:
    relogio = Relogio()
    col = _coletor(tmp_path, relogio)
    col.disparo(_audio(), {})
    relogio.agora += 1.0
    col.fala("toca", lambda: _audio(1))
    relogio.agora += 4.0
    col.fala("uma música", lambda: _audio())  # ja sem a chamada no audio
    col.resposta()
    col.dormiu()
    assert [n["origem"] for n in _amostras(col.raiz, ap.NEGATIVAS)] == ["fala_apos"]


def test_senhor_diz_que_nao_chamou_depois_de_gravada(tmp_path: Path) -> None:
    relogio = Relogio()
    col = _coletor(tmp_path, relogio)
    col.disparo(_audio(), {})
    relogio.agora += 1.0
    col.fala("pergunta da novela", None)
    col.resposta()
    col.dormiu()
    assert len(_amostras(col.raiz, ap.POSITIVAS)) == 1
    relogio.agora += 30
    resposta = col.avaliar(False)
    assert "não foi" in resposta
    assert _amostras(col.raiz, ap.POSITIVAS) == []
    negativas = _amostras(col.raiz, ap.NEGATIVAS)
    assert [n["origem"] for n in negativas] == ["senhor"]
    assert negativas[0]["alinhamento"] == "todas"


def test_avaliar_sem_ativacao_recente(tmp_path: Path) -> None:
    relogio = Relogio()
    col = _coletor(tmp_path, relogio)
    assert "Não encontrei" in col.avaliar(True)
    col.disparo(_audio(), {})
    col.dormiu()
    relogio.agora += ap.AVALIAR_S + 1
    assert "Não encontrei" in col.avaliar(True)


def test_quase_seguido_de_ativacao_vira_chamada_perdida(tmp_path: Path) -> None:
    relogio = Relogio()
    col = _coletor(tmp_path, relogio)
    col.evento_detector("quase", _audio(), {"nota": 0.4, "recuo": 3})
    relogio.agora += 3.0
    col.disparo(_audio(), {})
    pos = _amostras(col.raiz, ap.POSITIVAS)
    assert [p["origem"] for p in pos] == ["repetiu"]
    assert pos[0]["alinhamento"] == "pico" and pos[0]["recuo"] == 3


def test_quase_antigo_nao_vira_nada(tmp_path: Path) -> None:
    relogio = Relogio()
    col = _coletor(tmp_path, relogio)
    col.evento_detector("quase", _audio(), {"nota": 0.4})
    relogio.agora += ap.REPETIU_S + 1
    col.disparo(_audio(), {})
    assert _amostras(col.raiz, ap.POSITIVAS) == []


def test_fundo_respeita_intervalo_e_silencio(tmp_path: Path) -> None:
    relogio = Relogio()
    col = _coletor(tmp_path, relogio)
    col.fundo(lambda: _audio())
    assert _amostras(col.raiz, ap.NEGATIVAS) == []  # cedo demais
    relogio.agora += ap.FUNDO_INTERVALO_S
    col.fundo(lambda: bytes(ap.CLIP_BYTES))  # silencio puro nao ensina nada
    relogio.agora += ap.FUNDO_INTERVALO_S
    col.fundo(lambda: _audio())
    assert [n["origem"] for n in _amostras(col.raiz, ap.NEGATIVAS)] == ["fundo"]


def test_treina_sozinho_depois_de_amostras_novas(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setattr(ap, "NOVAS_PARA_TREINAR", 3)
    relogio = Relogio()
    treinos: list[Path] = []
    col = _coletor(tmp_path, relogio, treinos)
    for _ in range(3):
        relogio.agora += ap.FUNDO_INTERVALO_S
        col.fundo(lambda: _audio())
    assert treinos == [col.raiz]
    assert col.perfil()["novas"] == 0
    assert "teste" in col.perfil()["ultimo_treino"]["resumo"]


def test_poda_tira_primeiro_as_fracas(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setattr(ap, "MAX_POR_PASTA", 3)
    raiz = tmp_path / "ativ"
    ap.salvar_amostra(raiz, ap.NEGATIVAS, "gravacao_tv", _audio(), {})
    for _ in range(4):
        ap.salvar_amostra(raiz, ap.NEGATIVAS, "fundo", _audio(), {})
    origens = [a["origem"] for a in _amostras(raiz, ap.NEGATIVAS)]
    assert len(origens) == 3 and "gravacao_tv" in origens


# --------------------------------------------------------------------------- detector
class ModeloBase:
    def __init__(self, notas: list[float]) -> None:
        self.notas = list(notas)
        self.preprocessor = self

    def predict(self, amostras: Any) -> dict[str, float]:
        return {"hey_jarvis": self.notas.pop(0) if self.notas else 0.0}

    def get_features(self, n: int) -> Any:
        return np.zeros((1, n, P.DIM), np.float32)

    def reset(self) -> None:
        pass


class PessoalFalso:
    def __init__(self, notas: list[float], limiar: float = 0.6) -> None:
        self.fila = list(notas)
        self.limiar = limiar
        self.info: dict[str, Any] = {}

    def nota(self, janela: Any) -> float:
        return self.fila.pop(0) if self.fila else 0.0


def _detector(base: list[float], pessoal: list[float] | None, modo: str = "pessoal") -> Any:
    detector = object.__new__(at.DetectorOpenWakeWord)
    detector._np = np
    detector.limiar = 0.7
    detector.seguidas = 1
    detector.modo = modo
    detector.limiar_pessoal = 0.0
    detector.ultima_nota = 0.0
    detector.ultima_info = {}
    detector.eventos = []
    detector._ao_evento = lambda tipo, audio, info: detector.eventos.append((tipo, info))
    detector._resto = b""
    detector._acima = 0
    detector._pico = 0.0
    detector._desde_pico = 0
    detector._base_disparou = False
    detector._aquecendo = 0
    detector._anel = at.deque(maxlen=at.ANEL_QUADROS)
    detector._trava_anel = at.threading.Lock()
    detector._caminho_pessoal = None
    detector._pessoal = None if pessoal is None else PessoalFalso(pessoal)
    detector._modelo = ModeloBase(base)
    return detector


def _rodar(detector: Any, quadros: int) -> list[bool]:
    return [detector.detectou(bytes(at.QUADRO_BYTES)) for _ in range(quadros)]


def test_modo_pessoal_dispara_so_com_o_pessoal() -> None:
    detector = _detector([0.0] * 4, [0.3, 0.7, 0.8, 0.1])
    assert _rodar(detector, 4) == [False, False, True, False]  # 2 quadros seguidos
    assert detector.ultima_info["pessoal"] == pytest.approx(0.8)


def test_modo_pessoal_um_quadro_nao_basta() -> None:
    detector = _detector([0.0] * 4, [0.9, 0.1, 0.9, 0.1])
    assert _rodar(detector, 4) == [False] * 4


def test_modo_pessoal_avisa_quando_recusa_o_pronto() -> None:
    detector = _detector([0.95, 0.9, 0.1], [0.1, 0.1, 0.1])
    assert _rodar(detector, 3) == [False] * 3
    assert [tipo for tipo, _ in detector.eventos] == ["rejeitado"]  # uma vez por trecho


def test_modo_verificar_precisa_dos_dois() -> None:
    recusado = _detector([0.9, 0.1], [0.2, 0.0], modo="verificar")
    assert _rodar(recusado, 2) == [False, False]
    assert recusado.eventos[0][0] == "rejeitado"
    aceito = _detector([0.9], [0.8], modo="verificar")
    assert _rodar(aceito, 1) == [True]


def test_sem_pessoal_vale_o_pronto() -> None:
    detector = _detector([0.5, 0.9], None)
    assert _rodar(detector, 2) == [False, True]


def test_aquecimento_ignora_o_pessoal_depois_de_reiniciar() -> None:
    detector = _detector([0.0] * 4, [0.9] * 4)
    detector._aquecendo = 2
    assert _rodar(detector, 4) == [False, False, False, True]


def test_quase_vai_para_o_aprendizado_com_o_recuo() -> None:
    detector = _detector([0.0] * 5, [0.5, 0.55, 0.4, 0.1, 0.0])
    _rodar(detector, 5)
    tipo, info = detector.eventos[0]
    assert tipo == "quase" and info["recuo"] == 1 and info["nota"] == pytest.approx(0.55)


def test_trecho_guarda_os_ultimos_3_segundos() -> None:
    detector = _detector([0.0] * 50, None)
    _rodar(detector, 50)
    assert len(detector.trecho()) == at.ANEL_QUADROS * at.QUADRO_BYTES


def test_recarrega_modelo_pessoal_quando_o_arquivo_muda(tmp_path: Path) -> None:
    detector = _detector([0.0], None)
    caminho = tmp_path / "m.npz"
    detector._caminho_pessoal = caminho
    detector._mtime_pessoal = 0.0
    detector._proxima_conferida = 0.0
    detector._conferir_pessoal(forcar=True)
    assert not detector.pessoal_ativo  # ainda nao existe
    modelo, _ = P.treinar(_trechos(30, 1.0, 1), _trechos(80, -1.0, 2))
    assert modelo is not None
    modelo.salvar(caminho)
    detector._conferir_pessoal(forcar=True)
    assert detector.pessoal_ativo
    caminho.write_bytes(b"lixo")
    detector._mtime_pessoal = 0.0
    detector._conferir_pessoal(forcar=True)
    assert detector.pessoal_ativo  # arquivo ruim: fica com o anterior


# --------------------------------------------------------------------------- ferramenta e config
def test_ferramenta_sem_coletor() -> None:
    assert (
        AtivacaoTools().avaliar_ativacao(False)
        == "O aprendizado da palavra de ativação está desligado."
    )


def test_ferramenta_marca_no_coletor(tmp_path: Path) -> None:
    relogio = Relogio()
    col = _coletor(tmp_path, relogio)
    ap.definir_coletor(col)
    col.disparo(_audio(), {})
    assert "não foi" in AtivacaoTools().avaliar_ativacao(False)
    col.dormiu()
    assert [n["origem"] for n in _amostras(col.raiz, ap.NEGATIVAS)] == ["senhor"]


def test_config_do_modelo_pessoal(monkeypatch: Any, tmp_path: Path) -> None:
    padrao = Settings(api_key="x", project_root=tmp_path)
    assert padrao.modo_ativacao == "pessoal" and padrao.aprender_ativacao
    monkeypatch.setenv("JARVIS_ATIVACAO_MODO", "verificar")
    monkeypatch.setenv("JARVIS_APRENDER_ATIVACAO", "nao")
    monkeypatch.setenv("JARVIS_LIMIAR_PESSOAL", "0,8")
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    lido = Settings.from_env(env_file=tmp_path / "nao_existe.env")
    assert lido.modo_ativacao == "verificar"
    assert not lido.aprender_ativacao
    assert lido.limiar_pessoal == pytest.approx(0.8)
    monkeypatch.setenv("JARVIS_ATIVACAO_MODO", "qualquer")
    assert Settings.from_env(env_file=tmp_path / "nao_existe.env").modo_ativacao == "pessoal"


# --------------------------------------------------------------------------- revisao do PR
def test_confirmar_positivo_mantem_os_dados_da_amostra(tmp_path: Path) -> None:
    relogio = Relogio()
    col = _coletor(tmp_path, relogio)
    col.disparo(_audio(), {"nota": 0.9})
    relogio.agora += 1.0
    col.fala("que horas são", None)
    col.resposta()
    col.dormiu()
    col.avaliar(True)  # ja era positivo: mesmo lugar
    pos = _amostras(col.raiz, ap.POSITIVAS)
    assert [(p["origem"], p["alinhamento"]) for p in pos] == [("senhor", "fim")]


def test_negativo_corrigido_para_positivo_volta_ao_alinhamento_da_chamada(
    tmp_path: Path,
) -> None:
    relogio = Relogio()
    col = _coletor(tmp_path, relogio)
    col.disparo(_audio(), {})
    col.dormiu()  # ninguem falou: negativo, trecho todo
    assert _amostras(col.raiz, ap.NEGATIVAS)[0]["alinhamento"] == "todas"
    col.avaliar(True)
    pos = _amostras(col.raiz, ap.POSITIVAS)
    assert [(p["origem"], p["alinhamento"]) for p in pos] == [("senhor", "fim")]
    assert _amostras(col.raiz, ap.NEGATIVAS) == []


def test_extras_so_saem_dos_negativos_do_treino() -> None:
    negativos = _trechos(80, -1.0, 2)
    pedidos: list[list[int]] = []

    def extras(indices: list[int]) -> list[Any]:
        pedidos.append(sorted(indices))
        return [negativos[i] for i in indices[:5]]

    P.treinar(_trechos(30, 1.0, 1), negativos, extras=extras)
    treino, validacao, todos = pedidos
    assert todos == list(range(80))
    assert 0 < len(treino) < 80  # a validacao ficou de fora
    assert not set(treino) & set(validacao)
    assert sorted(treino + validacao) == todos


def test_validacao_exige_janelas_seguidas() -> None:
    modelo, _ = P.treinar(_trechos(30, 1.0, 1), _trechos(80, -1.0, 2))
    assert modelo is not None
    alto, baixo = np.full(FORMA, 1.0), np.full(FORMA, -1.0)
    isolada = np.stack([baixo, alto, baixo]).astype(np.float32)
    seguidas = np.stack([baixo, alto, alto]).astype(np.float32)
    notas = P._nota_de_chamada(modelo, [isolada, seguidas], 2)
    assert notas[0] < 0.5 < notas[1]
    assert P._nota_de_chamada(modelo, [isolada], 1)[0] > 0.5


# --------------------------------------------------------------------------- gravacao guiada
def _fluxo_com_falas(inicios_s: list[float], total_s: float = 10.0) -> Any:
    gerador = np.random.default_rng(3)
    pcm = gerador.normal(0, 40, int(total_s * ap.TAXA))
    for inicio in inicios_s:
        a = int(inicio * ap.TAXA)
        pcm[a : a + int(0.5 * ap.TAXA)] += gerador.normal(0, 4000, int(0.5 * ap.TAXA))
    return pcm.astype(np.int16)


def test_acha_cada_fala_na_gravacao_continua() -> None:
    from jarvis import treinar_ativacao as t

    pcm = _fluxo_com_falas([1.0, 5.0, 8.9])
    falas = t.achar_falas(pcm)
    assert len(falas) == 3
    trechos = t.recortar(pcm, falas)
    assert len(trechos) == 2  # a primeira fala nao tem 3 s de audio antes
    assert all(len(x) == ap.CLIP_BYTES for x in trechos)
    ultimo = np.frombuffer(trechos[-1], np.int16)
    assert np.abs(ultimo[-int(0.6 * ap.TAXA) :]).max() > 2000  # a fala esta no fim do trecho


def test_barulho_longo_nao_vira_fala() -> None:
    from jarvis import treinar_ativacao as t

    pcm = _fluxo_com_falas([])
    pcm[ap.TAXA : 5 * ap.TAXA] += np.int16(5000)  # 4 s seguidos: nao e uma palavra
    assert t.achar_falas(pcm) == []


def test_ambiente_usa_os_quadros_mais_quietos() -> None:
    pcm = _fluxo_com_falas([1.0, 2.0])
    amb = ap._ambiente(pcm)
    assert len(amb) == int(ap.PREPARO_S * ap.TAXA / ap.QUADRO) * ap.QUADRO
    assert np.abs(amb).max() < 1000


class ExtratorFalso:
    def janelas(self, pcm: Any) -> Any:
        quadros = len(pcm) // ap.QUADRO
        sinal = 1.0 if int(np.sign(pcm[: ap.QUADRO].astype(np.int64).sum())) >= 0 else -1.0
        return np.full((quadros, *FORMA), sinal, np.float32)


def test_treino_inclui_a_chamada_invertida_como_negativo(tmp_path: Path, monkeypatch: Any) -> None:
    raiz = tmp_path / "ativ"
    ap.salvar_amostra(raiz, ap.POSITIVAS, "gravacao", _audio(), {"alinhamento": "fim"})
    ap.salvar_amostra(raiz, ap.NEGATIVAS, "gravacao_tv", _audio(), {"alinhamento": "todas"})
    vistos: dict[str, Any] = {}

    def treinar(pos: Any, neg: Any, pp: Any, pn: Any, **kw: Any) -> Any:
        vistos.update(pos=len(pos), neg=len(neg), pesos=list(pn), extras=kw["extras"]([0]))
        return None, P.Relatorio(False, "teste")

    monkeypatch.setattr(P, "treinar", treinar)
    ap.treinar_pasta(raiz, extrator=ExtratorFalso(), salvar=False)  # type: ignore[arg-type]
    assert vistos["pos"] == 1
    assert vistos["neg"] == 2  # a TV + a chamada invertida
    assert vistos["pesos"][-1] == ap.PESO_INVERTIDA
    assert list((raiz / "amostras" / ap.POSITIVAS).glob("*" + ap.CACHE_INVERTIDA))


def test_uma_fala_por_aviso_mesmo_com_ganho_automatico() -> None:
    from jarvis import treinar_ativacao as t

    gerador = np.random.default_rng(5)
    total = int(12 * ap.TAXA)
    pcm = np.zeros(total)  # supressao de ruido: sala em zero
    # 3 avisos (2, 5,5, 9 s); falas: alta + "respiracao" grudada, baixinha, atrasada
    for inicio, dur, nivel in (
        (2.3, 0.5, 9000),
        (2.9, 1.2, 600),
        (6.0, 0.5, 250),
        (9.9, 0.5, 5000),
    ):
        a = int(inicio * ap.TAXA)
        pcm[a : a + int(dur * ap.TAXA)] += gerador.normal(0, nivel, int(dur * ap.TAXA))
    pcm = pcm.astype(np.int16)
    falas = t.falas_por_aviso(pcm, [2.0, 5.5, 9.0])
    assert len(falas) == 3
    assert all(fim - inicio + 1 <= 20 for inicio, fim in falas)


def test_aviso_sem_fala_nao_vira_amostra() -> None:
    from jarvis import treinar_ativacao as t

    pcm = np.zeros(int(8 * ap.TAXA), np.int16)
    assert t.falas_por_aviso(pcm, [2.0, 5.5]) == []
