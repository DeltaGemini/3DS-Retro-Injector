"""The reworked pages: banner models, previews, theme, and the build form's new fields."""

import pathlib
import re
import struct

import pytest
from make_test_roms import synthetic_rom
from mesh_factory import LIFT, mesh_banner, mesh_model

from nsui import banner_look, cgfx, cgfx_mesh, models, png, preview, runner, vc

HTML = {"accept": "text/html,application/xhtml+xml"}


@pytest.fixture(autouse=True)
def fresh_cache():
    preview.clear_cache()
    yield
    preview.clear_cache()


@pytest.fixture
def looks():
    """A Game Boy Advance look installed the way vcinject keeps it, plus one added model."""
    data = pathlib.Path(vc.settings.vc_data_dir)
    (data / "templates" / "vc_looks").mkdir(parents=True)
    (data / "templates" / "vc_looks" / "gba.bin").write_bytes(mesh_banner())
    return data


# --- reading the mesh -----------------------------------------------------------------------------


def test_mesh_is_read_in_world_space_with_its_texture():
    (mesh,) = cgfx_mesh.meshes(mesh_model())
    assert mesh.texture == "COMMON3" and mesh.material == "COMMON3"
    assert mesh.wrap == (cgfx_mesh.REPEAT, cgfx_mesh.REPEAT)
    assert mesh.indices == [0, 1, 2, 2, 1, 3]
    ys = mesh.positions[1::3]
    assert min(ys) == pytest.approx(-1 + LIFT) and max(ys) == pytest.approx(1 + LIFT)  # moved by its bone
    assert mesh.uvs[-2:] == [1.0, 1.0] and mesh.normals[:3] == [0.0, 0.0, 1.0]


def test_a_damaged_model_is_refused_not_crashed():
    with pytest.raises(cgfx.CgfxError):
        cgfx_mesh.meshes(mesh_model()[:0x200])
    with pytest.raises(cgfx.CgfxError):
        cgfx_mesh.meshes(b"NOPE" + bytes(200))


def test_png_is_a_valid_picture():
    data = png.encode([(255, 0, 0, 255)] * 6, 3, 2)
    assert data.startswith(b"\x89PNG\r\n\x1a\n")
    assert struct.unpack(">II", data[16:24]) == (3, 2)
    with pytest.raises(ValueError):
        png.encode([(0, 0, 0, 0)], 2, 2)


def test_still_draws_the_recoloured_model():
    model, _ = banner_look.recolour_model(mesh_model(), "gba", (226, 88, 62), None)
    data = preview.render("k", model, 64, 40)
    assert data.startswith(b"\x89PNG") and struct.unpack(">II", data[16:24]) == (64, 40)
    import zlib

    raw = zlib.decompress(data[data.index(b"IDAT") + 4 : data.index(b"IEND") - 8])
    row = 20 * (1 + 64 * 4)
    centre = raw[row + 1 + 32 * 4 : row + 1 + 33 * 4]
    assert centre[3] == 255 and centre[0] > centre[2]  # drawn, and reddish: the frame colour reached it


def test_gba_screen_follows_the_colour_curve():
    vivid = preview.gba_screen_png("vivid", 100)
    dark = preview.gba_screen_png("original", 50)
    assert vivid.startswith(b"\x89PNG") and vivid != dark
    with pytest.raises(preview.PreviewError):
        preview.gba_screen_png("sepia", 100)


# --- banner models --------------------------------------------------------------------------------


def test_installed_looks_are_models_and_the_console_default(looks):
    (model,) = models.all_models()
    assert model.id == "look-gba" and not model.added
    assert models.defaults() == {"gba": "look-gba"}
    assert models.for_build("gba", "") is None  # vcinject uses the console's own look anyway


