# Firmware Boxia

Uma derivação pequena do [XiaoZhi ESP32](https://github.com/78/xiaozhi-esp32) (versão v2.4.2) que dá ao Boxia telas nativas na placa **Spotpear ESP32-S3 1.54" com toque**. O firmware oficial continua funcionando com a ponte: este é um upgrade opcional.

## O que muda em relação ao firmware oficial

| Firmware oficial | Firmware Boxia |
|---|---|
| Cartões como imagem em metade da tela, por 5 segundos | Cartões nativos em **tela cheia**, nítidos, nas cores do tema |
| A agenda não rola | **Agenda rolável com o dedo**, com inércia e efeito elástico |
| O toque só inicia ou para a conversa | Tocar num cartão o dispensa; fora dos cartões, o toque continua iniciando a conversa |
| Rosto de 32 px | **Rosto de 128 px** e ícones de clima no mesmo estilo |
| Tela parada quando ocioso | **Relógio de repouso** depois de 20 segundos sem conversa; tocar nele acorda o robô |
| Sem cartão de jogo | **Placar** em tela cheia, com os times e a situação da partida |
| Sem cartões para outros assuntos | Três cartões genéricos: **valor** (número em destaque com variação, para cotações e conversões), **lista** rolável e **texto** |
| Sem alarmes | **Alarmes, timers e lembretes** (também os que se repetem na semana) guardados na placa: tocam e aparecem na tela mesmo com a ponte desligada |
| Sem timer na tela | **Contagem regressiva** do timer em tela cheia e, com o robô parado, junto do relógio de repouso |
| Volume e brilho só por voz | **Barra na tela** para ajustar volume e brilho com o dedo |
| Na bateria, desliga sozinho depois de 5 minutos parado | **Economia de bateria ajustável**: por padrão a placa não desliga sozinha, e você escolhe por voz quando a tela escurece e se ela deve desligar |
| Sem desligar por comando | **Desligar por voz**: "desliga o robô". Com alarme marcado, ele avisa antes de desligar |
| Tema trocado só por comando | **Tema automático**: escuro do pôr ao nascer do sol (com `TEMA=auto` na ponte) |
| Interface em português de Portugal | Interface em **português do Brasil** |
| Duas palavras de ativação ("Hi, ESP" e uma em chinês) | Uma só: **"Jarvis"**, com menos disparos por engano |

A ponte reconhece o firmware Boxia sozinha (a placa anuncia `boxia_ui` e `boxia_ui_version` ao conectar) e passa a enviar os dados do cartão em vez da imagem. Placas com o firmware oficial continuam recebendo as imagens. O mesmo vale para uma placa com uma versão anterior do firmware Boxia: as telas que ela ainda não tem chegam como imagem, até você gravar a versão nova.

## Como é feito

Nada do XiaoZhi é copiado para este repositório. O `build.sh` baixa a versão fixada, aplica as mudanças e compila:

```
firmware/
├── build.sh                  Baixa o XiaoZhi v2.4.2, aplica o Boxia e compila no Docker
├── scripts/
│   ├── patch_xiaozhi.py      Alterações pontuais no código original, cada uma ancorada num trecho exato
│   ├── gerar_fonte.py        Gera as fontes dos números (60 e 40 px) a partir da Nunito
│   └── gravar.py             Grava na placa, com backup e conferências antes de escrever
└── overlay/                  Código novo do Boxia, copiado por cima do original
    ├── main/boxia/           Telas (boxia_ui), fontes dos números (Nunito) e licença delas
    ├── main/assets/locales/pt-BR/
    └── boxia-emoji/          Ícones de clima (Noto Color Emoji)
```

Se o XiaoZhi mudar um trecho que o Boxia altera, o `patch_xiaozhi.py` para e diz qual trecho conferir, em vez de compilar algo pela metade.

## Compilar

Precisa de Docker e de cerca de 15 GB livres (a imagem do ESP-IDF é grande). A primeira compilação leva alguns minutos.

```bash
./build.sh
```

O resultado fica em `dist/`: `boxia-app.bin` (aplicativo) e `boxia-assets.bin` (fontes, rostos e ícones).

### Palavra de ativação

O padrão é **"Jarvis"**. Para compilar com outro modelo pronto da Espressif, crie o arquivo `firmware/.env` (ele não vai para o git) com o nome do modelo, por exemplo para voltar ao "Hi, ESP":

```
BOXIA_WAKE_WORD=wn9_hiesp
```

A lista de modelos disponíveis aparece com `./build.sh --listar-palavras`.

**Frase própria (experimental).** Para usar uma frase que não está na lista, defina `BOXIA_WAKE_PHRASE` no `firmware/.env`:

```
BOXIA_WAKE_PHRASE=Ola Robo
BOXIA_WAKE_THRESHOLD=20
```

A frase é reconhecida pelo modelo de comandos em inglês da Espressif, que converte o texto em sons sozinho. Por isso use só letras sem acento, e espere menos precisão que a de um modelo pronto: a frase é lida com pronúncia do inglês. O limiar vai de 1 a 99. Valores menores deixam o robô mais sensível, com mais disparos por engano.

## Gravar na placa

Conecte a placa pelo USB e rode:

```bash
python3 scripts/gravar.py
```

O script confere a placa, faz um **backup completo** da flash em `backups/`, mostra o que vai gravar e pede confirmação. Só o aplicativo e os recursos são substituídos: **Wi-Fi, URL de OTA, bootloader e tabela de partições ficam como estão**.

Para voltar ao firmware anterior a qualquer momento:

```bash
python3 scripts/gravar.py --restaurar backups/ARQUIVO.bin
```

**Placa nova ou com a memória apagada:** sem uma URL de OTA configurada, o firmware fala com o servidor oficial do XiaoZhi, que pode oferecer a troca pelo firmware oficial. Configure a URL de OTA da sua ponte no portal de Wi-Fi antes de usar.

O backup contém a senha do seu Wi-Fi. Ele é gravado com leitura só para o seu usuário e a pasta `backups/` não vai para o git. Não compartilhe esse arquivo.

## Protocolo das telas

A ponte envia pela conexão da placa:

```json
{"type": "boxia", "view": "weather", "duration_ms": 14000, "data": {"city": "Belo Horizonte", "temp": 23, "desc": "Garoa fraca", "icon": "w_rain", "days": [{"label": "Hoje", "min": 17, "max": 23, "rain": 91}]}}
```

| `view` | `data` |
|---|---|
| `clock` | nenhum: a placa usa o próprio relógio |
| `weather` | `city`, `temp`, `desc`, `icon` (`w_sun`, `w_sun_cloud`, `w_cloud`, `w_rain`, `w_storm`, `w_fog`, `w_snow`, `w_moon`, `w_moon_cloud`) e `days` com `label`, `min`, `max`, `rain` |
| `agenda` | `title` e `items` com `time` e `title` |
| `hide` | nenhum: fecha o cartão |
| `score` | `home`, `away`, `league`, `status` e `note` (textos curtos). Com `home_score` e `away_score`, mostra o placar; sem eles, mostra `time` (`HH:MM`), o horário do jogo |
| `value` | `value`: o número em destaque, só com dígitos e os sinais `% + , - . / :` e `°`. Opcionais: `title`, `prefix` (símbolo antes do número, como `R$`), `suffix` (unidade depois dele), `change` (texto da variação), `trend` (`up` em verde, `down` em vermelho) e `note` |
| `list` | `title` e `items` com `title` e, opcionais, `detail` (linha embaixo) e `value` (texto curto à direita). Opcionais: `ordered` (numera os itens) e `empty` (aviso quando não há itens). Mostra até 20 itens, que rolam com o dedo |
| `text` | `text` e, opcional, `title`. O texto curto fica centralizado; o longo rola com o dedo |
| `timer` | `id`: o número do timer (0 ou ausente mostra o que termina primeiro). A placa conta pelo próprio relógio. Sem timer correndo, a mensagem é ignorada |
| `level` | `kind` (`volume` ou `brightness`) e `value` de 0 a 100: mostra a barra que a pessoa arrasta |
| `config` | `sunrise` e `sunset` em minutos desde a meia-noite; `theme_auto` (escolha da pessoa) ou `theme_auto_default` (padrão da ponte, usado enquanto ninguém escolheu) |

A tela desconhecida ou sem os dados obrigatórios é ignorada, e o cartão que estiver na tela continua nela. Os textos usam a fonte da interface, que cobre o alfabeto latino com acentos: a ponte troca os sinais que ela não tem (aspas curvas, travessão, reticências) e descarta o resto.

### Fontes dos números

O número em destaque usa a Nunito ExtraBold em 60 px. Quando ele não cabe na largura da tela, a placa usa a versão de 40 px, e só depois a fonte de texto. Para não ocupar a memória com a fonte inteira, os dois arquivos têm só os dígitos e os sinais `% + , - . / :` e `°`. Para gerá-los de novo (por exemplo, para incluir outro sinal em `GLYPHS`):

```bash
../ponte/.venv/bin/python scripts/gerar_fonte.py CAMINHO/Nunito-ExtraBold.ttf
```

## Alarmes e lembretes

Os alarmes ficam na memória da placa e são conferidos pelo relógio dela. A ponte usa três ferramentas MCP que o firmware oferece:

| Ferramenta | Parâmetros | Retorno |
|---|---|---|
| `self.boxia.alarm.add` | `seconds` (de 5 segundos a 31 dias, até o primeiro toque), `label` (opcional), `days` (opcional) e `timer` (opcional) | Número do alarme, ou 0 se a lista estiver cheia (8 alarmes) |
| `self.boxia.alarm.list` | nenhum | Lista em JSON com `id`, `seconds` até tocar, `label`, `days` e `timer` |
| `self.boxia.alarm.cancel` | `id` (0 cancela todos) | Quantos alarmes foram cancelados |

`days` faz o alarme se repetir toda semana no mesmo horário local. É uma máscara de bits: o bit 0 é a segunda-feira e o bit 6 é o domingo. Assim, 31 são os dias úteis e 127 são todos os dias. Com 0, o alarme toca uma vez só. Se a placa estava desligada na hora de um alarme repetido, ele não toca atrasado: fica para o próximo dia marcado.

Com `timer` verdadeiro, o alarme é um timer: a contagem regressiva aparece na tela quando a ponte envia a tela `timer` e, com o robô parado, divide a tela com o relógio de repouso até o tempo acabar. Um alarme que se repete nunca é timer.

Na hora marcada a placa acende a tela, mostra o lembrete e toca por até um minuto. O toque não depende do volume da conversa: começa em pelo menos 70% e sobe até 100% em poucos segundos. Quando o alarme para, o volume anterior volta. Tocar na tela ou chamar o robô para o alarme. Se a placa estiver no meio de uma conversa, o alarme espera ela terminar. Enquanto houver alarme marcado, a placa não desliga sozinha para economizar bateria.

## Economia de bateria

A economia só age com a placa fora do carregador. No carregador, a tela fica acesa e a placa nunca desliga.

| Ajuste | Padrão | O que faz |
|---|---|---|
| Escurecer a tela | 60 segundos | Parada por esse tempo, a tela vai ao brilho mínimo. A placa continua ouvindo a palavra de ativação, e uma conversa, um toque ou um alarme devolvem o brilho |
| Desligar sozinha | Nunca | Parada por esse tempo, a placa se desliga por completo. Desligada, ela não ouve a palavra de ativação nem toca alarmes, e só volta pelo botão |

O firmware oficial desliga a placa depois de 5 minutos parada na bateria. No Boxia o padrão é nunca desligar, porque um assistente de mesa precisa continuar ouvindo. Em troca, a bateria dura menos: se a placa fica muito tempo longe do carregador, vale ativar o desligamento.

Para mudar, peça ao robô: "desligue sozinho depois de 30 minutos parado", "nunca desligue sozinho", "escureça a tela depois de 2 minutos" ou "como está a economia de bateria?". O ajuste fica guardado na placa e vale mesmo com a ponte desligada. A ponte usa uma ferramenta MCP do firmware:

| Ferramenta | Parâmetros | Retorno |
|---|---|---|
| `self.boxia.power.saving` | `dim_seconds` (de 10 a 3600) e `off_minutes` (de 1 a 1440), os dois opcionais. 0 significa nunca. Sem o parâmetro, ou com -1, o valor atual é mantido | JSON com `dim_seconds` e `off_minutes` em vigor |

### Desligar por voz

Diga "desliga o robô". Ele se despede, mostra o aviso "Desligando" e desliga assim que termina de falar. Tocar na tela enquanto o aviso aparece cancela o desligamento. Se houver alarme, timer ou lembrete marcado, o robô avisa que desligado não toca e pergunta se você quer desligar mesmo assim.

| Ferramenta | Parâmetros | Retorno |
|---|---|---|
| `self.boxia.power.off` | nenhum | `true`. A placa desliga quando a conversa termina ou, no máximo, 30 segundos depois do pedido |

O aviso dos alarmes é da ponte, que consulta `self.boxia.alarm.list` antes de pedir o desligamento. A ferramenta da placa desliga sempre.

Para ligar de novo, use o botão da placa. Na bateria, o desligamento corta a alimentação. No USB, a placa continua alimentada e fica em sono profundo: o botão BOOT a acorda.

Com alarme, timer ou lembrete marcado, a placa não desliga sozinha, qualquer que seja o ajuste. Se o modo de sono estiver desmarcado no portal de Wi-Fi da placa (aba **Avançado**), a economia de bateria inteira fica desligada.

## Licenças

- XiaoZhi ESP32: MIT.
- Nunito (números em destaque): SIL Open Font License 1.1, em `overlay/main/boxia/NUNITO-LICENSE.txt`.
- Ícones de clima: desenhados a partir da fonte Noto Color Emoji (SIL Open Font License 1.1).
