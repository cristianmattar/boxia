"""Instruções do assistente: o que entra no texto conforme o modo e os recursos disponíveis."""

from __future__ import annotations

from typing import Any

from ponte.assistant.persona import build_prompt

FUSO = "America/Sao_Paulo"


def montar(**opcoes: Any) -> str:
    base: dict[str, Any] = {
        "name": "Boxia",
        "feminine": None,
        "timezone": FUSO,
        "text_to_speech": False,
        "tools": False,
        "search": False,
    }
    return build_prompt(**{**base, **opcoes})


def test_nome_do_robo_aparece_na_identidade() -> None:
    assert "Você é Boxia," in montar(name="Boxia")


def test_sem_nome_o_robo_e_um_assistente() -> None:
    assert "Você é um assistente," in montar(name="")


def test_voz_feminina_pede_tratamento_no_feminino() -> None:
    texto = montar(feminine=True)
    assert "no feminino" in texto
    assert "no masculino" not in texto


def test_voz_masculina_pede_tratamento_no_masculino() -> None:
    texto = montar(feminine=False)
    assert "no masculino" in texto
    assert "no feminino" not in texto


def test_sem_genero_definido_nao_ha_instrucao_de_genero() -> None:
    texto = montar(feminine=None)
    assert "no feminino" not in texto
    assert "no masculino" not in texto


def test_hora_atual_aparece_com_o_fuso() -> None:
    texto = montar(timezone="America/Manaus")
    linha = next(l for l in texto.splitlines() if l.startswith("Agora é"))
    assert "(America/Manaus)" in linha


def test_resposta_lida_por_voz_sintetica_tem_regras_de_escrita() -> None:
    assert "voz sintética" in montar(text_to_speech=True)
    assert "voz sintética" not in montar(text_to_speech=False)


def test_com_ferramentas_manda_usar_as_ferramentas_e_encerrar_a_conversa() -> None:
    texto = montar(tools=True)
    assert "use as ferramentas" in texto
    assert "encerrar_conversa" in texto
    assert "não consegue consultar o clima" not in texto


def test_sem_ferramentas_avisa_que_nao_consulta_hora_nem_clima() -> None:
    texto = montar(tools=False)
    assert "não consegue consultar o clima" in texto
    assert "encerrar_conversa" not in texto


def test_controles_da_placa_so_aparecem_quando_disponiveis() -> None:
    assert "ferramentas da placa" in montar(tools=True, device_tools=True)
    assert "ferramentas da placa" not in montar(tools=True, device_tools=False)


def test_cartao_na_tela_so_aparece_quando_ha_tela() -> None:
    assert "cartão na tela" in montar(tools=True, screen=True)
    assert "cartão na tela" not in montar(tools=True, screen=False)


def test_agenda_so_aparece_quando_configurada() -> None:
    assert "consulte a agenda" in montar(tools=True, calendar=True)
    assert "consulte a agenda" not in montar(tools=True, calendar=False)


def test_sem_ferramentas_os_recursos_da_placa_nao_sao_citados() -> None:
    texto = montar(tools=False, device_tools=True, screen=True, calendar=True)
    assert "ferramentas da placa" not in texto
    assert "cartão na tela" not in texto
    assert "consulte a agenda" not in texto


def test_com_pesquisa_manda_pesquisar_na_internet() -> None:
    texto = montar(search=True)
    assert "pesquise na internet" in texto
    assert "não tem acesso à internet" not in texto


def test_sem_pesquisa_avisa_que_nao_ha_internet() -> None:
    texto = montar(search=False)
    assert "não tem acesso à internet" in texto
    assert "pesquise na internet" not in texto


def test_regras_fixas_estao_em_todas_as_variantes() -> None:
    for opcoes in ({}, {"tools": True, "search": True}, {"text_to_speech": True}, {"tools": True, "device_tools": True, "screen": True, "calendar": True}):
        texto = montar(**opcoes)
        assert "Português do Brasil" in texto
        assert "Não invente" in texto


def test_texto_nao_deixa_marcadores_sem_preencher() -> None:
    for opcoes in ({}, {"tools": True, "search": True, "device_tools": True, "screen": True, "calendar": True, "text_to_speech": True, "feminine": True}):
        texto = montar(**opcoes)
        assert "{" not in texto and "}" not in texto
        assert "\n\n\n" not in texto


# Personalidade: conversar é a função principal, as ferramentas só somam.


def test_prompt_convida_a_contar_historias_e_ter_iniciativa() -> None:
    for ferramentas in (True, False):
        texto = montar(tools=ferramentas)
        assert "contar histórias e piadas" in texto
        assert "Tenha iniciativa" in texto
        assert "podem ser mais longas" in texto


def test_limites_valem_so_para_acoes_e_oferecem_alternativa() -> None:
    texto = montar(tools=True)
    assert "a imaginação é livre" in texto
    assert "ofereça algo que consiga" in texto


def test_sem_ferramentas_o_prompt_nao_lista_ferramentas() -> None:
    assert "Com ferramentas" not in montar(tools=False)
    assert "Com ferramentas, você também consegue: dizer a hora" in montar(tools=True)
