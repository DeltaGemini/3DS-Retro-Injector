import os
import struct

import cia_factory as f
import pytest

from nsui import banner_fix, cia, lz11
from nsui.banner_fix import LOCALES


def models(banner: bytes) -> dict[int, bytes]:
    parsed = banner_fix._parse(banner)
    return {slot: lz11.decompress(raw) for slot, raw in parsed.regions.items()}


def tags(model: bytes) -> list[str]:
    return [m.decode() for m in banner_fix.TAG.findall(model)]


def verify_cia(data: bytes) -> tuple[bytes, bytes]:
    """Check every hash and size a banner swap must keep right. Returns (ncch, romfs)."""
    c = cia._parse(data)
    head, _count = cia._tmd_layout(c.tmd)
    info, first = head + 0xC4, head + 0xC4 + 64 * 0x24
    assert c.tmd[head + 0xA4 : head + 0xC4] == f.sha(bytes(c.tmd[info:first]))
    for i in range(64):
        start, n = struct.unpack_from(">HH", c.tmd, info + i * 0x24)
        if n:
            records = bytes(c.tmd[first + start * 0x30 : first + (start + n) * 0x30])
            assert c.tmd[info + i * 0x24 + 4 : info + (i + 1) * 0x24] == f.sha(records)
    for chunk, pos, size in cia._content_slices(c):
        assert c.tmd[chunk.at + 0x10 : chunk.at + 0x30] == f.sha(c.contents[pos : pos + size])
    assert struct.unpack_from("<Q", data, 0x18)[0] == len(c.contents)
    _chunk, ncch = cia._main(c)
    assert struct.unpack_from("<I", ncch, 0x104)[0] * 0x200 == len(ncch)
    eo, es, eh = (v * 0x200 for v in struct.unpack_from("<III", ncch, 0x1A0))
    exefs = ncch[eo : eo + es]
    assert ncch[0x1C0:0x1E0] == f.sha(exefs[:eh])
    for i, (_name, off, size) in enumerate(cia._exefs_files(exefs)):
        assert exefs[0x200 - (i + 1) * 0x20 : 0x200 - i * 0x20] == f.sha(
            exefs[0x200 + off : 0x200 + off + size]
        )
    ro, rs = (v * 0x200 for v in struct.unpack_from("<II", ncch, 0x1B0))
    assert ro >= eo + es
    return ncch, ncch[ro : ro + rs]


# --- LZ11 -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"a",
        b"abcabcabcabc" * 50,
        bytes(70000),  # long runs: the 4-byte length form
        bytes(300) + b"x" + bytes(300),  # the 3-byte length form
        os.urandom(5000),
        f.plate_model() * 3,
    ],
)
def test_lz11_round_trip(data):
    packed = lz11.compress(data)
    assert len(packed) % 4 == 0
    assert lz11.decompress(packed) == data


def test_lz11_compresses_repetitive_data():
    assert len(lz11.compress(bytes(10000))) < 200


@pytest.mark.parametrize("bad", [b"", b"\x10\x00\x00\x00", b"\x11\x10\x00\x00\xff"])
def test_lz11_refuses_damaged_data(bad):
    with pytest.raises(lz11.LZ11Error):
        lz11.decompress(bad)


# --- banner -----------------------------------------------------------------------------------


def test_every_slot_gets_its_own_tag():
    broken = f.nsui_v28_banner()
    fixed, report = banner_fix.fix_banner(broken)
    assert report.changed and report.plates == 13 and not report.filled
    assert report.retagged == [c for c in LOCALES if c != "USA_EN"]
    for slot, model in models(fixed).items():
        assert tags(model) == [LOCALES[slot], LOCALES[slot]]
    before, after = banner_fix._parse(broken), banner_fix._parse(fixed)
    assert after.common == before.common and after.cwav == before.cwav
    assert after.regions[LOCALES.index("USA_EN")] == before.regions[LOCALES.index("USA_EN")]


def test_fixing_twice_changes_nothing():
    fixed, _ = banner_fix.fix_banner(f.nsui_v28_banner())
    again, report = banner_fix.fix_banner(fixed)
    assert again == fixed and not report.changed
    assert "already shows" in report.summary()


def test_missing_languages_get_a_plate_of_the_same_language():
    us_only = f.cbmd({LOCALES.index(c): f.plate_model(c) for c in ("USA_EN", "USA_FR", "USA_SP", "USA_PO")})
    fixed, report = banner_fix.fix_banner(us_only)
    assert len(report.filled) == 9 and not report.retagged
    got = models(fixed)
    assert sorted(got) == list(range(13))
    assert all(tags(got[slot]) == [code, code] for slot, code in enumerate(LOCALES))
    # EUR French was copied from the US French plate, not the English one
    assert got[LOCALES.index("EUR_FR")] == f.plate_model("USA_FR").replace(b"USA_FR", b"EUR_FR")


