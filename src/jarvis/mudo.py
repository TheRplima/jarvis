"""Botao de mudo do microfone (ao lado da engrenagem).

Enquanto estiver mudo, o assistente continua lendo o microfone (para o aparelho nao travar),
mas manda SILENCIO ao Google: ele nao ouve nada ate o senhor clicar de novo. O estado vale
para a sessao inteira do programa (sobrevive a reinicio do assistente) e nao fica salvo:
abrir o Jarvis de novo sempre comeca ouvindo.
"""

from __future__ import annotations

import threading

_mudo = threading.Event()


def definir(ligado: bool) -> bool:
    """Liga (True) ou desliga (False) o mudo e devolve o estado atual."""
    if ligado:
        _mudo.set()
    else:
        _mudo.clear()
    return _mudo.is_set()


def ativo() -> bool:
    """True enquanto o microfone estiver no mudo."""
    return _mudo.is_set()
