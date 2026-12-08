# Modo Gemini Live

Neste modo o Gemini Live recebe a voz da placa e responde em voz, sem Whisper, Claude nem voz local. A conversa soa mais natural (entonação, pausas, tom) e o Gemini pode pesquisar no Google. A placa não muda nada: só a ponte muda de modo.

```
Placa ──Opus 16 kHz──> Ponte ──PCM 16 kHz──> Gemini Live ──PCM 24 kHz──> Ponte ──Opus 24 kHz──> Placa
```

## Comparação com o modo Claude

| | Modo Claude (`LLM=claude`) | Modo Gemini (`LLM=gemini`) |
|---|---|---|
| Quem entende a fala | Whisper, na ponte | Gemini |
| Quem pensa | Claude, pela sua assinatura | Gemini |
| Quem fala | Voz local (Piper ou Kokoro) | Gemini, com voz própria |
| Pesquisa na internet | Não | Sim (`GEMINI_BUSCA=1`) |
| Tempo até a voz (placa simulada, 05/12/2026) | 3,2 a 4,6 s | 0,8 a 1,0 s |
| Custo | Assinatura do Claude | Grátis com limites, ou cerca de US$ 0,023 por minuto de conversa no plano pago |
| Privacidade | Conversa vai para a Anthropic | Conversa vai para o Google; na camada grátis pode ser usada para treinar os modelos |

## 1. Criar a chave

1. Abra https://aistudio.google.com/apikey e crie uma chave. Para a camada grátis, escolha **"Criar chave em um novo projeto"** ou um projeto **sem faturamento**. Uma chave de projeto com faturamento ligado é tratada como plano pago e, sem saldo, o Google recusa a conexão.
2. Decida o plano:
   - **Grátis:** tem limite de uso, e o Google pode usar as conversas para melhorar os produtos dele.
   - **Pago:** ative o faturamento no AI Studio e faça uma recarga mínima de US$ 5. As conversas não são usadas para treino.
   - Os créditos do teste grátis do Google Cloud **não** pagam o Gemini (regras oficiais de 2026).
3. Salve a chave no `.env` sem que ela apareça na tela:

```bash
read -rsp "Cole a chave: " K && printf '\nGEMINI_API_KEY=%s\n' "$K" >> .env && unset K && echo " Chave salva."
```

## 2. Ativar o modo

No `.env`:

```
LLM=gemini
```

Reinicie a ponte (`docker compose up -d` no Docker, ou `.venv/bin/python -m ponte` no PC). O log mostra `Respostas: Gemini Live`. Para voltar ao Claude, troque para `LLM=claude`.

## 3. Opções

| Variável | Padrão | Para que serve |
|---|---|---|
| `GEMINI_MODEL` | `gemini-3.8-live` | Modelo do Gemini Live. |
| `GEMINI_VOICE` | `Kore` | Voz. Femininas: `Kore`, `Aoede`, `Leda`, `Zephyr`. Masculinas: `Puck`, `Charon`, `Fenrir`, `Orus`. O robô fala de si no gênero da voz. |
| `GEMINI_BUSCA` | `1` | Permite pesquisar no Google. `0` desliga. |
| `MEMORIA_MIN` | `120` | Memória de curto prazo: por quantos minutos o robô lembra das últimas trocas de cada placa. `0` desliga. |
| `TEMA` | `manual` | Tema padrão até alguém escolher por voz. `auto`: escuro do pôr ao nascer do sol, na cidade de `CIDADE_PADRAO`. |
| `SEU_NOME` | vazio | Seu nome, para o robô chamar você por ele. |
| `PESQUISA` | `auto` | Quem pesquisa na internet: `auto` (o Gemini, se houver chave própria, com o Claude de reserva), `gemini`, `claude` ou `nao`. |
| `PESQUISA_GEMINI_API_KEY` | vazio | Chave de um projeto com cobrança ativada, usada só para a busca do Google. |
| `PESQUISA_MODELO` | vazio | Modelo que pesquisa, quando há um provedor só. O padrão é `gemini-3.5-flash` ou `claude-haiku-5-5`. |
| `PESQUISA_MAX_MES` | `1500` | Máximo de pesquisas por mês, por provedor, para o uso caber na cota grátis do Google. |
| `GEMINI_INATIVIDADE_S` | `10` | Segundos de silêncio, depois da resposta do robô, até ele parar de ouvir (mínimo 3). Para falar de novo, diga a palavra de ativação ou toque na tela. |

## Ferramentas, tela e rosto

