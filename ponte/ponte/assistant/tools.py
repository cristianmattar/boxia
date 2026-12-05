"""Ferramentas que o modelo pode chamar durante a conversa.

- data_e_hora, previsao_do_tempo e agenda: respondem e, se a placa tiver tela colorida, mostram
  um cartão (relógio, clima ou compromissos).
- ajustar_volume, ajustar_brilho, mudar_tema e estado_do_aparelho: repassadas à placa pelo MCP.
  Só aparecem para o modelo se a placa conectada tiver a ferramenta correspondente.
- encerrar_conversa: tratada pela sessão, que fecha a conversa depois da despedida.

O clima vem do Open-Meteo (https://open-meteo.com), gratuito para uso não comercial, sem chave:
só o nome da cidade é enviado. Com CIDADE_PADRAO=auto, a cidade é estimada pelo IP público de onde
a placa se conecta, pelo ipinfo.io; nesse caso o IP é enviado a esse serviço.
"""

from __future__ import annotations

import asyncio
import ipaddress
import logging
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import aiohttp

from ..device import BRIGHTNESS, STATUS, THEME, VOLUME, DeviceTools
from . import cards
from .calendar import PERIODS, Calendar

log = logging.getLogger(__name__)

# Mostra um cartão: recebe os dados (para placas com as telas nativas do Boxia) e a função que
# desenha o PNG (para placas com o firmware oficial, que só mostram imagens).
Render = Callable[[int, str], bytes]
ShowCard = Callable[[dict[str, Any], Render], Awaitable[None]]

_GEOCODING = "https://geocoding-api.open-meteo.com/v1/search"
_FORECAST = "https://api.open-meteo.com/v1/forecast"
_IP_LOCATION = "https://ipinfo.io/{ip}json"
_TIMEOUT = aiohttp.ClientTimeout(total=8)

_WEEKDAYS = ("segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo")
_MONTHS = (
    "janeiro", "fevereiro", "março", "abril", "maio", "junho",
    "julho", "agosto", "setembro", "outubro", "novembro", "dezembro",
)

# Códigos de tempo da OMS usados pelo Open-Meteo.
_WEATHER = {
    0: "céu limpo", 1: "predominantemente limpo", 2: "parcialmente nublado", 3: "nublado",
    45: "neblina", 48: "neblina com geada",
    51: "garoa fraca", 53: "garoa", 55: "garoa forte",
    61: "chuva fraca", 63: "chuva", 65: "chuva forte",
    66: "chuva congelante fraca", 67: "chuva congelante",
    71: "neve fraca", 73: "neve", 75: "neve forte", 77: "grãos de neve",
    80: "pancadas de chuva fracas", 81: "pancadas de chuva", 82: "pancadas de chuva fortes",
    85: "pancadas de neve", 86: "pancadas de neve fortes",
    95: "trovoadas", 96: "trovoadas com granizo", 99: "trovoadas com granizo forte",
}

END_CONVERSATION = "encerrar_conversa"

_LEVEL = {"type": "OBJECT", "properties": {"nivel": {"type": "INTEGER", "description": "De 0 a 100."}}, "required": ["nivel"]}

_BASE: list[dict[str, Any]] = [
    {
        "name": END_CONVERSATION,
        "description": "Encerra a conversa e para de ouvir. Chame quando a pessoa se despedir, agradecer "
        "encerrando ou pedir para parar. Despeça-se em poucas palavras na mesma resposta.",
    },
    {
        "name": "data_e_hora",
        "description": "Informa a data, o dia da semana e a hora atuais e mostra um relógio na tela. "
        "Use sempre que perguntarem que dia ou que horas são.",
    },
    {
        "name": "previsao_do_tempo",
        "description": "Informa o tempo agora e a previsão de hoje e dos próximos dois dias numa cidade, "
        "e mostra o clima na tela.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "cidade": {
                    "type": "STRING",
                    "description": "Nome da cidade, por exemplo 'Belo Horizonte'. Deixe vazio para usar a cidade onde a pessoa está.",
                }
            },
        },
    },
]

_AGENDA = {
    "name": "agenda",
    "description": "Lista os compromissos da agenda da pessoa, com horário, local e participantes, "
    "e os mostra na tela.",
    "parameters": {
        "type": "OBJECT",
        "properties": {"periodo": {"type": "STRING", "enum": list(PERIODS), "description": "hoje, amanha ou semana."}},
        "required": ["periodo"],
    },
}

