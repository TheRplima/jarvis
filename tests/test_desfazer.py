"""Testes do "desfaz isso": pilha (desfazer.py), ferramenta e as acoes que se registram."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from jarvis import casa
from jarvis.anotacoes import Anotacoes
from jarvis.config import Settings
from jarvis.desfazer import MAX_ITENS, VALIDADE_S, PilhaDesfazer, pilha_padrao
from jarvis.lembretes import Agenda
from jarvis.os_integration import teclas_midia
from jarvis.tools import ToolRegistry
from jarvis.tools.casa_tools import CasaTools
from jarvis.tools.desfazer_tools import MSG_VAZIA, DesfazerTools
from jarvis.tools.file_tools import FileTools
from jarvis.tools.lembrete_tools import LembreteTools
from jarvis.tools.media_tools import MediaTools
from jarvis.tools.security import PathGuard

BASE = 1_800_000_000.0


class Relogio:
    def __init__(self, t: float = BASE) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t


def _liberado(_nome: str, _args: Any) -> None:
    return None


@pytest.fixture
def relogio() -> Relogio:
    return Relogio()


@pytest.fixture
def pilha(relogio: Relogio) -> PilhaDesfazer:
    return PilhaDesfazer(relogio=relogio)


@pytest.fixture
def ferramenta(pilha: PilhaDesfazer) -> DesfazerTools:
    return DesfazerTools(_liberado, pilha)


# ------------------------------------------------------------------ pilha
def test_pilha_vazia(ferramenta: DesfazerTools) -> None:
    assert ferramenta.desfazer() == MSG_VAZIA
    assert ferramenta.desfazer(listar=True) == MSG_VAZIA


def test_desfaz_a_mais_nova_e_tira_da_pilha(
    pilha: PilhaDesfazer, ferramenta: DesfazerTools
) -> None:
    feitos: list[str] = []
    pilha.registrar("a", "x", {}, lambda: feitos.append("a") or "voltou a")
    pilha.registrar("b", "x", {}, lambda: feitos.append("b") or "voltou b")
    assert "1) b; 2) a" in ferramenta.desfazer(listar=True)
    assert feitos == []
    assert ferramenta.desfazer() == "Desfazendo 'b': voltou b"
    assert ferramenta.desfazer() == "Desfazendo 'a': voltou a"
    assert ferramenta.desfazer() == MSG_VAZIA
    assert feitos == ["b", "a"]


def test_guarda_no_maximo_os_ultimos(pilha: PilhaDesfazer) -> None:
    for i in range(MAX_ITENS + 5):
        pilha.registrar(str(i), "x", {}, lambda: "")
    itens = pilha.listar()
    assert len(itens) == MAX_ITENS
    assert itens[0].descricao == str(MAX_ITENS + 4)


def test_vence_depois_da_validade(pilha: PilhaDesfazer, relogio: Relogio) -> None:
    pilha.registrar("velha", "x", {}, lambda: "")
    relogio.t += VALIDADE_S + 1
    pilha.registrar("nova", "x", {}, lambda: "")
    assert [x.descricao for x in pilha.listar()] == ["nova"]


def test_acao_de_volta_nao_entra_na_pilha(pilha: PilhaDesfazer, ferramenta: DesfazerTools) -> None:
    def voltar() -> str:
        # uma ferramenta chamada durante o desfazer tenta registrar: nao pode entrar
        pilha.registrar("refazer", "x", {}, lambda: "")
        return "ok"

    pilha.registrar("ida", "x", {}, voltar)
    ferramenta.desfazer()
    assert pilha.listar() == []


def test_recusa_mantem_na_pilha(pilha: PilhaDesfazer) -> None:
    feitos: list[str] = []
    pilha.registrar(
        "ligou", "casa_controlar", {"acao": "desligar"}, lambda: feitos.append("x") or ""
    )
    tools = DesfazerTools(lambda nome, args: f"bloqueado {nome} {args['acao']}", pilha)
    assert tools.desfazer() == "Não desfiz 'ligou': bloqueado casa_controlar desligar"
    assert feitos == []
    assert len(pilha.listar()) == 1


def test_registrar_nunca_levanta(pilha: PilhaDesfazer) -> None:
    pilha.registrar("x", "x", None, lambda: "")  # type: ignore[arg-type]
    assert pilha.listar() == []


def test_pilha_padrao_e_uma_so() -> None:
    assert pilha_padrao() is pilha_padrao()


# ------------------------------------------------------------------ volume e musica
class Teclado:
    def __init__(self) -> None:
        self.toques: list[tuple[int, int]] = []

    def __call__(self, tecla: int, vezes: int) -> None:
        self.toques.append((tecla, vezes))


def test_volume_aumentar_desfaz_diminuindo(pilha: PilhaDesfazer, ferramenta: DesfazerTools) -> None:
    teclado = Teclado()
    media = MediaTools(enviar=teclado, windows=True, desfazer=pilha)
    media.change_volume("aumentar", 20)
    assert "Desfazendo" in ferramenta.desfazer()
    assert teclado.toques == [
        (teclas_midia.VK_VOLUME_UP, 10),
        (teclas_midia.VK_VOLUME_DOWN, 10),
    ]
    assert pilha.listar() == []


def test_volume_definir_nao_tem_volta(pilha: PilhaDesfazer) -> None:
    media = MediaTools(enviar=Teclado(), windows=True, desfazer=pilha)
    media.change_volume("definir", 30)
    assert pilha.listar() == []


def test_mudo_e_pausa_desfazem_apertando_de_novo(
    pilha: PilhaDesfazer, ferramenta: DesfazerTools
) -> None:
    teclado = Teclado()
    media = MediaTools(enviar=teclado, windows=True, desfazer=pilha)
    media.change_volume("mudo")
    media.control_media("pausar_tocar")
    media.control_media("proxima")  # proxima faixa nao tem volta garantida
    ferramenta.desfazer()
    ferramenta.desfazer()
    assert teclado.toques[-2:] == [
        (teclas_midia.VK_MEDIA_PLAY_PAUSE, 1),
        (teclas_midia.VK_VOLUME_MUTE, 1),
    ]
    assert pilha.listar() == []


# ------------------------------------------------------------------ arquivos
def test_mover_desfaz_voltando_o_arquivo(
    guard: PathGuard, home: Path, pilha: PilhaDesfazer, ferramenta: DesfazerTools
) -> None:
    files = FileTools(guard=guard, confirm=lambda *_: False, desfazer=pilha)
    origem = home / "Desktop" / "nota.txt"
    origem.write_text("oi", encoding="utf-8")
    assert "Movido" in files.move_or_rename(str(origem), str(home / "Documents"))
    assert not origem.exists()
    resultado = ferramenta.desfazer()
    assert "Movido para" in resultado
    assert origem.read_text(encoding="utf-8") == "oi"
    assert not (home / "Documents" / "nota.txt").exists()


def test_mover_nao_desfaz_por_cima_de_arquivo_novo(
    guard: PathGuard, home: Path, pilha: PilhaDesfazer, ferramenta: DesfazerTools
) -> None:
    files = FileTools(guard=guard, confirm=lambda *_: False, desfazer=pilha)
    origem = home / "Desktop" / "a.txt"
    origem.write_text("velho", encoding="utf-8")
    files.move_or_rename(str(origem), str(home / "Desktop" / "b.txt"))
    origem.write_text("novo", encoding="utf-8")  # o senhor criou outro a.txt depois
    assert "Nao sobrescrevo" in ferramenta.desfazer()
    assert origem.read_text(encoding="utf-8") == "novo"


def test_criar_pasta_desfaz_so_se_vazia(
    guard: PathGuard, home: Path, pilha: PilhaDesfazer, ferramenta: DesfazerTools
) -> None:
    files = FileTools(guard=guard, confirm=lambda *_: False, desfazer=pilha)
    files.create_folder(str(home / "Desktop" / "Novo" / "Sub"))
    assert "tirei a pasta Sub" in ferramenta.desfazer()
    assert not (home / "Desktop" / "Novo").exists()  # a intermediaria tambem saiu

    files.create_folder(str(home / "Desktop" / "Cheia"))
    (home / "Desktop" / "Cheia" / "x.txt").write_text("x", encoding="utf-8")
    assert "ja tem coisas dentro" in ferramenta.desfazer()
    assert (home / "Desktop" / "Cheia" / "x.txt").exists()


# ------------------------------------------------------------------ casa
class HAFalso:
    def __init__(self, estado: str) -> None:
        self.estado = estado
        self.pedidos: list[tuple[str, str]] = []

    def __call__(self, metodo: str, url: str, token: str, corpo: Any) -> tuple[int, bytes]:
        caminho = url.split(":8123", 1)[1]
        self.pedidos.append((metodo, caminho))
        if metodo == "GET":
            return 200, json.dumps({"state": self.estado, "attributes": {}}).encode()
        self.estado = "on" if caminho.endswith("turn_on") else "off"
        return 200, b"[]"


def _casa(ha: HAFalso, pilha: PilhaDesfazer) -> CasaTools:
    cfg = casa.ConfigCasa(
        endereco="http://192.168.0.81:8123", token="t" * 40, aparelhos={"luz da sala": "light.sala"}
    )
    cliente = casa.ClienteCasa(
        config=lambda: cfg, requisitar=ha, resolver=lambda _h: ["192.168.0.81"]
    )
    return CasaTools(cliente, desfazer=pilha)


def test_casa_desfaz_voltando_o_estado(pilha: PilhaDesfazer, ferramenta: DesfazerTools) -> None:
    ha = HAFalso("off")
    tools = _casa(ha, pilha)
    assert tools.casa_controlar("ligar", "luz da sala").startswith("Feito")
    assert ha.estado == "on"
    assert "desligado" in ferramenta.desfazer()
    assert ha.estado == "off"
    assert pilha.listar() == []


def test_casa_sem_mudanca_nao_entra_na_pilha(pilha: PilhaDesfazer) -> None:
    ha = HAFalso("on")
    _casa(ha, pilha).casa_controlar("ligar", "luz da sala")  # ja estava ligada
    assert pilha.listar() == []
    ha2 = HAFalso("unavailable")
    _casa(ha2, pilha).casa_controlar("desligar", "luz da sala")
    assert pilha.listar() == []


# ------------------------------------------------------------------ lembretes e anotacoes
def test_lembrete_e_anotacao_desfazem(
    tmp_path: Path, relogio: Relogio, pilha: PilhaDesfazer, ferramenta: DesfazerTools
) -> None:
    agenda = Agenda(tmp_path / "l.json", relogio=relogio, notificar=lambda *_: True)
    notas = Anotacoes(tmp_path / "n.txt", relogio=relogio)
    tools = LembreteTools(agenda=agenda, anotacoes=notas, desfazer=pilha)
    tools.set_reminder("tirar o bolo", minutos=10)
    tools.add_note("comprar ração")
    assert "tirei a anotação" in ferramenta.desfazer()
    assert notas.todas() == []
    assert "cancelei o lembrete 'tirar o bolo'" in ferramenta.desfazer()
    assert agenda.listar() == []


# ------------------------------------------------------------------ registro (portas)
TUDO = {
    "arquivos": "ler_gravar_excluir",
    "apps": True,
    "internet": True,
    "email": True,
    "outros_drives": True,
    "dia_a_dia": True,
    "tela": True,
    "camera": True,
    "nexus": True,
    "casa": True,
}


def test_registro_confere_permissao_atual_ao_desfazer(tmp_path: Path) -> None:
    perms = dict(TUDO)
    reg = ToolRegistry(
        Settings(api_key="x", project_root=tmp_path),
        confirm=lambda *_: False,
        permissoes_atuais=lambda: perms,
    )
    pilha_padrao().limpar()
    try:
        feitos: list[str] = []
        pilha_padrao().registrar(
            "liguei a luz",
            "casa_controlar",
            {"acao": "desligar"},
            lambda: feitos.append("x") or "ok",
        )
        perms["casa"] = False
        assert "desligada" in reg.get("desfazer")()
        assert feitos == []
        perms["casa"] = True
        # depois de ler um site, mexer na casa (mesmo desfazendo) fica bloqueado
        reg.marcar_conteudo_externo("read_webpage", "texto")
        assert "não mexi em nada da casa" in reg.get("desfazer")()
        assert feitos == []
        reg.nova_fala_do_senhor()
        reg._guarda_externo._desde -= 10  # passou a carencia da mesma fala
        reg.nova_fala_do_senhor()
        assert "Desfazendo" in reg.get("desfazer")()
        assert feitos == ["x"]
    finally:
        pilha_padrao().limpar()


def test_desfazer_pasta_confere_outros_discos_de_novo(
    project_root: Path, home: Path, tmp_path: Path, pilha: PilhaDesfazer, ferramenta: DesfazerTools
) -> None:
    ligado = {"valor": True}
    guard = PathGuard(project_root=project_root, home=home, outros_drives=lambda: ligado["valor"])
    files = FileTools(guard=guard, confirm=lambda *_: False, desfazer=pilha)
    fora = tmp_path / "outro-disco" / "Nova"
    assert "Pasta criada" in files.create_folder(str(fora))
    ligado["valor"] = False  # o senhor desligou "Outros discos" depois
    assert "outros discos" in ferramenta.desfazer()
    assert fora.is_dir()
