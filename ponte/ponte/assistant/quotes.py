"""Cotação de moedas e criptomoedas, para a ferramenta `cotacao`.

A fonte é a AwesomeAPI (https://docs.awesomeapi.com.br/api-de-moedas), gratuita e sem chave: só os
códigos das duas moedas são enviados. Ela traz a cotação e a variação do dia. O câmbio acompanha o
mercado, que fecha à noite e no fim de semana, então a resposta diz de quando é a cotação.

É uma fonte só, de propósito. Se ela não tiver o par pedido ou estiver fora do ar, o erro orienta o
modelo a usar a pesquisa na internet.
"""

from __future__ import annotations

import logging
import re
import time
import unicodedata
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

import aiohttp

from .views import number_text, screen_text

log = logging.getLogger(__name__)

SOURCE = "AwesomeAPI"
_URL = "https://economia.awesomeapi.com.br/json/last/{pair}"
_TIMEOUT = aiohttp.ClientTimeout(total=8)
_CACHE_S = 60  # a mesma cotação pedida em seguida não gera outra consulta
_MAX_CACHE = 32
_CODE = re.compile(r"^[A-Z]{3,5}$")
_MAX_AMOUNT = 1e12

SYMBOLS = {"BRL": "R$", "USD": "US$", "GBP": "£", "JPY": "¥"}
# Como a moeda costuma ser dita. O modelo às vezes manda o nome no lugar do código.
_ALIASES = {
    "real": "BRL", "reais": "BRL", "dolar": "USD", "dolares": "USD", "dolar americano": "USD",
    "euro": "EUR", "euros": "EUR", "libra": "GBP", "libras": "GBP", "libra esterlina": "GBP",
    "iene": "JPY", "ienes": "JPY", "peso argentino": "ARS", "pesos argentinos": "ARS",
    "dolar canadense": "CAD", "dolar australiano": "AUD", "franco suico": "CHF", "yuan": "CNY",
    "bitcoin": "BTC", "bitcoins": "BTC", "ethereum": "ETH", "ether": "ETH",
}  # fmt: skip


class QuoteError(Exception):
    """A cotação não pôde ser obtida. A mensagem é para o modelo explicar à pessoa."""


@dataclass(frozen=True)
class Quote:
    base: str
    target: str
    name: str  # nome da moeda de origem, como "Dólar americano"
    target_name: str
    price: float  # quanto vale uma unidade de `base`, em `target`
    change_pct: float | None  # variação do dia
    updated: datetime | None

    def inverted(self) -> Quote:
        """A mesma cotação no sentido contrário, para quando a fonte só tem o par invertido."""
        change = None if self.change_pct is None else (1 / (1 + self.change_pct / 100) - 1) * 100
        return replace(
            self,
            base=self.target,
            target=self.base,
            name=self.target_name,
            target_name=self.name,
            price=1 / self.price,
            change_pct=change,
        )


def currency_code(value: Any) -> str | None:
    """Código da moeda (USD, BRL, BTC) a partir do código ou do nome. None se não for reconhecida."""
    text = " ".join(str(value or "").split())
    plain = "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c))
    if plain in _ALIASES:
        return _ALIASES[plain]
    return text.upper() if _CODE.match(text.upper()) else None


def parse_quote(data: Any, base: str, target: str) -> Quote:
    """Lê a resposta da AwesomeAPI: {"USDBRL": {"name": ..., "bid": ..., "pctChange": ..., "timestamp": ...}}."""
    entry = data.get(base + target) if isinstance(data, dict) else None
    if not isinstance(entry, dict):
        raise QuoteError("A fonte de cotações devolveu uma resposta inesperada. Pesquise na internet.")
    try:
        price = float(entry["bid"])
    except (TypeError, KeyError, ValueError):
        raise QuoteError("A fonte de cotações devolveu uma resposta inesperada. Pesquise na internet.") from None
    if not price > 0:
        raise QuoteError("A fonte de cotações devolveu um valor inválido. Pesquise na internet.")
    try:
        change: float | None = float(entry["pctChange"])
    except (TypeError, KeyError, ValueError):
        change = None
    try:
        updated: datetime | None = datetime.fromtimestamp(int(entry["timestamp"]), UTC)
    except (TypeError, KeyError, ValueError, OverflowError, OSError):
        updated = None
    names = [screen_text(part, 30).capitalize() for part in str(entry.get("name") or "").split("/")]
    name = names[0] or base
    target_name = names[1] if len(names) > 1 and names[1] else target
    return Quote(base, target, name, target_name, price, change, updated)


def _decimals(value: float) -> int:
    size = abs(value)
    return 0 if size >= 10000 else 2 if size >= 1 else 4 if size >= 0.01 else 6


