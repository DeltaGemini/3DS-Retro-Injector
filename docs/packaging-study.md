# Packaging study: running 3DS Retro Injector natively on Windows and on Arch Linux (AUR)

Status: study only. Nothing here is built or tested yet. Facts about the code are from `main` at
a6cc7b4. Facts about upstream projects are from the commits the `Dockerfile` pins
(gba2cia `189f347`, vcinject fork `80f9f9c`). Facts about Arch and the AUR were checked on 2026-12-23.

## Summary

- **The good news.** Every tool the app drives already builds for Windows. gba2cia is pure Rust (it
  has no C code and runs no outside tools). vcinject's own `scripts/build-tools.sh` already builds
  `makerom.exe` and `bannertool.exe` under MSYS2. vcinject also ships a PyInstaller + Inno Setup
  pipeline of its own (`packaging/build_app.py`, `packaging/vcinject.iss`), and it already finds its
  data folder, tools and font on Windows. On Arch, every Python dependency except `segno` is in
  `extra`, and `segno` is in the AUR.
- **The work is mostly in this app.** The defaults assume a container: data in `/data`, wording that
  says "container", and three places that break on Windows. Those three are symlinks in
  `vc._with_look`, `sys.executable -m nsui.vcinject_ext` inside a frozen exe, and `text=True`
  subprocess output read in the Windows code page. Each one is a small, contained change.
- **Recommendation.**
  1. Make the shared code changes first (about 1.5 days). Docker users see no difference.
  2. **AUR next** (about 2 to 3 days). Ship one `3ds-retro-injector` package that builds the pinned
     tools into a private folder, with a system service (`DynamicUser`, `StateDirectory`) and a user
     service. Add a `-git` package later only if someone asks for one.
  3. **Windows last** (about 5 to 8 days, plus waiting for a signing certificate). Use a PyInstaller
     one-folder build with a small tray launcher, an Inno Setup installer, a portable zip, and a Scoop
     manifest. Hold off on winget until the builds are signed. Don't use MSIX.
- **Total: about 9 to 13 working days**, plus test time on a real Windows PC and a real Arch install.
  Only the owner can do those tests.

## 1. Runtime dependency inventory

### Python packages (requirements.txt and vcinject)

