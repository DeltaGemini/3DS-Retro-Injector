"""The GBA sleep and reset patch, on made-up ROMs (header plus a few hand-encoded instructions)."""

import shutil
import struct
import subprocess
import sys
from pathlib import Path

import pytest
from make_test_roms import synthetic_rom

from nsui import gba_footer, gba_sleep, runner
from nsui.gba_sleep_code import CODE, IRQ

ROOT = Path(__file__).resolve().parent.parent
DEFAULT = gba_sleep.parse_combos("L+R+Select", "Select+Start", "L+R+Select+Start")


def _rom(size=0x40000, fill=0x00, style="thumb", value=0x03007FFC) -> bytes:
    """A made-up ROM: a branch to 0xC0, and code that installs an IRQ handler the usual ways."""
    rom = bytearray(synthetic_rom(size))
    rom[0xC0:] = bytes([fill]) * (size - 0xC0)
    struct.pack_into("<I", rom, 0, 0xEA00002E)  # b 0x080000C0
    if style == "thumb":
        # 0x200: ldr r0,[pc,#8] (-> 0x20C); ldr r1,[pc,#12] (-> 0x210); str r1,[r0]; bx lr
        struct.pack_into("<4H", rom, 0x200, 0x4802, 0x4903, 0x6001, 0x4770)
        struct.pack_into("<2I", rom, 0x20C, value, 0x03000100)
    elif style == "arm":
        # 0x300: ldr r2,[pc,#4] (-> 0x30C); ldr r3,[pc,#4] (-> 0x310); str r3,[r2]; bx lr
        struct.pack_into("<4I", rom, 0x300, 0xE59F2004, 0xE59F3004, 0xE5823000, 0xE12FFF1E)
        struct.pack_into("<2I", rom, 0x30C, value, 0x03000100)
    elif style == "load-only":
        # 0x200: ldr r0,[pc,#8]; ldr r1,[r0] (reads the vector, never stores it)
        struct.pack_into("<4H", rom, 0x200, 0x4802, 0x6801, 0x4770, 0)
        struct.pack_into("<I", rom, 0x20C, value)
    elif style == "data":
        struct.pack_into("<I", rom, 0x20000, value)  # the value, but nothing loads it
    return bytes(rom)


def _params(rom: bytes, at: int):
    return struct.unpack_from("<4I", rom, at)


def _entry_target(rom: bytes) -> int:
    (branch,) = struct.unpack_from("<I", rom, 0)
    assert branch >> 24 == 0xEA
    offset = branch & 0xFFFFFF
    offset -= (offset & 0x800000) << 1
    return 8 + offset * 4


@pytest.mark.parametrize("style,literal", [("thumb", 0x20C), ("arm", 0x30C)])
def test_patch_redirects_vector_and_hooks_entry(style, literal):
    rom = _rom(style=style)
    out, note = gba_sleep.patch(rom, DEFAULT)
    assert len(out) == len(rom)  # fits in the trailing padding
    at = len(rom) - len(CODE)
    assert out[at + 0x10 :] == CODE[0x10:]
    assert _params(out, at) == (0x080000C0, 0x304, 0x00C, 0x30C)
    assert _entry_target(out) == at + gba_sleep.ENTRY
    assert struct.unpack_from("<I", out, literal)[0] == 0x03007FF4
    assert struct.unpack_from("<I", out, literal + 4)[0] == 0x03000100  # the handler literal is untouched
    assert out[0xA0:0xBE] == rom[0xA0:0xBE]
    assert out[0xBD] == gba_sleep.header_checksum(out)
    changed = [i for i in range(len(rom)) if rom[i] != out[i]]
    assert all(i < 4 or literal <= i < literal + 4 or i >= at for i in changed)
    assert "sleep L+R+Select, wake Select+Start, reset L+R+Select+Start" in note


def test_mirror_address_redirected_to_mirror():
    out, _ = gba_sleep.patch(_rom(value=0x03FFFFFC), DEFAULT)
    assert struct.unpack_from("<I", out, 0x20C)[0] == 0x03FFFFF4


