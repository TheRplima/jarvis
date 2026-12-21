"""Acoes agendadas: qualquer ferramenta da lista fechada, executada SOZINHA na hora marcada.

"Daqui 10 minutos abra o site X", "desligue o ventilador em 1 minuto", "amanha as 07:30 acenda a
luz do quarto e toque a musica Y": o modelo chama ``agendar_acao`` uma vez para cada acao, com o
nome da ferramenta, os argumentos (JSON) e o prazo. Na hora, o Jarvis executa e avisa em voz.

Regras de seguranca:

- Qualquer ferramenta da lista fechada, menos as proprias de agenda e ``current_time``
  (``NAO_AGENDAVEIS``). Apagar continua pedindo confirmacao na janela, na hora.
- Ferramenta que traz conteudo de fora (pagina, arquivo, tela, Nexus): na hora, o resultado vai
  ao modelo como CONTEUDO DE FORA para resumir ao senhor, e a conversa fica marcada pela
  barreira (internet e casa bloqueadas ate o senhor falar de novo).
- Ao AGENDAR: a ferramenta precisa estar liberada nas permissoes, os argumentos precisam servir
  nela e a barreira de conteudo externo vale como se fosse executar agora (texto de site ou
  arquivo nao agenda nada sozinho).
- Na HORA: as permissoes sao conferidas de novo (desligou = nao executa e avisa). A barreira de
  conteudo externo nao e usada de novo: quem pediu foi o senhor, com a propria voz, antes.
- Agendamentos ficam em ``agendamentos.json`` na pasta de dados do usuario (protegida das
  ferramentas de arquivo), entao sobrevivem a reiniciar o Jarvis. Ao abrir, o que venceu ha mais
  de ``ATRASO_MAX_S`` nao e executado: o Jarvis so avisa que perdeu a hora.
- Limites: ``MAX_TAREFAS`` agendamentos e ate ``MAX_DIAS`` dias a frente.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from jarvis.tools import camera_tools, tela_tools

logger = logging.getLogger(__name__)

ARQUIVO = "agendamentos.json"
MAX_TAREFAS = 20
MAX_DIAS = 7
ATRASO_MAX_S = 10 * 60.0
MAX_ARGUMENTOS = 2_000
MAX_RESULTADO_FALADO = 160
MAX_ESPERA_S = 30.0
NOMES_DAS_FERRAMENTAS = ("agendar_acao", "listar_agendamentos", "cancelar_agendamento")
NAO_AGENDAVEIS: frozenset[str] = frozenset(
    {
        *NOMES_DAS_FERRAMENTAS,
        "current_time",
        "desfazer",
        "avaliar_ativacao",
        # Modo Pilot: so ao vivo, com o senhor olhando (Esc 2x / mouse para)
        "modo_pilot",
        "pilot_ver_janela",
        "pilot_clicar",
        "pilot_digitar",
        "pilot_teclas",
    }
)
# Resultado e conteudo de fora: vai ao modelo para resumir (nao e lido como frase pronta).
LEITURAS: frozenset[str] = frozenset(
    {
        "read_webpage",
        "search_web_results",
        "read_file",
        "look_at_screen",
        "look_through_camera",
        "nexus_consultar",
    }
)

# Resultado de quem deixou a foto na caixa (tela ou camera) para ir junto do anuncio.
FOTO_PRONTA: Mapping[str, str] = {
    tela_tools.NOME: tela_tools.MSG_ENVIADA,
    camera_tools.NOME: camera_tools.MSG_ENVIADA,
}

Conferir = Callable[[str, dict[str, Any]], str | None]
Executar = Callable[[str, dict[str, Any]], str]
Anunciar = Callable[..., None]


class AgendamentoInvalido(ValueError):
    """Pedido de agendamento recusado; a mensagem ja e a frase para o senhor."""


@dataclass(frozen=True)
class Tarefa:
    id: int
    ferramenta: str
    argumentos: dict[str, Any]
    vence_em: float  # segundos desde 1970 (sobrevive a reiniciar)


def _argumentos_validos(valor: object) -> dict[str, Any] | None:
    if not isinstance(valor, Mapping) or len(valor) > 10:
        return None
    saida: dict[str, Any] = {}
    for chave, item in valor.items():
        if not isinstance(chave, str) or not chave.isidentifier():
            return None
        if item is not None and not isinstance(item, str | int | float | bool):
            return None
        saida[chave] = item
    if len(json.dumps(saida, ensure_ascii=False)) > MAX_ARGUMENTOS:
        return None
    return saida


def interpretar_argumentos(texto: object) -> dict[str, Any]:
    """JSON de objeto simples (texto, numero, sim/nao) -> dict. Raises: AgendamentoInvalido."""
    bruto = str(texto or "").strip() or "{}"
    if len(bruto) > MAX_ARGUMENTOS:
        raise AgendamentoInvalido("Os argumentos da ação estão compridos demais.")
    try:
        dados = json.loads(bruto)
    except json.JSONDecodeError as erro:
        raise AgendamentoInvalido(
            'Os argumentos precisam ser um JSON, por exemplo {"nome": "chrome"}.'
        ) from erro
    argumentos = _argumentos_validos(dados)
    if argumentos is None:
        raise AgendamentoInvalido(
            "Os argumentos precisam ser um objeto JSON simples (textos, números ou sim/não)."
        )
    return argumentos


def calcular_vencimento(
    agora: float, minutos: object = 0, horario: object = "", amanha: object = False
) -> float:
    """Quando executar: daqui a ``minutos`` ou no ``horario`` HH:MM (hoje; se passou, amanha)."""
    from jarvis import lembretes

    texto = str(horario or "").strip()
    try:
        mins = float(minutos or 0)
    except (TypeError, ValueError) as erro:
        raise AgendamentoInvalido("Diga daqui a quantos minutos ou o horário.") from erro
    if mins != mins or mins < 0:
        raise AgendamentoInvalido("Diga daqui a quantos minutos ou o horário.")
    if texto and mins:
        raise AgendamentoInvalido("Diga o horário ou daqui a quanto tempo, não os dois.")
    if texto:
        try:
            hora, minuto = lembretes.interpretar_horario(texto)
        except lembretes.LembreteInvalido as erro:
            raise AgendamentoInvalido(str(erro)) from erro
        base = datetime.fromtimestamp(agora)
        alvo = base.replace(hour=hora, minute=minuto, second=0, microsecond=0)
        if amanha is True or alvo.timestamp() <= agora:
            alvo += timedelta(days=1)
        return alvo.timestamp()
    if mins <= 0:
        raise AgendamentoInvalido("Diga daqui a quantos minutos ou o horário da ação.")
    if mins > MAX_DIAS * 24 * 60:
        raise AgendamentoInvalido(f"Só agendo até {MAX_DIAS} dias à frente.")
    return agora + max(mins * 60, 3.0)


def _nome_amigavel(ferramenta: str) -> str:
    from jarvis.tools.permissoes import NOMES_AMIGAVEIS

    return NOMES_AMIGAVEIS.get(ferramenta, "fazer a ação")


def _resumo(texto: object) -> str:
    linha = " ".join(str(texto or "").split())
    if len(linha) > MAX_RESULTADO_FALADO:
        linha = linha[: MAX_RESULTADO_FALADO - 1].rstrip() + "…"
    return linha


class Agendador:
    """Guarda as tarefas (JSON) e executa cada uma na hora, numa thread so."""

    def __init__(
        self,
        arquivo: Path | None = None,
        relogio: Callable[[], float] = time.time,
    ) -> None:
        self._arquivo = arquivo
        self._relogio = relogio
        self._trava = threading.RLock()
        self._tarefas: list[Tarefa] = []
        self._proximo = 1
        self._executar: Executar | None = None
        self._anunciar: Anunciar | None = None
        self._acordar = threading.Event()
        self._thread: threading.Thread | None = None
        self._carregado = False

    # ---------------------------------------------------------------- arquivo
    def _caminho(self) -> Path:
        if self._arquivo is None:
            from jarvis.armazenamento import pasta_usuario

            self._arquivo = pasta_usuario() / ARQUIVO
        return self._arquivo

    def _carregar(self, permitidas: Callable[[str], bool]) -> None:
        if self._carregado:
            return
        self._carregado = True
        try:
            dados = json.loads(self._caminho().read_text("utf-8"))
        except FileNotFoundError:
            return
        except (OSError, ValueError):
            logger.warning("agendamentos.json ilegivel: ignorado")
            return
        itens = dados.get("tarefas") if isinstance(dados, Mapping) else None
        for item in itens if isinstance(itens, list) else []:
            if not isinstance(item, Mapping):
                continue
            ferramenta = item.get("ferramenta")
            argumentos = _argumentos_validos(item.get("argumentos"))
            vence = item.get("vence_em")
            if (
                not isinstance(ferramenta, str)
                or ferramenta in NAO_AGENDAVEIS
                or not permitidas(ferramenta)
                or argumentos is None
                or isinstance(vence, bool)
                or not isinstance(vence, int | float)
            ):
                logger.warning("agendamento invalido no arquivo: ignorado")
                continue
            self._tarefas.append(Tarefa(self._proximo, ferramenta, argumentos, float(vence)))
            self._proximo += 1
            if len(self._tarefas) >= MAX_TAREFAS:
                break
        if self._tarefas:
            logger.info("%d agendamento(s) recuperado(s) do arquivo", len(self._tarefas))

    def _salvar(self) -> None:
        dados = {
            "tarefas": [
                {"ferramenta": t.ferramenta, "argumentos": t.argumentos, "vence_em": t.vence_em}
                for t in self._tarefas
            ]
        }
        try:
            caminho = self._caminho()
            caminho.parent.mkdir(parents=True, exist_ok=True)
            temporario = caminho.with_suffix(".tmp")
            temporario.write_text(json.dumps(dados, ensure_ascii=False, indent=2), "utf-8")
            os.replace(temporario, caminho)
        except OSError:
            logger.warning("nao consegui gravar os agendamentos", exc_info=True)

    # ---------------------------------------------------------------- uso
    def conectar(
        self, executar: Executar, anunciar: Anunciar, permitidas: Callable[[str], bool]
    ) -> None:
        """Liga ao registro de ferramentas atual e inicia a thread (uma vez so)."""
        with self._trava:
            self._executar, self._anunciar = executar, anunciar
            self._carregar(permitidas)
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(
                    target=self._laco, name="jarvis-agendamentos", daemon=True
                )
                self._thread.start()
        self._acordar.set()

    def criar(self, ferramenta: str, argumentos: dict[str, Any], vence_em: float) -> Tarefa:
        with self._trava:
            if len(self._tarefas) >= MAX_TAREFAS:
                raise AgendamentoInvalido(
                    f"Já tenho {MAX_TAREFAS} ações agendadas. Cancele alguma antes."
                )
            tarefa = Tarefa(self._proximo, ferramenta, dict(argumentos), vence_em)
            self._proximo += 1
            self._tarefas.append(tarefa)
            self._tarefas.sort(key=lambda t: t.vence_em)
            self._salvar()
        self._acordar.set()
        return tarefa

    def listar(self) -> list[Tarefa]:
        with self._trava:
            return list(self._tarefas)

    def cancelar(self, ident: int | None) -> list[Tarefa]:
        with self._trava:
            saem = [t for t in self._tarefas if ident is None or t.id == ident]
            if saem:
                self._tarefas = [t for t in self._tarefas if t not in saem]
                self._salvar()
        return saem

    def verificar(self) -> int:
        """Executa o que venceu. Devolve quantas tarefas saíram da lista."""
        with self._trava:
            agora = self._relogio()
            vencidas = [t for t in self._tarefas if t.vence_em <= agora]
            if not vencidas:
                return 0
            self._tarefas = [t for t in self._tarefas if t.vence_em > agora]
            self._salvar()
            executar, anunciar = self._executar, self._anunciar
        for tarefa in vencidas:
            if agora - tarefa.vence_em > ATRASO_MAX_S:
                quando = datetime.fromtimestamp(tarefa.vence_em).strftime("%d/%m às %H:%M")
                fala = (
                    f"Senhor, não consegui {_nome_amigavel(tarefa.ferramenta)} como estava "
                    f"agendado para {quando}: o Jarvis estava fechado na hora."
                )
                logger.info("agendamento perdido (atrasado): %s", tarefa.ferramenta)
            elif executar is None:
                continue
            else:
                try:
                    resultado = executar(tarefa.ferramenta, dict(tarefa.argumentos))
                except Exception:  # noqa: BLE001 - tarefa nunca derruba a thread
                    logger.exception("agendamento falhou: %s", tarefa.ferramenta)
                    resultado = "não consegui executar."
                logger.info("agendamento executado: %s", tarefa.ferramenta)
                if tarefa.ferramenta in LEITURAS:
                    fala = (
                        f"terminou a ação agendada pelo senhor: {_nome_amigavel(tarefa.ferramenta)}"
                    )
                    # Foto na caixa so quando a captura deu certo; senao a falha vai como texto.
                    extras: dict[str, Any] = (
                        {"tela": True}
                        if resultado == FOTO_PRONTA.get(tarefa.ferramenta)
                        else {"conteudo": str(resultado)}
                    )
                    if anunciar is not None:
                        try:
                            anunciar(fala, **extras)
                        except Exception:  # noqa: BLE001
                            logger.warning("nao consegui anunciar o agendamento", exc_info=True)
                    continue
                fala = f"Senhor, ação agendada: {_resumo(resultado)}"
            if anunciar is not None:
                try:
                    anunciar(fala)
                except Exception:  # noqa: BLE001
                    logger.warning("nao consegui anunciar o agendamento", exc_info=True)
        return len(vencidas)

    def _laco(self) -> None:
        while True:
            try:
                self.verificar()
            except Exception:  # noqa: BLE001 - a thread nunca morre
                logger.exception("erro no relogio dos agendamentos")
            with self._trava:
                proximo = min((t.vence_em for t in self._tarefas), default=None)
            espera = MAX_ESPERA_S
            if proximo is not None:
                espera = min(MAX_ESPERA_S, max(0.05, proximo - self._relogio()))
            self._acordar.wait(espera)
            self._acordar.clear()


_PADRAO: Agendador | None = None
_PADRAO_TRAVA = threading.Lock()


def agendador_padrao() -> Agendador:
    """O agendador do programa (um so, mesmo que o assistente reinicie)."""
    global _PADRAO
    with _PADRAO_TRAVA:
        if _PADRAO is None:
            _PADRAO = Agendador()
        return _PADRAO


class AgendaTools:
    """Ferramentas de agendamento. Quem valida e executa e o registro (``conferir``)."""

    TOOL_NAMES: tuple[str, ...] = NOMES_DAS_FERRAMENTAS

    def __init__(
        self,
        conferir: Conferir,
        agendador: Callable[[], Agendador] = agendador_padrao,
        relogio: Callable[[], float] = time.time,
    ) -> None:
        self._conferir = conferir
        self._agendador = agendador
        self._relogio = relogio

    def agendar_acao(
        self,
        ferramenta: str,
        argumentos: str = "{}",
        minutos: float = 0,
        horario: str = "",
        amanha: bool = False,
    ) -> str:
        """Agenda UMA acao para o Jarvis executar sozinho depois (e avisar em voz quando fizer).

        Use para qualquer pedido com prazo: "daqui 10 minutos abra o site X", "desligue o
        ventilador em 1 minuto", "amanha as 07:30 acenda a luz do quarto". Varias acoes = uma
        chamada para cada. Nao crie timer no lugar.

        Args:
            ferramenta: nome de uma das suas ferramentas (ex.: "casa_controlar", "open_website",
                "spotify_play", "open_app").
            argumentos: argumentos dessa ferramenta em JSON, ex.: {"acao": "desligar",
                "dispositivo": "ventilador"} ou {"endereco": "exemplo.com"}.
            minutos: daqui a quantos minutos (pode ser fracao: 0.5 = 30 segundos).
            horario: hora do dia HH:MM (hoje; se ja passou, amanha). Nao use junto com minutos.
            amanha: true para o horario de amanha.
        """
        nome = str(ferramenta or "").strip()
        try:
            if nome in NAO_AGENDAVEIS:
                raise AgendamentoInvalido(f"A ação {nome} não pode ser agendada.")
            args = interpretar_argumentos(argumentos)
            recusa = self._conferir(nome, args)
            if recusa is not None:
                return recusa
            agora = self._relogio()
            vence = calcular_vencimento(agora, minutos, horario, amanha)
            tarefa = self._agendador().criar(nome, args, vence)
        except AgendamentoInvalido as erro:
            return str(erro)
        from jarvis.desfazer import pilha_padrao
        from jarvis.lembretes import descrever_quando

        logger.info("agendado: %s para %s", nome, datetime.fromtimestamp(vence).isoformat())
        ident = tarefa.id
        pilha_padrao().registrar(
            f"agendei {nome}",
            "cancelar_agendamento",
            {"numero": ident},
            lambda: self._desmarcar(ident),
        )
        return (
            f"Agendado (número {tarefa.id}): {nome} {descrever_quando(vence, agora)}. Vou fazer "
            "sozinho e aviso quando fizer."
        )

    def listar_agendamentos(self) -> str:
        """Lista as acoes agendadas (numero, acao e quando)."""
        from jarvis.lembretes import descrever_quando

        tarefas = self._agendador().listar()
        if not tarefas:
            return "Nenhuma ação agendada."
        agora = self._relogio()
        partes = [
            f"{t.id}: {t.ferramenta} {json.dumps(t.argumentos, ensure_ascii=False)} "
            f"{descrever_quando(t.vence_em, agora)}"
            for t in tarefas
        ]
        return "Ações agendadas: " + "; ".join(partes) + "."

    def _desmarcar(self, ident: int) -> str:
        """Desfaz agendar_acao: tira so aquele agendamento (se ainda nao rodou)."""
        if not self._agendador().cancelar(ident):
            return "Essa ação agendada já rodou ou foi cancelada."
        return "Pronto: desmarquei a ação agendada."

    def cancelar_agendamento(self, numero: int = 0) -> str:
        """Cancela uma acao agendada pelo numero (veja listar_agendamentos). 0 = todas.

        Args:
            numero: numero do agendamento; 0 cancela todos.
        """
        try:
            ident = int(numero)
        except (TypeError, ValueError):
            return "Diga o número do agendamento."
        saem = self._agendador().cancelar(None if ident == 0 else ident)
        if not saem:
            return "Não achei esse agendamento."
        return f"Cancelado: {len(saem)} agendamento(s)."
