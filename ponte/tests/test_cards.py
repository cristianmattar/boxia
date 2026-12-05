"""Cartões da tela: PNG válido, na largura pedida, nos temas claro e escuro."""

from __future__ import annotations

import io
from datetime import datetime
from typing import Any

import pytest
from PIL import Image

from ponte.assistant import cards

TEMAS = ("light", "dark")
LARGURAS = (120, 160)
AGORA = datetime(2026, 3, 9, 14, 32)  # segunda-feira, de dia
NOITE = datetime(2026, 3, 9, 21, 5)

CLIMA: dict[str, Any] = {
    "cidade": "Belo Horizonte, Minas Gerais, Brasil",
    "agora": {"temperatura_c": 24, "sensacao_c": 25, "tempo": "parcialmente nublado", "codigo": 2},
    "previsao": [
        {"dia": "hoje", "tempo": "chuva", "minima_c": 18, "maxima_c": 27, "chance_de_chuva_pct": 60},
        {"dia": "amanhã", "tempo": "céu limpo", "minima_c": 17, "maxima_c": 29, "chance_de_chuva_pct": 0},
    ],
}


def abrir(png: bytes) -> Image.Image:
    """Abre os bytes como imagem e confere que é um PNG íntegro."""
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    Image.open(io.BytesIO(png)).verify()
    imagem = Image.open(io.BytesIO(png))
    assert imagem.format == "PNG"
    imagem.load()
    return imagem


def tem_desenho(imagem: Image.Image) -> bool:
    """Algum pixel foi pintado sobre o fundo transparente."""
    return imagem.convert("RGBA").getchannel("A").getbbox() is not None


# Tamanho e tema


@pytest.mark.parametrize(("tela", "cartao"), [(240, 120), (320, 160), (128, 80), (100, 80), (0, 80)])
def test_cartao_ocupa_metade_da_tela_com_minimo_de_80(tela: int, cartao: int) -> None:
    assert cards.card_width(tela) == cartao


def test_tema_escuro_e_claro_usam_paletas_diferentes() -> None:
    assert cards.palette("dark") != cards.palette("light")


def test_tema_desconhecido_usa_a_paleta_clara() -> None:
    assert cards.palette("qualquer") == cards.palette("light")


# Relógio


@pytest.mark.parametrize("tema", TEMAS)
@pytest.mark.parametrize("largura", LARGURAS)
def test_relogio_e_png_na_largura_pedida(largura: int, tema: str) -> None:
    imagem = abrir(cards.clock_card(AGORA, largura, tema))
    assert imagem.width == largura
    assert tem_desenho(imagem)


def test_relogio_muda_com_o_tema() -> None:
    assert cards.clock_card(AGORA, 120, "light") != cards.clock_card(AGORA, 120, "dark")


def test_relogio_muda_com_a_hora() -> None:
    assert cards.clock_card(AGORA, 120, "light") != cards.clock_card(NOITE, 120, "light")


@pytest.mark.parametrize("momento", [datetime(2026, 1, 1, 0, 0), datetime(2026, 12, 31, 23, 59), datetime(2028, 2, 29, 12, 0)])
def test_relogio_em_datas_extremas(momento: datetime) -> None:
    assert abrir(cards.clock_card(momento)).width == cards.CARD_WIDTH


def test_relogio_tem_fundo_transparente() -> None:
    transparencia = abrir(cards.clock_card(AGORA)).convert("RGBA").getchannel("A")
    assert transparencia.getpixel((0, 0)) == 0


# Clima


@pytest.mark.parametrize("tema", TEMAS)
@pytest.mark.parametrize("largura", LARGURAS)
def test_clima_e_png_na_largura_pedida(largura: int, tema: str) -> None:
    imagem = abrir(cards.weather_card(CLIMA, AGORA, largura, tema))
    assert imagem.width == largura
    assert tem_desenho(imagem)


def test_clima_muda_com_o_tema() -> None:
    assert cards.weather_card(CLIMA, AGORA, 120, "light") != cards.weather_card(CLIMA, AGORA, 120, "dark")


def test_clima_de_noite_usa_outro_icone() -> None:
    assert cards.weather_card(CLIMA, AGORA) != cards.weather_card(CLIMA, NOITE)


@pytest.mark.parametrize("codigo", [0, 1, 2, 3, 45, 48, 51, 61, 65, 71, 77, 80, 85, 95, 99])
@pytest.mark.parametrize("momento", [AGORA, NOITE])
def test_clima_desenha_todos_os_tipos_de_tempo(codigo: int, momento: datetime) -> None:
    dados = {**CLIMA, "agora": {**CLIMA["agora"], "codigo": codigo}}
    assert abrir(cards.weather_card(dados, momento)).width == cards.CARD_WIDTH


def test_clima_sem_previsao_dos_dias() -> None:
    dados = {**CLIMA, "previsao": []}
    assert abrir(cards.weather_card(dados, AGORA)).width == cards.CARD_WIDTH


