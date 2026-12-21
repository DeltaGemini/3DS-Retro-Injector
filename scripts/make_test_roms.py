"""Make tiny, made-up test ROMs (headers only, no game data) for tests and CI.

Usage: python scripts/make_test_roms.py OUTDIR   -> OUTDIR/test.gba, test.gb, test.gbc
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from nsui.goomba import NINTENDO_LOGO as LOGO  # noqa: E402


def synthetic_rom(size: int = 0x40000) -> bytes:
    """A made-up, headers-only GBA ROM. No game data."""
    rom = bytearray(size)
    rom[0xA0:0xAC] = b"TESTROM\0\0\0\0\0"
    rom[0xAC:0xB0] = b"ATSE"
    rom[0xB0:0xB2] = b"01"
    rom[0xB2] = 0x96
    rom[0xBD] = (-(sum(rom[0xA0:0xBD]) + 0x19)) & 0xFF
    return bytes(rom)


def synthetic_gb(size: int = 0x8000, color: bool = False, title: bytes = b"TESTGAME") -> bytes:
    """A made-up, headers-only Game Boy ROM. No game data."""
    rom = bytearray(size)
    rom[0x104:0x134] = LOGO
    rom[0x134 : 0x134 + len(title)] = title
    rom[0x143] = 0x80 if color else 0
    check = 0
    for b in rom[0x134:0x14D]:
        check = (check - b - 1) & 0xFF
    rom[0x14D] = check
    return bytes(rom)


if __name__ == "__main__":
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    (out / "test.gba").write_bytes(synthetic_rom())
    (out / "test.gb").write_bytes(synthetic_gb())
    (out / "test.gbc").write_bytes(synthetic_gb(color=True))
