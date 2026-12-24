"""vcinject, with the extra RetroArch consoles of nsui/forwarders.py.

Run as ``python -m nsui.vcinject_ext <vcinject arguments>``. It adds the consoles to vcinject's tables
(systems, forwarder kinds, ROM extensions) and hands over to vcinject's own command line, so builds,
info and templates work for them exactly as for vcinject's built-in forwarders. vcinject (MIT) is the
pinned version installed in the image; this only uses its tables and its forwarder template class.

One addition: ``setup --forwarder-donor FILE... --forwarder-kind KIND`` installs the files as the
template for that console, instead of guessing the console from the inject. That is how the Templates
page adds a Game Gear template, or the same Genesis Plus GX inject for several Sega consoles.

And NES on Nintendo's own emulator (nsui/nesvc.py): ``setup --gbvc-donor`` installs an official NES VC
title as the NES VC template (Game Boy ones still go to vcinject), and ``build`` runs .nes games on it
when it is set up. ``--nes-emulator nintendo|inject|auto`` chooses; auto uses Nintendo's when installed.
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


def _title_files(path: Path) -> dict[str, bytes]:
    from vcinject import ncch, romfs

    data = path.read_bytes()
    cxi = ncch.first_cia_content(data) if data[0x100:0x104] != b"NCCH" else data
    parts = ncch.parse_ncch(cxi)
    return romfs.read(parts.romfs) if parts.romfs else {}


def _setup_nintendo(argv: list[str]) -> int:
    """setup --gbvc-donor FILE...: NES VC titles go to nesvc, the rest to vcinject."""
    from vcinject import cli

    from nsui import nesvc

    rest = []
    for arg in argv[2:]:
        path = Path(arg)
        if not arg.startswith("--") and path.is_file() and nesvc.is_nes_vc_title(_title_files(path)):
            nesvc.install_from(path)
            print(f"Nintendo's NES emulator installed from {path.name}")
        else:
            rest.append(arg)
    if not rest:
        return 0
    return cli.main(["setup", "--gbvc-donor", *rest])


NES_EMULATOR = "auto"
VC_CONFIG: dict[tuple[str, str], str] = {}  # config.ini values for Nintendo's emulators (nsui.vc_config)
PLATE: tuple[str, str] | None = (
    None  # (title, second line) for the Virtual Console plate; "" keeps vcinject's
)
GB_PATCH: bytes | None = None  # a Game Boy VC .patch file for Nintendo's Game Boy emulator
PLATE_LOGO: tuple[bytes, str] | None = None  # (the game's logo picture, "logo" or "logo_only") for the plate
LOOK: tuple[str, Path] | None = (
    None  # (console, banner.bin): a banner model worn instead of the installed look
)


def _with_config(template):
    """The template with VC_CONFIG written into its config.ini (a copy; the stored one is untouched)."""
    import dataclasses

    from nsui import vc_config

    if not VC_CONFIG or "/config.ini" not in template.files:
        return template
    files = dict(template.files)
    files["/config.ini"] = vc_config.apply(files["/config.ini"], VC_CONFIG)
    print(f"Emulator settings: {len(VC_CONFIG)} values set in config.ini")
    return dataclasses.replace(template, files=files)


FORWARDER_OPTIONS = None  # nsui.forwarder_options.Options for this build, from --forwarder-options


def _wrap_forwarders() -> None:
    """Forwarder templates build with FORWARDER_OPTIONS applied to a copy of their files."""
    import dataclasses

    from vcinject import forwarder

    from nsui import forwarder_options

    cls = forwarder.ForwarderTemplate
    if getattr(cls.build, "_nsui_options", False):
        return
    original = cls.build

    def build(self, *args, **kwargs):
        if FORWARDER_OPTIONS is not None and not FORWARDER_OPTIONS.is_empty():
            files, notes = forwarder_options.apply(self.files, FORWARDER_OPTIONS)
            for note in notes:
                print(note)
            self = dataclasses.replace(self, files=files)
        return original(self, *args, **kwargs)

    build._nsui_options = True
    cls.build = build


def _forwarder_options(text: str):
    """--forwarder-options JSON: buttons, settings, core, and border/bottom image paths."""
    import json

    from nsui import forwarder_options

    raw = json.loads(text)
    read = lambda key: Path(raw[key]).read_bytes() if raw.get(key) else b""  # noqa: E731
    return forwarder_options.Options(
        buttons={str(k): (str(v) if v else None) for k, v in raw.get("buttons", {}).items()},
        settings={str(k): str(v) for k, v in raw.get("settings", {}).items()},
        core={str(k): str(v) for k, v in raw.get("core", {}).items()},
        border=read("border"),
        bottom=read("bottom"),
    )


def _wrap_templates() -> None:
    """Nintendo's GB/GBC (vcinject) and NES (nsui.nesvc) templates build with VC_CONFIG applied."""
    from vcinject import gbvc

    from nsui import nesvc

    for cls in (gbvc.GbVcTemplate, nesvc.NesVcTemplate):
        if getattr(cls.build, "_nsui_config", False):
            continue
        original = cls.build

        def build(self, *args, _original=original, **kwargs):
            return _original(_with_config(self), *args, **kwargs)

        build._nsui_config = True
        cls.build = build


