import io
import math
import random
import struct
import wave

import cia_factory as f
import pytest
from test_banner_fix import verify_cia

from nsui import banner_look, bcwav, cbmd, cgfx, cia, lz11, texture

RED = (220, 40, 60)
GREEN = (30, 180, 90)

# --- texture codecs --------------------------------------------------------------------------


def _pixels(w: int, h: int, seed: int = 1) -> list:
    rng = random.Random(seed)
    return [
        (rng.randrange(256), rng.randrange(256), rng.randrange(256), rng.randrange(256)) for _ in range(w * h)
    ]


@pytest.mark.parametrize(
    "fmt", ["RGBA8", "RGB8", "RGB565", "RGBA5551", "RGBA4", "LA8", "L8", "A8", "LA4", "L4", "A4"]
)
def test_plain_formats_round_trip_exactly(fmt):
    stored = texture.encode_level(_pixels(16, 8), fmt, 16, 8)
    assert len(stored) == texture.level_size(fmt, 16, 8)
    again = texture.encode_level(texture.decode_level(stored, fmt, 16, 8), fmt, 16, 8)
    assert again == stored


def test_tiles_use_morton_order():
    px = [(0, 0, 0, 255)] * 64
    px[1 * 8 + 0] = (255, 255, 255, 255)  # x=0, y=1: second in Z order
    stored = texture.encode_level(px, "L8", 8, 8)
    assert stored[:3] == bytes((0, 0, 255))


@pytest.mark.parametrize("fmt", ["ETC1", "ETC1A4"])
def test_etc1_keeps_flat_colours_and_gradients_close(fmt):
    flat = [(200, 120, 40, 255)] * 64
    out = texture.decode_level(texture.encode_level(flat, fmt, 8, 8), fmt, 8, 8)
    assert max(abs(a - b) for p, q in zip(flat, out) for a, b in zip(p, q)) <= 8
    ramp = [(x * 30, y * 30, 128, 255) for y in range(8) for x in range(8)]
    out = texture.decode_level(texture.encode_level(ramp, fmt, 8, 8), fmt, 8, 8)
    assert max(abs(a - b) for p, q in zip(ramp, out) for a, b in zip(p[:3], q[:3])) <= 40


def test_mipmaps_are_rebuilt_to_the_stored_size():
    data = texture.encode_with_mipmaps(_pixels(32, 32), "RGBA8", 32, 32, 3)
    assert len(data) == texture.levels_size("RGBA8", 32, 32, 3) == 4 * (32 * 32 + 16 * 16 + 8 * 8)


def test_short_or_unknown_textures_are_refused():
    with pytest.raises(texture.TextureError):
        texture.decode_level(bytes(10), "RGBA8", 8, 8)
    with pytest.raises(texture.TextureError):
        texture.decode_level(bytes(512), "HILO8", 8, 8)


# --- recolouring -------------------------------------------------------------------------------


def test_overlay_puts_the_colour_on_the_typical_shade_and_keeps_black_white_and_alpha():
    px = [(128, 128, 128, 255)] * 10 + [(0, 0, 0, 255), (255, 255, 255, 255), (128, 128, 128, 0)]
    out = banner_look.recolour(px, RED)
    assert all(abs(a - b) <= 2 for a, b in zip(out[0][:3], RED))
    assert out[10] == (0, 0, 0, 255) and out[11] == (255, 255, 255, 255)
    assert out[12] == (128, 128, 128, 0)  # invisible pixels are not touched


def test_overlay_keeps_shading():
    px = [(90, 90, 90, 255)] * 10 + [(60, 60, 60, 255)]
    out = banner_look.recolour(px, (100, 150, 200))
    assert sum(out[-1][:3]) < sum(out[0][:3])  # the darker edge stays darker


def _framed(w=64, h=64, ring=(126, 100, 197)) -> list:
    """A picture inside a uniform 3-pixel frame, on a transparent background."""
    px = []
    for y in range(h):
        for x in range(w):
            if x < 2 or y < 2 or x >= w - 2 or y >= h - 2:
                px.append((0, 0, 0, 0))
            elif x < 5 or y < 5 or x >= w - 5 or y >= h - 5:
                px.append((*ring, 255))
            else:
                px.append(((x * 37) % 256, (y * 53) % 256, 90, 255))
    return px


