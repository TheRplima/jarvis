"""Memoria de longo prazo do Jarvis, guardada no vault Obsidian compartilhado.

Onde: ``<vault>/Profissional/Desenvolvimento/Jarvis/Memória.md`` (decisao do senhor em
19/12/2026: segue o contrato do vault; ``Pessoal/`` e do Nexus).

- ``<vault>`` vem de ``JARVIS_VAULT`` (no .env) ou, sem isso, do vault ABERTO no Obsidian
  (``%APPDATA%\\obsidian\\obsidian.json``). Sem vault, a memoria fica desligada e diz por que.
- O arquivo e SO DE ACRESCENTAR (o contrato do vault proibe apagar): lembrar acrescenta uma
  linha ``- AAAA-MM-DD · categoria · fato``; esquecer acrescenta ``- AAAA-MM-DD · revogado ·
  fato``. Valem os fatos que nao foram revogados depois.
- O vault sincroniza por Dropbox: escrever so acrescentando evita sobrescrever o que outro PC
  gravou. Arquivo de conflito do Dropbox e ignorado.
- O que entra e filtrado: uma linha curta, sem marcacao de Obsidian, sem cara de senha, chave
  ou token. Saude e Nexus; fatos pessoais ficam fora (a persona orienta e o senhor decide).

Nada aqui levanta excecao para quem chama, a nao ser ``MemoriaInvalida`` com a frase pronta.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

logger = logging.getLogger(__name__)

PASTA_NO_VAULT = Path("Profissional") / "Desenvolvimento" / "Jarvis"
ARQUIVO = "Memória.md"
CATEGORIAS: tuple[str, ...] = ("preferencia", "rotina", "projeto", "trabalho", "casa", "geral")
REVOGADO = "revogado"
SEPARADOR = " · "
MAX_FATO = 200
MAX_FATOS_ATIVOS = 300
MAX_ARQUIVO_BYTES = 512 * 1024
MAX_PROMPT_CHARS = 3_000

CABECALHO = """---
type: memoria
project: jarvis
author: jarvis
requested_by: rodrigo
created: {data}
tags:
  - jarvis
  - memoria
---

# Memória do Jarvis

Fatos que o Rodrigo pediu ao Jarvis (assistente de voz) para lembrar entre conversas.
Arquivo só de acréscimo: o Jarvis nunca apaga linhas. Para esquecer, ele acrescenta uma linha
`revogado` com o mesmo fato. Sem saúde (é do Nexus), sem senhas, chaves ou tokens.

Formato: `- AAAA-MM-DD · categoria · fato`

