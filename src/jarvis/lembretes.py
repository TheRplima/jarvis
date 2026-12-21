"""Lembretes e timers do Jarvis: guardados em disco, com um relogio proprio em segundo plano.

Como funciona:

- Cada lembrete (ate 20 ativos, ate amanha) tem texto curto e a hora em que vence
  (segundos desde 1970, ``time.time``).
- Ficam em ``lembretes.json`` na pasta de dados do usuario (a mesma do ``preferencias.json``),
  que as ferramentas de arquivo nao alcancam. Escrita atomica (temporario + ``os.replace``).
- Uma thread (``jarvis-lembretes``) dorme ate o proximo vencimento (no maximo 30 s por vez,
  para acompanhar o relogio do Windows depois de suspender) e dispara os vencidos.
- Ao vencer: o lembrete SAI do arquivo primeiro (nunca repete), depois aparece a notificacao
  do Windows e, se o assistente de voz estiver inscrito, ele anuncia em voz. Sem ninguem
  inscrito (sessao desligada), o aviso fica guardado e sai em voz quando a sessao voltar.
- Lembrete que venceu com o Jarvis fechado: ao abrir, um aviso so ("Enquanto o senhor estava
  fora...").
- Arquivo corrompido: vira ``lembretes.json.corrompido`` (nada se perde calado) e a lista
  comeca vazia.

Testes usam relogio falso e chamam ``verificar()`` direto, sem thread.
Nada aqui levanta excecao para quem dispara os avisos: falha de notificacao so vai para o log.
"""

from __future__ import annotations

import json
import logging
import os
import re
import tempfile
import threading
import time
import unicodedata
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

ARQUIVO = "lembretes.json"
VERSAO = 1

MAX_ATIVOS = 20
MAX_TEXTO = 120
MAX_CONTEUDO = 4_000  # texto de fora resumido pelo modelo (acao agendada de leitura)
MIN_SEGUNDOS = 10
MAX_SEGUNDOS = 48 * 60 * 60  # "amanha as 15h" pode passar de 24 h
MAX_ARQUIVO_BYTES = 256_000
MAX_ESPERA_S = 30.0  # a thread confere o relogio pelo menos a cada 30 s
ATRASO_FORA_S = 120.0  # venceu ha mais que isso: o Jarvis estava fechado (ou o PC dormindo)
MAX_PENDENTES = 10  # avisos guardados esperando a sessao de voz voltar
ESPERA_PARAR_S = 2.0

TITULO_NOTIFICACAO = "Jarvis: lembrete"

_ESPACOS = re.compile(r"\s+")
# Aspas e simbolos que poderiam "fechar" a frase no pedido de anuncio para a IA viram nada.
_SIMBOLOS_RUINS = re.compile(r"[\"“”«»<>{}\[\]`\\|]")


class LembreteInvalido(ValueError):
    """Pedido de lembrete recusado. A mensagem ja e a frase para o senhor."""


@dataclass(frozen=True)
class Lembrete:
    """Um lembrete (ou timer) ativo."""

    id: int
    texto: str
    vence_em: float
    criado_em: float
    tipo: str = "lembrete"  # "lembrete" ou "timer"


@dataclass(frozen=True)
class Aviso:
    """O que o assistente de voz deve anunciar (``fala``) quando lembretes vencem."""

    fala: str
    lembretes: tuple[Lembrete, ...]
    atrasado: bool = False
    # Acao agendada que trouxe conteudo de fora (pagina, arquivo, Nexus): o modelo resume
    # esse texto ao senhor. ``tela``: a foto da tela ja esta na caixa para ir junto.
    conteudo: str = ""
    tela: bool = False


OuvinteAviso = Callable[[Aviso], None]
Notificador = Callable[[str, str], Any]


# ------------------------------------------------------------------ texto
def limpar_texto(texto: object, limite: int = MAX_TEXTO) -> str:
    """Texto de uma linha, sem caracteres de controle nem aspas; vazio se nao sobrar nada.

    Args:
        texto: o que a IA mandou.
        limite: tamanho maximo aceito (acima disso, ``LembreteInvalido``).

    Raises:
        LembreteInvalido: texto comprido demais.
    """
    bruto = unicodedata.normalize("NFC", str(texto or ""))
    if len(bruto) > limite * 4:  # nem perde tempo limpando um texto gigante
        raise LembreteInvalido(
            "Senhor, o texto do lembrete está comprido demais. Diga em poucas palavras."
        )
    sem_controle = "".join(
        " " if unicodedata.category(c).startswith(("C", "Z")) else c for c in bruto
    )
    limpo = _ESPACOS.sub(" ", _SIMBOLOS_RUINS.sub("", sem_controle)).strip(" .,;:-")
    if len(limpo) > limite:
        raise LembreteInvalido(
            "Senhor, o texto do lembrete está comprido demais. Diga em poucas palavras."
        )
    return limpo