def test_models_can_be_added_renamed_made_default_and_removed(looks):
    added = models.add("", "My Frame.bin", mesh_banner((10, 20, 30)))
    assert added.name == "My Frame" and added.added and added.path.is_file()
    models.rename(added.id, "  Frame   look ")
    assert models.get(added.id).name == "Frame look"
    models.set_default(added.id, "snes")
    assert models.defaults()["snes"] == added.id
    assert models.for_build("snes", "").id == added.id
    assert models.for_build("gba", added.id).id == added.id
    models.remove(added.id)
    assert models.get(added.id) is None and "snes" not in models.defaults()


def test_model_mistakes_are_explained(looks):
    from nsui.runner_errors import BuildError

    with pytest.raises(BuildError, match="kept"):
        models.remove("look-gba")
    with pytest.raises(BuildError, match="No 3D banner"):
        models.add("x", "x.bin", b"not a banner")
    with pytest.raises(BuildError, match=r"\.cia, \.cxi or banner\.bin"):
        models.add("x", "x.png", mesh_banner())
    with pytest.raises(BuildError, match="Unknown console"):
        models.set_default("look-gba", "dreamcast")
    with pytest.raises(BuildError, match="not installed"):
        models.for_build("gba", "m-gone-000000")
    with pytest.raises(BuildError, match="at most"):
        models.rename("look-gba", "x" * 41)


def test_a_build_with_a_model_passes_it_as_the_consoles_look(client, fake_vcinject, looks):
    other = models.add("Other", "o.bin", mesh_banner((1, 2, 3)))
    rom = ("g.sfc", b"\0" * 0x8000, "x")
    r = client.post("/build", files={"rom": rom}, data={"engine": "vcinject", "banner_model": other.id})
    assert r.status_code == 200
    assert f"--look snes:{other.path.resolve()}".encode() in r.content


def test_the_wrapper_wears_the_look(tmp_path, monkeypatch):
    pytest.importorskip("vcinject")
    from vcinject import vcbanner

    from nsui import vcinject_ext

    monkeypatch.setattr(vcbanner, "template_path", lambda system="gba": tmp_path / f"{system}.bin")
    vcinject_ext._wrap_look()
    look = tmp_path / "model.bin"
    monkeypatch.setattr(vcinject_ext, "LOOK", ("snes", look))
    assert vcbanner.template_path("snes") == look
    assert vcbanner.template_path("gba") == tmp_path / "gba.bin"


def test_vcinject_builds_with_the_chosen_model(client, fake_vcinject, looks):
    other = models.add("Other", "o.bin", mesh_banner((1, 2, 3)))
    rom = ("g.gba", synthetic_rom(), "x")
    r = client.post("/build", files={"rom": rom}, data={"engine": "vcinject", "banner_model": other.id})
    assert r.status_code == 200 and r.content.startswith(b"VCCIA")
    r = client.post("/build", files={"rom": rom}, data={"banner_model": "../../etc"})
    assert r.status_code == 400 and "Unknown banner model" in r.text


# --- web pages and routes -------------------------------------------------------------------------


def test_pages_keep_the_strict_csp(client, looks):
    for url in ("/", "/templates", "/fix", "/?frame_pick=flame"):
        page = client.get(url)
        assert page.status_code == 200
        assert 'style="' not in page.text and "<style" not in page.text
        assert not re.search(r"<script(?![^>]*\bsrc=)", page.text)  # only same-origin script files
        assert page.headers["content-security-policy"].startswith("default-src 'self'")
    assert client.get("/static/app.js").status_code == 200


def test_build_page_offers_models_and_preview(client, looks):
    page = client.get("/").text
    assert 'name="banner_model" value=""' in page and 'value="look-gba"' in page
    assert "/preview/model/look-gba.png?system=gba" in page
    assert 'name="frame_pick" value="flame"' in page and "GBA SP Flame" in page
    assert "Atomic Purple" in page and "Game Gear" in page  # the RetroArch consoles are listed


