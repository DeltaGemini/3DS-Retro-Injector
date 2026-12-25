"""Pictures for the banner screen and the icon: from RetroManager first, then by the ROM's checksum.

1. RetroManager (the owner's own library manager, same network): its API lists each system's games
   with the pictures it has already found and checked (``GET /api/systems``,
   ``GET /api/systems/<system>/games``, ``GET /api/media/<path>``). A game is matched by its ROM file
   name, then by its title. With RetroManager's login on, this server signs in as a profile
   (``POST /api/accounts/login``) and keeps the cookie.
2. The checksum fallback: the ROM's CRC32 (worked out in the browser, so the ROM isn't uploaded for
   this) is looked up in libretro's No-Intro list for the console, which gives the release name;
   libretro thumbnails (thumbnails.libretro.com) files its title screens, box art, screenshots and
   logos by that name. Only the name is sent anywhere, never the checksum or the file.

Every picture is fetched by this server and handed to the browser from here, so RetroManager's
address and sign-in stay on the server. A picture is named by a ref the form sends back:
``rm:<RetroManager media path>`` or ``lr:<thumbnail kind>:<console list>:<release name>``.
"""

from __future__ import annotations

import io
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path

from nsui import forwarders
from nsui.config import settings

TIMEOUT = 15
MAX_IMAGE = 8 * 1024 * 1024
USER_AGENT = "3DS-Retro-Injector"
# libretro's thumbnails, tried in order: the GitHub repositories they are kept in (one per console,
# spaces written as "_"), then the thumbnail server (which stopped listing them in late 2026).
THUMB_SOURCES = (
    "https://raw.githubusercontent.com/libretro-thumbnails/{repo}/master/{kind}/{name}.png",
    "https://thumbnails.libretro.com/{database}/{kind}/{name}.png",
)

# libretro's list (and thumbnail folder) per console
DATABASES = {
    "gba": "Nintendo - Game Boy Advance",
    "gb": "Nintendo - Game Boy",
    "gbc": "Nintendo - Game Boy Color",
    "nes": "Nintendo - Nintendo Entertainment System",
    "snes": "Nintendo - Super Nintendo Entertainment System",
    "gen": "Sega - Mega Drive - Genesis",
    **{key: c.database for key, c in forwarders.CONSOLES.items()},
}
# RetroManager (EmulationStation) folder names per console, compared without case or punctuation
FOLDERS = {
    "gba": ("gba", "gameboyadvance"),
    "gb": ("gb", "gameboy"),
    "gbc": ("gbc", "gameboycolor"),
    "nes": ("nes", "famicom", "nintendoentertainmentsystem"),
    "snes": ("snes", "sfc", "superfamicom", "supernintendo", "snesna"),
    "gen": ("megadrive", "genesis", "md", "segamegadrive", "segagenesis"),
    "gg": ("gamegear", "gg"),
    "sms": ("mastersystem", "sms", "markiii"),
    "sg1000": ("sg1000", "sg"),
    "s32x": ("sega32x", "32x"),
    "pce": ("pcengine", "tg16", "turbografx16", "turbografx"),
    "sgx": ("supergrafx", "sgx"),
    "ngp": ("ngp", "neogeopocket"),
    "ngpc": ("ngpc", "neogeopocketcolor"),
    "ws": ("wonderswan", "ws"),
    "wsc": ("wonderswancolor", "wsc"),
    "lynx": ("atarilynx", "lynx"),
    "a2600": ("atari2600", "a2600"),
    "a5200": ("atari5200", "a5200"),
    "a7800": ("atari7800", "a7800"),
    "coleco": ("colecovision", "coleco"),
}
# RetroManager picture kinds, as offered: (field, label)
RM_KINDS = (
    ("screenshottitle", "Title screen"),
    ("box2d", "Box art"),
    ("screenshot", "Screenshot"),
    ("support", "Cartridge"),
    ("wheel", "Logo"),
    ("fanart", "Fan art"),
    ("marquee", "Marquee"),
)
LR_KINDS = (
    ("Named_Titles", "Title screen"),
    ("Named_Boxarts", "Box art"),
    ("Named_Snaps", "Screenshot"),
    ("Named_Logos", "Logo"),
)
# Suggested first, per slot: what a Virtual Console banner shows, and what reads at 48 x 48
BANNER_ORDER = ("Title screen", "Screenshot", "Box art", "Fan art")
ICON_ORDER = ("Box art", "Logo", "Title screen", "Cartridge")
_UNSAFE = re.compile(r'[&*/:`<>?\\|"]')  # libretro writes these as "_" in thumbnail names


