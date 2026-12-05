"""Uma conversa com a placa: protocolo WebSocket do XiaoZhi.

Fluxo: a placa manda `hello`, depois `listen start` e áudio Opus. Quando a fala termina,
a ponte transcreve, pede a resposta ao Claude e devolve a voz frase a frase, entre
`tts start` e `tts stop`. No modo automático a placa volta a ouvir sozinha.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from dataclasses import dataclass
from typing import Any

from aiohttp import WSMsgType, web

from ...audio import FRAME_MS, OUT_RATE, LevelMeter, OpusDecoder, OpusEncoder, UtteranceDetector
from ...assistant.emotions import emotion_for
from ...config import ROOT
from ...voices import TextToSpeech
from .llm import Responder
from .stt import SpeechToText

log = logging.getLogger(__name__)

# Quantos quadros de áudio a ponte manda adiantados em relação ao tempo real.
_LEAD_FRAMES = 6


@dataclass
class Engines:
    stt: SpeechToText
    tts: TextToSpeech
    silence_ms: int
    log_mic_levels: bool = False


class Session:
    def __init__(self, ws: web.WebSocketResponse, engines: Engines, responder: Responder, device: str) -> None:
        self._ws = ws
        self._engines = engines
        self._responder = responder
        self._device = device
        self._session_id = str(uuid.uuid4())
        self._decoder = OpusDecoder()
        self._encoder = OpusEncoder()
        self._detector = UtteranceDetector(engines.silence_ms)
        self._meter = LevelMeter(device, ROOT / "gravacoes" if engines.log_mic_levels else None)
        self._listening = False
        self._turn: asyncio.Task[None] | None = None

    async def run(self) -> None:
        log.info("[%s] conectado", self._device)
        try:
            async for msg in self._ws:
                if msg.type == WSMsgType.TEXT:
                    await self._on_json(json.loads(msg.data))
                elif msg.type == WSMsgType.BINARY:
                    self._on_audio(msg.data)
                elif msg.type == WSMsgType.ERROR:
                    log.warning("[%s] erro no WebSocket: %s", self._device, self._ws.exception())
        finally:
            await self._cancel_turn()
            await self._responder.aclose()
            self._meter.close()
            log.info("[%s] desconectado", self._device)

    # Mensagens da placa

    async def _on_json(self, msg: dict[str, Any]) -> None:
        kind = msg.get("type")
        if kind == "hello":
            await self._send(
                {
                    "type": "hello",
                    "transport": "websocket",
                    "session_id": self._session_id,
                    "audio_params": {
                        "format": "opus",
                        "sample_rate": OUT_RATE,
                        "channels": 1,
                        "frame_duration": FRAME_MS,
                    },
                }
            )
        elif kind == "listen":
            state = msg.get("state")
            if state == "start":
                log.info("[%s] ouvindo (modo %s)", self._device, msg.get("mode"))
                self._detector.reset()
                self._listening = True
            elif state == "stop":
                # Modo manual: a pessoa soltou o botão. Processa o que já foi captado.
                self._listening = False
                if self._detector.has_speech:
                    self._start_turn(self._detector.take())
                else:
                    self._detector.reset()
            elif state == "detect":
                log.info("[%s] palavra de ativação: %s", self._device, msg.get("text"))
        elif kind == "abort":
            log.info("[%s] interrompido pela placa (%s)", self._device, msg.get("reason"))
            await self._cancel_turn()
        else:
            log.debug("[%s] mensagem ignorada: %s", self._device, msg)

    def _on_audio(self, packet: bytes) -> None:
        if not self._listening:
            return
        pcm = self._decoder.decode(packet)
        if self._engines.log_mic_levels:
            self._meter.feed(pcm)
        utterance = self._detector.feed(pcm)
        if utterance is not None:
            self._listening = False
            self._start_turn(utterance)

    # Uma pergunta e uma resposta

    def _start_turn(self, pcm16k: bytes) -> None:
        self._turn = asyncio.create_task(self._handle_turn(pcm16k))

    async def _cancel_turn(self) -> None:
        if self._turn and not self._turn.done():
            self._turn.cancel()
            try:
                await self._turn
            except asyncio.CancelledError:
                pass
        self._turn = None

    async def _handle_turn(self, pcm16k: bytes) -> None:
        t0 = time.monotonic()
        text = await asyncio.to_thread(self._engines.stt.transcribe, pcm16k)
        log.info("[%s] você: %r (%.2f s)", self._device, text, time.monotonic() - t0)
        if not text:
            # Nada reconhecido: continua ouvindo.
            self._detector.reset()
            self._listening = True
            return

        await self._send({"type": "stt", "text": text})
        await self._send({"type": "llm", "emotion": "thinking"})

        tts_started = False
        queue: asyncio.Queue[tuple[str, list[bytes]] | None] = asyncio.Queue(maxsize=2)

        async def produce() -> None:
            # Gera a voz da próxima frase enquanto a anterior toca.
            try:
                async for sentence in self._responder.reply(text):
                    pcm = await asyncio.to_thread(self._engines.tts.synthesize, sentence)
                    await queue.put((sentence, self._encoder.encode(pcm)))
            finally:
                await queue.put(None)

        producer = asyncio.create_task(produce())
        try:
            first = True
            while (item := await queue.get()) is not None:
                sentence, packets = item
                if first:
                    log.info("[%s] primeira frase em %.2f s", self._device, time.monotonic() - t0)
                    await self._send({"type": "llm", "emotion": emotion_for(text) or "neutral"})
                    await self._send({"type": "tts", "state": "start"})
                    tts_started = True
                    first = False
                log.info("[%s] robô: %s", self._device, sentence)
                await self._send({"type": "tts", "state": "sentence_start", "text": sentence})
                await self._send_audio(packets)
            await producer
        except Exception:
            log.exception("[%s] falha ao responder", self._device)
            if not tts_started:
                await self._speak_error()
        finally:
            if not producer.done():
                producer.cancel()
            if tts_started and not self._ws.closed:
                await self._send({"type": "tts", "state": "stop"})

    async def _speak_error(self) -> None:
        message = "Desculpe, tive um problema para responder. Tente de novo."
        pcm = await asyncio.to_thread(self._engines.tts.synthesize, message)
        await self._send({"type": "tts", "state": "start"})
        await self._send({"type": "tts", "state": "sentence_start", "text": message})
        await self._send_audio(self._encoder.encode(pcm))
        await self._send({"type": "tts", "state": "stop"})

    # Envio

    async def _send(self, payload: dict[str, Any]) -> None:
        if self._ws.closed:
            return
        payload.setdefault("session_id", self._session_id)
        await self._ws.send_str(json.dumps(payload, ensure_ascii=False))

    async def _send_audio(self, packets: list[bytes]) -> None:
        """Envia no ritmo da reprodução, alguns quadros adiantado, para não lotar o buffer da placa."""
        frame_s = FRAME_MS / 1000
        start = time.monotonic()
        for i, packet in enumerate(packets):
            if self._ws.closed:
                return
            delay = start + (i - _LEAD_FRAMES) * frame_s - time.monotonic()
            if delay > 0:
                await asyncio.sleep(delay)
            await self._ws.send_bytes(packet)
        # Espera a frase terminar de tocar antes de mandar a próxima.
        remaining = start + len(packets) * frame_s - time.monotonic() - _LEAD_FRAMES * frame_s
        if remaining > 0:
            await asyncio.sleep(remaining)
