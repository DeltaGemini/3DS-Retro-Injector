from __future__ import annotations

import hashlib
import io
import json
import re
import shutil
import threading
from collections import OrderedDict
from pathlib import Path
from urllib.parse import quote, urlencode

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.concurrency import run_in_threadpool

from nsui import (
    __version__,
    artwork,
    banner_fit,
    banner_fix,
    banner_look,
    builds,
    first_run,
    forwarder_options,
    forwarders,
    gba_sleep,
    icon_fit,
    library,
    models,
    preview,
    ui,
    vc,
    vc_config,
)
from nsui.cia import CiaError
from nsui.config import settings
from nsui.runner import MODES, RTCS, SAVES, Options, Upload, build_cia, safe_stem, save_output
from nsui.runner_errors import BuildError

HERE = Path(__file__).parent
app = FastAPI(
    title="3DS Retro Injector", version=__version__, docs_url=None, redoc_url=None, openapi_url=None
)
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
templates = Jinja2Templates(directory=HERE / "templates")
_ASSET_HASHES: dict[str, tuple[float, str]] = {}


def asset(name: str) -> str:
    """/static/<name>?v=<start of its SHA-256>: the address changes whenever the file does, so a browser
    never keeps an old stylesheet or script after an upgrade (or an edit while developing)."""
    path = HERE / "static" / name
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return f"/static/{name}"
    cached = _ASSET_HASHES.get(name)
    if cached is None or cached[0] != mtime:
        cached = (mtime, hashlib.sha256(path.read_bytes()).hexdigest()[:12])
        _ASSET_HASHES[name] = cached
    return f"/static/{name}?v={cached[1]}"


templates.env.globals["asset"] = asset


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'; form-action 'self'"
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    if request.url.path.startswith("/static/") and request.query_params.get("v"):
        # asset() links carry a hash of the file: that address never changes content
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    return response


class TextGZip:
    """Gzip pages, scripts, styles and JSON. Never .cia downloads or pictures: compressing them costs the
    NAS CPU for nothing, and FBI wants the plain file (with its length) for Remote Install."""

    BINARY_PREFIXES = ("/builds/", "/art/image")
    BINARY_SUFFIXES = (".png", ".cia")

    def __init__(self, app):
        from starlette.middleware.gzip import GZipMiddleware

        self.app = app
        self.gzip = GZipMiddleware(app, minimum_size=1024)

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        if (
            scope["type"] == "http"
            and scope.get("method") == "GET"
            and not path.startswith(self.BINARY_PREFIXES)
            and not path.endswith(self.BINARY_SUFFIXES)
        ):
            await self.gzip(scope, receive, send)
        else:
            await self.app(scope, receive, send)


app.add_middleware(TextGZip)


THEME_COOKIE = "theme"


def _page(request: Request, name: str, context: dict, status_code: int = 200, active: str = ""):
    theme = request.cookies.get(THEME_COOKIE, "auto")
    context = {
        "theme": theme if theme in ui.THEMES else "auto",
        "themes": ui.THEMES,
        "version": __version__,
        "active": active,
        **context,
    }
    return templates.TemplateResponse(request, name, context, status_code=status_code)


@app.post("/theme")
def set_theme(theme: str = Form("auto"), next: str = Form("/")):  # noqa: A002
    """Remember Auto / Light / Dark in a cookie (the page's own script does this without a reload)."""
    if theme not in ui.THEMES:
        raise HTTPException(400, "Unknown theme.")
    target = next if next.startswith("/") and not next.startswith("//") and "\\" not in next else "/"
    response = RedirectResponse(target, status_code=303)
    response.set_cookie(THEME_COOKIE, theme, max_age=400 * 24 * 3600, samesite="lax", path="/")
    return response


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok", "version": __version__}


FORM_DEFAULTS = {
    "title": "",
    "publisher": "",
    "released": "",
    "plate_lang": "en",
    "long_title": "",
    "engine": "auto",
    "nes_emulator": "auto",
    "banner_model": "",
    "frame_pick": "keep",
    "cart_pick": "keep",
    "frame_colour": "#5a4fcf",
    "cart_colour": "#8f9098",
    "sound_start": "",
    "gba_colour": "keep",
    "gba_brightness": "100",
    "ghosting": "keep",
    "lid": "keep",
    "sleep_combo": gba_sleep.DEFAULT_SLEEP,
    "wake_combo": gba_sleep.DEFAULT_WAKE,
    "reset_combo": gba_sleep.DEFAULT_RESET,
    "save": "auto",
    "rtc": "auto",
    "mode": "vc",
    "title_id": "",
    "product_code": "",
    "vc_palette": "keep",
    "vc_palette_custom": "",
    "vc_blur": "keep",
    "vc_dark": "keep",
    "nes_clip": "",
    "fw_buttons": "keep",
    "fw_buttons_custom": "",
    "fw_settings": "",
    "fw_core": "",
    "version": "",
    "icon_fit": "crop",
    "icon_frame": "vc",
    "banner_fit": "crop",
    "banner_x": "0",
    "banner_y": "0",
    "plate_title": "",
    "plate_subtitle": "",
    "banner_art": "",  # a picture chosen in the picker (see nsui.artwork)
    "icon_art": "",
    "logo_art": "",
    "plate_style": "text",  # the 3D banner's plate: title text, the game's logo, or the logo alone
}
FLAGS = ("sleep_patch", "online", "hide_activity")  # tick boxes the form remembers
LONG_FIELDS = {
    "fw_settings": 4000,
    "fw_core": 4000,
    "fw_buttons_custom": 200,
    "banner_art": 420,
    "icon_art": 420,
    "logo_art": 420,
}


def _offset(text: str) -> int:
    """A banner picture offset, -100..100; anything else is 0."""
    try:
        n = int(str(text).strip() or 0)
    except ValueError:
        return 0
    return n if -100 <= n <= 100 else 0


