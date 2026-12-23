"""NES games on Nintendo's own Virtual Console emulator, taken from an official NES VC title you own.

An official 3DS NES Virtual Console title (dumped with GodMode9) is the same emulator family as the
Game Boy ones vcinject supports: Nintendo's emulator in ExeFS ``.code``, and in the RomFS the game as
``/rom/<name>`` next to ``config.ini`` (emulator settings), the menu layout and, in some titles, a
``<name>.patch`` with fixes for that one game. A new game replaces ``/rom/<name>`` and gets an empty
patch file; the rest of the title is kept. Nothing of Nintendo's is in this repository: the emulator
comes from the owner's own title and stays in the container's data folder.

The game file is in Nintendo's TNES format, not iNES: a 16-byte header (from the NESdev wiki, "TNES")
followed by PRG ROM then CHR ROM. ``ines_to_tnes`` converts an ordinary .nes file.
"""

from __future__ import annotations

import json
import struct
from dataclasses import dataclass
from pathlib import Path

KIND = "nes"
LABEL = "NES (Nintendo VC)"
EMPTY_PATCH = b";Format Sample\r\n;no patches for this game\r\n"
# iNES mapper -> TNES mapper (NESdev wiki, "TNES"). Others are not in the 3DS emulator.
TNES_MAPPER = {0: 0, 1: 1, 9: 2, 4: 3, 10: 4, 5: 5, 2: 6, 3: 7, 7: 9, 86: 31}
MAPPER_NAMES = {
    0: "NROM",
    1: "MMC1",
    2: "UxROM",
    3: "CNROM",
    4: "MMC3",
    5: "MMC5",
    7: "AxROM",
    9: "MMC2",
    10: "MMC4",
    86: "Jaleco JF-13",
}
# Mappers that switch mirroring themselves: TNES mirroring 0 ("mapper-controlled").
MAPPER_MIRRORING = {1, 4, 5, 7, 9, 10}


class NesVcError(ValueError):
    pass


def is_tnes(rom: bytes) -> bool:
    return rom[:4] == b"TNES"


