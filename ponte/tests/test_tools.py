"""Ferramentas do modelo: declarações, controles da placa, hora, clima e agenda.

O clima e a localização por IP usam uma rede falsa. Nenhum teste faz pedido HTTP de verdade.
"""

from __future__ import annotations

import asyncio
import io
from collections.abc import Callable
from typing import Any

import aiohttp
import pytest
from PIL import Image

import ponte.assistant.tools as tools_module
from ponte.assistant.tools import END_CONVERSATION, Tools, now_text
from ponte.device import BRIGHTNESS, STATUS, THEME, VOLUME

FUSO = "America/Sao_Paulo"
BASICAS = [END_CONVERSATION, "data_e_hora", "previsao_do_tempo", "cotacao"]
DA_PLACA = ["ajustar_volume", "ajustar_brilho", "mudar_tema", "estado_do_aparelho"]


def nomes(ferramentas: Tools) -> list[str]:
    return [d["name"] for d in ferramentas.declarations()]


class PlacaFalsa:
    """Placa conectada: informa quais ferramentas tem e registra as chamadas recebidas."""

    def __init__(self, ferramentas: set[str], retorno: Any = True, falha: Exception | None = None) -> None:
        self.ferramentas = ferramentas
        self.retorno = retorno
        self.falha = falha
        self.chamadas: list[tuple[str, dict[str, Any] | None]] = []
        self.temas: list[str] = []

    def has(self, tool: str) -> bool:
        return tool in self.ferramentas

    async def call(self, name: str, arguments: dict[str, Any] | None = None, timeout: float = 8.0) -> Any:
        self.chamadas.append((name, arguments))
        if self.falha is not None:
            raise self.falha
        return self.retorno

    def remember_theme(self, theme: str) -> None:
        self.temas.append(theme)


class AgendaFalsa:
    def __init__(self, eventos: list[dict[str, Any]] | None = None, falha: Exception | None = None) -> None:
        self.eventos = eventos or []
        self.falha = falha
        self.periodos: list[str] = []

    async def events(self, period: str) -> tuple[str, list[dict[str, Any]]]:
        self.periodos.append(period)
        if self.falha is not None:
            raise self.falha
        return {"hoje": "Hoje", "amanha": "Amanhã", "semana": "Próximos 7 dias"}[period], self.eventos


def criar(**opcoes: Any) -> Tools:
    opcoes.setdefault("timezone", FUSO)
    opcoes.setdefault("default_city", "")
    return Tools(**opcoes)


# Declarações


def test_sem_agenda_e_sem_placa_so_as_ferramentas_basicas() -> None:
    ferramentas = criar()
    assert nomes(ferramentas) == BASICAS
    assert not ferramentas.has_calendar
    assert not ferramentas.has_device_tools
    assert not ferramentas.has_screen


def test_com_agenda_a_ferramenta_de_agenda_e_oferecida() -> None:
    ferramentas = criar(calendar=AgendaFalsa())
    assert nomes(ferramentas) == [*BASICAS, "agenda"]
    assert ferramentas.has_calendar


def test_agenda_declara_os_periodos_aceitos() -> None:
    agenda = next(d for d in criar(calendar=AgendaFalsa()).declarations() if d["name"] == "agenda")
    assert agenda["parameters"]["properties"]["periodo"]["enum"] == ["hoje", "amanha", "semana"]
    assert agenda["parameters"]["required"] == ["periodo"]


def test_com_placa_completa_todos_os_controles_sao_oferecidos() -> None:
    ferramentas = criar(device=PlacaFalsa({VOLUME, BRIGHTNESS, THEME, STATUS}))
    assert nomes(ferramentas) == [*BASICAS, *DA_PLACA]
    assert ferramentas.has_device_tools


def test_so_os_controles_que_a_placa_tem_sao_oferecidos() -> None:
    ferramentas = criar(device=PlacaFalsa({VOLUME, STATUS}))
    assert nomes(ferramentas) == [*BASICAS, "ajustar_volume", "estado_do_aparelho"]


