"""Ferramenta ``avaliar_ativacao``: o senhor diz se a ultima ativacao foi com ele.

So marca a amostra de audio guardada NO PC para o aprendizado da palavra de ativacao
(``jarvis.assistants.aprendizado_ativacao``). Nao mexe em nada fora da pasta do Jarvis, por
isso fica sempre liberada.
"""

from __future__ import annotations

from jarvis.assistants import aprendizado_ativacao

NOME = "avaliar_ativacao"
MSG_DESLIGADO = "O aprendizado da palavra de ativação está desligado."


class AtivacaoTools:
    """Rotulo explicito do senhor para o modelo pessoal da palavra de ativacao."""

    TOOL_NAMES: tuple[str, ...] = (NOME,)

    def avaliar_ativacao(self, foi_comigo: bool) -> str:
        """Marca se a ULTIMA vez que o senhor ouviu o bip (palavra de ativacao) foi chamada dele.

        Use SO quando o senhor disser claramente: "nao te chamei", "foi a TV", "nao era com
        voce" (foi_comigo=False) ou "fui eu que te chamei", "isso foi comigo" (foi_comigo=True).
        Responda curto, sem explicar o aprendizado.

        Args:
            foi_comigo: True se a chamada foi do senhor; False se foi a TV ou outra pessoa.
        """
        coletor = aprendizado_ativacao.coletor_atual()
        if coletor is None:
            return MSG_DESLIGADO
        return coletor.avaliar(foi_comigo is True)
