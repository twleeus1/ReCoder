/* Fixture of the value tracking of lint (tests/test_fixtures.py). Written for this purpose - assembly, so that every register is chosen by hand.
 *
 *   regs.elf      assembled as is and linked at 0x10000 (with the stubs below)   - the "original", a linked executable
 *   regs_wip.o    assembled with -DWIP                                           - a restoration that does the same with other registers
 * Build (regen.sh next to this file):  arm-linux-gnueabi-gcc-4.9 -c regs.S [-DWIP | -DSTUBS], arm-linux-gnueabi-ld -Ttext=0x10000 (stubs first:
 * the .bss of this file is the end of the image)
 *
 *   lr_compare     a constant that does not fit an immediate is compared from r3 in the original and from lr in the restoration
 *   lr_index       a large offset used as index register: r3 in the original, lr in the restoration
 *   orphan_temp    a block that no branch leads to (in compiled code: a landing pad of the unwinder) reads a callee-saved register. In
 *                  the original that register (r5) holds the address of `table` in the first blocks and an object pointer afterwards;
 *                  the restoration keeps the object in r6. Nothing says that the block sees the table - neither side refers to table+16
 *   orphan_anchor  the same shape, but r5 holds the address of `table` and nothing else: the block does see it (table+8 against table+12
 *                  is a difference that has to be found)
 *   far_element  an anchor inside `big` plus an offset that, in the linked original, lies inside the address range of the code
 *                  (0x10044): big+32+0x10044 on both sides, no integer 0x10044
 *
 * The objects head, flag and wide lie behind a section anchor (.LANCHOR0 = head, as a compiler with section anchors addresses them):
 *   cold_tail      `bl abort` sits behind the epilogue (in compiled code: __stack_chk_fail), and the block placed after it is part of
 *                  the loop. At the epilogue r5 is unknown (an early way out comes before it is loaded); nothing flows from the call
 *                  that does not return into the loop, so the original reads table+12 through r5 like the restoration through a
 *                  reloaded literal
 *   spill_anchor   the function hands out the address of a local. The original keeps the anchor in r5 across the call, the
 *                  restoration puts it into a stack slot below that local and reads it back: both store to flag (anchor + 4), and
 *                  the anchor that is only put away does not name head, the object in front
 *   local_ptr      the slot that is read back after the call IS the local whose address was handed out: the callee may have changed
 *                  it, so table+8 against table+12 is not claimed - only the field offsets 8 and 12 are seen
 *   base_of_store  the anchor as base of a memory operand of an instruction without a rule of its own (vstr): wide = anchor + 8 on
 *                  both sides, head is not referred to
 *   past_end       an anchor behind the last object (head, flag and wide are the end of .bss; the compiler centres an anchor so that
 *                  offsets in both directions reach the objects). In the linked original that address lies outside the image; the
 *                  original puts it into a stack slot, the restoration keeps it in r4: flag = anchor - 0x1fc on both sides, and the
 *                  address is no integer constant
 *   early_load     a constant loaded into r3 before a branch for the other path is no fourth argument of strlen
 */
        .syntax unified
        .arch   armv5t
#ifdef STUBS
        .text
        .macro  stub name
        .global \name
        .type   \name, %function
\name:  bx      lr
        .size   \name, .-\name
        .endm
        stub    note
        stub    make
        stub    step
        stub    release
        stub    abort
        stub    strlen
        .bss
        .global table
        .type   table, %object
table:  .space  32
        .size   table, .-table
        .global big
        .type   big, %object
big:    .space  0x11000
        .size   big, .-big
#else
        .text
        .global lr_compare
        .type   lr_compare, %function
lr_compare:
        push    {r4, lr}
        mov     r4, r0
#ifndef WIP
        ldr     r3, =261
        cmp     r4, r3
#else
        ldr     lr, =261
        cmp     r4, lr
#endif
        bne     1f
        bl      note
1:      mov     r0, r4
        pop     {r4, pc}
        .ltorg
        .size   lr_compare, .-lr_compare

        .global lr_index
        .type   lr_index, %function
lr_index:
        push    {r4, lr}
        mov     r4, r0
        bl      note
#ifndef WIP
        ldr     r3, =33125
        ldrb    r0, [r4, r3]
#else
        ldr     lr, =33125
        ldrb    r0, [r4, lr]
#endif
        pop     {r4, pc}
        .ltorg
        .size   lr_index, .-lr_index

        .global orphan_temp
        .type   orphan_temp, %function
orphan_temp:
        push    {r4, r5, r6, lr}
        mov     r4, r0
        ldr     r5, =table
        cmp     r4, #0
        beq     1f
        ldr     r0, [r5]
        bl      note
