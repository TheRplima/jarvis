"""Treino da palavra de ativacao pessoal pelo terminal.

Uso (no PowerShell, na pasta do Jarvis):

    python -m jarvis.treinar_ativacao gravar      # grava chamadas, sua fala e a TV; treina
    python -m jarvis.treinar_ativacao treinar     # treina de novo com o que ja foi juntado
    python -m jarvis.treinar_ativacao relatorio   # quantas amostras, jeito de chamar, ultimo treino

Tudo fica em ``%APPDATA%\\Jarvis\\ativacao``. O Jarvis em uso continua juntando amostras e
treinando sozinho; este comando so da a largada (o modelo pessoal precisa de pelo menos
15 chamadas e 40 trechos sem a chamada).
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from jarvis.assistants import aprendizado_ativacao as ap
from jarvis.assistants import ativacao_pessoal

TOMADA_S = 4.0  # cada chamada: 1,5 s de preparo + a chamada + folga
PREPARO_S = 1.5
NIVEL_MINIMO = 0.02  # chamada mais baixa que isso: provavelmente nao foi dita


class Microfone:
    """Grava do microfone padrao em PCM16 mono 16 kHz (pyaudio, o mesmo do Jarvis)."""

    def __init__(self) -> None:
        try:
            import pyaudio
        except ImportError as erro:  # pragma: no cover - depende da maquina
            raise SystemExit("Precisa do PyAudio (o mesmo do modo voz do Jarvis).") from erro
        self._pa = pyaudio.PyAudio()
        self._fluxo = self._pa.open(
            format=pyaudio.paInt16,
            channels=1,
            rate=ap.TAXA,
            input=True,
            frames_per_buffer=ap.QUADRO,
        )

    def gravar(self, segundos: float, aviso_em: float | None = None, aviso: str = "") -> bytes:
        partes = []
        total = int(ap.TAXA * segundos / ap.QUADRO)
        avisar_no = None if aviso_em is None else int(ap.TAXA * aviso_em / ap.QUADRO)
        for i in range(total):
            if i == avisar_no:
                print(aviso, flush=True)
            partes.append(self._fluxo.read(ap.QUADRO, exception_on_overflow=False))
        return b"".join(partes)

    def fechar(self) -> None:
        self._fluxo.stop_stream()
        self._fluxo.close()
        self._pa.terminate()


def _gravar_chamadas(mic: Microfone, raiz: Path, vezes: int, frase: str) -> int:
    print(
        f'\n1) Chamadas: vou pedir {vezes} vezes. Quando aparecer AGORA, diga "{frase}" do seu '
        "jeito. Varie: normal, mais baixo, mais alto, de longe, com pressa, de outro canto da "
        "sala. Espere a proxima rodada antes de falar de novo.\n"
    )
    feitas = 0
    tentativas = 0
    while feitas < vezes and tentativas < vezes * 2:
        tentativas += 1
        print(f"[{feitas + 1}/{vezes}] prepare...", end=" ", flush=True)
        audio = mic.gravar(TOMADA_S, PREPARO_S, ">>> AGORA")
        if ap.nivel_rms(audio) < NIVEL_MINIMO / 4:
            print("   não ouvi nada, vamos repetir.")
            continue
        ap.salvar_amostra(raiz, ap.POSITIVAS, "gravacao", audio, {"alinhamento": "energia"})
        feitas += 1
        time.sleep(0.4)
    return feitas


def _gravar_trechos(mic: Microfone, raiz: Path, segundos: int, origem: str, texto: str) -> int:
    if segundos <= 0:
        return 0
    print(f"\n{texto} ({segundos} s). Começa em 3 segundos...", flush=True)
    time.sleep(3)
    print(">>> gravando", flush=True)
    audio = mic.gravar(float(segundos))
    pedaco = ap.CLIP_BYTES
    salvos = 0
    for inicio in range(0, len(audio) - pedaco + 1, pedaco):
        trecho = audio[inicio : inicio + pedaco]
        if ap.nivel_rms(trecho) >= ap.FUNDO_NIVEL_MIN / 2:
            ap.salvar_amostra(raiz, ap.NEGATIVAS, origem, trecho, {"alinhamento": "todas"})
            salvos += 1
    print(f"   {salvos} trechos guardados.")
    return salvos


def _treinar(raiz: Path) -> int:
    print("\nTreinando o modelo pessoal (alguns segundos a poucos minutos)...", flush=True)
    _modelo, relatorio = ap.treinar_pasta(raiz)
    print("Resultado:", relatorio.resumo())
    perfil_arquivo = raiz / ap.ARQUIVO_PERFIL
    try:
        perfil = json.loads(perfil_arquivo.read_text("utf-8"))
    except (OSError, ValueError):
        perfil = {}
    perfil["ultimo_treino"] = {
        "quando": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "resumo": relatorio.resumo(),
        "aprovado": relatorio.aprovado,
    }
    perfil["novas"] = 0
    raiz.mkdir(parents=True, exist_ok=True)
    perfil_arquivo.write_text(json.dumps(perfil, ensure_ascii=False, indent=1), "utf-8")
    if relatorio.aprovado:
        print("Pronto: o Jarvis em uso troca para o modelo novo em até 30 segundos.")
        return 0
    print("Ainda não deu para ativar. Grave mais chamadas (gravar --vezes 20 --fala 0 --tv 0).")
    return 1


def _relatorio(raiz: Path) -> int:
    contagem = ap.contar_amostras(raiz)
    print(f"Pasta: {raiz}")
    for rotulo, por_origem in contagem.items():
        detalhes = ", ".join(f"{o}: {n}" for o, n in sorted(por_origem.items())) or "nenhuma"
        print(f"  {rotulo}: {sum(por_origem.values())} ({detalhes})")
    modelo = raiz / ap.ARQUIVO_MODELO
    if modelo.exists():
        try:
            pessoal = ativacao_pessoal.ModeloPessoal.carregar(modelo)
            print(f"  modelo pessoal: pronto (limiar {pessoal.limiar:.2f}, {pessoal.info})")
        except ValueError as erro:
            print(f"  modelo pessoal: arquivo inválido ({erro})")
    else:
        print('  modelo pessoal: ainda não (usa o "Hey Jarvis" pronto enquanto isso)')
    try:
        perfil = json.loads((raiz / ap.ARQUIVO_PERFIL).read_text("utf-8"))
    except (OSError, ValueError):
        perfil = {}
    gaps = perfil.get("gaps") or []
    if gaps:
        media = sum(gaps) / len(gaps)
        print(f"  depois de chamar, o senhor emenda o pedido em {media:.1f} s, em média")
    inicios = perfil.get("inicios") or {}
    if inicios:
        print("  como costuma começar o pedido: " + ", ".join(list(inicios)[:8]))
    if perfil.get("ultimo_treino"):
        print(
            f"  último treino: {perfil['ultimo_treino'].get('quando')} - "
            f"{perfil['ultimo_treino'].get('resumo')}"
        )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m jarvis.treinar_ativacao",
        description="Treina a palavra de ativação com a voz do senhor (tudo fica no PC).",
    )
    sub = parser.add_subparsers(dest="comando", required=True)
    gravar = sub.add_parser("gravar", help="grava chamadas, fala e TV; depois treina")
    gravar.add_argument("--frase", default="Jarvis", help="como o senhor chama (padrão: Jarvis)")
    gravar.add_argument("--vezes", type=int, default=30, help="quantas chamadas gravar")
    gravar.add_argument("--fala", type=int, default=60, help="segundos de fala normal sua")
    gravar.add_argument("--tv", type=int, default=120, help="segundos de TV ligada")
    sub.add_parser("treinar", help="treina de novo com as amostras juntadas")
    sub.add_parser("relatorio", help="mostra amostras, jeito de chamar e o último treino")
    parser.add_argument("--pasta", type=Path, default=None, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    raiz = args.pasta or ap.pasta_padrao()

    if args.comando == "relatorio":
        return _relatorio(raiz)
    if args.comando == "treinar":
        return _treinar(raiz)
    print("Feche o Jarvis antes (ele usa o mesmo microfone). As gravações ficam só neste PC.")
    mic = Microfone()
    try:
        _gravar_chamadas(mic, raiz, max(1, min(args.vezes, 200)), args.frase)
        _gravar_trechos(
            mic,
            raiz,
            max(0, min(args.fala, 600)),
            "gravacao_fala",
            f'2) Sua fala SEM dizer "{args.frase}": leia algo em voz alta ou converse',
        )
        _gravar_trechos(
            mic,
            raiz,
            max(0, min(args.tv, 1200)),
            "gravacao_tv",
            "3) Ligue a TV (jornal, filme, documentário) e fique em silêncio",
        )
    finally:
        mic.fechar()
    return _treinar(raiz)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
