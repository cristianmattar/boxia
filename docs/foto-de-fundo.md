# Foto de fundo no relógio de repouso

Com o [firmware Boxia](../firmware/README.md), o relógio de repouso aceita uma foto sua como fundo: o seu cachorro, a família, uma paisagem. Você deixa o arquivo numa pasta da ponte e escolhe o fundo **Foto** por voz ou pelo toque. Não é preciso compilar nem gravar a placa de novo.

## O que você precisa

- A placa com o firmware Boxia e a ponte na versão 0.9.0 ou mais nova.
- Uma imagem em JPG, PNG ou WebP. Qualquer tamanho serve: a ponte ajusta para a tela da placa.

## Passo a passo

1. **Prepare a imagem.** A tela é quadrada (240 × 240 pixels na Spotpear 1.54"). A ponte corta a imagem pelo centro, então o ideal é já deixá-la quadrada, com pelo menos 480 × 480 pixels. Veja as [dicas](#dicas-para-a-foto-ficar-boa) abaixo.
2. **Salve com o nome `fundo`** na pasta `ponte/fotos`, por exemplo `ponte/fotos/fundo.jpg`. As extensões aceitas são `.jpg`, `.jpeg`, `.png` e `.webp`. Para ter uma segunda foto, salve-a como `fundo2`: ela aparece como **Foto 2**. Se o mesmo nome existir com mais de uma extensão, vale a primeira nessa ordem.
3. **Na primeira vez, recrie o container** para ele enxergar a pasta: na pasta `ponte`, rode `docker compose up -d`. Nas próximas trocas de foto isso não é necessário. Quem roda a ponte sem Docker não precisa reiniciar nada.
4. **Espere a placa buscar a foto.** Ela consulta a ponte a cada 10 minutos, fora das conversas. Para não esperar, desligue e ligue a placa: a foto chega cerca de meio minuto depois.
5. **Escolha o fundo.** Diga "coloca a foto no fundo do relógio". Ou segure o dedo no relógio de repouso para abrir o menu, toque em **Aparência**, arraste para cima ou para baixo até aparecer **Fundo: Foto** e toque para concluir.

Para trocar a foto, substitua o arquivo. A placa percebe a mudança na próxima consulta. Para tirar a foto, apague o arquivo: o relógio volta para as cores do tema até você escolher outro fundo.

## Dicas para a foto ficar boa

- **Deixe o assunto na metade de baixo.** Com o mostrador **simples**, a hora e a data ficam no alto da tela e a parte de baixo fica livre para a foto. É a combinação que mais valoriza a imagem.
- **Prefira um alto escuro e sem detalhes** (céu, parede, fundo liso). A placa escurece um pouco essa faixa para o texto branco aparecer, mas um fundo calmo ajuda.
- **Nos mostradores completo e de agenda** o texto ocupa a tela inteira, então a foto inteira é escurecida e vira uma textura de fundo.
- **Recorte e fundo novo:** para destacar uma pessoa ou um animal, recorte o assunto num editor de imagens (a maioria tem a função "remover fundo") e coloque-o sobre um fundo simples, como um degradê.
- **Imagens grandes não melhoram o resultado.** A tela tem poucos pixels: uma imagem de 480 × 480 a 720 × 720 já é mais que suficiente.

## Na VPS

A pasta `fotos` vai junto no `rsync` da [fase 3](fase-3-vps.md). O `deploy/Caddyfile` precisa encaminhar os caminhos `/boxia/*`, o que ele já faz a partir da versão 0.9.0 da ponte. Depois de copiar, rode o mesmo `docker compose ... up -d --build`.

## Privacidade

- O conteúdo de `ponte/fotos` é ignorado pelo Git: a sua foto não vai para o repositório.
- A foto só é entregue a uma placa autorizada, com o mesmo token do WebSocket. Navegadores e aparelhos sem o token recebem uma recusa.
- A placa guarda uma cópia da foto, que continua nela depois de desligar. Para apagar a cópia, apague o arquivo na ponte e espere a próxima consulta.

## Como funciona

A ponte informa à placa, junto dos dados da tela de repouso, uma identificação da foto que muda quando o arquivo muda. Com um valor novo, a placa pede a imagem no tamanho da própria tela e a ponte responde com os pixels já convertidos (RGB565). Os detalhes do protocolo estão em [Relógio de repouso](../firmware/README.md#relógio-de-repouso).

## Diagnóstico

| Sintoma | Causa provável | O que fazer |
|---|---|---|
| O fundo **Foto** não aparece ao arrastar na edição da aparência | A placa ainda não recebeu a foto | Esperar a próxima consulta (até 10 minutos) ou desligar e ligar a placa |
| O robô diz que a placa ainda não tem a foto | O arquivo não está na pasta, tem outro nome ou o container não enxerga a pasta | Conferir `ponte/fotos/fundo.jpg` e rodar `docker compose up -d` na pasta `ponte` |
| O log da ponte diz que a foto não pôde ser lida | O arquivo não é uma imagem válida | Salvar de novo em JPG ou PNG |
| O log da ponte não mostra `Foto de fundo ... preparada` | A placa não pediu a foto: firmware antigo ou ponte inalcançável | Gravar o firmware Boxia atual e conferir a conexão da placa |
| A foto aparece cortada | A imagem não é quadrada, e a ponte corta pelo centro | Recortar a imagem em formato quadrado, com o assunto no centro |
| O texto fica difícil de ler | O alto da foto é claro ou cheio de detalhes | Usar uma foto com o alto mais escuro, ou escolher outro mostrador |
