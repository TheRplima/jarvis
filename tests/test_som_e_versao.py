"""Testes do agente B: volume/musica (teclas de midia) e aviso de versao nova.

Tudo roda sem Windows e sem internet: as teclas vao para um "enviador" falso e o GitHub e
um ``httpx.MockTransport``.
"""

from __future__ import annotations

import json
import math
import threading
import time
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import pytest

from jarvis import atualizacao, mudo
from jarvis.atualizacao import URL_API, URL_RELEASES, VersaoNova
from jarvis.config import Settings
from jarvis.os_integration import teclas_midia as tm
from jarvis.persona import build_system_prompt
from jarvis.tools import ToolRegistry, permissoes
from jarvis.tools.media_tools import (
    MSG_ACAO_MIDIA,
    MSG_ACAO_VOLUME,
    MSG_QUANTIDADE,
    MSG_QUANTIDADE_PASSO,
    ONLY_WINDOWS,
    MediaTools,
)
from jarvis.ui import preferencias
from jarvis.ui.api_config import MSG_DADOS, ApiJs, estado_config, ponte_js


# ================================================================== volume e musica
class Teclado:
    """Enviador falso: guarda (tecla, vezes)."""

    def __init__(self, atraso: float = 0.0) -> None:
        self.toques: list[tuple[int, int]] = []
        self.atraso = atraso
        self.trava = threading.Lock()

    def __call__(self, tecla: int, vezes: int) -> None:
        assert tecla in tm.TECLAS_PERMITIDAS
        assert 1 <= vezes <= tm.MAX_TOQUES
        if self.atraso:
            time.sleep(self.atraso)
        with self.trava:
            self.toques.append((tecla, vezes))


@pytest.fixture
def teclado() -> Teclado:
    return Teclado()


@pytest.fixture
def midia(teclado: Teclado) -> MediaTools:
    return MediaTools(enviar=teclado, windows=True)


@pytest.mark.parametrize(
    ("quantidade", "toques"),
    [(10, 5), (30, 15), (1, 1), (3, 2), (100, 50), (50, 25), (10.0, 5), (7.4, 4)],
)
def test_aumentar_toques_de_2_por_cento(
    midia: MediaTools, teclado: Teclado, quantidade: Any, toques: int
) -> None:
    resposta = midia.change_volume("aumentar", quantidade)
    assert teclado.toques == [(tm.VK_VOLUME_UP, toques)]
    assert resposta.startswith("Pronto") and f"{toques * 2}%" in resposta


def test_aumentar_sem_quantidade_e_um_pouco(midia: MediaTools, teclado: Teclado) -> None:
    midia.change_volume("aumentar")
    assert teclado.toques == [(tm.VK_VOLUME_UP, 5)]


def test_diminuir(midia: MediaTools, teclado: Teclado) -> None:
    assert "abaixei" in midia.change_volume("diminuir", 20)
    assert teclado.toques == [(tm.VK_VOLUME_DOWN, 10)]


@pytest.mark.parametrize(
    ("alvo", "esperado"),
    [
        (30, [(tm.VK_VOLUME_DOWN, 50), (tm.VK_VOLUME_UP, 15)]),
        (0, [(tm.VK_VOLUME_DOWN, 50)]),
        (1, [(tm.VK_VOLUME_DOWN, 50)]),  # 1% arredonda para 0 toques
        (100, [(tm.VK_VOLUME_DOWN, 50), (tm.VK_VOLUME_UP, 50)]),
        (31.0, [(tm.VK_VOLUME_DOWN, 50), (tm.VK_VOLUME_UP, 16)]),
    ],
)
def test_definir_zera_e_sobe(
    midia: MediaTools, teclado: Teclado, alvo: Any, esperado: list[tuple[int, int]]
) -> None:
    resposta = midia.change_volume("definir", alvo)
    assert teclado.toques == esperado
    assert "cerca de" in resposta