def test_refresh_preview_keeps_the_choices(client, looks):
    page = client.get("/?frame_pick=flame&cart_pick=gold&gba_colour=sp&gba_brightness=60&title=Hi").text
    assert "/preview/model/look-gba.png?system=gba&amp;frame=%23e2583e&amp;cart=%23c9a23a" in page
    assert 'value="flame" checked' in page and 'value="Hi"' in page
    assert "/preview/gba-screen.png?colour=sp&amp;brightness=60" in page


def test_preview_routes(client, looks):
    still = client.get("/preview/model/look-gba.png?frame=%23e2583e")
    assert still.status_code == 200 and still.headers["content-type"] == "image/png"
    scene = client.get("/preview/model/look-gba.json?frame=%23e2583e").json()
    (mesh,) = scene["meshes"]
    assert mesh["texture"] == "COMMON3" and len(mesh["positions"]) == 12
    assert mesh["textureUrl"].startswith("/preview/model/look-gba/texture/COMMON3.png?")
    tex = client.get(mesh["textureUrl"])
    assert tex.status_code == 200 and tex.content.startswith(b"\x89PNG")
    assert client.get("/preview/model/look-gba/texture/NOPE.png").status_code == 404
    assert client.get("/preview/model/look-nes.png").status_code == 404
    assert client.get("/preview/model/look-gba.png?frame=red").status_code == 400
    assert client.get("/preview/gba-screen.png?colour=sp&brightness=40").status_code == 200
    assert client.get("/preview/gba-screen.png?colour=sepia").status_code == 400