def test_ring_mask_finds_the_frame_round_the_picture():
    px = _framed()
    mask = banner_look.ring_mask(px, 64, 64)
    assert mask is not None
    assert all(mask[i] == (px[i][:3] == (126, 100, 197)) for i in range(len(px)))


def test_ring_mask_leaves_device_faces_and_artwork_alone():
    px = _framed()
    for y in range(2, 62):  # edges of many colours: not a frame
        px[y * 64 + 2] = ((y * 40) % 256, 0, 0, 255)
    assert banner_look.ring_mask(px, 64, 64) is None
    opaque = [(50, 50, 50, 255)] * (32 * 32)  # no transparency at all
    assert banner_look.ring_mask(opaque, 32, 32) is None


def _gba_console_model() -> bytes:
    grey = [(128, 128, 128, 255)] * (16 * 16)
    return f.cgfx([("AGB_Mat0", "RGB565", 16, 16, 1, grey), ("COMMON1", "RGBA8", 64, 64, 2, _framed())],
                  {"MAT_CART": (50, 50, 50), "MAT_COMMON1": (255, 255, 255)})  # fmt: skip


def _vc_model() -> bytes:
    grey = [(160, 160, 160, 255)] * (16 * 16)
    return f.cgfx([("COMMON1", "RGBA8", 64, 64, 1, _framed()), ("COMMON3", "ETC1", 16, 16, 1, grey)])


def _first_level(model: bytes, name: str) -> list:
    t = {t.name: t for t in cgfx.textures(model)}[name]
    return texture.decode_level(model[t.data_at :], t.fmt, t.width, t.height)


def test_reader_finds_textures_and_materials():
    model = _gba_console_model()
    names = [(t.name, t.fmt, t.width, t.levels) for t in cgfx.textures(model)]
    assert names == [("AGB_Mat0", "RGB565", 16, 1), ("COMMON1", "RGBA8", 64, 2)]
    mats = cgfx.materials(model)
    assert set(mats) == {"MAT_CART", "MAT_COMMON1"}
    assert cgfx.diffuse(model, mats["MAT_CART"]) == (50, 50, 50)


def test_gba_console_gets_frame_and_cart_colours():
    model = _gba_console_model()
    out, report = banner_look.recolour_model(model, "gba", RED, GREEN)
    assert len(out) == len(model) and report.changed and not report.missing
    body = _first_level(out, "AGB_Mat0")[0]
    assert all(abs(a - b) <= 8 for a, b in zip(body[:3], RED))
    assert cgfx.diffuse(out, cgfx.materials(out)["MAT_CART"]) == GREEN
    assert cgfx.diffuse(out, cgfx.materials(out)["MAT_COMMON1"]) == (255, 255, 255)
    ring = _first_level(out, "COMMON1")[3 * 64 + 3]
    assert all(abs(a - b) <= 8 for a, b in zip(ring[:3], RED))
    assert _first_level(out, "COMMON1")[32 * 64 + 32] == _first_level(model, "COMMON1")[32 * 64 + 32]


def test_shell_is_the_cartridge_on_game_boy_and_the_frame_elsewhere():
    model = _vc_model()
    gb, report = banner_look.recolour_model(model, "gb", None, GREEN)
    assert "cartridge colour" in report.summary() and not report.missing
    assert all(abs(a - b) <= 12 for a, b in zip(_first_level(gb, "COMMON3")[0][:3], GREEN))
    snes, report = banner_look.recolour_model(model, "snes", None, GREEN)
    assert snes == model and "no cartridge to colour" in report.summary()
    snes, report = banner_look.recolour_model(model, "snes", RED, None)
    assert all(abs(a - b) <= 12 for a, b in zip(_first_level(snes, "COMMON3")[0][:3], RED))


def test_banner_without_known_parts_is_left_alone():
    model = f.cgfx([("SOMETHING", "RGBA4", 16, 16, 1, [(1, 2, 3, 255)] * 256)])
    out, report = banner_look.recolour_model(model, "gba", RED, GREEN)
    assert out == model and not report.changed and len(report.missing) == 2


@pytest.mark.parametrize("text, rgb", [("#ff8000", (255, 128, 0)), ("00ff00", (0, 255, 0)), ("", None)])
def test_colours_are_parsed(text, rgb):
    assert banner_look.parse_colour(text) == rgb


