"""Aviso de versao nova: consulta a pagina publica de Releases do GitHub, no maximo 1x por dia.

So LEITURA de uma informacao publica (a ultima versao publicada), sem chave e sem enviar
nenhum dado da pessoa (o GitHub ve so o endereco de rede e o "User-Agent: Jarvis/x.y.z").
Nada e baixado nem instalado: se houver versao nova, a janela mostra um aviso discreto com
um link para a pagina da Release, que abre no navegador.

Regras:
- desligavel na engrenagem (preferencia ``verificar_versao``; padrao ligado);
- no maximo 1 consulta por dia (a data da ultima tentativa fica em ``versao_verificada_em``);
- sem internet, erro, resposta estranha, gigante ou demorada: silencio total (so log);
- versao comparada como numeros (1.10.0 > 1.9.0); pre-release e rascunho sao ignorados;
- o link so e aceito se for ``https://github.com/mateusmirandaia/jarvis/releases...``.

Nenhuma funcao publica daqui levanta excecao.
"""

from __future__ import annotations

import json
import logging
import re
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

from jarvis import __version__
from jarvis.rede import contexto_ssl
from jarvis.ui import preferencias

logger = logging.getLogger(__name__)

URL_API = "https://api.github.com/repos/mateusmirandaia/jarvis/releases/latest"
URL_RELEASES = "https://github.com/mateusmirandaia/jarvis/releases"
HOST_RELEASES = "github.com"
CAMINHO_RELEASES = "/mateusmirandaia/jarvis/releases"
TIMEOUT = httpx.Timeout(6.0, connect=4.0)
MAX_BYTES = 512 * 1024  # a resposta normal tem poucos KB (as notas da Release vem junto)
TAG_MAX = 32
URL_MAX = 200

CHAVE_ATIVO = "verificar_versao"
CHAVE_DATA = "versao_verificada_em"

# "1.10", "1.10.2", "v1.0.0". So digitos ASCII; nada de sufixo (-beta, +build, espacos).
_TAG = re.compile(r"[vV]?([0-9]{1,6})\.([0-9]{1,6})(?:\.([0-9]{1,6}))?")
# Pagina de uma Release: .../releases, .../releases/latest ou .../releases/tag/<tag simples>.
_CAMINHO = re.compile(
    re.escape(CAMINHO_RELEASES) + r"(?:/latest|/tag/[A-Za-z0-9][A-Za-z0-9._-]{0,31})?/?"
)

Versao = tuple[int, int, int]


@dataclass(frozen=True)
class VersaoNova:
    """Versao publicada mais nova que a instalada.

    Attributes:
        versao: texto para mostrar ("1.10" ou "1.10.2"), montado a partir dos numeros.
        url: pagina da Release no GitHub (ja validada por ``url_release_segura``).
    """

    versao: str
    url: str


def versao_tupla(texto: object) -> Versao | None:
    """Converte "v1.10.0" / "1.10" em ``(1, 10, 0)``; qualquer outra coisa vira None."""
    if not isinstance(texto, str) or len(texto) > TAG_MAX:
        return None
    achado = _TAG.fullmatch(texto)
    if achado is None:
        return None
    maior, menor, correcao = achado.groups()
    return int(maior), int(menor), int(correcao or 0)


def texto_versao(versao: Versao) -> str:
    """``(1, 10, 0)`` -> "1.10"; ``(1, 10, 2)`` -> "1.10.2"."""
    maior, menor, correcao = versao
    return f"{maior}.{menor}" if correcao == 0 else f"{maior}.{menor}.{correcao}"


def url_release_segura(url: object) -> bool:
    """True so para ``https://github.com/mateusmirandaia/jarvis/releases[...]`` (sem truques).

    Recusa: outro host ou porta, usuario/senha, ``?`` ou ``#``, espacos/controle, caminho
    fora de ``/releases`` (inclusive ``..``) e endereco longo demais.
    """
    if not isinstance(url, str) or not url or len(url) > URL_MAX:
        return False
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) > 126 or ch == "\\" for ch in url):
        return False
    try:
        partes = urlsplit(url)
        porta = partes.port
    except ValueError:
        return False
    return (
        partes.scheme == "https"
        and partes.netloc == HOST_RELEASES
        and partes.hostname == HOST_RELEASES
        and porta is None
        and partes.username is None
        and not partes.query
        and not partes.fragment
        and "?" not in url
        and "#" not in url
        and _CAMINHO.fullmatch(partes.path) is not None
    )


def interpretar(dados: object, atual: str = __version__) -> VersaoNova | None:
    """Le a resposta da API e devolve a versao nova, ou None (igual, menor, estranha).

    Args:
        dados: JSON ja decodificado da API do GitHub.
        atual: versao instalada (``jarvis.__version__``).
    """
    if not isinstance(dados, Mapping):
        return None
    # A /latest nunca devolve rascunho nem pre-release, mas confere assim mesmo.
    if dados.get("draft") is not False or dados.get("prerelease") is not False:
        return None
    publicada = versao_tupla(dados.get("tag_name"))
    instalada = versao_tupla(atual)
    if publicada is None or instalada is None or publicada <= instalada:
        return None
    url = dados.get("html_url")
    if not url_release_segura(url):
        # Endereco estranho: ignora o que veio e usa a pagina de Releases fixa.
        logger.info("link da Release fora do padrao; usando a pagina de Releases")
        url = URL_RELEASES
    return VersaoNova(versao=texto_versao(publicada), url=str(url))


