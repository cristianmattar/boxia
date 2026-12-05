"""Voz Kokoro (opcional): feminina, mais natural, porém com sotaque de Portugal em pt-BR.

Requer o extra `kokoro` (pip install -e ".[kokoro]") e os arquivos do modelo, baixados com
`scripts/baixar_vozes.py --kokoro`.
"""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
import numpy.typing as npt

from ..config import KOKORO_MODEL, KOKORO_VOICES
from . import missing_file, to_int16

log = logging.getLogger(__name__)


class KokoroTTS:
    def __init__(self, voices_dir: Path, voice: str, speed: float) -> None:
        try:
            from kokoro_onnx import Kokoro
        except ImportError as exc:
            raise SystemExit('TTS=kokoro precisa do extra kokoro: .venv/bin/pip install -e ".[kokoro]"') from exc
        for name in (KOKORO_MODEL, KOKORO_VOICES):
            if not (voices_dir / name).exists():
                raise missing_file(voices_dir / name)
        self._kokoro = Kokoro(str(voices_dir / KOKORO_MODEL), str(voices_dir / KOKORO_VOICES))
        if voice not in self._kokoro.get_voices():
            raise SystemExit(f"A voz Kokoro {voice!r} não existe. Vozes em português: pf_dora, pm_alex, pm_santa.")
        self._voice = voice
        self._speed = speed
        # A primeira síntese carrega o fonemizador. Feita aqui, não atrasa a primeira resposta.
        self._kokoro.create("Oi.", voice=voice, speed=speed, lang="pt-br")
        log.info("Voz Kokoro %s carregada.", voice)

    def synthesize(self, text: str) -> npt.NDArray[np.int16]:
        audio, rate = self._kokoro.create(text, voice=self._voice, speed=self._speed, lang="pt-br")
        if len(audio) == 0:
            return np.zeros(0, dtype=np.int16)
        return to_int16(np.asarray(audio, dtype=np.float32), rate)
