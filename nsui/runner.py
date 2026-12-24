"""Run gba2cia on one upload. Arguments are passed as a list, never through a shell."""

from __future__ import annotations

import io
import re
import subprocess
from contextlib import suppress
from dataclasses import dataclass, replace
from pathlib import Path

from nsui import (
    banner_fit,
    banner_fix,
    banner_look,
    bcwav,
    forwarder_options,
    forwarders,
    gba_footer,
    gba_sleep,
    icon_fit,
    models,
    proc,
    title_meta,
    vc,
    vc_config,
)
from nsui.config import settings, tool_missing
from nsui.goomba import check_gb_rom, wrap_rom
from nsui.runner_errors import BuildError

MODES = ("vc", "dual")
SAVES = ("auto", "none", "eeprom4k", "eeprom64k", "sram", "flash512k", "flash1m")
RTCS = ("auto", "on", "off")
PATCH_SUFFIXES = {".ips", ".ups", ".bps"}
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp"}
SOUND_SUFFIXES = {".wav", ".mp3", ".ogg", ".flac"}  # all but .wav are converted with sox
GB_SUFFIXES = {".gb", ".gbc"}


@dataclass
class Options:
    title: str = ""
    publisher: str = ""
    mode: str = "vc"
    save: str = "auto"
    rtc: str = "auto"
    # Only used by the vcinject engine:
    engine: str = "auto"
    nes_emulator: str = "auto"  # auto, nintendo (Nintendo's NES VC emulator), inject
    # Nintendo's GB/GBC/NES emulators (vc_config): Game Boy palette, ghosting, darkening, NES crop:
    vc_palette: str = "keep"
    vc_palette_custom: str = ""
    vc_blur: str = "keep"
    vc_dark: str = "keep"
    nes_clip: str = ""
    # Emulator injects (forwarder_options): button layout, settings, core options, pictures:
    fw_buttons: str = "keep"
    fw_buttons_custom: str = ""
    fw_settings: str = ""
    fw_core: str = ""
    fw_border: bytes = b""
    fw_bottom: bytes = b""
    long_title: str = ""
    released: str = ""
    plate_lang: str = "en"
    title_id: str = ""
    product_code: str = ""
    online: bool = False
    banner_model: str = ""  # a banner model id (models.py); empty = the console's default
    # Banner look, applied after any engine (banner_look):
    frame_colour: str = ""
    cart_colour: str = ""
    sound_start: str = ""
    # GBA Virtual Console settings, applied after either engine (gba_footer):
    gba_colour: str = "keep"
    gba_brightness: str = "100"
    ghosting: str = "keep"
    lid: str = "keep"  # keep, none, L+R+Select, custom
    lid_custom: str = ""
    # GBA sleep and hard-reset patch, applied to .gba ROMs before either engine (gba_sleep):
    sleep_patch: bool = False
    sleep_combo: str = gba_sleep.DEFAULT_SLEEP
    wake_combo: str = gba_sleep.DEFAULT_WAKE
    reset_combo: str = gba_sleep.DEFAULT_RESET  # empty = no reset combo
    icon_fit: str = "crop"  # crop: fill the square; whole: all of the picture (nsui.icon_fit)
    icon_frame: bool = True  # the Virtual Console frame around the icon (vcinject)
    banner_fit: str = (
        "crop"  # crop: fill the screen (moved by banner_x/y); whole: black bars (nsui.banner_fit)
    )
    banner_x: int = 0
    banner_y: int = 0
    plate_title: str = ""  # the 3D banner's plate text; empty = the title and "Released <year>"
    plate_subtitle: str = ""
    gb_patch: bytes = b""  # a Game Boy VC .patch file for Nintendo's Game Boy emulator
    plate_style: str = "text"  # the 3D banner's plate: title text, the logo, or the logo alone
    plate_logo: bytes = b""  # the game's logo picture for plate_style logo/logo_only
    version: str = ""  # major.minor.micro; empty = keep the build's
    hide_activity: bool = False  # don't record play time in the Activity Log

    def validate(self) -> None:
        if self.mode not in MODES or self.save not in SAVES or self.rtc not in RTCS:
            raise BuildError("Unknown mode, save type or clock setting.")
        if self.engine not in ("auto", "gba2cia", "vcinject") or self.plate_lang not in vc.PLATE_LANGS:
            raise BuildError("Unknown engine or plate language.")
        if self.banner_model and not models.ID.fullmatch(self.banner_model):
            raise BuildError("Unknown banner model.")
        if self.nes_emulator not in ("auto", "nintendo", "inject"):
            raise BuildError("Unknown NES emulator.")
        self.vc_settings()
        self.forwarder_options()
        self.title_version()
        if self.icon_fit not in icon_fit.FITS:
            raise BuildError("Unknown icon fit.")
        if self.banner_fit not in banner_fit.FITS or not all(
            -100 <= n <= 100 for n in (self.banner_x, self.banner_y)
        ):
            raise BuildError("Unknown banner picture position.")
        for text, what in ((self.plate_title, "plate title"), (self.plate_subtitle, "plate's second line")):
            if len(text) > 64 or any(ord(c) < 32 for c in text):
                raise BuildError(f"The {what} must be 64 characters or fewer, on one line.")
        if self.plate_style not in ("text", "logo", "logo_only"):
            raise BuildError("Unknown plate style.")
        if self.plate_style != "text" and self.plate_logo:
            try:
                from PIL import Image

                with Image.open(io.BytesIO(self.plate_logo)) as img:
                    img.verify()
            except Exception as exc:  # noqa: BLE001 - any reason: it isn't a picture we can use
                raise BuildError("The logo isn't a picture this can read.") from exc
        if self.gb_patch and (len(self.gb_patch) > 1024 * 1024 or b"\0" in self.gb_patch):
            raise BuildError("The Game Boy patch file must be a text .patch file of 1 MiB or less.")
        if self.released and not re.fullmatch(r"\d{4}", self.released):
            raise BuildError("The release year must be four digits.")
        if self.title_id and not re.fullmatch(r"[0-9A-Fa-f]{16}", self.title_id):
            raise BuildError("The title ID must be 16 hex digits.")
        if self.product_code and not re.fullmatch(r"[A-Za-z0-9-]{1,16}", self.product_code):
            raise BuildError("The product code may only use letters, digits and dashes.")
        if len(self.long_title) > 64 or any(ord(c) < 32 for c in self.long_title):
            raise BuildError("The long title must be 64 characters or fewer, on one line.")
        try:
            banner_look.parse_colour(self.frame_colour)
            banner_look.parse_colour(self.cart_colour)
        except banner_look.LookError as exc:
            raise BuildError(str(exc)) from exc
        if self.gba_colour not in gba_footer.COLOURS or self.ghosting not in gba_footer.GHOSTING:
            raise BuildError("Unknown colour or ghosting setting.")
        if (
            not re.fullmatch(r"\d{1,3}", self.gba_brightness or "100")
            or not 10 <= int(self.gba_brightness or 100) <= 100
        ):
            raise BuildError("Brightness must be a whole number from 10 to 100.")
        if self.lid not in gba_footer.LID_PRESETS:
            raise BuildError("Unknown lid-close setting.")
        try:
            if self.lid == "custom" and not gba_footer.parse_buttons(self.lid_custom):
                raise BuildError("Name the buttons to press when the lid closes, such as L+R+Select.")
        except gba_footer.FooterError as exc:
            raise BuildError(str(exc)) from exc
        if self.sleep_patch:
            self.sleep_combos()
        if self.sound_start and not re.fullmatch(r"\d{1,4}(\.\d{1,3})?", self.sound_start):
            raise BuildError("The sound start time must be a number of seconds, such as 12 or 12.5.")
        for name, text in (("Title", self.title), ("Publisher", self.publisher)):
            if len(text) > 40 or any(ord(c) < 32 for c in text):
                raise BuildError(f"{name} must be 40 characters or fewer, on one line.")

    def forwarder_options(self) -> forwarder_options.Options:
        for data, what in ((self.fw_border, "border"), (self.fw_bottom, "bottom-screen picture")):
            if len(data) > settings.max_aux_bytes:
                raise BuildError(f"The {what} is larger than 8 MiB.")
        try:
            opts = forwarder_options.Options(
                buttons=forwarder_options.layout(self.fw_buttons, self.fw_buttons_custom),
                settings=forwarder_options.parse_lines(self.fw_settings, "Emulator settings"),
                core=forwarder_options.parse_lines(self.fw_core, "Core options"),
                border=self.fw_border,
                bottom=self.fw_bottom,
            )
            forwarder_options.check(opts)
        except forwarder_options.OptionsError as exc:
            raise BuildError(str(exc)) from exc
        return opts

    def vc_settings(self) -> vc_config.Settings:
        if self.vc_blur not in vc_config.BLUR or self.vc_dark not in vc_config.DARK:
            raise BuildError("Unknown ghosting or darkening setting.")
        try:
            return vc_config.Settings(
                vc_config.parse_palette(self.vc_palette, self.vc_palette_custom),
                self.vc_blur,
                self.vc_dark,
                vc_config.parse_clip(self.nes_clip),
            )
        except vc_config.VcConfigError as exc:
            raise BuildError(str(exc)) from exc

    def title_version(self) -> int | None:
        try:
            return title_meta.parse_version(self.version)
        except title_meta.TitleMetaError as exc:
            raise BuildError(str(exc)) from exc

    def sleep_combos(self) -> gba_sleep.Combos:
        try:
            return gba_sleep.parse_combos(self.sleep_combo, self.wake_combo, self.reset_combo)
        except gba_sleep.SleepPatchError as exc:
            raise BuildError(str(exc)) from exc


