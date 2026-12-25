import dataclasses
import io
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote

import pytest
from PIL import Image

from nsui import artwork, runner

HTML = {"accept": "text/html"}


def png(colour=(200, 30, 30), size=(64, 32)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, colour).save(out, "PNG")
    return out.getvalue()


GAMES = [
    {
        "path": "./Metroid Fusion (USA).gba",
        "name": "Metroid Fusion",
        "screenshottitle": "Game Boy Advance/screenshottitle/Metroid Fusion (USA).png",
        "box2d": "Game Boy Advance/box2d/Metroid Fusion (USA).png",
        "wheel": None,
    },
    {
        "path": "./Kirby (USA).gba",
        "name": "Kirby: Nightmare in Dream Land",
        "box2d": "Game Boy Advance/box2d/Kirby (USA).png",
    },
]


class FakeRM(BaseHTTPRequestHandler):
    login = False
    seen: list = []

    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json", cookie=""):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        if cookie:
            self.send_header("Set-Cookie", cookie + "; Path=/; HttpOnly")
        self.end_headers()
        self.wfile.write(body if isinstance(body, bytes) else json.dumps(body).encode())

    def do_GET(self):
        FakeRM.seen.append(self.path)
        if FakeRM.login and "rm_profile=ok" not in self.headers.get("Cookie", ""):
            return self._send(401, {"success": False})
        path = unquote(self.path)
        if path == "/api/systems":
            return self._send(200, {"success": True, "systems": [{"name": "gba"}, {"name": "snes"}]})
        if path == "/api/systems/gba/games":
            return self._send(200, {"success": True, "games": GAMES})
        if path.startswith("/api/media/Game Boy Advance/"):
            return self._send(200, png(), "image/png")
        if path.startswith("/Nintendo - Game Boy Advance/Named_Logos/Golden Sun (USA, Europe)"):
            return self._send(200, b"Golden Sun (Europe).png", "text/plain")  # a GitHub link file
        if path.startswith("/Nintendo - Game Boy Advance/"):  # stands in for libretro's thumbnails
            return self._send(200, png((0, 90, 200)), "image/png")
        return self._send(404, {"success": False})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/api/accounts/login" and body == {"profile": "Pat", "pin": "1234"}:
            return self._send(200, {"success": True}, cookie="rm_profile=ok")
        return self._send(403, {"success": False})


@pytest.fixture
def rm(monkeypatch):
    server = ThreadingHTTPServer(("127.0.0.1", 0), FakeRM)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    FakeRM.login, FakeRM.seen = False, []
    monkeypatch.setattr(
        artwork, "settings", dataclasses.replace(artwork.settings, retromanager_url=base, online_art=True)
    )
    monkeypatch.setattr(artwork, "_RM", None)
    monkeypatch.setattr(
        artwork, "THUMB_SOURCES", (base + "/gone/{kind}/{name}.png", base + "/{database}/{kind}/{name}.png")
    )
    artwork._CACHE.clear()
    yield base
    server.shutdown()


class FakeDb:
    def identify_crc(self, crc, code, filename):
        if crc == "1234ABCD":
            return type("M", (), {"name": "Golden Sun (USA, Europe)", "method": "crc"})()
        return None


def test_retromanager_match_by_file_name(rm):
    found = artwork.find("gba", "Metroid Fusion (USA).gba", "", "")
    assert found.exact and "Metroid Fusion" in found.matched
    d = found.to_dict()
    assert d["banner"] == "rm:" + GAMES[0]["screenshottitle"] and d["icon"] == "rm:" + GAMES[0]["box2d"]
    assert artwork.fetch(d["banner"])[:4] == b"\x89PNG"


def test_retromanager_match_by_title_is_not_picked_for_you(rm):
    found = artwork.find("gba", "kirby nightmare.gba", "Kirby: Nightmare in Dream Land", "")
    assert found.pictures and not found.exact and found.to_dict()["banner"] == ""


def test_retromanager_login(rm, monkeypatch):
    FakeRM.login = True
    with pytest.raises(artwork.ArtError, match="login is on"):
        artwork.find_in_retromanager("gba", "Metroid Fusion (USA).gba", "")
    monkeypatch.setattr(
        artwork,
        "settings",
        dataclasses.replace(artwork.settings, retromanager_profile="Pat", retromanager_pin="1234"),
    )
    monkeypatch.setattr(artwork, "_RM", None)
    assert artwork.find_in_retromanager("gba", "Metroid Fusion (USA).gba", "").exact


