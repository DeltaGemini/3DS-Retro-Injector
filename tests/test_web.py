from conftest import synthetic_rom


def post(client, rom=None, name="game.gba", **data):
    files = {"rom": (name, rom if rom is not None else synthetic_rom(), "application/octet-stream")}
    return client.post("/build", files=files, data=data)


def test_health_and_index(client):
    assert client.get("/healthz").json()["status"] == "ok"
    page = client.get("/")
    assert page.status_code == 200 and "Build .cia" in page.text
    assert "default-src 'self'" in page.headers["content-security-policy"]


def test_build_returns_a_cia_named_after_the_rom(client, fake_tool):
    r = post(client, name="My Game (USA).gba", title="Hello", save="sram")
    assert r.status_code == 200
    assert r.headers["content-disposition"] == 'attachment; filename="My Game (USA).cia"'
    assert b"--title Hello" in r.content and b"--save sram" in r.content


def test_filename_cannot_escape(client, fake_tool):
    r = post(client, name="../../etc/passwd.gba")
    assert r.status_code == 200
    assert r.headers["content-disposition"] == 'attachment; filename="passwd.cia"'


def test_wrong_extension_is_refused(client, fake_tool):
    assert "must be one of" in post(client, name="game.zip").text


def test_unknown_option_is_refused(client, fake_tool):
    r = post(client, mode="rm -rf")
    assert r.status_code == 400 and "Unknown mode" in r.text


def test_long_title_is_refused(client, fake_tool):
    assert post(client, title="x" * 41).status_code == 400


def test_tool_failure_is_shown_not_leaked(client, fake_tool):
    rom = bytearray(synthetic_rom())
    rom[0xA0:0xA4] = b"FAIL"
    r = post(client, rom=bytes(rom))
    assert r.status_code == 400 and "bad ROM" in r.text and "/tmp" not in r.text


def test_missing_tool_is_reported(client, monkeypatch):
    import dataclasses

    from nsui import runner

    monkeypatch.setattr(runner, "settings", dataclasses.replace(runner.settings, gba2cia="/nonexistent"))
    assert "not installed" in post(client).text


def test_real_tool_builds_a_cia(client, real_tool):
    r = post(client, title="Test")
    assert r.status_code == 200 and len(r.content) > 100_000
