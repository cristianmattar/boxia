"""Cartões mostrados na tela da placa: relógio, clima, agenda, placar, valor, lista e texto.

Como o firmware XiaoZhi (v2.4.2, estilo padrão) mostra a imagem de self.screen.preview_image:
- sempre com metade da largura da tela (120 px numa tela de 240), centralizada, no lugar do emoji;
- por 5 segundos (a sessão reenvia enquanto o robô fala).

Por isso os cartões são desenhados já em 120 px de largura, sem escala e nítidos, com fundo
transparente sobre o fundo da placa e cores do tema dela (claro ou escuro).
"""

from __future__ import annotations

import io
import math
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

Color = tuple[int, int, int]


@dataclass(frozen=True)
class Palette:
    text: Color
    muted: Color
    accent: Color
    sun: Color
    cloud: Color
    cloud_back: Color
    moon: Color
    rain: Color
    bolt: Color
    up: Color
    down: Color


LIGHT = Palette(
    text=(31, 41, 55), muted=(100, 110, 125), accent=(2, 132, 199), sun=(245, 158, 11),
    cloud=(148, 163, 184), cloud_back=(100, 116, 139), moon=(100, 116, 139), rain=(14, 165, 233), bolt=(234, 179, 8),
    up=(21, 128, 61), down=(185, 28, 28),
)
DARK = Palette(
    text=(240, 244, 250), muted=(156, 166, 180), accent=(79, 195, 247), sun=(255, 202, 40),
    cloud=(207, 216, 220), cloud_back=(144, 164, 174), moon=(236, 239, 241), rain=(79, 195, 247), bolt=(255, 213, 79),
    up=(74, 222, 128), down=(248, 113, 113),
)

CARD_WIDTH = 120  # metade da tela de 240 px: o tamanho em que o firmware mostra a imagem

_FONT_DIRS = (Path("/usr/share/fonts/truetype/dejavu"), Path("/usr/share/fonts/dejavu"))
_WEEKDAYS = ("Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo")
_MONTHS = ("jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez")

Font = ImageFont.FreeTypeFont | ImageFont.ImageFont


def palette(theme: str) -> Palette:
    return DARK if theme == "dark" else LIGHT


