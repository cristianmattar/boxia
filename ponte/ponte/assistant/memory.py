"""Memória de curto prazo: as últimas trocas de cada placa, para a conversa seguinte ter contexto.

Cada vez que a placa acorda, o modelo começa uma conversa nova. Com a memória, ele recebe um resumo
do que foi dito há pouco ("e amanhã?" depois de perguntar do clima passa a fazer sentido).

Fica só na memória do processo: nada vai para o disco, e tudo some quando a ponte reinicia ou
quando o prazo (MEMORIA_MIN) passa.
"""

from __future__ import annotations

import time
from collections import deque

_MAX_DEVICES = 64
_MAX_TEXT = 240

Turn = tuple[str, str]  # (o que a pessoa disse, o que o robô respondeu)


def _short(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= _MAX_TEXT else text[: _MAX_TEXT - 1].rstrip() + "…"


class Memory:
    def __init__(self, ttl_s: int, max_turns: int = 8) -> None:
        self._ttl_s = ttl_s
        self._max_turns = max_turns
        self._turns: dict[str, deque[tuple[float, str, str]]] = {}

    @property
    def enabled(self) -> bool:
        return self._ttl_s > 0

    def add(self, device: str, user: str, robot: str) -> None:
        """Guarda uma troca. Falas vazias (ruído, resposta interrompida) não entram."""
        user, robot = _short(user), _short(robot)
        if not self.enabled or not user or not robot:
            return
        turns = self._turns.pop(device, None)
        if turns is None:
            turns = deque(maxlen=self._max_turns)
            while len(self._turns) >= _MAX_DEVICES:
                del self._turns[next(iter(self._turns))]  # descarta a placa que falou há mais tempo
        turns.append((time.monotonic(), user, robot))
        self._turns[device] = turns

    def recent(self, device: str) -> list[Turn]:
        """Trocas ainda dentro do prazo, da mais antiga para a mais nova."""
        turns = self._turns.get(device)
        if not turns:
            return []
        limit = time.monotonic() - self._ttl_s
        return [(user, robot) for at, user, robot in turns if at >= limit]

    def forget(self, device: str) -> None:
        self._turns.pop(device, None)