## Fatos
"""

MSG_SEM_VAULT = (
    "A memória está desligada: não achei o vault do Obsidian. Configure JARVIS_VAULT no .env "
    "com a pasta do vault."
)
MSG_SEGREDO = "Não guardo senhas, chaves, tokens nem números de cartão na memória."
MSG_VAZIO = "Diga em uma frase o que devo lembrar."
MSG_LONGO = f"Fato longo demais: resuma em até {MAX_FATO} letras."
MSG_CHEIO = "A memória está cheia. Peça para eu esquecer coisas antigas antes."

_PALAVRAS_SEGREDO = re.compile(
    r"\b(senha|password|passwd|token|api[\s_-]?key|chave\s+(de\s+)?api|segredo|secret|"
    r"pin|cvv|codigo\s+de\s+seguranca)\b",
    re.IGNORECASE,
)
_CARTAO = re.compile(r"\b(?:\d[ -]?){13,19}\b")
_ALEATORIO = re.compile(r"[A-Za-z0-9_\-+/=]{24,}")
_LINHA = re.compile(r"^- (\d{4}-\d{2}-\d{2}) · ([a-z]+) · (.+)$")


class MemoriaInvalida(Exception):
    """Pedido recusado; ``str(erro)`` e a frase para o senhor."""


@dataclass(frozen=True)
class Fato:
    data: str
    categoria: str
    texto: str


def _sem_acento(texto: str) -> str:
    base = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in base if not unicodedata.combining(c)).lower()


def limpar_fato(texto: object) -> str:
    """Uma linha, sem marcacao de Obsidian/Markdown que mude a nota."""
    if not isinstance(texto, str):
        return ""
    linha = " ".join(texto.replace("\x00", " ").split())
    linha = linha.replace("[[", "").replace("]]", "").replace("`", "'")
    linha = linha.replace(SEPARADOR.strip(), "-")
    linha = re.sub(r"(^|\s)#+(?=\w)", r"\1", linha)  # tags (#x) viram texto
    linha = linha.lstrip("-*>|=_ ").strip()
    return linha


def parece_segredo(texto: str) -> bool:
    """Heuristica: palavra de segredo, numero de cartao ou sequencia com cara de chave."""
    plano = _sem_acento(texto)
    if _PALAVRAS_SEGREDO.search(plano) or _CARTAO.search(texto):
        return True
    return any(
        sum(c.isdigit() for c in m) >= 4 and sum(c.isalpha() for c in m) >= 4
        for m in _ALEATORIO.findall(texto)
    )


def _normalizar_categoria(categoria: object) -> str:
    valor = _sem_acento(str(categoria or "")).strip().replace("ê", "e")
    if valor.endswith("s"):
        valor = valor[:-1]
    return valor if valor in CATEGORIAS else "geral"


def vault_aberto_no_obsidian(appdata: str | None = None) -> Path | None:
    """O vault marcado como aberto no ``obsidian.json`` (None se nenhum ou varios)."""
    base = appdata if appdata is not None else os.getenv("APPDATA", "")
    if not base:
        return None
    arquivo = Path(base) / "obsidian" / "obsidian.json"
    try:
        dados = json.loads(arquivo.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    vaults = dados.get("vaults") if isinstance(dados, dict) else None
    if not isinstance(vaults, dict):
        return None
    abertos = [
        v.get("path")
        for v in vaults.values()
        if isinstance(v, dict) and v.get("open") is True and isinstance(v.get("path"), str)
    ]
    return Path(abertos[0]) if len(abertos) == 1 else None


def localizar_vault(configurado: str = "") -> Path | None:
    """``JARVIS_VAULT`` (se existir como pasta) ou o vault aberto no Obsidian."""
    if configurado.strip():
        pasta = Path(configurado.strip()).expanduser()
        return pasta if pasta.is_dir() else None
    pasta = vault_aberto_no_obsidian()
    return pasta if pasta is not None and pasta.is_dir() else None


def _termina_com_quebra(caminho: Path) -> bool:
    with caminho.open("rb") as arquivo:
        arquivo.seek(0, os.SEEK_END)
        if arquivo.tell() == 0:
            return True
        arquivo.seek(-1, os.SEEK_END)
        return arquivo.read(1) == b"\n"


class Memoria:
    """Le e acrescenta fatos no ``Memória.md`` do vault."""

    def __init__(
        self,
        vault: Callable[[], Path | None],
        relogio: Callable[[], datetime] = datetime.now,
    ) -> None:
        """Cria a memoria.

        Args:
            vault: devolve a pasta do vault (ou None); chamado a cada uso (o senhor pode
                configurar com o Jarvis aberto).
            relogio: data de hoje (testes trocam).
        """
        self._vault = vault
        self._relogio = relogio
        self._trava = threading.Lock()

    # ------------------------------------------------------------------ caminho
    def arquivo(self) -> Path | None:
        """Caminho do ``Memória.md`` (None sem vault)."""
        try:
            vault = self._vault()
        except Exception:  # noqa: BLE001 - achar o vault nunca derruba o Jarvis
            logger.warning("memoria: erro ao localizar o vault", exc_info=True)
            return None
        return None if vault is None else vault / PASTA_NO_VAULT / ARQUIVO

    @property
    def disponivel(self) -> bool:
        return self.arquivo() is not None

    # ------------------------------------------------------------------ ler
    def _linhas(self, caminho: Path) -> list[str]:
        if not caminho.exists():
            return []
        if caminho.is_symlink() or caminho.stat().st_size > MAX_ARQUIVO_BYTES:
            raise MemoriaInvalida("O arquivo da memória está grande demais ou estranho.")
        return caminho.read_text(encoding="utf-8-sig", errors="replace").splitlines()

    def ativos(self) -> list[Fato]:
        """Fatos valendo agora, do mais antigo ao mais novo (sem os revogados)."""
        caminho = self.arquivo()
        if caminho is None:
            return []
        with self._trava:
            try:
                linhas = self._linhas(caminho)
            except (OSError, MemoriaInvalida):
                logger.warning("memoria: nao consegui ler %s", caminho, exc_info=True)
                return []
        fatos: list[Fato] = []
        for linha in linhas:
            achou = _LINHA.match(linha.strip())
            if not achou:
                continue
            data, categoria, texto = achou.groups()
            if categoria == REVOGADO:
                chave = _sem_acento(texto)
                fatos = [f for f in fatos if _sem_acento(f.texto) != chave]
            elif categoria in CATEGORIAS:
                fatos.append(Fato(data, categoria, texto))
        return fatos

    def procurar(self, trecho: str) -> list[Fato]:
        """Fatos ativos que contem todas as palavras de ``trecho`` (sem acento)."""
        palavras = _sem_acento(str(trecho or "")).split()
        return [
            f
            for f in self.ativos()
            if all(p in _sem_acento(f.texto + " " + f.categoria) for p in palavras)
        ]

    def para_prompt(self) -> str:
        """Bloco para a instrucao de sistema: os fatos mais novos que cabem no limite."""
        partes: list[str] = []
        total = 0
        for fato in reversed(self.ativos()):
            linha = f"- ({fato.categoria}) {fato.texto}"
            if total + len(linha) > MAX_PROMPT_CHARS:
                break
            partes.append(linha)
            total += len(linha) + 1
        return "\n".join(reversed(partes))

    # ------------------------------------------------------------------ gravar
    def _acrescentar(self, linha: str) -> None:
        caminho = self.arquivo()
        if caminho is None:
            raise MemoriaInvalida(MSG_SEM_VAULT)
        with self._trava:
            novo = not caminho.exists()
            if not novo and (caminho.is_symlink() or caminho.stat().st_size > MAX_ARQUIVO_BYTES):
                raise MemoriaInvalida(MSG_CHEIO)
            caminho.parent.mkdir(parents=True, exist_ok=True)
            sem_fim_de_linha = not novo and not _termina_com_quebra(caminho)
            with caminho.open("a", encoding="utf-8", newline="\n") as arquivo:
                if novo:
                    arquivo.write(CABECALHO.format(data=self._hoje()))
                elif sem_fim_de_linha:
                    arquivo.write("\n")
                arquivo.write(linha + "\n")
        logger.info("memoria: linha acrescentada em %s", caminho)

    def _hoje(self) -> str:
        return f"{self._relogio():%Y-%m-%d}"

    def lembrar(self, texto: object, categoria: object = "geral") -> tuple[Fato, bool]:
        """Acrescenta um fato. Devolve (fato, gravou); ``gravou`` e False se ja existia.

        Raises:
            MemoriaInvalida: com a frase pronta para o senhor.
        """
        fato = limpar_fato(texto)
        if not fato:
            raise MemoriaInvalida(MSG_VAZIO)
        if len(fato) > MAX_FATO:
            raise MemoriaInvalida(MSG_LONGO)
        if parece_segredo(fato):
            raise MemoriaInvalida(MSG_SEGREDO)
        cat = _normalizar_categoria(categoria)
        ativos = self.ativos()
        for existente in ativos:
            if _sem_acento(existente.texto) == _sem_acento(fato):
                return existente, False
        if len(ativos) >= MAX_FATOS_ATIVOS:
            raise MemoriaInvalida(MSG_CHEIO)
        novo = Fato(self._hoje(), cat, fato)
        try:
            self._acrescentar(SEPARADOR.join((f"- {novo.data}", cat, fato)))
        except OSError as erro:
            raise MemoriaInvalida("Não consegui gravar no vault do Obsidian.") from erro
        return novo, True

    def revogar(self, fato: Fato) -> None:
        """Acrescenta a linha que revoga ``fato`` (nada e apagado)."""
        try:
            self._acrescentar(SEPARADOR.join((f"- {self._hoje()}", REVOGADO, fato.texto)))
        except OSError as erro:
            raise MemoriaInvalida("Não consegui gravar no vault do Obsidian.") from erro
