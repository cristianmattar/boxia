"""Servidor HTTP e WebSocket que substitui o servidor oficial do XiaoZhi."""

from __future__ import annotations

import logging
import time
from typing import Any

from aiohttp import web

from . import __version__
from .config import Config
from .modes import Mode

log = logging.getLogger(__name__)

# Fuso de Brasília, em minutos a leste de UTC.
_TIMEZONE_OFFSET_MIN = -180

CONFIG_KEY = web.AppKey("config", Config)
MODE_KEY = web.AppKey("mode", Mode)


async def ota(request: web.Request) -> web.Response:
    """Diz à placa onde fica o WebSocket. Não oferece atualização de firmware nem pede ativação."""
    cfg = request.app[CONFIG_KEY]
    device = request.headers.get("Device-Id", "")
    if not cfg.device_allowed(device):
        log.warning(
            "Configuração recusada para a placa %s: ela não está em PLACAS_PERMITIDAS.", device or "sem Device-Id"
        )
        return web.json_response({"error": "Placa não autorizada."}, status=403)
    body: dict[str, Any] = {}
    if request.can_read_body:
        try:
            body = await request.json()
        except ValueError:
            body = {}
    running = str(body.get("application", {}).get("version", ""))
    if not running:
        # User-Agent: placa/versão
        running = request.headers.get("User-Agent", "").rpartition("/")[2]
    log.info("Configuração pedida por %s (firmware %s)", device or "?", running or "?")
    return web.json_response(
        {
            "websocket": {"url": cfg.websocket_url, "token": cfg.device_token(device)},
            "server_time": {
                "timestamp": int(time.time() * 1000),
                "timezone_offset": _TIMEZONE_OFFSET_MIN,
            },
            # Versão igual à que está rodando e URL vazia: sem atualização.
            "firmware": {"version": running, "url": ""},
        }
    )


async def ota_health(_: web.Request) -> web.Response:
    return web.Response(text=f"Ponte {__version__} no ar.\n")


async def health(_: web.Request) -> web.Response:
    """Usado pelo Docker para saber se a ponte está no ar. Não revela nada da configuração."""
    return web.Response(text="ok\n")


async def activate(_: web.Request) -> web.Response:
    return web.json_response({"message": "Device activated"})


async def websocket(request: web.Request) -> web.WebSocketResponse:
    cfg = request.app[CONFIG_KEY]
    device_id = request.headers.get("Device-Id", "")
    if not cfg.device_allowed(device_id) or not cfg.token_valid(device_id, request.headers.get("Authorization", "")):
        log.warning(
            "Conexão recusada de %s (placa %s): token inválido ou placa fora de PLACAS_PERMITIDAS. "
            "Se for uma placa sua, configure de novo a URL de OTA nela.",
            request.remote,
            device_id or "sem Device-Id",
        )
        raise web.HTTPUnauthorized(text="Placa não autorizada.\n")
    ws = web.WebSocketResponse(max_msg_size=1 << 20, heartbeat=30)
    await ws.prepare(request)
    device = device_id or request.remote or "?"
    # Atrás do Caddy, o IP real da placa vem no X-Forwarded-For.
    client_ip = request.headers.get("X-Forwarded-For", "").split(",")[0].strip() or (request.remote or "")
    await request.app[MODE_KEY].handle(ws, device, client_ip)
    return ws


def build_app(cfg: Config, mode: Mode) -> web.Application:
    app = web.Application()
    app[CONFIG_KEY] = cfg
    app[MODE_KEY] = mode
    app.router.add_post(cfg.ota_path, ota)
    app.router.add_get(cfg.ota_path, ota_health)
    app.router.add_post(f"{cfg.ota_path}activate", activate)
    app.router.add_get("/xiaozhi/v1/", websocket)
    app.router.add_get("/saude", health)
    return app
