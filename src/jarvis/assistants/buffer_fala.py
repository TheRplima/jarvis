"""Pecas pequenas do buffer de reproducao (jitter buffer) da voz do Jarvis.

O audio do Gemini Live chega pela internet em pedacos de tamanho e ritmo irregulares. Se a
placa de som fica sem dados no meio da fala, a voz "engasga" e soa metalica/robotica. O
``LiveAssistant`` usa estas funcoes para:

- juntar um pouco de audio antes de comecar cada fala (pre-buffer);
- tocar silencio limpo (zeros) quando falta audio no meio da fala, em vez de deixar a placa
  sem dados;
- voltar suave (fade-in de poucos milissegundos) depois de uma falta, sem estalo;
- nunca entregar meia amostra a placa (byte solto desalinha o resto e vira chiado).

Formato unico de saida: PCM 16 bits, mono, 24 kHz (o mesmo do Gemini Live e do ElevenLabs).
Nada aqui reamostra: audio em outra taxa so gera um aviso no log.
"""

from __future__ import annotations

import array
import re
import sys

TAXA_SAIDA = 24_000
BYTES_POR_AMOSTRA = 2  # PCM 16 bits mono
FADE_IN_MS = 5  # rampa curta: tira o estalo sem "comer" o comeco da palavra

_TAXA_MIME = re.compile(r"rate\s*=\s*(\d+)", re.IGNORECASE)


def bytes_de_ms(ms: float, taxa: int = TAXA_SAIDA) -> int:
    """Quantos bytes de PCM16 mono cabem em ``ms`` milissegundos (sempre numero par)."""
    if ms <= 0:
        return 0
    amostras = int(taxa * ms / 1000)
    return amostras * BYTES_POR_AMOSTRA


def ms_de_bytes(tamanho: int, taxa: int = TAXA_SAIDA) -> float:
    """Duracao, em milissegundos, de ``tamanho`` bytes de PCM16 mono."""
    return tamanho / BYTES_POR_AMOSTRA / taxa * 1000


def alinhar(sobra: bytes, dados: bytes) -> tuple[bytes, bytes]:
    """Junta a sobra anterior e devolve ``(parte com amostras inteiras, nova sobra)``.

    Um pedaco com numero impar de bytes cortaria uma amostra ao meio: a placa leria todo o
    resto deslocado de 1 byte (chiado alto). A sobra vai na frente do proximo pedaco.
    """
    junto = sobra + dados if sobra else dados
    corte = len(junto) - (len(junto) % BYTES_POR_AMOSTRA)
    return junto[:corte], junto[corte:]


def suavizar_inicio(dados: bytes, ms: float = FADE_IN_MS, taxa: int = TAXA_SAIDA) -> bytes:
    """Aplica um fade-in linear curto no comeco do audio (PCM16 mono)."""
    usaveis = len(dados) - (len(dados) % BYTES_POR_AMOSTRA)
    rampa = min(usaveis // BYTES_POR_AMOSTRA, int(taxa * ms / 1000))
    if rampa <= 0:
        return dados
    amostras = array.array("h")
    amostras.frombytes(dados[: rampa * BYTES_POR_AMOSTRA])
    if sys.byteorder == "big":  # pragma: no cover - so em maquinas big-endian
        amostras.byteswap()
    for i in range(rampa):
        amostras[i] = int(amostras[i] * i / rampa)
    if sys.byteorder == "big":  # pragma: no cover
        amostras.byteswap()
    return amostras.tobytes() + dados[rampa * BYTES_POR_AMOSTRA :]


def taxa_do_mime(mime: object) -> int | None:
    """Taxa de amostragem de um tipo ``audio/pcm;rate=24000`` (None se nao disser)."""
    if not isinstance(mime, str):
        return None
    achado = _TAXA_MIME.search(mime)
    return int(achado.group(1)) if achado else None
