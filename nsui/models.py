"""Banner models: the 3D banners a build can wear, and which one each console uses by default.

Two kinds, both from the user's own files:

* the Virtual Console looks installed on the Templates page (vcinject keeps one per console in
  ``<VCINJECT_DATA_DIR>/templates/vc_looks/<console>.bin``). Their id is ``look-<console>``.
* models added on the Templates page under "Banner models", kept in
  ``<VCINJECT_DATA_DIR>/banner_models/<id>.bin`` (a whole CBMD banner).

``index.json`` beside them holds the names given to models and each console's default. A console with
no default set uses its own installed look. Any model can be used for any console: vcinject builds
with a model by finding it where it looks for that console's look (see ``vc.build``).
"""

from __future__ import annotations

import json
import re
import secrets
import threading
from dataclasses import dataclass
from pathlib import Path

from nsui import cbmd as cbmd_format
from nsui import cgfx, cia, lz11, proc, vc
from nsui.config import writable_hint
from nsui.runner_errors import BuildError

MAX_NAME = 40
_LOCK = threading.Lock()
ID = re.compile(r"(look-[a-z0-9]{1,12}|m-[a-z0-9-]{1,40})")


@dataclass(frozen=True)
class Model:
    id: str
    name: str
    path: Path
    source: str  # where it came from, for the page
    added: bool  # added under Banner models (can be removed here)


def _data() -> Path:
    return Path(vc.settings.vc_data_dir)


def folder() -> Path:
    return _data() / "banner_models"


def _looks() -> Path:
    return _data() / "templates" / "vc_looks"


def _index_path() -> Path:
    return folder() / "index.json"


def _load_index() -> dict:
    try:
        data = json.loads(_index_path().read_text())
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    names = data.get("names") if isinstance(data.get("names"), dict) else {}
    defaults = data.get("defaults") if isinstance(data.get("defaults"), dict) else {}
    return {"names": names, "defaults": defaults}


def _save_index(index: dict) -> None:
    folder().mkdir(parents=True, exist_ok=True)
    tmp = _index_path().with_suffix(".part")
    tmp.write_text(json.dumps(index, indent=1, sort_keys=True))
    proc.replace(tmp, _index_path())


def _look_paths() -> dict[str, Path]:
    out: dict[str, Path] = {}
    if _looks().is_dir():
        for path in sorted(_looks().glob("*.bin")):
            if re.fullmatch(r"[a-z0-9]{1,12}", path.stem):
                out[path.stem] = path
    legacy = _data() / "templates" / "gba_banner.bin"  # vcinject's name before per-console looks
    if "gba" not in out and legacy.is_file():
        out["gba"] = legacy
    return out


def all_models() -> list[Model]:
    index = _load_index()
    names = index["names"]
    out = []
    for system, path in _look_paths().items():
        console = vc.SYSTEM_NAMES.get(system, system)
        mid = f"look-{system}"
        out.append(
            Model(mid, names.get(mid) or f"{console} look", path, f"{console} look on Templates", False)
        )
    if folder().is_dir():
        for path in sorted(folder().glob("m-*.bin")):
            if ID.fullmatch(path.stem):
                out.append(Model(path.stem, names.get(path.stem) or path.stem[2:], path, "Added here", True))
    return out


def get(mid: str) -> Model | None:
    if not ID.fullmatch(mid or ""):
        return None
    return next((m for m in all_models() if m.id == mid), None)


def defaults() -> dict[str, str]:
    """Console -> model id, for every console that has a model to use."""
    models = {m.id for m in all_models()}
    chosen = {k: v for k, v in _load_index()["defaults"].items() if v in models and k in vc.SYSTEM_NAMES}
    for system in _look_paths():
        chosen.setdefault(system, f"look-{system}")
    return chosen


def default_for(system: str) -> Model | None:
    mid = defaults().get(system)
    return get(mid) if mid else None


def for_build(system: str, choice: str) -> Model | None:
    """The model a build should wear, or None to leave vcinject's own choice for that console."""
    if choice:
        model = get(choice)
        if model is None:
            raise BuildError("That banner model is not installed. Choose another on the build page.")
    else:
        model = default_for(system)
    if model is None or model.id == f"look-{system}":
        return None  # vcinject uses this console's own look anyway
    return model


def banner_from_upload(name: str, data: bytes) -> bytes:
    """The CBMD banner of an uploaded .cia, .cxi or banner.bin, checked to hold a 3D model."""
    suffix = Path(name).suffix.lower()
    try:
        if suffix == ".cia":
            banner = cia.read_banner(data)
        elif suffix in (".cxi", ".app"):
            banner = cia.read_ncch_banner(data)
        elif suffix in (".bin", ".bnr"):
            banner = data
        else:
            raise BuildError("Banner models come from a .cia, .cxi or banner.bin file.")
        model = lz11.decompress(cbmd_format.parse(banner).common)
        cgfx.textures(model)
    except (cia.CiaError, cbmd_format.BannerError, lz11.LZ11Error, cgfx.CgfxError) as exc:
        raise BuildError(f"No 3D banner found in that file ({exc}).") from exc
    if b"CMDL" not in model:
        raise BuildError("That banner has no 3D model.")
    return banner


def clean_name(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    text = "".join(ch for ch in text if ch.isprintable())
    if not text:
        raise BuildError("Give the model a name.")
    if len(text) > MAX_NAME:
        raise BuildError(f"Model names are at most {MAX_NAME} characters.")
    return text


def add(name: str, filename: str, data: bytes) -> Model:
    banner = banner_from_upload(filename, data)
    label = clean_name(name or Path(filename).stem)
    slug = re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")[:24] or "model"
    mid = f"m-{slug}-{secrets.token_hex(3)}"
    with _LOCK:
        try:
            folder().mkdir(parents=True, exist_ok=True)
            tmp = folder() / f".{mid}.part"
            tmp.write_bytes(banner)
            proc.replace(tmp, folder() / f"{mid}.bin")
            index = _load_index()
            index["names"][mid] = label
            _save_index(index)
        except OSError as exc:
            raise BuildError(
                f"The templates folder is not writable ({exc.strerror}). " + writable_hint()
            ) from exc
    return Model(mid, label, folder() / f"{mid}.bin", "Added here", True)


def rename(mid: str, name: str) -> None:
    if get(mid) is None:
        raise BuildError("No such banner model.")
    label = clean_name(name)
    with _LOCK:
        index = _load_index()
        index["names"][mid] = label
        _write(index)


def set_default(mid: str, system: str) -> None:
    if system not in vc.SYSTEM_NAMES:
        raise BuildError("Unknown console.")
    if get(mid) is None:
        raise BuildError("No such banner model.")
    with _LOCK:
        index = _load_index()
        index["defaults"][system] = mid
        _write(index)


def remove(mid: str) -> None:
    model = get(mid)
    if model is None:
        raise BuildError("No such banner model.")
    if not model.added:
        raise BuildError("Looks installed for a console are kept: they are what that console builds with.")
    with _LOCK:
        try:
            model.path.unlink(missing_ok=True)
        except OSError as exc:
            raise BuildError(f"Could not remove the model ({exc.strerror}).") from exc
        index = _load_index()
        index["names"].pop(mid, None)
        index["defaults"] = {k: v for k, v in index["defaults"].items() if v != mid}
        _write(index)


def _write(index: dict) -> None:
    try:
        _save_index(index)
    except OSError as exc:
        raise BuildError(
            f"The templates folder is not writable ({exc.strerror}). " + writable_hint()
        ) from exc
