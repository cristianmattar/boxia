"""Tela de repouso: compromissos e clima que a placa busca sozinha, e a aparência do relógio."""

from __future__ import annotations

import os
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from PIL import Image
from aiohttp import web
from aiohttp.test_utils import TestClient

import ponte.ambient as ambient_module
from ponte.ambient import Ambient
from ponte.assistant.persona import build_prompt
from ponte.assistant.tools import Tools, _clock_option
from ponte.config import Config
from ponte.device import CLOCK_STYLE, GAME, SILENT
from ponte.photo import Photo, to_rgb565
from ponte.server import AMBIENT_PATH, PHOTO_PATH, build_app

from conftest import MAC, SEGREDO
from test_calendar import FUSO, agenda_com, dia_todo, evento, ics, local

Cliente = TestClient[web.Request, web.Application]


def _daqui_a(minutos: int) -> datetime:
    return (datetime.now(ZoneInfo(FUSO)) + timedelta(minutes=minutos)).replace(second=0, microsecond=0)


def _as(momento: datetime, titulo: str, *extras: str) -> str:
    return evento(titulo, local(momento.date(), momento.hour, momento.minute), extras=extras)


class ModoFalso:
    description = "modo de teste"

    async def handle(self, ws: web.WebSocketResponse, device: str, client_ip: str) -> None:
        await ws.close()


