"""How a picture becomes the 48 x 48 HOME Menu icon.

Both engines fill the square with the picture, cropping what doesn't fit: right for a title screen or
a logo, but a box cover loses most of itself. "Whole picture" instead fits all of it inside the square,
over a blurred, darkened copy of itself so the corners aren't empty. The result is square, so the
engine's own crop then changes nothing.
"""

from __future__ import annotations

import io

FITS = ("crop", "whole")
SIZE = 192  # the engines scale the icon down to 48 x 48 (and 24 x 24); a larger square keeps detail


class IconFitError(ValueError):
    pass


def whole(data: bytes, size: int = SIZE) -> bytes:
    """The whole picture inside a square, on a blurred and darkened backdrop of itself. Returns PNG."""
    from PIL import Image, ImageEnhance, ImageFilter, ImageOps

    try:
        with Image.open(io.BytesIO(data)) as img:
            img.load()
            picture = img.convert("RGBA")
    except Exception as exc:  # noqa: BLE001 - anything Pillow can't read
        raise IconFitError("The icon picture couldn't be read as an image.") from exc
    flat = Image.new("RGB", picture.size, (0, 0, 0))
    flat.paste(picture, mask=picture.getchannel("A"))
    backdrop = ImageOps.fit(flat, (size, size), Image.Resampling.LANCZOS)
    backdrop = backdrop.filter(ImageFilter.GaussianBlur(size / 16))
    backdrop = ImageEnhance.Brightness(backdrop).enhance(0.55)
    front = ImageOps.contain(picture, (size, size), Image.Resampling.LANCZOS)
    canvas = backdrop.convert("RGBA")
    canvas.alpha_composite(front, ((size - front.width) // 2, (size - front.height) // 2))
    out = io.BytesIO()
    canvas.convert("RGB").save(out, "PNG")
    return out.getvalue()