def test_material_names_are_not_language_tags():
    official = f.cbmd({slot: f.material_model(code) for slot, code in enumerate(LOCALES)})
    fixed, report = banner_fix.fix_banner(official)
    assert fixed == official and not report.changed and report.plates == 13


def test_banner_without_plates_is_left_alone():
    gbc = f.cbmd({slot: f.texture_model() for slot in range(13)})
    fixed, report = banner_fix.fix_banner(gbc)
    assert fixed == gbc and report.plates == 0 and "nothing to fix" in report.summary()


def test_slot_that_is_not_a_plate_is_left_alone():
    regions = {slot: f.plate_model("USA_EN") for slot in range(13)}
    regions[LOCALES.index("JPN_JP")] = f.texture_model()
    fixed, report = banner_fix.fix_banner(f.cbmd(regions))
    assert "JPN_JP" not in report.retagged
    assert models(fixed)[LOCALES.index("JPN_JP")] == f.texture_model()


@pytest.mark.parametrize("bad", [b"", b"NOPE" + bytes(0x100), b"CBMD" + bytes(0x84)])
def test_not_a_banner_is_refused(bad):
    with pytest.raises(banner_fix.BannerError):
        banner_fix.fix_banner(bad)


# --- CIA ----------------------------------------------------------------------------------------


def test_fix_cia_keeps_everything_but_the_banner():
    manual = b"MANUAL" + bytes(0x3FA)
    broken = f.cia([f.ncch(f.nsui_v28_banner()), manual], meta=b"META" + bytes(0x3FC))
    ncch0, romfs0 = verify_cia(broken)
    fixed, report = banner_fix.fix_cia(broken)
    assert report.changed and len(report.retagged) == 12
    ncch1, romfs1 = verify_cia(fixed)
    assert romfs1 == romfs0
    assert ncch1[0x200:0xA00] == ncch0[0x200:0xA00]  # exheader
    old, new = cia._parse(broken), cia._parse(fixed)
    assert (new.cert, new.ticket, new.meta) == (old.cert, old.ticket, old.meta)
    assert new.contents.endswith(manual)
    banner = cia.read_banner(fixed)
    assert all(tags(m) == [LOCALES[s]] * 2 for s, m in models(banner).items())
    assert banner_fix.fix_cia(fixed)[1].changed is False


def test_fix_cia_returns_the_same_bytes_when_nothing_to_fix():
    good = f.cia([f.ncch(f.cbmd({s: f.material_model(c) for s, c in enumerate(LOCALES)}))])
    fixed, report = banner_fix.fix_cia(good)
    assert fixed is good and not report.changed


def test_bigger_banner_moves_the_romfs():
    romfs = b"IVFC" + os.urandom(0x2FFC)
    original = f.ncch(f.nsui_v28_banner(), romfs=romfs)
    big = f.nsui_v28_banner() + os.urandom(0x5000)
    moved = cia.replace_ncch_banner(original, big)
    ncch, got_romfs = verify_cia(f.cia([moved]))
    assert got_romfs == romfs and cia.read_ncch_banner(ncch) == big
    assert struct.unpack_from("<I", moved, 0x1B0)[0] * 0x200 % 0x1000 == 0


def test_encrypted_titles_are_refused():
    with pytest.raises(cia.CiaError, match="encrypted"):
        banner_fix.fix_cia(f.cia([f.ncch(f.nsui_v28_banner(), encrypted=True)]))
    with pytest.raises(cia.CiaError, match="encrypted"):
        banner_fix.fix_cia(f.cia([f.ncch(f.nsui_v28_banner())], encrypted_content=True))


@pytest.mark.parametrize("bad", [b"", b"not a cia at all" * 10, bytes(0x3000)])
def test_not_a_cia_is_refused(bad):
    with pytest.raises(cia.CiaError):
        banner_fix.fix_cia(bad)


def test_truncated_cia_is_refused():
    data = f.cia([f.ncch(f.nsui_v28_banner())])
    with pytest.raises(cia.CiaError, match="truncated"):
        banner_fix.fix_cia(data[: len(data) // 2])


def test_built_titles_never_fail_on_the_fixer():
    data, note = banner_fix.fix_built_cia(b"not a cia")
    assert data == b"not a cia" and "skipped" in note
    fixed, note = banner_fix.fix_built_cia(f.cia([f.ncch(f.nsui_v28_banner())]))
    assert "Fixed the banner" in note
    verify_cia(fixed)
