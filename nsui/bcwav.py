"""The HOME Menu banner sound: read a WAV, keep at most 3 seconds, write a BCWAV (3dbrew "BCWAV").

The HOME Menu plays the banner sound once when the title is selected and cuts it at 3 seconds, so
that is the most worth storing. The sound is written as 16-bit PCM, two channels (mono is doubled),
at the source rate up to 48 kHz, with a short fade at the end so it doesn't click.

Other formats than WAV are first converted with sox, when sox is installed.
"""

from __future__ import annotations

import io
import shutil
import struct
import subprocess
import tempfile
import wave
from pathlib import Path

MAX_SECONDS = 3.0
MAX_RATE = 48000
FADE_OUT = 0.05  # seconds
FADE_IN = 0.005  # only when starting part-way in
CHANNELS = 2


class SoundError(ValueError):
    pass


def _sox_to_wav(data: bytes, suffix: str) -> bytes:
    sox = shutil.which("sox")
    if sox is None:
        raise SoundError(
            "Only .wav banner sounds can be read here (sox, which reads other formats, is not installed)."
        )
    with tempfile.TemporaryDirectory(prefix="retro-sound-") as tmp:
        src, out = Path(tmp) / f"in{suffix}", Path(tmp) / "out.wav"
        src.write_bytes(data)
        try:
            done = subprocess.run(  # noqa: S603
                [sox, str(src), "-b", "16", str(out)], capture_output=True, text=True, timeout=60, check=False
            )
        except subprocess.TimeoutExpired as exc:
            raise SoundError("Converting the banner sound took too long.") from exc
        if done.returncode != 0 or not out.exists():
            raise SoundError("sox could not read the banner sound: " + done.stderr.strip()[-300:])
        return out.read_bytes()


def read_audio(data: bytes, suffix: str = ".wav") -> tuple[int, list[list[int]]]:
    """Return (rate, channels of 16-bit samples)."""
    if suffix.lower() != ".wav":
        data = _sox_to_wav(data, suffix.lower())
    try:
        with wave.open(io.BytesIO(data)) as w:
            rate, nch, width, frames = w.getframerate(), w.getnchannels(), w.getsampwidth(), w.getnframes()
            raw = w.readframes(frames)
    except (wave.Error, EOFError, struct.error) as exc:
        raise SoundError(f"The banner sound is not a WAV file this can read ({exc}).") from exc
    if not 1 <= nch <= 8 or rate < 1000 or width not in (1, 2, 3, 4):
        raise SoundError("The banner sound has an unsupported number of channels, rate or sample size.")
    count = len(raw) // (width * nch)
    if width == 1:  # unsigned
        samples = [(v - 128) << 8 for v in raw[: count * nch]]
    elif width == 2:
        samples = list(struct.unpack(f"<{count * nch}h", raw[: count * nch * 2]))
    elif width == 3:
        samples = [
            int.from_bytes(raw[i + 1 : i + 3], "little", signed=True) for i in range(0, count * nch * 3, 3)
        ]
    else:
        samples = [v >> 16 for v in struct.unpack(f"<{count * nch}i", raw[: count * nch * 4])]
    channels = [samples[c::nch] for c in range(nch)]
    return rate, channels


def _resample(chan: list[int], src: int, dst: int) -> list[int]:
    if src == dst or not chan:
        return chan
    n = max(1, int(len(chan) * dst / src))
    out = []
    last = len(chan) - 1
    for i in range(n):
        pos = i * src / dst
        j = int(pos)
        frac = pos - j
        a = chan[min(j, last)]
        b = chan[min(j + 1, last)]
        out.append(int(a + (b - a) * frac))
    return out