@pytest.fixture
def sem_clima(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Troca a consulta do clima por uma resposta fixa e registra de onde ela foi pedida."""
    pedidos: list[str] = []

    async def weather_now(self: Tools) -> dict[str, Any]:
        pedidos.append(self._client_ip)
        return {"temp": 23, "desc": "Garoa fraca", "icon": "w_rain"}

    monkeypatch.setattr(Tools, "weather_now", weather_now)
    return pedidos


# Próximos compromissos


async def test_proximos_vem_em_ordem_sem_os_que_ja_comecaram_e_sem_os_de_dia_todo() -> None:
    cedo, tarde = _daqui_a(90), _daqui_a(200)
    agenda = agenda_com(
        ics(
            _as(tarde, "Dentista"),
            _as(_daqui_a(-30), "Já começou"),
            _as(cedo, "Reunião"),
            evento("Feriado", dia_todo(cedo.date())),
        )
    )
    assert await agenda.upcoming(24, 4) == [(cedo, "Reunião"), (tarde, "Dentista")]


async def test_proximos_respeitam_o_limite_e_o_horizonte() -> None:
    agenda = agenda_com(ics(*[_as(_daqui_a(60 * n), f"Compromisso {n}") for n in (1, 2, 3, 30)]))
    assert [titulo for _, titulo in await agenda.upcoming(24, 2)] == ["Compromisso 1", "Compromisso 2"]
    assert len(await agenda.upcoming(24, 10)) == 3  # o de daqui a 30 horas fica de fora


async def test_cancelado_e_recusado_pelo_dono_nao_geram_aviso() -> None:
    quando = _daqui_a(60)
    dono = "dona@exemplo.com"
    agenda = agenda_com(
        ics(
            _as(quando, "Cancelado", "STATUS:CANCELLED"),
            _as(quando, "Recusado", f"ATTENDEE;PARTSTAT=DECLINED:mailto:{dono}"),
            _as(quando, "Aceito", f"ATTENDEE;PARTSTAT=ACCEPTED:mailto:{dono}"),
        )
    )
    agenda._owners = frozenset({dono})
    assert [titulo for _, titulo in await agenda.upcoming(24, 4)] == ["Aceito"]


async def test_o_mesmo_compromisso_em_duas_agendas_aparece_uma_vez() -> None:
    quando = _daqui_a(60)
    agenda = agenda_com(ics(_as(quando, "Reunião")), ics(_as(quando, "Reunião")))
    assert await agenda.upcoming(24, 4) == [(quando, "Reunião")]


# Dados para a placa


async def test_dados_trazem_compromissos_clima_e_o_tempo_do_aviso(
    carregar_config: Callable[..., Config], sem_clima: list[str]
) -> None:
    quando = _daqui_a(45)
    cfg = carregar_config(CIDADE_PADRAO="Belo Horizonte", AGENDA_AVISO_MIN="15")
    dados = await Ambient(cfg, agenda_com(ics(_as(quando, "Reunião “geral” — time")))).data(MAC, "127.0.0.1")
    assert dados["agenda"] is True and dados["remind_s"] == 900 and dados["next_s"] == ambient_module.POLL_S
    assert dados["weather"] == {"temp": 23, "desc": "Garoa fraca", "icon": "w_rain"}
    (compromisso,) = dados["events"]
    assert compromisso["time"] == f"{quando.hour:02d}:{quando.minute:02d}"
    assert compromisso["title"] == 'Reunião "geral" - time'  # só os sinais que a fonte da placa tem
    assert 44 * 60 <= compromisso["in"] <= 45 * 60


async def test_sem_agenda_e_sem_cidade_a_placa_recebe_so_o_basico(carregar_config: Callable[..., Config]) -> None:
    dados = await Ambient(carregar_config(), None).data(MAC, "127.0.0.1")
    assert dados == {"agenda": False, "remind_s": 600, "next_s": ambient_module.POLL_S}


async def test_agenda_fora_do_ar_nao_apaga_o_que_a_placa_ja_tem(
    carregar_config: Callable[..., Config], caplog: pytest.LogCaptureFixture
) -> None:
    class AgendaQuebrada:
        async def upcoming(self, hours: int, limit: int) -> list[Any]:
            raise RuntimeError("https://agenda.invalid/chave-secreta/basic.ics")

    dados = await Ambient(carregar_config(), AgendaQuebrada()).data(MAC, "127.0.0.1")  # type: ignore[arg-type]
    assert dados["agenda"] is True and "events" not in dados
    assert "chave-secreta" not in caplog.text


async def test_clima_e_consultado_uma_vez_por_local(carregar_config: Callable[..., Config], sem_clima: list[str]) -> None:
    dados = Ambient(carregar_config(CIDADE_PADRAO="auto"), None)
    for _ in range(3):
        await dados.data(MAC, "200.150.10.20")
    await dados.data(MAC, "192.168.0.50")  # endereço da rede local: vale o local da própria ponte
    assert sem_clima == ["200.150.10.20", ""]


@pytest.mark.parametrize(("valor", "minutos"), [("0", 0), ("30", 30), ("999", 120), ("-5", 0)])
def test_aviso_fica_dentro_dos_limites(carregar_config: Callable[..., Config], valor: str, minutos: int) -> None:
    assert carregar_config(AGENDA_AVISO_MIN=valor).agenda_remind_min == minutos


# Endpoint


@pytest.fixture
async def cliente(aiohttp_client: Any, carregar_config: Callable[..., Config]) -> tuple[Cliente, Config]:
    cfg = carregar_config(PONTE_SEGREDO=SEGREDO)
    agenda = agenda_com(ics(_as(_daqui_a(60), "Reunião")))
    return await aiohttp_client(build_app(cfg, ModoFalso(), Ambient(cfg, agenda))), cfg


async def test_placa_autenticada_recebe_os_dados(cliente: tuple[Cliente, Config]) -> None:
    http, cfg = cliente
    resposta = await http.get(AMBIENT_PATH, headers={"Device-Id": MAC, "Authorization": f"Bearer {cfg.device_token(MAC)}"})
    assert resposta.status == 200
    assert [e["title"] for e in (await resposta.json())["events"]] == ["Reunião"]


@pytest.mark.parametrize(
    "cabecalhos",
    [{}, {"Device-Id": MAC}, {"Device-Id": MAC, "Authorization": "Bearer errado"}, {"Authorization": "Bearer x"}],
)
async def test_sem_token_valido_a_agenda_nao_e_entregue(cliente: tuple[Cliente, Config], cabecalhos: dict[str, str]) -> None:
    http, _ = cliente
    resposta = await http.get(AMBIENT_PATH, headers=cabecalhos)
    assert resposta.status == 401 and "Reunião" not in await resposta.text()


async def test_navegador_nao_recebe_os_dados(cliente: tuple[Cliente, Config]) -> None:
    http, cfg = cliente
    cabecalhos = {"Device-Id": MAC, "Authorization": f"Bearer {cfg.device_token(MAC)}", "Origin": "http://pagina.local"}
    assert (await http.get(AMBIENT_PATH, headers=cabecalhos)).status == 403


# Foto de fundo


def _pixel(dados: bytes, largura: int, x: int, y: int) -> tuple[int, int, int]:
    """Um pixel RGB565 de volta para 8 bits por cor (só os bits que sobraram)."""
    valor = int.from_bytes(dados[(y * largura + x) * 2 :][:2], "little")
    return (valor >> 11) << 3, ((valor >> 5) & 0x3F) << 2, (valor & 0x1F) << 3


def test_foto_vira_rgb565_no_tamanho_da_tela_cortada_pelo_centro() -> None:
    larga = Image.new("RGB", (400, 100), (255, 0, 0))
    larga.paste((0, 0, 255), (100, 0, 300, 100))  # do corte quadrado pelo centro só sobra azul
    dados = to_rgb565(larga, 24, 24)
    assert len(dados) == 24 * 24 * 2
    assert _pixel(dados, 24, 0, 0) == _pixel(dados, 24, 12, 12) == _pixel(dados, 24, 23, 23) == (0, 0, 248)


async def test_sem_arquivo_nao_ha_foto(pasta_de_fotos: Path) -> None:
    foto = Photo(pasta_de_fotos)
    assert foto.version() == "" and await foto.pixels(240, 240) is None


async def test_versao_muda_quando_a_foto_muda(pasta_de_fotos: Path) -> None:
    arquivo = pasta_de_fotos / "fundo.png"
    Image.new("RGB", (64, 64), (0, 255, 0)).save(arquivo)
    foto = Photo(pasta_de_fotos)
    antes = foto.version()
    assert antes and _pixel(await foto.pixels(32, 32) or b"", 32, 5, 5) == (0, 252, 0)
    Image.new("RGB", (80, 80), (255, 255, 255)).save(arquivo)
    os.utime(arquivo, ns=(1, 1))
    assert foto.version() not in ("", antes)
    assert _pixel(await foto.pixels(32, 32) or b"", 32, 5, 5) == (248, 252, 248)


async def test_arquivo_que_nao_e_imagem_e_ignorado(pasta_de_fotos: Path) -> None:
    (pasta_de_fotos / "fundo.jpg").write_bytes(b"isto nao e uma imagem")
    foto = Photo(pasta_de_fotos)
    assert await foto.pixels(240, 240) is None
    assert foto.version() == ""  # a placa deixa de ser avisada de uma foto que não existe de fato


async def test_dados_da_tela_de_repouso_avisam_da_foto(carregar_config: Callable[..., Config], pasta_de_fotos: Path) -> None:
    ambiente = Ambient(carregar_config(), None)
    assert "photo" not in await ambiente.data(MAC, "127.0.0.1")
    Image.new("RGB", (64, 64), (0, 0, 0)).save(pasta_de_fotos / "fundo.webp")
    assert (await ambiente.data(MAC, "127.0.0.1"))["photo"] == ambiente.photos[0].version() != ""
    assert "photo2" not in await ambiente.data(MAC, "127.0.0.1")
    Image.new("RGB", (64, 64), (9, 9, 9)).save(pasta_de_fotos / "fundo2.png")
    assert (await ambiente.data(MAC, "127.0.0.1"))["photo2"] == ambiente.photos[1].version() != ""


async def test_a_segunda_foto_e_entregue_pelo_numero(cliente: tuple[Cliente, Config], pasta_de_fotos: Path) -> None:
    http, cfg = cliente
    cabecalhos = {"Device-Id": MAC, "Authorization": f"Bearer {cfg.device_token(MAC)}"}
    Image.new("RGB", (64, 64), (255, 0, 0)).save(pasta_de_fotos / "fundo.png")
    Image.new("RGB", (64, 64), (0, 255, 0)).save(pasta_de_fotos / "fundo2.png")
    for numero, cor in (("1", (248, 0, 0)), ("2", (0, 252, 0))):
        resposta = await http.get(PHOTO_PATH, params={"w": "32", "h": "32", "n": numero}, headers=cabecalhos)
        assert _pixel(await resposta.read(), 32, 5, 5) == cor
    for numero in ("0", "3", "x"):
        assert (await http.get(PHOTO_PATH, params={"w": "32", "h": "32", "n": numero}, headers=cabecalhos)).status == 400


async def test_placa_autenticada_baixa_a_foto_no_tamanho_da_tela(cliente: tuple[Cliente, Config], pasta_de_fotos: Path) -> None:
    http, cfg = cliente
    cabecalhos = {"Device-Id": MAC, "Authorization": f"Bearer {cfg.device_token(MAC)}"}
    assert (await http.get(PHOTO_PATH, params={"w": "240", "h": "240"}, headers=cabecalhos)).status == 404
    Image.new("RGB", (300, 300), (255, 0, 0)).save(pasta_de_fotos / "fundo.jpg")
    resposta = await http.get(PHOTO_PATH, params={"w": "240", "h": "135"}, headers=cabecalhos)
    assert resposta.status == 200 and resposta.content_length == 240 * 135 * 2
    assert len(await resposta.read()) == 240 * 135 * 2


@pytest.mark.parametrize("tamanho", [{}, {"w": "240"}, {"w": "abc", "h": "240"}, {"w": "8", "h": "240"}, {"w": "240", "h": "9000"}])
async def test_tamanho_de_tela_invalido_e_recusado(cliente: tuple[Cliente, Config], tamanho: dict[str, str]) -> None:
    http, cfg = cliente
    cabecalhos = {"Device-Id": MAC, "Authorization": f"Bearer {cfg.device_token(MAC)}"}
    assert (await http.get(PHOTO_PATH, params=tamanho, headers=cabecalhos)).status == 400


async def test_sem_token_valido_a_foto_nao_e_entregue(cliente: tuple[Cliente, Config], pasta_de_fotos: Path) -> None:
    http, cfg = cliente
    Image.new("RGB", (64, 64), (255, 0, 0)).save(pasta_de_fotos / "fundo.jpg")
    assert (await http.get(PHOTO_PATH, params={"w": "240", "h": "240"}, headers={"Device-Id": MAC})).status == 401
    navegador = {"Device-Id": MAC, "Authorization": f"Bearer {cfg.device_token(MAC)}", "Origin": "http://pagina.local"}
    assert (await http.get(PHOTO_PATH, params={"w": "240", "h": "240"}, headers=navegador)).status == 403


# Aparência do relógio


class PlacaComRelogio:
    def __init__(self, com_relogio: bool = True, com_foto: bool | None = None) -> None:
        self.com_relogio = com_relogio
        self.com_foto = com_foto
        self.estilo = {"face": "completo", "background": "tema"}
        self.chamadas: list[tuple[str, dict[str, Any]]] = []

    def has(self, ferramenta: str) -> bool:
        return self.com_relogio and ferramenta == CLOCK_STYLE

    async def call(self, nome: str, argumentos: dict[str, Any] | None = None) -> Any:
        argumentos = argumentos or {}
        self.chamadas.append((nome, argumentos))
        self.estilo.update({chave: valor for chave, valor in argumentos.items() if valor})
        return dict(self.estilo) if self.com_foto is None else {**self.estilo, "photo": self.com_foto}


def _ferramentas(placa: PlacaComRelogio) -> Tools:
    return Tools(FUSO, "", device=placa)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [(None, ""), ("", ""), ("noite", "noite"), (" Por do Sol ", "por_do_sol"), ("pôr-do-sol", "por_do_sol"), ("neon", None)],
)
def test_opcao_do_relogio_vira_o_nome_que_a_placa_entende(valor: Any, esperado: str | None) -> None:
    assert _clock_option(valor, ("noite", "por_do_sol")) == esperado


def test_estilo_do_relogio_so_aparece_quando_a_placa_tem_a_ferramenta() -> None:
    assert "estilo_do_relogio" in {d["name"] for d in _ferramentas(PlacaComRelogio()).declarations()}
    assert "estilo_do_relogio" not in {d["name"] for d in _ferramentas(PlacaComRelogio(False)).declarations()}


async def test_troca_so_o_que_foi_pedido_e_informa_as_opcoes() -> None:
    placa = PlacaComRelogio()
    resposta = await _ferramentas(placa).call("estilo_do_relogio", {"fundo": "Aurora"})
    assert placa.chamadas == [(CLOCK_STYLE, {"face": "", "background": "aurora"})]
    assert resposta["mostrador"] == "completo" and resposta["fundo"] == "aurora"
    assert "agenda" in resposta["mostradores"] and "floresta" in resposta["fundos"]


async def test_fundo_de_foto_sem_a_foto_na_placa_explica_o_que_falta() -> None:
    sem = await _ferramentas(PlacaComRelogio(com_foto=False)).call("estilo_do_relogio", {"fundo": "foto"})
    assert sem["ok"] is True and sem["fundo"] == "foto" and "pasta fotos" in sem["aviso"]
    com = await _ferramentas(PlacaComRelogio(com_foto=True)).call("estilo_do_relogio", {"fundo": "foto"})
    assert com["fundo"] == "foto" and "aviso" not in com


async def test_opcao_que_nao_existe_nao_chega_a_placa() -> None:
    placa = PlacaComRelogio()
    resposta = await _ferramentas(placa).call("estilo_do_relogio", {"mostrador": "analógico"})
    assert "erro" in resposta and placa.chamadas == []


def test_instrucoes_citam_o_relogio_so_quando_ele_existe() -> None:
    base: dict[str, Any] = {
        "name": "Boxia", "feminine": None, "timezone": FUSO, "text_to_speech": False, "tools": True, "search": False,
    }  # fmt: skip
    assert "relógio de repouso" in build_prompt(**base, clock_style=True)
    assert "relógio de repouso" not in build_prompt(**base)


# Modo silencioso


class PlacaComSilencioso:
    def __init__(self, com_silencioso: bool = True, resposta: Any = None) -> None:
        self.com_silencioso = com_silencioso
        self.resposta = resposta
        self.silencioso = False
        self.chamadas: list[tuple[str, dict[str, Any]]] = []

    def has(self, ferramenta: str) -> bool:
        return self.com_silencioso and ferramenta == SILENT

    async def call(self, nome: str, argumentos: dict[str, Any] | None = None) -> Any:
        argumentos = argumentos or {}
        self.chamadas.append((nome, argumentos))
        if self.resposta is not None:
            return self.resposta
        if argumentos["enabled"] >= 0:
            self.silencioso = argumentos["enabled"] == 1
        return {"silent": self.silencioso}


def _com_silencioso(placa: PlacaComSilencioso) -> Tools:
    return Tools(FUSO, "", device=placa)  # type: ignore[arg-type]


def test_modo_silencioso_so_aparece_quando_a_placa_tem_a_ferramenta() -> None:
    assert "modo_silencioso" in {d["name"] for d in _com_silencioso(PlacaComSilencioso()).declarations()}
    assert "modo_silencioso" not in {d["name"] for d in _com_silencioso(PlacaComSilencioso(False)).declarations()}


@pytest.mark.parametrize(("ativar", "enviado"), [(True, 1), ("sim", 1), (False, 0), ("false", 0), (None, -1), ("", -1)])
async def test_pedido_vira_o_valor_que_a_placa_espera(ativar: Any, enviado: int) -> None:
    placa = PlacaComSilencioso()
    await _com_silencioso(placa).call("modo_silencioso", {} if ativar is None else {"ativar": ativar})
    assert placa.chamadas == [(SILENT, {"enabled": enviado})]


async def test_resposta_diz_o_que_o_modo_silencioso_faz() -> None:
    placa = PlacaComSilencioso()
    ligado = await _com_silencioso(placa).call("modo_silencioso", {"ativar": True})
    assert ligado["silencioso"] is True and "sem tocar" in ligado["efeito"] and "Alarmes" in ligado["efeito"]
    desligado = await _com_silencioso(placa).call("modo_silencioso", {"ativar": False})
    assert desligado["silencioso"] is False and "voltam a tocar" in desligado["efeito"]


async def test_resposta_inesperada_da_placa_sobre_o_silencioso_vira_erro() -> None:
    assert "erro" in await _com_silencioso(PlacaComSilencioso(resposta="ok")).call("modo_silencioso", {})


def test_instrucoes_citam_o_modo_silencioso_so_quando_ele_existe() -> None:
    base: dict[str, Any] = {
        "name": "Boxia", "feminine": None, "timezone": FUSO, "text_to_speech": False, "tools": True, "search": False,
    }  # fmt: skip
    assert "modo silencioso" in build_prompt(**base, silent=True)
    assert "modo silencioso" not in build_prompt(**base)


# Jogo


class PlacaComJogo:
    def __init__(self, com_toque: bool = True) -> None:
        self.com_toque = com_toque
        self.chamadas: list[str] = []

    def has(self, ferramenta: str) -> bool:
        return self.com_toque and ferramenta == GAME

    async def call(self, nome: str, argumentos: dict[str, Any] | None = None) -> Any:
        self.chamadas.append(nome)
        return True


def test_jogo_so_aparece_em_placas_com_toque() -> None:
    com = Tools(FUSO, "", device=PlacaComJogo())  # type: ignore[arg-type]
    sem = Tools(FUSO, "", device=PlacaComJogo(com_toque=False))  # type: ignore[arg-type]
    assert "abrir_jogo" in {d["name"] for d in com.declarations()}
    assert "abrir_jogo" not in {d["name"] for d in sem.declarations()}


async def test_abrir_o_jogo_chama_a_placa() -> None:
    placa = PlacaComJogo()
    resposta = await Tools(FUSO, "", device=placa).call("abrir_jogo", {})  # type: ignore[arg-type]
    assert resposta["ok"] is True and placa.chamadas == [GAME]


async def test_sem_toque_o_pedido_do_jogo_devolve_erro() -> None:
    placa = PlacaComJogo(com_toque=False)
    resposta = await Tools(FUSO, "", device=placa).call("abrir_jogo", {})  # type: ignore[arg-type]
    assert "erro" in resposta and placa.chamadas == []


def test_instrucoes_citam_o_jogo_so_quando_ele_existe() -> None:
    base: dict[str, Any] = {
        "name": "Boxia", "feminine": None, "timezone": FUSO, "text_to_speech": False, "tools": True, "search": False,
    }  # fmt: skip
    assert "quebrar blocos" in build_prompt(**base, game=True)
    assert "quebrar blocos" not in build_prompt(**base)


# Placas sem toque


async def test_gesto_do_relogio_so_e_ensinado_a_placas_com_toque() -> None:
    class Placa(PlacaComRelogio):
        def __init__(self, toque: bool) -> None:
            super().__init__()
            self.toque = toque

        async def call(self, nome: str, argumentos: dict[str, Any] | None = None) -> Any:
            return {**await super().call(nome, argumentos), "touch": self.toque}

    com = await _ferramentas(Placa(True)).call("estilo_do_relogio", {})
    sem = await _ferramentas(Placa(False)).call("estilo_do_relogio", {})
    assert "tocar em Aparência" in com["pelo_toque"] and "pelo_toque" not in sem


async def test_botao_do_silencioso_so_e_ensinado_a_placas_com_toque() -> None:
    com = await _com_silencioso(PlacaComSilencioso(resposta={"silent": True, "touch": True})).call("modo_silencioso", {})
    sem = await _com_silencioso(PlacaComSilencioso(resposta={"silent": True, "touch": False})).call("modo_silencioso", {})
    antigo = await _com_silencioso(PlacaComSilencioso(resposta={"silent": True})).call("modo_silencioso", {})
    assert "tocar em Silencioso" in com["pelo_toque"]
    assert "pelo_toque" not in sem and "pelo_toque" not in antigo


def test_jogo_da_tela_nao_toma_o_lugar_dos_jogos_de_conversa() -> None:
    declaracao = next(d for d in Tools(FUSO, "", device=PlacaComJogo()).declarations() if d["name"] == "abrir_jogo")  # type: ignore[arg-type]
    assert "pergunte" in declaracao["description"] and "charadas" in declaracao["description"]
