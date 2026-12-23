"""A made-up CGFX banner model with a real mesh, for the preview tests (no Nintendo data).

One model (CMDL) with a two-bone skeleton, one material that maps the texture ``COMMON3`` (repeating),
one shape: a quad of two triangles from an interleaved vertex buffer (position, normal, uv) moved by
bone 1, which sits 2 units above bone 0.
"""

from __future__ import annotations

import struct

from cia_factory import FORMAT_IDS, cbmd

from nsui import texture

QUAD = [(-1.0, -1.0, 0.0), (1.0, -1.0, 0.0), (-1.0, 1.0, 0.0), (1.0, 1.0, 0.0)]
UVS = [(0.0, 0.0), (1.0, 0.0), (0.0, 1.0), (1.0, 1.0)]
LIFT = 2.0


class _Out:
    def __init__(self) -> None:
        self.b = bytearray()
        self.fix: list[tuple[int, int]] = []
        self.names: list[tuple[int, str]] = []

    def alloc(self, size: int, align: int = 4) -> int:
        self.b.extend(bytes(-len(self.b) % align))
        at = len(self.b)
        self.b.extend(bytes(size))
        return at

    def u32(self, at: int, *values: int) -> None:
        struct.pack_into(f"<{len(values)}I", self.b, at, *values)

    def f32(self, at: int, *values: float) -> None:
        struct.pack_into(f"<{len(values)}f", self.b, at, *values)

    def ptr(self, field: int, target: int) -> None:
        self.fix.append((field, target))

    def name(self, field: int, text: str) -> None:
        self.names.append((field, text))

    def plist(self, count_at: int, targets: list[int]) -> None:
        """A count, then an offset to a list of offsets."""
        self.u32(count_at, len(targets))
        lst = self.alloc(4 * len(targets))
        self.ptr(count_at + 4, lst)
        for i, t in enumerate(targets):
            self.ptr(lst + 4 * i, t)

    def dict(self, entries: list[tuple[str, int]]) -> int:
        at = self.alloc(0x1C + 0x10 * len(entries))
        self.b[at : at + 4] = b"DICT"
        self.u32(at + 4, 0x1C + 0x10 * len(entries), len(entries))
        for i, (text, target) in enumerate(entries):
            node = at + 0x1C + 0x10 * i
            self.name(node + 8, text)
            self.ptr(node + 12, target)
        return at

    def finish(self) -> bytes:
        for field, text in self.names:
            self.fix.append((field, len(self.b)))
            self.b.extend(text.encode() + b"\0")
        for field, target in self.fix:
            struct.pack_into("<i", self.b, field, target - field)
        struct.pack_into("<I", self.b, 0x0C, len(self.b))
        return bytes(self.b)