def test_placa_sem_controles_nao_acrescenta_ferramentas() -> None:
    ferramentas = criar(device=PlacaFalsa(set()))
    assert nomes(ferramentas) == BASICAS
    assert not ferramentas.has_device_tools


def test_agenda_e_placa_juntas() -> None:
    ferramentas = criar(calendar=AgendaFalsa(), device=PlacaFalsa({VOLUME}))
    assert nomes(ferramentas) == [*BASICAS, "agenda", "ajustar_volume"]


def test_toda_declaracao_tem_nome_e_descricao() -> None:
    ferramentas = criar(calendar=AgendaFalsa(), device=PlacaFalsa({VOLUME, BRIGHTNESS, THEME, STATUS}))
    for declaracao in ferramentas.declarations():
        assert declaracao["name"]
        assert declaracao["description"].strip()
    todos = nomes(ferramentas)
    assert len(set(todos)) == len(todos)


def test_tela_disponivel_quando_ha_como_mostrar_cartoes() -> None:
    async def mostrar(dados: dict[str, Any], desenhar: Callable[[int, str], bytes]) -> None:
        return None

    assert criar(show_card=mostrar).has_screen


# Controles da placa


@pytest.mark.parametrize(("pedido", "enviado"), [(40, 40), (0, 0), (100, 100), (150, 100), (-5, 0), ("70", 70), (55.9, 55)])
async def test_volume_e_limitado_de_0_a_100_e_repassado_a_placa(pedido: Any, enviado: int) -> None:
    placa = PlacaFalsa({VOLUME})
    resultado = await criar(device=placa).call("ajustar_volume", {"nivel": pedido})
    assert placa.chamadas == [(VOLUME, {"volume": enviado})]
    assert resultado == {"ok": True, "volume": enviado}


@pytest.mark.parametrize(("pedido", "enviado"), [(30, 30), (999, 100), (-1, 0)])
async def test_brilho_e_limitado_de_0_a_100_e_repassado_a_placa(pedido: int, enviado: int) -> None:
    placa = PlacaFalsa({BRIGHTNESS})
    resultado = await criar(device=placa).call("ajustar_brilho", {"nivel": pedido})
    assert placa.chamadas == [(BRIGHTNESS, {"brightness": enviado})]
    assert resultado == {"ok": True, "brilho": enviado}


async def test_volume_com_valor_que_nao_e_numero_devolve_erro_sem_chamar_a_placa() -> None:
    placa = PlacaFalsa({VOLUME})
    resultado = await criar(device=placa).call("ajustar_volume", {"nivel": "bem alto"})
    assert "erro" in resultado
    assert placa.chamadas == []


@pytest.mark.parametrize(("pedido", "na_placa", "resposta"), [("escuro", "dark", "escuro"), ("claro", "light", "claro")])
async def test_tema_e_traduzido_e_lembrado(pedido: str, na_placa: str, resposta: str) -> None:
    placa = PlacaFalsa({THEME})
    resultado = await criar(device=placa).call("mudar_tema", {"tema": pedido})
    assert placa.chamadas == [(THEME, {"theme": na_placa})]
    assert placa.temas == [na_placa]
    assert resultado == {"ok": True, "tema": resposta}


async def test_tema_nao_e_lembrado_quando_a_placa_recusa() -> None:
    placa = PlacaFalsa({THEME}, falha=RuntimeError("tema não suportado"))
    resultado = await criar(device=placa).call("mudar_tema", {"tema": "escuro"})
    assert "erro" in resultado
    assert placa.temas == []


async def test_estado_do_aparelho_devolve_o_que_a_placa_informou() -> None:
    estado = {"audio_speaker": {"volume": 70}, "battery": {"level": 80}}
    placa = PlacaFalsa({STATUS}, retorno=estado)
    assert await criar(device=placa).call("estado_do_aparelho", {}) == estado
    assert placa.chamadas[0][0] == STATUS


