# Fase 3: ponte no Docker e na VPS

Objetivo: tirar a ponte do PC e colocá-la numa VPS sem GPU, acessível pela internet com segurança. Primeiro ela é testada no Docker aqui no PC, depois o mesmo `docker compose` sobe na VPS.

**Critério de pronto:** as duas placas (a da protoboard e a Spotpear com tela de 1,54") respondem pelo Claude usando a ponte da VPS, em qualquer rede Wi-Fi, e uma placa sem o segredo é recusada.

## Como fica

```
Placa ──HTTPS / WSS──> Caddy (porta 443, certificado automático) ──> Ponte (CPU) ──> Claude
```

- **Sem GPU:** na VPS o Whisper roda na CPU com o modelo `small`. A voz é a Dora do Kokoro int8 (feminina) ou, com `TTS=piper`, a Faber do Piper (masculina). As duas rodam na CPU e já vêm na imagem.
- **Compatível com as duas placas:** as duas rodam o firmware XiaoZhi e falam o mesmo protocolo. A ponte não depende da tela nem da fiação.
- **Mesmo código do PC:** a ponte continua rodando direto no PC com GPU (fase 2). O Docker é só outra forma de rodar.

### Tempo de resposta esperado

Medido em 05/12/2026 num PC desktop, limitado a 2 núcleos para simular uma VPS básica, com 28 s de áudio:

| Whisper na CPU | Tempo para 28 s de áudio | Estimativa para uma frase de 4 s |
|---|---|---|
| `base` | 0,8 s | 0,1 s, com mais erros de transcrição |
| `small` (padrão no Docker) | 6,7 s | cerca de 1 s |
| `large-v3-turbo` | 9,4 s | cerca de 1,3 s |

A distância até a VPS soma cerca de uma ida e volta por resposta:

| Onde fica a ponte | Ping a partir daqui | Acréscimo por resposta |
|---|---|---|
| Servidor oficial do XiaoZhi (Hong Kong) | 361 ms | o maior de todos, mais a fila do serviço gratuito |
| VPS na Europa | cerca de 200 ms | cerca de 0,2 s |
| VPS em São Paulo | normalmente abaixo de 20 ms | quase nada |

## Segurança

Na internet, qualquer pessoa pode tentar usar a ponte e consumir o limite da sua assinatura. Por isso:

| Proteção | Como funciona |
|---|---|
| **Segredo na URL de OTA** (`PONTE_SEGREDO`) | A configuração só é entregue em `/xiaozhi/ota/<segredo>/`. Sem o segredo, a resposta é 404. Com `PUBLIC_URL` em https, a ponte não inicia sem segredo. |
| **Token por placa no WebSocket** | A ponte entrega à placa um token assinado com o segredo e o MAC dela. Sem token válido, a conversa é recusada. |
| **Lista de placas** (`PLACAS_PERMITIDAS`) | Só os MACs da lista recebem configuração e token. |
| **HTTPS** | O Caddy obtém o certificado sozinho. Segredo e token nunca trafegam abertos. |
| **Só os caminhos da placa** | O Caddy encaminha apenas `/xiaozhi/*`, `/boxia/*` e `/saude`. A porta 8000 da ponte não fica exposta na VPS. |

Limites que continuam valendo:

- O MAC pode ser falsificado. A proteção principal é o segredo, e a lista de placas é uma camada extra.
- A URL de OTA, com o segredo, aparece no log da ponte ao iniciar. Quem tem acesso ao servidor consegue vê-la.
- Não há limite de pedidos por minuto. Se o segredo vazar, troque `PONTE_SEGREDO` e configure as placas de novo: os tokens antigos deixam de valer na hora.
- O login da assinatura do Claude é para uso pessoal. Na VPS continua sendo uso seu; não compartilhe a ponte com outras pessoas.

## 1. Token do Claude para o Docker

O container não tem o login do PC. Gere um token da assinatura, válido por um ano:

```bash
cd boxia/ponte
```

```bash
.venv/lib/python3.12/site-packages/claude_agent_sdk/_bundled/claude setup-token
```

O comando abre o navegador para você autorizar e mostra o token no fim. Guarde-o: ele vai no `.env` como `CLAUDE_CODE_OAUTH_TOKEN`. Ele dá acesso à sua assinatura, então trate-o como uma senha.

## 2. Testar no Docker aqui no PC

Crie o `.env` com o assistente, que faz as perguntas e gera o segredo sozinho:

```bash
python3 scripts/configurar.py
```

Ou copie o exemplo (`cp .env.example .env`) e preencha à mão:

| Variável | Valor para o teste local |
|---|---|
| `LLM` | `eco` no primeiro teste, para não gastar o limite do plano. Depois `claude`. |
| `CLAUDE_CODE_OAUTH_TOKEN` | O token do passo 1 (descomente a linha). |
| `PUBLIC_URL` | `http://192.168.0.10:8000` |
| `PONTE_SEGREDO` | Gere com `python3 -c "import secrets; print(secrets.token_urlsafe(32))"` |
| `PLACAS_PERMITIDAS` | Deixe vazio por enquanto. O passo 4 explica como descobrir os MACs. |

Se a ponte da fase 2 estiver rodando direto no PC, pare-a antes, porque as duas usam a porta 8000. Depois suba o container:

```bash
docker compose up --build
```

Na primeira partida o Whisper `small` é baixado (cerca de 480 MB) e fica guardado no volume `modelos`. Quando estiver pronta, a ponte mostra a linha `URL de OTA para configurar na placa:` com o segredo no caminho.

Em outro terminal, teste com a placa simulada, usando essa URL:

```bash
.venv/bin/python scripts/placa_simulada.py --ota "http://192.168.0.10:8000/xiaozhi/ota/SEU_SEGREDO/" "Qual é a capital da França?"
```

Para confirmar que a proteção funciona, o mesmo comando sem o segredo deve ser recusado:

```bash
.venv/bin/python scripts/placa_simulada.py --ota "http://192.168.0.10:8000/xiaozhi/ota/"
```

## 3. Apontar as placas para a ponte

O procedimento é o mesmo da fase 2, passo 6, para as duas placas. Só muda a URL de OTA, que agora tem o segredo no caminho:

1. Coloque a placa em modo de configuração de Wi-Fi e conecte o celular na rede `Xiaozhi-...`.
2. Abra `http://192.168.4.1`, informe o Wi-Fi e, na aba **Avançado**, preencha a **URL de OTA** com a URL completa que a ponte mostrou, com a barra no final.
3. Salve. No log da ponte deve aparecer `Configuração pedida por` seguido do MAC da placa.

A Spotpear de 1,54" está com o firmware 2.4.2. Se o portal dessa versão não tiver o campo de URL de OTA, será preciso gravar uma versão mais nova do firmware ou compilar uma com a URL fixa. Confira antes de seguir para a VPS.

## 4. Restringir às suas placas

Com as duas placas configuradas, copie os MACs que apareceram no log da ponte para o `.env`:

```
PLACAS_PERMITIDAS=aa:bb:cc:dd:ee:01,aa:bb:cc:dd:ee:02
```

Troque pelos MACs reais das suas placas. Reinicie com `docker compose up -d`. Uma placa fora da lista aparece no log como `Configuração recusada`.

## 5. Subir na VPS

### Requisitos

- Linux x86_64 com Docker e o plugin `docker compose`. Em ARM a imagem não foi testada.
- 2 vCPU e 4 GB de RAM. A imagem ocupa cerca de 2 GB e o modelo, mais 480 MB.
- Portas 80 e 443 liberadas no firewall da VPS. A 80 é usada só para emitir o certificado.
- Um domínio ou subdomínio com registro A apontando para o IP da VPS, por exemplo `robo.seudominio.com.br`. Se o domínio estiver na Cloudflare, deixe esse registro como **DNS only** (nuvem cinza), para o Caddy emitir o certificado direto.

### Instalação

Copie a pasta `ponte` para a VPS sem o ambiente virtual, os modelos e as gravações:

```bash
rsync -av --exclude .venv --exclude .mypy_cache --exclude gravacoes --exclude vozes --exclude .env ponte/ usuario@IP_DA_VPS:boxia-ponte/
```

Na VPS, crie o `.env` a partir do exemplo e preencha:

| Variável | Valor na VPS |
|---|---|
| `LLM` | `claude` |
| `CLAUDE_CODE_OAUTH_TOKEN` | O token do passo 1. |
| `PUBLIC_URL` | `https://robo.seudominio.com.br` |
| `DOMINIO` | `robo.seudominio.com.br` |
| `PONTE_SEGREDO` | Um segredo novo, diferente do usado no teste local. |
| `PLACAS_PERMITIDAS` | Os MACs do passo 4. |

Suba a ponte e o Caddy:

```bash
docker compose -f docker-compose.yml -f docker-compose.vps.yml up -d --build
```

Acompanhe o log até aparecer a URL de OTA:

```bash
docker compose logs -f ponte
```

Teste do seu PC com a placa simulada, usando a URL https com o novo segredo. Depois configure as duas placas com essa URL, como no passo 3. A partir daí elas funcionam em qualquer rede Wi-Fi.

### Atualizar a ponte

Copie a pasta de novo com o mesmo `rsync` e rode na VPS o mesmo `docker compose ... up -d --build`. O modelo do Whisper e o certificado ficam nos volumes e não são baixados de novo.

## 6. Diagnóstico

| Sintoma | Causa provável | O que fazer |
|---|---|---|
| A ponte não inicia e fala de `PUBLIC_URL` | No Docker o endereço não pode ser detectado | Preencher `PUBLIC_URL` no `.env` |
| A ponte não inicia e fala de `PONTE_SEGREDO` | `PUBLIC_URL` em https sem segredo, ou segredo curto | Gerar um segredo com o comando do passo 2 |
| `Configuração recusada para a placa` no log | MAC fora de `PLACAS_PERMITIDAS` | Conferir o MAC e adicioná-lo à lista |
| `Conexão recusada ... token inválido` no log | O segredo mudou depois que a placa foi configurada | Configurar a URL de OTA na placa de novo |
| A placa não pede configuração | URL de OTA errada ou sem a barra final | Conferir a URL completa, com o segredo |
| O Caddy não emite o certificado | DNS ainda não aponta para a VPS, porta 80 fechada ou domínio passando pelo proxy da Cloudflare | Conferir o registro A, o firewall e deixar o registro como DNS only |
| O robô diz que não conseguiu uma resposta | Token do Claude ausente, expirado ou limite do plano atingido | Ver o erro no log; gerar outro token com `setup-token` |
| Respostas lentas | VPS com CPU fraca ou longe | Ver os tempos `você: ... (x s)` no log; testar `WHISPER_MODEL=base` ou uma VPS mais próxima |
