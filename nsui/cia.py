"""Read and rewrite the banner of an installable 3DS title (.cia), without external tools.

Only what a banner swap needs is touched (layouts from 3dbrew):

* CIA: header, certificate chain, ticket, TMD, contents, meta; each section starts on a 64-byte boundary.
* TMD (big-endian): content info records hash the content chunk records, which hold each content's
  size and SHA-256. The main content (index 0) is an NCCH.
* NCCH: the ExeFS holds ``banner``; its header lists up to 10 files with a SHA-256 for each, and the
  NCCH header holds a SHA-256 of the ExeFS header. If the ExeFS grows, the RomFS after it moves.

Encrypted titles are refused: injects and homebrew are not encrypted. Signatures are not redone; consoles
that install injects already ignore them.
"""

from __future__ import annotations

import hashlib
import struct
from collections.abc import Callable
from dataclasses import dataclass

MEDIA = 0x200
EXEFS_FILES = 10
NO_CRYPTO = 0x04  # NCCH flags[7]
TMD_SIG_SIZES = {
    0x010000: 0x23C,
    0x010001: 0x13C,
    0x010002: 0x7C,
    0x010003: 0x23C,
    0x010004: 0x13C,
    0x010005: 0x7C,
}
TMD_HEADER = 0xC4
INFO_RECORDS = 64
INFO_SIZE = 0x24
CHUNK_SIZE = 0x30


class CiaError(ValueError):
    pass


def _align(value: int, to: int) -> int:
    return value + (-value % to)


def _sha(data: bytes) -> bytes:
    return hashlib.sha256(data).digest()


# --- NCCH / ExeFS ------------------------------------------------------------------------


def _exefs_files(exefs: bytes) -> list[tuple[str, int, int]]:
    files = []
    for i in range(EXEFS_FILES):
        name, offset, size = struct.unpack_from("<8sII", exefs, i * 16)
        name = name.rstrip(b"\0").decode("ascii", "replace")
        if name:
            files.append((name, offset, size))
    return files


def _build_exefs(old: bytes, files: list[tuple[str, int, int]], contents: dict[str, bytes]) -> bytes:
    header = bytearray(old[:MEDIA])
    header[: EXEFS_FILES * 16] = bytes(EXEFS_FILES * 16)
    header[0xC0:MEDIA] = bytes(MEDIA - 0xC0)
    body = bytearray()
    for i, (name, _offset, _size) in enumerate(files):
        data = contents[name]
        struct.pack_into("<8sII", header, i * 16, name.encode(), len(body), len(data))
        header[MEDIA - (i + 1) * 0x20 : MEDIA - i * 0x20] = _sha(data)
        body += data + b"\0" * (-len(data) % MEDIA)
    return bytes(header + body)


def read_ncch_file(ncch: bytes, wanted: str) -> bytes:
    """An ExeFS file of the NCCH ("banner", ".code", "icon" ...)."""
    _check_ncch(ncch)
    exefs_off, exefs_size = (v * MEDIA for v in struct.unpack_from("<II", ncch, 0x1A0))
    exefs = ncch[exefs_off : exefs_off + exefs_size]
    for name, offset, size in _exefs_files(exefs):
        if name == wanted:
            return exefs[MEDIA + offset : MEDIA + offset + size]
    raise CiaError(_missing(wanted))


def _missing(name: str) -> str:
    return "The title has no banner." if name == "banner" else f"The title has no {name} in its ExeFS."


def read_ncch_banner(ncch: bytes) -> bytes:
    return read_ncch_file(ncch, "banner")


def code_is_compressed(ncch: bytes) -> bool:
    """Whether ExeFS .code is compressed (exheader system control info flags, bit 0)."""
    return bool(ncch[0x200 + 0x0D] & 1)


def _check_ncch(ncch: bytes) -> None:
    if len(ncch) < 0x200 or ncch[0x100:0x104] != b"NCCH":
        raise CiaError("The main content is not an NCCH (is the file decrypted?).")
    if not ncch[0x188 + 7] & NO_CRYPTO:
        raise CiaError("The title is encrypted. Decrypt it first (for example with GodMode9).")
    if not struct.unpack_from("<I", ncch, 0x1A4)[0]:
        raise CiaError("The title has no ExeFS, so it has no banner.")