def _values(query) -> dict:
    """The build form's values: defaults, or what "Refresh preview" sent back (a GET of the form)."""
    v = dict(FORM_DEFAULTS)
    for key in FORM_DEFAULTS:
        if key in query:
            v[key] = str(query.get(key))[: LONG_FIELDS.get(key, 80)]
    v["lid_buttons"] = query.getlist("lid_buttons") if hasattr(query, "getlist") else []
    v["sleep_patch"] = bool(query.get("sleep_patch"))
    v["online"] = bool(query.get("online"))
    v["hide_activity"] = bool(query.get("hide_activity"))
    for key in ("banner_x", "banner_y"):
        v[key] = str(_offset(v[key]))
    if not v["gba_brightness"].isdigit() or not 10 <= int(v["gba_brightness"]) <= 100:
        v["gba_brightness"] = "100"
    if v["gba_colour"] not in dict((k, 1) for k, _n, _d in ui.GBA_COLOURS):
        v["gba_colour"] = "keep"
    for key, allowed in (
        ("vc_palette", vc_config.PALETTE_NAMES),
        ("vc_blur", vc_config.BLUR),
        ("vc_dark", vc_config.DARK),
        ("nes_emulator", ("auto", "nintendo", "inject")),
        ("fw_buttons", forwarder_options.LAYOUTS),
        ("icon_fit", icon_fit.FITS),
        ("icon_frame", ("vc", "none")),
        ("banner_fit", banner_fit.FITS),
        ("plate_style", ("text", "logo", "logo_only")),
    ):
        if v[key] not in allowed:
            v[key] = FORM_DEFAULTS[key]
    return v


def _form_query(values: dict, lid_buttons: list[str], flags: list[str], project: str = "") -> str:
    """The build page's address query that fills the form with these values again."""
    pairs = [(k, values[k]) for k in FORM_DEFAULTS if k in values and values[k] != FORM_DEFAULTS[k]]
    pairs += [("lid_buttons", b) for b in lid_buttons] + [(f, "1") for f in flags]
    if project:
        pairs.append(("project", project))
    return urlencode(pairs)


def _is_hex(text: str) -> bool:
    try:
        return banner_look.parse_colour(text) is not None
    except banner_look.LookError:
        return False


def _colour(pick: str, custom: str, presets) -> str:
    """The colour a swatch choice means, as #rrggbb, or '' to keep the template's."""
    if pick == "custom":
        return custom.strip()
    found = ui.swatch(pick, presets)
    return found.hex if found else ""


def _look_query(system: str, frame: str, cart: str) -> str:
    q = {"system": system}
    if frame:
        q["frame"] = frame
    if cart:
        q["cart"] = cart
    return urlencode(q)


def _model_urls(mid: str, query: str) -> tuple[str, str]:
    base = f"/preview/model/{quote(mid)}"
    return f"{base}.png?{query}", f"{base}.json?{query}"


def _fw_summary(v: dict) -> str:
    """One line for the folded emulator-inject section."""
    parts = []
    if v["fw_buttons"] != "keep":
        parts.append(f"buttons {v['fw_buttons']}")
    for key, name in (("fw_settings", "settings"), ("fw_core", "core options")):
        lines = [x for x in v[key].splitlines() if x.strip() and not x.strip().startswith("#")]
        if lines:
            parts.append(f"{len(lines)} {name}")
    return " · ".join(parts) or "As in the template"


def _vc_summary(v: dict) -> str:
    """One line for the folded Game Boy and NES emulator section."""
    parts = []
    if v["vc_palette"] != "keep":
        parts.append(vc_config.PALETTE_NAMES.get(v["vc_palette"], "Custom"))
    if v["vc_blur"] != "keep":
        parts.append(f"ghosting {v['vc_blur']}")
    if v["vc_dark"] != "keep":
        parts.append("darkening " + ("off" if v["vc_dark"] == "off" else "Nintendo's"))
    if v["nes_clip"]:
        parts.append(f"NES crop {v['nes_clip']}")
    return " · ".join(parts) or "As in the title"


