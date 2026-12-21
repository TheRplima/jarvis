"""Preferencias do Jarvis guardadas fora da pasta do projeto (nada secreto fica aqui).

Chaves: ``visual``, ``voz``, ``nome``, ``fone`` (bool), ``idioma`` (veja ``jarvis.idiomas``),
``ambiente_barulhento`` (bool), ``anti_eco`` (bool), ``palavra_ativacao`` (bool),
``personalidade``, ``cores_painel``,
``configurado`` (bool),
``elevenlabs_voz_nome``, ``fonte_voz`` e ``permissoes`` (veja ``jarvis.tools.permissoes``).
As chaves de API ficam no ``.env`` da mesma pasta (veja ``jarvis.armazenamento``).

O arquivo fica em ``%APPDATA%\\Jarvis\\preferencias.json`` no Windows e em
``~/.config/jarvis/preferencias.json`` nos outros sistemas. Ele e pequeno, em JSON, e pode
ganhar outras chaves no futuro: salvar uma preferencia nunca apaga as outras.

Nenhuma funcao daqui levanta excecao: erro de disco vira log + valor seguro
(``{}`` ao carregar, ``False`` ao salvar). A interface nunca pode derrubar o assistente.
"""

from __future__ import annotations

import json
import logging
import os
import sys
import tempfile
import threading
import unicodedata
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# Lista oficial dos visuais (um arquivo ui/visuais/<id>.js para cada um). A ordem e a da tela
# de escolha. "galaxia" (Galaxia Neural) e o visual de entrada: a janela abre nele quando nada
# foi escolhido. "globo" (o orb original) e o mais simples e fica como reserva quando um visual
# falha (isso e feito no orb.html).
VISUAIS: tuple[str, ...] = (
    "galaxia",
    "globo",
    "cortex",
    "reator",
    "holograma",
    "mapa",
    "esfera",
    "aura",
    "cerebro",
)
VISUAL_PADRAO = "galaxia"

ARQUIVO = "preferencias.json"
ARQUIVO_MAX_BYTES = 256 * 1024  # o normal e menos de 1 KB
CHAVE_VISUAL = "visual"
CHAVE_VOZ = "voz"
CHAVE_NOME = "nome"
CHAVE_FONE = "fone"
CHAVE_IDIOMA = "idioma"
CHAVE_BARULHO = "ambiente_barulhento"
CHAVE_PERSONALIDADE = "personalidade"
CHAVE_ANTI_ECO = "anti_eco"
CHAVE_ATIVACAO = "palavra_ativacao"
CHAVE_CORES = "cores_painel"
CHAVE_CONFIGURADO = "configurado"
CHAVE_ELEVENLABS_VOZ_NOME = "elevenlabs_voz_nome"
CHAVE_FONTE_VOZ = "fonte_voz"
FONTES_VOZ: tuple[str, ...] = ("google", "elevenlabs")
CHAVE_PERMISSOES = "permissoes"
NOME_MAX = 40


def caminho_preferencias() -> Path:
    """Devolve o caminho do arquivo de preferencias conforme o sistema operacional."""
    if sys.platform == "win32":
        appdata = os.getenv("APPDATA", "").strip()
        base = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
        return base / "Jarvis" / ARQUIVO
    return Path.home() / ".config" / "jarvis" / ARQUIVO


def visual_valido(id_visual: object) -> bool:
    """Diz se ``id_visual`` e um dos ids de ``VISUAIS``."""
    return isinstance(id_visual, str) and id_visual in VISUAIS


