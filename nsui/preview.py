"""Pictures and data for the previews on the build, results and Templates pages.

Everything is made from the user's own installed banner models at request time; nothing here ships
artwork. The browser draws the turning 3D banner from ``scene()`` and ``texture_png()``; without
JavaScript the page shows ``still_png()``, the same model drawn here by a small software renderer.
The GBA screen previews use a made-up test picture.
"""

from __future__ import annotations

import math
import threading
from collections import OrderedDict

from nsui import banner_look, cgfx, cgfx_mesh, gba_footer, lz11, png, texture
from nsui import cbmd as cbmd_format

RGB = tuple[int, int, int]
_CACHE: OrderedDict[tuple, object] = OrderedDict()
_LOCK = threading.Lock()
CACHE_SIZE = 48


class PreviewError(ValueError):
    pass


def _cached(key: tuple, make):
    with _LOCK:
        if key in _CACHE:
            _CACHE.move_to_end(key)
            return _CACHE[key]
    value = make()
    with _LOCK:
        _CACHE[key] = value
        while len(_CACHE) > CACHE_SIZE:
            _CACHE.popitem(last=False)
    return value


def clear_cache() -> None:
    with _LOCK:
        _CACHE.clear()


def model_of(banner: bytes) -> bytes:
    """The shared CGFX model of a CBMD banner."""
    try:
        return lz11.decompress(cbmd_format.parse(banner).common)
    except (cbmd_format.BannerError, lz11.LZ11Error) as exc:
        raise PreviewError(f"Not a banner this can read ({exc}).") from exc


def recoloured(key: str, model: bytes, system: str, frame: RGB | None, cart: RGB | None) -> bytes:
    """The model with the chosen colours, as the build would make it."""
    if frame is None and cart is None:
        return model

    def make() -> bytes:
        pixels: dict = {}
        try:
            out = banner_look.recolour_model(model, system, frame, cart, pixels)[0]
        except (cgfx.CgfxError, texture.TextureError):
            return model
        return Recoloured(out, pixels)  # no ETC1 encoding: the preview only needs the pixels

    return _cached(("look", key, system, frame, cart), make)


def meshes(key: str, model: bytes) -> list[cgfx_mesh.Mesh]:
    def make():
        try:
            out = cgfx_mesh.meshes(model)
            for extra in getattr(model, "extras", ()):
                try:
                    out = out + cgfx_mesh.meshes(extra)
                except cgfx.CgfxError:
                    pass  # a language part with textures only: the shared model draws its plate
            return out
        except cgfx.CgfxError as exc:
            raise PreviewError(str(exc)) from exc

    return _cached(("mesh", key), make)


def _bounds(ms: list[cgfx_mesh.Mesh]) -> tuple[list[float], list[float]]:
    lo, hi = [math.inf] * 3, [-math.inf] * 3
    for m in ms:
        for k in range(3):
            axis = m.positions[k::3]
            lo[k], hi[k] = min(lo[k], *axis), max(hi[k], *axis)
    return lo, hi


def scene(key: str, model: bytes) -> dict:
    """What the browser's viewer draws: meshes in world space plus the texture each one uses."""
    ms = meshes(key, model)
    if not ms:
        raise PreviewError("The banner model has no shapes to show.")
    lo, hi = _bounds(ms)
    return {
        "bounds": [lo, hi],
        "meshes": [
            {
                "texture": m.texture,
                "colour": list(m.colour),
                "wrap": list(m.wrap),
                "positions": [round(v, 4) for v in m.positions],
                "normals": [round(v, 3) for v in m.normals],
                "uvs": [round(v, 4) for v in m.uvs],
                "indices": m.indices,
            }
            for m in ms
        ],
    }


class Recoloured(bytes):
    """A model whose changed textures are kept as pixels (``pixels``: {name: (px, width, height)}).
    ``extras``: more CGFX models drawn with it (a language's plate)."""

    def __new__(cls, data: bytes, pixels: dict, extras: tuple = ()):
        obj = super().__new__(cls, data)
        obj.pixels = pixels
        obj.extras = tuple(extras)
        return obj