async def test_estado_que_nao_e_objeto_e_embrulhado() -> None:
    placa = PlacaFalsa({STATUS}, retorno="tudo certo")
    assert await criar(device=placa).call("estado_do_aparelho", {}) == {"estado": "tudo certo"}


async def test_falha_da_placa_vira_erro_para_o_modelo() -> None:
    placa = PlacaFalsa({VOLUME}, falha=TimeoutError())
    resultado = await criar(device=placa).call("ajustar_volume", {"nivel": 50})
    assert list(resultado) == ["erro"]
    assert resultado["erro"].strip()


async def test_controle_que_a_placa_nao_tem_devolve_erro() -> None:
    placa = PlacaFalsa({VOLUME})
    resultado = await criar(device=placa).call("ajustar_brilho", {"nivel": 50})
    assert "erro" in resultado
    assert placa.chamadas == []


async def test_controle_da_placa_sem_placa_devolve_erro() -> None:
    assert "erro" in await criar().call("ajustar_volume", {"nivel": 50})


async def test_ferramenta_desconhecida_devolve_erro_com_o_nome() -> None:
    resultado = await criar().call("fazer_cafe", {})
    assert list(resultado) == ["erro"]
    assert "fazer_cafe" in resultado["erro"]


# Data e hora


async def test_data_e_hora_informa_o_momento_no_fuso() -> None:
    resultado = await criar(timezone="America/Manaus").call("data_e_hora", {})
    assert list(resultado) == ["agora"]
    assert "America/Manaus" in resultado["agora"]


def test_texto_da_hora_tem_dia_da_semana_mes_por_extenso_e_fuso() -> None:
    texto = now_text(FUSO)
    assert texto.endswith(f"({FUSO})")
    assert " de " in texto
    assert any(dia in texto for dia in ("segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo"))


class Tela:
    """Recebe os cartões no lugar da placa."""

    def __init__(self, falha: Exception | None = None) -> None:
        self.falha = falha
        self.cartoes: list[tuple[dict[str, Any], Callable[[int, str], bytes]]] = []
        self.chegou = asyncio.Event()

    async def mostrar(self, dados: dict[str, Any], desenhar: Callable[[int, str], bytes]) -> None:
        self.cartoes.append((dados, desenhar))
        self.chegou.set()
        if self.falha is not None:
            raise self.falha

    async def esperar(self) -> tuple[dict[str, Any], Callable[[int, str], bytes]]:
        await asyncio.wait_for(self.chegou.wait(), timeout=1)
        return self.cartoes[-1]


def _largura_do_png(png: bytes) -> int:
    return Image.open(io.BytesIO(png)).width


async def test_data_e_hora_mostra_o_relogio_na_tela() -> None:
    tela = Tela()
    await criar(show_card=tela.mostrar).call("data_e_hora", {})
    dados, desenhar = await tela.esperar()
    assert dados == {"view": "clock"}
    assert _largura_do_png(desenhar(120, "dark")) == 120


async def test_falha_ao_mostrar_o_cartao_nao_atrapalha_a_resposta() -> None:
    tela = Tela(falha=RuntimeError("placa desconectada"))
    resultado = await criar(show_card=tela.mostrar).call("data_e_hora", {})
    await tela.esperar()
    await asyncio.sleep(0)
    assert "agora" in resultado


# Agenda


async def test_agenda_devolve_o_periodo_e_os_compromissos() -> None:
    eventos = [{"titulo": "Reunião", "inicio": "10:00"}]
    agenda = AgendaFalsa(eventos)
    resultado = await criar(calendar=agenda).call("agenda", {"periodo": "amanha"})
    assert agenda.periodos == ["amanha"]
    assert resultado == {"periodo": "Amanhã", "compromissos": eventos}


