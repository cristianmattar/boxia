"""Pesquisa na internet: leitura da resposta do provedor, cartão, limites e a ferramenta do modelo."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

import ponte.assistant.search as search_module
from ponte.assistant import cards
from ponte.assistant.persona import build_prompt
from ponte.assistant.search import (
    ClaudeSearch,
    GeminiSearch,
    SearchChain,
    SearchError,
    SearchResult,
    make_search,
    parse_answer,
)
from ponte.assistant.tools import Tools
from ponte.assistant.views import score_view

FUSO = "America/Sao_Paulo"
PLACAR = {
    "casa": "Brasil",
    "fora": "Singapura",
    "gols_casa": 7,
    "gols_fora": 0,
    "situacao": "Encerrado",
    "campeonato": "Amistoso",
    "horario": None,
    "detalhe": "17 de novembro",
}


def _json(resposta: str = "O Brasil venceu por 7 a 0.", placar: Any = None, cartao: Any = None) -> str:
    if placar is not None:
        cartao = {"tipo": "placar", **placar}
    return json.dumps({"resposta": resposta, "cartao": cartao}, ensure_ascii=False)


class PesquisaFalsa:
    name = "Teste"

    def __init__(self, resultado: SearchResult | SearchError) -> None:
        self.resultado = resultado
        self.perguntas: list[str] = []

    async def search(self, question: str, now: str) -> SearchResult:
        self.perguntas.append(question)
        if isinstance(self.resultado, SearchError):
            raise self.resultado
        return self.resultado


# Leitura da resposta


def test_resposta_em_json_vira_texto_e_placar() -> None:
    resultado = parse_answer(_json(placar=PLACAR))
    assert resultado.answer == "O Brasil venceu por 7 a 0."
    assert resultado.card is not None and resultado.card["view"] == "score"
    assert resultado.card["data"]["home_score"] == 7 and resultado.card["data"]["away"] == "Singapura"


def test_json_cercado_de_texto_e_fontes_ainda_e_lido() -> None:
    texto = "Aqui está:\n```json\n" + _json() + "\n```\n\nSources:\n- [Site](https://exemplo.com)"
    assert parse_answer(texto).answer == "O Brasil venceu por 7 a 0."


def test_texto_sem_json_vira_a_resposta_sem_links() -> None:
    resultado = parse_answer("O jogo foi ontem, segundo o [Diário](https://exemplo.com/x).\n\nSources:\n- a")
    assert resultado.answer == "O jogo foi ontem, segundo o Diário."
    assert resultado.card is None


def test_resposta_vazia_e_erro() -> None:
    with pytest.raises(SearchError):
        parse_answer("   ")


def test_resposta_longa_e_cortada() -> None:
    assert len(parse_answer(_json("palavra " * 500)).answer) <= 500


# Placar


def test_placar_de_jogo_futuro_usa_o_horario() -> None:
    view = score_view({**PLACAR, "gols_casa": None, "gols_fora": None, "horario": "9:30", "situacao": "Amanhã"})
    assert view is not None
    assert view["time"] == "09:30" and "home_score" not in view


@pytest.mark.parametrize(
    "placar",
    [
        None,
        "7 a 0",
        {**PLACAR, "casa": ""},
        {**PLACAR, "gols_casa": None, "horario": None},
        {**PLACAR, "gols_casa": None, "horario": "de noite"},
        {**PLACAR, "gols_casa": -1},
        {**PLACAR, "gols_casa": True},
    ],
)
def test_placar_incompleto_ou_estranho_nao_vira_cartao(placar: Any) -> None:
    assert score_view(placar) is None


def test_textos_do_placar_sao_cortados() -> None:
    view = score_view({**PLACAR, "casa": "Time " * 40, "campeonato": "Copa " * 40})
    assert view is not None
    assert len(view["home"]) <= 28 and len(view["league"]) <= 30


@pytest.mark.parametrize("tema", ["light", "dark"])
def test_cartao_de_placar_em_imagem(tema: str) -> None:
    view = score_view(PLACAR)
    assert view is not None
    assert cards.score_card(view, 120, tema).startswith(b"\x89PNG")
    futuro = score_view({**PLACAR, "gols_casa": None, "gols_fora": None, "horario": "16:00"})
    assert futuro is not None
    assert cards.score_card(futuro, 240, tema).startswith(b"\x89PNG")


# Provedor: cache, limite por hora e tempo máximo


def _pesquisa(respostas: list[str], por_hora: int = 30) -> tuple[ClaudeSearch, list[str]]:
    perguntas: list[str] = []

    async def responder(prompt: str) -> str:
        perguntas.append(prompt)
        return respostas[min(len(perguntas), len(respostas)) - 1]

    return ClaudeSearch("modelo", Path("."), per_hour=por_hora, runner=responder), perguntas


async def test_pergunta_e_data_vao_no_pedido() -> None:
    pesquisa, perguntas = _pesquisa([_json()])
    resultado = await pesquisa.search("  Quanto foi o jogo   do Brasil? ", "sábado, 5 de dezembro de 2026")
    assert resultado.answer == "O Brasil venceu por 7 a 0."
    assert "Pergunta: Quanto foi o jogo do Brasil?" in perguntas[0]
    assert "5 de dezembro de 2026" in perguntas[0]


async def test_mesma_pergunta_em_seguida_usa_o_cache() -> None:
    pesquisa, perguntas = _pesquisa([_json()])
    await pesquisa.search("Quanto foi o jogo?", "hoje")
    await pesquisa.search("quanto foi o JOGO?", "hoje")
    assert len(perguntas) == 1


async def test_limite_por_hora() -> None:
    pesquisa, _ = _pesquisa([_json()], por_hora=2)
    await pesquisa.search("um", "hoje")
    await pesquisa.search("dois", "hoje")
    with pytest.raises(SearchError, match="limite"):
        await pesquisa.search("três", "hoje")


async def test_pergunta_vazia_nao_pesquisa() -> None:
    pesquisa, perguntas = _pesquisa([_json()])
    with pytest.raises(SearchError):
        await pesquisa.search("   ", "hoje")
    assert perguntas == []


async def test_pesquisa_lenta_demais_vira_erro(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(search_module, "_TIMEOUT_S", 0.01)

    async def lenta(_: str) -> str:
        await asyncio.sleep(1)
        return _json()

    with pytest.raises(SearchError, match="demorou"):
        await ClaudeSearch("modelo", Path("."), runner=lenta).search("Quanto foi?", "hoje")


def _contadora(arquivo: Path | None, por_mes: int = 2) -> tuple[ClaudeSearch, list[str]]:
    perguntas: list[str] = []

    async def responder(prompt: str) -> str:
        perguntas.append(prompt)
        return _json()

    return ClaudeSearch("modelo", Path("."), per_month=por_mes, usage_file=arquivo, runner=responder), perguntas


async def test_limite_por_mes() -> None:
    pesquisa, perguntas = _contadora(None)
    await pesquisa.search("um", "hoje")
    await pesquisa.search("dois", "hoje")
    with pytest.raises(SearchError, match="mês"):
        await pesquisa.search("três", "hoje")
    assert len(perguntas) == 2


async def test_contagem_do_mes_sobrevive_a_um_reinicio(tmp_path: Path) -> None:
    arquivo = tmp_path / "dados" / "pesquisas.json"
    antes, _ = _contadora(arquivo)
    await antes.search("um", "hoje")
    await antes.search("dois", "hoje")
    depois, perguntas = _contadora(arquivo)  # a ponte reiniciou: a contagem vem do arquivo
    with pytest.raises(SearchError, match="mês"):
        await depois.search("três", "hoje")
    assert perguntas == []
    assert json.loads(arquivo.read_text())["Claude"]["count"] == 2


async def test_mes_novo_zera_a_contagem(tmp_path: Path) -> None:
    arquivo = tmp_path / "pesquisas.json"
    arquivo.write_text(json.dumps({"Claude": {"month": "2020-01", "count": 999}}))
    pesquisa, perguntas = _contadora(arquivo)
    await pesquisa.search("um", "hoje")
    assert len(perguntas) == 1
    assert json.loads(arquivo.read_text())["Claude"]["count"] == 1


async def test_cada_provedor_tem_a_propria_contagem(tmp_path: Path) -> None:
    arquivo = tmp_path / "pesquisas.json"
    claude, _ = _contadora(arquivo)
    await claude.search("um", "hoje")

    async def responder(_: str) -> str:
        return _json()

    await GeminiSearch("chave", "modelo", usage_file=arquivo, runner=responder).search("um", "hoje")
    assert {nome: dados["count"] for nome, dados in json.loads(arquivo.read_text()).items()} == {"Claude": 1, "Gemini": 1}


async def test_pesquisa_recusada_nao_conta_no_mes(tmp_path: Path) -> None:
    arquivo = tmp_path / "pesquisas.json"

    async def recusar(_: str) -> str:
        raise RuntimeError("sem crédito")

    with pytest.raises(SearchError):
        await GeminiSearch("chave", "modelo", usage_file=arquivo, runner=recusar).search("um", "hoje")
    assert not arquivo.exists()


async def test_arquivo_ilegivel_nao_impede_a_pesquisa(tmp_path: Path) -> None:
    arquivo = tmp_path / "pesquisas.json"
    arquivo.write_text("isto não é json")
    pesquisa, perguntas = _contadora(arquivo)
    await pesquisa.search("um", "hoje")
    assert len(perguntas) == 1


async def test_falha_do_provedor_vira_erro_sem_vazar_a_mensagem(caplog: pytest.LogCaptureFixture) -> None:
    async def quebrar(_: str) -> str:
        raise RuntimeError("chave-secreta inválida")

    with pytest.raises(SearchError, match="falhou"):
        await GeminiSearch("chave-secreta", "modelo", runner=quebrar).search("Quanto foi?", "hoje")
    assert "chave-secreta" not in caplog.text


async def test_provedor_recusado_fica_de_fora_sem_ser_chamado_de_novo() -> None:
    chamadas = 0

    class SemCredito(Exception):
        code = 402

    async def recusar(_: str) -> str:
        nonlocal chamadas
        chamadas += 1
        raise SemCredito("Your prepayment credits are depleted.")

    pesquisa = GeminiSearch("chave", "modelo", runner=recusar)
    for pergunta in ("um", "dois", "três"):
        with pytest.raises(SearchError):
            await pesquisa.search(pergunta, "hoje")
    assert chamadas == 1


async def test_gemini_usa_o_mesmo_formato_de_resposta() -> None:
    async def responder(_: str) -> str:
        return "```json\n" + _json(placar=PLACAR) + "\n```"

    resultado = await GeminiSearch("chave", "modelo", runner=responder).search("Quanto foi?", "hoje")
    assert resultado.card is not None and resultado.card["data"]["home"] == "Brasil"


# Dois provedores: o segundo responde quando o primeiro falha


async def test_reserva_responde_quando_o_primeiro_falha() -> None:
    primeiro = PesquisaFalsa(SearchError("cota"))
    segundo = PesquisaFalsa(SearchResult("Resposta da reserva."))
    cadeia = SearchChain([primeiro, segundo])
    assert (await cadeia.search("Quanto foi?", "hoje")).answer == "Resposta da reserva."
    assert cadeia.name == "Teste ou Teste"


async def test_primeiro_que_responde_encerra_a_cadeia() -> None:
    primeiro = PesquisaFalsa(SearchResult("Resposta rápida."))
    segundo = PesquisaFalsa(SearchResult("Não deveria ser chamada."))
    assert (await SearchChain([primeiro, segundo]).search("Quanto foi?", "hoje")).answer == "Resposta rápida."
    assert segundo.perguntas == []


async def test_todos_falhando_devolve_o_ultimo_erro() -> None:
    cadeia = SearchChain([PesquisaFalsa(SearchError("cota")), PesquisaFalsa(SearchError("sem login"))])
    with pytest.raises(SearchError, match="sem login"):
        await cadeia.search("Quanto foi?", "hoje")


def test_montagem_dos_provedores() -> None:
    assert make_search("", "", "", Path("."), 1500) is None
    assert isinstance(make_search("claude", "", "", Path("."), 1500), ClaudeSearch)
    assert isinstance(make_search("gemini", "", "chave", Path("."), 1500), GeminiSearch)
    cadeia = make_search("gemini+claude", "", "chave", Path("."), 1500)
    assert isinstance(cadeia, SearchChain) and cadeia.name == "Gemini ou Claude"


# Ferramenta do modelo


def test_ferramenta_so_aparece_com_pesquisa_configurada() -> None:
    com = {d["name"] for d in Tools(FUSO, "", search=PesquisaFalsa(SearchResult("ok"))).declarations()}
    sem = {d["name"] for d in Tools(FUSO, "").declarations()}
    assert "pesquisar_na_internet" in com
    assert "pesquisar_na_internet" not in sem


async def test_pesquisa_devolve_a_resposta_e_mostra_o_placar() -> None:
    mostrados: list[dict[str, Any]] = []

    async def mostrar(nativo: dict[str, Any], desenho: Any) -> None:
        mostrados.append(nativo)
        assert desenho(120, "dark").startswith(b"\x89PNG")

    pesquisa = PesquisaFalsa(SearchResult("O Brasil venceu.", {"view": "score", "data": score_view(PLACAR)}))
    ferramentas = Tools(FUSO, "", show_card=mostrar, search=pesquisa)
    resposta = await ferramentas.call("pesquisar_na_internet", {"pergunta": "Quanto foi o jogo do Brasil?"})
    await asyncio.sleep(0)
    assert resposta["resposta"] == "O Brasil venceu."
    assert pesquisa.perguntas == ["Quanto foi o jogo do Brasil?"]
    assert mostrados[0]["view"] == "score" and mostrados[0]["data"]["home"] == "Brasil"


@pytest.mark.parametrize(
    ("cartao", "tela", "tempo"),
    [
        ({"tipo": "valor", "titulo": "Ibovespa", "valor": "128.450", "unidade": "pontos"}, "value", None),
        ({"tipo": "lista", "titulo": "Notícias", "itens": ["Uma manchete", "Outra manchete"]}, "list", 20000),
        ({"tipo": "texto", "texto": "Capacidade de se adaptar."}, "text", 20000),
    ],
)
async def test_cartao_da_pesquisa_vai_para_a_tela(cartao: dict[str, Any], tela: str, tempo: int | None) -> None:
    mostrados: list[dict[str, Any]] = []

    async def mostrar(nativo: dict[str, Any], desenho: Any) -> None:
        mostrados.append(nativo)
        assert desenho(120, "light").startswith(b"\x89PNG")

    pesquisa = PesquisaFalsa(parse_answer(_json("Resposta.", cartao=cartao)))
    await Tools(FUSO, "", show_card=mostrar, search=pesquisa).call("pesquisar_na_internet", {"pergunta": "x"})
    await asyncio.sleep(0)
    assert mostrados[0]["view"] == tela
    assert mostrados[0].get("duration_ms") == tempo  # lista e texto ficam mais tempo, para dar tempo de ler


def test_cartao_malformado_nao_derruba_a_resposta() -> None:
    resultado = parse_answer(_json("Resposta.", cartao={"tipo": "valor", "valor": "sem número"}))
    assert resultado.answer == "Resposta." and resultado.card is None


def test_pedido_ao_provedor_descreve_os_tipos_de_cartao() -> None:
    pedido = search_module._PROMPT.format(now="hoje", question="x")
    for tipo in ("placar", "valor", "lista", "texto"):
        assert f'"tipo": "{tipo}"' in pedido


async def test_pesquisa_sem_placar_nao_mostra_cartao() -> None:
    mostrados: list[dict[str, Any]] = []

    async def mostrar(nativo: dict[str, Any], desenho: Any) -> None:
        mostrados.append(nativo)

    ferramentas = Tools(FUSO, "", show_card=mostrar, search=PesquisaFalsa(SearchResult("Choveu em Belém.")))
    await ferramentas.call("pesquisar_na_internet", {"pergunta": "Choveu em Belém?"})
    await asyncio.sleep(0)
    assert mostrados == []


async def test_falha_na_pesquisa_vira_erro_para_o_modelo() -> None:
    ferramentas = Tools(FUSO, "", search=PesquisaFalsa(SearchError("A pesquisa demorou demais.")))
    assert await ferramentas.call("pesquisar_na_internet", {"pergunta": "x"}) == {"erro": "A pesquisa demorou demais."}


# Prompt e configuração


def test_prompt_pede_para_avisar_antes_de_pesquisar() -> None:
    base = {"name": "", "feminine": None, "timezone": FUSO, "text_to_speech": False, "tools": True}
    com = build_prompt(**base, search=True, search_tool=True)  # type: ignore[arg-type]
    nativa = build_prompt(**base, search=True)  # type: ignore[arg-type]
    assert "avise em uma frase bem curta que vai pesquisar" in com
    assert "um jeito diferente" in com
    assert "não tem acesso à internet" not in com
    assert "avise em uma frase" not in nativa
    assert "pesquise na internet" in nativa
