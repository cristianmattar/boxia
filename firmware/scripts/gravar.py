"""Grava o firmware Boxia na placa pelo USB, com backup e conferências antes de escrever.

O que o script faz, nesta ordem:
1. Confere que a placa é uma ESP32-S3 com 16 MB de flash e a tabela de partições esperada.
2. Faz um backup completo da flash (se você não indicar um com --backup).
3. Descobre qual partição de aplicativo está ativa (ota_0 ou ota_1).
4. Pede confirmação e grava só o aplicativo e os recursos (fontes, rostos e ícones).

O que NÃO é alterado: Wi-Fi, URL de OTA e demais ajustes (partição nvs), bootloader e tabela de
partições. Para voltar ao estado anterior: python3 scripts/gravar.py --restaurar <backup.bin>

Uso:
    python3 scripts/gravar.py [--porta /dev/ttyACM0] [--backup arquivo.bin] [--sim]
    python3 scripts/gravar.py --restaurar arquivo.bin
"""

from __future__ import annotations

import argparse
import binascii
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "dist" / "boxia-app.bin"
ASSETS = ROOT / "dist" / "boxia-assets.bin"
BACKUPS = ROOT / "backups"

FLASH_SIZE = 16 * 1024 * 1024
PARTITION_TABLE = 0x8000
# Partições que o firmware Boxia espera (as mesmas do XiaoZhi oficial de 16 MB).
EXPECTED = {
    "otadata": (0x00D000, 0x2000),
    "ota_0": (0x020000, 0x3F0000),
    "ota_1": (0x410000, 0x3F0000),
    "assets": (0x800000, 0x800000),
}


def esptool(port: str, *args: str, baud: int = 921600) -> str:
    """Roda o esptool e devolve a saída. Para com uma mensagem clara se ele falhar."""
    exe = shutil.which("esptool") or shutil.which("esptool.py")
    command = [exe] if exe else [sys.executable, "-m", "esptool"]
    result = subprocess.run(
        [*command, "--port", port, "--baud", str(baud), *args], capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        tail = "\n".join((result.stdout + result.stderr).strip().splitlines()[-6:])
        sys.exit(f"O esptool falhou em '{args[0]}'. Confira o cabo USB e a porta {port}.\n{tail}")
    return result.stdout


def read_flash(port: str, offset: int, size: int) -> bytes:
    with tempfile.NamedTemporaryFile(suffix=".bin") as tmp:
        esptool(port, "read_flash", hex(offset), hex(size), tmp.name)
        return Path(tmp.name).read_bytes()


def parse_partitions(table: bytes) -> dict[str, tuple[int, int]]:
    partitions: dict[str, tuple[int, int]] = {}
    for i in range(0, len(table), 32):
        entry = table[i : i + 32]
        if len(entry) < 32 or entry[:2] != b"\xaa\x50":
            break
        offset, size = struct.unpack("<II", entry[4:12])
        partitions[entry[12:28].rstrip(b"\0").decode(errors="replace")] = (offset, size)
    return partitions


def active_slot(otadata: bytes) -> int:
    """Slot de aplicativo ativo (0 ou 1), pela maior sequência válida da otadata."""
    best = 0
    for base in (0, 0x1000):
        seq = struct.unpack("<I", otadata[base : base + 4])[0]
        crc = struct.unpack("<I", otadata[base + 28 : base + 32])[0]
        valid = seq != 0xFFFFFFFF and crc == binascii.crc32(struct.pack("<I", seq), 0xFFFFFFFF) & 0xFFFFFFFF
        if valid and seq > best:
            best = seq
    return (best - 1) % 2 if best else 0


def check_board(port: str) -> str:
    info = esptool(port, "flash_id", baud=115200)
    if "ESP32-S3" not in info or "16MB" not in info:
        sys.exit("Esta placa não é uma ESP32-S3 com 16 MB de flash. Nada foi gravado.")
    mac = next((line.split()[-1] for line in info.splitlines() if line.strip().startswith("MAC:")), "placa")
    partitions = parse_partitions(read_flash(port, PARTITION_TABLE, 0xC00))
    for name, expected in EXPECTED.items():
        if partitions.get(name) != expected:
            sys.exit(
                f"A partição '{name}' da placa não é a esperada ({partitions.get(name)} em vez de {expected}). "
                "O firmware Boxia foi feito para a tabela de 16 MB do XiaoZhi. Nada foi gravado."
            )
    return mac.replace(":", "")


def backup(port: str, mac: str) -> Path:
    BACKUPS.mkdir(exist_ok=True)
    path = BACKUPS / f"backup-{mac}-{time.strftime('%Y%m%d-%H%M%S')}.bin"
    print(f"Fazendo o backup completo da flash (cerca de 1 minuto): {path}")
    esptool(port, "read_flash", "0", hex(FLASH_SIZE), str(path))
    path.chmod(0o600)  # o backup contém a senha do Wi-Fi
    return path


def confirm(question: str, auto: bool) -> None:
    if auto:
        return
    if input(f"{question} Digite GRAVAR para continuar: ").strip() != "GRAVAR":
        sys.exit("Cancelado. Nada foi gravado.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Grava o firmware Boxia na placa.")
    parser.add_argument("--porta", default="/dev/ttyACM0")
    parser.add_argument("--backup", type=Path, help="backup completo já existente (pula a etapa de backup)")
    parser.add_argument("--restaurar", type=Path, help="regrava a flash inteira a partir de um backup")
    parser.add_argument("--sim", action="store_true", help="não pede confirmação")
    args = parser.parse_args()

    if args.restaurar:
        if not args.restaurar.is_file() or args.restaurar.stat().st_size != FLASH_SIZE:
            sys.exit("O backup precisa ser um arquivo de 16 MB lido desta placa.")
        confirm(f"A flash inteira será regravada com {args.restaurar.name}.", args.sim)
        esptool(args.porta, "write_flash", "0x0", str(args.restaurar))
        print("Backup restaurado. A placa reiniciou no estado anterior.")
        return

    for required in (APP, ASSETS):
        if not required.is_file():
            sys.exit(f"Não encontrei {required.relative_to(ROOT)}. Rode ./build.sh antes.")
    if args.backup and (not args.backup.is_file() or args.backup.stat().st_size != FLASH_SIZE):
        sys.exit("O arquivo de --backup precisa ser um backup completo de 16 MB.")

    mac = check_board(args.porta)
    saved = args.backup or backup(args.porta, mac)
    slot = active_slot(read_flash(args.porta, *EXPECTED["otadata"]))
    app_offset, app_size = EXPECTED[f"ota_{slot}"]
    if APP.stat().st_size > app_size or ASSETS.stat().st_size > EXPECTED["assets"][1]:
        sys.exit("O firmware compilado não cabe nas partições da placa. Nada foi gravado.")

    print(f"Placa {mac}: aplicativo ativo em ota_{slot}. Backup: {saved}")
    confirm("O aplicativo e os recursos da placa serão substituídos pelo firmware Boxia.", args.sim)
    esptool(
        args.porta, "write_flash",
        hex(app_offset), str(APP),
        hex(EXPECTED["assets"][0]), str(ASSETS),
    )  # fmt: skip
    print("Firmware Boxia gravado. A placa reiniciou; Wi-Fi e URL de OTA foram preservados.")
    print(f"Para desfazer: python3 scripts/gravar.py --restaurar {saved}")


if __name__ == "__main__":
    main()
