from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path


def env(name: str, default: str) -> str:
    """RETRO_<name>, or the pre-rename NSUI_<name>, or the default."""
    return os.environ.get(f"RETRO_{name}", os.environ.get(f"NSUI_{name}", default))


def default_data_dir() -> str:
    """Where templates, the library and kept builds live when RETRO_DATA_DIR isn't set.

    The Docker image sets /data. Elsewhere: %LOCALAPPDATA%\\3DS Retro Injector on Windows (local, not
    roaming: templates can be large), else $XDG_DATA_HOME/3ds-retro-injector (~/.local/share/...).
    """
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return str(Path(base) / "3DS Retro Injector")
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return str(Path(base) / "3ds-retro-injector")


def install_kind() -> str:
    """How this copy was installed, for the advice in error messages: docker, aur, windows or source.
    The Dockerfile, the AUR service and the Windows launcher set RETRO_INSTALL_KIND."""
    kind = env("INSTALL_KIND", "")
    if kind in ("docker", "aur", "windows", "source"):
        return kind
    return "docker" if Path("/.dockerenv").exists() else "source"


_DATA_DIR = env("DATA_DIR", "") or default_data_dir()


@dataclass(frozen=True)
class Settings:
    # All interfaces: the 3DS fetches builds over the LAN for FBI Remote Install.
    host: str = env("HOST", "0.0.0.0")  # noqa: S104
    port: int = int(env("PORT", "8080"))
    gba2cia: str = env("GBA2CIA", "gba2cia")
    goomba_path: str = env("GOOMBA_PATH", "")
    # Empty: vcinject with the extra RetroArch consoles (python -m nsui.vcinject_ext). A path: that
    # vcinject command as it is, without them.
    vcinject: str = env("VCINJECT", "")
    vc_data_dir: str = os.environ.get("VCINJECT_DATA_DIR") or str(Path(_DATA_DIR) / "vcinject")
    output_dir: str = env("OUTPUT_DIR", "")
    data_dir: str = _DATA_DIR
    install_kind: str = install_kind()
    # How the 3DS reaches this server, for the FBI Remote Install QR code (e.g. http://192.0.2.20:8080).
    # Empty: the address the browser used.
    public_url: str = env("PUBLIC_URL", "")
    max_rom_bytes: int = 32 * 1024 * 1024  # a GBA cartridge address space is 32 MiB
    max_aux_bytes: int = 8 * 1024 * 1024  # patch, icon, banner
    max_cia_bytes: int = int(env("MAX_CIA_MB", "256")) * 1024 * 1024  # Fix page uploads
    build_timeout: int = int(env("BUILD_TIMEOUT", "120"))
    # RetroManager (github.com/DeltaGemini/RetroManager): where the build page finds pictures first.
    # Its address as this server reaches it, e.g. http://192.0.2.20:5000. Empty = not used. With its
    # login on, a profile (a player needs no PIN; an admin does).
    retromanager_url: str = env("RETROMANAGER_URL", "")
    retromanager_profile: str = env("RETROMANAGER_PROFILE", "")
    retromanager_pin: str = env("RETROMANAGER_PIN", "")
    # The checksum fallback: libretro's game lists and thumbnails. "0" turns it off (no internet).
    online_art: bool = env("ONLINE_ART", "1") != "0"


settings = Settings()


_WRITABLE = {
    # The container's own disk is read-only (compose read_only: true), so /data must be a mounted
    # folder the container's user can write to.
    "docker": "Mount a folder at /data that the container's user can write to: in the compose file, add a "
    "volume line such as '- /path/on/nas/nsui:/data' under volumes, owned by the same user as the "
    "output folder, then bring the container up again.",
    "aur": "The service keeps its files in /var/lib/3ds-retro-injector (or RETRO_DATA_DIR in "
    "/etc/3ds-retro-injector.env). Check that the folder exists and belongs to the service's user, then "
    "restart the service.",
    "windows": "Check that your user can write to the data folder (RETRO_DATA_DIR, by default "
    "%LOCALAPPDATA%\\3DS Retro Injector) and that it isn't on a full or read-only drive.",
    "source": "Set RETRO_DATA_DIR to a folder you can write to (by default "
    "~/.local/share/3ds-retro-injector), then start the app again.",
}
_PLACE = {"docker": "in this container", "aur": "on this system", "windows": "in this installation"}


def writable_hint(kind: str | None = None) -> str:
    """How to make the data folder writable, for this kind of install."""
    return _WRITABLE.get(kind or settings.install_kind, _WRITABLE["source"])


def tool_missing(tool: str, kind: str | None = None) -> str:
    """ "The X tool is not installed ...", worded for this kind of install."""
    kind = kind or settings.install_kind
    place = _PLACE.get(kind, "on this computer (install it, or point its RETRO_ setting at it)")
    return f"The {tool} tool is not installed {place}."


WRITABLE_HINT = writable_hint()
