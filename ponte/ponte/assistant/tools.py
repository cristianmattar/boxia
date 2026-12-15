"""Ferramentas que o modelo pode chamar durante a conversa.

- data_e_hora, previsao_do_tempo e agenda: respondem e, se a placa tiver tela colorida, mostram
  um cartão (relógio, clima ou compromissos).
- ajustar_volume, ajustar_brilho, mudar_tema e estado_do_aparelho: repassadas à placa pelo MCP.
  Só aparecem para o modelo se a placa conectada tiver a ferramenta correspondente.
- cotacao: cotação de moedas e criptomoedas e conversão entre elas, com o valor em destaque na tela.
- criar_alarme, listar_alarmes e cancelar_alarme: alarmes guardados na placa (firmware Boxia). Um
  timer (prazo em minutos) mostra a contagem regressiva na tela.
- economia_de_bateria: consulta e ajusta quando a placa, fora do carregador, escurece a tela e quando
  desliga sozinha (firmware Boxia). O ajuste fica guardado na placa.
- desligar_robo: desliga a placa a pedido da pessoa (firmware Boxia). Com alarme marcado, avisa antes
  e só desliga depois da confirmação.
- estilo_do_relogio: escolhe o mostrador e o fundo do relógio de repouso (firmware Boxia).
- pesquisar_na_internet: repassa a pergunta ao provedor de pesquisa e mostra o cartão que vier com
  a resposta (placar, valor, lista ou texto).
- encerrar_conversa: tratada pela sessão, que fecha a conversa depois da despedida.

O clima vem do Open-Meteo (https://open-meteo.com), gratuito para uso não comercial, sem chave:
só o nome da cidade é enviado. Com CIDADE_PADRAO=auto, a cidade é estimada pelo IP público de onde
a placa se conecta, pelo ipinfo.io; nesse caso o IP é enviado a esse serviço. As cotações vêm da
AwesomeAPI, também gratuita e sem chave (quotes.py).
"""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import math
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import aiohttp

from ..device import (
    ALARM_ADD,
    ALARM_CANCEL,
    ALARM_LIST,
    BRIGHTNESS,
    CLOCK_STYLE,
    GAME,
    POWER_OFF,
    SILENT,
    POWER_SAVING,
    STATUS,
    THEME,
    VOLUME,
    DeviceTools,
)
from . import cards
from .calendar import PERIODS, Calendar
from .quotes import QuoteError, Quotes, amount_of, currency_code, quote_result, quote_view
from .search import Search, SearchError
from .views import Card, screen_text

log = logging.getLogger(__name__)

# Mostra um cartão: recebe os dados (para placas com as telas nativas do Boxia) e a função que
# desenha o PNG (para placas com o firmware oficial, que só mostram imagens).
Render = Callable[[int, str], bytes]
ShowCard = Callable[[dict[str, Any], Render | None], Awaitable[None]]
# Tempo da barra de volume e brilho na tela, contado a partir do último toque.
_LEVEL_MS = 4000
# Listas e textos ficam mais tempo na tela: há mais o que ler. O tempo pausa enquanto o dedo rola.
_READING_MS = 20000
# Aplica o modo de tema escolhido pela pessoa: "claro", "escuro" ou "automatico".
SetTheme = Callable[[str], Awaitable[None]]
THEME_MODES = ("claro", "escuro", "automatico")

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
        "description": "Encerra a conversa e para de ouvir. Chame só quando a pessoa se despedir (tchau, até "
        "mais), disser que não precisa de mais nada ou pedir para parar. Nunca chame por não conseguir "
        "atender um pedido: nesse caso explique e continue a conversa. Despeça-se em poucas palavras.",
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
    {
        "name": "cotacao",
        "description": "Informa a cotação de agora de uma moeda ou criptomoeda, com a variação do dia, converte "
        "valores entre moedas e mostra o resultado na tela. Use para dólar, euro, bitcoin e outras moedas. "
        "Para ações, índices da bolsa e outros preços, pesquise na internet.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "de": {"type": "STRING", "description": "Código da moeda de origem, como USD, EUR, GBP, ARS, BTC ou ETH."},
                "para": {"type": "STRING", "description": "Código da moeda de destino. Padrão: BRL."},
                "valor": {"type": "NUMBER", "description": "Quantia a converter, na moeda de origem. Padrão: 1."},
            },
            "required": ["de"],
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

