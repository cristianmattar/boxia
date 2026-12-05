"""Agenda pelo endereço iCal: períodos, recorrência, fusos, ordenação e sigilo do endereço.

Os eventos são montados em relação ao dia de hoje no fuso da agenda, e as agendas chegam por um
servidor local de teste (127.0.0.1) ou são colocadas direto na memória da agenda. Nada acessa a rede.
"""

from __future__ import annotations

import itertools
import time
from collections.abc import Awaitable, Callable
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from typing import Any, NamedTuple
from zoneinfo import ZoneInfo

import icalendar
import pytest
from aiohttp import web

import ponte.assistant.calendar as calendar_module
from ponte.assistant.calendar import PERIODS, Calendar, CalendarError

FUSO = "America/Sao_Paulo"
DIAS = ("seg", "ter", "qua", "qui", "sex", "sáb", "dom")
# Parte secreta do endereço iCal usado nos testes: nunca pode aparecer numa mensagem de erro.
CHAVE = "chave-secreta-da-agenda-9f8e7d"

_numero = itertools.count(1)


@pytest.fixture
def hoje() -> date:
    return datetime.now(ZoneInfo(FUSO)).date()


class Quando(NamedTuple):
    """Propriedades DTSTART e DTEND completas, como 'DTSTART;TZID=America/Sao_Paulo:20260105T100000'."""

    inicio: str
    fim: str | None = None


def evento(titulo: str | None, quando: Quando, *, extras: tuple[str, ...] = ()) -> str:
    """Bloco VEVENT com o horário dado e, se houver, linhas extras (RRULE, LOCATION...)."""
    linhas = ["BEGIN:VEVENT", f"UID:evento-{next(_numero)}@teste", "DTSTAMP:20260101T000000Z", quando.inicio]
    if quando.fim:
        linhas.append(quando.fim)
    if titulo is not None:
        linhas.append(f"SUMMARY:{titulo}")
    linhas += [*extras, "END:VEVENT"]
    return "\r\n".join(linhas)


def ics(*eventos: str) -> bytes:
    linhas = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//ponte//testes//PT", *eventos, "END:VCALENDAR", ""]
    return "\r\n".join(linhas).encode()


def local(dia: date, hora: int, minuto: int = 0, duracao_min: int = 60) -> Quando:
    """Início e fim no fuso de São Paulo."""
    comeco = datetime.combine(dia, datetime.min.time()).replace(hour=hora, minute=minuto)
    termino = comeco + timedelta(minutes=duracao_min)
    return Quando(f"DTSTART;TZID={FUSO}:{comeco:%Y%m%dT%H%M%S}", f"DTEND;TZID={FUSO}:{termino:%Y%m%dT%H%M%S}")


def dia_todo(dia: date) -> Quando:
    return Quando(f"DTSTART;VALUE=DATE:{dia:%Y%m%d}", f"DTEND;VALUE=DATE:{dia + timedelta(days=1):%Y%m%d}")


def utc(dia: date, hora: int, minuto: int = 0) -> Quando:
    comeco = datetime.combine(dia, datetime.min.time()).replace(hour=hora, minute=minuto)
    return Quando(f"DTSTART:{comeco:%Y%m%dT%H%M%S}Z", f"DTEND:{comeco + timedelta(hours=1):%Y%m%dT%H%M%S}Z")


def agenda_com(*conteudos: bytes, fuso: str = FUSO) -> Calendar:
    """Agenda com o conteúdo já lido, como se o endereço tivesse acabado de ser consultado."""
    agenda = Calendar([f"https://agenda.invalid/{CHAVE}/{n}.ics" for n in range(len(conteudos))], fuso)
    agenda._cache = [icalendar.Calendar.from_ical(conteudo) for conteudo in conteudos]
    agenda._fetched_at = time.monotonic()
    return agenda


def titulos(eventos: list[dict[str, Any]]) -> list[str]:
    return [e["titulo"] for e in eventos]


# Períodos


def test_periodos_oferecidos_ao_modelo() -> None:
    assert PERIODS == ("hoje", "amanha", "semana")


async def test_hoje_traz_so_os_compromissos_de_hoje(hoje: date) -> None:
    agenda = agenda_com(
        ics(
            evento("Ontem", local(hoje - timedelta(days=1), 10)),
            evento("Reunião", local(hoje, 10)),
            evento("Amanhã", local(hoje + timedelta(days=1), 10)),
        )
    )
    titulo, eventos = await agenda.events("hoje")
    assert titulo == "Hoje"
    assert eventos == [{"titulo": "Reunião", "inicio": "10:00"}]