def test_every_loaded_literal_redirected_but_not_plain_data():
    rom = bytearray(_rom(style="thumb"))
    # A second function that only reads the vector, and a stray data word with the same value.
    struct.pack_into("<4H", rom, 0x400, 0x4802, 0x6801, 0x4770, 0)
    struct.pack_into("<I", rom, 0x40C, 0x03007FFC)
    struct.pack_into("<I", rom, 0x30000, 0x03007FFC)
    out, note = gba_sleep.patch(bytes(rom), DEFAULT)
    assert struct.unpack_from("<I", out, 0x40C)[0] == 0x03007FF4
    assert struct.unpack_from("<I", out, 0x30000)[0] == 0x03007FFC
    assert "2 hook points" in note


@pytest.mark.parametrize("style", ["load-only", "data", "none"])
def test_no_install_found_means_no_patch(style):
    rom = _rom(style=style)
    with pytest.raises(gba_sleep.SleepPatchError, match="no safe place"):
        gba_sleep.patch(rom, DEFAULT)
    out, note = gba_sleep.apply_to_rom(rom, DEFAULT)
    assert out == rom and "skipped: no safe place" in note


def test_entry_must_be_a_branch():
    rom = bytearray(_rom())
    struct.pack_into("<I", rom, 0, 0xE3A00000)
    with pytest.raises(gba_sleep.SleepPatchError, match="plain branch"):
        gba_sleep.patch(bytes(rom), DEFAULT)


def test_already_patched():
    out, _ = gba_sleep.patch(_rom(), DEFAULT)
    with pytest.raises(gba_sleep.SleepPatchError, match="already"):
        gba_sleep.patch(out, DEFAULT)


def test_trimmed_rom_is_appended():
    rom = _rom(size=0x400, fill=0x11)
    out, _ = gba_sleep.patch(rom, DEFAULT)
    at = 0x400
    assert [i for i in range(4, at) if rom[i] != out[i]] == [0x20C]  # low byte of the literal: 7FFC -> 7FF4
    assert len(out) == at + len(CODE) and out[at + 0x10 :] == CODE[0x10:]
    assert _entry_target(out) == at + 0x10


def test_odd_sized_rom_appended_word_aligned():
    rom = _rom(size=0x400, fill=0x11) + b"\x22"
    out, _ = gba_sleep.patch(rom, DEFAULT)
    assert out[0x401:0x404] == b"\xff\xff\xff" and out[0x404 + 0x10 :] == CODE[0x10:]


def test_full_rom_has_no_room():
    rom = bytearray(_rom(size=0x400, fill=0x11))
    rom += b"\x11" * ((16 << 20) - len(rom))  # 16 MiB, no padding: must not grow past 16 MiB
    with pytest.raises(gba_sleep.SleepPatchError, match="no free space"):
        gba_sleep.patch(bytes(rom), DEFAULT)


def test_padding_margin_respected():
    rom = bytearray(_rom(size=0x1000, fill=0x11))
    rom[-(len(CODE) + 0x40) :] = b"\xff" * (len(CODE) + 0x40)  # too little padding: append instead
    out, _ = gba_sleep.patch(bytes(rom), DEFAULT)
    assert len(out) == 0x1000 + len(CODE)


def test_negative_branch_entry_decoded():
    rom = bytearray(_rom())
    struct.pack_into("<I", rom, 0, 0xEAFFFFFE)  # b . (to itself)
    out, _ = gba_sleep.patch(bytes(rom), DEFAULT)
    assert _params(out, len(rom) - len(CODE))[0] == 0x08000000


@pytest.mark.parametrize(
    "combo,message",
    [
        (("L", "Select+Start", ""), "at least two"),
        (("L+R+Select", "", ""), "wake the game"),
        (("L+R+Select", "L+Select", ""), "not in the sleep"),
        (("L+R+Select", "Start", "L+R"), "not in the sleep"),
        (("L+R+Select", "Start", "A"), "at least two"),
        (("L+R+Select", "Start", "L+Z"), "Unknown button"),
    ],
)
def test_combo_rules(combo, message):
    with pytest.raises(gba_sleep.SleepPatchError, match=message):
        gba_sleep.parse_combos(*combo)