@dataclass
class Upload:
    name: str
    data: bytes


def safe_stem(name: str) -> str:
    stem = re.sub(r"[^A-Za-z0-9._ ()\[\]-]+", "_", Path(name).stem).strip(" ._")
    return stem[:60] or "game"


def _choose_engine(system: str, opts: Options, patch: Upload | None) -> str:
    """gba2cia (GBA, plus GB/GBC through Goomba) or vcinject (Virtual Console look, every console)."""
    if opts.engine == "gba2cia":
        if system not in ("gba", "gb", "gbc"):
            raise BuildError("The gba2cia engine only builds GBA, GB and GBC games.")
        return "gba2cia"
    if opts.engine == "vcinject":
        return "vcinject"
    if system in ("nes", "snes", "gen") or system in forwarders.CONSOLES:
        return "vcinject"
    if patch is not None:
        return "gba2cia"  # patches are a gba2cia feature
    if system == "gba":
        return "vcinject" if vc.has_look() or models.for_build(system, opts.banner_model) else "gba2cia"
    return "vcinject" if vc.system_ready(system) else "gba2cia"


def _build_with_vcinject(rom, system, suffix, opts, stem, patch, icon, banner):
    if patch is not None:
        raise BuildError("Patches need the gba2cia engine. Set Engine to gba2cia.")
    if not rom.data or len(rom.data) > settings.max_rom_bytes:
        raise BuildError("The ROM is empty or larger than 32 MiB.")
    for up, allowed, what in ((icon, IMAGE_SUFFIXES, "The icon"), (banner, IMAGE_SUFFIXES, "The banner")):
        if up is not None:
            if not up.data or len(up.data) > settings.max_aux_bytes:
                raise BuildError(f"{what} is empty or larger than 8 MiB.")
            _check_suffix(up, allowed, what)
    vc_opts = vc.VcOptions(
        title=opts.title or stem[:40],
        long_title=opts.long_title,
        publisher=opts.publisher,
        released=opts.released,
        plate_lang=opts.plate_lang,
        title_id=opts.title_id,
        product_code=opts.product_code,
        save=opts.save,
        rtc=opts.rtc,
        online=opts.online,
        nes_emulator=opts.nes_emulator,
        vc_config={f"{sec}/{key}": v for (sec, key), v in opts.vc_settings().changes().items()},
        forwarder=opts.forwarder_options(),
        icon_frame=opts.icon_frame,
        plate_title=opts.plate_title,
        plate_subtitle=opts.plate_subtitle,
        gb_patch=opts.gb_patch,
        plate_logo=opts.plate_logo if opts.plate_style != "text" else b"",
        plate_style=opts.plate_style,
    )
    model = models.for_build(system, opts.banner_model)
    try:
        cia, log = vc.build(system, rom.data, suffix, vc_opts, icon, banner, model.path if model else None)
    except BuildError as exc:
        if "template set up" in str(exc) or "not set up" in str(exc):
            raise BuildError(
                f"{vc.SYSTEM_NAMES[system]} needs an emulator template from your own files. "
                f"Add one on the Templates page.\n\n{exc}"
            ) from exc
        raise
    if model is not None:
        log = f"Banner model: {model.name}.\n{log}"
    return stem, cia, log


