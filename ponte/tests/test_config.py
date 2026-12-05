"""Configuração: normalização de MAC, regras de acesso e validação do ambiente."""

from __future__ import annotations

import hashlib
import hmac
from collections.abc import Callable

import pytest

from ponte.config import Config, normalize_mac

from conftest import MAC, SEGREDO

Carregar = Callable[..., Config]


# normalize_mac


@pytest.mark.parametrize(
    "entrada",
    ["AA:BB:CC:DD:EE:FF", "aa-bb-cc-dd-ee-ff", "AABBCCDDEEFF", "  aa:bb:cc:dd:ee:ff  ", "aabb.ccdd.eeff"],
)
def test_normaliza_mac_em_qualquer_formato(entrada: str) -> None:
    assert normalize_mac(entrada) == MAC


@pytest.mark.parametrize(("entrada", "esperado"), [("", ""), ("  Placa-1 ", "placa-1"), ("AA:BB:CC", "aa:bb:cc")])
def test_valor_que_nao_e_mac_fica_so_em_minusculas_e_sem_espacos(entrada: str, esperado: str) -> None:
    assert normalize_mac(entrada) == esperado


# device_allowed


def test_sem_lista_de_placas_qualquer_placa_e_aceita(carregar_config: Carregar) -> None:
    cfg = carregar_config()
    assert cfg.device_allowed(MAC)
    assert cfg.device_allowed("")


def test_com_lista_de_placas_so_as_listadas_sao_aceitas(carregar_config: Carregar) -> None:
    cfg = carregar_config(PLACAS_PERMITIDAS=MAC)
    assert cfg.device_allowed(MAC)
    assert not cfg.device_allowed("11:22:33:44:55:66")
    assert not cfg.device_allowed("")


def test_placa_permitida_e_reconhecida_em_outro_formato(carregar_config: Carregar) -> None:
    cfg = carregar_config(PLACAS_PERMITIDAS=MAC)
    assert cfg.device_allowed("AA-BB-CC-DD-EE-FF")


def test_lista_de_placas_aceita_virgula_e_ponto_e_virgula(carregar_config: Carregar) -> None:
    cfg = carregar_config(PLACAS_PERMITIDAS="AA-BB-CC-DD-EE-FF; 11:22:33:44:55:66, ,")
    assert cfg.allowed_devices == frozenset({MAC, "11:22:33:44:55:66"})


# device_token e token_valid


def test_token_e_hmac_sha256_do_mac_com_o_segredo(carregar_config: Carregar) -> None:
    cfg = carregar_config(PONTE_SEGREDO=SEGREDO)
    esperado = hmac.new(SEGREDO.encode(), MAC.encode(), hashlib.sha256).hexdigest()
    assert cfg.device_token(MAC) == esperado


def test_token_e_o_mesmo_para_o_mac_em_outro_formato(carregar_config: Carregar) -> None:
    cfg = carregar_config(PONTE_SEGREDO=SEGREDO)
    assert cfg.device_token("AA-BB-CC-DD-EE-FF") == cfg.device_token(MAC)


def test_cada_placa_tem_um_token_diferente(carregar_config: Carregar) -> None:
    cfg = carregar_config(PONTE_SEGREDO=SEGREDO)
    assert cfg.device_token(MAC) != cfg.device_token("11:22:33:44:55:66")


def test_sem_segredo_o_token_e_vazio(carregar_config: Carregar) -> None:
    assert carregar_config().device_token(MAC) == ""


def test_token_valido_com_e_sem_prefixo_bearer(carregar_config: Carregar) -> None:
    cfg = carregar_config(PONTE_SEGREDO=SEGREDO)
    token = cfg.device_token(MAC)
    assert cfg.token_valid(MAC, f"Bearer {token}")
    assert cfg.token_valid(MAC, token)