@pytest.mark.parametrize("text", ["red", "#fff", "#12345g", "#1234567"])
def test_bad_colours_are_refused(text):
    with pytest.raises(banner_look.LookError):
        banner_look.parse_colour(text)


# --- sound ----------------------------------------------------------------------------------


def _wav(seconds: float, rate: int = 22050, channels: int = 1, width: int = 2) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(width)
        w.setframerate(rate)
        frames = bytearray()
        for i in range(int(rate * seconds)):
            v = int(8000 * math.sin(i / 20))
            sample = {1: bytes(((v >> 8) + 128,)), 2: struct.pack("<h", v), 3: struct.pack("<i", v << 8)[:3],
                      4: struct.pack("<i", v << 16)}[width]  # fmt: skip
            frames += sample * channels
        w.writeframes(bytes(frames))
    return buf.getvalue()


def test_bcwav_round_trips():
    left, right = [1, -2, 3, 32767], [-32768, 5, 6, 7]
    data = bcwav.build(32000, [left, right])
    assert data[:4] == b"CWAV" and struct.unpack_from("<I", data, 0x0C)[0] == len(data)
    assert bcwav.parse(data) == (32000, [left, right])


@pytest.mark.parametrize("width", [1, 2, 3, 4])
def test_sound_is_cut_to_three_seconds_in_stereo(width):
    data, seconds = bcwav.from_upload(_wav(5.0, width=width), ".wav")
    rate, channels = bcwav.parse(data)
    assert rate == 22050 and len(channels) == 2 and channels[0] == channels[1]
    assert seconds == pytest.approx(3.0, abs=0.001) and len(channels[0]) == 3 * 22050
    assert channels[0][-1] == 0  # faded out


def test_sound_starts_where_asked_and_keeps_what_is_left():
    data, seconds = bcwav.from_upload(_wav(4.0), ".wav", start=2.5)
    assert seconds == pytest.approx(1.5, abs=0.001)
    assert bcwav.parse(data)[1][0][0] == 0  # faded in


def test_high_rates_are_brought_down_to_48k():
    rate, channels = bcwav.parse(bcwav.from_upload(_wav(1.0, rate=96000, channels=2), ".wav")[0])
    assert rate == 48000 and len(channels[0]) == 48000


@pytest.mark.parametrize("start", [-1, 9.0])
def test_start_outside_the_sound_is_refused(start):
    with pytest.raises(bcwav.SoundError):
        bcwav.from_upload(_wav(1.0), ".wav", start)


def test_not_a_wav_is_refused():
    with pytest.raises(bcwav.SoundError):
        bcwav.from_upload(b"RIFF....nonsense", ".wav")


def test_other_formats_need_sox(monkeypatch):
    monkeypatch.setattr(bcwav.shutil, "which", lambda _name: None)
    with pytest.raises(bcwav.SoundError, match="sox"):
        bcwav.from_upload(b"ID3", ".mp3")


# --- whole titles ----------------------------------------------------------------------------


def _title(model: bytes) -> bytes:
    return f.cia([f.ncch(f.cbmd({}, common=model))])


def test_look_on_a_built_cia_keeps_every_hash_right():
    look = banner_look.sound_from_upload(_wav(4.0), "jingle.wav", 0.5)
    look.frame, look.cart = RED, GREEN
    data = _title(_gba_console_model())
    out, note = banner_look.apply_to_built_cia(data, "gba", look)
    assert "console/frame colour #dc283c" in note and "cartridge colour #1eb45a" in note
    assert "banner sound set (3.0 s from 0.5 s)" in note
    verify_cia(out)
    banner = cbmd.parse(cia.read_banner(out))
    assert banner.cwav == look.sound
    model = lz11.decompress(banner.common)
    assert cgfx.diffuse(model, cgfx.materials(model)["MAT_CART"]) == GREEN


def test_empty_look_changes_nothing():
    data = _title(_gba_console_model())
    assert banner_look.apply_to_built_cia(data, "gba", banner_look.Look()) == (data, "")


def test_look_never_fails_a_build():
    out, note = banner_look.apply_to_built_cia(b"not a cia", "gba", banner_look.Look(frame=RED))
    assert out == b"not a cia" and note.startswith("Banner look skipped")
