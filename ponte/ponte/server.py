"""Servidor HTTP e WebSocket que substitui o servidor oficial do XiaoZhi."""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import time
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from aiohttp import web

from . import __version__
from .config import Config, normalize_mac
from .images import IMAGE_PATH, IMAGES
from .modes import Mode

log = logging.getLogger(__name__)


def _timezone_offset_min(timezone: str) -> int:
    """Minutos a leste de UTC agora, no fuso configurado. A placa usa isso no relógio dela."""
    offset = datetime.now(ZoneInfo(timezone)).utcoffset()
    return int(offset.total_seconds() // 60) if offset is not None else 0

CONFIG_KEY = web.AppKey("config", Config)
MODE_KEY = web.AppKey("mode", Mode)
SESSIONS_KEY = web.AppKey("sessions", dict[str, web.WebSocketResponse])


async def ota(request: web.Request) -> web.Response:
    """Diz à placa onde fica o WebSocket. Não oferece atualização de firmware nem pede ativação."""
    cfg = request.app[CONFIG_KEY]
    device = request.headers.get("Device-Id", "")
    if not cfg.device_allowed(device):
        log.warning(
            "Configuração recusada para a placa %.40r: ela não está em PLACAS_PERMITIDAS.", device or "sem Device-Id"
        )
        return web.json_response({"error": "Placa não autorizada."}, status=403)
    body: Any = None
    if request.can_read_body:
        try:
            body = await request.json()
        except ValueError:
            body = None
    application = body.get("application") if isinstance(body, dict) else None
    running = str(application.get("version", "")) if isinstance(application, dict) else ""
    if not running:
        # User-Agent: placa/versão
        running = request.headers.get("User-Agent", "").rpartition("/")[2]
    log.info("Configuração pedida por %.40s (firmware %.20s)", device or "?", running or "?")
    return web.json_response(
        {
            "websocket": {"url": cfg.websocket_url, "token": cfg.device_token(device)},
            "server_time": {
                "timestamp": int(time.time() * 1000),
                "timezone_offset": _timezone_offset_min(cfg.timezone),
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


async def image(request: web.Request) -> web.Response:
    """Cartão temporário para a tela da placa. O endereço é aleatório e expira em minutos."""
    png = IMAGES.get(request.match_info["token"])
    if png is None:
        raise web.HTTPNotFound()
    return web.Response(body=png, content_type="image/png")


async def activate(_: web.Request) -> web.Response:
    return web.json_response({"message": "Device activated"})


async def websocket(request: web.Request) -> web.WebSocketResponse:
    cfg = request.app[CONFIG_KEY]
    device_id = request.headers.get("Device-Id", "")
    if not cfg.device_allowed(device_id) or not cfg.token_valid(device_id, request.headers.get("Authorization", "")):
        # Device-Id vem do cliente: truncado, para ninguém encher o log com ele.
        log.warning(
            "Conexão recusada de %s (placa %.40r): token inválido ou placa fora de PLACAS_PERMITIDAS. "
            "Se for uma placa sua, configure de novo a URL de OTA nela.",
            request.remote,
            device_id or "sem Device-Id",
        )
        raise web.HTTPUnauthorized(text="Placa não autorizada.\n")
    if "Origin" in request.headers:
        # Placas não mandam Origin. Uma página aberta num navegador da rede manda.
        raise web.HTTPForbidden(text="Conexões de navegador não são aceitas.\n")
    sessions = request.app[SESSIONS_KEY]
    device = normalize_mac(device_id) if device_id else (request.remote or "?")
    if device not in sessions and len(sessions) >= cfg.max_sessions:
        log.warning("Conexão de %s recusada: limite de %d conversas simultâneas atingido.", device, cfg.max_sessions)
        raise web.HTTPServiceUnavailable(text="Limite de conversas simultâneas atingido.\n")
    ws = web.WebSocketResponse(max_msg_size=1 << 20, heartbeat=30)
    await ws.prepare(request)
    previous = sessions.get(device)
    if previous is not None:
        # Uma conversa por placa: a conexão nova substitui a antiga.
        await previous.close()
    sessions[device] = ws
    try:
        async with asyncio.timeout(cfg.max_session_s):
            await request.app[MODE_KEY].handle(ws, device, _client_ip(request))
    except TimeoutError:
        log.info("[%s] conversa encerrada: duração máxima de %d s atingida.", device, cfg.max_session_s)
    finally:
        if sessions.get(device) is ws:
            del sessions[device]
        if not ws.closed:
            await ws.close()
    return ws


def _client_ip(request: web.Request) -> str:
    """IP da placa. O X-Forwarded-For só vale quando quem conecta é um proxy local (o Caddy)."""
    remote = request.remote or ""
    if _is_public(remote):
        return remote  # conexão direta da internet: o cabeçalho poderia ser forjado
    # Do último proxy para o primeiro, o primeiro endereço público é o da placa.
    for hop in reversed(request.headers.get("X-Forwarded-For", "").split(",")):
        if _is_public(hop.strip()):
            return hop.strip()
    return remote


def _is_public(address: str) -> bool:
    try:
        return ipaddress.ip_address(address).is_global
    except ValueError:
        return False


def build_app(cfg: Config, mode: Mode) -> web.Application:
    app = web.Application()
    app[CONFIG_KEY] = cfg
    app[MODE_KEY] = mode
    app[SESSIONS_KEY] = {}
    app.router.add_post(cfg.ota_path, ota)
    app.router.add_get(cfg.ota_path, ota_health)
    app.router.add_post(f"{cfg.ota_path}activate", activate)
    app.router.add_get("/xiaozhi/v1/", websocket)
    app.router.add_get("/saude", health)
    app.router.add_get(IMAGE_PATH + "{token}.png", image)
    return app