@pytest.mark.parametrize("cabecalho", ["", "Bearer ", "Bearer errado", "Basic abc"])
def test_token_ausente_ou_errado_e_recusado(carregar_config: Carregar, cabecalho: str) -> None:
    cfg = carregar_config(PONTE_SEGREDO=SEGREDO)
    assert not cfg.token_valid(MAC, cabecalho)


def test_token_de_outra_placa_e_recusado(carregar_config: Carregar) -> None:
    cfg = carregar_config(PONTE_SEGREDO=SEGREDO)
    token = cfg.device_token(MAC)
    assert not cfg.token_valid("11:22:33:44:55:66", f"Bearer {token}")


def test_sem_segredo_qualquer_token_e_aceito(carregar_config: Carregar) -> None:
    cfg = carregar_config()
    assert cfg.token_valid(MAC, "")
    assert cfg.token_valid(MAC, "Bearer qualquer")


def test_token_com_caracteres_nao_ascii_e_recusado_sem_erro(carregar_config: Carregar) -> None:
    cfg = carregar_config(PONTE_SEGREDO=SEGREDO)
    assert not cfg.token_valid(MAC, "Bearer ação")


# ota_path, ota_url e websocket_url


def test_caminho_de_ota_inclui_o_segredo(carregar_config: Carregar) -> None:
    cfg = carregar_config(PONTE_SEGREDO=SEGREDO)
    assert cfg.ota_path == f"/xiaozhi/ota/{SEGREDO}/"
    assert cfg.ota_url == f"http://192.168.0.10:8000/xiaozhi/ota/{SEGREDO}/"


def test_caminho_de_ota_sem_segredo(carregar_config: Carregar) -> None:
    assert carregar_config().ota_path == "/xiaozhi/ota/"


def test_websocket_usa_ws_quando_o_endereco_e_http(carregar_config: Carregar) -> None:
    cfg = carregar_config(PUBLIC_URL="http://192.168.0.10:8000")
    assert cfg.websocket_url == "ws://192.168.0.10:8000/xiaozhi/v1/"


def test_websocket_usa_wss_quando_o_endereco_e_https(carregar_config: Carregar) -> None:
    cfg = carregar_config(PUBLIC_URL="https://robo.exemplo.com.br", PONTE_SEGREDO=SEGREDO)
    assert cfg.websocket_url == "wss://robo.exemplo.com.br/xiaozhi/v1/"


# load_config


def test_valores_padrao(carregar_config: Carregar) -> None:
    cfg = carregar_config()
    assert cfg.llm == "claude"
    assert cfg.port == 8000
    assert cfg.secret == ""
    assert cfg.allowed_devices == frozenset()
    assert cfg.agenda_urls == ()
    assert cfg.timezone == "America/Sao_Paulo"
    assert cfg.tts_engine == "piper"


def test_llm_aceita_maiusculas_e_espacos(carregar_config: Carregar) -> None:
    assert carregar_config(LLM="  ECO ").llm == "eco"


def test_llm_invalido_encerra_com_mensagem(carregar_config: Carregar) -> None:
    with pytest.raises(SystemExit) as erro:
        carregar_config(LLM="gpt")
    assert "LLM" in str(erro.value)


def test_modo_gemini_sem_chave_encerra_com_mensagem(carregar_config: Carregar) -> None:
    with pytest.raises(SystemExit) as erro:
        carregar_config(LLM="gemini")
    assert "GEMINI_API_KEY" in str(erro.value)


def test_modo_gemini_com_chave(carregar_config: Carregar) -> None:
    cfg = carregar_config(LLM="gemini", GEMINI_API_KEY="chave-de-teste")
    assert cfg.llm == "gemini"
    assert cfg.gemini_api_key == "chave-de-teste"


def test_segredo_curto_encerra_com_mensagem(carregar_config: Carregar) -> None:
    with pytest.raises(SystemExit) as erro:
        carregar_config(PONTE_SEGREDO="a" * 23)
    assert "PONTE_SEGREDO" in str(erro.value)


def test_segredo_com_o_tamanho_minimo_e_aceito(carregar_config: Carregar) -> None:
    assert carregar_config(PONTE_SEGREDO="a" * 24).secret == "a" * 24


