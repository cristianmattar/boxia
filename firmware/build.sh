#!/usr/bin/env bash
# Compila o firmware Boxia para a Spotpear ESP32-S3 1.54" (tela com toque).
#
# Parte sempre do XiaoZhi original, na versão fixada, aplica as mudanças do Boxia e compila com o
# ESP-IDF em Docker. Nada é gravado na placa: para isso, use python3 scripts/gravar.py.
#
# Uso: ./build.sh                      compila
#      ./build.sh --listar-palavras   mostra os modelos de palavra de ativação disponíveis
#
# Opções em firmware/.env (não vai para o git):
#   BOXIA_WAKE_WORD=wn9_hiesp         modelo de palavra de ativação (padrão: "Jarvis")
#   BOXIA_WAKE_PHRASE=Minha Frase     frase própria, no lugar de um modelo pronto (experimental);
#                                     grafias alternativas separadas por ";" aumentam o acerto
#   BOXIA_WAKE_THRESHOLD=20           sensibilidade da frase própria, de 1 a 99 (menor: mais sensível)
set -euo pipefail
cd "$(dirname "$0")"

# Lê só as chaves esperadas do .env, sem executar o arquivo como script.
option() {
    local value="${!1:-}"
    [ -n "$value" ] || value="$(grep -E "^$1=" .env 2>/dev/null | tail -1 | cut -d= -f2- || true)"
    printf '%s' "$value"
}
WAKE_WORD="$(option BOXIA_WAKE_WORD)"
WAKE_PHRASE="$(option BOXIA_WAKE_PHRASE)"
WAKE_THRESHOLD="$(option BOXIA_WAKE_THRESHOLD)"
WAKE_THRESHOLD="${WAKE_THRESHOLD:-20}"
if [ -n "$WAKE_PHRASE" ]; then
    if ! printf '%s' "$WAKE_PHRASE" | grep -Eq '^[A-Za-z][A-Za-z ;]{2,119}$'; then
        echo "BOXIA_WAKE_PHRASE inválida: use letras sem acento e espaços. Separe grafias alternativas com ';'." >&2
        exit 1
    fi
    if ! printf '%s' "$WAKE_THRESHOLD" | grep -Eq '^[1-9][0-9]?$'; then
        echo "BOXIA_WAKE_THRESHOLD inválido: use um número de 1 a 99." >&2
        exit 1
    fi
fi
# O XiaoZhi compila por padrão com a palavra em chinês. No Boxia o padrão é "Jarvis".
WAKE_WORD="${WAKE_WORD:-wn9_jarvis_tts}"
if [ -n "$WAKE_WORD" ] && ! printf '%s' "$WAKE_WORD" | grep -Eq '^wn9[sl]?_[a-z0-9_]+$'; then
    echo "BOXIA_WAKE_WORD inválido: '$WAKE_WORD'. Use um modelo de ./build.sh --listar-palavras." >&2
    exit 1
fi

UPSTREAM_TAG="v2.4.2"
BOARD="spotpear/sp-esp32-s3-1.54-muma"
LANGUAGE="pt-BR"
IDF_IMAGE="espressif/idf:v5.5.4"
SRC="xiaozhi-esp32"

if [ ! -d "$SRC" ]; then
    echo "Baixando o XiaoZhi $UPSTREAM_TAG..."
    git clone --quiet --depth 1 --branch "$UPSTREAM_TAG" https://github.com/78/xiaozhi-esp32.git "$SRC"
fi

if [ "${1:-}" = "--listar-palavras" ]; then
    if [ ! -d "$SRC/managed_components" ]; then
        echo "Compile uma vez com ./build.sh antes de listar: os modelos vêm com as dependências." >&2
        exit 1
    fi
    docker run --rm -v "$PWD/$SRC":/project -w /project -u "$(id -u):$(id -g)" -e HOME=/tmp "$IDF_IMAGE" \
        bash -lc "python scripts/build.py --list-wake-words" 2>/dev/null | grep -E '^(MODEL|wn9)'
    exit 0
fi

echo "Restaurando o código original (mantém dependências e cache de compilação)..."
git -C "$SRC" checkout --quiet -- .
git -C "$SRC" clean -fdq main scripts boxia-emoji

echo "Aplicando o Boxia..."
cp -r overlay/main/. "$SRC/main/"
mkdir -p "$SRC/boxia-emoji"
cp -r overlay/boxia-emoji/. "$SRC/boxia-emoji/"
if [ -n "$WAKE_PHRASE" ]; then
    python3 scripts/patch_xiaozhi.py "$SRC" --frase "$WAKE_PHRASE" --limiar "$WAKE_THRESHOLD"
    WAKE_ARGS=""
else
    python3 scripts/patch_xiaozhi.py "$SRC"
    WAKE_ARGS=" --wake-word $WAKE_WORD"
fi

echo "Compilando no Docker ($IDF_IMAGE). A primeira vez demora alguns minutos..."
docker run --rm -v "$PWD/$SRC":/project -w /project -u "$(id -u):$(id -g)" -e HOME=/tmp "$IDF_IMAGE" \
    bash -lc "python scripts/build.py $BOARD --language $LANGUAGE$WAKE_ARGS" > build.log 2>&1 || {
        echo "A compilação falhou. Últimas linhas de firmware/build.log:"
        grep -E "error|Error|FAILED" build.log | tail -15
        exit 1
    }

mkdir -p dist
cp "$SRC/build/xiaozhi.bin" dist/boxia-app.bin
cp "$SRC/build/generated_assets.bin" dist/boxia-assets.bin
echo "Pronto: firmware/dist/boxia-app.bin e firmware/dist/boxia-assets.bin"
