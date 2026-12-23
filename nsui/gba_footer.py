"""GBA Virtual Console settings: colour curve, LCD ghosting and the lid-close buttons.

AGB_FIRM runs a GBA title from ExeFS ``.code``: the ROM, then a settings block, then descriptors and a
``.CAA`` tail that points at them (3dbrew "3DS Virtual Console"; field names as documented by joemck's
agb_edit, MIT). Settings block, from its start:

    0x00  u32  0
    0x04  u32  ROM size
    0x08  u32  save type
    0x0C  u16  0xFFFF
    0x0E  u16  lid-close buttons: GBA KEYINPUT bits AGB_FIRM presses when the lid closes (0 = none)
    0x10  4 x u32  save chip timings
    0x20  u32  LCD ghosting, 1 (most) .. 255 (none)
    0x24  256 x 3 bytes  output curve: for each input level 0..255, the level shown per channel

Editing is in place (nothing changes size), so it works on titles from either engine.
"""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass

SETTINGS_SIZE = 0x324
SLEEP_AT, GHOSTING_AT, CURVE_AT = 0x0E, 0x20, 0x24

BUTTONS = {
    "A": 1 << 0, "B": 1 << 1, "SELECT": 1 << 2, "START": 1 << 3, "RIGHT": 1 << 4, "LEFT": 1 << 5,
    "UP": 1 << 6, "DOWN": 1 << 7, "R": 1 << 8, "L": 1 << 9,
}  # fmt: skip
BUTTON_ORDER = ("L", "R", "SELECT", "START", "A", "B", "UP", "DOWN", "LEFT", "RIGHT")

# Colour curves. "sp": the brighter GBA SP (AGS-101) screen, gamma 2.2 shown at 1.54 (the values
# open_agb_firm suggests); "original": Nintendo's own VC titles, every level at 70%.
COLOURS = ("keep", "vivid", "sp", "original")
GHOSTING = {"keep": None, "off": 0xFF, "light": 0xC0, "nintendo": 0x80}
LID_PRESETS = ("keep", "none", "L+R+Select", "custom")


class FooterError(ValueError):
    pass


def parse_buttons(text: str) -> int:
    """'L+R+Select' (or spaces) -> KEYINPUT mask. Empty -> 0."""
    mask = 0
    for word in re.split(r"[+\s,]+", text.strip().upper()):
        if not word:
            continue
        if word not in BUTTONS:
            raise FooterError(
                f"Unknown button '{word.title()}'. Use A, B, Select, Start, Up, Down, Left, Right, L, R."
            )
        mask |= BUTTONS[word]
    return mask


def describe_buttons(mask: int) -> str:
    return "+".join(b.title() if len(b) > 1 else b for b in BUTTON_ORDER if mask & BUTTONS[b]) or "none"


def curve(colour: str, brightness: int = 100) -> bytes:
    """The 256 RGB entries for a colour mode, scaled by brightness (percent, 10..100)."""
    if colour not in COLOURS or colour == "keep":
        raise FooterError("Unknown colour mode.")
    if not 10 <= brightness <= 100:
        raise FooterError("Brightness must be between 10 and 100 percent.")
    out = bytearray()
    for i in range(256):
        if colour == "sp":
            level = 255 * (i / 255) ** (2.2 / 1.54)
        elif colour == "original":
            level = i * 7 // 10
        else:
            level = i
        value = min(255, int(level * brightness / 100 + 0.5))
        out += bytes((value, value, value))
    return bytes(out)


@dataclass
class Settings:
    colour: str = "keep"
    brightness: int = 100
    ghosting: str = "keep"
    lid_buttons: int | None = None  # None = keep what the engine wrote

    @property
    def empty(self) -> bool:
        return self.colour == "keep" and self.ghosting == "keep" and self.lid_buttons is None


def settings_offset(code: bytes) -> int | None:
    """Where the settings block starts in .code, or None when this is not a GBA VC title."""
    if len(code) < 0x10 + SETTINGS_SIZE or code[-0x10:-0x0C] != b".CAA":
        return None
    _magic, _active, table, count = struct.unpack_from("<4sIII", code, len(code) - 0x10)
    for i in range(count >> 4):
        at = table + 16 * i
        if at + 16 > len(code):
            return None
        kind, offset, size, _ = struct.unpack_from("<4I", code, at)
        if kind == 1 and size >= SETTINGS_SIZE and offset + SETTINGS_SIZE <= len(code):
            return offset
    return None


def apply(code: bytes, settings: Settings) -> tuple[bytes, list[str]]:
    """Return (.code, notes). Raises FooterError when .code has no GBA settings block."""
    at = settings_offset(code)
    if at is None:
        raise FooterError("not a GBA Virtual Console title")
    out = bytearray(code)
    notes = []
    if settings.colour != "keep":
        out[at + CURVE_AT : at + CURVE_AT + 0x300] = curve(settings.colour, settings.brightness)
        label = {"vivid": "vivid", "sp": "GBA SP screen", "original": "original Virtual Console"}[
            settings.colour
        ]
        notes.append(
            f"colour {label}" + ("" if settings.brightness == 100 else f" at {settings.brightness}%")
        )
    if settings.ghosting != "keep":
        struct.pack_into("<I", out, at + GHOSTING_AT, GHOSTING[settings.ghosting])
        notes.append(f"ghosting {settings.ghosting}")
    if settings.lid_buttons is not None:
        struct.pack_into("<H", out, at + SLEEP_AT, settings.lid_buttons)
        notes.append(f"lid-close buttons {describe_buttons(settings.lid_buttons)}")
    return bytes(out), notes


def read(code: bytes) -> dict:
    """The current settings, for tests and logs."""
    at = settings_offset(code)
    if at is None:
        raise FooterError("not a GBA Virtual Console title")
    return {
        "lid_buttons": struct.unpack_from("<H", code, at + SLEEP_AT)[0],
        "ghosting": struct.unpack_from("<I", code, at + GHOSTING_AT)[0],
        "curve": bytes(code[at + CURVE_AT : at + CURVE_AT + 0x300]),
    }


def apply_to_built_cia(data: bytes, settings: Settings) -> tuple[bytes, str]:
    """For freshly built titles: apply what can be applied, never fail the build. Returns (cia, log line)."""
    from nsui import cia

    if settings.empty:
        return data, ""
    notes: list[str] = []

    def transform(code: bytes) -> bytes | None:
        new, applied = apply(code, settings)
        notes.extend(applied)
        return new if new != code else None

    try:
        out = cia.replace_exefs_file(data, ".code", transform)
    except (cia.CiaError, FooterError) as exc:
        reason = "not a GBA Virtual Console title" if "compressed" in str(exc) else str(exc).rstrip(".")
        return data, f"GBA settings skipped: {reason}."
    if out is None:
        return data, "GBA settings: already as asked."
    return out, "GBA settings: " + "; ".join(notes) + "."
