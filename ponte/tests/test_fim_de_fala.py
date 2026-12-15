"""Fim da fala com ruído de fundo: o zumbido de uma placa real, que o webrtcvad toma por voz."""

import numpy as np
import pytest
import webrtcvad

from ponte.audio import IN_RATE, UtteranceDetector

_FRAME = IN_RATE * 60 // 1000  # a placa manda quadros de 60 ms


def _tone(seconds: float, db: float, freqs: tuple[int, ...]) -> np.ndarray:
    t = np.arange(int(seconds * IN_RATE)) / IN_RATE
    wave = sum(np.sin(2 * np.pi * f * t + f) for f in freqs)
    return wave / np.sqrt(np.mean(wave**2)) * 32768 * 10 ** (db / 20)


def _hum(seconds: float, db: float = -31) -> np.ndarray:
    return _tone(seconds, db, (42, 120, 300, 620, 840))


def _voice(seconds: float, db: float = -17) -> np.ndarray:
    """Voz sintética com sílabas: um tom sem variação deixa de ser voz para o webrtcvad em menos de 1 s."""
    wave = _tone(seconds, db, (150, 300, 450, 600, 900, 1500))
    return wave * (0.25 + 0.75 * np.abs(np.sin(2 * np.pi * 2.5 * np.arange(len(wave)) / IN_RATE + 0.5)))


def _feed(detector: UtteranceDetector, audio: np.ndarray) -> list[tuple[float, float]]:
    """Alimenta o detector e devolve (quando terminou, duração) de cada fala, em segundos."""
    pcm = np.clip(audio, -32768, 32767).astype(np.int16)
    found = []
    for start in range(0, len(pcm) - _FRAME + 1, _FRAME):
        speech = detector.feed(pcm[start : start + _FRAME].tobytes())
        if speech is not None:
            found.append(((start + _FRAME) / IN_RATE, len(speech) / 2 / IN_RATE))
    return found


def test_o_zumbido_engana_o_webrtcvad() -> None:
    frame = _hum(0.03).astype(np.int16).tobytes()
    assert webrtcvad.Vad(3).is_speech(frame, IN_RATE)


def test_so_ruido_nao_vira_fala() -> None:
    assert _feed(UtteranceDetector(700), _hum(35)) == []


@pytest.mark.parametrize("before", [0.0, 0.3, 2.0, 10.0])
def test_fala_com_ruido_termina_na_pausa(before: float) -> None:
    audio = _hum(before + 1.5 + 5)
    start = int(before * IN_RATE)
    audio[start : start + int(1.5 * IN_RATE)] += _voice(1.5)
    found = _feed(UtteranceDetector(700), audio)
    assert len(found) == 1
    ended, duration = found[0]
    assert before + 1.5 + 0.6 < ended < before + 1.5 + 1.2
    assert duration >= 1.5 + 0.6  # a fala inteira, desde o começo


def test_fala_em_ambiente_silencioso() -> None:
    audio = np.random.default_rng(1).normal(0, 33, 6 * IN_RATE)  # chiado de -60 dBFS
    audio[2 * IN_RATE : 3 * IN_RATE] += _voice(1.0, db=-28)
    found = _feed(UtteranceDetector(700), audio)
    assert len(found) == 1
    assert 3.6 < found[0][0] < 4.2


def test_duas_falas_seguidas() -> None:
    detector = UtteranceDetector(700)
    audio = _hum(10)
    for at in (2, 6):
        audio[at * IN_RATE : (at + 1) * IN_RATE] += _voice(1.0)
    assert len(_feed(detector, audio)) == 2


def test_modo_manual_so_com_ruido() -> None:
    detector = UtteranceDetector(700)
    assert _feed(detector, _hum(0.5)) == []
    assert not detector.has_speech
