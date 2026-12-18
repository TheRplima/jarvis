"""Ferramentas do Spotify: tocar pelo nome, pausar, pular, ver o que toca, fila, volume.

So funcionam depois que a pessoa conecta o Spotify na engrenagem (aba Spotify, precisa de
Premium). Sem conexao, cada ferramenta devolve a frase que explica isso, e a IA continua
podendo pausar/pular pelas teclas de midia (``control_media``).

Entradas validadas: lista fechada de acoes e tipos, texto de busca curto, volume de 0 a 100.
Nada aqui grava arquivo nem abre site: so fala com a API do Spotify (e, se nenhum aparelho
estiver ativo, abre o aplicativo do Spotify no Windows).
"""

from __future__ import annotations

import logging
import os
import sys
import time
from collections.abc import Callable
from typing import Any

from jarvis.spotify import MSG_SEM_APARELHO, ClienteSpotify, ErroSpotify
from jarvis.tools.security import normalize

logger = logging.getLogger(__name__)

TIPOS: dict[str, str] = {
    "musica": "track",
    "artista": "artist",
    "album": "album",
    "playlist": "playlist",
}
ACOES: tuple[str, ...] = (
    "pausar",
    "continuar",
    "proxima",
    "anterior",
    "aleatorio_ligar",
    "aleatorio_desligar",
    "volume",
)
BUSCA_MAX = 120
ESPERA_APARELHO_S = 6.0  # depois de abrir o app, espera ele aparecer na lista

MSG_TIPO = "ERRO: tipo invalido. Use: musica, artista, album ou playlist."
MSG_ACAO = (
    "ERRO: acao invalida. Use: pausar, continuar, proxima, anterior, aleatorio_ligar, "
    "aleatorio_desligar ou volume."
)
MSG_BUSCA = "ERRO: diga o nome do que tocar (ate 120 letras). Pergunte ao usuario em uma frase."
MSG_VOLUME = "ERRO: o volume do Spotify vai de 0 a 100."
MSG_NADA = "Não achei nada no Spotify com esse nome. Peça para o usuário repetir o nome."


def _abrir_app_spotify() -> bool:
    """Abre o aplicativo do Spotify no Windows (protocolo ``spotify:``)."""
    if sys.platform != "win32":
        return False
    try:
        os.startfile("spotify:")  # type: ignore[attr-defined]  # noqa: S606 - texto fixo
    except OSError:
        return False
    return True


def _acao(valor: object) -> str:
    """Acao normalizada (sem acento, minuscula, espacos/hifens viram ``_``)."""
    if not isinstance(valor, str) or len(valor) > 40:
        return ""
    return "_".join(normalize(valor).replace("-", " ").split())


def _texto_busca(valor: object) -> str | None:
    if not isinstance(valor, str):
        return None
    texto = " ".join(valor.split())
    if not texto or len(texto) > BUSCA_MAX or any(ord(c) < 32 for c in texto):
        return None
    return texto


def _artistas(item: dict[str, Any]) -> str:
    nomes = [a.get("name", "") for a in item.get("artists") or [] if isinstance(a, dict)]
    return ", ".join(n for n in nomes if n)


def _descrever(item: dict[str, Any], tipo: str) -> str:
    nome = str(item.get("name") or "sem nome")
    if tipo in ("track", "album"):
        artistas = _artistas(item)
        return f"{nome}, de {artistas}" if artistas else nome
    if tipo == "playlist":
        return f"a playlist {nome}"
    return nome