def mesh_model(colour: tuple[int, int, int] = (128, 128, 128)) -> bytes:
    o = _Out()
    o.alloc(0x14 + 0x80)
    o.b[:4] = b"CGFX"
    struct.pack_into("<HHIII", o.b, 4, 0xFEFF, 0x14, 0x05000000, 0, 1)
    o.b[0x14:0x18] = b"DATA"
    data = 0x14

    # texture
    w = h = 8
    px = [(*colour, 255)] * (w * h)
    tex = o.alloc(0x5C)
    o.b[tex : tex + 8] = struct.pack("<I4s", 0x20000011, b"TXOB")
    o.name(tex + 0x0C, "COMMON3")
    o.u32(tex + 0x18, h, w)
    o.u32(tex + 0x28, 1)
    o.u32(tex + 0x34, FORMAT_IDS["RGBA8"])
    raw = texture.encode_with_mipmaps(px, "RGBA8", w, h, 1)
    o.u32(tex + 0x44, len(raw))
    raw_at = o.alloc(len(raw), 0x80)
    o.b[raw_at : raw_at + len(raw)] = raw
    o.ptr(tex + 0x48, raw_at)

    # material, its texture mapper and the reference to the texture
    mat = o.alloc(0x300)
    o.b[mat : mat + 8] = struct.pack("<I4s", 0x08000000, b"MTOB")
    o.name(mat + 0x0C, "COMMON3")
    o.b[mat + 0xD4 + 8 : mat + 0xD8 + 8] = bytes((255, 255, 255, 255))
    tmap = o.alloc(0x48)
    o.u32(tmap, 0x80000000)
    o.u32(tmap + 0x10, 0x00002206, 0x000F0083)  # GPU command: texture unit 0 wrap = repeat
    o.ptr(mat + 0x274, tmap)
    ref = o.alloc(0x24)
    o.b[ref : ref + 8] = struct.pack("<I4s", 0x20000004, b"TXOB")
    o.name(ref + 0x18, "COMMON3")
    o.ptr(tmap + 8, ref)

    # vertex buffer: interleaved position, normal, uv
    stride = 32
    verts = bytearray()
    for (x, y, z), (u, v) in zip(QUAD, UVS, strict=True):
        verts += struct.pack("<8f", x, y, z, 0.0, 0.0, 1.0, u, v)
    vdata = o.alloc(len(verts))
    o.b[vdata : vdata + len(verts)] = verts
    attrs = []
    for usage, comps, offset in ((0, 3, 0), (1, 3, 12), (4, 2, 24)):
        a = o.alloc(0x34)
        o.u32(a, 0x40000001, usage)
        o.u32(a + 0x24, 0x1406, comps)
        o.f32(a + 0x2C, 1.0)
        o.u32(a + 0x30, offset)
        attrs.append(a)
    vb = o.alloc(0x30)
    o.u32(vb, 0x40000002)
    o.u32(vb + 0x14, len(verts))
    o.ptr(vb + 0x18, vdata)
    o.u32(vb + 0x24, stride)
    o.plist(vb + 0x28, attrs)

    # sub-mesh: indices, bone 1, no skinning
    idx = bytes((0, 1, 2, 2, 1, 3))
    idx_at = o.alloc(len(idx))
    o.b[idx_at : idx_at + len(idx)] = idx
    desc = o.alloc(0x10)
    o.u32(desc, 0x1401, 0x100, len(idx))
    o.ptr(desc + 0x0C, idx_at)
    face = o.alloc(0x08)
    o.plist(face, [desc])
    bones_list = o.alloc(4)
    o.u32(bones_list, 1)
    sub = o.alloc(0x14)
    o.u32(sub, 1)
    o.ptr(sub + 4, bones_list)
    o.plist(sub + 0x0C, [face])

    shape = o.alloc(0x40)
    o.b[shape : shape + 8] = struct.pack("<I4s", 0x10000001, b"SOBJ")
    o.plist(shape + 0x2C, [sub])
    o.plist(shape + 0x38, [vb])

    mesh = o.alloc(0x30)
    o.b[mesh : mesh + 8] = struct.pack("<I4s", 0x01000000, b"SOBJ")
    o.u32(mesh + 0x18, 0, 0)
    o.b[mesh + 0x24] = 1  # visible

    # skeleton: bone 0 at the origin, bone 1 above it
    bones = []
    for i, (parent, lift) in enumerate(((-1, 0.0), (0, LIFT))):
        bone = o.alloc(0xD0)
        o.name(bone, f"bone{i}")
        struct.pack_into("<Ii", o.b, bone + 8, i, parent)
        o.f32(bone + 0x20, 1.0, 1.0, 1.0, 0.0, 0.0, 0.0, 0.0, lift, 0.0)
        bones.append((f"bone{i}", bone))
    skel = o.alloc(0x30)
    o.b[skel : skel + 8] = struct.pack("<I4s", 0x02000000, b"SOBJ")
    o.u32(skel + 0x18, len(bones))
    o.ptr(skel + 0x1C, o.dict(bones))

    cmdl = o.alloc(0x100)
    o.b[cmdl : cmdl + 8] = struct.pack("<I4s", 0x40000092, b"CMDL")
    o.plist(cmdl + 0xB4, [mesh])
    o.u32(cmdl + 0xBC, 1)
    o.ptr(cmdl + 0xC0, o.dict([("COMMON3", mat)]))
    o.plist(cmdl + 0xC4, [shape])
    o.ptr(cmdl + 0xE0, skel)

    o.u32(data + 8, 1)
    o.ptr(data + 12, o.dict([("COMMON", cmdl)]))
    o.u32(data + 16, 1)
    o.ptr(data + 20, o.dict([("COMMON3", tex)]))
    return o.finish()


def mesh_banner(colour: tuple[int, int, int] = (128, 128, 128)) -> bytes:
    """A CBMD banner whose shared model is ``mesh_model``."""
    return cbmd({}, common=mesh_model(colour))