def _form_context(error: str | None = None, query=None) -> dict:
    v = _values(query or {})
    ready = vc.readiness()
    all_models = models.all_models()
    default_map = models.defaults()
    default_model = models.get(default_map.get("gba", "")) if default_map.get("gba") else None
    frame = _colour(v["frame_pick"], v["frame_colour"], ui.FRAMES)
    cart = _colour(v["cart_pick"], v["cart_colour"], ui.CARTS)
    shown = models.get(v["banner_model"]) if v["banner_model"] else default_model
    look_q = _look_query("gba", frame, cart)
    still, scene = _model_urls(shown.id, look_q) if shown else (None, None)
    thumbs = _look_query("gba", "", "")
    groups = []
    for legend, pick, field, presets, shape in (
        ("Console / frame colour", "frame_pick", "frame_colour", ui.FRAMES, "round"),
        ("Cartridge colour", "cart_pick", "cart_colour", ui.CARTS, "square"),
    ):
        value = v[pick] if v[pick] in ("keep", "custom") or ui.swatch(v[pick], presets) else "keep"
        current = {"keep": "As the template", "custom": "Custom " + v[field]}.get(value)
        groups.append(
            {
                "legend": legend,
                "pick": pick,
                "field": field,
                "presets": presets,
                "shape": shape,
                "value": value,
                "current": current or ui.swatch(value, presets).name,
                "custom": v[field] if _is_hex(v[field]) else FORM_DEFAULTS[field],
            }
        )
    look_ready = ready.get("gba", {}).get("look", False) or bool(default_model)
    storage_ok = not (
        first_run.writable(Path(settings.data_dir)) or first_run.writable(Path(settings.vc_data_dir))
    )
    if look_ready:
        auto_tag, vc_tag = "Will use vcinject", "GBA look ready"
    elif not storage_ok:
        auto_tag, vc_tag = "Will use gba2cia: no storage for a GBA look", "Needs storage: see Setup"
    else:
        auto_tag, vc_tag = "Will use gba2cia until a GBA look is added", "No GBA look yet: plain banner"
    engine_tags = {
        "auto": (auto_tag, "tag-ok" if look_ready else ""),
        "vcinject": (vc_tag, "tag-ok" if look_ready else "tag-warn"),
        "gba2cia": ("Needs nothing", ""),
    }
    gba_names = {k: n for k, n, _d in ui.GBA_COLOURS}
    lid_names = dict(ui.LIDS)
    return {
        "modes": MODES,
        "saves": SAVES,
        "rtcs": RTCS,
        "langs": vc.PLATE_LANGS,
        "lang_names": ui.LANG_NAMES,
        "save_names": ui.SAVE_NAMES,
        "rtc_names": ui.RTC_NAMES,
        "rom_exts": list(vc.SYSTEM_BY_SUFFIX),
        "sox": shutil.which("sox") is not None,
        "palettes": vc_config.PALETTE_NAMES,
        "palette_shades": {k: shades[:4] for k, shades in vc_config.PALETTES.items()},
        "vc_summary": _vc_summary(v),
        "fw_summary": _fw_summary(v),
        "fw_layouts": forwarder_options.LAYOUTS,
        "error": error,
        "v": v,
        "engines": ui.ENGINES,
        "engine_tags": engine_tags,
        "storage_ok": storage_ok,
        "engine_name": next(n for k, n, _d in ui.ENGINES if k == v["engine"])
        if v["engine"] in ("auto", "vcinject", "gba2cia")
        else "Automatic",
        "gba_colours": ui.GBA_COLOURS,
        "gba_colour_name": gba_names.get(v["gba_colour"], "As built"),
        "ghosting": ui.GHOSTING,
        "lids": ui.LIDS,
        "lid_buttons": ui.LID_BUTTONS,
        "colour_groups": groups,
        "models": [
            {"id": m.id, "name": m.name, "source": m.source, "thumb": _model_urls(m.id, thumbs)[0]}
            for m in all_models
        ],
        "default_model": {"name": default_model.name, "thumb": _model_urls(default_model.id, thumbs)[0]}
        if default_model
        else None,
        "default_label": f"GBA: {default_model.name}" if default_model else "GBA: plain banner",
        "defaults_json": json.dumps(
            {
                k: {"id": mid, "name": (models.get(mid).name if models.get(mid) else mid)}
                for k, mid in default_map.items()
            }
        ),
        "exts_json": json.dumps(
            {
                ext: [system, vc.SYSTEM_NAMES.get(system, system)]
                for ext, system in vc.SYSTEM_BY_SUFFIX.items()
            }
        ),
        "preview_still": still,
        "preview_scene": scene,
        "look_ready": look_ready,
        "look_summary": " · ".join(
            x
            for x in (
                shown.name if shown else "Plain banner",
                groups[0]["current"] if groups[0]["value"] != "keep" else "",
                groups[1]["current"] if groups[1]["value"] != "keep" else "",
            )
            if x
        ),
        "gba_summary": " · ".join(
            (
                gba_names.get(v["gba_colour"], "As built"),
                f"{v['gba_brightness']}%",
                "lid " + lid_names.get(v["lid"], "as built"),
            )
        ),
        "advanced_summary": "Save detected · clock detected · title ID from the ROM · no patch",
        "consoles": ui.consoles(ready, default_map),
        "retroarch_count": len(forwarders.CONSOLES),
        "art_ready": bool(artwork.settings.retromanager_url) or artwork.settings.online_art,
        "retromanager": bool(artwork.settings.retromanager_url),
        "output_dir": settings.output_dir,
    }


def _first_visit(request: Request) -> bool:
    """A browser opening the Build page plainly, before setup was ever shown, finished or skipped."""
    return (
        not request.query_params
        and "text/html" in request.headers.get("accept", "")
        and not request.cookies.get(first_run.COOKIE)
        and not first_run.finished()
    )


@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    if await run_in_threadpool(_first_visit, request):
        return RedirectResponse("/setup", status_code=303)
    context = await run_in_threadpool(_form_context, None, request.query_params)
    pid = request.query_params.get("project", "")
    context["project"] = await run_in_threadpool(library.load, pid) if pid else None
    return _page(request, "index.html", context, active="build")


def _templates_context(message: str | None = None, error: str | None = None) -> dict:
    rows = vc.info()
    ready = vc.readiness(rows)
    thumbs = _look_query("gba", "", "")
    default_map = models.defaults()
    model_rows = []
    for m in models.all_models():
        model_rows.append(
            {
                "id": m.id,
                "name": m.name,
                "source": m.source,
                "added": m.added,
                "thumb": _model_urls(m.id, thumbs)[0],
                "default_for": [vc.SYSTEM_NAMES.get(k, k) for k, mid in default_map.items() if mid == m.id],
            }
        )
    return {
        "rows": rows,
        "ready": ready,
        "names": vc.SYSTEM_NAMES,
        "kinds": vc.DONOR_KINDS,
        "consoles": forwarders.CONSOLES,
        "console_list": ui.consoles(ready, default_map),
        "models": model_rows,
        "message": message,
        "error": error,
    }


async def _templates_response(request: Request, message=None, error=None, status_code=200):
    context = await run_in_threadpool(_templates_context, message, error)
    return _page(request, "templates.html", context, status_code=status_code, active="templates")


@app.get("/templates", response_class=HTMLResponse)
async def templates_page(request: Request):
    return await _templates_response(request)


@app.post("/templates", response_class=HTMLResponse)
async def templates_add(
    request: Request,
    kind: str = Form(...),
    system: str = Form(""),
    files: list[UploadFile] = File(default_factory=list),
):
    try:
        uploads = [(f.filename or "", await f.read(vc.MAX_DONOR_BYTES + 1)) for f in files if f.filename]
        if kind == "derive":
            out = await run_in_threadpool(vc.derive_looks)
        else:
            out = await run_in_threadpool(vc.add_donors, kind, system, uploads)
        preview.clear_cache()
        return await _templates_response(request, out or "Done.")
    except BuildError as exc:
        return await _templates_response(request, None, str(exc), 400)


@app.post("/templates/models", response_class=HTMLResponse)
async def models_add(request: Request, name: str = Form(""), file: UploadFile = File(...)):
    """Keep the 3D banner of an uploaded title as a banner model."""
    try:
        data = await file.read(vc.MAX_DONOR_BYTES + 1)
        if not data or len(data) > vc.MAX_DONOR_BYTES:
            raise BuildError("The file is empty or larger than 64 MiB.")
        model = await run_in_threadpool(models.add, name.strip(), file.filename or "", data)
        return await _templates_response(request, f"Added the banner model {model.name}.")
    except BuildError as exc:
        return await _templates_response(request, None, str(exc), 400)


