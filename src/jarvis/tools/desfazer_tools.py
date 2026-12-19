"""Ferramenta "desfazer": volta a ultima acao reversivel do Jarvis (veja ``jarvis.desfazer``).

A acao de volta passa pelas mesmas portas da acao normal: o registro confere a permissao ATUAL
da ferramenta de volta e a barreira de conteudo externo (``conferir``). Assim "desfazer" nunca
faz algo que o senhor desligou na engrenagem, nem mexe na casa depois de ler um site.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from typing import Any

from jarvis.desfazer import PilhaDesfazer, pilha_padrao

logger = logging.getLogger(__name__)

NOME = "desfazer"
MSG_VAZIA = "Não há nada para desfazer: não fiz nenhuma ação reversível nos últimos 30 minutos."

Conferir = Callable[[str, Mapping[str, Any]], str | None]


class DesfazerTools:
    """Desfaz a ultima acao (ou lista o que da para desfazer)."""

    TOOL_NAMES: tuple[str, ...] = (NOME,)

    def __init__(self, conferir: Conferir, pilha: PilhaDesfazer | None = None) -> None:
        """Cria a ferramenta.

        Args:
            conferir: (ferramenta, argumentos) -> None se pode rodar agora; senao, a recusa.
            pilha: pilha do "desfaz isso"; None usa a do programa.
        """
        self._conferir = conferir
        self._pilha = pilha or pilha_padrao()

    def desfazer(self, listar: bool = False) -> str:
        """Desfaz a ULTIMA acao que o Jarvis fez ("desfaz isso", "volta como estava").

        Desfaz: volume, pausar/tocar, mover ou renomear arquivo, criar pasta (vazia), ligar
        ou desligar aparelho da casa, lembrete, anotacao e acao agendada. Nao desfaz apagar,
        e-mail, sites, programas abertos nem nada de mais de 30 minutos.

        Args:
            listar: True so diz o que da para desfazer, sem desfazer nada.
        """
        itens = self._pilha.listar()
        if not itens:
            return MSG_VAZIA
        if listar is True:
            partes = [f"{i}) {x.descricao}" for i, x in enumerate(itens[:5], start=1)]
            return "Posso desfazer, da mais nova para a mais antiga: " + "; ".join(partes) + "."
        item = itens[0]
        recusa = self._conferir(item.ferramenta, item.argumentos)
        if recusa is not None:
            return f"Não desfiz '{item.descricao}': {recusa}"
        if not self._pilha.tirar(item):
            return "Essa ação acabou de ser desfeita."
        with self._pilha.sem_registrar():
            resultado = item.voltar()
        logger.info("desfeito: %s", item.descricao)
        return f"Desfazendo '{item.descricao}': {resultado}"
