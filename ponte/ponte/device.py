"""Ferramentas da própria placa, pelo MCP que o firmware XiaoZhi expõe no WebSocket.

A ponte é o cliente: pergunta quais ferramentas a placa tem (volume, brilho, tema, imagem na
tela...) e as chama quando o assistente precisa. Cada placa anuncia as suas, então a mesma ponte
serve para a Spotpear com tela colorida e para a placa da protoboard com OLED.

Formato (docs/mcp-protocol.md do firmware):
    {"session_id": "...", "type": "mcp", "payload": {"jsonrpc": "2.0", "method": "...", "params": {...}, "id": 1}}
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from typing import Any

log = logging.getLogger(__name__)

Send = Callable[[dict[str, Any]], Awaitable[None]]

VOLUME = "self.audio_speaker.set_volume"
BRIGHTNESS = "self.screen.set_brightness"
THEME = "self.screen.set_theme"
STATUS = "self.get_device_status"
SCREEN_INFO = "self.screen.get_info"
PREVIEW_IMAGE = "self.screen.preview_image"
# Ferramentas do firmware Boxia: alarmes e lembretes guardados na própria placa.
ALARM_ADD = "self.boxia.alarm.add"
ALARM_LIST = "self.boxia.alarm.list"
ALARM_CANCEL = "self.boxia.alarm.cancel"
# Economia de bateria do firmware Boxia: quando a tela escurece e quando a placa desliga sozinha.
POWER_SAVING = "self.boxia.power.saving"
POWER_OFF = "self.boxia.power.off"
# Aparência do relógio de repouso do firmware Boxia: mostrador e fundo.
CLOCK_STYLE = "self.boxia.clock.style"
SILENT = "self.boxia.silent"
GAME = "self.boxia.game.start"

# Ferramentas padrão do firmware XiaoZhi, assumidas enquanto a placa ainda não respondeu à lista.
# Chamar uma que a placa não tenha só devolve erro, e o modelo explica à pessoa.
ASSUMED = frozenset({VOLUME, BRIGHTNESS, THEME, STATUS})

# Ferramentas e tela de cada placa, memorizadas pelo Device-Id (MAC) entre as conversas.
# A placa demora alguns segundos para responder à lista; com a memória, a conversa não espera.
_KNOWN: dict[str, tuple[frozenset[str], dict[str, Any]]] = {}
_MAX_KNOWN = 64
_MAX_PAGES = 10
_MAX_TOOLS = 100


class DeviceTools:
    """Cliente MCP de uma placa conectada."""

    def __init__(self, send: Send, device: str) -> None:
        self._send = send
        self._device = device
        self._next_id = 1
        self._pending: dict[int, asyncio.Future[Any]] = {}
        self.tools: set[str] = set()
        self.screen: dict[str, Any] = {}
        self._ready = asyncio.Event()
        known = _KNOWN.get(device)
        if known is not None:
            self.tools, self.screen = set(known[0]), dict(known[1])
            self._ready.set()

    @property
    def can_show_images(self) -> bool:
        """Tela colorida com suporte a imagem. OLED monocromático não recebe cartões."""
        return PREVIEW_IMAGE in self.tools and not self.screen.get("monochrome", False)

    @property
    def waiting(self) -> bool:
        """A placa ainda não respondeu à lista de ferramentas, nem o prazo dela venceu."""
        return not self._ready.is_set()

    @property
    def known(self) -> bool:
        """A lista de ferramentas já foi recebida (nesta conversa ou numa anterior)."""
        return self._ready.is_set() and bool(self.tools)

    @property
    def theme(self) -> str:
        return str(self.screen.get("theme") or "light")

    def remember_theme(self, theme: str) -> None:
        """Atualiza o tema guardado depois que o assistente o troca."""
        self.screen["theme"] = theme
        if self._device in _KNOWN:
            tools, screen = _KNOWN[self._device]
            _KNOWN[self._device] = (tools, {**screen, "theme": theme})

    def has(self, tool: str) -> bool:
        if self.known:
            return tool in self.tools
        return tool in ASSUMED

    async def start(self) -> None:
        """Inicializa o MCP e lê a lista de ferramentas. Chamado quando a placa manda o hello."""
        try:
            await self._request("initialize", {"capabilities": {}})
            tools: set[str] = set()
            screen: dict[str, Any] = dict(self.screen)
            cursor = ""
            for _ in range(_MAX_PAGES):  # a lista vem da placa: páginas e nomes têm limite
                result = await self._request("tools/list", {"cursor": cursor, "withUserTools": True})
                for tool in result.get("tools", [])[:_MAX_TOOLS]:
                    if isinstance(tool, dict) and len(tools) < _MAX_TOOLS:
                        tools.add(str(tool.get("name"))[:80])
                cursor = str(result.get("nextCursor") or "")
                if not cursor:
                    break
            if SCREEN_INFO in tools:
                info = await self.call(SCREEN_INFO)
                if isinstance(info, dict):
                    screen.update(info)
            if STATUS in tools:
                # O tema (claro ou escuro) define as cores dos cartões.
                status = await self.call(STATUS)
                if isinstance(status, dict) and isinstance(status.get("screen"), dict):
                    screen["theme"] = status["screen"].get("theme", "light")
            self.tools, self.screen = tools, screen
            _KNOWN.pop(self._device, None)
            while len(_KNOWN) >= _MAX_KNOWN:
                del _KNOWN[next(iter(_KNOWN))]  # descarta a placa vista há mais tempo
            _KNOWN[self._device] = (frozenset(tools), dict(screen))
            log.info("[%s] placa com %d ferramentas; tela: %.120s", self._device, len(tools), screen or "sem informação")
        except Exception as exc:  # noqa: BLE001 (placa sem MCP continua funcionando, só sem ferramentas)
            cause = f"{type(exc).__name__}: {exc}".rstrip(": ")
            log.warning(
                "[%s] Não foi possível ler as ferramentas da placa (%s). Valem as ferramentas padrão do firmware.",
                self._device,
                cause,
            )
        finally:
            self._ready.set()

    async def ready(self, timeout: float = 1.0) -> None:
        """Espera um pouco pela lista de ferramentas. Se ela demorar, valem as ferramentas padrão."""
        try:
            await asyncio.wait_for(self._ready.wait(), timeout)
        except TimeoutError:
            log.info("[%s] lista de ferramentas ainda não chegou; usando as padrão do firmware.", self._device)

    async def call(self, name: str, arguments: dict[str, Any] | None = None, timeout: float = 8.0) -> Any:
        """Chama uma ferramenta da placa e devolve o resultado já decodificado."""
        result = await self._request("tools/call", {"name": name, "arguments": arguments or {}}, timeout)
        # O firmware embrulha o retorno em {"content": [{"type": "text", "text": "..."}], "isError": bool}.
        if isinstance(result, dict) and "content" in result:
            if result.get("isError"):
                raise RuntimeError(_text(result) or f"A placa recusou {name}.")
            text = _text(result)
            try:
                return json.loads(text)
            except (TypeError, ValueError):
                return text
        return result

    def on_message(self, payload: dict[str, Any]) -> None:
        """Resposta da placa a um pedido da ponte."""
        request_id = payload.get("id")
        if not isinstance(request_id, int) or isinstance(request_id, bool):
            return  # notificações e respostas malformadas da placa são ignoradas
        future = self._pending.pop(request_id, None)
        if future is None or future.done():
            return
        if "error" in payload:
            error = payload["error"]
            message = error.get("message", error) if isinstance(error, dict) else error
            future.set_exception(RuntimeError(str(message)))
        else:
            future.set_result(payload.get("result"))

    def close(self) -> None:
        for future in self._pending.values():
            if not future.done():
                future.cancel()
        self._pending.clear()

    async def _request(self, method: str, params: dict[str, Any], timeout: float = 5.0) -> Any:
        request_id = self._next_id
        self._next_id += 1
        future: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        self._pending[request_id] = future
        await self._send(
            {"type": "mcp", "payload": {"jsonrpc": "2.0", "method": method, "params": params, "id": request_id}}
        )
        try:
            return await asyncio.wait_for(future, timeout)
        finally:
            self._pending.pop(request_id, None)


def _text(result: dict[str, Any]) -> str:
    return "".join(str(c.get("text", "")) for c in result.get("content", []) if isinstance(c, dict))
