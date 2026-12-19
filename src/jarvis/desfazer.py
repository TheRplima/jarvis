"""Desfazer: o Jarvis faz na hora e guarda como voltar atras ("desfaz isso").

Por que existe: assistente de voz entende errado. Perguntar "tem certeza?" antes de tudo deixa
o Jarvis lento e chato; entao a acao reversivel roda na hora e guarda aqui o caminho de volta.
Confirmacao na janela continua so para o que nao tem volta (apagar).

Como uma ferramenta entra: depois de agir com sucesso, ela chama::

    pilha.registrar("aumentei o volume", "change_volume", {"acao": "diminuir", ...}, voltar)

- ``ferramenta`` e ``argumentos`` descrevem a acao de volta como se fosse uma ferramenta: o
  registro confere a permissao ATUAL dessa ferramenta e a barreira de conteudo externo antes
  de desfazer (um texto de site nao consegue usar "desfazer" para mexer na casa);
- ``voltar`` faz o trabalho de verdade e devolve a frase do resultado.

Regras:
- guarda as ultimas ``MAX_ITENS`` acoes, por ate ``VALIDADE_S`` segundos;
- desfazer tira da pilha ANTES de executar (nunca desfaz duas vezes a mesma coisa);
- o que roda dentro de um desfazer nao entra na pilha (``desfazendo``), senao "desfaz" duas
  vezes seguidas refaria a acao.

Nada aqui levanta excecao para quem chama ``registrar``.
"""

from __future__ import annotations

import contextlib
import logging
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)

MAX_ITENS = 10
VALIDADE_S = 30 * 60.0
MAX_DESCRICAO = 120


@dataclass(frozen=True)
class Desfazivel:
    """Uma acao que pode ser desfeita."""

    descricao: str
    ferramenta: str
    argumentos: Mapping[str, Any]
    voltar: Callable[[], str]
    quando: float = field(default=0.0)


class PilhaDesfazer:
    """Pilha compartilhada das acoes reversiveis (segura entre threads)."""

    def __init__(self, relogio: Callable[[], float] = time.monotonic) -> None:
        self._relogio = relogio
        self._trava = threading.Lock()
        self._itens: list[Desfazivel] = []
        self._local = threading.local()

    # ------------------------------------------------------------------ gravar
    @property
    def desfazendo(self) -> bool:
        """True enquanto esta thread executa uma acao de volta."""
        return bool(getattr(self._local, "desfazendo", False))

    @contextlib.contextmanager
    def sem_registrar(self) -> Iterator[None]:
        """O que rodar aqui dentro nao entra na pilha."""
        antes = self.desfazendo
        self._local.desfazendo = True
        try:
            yield
        finally:
            self._local.desfazendo = antes

    def registrar(
        self,
        descricao: str,
        ferramenta: str,
        argumentos: Mapping[str, Any],
        voltar: Callable[[], str],
    ) -> None:
        """Guarda como desfazer a acao que acabou de dar certo."""
        if self.desfazendo:
            return
        try:
            item = Desfazivel(
                str(descricao)[:MAX_DESCRICAO],
                str(ferramenta),
                dict(argumentos),
                voltar,
                self._relogio(),
            )
            with self._trava:
                self._limpar_vencidos()
                self._itens.append(item)
                del self._itens[:-MAX_ITENS]
            logger.info("desfazer: guardado '%s'", item.descricao)
        except Exception:  # noqa: BLE001 - guardar o desfazer nunca atrapalha a acao
            logger.warning("desfazer: nao consegui guardar", exc_info=True)

    # ------------------------------------------------------------------ ler
    def _limpar_vencidos(self) -> None:
        limite = self._relogio() - VALIDADE_S
        self._itens = [x for x in self._itens if x.quando >= limite]

    def listar(self) -> list[Desfazivel]:
        """As acoes que ainda podem ser desfeitas, da mais nova para a mais antiga."""
        with self._trava:
            self._limpar_vencidos()
            return list(reversed(self._itens))

    def ultima(self) -> Desfazivel | None:
        """A acao mais recente (sem tirar da pilha)."""
        itens = self.listar()
        return itens[0] if itens else None

    def tirar(self, item: Desfazivel) -> bool:
        """Tira ``item`` da pilha. False se ele ja saiu (outro desfazer, ou venceu)."""
        with self._trava:
            for indice, atual in enumerate(self._itens):
                if atual is item:
                    del self._itens[indice]
                    return True
        return False

    def limpar(self) -> None:
        """Esvazia a pilha (testes)."""
        with self._trava:
            self._itens.clear()


_PADRAO: PilhaDesfazer | None = None
_PADRAO_TRAVA = threading.Lock()


def pilha_padrao() -> PilhaDesfazer:
    """A pilha do programa (uma so para todas as ferramentas)."""
    global _PADRAO
    with _PADRAO_TRAVA:
        if _PADRAO is None:
            _PADRAO = PilhaDesfazer()
        return _PADRAO
