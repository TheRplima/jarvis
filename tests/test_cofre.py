"""Cofre das chaves (DPAPI) e a gravacao cifrada no .env do usuario."""

from __future__ import annotations

from pathlib import Path

import pytest

from jarvis import armazenamento, cofre


@pytest.fixture
def dpapi_falso(monkeypatch: pytest.MonkeyPatch) -> None:
    """Simula o DPAPI: inverte os bytes (so para testar o caminho de ida e volta)."""
    monkeypatch.setattr(cofre, "IS_WINDOWS", True)

    def falso(dados: bytes, cifrar: bool) -> bytes:
        return b"X" + dados[::-1] if cifrar else dados[1:][::-1]

    monkeypatch.setattr(cofre, "_dpapi", falso)


def test_fora_do_windows_fica_em_texto_puro(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cofre, "IS_WINDOWS", False)
    assert cofre.proteger("AIzaChave") == "AIzaChave"
    assert cofre.revelar("AIzaChave") == "AIzaChave"
    assert cofre.revelar("dpapi:AAAA") == ""


def test_ida_e_volta(dpapi_falso: None) -> None:
    cifrado = cofre.proteger("AIzaSy_chave-123")
    assert cifrado.startswith(cofre.PREFIXO)
    assert "AIzaSy" not in cifrado
    assert armazenamento.valor_seguro(cifrado[:256])
    assert cofre.revelar(cifrado) == "AIzaSy_chave-123"
    assert cofre.proteger(cifrado) == cifrado  # nao cifra duas vezes


def test_valor_que_nao_abre_vira_sem_chave(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cofre, "IS_WINDOWS", True)

    def recusa(dados: bytes, cifrar: bool) -> bytes:
        raise OSError("outro usuario")

    monkeypatch.setattr(cofre, "_dpapi", recusa)
    assert cofre.revelar("dpapi:QUJD") == ""
    assert cofre.proteger("AIzaChave") == "AIzaChave"  # sem DPAPI: grava como antes


def test_env_do_usuario_guarda_cifrado_e_le_em_claro(dpapi_falso: None, tmp_path: Path) -> None:
    arquivo = tmp_path / ".env"
    assert armazenamento.salvar_segredos(
        {
            armazenamento.GEMINI_API_KEY: "AIzaSegredo",
            armazenamento.ELEVENLABS_VOICE_ID: "voz123",
        },
        caminho=arquivo,
    )
    texto = arquivo.read_text(encoding="utf-8")
    assert "AIzaSegredo" not in texto
    assert "GEMINI_API_KEY=dpapi:" in texto
    assert "ELEVENLABS_VOICE_ID=voz123" in texto  # o que nao e segredo fica legivel
    valores = armazenamento.ler_env_usuario(arquivo)
    assert valores[armazenamento.GEMINI_API_KEY] == "AIzaSegredo"


def test_settings_le_a_chave_cifrada(dpapi_falso: None, tmp_path: Path) -> None:
    from jarvis.config import _ler_dotenv

    arquivo = tmp_path / ".env"
    armazenamento.salvar_segredos({armazenamento.GEMINI_API_KEY: "AIzaSegredo"}, caminho=arquivo)
    assert _ler_dotenv(arquivo)["GEMINI_API_KEY"] == "AIzaSegredo"


def test_env_antigo_em_texto_puro_continua_valendo(dpapi_falso: None, tmp_path: Path) -> None:
    arquivo = tmp_path / ".env"
    arquivo.write_text("GEMINI_API_KEY=AIzaAntiga\n", encoding="utf-8")
    assert armazenamento.ler_env_usuario(arquivo)["GEMINI_API_KEY"] == "AIzaAntiga"
