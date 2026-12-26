import pytest
from conftest import FAKE_GOOMBA
from make_test_roms import synthetic_gb, synthetic_rom

from nsui import runner


def post(client, rom=None, name="game.gba", **data):
    files = {"rom": (name, rom if rom is not None else synthetic_rom(), "application/octet-stream")}
    return client.post("/build", files=files, data=data)


def test_health_and_index(client):
    assert client.get("/healthz").json()["status"] == "ok"
    page = client.get("/")
    assert page.status_code == 200 and "Build .cia" in page.text
    assert "default-src 'self'" in page.headers["content-security-policy"]


def test_build_returns_a_cia_named_after_the_rom(client, fake_tool):
    r = post(client, name="My Game (USA).gba", title="Hello", save="sram")
    assert r.status_code == 200
    assert r.headers["content-disposition"] == 'attachment; filename="My Game (USA).cia"'
    assert b"--title Hello" in r.content and b"--save sram" in r.content


def test_filename_cannot_escape(client, fake_tool):
    r = post(client, name="../../etc/passwd.gba")
    assert r.status_code == 200
    assert r.headers["content-disposition"] == 'attachment; filename="passwd.cia"'


def test_wrong_extension_is_refused(client, fake_tool):
    assert "The ROM must be" in post(client, name="game.zip").text


def test_unknown_option_is_refused(client, fake_tool):
    r = post(client, mode="rm -rf")
    assert r.status_code == 400 and "Unknown mode" in r.text


def test_long_title_is_refused(client, fake_tool):
    assert post(client, title="x" * 41).status_code == 400


def test_tool_failure_is_shown_not_leaked(client, fake_tool):
    rom = bytearray(synthetic_rom())
    rom[0xA0:0xA4] = b"FAIL"
    r = post(client, rom=bytes(rom))
    assert r.status_code == 400 and "bad ROM" in r.text and "/tmp" not in r.text


def test_missing_tool_is_reported(client, monkeypatch):
    import dataclasses

    from nsui import runner

    monkeypatch.setattr(runner, "settings", dataclasses.replace(runner.settings, gba2cia="/nonexistent"))
    assert "not installed" in post(client).text


def test_real_tool_builds_a_cia(client, real_tool):
    r = post(client, title="Test")
    assert r.status_code == 200 and len(r.content) > 100_000


def test_game_boy_rom_is_wrapped_in_goomba(client, fake_tool, fake_goomba):
    r = post(client, rom=synthetic_gb(), name="Tetris Clone.gb")
    assert r.status_code == 200
    assert r.headers["content-disposition"] == 'attachment; filename="Tetris Clone.cia"'
    # the tool saw Goomba followed by the whole game, with Goomba's save type and no clock
    assert f"INPUT={len(FAKE_GOOMBA) + 0x8000}".encode() in r.content
    assert b"--save sram" in r.content and b"--rtc off" in r.content
    assert b"--title Testgame" in r.content  # from the ROM header


def test_game_boy_color_rom_and_title_override(client, fake_tool, fake_goomba):
    r = post(client, rom=synthetic_gb(color=True), name="x.gbc", title="Mine", save="flash1m", rtc="on")
    assert r.status_code == 200
    assert b"--title Mine" in r.content and b"--save sram" in r.content and b"--rtc off" in r.content


def test_short_game_boy_rom_is_padded_to_its_declared_size(client, fake_tool, fake_goomba):
    rom = synthetic_gb(size=0x4000)  # header declares 32 KiB
    assert f"INPUT={len(FAKE_GOOMBA) + 0x8000}".encode() in post(client, rom=rom, name="s.gb").content


def test_not_a_game_boy_rom(client, fake_tool, fake_goomba):
    r = post(client, rom=b"\0" * 0x8000, name="junk.gb")
    assert r.status_code == 400 and "does not look like a Game Boy ROM" in r.text


def test_patch_is_refused_for_game_boy(client, fake_tool, fake_goomba):
    files = {
        "rom": ("g.gb", synthetic_gb(), "application/octet-stream"),
        "patch": ("p.ips", b"PATCH", "application/octet-stream"),
    }
    r = client.post("/build", files=files, data={})
    assert r.status_code == 400 and "only be applied to GBA" in r.text


