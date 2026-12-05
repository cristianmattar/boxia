"""Voz Piper (padrão): leve, rápida e local."""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
import numpy.typing as npt
from piper import PiperVoice

from ..audio import OUT_RATE
from . import missing_file, to_int16

log = logging.getLogger(__name__)


class PiperTTS:
    def __init__(self, voice_path: Path) -> None:
        if not voice_path.exists():
            raise missing_file(voice_path)
        self._voice = PiperVoice.load(str(voice_path))
        log.info("Voz Piper %s carregada.", voice_path.stem)

    def synthesize(self, text: str) -> npt.NDArray[np.int16]:
        parts: list[npt.NDArray[np.float32]] = []
        rate = OUT_RATE
        for chunk in self._voice.synthesize(text):
            rate = chunk.sample_rate
            parts.append(np.asarray(chunk.audio_float_array, dtype=np.float32))
        if not parts:
            return np.zeros(0, dtype=np.int16)
        return to_int16(np.concatenate(parts), rate)