# Ferramentas da placa: (nome para o modelo, ferramenta MCP, declaração).
_DEVICE: list[tuple[str, str, dict[str, Any]]] = [
    ("ajustar_volume", VOLUME, {"description": "Ajusta o volume do alto-falante do robô.", "parameters": _LEVEL}),
    ("ajustar_brilho", BRIGHTNESS, {"description": "Ajusta o brilho da tela do robô.", "parameters": _LEVEL}),
    (
        "mudar_tema",
        THEME,
        {
            "description": "Muda o tema da tela do robô para claro ou escuro.",
            "parameters": {
                "type": "OBJECT",
                "properties": {"tema": {"type": "STRING", "enum": ["claro", "escuro"]}},
                "required": ["tema"],
            },
        },
    ),
    (
        "estado_do_aparelho",
        STATUS,
        {"description": "Informa volume, brilho, bateria e rede do robô. Use antes de ajustes relativos, como 'mais alto'."},
    ),
]


def now_text(timezone: str) -> str:
    now = datetime.now(ZoneInfo(timezone))
    return (
        f"{_WEEKDAYS[now.weekday()]}, {now.day} de {_MONTHS[now.month - 1]} de {now.year}, "
        f"{now.hour:02d}:{now.minute:02d} ({timezone})"
    )


def _weather_view(weather: dict[str, Any], now: datetime) -> dict[str, Any]:
    """Dados do clima no formato da tela nativa do Boxia."""
    current = weather["agora"]
    labels = {"hoje": "Hoje", "amanhã": "Amanhã", "depois de amanhã": "Depois"}
    night = now.hour >= 18 or now.hour < 6
    return {
        "city": str(weather.get("cidade", "")).split(",")[0],
        "temp": current["temperatura_c"],
        "desc": str(current["tempo"]).capitalize(),
        "icon": "w_" + cards.icon_kind(int(current.get("codigo", 3)), night),
        "days": [
            {
                "label": labels.get(day["dia"], day["dia"]),
                "min": day["minima_c"],
                "max": day["maxima_c"],
                "rain": day.get("chance_de_chuva_pct") or 0,
            }
            for day in weather.get("previsao", [])[:3]
        ],
    }


def _is_public(ip: str) -> bool:
    try:
        return ipaddress.ip_address(ip).is_global
    except ValueError:
        return False


def _clamp(value: Any) -> int:
    return max(0, min(100, int(value)))


