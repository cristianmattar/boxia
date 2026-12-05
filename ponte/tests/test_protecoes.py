"""Proteções do conftest: os testes não acessam a rede nem o .env do desenvolvedor."""

from __future__ import annotations

import socket

import dotenv
import pytest

import ponte.config as config_module


def test_conexao_para_fora_da_maquina_e_recusada() -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as conexao:
        with pytest.raises(RuntimeError, match="não podem acessar a rede"):
            conexao.connect(("192.0.2.1", 80))  # endereço reservado para documentação


def test_resolucao_de_nomes_externos_e_recusada() -> None:
    with pytest.raises(RuntimeError, match="não podem acessar a rede"):
        socket.getaddrinfo("exemplo.invalid", 443)


def test_leitura_do_env_esta_desativada() -> None:
    assert getattr(config_module, "load_dotenv") is not dotenv.load_dotenv
