# 3DS Retro Injector: notes for Claude

Renamed from NSUI (repo DeltaGemini/3DS-Retro-Injector, image ghcr.io/deltagemini/3ds-retro-injector). The Python package is still `nsui/`. Settings are RETRO_<NAME>; config.env() falls back to the old NSUI_<NAME>, and compose files fall back too. Data folder and volume keep their old names on purpose (existing templates).

Self-hosted web page that turns a GBA, GB or GBC ROM (and NES/SNES/MD plus RetroArch consoles through vcinject) into an installable 3DS .cia. FastAPI + Jinja, no database. One same-origin script (static/app.js); every page works without it.
It wraps the `gba2cia` CLI (lxwiq/gba-to-3ds-cia, MIT), built from a pinned commit in the Dockerfile.
The repo is PUBLIC. Never commit ROMs, .cia files, names, emails, hostnames or IPs. CI enforces this
(scripts/check_personal_data.py). Test ROMs are made up in tests/conftest.py (headers only).

## Map
- nsui/web.py: routes (/, /build, /healthz, /theme, /preview/*, /templates/models) and CSP. templates/base.html + one per page, static/style.css (no inline styles or scripts: the CSP forbids them; per-colour swatch classes live in the CSS), static/app.js (theme switch, WebGL banner viewer, waveform, copy). Theme: cookie `theme` (auto/light/dark), POST /theme without JS. "Refresh preview" is the build form sent as GET to / (no files), so the page prefills from the query. nsui/ui.py: colour presets (edition names), choices and labels.
- nsui/models.py: banner models = installed vcinject looks (look-<console>, templates/vc_looks/<console>.bin) + models added on Templates (<VCINJECT_DATA_DIR>/banner_models/m-*.bin, index.json holds names and per-console defaults). A build wears another model through vc._with_look: a temp data dir of symlinks with that console's look swapped. runner.Options.banner_model ("" = console default).
- nsui/cgfx_mesh.py: reads a CGFX model's meshes (CMDL -> SOBJ meshes/shapes, interleaved/stream/fixed vertex attributes, u8/u16 indices, rigid and smooth skinning at the skeleton's rest pose, texture mapper -> texture name and wrap). Layout learned on real banners outside the repo. nsui/preview.py: scene JSON + texture PNGs for the browser (recoloured with banner_look, cached), a pure-Python software renderer for the no-JS still, GBA screen test picture through gba_footer.curve. nsui/png.py writes PNGs. Texture rows decode top row first; v=1 is the top (WebGL uploads with UNPACK_FLIP_Y). tests/mesh_factory.py: a made-up mesh model.
- nsui/runner.py: validates input, runs gba2cia with an argument list in a temp dir. All user-facing build errors are BuildError.
- nsui/vc.py: the vcinject engine (build, templates, readiness parsed from `vcinject info`). nsui/runner.py:_choose_engine routes auto builds: vcinject once its template exists, else gba2cia. Templates live in VCINJECT_DATA_DIR (/data/vcinject).
- nsui/forwarders.py + nsui/vcinject_ext.py: the extra RetroArch consoles (Game Gear, PCE, NGP, WonderSwan, Lynx, ...). forwarders.py is the table (extensions, template kind, cores, BIOS, libretro database name). vcinject_ext is `python -m nsui.vcinject_ext <vcinject args>`: adds the table to vcinject's systems/FORWARDER_KINDS/_ROM_KIND, then runs vcinject's CLI; plus `setup --forwarder-donor F --forwarder-kind K` (Templates page passes the chosen console). vc._command runs it unless RETRO_VCINJECT names a vcinject binary (then no extra consoles). Uses vcinject internals: re-check after bumping VCINJECT_REF (requirements-dev pins the same commit; a test compares them). ROM always bundled in RomFS. scripts/make_test_forwarder.py makes a made-up forwarder .cxi for tests and the CI docker step.
- nsui/goomba.py: GB/GBC = Goomba Color (a GBA emulator ROM) + the game, then the normal GBA path. Goomba is downloaded at run time from a pinned commit (SHA-256 checked), never committed. RETRO_GOOMBA_PATH overrides.
- nsui/banner_fix.py: makes the "Virtual Console" plate show on every console language (each CBMD language slot gets a plate whose name tag is that slot's, e.g. EUR_FR; NSUI v28 tagged all 13 USA_EN). Runs on every build (runner.build_cia -> fix_built_cia, never fails a build) and on the /fix page. A tag is a whole name followed by NUL or '.', so official material names like EUR_EN2 are left alone. Checked byte-for-byte against pivotiiii's nsui_banner_fixer output on a real inject (outside the repo).
- nsui/cia.py: CIA/TMD/NCCH/ExeFS read and banner swap in pure Python (hashes, sizes, RomFS move if the ExeFS grows). nsui/lz11.py: LZ11 for CBMD models. Refuses encrypted titles.
- nsui/banner_look.py: banner colours and sound, applied to every build after the engine (runner.build_cia -> apply_to_built_cia, never fails a build), before banner_fix. Recolours by name in the shared model: AGB_Mat0 texture (3D GBA console) -> frame; materials named *CART* (diffuse colour) -> cart; COMMON3 -> cart on gb/gbc, frame otherwise; the uniform thin ring round the picture in COMMON1 -> frame (ring_mask refuses device faces/art). Overlay blend on grey, typical shade moved to mid-grey. Checked on real injects outside the repo: all hashes OK.
- nsui/cbmd.py (banner container), nsui/cgfx.py (texture/material lookup, in-place edits), nsui/texture.py (PICA200 formats incl. ETC1 encoder; plain formats re-encode byte-identical), nsui/bcwav.py (WAV/sox -> 3 s PCM16 stereo BCWAV; writer byte-identical to a real banner sound).
- nsui/builds.py + templates/result.html: browsers (Accept text/html) get a results page after /build with a Download button (/builds/<name>) and an FBI Remote Install QR (/qr/<name>, segno SVG, URL from RETRO_PUBLIC_URL or request.base_url). Builds served from RETRO_OUTPUT_DIR, else the last 10 kept in <RETRO_DATA_DIR>/builds. Non-HTML clients still get the .cia body.
- nsui/gba_footer.py: GBA VC settings block after the ROM in ExeFS .code (found via the .CAA tail): lid-close buttons u16 @0x0E (KEYINPUT bits AGB_FIRM presses on lid close), ghosting u32 @0x20, 256x3 output curve @0x24. Edited in place after either engine for gba/gb/gbc builds (cia.replace_exefs_file); compressed .code or no .CAA = not GBA VC, skipped. Layout learned from joemck/agb_edit (MIT); no code copied.
- nsui/gba_sleep.py: optional sleep/reset patch on .gba uploads, before either engine (runner.build_cia -> _sleep_patch; never fails a build, skipped with a log line when unsafe or with a patch file). Hook: rewrites every PC-relative-loaded literal 3007FFCh/3FFFFFCh to 3007FF4h/3FFFFF4h (the game's handler pointer moves there; needs one load followed by a str through it), entry branch at 0 -> stub that puts our IRQ handler at 3007FFCh, which checks KEYINPUT then jumps to [3007FF4h] with registers as the BIOS left them. Code in trailing padding or appended (<=32 MiB, never across 16 MiB). With lid "keep", the lid buttons follow the sleep combo. Clean-room from GBATEK only: never read or adapt sleephack (Dwedit, asdolo), GBATA or NSUI code.
- asm/gba_sleep.s -> nsui/gba_sleep_code.py via scripts/build_gba_sleep.py (arm-none-eabi binutils; the image needs none). tests/test_gba_sleep_emu.py runs it under Unicorn (optional dep, skipped without it).
- tests/cia_factory.py: made-up CBMD/NCCH/CIA/CGFX files for tests (no Nintendo data).
- scripts/make_test_roms.py: made-up header-only test ROMs, used by tests and CI.
- RETRO_OUTPUT_DIR: also save each .cia there (runner.save_output). deploy/omv/: OpenMediaVault compose + env template.
- nsui/config.py: env settings. RETRO_GBA2CIA overrides the tool path.
- Dockerfile: stage 1 builds gba2cia, stage 2 builds vcinject's wheel plus makerom and bannertool (pinned VCINJECT_REF); stage 3 is the app. Stage 1 builds gba2cia at GBA2CIA_REF; bump that SHA to update, then run the tests.

## Check your work
    pip install -r requirements-dev.txt
    ruff check . && ruff format --check .
    pytest -q                 # test_real_tool_* skips unless gba2cia is on PATH
    python scripts/check_personal_data.py
Building gba2cia locally: cargo build --release -p gba2cia in a checkout of the upstream repo (~40 s).

## Limits to remember
- The 3D banners and the non-GBA emulators (incl. every RetroArch console) come from the owner's own files (Templates page); none can be tested here. The forwarder tests use a made-up template (no emulator), so they prove the file layout only. Tests use a fake vcinject (tests/conftest.py) plus one real GBA build.
- Nobody here can test on a real 3DS. Say which results are unverified; the owner confirms installs and saves.
- Sleep patch: unverified in mGBA and on a 3DS (only Unicorn with a modelled BIOS). Unknowns: whether AGB_FIRM holds or taps the lid buttons (the routine sleeps on the first IRQ that sees them, no debounce), and how many real games use the literal-pool install pattern.
- GB/GBC goes through Goomba (forced SRAM 32 KB save, no RTC). Unverified on hardware: whether Goomba lists the game and keeps saves on the console. Prior art: petter1/vcinject (needs templates dumped from real games).

## Workflow
- Standing instruction from the owner: merge to main when the work is ready (CI green). main is protected by nothing but CI, so check it first.

## Releases
- Bump version in pyproject.toml AND nsui/__init__.py, merge, then tag vX.Y.Z on main.
- Cloud sessions can't create tags/releases. Give the owner the tag name. No release-notes files; the PR is the record.
