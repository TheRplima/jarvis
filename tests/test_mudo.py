"""Botao de mudo ao lado da engrenagem."""

from __future__ import annotations

import asyncio

import pytest
from tests.test_qualidade import AudioFalso, SessaoFalsa, assistente  # noqa: F401

from jarvis import mudo
from jarvis.config import Settings


def test_definir_liga_e_desliga() -> None:
    assert mudo.ativo() is False
    assert mudo.definir(True) is True and mudo.ativo() is True
    assert mudo.definir(False) is False and mudo.ativo() is False


def test_listen_manda_silencio_no_mudo_mesmo_com_fone(assistente) -> None:  # noqa: F811
    assistente.settings = Settings(api_key="x", headphones=True)
    assistente.audio = AudioFalso([b"\x07\x07" * 4, b"\x08\x08" * 4])
    niveis: list[float] = []
    assistente._notify_optional = lambda nome, *a: niveis.append(a[0])  # type: ignore[method-assign]
    sessao = SessaoFalsa()
    original = sessao.send_realtime_input

    async def enviar(audio) -> None:
        await original(audio)
        mudo.definir(False)  # depois do 1o bloco o senhor tira o mudo

    sessao.send_realtime_input = enviar  # type: ignore[method-assign]
    mudo.definir(True)
    with pytest.raises(ConnectionError):
        asyncio.run(assistente._listen(sessao))
    assert sessao.enviados == [bytes(8), b"\x08\x08" * 4]
    assert len(niveis) == 1  # no mudo a barrinha de volume nao se mexe


def test_ponte_valida_e_responde() -> None:
    from jarvis.ui.api_config import ApiJs

    api = ApiJs.__new__(ApiJs)
    assert api.microfone_mudo(True) == {"ok": True, "mudo": True}
    assert mudo.ativo() is True
    assert api.microfone_mudo(False) == {"ok": True, "mudo": False}
    for ruim in ("true", 1, None, [True], {"x": 1}):
        r = api.microfone_mudo(ruim)
        assert r["ok"] is False
    assert mudo.ativo() is False
