# Ponte

Servidor que substitui o servidor oficial do XiaoZhi. Recebe a voz da placa, conduz a conversa pelo modo escolhido (Gemini Live ou Claude) e devolve a resposta em voz, em português.

Guias: [instalação no PC](../docs/fase-2-ponte.md), [Docker e VPS](../docs/fase-3-vps.md) e [modo Gemini Live](../docs/modo-gemini-live.md).

## Rodar

```bash
python3 scripts/configurar.py
```

```bash
docker compose up -d --build
```

Sem Docker, num PC com Python 3.11 ou mais novo:

```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]" && .venv/bin/python scripts/baixar_vozes.py
```

```bash
.venv/bin/python -m ponte
```

## Organização do código

```
ponte/
├── __main__.py        Ponto de entrada: carrega a configuração e o modo, sobe o servidor
├── config.py          Variáveis do .env, validação e regras de acesso (segredo, token, MACs)
├── server.py          HTTP: OTA, WebSocket e autenticação. Não sabe qual modo está ativo
├── audio.py           Opus da placa, detecção de fim de fala e medidor do microfone
├── device.py          Cliente MCP da placa: lista e chama as ferramentas dela (volume, tela...)
├── images.py          Cartões temporários que a placa baixa para mostrar na tela
├── ambient.py         Dados da tela de repouso (firmware Boxia): próximos compromissos e clima
├── photo.py           Foto de fundo do relógio de repouso, convertida para a tela da placa
├── assistant/
│   ├── persona.py     Instruções do assistente, as mesmas em todos os modos
│   ├── tools.py       Ferramentas do modelo: hora, clima, cotação, agenda, alarmes, economia de bateria, aparência do relógio, modo silencioso, jogo, pesquisa e controles da placa
│   ├── views.py       Cartões genéricos (valor, lista, texto e placar): validação dos dados para a tela
│   ├── cards.py       Desenho dos cartões em imagem, para placas sem a tela nativa
│   ├── quotes.py      Cotação de moedas e criptomoedas (AwesomeAPI, sem chave)
│   ├── search.py      Pesquisa na internet pelo Claude ou pelo Gemini, com limites de uso
│   ├── memory.py      Memória de curto prazo, por placa
│   ├── emotions.py    Rosto do robô conforme o que a pessoa disse
│   └── calendar.py    Agenda do Google pelo endereço iCal (só leitura)
├── modes/             Um modo por pasta, todos com a mesma interface (Mode.handle)
│   ├── claude/        Whisper → Claude → voz local, frase a frase
│   └── gemini/        Gemini Live: áudio direto, ferramentas e despedida
└── voices/            Vozes locais: piper.py (padrão) e kokoro.py (opcional)
```

| Pasta ou arquivo | Conteúdo |
|---|---|
| `scripts/configurar.py` | Assistente que cria o `.env` com perguntas |
| `scripts/placa_simulada.py` | Cliente de teste que se comporta como a placa |
| `scripts/baixar_vozes.py` | Baixa as vozes, conferindo a integridade |
| `Dockerfile` | Imagem para CPU. `--build-arg KOKORO=1` inclui a voz Kokoro |
| `docker-compose.yml` | Teste local |
| `docker-compose.vps.yml` | Acréscimo para a VPS: HTTPS com o Caddy |
| `deploy/Caddyfile` | Proxy HTTPS que encaminha só os caminhos da placa |
| `fotos/` | Foto de fundo do relógio de repouso (`fundo.jpg`). O conteúdo não vai para o repositório. Veja [Foto de fundo](../docs/foto-de-fundo.md) |

### Adicionar um modo

1. Crie `ponte/modes/<nome>/mode.py` com uma classe que tenha `description` e `async handle(ws, device, client_ip)`.
2. Registre o nome em `load_mode` (`ponte/modes/__init__.py`) e na validação de `LLM` em `config.py`.
3. Use `assistant/persona.py` para as instruções e `assistant/tools.py` se o modelo aceitar ferramentas.

### Verificação

```bash
.venv/bin/mypy ponte scripts
```

```bash
.venv/bin/python -m pytest -q
```

Os testes rodam sem rede e sem ler o seu `.env`.
