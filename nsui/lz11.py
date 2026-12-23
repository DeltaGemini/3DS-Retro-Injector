"""LZ11, the Nintendo LZ77 variant used for the 3D models inside a 3DS banner (CBMD).

Stream: 0x11, the decompressed size (3 bytes little-endian, or 0 and then 4 bytes), then groups of a
flag byte and eight blocks, highest bit first. A clear bit is one literal byte; a set bit is a copy of
earlier output, `disp` bytes back (1-4096), in one of three length encodings selected by the top nibble.
"""

from __future__ import annotations

WINDOW = 0x1000
MIN_MATCH = 3
MAX_MATCH = 0x10110  # 0x111 + 0xFFFF
CHAIN_LIMIT = 96  # candidates tried per position: plenty for banner models


class LZ11Error(ValueError):
    pass


def decompress(data: bytes) -> bytes:
    """Decompress one LZ11 stream. Trailing padding after the stream is ignored."""
    if len(data) < 4 or data[0] != 0x11:
        raise LZ11Error("Not LZ11 data.")
    size = int.from_bytes(data[1:4], "little")
    pos = 4
    if size == 0:
        if len(data) < 8:
            raise LZ11Error("Truncated LZ11 header.")
        size = int.from_bytes(data[4:8], "little")
        pos = 8
    out = bytearray()
    try:
        while len(out) < size:
            flags = data[pos]
            pos += 1
            for bit in range(7, -1, -1):
                if len(out) >= size:
                    break
                if not flags >> bit & 1:
                    out.append(data[pos])
                    pos += 1
                    continue
                b0 = data[pos]
                kind = b0 >> 4
                if kind == 0:
                    b1, b2 = data[pos + 1], data[pos + 2]
                    length = ((b0 & 0xF) << 4 | b1 >> 4) + 0x11
                    disp = ((b1 & 0xF) << 8 | b2) + 1
                    pos += 3
                elif kind == 1:
                    b1, b2, b3 = data[pos + 1], data[pos + 2], data[pos + 3]
                    length = ((b0 & 0xF) << 12 | b1 << 4 | b2 >> 4) + 0x111
                    disp = ((b2 & 0xF) << 8 | b3) + 1
                    pos += 4
                else:
                    b1 = data[pos + 1]
                    length = kind + 1
                    disp = ((b0 & 0xF) << 8 | b1) + 1
                    pos += 2
                if disp > len(out):
                    raise LZ11Error("LZ11 copy reaches before the start of the data.")
                start = len(out) - disp
                for i in range(length):  # byte by byte: copies may overlap their own output
                    out.append(out[start + i])
    except IndexError as exc:
        raise LZ11Error("Truncated LZ11 data.") from exc
    return bytes(out[:size])


def _header(size: int) -> bytearray:
    if 0 < size < 1 << 24:  # a zero short size means "the 4-byte size follows"
        return bytearray([0x11, *size.to_bytes(3, "little")])
    return bytearray([0x11, 0, 0, 0, *size.to_bytes(4, "little")])


def compress(data: bytes) -> bytes:
    """Greedy LZ11 with a hash chain over 3-byte prefixes. Output is padded to 4 bytes."""
    size = len(data)
    out = _header(size)
    heads: dict[bytes, list[int]] = {}
    pos = 0

    def remember(p: int) -> None:
        if p + MIN_MATCH <= size:
            heads.setdefault(data[p : p + MIN_MATCH], []).append(p)

    while pos < size:
        flag_at = len(out)
        out.append(0)
        flags = 0
        for bit in range(7, -1, -1):
            if pos >= size:
                break
            best_len, best_disp = 0, 0
            chain = heads.get(data[pos : pos + MIN_MATCH]) if pos + MIN_MATCH <= size else None
            if chain:
                limit = min(MAX_MATCH, size - pos)
                tried = 0
                for cand in reversed(chain):
                    disp = pos - cand
                    if disp > WINDOW:
                        break
                    length = MIN_MATCH
                    # compare 16 bytes at a time while they match, then byte by byte (same result)
                    while (
                        length + 16 <= limit
                        and data[cand + length : cand + length + 16] == data[pos + length : pos + length + 16]
                    ):
                        length += 16
                    while length < limit and data[cand + length] == data[pos + length]:
                        length += 1
                    if length > best_len:
                        best_len, best_disp = length, disp
                        if length == limit:
                            break
                    tried += 1
                    if tried >= CHAIN_LIMIT:
                        break
                if len(chain) > 4 * CHAIN_LIMIT:  # old entries are outside the window anyway
                    del chain[: len(chain) - CHAIN_LIMIT]
            if best_len >= MIN_MATCH:
                flags |= 1 << bit
                d = best_disp - 1
                if best_len <= 0x10:
                    out += bytes([(best_len - 1) << 4 | d >> 8, d & 0xFF])
                elif best_len <= 0x110:
                    n = best_len - 0x11
                    out += bytes([n >> 4, (n & 0xF) << 4 | d >> 8, d & 0xFF])
                else:
                    n = best_len - 0x111
                    out += bytes([0x10 | n >> 12, n >> 4 & 0xFF, (n & 0xF) << 4 | d >> 8, d & 0xFF])
                setdefault = heads.setdefault
                for p in range(pos, min(pos + best_len, size - MIN_MATCH + 1)):  # remember() inlined
                    setdefault(data[p : p + MIN_MATCH], []).append(p)
                pos += best_len
            else:
                remember(pos)
                out.append(data[pos])
                pos += 1
        out[flag_at] = flags
    out += b"\0" * (-len(out) % 4)
    return bytes(out)
