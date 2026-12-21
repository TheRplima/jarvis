# 📖 Manual completo do Jarvis

Tudo o que o Jarvis faz, como configurar e como pedir, com as telas de verdade. Serve para quem
nunca programou.

> **Novo na 1.0.2:** personalidades com sotaque, a **Oxente IA**, personagens animados, cores do
> painel, anti-eco e **Spotify por voz**. Veja o [manual ilustrado da 1.0.2](MANUAL-1.0.2.md).

**Índice**

1. [O que é o Jarvis](#1-o-que-é-o-jarvis)
2. [Instalar](#2-instalar)
3. [Primeira vez: o assistente de configuração](#3-primeira-vez-o-assistente-de-configuração)
4. [A tela principal](#4-a-tela-principal)
5. [O que pedir: todos os comandos](#5-o-que-pedir-todos-os-comandos)
6. [Permissões: o que ele pode fazer](#6-permissões-o-que-ele-pode-fazer)
7. [A engrenagem (configurações)](#7-a-engrenagem-configurações)
8. [Personalidades e personagens](#8-personalidades-e-personagens)
9. [Vozes](#9-vozes)
10. [Visuais](#10-visuais)
11. [Spotify](#11-spotify)
12. [Segurança e privacidade](#12-segurança-e-privacidade)
13. [Problemas comuns](#13-problemas-comuns)

---

## 1. O que é o Jarvis

Um **assistente de voz grátis e de código aberto para Windows**. Você fala, ele responde em voz
e faz coisas no computador: abre programas, pesquisa e resume sites, cuida de arquivos, cria
lembretes, olha a sua tela para explicar um erro, controla a música e o Spotify.

- Usa a IA do Google (Gemini) com a **sua chave grátis** do Google AI Studio.
- Fala em **Português do Brasil** (ou Portugal, Espanhol e Inglês), com 8 vozes do Google ou
  uma voz sua do ElevenLabs.
- **Tudo começa desligado**: você libera só o que quiser, na aba Permissões.

## 2. Instalar

1. Baixe o **`Jarvis-Setup-<versão>.exe`** na página de
   [Releases](https://github.com/mateusmirandaia/jarvis/releases) (em **Assets**).
2. Dê dois cliques. Se o Windows mostrar "O Windows protegeu o computador", clique em
   **Mais informações** e depois em **Executar assim mesmo** (o instalador não tem assinatura
   paga).
3. Avance até o fim. Ele não pede administrador e cria o atalho **Jarvis** na Área de Trabalho.

Para atualizar, instale a versão nova por cima: chaves, permissões e escolhas continuam.
Desenvolvedores podem rodar pelo código: veja o [README](../README.md#caminho-2--pelo-código-desenvolvedores).

## 3. Primeira vez: o assistente de configuração

Na primeira abertura, um assistente de 6 passos deixa tudo pronto em poucos minutos.

![Assistente da primeira vez](img/manual/10_assistente.png)

1. **Boas-vindas.** Clique em **Começar**.
2. **Sua chave do Google:** clique em **Criar minha chave grátis** (abre o Google AI Studio),
   entre com a sua conta Google, clique em **Create API key**, copie a chave, cole no Jarvis e
   clique em **Testar**.
3. **Microfone:** fale "Oi, Jarvis" e veja a barra se mexer. Marque **Estou usando fone de
   ouvido** só se o som sai no fone.
4. **Personalizar:** como ele deve te chamar, a voz (botão **Ouvir**) e o visual.
5. **Permissões:** por segurança, tudo começa desligado. Ligue só o que quiser (dá para mudar
   depois na engrenagem).
6. **Tudo pronto!** Clique em **Começar a usar** e experimente: "Jarvis, que horas são?"

## 4. A tela principal

![Tela principal numerada](img/manual/11_principal.png)

| Nº | O que é |
|---|---|
| **1** | **Trocar visual:** escolhe a animação do meio da tela (some quando uma personalidade com personagem está ligada). |
| **2** | **Olho** (olha a sua tela uma vez e explica), **microfone** (deixa no mudo, bom para atender ligação) e **engrenagem** (configurações). |
| **3** | **Estado:** ouvindo, pensando, falando ou sem conexão. |
| **4** | **Conversa:** as últimas falas, suas e dele. |
| **5** | **O visual** (ou o personagem), que reage à voz. |
| **6** | **Legenda:** o que ele está falando agora. |
| **7** | **Painéis:** sessão (tempo ligado, falas, ações), camadas (ouvido, cérebro, ação, voz), ferramentas usadas, tempo em cada estado e atividade recente. À esquerda, embaixo: entrada de voz e latência. |

Para sair, feche a janela.

## 5. O que pedir: todos os comandos

Fale normalmente, como falaria com uma pessoa. Cada grupo precisa da permissão indicada (seção 6).

| O que | Exemplos | Permissão |
|---|---|---|
| **Hora e data** | "Que horas são?" / "Que dia é hoje?" | sempre liberado |
| **Programas** | "Abre a calculadora." / "Quais programas estão abertos?" / "Fecha o bloco de notas." | Abrir e fechar programas |
| **Internet** | "Abre o youtube.com." / "Pesquisa receita de bolo de cenoura." / "Resume essa notícia: g1.globo.com/..." / "Pesquisa e me conta o que é o Pix Automático." | Abrir sites e pesquisar |
| **Arquivos: ver e ler** | "O que tem na pasta Downloads?" / "Procura o arquivo orçamento nos documentos." / "Lê esse PDF para mim." | Arquivos: Só ler |
| **Arquivos: criar e mudar** | "Cria uma pasta Projetos na área de trabalho." / "Move foto.jpg para a pasta Fotos." / "Cria um arquivo lista de compras com arroz e feijão." / "Transcreve esse texto num documento do Word." | Arquivos: Ler e gravar |
| **Arquivos: apagar** | "Manda rascunho.txt para a Lixeira." (abre uma janela: só o **seu clique** em Sim apaga) | Arquivos: Ler, gravar e excluir |
| **E-mail** | "Escreve um e-mail para joao@exemplo.com avisando que chego às 10h." (ele só deixa pronto; **quem envia é você**) | Preparar e-mails |
| **Lembretes e timers** | "Me lembra em 20 minutos de tirar o bolo." / "Timer de 5 minutos." / "Quais lembretes eu tenho?" | Lembretes, anotações e som |
| **Anotações** | "Anota aí: comprar ração." / "Lê minhas anotações." | Lembretes, anotações e som |
| **Som e música** | "Aumenta o volume." / "Volume no 30." / "Pausa a música." / "Próxima." | Lembretes, anotações e som |
| **Spotify** (conectado) | "Toca Legião Urbana." / "O que está tocando?" / "Põe Evidências na fila." | Lembretes, anotações e som |
| **Tela** | "Olha minha tela: que erro é esse?" / "Isso aqui é golpe?" (ou clique no **olho**) | Olhar a tela |
| **Câmera** | "Olha pela câmera: o que é isso que estou segurando?" / "Tem alguém na sala?" | Olhar pela câmera |
| **Modo Pilot** | "Liga o modo pilot" e depois "abre a calculadora e soma 12 com 30" / "no Chrome, pesquisa previsão do tempo" / "desliga o modo pilot" | Modo Pilot |

Pedir algo desligado não faz nada de errado: ele avisa "Essa ação está desligada nas
permissões".

## 6. Permissões: o que ele pode fazer

Engrenagem > **Permissões**. **Tudo começa desligado.** A mudança vale na hora.

![Aba Permissões](img/manual/13_cfg_permissoes.png)

| Permissão | O que libera |
|---|---|
| **Arquivos: Nenhum** | Nada com arquivos. |
| **Arquivos: Só ler** | Procurar, listar, abrir e ler arquivos. |
| **Arquivos: Ler e gravar** | O de cima, mais criar pastas, arquivos e documentos do Word, mover, renomear e copiar. Nunca sobrescreve nada. |
| **Arquivos: Ler, gravar e excluir** | O de cima, mais mandar para a **Lixeira**, sempre com uma janela em que só o seu clique vale. |
| **Abrir e fechar programas** | Abrir, listar e fechar aplicativos. |
| **Abrir sites e pesquisar** | Abrir endereços, pesquisar e ler páginas e PDFs públicos para resumir. |
| **Preparar e-mails** | Deixar o e-mail pronto no seu programa de e-mail. Ele nunca envia. |
| **Lembretes, anotações e som** | Lembretes, timers, anotações, volume, música e Spotify. |
| **Olhar a tela** | Ver a sua tela só quando você pede, para explicar o que aparece. Nada é gravado. |
| **Olhar pela câmera** | Tirar uma foto pela webcam só quando você pede. Nada é gravado; a foto vai para a IA do Google. Precisa de `pip install -e .[camera]`. |
| **Modo Pilot** | Clicar, digitar e apertar teclas no PC quando você liga o modo por voz. Esc duas vezes ou mexer o mouse para; desliga sozinho após 5 minutos parado. Excluir, enviar, comprar e Enter que envia pedem o seu Sim numa janela. Nunca mexe em terminal, PowerShell, Registro, cofres de senha, editores de código nem digita senhas. O que aparece nas janelas vai para a IA do Google. Precisa de `pip install -e .[pilot]`. |
| **Modo Pilot avançado** | Junto com o Modo Pilot, libera o Win+R, o PowerShell, o Prompt de Comando e o Terminal quando você diz "liga o modo pilot avançado". Cada comando pede o seu Sim numa janela mostrando o que vai rodar. Use só se souber o que os comandos fazem. |
| **Outros discos** | Mexer fora das suas pastas pessoais (disco `D:`, pendrive). Desligado, só a sua pasta de usuário. |

**Sempre bloqueado** (não tem como ligar): arquivos de chave e senha, pastas do Windows,
Arquivos de Programas, ProgramData, a raiz dos discos, a pasta do Jarvis, terminal, PowerShell,
Prompt de Comando, Editor de Registro, executáveis, scripts e pastas de rede.

## 7. A engrenagem (configurações)

O botão de **engrenagem** abre 6 abas. Depois de mudar, clique em **Salvar e aplicar**: ele
reconecta com as escolhas novas, sem fechar a janela.

### Geral

![Aba Geral](img/manual/13_cfg_geral.png)

- **Como devo te chamar?** O seu nome (opcional).
- **Em que idioma conversamos?** Português (Brasil), Português (Portugal), Espanhol ou Inglês.
  Ele fica preso no idioma escolhido.
- **Qual é o meu jeito de falar?** A personalidade (seção 8).
- **Cores do painel:** Automática, Petróleo, Nuvem, Aurora, Aura, Brasil, Pôr do sol, Rubi ou
  Grafite. Muda na hora; fica ao salvar.
- **Qual voz eu uso?** Voz do Google (grátis) ou a sua do ElevenLabs.
- **Voz do Google:** as 8 vozes, com o botão **Ouvir**.
- **Som:** **Estou usando fone de ouvido**, **Ambiente barulhento** (TV, conversa) e
  **Anti-eco forte** (quando ele se ouve pela caixa de som), mais **Testar som** e
  **Testar microfone**.
- **Visual:** o visual atual e o botão para escolher outro.

### Chave do Google

![Aba Chave do Google](img/manual/13_cfg_chave.png)

Mostra só o final da chave salva (`…abcd`). Para trocar: **Criar minha chave grátis**, cole a
chave nova e clique em **Testar** e depois em **Salvar e aplicar**. Se a chave parar de
funcionar, aparece o aviso com o botão **Atualizar chave**.

### Voz personalizada (ElevenLabs)

![Aba ElevenLabs](img/manual/13_cfg_elevenlabs.png)

Opcional e pago: troca a voz do Google por uma voz do ElevenLabs (inclusive uma clonada da sua
própria voz). Crie a chave no ElevenLabs com as permissões **Text to Speech** e
**Voices: read**, cole aqui, clique em **Buscar minhas vozes** e escolha. **Testar a voz** gasta
créditos do seu plano. **Voltar para a voz do Google** desliga.

> Nunca clone a voz de outra pessoa sem autorização dela.

### Spotify

Conecta o seu Spotify (precisa de Premium). Veja a [seção 11](#11-spotify).

### Sobre

Versão, link do repositório, a caixinha **Avisar quando sair versão nova** e os botões para
abrir a pasta das configurações e a dos logs.

## 8. Personalidades e personagens

Engrenagem > **Geral** > **Qual é o meu jeito de falar?**

| Personalidade | Nome dele | Personagem |
|---|---|---|
| **Mordomo Jarvis** (padrão) | Jarvis | os visuais de sempre |
| **Mineiro** | Pão de Queijo | um pão de queijo com cafezinho |
| **Nordestino** | Nordestino | bonequinho de chapéu de palha |
| **Carioca** | Malandro | malandro de panamá e palito na boca |
| **Gaúcho** | Gaúcho | chapéu de aba reta, bigodão e lenço vermelho |
| **Brasileiro raiz** | Raiz | boné BR, óculos espelhado e correntinha |
| **Oxente IA** (oficial Brasil) | Caramelo | o vira-lata caramelo |

![Cão Caramelo](img/manual-1.0.2/01_cao_caramelo.png)

- Cada personalidade **atende pelo nome dela** ("Caramelo, toca um forró"); "Jarvis" sempre
  funciona.
- A **Oxente IA** mistura todos os sotaques e as gírias da internet e abre com
  "Oxente, meu consagrado!".
- Muda **só o jeito de falar**. Permissões e segurança continuam iguais. Sem palavrão e sem
  piada com sotaque de ninguém.
- Vale em Português (Brasil).

Tudo em detalhes, com prints numerados: [manual ilustrado da 1.0.2](MANUAL-1.0.2.md).

## 9. Vozes

| Voz | Jeito |
|---|---|
| Charon | Masculina, grave e calma (padrão) |
| Puck | Masculina, animada |
| Kore | Feminina, firme |
| Fenrir | Masculina, empolgada |
| Aoede | Feminina, leve |
| Leda | Feminina, jovem |
| Orus | Masculina, firme |
| Zephyr | Feminina, clara |

Troque em engrenagem > **Geral** (clique em **Ouvir** para escutar antes). Quer uma voz só sua?
Veja a aba **Voz personalizada (ElevenLabs)**.

## 10. Visuais

Clique em **Trocar visual** (no Mordomo Jarvis) e escolha a animação do meio da tela. A troca
vale na hora e fica salva.

![Escolha do visual](img/manual/12_visuais.png)

Galáxia Neural (padrão), Globo, Córtex Neural, Reator de Plasma, Holograma, Mapa Mental, Esfera
Holográfica, Aura e Globo Cognitivo. Todos reagem à voz e mudam de cor com o estado (ouvindo,
pensando, falando).

## 11. Spotify

Com o Spotify conectado (**precisa de Spotify Premium**): "toca Legião Urbana", "põe a playlist
de rock", "o que está tocando?", "pula a música", "põe essa na fila", "liga o aleatório",
"volume do Spotify no 40".

![Aba Spotify](img/manual-1.0.2/06_spotify.png)

1. Engrenagem > **Spotify** > **Abrir o painel do Spotify** e entre com a conta Premium.
2. **Create app**; em **Redirect URIs**, cole o endereço do botão **Copiar**; marque
   **Web API** e salve.
3. Copie o **Client ID**, cole no Jarvis e clique em **Conectar**. No navegador, clique em
   **Agree**.

Sem conectar, ele continua pausando e pulando a música pelas teclas de mídia. Guia completo:
[SPOTIFY.md](SPOTIFY.md).

## 12. Segurança e privacidade

- **Lista fechada de ações:** a IA só usa as ferramentas do Jarvis. Nunca roda comandos livres.
- **Permissões começam desligadas** e valem na hora da ação.
- **Apagar só com o seu clique** numa janela do Windows; o arquivo vai para a Lixeira. Se ninguém
  clicar, vale "Não".
- **Nunca sobrescreve** arquivos. Pastas do sistema e a pasta do Jarvis ficam protegidas.
- **E-mail nunca é enviado** por ele.
- **As chaves ficam no seu computador** (`%APPDATA%\Jarvis\.env`), nunca aparecem no log, e a
  tela mostra só o final delas.
- **Spotify:** login seguro (PKCE), retorno só no próprio computador, e ele só controla o
  player.
- **Privacidade:** o que ele lê (arquivo, site, sua tela) vai para o Google, para a IA entender.
  Não peça para ele ler coisas que você não quer enviar.

Detalhes: [SEGURANCA.md](SEGURANCA.md).

## 13. Problemas comuns

| O que acontece | O que fazer |
|---|---|
| Ele diz "Essa ação está desligada nas permissões" | De propósito: ligue a permissão na aba **Permissões**. |
| Ele responde à própria voz | Ligue **Anti-eco forte** (Geral > Som) ou use fone de ouvido. |
| Ele responde ao barulho da casa | Ligue **Ambiente barulhento** (Geral > Som). |
| "Estou tendo problemas com a sua internet" | Ele reconecta sozinho; espere e fale de novo. |
| Respondeu em outro idioma | Confira o idioma em **Geral**: ele fica preso no escolhido. |
| Ele não me ouve | Confira o microfone padrão do Windows e a permissão de microfone. Use **Testar microfone**. |
| Voz robótica ou com som de telefone | Clique em **Testar som**. Com fone Bluetooth, use o microfone do computador. |
| Algo com o Spotify | Veja a tabela em [SPOTIFY.md](SPOTIFY.md#problemas-comuns). |
| Qualquer outro problema | Engrenagem > **Sobre** > Logs > **Abrir pasta**: o erro completo fica registrado lá. |

Lista completa: [README > Problemas comuns](../README.md#problemas-comuns).

---

Produzido por **Mateus Maia Miranda**, Engenheiro de Software Sênior e Especialista em IA
([@mateusmirandaia.ia](https://www.instagram.com/mateusmirandaia.ia/)).
