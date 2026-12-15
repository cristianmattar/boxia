"""Codificação Opus e detecção de fim de fala.

A placa envia Opus a 16 kHz, mono, em quadros de 60 ms. A ponte responde com Opus a 24 kHz,
também em quadros de 60 ms, como no servidor oficial do XiaoZhi.
"""

from __future__ import annotations

import logging
import time
import wave
from collections import deque
from pathlib import Path

import numpy as np
import numpy.typing as npt
import opuslib
import webrtcvad

IN_RATE = 16_000
OUT_RATE = 24_000
FRAME_MS = 60
IN_FRAME_SAMPLES = IN_RATE * FRAME_MS // 1000  # 960
OUT_FRAME_SAMPLES = OUT_RATE * FRAME_MS // 1000  # 1440

# O webrtcvad só aceita quadros de 10, 20 ou 30 ms.
_VAD_FRAME_MS = 30
_VAD_FRAME_BYTES = IN_RATE * _VAD_FRAME_MS // 1000 * 2  # 960 bytes (int16)


class OpusDecoder:
    def __init__(self) -> None:
        self._dec = opuslib.Decoder(IN_RATE, 1)

    def decode(self, packet: bytes) -> bytes:
        """Opus da placa para PCM int16 a 16 kHz."""
        pcm: bytes = self._dec.decode(packet, IN_FRAME_SAMPLES)
        return pcm


class OpusEncoder:
    def __init__(self) -> None:
        self._enc = opuslib.Encoder(OUT_RATE, 1, opuslib.APPLICATION_AUDIO)

    def encode(self, pcm: npt.NDArray[np.int16]) -> list[bytes]:
        """PCM int16 a 24 kHz para uma lista de pacotes Opus de 60 ms."""
        remainder = len(pcm) % OUT_FRAME_SAMPLES
        if remainder:
            pcm = np.concatenate([pcm, np.zeros(OUT_FRAME_SAMPLES - remainder, dtype=np.int16)])
        packets: list[bytes] = []
        for start in range(0, len(pcm), OUT_FRAME_SAMPLES):
            frame = pcm[start : start + OUT_FRAME_SAMPLES].tobytes()
            packets.append(self._enc.encode(frame, OUT_FRAME_SAMPLES))
        return packets


class LevelMeter:
    """Mostra no log, uma vez por segundo, o nível do áudio que chega do microfone.

    Serve para diagnosticar a fiação:
    - pico 0: a placa não recebe nenhum dado (SD sem ligação, ou SCK e WS sem clock);
    - pico sempre no máximo (32767): ruído digital, geralmente WS e SCK trocados;
    - média que sobe quando você fala: microfone funcionando.
    """

    def __init__(self, device: str, record_dir: Path | None = None) -> None:
        self._log = logging.getLogger(__name__)
        self._device = device
        self._buf = bytearray()
        self._record_dir = record_dir
        self._wav: wave.Wave_write | None = None

    def close(self) -> None:
        if self._wav is not None:
            self._wav.close()
            self._wav = None

    def _record(self, pcm: bytes) -> None:
        if self._record_dir is None:
            return
        if self._wav is None:
            self._record_dir.mkdir(parents=True, exist_ok=True)
            name = f"mic-{time.strftime('%Y%m%d-%H%M%S')}.wav"
            self._wav = wave.open(str(self._record_dir / name), "wb")
            self._wav.setnchannels(1)
            self._wav.setsampwidth(2)
            self._wav.setframerate(IN_RATE)
            self._log.info("[%s] gravando o microfone em %s", self._device, self._record_dir / name)
        self._wav.writeframes(pcm)

    def feed(self, pcm: bytes) -> None:
        self._record(pcm)
        self._buf += pcm
        if len(self._buf) < IN_RATE * 2:
            return
        samples = np.frombuffer(bytes(self._buf), dtype=np.int16).astype(np.float64)
        self._buf.clear()
        rms = float(np.sqrt(np.mean(samples**2)))
        peak = int(np.max(np.abs(samples)))
        db = 20 * np.log10(rms / 32768) if rms > 0 else float("-inf")
        self._log.info("[%s] microfone: média %.0f dBFS, pico %d", self._device, db, peak)


