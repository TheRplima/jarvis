"""Anotacoes rapidas do Jarvis ("anota ai: comprar racao").

Onde ficam: ``Anotações do Jarvis.txt`` na pasta de dados do Jarvis (a mesma do
``preferencias.json``: ``%APPDATA%\\Jarvis`` no Windows). Por que la e nao em Documentos:

- as ferramentas de arquivo da IA NAO alcancam essa pasta (ela e protegida no PathGuard),
  entao a unica forma de mudar as anotacoes e por estas funcoes, com confirmacao para apagar;
- nao mistura com os documentos do senhor nem cria conflito com o OneDrive;
- continua sendo texto simples (UTF-8, uma anotacao por linha, com data), que da para abrir
  no Bloco de Notas.

Limites: anotacao de ate 300 caracteres, ate 200 anotacoes e 64 KB no arquivo. Arquivo
estragado ou enorme (editado por fora) nao trava nada: le so o final e ignora o que nao e texto.
"""

from __future__ import annotations

import logging
import os
import tempfile
import threading
import time
import unicodedata
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from jarvis.lembretes import combina

logger = logging.getLogger(__name__)

ARQUIVO = "Anotações do Jarvis.txt"
MAX_NOTA = 300
MAX_NOTAS = 200
MAX_ARQUIVO_BYTES = 64_000
LER_ATE_BYTES = 128_000  # arquivo maior (editado por fora): le so o final
SEPARADOR = " - "


class AnotacaoInvalida(ValueError):
    """Pedido recusado. A mensagem ja e a frase para o senhor."""


def caminho_padrao() -> Path:
    """Arquivo de anotacoes na pasta de dados do usuario."""
    from jarvis.armazenamento import pasta_usuario

    return pasta_usuario() / ARQUIVO


def limpar_nota(texto: object) -> str:
    """Uma linha so, sem caracteres de controle; recusa texto comprido demais."""
    bruto = unicodedata.normalize("NFC", str(texto or ""))
    if len(bruto) > MAX_NOTA * 4:
        raise AnotacaoInvalida(
            f"Senhor, a anotação está comprida demais (máximo de {MAX_NOTA} letras)."
        )
    limpo = "".join(" " if unicodedata.category(c).startswith(("C", "Z")) else c for c in bruto)
    limpo = " ".join(limpo.split()).strip()
    if len(limpo) > MAX_NOTA:
        raise AnotacaoInvalida(
            f"Senhor, a anotação está comprida demais (máximo de {MAX_NOTA} letras)."
        )
    return limpo


def _limpar_linha(linha: str) -> str:
    """Linha do arquivo como a IA ve: uma linha so, sem controle, tamanho limitado."""
    limpa = "".join(" " if unicodedata.category(c).startswith(("C", "Z")) else c for c in linha)
    return " ".join(limpa.split())[: MAX_NOTA + 30]