@app.post("/templates/models/{mid}", response_class=HTMLResponse)
async def models_change(
    request: Request, mid: str, action: str = Form(...), name: str = Form(""), system: str = Form("")
):
    try:
        if action == "rename":
            await run_in_threadpool(models.rename, mid, name)
            message = f"Renamed to {models.clean_name(name)}."
        elif action == "default":
            await run_in_threadpool(models.set_default, mid, system)
            message = f"{vc.SYSTEM_NAMES[system]} now builds with this model."
        elif action == "remove":
            await run_in_threadpool(models.remove, mid)
            message = "Removed the model."
        else:
            raise BuildError("Unknown action.")
        preview.clear_cache()
        return await _templates_response(request, message)
    except BuildError as exc:
        return await _templates_response(request, None, str(exc), 400)


# --- first-time setup ----------------------------------------------------------------------------


def _remember_seen(response: Response) -> Response:
    response.set_cookie(first_run.COOKIE, "1", max_age=400 * 24 * 3600, samesite="lax", path="/")
    return response


async def _setup_response(request: Request, message=None, error=None, status_code=200):
    steps = await run_in_threadpool(first_run.steps, str(request.base_url))
    counts = {state: sum(1 for s in steps if s.state == state) for state in ("done", "needed", "optional")}
    context = {
        "steps": steps,
        "counts": counts,
        "finished": await run_in_threadpool(first_run.finished),
        "docker": first_run.settings.install_kind == "docker",
        "message": message,
        "error": error,
    }
    response = _page(request, "setup.html", context, status_code=status_code, active="setup")
    return _remember_seen(response)


@app.get("/setup", response_class=HTMLResponse)
async def setup_page(request: Request):
    """First-time setup: every piece checked live, each with what to do. Never needed for building."""
    return await _setup_response(request)


@app.post("/setup/done")
def setup_done(action: str = Form("finish")):
    """Finish or skip setup: the Build page stops sending this browser (and this server) here."""
    first_run.mark_finished("skipped" if action == "skip" else "finished")
    return _remember_seen(RedirectResponse("/", status_code=303))


@app.post("/setup/gba-base", response_class=HTMLResponse)
async def setup_gba_base(request: Request):
    try:
        await run_in_threadpool(vc.ensure_gba_template)
    except BuildError as exc:
        return await _setup_response(request, None, str(exc), 400)
    return await _setup_response(request, "The GBA base template is ready.")


@app.post("/setup/test-retromanager", response_class=HTMLResponse)
async def setup_test_retromanager(request: Request):
    ok, text = await run_in_threadpool(first_run.test_retromanager)
    return await _setup_response(request, text if ok else None, None if ok else text)


@app.get("/setup/qr.svg")
def setup_qr(request: Request):
    """A QR code for the 3DS Camera: it opens the test page, from the address FBI's QR codes use."""
    svg = builds.qr_svg(first_run.install_url(str(request.base_url)) + first_run.REACH_PATH)
    return Response(svg, media_type="image/svg+xml", headers={"Cache-Control": "no-store"})


@app.get("/setup/reach", response_class=HTMLResponse)
def setup_reach(request: Request):
    """Opened from the 3DS (Camera -> QR code): proves the console reaches this server."""
    from_3ds = "nintendo 3ds" in request.headers.get("user-agent", "").lower()
    first_run.mark_reached(from_3ds)
    return templates.TemplateResponse(request, "reach.html", {"from_3ds": from_3ds, "version": __version__})


# --- previews ------------------------------------------------------------------------------------

PREVIEW_HEADERS = {"Cache-Control": "private, max-age=300"}


def _preview_model(mid: str, system: str, frame: str, cart: str) -> tuple[str, bytes]:
    """(cache key, CGFX model with the colours) for a preview, or 404."""
    model = models.get(mid)
    if model is None:
        raise HTTPException(404, "No such banner model.")
    try:
        stat = model.path.stat()
        frame_rgb = banner_look.parse_colour(frame)
        cart_rgb = banner_look.parse_colour(cart)
    except OSError as exc:
        raise HTTPException(404, "No such banner model.") from exc
    except banner_look.LookError as exc:
        raise HTTPException(400, str(exc)) from exc
    if system not in vc.SYSTEM_NAMES:
        system = "gba"
    key = f"{mid}:{stat.st_mtime_ns}:{stat.st_size}"
    try:
        cgfx_model = preview._cached(("model", key), lambda: preview.model_of(model.path.read_bytes()))
    except (OSError, preview.PreviewError) as exc:
        raise HTTPException(422, f"The model could not be read: {exc}") from exc
    looked = preview.recoloured(key, cgfx_model, system, frame_rgb, cart_rgb)
    return f"{key}:{system}:{frame}:{cart}", looked


@app.get("/preview/model/{mid}.png")
def preview_still(mid: str, system: str = "gba", frame: str = "", cart: str = ""):
    """The banner drawn here, for pages without JavaScript and for the model cards."""
    key, model = _preview_model(mid, system, frame, cart)
    try:
        data = preview.still_png(key, model)
    except preview.PreviewError as exc:
        raise HTTPException(422, str(exc)) from exc
    return Response(data, media_type="image/png", headers=PREVIEW_HEADERS)


@app.get("/preview/model/{mid}.json")
def preview_scene(mid: str, system: str = "gba", frame: str = "", cart: str = ""):
    """The banner's shapes for the page's 3D viewer; textures are fetched from the URLs given."""
    key, model = _preview_model(mid, system, frame, cart)
    try:
        scene = preview.scene(key, model)
    except preview.PreviewError as exc:
        raise HTTPException(422, str(exc)) from exc
    query = _look_query(system, frame, cart)
    for mesh in scene["meshes"]:
        if mesh["texture"]:
            mesh["textureUrl"] = f"/preview/model/{quote(mid)}/texture/{quote(mesh['texture'])}.png?{query}"
    return JSONResponse(scene, headers=PREVIEW_HEADERS)