async def test_amanha_traz_so_os_compromissos_de_amanha(hoje: date) -> None:
    agenda = agenda_com(
        ics(
            evento("Hoje", local(hoje, 10)),
            evento("Dentista", local(hoje + timedelta(days=1), 14, 30)),
            evento("Depois", local(hoje + timedelta(days=2), 10)),
        )
    )
    titulo, eventos = await agenda.events("amanha")
    assert titulo == "Amanhã"
    assert eventos == [{"titulo": "Dentista", "inicio": "14:30"}]


async def test_semana_traz_os_proximos_sete_dias(hoje: date) -> None:
    agenda = agenda_com(
        ics(
            evento("Ontem", local(hoje - timedelta(days=1), 10)),
            evento("Primeiro dia", local(hoje, 8)),
            evento("Último dia", local(hoje + timedelta(days=6), 20)),
            evento("Fora da semana", local(hoje + timedelta(days=7), 8)),
        )
    )
    titulo, eventos = await agenda.events("semana")
    assert titulo == "Próximos 7 dias"
    assert titulos(eventos) == ["Primeiro dia", "Último dia"]


async def test_semana_mostra_o_dia_da_semana_antes_da_hora(hoje: date) -> None:
    depois = hoje + timedelta(days=3)
    agenda = agenda_com(ics(evento("Almoço", local(depois, 12, 15))))
    _, eventos = await agenda.events("semana")
    assert eventos == [{"titulo": "Almoço", "inicio": f"{DIAS[depois.weekday()]} 12:15"}]


async def test_agenda_sem_compromissos_devolve_lista_vazia(hoje: date) -> None:
    agenda = agenda_com(ics(evento("Mês que vem", local(hoje + timedelta(days=30), 10))))
    for periodo in PERIODS:
        _, eventos = await agenda.events(periodo)
        assert eventos == []


# Recorrência


async def test_evento_semanal_aparece_hoje(hoje: date) -> None:
    agenda = agenda_com(ics(evento("Aula", local(hoje - timedelta(days=28), 19), extras=("RRULE:FREQ=WEEKLY",))))
    _, eventos = await agenda.events("hoje")
    assert eventos == [{"titulo": "Aula", "inicio": "19:00"}]


async def test_evento_semanal_aparece_uma_vez_na_semana(hoje: date) -> None:
    primeiro = hoje - timedelta(days=26)  # cai daqui a 2 dias
    agenda = agenda_com(ics(evento("Aula", local(primeiro, 19), extras=("RRULE:FREQ=WEEKLY",))))
    _, eventos = await agenda.events("semana")
    assert eventos == [{"titulo": "Aula", "inicio": f"{DIAS[primeiro.weekday()]} 19:00"}]


async def test_evento_diario_aparece_todos_os_dias_da_semana(hoje: date) -> None:
    agenda = agenda_com(ics(evento("Remédio", local(hoje - timedelta(days=10), 8), extras=("RRULE:FREQ=DAILY",))))
    _, eventos = await agenda.events("semana")
    assert len(eventos) == 7
    assert [e["inicio"].split()[0] for e in eventos] == [DIAS[(hoje + timedelta(days=n)).weekday()] for n in range(7)]


async def test_recorrencia_encerrada_nao_aparece(hoje: date) -> None:
    fim = hoje - timedelta(days=7)
    regra = f"RRULE:FREQ=WEEKLY;UNTIL={fim:%Y%m%d}T235959Z"
    agenda = agenda_com(ics(evento("Curso antigo", local(hoje - timedelta(days=28), 19), extras=(regra,))))
    _, eventos = await agenda.events("semana")
    assert eventos == []


async def test_ocorrencia_excluida_nao_aparece(hoje: date) -> None:
    excecao = f"EXDATE;TZID={FUSO}:{hoje:%Y%m%d}T190000"
    agenda = agenda_com(
        ics(evento("Aula", local(hoje - timedelta(days=28), 19), extras=("RRULE:FREQ=WEEKLY", excecao)))
    )
    _, eventos = await agenda.events("hoje")
    assert eventos == []


# Dia todo


async def test_evento_de_dia_todo_hoje(hoje: date) -> None:
    agenda = agenda_com(ics(evento("Feriado", dia_todo(hoje))))
    _, eventos = await agenda.events("hoje")
    assert eventos == [{"titulo": "Feriado", "inicio": "dia todo"}]


