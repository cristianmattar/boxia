"""Recursos compartilhados pelos testes da ponte.

Os testes rodam sem rede e sem ler o arquivo .env real: a leitura do .env é desativada em todos
os testes e qualquer conexão para fora da própria máquina é recusada.
"""

from __future__ import annotations

import importlib.util
import re
import socket
from collections.abc import Callable, Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

import ponte.config as config_module
from ponte import device as device_module
from ponte.config import Config

ROOT = Path(__file__).resolve().parent.parent

# Segredo de exemplo, usado só nos testes.
SEGREDO = "segredo-de-teste-0123456789abcdef"
MAC = "aa:bb:cc:dd:ee:ff"

_LOCAIS = (None, "", "127.0.0.1", "::1", "localhost")

# Variáveis lidas por load_config. As do .env.example entram também, para cobrir as que forem
# criadas depois.
_VARIAVEIS = {
    "AGENDA_ICS", "CIDADE_PADRAO", "FUSO_HORARIO", "GEMINI_API_KEY", "GEMINI_BUSCA", "GEMINI_INATIVIDADE_S",
    "GEMINI_MODEL", "GEMINI_VOICE", "KOKORO_SPEED", "KOKORO_VOICE", "LLM", "MIC_LEVELS", "PIPER_VOICE",
    "PLACAS_PERMITIDAS", "PONTE_EFFORT", "PONTE_MODEL", "PONTE_SEGREDO", "PORT", "PUBLIC_HOST", "PUBLIC_URL",
    "ROBO_NOME", "SILENCE_MS", "TTS", "WHISPER_DEVICE", "WHISPER_LANGUAGE", "WHISPER_MODEL",
}  # fmt: skip


def _variaveis_do_exemplo() -> set[str]:
    exemplo = ROOT / ".env.example"
    if not exemplo.exists():
        return set()
    return {m.group(1) for line in exemplo.read_text().splitlines() if (m := re.match(r"^#?\s*([A-Z0-9_]+)=", line))}


@pytest.fixture(autouse=True)
def sem_env_real(monkeypatch: pytest.MonkeyPatch) -> None:
    """Nenhum teste lê o .env do desenvolvedor: load_dotenv não faz nada."""
    monkeypatch.setattr(config_module, "load_dotenv", lambda *args, **kwargs: False)


@pytest.fixture(autouse=True)
def sem_rede(monkeypatch: pytest.MonkeyPatch) -> None:
    """Recusa conexões para fora da própria máquina. O cliente de teste do aiohttp usa 127.0.0.1."""
    original = socket.socket.connect

    def connect(self: socket.socket, address: Any) -> Any:
        if isinstance(address, tuple) and address[0] not in _LOCAIS:
            raise RuntimeError(f"Os testes não podem acessar a rede (tentativa de conexão com {address[0]}).")
        return original(self, address)

    resolver = socket.getaddrinfo

    def getaddrinfo(host: Any, *args: Any, **kwargs: Any) -> Any:
        if host not in _LOCAIS:
            raise RuntimeError(f"Os testes não podem acessar a rede (tentativa de resolver {host!r}).")
        return resolver(host, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)


@pytest.fixture(autouse=True)
def pasta_de_fotos(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Nenhum teste lê a foto de fundo do desenvolvedor: a pasta de fotos é uma temporária, vazia."""
    pasta = tmp_path / "fotos"
    pasta.mkdir()
    monkeypatch.setattr(Config, "photos_dir", property(lambda _: pasta))
    return pasta


@pytest.fixture(autouse=True)
def memoria_de_placas_vazia() -> Iterator[None]:
    """A memória de ferramentas por placa é global: começa e termina vazia em cada teste."""
    device_module._KNOWN.clear()
    yield
    device_module._KNOWN.clear()


@pytest.fixture
def carregar_config(monkeypatch: pytest.MonkeyPatch) -> Callable[..., Config]:
    """Devolve load_config() com o ambiente limpo e só as variáveis informadas.

    Sem PUBLIC_URL nem PUBLIC_HOST, usa um endereço local fixo, para a ponte não consultar a rede.
    """

    def carregar(**variaveis: str) -> Config:
        for nome in _VARIAVEIS | _variaveis_do_exemplo():
            monkeypatch.delenv(nome, raising=False)
        if "PUBLIC_URL" not in variaveis and "PUBLIC_HOST" not in variaveis:
            variaveis["PUBLIC_URL"] = "http://192.168.0.10:8000"
        for nome, valor in variaveis.items():
            monkeypatch.setenv(nome, valor)
        return config_module.load_config()

    return carregar


@pytest.fixture
def configurar() -> ModuleType:
    """O script scripts/configurar.py, carregado como módulo (a pasta scripts não é um pacote)."""
    spec = importlib.util.spec_from_file_location("configurar_em_teste", ROOT / "scripts" / "configurar.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
