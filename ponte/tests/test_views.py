"""Cartões genéricos: o que vem de um modelo é conferido, cortado e convertido no formato da tela."""

from __future__ import annotations

from typing import Any

import pytest

from ponte.assistant import cards
from ponte.assistant.views import MAX_ITEMS, card_view, list_view, number_text, screen_text, text_view, value_view

# Texto para a tela


def test_sinais_tipograficos_ganham_um_equivalente_que_a_fonte_tem() -> None:
    assert screen_text("“Olá” – tudo… bem → sim", 80) == '"Olá" - tudo... bem > sim'
    assert screen_text("€ 10 e ₿ 1", 80) == "EUR 10 e BTC 1"


def test_acentos_do_portugues_ficam_e_o_que_a_fonte_nao_tem_sai() -> None:
    assert screen_text("Ação, coração e pão", 80) == "Ação, coração e pão"
    assert screen_text("Šťastný 🙂 ありがとう fim", 80) == "Stastný fim"


def test_texto_longo_e_cortado_com_tres_pontos() -> None:
    texto = screen_text("palavra " * 30, 20)
    assert len(texto) <= 20 and texto.endswith("...")


@pytest.mark.parametrize(("valor", "texto"), [(None, ""), (True, ""), (0, "0"), ("  a \n b  ", "a b")])
def test_valores_vazios_e_espacos(valor: Any, texto: str) -> None:
    assert screen_text(valor, 20) == texto


@pytest.mark.parametrize(
    ("numero", "texto"),
    [(8849, "8.849"), (5.6603, "5,66"), (0.03546, "0,0355"), (290616.4, "290.616"), (0.00001234, "0,000012"), (-12.5, "-12,50")],
)
def test_numero_no_formato_brasileiro(numero: float, texto: str) -> None:
    assert number_text(numero) == texto


def test_casas_decimais_pedidas_sao_respeitadas() -> None:
    assert number_text(5, 2) == "5,00"


# Valor


def test_valor_separa_o_numero_do_simbolo_e_da_unidade() -> None:
    view = value_view({"titulo": "Ibovespa", "valor": "128.450", "unidade": "pontos", "variacao": "+0,8% no dia"})
    assert view is not None
    assert view["value"] == "128.450" and view["suffix"] == "pontos" and view["prefix"] == ""
    assert view["trend"] == "up"  # sem "tendencia", vale o sinal da variação


@pytest.mark.parametrize(
    ("bruto", "prefixo", "numero", "sufixo"),
    [
        ({"valor": "R$ 5,66"}, "R$", "5,66", ""),
        ({"valor": "5,66", "unidade": "R$"}, "R$", "5,66", ""),
        ({"valor": "8.849 m"}, "", "8.849", "m"),
        ({"valor": 8849, "unidade": "m"}, "", "8.849", "m"),
        ({"valor": "37", "unidade": "%"}, "", "37%", ""),
        ({"valor": "-3,5°"}, "", "-3,5", "°"),
        ({"valor": "1,2 milhão."}, "", "1,2", "milhão."),
    ],
)
def test_formas_de_escrever_o_valor(bruto: dict[str, Any], prefixo: str, numero: str, sufixo: str) -> None:
    view = value_view(bruto)
    assert view is not None
    assert (view["prefix"], view["value"], view["suffix"]) == (prefixo, numero, sufixo)


@pytest.mark.parametrize(("tendencia", "esperado"), [("alta", "up"), ("Baixa", "down"), (None, ""), ("estável", "")])
def test_tendencia_do_valor(tendencia: Any, esperado: str) -> None:
    view = value_view({"valor": "10", "tendencia": tendencia})
    assert view is not None and view["trend"] == esperado


def test_tendencia_informada_vale_mais_que_o_sinal() -> None:
    view = value_view({"valor": "10", "variacao": "+2%", "tendencia": "baixa"})
    assert view is not None and view["trend"] == "down"


@pytest.mark.parametrize("bruto", [None, "5,66", {}, {"valor": "muito"}, {"valor": True}, {"valor": "1" * 30}])
def test_sem_numero_nao_ha_cartao_de_valor(bruto: Any) -> None:
    assert value_view(bruto) is None


# Lista


