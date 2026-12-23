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
    vcinject: str = env("VCINJECT", "vcinject")
    vc_data_dir: str = os.environ.get("VCINJECT_DATA_DIR", "/data/vcinject")
    output_dir: str = env("OUTPUT_DIR", "")
    max_rom_bytes: int = 32 * 1024 * 1024  # a GBA cartridge address space is 32 MiB
    max_aux_bytes: int = 8 * 1024 * 1024  # patch, icon, banner
    max_cia_bytes: int = int(env("MAX_CIA_MB", "256")) * 1024 * 1024  # Fix page uploads
    build_timeout: int = int(env("BUILD_TIMEOUT", "120"))


settings = Settings()