@pytest.mark.parametrize("caractere", ["/", " ", "?", "."])
def test_segredo_com_caractere_invalido_encerra(carregar_config: Carregar, caractere: str) -> None:
    with pytest.raises(SystemExit):
        carregar_config(PONTE_SEGREDO="a" * 30 + caractere + "b")


def test_segredo_com_letra_acentuada_encerra(carregar_config: Carregar) -> None:
    with pytest.raises(SystemExit):
        carregar_config(PONTE_SEGREDO="a" * 30 + "ção")


def test_segredo_aceita_hifen_e_sublinhado(carregar_config: Carregar) -> None:
    segredo = "abc-DEF_123-abc_DEF-123456"
    assert carregar_config(PONTE_SEGREDO=segredo).secret == segredo


def test_https_sem_segredo_encerra_com_mensagem(carregar_config: Carregar) -> None:
    with pytest.raises(SystemExit) as erro:
        carregar_config(PUBLIC_URL="https://robo.exemplo.com.br")
    assert "PONTE_SEGREDO" in str(erro.value)


def test_http_sem_segredo_e_aceito(carregar_config: Carregar) -> None:
    assert carregar_config(PUBLIC_URL="http://192.168.0.10:8000").secret == ""


def test_endereco_publico_perde_caminho_e_barra_final(carregar_config: Carregar) -> None:
    cfg = carregar_config(PUBLIC_URL=" https://robo.exemplo.com.br/qualquer/ ", PONTE_SEGREDO=SEGREDO)
    assert cfg.public_url == "https://robo.exemplo.com.br"


@pytest.mark.parametrize("endereco", ["robo.exemplo.com.br", "ftp://robo.exemplo.com.br", "http://"])
def test_endereco_publico_invalido_encerra_com_mensagem(carregar_config: Carregar, endereco: str) -> None:
    with pytest.raises(SystemExit) as erro:
        carregar_config(PUBLIC_URL=endereco)
    assert "PUBLIC_URL" in str(erro.value)


def test_endereco_montado_com_host_e_porta(carregar_config: Carregar) -> None:
    cfg = carregar_config(PUBLIC_HOST="192.168.0.20", PORT="9000")
    assert cfg.public_url == "http://192.168.0.20:9000"
    assert cfg.port == 9000


def test_agenda_vazia(carregar_config: Carregar) -> None:
    assert carregar_config(AGENDA_ICS="  ").agenda_urls == ()


def test_agenda_com_um_endereco(carregar_config: Carregar) -> None:
    url = "https://agenda.exemplo/ical/abc/basic.ics"
    assert carregar_config(AGENDA_ICS=url).agenda_urls == (url,)


def test_agenda_com_varios_enderecos_separados_por_virgula_ou_espaco(carregar_config: Carregar) -> None:
    a, b, c = (f"https://agenda.exemplo/ical/{n}/basic.ics" for n in "abc")
    cfg = carregar_config(AGENDA_ICS=f"{a}, {b},,{c} ")
    assert cfg.agenda_urls == (a, b, c)


def test_esforco_invalido_encerra_com_mensagem(carregar_config: Carregar) -> None:
    with pytest.raises(SystemExit) as erro:
        carregar_config(PONTE_EFFORT="turbo")
    assert "PONTE_EFFORT" in str(erro.value)


def test_fuso_horario_invalido_encerra_com_mensagem(carregar_config: Carregar) -> None:
    with pytest.raises(SystemExit) as erro:
        carregar_config(FUSO_HORARIO="Brasil/Lugar_Nenhum")
    assert "FUSO_HORARIO" in str(erro.value)


def test_fuso_horario_valido_e_mantido(carregar_config: Carregar) -> None:
    assert carregar_config(FUSO_HORARIO="America/Manaus").timezone == "America/Manaus"


def test_voz_invalida_encerra_com_mensagem(carregar_config: Carregar) -> None:
    with pytest.raises(SystemExit) as erro:
        carregar_config(TTS="robotica")
    assert "TTS" in str(erro.value)


