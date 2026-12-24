"""The library: saved projects, so a game can be opened again and rebuilt later.

A project is a folder ``<RETRO_DATA_DIR>/library/<id>/`` holding ``project.json`` (the build form's
values) and the files that were uploaded with it (the ROM, and any patch, icon, banner, sound,
border or bottom-screen image), each stored under its slot name. Opening a project fills the build
form again; files not chosen afresh come from the project.

Everything stays on the server's own data folder: ROMs are never sent anywhere else.
"""

from __future__ import annotations

import json
import re
import secrets
import shutil
import time
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path

from nsui import proc
from nsui.config import settings, writable_hint
from nsui.runner import Upload

SLOTS = ("rom", "patch", "icon", "banner", "sound", "fw_border", "fw_bottom", "gb_patch", "logo")
PID = re.compile(r"p-[a-z0-9-]{1,40}")
MAX_VALUE = 4000  # the longest form field (fw_settings, fw_core)


class LibraryError(Exception):
    pass


@dataclass
class Project:
    id: str
    title: str
    system: str
    values: dict[str, str]
    lid_buttons: list[str] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)  # tick boxes that were on: sleep_patch, online
    files: dict[str, str] = field(default_factory=dict)  # slot -> original file name
    created: float = 0.0
    updated: float = 0.0

    @property
    def when(self) -> str:
        return time.strftime("%d %b %Y %H:%M", time.localtime(self.updated))


def folder() -> Path:
    return Path(settings.data_dir) / "library"


def _dir(pid: str) -> Path | None:
    return folder() / pid if PID.fullmatch(pid or "") else None


def _clean_name(name: str) -> str:
    name = Path(name.replace("\\", "/")).name
    return "".join(ch for ch in name if ch.isprintable())[:120] or "file"


def load(pid: str) -> Project | None:
    where = _dir(pid)
    if where is None:
        return None
    try:
        raw = json.loads((where / "project.json").read_text(encoding="utf-8"))
        files = {s: str(n) for s, n in raw.get("files", {}).items() if s in SLOTS and (where / s).is_file()}
        return Project(
            pid,
            str(raw.get("title", "")),
            str(raw.get("system", "")),
            {str(k): str(v)[:MAX_VALUE] for k, v in raw.get("values", {}).items()},
            [str(b) for b in raw.get("lid_buttons", [])],
            [str(f) for f in raw.get("flags", [])],
            files,
            float(raw.get("created", 0)),
            float(raw.get("updated", 0)),
        )
    except (OSError, ValueError, TypeError, AttributeError):
        return None


def files(pid: str) -> dict[str, Upload]:
    """A project's stored files, as uploads, by slot."""
    project = load(pid)
    if project is None:
        return {}
    out = {}
    for slot, name in project.files.items():
        with suppress(OSError):
            out[slot] = Upload(name, (folder() / pid / slot).read_bytes())
    return out


def all_projects() -> list[Project]:
    try:
        ids = [p.name for p in folder().iterdir() if p.is_dir() and PID.fullmatch(p.name)]
    except OSError:
        return []
    projects = [p for p in map(load, ids) if p is not None]
    projects.sort(key=lambda p: p.updated, reverse=True)
    return projects


def save(
    pid: str,
    title: str,
    system: str,
    values: dict[str, str],
    lid_buttons: list[str],
    flags: list[str],
    uploads: dict[str, Upload | None],
) -> str:
    """Create a project (pid empty or unknown) or update one. New uploads replace stored files.

    Returns the project's id. Raises LibraryError when the data folder can't be written.
    """
    old = load(pid) if pid else None
    if old is None:
        slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:24] or "game"
        pid = f"p-{slug}-{secrets.token_hex(3)}"
    where = folder() / pid
    names = dict(old.files) if old else {}
    now = time.time()
    try:
        where.mkdir(parents=True, exist_ok=True)
        for slot, up in uploads.items():
            if slot in SLOTS and up is not None and up.data:
                tmp = where / f".{slot}.part"
                tmp.write_bytes(up.data)
                proc.replace(tmp, where / slot)
                names[slot] = _clean_name(up.name)
        record = {
            "title": title[:120],
            "system": system,
            "values": {k: str(v)[:MAX_VALUE] for k, v in values.items()},
            "lid_buttons": list(lid_buttons),
            "flags": list(flags),
            "files": names,
            "created": old.created if old else now,
            "updated": now,
        }
        tmp = where / ".project.json.part"
        tmp.write_text(json.dumps(record, indent=1), encoding="utf-8")
        proc.replace(tmp, where / "project.json")
    except OSError as exc:
        if old is None:
            shutil.rmtree(where, ignore_errors=True)
        raise LibraryError(
            f"The library folder is not writable ({exc.strerror}). " + writable_hint()
        ) from exc
    return pid


def remove(pid: str) -> bool:
    where = _dir(pid)
    if where is None or load(pid) is None:
        return False
    try:
        shutil.rmtree(where)
    except OSError:
        return False
    return True
