"""Aprendizado da palavra de ativacao com o uso: junta amostras, rotula e treina sozinho.

Tudo fica NO PC, em ``%APPDATA%\\Jarvis\\ativacao`` (nada vai para a internet):

- ``amostras/positivas``: trechos de 3 s com a chamada do senhor;
- ``amostras/negativas``: trechos sem a chamada (TV, casa, a voz dele pedindo coisas);
- ``modelo_pessoal.npz``: o modelo treinado (veja ``ativacao_pessoal``);
- ``perfil.json``: contagens, o jeito de chamar (quanto tempo ele leva para emendar o pedido e
  as primeiras palavras depois da chamada) e o resultado do ultimo treino.

De onde vem cada rotulo (do mais forte para o mais fraco):

1. gravacao guiada (``python -m jarvis.treinar_ativacao gravar``): ele diz a chamada N vezes,
   depois fala normalmente e deixa a TV ligada;
2. o senhor avisa ("Jarvis, nao te chamei", "foi a TV"): a ferramenta ``avaliar_ativacao``
   marca a ultima ativacao;
3. chamada repetida: um quase-disparo seguido de uma ativacao de verdade em poucos segundos
   e uma chamada que o detector perdeu (positivo);
4. o uso: ativacao seguida de pedido do senhor (logo depois, no tempo de costume dele) e
   resposta do Jarvis vira positivo; ativacao sem ninguem falar, ou que o Jarvis ignorou por
   nao ser com ele (TV), vira negativo;
5. fundo: em espera, de tempos em tempos um trecho com som da casa vira negativo.

A cada ``NOVAS_PARA_TREINAR`` amostras novas, um treino roda em segundo plano. O modelo novo
so substitui o anterior se passar na validacao; o detector percebe o arquivo novo sozinho.
"""

from __future__ import annotations

import json
import logging
import os
import queue
import re
import threading
import time
import wave
from collections import Counter, deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

try:
    import numpy as np
except ImportError:  # pragma: no cover - sem o extra [ativacao]: so o registro do coletor
    np = None  # type: ignore[assignment]

if TYPE_CHECKING:
    from jarvis.assistants.ativacao_pessoal import ModeloPessoal, Relatorio

logger = logging.getLogger(__name__)

TAXA = 16_000
CLIP_S = 3.0
CLIP_BYTES = int(TAXA * CLIP_S) * 2
QUADRO = 1280  # amostras por quadro de 80 ms
PRIMEIRA_JANELA = 4  # as primeiras janelas misturam o ambiente repetido com o trecho
PREPARO_S = 2.0  # ambiente dado ao extrator antes do trecho (a janela tem 1,28 s)
CACHE = ".j2.npy"  # janelas calculadas (o nome muda quando o jeito de calcular muda)
CACHE_INVERTIDA = ".inv.j2.npy"
PESO_INVERTIDA = 1.5

POSITIVAS = "positivas"
NEGATIVAS = "negativas"
ARQUIVO_MODELO = "modelo_pessoal.npz"
ARQUIVO_PERFIL = "perfil.json"

# Confianca de cada origem no treino.
PESOS_ORIGEM: dict[str, float] = {
    "gravacao": 2.0,
    "gravacao_fala": 2.0,
    "gravacao_tv": 2.0,
    "gravacao_parecidas": 2.0,
    "senhor": 2.0,
    "repetiu": 1.5,
    "ignorada": 1.0,
    "uso": 1.0,
    "silencio": 1.0,
    "fundo": 1.0,
    "fala_apos": 1.0,
}
ORIGENS_FORTES = frozenset(
    {"gravacao", "gravacao_fala", "gravacao_tv", "gravacao_parecidas", "senhor"}
)

