"""Settings for Nintendo's own Game Boy and NES Virtual Console emulators (their RomFS config.ini).

Official GB, GBC and NES VC titles share one emulator family, set up by ``/config.ini`` in the RomFS
(Shift-JIS comments, ``Key = value ;comment`` lines). What the keys mean, from the file's own comments:

- ``[DMG_COLOR]`` and ``[DMG_COLOR_GRAY]``: the four shades of an original Game Boy game
  (``Color0`` lightest to ``Color3`` darkest) and the screen behind them (``ColorLCD``), each
  ``cR,G,B`` with 0-31 per channel. One is a green "real hardware" palette, the other grey. A palette
  chosen here goes into both, so it shows whichever the emulator uses.
- ``[Mask]`` with suffix 0 (normal mode): ``DarkEnable0``/``Dark0`` (0-10) darken the picture,
  ``MotionBEnable0``/``MotionBlur0`` (0-31) blend each frame with the last one (ghosting).
- ``[NES]``: ``ClipUp``/``ClipDown``/``ClipLeft``/``ClipRight`` hide that many pixels at the edges.

Only lines that change are rewritten; everything else, comments included, stays byte for byte.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from nsui.banner_look import parse_colour

SHADES = ("Color0", "Color1", "Color2", "Color3", "ColorLCD")
CLIPS = ("ClipUp", "ClipDown", "ClipLeft", "ClipRight")
# Four shades, lightest first, then the screen colour (an own selection of familiar looks).
PALETTES: dict[str, tuple[str, ...]] = {
    "green": ("#c4cfa1", "#8b956d", "#4d533c", "#1f1f1f", "#c4cfa1"),
    "pea": ("#9bbc0f", "#8bac0f", "#306230", "#0f380f", "#9bbc0f"),
    "pocket": ("#e3e6c9", "#a8ab8e", "#5c5e4b", "#1d1e17", "#e3e6c9"),
    "grey": ("#ffffff", "#aaaaaa", "#555555", "#000000", "#ffffff"),
    "light": ("#00b8a8", "#009a8c", "#005a52", "#002420", "#00b8a8"),
}
PALETTE_NAMES = {
    "keep": "As in the emulator's title",
    "green": "Soft green",
    "pea": "Pea green (original Game Boy)",
    "pocket": "Game Boy Pocket",
    "grey": "Black and white",
    "light": "Game Boy Light (backlit)",
    "custom": "Custom",
}
BLUR = {"keep": None, "off": (0, 31), "light": (1, 20), "strong": (1, 12)}
DARK = {"keep": None, "off": (0, 10), "nintendo": (1, 7)}


class VcConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Settings:
    palette: tuple[str, ...] | None = None  # five #rrggbb colours: shades lightest first, then the screen
    blur: str = "keep"
    dark: str = "keep"
    nes_clip: tuple[int, int, int, int] | None = None  # up, down, left, right

    def is_empty(self) -> bool:
        return self.palette is None and self.blur == "keep" and self.dark == "keep" and self.nes_clip is None

    def changes(self) -> dict[tuple[str, str], str]:
        out: dict[tuple[str, str], str] = {}
        if self.palette:
            for section in ("DMG_COLOR", "DMG_COLOR_GRAY"):
                for key, colour in zip(SHADES, self.palette, strict=True):
                    out[(section, key)] = five_bit(colour)
        if BLUR.get(self.blur):
            enable, amount = BLUR[self.blur]
            out[("Mask", "MotionBEnable0")], out[("Mask", "MotionBlur0")] = str(enable), str(amount)
        if DARK.get(self.dark):
            enable, amount = DARK[self.dark]
            out[("Mask", "DarkEnable0")], out[("Mask", "Dark0")] = str(enable), str(amount)
        if self.nes_clip is not None:
            for key, value in zip(CLIPS, self.nes_clip, strict=True):
                out[("NES", key)] = str(value)
        return out

    def describe(self) -> str:
        parts = []
        if self.palette:
            parts.append("palette " + " ".join(self.palette[:4]))
        if self.blur != "keep":
            parts.append(f"ghosting {self.blur}")
        if self.dark != "keep":
            parts.append(f"darkening {self.dark}")
        if self.nes_clip is not None:
            parts.append("NES crop " + "/".join(map(str, self.nes_clip)))
        return ", ".join(parts)


def five_bit(colour: str) -> str:
    r, g, b = parse_colour(colour)
    return "c" + ",".join(str(round(v * 31 / 255)) for v in (r, g, b))


def parse_palette(choice: str, custom: str = "") -> tuple[str, ...] | None:
    """The palette for a form choice; custom is four or five colours separated by commas or spaces."""
    if choice == "keep":
        return None
    if choice in PALETTES:
        return PALETTES[choice]
    if choice != "custom":
        raise VcConfigError("Unknown Game Boy palette.")
    colours = [c for c in re.split(r"[\s,;]+", custom.strip()) if c]
    if len(colours) not in (4, 5):
        raise VcConfigError(
            "A custom palette needs four colours, lightest first, such as #e0f8d0 #88c070 #346856 #081820."
        )
    try:
        for c in colours:
            parse_colour(c)
    except ValueError as exc:
        raise VcConfigError(f"Not a colour in the palette: {exc}") from exc
    colours = [c.lower() for c in colours]
    return tuple(colours if len(colours) == 5 else [*colours, colours[0]])


def parse_clip(text: str) -> tuple[int, int, int, int] | None:
    """'keep'/'' or 'up,down,left,right' (one number means all four), each 0-16 pixels."""
    text = text.strip()
    if not text or text == "keep":
        return None
    try:
        values = [int(v) for v in re.split(r"[\s,]+", text)]
    except ValueError as exc:
        raise VcConfigError(
            "The NES crop is pixels, such as 8 or 8,8,0,0 (top, bottom, left, right)."
        ) from exc
    if len(values) == 1:
        values *= 4
    if len(values) != 4 or not all(0 <= v <= 16 for v in values):
        raise VcConfigError("The NES crop is one number or four (top, bottom, left, right), each 0 to 16.")
    return tuple(values)


_SECTION = re.compile(rb"^\[([^\]\r\n]+)\]", re.M)


def apply(ini: bytes, changes: dict[tuple[str, str], str]) -> bytes:
    """config.ini with the given (section, key) values set. Missing keys and sections are added."""
    for (section, key), value in changes.items():
        ini = _set(ini, section, key, value)
    return ini


def _set(ini: bytes, section: str, key: str, value: str) -> bytes:
    newline = b"\r\n" if b"\r\n" in ini else b"\n"
    heads = list(_SECTION.finditer(ini))
    for i, head in enumerate(heads):
        if head.group(1).decode("latin-1").strip() != section:
            continue
        start, end = head.end(), heads[i + 1].start() if i + 1 < len(heads) else len(ini)
        name = re.escape(key.encode())
        pattern = rb"^" + name + rb"[ \t]*=[ \t]*([^;\t\r\n]*?)[ \t]*(?:;[^\r\n]*)?(?=\r?\n|\Z)"
        line = re.compile(pattern, re.M)
        found = line.search(ini, start, end)
        if found:
            return ini[: found.start(1)] + value.encode() + ini[found.end(1) :]
        body_end = end
        while body_end > start and ini[body_end - 1 : body_end] in (b"\n", b"\r"):
            body_end -= 1
        return ini[:body_end] + newline + f"{key} = {value}".encode() + ini[body_end:]
    tail = b"" if ini.endswith(newline) or not ini else newline
    return ini + tail + newline + f"[{section}]".encode() + newline + f"{key} = {value}".encode() + newline