def test_theme_is_remembered_in_a_cookie(client):
    r = client.post("/theme", data={"theme": "dark", "next": "/templates"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/templates"
    assert "theme=dark" in r.headers["set-cookie"]
    assert 'data-theme="dark"' in client.get("/fix").text
    r = client.post("/theme", data={"theme": "light", "next": "//elsewhere.example"}, follow_redirects=False)
    assert r.headers["location"] == "/"
    assert client.post("/theme", data={"theme": "neon"}).status_code == 400


def test_swatches_and_lid_buttons_reach_the_build(client, monkeypatch):
    seen = {}

    def fake(rom, opts, *rest):
        seen["opts"] = opts
        return "g", b"CIA", "built"

    monkeypatch.setattr(runner, "_build_cia", lambda *a, **k: ("g", b"CIA", "built"))
    monkeypatch.setattr("nsui.web.build_cia", fake)
    data = {
        "frame_pick": "cobalt",
        "cart_pick": "custom",
        "cart_colour": "#123456",
        "lid": "custom",
        "lid_buttons": ["L", "R", "Select"],
    }
    assert client.post("/build", files={"rom": ("g.gba", synthetic_rom(), "x")}, data=data).status_code == 200
    opts = seen["opts"]
    assert opts.frame_colour == "#2f4fa8" and opts.cart_colour == "#123456"
    assert opts.lid_custom == "L+R+Select"
    data = {"frame_pick": "keep", "frame_colour": "#ffffff", "use_frame_colour": "1"}
    client.post("/build", files={"rom": ("g.gba", synthetic_rom(), "x")}, data=data)
    assert seen["opts"].frame_colour == ""  # the swatch says keep
    data = {"frame_colour": "#ffffff", "use_frame_colour": "1"}  # older pages and scripts
    client.post("/build", files={"rom": ("g.gba", synthetic_rom(), "x")}, data=data)
    assert seen["opts"].frame_colour == "#ffffff"


def test_a_failed_build_keeps_the_choices(client, fake_tool):
    rom = bytearray(synthetic_rom())
    rom[0xA0:0xA4] = b"FAIL"
    data = {"frame_pick": "gold", "gba_colour": "sp", "title": "Kept"}
    r = client.post("/build", files={"rom": ("g.gba", bytes(rom), "x")}, data=data)
    assert r.status_code == 400 and 'value="Kept"' in r.text and 'value="sp" checked' in r.text


def test_results_page_shows_settings_and_recent_builds(client, fake_tool, tmp_path, monkeypatch):
    import dataclasses

    from nsui import builds

    out = tmp_path / "out"
    for module in (runner, builds):
        monkeypatch.setattr(module, "settings", dataclasses.replace(module.settings, output_dir=str(out)))
    data = {"frame_pick": "flame", "gba_colour": "sp", "gba_brightness": "80", "lid": "L+R+Select"}
    r = client.post("/build", files={"rom": ("Game.gba", synthetic_rom(), "x")}, data=data, headers=HTML)
    assert r.status_code == 200
    for text in (
        "Frame: GBA SP Flame",
        "Screen: GBA SP · 80%",
        "Lid: L+R+Select",
        "Recent builds",
        "Game.cia",
    ):
        assert text in r.text
    assert 'href="/?frame_pick=flame' in r.text  # rebuild keeps the settings


def test_templates_page_manages_models(client, looks):
    page = client.get("/templates").text
    assert "Banner models" in page and "Game Boy Advance look" in page
    r = client.post(
        "/templates/models", data={"name": "Frame"}, files={"file": ("frame.bin", mesh_banner(), "x")}
    )
    assert r.status_code == 200 and "Added the banner model Frame" in r.text
    added = next(m for m in models.all_models() if m.added)
    r = client.post(f"/templates/models/{added.id}", data={"action": "default", "system": "gbc"})
    assert "Game Boy Color now builds with this model" in r.text
    r = client.post(f"/templates/models/{added.id}", data={"action": "rename", "name": "Frame 2"})
    assert "Renamed to Frame 2" in r.text
    r = client.post(f"/templates/models/{added.id}", data={"action": "remove"})
    assert "Removed the model" in r.text and models.get(added.id) is None
    r = client.post("/templates/models/look-gba", data={"action": "remove"})
    assert r.status_code == 400
    r = client.post("/templates/models", files={"file": ("x.bin", b"junk", "x")})
    assert r.status_code == 400 and "No 3D banner" in r.text


def test_nintendo_emulator_fields_are_offered_and_kept(client, fake_tool):
    page = client.get("/").text
    for name in ("nes_emulator", "vc_palette", "vc_palette_custom", "vc_blur", "vc_dark", "nes_clip"):
        assert f'name="{name}"' in page
    assert 'value="keep" checked' in page and "pal-pea-0" in page
    page = client.get("/?vc_palette=pocket&vc_blur=strong&nes_emulator=nintendo&nes_clip=8").text
    assert 'name="vc_palette" value="pocket" checked' in page
    assert 'value="strong" selected' in page and 'value="nintendo" selected' in page
    assert "Game Boy Pocket · ghosting strong · NES crop 8" in page
    assert 'name="vc_palette" value="sepia"' not in client.get("/?vc_palette=sepia").text
    rom = bytearray(synthetic_rom())
    rom[0xA0:0xA4] = b"FAIL"
    data = {"vc_palette": "light", "vc_dark": "off", "nes_emulator": "inject"}
    r = client.post("/build", files={"rom": ("g.gba", bytes(rom), "x")}, data=data)
    assert r.status_code == 400
    assert 'value="light" checked' in r.text and 'value="off" selected' in r.text
    assert 'value="inject" selected' in r.text


def test_palette_swatches_match_the_emulator_palettes():
    from nsui import vc_config

    css = (pathlib.Path(__file__).parents[1] / "nsui" / "static" / "style.css").read_text()
    for key, shades in vc_config.PALETTES.items():
        for i, colour in enumerate(shades[:4]):
            assert f".pal-{key}-{i} {{ background: {colour}; }}" in css


# --- the preview wearing the form's picture and plate text ---------------------------------------


def test_dressed_preview_puts_the_picture_and_plate_text_on_the_banner():
    pytest.importorskip("vcinject")
    from PIL import Image

    from nsui import preview
    from tests.cia_factory import cbmd, cgfx

    grey = [(150, 150, 150, 255)] * (128 * 128)
    # a framed screen: an opaque border round a transparent window, as vcinject's templates have
    screen = [
        (40, 40, 40, 255) if x < 8 or x >= 120 or y < 8 or y >= 120 else (0, 0, 0, 0)
        for y in range(128)
        for x in range(128)
    ]
    common = cgfx([("COMMON1", "RGBA8", 128, 128, 1, screen)])
    # a plate: a dark "Virtual Console" badge on the left, a light text area to its right
    plate_px = [(90, 90, 90, 255) if x < 60 else (235, 235, 235, 255) for y in range(64) for x in range(256)]
    plate = cgfx([("COMMON2", "RGBA8", 256, 64, 1, plate_px)])
    banner = cbmd({0: plate}, common=common)
    picture = Image.new("RGB", (240, 160), (220, 30, 30))

    plain = preview.dressed("t-plain", banner, "gba", None, None)
    dressed = preview.dressed("t-dressed", banner, "gba", None, None, picture, "My Game", "Released: 2002")
    assert plain.extras and dressed.extras  # the language's plate is drawn with the console
    screen_px, w, h = dressed.pixels["COMMON1"]
    assert (w, h) == (128, 128)
    assert screen_px[64 * 128 + 64][:3] == (220, 30, 30)  # the picture is in the screen window
    assert dressed.pixels["COMMON2"][0] != plate_px  # text drawn on the plate
    assert "COMMON1" not in plain.pixels and grey  # nothing chosen: the model's own screen


def test_dressed_preview_route(client, looks):
    def post(**fields):
        data = {"mid": "look-gba", "system": "gba", **fields}
        return client.post("/preview/dressed", data=data)

    first = post(title="One").json()
    assert first["scene"].startswith("/preview/dressed/") and first["still"].endswith(".png")
    assert post(title="One").json() == first  # same form, same look
    second = post(title="Two").json()
    assert second != first
    scene = client.get(first["scene"]).json()
    (mesh,) = scene["meshes"]
    assert mesh["textureUrl"].startswith("/preview/dressed/")
    assert client.get(mesh["textureUrl"]).content.startswith(b"\x89PNG")
    assert client.get(first["still"]).headers["content-type"] == "image/png"
    # a picture upload is accepted; something that isn't a picture leaves the model's own screen
    r = client.post(
        "/preview/dressed",
        data={"mid": "look-gba"},
        files={"banner": ("x.png", b"not a picture", "image/png")},
    )
    assert r.status_code == 200
    assert post(mid="nope").status_code == 404
    assert post(frame="red").status_code == 400
    assert client.get("/preview/dressed/0000.json").status_code == 404


def test_dressed_preview_takes_a_logo(client, looks, monkeypatch):
    import io

    from PIL import Image

    from nsui import preview

    seen = []
    real = preview.dressed

    def spy(*args, **kwargs):
        seen.append((kwargs.get("logo") is not None, kwargs.get("plate_style")))
        return real(*args, **kwargs)

    monkeypatch.setattr(preview, "dressed", spy)

    buf = io.BytesIO()
    Image.new("RGBA", (60, 20), (200, 0, 0, 255)).save(buf, "PNG")
    data = {"mid": "look-gba", "title": "One", "plate_style": "logo"}
    with_logo = client.post(
        "/preview/dressed", data=data, files={"logo": ("l.png", buf.getvalue(), "image/png")}
    )
    plain = client.post("/preview/dressed", data={"mid": "look-gba", "title": "One"})
    assert with_logo.status_code == 200 and with_logo.json() != plain.json()
    assert seen[0] == (True, "logo") and seen[1] == (False, "text")
    # a style with no logo is the title text
    assert client.post("/preview/dressed", data=data).json() == plain.json()
