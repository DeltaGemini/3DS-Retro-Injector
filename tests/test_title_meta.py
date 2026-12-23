import struct

import cia_factory as f
import pytest
from test_banner_fix import verify_cia

from nsui import cia, title_meta


def built(flags: int = 0x0191) -> bytes:
    data = f.cia([f.ncch(f.cbmd({}, common=f.cgfx()))])

    def with_flags(smdh: bytes) -> bytes:
        out = bytearray(smdh)
        struct.pack_into("<I", out, 0x2028, flags)
        return bytes(out)

    return cia.replace_exefs_file(data, "icon", with_flags)


def smdh_flags(data: bytes) -> int:
    ncch = cia._main(cia._parse(data))[1]
    return struct.unpack_from("<I", cia.read_ncch_file(ncch, "icon"), 0x2028)[0]


@pytest.mark.parametrize(
    ("text", "value"), [("", None), ("1.0.0", 1 << 10), ("1.2", 1 << 10 | 2 << 4), ("63.63.15", 0xFFFF)]
)
def test_versions(text, value):
    assert title_meta.parse_version(text) == value
    if value is not None:
        assert title_meta.show_version(value) == (text if text.count(".") == 2 else text + ".0")


@pytest.mark.parametrize("text", ["1", "a.b.c", "64.0.0", "1.64.0", "1.0.16", "1.0.0-1", "1.0.0a", "-1.0"])
def test_bad_versions(text):
    with pytest.raises(title_meta.TitleMetaError):
        title_meta.parse_version(text)


def test_version_and_activity_log():
    data = built()
    assert title_meta.read_version(data) == 0 and smdh_flags(data) & 0x100
    out, note = title_meta.apply(data, title_meta.parse_version("2.1.3"), True)
    assert title_meta.show_version(title_meta.read_version(out)) == "2.1.3"
    assert smdh_flags(out) == 0x0091
    assert "Activity Log" in note and "2.1.3" in note
    verify_cia(out)


def test_nothing_asked_changes_nothing():
    data = built()
    assert title_meta.apply(data, None, False) == (data, "")


def test_a_bad_cia_never_fails_the_build():
    out, note = title_meta.apply(b"not a cia" * 10, 5, True)
    assert out == b"not a cia" * 10 and "Could not" in note