def clip(rate: int, channels: list[list[int]], start: float) -> tuple[int, list[list[int]]]:
    """Up to 3 seconds from ``start`` seconds, as two channels at no more than 48 kHz, faded at the end."""
    if start < 0:
        raise SoundError("The sound start time can't be negative.")
    total = len(channels[0]) / rate
    if start >= total:
        raise SoundError(f"The sound start time ({start:g} s) is past the end of the sound ({total:.1f} s).")
    first = int(start * rate)
    channels = [c[first : first + int(MAX_SECONDS * rate)] for c in channels]
    if len(channels) == 1:
        channels = channels * 2
    elif len(channels) > 2:  # fold extra channels into left/right
        channels = [
            [max(-32768, min(32767, v)) for v in map(lambda *s: sum(s[0::2]) // len(s[0::2]), *channels)],
            [max(-32768, min(32767, v)) for v in map(lambda *s: sum(s[1::2]) // len(s[1::2]), *channels)],
        ]
    if rate > MAX_RATE:
        channels = [_resample(c, rate, MAX_RATE) for c in channels]
        rate = MAX_RATE
    n = len(channels[0])
    fade_out = min(n, int(FADE_OUT * rate))
    fade_in = min(n, int(FADE_IN * rate)) if first else 0
    for c in channels:
        for i in range(fade_in):
            c[i] = c[i] * i // fade_in
        for i in range(fade_out):
            c[n - 1 - i] = c[n - 1 - i] * i // fade_out
    return rate, channels


def build(rate: int, channels: list[list[int]]) -> bytes:
    """A BCWAV with PCM16 channels, laid out like the ones in HOME Menu banners."""
    nch, n = len(channels), len(channels[0])
    info_size = 0x20 + 8 * nch + 0x14 * nch
    info_size += -info_size % 0x20
    header_size, info_at = 0x40, 0x40
    data_at = info_at + info_size
    ch_bytes = 2 * n
    data_size = 8 + 0x18 + ch_bytes * nch
    total = data_at + data_size

    head = bytearray(header_size)
    struct.pack_into("<4sHHIIHH", head, 0, b"CWAV", 0xFEFF, header_size, 0x02010000, total, 2, 0)
    struct.pack_into("<HHII", head, 0x14, 0x7000, 0, info_at, info_size)
    struct.pack_into("<HHII", head, 0x20, 0x7001, 0, data_at, data_size)

    info = bytearray(info_size)
    struct.pack_into("<4sI", info, 0, b"INFO", info_size)
    struct.pack_into("<BBHIIII", info, 8, 1, 0, 0, rate, 0, n, 0)  # PCM16, no loop
    struct.pack_into("<I", info, 0x1C, nch)
    table = 0x1C
    for i in range(nch):
        entry = 4 + 8 * nch + 0x14 * i  # from the table start
        struct.pack_into("<HHI", info, table + 4 + 8 * i, 0x7100, 0, entry)
        struct.pack_into("<HHIHHII", info, table + entry, 0x1F00, 0, 0x18 + ch_bytes * i, 0, 0, 0xFFFFFFFF, 0)

    data = bytearray(struct.pack("<4sI", b"DATA", data_size)) + bytes(0x18)
    for c in channels:
        data += struct.pack(f"<{n}h", *c)
    return bytes(head + info + data)


def parse(data: bytes) -> tuple[int, list[list[int]]]:
    """Read a PCM16 BCWAV back (rate, channels). Used to check what was written."""
    if data[:4] != b"CWAV":
        raise SoundError("Not a BCWAV.")
    info_at = struct.unpack_from("<I", data, 0x18)[0]
    data_at = struct.unpack_from("<I", data, 0x24)[0]
    enc, rate, n = data[info_at + 8], *struct.unpack_from("<I4xI", data, info_at + 12)
    if enc != 1:
        raise SoundError("Only PCM16 BCWAVs can be read.")
    nch = struct.unpack_from("<I", data, info_at + 0x1C)[0]
    out = []
    for i in range(nch):
        entry = info_at + 0x1C + struct.unpack_from("<I", data, info_at + 0x1C + 8 + 8 * i)[0]
        offset = struct.unpack_from("<I", data, entry + 4)[0]
        at = data_at + 8 + offset
        out.append(list(struct.unpack_from(f"<{n}h", data, at)))
    return rate, out


def from_upload(data: bytes, suffix: str, start: float = 0.0) -> tuple[bytes, float]:
    """Return (BCWAV, seconds kept)."""
    rate, channels = clip(*read_audio(data, suffix), start)
    return build(rate, channels), len(channels[0]) / rate