# Alarmes e lembretes. Ficam na placa (firmware Boxia) e tocam mesmo com a ponte desligada.
_MAX_ALARM_S = 31 * 24 * 3600
# Prazo em minutos de até um dia é um timer: a placa mostra a contagem regressiva. Além disso, é um
# lembrete com data, sem contagem.
_MAX_TIMER_S = 24 * 3600
_DAY_KEYS = ("seg", "ter", "qua", "qui", "sex", "sab", "dom")
_DAY_ALIASES = {**{key: day for day, key in enumerate(_DAY_KEYS)}, "sáb": 5}
# Atalhos que o modelo às vezes manda no lugar da lista de dias.
_DAY_GROUPS = {
    "todos": 127, "todos_os_dias": 127, "todos os dias": 127, "diario": 127, "diário": 127,
    "dias_uteis": 31, "dias uteis": 31, "dias úteis": 31, "uteis": 31, "úteis": 31,
    "fim_de_semana": 96, "fim de semana": 96, "fins de semana": 96,
}  # fmt: skip
_ALARMS: list[dict[str, Any]] = [
    {
        "name": "criar_alarme",
        "description": "Cria um alarme, timer ou lembrete que toca no robô. Informe 'em_minutos' para prazos "
        "curtos (timer, com contagem regressiva na tela) ou 'quando' para um horário. Para repetir toda semana (todos os dias, dias úteis, "
        "só às segundas), informe 'repetir' e, em 'quando', só o horário. Chame data_e_hora antes se não "
        "souber a data de hoje.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "em_minutos": {"type": "INTEGER", "description": "Daqui a quantos minutos tocar."},
                "quando": {
                    "type": "STRING",
                    "description": "Data e hora local no formato AAAA-MM-DDTHH:MM, por exemplo 2026-12-08T07:00. "
                    "Com 'repetir', só o horário: HH:MM.",
                },
                "repetir": {
                    "type": "ARRAY",
                    "items": {"type": "STRING", "enum": list(_DAY_KEYS)},
                    "description": "Dias da semana em que o alarme se repete. Dias úteis: seg, ter, qua, qui e sex. "
                    "Todos os dias: os sete. Omita para tocar uma vez só.",
                },
                "rotulo": {"type": "STRING", "description": "Texto curto do lembrete, por exemplo 'Tirar o bolo'."},
            },
        },
    },
    {
        "name": "listar_alarmes",
        "description": "Lista os alarmes, timers e lembretes marcados no robô e os mostra na tela. "
        "Use também para dizer quanto tempo falta num timer.",
    },
    {
        "name": "cancelar_alarme",
        "description": "Cancela um alarme pelo número dele (veja em listar_alarmes), ou todos com numero 0.",
        "parameters": {
            "type": "OBJECT",
            "properties": {"numero": {"type": "INTEGER", "description": "Número do alarme. 0 cancela todos."}},
            "required": ["numero"],
        },
    },
]

# Economia de bateria (firmware Boxia). Os limites são os da placa, que guarda o ajuste.
_MIN_DIM_S, _MAX_DIM_S = 10, 3600
_MAX_OFF_MIN = 24 * 60
_POWER: dict[str, Any] = {
    "name": "economia_de_bateria",
    "description": "Consulta ou ajusta a economia de bateria do robô, que só vale com ele fora do carregador: "
    "depois de quanto tempo parado a tela escurece e depois de quanto tempo parado ele desliga sozinho. Use "
    "sempre que falarem em economia de bateria ou de energia, modos de energia, suspensão ou em quanto tempo "
    "o robô fica ligado. Sem parâmetros, só informa o ajuste atual e como mudá-lo. Informe apenas o que a "
    "pessoa pediu para mudar. Ao ativar o desligamento, avise que, desligado, o robô não ouve o chamado e só "
    "volta pelo botão.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "escurecer_apos_s": {
                "type": "INTEGER",
                "description": f"Segundos parado até a tela escurecer, de {_MIN_DIM_S} a {_MAX_DIM_S}. 0: nunca escurece.",
            },
            "desligar_apos_min": {
                "type": "INTEGER",
                "description": f"Minutos parado até o robô desligar sozinho, de 1 a {_MAX_OFF_MIN}. 0: nunca desliga sozinho.",
            },
        },
    },
}

