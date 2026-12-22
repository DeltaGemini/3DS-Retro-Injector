from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from nsui import __version__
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


@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    return templates.TemplateResponse(
        request, "index.html", {"modes": MODES, "saves": SAVES, "rtcs": RTCS, "error": None}
    )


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
):
    from starlette.concurrency import run_in_threadpool

    try:
        rom_up = await _read(rom)
        if rom_up is None:
            raise BuildError("Choose a .gba ROM.")
        stem, cia, _log = await run_in_threadpool(
            build_cia,
            rom_up,
            Options(title.strip(), publisher.strip(), mode, save, rtc),
            await _read(patch),
            await _read(icon),
            await _read(banner),
            await _read(sound),
        )
        saved = await run_in_threadpool(save_output, stem, cia)
    except BuildError as exc:
        return templates.TemplateResponse(
            request,
            "index.html",
            {"modes": MODES, "saves": SAVES, "rtcs": RTCS, "error": str(exc)},
            status_code=400,
        )
    headers = {"Content-Disposition": f'attachment; filename="{stem}.cia"'}
    if saved:
        headers["X-Saved-As"] = saved
    return Response(cia, media_type="application/octet-stream", headers=headers)