@app.get("/preview/model/{mid}/texture/{name}.png")
def preview_texture(mid: str, name: str, system: str = "gba", frame: str = "", cart: str = ""):
    key, model = _preview_model(mid, system, frame, cart)
    try:
        data = preview.texture_png(key, model, name)
    except preview.PreviewError as exc:
        raise HTTPException(404, str(exc)) from exc
    return Response(data, media_type="image/png", headers=PREVIEW_HEADERS)


# The banner as a build would dress it: the chosen picture on the screen and the plate's text. The page
# posts what's in the form and gets back URLs for that one look (kept for the last few looks).
_DRESSED: OrderedDict[str, tuple[str, bytes]] = OrderedDict()
_DRESSED_KEEP = 16
_DRESSED_LOCK = threading.Lock()


def _picture(data: bytes):
    """A PIL picture from upload bytes, or None when it isn't one."""
    if not data:
        return None
    try:
        from PIL import Image

        image = Image.open(io.BytesIO(data))
        image.load()
    except Exception:  # noqa: BLE001 - not a picture: the preview goes without it
        return None
    return image


def _dressed(token: str) -> tuple[str, bytes]:
    with _DRESSED_LOCK:
        found = _DRESSED.get(token)
    if found is None:
        raise HTTPException(404, "That preview has expired; change something to make it again.")
    return found


@app.post("/preview/dressed")
async def preview_dressed(
    mid: str = Form(""),
    system: str = Form("gba"),
    frame: str = Form(""),
    cart: str = Form(""),
    title: str = Form(""),
    plate_title: str = Form(""),
    plate_subtitle: str = Form(""),
    released: str = Form(""),
    publisher: str = Form(""),
    plate_lang: str = Form("en"),
    banner_fit: str = Form("crop"),
    banner_x: str = Form("0"),
    banner_y: str = Form("0"),
    banner_art: str = Form(""),
    banner: UploadFile | None = File(None),
    plate_style: str = Form("text"),
    logo_art: str = Form(""),
    logo: UploadFile | None = File(None),
):
    """URLs for the 3D scene and still of the model wearing the form's picture and plate text."""
    from nsui import banner_fit as fitting

    model = models.get(mid)
    if model is None:
        raise HTTPException(404, "No such banner model.")
    if system not in vc.SYSTEM_NAMES:
        system = "gba"
    try:
        frame_rgb = banner_look.parse_colour(frame)
        cart_rgb = banner_look.parse_colour(cart)
    except banner_look.LookError as exc:
        raise HTTPException(400, str(exc)) from exc
    picture = b""
    if banner is not None and banner.filename:
        picture = await banner.read(settings.max_aux_bytes + 1)
        if len(picture) > settings.max_aux_bytes:
            raise HTTPException(413, "That picture is too big.")
    elif banner_art:
        try:
            picture = await run_in_threadpool(artwork.fetch, banner_art)
        except artwork.ArtError:
            picture = b""
    logo_data = b""
    style = plate_style if plate_style in ("logo", "logo_only") else "text"
    if style != "text":
        if logo is not None and logo.filename:
            logo_data = await logo.read(settings.max_aux_bytes + 1)
            if len(logo_data) > settings.max_aux_bytes:
                raise HTTPException(413, "That logo is too big.")
        elif logo_art:
            try:
                logo_data = await run_in_threadpool(artwork.fetch, logo_art)
            except artwork.ArtError:
                logo_data = b""
    if not logo_data:
        style = "text"
    fit, x, y = banner_fit if banner_fit in fitting.FITS else "crop", _offset(banner_x), _offset(banner_y)
    if picture and fitting.needed(fit, x, y):
        try:
            picture = await run_in_threadpool(fitting.fit, picture, system, fit, x, y)
        except fitting.BannerFitError:
            pass
    lang = plate_lang if plate_lang in vc.PLATE_LANGS else "en"
    year = released.strip() if re.fullmatch(r"\d{4}", released.strip()) else ""
    text_title = (plate_title or title).strip()[:64]
    subtitle = plate_subtitle.strip()[:64]
    if not subtitle and text_title:
        try:
            from vcinject.vcbanner import released_text

            subtitle = released_text(lang, year or None, publisher.strip()[:40])
        except ImportError:
            subtitle = year
    try:
        stat = model.path.stat()
        banner_bytes = model.path.read_bytes()
    except OSError as exc:
        raise HTTPException(404, "No such banner model.") from exc
    digest = hashlib.sha256()
    for part in (
        __version__,  # a new release may draw differently: don't reuse a browser's cached files
        mid,
        stat.st_mtime_ns,
        system,
        frame,
        cart,
        text_title,
        subtitle,
        lang,
        picture,
        style,
        logo_data,
    ):
        digest.update(part if isinstance(part, bytes) else str(part).encode())
        digest.update(b"\0")
    token = digest.hexdigest()[:20]
    with _DRESSED_LOCK:
        known = token in _DRESSED
    if not known:
        image, logo_image = _picture(picture), _picture(logo_data)
        key = f"dressed:{token}"
        look_style = style if logo_image is not None else "text"
        try:
            dressed = await run_in_threadpool(
                lambda: preview.dressed(
                    key,
                    banner_bytes,
                    system,
                    frame_rgb,
                    cart_rgb,
                    image,
                    text_title,
                    subtitle,
                    lang,
                    logo=logo_image,
                    plate_style=look_style,
                )
            )
        except preview.PreviewError as exc:
            raise HTTPException(422, str(exc)) from exc
        with _DRESSED_LOCK:
            _DRESSED[token] = (key, dressed)
            while len(_DRESSED) > _DRESSED_KEEP:
                _DRESSED.popitem(last=False)
    base = f"/preview/dressed/{token}"
    return JSONResponse(
        {"scene": f"{base}.json", "still": f"{base}.png"}, headers={"Cache-Control": "no-store"}
    )


