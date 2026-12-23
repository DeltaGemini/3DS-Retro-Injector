import io

import pytest
from make_test_roms import synthetic_rom
from PIL import Image

from nsui import icon_fit, runner


def picture(size=(100, 140), colour=(200, 40, 40)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, colour).save(out, "PNG")
    return out.getvalue()


def test_whole_keeps_all_of_a_tall_cover():
    out = Image.open(io.BytesIO(icon_fit.whole(picture((100, 140)))))
    assert out.size == (icon_fit.SIZE, icon_fit.SIZE)
    middle = out.getpixel((icon_fit.SIZE // 2, icon_fit.SIZE // 2))
    edge = out.getpixel((2, icon_fit.SIZE // 2))
    assert middle == (200, 40, 40)  # the cover itself, full height
    assert edge != middle and sum(edge) < sum(middle)  # the darkened backdrop at the sides


def test_whole_handles_transparency_and_wide_pictures():
    out = io.BytesIO()
    Image.new("RGBA", (300, 60), (0, 0, 255, 128)).save(out, "PNG")
    assert Image.open(io.BytesIO(icon_fit.whole(out.getvalue()))).size == (192, 192)


def test_not_a_picture():
    with pytest.raises(icon_fit.IconFitError):
        icon_fit.whole(b"nope")


def test_build_uses_the_fitted_icon(client, fake_tool, monkeypatch):
    seen = {}
    real = runner._build_cia

    def spy(rom, opts, patch, icon, banner):
        seen["icon"] = icon
        return real(rom, opts, patch, icon, banner)

    monkeypatch.setattr(runner, "_build_cia", spy)
    files = {"rom": ("g.gba", synthetic_rom(), "x"), "icon": ("cover.png", picture(), "image/png")}
    assert client.post("/build", files=files, data={"icon_fit": "whole"}).status_code == 200
    assert Image.open(io.BytesIO(seen["icon"].data)).size == (192, 192)
    assert client.post("/build", files=files, data={"icon_fit": "crop"}).status_code == 200
    assert seen["icon"].name == "cover.png"
    assert client.post("/build", files=files, data={"icon_fit": "stretch"}).status_code == 400


def test_no_frame_reaches_vcinject(client, fake_vcinject):
    files = {"rom": ("g.gba", synthetic_rom(), "x")}
    r = client.post("/build", files=files, data={"engine": "vcinject", "icon_frame": "none"})
    assert r.status_code == 200 and b"--no-icon-frame" in r.content
    r = client.post("/build", files=files, data={"engine": "vcinject"})
    assert b"--no-icon-frame" not in r.content


def test_form_keeps_the_choices(client):
    page = client.get("/?icon_fit=whole&icon_frame=none").text
    assert '<option value="whole" selected>' in page and '<option value="none" selected>' in page