def _wrap_game_boy(rom: Upload, opts: Options, stem: str, patch: Upload | None):
    """Turn a GB/GBC ROM into a GBA ROM (Goomba + game) and force the settings Goomba needs."""
    if patch is not None:
        raise BuildError("Patches can only be applied to GBA ROMs.")
    header_title, _color = check_gb_rom(rom.data)
    # Goomba keeps its saves in SRAM and has no clock. The console's SRAM is 32 KB.
    wrapped = replace(opts, save="sram", rtc="off", title=opts.title or header_title.title()[:40])
    return Upload(f"{stem}.gba", wrap_rom(rom.data)), wrapped


def _check_suffix(upload: Upload, allowed: set[str], what: str) -> str:
    suffix = Path(upload.name).suffix.lower()
    if suffix not in allowed:
        raise BuildError(f"{what} must be one of: {', '.join(sorted(allowed))}.")
    return suffix


def build_cia(
    rom: Upload,
    opts: Options,
    patch: Upload | None,
    icon: Upload | None,
    banner: Upload | None,
    sound: Upload | None = None,
):
    """Return (stem, cia bytes, tool log). Raises BuildError for bad input or a failed build.

    Every build, whichever engine made it, then gets the banner look asked for (colours and sound, see
    banner_look) and goes through the banner fixer (see banner_fix).
    """
    opts.validate()
    look = _look(opts, sound)
    system = vc.SYSTEM_BY_SUFFIX.get(Path(rom.name).suffix.lower(), "")
    rom, sleep_note = _sleep_patch(rom, system, opts, patch)
    if icon is not None and opts.icon_fit == "whole":
        try:
            icon = Upload("icon.png", icon_fit.whole(icon.data))
        except icon_fit.IconFitError as exc:
            raise BuildError(str(exc)) from exc
    if banner is not None and banner_fit.needed(opts.banner_fit, opts.banner_x, opts.banner_y):
        try:
            banner = Upload(
                "banner.png",
                banner_fit.fit(banner.data, system or "gba", opts.banner_fit, opts.banner_x, opts.banner_y),
            )
        except banner_fit.BannerFitError as exc:
            raise BuildError(str(exc)) from exc
    if opts.gb_patch and system not in ("gb", "gbc"):
        raise BuildError("A Game Boy patch file only works with Game Boy and Game Boy Color games.")
    stem, cia, log = _build_cia(rom, opts, patch, icon, banner)
    if opts.plate_style != "text" and not opts.plate_logo:
        log += "\nNo logo was chosen, so the plate shows the title."
    if opts.gb_patch and "Game Boy VC patch file: added" not in log:
        log += (
            "\nThe Game Boy patch file was not used: only Nintendo's Game Boy emulator reads one "
            "(add a Game Boy Virtual Console template on the Templates page)."
        )
    gba_note = ""
    if system in ("gba", "gb", "gbc"):  # GB/GBC built through Goomba are GBA titles too
        cia, gba_note = gba_footer.apply_to_built_cia(cia, _gba_settings(opts))
        if "not a GBA Virtual Console title" in gba_note and system != "gba":
            gba_note = ""  # GB/GBC on the real Game Boy emulator: nothing to set, nothing to report
    cia, look_note = banner_look.apply_to_built_cia(cia, system, look)
    cia, note = banner_fix.fix_built_cia(cia)
    cia, meta_note = title_meta.apply(cia, opts.title_version(), opts.hide_activity)
    return stem, cia, "\n".join(x for x in (sleep_note, log, gba_note, look_note, note, meta_note) if x)


