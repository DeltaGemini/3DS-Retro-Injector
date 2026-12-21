# NSUI

A self-hosted web page that turns a Game Boy Advance ROM into an installable Nintendo 3DS title (`.cia`),
for a home server or NAS. Upload a ROM, get a `.cia`, install it with FBI on a console running Luma3DS.

The conversion is done by [gba2cia](https://github.com/lxwiq/gba-to-3ds-cia); NSUI adds the web page,
input checks and a hardened container. See [NOTICE.md](NOTICE.md).

**Status: early.** GBA only. It has not yet been tried on a console. GB/GBC is planned.

## Run it

    cp .env.example .env      # set NSUI_BIND_ADDRESS to the server's home-network address
    docker compose up -d --build

Then open `http://<server>:8080`. The first build compiles gba2cia (a few minutes). Nothing is stored:
ROMs are handled in memory and a temporary folder.

## Options

Virtual Console mode (the GBA hardware inside the 3DS) or dual-screen mode, save type, clock, an optional
IPS/UPS/BPS patch for ROM hacks, and an optional icon and banner.

No ROMs are included. Use dumps of games you own. Not affiliated with Nintendo.

## Develop

    pip install -r requirements-dev.txt
    ruff check . && pytest -q

## Pull the prebuilt image

GitHub builds the image (linux/amd64) and publishes it to `ghcr.io/deltagemini/nsui` on every push to
`main`, every `v*` tag and weekly. To use it instead of building on the server, replace `build: .` in
`docker-compose.yml` with `image: ghcr.io/deltagemini/nsui:latest`, then `docker compose pull && docker compose up -d`.