class Anotacoes:
    """Le, acrescenta e remove anotacoes do arquivo de texto do Jarvis."""

    def __init__(
        self, arquivo: Path | None = None, relogio: Callable[[], float] = time.time
    ) -> None:
        """Cria o acesso as anotacoes.

        Args:
            arquivo: arquivo de texto; None usa ``caminho_padrao()`` (lido a cada uso).
            relogio: segundos desde 1970 (para a data da anotacao).
        """
        self._arquivo = arquivo
        self._relogio = relogio
        self._trava = threading.Lock()

    @property
    def arquivo(self) -> Path:
        """Caminho do arquivo de anotacoes."""
        return self._arquivo if self._arquivo is not None else caminho_padrao()

    def todas(self) -> list[str]:
        """Todas as anotacoes (linhas nao vazias), da mais antiga a mais nova."""
        with self._trava:
            return self._ler()

    def adicionar(self, texto: object) -> str:
        """Acrescenta uma anotacao com data e hora. Devolve a linha gravada.

        Raises:
            AnotacaoInvalida: vazia, comprida, arquivo cheio ou falha ao gravar.
        """
        limpo = limpar_nota(texto)
        if not limpo:
            raise AnotacaoInvalida("Senhor, diga o que devo anotar.")
        quando = datetime.fromtimestamp(self._relogio())
        linha = f"{quando:%d/%m/%Y %H:%M}{SEPARADOR}{limpo}"
        with self._trava:
            linhas = self._ler()
            brutas = self._brutas_para_regravar()
            if len(linhas) >= MAX_NOTAS:
                raise AnotacaoInvalida(
                    f"Senhor, já há {MAX_NOTAS} anotações. Apague algumas antes de anotar mais."
                )
            # Como fica no disco: BOM (3 bytes) + cada linha com "\r\n".
            tamanho = 3 + sum(len(x.encode("utf-8")) + 2 for x in [*brutas, linha])
            if tamanho > MAX_ARQUIVO_BYTES:
                raise AnotacaoInvalida(
                    "Senhor, o arquivo de anotações está cheio. Apague algumas antes."
                )
            self._gravar([*brutas, linha])
        return linha

    def remover(self, linha: str) -> bool:
        """Remove a PRIMEIRA linha igual a ``linha``. False se ela nao existir mais.

        As outras linhas sao regravadas como estao no disco (o senhor pode ter editado o
        arquivo no Bloco de Notas: nada dele e cortado nem "limpo" por tabela).
        """
        with self._trava:
            brutas = self._brutas_para_regravar()
            for indice, bruta in enumerate(brutas):
                if _limpar_linha(bruta) == linha:
                    del brutas[indice]
                    self._gravar(brutas)
                    return True
        return False

    def procurar(self, trecho: str) -> list[tuple[int, str]]:
        """Anotacoes (numero comecando em 1, linha) que contem o trecho."""
        return [(i, x) for i, x in enumerate(self.todas(), start=1) if combina(trecho, x)]

    # -------------------------------------------------------------- disco
    def _ler(self) -> list[str]:
        arquivo = self.arquivo
        try:
            if not arquivo.is_file():
                return []
            with arquivo.open("rb") as entrada:
                tamanho = entrada.seek(0, os.SEEK_END)
                inicio = max(0, tamanho - LER_ATE_BYTES)
                entrada.seek(inicio)
                bruto = entrada.read(LER_ATE_BYTES)
        except OSError:
            logger.warning("nao consegui ler as anotacoes", exc_info=True)
            raise AnotacaoInvalida("Senhor, não consegui abrir o arquivo de anotações.") from None
        texto = bruto.decode("utf-8-sig" if inicio == 0 else "utf-8", errors="replace")
        linhas = texto.splitlines()
        if inicio > 0 and linhas:
            linhas = linhas[1:]  # a primeira linha lida pode estar cortada no meio
        resultado: list[str] = []
        for linha in linhas:
            limpa = _limpar_linha(linha)
            if limpa:
                resultado.append(limpa)
        return resultado

    def _brutas_para_regravar(self) -> list[str]:
        """Linhas do arquivo como estao (para regravar sem perder nada do senhor).

        Raises:
            AnotacaoInvalida: arquivo grande demais para ler inteiro (regravar perderia o
                comeco) ou ilegivel.
        """
        arquivo = self.arquivo
        try:
            if not arquivo.is_file():
                return []
            if arquivo.stat().st_size > LER_ATE_BYTES:
                raise AnotacaoInvalida(
                    "Senhor, o arquivo de anotações está grande demais para eu mexer nele. "
                    "Apague algumas linhas pelo Bloco de Notas."
                )
            bruto = arquivo.read_bytes()
        except OSError:
            logger.warning("nao consegui ler as anotacoes", exc_info=True)
            raise AnotacaoInvalida("Senhor, não consegui abrir o arquivo de anotações.") from None
        return bruto.decode("utf-8-sig", errors="replace").splitlines()

    def _gravar(self, linhas: list[str]) -> None:
        arquivo = self.arquivo
        temporario: str | None = None
        try:
            arquivo.parent.mkdir(parents=True, exist_ok=True)
            descritor, temporario = tempfile.mkstemp(
                prefix=".anotacoes-", suffix=".tmp", dir=arquivo.parent
            )
            # utf-8-sig: o Bloco de Notas antigo mostra acentos certos.
            with os.fdopen(descritor, "w", encoding="utf-8-sig", newline="\r\n") as saida:
                saida.write("".join(f"{linha}\n" for linha in linhas))
                saida.flush()
                os.fsync(saida.fileno())
            os.replace(temporario, arquivo)
            temporario = None
        except OSError:
            logger.warning("nao consegui gravar as anotacoes", exc_info=True)
            raise AnotacaoInvalida("Senhor, não consegui gravar o arquivo de anotações.") from None
        finally:
            if temporario is not None:
                try:
                    os.unlink(temporario)
                except OSError:
                    pass