@pytest.mark.parametrize(("valor", "esperado"), [("1", True), ("sim", True), ("true", True), ("0", False), ("nao", False)])
def test_busca_do_gemini_liga_e_desliga(carregar_config: Carregar, valor: str, esperado: bool) -> None:
    assert carregar_config(GEMINI_BUSCA=valor).gemini_search is esperado


def test_voz_feminina_so_com_kokoro(carregar_config: Carregar) -> None:
    assert carregar_config(TTS="kokoro", KOKORO_VOICE="pf_dora").voice_feminine
    assert not carregar_config(TTS="kokoro", KOKORO_VOICE="pm_alex").voice_feminine
    assert not carregar_config(TTS="piper", KOKORO_VOICE="pf_dora").voice_feminine


@pytest.mark.parametrize("variavel", ["PORT", "GEMINI_INATIVIDADE_S", "SILENCE_MS", "KOKORO_SPEED"])
def test_numero_invalido_encerra_com_mensagem(carregar_config: Carregar, variavel: str) -> None:
    with pytest.raises(SystemExit) as erro:
        carregar_config(**{variavel: "abc"})
    assert variavel in str(erro.value)


# Pesquisa na internet


def test_pesquisa_automatica_liga_com_o_login_do_claude(carregar_config: Carregar) -> None:
    assert carregar_config(CLAUDE_CODE_OAUTH_TOKEN="token-de-teste").search == "claude"
    assert carregar_config(CLAUDE_CODE_OAUTH_TOKEN="", PESQUISA_GEMINI_API_KEY="").search == ""


@pytest.mark.parametrize(("valor", "esperado"), [("claude", "claude"), ("nao", ""), ("não", ""), ("AUTO", "")])
def test_pesquisa_escolhida_no_env(carregar_config: Carregar, valor: str, esperado: str) -> None:
    assert carregar_config(PESQUISA=valor, CLAUDE_CODE_OAUTH_TOKEN="").search == esperado


def test_pesquisa_desligada_mesmo_com_login(carregar_config: Carregar) -> None:
    assert carregar_config(PESQUISA="nao", CLAUDE_CODE_OAUTH_TOKEN="token-de-teste").search == ""


def test_pesquisa_invalida_encerra_com_mensagem(carregar_config: Carregar) -> None:
    with pytest.raises(SystemExit) as erro:
        carregar_config(PESQUISA="bing")
    assert "PESQUISA" in str(erro.value)


def test_modelo_da_pesquisa(carregar_config: Carregar) -> None:
    assert carregar_config().search_model == ""  # vazio: o padrão de cada provedor
    assert carregar_config(PESQUISA_MODELO="claude-sonnet-5-5").search_model == "claude-sonnet-5-5"


def test_pesquisa_pelo_gemini_exige_a_chave_propria(carregar_config: Carregar) -> None:
    with pytest.raises(SystemExit) as erro:
        carregar_config(PESQUISA="gemini")
    assert "PESQUISA_GEMINI_API_KEY" in str(erro.value)
    assert carregar_config(PESQUISA="gemini", PESQUISA_GEMINI_API_KEY="chave-de-teste").search == "gemini"


def test_pesquisa_automatica_prefere_o_gemini_e_deixa_o_claude_de_reserva(carregar_config: Carregar) -> None:
    cfg = carregar_config(PESQUISA_GEMINI_API_KEY="chave-de-teste", CLAUDE_CODE_OAUTH_TOKEN="token-de-teste")
    assert cfg.search == "gemini+claude"
    assert carregar_config(PESQUISA_GEMINI_API_KEY="chave-de-teste", CLAUDE_CODE_OAUTH_TOKEN="").search == "gemini"


def test_limite_mensal_de_pesquisas(carregar_config: Carregar) -> None:
    assert carregar_config().search_per_month == 1500
    assert carregar_config(PESQUISA_MAX_MES="5").search_per_month == 5
