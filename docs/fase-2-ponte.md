# Fase 2: ponte própria com o Claude

Objetivo: trocar o servidor oficial do XiaoZhi por uma ponte que roda no seu PC. A placa continua com o mesmo firmware da fase 1. Só muda o endereço com que ela conversa.

**Critério de pronto:** você aperta o BOOT, faz uma pergunta em português e o robô responde em português, com a resposta vinda do Claude.

## Como funciona

```
Placa ──Opus 16 kHz──> Ponte (PC)                                   ──Opus 24 kHz──> Placa
                       1. detecta o fim da fala (webrtcvad)
                       2. voz para texto (Whisper large-v3-turbo, na GPU)
                       3. Claude pela sua assinatura, frase a frase
                       4. texto para voz (Kokoro, voz feminina pf_dora; ou Piper, voz masculina)
```

A ponte tem duas partes, na mesma porta:

| Endereço | Função |
|---|---|
| `POST /xiaozhi/ota/` | A placa pergunta onde fica o servidor. A ponte responde com o endereço do WebSocket, sem oferecer atualização de firmware e sem pedir ativação. |
| `GET /xiaozhi/v1/` (WebSocket) | A conversa: áudio da placa, mensagens de estado e áudio da resposta. |

A voz começa a tocar assim que a primeira frase da resposta fica pronta. As frases seguintes são geradas enquanto a anterior toca.

### Como o Claude é chamado

A ponte usa o **Claude Code** pelo Claude Agent SDK (`claude-agent-sdk`), com o login da sua assinatura Pro ou Max feito no PC. Não há chave de API nem cobrança por uso: cada resposta conta no limite de uso do plano, o mesmo que você usa no claude.ai e no Claude Code.

- O SDK traz o próprio executável do Claude Code. Não é preciso instalar o comando `claude`.
- A sessão do Claude Code roda sem nenhuma ferramenta: ela não lê arquivos nem executa comandos. Só conversa.
- Cada conversa com a placa abre uma sessão própria, que guarda o histórico até a conversa terminar.
- O login da assinatura é para uso pessoal. A documentação do Agent SDK proíbe oferecer esse login em produtos para outras pessoas. Se a sua conta for de um plano da empresa, confira também a política interna.

O código está em [`ponte/`](../ponte). O protocolo seguido é o documentado em `docs/websocket.md` e `docs/ota.md` do repositório `78/xiaozhi-esp32`.

## 1. Pré-requisitos

- **Login do Claude Code com a sua assinatura** no PC. Para conferir, rode `ponte/.venv/lib/python3.12/site-packages/claude_agent_sdk/_bundled/claude auth status`: deve aparecer `"loggedIn": true` e `"authMethod": "claude.ai"`. Se não estiver logado, rode o mesmo executável com `auth login`.
- **Nenhuma `ANTHROPIC_API_KEY` no ambiente.** Se ela existir, o Claude Code passa a cobrar pela chave. A ponte remove essa variável do próprio processo por segurança.
- PC e placa **na mesma rede**, e a placa numa rede Wi-Fi de 2,4 GHz.
- **IP fixo para o PC.** A placa grava o endereço da ponte. Se o roteador der outro IP ao PC, a placa perde a conexão. Reserve o IP do PC no roteador (reserva de DHCP).
- **Porta 8000 liberada.** Se o firewall do Ubuntu estiver ativo (`sudo ufw status`), libere com `sudo ufw allow 8000/tcp`.

## 2. Instalação

Para instalar:

```bash
cd boxia/ponte
```

```bash
python3 -m venv .venv
```

```bash
.venv/bin/pip install -e ".[dev,gpu]"
```

```bash
.venv/bin/python scripts/baixar_vozes.py
```

O script baixa o Kokoro int8 (cerca de 120 MB, com o SHA-256 conferido) e a voz do Piper.

O Whisper (cerca de 1,6 GB) é baixado automaticamente na primeira vez que a ponte inicia.

## 3. Configuração

A ponte funciona sem configuração. Para mudar algum valor, copie o exemplo e edite o `.env`:

```bash
cp .env.example .env
```

| Variável | Padrão | Para que serve |
|---|---|---|
| `LLM` | `claude` | `eco` faz o robô repetir o que você disse. Serve para testar a placa sem usar o limite do plano. `gemini` usa o Gemini Live no lugar de Whisper, Claude e voz local: veja [modo Gemini Live](modo-gemini-live.md). |
| `PONTE_MODEL` | `claude-opus-5-5` | Modelo do Claude. `claude-haiku-5-5` responde mais rápido e gasta menos do limite do plano, com respostas menos elaboradas. |
| `PONTE_EFFORT` | `low` | Quanto o modelo pensa antes de responder. `low` é o mais rápido. |
| `PUBLIC_URL` | detectado | Endereço pelo qual a placa chega à ponte, por exemplo `http://192.168.0.10:8000`. Preencha se a detecção pegar a interface errada. |
| `PONTE_SEGREDO` | vazio | Protege a ponte com um segredo na URL de OTA. Opcional na rede local, obrigatório na internet. Veja a [fase 3](fase-3-vps.md). |
| `PLACAS_PERMITIDAS` | vazio | MACs das placas que podem usar a ponte, separados por vírgula. |
| `PORT` | `8000` | Porta da ponte. |
| `TTS` | `kokoro` | Motor de voz. `kokoro`: voz feminina e mais natural, cerca de 0,3 s por frase na CPU. `piper`: voz masculina, cerca de 0,06 s por frase. |
| `KOKORO_VOICE` | `pf_dora` | Voz do Kokoro: `pf_dora` (feminina), `pm_alex` ou `pm_santa` (masculinas). O robô fala de si no gênero da voz. |
| `KOKORO_SPEED` | `1.0` | Velocidade da fala do Kokoro. |
| `SILENCE_MS` | `700` | Silêncio, em milissegundos, para considerar que você terminou de falar. Aumente se o robô cortar você no meio da frase. |