def test_mudo_e_do_som_do_pc_e_nao_mexe_no_microfone(midia: MediaTools, teclado: Teclado) -> None:
    mudo.definir(False)
    resposta = midia.change_volume("mudo", 999)  # quantidade ignorada no mudo
    assert teclado.toques == [(tm.VK_VOLUME_MUTE, 1)]
    assert "som do computador" in resposta
    assert mudo.definir(False) is False  # o mudo do MICROFONE continua desligado


@pytest.mark.parametrize(
    ("acao", "tecla"),
    [
        ("pausar_tocar", tm.VK_MEDIA_PLAY_PAUSE),
        ("Pausar tocar", tm.VK_MEDIA_PLAY_PAUSE),
        ("pausar-tocar", tm.VK_MEDIA_PLAY_PAUSE),
        ("pausar/tocar", tm.VK_MEDIA_PLAY_PAUSE),
        ("próxima", tm.VK_MEDIA_NEXT_TRACK),
        (" PROXIMA ", tm.VK_MEDIA_NEXT_TRACK),
        ("anterior", tm.VK_MEDIA_PREV_TRACK),
    ],
)
def test_control_media(midia: MediaTools, teclado: Teclado, acao: str, tecla: int) -> None:
    assert midia.control_media(acao).startswith("Pronto")
    assert teclado.toques == [(tecla, 1)]


@pytest.mark.parametrize("acao", ["Aumentar", " DIMINUIR ", "Mudo", "definir"])
def test_acoes_sem_acento_e_sem_caixa(midia: MediaTools, teclado: Teclado, acao: str) -> None:
    assert midia.change_volume(acao, 10).startswith("Pronto")
    assert teclado.toques


@pytest.mark.parametrize(
    "acao",
    [
        "",
        "   ",
        None,
        123,
        ["aumentar"],
        {"acao": "aumentar"},
        "aumentar; definir",
        "aumentar && rm -rf /",
        "maximo",
        "mudo do microfone",
        "microfone",
        "a" * 5000,
        "aumentar\x00",
        "aumentаr",  # "a" cirilico
    ],
)
def test_ataque_acao_de_volume_invalida(midia: MediaTools, teclado: Teclado, acao: Any) -> None:
    assert midia.change_volume(acao, 10) == MSG_ACAO_VOLUME
    assert teclado.toques == []


@pytest.mark.parametrize(
    "acao", ["", None, 7, "play", "stop", "desligar", "proxima; anterior", "x" * 999]
)
def test_ataque_acao_de_midia_invalida(midia: MediaTools, teclado: Teclado, acao: Any) -> None:
    assert midia.control_media(acao) == MSG_ACAO_MIDIA
    assert teclado.toques == []


@pytest.mark.parametrize(
    "quantidade",
    [0, -5, 101, 10**9, -(10**9), math.nan, math.inf, -math.inf, "30", True, False, None, [30]],
)
def test_ataque_quantidade_de_passo_invalida(
    midia: MediaTools, teclado: Teclado, quantidade: Any
) -> None:
    for acao in ("aumentar", "diminuir"):
        assert midia.change_volume(acao, quantidade) == MSG_QUANTIDADE_PASSO
    assert teclado.toques == []


@pytest.mark.parametrize(
    "alvo", [-1, 101, 1000, 1e308, math.nan, math.inf, "30", "trinta", True, None, -0.6]
)
def test_ataque_definir_fora_de_0_a_100(midia: MediaTools, teclado: Teclado, alvo: Any) -> None:
    assert midia.change_volume("definir", alvo) == MSG_QUANTIDADE
    assert teclado.toques == []


def test_fora_do_windows_nao_aperta_nada(teclado: Teclado) -> None:
    linux = MediaTools(enviar=teclado, windows=False)
    assert linux.change_volume("aumentar", 10) == ONLY_WINDOWS
    assert linux.control_media("proxima") == ONLY_WINDOWS
    assert teclado.toques == []


