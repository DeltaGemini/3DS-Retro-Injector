"""NES on Nintendo's own Virtual Console emulator: the TNES conversion, the template and the wiring."""

from __future__ import annotations

import dataclasses

import pytest

from nsui import nesvc, runner, vc, vcinject_ext
from tests import cia_factory


def ines(mapper=0, prg_16k=2, chr_8k=1, *, vertical=False, battery=False, trainer=False, four=False):
    f6 = (mapper & 0x0F) << 4 | (1 if vertical else 0) | (2 if battery else 0) | (4 if trainer else 0)
    f6 |= 8 if four else 0
    head = b"NES\x1a" + bytes([prg_16k, chr_8k, f6, mapper & 0xF0]) + bytes(8)
    prg = bytes(range(256)) * (prg_16k * 0x40)
    return head + (b"\x77" * 512 if trainer else b"") + prg + b"\xcc" * (chr_8k * 0x2000)


def test_nrom_vertical():
    rom = ines(vertical=True)
    t = nesvc.ines_to_tnes(rom)
    assert t[:16] == b"TNES" + bytes([0, 4, 1, 0, 2, 0]) + bytes(6)
    assert t[16:] == rom[16:]


def test_horizontal_and_chr_ram():
    t = nesvc.ines_to_tnes(ines(mapper=2, prg_16k=8, chr_8k=0))
    assert t[4:10] == bytes([6, 16, 0, 0, 1, 0])  # UxROM is TNES 6, horizontal
    assert len(t) == 16 + 8 * 0x4000


def test_mmc1_battery_has_wram_and_mapper_mirroring():
    t = nesvc.ines_to_tnes(ines(mapper=1, prg_16k=8, chr_8k=0, battery=True))
    assert t[4:10] == bytes([1, 16, 0, 1, 0, 1])


@pytest.mark.parametrize(("ines_m", "tnes_m"), sorted(nesvc.TNES_MAPPER.items()))
def test_every_mapper(ines_m, tnes_m):
    assert nesvc.ines_to_tnes(ines(mapper=ines_m))[4] == tnes_m


def test_trainer_is_dropped():
    rom = ines(trainer=True)
    assert nesvc.ines_to_tnes(rom)[16:] == rom[16 + 512 :]


def test_tnes_unchanged():
    t = nesvc.ines_to_tnes(ines())
    assert nesvc.ines_to_tnes(t) is t


@pytest.mark.parametrize(
    ("rom", "words"),
    [
        (ines(mapper=69), "no mapper 69"),
        (ines(four=True), "four-screen"),
        (ines()[:-100], "shorter"),
        (b"\0" * 64, "not an iNES"),
    ],
)
def test_refused(rom, words):
    with pytest.raises(nesvc.NesVcError, match=words):
        nesvc.ines_to_tnes(rom)


def test_nes2_mapper_high_bits():
    rom = bytearray(ines(mapper=86 & 0x0F))
    rom[6] = (rom[6] & 0x0F) | (86 & 0x0F) << 4
    rom[7] = (86 & 0xF0) | 0x08  # NES 2.0
    assert nesvc.ines_to_tnes(bytes(rom))[4] == 31


def test_recognises_a_nes_vc_title():
    game = nesvc.ines_to_tnes(ines())
    assert nesvc.is_nes_vc_title({"/config.ini": b";", "/rom/NESXX0A.000": game})
    assert not nesvc.is_nes_vc_title({"/config.ini": b";", "/rom/DMGXX.000": b"\xc3" * 64})  # Game Boy
    assert not nesvc.is_nes_vc_title({"/rom/NESXX0A.000": game})


def _donor_cia(tmp_path):
    romfs = pytest.importorskip("vcinject.romfs")
    files = {
        "/config.ini": b";emulator settings",
        "/layout.arc": b"darc",
        "/rom/NESXX0A.000": nesvc.ines_to_tnes(ines()),
        "/NESXX0A.000.patch": b"[fix for that game]",
    }
    ncch = cia_factory.ncch(b"CBMD" + bytes(0x84), romfs=romfs.build(files), code=b"\xab" * 0x400)
    path = tmp_path / "donor.cia"
    path.write_bytes(cia_factory.cia([ncch]))
    return path


