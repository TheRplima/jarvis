"""Controlador do assistente de voz: inicia, para e reinicia sem travar a janela.

O assistente (``LiveAssistant``) roda numa thread com o PROPRIO loop asyncio. A janela (ou a
API do JavaScript) chama ``iniciar``/``parar``/``reiniciar`` de qualquer thread; parar cancela
a tarefa do assistente dentro do loop dele, o que fecha microfone, alto-falante e a conexao
com o Google do jeito normal (os blocos ``finally`` do assistente).

Se o Google recusar a chave ao conectar (``ChaveInvalidaError``), o controlador nao tenta de
novo: avisa o observador com ``on_aviso_chave(mensagem)`` (a janela mostra o botao
"Atualizar chave").
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import logging
import sys
import threading
from collections.abc import Callable, Coroutine
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol

from jarvis.errors import ChaveInvalidaError, ConfigError

if TYPE_CHECKING:
    from jarvis.config import Settings

logger = logging.getLogger(__name__)

MSG_CHAVE_PAROU = (
    'A chave do Google parou de funcionar. Clique em "Atualizar chave" e cole uma chave nova.'
)
MSG_FALHA = "Senhor, algo deu errado e precisei parar. Os detalhes ficaram no log."
ESPERA_PARAR_S = 5.0
ESPERA_EXECUTOR_S = 3.0  # tempo maximo esperando as threads do to_thread ao fechar o loop
ESPERA_TELA_S = 20.0  # botao "olhar a tela": tempo maximo esperando foto + envio
MSG_TELA_SEM_JARVIS = "O Jarvis não está ligado agora. Espere ele conectar e clique de novo."
MSG_TELA_FALHOU = "Não consegui olhar a tela agora. Tente de novo daqui a pouco."


class Assistente(Protocol):
    """O que o controlador precisa do assistente: um ``run()`` assincrono."""

    def run(self) -> Coroutine[Any, Any, None]: ...


FabricaAssistente = Callable[["Settings", Any], Assistente]


def _fabrica_padrao(settings: Settings, observer: Any) -> Assistente:
    from jarvis.assistants.live_assistant import LiveAssistant
    from jarvis.tools import ToolRegistry

    return LiveAssistant(settings, ToolRegistry(settings), observer=observer)


@dataclass
class _Execucao:
    """Uma rodada do assistente (cada reinicio cria outra)."""

    thread: threading.Thread | None = None
    loop: asyncio.AbstractEventLoop | None = None
    tarefa: asyncio.Task[None] | None = None
    parar_pedido: bool = False
    assistente: Any = None
    pronto: threading.Event = field(default_factory=threading.Event)


class Controlador:
    """Liga e desliga o assistente de voz em segundo plano."""

    def __init__(
        self,
        observer: Any,
        carregar_settings: Callable[[], Settings],
        fabrica: FabricaAssistente | None = None,
    ) -> None:
        """Cria o controlador.

        Args:
            observer: quem mostra o estado (a ``OrbWindow``); recebe ``on_state``,
                ``on_transcript`` e, se tiver, ``on_aviso_chave``.
            carregar_settings: le as configuracoes atuais (chamado a cada inicio, para pegar
                a chave/voz que acabaram de ser salvas).
            fabrica: cria o assistente a partir das configuracoes (testes passam um falso).
        """
        self._observer = observer
        self._carregar = carregar_settings
        self._fabrica = fabrica or _fabrica_padrao
        # _comando: um comando por vez (iniciar/parar/reiniciar). _estado: trava curta, usada
        # tambem pela thread do assistente (nunca fica presa esperando outra thread).
        self._comando = threading.Lock()
        self._estado = threading.Lock()
        self._atual: _Execucao | None = None
        # Thread de uma rodada que nao parou a tempo: enquanto viver, nao comeca outra (seriam
        # dois assistentes com o mesmo microfone e duas conexoes com o Google).
        self._velha: threading.Thread | None = None

    @property
    def rodando(self) -> bool:
        """True enquanto a thread do assistente estiver viva."""
        atual = self._atual
        return atual is not None and atual.thread is not None and atual.thread.is_alive()

    # ------------------------------------------------------------------ comandos
    def iniciar(self) -> bool:
        """Inicia o assistente se ainda nao estiver rodando.

        Returns:
            True se esta rodando (ja estava ou acabou de iniciar); False sem chave ou se as
            configuracoes nao puderam ser lidas.
        """
        with self._comando:
            return self._iniciar()

    def parar(self, espera_s: float = ESPERA_PARAR_S) -> bool:
        """Para o assistente (cancela a tarefa no loop dele) e espera a thread terminar.

        Returns:
            True se parou (ou nao estava rodando); False se a thread nao terminou a tempo.
        """
        with self._comando:
            return self._parar(espera_s)

    def reiniciar(self) -> bool:
        """Para e inicia de novo com as configuracoes atuais (voz, chave, ElevenLabs)."""
        with self._comando:
            self._parar(ESPERA_PARAR_S)
            return self._iniciar()

    def _iniciar(self) -> bool:
        velha = self._velha
        if velha is not None:
            velha.join(ESPERA_PARAR_S)  # fora da trava: a thread velha pode precisar dela
            if velha.is_alive():
                logger.warning("nao iniciei: o assistente anterior ainda nao terminou de parar")
                return False
            self._velha = None
        with self._estado:
            if self.rodando:
                return True
            try:
                settings = self._carregar()
            except ConfigError as erro:
                logger.warning("nao iniciei o assistente: %s", erro)
                return False
            if not settings.api_key:
                logger.info("assistente nao iniciado: falta a chave do Google")
                return False
            execucao = _Execucao()
            execucao.thread = threading.Thread(
                target=self._rodar,
                args=(execucao, settings),
                name="jarvis-assistente",
                daemon=True,
            )
            self._atual = execucao
            execucao.thread.start()
            logger.info("assistente iniciado")
            return True

    def _parar(self, espera_s: float) -> bool:
        with self._estado:
            execucao, self._atual = self._atual, None
            if execucao is None:
                return True
            execucao.parar_pedido = True
            loop, tarefa = execucao.loop, execucao.tarefa
            if loop is not None and tarefa is not None:
                try:
                    loop.call_soon_threadsafe(tarefa.cancel)
                except RuntimeError:  # loop ja fechado
                    pass
        thread = execucao.thread
        if thread is None or thread is threading.current_thread():
            return True
        thread.join(espera_s)
        parou = not thread.is_alive()
        if not parou:
            self._velha = thread
            logger.warning("o assistente demorou para parar")
        else:
            logger.info("assistente parado")
        return parou

    def olhar_tela(self, espera_s: float = ESPERA_TELA_S) -> tuple[bool, str]:
        """Botao do olho: pede ao assistente (no loop dele) UMA foto da tela.

        Returns:
            (True, "") se a imagem foi enviada; (False, frase simples) se nao.
        """
        with self._estado:
            execucao = self._atual
            loop = execucao.loop if execucao is not None else None
            assistente = execucao.assistente if execucao is not None else None
        metodo = getattr(assistente, "olhar_tela_pelo_botao", None)
        if loop is None or metodo is None or not self.rodando:
            return False, MSG_TELA_SEM_JARVIS
        try:
            futuro = asyncio.run_coroutine_threadsafe(metodo(), loop)
        except Exception:  # noqa: BLE001 - loop ja fechado
            logger.warning("nao consegui pedir a foto da tela", exc_info=True)
            return False, MSG_TELA_SEM_JARVIS
        try:
            ok, mensagem = futuro.result(espera_s)
        except concurrent.futures.TimeoutError:
            futuro.cancel()
            logger.warning("olhar a tela demorou mais de %.0f s", espera_s)
            return False, MSG_TELA_FALHOU
        except Exception:  # noqa: BLE001 - erro vira frase simples
            logger.warning("falha ao olhar a tela pelo botao", exc_info=True)
            return False, MSG_TELA_FALHOU
        return bool(ok), str(mensagem)

    # ------------------------------------------------------------------ thread
    def _rodar(self, execucao: _Execucao, settings: Settings) -> None:
        loop = asyncio.new_event_loop()
        try:
            asyncio.set_event_loop(loop)
            assistente = self._fabrica(settings, self._observer)
            tarefa = loop.create_task(assistente.run())
            with self._estado:
                execucao.loop, execucao.tarefa = loop, tarefa
                execucao.assistente = assistente
                if execucao.parar_pedido:
                    tarefa.cancel()
            execucao.pronto.set()
            loop.run_until_complete(tarefa)
        except asyncio.CancelledError:
            pass  # parado de proposito (parar/reiniciar)
        except ChaveInvalidaError:
            logger.error("o Google recusou a chave: assistente parado ate trocar a chave")
            self._avisar_chave()
        except ConfigError as erro:
            logger.error("assistente parou por configuracao: %s", erro)
            self._avisar("offline", str(erro))
        except Exception:  # noqa: BLE001 - mostra na janela em vez de sumir calado
            logger.exception("o assistente parou")
            self._avisar("offline", MSG_FALHA)
        finally:
            execucao.pronto.set()
            _fechar_loop(loop)

    def _avisar(self, estado: str, mensagem: str) -> None:
        for metodo, argumentos in (
            ("on_state", (estado,)),
            ("on_transcript", ("sistema", mensagem)),
        ):
            _chamar(self._observer, metodo, *argumentos)

    def _avisar_chave(self) -> None:
        _chamar(self._observer, "on_state", "offline")
        if getattr(self._observer, "on_aviso_chave", None) is not None:
            _chamar(self._observer, "on_aviso_chave", MSG_CHAVE_PAROU)
        else:
            _chamar(self._observer, "on_transcript", "sistema", MSG_CHAVE_PAROU)


def _chamar(observer: Any, metodo: str, *argumentos: Any) -> None:
    funcao = getattr(observer, metodo, None)
    if funcao is None:
        return
    try:
        funcao(*argumentos)
    except Exception:  # noqa: BLE001 - a janela nunca derruba o controlador
        logger.debug("observador falhou em %s", metodo, exc_info=True)


def _fechar_loop(loop: asyncio.AbstractEventLoop) -> None:
    """Cancela o que sobrou, espera as threads do to_thread e fecha o loop."""
    try:
        pendentes = [tarefa for tarefa in asyncio.all_tasks(loop) if not tarefa.done()]
        for tarefa in pendentes:
            tarefa.cancel()
        if pendentes:
            loop.run_until_complete(asyncio.gather(*pendentes, return_exceptions=True))
        loop.run_until_complete(loop.shutdown_asyncgens())
        _desligar_executor(loop, ESPERA_EXECUTOR_S)
    except Exception:  # noqa: BLE001
        logger.debug("falha ao fechar o loop do assistente", exc_info=True)
    finally:
        asyncio.set_event_loop(None)
        loop.close()


def _desligar_executor(loop: asyncio.AbstractEventLoop, timeout: float) -> None:
    """Espera as threads do ``to_thread`` por no maximo ``timeout`` segundos.

    ``shutdown_default_executor(timeout=...)`` so existe a partir do Python 3.12. No 3.11 a
    versao sem ``timeout`` espera para sempre (e um ``wait_for`` nao resolve: ela faz
    ``thread.join()`` no ``finally``). Por isso, no 3.11, fazemos o mesmo que o 3.12 faz por
    dentro: desligamos o executor numa thread auxiliar e esperamos no maximo ``timeout``.
    Uma thread presa (ex.: lendo o microfone) termina sozinha depois; o loop fecha mesmo assim.
    """
    if sys.version_info >= (3, 12):
        # typeshed do AbstractEventLoop ainda nao tem o parametro (o BaseEventLoop tem).
        loop.run_until_complete(
            loop.shutdown_default_executor(timeout=timeout)  # type: ignore[call-arg]
        )
        return
    executor = getattr(loop, "_default_executor", None)
    if executor is None:
        return
    ajudante = threading.Thread(
        target=executor.shutdown, kwargs={"wait": True}, name="jarvis-fecha-executor", daemon=True
    )
    ajudante.start()
    ajudante.join(timeout)
    if ajudante.is_alive():
        logger.warning("as threads do assistente demoraram mais de %.0f s para terminar", timeout)
