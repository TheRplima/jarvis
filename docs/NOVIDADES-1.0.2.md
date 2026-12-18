# Jarvis 1.0.2: o Jarvis ficou brasileiro

Esta versão traz **personalidades com sotaque**, **personagens animados**, **cores do painel**,
**Spotify por voz** e várias correções de som. Tudo é opcional: quem não mexer em nada continua
com o Mordomo Jarvis de sempre.

> Para atualizar: baixe o instalador novo na página da Release e instale por cima. As suas
> configurações, chaves e permissões continuam como estavam.

---

## 1. Personalidades: o jeito de falar

Engrenagem > **Geral** > **"Qual é o meu jeito de falar?"**

| Personalidade | Nome dele | Personagem na tela | Um exemplo |
|---|---|---|---|
| **Mordomo Jarvis** (padrão) | Jarvis | os visuais de sempre | "Pronto, senhor. Calculadora aberta." |
| **Mineiro** | Pão de Queijo | um pão de queijo com cafezinho | "Uai, abri a calculadora procê, sô." |
| **Nordestino** | Nordestino | bonequinho de chapéu de palha | "Oxe, abri já, visse?" |
| **Carioca** | Malandro | malandro de chapéu panamá e palito na boca | "Caraca, mermão, já abri aqui, tá ligado?" |
| **Gaúcho** | Gaúcho | chapéu de aba reta, bigodão e lenço vermelho | "Bah, tchê, tá aberto! Trilegal." |
| **Brasileiro raiz** | Raiz | boné BR, óculos espelhado e correntinha | "Fechou, mano! Já abri aí. Tmj!" |
| **Oxente IA** (a oficial do Brasil) | Caramelo | o vira-lata caramelo | "Oxe, uai, bah, mano! Abri procê, tá ligado? Tmj!" |

- **Muda só o jeito de falar.** O que ele sabe fazer, as permissões e todas as regras de
  segurança continuam iguais.
- **Cada personalidade tem o seu nome.** Ele se apresenta e atende por esse nome: "Caramelo,
  toca um forró", "Pão de Queijo, que horas são?". Chamar de "Jarvis" continua funcionando. Na
  conversa da tela também aparece o nome dele.
- O sotaque é de carinho: sem palavrão e sem piada com o jeito de falar de ninguém.
- Vale em **Português (Brasil)**. Em outro idioma, ele volta a ser o Mordomo Jarvis.
- Dica: com a **voz do Google** fica ainda mais engraçado.

## 2. Personagens animados

Cada personalidade (fora o mordomo) ganhou um **personagem desenhado** no meio da tela:

- a **boca mexe com o volume real da voz**, os olhos piscam e a expressão muda quando ele está
  ouvindo, pensando ou falando;
- o **nome do personagem aparece no canto de cima**, numa etiqueta verde e amarela;
- os **painéis laterais continuam** (conversa, sessão, camadas, ferramentas...);
- nessas personalidades o personagem é fixo e o botão "Trocar visual" some. Voltando para o
  Mordomo Jarvis, volta o visual que você tinha escolhido.

## 3. Cores do painel

Engrenagem > **Geral** > **Cores do painel**. Muda a cor dos painéis e do topo:

**Automática** (a cor do visual, o padrão), **Petróleo**, **Nuvem**, **Aurora**, **Aura**,
**Brasil** (verde e amarelo), **Pôr do sol** (laranja), **Rubi** (vermelho) e **Grafite** (cinza).

A cor muda na hora para você ver. Clique em **Salvar e aplicar** para manter; se fechar sem
salvar, volta a cor de antes. O personagem e os visuais continuam com as cores deles.

## 4. Spotify por voz (opcional, precisa de Premium)

Nova aba **Spotify** na engrenagem. Com o Spotify conectado:

- "Toca Legião Urbana." / "Põe a playlist de rock." / "Toca o álbum Acústico MTV."
- "O que está tocando?"
- "Pula a música." / "Volta." / "Pausa." / "Continua."
- "Põe Evidências na fila." / "Liga o aleatório." / "Volume do Spotify no 40."

