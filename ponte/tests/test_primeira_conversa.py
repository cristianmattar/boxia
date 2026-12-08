"""Primeira conversa de uma placa: a sessão espera a lista de ferramentas sem parar de ler a conexão."""

from __future__ import annotations

import asyncio
from typing import Any

from ponte.modes.gemini.session import GeminiSession


class Placa:
    """Placa cuja lista de ferramentas ainda não chegou."""

    def __init__(self) -> None:
        self.pronta = asyncio.Event()

    @property
    def waiting(self) -> bool:
        return not self.pronta.is_set()

    async def ready(self, timeout: float = 1.0) -> None:
        await asyncio.wait_for(self.pronta.wait(), timeout)


class Gemini:
    def __init__(self) -> None:
        self.fim_da_fala = False

    async def send_realtime_input(self, **kwargs: Any) -> None:
        self.fim_da_fala = self.fim_da_fala or bool(kwargs.get("audio_stream_end"))


def _sessao(placa: Placa | None) -> tuple[GeminiSession, list[Any]]:
    sessao = object.__new__(GeminiSession)
    eventos: list[Any] = []
    gemini = Gemini()
    sessao._device = "aa:bb"
    sessao._board = placa  # type: ignore[assignment]
    sessao._background = set()
    sessao._live = None
    sessao._early = None
    sessao._early_stop = False
    sessao._listening = False
    sessao._last_activity = 0.0

    async def conectar() -> Any:
        eventos.append("conectou")
        sessao._live = gemini
        return gemini

    async def encaminhar(live: Any, packet: bytes) -> None:
        eventos.append(packet)

    sessao._connected = conectar  # type: ignore[method-assign]
    sessao._forward = encaminhar  # type: ignore[method-assign]
    return sessao, eventos


async def _ouvir(sessao: GeminiSession) -> None:
    await sessao._on_json({"type": "listen", "state": "start", "mode": "auto"})


async def test_espera_as_ferramentas_sem_travar_e_envia_o_audio_em_ordem() -> None:
    placa = Placa()
    sessao, eventos = _sessao(placa)
    await _ouvir(sessao)  # volta na hora: a leitura da conexão continua
    await sessao._on_audio(b"1")
    await sessao._on_audio(b"2")
    assert eventos == []  # nada vai ao Gemini antes de as ferramentas chegarem
    placa.pronta.set()
    await asyncio.gather(*sessao._background)
    await sessao._on_audio(b"3")
    assert eventos == ["conectou", b"1", b"2", "conectou", b"3"]
    assert sessao._early is None


async def test_placa_que_nao_responde_nao_impede_a_conversa(monkeypatch: Any) -> None:
    monkeypatch.setattr("ponte.modes.gemini.session._TOOLS_WAIT_S", 0.01)
    placa = Placa()

    async def ready(timeout: float = 1.0) -> None:  # como DeviceTools.ready: o prazo vence sem erro
        await asyncio.sleep(timeout)

    placa.ready = ready  # type: ignore[method-assign]
    sessao, eventos = _sessao(placa)
    await _ouvir(sessao)
    await sessao._on_audio(b"1")
    await asyncio.gather(*sessao._background)
    assert eventos == ["conectou", b"1"]


async def test_com_as_ferramentas_ja_conhecidas_conecta_na_hora() -> None:
    placa = Placa()
    placa.pronta.set()
    sessao, eventos = _sessao(placa)
    await _ouvir(sessao)
    assert eventos == ["conectou"] and sessao._early is None


async def test_botao_solto_antes_da_conexao_avisa_o_fim_da_fala() -> None:
    placa = Placa()
    sessao, eventos = _sessao(placa)
    await _ouvir(sessao)
    await sessao._on_audio(b"1")
    await sessao._on_json({"type": "listen", "state": "stop"})
    placa.pronta.set()
    await asyncio.gather(*sessao._background)
    assert eventos == ["conectou", b"1"]
    assert sessao._live.fim_da_fala is True