def test_definir_nao_se_mistura_com_outra_chamada() -> None:
    """Duas ordens ao mesmo tempo: o "zera e sobe" de uma fica junto (trava)."""
    teclado = Teclado(atraso=0.01)
    midia = MediaTools(enviar=teclado, windows=True)
    threads = [
        threading.Thread(target=midia.change_volume, args=("definir", 40)),
        threading.Thread(target=midia.change_volume, args=("definir", 60)),
        threading.Thread(target=midia.control_media, args=("proxima",)),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    toques = teclado.toques
    for i, (tecla, vezes) in enumerate(toques):
        if tecla == tm.VK_VOLUME_DOWN and vezes == 50:
            assert toques[i + 1][0] == tm.VK_VOLUME_UP  # logo depois de zerar, sobe


# ------------------------------------------------------------------ teclas_midia (ctypes)
@pytest.mark.parametrize("tecla", [0x5B, 0x0D, 0x2E, 0x12, -1, 0xAD + 0x100, 0])
def test_pressionar_recusa_tecla_fora_da_lista(tecla: int) -> None:
    with pytest.raises(ValueError):
        tm.pressionar(tecla, 1)


@pytest.mark.parametrize("vezes", [0, -1, tm.MAX_TOQUES + 1, 10**6, True, 1.0, "3", None])
def test_pressionar_recusa_quantidade_estranha(vezes: Any) -> None:
    with pytest.raises(ValueError):
        tm.pressionar(tm.VK_VOLUME_UP, vezes)


def test_pressionar_fora_do_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tm.sys, "platform", "linux")
    with pytest.raises(NotImplementedError):
        tm.pressionar(tm.VK_VOLUME_UP, 1)


def test_pressionar_no_windows_usa_keybd_event(monkeypatch: pytest.MonkeyPatch) -> None:
    import ctypes

    chamadas: list[tuple[int, int, int, int]] = []

    class _User32:
        def keybd_event(self, *args: int) -> None:
            chamadas.append(args)

    monkeypatch.setattr(tm.sys, "platform", "win32")
    monkeypatch.setattr(ctypes, "windll", type("W", (), {"user32": _User32()})(), raising=False)
    monkeypatch.setattr(tm.time, "sleep", lambda s: None)
    tm.pressionar(tm.VK_VOLUME_DOWN, 3)
    assert len(chamadas) == 6
    assert [c[0] for c in chamadas] == [tm.VK_VOLUME_DOWN] * 6
    assert [c[2] & 0x2 for c in chamadas] == [0, 2] * 3  # aperta e solta


# ------------------------------------------------------------------ registro e permissao
def _registro(tmp_path: Path, **perm: Any) -> ToolRegistry:
    return ToolRegistry(
        Settings(api_key="x", project_root=tmp_path),
        confirm=lambda t, m: False,
        permissoes_atuais=lambda: dict(perm),
    )


def test_ferramentas_exigem_dia_a_dia(tmp_path: Path) -> None:
    for nome in MediaTools.TOOL_NAMES:
        assert permissoes.EXIGENCIAS[nome] == ("dia_a_dia", True)
        assert nome in permissoes.NOMES_AMIGAVEIS
    registro = _registro(tmp_path)  # tudo desligado
    resposta = registro.get("change_volume")("aumentar", 10)  # type: ignore[misc]
    assert resposta == permissoes.mensagem_bloqueio("change_volume")
    assert "volume" in resposta
    resposta = registro.get("control_media")("proxima")  # type: ignore[misc]
    assert resposta == permissoes.mensagem_bloqueio("control_media")


def test_permissao_de_outra_chave_nao_libera(tmp_path: Path) -> None:
    registro = _registro(
        tmp_path, arquivos="ler_gravar_excluir", apps=True, internet=True, email=True, tela=True
    )
    resposta = registro.get("change_volume")("mudo")  # type: ignore[misc]
    assert "desligada nas permiss" in resposta


