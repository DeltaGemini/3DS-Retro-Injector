import dataclasses
import json

import pytest

from nsui import builds, first_run, vc


@pytest.fixture
def fresh(setup_finished):
    """A server where setup was never shown: no setup.json."""
    first_run.state_path().unlink()
    return setup_finished


HTML = {"accept": "text/html"}


def test_first_visit_goes_to_setup_once(client, fresh):
    r = client.get("/", headers=HTML, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/setup"
    page = client.get("/setup")
    assert page.status_code == 200 and "Set up 3DS Retro Injector" in page.text
    assert page.cookies.get(first_run.COOKIE) == "1"
    # The cookie keeps this browser on the Build page from now on, even before finishing.
    assert client.get("/", headers=HTML, follow_redirects=False).status_code == 200


def test_build_page_is_never_blocked(client, fresh):
    # Scripts, and the form's own "Refresh preview" (a query), always get the Build page.
    assert client.get("/", follow_redirects=False).status_code == 200
    assert client.get("/?title=x", headers=HTML, follow_redirects=False).status_code == 200


def test_skip_and_finish_are_remembered_on_the_server(client, fresh):
    r = client.post("/setup/done", data={"action": "skip"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"
    assert json.loads(first_run.state_path().read_text())["finished"] == "skipped"
    other_browser = type(client)(client.app)
    assert other_browser.get("/", headers=HTML, follow_redirects=False).status_code == 200
    client.post("/setup/done", data={"action": "finish"})
    assert first_run.read_state()["finished"] == "finished"


def test_unwritable_data_folder_still_lets_a_browser_past(client, fresh, tmp_path, monkeypatch):
    blocker = tmp_path / "file-not-folder"
    blocker.write_text("x")
    monkeypatch.setattr(
        first_run,
        "settings",
        dataclasses.replace(first_run.settings, data_dir=str(blocker), install_kind="docker"),
    )
    assert first_run.mark_finished("skipped") is False
    page = client.get("/setup")
    assert "can&#39;t be written" in page.text and "Fix in OpenMediaVault" in page.text
    assert first_run.OMV_DATA_LINE.strip() in page.text.replace("&#39;", "'")
    r = client.post("/setup/done", data={"action": "skip"}, follow_redirects=False)
    assert r.cookies.get(first_run.COOKIE) == "1"


def states(base="http://192.0.2.20:8090/"):
    return {s.key: s.state for s in first_run.steps(base)}


def test_fresh_server_states(monkeypatch, tmp_path):
    monkeypatch.setattr(
        first_run,
        "settings",
        dataclasses.replace(first_run.settings, data_dir=str(tmp_path / "d"), output_dir=""),
    )
    monkeypatch.setattr(builds, "settings", first_run.settings)
    got = states()
    assert got == {
        "storage": "done",
        "gba": "needed",
        "templates": "optional",
        "pictures": got["pictures"],  # depends on RETRO_ONLINE_ART in the environment
        "fbi": "optional",
        "build": "optional",
    }


def test_output_folder_problem_is_needed(monkeypatch, tmp_path):
    blocker = tmp_path / "out"
    blocker.write_text("x")
    monkeypatch.setattr(
        first_run, "settings", dataclasses.replace(first_run.settings, output_dir=str(blocker))
    )
    step = first_run.storage()
    assert step.state == "needed" and any(f.ok is False and f.code == str(blocker) for f in step.facts)


def test_gba_base_done_when_downloaded():
    folder = first_run.Path(vc.settings.vc_data_dir) / "templates" / "gba"
    folder.mkdir(parents=True)
    (folder / "base.cia").write_bytes(b"x")
    assert first_run.gba_base().state == "done"


def test_gba_base_download_button(client, monkeypatch):
    calls = []
    monkeypatch.setattr(vc, "ensure_gba_template", lambda: calls.append(1))
    r = client.post("/setup/gba-base")
    assert r.status_code == 200 and calls and "GBA base template is ready" in r.text

    def offline():
        raise vc.BuildError("vcinject could not download the GBA base template (is the server online?)")

    monkeypatch.setattr(vc, "ensure_gba_template", offline)
    r = client.post("/setup/gba-base")
    assert r.status_code == 400 and "is the server online" in r.text


def test_pictures_and_retromanager_test(client, monkeypatch):
    from nsui import artwork

    off = dataclasses.replace(first_run.settings, retromanager_url="", online_art=False)
    monkeypatch.setattr(first_run, "settings", off)
    assert first_run.pictures().state == "optional"
    monkeypatch.setattr(artwork, "settings", off)
    assert "not set" in client.post("/setup/test-retromanager").text

    on = dataclasses.replace(off, retromanager_url="http://192.0.2.30:5000")
    monkeypatch.setattr(first_run, "settings", on)
    monkeypatch.setattr(artwork, "settings", on)
    monkeypatch.setattr(artwork.RetroManager, "systems", lambda self: ["gba", "snes"])
    assert first_run.pictures().state == "done"
    page = client.post("/setup/test-retromanager").text
    assert "Reached RetroManager: 2 console folders" in page

    def down(self):
        raise artwork.ArtError("Couldn't reach RetroManager")

    monkeypatch.setattr(artwork.RetroManager, "systems", down)
    assert "Couldn&#39;t reach RetroManager" in client.post("/setup/test-retromanager").text


def test_fbi_local_address_is_needed_and_public_url_wins(monkeypatch):
    from nsui import builds

    monkeypatch.setattr(builds, "lan_address", lambda: "")  # no network: localhost stays as it is
    assert first_run.fbi("http://localhost:8080/").state == "needed"
    assert first_run.fbi("http://nas.local:8090/").state == "needed"
    assert first_run.fbi("http://192.0.2.20:8090/").state == "optional"
    pub = dataclasses.replace(first_run.settings, public_url="http://192.0.2.20:8090/")
    monkeypatch.setattr(first_run, "settings", pub)
    step = first_run.fbi("http://localhost:8080/")
    assert step.state == "optional" and step.extra["test_url"] == "http://192.0.2.20:8090/setup/reach"


def test_fbi_test_qr_and_reach_page(client):
    qr = client.get("/setup/qr.svg")
    assert qr.status_code == 200 and qr.headers["content-type"].startswith("image/svg+xml")
    ua = {"user-agent": "Mozilla/5.0 (Nintendo 3DS; U; ; en) Version/1.7630.EU"}
    r = client.get("/setup/reach", headers=ua)
    assert r.status_code == 200 and "This 3DS can reach the injector" in r.text
    assert first_run.read_state()["reached_from_3ds"] is True
    assert first_run.fbi("http://192.0.2.20:8090/").state == "done"
    assert "opened from a 3DS" in client.get("/setup").text


def test_first_build_step(monkeypatch, tmp_path):
    monkeypatch.setattr(builds, "settings", dataclasses.replace(builds.settings, output_dir=str(tmp_path)))
    assert first_run.first_build().state == "optional"
    (tmp_path / "Game.cia").write_bytes(b"x")
    assert first_run.first_build().state == "done"


def test_setup_page_lists_every_step_and_nav_link(client):
    page = client.get("/setup").text
    for title in ("Storage", "GBA base template", "Templates from your own dumps", "Picture lookup"):
        assert title in page
    assert 'href="/setup" aria-current="page"' in page
    assert "Skip for now" not in page  # already finished in this fixture
    assert "Go to Build" in page


def test_storage_advice_follows_the_install(client, tmp_path, monkeypatch):
    import dataclasses

    blocker = tmp_path / "file"
    blocker.write_text("x")
    for kind, wanted, unwanted in (
        ("docker", "OpenMediaVault", "RETRO_DATA_DIR to a folder"),
        ("source", "RETRO_DATA_DIR to a folder", "OpenMediaVault"),
    ):
        monkeypatch.setattr(
            first_run,
            "settings",
            dataclasses.replace(first_run.settings, data_dir=str(blocker), install_kind=kind),
        )
        monkeypatch.setattr("nsui.config.settings", first_run.settings)
        page = client.get("/setup").text
        assert wanted in page and unwanted not in page, kind


def test_fbi_address_from_localhost_is_the_lan_one(monkeypatch):
    from nsui import builds

    monkeypatch.setattr(builds, "lan_address", lambda: "192.0.2.20")
    assert first_run.install_url("http://localhost:8080/") == "http://192.0.2.20:8080"