def card_width(screen_width: int) -> int:
    """Largura em que o firmware mostra a imagem: metade da tela."""
    # A largura vem da placa: limitada, para um valor absurdo não virar uma imagem gigante.
    return min(240, max(80, screen_width // 2))


@lru_cache(maxsize=32)
def _font(size: int, bold: bool = False) -> Font:
    name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    for folder in _FONT_DIRS:
        if (folder / name).exists():
            return ImageFont.truetype(str(folder / name), size)
    return ImageFont.load_default(size)


def _canvas(width: int, height: int) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    return image, ImageDraw.Draw(image)


def _png(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


def _fit(draw: ImageDraw.ImageDraw, text: str, font: Font, max_width: float) -> str:
    """Corta o texto com reticências para caber na largura."""
    if draw.textlength(text, font=font) <= max_width:
        return text
    while text and draw.textlength(text + "…", font=font) > max_width:
        text = text[:-1]
    return text.rstrip() + "…"


def _wrap(draw: ImageDraw.ImageDraw, text: str, font: Font, max_width: float, max_lines: int = 2) -> list[str]:
    """Quebra o texto em até max_lines linhas; a última leva reticências se não couber."""
    lines: list[str] = []
    words = text.split()
    while words and len(lines) < max_lines:
        line = words.pop(0)
        while words and draw.textlength(f"{line} {words[0]}", font=font) <= max_width:
            line = f"{line} {words.pop(0)}"
        lines.append(line)
    if words:
        lines[-1] = _fit(draw, f"{lines[-1]} {' '.join(words)}", font, max_width)
    return [_fit(draw, line, font, max_width) for line in lines]


def _center(draw: ImageDraw.ImageDraw, width: int, y: float, text: str, font: Font, fill: Color) -> None:
    draw.text(((width - draw.textlength(text, font=font)) / 2, y), text, font=font, fill=fill)


def _biggest(draw: ImageDraw.ImageDraw, text: str, max_width: float, start: int, bold: bool = True) -> Font:
    """Maior fonte (a partir de start) em que o texto cabe na largura."""
    size = start
    while size > 10 and draw.textlength(text, font=_font(size, bold)) > max_width:
        size -= 1
    return _font(size, bold)


# Relógio


def clock_card(now: datetime, width: int = CARD_WIDTH, theme: str = "light") -> bytes:
    p = palette(theme)
    s = width / CARD_WIDTH
    image, draw = _canvas(width, round(104 * s))
    _center(draw, width, 4 * s, _WEEKDAYS[now.weekday()], _font(round(15 * s)), p.muted)
    clock = f"{now.hour:02d}:{now.minute:02d}"
    _center(draw, width, 26 * s, clock, _biggest(draw, clock, width - 4 * s, round(44 * s)), p.text)
    _center(draw, width, 80 * s, f"{now.day} de {_MONTHS[now.month - 1]}", _font(round(15 * s)), p.text)
    return _png(image)


# Clima


def icon_kind(code: int, night: bool) -> str:
    """Tipo de ícone para o código de tempo da OMS: sun, moon, sun_cloud, cloud, fog, rain, snow, storm."""
    if code in (0, 1):
        return "moon" if night else "sun"
    if code == 2:
        return "moon_cloud" if night else "sun_cloud"
    if code == 3:
        return "cloud"
    if code in (45, 48):
        return "fog"
    if code in (71, 73, 75, 77, 85, 86):
        return "snow"
    if code >= 95:
        return "storm"
    return "rain"


def _cloud(draw: ImageDraw.ImageDraw, x: float, y: float, w: float, color: Color) -> None:
    h = w * 0.5
    draw.ellipse([x, y + h * 0.35, x + w * 0.45, y + h], fill=color)
    draw.ellipse([x + w * 0.22, y, x + w * 0.75, y + h * 0.9], fill=color)
    draw.ellipse([x + w * 0.5, y + h * 0.25, x + w, y + h], fill=color)
    draw.rectangle([x + w * 0.2, y + h * 0.6, x + w * 0.8, y + h], fill=color)


def _sun(draw: ImageDraw.ImageDraw, cx: float, cy: float, r: float, p: Palette) -> None:
    for i in range(8):
        a = math.pi / 4 * i
        draw.line(
            [(cx + math.cos(a) * r * 1.35, cy + math.sin(a) * r * 1.35), (cx + math.cos(a) * r * 1.75, cy + math.sin(a) * r * 1.75)],
            fill=p.sun,
            width=max(2, round(r * 0.18)),
        )
    draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=p.sun)


def _moon(image: Image.Image, cx: float, cy: float, r: float, p: Palette) -> None:
    """Lua crescente recortada por máscara, preservando o fundo transparente."""
    size = round(r * 2) + 2
    mask = Image.new("L", (size, size), 0)
    m = ImageDraw.Draw(mask)
    m.ellipse([1, 1, size - 1, size - 1], fill=255)
    m.ellipse([size * 0.32, -size * 0.05, size * 1.25, size * 0.82], fill=0)
    image.paste((*p.moon, 255), (round(cx - r), round(cy - r)), mask)


def _weather_icon(image: Image.Image, kind: str, x: float, y: float, size: float, p: Palette) -> None:
    draw = ImageDraw.Draw(image)
    if kind == "sun":
        _sun(draw, x + size / 2, y + size / 2, size * 0.26, p)
    elif kind == "moon":
        _moon(image, x + size / 2, y + size / 2, size * 0.32, p)
    elif kind in ("sun_cloud", "moon_cloud"):
        if kind == "sun_cloud":
            _sun(draw, x + size * 0.38, y + size * 0.36, size * 0.2, p)
        else:
            _moon(image, x + size * 0.38, y + size * 0.36, size * 0.24, p)
        _cloud(ImageDraw.Draw(image), x + size * 0.18, y + size * 0.42, size * 0.78, p.cloud)
    elif kind == "cloud":
        _cloud(draw, x + size * 0.02, y + size * 0.12, size * 0.6, p.cloud_back)
        _cloud(draw, x + size * 0.12, y + size * 0.3, size * 0.85, p.cloud)
    elif kind == "fog":
        for i in range(4):
            yy = y + size * (0.3 + i * 0.14)
            draw.rounded_rectangle([x + size * 0.12, yy, x + size * 0.88, yy + size * 0.06], radius=3, fill=p.cloud)
    else:
        _cloud(draw, x + size * 0.08, y + size * 0.1, size * 0.84, p.cloud)
        base = y + size * 0.62
        if kind == "storm":
            bolt = [(0.52, 0.0), (0.38, 0.2), (0.5, 0.2), (0.42, 0.38), (0.62, 0.14), (0.5, 0.14), (0.58, 0.0)]
            draw.polygon([(x + size * px, base + size * py) for px, py in bolt], fill=p.bolt)
        elif kind == "snow":
            for i in range(3):
                cx, cy = x + size * (0.3 + i * 0.2), base + size * (0.12 + (i % 2) * 0.1)
                draw.ellipse([cx - 3, cy - 3, cx + 3, cy + 3], fill=p.cloud_back)
        else:
            for i in range(3):
                cx = x + size * (0.32 + i * 0.18)
                draw.line([(cx, base + size * 0.06), (cx - size * 0.06, base + size * 0.26)], fill=p.rain, width=max(2, round(size * 0.05)))


def weather_card(data: dict[str, Any], now: datetime, width: int = CARD_WIDTH, theme: str = "light") -> bytes:
    p = palette(theme)
    s = width / CARD_WIDTH
    image, draw = _canvas(width, round(164 * s))
    current = data["agora"]
    city = str(data.get("cidade", "")).split(",")[0]
    _center(draw, width, 0, _fit(draw, city, _font(round(12 * s)), width - 4 * s), _font(round(12 * s)), p.muted)

    night = now.hour >= 18 or now.hour < 6
    icon = 58 * s
    _weather_icon(image, icon_kind(int(current.get("codigo", 3)), night), (width - icon) / 2, 16 * s, icon, p)
    draw = ImageDraw.Draw(image)
    temperature = f"{current['temperatura_c']}°"
    _center(draw, width, 74 * s, temperature, _font(round(34 * s), bold=True), p.text)
    small = _font(round(12 * s))
    for i, line in enumerate(_wrap(draw, str(current["tempo"]).capitalize(), small, width - 4 * s)):
        _center(draw, width, (114 + i * 14) * s, line, small, p.muted)

    today = (data.get("previsao") or [None])[0]
    if today:
        bold = _font(round(12 * s), bold=True)
        summary = f"{today['minima_c']}° / {today['maxima_c']}°"
        rain = today.get("chance_de_chuva_pct")
        if rain is not None:
            summary += f"   {rain}%"
        text_w = draw.textlength(summary, font=bold) + (10 * s if rain is not None else 0)
        x = (width - text_w) / 2
        if rain is not None:
            dot_x = x + draw.textlength(summary[: summary.rindex(" ") + 1], font=bold)
            draw.ellipse([dot_x - 2 * s, 152 * s, dot_x + 5 * s, 159 * s], fill=p.rain)
            draw.text((x, 148 * s), summary[: summary.rindex(" ")], font=bold, fill=p.text)
            draw.text((dot_x + 8 * s, 148 * s), f"{rain}%", font=bold, fill=p.muted)
        else:
            draw.text((x, 148 * s), summary, font=bold, fill=p.text)
    return _png(image)


# Agenda


def _header(draw: ImageDraw.ImageDraw, title: str, width: int, s: float, p: Palette) -> None:
    """Título do cartão, com o traço de destaque embaixo."""
    font = _font(round(15 * s), bold=True)
    draw.text((2 * s, 0), _fit(draw, title, font, width - 4 * s), font=font, fill=p.text)
    draw.rounded_rectangle([2 * s, 21 * s, 22 * s, 23 * s], radius=1, fill=p.accent)


def agenda_card(title: str, events: list[dict[str, Any]], width: int = CARD_WIDTH, theme: str = "light") -> bytes:
    p = palette(theme)
    s = width / CARD_WIDTH
    image, draw = _canvas(width, round(170 * s))
    _header(draw, title, width, s, p)
    if not events:
        font = _font(round(12 * s))
        lines = _wrap(draw, "Você não tem compromissos neste período.", font, width - 8 * s, max_lines=4)
        for i, line in enumerate(lines):
            _center(draw, width, (62 + i * 15) * s, line, font, p.muted)
        return _png(image)
    time_font, title_font = _font(round(12 * s), bold=True), _font(round(12 * s))
    shown = events[:3]
    for i, event in enumerate(shown):
        y = (30 + i * 42) * s
        draw.text((2 * s, y), str(event.get("inicio", "")), font=time_font, fill=p.accent)
        for j, line in enumerate(_wrap(draw, str(event.get("titulo", "")), title_font, width - 4 * s)):
            draw.text((2 * s, y + (14 + j * 13) * s), line, font=title_font, fill=p.text)
    if len(events) > len(shown):
        more = len(events) - len(shown)
        label = "mais 1 compromisso" if more == 1 else f"mais {more} compromissos"
        draw.text((2 * s, 158 * s), label, font=_font(round(10 * s)), fill=p.muted)
    return _png(image)


# Placar


def score_card(view: dict[str, Any], width: int = CARD_WIDTH, theme: str = "light") -> bytes:
    """Placar de um jogo: campeonato, situação e um time por linha, com os gols à direita.

    O nome ocupa a linha inteira, para não ser cortado. Sem placar, mostra o horário do jogo.
    """
    p = palette(theme)
    s = width / CARD_WIDTH
    image, draw = _canvas(width, round(112 * s))
    small = _font(round(11 * s))
    _center(draw, width, 1 * s, _fit(draw, str(view.get("league", "")), small, width - 4 * s), small, p.muted)
    _center(draw, width, 15 * s, _fit(draw, str(view.get("status", "")), small, width - 4 * s), small, p.accent)
    home, away = str(view.get("home", "")), str(view.get("away", ""))
    if "home_score" not in view:
        kickoff = str(view.get("time", ""))
        _center(draw, width, 30 * s, kickoff, _biggest(draw, kickoff, width - 8 * s, round(40 * s)), p.text)
        for row, line in enumerate(_wrap(draw, f"{home} x {away}", small, width - 4 * s)):
            _center(draw, width, (80 + row * 14) * s, line, small, p.text)
        return _png(image)
    big = _font(round(28 * s), bold=True)
    goals = (int(view["home_score"]), int(view["away_score"]))
    for row, team in enumerate((home, away)):
        y = (34 + row * 38) * s
        color = p.muted if goals[row] < goals[1 - row] else p.text  # quem está atrás fica mais apagado
        number = str(goals[row])
        number_width = draw.textlength(number, font=big)
        draw.text((width - 3 * s - number_width, y), number, font=big, fill=color)
        lines = _wrap(draw, team, small, width - 10 * s - number_width)
        top = y + (34 * s - len(lines) * 13 * s) / 2
        for index, line in enumerate(lines):
            draw.text((3 * s, top + index * 13 * s), line, font=small, fill=color)
    return _png(image)


# Cartões genéricos: valor, lista e texto. Recebem os dados no formato da tela nativa (views.py).


def value_card(view: dict[str, Any], width: int = CARD_WIDTH, theme: str = "light") -> bytes:
    """Um número em destaque, com o símbolo ou a unidade em letra pequena, a variação e uma nota."""
    p = palette(theme)
    s = width / CARD_WIDTH
    image, draw = _canvas(width, round(112 * s))
    small = _font(round(11 * s))
    _center(draw, width, 1 * s, _fit(draw, str(view.get("title", "")), small, width - 4 * s), small, p.muted)

    prefix, number, suffix = (str(view.get(key, "")) for key in ("prefix", "value", "suffix"))
    gap = 3 * s
    sides = sum(draw.textlength(text, font=small) + gap for text in (prefix, suffix) if text)
    big = _biggest(draw, number, width - 4 * s - sides, round(34 * s))
    x = (width - sides - draw.textlength(number, font=big)) / 2
    baseline = 58 * s
    for text, font, color in ((prefix, small, p.muted), (number, big, p.text), (suffix, small, p.muted)):
        if text:
            draw.text((x, baseline), text, font=font, fill=color, anchor="ls")
            x += draw.textlength(text, font=font) + gap

    trend = {"up": p.up, "down": p.down}.get(str(view.get("trend", "")), p.muted)
    _center(draw, width, 66 * s, _fit(draw, str(view.get("change", "")), small, width - 4 * s), small, trend)
    for row, line in enumerate(_wrap(draw, str(view.get("note", "")), small, width - 4 * s)):
        _center(draw, width, (84 + row * 13) * s, line, small, p.muted)
    return _png(image)


def list_card(view: dict[str, Any], width: int = CARD_WIDTH, theme: str = "light") -> bytes:
    """Lista de itens: título, detalhe embaixo e valor curto à direita. Mostra os que couberem."""
    p = palette(theme)
    s = width / CARD_WIDTH
    image, draw = _canvas(width, round(170 * s))
    _header(draw, str(view.get("title", "")), width, s, p)
    font, bold = _font(round(12 * s)), _font(round(12 * s), bold=True)
    items = [item for item in view.get("items") or [] if isinstance(item, dict)]
    if not items:
        empty = str(view.get("empty") or "Não há itens para mostrar.")
        for row, line in enumerate(_wrap(draw, empty, font, width - 8 * s, max_lines=4)):
            _center(draw, width, (62 + row * 15) * s, line, font, p.muted)
        return _png(image)
    y, shown = 30 * s, 0
    for position, item in enumerate(items, start=1):
        index = f"{position}." if view.get("ordered") else ""
        value = str(item.get("value", ""))
        left = 2 * s + (draw.textlength(index, font=bold) + 3 * s if index else 0)
        room = width - 2 * s - left - (draw.textlength(value, font=bold) + 4 * s if value else 0)
        lines = _wrap(draw, str(item.get("title", "")), font, room)
        detail = _fit(draw, str(item.get("detail", "")), font, room) if item.get("detail") else ""
        height = (len(lines) + bool(detail)) * 13 * s + 5 * s
        if y + height > (158 if len(items) > position else 170) * s:
            break
        if index:
            draw.text((2 * s, y), index, font=bold, fill=p.accent)
        if value:
            draw.text((width - 2 * s - draw.textlength(value, font=bold), y), value, font=bold, fill=p.accent)
        for row, line in enumerate(lines):
            draw.text((left, y + row * 13 * s), line, font=font, fill=p.text)
        if detail:
            draw.text((left, y + len(lines) * 13 * s), detail, font=font, fill=p.muted)
        y += height
        shown += 1
    if len(items) > shown:
        more = len(items) - shown
        draw.text((2 * s, 158 * s), "mais 1 item" if more == 1 else f"mais {more} itens", font=_font(round(10 * s)), fill=p.muted)
    return _png(image)


def text_card(view: dict[str, Any], width: int = CARD_WIDTH, theme: str = "light") -> bytes:
    """Um texto para ler, com título opcional. O que não couber termina em reticências."""
    p = palette(theme)
    s = width / CARD_WIDTH
    image, draw = _canvas(width, round(170 * s))
    title = str(view.get("title", ""))
    top = 2.0
    if title:
        _header(draw, title, width, s, p)
        top = 30.0
    font = _font(round(12 * s))
    lines = _wrap(draw, str(view.get("text", "")), font, width - 4 * s, max_lines=int((168 - top) // 14))
    for row, line in enumerate(lines):
        draw.text((2 * s, (top + row * 14) * s), line, font=font, fill=p.text)
    return _png(image)


_GENERIC: dict[str, Callable[[dict[str, Any], int, str], bytes]] = {
    "score": score_card,
    "value": value_card,
    "list": list_card,
    "text": text_card,
}


def renderer(card: dict[str, Any]) -> Callable[[int, str], bytes] | None:
    """Função que desenha o PNG de um cartão genérico, para placas sem a tela nativa dele."""
    draw = _GENERIC.get(str(card.get("view")))
    data = card.get("data")
    if draw is None or not isinstance(data, dict):
        return None
    return lambda width, theme: draw(data, width, theme)
