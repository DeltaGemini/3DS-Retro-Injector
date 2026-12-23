"""Emulator-inject options: button layouts, settings, core options, pictures, and the wiring."""

from __future__ import annotations

import io
import json

import pytest
from PIL import Image

from nsui import forwarder_options as fo
from nsui import runner, vc, vcinject_ext

RETROARCH = (
    b'video_smooth = "true"\n'
    b'input_player1_b_btn = "0"\n'
    b'input_player1_a_btn = "8"\n'
    b'input_player1_y_btn = "nul"\n'
    b'core_options_path = "romfs:/retroarch-core-options.cfg"\n'
)
SNES9X = (
    b"#v1\nScreenStretch=0\nButtonMapA_0=128\nButtonMapB_0=32768\nButtonMapX_0=64\n"
    b"UseGlobalButtonMappings=0\n"
)


def png(size=(64, 48), colour=(200, 30, 30), fmt="PNG") -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, colour).save(out, fmt)
    return out.getvalue()


def retroarch_files():
    bottom = (
        Image.new("RGB", (320, 240), (1, 2, 3)).transpose(Image.Transpose.ROTATE_270).tobytes("raw", "BGR")
    )
    return {
        "/retroarch.cfg": RETROARCH,
        "/retroarch-core-options.cfg": b'mgba_skip_bios = "OFF"\n',
        "/bottom.bin": bottom,
    }


def test_layouts():
    assert fo.layout("keep") == {}
    assert fo.layout("standard")["l2"] == "ZL"
    swap = fo.layout("swap")
    assert (swap["a"], swap["b"], swap["x"], swap["y"], swap["start"]) == ("B", "A", "Y", "X", "Start")
    assert fo.layout("custom", "a = b; Y=none, l2=zl") == {"a": "B", "y": None, "l2": "ZL"}
    for bad in ("", "A=Q", "Z=A", "nonsense"):
        with pytest.raises(fo.OptionsError):
            fo.layout("custom", bad)
    with pytest.raises(fo.OptionsError):
        fo.layout("upside-down")


def test_parse_lines():
    text = '# comment\nvideo_smooth = "false"\n\nmgba_skip_bios=ON\n'
    assert fo.parse_lines(text, "x") == {"video_smooth": "false", "mgba_skip_bios": "ON"}
    for bad in ("no equals", "bad key = 1", 'a = "x"y"', "k = " + "v" * 201):
        with pytest.raises(fo.OptionsError):
            fo.parse_lines(bad, "Emulator settings")


def test_set_value_in_place_and_added():
    assert fo.set_value(RETROARCH, "video_smooth", "false", True).startswith(b'video_smooth = "false"\n')
    assert fo.set_value(b"a=1\r\n", "b", "2", False) == b"a=1\r\nb=2\r\n"
    assert fo.set_value(SNES9X, "ButtonMapA_0", "1", False).count(b"ButtonMapA_0=1\n") == 1
    # a longer key that starts with the name is not touched
    assert (
        fo.set_value(b"ButtonMapA_01=5\n", "ButtonMapA_0", "1", False) == b"ButtonMapA_01=5\nButtonMapA_0=1\n"
    )


def test_retroarch_buttons_settings_core_and_bottom():
    files = retroarch_files()
    opts = fo.Options(
        buttons=fo.layout("custom", "A=B, B=A, Y=none"),
        settings={"video_smooth": "false"},
        core={"mgba_skip_bios": "ON", "mgba_frameskip": "1"},
        bottom=png((640, 480)),
        border=png(),
    )
    out, notes = fo.apply(files, opts)
    cfg = out["/retroarch.cfg"]
    assert b'input_player1_a_btn = "0"' in cfg and b'input_player1_b_btn = "8"' in cfg
    assert b'input_player1_y_btn = "nul"' in cfg and b'video_smooth = "false"' in cfg
    assert out["/retroarch-core-options.cfg"] == b'mgba_skip_bios = "ON"\nmgba_frameskip = "1"\n'
    assert len(out["/bottom.bin"]) == 320 * 240 * 3 and out["/bottom.bin"][:3] == bytes([30, 30, 200])
    assert any("Border skipped" in n for n in notes)
    assert files["/retroarch.cfg"] == RETROARCH  # the template's own files are untouched


def test_bottom_bin_layout_round_trips():
    picture = Image.new("RGB", (320, 240))
    picture.putpixel((319, 0), (10, 20, 30))  # the top-right corner
    data = io.BytesIO()
    picture.save(data, "PNG")
    raw = fo.bottom_bin(data.getvalue())
    back = Image.frombytes("RGB", (240, 320), raw, "raw", "BGR").transpose(Image.Transpose.ROTATE_90)
    assert back.getpixel((319, 0)) == (10, 20, 30)


