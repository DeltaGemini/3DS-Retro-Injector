from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from nsui import __version__, vc
from nsui.runner import MODES, RTCS, SAVES, Options, Upload, build_cia, save_output
from nsui.runner_errors import BuildError

HERE = Path(__file__).parent
app = FastAPI(title="NSUI", version=__version__, docs_url=None, redoc_url=None, openapi_url=None)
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
    long_title: str = Form(""),
    released: str = Form(""),
    plate_lang: str = Form("en"),
    title_id: str = Form(""),
    product_code: str = Form(""),
    online: str = Form(""),
):
    from starlette.concurrency import run_in_threadpool

    try:
        rom_up = await _read(rom)
        if rom_up is None:
            raise BuildError("Choose a .gba ROM.")
        stem, cia, _log = await run_in_threadpool(
            build_cia,
            rom_up,
            Options(
                title.strip(),
                publisher.strip(),
                mode,
                save,
                rtc,
                engine=engine,
                long_title=long_title.strip(),
                released=released.strip(),
                plate_lang=plate_lang,
                title_id=title_id.strip(),
                product_code=product_code.strip(),
                online=bool(online),
            ),
            await _read(patch),
            await _read(icon),
            await _read(banner),
            await _read(sound),
        )
        saved = await run_in_threadpool(save_output, stem, cia)
    except BuildError as exc:
        return templates.TemplateResponse(request, "index.html", _form_context(str(exc)), status_code=400)
    headers = {"Content-Disposition": f'attachment; filename="{stem}.cia"'}
    if saved:
        headers["X-Saved-As"] = saved
    return Response(cia, media_type="application/octet-stream", headers=headers)
