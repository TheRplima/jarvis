"""Spotify: login da pessoa (OAuth com PKCE) e controle do player pela Web API.

Como funciona (opcional; precisa de Spotify Premium):

1. A pessoa cria um app no painel de desenvolvedor do Spotify (tipo "Personal"), coloca o
   endereco de retorno ``http://127.0.0.1:8765/callback`` e cola o **Client ID** na engrenagem.
   O Client ID e publico: com PKCE nao existe "senha do app" (client secret).
2. Ao clicar em Conectar, o Jarvis abre o login do Spotify no navegador e espera a volta num
   servidorzinho que so escuta em ``127.0.0.1`` (o proprio computador), so no caminho
   ``/callback`` e so por alguns minutos. O ``state`` aleatorio impede que outra pagina
   entregue um codigo falso.
3. O codigo vira um *refresh token*, guardado no ``.env`` do usuario (como as outras chaves).
   O *access token* (vale 1 hora) fica so na memoria e e renovado sozinho.

Nada aqui levanta excecao para quem chama a ferramenta: erro vira ``ErroSpotify`` com uma
frase simples, que a ferramenta devolve para a IA falar.
"""

from __future__ import annotations

import base64
import hashlib
import html
import http.server
import logging
import re
import secrets
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx

from jarvis import armazenamento
from jarvis.logging_setup import registrar_segredos
from jarvis.rede import contexto_ssl

logger = logging.getLogger(__name__)

PORTA_RETORNO = 8765
CAMINHO_RETORNO = "/callback"
ENDERECO_RETORNO = f"http://127.0.0.1:{PORTA_RETORNO}{CAMINHO_RETORNO}"
URL_LOGIN = "https://accounts.spotify.com/authorize"
URL_TOKEN = "https://accounts.spotify.com/api/token"  # noqa: S105 - endereco, nao senha
URL_API = "https://api.spotify.com/v1"
ESCOPOS = "user-read-playback-state user-modify-playback-state user-read-currently-playing"
ESPERA_LOGIN_S = 180.0
TEMPO_HTTP_S = 5.0  # curto: a ferramenta responde antes do tempo limite dela (20 s)

_CLIENT_ID = re.compile(r"[0-9a-fA-F]{32}")

MSG_CLIENT_ID = (
    "Esse Client ID não parece certo. Ele tem 32 letras e números: copie do painel do "
    "Spotify, na página do seu app."
)
MSG_PORTA = (
    "Não consegui abrir o retorno do login (porta 8765 ocupada). Feche outros programas que "
    "usem essa porta e tente de novo."
)
MSG_NAVEGADOR = "Não consegui abrir o navegador para o login do Spotify."
MSG_TEMPO = "O login do Spotify não voltou a tempo. Clique em Conectar e tente de novo."
MSG_NEGADO = "O acesso ao Spotify foi recusado na tela de login."
MSG_STATE = "A volta do login não bateu com o pedido (proteção de segurança). Tente de novo."
MSG_TOKEN = (
    "O Spotify não aceitou o login. Confira se o endereço de retorno no app do Spotify é "
    "exatamente " + ENDERECO_RETORNO + " e se a sua conta está liberada no app."
)
MSG_SALVAR = "Conectei, mas não consegui salvar o acesso no seu computador."
MSG_CONECTADO = "Spotify conectado. Agora é só pedir a música."

PAGINA_RETORNO = """<!doctype html><html lang="pt-BR"><meta charset="utf-8">
<title>Jarvis + Spotify</title>
<body style="font-family:Segoe UI,sans-serif;background:#030605;color:#E6F1EE;
display:flex;align-items:center;justify-content:center;height:100vh;margin:0">
<div style="text-align:center"><h1 style="color:#1DB954">{titulo}</h1>
<p>{texto}</p><p style="color:#7FA09A">Pode fechar esta aba e voltar para o Jarvis.</p></div>
</body></html>"""


class ErroSpotify(Exception):
    """Falha com uma frase pronta para a pessoa ouvir."""


def client_id_valido(valor: object) -> bool:
    """True para um Client ID do Spotify (32 caracteres hexadecimais)."""
    return isinstance(valor, str) and _CLIENT_ID.fullmatch(valor) is not None