class ArtError(Exception):
    """Something to tell the owner; safe to show."""


@dataclass
class Picture:
    ref: str
    label: str
    source: str  # "RetroManager" or "libretro"

    def to_dict(self) -> dict:
        return {"ref": self.ref, "label": self.label, "source": self.source}


@dataclass
class Found:
    pictures: list[Picture]
    matched: str = ""  # what was matched, for the page: "Metroid Fusion (USA), in RetroManager"
    exact: bool = False  # matched by file name or checksum: safe to pick for the owner
    notes: list[str] | None = None
    game: str = ""  # the matched game's name, e.g. "Legend of Zelda, The - A Link to the Past (USA)"
    year: str = ""
    publisher: str = ""

    def suggested(self, order: tuple[str, ...]) -> str:
        for label in order:
            for p in self.pictures:
                if p.label == label:
                    return p.ref
        return ""

    def to_dict(self) -> dict:
        return {
            "pictures": [p.to_dict() for p in self.pictures],
            "matched": self.matched,
            "exact": self.exact,
            "banner": self.suggested(BANNER_ORDER) if self.exact else "",
            "icon": self.suggested(ICON_ORDER) if self.exact else "",
            "notes": self.notes or [],
            "game": self.details() if self.exact else {},
        }

    def details(self) -> dict:
        """What the build form can fill in: titles from the game's name, and its year and publisher."""
        if not self.game:
            return {}
        long_title = display_title(self.game)
        return {
            "title": short_title(long_title),
            "long_title": long_title[:64],
            "year": self.year if re.fullmatch(r"\d{4}", self.year or "") else "",
            "publisher": (self.publisher or "")[:40],
        }


def display_title(name: str) -> str:
    """A database name as people write it: "Legend of Zelda, The - X (USA)" -> "The Legend of Zelda - X"."""
    name = re.sub(r"\s*[\(\[][^\)\]]*[\)\]]", "", name).strip()
    parts = []
    for part in name.split(" - "):
        m = re.fullmatch(r"(.+), (The|A|An|Le|La|Les|Der|Die|Das|El|Il)", part.strip())
        parts.append(f"{m.group(2)} {m.group(1)}" if m else part.strip())
    return " - ".join(p for p in parts if p)


def short_title(title: str, limit: int = 40) -> str:
    """The HOME Menu title: the whole name if it fits, else the part before " - " or ": "."""
    if len(title) <= limit:
        return title
    for sep in (" - ", ": "):
        head = title.split(sep, 1)[0]
        if len(head) <= limit:
            return head
    return title[:limit].rstrip()


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _title_key(name: str) -> str:
    """A game's name without its (tags) and [flags], for comparing titles."""
    name = re.sub(r"\s*[\(\[][^\)\]]*[\)\]]", "", Path(name).stem if "." in name[-5:] else name)
    name = re.sub(r"^(.*), the$", r"the \1", name.strip(), flags=re.I)
    return _norm(name)


# --- RetroManager -----------------------------------------------------------------------------------


