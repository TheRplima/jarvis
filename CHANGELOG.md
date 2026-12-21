# Changelog

Todas as mudanças importantes do Jarvis ficam registradas aqui.

O formato segue o [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/) e o projeto usa
[Versionamento Semântico](https://semver.org/lang/pt-BR/). O dia a dia do desenvolvimento está
em [docs/DIARIO.md](docs/DIARIO.md).

## [Não lançado] - fork TheRplima

### Adicionado

- **Modo Pilot**: o Jarvis clica, digita e aperta teclas no PC pelo senhor. Liga por voz
  ("liga o modo pilot"), com a permissão "Modo Pilot" ligada na engrenagem (desligada por
  padrão), e desliga sozinho depois de 5 minutos parado; um selo "modo pilot · Esc 2x para
  parar" fica no topo da janela. O próprio Gemini Live pilota com quatro ações novas:
  `pilot_ver_janela` (controles da janela numerados, pela UI Automation do Windows),
  `pilot_clicar`, `pilot_digitar` e `pilot_teclas`, mais `modo_pilot` para ligar/desligar.
  Travas no código: Esc duas vezes para e desliga; mexer o mouse entre duas ações para; no
  máximo 30 ações por fala; nunca digita em campo de senha; nunca lê nem age em terminal,
  PowerShell, Executar, Registro, Gerenciador de Tarefas, cofres de senha, editores de código e
  na janela do Jarvis; atalhos com a tecla Windows recusados; clicar em excluir/enviar/comprar/
  pagar/instalar/aceitar, Enter que envia mensagem, Alt+F4, Ctrl+W e Delete pedem o "Sim" numa
  janela do Windows; digitar no navegador depois de ler arquivo ou outra janela também pede.
  O que aparece na janela conta como conteúdo de fora (a barreira contra prompt injection vale)
  e ligar o modo depois de ler conteúdo de fora é recusado. Não pode ser agendado. Precisa do
  extra `pip install -e ".[pilot]"`. Adaptado do OpenUltron (Apache 2.0).
  **Modo Pilot avançado** (permissão própria, desligada por padrão; "liga o modo pilot
  avançado"): libera atalhos com a tecla Windows (Win+R) e as janelas Executar, PowerShell,
  Prompt de Comando e Terminal. Cada Enter (ou OK do Executar) nelas pede o Sim numa janela
  mostrando o comando digitado; quebra de linha, colar e clique direito nessas janelas são
  recusados. Registro, Gerenciador de Tarefas, cofres de senha, editores de código e a janela do
  Jarvis continuam fora. Volta ao normal quando o modo desliga.

- **Voz do dono**: com a palavra de ativação ligada e a voz cadastrada, a palavra só acorda o
  Jarvis quando quem chamou foi o senhor; a TV, um vídeo ou uma visita dizendo "Jarvis" não
  abrem conversa. Depois da palavra (o bip continua na hora), ele segura ~1,5 s do pedido,
  compara a voz da chamada + pedido com a impressão cadastrada e só então manda tudo ao Google
  (o pedido chega inteiro); outra voz volta a dormir sem mandar nada. Fala curta demais para
  julgar (só "Jarvis" e silêncio) passa. Cadastro sem falar nada:
  `python -m jarvis.cadastrar_voz das-gravacoes` (usa a fala e a TV gravadas no treino da
  palavra; a TV calibra o limiar); ou `gravar` (3 frases), `testar`, `status`, `esquecer`.
  Tudo no PC em `%APPDATA%\Jarvis\voz`; o modelo (WeSpeaker ResNet34, 26 MB, CC BY 4.0) é
  baixado uma vez e conferido pelo SHA-256. `JARVIS_VOZ_DONO=nao` desliga;
  `JARVIS_LIMIAR_VOZ` ajusta. A nota de cada chamada vai para o log. Ideia do OpenUltron
  (Apache 2.0).

- **Palavra de ativação própria, que aprende com o uso** (etapa 2): um modelo pessoal treinado
  com o áudio da casa reconhece a chamada do senhor (padrão: só "Jarvis", `JARVIS_ATIVACAO_MODO=
  pessoal`; `verificar` = o "Hey Jarvis" pronto dispara e o pessoal confirma). Largada com
  `python -m jarvis.treinar_ativacao gravar` (30 chamadas, 1 min da sua fala, 2 min de TV) e
  `relatorio`. Depois ele aprende sozinho: ativação seguida de pedido no tempo de costume do
  senhor e resposta vira chamada; ninguém falou ou o Jarvis ficou quieto (TV) vira negativo;
  quase-disparo seguido de chamada vira "chamada perdida"; "não te chamei"/"foi a TV" (ferramenta
  `avaliar_ativacao`) corrige o último; a cada 3 min em espera um trecho do som da casa vira
  negativo. A cada 25 amostras novas ele treina em segundo plano e só troca de modelo se a
  validação passar (≥ 80% das chamadas, nenhum disparo nos negativos). Tudo fica no PC em
  `%APPDATA%\Jarvis\ativacao` (até 1.500 trechos de 3 s por tipo); `JARVIS_APRENDER_ATIVACAO=nao`
  desliga a coleta. O modelo é um `.npz` só com números (sem pickle).

- **Olhar pela câmera (webcam)**: nova ferramenta `look_through_camera` e permissão **Olhar
  pela câmera** (desligada por padrão). "O que é isso que estou segurando?", "tem alguém na
  sala?": o Jarvis abre a webcam, tira UMA foto (JPEG, só na memória), fecha a câmera e manda
  a foto ao Gemini Live junto com a resposta, como no olhar a tela. A janela mostra "olhando
  pela câmera…"; limite de 1 foto a cada 3 s e 6 por minuto. Não reconhece pessoas pelo rosto
  (descreve quem aparece). Precisa do extra `pip install -e .[camera]` (OpenCV);
  `JARVIS_CAMERA` escolhe outra webcam (0, 1, …). Pode ser agendada ("daqui a 1 hora olha se
  tem alguém na sala").
- **Desfazer**: nova ferramenta `desfazer` ("desfaz isso", "volta como estava"). O Jarvis faz a
  ação na hora e guarda como voltar atrás (últimas 10 ações, por até 30 minutos): volume,
  mudo, pausar/tocar, mover/renomear, criar pasta (só se continuar vazia), ligar/desligar
  aparelho da casa, lembrete, anotação, ação agendada e memória. A ação de volta confere a
  permissão atual e a barreira de conteúdo externo (desfazer não mexe na casa depois de ler um
  site). Apagar continua sem desfazer (o arquivo fica na Lixeira). Ideia vinda do projeto Ultron.
- **Memória de longo prazo (vault do Obsidian)**: ferramentas `memoria_lembrar`,
  `memoria_consultar` e `memoria_esquecer` e permissão **Memória de longo prazo** (desligada por
  padrão). Os fatos ficam em `Profissional/Desenvolvimento/Jarvis/Memória.md` do vault
  (`JARVIS_VAULT` no `.env` ou o vault aberto no Obsidian), só por acréscimo: esquecer acrescenta
  uma linha `revogado`, nada é apagado. Recusa senhas, chaves, tokens e cartões; saúde fica no
  Nexus. Os fatos entram na instrução de sistema a cada conexão (vão para a IA do Google).
  Depois de ler site, arquivo ou tela, guardar e esquecer ficam bloqueados até o senhor falar de
  novo.
- **Nexus (só leitura)**: nova ferramenta `nexus_consultar` e permissão **Consultar o Nexus**
  (desligada por padrão). O Jarvis lê a projeção de saúde do Nexus (`GET /health/projection` no
  gateway do OpenClaw, só no próprio computador, token próprio cifrado no `.env` do usuário) e
  resume o último treino, o próximo treino, a alimentação de hoje, o sono e as pendências. Não
  grava nada no Nexus e não manda nada pelo WhatsApp. Token recusado não é tentado de novo (para
  não bloquear o Home Assistant pelo limite de tentativas). O resultado conta como conteúdo
  externo na barreira de segurança.
- **Casa (Home Assistant)**: nova ferramenta `casa_controlar` e permissão **Controlar a casa**
  (desligada por padrão). Liga, desliga e diz o estado só dos aparelhos listados em
  `%APPDATA%\Jarvis\casa.json` (luz, tomada, ventilador, ar, TV). Fechadura, alarme, portão e
  persiana ficam de fora. Só endereços da rede de casa ou da Tailscale; token `HA_TOKEN` cifrado
  com o DPAPI; token recusado não é tentado de novo. Depois de ler site, arquivo ou tela, ligar e
  desligar ficam bloqueados até o senhor falar de novo. Configurar: `python -m jarvis.casa
  configurar`.
- **Ações agendadas (qualquer ação)**: "daqui 10 minutos abra o site X", "desligue o ventilador
  em 1 minuto", "amanhã às 07:30 acenda a luz do quarto e toque a música Y" — o Jarvis executa
  sozinho na hora e avisa em voz (`agendar_acao`, `listar_agendamentos`, `cancelar_agendamento`).
  Vale para todas as ferramentas da lista fechada. Leituras agendadas (página, arquivo, tela,
  Nexus) vão ao modelo como conteúdo de fora para ele resumir, e marcam a barreira; apagar
  continua pedindo confirmação na hora. Ao agendar: permissão, argumentos e barreira de conteúdo
  externo conferidos; na hora: permissão conferida de novo. Ficam em `agendamentos.json` (sobrevivem a reiniciar); o que venceu com o
  Jarvis fechado há mais de 10 min não roda, só é avisado. Até 20 ações, 7 dias à frente.
- **Palavra de ativação** (opção na engrenagem, desligada por padrão): com ela ligada, o
  microfone fica aberto, mas o áudio só sai do PC depois que um detector local (openWakeWord,
  modelo `hey_jarvis`) ouve "Hey Jarvis". O pedido dito logo depois da palavra vai junto. A
  conversa continua sem repetir a palavra; uns segundos depois da última fala
  (`JARVIS_JANELA_CONVERSA_S`, padrão 15) ele volta a esperar. A sessão com o Google fica
  aberta, então o contexto não se perde. Instale com `python -m pip install -e .[ativacao]`.
  Modelo próprio: `JARVIS_MODELO_ATIVACAO` com o caminho de um `.onnx`.

### Corrigido

- **Palavra de ativação disparando com a TV**: um disparo falso virava 15 minutos de conversa
  com a TV (pesquisas sobre o documentário). Agora: (1) a resposta do Google ao resto de áudio
  quando a janela fecha não reabre a janela (era a reativação em cadeia); só lembrete,
  reconexão e o botão da tela acordam sem a palavra; (2) a janela tem teto
  (`JARVIS_TETO_CONVERSA_S`, padrão 120 s; dizer a palavra de novo renova); (3) limiar padrão
  0,7, e quantos quadros de 80 ms seguidos acima dele contam (`JARVIS_ATIVACAO_SEGUIDAS`, padrão 1:
  o hey_jarvis costuma ter só 1 quadro alto quando o senhor fala); (4) bip curto ao
  ouvir a palavra (`JARVIS_BIP_ATIVACAO`); (5) regra no prompt para ficar calado com fala que
  não é com ele (TV, vídeo); (6) a nota de cada disparo e quase-disparo vai para o log.
  (7) queda de internet em espera (ninguém conversando) reconecta calada: o aviso fica só na
  tela, sem voz e sem abrir a janela (antes ele avisava em voz e ouvia a TV em seguida).

- **Quedas a cada 10 minutos e em espera**: o Google encerra cada conexão Live por volta de
  10 min (avisa com GoAway) e fecha por inatividade depois de ~2 min sem nada do cliente. O
  Jarvis tratava as duas como queda de internet e falava o aviso de reconexão. Agora ele guarda
  o handle de retomada da sessão, troca de conexão em silêncio no primeiro momento quieto depois
  do GoAway (a conversa continua de onde parou) e, em espera com a palavra de ativação, manda
  100 ms de silêncio a cada 30 s para a sessão não fechar.

### Segurança

- **Barreira contra prompt injection indireto no código** (`tools/conteudo_externo.py`): depois
  que o Jarvis lê conteúdo de fora (site, pesquisa, arquivo ou tela), ele recusa abrir sites e
  pesquisar até o senhor falar de novo. Exceção: ler um link que apareceu numa pesquisa feita
  antes ("pesquisa e me conta" continua funcionando). Antes, essa regra existia só no prompt.
- **Chaves cifradas no disco** (`cofre.py`): no Windows, a chave do Google, a do ElevenLabs e o
  acesso ao Spotify ficam cifrados com o DPAPI em `%APPDATA%\Jarvis\.env`, presos à conta do
  Windows. Valores antigos em texto puro continuam valendo e são cifrados na próxima gravação.
- **`open_website` só abre sites públicos**: endereços da rede de casa (roteador, impressora,
  localhost) são recusados, como já acontecia na leitura de páginas.

### Corrigido

- **Ler sites com antivírus que inspeciona HTTPS**: `read_webpage` e `search_web_results`
  passam a usar os certificados do Windows (`truststore`), como a voz e o Spotify.

## [1.0.2] - 2026-12-18

### Adicionado

- **Personalidades** na engrenagem (aba Geral, "Qual é o meu jeito de falar?"): Mordomo Jarvis
  (padrão), Mineiro, Nordestino, Carioca, Gaúcho, Brasileiro raiz e **Oxente IA**, a oficial do
  Brasil, que mistura todos os sotaques e os jargões mais brabos (`JARVIS_PERSONALIDADE`). Muda
  só o jeito de falar; permissões e segurança continuam iguais. Vale em Português (Brasil).
- **Personagens das personalidades:** cada uma (fora o mordomo) tem um bonequinho animado que
  mexe a boca com o volume real da voz, pisca e muda de expressão: Pão de Queijo (mineiro),
  Nordestino de chapéu de palha, Malandro Carioca, Gaúcho de bigodão e lenço, Brasileiro Raiz e
  o Cão Caramelo (Oxente IA) (`ui/visuais/rostos.js`). O nome do personagem aparece no canto de
  cima e os painéis laterais continuam. Nessas personalidades o personagem é fixo e "Trocar
  visual" fica escondido; ao voltar para o Mordomo Jarvis, volta o visual escolhido.
- **Cada personalidade tem o seu nome:** ela se apresenta e atende por ele (Pão de Queijo,
  Nordestino, Malandro, Gaúcho, Raiz e Caramelo na Oxente IA); "Jarvis" continua valendo. Na
  conversa da tela aparece esse nome. Fora do Português (Brasil) volta a ser o Jarvis.
- **Cores do painel** na engrenagem (aba Geral): automática (a cor do visual) ou Petróleo, Nuvem,
  Aurora, Aura, Brasil, Pôr do sol, Rubi e Grafite. Prévia na hora; fica ao salvar.
- **Spotify (opcional, precisa de Premium)**: nova aba **Spotify** na engrenagem com o passo a
  passo para criar o app, o endereço de retorno para copiar, o Client ID e os botões Conectar e
  Desconectar. Login seguro no navegador (PKCE, sem senha do app; retorno só em `127.0.0.1`).
  Por voz: tocar música, artista, álbum ou playlist pelo nome, ver o que está tocando, pôr na
  fila, pausar, continuar, pular, voltar, aleatório e volume do Spotify (`spotify_play`,
  `spotify_control`, `spotify_now_playing`, `spotify_add_to_queue`, na permissão "Lembretes,
  anotações e som"). Toda falha vira uma frase curta; sem conectar, ele avisa e continua usando
  as teclas de mídia. Guia completo em [docs/SPOTIFY.md](docs/SPOTIFY.md).
- **Manual completo** ([docs/MANUAL.md](docs/MANUAL.md)) com todas as capacidades e as telas, e
  o **manual ilustrado da 1.0.2** ([docs/MANUAL-1.0.2.md](docs/MANUAL-1.0.2.md)) com prints
  numerados. Link em destaque no topo do README.
- **Anti-eco forte** na engrenagem (aba Geral, Som): para quem usa caixa de som perto do
  microfone e via o Jarvis responder à própria voz. Ele fica surdo enquanto fala (mesmo com
  "fone" marcado) e por mais um tempinho depois, e o começo da fala fica menos sensível
  (`JARVIS_ANTI_ECO`).

### Mudado

- **Menos eco para todo mundo:** depois de falar, o microfone continua surdo pelo tempo que a
  placa de som ainda está tocando (latência de saída, maior em Bluetooth) mais uma folga, em vez
  de reabrir na hora. Antes ele podia captar o finalzinho da própria fala.

### Corrigido

- **Voz da ElevenLabs com antivírus:** antivírus com verificação de HTTPS (e redes de empresa)
  colocam um certificado próprio na conexão; o Jarvis recusava ("self-signed certificate in
  certificate chain") e caía para a voz do Google. Agora as conexões HTTPS usam os certificados
  do próprio Windows (biblioteca `truststore`), como o navegador. A verificação continua ligada.

## [1.0.1] - 2026-12-17

### Corrigido

- **Idioma travado:** o Jarvis às vezes entendia a fala errado e "adivinhava" outro idioma
  (respondia em espanhol ou inglês). Agora ele fica preso no idioma escolhido, com
  **Português (Brasil)** como padrão: a regra vai no começo e no fim da personalidade e o
  idioma também vai como dica para o reconhecimento da fala.

### Adicionado

- **Idioma da conversa** na engrenagem (aba Geral): Português (Brasil), Português (Portugal),
  Espanhol ou Inglês (`JARVIS_IDIOMA`).
- **Ambiente barulhento** na engrenagem (aba Geral): o microfone fica menos sensível ao começo
  da fala e um portão de ruído só deixa passar a voz que se destaca do barulho de fundo (TV,
  conversa, ventilador), para ele não responder ao ambiente (`JARVIS_AMBIENTE_BARULHENTO`).

## [1.0.0] - 2026-12-15

### Adicionado

- **Ler e resumir a internet:** o Jarvis lê páginas e PDFs da internet e faz pesquisas sem abrir
  o navegador (`read_webpage` e `search_web_results`, permissão "Abrir sites e pesquisar"). Só
  internet pública (recusa endereços da rede de casa, também em redirecionamentos e DNS que
  muda no meio), sem JavaScript, sem cookies; o texto do site é tratado como informação, nunca
  como ordem. Baseado na contribuição de **douglas13091982-bit** (PR #1) — obrigado!
- **Lembretes e timers** (por minutos ou horário), com aviso falado e notificação do Windows,
  salvos entre reinícios e com aviso dos que venceram com o Jarvis fechado.
- **Anotações rápidas** (anotar, ler e apagar com confirmação) num arquivo de texto do próprio
  Jarvis.
- **Volume e música por voz** pelas teclas de mídia do Windows (funciona com Spotify, YouTube e
  outros). O mudo do som do computador é diferente do mudo do microfone do Jarvis.
- **"Olha minha tela"**: pela fala ou pelo botão do olho, o Jarvis vê a tela uma vez e explica o
  que aparece (erro, golpe, formulário). Captura nativa do Windows, imagem só na memória, limite
  de frequência e aviso "olhando a tela…".
- **Permissões novas**, desligadas por padrão: "Lembretes, anotações e som" e "Olhar a tela".
- **Aviso de versão nova:** uma vez por dia o Jarvis olha (só leitura, sem chave) se saiu versão
  nova no GitHub e mostra um aviso discreto. Nunca baixa nem instala nada; dá para desligar em
  Engrenagem > Sobre.
- **Testar som** e **Testar microfone** com barra de nível na engrenagem (aba Geral).
- **Botão de mudo** ao lado da engrenagem: um clique silencia o microfone do Jarvis (ele manda
  só silêncio ao Google e a pílula mostra "microfone no mudo"); outro clique volta a ouvir.
- **Guia do Jarvis** em `docs/guia/index.html`: passo a passo interativo para quem não programa,
  do download até a primeira conversa (instalação, aviso do Windows, chave grátis, primeira
  configuração, permissões, o que pedir e o que fazer se algo der errado).
- **Curso "Por dentro do Jarvis"** em `docs/curso/index.html`: 6 módulos interativos, em
  português e para quem não programa, mostrando como o Jarvis funciona por dentro (com
  animações, conversas entre as peças, código explicado e quizzes).
- README: seções "Curso: como o Jarvis funciona por dentro" e "Ideias para contribuir" (modo
  local com Whisper, Ollama e Piper).
- Log detalhado ao rodar pelo código: o que a pessoa disse, o que o Jarvis respondeu e cada ação
  com argumentos, resultado e tempo (`JARVIS_LOG_DETALHADO`).

### Mudado

- **Voz mais estável:** o Jarvis junta um pouquinho de áudio (160 ms) antes de falar e, se a
  internet oscilar no meio, toca silêncio limpo em vez de engasgar (`JARVIS_PREBUFFER_MS`).
- Interromper o Jarvis falando por cima agora corta a fala na hora.
- Respostas faladas mais naturais: frases curtas, sem ler listas nem símbolos.

### Corrigido

- O Jarvis abria a Calculadora (e outros apps modernos do Windows) mas não a via para listar ou
  fechar: a janela desses apps pertence ao `ApplicationFrameHost.exe`, que é protegido. Agora ele
  acha o processo real dentro da moldura.
- O Jarvis dizia "fechando" depois de já ter fechado; agora confirma no passado. Contas: ele faz
  a conta e diz o resultado.
- docs/ARQUITETURA.md: 17 métodos na ponte da janela, 6 passos no assistente e 5 abas.

## [0.9.0] - 2026-11-26

### Adicionado

- **Permissões.** Aba nova **Permissões** na engrenagem e um passo novo no assistente da
  primeira vez (agora são 6). **Tudo começa desligado**, inclusive para quem já usava o Jarvis.
  Arquivos em 4 níveis (Nenhum / Só ler / Ler e gravar / Ler, gravar e excluir — apagar continua
  pedindo o clique em "Sim"), mais Abrir e fechar programas, Abrir sites e pesquisar, Preparar
  e-mails e Outros discos. A checagem é feita na hora de cada ação e vale sem reiniciar. Lista
  "Sempre bloqueado" visível no painel.
- **Ler arquivos** (`read_file`): `.txt`, `.md`, `.csv`, `.log`, `.json`, PDF com texto, Word
  `.docx` e Excel `.xlsx`, até 25 MB e 20 mil caracteres. PDF escaneado é avisado.
- **Documento do Word** (`write_word_document`): cria um `.docx` novo (nunca sobrescreve) e
  abre no Word.
- **E-mail pronto para enviar** (`draft_email`): abre no programa de e-mail padrão ou como
  rascunho `.eml`. O Jarvis nunca envia.
- **Nunca fica mudo esperando:** se o Google não responder em 12 s depois da fala, ou a internet
  cair, o Jarvis toca uma fala já gravada ("Desculpe, estou tendo problemas com a sua
  internet...") na voz escolhida, no máximo uma vez a cada 30 s, e reconecta sozinho. Funciona
  sem internet. Se o ElevenLabs falhar, avisa com uma fala gravada e continua na voz do Google.
- Script `scripts/gerar_avisos_voz.py` para gerar as falas de aviso.

### Corrigido

- O Jarvis podia travar ao fechar microfone ou alto-falante com o driver preso; reabrir deixava o
  aparelho anterior aberto; um `print` com emoji em terminal sem UTF-8 derrubava a sessão; erro
  na janela durante uma queda matava o laço; conectar não tinha tempo máximo; ferramenta com erro
  inesperado não devolvia resposta à IA; reconexão podia entrar em laço rápido sem fim.
- Segurança (teste de ataque da rodada): PDF malicioso pequeno que prendia a CPU (agora a
  leitura tem prazo próprio e para de verdade); Word por caminho relativo podia escapar de
  "Outros discos"; texto de arquivo lido não pode mais mandar o Jarvis abrir dezenas de sites ou
  vazar conteúdo pelo endereço (sites só http/https, endereço e pesquisa com limite, no máximo 8
  ações por pedido, e a IA é instruída a tratar texto de arquivo como informação, nunca como ordem).

### Corrigido também

- **Chave nova do Google recusada.** As chaves criadas agora no Google AI Studio têm um ponto
  no meio e não começam com `AIza`; a tela de configuração dizia "Essa chave não parece
  completa" para todas elas. O formato novo é aceito (o antigo continua valendo) e também é
  apagado do log.
- **Jarvis mudo com o ElevenLabs.** Se o senhor interrompesse no meio de uma frase (ou o
  cliente do ElevenLabs desse um erro inesperado), a fila de áudio da frase nunca terminava e
  o Jarvis parava de falar até reiniciar. Agora a fila sempre fecha; erro inesperado cai para
  a voz do Google, como os outros erros do ElevenLabs.
- **Python 3.11.** Parar o assistente usava um parâmetro que só existe no 3.12
  (`shutdown_default_executor(timeout=...)`); no 3.11 o fechamento agora espera no máximo 3 s
  do mesmo jeito.

### Alterado

- README: seção **Permissões da chave do ElevenLabs** (Text to Speech e Voices: read, como
  liberar numa chave nova ou já existente) e três linhas novas em Problemas comuns.
- Mensagens que aparecem para a pessoa com acento e mais claras: perda de conexão ("Senhor,
  perdi a conexão. Tento de novo em 4 s…"), troca para a voz do Google, "O Jarvis já está
  aberto", chave ausente e criação do atalho.
- Persona: "assistente pessoal **de** {nome}".
- Vozes do Google mostram o gênero (ex.: "Masculina, grave e calma"), conferido na
  documentação oficial do Gemini TTS.
- Dependências com faixa de versão (`google-genai>=3.6,<4`, `httpx>=0.27,<1`,
  `pywebview>=5,<7`, `pyaudio>=0.2.14`, `python-dotenv>=1,<2`, `send2trash>=1.8,<3`),
  link do repositório no pacote e Python 3.13 nos classificadores.
- Limpeza interna: `config.pasta_usuario` usa a de `armazenamento`; removido o apelido
  antigo `orb_window._ApiJs`.

### Segurança

Correção das falhas encontradas no teste de ataque de 25/11/2026 (regras completas em
[docs/SEGURANCA.md](docs/SEGURANCA.md#regras-das-ferramentas)).

- **Abrir arquivo usa lista positiva** de documentos, fotos, áudio e vídeo (antes era uma
  lista de proibidos que deixava passar `.lnk`, `.url`, `.py`, `.msc`, `.iso`, `.docm`…).
- **Mover/renomear/copiar não troca a extensão** (`nota.txt` não vira `nota.cmd`) e não leva
  nada para o `AppData` (Menu Iniciar, pasta Inicializar) nem para o perfil do PowerShell.
- Nomes com ponto/espaço no fim, `:` (fluxo alternativo), nomes de dispositivo, nomes 8.3 e
  pastas `{CLSID}` são recusados.
- **Chaves não saem da pasta protegida**: a origem também é checada ao copiar, mover, abrir,
  listar e procurar; arquivos de senha (`.env`, `id_rsa`, `.pem`…) não são abertos, copiados
  nem movidos em pasta nenhuma; pastas com links ou com esses arquivos não são copiadas.
- **Caminhos de rede e de dispositivo** (`\\servidor\pasta`, `\\?\`, `\\.\`) são recusados, e
  variáveis (`%APPDATA%`) não são mais expandidas.
- **`open_app`** abre só os apps conhecidos ou atalhos do Menu Iniciar pelo nome; nunca
  executáveis do PATH/pasta atual nem `cmd`, `powershell`, `regedit`, `mshta`, `logoff`,
  `shutdown` e afins, mesmo com atalho (o alvo do `.lnk` é conferido).
- **`close_app`** exige 3 letras, casa por palavra inteira, pergunta quando casa mais de um
  programa, força só um por vez e protege o próprio Jarvis e mais processos do Windows.
- **Apagar**: nenhuma outra alteração de arquivo enquanto a janela está aberta; se o item mudar
  até o clique, nada é apagado; pendrive e rede (sem Lixeira) são recusados.
- Pastas pessoais inteiras (Documentos, Área de Trabalho, a pasta do usuário…) não são movidas
  nem apagadas.
- **Janela**: a ponte do pywebview não expõe mais `__globals__`/closures (a página não alcança
  o Python), `LINKS` é somente leitura e só abre `https://` da lista; o `orb.html` ganhou CSP.
- Cópia limitada a 2 GB / 20 mil itens; quando uma ação passa do tempo, o Jarvis avisa que
  ela pode ter terminado e pede para conferir antes de repetir.
- O log apaga o valor exato das chaves em uso, de qualquer formato.
- Build com versões fixas (`packaging/requirements-build.txt` + `pip check`); o instalador
  recusa `/DIR=` fora de `%LOCALAPPDATA%\Programs\Jarvis` e o desinstalador não apaga pasta
  inesperada.

### Adicionado

- Atalhos falados **imagens**, **músicas** e **vídeos**.

## [0.8.0] - 2026-11-25

### Adicionado

- **Configuração pela janela.** Na primeira abertura (sem chave do Google em lugar nenhum), a
  janela mostra um assistente de 5 passos: boas-vindas, chave do Google (com link para criar a
  chave grátis e botão **Testar**), microfone (barra de volume e caixinha "Estou usando fone de
  ouvido"), personalizar (nome, voz e visual) e "Tudo pronto". O assistente de voz começa ao
  clicar em **Começar a usar**, sem reiniciar a janela.
- **Engrenagem** no canto superior direito, com 4 abas: **Geral** (nome, "Qual voz eu uso?",
  voz do Google, fone, visual), **Chave do Google** (mostra só `…abcd`, testa e troca a chave),
  **Voz personalizada (ElevenLabs)** (buscar vozes da conta ou colar o ID, testar com
  confirmação de gasto de créditos, voltar para a voz do Google) e **Sobre** (versão,
  repositório, pastas de configurações e logs). **Salvar e aplicar** reinicia a voz na hora.
- **8 vozes do Google** escolhíveis na janela (Charon, Puck, Kore, Fenrir, Aoede, Leda, Orus,
  Zephyr), cada uma com botão **Ouvir** que toca uma amostra.
- **Fonte de voz** (`fonte_voz` no `preferencias.json`): alterna entre a voz do Google e a do
  ElevenLabs sem apagar a chave do ElevenLabs.
- Aviso **"Atualizar chave"** na janela quando o Google recusa a chave; o assistente para em
  vez de ficar reconectando.
- Chaves salvas pela janela em `%APPDATA%\Jarvis\.env` (`~/.config/jarvis/.env` fora do
  Windows), com escrita atômica e só caracteres seguros.
- **Instalador para Windows** (`Jarvis-Setup-<versão>.exe`): PyInstaller (pasta onedir, sem
  console) + Inno Setup 6, sem pedir administrador, em `%LOCALAPPDATA%\Programs\Jarvis`, com
  atalhos na Área de Trabalho e no Menu Iniciar. O desinstalador pergunta antes de apagar as
  configurações. `packaging/build.ps1` gera tudo num comando e mostra o SHA-256.
- `scripts/gerar_amostras_voz.py`: gera as amostras das 8 vozes com o TTS do Gemini.
- Módulos novos: `controlador.py`, `armazenamento.py`, `verificacao.py`, `microfone.py`,
  `vozes.py` e `ui/api_config.py`.
- `CHANGELOG.md`, `SECURITY.md`, modelos de issue e testes automáticos no GitHub Actions
  (ruff + pytest em Windows e Linux, Python 3.12).

### Mudado

- `jarvis` (modo orb) **abre a janela mesmo sem chave**, para ela mesma pedir a configuração.
  Os modos `--modo voz` e `--modo texto` continuam exigindo a chave.
- Ordem de leitura das configurações: variáveis de ambiente > `.env` do projeto >
  `%APPDATA%\Jarvis\.env`; para voz, nome e fone, depois disso vale a escolha da janela
  (`preferencias.json`) e, por fim, o padrão.
- No programa instalado não existe `.env` de projeto, e os logs ficam em
  `%APPDATA%\Jarvis\logs\jarvis.log`.
- A janela recebe só uma ponte com 15 funções (`ponte_js`), e não o objeto da API inteiro.
- A pasta das configurações (`%APPDATA%\Jarvis`) passou a ser protegida contra as ações da IA.
- O log apaga chaves de API de qualquer texto antes de gravar.
- `.env` lido à mão aceita UTF-8 com BOM, UTF-16 e ANSI (Bloco de Notas/PowerShell).
- **README reescrito**: caminho 1 (instalador, para leigos) e caminho 2 (código, Python 3.12);
  o `.env` virou a seção "Avançado (desenvolvedores)".
- `.env.example`: só a `GEMINI_API_KEY` vem ativa; todo o resto vem comentado, para não prender
  as escolhas feitas na janela.

### Corrigido

- Copiar o `.env.example` para `.env` prendia `JARVIS_VOZ` e `JARVIS_FONE` (o `.env` ganha da
  janela) e pulava o assistente de configuração. Agora a janela avisa quando o `.env` manda, e o
  `.env.example` não traz mais essas linhas ativas.

## [0.7.0] - 2026-11-25

### Adicionado

- Visual **Globo Cognitivo** (`cerebro`): globo de 760 pontos que se transforma num cérebro
  (dois hemisférios e cerebelo), com ligações e impulsos, e volta a ser globo. Paleta `aurora`.
- Visual **Galáxia Neural** (`galaxia`): galáxia espiral de três braços (820 pontos) que se
  fecha num cérebro e se abre de novo.
- Paleta **`nuvem`**, com as cores do ano de 2026: Transformative Teal (WGSN/Coloro) e Cloud
  Dancer (Pantone).

### Mudado

- A **Galáxia Neural** virou o visual padrão: a janela abre direto nela, sem tela de escolha;
  troca pelo botão "Trocar visual".
- Tela de escolha com 9 cartões.

## [0.6.0] - 2026-11-24

### Adicionado

- **Visuais escolhíveis**: 7 visuais para a janela (globo, córtex, reator, holograma, mapa,
  esfera, aura), tela "Escolha o visual do Jarvis" com prévia animada e botão "Trocar visual".
- Escolha salva fora do projeto, em `%APPDATA%\Jarvis\preferencias.json`.
- `JARVIS_VISUAL` no `.env` para forçar um visual.
- Painéis com dados reais: conversa, volume do microfone, latência até cada resposta,
  ações executadas, linha do tempo dos estados, ranking de ferramentas.
- Eventos novos do assistente para a janela: `on_tool` e `on_latency`.

### Corrigido

- Visual Aura pesado: de ~40 ms para ~7 ms por quadro.

## [0.5.0] - 2026-11-23

### Adicionado

- Projeto reorganizado em pacote (`src/jarvis`), com o comando `jarvis`, testes com pytest,
  lint com ruff e documentação em `docs/`.
- Modo voz em tempo real com o Gemini Live, modo texto no terminal e lista fechada de ações
  no Windows (apps, sites, arquivos e pastas, Lixeira com confirmação manual).
- Janela animada (orb) com pywebview e atalho na Área de Trabalho (`jarvis --criar-atalho`).
- Voz opcional do ElevenLabs (o Gemini ouve e pensa, o ElevenLabs fala), com volta automática
  para a voz do Google se falhar.

[Não publicado]: https://github.com/mateusmirandaia/jarvis/compare/v0.8.0...HEAD
[0.8.0]: https://github.com/mateusmirandaia/jarvis/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/mateusmirandaia/jarvis/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/mateusmirandaia/jarvis/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/mateusmirandaia/jarvis/releases/tag/v0.5.0
