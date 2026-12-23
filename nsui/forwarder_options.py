"""Options for emulator forwarders: button layout, emulator settings, core options and screen images.

A forwarder template (an emulator inject the owner added, see vcinject's forwarder.py) carries its
emulator's settings in its RomFS. Two families exist, each with its own files:

- **RetroArch** (most consoles): ``/retroarch.cfg`` and ``/retroarch-core-options.cfg`` (lines
  ``key = "value"``), and ``/bottom.bin``, the bottom-screen picture: 320x240, stored as the 3DS screen
  is laid out (rotated, 240 pixels per column, BGR).
  Each pad button's 3DS button is ``input_player1_<button>_btn``, a number in RetroArch's own button
  order (B 0, Y 1, Select 2, Start 3, A 8, X 9, L 10, R 11, ZL 12, ZR 13) or ``nul``.
- **snes9x_3ds** (SNES): ``/snes9x_3ds.cfg`` and, in some injects, ``/rom.cfg`` (lines ``Key=Value``),
  and ``/snes9x_3ds_border.png``, the picture around the game on the top screen. ``ButtonMap<3DS>_0``
  is the SNES joypad bits that 3DS button presses (A 0x80, B 0x8000, X 0x40, Y 0x4000, L 0x20, R 0x10,
  Select 0x2000, Start 0x1000).

What a template doesn't have is skipped with a note: a border for a RetroArch template, for example.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass, field

# The console pad's buttons, named as RetroArch names them.
PAD = ("a", "b", "x", "y", "l", "r", "l2", "r2", "start", "select")
# The 3DS buttons a pad button can be put on.
CTR = ("A", "B", "X", "Y", "L", "R", "ZL", "ZR", "Start", "Select")
RETROARCH_BTN = {
    "B": 0,
    "Y": 1,
    "Select": 2,
    "Start": 3,
    "A": 8,
    "X": 9,
    "L": 10,
    "R": 11,
    "ZL": 12,
    "ZR": 13,
}
SNES_BITS = {
    "a": 0x80,
    "b": 0x8000,
    "x": 0x40,
    "y": 0x4000,
    "l": 0x20,
    "r": 0x10,
    "select": 0x2000,
    "start": 0x1000,
}
SNES9X_KEY = {"A": "A", "B": "B", "X": "X", "Y": "Y", "L": "L", "R": "R", "ZL": "ZL", "ZR": "ZR"}
SNES9X_KEY.update({"Start": "START", "Select": "SELECT"})
STANDARD = {"a": "A", "b": "B", "x": "X", "y": "Y", "l": "L", "r": "R", "l2": "ZL", "r2": "ZR"}
STANDARD.update({"start": "Start", "select": "Select"})
LAYOUTS = {
    "keep": "As in the template",
    "standard": "Standard: each button on the 3DS button of the same name",
    "swap": "Swapped: A and B, X and Y trade places",
    "custom": "Custom",
}
TOP = (400, 240)
BOTTOM = (320, 240)
CORE_OPTIONS = "/retroarch-core-options.cfg"
_KEY = re.compile(r"[A-Za-z0-9_]{1,64}")


class OptionsError(ValueError):
    pass


@dataclass(frozen=True)
class Options:
    buttons: dict[str, str | None] = field(default_factory=dict)  # pad button -> 3DS button (None = off)
    settings: dict[str, str] = field(default_factory=dict)  # emulator settings file(s)
    core: dict[str, str] = field(default_factory=dict)  # RetroArch core options
    border: bytes = b""  # an image file, for the top screen around the game (snes9x_3ds)
    bottom: bytes = b""  # an image file, for the bottom screen (RetroArch)

    def is_empty(self) -> bool:
        return not (self.buttons or self.settings or self.core or self.border or self.bottom)

    def to_json(self) -> dict:
        return {"buttons": self.buttons, "settings": self.settings, "core": self.core}


def layout(choice: str, custom: str = "") -> dict[str, str | None]:
    """The button layout for a form choice. Custom: 'A=B, B=A, L2=none' (pad button = 3DS button)."""
    if choice == "keep":
        return {}
    if choice == "standard":
        return dict(STANDARD)
    if choice == "swap":
        return {**STANDARD, "a": "B", "b": "A", "x": "Y", "y": "X"}
    if choice != "custom":
        raise OptionsError("Unknown button layout.")
    out: dict[str, str | None] = {}
    names = {c.lower(): c for c in CTR}
    for part in filter(None, (p.strip() for p in re.split(r"[,;\n]+", custom))):
        pad, _, ctr = (x.strip().lower() for x in part.partition("="))
        if pad not in PAD or not (ctr in names or ctr in ("none", "off", "")):
            raise OptionsError(
                f"'{part}' is not a button pair. Write console button = 3DS button, such as A=B, Y=none; "
                f"console buttons: {', '.join(p.upper() for p in PAD)}; 3DS buttons: {', '.join(CTR)}."
            )
        out[pad] = names.get(ctr)
    if not out:
        raise OptionsError("Name at least one button pair for the custom layout, such as A=B, B=A.")
    return out


def parse_lines(text: str, what: str) -> dict[str, str]:
    """'key = value' lines (quotes optional; # comments and blank lines ignored)."""
    out: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        key, sep, value = (x.strip() for x in line.partition("="))
        value = value[1:-1] if len(value) >= 2 and value[0] == value[-1] == '"' else value
        if not sep or not _KEY.fullmatch(key) or len(value) > 200 or '"' in value:
            raise OptionsError(f"{what}: '{raw.strip()[:60]}' is not a 'name = value' line.")
        out[key] = value
    if len(out) > 100:
        raise OptionsError(f"{what}: at most 100 lines.")
    return out


def set_value(cfg: bytes, key: str, value: str, quoted: bool) -> bytes:
    """A settings file with one value set: changed in place, else added at the end."""
    newline = b"\r\n" if b"\r\n" in cfg else b"\n"
    sep = rb"[ \t]*=[ \t]*" if quoted else rb"="
    line = re.compile(rb"^(" + re.escape(key.encode()) + sep + rb")[^\r\n]*", re.M)
    text = f'"{value}"' if quoted else value
    found = line.search(cfg)
    if found:
        return cfg[: found.start()] + found.group(1) + text.encode() + cfg[found.end() :]
    tail = b"" if not cfg or cfg.endswith(newline) else newline
    joiner = " = " if quoted else "="
    return cfg + tail + f"{key}{joiner}{text}".encode() + newline


def _image(data: bytes, size: tuple[int, int], what: str):
    from PIL import Image, ImageOps, UnidentifiedImageError

    try:
        image = Image.open(io.BytesIO(data))
        image.load()
    except (UnidentifiedImageError, OSError) as exc:
        raise OptionsError(f"The {what} is not an image this app can read.") from exc
    return ImageOps.fit(image.convert("RGB"), size)


def bottom_bin(data: bytes) -> bytes:
    """An image as RetroArch's bottom.bin: 320x240, rotated to the screen's column order, BGR."""
    from PIL import Image

    return (
        _image(data, BOTTOM, "bottom-screen picture")
        .transpose(Image.Transpose.ROTATE_270)
        .tobytes("raw", "BGR")
    )


def border_file(data: bytes, like: bytes) -> bytes:
    """An image as snes9x_3ds's border: 400x240, JPEG if the template's own border is one, else PNG."""
    image = _image(data, TOP, "border picture")
    out = io.BytesIO()
    if like[:2] == b"\xff\xd8":
        image.save(out, "JPEG", quality=92)
    else:
        image.save(out, "PNG", optimize=True)
    return out.getvalue()


def check(opts: Options) -> None:
    """Fail early on pictures that can't be read (the build reads them again)."""
    if opts.border:
        _image(opts.border, TOP, "border picture")
    if opts.bottom:
        _image(opts.bottom, BOTTOM, "bottom-screen picture")


def apply(files: dict[str, bytes], opts: Options) -> tuple[dict[str, bytes], list[str]]:
    """A forwarder template's RomFS files with the options applied, and notes for the build log."""
    files = dict(files)
    notes: list[str] = []
    retroarch = "/retroarch.cfg" in files
    snes9x = [p for p in ("/snes9x_3ds.cfg", "/rom.cfg") if p in files]

    if opts.buttons:
        if retroarch:
            cfg = files["/retroarch.cfg"]
            for pad, ctr in opts.buttons.items():
                cfg = set_value(
                    cfg, f"input_player1_{pad}_btn", str(RETROARCH_BTN[ctr]) if ctr else "nul", True
                )
            files["/retroarch.cfg"] = cfg
            notes.append("Buttons: " + _describe(opts.buttons))
        elif snes9x:
            masks = {key: 0 for key in SNES9X_KEY.values()}
            for pad, ctr in opts.buttons.items():
                if ctr and pad in SNES_BITS:
                    masks[SNES9X_KEY[ctr]] |= SNES_BITS[pad]
            for path in snes9x:
                cfg = files[path]
                for key, mask in masks.items():
                    cfg = set_value(cfg, f"ButtonMap{key}_0", str(mask), False)
                cfg = (
                    set_value(cfg, "UseGlobalButtonMappings", "0", False)
                    if path == "/snes9x_3ds.cfg"
                    else cfg
                )
                files[path] = cfg
            notes.append("Buttons: " + _describe(opts.buttons))
        else:
            notes.append("Buttons skipped: this emulator template has no settings file this app knows.")

    if opts.settings:
        targets = ["/retroarch.cfg"] if retroarch else snes9x
        for path in targets:
            for key, value in opts.settings.items():
                files[path] = set_value(files[path], key, value, path == "/retroarch.cfg")
        notes.append(
            f"Emulator settings: {len(opts.settings)} set"
            if targets
            else "Emulator settings skipped: no settings file."
        )

    if opts.core:
        if retroarch:
            cfg = files.get(CORE_OPTIONS, b"").strip(b"\r\n \t")
            cfg = cfg + b"\n" if cfg else b""
            for key, value in opts.core.items():
                cfg = set_value(cfg, key, value, True)
            files[CORE_OPTIONS] = cfg
            if b"core_options_path" not in files["/retroarch.cfg"]:
                files["/retroarch.cfg"] = set_value(
                    files["/retroarch.cfg"], "core_options_path", "romfs:" + CORE_OPTIONS, True
                )
            notes.append(f"Core options: {len(opts.core)} set")
        else:
            notes.append("Core options skipped: they are for RetroArch templates.")

    if opts.bottom:
        if retroarch and "/bottom.bin" in files:
            files["/bottom.bin"] = bottom_bin(opts.bottom)
            notes.append("Bottom screen: your picture")
        else:
            notes.append("Bottom-screen picture skipped: this template doesn't show one.")

    if opts.border:
        if snes9x:
            files["/snes9x_3ds_border.png"] = border_file(
                opts.border, files.get("/snes9x_3ds_border.png", b"")
            )
            notes.append("Border: your picture")
        else:
            notes.append("Border skipped: borders are for snes9x_3ds (SNES) templates.")
    return files, notes


def _describe(buttons: dict[str, str | None]) -> str:
    return ", ".join(f"{pad.upper()}={ctr or 'none'}" for pad, ctr in buttons.items())
