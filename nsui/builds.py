"""Finished builds kept on the server, for the Download button and FBI's Remote Install.

Builds live in the output folder (RETRO_OUTPUT_DIR) when one is set. Without one, the most recent
builds are kept in ``<RETRO_DATA_DIR>/builds`` instead, and older ones are removed.

FBI (Remote Install -> Scan QR Code) reads a URL from a QR code and downloads the .cia from it, so
the QR code holds the address of the build on this server.
"""

from __future__ import annotations

import io
import re
from contextlib import suppress
from pathlib import Path
from urllib.parse import quote, urlsplit, urlunsplit

import segno

from nsui import proc
from nsui.config import settings

KEEP = 10  # builds kept in the cache folder when there is no output folder
NAME = re.compile(r"[A-Za-z0-9._ ()\[\]-]{1,80}\.cia")  # what runner.safe_stem produces, plus .cia


def folder() -> Path:
    return Path(settings.output_dir) if settings.output_dir else Path(settings.data_dir) / "builds"


def keep(stem: str, cia: bytes) -> str | None:
    """Keep a build in the cache folder (no output folder set). Returns its name, or None if it can't."""
    where = folder()
    name = f"{stem}.cia"
    tmp = where / f".{name}.part"
    try:
        where.mkdir(parents=True, exist_ok=True)
        tmp.write_bytes(cia)
        proc.replace(tmp, where / name)
    except OSError:
        with suppress(OSError):
            tmp.unlink(missing_ok=True)
        return None
    old = sorted(where.glob("*.cia"), key=lambda p: p.stat().st_mtime, reverse=True)[KEEP:]
    for path in old:
        with suppress(OSError):
            path.unlink()
    return name


def find(name: str) -> Path | None:
    """The kept build called ``name``, if there is one. Only plain .cia names directly in the folder."""
    if not NAME.fullmatch(name) or name.startswith("."):
        return None
    path = folder() / name
    return path if path.is_file() else None


def url(base: str, name: str) -> str:
    """The address the 3DS downloads the build from: RETRO_PUBLIC_URL, else the address the browser
    used, except that a browser on this machine (localhost) gets the machine's LAN address instead,
    which the 3DS can reach."""
    return (settings.public_url or reachable(base)).rstrip("/") + "/builds/" + quote(name)


LOOPBACK = {"localhost", "127.0.0.1", "::1", "[::1]"}


def reachable(base: str) -> str:
    parts = urlsplit(base)
    if (parts.hostname or "") not in LOOPBACK:
        return base
    ip = lan_address()
    if not ip:
        return base
    port = f":{parts.port}" if parts.port else ""
    return urlunsplit((parts.scheme, f"{ip}{port}", parts.path, "", ""))


def lan_address() -> str:
    """This machine's address on the local network. A UDP socket "connects" to a public address so the
    system picks the outgoing interface; nothing is sent."""
    import socket

    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))  # TEST-NET-1: never routed, so no traffic
            ip = s.getsockname()[0]
    except OSError:
        return ""
    return "" if ip.startswith("127.") or ip == "0.0.0.0" else ip  # noqa: S104


def qr_svg(text: str) -> bytes:
    out = io.BytesIO()
    segno.make(text, error="m").save(out, kind="svg", scale=6, border=4, dark="#000", light="#fff")
    return out.getvalue()


def remove(name: str) -> bool:
    """Delete a kept build. False if there is no such build or it can't be deleted."""
    path = find(name)
    if path is None:
        return False
    try:
        path.unlink()
    except OSError:
        return False
    return True


def recent(limit: int = KEEP) -> list[dict]:
    """The newest builds in the folder: name, size in MiB, when (local time, to the minute)."""
    import time

    try:
        paths = [p for p in folder().glob("*.cia") if p.is_file() and find(p.name)]
        paths.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    except OSError:
        return []
    out = []
    for path in paths[:limit]:
        st = path.stat()
        out.append(
            {
                "name": path.name,
                "size_mib": f"{st.st_size / (1024 * 1024):.1f}",
                "when": time.strftime("%d %b %Y %H:%M", time.localtime(st.st_mtime)),
            }
        )
    return out
