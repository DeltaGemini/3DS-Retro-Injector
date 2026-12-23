"""Made-up 3DS files for tests: CGFX-like models, CBMD banners, NCCH and CIA containers.

Only the fields this project reads are real; the models are placeholder bytes with the names that matter.
"""

from __future__ import annotations

import hashlib
import struct

from nsui import lz11
from nsui.banner_fix import LOCALES

MEDIA = 0x200


def sha(data: bytes) -> bytes:
    return hashlib.sha256(data).digest()


def align(n: int, to: int) -> int:
    return n + (-n % to)


def plate_model(tag: str = "USA_EN") -> bytes:
    """Like a New Super Ultimate Injector v28 plate model: named after a language, and an animation
    target naming it too."""
    names = f"{tag}\0COMMON2\0{tag}.MaterialLights\0".encode()
    return b"CGFX" + bytes(0x40) + names + bytes(range(256)) * 8


def material_model(tag: str) -> bytes:
    """Like an official plate model: its own name is the slot's language, materials carry other names."""
    names = f'{tag}\0EUR_EN2\0EUR_EN3\0EUR_EN_00\0Materials["EUR_EN2"].MaterialColor\0'.encode()
    return b"CGFX" + bytes(0x40) + names + bytes(range(255, -1, -1)) * 8


def texture_model() -> bytes:
    return b"CGFX" + bytes(0x40) + b"COMMON2\0TXOB\0" + bytes(1024)


def cbmd(regions: dict[int, bytes], common: bytes | None = None, cwav: bytes = b"CWAV" + bytes(60)) -> bytes:
    header = bytearray(0x88)
    header[:4] = b"CBMD"
    body = bytearray()

    def add(model: bytes) -> int:
        body.extend(bytes(-len(body) % 4))
        at = 0x88 + len(body)
        body.extend(lz11.compress(model))
        return at

    struct.pack_into("<I", header, 0x08, add(common or texture_model()))
    for slot, model in sorted(regions.items()):
        struct.pack_into("<I", header, 0x0C + 4 * slot, add(model))
    if cwav:
        body.extend(bytes(-len(body) % 0x10))
        struct.pack_into("<I", header, 0x84, 0x88 + len(body))
        body.extend(cwav)
    return bytes(header + body)


def nsui_v28_banner() -> bytes:
    """Every language slot holds the same plate, tagged USA_EN: the bug the fixer exists for."""
    return cbmd({slot: plate_model("USA_EN") for slot in range(len(LOCALES))})


def ncch(banner: bytes, *, encrypted: bool = False, romfs: bytes = b"IVFC" + bytes(0x2FFC)) -> bytes:
    header = bytearray(0x200)
    header[0x100:0x104] = b"NCCH"
    header[0x188 + 7] = 0 if encrypted else 0x04
    exheader = bytes(0x800)
    files = {".code": b"\x01" * 0x300, "banner": banner, "icon": b"SMDH" + bytes(0x36C0 - 4)}
    exefs_head = bytearray(MEDIA)
    body = bytearray()
    for i, (name, data) in enumerate(files.items()):
        struct.pack_into("<8sII", exefs_head, i * 16, name.encode(), len(body), len(data))
        exefs_head[MEDIA - (i + 1) * 0x20 : MEDIA - i * 0x20] = sha(data)
        body += data + bytes(-len(data) % MEDIA)
    exefs = bytes(exefs_head + body)
    exefs_off = 0x200 + len(exheader)
    romfs_off = align(exefs_off + len(exefs), 0x1000)
    out = bytearray(header) + exheader + exefs
    out += bytes(romfs_off - len(out)) + romfs
    out += bytes(-len(out) % MEDIA)
    struct.pack_into("<I", out, 0x104, len(out) // MEDIA)
    struct.pack_into("<I", out, 0x180, 0x400)
    struct.pack_into("<III", out, 0x1A0, exefs_off // MEDIA, len(exefs) // MEDIA, 1)
    struct.pack_into("<III", out, 0x1B0, romfs_off // MEDIA, len(romfs) // MEDIA, 1)
    out[0x1C0:0x1E0] = sha(exefs[:MEDIA])
    return bytes(out)


def cia(contents: list[bytes], *, encrypted_content: bool = False, meta: bytes = b"") -> bytes:
    sig = 0x13C
    head = 4 + sig
    info = head + 0xC4
    first = info + 64 * 0x24
    tmd = bytearray(first + 0x30 * len(contents))
    struct.pack_into(">I", tmd, 0, 0x00010004)
    struct.pack_into(">H", tmd, head + 0x9E, len(contents))
    for i, body in enumerate(contents):
        at = first + i * 0x30
        ctype = 1 if (encrypted_content and i == 0) else 0
        struct.pack_into(">IHHQ", tmd, at, i, i, ctype, len(body))
        tmd[at + 0x10 : at + 0x30] = sha(body)
    struct.pack_into(">HH", tmd, info, 0, len(contents))
    tmd[info + 4 : info + 0x24] = sha(bytes(tmd[first:]))
    tmd[head + 0xA4 : head + 0xC4] = sha(bytes(tmd[info:first]))
    content = b"".join(body + bytes(-len(body) % 16) for body in contents)
    cert, ticket = b"\xce" * 0xA00, b"\x7e" * 0x350
    header = bytearray(0x2020)
    struct.pack_into(
        "<IHHIIIIQ", header, 0, 0x2020, 0, 0, len(cert), len(ticket), len(tmd), len(meta), len(content)
    )
    out = bytearray()
    for i, part in enumerate((bytes(header), cert, ticket, bytes(tmd), content, meta)):
        if i:
            out += bytes(-len(out) % 64)
        out += part
    return bytes(out)