def _sem_acento(texto: str) -> str:
    decomposto = unicodedata.normalize("NFD", texto.casefold())
    return "".join(c for c in decomposto if not unicodedata.combining(c))


def combina(trecho: str, texto: str) -> bool:
    """True se ``trecho`` aparece em ``texto`` (sem diferenciar maiusculas e acentos)."""
    alvo = _sem_acento(_ESPACOS.sub(" ", trecho).strip())
    return bool(alvo) and alvo in _sem_acento(texto)


_HORARIO = re.compile(r"^\s*(\d{1,2})\s*(?:(?:[:h]|\s)\s*(\d{2})?\s*(?:min)?)?\s*$", re.IGNORECASE)


def interpretar_horario(horario: str) -> tuple[int, int]:
    """Converte "15:30", "15h30", "15h", "9" em (hora, minuto).

    Raises:
        LembreteInvalido: formato ou valor invalido.
    """
    achado = _HORARIO.match(str(horario or "")[:20])
    if achado is None:
        raise LembreteInvalido(
            "Senhor, não entendi o horário. Diga no formato horas e minutos, como 15:30."
        )
    hora = int(achado.group(1))
    minuto = int(achado.group(2) or 0)
    if not (0 <= hora <= 23 and 0 <= minuto <= 59):
        raise LembreteInvalido("Senhor, esse horário não existe. Diga algo como 15:30.")
    return hora, minuto


def descrever_quando(vence_em: float, agora: float) -> str:
    """ "às 15:30 (daqui a 20 min)" ou "amanhã às 08:00"."""
    alvo = datetime.fromtimestamp(vence_em)
    hoje = datetime.fromtimestamp(agora).date()
    restante = max(0, round((vence_em - agora) / 60))
    if alvo.date() == hoje:
        if restante < 1:
            return f"às {alvo:%H:%M} (em menos de 1 minuto)"
        if restante < 60:
            return f"às {alvo:%H:%M} (daqui a {restante} min)"
        return f"às {alvo:%H:%M}"
    if alvo.date() == hoje + timedelta(days=1):
        return f"amanhã às {alvo:%H:%M}"
    return f"em {alvo:%d/%m} às {alvo:%H:%M}"


def montar_fala(lembretes: tuple[Lembrete, ...], atrasado: bool) -> str:
    """Frase do aviso: "Senhor, lembrete: tirar o bolo." (ou a versao de quem estava fora)."""
    textos = [lembrete.texto for lembrete in lembretes]
    if atrasado:
        if len(textos) == 1:
            return f"Senhor, enquanto o senhor estava fora, venceu o lembrete: {textos[0]}."
        return (
            f"Senhor, enquanto o senhor estava fora, venceram {len(textos)} lembretes: "
            + "; ".join(textos)
            + "."
        )
    if len(textos) == 1:
        return f"Senhor, lembrete: {textos[0]}."
    return "Senhor, lembretes: " + "; ".join(textos) + "."


