"""Settings for Nintendo's Game Boy and NES emulators: config.ini editing, parsing and wiring."""

from __future__ import annotations

import json

import pytest

from nsui import runner, vc, vc_config, vcinject_ext

LINES = [
    b";DMG\x8e\xc0\x8b\x40 palette",
    b"[DMG_COLOR]",
    b"Color0 = c23,31,4\t;R,G,B (0~31)",
    b"Color1 = c19,29,5",
    b"Color2 = c11,17,8",
    b"Color3 = c9,9,9",
    b"ColorLCD = c20,27,7\t;LCD",
    b"",
    b"[DMG_COLOR_GRAY]",
    b"Color0 = c25,25,21",
    b"Color1 = c20,20,17",
    b"Color2 = c13,13,10",
    b"Color3 = c5,5,3",
    b"ColorLCD = c25,25,21",
    b"",
    b"[Mask]",
    b"DarkEnable0 = 1",
    b"MotionBEnable0 = 0",
    b"Dark0 = 7\t\t;0~10",
    b"MotionBlur0 = 31\t;0~31",
    b"DarkEnable1 = 1",
    b"",
    b"[NES]",
    b"ClipUp = 1\t\t;pixel unit",
    b"ClipDown = 1",
    b"ClipLeft = 0",
    b"ClipRight = 0",
]
INI = b"".join(line + b"\r\n" for line in LINES)


def test_only_values_change():
    out = vc_config.apply(INI, {("Mask", "Dark0"): "10", ("NES", "ClipUp"): "8"})
    assert out == INI.replace(b"Dark0 = 7\t", b"Dark0 = 10\t").replace(b"ClipUp = 1\t", b"ClipUp = 8\t")


def test_same_key_in_two_sections():
    out = vc_config.apply(INI, {("DMG_COLOR_GRAY", "Color0"): "c1,2,3"})
    assert b"Color0 = c23,31,4\t;R,G,B" in out and b"Color0 = c1,2,3\r\n" in out


def test_suffix_keys_are_not_confused():
    out = vc_config.apply(INI, {("Mask", "DarkEnable0"): "0"})
    assert b"DarkEnable0 = 0\r\n" in out and b"DarkEnable1 = 1\r\n" in out


def test_missing_key_and_section_are_added():
    out = vc_config.apply(INI, {("NES", "Volume"): "3", ("Sound", "Volume"): "100"})
    assert b"ClipRight = 0\r\nVolume = 3\r\n" in out
    assert out.endswith(b"\r\n[Sound]\r\nVolume = 100\r\n")


def test_settings_changes_and_idempotence():
    s = vc_config.Settings(vc_config.PALETTES["grey"], "strong", "off", (8, 8, 0, 0))
    changes = s.changes()
    assert (
        changes[("DMG_COLOR", "Color0")] == "c31,31,31" and changes[("DMG_COLOR_GRAY", "Color3")] == "c0,0,0"
    )
    assert changes[("Mask", "MotionBlur0")] == "12" and changes[("Mask", "DarkEnable0")] == "0"
    out = vc_config.apply(INI, changes)
    assert vc_config.apply(out, changes) == out
    assert vc_config.Settings().is_empty() and not vc_config.Settings().changes()


def test_parse_palette():
    assert vc_config.parse_palette("keep") is None
    assert vc_config.parse_palette("pea") == vc_config.PALETTES["pea"]
    custom = vc_config.parse_palette("custom", "#E0F8D0, #88c070 #346856;#081820")
    assert custom == ("#e0f8d0", "#88c070", "#346856", "#081820", "#e0f8d0")
    for bad in ("#fff #000", "#e0f8d0 #88c070 #346856 nope"):
        with pytest.raises(vc_config.VcConfigError):
            vc_config.parse_palette("custom", bad)
    with pytest.raises(vc_config.VcConfigError):
        vc_config.parse_palette("rainbow")


def test_parse_clip():
    assert vc_config.parse_clip("") is None
    assert vc_config.parse_clip("8") == (8, 8, 8, 8)
    assert vc_config.parse_clip("8, 8 0,0") == (8, 8, 0, 0)
    for bad in ("17", "1,2,3", "a"):
        with pytest.raises(vc_config.VcConfigError):
            vc_config.parse_clip(bad)


def test_runner_options():
    opts = runner.Options(
        vc_palette="custom",
        vc_palette_custom="#ffffff #aaaaaa #555555 #000000",
        vc_blur="light",
        nes_clip="4",
    )
    opts.validate()
    assert opts.vc_settings().changes()[("NES", "ClipLeft")] == "4"
    for bad in (
        runner.Options(vc_blur="huge"),
        runner.Options(vc_palette="custom"),
        runner.Options(nes_clip="99"),
    ):
        with pytest.raises(runner.BuildError):
            bad.validate()


def test_vc_build_passes_config_for_nintendo_consoles(monkeypatch):
    calls = []

    class Done:
        returncode, stdout, stderr = 1, "", "no"

    monkeypatch.setattr(vc, "_run", lambda args, timeout: calls.append(args) or Done())
    opts = vc.VcOptions(title="T", vc_config={"Mask/Dark0": "10"})
    for system in ("nes", "gba"):
        with pytest.raises(runner.BuildError):
            vc.build(system, b"x", ".nes", opts, None, None)
    i = calls[0].index("--vc-config")
    assert json.loads(calls[0][i + 1]) == {"Mask/Dark0": "10"}
    assert "--vc-config" not in calls[1]


def test_wrapper_applies_config_to_templates(monkeypatch):
    pytest.importorskip("vcinject")
    from vcinject import cli

    from nsui import nesvc

    monkeypatch.setattr(cli, "main", lambda argv: 0)
    monkeypatch.setattr(vcinject_ext, "VC_CONFIG", {})
    assert vcinject_ext.main(["build", "g.nes", "--vc-config", json.dumps({"Mask/Dark0": "10"})]) == 0
    assert vcinject_ext.VC_CONFIG == {("Mask", "Dark0"): "10"}
    template = nesvc.NesVcTemplate(bytes(0x800), b"code", b"", {"/config.ini": INI}, "/rom/NESXX0A.000")
    romfs = pytest.importorskip("vcinject.romfs")
    game = nesvc.ines_to_tnes(b"NES\x1a\x02\x01\x01\x00" + bytes(8) + bytes(0x8000 + 0x2000))
    monkeypatch.setattr("vcinject.ncch.patch_exheader", lambda exh, *a, **k: exh)
    _exh, image = template.build(game, 0x000400000F000000, "T")
    assert b"Dark0 = 10\t" in romfs.read(image)["/config.ini"]
    assert template.files["/config.ini"] == INI  # the stored template is untouched
    assert vcinject_ext.main(["build", "g.nes", "--vc-config", "{not json"]) == 2