class RetroManager:
    def __init__(self, base: str, profile: str = "", pin: str = ""):
        self.base = base.rstrip("/")
        self.profile = profile
        self.pin = pin
        self._cookie = ""
        self._lock = threading.Lock()
        self._lists: dict[str, tuple[float, object]] = {}  # path -> (when, parsed answer)

    def _request(self, path: str, body: dict | None = None, retry: bool = True) -> tuple[bytes, str]:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method="POST" if data else "GET")  # noqa: S310
        req.add_header("User-Agent", USER_AGENT)
        if data:
            req.add_header("Content-Type", "application/json")
        if self._cookie:
            req.add_header("Cookie", self._cookie)
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:  # noqa: S310 (the owner's URL)
                cookie = resp.headers.get("Set-Cookie", "")
                if cookie.startswith("rm_profile="):
                    self._cookie = cookie.split(";", 1)[0]
                return resp.read(MAX_IMAGE + 1), resp.headers.get("Content-Type", "")
        except urllib.error.HTTPError as exc:
            if exc.code == 401 and retry and self.profile:
                self._login()
                return self._request(path, body, retry=False)
            if exc.code == 401:
                raise ArtError(
                    "RetroManager's login is on: set RETRO_RETROMANAGER_PROFILE (and "
                    "RETRO_RETROMANAGER_PIN for an admin profile)."
                ) from exc
            if exc.code == 404:
                raise
            raise ArtError(f"RetroManager answered HTTP {exc.code}.") from exc
        except (urllib.error.URLError, OSError) as exc:
            raise ArtError(f"Couldn't reach RetroManager at {self.base} ({exc}).") from exc

    def _login(self) -> None:
        with self._lock:
            self._cookie = ""
            try:
                self._request("/api/accounts/login", {"profile": self.profile, "pin": self.pin}, retry=False)
            except urllib.error.HTTPError as exc:
                raise ArtError("RetroManager didn't accept that profile.") from exc
            except ArtError as exc:
                raise ArtError(f"RetroManager sign-in failed: {exc}") from exc

    def _json(self, path: str) -> dict:
        try:
            raw, _type = self._request(path)
        except urllib.error.HTTPError as exc:
            raise ArtError(f"RetroManager answered HTTP {exc.code}.") from exc
        try:
            data = json.loads(raw)
        except ValueError as exc:
            raise ArtError("RetroManager's answer wasn't JSON (is that its address?).") from exc
        if not isinstance(data, dict) or data.get("success") is False:
            raise ArtError(
                f"RetroManager: {data.get('error', 'request failed') if isinstance(data, dict) else ''}"
            )
        return data

    LIST_SECONDS = 300.0  # system and game lists are kept this long: each ROM chosen would fetch them

    def _kept(self, path: str, make):
        now = time.monotonic()
        with self._lock:
            hit = self._lists.get(path)
            if hit and now - hit[0] < self.LIST_SECONDS:
                return hit[1]
        value = make()
        with self._lock:
            self._lists[path] = (now, value)
        return value

    def systems(self) -> list[str]:
        return self._kept(
            "/api/systems",
            lambda: [
                str(s.get("name", "")) for s in self._json("/api/systems").get("systems", []) if s.get("name")
            ],
        )

    def games(self, system: str) -> list[dict]:
        path = f"/api/systems/{urllib.parse.quote(system)}/games"
        return self._kept(path, lambda: list(self._json(path).get("games", [])))

    def media(self, path: str) -> bytes:
        quoted = "/".join(urllib.parse.quote(part) for part in path.split("/"))
        try:
            raw, _type = self._request(f"/api/media/{quoted}")
        except urllib.error.HTTPError as exc:
            raise ArtError("RetroManager no longer has that picture.") from exc
        return raw


_RM: RetroManager | None = None


def retromanager() -> RetroManager | None:
    global _RM
    if not settings.retromanager_url:
        return None
    if _RM is None or _RM.base != settings.retromanager_url.rstrip("/"):
        _RM = RetroManager(
            settings.retromanager_url, settings.retromanager_profile, settings.retromanager_pin
        )
    return _RM


def _rm_folders(rm: RetroManager, system: str) -> list[str]:
    wanted = {_norm(a) for a in FOLDERS.get(system, (system,))}
    return [name for name in rm.systems() if _norm(name) in wanted]


def find_in_retromanager(system: str, rom_name: str, title: str) -> Found | None:
    rm = retromanager()
    if rm is None:
        return None
    stem = Path(rom_name).stem.lower() if rom_name else ""
    keys = {k for k in (_title_key(title), _title_key(rom_name)) if k}
    for folder in _rm_folders(rm, system):
        games = rm.games(folder)
        exact = [g for g in games if stem and Path(str(g.get("path", ""))).stem.lower() == stem]
        close = [
            g
            for g in games
            if keys & {_title_key(str(g.get("name", ""))), _title_key(str(g.get("path", "")))}
        ]
        for game, is_exact in [(g, True) for g in exact] + [(g, False) for g in close]:
            pictures = [
                Picture("rm:" + str(game[field]), label, "RetroManager")
                for field, label in RM_KINDS
                if isinstance(game.get(field), str) and game[field] and _safe_rm_path(game[field])
            ]
            if pictures:
                found = Found(pictures, f"{game.get('name') or game.get('path')}, in RetroManager", is_exact)
                found.game = str(game.get("name") or Path(str(game.get("path", ""))).stem)
                return found
    return None


