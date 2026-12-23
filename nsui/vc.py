"""The vcinject engine: Virtual Console banners and the consoles gba2cia can't do.

vcinject (MIT) is installed in the image and driven as a command, like gba2cia. It keeps what it needs
(the GBA base template it downloads, and the banner "looks" and emulator templates you give it) in
VCINJECT_DATA_DIR, which the container keeps on the /data volume.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from nsui import forwarder_options, forwarders
from nsui.config import WRITABLE_HINT, settings
from nsui.runner_errors import BuildError

# file extension -> vcinject system key
SYSTEM_BY_SUFFIX = {
    ".gba": "gba",
    ".gb": "gb",
    ".gbc": "gbc",
    ".nes": "nes",
    ".sfc": "snes",
    ".smc": "snes",
    ".md": "gen",
    ".gen": "gen",
    ".smd": "gen",
    **forwarders.by_suffix(),  # the RetroArch consoles added by nsui.vcinject_ext
}
SYSTEM_NAMES = {
    "gba": "Game Boy Advance",
    "gb": "Game Boy",
    "gbc": "Game Boy Color",
    "nes": "NES",
    "snes": "Super Nintendo",
    "gen": "Mega Drive / Genesis",
    **{key: c.name for key, c in forwarders.CONSOLES.items()},
}
PLATE_LANGS = ("en", "fr", "de", "it", "es", "nl", "pt", "ru", "ja")
# our save names -> vcinject's
SAVE_MAP = {"auto": "auto", "none": "none", "sram": "sram", "eeprom4k": "eeprom4k", "eeprom64k": "eeprom64k"}
DONOR_KINDS = {
    "banner": "VC Console Look: the 3D banner of a Virtual Console title or inject you own",
    "gbvc": "Nintendo's own emulator, from an official Game Boy, Game Boy Color or NES Virtual Console title "
    "you own",
    "forwarder": "An emulator inject (RetroArch, snes9x, VirtuaNES; New Super Ultimate Injector ones work). "
    "For Game Gear, PC Engine and the other RetroArch-only consoles, also choose the console",
}
MAX_DONOR_BYTES = 64 * 1024 * 1024


def _env(data_dir: str | None = None) -> dict[str, str]:
    env = dict(os.environ)
    env["VCINJECT_DATA_DIR"] = data_dir or settings.vc_data_dir
    return env


def _with_look(work: Path, system: str, look: Path) -> str:
    """A data folder that is the real one, except that ``system``'s look is ``look`` (links only)."""
    real = Path(settings.vc_data_dir)
    data = work / "data"
    data.mkdir()
    for entry in real.iterdir() if real.is_dir() else ():
        if entry.name != "templates":
            (data / entry.name).symlink_to(entry)
    templates = data / "templates"
    templates.mkdir()
    for entry in (real / "templates").iterdir() if (real / "templates").is_dir() else ():
        if entry.name != "vc_looks":
            (templates / entry.name).symlink_to(entry)
    looks = templates / "vc_looks"
    looks.mkdir()
    for entry in (real / "templates" / "vc_looks").glob("*.bin"):
        (looks / entry.name).symlink_to(entry)
    (looks / f"{system}.bin").unlink(missing_ok=True)
    (looks / f"{system}.bin").symlink_to(look.resolve())
    return str(data)


def _command() -> list[str]:
    """vcinject itself when RETRO_VCINJECT names it, else vcinject with the extra consoles."""
    return [settings.vcinject] if settings.vcinject else [sys.executable, "-m", "nsui.vcinject_ext"]


def _run(args: list[str], timeout: int, data_dir: str | None = None) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(  # noqa: S603
            [*_command(), *args],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            env=_env(data_dir),
            stdin=subprocess.DEVNULL,
        )
    except FileNotFoundError as exc:
        raise BuildError("The vcinject tool is not installed in this container.") from exc
    except subprocess.TimeoutExpired as exc:
        raise BuildError("vcinject took too long and was stopped.") from exc


def _clean(text: str, work: Path | None = None) -> str:
    text = text.replace(str(work), ".") if work else text
    return re.sub(r"\x1b\[[0-9;]*m", "", text).strip()