def _sleep_patch(rom: Upload, system: str, opts: Options, patch: Upload | None) -> tuple[Upload, str]:
    """The sleep and reset patch, when asked for. Never fails the build: the log says what happened."""
    if not opts.sleep_patch:
        return rom, ""
    if system != "gba":
        return rom, "Sleep and reset patch skipped: it is for GBA games only."
    if patch is not None:
        # gba2cia applies the patch file after us, and it could overwrite what we changed.
        return rom, "Sleep and reset patch skipped: it can't be combined with a ROM-hack patch file yet."
    data, note = gba_sleep.apply_to_rom(rom.data, opts.sleep_combos())
    return Upload(rom.name, data), note


def _gba_settings(opts: Options) -> gba_footer.Settings:
    lid = None
    if opts.lid == "keep" and opts.sleep_patch:
        lid = gba_footer.parse_buttons(opts.sleep_combo)  # closing the lid puts the game to sleep
    elif opts.lid == "none":
        lid = 0
    elif opts.lid == "L+R+Select":
        lid = gba_footer.parse_buttons("L+R+Select")
    elif opts.lid == "custom":
        lid = gba_footer.parse_buttons(opts.lid_custom)
    return gba_footer.Settings(opts.gba_colour, int(opts.gba_brightness or 100), opts.ghosting, lid)


