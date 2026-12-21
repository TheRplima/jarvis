"""Ferramenta da casa: liga, desliga e diz o estado dos aparelhos do Home Assistant.

O modelo so escolhe um NOME da lista do ``casa.json`` e uma acao da lista fechada
(``ligar``, ``desligar``, ``estado``, ``listar``). Endereco, token e entity_id nunca vem dele.
Ligar e desligar sao recusados pela barreira de conteudo externo depois que a conversa leu um
site, arquivo ou a tela, ate o senhor falar de novo (veja ``conteudo_externo``).
"""

from __future__ import annotations

import logging

from jarvis.casa import ClienteCasa, ErroCasa, normalizar_nome
from jarvis.desfazer import PilhaDesfazer, pilha_padrao

logger = logging.getLogger(__name__)

NOME = "casa_controlar"
ACOES_DA_FERRAMENTA: tuple[str, ...] = ("ligar", "desligar", "estado", "listar")
MSG_ACAO = "Ação desconhecida. Use ligar, desligar, estado ou listar."
MSG_VAZIA = (
    "Nenhum aparelho da casa foi liberado para o Jarvis. No terminal, rode: "
    "python -m jarvis.casa configurar"
)
ESTADOS = {
    "on": "ligado",
    "off": "desligado",
    "unavailable": "indisponível",
    "unknown": "desconhecido",
    "playing": "tocando",
    "paused": "pausado",
    "idle": "parado",
    "heat": "aquecendo",
    "cool": "resfriando",
    "auto": "no automático",
}


def _estado_falado(estado: str) -> str:
    return ESTADOS.get(estado, estado[:30])


class CasaTools:
    """Controle da casa por lista fechada."""

    TOOL_NAMES: tuple[str, ...] = (NOME,)

    def __init__(
        self, cliente: ClienteCasa | None = None, desfazer: PilhaDesfazer | None = None
    ) -> None:
        self._cliente = cliente or ClienteCasa()
        self._desfazer = desfazer or pilha_padrao()

    def _estado_antes(self, entidade: str) -> str:
        """Estado antes de ligar/desligar ("on"/"off"); "" se nao deu para saber."""
        try:
            return self._cliente.estado(entidade).estado
        except ErroCasa:
            return ""

    def _achar(self, dispositivo: str, aparelhos: dict[str, str]) -> tuple[str, str] | str:
        alvo = normalizar_nome(dispositivo)
        if alvo in aparelhos:
            return alvo, aparelhos[alvo]
        parecidos = [nome for nome in aparelhos if alvo and (alvo in nome or nome in alvo)]
        if len(parecidos) == 1:
            return parecidos[0], aparelhos[parecidos[0]]
        nomes = ", ".join(sorted(parecidos or aparelhos))
        if parecidos:
            return f"Mais de um aparelho combina com '{dispositivo}': {nomes}. Qual deles?"
        return f"Não conheço o aparelho '{dispositivo}'. Os liberados são: {nomes}."

    def casa_controlar(self, acao: str, dispositivo: str = "") -> str:
        """Liga, desliga ou diz o estado de um aparelho da casa (Home Assistant).

        Use quando o senhor pedir para ligar/desligar luz, tomada, ventilador, ar ou TV, ou
        perguntar se algo esta ligado. Para saber o que existe, use acao "listar".

        Args:
            acao: "ligar", "desligar", "estado" ou "listar".
            dispositivo: nome do aparelho como o senhor fala (ex.: "luz da sala"). Vazio so em
                "listar".
        """
        pedido = str(acao).strip().lower()
        if pedido not in ACOES_DA_FERRAMENTA:
            return MSG_ACAO
        aparelhos = self._cliente.aparelhos()
        if not aparelhos:
            return MSG_VAZIA
        if pedido == "listar":
            return "Aparelhos liberados: " + ", ".join(sorted(aparelhos)) + "."
        achado = self._achar(str(dispositivo), aparelhos)
        if isinstance(achado, str):
            return achado
        nome, entidade = achado
        try:
            if pedido == "estado":
                atual = self._cliente.estado(entidade)
                return f"{nome.capitalize()}: {_estado_falado(atual.estado)}."
            antes = self._estado_antes(entidade)
            self._cliente.acionar(entidade, pedido)
        except ErroCasa as erro:
            return str(erro)
        logger.info("casa_controlar %s: %s", pedido, entidade)
        # So da para desfazer se o aparelho mudou de verdade (estava no contrario).
        volta = {"on": "ligar", "off": "desligar"}.get(antes, "")
        if volta and volta != pedido:
            self._desfazer.registrar(
                f"{'liguei' if pedido == 'ligar' else 'desliguei'} {nome}",
                "casa_controlar",
                {"acao": volta, "dispositivo": nome},
                lambda: self.casa_controlar(volta, nome),
            )
        return f"Feito: {nome} {'ligado' if pedido == 'ligar' else 'desligado'}."
