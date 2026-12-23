"""What running outside Docker needs: data folder defaults, install-aware advice, tool commands,
the QR address for a browser on the same machine, and the frozen exe's vcinject entry."""

import subprocess
import sys

import pytest

from nsui import __main__ as entry
from nsui import builds, config, proc, vc


def test_data_folder_defaults(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    assert config.default_data_dir() == str(tmp_path / "3ds-retro-injector")
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert config.default_data_dir() == str(tmp_path / "3DS Retro Injector")


def test_install_kind(monkeypatch):
    monkeypatch.setenv("RETRO_INSTALL_KIND", "aur")
    assert config.install_kind() == "aur"
    monkeypatch.setenv("RETRO_INSTALL_KIND", "nonsense")
    assert config.install_kind() in ("docker", "source")


def test_missing_tool_wording():
    assert config.tool_missing("gba2cia", "docker").endswith("in this container.")
    assert "container" not in config.tool_missing("gba2cia", "windows")
    assert "RETRO_" in config.tool_missing("gba2cia", "source")


def test_tool_commands():
    assert proc.command("gba2cia") == ["gba2cia"]
    assert proc.command("/x/fake.py") == [sys.executable, "/x/fake.py"]


def test_run_reads_utf8_and_never_fails_on_bad_bytes():
    code = "import sys; sys.stdout.buffer.write('Pok\\u00e9mon '.encode() + bytes([255]))"
    done = proc.run([sys.executable, "-c", code], 30)
    assert done.stdout.startswith("Pokémon ") and "\ufffd" in done.stdout
    with pytest.raises(subprocess.TimeoutExpired):
        proc.run([sys.executable, "-c", "import time; time.sleep(5)"], 0.2)


def test_replace(tmp_path):
    (tmp_path / "a").write_text("new")
    (tmp_path / "b").write_text("old")
    proc.replace(tmp_path / "a", tmp_path / "b")
    assert (tmp_path / "b").read_text() == "new" and not (tmp_path / "a").exists()


def test_qr_address_for_a_browser_on_this_machine(monkeypatch):
    monkeypatch.setattr(builds, "lan_address", lambda: "192.0.2.20")
    assert builds.url("http://127.0.0.1:8080/", "g.cia") == "http://192.0.2.20:8080/builds/g.cia"
    assert builds.url("http://localhost:8080/", "g.cia") == "http://192.0.2.20:8080/builds/g.cia"
    assert builds.url("http://192.0.2.5:8090/", "g.cia") == "http://192.0.2.5:8090/builds/g.cia"
    monkeypatch.setattr(builds, "lan_address", lambda: "")
    assert builds.url("http://127.0.0.1:8080/", "g.cia") == "http://127.0.0.1:8080/builds/g.cia"


def test_lan_address_is_never_loopback():
    assert not builds.lan_address().startswith("127.")


def test_frozen_exe_runs_the_wrapper_through_itself(monkeypatch):
    import dataclasses

    monkeypatch.setattr(vc, "settings", dataclasses.replace(vc.settings, vcinject=""))
    assert vc._command() == [sys.executable, "-m", "nsui.vcinject_ext"]
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert vc._command() == [sys.executable, "--vcinject-ext"]


def test_entry_dispatches_to_the_wrapper(monkeypatch):
    from nsui import vcinject_ext

    seen = {}
    monkeypatch.setattr(vcinject_ext, "main", lambda argv: seen.setdefault("argv", argv) and 7)
    assert entry.main(["--vcinject-ext", "info"]) == 7 and seen["argv"] == ["info"]


def test_wrapper_refuses_a_missing_look(capsys, tmp_path):
    pytest.importorskip("vcinject")
    from nsui import vcinject_ext

    assert vcinject_ext.main(["build", "x.sfc", "--look", f"snes:{tmp_path / 'gone.bin'}"]) == 2
    assert "--look" in capsys.readouterr().err


def test_vcinject_info_is_cached_for_pages_but_fresh_for_builds(fake_vcinject, monkeypatch):
    vc.forget_info()
    calls = []
    real = vc._info
    monkeypatch.setattr(vc, "_info", lambda: calls.append(1) or real())
    first = vc.info()
    assert vc.info() == first and len(calls) == 1  # a page load later: no new process
    (fake_vcinject / "look").write_text("x")
    assert vc.has_look() and len(calls) == 2  # a build always asks afresh
    vc._run(["setup"], 30)  # anything else the app runs clears it
    vc.info()
    assert len(calls) == 3