def _decoded(model: bytes, name: str) -> tuple[list, int, int] | None:
    for t in cgfx.textures(model):
        if t.name == name:
            if t.fmt not in texture.SUPPORTED:
                return None
            first = model[t.data_at : t.data_at + texture.level_size(t.fmt, t.width, t.height)]
            return texture.decode_level(first, t.fmt, t.width, t.height), t.width, t.height
    return None


def _texture_pixels(model: bytes, name: str) -> tuple[list, int, int]:
    done = getattr(model, "pixels", {}).get(name)
    if done is not None:
        return done
    # a language's part replaces the shared model's texture of the same name, as on the console
    for part in (*getattr(model, "extras", ()), model):
        found = _decoded(part, name)
        if found is not None:
            return found
    raise PreviewError("No such texture in the banner model.")


# --- the banner as the build would dress it: the game's picture and the plate's text -------------

PLATE_TEXTURE = "COMMON2"  # vcinject writes the plate text into this texture
SCREEN_TEXTURE = "COMMON1"  # and the game's picture into this one
_LANG_SLOT = {"en": 0, "fr": 1, "de": 2, "it": 3, "es": 4, "nl": 5, "pt": 6, "ru": 7, "ja": 8}


def _image(px: list, width: int, height: int):
    from PIL import Image

    img = Image.new("RGBA", (width, height))
    img.putdata([tuple(p) for p in px])
    return img


def _pixels(img) -> list:
    img = img.convert("RGBA")
    get = getattr(img, "get_flattened_data", None) or img.getdata
    return [tuple(p) for p in get()]


def _plate_model(banner: cbmd_format.Cbmd, lang: str) -> bytes | None:
    """The language's own plate model (most Virtual Console banners keep one per language)."""
    slots = [_LANG_SLOT.get(lang, 0), 0, *sorted(banner.regions)]
    for slot in slots:
        if slot in banner.regions:
            try:
                return lz11.decompress(banner.regions[slot])
            except lz11.LZ11Error:
                continue
    return None


def dressed(
    key: str,
    banner: bytes,
    system: str,
    frame: RGB | None,
    cart: RGB | None,
    picture=None,
    title: str = "",
    subtitle: str = "",
    lang: str = "en",
    logo=None,
    plate_style: str = "text",
) -> bytes:
    """The banner with the game's picture on its screen and the plate's text, then the colours: what a
    vcinject build makes, for the preview. ``picture``: a PIL image or None (the model's own). ``logo``
    with ``plate_style`` logo/logo_only puts the game's logo on the plate instead of the title."""

    def make() -> bytes:
        try:
            parsed = cbmd_format.parse(banner)
            model = lz11.decompress(parsed.common)
        except (cbmd_format.BannerError, lz11.LZ11Error) as exc:
            raise PreviewError(f"Not a banner this can read ({exc}).") from exc
        pixels: dict = {}
        plate = _plate_model(parsed, lang)
        try:
            from vcinject import vcbanner
        except ImportError:
            vcbanner = None
        if vcbanner is not None:
            from nsui import banner_parts

            parts = [(model, True)] + ([(plate, False)] if plate is not None else [])
            if picture is not None:
                rgb = picture.convert("RGB")
                for part, shared in parts:
                    for name in banner_parts.screen_textures(part, shared):
                        try:
                            composed = banner_parts.place(banner_parts.decode(part, name), rgb, system)
                        except Exception:  # noqa: BLE001, S112 - a screen vcinject can't place a picture on
                            continue
                        pixels[name] = (_pixels(composed), composed.width, composed.height)
            with_logo = logo is not None and plate_style in ("logo", "logo_only")
            if title or subtitle or with_logo:
                for part, _shared in parts:
                    name = banner_parts.plate_texture(part)
                    if name is None:
                        continue
                    try:
                        template = banner_parts.decode(part, name)
                        if with_logo:
                            drawn = banner_parts.logo_plate(template, logo, subtitle, plate_style)
                        else:
                            drawn = vcbanner.render_plate(template, title, subtitle)
                    except Exception:  # noqa: BLE001, S112 - not a plate vcinject can write on: as it is
                        continue
                    pixels[name] = (_pixels(drawn), drawn.width, drawn.height)
        try:
            out = banner_look.recolour_model(model, system, frame, cart, pixels)[0]
        except (cgfx.CgfxError, texture.TextureError):
            out = model
        return Recoloured(out, pixels, (plate,) if plate is not None else ())

    return _cached(("dressed", key), make)


