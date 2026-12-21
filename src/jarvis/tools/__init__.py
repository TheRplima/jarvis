"""Registro das ferramentas do Jarvis: a LISTA FECHADA de acoes que a IA pode chamar.

Acao nova = metodo na classe de ferramentas + nome na tupla ``TOOL_NAMES`` dela + uma linha
no mapa ``EXIGENCIAS`` de ``tools/permissoes.py`` (sem isso ela fica sempre bloqueada).
Cada acao passa por ``safe_tool``: erro vira uma frase simples, nunca trava o Jarvis.
Antes de rodar, cada acao confere as permissoes ATUAIS (lidas na hora da chamada).
"""

from __future__ import annotations

import functools
import inspect
import logging
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from jarvis.config import Settings
from jarvis.errors import safe_tool
from jarvis.logging_setup import registrar_segredos
from jarvis.memoria import Memoria, localizar_vault
from jarvis.tools import agenda_tools, permissoes
from jarvis.tools.agenda_tools import AgendaTools
from jarvis.tools.app_tools import AppTools
from jarvis.tools.ativacao_tools import AtivacaoTools
from jarvis.tools.camera_tools import CameraTools
from jarvis.tools.casa_tools import CasaTools
from jarvis.tools.conteudo_externo import GuardaConteudoExterno
from jarvis.tools.desfazer_tools import DesfazerTools
from jarvis.tools.file_tools import FileTools
from jarvis.tools.lembrete_tools import LembreteTools
from jarvis.tools.media_tools import MediaTools
from jarvis.tools.memoria_tools import MemoriaTools
from jarvis.tools.nexus_tools import NexusTools
from jarvis.tools.office_tools import OfficeTools
from jarvis.tools.pilot_tools import PilotTools
from jarvis.tools.security import PathGuard
from jarvis.tools.spotify_tools import SpotifyTools
from jarvis.tools.system_tools import SystemTools
from jarvis.tools.tela_tools import TelaTools
from jarvis.tools.web_tools import WebTools

logger = logging.getLogger(__name__)

__all__ = ["ToolRegistry", "confirm_timeout_for"]

# Acoes que esperam o senhor clicar numa janela ganham mais tempo.
SLOW_TOOLS = frozenset({"delete_to_trash", "pilot_clicar", "pilot_digitar", "pilot_teclas"})

# A janela de confirmacao fecha sozinha esta folga ANTES de o Jarvis desistir de esperar.
# Assim um clique atrasado em "Sim" nunca apaga nada depois que a IA ja ouviu "falhou".
DIALOG_MARGIN_S = 10.0


def confirm_timeout_for(settings: Settings) -> float:
    """Tempo (segundos) que a janela de apagar fica aberta: sempre menor que delete_timeout_s.

    Args:
        settings: configuracoes com ``delete_timeout_s``.
    """
    total = settings.delete_timeout_s
    return max(total - DIALOG_MARGIN_S, total / 2)


def _pasta_usuario() -> Path:
    from jarvis.armazenamento import pasta_usuario

    return pasta_usuario()


def _permissoes_salvas() -> Mapping[str, Any]:
    """Padrao: le o preferencias.json a cada chamada (mudar no painel vale na hora)."""
    from jarvis.ui import preferencias

    return preferencias.carregar_permissoes()


def _ler_permissoes(fonte: Callable[[], Mapping[str, Any]]) -> dict[str, Any]:
    """Permissoes atuais; qualquer erro (ou valor estranho) vira tudo desligado."""
    try:
        return permissoes.normalizar(fonte())
    except Exception:  # noqa: BLE001 - ler permissao nunca derruba o Jarvis
        logger.warning("nao consegui ler as permissoes; tudo desligado", exc_info=True)
        return permissoes.normalizar(None)


def _com_permissao(
    nome: str, func: Callable[..., str], fonte: Callable[[], Mapping[str, Any]]
) -> Callable[..., str]:
    """Embrulha a ferramenta: bloqueada devolve a frase do contrato SEM executar.

    Mantem nome, docstring e assinatura (a SDK do Gemini monta o schema com eles).
    """

    @functools.wraps(func)
    def checar(*args: Any, **kwargs: Any) -> str:
        if not permissoes.permitido(nome, _ler_permissoes(fonte)):
            logger.info("ferramenta bloqueada pelas permissoes: %s", nome)
            return permissoes.mensagem_bloqueio(nome)
        return func(*args, **kwargs)

    return checar


