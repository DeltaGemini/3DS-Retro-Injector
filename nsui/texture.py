"""3DS (PICA200) texture pixel formats: decode to RGBA and encode back, mipmaps included.

Pixels are kept in storage order (rows as the GPU lays them out), so a decode followed by an encode gives
back the same bytes. Within a level, the image is cut into 8x8 tiles (rows of tiles, left to right), and
each tile lists its 64 pixels in Morton (Z) order. ETC1 tiles hold four 4x4 blocks in Z order, each block
a little-endian 64-bit word (ETC1A4: preceded by 64 bits of 4-bit alpha).
"""

from __future__ import annotations

import functools
import struct

Pixel = tuple[int, int, int, int]

# PICA200 format number -> name
FORMATS = {
    0: "RGBA8", 1: "RGB8", 2: "RGBA5551", 3: "RGB565", 4: "RGBA4", 5: "LA8", 6: "HILO8",
    7: "L8", 8: "A8", 9: "LA4", 10: "L4", 11: "A4", 12: "ETC1", 13: "ETC1A4",
}  # fmt: skip
BITS = {"RGBA8": 32, "RGB8": 24, "RGBA5551": 16, "RGB565": 16, "RGBA4": 16, "LA8": 16, "L8": 8, "A8": 8,
        "LA4": 8, "L4": 4, "A4": 4, "ETC1": 4, "ETC1A4": 8}  # fmt: skip
SUPPORTED = set(BITS)


class TextureError(ValueError):
    pass


def _morton(i: int) -> tuple[int, int]:
    x = y = 0
    for bit in range(3):
        x |= (i >> (2 * bit) & 1) << bit
        y |= (i >> (2 * bit + 1) & 1) << bit
    return x, y


MORTON = [_morton(i) for i in range(64)]


def level_size(fmt: str, width: int, height: int) -> int:
    return width * height * BITS[fmt] // 8


def levels_size(fmt: str, width: int, height: int, levels: int) -> int:
    return sum(level_size(fmt, max(width >> n, 8), max(height >> n, 8)) for n in range(levels))


# --- plain formats -------------------------------------------------------------------------------


def _unpack(fmt: str, v: bytes) -> Pixel:
    if fmt == "RGBA8":
        return v[3], v[2], v[1], v[0]
    if fmt == "RGB8":
        return v[2], v[1], v[0], 255
    if fmt == "LA8":
        return v[1], v[1], v[1], v[0]
    if fmt == "L8":
        return v[0], v[0], v[0], 255
    if fmt == "A8":
        return 255, 255, 255, v[0]
    if fmt == "LA4":
        return (v[0] >> 4) * 17, (v[0] >> 4) * 17, (v[0] >> 4) * 17, (v[0] & 15) * 17
    c = v[0] | v[1] << 8
    if fmt == "RGB565":
        return (c >> 11) * 255 // 31, (c >> 5 & 63) * 255 // 63, (c & 31) * 255 // 31, 255
    if fmt == "RGBA5551":
        return (c >> 11) * 255 // 31, (c >> 6 & 31) * 255 // 31, (c >> 1 & 31) * 255 // 31, 255 * (c & 1)
    if fmt == "RGBA4":
        return (c >> 12) * 17, (c >> 8 & 15) * 17, (c >> 4 & 15) * 17, (c & 15) * 17
    raise TextureError(f"Unsupported texture format {fmt}.")


def _q(v: int, bits: int) -> int:
    return (v * ((1 << bits) - 1) + 127) // 255


def _pack(fmt: str, p: Pixel) -> bytes:
    r, g, b, a = p
    if fmt == "RGBA8":
        return bytes((a, b, g, r))
    if fmt == "RGB8":
        return bytes((b, g, r))
    if fmt == "LA8":
        return bytes((a, (r * 77 + g * 151 + b * 28) >> 8))
    if fmt == "L8":
        return bytes(((r * 77 + g * 151 + b * 28) >> 8,))
    if fmt == "A8":
        return bytes((a,))
    if fmt == "LA4":
        return bytes((_q((r * 77 + g * 151 + b * 28) >> 8, 4) << 4 | _q(a, 4),))
    if fmt == "RGB565":
        c = _q(r, 5) << 11 | _q(g, 6) << 5 | _q(b, 5)
    elif fmt == "RGBA5551":
        c = _q(r, 5) << 11 | _q(g, 5) << 6 | _q(b, 5) << 1 | (1 if a >= 128 else 0)
    elif fmt == "RGBA4":
        c = _q(r, 4) << 12 | _q(g, 4) << 8 | _q(b, 4) << 4 | _q(a, 4)
    else:
        raise TextureError(f"Unsupported texture format {fmt}.")
    return struct.pack("<H", c)


# --- ETC1 ---------------------------------------------------------------------------------------

ETC_TABLES = ((2, 8), (5, 17), (9, 29), (13, 42), (18, 60), (24, 80), (33, 106), (47, 183))


