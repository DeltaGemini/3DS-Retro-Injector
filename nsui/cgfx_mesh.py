"""Read the 3D shapes of a CGFX banner model, for the preview on the build page.

Only reads: nothing here changes a model. Layout from 3dbrew "CGFX" and checked on real banners
outside the repo. A model (CMDL) lists meshes; each mesh joins a shape (SOBJ) to a material (MTOB).
A shape holds vertex buffers (positions, normals, texture coordinates, bone indices and weights) and
sub-meshes; a sub-mesh holds index lists (faces) and the bones its vertices follow. Vertices are
moved by the skeleton's rest pose, so the result is the banner as it stands before it animates.
"""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass, field

from nsui import cgfx

# vertex attribute usages
POSITION, NORMAL, COLOUR, UV0, BONE_INDEX, BONE_WEIGHT = 0, 1, 3, 4, 7, 8
FORMATS = {0x1400: ("b", 1), 0x1401: ("B", 1), 0x1402: ("h", 2), 0x1403: ("H", 2), 0x1406: ("f", 4)}
INTERLEAVED, STREAM, FIXED = 0x40000002, 0x40000001, 0x80000000
MAX_VERTICES = 65536
CLAMP, BORDER, REPEAT, MIRROR = 0, 1, 2, 3  # PICA texture wrap modes

Matrix = tuple[float, ...]  # 3 x 4, row major
IDENTITY: Matrix = (1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0)


@dataclass
class Mesh:
    material: str
    texture: str | None
    colour: tuple[int, int, int, int]  # material diffuse, used when there is no texture
    wrap: tuple[int, int] = (REPEAT, REPEAT)  # how the texture repeats along u and v
    positions: list[float] = field(default_factory=list)  # x, y, z per vertex
    normals: list[float] = field(default_factory=list)
    uvs: list[float] = field(default_factory=list)  # u, v per vertex (v up, as on the GPU)
    indices: list[int] = field(default_factory=list)  # triangles


def _u32(b: bytes, at: int) -> int:
    return struct.unpack_from("<I", b, at)[0]


def _rel(b: bytes, at: int) -> int:
    return cgfx._rel(b, at)


def _list(b: bytes, at: int) -> list[int]:
    """A count followed by an offset to that many offsets."""
    count = _u32(b, at)
    if count > 4096:
        raise cgfx.CgfxError("A list in the model is too long.")
    if not count:
        return []
    start = _rel(b, at + 4)
    return [_rel(b, start + 4 * i) for i in range(count)]


def _mul(a: Matrix, c: Matrix) -> Matrix:
    out = []
    for r in range(3):
        for k in range(4):
            v = sum(a[r * 4 + j] * c[j * 4 + k] for j in range(3))
            out.append(v + (a[r * 4 + 3] if k == 3 else 0.0))
    return tuple(out)


def _srt(scale, rot, trans) -> Matrix:
    """Scale, then rotate about X, Y, Z (in that order), then move."""
    cx, sx = math.cos(rot[0]), math.sin(rot[0])
    cy, sy = math.cos(rot[1]), math.sin(rot[1])
    cz, sz = math.cos(rot[2]), math.sin(rot[2])
    r = (
        (cy * cz, sx * sy * cz - cx * sz, cx * sy * cz + sx * sz),
        (cy * sz, sx * sy * sz + cx * cz, cx * sy * sz - sx * cz),
        (-sy, sx * cy, cx * cy),
    )
    return tuple(
        v
        for row in range(3)
        for v in (r[row][0] * scale[0], r[row][1] * scale[1], r[row][2] * scale[2], trans[row])
    )


def _apply(m: Matrix, x: float, y: float, z: float, w: float = 1.0) -> tuple[float, float, float]:
    return (
        m[0] * x + m[1] * y + m[2] * z + m[3] * w,
        m[4] * x + m[5] * y + m[6] * z + m[7] * w,
        m[8] * x + m[9] * y + m[10] * z + m[11] * w,
    )


def _bones(b: bytes, skeleton: int) -> list[Matrix]:
    """Rest-pose world matrix of each bone, in bone order."""
    if b[skeleton + 4 : skeleton + 8] != b"SOBJ":
        return []
    entries = cgfx._dict(b, _rel(b, skeleton + 0x1C))
    raw = []
    for _, at in entries:
        parent = struct.unpack_from("<i", b, at + 0x0C)[0]
        scale = struct.unpack_from("<3f", b, at + 0x20)
        rot = struct.unpack_from("<3f", b, at + 0x2C)
        trans = struct.unpack_from("<3f", b, at + 0x38)
        raw.append((parent, _srt(scale, rot, trans)))
    world: list[Matrix | None] = [None] * len(raw)

    def get(i: int, depth: int = 0) -> Matrix:
        if world[i] is None:
            parent, local = raw[i]
            ok = 0 <= parent < len(raw) and parent != i and depth < 64
            world[i] = _mul(get(parent, depth + 1), local) if ok else local
        return world[i]

    return [get(i) for i in range(len(raw))]


