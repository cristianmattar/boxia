# Firmware Boxia

Uma derivação pequena do [XiaoZhi ESP32](https://github.com/78/xiaozhi-esp32) (versão v2.4.2) que dá ao Boxia telas nativas na placa **Spotpear ESP32-S3 1.54" com toque**. O firmware oficial continua funcionando com a ponte: este é um upgrade opcional.

## O que muda em relação ao firmware oficial

| Firmware oficial | Firmware Boxia |
|---|---|
| Cartões como imagem em metade da tela, por 5 segundos | Cartões nativos em **tela cheia**, nítidos, nas cores do tema |
| A agenda não rola | **Agenda rolável com o dedo**, com inércia e efeito elástico |
| O toque só inicia ou para a conversa | Tocar num cartão o dispensa; fora dos cartões, o toque continua iniciando a conversa |
| Rosto de 32 px | **Rosto de 128 px** e ícones de clima no mesmo estilo |
| Tela parada quando ocioso | **Relógio de repouso** depois de 20 segundos sem conversa, com o clima e o próximo compromisso; tocar nele acorda o robô |
| Para sair da tela do robô, só esperando | **Atalho para o relógio**: arrastar o dedo na tela do robô encerra a conversa e mostra o relógio na hora |
| Uma aparência só | **Três mostradores e oito fundos** para o relógio de repouso, trocados por voz ou pelo menu do relógio. Dois dos fundos são [fotos suas](../docs/foto-de-fundo.md) |
| Sem aviso da agenda | **Aviso de compromisso**: a placa toca e mostra o compromisso minutos antes de ele começar, mesmo sem conversa |
| Sem jogos | **Jogo de quebrar blocos**, jogado com o dedo, aberto por voz |
| Sem modo silencioso | **Modo silencioso**: o aviso de compromisso aparece sem tocar, e o relógio de repouso mostra o ícone de som desligado |
| Sem cartão de jogo | **Placar** em tela cheia, com os times e a situação da partida |
| Sem cartões para outros assuntos | Três cartões genéricos: **valor** (número em destaque com variação, para cotações e conversões), **lista** rolável e **texto** |
| Sem alarmes | **Alarmes, timers e lembretes** (também os que se repetem na semana) guardados na placa: tocam e aparecem na tela mesmo com a ponte desligada |
| Sem timer na tela | **Contagem regressiva** do timer em tela cheia e, com o robô parado, junto do relógio de repouso, sem esconder a agenda |
| Volume e brilho só por voz | **Barra na tela** para ajustar volume e brilho com o dedo |
| Ajustes só por voz | **Menu no relógio**: segurar o dedo no relógio de repouso abre o jogo, o modo silencioso, a aparência, o volume e o brilho |
| Bateria só como ícone | **Porcentagem da bateria** no lugar do ícone, na barra de status, e no menu. Durante a carga, um raio aparece ao lado do número |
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

Com `timer` verdadeiro, o alarme é um timer: a contagem regressiva aparece na tela quando a ponte envia a tela `timer` e, com o robô parado, fica junto do relógio de repouso até o tempo acabar. No mostrador simples a contagem divide a tela com a hora, em destaque. Nos mostradores completo e de agenda ela ocupa uma linha só (ícone, tempo que falta e nome), para o timer não esconder os compromissos. Um alarme que se repete nunca é timer.

Na hora marcada a placa acende a tela, mostra o lembrete e toca por até um minuto. O toque não depende do volume da conversa: começa em pelo menos 70% e sobe até 100% em poucos segundos. Quando o alarme para, o volume anterior volta. Tocar na tela ou chamar o robô para o alarme. Se a placa estiver no meio de uma conversa, o alarme espera ela terminar. Enquanto houver alarme marcado, a placa não desliga sozinha para economizar bateria.

## Relógio de repouso

Depois de 20 segundos sem conversa, a placa mostra o relógio de repouso. Para ele ser útil de relance, a placa busca na ponte, a cada 10 minutos e fora das conversas, os próximos compromissos e o clima:

```
GET /boxia/v1/ambient
Device-Id: <MAC da placa>
Authorization: Bearer <token do WebSocket>
```

```json
{"agenda": true, "events": [{"in": 1520, "time": "14:30", "title": "Reunião"}], "remind_s": 600, "weather": {"temp": 23, "desc": "Garoa fraca", "icon": "w_rain"}, "photo": "18a3f0c2-1f4a0", "next_s": 600}
```

O endereço é o mesmo do WebSocket, com `http` no lugar de `ws`, e a placa se identifica da mesma forma. `in` são os segundos até o compromisso começar: a placa soma ao próprio relógio. `events` e `weather` só vêm quando a consulta deu certo; sem a chave, a placa mantém o que já tinha. `next_s` diz em quantos segundos buscar de novo. Um servidor que responde 404 não é a ponte do Boxia: a placa volta a tentar só uma vez por hora e o relógio fica só com a hora e a data.

Para não esperar os 20 segundos, arraste o dedo na tela do robô, em qualquer direção: a conversa em andamento é encerrada e o relógio aparece na hora. Um toque no relógio chama o robô de volta.

### Menu

Segurar o dedo no relógio de repouso abre o menu. Um toque curto continua chamando o robô, e um esbarrão na tela não abre nada.

| Item | O que faz |
|---|---|
| Jogo | Abre o jogo de quebrar blocos |
| Silencioso | Liga ou desliga o modo silencioso. O item mostra o estado atual |
| Aparência | Entra na edição do mostrador e do fundo do relógio |
| Volume | Abre a barra de volume |
| Brilho | Abre a barra de brilho |

O canto do menu mostra a carga da bateria em porcentagem. Um toque fora dos itens fecha o menu, e parado por 15 segundos ele fecha sozinho. Ao fechar o menu, ou o que foi aberto por ele, a tela volta para o relógio. Tudo o que está no menu também existe por voz, menos o jogo, que só faz sentido com o dedo.

### Mostradores e fundos

| Mostrador | O que mostra |
|---|---|
| `completo` | No alto, a data e o clima; no meio, a hora; embaixo, o próximo compromisso |
| `simples` | Só a hora e a data |
| `agenda` | A hora menor no alto e os próximos compromissos |

Os fundos são `tema` (as cores do tema claro ou escuro), `noite`, `aurora`, `por_do_sol`, `floresta`, `retrowave`, `foto` e `foto_2`. Sem agenda e sem clima, os mostradores completo e de agenda mostram o relógio simples.

Há dois jeitos de trocar, e a escolha fica guardada na placa:

- **Por voz:** "coloca o fundo retrowave no relógio", "quero o mostrador de agenda". A prévia aparece por alguns segundos.
- **Pelo toque:** segure o dedo no relógio de repouso para abrir o menu e toque em **Aparência**. Uma moldura aparece em volta da tela. Arraste para os lados para trocar o mostrador e para cima ou para baixo para trocar o fundo. Um toque conclui, e a edição parada por 8 segundos termina sozinha. Fora da edição, arrastar não muda nada, para um esbarrão na tela não trocar a aparência.

| Ferramenta | Parâmetros | Retorno |
|---|---|---|
| `self.boxia.clock.style` | `face` e `background`, os dois opcionais. Vazio mantém o atual | JSON com `face` e `background` em vigor e `photo`, verdadeiro quando a foto de fundo está na placa |

### Foto de fundo

Quando a resposta acima traz `photo`, a ponte tem uma foto de fundo, e a placa a busca sempre que esse valor muda:

```
GET /boxia/v1/photo?w=240&h=240&n=1
```

A segunda foto, do fundo `foto_2`, vem em `photo2` e é pedida com `n=2`.

A resposta são os pixels prontos para desenhar, sem cabeçalho: largura × altura pixels RGB565, dois bytes cada (o menos significativo primeiro), linha a linha. A ponte corta a imagem pelo centro para o tamanho pedido, então qualquer tela de 32 a 480 pixels de lado é atendida. A foto fica na memória externa (PSRAM), com uma cópia no fim da partição `assets` (128 KB por foto): ao ligar, a placa usa a cópia e só busca de novo se a foto mudou na ponte. Sobre a foto, a placa desenha uma sombra para o texto continuar legível, e o mostrador simples sobe para o alto da tela, deixando a parte de baixo livre para o assunto da foto. Com o fundo `foto` escolhido e sem foto na placa, valem as cores do tema. O passo a passo para a pessoa está em [Foto de fundo](../docs/foto-de-fundo.md).

### Aviso de compromisso

A placa guarda os horários que recebeu. Quando faltam `remind_s` segundos para um compromisso (10 minutos por padrão, `AGENDA_AVISO_MIN` na ponte), ela acende a tela, mostra o compromisso por um minuto e toca três vezes, no volume da conversa. Como os horários ficam na placa, o aviso sai mesmo que a ponte caia depois. Durante uma conversa o aviso espera ela terminar; se o compromisso já tiver começado há mais de um minuto, é descartado. Tocar na tela fecha o aviso. Ficam de fora os compromissos de dia inteiro, os cancelados e os que você recusou. Com `remind_s` igual a 0 não há aviso.

### Modo silencioso

No modo silencioso, o aviso de compromisso acende a tela e mostra o cartão, mas não toca. O relógio de repouso e o próprio aviso mostram o ícone de som desligado, para ficar claro que o modo está ligado. Alarmes, timers e lembretes continuam tocando, como num telefone, e a conversa segue com som. A escolha fica guardada na placa.

- **Por voz:** "ativa o modo silencioso", "desliga o modo silencioso" ou "o modo silencioso está ligado?".
- **Pelo toque:** segure o dedo no relógio de repouso para abrir o menu e toque em **Silencioso**.

| Ferramenta | Parâmetros | Retorno |
|---|---|---|
| `self.boxia.silent` | `enabled`: 1 liga, 0 desliga e -1 (ou ausente) só consulta | JSON com `silent`, verdadeiro quando o modo está ligado |

## Jogo

Diga "abre o jogo de blocos", ou segure o dedo no relógio de repouso e toque em **Jogo** no menu. O jogo de quebrar blocos ocupa a tela: a barra segue o dedo e soltar o dedo lança a bola. A bola acelera a cada quatro blocos quebrados, e cada fase começa mais rápida que a anterior. São três vidas, e o recorde fica guardado na placa. Para sair, toque no X no alto da tela ou chame o robô. Um alarme ou aviso de compromisso também fecha o jogo para aparecer.

Se você só disser "quero jogar", o robô pergunta qual jogo: os de conversa (perguntas, charadas, adivinhação) continuam existindo, e o da tela só abre quando é ele que você pede.

O firmware conta o tempo da interface em saltos de 50 ms, o que limitaria o jogo a 20 quadros por segundo. Enquanto o jogo está aberto, o LVGL lê o tempo do relógio do sistema, com precisão de 1 ms, e o jogo roda a 30 quadros por segundo. Ao fechar, a contagem normal volta.

| Ferramenta | Parâmetros | Retorno |
|---|---|---|
| `self.boxia.game.start` | nenhum | `true`. O jogo abre quando a conversa termina |

## Placas sem toque

O que depende do dedo só existe em placas com toque, e a própria placa informa isso, sem configuração:

- A ferramenta do jogo só é registrada quando a placa tem toque. Sem ela, a ponte não oferece o jogo ao modelo.
- As respostas de `self.boxia.clock.style` e `self.boxia.silent` trazem `touch`. Só com `touch` verdadeiro a ponte ensina o caminho pelo menu.
- O menu, a edição do relógio e o atalho de arrastar para voltar a ele nascem de gestos, então simplesmente não acontecem numa tela sem toque. Nela, a aparência, o modo silencioso, o volume e o brilho são trocados por voz.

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
