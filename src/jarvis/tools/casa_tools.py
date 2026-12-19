"""Ferramenta da casa: liga, desliga e diz o estado dos aparelhos do Home Assistant.

O modelo so escolhe um NOME da lista do ``casa.json`` e uma acao da lista fechada
(``ligar``, ``desligar``, ``estado``, ``listar``, ``agendados``, ``cancelar``). Endereco, token e
entity_id nunca vem dele.

Acao agendada: "desligue o ventilador em 1 minuto" = ``desligar`` com ``em_minutos=1``. O Jarvis
executa SOZINHO na hora (o senhor ja pediu), confere de novo a permissao "Controlar a casa"
nesse momento e avisa em voz o que fez. Agendamentos ficam so na memoria (fechar o Jarvis
cancela) e tem limite de quantidade e de prazo.
Ligar e desligar sao recusados pela barreira de conteudo externo depois que a conversa leu um
site, arquivo ou a tela, ate o senhor falar de novo (veja ``conteudo_externo``).
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from jarvis.casa import ClienteCasa, ErroCasa, normalizar_nome

logger = logging.getLogger(__name__)

NOME = "casa_controlar"
ACOES_DA_FERRAMENTA: tuple[str, ...] = (
    "ligar",
    "desligar",
    "estado",
    "listar",
    "agendados",
    "cancelar",
)
MSG_ACAO = "Ação desconhecida. Use ligar, desligar, estado, listar, agendados ou cancelar."
MAX_AGENDADOS = 10
MAX_MINUTOS = 12 * 60
MSG_PRAZO = "Só agendo entre alguns segundos e 12 horas. Diga quantos minutos."
MSG_MUITOS = "Já tenho 10 ações da casa agendadas. Cancele alguma antes."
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


def _prazo_falado(minutos: float) -> str:
    if minutos < 1:
        return f"{round(minutos * 60)} segundos"
    if minutos < 60:
        valor = round(minutos, 1)
        texto = f"{valor:g}".replace(".", ",")
        return f"{texto} minuto" + ("" if valor == 1 else "s")
    horas, resto = divmod(round(minutos), 60)
    return f"{horas} h" + (f" {resto} min" if resto else "")


@dataclass
class Agendado:
    id: int
    nome: str
    entidade: str
    acao: str
    vence_em: float
    timer: threading.Timer


class CasaTools:
    """Controle da casa por lista fechada."""

    TOOL_NAMES: tuple[str, ...] = (NOME,)

    def __init__(
        self,
        cliente: ClienteCasa | None = None,
        permitido: Callable[[], bool] = lambda: True,
        anunciar: Callable[[str], None] | None = None,
        relogio: Callable[[], float] = time.monotonic,
        criar_timer: Callable[[float, Callable[[], None]], threading.Timer] | None = None,
    ) -> None:
        self._cliente = cliente or ClienteCasa()
        self._permitido = permitido
        self._anunciar = anunciar or (lambda fala: logger.info("casa: %s", fala))
        self._relogio = relogio
        self._criar_timer = criar_timer or threading.Timer
        self._trava = threading.Lock()
        self._agendados: dict[int, Agendado] = {}
        self._proximo = 1

    # ---------------------------------------------------------------- agendamento
    def _agendar(self, nome: str, entidade: str, acao: str, minutos: float) -> str:
        if not (0.05 <= minutos <= MAX_MINUTOS):
            return MSG_PRAZO
        with self._trava:
            if len(self._agendados) >= MAX_AGENDADOS:
                return MSG_MUITOS
            ident = self._proximo
            self._proximo += 1
            timer = self._criar_timer(minutos * 60, lambda: self._executar_agendado(ident))
            timer.daemon = True
            self._agendados[ident] = Agendado(
                ident, nome, entidade, acao, self._relogio() + minutos * 60, timer
            )
        timer.start()
        logger.info("casa: %s %s agendado em %.1f min", acao, entidade, minutos)
        verbo = "ligar" if acao == "ligar" else "desligar"
        return (
            f"Agendado: vou {verbo} {nome} daqui a {_prazo_falado(minutos)}, sozinho, e aviso "
            "quando fizer. Não precisa criar timer."
        )

    def _executar_agendado(self, ident: int) -> None:
        with self._trava:
            item = self._agendados.pop(ident, None)
        if item is None:
            return  # cancelado
        verbo = "liguei" if item.acao == "ligar" else "desliguei"
        try:
            if not self._permitido():
                fala = (
                    f"Senhor, chegou a hora de mexer em {item.nome}, mas a permissão Controlar "
                    "a casa está desligada. Não fiz nada"
                )
            else:
                self._cliente.acionar(item.entidade, item.acao)
                fala = f"Senhor, {verbo} {item.nome}, como o senhor pediu"
        except ErroCasa as erro:
            fala = f"Senhor, não consegui mexer em {item.nome} na hora marcada. {erro}"
        except Exception:  # noqa: BLE001 - timer nunca derruba o Jarvis
            logger.exception("casa: falha na acao agendada")
            fala = f"Senhor, não consegui mexer em {item.nome} na hora marcada."
        logger.info("casa: acao agendada %s %s concluida", item.acao, item.entidade)
        try:
            self._anunciar(fala)
        except Exception:  # noqa: BLE001
            logger.warning("casa: nao consegui anunciar a acao agendada", exc_info=True)

    def _listar_agendados(self) -> str:
        with self._trava:
            itens = sorted(self._agendados.values(), key=lambda x: x.vence_em)
        if not itens:
            return "Nenhuma ação da casa agendada."
        agora = self._relogio()
        partes = [
            f"{item.acao} {item.nome} em {_prazo_falado(max(0.0, item.vence_em - agora) / 60)}"
            for item in itens
        ]
        return "Ações agendadas: " + "; ".join(partes) + "."

    def _cancelar(self, alvo: str | None) -> str:
        with self._trava:
            itens = [item for item in self._agendados.values() if alvo is None or item.nome == alvo]
            for item in itens:
                item.timer.cancel()
                self._agendados.pop(item.id, None)
        if not itens:
            return "Não havia ação da casa agendada para cancelar."
        nomes = ", ".join(sorted({item.nome for item in itens}))
        return f"Cancelado: {len(itens)} ação(ões) agendada(s) ({nomes})."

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

    def casa_controlar(self, acao: str, dispositivo: str = "", em_minutos: float = 0) -> str:
        """Liga, desliga ou diz o estado de um aparelho da casa (Home Assistant), agora ou depois.

        Use quando o senhor pedir para ligar/desligar luz, tomada, ventilador, ar ou TV, ou
        perguntar se algo esta ligado. Para saber o que existe, use acao "listar".
        "Desligue o ventilador em 10 minutos" = acao "desligar" com em_minutos=10: o Jarvis faz
        SOZINHO na hora marcada e avisa (nao crie timer para isso).

        Args:
            acao: "ligar", "desligar", "estado", "listar", "agendados" (o que esta marcado) ou
                "cancelar" (desmarca o aparelho dito; vazio = tudo).
            dispositivo: nome do aparelho como o senhor fala (ex.: "luz da sala"). Vazio so em
                "listar", "agendados" ou "cancelar".
            em_minutos: so para ligar/desligar: daqui a quantos minutos (0 = agora; 0,5 = 30
                segundos; ate 720).
        """
        pedido = str(acao).strip().lower()
        if pedido not in ACOES_DA_FERRAMENTA:
            return MSG_ACAO
        aparelhos = self._cliente.aparelhos()
        if not aparelhos:
            return MSG_VAZIA
        if pedido == "listar":
            return "Aparelhos liberados: " + ", ".join(sorted(aparelhos)) + "."
        if pedido == "agendados":
            return self._listar_agendados()
        if pedido == "cancelar" and not str(dispositivo).strip():
            return self._cancelar(None)
        achado = self._achar(str(dispositivo), aparelhos)
        if isinstance(achado, str):
            return achado
        nome, entidade = achado
        if pedido == "cancelar":
            return self._cancelar(nome)
        try:
            minutos = float(em_minutos or 0)
        except (TypeError, ValueError):
            return MSG_PRAZO
        if minutos != minutos:  # NaN
            return MSG_PRAZO
        if minutos > 0:
            if pedido not in ("ligar", "desligar"):
                return "Só ligar e desligar podem ser agendados."
            return self._agendar(nome, entidade, pedido, minutos)
        try:
            if pedido == "estado":
                atual = self._cliente.estado(entidade)
                return f"{nome.capitalize()}: {_estado_falado(atual.estado)}."
            self._cliente.acionar(entidade, pedido)
        except ErroCasa as erro:
            return str(erro)
        logger.info("casa_controlar %s: %s", pedido, entidade)
        return f"Feito: {nome} {'ligado' if pedido == 'ligar' else 'desligado'}."
