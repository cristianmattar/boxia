"""Assistente de configuração da ponte: cria ou atualiza o arquivo .env com perguntas simples.

Uso (não precisa instalar nada antes):
    python3 scripts/configurar.py            configuração completa
    python3 scripts/configurar.py agenda     adiciona uma agenda do Google (repita para cada uma)
    python3 scripts/configurar.py agenda --limpar   remove todas as agendas

- Mantém os valores que já existem no .env e pergunta só o necessário.
- Chaves e tokens são digitados sem aparecer na tela.
- Gera o segredo de acesso automaticamente.
"""

from __future__ import annotations

import getpass
import os
import re
import secrets
import socket
import sys
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
ENV = ROOT / ".env"
EXAMPLE = ROOT / ".env.example"

MODES = {
    "1": ("gemini", "Gemini Live: conversa mais natural e rápida (chave grátis do Google AI Studio)"),
    "2": ("claude", "Claude: respostas pelo Claude da sua assinatura Pro ou Max, com voz local"),
    "3": ("eco", "Eco: repete o que ouviu, para testar o microfone e o alto-falante"),
}
_MAC = re.compile(r"^([0-9a-f]{2}[:-]){5}[0-9a-f]{2}$", re.IGNORECASE)


def read_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if path.exists():
        for line in path.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                key, _, value = line.partition("=")
                values[key.strip()] = value.strip()
    return values


def write_env(values: dict[str, str]) -> None:
    """Reescreve o .env a partir do exemplo, preservando comentários e a ordem das variáveis."""
    template = EXAMPLE.read_text().splitlines() if EXAMPLE.exists() else []
    written: set[str] = set()
    out: list[str] = []
    for line in template:
        match = re.match(r"^#?\s*([A-Z_]+)=", line)
        key = match.group(1) if match else None
        if key and key in values:
            out.append(f"{key}={values[key]}")
            written.add(key)
        else:
            out.append(line)
    extras = [f"{k}={v}" for k, v in values.items() if k not in written]
    if extras:
        out += ["", "# Outras configurações"] + extras
    # O arquivo tem chaves: já nasce legível só para o seu usuário.
    descriptor = os.open(ENV, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as file:
        file.write("\n".join(out) + "\n")
    ENV.chmod(0o600)


def ask(question: str, default: str = "") -> str:
    suffix = f" [{default}]" if default else ""
    answer = input(f"{question}{suffix}: ").strip()
    return answer or default


def ask_secret(question: str, current: str) -> str:
    hint = " (Enter mantém a atual)" if current else ""
    answer = getpass.getpass(f"{question}{hint}: ").strip()
    return answer or current


def lan_ip() -> str:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("10.255.255.255", 1))
            return str(s.getsockname()[0])
        except OSError:
            return "127.0.0.1"