# ------------------------------------------------------------------ agenda
class Agenda:
    """Lista de lembretes ativos com persistencia em JSON e disparo por thread."""

    def __init__(
        self,
        arquivo: Path | None = None,
        relogio: Callable[[], float] = time.time,
        notificar: Notificador | None = None,
    ) -> None:
        """Cria a agenda e carrega o arquivo (sem iniciar a thread).

        Args:
            arquivo: JSON dos lembretes; None usa a pasta de dados do usuario.
            relogio: segundos desde 1970 (testes passam um relogio falso).
            notificar: mostra a notificacao do Windows (titulo, texto); None usa
                ``jarvis.notificacao.notificar``.
        """
        self._arquivo = arquivo if arquivo is not None else caminho_padrao()
        self._relogio = relogio
        self._notificar = notificar
        self._trava = threading.RLock()
        self._lembretes: list[Lembrete] = []
        self._proximo_id = 1
        self._ouvintes: list[OuvinteAviso] = []
        self._pendentes: list[Aviso] = []
        self._acordar = threading.Event()
        self._parar = threading.Event()
        self._thread: threading.Thread | None = None
        self._carregar()

    @property
    def arquivo(self) -> Path:
        """Caminho do JSON dos lembretes."""
        return self._arquivo

    def agora(self) -> float:
        """Hora atual pelo relogio da agenda."""
        return self._relogio()

    # -------------------------------------------------------------- disco
    def _carregar(self) -> None:
        try:
            if not self._arquivo.exists():
                return
            with self._arquivo.open("rb") as entrada:
                bruto = entrada.read(MAX_ARQUIVO_BYTES + 1)
            if len(bruto) > MAX_ARQUIVO_BYTES:
                raise ValueError("arquivo de lembretes grande demais")
            dados = json.loads(bruto.decode("utf-8-sig"))
            itens = dados.get("lembretes") if isinstance(dados, dict) else None
            if not isinstance(itens, list):
                raise ValueError("formato inesperado")
        except (OSError, ValueError, UnicodeError):
            logger.warning("arquivo de lembretes ilegivel; comecando vazio", exc_info=True)
            self._guardar_corrompido()
            return
        validos: list[Lembrete] = []
        for item in itens[: MAX_ATIVOS * 2]:
            lembrete = _lembrete_de(item)
            if lembrete is not None and all(x.id != lembrete.id for x in validos):
                validos.append(lembrete)
        validos.sort(key=lambda x: x.vence_em)
        self._lembretes = validos[:MAX_ATIVOS]
        descartados = len(itens) - len(self._lembretes)
        if descartados:
            logger.warning("descartei %d lembrete(s) invalido(s) do arquivo", descartados)
        self._proximo_id = max((x.id for x in self._lembretes), default=0) + 1

    def _guardar_corrompido(self) -> None:
        try:
            os.replace(self._arquivo, self._arquivo.with_name(self._arquivo.name + ".corrompido"))
        except OSError:
            logger.debug("nao consegui separar o arquivo corrompido", exc_info=True)

    def _salvar(self) -> bool:
        temporario: str | None = None
        try:
            self._arquivo.parent.mkdir(parents=True, exist_ok=True)
            dados = {"versao": VERSAO, "lembretes": [asdict(x) for x in self._lembretes]}
            descritor, temporario = tempfile.mkstemp(
                prefix=".lembretes-", suffix=".tmp", dir=self._arquivo.parent
            )
            with os.fdopen(descritor, "w", encoding="utf-8") as saida:
                json.dump(dados, saida, ensure_ascii=False, indent=1)
                saida.flush()
                os.fsync(saida.fileno())
            os.replace(temporario, self._arquivo)
            temporario = None
            return True
        except (OSError, ValueError):
            logger.warning("nao consegui salvar os lembretes", exc_info=True)
            return False
        finally:
            if temporario is not None:
                try:
                    os.unlink(temporario)
                except OSError:
                    pass

    # -------------------------------------------------------------- operacoes
    def criar(self, texto: str, vence_em: float, tipo: str = "lembrete") -> Lembrete:
        """Cria e grava um lembrete.

        Raises:
            LembreteInvalido: texto vazio/longo, prazo fora de 10 s..24 h, lista cheia ou
                falha ao gravar.
        """
        limpo = limpar_texto(texto)
        if not limpo:
            raise LembreteInvalido("Senhor, diga do que devo lembrar.")
        with self._trava:
            agora = self._relogio()
            if not (agora + MIN_SEGUNDOS - 1 <= vence_em <= agora + MAX_SEGUNDOS + 1):
                raise LembreteInvalido(
                    "Senhor, consigo lembrar de 10 segundos a partir de agora até amanhã."
                )
            if len(self._lembretes) >= MAX_ATIVOS:
                raise LembreteInvalido(
                    f"Senhor, já há {MAX_ATIVOS} lembretes ativos. Cancele algum antes."
                )
            lembrete = Lembrete(
                id=self._proximo_id,
                texto=limpo,
                vence_em=float(vence_em),
                criado_em=agora,
                tipo="timer" if tipo == "timer" else "lembrete",
            )
            antes = list(self._lembretes)
            self._lembretes.append(lembrete)
            self._lembretes.sort(key=lambda x: x.vence_em)
            if not self._salvar():
                self._lembretes = antes
                raise LembreteInvalido("Senhor, não consegui guardar o lembrete no disco.")
            self._proximo_id += 1
        self._acordar.set()
        logger.info("lembrete %d criado (%s)", lembrete.id, lembrete.tipo)
        return lembrete

    def listar(self) -> list[Lembrete]:
        """Lembretes ativos, do mais proximo ao mais distante."""
        with self._trava:
            return list(self._lembretes)

    def cancelar(self, ids: set[int]) -> list[Lembrete]:
        """Remove os lembretes com esses ids e grava. Devolve os removidos."""
        with self._trava:
            removidos = [x for x in self._lembretes if x.id in ids]
            if not removidos:
                return []
            antes = list(self._lembretes)
            self._lembretes = [x for x in self._lembretes if x.id not in ids]
            if not self._salvar():
                self._lembretes = antes
                raise LembreteInvalido("Senhor, não consegui atualizar os lembretes no disco.")
        self._acordar.set()
        return removidos

    # -------------------------------------------------------------- avisos
    def inscrever(self, ouvinte: OuvinteAviso) -> Callable[[], None]:
        """Passa a receber os avisos (o assistente de voz). Recebe na hora os guardados.

        O ouvinte e chamado na thread da agenda: ele deve so enfileirar (rapido).

        Returns:
            Funcao que cancela a inscricao.
        """
        with self._trava:
            self._ouvintes.append(ouvinte)
            pendentes, self._pendentes = self._pendentes, []
        for aviso in pendentes:
            _chamar_ouvinte(ouvinte, aviso)

        def cancelar() -> None:
            with self._trava:
                if ouvinte in self._ouvintes:
                    self._ouvintes.remove(ouvinte)

        return cancelar

    def verificar(self) -> list[Aviso]:
        """Dispara os lembretes vencidos (tira do arquivo, notifica, avisa os ouvintes)."""
        with self._trava:
            agora = self._relogio()
            vencidos = [x for x in self._lembretes if x.vence_em <= agora]
            if not vencidos:
                return []
            self._lembretes = [x for x in self._lembretes if x.vence_em > agora]
            self._salvar()  # mesmo sem gravar, nao repete nesta execucao
            atrasados = tuple(x for x in vencidos if agora - x.vence_em > ATRASO_FORA_S)
            na_hora = tuple(x for x in vencidos if agora - x.vence_em <= ATRASO_FORA_S)
            avisos = [
                Aviso(montar_fala(grupo, atrasado), grupo, atrasado)
                for grupo, atrasado in ((atrasados, True), (na_hora, False))
                if grupo
            ]
            ouvintes = list(self._ouvintes)
            if not ouvintes:
                self._pendentes = (self._pendentes + avisos)[-MAX_PENDENTES:]
        for aviso in avisos:
            logger.info(
                "lembrete vencido: %d item(ns), atrasado=%s", len(aviso.lembretes), aviso.atrasado
            )
            self._mostrar_notificacao(aviso.fala)
            for ouvinte in ouvintes:
                _chamar_ouvinte(ouvinte, aviso)
        return avisos

    def anunciar(self, fala: str, conteudo: str = "", tela: bool = False) -> None:
        """Aviso avulso (ex.: acao agendada que acabou de rodar): notificacao do Windows e fala
        pelo assistente de voz, como um lembrete vencido. Texto comprido e cortado."""
        bruto = " ".join(str(fala or "").split())
        if len(bruto) > MAX_TEXTO:
            bruto = bruto[: MAX_TEXTO - 1].rstrip() + "…"
        texto = limpar_texto(bruto)
        if not texto:
            return
        aviso = Aviso(texto, (), conteudo=str(conteudo or "")[:MAX_CONTEUDO], tela=bool(tela))
        with self._trava:
            ouvintes = list(self._ouvintes)
            if not ouvintes:
                self._pendentes = (self._pendentes + [aviso])[-MAX_PENDENTES:]
        self._mostrar_notificacao(texto)
        for ouvinte in ouvintes:
            _chamar_ouvinte(ouvinte, aviso)

    def _mostrar_notificacao(self, texto: str) -> None:
        try:
            notificar = self._notificar
            if notificar is None:
                from jarvis.notificacao import notificar
            notificar(TITULO_NOTIFICACAO, texto)
        except Exception:  # noqa: BLE001 - notificacao nunca derruba a agenda
            logger.warning("nao consegui mostrar a notificacao do lembrete", exc_info=True)

    # -------------------------------------------------------------- thread
    def segundos_ate_proximo(self) -> float:
        """Quanto a thread deve dormir (entre 0,05 s e ``MAX_ESPERA_S``)."""
        with self._trava:
            if not self._lembretes:
                return MAX_ESPERA_S
            falta = self._lembretes[0].vence_em - self._relogio()
        return min(MAX_ESPERA_S, max(0.05, falta))

    def iniciar(self) -> None:
        """Liga a thread do relogio (se ainda nao estiver ligada)."""
        with self._trava:
            if self._thread is not None and self._thread.is_alive():
                return
            self._parar.clear()
            self._thread = threading.Thread(target=self._laco, name="jarvis-lembretes", daemon=True)
            self._thread.start()

    def parar(self, espera_s: float = ESPERA_PARAR_S) -> bool:
        """Desliga a thread do relogio. True se ela terminou a tempo."""
        self._parar.set()
        self._acordar.set()
        thread = self._thread
        if thread is None or thread is threading.current_thread():
            return True
        thread.join(espera_s)
        return not thread.is_alive()

    @property
    def rodando(self) -> bool:
        """True enquanto a thread do relogio estiver viva."""
        return self._thread is not None and self._thread.is_alive()

    def _laco(self) -> None:
        while not self._parar.is_set():
            try:
                self.verificar()
                espera = self.segundos_ate_proximo()
            except Exception:  # noqa: BLE001 - o relogio nunca morre por um erro
                logger.exception("falha no relogio dos lembretes")
                espera = MAX_ESPERA_S
            self._acordar.wait(espera)
            self._acordar.clear()
        logger.info("relogio dos lembretes desligado")


