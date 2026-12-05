"""Alarmes e lembretes: a ponte traduz o pedido em segundos e a placa (firmware Boxia) guarda e toca."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from ponte.assistant.persona import build_prompt
from ponte.assistant.tools import Tools, _alarm_days, _alarm_seconds, _days_text
from ponte.device import ALARM_ADD, ALARM_CANCEL, ALARM_LIST

FUSO = "America/Sao_Paulo"
AGORA = datetime(2026, 12, 7, 10, 0, tzinfo=ZoneInfo(FUSO))


class PlacaComAlarmes:
    """Placa falsa com as ferramentas de alarme do firmware Boxia."""

    def __init__(self, com_alarmes: bool = True, cheia: bool = False) -> None:
        self.com_alarmes = com_alarmes
        self.cheia = cheia
        self.chamadas: list[tuple[str, dict[str, Any]]] = []
        self.pendentes: list[dict[str, Any]] = []

    def has(self, ferramenta: str) -> bool:
        return self.com_alarmes and ferramenta in (ALARM_ADD, ALARM_LIST, ALARM_CANCEL)

    async def call(self, nome: str, argumentos: dict[str, Any] | None = None) -> Any:
        argumentos = argumentos or {}
        self.chamadas.append((nome, argumentos))
        if nome == ALARM_ADD:
            if self.cheia:
                return 0
            self.pendentes.append({"id": len(self.pendentes) + 1, **argumentos})
            return len(self.pendentes)
        if nome == ALARM_LIST:
            return [
                {"id": p["id"], "seconds": p["seconds"], "label": p["label"], "days": p.get("days", 0)}
                for p in self.pendentes
            ]
        if nome == ALARM_CANCEL:
            antes = len(self.pendentes)
            self.pendentes = [p for p in self.pendentes if argumentos["id"] not in (0, p["id"])]
            return antes - len(self.pendentes)
        return None


def _ferramentas(placa: PlacaComAlarmes) -> Tools:
    return Tools(FUSO, "", device=placa)  # type: ignore[arg-type]


# Conversão do pedido em segundos


def test_timer_em_minutos() -> None:
    assert _alarm_seconds({"em_minutos": 10}, AGORA) == 600
    assert _alarm_seconds({"em_minutos": 0.5}, AGORA) == 30


def test_horario_local_vira_segundos() -> None:
    assert _alarm_seconds({"quando": "2026-12-07T10:30"}, AGORA) == 1800
    assert _alarm_seconds({"quando": "2026-12-08T07:00"}, AGORA) == 21 * 3600


@pytest.mark.parametrize(
    "pedido",
    [{}, {"quando": "amanhã cedo"}, {"quando": "2026-12-07T09:00"}, {"em_minutos": 0}, {"em_minutos": "muito"}],
)
def test_pedido_invalido_ou_no_passado_nao_vira_alarme(pedido: dict[str, Any]) -> None:
    assert _alarm_seconds(pedido, AGORA) is None


# Ferramentas oferecidas


def test_alarmes_so_aparecem_com_o_firmware_boxia() -> None:
    com = {d["name"] for d in _ferramentas(PlacaComAlarmes()).declarations()}
    sem = {d["name"] for d in _ferramentas(PlacaComAlarmes(com_alarmes=False)).declarations()}
    assert {"criar_alarme", "listar_alarmes", "cancelar_alarme"} <= com
    assert "criar_alarme" not in sem


async def test_sem_firmware_boxia_criar_alarme_devolve_erro() -> None:
    resposta = await _ferramentas(PlacaComAlarmes(com_alarmes=False)).call("criar_alarme", {"em_minutos": 5})
    assert "erro" in resposta


# Criar, listar e cancelar


async def test_criar_timer_manda_segundos_e_rotulo_para_a_placa() -> None:
    placa = PlacaComAlarmes()
    resposta = await _ferramentas(placa).call("criar_alarme", {"em_minutos": 10, "rotulo": "  Tirar   o bolo "})
    assert placa.chamadas == [(ALARM_ADD, {"seconds": 600, "label": "Tirar o bolo"})]
    assert resposta["ok"] is True and resposta["numero"] == 1
    assert ":" in resposta["quando"]


async def test_alarme_alem_de_31_dias_e_recusado() -> None:
    placa = PlacaComAlarmes()
    resposta = await _ferramentas(placa).call("criar_alarme", {"em_minutos": 40 * 24 * 60})
    assert "erro" in resposta
    assert placa.chamadas == []


async def test_lista_cheia_devolve_erro_claro() -> None:
    resposta = await _ferramentas(PlacaComAlarmes(cheia=True)).call("criar_alarme", {"em_minutos": 5})
    assert "cheia" in resposta["erro"]


async def test_pedido_sem_horario_devolve_erro_sem_chamar_a_placa() -> None:
    placa = PlacaComAlarmes()
    assert "erro" in await _ferramentas(placa).call("criar_alarme", {"rotulo": "Reunião"})
    assert placa.chamadas == []


async def test_listar_mostra_numero_horario_e_rotulo() -> None:
    placa = PlacaComAlarmes()
    ferramentas = _ferramentas(placa)
    await ferramentas.call("criar_alarme", {"em_minutos": 30, "rotulo": "Remédio"})
    resposta = await ferramentas.call("listar_alarmes", {})
    esperado = datetime.now(ZoneInfo(FUSO)) + timedelta(minutes=30)
    alarme = resposta["alarmes"][0]
    assert alarme["numero"] == 1 and alarme["rotulo"] == "Remédio"
    assert f"{esperado.hour:02d}:" in alarme["quando"]


async def test_cancelar_um_e_cancelar_todos() -> None:
    placa = PlacaComAlarmes()
    ferramentas = _ferramentas(placa)
    for minutos in (5, 10, 15):
        await ferramentas.call("criar_alarme", {"em_minutos": minutos})
    assert await ferramentas.call("cancelar_alarme", {"numero": 2}) == {"ok": True, "cancelados": 1}
    assert await ferramentas.call("cancelar_alarme", {"numero": 0}) == {"ok": True, "cancelados": 2}


# Prompt


def _prompt(alarmes: bool) -> str:
    return build_prompt(
        name="", feminine=None, timezone=FUSO, text_to_speech=False, tools=True, search=False, alarms=alarmes
    )


def test_prompt_so_promete_alarmes_quando_existem() -> None:
    assert "criar alarmes, timers e lembretes" in _prompt(True)
    assert "ainda não consegue tocar música, enviar mensagens nem controlar outros aparelhos" in _prompt(True)
    assert "criar alarmes, timers e lembretes" not in _prompt(False)
    assert "criar alarmes ou lembretes" in _prompt(False)


# Alarmes que se repetem na semana. AGORA é uma segunda-feira, 10h.


@pytest.mark.parametrize(
    ("repetir", "mascara"),
    [
        (None, 0),
        ([], 0),
        (["seg", "ter", "qua", "qui", "sex"], 31),
        (["seg", "ter", "qua", "qui", "sex", "sab", "dom"], 127),
        (["Segunda", "quarta-feira", "sáb"], 1 | 4 | 32),
        ("dias_uteis", 31),
        ("todos", 127),
        ("seg, ter", 3),
    ],
)
def test_dias_de_repeticao_viram_mascara(repetir: Any, mascara: int) -> None:
    assert _alarm_days(repetir) == mascara


def test_dia_desconhecido_e_invalido() -> None:
    assert _alarm_days(["seg", "feriado"]) is None


@pytest.mark.parametrize(
    ("mascara", "texto"),
    [(127, "todos os dias"), (31, "de segunda a sexta"), (96, "aos sábados e domingos"), (1, "segunda"),
     (1 | 4 | 16, "segunda, quarta e sexta"), (32 | 64 | 1, "segunda, sábado e domingo")],
)  # fmt: skip
def test_repeticao_falada(mascara: int, texto: str) -> None:
    assert _days_text(mascara) == texto


def test_repetido_toca_hoje_se_o_horario_ainda_nao_passou() -> None:
    assert _alarm_seconds({"quando": "10:30"}, AGORA, 31) == 1800


def test_repetido_com_horario_passado_fica_para_o_proximo_dia_marcado() -> None:
    assert _alarm_seconds({"quando": "07:00"}, AGORA, 31) == 21 * 3600  # terça, 7h
    assert _alarm_seconds({"quando": "07:00"}, AGORA, 1) == (7 * 24 - 3) * 3600  # só segundas: semana que vem


def test_repetido_pula_os_dias_nao_marcados() -> None:
    assert _alarm_seconds({"quando": "10:00"}, AGORA, 32) == 5 * 24 * 3600  # sábado


def test_repetido_aceita_data_completa_e_usa_so_o_horario() -> None:
    assert _alarm_seconds({"quando": "2026-12-25T07:00"}, AGORA, 127) == 21 * 3600


def test_repetido_sem_horario_valido_e_invalido() -> None:
    assert _alarm_seconds({"quando": "cedo"}, AGORA, 31) is None
    assert _alarm_seconds({}, AGORA, 31) is None


async def test_criar_alarme_repetido_manda_os_dias_para_a_placa() -> None:
    placa = PlacaComAlarmes()
    resposta = await _ferramentas(placa).call(
        "criar_alarme", {"quando": "07:00", "repetir": ["seg", "ter", "qua", "qui", "sex"], "rotulo": "Acordar"}
    )
    nome, pedido = placa.chamadas[0]
    assert nome == ALARM_ADD
    assert pedido["days"] == 31 and pedido["label"] == "Acordar"
    assert 5 <= pedido["seconds"] <= 7 * 24 * 3600
    assert resposta["repete"] == "de segunda a sexta"


async def test_alarme_de_uma_vez_nao_manda_dias() -> None:
    placa = PlacaComAlarmes()
    resposta = await _ferramentas(placa).call("criar_alarme", {"em_minutos": 5})
    assert "days" not in placa.chamadas[0][1]
    assert "repete" not in resposta


async def test_repetir_invalido_devolve_erro_sem_chamar_a_placa() -> None:
    placa = PlacaComAlarmes()
    assert "erro" in await _ferramentas(placa).call("criar_alarme", {"quando": "07:00", "repetir": ["feriado"]})
    assert "erro" in await _ferramentas(placa).call("criar_alarme", {"repetir": ["seg"]})
    assert placa.chamadas == []


async def test_listar_diz_quando_o_alarme_se_repete() -> None:
    placa = PlacaComAlarmes()
    ferramentas = _ferramentas(placa)
    await ferramentas.call("criar_alarme", {"quando": "07:00", "repetir": ["sab", "dom"]})
    await ferramentas.call("criar_alarme", {"em_minutos": 5})
    alarmes = (await ferramentas.call("listar_alarmes", {}))["alarmes"]
    assert alarmes[0]["repete"] == "aos sábados e domingos"
    assert "repete" not in alarmes[1]
