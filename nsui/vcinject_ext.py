"""vcinject, with the extra RetroArch consoles of nsui/forwarders.py.

Run as ``python -m nsui.vcinject_ext <vcinject arguments>``. It adds the consoles to vcinject's tables
(systems, forwarder kinds, ROM extensions) and hands over to vcinject's own command line, so builds,
info and templates work for them exactly as for vcinject's built-in forwarders. vcinject (MIT) is the
pinned version installed in the image; this only uses its tables and its forwarder template class.

One addition: ``setup --forwarder-donor FILE... --forwarder-kind KIND`` installs the files as the
template for that console, instead of guessing the console from the inject. That is how the Templates
page adds a Game Gear template, or the same Genesis Plus GX inject for several Sega consoles.
"""

from __future__ import annotations

import re
import sys
from contextlib import contextmanager
from pathlib import Path

from nsui.forwarders import CONSOLES, by_suffix, forwarder_kinds


def register() -> None:
    """Make vcinject know the extra consoles. Safe to call twice."""
    from vcinject import forwarder, systems

    for c in CONSOLES.values():
        systems.SYSTEMS.setdefault(
            c.key, systems.System(c.key, c.name, c.database, c.extensions, c.forwarder, c.product_prefix)
        )
    for kind, label in forwarder_kinds().items():
        systems.FORWARDER_KINDS.setdefault(kind, label)
    for ext, key in by_suffix().items():
        forwarder._ROM_KIND.setdefault(ext, CONSOLES[key].forwarder)


@contextmanager
def _detect_as(prefix: str, kind: str):
    """While installing, read a donor whose save-folder prefix is ``prefix`` as ``kind``."""
    from vcinject import forwarder

    old = forwarder._PREFIXES.get(prefix)
    forwarder._PREFIXES[prefix] = kind
    try:
        yield
    finally:
        if old is None:
            del forwarder._PREFIXES[prefix]
        else:
            forwarder._PREFIXES[prefix] = old


def _internal_prefix(path: Path) -> str:
    from vcinject import ncch, romfs

    data = path.read_bytes()
    cxi = ncch.first_cia_content(data) if data[0x100:0x104] != b"NCCH" else data
    parts = ncch.parse_ncch(cxi)
    if not parts.romfs:
        return ""  # from_inject says why this is no forwarder
    internal = romfs.read(parts.romfs).get("/internal_name.txt", b"")
    return internal.decode("utf-8", "replace").strip().split("_", 1)[0]


def install(path: Path, kind: str) -> list[str]:
    """Install one donor as the template for ``kind``. Returns lines for the owner."""
    from vcinject import forwarder, systems
    from vcinject.errors import InjectError

    if kind not in systems.FORWARDER_KINDS:
        raise InjectError(f"Unknown forwarder console '{kind}'.")
    with _detect_as(_internal_prefix(path), kind):
        template = forwarder.ForwarderTemplate.from_inject(path)
    template.kind = kind
    template.save()
    return [f"{systems.FORWARDER_KINDS[kind]} template installed from {path.name}", *notes(template)]


def notes(template) -> list[str]:
    """What the owner should know about a template: wrong core, sound firmware, BIOS folder."""
    lines = []
    consoles = [c for c in CONSOLES.values() if c.forwarder == template.kind]
    compressed = len(template.exheader) > 0xD and template.exheader[0xD] & 1
    if consoles and not compressed:
        hints = consoles[0].core_hints
        if not any(h.encode() in template.code for h in hints):
            lines.append(
                f"Note: no {consoles[0].cores} core name found in this emulator. If it runs another "
                "console's core, games for this console won't start; add an inject made for it."
            )
    if template.needs_dsp_firmware:
        lines.append("Note: RetroArch plays sound through sdmc:/3ds/dspfirm.cdc (dump it once with DSP1).")
    bios = [c.bios for c in consoles if c.bios]
    if bios:
        folder = system_directory(template.files) or "RetroArch's system folder"
        lines.append(f"Note: this console needs {bios[0]} in {folder} on the SD card.")
    return lines


def system_directory(files: dict[str, bytes]) -> str:
    """The BIOS folder a template's RetroArch settings name, if any."""
    for path, data in files.items():
        if path.endswith(".cfg"):
            found = re.search(rb'^\s*system_directory\s*=\s*"([^"]+)"', data, re.M)
            if found:
                return found.group(1).decode("utf-8", "replace")
    return ""


def _setup_with_kind(argv: list[str]) -> int:
    i = argv.index("--forwarder-kind")
    kind = argv[i + 1] if i + 1 < len(argv) else ""
    rest = argv[:i] + argv[i + 2 :]
    donors = [Path(a) for a in rest[2:]]
    if rest[:2] != ["setup", "--forwarder-donor"] or not donors or any(a.startswith("--") for a in rest[2:]):
        print("error: use: setup --forwarder-donor FILE... --forwarder-kind KIND", file=sys.stderr)
        return 2
    for donor in donors:
        print("\n".join(install(donor, kind)))
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        from vcinject import cli
        from vcinject.errors import InjectError
    except ImportError:
        print("error: vcinject is not installed in this container.", file=sys.stderr)
        return 1
    register()
    if argv[:1] == ["setup"] and "--forwarder-kind" in argv:
        try:
            return _setup_with_kind(argv)
        except (InjectError, OSError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
    return cli.main(argv)


if __name__ == "__main__":
    sys.exit(main())
