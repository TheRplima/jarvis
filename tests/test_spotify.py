"""Spotify: login PKCE, renovacao do token, ferramentas e ponte da engrenagem (sem internet)."""

from __future__ import annotations

import base64
import hashlib
import json
import socket
import threading
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from jarvis import armazenamento, config, spotify
from jarvis.config import Settings
from jarvis.spotify import ClienteSpotify, Credenciais, ErroSpotify
from jarvis.tools.spotify_tools import SpotifyTools
from jarvis.ui import preferencias
from jarvis.ui.api_config import ApiJs

CLIENT_ID = "0123456789abcdef0123456789abcdef"
REFRESH = "AQD-refresh_token.de.teste-123456"


@pytest.fixture
def pastas(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    projeto = tmp_path / "projeto"
    projeto.mkdir()
    monkeypatch.setattr(
        preferencias, "caminho_preferencias", lambda: tmp_path / "Jarvis" / "preferencias.json"
    )
    monkeypatch.setattr(config, "raiz_projeto", lambda: projeto)
    return tmp_path


def _porta_livre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class _Spotify:
    """Servidor falso: token, busca, player. Guarda cada pedido em ``pedidos``."""

    def __init__(self) -> None:
        self.pedidos: list[httpx.Request] = []
        self.respostas: dict[tuple[str, str], list[httpx.Response]] = {}
        self.token_status = 200
        self.novo_refresh = ""

    def quando(self, metodo: str, caminho: str, *respostas: httpx.Response) -> None:
        self.respostas[(metodo, caminho)] = list(respostas)

    def __call__(self, pedido: httpx.Request) -> httpx.Response:
        self.pedidos.append(pedido)
        if pedido.url.host == "accounts.spotify.com":
            corpo: dict[str, Any] = {"access_token": "token-de-acesso-123", "expires_in": 3600}
            if self.novo_refresh:
                corpo["refresh_token"] = self.novo_refresh
            if parse_qs(pedido.content.decode()).get("grant_type") == ["authorization_code"]:
                corpo["refresh_token"] = REFRESH
            return httpx.Response(self.token_status, json=corpo)
        chave = (pedido.method, pedido.url.path.removeprefix("/v1"))
        fila = self.respostas.get(chave)
        if fila:
            return fila.pop(0) if len(fila) > 1 else fila[0]
        return httpx.Response(204)

    def caminhos(self) -> list[str]:
        return [f"{p.method} {p.url.path.removeprefix('/v1')}" for p in self.pedidos]


def _cliente(falso: _Spotify, salvos: list[Any] | None = None, **kw: Any) -> ClienteSpotify:
    def salvar(cid: str | None, ref: str | None) -> bool:
        if salvos is not None:
            salvos.append((cid, ref))
        return True

    return ClienteSpotify(
        credenciais=kw.pop("credenciais", lambda: Credenciais(CLIENT_ID, REFRESH)),
        salvar=salvar,
        transporte=httpx.MockTransport(falso),
        **kw,
    )


# ------------------------------------------------------------------ basico
def test_client_id_valido() -> None:
    assert spotify.client_id_valido(CLIENT_ID)
    for ruim in ("", "abc", CLIENT_ID + "0", "z" * 32, None, 32, CLIENT_ID[:-1] + " "):
        assert not spotify.client_id_valido(ruim)


def test_pkce_e_url_de_login() -> None:
    verificador, desafio = spotify.gerar_pkce()
    assert 43 <= len(verificador) <= 128
    esperado = base64.urlsafe_b64encode(hashlib.sha256(verificador.encode()).digest())
    assert desafio == esperado.rstrip(b"=").decode()
    url = urlsplit(spotify.url_de_login(CLIENT_ID, desafio, "estado-1"))
    consulta = {k: v[0] for k, v in parse_qs(url.query).items()}
    assert url.netloc == "accounts.spotify.com"
    assert consulta["redirect_uri"] == "http://127.0.0.1:8765/callback"
    assert consulta["code_challenge_method"] == "S256"
    assert consulta["code_challenge"] == desafio
    assert consulta["state"] == "estado-1"
    assert "client_secret" not in consulta
    assert "user-modify-playback-state" in consulta["scope"]


# ------------------------------------------------------------------ retorno do login
def _abrir_navegador(porta: int, consulta: str, caminho: str = "/callback") -> Any:
    def abrir() -> bool:
        def ir() -> None:
            for alvo in ("/favicon.ico", caminho):
                try:
                    urllib.request.urlopen(f"http://127.0.0.1:{porta}{alvo}?{consulta}", timeout=5)  # noqa: S310
                except Exception:  # noqa: BLE001,S110 - 404 do favicon e esperado
                    pass

        threading.Thread(target=ir, daemon=True).start()
        return True

    return abrir


def test_retorno_devolve_o_codigo() -> None:
    porta = _porta_livre()
    codigo = spotify.esperar_retorno(
        "abc", _abrir_navegador(porta, "code=COD123&state=abc"), espera_s=5, porta=porta
    )
    assert codigo == "COD123"


@pytest.mark.parametrize(
    ("consulta", "mensagem"),
    [
        ("code=COD&state=outro", spotify.MSG_STATE),
        ("error=access_denied&state=abc", spotify.MSG_NEGADO),
    ],
)
def test_retorno_recusa_state_errado_e_acesso_negado(consulta: str, mensagem: str) -> None:
    porta = _porta_livre()
    with pytest.raises(ErroSpotify, match=mensagem[:20]):
        spotify.esperar_retorno("abc", _abrir_navegador(porta, consulta), espera_s=5, porta=porta)


def test_retorno_tempo_esgotado_e_navegador_que_nao_abre() -> None:
    porta = _porta_livre()
    with pytest.raises(ErroSpotify, match="não voltou a tempo"):
        spotify.esperar_retorno("abc", lambda: True, espera_s=0.6, porta=porta)
    with pytest.raises(ErroSpotify, match="navegador"):
        spotify.esperar_retorno("abc", lambda: False, espera_s=0.6, porta=porta)


def test_retorno_com_porta_ocupada() -> None:
    with socket.socket() as ocupada:
        ocupada.bind(("127.0.0.1", 0))
        ocupada.listen()
        porta = ocupada.getsockname()[1]
        with pytest.raises(ErroSpotify, match="porta 8765"):
            spotify.esperar_retorno("abc", lambda: True, espera_s=0.5, porta=porta)


def test_retorno_so_escuta_no_proprio_computador() -> None:
    porta = _porta_livre()
    vistos: list[str] = []
    original = spotify.http.server.HTTPServer.__init__

    def espiar(self: Any, endereco: Any, *args: Any, **kwargs: Any) -> None:
        vistos.append(endereco[0])
        original(self, endereco, *args, **kwargs)

    spotify.http.server.HTTPServer.__init__ = espiar  # type: ignore[method-assign]
    try:
        with pytest.raises(ErroSpotify):
            spotify.esperar_retorno("abc", lambda: True, espera_s=0.3, porta=porta)
    finally:
        spotify.http.server.HTTPServer.__init__ = original  # type: ignore[method-assign]
    assert vistos == ["127.0.0.1"]


# ------------------------------------------------------------------ conectar
def test_conectar_completo_salva_o_refresh(monkeypatch: pytest.MonkeyPatch) -> None:
    falso = _Spotify()
    salvos: list[Any] = []
    abertos: list[str] = []

    def esperar(state: str, abrir: Any, espera_s: float, porta: int) -> str:
        assert abrir()
        return "COD"

    monkeypatch.setattr(spotify, "esperar_retorno", esperar)
    ok, msg = spotify.conectar(
        CLIENT_ID,
        lambda url: abertos.append(url) or True,
        transporte=httpx.MockTransport(falso),
        salvar=lambda c, r: salvos.append((c, r)) or True,
    )
    assert ok and msg == spotify.MSG_CONECTADO
    assert salvos == [(CLIENT_ID, REFRESH)]
    assert abertos and abertos[0].startswith(spotify.URL_LOGIN)
    corpo = parse_qs(falso.pedidos[0].content.decode())
    assert corpo["grant_type"] == ["authorization_code"] and corpo["code"] == ["COD"]
    assert len(corpo["code_verifier"][0]) >= 43
    assert "client_secret" not in corpo


def test_conectar_recusa_client_id_e_token_recusado(monkeypatch: pytest.MonkeyPatch) -> None:
    assert spotify.conectar("errado", lambda u: True) == (False, spotify.MSG_CLIENT_ID)
    falso = _Spotify()
    falso.token_status = 400
    monkeypatch.setattr(spotify, "esperar_retorno", lambda *a, **k: "COD")
    ok, msg = spotify.conectar(
        CLIENT_ID, lambda u: True, transporte=httpx.MockTransport(falso), salvar=lambda c, r: True
    )
    assert not ok and msg == spotify.MSG_TOKEN


# ------------------------------------------------------------------ cliente
def test_cliente_renova_uma_vez_e_guarda_na_memoria() -> None:
    falso = _Spotify()
    relogio = [0.0]
    cliente = _cliente(falso, relogio=lambda: relogio[0])
    cliente.chamar("GET", "/me/player")
    cliente.chamar("GET", "/me/player")
    tokens = [p for p in falso.pedidos if p.url.host == "accounts.spotify.com"]
    assert len(tokens) == 1
    assert falso.pedidos[1].headers["Authorization"] == "Bearer token-de-acesso-123"
    relogio[0] = 4000.0  # passou de 1 hora: renova
    cliente.chamar("GET", "/me/player")
    assert len([p for p in falso.pedidos if p.url.host == "accounts.spotify.com"]) == 2


def test_cliente_guarda_refresh_novo() -> None:
    falso = _Spotify()
    falso.novo_refresh = "AQD-refresh-novo-987654321"
    salvos: list[Any] = []
    _cliente(falso, salvos).chamar("GET", "/me/player")
    assert salvos == [(CLIENT_ID, "AQD-refresh-novo-987654321")]


def test_cliente_401_renova_e_repete() -> None:
    falso = _Spotify()
    falso.quando("GET", "/me/player", httpx.Response(401), httpx.Response(200, json={"a": 1}))
    status, dados = _cliente(falso).chamar("GET", "/me/player")
    assert (status, dados) == (200, {"a": 1})


@pytest.mark.parametrize(
    ("resposta", "mensagem"),
    [
        (httpx.Response(403, json={"error": {"reason": "PREMIUM_REQUIRED"}}), "Premium"),
        (httpx.Response(429), "esperar"),
    ],
)
def test_cliente_traduz_erros(resposta: httpx.Response, mensagem: str) -> None:
    falso = _Spotify()
    falso.quando("GET", "/me/player", resposta)
    with pytest.raises(ErroSpotify, match=mensagem):
        _cliente(falso).chamar("GET", "/me/player")


def test_cliente_desconectado_e_acesso_revogado() -> None:
    falso = _Spotify()
    with pytest.raises(ErroSpotify, match="não está conectado"):
        _cliente(falso, credenciais=lambda: Credenciais()).chamar("GET", "/me/player")
    falso.token_status = 400
    with pytest.raises(ErroSpotify, match="Conecte de novo"):
        _cliente(falso).chamar("GET", "/me/player")


def test_cliente_sem_internet_nao_trava() -> None:
    def cair(pedido: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("sem rede", request=pedido)

    cliente = ClienteSpotify(
        credenciais=lambda: Credenciais(CLIENT_ID, REFRESH),
        transporte=httpx.MockTransport(cair),
    )
    with pytest.raises(ErroSpotify):
        cliente.chamar("GET", "/me/player")


# ------------------------------------------------------------------ ferramentas
def _ferramentas(falso: _Spotify, **kw: Any) -> SpotifyTools:
    return SpotifyTools(
        cliente=_cliente(
            falso,
            credenciais=kw.pop("credenciais", None) or (lambda: Credenciais(CLIENT_ID, REFRESH)),
        ),
        dormir=lambda s: None,
        **kw,
    )


def _busca(tipo: str, itens: list[dict[str, Any]]) -> httpx.Response:
    return httpx.Response(200, json={tipo + "s": {"items": itens}})


MUSICA = {
    "name": "Tempo Perdido",
    "uri": "spotify:track:1",
    "artists": [{"name": "Legião Urbana"}],
}


def test_tocar_musica_pelo_nome() -> None:
    falso = _Spotify()
    falso.quando("GET", "/search", _busca("track", [MUSICA]))
    resposta = _ferramentas(falso).spotify_play("tempo perdido", "música")
    assert resposta == "Pronto: tocando Tempo Perdido, de Legião Urbana no Spotify."
    busca = next(p for p in falso.pedidos if p.url.path.endswith("/search"))
    assert busca.url.params["q"] == "tempo perdido" and busca.url.params["type"] == "track"
    play = next(p for p in falso.pedidos if p.url.path.endswith("/me/player/play"))
    assert json.loads(play.content) == {"uris": ["spotify:track:1"]}


def test_tocar_artista_usa_context_uri() -> None:
    falso = _Spotify()
    falso.quando(
        "GET", "/search", _busca("artist", [{"name": "Legião", "uri": "spotify:artist:9"}])
    )
    assert "tocando Legião" in _ferramentas(falso).spotify_play("legiao", "artista")
    play = next(p for p in falso.pedidos if p.url.path.endswith("/me/player/play"))
    assert json.loads(play.content) == {"context_uri": "spotify:artist:9"}


def test_sem_aparelho_ativo_escolhe_um_e_toca_nele() -> None:
    falso = _Spotify()
    falso.quando("GET", "/search", _busca("track", [MUSICA]))
    falso.quando("PUT", "/me/player/play", httpx.Response(404), httpx.Response(204))
    falso.quando(
        "GET",
        "/me/player/devices",
        httpx.Response(
            200,
            json={
                "devices": [{"id": "cel", "type": "Smartphone"}, {"id": "pc", "type": "Computer"}]
            },
        ),
    )
    assert "tocando" in _ferramentas(falso).spotify_play("tempo perdido")
    ultimo = [p for p in falso.pedidos if p.url.path.endswith("/me/player/play")][-1]
    assert ultimo.url.params["device_id"] == "pc"


def test_nenhum_aparelho_abre_o_app_e_avisa_se_nao_aparecer() -> None:
    falso = _Spotify()
    falso.quando("GET", "/search", _busca("track", [MUSICA]))
    falso.quando("PUT", "/me/player/play", httpx.Response(404))
    falso.quando("GET", "/me/player/devices", httpx.Response(200, json={"devices": []}))
    abriu: list[bool] = []
    ferramentas = _ferramentas(falso, abrir_app=lambda: abriu.append(True) or True)
    assert ferramentas.spotify_play("tempo perdido") == spotify.MSG_SEM_APARELHO
    assert abriu == [True]


def test_tocar_entradas_invalidas_e_nada_encontrado() -> None:
    falso = _Spotify()
    ferramentas = _ferramentas(falso)
    assert ferramentas.spotify_play("", "musica").startswith("ERRO")
    assert ferramentas.spotify_play("x" * 200).startswith("ERRO")
    assert ferramentas.spotify_play("rock", "podcast").startswith("ERRO")
    falso.quando("GET", "/search", _busca("track", []))
    assert "Não achei" in ferramentas.spotify_play("musica que nao existe")


@pytest.mark.parametrize(
    ("acao", "metodo", "caminho", "frase"),
    [
        ("pausar", "PUT", "/me/player/pause", "pausei"),
        ("continuar", "PUT", "/me/player/play", "voltou a tocar"),
        ("próxima", "POST", "/me/player/next", "próxima"),
        ("anterior", "POST", "/me/player/previous", "voltei"),
        ("aleatorio ligar", "PUT", "/me/player/shuffle", "ligado"),
        ("aleatorio_desligar", "PUT", "/me/player/shuffle", "desligado"),
    ],
)
def test_controles(acao: str, metodo: str, caminho: str, frase: str) -> None:
    falso = _Spotify()
    resposta = _ferramentas(falso).spotify_control(acao)
    assert frase in resposta
    assert f"{metodo} {caminho}" in falso.caminhos()


def test_volume_e_acao_invalida() -> None:
    falso = _Spotify()
    ferramentas = _ferramentas(falso)
    assert ferramentas.spotify_control("volume", 30) == "Pronto: volume do Spotify em 30%."
    pedido = [p for p in falso.pedidos if p.url.path.endswith("/volume")][0]
    assert pedido.url.params["volume_percent"] == "30"
    assert ferramentas.spotify_control("volume", 150).startswith("ERRO")
    assert ferramentas.spotify_control("volume", True).startswith("ERRO")  # type: ignore[arg-type]
    assert ferramentas.spotify_control("explodir").startswith("ERRO")


def test_o_que_esta_tocando() -> None:
    falso = _Spotify()
    falso.quando(
        "GET",
        "/me/player/currently-playing",
        httpx.Response(200, json={"is_playing": True, "item": MUSICA}),
    )
    assert (
        _ferramentas(falso).spotify_now_playing()
        == "Tocando agora: Tempo Perdido, de Legião Urbana."
    )
    falso2 = _Spotify()
    falso2.quando("GET", "/me/player/currently-playing", httpx.Response(204))
    assert _ferramentas(falso2).spotify_now_playing() == "Nada tocando no Spotify agora."


def test_fila() -> None:
    falso = _Spotify()
    falso.quando("GET", "/search", _busca("track", [MUSICA]))
    assert "depois desta" in _ferramentas(falso).spotify_add_to_queue("tempo perdido")
    fila = [p for p in falso.pedidos if p.url.path.endswith("/queue")][0]
    assert fila.url.params["uri"] == "spotify:track:1"


def test_sem_conexao_cada_ferramenta_explica() -> None:
    falso = _Spotify()
    ferramentas = _ferramentas(falso, credenciais=lambda: Credenciais())
    for resposta in (
        ferramentas.spotify_play("rock"),
        ferramentas.spotify_control("pausar"),
        ferramentas.spotify_now_playing(),
        ferramentas.spotify_add_to_queue("rock"),
    ):
        assert "não está conectado" in resposta and "control_media" in resposta
    assert falso.pedidos == []  # nem tentou falar com o Spotify


# ------------------------------------------------------------------ guardado no .env do usuario
def test_credenciais_salvas_no_env_do_usuario(pastas: Path) -> None:
    assert spotify.credenciais_salvas() == Credenciais()
    assert spotify.salvar_credenciais(CLIENT_ID, REFRESH)
    assert spotify.credenciais_salvas() == Credenciais(CLIENT_ID, REFRESH)
    assert armazenamento.ler_env_usuario()["SPOTIFY_REFRESH_TOKEN"] == REFRESH
    assert spotify.salvar_credenciais(CLIENT_ID, None)
    assert spotify.credenciais_salvas() == Credenciais(CLIENT_ID, "")


def test_ponte_da_engrenagem(pastas: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    api = ApiJs(
        carregar_settings=lambda: Settings.from_env(exigir_chave=False),
        abrir_url=lambda u: True,
        abrir_pasta=lambda p: True,
    )
    estado = api.estado_config()["spotify"]
    assert estado == {
        "conectado": False,
        "client_id": "",
        "endereco_retorno": "http://127.0.0.1:8765/callback",
    }
    assert api.spotify_conectar("nao-e-id") == {"ok": False, "mensagem": spotify.MSG_CLIENT_ID}

    def conectar_falso(cid: str, abrir: Any, **kw: Any) -> tuple[bool, str]:
        spotify.salvar_credenciais(cid, REFRESH)
        return True, spotify.MSG_CONECTADO

    monkeypatch.setattr(spotify, "conectar", conectar_falso)
    resposta = api.spotify_conectar(f"  {CLIENT_ID}  ")
    assert resposta["ok"] is True and resposta["spotify"]["conectado"] is True
    assert REFRESH not in json.dumps(api.estado_config())  # o token nunca vai para a pagina
    resposta = api.spotify_desconectar()
    assert resposta["ok"] is True and resposta["spotify"] == {**estado, "client_id": CLIENT_ID}