REPETIU_S = 8.0  # quase-disparo ate este tempo antes de uma ativacao = chamada perdida
AVALIAR_S = 180.0  # "nao te chamei" vale para a ativacao dos ultimos 3 minutos
FALA_APOS_S = 4.0  # depois disso, o audio da conversa ja nao tem a chamada
FUNDO_INTERVALO_S = 180.0
FUNDO_NIVEL_MIN = 0.01  # RMS minimo (0..1) para valer a pena guardar o fundo
FUNDO_LONGE_S = 10.0  # nada de fundo perto de uma ativacao ou quase
GAP_PADRAO_S = 6.0  # tempo maximo ate o pedido, ate o perfil aprender o dele
NOVAS_PARA_TREINAR = 25
TREINO_INTERVALO_S = 600.0
MAX_POR_PASTA = 1_500
MAX_TEXTO = 120
SEGUIDAS_VALIDACAO = 2  # igual ao detector no modo pessoal (ativacao.SEGUIDAS_PESSOAL)
MAX_EMENDADOS = 400  # negativos emendados por treino (custo de CPU do treino)


def nivel_rms(pcm: bytes) -> float:
    """RMS de 0 a 1 de um trecho PCM16."""
    if len(pcm) < 2:
        return 0.0
    amostras = np.frombuffer(pcm[: len(pcm) // 2 * 2], dtype=np.int16).astype(np.float32)
    return float(np.sqrt(np.mean(amostras * amostras)) / 32768.0)


def gravar_wav(caminho: Path, pcm: bytes) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(caminho), "wb") as arquivo:
        arquivo.setnchannels(1)
        arquivo.setsampwidth(2)
        arquivo.setframerate(TAXA)
        arquivo.writeframes(pcm)


def ler_wav(caminho: Path) -> np.ndarray:
    with wave.open(str(caminho), "rb") as arquivo:
        if (arquivo.getnchannels(), arquivo.getsampwidth(), arquivo.getframerate()) != (
            1,
            2,
            TAXA,
        ):
            raise ValueError(f"{caminho.name}: precisa ser mono, 16 bits, 16 kHz")
        return np.frombuffer(arquivo.readframes(arquivo.getnframes()), dtype=np.int16)


# --------------------------------------------------------------------------- extracao
class Extrator:
    """Calcula as janelas de embeddings de um trecho, do MESMO jeito que o detector ao vivo
    (audio entra em quadros de 80 ms no extrator do openWakeWord)."""

    def __init__(self) -> None:
        from openwakeword import utils

        utils.download_models(model_names=["__nenhum__"])  # so os modelos de base
        self._af = utils.AudioFeatures(inference_framework="onnx")

    def janelas(self, pcm: np.ndarray) -> np.ndarray:
        """``(quadros, 16, 96)``: a janela vista depois de cada quadro do trecho."""
        from jarvis.assistants import ativacao_pessoal

        self._af.reset()
        # Ao vivo, antes de qualquer som ja tem audio da sala no extrator. Aqui o extrator
        # comeca "cheio de ruido sintetico": antes do trecho entra o som mais quieto dele
        # mesmo (o ambiente), para a chamada no comeco do trecho nao virar uma janela estranha.
        ambiente = _ambiente(pcm)
        for inicio in range(0, len(ambiente) - QUADRO + 1, QUADRO):
            self._af(ambiente[inicio : inicio + QUADRO])
        saida = []
        for inicio in range(0, len(pcm) - QUADRO + 1, QUADRO):
            self._af(pcm[inicio : inicio + QUADRO])
            saida.append(self._af.get_features(ativacao_pessoal.QUADROS)[0])
        if not saida:
            return np.zeros((0, ativacao_pessoal.QUADROS, ativacao_pessoal.DIM), np.float32)
        return np.stack(saida).astype(np.float32)


def _ambiente(pcm: np.ndarray, segundos: float = PREPARO_S) -> np.ndarray:
    """Os quadros mais quietos do trecho, repetidos ate ``segundos`` (o som da sala)."""
    quadros = len(pcm) // QUADRO
    total = int(segundos * TAXA / QUADRO)
    if quadros == 0:
        return np.zeros(total * QUADRO, np.int16)
    blocos = pcm[: quadros * QUADRO].reshape(quadros, QUADRO)
    rms = np.sqrt(np.mean(blocos.astype(np.float32) ** 2, axis=1))
    quietos = blocos[np.argsort(rms)[: max(1, quadros // 4)]]
    return np.resize(quietos, (total, QUADRO)).reshape(-1).astype(np.int16)


def fim_da_fala(pcm: np.ndarray) -> int:
    """Indice do ultimo quadro com voz (energia bem acima do fundo do trecho)."""
    quadros = len(pcm) // QUADRO
    if quadros == 0:
        return 0
    blocos = pcm[: quadros * QUADRO].astype(np.float32).reshape(quadros, QUADRO)
    rms = np.sqrt(np.mean(blocos * blocos, axis=1))
    piso = max(float(np.median(rms)) * 3.0, 300.0)
    acima = np.nonzero(rms > piso)[0]
    return int(acima[-1]) if len(acima) else quadros - 1


def selecionar(janelas: np.ndarray, pcm: np.ndarray, meta: dict[str, Any]) -> np.ndarray:
    """Escolhe as janelas que representam a amostra.

    - ``fim``: o trecho termina no disparo; a chamada esta nas ultimas janelas;
    - ``pico``: quase-disparo; a chamada esta ``recuo`` quadros antes do fim;
    - ``energia``: gravacao guiada; a chamada termina onde a voz acaba;
    - ``todas``: negativos; qualquer janela serve.
    """
    total = len(janelas)
    alinhamento = meta.get("alinhamento", "todas")
    if alinhamento == "todas":
        return janelas[PRIMEIRA_JANELA:] if total > PRIMEIRA_JANELA else janelas[-1:]
    if alinhamento == "energia":
        fim = fim_da_fala(pcm)
        indices = [fim + 1, fim + 2, fim + 3]
    else:
        recuo = int(meta.get("recuo", 0)) if alinhamento == "pico" else 0
        fim = total - 1 - max(0, recuo)
        indices = [fim - 1, fim, fim + 1]
    indices = sorted({min(max(i, 0), total - 1) for i in indices}) if total else []
    return janelas[indices] if indices else janelas[:0]


# --------------------------------------------------------------------------- pasta
def pasta_padrao() -> Path:
    from jarvis.armazenamento import pasta_usuario

    return pasta_usuario() / "ativacao"


def _nome_novo(pasta: Path, origem: str) -> Path:
    marca = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    return pasta / f"{marca}_{origem}.wav"


def salvar_amostra(
    raiz: Path, rotulo: str, origem: str, pcm: bytes, meta: dict[str, Any] | None = None
) -> Path:
    """Grava o WAV e o JSON da amostra; devolve o caminho do WAV."""
    pasta = raiz / "amostras" / rotulo
    caminho = _nome_novo(pasta, origem)
    gravar_wav(caminho, pcm)
    dados = {
        "origem": origem,
        "rotulo": rotulo,
        "quando": datetime.now().isoformat(timespec="seconds"),
    }
    dados.update(meta or {})
    caminho.with_suffix(".json").write_text(json.dumps(dados, ensure_ascii=False), "utf-8")
    _podar(pasta)
    return caminho


def _arquivos_da_amostra(wav: Path) -> list[Path]:
    return [
        wav,
        wav.with_suffix(".json"),
        wav.with_suffix(".npy"),
        wav.with_suffix(CACHE),
        wav.with_suffix(CACHE_INVERTIDA),
    ]


def mover_amostra(wav: Path, rotulo: str, origem: str) -> Path:
    """Troca o rotulo de uma amostra ja gravada (o senhor corrigiu)."""
    destino_pasta = wav.parent.parent / rotulo
    destino_pasta.mkdir(parents=True, exist_ok=True)
    novo = destino_pasta / wav.name
    meta = _ler_meta(wav)
    meta.update({"rotulo": rotulo, "origem": origem})
    # Amostra de ativacao: a chamada esta no fim do trecho; negativo usa o trecho todo.
    meta["alinhamento"] = "todas" if rotulo == NEGATIVAS else "fim"
    if novo != wav:
        os.replace(wav, novo)
        for velho in _arquivos_da_amostra(wav)[1:]:
            if velho.exists():
                velho.unlink()
    else:  # mesmo rotulo (o senhor confirmou): so a origem e o cache mudam
        for cache in _arquivos_da_amostra(wav)[2:]:
            if cache.exists():
                cache.unlink()
    novo.with_suffix(".json").write_text(json.dumps(meta, ensure_ascii=False), "utf-8")
    return novo


def _ler_meta(wav: Path) -> dict[str, Any]:
    try:
        dados = json.loads(wav.with_suffix(".json").read_text("utf-8"))
        return dados if isinstance(dados, dict) else {}
    except (OSError, ValueError):
        return {}


def _podar(pasta: Path) -> None:
    """Mantem no maximo ``MAX_POR_PASTA`` amostras; sai primeiro a mais velha de rotulo fraco."""
    wavs = sorted(pasta.glob("*.wav"))
    excesso = len(wavs) - MAX_POR_PASTA
    if excesso <= 0:
        return
    fracas = [w for w in wavs if _ler_meta(w).get("origem") not in ORIGENS_FORTES]
    for wav in (fracas + wavs)[:excesso]:
        for arquivo in _arquivos_da_amostra(wav):
            if arquivo.exists():
                arquivo.unlink()


def contar_amostras(raiz: Path) -> dict[str, Counter[str]]:
    contagem: dict[str, Counter[str]] = {POSITIVAS: Counter(), NEGATIVAS: Counter()}
    for rotulo in contagem:
        for wav in (raiz / "amostras" / rotulo).glob("*.wav"):
            contagem[rotulo][str(_ler_meta(wav).get("origem", "?"))] += 1
    return contagem


def treinar_pasta(
    raiz: Path, extrator: Extrator | None = None, salvar: bool = True
) -> tuple[ModeloPessoal | None, Relatorio]:
    """Le as amostras, calcula as janelas (com cache ``.npy``), treina e, se aprovado, grava
    o modelo (o anterior fica como ``modelo_pessoal.anterior.npz``)."""
    from jarvis.assistants import ativacao_pessoal

    extrator = extrator or Extrator()
    grupos: dict[str, list[np.ndarray]] = {POSITIVAS: [], NEGATIVAS: []}
    pesos: dict[str, list[float]] = {POSITIVAS: [], NEGATIVAS: []}
    audios_negativos: list[Path | None] = []
    invertidas: list[np.ndarray] = []
    for rotulo in grupos:
        for wav in sorted((raiz / "amostras" / rotulo).glob("*.wav")):
            meta = _ler_meta(wav)
            cache = wav.with_suffix(CACHE)
            try:
                if cache.exists() and cache.stat().st_mtime >= wav.stat().st_mtime:
                    selecionadas = np.load(cache, allow_pickle=False)
                else:
                    pcm = ler_wav(wav)
                    selecionadas = selecionar(extrator.janelas(pcm), pcm, meta)
                    np.save(cache, selecionadas, allow_pickle=False)
            except (OSError, ValueError, EOFError):
                logger.warning("amostra de ativação ignorada: %s", wav.name, exc_info=True)
                continue
            grupos[rotulo].append(selecionadas)
            pesos[rotulo].append(PESOS_ORIGEM.get(str(meta.get("origem")), 1.0))
            if rotulo == NEGATIVAS:
                audios_negativos.append(wav)
            else:
                invertida = _invertida(wav, extrator)
                if invertida is not None:
                    invertidas.append(invertida)
    # A chamada de tras para frente: mesma voz, mesmo volume, mesmo silencio em volta, mas
    # sem a palavra. Sem isso o modelo aprende "qualquer palavra curta depois de silencio".
    grupos[NEGATIVAS].extend(invertidas)
    pesos[NEGATIVAS].extend([PESO_INVERTIDA] * len(invertidas))
    audios_negativos.extend([None] * len(invertidas))

    # Ao vivo o audio e continuo: a janela pega o fim de um som e o comeco de outro (corte de
    # cena na TV, alguem comeca a falar). Os negativos emendados ensinam essas passagens; sao
    # montados so com os negativos que ficaram no treino (nada da validacao vaza).
    def emendados(indices: list[int]) -> list[np.ndarray]:
        wavs = [w for w in (audios_negativos[i] for i in indices) if w is not None]
        return _negativos_emendados(wavs, extrator)

    modelo, relatorio = ativacao_pessoal.treinar(
        grupos[POSITIVAS],
        grupos[NEGATIVAS],
        pesos[POSITIVAS],
        pesos[NEGATIVAS],
        seguidas=SEGUIDAS_VALIDACAO,
        extras=emendados,
    )
    if modelo is not None and salvar:
        atual = raiz / ARQUIVO_MODELO
        if atual.exists():
            os.replace(atual, raiz / "modelo_pessoal.anterior.npz")
        modelo.salvar(atual)
    return modelo, relatorio


def _invertida(wav: Path, extrator: Extrator) -> np.ndarray | None:
    """Janelas da chamada invertida no tempo (negativo gerado da propria chamada)."""
    cache = wav.with_suffix(CACHE_INVERTIDA)
    try:
        if cache.exists() and cache.stat().st_mtime >= wav.stat().st_mtime:
            return np.load(cache, allow_pickle=False)
        pcm = ler_wav(wav)[::-1].copy()
        janelas = selecionar(extrator.janelas(pcm), pcm, {"alinhamento": "todas"})
        np.save(cache, janelas, allow_pickle=False)
        return janelas
    except (OSError, ValueError, EOFError):
        logger.warning("não consegui inverter a amostra %s", wav.name, exc_info=True)
        return None


def _negativos_emendados(
    wavs: list[Path], extrator: Extrator, maximo: int = MAX_EMENDADOS
) -> list[np.ndarray]:
    """Emenda ate ``maximo`` negativos sorteados num audio so e devolve as janelas dele, em
    grupos do tamanho de um trecho (cada grupo conta como um negativo na validacao)."""
    if len(wavs) < 2:
        return []
    gerador = np.random.default_rng(len(wavs))
    escolhidos = [wavs[i] for i in gerador.permutation(len(wavs))[:maximo]]
    partes = []
    for wav in escolhidos:
        try:
            partes.append(ler_wav(wav))
        except (OSError, ValueError, EOFError):
            continue
    if len(partes) < 2:
        return []
    janelas = extrator.janelas(np.concatenate(partes))[PRIMEIRA_JANELA:]
    passo = int(CLIP_S * TAXA / QUADRO)
    return [janelas[i : i + passo] for i in range(0, len(janelas), passo)]


# --------------------------------------------------------------------------- coletor
@dataclass
class _Ativacao:
    """Uma ativacao pela palavra, acompanhada ate a janela fechar."""

    inicio: float
    audio: bytes
    meta: dict[str, Any]
    primeira_fala: float | None = None
    texto: str = ""
    respondeu: bool = False
    rotulo_senhor: bool | None = None
    fala_apos: bytes | None = None
    wav: Path | None = None  # depois de gravada
    fechada: float | None = None
    extras: list[Path] = field(default_factory=list)


class Coletor:
    """Junta e rotula amostras durante o uso. Nunca derruba o microfone: todo erro vai para o
    log e a gravacao em disco roda numa thread propria.

    Args:
        raiz: pasta de dados (``%APPDATA%\\Jarvis\\ativacao``).
        relogio: relogio monotonic (testes trocam).
        treinar: funcao de treino (testes trocam); None usa ``treinar_pasta``.
        sincrono: grava na hora, sem thread (testes).
    """

    def __init__(
        self,
        raiz: Path,
        relogio: Callable[[], float] = time.monotonic,
        treinar: Callable[[Path], tuple[ModeloPessoal | None, Relatorio]] | None = None,
        sincrono: bool = False,
    ) -> None:
        self.raiz = raiz
        self._relogio = relogio
        self._treinar = treinar or treinar_pasta
        self._sincrono = sincrono
        self._trava = threading.RLock()  # o modo sincrono (testes) grava com ela na mao
        self._atual: _Ativacao | None = None
        self._ultima: _Ativacao | None = None
        self._quases: deque[tuple[float, bytes, dict[str, Any]]] = deque(maxlen=6)
        self._ultimo_fundo = relogio()
        self._ultimo_evento = -1e9
        self._treinando = False
        self._ultimo_treino = -1e9
        self._fila: queue.Queue[Callable[[], None]] = queue.Queue()
        self._perfil = self._ler_perfil()
        if not sincrono:
            threading.Thread(
                target=self._trabalhar, name="aprendizado-ativacao", daemon=True
            ).start()

    # ------------------------------------------------------------ perfil
    def _ler_perfil(self) -> dict[str, Any]:
        try:
            dados = json.loads((self.raiz / ARQUIVO_PERFIL).read_text("utf-8"))
            if isinstance(dados, dict):
                return dados
        except (OSError, ValueError):
            pass
        return {"novas": 0, "gaps": [], "inicios": {}}

    def _gravar_perfil(self) -> None:
        self.raiz.mkdir(parents=True, exist_ok=True)
        temporario = self.raiz / (ARQUIVO_PERFIL + ".tmp")
        temporario.write_text(json.dumps(self._perfil, ensure_ascii=False, indent=1), "utf-8")
        os.replace(temporario, self.raiz / ARQUIVO_PERFIL)

    def limite_gap(self) -> float:
        """Tempo maximo entre a chamada e o pedido para o uso contar como chamada de verdade:
        aprende com o costume dele (o dobro do mais demorado de 90% das vezes)."""
        gaps = [float(g) for g in self._perfil.get("gaps", []) if isinstance(g, int | float)]
        if len(gaps) < 5:
            return GAP_PADRAO_S
        return float(np.clip(np.quantile(gaps, 0.9) * 2.0, 2.0, 12.0))

    def perfil(self) -> dict[str, Any]:
        with self._trava:
            return json.loads(json.dumps(self._perfil))

    # ------------------------------------------------------------ eventos (thread do mic)
    def evento_detector(self, tipo: str, audio: bytes, info: dict[str, Any]) -> None:
        """Chamado pelo detector: ``quase`` (nota alta sem disparar) ou ``rejeitado`` (o
        modelo pronto disparou e o pessoal recusou). Fica guardado alguns segundos: se a
        ativacao vier logo depois, era uma chamada perdida."""
        with self._trava:
            agora = self._relogio()
            self._ultimo_evento = agora
            self._quases.append((agora, audio[-CLIP_BYTES:], dict(info, tipo=tipo)))

    def disparo(self, audio: bytes, info: dict[str, Any]) -> None:
        """A palavra abriu a janela de conversa."""
        with self._trava:
            agora = self._relogio()
            self._ultimo_evento = agora
            self._fechar_locked(agora)  # seguranca: uma anterior que nao fechou
            self._atual = _Ativacao(agora, audio[-CLIP_BYTES:], dict(info, alinhamento="fim"))
            for quando, trecho, meta in self._quases:
                if agora - quando <= REPETIU_S:
                    meta = dict(meta, alinhamento="pico")
                    self._agendar(lambda t=trecho, m=meta: self._salvar(POSITIVAS, "repetiu", t, m))
            self._quases.clear()

    def fala(self, texto: str, trecho: Callable[[], bytes] | None = None) -> None:
        """Transcricao do senhor com a janela aberta."""
        with self._trava:
            atual = self._atual
            if atual is None or not texto.strip():
                return
            agora = self._relogio()
            if atual.primeira_fala is None:
                atual.primeira_fala = agora - atual.inicio
            if len(atual.texto) < MAX_TEXTO:
                atual.texto = (atual.texto + " " + texto.strip()).strip()[:MAX_TEXTO]
            pegar = trecho is not None and atual.fala_apos is None
            pegar = pegar and agora - atual.inicio >= FALA_APOS_S
        if pegar and trecho is not None:
            audio = trecho()[-CLIP_BYTES:]
            if nivel_rms(audio) >= FUNDO_NIVEL_MIN:
                with self._trava:
                    if self._atual is atual:
                        atual.fala_apos = audio

    def resposta(self) -> None:
        """O Jarvis respondeu (fala ou acao) dentro da janela."""
        with self._trava:
            if self._atual is not None:
                self._atual.respondeu = True

    def dormiu(self) -> None:
        """A janela fechou: decide o rotulo da ativacao."""
        with self._trava:
            self._fechar_locked(self._relogio())

    def fundo(self, trecho: Callable[[], bytes]) -> None:
        """Em espera: de tempos em tempos guarda um trecho do som da casa como negativo."""
        agora = self._relogio()
        with self._trava:
            if agora - self._ultimo_fundo < FUNDO_INTERVALO_S:
                return
            if self._atual is not None or agora - self._ultimo_evento < FUNDO_LONGE_S:
                return
            self._ultimo_fundo = agora
        audio = trecho()[-CLIP_BYTES:]
        if len(audio) >= CLIP_BYTES // 2 and nivel_rms(audio) >= FUNDO_NIVEL_MIN:
            self._agendar(lambda: self._salvar(NEGATIVAS, "fundo", audio, {"alinhamento": "todas"}))

    def avaliar(self, foi_comigo: bool) -> str:
        """O senhor disse se a ultima ativacao foi com ele (ferramenta ``avaliar_ativacao``)."""
        with self._trava:
            agora = self._relogio()
            alvo = self._atual
            if alvo is None and self._ultima is not None:
                if agora - (self._ultima.fechada or 0.0) <= AVALIAR_S:
                    alvo = self._ultima
            if alvo is None:
                return "Não encontrei uma ativação recente para marcar."
            alvo.rotulo_senhor = bool(foi_comigo)
            ja_gravada = alvo.wav
        if ja_gravada is not None:
            self._agendar(lambda: self._corrigir(alvo))
        if foi_comigo:
            return "Anotado: essa chamada foi sua. Vou usar para reconhecer melhor a sua voz."
        return "Anotado: não foi com o senhor. Vou aprender a não disparar com esse som."

    # ------------------------------------------------------------ decisao
    def _rotulo(self, ativ: _Ativacao) -> tuple[str, str] | None:
        if ativ.rotulo_senhor is not None:
            return (POSITIVAS if ativ.rotulo_senhor else NEGATIVAS), "senhor"
        if ativ.primeira_fala is None:
            return NEGATIVAS, "silencio"  # ninguem falou depois da "chamada"
        if not ativ.respondeu:
            return NEGATIVAS, "ignorada"  # ele ficou quieto: nao era com ele (TV)
        if ativ.primeira_fala <= self.limite_gap():
            return POSITIVAS, "uso"
        return None  # duvida: nao vira amostra

    def _fechar_locked(self, agora: float) -> None:
        ativ = self._atual
        if ativ is None:
            return
        self._atual = None
        ativ.fechada = agora
        self._ultima = ativ
        decisao = self._rotulo(ativ)
        logger.info(
            "aprendizado da ativação: %s",
            "descartada (dúvida)" if decisao is None else f"{decisao[0]} ({decisao[1]})",
        )
        if decisao is None:
            return
        if decisao[0] == POSITIVAS and ativ.primeira_fala is not None:
            gaps = list(self._perfil.get("gaps", []))[-49:] + [round(ativ.primeira_fala, 2)]
            self._perfil["gaps"] = gaps
            inicio = " ".join(re.findall(r"\w+", ativ.texto.lower())[:2])
            if inicio:
                inicios = Counter(self._perfil.get("inicios", {}))
                inicios[inicio] += 1
                self._perfil["inicios"] = dict(inicios.most_common(20))
        self._agendar(lambda: self._gravar_ativacao(ativ, *decisao))

    # ------------------------------------------------------------ disco (thread propria)
    def _agendar(self, tarefa: Callable[[], None]) -> None:
        if self._sincrono:
            self._rodar(tarefa)
        else:
            self._fila.put(tarefa)

    def _trabalhar(self) -> None:
        while True:
            self._rodar(self._fila.get())

    @staticmethod
    def _rodar(tarefa: Callable[[], None]) -> None:
        try:
            tarefa()
        except Exception:  # noqa: BLE001 - aprender nunca derruba o Jarvis
            logger.warning("falha no aprendizado da ativação", exc_info=True)

    def _salvar(self, rotulo: str, origem: str, audio: bytes, meta: dict[str, Any]) -> Path:
        caminho = salvar_amostra(self.raiz, rotulo, origem, audio, meta)
        with self._trava:
            self._perfil["novas"] = int(self._perfil.get("novas", 0)) + 1
            self._gravar_perfil()
        self._talvez_treinar()
        return caminho

    def _gravar_ativacao(self, ativ: _Ativacao, rotulo: str, origem: str) -> None:
        meta = dict(ativ.meta)
        if rotulo == NEGATIVAS:
            meta["alinhamento"] = "todas"
        ativ.wav = self._salvar(rotulo, origem, ativ.audio, meta)
        if rotulo == POSITIVAS and ativ.fala_apos is not None:
            # A voz dele pedindo algo, sem a chamada: ensina que voz dele nao basta.
            extra = self._salvar(NEGATIVAS, "fala_apos", ativ.fala_apos, {"alinhamento": "todas"})
            ativ.extras.append(extra)
        with self._trava:
            corrigir = ativ.rotulo_senhor is not None and origem != "senhor"
        if corrigir:  # o senhor marcou enquanto gravava
            self._corrigir(ativ)

    def _corrigir(self, ativ: _Ativacao) -> None:
        if ativ.wav is None or not ativ.wav.exists():
            return
        rotulo = POSITIVAS if ativ.rotulo_senhor else NEGATIVAS
        ativ.wav = mover_amostra(ativ.wav, rotulo, "senhor")
        if rotulo == NEGATIVAS:
            for extra in ativ.extras:  # a "fala depois" nao era dele conversando
                for arquivo in _arquivos_da_amostra(extra):
                    if arquivo.exists():
                        arquivo.unlink()
            ativ.extras.clear()

    def _talvez_treinar(self) -> None:
        with self._trava:
            if self._treinando or int(self._perfil.get("novas", 0)) < NOVAS_PARA_TREINAR:
                return
            if self._relogio() - self._ultimo_treino < TREINO_INTERVALO_S:
                return
            self._treinando = True
            self._ultimo_treino = self._relogio()
        if self._sincrono:
            self._treino()
        else:
            threading.Thread(target=self._treino, name="treino-ativacao", daemon=True).start()

    def treinar_agora(self) -> Relatorio | None:
        """Treina ja (usado na partida quando ha amostras e ainda nao ha modelo)."""
        with self._trava:
            if self._treinando:
                return None
            self._treinando = True
            self._ultimo_treino = self._relogio()
        return self._treino()

    def _treino(self) -> Relatorio | None:
        try:
            _modelo, relatorio = self._treinar(self.raiz)
        except Exception:  # noqa: BLE001 - treino falhou: tenta de novo mais tarde
            logger.warning("treino do modelo pessoal falhou", exc_info=True)
            relatorio = None
        with self._trava:
            self._treinando = False
            if relatorio is not None:
                self._perfil["novas"] = 0
                self._perfil["ultimo_treino"] = {
                    "quando": datetime.now().isoformat(timespec="seconds"),
                    "resumo": relatorio.resumo(),
                    "aprovado": relatorio.aprovado,
                }
                self._gravar_perfil()
        if relatorio is not None:
            logger.info("treino do modelo pessoal: %s", relatorio.resumo())
        return relatorio


_padrao: Coletor | None = None


def definir_coletor(coletor: Coletor | None) -> None:
    """O assistente de voz registra o coletor em uso (a ferramenta usa este)."""
    global _padrao
    _padrao = coletor


def coletor_atual() -> Coletor | None:
    return _padrao
