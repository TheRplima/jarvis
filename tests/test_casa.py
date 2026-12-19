"""Casa (Home Assistant): lista fechada, so rede de casa, trava de token e barreira externa."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from jarvis import casa
from jarvis.tools.casa_tools import MSG_ACAO, MSG_VAZIA, CasaTools
from jarvis.tools.conteudo_externo import MSG_CASA_CONTAMINADO, GuardaConteudoExterno

TOKEN = "t" * 40
CASA_IP = {"192.168.0.81": ["192.168.0.81"], "ha.ts.net": ["100.101.1.2"]}


def _resolver(host: str) -> list[str]:
    if host in CASA_IP:
        return CASA_IP[host]
    if host == "publico.com":
        return ["8.8.8.8"]
    if host == "misto.com":
        return ["192.168.0.2", "8.8.8.8"]
    raise OSError("nao resolve")


class HAFalso:
    def __init__(self, respostas: dict[tuple[str, str], tuple[int, Any]] | None = None) -> None:
        self.respostas = respostas or {}
        self.pedidos: list[tuple[str, str, Any]] = []

    def __call__(self, metodo: str, url: str, token: str, corpo: Any) -> tuple[int, bytes]:
        caminho = url.split(":8123", 1)[1]
        self.pedidos.append((metodo, caminho, corpo))
        status, dados = self.respostas.get((metodo, caminho), (200, []))
        return status, json.dumps(dados).encode()


def _cliente(
    ha: HAFalso,
    aparelhos: dict[str, str] | None = None,
    endereco: str = "http://192.168.0.81:8123",
    token: str = TOKEN,
) -> casa.ClienteCasa:
    cfg = casa.ConfigCasa(
        endereco=endereco,
        token=token,
        aparelhos=aparelhos if aparelhos is not None else {"luz da sala": "light.sala"},
    )
    return casa.ClienteCasa(config=lambda: cfg, requisitar=ha, resolver=_resolver)


# ------------------------------------------------------------------ enderecos
@pytest.mark.parametrize(
    "endereco",
    ["http://192.168.0.81:8123", "http://ha.ts.net:8123/", "https://192.168.0.81:8123"],
)
def test_endereco_de_casa_aceito(endereco: str) -> None:
    assert casa.endereco_de_casa(endereco, _resolver)


@pytest.mark.parametrize(
    "endereco",
    [
        "http://publico.com:8123",
        "http://misto.com:8123",
        "ftp://192.168.0.81",
        "http://user:senha@192.168.0.81:8123",
        "http://192.168.0.81:8123/api/x",
        "http://192.168.0.81:8123?x=1",
        "http://naoexiste:8123",
        "http://192.168.0.81:99999",
        "",
    ],
)
def test_endereco_fora_de_casa_recusado(endereco: str) -> None:
    assert not casa.endereco_de_casa(endereco, _resolver)


def test_entidades_so_de_dominios_simples() -> None:
    assert casa.entidade_valida("light.sala")
    assert casa.entidade_valida("switch.tomada_1")
    for ruim in ("lock.porta", "alarm_control_panel.casa", "cover.portao", "light.", "light.a/b"):
        assert not casa.entidade_valida(ruim)


def test_arquivo_ignora_aparelhos_proibidos(tmp_path: Path) -> None:
    arquivo = tmp_path / "casa.json"
    arquivo.write_text(
        json.dumps(
            {
                "endereco": "http://192.168.0.81:8123/",
                "aparelhos": {"Luz da Sála": "light.sala", "porta": "lock.porta", "x": 3},
            }
        ),
        "utf-8",
    )
    assert casa.ler_arquivo(arquivo) == ("http://192.168.0.81:8123", {"luz da sala": "light.sala"})
    (tmp_path / "ruim.json").write_text("{", "utf-8")
    assert casa.ler_arquivo(tmp_path / "ruim.json") == ("", {})


# ------------------------------------------------------------------ cliente
def test_ligar_chama_o_servico_certo() -> None:
    ha = HAFalso()
    _cliente(ha).acionar("light.sala", "ligar")
    assert ha.pedidos == [("POST", "/api/services/light/turn_on", {"entity_id": "light.sala"})]


def test_estado() -> None:
    ha = HAFalso({("GET", "/api/states/light.sala"): (200, {"state": "on", "attributes": {}})})
    assert _cliente(ha).estado("light.sala").estado == "on"


def test_sem_token_ou_endereco_publico_nao_chama() -> None:
    ha = HAFalso()
    with pytest.raises(casa.ErroCasa, match="configurar"):
        _cliente(ha, token="curto").acionar("light.sala", "ligar")
    with pytest.raises(casa.ErroCasa, match="rede de casa"):
        _cliente(ha, endereco="http://publico.com:8123").acionar("light.sala", "ligar")
    assert ha.pedidos == []


def test_token_recusado_nao_tenta_de_novo() -> None:
    ha = HAFalso({("POST", "/api/services/light/turn_on"): (401, {})})
    cliente = _cliente(ha)
    for _ in range(3):
        with pytest.raises(casa.ErroCasa, match="recusou o token"):
            cliente.acionar("light.sala", "ligar")
    assert len(ha.pedidos) == 1


def test_erro_de_rede_vira_frase() -> None:
    def quebra(*_: Any) -> tuple[int, bytes]:
        raise ConnectionError("x")

    cfg = casa.ConfigCasa("http://192.168.0.81:8123", TOKEN, {"luz": "light.sala"})
    cliente = casa.ClienteCasa(config=lambda: cfg, requisitar=quebra, resolver=_resolver)
    with pytest.raises(casa.ErroCasa, match="ligado"):
        cliente.acionar("light.sala", "desligar")


# ------------------------------------------------------------------ ferramenta
def test_ferramenta_liga_pelo_nome_falado() -> None:
    ha = HAFalso()
    tools = CasaTools(_cliente(ha))
    assert tools.casa_controlar("ligar", "Luz da Sala") == "Feito: luz da sala ligado."
    assert ha.pedidos[0][1] == "/api/services/light/turn_on"


def test_ferramenta_nome_parcial_e_ambiguo() -> None:
    ha = HAFalso()
    aparelhos = {"luz da sala": "light.sala", "luz do quarto": "light.quarto"}
    tools = CasaTools(_cliente(ha, aparelhos))
    assert "Feito" in tools.casa_controlar("desligar", "quarto")
    assert "Qual deles" in tools.casa_controlar("desligar", "luz")
    assert "Não conheço" in tools.casa_controlar("desligar", "geladeira")
    assert len(ha.pedidos) == 1


def test_ferramenta_estado_listar_e_acao_invalida() -> None:
    ha = HAFalso({("GET", "/api/states/light.sala"): (200, {"state": "off", "attributes": {}})})
    tools = CasaTools(_cliente(ha))
    assert tools.casa_controlar("estado", "luz da sala") == "Luz da sala: desligado."
    assert tools.casa_controlar("listar") == "Aparelhos liberados: luz da sala."
    assert tools.casa_controlar("abrir", "luz da sala") == MSG_ACAO
    assert CasaTools(_cliente(ha, {})).casa_controlar("listar") == MSG_VAZIA


def test_barreira_bloqueia_ligar_depois_de_conteudo_externo() -> None:
    guarda = GuardaConteudoExterno(relogio=lambda: 100.0)
    assert guarda.bloqueio("casa_controlar", {"acao": "ligar"}) is None
    guarda.registrar_resultado("read_webpage", "texto")
    assert guarda.bloqueio("casa_controlar", {"acao": "ligar"}) == MSG_CASA_CONTAMINADO
    assert guarda.bloqueio("casa_controlar", {"acao": "DESLIGAR"}) == MSG_CASA_CONTAMINADO
    assert guarda.bloqueio("casa_controlar", {"acao": "estado"}) is None


# ------------------------------------------------------------------ configurar
def test_configurar_grava_arquivo_e_token(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(casa, "_resolver", _resolver)
    ha = HAFalso(
        {
            ("GET", "/api/states"): (
                200,
                [
                    {
                        "entity_id": "light.sala",
                        "state": "on",
                        "attributes": {"friendly_name": "Luz Sála"},
                    },
                    {"entity_id": "lock.porta", "state": "locked", "attributes": {}},
                    {"entity_id": "switch.tomada_tv", "state": "off", "attributes": {}},
                ],
            )
        }
    )
    salvos: list[str] = []
    linhas: list[str] = []
    arquivo = tmp_path / "casa.json"
    codigo = casa.configurar(
        entrada=lambda _: "http://192.168.0.81:8123/",
        senha=lambda _: TOKEN,
        imprimir=linhas.append,
        caminho=arquivo,
        salvar_token=lambda t: salvos.append(t) or True,
        cliente=lambda cfg: casa.ClienteCasa(config=lambda: cfg, requisitar=ha, resolver=_resolver),
    )
    assert codigo == 0
    assert salvos == [TOKEN]
    dados = json.loads(arquivo.read_text("utf-8"))
    assert dados == {
        "endereco": "http://192.168.0.81:8123",
        "aparelhos": {"luz sala": "light.sala", "tomada tv": "switch.tomada_tv"},
    }
    assert TOKEN not in "\n".join(linhas)  # o token nunca aparece na tela


def test_configurar_recusa_endereco_publico(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(casa, "_resolver", _resolver)
    linhas: list[str] = []
    codigo = casa.configurar(
        entrada=lambda _: "http://publico.com:8123",
        senha=lambda _: pytest.fail("nao devia pedir o token"),
        imprimir=linhas.append,
        caminho=tmp_path / "casa.json",
    )
    assert codigo == 1 and not (tmp_path / "casa.json").exists()


# ------------------------------------------------------------------ agendamento
class TimerFalso:
    def __init__(self, segundos: float, funcao: Any) -> None:
        self.segundos = segundos
        self.funcao = funcao
        self.daemon = False
        self.iniciado = False
        self.cancelado = False

    def start(self) -> None:
        self.iniciado = True

    def cancel(self) -> None:
        self.cancelado = True

    def disparar(self) -> None:
        if not self.cancelado:
            self.funcao()


def _agendador(
    ha: HAFalso, permitido: list[bool] | None = None
) -> tuple[CasaTools, list[TimerFalso], list[str]]:
    timers: list[TimerFalso] = []
    falas: list[str] = []
    estado = permitido if permitido is not None else [True]

    def criar(segundos: float, funcao: Any) -> TimerFalso:
        timer = TimerFalso(segundos, funcao)
        timers.append(timer)
        return timer

    aparelhos = {"ventilador": "switch.ventilador", "luz da sala": "light.sala"}
    tools = CasaTools(
        _cliente(ha, aparelhos),
        permitido=lambda: estado[0],
        anunciar=falas.append,
        criar_timer=criar,  # type: ignore[arg-type]
    )
    return tools, timers, falas


def test_desligar_em_um_minuto_executa_sozinho_e_avisa() -> None:
    ha = HAFalso()
    tools, timers, falas = _agendador(ha)
    resposta = tools.casa_controlar("desligar", "ventilador", em_minutos=1)
    assert "daqui a 1 minuto" in resposta and "sozinho" in resposta
    assert ha.pedidos == []  # ainda nao mexeu
    assert timers[0].segundos == 60 and timers[0].iniciado and timers[0].daemon
    assert "desligar ventilador" in tools.casa_controlar("agendados")
    timers[0].disparar()
    assert ha.pedidos == [
        ("POST", "/api/services/switch/turn_off", {"entity_id": "switch.ventilador"})
    ]
    assert falas == ["Senhor, desliguei ventilador, como o senhor pediu"]
    assert tools.casa_controlar("agendados") == "Nenhuma ação da casa agendada."


def test_agendado_respeita_permissao_na_hora() -> None:
    ha = HAFalso()
    permitido = [True]
    tools, timers, falas = _agendador(ha, permitido)
    tools.casa_controlar("ligar", "luz da sala", em_minutos=0.5)
    assert timers[0].segundos == 30
    permitido[0] = False  # o senhor desligou a permissao antes da hora
    timers[0].disparar()
    assert ha.pedidos == []
    assert "permissão" in falas[0]


def test_cancelar_agendado() -> None:
    ha = HAFalso()
    tools, timers, _ = _agendador(ha)
    tools.casa_controlar("desligar", "ventilador", em_minutos=5)
    tools.casa_controlar("ligar", "luz da sala", em_minutos=5)
    assert "1 ação" in tools.casa_controlar("cancelar", "ventilador")
    assert timers[0].cancelado and not timers[1].cancelado
    timers[0].disparar()
    assert ha.pedidos == []
    assert "1 ação" in tools.casa_controlar("cancelar")
    assert "Não havia" in tools.casa_controlar("cancelar")


def test_agendamento_tem_limites() -> None:
    ha = HAFalso()
    tools, _, _ = _agendador(ha)
    assert "12 horas" in tools.casa_controlar("desligar", "ventilador", em_minutos=10_000)
    assert "12 horas" in tools.casa_controlar("desligar", "ventilador", em_minutos=0.01)
    assert "Só ligar e desligar" in tools.casa_controlar("estado", "ventilador", em_minutos=3)
    assert "12 horas" in tools.casa_controlar("desligar", "ventilador", em_minutos=float("nan"))
    for _ in range(10):
        tools.casa_controlar("desligar", "ventilador", em_minutos=1)
    assert "10 ações" in tools.casa_controlar("desligar", "ventilador", em_minutos=1)


def test_agendar_tambem_passa_pela_barreira() -> None:
    guarda = GuardaConteudoExterno(relogio=lambda: 100.0)
    guarda.registrar_resultado("read_file", "texto")
    assert (
        guarda.bloqueio("casa_controlar", {"acao": "desligar", "em_minutos": 5})
        == MSG_CASA_CONTAMINADO
    )
    assert guarda.bloqueio("casa_controlar", {"acao": "cancelar"}) is None


def test_anunciar_da_agenda_chega_ao_ouvinte(tmp_path: Path) -> None:
    from jarvis.lembretes import Agenda

    notificados: list[str] = []
    agenda = Agenda(tmp_path / "l.json", notificar=lambda t, x: notificados.append(x))
    agenda.anunciar("guardado antes de ouvir")
    recebidos: list[str] = []
    agenda.inscrever(lambda aviso: recebidos.append(aviso.fala))
    agenda.anunciar("Senhor, desliguei ventilador")
    assert recebidos == ["guardado antes de ouvir", "Senhor, desliguei ventilador"]
    assert len(notificados) == 2
