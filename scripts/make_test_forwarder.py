"""Make a made-up emulator forwarder (.cxi) for tests and CI: the shape of an inject, no emulator in it.

Its RomFS has what vcinject's forwarder template reader looks for (rom_path.txt, internal_name.txt, a
RetroArch settings file and a stand-in ROM); its .code is a few marker bytes, not a program, so the
titles built from it install but do nothing. Needs vcinject (installed in the image).

Usage: python make_test_forwarder.py OUT.cxi [EXT] [CORE NAME]
       e.g. python make_test_forwarder.py fwd.cxi .gg "Genesis Plus GX"
"""

from __future__ import annotations

import struct
import sys
from pathlib import Path

DONOR_TITLE_ID = 0x00040000F7E5D000
DONOR_INTERNAL = "test_7e5d0_donor"


def forwarder_cxi(
    ext: str = ".gg", core: str = "Genesis Plus GX", system_dir: str = "sdmc:/retroarch/system"
) -> bytes:
    from vcinject import ncch, romfs

    exheader = bytearray(0x800)
    exheader[0:8] = b"TESTFWD\0"
    for offset in (0x1C8, 0x200, 0x600):  # the title ID vcinject rewrites
        struct.pack_into("<Q", exheader, offset, DONOR_TITLE_ID)
    code = b"\0" * 0x40 + core.encode() + b"\0sdmc:/3ds/dspfirm.cdc\0" + b"\0" * 0x40
    cfg = (
        f'system_directory = "{system_dir}"\n'
        f'savefile_directory = "sdmc:/nsui_formwarders_data/{DONOR_INTERNAL}/saves"\n'
    ).encode()
    files = {
        "/rom_path.txt": f"romfs:/rom{ext}".encode(),
        f"/rom{ext}": b"DONOR ROM",
        "/internal_name.txt": DONOR_INTERNAL.encode(),
        "/retroarch.cfg": cfg,
    }
    exefs = ncch.build_exefs([(".code", code), ("logo", b"\0" * 0x2000)])
    return ncch.build_ncch(
        title_id=DONOR_TITLE_ID,
        product_code="CTR-H-TEST",
        exheader=bytes(exheader),
        exefs=exefs,
        romfs=romfs.build(files),
    )


if __name__ == "__main__":
    args = sys.argv[1:]
    if not args:
        sys.exit(__doc__)
    Path(args[0]).write_bytes(forwarder_cxi(*args[1:3]))