def ines_to_tnes(rom: bytes) -> bytes:
    """An iNES (or NES 2.0) .nes file as a TNES file. A TNES file is returned unchanged."""
    if is_tnes(rom):
        return rom
    if len(rom) < 16 or rom[:4] != b"NES\x1a":
        raise NesVcError("This is not an iNES .nes file (no NES header).")
    h = rom[:16]
    nes2 = h[7] & 0x0C == 0x08
    mapper = (h[6] >> 4) | (h[7] & 0xF0)
    if nes2:
        mapper |= (h[8] & 0x0F) << 8
    elif any(h[12:16]):
        mapper &= 0x0F  # old "DiskDude!"-style junk in bytes 7-15: only the low nibble is real
    if mapper not in TNES_MAPPER:
        known = ", ".join(f"{MAPPER_NAMES[m]} ({m})" for m in sorted(TNES_MAPPER))
        raise NesVcError(
            f"Nintendo's NES emulator has no mapper {mapper}. It runs games on: {known}. "
            "Build this game with an emulator inject instead."
        )
    if h[6] & 0x08:
        raise NesVcError("This game uses four-screen mirroring, which Nintendo's NES emulator doesn't have.")
    prg = h[4] * 0x4000
    chr_ = h[5] * 0x2000
    if nes2:
        prg = ((h[9] & 0x0F) << 8 | h[4]) * 0x4000
        chr_ = ((h[9] & 0xF0) << 4 | h[5]) * 0x2000
    start = 16 + (512 if h[6] & 0x04 else 0)  # a trainer comes before PRG ROM
    if not prg or len(rom) < start + prg + chr_:
        raise NesVcError("The .nes file is shorter than its header says.")
    if prg % 0x2000 or prg // 0x2000 > 255 or chr_ // 0x2000 > 255:
        raise NesVcError("This game is too large for Nintendo's NES emulator.")
    battery = 1 if h[6] & 0x02 else 0
    wram = 1 if battery or mapper == 5 or (nes2 and h[10] & 0xFF) else 0
    if mapper in MAPPER_MIRRORING:
        mirroring = 0
    else:
        mirroring = 2 if h[6] & 0x01 else 1
    header = b"TNES" + bytes([TNES_MAPPER[mapper], prg // 0x2000, chr_ // 0x2000, wram, mirroring, battery])
    return header.ljust(16, b"\0") + rom[start : start + prg + chr_]


def templates_dir() -> Path:
    from vcinject.template import data_dir

    return data_dir() / "templates" / "nesvc"


def is_installed() -> bool:
    return (templates_dir() / "meta.json").is_file()


def is_nes_vc_title(files: dict[str, bytes]) -> bool:
    games = [name for name in files if name.startswith("/rom/")]
    return "/config.ini" in files and len(games) == 1 and is_tnes(files[games[0]])


@dataclass
class NesVcTemplate:
    exheader: bytes
    code: bytes
    logo: bytes
    files: dict[str, bytes]  # RomFS without the game and its patch
    rom_name: str  # "/rom/NESxx0A.000": the emulator loads the file in /rom/

    @classmethod
    def from_title(cls, path: Path) -> NesVcTemplate:
        """Take the emulator out of an official NES Virtual Console title (.cia or .cxi, decrypted)."""
        from vcinject import ncch, romfs

        data = Path(path).read_bytes()
        cxi = ncch.first_cia_content(data) if data[0x100:0x104] != b"NCCH" else data
        parts = ncch.parse_ncch(cxi)
        files = romfs.read(parts.romfs) if parts.romfs else {}
        if not is_nes_vc_title(files) or ".code" not in parts.exefs_files:
            raise NesVcError(
                f"{Path(path).name} is not an official NES Virtual Console title "
                "(no TNES game in /rom/ and no config.ini in its RomFS)."
            )
        rom_name = next(name for name in files if name.startswith("/rom/"))
        kept = {n: d for n, d in files.items() if not n.startswith("/rom/") and ".patch" not in n}
        logo = parts.exefs_files.get("logo", b"")
        return cls(parts.exheader, parts.exefs_files[".code"], logo, kept, rom_name)

    def save(self) -> Path:
        from vcinject import romfs

        folder = templates_dir()
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "exheader.bin").write_bytes(self.exheader)
        (folder / "code.bin").write_bytes(self.code)
        (folder / "logo.bin").write_bytes(self.logo)
        (folder / "romfs.bin").write_bytes(romfs.build(self.files))
        (folder / "meta.json").write_text(json.dumps({"kind": KIND, "rom_name": self.rom_name}, indent=2))
        return folder

    @classmethod
    def load(cls) -> NesVcTemplate:
        from vcinject import romfs
        from vcinject.errors import MissingResource

        folder = templates_dir()
        if not is_installed():
            raise MissingResource(
                "nesvc", "Nintendo's NES emulator is not set up. Add an official NES VC title you own."
            )
        meta = json.loads((folder / "meta.json").read_text())
        template = cls(
            (folder / "exheader.bin").read_bytes(),
            (folder / "code.bin").read_bytes(),
            (folder / "logo.bin").read_bytes(),
            romfs.read((folder / "romfs.bin").read_bytes()),
            meta["rom_name"],
        )
        if len(template.exheader) != 0x800 or not template.code:
            raise NesVcError("The NES VC template is damaged; add the title again.")
        return template

    def build(self, rom: bytes, title_id: int, app_title: str) -> tuple[bytes, bytes]:
        """Exheader and RomFS image for a new game (iNES or TNES)."""
        from vcinject import ncch, romfs

        files = dict(self.files)
        files[self.rom_name] = ines_to_tnes(rom)
        files["/" + self.rom_name.rsplit("/", 1)[-1] + ".patch"] = EMPTY_PATCH
        exheader = ncch.patch_exheader(self.exheader, title_id, app_title)
        return exheader, romfs.build(files)


def install_from(path: Path) -> NesVcTemplate:
    template = NesVcTemplate.from_title(path)
    template.save()
    return template


def save_data_kib(exheader: bytes) -> int:
    return struct.unpack_from("<Q", exheader, 0x1C0)[0] // 1024