def info() -> dict[str, str]:
    """`vcinject info` as {item: status}. Empty if the tool is missing or fails."""
    try:
        done = _run(["info"], 30)
    except BuildError:
        return {}
    rows = {}
    for line in _clean(done.stdout).splitlines():
        parts = re.split(r"\s{2,}", line.strip(), maxsplit=1)
        if len(parts) == 2:
            rows[parts[0]] = parts[1]
    return rows


def _ok(row: str | None) -> bool:
    return bool(row) and "not set up" not in row and not row.startswith(("none", "missing"))


def readiness(rows: dict[str, str] | None = None) -> dict[str, dict[str, bool]]:
    """What can be built now, per console: the base, the banner look, and the emulator."""
    rows = info() if rows is None else rows
    look = _ok(rows.get("VC look"))
    return {
        "gba": {"base": True, "look": look, "emulator": True},
        "gb": {"base": True, "look": look, "emulator": _ok(rows.get("gb-vc")) or _ok(rows.get("gbc"))},
        "gbc": {"base": True, "look": look, "emulator": _ok(rows.get("gbc-vc")) or _ok(rows.get("gbc"))},
        "nes": {"base": True, "look": look, "emulator": _ok(rows.get("nes")) or nes_vc_ready()},
        "snes": {"base": True, "look": look, "emulator": _ok(rows.get("snes"))},
        "gen": {"base": True, "look": look, "emulator": _ok(rows.get("gen"))},
        **{
            key: {"base": True, "look": look, "emulator": _ok(rows.get(c.forwarder))}
            for key, c in forwarders.CONSOLES.items()
        },
    }


def nes_vc_ready() -> bool:
    """Nintendo's NES emulator is set up (nsui.nesvc keeps it next to vcinject's templates)."""
    return (Path(settings.vc_data_dir) / "templates" / "nesvc" / "meta.json").is_file()


def has_look() -> bool:
    return _ok(info().get("VC look"))


def system_ready(system: str) -> bool:
    return readiness().get(system, {}).get("emulator", False)


def ensure_gba_template() -> None:
    """Download vcinject's GBA base template once (pinned and checksum-verified by vcinject)."""
    folder = Path(settings.vc_data_dir) / "templates" / "gba"
    if folder.is_dir() and any(folder.iterdir()):
        return
    try:
        Path(settings.vc_data_dir).mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise BuildError(f"The templates folder is not writable ({exc.strerror}). " + WRITABLE_HINT) from exc
    done = _run(["setup"], 120)
    if done.returncode != 0:
        raise BuildError(
            "vcinject could not download the GBA base template (is the server online?):\n"
            + _clean(done.stdout + done.stderr)[-800:]
        )


@dataclass
class VcOptions:
    title: str
    long_title: str = ""
    publisher: str = ""
    released: str = ""
    plate_lang: str = "en"
    title_id: str = ""
    product_code: str = ""
    save: str = "auto"
    rtc: str = "auto"
    online: bool = False
    nes_emulator: str = "auto"  # auto (Nintendo's when set up), nintendo, inject
    vc_config: dict[str, str] = field(default_factory=dict)  # "Section/Key": value (nsui.vc_config)
    forwarder: forwarder_options.Options | None = None  # emulator inject options (nsui.forwarder_options)
    icon_frame: bool = True  # vcinject's Virtual Console frame around the icon
    plate_title: str = ""  # the 3D banner's plate: own title and second line ("" = vcinject's)
    plate_subtitle: str = ""
    gb_patch: bytes = b""  # a Game Boy VC .patch file (Nintendo's Game Boy emulator only)


def _save_arg(save: str, rtc: str) -> str:
    if save in SAVE_MAP:
        return SAVE_MAP[save]
    base = {"flash512k": "flash512", "flash1m": "flash1m"}[save]
    return f"{base}-rtc" if rtc == "on" else base


