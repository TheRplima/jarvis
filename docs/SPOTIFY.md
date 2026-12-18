# Spotify no Jarvis

Com o Spotify conectado, você controla a sua música por voz:

- "Jarvis, toca Legião Urbana." / "Toca a música Tempo Perdido."
- "Põe a playlist de rock." / "Toca o álbum Acústico MTV."
- "O que está tocando?"
- "Pula a música." / "Volta a música." / "Pausa." / "Continua."
- "Põe Evidências na fila."
- "Liga o aleatório." / "Volume do Spotify no 40."

Numa personalidade, chame pelo nome dela: "Caramelo, toca um forró", "Pão de Queijo, pula a
música". "Jarvis" continua funcionando.

É **opcional**. Sem conectar, o Jarvis continua pausando, continuando e pulando a música pelas
teclas de mídia do Windows (funciona com o Spotify e com qualquer player aberto).

## Antes de começar: o que precisa

| Precisa | Por quê |
|---|---|
| **Spotify Premium** | O Spotify só deixa programas controlarem a música de contas Premium, e só quem tem Premium pode criar o app de desenvolvedor. |
| **Um app seu no Spotify** | O Jarvis é grátis e de código aberto: não existe um "app do Jarvis" compartilhado. Cada pessoa cria o próprio app (grátis, uns 5 minutos). O app é do tipo pessoal: além de você, até 5 outras contas podem usar, se você liberar. |
| **O Spotify aberto em algum aparelho** | Computador, celular ou caixa de som. Se nada estiver aberto, o Jarvis tenta abrir o Spotify do computador sozinho. |
| **Permissão "Lembretes, anotações e som"** | Engrenagem > **Permissões**. É a mesma que controla o volume e a música. |

## Passo a passo

### 1. Crie o seu app no Spotify

1. Abra o Jarvis, clique na **engrenagem** e vá na aba **Spotify**.
2. Clique em **Abrir o painel do Spotify** (abre o painel de desenvolvedor no navegador) e entre
   com a sua conta **Premium**. Na primeira vez, o Spotify pede para aceitar os termos de
   desenvolvedor.
3. Clique em **Create app**.
4. Preencha:
   - **App name**: o que quiser, por exemplo `Meu Jarvis`.
   - **App description**: o que quiser, por exemplo `Assistente de voz`.
   - **Redirect URIs**: cole **exatamente** `http://127.0.0.1:8765/callback` e clique em **Add**.
     Na aba Spotify do Jarvis tem o botão **Copiar** para pegar esse endereço sem erro.
   - **Which API/SDKs are you planning to use?**: marque **Web API**.
5. Aceite os termos e clique em **Save**.
6. Na página do app, copie o **Client ID** (32 letras e números). Você **não** precisa do
   **Client secret**: o Jarvis usa o login seguro sem senha do app (PKCE).

### 2. Conecte o Jarvis

1. Volte para a aba **Spotify** do Jarvis e cole o **Client ID**.
2. Clique em **Conectar**. O login do Spotify abre no navegador.
3. Entre (se pedir) e clique em **Agree** (Concordo).
4. Aparece a página "Spotify conectado!". Pode fechar a aba e voltar ao Jarvis: a situação muda
   para **conectado**. Você tem 3 minutos para fazer o login; se passar, é só clicar em
   Conectar de novo.

Pronto. Não precisa clicar em Salvar: a conexão vale na hora.

### 3. (Opcional) Libere outras contas

Se outra pessoa da casa quiser usar o mesmo app, no painel do Spotify abra o app, vá em
**User Management** e adicione o nome e o e-mail da conta Spotify dela (até 5 contas). Ela
também precisa de Premium.

## O que o Jarvis guarda e o que ele pode fazer

- Ele guarda só a **autorização** do Spotify (um *refresh token*) e o Client ID, no mesmo
  arquivo das outras chaves (`%APPDATA%\Jarvis\.env`). A autorização nunca aparece na tela nem
  nos logs.
- Ele pede ao Spotify só três permissões: **ver o que está tocando**, **ver os aparelhos** e
  **controlar o player**. Ele não lê nem muda as suas playlists, não segue ninguém, não vê seus
  dados de pagamento e não publica nada.
- O login usa **PKCE**: não existe senha do app guardada no computador. A volta do login é
  recebida por um servidorzinho que só escuta no próprio computador (`127.0.0.1`), só no
  caminho `/callback`, só durante o login e só aceita a resposta que bate com o código
  aleatório (*state*) que o Jarvis criou.
- **Desconectar**: na aba Spotify, clique em **Desconectar** (apaga a autorização do
  computador). Para cortar de vez pelo lado do Spotify, entre na sua conta do Spotify, em
  **Apps** (aplicativos com acesso), e remova o seu app.

## Problemas comuns

| O que acontece | O que fazer |
|---|---|
| "O Spotify não está conectado" | Faça o passo a passo acima. Sem conectar, ele ainda pausa e pula pelas teclas de mídia. |
| "O Spotify não aceitou o login" | Confira se o **Redirect URI** no app do Spotify é **exatamente** `http://127.0.0.1:8765/callback` (sem barra no fim, com `127.0.0.1` e não `localhost`) e se você clicou em **Save** no painel. |
| A página do Spotify diz "INVALID_CLIENT: Invalid redirect URI" | O mesmo caso acima: o endereço de retorno no app está diferente. |
| "Esse Client ID não parece certo" | Copie de novo o **Client ID** (32 letras e números) da página do app. Não use o Client secret. |
| "Porta 8765 ocupada" | Outro programa está usando essa porta. Feche-o (ou reinicie o computador) e clique em Conectar de novo. |
| "O Spotify só deixa controlar a música com conta Premium" | A conta conectada não é Premium. Conecte com uma conta Premium. |
| "Não achei o Spotify aberto em nenhum aparelho" | Abra o Spotify no computador ou no celular, toque qualquer coisa uma vez e peça de novo. |
| "O Spotify recusou o acesso salvo" | A autorização foi cortada (você removeu o app na conta, trocou a senha ou o app foi apagado). Clique em **Conectar de novo**. |
| Ele diz "Essa ação está desligada nas permissões" | Ligue **Lembretes, anotações e som** na aba **Permissões**. |
| "O Spotify pediu para esperar um pouco" | Muitos pedidos em pouco tempo: espere alguns segundos. |
| A página de login não abriu | Confira se o navegador padrão do Windows está configurado. O Jarvis abre o endereço do Spotify no navegador padrão. |

## Para desenvolvedores

- Código: `src/jarvis/spotify.py` (login PKCE, servidor de retorno, renovação do token, chamadas
  da Web API com `truststore`) e `src/jarvis/tools/spotify_tools.py` (as ferramentas
  `spotify_play`, `spotify_control`, `spotify_now_playing` e `spotify_add_to_queue`).
- Escopos pedidos: `user-read-playback-state user-modify-playback-state
  user-read-currently-playing`.
- Variáveis no `.env` do usuário (gravadas pela janela): `SPOTIFY_CLIENT_ID` e
  `SPOTIFY_REFRESH_TOKEN`. O Jarvis só lê essas duas do `.env` do usuário, nunca do `.env` do
  projeto nem do ambiente.
- Toda falha (sem internet, sem Premium, sem aparelho, acesso revogado, limite) vira uma frase
  curta que a IA fala. Os pedidos HTTP têm tempo limite de 5 s, para a ferramenta sempre
  responder antes do tempo limite dela (20 s).
- Testes: `tests/test_spotify.py` (Spotify simulado, sem internet).
