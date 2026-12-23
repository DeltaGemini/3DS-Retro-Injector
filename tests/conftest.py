import dataclasses
import pathlib
import shutil
import stat
import sys

import pytest
from fastapi.testclient import TestClient

from nsui import runner, vc
from nsui.web import app


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def fake_tool(tmp_path, monkeypatch):
    """A stand-in for gba2cia that writes a small output file, or fails on request."""
    script = tmp_path / "gba2cia.py"  # run with this Python (nsui.proc.command): works on Windows too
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


@pytest.fixture(autouse=True)
def isolate_vcinject(tmp_path, monkeypatch):
    """No test reaches a real vcinject or the real templates folder unless it asks to."""
    monkeypatch.setattr(
        vc,
        "settings",
        dataclasses.replace(
            vc.settings, vcinject="/nonexistent/vcinject", vc_data_dir=str(tmp_path / "vcdata")
        ),
    )


FAKE_VCINJECT = """#!{python}
import os, pathlib, sys
a = sys.argv[1:]
data = pathlib.Path(os.environ["VCINJECT_DATA_DIR"])
cmd = a[0]
if cmd == "info":
    look = "gba, gbc" if (data / "look").exists() else "none (optional: vcinject setup --banner-donor)"
    snes = "ready" if (data / "snes").exists() else "Super Nintendo (snes9x): not set up (vcinject setup)"
    print("makerom      /usr/bin/makerom")
    print("VC look      " + look)
    print("snes         " + snes)
    gbc = "ready" if (data / "gbc").exists() else "Game Boy / Color: not set up (vcinject setup)"
    print("gbc          " + gbc)
    print("nes          NES: not set up (vcinject setup --forwarder-donor <inject.cia>)")
    gg = "installed" if (data / "gg").exists() else "not set up (vcinject setup)"
    print("gg           Game Gear (RetroArch): " + gg)
elif cmd == "setup":
    data.mkdir(parents=True, exist_ok=True)
    if "--banner-donor" in a:
        (data / "look").write_text(" ".join(a))
        print("Banner look installed")
    elif "--forwarder-kind" in a:
        kind = a[a.index("--forwarder-kind") + 1]
        (data / kind).write_text(" ".join(a))
        print(kind + " template installed")
    elif "--forwarder-donor" in a:
        (data / "snes").write_text("x")
        print("Forwarder installed")
    elif "--derive-looks" in a:
        (data / "look").write_text("derived")
        print("Derived")
    else:
        (data / "templates" / "gba").mkdir(parents=True, exist_ok=True)
        (data / "templates" / "gba" / "exheader.bin").write_text("t")
        print("Installed GBA template")
elif cmd == "build":
    rom = pathlib.Path(a[1])
    if rom.suffix == ".nes":
        print("error: No NES template set up. Add one with vcinject setup", file=sys.stderr)
        sys.exit(2)
    if rom.suffix == ".gg" and not (data / "gg").exists():
        print("error: No Game Gear (RetroArch) template set up. Add one", file=sys.stderr)
        sys.exit(2)
    if b"FAIL" in rom.read_bytes()[:300]:
        print("error: bad ROM", file=sys.stderr)
        sys.exit(2)
    pathlib.Path(a[a.index("-o") + 1]).write_bytes(b"VCCIA " + " ".join(a[1:]).encode())
"""


@pytest.fixture
def fake_vcinject(tmp_path, monkeypatch):
    script = tmp_path / "vcinject.py"
    script.write_text(FAKE_VCINJECT.format(python=sys.executable))
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setattr(vc, "settings", dataclasses.replace(vc.settings, vcinject=str(script)))
    data = pathlib.Path(vc.settings.vc_data_dir)
    data.mkdir(parents=True, exist_ok=True)
    return data


@pytest.fixture
def real_vcinject(tmp_path, monkeypatch):
    path = shutil.which("vcinject")
    if not path or not shutil.which("makerom"):
        # vcinject finds makerom/bannertool through VCINJECT_BIN_DIR or PATH
        import os

        if not (path and os.environ.get("VCINJECT_BIN_DIR")):
            pytest.skip("vcinject and its tools are not installed")
    monkeypatch.setattr(vc, "settings", dataclasses.replace(vc.settings, vcinject=path))


@pytest.fixture(autouse=True)
def setup_finished(tmp_path, monkeypatch):
    """Setup counts as done, so the Build page sends no test to /setup (test_first_run undoes it)."""
    from nsui import first_run

    data = tmp_path / "setup-data"
    monkeypatch.setattr(first_run, "settings", dataclasses.replace(first_run.settings, data_dir=str(data)))
    first_run.mark_finished("finished")
    return data
