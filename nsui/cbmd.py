"""The 3DS banner container (CBMD, 3dbrew "CBMD"), as stored in a title's ExeFS ``banner``.

Header (0x88 bytes): ``CBMD``, then at 0x08 the offsets of the shared 3D model and up to 13 per-language
models (0 = absent), and at 0x84 the offset of the banner sound (BCWAV), which runs to the end of the
file. Models are CGFX files, LZ11-compressed. Chunks are kept as stored, so rebuilding a banner only
recompresses what was changed.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

HEADER_SIZE = 0x88
SLOTS = 13


class BannerError(ValueError):
    pass


@dataclass
class Cbmd:
    header: bytes
    common: bytes  # compressed, as stored
    regions: dict[int, bytes]  # language slot -> compressed, as stored
    cwav: bytes


def parse(data: bytes) -> Cbmd:
    if len(data) < HEADER_SIZE or data[:4] != b"CBMD":
        raise BannerError("This is not a 3DS banner (no CBMD header).")
    offsets = struct.unpack_from(f"<{SLOTS + 1}I", data, 0x08)
    cwav_at = struct.unpack_from("<I", data, 0x84)[0]
    if not offsets[0]:
        raise BannerError("The banner has no 3D model.")
    ends = sorted({o for o in offsets if o} | {cwav_at or len(data), len(data)})
    if any(o and not HEADER_SIZE <= o < len(data) for o in (*offsets, cwav_at)):
        raise BannerError("The banner's header points outside the file.")

    def raw(offset: int) -> bytes:
        return data[offset : next(e for e in ends if e > offset)]

    regions = {i: raw(o) for i, o in enumerate(offsets[1:]) if o}
    return Cbmd(data[:HEADER_SIZE], raw(offsets[0]), regions, data[cwav_at:] if cwav_at else b"")


def build(cbmd: Cbmd) -> bytes:
    header = bytearray(cbmd.header)
    header[0x08 : 0x08 + 4 * (SLOTS + 1)] = bytes(4 * (SLOTS + 1))
    header[0x84:0x88] = bytes(4)
    body = bytearray()

    def add(chunk: bytes) -> int:
        body.extend(b"\0" * (-len(body) % 4))
        offset = HEADER_SIZE + len(body)
        body.extend(chunk)
        return offset

    struct.pack_into("<I", header, 0x08, add(cbmd.common))
    for slot in sorted(cbmd.regions):
        struct.pack_into("<I", header, 0x0C + 4 * slot, add(cbmd.regions[slot]))
    if cbmd.cwav:
        body.extend(b"\0" * (-len(body) % 0x10))
        struct.pack_into("<I", header, 0x84, HEADER_SIZE + len(body))
        body.extend(cbmd.cwav)
    return bytes(header + body)
