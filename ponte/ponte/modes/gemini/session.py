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
from collections.abc import Coroutine
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
from aiohttp import WSMsgType, web
from google import genai
from google.genai import types

from ...assistant.calendar import Calendar
from ...assistant.emotions import emotion_for
from ...assistant.memory import Memory
from ...assistant.persona import build_prompt
from ...assistant.search import Search
from ...assistant import cards
from ...assistant.tools import END_CONVERSATION, OPEN_GAME, TURN_OFF, Render, Tools
from ...audio import FRAME_MS, IN_RATE, OUT_FRAME_SAMPLES, OUT_RATE, OpusDecoder, OpusEncoder
from ...config import Config
from ...device import PREVIEW_IMAGE, THEME, DeviceTools
from ...images import IMAGE_PATH, IMAGES
from ...voices import TextToSpeech

log = logging.getLogger(__name__)

# Quantos quadros de áudio a ponte manda adiantados em relação ao tempo real.
_LEAD_FRAMES = 6
_FRAME_S = FRAME_MS / 1000
_MIN_IDLE_S = 3  # abaixo disso a pessoa não teria tempo de responder a uma pergunta
_ANSWER_WAIT_S = 45  # espera máxima por uma resposta do Gemini que está demorando
_FRAME_BYTES = OUT_FRAME_SAMPLES * 2
_SENTENCE_END = re.compile(r"[.!?…]\s*$")
# Despedidas em português. Complementa a ferramenta encerrar_conversa, que o modelo nem sempre chama.
_FAREWELL = re.compile(
    r"\b(tchau|ciao|até mais|até logo|até amanhã|até depois|até a próxima|falou|fui|pode parar|para de ouvir|"
    r"encerrar a conversa|pode desligar)\b",
    re.IGNORECASE,
)

# Quando o Google recusa a busca por cota, as próximas conversas ficam sem busca por este tempo,
# para não atrasar cada conexão com uma tentativa que vai falhar.
_SEARCH_RETRY_S = 3600
# Na primeira conversa de uma placa, a ponte espera a lista de ferramentas dela por até este tempo
# antes de abrir a sessão. O áudio que chega enquanto isso é guardado, até o limite abaixo (15 s).
_TOOLS_WAIT_S = 4.0
_MAX_EARLY_PACKETS = 250
# Tempo do cartão nativo na tela. Pausa enquanto o dedo está na tela (agenda rolando).
_NATIVE_CARD_MS = 14000
# Telas que cada versão do firmware Boxia desenha. A placa informa a versão no hello; uma tela que
# ela ainda não tem vai como imagem, como no firmware oficial.
_NATIVE_V1 = frozenset({"clock", "weather", "agenda", "level", "score"})
_NATIVE_V2 = _NATIVE_V1 | {"value", "list", "text", "timer"}
_search_blocked_until = 0.0

# Firmware oficial: modo de tema escolhido por voz em cada placa. Fica só em memória; ao reiniciar
# a ponte, volta a valer o padrão (TEMA). No firmware Boxia a escolha fica guardada na placa.
_THEME_MODES: dict[str, str] = {}


def _remember_theme_mode(device: str, mode: str) -> None:
    _THEME_MODES.pop(device, None)
    while len(_THEME_MODES) >= 64:
        del _THEME_MODES[next(iter(_THEME_MODES))]
    _THEME_MODES[device] = mode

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

def live_config(
    cfg: Config,
    resume_handle: str | None,
    assistant_tools: Tools,
    search: bool | None = None,
    memory: list[tuple[str, str]] | None = None,
) -> types.LiveConnectConfig:
    use_search = cfg.gemini_search if search is None else search
    declarations = [types.FunctionDeclaration.model_validate(d) for d in assistant_tools.declarations()]
    tools: list[Any] = [types.Tool(function_declarations=declarations)]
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
            search=use_search or assistant_tools.has_search,
            search_tool=assistant_tools.has_search,
            device_tools=assistant_tools.has_device_tools,
            screen=assistant_tools.has_screen,
            calendar=assistant_tools.has_calendar,
            alarms=assistant_tools.has_alarms,
            power=assistant_tools.has_power_saving,
            clock_style=assistant_tools.has_clock_style,
            silent=assistant_tools.has_silent,
            game=assistant_tools.has_game,
            memory=memory,
            owner=cfg.owner_name,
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


