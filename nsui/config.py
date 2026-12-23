from __future__ import annotations

import os
from dataclasses import dataclass


def env(name: str, default: str) -> str:
    """RETRO_<name>, or the pre-rename NSUI_<name>, or the default."""
    return os.environ.get(f"RETRO_{name}", os.environ.get(f"NSUI_{name}", default))


@dataclass(frozen=True)
class Settings:
    host: str = env("HOST", "0.0.0.0")  # noqa: S104 (inside the container)
    port: int = int(env("PORT", "8080"))
    gba2cia: str = env("GBA2CIA", "gba2cia")
    goomba_path: str = env("GOOMBA_PATH", "")
    # Empty: vcinject with the extra RetroArch consoles (python -m nsui.vcinject_ext). A path: that
    # vcinject command as it is, without them.
    vcinject: str = env("VCINJECT", "")
    vc_data_dir: str = os.environ.get("VCINJECT_DATA_DIR", "/data/vcinject")
    output_dir: str = env("OUTPUT_DIR", "")
    data_dir: str = env("DATA_DIR", "/data")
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


# Shown when the data folder can't be written: the container's own disk is read-only (compose
# read_only: true), so /data must be a mounted folder the container's user can write to.
WRITABLE_HINT = (
    "Mount a folder at /data that the container's user can write to: in the compose file, add a "
    "volume line such as '- /path/on/nas/nsui:/data' under volumes, owned by the same user as the "
    "output folder, then bring the container up again."
)
