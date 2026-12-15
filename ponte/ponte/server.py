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
from .ambient import Ambient
from .photo import MAX_SIDE, MIN_SIDE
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
AMBIENT_KEY = web.AppKey("ambient", Ambient)
AMBIENT_PATH = "/boxia/v1/ambient"
PHOTO_PATH = "/boxia/v1/photo"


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


def _board(request: web.Request) -> str:
    """Confere se o pedido vem de uma placa autorizada, como no WebSocket, e devolve quem ela é."""
    cfg = request.app[CONFIG_KEY]
    device_id = request.headers.get("Device-Id", "")
    if not cfg.device_allowed(device_id) or not cfg.token_valid(device_id, request.headers.get("Authorization", "")):
        raise web.HTTPUnauthorized(text="Placa não autorizada.\n")
    if "Origin" in request.headers:
        raise web.HTTPForbidden(text="Conexões de navegador não são aceitas.\n")
    return normalize_mac(device_id) if device_id else (request.remote or "?")


async def ambient(request: web.Request) -> web.Response:
    """Compromissos e clima para a tela de repouso."""
    device = _board(request)
    return web.json_response(await request.app[AMBIENT_KEY].data(device, _client_ip(request)))


async def photo(request: web.Request) -> web.Response:
    """Foto de fundo do relógio de repouso, já no tamanho da tela da placa (?w=240&h=240), em RGB565. `n`: 1 ou 2."""
    _board(request)
    try:
        width, height = int(request.query.get("w", "")), int(request.query.get("h", ""))
    except ValueError:
        raise web.HTTPBadRequest(text="Informe a largura e a altura da tela em w e h.\n") from None
    if not (MIN_SIDE <= width <= MAX_SIDE and MIN_SIDE <= height <= MAX_SIDE):
        raise web.HTTPBadRequest(text=f"A largura e a altura vão de {MIN_SIDE} a {MAX_SIDE} pixels.\n")
    photos = request.app[AMBIENT_KEY].photos
    number = request.query.get("n", "1")
    if number not in {str(i + 1) for i in range(len(photos))}:
        raise web.HTTPBadRequest(text=f"O número da foto vai de 1 a {len(photos)}.\n")
    pixels = await photos[int(number) - 1].pixels(width, height)
    if pixels is None:
        raise web.HTTPNotFound(text="Não há foto de fundo.\n")
    return web.Response(body=pixels, content_type="application/octet-stream")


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


def build_app(cfg: Config, mode: Mode, ambient_data: Ambient | None = None) -> web.Application:
    app = web.Application()
    app[CONFIG_KEY] = cfg
    app[MODE_KEY] = mode
    app[AMBIENT_KEY] = ambient_data or Ambient(cfg, None)
    app[SESSIONS_KEY] = {}
    app.router.add_post(cfg.ota_path, ota)
    app.router.add_get(cfg.ota_path, ota_health)
    app.router.add_post(f"{cfg.ota_path}activate", activate)
    app.router.add_get("/xiaozhi/v1/", websocket)
    app.router.add_get(AMBIENT_PATH, ambient)
    app.router.add_get(PHOTO_PATH, photo)
    app.router.add_get("/saude", health)
    app.router.add_get(IMAGE_PATH + "{token}.png", image)
    return app
