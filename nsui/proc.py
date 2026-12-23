"""Running the outside tools (gba2cia, vcinject, sox) the same way on Linux and Windows.

- Output is read as UTF-8 (bad bytes replaced), never in the Windows code page.
- On Windows no console window flashes up for each build.
- A tool setting that names a ``.py`` file runs it with this Python (the tests' stand-in tools, and a
  checkout's scripts), so nothing depends on shebang lines.
- Files are swapped in with ``replace``, which on Windows waits briefly while another handle (a
  download still being sent) has the old file open.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def command(tool: str) -> list[str]:
    """The argv start for a tool setting: ``[tool]``, or ``[python, tool]`` for a .py file."""
    return [sys.executable, tool] if tool.lower().endswith(".py") else [tool]


def run(args: list[str], timeout: float, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    """subprocess.run with captured UTF-8 text, no stdin and no console window. Raises like it."""
    return subprocess.run(  # noqa: S603 - fixed tools, never a shell
        args,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
        env=env,
        stdin=subprocess.DEVNULL,
        creationflags=NO_WINDOW if os.name == "nt" else 0,
    )


def child_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    """This process's environment for a Python child: UTF-8 output on every platform."""
    env = dict(os.environ)
    env.setdefault("PYTHONUTF8", "1")
    env.update(extra or {})
    return env


def workdir(prefix: str) -> tempfile.TemporaryDirectory:
    """A temporary folder whose clean-up never fails a request (Windows: a tool may still hold a file)."""
    return tempfile.TemporaryDirectory(prefix=prefix, ignore_cleanup_errors=True)


def replace(src: Path | str, dst: Path | str, tries: int = 10) -> None:
    """os.replace, retried for a second on Windows while the target is open elsewhere."""
    for attempt in range(tries):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if os.name != "nt" or attempt == tries - 1:
                raise
            time.sleep(0.1)
