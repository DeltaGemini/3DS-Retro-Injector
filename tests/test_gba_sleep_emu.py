"""Run the sleep routine itself on an ARM CPU emulator, with a stand-in BIOS and keypad.

Needs the optional `unicorn` package (pip install unicorn); skipped without it. The BIOS is modelled
from GBATEK: IRQ entry (IRQ mode, r0 = 4000000h, lr = BIOS return), IF acknowledge-by-writing-1, and the
three SWIs the routine calls (Stop, RegisterRamReset, SoftReset). This checks the routine's logic and
register discipline, not the real hardware's behaviour.
"""

import struct

import pytest
from test_gba_sleep import DEFAULT, _rom

from nsui import gba_sleep
from nsui.gba_sleep_code import CODE, IRQ

unicorn = pytest.importorskip("unicorn")
from unicorn import arm_const as A  # noqa: E402

ROM, IWRAM, IO = 0x08000000, 0x03000000, 0x04000000
BIOS_RETURN = 0x00000138  # where the BIOS's IRQ code continues after the user handler
STOP_AT = 0x00000100  # a return address for calls made from the tests
GAME_HANDLER, MARKER = 0x03000100, 0x03000200
KEYS_NONE = 0x3FF
DISPCNT, SOUND, KEYCNT, IE, IME = 0x0403, 0x8877FF77, 0x4001, 0x2005, 1


def keys(combo: str) -> int:
    from nsui.gba_footer import parse_buttons

    return KEYS_NONE & ~parse_buttons(combo)


class Gba:
    def __init__(self, rom: bytes):
        self.uc = uc = unicorn.Uc(unicorn.UC_ARCH_ARM, unicorn.UC_MODE_ARM)
        uc.mem_map(0, 0x4000)
        uc.mem_map(IWRAM, 0x8000)
        uc.mem_map(IO, 0x1000)
        uc.mem_map(ROM, (len(rom) + 0xFFF) & ~0xFFF)
        uc.mem_write(ROM, rom)
        # The game's own IRQ handler, in IWRAM: records r0 and lr, then returns.
        handler = struct.pack("<4I", 0xE59F2008, 0xE5820000, 0xE582E004, 0xE12FFF1E) + struct.pack(
            "<I", MARKER
        )
        uc.mem_write(GAME_HANDLER, handler)
        self.if_ = 0x0001  # VBlank pending: the IRQ that brought us here
        self.swis: list[tuple[int, int]] = []
        self.on_stop = lambda: self.set_keys(keys("Select+Start"))
        self.after_wake_reads = 0
        self.stopped_state = {}
        uc.hook_add(unicorn.UC_HOOK_INTR, self._swi)
        uc.hook_add(unicorn.UC_HOOK_MEM_WRITE, self._io_write, begin=IO, end=IO + 0xFFF)
        uc.hook_add(unicorn.UC_HOOK_MEM_READ, self._io_read, begin=IO + 0x130, end=IO + 0x131)
        self.set_keys(KEYS_NONE)
        self.w16(IO + 0x000, DISPCNT)
        self.w32(IO + 0x080, SOUND)
        self.w16(IO + 0x132, KEYCNT)
        self.w16(IO + 0x200, IE)
        self.w16(IO + 0x208, IME)

    def r32(self, a):
        return struct.unpack("<I", self.uc.mem_read(a, 4))[0]

    def r16(self, a):
        return struct.unpack("<H", self.uc.mem_read(a, 2))[0]

    def w32(self, a, v):
        self.uc.mem_write(a, struct.pack("<I", v))

    def w16(self, a, v):
        self.uc.mem_write(a, struct.pack("<H", v))

    def set_keys(self, value):
        self.w16(IO + 0x130, value)

    def _io_write(self, uc, access, address, size, value, data):
        if address == IO + 0x202:  # IF: writing 1 acknowledges
            self.if_ &= ~value

    def _io_read(self, uc, access, address, size, value, data):
        if self.swis and self.swis[-1][0] == 3:  # after Stop: let go of the keys after a few polls
            self.after_wake_reads += 1
            if self.after_wake_reads == 3:
                self.set_keys(KEYS_NONE)

    def _swi(self, uc, intno, data):
        assert intno == 2
        pc = uc.reg_read(A.UC_ARM_REG_PC)
        number = (self.r32(pc - 4) >> 16) & 0xFF
        self.swis.append((number, uc.reg_read(A.UC_ARM_REG_R0)))
        if number == 3:  # Stop: record what the routine set up, then press the wake keys
            self.stopped_state = {
                "dispcnt": self.r16(IO),
                "sound": self.r32(IO + 0x80),
                "keycnt": self.r16(IO + 0x132),
                "ie": self.r16(IO + 0x200),
                "ime": self.r16(IO + 0x208),
                "if": self.if_,
            }
            self.on_stop()
            self.if_ |= 0x1000
        elif number == 0:  # SoftReset never returns
            uc.emu_stop()
        # BIOS SWIs may change r0-r3 and r12
        for reg in (A.UC_ARM_REG_R0, A.UC_ARM_REG_R1, A.UC_ARM_REG_R2, A.UC_ARM_REG_R3, A.UC_ARM_REG_R12):
            uc.reg_write(reg, 0xDEADBEEF)

    def boot(self):
        """Power-on: system mode, BIOS stack, jump to the cartridge entry branch."""
        uc = self.uc
        uc.reg_write(A.UC_ARM_REG_CPSR, 0x1F)
        uc.reg_write(A.UC_ARM_REG_SP, 0x03007F00)
        uc.reg_write(A.UC_ARM_REG_R0, 0x11111111)
        uc.reg_write(A.UC_ARM_REG_R1, 0x22222222)
        uc.emu_start(ROM, ROM + 0xC0, count=1000)

    def install_game_handler(self):
        """Run the made-up game's Thumb code that installs its IRQ handler (through the moved literal)."""
        self.uc.reg_write(A.UC_ARM_REG_LR, STOP_AT)
        self.uc.emu_start(ROM + 0x200 | 1, STOP_AT, count=100)

    def irq(self, count=100000):
        """One interrupt, entered the way the BIOS does it. Returns the registers to compare."""
        uc = self.uc
        uc.reg_write(A.UC_ARM_REG_CPSR, 0x92)  # IRQ mode, IRQs masked, ARM state
        uc.reg_write(A.UC_ARM_REG_SP, 0x03007F94)  # after the BIOS pushed six words
        for i, reg in enumerate((A.UC_ARM_REG_R4, A.UC_ARM_REG_R5, A.UC_ARM_REG_R6, A.UC_ARM_REG_R7)):
            uc.reg_write(reg, 0x40404040 + i)
        for i, reg in enumerate((A.UC_ARM_REG_R8, A.UC_ARM_REG_R9, A.UC_ARM_REG_R10, A.UC_ARM_REG_R11)):
            uc.reg_write(reg, 0x80808080 + i)
        uc.reg_write(A.UC_ARM_REG_R0, IO)
        uc.reg_write(A.UC_ARM_REG_LR, BIOS_RETURN)
        self.w32(MARKER, 0)
        self.w32(MARKER + 4, 0)
        uc.emu_start(self.r32(0x03007FFC), BIOS_RETURN, count=count)
        return uc