O Gemini usa ferramentas durante a conversa. As da placa só aparecem se ela as oferecer, então a mesma ponte serve para a Spotpear com tela colorida e para a placa da protoboard com OLED.

| Você diz, por exemplo | O que acontece |
|---|---|
| "Que horas são?" | Responde e mostra um **relógio** na tela |
| "Vai chover amanhã?" | Consulta o Open-Meteo, responde e mostra o **cartão do clima** |
| "O que eu tenho hoje?" | Lê a agenda do Google e mostra os **compromissos** (precisa de `AGENDA_ICS`) |
| "Quem vai estar na reunião das 11h?" | Diz os **participantes** do compromisso, sem contar você e quem recusou o convite |
| "Aumenta o volume", "diminui o brilho" | Ajusta a placa pelas ferramentas dela |
| "Tema claro", "tema escuro", "tema automático" | Escolhe o modo do tema da tela |
| "Quanto está o dólar?", "quanto é 100 euros em reais?", "e o bitcoin?" | Consulta a **cotação** de agora e mostra o valor em destaque, com a variação do dia |
| "Coloca um alarme para as 7h", "me lembra do remédio em 30 minutos" | Marca o **alarme ou lembrete** na placa (precisa do firmware Boxia) |
| "Coloca um timer de 10 minutos", "quanto falta no timer?" | Marca o **timer** e mostra a **contagem regressiva** na tela |
| "Me acorda às 7h de segunda a sexta", "todo dia às 22h me lembra do remédio" | Cria um alarme que **se repete** nos dias escolhidos |
| "Quais alarmes eu tenho?", "cancela o alarme" | Lista os alarmes marcados, na voz e na tela, ou cancela |
| "Como está a economia de bateria?", "desligue sozinho depois de 30 minutos parado", "nunca desligue sozinho" | Informa ou ajusta a **economia de bateria** da placa e mostra o ajuste na tela (firmware Boxia) |
| "Desliga o robô" | **Desliga a placa**. Com alarme marcado, avisa e pede confirmação (firmware Boxia) |
| "Abre o jogo de blocos", "quero o jogo da tela" | Abre o **jogo de quebrar blocos** na tela quando a conversa termina. Com um "quero jogar" sem dizer de quê, o robô pergunta se é um jogo de conversa ou o da tela (firmware Boxia, placas com toque) |
| "Ativa o modo silencioso", "desliga o modo silencioso" | Liga ou desliga o **modo silencioso**: os avisos de compromisso aparecem sem tocar. Alarmes e timers continuam tocando (firmware Boxia) |
| "Coloca o fundo retrowave no relógio", "quero o mostrador de agenda", "coloca a foto no fundo" | Troca o **mostrador e o fundo do relógio de repouso** e mostra uma prévia (firmware Boxia) |
| "Quanto foi o jogo do Brasil?", "quais as notícias de hoje?", "quanto fechou a bolsa?" | **Pesquisa na internet**, responde e mostra o **cartão** que combinar com a resposta: placar, valor, lista ou texto |
| "Conta uma história", "me conta uma curiosidade" | Conversa livre: histórias, piadas, explicações e jogos de perguntas |
| "Você é muito fofa!" | O rosto fica **apaixonado** e a resposta é carinhosa |
| "Kkkk", "que engraçado" | O rosto **ri** |
| "Tchau!" | Despede-se e encerra a conversa |