def _level_db(frame: bytes) -> float:
    samples = np.frombuffer(frame, dtype=np.int16).astype(np.float64)
    return float(20 * np.log10(max(1.0, np.sqrt(np.mean(samples**2))) / 32768))


class UtteranceDetector:
    """Junta o áudio do microfone e avisa quando a pessoa terminou de falar.

    A fala começa depois de alguns quadros seguidos com voz e termina depois de
    `silence_ms` de silêncio. Um trecho curto antes do início é guardado para não
    cortar a primeira sílaba.

    Só conta como voz o que também está acima do ruído de fundo: o webrtcvad toma um zumbido constante
    por fala, e sem essa comparação a frase só terminaria em MAX_SECONDS.
    """

    START_FRAMES = 3  # 90 ms de voz seguida para considerar que a fala começou
    PREROLL_FRAMES = 10  # 300 ms guardados antes do início
    MAX_SECONDS = 30
    NOISE_FRAMES = 5000 // _VAD_FRAME_MS  # janela em que o ruído de fundo é medido
    NOISE_LEARN_FRAMES = 2000 // _VAD_FRAME_MS  # antes disso, uma fala logo no começo se passaria por ruído
    NOISE_MARGIN_DB = 6.0  # quanto a voz precisa passar do ruído
    NOISE_MIN_DB = -60.0  # num ambiente silencioso, o limite não cai além daqui

    def __init__(self, silence_ms: int, aggressiveness: int = 2) -> None:
        self._vad = webrtcvad.Vad(aggressiveness)
        self._silence_frames_needed = max(1, silence_ms // _VAD_FRAME_MS)
        self._max_bytes = IN_RATE * 2 * self.MAX_SECONDS
        self._levels: deque[float] = deque(maxlen=self.NOISE_FRAMES)  # fica entre as falas: a sala é a mesma
        self.reset()

    def reset(self) -> None:
        self._pending = b""
        self._preroll: deque[bytes] = deque(maxlen=self.PREROLL_FRAMES)
        self._speech = bytearray()
        self._speech_levels: list[float] = []
        self._in_speech = False
        self._voiced_run = 0
        self._silence_run = 0

    @property
    def has_speech(self) -> bool:
        return self._in_speech and self._above_noise()

    def _threshold(self) -> float:
        """Volume mínimo da voz: o ruído de fundo é o que resta nas pausas, o décimo mais baixo da janela."""
        return max(self.NOISE_MIN_DB, float(np.percentile(self._levels, 10))) + self.NOISE_MARGIN_DB

    def _above_noise(self) -> bool:
        threshold = self._threshold()
        return sum(level > threshold for level in self._speech_levels) >= self.START_FRAMES

    def take(self) -> bytes:
        """Devolve o áudio acumulado da fala atual e reinicia o detector."""
        audio = bytes(self._speech)
        self.reset()
        return audio

    def feed(self, pcm: bytes) -> bytes | None:
        """Recebe PCM a 16 kHz. Devolve a fala completa quando ela termina."""
        self._pending += pcm
        while len(self._pending) >= _VAD_FRAME_BYTES:
            frame = self._pending[:_VAD_FRAME_BYTES]
            self._pending = self._pending[_VAD_FRAME_BYTES:]
            level = _level_db(frame)
            self._levels.append(level)
            voiced = self._vad.is_speech(frame, IN_RATE)

            if not self._in_speech:
                self._preroll.append(frame)
                self._voiced_run = self._voiced_run + 1 if voiced else 0
                if self._voiced_run >= self.START_FRAMES:
                    self._in_speech = True
                    self._silence_run = 0
                    for f in self._preroll:
                        self._speech += f
                        self._speech_levels.append(_level_db(f))
                    self._preroll.clear()
                continue

            self._speech += frame
            self._speech_levels.append(level)
            voiced = voiced and level > self._threshold()
            self._silence_run = 0 if voiced else self._silence_run + 1
            if self._silence_run >= self._silence_frames_needed or len(self._speech) >= self._max_bytes:
                if self._above_noise():
                    return self.take()
                if len(self._levels) < self.NOISE_LEARN_FRAMES:
                    continue
                # Só ruído: descarta sem transcrever e continua ouvindo.
                pending = self._pending
                self.reset()
                self._pending = pending
        return None