@pytest.fixture
def gba():
    rom, _ = gba_sleep.patch(_rom(), DEFAULT)
    g = Gba(rom)
    g.boot()
    g.install_game_handler()
    return g


def _check_returned_cleanly(g, uc):
    assert uc.reg_read(A.UC_ARM_REG_PC) == BIOS_RETURN
    assert uc.reg_read(A.UC_ARM_REG_SP) == 0x03007F94
    assert uc.reg_read(A.UC_ARM_REG_CPSR) & 0x1F == 0x12
    regs = (A.UC_ARM_REG_R4, A.UC_ARM_REG_R5, A.UC_ARM_REG_R6, A.UC_ARM_REG_R7)
    assert [uc.reg_read(r) for r in regs] == [0x40404040 + i for i in range(4)]
    regs = (A.UC_ARM_REG_R8, A.UC_ARM_REG_R9, A.UC_ARM_REG_R10, A.UC_ARM_REG_R11)
    assert [uc.reg_read(r) for r in regs] == [0x80808080 + i for i in range(4)]
    # The game's handler ran, with r0 and lr as the BIOS sets them
    assert (g.r32(MARKER), g.r32(MARKER + 4)) == (IO, BIOS_RETURN)


def test_boot_installs_handler_and_game_install_is_redirected(gba):
    uc = gba.uc
    at = gba.r32(0x03007FFC)
    assert at == ROM + len(_rom()) - len(CODE) + IRQ
    assert gba.r32(0x03007FF4) == GAME_HANDLER  # the game's handler, stored by its own code
    assert uc.reg_read(A.UC_ARM_REG_SP) == 0x03007F00


