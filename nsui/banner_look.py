"""Banner looks: recolour the 3D shell of a banner, and set its 3-second HOME Menu sound.

This runs on the finished banner, whichever engine built it, and only touches what it recognises.
The shapes come from the banner template you installed (your own VC title or inject); nothing is
bundled. What it recognises in the shared model:

* ``AGB_Mat0``: the Game Boy Advance console texture of 3D GBA banners -> console/frame colour
* materials whose name holds ``CART`` (the cartridge in that console) -> cartridge colour
* ``COMMON3``: the shell texture of Virtual Console-style banners. On Game Boy and Game Boy Color
  banners it is a cartridge -> cartridge colour; on the others it is the frame -> console/frame colour
* the ring round the game picture in ``COMMON1`` -> console/frame colour, when there is one: every
  opaque pixel next to a transparent one is the same colour, and that colour (grown through the pixels
  joined to it) is a thin part of the texture. Game Boy device faces and other artwork are left alone

Textures are recoloured with an overlay blend: the texture is turned to grey, its typical shade is
moved to the middle, and the colour is blended over it, so black and white stay put and the shading
(edges, logos pressed into the plastic) stays. Mipmaps are rebuilt from the recoloured image.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, field

from nsui import bcwav, cgfx, lz11, texture
from nsui import cbmd as cbmd_format

RGB = tuple[int, int, int]
CART_SYSTEMS = {"gb", "gbc"}
RING_TOLERANCE = 28
RING_SEED_SHARE = 0.95  # of the edge pixels must be the frame colour
RING_MAX_SHARE = 0.25  # of the visible texture, at most


class LookError(ValueError):
    pass


def parse_colour(text: str) -> RGB | None:
    """'#rrggbb' (or 'rrggbb') -> RGB; '' -> None."""
    text = text.strip()
    if not text:
        return None
    m = re.fullmatch(r"#?([0-9A-Fa-f]{6})", text)
    if not m:
        raise LookError("Colours must be written as #rrggbb.")
    v = int(m.group(1), 16)
    return v >> 16, v >> 8 & 255, v & 255


@dataclass
class Look:
    frame: RGB | None = None
    cart: RGB | None = None
    sound: bytes | None = None  # a ready BCWAV
    sound_note: str = ""

    @property
    def empty(self) -> bool:
        return self.frame is None and self.cart is None and self.sound is None


@dataclass
class LookReport:
    done: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)

    @property
    def changed(self) -> bool:
        return bool(self.done)

    def summary(self) -> str:
        parts = []
        if self.done:
            parts.append("Banner look: " + "; ".join(self.done) + ".")
        if self.missing:
            parts.append("Not applied: " + "; ".join(self.missing) + ".")
        return " ".join(parts)


# --- colour -------------------------------------------------------------------------------------


def _luma(p) -> float:
    return (p[0] * 0.299 + p[1] * 0.587 + p[2] * 0.114) / 255


def recolour(px: list, colour: RGB, mask: list[bool] | None = None) -> list:
    """Overlay ``colour`` onto the grey of each (masked, visible) pixel; alpha is kept."""
    chosen = [i for i, p in enumerate(px) if p[3] >= 128 and (mask is None or mask[i])]
    if not chosen:
        return px
    shades = sorted(_luma(px[i]) for i in chosen)
    typical = shades[len(shades) // 2]
    gamma = math.log(0.5) / math.log(typical) if 0.02 < typical < 0.98 else 1.0
    blend = [c / 255 for c in colour]
    out = list(px)
    for i in chosen:
        a = _luma(px[i]) ** gamma
        rgb = tuple(round(255 * (2 * a * b if a <= 0.5 else 1 - 2 * (1 - a) * (1 - b))) for b in blend)
        out[i] = (*rgb, px[i][3])
    return out


def ring_mask(px: list, width: int, height: int) -> list[bool] | None:
    """The frame round a picture: opaque pixels touching transparent ones, grown through the same colour."""
    opaque = [p[3] >= 128 for p in px]

    def near(i: int) -> list[int]:
        x, y = i % width, i // width
        out = []
        if x:
            out.append(i - 1)
        if x + 1 < width:
            out.append(i + 1)
        if y:
            out.append(i - width)
        if y + 1 < height:
            out.append(i + width)
        return out

    seeds = [i for i in range(len(px)) if opaque[i] and any(not opaque[j] for j in near(i))]
    if not seeds:
        return None
    ring, count = Counter(px[i][:3] for i in seeds).most_common(1)[0]
    if count < RING_SEED_SHARE * len(seeds):
        return None  # the edge is not one colour: a device face or artwork, not a frame

    def same(i: int) -> bool:
        return opaque[i] and all(abs(a - b) <= RING_TOLERANCE for a, b in zip(px[i][:3], ring, strict=True))

    mask = [False] * len(px)
    stack = [i for i in seeds if same(i)]
    for i in stack:
        mask[i] = True
    while stack:
        for j in near(stack.pop()):
            if not mask[j] and same(j):
                mask[j] = True
                stack.append(j)
    if sum(mask) > RING_MAX_SHARE * sum(opaque):
        return None  # too much of the texture: not a thin frame
    return mask


def _repaint(
    model: bytearray, tex: cgfx.Texture, colour: RGB, ring: bool = False, pixels: dict | None = None
) -> bool:
    """Recolour one texture in ``model``. With ``pixels`` (previews), the recoloured pixels go there as
    {name: (px, width, height)} and the slow ETC1 encoding is skipped; ``model`` stays as it is."""
    if tex.fmt not in texture.SUPPORTED:
        return False
    if texture.levels_size(tex.fmt, tex.width, tex.height, tex.levels) != tex.size:
        return False
    if pixels is not None and tex.name in pixels:
        px = pixels[tex.name][0]  # already changed for the preview (the game's picture): colour that
    else:
        first = bytes(model[tex.data_at : tex.data_at + texture.level_size(tex.fmt, tex.width, tex.height)])
        px = texture.decode_level(first, tex.fmt, tex.width, tex.height)
    mask = None
    if ring:
        mask = ring_mask(px, tex.width, tex.height)
        if mask is None:
            return False
    px = recolour(px, colour, mask)
    if pixels is not None:
        pixels[tex.name] = (px, tex.width, tex.height)
        return True
    model[tex.data_at : tex.data_at + tex.size] = texture.encode_with_mipmaps(
        px, tex.fmt, tex.width, tex.height, tex.levels
    )
    return True


def _hex(c: RGB) -> str:
    return "#{:02x}{:02x}{:02x}".format(*c)


def recolour_model(
    model: bytes, system: str, frame: RGB | None, cart: RGB | None, pixels: dict | None = None
) -> tuple[bytes, LookReport]:
    """The model in the chosen colours. ``pixels``: see _repaint (textures left as they are, their new
    pixels returned in it; material colours are still set in the model)."""
    report = LookReport()
    out = bytearray(model)
    textures = {t.name: t for t in cgfx.textures(model)}
    did_frame = did_cart = False

    shell = cart if system in CART_SYSTEMS else frame
    for name, colour, ring in (
        ("AGB_Mat0", frame, False),
        ("COMMON3", shell, False),
        ("COMMON1", frame, True),
    ):
        if colour is not None and name in textures and _repaint(out, textures[name], colour, ring, pixels):
            if colour is cart and name == "COMMON3":
                did_cart = True
            else:
                did_frame = True
    if cart is not None:
        for name, at in cgfx.materials(model).items():
            if "CART" in name.upper():
                cgfx.set_diffuse(out, at, cart)
                did_cart = True

    if frame is not None:
        (report.done if did_frame else report.missing).append(
            f"console/frame colour {_hex(frame)}"
            + ("" if did_frame else " (this banner has no frame to colour)")
        )
    if cart is not None:
        (report.done if did_cart else report.missing).append(
            f"cartridge colour {_hex(cart)}"
            + ("" if did_cart else " (this banner has no cartridge to colour)")
        )
    return bytes(out), report


def apply_to_banner(data: bytes, system: str, look: Look) -> tuple[bytes, LookReport]:
    """Return (banner, report). The banner comes back unchanged when nothing applied."""
    cbmd = cbmd_format.parse(data)
    report = LookReport()
    changed = False
    if look.frame is not None or look.cart is not None:
        try:
            model = lz11.decompress(cbmd.common)
            new, report = recolour_model(model, system, look.frame, look.cart)
        except (lz11.LZ11Error, cgfx.CgfxError, texture.TextureError) as exc:
            report.missing.append(f"colours (the banner's 3D model could not be read: {exc})")
        else:
            if new != model:
                cbmd.common = lz11.compress(new)
                changed = True
    if look.sound is not None:
        cbmd.cwav = look.sound
        report.done.append(look.sound_note or "banner sound replaced")
        changed = True
    return (cbmd_format.build(cbmd) if changed else data), report


def apply_to_built_cia(data: bytes, system: str, look: Look) -> tuple[bytes, str]:
    """For freshly built titles: apply what can be applied, never fail the build. Returns (cia, log line)."""
    from nsui import cia

    if look.empty:
        return data, ""
    reports: list[LookReport] = []

    def transform(banner: bytes) -> bytes | None:
        out, report = apply_to_banner(banner, system, look)
        reports.append(report)
        return out if out is not banner else None

    try:
        out = cia.replace_banner(data, transform)
    except (cia.CiaError, cbmd_format.BannerError) as exc:
        return data, f"Banner look skipped: {exc}"
    return (data if out is None else out), reports[0].summary()


def sound_from_upload(data: bytes, name: str, start: float) -> Look:
    """A Look carrying only the converted sound (raises bcwav.SoundError)."""
    suffix = "." + name.rsplit(".", 1)[-1].lower() if "." in name else ".wav"
    wav, seconds = bcwav.from_upload(data, suffix, start)
    note = f"banner sound set ({seconds:.1f} s from {start:g} s)"
    return Look(sound=wav, sound_note=note)
