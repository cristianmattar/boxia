"""Cliente MCP da placa: inicialização, lista de ferramentas, chamadas e respostas malformadas."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

from ponte.device import (
    ASSUMED,
    BRIGHTNESS,
    PREVIEW_IMAGE,
    SCREEN_INFO,
    STATUS,
    THEME,
    VOLUME,
    DeviceTools,
)

from conftest import MAC

OUTRO_MAC = "11:22:33:44:55:66"


def texto(valor: Any, erro: bool = False) -> dict[str, Any]:
    """Resultado de tools/call no formato do firmware: o retorno vem como texto dentro de content."""
    conteudo = valor if isinstance(valor, str) else json.dumps(valor)
    return {"result": {"content": [{"type": "text", "text": conteudo}], "isError": erro}}


class PlacaFalsa:
    """Faz o papel da placa: guarda os pedidos da ponte e responde por on_message, como o WebSocket faria."""

    def __init__(
        self,
        device: str = MAC,
        paginas: list[list[str]] | None = None,
        chamadas: dict[str, dict[str, Any]] | None = None,
        muda: bool = False,
    ) -> None:
        self.paginas = paginas if paginas is not None else [[VOLUME, BRIGHTNESS]]
        self.chamadas = chamadas or {}
        self.muda = muda
        self.pedidos: list[dict[str, Any]] = []
        self.mensagens: list[dict[str, Any]] = []
        self.cliente = DeviceTools(self.send, device)

    async def send(self, mensagem: dict[str, Any]) -> None:
        self.mensagens.append(mensagem)
        pedido = mensagem["payload"]
        self.pedidos.append(pedido)
        if self.muda:
            return
        resposta = {"jsonrpc": "2.0", "id": pedido["id"], **self.responder(pedido)}
        # A resposta chega depois, em outra volta do laço, como numa conexão de verdade.
        asyncio.get_running_loop().call_soon(self.cliente.on_message, resposta)

    def responder(self, pedido: dict[str, Any]) -> dict[str, Any]:
        metodo, parametros = pedido["method"], pedido.get("params", {})
        if metodo == "initialize":
            return {"result": {"protocolVersion": "2024-11-05", "serverInfo": {"name": "placa-de-teste"}}}
        if metodo == "tools/list":
            indice = int(parametros.get("cursor") or 0)
            resultado: dict[str, Any] = {"tools": [{"name": nome} for nome in self.paginas[indice]]}
            if indice + 1 < len(self.paginas):
                resultado["nextCursor"] = str(indice + 1)
            return {"result": resultado}
        if metodo == "tools/call":
            return self.chamadas.get(parametros["name"], texto(True))
        return {"error": {"code": -32601, "message": f"Método desconhecido: {metodo}"}}

    def metodos(self) -> list[str]:
        return [p["method"] for p in self.pedidos]

    def ferramentas_chamadas(self) -> list[str]:
        return [p["params"]["name"] for p in self.pedidos if p["method"] == "tools/call"]


# Inicialização e lista de ferramentas


async def test_pedidos_seguem_o_formato_mcp_do_firmware() -> None:
    placa = PlacaFalsa()
    await placa.cliente.start()
    assert all(m["type"] == "mcp" for m in placa.mensagens)
    assert all(p["jsonrpc"] == "2.0" for p in placa.pedidos)
    ids = [p["id"] for p in placa.pedidos]
    assert len(set(ids)) == len(ids)


async def test_inicializa_antes_de_listar_as_ferramentas() -> None:
    placa = PlacaFalsa()
    await placa.cliente.start()
    assert placa.metodos()[:2] == ["initialize", "tools/list"]


async def test_lista_de_ferramentas_fica_conhecida() -> None:
    placa = PlacaFalsa(paginas=[[VOLUME, BRIGHTNESS]])
    await placa.cliente.start()
    assert placa.cliente.known
    assert placa.cliente.tools == {VOLUME, BRIGHTNESS}


async def test_lista_paginada_segue_o_cursor_ate_o_fim() -> None:
    placa = PlacaFalsa(paginas=[[VOLUME], [BRIGHTNESS], [THEME]])
    await placa.cliente.start()
    cursores = [p["params"]["cursor"] for p in placa.pedidos if p["method"] == "tools/list"]
    assert cursores == ["", "1", "2"]
    assert placa.cliente.tools == {VOLUME, BRIGHTNESS, THEME}


async def test_consulta_a_tela_quando_a_placa_tem_a_ferramenta() -> None:
    placa = PlacaFalsa(
        paginas=[[VOLUME, SCREEN_INFO]],
        chamadas={SCREEN_INFO: texto({"width": 240, "height": 240, "monochrome": False})},
    )
    await placa.cliente.start()
    assert placa.ferramentas_chamadas() == [SCREEN_INFO]
    assert placa.cliente.screen["width"] == 240
    assert placa.cliente.screen["monochrome"] is False


async def test_le_o_tema_no_estado_do_aparelho() -> None:
    placa = PlacaFalsa(
        paginas=[[STATUS]],
        chamadas={STATUS: texto({"audio_speaker": {"volume": 70}, "screen": {"brightness": 100, "theme": "dark"}})},
    )
    await placa.cliente.start()
    assert placa.ferramentas_chamadas() == [STATUS]
    assert placa.cliente.theme == "dark"


async def test_tema_padrao_e_claro() -> None:
    placa = PlacaFalsa(paginas=[[VOLUME]])
    await placa.cliente.start()
    assert placa.cliente.theme == "light"


async def test_nao_consulta_tela_nem_estado_que_a_placa_nao_tem() -> None:
    placa = PlacaFalsa(paginas=[[VOLUME]])
    await placa.cliente.start()
    assert placa.ferramentas_chamadas() == []


async def test_placa_sem_mcp_continua_com_as_ferramentas_padrao() -> None:
    placa = PlacaFalsa()
    placa.responder = lambda pedido: {"error": {"code": -32601, "message": "sem MCP"}}  # type: ignore[method-assign]
    await placa.cliente.start()
    assert not placa.cliente.known
    assert placa.cliente.has(VOLUME)


# Tela


async def test_mostra_imagens_com_tela_colorida() -> None:
    placa = PlacaFalsa(
        paginas=[[PREVIEW_IMAGE, SCREEN_INFO]],
        chamadas={SCREEN_INFO: texto({"width": 240, "height": 240, "monochrome": False})},
    )
    await placa.cliente.start()
    assert placa.cliente.can_show_images


async def test_nao_mostra_imagens_com_tela_monocromatica() -> None:
    placa = PlacaFalsa(
        paginas=[[PREVIEW_IMAGE, SCREEN_INFO]],
        chamadas={SCREEN_INFO: texto({"width": 128, "height": 64, "monochrome": True})},
    )
    await placa.cliente.start()
    assert not placa.cliente.can_show_images


async def test_nao_mostra_imagens_sem_a_ferramenta_de_imagem() -> None:
    placa = PlacaFalsa(paginas=[[VOLUME]])
    await placa.cliente.start()
    assert not placa.cliente.can_show_images


# has


async def test_antes_da_lista_valem_as_ferramentas_padrao() -> None:
    cliente = PlacaFalsa().cliente
    assert not cliente.known
    assert all(cliente.has(nome) for nome in ASSUMED)
    assert {VOLUME, BRIGHTNESS, THEME, STATUS} <= ASSUMED
    assert not cliente.has(PREVIEW_IMAGE)
    assert not cliente.can_show_images


async def test_depois_da_lista_vale_o_que_a_placa_anunciou() -> None:
    placa = PlacaFalsa(paginas=[[VOLUME, PREVIEW_IMAGE]])
    await placa.cliente.start()
    assert placa.cliente.has(VOLUME)
    assert placa.cliente.has(PREVIEW_IMAGE)
    assert not placa.cliente.has(BRIGHTNESS)
    assert not placa.cliente.has(THEME)


async def test_ready_nao_espera_alem_do_limite() -> None:
    cliente = PlacaFalsa(muda=True).cliente
    await asyncio.wait_for(cliente.ready(timeout=0.01), timeout=1)
    assert not cliente.known


async def test_ready_volta_assim_que_a_lista_chega() -> None:
    placa = PlacaFalsa()
    await placa.cliente.start()
    await asyncio.wait_for(placa.cliente.ready(timeout=30), timeout=1)
    assert placa.cliente.known


# Memória por placa


async def test_nova_conexao_da_mesma_placa_ja_conhece_as_ferramentas() -> None:
    primeira = PlacaFalsa(
        paginas=[[VOLUME, PREVIEW_IMAGE, SCREEN_INFO]], chamadas={SCREEN_INFO: texto({"width": 240})}
    )
    await primeira.cliente.start()

    segunda = PlacaFalsa(muda=True).cliente
    assert segunda.known
    assert segunda.tools == {VOLUME, PREVIEW_IMAGE, SCREEN_INFO}
    assert segunda.screen["width"] == 240
    assert not segunda.has(BRIGHTNESS)


async def test_memoria_e_separada_por_placa() -> None:
    await PlacaFalsa(device=MAC, paginas=[[VOLUME]]).cliente.start()
    outra = PlacaFalsa(device=OUTRO_MAC, muda=True).cliente
    assert not outra.known
    assert outra.has(BRIGHTNESS)


async def test_memoria_nao_e_alterada_pela_conexao_seguinte() -> None:
    await PlacaFalsa(paginas=[[VOLUME]]).cliente.start()
    segunda = PlacaFalsa(muda=True).cliente
    segunda.tools.add(BRIGHTNESS)
    segunda.screen["width"] = 1
    terceira = PlacaFalsa(muda=True).cliente
    assert terceira.tools == {VOLUME}
    assert "width" not in terceira.screen


async def test_tema_trocado_vale_para_a_proxima_conexao() -> None:
    placa = PlacaFalsa(paginas=[[THEME]])
    await placa.cliente.start()
    placa.cliente.remember_theme("dark")
    assert placa.cliente.theme == "dark"
    assert PlacaFalsa(muda=True).cliente.theme == "dark"


async def test_falha_na_lista_nao_apaga_a_memoria_da_placa() -> None:
    await PlacaFalsa(paginas=[[VOLUME]]).cliente.start()
    falha = PlacaFalsa()
    falha.responder = lambda pedido: {"error": {"message": "ocupada"}}  # type: ignore[method-assign]
    await falha.cliente.start()
    assert falha.cliente.known
    assert falha.cliente.tools == {VOLUME}


# call: decodificação do resultado


async def test_chamada_envia_nome_e_argumentos() -> None:
    placa = PlacaFalsa()
    await placa.cliente.call(VOLUME, {"volume": 40})
    pedido = placa.pedidos[-1]
    assert pedido["method"] == "tools/call"
    assert pedido["params"] == {"name": VOLUME, "arguments": {"volume": 40}}


async def test_chamada_sem_argumentos_envia_objeto_vazio() -> None:
    placa = PlacaFalsa()
    await placa.cliente.call(STATUS)
    assert placa.pedidos[-1]["params"]["arguments"] == {}


@pytest.mark.parametrize(
    ("conteudo", "esperado"),
    [
        ('{"volume": 70, "rede": {"sinal": "forte"}}', {"volume": 70, "rede": {"sinal": "forte"}}),
        ("true", True),
        ("42", 42),
        ("volume ajustado", "volume ajustado"),
        ("", ""),
    ],
)
async def test_resultado_em_texto_e_decodificado(conteudo: str, esperado: Any) -> None:
    placa = PlacaFalsa(chamadas={STATUS: texto(conteudo)})
    assert await placa.cliente.call(STATUS) == esperado


async def test_resultado_em_varias_partes_e_juntado() -> None:
    resposta = {"result": {"content": [{"type": "text", "text": '{"a":'}, {"type": "text", "text": " 1}"}], "isError": False}}
    placa = PlacaFalsa(chamadas={STATUS: resposta})
    assert await placa.cliente.call(STATUS) == {"a": 1}


async def test_resultado_fora_do_formato_do_firmware_volta_como_veio() -> None:
    placa = PlacaFalsa(chamadas={STATUS: {"result": {"volume": 70}}})
    assert await placa.cliente.call(STATUS) == {"volume": 70}


async def test_iserror_verdadeiro_vira_excecao_com_o_texto_da_placa() -> None:
    placa = PlacaFalsa(chamadas={VOLUME: texto("volume fora do intervalo", erro=True)})
    with pytest.raises(RuntimeError, match="volume fora do intervalo"):
        await placa.cliente.call(VOLUME, {"volume": 500})


async def test_iserror_sem_texto_ainda_vira_excecao() -> None:
    placa = PlacaFalsa(chamadas={VOLUME: {"result": {"content": [], "isError": True}}})
    with pytest.raises(RuntimeError):
        await placa.cliente.call(VOLUME, {"volume": 500})


async def test_erro_json_rpc_vira_excecao_com_a_mensagem() -> None:
    placa = PlacaFalsa(chamadas={VOLUME: {"error": {"code": -32601, "message": "Unknown tool"}}})
    with pytest.raises(RuntimeError, match="Unknown tool"):
        await placa.cliente.call(VOLUME, {"volume": 10})


async def test_erro_json_rpc_em_texto_vira_excecao() -> None:
    placa = PlacaFalsa(chamadas={VOLUME: {"error": "falhou"}})
    with pytest.raises(RuntimeError, match="falhou"):
        await placa.cliente.call(VOLUME, {"volume": 10}, timeout=0.05)


async def test_placa_que_nao_responde_esgota_o_tempo() -> None:
    placa = PlacaFalsa(muda=True)
    with pytest.raises(TimeoutError):
        await placa.cliente.call(VOLUME, {"volume": 10}, timeout=0.01)


async def test_resposta_atrasada_depois_do_tempo_esgotado_e_ignorada() -> None:
    placa = PlacaFalsa(muda=True)
    with pytest.raises(TimeoutError):
        await placa.cliente.call(VOLUME, {"volume": 10}, timeout=0.01)
    placa.cliente.on_message({"jsonrpc": "2.0", "id": placa.pedidos[-1]["id"], **texto(True)})


async def test_chamadas_simultaneas_recebem_cada_uma_a_sua_resposta() -> None:
    placa = PlacaFalsa(muda=True)
    volume = asyncio.create_task(placa.cliente.call(VOLUME, {"volume": 10}, timeout=1))
    estado = asyncio.create_task(placa.cliente.call(STATUS, timeout=1))
    while len(placa.pedidos) < 2:
        await asyncio.sleep(0)
    por_nome = {p["params"]["name"]: p["id"] for p in placa.pedidos}
    # Respostas fora de ordem.
    placa.cliente.on_message({"jsonrpc": "2.0", "id": por_nome[STATUS], **texto({"volume": 10})})
    placa.cliente.on_message({"jsonrpc": "2.0", "id": por_nome[VOLUME], **texto(True)})
    assert await volume is True
    assert await estado == {"volume": 10}


async def test_close_cancela_as_chamadas_pendentes() -> None:
    placa = PlacaFalsa(muda=True)
    chamada = asyncio.create_task(placa.cliente.call(VOLUME, {"volume": 10}, timeout=5))
    while not placa.pedidos:
        await asyncio.sleep(0)
    placa.cliente.close()
    with pytest.raises(asyncio.CancelledError):
        await chamada


# on_message com respostas malformadas


async def _chamada_pendente(placa: PlacaFalsa) -> asyncio.Task[Any]:
    chamada = asyncio.create_task(placa.cliente.call(STATUS, timeout=1))
    while not placa.pedidos:
        await asyncio.sleep(0)
    return chamada


async def _concluir(placa: PlacaFalsa, chamada: asyncio.Task[Any]) -> Any:
    placa.cliente.on_message({"jsonrpc": "2.0", "id": placa.pedidos[-1]["id"], **texto({"ok": True})})
    return await chamada


async def test_resposta_sem_id_e_ignorada() -> None:
    placa = PlacaFalsa(muda=True)
    chamada = await _chamada_pendente(placa)
    placa.cliente.on_message({"jsonrpc": "2.0", "result": {}})
    assert not chamada.done()
    assert await _concluir(placa, chamada) == {"ok": True}


async def test_resposta_com_id_desconhecido_e_ignorada() -> None:
    placa = PlacaFalsa(muda=True)
    chamada = await _chamada_pendente(placa)
    placa.cliente.on_message({"jsonrpc": "2.0", "id": 9999, "result": {}})
    assert not chamada.done()
    assert await _concluir(placa, chamada) == {"ok": True}


async def test_mensagem_vazia_e_ignorada() -> None:
    PlacaFalsa(muda=True).cliente.on_message({})


async def test_resposta_com_id_nulo_e_ignorada() -> None:
    placa = PlacaFalsa(muda=True)
    chamada = await _chamada_pendente(placa)
    try:
        placa.cliente.on_message({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}})
        assert not chamada.done()
    finally:
        await _concluir(placa, chamada)


async def test_resposta_com_id_em_texto_e_ignorada() -> None:
    placa = PlacaFalsa(muda=True)
    chamada = await _chamada_pendente(placa)
    try:
        placa.cliente.on_message({"jsonrpc": "2.0", "id": "abc", "result": {}})
        assert not chamada.done()
    finally:
        await _concluir(placa, chamada)


@pytest.mark.parametrize("identificador", [[1], {"id": 1}])
async def test_resposta_com_id_de_outro_tipo_e_ignorada(identificador: Any) -> None:
    placa = PlacaFalsa(muda=True)
    chamada = await _chamada_pendente(placa)
    try:
        placa.cliente.on_message({"jsonrpc": "2.0", "id": identificador, "result": {}})
        assert not chamada.done()
    finally:
        await _concluir(placa, chamada)