def _summary(name: str, result: dict[str, Any]) -> str:
    """Resumo do resultado para o log. A agenda é privada: só a contagem, nunca os títulos."""
    if "erro" in result:
        return f"erro: {result['erro']}"
    if name == "agenda":
        events = result.get("compromissos", [])
        count = len(events)
        with_people = sum(1 for e in events if e.get("participantes"))
        plural = "compromisso" if count == 1 else "compromissos"
        return f"{result.get('periodo')}: {count} {plural}, {with_people} com participantes"
    if name == "cotacao":
        return str(result.get("convertido") or result.get("cotacao"))
    if name == "pesquisar_na_internet":
        return f"resposta com {len(str(result.get('resposta', '')))} caracteres"
    if name == "listar_alarmes":
        return f"{len(result.get('alarmes', []))} alarme(s)"  # os lembretes são pessoais: só a contagem
    if name == "previsao_do_tempo":
        now = result.get("agora", {})
        return f"{result.get('cidade', '')}: {now.get('temperatura_c')}°, {now.get('tempo')}"
    text = str(result)
    return text if len(text) <= 160 else text[:157] + "..."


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
        calendar: Calendar | None = None,
        memory: Memory | None = None,
        searcher: Search | None = None,
    ) -> None:
        self._ws = ws
        self._cfg = cfg
        self._client = client
        self._tts = tts
        self._device = device
        self._session_id = str(uuid.uuid4())
        self._client_ip = client_ip
        self._calendar = calendar
        self._memory = memory
        self._searcher = searcher
        self._theme_synced = False
        self._board: DeviceTools | None = None  # ferramentas da placa (MCP), se ela anunciar
        self._background: set[asyncio.Task[None]] = set()
        self._native_cards = False
        self._native_views: frozenset[str] = frozenset()
        self._tool_pending = False  # ferramenta chamada, resposta falada ainda por vir
        self._tools = Tools(cfg.timezone, cfg.default_city, client_ip, calendar=calendar, search=searcher)
        self._decoder = OpusDecoder()
        self._encoder = OpusEncoder()

        self._live: Any = None  # sessão do Gemini Live (AsyncSession)
        self._stack: contextlib.AsyncExitStack | None = None
        self._receiver: asyncio.Task[None] | None = None
        self._connect_lock = asyncio.Lock()
        self._resume_handle: str | None = None
        # Desligada sozinha se o Google recusar a busca por cota.
        # Com a pesquisa por ferramenta (Claude), a busca do próprio Gemini fica de fora: as duas
        # juntas confundem o modelo, e na camada grátis o Google recusa a dele.
        self._search = cfg.gemini_search and searcher is None and time.monotonic() >= _search_blocked_until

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
        self._hold_open = False  # o robô vai fazer uma pergunta: a próxima resposta não encerra a conversa
        # Áudio que chegou enquanto a placa ainda informava as ferramentas. None: nada sendo guardado.
        self._early: list[bytes] | None = None
        self._early_stop = False  # a pessoa soltou o botão (modo manual) antes de a sessão abrir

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
            for task in (watchdog, self._player, *self._background):
                task.cancel()
            if self._board is not None:
                self._board.close()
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
            features = msg.get("features") or {}
            # Firmware Boxia: a placa desenha os cartões em tela cheia, com toque e rolagem.
            self._native_cards = bool(features.get("boxia_ui"))
            version = features.get("boxia_ui_version")
            newer = isinstance(version, (int, float)) and not isinstance(version, bool) and version >= 2
            self._native_views = (_NATIVE_V2 if newer else _NATIVE_V1) if self._native_cards else frozenset()
            if features.get("mcp") and self._board is None:
                self._board = DeviceTools(self._send, self._device)
                self._spawn(self._board.start())
        elif kind == "mcp":
            if self._board is not None and isinstance(msg.get("payload"), dict):
                self._board.on_message(msg["payload"])
        elif kind == "listen":
            state = msg.get("state")
            if state == "start":
                log.info("[%s] ouvindo (modo %s)", self._device, msg.get("mode"))
                self._listening = True
                self._last_activity = time.monotonic()
                await self._start_listening()
            elif state == "stop":
                # Modo manual: a pessoa soltou o botão. Avisa o Gemini que a fala terminou.
                self._listening = False
                if self._early is not None:
                    self._early_stop = True
                elif self._live is not None:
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
        if self._early is not None:
            if len(self._early) < _MAX_EARLY_PACKETS:
                self._early.append(packet)
            return
        live = await self._connected()
        if live is not None:
            await self._forward(live, packet)

    async def _forward(self, live: Any, packet: bytes) -> None:
        pcm = self._decoder.decode(packet)
        try:
            await live.send_realtime_input(audio=types.Blob(data=pcm, mime_type=f"audio/pcm;rate={IN_RATE}"))
        except Exception as exc:  # noqa: BLE001 (conexão caiu: reconecta no próximo pacote)
            log.warning("[%s] falha ao enviar áudio ao Gemini: %s", self._device, exc)
            await self._disconnect()

    # Conexão com o Gemini

    async def _start_listening(self) -> None:
        """Abre a sessão do Gemini para a conversa que começou.

        Na primeira conversa de uma placa, a lista de ferramentas dela ainda está a caminho, por este
        mesmo WebSocket. Esperar aqui pararia a leitura da conexão, a lista não chegaria a tempo e o
        modelo ficaria sem os alarmes e os outros recursos do firmware Boxia. Por isso a espera roda
        em segundo plano, e o áudio que chegar enquanto isso é guardado e enviado depois, em ordem.
        """
        if self._early is not None:
            return
        board = self._board
        if self._live is None and board is not None and board.waiting:
            self._early, self._early_stop = [], False
            self._spawn(self._connect_after_tools(board))
            return
        await self._connected()

    async def _connect_after_tools(self, board: DeviceTools) -> None:
        early = self._early
        assert early is not None
        try:
            await board.ready(_TOOLS_WAIT_S)
            live = await self._connected()
            while early:  # o que chegar durante o envio entra no fim da mesma fila
                packet = early.pop(0)
                if live is not None and self._live is live:
                    await self._forward(live, packet)
            if self._early_stop and self._live is not None:
                with contextlib.suppress(Exception):
                    await self._live.send_realtime_input(audio_stream_end=True)
        finally:
            self._early = None

    async def _connected(self) -> Any:
        if self._live is not None:
            return self._live
        async with self._connect_lock:
            if self._live is not None:
                return self._live
            board = self._board
            # Só promete cartões a quem pode mostrá-los: firmware Boxia, tela colorida com imagem,
            # ou placa cuja lista ainda não chegou (nesse caso a tela é conferida na hora de mostrar).
            can_show = self._native_cards or (board is not None and (not board.known or board.can_show_images))
            self._tools = Tools(
                self._cfg.timezone,
                self._cfg.default_city,
                self._client_ip,
                board,
                self._calendar,
                self._show_card if can_show else None,
                self._set_theme_mode,
                self._searcher,
            )
            if not self._theme_synced:
                self._theme_synced = True
                self._spawn(self._sync_theme())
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
            recent = self._memory.recent(self._device) if self._memory is not None else None
            config = live_config(self._cfg, self._resume_handle, self._tools, search=search, memory=recent)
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
            elif not self._speaking:
                # Turno sem fala: em geral o que precedeu uma chamada de ferramenta. A resposta
                # falada vem num turno seguinte; marcar o fim agora cortaria essa resposta.
                if self._end_after_turn:
                    await self._end_conversation()
                elif not self._tool_pending:
                    # O modelo ficou em silêncio (ruído, fala de fundo): o texto não vale para depois.
                    self._user_text = ""
            else:
                self._turn_done = True
                self._audio_ready.set()

    async def _on_tool_call(self, calls: list[types.FunctionCall]) -> None:
        await self._send({"type": "llm", "emotion": "thinking"})
        self._tool_pending = True
        responses = []
        for call in calls:
            name = call.name or ""
            if name == END_CONVERSATION:
                self._end_after_turn = True
                log.info("[%s] a pessoa se despediu: a conversa será encerrada após a resposta.", self._device)
                responses.append(types.FunctionResponse(id=call.id, name=name, response={"ok": True}))
                continue
            result = await self._tools.call(name, dict(call.args or {}))
            log.info("[%s] ferramenta %s(%s) -> %s", self._device, name, call.args or "", _summary(name, result))
            if name == OPEN_GAME and result.get("ok") is True:
                self._end_after_turn = True  # o jogo abre quando a conversa terminar
            if name == TURN_OFF:
                if result.get("ok") is True:
                    self._end_after_turn = True  # a placa desliga quando a despedida terminar
                else:
                    # O robô vai avisar dos alarmes e perguntar: um "pode desligar" na fala da pessoa
                    # não pode encerrar a conversa antes da resposta dela.
                    self._hold_open = True
            responses.append(types.FunctionResponse(id=call.id, name=name, response=result))
        self._last_activity = time.monotonic()
        live = self._live
        if live is not None:
            await live.send_tool_response(function_responses=responses)

    async def _on_model_audio(self, pcm: bytes) -> None:
        if not self._speaking:
            self._speaking = True
            self._tool_pending = False
            self._turn_done = False
            self._listening = False
            user = self._user_text.strip()
            if user:  # a resposta que vem depois de uma ferramenta não tem fala nova da pessoa
                log.info("[%s] você: %r", self._device, user)
            if _FAREWELL.search(user) and not self._end_after_turn and not self._hold_open:
                self._end_after_turn = True
                log.info("[%s] despedida reconhecida na fala: a conversa será encerrada após a resposta.", self._device)
            self._hold_open = False
            if user:
                await self._send({"type": "stt", "text": user})
            await self._send({"type": "llm", "emotion": emotion_for(user) or "neutral"})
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
        if self._memory is not None:
            self._memory.add(self._device, self._user_text, self._bot_text)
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

    def _silence_limit(self) -> float:
        """Segundos de silêncio tolerados agora.

        Depois que o robô termina de falar, bastam alguns segundos sem resposta para parar de ouvir.
        Enquanto a pessoa já falou e a resposta (ou uma ferramenta) ainda está a caminho, a espera é
        maior: encerrar ali cortaria uma resposta que só está demorando.
        """
        limit = max(_MIN_IDLE_S, self._cfg.gemini_idle_s)
        if self._tool_pending or self._user_text.strip():
            return max(limit, _ANSWER_WAIT_S)
        return limit

    async def _idle_watchdog(self) -> None:
        """Para de ouvir depois de alguns segundos de silêncio, como numa conversa que acabou."""
        while True:
            await asyncio.sleep(1)
            if self._speaking:
                continue
            silence = time.monotonic() - self._last_activity
            if silence > self._silence_limit():
                log.info("[%s] %d s de silêncio: conversa encerrada.", self._device, silence)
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

    async def _sync_theme(self) -> None:
        """No começo da conversa, deixa a placa pronta para o tema automático.

        Firmware Boxia: a placa guarda o modo escolhido e os horários do sol, e troca sozinha mesmo
        sem conversa. A ponte só atualiza os horários e informa o padrão (TEMA), que vale enquanto
        ninguém escolheu um tema por voz.
        Firmware oficial: a ponte só alcança a placa durante uma conversa, então acerta o tema aqui.
        """
        if self._native_cards:
            data: dict[str, Any] = {"theme_auto_default": self._cfg.theme_auto}
            times = await self._tools.sun_times()
            if times is not None:
                data["sunrise"], data["sunset"] = times
            await self._send({"type": "boxia", "view": "config", "data": data})
            return
        mode = _THEME_MODES.get(self._device, "automatico" if self._cfg.theme_auto else "")
        if mode == "automatico":
            await self._follow_sun()

    async def _set_theme_mode(self, mode: str) -> None:
        """Aplica a escolha da pessoa: claro, escuro ou automatico. A escolha sai do automático."""
        if mode == "automatico":
            if self._native_cards:
                data: dict[str, Any] = {"theme_auto": True}
                times = await self._tools.sun_times()
                if times is not None:
                    data["sunrise"], data["sunset"] = times
                await self._send({"type": "boxia", "view": "config", "data": data})
            else:
                _remember_theme_mode(self._device, mode)
                await self._follow_sun()
            return
        theme = "dark" if mode == "escuro" else "light"
        if self._native_cards:
            await self._send({"type": "boxia", "view": "config", "data": {"theme_auto": False}})
        else:
            _remember_theme_mode(self._device, mode)
        if self._board is not None:
            await self._board.call(THEME, {"theme": theme})
            self._board.remember_theme(theme)

    async def _follow_sun(self) -> None:
        """Firmware oficial: escuro do pôr ao nascer do sol, conferido agora."""
        board = self._board
        if board is None:
            return
        await board.ready(timeout=6.0)
        sunrise, sunset = await self._tools.sun_times() or (6 * 60, 18 * 60)
        now = datetime.now(ZoneInfo(self._cfg.timezone))
        minute = now.hour * 60 + now.minute
        wanted = "dark" if minute < sunrise or minute >= sunset else "light"
        if board.known and board.has(THEME) and board.theme != wanted:
            await board.call(THEME, {"theme": wanted})
            board.remember_theme(wanted)

    async def _show_card(self, native: dict[str, Any], render: Render | None) -> None:
        """Mostra o cartão: nativo no firmware Boxia, ou como imagem no firmware oficial."""
        if native.get("view") in self._native_views:
            await self._send({"type": "boxia", "duration_ms": _NATIVE_CARD_MS, **native})
            return
        if self._board is None or render is None:
            return  # cartão que só existe no firmware Boxia, ou numa versão mais nova dele
        board = self._board
        # Na primeira conversa a lista da placa pode ainda estar chegando.
        await board.ready(timeout=6.0)
        if not board.can_show_images:
            return
        width = cards.card_width(int(board.screen.get("width") or 240))
        png = await asyncio.to_thread(render, width, board.theme)
        url = f"{self._cfg.public_url}{IMAGE_PATH}{IMAGES.put(png)}.png"
        await board.call(PREVIEW_IMAGE, {"url": url})

        async def keep_visible() -> None:
            # O firmware esconde a imagem em 5 s. Enquanto o robô fala sobre ela, mostra de novo.
            for _ in range(5):
                await asyncio.sleep(4.5)
                if not self._speaking or self._ws.closed:
                    return
                await board.call(PREVIEW_IMAGE, {"url": url})

        self._spawn(keep_visible())

    def _spawn(self, coro: Coroutine[Any, Any, None]) -> None:
        """Tarefa em segundo plano com referência guardada, cancelada quando a conversa termina."""
        task = asyncio.create_task(coro)
        self._background.add(task)
        task.add_done_callback(self._background.discard)

    async def _send(self, payload: dict[str, Any]) -> None:
        if self._ws.closed:
            return
        payload.setdefault("session_id", self._session_id)
        await self._ws.send_str(json.dumps(payload, ensure_ascii=False))