## 4. Rodar a ponte

```bash
cd boxia/ponte
```

```bash
.venv/bin/python -m ponte
```

Quando estiver pronta, a ponte mostra a linha:

```
URL de OTA para configurar na placa: http://192.168.0.10:8000/xiaozhi/ota/
```

Anote essa URL. Ela é usada no passo 6.

## 5. Testar sem a placa

Com a ponte rodando, abra outro terminal na pasta `ponte` e rode:

```bash
.venv/bin/python scripts/placa_simulada.py "Qual é a capital da França?"
```

Se a ponte tiver `PONTE_SEGREDO`, passe a URL de OTA completa que ela mostrou: `--ota "http://192.168.0.10:8000/xiaozhi/ota/SEU_SEGREDO/"`.

O script faz exatamente o que a placa faz: pede a configuração, abre o WebSocket, envia a pergunta como áudio Opus e grava a resposta em `resposta.wav`. No fim ele mostra a latência entre o fim da fala e o primeiro áudio da resposta.

Resultados dos testes feitos em 14/11/2026:

| Modo | Transcrição | Fim da fala até o primeiro áudio |
|---|---|---|
| `eco` | 0,6 s | 1,2 s |
| Claude pela assinatura (`claude-opus-5-5`, esforço `low`), primeira pergunta da conversa | 0,6 s | 2,8 s |

Os tempos incluem 0,7 s de espera pelo silêncio. A primeira pergunta de cada conversa inclui a abertura da sessão do Claude Code. As seguintes tendem a ser mais rápidas, mas isso ainda não foi medido.

## 6. Apontar a placa para a ponte

1. Coloque a placa em modo de configuração de Wi-Fi. Se ela ainda não tem Wi-Fi salvo, ela já inicia nesse modo e cria a rede `Xiaozhi-` seguida de um código. Se já tem, aperte o BOOT enquanto ela tenta se conectar, logo depois de ligar.
2. Conecte o celular na rede `Xiaozhi-...` e abra `http://192.168.4.1`.
3. Informe a sua rede Wi-Fi de 2,4 GHz.
4. Abra a aba **Avançado** e preencha a **URL de OTA** com a URL do passo 4, por exemplo `http://192.168.0.10:8000/xiaozhi/ota/`. A barra no final é obrigatória.
5. Salve. A placa reinicia, pede a configuração para a ponte e se conecta.

No terminal da ponte deve aparecer `Configuração pedida por ...` com o endereço MAC da placa. Com a ponte, a placa não pede código de ativação nem conta no xiaozhi.me.

## 7. Usar

Aperte o BOOT uma vez e fale. A ponte mostra no terminal o que entendeu (`você: ...`) e o que respondeu (`robô: ...`). Depois da resposta, a placa volta a ouvir sozinha. Para encerrar a conversa, aperte o BOOT de novo. Apertar o BOOT enquanto o robô fala interrompe a resposta.

O histórico da conversa vale enquanto a placa estiver conectada. Quando a conversa é encerrada, o próximo BOOT começa do zero.

## 8. Diagnóstico

| Sintoma | Causa provável | O que fazer |
|---|---|---|
| A ponte não mostra `Configuração pedida por` | A placa não alcança o PC | Conferir a URL de OTA salva na placa, o IP do PC e o firewall |
| A placa mostra erro de conexão com o servidor | WebSocket bloqueado ou IP errado | Conferir o `PUBLIC_URL` no `.env` |
| O robô diz que não conseguiu uma resposta | Falha na sessão do Claude Code | Ver o erro no terminal da ponte; geralmente é login expirado ou limite do plano atingido |
| O robô corta você no meio da frase | Pausa natural confundida com fim da fala | Aumentar `SILENCE_MS` para 1000 |
| O robô demora a perceber que você parou | Ruído de fundo contado como voz | Falar mais perto do microfone; afastar o microfone do alto-falante |
| A transcrição sai com palavras erradas | Microfone longe ou com chiado | Conferir a fiação do INMP441 e a distância |
| `Não foi possível usar a GPU` no início | Bibliotecas CUDA não encontradas | A ponte segue na CPU com um modelo menor e mais lento; avisar para investigar |

## 9. Limites desta versão

- **Sem autenticação por padrão.** Sem `PONTE_SEGREDO`, qualquer aparelho na sua rede local que conheça a porta pode usar a ponte e consumir o limite da sua assinatura. Para usar pela internet, siga a [fase 3](fase-3-vps.md).
- **Uma pessoa por vez.** O histórico é por conexão, sem memória entre conversas. Se você interromper uma resposta no meio, a sessão do Claude é reaberta e o histórico recomeça.
- **A tela e o MCP da placa não são usados.** A ponte envia as mensagens de estado e de emoção, mas ainda não chama as ferramentas da placa (volume, por exemplo).
- **Modelo local como primeira opção** (ideia original do projeto) ainda não existe. O Ollama já instalado no PC pode ser uma terceira opção de `LLM` numa próxima etapa.
