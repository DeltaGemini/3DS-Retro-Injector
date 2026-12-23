"""Optional sleep and hard-reset patch for GBA ROMs, applied before either engine builds them.

The routine (asm/gba_sleep.s, built into gba_sleep_code.py) runs on every hardware interrupt. When the
sleep keys are all held it blanks the screen, mutes the sound and calls the BIOS Stop function until the
wake keys are all held; when the reset keys are all held it restarts the game. Closing the 3DS lid makes
AGB_FIRM press the footer's lid-close buttons (gba_footer), so with those set to the sleep keys the game
sleeps when the lid closes.

How the patch hooks in, from GBATEK ("BIOS Interrupt handling", "BIOS RAM usage"):
- On an IRQ the BIOS jumps to the address stored at 3007FFCh (mirror 3FFFFFCh). Games store their
  handler there during start-up, nearly always with a PC-relative load of the literal 3007FFCh followed
  by a store through that register.
- The patch rewrites every such literal (one the game's code loads with a PC-relative LDR) to 3007FF4h,
  a word the BIOS RAM map reserves and games leave alone, so the game's handler pointer lives there.
- The cartridge entry branch at 0 is pointed at a stub that stores our handler at 3007FFCh, then jumps to
  the game's entry point. SoftReset restarts at 8000000h, so the stub runs again after a reset.
- Our handler checks the keys and then jumps to the pointer at 3007FF4h with every register as the BIOS
  left it, so the game's handler runs exactly as before.

A ROM is only patched when at least one such literal is followed by a store through the register it was
loaded into (a handler being installed), and the entry point is a plain ARM branch. Otherwise the ROM is
left alone and the build log says why. A game that installs its handler some other way (from
compressed code, or by computing the address) simply overwrites our pointer: it then runs as usual, just
without sleep.

The routine goes at the end of the ROM: in the trailing padding (0xFF or 0x00) when there is room, else
appended, as long as the ROM stays within 32 MiB and a ROM of 16 MiB or less stays within 16 MiB (EEPROM
saves are addressed differently above that). The header (A0h-BDh) is not touched, so its checksum stays
valid.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

from nsui import gba_footer
from nsui.gba_sleep_code import CODE

ROM_BASE = 0x08000000
MAX_ROM = 32 << 20
EEPROM_LIMIT = 16 << 20
ENTRY = 0x10  # the entry stub, after four parameter words
GAME_ENTRY_AT, SLEEP_AT, WAKE_AT, RESET_AT = 0x00, 0x04, 0x08, 0x0C
PADDING_MARGIN = 0x100  # keep this much of the padding untouched before the routine
# The literal values the game uses to reach the BIOS handler pointer, and what they become.
REDIRECT = {0x03007FFC: 0x03007FF4, 0x03FFFFFC: 0x03FFFFF4}
STORE_WINDOW = 8  # instructions after the load in which the store must come

DEFAULT_SLEEP, DEFAULT_WAKE, DEFAULT_RESET = "L+R+Select", "Select+Start", "L+R+Select+Start"


class SleepPatchError(ValueError):
    pass


@dataclass(frozen=True)
class Combos:
    sleep: int
    wake: int
    reset: int  # 0 = no reset combo

    def describe(self) -> str:
        reset = gba_footer.describe_buttons(self.reset) if self.reset else "off"
        return (
            f"sleep {gba_footer.describe_buttons(self.sleep)}, wake {gba_footer.describe_buttons(self.wake)}"
            f", reset {reset}"
        )


def parse_combos(sleep: str, wake: str, reset: str) -> Combos:
    """Check the three combinations. Raises SleepPatchError with a message for the form."""
    try:
        s, w, r = (gba_footer.parse_buttons(x) for x in (sleep, wake, reset))
    except gba_footer.FooterError as exc:
        raise SleepPatchError(str(exc)) from exc
    if s.bit_count() < 2:
        raise SleepPatchError("The sleep combination needs at least two buttons, such as L+R+Select.")
    if not w:
        raise SleepPatchError("Name the buttons that wake the game, such as Select+Start.")
    if not w & ~s:
        # The sleep keys are still held when the game goes to sleep: it would wake straight away.
        raise SleepPatchError("The wake combination needs a button that is not in the sleep combination.")
    if r:
        if r.bit_count() < 2:
            raise SleepPatchError("The reset combination needs at least two buttons, or leave it empty.")
        if not r & ~s:
            raise SleepPatchError(
                "The reset combination needs a button that is not in the sleep combination."
            )
    return Combos(s, w, r)


def _thumb_loads(rom: bytes, literal: int):
    """(address, register) of Thumb 'ldr rd, [pc, #imm]' that load the word at `literal`."""
    # Target = ((address + 4) & ~3) + imm * 4, imm 0..255.
    for imm in range(256):
        base = literal - imm * 4 - 4  # the word-aligned address + 4 must equal literal - imm*4
        for address in (base, base + 2):
            if 0 <= address and address + 2 <= len(rom):
                (half,) = struct.unpack_from("<H", rom, address)
                if half & 0xF800 == 0x4800 and half & 0xFF == imm and ((address + 4) & ~3) == base + 4:
                    yield address, (half >> 8) & 7


def _arm_loads(rom: bytes, literal: int):
    """(address, register) of ARM 'ldr rd, [pc, #+-imm]' that load the word at `literal`."""
    # Target = address + 8 +- imm12; any condition but the unconditional-space 0xF.
    for address in range(max(0, (literal - 8 - 0xFFF + 3) & ~3), min(len(rom) - 3, literal - 8 + 0x1000), 4):
        (word,) = struct.unpack_from("<I", rom, address)
        if word >> 28 == 0xF or word & 0x0F7F0000 != 0x051F0000:
            continue
        offset = word & 0xFFF
        if address + 8 + (offset if word & 0x00800000 else -offset) == literal:
            yield address, (word >> 12) & 0xF


def _thumb_store_follows(rom: bytes, address: int, reg: int) -> bool:
    """A Thumb 'str rs, [reg, #0]' within the next few instructions."""
    for i in range(1, STORE_WINDOW + 1):
        at = address + 2 * i
        if at + 2 > len(rom):
            return False
        (half,) = struct.unpack_from("<H", rom, at)
        if half & 0xFFF8 == 0x6000 | (reg << 3):
            return True
    return False


def _arm_store_follows(rom: bytes, address: int, reg: int) -> bool:
    """An ARM 'str rs, [reg]' (offset 0) within the next few instructions."""
    for i in range(1, STORE_WINDOW + 1):
        at = address + 4 * i
        if at + 4 > len(rom):
            return False
        (word,) = struct.unpack_from("<I", rom, at)
        if word >> 28 != 0xF and word & 0x0F7F0FFF == 0x05000000 | (reg << 16):
            return True
    return False


@dataclass
class HookPoints:
    literals: list[int]  # ROM offsets of literal words to redirect
    installs: int  # how many of their loads are followed by a store (a handler being installed)


def find_hooks(rom: bytes) -> HookPoints:
    """The literal-pool words that point at the BIOS handler pointer, and whether one installs it."""
    literals, installs = [], 0
    for value in REDIRECT:
        needle = struct.pack("<I", value)
        at = rom.find(needle)
        while at != -1:
            if at % 4 == 0:
                loads = [(a, r, True) for a, r in _thumb_loads(rom, at)]
                loads += [(a, r, False) for a, r in _arm_loads(rom, at)]
                if loads:
                    literals.append(at)
                    installs += sum(
                        (_thumb_store_follows if thumb else _arm_store_follows)(rom, a, r)
                        for a, r, thumb in loads
                    )
            at = rom.find(needle, at + 1)
    return HookPoints(sorted(literals), installs)


def _place(rom: bytes, size: int) -> tuple[int, bytes]:
    """Where the routine goes, and the ROM grown to hold it if needed."""
    fill = rom[-1:]
    if fill in (b"\x00", b"\xff"):
        run = len(rom) - len(rom.rstrip(fill))
        at = (len(rom) - size) & ~3
        if at >= len(rom) - run + PADDING_MARGIN:
            return at, rom
    at = (len(rom) + 3) & ~3
    end = at + size
    if end > MAX_ROM or (len(rom) <= EEPROM_LIMIT < end):
        raise SleepPatchError("no free space at the end of the ROM")
    return at, rom + b"\xff" * (at - len(rom))


def header_checksum(rom: bytes) -> int:
    return (-(sum(rom[0xA0:0xBD]) + 0x19)) & 0xFF


def patch(rom: bytes, combos: Combos) -> tuple[bytes, str]:
    """Return (patched ROM, log note). Raises SleepPatchError when the ROM can't be patched safely."""
    if len(rom) < 0xC0 or len(rom) > MAX_ROM:
        raise SleepPatchError("not a GBA ROM of 32 MiB or less")
    if rom.find(CODE[ENTRY : ENTRY + 0x20]) != -1:
        raise SleepPatchError("the ROM already has this patch")
    (branch,) = struct.unpack_from("<I", rom, 0)
    if branch >> 24 != 0xEA:
        raise SleepPatchError("the ROM does not start with a plain branch to its entry point")
    hooks = find_hooks(rom)
    if not hooks.installs:
        raise SleepPatchError("no safe place found to hook the game's interrupt handler")
    at, out = _place(rom, len(CODE))
    out = bytearray(out)
    for literal in hooks.literals:
        (value,) = struct.unpack_from("<I", out, literal)
        struct.pack_into("<I", out, literal, REDIRECT[value])
    offset = branch & 0xFFFFFF
    offset -= (offset & 0x800000) << 1  # sign-extend the 24-bit word offset
    game_entry = ROM_BASE + 8 + offset * 4
    code = bytearray(CODE)
    struct.pack_into("<4I", code, GAME_ENTRY_AT, game_entry, combos.sleep, combos.wake, combos.reset)
    out[at : at + len(code)] = code
    struct.pack_into("<I", out, 0, 0xEA000000 | (((at + ENTRY - 8) >> 2) & 0xFFFFFF))
    assert header_checksum(out) == header_checksum(rom)  # header untouched
    n = len(hooks.literals)
    note = f"Sleep and reset patch: {combos.describe()} ({n} hook point{'s' if n != 1 else ''})."
    return bytes(out), note


def apply_to_rom(rom: bytes, combos: Combos) -> tuple[bytes, str]:
    """For builds: patch when it is safe, else keep the ROM as it is. Never fails. Returns (rom, log)."""
    try:
        return patch(rom, combos)
    except SleepPatchError as exc:
        return rom, f"Sleep and reset patch skipped: {exc}. The game is built without it."
