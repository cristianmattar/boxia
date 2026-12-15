"""Foto de fundo do relógio de repouso (firmware Boxia).

A pessoa deixa uma imagem chamada `fundo` e, se quiser, outra `fundo2` (JPG, PNG ou WebP) na pasta
`fotos` da ponte. A placa
descobre que ela existe pelos dados da tela de repouso e busca a imagem já no tamanho da tela dela,
pronta para desenhar: pixels RGB565, dois bytes por pixel (o menos significativo primeiro), linha a
linha. Assim a placa não precisa decodificar JPG nem redimensionar nada.

A imagem é cortada pelo centro para preencher a tela inteira. O passo a passo para a pessoa está em
docs/foto-de-fundo.md.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

log = logging.getLogger(__name__)

NAMES = ("fundo", "fundo2")  # os fundos `foto` e `foto_2` da placa
EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp")
MIN_SIDE = 32
MAX_SIDE = 480
# Matriz de Bayer 4x4: espalha o erro de reduzir para 16 bits, para os degradês não saírem em faixas.
_BAYER = (np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]], dtype=np.float32) + 0.5) / 16 - 0.5


def to_rgb565(image: Image.Image, width: int, height: int) -> bytes:
    """Corta a imagem pelo centro para o tamanho pedido e devolve os pixels em RGB565."""
    fitted = ImageOps.fit(ImageOps.exif_transpose(image).convert("RGB"), (width, height), Image.Resampling.LANCZOS)
    pixels = np.asarray(fitted, dtype=np.float32)
    noise = np.tile(_BAYER, (height // 4 + 1, width // 4 + 1))[:height, :width]
    red = np.clip(pixels[:, :, 0] + noise * 8, 0, 255).astype(np.uint16) >> 3
    green = np.clip(pixels[:, :, 1] + noise * 4, 0, 255).astype(np.uint16) >> 2
    blue = np.clip(pixels[:, :, 2] + noise * 8, 0, 255).astype(np.uint16) >> 3
    return ((red << 11) | (green << 5) | blue).astype("<u2").tobytes()


class Photo:
    def __init__(self, folder: Path, name: str = NAMES[0]) -> None:
        self._name = name
        self._folder = folder
        self._cache: tuple[str, int, int, bytes] | None = None
        self._bad = ""  # versão que não pôde ser lida, para não tentar (nem avisar) a cada busca
        self._lock = asyncio.Lock()

    def _file(self) -> Path | None:
        for extension in EXTENSIONS:
            path = self._folder / (self._name + extension)
            if path.is_file():
                return path
        return None

    def version(self) -> str:
        """Identificação da foto atual: muda quando o arquivo muda. Vazio: não há foto."""
        path = self._file()
        if path is None:
            return ""
        try:
            stat = path.stat()
        except OSError:
            return ""
        version = f"{stat.st_mtime_ns:x}-{stat.st_size:x}"
        return "" if version == self._bad else version

    async def pixels(self, width: int, height: int) -> bytes | None:
        """A foto no tamanho da tela, em RGB565. None: não há foto ou ela não pôde ser lida."""
        async with self._lock:
            version = self.version()
            path = self._file()
            if not version or path is None:
                return None
            if self._cache is not None and self._cache[:3] == (version, width, height):
                return self._cache[3]
            try:
                data = await asyncio.to_thread(self._render, path, width, height)
            except Exception as exc:  # noqa: BLE001 (um arquivo ruim não pode derrubar a tela de repouso)
                self._bad = version
                log.warning("A foto de fundo %s não pôde ser lida (%s).", path.name, type(exc).__name__)
                return None
            self._cache = (version, width, height, data)
            log.info("Foto de fundo %s preparada para a tela de %d x %d.", path.name, width, height)
            return data

    @staticmethod
    def _render(path: Path, width: int, height: int) -> bytes:
        with Image.open(path) as image:
            return to_rgb565(image, width, height)
