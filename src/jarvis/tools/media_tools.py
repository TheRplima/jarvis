"""Ferramentas de som do COMPUTADOR: volume e controle da musica (teclas de midia).

Usa as teclas de volume/musica do Windows (``os_integration.teclas_midia``): e como se a
pessoa apertasse essas teclas no teclado. Por isso:

- cada toque de volume muda cerca de 2% (o passo padrao do Windows);
- "volume no 30" e APROXIMADO: zera com 50 toques para baixo e sobe ``30 / 2 = 15`` toques.
  Da cerca de 30%, sem ler o volume atual (isso pediria a API de audio do Windows, COM, ou
  uma dependencia como o pycaw; preferimos nenhuma);
- "mudo" ALTERNA o mudo do som do computador (a tecla e a mesma para ligar e desligar);
  apertar "aumentar" tambem tira o mudo no Windows.

ATENCAO: "mudo" aqui e o som que SAI do computador (alto-falante/fone). Nao tem nada a ver
com o botao de mudo do MICROFONE do Jarvis (``jarvis.mudo``), que so a pessoa aciona na
janela. A IA nunca silencia o proprio microfone.

Entradas validadas: lista fechada de acoes e limites de quantidade.
"""

from __future__ import annotations

import logging
import math
import sys
import threading
from collections.abc import Callable

from jarvis.desfazer import PilhaDesfazer, pilha_padrao
from jarvis.os_integration import teclas_midia
from jarvis.tools.security import normalize

logger = logging.getLogger(__name__)

ONLY_WINDOWS = "Esta acao so funciona no Windows."

PASSO_VOLUME = 2  # cada toque da tecla de volume muda cerca de 2% no Windows
TOQUES_PARA_ZERAR = 50  # 100% / 2% = 50 toques levam o volume a zero
QUANTIDADE_PADRAO = 10  # "aumenta um pouco" = cerca de 10%

ACOES_VOLUME: tuple[str, ...] = ("aumentar", "diminuir", "mudo", "definir")
ACOES_MIDIA: tuple[str, ...] = ("pausar_tocar", "proxima", "anterior")

_TECLA_MIDIA: dict[str, int] = {
    "pausar_tocar": teclas_midia.VK_MEDIA_PLAY_PAUSE,
    "proxima": teclas_midia.VK_MEDIA_NEXT_TRACK,
    "anterior": teclas_midia.VK_MEDIA_PREV_TRACK,
}

MSG_ACAO_VOLUME = (
    "ERRO: acao de volume invalida. Use: aumentar, diminuir, mudo ou definir. "
    "Pergunte ao senhor o que ele quer, em uma frase."
)
MSG_ACAO_MIDIA = (
    "ERRO: acao de musica invalida. Use: pausar_tocar, proxima ou anterior. "
    "Pergunte ao senhor o que ele quer, em uma frase."
)
MSG_QUANTIDADE = "ERRO: o volume vai de 0 a 100. Diga isso ao senhor em uma frase."
MSG_QUANTIDADE_PASSO = (
    "ERRO: a quantidade deve ser um numero de 1 a 100 (pontos de volume). "
    "Diga isso ao senhor em uma frase."
)

Enviador = Callable[[int, int], None]


def _acao(valor: object) -> str:
    """Acao normalizada (sem acento, minuscula, espacos/hifens viram ``_``); nao-texto = ``""``."""
    if not isinstance(valor, str) or len(valor) > 40:
        return ""
    return "_".join(normalize(valor).replace("-", " ").replace("/", " ").split())


def _numero(valor: object) -> int | None:
    """Inteiro a partir de int/float finito (a IA pode mandar 30.0); o resto vira None."""
    if isinstance(valor, bool):
        return None
    if isinstance(valor, int):
        return valor
    if isinstance(valor, float) and math.isfinite(valor):
        return round(valor)
    return None