# Relógio de repouso (firmware Boxia): os nomes são os que a placa entende.
CLOCK_FACES = ("completo", "simples", "agenda")
CLOCK_BACKGROUNDS = ("tema", "noite", "aurora", "por_do_sol", "floresta", "retrowave", "foto", "foto_2")
_CLOCK: dict[str, Any] = {
    "name": "estilo_do_relogio",
    "description": "Escolhe a aparência do relógio de repouso, a tela que o robô mostra quando está parado, e "
    "mostra uma prévia. Mostradores: completo (hora, data, clima e próximo compromisso), simples (só hora e "
    "data) e agenda (hora e os próximos compromissos). Fundos: tema (claro ou escuro, como o resto da tela), "
    "noite (azul), aurora (roxo e verde), por_do_sol (laranja e rosa), floresta (verde), retrowave (roxo e "
    "magenta, com neon) foto e foto_2 (a primeira e a segunda foto que a pessoa deixou na pasta fotos da ponte). Informe só o que a pessoa "
    "pediu para mudar. Sem parâmetros, informa a aparência atual e as opções.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "mostrador": {"type": "STRING", "enum": list(CLOCK_FACES)},
            "fundo": {"type": "STRING", "enum": list(CLOCK_BACKGROUNDS)},
        },
    },
}

_SILENT: dict[str, Any] = {
    "name": "modo_silencioso",
    "description": "Liga ou desliga o modo silencioso do robô. No modo silencioso, o aviso de compromisso da "
    "agenda aparece na tela sem tocar, e o relógio de repouso mostra um ícone de som desligado. Alarmes, timers "
    "e lembretes continuam tocando, e a conversa continua com som. Sem o parâmetro, só informa se está ligado.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "ativar": {"type": "BOOLEAN", "description": "Verdadeiro liga o modo silencioso; falso desliga."},
        },
    },
}

OPEN_GAME = "abrir_jogo"
_GAME: dict[str, Any] = {
    "name": OPEN_GAME,
    "description": "Abre na tela do robô o jogo de quebrar blocos, que a pessoa joga com o dedo: a barra segue o "
    "dedo e a bola quebra os blocos. Use só quando a pessoa pedir claramente esse jogo: o jogo da tela, o jogo "
    "de blocos, o quebra-blocos, jogar com o dedo. Se ela só disser que quer jogar ou brincar, sem dizer de quê, "
    "não abra: pergunte se ela quer um jogo de conversa (perguntas, charadas, adivinhação) ou o jogo de blocos "
    "na tela. Jogos de conversa você mesmo conduz, sem esta ferramenta. O jogo da tela começa quando a conversa "
    "termina, então despeça-se com uma frase curta, como 'Bom jogo!'.",
    "parameters": {"type": "OBJECT", "properties": {}},
}

TURN_OFF = "desligar_robo"
_TURN_OFF: dict[str, Any] = {
    "name": TURN_OFF,
    "description": "Desliga o robô por completo, quando a pessoa pedir para desligar o aparelho. Desligado, ele "
    "não ouve o chamado nem toca alarmes, e só volta pelo botão da placa. Para só parar de ouvir, use "
    "encerrar_conversa. Se houver alarmes marcados, a ferramenta avisa em vez de desligar: conte isso à pessoa "
    "e só chame de novo, com confirmar verdadeiro, se ela quiser desligar mesmo assim.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "confirmar": {
                "type": "BOOLEAN",
                "description": "Verdadeiro só depois que a pessoa, avisada dos alarmes marcados, confirmar que quer desligar.",
            }
        },
    },
}

