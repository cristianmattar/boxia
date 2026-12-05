"""Baixa as vozes da ponte para a pasta vozes/, conferindo a integridade dos arquivos do Kokoro.

Uso:
    .venv/bin/python scripts/baixar_vozes.py [pasta] [--kokoro]

- Piper pt_BR-faber-medium (voz padrão, TTS=piper): sempre.
- Kokoro int8 (voz feminina pf_dora, TTS=kokoro): só com --kokoro. Modelo e pacote de vozes, com
  SHA-256 conferido.

Arquivos que já existem e estão íntegros não são baixados de novo.
"""

from __future__ import annotations

import hashlib
import subprocess
import sys
import urllib.request
from pathlib import Path

KOKORO_URL = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"
KOKORO_FILES = {
    "kokoro-v1.0.int8.onnx": "6e742170d309016e5891a994e1ce1559c702a2ccd0075e67ef7157974f6406cb",
    "voices-v1.0.bin": "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d",
}
PIPER_VOICE = "pt_BR-faber-medium"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def baixar_kokoro(pasta: Path) -> None:
    for name, expected in KOKORO_FILES.items():
        dest = pasta / name
        if dest.exists() and _sha256(dest) == expected:
            print(f"{name}: já existe.")
            continue
        print(f"{name}: baixando...")
        tmp = dest.with_suffix(dest.suffix + ".parcial")
        urllib.request.urlretrieve(f"{KOKORO_URL}/{name}", tmp)
        digest = _sha256(tmp)
        if digest != expected:
            tmp.unlink()
            raise SystemExit(
                f"O arquivo {name} baixado não confere (SHA-256 {digest}, esperado {expected}). "
                "Ele foi descartado. Tente de novo mais tarde."
            )
        tmp.replace(dest)


def baixar_piper(pasta: Path) -> None:
    if (pasta / f"{PIPER_VOICE}.onnx").exists():
        print(f"{PIPER_VOICE}: já existe.")
        return
    subprocess.run(
        [sys.executable, "-m", "piper.download_voices", PIPER_VOICE, "--download-dir", str(pasta)], check=True
    )


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    pasta = Path(args[0]) if args else Path(__file__).resolve().parent.parent / "vozes"
    pasta.mkdir(parents=True, exist_ok=True)
    baixar_piper(pasta)
    if "--kokoro" in sys.argv:
        baixar_kokoro(pasta)
    print(f"Vozes prontas em {pasta}.")


if __name__ == "__main__":
    main()