@pytest.mark.parametrize("argumentos", [{}, {"periodo": ""}, {"periodo": "mes"}, {"periodo": None}])
async def test_agenda_com_periodo_ausente_ou_invalido_consulta_hoje(argumentos: dict[str, Any]) -> None:
    agenda = AgendaFalsa()
    resultado = await criar(calendar=agenda).call("agenda", argumentos)
    assert agenda.periodos == ["hoje"]
    assert resultado == {"periodo": "Hoje", "compromissos": []}


async def test_agenda_mostra_os_compromissos_na_tela() -> None:
    tela = Tela()
    eventos = [{"titulo": "Reunião", "inicio": "seg 10:00", "local": "Sala 2"}]
    await criar(calendar=AgendaFalsa(eventos), show_card=tela.mostrar).call("agenda", {"periodo": "semana"})
    dados, desenhar = await tela.esperar()
    assert dados == {"view": "agenda", "data": {"title": "Próximos 7 dias", "items": [{"time": "seg 10:00", "title": "Reunião"}]}}
    assert _largura_do_png(desenhar(160, "light")) == 160


async def test_agenda_sem_agenda_configurada_devolve_erro() -> None:
    assert "erro" in await criar().call("agenda", {"periodo": "hoje"})


async def test_falha_da_agenda_vira_erro_sem_detalhes() -> None:
    agenda = AgendaFalsa(falha=RuntimeError("https://agenda.invalid/chave-secreta/basic.ics fora do ar"))
    resultado = await criar(calendar=agenda).call("agenda", {"periodo": "hoje"})
    assert list(resultado) == ["erro"]
    assert "chave-secreta" not in resultado["erro"]


# Clima e localização, com rede falsa

GEO: dict[str, Any] = {"results": [{"name": "Belo Horizonte", "admin1": "Minas Gerais", "country": "Brasil", "latitude": -19.92, "longitude": -43.94}]}
PREVISAO: dict[str, Any] = {
    "current": {"temperature_2m": 24.4, "apparent_temperature": 25.7, "weather_code": 2, "precipitation": 0.0},
    "daily": {
        "time": ["2026-03-09", "2026-03-10", "2026-03-11"],
        "weather_code": [61, 0, 95],
        "temperature_2m_max": [27.4, 29.8, 22.1],
        "temperature_2m_min": [18.2, 17.6, 16.3],
        "precipitation_probability_max": [60, 0, None],
    },
}


class RedeFalsa:
    """Substitui o aiohttp visto pelo módulo de ferramentas: responde JSON fixo conforme o endereço."""

    def __init__(self, geo: Any = GEO, previsao: Any = PREVISAO, ip: Any = None) -> None:
        self.respostas = {"geocoding-api.open-meteo.com": geo, "api.open-meteo.com": previsao, "ipinfo.io": ip}
        self.pedidos: list[tuple[str, dict[str, Any]]] = []

    def __getattr__(self, nome: str) -> Any:
        return getattr(aiohttp, nome)

    def ClientSession(self, *args: Any, **kwargs: Any) -> RedeFalsa:  # noqa: N802 (mesmo nome do aiohttp)
        return self

    async def __aenter__(self) -> RedeFalsa:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    def get(self, url: str, params: dict[str, Any] | None = None, **kwargs: Any) -> _Resposta:
        self.pedidos.append((url, dict(params or {})))
        servico = next(nome for nome in self.respostas if f"//{nome}/" in url)
        return _Resposta(self.respostas[servico])

    def enderecos(self, servico: str) -> list[str]:
        return [url for url, _ in self.pedidos if f"//{servico}/" in url]


class _Resposta:
    status = 200

    def __init__(self, corpo: Any) -> None:
        self.corpo = corpo

    async def __aenter__(self) -> _Resposta:
        if isinstance(self.corpo, Exception):
            raise self.corpo
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    async def json(self, **kwargs: Any) -> Any:
        return self.corpo

    def raise_for_status(self) -> None:
        return None


@pytest.fixture
def rede(monkeypatch: pytest.MonkeyPatch) -> Callable[..., RedeFalsa]:
    def instalar(**respostas: Any) -> RedeFalsa:
        falsa = RedeFalsa(**respostas)
        monkeypatch.setattr(tools_module, "aiohttp", falsa)
        return falsa

    return instalar