def build_nes_vc(options, log=print):
    """A .nes game on Nintendo's NES Virtual Console emulator (like vcinject's build_gb_vc)."""
    from vcinject import builder

    from nsui import nesvc

    c = builder._prepare(options, log)
    template = nesvc.NesVcTemplate.load()
    try:
        exheader, romfs_image = template.build(c.rom.data, c.title_id, c.product_code.rsplit("-", 1)[-1])
    except nesvc.NesVcError as exc:
        from vcinject.errors import InjectError

        raise InjectError(str(exc)) from exc
    log(f"Emulator:     Nintendo Virtual Console ({nesvc.LABEL}) - experimental")
    log(f"Save data:    {nesvc.save_data_kib(exheader)} KiB")
    builder._finish(
        options,
        c,
        code=template.code,
        exheader=exheader,
        romfs=romfs_image,
        logo=template.logo,
        save_type_name="",
        log=log,
    )
    return builder.BuildResult(c.output, c.title_id, c.product_code, None, c.warnings)


def _wrap_plate() -> None:
    """The 3D banner's plate says PLATE instead of the title and "Released ..." line vcinject writes,
    and it's found in any model, not only in COMMON2 (nsui.banner_parts)."""
    from vcinject import vcbanner

    if getattr(vcbanner._replace_plate, "_nsui_plate", False):
        return

    def replace(cgfx_data, title, subtitle):
        if PLATE is not None:
            title, subtitle = PLATE[0] or title, PLATE[1] or subtitle
        return _write_plate(cgfx_data, title, subtitle)

    replace._nsui_plate = True
    vcbanner._replace_plate = replace


def _write_plate(cgfx_data: bytes, title: str, subtitle: str) -> bytes:
    """The plate of one CGFX model (shared or a language's), wherever the model keeps it."""
    from vcinject import vcbanner

    from nsui import banner_parts

    name = banner_parts.plate_texture(cgfx_data)
    if name is None:
        return cgfx_data
    template = banner_parts.decode(cgfx_data, name)
    if PLATE_LOGO is not None:
        import io

        from PIL import Image

        try:
            logo = Image.open(io.BytesIO(PLATE_LOGO[0]))
            logo.load()
        except Exception:  # noqa: BLE001 - checked before the build; keep the title text if it fails
            logo = None
        if logo is not None:
            plate = banner_parts.logo_plate(template, logo, subtitle, PLATE_LOGO[1])
            return banner_parts.put(cgfx_data, name, plate)
    plate = vcbanner.render_plate(template, title, subtitle)
    return banner_parts.put(cgfx_data, name, plate)


