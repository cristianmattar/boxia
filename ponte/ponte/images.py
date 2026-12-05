"""Imagens temporárias que a placa baixa para mostrar na tela (cartões de relógio, clima e agenda).

Cada imagem ganha um endereço aleatório, impossível de adivinhar, e expira em poucos minutos.
"""

from __future__ import annotations

import secrets
import time

_TTL_S = 300
_MAX_ITEMS = 50


class ImageStore:
    def __init__(self) -> None:
        self._items: dict[str, tuple[float, bytes]] = {}

    def put(self, png: bytes) -> str:
        """Guarda a imagem e devolve o identificador usado na URL."""
        self._expire()
        token = secrets.token_urlsafe(16)
        self._items[token] = (time.monotonic(), png)
        return token

    def get(self, token: str) -> bytes | None:
        self._expire()
        item = self._items.get(token)
        return item[1] if item else None

    def _expire(self) -> None:
        now = time.monotonic()
        for token in [t for t, (at, _) in self._items.items() if now - at > _TTL_S]:
            del self._items[token]
        while len(self._items) > _MAX_ITEMS:
            del self._items[next(iter(self._items))]


IMAGES = ImageStore()
IMAGE_PATH = "/xiaozhi/img/"
