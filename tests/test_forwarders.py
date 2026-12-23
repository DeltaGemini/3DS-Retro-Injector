"""The extra RetroArch consoles: the table, the build form, the Templates page and the vcinject wrapper."""

import os
import re
import shutil
import sys
from pathlib import Path

import pytest

from nsui import forwarders, vc

ROOT = Path(__file__).resolve().parent.parent
VCINJECT_OWN = {".gba", ".gb", ".gbc", ".nes", ".sfc", ".smc", ".md", ".gen", ".smd", ".agb", ".bin", ".zip"}


def post(client, name, rom=b"made-up rom" * 100, **data):
    return client.post("/build", files={"rom": (name, rom, "application/octet-stream")}, data=data)


# --- the table ---------------------------------------------------------------------


def test_console_table_is_consistent():
    exts = [e for c in forwarders.CONSOLES.values() for e in c.extensions]
    assert len(exts) == len(set(exts)), "an extension belongs to two consoles"
    assert not set(exts) & VCINJECT_OWN, "an extension vcinject already uses"
    for key, c in forwarders.CONSOLES.items():
        assert key == c.key and re.fullmatch(r"[a-z0-9]+", key) and key not in ("gba", "snes", "nes", "gen")
        assert all(e.startswith(".") and e == e.lower() for e in c.extensions)
        assert len(f"{c.product_prefix}-FFFF") <= 16  # NCCH product code limit
        assert c.core_hints and c.cores and c.database
    kinds = forwarders.forwarder_kinds()
    assert kinds["ws"] == "WonderSwan / WonderSwan Color (RetroArch)"
    assert {c.forwarder for c in forwarders.CONSOLES.values()} == set(kinds)


def test_vc_knows_every_console():
    for ext, key in forwarders.by_suffix().items():
        assert vc.SYSTEM_BY_SUFFIX[ext] == key and key in vc.SYSTEM_NAMES
    assert vc.SYSTEM_BY_SUFFIX[".sfc"] == "snes"  # vcinject's own are unchanged


def test_vcinject_runs_through_the_wrapper_unless_a_path_is_set(monkeypatch):
    import dataclasses

    monkeypatch.setattr(vc, "settings", dataclasses.replace(vc.settings, vcinject=""))
    assert vc._command() == [sys.executable, "-m", "nsui.vcinject_ext"]
    monkeypatch.setattr(vc, "settings", dataclasses.replace(vc.settings, vcinject="/opt/vcinject"))
    assert vc._command() == ["/opt/vcinject"]


# --- the web app, with the fake vcinject ------------------------------------------------


def test_form_accepts_the_new_extensions(client):
    page = client.get("/").text
    assert ".gg" in page and ".pce" in page and ".lnx" in page and ".gba" in page


def test_game_gear_needs_its_template_then_builds(client, fake_vcinject):
    r = post(client, "Some Game.gg")
    assert r.status_code == 400 and "Game Gear needs an emulator template" in r.text
    (fake_vcinject / "gg").write_text("x")
    r = post(client, "Some Game.gg", title="Some Game")
    assert r.status_code == 200 and r.content.startswith(b"VCCIA ")
    assert b"game.gg" in r.content and b"-t Some Game" in r.content


def test_gba2cia_engine_refuses_new_consoles(client, fake_tool, fake_vcinject):
    r = post(client, "x.pce", engine="gba2cia")
    assert r.status_code == 400 and "only builds GBA" in r.text


def test_unknown_extension_lists_the_new_ones(client):
    r = post(client, "x.xyz")
    assert r.status_code == 400 and ".gg" in r.text and ".wsc" in r.text


def test_templates_page_lists_retroarch_consoles(client, fake_vcinject):
    page = client.get("/templates").text
    assert "RetroArch consoles" in page and "Beetle PCE Fast" in page and "lynxboot.img" in page
    assert '<option value="gg">Game Gear</option>' in page


def test_adding_a_forwarder_for_a_chosen_console(client, fake_vcinject):
    files = [("files", ("my gg inject.cia", b"x" * 100, "application/octet-stream"))]
    r = client.post("/templates", data={"kind": "forwarder", "system": "wsc"}, files=files)
    assert r.status_code == 200 and "ws template installed" in r.text
    assert "--forwarder-kind ws" in (fake_vcinject / "ws").read_text()
    r = client.post("/templates", data={"kind": "forwarder", "system": "gg"}, files=files)
    assert r.status_code == 200 and vc.readiness()["gg"]["emulator"]


# --- the wrapper, with the real vcinject library (installed from the pinned commit) ---------


@pytest.fixture
def vcinject_lib(tmp_path, monkeypatch):
    pytest.importorskip("vcinject")
    from nsui import vcinject_ext

    monkeypatch.setenv("VCINJECT_DATA_DIR", str(tmp_path / "vcdata"))
    vcinject_ext.register()
    return vcinject_ext