def gerar_pkce() -> tuple[str, str]:
    """Devolve ``(verificador, desafio)`` do PKCE (S256).

    O verificador fica so na memoria do Jarvis; o desafio (hash) vai na URL de login.
    """
    verificador = secrets.token_urlsafe(64)[:96]
    resumo = hashlib.sha256(verificador.encode("ascii")).digest()
    desafio = base64.urlsafe_b64encode(resumo).rstrip(b"=").decode("ascii")
    return verificador, desafio


def url_de_login(client_id: str, desafio: str, state: str) -> str:
    """URL do login do Spotify (PKCE) que volta para ``ENDERECO_RETORNO``."""
    consulta = urlencode(
        {
            "client_id": client_id,
            "response_type": "code",
            "redirect_uri": ENDERECO_RETORNO,
            "code_challenge_method": "S256",
            "code_challenge": desafio,
            "scope": ESCOPOS,
            "state": state,
        }
    )
    return f"{URL_LOGIN}?{consulta}"


# ---------------------------------------------------------------- credenciais
@dataclass(frozen=True)
class Credenciais:
    """O que fica salvo: Client ID (publico) e refresh token (segredo)."""

    client_id: str = ""
    refresh_token: str = ""

    @property
    def conectado(self) -> bool:
        return bool(self.client_id and self.refresh_token)


def credenciais_salvas() -> Credenciais:
    """Le o Client ID e o refresh token do ``.env`` do usuario (nunca do projeto)."""
    valores = armazenamento.ler_env_usuario()
    client_id = valores.get(armazenamento.SPOTIFY_CLIENT_ID, "").strip()
    refresh = valores.get(armazenamento.SPOTIFY_REFRESH_TOKEN, "").strip()
    if refresh:
        registrar_segredos(refresh)
    return Credenciais(client_id if client_id_valido(client_id) else "", refresh)


def salvar_credenciais(client_id: str | None, refresh_token: str | None) -> bool:
    """Grava (``None`` apaga) as credenciais no ``.env`` do usuario."""
    return armazenamento.salvar_segredos(
        {
            armazenamento.SPOTIFY_CLIENT_ID: client_id,
            armazenamento.SPOTIFY_REFRESH_TOKEN: refresh_token,
        }
    )


def _cliente_http(transporte: httpx.BaseTransport | None) -> httpx.Client:
    if transporte is not None:
        return httpx.Client(transport=transporte, timeout=TEMPO_HTTP_S)
    return httpx.Client(verify=contexto_ssl(), timeout=TEMPO_HTTP_S)


# --------------------------------------------------------------------- login
class _Retorno(http.server.BaseHTTPRequestHandler):
    """Recebe ``/callback?code=...&state=...`` uma vez e guarda no servidor."""

    server_version = "Jarvis"
    sys_version = ""

    def do_GET(self) -> None:  # noqa: N802 - nome exigido pelo http.server
        partes = urlsplit(self.path)
        if partes.path != CAMINHO_RETORNO:
            self.send_response(404)
            self.end_headers()
            return
        consulta = {k: v[0] for k, v in parse_qs(partes.query).items() if v}
        servidor: Any = self.server
        servidor.resultado = consulta
        ok = "code" in consulta
        titulo = "Spotify conectado!" if ok else "Login não concluído"
        texto = (
            "O Jarvis já pode controlar a sua música."
            if ok
            else "O acesso não foi liberado. Volte ao Jarvis e tente de novo."
        )
        corpo = PAGINA_RETORNO.format(titulo=html.escape(titulo), texto=html.escape(texto))
        dados = corpo.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(dados)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(dados)

    def log_message(self, formato: str, *args: Any) -> None:  # noqa: D102 - silencioso
        return  # nada no log: a URL tem o codigo de login


