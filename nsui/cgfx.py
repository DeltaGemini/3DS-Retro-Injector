"""Just enough of the CGFX model format (3dbrew "CGFX") to find textures and material colours.

Everything is edited in place: a recoloured texture keeps its size and format, and a material keeps
its layout, so no offset in the file moves. Offsets inside CGFX are relative to the field holding
them. Objects are found through the file's DICT tables (name -> object), never by guessing.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

from nsui import texture


class CgfxError(ValueError):
    pass


@dataclass(frozen=True)
class Texture:
    name: str
    width: int
    height: int
    fmt: str
    levels: int
    data_at: int
    size: int


def _rel(b: bytes, at: int) -> int:
    return at + struct.unpack_from("<i", b, at)[0]


def _name(b: bytes, at: int) -> str:
    start = _rel(b, at)
    end = b.index(b"\0", start)
    return b[start:end].decode("latin-1")


def _dict(b: bytes, at: int) -> list[tuple[str, int]]:
    """Entries of the DICT at ``at`` as (name, object offset)."""
    if b[at : at + 4] != b"DICT":
        return []
    count = struct.unpack_from("<I", b, at + 8)[0]
    out = []
    for i in range(count):
        node = at + 0x1C + i * 0x10
        out.append((_name(b, node + 8), _rel(b, node + 12)))
    return out


def _check(b: bytes) -> None:
    if b[:4] != b"CGFX" or len(b) < 0x60:
        raise CgfxError("Not a CGFX model.")


def textures(b: bytes) -> list[Texture]:
    _check(b)
    data = struct.unpack_from("<H", b, 6)[0]
    if b[data : data + 4] != b"DATA":
        raise CgfxError("The model has no DATA block.")
    count = struct.unpack_from("<I", b, data + 8 + 8)[0]  # section 1: textures
    if not count:
        return []
    out = []
    try:
        for name, at in _dict(b, _rel(b, data + 12 + 8)):
            if b[at + 4 : at + 8] != b"TXOB":
                continue
            height, width = struct.unpack_from("<II", b, at + 0x18)
            levels = struct.unpack_from("<I", b, at + 0x28)[0]
            fmt = texture.FORMATS.get(struct.unpack_from("<I", b, at + 0x34)[0], "?")
            size = struct.unpack_from("<I", b, at + 0x44)[0]
            data_at = _rel(b, at + 0x48)
            if not 0 < data_at <= len(b) - size:
                raise CgfxError(f"Texture {name} points outside the model.")
            out.append(Texture(name, width, height, fmt, levels, data_at, size))
    except (struct.error, ValueError) as exc:
        raise CgfxError(f"The model's texture table is damaged ({exc}).") from exc
    return out


def materials(b: bytes) -> dict[str, int]:
    """Material name -> object offset, from every DICT whose entries are materials (they sit in models)."""
    _check(b)
    out: dict[str, int] = {}
    at = b.find(b"DICT")
    while at != -1:
        try:
            for name, obj in _dict(b, at):
                if 0 <= obj <= len(b) - 0xE8 and b[obj + 4 : obj + 8] == b"MTOB":
                    out[name] = obj
        except (struct.error, ValueError):
            pass  # "DICT" bytes inside other data
        at = b.find(b"DICT", at + 4)
    return out


# A material's colours: floats (RGBA, 0..1) from +0x24, then the same colours as bytes from +0xD4, in the
# order emission, ambient, diffuse, specular 0, specular 1, constant 0-5. The GPU uses the byte copy.
DIFFUSE = 2


def set_diffuse(b: bytearray, material_at: int, rgb: tuple[int, int, int]) -> None:
    alpha = b[material_at + 0xD4 + 4 * DIFFUSE + 3]
    b[material_at + 0xD4 + 4 * DIFFUSE : material_at + 0xD8 + 4 * DIFFUSE] = bytes((*rgb, alpha))
    struct.pack_into("<3f", b, material_at + 0x24 + 16 * DIFFUSE, *(c / 255 for c in rgb))


def diffuse(b: bytes, material_at: int) -> tuple[int, int, int]:
    return tuple(b[material_at + 0xD4 + 4 * DIFFUSE : material_at + 0xD7 + 4 * DIFFUSE])