def _chamar_ouvinte(ouvinte: OuvinteAviso, aviso: Aviso) -> None:
    try:
        ouvinte(aviso)
    except Exception:  # noqa: BLE001 - quem ouve nunca derruba a agenda
        logger.warning("falha ao entregar o aviso de lembrete", exc_info=True)


def _lembrete_de(item: object) -> Lembrete | None:
    """Lembrete valido a partir de um item do JSON; None se estiver estragado."""
    if not isinstance(item, dict):
        return None
    try:
        ident, vence, criado = item.get("id"), item.get("vence_em"), item.get("criado_em")
        if not isinstance(ident, int) or isinstance(ident, bool) or not 0 < ident < 10**9:
            return None
        if not all(isinstance(v, int | float) and not isinstance(v, bool) for v in (vence, criado)):
            return None
        if not (0 < float(vence) < 10**11 and 0 < float(criado) < 10**11):  # type: ignore[arg-type]
            return None
        texto = limpar_texto(item.get("texto"))
        if not texto:
            return None
        tipo = item.get("tipo")
        return Lembrete(
            id=ident,
            texto=texto,
            vence_em=float(vence),  # type: ignore[arg-type]
            criado_em=float(criado),  # type: ignore[arg-type]
            tipo="timer" if tipo == "timer" else "lembrete",
        )
    except (LembreteInvalido, TypeError, ValueError, OverflowError):
        return None


