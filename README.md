# 3DS Retro Injector

A self-hosted web page that turns a retro ROM (Game Boy Advance, Game Boy, Game Boy Color, NES, SNES, Mega Drive,
and through RetroArch Game Gear, Master System, PC Engine, Neo Geo Pocket, WonderSwan, Atari Lynx and more)
into an installable Nintendo 3DS title (`.cia`),
for a home server or NAS. Upload a ROM, get a `.cia`, install it with FBI on a console running Luma3DS.

The conversion is done by [gba2cia](https://github.com/lxwiq/gba-to-3ds-cia); 3DS Retro Injector adds the web page,
input checks and a hardened container. See [NOTICE.md](NOTICE.md).

**Status: early.** GBA, GB and GBC all build end to end in CI. None of it has been tried on a console yet,
so treat installs and saves as unconfirmed until someone checks.

## First-time setup

The first time you open the Build page, it sends you once to **Setup** (`/setup`, also in the top bar), a
checklist worked out live each time it opens, each step marked done, needed or optional:

1. **Storage:** can the data folder (`/data`) and the output folder be written, and how many library projects
   there are. If not, it shows the volume line the OMV compose file needs.
2. **GBA base template:** a *Download it now* button for vcinject's one-time GBA base (otherwise it downloads
   on the first Virtual Console GBA build).
3. **Templates from your own dumps:** banner looks, Nintendo's own emulators, emulator injects and banner
   models, with a link to the Templates page.
4. **Picture lookup:** whether RetroManager and online art are set, with a *Test RetroManager* button.
5. **Install from the 3DS (FBI):** the address FBI's QR codes hold (`RETRO_PUBLIC_URL`, else the browser's),
   a warning for addresses a 3DS can't reach (`localhost`, `.local` names), and a test QR code: scan it with
   the 3DS Camera and the 3DS browser opens a page here, which the checklist then shows as done.
6. **Build your first title.**

