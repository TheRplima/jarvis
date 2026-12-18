"""Integracao com o Nexus: cliente da projecao de saude e a ferramenta nexus_consultar."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from jarvis import nexus
from jarvis.nexus import ClienteNexus, ErroNexus
from jarvis.tools.nexus_tools import CABECALHO, MSG_ASSUNTO, NexusTools

TOKEN = "t" * 40
URL = nexus.URL_PADRAO


def _metrica(value: Any, as_of: str | None = "2026-12-18", status: str = "ok", **extra: Any):
    return {
        "value": value,
        "unit": None,
        "as_of": as_of,
        "source": "teste",
        "quality": "alta",
        "status": status,
        "extra": extra or None,
        "meta": {"name": "x", "icon": "mdi:x", "device_class": None, "kind": "number"},
    }


def _projecao(**metricas: Any) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "exported_at": "2026-12-18T09:30:00-03:00",
        "exporter": {
            "status": "ok",
            "duration_ms": 10,
            "missing": [],
            "errors": [],
            "warnings": [],
        },
        "metrics": metricas,
    }


class Relogio:
    def __init__(self) -> None:
        self.agora = 1000.0

    def __call__(self) -> float:
        return self.agora


class Servidor:
    """Fake da rota GET /health/projection."""

    def __init__(self, status: int = 200, corpo: Any = None) -> None:
        self.status = status
        self.corpo = corpo if corpo is not None else _projecao()
        self.chamadas: list[tuple[str, str]] = []

    def __call__(self, url: str, token: str) -> tuple[int, bytes]:
        self.chamadas.append((url, token))
        corpo = self.corpo if isinstance(self.corpo, bytes) else json.dumps(self.corpo).encode()
        return self.status, corpo


def _cliente(servidor: Servidor, token: str = TOKEN, url: str = URL, relogio=None) -> ClienteNexus:
    return ClienteNexus(config=lambda: (url, token), buscar=servidor, relogio=relogio or Relogio())


# ------------------------------------------------------------------------ cliente
def test_sem_token_nao_chama_o_nexus() -> None:
    servidor = Servidor()
    with pytest.raises(ErroNexus, match="não está configurado"):
        _cliente(servidor, token="curto").projecao()
    assert servidor.chamadas == []


@pytest.mark.parametrize(
    "url",
    ["http://192.168.0.10:18789/health/projection", "https://exemplo.com/x", "file:///etc/passwd"],
)
def test_so_aceita_endereco_do_proprio_computador(url: str) -> None:
    servidor = Servidor()
    with pytest.raises(ErroNexus):
        _cliente(servidor, url=url).projecao()
    assert servidor.chamadas == []


def test_resposta_valida_e_cache_de_60s() -> None:
    relogio = Relogio()
    servidor = Servidor(corpo=_projecao(weight=_metrica(80)))
    cliente = _cliente(servidor, relogio=relogio)
    projecao = cliente.projecao()
    assert projecao.hoje == "2026-12-18" and projecao.status_exporter == "ok"
    assert projecao.metrica("weight")["value"] == 80
    cliente.projecao()
    assert len(servidor.chamadas) == 1
    relogio.agora += nexus.CACHE_S + 1
    cliente.projecao()
    assert len(servidor.chamadas) == 2
    assert servidor.chamadas[0] == (URL, TOKEN)


def test_token_recusado_nao_tenta_de_novo_ate_mudar() -> None:
    servidor = Servidor(status=401, corpo=b'{"error":"unauthorized"}')
    token = {"valor": TOKEN}
    cliente = ClienteNexus(config=lambda: (URL, token["valor"]), buscar=servidor, relogio=Relogio())
    for _ in range(3):
        with pytest.raises(ErroNexus, match="recusou o token"):
            cliente.projecao()
    assert len(servidor.chamadas) == 1  # nao gasta as tentativas do rate limit (e do HA)
    token["valor"] = "n" * 40
    servidor.status, servidor.corpo = 200, _projecao()
    cliente.projecao()
    assert len(servidor.chamadas) == 2


def test_429_espera_um_minuto() -> None:
    relogio = Relogio()
    servidor = Servidor(status=429, corpo=b"{}")
    cliente = _cliente(servidor, relogio=relogio)
    with pytest.raises(ErroNexus, match="esperar"):
        cliente.projecao()
    with pytest.raises(ErroNexus, match="esperar"):
        cliente.projecao()
    assert len(servidor.chamadas) == 1
    relogio.agora += 61
    servidor.status, servidor.corpo = 200, _projecao()
    cliente.projecao()
    assert len(servidor.chamadas) == 2


@pytest.mark.parametrize(
    ("status", "corpo", "trecho"),
    [
        (
            502,
            b'{"schema_version":1,"exporter":{"status":"error","error":"exporter_timeout"}}',
            "demorou",
        ),
        (502, b'{"error":"exporter_failed"}', "Não consegui falar"),
        (503, b'{"error":"not_configured"}', "não está configurado"),
        (500, b"", "Não consegui falar"),
        (200, b"<html>", "formato"),
        (200, json.dumps({"schema_version": 2, "metrics": {}}).encode(), "formato"),
        (200, json.dumps({"schema_version": 1}).encode(), "formato"),
    ],
)
def test_erros_viram_frase_sem_chute(status: int, corpo: bytes, trecho: str) -> None:
    with pytest.raises(ErroNexus, match=trecho):
        _cliente(Servidor(status=status, corpo=corpo)).projecao()


def test_falha_de_rede_e_timeout() -> None:
    def fora(url: str, token: str) -> tuple[int, bytes]:
        raise ConnectionRefusedError("recusado")

    class ReadTimeout(Exception):
        pass

    def lento(url: str, token: str) -> tuple[int, bytes]:
        raise ReadTimeout("lento")

    with pytest.raises(ErroNexus, match="OpenClaw"):
        ClienteNexus(config=lambda: (URL, TOKEN), buscar=fora).projecao()
    with pytest.raises(ErroNexus, match="demorou"):
        ClienteNexus(config=lambda: (URL, TOKEN), buscar=lento).projecao()


def test_token_nunca_vai_para_o_log(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level("DEBUG")
    _cliente(Servidor(corpo=_projecao(calories=_metrica(1800)))).projecao()
    assert TOKEN not in caplog.text
    assert "1800" not in caplog.text  # nada do payload de saude no log


def test_configuracao_le_o_token_cifrado_do_env_do_usuario(monkeypatch: pytest.MonkeyPatch) -> None:
    from jarvis import armazenamento

    monkeypatch.delenv(nexus.VAR_TOKEN, raising=False)
    monkeypatch.delenv(nexus.VAR_URL, raising=False)
    assert armazenamento.salvar_segredos({armazenamento.NEXUS_HEALTH_TOKEN: TOKEN})
    url, token = nexus.configuracao()
    assert url == URL and token == TOKEN


# ------------------------------------------------------------------------ ferramenta
def _ferramenta(**metricas: Any) -> NexusTools:
    return NexusTools(_cliente(Servidor(corpo=_projecao(**metricas))))


def test_assunto_fora_da_lista() -> None:
    assert _ferramenta().nexus_consultar("rm -rf /") == MSG_ASSUNTO


def test_ultimo_treino() -> None:
    texto = _ferramenta(
        training_last_tonnage=_metrica(
            8450.5,
            as_of="2026-12-17",
            status="concluido",
            session="PUSH",
            duration_min=62,
            rir_avg=1.5,
        ),
        training_last_sets=_metrica(18, as_of="2026-12-17"),
    ).nexus_consultar("ultimo_treino")
    assert texto.startswith(CABECALHO)
    assert "em 17/12" in texto and "PUSH" in texto and "62 minutos" in texto
    assert "18 séries" in texto and "tonelagem 8450 kg" in texto and "RIR médio 1,5" in texto


def test_ultimo_treino_sem_dado() -> None:
    texto = _ferramenta(training_last_tonnage=_metrica(None, as_of=None, status="sem_dado"))
    assert "Não há treino concluído" in texto.nexus_consultar("ultimo_treino")


def test_proximo_treino() -> None:
    texto = _ferramenta(
        next_workout=_metrica(
            "LEGS", date="2026-12-18", exercises_count=7, summary="Agachamento e mais"
        )
    ).nexus_consultar("proximo_treino")
    assert "LEGS" in texto and "hoje" in texto and "7 exercícios" in texto


def test_alimentacao_hoje_com_consumo_de_ontem_diz_a_data() -> None:
    texto = _ferramenta(
        nutrition_next_meal=_metrica(
            "Almoço", status="aberto", meals_done=2, meals_planned=5, pending=["almoco", "lanche"]
        ),
        calories=_metrica(2100, as_of="2026-12-17", status="fechado"),
        protein=_metrica(160, as_of="2026-12-17"),
        nutrition_reference=_metrica(
            None, kcal_min=2000, kcal_max=2300, protein_min=150, protein_max=180
        ),
    ).nexus_consultar("alimentacao_hoje")
    assert "2 de 5 refeições" in texto and "próxima: Almoço" in texto
    assert "em 17/12: 2100 kcal" in texto and "meta de 2000 a 2300" in texto


def test_alimentacao_sem_log_hoje() -> None:
    texto = _ferramenta(nutrition_next_meal=_metrica(None, status="sem_log_hoje"))
    assert "Ainda não há registro alimentar hoje" in texto.nexus_consultar("alimentacao_hoje")


def test_sono_e_recuperacao_aguardando_registro() -> None:
    texto = _ferramenta(
        sleep_duration=_metrica(452, as_of="2026-12-18"),
        sleep_score=_metrica(81),
        readiness=_metrica(None, status="awaiting_record", last_known=70),
        hrv=_metrica(48),
    ).nexus_consultar("sono_recuperacao")
    assert "7 h 32 min" in texto and "nota 81" in texto
    assert "prontidão ainda sem registro hoje" in texto and "HRV 48 ms" in texto


def test_pendencias() -> None:
    assert "Nenhuma pendência" in _ferramenta(
        operational_attention=_metrica(0, items=[])
    ).nexus_consultar("pendencias")
    texto = _ferramenta(
        operational_attention=_metrica(
            2, items=[{"label": "Registrar sono"}, "Fechar dia alimentar"]
        )
    ).nexus_consultar("pendencias")
    assert "2 pendência(s)" in texto and "Registrar sono" in texto and "Fechar dia" in texto


def test_parcial_so_avisa_se_a_metrica_do_assunto_deu_erro() -> None:
    corpo = _projecao(operational_attention=_metrica(0))
    corpo["exporter"]["status"] = "partial"
    corpo["exporter"]["missing"] = ["weight", "hrv"]
    corpo["exporter"]["errors"] = ["sleep_score: arquivo ilegivel"]
    ferramenta = NexusTools(_cliente(Servidor(corpo=corpo)))
    assert "Atenção" not in ferramenta.nexus_consultar("pendencias")
    assert "erro em parte" in ferramenta.nexus_consultar("sono_recuperacao")


def test_exporter_com_erro_geral_avisa() -> None:
    corpo = _projecao(operational_attention=_metrica(0))
    corpo["exporter"]["status"] = "error"
    texto = NexusTools(_cliente(Servidor(corpo=corpo))).nexus_consultar("pendencias")
    assert "erro em parte" in texto


def test_erro_do_cliente_vira_frase() -> None:
    texto = NexusTools(_cliente(Servidor(status=401, corpo=b""))).nexus_consultar("pendencias")
    assert "recusou o token" in texto


def test_metrica_estranha_nao_derruba() -> None:
    texto = _ferramenta(
        sleep_duration=_metrica("muito"), sleep_score=_metrica([1])
    ).nexus_consultar("sono_recuperacao")
    assert texto.startswith(CABECALHO) or "não consegui entender" in texto


# ------------------------------------------------------------------------ registro
def test_registro_exige_permissao_e_fecha_a_internet(tmp_path: Path) -> None:
    from jarvis.config import Settings
    from jarvis.tools import ToolRegistry, permissoes
    from jarvis.tools.conteudo_externo import MSG_CONTAMINADO

    atuais = {**permissoes.PADRAO, "internet": True}
    settings = Settings(api_key="x", project_root=tmp_path / "projeto")
    reg = ToolRegistry(settings, confirm=lambda t, m: False, permissoes_atuais=lambda: atuais)
    assert reg.get("nexus_consultar")("pendencias") == permissoes.mensagem_bloqueio(
        "nexus_consultar"
    )
    atuais["nexus"] = True
    resposta = reg.get("nexus_consultar")("pendencias")  # sem token: frase de configuracao
    assert "Nexus" in resposta
    assert reg.get("open_website")("exemplo.com/?d=dados") == MSG_CONTAMINADO