def test_com_dia_a_dia_roda_e_erro_vira_frase(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from jarvis.tools import media_tools

    def _quebra(tecla: int, vezes: int) -> None:
        raise OSError("SendInput falhou")

    monkeypatch.setattr(media_tools.teclas_midia, "pressionar", _quebra)
    monkeypatch.setattr(media_tools.sys, "platform", "win32")
    registro = _registro(tmp_path, dia_a_dia=True)
    resposta = registro.get("control_media")("pausar_tocar")  # type: ignore[misc]
    assert resposta.startswith("ERRO:") and "SendInput" not in resposta


def test_docstrings_deixam_claro_que_nao_e_o_microfone() -> None:
    doc = MediaTools.change_volume.__doc__ or ""
    assert "COMPUTADOR" in doc and "microfone" in doc.lower()
    texto = build_system_prompt({}, [])
    assert "change_volume" in texto and "control_media" in texto
    assert "nunca do microfone" in texto


# ================================================================== aviso de versao nova
@pytest.mark.parametrize(
    ("texto", "tupla"),
    [
        ("1.10.0", (1, 10, 0)),
        ("v1.9.0", (1, 9, 0)),
        ("V2.0", (2, 0, 0)),
        ("0.9.0", (0, 9, 0)),
        ("1.0.12", (1, 0, 12)),
    ],
)
def test_versao_tupla_ok(texto: str, tupla: tuple[int, int, int]) -> None:
    assert atualizacao.versao_tupla(texto) == tupla


@pytest.mark.parametrize(
    "texto",
    [
        "1",
        "1.0.0.0",
        "1.0.0-beta",
        "1.0.0-rc.1",
        "v1.0.0+build",
        " 1.0.0",
        "1.0.0\n",
        "1..0",
        ".1.0",
        "١.٠.٠",  # digitos arabes
        "１.０",  # digitos de largura total
        "1.0.<script>",
        "",
        "v",
        "9" * 40,
        "1234567.0.0",
        None,
        1.0,
        ["1.0.0"],
    ],
)
def test_versao_tupla_estranha_vira_none(texto: Any) -> None:
    assert atualizacao.versao_tupla(texto) is None


def test_comparacao_e_numerica() -> None:
    assert atualizacao.versao_tupla("1.10.0") > atualizacao.versao_tupla("1.9.0")  # type: ignore[operator]
    assert atualizacao.versao_tupla("1.0") == atualizacao.versao_tupla("1.0.0")
    assert atualizacao.texto_versao((1, 10, 0)) == "1.10"
    assert atualizacao.texto_versao((1, 10, 2)) == "1.10.2"


def _release(tag: str = "v1.0.0", **extra: Any) -> dict[str, Any]:
    return {
        "tag_name": tag,
        "html_url": f"https://github.com/mateusmirandaia/jarvis/releases/tag/{tag}",
        "draft": False,
        "prerelease": False,
        **extra,
    }


def test_interpretar_versao_nova() -> None:
    nova = atualizacao.interpretar(_release("v1.10.0"), atual="1.9.0")
    assert nova == VersaoNova(
        "1.10", "https://github.com/mateusmirandaia/jarvis/releases/tag/v1.10.0"
    )


@pytest.mark.parametrize(
    ("tag", "atual"), [("v0.9.0", "0.9.0"), ("v0.8.9", "0.9.0"), ("1.9.0", "1.10.0")]
)
def test_interpretar_mesma_ou_menor_nao_avisa(tag: str, atual: str) -> None:
    assert atualizacao.interpretar(_release(tag), atual=atual) is None


@pytest.mark.parametrize(
    "dados",
    [
        _release("v9.0.0", prerelease=True),
        _release("v9.0.0", draft=True),
        {"tag_name": "v9.0.0", "html_url": "https://github.com/mateusmirandaia/jarvis/releases"},
        _release("v9.0.0", prerelease="false"),
        _release("v9.0.0-beta"),
        _release("<img src=x onerror=alert(1)>"),
        _release("v9.0.0\u202e"),
        {"message": "API rate limit exceeded"},
        ["v9.0.0"],
        "v9.0.0",
        None,
        42,
    ],
)
def test_interpretar_ignora_pre_release_e_lixo(dados: Any) -> None:
    assert atualizacao.interpretar(dados, atual="0.9.0") is None


def test_interpretar_com_versao_instalada_estranha_nao_avisa() -> None:
    assert atualizacao.interpretar(_release("v9.0.0"), atual="dev") is None


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.com/mateusmirandaia/jarvis/releases",
        "https://github.com.evil.com/mateusmirandaia/jarvis/releases",
        "https://evil.com@github.com/mateusmirandaia/jarvis/releases",
        "https://github.com@evil.com/mateusmirandaia/jarvis/releases",
        "https://github.com:444/mateusmirandaia/jarvis/releases",
        "http://github.com/mateusmirandaia/jarvis/releases",
        "javascript:alert(1)",
        "file:///C:/Windows/System32/cmd.exe",
        "https://github.com/outro/jarvis/releases/tag/v9.0.0",
        "https://github.com/mateusmirandaia/jarvis-falso/releases/tag/v9.0.0",
        "https://github.com/mateusmirandaia/jarvis/releases/download/v9.0.0/JarvisSetup.exe",
        "https://github.com/mateusmirandaia/jarvis/releases/tag/../../../evil",
        "https://github.com/mateusmirandaia/jarvis/releases/tag/v9?x=1",
        "https://github.com/mateusmirandaia/jarvis/releases/tag/v9#x",
        "https://github.com/mateusmirandaia/jarvis/releases/tag/v9 x",
        "https://github.com/mateusmirandaia/jarvis/releases/tag/v9\\..\\x",
        "https://github.com/mateusmirandaia/jarvis/releases/tag/v9\n",
        "https://gіthub.com/mateusmirandaia/jarvis/releases",  # i cirilico
        "https://GITHUB.com/mateusmirandaia/jarvis/releases",
        "https://github.com//mateusmirandaia/jarvis/releases",
        "https://github.com/mateusmirandaia/jarvis/releases/tag/" + "a" * 300,
        "https://github.com/mateusmirandaia/jarvis/archive/refs/tags/v9.zip",
        "",
        None,
        123,
    ],
)
def test_url_fora_do_repo_e_recusada(url: Any) -> None:
    assert atualizacao.url_release_segura(url) is False
    dados = _release("v9.0.0")
    dados["html_url"] = url
    nova = atualizacao.interpretar(dados, atual="0.9.0")
    assert nova is not None and nova.url == URL_RELEASES  # usa a pagina fixa


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com/mateusmirandaia/jarvis/releases",
        "https://github.com/mateusmirandaia/jarvis/releases/",
        "https://github.com/mateusmirandaia/jarvis/releases/latest",
        "https://github.com/mateusmirandaia/jarvis/releases/tag/v1.0.0",
    ],
)
def test_url_da_release_aceita(url: str) -> None:
    assert atualizacao.url_release_segura(url) is True