def test_template_from_title_and_build(tmp_path, monkeypatch):
    monkeypatch.setenv("VCINJECT_DATA_DIR", str(tmp_path / "data"))
    romfs = pytest.importorskip("vcinject.romfs")
    template = nesvc.install_from(_donor_cia(tmp_path))
    assert template.rom_name == "/rom/NESXX0A.000"
    assert set(template.files) == {"/config.ini", "/layout.arc"}  # the old game and its patch are gone
    assert nesvc.is_installed()
    loaded = nesvc.NesVcTemplate.load()
    assert loaded.code == b"\xab" * 0x400
    new_game = ines(mapper=1, prg_16k=8, chr_8k=0, battery=True)
    _exheader, image = loaded.build(new_game, 0x000400000F123400, "TEST")
    out = romfs.read(image)
    assert out["/rom/NESXX0A.000"] == nesvc.ines_to_tnes(new_game)
    assert out["/NESXX0A.000.patch"] == nesvc.EMPTY_PATCH
    assert out["/config.ini"] == b";emulator settings"


def test_not_a_nes_title(tmp_path):
    romfs = pytest.importorskip("vcinject.romfs")
    ncch = cia_factory.ncch(b"CBMD" + bytes(0x84), romfs=romfs.build({"/x": b"y"}))
    path = tmp_path / "other.cia"
    path.write_bytes(cia_factory.cia([ncch]))
    with pytest.raises(nesvc.NesVcError, match="not an official NES"):
        nesvc.NesVcTemplate.from_title(path)


def test_setup_routes_nes_titles_to_nesvc(tmp_path, monkeypatch, capsys):
    pytest.importorskip("vcinject")
    monkeypatch.setenv("VCINJECT_DATA_DIR", str(tmp_path / "data"))
    donor = _donor_cia(tmp_path)
    assert vcinject_ext.main(["setup", "--gbvc-donor", str(donor)]) == 0
    assert "NES emulator installed" in capsys.readouterr().out
    assert nesvc.is_installed()


def test_nes_emulator_flag(monkeypatch):
    pytest.importorskip("vcinject")
    from vcinject import cli

    seen = {}
    monkeypatch.setattr(cli, "main", lambda argv: seen.setdefault("argv", argv) and 0)
    assert vcinject_ext.main(["build", "game.nes", "--nes-emulator", "inject"]) == 0
    assert seen["argv"] == ["build", "game.nes"]
    assert vcinject_ext.NES_EMULATOR == "inject"
    assert vcinject_ext.main(["build", "x.nes", "--nes-emulator", "bogus"]) == 2


def test_vc_build_passes_the_choice(monkeypatch):
    calls = []

    class Done:
        returncode, stdout, stderr = 1, "", "no"

    monkeypatch.setattr(vc, "_run", lambda args, timeout: calls.append(args) or Done())
    for choice in ("auto", "nintendo"):
        with pytest.raises(runner.BuildError):
            vc.build("nes", b"NES\x1a", ".nes", vc.VcOptions(title="T", nes_emulator=choice), None, None)
    assert "--nes-emulator" not in calls[0]
    i = calls[1].index("--nes-emulator")
    assert calls[1][i + 1] == "nintendo"


def test_readiness_counts_nes_vc(tmp_path, monkeypatch):
    monkeypatch.setattr(vc, "settings", dataclasses.replace(vc.settings, vc_data_dir=str(tmp_path)))
    assert not vc.readiness({})["nes"]["emulator"]
    (tmp_path / "templates" / "nesvc").mkdir(parents=True)
    (tmp_path / "templates" / "nesvc" / "meta.json").write_text("{}")
    assert vc.readiness({})["nes"]["emulator"]


def test_options_validate_nes_emulator():
    runner.Options(nes_emulator="nintendo").validate()
    with pytest.raises(runner.BuildError, match="NES emulator"):
        runner.Options(nes_emulator="snes9x").validate()
