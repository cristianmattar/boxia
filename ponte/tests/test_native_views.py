"""Telas nativas por versão do firmware Boxia: o que a placa não desenha vai como imagem."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import pytest

from ponte.modes.gemini.session import GeminiSession

VALOR = {"view": "value", "data": {"title": "Dólar", "value": "5,70"}}


class Conexao:
    closed = False

    def __init__(self) -> None:
        self.enviados: list[dict[str, Any]] = []

    async def send_str(self, texto: str) -> None:
        self.enviados.append(json.loads(texto))


class Placa:
    """Placa com tela colorida que aceita imagem, como no firmware oficial."""

    can_show_images = True
    theme = "dark"
    screen = {"width": 240}

    def __init__(self) -> None:
        self.chamadas: list[tuple[str, dict[str, Any]]] = []

    async def ready(self, timeout: float = 1.0) -> None:
        return None

    async def call(self, nome: str, argumentos: dict[str, Any] | None = None) -> Any:
        self.chamadas.append((nome, argumentos or {}))
        return True


async def _sessao(features: dict[str, Any]) -> tuple[GeminiSession, Conexao, Placa]:
    sessao = object.__new__(GeminiSession)
    conexao, placa = Conexao(), Placa()
    sessao._ws = conexao  # type: ignore[assignment]
    sessao._session_id = "teste"
    sessao._device = "aa:bb"
    sessao._cfg = SimpleNamespace(public_url="http://ponte.local")  # type: ignore[assignment]
    sessao._board = None
    sessao._native_cards = False
    sessao._native_views = frozenset()
    sessao._background = set()
    sessao._speaking = False
    await sessao._on_json({"type": "hello", "features": features})
    sessao._board = placa  # type: ignore[assignment]
    conexao.enviados.clear()
    return sessao, conexao, placa


def _png(largura: int, tema: str) -> bytes:
    return b"\x89PNG"


@pytest.mark.parametrize("tela", ["value", "list", "text", "timer", "score", "clock"])
async def test_firmware_novo_recebe_todas_as_telas_nativas(tela: str) -> None:
    sessao, conexao, placa = await _sessao({"boxia_ui": True, "boxia_ui_version": 2})
    await sessao._show_card({"view": tela, "data": {}}, _png)
    assert conexao.enviados[0]["type"] == "boxia" and conexao.enviados[0]["view"] == tela
    assert placa.chamadas == []


async def test_firmware_antigo_recebe_a_tela_nova_como_imagem() -> None:
    sessao, conexao, placa = await _sessao({"boxia_ui": True})
    await sessao._show_card(VALOR, _png)
    assert conexao.enviados == []
    assert placa.chamadas[0][0] == "self.screen.preview_image"
    for tarefa in sessao._background:
        tarefa.cancel()


async def test_firmware_antigo_continua_com_as_telas_que_ja_tinha() -> None:
    sessao, conexao, placa = await _sessao({"boxia_ui": True, "boxia_ui_version": 1})
    await sessao._show_card({"view": "score", "data": {}}, _png)
    assert conexao.enviados[0]["view"] == "score" and placa.chamadas == []


async def test_contagem_regressiva_nao_tem_imagem_no_firmware_antigo() -> None:
    sessao, conexao, placa = await _sessao({"boxia_ui": True})
    await sessao._show_card({"view": "timer", "data": {"id": 1}}, None)
    assert conexao.enviados == [] and placa.chamadas == []


async def test_tempo_de_leitura_pedido_pelo_cartao_e_respeitado() -> None:
    sessao, conexao, _ = await _sessao({"boxia_ui": True, "boxia_ui_version": 2})
    await sessao._show_card({"view": "list", "data": {}, "duration_ms": 20000}, _png)
    assert conexao.enviados[0]["duration_ms"] == 20000


async def test_firmware_oficial_recebe_imagem() -> None:
    sessao, conexao, placa = await _sessao({"mcp": False})
    await sessao._show_card(VALOR, _png)
    assert conexao.enviados == [] and placa.chamadas[0][0] == "self.screen.preview_image"
    for tarefa in sessao._background:
        tarefa.cancel()