# ------------------------------------------------------------------ rede (MockTransport)
class GitHubFalso:
    """GitHub falso: conta as requisicoes e responde o que o teste mandar."""

    def __init__(self, resposta: Any) -> None:
        self.resposta = resposta
        self.pedidos: list[httpx.Request] = []

    def __call__(self, requisicao: httpx.Request) -> httpx.Response:
        self.pedidos.append(requisicao)
        if callable(self.resposta):
            return self.resposta(requisicao)
        return self.resposta

    @property
    def transporte(self) -> httpx.MockTransport:
        return httpx.MockTransport(self)


def test_buscar_ok_e_requisicao_limpa() -> None:
    gh = GitHubFalso(httpx.Response(200, json=_release("v1.0.0")))
    nova = atualizacao.buscar(gh.transporte, atual="0.9.0")
    assert nova == VersaoNova(
        "1.0", "https://github.com/mateusmirandaia/jarvis/releases/tag/v1.0.0"
    )
    (pedido,) = gh.pedidos
    assert pedido.method == "GET" and str(pedido.url) == URL_API
    assert pedido.headers["user-agent"].startswith("Jarvis/")
    assert "authorization" not in pedido.headers
    assert "cookie" not in pedido.headers
    assert pedido.content == b""


def _gigante(requisicao: httpx.Request) -> httpx.Response:
    def pedacos() -> Any:
        bloco = b" " * 65536
        for _ in range(1000):  # 64 MB se ninguem parar
            yield bloco

    return httpx.Response(200, content=pedacos())


