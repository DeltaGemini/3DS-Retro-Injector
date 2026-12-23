@ GBA sleep and hard-reset routine for 3DS Retro Injector (nsui/gba_sleep.py).
@
@ Clean-room: written from GBATEK alone (BIOS interrupt entry and BIOS RAM map, KEYINPUT 4000130h,
@ KEYCNT 4000132h, IE/IF/IME 4000200h/202h/208h, DISPCNT, SOUNDCNT_L/H, SWI 00h SoftReset,
@ SWI 01h RegisterRamReset, SWI 03h Stop). Rebuild with scripts/build_gba_sleep.py.
@
@ How it hooks in (GBATEK "BIOS Interrupt handling"): on every IRQ the BIOS saves r0-r3, r12 and lr,
@ sets r0 = 4000000h and jumps, in ARM state and IRQ mode with IRQs masked, to the address held at
@ 3007FFCh; the handler returns with "bx lr". The patcher moves the game's handler pointer from
@ 3007FFCh to GAME_VECTOR by rewriting the literal-pool words the game uses to reach it, and points the
@ cartridge entry branch at `entry`, which puts `irq` at 3007FFCh before the game starts (and again
@ after every SoftReset, which restarts at 8000000h). `irq` checks the keys, then jumps to the game's
@ handler with every register as the BIOS left it, so the game cannot tell the difference.
@
@ The code is position independent: it runs from wherever the patcher puts it in the ROM.

        .syntax unified
        .arm
        .text

        .equ IO,          0x04000000
        .equ VECTOR,      0x03007FFC   @ BIOS: user IRQ handler address
        .equ GAME_VECTOR, 0x03007FF4   @ BIOS RAM map: reserved word (debug handler), unused by games
        .equ RESET_FLAG,  0x03007FFA   @ SoftReset: 0 = restart from the cartridge at 8000000h

@ Parameters, written by the patcher. Offsets are fixed (see nsui/gba_sleep.py).
params:
game_entry:     .word 0         @ +00 the game's own entry point (absolute address)
sleep_mask:     .word 0         @ +04 KEYINPUT bits that put the game to sleep (all held)
wake_mask:      .word 0         @ +08 KEYINPUT bits that wake it (all held)
reset_mask:     .word 0         @ +0C KEYINPUT bits that restart it (all held), 0 = off

@ +10: the cartridge header's entry branch lands here, in system mode with the BIOS stack.
entry:
        push    {r0, r1}
        ldr     r0, =VECTOR
        adr     r1, irq
        str     r1, [r0]
        mov     r1, #0
        str     r1, [r0, #GAME_VECTOR - VECTOR]   @ no game handler yet
        pop     {r0, r1}
        ldr     pc, game_entry

@ IRQ entry from the BIOS. r0 = IO, lr = BIOS return; r0-r3 and r12 are ours to use.
irq:
        add     r12, r0, #0x100
        ldrh    r1, [r12, #0x30]        @ KEYINPUT: a bit is 0 while its key is held
        ldr     r2, reset_mask
        movs    r2, r2
        beq     1f
        tst     r1, r2
        beq     hard_reset              @ every reset key held
1:      ldr     r2, sleep_mask
        movs    r2, r2
        beq     chain
        tst     r1, r2
        beq     sleep                   @ every sleep key held
chain:
        ldr     r1, =GAME_VECTOR
        ldr     r1, [r1]
        cmp     r1, #0
        bxeq    lr                      @ the game has not installed a handler yet
        mov     r0, #IO                 @ as the BIOS left it (the sleep path changed it)
        mov     pc, r1                  @ ARM state, like the BIOS's own "ldr pc"

sleep:
        push    {r4-r10}
        mov     r4, #IO
        add     r5, r4, #0x200          @ IE +0, IF +2, IME +8
        ldrh    r6, [r4]                @ DISPCNT
        orr     r0, r6, #0x80
        strh    r0, [r4]                @ forced blank while asleep
        ldr     r7, [r4, #0x80]         @ SOUNDCNT_L | SOUNDCNT_H << 16
        ldr     r0, =0x440F0000         @ PSG off; DMA A/B outputs off; keep volumes and timers
        and     r0, r7, r0
        str     r0, [r4, #0x80]         @ (SOUNDCNT_X is left alone: clearing it wipes the PSG registers)
        ldrh    r9, [r12, #0x32]        @ KEYCNT
        ldr     r0, wake_mask
        orr     r0, r0, #0xC000         @ keypad IRQ on, all selected keys together
        strh    r0, [r12, #0x32]
        ldrh    r8, [r5]                @ IE
        ldrh    r10, [r5, #8]           @ IME
        mov     r0, #0x1000
        strh    r0, [r5, #2]            @ IF: drop a stale keypad request, or Stop returns at once
        strh    r0, [r5]                @ IE: only the keypad may wake us
        mov     r0, #1
        strh    r0, [r5, #8]            @ IME on; CPSR still masks IRQs, so none is taken here
        swi     0x030000                @ Stop until (IE AND IF) has the keypad bit
        mov     r0, #0x1000
        strh    r0, [r5, #2]            @ IF: acknowledge the wake-up
        strh    r10, [r5, #8]
        strh    r8, [r5]
        add     r12, r4, #0x100
        strh    r9, [r12, #0x32]
        bic     r0, r7, #0x88000000     @ never write the FIFO reset bits back
        str     r0, [r4, #0x80]
        strh    r6, [r4]
2:      ldrh    r1, [r12, #0x30]        @ wait for the wake keys to be let go,
        ldr     r2, reset_mask          @ unless every reset key is held: then restart
        movs    r2, r2
        beq     3f
        tst     r1, r2
        beq     hard_reset
3:      ldr     r2, wake_mask
        tst     r1, r2
        beq     2b
        pop     {r4-r10}
        b       chain                   @ the IRQ that brought us here still goes to the game

hard_reset:
        mov     r0, #IO
        mov     r1, #0
        str     r1, [r0, #0x208]        @ IME off
        mov     r0, #0xFC               @ RegisterRamReset: palette, VRAM, OAM, SIO, sound and other
        swi     0x010000                @ registers; not the work RAMs, which hold the stacks
        ldr     r0, =RESET_FLAG
        mov     r1, #0
        strb    r1, [r0]
        swi     0x000000                @ SoftReset: back to 8000000h, which runs `entry` again
        .ltorg
end:
