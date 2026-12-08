"""Economia de bateria e desligamento por voz: a ponte traduz o pedido e a placa (firmware Boxia) executa."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from ponte.assistant.persona import build_prompt
from ponte.assistant.tools import Tools, _power_time
from ponte.device import ALARM_LIST, POWER_OFF, POWER_SAVING


class PlacaComEconomia:
    """Placa falsa com a ferramenta de economia de bateria: -1 mantém o valor, como no firmware."""

    def __init__(self, com_economia: bool = True, resposta: Any = None, alarmes: list[dict[str, Any]] | None = None) -> None:
        self.com_economia = com_economia
        self.resposta = resposta
        self.alarmes = alarmes
        self.cartoes: list[dict[str, Any]] = []
        self.ajuste = {"dim_seconds": 60, "off_minutes": 0}
        self.chamadas: list[tuple[str, dict[str, Any]]] = []

    def has(self, ferramenta: str) -> bool:
        if ferramenta.startswith("self.boxia.alarm."):
            return self.alarmes is not None
        return self.com_economia and ferramenta in (POWER_SAVING, POWER_OFF)

    async def mostrar(self, nativo: dict[str, Any], desenho: Any) -> None:
        self.cartoes.append(nativo)

    async def call(self, nome: str, argumentos: dict[str, Any] | None = None) -> Any:
        argumentos = argumentos or {}
        self.chamadas.append((nome, argumentos))
        if nome == ALARM_LIST:
            return self.alarmes
        if nome == POWER_OFF:
            return True
        if self.resposta is not None:
            return self.resposta
        for chave, valor in argumentos.items():
            if valor >= 0:
                self.ajuste[chave] = valor
        return dict(self.ajuste)


def _ferramentas(placa: PlacaComEconomia) -> Tools:
    return Tools("America/Sao_Paulo", "", device=placa)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [(None, -1), ("", -1), (0, 0), (120, 120), ("90", 90), (29.6, 30), (3, 10), (99999, 3600), (-5, None), ("já", None)],
)
def test_tempo_vira_o_valor_que_a_placa_espera(valor: Any, esperado: int | None) -> None:
    assert _power_time(valor, 10, 3600) == esperado


def test_economia_so_aparece_quando_a_placa_tem_a_ferramenta() -> None:
    com = {d["name"] for d in _ferramentas(PlacaComEconomia()).declarations()}
    sem = {d["name"] for d in _ferramentas(PlacaComEconomia(com_economia=False)).declarations()}
    assert "economia_de_bateria" in com
    assert "economia_de_bateria" not in sem


async def test_sem_a_ferramenta_na_placa_o_pedido_devolve_erro() -> None:
    placa = PlacaComEconomia(com_economia=False)
    resposta = await _ferramentas(placa).call("economia_de_bateria", {"desligar_apos_min": 30})
    assert "erro" in resposta and placa.chamadas == []


async def test_consulta_sem_parametros_nao_altera_o_ajuste() -> None:
    placa = PlacaComEconomia()
    resposta = await _ferramentas(placa).call("economia_de_bateria", {})
    assert placa.chamadas == [(POWER_SAVING, {"dim_seconds": -1, "off_minutes": -1})]
    assert resposta["tela_escurece"] == "depois de 1 min parado"
    assert resposta["desliga_sozinho"] == "nunca"


async def test_ajuste_muda_so_o_que_foi_pedido() -> None:
    placa = PlacaComEconomia()
    resposta = await _ferramentas(placa).call("economia_de_bateria", {"desligar_apos_min": 90})
    assert placa.chamadas == [(POWER_SAVING, {"dim_seconds": -1, "off_minutes": 90})]
    assert resposta["ok"] is True
    assert resposta["tela_escurece"] == "depois de 1 min parado"
    assert resposta["desliga_sozinho"] == "depois de 1 h 30 min parado"


async def test_zero_desliga_a_etapa() -> None:
    placa = PlacaComEconomia()
    placa.ajuste = {"dim_seconds": 30, "off_minutes": 15}
    resposta = await _ferramentas(placa).call("economia_de_bateria", {"escurecer_apos_s": 0, "desligar_apos_min": 0})
    assert placa.ajuste == {"dim_seconds": 0, "off_minutes": 0}
    assert resposta["tela_escurece"] == "nunca" and resposta["desliga_sozinho"] == "nunca"


async def test_tempos_fora_dos_limites_sao_ajustados_antes_de_ir_para_a_placa() -> None:
    placa = PlacaComEconomia()
    await _ferramentas(placa).call("economia_de_bateria", {"escurecer_apos_s": 2, "desligar_apos_min": 100000})
    assert placa.chamadas == [(POWER_SAVING, {"dim_seconds": 10, "off_minutes": 1440})]


async def test_tempo_invalido_nao_chega_a_placa() -> None:
    placa = PlacaComEconomia()
    resposta = await _ferramentas(placa).call("economia_de_bateria", {"desligar_apos_min": -10})
    assert "erro" in resposta and placa.chamadas == []


async def test_resposta_inesperada_da_placa_vira_erro() -> None:
    resposta = await _ferramentas(PlacaComEconomia(resposta="ok")).call("economia_de_bateria", {})
    assert "erro" in resposta


def test_instrucoes_citam_a_economia_so_quando_ela_existe() -> None:
    base: dict[str, Any] = {
        "name": "Boxia",
        "feminine": None,
        "timezone": "America/Sao_Paulo",
        "text_to_speech": False,
        "tools": True,
        "search": False,
    }
    com = build_prompt(**base, power=True)
    assert "economia de bateria" in com and "modos de energia" in com and "desligar_robo" in com
    assert "economia de bateria" not in build_prompt(**base).lower()


async def test_consulta_mostra_o_ajuste_na_tela_e_ensina_a_mudar() -> None:
    placa = PlacaComEconomia()
    resposta = await Tools("America/Sao_Paulo", "", device=placa, show_card=placa.mostrar).call(  # type: ignore[arg-type]
        "economia_de_bateria", {}
    )
    await asyncio.sleep(0)
    assert "desligue sozinho depois de" in resposta["como_mudar"]
    assert placa.cartoes[-1]["data"] == {
        "title": "Economia de bateria",
        "items": [
            {"title": "Tela escurece", "detail": "Parado, fora do carregador", "value": "1 min"},
            {"title": "Desliga sozinho", "detail": "Parado, fora do carregador", "value": "Nunca"},
        ],
    }


# Desligar por voz


def test_desligar_so_aparece_quando_a_placa_tem_a_ferramenta() -> None:
    assert "desligar_robo" in {d["name"] for d in _ferramentas(PlacaComEconomia()).declarations()}
    assert "desligar_robo" not in {d["name"] for d in _ferramentas(PlacaComEconomia(com_economia=False)).declarations()}


async def test_sem_alarmes_desliga_direto() -> None:
    placa = PlacaComEconomia(alarmes=[])
    resposta = await _ferramentas(placa).call("desligar_robo", {})
    assert resposta["ok"] is True
    assert [nome for nome, _ in placa.chamadas] == [ALARM_LIST, POWER_OFF]


async def test_com_alarme_marcado_avisa_em_vez_de_desligar() -> None:
    placa = PlacaComEconomia(alarmes=[{"id": 1, "seconds": 7200}, {"id": 2, "seconds": 600}])
    resposta = await _ferramentas(placa).call("desligar_robo", {})
    assert resposta["desligado"] is False and "ok" not in resposta
    assert "2 alarmes marcados" in resposta["aviso"] and "não toca" in resposta["aviso"]
    assert POWER_OFF not in [nome for nome, _ in placa.chamadas]


async def test_um_alarme_so_e_citado_no_singular() -> None:
    placa = PlacaComEconomia(alarmes=[{"id": 1, "seconds": 600}])
    assert "1 alarme marcado," in (await _ferramentas(placa).call("desligar_robo", {}))["aviso"]


@pytest.mark.parametrize("confirmar", [True, "true", "sim"])
async def test_confirmado_desliga_mesmo_com_alarme(confirmar: Any) -> None:
    placa = PlacaComEconomia(alarmes=[{"id": 1, "seconds": 600}])
    resposta = await _ferramentas(placa).call("desligar_robo", {"confirmar": confirmar})
    assert resposta["ok"] is True
    assert [nome for nome, _ in placa.chamadas] == [POWER_OFF]


async def test_placa_sem_alarmes_no_firmware_desliga_sem_consultar() -> None:
    placa = PlacaComEconomia()
    assert (await _ferramentas(placa).call("desligar_robo", {}))["ok"] is True
    assert [nome for nome, _ in placa.chamadas] == [POWER_OFF]