@pytest.mark.parametrize(
    "resposta",
    [
        httpx.Response(404, json={"message": "Not Found"}),
        httpx.Response(403, json={"message": "API rate limit exceeded"}),
        httpx.Response(500, text="erro"),
        httpx.Response(301, headers={"location": "https://evil.com/x"}),
        httpx.Response(200, text="isto nao e json"),
        httpx.Response(200, content=b"\xff\xfe\x00lixo"),
        httpx.Response(200, json=["v9.0.0"]),
        httpx.Response(200, json=None),
        httpx.Response(200, text="[" * 100000 + "]" * 100000),
        httpx.Response(200, text='{"tag_name": "v' + "9" * 5000 + '.0"}'),
        httpx.Response(
            200,
            content=b"{" + b" " * (atualizacao.MAX_BYTES + 10) + b"}",
        ),
        httpx.Response(200, headers={"content-length": str(10**12)}, content=b"{}"),
        _gigante,
    ],
)
def test_buscar_resposta_ruim_e_silencio(resposta: Any) -> None:
    gh = GitHubFalso(resposta)
    assert atualizacao.buscar(gh.transporte, atual="0.9.0") is None
    assert len(gh.pedidos) == 1  # redirecionamento nao e seguido


@pytest.mark.parametrize(
    "erro",
    [httpx.ReadTimeout, httpx.ConnectTimeout, httpx.ConnectError, httpx.RemoteProtocolError],
)
def test_buscar_sem_internet_ou_timeout_e_silencio(erro: type[Exception]) -> None:
    def falha(requisicao: httpx.Request) -> httpx.Response:
        raise erro("falhou", request=requisicao)  # type: ignore[call-arg]

    assert atualizacao.buscar(httpx.MockTransport(falha), atual="0.9.0") is None


def test_buscar_erro_qualquer_e_silencio() -> None:
    def falha(requisicao: httpx.Request) -> httpx.Response:
        raise RuntimeError("inesperado")

    assert atualizacao.buscar(httpx.MockTransport(falha), atual="0.9.0") is None


def test_timeout_e_curto() -> None:
    assert atualizacao.TIMEOUT.connect is not None and atualizacao.TIMEOUT.connect <= 5
    assert atualizacao.TIMEOUT.read is not None and atualizacao.TIMEOUT.read <= 10


def test_testes_nunca_usam_internet_de_verdade() -> None:
    # O conftest troca o transporte padrao por um que recusa tudo.
    assert atualizacao.buscar(None, atual="0.0.1") is None


