"""Modelo pessoal da palavra de ativacao: aprende a voz e o jeito de chamar do senhor.

O openWakeWord transforma o audio em "embeddings" (96 numeros a cada 80 ms) com um modelo de
fala generico do Google. A palavra pronta (``hey_jarvis``) e so um classificador pequeno em
cima de 16 desses quadros (1,28 s). O modelo pessoal e mais um classificador desses, so que
treinado com o audio DESTA casa:

- positivos: as chamadas de verdade do senhor (gravadas no treino guiado e as que deram
  conversa no dia a dia);
- negativos: TV, conversa de outras pessoas, a propria voz do senhor pedindo coisas (sem a
  palavra) e os disparos que ele marcou como falsos.

E uma regressao logistica em numpy (sem pickle: o arquivo ``.npz`` so tem numeros, entao nao
roda codigo ao carregar). Treina em segundos na CPU e e refeito sozinho conforme o uso junta
amostras novas (``jarvis.assistants.aprendizado_ativacao``).
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

logger = logging.getLogger(__name__)

QUADROS = 16  # quadros de embedding por janela (1,28 s), igual ao openWakeWord
DIM = 96  # numeros por quadro de embedding
VERSAO = 1

# Portoes de aprovacao: modelo novo so entra em uso se passar nestes numeros.
MIN_POSITIVOS = 15  # trechos positivos (chamadas)
MIN_NEGATIVOS = 40  # trechos negativos
MIN_ACERTO = 0.8  # fracao das chamadas de validacao reconhecidas
# Nenhum trecho negativo da validacao pode disparar: 1% de 3 s ja seria um disparo a cada
# 5 minutos de TV. O limiar fica acima do negativo mais alto, com folga.
MAX_FALSOS = 0.0
FOLGA_LIMIAR = 0.05
LIMIAR_MIN = 0.5
LIMIAR_MAX = 0.95
MAX_JANELAS_NEGATIVAS = 15_000  # limite de memoria no treino


@dataclass
class ModeloPessoal:
    """Classificador linear sobre uma janela de 16 x 96 embeddings."""

    pesos: np.ndarray
    vies: float
    media: np.ndarray
    desvio: np.ndarray
    limiar: float
    info: dict[str, Any] = field(default_factory=dict)

    def notas(self, janelas: np.ndarray) -> np.ndarray:
        """Probabilidade (0..1) de cada janela ``(N, 16, 96)`` ser a chamada."""
        x = _achatar(janelas)
        z = ((x - self.media) / self.desvio) @ self.pesos + self.vies
        return _sigmoide(z)

    def nota(self, janela: np.ndarray) -> float:
        """Nota de uma janela ``(16, 96)`` ou ``(1, 16, 96)``."""
        return float(self.notas(np.asarray(janela).reshape(1, QUADROS, DIM))[0])

    def salvar(self, caminho: Path) -> None:
        """Grava atomico (temporario + replace): o detector nunca le um arquivo pela metade."""
        caminho.parent.mkdir(parents=True, exist_ok=True)
        fd, temporario = tempfile.mkstemp(dir=caminho.parent, suffix=".npz.tmp")
        os.close(fd)
        try:
            with open(temporario, "wb") as arquivo:
                np.savez(
                    arquivo,
                    versao=np.array(VERSAO),
                    pesos=self.pesos.astype(np.float32),
                    vies=np.array(self.vies, dtype=np.float32),
                    media=self.media.astype(np.float32),
                    desvio=self.desvio.astype(np.float32),
                    limiar=np.array(self.limiar, dtype=np.float32),
                    info=np.array(json.dumps(self.info, ensure_ascii=False)),
                )
            os.replace(temporario, caminho)
        finally:
            if os.path.exists(temporario):
                os.unlink(temporario)

    @classmethod
    def carregar(cls, caminho: Path) -> ModeloPessoal:
        """Le o ``.npz`` (sem pickle). Levanta ``ValueError`` se o arquivo nao serve."""
        with np.load(caminho, allow_pickle=False) as dados:
            if int(dados["versao"]) != VERSAO:
                raise ValueError(f"versão de modelo pessoal desconhecida: {int(dados['versao'])}")
            pesos = np.asarray(dados["pesos"], dtype=np.float32)
            media = np.asarray(dados["media"], dtype=np.float32)
            desvio = np.asarray(dados["desvio"], dtype=np.float32)
            if pesos.shape != (QUADROS * DIM,) or media.shape != pesos.shape:
                raise ValueError("modelo pessoal com formato inesperado")
            if desvio.shape != pesos.shape or not np.all(desvio > 0):
                raise ValueError("modelo pessoal com formato inesperado")
            limiar = float(dados["limiar"])
            vies = float(dados["vies"])
            if not LIMIAR_MIN - 1e-6 <= limiar <= LIMIAR_MAX + 1e-6:
                raise ValueError("limiar do modelo pessoal fora da faixa")
            try:
                info = json.loads(str(dados["info"]))
            except ValueError:
                info = {}
        return cls(pesos, vies, media, desvio, limiar, info)


@dataclass
class Relatorio:
    """Resultado de um treino (vai para o log, para o perfil e para o script)."""

    aprovado: bool
    motivo: str
    positivos: int = 0
    negativos: int = 0
    acerto: float = 0.0
    falsos: float = 0.0
    limiar: float = 0.0

    def resumo(self) -> str:
        return (
            f"{'aprovado' if self.aprovado else 'não aprovado'}: {self.motivo} "
            f"(chamadas {self.positivos}, negativos {self.negativos}, "
            f"acerto {self.acerto:.0%}, falsos {self.falsos:.1%}, limiar {self.limiar:.2f})"
        )


def _achatar(janelas: np.ndarray) -> np.ndarray:
    return np.asarray(janelas, dtype=np.float32).reshape(len(janelas), QUADROS * DIM)


def _sigmoide(z: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-np.clip(z, -30.0, 30.0)))


def _ajustar(
    x: np.ndarray, y: np.ndarray, peso_amostra: np.ndarray, l2: float = 1e-2, passos: int = 400
) -> tuple[np.ndarray, float, np.ndarray, np.ndarray]:
    """Regressao logistica com L2 (Adam, lote inteiro). Devolve pesos, vies, media, desvio."""
    media = x.mean(axis=0)
    desvio = x.std(axis=0) + 1e-3
    xn = (x - media) / desvio
    n, d = xn.shape
    w = np.zeros(d, dtype=np.float64)
    b = 0.0
    m_w, v_w = np.zeros(d), np.zeros(d)
    m_b = v_b = 0.0
    taxa, b1, b2, eps = 0.05, 0.9, 0.999, 1e-8
    soma = float(peso_amostra.sum())
    for passo in range(1, passos + 1):
        p = _sigmoide(xn @ w + b)
        erro = (p - y) * peso_amostra
        g_w = xn.T @ erro / soma + l2 * w
        g_b = float(erro.sum() / soma)
        m_w = b1 * m_w + (1 - b1) * g_w
        v_w = b2 * v_w + (1 - b2) * g_w * g_w
        m_b = b1 * m_b + (1 - b1) * g_b
        v_b = b2 * v_b + (1 - b2) * g_b * g_b
        corr1, corr2 = 1 - b1**passo, 1 - b2**passo
        w -= taxa * (m_w / corr1) / (np.sqrt(v_w / corr2) + eps)
        b -= taxa * (m_b / corr1) / (np.sqrt(v_b / corr2) + eps)
    return w.astype(np.float32), float(b), media.astype(np.float32), desvio.astype(np.float32)


def _montar(
    grupos: list[np.ndarray], rotulo: float, pesos: list[float]
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    if not grupos:
        vazio = np.zeros((0, QUADROS * DIM), dtype=np.float32)
        return vazio, np.zeros(0), np.zeros(0)
    x = np.concatenate([_achatar(g) for g in grupos])
    y = np.full(len(x), rotulo)
    w = np.concatenate([np.full(len(g), p) for g, p in zip(grupos, pesos, strict=True)])
    return x, y, w


def _modelo_de(
    pos: list[np.ndarray],
    neg: list[np.ndarray],
    peso_pos: list[float],
    peso_neg: list[float],
    gerador: np.random.Generator,
) -> tuple[np.ndarray, float, np.ndarray, np.ndarray]:
    xp, yp, wp = _montar(pos, 1.0, peso_pos)
    xn, yn, wn = _montar(neg, 0.0, peso_neg)
    if len(xn) > MAX_JANELAS_NEGATIVAS:
        escolha = gerador.choice(len(xn), MAX_JANELAS_NEGATIVAS, replace=False)
        xn, yn, wn = xn[escolha], yn[escolha], wn[escolha]
    # Classes equilibradas: poucas chamadas valem tanto quanto muita TV.
    wp = wp * (len(xn) / max(1, len(xp)))
    x = np.concatenate([xp, xn])
    y = np.concatenate([yp, yn])
    w = np.concatenate([wp, wn])
    return _ajustar(x, y, w)


def _nota_por_trecho(modelo: ModeloPessoal, trechos: list[np.ndarray]) -> np.ndarray:
    """Maior nota de cada trecho (um trecho dispara se qualquer janela dele passa)."""
    return np.array([float(modelo.notas(t).max()) if len(t) else 0.0 for t in trechos])


def _nota_de_chamada(modelo: ModeloPessoal, trechos: list[np.ndarray], seguidas: int) -> np.ndarray:
    """Nota que a chamada alcanca em ``seguidas`` janelas SEGUIDAS, como o detector exige
    ao vivo (uma janela alta sozinha nao conta como reconhecida)."""
    saida = []
    for trecho in trechos:
        notas = modelo.notas(trecho) if len(trecho) else np.zeros(1)
        k = min(max(1, seguidas), len(notas))
        saida.append(max(float(notas[i : i + k].min()) for i in range(len(notas) - k + 1)))
    return np.array(saida)


def treinar(
    positivos: list[np.ndarray],
    negativos: list[np.ndarray],
    peso_positivos: list[float] | None = None,
    peso_negativos: list[float] | None = None,
    semente: int = 7,
    seguidas: int = 2,
    extras: Callable[[list[int]], list[np.ndarray]] | None = None,
) -> tuple[ModeloPessoal | None, Relatorio]:
    """Treina e valida o modelo pessoal.

    Args:
        positivos: um array ``(janelas, 16, 96)`` por trecho com a chamada.
        negativos: um array ``(janelas, 16, 96)`` por trecho sem a chamada.
        peso_positivos/peso_negativos: confianca de cada trecho (gravacao guiada e marcacao
            do senhor valem mais que rotulo deduzido pelo uso).
        seguidas: janelas seguidas acima do limiar para a validacao contar uma chamada como
            reconhecida (o mesmo que o detector exige no modo pessoal).
        extras: recebe os indices (em ``negativos``) que ficaram no TREINO e devolve
            negativos derivados so deles (ex.: audios emendados). Assim nada da validacao
            vaza para o treino por meio dos derivados.

    Returns:
        ``(modelo, relatorio)``; modelo None quando faltam amostras ou a validacao reprovou.
    """
    peso_positivos = peso_positivos or [1.0] * len(positivos)
    peso_negativos = peso_negativos or [1.0] * len(negativos)
    usados_p = [i for i, p in enumerate(positivos) if len(p)]
    usados_n = [i for i, n in enumerate(negativos) if len(n)]
    positivos = [positivos[i] for i in usados_p]
    peso_positivos = [peso_positivos[i] for i in usados_p]
    originais_n = usados_n  # indice no "negativos" de quem chamou (para os extras)
    negativos = [negativos[i] for i in usados_n]
    peso_negativos = [peso_negativos[i] for i in usados_n]
    rel = Relatorio(False, "", len(positivos), len(negativos))
    if len(positivos) < MIN_POSITIVOS or len(negativos) < MIN_NEGATIVOS:
        rel.motivo = (
            f"poucas amostras (precisa de {MIN_POSITIVOS} chamadas e {MIN_NEGATIVOS} negativos)"
        )
        return None, rel
    gerador = np.random.default_rng(semente)
    # Validacao por TRECHO (as janelas do mesmo trecho nunca ficam dos dois lados).
    ordem_p = gerador.permutation(len(positivos))
    ordem_n = gerador.permutation(len(negativos))
    corte_p = max(3, len(positivos) // 5)
    corte_n = max(8, len(negativos) // 5)
    val_p, tre_p = ordem_p[:corte_p], ordem_p[corte_p:]
    val_n, tre_n = ordem_n[:corte_n], ordem_n[corte_n:]
    extras_treino = extras([originais_n[i] for i in tre_n]) if extras else []
    pesos, vies, media, desvio = _modelo_de(
        [positivos[i] for i in tre_p],
        [negativos[i] for i in tre_n] + extras_treino,
        [peso_positivos[i] for i in tre_p],
        [peso_negativos[i] for i in tre_n] + [1.0] * len(extras_treino),
        gerador,
    )
    provisorio = ModeloPessoal(pesos, vies, media, desvio, LIMIAR_MIN)
    notas_p = _nota_de_chamada(provisorio, [positivos[i] for i in val_p], seguidas)
    # Os derivados da validacao (emendados so entre si) tambem sao validacao: as passagens de
    # um som para outro sao onde o modelo mais erra ao vivo.
    extras_val = extras([originais_n[i] for i in val_n]) if extras else []
    notas_n = _nota_por_trecho(provisorio, [negativos[i] for i in val_n] + extras_val)
    # Limiar: acima de quase todo negativo da validacao, nunca abaixo de 0,5.
    limiar = float(np.clip(float(notas_n.max()) + FOLGA_LIMIAR, LIMIAR_MIN, LIMIAR_MAX))
    rel.limiar = limiar
    rel.acerto = float((notas_p >= limiar).mean())
    rel.falsos = float((notas_n >= limiar).mean())
    if rel.acerto < MIN_ACERTO:
        rel.motivo = "reconheceu poucas chamadas na validação (precisa de mais gravações)"
        return None, rel
    if rel.falsos > MAX_FALSOS + 1e-9:
        rel.motivo = "disparou demais em áudio sem a chamada"
        return None, rel
    # Aprovado: refaz com TODAS as amostras e o limiar escolhido.
    extras_todos = extras(list(originais_n)) if extras else []
    pesos, vies, media, desvio = _modelo_de(
        positivos,
        negativos + extras_todos,
        peso_positivos,
        peso_negativos + [1.0] * len(extras_todos),
        gerador,
    )
    # O modelo final e outro (treinou com tudo): o limiar tambem fica acima de todo negativo
    # que ele ja viu, e ele ainda precisa reconhecer as chamadas com esse limiar.
    final = ModeloPessoal(pesos, vies, media, desvio, limiar)
    teto_n = float(_nota_por_trecho(final, negativos + extras_todos).max())
    limiar = float(np.clip(max(limiar, teto_n + FOLGA_LIMIAR), LIMIAR_MIN, LIMIAR_MAX))
    rel.limiar = limiar
    acerto_final = float((_nota_de_chamada(final, positivos, seguidas) >= limiar).mean())
    if acerto_final < MIN_ACERTO:
        rel.motivo = "com o limiar seguro, reconheceu poucas chamadas (precisa de mais gravações)"
        return None, rel
    rel.aprovado = True
    rel.motivo = "modelo pessoal pronto"
    info = {
        "positivos": rel.positivos,
        "negativos": rel.negativos,
        "acerto": round(rel.acerto, 3),
        "falsos": round(rel.falsos, 4),
    }
    return ModeloPessoal(pesos, vies, media, desvio, limiar, info), rel