@app.get("/preview/dressed/{token}.json")
def preview_dressed_scene(token: str):
    key, model = _dressed(token)
    try:
        scene = preview.scene(key, model)
    except preview.PreviewError as exc:
        raise HTTPException(422, str(exc)) from exc
    for mesh in scene["meshes"]:
        if mesh["texture"]:
            mesh["textureUrl"] = f"/preview/dressed/{token}/texture/{quote(mesh['texture'])}.png"
    return JSONResponse(scene, headers=PREVIEW_HEADERS)


@app.get("/preview/dressed/{token}.png")
def preview_dressed_still(token: str):
    key, model = _dressed(token)
    try:
        data = preview.still_png(key, model)
    except preview.PreviewError as exc:
        raise HTTPException(422, str(exc)) from exc
    return Response(data, media_type="image/png", headers=PREVIEW_HEADERS)


@app.get("/preview/dressed/{token}/texture/{name}.png")
def preview_dressed_texture(token: str, name: str):
    key, model = _dressed(token)
    try:
        data = preview.texture_png(key, model, name)
    except preview.PreviewError as exc:
        raise HTTPException(404, str(exc)) from exc
    return Response(data, media_type="image/png", headers=PREVIEW_HEADERS)


@app.get("/preview/gba-screen.png")
def preview_gba_screen(colour: str = "keep", brightness: int = 100):
    try:
        data = preview.gba_screen_png(colour, brightness)
    except preview.PreviewError as exc:
        raise HTTPException(400, str(exc)) from exc
    return Response(data, media_type="image/png", headers={"Cache-Control": "public, max-age=86400"})


# --- build ---------------------------------------------------------------------------------------


async def _read(up: UploadFile | None, limit: int | None = None) -> Upload | None:
    """An uploaded file, read up to one byte past ``limit`` (default: the 8 MiB for pictures, patches
    and sounds), so an oversized one is refused by the size check without being held in memory."""
    if up is None or not up.filename:
        return None
    return Upload(up.filename, await up.read((limit or settings.max_aux_bytes) + 1))


def _result_context(
    request: Request, name: str, saved: str | None, cia: bytes, log: str, form, rom_name: str = ""
) -> dict:
    v = _values(form)
    system = vc.SYSTEM_BY_SUFFIX.get(Path(rom_name).suffix.lower(), "gba")
    frame = _colour(v["frame_pick"], v["frame_colour"], ui.FRAMES) if form.get("frame_pick") else ""
    cart = _colour(v["cart_pick"], v["cart_colour"], ui.CARTS) if form.get("cart_pick") else ""
    if not form.get("frame_pick") and form.get("use_frame_colour"):
        frame = v["frame_colour"]
    if not form.get("cart_pick") and form.get("use_cart_colour"):
        cart = v["cart_colour"]
    model = models.get(v["banner_model"]) if v["banner_model"] else models.default_for(system)
    used_vc = "vcinject" in log.lower() or (model is not None and "Banner model:" in log)
    still = _model_urls(model.id, _look_query(system, frame, cart))[0] if model and used_vc else None
    chips = []
    if model and used_vc:
        chips.append(f"Model: {model.name}")
    for label, colour, presets in (("Frame", frame, ui.FRAMES), ("Cartridge", cart, ui.CARTS)):
        if colour:
            found = ui.swatch(colour, presets)
            chips.append(f"{label}: {found.name if found else colour}")
    if form.get("sound") is not None and getattr(form.get("sound"), "filename", ""):
        chips.append(f"Sound from {v['sound_start'] or '0'} s")
    if system in ("gba", "gb", "gbc"):
        gba_names = {k: n for k, n, _d in ui.GBA_COLOURS}
        if v["gba_colour"] != "keep":
            chips.append(f"Screen: {gba_names[v['gba_colour']]} · {v['gba_brightness']}%")
        if v["ghosting"] != "keep":
            chips.append(f"Ghosting: {dict(ui.GHOSTING)[v['ghosting']]}")
        if v["lid"] != "keep":
            chips.append(f"Lid: {dict(ui.LIDS)[v['lid']].replace('…', '')}")
        if v["sleep_patch"]:
            chips.append("Sleep patch")
    fixed = next(
        (line for line in log.splitlines() if line.startswith(("Fixed the banner", "The banner's plate"))), ""
    )
    rebuild_query = _form_query(v, v["lid_buttons"], [f for f in FLAGS if v[f]])
    return {
        "name": name,
        "saved": saved,
        "saved_at": str(builds.folder() / saved) if saved else "",
        "output_dir": bool(saved),
        "size_mib": f"{len(cia) / (1024 * 1024):.1f}",
        "install_url": builds.url(str(request.base_url), name),
        "log": log,
        "system_name": vc.SYSTEM_NAMES.get(system, system),
        "title": v["title"] or Path(name).stem,
        "still": still,
        "chips": chips,
        "fixed": fixed,
        "rebuild": "/?" + rebuild_query,
        "recent": builds.recent(),
    }