Como funciona por dentro:
- **Cartões:** no firmware Boxia a placa desenha o cartão em tela cheia a partir dos dados. No firmware oficial, a ponte desenha o PNG no tamanho da tela e a placa o baixa por um endereço aleatório que expira em 5 minutos. Placas sem tela colorida não recebem cartões. A contagem regressiva do timer só existe no firmware Boxia.
- **Rosto:** a emoção vem do que você disse, detectada na própria ponte, sem custo e antes da resposta começar. A placa não envia toques na tela ao servidor, então o carinho é pela voz.
- **Cotação:** vem da [AwesomeAPI](https://docs.awesomeapi.com.br/api-de-moedas), gratuita e sem chave. A ponte envia só os códigos das duas moedas e guarda cada cotação por 1 minuto. O câmbio acompanha o mercado, então à noite e no fim de semana o robô informa o último fechamento e diz de quando ele é. Se a fonte não tiver a moeda ou estiver fora do ar, o robô recorre à pesquisa na internet. Para ações e índices, a pesquisa é sempre o caminho.
- **Timer:** um pedido com prazo em minutos, de até 24 horas, vira um timer. A placa conta pelo próprio relógio e mostra a contagem regressiva em tela cheia. Com o robô parado, a contagem fica junto do relógio de repouso até o tempo acabar: em destaque no mostrador simples e numa linha só nos mostradores completo e de agenda, sem esconder os compromissos. Prazos maiores viram lembretes com data, sem contagem.
- **Alarmes:** a ponte só converte o pedido em segundos. Quem guarda e toca é a placa, então o alarme funciona com a ponte desligada ou sem internet. São até 8 alarmes, com no máximo 31 dias de antecedência. O toque começa em pelo menos 70% do volume e sobe até 100%, mesmo com a conversa em volume baixo. Com um alarme marcado, a placa não desliga sozinha para economizar bateria.
- **Relógio de repouso e aviso de compromisso:** no firmware Boxia, a placa busca na ponte a cada 10 minutos, fora das conversas, os próximos compromissos e o clima. O relógio de repouso mostra essas informações, e a placa toca e mostra o compromisso `AGENDA_AVISO_MIN` minutos antes de ele começar (10 por padrão; 0 desliga o aviso). Precisa de `AGENDA_ICS` para os compromissos e de `CIDADE_PADRAO` para o clima. Veja [Relógio de repouso](../firmware/README.md#relógio-de-repouso) e [Foto de fundo](foto-de-fundo.md).
- **Economia de bateria:** fora do carregador, a placa escurece a tela depois de 60 segundos parada e, por padrão, nunca desliga sozinha. Os dois tempos são ajustados por voz e ficam guardados na placa. Veja [Economia de bateria](../firmware/README.md#economia-de-bateria).
- **Primeira conversa:** a placa leva um instante para informar as ferramentas que tem. Na primeira conversa depois que a ponte inicia, a ponte espera essa lista por até 4 segundos antes de abrir a sessão, guardando o que você fala. Nas conversas seguintes a lista já é conhecida.
- **Pesquisa:** a camada grátis do Gemini não pesquisa no Google. A ponte então oferece ao modelo a ferramenta `pesquisar_na_internet`, respondida por um provedor de pesquisa. O robô avisa antes que vai pesquisar. Junto da resposta, o provedor pode devolver o campo `cartao`, de um dos tipos `placar`, `valor`, `lista` ou `texto`. A ponte confere e corta esses dados antes de mandá-los para a tela, e ignora o cartão que vier incompleto. Veja [Pesquisa na internet](#pesquisa-na-internet).
- **Agenda:** usa o endereço secreto no formato iCal do Google Agenda, só leitura, atualizado a cada 5 minutos. Para criar eventos seria preciso OAuth, ainda não implementado.

### Configurar a agenda

1. No Google Agenda pelo computador, abra **Configurações**, clique na agenda desejada, vá em **Integrar agenda** e copie o **Endereço secreto no formato iCal**. Em contas de empresa, o administrador pode ter desativado essa opção.
2. Na pasta `ponte`, rode o comando abaixo e cole o endereço. Ele não aparece na tela:

```bash
python3 scripts/configurar.py agenda
```

3. Repita os passos 1 e 2 para cada agenda que quiser incluir (Pessoal, Família, trabalho...). O robô junta todas.
4. Reinicie a ponte com `docker compose up -d`. O log mostra `agenda do Google` na linha do modo.

O endereço secreto dá acesso de leitura à agenda sem login: trate como senha. Se vazar, use **Redefinir** no Google Agenda e adicione o novo. Para remover todas: `python3 scripts/configurar.py agenda --limpar`.

## Pesquisa na internet

Há dois provedores. Com os dois configurados, a ponte usa o Gemini e recorre ao Claude se ele falhar.

| Provedor | Tempo | Custo | O que precisa |
|---|---|---|---|
| Claude | 10 a 20 segundos | Nenhum além da assinatura | `CLAUDE_CODE_OAUTH_TOKEN`, o mesmo do modo Claude |
| Gemini | Poucos segundos | Centavos por mês em uso doméstico | `PESQUISA_GEMINI_API_KEY`, de um projeto com cobrança ativada |

O Claude roda só com a ferramenta de busca, sem acesso a arquivos ou comandos. A pergunta pesquisada é enviada ao provedor (Anthropic ou Google). A ponte faz no máximo 30 pesquisas por hora e `PESQUISA_MAX_MES` por mês (a contagem fica gravada e continua depois de um reinício), e reaproveita a resposta de uma pergunta repetida em seguida.

### Chave do Gemini só para a pesquisa

A busca do Google só funciona em projetos com cobrança ativada. Para a conversa por voz continuar grátis, use **dois projetos**: o da `GEMINI_API_KEY` fica sem cobrança, e um projeto novo, com cobrança, serve só para pesquisar.

1. No [Google AI Studio](https://aistudio.google.com/apikey), clique em **Criar chave de API** e escolha **criar um projeto novo**. Não use o projeto da chave de voz.
2. Na lista de chaves, no projeto novo, clique em **Configurar faturamento** e vincule uma conta de faturamento. Se o Google pedir crédito pré-pago, o valor que você colocar é o teto de gasto: sem crédito, a chave responde com erro 402 e a ponte usa o Claude.
3. No [Console do Google Cloud](https://console.cloud.google.com/billing/budgets), crie um **orçamento** só para esse projeto, com alertas por e-mail. O orçamento avisa, mas não bloqueia o gasto: quem limita o uso é o `PESQUISA_MAX_MES` da ponte.
4. No `.env`, preencha `PESQUISA_GEMINI_API_KEY` com a chave nova e reinicie a ponte. A linha de início passa a mostrar "pesquisa pelo Gemini".

O Google oferece uma cota mensal grátis de buscas e cobra por busca feita depois dela, além dos tokens de texto de cada resposta. Uma pergunta pode gerar mais de uma busca. Confira os valores atuais na [página de preços](https://ai.google.dev/gemini-api/docs/pricing) antes de ativar.

## Memória de curto prazo

Cada vez que a placa acorda, o Gemini começa uma conversa nova. Para a conversa seguinte ter contexto ("e amanhã?" depois de perguntar do clima), a ponte guarda as últimas 8 trocas de cada placa por `MEMORIA_MIN` minutos e as entrega ao modelo no começo da conversa.

- A memória fica só na memória da ponte: nada vai para o disco, e tudo some quando ela reinicia.
- Ela não guarda fatos para sempre. Para o robô saber o seu nome, use `SEU_NOME`.

## Tema da tela

O tema tem três modos, escolhidos por voz: "tema claro", "tema escuro" ou "tema automático". No automático, a tela fica escura do pôr ao nascer do sol da sua cidade (horários do Open-Meteo).

- **Claro e escuro são escolhas fixas:** valem até você pedir outro modo. Pedir um deles sai do automático.
- **`TEMA` no `.env` é só o padrão**, usado enquanto ninguém escolheu um modo por voz: `auto` ou `manual`.
- **Firmware Boxia:** a escolha e os horários do sol ficam guardados na placa, que troca o tema sozinha na hora certa, mesmo sem conversa e depois de reiniciar.
- **Firmware oficial:** a ponte só alcança a placa durante uma conversa, então acerta o tema no começo de cada uma. A escolha por voz fica na memória da ponte e volta ao padrão quando ela reinicia.

## Como funciona

- A busca na internet pode ser recusada por cota na camada grátis, mesmo com pouco uso. Quando isso acontece, a ponte segue a conversa sem busca, avisa no log e tenta de novo depois de 1 hora.
- O Gemini detecta sozinho quando você parou de falar. O `SILENCE_MS` não vale neste modo.
- Apertar o BOOT enquanto o robô fala interrompe a resposta.
- A conversa guarda o histórico enquanto a placa estiver conectada. Se a conexão com o Google cair, a ponte retoma a mesma conversa.
- O Whisper não é carregado. A voz local continua carregada só para avisar em voz quando o Gemini não responde.

## Diagnóstico

| Sintoma | Causa provável | O que fazer |
|---|---|---|
| A ponte não inicia e pede `GEMINI_API_KEY` | Chave ausente no `.env` | Criar e salvar a chave (passo 1) |
| O robô diz que não conseguiu falar com o Gemini | Chave inválida, limite da camada grátis ou modelo indisponível | Ver o erro no log da ponte; conferir a chave e o `GEMINI_MODEL` |
| Log: `plano pago sem saldo` | A chave é de um projeto com faturamento ligado | Criar a chave num projeto sem faturamento, ou adicionar saldo no AI Studio |
| Log: `recusou a busca na internet por cota` | Cota de busca da camada grátis | Nada a fazer: a conversa continua sem busca. Para desligar a tentativa, use `GEMINI_BUSCA=0` |
| O robô responde em português de Portugal ou em outra língua | O modelo escolheu o idioma pelo áudio | Falar uma frase completa em português; testar outra voz |
| O robô para de ouvir cedo demais | O tempo de silêncio está curto para o seu ritmo | Aumentar `GEMINI_INATIVIDADE_S` |
