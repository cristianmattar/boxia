"""Assistente de configuração: leitura e escrita do .env e inclusão de agendas.

Tudo acontece numa pasta temporária: o .env verdadeiro não é lido nem alterado.
"""

from __future__ import annotations

import stat
import sys
from pathlib import Path
from types import ModuleType

import pytest

from conftest import ROOT

EXEMPLO = """\
# Modo de conversa: claude, gemini ou eco.
LLM=claude

# Nome do robô (opcional).
# ROBO_NOME=Boxia
PORT=8000

# Agendas do Google, separadas por vírgula.
# AGENDA_ICS=
"""

AGENDA = "https://calendar.google.com/calendar/ical/pessoa%40exemplo.com/private-0123456789abcdef/basic.ics"
OUTRA_AGENDA = "https://calendar.google.com/calendar/ical/trabalho%40exemplo.com/private-fedcba9876543210/basic.ics"


@pytest.fixture
def pasta(configurar: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Aponta o script para uma pasta temporária, com um .env.example pequeno."""
    monkeypatch.setattr(configurar, "ROOT", tmp_path)
    monkeypatch.setattr(configurar, "ENV", tmp_path / ".env")
    monkeypatch.setattr(configurar, "EXAMPLE", tmp_path / ".env.example")
    (tmp_path / ".env.example").write_text(EXEMPLO)
    return tmp_path


def digitar(configurar: ModuleType, monkeypatch: pytest.MonkeyPatch, resposta: str, argumentos: tuple[str, ...] = ()) -> None:
    """Simula a pessoa rodando 'configurar.py agenda' e colando o endereço."""
    monkeypatch.setattr(configurar.getpass, "getpass", lambda prompt="": resposta)
    monkeypatch.setattr(sys, "argv", ["configurar.py", "agenda", *argumentos])


# read_env


def test_arquivo_inexistente_e_lido_como_vazio(configurar: ModuleType, tmp_path: Path) -> None:
    assert configurar.read_env(tmp_path / "nao-existe.env") == {}


def test_leitura_ignora_comentarios_e_linhas_sem_valor(configurar: ModuleType, tmp_path: Path) -> None:
    arquivo = tmp_path / "teste.env"
    arquivo.write_text("# comentário\n\nLLM=gemini\n  # ROBO_NOME=Boxia\nlinha solta\nPORT = 8000 \n")
    assert configurar.read_env(arquivo) == {"LLM": "gemini", "PORT": "8000"}


def test_leitura_mantem_sinal_de_igual_dentro_do_valor(configurar: ModuleType, tmp_path: Path) -> None:
    arquivo = tmp_path / "teste.env"
    arquivo.write_text("AGENDA_ICS=https://agenda.exemplo/basic.ics?chave=abc==\nVAZIA=\n")
    assert configurar.read_env(arquivo) == {"AGENDA_ICS": "https://agenda.exemplo/basic.ics?chave=abc==", "VAZIA": ""}


# write_env


def test_gravar_e_ler_devolve_os_mesmos_valores(configurar: ModuleType, pasta: Path) -> None:
    valores = {"LLM": "gemini", "ROBO_NOME": "Bia", "AGENDA_ICS": f"{AGENDA},{OUTRA_AGENDA}", "PONTE_SEGREDO": "abc-DEF_123"}
    configurar.write_env(valores)
    lido = configurar.read_env(pasta / ".env")
    assert {chave: lido[chave] for chave in valores} == valores


def test_env_gravado_so_pode_ser_lido_pelo_dono(configurar: ModuleType, pasta: Path) -> None:
    configurar.write_env({"LLM": "gemini"})
    assert stat.S_IMODE((pasta / ".env").stat().st_mode) == 0o600


def test_permissao_e_corrigida_em_arquivo_que_ja_existia_aberto(configurar: ModuleType, pasta: Path) -> None:
    (pasta / ".env").write_text("LLM=claude\n")
    (pasta / ".env").chmod(0o644)
    configurar.write_env({"LLM": "gemini"})
    assert stat.S_IMODE((pasta / ".env").stat().st_mode) == 0o600


def test_gravacao_segue_o_exemplo_e_preserva_comentarios(configurar: ModuleType, pasta: Path) -> None:
    configurar.write_env({"LLM": "gemini"})
    assert (pasta / ".env").read_text() == EXEMPLO.replace("LLM=claude", "LLM=gemini")


def test_variavel_comentada_no_exemplo_e_ativada_no_lugar(configurar: ModuleType, pasta: Path) -> None:
    configurar.write_env({"ROBO_NOME": "Bia"})
    linhas = (pasta / ".env").read_text().splitlines()
    assert "ROBO_NOME=Bia" in linhas
    assert "# ROBO_NOME=Boxia" not in linhas
    assert linhas.index("ROBO_NOME=Bia") == linhas.index("# Nome do robô (opcional).") + 1


def test_variavel_fora_do_exemplo_vai_para_o_fim(configurar: ModuleType, pasta: Path) -> None:
    configurar.write_env({"LLM": "gemini", "CLAUDE_CODE_OAUTH_TOKEN": "token-de-teste"})
    linhas = (pasta / ".env").read_text().splitlines()
    assert linhas[-2:] == ["# Outras configurações", "CLAUDE_CODE_OAUTH_TOKEN=token-de-teste"]


def test_sem_variaveis_extras_nao_ha_secao_de_outras_configuracoes(configurar: ModuleType, pasta: Path) -> None:
    configurar.write_env({"LLM": "gemini"})
    assert "Outras configurações" not in (pasta / ".env").read_text()


def test_regravar_o_que_foi_lido_nao_muda_o_arquivo(configurar: ModuleType, pasta: Path) -> None:
    configurar.write_env({"LLM": "gemini", "ROBO_NOME": "Bia", "EXTRA": "1"})
    primeira = (pasta / ".env").read_text()
    configurar.write_env(configurar.read_env(pasta / ".env"))
    assert (pasta / ".env").read_text() == primeira


def test_gravacao_sem_exemplo_grava_so_os_valores(configurar: ModuleType, pasta: Path) -> None:
    (pasta / ".env.example").unlink()
    configurar.write_env({"LLM": "eco", "PORT": "9000"})
    assert configurar.read_env(pasta / ".env") == {"LLM": "eco", "PORT": "9000"}


def test_exemplo_real_grava_cada_variavel_uma_unica_vez(configurar: ModuleType, pasta: Path) -> None:
    """O .env.example do projeto (sem segredos) funciona como modelo: nada duplicado, nada sobrando."""
    (pasta / ".env.example").write_text((ROOT / ".env.example").read_text())
    chaves = sorted(configurar.read_env(pasta / ".env.example"))
    assert chaves, "o .env.example deveria ter variáveis ativas"
    valores = {chave: f"valor-{numero}" for numero, chave in enumerate(chaves)}
    configurar.write_env(valores)
    texto = (pasta / ".env").read_text()
    assert configurar.read_env(pasta / ".env") == valores
    assert "Outras configurações" not in texto
    for chave in chaves:
        assert sum(linha.startswith(f"{chave}=") for linha in texto.splitlines()) == 1


# add_calendar


def test_agenda_sem_env_orienta_a_rodar_a_configuracao(configurar: ModuleType, pasta: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    digitar(configurar, monkeypatch, AGENDA)
    with pytest.raises(SystemExit) as erro:
        configurar.add_calendar()
    assert "configurar.py" in str(erro.value)
    assert not (pasta / ".env").exists()


def test_agenda_valida_e_adicionada_sem_mexer_no_resto(configurar: ModuleType, pasta: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    configurar.write_env({"LLM": "gemini", "ROBO_NOME": "Bia"})
    digitar(configurar, monkeypatch, f"  {AGENDA}  ")
    configurar.add_calendar()
    lido = configurar.read_env(pasta / ".env")
    assert lido["AGENDA_ICS"] == AGENDA
    assert lido["LLM"] == "gemini"
    assert lido["ROBO_NOME"] == "Bia"
    assert stat.S_IMODE((pasta / ".env").stat().st_mode) == 0o600


def test_segunda_agenda_e_acrescentada_com_virgula(configurar: ModuleType, pasta: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    configurar.write_env({"LLM": "gemini", "AGENDA_ICS": AGENDA})
    digitar(configurar, monkeypatch, OUTRA_AGENDA)
    configurar.add_calendar()
    assert configurar.read_env(pasta / ".env")["AGENDA_ICS"] == f"{AGENDA},{OUTRA_AGENDA}"


def test_endereco_da_agenda_nao_aparece_na_tela(
    configurar: ModuleType, pasta: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    configurar.write_env({"LLM": "gemini"})
    digitar(configurar, monkeypatch, AGENDA)
    configurar.add_calendar()
    saida = capsys.readouterr()
    assert AGENDA not in saida.out + saida.err
    assert "private-0123456789abcdef" not in saida.out + saida.err


def test_endereco_publico_e_recusado(configurar: ModuleType, pasta: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    configurar.write_env({"LLM": "gemini", "AGENDA_ICS": AGENDA})
    antes = (pasta / ".env").read_text()
    digitar(configurar, monkeypatch, "https://calendar.google.com/calendar/ical/pessoa%40exemplo.com/public/basic.ics")
    with pytest.raises(SystemExit) as erro:
        configurar.add_calendar()
    assert "Endereço secreto" in str(erro.value)
    assert (pasta / ".env").read_text() == antes


@pytest.mark.parametrize(
    "endereco",
    [
        "",
        "https://calendar.google.com/calendar/u/0/r",
        "http://calendar.google.com/calendar/ical/pessoa/private-abc/basic.ics",
        "webcal://calendar.google.com/calendar/ical/pessoa/private-abc/basic.ics",
        "minha agenda",
    ],
)
def test_endereco_que_nao_e_ical_e_recusado(configurar: ModuleType, pasta: Path, monkeypatch: pytest.MonkeyPatch, endereco: str) -> None:
    configurar.write_env({"LLM": "gemini", "AGENDA_ICS": AGENDA})
    antes = (pasta / ".env").read_text()
    digitar(configurar, monkeypatch, endereco)
    with pytest.raises(SystemExit) as erro:
        configurar.add_calendar()
    assert "Nada foi alterado" in str(erro.value)
    assert (pasta / ".env").read_text() == antes


def test_endereco_com_ics_no_meio_e_recusado(configurar: ModuleType, pasta: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    configurar.write_env({"LLM": "gemini"})
    digitar(configurar, monkeypatch, "https://exemplo.com/basic.ics.html")
    with pytest.raises(SystemExit):
        configurar.add_calendar()


def test_agenda_repetida_nao_e_adicionada_de_novo(
    configurar: ModuleType, pasta: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    configurar.write_env({"LLM": "gemini", "AGENDA_ICS": f"{AGENDA},{OUTRA_AGENDA}"})
    antes = (pasta / ".env").read_text()
    digitar(configurar, monkeypatch, OUTRA_AGENDA)
    configurar.add_calendar()
    assert (pasta / ".env").read_text() == antes
    assert "já estava configurada" in capsys.readouterr().out


def test_limpar_remove_todas_as_agendas_sem_perguntar(configurar: ModuleType, pasta: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    configurar.write_env({"LLM": "gemini", "AGENDA_ICS": f"{AGENDA},{OUTRA_AGENDA}"})

    def nao_perguntar(prompt: str = "") -> str:
        raise AssertionError("não deveria pedir o endereço ao limpar")

    monkeypatch.setattr(configurar.getpass, "getpass", nao_perguntar)
    monkeypatch.setattr(sys, "argv", ["configurar.py", "agenda", "--limpar"])
    configurar.add_calendar()
    lido = configurar.read_env(pasta / ".env")
    assert lido["AGENDA_ICS"] == ""
    assert lido["LLM"] == "gemini"


def test_main_com_argumento_agenda_adiciona_a_agenda(configurar: ModuleType, pasta: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    configurar.write_env({"LLM": "gemini"})
    digitar(configurar, monkeypatch, AGENDA)
    configurar.main()
    assert configurar.read_env(pasta / ".env")["AGENDA_ICS"] == AGENDA