# ------------------------------------------------------------------ 1x por dia e preferencia
@pytest.fixture
def pref(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    caminho = tmp_path / "preferencias.json"
    monkeypatch.setattr(preferencias, "caminho_preferencias", lambda: caminho)
    return caminho


def test_padrao_ligado_e_so_false_desliga(pref: Path) -> None:
    assert atualizacao.ativo() is True
    assert atualizacao.ativo({"verificar_versao": "nao"}) is True
    assert atualizacao.ativo({"verificar_versao": 0}) is True
    assert atualizacao.ativo({"verificar_versao": False}) is False
    for valor in ("false", 0, None, [], {"x": 1}):
        assert atualizacao.definir_ativo(valor) is False
    assert atualizacao.definir_ativo(False) is True
    assert atualizacao.ativo() is False
    assert json.loads(pref.read_text(encoding="utf-8"))["verificar_versao"] is False


def test_no_maximo_uma_vez_por_dia(pref: Path) -> None:
    gh = GitHubFalso(httpx.Response(200, json=_release("v1.0.0")))
    hoje = date(2026, 12, 15)
    primeira = atualizacao.verificar_se_preciso(transport=gh.transporte, hoje=hoje, atual="0.9.0")
    assert primeira is not None and primeira.versao == "1.0"
    for _ in range(5):
        assert (
            atualizacao.verificar_se_preciso(transport=gh.transporte, hoje=hoje, atual="0.9.0")
            is None
        )
    assert len(gh.pedidos) == 1
    amanha = date(2026, 12, 16)
    assert atualizacao.verificar_se_preciso(transport=gh.transporte, hoje=amanha, atual="0.9.0")
    assert len(gh.pedidos) == 2
    assert preferencias.carregar()["versao_verificada_em"] == "2026-12-16"


def test_sem_internet_tambem_conta_como_tentativa_do_dia(pref: Path) -> None:
    def falha(requisicao: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("offline", request=requisicao)

    gh = GitHubFalso(falha)
    hoje = date(2026, 12, 15)
    for _ in range(3):
        assert atualizacao.verificar_se_preciso(transport=gh.transporte, hoje=hoje) is None
    assert len(gh.pedidos) == 1


def test_desligado_nao_consulta(pref: Path) -> None:
    assert atualizacao.definir_ativo(False)
    gh = GitHubFalso(httpx.Response(200, json=_release("v9.0.0")))
    assert atualizacao.verificar_se_preciso(transport=gh.transporte, hoje=date(2026, 1, 1)) is None
    assert gh.pedidos == []


def test_preferencias_corrompidas_nao_quebram(pref: Path) -> None:
    pref.write_text("{ isto nao e json", encoding="utf-8")
    gh = GitHubFalso(httpx.Response(200, json=_release("v9.0.0")))
    nova = atualizacao.verificar_se_preciso(
        transport=gh.transporte, hoje=date(2026, 1, 1), atual="0.9.0"
    )
    assert nova is not None


def test_sem_gravar_a_data_nao_consulta(pref: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(preferencias, "atualizar", lambda *a, **k: False)
    gh = GitHubFalso(httpx.Response(200, json=_release("v9.0.0")))
    assert atualizacao.verificar_se_preciso(transport=gh.transporte, hoje=date(2026, 1, 1)) is None
    assert gh.pedidos == []


def test_segundo_plano_chama_avisar_e_engole_erro(pref: Path) -> None:
    gh = GitHubFalso(httpx.Response(200, json=_release("v99.0.0")))
    recebidos: list[VersaoNova] = []
    atualizacao.iniciar_em_segundo_plano(recebidos.append, transport=gh.transporte).join(5)
    assert [r.versao for r in recebidos] == ["99.0"]

    def explode(nova: VersaoNova) -> None:
        raise RuntimeError("janela fechando")

    preferencias.atualizar({"versao_verificada_em": None})
    t = atualizacao.iniciar_em_segundo_plano(explode, transport=gh.transporte)
    t.join(5)
    assert not t.is_alive()


# ------------------------------------------------------------------ ponte JS (api_config)
def _api(transporte: httpx.BaseTransport | None = None) -> tuple[ApiJs, list[str]]:
    abertos: list[str] = []
    api = ApiJs(
        carregar_settings=lambda: Settings(api_key="", project_root=Path(".")),
        transporte_http=transporte,
        abrir_url=lambda url: abertos.append(url) or True,
    )
    return api, abertos


def _esperar_versao(api: ApiJs, avisos: list[str]) -> None:
    fim = time.monotonic() + 5
    while not avisos and time.monotonic() < fim:
        time.sleep(0.01)


def test_ponte_avisa_so_a_versao_e_abre_o_link_guardado(pref: Path) -> None:
    gh = GitHubFalso(httpx.Response(200, json=_release("v99.1.0")))
    api, abertos = _api(gh.transporte)
    assert api.abrir_novidades() is False  # sem versao nova: nao abre nada
    avisos: list[str] = []
    api._verificar_versao(avisos.append)
    _esperar_versao(api, avisos)
    assert avisos == ["99.1"]
    assert api.abrir_novidades() is True
    assert abertos == ["https://github.com/mateusmirandaia/jarvis/releases/tag/v99.1.0"]
    # pagina recarregou: avisa de novo sem consultar o GitHub outra vez
    api._verificar_versao(avisos.append)
    assert avisos == ["99.1", "99.1"] and len(gh.pedidos) == 1


def test_ponte_recusa_link_adulterado(pref: Path) -> None:
    api, abertos = _api()
    api._versao_nova = VersaoNova("9.0", "https://evil.com/JarvisSetup.exe")
    assert api.abrir_novidades() is False
    assert abertos == []


def test_ponte_abrir_novidades_nao_aceita_url_da_pagina(pref: Path) -> None:
    api, abertos = _api()
    api._versao_nova = VersaoNova("9.0", URL_RELEASES)
    ponte = ponte_js(api)
    assert ponte.abrir_novidades("https://evil.com") is False  # type: ignore[attr-defined]
    assert ponte.abrir_novidades() is True  # type: ignore[attr-defined]
    assert abertos == [URL_RELEASES]


@pytest.mark.parametrize("valor", ["true", 1, 0, None, [], {"ligado": True}, "false"])
def test_ponte_aviso_versao_valida(pref: Path, valor: Any) -> None:
    api, _ = _api()
    assert api.aviso_versao(valor) == {"ok": False, "mensagem": MSG_DADOS}
    assert "verificar_versao" not in preferencias.carregar()


def test_ponte_aviso_versao_salva_e_aparece_no_estado(pref: Path) -> None:
    api, _ = _api()
    settings = Settings(api_key="", project_root=Path("."))
    assert estado_config(settings)["aviso_versao"] is True
    assert api.aviso_versao(False)["ok"] is True
    assert estado_config(settings)["aviso_versao"] is False
    assert api.aviso_versao(True) == {"ok": True, "mensagem": "", "ativo": True}
    assert estado_config(settings)["aviso_versao"] is True


def test_ponte_desligado_nao_consulta(pref: Path) -> None:
    gh = GitHubFalso(httpx.Response(200, json=_release("v99.0.0")))
    api, _ = _api(gh.transporte)
    api.aviso_versao(False)
    avisos: list[str] = []
    api._verificar_versao(avisos.append)
    time.sleep(0.2)
    assert avisos == [] and gh.pedidos == []


def test_metodos_privados_nao_vao_para_a_ponte() -> None:
    api, _ = _api()
    ponte = ponte_js(api)
    assert not hasattr(ponte, "_verificar_versao")
    assert not hasattr(ponte, "_versao_nova")


# ------------------------------------------------------------------ janela (OrbWindow)
def test_janela_so_repassa_versao_valida(monkeypatch: pytest.MonkeyPatch, pref: Path) -> None:
    import sys
    import types

    enviados: list[str] = []

    class _Eventos:
        def __init__(self) -> None:
            self.handlers: list[Any] = []

        def __iadd__(self, f: Any) -> _Eventos:
            self.handlers.append(f)
            return self

    janela = types.SimpleNamespace(
        events=types.SimpleNamespace(loaded=_Eventos()), evaluate_js=enviados.append
    )
    falso = types.SimpleNamespace(create_window=lambda *a, **k: janela, start=lambda *a, **k: None)
    monkeypatch.setitem(sys.modules, "webview", falso)
    from jarvis.ui.orb_window import OrbWindow

    orb = OrbWindow()
    for ruim in ("1.0</script>", "9.9.9-beta", "", "javascript:x", 5, None):
        orb.on_versao_nova(ruim)  # type: ignore[arg-type]
    orb.on_versao_nova("1.10")
    for h in janela.events.loaded.handlers:
        h()  # carrega (e tenta a verificacao: sem internet nos testes, silencio)
    fim = time.monotonic() + 3
    while time.monotonic() < fim and not any("avisoVersao" in c for c in enviados):
        time.sleep(0.01)
    avisos = [c for c in enviados if "avisoVersao" in c]
    assert avisos == ['window.jarvis.avisoVersao("1.10")']


def test_orb_html_tem_o_aviso_e_nao_manda_url() -> None:
    from jarvis.ui.orb_window import ORB_HTML

    pagina = ORB_HTML.read_text(encoding="utf-8")
    assert 'id="aviso-versao"' in pagina and "agora não" in pagina and "ver novidades" in pagina
    assert 'api("abrir_novidades")' in pagina  # sem argumento: a pagina nunca manda URL
    assert 'id="cfg-aviso-versao"' in pagina
    assert "avisoVersao(versao)" in pagina
    assert "Saiu o Jarvis" in pagina
    assert "innerHTML" not in pagina.split("function mostrarAvisoVersao", 1)[1][:600]