@app.post("/build")
async def build(
    request: Request,
    rom: UploadFile | None = File(None),
    patch: UploadFile | None = File(None),
    icon: UploadFile | None = File(None),
    banner: UploadFile | None = File(None),
    sound: UploadFile | None = File(None),
    title: str = Form(""),
    publisher: str = Form(""),
    mode: str = Form("vc"),
    save: str = Form("auto"),
    rtc: str = Form("auto"),
    engine: str = Form("auto"),
    nes_emulator: str = Form("auto"),
    vc_palette: str = Form("keep"),
    vc_palette_custom: str = Form(""),
    vc_blur: str = Form("keep"),
    vc_dark: str = Form("keep"),
    nes_clip: str = Form(""),
    fw_buttons: str = Form("keep"),
    fw_buttons_custom: str = Form(""),
    fw_settings: str = Form(""),
    fw_core: str = Form(""),
    fw_border: UploadFile | None = File(None),
    fw_bottom: UploadFile | None = File(None),
    gb_patch: UploadFile | None = File(None),
    logo: UploadFile | None = File(None),
    long_title: str = Form(""),
    released: str = Form(""),
    plate_lang: str = Form("en"),
    title_id: str = Form(""),
    product_code: str = Form(""),
    online: str = Form(""),
    banner_model: str = Form(""),
    frame_pick: str = Form(""),  # the build page's swatches: keep, a preset, or custom
    cart_pick: str = Form(""),
    frame_colour: str = Form(""),
    use_frame_colour: str = Form(""),
    cart_colour: str = Form(""),
    use_cart_colour: str = Form(""),
    sound_start: str = Form(""),
    gba_colour: str = Form("keep"),
    gba_brightness: str = Form("100"),
    ghosting: str = Form("keep"),
    lid: str = Form("keep"),
    lid_custom: str = Form(""),
    lid_buttons: list[str] = Form(default_factory=list),
    sleep_patch: str = Form(""),
    sleep_combo: str = Form(gba_sleep.DEFAULT_SLEEP),
    wake_combo: str = Form(gba_sleep.DEFAULT_WAKE),
    reset_combo: str = Form(gba_sleep.DEFAULT_RESET),  # sent empty = no reset combo
    version: str = Form(""),
    hide_activity: str = Form(""),
    banner_art: str = Form(""),
    icon_art: str = Form(""),
    logo_art: str = Form(""),
    plate_style: str = Form("text"),
    icon_fit_: str = Form("crop", alias="icon_fit"),
    icon_frame: str = Form("vc"),
    banner_fit_: str = Form("crop", alias="banner_fit"),
    banner_x: str = Form("0"),
    banner_y: str = Form("0"),
    plate_title: str = Form(""),
    plate_subtitle: str = Form(""),
    project: str = Form(""),  # a library project: files not chosen afresh come from it
    keep_project: str = Form(""),  # save (or update) the project in the library
):
    # Swatches when the page sent them; otherwise (scripts, older pages) a colour picker always
    # sends a colour and the tick box says whether to use it.
    frame = (
        _colour(frame_pick, frame_colour, ui.FRAMES)
        if frame_pick
        else (frame_colour if use_frame_colour else "")
    )
    cart = (
        _colour(cart_pick, cart_colour, ui.CARTS) if cart_pick else (cart_colour if use_cart_colour else "")
    )
    if lid == "custom" and not lid_custom.strip():
        lid_custom = "+".join(b for b in lid_buttons if b in ui.LID_BUTTONS)
    form = await request.form()
    stored = await run_in_threadpool(library.files, project) if project else {}
    ups = {
        "rom": await _read(rom, settings.max_rom_bytes),
        "patch": await _read(patch),
        "icon": await _read(icon),
        "banner": await _read(banner),
        "sound": await _read(sound),
        "fw_border": await _read(fw_border),
        "fw_bottom": await _read(fw_bottom),
        "gb_patch": await _read(gb_patch),
        "logo": await _read(logo),
    }
    use = {slot: ups[slot] or stored.get(slot) for slot in ups}
    try:
        for slot, ref in (("banner", banner_art), ("icon", icon_art), ("logo", logo_art)):
            if ref and not ups[slot]:  # a file chosen now wins; a picked picture beats a stored file
                try:
                    data = await run_in_threadpool(artwork.fetch, ref)
                except artwork.ArtError as exc:
                    raise BuildError(f"The chosen {slot} picture: {exc}") from exc
                use[slot] = Upload(f"{slot}.png", data)
        rom_up = use["rom"]
        if rom_up is None:
            raise BuildError("Choose a ROM.")
        stem, cia, log = await run_in_threadpool(
            build_cia,
            rom_up,
            Options(
                title.strip(),
                publisher.strip(),
                mode,
                save,
                rtc,
                engine=engine,
                nes_emulator=nes_emulator,
                vc_palette=vc_palette,
                vc_palette_custom=vc_palette_custom,
                vc_blur=vc_blur,
                vc_dark=vc_dark,
                nes_clip=nes_clip,
                fw_buttons=fw_buttons,
                fw_buttons_custom=fw_buttons_custom.strip(),
                fw_settings=fw_settings,
                fw_core=fw_core,
                fw_border=(use["fw_border"] or Upload("", b"")).data,
                fw_bottom=(use["fw_bottom"] or Upload("", b"")).data,
                long_title=long_title.strip(),
                released=released.strip(),
                plate_lang=plate_lang,
                title_id=title_id.strip(),
                product_code=product_code.strip(),
                online=bool(online),
                banner_model=banner_model.strip(),
                frame_colour=frame.strip(),
                cart_colour=cart.strip(),
                sound_start=sound_start.strip(),
                gba_colour=gba_colour,
                gba_brightness=gba_brightness.strip(),
                ghosting=ghosting,
                lid=lid,
                lid_custom=lid_custom.strip(),
                sleep_patch=bool(sleep_patch),
                sleep_combo=sleep_combo.strip() or gba_sleep.DEFAULT_SLEEP,
                wake_combo=wake_combo.strip() or gba_sleep.DEFAULT_WAKE,
                reset_combo=reset_combo.strip(),
                version=version.strip(),
                hide_activity=bool(hide_activity),
                icon_fit=icon_fit_,
                icon_frame=icon_frame != "none",
                banner_fit=banner_fit_,
                banner_x=_offset(banner_x),
                banner_y=_offset(banner_y),
                plate_title=plate_title.strip(),
                plate_subtitle=plate_subtitle.strip(),
                gb_patch=(use["gb_patch"] or Upload("", b"")).data,
                plate_style=plate_style,
                plate_logo=(use["logo"] or Upload("", b"")).data,
            ),
            use["patch"],
            use["icon"],
            use["banner"],
            use["sound"],
        )
        saved = await run_in_threadpool(save_output, stem, cia)
    except BuildError as exc:
        context = await run_in_threadpool(_form_context, str(exc), form)
        context["project"] = await run_in_threadpool(library.load, project) if project else None
        return _page(request, "index.html", context, status_code=400, active="build")
    kept_as, library_note = project if library.PID.fullmatch(project) else "", ""
    if keep_project:
        v = _values(form)
        system = vc.SYSTEM_BY_SUFFIX.get(Path(rom_up.name).suffix.lower(), "gba")
        flags = [f for f in FLAGS if v[f]]
        try:
            kept_as = await run_in_threadpool(
                library.save,
                project,
                v["title"] or Path(rom_up.name).stem,
                system,
                {k: v[k] for k in FORM_DEFAULTS},
                v["lid_buttons"],
                flags,
                ups,
            )
            library_note = "Saved in the library."
        except library.LibraryError as exc:
            library_note = str(exc)
    if "text/html" not in request.headers.get("accept", ""):  # scripts and curl get the file itself
        headers = {"Content-Disposition": f'attachment; filename="{stem}.cia"'}
        if saved:
            headers["X-Saved-As"] = saved
        return Response(cia, media_type="application/octet-stream", headers=headers)
    # Browsers get a page with a Download button and a QR code for FBI's Remote Install.
    name = saved or await run_in_threadpool(builds.keep, stem, cia)
    if name is None:  # nowhere to keep it: hand the file over straight away
        headers = {"Content-Disposition": f'attachment; filename="{stem}.cia"'}
        return Response(cia, media_type="application/octet-stream", headers=headers)
    context = await run_in_threadpool(_result_context, request, name, saved, cia, log, form, rom_up.name)
    context["library_note"] = library_note
    context["library_id"] = kept_as
    return _page(request, "result.html", context, active="build")