def test_clima_sem_chance_de_chuva() -> None:
    dia = {**CLIMA["previsao"][0], "chance_de_chuva_pct": None}
    assert abrir(cards.weather_card({**CLIMA, "previsao": [dia]}, AGORA)).width == cards.CARD_WIDTH


def test_clima_com_cidade_e_descricao_longas() -> None:
    dados = {
        **CLIMA,
        "cidade": "São José do Vale do Rio Preto de Minas, Rio de Janeiro, Brasil",
        "agora": {**CLIMA["agora"], "tempo": "trovoadas com granizo forte e ventania por toda a região"},
    }
    for tema in TEMAS:
        assert abrir(cards.weather_card(dados, AGORA, 120, tema)).width == 120


def test_clima_com_temperatura_negativa() -> None:
    dados = {**CLIMA, "agora": {**CLIMA["agora"], "temperatura_c": -12}}
    assert abrir(cards.weather_card(dados, AGORA)).width == cards.CARD_WIDTH


@pytest.mark.parametrize(
    ("codigo", "noite", "icone"),
    [
        (0, False, "sun"),
        (0, True, "moon"),
        (1, False, "sun"),
        (2, False, "sun_cloud"),
        (2, True, "moon_cloud"),
        (3, False, "cloud"),
        (3, True, "cloud"),
        (45, False, "fog"),
        (48, True, "fog"),
        (61, False, "rain"),
        (80, True, "rain"),
        (73, False, "snow"),
        (86, False, "snow"),
        (95, False, "storm"),
        (99, True, "storm"),
    ],
)
def test_icone_do_tempo(codigo: int, noite: bool, icone: str) -> None:
    assert cards.icon_kind(codigo, noite) == icone


# Agenda


@pytest.mark.parametrize("tema", TEMAS)
@pytest.mark.parametrize("largura", LARGURAS)
def test_agenda_e_png_na_largura_pedida(largura: int, tema: str) -> None:
    eventos = [{"titulo": "Reunião", "inicio": "10:00"}, {"titulo": "Almoço", "inicio": "12:30", "local": "Centro"}]
    imagem = abrir(cards.agenda_card("Hoje", eventos, largura, tema))
    assert imagem.width == largura
    assert tem_desenho(imagem)


@pytest.mark.parametrize("tema", TEMAS)
def test_agenda_vazia(tema: str) -> None:
    imagem = abrir(cards.agenda_card("Hoje", [], 120, tema))
    assert imagem.width == 120
    assert tem_desenho(imagem)


def test_agenda_vazia_e_diferente_da_agenda_com_compromissos() -> None:
    assert cards.agenda_card("Hoje", []) != cards.agenda_card("Hoje", [{"titulo": "Reunião", "inicio": "10:00"}])


def test_agenda_muda_com_o_tema() -> None:
    eventos = [{"titulo": "Reunião", "inicio": "10:00"}]
    assert cards.agenda_card("Hoje", eventos, 120, "light") != cards.agenda_card("Hoje", eventos, 120, "dark")


@pytest.mark.parametrize("tema", TEMAS)
def test_agenda_com_titulos_longos(tema: str) -> None:
    eventos = [
        {"titulo": "Reunião de planejamento trimestral com toda a diretoria e os fornecedores", "inicio": "seg 10:00"},
        {"titulo": "Pneumoultramicroscopicossilicovulcanoconiótico" * 3, "inicio": "ter 09:00"},
        {"titulo": "", "inicio": ""},
    ]
    imagem = abrir(cards.agenda_card("Próximos 7 dias", eventos, 120, tema))
    assert imagem.width == 120


def test_agenda_com_titulo_longo_mantem_o_tamanho_do_cartao() -> None:
    curto = abrir(cards.agenda_card("Hoje", [{"titulo": "Reunião", "inicio": "10:00"}]))
    longo = abrir(cards.agenda_card("Hoje", [{"titulo": "palavra " * 80, "inicio": "10:00"}]))
    assert longo.size == curto.size


def test_agenda_com_mais_compromissos_do_que_cabem() -> None:
    eventos = [{"titulo": f"Compromisso {n}", "inicio": f"{8 + n:02d}:00"} for n in range(8)]
    tres = abrir(cards.agenda_card("Hoje", eventos[:3]))
    oito = abrir(cards.agenda_card("Hoje", eventos))
    assert oito.size == tres.size
    assert cards.agenda_card("Hoje", eventos) != cards.agenda_card("Hoje", eventos[:3])


def test_agenda_aceita_compromisso_sem_campos() -> None:
    assert abrir(cards.agenda_card("Hoje", [{}])).width == cards.CARD_WIDTH


def test_altura_acompanha_a_largura() -> None:
    pequeno = abrir(cards.clock_card(AGORA, 120))
    grande = abrir(cards.clock_card(AGORA, 240))
    assert grande.height == 2 * pequeno.height