1:      ldr     r0, [r5, #4]
        bl      make
#ifndef WIP
        mov     r5, r0
        bl      step
        mov     r0, r5
#else
        mov     r6, r0
        bl      step
        mov     r0, r6
#endif
        pop     {r4, r5, r6, pc}
#ifndef WIP
        add     r0, r5, #16
#else
        add     r0, r6, #16
#endif
        bl      release
        bl      abort
        .ltorg
        .size   orphan_temp, .-orphan_temp

        .global orphan_anchor
        .type   orphan_anchor, %function
orphan_anchor:
        push    {r4, r5, r6, lr}
        mov     r4, r0
        ldr     r5, =table
        cmp     r4, #0
        beq     1f
        ldr     r0, [r5]
        bl      note
1:      ldr     r0, [r5, #4]
        bl      make
        mov     r6, r0
        bl      step
        mov     r0, r6
        pop     {r4, r5, r6, pc}
#ifndef WIP
        ldr     r0, [r5, #8]
#else
        ldr     r0, [r5, #12]
#endif
        bl      release
        bl      abort
        .ltorg
        .size   orphan_anchor, .-orphan_anchor

        .global far_element
        .type   far_element, %function
far_element:
        ldr     r3, =big+32
        ldr     r2, =0x10044
#ifndef WIP
        ldrb    r0, [r3, r2]
#else
        ldrb    r0, [r2, r3]
#endif
        bx      lr
        .ltorg
        .size   far_element, .-far_element

        .bss
.LANCHOR0:
        .global head
        .type   head, %object
head:   .space  4
        .size   head, .-head
        .global flag
        .type   flag, %object
flag:   .space  4
        .size   flag, .-flag
        .global wide
        .type   wide, %object
wide:   .space  8
        .size   wide, .-wide
        .text

        .global cold_tail
        .type   cold_tail, %function
cold_tail:
        push    {r4, r5, r6, lr}
        mov     r6, r1
        subs    r4, r0, #0
        ble     9f
        ldr     r5, =table
1:      ldr     r0, [r5, #8]
        bl      step
        cmp     r0, #0
        beq     2f
3:
#ifndef WIP
        ldr     r0, [r5, #12]
#else
        ldr     r3, =table
        ldr     r0, [r3, #12]
#endif
        bl      note
        subs    r4, r4, #1
        bne     1b
9:      cmp     r6, #0
        bne     8f
        pop     {r4, r5, r6, pc}
8:      bl      abort
2:      mov     r0, #1
        bl      note
        b       3b
        .ltorg
        .size   cold_tail, .-cold_tail

        .global spill_anchor
        .type   spill_anchor, %function
spill_anchor:
        push    {r4, r5, lr}
        sub     sp, sp, #20
        mov     r4, r0
#ifndef WIP
        ldr     r5, =.LANCHOR0
#else
        ldr     r1, =.LANCHOR0
        str     r1, [sp, #4]
#endif
        add     r0, sp, #8
        bl      make
        mov     r3, #1
#ifndef WIP
        strb    r3, [r5, #4]
#else
        ldr     r2, [sp, #4]
        strb    r3, [r2, #4]
#endif
        mov     r0, r4
        bl      step
        add     sp, sp, #20
        pop     {r4, r5, pc}
        .ltorg
        .size   spill_anchor, .-spill_anchor

        .global local_ptr
        .type   local_ptr, %function
local_ptr:
        push    {r4, lr}
        sub     sp, sp, #16
        ldr     r3, =table
        str     r3, [sp, #8]
        add     r0, sp, #8
        bl      make
        ldr     r3, [sp, #8]
#ifndef WIP
        ldr     r0, [r3, #8]
#else
        ldr     r0, [r3, #12]
#endif
        add     sp, sp, #16
        pop     {r4, pc}
        .ltorg
        .size   local_ptr, .-local_ptr

        .fpu    vfp
        .global base_of_store
        .type   base_of_store, %function
base_of_store:
#ifndef WIP
        ldr     r3, =.LANCHOR0
        vstr    d0, [r3, #8]
#else
        ldr     r3, =.LANCHOR0+8
        vstr    d0, [r3]
#endif
        bx      lr
        .ltorg
        .size   base_of_store, .-base_of_store

        .global past_end
        .type   past_end, %function
past_end:
        push    {r4, lr}
        sub     sp, sp, #16
        ldr     r3, =.LANCHOR0+0x200
#ifndef WIP
        str     r3, [sp, #4]
#else
        mov     r4, r3
#endif
        add     r0, sp, #8
        bl      make
#ifndef WIP
        ldr     r2, [sp, #4]
        ldrb    r0, [r2, #-0x1fc]
#else
        ldrb    r0, [r4, #-0x1fc]
#endif
        add     sp, sp, #16
        pop     {r4, pc}
        .ltorg
        .size   past_end, .-past_end

        .global early_load
        .type   early_load, %function
early_load:
        push    {r4, lr}
        subs    r4, r0, #0
#ifdef WIP
        ldr     r3, =70000
#endif
        bne     1f
        ldr     r0, =table
        bl      strlen
        pop     {r4, pc}
1:
#ifndef WIP
        ldr     r3, =70000
#endif
        add     r0, r4, r3
        bl      note
        pop     {r4, pc}
        .ltorg
        .size   early_load, .-early_load
#endif
