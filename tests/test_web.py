from conftest import FAKE_GOOMBA
from make_test_roms import synthetic_gb, synthetic_rom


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
    monkeypatch.setattr(goomba, "get_goomba", goomba.get_goomba)  # use the real one
    monkeypatch.setattr(goomba.tempfile, "gettempdir", lambda: str(fake_tool.parent / "empty"))
    (fake_tool.parent / "empty").mkdir()
    r = post(client, rom=synthetic_gb(), name="g.gb")
    assert r.status_code == 400 and "RETRO_GOOMBA_PATH" in r.text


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


def test_banner_sound_is_passed_on(client, fake_tool):
    files = {
        "rom": ("g.gba", synthetic_rom(), "application/octet-stream"),
        "sound": ("jingle.wav", _wav(), "audio/wav"),
    }
    r = client.post("/build", files=files, data={})
    assert r.status_code == 200 and b"--banner-sound" in r.content


def test_banner_sound_must_be_wav(client, fake_tool):
    files = {
        "rom": ("g.gba", synthetic_rom(), "application/octet-stream"),
        "sound": ("jingle.mp3", b"x" * 100, "audio/mpeg"),
    }
    r = client.post("/build", files=files, data={})
    assert r.status_code == 400 and "banner sound must be one of" in r.text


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
