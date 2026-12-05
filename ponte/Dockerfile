# Ponte para CPU (VPS sem GPU). Modo Claude: Whisper small em int8 e voz Piper. Modo Gemini: só a rede.
# Com --build-arg KOKORO=1, a imagem inclui também a voz Kokoro (TTS=kokoro).
FROM python:3.12-slim

# libopus0: codec de áudio da placa. ca-certificates: HTTPS do Claude e do download dos modelos.
# tzdata: fuso horário, para o log e para o robô saberem a hora local.
# fonts-dejavu-core: fonte dos cartões mostrados na tela da placa.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libopus0 ca-certificates tzdata fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

RUN useradd --create-home --uid 1000 ponte
WORKDIR /app

# Dependências primeiro, para o cache do Docker não refazer tudo a cada mudança no código.
COPY pyproject.toml ./
RUN python -c "import tomllib; print('\\n'.join(tomllib.load(open('pyproject.toml', 'rb'))['project']['dependencies']))" \
        > /tmp/requisitos.txt \
    && pip install --no-cache-dir -r /tmp/requisitos.txt \
    && rm /tmp/requisitos.txt

# Vozes baixadas no build, para a imagem já sair pronta.
ARG KOKORO=0
COPY scripts/baixar_vozes.py /tmp/baixar_vozes.py
RUN if [ "$KOKORO" = "1" ]; then pip install --no-cache-dir "kokoro-onnx>=0.4"; fi \
    && python /tmp/baixar_vozes.py /app/vozes $( [ "$KOKORO" = "1" ] && echo --kokoro ) \
    && rm /tmp/baixar_vozes.py

COPY ponte ./ponte
COPY scripts ./scripts
RUN mkdir -p /app/.sessao-claude /app/gravacoes /home/ponte/.cache \
    && chown -R ponte:ponte /app /home/ponte

USER ponte
ENV PYTHONUNBUFFERED=1 \
    TZ=America/Sao_Paulo \
    WHISPER_DEVICE=cpu \
    WHISPER_MODEL=small \
    PORT=8000

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=300s \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/saude', timeout=4)"

CMD ["python", "-m", "ponte"]
