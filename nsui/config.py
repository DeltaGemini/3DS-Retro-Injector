from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    host: str = os.environ.get("NSUI_HOST", "0.0.0.0")  # noqa: S104 (inside the container)
    port: int = int(os.environ.get("NSUI_PORT", "8080"))
    gba2cia: str = os.environ.get("NSUI_GBA2CIA", "gba2cia")
    goomba_path: str = os.environ.get("NSUI_GOOMBA_PATH", "")
    vcinject: str = os.environ.get("NSUI_VCINJECT", "vcinject")
    vc_data_dir: str = os.environ.get("VCINJECT_DATA_DIR", "/data/vcinject")
    output_dir: str = os.environ.get("NSUI_OUTPUT_DIR", "")
    max_rom_bytes: int = 32 * 1024 * 1024  # a GBA cartridge address space is 32 MiB
    max_aux_bytes: int = 8 * 1024 * 1024  # patch, icon, banner
    max_cia_bytes: int = int(os.environ.get("NSUI_MAX_CIA_MB", "256")) * 1024 * 1024  # Fix page uploads
    build_timeout: int = int(os.environ.get("NSUI_BUILD_TIMEOUT", "120"))


settings = Settings()
