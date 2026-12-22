"""Engine routing, the vcinject engine and the Templates page."""

from make_test_roms import synthetic_gb, synthetic_rom


def post(client, rom=None, name="game.gba", extra_files=None, **data):
    files = {"rom": (name, rom if rom is not None else synthetic_rom(), "application/octet-stream")}
    files.update(extra_files or {})
    return client.post("/build", files=files, data=data)


def test_auto_uses_gba2cia_until_a_banner_look_is_installed(client, fake_tool, fake_vcinject):
    r = post(client)
    assert r.status_code == 200 and r.content.startswith(b"CIA:")
    (fake_vcinject / "look").write_text("x")
    r = post(client)
    assert r.content.startswith(b"VCCIA ")


def test_vcinject_engine_gets_the_plate_fields(client, fake_vcinject):
    r = post(
        client,
        engine="vcinject",
        title="Hello",
        long_title="Hello Long",
        released="2004",
        plate_lang="fr",
        publisher="Me",
        title_id="000400000F123400",
    )
    assert r.status_code == 200
    for want in (b"-t Hello", b"--long-title Hello Long", b"--released 2004", b"--plate-lang fr"):
        assert want in r.content
    assert b"--title-id 000400000F123400" in r.content and b"--offline" in r.content
    assert (fake_vcinject / "templates" / "gba").is_dir()  # the GBA base was fetched once


def test_online_artwork_drops_offline(client, fake_vcinject):
    r = post(client, engine="vcinject", online="1")
    assert b"--offline" not in r.content


def test_other_consoles_need_a_template_and_say_so(client, fake_vcinject):
    r = post(client, rom=b"NES\x1a" + bytes(40000), name="x.nes")
    assert r.status_code == 400 and "needs an emulator template" in r.text and "Templates page" in r.text


def test_gba2cia_cannot_build_nes(client, fake_tool, fake_vcinject):
    r = post(client, rom=b"NES\x1a" + bytes(40000), name="x.nes", engine="gba2cia")
    assert r.status_code == 400 and "only builds GBA" in r.text


def test_patch_with_vcinject_is_refused_but_auto_falls_back(client, fake_tool, fake_vcinject):
    (fake_vcinject / "look").write_text("x")
    files = {"patch": ("p.ips", b"PATCH", "application/octet-stream")}
    assert post(client, engine="vcinject", extra_files=files).status_code == 400
    r = post(client, extra_files=files)  # auto: a patch means gba2cia
    assert r.status_code == 200 and r.content.startswith(b"CIA:") and b"--patch" in r.content


def test_game_boy_uses_vcinject_once_an_emulator_template_exists(
    client, fake_tool, fake_goomba, fake_vcinject
):
    r = post(client, rom=synthetic_gb(), name="g.gb")
    assert r.content.startswith(b"CIA:") and b"--save sram" in r.content  # no template: Goomba path
    (fake_vcinject / "gbc").write_text("x")  # a Game Boy / Color emulator template is now installed
    r = post(client, rom=synthetic_gb(), name="g.gb")
    assert r.content.startswith(b"VCCIA ")


def test_field_validation(client, fake_vcinject):
    assert "four digits" in post(client, released="20x4").text
    assert "16 hex" in post(client, title_id="zz").text
    assert "product code" in post(client, product_code="bad code!").text
    assert "Unknown engine" in post(client, engine="nope").text


def test_templates_page_lists_consoles(client, fake_vcinject):
    page = client.get("/templates")
    assert page.status_code == 200 and "Super Nintendo" in page.text and "not added" in page.text


def test_adding_a_banner_look_and_a_forwarder(client, fake_vcinject):
    files = [("files", ("pokemon.cia", b"x" * 100, "application/octet-stream"))]
    r = client.post("/templates", data={"kind": "banner", "system": "gba"}, files=files)
    assert r.status_code == 200 and "Banner look installed" in r.text
    assert "--banner-system gba" in (fake_vcinject / "look").read_text()
    r = client.post("/templates", data={"kind": "forwarder"}, files=files)
    assert r.status_code == 200 and (fake_vcinject / "snes").exists()
    assert "ready" in client.get("/templates").text


def test_templates_reject_wrong_files(client, fake_vcinject):
    bad = [("files", ("notes.txt", b"x", "text/plain"))]
    r = client.post("/templates", data={"kind": "banner"}, files=bad)
    assert r.status_code == 400 and "must be .cia" in r.text
    assert client.post("/templates", data={"kind": "nope"}, files=bad).status_code == 400


def test_derive_looks(client, fake_vcinject):
    r = client.post("/templates", data={"kind": "derive"})
    assert r.status_code == 200 and "Derived" in r.text


def test_real_vcinject_builds_a_gba_cia(client, real_vcinject):
    r = post(client, engine="vcinject", title="Real", released="2004")
    if r.status_code != 200 and "template" in r.text:
        import pytest

        pytest.skip("the GBA template could not be downloaded")
    assert r.status_code == 200 and len(r.content) > 100_000
