"""Banner picture position, plate text and the Game Boy patch file."""

import io

import pytest
from make_test_roms import synthetic_rom
from PIL import Image

from nsui import banner_fit, library, runner, vcinject_ext
from nsui.runner import BuildError, Options, Upload


def halves(size=(400, 100)) -> bytes:
    """Left half red, right half blue."""
    img = Image.new("RGB", size, (255, 0, 0))
    img.paste((0, 0, 255), (size[0] // 2, 0, size[0], size[1]))
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue()


def opened(data):
    return Image.open(io.BytesIO(data)).convert("RGB")


def test_crop_moves_with_the_offset():
    left = opened(banner_fit.fit(halves(), "gba", "crop", -100, 0))
    right = opened(banner_fit.fit(halves(), "gba", "crop", 100, 0))
    assert left.size == right.size == (384, 256)  # the GBA screen's 3:2
    assert left.getpixel((10, 128))[0] > 200 and right.getpixel((370, 128))[2] > 200


def test_whole_keeps_everything_with_bars():
    img = opened(banner_fit.fit(halves(), "gb", "whole"))
    assert img.size == (284, 256)  # 10:9
    assert img.getpixel((142, 2)) == (0, 0, 0)  # a bar above the wide picture
    assert img.getpixel((5, 128))[0] > 200 and img.getpixel((278, 128))[2] > 200


@pytest.mark.parametrize(("how", "x"), [("stretch", 0), ("crop", 101)])
def test_bad_positions(how, x):
    with pytest.raises(banner_fit.BannerFitError):
        banner_fit.fit(halves(), "gba", how, x, 0)


def test_only_when_asked():
    assert not banner_fit.needed("crop", 0, 0) and banner_fit.needed("crop", 0, 20)


def test_build_gets_the_fitted_banner(client, fake_tool, monkeypatch):
    seen = {}
    real = runner._build_cia
    monkeypatch.setattr(runner, "_build_cia", lambda r, o, p, i, b: seen.update(b=b) or real(r, o, p, i, b))
    files = {"rom": ("g.gba", synthetic_rom(), "x"), "banner": ("t.png", halves(), "image/png")}
    assert client.post("/build", files=files, data={"banner_x": "-60"}).status_code == 200
    assert opened(seen["b"].data).size == (384, 256)
    assert client.post("/build", files=files).status_code == 200
    assert seen["b"].name == "t.png"  # untouched when nothing is asked


def test_plate_text_and_patch_reach_vcinject(client, fake_vcinject):
    files = {
        "rom": ("g.gb", b"\0" * 0x8000, "x"),
        "gb_patch": ("g.patch", b";Format Sample\r\n", "text/plain"),
    }
    r = client.post(
        "/build",
        files=files,
        data={"plate_title": "Link's Awakening", "plate_subtitle": "1993", "engine": "vcinject"},
    )
    assert r.status_code == 200
    assert b"--plate-text" in r.content and b"Link's Awakening" in r.content and b"--gb-patch" in r.content


def test_patch_only_for_game_boy(fake_vcinject):
    with pytest.raises(BuildError, match="Game Boy and Game Boy Color"):
        runner.build_cia(
            Upload("g.gba", synthetic_rom()), Options(engine="vcinject", gb_patch=b";x"), None, None, None
        )


def test_unused_patch_is_reported(fake_vcinject):
    _stem, _cia, log = runner.build_cia(
        Upload("g.gb", b"\0" * 0x8000), Options(engine="vcinject", gb_patch=b";x"), None, None, None
    )
    assert "patch file was not used" in log


@pytest.mark.parametrize(
    "opts",
    [
        Options(plate_title="x" * 65),
        Options(plate_subtitle="a\nb"),
        Options(gb_patch=b"a\0b"),
        Options(banner_x=200),
    ],
)
def test_bad_options(opts):
    with pytest.raises(BuildError):
        opts.validate()


def test_library_keeps_the_patch(client, fake_vcinject, tmp_path, monkeypatch):
    import dataclasses

    from nsui import builds

    for module in (library, builds, runner):
        monkeypatch.setattr(
            module, "settings", dataclasses.replace(module.settings, data_dir=str(tmp_path), output_dir="")
        )
    files = {"rom": ("g.gb", b"\0" * 0x8000, "x"), "gb_patch": ("g.patch", b";p", "text/plain")}
    assert (
        client.post("/build", files=files, data={"keep_project": "1", "engine": "vcinject"}).status_code
        == 200
    )
    (project,) = library.all_projects()
    assert library.files(project.id)["gb_patch"].data == b";p"


def test_wrapper_plate_and_patch(monkeypatch):
    pytest.importorskip("vcinject")
    from vcinject import gbvc, vcbanner

    seen = {}
    monkeypatch.setattr(vcinject_ext, "_write_plate", lambda data, title, sub: (title, sub))
    monkeypatch.setattr(vcbanner, "_replace_plate", vcbanner._replace_plate)  # put back afterwards
    monkeypatch.setattr(gbvc.GbVcTemplate, "build", lambda self: gbvc._EMPTY_PATCH)
    empty = gbvc._EMPTY_PATCH
    vcinject_ext._wrap_plate()
    vcinject_ext._wrap_gb_patch()
    monkeypatch.setattr(vcinject_ext, "PLATE", ("Mine", ""))
    assert vcbanner._replace_plate(b"", "Title", "Released 1993") == ("Mine", "Released 1993")
    monkeypatch.setattr(vcinject_ext, "PLATE", None)
    assert vcbanner._replace_plate(b"", "Title", "Released 1993") == ("Title", "Released 1993")
    monkeypatch.setattr(vcinject_ext, "GB_PATCH", b";mine")
    assert gbvc.GbVcTemplate.build(object()) == b";mine"
    assert gbvc._EMPTY_PATCH == empty
    seen["ok"] = True


def test_wrapper_refuses_bad_plate_json(capsys):
    pytest.importorskip("vcinject")
    assert vcinject_ext.main(["build", "x.gb", "--plate-text", "{nope"]) == 2
    assert "--plate-text" in capsys.readouterr().err


def test_wrapper_takes_a_plate_logo(tmp_path, capsys, monkeypatch):
    pytest.importorskip("vcinject")
    logo = tmp_path / "logo.png"
    logo.write_bytes(b"\x89PNG not checked here")
    monkeypatch.setattr(vcinject_ext, "PLATE_LOGO", None)
    assert vcinject_ext.main(["build", "x.gb", "--plate-logo", str(logo), "sideways"]) == 2
    assert "--plate-logo" in capsys.readouterr().err


def test_plate_style_is_checked():
    with pytest.raises(BuildError, match="plate style"):
        Options(plate_style="spin").validate()
    with pytest.raises(BuildError, match="logo"):
        Options(plate_style="logo", plate_logo=b"nope").validate()
    Options(plate_style="logo").validate()  # no logo: title text, noted
