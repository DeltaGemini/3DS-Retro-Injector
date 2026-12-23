"""Title details set on a finished .cia: its version number and whether the Activity Log records it.

- Version: the TMD's title version, a u16 packed as major (6 bits), minor (6 bits), micro (4 bits),
  shown by FBI and the HOME Menu as major.minor.micro. A higher version also lets FBI install a
  rebuild over an older one without deleting it first.
- Activity Log: the SMDH's "record usage" flag (0x0100 in the u32 at 0x2028). Cleared, the 3DS
  doesn't record play time for the title.

The .cia is edited in place: nothing else changes. Sources: 3dbrew "Title metadata" and "SMDH".
"""

from __future__ import annotations

import re
import struct

from nsui import cia as cia_format

SMDH_MAGIC = b"SMDH"
SMDH_FLAGS = 0x2028
RECORD_USAGE = 0x0100
VERSION = re.compile(r"(\d{1,2})\.(\d{1,2})(?:\.(\d{1,2}))?")


class TitleMetaError(ValueError):
    pass


def parse_version(text: str) -> int | None:
    """'1.2.3' or '1.2' -> the packed u16. Empty -> None (keep the version the build has)."""
    text = text.strip()
    if not text:
        return None
    m = VERSION.fullmatch(text)
    if not m:
        raise TitleMetaError("Write the version as major.minor.micro, for example 1.0.0.")
    major, minor, micro = int(m[1]), int(m[2]), int(m[3] or 0)
    if major > 63 or minor > 63 or micro > 15:
        raise TitleMetaError("The version's numbers go up to 63.63.15.")
    return major << 10 | minor << 4 | micro


def show_version(value: int) -> str:
    return f"{value >> 10}.{value >> 4 & 0x3F}.{value & 0xF}"


def _tmd_version_at(data: bytes) -> int:
    hsize, _t, _v, cert, ticket = struct.unpack_from("<IHHII", data, 0)

    def align(x: int) -> int:
        return x + (-x % 64)

    tmd_at = align(hsize) + align(cert) + align(ticket)
    head, _count = cia_format._tmd_layout(data[tmd_at : tmd_at + 0x300])
    return tmd_at + head + 0x9C


def read_version(data: bytes) -> int:
    return struct.unpack_from(">H", data, _tmd_version_at(data))[0]


def set_version(data: bytes, value: int) -> bytes:
    at = _tmd_version_at(data)
    out = bytearray(data)
    struct.pack_into(">H", out, at, value)
    return bytes(out)


def _hide(smdh: bytes) -> bytes | None:
    if len(smdh) < SMDH_FLAGS + 4 or smdh[:4] != SMDH_MAGIC:
        raise TitleMetaError("The title's icon data (SMDH) is not readable.")
    flags = struct.unpack_from("<I", smdh, SMDH_FLAGS)[0]
    if not flags & RECORD_USAGE:
        return None  # already hidden
    out = bytearray(smdh)
    struct.pack_into("<I", out, SMDH_FLAGS, flags & ~RECORD_USAGE)
    return bytes(out)


def apply(data: bytes, version: int | None, hide_activity: bool) -> tuple[bytes, str]:
    """Set what was asked for. Returns (cia, log note). Never fails the build: the note says why."""
    notes = []
    if hide_activity:
        try:
            new = cia_format.replace_exefs_file(data, "icon", _hide)
            data = new or data
            notes.append("Hidden from the Activity Log.")
        except (cia_format.CiaError, TitleMetaError) as exc:
            notes.append(f"Could not hide it from the Activity Log: {exc}")
    if version is not None:
        try:
            data = set_version(data, version)
            notes.append(f"Title version {show_version(version)}.")
        except (cia_format.CiaError, struct.error) as exc:
            notes.append(f"Could not set the version: {exc}")
    return data, "\n".join(notes)
