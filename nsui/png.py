"""Write RGBA pictures as PNG files (no image library in the image)."""

from __future__ import annotations

import struct
import zlib

Pixel = tuple[int, int, int, int]


def _chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def encode(px: list[Pixel] | bytes, width: int, height: int) -> bytes:
    """RGBA pixels (row-major, top row first) -> PNG bytes. ``px`` may be raw RGBA bytes."""
    raw = px if isinstance(px, bytes | bytearray) else bytes(c for p in px for c in p)
    if len(raw) != width * height * 4:
        raise ValueError("Pixel data does not match the size.")
    stride = width * 4
    rows = b"".join(b"\0" + raw[y * stride : (y + 1) * stride] for y in range(height))
    head = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", head)
        + _chunk(b"IDAT", zlib.compress(rows, 6))
        + _chunk(b"IEND", b"")
    )
