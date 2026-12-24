"""The vcinject engine: Virtual Console banners and the consoles gba2cia can't do.

vcinject (MIT) is installed in the image and driven as a command, like gba2cia. It keeps what it needs
(the GBA base template it downloads, and the banner "looks" and emulator templates you give it) in
VCINJECT_DATA_DIR, inside the app's data folder (the /data volume in Docker).
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from nsui import forwarder_options, forwarders, proc
from nsui.config import settings, tool_missing, writable_hint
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
    return proc.child_env({"VCINJECT_DATA_DIR": data_dir or settings.vc_data_dir})


def _command() -> list[str]:
    """vcinject itself when RETRO_VCINJECT names it, else vcinject with the extra consoles (in a frozen
    Windows build, the app's own exe runs the wrapper when its first argument is --vcinject-ext)."""
    if settings.vcinject:
        return proc.command(settings.vcinject)
    if getattr(sys, "frozen", False):
        return [sys.executable, "--vcinject-ext"]
    return [sys.executable, "-m", "nsui.vcinject_ext"]


def _run(args: list[str], timeout: int, data_dir: str | None = None) -> subprocess.CompletedProcess:
    if args[:1] != ["info"]:
        forget_info()  # setup, a build (it may download the GBA template), ...: templates may change
    try:
        return proc.run([*_command(), *args], timeout, env=_env(data_dir))
    except FileNotFoundError as exc:
        raise BuildError(tool_missing("vcinject")) from exc
    except subprocess.TimeoutExpired as exc:
        raise BuildError("vcinject took too long and was stopped.") from exc


def _clean(text: str, work: Path | None = None) -> str:
    text = text.replace(str(work), ".") if work else text
    return re.sub(r"\x1b\[[0-9;]*m", "", text).strip()


INFO_SECONDS = 30.0  # how long `vcinject info` is trusted; anything this app runs clears it at once
_INFO: dict[tuple, tuple[float, dict[str, str]]] = {}
_INFO_LOCK = threading.Lock()


def forget_info() -> None:
    with _INFO_LOCK:
        _INFO.clear()


def info(fresh: bool = False) -> dict[str, str]:
    """`vcinject info` as {item: status}, kept for INFO_SECONDS (pages ask on every load, and each ask
    starts a process). Empty if the tool is missing or fails."""
    key = (settings.vcinject, settings.vc_data_dir)
    with _INFO_LOCK:
        hit = _INFO.get(key)
        if hit and not fresh and time.monotonic() - hit[0] < INFO_SECONDS:
            return dict(hit[1])
    rows = _info()
    if rows:
        with _INFO_LOCK:
            _INFO[key] = (time.monotonic(), rows)
    return dict(rows)


def _info() -> dict[str, str]:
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
    """For a build's engine choice: asked afresh (a template copied in by hand counts at once)."""
    return _ok(info(fresh=True).get("VC look"))


def system_ready(system: str) -> bool:
    """For a build's engine choice: asked afresh, like has_look."""
    return readiness(info(fresh=True)).get(system, {}).get("emulator", False)


def ensure_gba_template() -> None:
    """Download vcinject's GBA base template once (pinned and checksum-verified by vcinject)."""
    folder = Path(settings.vc_data_dir) / "templates" / "gba"
    if folder.is_dir() and any(folder.iterdir()):
        return
    try:
        Path(settings.vc_data_dir).mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise BuildError(
            f"The templates folder is not writable ({exc.strerror}). " + writable_hint()
        ) from exc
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
    plate_logo: bytes = b""  # the game's logo for the plate (nsui.banner_parts.logo_plate)
    plate_style: str = "text"  # text, logo or logo_only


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
    with proc.workdir("nsui-vc-") as tmp:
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
        if opts.plate_logo and opts.plate_style in ("logo", "logo_only"):
            (work / "logo.img").write_bytes(opts.plate_logo)
            cmd += ["--plate-logo", str(work / "logo.img"), opts.plate_style]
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
        if look is not None:  # a chosen banner model wears instead of the installed look (nsui.vcinject_ext)
            cmd += ["--look", f"{system}:{look.resolve()}"]
        done = _run(cmd, settings.build_timeout)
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
        raise BuildError(
            f"The templates folder is not writable ({exc.strerror}). " + writable_hint()
        ) from exc
    with proc.workdir("nsui-donor-") as tmp:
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