def test_reset_can_be_off():
    combos = gba_sleep.parse_combos("L+R+Select", "Start", "")
    assert combos.reset == 0 and "reset off" in combos.describe()
    out, _ = gba_sleep.patch(_rom(), combos)
    assert _params(out, len(out) - len(CODE))[3] == 0


def test_code_layout():
    assert len(CODE) % 4 == 0 and IRQ % 4 == 0
    assert CODE[:0x10] == bytes(0x10)  # parameter words, filled by the patcher
    assert struct.unpack_from("<I", CODE, 0x10)[0] == 0xE92D0003  # push {r0, r1}: the entry stub


@pytest.mark.skipif(not shutil.which("arm-none-eabi-as"), reason="arm-none-eabi binutils not installed")
def test_committed_code_matches_source():
    done = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "build_gba_sleep.py"), "--check"],
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0, done.stdout + done.stderr


# Through the build: the fake gba2cia reports the size of the ROM it was given (INPUT=n).


def _gba(**kw) -> runner.Upload:
    return runner.Upload("game.gba", _rom(size=0x400, fill=0x11, **kw))


def test_build_applies_patch(fake_tool):
    opts = runner.Options(engine="gba2cia", sleep_patch=True)
    _stem, cia, log = runner.build_cia(_gba(), opts, None, None, None)
    assert b"INPUT=%d" % (0x400 + len(CODE)) in cia
    assert log.startswith("Sleep and reset patch: sleep L+R+Select")


def test_build_without_hook_continues(fake_tool):
    opts = runner.Options(engine="gba2cia", sleep_patch=True)
    _stem, cia, log = runner.build_cia(_gba(style="none"), opts, None, None, None)
    assert b"INPUT=1024" in cia and "skipped: no safe place" in log


def test_build_off_by_default(fake_tool):
    _stem, cia, log = runner.build_cia(_gba(), runner.Options(engine="gba2cia"), None, None, None)
    assert b"INPUT=1024" in cia and "Sleep" not in log


def test_build_with_patch_file_skips(fake_tool):
    opts = runner.Options(engine="gba2cia", sleep_patch=True)
    ips = runner.Upload("hack.ips", b"PATCHEOF")
    _stem, cia, log = runner.build_cia(_gba(), opts, ips, None, None)
    assert b"INPUT=1024" in cia and "ROM-hack patch" in log


def test_bad_combo_rejected():
    opts = runner.Options(sleep_patch=True, wake_combo="L+R")
    with pytest.raises(runner.BuildError, match="not in the sleep"):
        opts.validate()
    runner.Options(sleep_patch=False, wake_combo="L+R").validate()  # ignored when off


def test_lid_follows_sleep_combo():
    on = runner.Options(sleep_patch=True, sleep_combo="L+R+Start", wake_combo="Select")
    assert runner._gba_settings(on).lid_buttons == gba_footer.parse_buttons("L+R+Start")
    assert runner._gba_settings(runner.Options()).lid_buttons is None
    chosen = runner.Options(sleep_patch=True, lid="none")
    assert runner._gba_settings(chosen).lid_buttons == 0


def test_form_fields(client, fake_tool):
    files = {"rom": ("game.gba", _gba().data)}
    data = {"engine": "gba2cia", "sleep_patch": "1", "reset_combo": ""}
    r = client.post("/build", files=files, data=data)
    assert r.status_code == 200 and b"INPUT=%d" % (0x400 + len(CODE)) in r.content
    r = client.post("/build", files=files, data={**data, "wake_combo": "L"}, headers={"accept": "text/html"})
    assert r.status_code == 400 and "not in the sleep" in r.text
    assert 'name="sleep_patch"' in client.get("/").text
