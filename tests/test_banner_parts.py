"""Finding the screen and plate of banner models made by different tools."""

import pytest

from tests.cia_factory import cgfx

pytest.importorskip("vcinject")

from nsui import banner_parts  # noqa: E402

RED, GREY, PLATE = (255, 0, 0, 255), (120, 120, 120, 255), (230, 230, 230, 255)


def _square(fill, size=64, box=None):
    """A square texture, ``box`` (l, t, r, b) painted red."""
    px = []
    for y in range(size):
        for x in range(size):
            inside = box and box[0] <= x < box[2] and box[1] <= y < box[3]
            px.append(RED if inside else fill)
    return px


def test_nintendo_layout_keeps_common1_and_common2():
    data = cgfx(
        [("COMMON1", "RGBA8", 64, 64, 1, _square(GREY)), ("COMMON2", "RGBA8", 128, 32, 1, [PLATE] * 4096)]
    )
    assert banner_parts.screen_textures(data) == ["COMMON1"]
    assert banner_parts.plate_texture(data) == "COMMON2"
    assert banner_parts.screen_textures(data, shared=False) == []  # language parts: only red screens


def test_other_injectors_plates_and_red_screens_are_found():
    # PC Engine style: the plate in COMMON1, the screen a red placeholder in COMMON2
    data = cgfx(
        [("COMMON1", "RGBA8", 128, 32, 1, [PLATE] * 4096), ("COMMON2", "RGBA8", 64, 64, 1, _square(RED))]
    )
    assert banner_parts.plate_texture(data) == "COMMON1"
    assert banner_parts.screen_textures(data) == ["COMMON2"]
    # per-language plate names (EUR_EN2) and TitlePlate
    assert banner_parts.plate_texture(cgfx([("EUR_EN2", "RGBA8", 128, 32, 1, [PLATE] * 4096)])) == "EUR_EN2"
    assert (
        banner_parts.plate_texture(cgfx([("TitlePlate", "RGBA8", 128, 32, 1, [PLATE] * 4096)]))
        == "TitlePlate"
    )


def test_a_red_screen_inside_an_atlas_gets_the_picture_exactly():
    from PIL import Image

    box = (8, 4, 56, 40)
    data = cgfx([("COMMON1", "RGBA8", 64, 64, 1, _square(GREY, box=box))])
    assert banner_parts.screen_textures(data) == ["COMMON1"]
    template = banner_parts.decode(data, "COMMON1")
    assert banner_parts.red_box(template) == box
    out = banner_parts.place(template, Image.new("RGB", (160, 144), (0, 0, 250)), "gb")
    assert out.getpixel((30, 20))[:3] == (0, 0, 250)  # in the red box
    assert out.getpixel((2, 60))[:3] == GREY[:3]  # the rest is untouched
    # a few red dots are not a screen
    dots = _square(GREY)
    dots[0] = dots[100] = RED
    assert banner_parts.red_box(Image.frombytes("RGBA", (64, 64), bytes(sum(dots, ())))) is None


def test_textures_vcinject_cannot_write_are_encoded_here():
    from PIL import Image

    data = cgfx([("COMMON1", "ETC1A4", 64, 64, 1, _square(GREY))])
    out = banner_parts.put(data, "COMMON1", Image.new("RGBA", (64, 64), (10, 200, 10, 255)))
    assert out != data and len(out) == len(data)
    r, g, b, _a = banner_parts.decode(out, "COMMON1").getpixel((32, 32))
    assert g > 150 and r < 60


def _plate_template():
    from PIL import Image

    # a plate: transparent corners, a dark "Virtual Console" badge left, a light text area right
    img = Image.new("RGBA", (256, 64), (0, 0, 0, 0))
    for y in range(4, 60):
        for x in range(4, 252):
            img.putpixel((x, y), (90, 90, 90, 255) if x < 64 else (235, 235, 235, 255))
    return img


def _logo():
    from PIL import Image, ImageDraw

    logo = Image.new("RGBA", (200, 80), (0, 0, 0, 0))
    ImageDraw.Draw(logo).ellipse((10, 10, 190, 70), fill=(250, 200, 30, 255))
    return logo


def test_logo_replaces_the_title_and_keeps_the_second_line():
    plate = banner_parts.logo_plate(_plate_template(), _logo(), "Released: 2001", "logo")
    assert plate.size == (256, 64)
    assert plate.getpixel((10, 32))[:3] == (90, 90, 90)  # the badge is kept
    assert plate.getpixel((0, 0))[3] == 0  # so are the see-through corners
    middle = [plate.getpixel((x, 25)) for x in range(120, 200)]
    assert any(abs(r - g) < 3 and r < 230 for r, g, b, a in middle)  # the logo, in grey
    assert all(abs(r - g) < 3 and abs(g - b) < 3 for r, g, b, a in middle)  # no colour: the plate is LA8


def test_logo_alone_makes_the_rest_of_the_plate_see_through():
    plate = banner_parts.logo_plate(_plate_template(), _logo(), "Released: 2001", "logo_only")
    assert plate.getpixel((10, 32))[3] == 0  # no badge, no plate
    assert plate.getpixel((128, 32))[3] == 255  # the logo
    assert all(plate.getpixel((x, 0))[3] == 0 for x in range(256))  # a clear border