def test_core_options_file_is_added_when_missing():
    files = {"/retroarch.cfg": b'video_smooth = "true"\n'}
    out, _notes = fo.apply(files, fo.Options(core={"k": "v"}))
    assert out["/retroarch-core-options.cfg"] == b'k = "v"\n'
    assert b'core_options_path = "romfs:/retroarch-core-options.cfg"' in out["/retroarch.cfg"]


def test_snes9x_buttons_border_and_settings():
    files = {
        "/snes9x_3ds.cfg": SNES9X,
        "/rom.cfg": SNES9X,
        "/snes9x_3ds_border.png": png((400, 240), fmt="JPEG"),
    }
    opts = fo.Options(
        buttons=fo.layout("swap"), settings={"ScreenStretch": "6"}, border=png(), core={"x": "1"}
    )
    out, notes = fo.apply(files, opts)
    for path in ("/snes9x_3ds.cfg", "/rom.cfg"):
        cfg = out[path]
        assert b"ButtonMapA_0=32768\n" in cfg and b"ButtonMapB_0=128\n" in cfg  # 3DS A presses SNES B
        assert b"ButtonMapX_0=16384\n" in cfg and b"ScreenStretch=6\n" in cfg
    border = Image.open(io.BytesIO(out["/snes9x_3ds_border.png"]))
    assert (border.format, border.size) == ("JPEG", (400, 240))  # like the template's own
    assert any("Core options skipped" in n for n in notes)


def test_unknown_template_skips_buttons():
    _out, notes = fo.apply({"/other.txt": b""}, fo.Options(buttons=fo.layout("standard")))
    assert notes == ["Buttons skipped: this emulator template has no settings file this app knows."]


def test_bad_picture():
    with pytest.raises(fo.OptionsError, match="not an image"):
        fo.check(fo.Options(bottom=b"not a picture"))


def test_runner_options_validate():
    opts = runner.Options(fw_buttons="custom", fw_buttons_custom="A=B", fw_core="k = v", fw_border=png())
    opts.validate()
    assert opts.forwarder_options().buttons == {"a": "B"}
    for bad in (
        runner.Options(fw_buttons="custom"),
        runner.Options(fw_settings="nope"),
        runner.Options(fw_bottom=b"x"),
    ):
        with pytest.raises(runner.BuildError):
            bad.validate()


def test_vc_build_passes_options_and_pictures(monkeypatch):
    calls = []

    class Done:
        returncode, stdout, stderr = 1, "", "no"

    def fake_run(args, timeout):
        calls.append(args)
        spec = (
            json.loads(args[args.index("--forwarder-options") + 1]) if "--forwarder-options" in args else {}
        )
        if spec.get("bottom"):
            assert open(spec["bottom"], "rb").read() == b"PIC"  # noqa: PTH123
        return Done()

    monkeypatch.setattr(vc, "_run", fake_run)
    opts = vc.VcOptions(title="T", forwarder=fo.Options(buttons={"a": "B"}, bottom=b"PIC"))
    for system in ("gg", "gba"):
        with pytest.raises(runner.BuildError):
            vc.build(system, b"x", ".gg", opts, None, None)
    spec = json.loads(calls[0][calls[0].index("--forwarder-options") + 1])
    assert spec["buttons"] == {"a": "B"} and spec["bottom"].endswith("bottom.img")
    assert "--forwarder-options" not in calls[1]


def test_wrapper_applies_options_to_forwarder_templates(tmp_path, monkeypatch):
    pytest.importorskip("vcinject")
    from vcinject import cli, forwarder

    monkeypatch.setattr(cli, "main", lambda argv: 0)
    picture = tmp_path / "bottom.img"
    picture.write_bytes(png())
    spec = {"buttons": {"a": "B"}, "settings": {}, "core": {}, "bottom": str(picture)}
    assert vcinject_ext.main(["build", "g.gg", "--forwarder-options", json.dumps(spec)]) == 0
    template = forwarder.ForwarderTemplate(
        "gg", bytes(0x800), b"code", b"", retroarch_files(), "/rom.gg", "gg_00000_x", False
    )
    _exh, image, _name = template.build(b"GAME", ".gg", 0x000400000F000000, "Test")
    from vcinject import romfs

    files = romfs.read(image)
    assert b'input_player1_a_btn = "0"' in files["/retroarch.cfg"]
    assert files["/bottom.bin"] != retroarch_files()["/bottom.bin"]
    assert template.files["/retroarch.cfg"] == RETROARCH
    monkeypatch.setattr(vcinject_ext, "FORWARDER_OPTIONS", None)
    assert vcinject_ext.main(["build", "g.gg", "--forwarder-options", "{bad"]) == 2
