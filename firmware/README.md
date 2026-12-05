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
| Sem alarmes | **Alarmes, timers e lembretes** (também os que se repetem na semana) guardados na placa: tocam e aparecem na tela mesmo com a ponte desligada |
| Volume e brilho só por voz | **Barra na tela** para ajustar volume e brilho com o dedo |
| Tema trocado só por comando | **Tema automático**: escuro do pôr ao nascer do sol (com `TEMA=auto` na ponte) |
| Interface em português de Portugal | Interface em **português do Brasil** |
| Duas palavras de ativação ("Hi, ESP" e uma em chinês) | Uma só: **"Jarvis"**, com menos disparos por engano |

A ponte reconhece o firmware Boxia sozinha (a placa anuncia `boxia_ui` ao conectar) e passa a enviar os dados do cartão em vez da imagem. Placas com o firmware oficial continuam recebendo as imagens.

## Como é feito

Nada do XiaoZhi é copiado para este repositório. O `build.sh` baixa a versão fixada, aplica as mudanças e compila:

```
firmware/
├── build.sh                  Baixa o XiaoZhi v2.4.2, aplica o Boxia e compila no Docker
├── scripts/
│   ├── patch_xiaozhi.py      Alterações pontuais no código original, cada uma ancorada num trecho exato
│   └── gravar.py             Grava na placa, com backup e conferências antes de escrever
└── overlay/                  Código novo do Boxia, copiado por cima do original
    ├── main/boxia/           Telas (boxia_ui), fonte dos números (Nunito) e licença dela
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
| `level` | `kind` (`volume` ou `brightness`) e `value` de 0 a 100: mostra a barra que a pessoa arrasta |
| `config` | `sunrise` e `sunset` em minutos desde a meia-noite; `theme_auto` (escolha da pessoa) ou `theme_auto_default` (padrão da ponte, usado enquanto ninguém escolheu) |

## Alarmes e lembretes

Os alarmes ficam na memória da placa e são conferidos pelo relógio dela. A ponte usa três ferramentas MCP que o firmware oferece:

| Ferramenta | Parâmetros | Retorno |
|---|---|---|
| `self.boxia.alarm.add` | `seconds` (de 5 segundos a 31 dias, até o primeiro toque), `label` (opcional) e `days` (opcional) | Número do alarme, ou 0 se a lista estiver cheia (8 alarmes) |
| `self.boxia.alarm.list` | nenhum | Lista em JSON com `id`, `seconds` até tocar, `label` e `days` |
| `self.boxia.alarm.cancel` | `id` (0 cancela todos) | Quantos alarmes foram cancelados |

`days` faz o alarme se repetir toda semana no mesmo horário local. É uma máscara de bits: o bit 0 é a segunda-feira e o bit 6 é o domingo. Assim, 31 são os dias úteis e 127 são todos os dias. Com 0, o alarme toca uma vez só. Se a placa estava desligada na hora de um alarme repetido, ele não toca atrasado: fica para o próximo dia marcado.

Na hora marcada a placa acende a tela, mostra o lembrete e toca por até um minuto. O toque não depende do volume da conversa: começa em pelo menos 70% e sobe até 100% em poucos segundos. Quando o alarme para, o volume anterior volta. Tocar na tela ou chamar o robô para o alarme. Se a placa estiver no meio de uma conversa, o alarme espera ela terminar. Enquanto houver alarme marcado, a placa não desliga sozinha para economizar bateria.

## Licenças

- XiaoZhi ESP32: MIT.
- Nunito (números do relógio e da temperatura): SIL Open Font License 1.1, em `overlay/main/boxia/NUNITO-LICENSE.txt`.
- Ícones de clima: desenhados a partir da fonte Noto Color Emoji (SIL Open Font License 1.1).