async def test_evento_de_dia_todo_na_semana_mostra_so_o_dia(hoje: date) -> None:
    depois = hoje + timedelta(days=2)
    agenda = agenda_com(ics(evento("Aniversário", dia_todo(depois))))
    _, eventos = await agenda.events("semana")
    assert eventos == [{"titulo": "Aniversário", "inicio": DIAS[depois.weekday()]}]


async def test_evento_de_dia_todo_de_amanha_nao_aparece_hoje(hoje: date) -> None:
    agenda = agenda_com(ics(evento("Feriado", dia_todo(hoje + timedelta(days=1)))))
    _, eventos = await agenda.events("hoje")
    assert eventos == []


# Fusos


async def test_evento_em_utc_e_convertido_para_sao_paulo(hoje: date) -> None:
    agenda = agenda_com(ics(evento("Chamada", utc(hoje, 15))))
    _, eventos = await agenda.events("hoje")
    assert eventos == [{"titulo": "Chamada", "inicio": "12:00"}]


async def test_evento_em_utc_na_madrugada_seguinte_pertence_a_hoje(hoje: date) -> None:
    """01:30 UTC de amanhã são 22:30 de hoje em São Paulo."""
    agenda = agenda_com(ics(evento("Tarde da noite", utc(hoje + timedelta(days=1), 1, 30))))
    _, de_hoje = await agenda.events("hoje")
    _, de_amanha = await agenda.events("amanha")
    assert de_hoje == [{"titulo": "Tarde da noite", "inicio": "22:30"}]
    assert de_amanha == []


async def test_evento_de_outro_fuso_e_convertido(hoje: date) -> None:
    quando = Quando(f"DTSTART;TZID=America/Manaus:{hoje:%Y%m%d}T090000", f"DTEND;TZID=America/Manaus:{hoje:%Y%m%d}T100000")
    agenda = agenda_com(ics(evento("Reunião em Manaus", quando)))
    _, eventos = await agenda.events("hoje")
    assert eventos == [{"titulo": "Reunião em Manaus", "inicio": "10:00"}]


async def test_evento_sem_fuso_vale_no_fuso_da_agenda(hoje: date) -> None:
    quando = Quando(f"DTSTART:{hoje:%Y%m%d}T093000", f"DTEND:{hoje:%Y%m%d}T103000")
    agenda = agenda_com(ics(evento("Sem fuso", quando)))
    _, eventos = await agenda.events("hoje")
    assert eventos == [{"titulo": "Sem fuso", "inicio": "09:30"}]


async def test_fuso_da_agenda_define_a_hora_mostrada() -> None:
    em_manaus = datetime.now(ZoneInfo("America/Manaus")).date()
    agenda = agenda_com(ics(evento("Chamada", Quando(f"DTSTART:{em_manaus:%Y%m%d}T160000Z"))), fuso="America/Manaus")
    _, eventos = await agenda.events("hoje")
    assert eventos == [{"titulo": "Chamada", "inicio": "12:00"}]


# Ordenação e campos


async def test_compromissos_saem_em_ordem_de_horario(hoje: date) -> None:
    agenda = agenda_com(
        ics(
            evento("Noite", local(hoje, 20)),
            evento("Manhã", local(hoje, 8)),
            evento("Tarde em UTC", utc(hoje, 18)),  # 15:00 em São Paulo
            evento("Dia todo", dia_todo(hoje)),
        )
    )
    _, eventos = await agenda.events("hoje")
    assert titulos(eventos) == ["Dia todo", "Manhã", "Tarde em UTC", "Noite"]


async def test_semana_ordena_por_dia_e_depois_por_hora(hoje: date) -> None:
    agenda = agenda_com(
        ics(
            evento("Dia 3 cedo", local(hoje + timedelta(days=3), 7)),
            evento("Dia 1 tarde", local(hoje + timedelta(days=1), 16)),
            evento("Dia 1 cedo", local(hoje + timedelta(days=1), 9)),
        )
    )
    _, eventos = await agenda.events("semana")
    assert titulos(eventos) == ["Dia 1 cedo", "Dia 1 tarde", "Dia 3 cedo"]


async def test_varias_agendas_sao_juntadas_em_ordem(hoje: date) -> None:
    agenda = agenda_com(
        ics(evento("Trabalho 15h", local(hoje, 15)), evento("Trabalho 9h", local(hoje, 9))),
        ics(evento("Pessoal 12h", local(hoje, 12))),
    )
    _, eventos = await agenda.events("hoje")
    assert titulos(eventos) == ["Trabalho 9h", "Pessoal 12h", "Trabalho 15h"]