def replace_ncch_banner(ncch: bytes, banner: bytes) -> bytes:
    """Return the NCCH with its ExeFS banner replaced, hashes and offsets updated."""
    return replace_ncch_file(ncch, "banner", banner)


def replace_ncch_file(ncch: bytes, wanted: str, new: bytes) -> bytes:
    """Return the NCCH with one ExeFS file replaced, hashes and offsets updated."""
    _check_ncch(ncch)
    header = bytearray(ncch[:0x200])
    exefs_off, exefs_size, exefs_hash_size = (v * MEDIA for v in struct.unpack_from("<III", header, 0x1A0))
    romfs_off, romfs_size = (v * MEDIA for v in struct.unpack_from("<II", header, 0x1B0))
    old_exefs = ncch[exefs_off : exefs_off + exefs_size]
    files = _exefs_files(old_exefs)
    contents = {name: old_exefs[MEDIA + off : MEDIA + off + size] for name, off, size in files}
    if wanted not in contents:
        raise CiaError(_missing(wanted))
    contents[wanted] = new
    exefs = _build_exefs(old_exefs, files, contents)

    for start, length in (struct.unpack_from("<II", header, at) for at in (0x190, 0x198)):
        if length and start * MEDIA > exefs_off:
            raise CiaError("Unexpected NCCH layout (data after the ExeFS other than the RomFS).")
    exefs_room = (romfs_off - exefs_off) if romfs_size else len(ncch) - exefs_off
    out = bytearray(ncch[:exefs_off])
    out += exefs
    if romfs_size:
        romfs = ncch[romfs_off : romfs_off + romfs_size]
        block = 0x1000 if romfs_off % 0x1000 == 0 else MEDIA
        new_romfs_off = romfs_off if len(exefs) <= exefs_room else _align(len(out), block)
        out += bytes(new_romfs_off - len(out))
        out += romfs
        struct.pack_into("<I", out, 0x1B0, new_romfs_off // MEDIA)
    out += bytes(-len(out) % MEDIA)
    struct.pack_into("<I", out, 0x104, len(out) // MEDIA)
    struct.pack_into("<I", out, 0x1A4, len(exefs) // MEDIA)
    out[0x1C0:0x1E0] = _sha(exefs[:exefs_hash_size])
    return bytes(out)


# --- CIA / TMD ---------------------------------------------------------------------------


@dataclass
class _Chunk:
    at: int  # offset of the record inside the TMD
    index: int
    ctype: int
    size: int


@dataclass
class _Cia:
    header: bytes
    cert: bytes
    ticket: bytes
    tmd: bytearray
    contents: bytes
    meta: bytes
    chunks: list[_Chunk]
    padded_end: bool  # whether the file ends on a 64-byte boundary after its last section


def _tmd_layout(tmd: bytes) -> tuple[int, int]:
    sig_type = struct.unpack_from(">I", tmd, 0)[0]
    if sig_type not in TMD_SIG_SIZES:
        raise CiaError("The title's TMD has an unknown signature type.")
    head = 4 + TMD_SIG_SIZES[sig_type]
    count = struct.unpack_from(">H", tmd, head + 0x9E)[0]
    return head, count


def _parse(data: bytes) -> _Cia:
    if len(data) < 0x20:
        raise CiaError("This is not a .cia file.")
    hsize, _type, _ver, cert, ticket, tmd, meta, content = struct.unpack_from("<IHHIIIIQ", data, 0)
    if hsize != 0x2020:
        raise CiaError("This is not a .cia file (unexpected header).")
    pos = _align(hsize, 64)
    sections = []
    for size in (cert, ticket, tmd, content, meta):
        sections.append(data[pos : pos + size])
        if len(sections[-1]) != size:
            raise CiaError("The .cia file is truncated.")
        pos = _align(pos + size, 64)
    cert_b, ticket_b, tmd_b, content_b, meta_b = sections
    tmd_arr = bytearray(tmd_b)
    head, count = _tmd_layout(tmd_arr)
    first = head + TMD_HEADER + INFO_RECORDS * INFO_SIZE
    chunks = []
    for i in range(count):
        at = first + i * CHUNK_SIZE
        _cid, index, ctype, size = struct.unpack_from(">IHHQ", tmd_arr, at)
        chunks.append(_Chunk(at, index, ctype, size))
    if sum(_align(c.size, 16) for c in chunks) > len(content_b):
        raise CiaError("The .cia contents are shorter than its TMD says.")
    last_end = pos - (-(meta if meta else content) % 64)  # end of the last section, unpadded
    padded = len(data) >= _align(last_end, 64) > last_end
    return _Cia(data[:hsize], cert_b, ticket_b, tmd_arr, content_b, meta_b, chunks, padded)


def _content_slices(cia: _Cia) -> list[tuple[_Chunk, int, int]]:
    out, pos = [], 0
    for chunk in cia.chunks:
        out.append((chunk, pos, chunk.size))
        pos += _align(chunk.size, 16)
    return out


def _main(cia: _Cia) -> tuple[_Chunk, bytes]:
    for chunk, pos, size in _content_slices(cia):
        if chunk.index == 0:
            if chunk.ctype & 0x1:
                raise CiaError(
                    "The title's contents are encrypted. Decrypt it first (for example with GodMode9)."
                )
            return chunk, cia.contents[pos : pos + size]
    raise CiaError("The .cia has no main content.")


def read_banner(data: bytes) -> bytes:
    return read_ncch_banner(_main(_parse(data))[1])


def _rehash_tmd(cia: _Cia) -> None:
    tmd = cia.tmd
    head, count = _tmd_layout(tmd)
    info = head + TMD_HEADER
    first = info + INFO_RECORDS * INFO_SIZE
    for i in range(INFO_RECORDS):
        at = info + i * INFO_SIZE
        start, n = struct.unpack_from(">HH", tmd, at)
        if n:
            records = tmd[first + start * CHUNK_SIZE : first + (start + n) * CHUNK_SIZE]
            tmd[at + 4 : at + INFO_SIZE] = _sha(bytes(records))
    tmd[head + 0xA4 : head + 0xC4] = _sha(bytes(tmd[info:first]))


def _build(cia: _Cia, main: bytes) -> bytes:
    contents = bytearray()
    for chunk, pos, size in _content_slices(cia):
        body = main if chunk.index == 0 else cia.contents[pos : pos + size]
        if chunk.index == 0:
            struct.pack_into(">Q", cia.tmd, chunk.at + 8, len(body))
            cia.tmd[chunk.at + 0x10 : chunk.at + CHUNK_SIZE] = _sha(body)
        contents += body + bytes(-len(body) % 16)
    _rehash_tmd(cia)
    header = bytearray(cia.header)
    struct.pack_into("<Q", header, 0x18, len(contents))
    out = bytearray()
    parts = [bytes(header), cia.cert, cia.ticket, bytes(cia.tmd), bytes(contents), cia.meta]
    for i, part in enumerate(parts):
        if i:
            out += bytes(-len(out) % 64)  # every section starts on a 64-byte boundary
        out += part
    if cia.padded_end:
        out += bytes(-len(out) % 64)
    return bytes(out)


def replace_banner(data: bytes, transform: Callable[[bytes], bytes | None]) -> bytes | None:
    """Run ``transform`` on the title's banner. Returns the new .cia, or None if it returned None."""
    cia = _parse(data)
    _chunk, ncch = _main(cia)
    banner = transform(read_ncch_banner(ncch))
    if banner is None:
        return None
    return _build(cia, replace_ncch_banner(ncch, banner))


def replace_exefs_file(data: bytes, name: str, transform: Callable[[bytes], bytes | None]) -> bytes | None:
    """Run ``transform`` on one ExeFS file of the title. Returns the new .cia, or None if it returned None."""
    cia = _parse(data)
    _chunk, ncch = _main(cia)
    if name == ".code" and code_is_compressed(ncch):
        raise CiaError("The title's code is compressed; it can't be edited here.")
    new = transform(read_ncch_file(ncch, name))
    if new is None:
        return None
    return _build(cia, replace_ncch_file(ncch, name, new))
