"""Cliente do Home Assistant: ligar, desligar e ver o estado de uma LISTA FECHADA de aparelhos.

Regras:

- Endereco e aparelhos ficam em ``%APPDATA%\\Jarvis\\casa.json`` (configuracao, sem segredo); o
  token de longa duracao fica no ``.env`` do usuario como ``HA_TOKEN``, cifrado com o DPAPI.
  Nada disso vem do modelo: ele so escolhe um NOME da lista e uma acao.
- So enderecos da rede de casa, da Tailscale ou do proprio computador (IP privado, 100.64/10 ou
  loopback, conferido na hora de cada chamada). Nunca um servidor na internet.
- So dominios simples de liga/desliga (``DOMINIOS_PERMITIDOS``). Fechadura, alarme, portao e
  persiana ficam de fora mesmo se alguem colocar no arquivo.
- Token recusado (401): o Home Assistant bane o IP depois de varias falhas, entao o Jarvis nao
  tenta de novo ate o token mudar.
- Nada levanta excecao para quem chama sem ser ``ErroCasa`` (com a frase para o senhor).

Configurar (no terminal, na pasta do Jarvis)::

    python -m jarvis.casa configurar

Pergunta o endereco e o token (o token nao aparece na tela), testa, lista os aparelhos
permitidos e grava o ``casa.json``. Depois e so trocar os nomes no arquivo pelo jeito que o
senhor fala ("luz da sala").
"""

from __future__ import annotations

import ipaddress
import json
import logging
import socket
import threading
import time
import unicodedata
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)

ARQUIVO = "casa.json"
VAR_TOKEN = "HA_TOKEN"  # noqa: S105 - nome da variavel, nao o valor
TOKEN_MIN = 32
TIMEOUT_S = 8.0
MAX_BYTES = 4 * 1024 * 1024
MAX_APARELHOS = 60
DOMINIOS_PERMITIDOS: frozenset[str] = frozenset(
    {"light", "switch", "fan", "input_boolean", "media_player", "climate", "humidifier"}
)
_TAILSCALE = ipaddress.ip_network("100.64.0.0/10")
ACOES: dict[str, str] = {"ligar": "turn_on", "desligar": "turn_off"}

MSG_SEM_CONFIG = (
    "A casa ainda não está configurada no Jarvis. No terminal, rode: "
    "python -m jarvis.casa configurar"
)
MSG_ENDERECO = "O endereço do Home Assistant precisa ser da rede de casa. Não vou usar outro."
MSG_TOKEN = (
    "O Home Assistant recusou o token do Jarvis. Não vou tentar de novo até o token ser "
    "atualizado, para o Home Assistant não bloquear este computador."
)
MSG_FORA = "Não consegui falar com o Home Assistant agora. Confira se ele está ligado."
MSG_DEMOROU = "O Home Assistant demorou demais para responder."
MSG_RUIM = "O Home Assistant respondeu num formato que eu não entendi."
MSG_NAO_ACHOU = "O aparelho {entidade} não existe mais no Home Assistant."


class ErroCasa(Exception):
    """Falha ao falar com o Home Assistant; a mensagem ja e a frase para o senhor."""


@dataclass(frozen=True)
class ConfigCasa:
    endereco: str = ""
    token: str = field(default="", repr=False)
    aparelhos: Mapping[str, str] = field(default_factory=dict)  # nome falado -> entity_id


def normalizar_nome(texto: object) -> str:
    """Minusculas, sem acento e com espacos simples ("Luz da Sála " -> "luz da sala")."""
    sem_acento = unicodedata.normalize("NFKD", str(texto))
    sem_acento = "".join(c for c in sem_acento if not unicodedata.combining(c))
    return " ".join(sem_acento.lower().split())


def entidade_valida(entidade: object) -> bool:
    """True para ``dominio.objeto`` com dominio permitido e so letras/numeros/_."""
    if not isinstance(entidade, str) or entidade.count(".") != 1:
        return False
    dominio, objeto = entidade.split(".")
    return (
        dominio in DOMINIOS_PERMITIDOS
        and 0 < len(objeto) <= 100
        and all(c.isascii() and (c.isalnum() or c == "_") for c in objeto)
    )


def _ip_de_casa(ip: str) -> bool:
    try:
        endereco = ipaddress.ip_address(ip.split("%", 1)[0])
    except ValueError:
        return False
    if endereco.is_private or endereco.is_loopback or endereco.is_link_local:
        return True
    # Tailscale usa a faixa 100.64.0.0/10 (rede privada entre os aparelhos do senhor).
    return endereco in _TAILSCALE


def _resolver(host: str) -> list[str]:
    return [str(item[4][0]) for item in socket.getaddrinfo(host, None)]


