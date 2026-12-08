"""Ponto de entrada: python -m ponte"""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

from . import __version__


def _ensure_cuda_libs() -> None:
    """O faster-whisper precisa do cuBLAS e do cuDNN instalados pelo pip.

    O carregador do Linux só lê LD_LIBRARY_PATH na partida do processo, então o
    programa se reinicia uma vez com o caminho das bibliotecas configurado.
    """
    if os.environ.get("PONTE_CUDA_READY") == "1":
        return
    dirs: list[str] = []
    for package in ("nvidia.cublas", "nvidia.cudnn"):
        try:
            module = __import__(package, fromlist=["__path__"])
        except ImportError:
            continue
        for base in module.__path__:
            lib = Path(base) / "lib"
            if lib.is_dir():
                dirs.append(str(lib))
    env = dict(os.environ, PONTE_CUDA_READY="1")
    if dirs:
        env["LD_LIBRARY_PATH"] = os.pathsep.join(dirs + [os.environ.get("LD_LIBRARY_PATH", "")]).rstrip(os.pathsep)
    os.execve(sys.executable, [sys.executable, "-m", "ponte", *sys.argv[1:]], env)


def main() -> None:
    _ensure_cuda_libs()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    for noisy in ("aiohttp.access", "httpx", "faster_whisper", "huggingface_hub"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    log = logging.getLogger("ponte")

    from aiohttp import web

    from .ambient import Ambient
    from .assistant.calendar import Calendar
    from .config import load_config
    from .modes import load_mode
    from .server import build_app

    cfg = load_config()
    log.info("Ponte %s", __version__)
    calendar = Calendar(list(cfg.agenda_urls), cfg.timezone) if cfg.agenda_urls else None
    mode = load_mode(cfg, calendar)
    log.info("Modo: %s", mode.description)
    if cfg.secret:
        log.info("Acesso protegido por segredo na URL de OTA e por token no WebSocket.")
    else:
        log.warning(
            "PONTE_SEGREDO está vazio: qualquer aparelho que alcance esta porta pode usar a ponte. "
            "Use assim só na rede local."
        )
    if cfg.allowed_devices:
        log.info("Placas permitidas: %s", ", ".join(sorted(cfg.allowed_devices)))
    log.info("URL de OTA para configurar na placa: %s", cfg.ota_url)
    web.run_app(build_app(cfg, mode, Ambient(cfg, calendar)), host="0.0.0.0", port=cfg.port, print=None)


if __name__ == "__main__":
    main()