def test_checksum_fallback(rm, monkeypatch):
    monkeypatch.setattr(artwork, "_release_database", lambda db: FakeDb())
    found = artwork.find("gba", "golden.gba", "", "1234abcd")
    assert found.exact and "Golden Sun" in found.matched and "checksum" in found.matched
    ref = found.to_dict()["banner"]
    assert ref == "lr:Named_Titles:Nintendo - Game Boy Advance:Golden Sun (USA, Europe)"
    assert artwork.fetch(ref)[:4] == b"\x89PNG"
    assert artwork.fetch(ref.replace("Named_Titles", "Named_Logos"))[:4] == b"\x89PNG"
    assert not any("1234" in p for p in FakeRM.seen)  # the checksum never leaves the server


def test_nothing_found_says_why(rm, monkeypatch):
    monkeypatch.setattr(artwork, "_release_database", lambda db: FakeDb())
    found = artwork.find("gba", "unknown.gba", "", "00000000")
    assert found.pictures == []


def test_unreachable_retromanager_still_falls_back(monkeypatch):
    monkeypatch.setattr(
        artwork,
        "settings",
        dataclasses.replace(artwork.settings, retromanager_url="http://127.0.0.1:9", online_art=True),
    )
    monkeypatch.setattr(artwork, "_RM", None)
    monkeypatch.setattr(artwork, "_release_database", lambda db: FakeDb())
    found = artwork.find("gba", "g.gba", "", "1234ABCD")
    assert found.pictures and any("Couldn't reach RetroManager" in n for n in found.notes)


@pytest.mark.parametrize(
    "ref",
    [
        "rm:../../etc/passwd",
        "rm:/abs/x/y.png",
        "rm:a.png",
        "lr:Named_Titles:Elsewhere:Game",
        "lr:Bad:Nintendo - Game Boy Advance:Game",
        "http://example.com/x.png",
        "",
    ],
)
def test_odd_refs_are_refused(rm, ref):
    with pytest.raises(artwork.ArtError):
        artwork.fetch(ref)


def test_crc_skips_headers():
    rom = b"\x01\x02\x03" * 100
    assert artwork.crc_of("nes", b"NES\x1a" + bytes(12) + rom) == artwork.crc_of("gba", rom)
    assert artwork.crc_of("snes", bytes(512) + rom * 1024) == artwork.crc_of("gba", rom * 1024)


def test_routes_and_a_build_with_picked_pictures(client, fake_tool, rm, monkeypatch):
    from make_test_roms import synthetic_rom

    r = client.get("/art/find", params={"system": "gba", "rom": "Metroid Fusion (USA).gba"})
    d = r.json()
    assert d["exact"] and len(d["pictures"]) == 2
    img = client.get("/art/image", params={"ref": d["banner"]})
    assert img.status_code == 200 and img.headers["content-type"] == "image/png"
    assert client.get("/art/image", params={"ref": "rm:../x/y"}).status_code == 404
    assert client.get("/art/find", params={"system": "nope"}).status_code == 400

    seen = {}
    real = runner.build_cia

    def spy(rom, opts, patch, icon, banner, sound=None):
        seen["icon"], seen["banner"] = icon, banner
        return real(rom, opts, patch, icon, banner, sound)

    monkeypatch.setattr("nsui.web.build_cia", spy)
    r = client.post(
        "/build",
        files={"rom": ("Metroid Fusion (USA).gba", synthetic_rom(), "x")},
        data={"banner_art": d["banner"], "icon_art": d["icon"]},
        headers=HTML,
    )
    assert r.status_code == 200, r.text[:500]
    assert seen["banner"].data[:4] == b"\x89PNG" and seen["icon"].name == "icon.png"
    r = client.post(
        "/build",
        files={"rom": ("g.gba", synthetic_rom(), "x")},
        data={"banner_art": "rm:../x/y"},
        headers=HTML,
    )
    assert r.status_code == 400 and "banner picture" in r.text


def test_page_shows_the_picker(client, rm):
    page = client.get("/").text
    assert "data-art-ready" in page and "RetroManager" in page