def carregar(caminho: Path | None = None) -> dict[str, Any]:
    """Le as preferencias salvas.

    Args:
        caminho: arquivo a ler; None usa ``caminho_preferencias()``.

    Returns:
        O conteudo do arquivo; ``{}`` se ele nao existir, estiver corrompido ou nao puder ser lido.
    """
    try:
        arquivo = caminho or caminho_preferencias()
        if not arquivo.exists():
            return {}
        # E lido a cada acao (permissoes): arquivo enorme vale como corrompido, sem ler tudo.
        with arquivo.open("rb") as entrada:
            bruto = entrada.read(ARQUIVO_MAX_BYTES + 1)
        if len(bruto) > ARQUIVO_MAX_BYTES:
            logger.warning("arquivo de preferencias grande demais; usando o padrao")
            return {}
        dados = json.loads(bruto.decode("utf-8-sig"))  # aceita BOM (Bloco de Notas)
    except (OSError, ValueError, RuntimeError):
        logger.warning("nao consegui ler as preferencias; usando o padrao", exc_info=True)
        return {}
    if not isinstance(dados, dict):
        logger.warning("arquivo de preferencias com formato inesperado; usando o padrao")
        return {}
    return dados


def nome_valido(nome: object) -> bool:
    """Diz se ``nome`` serve como "Como devo te chamar?": texto curto, sem quebra de linha.

    Vazio vale (o nome e opcional). Ate ``NOME_MAX`` caracteres depois de tirar os espacos das
    pontas; nenhum caractere de controle (quebra de linha, tab, nulo, separadores Unicode).
    """
    if not isinstance(nome, str):
        return False
    limpo = nome.strip()
    if len(limpo) > NOME_MAX:
        return False
    # "Cs": metade de emoji (o texto foi cortado no meio). O ZWJ (U+200D) e Cf, mas so junta
    # emojis (ex.: familia), entao e aceito.
    return not any(
        unicodedata.category(caractere) in {"Cc", "Cf", "Cs", "Zl", "Zp"} and caractere != "\u200d"
        for caractere in limpo
    )


def atualizar(alteracoes: dict[str, Any], caminho: Path | None = None) -> bool:
    """Grava as chaves de ``alteracoes`` no arquivo, preservando as outras.

    A escrita e atomica (arquivo temporario na mesma pasta + ``os.replace``): se o
    computador desligar no meio, o arquivo antigo continua inteiro. Quem chama valida os
    valores; aqui so se garante que da para gravar em JSON.

    Args:
        alteracoes: chaves e valores a gravar (valor None apaga a chave).
        caminho: arquivo a gravar; None usa ``caminho_preferencias()``.

    Returns:
        True se salvou; False se a gravacao falhar.
    """
    # Ler-alterar-gravar sob trava: a verificacao de versao (thread propria) grava a data
    # enquanto a janela pode estar gravando permissoes; sem a trava, uma apagaria a outra.
    with _TRAVA_GRAVAR:
        return _atualizar(alteracoes, caminho)


_TRAVA_GRAVAR = threading.RLock()


def _atualizar(alteracoes: dict[str, Any], caminho: Path | None) -> bool:
    temporario: str | None = None
    try:
        arquivo = caminho or caminho_preferencias()
        dados = carregar(arquivo)
        for chave, valor in alteracoes.items():
            if valor is None:
                dados.pop(chave, None)
            else:
                dados[chave] = valor
        arquivo.parent.mkdir(parents=True, exist_ok=True)
        descritor, temporario = tempfile.mkstemp(
            prefix=".preferencias-", suffix=".tmp", dir=arquivo.parent
        )
        with os.fdopen(descritor, "w", encoding="utf-8") as saida:
            json.dump(dados, saida, ensure_ascii=False, indent=2)
            saida.flush()
            os.fsync(saida.fileno())
        os.replace(temporario, arquivo)
        temporario = None
    except (OSError, ValueError, TypeError, RuntimeError):
        logger.warning("nao consegui salvar as preferencias %s", sorted(alteracoes), exc_info=True)
        return False
    finally:
        if temporario is not None:
            try:
                os.unlink(temporario)
            except OSError:
                pass
    return True


