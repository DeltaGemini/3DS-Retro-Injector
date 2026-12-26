"""Game Boy and Game Boy Color support.

The 3DS runs GBA games on real GBA hardware, but no Game Boy hardware. So a GB/GBC ROM is wrapped in
Goomba Color, a Game Boy emulator that is itself a GBA ROM: Goomba, then the game, back to back. The
result is a GBA ROM that gba2cia packages like any other.

Goomba is not stored in this repository or baked into the image. It is fetched once, from a pinned commit,
checked against a SHA-256 and cached in the temporary folder. To use your own copy (or work offline),
point RETRO_GOOMBA_PATH at it (in Docker, mount it into the container).
"""

from __future__ import annotations

import hashlib
import http.client
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

from nsui.config import settings
from nsui.runner_errors import BuildError

GOOMBA_URL = (
    "https://raw.githubusercontent.com/lesserkuma/goombacolor/"
    "f2bae8eb5087de14008250032c82cf5d294131cd/goomba.gba"  # personal-data: allow (a git commit)
)
GOOMBA_SHA256 = "f98ee1f2bf5c14ccf95596f518bbe5d906e85e64da179bfc03d08d1b2dd2250f"

MAX_GB_BYTES = 8 * 1024 * 1024
_LOGO_PARTS = (
    "CEED6666CC0D000B03730083000C000D",
    "0008111F8889000EDCCC6EE6DDDDD999",
    "BBBB67636E0EECCCDDDC999FBBB9333E",
)
NINTENDO_LOGO = bytes.fromhex("".join(_LOGO_PARTS))

_lock = threading.Lock()


def _cache_folder() -> Path:
    """<data>/cache, where temp-folder cleaners don't reach; the temp folder if that can't be made."""
    folder = Path(settings.data_dir) / "cache"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        return folder
    except OSError:
        return Path(tempfile.gettempdir())


ATTEMPTS = 3
RETRY_WAIT = 2.0  # seconds before the second try, doubling after


def _download() -> bytes:
    """Goomba Color from GitHub, tried a few times so a brief server error doesn't fail a build."""
    error = None
    for attempt in range(ATTEMPTS):
        if attempt:
            time.sleep(RETRY_WAIT * 2 ** (attempt - 1))
        try:
            with urllib.request.urlopen(GOOMBA_URL, timeout=20) as resp:  # noqa: S310 (fixed https URL)
                data = resp.read(1024 * 1024)
        except (OSError, http.client.HTTPException) as exc:
            error = exc
            continue
        if hashlib.sha256(data).hexdigest() == GOOMBA_SHA256:
            return data
        error = None
    if error is None:
        raise BuildError("The downloaded Goomba Color file did not match its expected checksum.")
    raise BuildError(
        "Game Boy support needs the Goomba Color emulator, and it could not be downloaded. "
        "Download goomba.gba yourself and set RETRO_GOOMBA_PATH to it"
        + (" (mount it into the container)." if settings.install_kind == "docker" else ".")
    ) from error


def get_goomba() -> bytes:
    """Return the Goomba Color GBA ROM: the user's own file, the cached download, or a fresh download."""
    if settings.goomba_path:
        path = Path(settings.goomba_path)
        try:
            return path.read_bytes()
        except OSError as exc:
            raise BuildError(f"RETRO_GOOMBA_PATH is set but {path.name} cannot be read.") from exc
    cache = _cache_folder() / f"nsui-goomba-{GOOMBA_SHA256[:12]}.gba"
    with _lock:
        if cache.exists() and hashlib.sha256(cache.read_bytes()).hexdigest() == GOOMBA_SHA256:
            return cache.read_bytes()
        data = _download()
        tmp = cache.with_suffix(".part")
        tmp.write_bytes(data)
        tmp.replace(cache)
        return data


def check_gb_rom(data: bytes) -> tuple[str, bool]:
    """Validate a Game Boy ROM. Returns (header title, is_color)."""
    if not data or len(data) > MAX_GB_BYTES:
        raise BuildError("The ROM is empty or larger than 8 MiB.")
    if len(data) < 0x150 or data[0x104:0x134] != NINTENDO_LOGO:
        raise BuildError("This does not look like a Game Boy ROM (the header logo is missing).")
    if data[0x148] > 8:
        raise BuildError("The ROM header declares an unknown size.")
    raw = data[0x134:0x144]
    title = bytes(b for b in raw.split(b"\0")[0] if 32 <= b < 127).decode("ascii").strip()
    return title, data[0x143] in (0x80, 0xC0)


def wrap_rom(data: bytes) -> bytes:
    """Goomba followed by the game, the game padded to the size its header declares."""
    declared = 0x8000 << data[0x148]
    game = data + b"\xff" * (declared - len(data)) if len(data) < declared else data
    return get_goomba() + game
