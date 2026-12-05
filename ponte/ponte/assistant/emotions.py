"""Rosto do robô: escolhe a emoção mostrada na tela a partir do que a pessoa disse.

A placa não envia toques na tela ao servidor, então o "carinho" chega pela voz: elogios,
"te amo", "fofa" e parecidos. A detecção é local e instantânea, sem custo de tokens, e roda
antes da resposta começar, para o rosto já reagir quando o robô fala.

Nomes de emoção usados pelo firmware XiaoZhi (llm.emotion). Nome desconhecido vira um emoji
de reserva na tela, sem erro.
"""

from __future__ import annotations

import re

# Ordem importa: a primeira regra que casar define a emoção.
_RULES: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (emotion, re.compile(pattern, re.IGNORECASE))
    for emotion, pattern in (
        # Ofensa: o robô fica triste, sem revidar.
        ("sad", r"\b(burr[ao]|idiota|est[úu]pid[ao]|in[úu]til|odeio voc[êe]|cala a boca|chat[ao] demais)\b"),
        # A pessoa está mal: o robô acolhe.
        ("loving", r"\b(estou|t[ôo]|me sinto) (triste|chatead[ao]|sozinh[ao]|mal|pra baixo)\b"),
        # Carinho e elogio ao robô.
        (
            "loving",
            r"\b(te amo|amo voc[êe]|gosto (muito )?de voc[êe]|fofinh[ao]|fof[ao]|lind[ao]|"
            r"carinho|abra[çc]o|beijo|meu amor|querid[ao]|xod[óo]|minha (amiga|companheira)|"
            r"meu (amigo|companheiro)|voc[êe] [ée] (demais|incr[íi]vel|a melhor|o melhor))\b",
        ),
        ("laughing", r"(k{3,}|(ha){2,}|(he){2,}|\brs(rs)*\b|\bpiada\b|engra[çc]ad|que gra[çc]a)"),
        ("sleepy", r"\b(boa noite|vou dormir|que sono|t[ôo] com sono|cansad[ao])\b"),
        ("surprised", r"\b(nossa|uau|caramba|n[ãa]o acredito|s[ée]rio)\b"),
        ("happy", r"\b(obrigad[ao]|valeu|parab[ée]ns|perfeito|[óo]timo|excelente|bom dia|boa tarde|oi|ol[áa])\b"),
    )
)


def emotion_for(text: str) -> str | None:
    """Emoção para a fala da pessoa, ou None se nada marcante foi dito."""
    for emotion, pattern in _RULES:
        if pattern.search(text):
            return emotion
    return None
