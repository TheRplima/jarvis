# Baseado na contribuicao de douglas13091982-bit (PR #1), revisado e endurecido no Jarvis 1.0.
"""Guarda de rede: so deixa o Jarvis LER a internet PUBLICA.

Uma pagina (ou um texto lido) pode tentar fazer a IA abrir enderecos da rede do senhor:
o roteador, a impressora, um servico local, o "metadata" de uma nuvem (169.254.169.254).
Por isso, antes de cada pedido (inclusive em cada redirecionamento), o endereco passa aqui:

- so http e https, sem "usuario@", sem caracteres estranhos e em portas comuns;
- nada de "localhost", nomes sem ponto (rede interna) ou sufixos locais (.local, .lan...);
- IP escrito como numero disfarçado (2130706433, 0x7f.1) e recusado;
- o nome e resolvido e TODOS os IPs precisam ser publicos. O pedido depois vai direto para
  um desses IPs ja conferidos (``Destino.ips``): o DNS nao tem uma "segunda chance" de
  responder outro IP (DNS rebinding).

Nada aqui levanta excecao para quem chama: o resultado e ``None`` (recusado) ou o destino.
"""

from __future__ import annotations

import ipaddress
import logging
import re
import socket
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)

URL_MAX_CHARS = 2000
PORTAS_PERMITIDAS = frozenset({80, 443, 8080, 8443})
_PROIBIDOS = re.compile(r"[\x00-\x20\x7f\\]")
_ESQUEMA = re.compile(r"^[a-z][a-z0-9+.\-]*:", re.IGNORECASE)
_HOST_COM_PORTA = re.compile(r"^[^:/]+:\d+(/|$)")
_ROTULO_NUMERICO = re.compile(r"^(0x[0-9a-f]*|[0-9]+)$", re.IGNORECASE)
_NOMES_LOCAIS = frozenset({"localhost", "localhost.localdomain", "ip6-localhost", "ip6-loopback"})
_SUFIXOS_LOCAIS = (
    ".local",
    ".localhost",
    ".internal",
    ".lan",
    ".home",
    ".home.arpa",
    ".corp",
    ".intranet",
    ".arpa",
)
# Redes recusadas mesmo que a versao do Python as considere "globais" (varia entre versoes).
_REDES_BLOQUEADAS = tuple(
    ipaddress.ip_network(rede)
    for rede in (
        "0.0.0.0/8",
        "10.0.0.0/8",
        "100.64.0.0/10",
        "127.0.0.0/8",
        "169.254.0.0/16",
        "172.16.0.0/12",
        "192.0.0.0/24",
        "192.168.0.0/16",
        "198.18.0.0/15",
        "224.0.0.0/4",
        "240.0.0.0/4",
        "::/128",
        "::1/128",
        "fc00::/7",
        "fe80::/10",
        "fec0::/10",
        "ff00::/8",
        "2001::/32",  # Teredo (tunel que carrega um IPv4 dentro)
        "2001:db8::/32",
        "2002::/16",  # 6to4 (idem)
    )
)
# IPv6 que carregam um IPv4 nos ultimos 32 bits (NAT64 e "IPv4-compativel", obsoleto).
_REDES_COM_IPV4 = tuple(
    ipaddress.ip_network(rede) for rede in ("64:ff9b::/96", "64:ff9b:1::/48", "::/96")
)

Resolvedor = Callable[[str], list[str]]


@dataclass(frozen=True)
class Destino:
    """Endereco conferido: a URL, o nome do site (em ASCII), a porta e os IPs publicos dele."""

    url: str
    host: str
    porta: int
    esquema: str
    ips: tuple[str, ...]


def _resolver(host: str) -> list[str]:
    """Todos os IPs do nome (vazio se nao resolver)."""
    try:
        infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        return []
    return sorted({str(info[4][0]) for info in infos})


def ip_publico(texto: str) -> bool:
    """True se o IP e da internet publica (nao e local, privado, reservado nem multicast)."""
    try:
        ip = ipaddress.ip_address(str(texto).split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            return ip_publico(str(ip.ipv4_mapped))
        if any(ip in rede for rede in _REDES_COM_IPV4):
            if ip == ipaddress.IPv6Address("::") or ip == ipaddress.IPv6Address("::1"):
                return False
            return ip_publico(str(ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)))
    if any(ip in rede for rede in _REDES_BLOQUEADAS):
        return False
    return ip.is_global and not ip.is_multicast


def _host_ascii(host: str) -> str | None:
    """Nome do site em ASCII (sites com acento viram "xn--..."), ou None se invalido."""
    try:
        return host.encode("idna").decode("ascii").lower()
    except UnicodeError:
        return None


def destino_publico(endereco: str, resolver: Resolvedor | None = None) -> Destino | None:
    """Confere o endereco e devolve o destino (com os IPs publicos) ou None se recusar.

    Args:
        endereco: o que a IA pediu ou o "Location" de um redirecionamento
            (ex.: "g1.globo.com" ou "https://exemplo.com/a").
        resolver: funcao nome -> lista de IPs (injetavel em testes).
    """
    url = str(endereco).strip()
    if not url or len(url) > URL_MAX_CHARS or _PROIBIDOS.search(url):
        return None
    if not url.lower().startswith(("http://", "https://")):
        if _ESQUEMA.match(url) and not _HOST_COM_PORTA.match(url):
            return None  # javascript:, file:, ms-settings:, ftp: ...
        url = "https://" + url
    try:
        partes = urlsplit(url)
        esquema = partes.scheme.lower()
        bruto = (partes.hostname or "").rstrip(".")
        porta = partes.port
    except ValueError:
        return None
    if esquema not in ("http", "https") or not bruto or "@" in partes.netloc:
        return None
    if porta is None:
        porta = 443 if esquema == "https" else 80
    if porta not in PORTAS_PERMITIDAS:
        return None
    # IP escrito direto ([::1], 8.8.8.8).
    try:
        ipaddress.ip_address(bruto.split("%", 1)[0])
        literal = True
    except ValueError:
        literal = False
    if literal:
        if not ip_publico(bruto):
            return None
        return Destino(url, bruto, porta, esquema, (bruto,))
    host = _host_ascii(bruto)
    if not host or host in _NOMES_LOCAIS or host.endswith(_SUFIXOS_LOCAIS) or "." not in host:
        return None  # nome sem ponto = maquina da rede interna
    if all(_ROTULO_NUMERICO.match(rotulo) for rotulo in host.split(".")):
        return None  # numero disfarçado de IP (0x7f.1, 127.1, 2130706433.0)
    ips = (resolver or _resolver)(host)
    if not ips or not all(ip_publico(ip) for ip in ips):
        logger.warning("endereco recusado pela guarda de rede: %s -> %s", host, ips or "sem IP")
        return None
    return Destino(url, host, porta, esquema, tuple(ips))


def url_publica(endereco: str, resolver: Resolvedor | None = None) -> str | None:
    """Atalho: a URL pronta (com https:// se faltar) ou None se nao for site publico."""
    destino = destino_publico(endereco, resolver)
    return destino.url if destino else None
