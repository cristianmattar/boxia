"""Silêncio: o robô para de ouvir alguns segundos depois de responder, sem cortar respostas lentas."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from ponte.modes.gemini.session import _ANSWER_WAIT_S, _MIN_IDLE_S, GeminiSession


def _sessao(segundos: int, fala: str = "", ferramenta: bool = False) -> GeminiSession:
    sessao = object.__new__(GeminiSession)
    sessao._cfg = SimpleNamespace(gemini_idle_s=segundos)  # type: ignore[assignment]
    sessao._user_text = fala
    sessao._tool_pending = ferramenta
    return sessao


def test_depois_da_resposta_vale_o_tempo_configurado() -> None:
    assert _sessao(10)._silence_limit() == 10


def test_tempo_curto_demais_sobe_para_o_minimo() -> None:
    assert _sessao(0)._silence_limit() == _MIN_IDLE_S


@pytest.mark.parametrize(("fala", "ferramenta"), [("Que horas são?", False), ("", True)])
def test_resposta_a_caminho_ganha_mais_tempo(fala: str, ferramenta: bool) -> None:
    assert _sessao(10, fala, ferramenta)._silence_limit() == _ANSWER_WAIT_S


def test_tempo_longo_configurado_e_respeitado() -> None:
    assert _sessao(300, "Oi")._silence_limit() == 300