def _com_guarda(
    nome: str, func: Callable[..., str], guarda: GuardaConteudoExterno
) -> Callable[..., str]:
    """Embrulha a ferramenta com a barreira de conteudo externo (``conteudo_externo.py``).

    Antes: recusa acoes de rede se a conversa leu conteudo de fora desde a ultima fala do
    senhor. Depois: marca a conversa quando a ferramenta trouxe conteudo de fora.
    """

    @functools.wraps(func)
    def conferir(*args: Any, **kwargs: Any) -> str:
        recusa = guarda.bloqueio(nome, kwargs)
        if recusa is not None:
            return recusa
        resultado = func(*args, **kwargs)
        guarda.registrar_resultado(nome, resultado)
        return resultado

    return conferir


class ToolRegistry:
    """Monta as ferramentas, embrulha cada uma com ``safe_tool`` e entrega a lista fechada."""

    def __init__(
        self,
        settings: Settings,
        confirm: Callable[[str, str], bool] | None = None,
        permissoes_atuais: Callable[[], Mapping[str, Any]] | None = None,
    ) -> None:
        """Cria o registro.

        Args:
            settings: configuracoes do Jarvis (pasta do projeto e tempos limite).
            confirm: confirmacao manual (titulo, mensagem) -> bool; None usa a janela do Windows.
            permissoes_atuais: funcao que devolve as permissoes de AGORA (chamada a cada
                ferramenta); None le o preferencias.json. Erro = tudo desligado.
        """
        self._settings = settings
        self._permissoes_atuais = permissoes_atuais or _permissoes_salvas
        self._guarda_externo = GuardaConteudoExterno()
        # O log apaga o valor exato das chaves em uso, qualquer que seja o formato delas.
        registrar_segredos(settings.api_key, settings.elevenlabs_api_key)
        # A pasta de dados do usuario guarda as chaves (.env): nenhuma acao mexe nela.
        # "Outros discos" e conferido no PathGuard a cada caminho: as ferramentas de arquivo
        # (de hoje e as novas) herdam a regra sem mudar nada nelas.
        self._guard = PathGuard(
            settings.project_root,
            extra_protected=[_pasta_usuario()],
            outros_drives=self._outros_drives,
        )
        self._apps = AppTools()
        self._memoria = Memoria(lambda: localizar_vault(settings.vault_memoria))
        self._lembretes = LembreteTools()
        files = FileTools(
            self._guard, confirm=confirm, confirm_timeout_s=confirm_timeout_for(settings)
        )
        self._pilot = PilotTools(
            confirm=confirm,
            confirm_timeout_s=confirm_timeout_for(settings),
            fontes_lidas=self._guarda_externo.fontes,
            avancado_liberado=lambda: permissoes.pilot_avancado(
                _ler_permissoes(self._permissoes_atuais)
            ),
        )
        providers: tuple[Any, ...] = (
            SystemTools(),
            self._apps,
            WebTools(),
            files,
            OfficeTools(self._guard),
            self._lembretes,
            MediaTools(),
            SpotifyTools(),
            TelaTools(),
            CameraTools(),
            NexusTools(),
            CasaTools(),
            self._pilot,
            AgendaTools(self._conferir_agendamento),
            DesfazerTools(self._conferir_desfazer),
            MemoriaTools(self._memoria),
            AtivacaoTools(),
        )

        self._tools: dict[str, Callable[..., str]] = {}
        # Para acoes agendadas: a funcao crua (conferir argumentos) e a protegida por safe_tool.
        self._originais: dict[str, Callable[..., str]] = {}
        self._seguras: dict[str, Callable[..., str]] = {}
        for provider in providers:
            for name in provider.TOOL_NAMES:
                if name in self._tools:
                    raise ValueError(f"ferramenta duplicada: {name}")
                self._originais[name] = getattr(provider, name)
                self._seguras[name] = safe_tool(getattr(provider, name))
                self._tools[name] = _com_permissao(
                    name,
                    _com_guarda(name, safe_tool(getattr(provider, name)), self._guarda_externo),
                    self._permissoes_atuais,
                )
        logger.info("ferramentas registradas: %s", ", ".join(self._tools))

    # ------------------------------------------------------------ acoes agendadas
    def _conferir_agendamento(self, nome: str, argumentos: dict[str, Any]) -> str | None:
        """Pode agendar ``nome(**argumentos)``? None = pode; senao, a frase de recusa."""
        original = self._originais.get(nome)
        if original is None or nome in agenda_tools.NAO_AGENDAVEIS:
            return f"Não conheço a ação {nome[:40]!r} para agendar."
        if not permissoes.permitido(nome, self.permissoes()):
            return permissoes.mensagem_bloqueio(nome)
        recusa = self._guarda_externo.bloqueio(nome, argumentos)
        if recusa is not None:
            return recusa
        try:
            inspect.signature(original).bind(**argumentos)
        except TypeError:
            return f"Argumentos inválidos para {nome}. Confira os nomes dos argumentos."
        return None

    def _conferir_desfazer(self, nome: str, argumentos: Mapping[str, Any]) -> str | None:
        """A acao de volta pode rodar agora? Mesmas portas da acao normal."""
        if not permissoes.permitido(nome, self.permissoes()):
            return permissoes.mensagem_bloqueio(nome)
        return self._guarda_externo.bloqueio(nome, argumentos)

    def _executar_agendado(self, nome: str, argumentos: dict[str, Any]) -> str:
        """Executa uma acao agendada (permissoes conferidas de novo agora)."""
        funcao = self._seguras.get(nome)
        if funcao is None or nome in agenda_tools.NAO_AGENDAVEIS:
            return "essa ação não existe mais."
        if not permissoes.permitido(nome, self.permissoes()):
            return "não fiz nada: " + permissoes.mensagem_bloqueio(nome)
        try:
            inspect.signature(self._originais[nome]).bind(**argumentos)
        except TypeError:
            return "não fiz nada: os argumentos não servem mais."
        resultado = funcao(**argumentos)
        # Leitura agendada (pagina, arquivo, tela, Nexus): a conversa fica marcada pela barreira.
        self._guarda_externo.registrar_resultado(nome, resultado)
        return resultado

    def iniciar_agendamentos(self) -> None:
        """Liga o relogio das acoes agendadas a este registro (chamado pelo assistente de voz)."""
        agenda_tools.agendador_padrao().conectar(
            self._executar_agendado,
            lambda fala, **extras: self.agenda.anunciar(fala, **extras),
            lambda nome: nome in self._seguras and nome not in agenda_tools.NAO_AGENDAVEIS,
        )

    def nova_fala_do_senhor(self) -> None:
        """O senhor falou ou digitou de novo: libera as acoes de rede (veja conteudo_externo)."""
        self._guarda_externo.nova_fala()
        self._pilot.nova_fala()  # Modo Pilot: contador de acoes e o mouse recomecam

    def marcar_conteudo_externo(self, nome: str, resultado: str = "") -> None:
        """Conteudo de fora entrou na conversa sem passar por uma ferramenta (botao do olho)."""
        self._guarda_externo.registrar_resultado(nome, resultado)

    def _outros_drives(self) -> bool:
        return permissoes.outros_drives(_ler_permissoes(self._permissoes_atuais))

    def permissoes(self) -> dict[str, Any]:
        """Permissoes valendo agora (completas; erro = tudo desligado)."""
        return _ler_permissoes(self._permissoes_atuais)

    @property
    def functions(self) -> list[Callable[..., str]]:
        """Funcoes embrulhadas, na ordem: system, apps, web, files."""
        return list(self._tools.values())

    @property
    def names(self) -> list[str]:
        """Nomes das ferramentas, na mesma ordem de ``functions``."""
        return list(self._tools)

    def get(self, name: str) -> Callable[..., str] | None:
        """Devolve a ferramenta embrulhada pelo nome, ou None se nao existir.

        Args:
            name: nome da ferramenta (ex.: "create_folder").
        """
        return self._tools.get(name)

    def timeout_for(self, name: str, settings: Settings) -> float:
        """Tempo limite (segundos) para executar a ferramenta.

        Args:
            name: nome da ferramenta.
            settings: configuracoes com ``tool_timeout_s`` e ``delete_timeout_s``.
        """
        return settings.delete_timeout_s if name in SLOW_TOOLS else settings.tool_timeout_s

    @property
    def guard(self) -> PathGuard:
        """Guarda de caminhos compartilhado (pastas do usuario e pastas protegidas)."""
        return self._guard

    @property
    def agenda(self) -> Any:
        """Agenda de lembretes do programa (liga o relogio dos lembretes na primeira vez)."""
        return self._lembretes.agenda

    def memoria_para_prompt(self) -> str:
        """Fatos da memoria para a instrucao de sistema ("" se a permissao esta desligada)."""
        if not permissoes.permitido("memoria_consultar", self.permissoes()):
            return ""
        try:
            return self._memoria.para_prompt()
        except Exception:  # noqa: BLE001 - memoria nunca impede a conversa de comecar
            logger.warning("memoria: nao consegui montar o bloco do prompt", exc_info=True)
            return ""

    @property
    def app_names(self) -> list[str]:
        """Nomes falados dos apps conhecidos (para o prompt de sistema)."""
        return self._apps.app_names
