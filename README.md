# Boxia

**Uma caixinha com IA para a sua mesa, que conversa em português e roda no seu próprio servidor.**

[![Licença MIT](https://img.shields.io/badge/licen%C3%A7a-MIT-blue.svg)](LICENSE)
![Python 3.12](https://img.shields.io/badge/python-3.12-blue.svg)
![ESP32-S3](https://img.shields.io/badge/placa-ESP32--S3-green.svg)

Boxia ("Box IA") transforma uma placa ESP32-S3 com tela, microfone e alto-falante num assistente de voz de mesa. Você chama "Jarvis", pergunta as horas, o clima ou o que tem na agenda, e ele responde em voz, com a informação na tela.

## A ideia

As plaquinhas com o firmware aberto [XiaoZhi](https://github.com/78/xiaozhi-esp32) são baratas e muito bem-feitas, mas saem de fábrica falando com um servidor na China. Daqui do Brasil isso significa respostas lentas, voz picotada e nenhum controle sobre o que o robô sabe ou faz.

O Boxia troca esse servidor por um seu, a **ponte**. A placa continua a mesma. O que muda é quem está do outro lado:

- **Você escolhe o cérebro:** Gemini Live, que ouve e fala direto, ou o Claude da sua assinatura.
- **Ele responde em cerca de 1 segundo**, porque o servidor está perto de você.
- **Ele conhece a sua rotina:** hora certa, clima da sua cidade e os compromissos da sua agenda do Google.
- **Os dados e as chaves ficam com você**, no seu PC ou na sua VPS.

## O que ele faz

| Você diz | O Boxia faz |
|---|---|
| "Jarvis, que horas são?" | Responde e mostra um relógio na tela |
| "Vai chover amanhã?" | Consulta a previsão da sua cidade e mostra o cartão do clima |
| "O que eu tenho essa semana?" | Lê a sua agenda do Google e lista os compromissos, que você rola com o dedo |
| "Quem vai estar na reunião das 11h?" | Diz os participantes do compromisso |
| "Aumenta o volume", "tema escuro" | Ajusta a própria placa e mostra uma barra que você arrasta com o dedo |
| "Desligue sozinho depois de 30 minutos parado" | Ajusta a economia de bateria: quando a tela escurece e se a placa desliga sozinha fora do carregador (firmware Boxia) |
| "Desliga o robô" | Desliga a placa. Se houver alarme marcado, avisa antes (firmware Boxia) |
| "Me lembra de tirar o bolo em 20 minutos" | Marca o timer na placa, mostra a contagem regressiva na tela e toca na hora (firmware Boxia) |
| "Me acorda às 7h de segunda a sexta" | Cria um alarme que se repete nos dias escolhidos |
| Nada: ele avisa sozinho | Dez minutos antes de um compromisso da agenda, toca e mostra o compromisso na tela (firmware Boxia) |
| "Ativa o modo silencioso" | Os avisos de compromisso passam a aparecer sem tocar, e o relógio mostra o ícone de som desligado (firmware Boxia) |
| "Coloca o fundo retrowave no relógio", "mostrador de agenda" | Troca a aparência do relógio de repouso, que mostra a hora, o clima e o próximo compromisso (firmware Boxia) |
| "Quanto está o dólar?", "quanto é 100 euros em reais?" | Consulta a cotação de agora e mostra o valor em destaque, com a variação do dia |
| "Quanto foi o jogo do Brasil?" | Pesquisa na internet, responde e mostra o placar na tela |
| "Quais as notícias de hoje?", "como está a tabela do Brasileirão?" | Pesquisa na internet, responde e mostra uma lista que você rola com o dedo |
| "Abre o jogo de blocos" | Abre um jogo de quebrar blocos na tela, para jogar com o dedo (firmware Boxia, placas com toque) |
| "Conta uma história", "me conta uma piada" | Conversa, brinca e puxa assunto, como um companheiro de mesa |
| "Você é demais!" | O rosto reage, e a resposta vem com carinho |
| "Tchau!" | Despede-se e para de ouvir |

![Cartões de relógio, clima e agenda nos temas claro e escuro](docs/img/cartoes.png)

*Cartões que a ponte desenha para placas com o firmware oficial, nos temas claro e escuro (simulação da tela de 240 × 240). Com o [firmware Boxia](firmware/README.md), os cartões ocupam a tela inteira.*

## Como funciona

```mermaid
flowchart LR
    P["Placa ESP32-S3<br/>microfone, alto-falante e tela"] <-- "voz e cartões<br/>(WebSocket seguro)" --> B["Ponte<br/>seu PC ou VPS"]
    B <--> G["Gemini Live<br/>ouve, pensa e fala"]
    B <--> C["Whisper → Claude → voz local"]
    B --> F["Ferramentas<br/>hora, clima, agenda, placa"]
```

A ponte fala o protocolo do XiaoZhi, então **a placa não precisa de firmware especial**: basta apontar a URL de OTA dela para a ponte. Dois modos de conversa, trocados por uma linha de configuração:

| Modo | Quem entende, pensa e fala | Tempo até a voz | Custo |
|---|---|---|---|
| `gemini` | Gemini Live, tudo em um, com ferramentas | cerca de 1 s | Grátis com limites, ou cerca de US$ 0,02 por minuto |
| `claude` | Whisper, Claude e voz Piper, tudo local menos o Claude | cerca de 3 s | Sua assinatura do Claude |
| `eco` | Repete o que ouviu | cerca de 1 s | Grátis, para testar o hardware |

## O que você precisa

- **Uma placa com o firmware XiaoZhi.** O projeto é testado na Spotpear ESP32-S3 1.54" com toque. A [fase 1](docs/fase-1-montagem.md) mostra também como montar uma numa protoboard.
- **Um computador ou VPS com Docker.** Não precisa de GPU: 2 núcleos e 4 GB de RAM bastam.
- **Uma chave do Gemini** (a camada grátis serve para começar) ou uma assinatura do Claude.

## Começar em três passos

```bash
git clone https://github.com/cristianmattar/boxia.git && cd boxia/ponte
```

```bash
python3 scripts/configurar.py
```

```bash
docker compose up -d --build
```

O assistente de configuração pergunta o modo, as chaves e onde a ponte vai rodar, gera o segredo de acesso e mostra a **URL de OTA**. Coloque essa URL na placa: modo de configuração de Wi-Fi, celular na rede `Xiaozhi-...`, `http://192.168.4.1`, aba **Avançado**.

Sem a placa em mãos, dá para simular uma conversa:

```bash
docker compose exec ponte python scripts/placa_simulada.py "Que horas são?"
```

A placa simulada usa o MAC `02:00:00:00:00:01`. Se você restringiu as placas em `PLACAS_PERMITIDAS`, inclua esse MAC ou passe `--mac` com um permitido.

## Firmware Boxia (opcional)

O firmware oficial mostra os cartões pequenos e por pouco tempo, e o toque só serve para iniciar a conversa. Para a Spotpear 1.54" existe o **firmware Boxia**, uma derivação pequena do XiaoZhi:

- Cartões nativos em tela cheia, nas cores do tema.
- Agenda que rola com o dedo.
- Relógio de repouso quando o robô está parado, com o clima e o próximo compromisso. São três mostradores e oito fundos, que você troca por voz ou pelo menu do relógio. Dois dos fundos são [fotos suas](docs/foto-de-fundo.md).
- Atalho para o relógio: arrastar o dedo na tela do robô encerra a conversa e volta para o relógio na hora.
- Menu no relógio: segurar o dedo nele abre o jogo, o modo silencioso, a aparência, o volume e o brilho.
- Porcentagem da bateria na barra de status, no lugar do ícone. Durante a carga, um raio aparece ao lado do número.
- Aviso de compromisso: a placa toca e mostra o compromisso da agenda minutos antes de ele começar, mesmo sem conversa.
- Modo silencioso: o aviso de compromisso aparece sem tocar, com um ícone no relógio. Alarmes e timers continuam tocando.
- Jogo de quebrar blocos, para jogar com o dedo.
- Alarmes, timers e lembretes guardados na placa, inclusive os que se repetem na semana. Tocam mesmo com a ponte desligada.
- Cartão de placar para jogos e cartões de valor, lista e texto para cotações e resultados de pesquisa.
- Contagem regressiva do timer na tela, também junto do relógio de repouso.
- Barra de volume e de brilho que você arrasta com o dedo.
- Economia de bateria ajustável por voz. Por padrão, a placa não desliga sozinha na bateria.
- Desligar por voz, com aviso quando há alarme marcado.
- Rosto maior, interface em português do Brasil e "Jarvis" como palavra de ativação.

A gravação faz backup completo da placa antes e preserva o Wi-Fi e a configuração. Veja o [guia do firmware](firmware/README.md).

## Documentação

| Guia | Conteúdo |
|---|---|
| [Fase 1: montagem](docs/fase-1-montagem.md) | Fiação da placa, gravação do firmware e teste com o servidor oficial |
| [Fase 2: ponte no PC](docs/fase-2-ponte.md) | Instalação local, com GPU, e todas as opções |
| [Fase 3: Docker e VPS](docs/fase-3-vps.md) | Container, HTTPS, segurança e deploy numa VPS |
| [Modo Gemini Live](docs/modo-gemini-live.md) | Chave grátis, vozes, ferramentas, agenda e diagnóstico |
| [Firmware Boxia](firmware/README.md) | Telas nativas, compilação, gravação e protocolo |
| [Foto de fundo](docs/foto-de-fundo.md) | Como colocar uma foto sua no relógio de repouso |
| [Código da ponte](ponte/README.md) | Organização do código e testes, para quem quer contribuir |

## Estrutura do repositório

```
boxia/
├── ponte/       Servidor em Python: protocolo da placa, modos de conversa e ferramentas
├── firmware/    Firmware Boxia: telas nativas sobre o XiaoZhi, com scripts de compilação e gravação
└── docs/        Guias passo a passo
```

## Segurança e privacidade

- **Acesso:** a ponte só atende placas que conhecem o segredo da URL de OTA, cada placa recebe um token próprio e você pode restringir por endereço MAC. Com HTTPS, a ponte se recusa a iniciar sem segredo.
- **Limites de uso:** uma conversa por placa, número máximo de conversas simultâneas e duração máxima de cada uma, para um segredo vazado não consumir a sua cota.
- **Chaves:** ficam só no `.env`, que o git ignora e o assistente grava com leitura só para o seu usuário.
- **Agenda:** é lida pelo endereço secreto do Google, só leitura. Esse endereço nunca aparece no log.
- **Para onde vão os dados:** no modo Gemini, a conversa vai para o Google, que na camada grátis pode usá-la para treinar modelos. Com `CIDADE_PADRAO=auto`, o IP de onde a placa se conecta vai ao ipinfo.io para estimar a cidade. A cotação de moedas vem da AwesomeAPI, que recebe só os códigos das duas moedas.
- **Assinatura do Claude:** o login é para uso pessoal. Não ofereça a ponte com a sua conta para outras pessoas.

## Estado do projeto

O Boxia é um projeto pessoal em evolução, testado numa placa real. O que vale saber antes de adotar:

- **Funciona hoje:** conversa nos dois modos, hora, clima, cotação de moedas, agenda do Google (leitura), controles da placa, cartões na tela, memória de curto prazo, pesquisa na internet pelo Claude e o firmware Boxia para a Spotpear 1.54", com alarmes, timers e lembretes.
- **Limitações conhecidas:**
  - A busca do próprio Gemini é recusada na camada grátis. A pesquisa na internet funciona pelo Claude da sua assinatura (`PESQUISA`), e leva de 10 a 20 segundos.
  - Na Spotpear 1.54", a voz não interrompe o robô enquanto ele fala: a placa não tem cancelamento de eco. Para interromper, toque na tela.
  - A agenda é só leitura: o robô ainda não cria compromissos.
  - Alarmes e lembretes dependem do firmware Boxia. O robô ainda não toca música.
  - O firmware Boxia existe para uma placa. As outras usam o firmware oficial, com cartões menores.
  - As falas, inclusive quando o robô lê a agenda, aparecem no log da ponte. Isso ajuda no diagnóstico, mas considere antes de compartilhar logs.
- **Próximos passos:** tocar música e rádio, criação de compromissos por voz e firmware Boxia para mais placas.

## Contribuir

Sugestões e correções são bem-vindas. Antes de abrir um pull request, rode na pasta `ponte`:

```bash
.venv/bin/mypy ponte scripts
```

```bash
.venv/bin/python -m pytest -q
```

Os testes rodam sem rede e sem ler o seu `.env`.

## Créditos

- [XiaoZhi ESP32](https://github.com/78/xiaozhi-esp32) (MIT): o firmware da placa e o protocolo.
- [faster-whisper](https://github.com/SYSTRAN/faster-whisper), [Piper](https://github.com/OHF-Voice/piper1-gpl) e a voz `pt_BR-faber-medium`.
- [Open-Meteo](https://open-meteo.com) para o clima e [ipinfo.io](https://ipinfo.io) para a localização aproximada.
- [Claude Agent SDK](https://github.com/anthropics/claude-agent-sdk-python) e [Google Gen AI SDK](https://github.com/googleapis/python-genai).
- Fontes [Nunito](https://github.com/googlefonts/nunito) e [Noto](https://github.com/notofonts) (SIL Open Font License).

Cada dependência mantém a própria licença. A imagem Docker inclui componentes de terceiros, como o Piper, distribuídos sob as licenças deles.

## Licença

[MIT](LICENSE).