def donor(tmp_path, ext=".gg", core="Genesis Plus GX", name="donor.cxi", **kw):
    from make_test_forwarder import forwarder_cxi

    path = tmp_path / name
    path.write_bytes(forwarder_cxi(ext, core, **kw))
    return path


def test_register_adds_consoles_to_vcinject(vcinject_lib):
    from vcinject import builder, systems

    vcinject_lib.register()  # twice is fine
    assert systems.SYSTEMS["pce"].forwarder == "pce" and systems.SYSTEMS["wsc"].forwarder == "ws"
    assert systems.SYSTEMS["snes"].forwarder == "snes"
    assert systems.for_rom(Path("Game.WSC")).key == "wsc"
    assert builder.default_product_code(None, systems.SYSTEMS["gg"], 0x0004000000123400) == "GG-P-1234"


def test_wrapper_installs_a_template_for_the_chosen_console(vcinject_lib, tmp_path, capsys):
    from vcinject import forwarder

    path = donor(tmp_path)
    assert vcinject_lib.main(["setup", "--forwarder-donor", str(path), "--forwarder-kind", "sms"]) == 0
    out = capsys.readouterr().out
    assert "Master System / Mark III (RetroArch) template installed" in out
    assert "dspfirm.cdc" in out and "no Genesis Plus GX" not in out
    template = forwarder.ForwarderTemplate.load("sms")
    assert template.kind == "sms" and "/rom.gg" not in template.files  # the donor's game is dropped

    exheader, image, internal = template.build(b"NEW GAME", ".sms", 0x00040000F0123400, "My Game")
    from vcinject import romfs

    files = romfs.read(image)
    assert files["/rom.sms"] == b"NEW GAME" and files["/rom_path.txt"] == b"romfs:/rom.sms"
    assert internal.endswith("_my_game") and internal.encode() in files["/retroarch.cfg"]
    assert b"donor" not in files["/retroarch.cfg"]
    assert exheader[0x200:0x208] == (0x00040000F0123400).to_bytes(8, "little")


def test_wrapper_detects_the_console_from_the_rom_name(vcinject_lib, tmp_path, capsys):
    path = donor(tmp_path, ext=".pce", core="Beetle PCE Fast")
    assert vcinject_lib.main(["setup", "--forwarder-donor", str(path)]) == 0
    assert "PC Engine / TurboGrafx-16 (RetroArch) template installed" in capsys.readouterr().out
    assert vcinject_lib.main(["info"]) in (0, 1)  # 1 when makerom is missing
    assert re.search(r"^pce\s+.*installed$", capsys.readouterr().out, re.M)


def test_wrapper_warns_about_core_and_bios(vcinject_lib, tmp_path, capsys):
    path = donor(tmp_path, ext=".nes", core="FCEUmm", system_dir="sdmc:/ra/bios")
    assert vcinject_lib.main(["setup", "--forwarder-donor", str(path), "--forwarder-kind", "lynx"]) == 0
    out = capsys.readouterr().out
    assert "no Handy core name found" in out
    assert "lynxboot.img" in out and "sdmc:/ra/bios" in out


def test_wrapper_refuses_bad_arguments(vcinject_lib, tmp_path, capsys):
    path = donor(tmp_path)
    assert vcinject_lib.main(["setup", "--forwarder-donor", str(path), "--forwarder-kind", "nope"]) == 1
    assert "Unknown forwarder console" in capsys.readouterr().err
    assert vcinject_lib.main(["setup", "--forwarder-kind", "gg"]) == 2
    bad = tmp_path / "bad.cxi"
    bad.write_bytes(b"not a title" * 100)
    assert vcinject_lib.main(["setup", "--forwarder-donor", str(bad), "--forwarder-kind", "gg"]) == 1


def test_wrapper_builds_a_whole_cia(vcinject_lib, tmp_path, capsys):
    if not (shutil.which("makerom") or os.environ.get("VCINJECT_BIN_DIR")):
        pytest.skip("makerom and bannertool are not installed")
    from vcinject import ncch, romfs

    assert (
        vcinject_lib.main(["setup", "--forwarder-donor", str(donor(tmp_path)), "--forwarder-kind", "gg"]) == 0
    )
    rom = tmp_path / "Test Game.gg"
    rom.write_bytes(b"\0" * 32768)
    out = tmp_path / "out.cia"
    args = ["build", str(rom), "-o", str(out), "-t", "Test Game", "--offline", "--save-type", "auto"]
    assert vcinject_lib.main(args) == 0, capsys.readouterr()
    files = romfs.read(ncch.parse_ncch(ncch.first_cia_content(out.read_bytes())).romfs)
    assert files["/rom.gg"] == b"\0" * 32768


def test_dev_requirements_pin_the_dockerfile_vcinject():
    docker = re.search(r"VCINJECT_REF=([0-9a-f]{40})", (ROOT / "Dockerfile").read_text()).group(1)
    dev = re.search(r"vcinject.*@([0-9a-f]{40})", (ROOT / "requirements-dev.txt").read_text()).group(1)
    assert dev == docker