def salvar_visual(id_visual: object, caminho: Path | None = None) -> bool:
    """Salva o visual escolhido, preservando as outras chaves do arquivo.

    Args:
        id_visual: id do visual (precisa estar em ``VISUAIS``).
        caminho: arquivo a gravar; None usa ``caminho_preferencias()``.

    Returns:
        True se salvou; False se o id for invalido ou a gravacao falhar.
    """
    if not visual_valido(id_visual):
        logger.warning("visual desconhecido, nao salvei: %r", id_visual)
        return False
    if not atualizar({CHAVE_VISUAL: id_visual}, caminho):
        return False
    logger.info("visual salvo: %s", id_visual)
    return True


def visual_inicial(forcado: str = "", caminho: Path | None = None) -> str | None:
    """Decide o visual ao abrir a janela.

    Ordem: ``JARVIS_VISUAL`` do .env (``forcado``) se for valido; senao a preferencia salva;
    senao None, que significa "nada escolhido ainda" (a janela abre no ``VISUAL_PADRAO``).

    Args:
        forcado: valor de ``Settings.visual`` (vazio = nao forcado).
        caminho: arquivo de preferencias; None usa ``caminho_preferencias()``.

    Returns:
        O id do visual ou None.
    """
    if forcado:
        if visual_valido(forcado):
            return forcado
        logger.warning("JARVIS_VISUAL=%r nao existe; opcoes: %s", forcado, ", ".join(VISUAIS))
    salvo = carregar(caminho).get(CHAVE_VISUAL)
    return salvo if visual_valido(salvo) else None


def carregar_permissoes(caminho: Path | None = None) -> dict[str, Any]:
    """Permissoes atuais, sempre completas e validas (sem chave/corrompido = tudo desligado).

    Le o arquivo a cada chamada: a checagem das ferramentas usa esta funcao NA HORA da
    chamada, entao mudar no painel vale na hora.

    Args:
        caminho: arquivo de preferencias; None usa ``caminho_preferencias()``.
    """
    from jarvis.tools import permissoes

    return permissoes.normalizar(carregar(caminho).get(CHAVE_PERMISSOES))


def salvar_permissoes(dados: object, caminho: Path | None = None) -> bool:
    """Valida e grava as permissoes (gravacao atomica, preservando as outras chaves).

    Args:
        dados: modelo de ``jarvis.tools.permissoes`` (valor invalido = nao salva).
        caminho: arquivo a gravar; None usa ``caminho_preferencias()``.

    Returns:
        True se salvou; False se os dados forem invalidos ou a gravacao falhar.
    """
    from jarvis.tools import permissoes

    validas = permissoes.validar(dados)
    if validas is None:
        logger.warning("permissoes invalidas, nao salvei")
        return False
    if not atualizar({CHAVE_PERMISSOES: validas}, caminho):
        return False
    logger.info("permissoes salvas: %s", validas)
    return True


# Cores do painel (os painéis laterais e o topo). "auto" segue a cor do visual escolhido.
# Os ids batem com as paletas do orb.html (CSS e PALETAS).
CORES_PADRAO = "auto"
CORES_PAINEL: dict[str, str] = {
    "auto": "Automática (a cor do visual)",
    "petroleo": "Petróleo (verde-água)",
    "nuvem": "Nuvem (verde-água claro)",
    "aurora": "Aurora (ciano e laranja)",
    "aura": "Aura (azul)",
    "brasil": "Brasil (verde e amarelo)",
    "por_do_sol": "Pôr do sol (laranja)",
    "rubi": "Rubi (vermelho)",
    "grafite": "Grafite (cinza)",
}


def cores_validas(valor: object) -> bool:
    """True se ``valor`` é um id de cores do painel."""
    return isinstance(valor, str) and valor in CORES_PAINEL


def cores_do_painel(prefs: dict[str, Any] | None = None) -> str:
    """As cores do painel salvas (ou ``"auto"`` se nada válido foi salvo)."""
    valor = (prefs if prefs is not None else carregar()).get(CHAVE_CORES)
    return valor if cores_validas(valor) else CORES_PADRAO


def lista_cores_para_janela() -> list[dict[str, str]]:
    """``[{id, rotulo}]`` na ordem de exibição."""
    return [{"id": i, "rotulo": r} for i, r in CORES_PAINEL.items()]
