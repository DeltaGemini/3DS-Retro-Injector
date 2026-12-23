"""Made-up 3DS files for tests: CGFX-like models, CBMD banners, NCCH and CIA containers.

Only the fields this project reads are real; the models are placeholder bytes with the names that matter.
"""

from __future__ import annotations

import hashlib
import struct

from nsui import lz11, texture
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


FORMAT_IDS = {name: n for n, name in texture.FORMATS.items()}


def cgfx(textures: list[tuple] = (), materials: dict[str, tuple[int, int, int]] | None = None) -> bytes:
    """A small CGFX with real texture and material objects, laid out where the reader looks.

    textures: (name, format, width, height, levels, pixels) with pixels for the first level, row-major.
    Materials sit in their own DICT, as they do inside a model."""
    out = bytearray(0x14 + 0x88)
    out[:4] = b"CGFX"
    struct.pack_into("<HHIII", out, 4, 0xFEFF, 0x14, 0x05000000, 0, 1)
    out[0x14:0x18] = b"DATA"
    fixups: list[tuple[int, int]] = []  # (field, target): relative offsets written at the end
    strings: list[tuple[int, str]] = []  # (field, text)

    def dict_(entries: list[tuple[str, int]]) -> int:
        at = len(out)
        out.extend(bytes(0x1C + 0x10 * len(entries)))
        out[at : at + 4] = b"DICT"
        struct.pack_into("<II", out, at + 4, 0x1C + 0x10 * len(entries), len(entries))
        for i, (name, target) in enumerate(entries):
            node = at + 0x1C + 0x10 * i
            strings.append((node + 8, name))
            fixups.append((node + 12, target))
        return at

    tex_objs = []
    for name, fmt, w, h, levels, px in textures:
        at = len(out)
        out.extend(bytes(0x5C))
        out[at : at + 8] = struct.pack("<I4s", 0x20000011, b"TXOB")
        strings.append((at + 0x0C, name))
        struct.pack_into("<II", out, at + 0x18, h, w)
        struct.pack_into("<I", out, at + 0x28, levels)
        struct.pack_into("<I", out, at + 0x34, FORMAT_IDS[fmt])
        data = texture.encode_with_mipmaps(px, fmt, w, h, levels)
        struct.pack_into("<I", out, at + 0x44, len(data))
        tex_objs.append((name, at, data))
    mat_objs = []
    for name, rgb in (materials or {}).items():
        at = len(out)
        out.extend(bytes(0x100))
        out[at : at + 8] = struct.pack("<I4s", 0x08000000, b"MTOB")
        strings.append((at + 0x0C, name))
        out[at + 0xD4 + 8 : at + 0xD8 + 8] = bytes((*rgb, 255))
        mat_objs.append((name, at))
    if tex_objs:
        struct.pack_into("<I", out, 0x14 + 8 + 8, len(tex_objs))
        fixups.append((0x14 + 12 + 8, dict_([(n, at) for n, at, _ in tex_objs])))
    if mat_objs:
        dict_(mat_objs)
    for name, at, data in tex_objs:
        out.extend(bytes(-len(out) % 0x80))
        fixups.append((at + 0x48, len(out)))
        out.extend(data)
    for field_at, text in strings:
        fixups.append((field_at, len(out)))
        out.extend(text.encode() + b"\0")
    for field_at, target in fixups:
        struct.pack_into("<i", out, field_at, target - field_at)
    struct.pack_into("<I", out, 0x0C, len(out))
    return bytes(out)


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


def gba_code(
    rom: bytes = b"\x2e\x00\x00\xea" + bytes(0x3FFC), *, ghosting: int = 0xFF, lid: int = 0
) -> bytes:
    """ExeFS .code of a GBA VC title: the ROM, the settings block, two descriptors and the .CAA tail."""
    settings = bytearray(0x324)
    struct.pack_into("<IIIHH", settings, 0, 0, len(rom), 0xF, 0xFFFF, lid)
    struct.pack_into("<I", settings, 0x20, ghosting)
    settings[0x24:0x324] = bytes(v for i in range(256) for v in (i, i, i))
    tail = bytearray(0x3C)  # 0xC padding, 2 descriptors, .CAA
    struct.pack_into("<4I", tail, 0x0C, 0, 0, len(rom), 0)
    struct.pack_into("<4I", tail, 0x1C, 1, len(rom), 0x324, 0)
    struct.pack_into("<4sIII", tail, 0x2C, b".CAA", 1, len(rom) + 0x330, 0x20)
    return rom + bytes(settings) + bytes(tail)


def ncch(
    banner: bytes,
    *,
    encrypted: bool = False,
    romfs: bytes = b"IVFC" + bytes(0x2FFC),
    code: bytes = b"\x01" * 0x300,
    compressed_code: bool = False,
) -> bytes:
    header = bytearray(0x200)
    header[0x100:0x104] = b"NCCH"
    header[0x188 + 7] = 0 if encrypted else 0x04
    exheader = bytearray(0x800)
    exheader[0x0D] = 1 if compressed_code else 0
    files = {".code": code, "banner": banner, "icon": b"SMDH" + bytes(0x36C0 - 4)}
    exefs_head = bytearray(MEDIA)
    body = bytearray()
    for i, (name, data) in enumerate(files.items()):
        struct.pack_into("<8sII", exefs_head, i * 16, name.encode(), len(body), len(data))
        exefs_head[MEDIA - (i + 1) * 0x20 : MEDIA - i * 0x20] = sha(data)
        body += data + bytes(-len(data) % MEDIA)
    exefs = bytes(exefs_head + body)
    exefs_off = 0x200 + len(exheader)
    romfs_off = align(exefs_off + len(exefs), 0x1000)
    out = bytearray(header) + bytes(exheader) + exefs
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
