import dataclasses
import shutil
import stat
import sys

import pytest
from fastapi.testclient import TestClient

from nsui import runner
from nsui.web import app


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
        "size = len(open(a[2], 'rb').read())\n"
        "open(a[a.index('-o') + 1], 'wb').write(b'CIA:' + ' '.join(a[1:]).encode() + b' INPUT=%d' % size)\n"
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


FAKE_GOOMBA = b"GOOMBA" * 100


@pytest.fixture
def fake_goomba(tmp_path, monkeypatch):
    path = tmp_path / "goomba.gba"
    path.write_bytes(FAKE_GOOMBA)
    monkeypatch.setattr(runner, "settings", dataclasses.replace(runner.settings, goomba_path=str(path)))
    from nsui import goomba

    monkeypatch.setattr(goomba, "settings", runner.settings)
    return path