def _wrap(b: bytes, tmap: int) -> tuple[int, int]:
    """Wrap modes from the mapper's GPU commands (register 0x83, texture unit 0 parameters)."""
    words = struct.unpack_from("<14I", b, tmap + 0x10)
    i = 0
    while i + 1 < len(words):
        header = words[i + 1]
        reg, extra = header & 0xFFFF, header >> 20 & 0xFF
        values = (words[i], *words[i + 2 : i + 2 + extra])
        for k, v in enumerate(values):
            if (reg + k if header >> 31 else reg) == 0x83:
                return v >> 8 & 7, v >> 12 & 7
        i += 2 + extra + (extra & 1)
    return REPEAT, REPEAT


def _material_texture(b: bytes, mat: int) -> tuple[str | None, tuple[int, int]]:
    """Name and wrap modes of the texture on the material's first texture mapper."""
    tmap = _rel(b, mat + 0x274) if _u32(b, mat + 0x274) else 0
    if not tmap or not 0 < tmap < len(b) - 0x48:
        return None, (REPEAT, REPEAT)
    ref = _rel(b, tmap + 8) if _u32(b, tmap + 8) else 0
    if not ref or b[ref + 4 : ref + 8] != b"TXOB" or not _u32(b, ref + 0x18):
        return None, (REPEAT, REPEAT)
    return cgfx._name(b, ref + 0x18), _wrap(b, tmap)


@dataclass
class _Attr:
    usage: int
    fmt: str
    size: int
    components: int
    scale: float
    data: int = 0  # start of the raw data
    stride: int = 0
    offset: int = 0
    fixed: tuple[float, ...] = ()


