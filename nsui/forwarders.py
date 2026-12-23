"""The extra consoles built as RetroArch forwarders, beyond the ones vcinject knows.

A forwarder is a homebrew emulator whose RomFS holds the game (see vcinject's forwarder.py). On the 3DS
each RetroArch build carries one libretro core, so every console needs a template: an emulator inject
the owner already has for that console (New Super Ultimate Injector ones work). Nothing of RetroArch
or of any game is bundled here; this module is only the table of consoles.

The ROM always goes inside the title's RomFS (``romfs:/rom.<ext>``), as with vcinject's own forwarders,
so one .cia installs the whole game with FBI. These ROMs are small (the largest, 32X, is 4 MiB).
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Console:
    key: str  # system key, as vcinject's systems.SYSTEMS uses
    name: str
    extensions: tuple[str, ...]
    forwarder: str  # template kind; consoles that one core runs (WonderSwan / Color) share one
    cores: str  # RetroArch cores for the 3DS that run it, for the owner
    database: str  # libretro-database / thumbnail system name (vcinject's artwork lookup)
    product_prefix: str
    # Words a template's emulator (.code) holds when it carries a suitable core (the libretro
    # library name). Only for a warning when none is found; never blocks.
    core_hints: tuple[str, ...]
    bios: str = ""  # what the owner must put in RetroArch's system folder, if anything


CONSOLES = {
    c.key: c
    for c in (
        Console(
            "gg",
            "Game Gear",
            (".gg",),
            "gg",
            "Genesis Plus GX or Gearsystem",
            "Sega - Game Gear",
            "GG-P",
            ("Genesis Plus GX", "Gearsystem", "PicoDrive"),
        ),
        Console(
            "sms",
            "Master System / Mark III",
            (".sms",),
            "sms",
            "Genesis Plus GX, Gearsystem or PicoDrive",
            "Sega - Master System - Mark III",
            "SMS-P",
            ("Genesis Plus GX", "Gearsystem", "PicoDrive"),
        ),
        Console(
            "sg1000",
            "SG-1000",
            (".sg",),
            "sg1000",
            "Genesis Plus GX or Gearsystem",
            "Sega - SG-1000",
            "SG-P",
            ("Genesis Plus GX", "Gearsystem"),
        ),
        Console(
            "s32x",
            "Sega 32X",
            (".32x",),
            "s32x",
            "PicoDrive",
            "Sega - 32X",
            "32X-P",
            ("PicoDrive",),
        ),
        Console(
            "pce",
            "PC Engine / TurboGrafx-16",
            (".pce",),
            "pce",
            "Beetle PCE Fast",
            "NEC - PC Engine - TurboGrafx 16",
            "PCE-P",
            ("Beetle PCE", "Mednafen PCE", "pce_fast"),
        ),
        Console(
            "sgx",
            "PC Engine SuperGrafx",
            (".sgx",),
            "sgx",
            "Beetle SuperGrafx",
            "NEC - PC Engine SuperGrafx",
            "SGX-P",
            ("SuperGrafx",),
        ),
        Console(
            "ngp",
            "Neo Geo Pocket",
            (".ngp",),
            "ngp",
            "Beetle NeoPop or RACE",
            "SNK - Neo Geo Pocket",
            "NGP-P",
            ("NeoPop",),
        ),
        Console(
            "ngpc",
            "Neo Geo Pocket Color",
            (".ngc",),
            "ngp",
            "Beetle NeoPop or RACE",
            "SNK - Neo Geo Pocket Color",
            "NGPC-P",
            ("NeoPop",),
        ),
        Console(
            "ws",
            "WonderSwan",
            (".ws",),
            "ws",
            "Beetle WonderSwan",
            "Bandai - WonderSwan",
            "WS-P",
            ("WonderSwan", "wswan"),
        ),
        Console(
            "wsc",
            "WonderSwan Color",
            (".wsc",),
            "ws",
            "Beetle WonderSwan",
            "Bandai - WonderSwan Color",
            "WSC-P",
            ("WonderSwan", "wswan"),
        ),
        Console(
            "lynx",
            "Atari Lynx",
            (".lnx",),
            "lynx",
            "Handy",
            "Atari - Lynx",
            "LYNX-P",
            ("Handy",),
            "lynxboot.img (the Lynx boot ROM)",
        ),
        Console(
            "a2600",
            "Atari 2600",
            (".a26",),
            "a2600",
            "Stella 2014",
            "Atari - 2600",
            "A26-P",
            ("Stella",),
        ),
        Console(
            "a5200",
            "Atari 5200",
            (".a52",),
            "a5200",
            "a5200",
            "Atari - 5200",
            "A52-P",
            ("a5200",),
            "5200.rom (the 5200 BIOS)",
        ),
        Console(
            "a7800",
            "Atari 7800",
            (".a78",),
            "a7800",
            "ProSystem",
            "Atari - 7800",
            "A78-P",
            ("ProSystem",),
            "optional: 7800 BIOS (U).rom",
        ),
        Console(
            "coleco",
            "ColecoVision",
            (".col",),
            "coleco",
            "Gearcoleco or blueMSX",
            "Coleco - ColecoVision",
            "COL-P",
            ("Gearcoleco", "blueMSX"),
            "colecovision.rom (the ColecoVision BIOS)",
        ),
        Console(
            "vb",
            "Virtual Boy",
            (".vb", ".vboy"),
            "vb",
            "Beetle VB",
            "Nintendo - Virtual Boy",
            "VB-P",
            ("Beetle VB", "Mednafen VB"),
        ),
        Console(
            "pokemini",
            "Pokémon mini",
            (".min",),
            "pokemini",
            "PokeMini",
            "Nintendo - Pokemon Mini",
            "PM-P",
            ("PokeMini",),
            "optional: bios.min",
        ),
        Console(
            "fds",
            "Famicom Disk System",
            (".fds",),
            "fds",
            "FCEUmm or Nestopia",
            "Nintendo - Family Computer Disk System",
            "FDS-P",
            ("FCEUmm", "Nestopia"),
            "disksys.rom (the Disk System BIOS)",
        ),
        Console(
            "vectrex",
            "Vectrex",
            (".vec",),
            "vectrex",
            "vecx",
            "GCE - Vectrex",
            "VEC-P",
            ("VecX",),
        ),
        Console(
            "intv",
            "Intellivision",
            (".int",),
            "intv",
            "FreeIntv",
            "Mattel - Intellivision",
            "INTV-P",
            ("FreeIntv",),
            "exec.bin and grom.bin (the Intellivision system ROMs)",
        ),
        Console(
            "supervision",
            "Watara Supervision",
            (".sv",),
            "supervision",
            "Potator",
            "Watara - Supervision",
            "SV-P",
            ("Potator",),
        ),
    )
}


def forwarder_kinds() -> dict[str, str]:
    """Template kind -> label, e.g. {"ws": "WonderSwan / WonderSwan Color (RetroArch)"}."""
    names: dict[str, list[str]] = {}
    for c in CONSOLES.values():
        names.setdefault(c.forwarder, []).append(c.name)
    return {kind: f"{' / '.join(n)} (RetroArch)" for kind, n in names.items()}


def by_suffix() -> dict[str, str]:
    """ROM file extension -> console key."""
    return {ext: c.key for c in CONSOLES.values() for ext in c.extensions}