def _clamp(v: float) -> int:
    return 0 if v < 0 else 255 if v > 255 else int(v)


def _ext5(v: int) -> int:
    return v << 3 | v >> 2


def _ext4(v: int) -> int:
    return v << 4 | v


def _etc_modifiers(t: int) -> tuple[int, int, int, int]:
    small, large = ETC_TABLES[t]
    return small, large, -small, -large  # index = msb << 1 | lsb


def _etc_decode_block(word: int) -> list[list[tuple[int, int, int]]]:
    hi, lo = word >> 32, word & 0xFFFFFFFF
    flip = hi & 1
    if hi >> 1 & 1:
        r, g, b = hi >> 27 & 31, hi >> 19 & 31, hi >> 11 & 31
        dr, dg, db = ((hi >> s & 7) - (8 if hi >> s & 4 else 0) for s in (24, 16, 8))
        bases = (
            (_ext5(r), _ext5(g), _ext5(b)),
            (_ext5((r + dr) & 31), _ext5((g + dg) & 31), _ext5((b + db) & 31)),
        )
    else:
        bases = (
            tuple(_ext4(hi >> s & 15) for s in (28, 20, 12)),
            tuple(_ext4(hi >> s & 15) for s in (24, 16, 8)),
        )
    tables = (_etc_modifiers(hi >> 5 & 7), _etc_modifiers(hi >> 2 & 7))
    out = [[(0, 0, 0)] * 4 for _ in range(4)]
    for x in range(4):
        for y in range(4):
            i = x * 4 + y
            half = (y >= 2) if flip else (x >= 2)
            m = tables[half][(lo >> (16 + i) & 1) << 1 | (lo >> i & 1)]
            base = bases[half]
            out[y][x] = (_clamp(base[0] + m), _clamp(base[1] + m), _clamp(base[2] + m))
    return out


def _etc_half_error(pixels, base, table) -> tuple[int, list[int]]:
    """Squared error of the best modifier for each pixel, and those modifiers (the first on a tie)."""
    b0, b1, b2 = base
    cands = [(_clamp(b0 + m), _clamp(b1 + m), _clamp(b2 + m)) for m in _etc_modifiers(table)]
    total, picks = 0, []
    for p in pixels:
        p0, p1, p2 = p[0], p[1], p[2]
        best, best_i = None, 0
        for idx, (c0, c1, c2) in enumerate(cands):
            e = (c0 - p0) * (c0 - p0) + (c1 - p1) * (c1 - p1) + (c2 - p2) * (c2 - p2)
            if best is None or e < best:
                best, best_i = e, idx
        total += best
        picks.append(best_i)
    return total, picks


@functools.lru_cache(maxsize=4096)
def _etc_encode_flat(flat: tuple) -> int:
    """_etc_encode_block for 16 RGB pixels, row by row. Banners repeat blocks (flat colour, edges)."""
    return _etc_encode_block([list(flat[y * 4 : y * 4 + 4]) for y in range(4)])


def _etc_encode_block(block: list[list[tuple[int, int, int]]]) -> int:
    """Pick flip, mode, base colours and tables by trying them all (blocks are few in a banner)."""
    best = None
    flat = [block[y][x] for y in range(4) for x in range(4)]
    flips = (0,) if len(set(flat)) == 1 else (0, 1)
    for flip in flips:
        halves = ([], [])
        index = ([], [])
        for x in range(4):
            for y in range(4):
                h = (y >= 2) if flip else (x >= 2)
                halves[h].append(block[y][x])
                index[h].append(x * 4 + y)
        avg = [tuple(sum(p[c] for p in half) / len(half) for c in range(3)) for half in halves]
        b5 = [tuple(min(31, max(0, round(v * 31 / 255))) for v in a) for a in avg]
        delta = [max(-4, min(3, b5[1][c] - b5[0][c])) for c in range(3)]
        candidates = [
            (1, (tuple(_ext5(v) for v in b5[0]), tuple(_ext5(b5[0][c] + delta[c]) for c in range(3)))),
        ]
        b4 = [tuple(min(15, max(0, round(v * 15 / 255))) for v in a) for a in avg]
        candidates.append((0, (tuple(_ext4(v) for v in b4[0]), tuple(_ext4(v) for v in b4[1]))))
        for diff, bases in candidates:
            err, choice = 0, []
            for h in (0, 1):
                options = [(*_etc_half_error(halves[h], bases[h], t), t) for t in range(8)]
                e, picks, t = min(options, key=lambda o: o[0])
                err += e
                choice.append((t, picks))
            if best is None or err < best[0]:
                best = (err, flip, diff, choice, index, b5, delta, b4)
    _err, flip, diff, choice, index, b5, delta, b4 = best
    if diff:
        hi = (b5[0][0] << 27 | (delta[0] & 7) << 24 | b5[0][1] << 19 | (delta[1] & 7) << 16
              | b5[0][2] << 11 | (delta[2] & 7) << 8)  # fmt: skip
    else:
        hi = (
            b4[0][0] << 28 | b4[1][0] << 24 | b4[0][1] << 20 | b4[1][1] << 16 | b4[0][2] << 12 | b4[1][2] << 8
        )
    hi |= choice[0][0] << 5 | choice[1][0] << 2 | diff << 1 | flip
    lo = 0
    for h in (0, 1):
        for i, pick in zip(index[h], choice[h][1], strict=True):
            lo |= (pick >> 1) << (16 + i) | (pick & 1) << i
    return hi << 32 | lo


