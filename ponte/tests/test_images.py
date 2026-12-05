"""Imagens temporárias: endereço aleatório, validade e limite de itens."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

import ponte.images as images_module
from ponte.images import IMAGE_PATH, ImageStore

VALIDADE_S = 300
LIMITE = 50


@pytest.fixture
def relogio(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """Relógio controlado pelo teste. Troca só o `time` visto pelo módulo de imagens."""
    estado = SimpleNamespace(agora=1000.0)
    monkeypatch.setattr(images_module, "time", SimpleNamespace(monotonic=lambda: estado.agora))
    return estado


def test_imagem_guardada_e_devolvida(relogio: SimpleNamespace) -> None:
    loja = ImageStore()
    token = loja.put(b"png-1")
    assert loja.get(token) == b"png-1"


def test_token_desconhecido_nao_devolve_nada(relogio: SimpleNamespace) -> None:
    loja = ImageStore()
    loja.put(b"png-1")
    assert loja.get("nao-existe") is None
    assert loja.get("") is None


def test_cada_imagem_tem_um_endereco_diferente_e_dificil_de_adivinhar(relogio: SimpleNamespace) -> None:
    loja = ImageStore()
    tokens = {loja.put(b"mesma imagem") for _ in range(20)}
    assert len(tokens) == 20
    assert all(len(token) >= 16 for token in tokens)


def test_token_pode_ser_usado_na_url(relogio: SimpleNamespace) -> None:
    token = ImageStore().put(b"png")
    assert token.replace("-", "").replace("_", "").isalnum()
    assert IMAGE_PATH.startswith("/") and IMAGE_PATH.endswith("/")


def test_imagem_continua_disponivel_dentro_da_validade(relogio: SimpleNamespace) -> None:
    loja = ImageStore()
    token = loja.put(b"png")
    relogio.agora += VALIDADE_S - 1
    assert loja.get(token) == b"png"


def test_imagem_expira_depois_da_validade(relogio: SimpleNamespace) -> None:
    loja = ImageStore()
    token = loja.put(b"png")
    relogio.agora += VALIDADE_S + 1
    assert loja.get(token) is None


def test_ler_a_imagem_nao_renova_a_validade(relogio: SimpleNamespace) -> None:
    loja = ImageStore()
    token = loja.put(b"png")
    relogio.agora += VALIDADE_S - 10
    assert loja.get(token) == b"png"
    relogio.agora += 20
    assert loja.get(token) is None


def test_so_as_imagens_vencidas_expiram(relogio: SimpleNamespace) -> None:
    loja = ImageStore()
    antiga = loja.put(b"antiga")
    relogio.agora += VALIDADE_S - 10
    nova = loja.put(b"nova")
    relogio.agora += 20
    assert loja.get(antiga) is None
    assert loja.get(nova) == b"nova"


def test_limite_de_itens_descarta_as_mais_antigas(relogio: SimpleNamespace) -> None:
    loja = ImageStore()
    tokens = []
    for numero in range(LIMITE + 10):
        tokens.append(loja.put(f"png-{numero}".encode()))
        relogio.agora += 1
    disponiveis = [token for token in tokens if loja.get(token) is not None]
    assert len(disponiveis) == LIMITE
    assert disponiveis == tokens[-LIMITE:]
    assert loja.get(tokens[-1]) == f"png-{LIMITE + 9}".encode()


def test_lojas_diferentes_nao_compartilham_imagens(relogio: SimpleNamespace) -> None:
    primeira, segunda = ImageStore(), ImageStore()
    token = primeira.put(b"png")
    assert segunda.get(token) is None