async def test_previsao_informa_cidade_tempo_agora_e_proximos_dias(rede: Callable[..., RedeFalsa]) -> None:
    rede()
    resultado = await criar().call("previsao_do_tempo", {"cidade": "Belo Horizonte"})
    assert resultado == {
        "cidade": "Belo Horizonte, Minas Gerais, Brasil",
        "agora": {"temperatura_c": 24, "sensacao_c": 26, "tempo": "parcialmente nublado", "codigo": 2},
        "previsao": [
            {"dia": "hoje", "tempo": "chuva fraca", "minima_c": 18, "maxima_c": 27, "chance_de_chuva_pct": 60},
            {"dia": "amanhã", "tempo": "céu limpo", "minima_c": 18, "maxima_c": 30, "chance_de_chuva_pct": 0},
            {"dia": "depois de amanhã", "tempo": "trovoadas", "minima_c": 16, "maxima_c": 22, "chance_de_chuva_pct": None},
        ],
    }


async def test_previsao_busca_a_cidade_pedida_e_usa_as_coordenadas_dela(rede: Callable[..., RedeFalsa]) -> None:
    falsa = rede()
    await criar(default_city="Curitiba").call("previsao_do_tempo", {"cidade": "  Belo Horizonte "})
    (_, busca), (_, previsao) = falsa.pedidos
    assert busca["name"] == "Belo Horizonte"
    assert (previsao["latitude"], previsao["longitude"]) == (-19.92, -43.94)


async def test_previsao_sem_cidade_usa_a_cidade_padrao(rede: Callable[..., RedeFalsa]) -> None:
    falsa = rede()
    await criar(default_city="Curitiba").call("previsao_do_tempo", {})
    assert falsa.pedidos[0][1]["name"] == "Curitiba"
    assert falsa.enderecos("ipinfo.io") == []


async def test_previsao_sem_cidade_e_sem_padrao_pede_a_cidade_sem_acessar_a_rede(rede: Callable[..., RedeFalsa]) -> None:
    falsa = rede()
    resultado = await criar(default_city="").call("previsao_do_tempo", {"cidade": ""})
    assert "cidade" in resultado["erro"].lower()
    assert falsa.pedidos == []


async def test_cidade_nao_encontrada_devolve_erro_com_o_nome(rede: Callable[..., RedeFalsa]) -> None:
    falsa = rede(geo={})
    resultado = await criar().call("previsao_do_tempo", {"cidade": "Lugar Nenhum"})
    assert "Lugar Nenhum" in resultado["erro"]
    assert falsa.enderecos("api.open-meteo.com") == []


async def test_codigo_de_tempo_desconhecido_vira_indefinido(rede: Callable[..., RedeFalsa]) -> None:
    rede(previsao={**PREVISAO, "current": {**PREVISAO["current"], "weather_code": 1234}})
    resultado = await criar().call("previsao_do_tempo", {"cidade": "Belo Horizonte"})
    assert resultado["agora"]["tempo"] == "indefinido"


async def test_cidade_sem_estado_nao_deixa_virgula_sobrando(rede: Callable[..., RedeFalsa]) -> None:
    rede(geo={"results": [{"name": "Singapura", "country": "Singapura", "latitude": 1.29, "longitude": 103.85}]})
    resultado = await criar().call("previsao_do_tempo", {"cidade": "Singapura"})
    assert resultado["cidade"] == "Singapura, Singapura"


async def test_cidade_sem_pais_nao_deixa_virgula_sobrando(rede: Callable[..., RedeFalsa]) -> None:
    rede(geo={"results": [{"name": "Atlântida", "latitude": 0.0, "longitude": 0.0}]})
    resultado = await criar().call("previsao_do_tempo", {"cidade": "Atlântida"})
    assert resultado["cidade"] == "Atlântida"