def _attributes(b: bytes, shape: int) -> tuple[list[_Attr], int]:
    """The shape's vertex attributes and its vertex count."""
    attrs: list[_Attr] = []
    count = 0
    for vb in _list(b, shape + 0x38):
        kind = _u32(b, vb)
        if kind == INTERLEAVED:
            length, data = _u32(b, vb + 0x14), _rel(b, vb + 0x18)
            stride = _u32(b, vb + 0x24)
            if stride:
                count = max(count, length // stride)
            for at in _list(b, vb + 0x28):
                fmt, size = FORMATS.get(_u32(b, at + 0x24), ("f", 4))
                attrs.append(
                    _Attr(
                        _u32(b, at + 4),
                        fmt,
                        size,
                        _u32(b, at + 0x28),
                        struct.unpack_from("<f", b, at + 0x2C)[0],
                        data,
                        stride,
                        _u32(b, at + 0x30),
                    )
                )
        elif kind == STREAM:
            fmt, size = FORMATS.get(_u32(b, vb + 0x24), ("f", 4))
            comps = _u32(b, vb + 0x28)
            length, data = _u32(b, vb + 0x14), _rel(b, vb + 0x18)
            if comps:
                count = max(count, length // (comps * size))
            scale = struct.unpack_from("<f", b, vb + 0x2C)[0]
            attrs.append(_Attr(_u32(b, vb + 4), fmt, size, comps, scale, data, comps * size, 0))
        elif kind == FIXED:
            comps = _u32(b, vb + 0x10)
            scale = struct.unpack_from("<f", b, vb + 0x14)[0]
            n = min(_u32(b, vb + 0x18), 4)
            values = struct.unpack_from(f"<{n}f", b, _rel(b, vb + 0x1C)) if n else ()
            attrs.append(_Attr(_u32(b, vb + 4), "f", 4, comps, scale, fixed=tuple(values)))
    if count > MAX_VERTICES:
        raise cgfx.CgfxError("The model has too many vertices.")
    return attrs, count


def _read(b: bytes, a: _Attr, i: int) -> tuple[float, ...]:
    if a.fixed:
        return a.fixed
    at = a.data + i * a.stride + a.offset
    vals = struct.unpack_from(f"<{a.components}{a.fmt}", b, at)
    return tuple(v * a.scale for v in vals) if a.scale not in (0.0, 1.0) else tuple(float(v) for v in vals)


def _faces(b: bytes, sub: int) -> list[int]:
    out: list[int] = []
    for face in _list(b, sub + 0x0C):
        for desc in _list(b, face):
            fmt = _u32(b, desc)
            mode = b[desc + 4]
            length, data = _u32(b, desc + 8), _rel(b, desc + 0x0C)
            code, size = ("H", 2) if fmt == 0x1403 else ("B", 1)
            idx = list(struct.unpack_from(f"<{length // size}{code}", b, data))
            if mode == 0:  # triangles
                out += idx[: len(idx) - len(idx) % 3]
            elif mode == 1:  # strip
                for k in range(len(idx) - 2):
                    tri = idx[k : k + 3] if k % 2 == 0 else [idx[k + 1], idx[k], idx[k + 2]]
                    out += tri
            elif mode == 2:  # fan
                for k in range(1, len(idx) - 1):
                    out += [idx[0], idx[k], idx[k + 1]]
    return out


def _shape_meshes(b: bytes, shape: int, bones: list[Matrix], mesh: Mesh) -> None:
    attrs, count = _attributes(b, shape)
    by = {a.usage: a for a in attrs}
    if POSITION not in by or not count:
        return
    for sub in _list(b, shape + 0x2C):
        bone_ids = [_u32(b, _rel(b, sub + 4) + 4 * k) for k in range(min(_u32(b, sub), 64))]
        skinning = _u32(b, sub + 8)
        idx = _faces(b, sub)
        used = sorted({i for i in idx if i < count})
        remap = {}
        for i in used:
            if skinning == 0 or BONE_INDEX not in by:
                bone = bone_ids[0] if bone_ids else -1
                m = bones[bone] if 0 <= bone < len(bones) else IDENTITY
            else:
                ids = _read(b, by[BONE_INDEX], i)
                weights = _read(b, by[BONE_WEIGHT], i) if BONE_WEIGHT in by and skinning == 2 else (1.0,)
                acc = [0.0] * 12
                total = 0.0
                for k, w in enumerate(weights[: len(ids)]):
                    local = int(ids[k])
                    bone = bone_ids[local] if local < len(bone_ids) else -1
                    if w <= 0 or not 0 <= bone < len(bones):
                        continue
                    acc = [x + w * y for x, y in zip(acc, bones[bone], strict=True)]
                    total += w
                m = tuple(x / total for x in acc) if total else IDENTITY
            x, y, z = _read(b, by[POSITION], i)[:3]
            remap[i] = len(mesh.positions) // 3
            mesh.positions += _apply(m, x, y, z)
            if NORMAL in by:
                n = _apply(m, *_read(b, by[NORMAL], i)[:3], w=0.0)
                length = math.sqrt(sum(c * c for c in n)) or 1.0
                mesh.normals += (c / length for c in n)
            else:
                mesh.normals += (0.0, 0.0, 1.0)
            mesh.uvs += _read(b, by[UV0], i)[:2] if UV0 in by else (0.0, 0.0)
        mesh.indices += [remap[i] for i in idx if i in remap]


def meshes(b: bytes) -> list[Mesh]:
    """Every visible mesh of the first model in the file, in world space at rest."""
    cgfx._check(b)
    data = struct.unpack_from("<H", b, 6)[0]
    if b[data : data + 4] != b"DATA" or not _u32(b, data + 8):
        raise cgfx.CgfxError("The banner has no 3D model.")
    try:
        models = cgfx._dict(b, _rel(b, data + 12))
        if not models:
            raise cgfx.CgfxError("The banner has no 3D model.")
        cmdl = models[0][1]
        if b[cmdl + 4 : cmdl + 8] != b"CMDL":
            raise cgfx.CgfxError("The banner's model is not one this can read.")
        skeletal = bool(_u32(b, cmdl) & 0x80)
        bones = _bones(b, _rel(b, cmdl + 0xE0)) if skeletal and _u32(b, cmdl + 0xE0) else []
        mats = cgfx._dict(b, _rel(b, cmdl + 0xC0)) if _u32(b, cmdl + 0xBC) else []
        shapes = _list(b, cmdl + 0xC4)
        out = []
        for m in _list(b, cmdl + 0xB4):
            if b[m + 4 : m + 8] != b"SOBJ":
                continue
            shape_i, mat_i = _u32(b, m + 0x18), _u32(b, m + 0x1C)
            if shape_i >= len(shapes) or not b[m + 0x24] & 1:
                continue
            name, mat = mats[mat_i] if mat_i < len(mats) else ("", 0)
            colour = tuple(b[mat + 0xD4 + 8 : mat + 0xD4 + 12]) if mat else (200, 200, 200, 255)
            tex, wrap = _material_texture(b, mat) if mat else (None, (REPEAT, REPEAT))
            mesh = Mesh(name, tex, colour, wrap)
            _shape_meshes(b, shapes[shape_i], bones, mesh)
            if mesh.indices:
                out.append(mesh)
        return out
    except (struct.error, IndexError, ValueError, RecursionError) as exc:
        if isinstance(exc, cgfx.CgfxError):
            raise
        raise cgfx.CgfxError(f"The banner's 3D model could not be read ({exc}).") from exc
