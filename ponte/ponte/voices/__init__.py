"""Vozes locais (texto para voz), entregues a 24 kHz para a placa.

Motores, escolhidos pela variável TTS:
- piper (padrão): voz masculina pt_BR-faber-medium, cerca de 0,06 s por frase na CPU.
- kokoro (opcional, extra `kokoro`): voz feminina pf_dora, cerca de 0,3 s por frase. Em pt-BR
  ela soa com sotaque de Portugal; fica como alternativa.

No modo Gemini a voz local só fala os avisos de erro.
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

import numpy as np
import numpy.typing as npt
import soxr

from ..audio import OUT_RATE
from ..config import Config


class TextToSpeech(Protocol):
    def synthesize(self, text: str) -> npt.NDArray[np.int16]:
        """Texto para PCM int16 a 24 kHz. Bloqueante: chamar fora do loop de eventos."""
        ...


def to_int16(audio: npt.NDArray[np.float32], rate: int) -> npt.NDArray[np.int16]:
    """Áudio float em qualquer taxa para PCM int16 a 24 kHz."""
    if rate != OUT_RATE:
        audio = soxr.resample(audio, rate, OUT_RATE)
    out: npt.NDArray[np.int16] = (np.clip(audio, -1.0, 1.0) * 32767).astype(np.int16)
    return out


def missing_file(path: Path) -> SystemExit:
    return SystemExit(
        f"O arquivo {path.name} não foi encontrado na pasta vozes/. Baixe com: .venv/bin/python scripts/baixar_vozes.py"
    )


def make_tts(cfg: Config) -> TextToSpeech:
    if cfg.tts_engine == "kokoro":
        from .kokoro import KokoroTTS

        return KokoroTTS(cfg.voices_dir, cfg.kokoro_voice, cfg.kokoro_speed)
    from .piper import PiperTTS

    return PiperTTS(cfg.piper_voice_path)