def _look(opts: Options, sound: Upload | None) -> banner_look.Look:
    """The banner look asked for. The sound is converted now, so a bad sound fails before the build."""
    look = banner_look.Look(
        banner_look.parse_colour(opts.frame_colour), banner_look.parse_colour(opts.cart_colour)
    )
    if sound is not None:
        if not sound.data or len(sound.data) > settings.max_aux_bytes:
            raise BuildError("The banner sound is empty or larger than 8 MiB.")
        _check_suffix(sound, SOUND_SUFFIXES, "The banner sound")
        try:
            converted = banner_look.sound_from_upload(sound.data, sound.name, float(opts.sound_start or 0))
        except bcwav.SoundError as exc:
            raise BuildError(str(exc)) from exc
        look.sound, look.sound_note = converted.sound, converted.sound_note
    elif opts.sound_start:
        raise BuildError("A sound start time needs a banner sound.")
    return look


def _build_cia(
    rom: Upload,
    opts: Options,
    patch: Upload | None,
    icon: Upload | None,
    banner: Upload | None,
):
    stem = safe_stem(rom.name)
    suffix = Path(rom.name).suffix.lower()
    system = vc.SYSTEM_BY_SUFFIX.get(suffix)
    if system is None:
        raise BuildError(f"The ROM must be one of: {' '.join(vc.SYSTEM_BY_SUFFIX)}.")
    if _choose_engine(system, opts, patch) == "vcinject":
        return _build_with_vcinject(rom, system, suffix, opts, stem, patch, icon, banner)
    if suffix in GB_SUFFIXES:
        rom, opts = _wrap_game_boy(rom, opts, stem, patch)
    _check_suffix(rom, {".gba"}, "The ROM (.gba, .gb or .gbc)")
    if not rom.data or len(rom.data) > settings.max_rom_bytes:
        raise BuildError("The ROM is empty or larger than 32 MiB.")
    with proc.workdir("nsui-") as tmp:
        work = Path(tmp)
        rom_path = work / "game.gba"
        rom_path.write_bytes(rom.data)
        out = work / "out.cia"
        cmd = [*proc.command(settings.gba2cia), "build", str(rom_path), "-o", str(out), "--mode", opts.mode]
        cmd += ["--save", opts.save, "--rtc", opts.rtc, "--title", opts.title or stem]
        if opts.publisher:
            cmd += ["--publisher", opts.publisher]
        for flag, up, allowed, what in (
            ("--patch", patch, PATCH_SUFFIXES, "A patch"),
            ("--icon", icon, IMAGE_SUFFIXES, "The icon"),
            ("--banner", banner, IMAGE_SUFFIXES, "The banner"),
        ):
            if up is None:
                continue
            if not up.data or len(up.data) > settings.max_aux_bytes:
                raise BuildError(f"{what} is empty or larger than 8 MiB.")
            path = work / f"{flag[2:]}{_check_suffix(up, allowed, what)}"
            path.write_bytes(up.data)
            cmd += [flag, str(path)]
        try:
            done = proc.run(cmd, settings.build_timeout)
        except subprocess.TimeoutExpired as exc:
            raise BuildError("The build took too long and was stopped.") from exc
        except FileNotFoundError as exc:
            raise BuildError(tool_missing("gba2cia")) from exc
        log = (done.stdout + done.stderr).replace(str(work), ".").strip()
        if done.returncode != 0 or not out.exists():
            raise BuildError(f"gba2cia could not build this ROM:\n{log[-1500:]}")
        return stem, out.read_bytes(), log


OUTPUT_HINT = {
    "docker": "Check that the folder is writable by the container's user (PUID/PGID).",
    "aur": "Check that the folder is writable by the service's user.",
}
OUTPUT_HINT["windows"] = OUTPUT_HINT["source"] = "Check that you can write to the folder (RETRO_OUTPUT_DIR)."


def save_output(stem: str, cia: bytes) -> str | None:
    """If RETRO_OUTPUT_DIR is set, also write the .cia there (replacing an earlier build of the same game).

    Returns the file name written, or None when no output folder is configured.
    """
    if not settings.output_dir:
        return None
    folder = Path(settings.output_dir)
    name = f"{stem}.cia"
    tmp = folder / f".{name}.part"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        tmp.write_bytes(cia)
        proc.replace(tmp, folder / name)
    except OSError as exc:
        with suppress(OSError):
            tmp.unlink(missing_ok=True)
        raise BuildError(
            f"The .cia was built but could not be saved to the output folder ({exc.strerror}). "
            + OUTPUT_HINT.get(settings.install_kind, OUTPUT_HINT["source"])
        ) from exc
    return name
