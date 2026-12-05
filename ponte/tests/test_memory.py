"""Memória de curto prazo, capacidades declaradas no prompt e horários do sol."""

from __future__ import annotations

import pytest

import ponte.assistant.memory as memory_module
from ponte.assistant.memory import Memory
from ponte.assistant.persona import build_prompt
from ponte.assistant.tools import Tools, _minutes

PLACA = "aa:bb:cc:dd:ee:01"


class Relogio:
    def __init__(self) -> None:
        self.agora = 1000.0

    def __call__(self) -> float:
        return self.agora


@pytest.fixture
def relogio(monkeypatch: pytest.MonkeyPatch) -> Relogio:
    relogio = Relogio()
    monkeypatch.setattr(memory_module.time, "monotonic", relogio)
    return relogio


def test_lembra_das_trocas_na_ordem() -> None:
    memoria = Memory(ttl_s=600)
    memoria.add(PLACA, "Como está o tempo?", "Está garoando.")
    memoria.add(PLACA, "E amanhã?", "Pancadas de chuva.")
    assert memoria.recent(PLACA) == [("Como está o tempo?", "Está garoando."), ("E amanhã?", "Pancadas de chuva.")]


def test_esquece_depois_do_prazo(relogio: Relogio) -> None:
    memoria = Memory(ttl_s=600)
    memoria.add(PLACA, "Oi", "Olá!")
    relogio.agora += 601
    assert memoria.recent(PLACA) == []


def test_guarda_so_as_ultimas_trocas() -> None:
    memoria = Memory(ttl_s=600, max_turns=3)
    for i in range(5):
        memoria.add(PLACA, f"pergunta {i}", f"resposta {i}")
    assert [pessoa for pessoa, _ in memoria.recent(PLACA)] == ["pergunta 2", "pergunta 3", "pergunta 4"]


def test_cada_placa_tem_a_propria_memoria() -> None:
    memoria = Memory(ttl_s=600)
    memoria.add(PLACA, "Oi", "Olá!")
    assert memoria.recent("aa:bb:cc:dd:ee:02") == []


@pytest.mark.parametrize(("pessoa", "robo"), [("", "Olá!"), ("Oi", ""), ("   ", "Olá!")])
def test_fala_vazia_nao_entra(pessoa: str, robo: str) -> None:
    memoria = Memory(ttl_s=600)
    memoria.add(PLACA, pessoa, robo)
    assert memoria.recent(PLACA) == []


def test_prazo_zero_desliga_a_memoria() -> None:
    memoria = Memory(ttl_s=0)
    memoria.add(PLACA, "Oi", "Olá!")
    assert not memoria.enabled
    assert memoria.recent(PLACA) == []


def test_texto_longo_e_cortado() -> None:
    memoria = Memory(ttl_s=600)
    memoria.add(PLACA, "a" * 1000, "b" * 1000)
    pessoa, robo = memoria.recent(PLACA)[0]
    assert len(pessoa) <= 240 and len(robo) <= 240
    assert pessoa.endswith("…")


def test_numero_de_placas_tem_limite() -> None:
    memoria = Memory(ttl_s=600)
    for i in range(200):
        memoria.add(f"placa-{i}", "Oi", "Olá!")
    assert len(memoria._turns) <= 64
    assert memoria.recent("placa-199") == [("Oi", "Olá!")]


def test_esquecer_apaga_a_placa() -> None:
    memoria = Memory(ttl_s=600)
    memoria.add(PLACA, "Oi", "Olá!")
    memoria.forget(PLACA)
    assert memoria.recent(PLACA) == []


# Prompt


def _prompt(**opcoes: object) -> str:
    base: dict[str, object] = {
        "name": "",
        "feminine": None,
        "timezone": "America/Sao_Paulo",
        "text_to_speech": False,
        "tools": True,
        "search": False,
    }
    return build_prompt(**{**base, **opcoes})  # type: ignore[arg-type]


def test_prompt_diz_que_nao_toca_musica_nem_cria_alarme() -> None:
    texto = _prompt()
    assert "tocar música" in texto
    assert "alarmes" in texto
    assert "Nunca ofereça" in texto


def test_prompt_lista_so_o_que_esta_disponivel() -> None:
    simples = _prompt()
    completo = _prompt(calendar=True, device_tools=True, search=True)
    assert "consultar a agenda" not in simples
    assert "ajustar o volume" not in simples
    assert "consultar a agenda" in completo
    assert "ajustar o volume, o brilho e o tema da tela" in completo
    assert "pesquisar na internet" in completo