def _wrap_banner_parts() -> None:
    """vcinject's 3D banner, with the game's picture on whichever texture is the model's screen: COMMON1
    in Nintendo's banners, a red placeholder (in the shared model and each language's) in models made
    with other injectors. The plate goes through _replace_plate (see _wrap_plate)."""
    from vcinject import cgfx, vcbanner
    from vcinject.errors import InjectError

    from nsui import banner_parts

    if getattr(vcbanner.build, "_nsui_parts", False):
        return

    def dress(data: bytes, screen, system: str, shared: bool) -> bytes:
        for name in banner_parts.screen_textures(data, shared):
            picture = banner_parts.place(banner_parts.decode(data, name), screen, system)
            data = banner_parts.put(data, name, picture)
        return data

    def build(screen, title, year, publisher="", lang=None, system="gba"):
        template = vcbanner.load_template(system)
        common = dress(template.common, screen, system, True)
        common = vcbanner._replace_plate(
            common, title, vcbanner.released_text(lang or vcbanner.default_language(), year, publisher)
        )
        regions = {}
        for index, region in vcbanner._region_sources(template).items():
            region_lang = cgfx.REGIONS[index].split("-")[1] if index < len(cgfx.REGIONS) else "en"
            region = dress(region, screen, system, False)
            regions[index] = vcbanner._replace_plate(
                region, title, vcbanner.released_text(region_lang, year, publisher)
            )
        return cgfx.Cbmd(common, regions, template.cwav).build()

    build._nsui_parts = True
    vcbanner.build = build

    def validate(banner: bytes):
        parsed = cgfx.Cbmd.parse(banner)
        parts = [parsed.common, *parsed.regions.values()]
        if not banner_parts.screen_textures(parsed.common) and not any(
            banner_parts.screen_textures(r, False) for r in parsed.regions.values()
        ):
            raise InjectError("This banner has no picture texture; it is not a 3D VC banner.")
        if not any(banner_parts.plate_texture(c) for c in parts):
            raise InjectError("This banner has no 'Virtual Console' plate texture.")
        return parsed

    vcbanner._validate = validate
    vcbanner._load.cache_clear()

    # A banner model chosen for this build (LOOK) is the user's file: never move it aside as damaged.
    from vcinject import template as vc_template

    original_quarantine = vc_template.quarantine

    def quarantine(path):
        if LOOK is not None and Path(path).resolve() == LOOK[1].resolve():
            return None
        return original_quarantine(path)

    vc_template.quarantine = quarantine


def _wrap_gb_patch() -> None:
    """Nintendo's Game Boy emulator gets GB_PATCH as the game's .patch file instead of an empty one."""
    from vcinject import gbvc

    cls = gbvc.GbVcTemplate
    if getattr(cls.build, "_nsui_patch", False):
        return
    original = cls.build

    def build(self, *args, **kwargs):
        if GB_PATCH is None:
            return original(self, *args, **kwargs)
        empty = gbvc._EMPTY_PATCH
        gbvc._EMPTY_PATCH = GB_PATCH
        try:
            out = original(self, *args, **kwargs)
        finally:
            gbvc._EMPTY_PATCH = empty
        print(f"Game Boy VC patch file: added ({len(GB_PATCH)} bytes)")
        return out

    build._nsui_patch = True
    cls.build = build


def _wrap_look() -> None:
    """vcinject finds every banner look through vcbanner.template_path: LOOK's console gets LOOK's file.
    (The app used to build a stand-in data folder of symlinks for this, which Windows doesn't allow.)"""
    from vcinject import vcbanner

    if getattr(vcbanner.template_path, "_nsui_look", False):
        return
    original = vcbanner.template_path

    def template_path(system: str = "gba"):
        if LOOK is not None and system == LOOK[0]:
            return LOOK[1]
        return original(system)

    template_path._nsui_look = True
    vcbanner.template_path = template_path