Como conectar, em resumo:

1. Na aba Spotify, clique em **Abrir o painel do Spotify** e entre com a sua conta **Premium**.
2. Crie um app (**Create app**), cole o endereço de retorno `http://127.0.0.1:8765/callback`
   em **Redirect URIs** (tem botão **Copiar**), marque **Web API** e salve.
3. Copie o **Client ID** do app, cole no Jarvis e clique em **Conectar**. Entre no Spotify pelo
   navegador e clique em **Agree**.

Por que cada pessoa cria o próprio app: o Jarvis é grátis e aberto, e o Spotify só libera o
controle do player para apps pessoais de contas Premium (até 5 contas extras por app).

Segurança: login com PKCE (sem senha do app), retorno do login só no próprio computador, e o
Jarvis só pede para ver e controlar o player. A autorização fica junto com as outras chaves e
nunca aparece na tela nem no log. Sem conectar, ele continua pausando e pulando a música pelas
teclas de mídia do Windows.

Passo a passo completo e problemas comuns: [SPOTIFY.md](SPOTIFY.md).

## 5. Som: menos eco

- **Anti-eco forte** (engrenagem > Geral > Som): para quem usa caixa de som perto do microfone
  e via o Jarvis responder à própria voz. Ligado, ele fica surdo enquanto fala e um pouquinho
  depois, e o começo da sua fala fica menos sensível. Espere ele terminar para falar.
- **Menos eco para todo mundo:** depois de falar, o microfone continua surdo pelo tempo que a
  placa de som ainda está tocando (maior em fone Bluetooth), mais uma folga. Antes ele podia
  ouvir o finalzinho da própria fala.

## 6. Correção: voz da ElevenLabs com antivírus

Antivírus com "verificação de HTTPS" (e redes de empresa) colocam um certificado próprio na
conexão. O Jarvis recusava a conexão e a voz da ElevenLabs caía para a do Google. Agora ele usa
os **certificados do próprio Windows**, como o navegador. A verificação de segurança continua
ligada.

## 7. Ele nunca fica sem responder

- Sem internet, ou se o Google demorar mais de 12 segundos, ele fala um aviso **já gravado**
  na voz escolhida ("estou tendo problemas com a sua internet") e reconecta sozinho.
- Qualquer falha de uma ação (Spotify sem conexão, sem Premium, nenhum aparelho aberto,
  arquivo não encontrado...) vira uma frase curta que ele fala. Nada trava a conversa.

---

## Para quem roda pelo código

- Novas variáveis (opcionais): `JARVIS_PERSONALIDADE` (mordomo, mineiro, nordestino, carioca,
  gaucho, raiz, oxente) e `JARVIS_ANTI_ECO`. A cor do painel fica só no `preferencias.json`
  (`cores_painel`). O Spotify grava `SPOTIFY_CLIENT_ID` e `SPOTIFY_REFRESH_TOKEN` no `.env` do
  usuário (nunca no do projeto).
- Nova dependência: `truststore` (certificados do sistema).
- Arquivos novos: `personalidades.py`, `spotify.py`, `tools/spotify_tools.py`,
  `ui/visuais/rostos.js`, `rede.py`, `docs/SPOTIFY.md`, `docs/NOVIDADES-1.0.2.md`.
- Ferramentas novas: `spotify_play`, `spotify_control`, `spotify_now_playing`,
  `spotify_add_to_queue` (permissão "Lembretes, anotações e som").
- Ponte da janela: `spotify_conectar` e `spotify_desconectar` (24 métodos no contrato).
- Testes: mais de 1.600 testes automáticos (`ruff` e `pytest`), incluindo o Spotify simulado
  (sem internet) e a janela num navegador de verdade.

Lista técnica completa: [CHANGELOG.md](../CHANGELOG.md).

---

Produzido por **Mateus Maia Miranda**, Engenheiro de Software Sênior e Especialista em IA
([@mateusmirandaia.ia](https://www.instagram.com/mateusmirandaia.ia/)).
