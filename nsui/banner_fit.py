"""Where the game picture sits on the banner's screen.

The engines crop the banner picture to the console's screen shape from its middle. Here the owner can
move that crop (a title screen with the logo near the top, say), or keep the whole picture with black
bars. The result already has the screen's shape, so the engine's own crop changes nothing.
"""

from __future__ import annotations

import io

FITS = ("crop", "whole")
# The screen shape of each console's banner (width / height), as vcinject draws it.
ASPECT = {
    "gba": 240 / 160,
    "nes": 256 / 224,
    "snes": 256 / 224,
    "gb": 160 / 144,
    "gbc": 160 / 144,
    "gen": 320 / 224,
}
DEFAULT_ASPECT = 4 / 3
HEIGHT = 256  # pixels tall; the banner screen is far smaller, so detail survives


class BannerFitError(ValueError):
    pass


def needed(fit: str, x: int, y: int) -> bool:
    return fit != "crop" or bool(x) or bool(y)


def fit(data: bytes, system: str, how: str = "crop", x: int = 0, y: int = 0) -> bytes:
    """The picture in the console's screen shape. ``x``/``y`` (-100..100) move a crop from the
    middle towards the left/top (-100) or right/bottom (100). Returns PNG."""
    from PIL import Image, ImageOps

    if how not in FITS or not (-100 <= x <= 100 and -100 <= y <= 100):
        raise BannerFitError("Unknown banner picture position.")
    try:
        with Image.open(io.BytesIO(data)) as img:
            img.load()
            picture = img.convert("RGB")
    except Exception as exc:  # noqa: BLE001 - anything Pillow can't read
        raise BannerFitError("The banner picture couldn't be read as an image.") from exc
    aspect = ASPECT.get(system, DEFAULT_ASPECT)
    size = (round(HEIGHT * aspect), HEIGHT)
    if how == "whole":
        out = Image.new("RGB", size, (0, 0, 0))
        front = ImageOps.contain(picture, size, Image.Resampling.LANCZOS)
        out.paste(front, ((size[0] - front.width) // 2, (size[1] - front.height) // 2))
    else:
        out = ImageOps.fit(
            picture, size, Image.Resampling.LANCZOS, centering=((x + 100) / 200, (y + 100) / 200)
        )
    buf = io.BytesIO()
    out.save(buf, "PNG")
    return buf.getvalue()