async def test_falha_do_servico_de_clima_vira_erro_para_o_modelo(rede: Callable[..., RedeFalsa]) -> None:
    rede(previsao=aiohttp.ClientError("fora do ar"))
    resultado = await criar().call("previsao_do_tempo", {"cidade": "Belo Horizonte"})
    assert list(resultado) == ["erro"]


async def test_previsao_mostra_o_clima_na_tela(rede: Callable[..., RedeFalsa]) -> None:
    rede()
    tela = Tela()
    await criar(show_card=tela.mostrar).call("previsao_do_tempo", {"cidade": "Belo Horizonte"})
    dados, desenhar = await tela.esperar()
    assert dados["view"] == "weather"
    assert dados["data"]["city"] == "Belo Horizonte"
    assert dados["data"]["temp"] == 24
    assert dados["data"]["desc"] == "Parcialmente nublado"
    assert [dia["label"] for dia in dados["data"]["days"]] == ["Hoje", "Amanhã", "Depois"]
    assert [dia["rain"] for dia in dados["data"]["days"]] == [60, 0, 0]
    assert _largura_do_png(desenhar(120, "light")) == 120


async def test_previsao_com_erro_nao_mostra_cartao(rede: Callable[..., RedeFalsa]) -> None:
    rede(geo={})
    tela = Tela()
    await criar(show_card=tela.mostrar).call("previsao_do_tempo", {"cidade": "Lugar Nenhum"})
    await asyncio.sleep(0)
    assert tela.cartoes == []


async def test_cidade_automatica_usa_o_ip_publico_da_placa(rede: Callable[..., RedeFalsa]) -> None:
    falsa = rede(ip={"city": "Curitiba"})
    await criar(default_city="auto", client_ip="200.160.2.3").call("previsao_do_tempo", {})
    assert falsa.enderecos("ipinfo.io") == ["https://ipinfo.io/200.160.2.3/json"]
    assert falsa.pedidos[1][1]["name"] == "Curitiba"


@pytest.mark.parametrize("ip", ["192.168.0.50", "10.0.0.7", "127.0.0.1", "", "nao-e-ip"])
async def test_cidade_automatica_nao_envia_ip_da_rede_local(rede: Callable[..., RedeFalsa], ip: str) -> None:
    falsa = rede(ip={"city": "Curitiba"})
    await criar(default_city="AUTO", client_ip=ip).call("previsao_do_tempo", {})
    assert falsa.enderecos("ipinfo.io") == ["https://ipinfo.io/json"]


async def test_cidade_automatica_e_consultada_uma_vez_por_conversa(rede: Callable[..., RedeFalsa]) -> None:
    falsa = rede(ip={"city": "Curitiba"})
    ferramentas = criar(default_city="auto", client_ip="200.160.2.3")
    await ferramentas.call("previsao_do_tempo", {})
    await ferramentas.call("previsao_do_tempo", {})
    assert len(falsa.enderecos("ipinfo.io")) == 1


async def test_cidade_pedida_dispensa_a_localizacao_por_ip(rede: Callable[..., RedeFalsa]) -> None:
    falsa = rede(ip={"city": "Curitiba"})
    await criar(default_city="auto", client_ip="200.160.2.3").call("previsao_do_tempo", {"cidade": "Recife"})
    assert falsa.enderecos("ipinfo.io") == []


async def test_cidade_automatica_nao_identificada_pede_a_cidade(rede: Callable[..., RedeFalsa]) -> None:
    falsa = rede(ip={})
    resultado = await criar(default_city="auto").call("previsao_do_tempo", {})
    assert "cidade" in resultado["erro"].lower()
    assert falsa.enderecos("geocoding-api.open-meteo.com") == []


async def test_falha_na_localizacao_por_ip_vira_erro_para_o_modelo(rede: Callable[..., RedeFalsa]) -> None:
    rede(ip=aiohttp.ClientError("sem resposta"))
    resultado = await criar(default_city="auto").call("previsao_do_tempo", {})
    assert list(resultado) == ["erro"]