def esperar_retorno(
    state: str,
    abrir: Callable[[], bool],
    espera_s: float = ESPERA_LOGIN_S,
    porta: int = PORTA_RETORNO,
) -> str:
    """Abre o retorno em 127.0.0.1, chama ``abrir()`` e espera o codigo; devolve o ``code``.

    Raises:
        ErroSpotify: porta ocupada, navegador nao abriu, tempo esgotado, acesso negado ou
            ``state`` diferente do pedido.
    """
    try:
        servidor = http.server.HTTPServer(("127.0.0.1", porta), _Retorno)
    except OSError as erro:
        raise ErroSpotify(MSG_PORTA) from erro
    servidor.timeout = 0.5
    servidor.resultado = None  # type: ignore[attr-defined]
    try:
        if not abrir():
            raise ErroSpotify(MSG_NAVEGADOR)
        limite = time.monotonic() + espera_s
        while servidor.resultado is None and time.monotonic() < limite:  # type: ignore[attr-defined]
            servidor.handle_request()
        resultado: Mapping[str, str] | None = servidor.resultado  # type: ignore[attr-defined]
    finally:
        servidor.server_close()
    if resultado is None:
        raise ErroSpotify(MSG_TEMPO)
    if not secrets.compare_digest(resultado.get("state", ""), state):
        raise ErroSpotify(MSG_STATE)
    if "error" in resultado or "code" not in resultado:
        raise ErroSpotify(MSG_NEGADO)
    return resultado["code"]


def conectar(
    client_id: str,
    abrir_url: Callable[[str], bool],
    *,
    espera_s: float = ESPERA_LOGIN_S,
    porta: int = PORTA_RETORNO,
    transporte: httpx.BaseTransport | None = None,
    salvar: Callable[[str | None, str | None], bool] = salvar_credenciais,
) -> tuple[bool, str]:
    """Faz o login completo e salva o acesso. Devolve ``(ok, mensagem para a pessoa)``."""
    if not client_id_valido(client_id):
        return False, MSG_CLIENT_ID
    verificador, desafio = gerar_pkce()
    state = secrets.token_urlsafe(24)
    url = url_de_login(client_id, desafio, state)
    try:
        codigo = esperar_retorno(state, lambda: bool(abrir_url(url)), espera_s, porta)
        with _cliente_http(transporte) as http_:
            resposta = http_.post(
                URL_TOKEN,
                data={
                    "grant_type": "authorization_code",
                    "code": codigo,
                    "redirect_uri": ENDERECO_RETORNO,
                    "client_id": client_id,
                    "code_verifier": verificador,
                },
            )
    except ErroSpotify as erro:
        logger.info("login do Spotify nao concluido: %s", erro)
        return False, str(erro)
    except httpx.HTTPError as erro:
        logger.warning("login do Spotify: falha de rede (%s)", type(erro).__name__)
        return False, "Não consegui falar com o Spotify. Confira a internet e tente de novo."
    if resposta.status_code != 200:
        logger.warning("login do Spotify recusado: HTTP %s", resposta.status_code)
        return False, MSG_TOKEN
    try:
        dados = resposta.json()
    except ValueError:
        dados = None
    if not isinstance(dados, dict):
        return False, MSG_TOKEN
    refresh = str(dados.get("refresh_token") or "")
    if not armazenamento.valor_seguro(refresh):
        return False, MSG_TOKEN
    registrar_segredos(refresh, str(dados.get("access_token") or ""))
    if not salvar(client_id, refresh):
        return False, MSG_SALVAR
    logger.info("Spotify conectado")
    return True, MSG_CONECTADO


# ------------------------------------------------------------------- cliente
MSG_DESCONECTADO = (
    "O Spotify não está conectado. Diga ao usuário, em uma frase, que ele conecta na "
    "engrenagem, aba Spotify (precisa de Spotify Premium). Para só pausar ou pular a música, "
    "use control_media."
)
MSG_PREMIUM = "O Spotify só deixa controlar a música com conta Premium."
MSG_SEM_APARELHO = (
    "Não achei o Spotify aberto em nenhum aparelho. Abra o Spotify no computador ou no "
    "celular e peça de novo."
)
MSG_LIMITE = "O Spotify pediu para esperar um pouco antes de novos pedidos."
MSG_REDE = "Não consegui falar com o Spotify agora. Confira a internet."
MSG_ACESSO = "O Spotify recusou o acesso salvo. Conecte de novo na engrenagem, aba Spotify."


