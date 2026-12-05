"""Modo Gemini Live: cria o cliente do Google uma vez e atende as conversas."""

from __future__ import annotations

import logging

from aiohttp import web
from google import genai
from google.genai import types

from ...assistant.calendar import Calendar
from ...config import Config
from ...voices import make_tts
from .session import GeminiSession

log = logging.getLogger(__name__)


class GeminiMode:
    def __init__(self, cfg: Config) -> None:
        self._cfg = cfg
        # O Live API só está disponível na versão v1alpha; nas outras a conexão responde 404.
        self._client = genai.Client(api_key=cfg.gemini_api_key, http_options=types.HttpOptions(api_version="v1alpha"))
        log.info("Carregando a voz local, usada só para avisos de erro.")
        self._tts = make_tts(cfg)
        # Compartilhada entre as conversas, para aproveitar o cache da agenda.
        self._calendar = Calendar(list(cfg.agenda_urls), cfg.timezone) if cfg.agenda_urls else None
        extras = ", agenda do Google" if self._calendar else ""
        self.description = f"Gemini Live ({cfg.gemini_model}, voz {cfg.gemini_voice}{extras})"

    async def handle(self, ws: web.WebSocketResponse, device: str, client_ip: str) -> None:
        await GeminiSession(ws, self._cfg, self._client, self._tts, device, client_ip, self._calendar).run()