| Dependency | Pinned | Used for | Licence | Windows | Arch |
|---|---|---|---|---|---|
| CPython | 3.13 in the image, `>=3.12` in pyproject | everything | PSF-2.0 | yes | `python` (core) |
| fastapi | ==0.168.4 | web app | MIT | yes | `extra/python-fastapi` 0.168.3 |
| uvicorn | ==0.58.0 | server | BSD-3-Clause | yes | `extra/uvicorn` 0.54.0 |
| python-multipart | ==0.0.37 | form uploads | Apache-2.0 | yes | `extra/python-python-multipart` 0.0.37 (the package named `python-multipart` in `extra` is a different project, 2.0.2) |
| jinja2 | ==3.1.6 | templates | BSD-3-Clause | yes | `extra/python-jinja` 3.1.6 |
| segno | ==1.6.6 | FBI QR codes (also a vcinject dependency) | BSD-3-Clause | yes | **AUR** `python-segno` 1.6.6 |
| Pillow | `>=9.0`, through vcinject (the app doesn't import it) | vcinject images | MIT-CMU | yes | `extra/python-pillow` |
| vcinject (fork) | git commit `80f9f9c` | VC engine, NES/SNES/MD and the RetroArch consoles; also imported directly by `artwork.py`, `nesvc.py` and `vcinject_ext.py` | MIT | yes (its own classifiers and code handle `os.name == "nt"`) | not packaged |

Arch versions lag the exact pins (fastapi .3 against .4, uvicorn 0.54 against 0.58). The AUR package
must use the system packages, so it can't honour `==` pins. Its `check()` step should run the test
suite against the versions Arch has (see §3).

### Native tools

| Tool | Where the app gets it | How it is called | Licence | Windows | Arch / AUR |
|---|---|---|---|---|---|
| **gba2cia** (lxwiq/gba-to-3ds-cia) | built from commit `189f347` (Dockerfile stage 1) | `runner.py` runs `[settings.gba2cia, "build", ...]` with an argument list, no shell, a timeout, `text=True` | MIT. It embeds vcoven template bytes (MIT), an mGBA-built player (MPL-2.0) and bannertool template bytes (MIT) | Builds. A pure Rust workspace (`sha2`, `crc32fast`, `image`, `clap`, `thiserror`), and its README promises a binary for Windows. Upstream publishes **no GitHub releases**, so it has to be built from source | not in repos or AUR |
| **makerom** (3DSGuy/Project_CTR) | vcinject's `build-tools.sh`, at rev `d52c2b0` (1 commit after `makerom-v0.19.0`) | by vcinject (`tools.run_tool`), found through `VCINJECT_BIN_DIR`, then `<data>/bin`, then `PATH` | MIT | Builds (MSYS2 or MinGW, linked statically). Upstream also ships `makerom-v0.19.0-win_x86_64.zip` | AUR: `projectctr-makerom` 0.19.0, `-bin` and `makerom-git` |
| **bannertool** (carstene1ns/3ds-bannertool) | `build-tools.sh`, rev `734d33b` (4 commits after 1.2.3), compiled straight from the sources with one `sed` fix | by vcinject | MIT | Builds (MSYS2). Upstream also ships `bannertool-1.2.3-windows.zip` | AUR has only `bannertool-git`, which tracks a **different fork** (Epicpkmn11) |
| **sox** + MP3 reader | Debian `sox libsox-fmt-base libsox-fmt-mp3` | `bcwav.py`, through `shutil.which("sox")`. Optional: without it only `.wav` banner sounds work, and the page says so (`web.py`'s `"sox"` flag) | GPL-2.0 (libsox LGPL-2.1; the MP3 support links libmad/LAME) | The last official Windows build is old (14.4.2, 32-bit, no MP3). Scoop and winget have packages, but with the same limits | `extra/sox` (MP3 through optional libmad/lame) |
| **DejaVu Sans Bold** | Debian `fonts-dejavu-core` | vcinject (`vcbanner.py`, `art.py`) tries a fixed list of font paths | Bitstream Vera licence (permissive) | Not needed. vcinject's list ends with `C:/Windows/Fonts/arialbd.ttf` | `extra/ttf-dejavu` gives `/usr/share/fonts/TTF/DejaVuSans-Bold.ttf`, which is in vcinject's list |
| ctrtool, 3dstool | not used | none (the Dockerfile copies only `makerom` and `bannertool`) | n/a | n/a | n/a |

### Things fetched at run time (never packaged)

- **Goomba Color** (`goomba.py`): downloaded from a pinned commit and checked against a SHA-256. It is
  cached in `tempfile.gettempdir()`. Its sources state **no licence**, so neither the installer nor
  the AUR package may include it. Keep downloading it at run time (or use `RETRO_GOOMBA_PATH`). The
  cache should move to the data folder: systemd's `PrivateTmp` and Windows temp cleaners would
  otherwise make it download again.
- **vcinject's GBA base template and logo files** (`template.py` `_DOWNLOADS`, checked by SHA-256): go
  to `VCINJECT_DATA_DIR`. They come from vcinject's own setup step, not from the package.
- libretro databases and thumbnails, RetroManager: these are network features and need no packaging.

### Settings that matter natively (`nsui/config.py`)

| Setting | Default today | Problem natively |
|---|---|---|
| `RETRO_DATA_DIR` | `/data` | No such folder on a desktop. Needs a per-platform default (see §5) |
| `VCINJECT_DATA_DIR` | `/data/vcinject` | Should follow the data folder unless it is set |
| `RETRO_HOST` | `0.0.0.0` | Correct for FBI Remote Install, which needs the 3DS to reach the PC over the LAN. On Windows it triggers a firewall prompt (see §2) |
| `RETRO_PORT` | `8080` | Often taken on desktops. Keep it, but the launcher should report a clear error when the port is busy |
| `RETRO_GBA2CIA` | `gba2cia` on PATH | The bundle should point it at its own copy |
| `RETRO_VCINJECT` | empty, which means `python -m nsui.vcinject_ext` | Breaks in a frozen exe (see §2.2) |

## 2. Windows

### 2.1 Approaches compared

| Approach | What it is | For | Against |
|---|---|---|---|
| **A. PyInstaller one-folder + Inno Setup** (recommended) | Freeze the app and its dependencies into `dist/3DS Retro Injector/`, put `gba2cia.exe`, `makerom.exe` and `bannertool.exe` in `bin/`, wrap it in an Inno Setup `setup.exe`, and publish a zip of the same folder | vcinject already does this exact thing with the same tools, so the pipeline is proven. No Python needed on the user's PC. Per-user install without admin rights (`PrivilegesRequiredOverridesAllowed=dialog`, as in vcinject's `.iss`). Fast start (one-folder, not one-file) | `sys.executable` is the frozen exe, which breaks `-m nsui.vcinject_ext` (fix in §2.2). PyInstaller's bootloader gets false antivirus hits now and then; signing helps (§2.5). Uvicorn and FastAPI need a few `--collect-submodules` / hidden-import flags |
| B. Embedded CPython ("embeddable zip") + wheels + launcher, or BeeWare Briefcase (which does the same and makes an MSI) | A real `python.exe` ships in the app folder | `sys.executable -m ...` works unchanged. No bootloader antivirus false positives | More to build ourselves (a launcher stub, `._pth` files, a pip install into the bundle). Briefcase expects a GUI app, so an MSI needs WiX. Larger |
| C. MSIX | Store-style package | Clean install and removal | Must be signed even for side-loading. AppData is virtualised (users won't find their data folder). Serving on the LAN needs manifest capabilities. Little gain for a local web server. **Not recommended** |
| D. pip / pipx install | `pipx install 3ds-retro-injector` and the user supplies the tools | Almost no work | The user has to build or download gba2cia, makerom and bannertool themselves. Developers only |
| E. Docker Desktop / WSL | the existing image | Already works today | Heavy, and not "native". Worth one line in the README as the zero-effort option |

**Launcher.** The frozen app should start a small **tray launcher**: a `pystray` icon (LGPL-3.0, used
unmodified as a library, which is fine; Pillow is already present). It runs uvicorn in a thread and
opens `http://127.0.0.1:<port>/` in the default browser on start. Menu: *Open*, *Open data folder*,
*Copy LAN address* (for the 3DS), *Start with Windows* (a Startup folder shortcut or an HKCU Run key),
*Quit*. Build it windowless (`--noconsole`) and log to `<data>\logs\server.log`. If the port is busy,
show a balloon message and try the next port. Allow only one running copy (a named mutex, or a
health check against the configured port before starting). Always-on headless use, like the NAS
setup, can stay a documented WinSW/NSSM recipe for now. It doesn't need to ship in v1.

**Distribution channels.**

- GitHub Releases: `3ds-retro-injector-<ver>-windows-setup.exe` plus a `-windows-portable.zip`.
- **Scoop**: a manifest in this repo (`deploy/scoop/3ds-retro-injector.json`, used as a bucket) that
  points at the portable zip, with `persist` for the data folder. Scoop files get no Mark-of-the-Web,
  so SmartScreen stays quiet even unsigned. A cheap win.
- **winget**: a PR to `microsoft/winget-pkgs` for every release (automated with
  `vedantmgoyal9/winget-releaser` or `wingetcreate`). Unsigned installers are accepted but still meet
  SmartScreen and Defender reputation checks. Do this after signing.

### 2.2 POSIX-only assumptions in the code

| Where | Problem on Windows | Change |
|---|---|---|
| `nsui/vc.py` `_with_look` | Builds a temporary data folder out of `symlink_to` links to swap one banner look. On Windows, symlinks need Developer Mode or admin rights, otherwise `OSError: [WinError 1314]`, so **every build with a non-default banner model fails** | Best: let `nsui.vcinject_ext` take the look as an option (for example `--look-file PATH`) and patch vcinject's look lookup in the wrapper, as it already does for forwarders. That removes the fake data folder on every platform. Smaller fix: fall back to hard links for files (`os.link`, which needs the same volume; the data and temp folders can differ, so copy when that fails) and plain folders for directories |
| `nsui/vc.py` `_command` | `[sys.executable, "-m", "nsui.vcinject_ext"]`. Frozen, `sys.executable` is `3DS Retro Injector.exe`, so `-m` starts a second web app | Have the frozen entry point dispatch on its first argument (`<exe> --vcinject-ext <args>` runs `nsui.vcinject_ext.main`), and give `_command()` a `getattr(sys, "frozen", False)` branch. (Running vcinject in-process would also work, but it would lose the timeout and crash isolation.) |
| `subprocess.run(..., text=True)` in `runner.py`, `vc.py`, `bcwav.py` | Decodes child output in the ANSI code page (cp1252). Non-ASCII titles in gba2cia or vcinject logs come out garbled, and a stray byte can raise `UnicodeDecodeError` | Pass `encoding="utf-8", errors="replace"`. Also set `PYTHONUTF8=1` in the launcher's environment so the vcinject child process writes UTF-8 |
| Same calls | A windowless parent starting a console exe flashes a console window for each build | `creationflags=subprocess.CREATE_NO_WINDOW` on `nt` (vcinject's `tools.NO_WINDOW` already does this for makerom and bannertool) |
| Timeouts (`subprocess.run(timeout=...)`) | On Windows only the direct child is killed. A makerom started by vcinject can outlive it and keep files in the temp folder open | Start children in a Job Object, or accept it and use `TemporaryDirectory(ignore_cleanup_errors=True)` so cleanup never turns into a 500 error |
| `os.replace` in `builds.py`, `library.py`, `models.py`, `runner.save_output` | Fails with `PermissionError` while another handle has the target open (for example a `FileResponse` still sending the previous build of the same game) | Retry briefly on `PermissionError` on `nt`, or put a counter in the build name |
| `config.py` defaults and `WRITABLE_HINT`, about 14 strings in `nsui/*.py` and templates mentioning "container", `/data`, PUID/PGID, compose | Wrong advice off Docker | Make the defaults per platform (§5) and word the hints for each install type (choose the text by a `RETRO_INSTALL_KIND` set by Dockerfile, AUR or launcher, or detect it) |
| `goomba.py` cache in `%TEMP%` | Works, but cleaners delete it | Move the cache to `<data>/cache` |
| Tests: `tests/conftest.py` writes `#!python` scripts with `chmod +x` as fake gba2cia and vcinject | Shebang scripts don't run on Windows, so the test suite can't run in a Windows CI job | Write `fake.py` and point the setting at `[sys.executable, fake.py]`. That means letting `settings.gba2cia` and `settings.vcinject` be argument lists (`shlex.split` on POSIX, plain lists in tests), or adding `.cmd` wrappers on `nt` |

Things checked that are already fine: uploaded file names have backslashes removed
(`library.py:61`). All paths are built with `pathlib`. There are no `fcntl`, `os.getuid` or signal
handlers. `tempfile` is used everywhere. vcinject finds `APPDATA`, `.exe` suffixes and the Arial
font itself.

### 2.3 Data folder

- Default: `%LOCALAPPDATA%\3DS Retro Injector\` (templates, library, builds, logs, cache), with
  `vcinject\` inside it as `VCINJECT_DATA_DIR`. Local, not Roaming: templates can reach hundreds of MB
  and shouldn't roam.
- Portable zip: if a `portable.txt` sits next to the exe, use `.\data\` instead.
- Leave it in place on uninstall. Inno Setup asks "also remove your templates and library?" with
  default **No**.
- `RETRO_OUTPUT_DIR` could default to `Documents\3DS Retro Injector` so built `.cia` files are easy to
  find. Optional.

### 2.4 Network and firewall

Listening on `0.0.0.0` brings up the Windows Defender Firewall "allow access" prompt on first start.
That is acceptable (pick Private networks). The installer could instead add the rule itself
(`netsh advfirewall firewall add rule ... profile=private program="{app}\3DS Retro Injector.exe"`),
but that needs admin rights, so make it an optional, unticked task. Offer a "Local only" setting
(`127.0.0.1`) in the tray for people who don't use FBI Remote Install. The QR code already uses the
browser's address or `RETRO_PUBLIC_URL`. On a desktop the browser opens `127.0.0.1`, so the QR code
would point at loopback. The launcher should set `RETRO_PUBLIC_URL` to the PC's LAN address, or the
results page should replace a loopback host with the LAN address.

### 2.5 Code signing and SmartScreen

- Unsigned `setup.exe` and `.exe` files show "Windows protected your PC" (SmartScreen) until enough
  people have downloaded them, and PyInstaller apps get occasional Defender false positives.
- Options, cheapest first:
  - **SignPath Foundation**: free signing for open-source projects, after an application and review.
    Signs in CI through their GitHub Action.
  - **Azure Trusted Signing** (Microsoft's managed signing, about US$10 a month): needs identity
    validation, and eligibility for individual developers depends on country.
  - An **OV certificate** on a hardware token or cloud HSM (around US$200 to 400 a year).
  - EV certificates no longer skip SmartScreen reputation, so they aren't worth the extra cost.
- Sign every exe inside the bundle (the app, gba2cia, makerom, bannertool) and the installer, with a
  timestamp. Until signing is set up, publish SHA-256 sums and point Windows users at Scoop.
- Signing needs the owner's identity and accounts. Allow calendar time for that; it doesn't block a
  first unsigned release.

### 2.6 Licences in the Windows bundle

All bundled tools are MIT. Add `licenses\` to the bundle: this app's `LICENSE`, `NOTICE.md`,
gba2cia's `LICENSE` and `NOTICE.md` (as the Docker image already does), makerom's and bannertool's
licences, vcinject's licence, and the licences of the Python packages (PyInstaller can gather these,
or use `pip-licenses`). Pillow's bundled libraries (libjpeg, zlib, ...) bring their own notices. Don't
bundle sox. Make it optional: "install sox with `scoop install sox` or `winget` for MP3/OGG banner
sounds". That keeps GPL code out of the bundle and avoids the missing MP3 support of Windows sox
builds.

## 3. Arch Linux (AUR)

### 3.1 Package layout

Recommended: **one stable package, `3ds-retro-injector`**, built from the release tag. It builds the
pinned tools from source and installs them into a **private** folder, `/usr/lib/3ds-retro-injector/bin`,
so they can't clash with `makerom-git`, `projectctr-makerom` or `bannertool-git`.

Why not depend on the existing AUR tool packages:

- `bannertool-git` follows another fork (Epicpkmn11), not carstene1ns at `734d33b`.
- `projectctr-makerom` is v0.19.0, one commit before the pin. Probably fine, but untested.
- gba2cia and vcinject have no packages at all.

The AUR guidelines discourage bundling software that is packaged elsewhere. Here the upstream
packages either don't exist or point at different revisions, and the app's tests check exact
revisions (vcinject internals). Tools in a private folder, with the reason stated in a PKGBUILD
comment, is the defensible choice. Possible step later: publish `gba2cia` as its own AUR package
(useful to others) and depend on it.

`3ds-retro-injector-git` (optional, later): the same PKGBUILD with `source=("git+https://github.com/DeltaGemini/3DS-Retro-Injector.git")`
and a `pkgver()` from `git describe`. The tool pins stay fixed. Only worth it if users ask.

How pinned commits fit AUR rules: a stable (non-VCS) package must have fixed, checksummed sources.
GitHub archive URLs for a commit (`.../archive/<sha>.tar.gz`) with `sha256sums` meet that and are
common practice. `git+...#commit=<sha>` is also allowed, but it is slower and its checksum is `SKIP`.
The PKGBUILD has to repeat the SHAs from the `Dockerfile` and `build-tools.sh`. A CI check (§4) should
fail when they drift apart.

### 3.2 PKGBUILD sketch

```bash
# Maintainer: DeltaGemini
pkgname=3ds-retro-injector
pkgver=0.3.0
pkgrel=1
_gba2cia=189f34752d83aaa386b621781d024e0e7b6df94d  # personal-data: allow (git commit)
_vcinject=80f9f9c20a0fefd13d5d2086e67f5f97b5e39dd0  # personal-data: allow (git commit)
_ctr=d52c2b0e788c2d085763d7c5dcc4b2edd9ffb7d8  # personal-data: allow (git commit)
_bannertool=734d33be79fd3f8c29c6296158f06ac7c5ca9dcb  # personal-data: allow (git commit)
pkgdesc="Self-hosted web app that turns your own retro ROMs into installable 3DS titles"
arch=(x86_64 aarch64)
url="https://github.com/DeltaGemini/3DS-Retro-Injector"
license=(MIT)
depends=(python python-fastapi uvicorn python-python-multipart python-jinja python-segno
         python-pillow ttf-dejavu gcc-libs glibc)
optdepends=('sox: MP3, OGG and FLAC banner sounds')
makedepends=(cargo python-build python-installer python-setuptools python-wheel git)
checkdepends=(python-pytest python-httpx)
backup=(etc/3ds-retro-injector.env)
install=$pkgname.install   # prints where the data folder is and how to enable the service
source=("$pkgname-$pkgver.tar.gz::$url/archive/v$pkgver.tar.gz"
        "gba2cia-$_gba2cia.tar.gz::https://github.com/lxwiq/gba-to-3ds-cia/archive/$_gba2cia.tar.gz"
        "vcinject-$_vcinject.tar.gz::https://github.com/DeltaGemini/vcinject/archive/$_vcinject.tar.gz"
        "ctr-$_ctr.tar.gz::https://github.com/3DSGuy/Project_CTR/archive/$_ctr.tar.gz"
        "bannertool-$_bannertool.tar.gz::https://github.com/carstene1ns/3ds-bannertool/archive/$_bannertool.tar.gz"
        3ds-retro-injector.service 3ds-retro-injector.user.service 3ds-retro-injector.env
        3ds-retro-injector.sysusers 3ds-retro-injector.tmpfiles)
sha256sums=(...)   # updpkgsums

prepare() {
  cd gba-to-3ds-cia-$_gba2cia
  export RUSTUP_TOOLCHAIN=stable
  cargo fetch --locked --target "$(rustc -vV | sed -n 's/host: //p')"
}

build() {
  ( cd gba-to-3ds-cia-$_gba2cia && cargo build --frozen --release -p gba2cia )
  # makerom and bannertool: the same steps as vcinject's scripts/build-tools.sh, without its git clones
  make -C Project_CTR-$_ctr/makerom deps && make -C Project_CTR-$_ctr/makerom
  ( cd 3ds-bannertool-$_bannertool
    sed -i 's/u8 pad\[padLength\] = {0};/u8 pad[4] = {0};/' source/3ds/lz11.cpp
    g++ $CXXFLAGS $LDFLAGS -std=c++17 -Isource -Isource/pc -DVERSION='"1.2.3+734d33b"' \
      -DSTBI_ONLY_PNG -DSTBI_NO_LINEAR -DSTBI_NO_STDIO -DSTB_VORBIS_NO_PUSHDATA_API \
      -DSTB_VORBIS_NO_STDIO -DDR_WAV_NO_STDIO source/*.cpp source/3ds/*.cpp source/pc/*.cpp -o bannertool )
  ( cd vcinject-$_vcinject && python -m build --wheel --no-isolation )
  ( cd 3DS-Retro-Injector-$pkgver && python -m build --wheel --no-isolation )
}

check() {
  cd 3DS-Retro-Injector-$pkgver
  # against Arch's fastapi/uvicorn versions, not the == pins
  PYTHONPATH="$srcdir/vcinject-$_vcinject/src" PATH="$srcdir/gba-to-3ds-cia-$_gba2cia/target/release:$PATH" \
    pytest -q -k 'not emu'
}

package() {
  local lib=/usr/lib/$pkgname
  # vcinject is a private dependency: install it into the app's own site folder, not system site-packages
  python -m installer --destdir="$pkgdir" --prefix=$lib vcinject-$_vcinject/dist/*.whl
  python -m installer --destdir="$pkgdir" 3DS-Retro-Injector-$pkgver/dist/*.whl
  install -Dm755 gba-to-3ds-cia-$_gba2cia/target/release/gba2cia "$pkgdir$lib/bin/gba2cia"
  install -Dm755 Project_CTR-$_ctr/makerom/bin/makerom "$pkgdir$lib/bin/makerom"
  install -Dm755 3ds-bannertool-$_bannertool/bannertool "$pkgdir$lib/bin/bannertool"
  install -Dm755 /dev/stdin "$pkgdir/usr/bin/3ds-retro-injector" <<EOF
#!/bin/sh
export PYTHONPATH="$lib/lib/python3.\$(python -c 'import sys;print(sys.version_info[1])')/site-packages\${PYTHONPATH:+:\$PYTHONPATH}"
export VCINJECT_BIN_DIR="$lib/bin" RETRO_GBA2CIA="\${RETRO_GBA2CIA:-$lib/bin/gba2cia}"
exec python -m nsui "\$@"
EOF
  install -Dm644 3ds-retro-injector.service "$pkgdir/usr/lib/systemd/system/3ds-retro-injector.service"
  install -Dm644 3ds-retro-injector.user.service "$pkgdir/usr/lib/systemd/user/3ds-retro-injector.service"
  install -Dm644 3ds-retro-injector.env "$pkgdir/etc/3ds-retro-injector.env"
  install -Dm644 3DS-Retro-Injector-$pkgver/LICENSE "$pkgdir/usr/share/licenses/$pkgname/LICENSE"
  install -Dm644 3DS-Retro-Injector-$pkgver/NOTICE.md "$pkgdir/usr/share/licenses/$pkgname/NOTICE.md"
  install -Dm644 gba-to-3ds-cia-$_gba2cia/LICENSE "$pkgdir/usr/share/licenses/$pkgname/gba2cia-LICENSE"
  install -Dm644 gba-to-3ds-cia-$_gba2cia/NOTICE.md "$pkgdir/usr/share/licenses/$pkgname/gba2cia-NOTICE.md"
  # ... vcinject, makerom, bannertool licences likewise
}
```

Notes:

- The `python3.X` path in the wrapper is fiddly. Two alternatives: (a) a `.pth`-free private folder
  through `pip install --target`-style layout (`$lib/site`); (b) installing vcinject into system
  site-packages as a separate split package `python-vcinject-retro` (it would conflict with any
  future `python-vcinject`). (a) is the cleanest. Settle it during implementation.
- Build `makerom` with the PKGBUILD's flags (`CFLAGS`/`LDFLAGS`), check it with `namcap`, and confirm
  `make deps` downloads nothing. Project_CTR keeps its libraries in its own tree, but this is
  **unverified**.
- `check()` needs the conftest change from §2.2 only on Windows, so on Arch it should run as it is.
  `test_gba_sleep_emu` needs Unicorn (`python-unicorn` in AUR); skip it.
- Arch Python updates (3.13 → 3.14) only need a `pkgrel` bump and rebuild, because the private site
  folder holds pure Python.

### 3.3 systemd units

System service (`/usr/lib/systemd/system/3ds-retro-injector.service`), for a home server or NAS-style
box:

```ini
[Unit]
Description=3DS Retro Injector
After=network-online.target
Wants=network-online.target

[Service]
DynamicUser=yes
StateDirectory=3ds-retro-injector
CacheDirectory=3ds-retro-injector
Environment=RETRO_DATA_DIR=/var/lib/3ds-retro-injector
Environment=VCINJECT_DATA_DIR=/var/lib/3ds-retro-injector/vcinject
EnvironmentFile=-/etc/3ds-retro-injector.env
ExecStart=/usr/bin/3ds-retro-injector
Restart=on-failure
# hardening (the app needs network, its state folder and /tmp only)
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
PrivateDevices=yes
NoNewPrivileges=yes
RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX
LockPersonality=yes
MemoryDenyWriteExecute=no   # uvicorn/cffi may need it off; test before turning on
SystemCallFilter=@system-service

[Install]
WantedBy=multi-user.target
```

- `DynamicUser` plus `StateDirectory` makes `/var/lib/3ds-retro-injector`, owned by a dynamic user,
  with no `sysusers.d` file needed. If users want `RETRO_OUTPUT_DIR` on a share they own, switch to a
  fixed `3ds-retro-injector` user (sysusers plus tmpfiles) and document `ReadWritePaths=`. The
  sources list above keeps both files for that reason; drop the unused one.
- `/etc/3ds-retro-injector.env` (in `backup=`) holds commented `RETRO_PORT`, `RETRO_PUBLIC_URL`,
  `RETRO_OUTPUT_DIR`, `RETRO_ONLINE_ART`, and the RetroManager settings. It must not contain real
  addresses.
- User service (`/usr/lib/systemd/user/`), for a desktop: the same unit without `DynamicUser` or the
  hardening that only works system-wide. It uses `StateDirectory=3ds-retro-injector` (which becomes
  `~/.local/state/3ds-retro-injector`). An XDG data folder is better
  (`RETRO_DATA_DIR=%h/.local/share/3ds-retro-injector`), so it matches what the app defaults to when
  run by hand (§5). Enable it with `systemctl --user enable --now 3ds-retro-injector`. Optional: a
  `.desktop` entry that opens `http://127.0.0.1:8080/`.
- Running `3ds-retro-injector` by hand uses the same XDG default with no unit at all.

## 4. CI work

### Windows release workflow (`.github/workflows/windows.yml`)

Runs on `windows-latest`, on tag `v*` plus `workflow_dispatch`, with every action pinned by SHA as
`image.yml` already does.

1. `actions/setup-python` (3.13) and a Rust toolchain (already on the image, `rustup` stable).
2. gba2cia: check out `lxwiq/gba-to-3ds-cia` at `GBA2CIA_REF`, then
   `cargo build --release --locked -p gba2cia` (MSVC target). Cache `~/.cargo` and `target`.
3. makerom and bannertool: `msys2/setup-msys2` (MINGW64, `gcc make git`), then run vcinject's
   `scripts/build-tools.sh` at `VCINJECT_REF`. It already makes static `.exe` files. Alternative:
   upstream's release zips, but they are older than the pins.
4. `pip install pyinstaller . <vcinject wheel>`, then `pyinstaller packaging/windows/retro-injector.spec`
   (a new spec: one-folder, windowless, `bin/` and `licenses/` as data, collect uvicorn, starlette,
   jinja2, nsui templates and static files).
5. Smoke test: start the exe with `RETRO_DATA_DIR=$RUNNER_TEMP\data`, poll `/healthz`, build the
   made-up `test.gba`/`.gb`/`.gbc` and one vcinject GBA build with
   `curl -F rom=@...` (the same as the Linux `docker` job, in PowerShell or bash), and also one build
   with a non-default banner model to exercise the symlink fix.
6. Inno Setup: `iscc` is on the GitHub Windows runner image today (if it is not,
   `choco install innosetup`). Zip the portable folder.
7. Signing step (once there is a provider): SignPath or Azure Trusted Signing action on the exes,
   then the installer.
8. Upload both to the GitHub Release for the tag, with `SHA256SUMS`. Bump the Scoop manifest
   (version plus hash) in the same job, or with `autoupdate` in the manifest.

Also add a **`test-windows` job to `ci.yml`** (pytest on `windows-latest`) once conftest no longer
relies on shebang scripts. It catches POSIX slips early, at small cost.

### AUR publishing

- Keep `deploy/aur/3ds-retro-injector/` (PKGBUILD, units, env file, `.install`) in this repo as the
  source of truth.
- Job on tag `v*` in an `archlinux:base-devel` container: set `pkgver` from the tag, run
  `updpkgsums`, `makepkg --printsrcinfo > .SRCINFO`, a full `makepkg -s` as a non-root user (with
  `check()`), and `namcap`.
- Push to the AUR git remote for `3ds-retro-injector` (over SSH) with an SSH key held in a repository
  secret (`AUR_SSH_PRIVATE_KEY`), using `KSXGitHub/github-actions-deploy-aur` (pin by SHA) or a plain
  `git push`. The owner must create the AUR account, register the key and push the first version.
  Commits to the AUR repo use the noreply identity. Keep the `# Maintainer:` line free of email
  addresses (the repo's personal-data rule); the AUR shows the account anyway.
- **Pin drift check**: a small script (or a pytest test, like the existing one comparing the vcinject
  pin with requirements-dev) that compares `GBA2CIA_REF`/`VCINJECT_REF` in the `Dockerfile` with
  `_gba2cia`/`_vcinject` in the PKGBUILD and the Windows workflow. Better still, keep the pins in one
  file (`pins.env`) that all three read.
- `scripts/check_personal_data.py` must also scan `deploy/aur/` and `packaging/windows/`.

## 5. Changes needed in the app itself

Shared by both platforms (do these first; Docker behaviour stays the same because the image sets
`RETRO_DATA_DIR=/data` and `VCINJECT_DATA_DIR=/data/vcinject` itself):

1. **`config.py` per-platform defaults**: `data_dir` defaults to `%LOCALAPPDATA%\3DS Retro Injector`
   on Windows and `$XDG_DATA_HOME/3ds-retro-injector` (or `~/.local/share/...`) elsewhere.
   `vc_data_dir` defaults to `<data_dir>/vcinject`. Create the folder on start. Check
   `deploy/omv` and `docker-compose.yml` still set `/data` (they rely on the image ENV).
2. **Install-aware hints**: replace `WRITABLE_HINT` and the "in this container" messages (about 14
   places) with text chosen by install kind (`docker`, `aur`, `windows`, `source`). The Dockerfile,
   the AUR wrapper and the Windows launcher each set `RETRO_INSTALL_KIND`.
3. **`vc._with_look` without symlinks**: preferably a `--look-file` option handled in
   `nsui/vcinject_ext.py`, with a test. This also simplifies Linux.
4. **`vc._command` frozen dispatch**, plus an `--vcinject-ext` entry in the frozen launcher.
5. **Subprocess calls**: `encoding="utf-8", errors="replace"`, `CREATE_NO_WINDOW` on `nt`, and
   `TemporaryDirectory(ignore_cleanup_errors=True)`. One helper in `runner_errors.py` or a new
   `nsui/proc.py`.
6. **Goomba cache** to `<data_dir>/cache`.
7. **Tool path settings as argument lists** (or a `.py`-aware runner) so the test fakes work on
   Windows, then change `tests/conftest.py` to match.
8. **QR address when the browser uses loopback**: if `RETRO_PUBLIC_URL` is empty and the request
   host is `127.0.0.1`/`localhost`, use the machine's LAN address (UDP-connect trick, no traffic
   sent) so the 3DS can reach it.
9. **`os.replace` retry on Windows** for builds, library and models (small helper).

Windows only (new files): `packaging/windows/launcher.py` (tray, browser, single instance, port
fallback, `--vcinject-ext` dispatch, logging), `packaging/windows/retro-injector.spec`,
`packaging/windows/retro-injector.iss`, an icon (`.ico` from the existing artwork),
`deploy/scoop/3ds-retro-injector.json`, and `.github/workflows/windows.yml`.

AUR only (new files): `deploy/aur/3ds-retro-injector/{PKGBUILD,*.service,*.env,*.install}`, the AUR
publish job, and the pin drift check.

README and NOTICE: an "Install" section per platform (Docker stays first), and NOTICE wording that
covers the Windows bundle and the AUR package as well as the image.

## 6. Effort estimate

| Piece | Effort | Notes |
|---|---|---|
| Shared app changes (§5 items 1 to 9, with tests) | 1.5 to 2 days | Item 3 (look without symlinks) is the biggest, because it touches vcinject internals |
| AUR package, units, `check()` passing, namcap clean | 1.5 to 2 days | Unknowns: makerom `make deps` offline, the private site folder layout |
| AUR CI publish and pin drift check | 0.5 day | Plus the owner's one-time AUR account and key setup |
| **AUR total** | **about 2 to 3 days** (after the shared changes) | |
| Windows tool builds in CI (gba2cia MSVC, makerom and bannertool MSYS2) | 1 day | Should just work: vcinject already does it, but untested here |
| PyInstaller spec and frozen dispatch | 1 to 1.5 days | Hidden imports for uvicorn, Jinja templates, static files |
| Tray launcher (pystray), single instance, port fallback, LAN QR | 1.5 to 2 days | |
| Inno Setup, portable zip, Scoop manifest, smoke test job | 1 to 1.5 days | |
| Windows pytest job (conftest rework) | 0.5 day | |
| Code signing integration | 0.5 day of work, **weeks of calendar time** | Depends on SignPath or Azure approval and the owner's identity checks |
| winget submission | 0.5 day | After signing |
| **Windows total** | **about 5 to 8 days** (after the shared changes) | Plus manual testing on a real Windows 10/11 PC by the owner |

**Grand total: about 9 to 13 working days.**

Suggested order:

1. Shared changes in one PR.
2. AUR package. It is small, and it proves the "native, not in a container" changes on Linux.
3. Windows unsigned beta (zip plus Scoop).
4. Windows installer and signing.
5. winget.

### Not verified, to check during implementation

- gba2cia builds with the MSVC toolchain. Its README promises a Windows binary, but there are no
  upstream releases to confirm it.
- Project_CTR's `make deps` works with no network during `makepkg`.
- vcinject (fork) works end to end on Windows inside a frozen app with the app's own `vcinject_ext`
  patches. Its own PyInstaller app proves the base case only.
- uvicorn under `pystray` in a windowless exe (logging to a file, clean shutdown on Quit).
- Whether `MemoryDenyWriteExecute=yes` is safe for the systemd unit.
- Nobody here can test on a real 3DS: the packaging changes don't touch the produced `.cia`, but the
  owner should install one build from each new platform once.
