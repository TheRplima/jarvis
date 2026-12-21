"""Configuracao do Jarvis: variaveis de ambiente, .env do projeto, .env do usuario e preferencias.

Ordem de prioridade (a primeira fonte que tiver o valor ganha):

1. variaveis de ambiente do processo;
2. ``.env`` da pasta do projeto (modo desenvolvedor; nao existe no Jarvis instalado);
3. ``.env`` da pasta do usuario (``%APPDATA%\\Jarvis\\.env``), onde a janela de configuracao
   salva as chaves.

Para voz, nome, idioma, fone de ouvido e ambiente barulhento, se nenhuma das fontes acima
definir o valor, vale o que foi
escolhido na janela (``preferencias.json``) e, por fim, o padrao.

Quando o Jarvis roda congelado (instalador feito com PyInstaller, ``sys.frozen``), nao existe
pasta do projeto: o ``.env`` do projeto simplesmente nao e procurado e os logs vao para
``%APPDATA%\\Jarvis\\logs``.
"""

from __future__ import annotations

import io
import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import dotenv_values

from jarvis.errors import ConfigError

# Valores de exemplo que significam "a chave ainda nao foi colada".
_PLACEHOLDER_KEYS: frozenset[str] = frozenset(
    {
        "cole_sua_chave_aqui",
        "sua_chave_aqui",
        "sua-chave-aqui",
        "coloque_sua_chave_aqui",
        "your_api_key_here",
        "your-api-key",
        "changeme",
        "xxx",
    }
)

_MISSING_KEY_MESSAGE = (
    "Não encontrei a chave do Google (GEMINI_API_KEY), senhor. Abra o Jarvis pela janela "
    "(comando jarvis, sem --modo) para configurar a chave, ou copie o .env.example para .env e "
    "cole a sua chave do Google AI Studio (https://aistudio.google.com/apikey)."
)

LOG_NOME = "jarvis.log"

__all__ = [
    "PROJECT_ROOT",
    "ConfigError",
    "Settings",
    "congelado",
    "pasta_logs",
    "pasta_pacote",
    "raiz_projeto",
]


# ------------------------------------------------------------------ modo congelado
def congelado() -> bool:
    """True quando o Jarvis roda pelo instalador (PyInstaller define ``sys.frozen``)."""
    return bool(getattr(sys, "frozen", False))


def pasta_pacote() -> Path:
    """Pasta do pacote ``jarvis`` (onde ficam ``ui/orb.html``, ``ui/visuais``, ``ui/amostras``).

    Congelado, os arquivos de dados ficam em ``sys._MEIPASS/jarvis``; em desenvolvimento, na
    pasta deste arquivo.
    """
    if congelado():
        base = getattr(sys, "_MEIPASS", None)
        if base:
            return Path(base) / "jarvis"
        return Path(sys.executable).resolve().parent / "jarvis"
    return Path(__file__).resolve().parent


def raiz_projeto() -> Path:
    """Pasta do projeto (desenvolvimento) ou a pasta do programa instalado (congelado)."""
    if congelado():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def pasta_usuario() -> Path:
    """Pasta de dados do usuario (a mesma do ``preferencias.json``).

    Uma so implementacao: delega para ``armazenamento.pasta_usuario``.
    """
    from jarvis import armazenamento

    return armazenamento.pasta_usuario()


def pasta_logs() -> Path:
    """Pasta dos logs: ``%APPDATA%\\Jarvis\\logs`` congelado; ``logs`` do projeto em dev."""
    if congelado():
        return pasta_usuario() / "logs"
    return raiz_projeto() / "logs"


def _log_padrao() -> Path:
    return pasta_logs() / LOG_NOME


PROJECT_ROOT: Path = raiz_projeto()


# ------------------------------------------------------------------------ leitura
def _is_placeholder(key: str) -> bool:
    """Diz se a chave e vazia ou um texto de exemplo."""
    normalized = key.strip().strip("\"'").lower()
    return not normalized or normalized in _PLACEHOLDER_KEYS or normalized.startswith("<")


