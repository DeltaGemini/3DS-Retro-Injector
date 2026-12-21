# NSUI: notes for Claude

Self-hosted web page that turns a GBA ROM into an installable 3DS .cia. FastAPI + Jinja, no database, no JS.
It wraps the `gba2cia` CLI (lxwiq/gba-to-3ds-cia, MIT), built from a pinned commit in the Dockerfile.
The repo is PUBLIC. Never commit ROMs, .cia files, names, emails, hostnames or IPs. CI enforces this
(scripts/check_personal_data.py). Test ROMs are made up in tests/conftest.py (headers only).

## Map
- nsui/web.py: routes (/, /build, /healthz) and CSP. templates/index.html, static/style.css (no inline styles).
- nsui/runner.py: validates input, runs gba2cia with an argument list in a temp dir. All user-facing build errors are BuildError.
- nsui/config.py: env settings. NSUI_GBA2CIA overrides the tool path.
- Dockerfile: stage 1 builds gba2cia at GBA2CIA_REF; bump that SHA to update, then run the tests.

## Check your work
    pip install -r requirements-dev.txt
    ruff check . && ruff format --check .
    pytest -q                 # test_real_tool_* skips unless gba2cia is on PATH
    python scripts/check_personal_data.py
Building gba2cia locally: cargo build --release -p gba2cia in a checkout of the upstream repo (~40 s).

## Limits to remember
- Nobody here can test on a real 3DS. Say which results are unverified; the owner confirms installs and saves.
- GB/GBC is not done: upstream is GBA only. Prior art: petter1/vcinject (RetroArch forwarder, MIT).

## Releases
- Bump version in pyproject.toml AND nsui/__init__.py, merge, then tag vX.Y.Z on main.
- Cloud sessions can't create tags/releases. Give the owner the tag name. No release-notes files; the PR is the record.
