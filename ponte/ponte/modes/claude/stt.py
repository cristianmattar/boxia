"""Voz para texto com faster-whisper."""

from __future__ import annotations

import logging

import numpy as np
from faster_whisper import WhisperModel

from ...config import Config

log = logging.getLogger(__name__)


class SpeechToText:
    def __init__(self, cfg: Config) -> None:
        self._language = cfg.whisper_language
        self._model = self._load(cfg)

    @staticmethod
    def _load(cfg: Config) -> WhisperModel:
        device = cfg.whisper_device
        if device in ("auto", "cuda"):
            try:
                model = WhisperModel(cfg.whisper_model, device="cuda", compute_type="float16")
                log.info("Whisper %s carregado na GPU.", cfg.whisper_model)
                return model
            except Exception as exc:  # noqa: BLE001 (qualquer falha de CUDA cai para a CPU)
                if device == "cuda":
                    raise
                log.warning("Não foi possível usar a GPU (%s). Usando a CPU com o modelo small.", exc)
                return WhisperModel("small", device="cpu", compute_type="int8")
        model = WhisperModel(cfg.whisper_model, device="cpu", compute_type="int8")
        log.info("Whisper %s carregado na CPU.", cfg.whisper_model)
        return model

    def transcribe(self, pcm16k: bytes) -> str:
        """PCM int16 a 16 kHz para texto. Bloqueante: chamar fora do loop de eventos."""
        audio = np.frombuffer(pcm16k, dtype=np.int16).astype(np.float32) / 32768.0
        segments, _ = self._model.transcribe(
            audio,
            language=self._language,
            beam_size=5,
            temperature=0.0,  # sem novas tentativas: num áudio ruidoso elas multiplicam a espera
            condition_on_previous_text=False,
            vad_filter=False,
        )
        return " ".join(seg.text.strip() for seg in segments).strip()