def test_missing_goomba_is_explained(client, fake_tool, monkeypatch):
    import urllib.request

    from nsui import goomba

    def boom(*a, **k):
        raise OSError("offline")

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    monkeypatch.setattr(goomba.time, "sleep", lambda s: None)
    monkeypatch.setattr(goomba, "get_goomba", goomba.get_goomba)  # use the real one
    monkeypatch.setattr(goomba.tempfile, "gettempdir", lambda: str(fake_tool.parent / "empty"))
    (fake_tool.parent / "empty").mkdir()
    r = post(client, rom=synthetic_gb(), name="g.gb")
    assert r.status_code == 400 and "RETRO_GOOMBA_PATH" in r.text


def test_goomba_download_is_tried_again(monkeypatch):
    import hashlib
    import http.client
    import io

    from nsui import goomba

    data = b"goomba"
    calls = []

    class Response(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def flaky(*a, **k):
        calls.append(1)
        if len(calls) == 1:
            raise OSError("connection reset")
        if len(calls) == 2:
            raise http.client.IncompleteRead(b"go")
        return Response(data)

    monkeypatch.setattr(goomba.urllib.request, "urlopen", flaky)
    monkeypatch.setattr(goomba.time, "sleep", lambda s: None)
    monkeypatch.setattr(goomba, "GOOMBA_SHA256", hashlib.sha256(data).hexdigest())
    assert goomba._download() == data and len(calls) == 3


def test_real_tool_builds_game_boy_cia(client, real_tool):
    from nsui import goomba

    try:
        goomba.get_goomba()
    except Exception:
        import pytest

        pytest.skip("Goomba Color could not be downloaded")
    r = post(client, rom=synthetic_gb(color=True), name="Real.gbc")
    assert r.status_code == 200 and len(r.content) > 100_000


def test_build_is_also_saved_to_the_output_folder(client, fake_tool, tmp_path, monkeypatch):
    import dataclasses

    from nsui import runner

    out = tmp_path / "vc-injectors"
    monkeypatch.setattr(runner, "settings", dataclasses.replace(runner.settings, output_dir=str(out)))
    r = post(client, name="My Game.gba")
    assert r.status_code == 200 and r.headers["x-saved-as"] == "My Game.cia"
    assert (out / "My Game.cia").read_bytes() == r.content
    second = post(client, name="My Game.gba", title="Again")  # a rebuild replaces the file
    assert (out / "My Game.cia").read_bytes() == second.content
    assert sorted(p.name for p in out.iterdir()) == ["My Game.cia"]


def test_unwritable_output_folder_is_reported(client, fake_tool, tmp_path, monkeypatch):
    import dataclasses

    from nsui import runner

    blocker = tmp_path / "file"
    blocker.write_text("not a folder")
    monkeypatch.setattr(runner, "settings", dataclasses.replace(runner.settings, output_dir=str(blocker)))
    r = post(client)
    assert r.status_code == 400 and "could not be saved" in r.text


def _wav(seconds: float = 1.0) -> bytes:
    import io
    import math
    import struct
    import wave

    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(22050)
        w.writeframes(
            b"".join(struct.pack("<h", int(8000 * math.sin(i / 20))) for i in range(int(22050 * seconds)))
        )
    return buf.getvalue()


def _built(monkeypatch):
    """Builds return a small real title, so the banner look and fixer have something to work on."""
    import cia_factory as f

    title = f.cia(
        [f.ncch(f.cbmd({}, common=f.cgfx([("AGB_Mat0", "RGB565", 8, 8, 1, [(128,) * 3 + (255,)] * 64)])))]
    )
    monkeypatch.setattr(runner, "_build_cia", lambda *a, **k: ("game", title, "built"))
    return title


def test_banner_sound_goes_into_the_banner_with_any_engine(client, monkeypatch):
    from nsui import cbmd, cia

    _built(monkeypatch)
    files = {"rom": ("g.nes", b"NES\x1a" + bytes(40000), "application/octet-stream"),
             "sound": ("jingle.wav", _wav(4.0), "audio/wav")}  # fmt: skip
    r = client.post("/build", files=files, data={"sound_start": "0.5"})
    assert r.status_code == 200
    assert cbmd.parse(cia.read_banner(r.content)).cwav[:4] == b"CWAV"


def test_colours_apply_only_when_ticked(client, monkeypatch):
    from nsui import cbmd, cia

    title = _built(monkeypatch)
    rom = ("g.gba", synthetic_rom(), "application/octet-stream")
    r = client.post("/build", files={"rom": rom}, data={"frame_colour": "#ff0000"})
    assert r.status_code == 200 and r.content == title
    r = client.post("/build", files={"rom": rom}, data={"frame_colour": "#ff0000", "use_frame_colour": "1"})
    assert (
        r.status_code == 200
        and cbmd.parse(cia.read_banner(r.content)).common != cbmd.parse(cia.read_banner(title)).common
    )


@pytest.mark.parametrize(
    "files, data, message",
    [
        ({"sound": ("jingle.aiff", b"x" * 100, "audio/aiff")}, {}, "banner sound must be one of"),
        ({"sound": ("jingle.wav", b"x" * 100, "audio/wav")}, {}, "not a WAV file"),
        ({}, {"sound_start": "3"}, "needs a banner sound"),
        ({}, {"sound_start": "soon"}, "number of seconds"),
        ({}, {"frame_colour": "red", "use_frame_colour": "1"}, "#rrggbb"),
    ],
)
def test_bad_look_settings_are_refused_before_building(client, fake_tool, files, data, message):
    files = {"rom": ("g.gba", synthetic_rom(), "application/octet-stream"), **files}
    r = client.post("/build", files=files, data=data)
    assert r.status_code == 400 and message in r.text


def test_real_tool_accepts_banner_sound(client, real_tool):
    files = {
        "rom": ("g.gba", synthetic_rom(), "application/octet-stream"),
        "sound": ("jingle.wav", _wav(4.0), "audio/wav"),
    }
    r = client.post("/build", files=files, data={"title": "Sound"})
    assert r.status_code == 200 and len(r.content) > 100_000


def fix_post(client, data, name="Old Inject.cia"):
    return client.post("/fix", files={"cia": (name, data, "application/octet-stream")})


def test_fix_page(client):
    page = client.get("/fix")
    assert page.status_code == 200 and "Fix and download" in page.text
    assert 'href="/fix"' in client.get("/").text


def test_fix_returns_a_fixed_cia(client):
    import cia_factory as f

    r = fix_post(client, f.cia([f.ncch(f.nsui_v28_banner())]))
    assert r.status_code == 200
    assert r.headers["content-disposition"] == 'attachment; filename="Old Inject.cia"'
    assert "Fixed the banner" in r.headers["x-banner-fix"]
    from nsui import banner_fix

    assert banner_fix.fix_cia(r.content)[1].changed is False


def test_fix_says_when_nothing_needs_fixing(client):
    import cia_factory as f

    r = fix_post(client, f.cia([f.ncch(f.cbmd({0: f.texture_model()}))]))
    assert r.status_code == 200 and "nothing to fix" in r.text
    assert "content-disposition" not in r.headers


def test_fix_refuses_bad_input(client):
    assert "Choose a .cia" in fix_post(client, b"x", name="game.gba").text
    r = fix_post(client, b"junk" * 100)
    assert r.status_code == 400 and "not a .cia" in r.text


def test_builds_go_through_the_banner_fixer(client, monkeypatch):
    import cia_factory as f

    from nsui import banner_fix, runner

    broken = f.cia([f.ncch(f.nsui_v28_banner())])
    monkeypatch.setattr(runner, "_build_cia", lambda *a, **k: ("game", broken, "built"))
    r = post(client)
    assert r.status_code == 200 and r.content != broken
    assert banner_fix.fix_cia(r.content)[1].changed is False


def test_settings_accept_new_and_old_names(monkeypatch):
    from nsui.config import env

    monkeypatch.delenv("RETRO_PORT", raising=False)
    monkeypatch.setenv("NSUI_PORT", "9001")
    assert env("PORT", "8080") == "9001"
    monkeypatch.setenv("RETRO_PORT", "9002")
    assert env("PORT", "8080") == "9002"
    monkeypatch.delenv("RETRO_PORT")
    monkeypatch.delenv("NSUI_PORT")
    assert env("PORT", "8080") == "8080"


def test_pages_carry_the_new_name(client):
    for path in ("/", "/fix"):
        assert "3DS Retro Injector" in client.get(path).text


# --- results page: download button and FBI Remote Install QR code -------------------------------


@pytest.fixture
def kept(tmp_path, monkeypatch):
    """Builds kept in a temporary output folder; returns that folder."""
    import dataclasses

    from nsui import builds

    out = tmp_path / "out"
    for module in (runner, builds):
        monkeypatch.setattr(module, "settings", dataclasses.replace(module.settings, output_dir=str(out)))
    return out


HTML = {"accept": "text/html,application/xhtml+xml"}


def test_browsers_get_a_page_with_download_and_qr(client, fake_tool, kept):
    rom = ("Some Game (USA).gba", synthetic_rom(), "application/octet-stream")
    r = client.post("/build", files={"rom": rom}, headers=HTML)
    assert r.status_code == 200 and "text/html" in r.headers["content-type"]
    assert "Saved to the output folder as <strong>Some Game (USA).cia" in r.text
    assert 'href="/builds/Some%20Game%20%28USA%29.cia"' in r.text
    assert "http://testserver/builds/Some%20Game%20%28USA%29.cia" in r.text
    file = client.get("/builds/Some Game (USA).cia")
    assert file.status_code == 200 and file.content == (kept / "Some Game (USA).cia").read_bytes()
    assert file.headers["content-length"] == str(len(file.content))
    qr = client.get("/qr/Some Game (USA).cia")
    assert qr.status_code == 200 and qr.headers["content-type"] == "image/svg+xml" and b"<svg" in qr.content


def test_qr_uses_the_public_url_when_set(client, fake_tool, kept, monkeypatch):
    import dataclasses

    from nsui import builds

    monkeypatch.setattr(
        builds, "settings", dataclasses.replace(builds.settings, public_url="http://192.0.2.7:8080/")
    )
    r = client.post("/build", files={"rom": ("g.gba", synthetic_rom(), "x")}, headers=HTML)
    assert "http://192.0.2.7:8080/builds/g.cia" in r.text


def test_without_an_output_folder_recent_builds_are_kept_in_the_data_volume(
    client, fake_tool, tmp_path, monkeypatch
):
    import dataclasses

    from nsui import builds

    monkeypatch.setattr(
        builds, "settings", dataclasses.replace(builds.settings, output_dir="", data_dir=str(tmp_path))
    )
    for i in range(builds.KEEP + 2):
        r = client.post("/build", files={"rom": (f"g{i}.gba", synthetic_rom(), "x")}, headers=HTML)
        assert "kept here for a while" in r.text
    assert len(list((tmp_path / "builds").glob("*.cia"))) == builds.KEEP
    assert client.get(f"/builds/g{builds.KEEP + 1}.cia").status_code == 200


@pytest.mark.parametrize(
    "name", ["../secret.cia", ".hidden.cia", "notes.txt", "x" * 90 + ".cia", "missing.cia"]
)
def test_only_kept_builds_can_be_downloaded(client, kept, name):
    kept.mkdir()
    (kept / ".hidden.cia").write_bytes(b"x")
    (kept / "notes.txt").write_bytes(b"x")
    assert client.get(f"/builds/{name}").status_code == 404
    assert client.get(f"/qr/{name}").status_code == 404


def test_scripts_still_get_the_file(client, fake_tool, kept):
    r = client.post("/build", files={"rom": ("g.gba", synthetic_rom(), "x")})
    assert r.headers["content-type"] == "application/octet-stream" and r.headers["x-saved-as"] == "g.cia"


def test_gba_settings_reach_the_title(client, monkeypatch):
    import cia_factory as f

    from nsui import cia, gba_footer

    title = f.cia([f.ncch(f.cbmd({}), code=f.gba_code())])
    monkeypatch.setattr(runner, "_build_cia", lambda *a, **k: ("game", title, "built"))
    data = {"gba_colour": "original", "ghosting": "light", "lid": "custom", "lid_custom": "Select+Start"}
    r = client.post("/build", files={"rom": ("g.gba", synthetic_rom(), "x")}, data=data)
    assert r.status_code == 200
    got = gba_footer.read(cia.read_ncch_file(cia._main(cia._parse(r.content))[1], ".code"))
    assert (
        got["ghosting"] == 0xC0
        and got["lid_buttons"] == 0x0C
        and got["curve"] == gba_footer.curve("original")
    )


@pytest.mark.parametrize(
    "data, message",
    [
        ({"gba_colour": "sepia"}, "Unknown colour"),
        ({"gba_brightness": "5"}, "10 to 100"),
        ({"lid": "custom"}, "Name the buttons"),
        ({"lid": "custom", "lid_custom": "L+Z"}, "Unknown button"),
    ],
)
def test_bad_gba_settings_are_refused(client, fake_tool, data, message):
    r = client.post("/build", files={"rom": ("g.gba", synthetic_rom(), "x")}, data=data)
    assert r.status_code == 400 and message in r.text


def test_builds_page_lists_and_deletes(client, kept):
    kept.mkdir()
    (kept / "Game A.cia").write_bytes(b"x" * 10)
    (kept / ".part.cia").write_bytes(b"x")
    page = client.get("/builds")
    assert page.status_code == 200 and "Game A.cia" in page.text and ".part.cia" not in page.text
    assert client.head("/builds/Game%20A.cia").status_code == 200
    r = client.post("/builds/Game%20A.cia/delete", follow_redirects=False)
    assert r.status_code == 303 and not (kept / "Game A.cia").exists()
    assert "Deleted Game A.cia" in client.get(r.headers["location"]).text
    assert client.post("/builds/Game%20A.cia/delete").status_code == 404
    assert client.post("/builds/..%2Fx.cia/delete").status_code == 404


def test_builds_page_ignores_odd_removed_names(client, kept):
    assert "<script>" not in client.get("/builds?removed=<script>.cia").text


def test_read_only_data_folder_says_how_to_fix_it():
    from nsui.config import writable_hint

    assert "/data" in writable_hint("docker") and "volume" in writable_hint("docker")
    assert "/var/lib/3ds-retro-injector" in writable_hint("aur")
    assert "LOCALAPPDATA" in writable_hint("windows")
    assert "RETRO_DATA_DIR" in writable_hint("source")


def test_static_links_change_with_the_files(client, tmp_path, monkeypatch):
    import hashlib

    from nsui import web

    page = client.get("/").text
    for name in ("style.css", "app.js"):
        digest = hashlib.sha256((web.HERE / "static" / name).read_bytes()).hexdigest()[:12]
        assert f"/static/{name}?v={digest}" in page
    # An edited file gets a new address (the hash is kept per modification time).
    static = tmp_path / "static"
    static.mkdir()
    (static / "style.css").write_text("a")
    monkeypatch.setattr(web, "HERE", tmp_path)
    first = web.asset("style.css")
    (static / "style.css").write_text("b")
    import os

    os.utime(static / "style.css", (1, 1))
    assert web.asset("style.css") != first
    assert web.asset("gone.css") == "/static/gone.css"


def test_hashed_files_are_cached_and_text_is_compressed(client):
    page = client.get("/", headers={"accept-encoding": "gzip"})
    assert page.headers.get("content-encoding") == "gzip"
    import re

    css = re.search(r'href="(/static/style\.css\?v=[0-9a-f]+)"', page.text).group(1)
    r = client.get(css, headers={"accept-encoding": "gzip"})
    assert "immutable" in r.headers["cache-control"] and r.headers.get("content-encoding") == "gzip"
    assert "immutable" not in client.get("/static/style.css").headers.get("cache-control", "")


def test_downloads_and_pictures_are_never_compressed(client, kept):
    from nsui import builds

    builds.keep("Game", b"\0" * 5000)
    r = client.get("/builds/Game.cia", headers={"accept-encoding": "gzip"})
    assert r.status_code == 200 and "content-encoding" not in r.headers
    assert int(r.headers["content-length"]) == 5000


def test_oversized_uploads_are_read_only_past_the_limit(client):
    big = b"\0" * (32 * 1024 * 1024 + 10)
    r = client.post("/build", files={"rom": ("g.gba", big, "x")})
    assert r.status_code == 400 and "32 MiB" in r.text


def test_build_page_says_when_storage_is_missing(client, monkeypatch):
    from nsui import first_run

    monkeypatch.setattr(first_run, "writable", lambda folder: "Read-only file system")
    page = client.get("/").text
    assert "The data folder can't be written" in page and 'href="/setup"' in page
    assert "Needs storage: see Setup" in page


def test_build_page_is_quiet_when_storage_is_fine(client):
    page = client.get("/").text
    assert "The data folder can't be written" not in page
