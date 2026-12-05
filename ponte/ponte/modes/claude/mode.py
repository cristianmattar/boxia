"""Modo Claude: carrega o Whisper e a voz local uma vez e atende as conversas."""

from __future__ import annotations

import logging

from aiohttp import web

from ...config import Config
from ...voices import make_tts
from .llm import make_responder
from .session import Engines, Session
from .stt import SpeechToText

log = logging.getLogger(__name__)


class ClaudeMode:
    def __init__(self, cfg: Config) -> None:
        self._cfg = cfg
        log.info("Carregando modelos. Na primeira vez o Whisper é baixado, o que pode levar alguns minutos.")
        self._engines = Engines(
            stt=SpeechToText(cfg),
            tts=make_tts(cfg),
            silence_ms=cfg.silence_ms,
            log_mic_levels=cfg.log_mic_levels,
        )
        if cfg.llm == "eco":
            self.description = "eco (repete o que ouviu)"
        else:
            self.description = f"Claude ({cfg.claude_model}, esforço {cfg.claude_effort})"

    async def handle(self, ws: web.WebSocketResponse, device: str, client_ip: str) -> None:
        await Session(ws, self._engines, make_responder(self._cfg), device).run()