def endereco_de_casa(endereco: str, resolver: Callable[[str], list[str]] | None = None) -> bool:
    """True se a URL e http(s), sem usuario/senha/caminho estranho, e o host so resolve para IPs
    da rede de casa (ou do proprio computador)."""
    try:
        partes = urlsplit(str(endereco))
        partes.port  # noqa: B018 - porta invalida levanta ValueError
    except ValueError:
        return False
    host = partes.hostname or ""
    if (
        partes.scheme not in ("http", "https")
        or not host
        or partes.username
        or partes.password
        or partes.query
        or partes.fragment
        or partes.path not in ("", "/")
    ):
        return False
    try:
        ips = (resolver or _resolver)(host)
    except OSError:
        return False
    return bool(ips) and all(_ip_de_casa(ip) for ip in ips)


def caminho_config() -> Path:
    from jarvis.armazenamento import pasta_usuario

    return pasta_usuario() / ARQUIVO


def ler_arquivo(caminho: Path | None = None) -> tuple[str, dict[str, str]]:
    """(endereco, {nome falado: entity_id}) do ``casa.json``; invalidos sao ignorados."""
    arquivo = caminho or caminho_config()
    try:
        dados = json.loads(arquivo.read_text("utf-8"))
    except (OSError, ValueError):
        return "", {}
    if not isinstance(dados, Mapping):
        return "", {}
    endereco = dados.get("endereco")
    brutos = dados.get("aparelhos")
    aparelhos: dict[str, str] = {}
    if isinstance(brutos, Mapping):
        for nome, entidade in list(brutos.items())[:MAX_APARELHOS]:
            chave = normalizar_nome(nome)
            if chave and len(chave) <= 60 and entidade_valida(entidade):
                aparelhos[chave] = str(entidade)
    return (endereco.strip().rstrip("/") if isinstance(endereco, str) else ""), aparelhos


def configuracao() -> ConfigCasa:
    """Configuracao atual: ``casa.json`` + ``HA_TOKEN`` (ambiente ou ``.env`` do usuario)."""
    import os

    from jarvis import armazenamento

    endereco, aparelhos = ler_arquivo()
    token = os.environ.get(VAR_TOKEN) or armazenamento.ler_env_usuario().get(VAR_TOKEN) or ""
    token = token.strip()
    if token:
        from jarvis.logging_setup import registrar_segredos

        registrar_segredos(token)
    return ConfigCasa(endereco=endereco, token=token, aparelhos=aparelhos)


Requisitar = Callable[[str, str, str, Mapping[str, Any] | None], tuple[int, bytes]]


def _requisitar_http(
    metodo: str, url: str, token: str, corpo: Mapping[str, Any] | None
) -> tuple[int, bytes]:
    import httpx

    cabecalhos = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    with (
        httpx.Client(timeout=TIMEOUT_S, trust_env=False, follow_redirects=False) as cliente,
        cliente.stream(metodo, url, headers=cabecalhos, json=corpo) as resposta,
    ):
        dados = bytearray()
        for pedaco in resposta.iter_bytes():
            dados.extend(pedaco)
            if len(dados) > MAX_BYTES:
                raise ErroCasa(MSG_RUIM)
        return resposta.status_code, bytes(dados)


@dataclass(frozen=True)
class Estado:
    entidade: str
    estado: str
    nome: str = ""


