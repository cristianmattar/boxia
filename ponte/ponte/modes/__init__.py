"""Modos de conversa.

Cada modo recebe a conexão já autenticada de uma placa e conduz a conversa até ela terminar.
O modo é escolhido pela variável LLM:

- claude (padrão): Whisper reconhece a fala, o Claude responde e uma voz local fala.
- eco: igual ao claude, mas repete o que ouviu. Serve para testar o hardware.
- gemini: o Gemini Live ouve, pensa e responde em voz.
"""

from __future__ import annotations

from typing import Protocol

from aiohttp import web

from ..config import Config


class Mode(Protocol):
    description: str

    async def handle(self, ws: web.WebSocketResponse, device: str, client_ip: str) -> None:
        """Conduz uma conversa com a placa conectada em `ws`."""
        ...


def load_mode(cfg: Config) -> Mode:
    """Carrega o modo configurado. Os modelos pesados só são importados pelo modo que os usa."""
    if cfg.llm == "gemini":
        from .gemini.mode import GeminiMode

        return GeminiMode(cfg)
    from .claude.mode import ClaudeMode

    return ClaudeMode(cfg)
