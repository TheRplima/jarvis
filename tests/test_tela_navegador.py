"""Botao do olho ("olhar a tela") num Chrome de verdade.

Mesma mesa de teste de ``test_e2e_navegador.py`` (ApiJs, OrbWindow e Controlador reais,
assistente de voz falso). A captura e falsa (so existe no Windows).
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("playwright.sync_api")

from jarvis import tela  # noqa: E402
from jarvis.tools import permissoes  # noqa: E402
from jarvis.ui import preferencias  # noqa: E402
from test_e2e_navegador import (  # noqa: E402
    _Assistente,
    _configurar,
    _sem_erros,
    abrir,
    navegador,
    pastas,
)

__all__ = ["abrir", "navegador", "pastas"]  # fixtures importadas


class _Captura:
    def __init__(self) -> None:
        self.chamadas = 0

    def __call__(self, lado: int) -> tela.Quadro:
        self.chamadas += 1
        time.sleep(0.3)  # tempo de o aviso aparecer
        return tela.Quadro(4, 4, b"\x80" * 48)


@pytest.fixture
def captura(monkeypatch: pytest.MonkeyPatch) -> Iterator[_Captura]:
    falsa = _Captura()
    tela.LIMITE.zerar()
    tela.definir_capturador(falsa)
    enviados: list[int] = []

    async def olhar_tela_pelo_botao(self: Any) -> tuple[bool, str]:
        try:
            imagem = await asyncio.to_thread(tela.olhar)
        except tela.TelaErro as erro:
            return False, erro.mensagem
        enviados.append(len(imagem.dados))
        return True, ""

    monkeypatch.setattr(_Assistente, "olhar_tela_pelo_botao", olhar_tela_pelo_botao, raising=False)
    falsa.enviados = enviados  # type: ignore[attr-defined]
    yield falsa
    tela.definir_capturador(None)
    tela.LIMITE.zerar()


def _ligar_tela(ligada: bool) -> None:
    assert preferencias.salvar_permissoes({**permissoes.PADRAO, "tela": ligada})


def _linha(m: Any) -> str:
    return m.pg.evaluate("document.getElementById('linha-min').textContent")


def test_botao_do_olho_ao_lado_do_mudo_com_rotulo(abrir: Any, pastas: dict[str, Path]) -> None:
    _configurar(pastas)
    m = abrir()
    assert m.visivel("#btn-tela") and m.visivel("#btn-mudo")
    rotulo = m.pg.get_attribute("#btn-tela", "aria-label")
    assert rotulo and "tela" in rotulo.lower()
    ordem = m.pg.evaluate(
        "[...document.getElementById('topo').children].map(e => e.id).filter(Boolean)"
    )
    assert ordem.index("btn-tela") + 1 == ordem.index("btn-mudo")
    assert m.pg.is_hidden("#aviso-tela")
    _sem_erros(m)


def test_ataque_botao_com_permissao_desligada_explica_e_nao_olha(
    abrir: Any, pastas: dict[str, Path], captura: _Captura
) -> None:
    _configurar(pastas)
    m = abrir()
    assert m.ate("document.getElementById('pilula-texto').textContent !== ''")
    m.pg.click("#btn-tela")
    assert m.ate("document.getElementById('linha-min').textContent.includes('Permissões')")
    assert "engrenagem" in _linha(m)
    m.bombear(300)
    assert captura.chamadas == 0 and m.pg.is_hidden("#aviso-tela")
    _sem_erros(m)


def test_botao_com_permissao_ligada_mostra_aviso_e_olha_uma_vez(
    abrir: Any, pastas: dict[str, Path], captura: _Captura
) -> None:
    _configurar(pastas)
    _ligar_tela(True)
    m = abrir()
    assert m.ate("document.getElementById('pilula-texto').textContent !== ''")
    m.pg.click("#btn-tela")
    assert m.ate("!document.getElementById('aviso-tela').hidden")
    assert "olhando a tela" in m.pg.inner_text("#aviso-tela")
    assert m.ate("document.getElementById('aviso-tela').hidden", ms=6000)
    assert captura.chamadas == 1 and len(captura.enviados) == 1  # type: ignore[attr-defined]
    _sem_erros(m)


def test_ataque_cliques_seguidos_nao_viram_varias_fotos(
    abrir: Any, pastas: dict[str, Path], captura: _Captura
) -> None:
    _configurar(pastas)
    _ligar_tela(True)
    m = abrir()
    assert m.ate("document.getElementById('pilula-texto').textContent !== ''")
    m.pg.evaluate("for (let i = 0; i < 10; i++) document.getElementById('btn-tela').click()")
    m.bombear(1200)
    m.pg.click("#btn-tela")  # depois do primeiro: limite de frequencia
    assert m.ate("document.getElementById('linha-min').textContent.includes('Espere')")
    assert captura.chamadas == 1
    _sem_erros(m)


def test_botao_desliga_na_hora_quando_a_permissao_e_desligada(
    abrir: Any, pastas: dict[str, Path], captura: _Captura
) -> None:
    _configurar(pastas)
    _ligar_tela(True)
    m = abrir()
    assert m.ate("document.getElementById('pilula-texto').textContent !== ''")
    _ligar_tela(False)  # mudou na engrenagem: vale no proximo clique
    m.pg.click("#btn-tela")
    assert m.ate("document.getElementById('linha-min').textContent.includes('Permissões')")
    assert captura.chamadas == 0
    _sem_erros(m)