def _safe_rm_path(path: str) -> bool:
    return (
        0 < len(path) <= 400
        and ".." not in path
        and not path.startswith(("/", "\\"))
        and path.count("/") >= 2
    )


# --- libretro, by checksum ---------------------------------------------------------------------------


_SPARE_CACHE: Path | None = None


def _use_writable_cache() -> None:
    """Point vcinject's picture-list cache at a temporary folder when its data folder can't be
    written (nothing mounted at /data in Docker), so picture lookups still work. Storage itself is
    reported on the Setup page; the lists are just downloaded again after a restart."""
    global _SPARE_CACHE
    import tempfile

    from vcinject import artwork as vc_artwork

    if getattr(vc_artwork._cache_dir, "_nsui", False):
        return
    original = vc_artwork._cache_dir

    def cache_dir() -> Path:
        global _SPARE_CACHE
        folder = original()
        if _SPARE_CACHE is None:
            try:
                folder.mkdir(parents=True, exist_ok=True)
                probe = folder / ".write-test"
                probe.write_bytes(b"")
                probe.unlink()
                return folder
            except OSError:
                _SPARE_CACHE = Path(tempfile.gettempdir()) / "retro-injector-art"
        _SPARE_CACHE.mkdir(parents=True, exist_ok=True)
        return _SPARE_CACHE

    cache_dir._nsui = True  # type: ignore[attr-defined]
    vc_artwork._cache_dir = cache_dir


def _release_database(database: str):
    """vcinject's No-Intro list for the console (downloaded once a month, then kept)."""
    from vcinject.artwork import ReleaseDatabase

    _use_writable_cache()
    return ReleaseDatabase.load(system=database)


def crc_of(system: str, rom: bytes) -> str:
    """The CRC32 No-Intro lists for a ROM: without an iNES header (NES) or a copier header (SNES)."""
    import zlib

    if system == "nes" and rom[:4] == b"NES\x1a":
        rom = rom[16:]
    elif system == "snes" and len(rom) % 1024 == 512:
        rom = rom[512:]
    return f"{zlib.crc32(rom) & 0xFFFFFFFF:08X}"


def find_by_checksum(system: str, crc: str, rom_name: str) -> Found | None:
    database = DATABASES.get(system)
    if not database or not settings.online_art:
        return None
    crc = crc.strip().upper()
    if crc and not re.fullmatch(r"[0-9A-F]{8}", crc):
        raise ArtError("That isn't a CRC32.")
    try:
        db = _release_database(database)
    except Exception as exc:  # noqa: BLE001 - offline, or vcinject missing: say so, don't fail
        raise ArtError(
            "Couldn't reach libretro's picture list just now. Try again later, or upload your own pictures."
        ) from exc
    match = db.identify_crc(crc, "", rom_name) if crc else db.identify_crc("", "", rom_name)
    if match is None:
        return None
    pictures = [Picture(f"lr:{kind}:{database}:{match.name}", label, "libretro") for kind, label in LR_KINDS]
    how = "checksum" if match.method == "crc" else "file name"
    found = Found(pictures, f"{match.name}, by its {how} (libretro)", match.method in ("crc", "filename"))
    found.game = match.name
    found.year, found.publisher = _year_and_publisher(database, crc, match.name, db)
    return found


def _year_and_publisher(database: str, crc: str, name: str = "", db=None) -> tuple[str, str]:
    """From libretro's metadata lists (vcinject downloads and keeps them). Empty when unknown.

    Looks under the ROM's checksum, then the matched release's own checksums (a ROM found by its file
    name is often a different dump), then its other regional releases: the year is often only listed
    for one of them."""
    try:
        from vcinject.artwork import _metadata

        _use_writable_cache()
        if db is None:
            db = _release_database(database)
        name = name or db.by_crc.get(crc, "")
        crcs = [crc] if crc else []
        if name:
            crcs += db.sibling_crcs(name)
            for other in db.siblings(name):
                crcs += db.crcs.get(other, [])
        crcs = list(dict.fromkeys(crcs))
        if not crcs:
            return "", ""
        return (
            _metadata("releaseyear", crcs, database) or "",
            _metadata("publisher", crcs, database) or "",
        )
    except Exception:  # noqa: BLE001 - offline, or an older vcinject: the form just stays empty
        return "", ""