class ClienteCasa:
    """Chamadas ao Home Assistant com as travas de seguranca."""

    def __init__(
        self,
        config: Callable[[], ConfigCasa] | None = None,
        requisitar: Requisitar | None = None,
        resolver: Callable[[str], list[str]] | None = None,
        relogio: Callable[[], float] = time.monotonic,
    ) -> None:
        self._config = config or configuracao
        self._requisitar = requisitar or _requisitar_http
        self._resolver = resolver
        self._relogio = relogio
        self._trava = threading.Lock()
        self._token_recusado: str | None = None

    def aparelhos(self) -> dict[str, str]:
        return dict(self._config().aparelhos)

    def _chamar(self, metodo: str, caminho: str, corpo: Mapping[str, Any] | None = None) -> Any:
        cfg = self._config()
        if len(cfg.token) < TOKEN_MIN or not cfg.endereco:
            raise ErroCasa(MSG_SEM_CONFIG)
        if not endereco_de_casa(cfg.endereco, self._resolver):
            logger.warning("endereco do Home Assistant recusado (fora da rede de casa)")
            raise ErroCasa(MSG_ENDERECO)
        with self._trava:
            if self._token_recusado == cfg.token:
                raise ErroCasa(MSG_TOKEN)
            inicio = self._relogio()
            try:
                status, dados = self._requisitar(metodo, cfg.endereco + caminho, cfg.token, corpo)
            except ErroCasa:
                raise
            except Exception as erro:  # noqa: BLE001 - rede: frase simples
                nome = type(erro).__name__
                logger.info("casa: falha de rede (%s)", nome)
                raise ErroCasa(MSG_DEMOROU if "Timeout" in nome else MSG_FORA) from erro
            logger.info(
                "casa: %s %s -> HTTP %s em %.2f s",
                metodo,
                caminho,
                status,
                self._relogio() - inicio,
            )
            if status == 401:
                self._token_recusado = cfg.token
                raise ErroCasa(MSG_TOKEN)
            if status == 404:
                raise ErroCasa(MSG_RUIM)
            if status != 200:
                raise ErroCasa(MSG_FORA)
        try:
            return json.loads(dados.decode("utf-8")) if dados else None
        except (UnicodeDecodeError, json.JSONDecodeError) as erro:
            raise ErroCasa(MSG_RUIM) from erro

    def estado(self, entidade: str) -> Estado:
        if not entidade_valida(entidade):
            raise ErroCasa(MSG_RUIM)
        try:
            dados = self._chamar("GET", f"/api/states/{entidade}")
        except ErroCasa as erro:
            if str(erro) == MSG_RUIM:
                raise ErroCasa(MSG_NAO_ACHOU.format(entidade=entidade)) from erro
            raise
        if not isinstance(dados, Mapping) or not isinstance(dados.get("state"), str):
            raise ErroCasa(MSG_RUIM)
        atributos = dados.get("attributes")
        nome = atributos.get("friendly_name") if isinstance(atributos, Mapping) else None
        return Estado(entidade, dados["state"], nome if isinstance(nome, str) else "")

    def acionar(self, entidade: str, acao: str) -> None:
        """Liga ou desliga (``acao`` em ``ACOES``). Raises: ErroCasa."""
        servico = ACOES.get(acao)
        if servico is None or not entidade_valida(entidade):
            raise ErroCasa(MSG_RUIM)
        dominio = entidade.split(".", 1)[0]
        self._chamar("POST", f"/api/services/{dominio}/{servico}", {"entity_id": entidade})

    def listar_permitidos(self) -> list[Estado]:
        """Todos os aparelhos do HA com dominio permitido (usado so no ``configurar``)."""
        dados = self._chamar("GET", "/api/states")
        if not isinstance(dados, list):
            raise ErroCasa(MSG_RUIM)
        saida: list[Estado] = []
        for item in dados:
            if not isinstance(item, Mapping):
                continue
            entidade = item.get("entity_id")
            if not entidade_valida(entidade):
                continue
            atributos = item.get("attributes")
            nome = atributos.get("friendly_name") if isinstance(atributos, Mapping) else None
            saida.append(
                Estado(
                    str(entidade), str(item.get("state", "")), nome if isinstance(nome, str) else ""
                )
            )
        return saida


# ---------------------------------------------------------------------- configurar
def configurar(
    entrada: Callable[[str], str] = input,
    senha: Callable[[str], str] | None = None,
    imprimir: Callable[[str], None] = print,
    caminho: Path | None = None,
    salvar_token: Callable[[str], bool] | None = None,
    cliente: Callable[[ConfigCasa], ClienteCasa] | None = None,
) -> int:
    """Assistente de terminal: endereco + token, testa e grava o ``casa.json``."""
    import getpass

    from jarvis import armazenamento

    pedir_senha = senha or getpass.getpass
    arquivo = caminho or caminho_config()
    endereco = entrada("Endereço do Home Assistant (ex.: http://192.168.0.10:8123): ")
    endereco = endereco.strip().rstrip("/")
    if not endereco_de_casa(endereco):
        imprimir(MSG_ENDERECO)
        return 1
    token = pedir_senha("Token de longa duração (não aparece na tela): ").strip()
    if len(token) < TOKEN_MIN or not armazenamento.valor_seguro(token):
        imprimir("Esse token não parece válido. Copie de novo do Home Assistant.")
        return 1
    cfg = ConfigCasa(endereco=endereco, token=token)
    novo = (cliente or (lambda c: ClienteCasa(config=lambda: c)))(cfg)
    try:
        encontrados = novo.listar_permitidos()
    except ErroCasa as erro:
        imprimir(str(erro))
        return 1
    _, atuais = ler_arquivo(arquivo)
    ja_tem = set(atuais.values())
    aparelhos = dict(atuais)
    for item in encontrados:
        if item.entidade in ja_tem:
            continue
        nome = normalizar_nome(item.nome or item.entidade.split(".", 1)[1].replace("_", " "))
        while nome in aparelhos:
            nome += " 2"
        aparelhos[nome] = item.entidade
        if len(aparelhos) >= MAX_APARELHOS:
            break
    gravar = salvar_token or (lambda t: armazenamento.salvar_segredos({VAR_TOKEN: t}))
    if not gravar(token):
        imprimir("Não consegui guardar o token.")
        return 1
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    arquivo.write_text(
        json.dumps({"endereco": endereco, "aparelhos": aparelhos}, ensure_ascii=False, indent=2),
        "utf-8",
    )
    imprimir(f"Pronto: {len(aparelhos)} aparelho(s) em {arquivo}")
    for nome, entidade in aparelhos.items():
        imprimir(f"  {nome} -> {entidade}")
    imprimir(
        "Troque os nomes no arquivo pelo jeito que o senhor fala e apague o que o Jarvis não "
        "deve controlar. Depois ligue a permissão Controlar a casa na engrenagem."
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    import sys

    argumentos = sys.argv[1:] if argv is None else argv
    if argumentos[:1] != ["configurar"]:
        print("Uso: python -m jarvis.casa configurar")
        return 2
    return configurar()


if __name__ == "__main__":
    raise SystemExit(main())