async def test_local_aparece_quando_informado(hoje: date) -> None:
    agenda = agenda_com(ics(evento("Consulta", local(hoje, 10), extras=("LOCATION:Clínica Central",))))
    _, eventos = await agenda.events("hoje")
    assert eventos == [{"titulo": "Consulta", "inicio": "10:00", "local": "Clínica Central"}]


async def test_evento_sem_titulo(hoje: date) -> None:
    agenda = agenda_com(ics(evento(None, local(hoje, 10))))
    _, eventos = await agenda.events("hoje")
    assert eventos == [{"titulo": "Sem título", "inicio": "10:00"}]


# Leitura do endereço, memória e sigilo

Servir = Callable[[Callable[[web.Request], Awaitable[web.Response]]], Awaitable[str]]


@pytest.fixture
def servir(aiohttp_server: Any) -> Servir:
    """Sobe um servidor local que responde no caminho da agenda e devolve o endereço iCal completo."""

    async def subir(responder: Callable[[web.Request], Awaitable[web.Response]]) -> str:
        app = web.Application()
        app.router.add_get(f"/{CHAVE}/basic.ics", responder)
        servidor = await aiohttp_server(app)
        return f"http://127.0.0.1:{servidor.port}/{CHAVE}/basic.ics"

    return subir


async def test_le_a_agenda_pelo_endereco(servir: Servir, hoje: date) -> None:
    async def responder(_: web.Request) -> web.Response:
        return web.Response(body=ics(evento("Reunião", local(hoje, 10))), content_type="text/calendar")

    agenda = Calendar([await servir(responder)], FUSO)
    assert await agenda.events("hoje") == ("Hoje", [{"titulo": "Reunião", "inicio": "10:00"}])


async def test_consultas_seguidas_usam_a_mesma_leitura(servir: Servir, hoje: date) -> None:
    pedidos = 0

    async def responder(_: web.Request) -> web.Response:
        nonlocal pedidos
        pedidos += 1
        return web.Response(body=ics(evento("Reunião", local(hoje, 10))))

    agenda = Calendar([await servir(responder)], FUSO)
    await agenda.events("hoje")
    await agenda.events("amanha")
    await agenda.events("semana")
    assert pedidos == 1


async def test_falha_depois_de_uma_leitura_boa_usa_a_ultima_leitura(
    servir: Servir, hoje: date, monkeypatch: pytest.MonkeyPatch
) -> None:
    falhando = False
    relogio = SimpleNamespace(agora=1000.0)

    async def responder(_: web.Request) -> web.Response:
        if falhando:
            return web.Response(status=503)
        return web.Response(body=ics(evento("Reunião", local(hoje, 10))))

    monkeypatch.setattr(calendar_module, "time", SimpleNamespace(monotonic=lambda: relogio.agora))
    agenda = Calendar([await servir(responder)], FUSO)
    await agenda.events("hoje")

    falhando = True
    relogio.agora += 3600  # bem depois da validade da leitura
    _, eventos = await agenda.events("hoje")
    assert eventos == [{"titulo": "Reunião", "inicio": "10:00"}]


@pytest.mark.parametrize("status", [404, 403, 500])
async def test_erro_http_nao_revela_o_endereco(servir: Servir, status: int) -> None:
    async def responder(_: web.Request) -> web.Response:
        return web.Response(status=status)

    url = await servir(responder)
    with pytest.raises(CalendarError) as erro:
        await Calendar([url], FUSO).events("hoje")
    _sem_endereco(erro.value, url)
    assert str(status) in str(erro.value)


async def test_conteudo_que_nao_e_ical_nao_revela_o_endereco(servir: Servir) -> None:
    async def responder(_: web.Request) -> web.Response:
        return web.Response(text="<html>Entre na sua conta</html>", content_type="text/html")

    url = await servir(responder)
    with pytest.raises(CalendarError) as erro:
        await Calendar([url], FUSO).events("hoje")
    _sem_endereco(erro.value, url)


async def test_falha_de_conexao_nao_revela_o_endereco(unused_tcp_port: int) -> None:
    url = f"http://127.0.0.1:{unused_tcp_port}/{CHAVE}/basic.ics"
    with pytest.raises(CalendarError) as erro:
        await Calendar([url], FUSO).events("hoje")
    _sem_endereco(erro.value, url)


async def test_endereco_invalido_nao_aparece_no_erro() -> None:
    url = f"nao-e-um-endereco/{CHAVE}/basic.ics"
    with pytest.raises(CalendarError) as erro:
        await Calendar([url], FUSO).events("hoje")
    _sem_endereco(erro.value, url)


