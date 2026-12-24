"""Which textures of a 3D banner model hold the game's picture and the plate's text, and writing them.

vcinject expects the screen in ``COMMON1`` and the plate in ``COMMON2``, as Nintendo's Virtual Console
banners have them. Models made with other tools name them differently: the plate may be ``TitlePlate``,
a per-language ``EUR_EN2`` or even ``COMMON1``, and the screen a red placeholder in ``COMMON2``. These
helpers find them by shape and content so builds and previews dress every model the same way.
"""

from __future__ import annotations

from PIL import Image

from nsui import cgfx as own_cgfx
from nsui import texture

SCREEN = "COMMON1"
PLATE = "COMMON2"
_RED_SHARE = 0.15  # the red placeholder screen of injector-made models covers at least this much


def _vc():
    from vcinject import cgfx as vc_cgfx

    return vc_cgfx


def _is_plate_shape(w: int, h: int) -> bool:
    return w >= 128 and h >= 32 and w == 4 * h


def plate_texture(data: bytes) -> str | None:
    """The plate texture of one CGFX model (shared or one language's), or None."""
    shapes = {n: (t.width, t.height) for n, t in _vc().textures(data).items()}
    plates = [n for n, (w, h) in shapes.items() if _is_plate_shape(w, h)]
    for preferred in (PLATE, "TitlePlate"):
        if preferred in plates:
            return preferred
    return sorted(plates)[0] if plates else None


def red_box(img: Image.Image) -> tuple[int, int, int, int] | None:
    """Where an injector-made model's red placeholder screen is (left, top, right, bottom), if any: a
    solid pure-red rectangle covering a good part of the texture."""
    rgb = img.convert("RGB")
    mask = rgb.point(lambda v: 0).convert("L")
    get = getattr(rgb, "get_flattened_data", None) or rgb.getdata
    mask.putdata([255 if r > 200 and g < 60 and b < 60 else 0 for r, g, b in get()])
    box = mask.getbbox()
    if box is None:
        return None
    left, top, right, bottom = box
    area = (right - left) * (bottom - top)
    if area < _RED_SHARE * rgb.width * rgb.height:
        return None
    hist = mask.crop(box).histogram()
    if hist[255] < 0.9 * area:
        return None  # red bits here and there, not a screen
    return box


def place(template: Image.Image, picture: Image.Image, system: str) -> Image.Image:
    """The screen texture with the game's picture on it: into the red placeholder when there is one,
    else where vcinject puts it."""
    from vcinject import vcbanner

    box = red_box(template)
    if box is None:
        return vcbanner.compose_screen(template, picture, system)
    left, top, right, bottom = box
    fitted = vcbanner._crop_aspect(picture.convert("RGB"), (right - left) / (bottom - top))
    out = template.convert("RGBA").copy()
    out.paste(fitted.resize((right - left, bottom - top), Image.LANCZOS), (left, top))
    return out


def screen_textures(data: bytes, shared: bool = True) -> list[str]:
    """The texture(s) the game's picture goes on: square textures that are an injector's red placeholder
    screen; failing that, in the shared model, ``COMMON1`` (Nintendo's layout)."""
    vc = _vc()
    found = vc.textures(data)
    names = []
    for name, t in sorted(found.items()):
        if t.width != t.height or t.width < 64 or "env" in name.lower():
            continue
        try:
            img = vc.decode_texture(data, t)
        except Exception:  # noqa: BLE001, S112 - a format vcinject can't read isn't a screen we can write
            continue
        if red_box(img) is not None:
            names.append(name)
    if names:
        return names
    tex = found.get(SCREEN)
    if shared and tex is not None and tex.width == tex.height and not _is_plate_shape(tex.width, tex.height):
        return [SCREEN]
    return []


def decode(data: bytes, name: str) -> Image.Image:
    vc = _vc()
    return vc.decode_texture(data, vc.textures(data)[name]).convert("RGBA")