class ClienteSpotify:
    """Chamadas da Web API com renovacao automatica do token (thread-safe)."""

    def __init__(
        self,
        credenciais: Callable[[], Credenciais] = credenciais_salvas,
        salvar: Callable[[str | None, str | None], bool] = salvar_credenciais,
        transporte: httpx.BaseTransport | None = None,
        relogio: Callable[[], float] = time.monotonic,
    ) -> None:
        self._credenciais = credenciais
        self._salvar = salvar
        self._transporte = transporte
        self._relogio = relogio
        self._trava = threading.Lock()
        self._token = ""
        self._vence_em = 0.0
        self._refresh_do_token = ""

    def conectado(self) -> bool:
        """True quando ha Client ID e refresh token salvos."""
        return self._credenciais().conectado

    def esquecer(self) -> None:
        """Apaga o token da memoria (ao desconectar)."""
        with self._trava:
            self._token = ""
            self._vence_em = 0.0
            self._refresh_do_token = ""

    def _renovar(self, cred: Credenciais) -> str:
        try:
            with _cliente_http(self._transporte) as http_:
                resposta = http_.post(
                    URL_TOKEN,
                    data={
                        "grant_type": "refresh_token",
                        "refresh_token": cred.refresh_token,
                        "client_id": cred.client_id,
                    },
                )
            dados = resposta.json() if resposta.status_code == 200 else {}
        except (httpx.HTTPError, ValueError) as erro:
            logger.warning("Spotify: falha ao renovar o acesso (%s)", type(erro).__name__)
            raise ErroSpotify(MSG_REDE) from erro
        if resposta.status_code in (400, 401):
            logger.warning("Spotify recusou o refresh token (HTTP %s)", resposta.status_code)
            raise ErroSpotify(MSG_ACESSO)
        if resposta.status_code != 200 or not isinstance(dados, dict):
            raise ErroSpotify(MSG_REDE)
        token = str(dados.get("access_token") or "")
        if not token:
            raise ErroSpotify(MSG_ACESSO)
        registrar_segredos(token)
        novo_refresh = str(dados.get("refresh_token") or "")
        if novo_refresh and novo_refresh != cred.refresh_token:
            # O Spotify pode trocar o refresh token: guarda o novo para a proxima vez.
            registrar_segredos(novo_refresh)
            if not armazenamento.valor_seguro(novo_refresh) or not self._salvar(
                cred.client_id, novo_refresh
            ):
                logger.warning("nao consegui guardar o refresh token novo do Spotify")
        validade = float(dados.get("expires_in") or 3600)
        self._vence_em = self._relogio() + max(60.0, validade - 60.0)
        self._refresh_do_token = novo_refresh or cred.refresh_token
        return token

    def _token_valido(self) -> str:
        cred = self._credenciais()
        if not cred.conectado:
            raise ErroSpotify(MSG_DESCONECTADO)
        with self._trava:
            mesmo_login = self._refresh_do_token in (cred.refresh_token, "")
            if self._token and mesmo_login and self._relogio() < self._vence_em:
                return self._token
            self._token = self._renovar(cred)
            return self._token

    def chamar(
        self,
        metodo: str,
        caminho: str,
        *,
        params: Mapping[str, Any] | None = None,
        json: Any = None,
    ) -> tuple[int, Any]:
        """Chama ``URL_API + caminho``. Devolve ``(status, json ou None)``.

        Renova o token uma vez se o Spotify responder 401. Traduz Premium (403), limite (429)
        e falha de rede em ``ErroSpotify``.
        """
        for tentativa in (1, 2):
            token = self._token_valido()
            try:
                with _cliente_http(self._transporte) as http_:
                    resposta = http_.request(
                        metodo,
                        URL_API + caminho,
                        params=params,
                        json=json,
                        headers={"Authorization": f"Bearer {token}"},
                    )
            except httpx.HTTPError as erro:
                logger.warning("Spotify: falha de rede (%s)", type(erro).__name__)
                raise ErroSpotify(MSG_REDE) from erro
            if resposta.status_code == 401 and tentativa == 1:
                with self._trava:
                    self._token = ""
                continue
            break
        status = resposta.status_code
        dados: Any = None
        if resposta.content:
            try:
                dados = resposta.json()
            except ValueError:
                dados = None
        if status == 403 and "PREMIUM" in str(dados).upper():
            raise ErroSpotify(MSG_PREMIUM)
        if status == 429:
            raise ErroSpotify(MSG_LIMITE)
        if status == 401:
            raise ErroSpotify(MSG_ACESSO)
        return status, dados