*Skip for now* or *Finish* is remembered in `/data/setup.json` (and a cookie, so a read-only data folder
doesn't send you back every time). Setup never blocks building, and settings in the Environment box are still
changed in OMV (Services › Compose) and need the container brought up again.

## Two engines

- **gba2cia** builds GBA games, and Game Boy / Color games through Goomba Color. It needs nothing from you and
  supports ROM-hack patches.
- **vcinject** gives the Virtual Console look (the rotating 3D console, the "Virtual Console" plate with the
  title and "Released" year in your language) and builds NES, SNES, Mega Drive, the
  [RetroArch consoles](#retroarch-consoles) and, with Nintendo's own emulator, Game Boy / Color and
  [NES](#nes-on-nintendos-own-emulator). GBA works at once;
  everything else needs templates from files you already own.

Open the **Templates** page and add them once: a banner look (`.cia`, `.cxi` or `banner.bin` from an
inject made with New Super Ultimate Injector, or an official Virtual Console title) per console, and for the other
consoles an emulator inject (New Super Ultimate Injector ones work). They are kept in the `/data` volume. With **Engine: Automatic**, a build uses vcinject
as soon as its template for that console exists, and gba2cia otherwise.

## How each system works

- **GBA:** the ROM is packaged as a Virtual Console title and runs on the GBA hardware inside the 3DS.
- **GB and GBC:** the 3DS has no Game Boy hardware, so the game is appended to
  [Goomba Color](https://github.com/lesserkuma/goombacolor), a Game Boy emulator that is itself a GBA ROM,
  and that is packaged like any GBA game. Goomba is fetched once on first use (pinned commit, SHA-256
  checked) and not stored in this repository or image. It has no published licence file, which is why.
  Offline, or to use your own copy, mount `goomba.gba` and set `RETRO_GOOMBA_PATH`. Saves use the console's
  32 KB SRAM; the game's own menu (L+R) handles save states.

## NES on Nintendo's own emulator

If you own an official NES Virtual Console title, its emulator can run any NES game you build. Dump the
title with GodMode9 (Title manager, *Build CIA (standard)*), then on the **Templates** page choose
*Nintendo's own emulator* and add the `.cia`. The app keeps the emulator, its settings and menus, and
replaces the game with yours; Game Boy VC titles added the same way still go to the Game Boy emulator.
If you add several NES titles, the last one added is used.

- Your `.nes` file (iNES or NES 2.0) is converted to Nintendo's TNES format. The emulator runs these
  mappers: NROM, MMC1, UxROM, CNROM, MMC3, MMC5, AxROM, MMC2, MMC4 and Jaleco JF-13. Games on other
  mappers, and four-screen games, are refused with a message; build those with an emulator inject.
- **NES emulator** on the build form: *Automatic* uses Nintendo's emulator when it is set up, else the
  emulator inject; or choose either.
- The donor title's per-game fixes are not carried over: the new game gets an empty patch file.
- Experimental, not yet tried on a console. vcinject found that Nintendo's Game Boy emulator can stop
  with "the SD card was removed" when installed with FBI, because it expects save data the eShop
  creates; the NES emulator is the same family and may do the same. If it does, use the emulator inject.

### Pictures from RetroManager, or by checksum

Choose a ROM and the build page looks its pictures up and shows them under **Pictures**: click
**Banner** or **Icon** on one to use it (a file chosen under *Long title, icon and banner pictures*
still wins).

1. **RetroManager** first, when `RETRO_RETROMANAGER_URL` is set: its API's list of the console's games,
   matched by ROM file name, then by title, with the pictures RetroManager already has (title screen,
   box art, screenshot, cartridge, logo, fan art). With RetroManager's login on, set
   `RETRO_RETROMANAGER_PROFILE` (and `RETRO_RETROMANAGER_PIN` for an admin profile).
2. **By checksum** otherwise: the browser works out the ROM's CRC32 (the ROM isn't uploaded for this),
   which is matched in libretro's No-Intro list for the console; the pictures come from libretro's
   thumbnails by that release name. Only the name leaves the server. `RETRO_ONLINE_ART=0` turns this
   off.

Under the pictures, *Icon picture* chooses **Fill the square** (the picture is cropped to a square,
as before) or **Whole picture** (all of it, over a blurred copy of itself: better for tall box art),
and *Icon frame* turns vcinject's Virtual Console frame around the icon off.

Choosing a ROM fills in the title from its file name. When the game matches by checksum, the title,
long title, publisher and release year come from the database instead. Fields you type in are never
overwritten.

*Banner picture* fills the banner's screen, cropped from the middle (the two sliders move the crop), or
shows the **whole picture** with black bars. *Plate text* (under the pictures) replaces the title and
"Released <year>" on the plate of 3D Virtual Console banners, in every language. The plate can show
the **game's logo** instead of the title (with the second line under it), or the logo alone with no
plate: pick a logo with a picture's *Logo* button or choose a file. The 3DS draws the plate in grey,
so the logo is grey too, with a dark outline so pale logos still show.

A match by file name or checksum picks the title screen for the banner and the box art for the icon
for you; a match by title only offers them. Pictures pass through this server, so RetroManager's
address and sign-in never reach the browser.

## Version and Activity Log

Under **Advanced**, *Version* sets the title's version (major.minor.micro, up to 63.63.15) that FBI
and the HOME Menu show; a higher version lets FBI install a rebuild over the old one. *Hide from the
Activity Log* stops the 3DS recording play time for the game.

## Library

Tick **Save in the library** (on by default) when you build, and the game is kept as a project in
`<RETRO_DATA_DIR>/library`: its settings, the ROM and any files you chose. **Library** (top bar) lists
them; **Open** fills the build form again so you can change something and rebuild without choosing the
ROM again, and a new file replaces the stored one. Projects stay on the server's own data folder.

## Builds page

**Builds** (top bar) lists every .cia the server keeps, newest first: the output folder when
`RETRO_OUTPUT_DIR` is set, otherwise the last 10 builds. Each one has a Download link, an FBI QR code
for Remote Install, and Delete.

## Emulator settings

Under *Nintendo's Game Boy and NES emulators* on the build form, for games built on Nintendo's own
emulator (Game Boy, Game Boy Color or NES); each defaults to what the title came with:

- **Game Boy palette** for original Game Boy games: a few familiar looks, or four colours of your own,
  lightest first. It is written to both of the emulator's Game Boy palettes (green and grey), so it shows
  whichever it uses.
- **Ghosting:** blend each frame with the last (light or strong), or off.
- **Darkening:** off for full brightness, or Nintendo's level.
- **NES edge crop:** pixels hidden at the top, bottom, left and right, to cover edge garbage some games show.

These are values in the emulator's `config.ini` inside the title; only those lines change.

Game Gear on 3DS Virtual Console uses a different emulator (by M2) with encrypted files; that one is not
supported yet, so Game Gear builds use RetroArch.

## RetroArch consoles

These consoles are built as RetroArch forwarders: a copy of the RetroArch emulator inject you give as a
template, with your game put inside it, a new title ID, its own save folder and its own icon and banner.
The game goes inside the `.cia` (`romfs:/rom.<ext>`), so FBI installs everything in one go and nothing has
to be copied to the SD card by hand. RetroArch on the 3DS carries one emulator core per build, so each
console needs its own template: an emulator inject you already have for that console, such as one made
with New Super Ultimate Injector. Nothing from RetroArch, Nintendo or any game is in this repository or
image.

On the **Templates** page choose *An emulator inject*, pick the console, and add the inject (`.cia` or
`.cxi`, decrypted). Adding it checks the emulator for the expected core's name and warns if it isn't
there, and for consoles that need a BIOS it names the folder the template's RetroArch settings use.

| Console | ROM | Core your template should run | You also need on the SD card |
|---|---|---|---|
| Game Gear | `.gg` | Genesis Plus GX or Gearsystem | |
| Master System / Mark III | `.sms` | Genesis Plus GX, Gearsystem or PicoDrive | |
| SG-1000 | `.sg` | Genesis Plus GX or Gearsystem | |
| Sega 32X | `.32x` | PicoDrive | |
| PC Engine / TurboGrafx-16 (HuCards) | `.pce` | Beetle PCE Fast | |
| PC Engine SuperGrafx | `.sgx` | Beetle SuperGrafx | |
| Neo Geo Pocket / Color | `.ngp` `.ngc` | Beetle NeoPop or RACE (one template for both) | |
| WonderSwan / Color | `.ws` `.wsc` | Beetle WonderSwan (one template for both) | |
| Atari Lynx | `.lnx` | Handy | `lynxboot.img` |
| Atari 2600 | `.a26` | Stella 2014 | |
| Atari 5200 | `.a52` | a5200 | `5200.rom` |
| Atari 7800 | `.a78` | ProSystem | optional `7800 BIOS (U).rom` |
| ColecoVision | `.col` | Gearcoleco or blueMSX | `colecovision.rom` |
| Virtual Boy | `.vb` `.vboy` | Beetle VB | |
| Pokémon mini | `.min` | PokeMini | optional `bios.min` |
| Famicom Disk System | `.fds` | FCEUmm or Nestopia | `disksys.rom` |
| Vectrex | `.vec` | vecx | |
| Intellivision | `.int` | FreeIntv | `exec.bin` and `grom.bin` |
| Watara Supervision | `.sv` | Potator | |

BIOS files go in RetroArch's system folder on the SD card (the folder the template's settings name, usually
`sdmc:/retroarch/system`). Every RetroArch forwarder also plays sound through the 3DS sound firmware
(`sdmc:/3ds/dspfirm.cdc`, dumped once with DSP1). Saves go to `sdmc:/nsui_formwarders_data/<game>/`, the
folder New Super Ultimate Injector forwarders use. CD-based games (PC Engine CD and others) are not
supported: they need a disc image and BIOS that don't fit this way of building.

If your Mega Drive template runs Genesis Plus GX, you can try adding the same file for Game Gear, Master
System and SG-1000. **Not yet tried on a console:** the builds are checked in CI with a made-up template
(they install the file layout, not a working emulator), so whether each game starts, saves and finds its
BIOS is for you to confirm.


### Emulator inject options

Under *Emulator injects* on the build form, for games built on an emulator inject (RetroArch, or
snes9x_3ds for SNES). Each defaults to what the template came with, and anything a template doesn't
have is skipped with a line in the build log:

- **Button layout:** standard (each button on the 3DS button of the same name), swapped (A/B and X/Y
  trade places), or custom, such as `A=B, B=A, L2=none` (console button = 3DS button).
- **Emulator settings:** `name = value` lines for `retroarch.cfg`, or for snes9x_3ds's settings files.
- **RetroArch core options:** `name = value` lines for the core, such as `mgba_skip_bios = ON`.
- **Border** (snes9x_3ds): a picture shown around the game on the top screen, fitted to 400×240.
- **Bottom-screen picture** (RetroArch injects that show one): fitted to 320×240.

Box art and the game's name are looked up online when *Download box art from the internet* is ticked
(vcinject engine): libretro's thumbnail database by checksum, serial or name, with RetroGamesNexus as a
fallback for hacks.

## Banner fix

Some injectors, New Super Ultimate Injector v28 among them, put the same "Virtual Console" plate in every
language slot of the 3D banner, tagged US English, so consoles set to any other language show no plate.
Every title built here is checked and fixed. To fix titles you made elsewhere, open **Fix a banner**,
upload the `.cia` (decrypted) and install the file you get back over the old one. Only the banner changes.
This is unconfirmed on a console so far: check the plate with the console set to a non-US language.
`RETRO_MAX_CIA_MB` (default 256) limits the upload size.

## Banner look: colours and sound

These work with either engine, on the finished banner.

- **3D banner colours** (under *Optional*): a console / frame colour and a cartridge colour. They recolour
  the 3D shell of the banner template you installed: the Game Boy Advance console and the cartridge in it
  (3D GBA banners), the cartridge of Game Boy / Color banners, the frame of the other Virtual Console
  banners and the ring round the game picture. The colour is blended over the template's own shading, so
  edges and pressed-in logos stay. The plain banner gba2cia makes has no 3D shell, so colours do nothing
  there; the build log says when a colour had nothing to apply to.
- **Banner sound:** `.wav` (and `.mp3`, `.ogg`, `.flac` in the Docker image, through sox) with a start time.
  The HOME Menu plays 3 seconds, so 3 seconds from the start time are kept, in stereo at up to 48 kHz,
  faded out at the end.

Not yet checked on a console: look at the banner and listen to it on the HOME Menu after installing.

## Run it

    cp .env.example .env      # set RETRO_BIND_ADDRESS to the server's home-network address
    docker compose up -d --build

Then open `http://<server>:8080`. The first build compiles gba2cia (a few minutes). Nothing is stored:
ROMs are handled in memory and a temporary folder.

## GBA screen and lid close

Under *GBA screen and lid close*, for GBA games (and Game Boy games built with Goomba Color), whichever
engine built them. These are settings the 3DS's own GBA mode reads, written after the build:

- **Colour:** vivid (what the game outputs), GBA SP screen (gamma corrected to look like the brighter GBA
  SP), or original Virtual Console (darker, like Nintendo's titles), with a brightness percentage.
- **Ghosting:** off, light or Nintendo's level. It blends flicker effects (many GBA games flicker sprites
  to fake transparency) into see-through ones, at the cost of a slight blur on fast movement.
- **When the lid closes, press:** the 3DS presses these buttons for the game when you close the lid.
  With L+R+Select, games that sleep on that combination (some have it built in; sleep patches add it) go
  to sleep with the lid. Games without a sleep function just see the buttons pressed briefly.

Each option has "As built", which leaves the engine's own setting. Not yet checked on a console.

### Sleep and reset patch

Off by default. When ticked, GBA ROMs get a small routine added before either engine builds them:

- **Sleep** (default L+R+Select): the screen and sound go off and the game stops (the GBA's own
  low-power Stop) until you hold the **wake** buttons (default Select+Start).
- **Restart** (default L+R+Select+Start; leave it empty for none): the game restarts from the start, as
  if switched on again. Saves are not touched.
- With the lid option on "As built", closing the lid presses the sleep buttons, so the game sleeps when you
  close the 3DS.

The routine runs on every interrupt the game uses (a game that turns interrupts off entirely can't sleep).
It goes in the free space at the end of the ROM and hooks in by moving where the game keeps its interrupt
handler address; games where that can't be done safely are built unpatched and the build log says so.
It can't be combined with a ROM-hack patch file yet (that patch would be applied after it). The code is this
project's own, written from GBATEK: `asm/gba_sleep.s`, rebuilt into `nsui/gba_sleep_code.py` with
`python scripts/build_gba_sleep.py` (needs `arm-none-eabi-as`). Not yet checked on a console or in a
full emulator: the routine is tested on a CPU emulator with a stand-in BIOS, and on made-up ROMs.

## After a build

The browser shows a page with a **Download .cia** button and a QR code for FBI: on the 3DS, open FBI,
choose **Remote Install**, then **Scan QR Code**, and it downloads and installs the title from this server
over your network. The code holds the address you opened the app with; if the 3DS can't use it (a name it
can't look up, or a reverse proxy), set `RETRO_PUBLIC_URL` to the server's address as the 3DS should
reach it, such as `http://192.0.2.20:8080`. Scripts posting to `/build` without asking for HTML still
get the `.cia` straight back.

## Saving builds to a folder

Set `RETRO_OUTPUT_DIR` (the OMV compose file sets it to `/output`) and every build is also written there as
`<game>.cia`; rebuilding the same game replaces its file. The container's user needs write access, so the
OMV file runs it as `PUID`/`PGID`. Without it, the last 10 builds are kept in the `/data` volume for the
Download button and the QR code.

`deploy/omv/` has a compose file and environment template for the openmediavault Compose plugin.

## Options

Virtual Console mode (the GBA hardware inside the 3DS) or dual-screen mode, save type, clock, an optional
IPS/UPS/BPS patch for ROM hacks, an optional icon and banner, and the banner look (colours and sound).

No ROMs are included. Use dumps of games you own. Not affiliated with Nintendo.

## Develop

    pip install -r requirements-dev.txt
    ruff check . && pytest -q

`tests/test_gba_sleep_emu.py` runs the sleep routine on the Unicorn CPU emulator; it is skipped unless
`pip install unicorn` has been run.

Outside Docker, `python -m nsui` starts the app (gba2cia, vcinject and its tools must be installed, or
named by `RETRO_GBA2CIA` / `RETRO_VCINJECT`). Its files go to `RETRO_DATA_DIR`, by default
`~/.local/share/3ds-retro-injector` (`%LOCALAPPDATA%\3DS Retro Injector` on Windows); the image uses
`/data`. Opened as `localhost`, the FBI install QR code uses this computer's network address, so the 3DS
can reach it.

## Pull the prebuilt image

GitHub builds the image (linux/amd64 and linux/arm64, so a Raspberry Pi 4 on a 64-bit OS works; 32-bit Pi OS does not) and publishes it to `ghcr.io/deltagemini/3ds-retro-injector` on every push to
`main`, every `v*` tag and weekly. To use it instead of building on the server, replace `build: .` in
`docker-compose.yml` with `image: ghcr.io/deltagemini/3ds-retro-injector:latest`, then `docker compose pull && docker compose up -d`.

## Renamed from NSUI

This project used to be called NSUI. The image moved to `ghcr.io/deltagemini/3ds-retro-injector` (the old
`ghcr.io/deltagemini/nsui` gets no new builds) and settings are now `RETRO_...`. The old `NSUI_...` names still
work, and the data folder and volume keep their old names, so templates you already added stay. Compose files
now name the service `retro-injector`: stop the old `nsui` container once (`docker rm -f nsui`) before starting the
new one.
