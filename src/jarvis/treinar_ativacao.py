"""Treino da palavra de ativacao pessoal pelo terminal.

Uso (no PowerShell, na pasta do Jarvis, com o Jarvis FECHADO):

    .\\.venv\\Scripts\\python.exe -m jarvis.treinar_ativacao gravar     # grava tudo e treina
    .\\.venv\\Scripts\\python.exe -m jarvis.treinar_ativacao treinar    # treina de novo
    .\\.venv\\Scripts\\python.exe -m jarvis.treinar_ativacao relatorio  # amostras e ultimo treino
    .\\.venv\\Scripts\\python.exe -m jarvis.treinar_ativacao recomecar  # guarda as amostras
                                                                       # antigas de lado

A gravacao e CONTINUA: o microfone fica aberto e um numero aparece a cada 3,5 s; o senhor diz a
palavra uma vez a cada numero. Depois o programa acha cada fala sozinho pela energia do som
(nao importa se o senhor falou um pouco antes ou depois do numero).

Etapas: (1) a chamada; (2) palavras PARECIDAS e outras palavras curtas, com pausa (ensina que
"palavra curta depois de silencio" nao basta); (3) o senhor falando normalmente; (4) TV.
Tudo fica em ``%APPDATA%\\Jarvis\\ativacao``. O Jarvis em uso continua juntando amostras e
treinando sozinho; este comando so da a largada.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

import numpy as np

from jarvis.assistants import aprendizado_ativacao as ap
from jarvis.assistants import ativacao_pessoal

INTERVALO_S = 3.5  # um numero (uma fala) a cada 3,5 s: o trecho de 3 s nao pega a anterior
PISO_FALA = 80.0  # RMS minimo de um quadro de fala (no PC do senhor, a sala fica em 0 a 10)
INICIO_S = 2.0  # silencio antes do primeiro numero (o som da sala)
FOLGA_FIM_QUADROS = 3  # o trecho termina 240 ms depois do fim da fala
MIN_QUADROS, MAX_QUADROS = 2, 20  # fala de 0,16 s a 1,6 s
JUNTAR_QUADROS = 3  # pausas menores que 240 ms fazem parte da mesma fala

PARECIDAS = (
    "Jardim", "Jair", "Travis", "Marvin", "Davi", "Jarbas", "Paris", "jaqueta", "Carlos",
    "serviço", "Alexa", "Márcia", "vírus", "garrafa", "Chaves", "Jarra", "amigo", "oi",
    "Gervásio", "Jasmim", "Narciso", "Mateus", "abre", "toca", "liga", "Arthur", "Lucas",
    "olá", "jardineiro", "Jarvinha",
)  # fmt: skip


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

    def gravar(self, segundos: float, avisos: dict[float, str] | None = None) -> bytes:
        """Grava ``segundos``; mostra cada aviso quando a gravacao chega no tempo dele."""
        por_quadro = {int(t * ap.TAXA / ap.QUADRO): txt for t, txt in (avisos or {}).items()}
        partes = []
        for i in range(int(ap.TAXA * segundos / ap.QUADRO)):
            if i in por_quadro:
                print(por_quadro[i], flush=True)
            partes.append(self._fluxo.read(ap.QUADRO, exception_on_overflow=False))
        return b"".join(partes)

    def fechar(self) -> None:
        self._fluxo.stop_stream()
        self._fluxo.close()
        self._pa.terminate()


def achar_falas(pcm: np.ndarray) -> list[tuple[int, int]]:
    """Trechos de fala ``(quadro inicial, quadro final)`` numa gravacao continua.

    Fala = quadros de 80 ms bem acima do som da sala (4x o quarto mais quieto), com pausas
    curtas juntadas, entre 0,16 s e 1,6 s. Microfone com supressao de ruido entrega silencio
    quase zero entre as falas: o piso minimo (``PISO_FALA``) e baixo para nao perder a
    chamada dita mais baixo.
    """
    quadros = len(pcm) // ap.QUADRO
    if quadros == 0:
        return []
    blocos = pcm[: quadros * ap.QUADRO].astype(np.float32).reshape(quadros, ap.QUADRO)
    rms = np.sqrt(np.mean(blocos * blocos, axis=1))
    sala = float(np.quantile(rms, 0.25))
    acima = rms > max(sala * 4.0, PISO_FALA)
    falas: list[tuple[int, int]] = []
    inicio = fim = -1
    for i, alto in enumerate(acima):
        if not alto:
            continue
        if inicio >= 0 and i - fim <= JUNTAR_QUADROS:
            fim = i
            continue
        if inicio >= 0:
            falas.append((inicio, fim))
        inicio = fim = i
    if inicio >= 0:
        falas.append((inicio, fim))
    return [(a, b) for a, b in falas if MIN_QUADROS <= b - a + 1 <= MAX_QUADROS]


def falas_por_aviso(pcm: np.ndarray, avisos_s: list[float]) -> list[tuple[int, int]]:
    """Uma fala por numero mostrado: o trecho mais alto perto do aviso.

    Mais seguro que so a energia: com controle automatico de ganho (o volume do microfone
    sobe e desce sozinho), uma respiracao ou um eco grudam na fala e ela fica longa demais, ou
    a chamada dita baixinho some. Aqui, para cada numero, procura do aviso menos 1 s ate o
    proximo aviso: o pico de energia e a fala, e ela acaba quando o som fica 3 quadros abaixo
    do piso (no maximo 1,2 s depois do pico).
    """
    quadros = len(pcm) // ap.QUADRO
    if quadros == 0:
        return []
    blocos = pcm[: quadros * ap.QUADRO].astype(np.float32).reshape(quadros, ap.QUADRO)
    rms = np.sqrt(np.mean(blocos * blocos, axis=1))
    piso = max(float(np.quantile(rms, 0.25)) * 4.0, PISO_FALA)
    por_s = ap.TAXA / ap.QUADRO
    falas: list[tuple[int, int]] = []
    ultimo_fim = -1
    for t in avisos_s:
        a = max(int((t - 1.0) * por_s), ultimo_fim + 1)
        b = min(int((t + INTERVALO_S - 0.3) * por_s), quadros)
        if b - a < MIN_QUADROS:
            continue
        pico = a + int(np.argmax(rms[a:b]))
        if rms[pico] < piso:
            continue  # nada dito neste numero
        inicio = pico
        while inicio > a and rms[inicio - 1] >= piso:
            inicio -= 1
        fim, quietos = pico, 0
        for i in range(pico + 1, min(pico + 15, quadros)):
            if rms[i] >= piso:
                fim, quietos = i, 0
            else:
                quietos += 1
                if quietos >= JUNTAR_QUADROS:
                    break
        falas.append((inicio, fim))
        ultimo_fim = fim
    return falas


def recortar(pcm: np.ndarray, falas: list[tuple[int, int]]) -> list[bytes]:
    """Um trecho de 3 s por fala, terminando logo depois dela (como o detector ao vivo)."""
    tamanho = ap.CLIP_BYTES // 2
    trechos = []
    for _inicio, fim in falas:
        final = min(len(pcm), (fim + 1 + FOLGA_FIM_QUADROS) * ap.QUADRO)
        comeco = final - tamanho
        if comeco < 0:
            continue
        trechos.append(pcm[comeco:final].tobytes())
    return trechos


def _gravar_falas(
    mic: Microfone, palavras: list[str], titulo: str, instrucao: str, bruta: Path | None = None
) -> list[bytes]:
    print(f"\n{titulo}\n{instrucao}")
    print("Começa em 3 segundos. Fique em silêncio até aparecer o primeiro número.", flush=True)
    time.sleep(3)
    avisos = {
        INICIO_S + i * INTERVALO_S: f"  [{i + 1}/{len(palavras)}]  {palavra}"
        for i, palavra in enumerate(palavras)
    }
    bruto = mic.gravar(INICIO_S + len(palavras) * INTERVALO_S + 1.0, avisos)
    tempos = sorted(avisos)
    if bruta is not None:  # a gravacao inteira fica guardada (da para recortar de novo)
        ap.gravar_wav(bruta, bruto)
    pcm = np.frombuffer(bruto, dtype=np.int16)
    trechos = recortar(pcm, falas_por_aviso(pcm, tempos))
    print(f"   achei {len(trechos)} falas de {len(palavras)}.")
    if len(trechos) < len(palavras) * 0.7:
        print("   Poucas falas: fale um pouco mais alto ou mais perto do microfone.")
    return trechos


def _bruta(raiz: Path, nome: str) -> Path:
    return raiz / "gravacoes" / f"{nome}-{datetime.now():%Y%m%d-%H%M%S}.wav"


def _gravar_chamadas(mic: Microfone, raiz: Path, vezes: int, frase: str) -> int:
    if vezes <= 0:
        return 0
    trechos = _gravar_falas(
        mic,
        [frase] * vezes,
        f'1) A chamada: diga "{frase}" UMA vez a cada número que aparecer.',
        "   Varie de vez em quando: normal, mais baixo, mais alto, com pressa, chamando de "
        "longe.\n   Entre um número e outro, silêncio.",
        _bruta(raiz, "chamadas"),
    )
    for trecho in trechos:
        ap.salvar_amostra(raiz, ap.POSITIVAS, "gravacao", trecho, {"alinhamento": "fim"})
    return len(trechos)


def _gravar_parecidas(mic: Microfone, raiz: Path, vezes: int, frase: str) -> int:
    if vezes <= 0:
        return 0
    palavras = [PARECIDAS[i % len(PARECIDAS)] for i in range(vezes)]
    trechos = _gravar_falas(
        mic,
        palavras,
        f"2) Palavras parecidas: diga a palavra que aparecer, no mesmo tom da chamada. "
        f'NÃO diga "{frase}".',
        "   Isso ensina que uma palavra curta depois de silêncio não é a chamada.",
        _bruta(raiz, "parecidas"),
    )
    for trecho in trechos:
        ap.salvar_amostra(
            raiz, ap.NEGATIVAS, "gravacao_parecidas", trecho, {"alinhamento": "todas"}
        )
    return len(trechos)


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


def _dica(relatorio: ativacao_pessoal.Relatorio) -> str:
    comando = r".\.venv\Scripts\python.exe -m jarvis.treinar_ativacao gravar"
    if "poucas amostras" in relatorio.motivo or "chamadas" in relatorio.motivo:
        return f"Grave mais chamadas: {comando} --parecidas 0 --fala 0 --tv 0"
    return (
        "Ele confundiu áudio sem a chamada com ela. Grave mais exemplos SEM a chamada: "
        f"{comando} --vezes 0 --parecidas 30 --fala 120 --tv 180"
    )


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
    print("Ainda não deu para ativar. " + _dica(relatorio))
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


def _recomecar(raiz: Path) -> int:
    """Guarda as amostras e o modelo atuais numa pasta ao lado (nada e apagado)."""
    if not raiz.exists():
        print("Não há amostras ainda.")
        return 0
    destino = raiz.parent / f"ativacao-antiga-{datetime.now():%Y%m%d-%H%M%S}"
    raiz.rename(destino)
    print(f"As amostras antigas foram para {destino}. Pode gravar do zero.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m jarvis.treinar_ativacao",
        description="Treina a palavra de ativação com a voz do senhor (tudo fica no PC).",
    )
    sub = parser.add_subparsers(dest="comando", required=True)
    gravar = sub.add_parser("gravar", help="grava chamadas, parecidas, fala e TV; depois treina")
    gravar.add_argument("--frase", default="Jarvis", help="como o senhor chama (padrão: Jarvis)")
    gravar.add_argument("--vezes", type=int, default=40, help="quantas chamadas gravar")
    gravar.add_argument("--parecidas", type=int, default=30, help="quantas palavras parecidas")
    gravar.add_argument("--fala", type=int, default=120, help="segundos da sua fala normal")
    gravar.add_argument("--tv", type=int, default=180, help="segundos de TV ligada")
    sub.add_parser("treinar", help="treina de novo com as amostras juntadas")
    sub.add_parser("relatorio", help="mostra amostras, jeito de chamar e o último treino")
    sub.add_parser("recomecar", help="guarda as amostras atuais de lado e começa do zero")
    parser.add_argument("--pasta", type=Path, default=None, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    raiz = args.pasta or ap.pasta_padrao()

    if args.comando == "relatorio":
        return _relatorio(raiz)
    if args.comando == "treinar":
        return _treinar(raiz)
    if args.comando == "recomecar":
        return _recomecar(raiz)
    print("Feche o Jarvis antes (ele usa o mesmo microfone). As gravações ficam só neste PC.")
    mic = Microfone()
    try:
        _gravar_chamadas(mic, raiz, max(0, min(args.vezes, 200)), args.frase)
        _gravar_parecidas(mic, raiz, max(0, min(args.parecidas, 200)), args.frase)
        _gravar_trechos(
            mic,
            raiz,
            max(0, min(args.fala, 600)),
            "gravacao_fala",
            f'3) Sua fala SEM dizer "{args.frase}": leia algo em voz alta ou converse',
        )
        _gravar_trechos(
            mic,
            raiz,
            max(0, min(args.tv, 1200)),
            "gravacao_tv",
            "4) Ligue a TV (jornal, filme, documentário) e fique em silêncio",
        )
    finally:
        mic.fechar()
    return _treinar(raiz)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