_SEARCH: dict[str, Any] = {
    "name": "pesquisar_na_internet",
    "description": "Pesquisa na internet o que é recente ou que você não sabe com certeza: notícias, resultados "
    "e horários de jogos, preços, lançamentos, pessoas e lugares. Leva alguns segundos. Passe a pergunta "
    "completa, com nomes e datas, porque quem pesquisa não ouviu a conversa.",
    "parameters": {
        "type": "OBJECT",
        "properties": {"pergunta": {"type": "STRING", "description": "O que pesquisar, em uma frase completa."}},
        "required": ["pergunta"],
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
            "description": "Escolhe o tema da tela do robô: claro, escuro ou automatico "
            "(escuro do pôr ao nascer do sol). Claro e escuro valem até a pessoa escolher outro.",
            "parameters": {
                "type": "OBJECT",
                "properties": {"tema": {"type": "STRING", "enum": list(THEME_MODES)}},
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


_SUN_CACHE: dict[tuple[str, str], tuple[int, int]] = {}


def _minutes(iso_time: str) -> int:
    """'2026-12-05T05:12' para minutos desde a meia-noite."""
    hour, minute = iso_time.rsplit("T", 1)[1].split(":")[:2]
    return int(hour) * 60 + int(minute)


def _is_public(ip: str) -> bool:
    try:
        return ipaddress.ip_address(ip).is_global
    except ValueError:
        return False


def _alarm_days(value: Any) -> int | None:
    """Dias de repetição como máscara de bits (segunda = bit 0). 0: toca uma vez. None: pedido inválido."""
    if value in (None, "", []):
        return 0
    items = value if isinstance(value, (list, tuple)) else str(value).replace(";", ",").split(",")
    mask = 0
    for item in items:
        key = str(item).strip().lower()
        if key in _DAY_GROUPS:
            mask |= _DAY_GROUPS[key]
        elif key[:3] in _DAY_ALIASES:
            mask |= 1 << _DAY_ALIASES[key[:3]]
        else:
            return None
    return mask


def _days_text(mask: int) -> str:
    """Como falar a repetição: 'todos os dias', 'de segunda a sexta', 'segunda, quarta e sexta'."""
    if mask == 127:
        return "todos os dias"
    if mask == 31:
        return "de segunda a sexta"
    if mask == 96:
        return "aos sábados e domingos"
    names = [_WEEKDAYS[day].removesuffix("-feira") for day in range(7) if mask & (1 << day)]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " e " + names[-1]


def _alarm_seconds(args: dict[str, Any], now: datetime, days: int = 0) -> int | None:
    """Segundos até o alarme tocar pela primeira vez. None se o pedido for inválido.

    Sem repetição: 'em_minutos' ou 'quando' (data e hora local). Com repetição (`days`), vale só o
    horário, e a primeira vez é o próximo dia marcado em que esse horário ainda não passou.
    """
    minutes = args.get("em_minutos")
    when = str(args.get("quando") or "").strip()
    if minutes is not None:
        try:
            moment = now + timedelta(seconds=round(float(minutes) * 60))
        except (TypeError, ValueError, OverflowError):
            return None
    else:
        try:
            if days and "T" not in when and " " not in when:
                hour, minute = (int(part) for part in when.split(":")[:2])
                moment = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
            else:
                moment = datetime.fromisoformat(when)
        except ValueError:
            return None
        moment = moment.replace(tzinfo=now.tzinfo) if moment.tzinfo is None else moment.astimezone(now.tzinfo)
    if days:
        first = now.replace(hour=moment.hour, minute=moment.minute, second=0, microsecond=0)
        for _ in range(8):
            if first > now + timedelta(seconds=5) and days & (1 << first.weekday()):
                break
            first += timedelta(days=1)
        moment = first
    # Arredonda para cima: com a fração de segundo descartada, o alarme das 7h tocaria às 6h59min59s
    # e apareceria na tela como 06:59.
    seconds = math.ceil((moment - now).total_seconds())
    return seconds if seconds >= 5 else None


def _left_text(seconds: int) -> str:
    """Tempo que falta num timer, como se fala: '2 h 5 min', '9 min 30 s', '45 s'."""
    hours, minutes, rest = seconds // 3600, seconds // 60 % 60, seconds % 60
    if hours:
        return f"{hours} h {minutes} min" if minutes else f"{hours} h"
    if minutes:
        return f"{minutes} min {rest} s" if rest else f"{minutes} min"
    return f"{rest} s"


def _power_time(value: Any, minimum: int, maximum: int) -> int | None:
    """Um tempo da economia de bateria como a placa espera: -1 mantém o atual, 0 é nunca. None: inválido."""
    if value is None or value == "":
        return -1
    try:
        number = round(float(value))
    except (TypeError, ValueError, OverflowError):
        return None
    if number < 0:
        return None
    return 0 if number == 0 else max(minimum, min(maximum, number))


def _clock_option(value: Any, options: tuple[str, ...]) -> str | None:
    """Uma opção do relógio como a placa espera. Vazio mantém a atual. None: opção que não existe."""
    key = "_".join(str(value or "").strip().lower().replace("ô", "o").replace("-", " ").split())
    if not key:
        return ""
    return key if key in options else None


def _theme_mode(value: Any) -> str:
    text = str(value or "").strip().lower()
    if text.startswith("auto"):
        return "automatico"
    return "escuro" if text.startswith(("esc", "dark")) else "claro"


def _clamp(value: Any) -> int:
    return max(0, min(100, int(value)))


# Uma consulta de cotações para todas as conversas, para o cache valer entre elas.
_QUOTES = Quotes()


class Tools:
    def __init__(
        self,
        timezone: str,
        default_city: str,
        client_ip: str = "",
        device: DeviceTools | None = None,
        calendar: Calendar | None = None,
        show_card: ShowCard | None = None,
        set_theme: SetTheme | None = None,
        search: Search | None = None,
        quotes: Quotes | None = None,
    ) -> None:
        self._timezone = timezone
        self._default_city = default_city
        self._client_ip = client_ip
        self._device = device
        self._calendar = calendar
        self._show_card = show_card
        self._set_theme = set_theme
        self._search = search
        self._quotes = quotes or _QUOTES
        self._located: str | None = None
        self._card_tasks: set[asyncio.Task[None]] = set()

    @property
    def has_device_tools(self) -> bool:
        return any(self._device_has(mcp) for _, mcp, _ in _DEVICE)

    @property
    def has_alarms(self) -> bool:
        """Alarmes existem só no firmware Boxia. Antes de a placa informar as ferramentas, has() já nega."""
        return self._device is not None and self._device.has(ALARM_ADD)

    @property
    def has_power_saving(self) -> bool:
        """A economia de bateria ajustável existe só no firmware Boxia que anuncia a ferramenta."""
        return self._device_has(POWER_SAVING)

    @property
    def has_clock_style(self) -> bool:
        return self._device_has(CLOCK_STYLE)

    @property
    def has_silent(self) -> bool:
        return self._device_has(SILENT)

    @property
    def has_game(self) -> bool:
        """O jogo existe só em placas com toque, que anunciam a ferramenta."""
        return self._device_has(GAME)

    @property
    def has_search(self) -> bool:
        return self._search is not None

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
        if self.has_alarms:
            result += _ALARMS
        if self.has_power_saving:
            result.append(_POWER)
        if self._device_has(POWER_OFF):
            result.append(_TURN_OFF)
        if self.has_clock_style:
            result.append(_CLOCK)
        if self.has_silent:
            result.append(_SILENT)
        if self.has_game:
            result.append(_GAME)
        if self._search is not None:
            result.append(_SEARCH)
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
            if name == "cotacao":
                return await self._quote_call(args)
            if name == "agenda" and self._calendar is not None:
                period = str(args.get("periodo") or "hoje")
                title, events = await self._calendar.events(period if period in PERIODS else "hoje")
                items = [{"time": e.get("inicio", ""), "title": e.get("titulo", "")} for e in events]
                self._card(
                    {"view": "agenda", "data": {"title": title, "items": items}},
                    lambda w, t: cards.agenda_card(title, events, w, t),
                )
                return {"periodo": title, "compromissos": events}
            if name in ("criar_alarme", "listar_alarmes", "cancelar_alarme") and self.has_alarms:
                return await self._alarm_call(name, args)
            if name == "economia_de_bateria" and self.has_power_saving:
                return await self._power_call(args)
            if name == TURN_OFF and self._device_has(POWER_OFF):
                return await self._turn_off_call(args)
            if name == "estilo_do_relogio" and self.has_clock_style:
                return await self._clock_call(args)
            if name == "modo_silencioso" and self.has_silent:
                return await self._silent_call(args)
            if name == OPEN_GAME and self.has_game:
                assert self._device is not None
                await self._device.call(GAME)
                return {
                    "ok": True,
                    "observacao": "O jogo abre na tela assim que a conversa terminar. Para sair dele, a pessoa "
                    "toca no X no alto da tela ou chama o robô. Ele também abre sem voz: segurar o dedo no relógio "
                    "de repouso até aparecer o menu e tocar em Jogo.",
                }
            if name == "pesquisar_na_internet" and self._search is not None:
                return await self._search_call(str(args.get("pergunta") or ""))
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
            self._level("volume", level)
            return {"ok": True, "volume": level}
        if name == "ajustar_brilho":
            level = _clamp(args.get("nivel", 50))
            await self._device.call(mcp, {"brightness": level})
            self._level("brightness", level)
            return {"ok": True, "brilho": level}
        if name == "mudar_tema":
            mode = _theme_mode(args.get("tema"))
            if self._set_theme is not None:
                await self._set_theme(mode)  # a sessão cuida do modo automático e de avisar a placa
                return {"ok": True, "tema": mode}
            if mode == "automatico":
                return {"erro": "O tema automático não está disponível nesta placa."}
            theme = "dark" if mode == "escuro" else "light"
            await self._device.call(mcp, {"theme": theme})
            self._device.remember_theme(theme)
            return {"ok": True, "tema": mode}
        status = await self._device.call(mcp)
        return status if isinstance(status, dict) else {"estado": status}

    # Alarmes

    def _when_text(self, moment: datetime) -> str:
        return (
            f"{_WEEKDAYS[moment.weekday()]}, {moment.day} de {_MONTHS[moment.month - 1]}, "
            f"{moment.hour:02d}:{moment.minute:02d}"
        )

    async def _alarm_call(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        assert self._device is not None
        now = datetime.now(ZoneInfo(self._timezone))
        if name == "listar_alarmes":
            items = await self._device.call(ALARM_LIST)
            alarms: list[dict[str, Any]] = []
            rows: list[dict[str, str]] = []
            timers: list[int] = []
            for item in items if isinstance(items, list) else []:
                if not isinstance(item, dict):
                    continue
                number, left = int(item.get("id", 0)), max(0, int(item.get("seconds", 0)))
                moment = now + timedelta(seconds=left)
                label = str(item.get("label", ""))
                repeat = int(item.get("days") or 0) & 127
                is_timer = item.get("timer") is True
                alarm: dict[str, Any] = {"numero": number, "quando": self._when_text(moment), "rotulo": label}
                if repeat:
                    alarm["repete"] = _days_text(repeat)
                if is_timer:
                    alarm["timer"], alarm["falta"] = True, _left_text(left)
                    timers.append(number)
                alarms.append(alarm)
                day = f"{_WEEKDAYS[moment.weekday()]}, {moment.day} de {_MONTHS[moment.month - 1]}"
                rows.append(
                    {
                        "title": screen_text(label, 60) or ("Timer" if is_timer else "Alarme"),
                        "detail": (_days_text(repeat) if repeat else day).capitalize(),
                        "value": f"{moment.hour:02d}:{moment.minute:02d}",
                    }
                )
            if len(alarms) == 1 and timers:
                self._timer(timers[0])  # só um timer correndo: a contagem dele responde melhor que a lista
            else:
                self._show(
                    {"view": "list", "data": {"title": "Alarmes", "items": rows, "empty": "Não há alarmes marcados."}}
                )
            return {"alarmes": alarms}
        if name == "cancelar_alarme":
            removed = await self._device.call(ALARM_CANCEL, {"id": max(0, int(args.get("numero") or 0))})
            return {"ok": True, "cancelados": int(removed or 0)}
        days = _alarm_days(args.get("repetir"))
        if days is None:
            return {"erro": "Em 'repetir', use os dias: seg, ter, qua, qui, sex, sab, dom."}
        seconds = _alarm_seconds(args, now, days)
        if seconds is None:
            if days:
                return {"erro": "Para um alarme que se repete, informe o horário em 'quando', no formato HH:MM."}
            return {"erro": "Informe 'em_minutos' ou 'quando' no formato AAAA-MM-DDTHH:MM, num momento futuro."}
        if seconds > _MAX_ALARM_S:
            return {"erro": "O alarme pode ser marcado para no máximo 31 dias à frente."}
        label = " ".join(str(args.get("rotulo") or "").split())[:60]
        request: dict[str, Any] = {"seconds": seconds, "label": label}
        if days:
            request["days"] = days
        timer = not days and args.get("em_minutos") is not None and seconds <= _MAX_TIMER_S
        if timer:
            request["timer"] = True
        number = await self._device.call(ALARM_ADD, request)
        if not number:
            return {"erro": "A lista de alarmes está cheia (8). Cancele algum antes de criar outro."}
        result = {"ok": True, "numero": int(number), "quando": self._when_text(now + timedelta(seconds=seconds))}
        if days:
            result["repete"] = _days_text(days)
        if timer:
            result["contagem_na_tela"] = True
            self._timer(int(number))
        return result

    def _timer(self, number: int) -> None:
        """Contagem regressiva de um timer. Quem conta é a placa, então o cartão só existe no firmware Boxia."""
        self._card({"view": "timer", "data": {"id": number}}, None)

    # Economia de bateria

    async def _power_call(self, args: dict[str, Any]) -> dict[str, Any]:
        assert self._device is not None
        dim = _power_time(args.get("escurecer_apos_s"), _MIN_DIM_S, _MAX_DIM_S)
        off = _power_time(args.get("desligar_apos_min"), 1, _MAX_OFF_MIN)
        if dim is None or off is None:
            return {"erro": "Informe os tempos como números inteiros a partir de zero. Zero significa nunca."}
        saved = await self._device.call(POWER_SAVING, {"dim_seconds": dim, "off_minutes": off})
        if not isinstance(saved, dict):
            return {"erro": "A placa não informou a economia de bateria."}
        dim_now, off_now = int(saved.get("dim_seconds") or 0), int(saved.get("off_minutes") or 0)
        dim_text = _left_text(dim_now) if dim_now else ""
        off_text = _left_text(off_now * 60) if off_now else ""
        detail = "Parado, fora do carregador"
        self._show(
            {
                "view": "list",
                "data": {
                    "title": "Economia de bateria",
                    "items": [
                        {"title": "Tela escurece", "detail": detail, "value": dim_text or "Nunca"},
                        {"title": "Desliga sozinho", "detail": detail, "value": off_text or "Nunca"},
                    ],
                },
            }
        )
        return {
            "ok": True,
            "tela_escurece": f"depois de {dim_text} parado" if dim_text else "nunca",
            "desliga_sozinho": f"depois de {off_text} parado" if off_text else "nunca",
            "observacao": "Vale só fora do carregador. Com alarme ou timer marcado, o robô não desliga sozinho.",
            "como_mudar": "A pessoa pede por voz, por exemplo: 'desligue sozinho depois de 30 minutos parado', "
            "'nunca desligue sozinho' ou 'escureça a tela depois de 2 minutos'.",
        }

    async def _turn_off_call(self, args: dict[str, Any]) -> dict[str, Any]:
        """Desliga a placa. Com alarme marcado, primeiro avisa: desligada, ela não toca."""
        assert self._device is not None
        confirmed = args.get("confirmar") is True or str(args.get("confirmar")).strip().lower() in ("true", "sim")
        if not confirmed and self.has_alarms:
            items = await self._device.call(ALARM_LIST)
            waits = [max(0, int(i.get("seconds", 0))) for i in items if isinstance(i, dict)] if isinstance(items, list) else []
            if waits:
                now = datetime.now(ZoneInfo(self._timezone))
                count = "1 alarme marcado" if len(waits) == 1 else f"{len(waits)} alarmes marcados"
                return {
                    "desligado": False,
                    "aviso": f"Há {count}, e o próximo toca {self._when_text(now + timedelta(seconds=min(waits)))}. "
                    "Desligado, o robô não toca alarmes. Conte isso à pessoa e pergunte se ela quer desligar mesmo "
                    "assim. Só se ela confirmar, chame desligar_robo de novo com confirmar verdadeiro.",
                }
        await self._device.call(POWER_OFF)
        return {
            "ok": True,
            "instrucao": "O robô desliga assim que você terminar de falar. Despeça-se em uma frase curta e diga "
            "que ele volta pelo botão da placa.",
        }

    # Modo silencioso

    async def _silent_call(self, args: dict[str, Any]) -> dict[str, Any]:
        assert self._device is not None
        wanted = args.get("ativar")
        if wanted is None or wanted == "":
            enabled = -1  # só consulta
        else:
            enabled = int(wanted is True or str(wanted).strip().lower() in ("true", "sim", "1"))
        saved = await self._device.call(SILENT, {"enabled": enabled})
        if not isinstance(saved, dict) or not isinstance(saved.get("silent"), bool):
            return {"erro": "A placa não informou se o modo silencioso está ligado."}
        silent = saved["silent"]
        result: dict[str, Any] = {
            "ok": True,
            "silencioso": silent,
            "efeito": (
                "Os avisos de compromisso aparecem na tela sem tocar, e o relógio de repouso mostra o ícone de som "
                "desligado. Alarmes, timers e lembretes continuam tocando."
                if silent
                else "Os avisos de compromisso voltam a tocar."
            ),
        }
        if saved.get("touch") is True:  # numa placa sem toque, o robô não ensina um gesto que ela não tem
            result["pelo_toque"] = (
                "Também dá para trocar com o dedo: segurar o relógio de repouso até aparecer o menu e tocar em "
                "Silencioso."
            )
        return result

    # Relógio de repouso

    async def _clock_call(self, args: dict[str, Any]) -> dict[str, Any]:
        assert self._device is not None
        face = _clock_option(args.get("mostrador"), CLOCK_FACES)
        background = _clock_option(args.get("fundo"), CLOCK_BACKGROUNDS)
        if face is None or background is None:
            return {
                "erro": f"Opção desconhecida. Mostradores: {', '.join(CLOCK_FACES)}. "
                f"Fundos: {', '.join(CLOCK_BACKGROUNDS)}."
            }
        saved = await self._device.call(CLOCK_STYLE, {"face": face, "background": background})
        if not isinstance(saved, dict):
            return {"erro": "A placa não informou a aparência do relógio."}
        result: dict[str, Any] = {}
        if saved.get("background") in ("foto", "foto_2") and saved.get("photo") is False:
            result["aviso"] = (
                "O fundo de foto ficou escolhido, mas a placa ainda não tem a foto. Ela busca a imagem na ponte "
                "cerca de meio minuto depois do fim da conversa. Se a foto não aparecer, falta colocar um arquivo "
                "chamado fundo, ou fundo2 para a segunda foto (JPG, PNG ou WebP) na pasta fotos da ponte. Até lá o relógio usa as cores do tema."
            )
        if saved.get("touch") is True:  # numa placa sem toque, o robô não ensina um gesto que ela não tem
            result["pelo_toque"] = (
                "Também dá para trocar com o dedo: segurar o relógio de repouso até aparecer o menu, tocar em "
                "Aparência, arrastar para os lados (mostrador) ou para cima e para baixo (fundo) e tocar para "
                "concluir."
            )
        return {
            **result,
            "ok": True,
            "mostrador": str(saved.get("face", "")),
            "fundo": str(saved.get("background", "")),
            "mostradores": list(CLOCK_FACES),
            "fundos": list(CLOCK_BACKGROUNDS),
            "observacao": "A prévia aparece na tela por alguns segundos. O relógio de repouso volta quando o robô "
            "fica parado.",
        }

    # Cotação

    async def _quote_call(self, args: dict[str, Any]) -> dict[str, Any]:
        base = currency_code(args.get("de"))
        target = currency_code(args.get("para") or "BRL")
        if base is None or target is None:
            return {"erro": "Informe as moedas pelo código de três letras, como USD, EUR ou BTC."}
        amount = amount_of(args.get("valor", 1))
        try:
            quote = await self._quotes.quote(base, target)
        except QuoteError as exc:
            return {"erro": str(exc)}
        self._show({"view": "value", "data": quote_view(quote, amount, self._timezone)})
        return quote_result(quote, amount, self._timezone)

    # Pesquisa

    async def _search_call(self, question: str) -> dict[str, Any]:
        assert self._search is not None
        try:
            found = await self._search.search(question, now_text(self._timezone))
        except SearchError as exc:
            return {"erro": str(exc)}
        if found.card is not None:
            self._show(found.card)
        return {"resposta": found.answer, "origem": "pesquisa na internet feita agora"}

    def _show(self, card: Card) -> None:
        """Mostra um cartão genérico (placar, valor, lista ou texto): nativo, ou em imagem onde não houver."""
        native = dict(card)
        if card.get("view") in ("list", "text"):
            native["duration_ms"] = _READING_MS
        self._card(native, cards.renderer(card))

    def _level(self, kind: str, value: int) -> None:
        """Barra arrastável de volume ou brilho. Só existe no firmware Boxia, por isso não tem imagem."""
        self._card({"view": "level", "data": {"kind": kind, "value": value}, "duration_ms": _LEVEL_MS}, None)

    def _card(self, native: dict[str, Any], render: Render | None) -> None:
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

    # Sol

    async def sun_times(self) -> tuple[int, int] | None:
        """Nascer e pôr do sol de hoje na cidade padrão, em minutos desde a meia-noite local."""
        try:
            city = await self._where()
            if not city:
                return None
            key = (city.lower(), datetime.now(ZoneInfo(self._timezone)).date().isoformat())
            if key in _SUN_CACHE:
                return _SUN_CACHE[key]
            async with aiohttp.ClientSession(timeout=_TIMEOUT) as http:
                async with http.get(_GEOCODING, params={"name": city, "count": 1, "language": "pt"}) as r:
                    found = (await r.json()).get("results") or []
                if not found:
                    return None
                params = {
                    "latitude": found[0]["latitude"],
                    "longitude": found[0]["longitude"],
                    "daily": "sunrise,sunset",
                    "timezone": self._timezone,
                    "forecast_days": 1,
                }
                async with http.get(_FORECAST, params=params) as r:
                    daily = (await r.json())["daily"]
            times = (_minutes(daily["sunrise"][0]), _minutes(daily["sunset"][0]))
            if len(_SUN_CACHE) >= 32:
                _SUN_CACHE.clear()
            _SUN_CACHE[key] = times
            return times
        except Exception as exc:  # noqa: BLE001 (sem os horários, vale o padrão de 6h às 18h)
            log.warning("Não foi possível obter o nascer e o pôr do sol (%s).", type(exc).__name__)
            return None

    # Clima

    async def weather_now(self) -> dict[str, Any] | None:
        """Tempo de agora na cidade padrão, no formato da tela de repouso. None se não der para saber."""
        try:
            city = await self._where()
            if not city:
                return None
            weather = await self._weather(city)
            if "erro" in weather:
                return None
            view = _weather_view(weather, datetime.now(ZoneInfo(self._timezone)))
            return {"temp": view["temp"], "desc": screen_text(view["desc"], 40), "icon": view["icon"]}
        except Exception as exc:  # noqa: BLE001 (sem o clima, a tela de repouso mostra só o relógio)
            log.warning("Não foi possível obter o clima para a tela de repouso (%s).", type(exc).__name__)
            return None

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
