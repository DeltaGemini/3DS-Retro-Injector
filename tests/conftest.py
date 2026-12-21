import dataclasses
import shutil
import stat
import sys

import pytest
from fastapi.testclient import TestClient

from nsui import runner
from nsui.web import app


def synthetic_rom(size: int = 0x40000) -> bytes:
    """A made-up, headers-only GBA ROM. No game data."""
    rom = bytearray(size)
    rom[0xA0:0xAC] = b"TESTROM\0\0\0\0\0"
    rom[0xAC:0xB0] = b"ATSE"
    rom[0xB0:0xB2] = b"01"
    rom[0xB2] = 0x96
    rom[0xBD] = (-(sum(rom[0xA0:0xBD]) + 0x19)) & 0xFF
    return bytes(rom)


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def fake_tool(tmp_path, monkeypatch):
    """A stand-in for gba2cia that writes a small output file, or fails on request."""
    script = tmp_path / "gba2cia"
    script.write_text(
        f"#!{sys.executable}\n"
        "import sys\n"
        "a = sys.argv\n"
        "if 'FAIL' in open(a[2], 'rb').read(300).decode('latin1'):\n"
        "    print('bad ROM', file=sys.stderr); sys.exit(2)\n"
        "open(a[a.index('-o') + 1], 'wb').write(b'CIA:' + ' '.join(a[1:]).encode())\n"
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setattr(runner, "settings", dataclasses.replace(runner.settings, gba2cia=str(script)))
    return script


@pytest.fixture
def real_tool(monkeypatch):
    path = shutil.which("gba2cia")
    if not path:
        pytest.skip("gba2cia is not installed")
    monkeypatch.setattr(runner, "settings", dataclasses.replace(runner.settings, gba2cia=path))