async def test_erro_indica_qual_agenda_falhou_pelo_numero(servir: Servir, hoje: date) -> None:
    async def boa(_: web.Request) -> web.Response:
        return web.Response(body=ics(evento("Reunião", local(hoje, 10))))

    async def ruim(_: web.Request) -> web.Response:
        return web.Response(status=404)

    urls = [await servir(boa), await servir(ruim)]
    with pytest.raises(CalendarError, match="agenda 2") as erro:
        await Calendar(urls, FUSO).events("hoje")
    for url in urls:
        _sem_endereco(erro.value, url)


def _sem_endereco(erro: BaseException, url: str) -> None:
    """Nem a mensagem nem as exceções encadeadas mostram o endereço ou a parte secreta dele."""
    atual: BaseException | None = erro
    while atual is not None:
        for texto in (str(atual), repr(atual)):
            assert url not in texto
            assert CHAVE not in texto
        atual = atual.__cause__ or (None if atual.__suppress_context__ else atual.__context__)


# Participantes


def _evento_com_participantes(*linhas: str) -> bytes:
    hoje = datetime.now(ZoneInfo(FUSO)).date()
    corpo = "\r\n".join(
        [
            "BEGIN:VCALENDAR",
            "VERSION:2.0",
            "PRODID:teste",
            "BEGIN:VEVENT",
            "UID:participantes-1",
            "SUMMARY:Reunião de produto",
            f"DTSTART;TZID={FUSO}:{hoje:%Y%m%d}T100000",
            f"DTEND;TZID={FUSO}:{hoje:%Y%m%d}T110000",
            *linhas,
            "END:VEVENT",
            "END:VCALENDAR",
            "",
        ]
    )
    return corpo.encode()


async def test_participantes_aparecem_pelo_nome() -> None:
    agenda = agenda_com(
        _evento_com_participantes(
            "ATTENDEE;CN=Ana Souza;PARTSTAT=ACCEPTED:mailto:ana@exemplo.com",
            "ATTENDEE;PARTSTAT=NEEDS-ACTION:mailto:joao.pereira@exemplo.com",
        )
    )
    _, eventos = await agenda.events("hoje")
    assert eventos[0]["participantes"] == ["Ana Souza", "Joao Pereira"]
    assert "outros_participantes" not in eventos[0]


async def test_quem_recusou_e_salas_ficam_de_fora() -> None:
    agenda = agenda_com(
        _evento_com_participantes(
            "ATTENDEE;CN=Ana Souza;PARTSTAT=ACCEPTED:mailto:ana@exemplo.com",
            "ATTENDEE;CN=Bruno Lima;PARTSTAT=DECLINED:mailto:bruno@exemplo.com",
            "ATTENDEE;CN=Sala 3;CUTYPE=RESOURCE;PARTSTAT=ACCEPTED:mailto:sala3@exemplo.com",
        )
    )
    _, eventos = await agenda.events("hoje")
    assert eventos[0]["participantes"] == ["Ana Souza"]


async def test_muitos_participantes_sao_limitados() -> None:
    linhas = [f"ATTENDEE;CN=Pessoa {i:02d};PARTSTAT=ACCEPTED:mailto:p{i}@exemplo.com" for i in range(12)]
    agenda = agenda_com(_evento_com_participantes(*linhas))
    _, eventos = await agenda.events("hoje")
    assert len(eventos[0]["participantes"]) == 8
    assert eventos[0]["outros_participantes"] == 4


async def test_evento_sem_participantes_nao_ganha_o_campo() -> None:
    agenda = agenda_com(_evento_com_participantes())
    _, eventos = await agenda.events("hoje")
    assert "participantes" not in eventos[0]


async def test_dono_da_agenda_nao_aparece_entre_os_participantes() -> None:
    agenda = Calendar(["https://calendar.google.com/calendar/ical/dono%40exemplo.com/private-abc/basic.ics"], FUSO)
    agenda._cache = [
        icalendar.Calendar.from_ical(
            _evento_com_participantes(
                "ATTENDEE;CN=Dono;PARTSTAT=ACCEPTED:mailto:dono@exemplo.com",
                "ATTENDEE;CN=Ana Souza;PARTSTAT=ACCEPTED:mailto:ana@exemplo.com",
            )
        )
    ]
    agenda._fetched_at = time.monotonic()
    _, eventos = await agenda.events("hoje")
    assert eventos[0]["participantes"] == ["Ana Souza"]
