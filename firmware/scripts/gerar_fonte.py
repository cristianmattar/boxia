"""Gera as fontes de números do Boxia (Nunito ExtraBold) no formato de fonte do LVGL.

As telas usam números grandes (relógio, temperatura, placar, cotação, contagem regressiva). Para não
levar a fonte inteira para a placa, só os caracteres abaixo são convertidos, em dois tamanhos:
60 px para o número em destaque e 40 px para quando ele não cabe na largura da tela.

Uso, a partir da pasta firmware:
    ../ponte/.venv/bin/python scripts/gerar_fonte.py CAMINHO/Nunito-ExtraBold.ttf

O arquivo da fonte (TTF, OTF ou WOFF) não fica no repositório. Baixe a Nunito no Google Fonts
(https://fonts.google.com/specimen/Nunito) e use o peso ExtraBold (800). A licença dela está em
overlay/main/boxia/NUNITO-LICENSE.txt.

Precisa do Pillow com a libraqm, que já vem nos pacotes oficiais e no ambiente da ponte. É a libraqm
que informa o ajuste de espaço entre pares de caracteres (kerning).
"""

from __future__ import annotations

import argparse
import struct
import sys
import zlib
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, features

GLYPHS = " %+,-./0123456789:°"
SIZES = (60, 40)
OUTPUT = Path(__file__).resolve().parent.parent / "overlay" / "main" / "boxia"

Glyph = tuple[int, int, int, int, int, list[int]]  # avanço (1/16 px), largura, altura, x, y, pixels de 4 bits


def units_per_em(path: Path) -> int:
    """Lê as unidades por eme da tabela `head` (TTF, OTF ou WOFF)."""
    data = path.read_bytes()
    woff = data[:4] == b"wOFF"
    count = struct.unpack(">H", data[12:14] if woff else data[4:6])[0]
    for index in range(count):
        if woff:
            tag, offset, packed, size = struct.unpack(">4sIII", data[44 + index * 20 : 60 + index * 20])
        else:
            tag, _, offset, size = struct.unpack(">4sIII", data[12 + index * 16 : 28 + index * 16])
            packed = size
        if tag == b"head":
            table = data[offset : offset + packed]
            if packed != size:
                table = zlib.decompress(table)
            return int(struct.unpack(">H", table[18:20])[0])
    sys.exit(f"{path.name} não tem a tabela 'head': não parece ser uma fonte TTF, OTF ou WOFF.")


def render(font: ImageFont.FreeTypeFont, char: str, advance: int, size: int) -> Glyph:
    """Desenha um caractere e devolve a caixa justa em volta dos pixels, já em 4 bits por pixel."""
    origin = (size, size * 2)
    canvas = Image.new("L", (size * 3, size * 3), 0)
    ImageDraw.Draw(canvas).text(origin, char, font=font, fill=255, anchor="ls")
    # Tabela de 8 para 4 bits por pixel, com arredondamento: um valor de saída para cada entrada.
    canvas = canvas.point([(value + 8) >> 4 if value < 248 else 15 for value in range(256)])
    box = canvas.getbbox()
    if box is None:
        return advance, 0, 0, 0, 0, []
    left, top, right, bottom = box
    pixels = list(canvas.crop(box).tobytes())
    return advance, right - left, bottom - top, left - origin[0], origin[1] - bottom, pixels


def pack(pixels: list[int]) -> list[int]:
    """Junta os pixels de 4 bits em bytes, em sequência, sem alinhar as linhas."""
    padded = pixels + [0] * (len(pixels) % 2)
    return [(padded[i] << 4) | padded[i + 1] for i in range(0, len(padded), 2)]


