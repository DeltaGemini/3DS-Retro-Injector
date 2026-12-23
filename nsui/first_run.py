"""First-time setup: what this server still needs, worked out live, for the /setup page.

Each step reports a state: ``done``, ``needed`` (the owner should act) or ``optional``. Nothing here
blocks a build: the page only explains and links. Whether the owner finished or skipped the page is
kept in ``<RETRO_DATA_DIR>/setup.json`` (and a cookie, for when the data folder can't be written), so
the Build page sends a browser to /setup by itself only once.
"""

from __future__ import annotations

import json
import os
import secrets
import time
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from nsui import builds, forwarders, library, models, vc
from nsui.config import settings, writable_hint

STATE_FILE = "setup.json"
COOKIE = "setup_seen"
REACH_PATH = "/setup/reach"
DONE, NEEDED, OPTIONAL = "done", "needed", "optional"
# What the compose file needs for /data (deploy/omv/retro-injector.compose.yml has the same line).
OMV_DATA_LINE = "      - ${RETRO_DATA_DIR:-${LIBRARY_DIR}/nsui}:/data"


@dataclass
class Fact:
    ok: bool | None  # True: fine, False: a problem, None: neutral (not set up, optional)
    text: str
    code: str = ""  # a path or setting shown in monospace after the text


@dataclass
class Step:
    key: str
    title: str
    state: str
    facts: list[Fact] = field(default_factory=list)
    extra: dict = field(default_factory=dict)


# --- remembered state ------------------------------------------------------------------------------


def state_path() -> Path:
    return Path(settings.data_dir) / STATE_FILE


def read_state() -> dict:
    try:
        data = json.loads(state_path().read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def write_state(**changes) -> bool:
    """Merge ``changes`` into setup.json. False when the data folder can't be written."""
    data = {**read_state(), **changes}
    path = state_path()
    tmp = path.with_name(f".{STATE_FILE}.part")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(data, indent=1, sort_keys=True))
        os.replace(tmp, path)
    except OSError:
        with suppress(OSError):
            tmp.unlink(missing_ok=True)
        return False
    return True


def finished() -> bool:
    """The owner finished or skipped setup (on this server)."""
    return bool(read_state().get("finished"))


def mark_finished(how: str) -> bool:
    return write_state(finished=how, finished_at=int(time.time()))


def mark_reached(from_3ds: bool) -> bool:
    return write_state(reached_at=int(time.time()), reached_from_3ds=from_3ds)


# --- checks ----------------------------------------------------------------------------------------


def writable(folder: Path) -> str:
    """'' if files can be made in ``folder`` (created if missing), else why not."""
    probe = folder / f".write-test-{secrets.token_hex(4)}"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        probe.write_bytes(b"")
        probe.unlink()
    except OSError as exc:
        return exc.strerror or str(exc)
    return ""


def _inside(child: str, parent: str) -> bool:
    try:
        Path(child).resolve().relative_to(Path(parent).resolve())
    except ValueError:
        return False
    return True


def storage() -> Step:
    facts = []
    data_err = writable(Path(settings.data_dir))
    if data_err:
        facts.append(
            Fact(
                False,
                f"The data folder can't be written ({data_err}). Templates, the library and this page's "
                "progress can't be kept:",
                settings.data_dir,
            )
        )
    else:
        facts.append(
            Fact(True, "The data folder can be written (templates, library, settings):", settings.data_dir)
        )
    vc_ok = True
    if not _inside(settings_vc_dir(), settings.data_dir):
        vc_err = writable(Path(settings_vc_dir()))
        vc_ok = not vc_err
        facts.append(
            Fact(
                vc_ok,
                "Templates folder " + (f"can't be written ({vc_err}):" if vc_err else "can be written:"),
                settings_vc_dir(),
            )
        )
    out_ok = True
    if settings.output_dir:
        out_err = writable(Path(settings.output_dir))
        out_ok = not out_err
        facts.append(
            Fact(
                out_ok,
                f"The output folder can't be written ({out_err}); builds fail to save until it can:"
                if out_err
                else "Every build is also saved in the output folder:",
                settings.output_dir,
            )
        )
    else:
        facts.append(
            Fact(
                None,
                f"No output folder (RETRO_OUTPUT_DIR): the last {builds.KEEP} builds are kept in the data "
                "folder.",
            )
        )
    if not data_err:
        count = len(library.all_projects())
        facts.append(
            Fact(True, f"Library: {count} saved project{'' if count == 1 else 's'} in", str(library.folder()))
        )
    ok = not data_err and vc_ok and out_ok
    return Step(
        "storage",
        "Storage",
        DONE if ok else NEEDED,
        facts,
        {"data_ok": not data_err, "omv_line": OMV_DATA_LINE, "hint": writable_hint()},
    )


def settings_vc_dir() -> str:
    return vc.settings.vc_data_dir


def gba_base_ready() -> bool:
    folder = Path(settings_vc_dir()) / "templates" / "gba"
    try:
        return folder.is_dir() and any(folder.iterdir())
    except OSError:
        return False


