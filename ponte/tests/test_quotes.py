"""Cotação: leitura da fonte, formato dos valores, cache e a ferramenta do modelo. A rede é falsa."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

import aiohttp
import pytest

import ponte.assistant.quotes as quotes_module
from ponte.assistant.quotes import (
    Quote,
    QuoteError,
    Quotes,
    amount_of,
    currency_code,
    money_parts,
    parse_quote,
    quote_result,
    quote_view,
)
from ponte.assistant.tools import Tools

FUSO = "America/Sao_Paulo"
USDBRL = {
    "code": "USD", "codein": "BRL", "name": "Dólar Americano/Real Brasileiro", "bid": "5.7034",
    "pctChange": "0.765004", "timestamp": "1796422029",
}  # fmt: skip
DOLAR = Quote("USD", "BRL", "Dólar americano", "Real brasileiro", 5.7034, 0.765, datetime(2026, 12, 4, 22, 7, tzinfo=UTC))


class Fonte:
    """Substitui o aiohttp visto pelo módulo de cotações: responde por par, ou 404 se não o tiver."""

    def __init__(self, pares: dict[str, Any], status: int = 200, falha: Exception | None = None) -> None:
        self.pares, self.status, self.falha = pares, status, falha
        self.pedidos: list[str] = []

    def __getattr__(self, nome: str) -> Any:
        return getattr(aiohttp, nome)

    def ClientSession(self, *args: Any, **kwargs: Any) -> Fonte:  # noqa: N802 (mesmo nome do aiohttp)
        return self

    async def __aenter__(self) -> Fonte:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    def get(self, url: str, **kwargs: Any) -> _Resposta:
        par = url.rsplit("/", 1)[1]
        self.pedidos.append(par)
        if self.falha is not None:
            return _Resposta(self.falha, 0)
        if par not in self.pares:
            return _Resposta({"status": 404, "code": "CoinNotExists"}, 404)
        return _Resposta({par.replace("-", ""): self.pares[par]}, self.status)


class _Resposta:
    def __init__(self, corpo: Any, status: int) -> None:
        self.corpo, self.status = corpo, status

    async def __aenter__(self) -> _Resposta:
        if isinstance(self.corpo, Exception):
            raise self.corpo
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    async def json(self, **kwargs: Any) -> Any:
        return self.corpo


@pytest.fixture
def fonte(monkeypatch: pytest.MonkeyPatch) -> Fonte:
    falsa = Fonte({"USD-BRL": USDBRL})
    monkeypatch.setattr(quotes_module, "aiohttp", falsa)
    return falsa


# Moedas e valores


@pytest.mark.parametrize(
    ("dito", "codigo"),
    [("USD", "USD"), ("usd", "USD"), (" Dólar ", "USD"), ("dólares", "USD"), ("reais", "BRL"), ("Bitcoin", "BTC"),
     ("libra esterlina", "GBP"), ("USDT", "USDT"), ("", None), (None, None), ("moeda do japão", None), ("US$", None)],
)  # fmt: skip
def test_moeda_pelo_codigo_ou_pelo_nome(dito: Any, codigo: str | None) -> None:
    assert currency_code(dito) == codigo


@pytest.mark.parametrize(
    ("valor", "moeda", "partes"),
    [(5.7034, "BRL", ("R$", "5,70", "")), (0.923, "EUR", ("", "0,9230", "EUR")), (290616.2, "BRL", ("R$", "290.616", "")),
     (0.03546804, "BRL", ("R$", "0,0355", "")), (43348, "USD", ("US$", "43.348", ""))],
)  # fmt: skip
def test_valor_em_dinheiro(valor: float, moeda: str, partes: tuple[str, str, str]) -> None:
    assert money_parts(valor, moeda) == partes


@pytest.mark.parametrize(("pedido", "quantia"), [(100, 100.0), ("2.5", 2.5), (None, 1.0), (0, 1.0), (-5, 1.0), ("muito", 1.0), (True, 1.0), (1e15, 1.0)])
def test_quantia_invalida_vale_um(pedido: Any, quantia: float) -> None:
    assert amount_of(pedido) == quantia


# Leitura da fonte


def test_resposta_da_fonte_vira_cotacao() -> None:
    cotacao = parse_quote({"USDBRL": USDBRL}, "USD", "BRL")
    assert cotacao.name == "Dólar americano" and cotacao.target_name == "Real brasileiro"
    assert cotacao.price == pytest.approx(5.7034) and cotacao.change_pct == pytest.approx(0.765004)
    assert cotacao.updated == datetime.fromtimestamp(1796422029, UTC)


def test_variacao_e_horario_ausentes_nao_impedem_a_cotacao() -> None:
    cotacao = parse_quote({"USDBRL": {"bid": "5.70"}}, "USD", "BRL")
    assert cotacao.change_pct is None and cotacao.updated is None and cotacao.name == "USD"


@pytest.mark.parametrize("dados", [None, [], {}, {"USDBRL": None}, {"USDBRL": {"bid": "caro"}}, {"USDBRL": {"bid": "0"}}, {"USDBRL": {"bid": "-1"}}])
def test_resposta_estranha_da_fonte_vira_erro(dados: Any) -> None:
    with pytest.raises(QuoteError):
        parse_quote(dados, "USD", "BRL")


def test_cotacao_invertida_troca_as_moedas_e_o_sentido_da_variacao() -> None:
    real = DOLAR.inverted()
    assert (real.base, real.target, real.name) == ("BRL", "USD", "Real brasileiro")
    assert real.price == pytest.approx(1 / 5.7034)
    assert real.change_pct is not None and real.change_pct < 0


# Consulta


async def test_consulta_pede_o_par_a_fonte(fonte: Fonte) -> None:
    cotacao = await Quotes().quote("USD", "BRL")
    assert cotacao.price == pytest.approx(5.7034)
    assert fonte.pedidos == ["USD-BRL"]


async def test_mesma_cotacao_em_seguida_usa_o_cache(fonte: Fonte) -> None:
    cotacoes = Quotes()
    await cotacoes.quote("USD", "BRL")
    await cotacoes.quote("USD", "BRL")
    assert fonte.pedidos == ["USD-BRL"]


async def test_par_que_so_existe_invertido_e_convertido(fonte: Fonte) -> None:
    cotacao = await Quotes().quote("BRL", "USD")
    assert fonte.pedidos == ["BRL-USD", "USD-BRL"]
    assert cotacao.base == "BRL" and cotacao.price == pytest.approx(1 / 5.7034)


async def test_par_desconhecido_orienta_a_pesquisar(fonte: Fonte) -> None:
    with pytest.raises(QuoteError, match="Pesquise na internet"):
        await Quotes().quote("XXX", "BRL")


async def test_moedas_iguais_nao_consultam_a_fonte(fonte: Fonte) -> None:
    with pytest.raises(QuoteError):
        await Quotes().quote("BRL", "BRL")
    assert fonte.pedidos == []


@pytest.mark.parametrize("fora_do_ar", [Fonte({"USD-BRL": USDBRL}, status=500), Fonte({}, falha=aiohttp.ClientError("caiu")), Fonte({}, falha=TimeoutError())])
async def test_fonte_fora_do_ar_vira_erro_claro(fora_do_ar: Fonte, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(quotes_module, "aiohttp", fora_do_ar)
    with pytest.raises(QuoteError, match="não respondeu"):
        await Quotes().quote("USD", "BRL")


# Resposta ao modelo e cartão


def test_resultado_vem_escrito_como_se_fala() -> None:
    resultado = quote_result(DOLAR, 1, FUSO)
    assert resultado["cotacao"] == "1 USD = R$ 5,70"
    assert resultado["variacao_no_dia"] == "+0,77%"
    assert resultado["atualizado"] == "em 04/12 às 19:07"
    assert "convertido" not in resultado


def test_conversao_informa_o_total() -> None:
    assert quote_result(DOLAR, 100, FUSO)["convertido"] == "100 USD = R$ 570,34"


def test_cartao_da_cotacao() -> None:
    assert quote_view(DOLAR, 1, FUSO) == {
        "title": "Dólar americano", "value": "5,70", "prefix": "R$", "suffix": "", "change": "+0,77% no dia",
        "trend": "up", "note": "Atualizado em 04/12 às 19:07",
    }  # fmt: skip


def test_cartao_da_conversao_destaca_o_total() -> None:
    view = quote_view(DOLAR, 100, FUSO)
    assert view["title"] == "100 USD" and view["value"] == "570,34" and view["note"] == "1 USD = R$ 5,70"


def test_cartao_sem_variacao_nem_horario() -> None:
    view = quote_view(Quote("USD", "EUR", "Dólar americano", "Euro", 0.923, None, None), 1, FUSO)
    assert (view["prefix"], view["value"], view["suffix"]) == ("", "0,9230", "EUR")
    assert view["change"] == "" and view["trend"] == "" and view["note"] == ""


def test_queda_fica_marcada_como_baixa() -> None:
    queda = Quote("BTC", "BRL", "Bitcoin", "Real brasileiro", 256735, -7.171, None)
    view = quote_view(queda, 1, FUSO)
    assert view["trend"] == "down" and view["change"] == "-7,17% no dia" and view["value"] == "256.735"


# Ferramenta do modelo


class Tela:
    def __init__(self) -> None:
        self.cartoes: list[dict[str, Any]] = []

    async def mostrar(self, nativo: dict[str, Any], desenho: Any) -> None:
        assert desenho is not None and desenho(120, "dark").startswith(b"\x89PNG")
        self.cartoes.append(nativo)


async def test_cotacao_responde_e_mostra_o_valor_na_tela(fonte: Fonte) -> None:
    tela = Tela()
    resultado = await Tools(FUSO, "", show_card=tela.mostrar, quotes=Quotes()).call("cotacao", {"de": "dólar"})
    await asyncio.sleep(0)
    assert resultado["cotacao"] == "1 USD = R$ 5,70" and resultado["fonte"] == "AwesomeAPI"
    assert fonte.pedidos == ["USD-BRL"]  # sem "para", converte para reais
    assert tela.cartoes[0]["view"] == "value" and tela.cartoes[0]["data"]["value"] == "5,70"


async def test_cotacao_converte_a_quantia_pedida(fonte: Fonte) -> None:
    resultado = await Tools(FUSO, "", quotes=Quotes()).call("cotacao", {"de": "USD", "para": "BRL", "valor": 100})
    assert resultado["convertido"] == "100 USD = R$ 570,34"


async def test_moeda_nao_reconhecida_devolve_erro_sem_consultar(fonte: Fonte) -> None:
    resultado = await Tools(FUSO, "", quotes=Quotes()).call("cotacao", {"de": "moeda do japão"})
    assert "erro" in resultado and fonte.pedidos == []


async def test_falha_da_fonte_vira_erro_e_nao_mostra_cartao(fonte: Fonte) -> None:
    tela = Tela()
    resultado = await Tools(FUSO, "", show_card=tela.mostrar, quotes=Quotes()).call("cotacao", {"de": "XXX"})
    await asyncio.sleep(0)
    assert "Pesquise na internet" in resultado["erro"] and tela.cartoes == []