def texture_png(key: str, model: bytes, name: str) -> bytes:
    """A texture as PNG, its first stored row (the bottom, v = 0) first, as WebGL expects."""

    def make() -> bytes:
        try:
            px, w, h = _texture_pixels(model, name)
        except (cgfx.CgfxError, texture.TextureError) as exc:
            raise PreviewError(str(exc)) from exc
        return png.encode(px, w, h)

    return _cached(("tex", key, name), make)


# --- the still picture ---------------------------------------------------------------------------

LIGHT = (0.35, 0.45, 0.82)


def _sampler(model: bytes, key: str, name: str | None):
    if name is None:
        return None
    try:
        return _cached(("px", key, name), lambda: _texture_pixels(model, name))
    except (PreviewError, cgfx.CgfxError, texture.TextureError):
        return None


def _wrap(t: float, mode: int) -> float:
    if mode == cgfx_mesh.REPEAT:
        return t - math.floor(t)
    if mode == cgfx_mesh.MIRROR:
        t = t % 2.0
        return 2.0 - t if t > 1.0 else t
    return min(max(t, 0.0), 0.9999)


def render(key: str, model: bytes, width: int = 320, height: int = 200, yaw: float = -0.38) -> bytes:
    """Draw the model at an angle into an RGBA picture (transparent background). Returns PNG bytes."""
    ms = meshes(key, model)
    if not ms:
        raise PreviewError("The banner model has no shapes to show.")
    lo, hi = _bounds(ms)
    centre = [(a + b) / 2 for a, b in zip(lo, hi, strict=True)]
    radius = max(math.dist(lo, hi) / 2, 1e-3)
    pitch = 0.18
    cy, sy, cp, sp = math.cos(yaw), math.sin(yaw), math.cos(pitch), math.sin(pitch)
    distance = radius * 2.25
    focal = min(width, height) * 1.25

    def project(x: float, y: float, z: float) -> tuple[float, float, float]:
        x, y, z = x - centre[0], y - centre[1], z - centre[2]
        x, z = cy * x + sy * z, -sy * x + cy * z
        y, z = cp * y - sp * z, sp * y + cp * z
        depth = distance - z
        return width / 2 + focal * x / depth, height / 2 - focal * y / depth, depth

    def turn(nx: float, ny: float, nz: float) -> tuple[float, float, float]:
        nx, nz = cy * nx + sy * nz, -sy * nx + cy * nz
        return nx, cp * ny - sp * nz, sp * ny + cp * nz

    zbuf = [math.inf] * (width * height)
    out = bytearray(width * height * 4)
    for m in ms:
        tex = _sampler(model, key, m.texture)
        pts = [project(*m.positions[i : i + 3]) for i in range(0, len(m.positions), 3)]
        shade = []
        for i in range(0, len(m.normals), 3):
            n = turn(*m.normals[i : i + 3])
            shade.append(0.62 + 0.38 * abs(sum(a * b for a, b in zip(n, LIGHT, strict=True))))
        uv = m.uvs
        for t in range(0, len(m.indices) - 2, 3):
            ia, ib, ic = m.indices[t : t + 3]
            (ax, ay, az), (bx, by, bz), (cx, cy2, cz) = pts[ia], pts[ib], pts[ic]
            area = (bx - ax) * (cy2 - ay) - (by - ay) * (cx - ax)
            if abs(area) < 1e-9:
                continue
            x0, x1 = max(int(min(ax, bx, cx)), 0), min(int(max(ax, bx, cx)) + 1, width - 1)
            y0, y1 = max(int(min(ay, by, cy2)), 0), min(int(max(ay, by, cy2)) + 1, height - 1)
            for py in range(y0, y1 + 1):
                fy = py + 0.5
                for px in range(x0, x1 + 1):
                    fx = px + 0.5
                    w0 = ((bx - fx) * (cy2 - fy) - (by - fy) * (cx - fx)) / area
                    w1 = ((cx - fx) * (ay - fy) - (cy2 - fy) * (ax - fx)) / area
                    w2 = 1.0 - w0 - w1
                    if w0 < 0 or w1 < 0 or w2 < 0:
                        continue
                    # perspective-correct weights
                    p0, p1, p2 = w0 / az, w1 / bz, w2 / cz
                    s = p0 + p1 + p2
                    depth = 1.0 / s
                    at = py * width + px
                    if depth >= zbuf[at]:
                        continue
                    p0, p1, p2 = p0 / s, p1 / s, p2 / s
                    if tex is not None:
                        tpx, tw, th = tex
                        u = p0 * uv[2 * ia] + p1 * uv[2 * ib] + p2 * uv[2 * ic]
                        v = p0 * uv[2 * ia + 1] + p1 * uv[2 * ib + 1] + p2 * uv[2 * ic + 1]
                        tx = int(_wrap(u, m.wrap[0]) * tw)
                        ty = int((1.0 - _wrap(v, m.wrap[1])) * th) % th
                        r, g, b, a = tpx[ty * tw + tx]
                    else:
                        r, g, b, a = m.colour
                    if a < 128:
                        continue
                    light = p0 * shade[ia] + p1 * shade[ib] + p2 * shade[ic]
                    zbuf[at] = depth
                    o = at * 4
                    out[o : o + 4] = bytes(
                        (min(255, int(r * light)), min(255, int(g * light)), min(255, int(b * light)), 255)
                    )
    return png.encode(bytes(out), width, height)