def gba_base() -> Step:
    ready = gba_base_ready()
    facts = [
        Fact(True, "Downloaded: GBA builds can get the Virtual Console look.")
        if ready
        else Fact(None, "Not downloaded yet. Until then GBA games build with gba2cia and a plain banner.")
    ]
    return Step("gba", "GBA base template", DONE if ready else NEEDED, facts)


def templates() -> Step:
    ready = vc.readiness()
    look = any(r.get("look") for r in ready.values())
    nintendo = [vc.SYSTEM_NAMES[k] for k in ("gb", "gbc", "nes") if ready.get(k, {}).get("emulator")]
    inject_keys = ["snes", "gen", *forwarders.CONSOLES]
    injects = sum(1 for k in inject_keys if ready.get(k, {}).get("emulator"))
    added = sum(1 for m in models.all_models() if m.added)
    facts = [
        Fact(look or None, "Banner look (the rotating 3D console): " + ("ready" if look else "none yet")),
        Fact(
            bool(nintendo) or None,
            "Nintendo's own emulators (Game Boy, Game Boy Color, NES): "
            + (", ".join(nintendo) if nintendo else "none yet"),
        ),
        Fact(
            bool(injects) or None,
            f"Emulator injects (SNES, Mega Drive, RetroArch consoles): {injects} of {len(inject_keys)} ready",
        ),
        Fact(bool(added) or None, f"Banner models added: {added or 'none'}"),
    ]
    return Step("templates", "Templates from your own dumps", DONE if look else OPTIONAL, facts)


def pictures() -> Step:
    facts = []
    if settings.retromanager_url:
        who = (
            f"signs in as the profile {settings.retromanager_profile!r}"
            if settings.retromanager_profile
            else "no profile (fine if its login is off)"
        )
        facts.append(Fact(True, f"RetroManager is set (RETRO_RETROMANAGER_URL), {who}."))
    else:
        facts.append(Fact(None, "RetroManager is not set (RETRO_RETROMANAGER_URL)."))
    facts.append(
        Fact(
            settings.online_art or None,
            "Online pictures by checksum (libretro): "
            + ("on" if settings.online_art else "off (RETRO_ONLINE_ART=0)"),
        )
    )
    on = bool(settings.retromanager_url) or settings.online_art
    return Step(
        "pictures",
        "Picture lookup",
        DONE if on else OPTIONAL,
        facts,
        {"retromanager": bool(settings.retromanager_url)},
    )


def test_retromanager() -> tuple[bool, str]:
    """Ask RetroManager for its consoles: (worked, what to show)."""
    from nsui import artwork

    rm = artwork.retromanager()
    if rm is None:
        return False, "RETRO_RETROMANAGER_URL is not set."
    try:
        count = len(rm.systems())
    except artwork.ArtError as exc:
        return False, str(exc)
    return True, f"Reached RetroManager: {count} console folder{'' if count == 1 else 's'}."


def _local_only(url: str) -> bool:
    """A host a 3DS can't reach or look up: localhost, loopback, or a .local (mDNS) name."""
    host = (urlsplit(url).hostname or "").lower()
    return host in ("localhost", "::1") or host.startswith("127.") or host.endswith((".local", ".localhost"))


def install_url(base_url: str) -> str:
    """The address FBI's QR codes hold: RETRO_PUBLIC_URL, else the one the browser used (a localhost
    one swapped for this machine's LAN address, as builds.url does)."""
    return (settings.public_url or builds.reachable(base_url)).rstrip("/")


def fbi(base_url: str) -> Step:
    url = install_url(base_url)
    st = read_state()
    reached = st.get("reached_at")
    facts = []
    if settings.public_url:
        facts.append(Fact(True, "RETRO_PUBLIC_URL is set; FBI's QR codes hold", url))
    else:
        facts.append(
            Fact(
                None,
                "RETRO_PUBLIC_URL is not set, so FBI's QR codes hold the address this browser used:",
                url,
            )
        )
    local = _local_only(url)
    if local:
        facts.append(
            Fact(False, "A 3DS can't reach that address (it is this machine's own, or a .local name).")
        )
    if reached:
        when = time.strftime("%d %b %Y %H:%M", time.localtime(reached))
        who = "a 3DS" if st.get("reached_from_3ds") else "a device"
        facts.append(Fact(True, f"The test page was opened from {who} on {when}."))
    state = DONE if reached and not local else NEEDED if local else OPTIONAL
    return Step(
        "fbi", "Install from the 3DS (FBI)", state, facts, {"test_url": url + REACH_PATH, "local": local}
    )


def first_build() -> Step:
    count = len(builds.recent(limit=1))
    facts = [
        Fact(True, "A build is on the Builds page.") if count else Fact(None, "No builds yet."),
    ]
    return Step("build", "Build your first title", DONE if count else OPTIONAL, facts)


def steps(base_url: str) -> list[Step]:
    return [storage(), gba_base(), templates(), pictures(), fbi(base_url), first_build()]
