"""Agenda do Google, só leitura, pelo endereço secreto no formato iCal.

No Google Agenda: Configurações > a agenda > "Endereço secreto no formato iCal". Esse endereço dá
acesso de leitura sem login, então é guardado no .env como uma senha (AGENDA_ICS). Dá para
informar várias agendas, separadas por vírgula.

Não usa OAuth: é simples e não expira. Em troca, o robô só lê; não cria nem altera eventos.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from datetime import date, datetime, timedelta
from typing import Any
from urllib.parse import unquote
from zoneinfo import ZoneInfo

import aiohttp
import icalendar
import recurring_ical_events

log = logging.getLogger(__name__)

_CACHE_S = 300
_RETRY_S = 60
_TIMEOUT = aiohttp.ClientTimeout(total=10)
_WEEKDAYS_SHORT = ("seg", "ter", "qua", "qui", "sex", "sáb", "dom")
PERIODS = ("hoje", "amanha", "semana")


MAX_EVENTS = 12
MAX_ATTENDEES = 8
_MAX_TEXT = 80


def _clean(value: object) -> str:
    """Título ou local sem caracteres de controle e com tamanho limitado."""
    text = " ".join("".join(ch if ch.isprintable() else " " for ch in str(value)).split())
    return text if len(text) <= _MAX_TEXT else text[: _MAX_TEXT - 1].rstrip() + "…"


def _person(address: Any) -> str:
    """Nome de um participante: o nome do convite ou, na falta dele, o início do e-mail."""
    params = getattr(address, "params", {})
    name = _clean(params.get("CN", ""))
    email = str(address).removeprefix("mailto:").removeprefix("MAILTO:")
    if not name or "@" in name:
        name = _clean((name or email).split("@")[0].replace(".", " ").replace("_", " ")).title()
    return name


def _attendees(event: Any, owners: frozenset[str] = frozenset()) -> tuple[list[str], int]:
    """Outros participantes do compromisso, sem quem recusou. Devolve (nomes, quantos ficaram de fora)."""
    raw = event.get("ATTENDEE")
    if raw is None:
        return [], 0
    names: list[str] = []
    for address in raw if isinstance(raw, list) else [raw]:
        params = getattr(address, "params", {})
        if str(params.get("PARTSTAT", "")).upper() == "DECLINED":
            continue
        if str(params.get("CUTYPE", "")).upper() == "RESOURCE":
            continue  # salas e equipamentos não são pessoas
        if str(address).lower().removeprefix("mailto:") in owners:
            continue  # o dono da agenda já sabe que participa
        name = _person(address)
        if name and name not in names:
            names.append(name)
    return names[:MAX_ATTENDEES], max(0, len(names) - MAX_ATTENDEES)


class CalendarError(Exception):
    """Falha ao ler uma agenda. A mensagem nunca contém o endereço, que funciona como senha."""


class Calendar:
    def __init__(self, urls: list[str], timezone: str) -> None:
        self._urls = urls
        # O e-mail do dono vem no endereço do Google (.../ical/<e-mail>/private-.../basic.ics).
        # Serve para não listar a própria pessoa entre os participantes.
        self._owners = frozenset(
            unquote(match.group(1)).lower() for url in urls if (match := re.search(r"/ical/([^/]+)/", url))
        )
        self._tz = ZoneInfo(timezone)
        self._cache: list[Any] = []
        self._fetched_at = 0.0
        self._lock = asyncio.Lock()

    async def events(self, period: str) -> tuple[str, list[dict[str, Any]]]:
        """Compromissos do período: 'hoje', 'amanha' ou 'semana'. Devolve (título, eventos)."""
        today = datetime.now(self._tz).date()
        if period == "amanha":
            start, days, title = today + timedelta(days=1), 1, "Amanhã"
        elif period == "semana":
            start, days, title = today, 7, "Próximos 7 dias"
        else:
            start, days, title = today, 1, "Hoje"
        begin = datetime.combine(start, datetime.min.time(), self._tz)
        end = begin + timedelta(days=days)
        calendars = await self._calendars()
        # Expandir recorrências é trabalho de CPU: fora do loop, para não travar o áudio.
        return title, await asyncio.to_thread(self._collect, calendars, begin, end, days > 1)

    async def upcoming(self, hours: int, limit: int) -> list[tuple[datetime, str]]:
        """Próximos compromissos com horário, que ainda não começaram: (início, título), em ordem.

        Ficam de fora os de dia todo, os cancelados e os que o dono da agenda recusou.
        """
        now = datetime.now(self._tz)
        calendars = await self._calendars()
        return await asyncio.to_thread(self._upcoming, calendars, now, now + timedelta(hours=hours), limit)

    def _upcoming(self, calendars: list[Any], now: datetime, end: datetime, limit: int) -> list[tuple[datetime, str]]:
        found: set[tuple[datetime, str]] = set()  # o mesmo compromisso pode estar em duas agendas
        for cal in calendars:
            for event in recurring_ical_events.of(cal).between(now, end):
                raw = event.get("DTSTART").dt
                if not isinstance(raw, datetime):
                    continue  # dia todo: não tem hora para avisar
                when = raw.astimezone(self._tz) if raw.tzinfo else raw.replace(tzinfo=self._tz)
                if when <= now or when > end or self._skipped(event):
                    continue
                found.add((when, _clean(event.get("SUMMARY", "Sem título")) or "Sem título"))
        return sorted(found)[:limit]

    def _skipped(self, event: Any) -> bool:
        """Compromisso cancelado, ou que o dono da agenda recusou."""
        if str(event.get("STATUS", "")).upper() == "CANCELLED":
            return True
        raw = event.get("ATTENDEE")
        for address in [] if raw is None else raw if isinstance(raw, list) else [raw]:
            declined = str(getattr(address, "params", {}).get("PARTSTAT", "")).upper() == "DECLINED"
            if declined and str(address).lower().removeprefix("mailto:") in self._owners:
                return True
        return False

    def _collect(self, calendars: list[Any], begin: datetime, end: datetime, show_day: bool) -> list[dict[str, Any]]:
        found: list[tuple[datetime, dict[str, Any]]] = []
        for cal in calendars:
            for event in recurring_ical_events.of(cal).between(begin, end):
                found.append(self._describe(event, show_day=show_day))
        found.sort(key=lambda item: item[0])
        return [item for _, item in found[:MAX_EVENTS]]

    def _describe(self, event: Any, show_day: bool) -> tuple[datetime, dict[str, Any]]:
        raw = event.get("DTSTART").dt
        all_day = isinstance(raw, date) and not isinstance(raw, datetime)
        if all_day:
            when = datetime.combine(raw, datetime.min.time(), self._tz)
            hour = "dia todo"
        else:
            when = raw.astimezone(self._tz) if raw.tzinfo else raw.replace(tzinfo=self._tz)
            hour = f"{when.hour:02d}:{when.minute:02d}"
        item: dict[str, Any] = {"titulo": _clean(event.get("SUMMARY", "Sem título")) or "Sem título", "inicio": hour}
        if show_day:
            item["inicio"] = f"{_WEEKDAYS_SHORT[when.weekday()]} {hour if not all_day else ''}".strip()
        if event.get("LOCATION"):
            item["local"] = _clean(event.get("LOCATION"))
        people, extra = _attendees(event, self._owners)
        if people:
            item["participantes"] = people
        if extra:
            item["outros_participantes"] = extra
        return when, item

    async def _fetch(self) -> list[Any]:
        calendars = []
        async with aiohttp.ClientSession(timeout=_TIMEOUT) as http:
            for number, url in enumerate(self._urls, start=1):
                try:
                    async with http.get(url) as response:
                        if response.status != 200:
                            raise CalendarError(f"agenda {number} respondeu HTTP {response.status}")
                        raw = await response.read()
                    calendars.append(await asyncio.to_thread(icalendar.Calendar.from_ical, raw))
                except CalendarError:
                    raise
                except Exception as exc:
                    # Sem o texto da exceção: ele pode trazer o endereço secreto.
                    raise CalendarError(f"agenda {number} não pôde ser lida ({type(exc).__name__})") from None
        return calendars

    async def _calendars(self) -> list[Any]:
        async with self._lock:
            if self._cache and time.monotonic() - self._fetched_at < _CACHE_S:
                return self._cache
            try:
                calendars = await self._fetch()
            except CalendarError as exc:
                if not self._cache:
                    raise
                # Falha passageira: vale a última leitura boa, e a ponte tenta de novo em 1 minuto.
                log.warning("Agenda não atualizada (%s). Usando a última leitura.", exc)
                self._fetched_at = time.monotonic() - _CACHE_S + _RETRY_S
                return self._cache
            self._cache, self._fetched_at = calendars, time.monotonic()
            log.info("Agenda atualizada: %d %s.", len(calendars), "agenda lida" if len(calendars) == 1 else "agendas lidas")
            return calendars