def test_boot_preserves_registers():
    rom, _ = gba_sleep.patch(_rom(), DEFAULT)
    g = Gba(rom)
    g.boot()
    assert g.uc.reg_read(A.UC_ARM_REG_PC) == ROM + 0xC0
    assert g.uc.reg_read(A.UC_ARM_REG_R0) == 0x11111111
    assert g.uc.reg_read(A.UC_ARM_REG_R1) == 0x22222222
    assert g.uc.reg_read(A.UC_ARM_REG_SP) == 0x03007F00
    assert (g.r32(0x03007FF4), g.r32(0x03007FFC) & 0xFF000000) == (0, ROM)


def test_irq_without_keys_goes_straight_to_the_game(gba):
    uc = gba.irq(count=40)  # a handful of instructions
    _check_returned_cleanly(gba, uc)
    assert gba.swis == []


def test_irq_before_game_handler_just_returns():
    rom, _ = gba_sleep.patch(_rom(), DEFAULT)
    g = Gba(rom)
    g.boot()
    uc = g.irq(count=40)
    assert uc.reg_read(A.UC_ARM_REG_PC) == BIOS_RETURN and g.r32(MARKER) == 0


@pytest.mark.parametrize("held", ["L+R+Select", "L+R+Select+A", "L+R+Select+Up+B"])
def test_sleep_and_wake(gba, held):
    gba.set_keys(keys(held))
    uc = gba.irq()
    assert [n for n, _ in gba.swis] == [3]
    s = gba.stopped_state
    assert s["dispcnt"] == DISPCNT | 0x80  # forced blank
    assert s["sound"] == SOUND & 0x440F0000  # PSG and DMA outputs off
    assert s["keycnt"] == 0xC000 | 0x00C  # Select+Start, all together, IRQ on
    assert s["ie"] == 0x1000 and s["ime"] == 1
    assert s["if"] & 0x1000 == 0  # no stale keypad request
    _check_returned_cleanly(gba, uc)
    assert gba.r16(IO) == DISPCNT
    assert gba.r32(IO + 0x80) == SOUND & ~0x88000000
    assert (gba.r16(IO + 0x132), gba.r16(IO + 0x200), gba.r16(IO + 0x208)) == (KEYCNT, IE, IME)
    assert gba.if_ == 0x0001  # wake-up acknowledged; the VBlank is still the game's to handle


def test_sleep_waits_for_wake_keys_release(gba):
    gba.set_keys(keys("L+R+Select"))
    gba.irq()
    assert gba.after_wake_reads >= 3


def test_partial_combo_does_nothing(gba):
    gba.set_keys(keys("L+R"))
    uc = gba.irq(count=40)
    _check_returned_cleanly(gba, uc)
    assert gba.swis == []


def test_reset_combo(gba):
    gba.set_keys(keys("L+R+Select+Start"))
    gba.w32(0x03007FF8, 0x01FF0000)  # 3007FFAh holds something
    gba.irq()
    assert [n for n, _ in gba.swis] == [1, 0] and gba.swis[0][1] == 0xFC
    assert gba.r16(IO + 0x208) == 0  # IME off before the register reset
    assert gba.uc.mem_read(0x03007FFA, 1) == b"\x00"  # restart from the cartridge


def test_reset_pressed_while_asleep(gba):
    gba.set_keys(keys("L+R+Select"))
    gba.on_stop = lambda: gba.set_keys(keys("L+R+Select+Start"))
    gba.after_wake_reads = -100  # keep the keys held
    gba.irq()
    assert [n for n, _ in gba.swis] == [3, 1, 0]


def test_reset_off():
    combos = gba_sleep.parse_combos("L+R+Select", "Select+Start", "")
    rom, _ = gba_sleep.patch(_rom(), combos)
    g = Gba(rom)
    g.boot()
    g.install_game_handler()
    g.set_keys(keys("L+R+Select+Start"))
    g.on_stop = lambda: None  # keys stay as they are; the model still raises the keypad IRQ
    g.after_wake_reads = 0
    uc = g.irq()
    assert [n for n, _ in g.swis] == [3]
    _check_returned_cleanly(g, uc)


def test_soft_reset_reruns_entry_stub(gba):
    """After SoftReset the BIOS clears 3007E00h-3007FFFh and jumps to 8000000h: the stub runs again."""
    gba.uc.mem_write(0x03007E00, bytes(0x200))
    gba.boot()
    assert gba.r32(0x03007FFC) & 0xFF000000 == ROM and gba.r32(0x03007FF4) == 0


def test_stale_keypad_request_dropped_before_stop(gba):
    """A keypad request left pending (say, from the game's own KEYCNT) would end Stop at once."""
    gba.if_ |= 0x1000
    gba.set_keys(keys("L+R+Select"))
    gba.irq()
    assert gba.stopped_state["if"] & 0x1000 == 0