def _ler_limitado(resposta: httpx.Response) -> bytes | None:
    """Corpo da resposta com no maximo ``MAX_BYTES`` (maior que isso = None)."""
    tamanho = resposta.headers.get("content-length", "")
    if tamanho.isdigit() and int(tamanho) > MAX_BYTES:
        return None
    corpo = bytearray()
    for pedaco in resposta.iter_bytes():
        corpo.extend(pedaco)
        if len(corpo) > MAX_BYTES:
            return None
    return bytes(corpo)


def _transporte_padrao() -> httpx.BaseTransport | None:
    """Transporte usado quando ninguem passa um (None = internet). Os testes trocam este."""
    return None


def buscar(
    transport: httpx.BaseTransport | None = None, atual: str = __version__
) -> VersaoNova | None:
    """Consulta a API do GitHub UMA vez. Nunca levanta: qualquer problema vira None + log.

    Args:
        transport: transporte do httpx (os testes passam um falso; None = internet).
        atual: versao instalada.
    """
    cabecalhos = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"Jarvis/{__version__}",
    }
    try:
        with (
            httpx.Client(
                timeout=TIMEOUT,
                transport=transport if transport is not None else _transporte_padrao(),
                follow_redirects=False,
                headers=cabecalhos,
                verify=contexto_ssl(),
            ) as cliente,
            cliente.stream("GET", URL_API) as resposta,
        ):
            if resposta.status_code != 200:
                logger.info("verificacao de versao: resposta %s", resposta.status_code)
                return None
            corpo = _ler_limitado(resposta)
        if corpo is None:
            logger.info("verificacao de versao: resposta grande demais, ignorada")
            return None
        dados = json.loads(corpo.decode("utf-8"))
    except Exception as erro:  # noqa: BLE001 - sem internet/erro: silencio, so log
        logger.info("verificacao de versao falhou (%s); sigo sem aviso", type(erro).__name__)
        return None
    try:
        return interpretar(dados, atual)
    except Exception:  # noqa: BLE001 - resposta estranha nunca derruba nada
        logger.info("verificacao de versao: resposta inesperada, ignorada")
        return None


# ------------------------------------------------------------------ preferencia
def ativo(prefs: Mapping[str, Any] | None = None, caminho: Path | None = None) -> bool:
    """True se a verificacao esta ligada (padrao: ligada; so ``False`` de verdade desliga)."""
    if prefs is None:
        prefs = preferencias.carregar(caminho)
    return prefs.get(CHAVE_ATIVO) is not False


def definir_ativo(ligado: object, caminho: Path | None = None) -> bool:
    """Liga/desliga a verificacao. Devolve True se gravou (``ligado`` precisa ser bool)."""
    if not isinstance(ligado, bool):
        return False
    if not preferencias.atualizar({CHAVE_ATIVO: ligado}, caminho):
        return False
    logger.info("aviso de versao nova %s", "ligado" if ligado else "desligado")
    return True


def deve_verificar(prefs: Mapping[str, Any], hoje: date) -> bool:
    """Ligada e ainda nao tentou hoje (data diferente, inclusive relogio voltando)."""
    return ativo(prefs) and prefs.get(CHAVE_DATA) != hoje.isoformat()


def verificar_se_preciso(
    *,
    transport: httpx.BaseTransport | None = None,
    hoje: date | None = None,
    atual: str = __version__,
    caminho: Path | None = None,
) -> VersaoNova | None:
    """Consulta o GitHub se estiver ligada e se ainda nao tentou hoje. Nunca levanta.

    A data e gravada ANTES da consulta: sem internet, abrir o Jarvis varias vezes no mesmo
    dia nao fica tentando de novo.
    """
    try:
        dia = hoje or date.today()
        prefs = preferencias.carregar(caminho)
        if not deve_verificar(prefs, dia):
            return None
        if not preferencias.atualizar({CHAVE_DATA: dia.isoformat()}, caminho):
            return None  # sem gravar a data, nao consulta (evita repetir a cada abertura)
    except Exception:  # noqa: BLE001 - nunca derruba a janela
        logger.info("verificacao de versao: nao consegui ler as preferencias")
        return None
    nova = buscar(transport, atual)
    if nova is not None:
        logger.info("versao nova disponivel: %s", nova.versao)
    return nova


def iniciar_em_segundo_plano(
    avisar: Callable[[VersaoNova], None],
    *,
    transport: httpx.BaseTransport | None = None,
    caminho: Path | None = None,
) -> threading.Thread:
    """Roda ``verificar_se_preciso`` numa thread e chama ``avisar`` se houver versao nova."""

    def trabalho() -> None:
        nova = verificar_se_preciso(transport=transport, caminho=caminho)
        if nova is None:
            return
        try:
            avisar(nova)
        except Exception:  # noqa: BLE001 - a janela pode estar fechando
            logger.debug("nao consegui mostrar o aviso de versao", exc_info=True)

    thread = threading.Thread(target=trabalho, name="jarvis-versao", daemon=True)
    thread.start()
    return thread
