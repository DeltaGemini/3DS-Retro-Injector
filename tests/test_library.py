import dataclasses
import os
import re

import pytest
from make_test_roms import synthetic_rom

from nsui import builds, library, runner
from nsui.runner import Upload

HTML = {"accept": "text/html"}


@pytest.fixture
def lib(tmp_path, monkeypatch):
    for module in (library, builds, runner):
        monkeypatch.setattr(
            module, "settings", dataclasses.replace(module.settings, data_dir=str(tmp_path), output_dir="")
        )
    return tmp_path / "library"


def test_save_load_update_remove(lib):
    pid = library.save(
        "",
        "My Game",
        "gba",
        {"title": "My Game"},
        ["A"],
        ["sleep_patch"],
        {"rom": Upload("dir/g.gba", b"rom"), "icon": None},
    )
    assert library.PID.fullmatch(pid)
    p = library.load(pid)
    assert p.title == "My Game" and p.files == {"rom": "g.gba"} and p.lid_buttons == ["A"]
    same = library.save(
        pid, "My Game", "gba", {"title": "Renamed"}, [], [], {"icon": Upload("i.png", b"png")}
    )
    assert same == pid
    p = library.load(pid)
    assert p.values["title"] == "Renamed" and set(p.files) == {"rom", "icon"}
    assert library.files(pid)["rom"].data == b"rom"
    assert [x.id for x in library.all_projects()] == [pid]
    assert library.remove(pid) and library.load(pid) is None


@pytest.mark.parametrize("pid", ["../x", "p-", "P-ABC", "p-a/b", ""])
def test_odd_ids_are_refused(lib, pid):
    assert library.load(pid) is None and not library.remove(pid) and library.files(pid) == {}


@pytest.mark.skipif(os.geteuid() == 0, reason="root can write anywhere")
def test_read_only_folder_raises(lib, monkeypatch):
    lib.parent.chmod(0o500)
    try:
        with pytest.raises(library.LibraryError, match="not writable"):
            library.save("", "G", "gba", {}, [], [], {"rom": Upload("g.gba", b"x")})
    finally:
        lib.parent.chmod(0o700)


def test_build_saves_then_rebuilds_from_the_library(client, fake_tool, lib):
    r = client.post(
        "/build",
        files={"rom": ("Game.gba", synthetic_rom(), "x")},
        data={"title": "Game", "keep_project": "1"},
        headers=HTML,
    )
    assert r.status_code == 200 and "Saved in the library." in r.text
    [p] = library.all_projects()
    assert p.title == "Game" and p.files["rom"] == "Game.gba"
    page = client.get("/library")
    assert "Game.gba" in page.text
    open_link = re.search(r'href="(/\?[^"]*project=' + p.id + ')"', page.text).group(1).replace("&amp;", "&")
    form = client.get(open_link)
    assert "Opened" in form.text and f'value="{p.id}"' in form.text and 'value="Game"' in form.text
    r = client.post("/build", data={"project": p.id, "title": "Game 2", "keep_project": "1"}, headers=HTML)
    assert r.status_code == 200 and "Game 2" in r.text
    assert library.load(p.id).title == "Game 2" and len(library.all_projects()) == 1
    r = client.post(f"/library/{p.id}/delete", follow_redirects=False)
    assert r.status_code == 303 and library.all_projects() == []
    assert client.post(f"/library/{p.id}/delete").status_code == 404


def test_without_the_tick_nothing_is_saved(client, fake_tool, lib):
    client.post("/build", files={"rom": ("g.gba", synthetic_rom(), "x")}, headers=HTML)
    assert library.all_projects() == []
    assert "Choose a ROM" in client.post("/build", data={"project": "p-missing-000000"}, headers=HTML).text
