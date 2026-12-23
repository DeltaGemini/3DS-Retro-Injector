"""What the pages offer: colour presets, console groups and the choices of each build setting."""

from __future__ import annotations

from dataclasses import dataclass

from nsui import forwarders, vc


@dataclass(frozen=True)
class Swatch:
    key: str
    name: str
    hex: str


# Named after console and cartridge editions. Every preset is offered for every model.
FRAMES = (
    Swatch("indigo", "GBA Indigo", "#5a4fcf"),
    Swatch("glacier", "GBA Glacier", "#8fb8d8"),
    Swatch("fuchsia", "GBA Fuchsia", "#d0458f"),
    Swatch("black", "GBA Black", "#2b2b30"),
    Swatch("flame", "GBA SP Flame", "#e2583e"),
    Swatch("platinum", "GBA SP Platinum", "#c9c9cf"),
    Swatch("cobalt", "GBA SP Cobalt", "#2f4fa8"),
)
CARTS = (
    Swatch("grey", "GBA grey", "#8f9098"),
    Swatch("gbcblack", "Game Boy Color black", "#2e2e33"),
    Swatch("atomic", "Atomic Purple", "#7a5bd0"),
    Swatch("gold", "Gold edition", "#c9a23a"),
    Swatch("clear", "Clear", "#dfe3e8"),
)

ENGINES = (
    ("auto", "Automatic", "vcinject once a GBA look (template or banner model) is added, else gba2cia"),
    ("vcinject", "vcinject", "Virtual Console look, every console"),
    ("gba2cia", "gba2cia", "GBA, GB and GBC; ROM-hack patches; plain banner"),
)
GBA_COLOURS = (
    ("keep", "As built", "The engine's own"),
    ("vivid", "Vivid", "What the game outputs"),
    ("sp", "GBA SP", "Brighter, gamma corrected"),
    ("original", "Original", "Darker, like Nintendo's"),
)
GHOSTING = (("keep", "As built"), ("off", "Off"), ("light", "Light"), ("nintendo", "Nintendo's"))
LIDS = (
    ("keep", "As built"),
    ("none", "Nothing"),
    ("L+R+Select", "L+R+Select (sleep)"),
    ("custom", "Choose buttons…"),
)
LID_BUTTONS = ("A", "B", "L", "R", "Select", "Start", "Up", "Down", "Left", "Right")
SAVE_NAMES = {
    "auto": "Detect from the ROM",
    "none": "None",
    "eeprom4k": "EEPROM 4 Kbit",
    "eeprom64k": "EEPROM 64 Kbit",
    "sram": "SRAM 32 KB",
    "flash512k": "Flash 512 Kbit",
    "flash1m": "Flash 1 Mbit",
}
RTC_NAMES = {"auto": "Detect", "on": "On", "off": "Off"}
LANG_NAMES = {
    "en": "English",
    "fr": "Français",
    "de": "Deutsch",
    "it": "Italiano",
    "es": "Español",
    "nl": "Nederlands",
    "pt": "Português",
    "ru": "Русский",
    "ja": "日本語",
}
THEMES = ("auto", "light", "dark")

NATIVE = ("gba", "gb", "gbc", "nes", "snes", "gen")  # consoles with their own engine paths


def swatch(text: str, presets: tuple[Swatch, ...]) -> Swatch | None:
    return next((s for s in presets if s.key == text or s.hex == text.lower()), None)


def consoles(ready: dict[str, dict[str, bool]], looks: dict[str, str] | None = None) -> list[dict]:
    """Every console the build page takes, with its file types and whether it can be built now.

    ``looks``: console -> its default banner model (models.defaults()), which counts as a banner look.
    """
    looks = looks or {}
    out = []
    for key in (*NATIVE, *forwarders.CONSOLES):
        exts = [ext for ext, system in vc.SYSTEM_BY_SUFFIX.items() if system == key]
        state = ready.get(key, {})
        out.append(
            {
                "key": key,
                "name": vc.SYSTEM_NAMES.get(key, key),
                "exts": exts,
                "retroarch": key in forwarders.CONSOLES,
                "emulator": key in ("gba", "gb", "gbc") or bool(state.get("emulator")),
                "look": bool(state.get("look")) or key in looks,
            }
        )
    return out