@pytest.mark.parametrize(
    ("name", "long", "short"),
    [
        ("Golden Sun (USA, Europe)", "Golden Sun", "Golden Sun"),
        (
            "Legend of Zelda, The - A Link to the Past & Four Swords (USA) [b]",
            "The Legend of Zelda - A Link to the Past & Four Swords",
            "The Legend of Zelda",
        ),
        (
            "Pokemon - Fire Red Version (USA, Europe) (Rev 1)",
            "Pokemon - Fire Red Version",
            "Pokemon - Fire Red Version",
        ),
    ],
)
def test_titles_from_database_names(name, long, short):
    assert artwork.display_title(name) == long
    assert artwork.short_title(long) == short


def test_checksum_match_fills_the_game_details(rm, monkeypatch):
    monkeypatch.setattr(artwork, "_release_database", lambda db: FakeDb())
    monkeypatch.setattr(artwork, "_year_and_publisher", lambda *a, **k: ("2001", "Nintendo"))
    game = artwork.find("gba", "golden.gba", "", "1234abcd").to_dict()["game"]
    assert game == {
        "title": "Golden Sun",
        "long_title": "Golden Sun",
        "year": "2001",
        "publisher": "Nintendo",
    }


def test_a_guess_fills_nothing(rm):
    found = artwork.find("gba", "", "metroid", "")
    assert not found.exact and found.to_dict()["game"] == {}


def test_retromanager_lists_are_kept_a_while(rm, monkeypatch):
    client = artwork.retromanager()
    seen = []
    real = client._json
    monkeypatch.setattr(client, "_json", lambda path: seen.append(path) or real(path))
    artwork.find("gba", "Metroid Fusion (USA).gba", "", "")
    artwork.find("gba", "Metroid Fusion (USA).gba", "", "")
    assert len(seen) == 2  # systems and the console's games, once each
    monkeypatch.setattr(client, "LIST_SECONDS", 0.0)
    artwork.find("gba", "Metroid Fusion (USA).gba", "", "")
    assert len(seen) == 4


def test_no_retromanager_is_not_a_complaint(monkeypatch):
    monkeypatch.setattr(
        artwork, "settings", dataclasses.replace(artwork.settings, retromanager_url="", online_art=False)
    )
    found = artwork.find("gba", "Game.gba", "Game", "")
    assert found.notes == []


def test_libretro_trouble_is_said_plainly(monkeypatch):
    monkeypatch.setattr(
        artwork, "settings", dataclasses.replace(artwork.settings, retromanager_url="", online_art=True)
    )

    def broken(database):
        raise OSError(30, "Read-only file system", "/data/vcinject")

    monkeypatch.setattr(artwork, "_release_database", broken)
    notes = " ".join(artwork.find("gba", "Game.gba", "Game", "1234ABCD").notes)
    assert "Errno" not in notes and "/data" not in notes and "RETRO_" not in notes
    assert "libretro" in notes


def test_picture_lists_fall_back_to_a_temporary_folder(monkeypatch, tmp_path):

    from vcinject import artwork as vc_artwork

    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0o500)
    try:
        monkeypatch.setattr(vc_artwork, "_cache_dir", lambda: locked / "artwork")
        monkeypatch.setattr(artwork, "_SPARE_CACHE", None)
        monkeypatch.setattr(
            artwork.tempfile if hasattr(artwork, "tempfile") else __import__("tempfile"),
            "tempdir",
            str(tmp_path),
        )
        artwork._use_writable_cache()
        folder = vc_artwork._cache_dir()
        assert folder == tmp_path / "retro-injector-art" and folder.is_dir()
    finally:
        locked.chmod(0o700)


def test_year_comes_from_the_matched_release_when_the_dump_differs(monkeypatch):
    import vcinject.artwork as vc_artwork

    class Db:
        by_crc = {"AAAA0000": "Game (USA)"}
        crcs = {"Game (USA)": ["AAAA0000"], "Game (Japan)": ["BBBB0000"]}

        def sibling_crcs(self, name):
            return list(self.crcs[name])

        def siblings(self, name):
            return ["Game (Japan)"]

    table = {("releaseyear", "BBBB0000"): "2002", ("publisher", "AAAA0000"): "Maker"}

    def metadata(field, crcs, system):
        return next((table[(field, c)] for c in crcs if (field, c) in table), None)

    monkeypatch.setattr(vc_artwork, "_metadata", metadata)
    # a ROM found by its file name: its own checksum (FFFF0000) isn't listed
    assert artwork._year_and_publisher("db", "FFFF0000", "Game (USA)", Db()) == ("2002", "Maker")