_YES: frozenset[str] = frozenset({"sim", "s", "true", "1", "yes", "y"})
# Limites do pre-buffer de voz (JARVIS_PREBUFFER_MS): 0 desliga; acima de 600 ms ele demora
# demais para comecar a falar.
PREBUFFER_MIN_MS = 0
PREBUFFER_MAX_MS = 600

# Chaves secretas: texto de exemplo conta como "nao definido" (passa para a proxima fonte).
_SEGREDOS: frozenset[str] = frozenset(
    {"GEMINI_API_KEY", "ELEVENLABS_API_KEY", "ELEVENLABS_VOICE_ID"}
)


def _ler_dotenv(caminho: Path | None) -> dict[str, str]:
    """Le um arquivo .env sem mexer em ``os.environ``; arquivo ausente/ilegivel = vazio."""
    if caminho is None:
        return {}
    from jarvis.armazenamento import ler_texto_env

    try:
        if not caminho.is_file():
            return {}
        valores = dotenv_values(stream=io.StringIO(ler_texto_env(caminho)))
    except (OSError, UnicodeDecodeError, ValueError):
        return {}
    from jarvis.cofre import revelar

    # Segredos gravados pela janela vem cifrados (DPAPI); texto puro volta igual.
    return {chave: revelar(valor) for chave, valor in valores.items() if isinstance(valor, str)}


class _Fontes:
    """Procura cada variavel nas fontes, na ordem de prioridade, tratando vazio como ausente."""

    def __init__(self, camadas: list[tuple[str, Mapping[str, str]]]) -> None:
        self._camadas = camadas

    def valor(self, nome: str, padrao: str = "") -> str:
        return self.origem(nome)[0] or padrao

    def origem(self, nome: str) -> tuple[str, str]:
        """Devolve (valor, nome da fonte) ou ("", "") se nenhuma fonte define."""
        for fonte, camada in self._camadas:
            bruto = camada.get(nome)
            if not isinstance(bruto, str):
                continue
            valor = bruto.strip()
            if not valor:
                continue
            if nome in _SEGREDOS and _is_placeholder(valor):
                continue
            return valor, fonte
        return "", ""

    def inteiro(self, nome: str, padrao: int, minimo: int, maximo: int) -> int:
        """Le um inteiro; valor invalido usa o padrao; fora da faixa e ajustado."""
        try:
            valor = int(self.valor(nome, str(padrao)))
        except ValueError:
            return padrao
        return max(minimo, min(maximo, valor))

    def decimal(self, nome: str, padrao: float, minimo: float, maximo: float) -> float:
        """Le um numero (aceita virgula); valor invalido usa o padrao; fora da faixa e ajustado."""
        try:
            valor = float(self.valor(nome, str(padrao)).replace(",", "."))
        except ValueError:
            return padrao
        if valor != valor:  # NaN
            return padrao
        return max(minimo, min(maximo, valor))


def _fontes(env_file: Path | None, env_usuario: Path | None) -> _Fontes:
    if env_file is not None:
        projeto = _ler_dotenv(env_file)
    elif congelado():
        projeto = {}  # instalado: nao existe .env de projeto
    else:
        projeto = _ler_dotenv(raiz_projeto() / ".env")
    if env_usuario is None:
        from jarvis import armazenamento

        env_usuario = armazenamento.caminho_env_usuario()
    usuario = _ler_dotenv(env_usuario)
    return _Fontes([("ambiente", dict(os.environ)), ("projeto", projeto), ("usuario", usuario)])