def still_png(key: str, model: bytes, width: int = 320, height: int = 200) -> bytes:
    return _cached(("still", key, width, height), lambda: render(key, model, width, height))


# --- the GBA screen ------------------------------------------------------------------------------

SCREEN_W, SCREEN_H = 120, 80  # half the GBA's 240 x 160


def _test_picture() -> list[RGB]:
    """A made-up scene: sky, sun, hills, ground and a strip of pure colours."""
    px: list[RGB] = []
    bars = [(248, 56, 56), (248, 200, 40), (64, 200, 88), (56, 136, 248), (168, 80, 232), (248, 248, 248)]
    for y in range(SCREEN_H):
        for x in range(SCREEN_W):
            if y >= SCREEN_H - 10:
                px.append(bars[x * len(bars) // SCREEN_W])
                continue
            hill = 46 + 7 * math.sin(x / 13.0) + 4 * math.sin(x / 5.0 + 1)
            far = 38 + 9 * math.sin(x / 21.0 + 2)
            if (x - 92) ** 2 + (y - 18) ** 2 < 90:
                px.append((252, 224, 96))
            elif y > hill:
                px.append((72, 168, 64) if (x // 6 + y // 6) % 2 else (88, 184, 72))
            elif y > far:
                px.append((96, 120, 176))
            else:
                t = y / SCREEN_H
                px.append((int(96 + 80 * t), int(160 + 60 * t), 248))
    return px


def gba_screen_png(colour: str, brightness: int) -> bytes:
    """The test picture as the console would show it with this colour mode and brightness."""
    if colour not in gba_footer.COLOURS:
        raise PreviewError("Unknown colour mode.")
    brightness = max(10, min(100, brightness))

    def make() -> bytes:
        curve = None if colour == "keep" else gba_footer.curve(colour, brightness)
        out = bytearray()
        for r, g, b in _test_picture():
            if curve is not None:
                r, g, b = curve[r * 3], curve[g * 3 + 1], curve[b * 3 + 2]
            out += bytes((r, g, b, 255))
        return png.encode(bytes(out), SCREEN_W, SCREEN_H)

    return _cached(("gba", colour, brightness), make)
