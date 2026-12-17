"""Idioma da conversa: o Jarvis fica TRAVADO num idioma so (padrao: portugues do Brasil).

Os modelos de audio nativo do Gemini Live detectam o idioma sozinhos. Com sotaque, barulho ou
uma palavra parecida com outra lingua, ele "adivinhava" errado e respondia em espanhol ou
ingles. Aqui ficam as 4 opcoes da engrenagem e os textos que prendem o modelo no idioma
escolhido (instrucao de sistema e dica para o reconhecimento da fala).
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Idioma:
    """Um idioma que o Jarvis sabe usar.

    Attributes:
        codigo: codigo BCP-47 salvo nas preferencias e mandado ao reconhecimento de fala.
        rotulo: nome mostrado na engrenagem.
        nome_ingles: nome do idioma na instrucao "RESPOND IN ..." (o formato que o Google
            recomenda para fixar o idioma dos modelos de audio nativo).
        regra: regra curta, no proprio idioma, sobre como falar.
    """

    codigo: str
    rotulo: str
    nome_ingles: str
    regra: str


IDIOMA_PADRAO = "pt-BR"

IDIOMAS: dict[str, Idioma] = {
    "pt-BR": Idioma(
        "pt-BR",
        "Português (Brasil)",
        "BRAZILIAN PORTUGUESE (pt-BR)",
        'Use "voce", "seu", "arquivo", "tela", "celular". Nunca use portugues de Portugal '
        '("vos", "vosso", "ficheiro", "ecra", "telemovel", "estou a").',
    ),
    "pt-PT": Idioma(
        "pt-PT",
        "Português (Portugal)",
        "EUROPEAN PORTUGUESE (pt-PT)",
        'Use o portugues de Portugal: "ficheiro", "ecra", "telemovel", "estou a fazer".',
    ),
    "es-ES": Idioma(
        "es-ES",
        "Español",
        "SPANISH (es-ES)",
        'Habla siempre en espanol. Llama al usuario "senor".',
    ),
    "en-US": Idioma(
        "en-US",
        "English",
        "ENGLISH (en-US)",
        'Always speak English. Address the user as "sir".',
    ),
}


def idioma_valido(codigo: object) -> bool:
    """True quando ``codigo`` e um dos idiomas da lista (comparacao exata)."""
    return isinstance(codigo, str) and codigo in IDIOMAS


def normalizar(codigo: object) -> str:
    """Devolve o codigo se for valido; qualquer outra coisa vira o padrao (pt-BR)."""
    return codigo if isinstance(codigo, str) and codigo in IDIOMAS else IDIOMA_PADRAO


def idioma(codigo: object) -> Idioma:
    """O ``Idioma`` do codigo (ou o padrao, se o codigo nao valer)."""
    return IDIOMAS[normalizar(codigo)]


def trava(codigo: object) -> str:
    """Bloco de instrucao que prende o modelo no idioma escolhido.

    Vai no comeco E no fim da instrucao de sistema: o modelo de audio nativo segue melhor uma
    regra repetida nas pontas.
    """
    alvo = idioma(codigo)
    nome = alvo.nome_ingles
    return (
        f"RESPOND IN {nome}. YOU MUST RESPOND UNMISTAKABLY IN {nome}.\n"
        f"The user ALWAYS speaks {nome}. Interpret everything you hear as {nome}, even with an "
        "accent, noise or a word that sounds like another language. Never guess another "
        "language and never switch languages, not even if asked: only the Jarvis settings "
        "change the language. If you did not understand, ask the user to repeat, in "
        f"{nome}."
    )


def lista_para_janela() -> list[dict[str, str]]:
    """``[{id, rotulo}]`` na ordem da engrenagem (pt-BR primeiro)."""
    return [{"id": i.codigo, "rotulo": i.rotulo} for i in IDIOMAS.values()]
