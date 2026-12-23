import cia_factory as f
import pytest
from test_banner_fix import verify_cia

from nsui import cia, gba_footer
from nsui.gba_footer import Settings


def _title(**kw) -> bytes:
    return f.cia([f.ncch(f.cbmd({}), code=f.gba_code(**kw))])


def _settings(data: bytes) -> dict:
    return gba_footer.read(cia.read_ncch_file(cia._main(cia._parse(data))[1], ".code"))


@pytest.mark.parametrize("text, mask", [("L+R+Select", 0x304), ("select r l", 0x304), ("A B", 3), ("", 0)])
def test_buttons_are_parsed(text, mask):
    assert gba_footer.parse_buttons(text) == mask


def test_unknown_buttons_are_refused():
    with pytest.raises(gba_footer.FooterError, match="X"):
        gba_footer.parse_buttons("L+X")


def test_buttons_read_back_in_a_fixed_order():
    assert gba_footer.describe_buttons(0x304) == "L+R+Select" and gba_footer.describe_buttons(0) == "none"


def test_curves():
    vivid, sp, orig = (gba_footer.curve(c) for c in ("vivid", "sp", "original"))
    assert vivid[::3] == bytes(range(256))
    assert orig[255 * 3] == 178 and orig[100 * 3] == 70
    assert sp[0] == 0 and sp[255 * 3] == 255 and sp[128 * 3] < 128  # darker mid-tones, same ends
    assert all(sp[i * 3] <= sp[(i + 1) * 3] for i in range(255))
    half = gba_footer.curve("vivid", 50)
    assert half[255 * 3] == 128
    for bad in (("keep", 100), ("vivid", 5), ("vivid", 101)):
        with pytest.raises(gba_footer.FooterError):
            gba_footer.curve(*bad)


def test_settings_are_written_in_place_and_hashes_stay_right():
    data = _title()
    out, note = gba_footer.apply_to_built_cia(data, Settings("sp", 90, "nintendo", 0x304))
    assert (
        note == "GBA settings: colour GBA SP screen at 90%; ghosting nintendo; lid-close buttons L+R+Select."
    )
    verify_cia(out)
    got = _settings(out)
    assert (
        got["ghosting"] == 0x80 and got["lid_buttons"] == 0x304 and got["curve"] == gba_footer.curve("sp", 90)
    )
    assert len(out) == len(data)
    old_code = cia.read_ncch_file(cia._main(cia._parse(data))[1], ".code")
    new_code = cia.read_ncch_file(cia._main(cia._parse(out))[1], ".code")
    assert new_code[:0x4000] == old_code[:0x4000]  # the ROM is untouched


def test_keep_leaves_each_setting_alone():
    data = _title(ghosting=0xC0, lid=0x0C)
    out, _ = gba_footer.apply_to_built_cia(data, Settings(colour="original"))
    got = _settings(out)
    assert got["ghosting"] == 0xC0 and got["lid_buttons"] == 0x0C
    assert gba_footer.apply_to_built_cia(data, Settings()) == (data, "")


def test_lid_buttons_can_be_cleared():
    out, note = gba_footer.apply_to_built_cia(_title(lid=0x304), Settings(lid_buttons=0))
    assert _settings(out)["lid_buttons"] == 0 and "lid-close buttons none" in note


def test_asking_for_what_is_already_there_changes_nothing():
    data = _title(ghosting=0xFF)
    assert gba_footer.apply_to_built_cia(data, Settings(colour="vivid", ghosting="off")) == (
        data,
        "GBA settings: already as asked.",
    )


@pytest.mark.parametrize(
    "title",
    [
        lambda: f.cia([f.ncch(f.cbmd({}))]),  # .code without a GBA footer
        lambda: f.cia([f.ncch(f.cbmd({}), code=f.gba_code(), compressed_code=True)]),
    ],
)
def test_other_titles_are_skipped_not_broken(title):
    data = title()
    out, note = gba_footer.apply_to_built_cia(data, Settings(colour="sp"))
    assert out is data and note == "GBA settings skipped: not a GBA Virtual Console title."


def test_never_fails_a_build():
    out, note = gba_footer.apply_to_built_cia(b"junk", Settings(colour="sp"))
    assert out == b"junk" and note.startswith("GBA settings skipped")