def _wrap_build() -> None:
    """Send .nes builds to Nintendo's emulator when it is set up and wanted."""
    from vcinject import builder, cli

    from nsui import nesvc

    original = builder.build

    def build(options, log=print):
        wanted = NES_EMULATOR == "nintendo" or (NES_EMULATOR == "auto" and nesvc.is_installed())
        if Path(options.rom_path).suffix.lower() == ".nes" and wanted:
            return build_nes_vc(options, log=log)
        return original(options, log=log)

    builder.build = build
    cli.build = build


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
        from nsui.config import tool_missing

        print("error: " + tool_missing("vcinject"), file=sys.stderr)
        return 1
    register()
    global NES_EMULATOR, FORWARDER_OPTIONS, PLATE, GB_PATCH, LOOK, PLATE_LOGO
    if "--nes-emulator" in argv:
        i = argv.index("--nes-emulator")
        NES_EMULATOR = argv[i + 1] if i + 1 < len(argv) else ""
        del argv[i : i + 2]
        if NES_EMULATOR not in ("auto", "nintendo", "inject"):
            print("error: --nes-emulator must be auto, nintendo or inject", file=sys.stderr)
            return 2
    if "--vc-config" in argv:
        import json

        i = argv.index("--vc-config")
        try:
            VC_CONFIG.update({tuple(k.split("/", 1)): str(v) for k, v in json.loads(argv[i + 1]).items()})
        except (IndexError, ValueError, TypeError):
            print('error: --vc-config takes JSON such as {"Mask/Dark0": "7"}', file=sys.stderr)
            return 2
        del argv[i : i + 2]
    if "--forwarder-options" in argv:
        i = argv.index("--forwarder-options")
        try:
            FORWARDER_OPTIONS = _forwarder_options(argv[i + 1])
        except (IndexError, ValueError, TypeError, AttributeError, OSError) as exc:
            print(f"error: --forwarder-options: {exc}", file=sys.stderr)
            return 2
        del argv[i : i + 2]
    if "--plate-text" in argv:
        import json

        i = argv.index("--plate-text")
        try:
            raw = json.loads(argv[i + 1])
            PLATE = (str(raw.get("title", "")), str(raw.get("subtitle", "")))
        except (IndexError, ValueError, TypeError, AttributeError):
            print(
                'error: --plate-text takes JSON such as {"title": "Golden Sun", "subtitle": "2001"}',
                file=sys.stderr,
            )
            return 2
        del argv[i : i + 2]
    if "--plate-logo" in argv:
        i = argv.index("--plate-logo")
        try:
            style = argv[i + 2]
            if style not in ("logo", "logo_only"):
                raise ValueError(style)
            PLATE_LOGO = (Path(argv[i + 1]).read_bytes(), style)
        except (IndexError, OSError, ValueError) as exc:
            print(f"error: --plate-logo takes PICTURE STYLE (logo or logo_only): {exc}", file=sys.stderr)
            return 2
        del argv[i : i + 3]
    if "--gb-patch" in argv:
        i = argv.index("--gb-patch")
        try:
            GB_PATCH = Path(argv[i + 1]).read_bytes()
        except (IndexError, OSError) as exc:
            print(f"error: --gb-patch: {exc}", file=sys.stderr)
            return 2
        del argv[i : i + 2]
    if "--look" in argv:
        i = argv.index("--look")
        system, _, path = (argv[i + 1] if i + 1 < len(argv) else "").partition(":")
        if not system or not path or not Path(path).is_file():
            print(
                "error: --look takes CONSOLE:PATH to a banner.bin, such as gba:/data/models/x.bin",
                file=sys.stderr,
            )
            return 2
        LOOK = (system, Path(path))
        del argv[i : i + 2]
    _wrap_look()
    _wrap_build()
    _wrap_templates()
    _wrap_forwarders()
    _wrap_plate()
    _wrap_banner_parts()
    _wrap_gb_patch()
    if argv[:2] == ["setup", "--gbvc-donor"]:
        try:
            return _setup_nintendo(argv)
        except (InjectError, OSError, ValueError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
    if argv[:1] == ["setup"] and "--forwarder-kind" in argv:
        try:
            return _setup_with_kind(argv)
        except (InjectError, OSError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
    return cli.main(argv)


if __name__ == "__main__":
    sys.exit(main())