class SpotifyTools:
    """Controle do Spotify pela Web API (lista fechada de acoes)."""

    TOOL_NAMES: tuple[str, ...] = (
        "spotify_play",
        "spotify_control",
        "spotify_now_playing",
        "spotify_add_to_queue",
    )

    def __init__(
        self,
        cliente: ClienteSpotify | None = None,
        abrir_app: Callable[[], bool] = _abrir_app_spotify,
        dormir: Callable[[float], None] = time.sleep,
    ) -> None:
        self._cliente = cliente or ClienteSpotify()
        self._abrir_app = abrir_app
        self._dormir = dormir

    # ------------------------------------------------------------ apoio
    def _aparelho(self) -> str | None:
        """ID de um aparelho para tocar: o ativo, senao o primeiro (abre o app se preciso)."""
        for tentativa in range(2):
            _, dados = self._cliente.chamar("GET", "/me/player/devices")
            aparelhos = [
                a for a in (dados or {}).get("devices") or [] if isinstance(a, dict) and a.get("id")
            ]
            if aparelhos:
                ativo = next((a for a in aparelhos if a.get("is_active")), None)
                escolhido = ativo or next(
                    (a for a in aparelhos if a.get("type") == "Computer"), aparelhos[0]
                )
                return str(escolhido["id"])
            if tentativa == 0 and self._abrir_app():
                # da tempo do app abrir e aparecer na lista de aparelhos
                passos = int(ESPERA_APARELHO_S / 1.0)
                for _ in range(passos):
                    self._dormir(1.0)
                    _, dados = self._cliente.chamar("GET", "/me/player/devices")
                    if (dados or {}).get("devices"):
                        break
                continue
            break
        return None

    def _tocar(self, corpo: dict[str, Any] | None) -> None:
        status, _ = self._cliente.chamar("PUT", "/me/player/play", json=corpo)
        if status == 404:
            aparelho = self._aparelho()
            if aparelho is None:
                raise ErroSpotify(MSG_SEM_APARELHO)
            status, _ = self._cliente.chamar(
                "PUT", "/me/player/play", params={"device_id": aparelho}, json=corpo
            )
        if status not in (200, 202, 204):
            logger.warning("spotify: tocar falhou (HTTP %s)", status)
            raise ErroSpotify("O Spotify não conseguiu tocar agora. Tente de novo.")

    def _buscar(self, busca: str, tipo: str) -> dict[str, Any] | None:
        _, dados = self._cliente.chamar(
            "GET", "/search", params={"q": busca, "type": tipo, "limit": 5}
        )
        itens = ((dados or {}).get(tipo + "s") or {}).get("items") or []
        return next((i for i in itens if isinstance(i, dict) and i.get("uri")), None)

    # ------------------------------------------------------------ ferramentas
    def spotify_play(self, busca: str, tipo: str = "musica") -> str:
        """Toca no Spotify uma musica, artista, album ou playlist PELO NOME.

        Use quando o usuario pedir para tocar algo especifico ("toca Legiao Urbana",
        "coloca a playlist de rock"). Precisa do Spotify conectado na engrenagem.

        Args:
            busca: o que tocar, como o usuario falou (ex.: "Tempo Perdido Legiao Urbana").
            tipo: "musica" (padrao), "artista", "album" ou "playlist".
        """
        texto = _texto_busca(busca)
        if texto is None:
            return MSG_BUSCA
        tipo_api = TIPOS.get(_acao(tipo))
        if tipo_api is None:
            return MSG_TIPO
        try:
            item = self._buscar(texto, tipo_api)
            if item is None:
                return MSG_NADA
            corpo = {"uris": [item["uri"]]} if tipo_api == "track" else {"context_uri": item["uri"]}
            self._tocar(corpo)
        except ErroSpotify as erro:
            return str(erro)
        descricao = _descrever(item, tipo_api)
        logger.info("spotify: tocando %s", tipo_api)
        return f"Pronto: tocando {descricao} no Spotify."

    def spotify_control(self, acao: str, volume: int = 50) -> str:
        """Controla o Spotify conectado: pausar, continuar, pular, voltar, aleatorio, volume.

        Args:
            acao: "pausar", "continuar", "proxima", "anterior", "aleatorio_ligar",
                "aleatorio_desligar" ou "volume".
            volume: so com acao "volume": o volume DO SPOTIFY de 0 a 100.
        """
        nome = _acao(acao)
        if nome not in ACOES:
            return MSG_ACAO
        try:
            if nome == "pausar":
                status, _ = self._cliente.chamar("PUT", "/me/player/pause")
                resposta = "Pronto: pausei o Spotify."
            elif nome == "continuar":
                self._tocar(None)
                return "Pronto: o Spotify voltou a tocar."
            elif nome in ("proxima", "anterior"):
                caminho = "/me/player/next" if nome == "proxima" else "/me/player/previous"
                status, _ = self._cliente.chamar("POST", caminho)
                resposta = (
                    "Pronto: pulei para a próxima música."
                    if nome == "proxima"
                    else "Pronto: voltei a música."
                )
            elif nome.startswith("aleatorio"):
                ligar = nome == "aleatorio_ligar"
                status, _ = self._cliente.chamar(
                    "PUT", "/me/player/shuffle", params={"state": "true" if ligar else "false"}
                )
                resposta = "Pronto: aleatório " + ("ligado." if ligar else "desligado.")
            else:
                if isinstance(volume, bool) or not isinstance(volume, (int, float)):
                    return MSG_VOLUME
                valor = round(volume)
                if not 0 <= valor <= 100:
                    return MSG_VOLUME
                status, _ = self._cliente.chamar(
                    "PUT", "/me/player/volume", params={"volume_percent": valor}
                )
                resposta = f"Pronto: volume do Spotify em {valor}%."
        except ErroSpotify as erro:
            return str(erro)
        if status == 404:
            return MSG_SEM_APARELHO
        if status not in (200, 202, 204):
            logger.warning("spotify: %s falhou (HTTP %s)", nome, status)
            return "O Spotify não fez isso agora. Tente de novo."
        logger.info("spotify: %s", nome)
        return resposta

    def spotify_now_playing(self) -> str:
        """Diz qual musica esta tocando agora no Spotify conectado (nome e artista)."""
        try:
            status, dados = self._cliente.chamar("GET", "/me/player/currently-playing")
        except ErroSpotify as erro:
            return str(erro)
        item = (dados or {}).get("item") if status == 200 else None
        if not isinstance(item, dict):
            return "Nada tocando no Spotify agora."
        descricao = _descrever(item, "track")
        if (dados or {}).get("is_playing"):
            return f"Tocando agora: {descricao}."
        return f"Pausado em: {descricao}."

    def spotify_add_to_queue(self, busca: str) -> str:
        """Poe uma musica na FILA do Spotify (toca depois da atual), procurando pelo nome.

        Args:
            busca: a musica, como o usuario falou (ex.: "Evidencias Chitaozinho").
        """
        texto = _texto_busca(busca)
        if texto is None:
            return MSG_BUSCA
        try:
            item = self._buscar(texto, "track")
            if item is None:
                return MSG_NADA
            status, _ = self._cliente.chamar(
                "POST", "/me/player/queue", params={"uri": item["uri"]}
            )
        except ErroSpotify as erro:
            return str(erro)
        if status == 404:
            return MSG_SEM_APARELHO
        if status not in (200, 202, 204):
            return "O Spotify não pôs na fila agora. Tente de novo."
        return f"Pronto: {_descrever(item, 'track')} vai tocar depois desta."
