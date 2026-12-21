"""Voz do dono: o Jarvis so acorda quando quem chamou foi o senhor (e nao a TV).

Depois que a palavra de ativacao dispara, o portao (``ativacao.PortaoAtivacao``) junta a
chamada e o comeco do pedido (~2,5 s) e pergunta aqui se a voz e a do dono. A comparacao e
feita NO PC: um modelo de reconhecimento de locutor transforma o audio em 256 numeros (a
"impressao de voz") e mede a semelhanca (cosseno, de -1 a 1) com a impressao guardada no
cadastro. Nada disso vai para a internet; a internet so e usada uma vez, para baixar o modelo.

- Modelo: WeSpeaker ResNet34 treinado no VoxCeleb (CC BY 4.0), rodado com onnxruntime (o
  mesmo motor do openWakeWord). Baixado de ``URL_MODELO`` e conferido pelo SHA-256.
- Entrada: 80 bandas log-mel no estilo Kaldi, calculadas aqui com numpy.
- Fala curta demais (menos de ``MIN_FALA_S`` de voz, ex.: so "Jarvis" e silencio) nao da para
  julgar: o resultado e ``None`` e o portao deixa passar (melhor do que ficar surdo ao dono).
- Sem modelo ou sem cadastro, a verificacao fica desligada e o Jarvis age como antes.

Ideia e calculo das bandas adaptados do OpenUltron (Apache 2.0,
https://github.com/codeWithNitish01/OpenUltron, ``src/ultron/voice_id.py``).
O cadastro e a calibragem: ``python -m jarvis.cadastrar_voz``.
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Callable, Sequence
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np

logger = logging.getLogger(__name__)

TAXA = 16_000
URL_MODELO = (
    "https://huggingface.co/Wespeaker/wespeaker-voxceleb-resnet34-LM"
    "/resolve/main/voxceleb_resnet34_LM.onnx"
)
SHA256_MODELO = "7bb2f06e9df17cdf1ef14ee8a15ab08ed28e8d0ef5054ee135741560df2ec068"
ARQUIVO_MODELO = "voxceleb_resnet34_LM.onnx"
ARQUIVO_IMPRESSAO = "dono.npy"
ARQUIVO_PERFIL = "perfil.json"
# Ultimos trechos julgados ao vivo (WAV com a nota no nome), so no PC, para recalibrar.
PASTA_ULTIMAS = "ultimas"
MAX_ULTIMAS = 40
# No OpenUltron, o dono ficou entre 0,36 e 0,54 e outras vozes perto de 0,1. O cadastro
# calibra o limiar com a TV gravada no treino da palavra; este e so o ponto de partida.
LIMIAR_PADRAO = 0.3
MIN_FALA_S = 0.8
LIMIAR_MIN, LIMIAR_MAX = 0.1, 0.8

Embutidor = Callable[[np.ndarray], np.ndarray]


class ErroVoz(RuntimeError):
    """Modelo de voz indisponivel (onnxruntime ausente, download falhou, arquivo ruim)."""


def pasta_padrao() -> Path:
    """``%APPDATA%\\Jarvis\\voz``: modelo, impressao de voz e limiar calibrado."""
    from jarvis.armazenamento import pasta_usuario

    return pasta_usuario() / "voz"


# ------------------------------------------------------------------ audio -> numeros
def pcm_para_float(pcm: bytes | np.ndarray) -> np.ndarray:
    """PCM16 (bytes ou int16) para float32 de -1 a 1."""
    if isinstance(pcm, bytes | bytearray | memoryview):
        dados = np.frombuffer(bytes(pcm)[: len(pcm) // 2 * 2], dtype=np.int16)
    else:
        dados = np.asarray(pcm)
    if dados.dtype == np.int16:
        return dados.astype(np.float32) / 32768.0
    return dados.astype(np.float32)


@lru_cache(maxsize=1)
def _bancos_mel() -> np.ndarray:
    """80 filtros triangulares mel sobre 256 faixas da FFT (20 Hz a 8 kHz), como o Kaldi."""

    def mel(f: Any) -> Any:
        return 1127.0 * np.log(1.0 + np.asarray(f) / 700.0)

    bordas = np.linspace(mel(20.0), mel(TAXA / 2), 82)
    faixas = mel(np.arange(256) * TAXA / 512)
    baixo, meio, alto = bordas[:-2, None], bordas[1:-1, None], bordas[2:, None]
    subida = (faixas - baixo) / (meio - baixo)
    descida = (alto - faixas) / (alto - meio)
    return np.maximum(0.0, np.minimum(subida, descida))  # (80, 256)


def bandas(audio: np.ndarray) -> np.ndarray:
    """(quadros, 80) log-mel com media tirada, como o Kaldi/WeSpeaker (25 ms a cada 10 ms)."""
    x = np.asarray(audio, dtype=np.float64) * 32768.0
    n = 1 + (len(x) - 400) // 160
    if n < 1:
        raise ValueError("áudio curto demais")
    quadros = x[np.arange(400)[None, :] + 160 * np.arange(n)[:, None]]
    quadros -= quadros.mean(axis=1, keepdims=True)
    quadros[:, 1:] -= 0.97 * quadros[:, :-1].copy()
    quadros[:, 0] *= 0.03
    janela = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(400) / 399)) ** 0.85
    potencia = np.abs(np.fft.rfft(quadros * janela, 512)) ** 2
    feats = np.log(np.maximum(potencia[:, :256] @ _bancos_mel().T, 1.19e-7))
    return (feats - feats.mean(axis=0)).astype(np.float32)


def segundos_de_fala(audio: np.ndarray) -> float:
    """Segundos com voz: quadros de 20 ms acima de 15% do quadro mais alto.

    Um "Jarvis" curto num trecho de 2,5 s e quase todo silencio; julgar o silencio recusava o
    dono. (Ponto de partida do OpenUltron; um detector de voz de verdade se errar muito.)
    """
    quadros = np.asarray(audio)[: len(audio) // 320 * 320].reshape(-1, 320)
    if not len(quadros):
        return 0.0
    rms = np.sqrt((quadros.astype(np.float64) ** 2).mean(axis=1))
    pico = float(rms.max())
    return float((rms > 0.15 * pico).sum() * 0.02) if pico > 0 else 0.0


def so_fala(audio: np.ndarray) -> np.ndarray:
    """Junta so os pedacos de 20 ms com voz (com 40 ms de folga de cada lado).

    A impressao de voz de um trecho com muito silencio (ex.: "Jarvis", pausa esperando o bip,
    pedido) sai diluida: a nota do dono caia de ~0,8 para ~0,4. Sem o silencio, ela fica igual
    a da fala corrida do cadastro.
    """
    audio = np.asarray(audio, dtype=np.float32)
    quadros = audio[: len(audio) // 320 * 320].reshape(-1, 320)
    if not len(quadros):
        return audio
    rms = np.sqrt((quadros.astype(np.float64) ** 2).mean(axis=1))
    pico = float(rms.max())
    if pico <= 0:
        return audio
    voz = rms > 0.15 * pico
    voz = np.convolve(voz.astype(int), np.ones(5, dtype=int), mode="same") > 0
    juntos = quadros[voz].reshape(-1)
    return juntos if len(juntos) >= 400 else audio


def impressao_de(embutir: Embutidor, audio: np.ndarray) -> np.ndarray:
    """Impressao de voz de um trecho, so com a parte falada (igual no cadastro e ao vivo)."""
    return embutir(so_fala(audio))


# ------------------------------------------------------------------ modelo
def baixar_modelo(pasta: Path, obter: Callable[[str], bytes] | None = None) -> Path:
    """Garante o modelo em ``pasta`` conferido pelo SHA-256 (baixa se faltar ou nao bater).

    Raises:
        ErroVoz: download falhou ou o arquivo nao bate com o SHA-256 esperado.
    """
    caminho = pasta / ARQUIVO_MODELO
    if caminho.is_file() and _sha256(caminho.read_bytes()) == SHA256_MODELO:
        return caminho
    pasta.mkdir(parents=True, exist_ok=True)
    try:
        dados = (obter or _baixar)(URL_MODELO)
    except Exception as erro:  # noqa: BLE001 - rede, certificado, 404
        raise ErroVoz(f"não consegui baixar o modelo de voz: {erro}") from erro
    if _sha256(dados) != SHA256_MODELO:
        raise ErroVoz("o modelo de voz baixado não confere (SHA-256 diferente); não usei")
    temporario = caminho.with_suffix(".part")
    temporario.write_bytes(dados)
    temporario.replace(caminho)
    return caminho


def _sha256(dados: bytes) -> str:
    return hashlib.sha256(dados).hexdigest()


def _baixar(url: str) -> bytes:  # pragma: no cover - rede
    import httpx

    from jarvis.rede import contexto_ssl

    resposta = httpx.get(url, follow_redirects=True, timeout=180, verify=contexto_ssl())
    resposta.raise_for_status()
    return resposta.content


class ModeloVoz:
    """Transforma um trecho de audio em impressao de voz (256 numeros de tamanho 1)."""

    def __init__(self, caminho: Path) -> None:
        try:
            import onnxruntime as ort
        except ImportError as erro:
            raise ErroVoz(
                "onnxruntime não está instalado. Rode: python -m pip install -e .[ativacao]"
            ) from erro
        try:
            opcoes = ort.SessionOptions()
            opcoes.intra_op_num_threads = 2  # nao disputa a CPU com o resto do Jarvis
            self._sessao = ort.InferenceSession(
                str(caminho), sess_options=opcoes, providers=["CPUExecutionProvider"]
            )
        except Exception as erro:  # noqa: BLE001 - arquivo corrompido
            raise ErroVoz(f"não consegui abrir o modelo de voz: {erro}") from erro
        self._entrada = self._sessao.get_inputs()[0].name

    def __call__(self, audio: np.ndarray) -> np.ndarray:
        saida = self._sessao.run(None, {self._entrada: bandas(audio)[None]})[0][0]
        return _unitario(np.asarray(saida, dtype=np.float32))


def _unitario(v: np.ndarray) -> np.ndarray:
    norma = float(np.linalg.norm(v))
    return v / norma if norma > 0 else v


# ------------------------------------------------------------------ cadastro
def impressao(embutir: Embutidor, clipes: Sequence[np.ndarray]) -> np.ndarray:
    """Impressao de voz do dono: a media (normalizada) das impressoes de cada clipe."""
    if not clipes:
        raise ValueError("nenhum clipe de voz")
    return _unitario(np.mean([impressao_de(embutir, c) for c in clipes], axis=0).astype(np.float32))


def salvar(pasta: Path, dono: np.ndarray, perfil: dict[str, Any]) -> None:
    pasta.mkdir(parents=True, exist_ok=True)
    np.save(pasta / ARQUIVO_IMPRESSAO, np.asarray(dono, dtype=np.float32))
    (pasta / ARQUIVO_PERFIL).write_text(
        json.dumps(perfil, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def esquecer(pasta: Path) -> bool:
    """Apaga a impressao (o Jarvis volta a ouvir qualquer voz). True se havia uma."""
    havia = (pasta / ARQUIVO_IMPRESSAO).exists()
    (pasta / ARQUIVO_IMPRESSAO).unlink(missing_ok=True)
    (pasta / ARQUIVO_PERFIL).unlink(missing_ok=True)
    return havia


def ler_perfil(pasta: Path) -> dict[str, Any]:
    try:
        dados = json.loads((pasta / ARQUIVO_PERFIL).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return dados if isinstance(dados, dict) else {}


def escolher_limiar(
    notas_dono: Sequence[float], notas_outros: Sequence[float]
) -> tuple[float, str]:
    """Limiar entre a voz do dono e as outras (TV), com a explicacao.

    Usa o 5o percentil do dono e o 99o das outras vozes: separados, fica no meio; misturados,
    prefere recusar a TV (o dono so precisa chamar de novo) e avisa.
    """
    if not notas_dono or not notas_outros:
        return LIMIAR_PADRAO, "sem amostras para calibrar: uso o limiar padrão"
    dono = float(np.percentile(notas_dono, 5))
    outros = float(np.percentile(notas_outros, 99))
    if dono > outros:
        limiar = (dono + outros) / 2
        motivo = f"separou bem (dono a partir de {dono:.2f}, outras vozes até {outros:.2f})"
    else:
        limiar = outros + 0.02
        motivo = (
            f"misturou (dono a partir de {dono:.2f}, outras vozes até {outros:.2f}): "
            "às vezes o senhor vai precisar chamar de novo"
        )
    return float(min(max(limiar, LIMIAR_MIN), LIMIAR_MAX)), motivo


# ------------------------------------------------------------------ verificacao
class VerificadorVoz:
    """Diz se um trecho e a voz do dono.

    Args:
        embutir: audio float -> impressao unitaria (``ModeloVoz`` ou um falso nos testes).
        dono: impressao de voz cadastrada.
        limiar: semelhanca minima para ser o dono.
    """

    def __init__(
        self,
        embutir: Embutidor,
        dono: np.ndarray,
        limiar: float,
        guardar_em: Path | None = None,
    ) -> None:
        self._embutir = embutir
        self._dono = _unitario(np.asarray(dono, dtype=np.float32))
        self.limiar = float(limiar)
        self.ultima_nota: float | None = None
        self._guardar_em = guardar_em

    @classmethod
    def carregar(cls, pasta: Path | None = None, limiar: float = 0.0) -> VerificadorVoz | None:
        """Verificador do cadastro em ``pasta``; None se nao ha cadastro (fica desligado).

        Args:
            limiar: > 0 manda; 0 usa o calibrado no cadastro (ou o padrao).

        Raises:
            ErroVoz: ha cadastro, mas o modelo nao abre.
        """
        pasta = pasta or pasta_padrao()
        arquivo = pasta / ARQUIVO_IMPRESSAO
        if not arquivo.is_file():
            return None
        modelo = pasta / ARQUIVO_MODELO
        if not modelo.is_file():
            raise ErroVoz(f"modelo de voz ausente em {modelo}; rode o cadastro de novo")
        if limiar <= 0:
            limiar = float(ler_perfil(pasta).get("limiar") or LIMIAR_PADRAO)
        return cls(ModeloVoz(modelo), np.load(arquivo), limiar, guardar_em=pasta / PASTA_ULTIMAS)

    def nota(self, pcm: bytes | np.ndarray) -> float | None:
        """Semelhanca com o dono (-1..1), ou None quando nao da para julgar (pouca fala)."""
        audio = pcm_para_float(pcm)
        if segundos_de_fala(audio) < MIN_FALA_S:
            return None
        return float(impressao_de(self._embutir, audio) @ self._dono)

    def e_dono(self, pcm: bytes | np.ndarray) -> bool | None:
        """True = dono, False = outra voz, None = nao deu para julgar (ou o modelo falhou)."""
        try:
            nota = self.nota(pcm)
        except Exception:  # noqa: BLE001 - modelo com problema nunca deixa o Jarvis surdo
            logger.warning("falha na verificação de voz", exc_info=True)
            self.ultima_nota = None
            return None
        self.ultima_nota = nota
        self._guardar(pcm, nota)
        if nota is None:
            return None
        return nota >= self.limiar

    def _guardar(self, pcm: bytes | np.ndarray, nota: float | None) -> None:
        """Guarda o trecho julgado (ultimos ``MAX_ULTIMAS``) para conferir e recalibrar."""
        if self._guardar_em is None:
            return
        try:
            import wave
            from datetime import datetime

            self._guardar_em.mkdir(parents=True, exist_ok=True)
            rotulo = "curta" if nota is None else f"{nota:.2f}"
            nome = f"{datetime.now():%Y%m%d-%H%M%S-%f}_{rotulo}.wav"
            dados = (np.clip(pcm_para_float(pcm), -1, 1) * 32767).astype(np.int16).tobytes()
            with wave.open(str(self._guardar_em / nome), "wb") as arquivo:
                arquivo.setnchannels(1)
                arquivo.setsampwidth(2)
                arquivo.setframerate(TAXA)
                arquivo.writeframes(dados)
            antigos = sorted(self._guardar_em.glob("*.wav"))[:-MAX_ULTIMAS]
            for velho in antigos:
                velho.unlink(missing_ok=True)
        except Exception:  # noqa: BLE001 - diagnostico nunca atrapalha a conversa
            logger.debug("falha ao guardar o trecho da voz", exc_info=True)