# ------------------------------------------------------------------ agenda do programa
def caminho_padrao() -> Path:
    """``lembretes.json`` na pasta de dados do usuario."""
    from jarvis.armazenamento import pasta_usuario

    return pasta_usuario() / ARQUIVO


_padrao: Agenda | None = None
_padrao_trava = threading.Lock()


def agenda_padrao() -> Agenda:
    """A agenda do programa (uma so), com a thread do relogio ja ligada."""
    global _padrao
    with _padrao_trava:
        caminho = caminho_padrao()
        if _padrao is not None and _padrao.arquivo != caminho:
            _padrao.parar()  # a pasta do usuario mudou (so acontece nos testes)
            _padrao = None
        if _padrao is None:
            _padrao = Agenda(caminho)
        _padrao.iniciar()
        return _padrao


def encerrar_agenda_padrao(espera_s: float = ESPERA_PARAR_S) -> None:
    """Desliga a thread da agenda do programa (ao fechar o Jarvis). Nunca levanta."""
    global _padrao
    with _padrao_trava:
        agenda, _padrao = _padrao, None
    if agenda is None:
        return
    try:
        if not agenda.parar(espera_s):
            logger.warning("o relogio dos lembretes demorou para desligar")
    except Exception:  # noqa: BLE001
        logger.debug("falha ao desligar o relogio dos lembretes", exc_info=True)