# --- finding and fetching ----------------------------------------------------------------------------


def find(system: str, rom_name: str, title: str, crc: str) -> Found:
    """Pictures for a game: RetroManager's when it has the game, else libretro's by checksum."""
    notes = []
    for how in (
        lambda: find_in_retromanager(system, rom_name, title),
        lambda: find_by_checksum(system, crc, rom_name),
    ):
        try:
            found = how()
        except ArtError as exc:
            notes.append(str(exc))
            continue
        if found:
            found.notes = notes
            database = DATABASES.get(system)
            if found.exact and not found.year and crc and database and settings.online_art:
                found.year, found.publisher = _year_and_publisher(database, crc.strip().upper())
            return found
    return Found([], "", False, notes)


_CACHE: OrderedDict[str, bytes] = OrderedDict()
_CACHE_SIZE = 48
_CACHE_LOCK = threading.Lock()


def check_ref(ref: str) -> None:
    if ref.startswith("rm:"):
        if not _safe_rm_path(ref[3:]):
            raise ArtError("Unknown picture.")
        return
    if ref.startswith("lr:"):
        parts = ref.split(":", 3)
        if (
            len(parts) == 4
            and parts[1] in dict(LR_KINDS)
            and parts[2] in DATABASES.values()
            and 0 < len(parts[3]) <= 200
        ):
            return
    raise ArtError("Unknown picture.")


def fetch(ref: str) -> bytes:
    """The picture a ref names, checked to be an image. Kept for a while, so choosing is quick."""
    check_ref(ref)
    with _CACHE_LOCK:
        if ref in _CACHE:
            _CACHE.move_to_end(ref)
            return _CACHE[ref]
    if ref.startswith("rm:"):
        rm = retromanager()
        if rm is None:
            raise ArtError("RetroManager isn't set up any more.")
        data = rm.media(ref[3:])
    else:
        _lr, kind, database, name = ref.split(":", 3)
        data = _libretro(kind, database, name)
    if len(data) > MAX_IMAGE:
        raise ArtError("That picture is too big.")
    _check_image(data)
    with _CACHE_LOCK:
        _CACHE[ref] = data
        while len(_CACHE) > _CACHE_SIZE:
            _CACHE.popitem(last=False)
    return data


def _libretro(kind: str, database: str, name: str, depth: int = 0) -> bytes:
    fields = {
        "repo": urllib.parse.quote(database.replace(" ", "_")),
        "database": urllib.parse.quote(database),
        "kind": kind,
        "name": urllib.parse.quote(_UNSAFE.sub("_", name)),
    }
    problem = "libretro has no such picture for this game."
    for template in THUMB_SOURCES:
        req = urllib.request.Request(template.format(**fields), headers={"User-Agent": USER_AGENT})  # noqa: S310
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:  # noqa: S310 (fixed hosts)
                data = resp.read(MAX_IMAGE + 1)
        except urllib.error.HTTPError:
            continue
        except (urllib.error.URLError, OSError) as exc:
            problem = f"Couldn't reach libretro's thumbnails ({exc})."
            continue
        # The GitHub copies keep one region's picture as a link to another's: the file is then just
        # the other's file name. Follow it once.
        link = data.decode("utf-8", "replace").strip() if len(data) < 400 else ""
        if link.endswith(".png") and "/" not in link and depth == 0:
            return _libretro(kind, database, link[:-4], depth=1)
        return data
    raise ArtError(problem)


def _check_image(data: bytes) -> None:
    from PIL import Image

    try:
        with Image.open(io.BytesIO(data)) as img:
            img.verify()
    except Exception as exc:  # noqa: BLE001
        raise ArtError("That isn't a picture.") from exc


def thumbnail(ref: str, size: int = 320) -> bytes:
    """A small PNG of the picture, for the picker."""
    from PIL import Image

    with Image.open(io.BytesIO(fetch(ref))) as img:
        img = img.convert("RGBA")
        img.thumbnail((size, size))
        out = io.BytesIO()
        img.save(out, "PNG")
    return out.getvalue()
