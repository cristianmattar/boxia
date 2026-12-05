# Fase 1: montagem e validação do hardware

Objetivo: provar que fiação, microfone, alto-falante e tela funcionam, usando o firmware pronto do XiaoZhi e o servidor oficial deles. Nenhum código nosso entra aqui. Se algo falhar nesta fase, o problema é físico (fiação, solda ou alimentação), não de software.

**Critério de pronto:** você aperta o BOOT, fala, a tela muda de estado e o robô responde pelo alto-falante.

Referências usadas (conferidas em 14/11/2026):
- Firmware: release `v2.6.0` do repositório `78/xiaozhi-esp32`, build `bread-compact-wifi-128x64`.
- Pinos: `main/boards/bread-compact-wifi/config.h` no mesmo repositório.

## 1. Antes de ligar qualquer fio

- [ ] **Solda.** Se o INMP441 ou o MAX98357A vieram com a barra de pinos solta, solde antes. Encaixar sem solda gera mau contato, que em áudio aparece como chiado, estalos ou silêncio.
- [ ] **Cabo USB-C de dados.** Muitos cabos só carregam. Teste com o comando da seção 4: se a porta serial não aparecer, troque o cabo.
- [ ] **Pinagem do OLED.** Alguns módulos de 0,96" vêm na ordem `GND VCC SCL SDA` e outros em `VCC GND SCL SDA`. Ligue pelo que está escrito na placa, nunca pela posição.
- [ ] **Placa desconectada do USB** enquanto você monta a fiação.

## 2. Como usar a protoboard

Os três módulos vão na protoboard. A ESP32 fica fora dela, porque é larga demais: na protoboard de 830 pontos sobra no máximo uma fileira livre de um lado e nenhuma do outro, e os pinos 41 e 42 do OLED ficam inacessíveis.

- **Módulos na protoboard.** Encaixe cada módulo com a fileira de pinos **ao longo do comprimento** da protoboard, para que cada pino caia numa coluna numerada diferente. Se a fileira ficar na mesma coluna, os pinos entram em curto entre si.
- **ESP32 fora, ligada por jumpers fêmea-macho.** A ponta fêmea vai no pino da ESP32 e a ponta macho vai num furo livre da mesma coluna do pino do módulo.
- **Sem trilhos de alimentação.** Ligar módulo ao trilho exigiria jumpers macho-macho, que não estão na sua lista. Por isso cada alimentação sai de um pino próprio da ESP32: a DevKitC-1 tem dois pinos `3V3`, um `5V` e quatro `GND`, o que basta. Confira a serigrafia da sua placa, porque clones podem variar.
- **Microfone:** não cubra o furo de som do INMP441 e mantenha-o longe do alto-falante.

No total são 15 jumpers fêmea-macho.

Se quiser usar os trilhos (mais organizado e mais fácil de expandir), compre jumpers macho-macho ou use pedaços de fio rígido, como os de um cabo de rede.

## 3. Ligações

### Sinais (fêmea-macho, da ESP32 para a coluna do pino do módulo)

| Módulo | Pino do módulo | GPIO da ESP32-S3 |
|---|---|---|
| INMP441 | WS | 4 |
| INMP441 | SCK | 5 |
| INMP441 | SD | 6 |
| MAX98357A | DIN | 7 |
| MAX98357A | BCLK | 15 |
| MAX98357A | LRC | 16 |
| OLED | SDA | 41 |
| OLED | SCL | 42 |

### Alimentação (um pino da ESP32 para cada ligação)

| Pino do módulo | Pino da ESP32 |
|---|---|
| INMP441 VDD | `3V3` (primeiro) |
| OLED VCC | `3V3` (segundo) |
| MAX98357A VIN | **`5V`** |
| INMP441 GND | `GND` (1) |
| INMP441 L/R | `GND` (2), seleciona o canal esquerdo |
| MAX98357A GND | `GND` (3) |
| OLED GND | `GND` (4) |

### Alto-falante e pinos que ficam soltos

- Alto-falante nos dois terminais de saída do MAX98357A (`+` e `-`, normalmente um borne de parafuso). Nunca ligue o alto-falante ao GND da placa.
- MAX98357A `SD` e `GAIN`: deixe desconectados. Assim ele toca mono com ganho de 9 dB.

### Regras que evitam a maioria dos defeitos

1. **Todo GND é comum.** Todos os pinos `GND` da ESP32 já são ligados entre si na placa, então cada módulo ligado a qualquer um deles compartilha o mesmo terra.
2. **Nunca ligue 5 V no INMP441 nem no OLED.** O microfone queima com 5 V.
3. Jumpers de áudio (GPIO 4, 5, 6, 7, 15 e 16) o mais curtos possível e longe dos fios do alto-falante.

### Opcionais (não comprados)

O firmware já reconhece estes pinos. Nenhum é necessário para a fase 1.

| GPIO | Função | Ligação |
|---|---|---|
| 0 | Botão BOOT da própria placa: um clique liga ou desliga a conversa | Já existe na placa |
| 47 | Apertar e segurar para falar | Botão entre o GPIO 47 e o GND |
| 40 | Volume + | Botão entre o GPIO 40 e o GND |
| 39 | Volume - | Botão entre o GPIO 39 e o GND |

