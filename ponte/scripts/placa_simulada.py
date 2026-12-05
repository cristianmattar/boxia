"""Simula a placa para testar a ponte sem hardware.

Faz o mesmo caminho da ESP32: pede a configuração no endpoint de OTA, abre o WebSocket,
manda `hello` e `listen start`, envia uma pergunta como áudio Opus e grava a resposta.

Uso:
    .venv/bin/python scripts/placa_simulada.py "Qual é a capital da França?"
    .venv/bin/python scripts/placa_simulada.py --wav pergunta.wav
    .venv/bin/python scripts/placa_simulada.py --ota https://robo.seudominio.com.br/xiaozhi/ota/SEGREDO/

Use em --ota a mesma URL que a ponte mostra ao iniciar. Sem --ota, o script usa a ponte local
(127.0.0.1) com o PONTE_SEGREDO do ambiente, o que funciona de dentro do container:
    docker compose exec ponte python scripts/placa_simulada.py "Que horas são?"

A pergunta em texto é convertida em fala com a mesma voz Piper da ponte.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
import wave
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import aiohttp
import numpy as np
import opuslib
import soxr

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ponte.audio import IN_FRAME_SAMPLES, IN_RATE, OUT_FRAME_SAMPLES, OUT_RATE  # noqa: E402

HEADERS = {
    "Device-Id": "02:00:00:00:00:01",
    "Client-Id": "11111111-2222-4333-8444-555555555555",
    "Protocol-Version": "1",
    "User-Agent": "bread-compact-wifi-128x64/2.6.0",
}


def question_audio(text: str | None, wav_path: Path | None) -> np.ndarray:
    """Pergunta como PCM float32 a 16 kHz."""
    if wav_path:
        with wave.open(str(wav_path)) as w:
            rate = w.getframerate()
            data = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
            if w.getnchannels() > 1:
                data = data.reshape(-1, w.getnchannels()).mean(axis=1).astype(np.int16)
        audio = data.astype(np.float32) / 32768.0
        return soxr.resample(audio, rate, IN_RATE) if rate != IN_RATE else audio
    from piper import PiperVoice

    voice = PiperVoice.load(str(ROOT / "vozes" / "pt_BR-faber-medium.onnx"))
    parts, rate = [], IN_RATE
    for chunk in voice.synthesize(text or ""):
        rate = chunk.sample_rate
        parts.append(chunk.audio_float_array)
    resampled: np.ndarray = soxr.resample(np.concatenate(parts), rate, IN_RATE)
    return resampled


async def run(ota_url: str, mac: str, audio: np.ndarray, out: Path, boxia: bool = False) -> int:
    headers = dict(HEADERS, **{"Device-Id": mac})
    async with aiohttp.ClientSession() as http:
        async with http.post(ota_url, headers=headers, json={"application": {"version": "2.6.0"}}) as r:
            if r.status != 200:
                print(f"A ponte recusou a configuração (HTTP {r.status}): {await r.text()}")
                return 1
            ota = await r.json()
        print("OTA:", json.dumps(dict(ota, websocket=dict(ota["websocket"], token="***")), ensure_ascii=False))
        ws_url = ota["websocket"]["url"]
        if urlsplit(ota_url).hostname in ("127.0.0.1", "localhost"):
            # Teste local: conecta o WebSocket no mesmo endereço do OTA, não no IP anunciado às placas.
            ws = urlsplit(ws_url)
            ws_url = urlunsplit((ws.scheme, urlsplit(ota_url).netloc, ws.path, ws.query, ws.fragment))
        token = ota["websocket"].get("token", "")
        if token:
            # Igual ao firmware: o token vai no cabeçalho Authorization com o prefixo Bearer.
            headers["Authorization"] = f"Bearer {token}"

        enc = opuslib.Encoder(IN_RATE, 1, opuslib.APPLICATION_VOIP)
        dec = opuslib.Decoder(OUT_RATE, 1)
        # Fala seguida de 1,5 s de silêncio para a ponte perceber o fim.
        pcm = np.concatenate([audio, np.zeros(int(IN_RATE * 1.5), dtype=np.float32)])
        pcm16 = (np.clip(pcm, -1, 1) * 32767).astype(np.int16)
        pcm16 = np.concatenate([pcm16, np.zeros(-len(pcm16) % IN_FRAME_SAMPLES, dtype=np.int16)])
        frames = [
            enc.encode(pcm16[i : i + IN_FRAME_SAMPLES].tobytes(), IN_FRAME_SAMPLES)
            for i in range(0, len(pcm16), IN_FRAME_SAMPLES)
        ]

        received = bytearray()
        t0 = time.monotonic()
        t_first_audio: float | None = None
        async with http.ws_connect(ws_url, headers=headers) as ws:
            await ws.send_str(json.dumps({
                "type": "hello", "version": 1, "transport": "websocket",
                # Com --boxia, a placa simulada se anuncia como firmware Boxia (cartões nativos).
                **({"features": {"boxia_ui": True}} if boxia else {}),
                "audio_params": {"format": "opus", "sample_rate": 16000, "channels": 1, "frame_duration": 60},
            }))
            hello = json.loads((await ws.receive(timeout=10)).data)
            assert hello["type"] == "hello", hello
            sid = hello["session_id"]
            await ws.send_str(json.dumps({"session_id": sid, "type": "listen", "state": "start", "mode": "auto"}))

            async def send_mic() -> None:
                for f in frames:
                    await ws.send_bytes(f)
                    await asyncio.sleep(0.06)

            sender = asyncio.create_task(send_mic())
            t_end_speech = t0 + len(audio) / IN_RATE
            while True:
                msg = await ws.receive(timeout=60)
                if msg.type == aiohttp.WSMsgType.TEXT:
                    data = json.loads(msg.data)
                    print("<-", json.dumps(data, ensure_ascii=False))
                    if data.get("type") == "tts" and data.get("state") == "stop":
                        break
                elif msg.type == aiohttp.WSMsgType.BINARY:
                    if t_first_audio is None:
                        t_first_audio = time.monotonic()
                    received += dec.decode(msg.data, OUT_FRAME_SAMPLES)
                else:
                    print("Conexão encerrada:", msg.type)
                    return 1
            sender.cancel()

        with wave.open(str(out), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(OUT_RATE)
            w.writeframes(bytes(received))
        seconds = len(received) / 2 / OUT_RATE
        print(f"Resposta gravada em {out} ({seconds:.1f} s de áudio).")
        if t_first_audio:
            print(f"Latência do fim da fala até o primeiro áudio: {t_first_audio - t_end_speech:.2f} s")
        return 0 if seconds > 0 else 1


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("texto", nargs="?", default="Qual é a capital da França?")
    p.add_argument("--wav", type=Path)
    secret = os.environ.get("PONTE_SEGREDO", "").strip()
    local_ota = f"http://127.0.0.1:{os.environ.get('PORT', '8000')}/xiaozhi/ota/" + (f"{secret}/" if secret else "")
    p.add_argument("--ota", default=local_ota, help="URL de OTA mostrada pela ponte (padrão: a ponte local)")
    p.add_argument("--mac", default=HEADERS["Device-Id"], help="MAC que a placa simulada informa")
    p.add_argument("--boxia", action="store_true", help="anuncia o firmware Boxia, para ver os cartões nativos")
    p.add_argument("--saida", type=Path, default=Path("resposta.wav"))
    a = p.parse_args()
    audio = question_audio(a.texto, a.wav)
    sys.exit(asyncio.run(run(a.ota, a.mac, audio, a.saida, a.boxia)))


if __name__ == "__main__":
    main()