def add_calendar() -> None:
    """Adiciona o endereço iCal de mais uma agenda, sem mexer no resto do .env."""
    if not ENV.exists():
        sys.exit("Ainda não existe .env. Rode primeiro: python3 scripts/configurar.py")
    values = read_env(ENV)
    urls = [u for u in values.get("AGENDA_ICS", "").split(",") if u.strip()]
    if "--limpar" in sys.argv:
        values["AGENDA_ICS"] = ""
        write_env(values)
        print("Todas as agendas foram removidas. Reinicie a ponte para aplicar.")
        return
    print(f"\nAgendas configuradas: {len(urls)}.")
    print('No Google Agenda pelo computador: Configurações > a agenda > "Endereço secreto no formato iCal" > copiar.')
    url = getpass.getpass("Cole o endereço iCal (não aparece na tela): ").strip()
    if not url.startswith("https://") or not urlsplit(url).path.endswith(".ics"):
        sys.exit("Isso não parece um endereço iCal (deve começar com https:// e terminar em .ics). Nada foi alterado.")
    if "/public/" in url:
        sys.exit(
            "Esse é o endereço público, que só funciona em agendas públicas. Copie o campo de baixo, "
            '"Endereço secreto no formato iCal" (aparece como pontinhos; use o ícone de copiar ao lado do olho). '
            "Nada foi alterado."
        )
    if url in urls:
        print("Essa agenda já estava configurada. Nada foi alterado.")
        return
    urls.append(url)
    values["AGENDA_ICS"] = ",".join(urls)
    write_env(values)
    print(f"Agenda adicionada. Total de agendas: {len(urls)}. Reinicie a ponte para aplicar: docker compose up -d")


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] == "agenda":
        add_calendar()
        return
    print("\nConfiguração da ponte do robô\n")
    if not EXAMPLE.exists():
        sys.exit("Rode este script de dentro da pasta ponte do projeto.")
    values = read_env(ENV)

    print("Como o robô deve responder?")
    for number, (_, label) in MODES.items():
        print(f"  {number}. {label}")
    current_mode = next((n for n, (m, _) in MODES.items() if m == values.get("LLM")), "1")
    values["LLM"] = MODES[ask("Escolha", current_mode).strip()[:1] or current_mode][0]

    if values["LLM"] == "gemini":
        print("\nCrie a chave em https://aistudio.google.com/apikey, num projeto sem faturamento (camada grátis).")
        values["GEMINI_API_KEY"] = ask_secret("Chave do Gemini", values.get("GEMINI_API_KEY", ""))
        values["GEMINI_VOICE"] = ask("Voz (Kore, Aoede, Leda, Zephyr, Puck, Charon, Fenrir, Orus)", values.get("GEMINI_VOICE", "Kore"))
        print("\nAgenda do Google (opcional, só leitura): no Google Agenda, Configurações > sua agenda >")
        print('"Endereço secreto no formato iCal". Deixe em branco para não usar.')
        agenda = ask_secret("Endereço iCal da agenda", values.get("AGENDA_ICS", ""))
        if agenda:
            values["AGENDA_ICS"] = agenda
    elif values["LLM"] == "claude":
        print("\nNo Docker ou numa VPS, gere um token da assinatura no seu PC com: claude setup-token")
        print("Rodando direto neste PC com o Claude Code logado, deixe em branco.")
        token = ask_secret("Token do Claude (opcional)", values.get("CLAUDE_CODE_OAUTH_TOKEN", ""))
        if token:
            values["CLAUDE_CODE_OAUTH_TOKEN"] = token

    print("\nOnde a ponte vai rodar?")
    print("  1. Neste computador, na rede local")
    print("  2. Numa VPS, com domínio e HTTPS")
    where = ask("Escolha", "2" if values.get("PUBLIC_URL", "").startswith("https://") else "1")
    if where == "2":
        domain = ask("Domínio (ex.: robo.seudominio.com.br)", values.get("DOMINIO", ""))
        values["DOMINIO"] = domain
        values["PUBLIC_URL"] = f"https://{domain}"
    else:
        default_url = values.get("PUBLIC_URL") or f"http://{lan_ip()}:8000"
        values["PUBLIC_URL"] = ask("Endereço deste computador para a placa", default_url)

    if not values.get("PONTE_SEGREDO"):
        values["PONTE_SEGREDO"] = secrets.token_urlsafe(32)
        print("\nSegredo de acesso gerado.")

    macs = ask("\nMACs das placas permitidas, separados por vírgula (vazio: qualquer placa com o segredo)", values.get("PLACAS_PERMITIDAS", ""))
    invalid = [m for m in (x.strip() for x in macs.split(",")) if m and not _MAC.match(m)]
    if invalid:
        print(f"Aviso: estes MACs parecem inválidos e foram mantidos assim mesmo: {', '.join(invalid)}")
    values["PLACAS_PERMITIDAS"] = macs

    values["ROBO_NOME"] = ask("Nome do robô (opcional)", values.get("ROBO_NOME", ""))
    values["SEU_NOME"] = ask("Seu nome, para o robô chamar você por ele (opcional)", values.get("SEU_NOME", ""))
    values["CIDADE_PADRAO"] = ask("Cidade para o clima (auto: detecta pela internet)", values.get("CIDADE_PADRAO", "auto"))

    write_env({k: v for k, v in values.items() if v != "" or k in ("PLACAS_PERMITIDAS", "ROBO_NOME", "SEU_NOME")})
    ota = f"{values['PUBLIC_URL']}/xiaozhi/ota/{values['PONTE_SEGREDO']}/"
    print(f"\nPronto. Configuração salva em {ENV}.")
    print("\nPróximos passos:")
    if where == "2":
        print("  docker compose -f docker-compose.yml -f docker-compose.vps.yml up -d --build")
    else:
        print("  docker compose up -d --build")
    print("\nURL de OTA para configurar nas placas (aba Avançado do portal de Wi-Fi):")
    print(f"  {ota}\n")


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        sys.exit("\nConfiguração cancelada. Nada foi alterado.")