## 4. Gravar o firmware

O firmware certo é o **`v2.6.0_bread-compact-wifi-128x64.zip`**. O arquivo sem `-128x64` no nome é para a tela de 128x32 e mostra a imagem cortada na sua tela.

Download: https://github.com/78/xiaozhi-esp32/releases/tag/v2.6.0

### 4.1 Preparar o Linux

Instale o esptool (gravador oficial da Espressif):

```bash
pipx install esptool
```

Dê ao seu usuário acesso à porta serial. Depois deste comando, saia da sessão e entre de novo:

```bash
sudo usermod -aG dialout $USER
```

### 4.2 Conectar a placa

A DevKitC tem duas portas USB-C. Use a marcada como **COM** ou **UART**. Confira se a porta apareceu:

```bash
ls /dev/ttyACM* /dev/ttyUSB*
```

Se nada aparecer, o cabo provavelmente só carrega. Se ainda assim não aparecer com um cabo bom, segure o botão **BOOT**, aperte e solte o **RST**, e solte o BOOT. Isso força o modo de gravação.

### 4.3 Gravar

Descompacte o zip numa pasta própria. Ele traz um único binário completo (normalmente `merged-binary.bin`; confira o nome dentro do zip). Grave a partir do endereço zero, trocando a porta pela que apareceu no passo anterior:

```bash
esptool --chip esp32s3 --port /dev/ttyACM0 --baud 921600 write-flash 0x0 merged-binary.bin
```

Não use o esptool do `apt`. O pacote do Ubuntu 24.04 (versão 4.7) vem sem os arquivos do gravador e falha com `FileNotFoundError: ... stub_flasher_32s3.json`. Instale pelo `pipx`, como na seção 4.1. Se o do `apt` já estiver instalado, remova antes com `sudo apt remove esptool`.

Alternativa sem instalar nada: o gravador web da Espressif (https://espressif.github.io/esptool-js/) no Chrome, com o mesmo arquivo no endereço `0x0`.

## 5. Primeira inicialização

1. Aperte **RST**. A tela deve acender e o alto-falante deve tocar um aviso.
2. A placa cria uma rede Wi-Fi chamada `Xiaozhi-` seguida de um código. Conecte o celular nela.
3. Abra `http://192.168.4.1` e informe a sua rede Wi-Fi. **Só redes de 2,4 GHz funcionam.**
4. Depois de conectar, a placa fala e mostra um código de ativação de 6 dígitos.
5. Crie uma conta em https://xiaozhi.me, adicione um dispositivo e digite o código.
6. Aperte **BOOT** uma vez e faça uma pergunta.

Nesta fase o idioma e a qualidade da resposta não importam. O servidor oficial usa modelos chineses e pode responder em chinês. O que se valida aqui é: a tela mostra estados, o microfone capta (a tela muda para "ouvindo" e depois "pensando") e o alto-falante toca a resposta. O Claude e o português entram na fase 2.

## 6. Diagnóstico

Para ver o log da placa enquanto testa:

```bash
python3 -m serial.tools.miniterm /dev/ttyACM0 115200
```

(Requer `pip install pyserial`. Saia com `Ctrl+]`.)

| Sintoma | Causa mais provável | O que fazer |
|---|---|---|
| Porta serial não aparece | Cabo só de carga ou falta do grupo `dialout` | Trocar o cabo; refazer a seção 4.1 e reiniciar a sessão |
| Gravação falha no meio | Baud alto demais ou cabo ruim | Repetir com `--baud 460800` |
| Tela apagada | VCC e GND do OLED invertidos ou SDA e SCL trocados | Conferir pela serigrafia do módulo; trocar 41 e 42 se necessário |
| Tela mostra só a metade de cima | Firmware de 128x32 gravado | Gravar o zip com `-128x64` |
| Tela de cabeça para baixo | Firmware gira a imagem por padrão | Ignorar por enquanto; o ajuste é de software |
| Sem som algum | MAX98357A sem 5 V, DIN/BCLK/LRC trocados ou mau contato | Medir 5 V no VIN; conferir GPIO 7, 15 e 16; conferir solda |
| Chiado constante | GND não comum ou fios de áudio longos | Unificar GND; encurtar jumpers |
| Placa reinicia quando começa a tocar | Queda de tensão no pico do amplificador | Outra porta USB ou fonte melhor; abaixar o volume |
| Tela não sai de "ouvindo" ou não reage à voz | Microfone sem sinal | Conferir GPIO 4, 5 e 6; trocar L/R de GND para 3,3 V e testar de novo |
| Não conecta no Wi-Fi | Rede de 5 GHz ou senha errada | Usar rede de 2,4 GHz |

## 7. Depois da fase 1

Com o hardware validado, a fase 2 troca o servidor oficial por uma ponte própria em Python (voz para texto, Claude e texto para voz em português), mantendo este mesmo firmware. A fase 2 exige reconfigurar o endereço do servidor no dispositivo, o que é feito no passo de configuração da ponte.
