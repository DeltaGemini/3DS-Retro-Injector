"""Run gba2cia on one upload. Arguments are passed as a list, never through a shell."""

from __future__ import annotations

import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from nsui.config import settings

MODES = ("vc", "dual")
SAVES = ("auto", "none", "eeprom4k", "eeprom64k", "sram", "flash512k", "flash1m")
RTCS = ("auto", "on", "off")
PATCH_SUFFIXES = {".ips", ".ups", ".bps"}
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp"}


class BuildError(Exception):
    """A problem the user can fix; the message is safe to show."""


@dataclass
class Options:
    title: str = ""
    publisher: str = ""
    mode: str = "vc"
    save: str = "auto"
    rtc: str = "auto"

    def validate(self) -> None:
        if self.mode not in MODES or self.save not in SAVES or self.rtc not in RTCS:
            raise BuildError("Unknown mode, save type or clock setting.")
        for name, text in (("Title", self.title), ("Publisher", self.publisher)):
            if len(text) > 40 or any(ord(c) < 32 for c in text):
                raise BuildError(f"{name} must be 40 characters or fewer, on one line.")


@dataclass
class Upload:
    name: str
    data: bytes


def safe_stem(name: str) -> str:
    stem = re.sub(r"[^A-Za-z0-9._ ()\[\]-]+", "_", Path(name).stem).strip(" ._")
    return stem[:60] or "game"


def _check_suffix(upload: Upload, allowed: set[str], what: str) -> str:
    suffix = Path(upload.name).suffix.lower()
    if suffix not in allowed:
        raise BuildError(f"{what} must be one of: {', '.join(sorted(allowed))}.")
    return suffix


def build_cia(rom: Upload, opts: Options, patch: Upload | None, icon: Upload | None, banner: Upload | None):
    """Return (stem, cia bytes, tool log). Raises BuildError for bad input or a failed build."""
    opts.validate()
    _check_suffix(rom, {".gba"}, "The ROM")
    if not rom.data or len(rom.data) > settings.max_rom_bytes:
        raise BuildError("The ROM is empty or larger than 32 MiB.")
    stem = safe_stem(rom.name)
    with tempfile.TemporaryDirectory(prefix="nsui-") as tmp:
        work = Path(tmp)
        rom_path = work / "game.gba"
        rom_path.write_bytes(rom.data)
        out = work / "out.cia"
        cmd = [settings.gba2cia, "build", str(rom_path), "-o", str(out), "--mode", opts.mode]
        cmd += ["--save", opts.save, "--rtc", opts.rtc, "--title", opts.title or stem]
        if opts.publisher:
            cmd += ["--publisher", opts.publisher]
        for flag, up, allowed, what in (
            ("--patch", patch, PATCH_SUFFIXES, "A patch"),
            ("--icon", icon, IMAGE_SUFFIXES, "The icon"),
            ("--banner", banner, IMAGE_SUFFIXES, "The banner"),
        ):
            if up is None:
                continue
            if not up.data or len(up.data) > settings.max_aux_bytes:
                raise BuildError(f"{what} is empty or larger than 8 MiB.")
            path = work / f"{flag[2:]}{_check_suffix(up, allowed, what)}"
            path.write_bytes(up.data)
            cmd += [flag, str(path)]
        try:
            done = subprocess.run(  # noqa: S603
                cmd, capture_output=True, text=True, timeout=settings.build_timeout, check=False
            )
        except subprocess.TimeoutExpired as exc:
            raise BuildError("The build took too long and was stopped.") from exc
        except FileNotFoundError as exc:
            raise BuildError("The gba2cia tool is not installed in this container.") from exc
        log = (done.stdout + done.stderr).replace(str(work), ".").strip()
        if done.returncode != 0 or not out.exists():
            raise BuildError(f"gba2cia could not build this ROM:\n{log[-1500:]}")
        return stem, out.read_bytes(), log
