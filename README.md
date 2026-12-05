# Boxia

**Boxia** ("Box IA") é uma caixinha com IA: um robô de mesa que conversa em português, feito com uma placa ESP32-S3 e o firmware aberto [XiaoZhi](https://github.com/78/xiaozhi-esp32). A **ponte** deste repositório substitui o servidor oficial do XiaoZhi, que fica na China, por um servidor seu: no seu PC, numa VPS ou num container.

- **Fala português do Brasil** do começo ao fim.
- **Dois cérebros à escolha:** Gemini Live (voz nativa, responde em cerca de 1 segundo) ou Claude (pela sua assinatura Pro ou Max).
- **Sabe a hora e o clima** de verdade, com a cidade detectada pela internet de onde o robô está.
- **Seguro para a internet:** segredo na URL, token por placa, lista de placas permitidas e HTTPS automático.
- **Funciona sem GPU**, numa VPS barata.

## Como funciona

```mermaid
flowchart LR
    P[Placa ESP32-S3<br/>firmware XiaoZhi] -- voz Opus --> B[Ponte]
    B -- voz --> P
    B --> G[Gemini Live<br/>ouve, pensa e fala]
    B --> C[Whisper → Claude → voz local]
    B --> T[Ferramentas<br/>hora, clima]
```

A placa não precisa de firmware especial: basta apontar a URL de OTA dela para a ponte.

| Modo | Quem entende, pensa e fala | Resposta | Custo |
|---|---|---|---|
| `gemini` | Gemini Live, tudo em um | ~1 s | Grátis com limites, ou ~US$ 0,02 por minuto |
| `claude` | Whisper, Claude e voz Piper | ~3 s | Sua assinatura do Claude |
| `eco` | Repete o que ouviu | ~1 s | Grátis (teste de hardware) |

## Começando

Você precisa de Docker e de uma placa com o firmware XiaoZhi (veja a [montagem](docs/fase-1-montagem.md)).

```bash
git clone https://github.com/cristianmattar/boxia.git && cd boxia/ponte
```

```bash
python3 scripts/configurar.py
```

```bash
docker compose up -d --build
```

O assistente pergunta o modo, as chaves e onde a ponte vai rodar, e mostra no fim a **URL de OTA**. Coloque essa URL na placa: modo de configuração de Wi-Fi, celular na rede `Xiaozhi-...`, `http://192.168.4.1`, aba **Avançado**.

Para testar sem a placa, simulando uma conversa:

```bash
docker compose exec ponte python scripts/placa_simulada.py "Que horas são?"
```

A placa simulada usa o MAC `02:00:00:00:00:01`. Se você restringiu as placas em `PLACAS_PERMITIDAS`, inclua esse MAC ou passe `--mac` com um permitido.

## Documentação

| Guia | Conteúdo |
|---|---|
| [Fase 1: montagem](docs/fase-1-montagem.md) | Fiação da placa, gravação do firmware e teste com o servidor oficial |
| [Fase 2: ponte no PC](docs/fase-2-ponte.md) | Instalação local, com GPU, e todas as opções |
| [Fase 3: Docker e VPS](docs/fase-3-vps.md) | Container, HTTPS, segurança e deploy numa VPS |
| [Modo Gemini Live](docs/modo-gemini-live.md) | Chave grátis, vozes, limites e diagnóstico |
| [Código da ponte](ponte/README.md) | Organização do código, para quem quer contribuir |

## Segurança e privacidade

- A ponte só atende placas que conhecem o segredo. Com HTTPS, ela se recusa a iniciar sem segredo.
- Chaves ficam só no `.env`, que o git ignora e o assistente grava com permissão de leitura só para o seu usuário.
- No modo Gemini, a conversa vai para o Google. Na camada grátis, o Google pode usá-la para treinar modelos.
- Com `CIDADE_PADRAO=auto`, o IP de onde a placa se conecta é enviado ao ipinfo.io para estimar a cidade.
- O login da assinatura do Claude é para uso pessoal: não ofereça a ponte com a sua conta para outras pessoas.

## Créditos

- [XiaoZhi ESP32](https://github.com/78/xiaozhi-esp32) (MIT): o firmware da placa e o protocolo.
- [faster-whisper](https://github.com/SYSTRAN/faster-whisper), [Piper](https://github.com/OHF-Voice/piper1-gpl) e a voz `pt_BR-faber-medium`.
- [Open-Meteo](https://open-meteo.com) para o clima e [ipinfo.io](https://ipinfo.io) para a localização aproximada.
- [Claude Agent SDK](https://github.com/anthropics/claude-agent-sdk-python) e [Google Gen AI SDK](https://github.com/googleapis/python-genai).

Cada dependência mantém a própria licença. A imagem Docker inclui componentes de terceiros, como o Piper, distribuídos sob as licenças deles.

## Licença

[MIT](LICENSE).
