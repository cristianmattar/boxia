"""Servidor HTTP e WebSocket: OTA, autenticação da placa, saúde e imagens."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

import pytest
from aiohttp import WSServerHandshakeError, web
from aiohttp.test_utils import TestClient

from ponte.config import Config
from ponte.images import IMAGE_PATH, IMAGES
from ponte.server import CONFIG_KEY, build_app

from conftest import MAC, SEGREDO

OUTRO_MAC = "11:22:33:44:55:66"
WS = "/xiaozhi/v1/"

Cliente = TestClient[web.Request, web.Application]
CriarCliente = Callable[..., Awaitable[Cliente]]


class ModoFalso:
    """Modo de conversa mínimo: registra a conexão, responde uma mensagem e encerra."""

    description = "modo de teste"

    def __init__(self) -> None:
        self.conexoes: list[tuple[str, str]] = []

    async def handle(self, ws: web.WebSocketResponse, device: str, client_ip: str) -> None:
        self.conexoes.append((device, client_ip))
        await ws.send_str("conectado")
        await ws.close()


@pytest.fixture
def modo() -> ModoFalso:
    return ModoFalso()


@pytest.fixture
def criar_cliente(aiohttp_client: Any, carregar_config: Callable[..., Config], modo: ModoFalso) -> CriarCliente:
    """Sobe a ponte com o modo falso. Recebe as variáveis de ambiente da configuração."""

    async def criar(**variaveis: str) -> Cliente:
        variaveis.setdefault("PONTE_SEGREDO", SEGREDO)
        cliente: Cliente = await aiohttp_client(build_app(carregar_config(**variaveis), modo))
        return cliente

    return criar


def config_de(cliente: Cliente) -> Config:
    """Configuração com que a ponte de teste foi montada."""
    return cliente.app[CONFIG_KEY]


def _cabecalhos(cfg: Config, mac: str = MAC) -> dict[str, str]:
    return {"Device-Id": mac, "Authorization": f"Bearer {cfg.device_token(mac)}"}


# OTA


async def test_ota_informa_websocket_e_token(criar_cliente: CriarCliente) -> None:
    cliente = await criar_cliente(PUBLIC_URL="http://192.168.0.10:8000")
    cfg = config_de(cliente)
    resposta = await cliente.post(cfg.ota_path, headers={"Device-Id": MAC}, json={"application": {"version": "2.4.2"}})
    assert resposta.status == 200
    corpo = await resposta.json()
    assert corpo["websocket"] == {"url": "ws://192.168.0.10:8000/xiaozhi/v1/", "token": cfg.device_token(MAC)}


async def test_ota_nao_oferece_atualizacao_de_firmware(criar_cliente: CriarCliente) -> None:
    cliente = await criar_cliente()
    resposta = await cliente.post(
        f"/xiaozhi/ota/{SEGREDO}/", headers={"Device-Id": MAC}, json={"application": {"version": "2.4.2"}}
    )
    corpo = await resposta.json()
    assert corpo["firmware"] == {"version": "2.4.2", "url": ""}
    assert "activation" not in corpo


async def test_ota_informa_a_hora_do_servidor(criar_cliente: CriarCliente) -> None:
    cliente = await criar_cliente()
    resposta = await cliente.post(f"/xiaozhi/ota/{SEGREDO}/", headers={"Device-Id": MAC}, json={})
    hora = (await resposta.json())["server_time"]
    assert hora["timestamp"] > 1_700_000_000_000
    assert hora["timezone_offset"] == -180


@pytest.mark.parametrize(("fuso", "minutos"), [("America/Manaus", -240), ("UTC", 0)])
async def test_ota_informa_o_fuso_configurado(criar_cliente: CriarCliente, fuso: str, minutos: int) -> None:
    cliente = await criar_cliente(FUSO_HORARIO=fuso)
    resposta = await cliente.post(f"/xiaozhi/ota/{SEGREDO}/", headers={"Device-Id": MAC}, json={})
    assert (await resposta.json())["server_time"]["timezone_offset"] == minutos


async def test_ota_usa_a_versao_do_user_agent_sem_corpo(criar_cliente: CriarCliente) -> None:
    cliente = await criar_cliente()
    resposta = await cliente.post(
        f"/xiaozhi/ota/{SEGREDO}/", headers={"Device-Id": MAC, "User-Agent": "bread-compact-wifi/2.4.2"}
    )
    assert resposta.status == 200
    assert (await resposta.json())["firmware"]["version"] == "2.4.2"


async def test_ota_aceita_corpo_que_nao_e_json(criar_cliente: CriarCliente) -> None:
    cliente = await criar_cliente()
    resposta = await cliente.post(f"/xiaozhi/ota/{SEGREDO}/", headers={"Device-Id": MAC}, data=b"isto nao e json")
    assert resposta.status == 200
    assert "websocket" in await resposta.json()


@pytest.mark.parametrize("corpo", [[], "texto", {"application": "2.4.2"}])
async def test_ota_aceita_json_com_formato_inesperado(criar_cliente: CriarCliente, corpo: Any) -> None:
    cliente = await criar_cliente()
    resposta = await cliente.post(f"/xiaozhi/ota/{SEGREDO}/", headers={"Device-Id": MAC}, json=corpo)
    assert resposta.status == 200


@pytest.mark.parametrize("caminho", ["/xiaozhi/ota/", "/xiaozhi/ota/segredo-errado-0123456789abcdef/", "/xiaozhi/ota"])
async def test_ota_sem_o_segredo_no_caminho_nao_existe(criar_cliente: CriarCliente, caminho: str) -> None:
    cliente = await criar_cliente()
    resposta = await cliente.post(caminho, headers={"Device-Id": MAC}, json={})
    assert resposta.status == 404
    assert SEGREDO not in await resposta.text()


async def test_ota_sem_segredo_configurado_fica_no_caminho_padrao(criar_cliente: CriarCliente) -> None:
    cliente = await criar_cliente(PONTE_SEGREDO="")
    resposta = await cliente.post("/xiaozhi/ota/", headers={"Device-Id": MAC}, json={})
    assert resposta.status == 200
    assert (await resposta.json())["websocket"]["token"] == ""


async def test_ota_recusa_placa_fora_da_lista(criar_cliente: CriarCliente) -> None:
    cliente = await criar_cliente(PLACAS_PERMITIDAS=MAC)
    resposta = await cliente.post(f"/xiaozhi/ota/{SEGREDO}/", headers={"Device-Id": OUTRO_MAC}, json={})
    assert resposta.status == 403
    corpo = await resposta.json()
    assert "websocket" not in corpo
    assert corpo["error"]


async def test_ota_recusa_pedido_sem_device_id_quando_ha_lista(criar_cliente: CriarCliente) -> None:
    cliente = await criar_cliente(PLACAS_PERMITIDAS=MAC)
    resposta = await cliente.post(f"/xiaozhi/ota/{SEGREDO}/", json={})
    assert resposta.status == 403


async def test_ota_aceita_placa_da_lista(criar_cliente: CriarCliente) -> None:
    cliente = await criar_cliente(PLACAS_PERMITIDAS=MAC)
    resposta = await cliente.post(f"/xiaozhi/ota/{SEGREDO}/", headers={"Device-Id": "AA-BB-CC-DD-EE-FF"}, json={})
    assert resposta.status == 200


async def test_ota_por_get_responde_que_a_ponte_esta_no_ar(criar_cliente: CriarCliente) -> None:
    cliente = await criar_cliente()
    resposta = await cliente.get(f"/xiaozhi/ota/{SEGREDO}/")
    assert resposta.status == 200
    assert "no ar" in await resposta.text()


async def test_ativacao_responde_ok(criar_cliente: CriarCliente) -> None:
    cliente = await criar_cliente()
    resposta = await cliente.post(f"/xiaozhi/ota/{SEGREDO}/activate")
    assert resposta.status == 200


# WebSocket


async def test_websocket_sem_token_e_recusado(criar_cliente: CriarCliente, modo: ModoFalso) -> None:
    cliente = await criar_cliente()
    with pytest.raises(WSServerHandshakeError) as erro:
        await cliente.ws_connect(WS, headers={"Device-Id": MAC})
    assert erro.value.status == 401
    assert modo.conexoes == []


async def test_websocket_com_token_errado_e_recusado(criar_cliente: CriarCliente, modo: ModoFalso) -> None:
    cliente = await criar_cliente()
    with pytest.raises(WSServerHandshakeError) as erro:
        await cliente.ws_connect(WS, headers={"Device-Id": MAC, "Authorization": "Bearer token-errado"})
    assert erro.value.status == 401
    assert modo.conexoes == []


async def test_websocket_com_token_de_outra_placa_e_recusado(criar_cliente: CriarCliente, modo: ModoFalso) -> None:
    cliente = await criar_cliente()
    cfg = config_de(cliente)
    cabecalhos = {"Device-Id": OUTRO_MAC, "Authorization": f"Bearer {cfg.device_token(MAC)}"}
    with pytest.raises(WSServerHandshakeError) as erro:
        await cliente.ws_connect(WS, headers=cabecalhos)
    assert erro.value.status == 401
    assert modo.conexoes == []


async def test_websocket_de_placa_fora_da_lista_e_recusado(criar_cliente: CriarCliente, modo: ModoFalso) -> None:
    cliente = await criar_cliente(PLACAS_PERMITIDAS=MAC)
    cfg = config_de(cliente)
    with pytest.raises(WSServerHandshakeError) as erro:
        await cliente.ws_connect(WS, headers=_cabecalhos(cfg, OUTRO_MAC))
    assert erro.value.status == 401
    assert modo.conexoes == []


async def test_pedido_comum_sem_token_no_websocket_e_recusado(criar_cliente: CriarCliente) -> None:
    cliente = await criar_cliente()
    resposta = await cliente.get(WS, headers={"Device-Id": MAC})
    assert resposta.status == 401


async def test_websocket_com_token_nao_ascii_e_recusado(criar_cliente: CriarCliente) -> None:
    cliente = await criar_cliente()
    resposta = await cliente.get(WS, headers={"Device-Id": MAC, "Authorization": "Bearer ação"})
    assert resposta.status == 401


async def test_websocket_com_token_valido_chega_ao_modo(criar_cliente: CriarCliente, modo: ModoFalso) -> None:
    cliente = await criar_cliente()
    cfg = config_de(cliente)
    ws = await cliente.ws_connect(WS, headers=_cabecalhos(cfg))
    assert await ws.receive_str() == "conectado"
    await ws.close()
    assert [device for device, _ in modo.conexoes] == [MAC]


async def test_token_obtido_no_ota_abre_o_websocket(criar_cliente: CriarCliente, modo: ModoFalso) -> None:
    cliente = await criar_cliente()
    ota = await (await cliente.post(f"/xiaozhi/ota/{SEGREDO}/", headers={"Device-Id": MAC}, json={})).json()
    ws = await cliente.ws_connect(WS, headers={"Device-Id": MAC, "Authorization": f"Bearer {ota['websocket']['token']}"})
    assert await ws.receive_str() == "conectado"
    await ws.close()
    assert len(modo.conexoes) == 1


async def test_websocket_sem_segredo_dispensa_token(criar_cliente: CriarCliente, modo: ModoFalso) -> None:
    cliente = await criar_cliente(PONTE_SEGREDO="")
    ws = await cliente.ws_connect(WS, headers={"Device-Id": MAC})
    assert await ws.receive_str() == "conectado"
    await ws.close()
    assert len(modo.conexoes) == 1


async def test_modo_recebe_o_ip_da_conexao(criar_cliente: CriarCliente, modo: ModoFalso) -> None:
    cliente = await criar_cliente()
    cfg = config_de(cliente)
    ws = await cliente.ws_connect(WS, headers=_cabecalhos(cfg))
    await ws.receive_str()
    await ws.close()
    assert modo.conexoes == [(MAC, "127.0.0.1")]


async def test_modo_recebe_o_ip_real_atras_do_proxy(criar_cliente: CriarCliente, modo: ModoFalso) -> None:
    cliente = await criar_cliente()
    cfg = config_de(cliente)
    cabecalhos = {**_cabecalhos(cfg), "X-Forwarded-For": "8.8.4.4, 10.0.0.1"}
    ws = await cliente.ws_connect(WS, headers=cabecalhos)
    await ws.receive_str()
    await ws.close()
    assert modo.conexoes == [(MAC, "8.8.4.4")]


# Saúde


async def test_saude_responde_ok(criar_cliente: CriarCliente) -> None:
    cliente = await criar_cliente()
    resposta = await cliente.get("/saude")
    assert resposta.status == 200
    assert (await resposta.text()).strip() == "ok"


async def test_saude_nao_revela_a_configuracao(criar_cliente: CriarCliente) -> None:
    cliente = await criar_cliente()
    texto = await (await cliente.get("/saude")).text()
    assert SEGREDO not in texto


# Imagens


async def test_imagem_desconhecida_nao_existe(criar_cliente: CriarCliente) -> None:
    cliente = await criar_cliente()
    resposta = await cliente.get(f"{IMAGE_PATH}nao-existe.png")
    assert resposta.status == 404


async def test_imagem_guardada_e_entregue_como_png(criar_cliente: CriarCliente) -> None:
    cliente = await criar_cliente()
    png = b"\x89PNG\r\n\x1a\n conteudo de teste"
    token = IMAGES.put(png)
    resposta = await cliente.get(f"{IMAGE_PATH}{token}.png")
    assert resposta.status == 200
    assert resposta.content_type == "image/png"
    assert await resposta.read() == png


async def test_imagem_nao_exige_token_da_placa(criar_cliente: CriarCliente) -> None:
    """A placa baixa o cartão sem cabeçalho de autorização: o endereço aleatório é a proteção."""
    cliente = await criar_cliente()
    token = IMAGES.put(b"png")
    resposta = await cliente.get(f"{IMAGE_PATH}{token}.png")
    assert resposta.status == 200
