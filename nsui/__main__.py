"""``python -m nsui`` starts the web app.

``python -m nsui --vcinject-ext ARGS`` (or the frozen Windows exe with that first argument) runs vcinject
with the app's extras instead (nsui.vcinject_ext): a frozen exe has no ``-m``, so the app starts its
own exe this way for each build.
"""

import sys


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["--vcinject-ext"]:
        from nsui import vcinject_ext

        return vcinject_ext.main(argv[1:])
    import uvicorn

    from nsui.config import settings

    uvicorn.run("nsui.web:app", host=settings.host, port=settings.port, log_level="info")
    return 0


if __name__ == "__main__":
    sys.exit(main())
