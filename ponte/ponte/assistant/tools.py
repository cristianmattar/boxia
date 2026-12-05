"""Ferramentas que o modelo pode chamar durante a conversa: data e hora, e previsão do tempo.

A previsão usa o Open-Meteo (https://open-meteo.com): gratuito para uso não comercial, sem chave
e sem cadastro. Só o nome da cidade é enviado.

Com CIDADE_PADRAO=auto, a cidade é estimada pelo IP público de onde a placa se conecta, pelo
ipinfo.io. Nesse caso o IP é enviado a esse serviço. A precisão é de cidade e às vezes erra para
uma cidade vizinha.
"""

from __future__ import annotations

import logging
import ipaddress
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import aiohttp

log = logging.getLogger(__name__)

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

DECLARATIONS: list[dict[str, Any]] = [
    {
        "name": END_CONVERSATION,
        "description": "Encerra a conversa e para de ouvir. Chame quando a pessoa se despedir, agradecer "
        "encerrando ou pedir para parar. Despeça-se em poucas palavras na mesma resposta.",
    },
    {
        "name": "data_e_hora",
        "description": "Informa a data, o dia da semana e a hora atuais no fuso da pessoa. "
        "Use sempre que precisar saber que dia ou que horas são.",
    },
    {
        "name": "previsao_do_tempo",
        "description": "Informa o tempo agora e a previsão para hoje e os próximos dois dias numa cidade.",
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


def now_text(timezone: str) -> str:
    now = datetime.now(ZoneInfo(timezone))
    return (
        f"{_WEEKDAYS[now.weekday()]}, {now.day} de {_MONTHS[now.month - 1]} de {now.year}, "
        f"{now.hour:02d}:{now.minute:02d} ({timezone})"
    )


def _is_public(ip: str) -> bool:
    try:
        return ipaddress.ip_address(ip).is_global
    except ValueError:
        return False


class Tools:
    def __init__(self, timezone: str, default_city: str, client_ip: str = "") -> None:
        self._timezone = timezone
        self._default_city = default_city
        self._client_ip = client_ip
        self._located: str | None = None

    async def call(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        try:
            if name == "data_e_hora":
                return {"agora": now_text(self._timezone)}
            if name == "previsao_do_tempo":
                city = str(args.get("cidade") or "").strip() or await self._where()
                return await self._weather(city)
            return {"erro": f"Ferramenta desconhecida: {name}."}
        except Exception as exc:  # noqa: BLE001 (a falha vira resposta para o modelo explicar à pessoa)
            log.warning("Ferramenta %s falhou: %s", name, exc)
            return {"erro": "O serviço não respondeu agora. Diga à pessoa que não foi possível consultar."}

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
            "cidade": f"{place['name']}, {place.get('admin1', '')}, {place.get('country', '')}".replace(", ,", ","),
            "agora": {
                "temperatura_c": round(current["temperature_2m"]),
                "sensacao_c": round(current["apparent_temperature"]),
                "tempo": _WEATHER.get(current["weather_code"], "indefinido"),
            },
            "previsao": days,
        }
