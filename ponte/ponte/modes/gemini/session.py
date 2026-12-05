"""Modo Gemini Live: o Gemini ouve, pensa e responde em voz, sem Whisper, Claude nem Piper.

Fluxo: a voz da placa (Opus 16 kHz) é decodificada e enviada ao Gemini Live como PCM. O Gemini
detecta sozinho o fim da fala e devolve a resposta em áudio PCM a 24 kHz, que a ponte codifica
em Opus e toca na placa no ritmo da reprodução. As transcrições vão para o log e para a tela.

Requer GEMINI_API_KEY (Google AI Studio). Na camada grátis, o Google pode usar as conversas para
melhorar os produtos dele; no plano pago, não.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import time
import uuid
from typing import Any

import numpy as np
from aiohttp import WSMsgType, web
from google import genai
from google.genai import types

from ...assistant.persona import build_prompt
from ...assistant.tools import DECLARATIONS, END_CONVERSATION, Tools
from ...audio import FRAME_MS, IN_RATE, OUT_FRAME_SAMPLES, OUT_RATE, OpusDecoder, OpusEncoder
from ...config import Config
from ...voices import TextToSpeech

log = logging.getLogger(__name__)

# Quantos quadros de áudio a ponte manda adiantados em relação ao tempo real.
_LEAD_FRAMES = 6
_FRAME_S = FRAME_MS / 1000
_FRAME_BYTES = OUT_FRAME_SAMPLES * 2
_SENTENCE_END = re.compile(r"[.!?…]\s*$")
# Despedidas em português. Complementa a ferramenta encerrar_conversa, que o modelo nem sempre chama.
_FAREWELL = re.compile(
    r"\b(tchau|até mais|até logo|até amanhã|até depois|até a próxima|falou|fui|pode parar|para de ouvir|"
    r"encerrar a conversa|pode desligar)\b",
    re.IGNORECASE,
)

# Quando o Google recusa a busca por cota, as próximas conversas ficam sem busca por este tempo,
# para não atrasar cada conexão com uma tentativa que vai falhar.
_SEARCH_RETRY_S = 3600
_search_blocked_until = 0.0

# Gênero das vozes pré-definidas mais usadas. Voz fora da lista: sem instrução de gênero.
VOICE_FEMININE = {
    "Kore": True,
    "Aoede": True,
    "Leda": True,
    "Zephyr": True,
    "Puck": False,
    "Charon": False,
    "Fenrir": False,
    "Orus": False,
}

def live_config(cfg: Config, resume_handle: str | None, search: bool | None = None) -> types.LiveConnectConfig:
    use_search = cfg.gemini_search if search is None else search
    tools: list[Any] = [
        types.Tool(function_declarations=[types.FunctionDeclaration.model_validate(d) for d in DECLARATIONS])
    ]
    if use_search:
        tools.append(types.Tool(google_search=types.GoogleSearch()))
    return types.LiveConnectConfig(
        response_modalities=[types.Modality.AUDIO],
        system_instruction=build_prompt(
            name=cfg.robot_name,
            feminine=VOICE_FEMININE.get(cfg.gemini_voice),
            timezone=cfg.timezone,
            text_to_speech=False,
            tools=True,
            search=use_search,
        ),
        speech_config=types.SpeechConfig(
            voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=cfg.gemini_voice)
            )
        ),
        input_audio_transcription=types.AudioTranscriptionConfig(),
        output_audio_transcription=types.AudioTranscriptionConfig(),
        tools=tools,
        # Conversas longas: o Gemini resume o início em vez de encerrar a sessão.
        context_window_compression=types.ContextWindowCompressionConfig(sliding_window=types.SlidingWindow()),
        # Permite retomar a mesma conversa se a conexão com o Google cair.
        session_resumption=types.SessionResumptionConfig(handle=resume_handle),
    )


class GeminiSession:
    """Uma conversa com a placa, respondida pelo Gemini Live."""

    def __init__(
        self,
        ws: web.WebSocketResponse,
        cfg: Config,
        client: genai.Client,
        tts: TextToSpeech,
        device: str,
        client_ip: str = "",
    ) -> None:
        self._ws = ws
        self._cfg = cfg
        self._client = client
        self._tts = tts
        self._device = device
        self._session_id = str(uuid.uuid4())
        self._tools = Tools(cfg.timezone, cfg.default_city, client_ip)
        self._decoder = OpusDecoder()
        self._encoder = OpusEncoder()

        self._live: Any = None  # sessão do Gemini Live (AsyncSession)
        self._stack: contextlib.AsyncExitStack | None = None
        self._receiver: asyncio.Task[None] | None = None
        self._connect_lock = asyncio.Lock()
        self._resume_handle: str | None = None
        # Desligada sozinha se o Google recusar a busca por cota.
        self._search = cfg.gemini_search and time.monotonic() >= _search_blocked_until

        self._listening = False
        self._speaking = False
        self._turn_done = False
        self._dropping = False  # resposta interrompida pela placa: descarta o resto
        self._buf = bytearray()
        self._audio_ready = asyncio.Event()
        self._clock = 0.0
        self._player: asyncio.Task[None] | None = None

        self._user_text = ""
        self._bot_text = ""
        self._sentence = ""
        self._last_activity = time.monotonic()
        self._end_after_turn = False  # a pessoa se despediu: encerra depois da despedida

    async def run(self) -> None:
        log.info("[%s] conectado (Gemini Live, modelo %s, voz %s)", self._device, self._cfg.gemini_model, self._cfg.gemini_voice)
        self._player = asyncio.create_task(self._play_loop())
        watchdog = asyncio.create_task(self._idle_watchdog())
        try:
            async for msg in self._ws:
                if msg.type == WSMsgType.TEXT:
                    await self._on_json(json.loads(msg.data))
                elif msg.type == WSMsgType.BINARY:
                    await self._on_audio(msg.data)
                elif msg.type == WSMsgType.ERROR:
                    log.warning("[%s] erro no WebSocket: %s", self._device, self._ws.exception())
        finally:
            for task in (watchdog, self._player):
                task.cancel()
            await self._disconnect()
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
                    "audio_params": {"format": "opus", "sample_rate": OUT_RATE, "channels": 1, "frame_duration": FRAME_MS},
                }
            )
        elif kind == "listen":
            state = msg.get("state")
            if state == "start":
                log.info("[%s] ouvindo (modo %s)", self._device, msg.get("mode"))
                self._listening = True
                self._last_activity = time.monotonic()
                await self._connected()
            elif state == "stop":
                # Modo manual: a pessoa soltou o botão. Avisa o Gemini que a fala terminou.
                self._listening = False
                if self._live is not None:
                    with contextlib.suppress(Exception):
                        await self._live.send_realtime_input(audio_stream_end=True)
            elif state == "detect":
                log.info("[%s] palavra de ativação: %s", self._device, msg.get("text"))
        elif kind == "abort":
            log.info("[%s] interrompido pela placa (%s)", self._device, msg.get("reason"))
            self._dropping = not self._turn_done
            await self._stop_playback()

    async def _on_audio(self, packet: bytes) -> None:
        if not self._listening:
            return
        live = await self._connected()
        if live is None:
            return
        pcm = self._decoder.decode(packet)
        try:
            await live.send_realtime_input(audio=types.Blob(data=pcm, mime_type=f"audio/pcm;rate={IN_RATE}"))
        except Exception as exc:  # noqa: BLE001 (conexão caiu: reconecta no próximo pacote)
            log.warning("[%s] falha ao enviar áudio ao Gemini: %s", self._device, exc)
            await self._disconnect()

    # Conexão com o Gemini

    async def _connected(self) -> Any:
        if self._live is not None:
            return self._live
        async with self._connect_lock:
            if self._live is not None:
                return self._live
            stack = contextlib.AsyncExitStack()
            try:
                live = await self._open(stack)
            except Exception as exc:
                await stack.aclose()
                if "prepayment credits are depleted" in str(exc):
                    log.error(
                        "[%s] O Gemini recusou a conexão porque o projeto da chave está no plano pago sem saldo. "
                        "Use uma chave de um projeto sem faturamento (camada grátis) ou adicione saldo no AI Studio.",
                        self._device,
                    )
                else:
                    log.exception("[%s] não foi possível conectar ao Gemini Live", self._device)
                self._listening = False
                await self._speak_error()
                return None
            self._stack, self._live = stack, live
            self._receiver = asyncio.create_task(self._receive(live))
            log.info("[%s] sessão do Gemini Live %s", self._device, "retomada" if self._resume_handle else "aberta")
            return live

    async def _open(self, stack: contextlib.AsyncExitStack) -> Any:
        """Abre a sessão. Se a busca do Google for recusada por cota, tenta de novo sem ela."""
        def connect(search: bool) -> Any:
            config = live_config(self._cfg, self._resume_handle, search=search)
            return self._client.aio.live.connect(model=self._cfg.gemini_model, config=config)

        try:
            return await stack.enter_async_context(connect(self._search))
        except Exception as exc:
            if not (self._search and "exceeded your current quota" in str(exc)):
                raise
        global _search_blocked_until
        _search_blocked_until = time.monotonic() + _SEARCH_RETRY_S
        self._search = False
        log.warning(
            "[%s] O Google recusou a busca na internet por cota (comum na camada grátis). "
            "As conversas seguem sem busca e a ponte tenta de novo em 1 hora. "
            "Veja os limites em https://aistudio.google.com/rate-limit.",
            self._device,
        )
        return await stack.enter_async_context(connect(False))

    async def _disconnect(self) -> None:
        receiver, self._receiver = self._receiver, None
        stack, self._stack = self._stack, None
        self._live = None
        if receiver is not None and receiver is not asyncio.current_task():
            receiver.cancel()
        if stack is not None:
            with contextlib.suppress(Exception):
                await stack.aclose()

    async def _receive(self, live: Any) -> None:
        try:
            while True:
                got_any = False
                async for message in live.receive():
                    got_any = True
                    await self._on_gemini(message)
                if not got_any:
                    break  # conexão encerrada pelo Google
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            log.warning("[%s] conexão com o Gemini encerrada: %s", self._device, exc)
        if self._live is live:
            await self._disconnect()

    async def _on_gemini(self, message: types.LiveServerMessage) -> None:
        if message.session_resumption_update and message.session_resumption_update.new_handle:
            self._resume_handle = message.session_resumption_update.new_handle
        if message.tool_call and message.tool_call.function_calls:
            await self._on_tool_call(message.tool_call.function_calls)
        if message.go_away:
            log.info("[%s] o Gemini vai encerrar a conexão em breve; a conversa será retomada.", self._device)
        content = message.server_content
        if content is None:
            return
        if content.input_transcription and content.input_transcription.text:
            self._user_text += content.input_transcription.text
            self._last_activity = time.monotonic()
        if content.interrupted:
            await self._stop_playback()
        if content.model_turn and content.model_turn.parts and not self._dropping:
            for part in content.model_turn.parts:
                if part.inline_data and part.inline_data.data:
                    await self._on_model_audio(part.inline_data.data)
        if content.output_transcription and content.output_transcription.text and not self._dropping:
            await self._on_model_text(content.output_transcription.text)
        if content.turn_complete:
            if self._dropping:
                self._dropping = False
                self._reset_turn()
            elif not self._speaking and self._end_after_turn:
                await self._end_conversation()  # despedida sem áudio: encerra direto
            else:
                self._turn_done = True
                self._audio_ready.set()

    async def _on_tool_call(self, calls: list[types.FunctionCall]) -> None:
        responses = []
        for call in calls:
            name = call.name or ""
            if name == END_CONVERSATION:
                self._end_after_turn = True
                log.info("[%s] a pessoa se despediu: a conversa será encerrada após a resposta.", self._device)
                responses.append(types.FunctionResponse(id=call.id, name=name, response={"ok": True}))
                continue
            result = await self._tools.call(name, dict(call.args or {}))
            log.info("[%s] ferramenta %s(%s) -> %s", self._device, name, call.args or "", result)
            responses.append(types.FunctionResponse(id=call.id, name=name, response=result))
        self._last_activity = time.monotonic()
        live = self._live
        if live is not None:
            await live.send_tool_response(function_responses=responses)

    async def _on_model_audio(self, pcm: bytes) -> None:
        if not self._speaking:
            self._speaking = True
            self._listening = False
            user = self._user_text.strip()
            log.info("[%s] você: %r", self._device, user)
            if _FAREWELL.search(user) and not self._end_after_turn:
                self._end_after_turn = True
                log.info("[%s] despedida reconhecida na fala: a conversa será encerrada após a resposta.", self._device)
            if user:
                await self._send({"type": "stt", "text": user})
            await self._send({"type": "llm", "emotion": "neutral"})
            await self._send({"type": "tts", "state": "start"})
        self._buf += pcm
        self._last_activity = time.monotonic()
        self._audio_ready.set()

    async def _on_model_text(self, text: str) -> None:
        self._bot_text += text
        self._sentence += text
        if _SENTENCE_END.search(self._sentence):
            await self._send({"type": "tts", "state": "sentence_start", "text": self._sentence.strip()})
            self._sentence = ""

    # Reprodução na placa

    async def _play_loop(self) -> None:
        while True:
            await self._audio_ready.wait()
            self._audio_ready.clear()
            while len(self._buf) >= _FRAME_BYTES or (self._turn_done and self._buf):
                chunk = bytes(self._buf[:_FRAME_BYTES])
                del self._buf[:_FRAME_BYTES]
                if len(chunk) < _FRAME_BYTES:
                    chunk += bytes(_FRAME_BYTES - len(chunk))
                now = time.monotonic()
                if self._clock < now:
                    self._clock = now  # a placa já tocou tudo o que tinha: recomeça a contagem
                delay = self._clock - _LEAD_FRAMES * _FRAME_S - now
                if delay > 0:
                    await asyncio.sleep(delay)
                if self._ws.closed:
                    return
                if not self._speaking:
                    break  # interrompido durante a espera
                await self._ws.send_bytes(self._encoder.encode(np.frombuffer(chunk, dtype=np.int16))[0])
                self._clock += _FRAME_S
            if self._turn_done and not self._buf and self._speaking:
                # Espera a placa terminar de tocar antes de liberar o microfone.
                remaining = self._clock - time.monotonic()
                if remaining > 0:
                    await asyncio.sleep(remaining)
                await self._finish_turn()

    async def _finish_turn(self) -> None:
        if self._sentence.strip():
            await self._send({"type": "tts", "state": "sentence_start", "text": self._sentence.strip()})
        log.info("[%s] robô: %s", self._device, self._bot_text.strip())
        await self._send({"type": "tts", "state": "stop"})
        self._reset_turn()
        if self._end_after_turn:
            await self._end_conversation()

    async def _end_conversation(self) -> None:
        """Fecha a conexão com a placa, que volta a esperar a palavra de ativação."""
        log.info("[%s] conversa encerrada pela despedida.", self._device)
        self._listening = False
        await self._ws.close()

    async def _stop_playback(self) -> None:
        self._buf.clear()
        if self._speaking:
            await self._send({"type": "tts", "state": "stop"})
        self._reset_turn()

    def _reset_turn(self) -> None:
        self._speaking = False
        self._turn_done = False
        self._user_text = ""
        self._bot_text = ""
        self._sentence = ""
        self._last_activity = time.monotonic()

    async def _idle_watchdog(self) -> None:
        """Encerra a conversa depois de um tempo sem fala, para não enviar silêncio ao Gemini à toa."""
        limit = self._cfg.gemini_idle_s
        while True:
            await asyncio.sleep(5)
            if self._speaking:
                continue
            if time.monotonic() - self._last_activity > limit:
                log.info("[%s] %d s sem conversa: encerrando.", self._device, limit)
                await self._ws.close()
                return

    async def _speak_error(self) -> None:
        message = "Desculpe, não consegui falar com o Gemini agora. Tente de novo em instantes."
        pcm = await asyncio.to_thread(self._tts.synthesize, message)
        await self._send({"type": "tts", "state": "start"})
        await self._send({"type": "tts", "state": "sentence_start", "text": message})
        packets = self._encoder.encode(pcm)
        start = time.monotonic()
        for i, packet in enumerate(packets):
            delay = start + (i - _LEAD_FRAMES) * _FRAME_S - time.monotonic()
            if delay > 0:
                await asyncio.sleep(delay)
            if self._ws.closed:
                return
            await self._ws.send_bytes(packet)
        await asyncio.sleep(max(0.0, start + len(packets) * _FRAME_S - time.monotonic()))
        await self._send({"type": "tts", "state": "stop"})

    async def _send(self, payload: dict[str, Any]) -> None:
        if self._ws.closed:
            return
        payload.setdefault("session_id", self._session_id)
        await self._ws.send_str(json.dumps(payload, ensure_ascii=False))