def money_parts(value: float, code: str) -> tuple[str, str, str]:
    """Símbolo, número e unidade de um valor em dinheiro: ("R$", "5,70", "") ou ("", "0,92", "EUR")."""
    symbol = SYMBOLS.get(code, "")
    return symbol, number_text(value, _decimals(value)), "" if symbol else code


def money_text(value: float, code: str) -> str:
    return " ".join(part for part in money_parts(value, code) if part)


def amount_of(value: Any) -> float:
    """Quantia a converter. O que não for um número positivo vale 1."""
    if isinstance(value, bool):
        return 1.0
    try:
        amount = float(value)
    except (TypeError, ValueError):
        return 1.0
    return amount if 0 < amount <= _MAX_AMOUNT else 1.0


def _when(updated: datetime | None, timezone: str) -> str:
    """'às 14:32' para hoje, 'em 04/12 às 19:07' para outro dia. Vazio se a fonte não informou."""
    if updated is None:
        return ""
    local = updated.astimezone(ZoneInfo(timezone))
    clock = f"às {local.hour:02d}:{local.minute:02d}"
    if local.date() == datetime.now(ZoneInfo(timezone)).date():
        return clock
    return f"em {local.day:02d}/{local.month:02d} {clock}"


def _change_text(quote: Quote) -> str:
    return "" if quote.change_pct is None else f"{quote.change_pct:+.2f}%".replace(".", ",")


def quote_result(quote: Quote, amount: float, timezone: str) -> dict[str, Any]:
    """O que o modelo recebe: valores já escritos como se fala no Brasil."""
    result: dict[str, Any] = {
        "moeda": quote.name,
        "cotacao": f"1 {quote.base} = {money_text(quote.price, quote.target)}",
        "fonte": SOURCE,
    }
    if amount != 1:
        result["convertido"] = f"{number_text(amount)} {quote.base} = {money_text(quote.price * amount, quote.target)}"
    if quote.change_pct is not None:
        result["variacao_no_dia"] = _change_text(quote)
    when = _when(quote.updated, timezone)
    if when:
        result["atualizado"] = when
    return result


def quote_view(quote: Quote, amount: float, timezone: str) -> dict[str, Any]:
    """Dados do cartão `value`: a cotação (ou o valor convertido) em destaque, com a variação do dia."""
    prefix, number, suffix = money_parts(quote.price * amount, quote.target)
    change = _change_text(quote)
    trend = ""
    if quote.change_pct is not None and abs(quote.change_pct) >= 0.005:
        trend = "up" if quote.change_pct > 0 else "down"
    when = _when(quote.updated, timezone)
    if amount == 1:
        title, note = quote.name, f"Atualizado {when}" if when else ""
    else:
        title = f"{number_text(amount)} {quote.base}"
        note = f"1 {quote.base} = {money_text(quote.price, quote.target)}"
    return {
        "title": screen_text(title, 30),
        "value": number,
        "prefix": prefix,
        "suffix": suffix,
        "change": f"{change} no dia" if change else "",
        "trend": trend,
        "note": note,
    }


class Quotes:
    """Consulta as cotações, com um cache curto. Uma instância serve a todas as conversas."""

    def __init__(self) -> None:
        self._cache: dict[tuple[str, str], tuple[float, Quote]] = {}

    async def quote(self, base: str, target: str) -> Quote:
        if base == target:
            raise QuoteError("As duas moedas são a mesma. Pergunte para qual moeda a pessoa quer converter.")
        cached = self._cache.get((base, target))
        if cached is not None and time.monotonic() - cached[0] < _CACHE_S:
            return cached[1]
        try:
            quote = await self._fetch(base, target)
            if quote is None:  # a fonte pode ter só o par no sentido contrário
                inverse = await self._fetch(target, base)
                quote = None if inverse is None else inverse.inverted()
        except (aiohttp.ClientError, TimeoutError, ValueError) as exc:
            log.warning("A consulta de cotação falhou: %s", type(exc).__name__)
            raise QuoteError("A fonte de cotações não respondeu agora. Pesquise na internet.") from None
        if quote is None:
            raise QuoteError(f"A fonte de cotações não tem o par {base}/{target}. Pesquise na internet.")
        while len(self._cache) >= _MAX_CACHE:
            del self._cache[next(iter(self._cache))]
        self._cache[(base, target)] = (time.monotonic(), quote)
        return quote

    async def _fetch(self, base: str, target: str) -> Quote | None:
        """Cotação de um par. None quando a fonte não tem esse par."""
        async with aiohttp.ClientSession(timeout=_TIMEOUT) as http:
            async with http.get(_URL.format(pair=f"{base}-{target}")) as response:
                if response.status == 404:
                    return None
                if response.status != 200:
                    log.warning("A fonte de cotações respondeu HTTP %s.", response.status)
                    raise QuoteError("A fonte de cotações não respondeu agora. Pesquise na internet.")
                data = await response.json(content_type=None)
        return parse_quote(data, base, target)
