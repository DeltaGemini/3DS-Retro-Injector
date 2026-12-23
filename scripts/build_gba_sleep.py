"""Assemble asm/gba_sleep.s into nsui/gba_sleep_code.py, so the Docker image needs no assembler.

Usage: python scripts/build_gba_sleep.py [--check]
Needs arm-none-eabi-as and arm-none-eabi-objcopy (binutils for bare-metal ARM).
--check: fail if the committed nsui/gba_sleep_code.py does not match the source.
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "asm" / "gba_sleep.s"
OUTPUT = ROOT / "nsui" / "gba_sleep_code.py"
# Symbols nsui/gba_sleep.py relies on, at the offsets it expects.
FIXED = {"game_entry": 0x00, "sleep_mask": 0x04, "wake_mask": 0x08, "reset_mask": 0x0C, "entry": 0x10}


def _run(*cmd: str) -> str:
    # Fixed tool names from PATH, arguments made here: nothing comes from a user.
    return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout  # noqa: S603


def assemble() -> tuple[bytes, dict[str, int]]:
    with tempfile.TemporaryDirectory() as tmp:
        obj, raw = Path(tmp) / "s.o", Path(tmp) / "s.bin"
        _run("arm-none-eabi-as", "-mcpu=arm7tdmi", "-o", str(obj), str(SOURCE))
        relocs = _run("arm-none-eabi-readelf", "-r", str(obj))
        # Only the R_ARM_V4BX marker on "bx" may remain: anything else would need a linker.
        bad = [line for line in relocs.splitlines() if "R_ARM_" in line and "R_ARM_V4BX" not in line]
        if bad:
            sys.exit(f"the routine must be position independent, found: {bad}")
        _run("arm-none-eabi-objcopy", "-O", "binary", "-j", ".text", str(obj), str(raw))
        names = _run("arm-none-eabi-nm", str(obj))
        symbols = {}
        for line in names.splitlines():
            value, kind, name = line.split()
            if kind == "t":
                symbols[name] = int(value, 16)
        return raw.read_bytes(), symbols


def render(code: bytes, symbols: dict[str, int]) -> str:
    for name, offset in FIXED.items():
        if symbols.get(name) != offset:
            sys.exit(f"{name} must be at +{offset:#x} in {SOURCE.name}")
    lines = [code[i : i + 16].hex() for i in range(0, len(code), 16)]  # short: not key-shaped
    body = "\n".join(f'    "{line}"' for line in lines)
    return (
        '"""Built from asm/gba_sleep.s by scripts/build_gba_sleep.py. Do not edit by hand."""\n\n'
        f"CODE = bytes.fromhex(\n{body}\n)\n"
        f"IRQ = {symbols['irq']:#x}  # the handler the entry stub puts at 3007FFCh\n"
    )


def main() -> None:
    text = render(*assemble())
    if "--check" in sys.argv:
        if OUTPUT.read_text() != text:
            sys.exit(f"{OUTPUT.relative_to(ROOT)} is out of date: run scripts/build_gba_sleep.py")
        print("up to date")
        return
    OUTPUT.write_text(text)
    print(f"wrote {OUTPUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