def build(
    system: str, rom_data: bytes, suffix: str, opts: VcOptions, icon, banner, look: Path | None = None
) -> tuple[bytes, str]:
    """Build one .cia with vcinject. Returns (cia bytes, tool log). ``look``: a banner model to wear."""
    if system == "gba":
        ensure_gba_template()
    with tempfile.TemporaryDirectory(prefix="nsui-vc-") as tmp:
        work = Path(tmp)
        rom = work / f"game{suffix}"
        rom.write_bytes(rom_data)
        out = work / "out.cia"
        cmd = [
            "build",
            str(rom),
            "-o",
            str(out),
            "-t",
            opts.title,
            "--save-type",
            _save_arg(opts.save, opts.rtc),
        ]
        if not opts.online:
            cmd.append("--offline")
        if not opts.icon_frame:
            cmd.append("--no-icon-frame")
        if opts.plate_title or opts.plate_subtitle:
            cmd += ["--plate-text", json.dumps({"title": opts.plate_title, "subtitle": opts.plate_subtitle})]
        if opts.gb_patch and system in ("gb", "gbc"):
            (work / "game.patch").write_bytes(opts.gb_patch)
            cmd += ["--gb-patch", str(work / "game.patch")]
        if system == "nes" and opts.nes_emulator != "auto":
            cmd += ["--nes-emulator", opts.nes_emulator]
        if opts.vc_config and system in ("gb", "gbc", "nes"):
            cmd += ["--vc-config", json.dumps(opts.vc_config)]
        if opts.forwarder is not None and not opts.forwarder.is_empty() and system != "gba":
            spec = opts.forwarder.to_json()
            for key in ("border", "bottom"):
                if getattr(opts.forwarder, key):
                    (work / f"{key}.img").write_bytes(getattr(opts.forwarder, key))
                    spec[key] = str(work / f"{key}.img")
            cmd += ["--forwarder-options", json.dumps(spec)]
        for flag, value in (
            ("--long-title", opts.long_title),
            ("--publisher", opts.publisher),
            ("--released", opts.released),
            ("--plate-lang", opts.plate_lang),
            ("--title-id", opts.title_id),
            ("--product-code", opts.product_code),
        ):
            if value:
                cmd += [flag, value]
        for flag, up in (("--icon", icon), ("--banner", banner)):
            if up is not None:
                path = work / f"{flag[2:]}{Path(up.name).suffix.lower()}"
                path.write_bytes(up.data)
                cmd += [flag, str(path)]
        data_dir = _with_look(work, system, look) if look is not None else None
        # Without a chosen model, call _run as before (tests elsewhere stand in for it with two arguments).
        done = _run(cmd, settings.build_timeout, data_dir) if data_dir else _run(cmd, settings.build_timeout)
        log = _clean(done.stdout + done.stderr, work)
        if done.returncode != 0 or not out.exists():
            raise BuildError(f"vcinject could not build this ROM:\n{log[-1500:]}")
        return out.read_bytes(), log


def add_donors(kind: str, system: str, files: list[tuple[str, bytes]]) -> str:
    """Install the user's own donor files as templates. Returns vcinject's output."""
    if kind not in DONOR_KINDS:
        raise BuildError("Unknown template type.")
    if not files:
        raise BuildError("Choose at least one file.")
    if system and system not in SYSTEM_NAMES:
        raise BuildError("Unknown console.")
    try:
        Path(settings.vc_data_dir).mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise BuildError(f"The templates folder is not writable ({exc.strerror}). " + WRITABLE_HINT) from exc
    with tempfile.TemporaryDirectory(prefix="nsui-donor-") as tmp:
        paths = []
        for i, (name, data) in enumerate(files):
            if not data or len(data) > MAX_DONOR_BYTES:
                raise BuildError("A template file is empty or larger than 64 MiB.")
            suffix = Path(name).suffix.lower()
            if suffix not in {".cia", ".cxi", ".bin"}:
                raise BuildError("Template files must be .cia, .cxi or banner.bin.")
            path = Path(tmp) / f"donor{i}{suffix}"
            path.write_bytes(data)
            paths.append(str(path))
        flag = {"banner": "--banner-donor", "gbvc": "--gbvc-donor", "forwarder": "--forwarder-donor"}[kind]
        cmd = ["setup", flag, *paths]
        if kind == "banner" and system:
            cmd += ["--banner-system", system]
        if kind == "forwarder" and system in forwarders.CONSOLES:
            cmd += ["--forwarder-kind", forwarders.CONSOLES[system].forwarder]
        done = _run(cmd, 180)
        out = _clean(done.stdout + done.stderr, Path(tmp))
        if done.returncode != 0:
            raise BuildError(f"vcinject could not use that file:\n{out[-1200:]}")
        return out


def derive_looks() -> str:
    done = _run(["setup", "--derive-looks"], 120)
    out = _clean(done.stdout + done.stderr)
    if done.returncode != 0:
        raise BuildError(f"Could not make the Game Boy looks:\n{out[-1000:]}")
    return out