class MediaTools:
    """Volume e musica do computador por teclas de midia (lista fechada)."""

    TOOL_NAMES: tuple[str, ...] = ("change_volume", "control_media")

    def __init__(
        self,
        enviar: Enviador | None = None,
        windows: bool | None = None,
        desfazer: PilhaDesfazer | None = None,
    ) -> None:
        """Cria as ferramentas.

        Args:
            enviar: funcao (tecla, vezes) que aperta a tecla; None usa
                ``teclas_midia.pressionar`` (Windows). Os testes passam um falso.
            windows: forca o sistema (testes); None olha ``sys.platform``.
            desfazer: pilha do "desfaz isso"; None usa a do programa.
        """
        self._enviar = enviar or teclas_midia.pressionar
        self._windows = (sys.platform == "win32") if windows is None else windows
        self._trava = threading.Lock()
        self._desfazer = desfazer or pilha_padrao()

    def change_volume(self, acao: str, quantidade: int = QUANTIDADE_PADRAO) -> str:
        """Muda o volume do SOM DO COMPUTADOR (alto-falante/fone), como as teclas de volume.

        NAO e o microfone do Jarvis: o mudo do microfone e um botao da janela que so o
        senhor aperta. Aqui "mudo" e o som que sai do computador.

        Args:
            acao: "aumentar", "diminuir", "mudo" (liga/desliga o mudo do som do computador)
                ou "definir" (deixa o volume num valor).
            quantidade: em "aumentar"/"diminuir", quantos pontos de 1 a 100 (padrao 10 =
                "um pouco"); em "definir", o volume final de 0 a 100 (ex.: "volume no 30" = 30).
                Ignorada em "mudo". O resultado e aproximado (passos de 2%).
        """
        nome = _acao(acao)
        if nome not in ACOES_VOLUME:
            return MSG_ACAO_VOLUME
        if not self._windows:
            return ONLY_WINDOWS
        if nome == "mudo":
            with self._trava:
                self._enviar(teclas_midia.VK_VOLUME_MUTE, 1)
            logger.info("volume: mudo alternado")
            self._desfazer.registrar(
                "alternei o mudo do som",
                "change_volume",
                {"acao": "mudo"},
                lambda: self.change_volume("mudo"),
            )
            return (
                "Pronto: alternei o mudo do som do computador (se estava com som, ficou mudo; "
                "se estava mudo, voltou)."
            )
        valor = _numero(quantidade)
        if nome == "definir":
            if valor is None or not 0 <= valor <= 100:
                return MSG_QUANTIDADE
            toques = round(valor / PASSO_VOLUME)
            with self._trava:
                self._enviar(teclas_midia.VK_VOLUME_DOWN, TOQUES_PARA_ZERAR)
                if toques:
                    self._enviar(teclas_midia.VK_VOLUME_UP, toques)
            logger.info("volume: definido em ~%d%%", toques * PASSO_VOLUME)
            return f"Pronto: volume do computador em cerca de {toques * PASSO_VOLUME}%."
        if valor is None or not 1 <= valor <= 100:
            return MSG_QUANTIDADE_PASSO
        toques = max(1, min(TOQUES_PARA_ZERAR, math.ceil(valor / PASSO_VOLUME)))
        tecla = teclas_midia.VK_VOLUME_UP if nome == "aumentar" else teclas_midia.VK_VOLUME_DOWN
        with self._trava:
            self._enviar(tecla, toques)
        verbo = "aumentei" if nome == "aumentar" else "abaixei"
        logger.info("volume: %s ~%d%%", nome, toques * PASSO_VOLUME)
        # Volta aproximada: o mesmo numero de toques ao contrario (no limite 0 ou 100 o
        # Windows ignora toques a mais, entao a volta pode passar do ponto de antes).
        contrario = "diminuir" if nome == "aumentar" else "aumentar"
        pontos = toques * PASSO_VOLUME
        self._desfazer.registrar(
            f"{verbo} o volume em cerca de {pontos}%",
            "change_volume",
            {"acao": contrario, "quantidade": pontos},
            lambda: self.change_volume(contrario, pontos),
        )
        return f"Pronto: {verbo} o volume do computador em cerca de {toques * PASSO_VOLUME}%."

    def control_media(self, acao: str) -> str:
        """Controla a musica/video que esta tocando no computador (teclas de midia).

        Funciona com o programa que estiver tocando (Spotify, YouTube no navegador...).

        Args:
            acao: "pausar_tocar" (pausa; se estiver pausado, continua), "proxima" (proxima
                faixa) ou "anterior" (faixa anterior; em alguns programas o primeiro toque
                so volta ao comeco da musica atual).
        """
        nome = _acao(acao)
        if nome not in ACOES_MIDIA:
            return MSG_ACAO_MIDIA
        if not self._windows:
            return ONLY_WINDOWS
        with self._trava:
            self._enviar(_TECLA_MIDIA[nome], 1)
        logger.info("musica: %s", nome)
        if nome == "pausar_tocar":
            self._desfazer.registrar(
                "apertei pausar/tocar",
                "control_media",
                {"acao": "pausar_tocar"},
                lambda: self.control_media("pausar_tocar"),
            )
            return (
                "Pronto: apertei pausar/tocar (se estava tocando, pausou; se estava pausado, "
                "continuou)."
            )
        if nome == "proxima":
            return "Pronto: pulei para a proxima faixa."
        return "Pronto: voltei a faixa."
