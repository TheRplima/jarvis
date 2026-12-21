"""Cliente do Nexus (agente de saude no OpenClaw): leitura da projecao de saude.

O Nexus expoe, no gateway do OpenClaw, a rota ``GET /health/projection`` (plugin
``health-projection``, feita para o Home Assistant). Ela e SO LEITURA: roda um exporter que so le
o vault e devolve JSON (``schema_version`` 1) com ~130 metricas no formato::

    {"value": ..., "unit": ..., "as_of": "AAAA-MM-DD", "source": ..., "quality": ...,
     "status": ..., "extra": {...} | null, "meta": {...}}

Regras deste cliente:

- Endereco e token vem da CONFIGURACAO (ambiente ou ``.env`` do usuario, cifrado com o DPAPI),
  nunca do modelo. O endereco padrao e ``http://127.0.0.1:18789/health/projection`` e so
  enderecos do proprio computador sao aceitos.
- Token errado: o Nexus bloqueia o IP por 60 s depois de 10 falhas, e esse IP pode ser o mesmo do
  Home Assistant. Por isso, depois de um 401 o Jarvis NAO tenta de novo ate o token mudar.
- Cache de 60 s (o mesmo do plugin): perguntas seguidas nao geram o exporter de novo.
- Nada do payload de saude vai para o log: so status HTTP, tempo e o status do exporter.
- Nada aqui levanta excecao para quem chama sem ser ``ErroNexus`` (com a frase para o senhor).
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)

URL_PADRAO = "http://127.0.0.1:18789/health/projection"
VAR_URL = "NEXUS_PROJECTION_URL"
VAR_TOKEN = "NEXUS_HEALTH_TOKEN"  # noqa: S105 - nome da variavel, nao o valor
TOKEN_MIN = 32
TIMEOUT_S = 20.0  # o exporter tem ate 15 s
CACHE_S = 60.0
MAX_BYTES = 2 * 1024 * 1024
_HOSTS_LOCAIS = frozenset({"127.0.0.1", "localhost", "::1"})

MSG_SEM_CONFIG = (
    "O Nexus ainda não está configurado no Jarvis (falta o token da projeção de saúde)."
)
MSG_TOKEN = (
    "O Nexus recusou o token do Jarvis. Não vou tentar de novo até o token ser atualizado, "
    "para não bloquear o Home Assistant."
)
MSG_FORA = "Não consegui falar com o Nexus agora. Confira se o OpenClaw está rodando."
MSG_DEMOROU = "O Nexus demorou demais para responder. Tente de novo daqui a pouco."
MSG_RUIM = "O Nexus respondeu num formato que eu não entendi. Não vou chutar o resultado."
MSG_LIMITE = "O Nexus pediu para esperar um minuto antes de consultar de novo."


class ErroNexus(Exception):
    """Falha ao consultar o Nexus; a mensagem ja e a frase para o senhor."""


@dataclass(frozen=True)
class Projecao:
    """Resposta valida da projecao de saude."""

    exportado_em: str
    status_exporter: str
    metricas: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    # Metricas que o exporter disse que deram ERRO (de "exporter.errors": "metrica: erro").
    com_erro: frozenset[str] = frozenset()

    @property
    def hoje(self) -> str:
        """Data local (America/Sao_Paulo) em que o Nexus gerou a projecao (AAAA-MM-DD)."""
        return self.exportado_em[:10]

    def metrica(self, nome: str) -> Mapping[str, Any]:
        valor = self.metricas.get(nome)
        return valor if isinstance(valor, Mapping) else {}


def url_local(url: str) -> bool:
    """True se a URL e http(s) para o proprio computador (o Nexus roda aqui)."""
    try:
        partes = urlsplit(str(url))
    except ValueError:
        return False
    return (
        partes.scheme in ("http", "https")
        and (partes.hostname or "") in _HOSTS_LOCAIS
        and not partes.username
        and not partes.password
    )


def configuracao() -> tuple[str, str]:
    """(url, token) do ambiente ou do ``.env`` do usuario; vazio se nao houver."""
    import os

    from jarvis import armazenamento

    salvos = armazenamento.ler_env_usuario()
    url = (os.environ.get(VAR_URL) or salvos.get(VAR_URL) or URL_PADRAO).strip()
    token = (os.environ.get(VAR_TOKEN) or salvos.get(VAR_TOKEN) or "").strip()
    if token:
        from jarvis.logging_setup import registrar_segredos

        registrar_segredos(token)
    return url, token


def interpretar(dados: object) -> Projecao:
    """Valida o JSON da projecao. Raises: ErroNexus se o formato nao for o esperado."""
    if not isinstance(dados, Mapping) or dados.get("schema_version") != 1:
        raise ErroNexus(MSG_RUIM)
    metricas = dados.get("metrics")
    if not isinstance(metricas, Mapping):
        raise ErroNexus(MSG_RUIM)
    exporter = dados.get("exporter")
    status = exporter.get("status") if isinstance(exporter, Mapping) else None
    exportado = dados.get("exported_at")
    erros = exporter.get("errors") if isinstance(exporter, Mapping) else None
    com_erro = frozenset(
        str(item).split(":", 1)[0].strip() for item in erros or [] if isinstance(item, str)
    )
    return Projecao(
        exportado_em=exportado if isinstance(exportado, str) else "",
        status_exporter=status if isinstance(status, str) else "desconhecido",
        metricas={str(k): v for k, v in metricas.items() if isinstance(v, Mapping)},
        com_erro=com_erro,
    )


Buscador = Callable[[str, str], tuple[int, bytes]]


def _buscar_http(url: str, token: str) -> tuple[int, bytes]:
    import httpx

    with (
        httpx.Client(timeout=TIMEOUT_S, trust_env=False, follow_redirects=False) as cliente,
        cliente.stream(
            "GET", url, headers={"Authorization": f"Bearer {token}", "Accept": "application/json"}
        ) as resposta,
    ):
        corpo = bytearray()
        for pedaco in resposta.iter_bytes():
            corpo.extend(pedaco)
            if len(corpo) > MAX_BYTES:
                raise ErroNexus(MSG_RUIM)
        return resposta.status_code, bytes(corpo)


class ClienteNexus:
    """Busca a projecao de saude com cache curto e trava de token recusado."""

    def __init__(
        self,
        config: Callable[[], tuple[str, str]] | None = None,
        buscar: Buscador | None = None,
        relogio: Callable[[], float] = time.monotonic,
    ) -> None:
        self._config = config or configuracao
        self._buscar = buscar or _buscar_http
        self._relogio = relogio
        self._trava = threading.Lock()
        self._cache: tuple[float, Projecao] | None = None
        self._token_recusado: str | None = None
        self._espera_ate = 0.0

    def projecao(self) -> Projecao:
        """A projecao atual (do cache, se tiver menos de 60 s). Raises: ErroNexus."""
        url, token = self._config()
        if len(token) < TOKEN_MIN:
            raise ErroNexus(MSG_SEM_CONFIG)
        if not url_local(url):
            logger.warning("endereco do Nexus recusado (so o proprio computador)")
            raise ErroNexus(MSG_SEM_CONFIG)
        with self._trava:
            agora = self._relogio()
            if self._token_recusado == token:
                raise ErroNexus(MSG_TOKEN)
            if agora < self._espera_ate:
                raise ErroNexus(MSG_LIMITE)
            if self._cache is not None and agora - self._cache[0] < CACHE_S:
                return self._cache[1]
            inicio = agora
            try:
                status, corpo = self._buscar(url, token)
            except ErroNexus:
                raise
            except Exception as erro:  # noqa: BLE001 - rede: frase simples
                nome = type(erro).__name__
                logger.info("nexus: falha de rede (%s)", nome)
                if "Timeout" in nome:
                    raise ErroNexus(MSG_DEMOROU) from erro
                raise ErroNexus(MSG_FORA) from erro
            duracao = self._relogio() - inicio
            logger.info("nexus: GET projecao -> HTTP %s em %.2f s", status, duracao)
            if status == 401:
                self._token_recusado = token
                raise ErroNexus(MSG_TOKEN)
            if status == 429:
                self._espera_ate = self._relogio() + 60.0
                raise ErroNexus(MSG_LIMITE)
            if status == 503:
                raise ErroNexus(MSG_SEM_CONFIG)
            if status == 502:
                raise ErroNexus(MSG_DEMOROU if b"timeout" in corpo else MSG_FORA)
            if status != 200:
                raise ErroNexus(MSG_FORA)
            try:
                projecao = interpretar(json.loads(corpo.decode("utf-8")))
            except (UnicodeDecodeError, json.JSONDecodeError) as erro:
                raise ErroNexus(MSG_RUIM) from erro
            logger.info("nexus: exporter %s", projecao.status_exporter)
            self._cache = (self._relogio(), projecao)
            return projecao
