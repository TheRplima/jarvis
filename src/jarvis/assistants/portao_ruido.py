"""Portao de ruido do microfone (modo "ambiente barulhento").

Com TV ligada, gente conversando ou ventilador, o detector de fala do Google achava que era o
senhor falando e o Jarvis respondia ao ambiente. O portao manda SILENCIO enquanto o som fica
perto do ruido de fundo e so deixa passar quando aparece uma voz bem mais alta que ele.

Como funciona:
- aprende o ruido de fundo (o "piso") o tempo todo: sobe devagar (uma TV ligada direto vira
  "fundo" em poucos segundos) e desce rapido (a fala, que vai e volta, quase nao mexe nele);
- abre quando o volume passa de ``max(LIMIAR_MIN, piso * FATOR)``;
- fica aberto ``SEGURA_S`` depois do ultimo pedaco alto (nao corta o fim das palavras);
- ao abrir, manda tambem os ultimos ``PRE_S`` segundos guardados (nao corta o comeco).
"""

from __future__ import annotations

from collections import deque

# Volume normalizado (0..1, o mesmo de observer.pcm_level). Fala normal perto do microfone
# fica bem acima disso; TV ao fundo, abaixo.
LIMIAR_MIN = 0.012
# Quantas vezes acima do ruido de fundo a voz precisa estar para abrir o portao.
FATOR = 3.0
# Segundos que o portao fica aberto depois do ultimo pedaco alto.
SEGURA_S = 0.7
# Segundos de audio guardados para nao cortar o comeco da fala.
PRE_S = 0.25
# Velocidade com que o piso acompanha o ruido (sobe devagar, desce rapido). Com pedacos de
# 32 ms, _SUBIDA = 0.01 leva uns 3 s para "aprender" um barulho constante.
_SUBIDA = 0.01
_DESCIDA = 0.2
_PISO_MAX = 0.2


class PortaoRuido:
    """Decide, pedaco a pedaco, o que vai para o Google: a voz ou silencio.

    Args:
        segundos_por_pedaco: duracao de cada bloco do microfone (ex.: 512 / 16000).
    """

    def __init__(self, segundos_por_pedaco: float) -> None:
        passo = max(segundos_por_pedaco, 1e-3)
        self._segura = max(1, round(SEGURA_S / passo))
        self._pre: deque[bytes] = deque(maxlen=max(1, round(PRE_S / passo)))
        self._piso = LIMIAR_MIN / FATOR
        self._restante = 0  # pedacos que o portao ainda fica aberto

    @property
    def aberto(self) -> bool:
        return self._restante > 0

    @property
    def piso(self) -> float:
        return self._piso

    def processar(self, dados: bytes, nivel: float) -> list[bytes]:
        """Recebe um pedaco do microfone e devolve o que enviar (na ordem).

        Args:
            dados: PCM16 do microfone.
            nivel: volume do pedaco (0..1).

        Returns:
            Fechado: ``[silencio]`` do mesmo tamanho. Abrindo agora: o audio guardado e o
            pedaco atual. Aberto: ``[dados]``.
        """
        nivel = float(nivel)
        if nivel != nivel:  # NaN
            nivel = 0.0
        nivel = min(max(nivel, 0.0), 1.0)
        limiar = max(LIMIAR_MIN, self._piso * FATOR)
        alto = nivel >= limiar
        taxa = _SUBIDA if nivel > self._piso else _DESCIDA
        self._piso = min(_PISO_MAX, self._piso + (nivel - self._piso) * taxa)
        if alto:
            abrindo = self._restante == 0
            self._restante = self._segura
            if abrindo:
                guardado = list(self._pre)
                self._pre.clear()
                return [*guardado, dados]
            return [dados]
        if self._restante > 0:
            self._restante -= 1
            return [dados]
        # Fechado: guarda o pedaco para o comeco da proxima fala.
        self._pre.append(dados)
        return [bytes(len(dados))]

    def reiniciar(self) -> None:
        """Fecha o portao e esquece o audio guardado (ex.: botao de mudo, Jarvis falando)."""
        self._restante = 0
        self._pre.clear()
