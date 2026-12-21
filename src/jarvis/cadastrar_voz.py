"""Cadastro da voz do dono: depois dele, a palavra de ativacao so acorda o Jarvis com a sua voz.

Tudo fica no PC (``%APPDATA%\\Jarvis\\voz``). So o modelo de voz (26 MB) e baixado uma vez.

Uso (na pasta do Jarvis)::

    .\\.venv\\Scripts\\python.exe -m jarvis.cadastrar_voz das-gravacoes   # sem falar nada
    .\\.venv\\Scripts\\python.exe -m jarvis.cadastrar_voz gravar          # le 3 frases
    .\\.venv\\Scripts\\python.exe -m jarvis.cadastrar_voz testar          # fala 5 s e ve a nota
    .\\.venv\\Scripts\\python.exe -m jarvis.cadastrar_voz status | esquecer

``das-gravacoes`` usa o que o treino da palavra de ativacao ja gravou: a sua fala normal
(``gravacao_fala``) vira a impressao de voz, e a TV (``gravacao_tv``) calibra o limiar.
Depois de cadastrar, reinicie o Jarvis.
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import datetime
from pathlib import Path

import numpy as np

from jarvis.assistants import aprendizado_ativacao as ap
from jarvis.assistants import voz_dono as vd

FRASES = (
    "Jarvis, como vai estar o tempo hoje à tarde aqui em casa?",
    "Jarvis, abra o meu e-mail e leia a mensagem mais recente para mim.",
    "Jarvis, me lembre de alongar daqui a dez minutos, por favor.",
)
SEGUNDOS_POR_FRASE = 6.0
TRECHO_S = 2.5  # o mesmo tamanho que o portao julga (chamada + comeco do pedido)


def _clipes_de_fala(audio: np.ndarray) -> list[np.ndarray]:
    """Corta em trechos de ``TRECHO_S`` e fica so com os que tem fala suficiente."""
    passo = int(TRECHO_S * vd.TAXA)
    trechos = [audio[i : i + passo] for i in range(0, len(audio) - passo + 1, passo)]
    return [t for t in trechos if vd.segundos_de_fala(t) >= vd.MIN_FALA_S]


def _ler_pasta(raiz: Path, origem: str, ignorar: tuple[str, ...] = ()) -> list[np.ndarray]:
    pasta = raiz / "amostras" / ap.NEGATIVAS
    clipes: list[np.ndarray] = []
    for arquivo in sorted(pasta.glob(f"*_{origem}.wav")):
        if any(arquivo.name.startswith(prefixo) for prefixo in ignorar):
            continue
        try:
            clipes.extend(_clipes_de_fala(vd.pcm_para_float(ap.ler_wav(arquivo))))
        except Exception as erro:  # noqa: BLE001 - arquivo ruim: pula
            print(f"   (pulei {arquivo.name}: {erro})")
    return clipes


def calibrar_e_salvar(
    embutir: vd.Embutidor,
    dono: list[np.ndarray],
    outros: list[np.ndarray],
    pasta: Path,
    origem: str,
) -> tuple[float, str]:
    """Calibra com metade da fala do dono e salva a impressao feita com toda ela.

    Metade (pares) faz uma impressao provisoria; a outra metade e as outras vozes (TV) sao
    comparadas com ela. Assim o limiar e escolhido com fala que nao entrou na impressao.
    """
    if len(dono) < 2:
        raise SystemExit("Fala de menos para cadastrar (preciso de pelo menos 2 trechos).")
    embs_dono = [vd.impressao_de(embutir, c) for c in dono]
    provisoria = vd._unitario(np.mean(embs_dono[0::2], axis=0))
    notas_dono = [float(e @ provisoria) for e in embs_dono[1::2]]
    notas_outros = [float(vd.impressao_de(embutir, c) @ provisoria) for c in outros]
    limiar, motivo = vd.escolher_limiar(notas_dono, notas_outros)
    impressao = vd._unitario(np.mean(embs_dono, axis=0).astype(np.float32))
    vd.salvar(
        pasta,
        impressao,
        {
            "limiar": round(limiar, 3),
            "motivo": motivo,
            "origem": origem,
            "trechos_dono": len(dono),
            "trechos_outros": len(outros),
            "notas_dono": [round(n, 3) for n in sorted(notas_dono)],
            "notas_outros_max": round(max(notas_outros), 3) if notas_outros else None,
            "criado": datetime.now().isoformat(timespec="seconds"),
        },
    )
    return limiar, motivo


def _modelo(pasta: Path) -> vd.ModeloVoz:
    print("Conferindo o modelo de voz (na primeira vez baixa 26 MB)...", flush=True)
    try:
        return vd.ModeloVoz(vd.baixar_modelo(pasta))
    except vd.ErroVoz as erro:
        raise SystemExit(str(erro)) from erro


def _resumo(limiar: float, motivo: str, dono: int, outros: int) -> None:
    print(f"\nPronto. Impressão de voz feita com {dono} trechos da sua fala.")
    if outros:
        print(f"Limiar {limiar:.2f}: {motivo} ({outros} trechos de outras vozes).")
    else:
        print(f"Limiar {limiar:.2f} (padrão; não achei gravação de TV para calibrar).")
    print("Reinicie o Jarvis para valer. Para desligar: JARVIS_VOZ_DONO=0.")


def _das_gravacoes(pasta: Path, raiz: Path, ignorar: tuple[str, ...] = ()) -> int:
    dono = _ler_pasta(raiz, "gravacao_fala")
    outros = _ler_pasta(raiz, "gravacao_tv", ignorar)
    print(f"Achei {len(dono)} trechos da sua fala e {len(outros)} de TV em {raiz}.")
    if len(dono) < 6:
        print("Pouca fala gravada. Use: python -m jarvis.cadastrar_voz gravar")
        return 1
    limiar, motivo = calibrar_e_salvar(_modelo(pasta), dono, outros, pasta, "gravacao_fala")
    _resumo(limiar, motivo, len(dono), len(outros))
    return 0


def _microfone():  # pragma: no cover - depende da maquina
    from jarvis.treinar_ativacao import Microfone

    return Microfone()


def _gravar(pasta: Path, raiz: Path) -> int:  # pragma: no cover - depende do microfone
    modelo = _modelo(pasta)
    print("Feche o Jarvis antes (ele usa o mesmo microfone). Nada sai deste PC.")
    mic = _microfone()
    dono: list[np.ndarray] = []
    try:
        for i, frase in enumerate(FRASES, 1):
            print(f"\n[{i}/{len(FRASES)}] Em 2 segundos, leia em voz normal:\n   {frase}")
            time.sleep(2)
            print(">>> gravando", flush=True)
            audio = vd.pcm_para_float(mic.gravar(SEGUNDOS_POR_FRASE))
            achados = _clipes_de_fala(audio)
            print(f"   ok ({len(achados)} trechos com fala)")
            dono.extend(achados)
    finally:
        mic.fechar()
    outros = _ler_pasta(raiz, "gravacao_tv")
    limiar, motivo = calibrar_e_salvar(modelo, dono, outros, pasta, "gravar")
    _resumo(limiar, motivo, len(dono), len(outros))
    return 0


def _testar(pasta: Path) -> int:  # pragma: no cover - depende do microfone
    try:
        verificador = vd.VerificadorVoz.carregar(pasta)
    except vd.ErroVoz as erro:
        print(erro)
        return 1
    if verificador is None:
        print("Sem cadastro. Rode: python -m jarvis.cadastrar_voz das-gravacoes")
        return 1
    print("Feche o Jarvis antes. Em 2 segundos, fale por 5 segundos (ou deixe a TV falar).")
    time.sleep(2)
    mic = _microfone()
    try:
        print(">>> gravando", flush=True)
        audio = vd.pcm_para_float(mic.gravar(5.0))
    finally:
        mic.fechar()
    for i, trecho in enumerate(_clipes_de_fala(audio), 1):
        nota = verificador.nota(trecho)
        veredito = "o senhor" if nota is not None and nota >= verificador.limiar else "outra voz"
        print(f"   trecho {i}: nota {nota:.2f} (limiar {verificador.limiar:.2f}) -> {veredito}")
    return 0


def _status(pasta: Path) -> int:
    perfil = vd.ler_perfil(pasta)
    if not (pasta / vd.ARQUIVO_IMPRESSAO).is_file():
        print("Sem cadastro: a palavra de ativação acorda com qualquer voz.")
        return 0
    print(f"Cadastro em {pasta}")
    for chave in ("criado", "origem", "limiar", "motivo", "trechos_dono", "trechos_outros"):
        if chave in perfil:
            print(f"   {chave}: {perfil[chave]}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m jarvis.cadastrar_voz",
        description="Cadastra a voz do senhor: a palavra de ativação só acorda com ela.",
    )
    sub = parser.add_subparsers(dest="comando", required=True)
    das = sub.add_parser("das-gravacoes", help="usa a fala e a TV já gravadas no treino da palavra")
    das.add_argument(
        "--ignorar-tv",
        action="append",
        default=[],
        metavar="INICIO",
        help="pula gravações de TV cujo nome começa assim (ex.: 20261220-1802, era a sua voz)",
    )
    sub.add_parser("gravar", help="grava 3 frases lidas pelo senhor")
    sub.add_parser("testar", help="grava 5 s e mostra a nota de cada trecho")
    sub.add_parser("status", help="mostra o cadastro atual")
    sub.add_parser("esquecer", help="apaga o cadastro (volta a ouvir qualquer voz)")
    parser.add_argument("--pasta", type=Path, default=None, help=argparse.SUPPRESS)
    parser.add_argument("--amostras", type=Path, default=None, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    pasta = args.pasta or vd.pasta_padrao()
    raiz = args.amostras or ap.pasta_padrao()

    if args.comando == "status":
        return _status(pasta)
    if args.comando == "esquecer":
        print("Cadastro apagado." if vd.esquecer(pasta) else "Não havia cadastro.")
        return 0
    if args.comando == "testar":
        return _testar(pasta)
    if args.comando == "gravar":
        return _gravar(pasta, raiz)
    return _das_gravacoes(pasta, raiz, tuple(args.ignorar_tv))


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