@app.get("/art/find")
def art_find(system: str = "", rom: str = "", title: str = "", crc: str = "", project: str = ""):
    """Pictures for the game: RetroManager's, else libretro's by the ROM's checksum (see nsui.artwork)."""
    if system not in vc.SYSTEM_NAMES:
        raise HTTPException(400, "Unknown console.")
    if project and not crc:
        stored = library.files(project).get("rom")
        if stored is not None:
            rom = rom or stored.name
            crc = artwork.crc_of(system, stored.data)
    found = artwork.find(system, rom[:200], title[:120], crc[:8])
    return JSONResponse(found.to_dict(), headers={"Cache-Control": "no-store"})


@app.get("/art/image")
def art_image(ref: str):
    try:
        png = artwork.thumbnail(ref)
    except artwork.ArtError as exc:
        raise HTTPException(404, str(exc)) from exc
    return Response(png, media_type="image/png", headers={"Cache-Control": "private, max-age=3600"})


@app.get("/library", response_class=HTMLResponse)
def library_page(request: Request, removed: str = "", error: str = ""):
    """Saved projects, newest first: open one to rebuild it, or delete it."""
    rows = []
    for p in library.all_projects():
        rows.append(
            {
                "id": p.id,
                "title": p.title,
                "system": vc.SYSTEM_NAMES.get(p.system, p.system),
                "rom": p.files.get("rom", ""),
                "extras": [s.replace("fw_", "").replace("_", " ") for s in p.files if s != "rom"],
                "when": p.when,
                "open": "/?" + _form_query(p.values, p.lid_buttons, p.flags, p.id),
            }
        )
    context = {
        "items": rows,
        "folder": str(library.folder()),
        "removed": removed[:120] if removed else "",
        "error": error == "1",
    }
    return _page(request, "library.html", context, active="library")


@app.post("/library/{pid}/delete")
def library_delete(pid: str):
    project = library.load(pid)
    if project is None:
        raise HTTPException(404, "No such project.")
    if not library.remove(pid):
        return RedirectResponse("/library?error=1", status_code=303)
    return RedirectResponse("/library?" + urlencode({"removed": project.title}), status_code=303)


@app.get("/builds", response_class=HTMLResponse)
def builds_page(request: Request, removed: str = "", error: str = ""):
    """Every build kept on the server, newest first: download, FBI QR code, delete."""
    context = {
        "items": builds.recent(limit=500),
        "folder": str(builds.folder()),
        "output_dir": bool(settings.output_dir),
        "keep": builds.KEEP,
        "removed": removed if builds.NAME.fullmatch(removed) else "",
        "error": error == "1",
    }
    return _page(request, "builds.html", context, active="builds")


@app.post("/builds/{name}/delete")
def builds_delete(name: str):
    if builds.find(name) is None:
        raise HTTPException(404, "No such build.")
    ok = builds.remove(name)
    target = f"/builds?removed={quote(name)}" if ok else "/builds?error=1"
    return RedirectResponse(target, status_code=303)


@app.api_route("/builds/{name}", methods=["GET", "HEAD"])
def download(name: str):
    path = builds.find(name)
    if path is None:
        raise HTTPException(404, "No such build.")
    return FileResponse(path, media_type="application/octet-stream", filename=name)


@app.get("/qr/{name}")
def qr(request: Request, name: str):
    """The FBI Remote Install QR code for a kept build."""
    if builds.find(name) is None:
        raise HTTPException(404, "No such build.")
    svg = builds.qr_svg(builds.url(str(request.base_url), name))
    return Response(svg, media_type="image/svg+xml", headers={"Cache-Control": "no-store"})


@app.get("/fix", response_class=HTMLResponse)
def fix_page(request: Request):
    return _page(request, "fix.html", {}, active="fix")


def _fix_upload(name: str, data: bytes) -> tuple[bytes, banner_fix.FixReport]:
    if not name.lower().endswith(".cia"):
        raise BuildError("Choose a .cia file.")
    if not data or len(data) > settings.max_cia_bytes:
        raise BuildError(f"The .cia is empty or larger than {settings.max_cia_bytes // (1024 * 1024)} MiB.")
    try:
        return banner_fix.fix_cia(data)
    except (CiaError, banner_fix.BannerError) as exc:
        raise BuildError(str(exc)) from exc


@app.post("/fix")
async def fix(request: Request, cia: UploadFile = File(...)):
    name = cia.filename or ""
    try:
        fixed, report = await run_in_threadpool(_fix_upload, name, await cia.read(settings.max_cia_bytes + 1))
    except BuildError as exc:
        return _page(request, "fix.html", {"error": str(exc)}, status_code=400, active="fix")
    if not report.changed:
        return _page(request, "fix.html", {"message": report.summary()}, active="fix")
    headers = {
        "Content-Disposition": f'attachment; filename="{safe_stem(name)}.cia"',
        "X-Banner-Fix": report.summary(),
    }
    return Response(fixed, media_type="application/octet-stream", headers=headers)
