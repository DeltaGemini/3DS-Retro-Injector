"""Fix the per-language "Virtual Console" plate in a 3DS banner, so it shows on every console language.

A banner (CBMD) holds one shared 3D model and up to 13 per-language models, one per console language,
in a fixed order. Each per-language model names its own language inside it with a six-letter tag such
as ``EUR_FR``. Injectors that copy one model into every slot leave every copy tagged ``USA_EN``, and a
console set to any other language then shows no plate. pivotiiii's nsui_banner_fixer (MIT) found this;
this is an independent implementation that works on the banner itself:

* every language slot that is missing gets a copy of a plate model (same language if there is one), and
* every plate model gets the tag of the slot it sits in.

Slots without any tag (models that are not plates) are left alone, and so is the shared model.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from nsui import cbmd as cbmd_format
from nsui import lz11
from nsui.cbmd import BannerError  # noqa: F401 (part of this module's interface)

# CBMD slot order after the shared model (3dbrew "CBMD").
LOCALES = (
    "EUR_EN", "EUR_FR", "EUR_GE", "EUR_IT", "EUR_SP", "EUR_DU", "EUR_PO", "EUR_RU",
    "JPN_JP", "USA_EN", "USA_FR", "USA_SP", "USA_PO",
)  # fmt: skip
# A tag is a whole name ("USA_EN\0", or "USA_EN.Material..." in an animation target), never part of a
# longer one: official banners name materials "EUR_EN2", "EUR_EN_00" and so on, and those must stay.
TAG = re.compile(b"(?:" + b"|".join(code.encode() for code in LOCALES) + rb")(?=[\0.])")
SLOTS = len(LOCALES)


@dataclass
class FixReport:
    filled: list[str] = field(default_factory=list)  # slots that were missing and got a plate
    retagged: list[str] = field(default_factory=list)  # slots whose tag was wrong
    plates: int = 0  # plate models found before fixing

    @property
    def changed(self) -> bool:
        return bool(self.filled or self.retagged)

    def summary(self) -> str:
        if not self.plates:
            return "This banner has no per-language plate models, so there is nothing to fix."
        if not self.changed:
            return "The banner's plate already shows on every console language."
        parts = []
        if self.filled:
            parts.append(
                f"added the plate for {len(self.filled)} missing language(s) ({', '.join(self.filled)})"
            )
        if self.retagged:
            parts.append(
                f"corrected the language tag in {len(self.retagged)} slot(s) ({', '.join(self.retagged)})"
            )
        return "Fixed the banner: " + "; ".join(parts) + "."


def _language(code: str) -> str:
    return code.split("_")[1]


def fix_banner(data: bytes) -> tuple[bytes, FixReport]:
    """Return (banner, report). The banner is returned unchanged when nothing needed fixing."""
    cbmd = cbmd_format.parse(data)
    try:
        models = {slot: lz11.decompress(raw) for slot, raw in cbmd.regions.items()}
    except lz11.LZ11Error as exc:
        raise BannerError(f"A language model in the banner is damaged ({exc}).") from exc
    plates = {slot: m for slot, m in models.items() if slot < SLOTS and TAG.search(m)}
    report = FixReport(plates=len(plates))
    if not plates:
        return data, report

    for slot, code in enumerate(LOCALES):
        if slot in models:
            if slot not in plates:
                continue  # a model that is not a plate: not ours to touch
            model = plates[slot]
        else:
            same = [s for s in sorted(plates) if _language(LOCALES[s]) == _language(code)]
            model = plates[(same or sorted(plates))[0]]
            report.filled.append(code)
        fixed = TAG.sub(code.encode(), model)
        if slot in models and fixed != model:
            report.retagged.append(code)
        if slot not in models or fixed != model:
            cbmd.regions[slot] = lz11.compress(fixed)

    if not report.changed:
        return data, report
    return cbmd_format.build(cbmd), report


def fix_cia(data: bytes) -> tuple[bytes, FixReport]:
    """Fix the banner inside a .cia. Raises cia.CiaError or BannerError if the file can't be read."""
    from nsui import cia

    reports: list[FixReport] = []

    def transform(banner: bytes) -> bytes | None:
        fixed, report = fix_banner(banner)
        reports.append(report)
        return fixed if report.changed else None

    out = cia.replace_banner(data, transform)
    return (data if out is None else out), reports[0]


def fix_built_cia(data: bytes) -> tuple[bytes, str]:
    """For freshly built titles: fix what can be fixed, never fail the build. Returns (cia, log line)."""
    from nsui import cia

    try:
        fixed, report = fix_cia(data)
    except (cia.CiaError, BannerError) as exc:
        return data, f"Banner check skipped: {exc}"
    return fixed, report.summary()