def test_lista_aceita_itens_completos_e_textos_soltos() -> None:
    view = list_view(
        {
            "titulo": "Brasileirão",
            "numerada": True,
            "itens": [{"titulo": "Palmeiras", "detalhe": None, "valor": "68 pts"}, "Flamengo", {"titulo": ""}, 42, None],
        }
    )
    assert view == {
        "title": "Brasileirão",
        "ordered": True,
        "items": [{"title": "Palmeiras", "value": "68 pts"}, {"title": "Flamengo"}, {"title": "42"}],
    }


def test_lista_tem_limite_de_itens_e_de_tamanho() -> None:
    view = list_view({"itens": [{"titulo": "Item " * 40, "valor": "valor comprido demais"} for _ in range(50)]})
    assert view is not None
    assert len(view["items"]) == MAX_ITEMS
    assert view["title"] == "Lista" and view["ordered"] is False
    assert len(view["items"][0]["title"]) <= 80 and len(view["items"][0]["value"]) <= 10


@pytest.mark.parametrize("bruto", [None, {}, {"itens": "a, b"}, {"itens": []}, {"itens": [{"detalhe": "sem título"}]}])
def test_lista_vazia_ou_malformada_nao_vira_cartao(bruto: Any) -> None:
    assert list_view(bruto) is None


# Texto


def test_texto_e_cortado_e_o_titulo_e_opcional() -> None:
    view = text_view({"texto": "Frase. " * 200})
    assert view is not None
    assert view["title"] == "" and len(view["text"]) <= 600


@pytest.mark.parametrize("bruto", [None, {}, {"texto": "   "}, {"titulo": "Só o título"}])
def test_sem_texto_nao_ha_cartao(bruto: Any) -> None:
    assert text_view(bruto) is None


# Campo "cartao" da pesquisa


@pytest.mark.parametrize(
    ("bruto", "tela"),
    [
        ({"tipo": "valor", "valor": "10"}, "value"),
        ({"tipo": "Lista", "itens": ["a"]}, "list"),
        ({"tipo": "texto", "texto": "Olá."}, "text"),
        ({"tipo": "placar", "casa": "Brasil", "fora": "Chile", "gols_casa": 1, "gols_fora": 0}, "score"),
    ],
)
def test_cada_tipo_vira_a_tela_correspondente(bruto: dict[str, Any], tela: str) -> None:
    cartao = card_view(bruto)
    assert cartao is not None and cartao["view"] == tela and isinstance(cartao["data"], dict)


@pytest.mark.parametrize("bruto", [None, "valor", {}, {"tipo": "grafico", "valor": "1"}, {"tipo": "valor"}])
def test_tipo_desconhecido_ou_cartao_incompleto_e_ignorado(bruto: Any) -> None:
    assert card_view(bruto) is None


# Imagem, para placas sem a tela nativa


CARTOES: list[dict[str, Any]] = [
    {"tipo": "valor", "titulo": "Dólar", "valor": "5,66", "unidade": "R$", "variacao": "-0,4% no dia", "detalhe": "Hoje"},
    {"tipo": "valor", "valor": "290.616.123"},
    {"tipo": "lista", "titulo": "Compras", "numerada": True, "itens": [{"titulo": f"Item {n}", "valor": "1 kg"} for n in range(12)]},
    {"tipo": "lista", "itens": ["Um título bem comprido que precisa de mais de uma linha para caber no cartão"]},
    {"tipo": "texto", "titulo": "Resiliência", "texto": "Capacidade de se adaptar. " * 20},
    {"tipo": "texto", "texto": "Curto."},
]


@pytest.mark.parametrize("tema", ["light", "dark"])
@pytest.mark.parametrize("largura", [120, 160])
@pytest.mark.parametrize("bruto", CARTOES)
def test_cartao_generico_em_imagem(bruto: dict[str, Any], largura: int, tema: str) -> None:
    cartao = card_view(bruto)
    assert cartao is not None
    desenhar = cards.renderer(cartao)
    assert desenhar is not None
    assert desenhar(largura, tema).startswith(b"\x89PNG")


def test_lista_vazia_desenha_o_aviso() -> None:
    assert cards.list_card({"title": "Alarmes", "items": [], "empty": "Não há alarmes marcados."}).startswith(b"\x89PNG")


def test_tela_sem_desenho_nao_tem_imagem() -> None:
    assert cards.renderer({"view": "timer", "data": {"id": 1}}) is None
    assert cards.renderer({"view": "value"}) is None
