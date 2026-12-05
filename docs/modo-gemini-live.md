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
| `GEMINI_INATIVIDADE_S` | `120` | Segundos sem conversa até a ponte encerrar a sessão, para não enviar silêncio ao Google à toa. |

## Ferramentas, tela e rosto

O Gemini usa ferramentas durante a conversa. As da placa só aparecem se ela as oferecer, então a mesma ponte serve para a Spotpear com tela colorida e para a placa da protoboard com OLED.

| Você diz, por exemplo | O que acontece |
|---|---|
| "Que horas são?" | Responde e mostra um **relógio** na tela |
| "Vai chover amanhã?" | Consulta o Open-Meteo, responde e mostra o **cartão do clima** |
| "O que eu tenho hoje?" | Lê a agenda do Google e mostra os **compromissos** (precisa de `AGENDA_ICS`) |
| "Quem vai estar na reunião das 11h?" | Diz os **participantes** do compromisso, sem contar você e quem recusou o convite |
| "Aumenta o volume", "diminui o brilho" | Ajusta a placa pelas ferramentas dela |
| "Põe o tema claro" | Troca o tema da tela |
| "Você é muito fofa!" | O rosto fica **apaixonado** e a resposta é carinhosa |
| "Kkkk", "que engraçado" | O rosto **ri** |
| "Tchau!" | Despede-se e encerra a conversa |

Como funciona por dentro:
- **Cartões:** a ponte desenha o PNG no tamanho da tela e a placa o baixa por um endereço aleatório que expira em 5 minutos. Placas sem tela colorida não recebem cartões.
- **Rosto:** a emoção vem do que você disse, detectada na própria ponte, sem custo e antes da resposta começar. A placa não envia toques na tela ao servidor, então o carinho é pela voz.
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
| A conversa encerra sozinha | Tempo de inatividade atingido | Aumentar `GEMINI_INATIVIDADE_S` |
