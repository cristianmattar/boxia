"""Dados para a tela de repouso da placa (firmware Boxia): próximos compromissos e clima.

A placa busca estes dados sozinha, de tempos em tempos, fora das conversas. Com eles o relógio de
repouso mostra o próximo compromisso e o clima, e a própria placa avisa antes de cada compromisso.
Como os horários ficam guardados nela, o aviso sai mesmo que a ponte fique fora do ar depois.

Formato da resposta:
    {"agenda": true, "events": [{"in": 1520, "time": "14:30", "title": "Reunião"}],
     "remind_s": 600, "weather": {"temp": 23, "desc": "Garoa fraca", "icon": "w_rain"},
     "photo": "18a3f0c2-1f4a0", "next_s": 600}

`in` são os segundos até o compromisso começar: a placa soma ao próprio relógio, sem depender de
fuso. `events` e `weather` só aparecem quando a consulta deu certo: sem a chave, a placa mantém o
que já tinha. `agenda` falso diz que não há agenda configurada. `photo` e `photo2` identificam as fotos de fundo
(veja photo.py) e só aparecem quando elas existem: a placa busca a imagem quando o valor muda.
"""

from __future__ import annotations

import ipaddress
import logging
import time
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from .assistant.calendar import Calendar
from .assistant.tools import Tools
from .assistant.views import screen_text
from .config import Config
from .photo import NAMES, Photo

log = logging.getLogger(__name__)

POLL_S = 600  # de quanto em quanto tempo a placa volta a buscar
_HORIZON_H = 24  # compromissos das próximas horas
_MAX_EVENTS = 4
_MAX_TITLE = 60
_WEATHER_S = 900  # o clima muda devagar: uma consulta a cada 15 minutos por local
_WEATHER_RETRY_S = 300
_MAX_PLACES = 32
_MAX_SEEN = 64


def _public(ip: str) -> str:
    try:
        return ip if ipaddress.ip_address(ip).is_global else ""
    except ValueError:
        return ""


class Ambient:
    def __init__(self, cfg: Config, calendar: Calendar | None) -> None:
        self._cfg = cfg
        self._calendar = calendar
        self.photos = tuple(Photo(cfg.photos_dir, name) for name in NAMES)
        # Clima por local: o IP público da placa (CIDADE_PADRAO=auto) ou "" para a cidade fixa.
        self._weather: dict[str, tuple[float, dict[str, Any] | None]] = {}
        self._seen: set[str] = set()

    async def data(self, device: str, client_ip: str) -> dict[str, Any]:
        if device not in self._seen and len(self._seen) < _MAX_SEEN:
            self._seen.add(device)
            log.info("[%s] a placa passou a buscar os dados da tela de repouso.", device)
        result: dict[str, Any] = {
            "agenda": self._calendar is not None,
            "remind_s": self._cfg.agenda_remind_min * 60,
            "next_s": POLL_S,
        }
        events = await self._events()
        if events is not None:
            result["events"] = events
        weather = await self._weather_now(client_ip)
        if weather is not None:
            result["weather"] = weather
        for key, photo in zip(("photo", "photo2"), self.photos, strict=True):
            if version := photo.version():
                result[key] = version
        return result

    async def _events(self) -> list[dict[str, Any]] | None:
        """Próximos compromissos, ou None se não há agenda ou ela não pôde ser lida agora."""
        if self._calendar is None:
            return None
        try:
            upcoming = await self._calendar.upcoming(_HORIZON_H, _MAX_EVENTS)
        except Exception as exc:  # noqa: BLE001 (a tela de repouso segue com o que a placa já tem)
            # Só o tipo do erro: o texto poderia trazer o endereço secreto da agenda.
            log.warning("Tela de repouso sem a agenda agora (%s).", type(exc).__name__)
            return None
        now = datetime.now(ZoneInfo(self._cfg.timezone))
        return [
            {
                "in": max(1, round((start - now).total_seconds())),
                "time": f"{start.hour:02d}:{start.minute:02d}",
                "title": screen_text(title, _MAX_TITLE),
            }
            for start, title in upcoming
        ]

    async def _weather_now(self, client_ip: str) -> dict[str, Any] | None:
        if not self._cfg.default_city:
            return None
        place = _public(client_ip) if self._cfg.default_city.lower() == "auto" else ""
        cached = self._weather.get(place)
        now = time.monotonic()
        if cached is not None and now < cached[0]:
            return cached[1]
        weather = await Tools(self._cfg.timezone, self._cfg.default_city, place).weather_now()
        if len(self._weather) >= _MAX_PLACES:
            self._weather.clear()
        # Uma falha também fica guardada, por menos tempo, para a ponte não insistir a cada placa.
        self._weather[place] = (now + (_WEATHER_S if weather is not None else _WEATHER_RETRY_S), weather)
        return weather