class Tools:
    def __init__(
        self,
        timezone: str,
        default_city: str,
        client_ip: str = "",
        device: DeviceTools | None = None,
        calendar: Calendar | None = None,
        show_card: ShowCard | None = None,
    ) -> None:
        self._timezone = timezone
        self._default_city = default_city
        self._client_ip = client_ip
        self._device = device
        self._calendar = calendar
        self._show_card = show_card
        self._located: str | None = None
        self._card_tasks: set[asyncio.Task[None]] = set()

    @property
    def has_device_tools(self) -> bool:
        return any(self._device_has(mcp) for _, mcp, _ in _DEVICE)

    @property
    def has_screen(self) -> bool:
        return self._show_card is not None

    @property
    def has_calendar(self) -> bool:
        return self._calendar is not None

    def declarations(self) -> list[dict[str, Any]]:
        """Ferramentas oferecidas ao modelo nesta conversa."""
        result = list(_BASE)
        if self._calendar is not None:
            result.append(_AGENDA)
        result += [{"name": name, **decl} for name, mcp, decl in _DEVICE if self._device_has(mcp)]
        return result

    async def call(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        try:
            if name == "data_e_hora":
                self._card({"view": "clock"}, lambda w, t: cards.clock_card(datetime.now(ZoneInfo(self._timezone)), w, t))
                return {"agora": now_text(self._timezone)}
            if name == "previsao_do_tempo":
                city = str(args.get("cidade") or "").strip() or await self._where()
                weather = await self._weather(city)
                if "erro" not in weather:
                    now = datetime.now(ZoneInfo(self._timezone))
                    self._card(
                        {"view": "weather", "data": _weather_view(weather, now)},
                        lambda w, t: cards.weather_card(weather, now, w, t),
                    )
                return weather
            if name == "agenda" and self._calendar is not None:
                period = str(args.get("periodo") or "hoje")
                title, events = await self._calendar.events(period if period in PERIODS else "hoje")
                items = [{"time": e.get("inicio", ""), "title": e.get("titulo", "")} for e in events]
                self._card(
                    {"view": "agenda", "data": {"title": title, "items": items}},
                    lambda w, t: cards.agenda_card(title, events, w, t),
                )
                return {"periodo": title, "compromissos": events}
            for tool_name, mcp, _ in _DEVICE:
                if name == tool_name and self._device is not None and self._device_has(mcp):
                    return await self._device_call(name, mcp, args)
            return {"erro": f"Ferramenta indisponível: {name}."}
        except Exception as exc:  # noqa: BLE001 (a falha vira resposta para o modelo explicar à pessoa)
            log.warning("Ferramenta %s falhou: %s", name, exc)
            return {"erro": "Não foi possível concluir agora. Diga isso à pessoa com naturalidade."}

    # Placa

    def _device_has(self, mcp: str) -> bool:
        return self._device is not None and self._device.has(mcp)

    async def _device_call(self, name: str, mcp: str, args: dict[str, Any]) -> dict[str, Any]:
        assert self._device is not None
        if name == "ajustar_volume":
            level = _clamp(args.get("nivel", 50))
            await self._device.call(mcp, {"volume": level})
            return {"ok": True, "volume": level}
        if name == "ajustar_brilho":
            level = _clamp(args.get("nivel", 50))
            await self._device.call(mcp, {"brightness": level})
            return {"ok": True, "brilho": level}
        if name == "mudar_tema":
            theme = "dark" if str(args.get("tema", "escuro")).startswith("esc") else "light"
            await self._device.call(mcp, {"theme": theme})
            self._device.remember_theme(theme)
            return {"ok": True, "tema": "escuro" if theme == "dark" else "claro"}
        status = await self._device.call(mcp)
        return status if isinstance(status, dict) else {"estado": status}

    def _card(self, native: dict[str, Any], render: Render) -> None:
        """Mostra um cartão na tela em segundo plano, sem atrasar a resposta falada."""
        if self._show_card is None:
            return
        show = self._show_card

        async def run() -> None:
            try:
                await show(native, render)
            except Exception as exc:  # noqa: BLE001 (o cartão é um extra; a resposta falada segue)
                log.warning("Não foi possível mostrar o cartão na tela: %s", exc)

        task = asyncio.create_task(run())
        self._card_tasks.add(task)
        task.add_done_callback(self._card_tasks.discard)

    # Clima

    async def _where(self) -> str:
        """Cidade padrão. Com 'auto', estimada pelo IP público da placa (ou da ponte, na rede local)."""
        if self._default_city.lower() != "auto":
            return self._default_city
        if self._located is None:
            ip = self._client_ip if _is_public(self._client_ip) else ""
            async with aiohttp.ClientSession(timeout=_TIMEOUT) as http:
                async with http.get(_IP_LOCATION.format(ip=f"{ip}/" if ip else "")) as r:
                    self._located = str((await r.json()).get("city") or "")
            log.info("Cidade estimada pelo IP: %s", self._located or "não identificada")
        return self._located

    async def _weather(self, city: str) -> dict[str, Any]:
        if not city:
            return {"erro": "Nenhuma cidade informada. Pergunte à pessoa de qual cidade ela quer a previsão."}
        async with aiohttp.ClientSession(timeout=_TIMEOUT) as http:
            async with http.get(_GEOCODING, params={"name": city, "count": 1, "language": "pt"}) as r:
                found = (await r.json()).get("results") or []
            if not found:
                return {"erro": f"Cidade não encontrada: {city}."}
            place = found[0]
            params = {
                "latitude": place["latitude"],
                "longitude": place["longitude"],
                "current": "temperature_2m,apparent_temperature,weather_code,precipitation",
                "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
                "timezone": "auto",
                "forecast_days": 3,
            }
            async with http.get(_FORECAST, params=params) as r:
                data = await r.json()
        current = data["current"]
        daily = data["daily"]
        days = [
            {
                "dia": ("hoje", "amanhã", "depois de amanhã")[i],
                "tempo": _WEATHER.get(daily["weather_code"][i], "indefinido"),
                "minima_c": round(daily["temperature_2m_min"][i]),
                "maxima_c": round(daily["temperature_2m_max"][i]),
                "chance_de_chuva_pct": daily["precipitation_probability_max"][i],
            }
            for i in range(len(daily["time"]))
        ]
        return {
            "cidade": ", ".join(str(p) for p in (place["name"], place.get("admin1"), place.get("country")) if p),
            "agora": {
                "temperatura_c": round(current["temperature_2m"]),
                "sensacao_c": round(current["apparent_temperature"]),
                "tempo": _WEATHER.get(current["weather_code"], "indefinido"),
                "codigo": current["weather_code"],
            },
            "previsao": days,
        }