@dataclass(frozen=True)
class Settings:
    """Configuracoes imutaveis do Jarvis."""

    api_key: str = field(repr=False)  # nunca aparece em log/print; "" = ainda nao configurada
    text_model: str = "gemini-3.5-flash-lite"
    text_fallback_model: str = "gemini-flash-lite-latest"
    live_model: str = "gemini-3.1-flash-live-preview"
    voice: str = "Charon"
    # Idioma da conversa (TRAVADO; veja jarvis.idiomas). Padrao: portugues do Brasil.
    idioma: str = "pt-BR"
    # Ambiente barulhento (TV, gente conversando): microfone menos sensivel + portao de ruido.
    ambiente_barulhento: bool = False
    # Anti-eco forte: caixa de som perto do microfone (ele se ouvia). Surdo enquanto fala
    # (mesmo marcado "fone") e por mais tempo depois; comeco da fala menos sensivel.
    anti_eco: bool = False
    # Palavra de ativacao: so manda audio ao Google depois de "Hey Jarvis" (veja
    # jarvis.assistants.ativacao). Modelo: nome pronto do openWakeWord ou caminho de um .onnx.
    palavra_ativacao: bool = False
    modelo_ativacao: str = "hey_jarvis"
    # Contra disparo pela TV: nota minima, quadros de 80 ms seguidos acima dela e teto de
    # cada janela de conversa (fecha na primeira pausa depois disso).
    limiar_ativacao: float = 0.7
    seguidas_ativacao: int = 1
    janela_conversa_s: float = 15.0
    teto_conversa_s: float = 120.0
    bip_ativacao: bool = True  # bip curto quando ouve a palavra
    # Modelo pessoal (veja jarvis.assistants.aprendizado_ativacao): aprende a chamada do senhor
    # com o uso. Modo "pessoal" = ele decide sozinho (so "Jarvis"); "verificar" = o modelo
    # pronto dispara e o pessoal confirma. Limiar 0 = o que o treino escolheu.
    aprender_ativacao: bool = True
    modo_ativacao: str = "pessoal"
    limiar_pessoal: float = 0.0
    # Voz do dono (veja jarvis.assistants.voz_dono): com o cadastro feito, a palavra so acorda
    # o Jarvis se a voz for a do senhor (a TV nao). Limiar 0 = o calibrado no cadastro.
    voz_dono: bool = True
    limiar_voz: float = 0.0
    # Jeito de falar (veja jarvis.personalidades). Padrao: o mordomo.
    personalidade: str = "mordomo"
    user_name: str = ""  # opcional: "assistente pessoal do <nome>"; vazio = generico
    # Vault do Obsidian da memoria de longo prazo (JARVIS_VAULT); vazio = vault aberto no
    # Obsidian (veja jarvis.memoria).
    vault_memoria: str = ""
    # Voz opcional do ElevenLabs: com chave + voz preenchidas, o Jarvis fala com ela.
    elevenlabs_api_key: str = field(default="", repr=False)
    elevenlabs_voice_id: str = ""
    elevenlabs_model: str = "eleven_flash_v2_5"
    elevenlabs_pausado: bool = False  # a pessoa escolheu "voz do Google" na engrenagem
    # Silencio (ms) que encerra a sua fala: menor = responde mais rapido, mas pode cortar pausas.
    silence_ms: int = 500
    # Pre-buffer (ms) no comeco de cada fala: junta um pouco de audio antes de tocar, para a voz
    # nao "engasgar" quando a internet entrega os pedacos de forma irregular. 0 desliga.
    audio_prebuffer_ms: int = 160
    # Com fone de ouvido, o microfone fica aberto enquanto ele fala: da para interromper.
    headphones: bool = False
    # Visual da janela do orb forcado pelo .env (ex.: "reator"); vazio = usa a preferencia salva.
    visual: str = ""
    tool_timeout_s: float = 20.0
    # Depois que o senhor termina de falar: sem NADA do modelo nesse tempo = aviso de internet
    # e reconexao (acao em andamento nao conta como silencio).
    resposta_timeout_s: float = 12.0
    # Log detalhado (o que o senhor disse, o que ele respondeu, cada acao com argumentos,
    # resultado e tempo). Ligado ao rodar pelo codigo; no instalador so com
    # JARVIS_LOG_DETALHADO=1.
    log_detalhado: bool = False
    delete_timeout_s: float = 120.0
    project_root: Path = field(default_factory=raiz_projeto)
    log_file: Path = field(default_factory=_log_padrao)
    # De onde veio a GEMINI_API_KEY: "ambiente", "projeto", "usuario" ou "" (sem chave).
    api_key_source: str = ""

    @classmethod
    def from_env(
        cls,
        env_file: Path | None = None,
        *,
        exigir_chave: bool = True,
        env_usuario: Path | None = None,
        preferencias_arquivo: Path | None = None,
    ) -> Settings:
        """Carrega as configuracoes de todas as fontes (veja a docstring do modulo).

        Nao altera ``os.environ``: carregar de novo depois de salvar uma chave nova pega a
        chave nova.

        Args:
            env_file: .env do projeto; None usa o ``.env`` da raiz do projeto (nenhum, se
                congelado).
            exigir_chave: True (modos voz/texto) levanta ConfigError sem chave; False (modo
                orb) devolve ``api_key=""`` para a janela abrir e pedir a chave.
            env_usuario: .env do usuario; None usa ``%APPDATA%\\Jarvis\\.env``.
            preferencias_arquivo: preferencias.json; None usa o caminho padrao.

        Returns:
            Settings preenchido.

        Raises:
            ConfigError: sem GEMINI_API_KEY (ou texto de exemplo) e ``exigir_chave`` True.
        """
        from jarvis import idiomas, personalidades, vozes
        from jarvis.ui import preferencias

        fontes = _fontes(env_file, env_usuario)
        prefs = preferencias.carregar(preferencias_arquivo)
        api_key, origem = fontes.origem("GEMINI_API_KEY")
        if not api_key and exigir_chave:
            raise ConfigError(_MISSING_KEY_MESSAGE)

        voz = fontes.valor("JARVIS_VOZ")
        if not voz:
            salva = prefs.get(preferencias.CHAVE_VOZ)
            voz = salva if vozes.voz_valida(salva) else cls.voice
        nome = fontes.valor("JARVIS_NOME_USUARIO")
        if not nome:
            salvo = prefs.get(preferencias.CHAVE_NOME)
            nome = (
                salvo.strip() if isinstance(salvo, str) and preferencias.nome_valido(salvo) else ""
            )
        idioma_env = fontes.valor("JARVIS_IDIOMA")
        idioma = idiomas.normalizar(
            idioma_env
            if idiomas.idioma_valido(idioma_env)
            else prefs.get(preferencias.CHAVE_IDIOMA)
        )
        perso_env = fontes.valor("JARVIS_PERSONALIDADE")
        personalidade = personalidades.normalizar(
            perso_env
            if personalidades.personalidade_valida(perso_env)
            else prefs.get(preferencias.CHAVE_PERSONALIDADE)
        )
        eco_env = fontes.valor("JARVIS_ANTI_ECO")
        if eco_env:
            anti_eco = eco_env.lower() in _YES
        else:
            anti_eco = prefs.get(preferencias.CHAVE_ANTI_ECO) is True
        barulho_env = fontes.valor("JARVIS_AMBIENTE_BARULHENTO")
        if barulho_env:
            barulho = barulho_env.lower() in _YES
        else:
            barulho = prefs.get(preferencias.CHAVE_BARULHO) is True
        ativacao_env = fontes.valor("JARVIS_PALAVRA_ATIVACAO")
        if ativacao_env:
            ativacao = ativacao_env.lower() in _YES
        else:
            ativacao = prefs.get(preferencias.CHAVE_ATIVACAO) is True
        bip_env = fontes.valor("JARVIS_BIP_ATIVACAO")
        bip = bip_env.lower() in _YES if bip_env else cls.bip_ativacao
        aprender_env = fontes.valor("JARVIS_APRENDER_ATIVACAO")
        aprender = aprender_env.lower() in _YES if aprender_env else cls.aprender_ativacao
        modo_ativacao = fontes.valor("JARVIS_ATIVACAO_MODO", cls.modo_ativacao).strip().lower()
        if modo_ativacao not in ("pessoal", "verificar"):
            modo_ativacao = cls.modo_ativacao
        voz_dono_env = fontes.valor("JARVIS_VOZ_DONO")
        voz_dono = voz_dono_env.lower() in _YES if voz_dono_env else cls.voz_dono
        fone_env = fontes.valor("JARVIS_FONE")
        if fone_env:
            fone = fone_env.lower() in _YES
        else:
            fone = prefs.get(preferencias.CHAVE_FONE) is True

        return cls(
            api_key=api_key,
            text_model=fontes.valor("GEMINI_MODEL", cls.text_model),
            text_fallback_model=fontes.valor("GEMINI_MODEL_RESERVA", cls.text_fallback_model),
            live_model=fontes.valor("GEMINI_LIVE_MODEL", cls.live_model),
            voice=voz,
            user_name=nome,
            vault_memoria=fontes.valor("JARVIS_VAULT"),
            idioma=idioma,
            ambiente_barulhento=barulho,
            anti_eco=anti_eco,
            palavra_ativacao=ativacao,
            modelo_ativacao=fontes.valor("JARVIS_MODELO_ATIVACAO", cls.modelo_ativacao),
            limiar_ativacao=fontes.decimal(
                "JARVIS_LIMIAR_ATIVACAO", cls.limiar_ativacao, 0.1, 0.95
            ),
            seguidas_ativacao=fontes.inteiro(
                "JARVIS_ATIVACAO_SEGUIDAS", cls.seguidas_ativacao, 1, 6
            ),
            janela_conversa_s=fontes.decimal(
                "JARVIS_JANELA_CONVERSA_S", cls.janela_conversa_s, 5.0, 120.0
            ),
            teto_conversa_s=fontes.decimal(
                "JARVIS_TETO_CONVERSA_S", cls.teto_conversa_s, 30.0, 1800.0
            ),
            bip_ativacao=bip,
            aprender_ativacao=aprender,
            modo_ativacao=modo_ativacao,
            limiar_pessoal=fontes.decimal("JARVIS_LIMIAR_PESSOAL", cls.limiar_pessoal, 0.0, 0.95),
            voz_dono=voz_dono,
            limiar_voz=fontes.decimal("JARVIS_LIMIAR_VOZ", cls.limiar_voz, 0.0, 0.9),
            personalidade=personalidade,
            elevenlabs_api_key=fontes.valor("ELEVENLABS_API_KEY"),
            elevenlabs_voice_id=fontes.valor("ELEVENLABS_VOICE_ID"),
            elevenlabs_model=fontes.valor("ELEVENLABS_MODEL", cls.elevenlabs_model),
            silence_ms=fontes.inteiro("JARVIS_SILENCIO_MS", cls.silence_ms, 200, 2000),
            audio_prebuffer_ms=fontes.inteiro(
                "JARVIS_PREBUFFER_MS", cls.audio_prebuffer_ms, PREBUFFER_MIN_MS, PREBUFFER_MAX_MS
            ),
            headphones=fone,
            elevenlabs_pausado=prefs.get(preferencias.CHAVE_FONTE_VOZ) == "google",
            visual=fontes.valor("JARVIS_VISUAL").lower().replace(" ", ""),
            resposta_timeout_s=fontes.decimal(
                "JARVIS_RESPOSTA_TIMEOUT_S", cls.resposta_timeout_s, 3.0, 120.0
            ),
            log_detalhado=fontes.valor("JARVIS_LOG_DETALHADO", "" if congelado() else "1")
            in ("1", "true", "sim", "on"),
            api_key_source=origem,
        )

    @property
    def has_api_key(self) -> bool:
        """True quando existe uma GEMINI_API_KEY (de qualquer fonte)."""
        return bool(self.api_key)

    @property
    def elevenlabs_configurado(self) -> bool:
        """True quando a chave e a voz do ElevenLabs existem (ligadas ou nao)."""
        return bool(self.elevenlabs_api_key and self.elevenlabs_voice_id)

    @property
    def uses_elevenlabs(self) -> bool:
        """True quando o ElevenLabs esta configurado e a pessoa nao escolheu a voz do Google."""
        return self.elevenlabs_configurado and not self.elevenlabs_pausado