def test_prompt_inclui_a_conversa_recente() -> None:
    texto = _prompt(memory=[("Como está o tempo?", "Está garoando.")])
    assert "Conversa recente" in texto
    assert "- Pessoa: Como está o tempo?" in texto
    assert "Você: Está garoando." in texto


def test_prompt_sem_memoria_nao_ganha_o_bloco() -> None:
    assert "Conversa recente" not in _prompt()
    assert "Conversa recente" not in _prompt(memory=[])


# Sol


@pytest.mark.parametrize(("iso", "minutos"), [("2026-12-05T05:12", 312), ("2026-12-05T18:31", 1111), ("2026-06-21T00:00", 0)])
def test_horario_iso_vira_minutos(iso: str, minutos: int) -> None:
    assert _minutes(iso) == minutos


async def test_sem_cidade_nao_ha_horario_do_sol() -> None:
    ferramentas = Tools("America/Sao_Paulo", "")
    assert await ferramentas.sun_times() is None


def test_prompt_usa_o_nome_da_pessoa_quando_informado() -> None:
    assert "Você conversa com Ana." in _prompt(owner="Ana")
    assert "Você conversa com" not in _prompt()


# Tema: claro, escuro ou automático


class PlacaFalsa:
    def __init__(self) -> None:
        self.chamadas: list[tuple[str, dict[str, object]]] = []
        self.tema = ""

    def has(self, _: str) -> bool:
        return True

    async def call(self, nome: str, argumentos: dict[str, object] | None = None) -> bool:
        self.chamadas.append((nome, argumentos or {}))
        return True

    def remember_theme(self, tema: str) -> None:
        self.tema = tema


@pytest.mark.parametrize(
    ("pedido", "modo"),
    [("claro", "claro"), ("escuro", "escuro"), ("automatico", "automatico"), ("Automático", "automatico"), ("dark", "escuro")],
)
async def test_tema_escolhido_vai_para_a_sessao(pedido: str, modo: str) -> None:
    escolhidos: list[str] = []

    async def escolher(valor: str) -> None:
        escolhidos.append(valor)

    ferramentas = Tools("America/Sao_Paulo", "", device=PlacaFalsa(), set_theme=escolher)  # type: ignore[arg-type]
    resposta = await ferramentas.call("mudar_tema", {"tema": pedido})
    assert resposta == {"ok": True, "tema": modo}
    assert escolhidos == [modo]


async def test_sem_sessao_o_tema_automatico_nao_esta_disponivel() -> None:
    placa = PlacaFalsa()
    ferramentas = Tools("America/Sao_Paulo", "", device=placa)  # type: ignore[arg-type]
    assert "erro" in await ferramentas.call("mudar_tema", {"tema": "automatico"})
    assert await ferramentas.call("mudar_tema", {"tema": "escuro"}) == {"ok": True, "tema": "escuro"}
    assert placa.tema == "dark"


def test_ferramenta_de_tema_oferece_os_tres_modos() -> None:
    ferramentas = Tools("America/Sao_Paulo", "", device=PlacaFalsa())  # type: ignore[arg-type]
    tema = next(d for d in ferramentas.declarations() if d["name"] == "mudar_tema")
    assert tema["parameters"]["properties"]["tema"]["enum"] == ["claro", "escuro", "automatico"]


# Barra de volume e brilho


@pytest.mark.parametrize(
    ("ferramenta", "tipo"), [("ajustar_volume", "volume"), ("ajustar_brilho", "brightness")]
)
async def test_ajuste_por_voz_mostra_a_barra_na_tela(ferramenta: str, tipo: str) -> None:
    import asyncio

    mostrados: list[tuple[dict[str, object], object]] = []

    async def mostrar(nativo: dict[str, object], desenho: object) -> None:
        mostrados.append((nativo, desenho))

    ferramentas = Tools("America/Sao_Paulo", "", device=PlacaFalsa(), show_card=mostrar)  # type: ignore[arg-type]
    await ferramentas.call(ferramenta, {"nivel": 35})
    await asyncio.sleep(0)  # o cartão é mostrado em segundo plano
    nativo, desenho = mostrados[0]
    assert nativo["view"] == "level"
    assert nativo["data"] == {"kind": tipo, "value": 35}
    assert desenho is None  # não existe versão em imagem para o firmware oficial