def put(data: bytes, name: str, img: Image.Image) -> bytes:
    """``data`` with texture ``name`` replaced by ``img`` (mipmaps remade). vcinject writes the plain
    formats; ETC1/ETC1A4, which it can't, are encoded here."""
    vc = _vc()
    try:
        return vc.replace_texture(data, name, img)
    except Exception:  # noqa: BLE001, S110 - vcinject can't write this format: do it ourselves
        pass
    tex = next((t for t in own_cgfx.textures(data) if t.name == name), None)
    if tex is None or tex.fmt not in texture.SUPPORTED:
        return data
    rgba = img.convert("RGBA")
    if rgba.size != (tex.width, tex.height):
        rgba = rgba.resize((tex.width, tex.height), Image.LANCZOS)
    get = getattr(rgba, "get_flattened_data", None) or rgba.getdata
    px = [tuple(p) for p in get()]
    encoded = texture.encode_with_mipmaps(px, tex.fmt, tex.width, tex.height, tex.levels)
    if len(encoded) != tex.size:
        return data
    return data[: tex.data_at] + encoded + data[tex.data_at + tex.size :]


# --- the game's logo on the plate --------------------------------------------------------------------

PLATE_STYLES = ("text", "logo", "logo_only")  # title text (vcinject's), logo + second line, logo alone


def _grey_logo(logo: Image.Image) -> Image.Image:
    """The logo in grey with a dark outline, cropped to what's visible: the plate texture is grey (LA8),
    and the outline keeps white or pale logos readable on the light plate."""
    from PIL import ImageFilter

    rgba = logo.convert("RGBA")
    box = rgba.getchannel("A").point(lambda a: 255 if a > 16 else 0).getbbox()
    if box:
        rgba = rgba.crop(box)
    alpha = rgba.getchannel("A")
    grey = rgba.convert("L").point(lambda v: 30 + v * 200 // 255)
    out = Image.new("RGBA", rgba.size, (0, 0, 0, 0))
    edge = alpha.filter(ImageFilter.MaxFilter(3))
    out.paste(Image.new("RGBA", rgba.size, (35, 35, 35, 255)), (0, 0), edge)
    out.paste(Image.merge("RGBA", (grey, grey, grey, alpha)), (0, 0), alpha)
    return out


def _fit_into(img: Image.Image, width: int, height: int) -> Image.Image:
    scale = min(width / img.width, height / img.height)
    size = (max(1, round(img.width * scale)), max(1, round(img.height * scale)))
    return img.resize(size, Image.LANCZOS)


def logo_plate(template: Image.Image, logo: Image.Image, subtitle: str, style: str) -> Image.Image:
    """The plate texture with the game's logo: in place of the title (``logo``, the second line kept
    under it) or standing alone where the plate was (``logo_only``: the rest made see-through)."""
    from PIL import ImageDraw
    from vcinject import vcbanner

    mark = _grey_logo(logo)
    w, h = template.size
    if style == "logo_only":
        out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        fitted = _fit_into(mark, w - 4, h - 4)  # a clear border: the plate's edges sample it
        out.paste(fitted, ((w - fitted.width) // 2, (h - fitted.height) // 2), fitted)
        return out
    plate = template.convert("LA").convert("RGBA")
    layout = vcbanner._layout(plate)
    px = plate.load()
    for y in layout.rows:  # erase the old text with the plate's own background, as vcinject does
        bg = px[layout.text_left, y]
        for x in range(layout.text_left, layout.text_right + 1):
            px[x, y] = bg
    top, bottom = min(layout.rows), max(layout.rows)
    width = layout.text_right - layout.text_left - 6
    draw = ImageDraw.Draw(plate)
    sub_font = vcbanner._fit(draw, subtitle, width, 12, 8) if subtitle else None
    sub_height = sub_font.size + 3 if sub_font else 0
    fitted = _fit_into(mark, width, bottom - top + 1 - sub_height - 2)
    block = fitted.height + sub_height
    y = top + (bottom - top + 1 - block) // 2
    x = layout.text_left + 3 + (width - fitted.width) // 2
    plate.paste(fitted, (x, y), fitted)
    if sub_font:
        centre = (layout.text_left + layout.text_right) / 2
        draw.text(
            (centre, y + fitted.height + sub_height / 2 + 1),
            subtitle,
            font=sub_font,
            fill=(40, 40, 40, 255),
            anchor="mm",
        )
    return plate