# --- levels --------------------------------------------------------------------------------------


def decode_level(data: bytes, fmt: str, width: int, height: int) -> list[Pixel]:
    """Return width*height RGBA pixels, row-major."""
    if fmt not in SUPPORTED:
        raise TextureError(f"Unsupported texture format {fmt}.")
    if len(data) < level_size(fmt, width, height):
        raise TextureError("Texture data is shorter than its size.")
    px: list[Pixel] = [(0, 0, 0, 0)] * (width * height)
    pos = 0
    if fmt in ("ETC1", "ETC1A4"):
        for ty in range(0, height, 8):
            for tx in range(0, width, 8):
                for by, bx in ((0, 0), (0, 4), (4, 0), (4, 4)):
                    alpha = None
                    if fmt == "ETC1A4":
                        alpha = struct.unpack_from("<Q", data, pos)[0]
                        pos += 8
                    rgb = _etc_decode_block(struct.unpack_from("<Q", data, pos)[0])
                    pos += 8
                    for y in range(4):
                        for x in range(4):
                            a = 255 if alpha is None else (alpha >> (4 * (x * 4 + y)) & 15) * 17
                            px[(ty + by + y) * width + tx + bx + x] = (*rgb[y][x], a)
        return px
    if fmt in ("L4", "A4"):
        for ty in range(0, height, 8):
            for tx in range(0, width, 8):
                for i in range(64):
                    x, y = MORTON[i]
                    v = (data[pos + i // 2] >> (4 * (i & 1)) & 15) * 17
                    px[(ty + y) * width + tx + x] = (v, v, v, 255) if fmt == "L4" else (255, 255, 255, v)
                pos += 32
        return px
    step = BITS[fmt] // 8
    for ty in range(0, height, 8):
        for tx in range(0, width, 8):
            for i in range(64):
                x, y = MORTON[i]
                px[(ty + y) * width + tx + x] = _unpack(fmt, data[pos : pos + step])
                pos += step
    return px


def encode_level(px: list[Pixel], fmt: str, width: int, height: int) -> bytes:
    if fmt not in SUPPORTED:
        raise TextureError(f"Unsupported texture format {fmt}.")
    out = bytearray()
    if fmt in ("ETC1", "ETC1A4"):
        for ty in range(0, height, 8):
            for tx in range(0, width, 8):
                for by, bx in ((0, 0), (0, 4), (4, 0), (4, 4)):
                    block = [[px[(ty + by + y) * width + tx + bx + x] for x in range(4)] for y in range(4)]
                    if fmt == "ETC1A4":
                        alpha = 0
                        for x in range(4):
                            for y in range(4):
                                alpha |= _q(block[y][x][3], 4) << (4 * (x * 4 + y))
                        out += struct.pack("<Q", alpha)
                    flat = tuple(p[:3] for row in block for p in row)
                    out += struct.pack("<Q", _etc_encode_flat(flat))
        return bytes(out)
    if fmt in ("L4", "A4"):
        for ty in range(0, height, 8):
            for tx in range(0, width, 8):
                tile = bytearray(32)
                for i in range(64):
                    x, y = MORTON[i]
                    r, g, b, a = px[(ty + y) * width + tx + x]
                    v = _q((r * 77 + g * 151 + b * 28) >> 8 if fmt == "L4" else a, 4)
                    tile[i // 2] |= v << (4 * (i & 1))
                out += tile
        return bytes(out)
    for ty in range(0, height, 8):
        for tx in range(0, width, 8):
            for i in range(64):
                x, y = MORTON[i]
                out += _pack(fmt, px[(ty + y) * width + tx + x])
    return bytes(out)


def downscale(px: list[Pixel], width: int, height: int) -> list[Pixel]:
    """Half size, averaging 2x2 boxes."""
    w, h = width // 2, height // 2
    out = []
    for y in range(h):
        for x in range(w):
            quad = (px[2 * y * width + 2 * x], px[2 * y * width + 2 * x + 1],
                    px[(2 * y + 1) * width + 2 * x], px[(2 * y + 1) * width + 2 * x + 1])  # fmt: skip
            out.append(tuple((sum(q[c] for q in quad) + 2) // 4 for c in range(4)))
    return out


def encode_with_mipmaps(px: list[Pixel], fmt: str, width: int, height: int, levels: int) -> bytes:
    out = bytearray()
    for n in range(levels):
        out += encode_level(px, fmt, width, height)
        if n + 1 < levels:
            px, width, height = downscale(px, width, height), width // 2, height // 2
    return bytes(out)