def build(path: Path, size: int) -> str:
    em = units_per_em(path)
    font = ImageFont.truetype(str(path), size, layout_engine=ImageFont.Layout.BASIC)
    # Na escala de uma unidade por pixel, as medidas saem em unidades da fonte, sem arredondamento.
    design = ImageFont.truetype(str(path), em, layout_engine=ImageFont.Layout.RAQM)

    def fixed(units: float) -> int:  # unidades da fonte para 1/16 de pixel
        return int(units * size * 16 / em + (0.5 if units >= 0 else -0.5))

    glyphs = [render(font, char, fixed(design.getlength(char)), size) for char in GLYPHS]
    kerning: list[tuple[int, int, int]] = []
    for left_id, left in enumerate(GLYPHS, start=1):
        for right_id, right in enumerate(GLYPHS, start=1):
            if " " in (left, right):
                continue
            shift = design.getlength(left + right) - design.getlength(left) - design.getlength(right)
            if fixed(shift) != 0:
                kerning.append((left_id, right_id, max(-128, min(127, fixed(shift)))))

    top = max(y + height for _, _, height, _, y, _ in glyphs)
    bottom = min(y for _, _, _, _, y, _ in glyphs)
    name = f"font_boxia_numbers_{size}"
    guard = name.upper()
    out = [
        "/*******************************************************************************",
        f" * Nunito ExtraBold, {size} px, 4 bits por pixel.",
        f" * Caracteres: {GLYPHS!r}",
        " * Gerado por firmware/scripts/gerar_fonte.py. Não edite à mão.",
        " ******************************************************************************/",
        "",
        '#include "lvgl.h"',
        "",
        f"#ifndef {guard}",
        f"#define {guard} 1",
        "#endif",
        "",
        f"#if {guard}",
        "",
        "/*Store the image of the glyphs*/",
        "static LV_ATTRIBUTE_LARGE_CONST const uint8_t glyph_bitmap[] = {",
    ]
    rows: list[str] = []
    index = 0
    table = ["    {.bitmap_index = 0, .adv_w = 0, .box_w = 0, .box_h = 0, .ofs_x = 0, .ofs_y = 0} /* id = 0 reserved */"]
    for char, (advance, width, height, x, y, pixels) in zip(GLYPHS, glyphs, strict=True):
        packed = pack(pixels)
        rows.append(f'    /* U+{ord(char):04X} "{char}" */')
        rows += ["    " + ", ".join(f"0x{b:x}" for b in packed[i : i + 8]) + "," for i in range(0, len(packed), 8)]
        rows.append("")
        table.append(
            f"    {{.bitmap_index = {index}, .adv_w = {advance}, .box_w = {width}, .box_h = {height}, "
            f".ofs_x = {x}, .ofs_y = {y}}}"
        )
        index += len(packed)
    last = max(i for i, row in enumerate(rows) if row.endswith(","))
    rows[last] = rows[last][:-1]  # o último byte não leva vírgula
    out += rows[:-1]
    offsets = ", ".join(f"0x{ord(char) - ord(GLYPHS[0]):x}" for char in GLYPHS)
    out += [
        "};",
        "",
        "static const lv_font_fmt_txt_glyph_dsc_t glyph_dsc[] = {",
        ",\n".join(table),
        "};",
        "",
        f"static const uint16_t unicode_list_0[] = {{{offsets}}};",
        "",
        "static const lv_font_fmt_txt_cmap_t cmaps[] = {",
        "    {",
        f"        .range_start = {ord(GLYPHS[0])}, .range_length = {ord(GLYPHS[-1]) - ord(GLYPHS[0]) + 1}, "
        ".glyph_id_start = 1,",
        f"        .unicode_list = unicode_list_0, .glyph_id_ofs_list = NULL, .list_length = {len(GLYPHS)}, "
        ".type = LV_FONT_FMT_TXT_CMAP_SPARSE_TINY",
        "    }",
        "};",
        "",
        "/*Pair left and right glyphs for kerning*/",
        "static const uint8_t kern_pair_glyph_ids[] = {",
        ",\n".join(f"    {left_id}, {right_id}" for left_id, right_id, _ in kerning),
        "};",
        "",
        "/*Kerning between the respective left and right glyphs, in 4.4 format (scaled by `kern_scale`)*/",
        "static const int8_t kern_pair_values[] = {",
        "    " + ", ".join(str(value) for _, _, value in kerning),
        "};",
        "",
        "static const lv_font_fmt_txt_kern_pair_t kern_pairs = {",
        "    .glyph_ids = kern_pair_glyph_ids,",
        "    .values = kern_pair_values,",
        f"    .pair_cnt = {len(kerning)},",
        "    .glyph_ids_size = 0",
        "};",
        "",
        "#if LV_VERSION_CHECK(8, 0, 0)",
        "static lv_font_fmt_txt_glyph_cache_t cache;",
        "static const lv_font_fmt_txt_dsc_t font_dsc = {",
        "#else",
        "static lv_font_fmt_txt_dsc_t font_dsc = {",
        "#endif",
        "    .glyph_bitmap = glyph_bitmap,",
        "    .glyph_dsc = glyph_dsc,",
        "    .cmaps = cmaps,",
        "    .kern_dsc = &kern_pairs,",
        "    .kern_scale = 16,",
        "    .cmap_num = 1,",
        "    .bpp = 4,",
        "    .kern_classes = 0,",
        "    .bitmap_format = 0,",
        "#if LV_VERSION_CHECK(8, 0, 0)",
        "    .cache = &cache",
        "#endif",
        "};",
        "",
        "#if LV_VERSION_CHECK(8, 0, 0)",
        f"const lv_font_t {name} = {{",
        "#else",
        f"lv_font_t {name} = {{",
        "#endif",
        "    .get_glyph_dsc = lv_font_get_glyph_dsc_fmt_txt,",
        "    .get_glyph_bitmap = lv_font_get_bitmap_fmt_txt,",
        f"    .line_height = {top - bottom},",
        f"    .base_line = {-bottom},",
        "#if !(LVGL_VERSION_MAJOR == 6 && LVGL_VERSION_MINOR == 0)",
        "    .subpx = LV_FONT_SUBPX_NONE,",
        "#endif",
        "#if LV_VERSION_CHECK(7, 4, 0) || LVGL_VERSION_MAJOR >= 8",
        f"    .underline_position = {-max(1, round(size / 12))},",
        f"    .underline_thickness = {max(1, round(size / 30))},",
        "#endif",
        "    .dsc = &font_dsc",
        "};",
        "",
        f"#endif /*#if {guard}*/",
        "",
    ]
    return "\n".join(out)


def main() -> None:
    parser = argparse.ArgumentParser(description="Gera as fontes de números do Boxia para o LVGL.")
    parser.add_argument("fonte", type=Path, help="Arquivo da Nunito ExtraBold (TTF, OTF ou WOFF).")
    parser.add_argument("--saida", type=Path, default=OUTPUT, help="Pasta onde os arquivos .c são gravados.")
    args = parser.parse_args()
    if not args.fonte.is_file():
        sys.exit(f"Arquivo de fonte não encontrado: {args.fonte}")
    if not features.check("raqm"):
        sys.exit("Este Pillow não tem a libraqm, necessária para o kerning. Use o ambiente da ponte (ponte/.venv).")
    for size in SIZES:
        target = args.saida / f"font_boxia_numbers_{size}.c"
        target.write_text(build(args.fonte, size), encoding="utf-8")
        print(f"ok  {target.name}")


if __name__ == "__main__":
    main()
