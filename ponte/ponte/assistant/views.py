"""Dados dos cartões genéricos da tela: valor, lista, texto e placar.

Quem preenche esses cartões é uma ferramenta ou um modelo (o provedor de pesquisa). O que chega é
tratado como dado: aqui ele é conferido, cortado no tamanho da tela e convertido no formato que a
placa desenha (firmware/README.md, "Protocolo das telas"). O que não tiver o essencial vira None, e
a resposta falada segue sem cartão.

Um cartão é {"view": "value" | "list" | "text" | "score", "data": {...}}.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from typing import Any

Card = dict[str, Any]

MAX_ITEMS = 12
_MAX_TEXT = 600
_MAX_NUMBER = 14
_TIME = re.compile(r"^\d{1,2}:\d{2}$")
# Símbolo ou texto antes do número, o número (com sinal e separadores) e o que vem depois.
_NUMBER = re.compile(r"^([^\d+\-]*)([+\-]?\d[\d.,:/]*)(.*)$")
_TRENDS = {"alta": "up", "subiu": "up", "up": "up", "baixa": "down", "queda": "down", "caiu": "down", "down": "down"}

# A fonte de texto da placa cobre o Latin-1. Os sinais tipográficos mais comuns ganham um
# equivalente; o resto perde o acento ou é descartado, para não virar um buraco na tela.
_REPLACE = str.maketrans(
    {
        "“": '"', "”": '"', "„": '"', "‘": "'", "’": "'", "‚": "'", "–": "-", "—": "-", "−": "-",
        "…": "...", "•": "-", "→": ">", "€": "EUR", "₿": "BTC",
    }
)  # fmt: skip


def _on_font(char: str) -> bool:
    return " " <= char <= "~" or "¡" <= char <= "ÿ"


def screen_text(value: Any, limit: int) -> str:
    """Texto pronto para a tela: uma linha só, com os caracteres que a fonte tem, cortado em `limit`."""
    raw = "" if value is None or isinstance(value, bool) else str(value)
    kept: list[str] = []
    for char in " ".join(raw.translate(_REPLACE).split()):
        if _on_font(char):
            kept.append(char)
        else:
            kept.extend(part for part in unicodedata.normalize("NFKD", char) if _on_font(part))
    text = " ".join("".join(kept).split())
    return text if len(text) <= limit else text[: limit - 3].rstrip() + "..."


def number_text(value: float, decimals: int | None = None) -> str:
    """Número no formato brasileiro, como 1.234,56. Sem `decimals`, as casas seguem o tamanho do número."""
    if decimals is None:
        size = abs(value)
        if float(value).is_integer() or size >= 10000:
            decimals = 0
        else:
            decimals = 2 if size >= 1 else 4 if size >= 0.01 else 6
    return f"{value:,.{decimals}f}".translate(str.maketrans(",.", ".,"))


def _goals(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return int(value) if 0 <= value <= 199 else None


def score_view(raw: Any) -> dict[str, Any] | None:
    """Placar de um jogo. None se faltar um time, ou se não houver gols nem horário."""
    if not isinstance(raw, dict):
        return None
    home, away = screen_text(raw.get("casa"), 28), screen_text(raw.get("fora"), 28)
    if not home or not away:
        return None
    view: dict[str, Any] = {
        "league": screen_text(raw.get("campeonato"), 30),
        "status": screen_text(raw.get("situacao"), 26),
        "home": home,
        "away": away,
        "note": screen_text(raw.get("detalhe"), 30),
    }
    home_goals, away_goals = _goals(raw.get("gols_casa")), _goals(raw.get("gols_fora"))
    kickoff = str(raw.get("horario") or "").strip()
    if home_goals is not None and away_goals is not None:
        view["home_score"], view["away_score"] = home_goals, away_goals
    elif _TIME.match(kickoff):
        hour, minute = kickoff.split(":")
        view["time"] = f"{int(hour):02d}:{minute}"
    else:
        return None  # sem placar nem horário não há o que mostrar em destaque
    return view


def value_view(raw: Any) -> dict[str, Any] | None:
    """Um número em destaque, com símbolo ou unidade, variação e nota. None se não houver número.

    O número vai sozinho em `value`, porque a fonte grande da placa só tem dígitos e sinais. O que
    vier junto dele ("R$ 5,66", "8.849 m") é separado em `prefix` e `suffix`.
    """
    if not isinstance(raw, dict):
        return None
    amount = raw.get("valor")
    if isinstance(amount, bool):
        return None
    if isinstance(amount, (int, float)):
        prefix, number, suffix = "", number_text(float(amount)), ""
    else:
        match = _NUMBER.match(screen_text(amount, 40))
        if match is None:
            return None
        prefix, number, suffix = (part.strip() for part in match.groups())
        number = number.rstrip(".,:/")
    unit = screen_text(raw.get("unidade"), 12)
    if unit.endswith("$") or unit in ("£", "¥"):
        prefix = unit
    elif unit:
        suffix = unit
    if suffix == "%":  # a fonte grande tem o sinal de porcentagem
        number, suffix = number + "%", ""
    if not number or len(number) > _MAX_NUMBER:
        return None
    change = screen_text(raw.get("variacao"), 24)
    trend = _TRENDS.get(str(raw.get("tendencia") or "").strip().lower(), "")
    if not trend and change[:1] in ("+", "-"):
        trend = "up" if change[0] == "+" else "down"
    return {
        "title": screen_text(raw.get("titulo"), 30),
        "value": number,
        "prefix": prefix[:6],
        "suffix": suffix[:12],
        "change": change,
        "trend": trend,
        "note": screen_text(raw.get("detalhe"), 60),
    }


def list_view(raw: Any) -> dict[str, Any] | None:
    """Lista de itens: título e, opcionais, um detalhe e um valor curto à direita. None se ficar vazia."""
    if not isinstance(raw, dict) or not isinstance(raw.get("itens"), list):
        return None
    items: list[dict[str, str]] = []
    for entry in raw["itens"]:
        if isinstance(entry, dict):
            item = {
                "title": screen_text(entry.get("titulo"), 80),
                "detail": screen_text(entry.get("detalhe"), 80),
                "value": screen_text(entry.get("valor"), 10),
            }
        elif isinstance(entry, (str, int, float)):
            item = {"title": screen_text(entry, 80)}
        else:
            continue
        if item["title"]:
            items.append({key: text for key, text in item.items() if text})
        if len(items) == MAX_ITEMS:
            break
    if not items:
        return None
    return {"title": screen_text(raw.get("titulo"), 30) or "Lista", "ordered": raw.get("numerada") is True, "items": items}


def text_view(raw: Any) -> dict[str, Any] | None:
    """Um texto para ler, com título opcional. None se não houver texto."""
    if not isinstance(raw, dict):
        return None
    text = screen_text(raw.get("texto"), _MAX_TEXT)
    if not text:
        return None
    return {"title": screen_text(raw.get("titulo"), 30), "text": text}


_KINDS: dict[str, tuple[str, Callable[[Any], dict[str, Any] | None]]] = {
    "placar": ("score", score_view),
    "valor": ("value", value_view),
    "lista": ("list", list_view),
    "texto": ("text", text_view),
}


def card_view(raw: Any) -> Card | None:
    """Converte o campo "cartao" da pesquisa num cartão da tela, conforme o "tipo". None se não servir."""
    if not isinstance(raw, dict):
        return None
    kind = _KINDS.get(str(raw.get("tipo") or "").strip().lower())
    if kind is None:
        return None
    data = kind[1](raw)
    return None if data is None else {"view": kind[0], "data": data}
