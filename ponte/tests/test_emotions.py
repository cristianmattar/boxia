"""Rosto do robô: emoção escolhida a partir do que a pessoa disse."""

from __future__ import annotations

import pytest

from ponte.assistant.emotions import emotion_for


@pytest.mark.parametrize(
    ("fala", "emocao"),
    [
        ("você é burro", "sad"),
        ("cala a boca", "sad"),
        ("que robô inútil", "sad"),
        ("estou triste hoje", "loving"),
        ("tô sozinho em casa", "loving"),
        ("me sinto mal", "loving"),
        ("te amo", "loving"),
        ("gosto muito de você", "loving"),
        ("que fofa", "loving"),
        ("você é demais", "loving"),
        ("kkkkk", "laughing"),
        ("hahaha", "laughing"),
        ("conta uma piada", "laughing"),
        ("muito engraçado", "laughing"),
        ("boa noite", "sleepy"),
        ("tô com sono", "sleepy"),
        ("nossa, que legal", "surprised"),
        ("não acredito", "surprised"),
        ("obrigado", "happy"),
        ("bom dia", "happy"),
        ("olá", "happy"),
        ("parabéns", "happy"),
    ],
)
def test_emocao_para_a_fala(fala: str, emocao: str) -> None:
    assert emotion_for(fala) == emocao


@pytest.mark.parametrize("fala", ["", "que horas são", "qual a previsão do tempo em Curitiba", "aumenta o volume"])
def test_fala_neutra_nao_tem_emocao(fala: str) -> None:
    assert emotion_for(fala) is None


@pytest.mark.parametrize("fala", ["TE AMO", "Obrigada", "BOA NOITE", "Nossa"])
def test_maiusculas_nao_mudam_a_emocao(fala: str) -> None:
    assert emotion_for(fala) == emotion_for(fala.lower())
    assert emotion_for(fala) is not None


@pytest.mark.parametrize(("fala", "emocao"), [("voce e incrivel", "loving"), ("to com sono", "sleepy"), ("ola", "happy")])
def test_fala_sem_acentos_e_reconhecida(fala: str, emocao: str) -> None:
    assert emotion_for(fala) == emocao


def test_ofensa_vem_antes_do_elogio() -> None:
    assert emotion_for("você é linda mas é burra") == "sad"


def test_tristeza_da_pessoa_vem_antes_do_agradecimento() -> None:
    assert emotion_for("obrigado, mas estou triste") == "loving"


@pytest.mark.parametrize("fala", ["a foice cortou", "comprei um boiadeiro", "o burrito chegou"])
def test_palavra_parecida_nao_dispara_emocao(fala: str) -> None:
    assert emotion_for(fala) is None
