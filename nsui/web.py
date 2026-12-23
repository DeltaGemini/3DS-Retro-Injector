from __future__ import annotations

import shutil
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from nsui import __version__, banner_fix, builds, forwarders, gba_sleep, vc, vc_config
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


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'; form-action 'self'"
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok", "version": __version__}


def _form_context(error: str | None = None) -> dict:
    return {
        "modes": MODES,
        "saves": SAVES,
        "rtcs": RTCS,
        "langs": vc.PLATE_LANGS,
        "rom_exts": list(vc.SYSTEM_BY_SUFFIX),
        "sox": shutil.which("sox") is not None,
        "palettes": vc_config.PALETTE_NAMES,
        "error": error,
    }


@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    return templates.TemplateResponse(request, "index.html", _form_context())


def _templates_context(message: str | None = None, error: str | None = None) -> dict:
    rows = vc.info()
    return {
        "rows": rows,
        "ready": vc.readiness(rows),
        "names": vc.SYSTEM_NAMES,
        "kinds": vc.DONOR_KINDS,
        "consoles": forwarders.CONSOLES,
        "message": message,
        "error": error,
    }


@app.get("/templates", response_class=HTMLResponse)
async def templates_page(request: Request):
    from starlette.concurrency import run_in_threadpool

    return templates.TemplateResponse(request, "templates.html", await run_in_threadpool(_templates_context))


@app.post("/templates", response_class=HTMLResponse)
async def templates_add(
    request: Request,
    kind: str = Form(...),
    system: str = Form(""),
    files: list[UploadFile] = File(default_factory=list),
):
    from starlette.concurrency import run_in_threadpool

    try:
        uploads = [(f.filename or "", await f.read()) for f in files if f.filename]
        if kind == "derive":
            out = await run_in_threadpool(vc.derive_looks)
        else:
            out = await run_in_threadpool(vc.add_donors, kind, system, uploads)
        context = await run_in_threadpool(_templates_context, out or "Done.")
        return templates.TemplateResponse(request, "templates.html", context)
    except BuildError as exc:
        context = await run_in_threadpool(_templates_context, None, str(exc))
        return templates.TemplateResponse(request, "templates.html", context, status_code=400)


async def _read(up: UploadFile | None) -> Upload | None:
    if up is None or not up.filename:
        return None
    return Upload(up.filename, await up.read())


@app.post("/build")
async def build(
    request: Request,
    rom: UploadFile = File(...),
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
    long_title: str = Form(""),
    released: str = Form(""),
    plate_lang: str = Form("en"),
    title_id: str = Form(""),
    product_code: str = Form(""),
    online: str = Form(""),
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
    sleep_patch: str = Form(""),
    sleep_combo: str = Form(gba_sleep.DEFAULT_SLEEP),
    wake_combo: str = Form(gba_sleep.DEFAULT_WAKE),
    reset_combo: str = Form(gba_sleep.DEFAULT_RESET),  # sent empty = no reset combo
):
    from starlette.concurrency import run_in_threadpool

    try:
        rom_up = await _read(rom)
        if rom_up is None:
            raise BuildError("Choose a .gba ROM.")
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
                long_title=long_title.strip(),
                released=released.strip(),
                plate_lang=plate_lang,
                title_id=title_id.strip(),
                product_code=product_code.strip(),
                online=bool(online),
                # a colour picker always sends a colour; the tick box says whether to use it
                frame_colour=frame_colour.strip() if use_frame_colour else "",
                cart_colour=cart_colour.strip() if use_cart_colour else "",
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
            ),
            await _read(patch),
            await _read(icon),
            await _read(banner),
            await _read(sound),
        )
        saved = await run_in_threadpool(save_output, stem, cia)
    except BuildError as exc:
        return templates.TemplateResponse(request, "index.html", _form_context(str(exc)), status_code=400)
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
    return templates.TemplateResponse(
        request,
        "result.html",
        {
            "name": name,
            "saved": saved,
            "size_mib": f"{len(cia) / (1024 * 1024):.1f}",
            "install_url": builds.url(str(request.base_url), name),
            "log": log,
        },
    )


@app.get("/builds/{name}")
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
    return templates.TemplateResponse(request, "fix.html", {})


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
    from starlette.concurrency import run_in_threadpool

    name = cia.filename or ""
    try:
        fixed, report = await run_in_threadpool(_fix_upload, name, await cia.read())
    except BuildError as exc:
        return templates.TemplateResponse(request, "fix.html", {"error": str(exc)}, status_code=400)
    if not report.changed:
        return templates.TemplateResponse(request, "fix.html", {"message": report.summary()})
    headers = {
        "Content-Disposition": f'attachment; filename="{safe_stem(name)}.cia"',
        "X-Banner-Fix": report.summary(),
    }
    return Response(fixed, media_type="application/octet-stream", headers=headers)
