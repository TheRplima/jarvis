"""Conexoes HTTPS usam os certificados do sistema (antivirus/rede de empresa nao quebram a voz)."""

from __future__ import annotations

import ssl

import httpx
import pytest

from jarvis import rede
from jarvis.assistants.elevenlabs_voice import ElevenLabsVoice


def test_contexto_usa_truststore_e_verifica_certificado() -> None:
    rede.contexto_ssl.cache_clear()
    contexto = rede.contexto_ssl()
    assert isinstance(contexto, ssl.SSLContext)
    assert type(contexto).__module__.startswith("truststore")
    assert contexto.verify_mode == ssl.CERT_REQUIRED and contexto.check_hostname


def test_sem_truststore_cai_no_padrao_e_nunca_desliga_a_verificacao(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import builtins

    original = builtins.__import__

    def sem_truststore(nome: str, *args: object, **kwargs: object) -> object:
        if nome == "truststore":
            raise ImportError("sem truststore")
        return original(nome, *args, **kwargs)

    rede.contexto_ssl.cache_clear()
    monkeypatch.setattr(builtins, "__import__", sem_truststore)
    try:
        assert rede.contexto_ssl() is True  # verificacao padrao do httpx, nunca False
    finally:
        monkeypatch.undo()
        rede.contexto_ssl.cache_clear()


def test_elevenlabs_usa_o_contexto_do_sistema(monkeypatch: pytest.MonkeyPatch) -> None:
    usados: list[object] = []
    original = httpx.AsyncClient.__init__

    def espiao(self: httpx.AsyncClient, *args: object, **kwargs: object) -> None:
        usados.append(kwargs.get("verify"))
        original(self, *args, **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "__init__", espiao)
    ElevenLabsVoice("sk_" + "0" * 48, "voz", "eleven_flash_v2_5")
    assert usados and usados[0] is rede.contexto_ssl()
