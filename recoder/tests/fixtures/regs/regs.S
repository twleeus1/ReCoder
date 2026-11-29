/* Fixture of the value tracking of lint (tests/test_fixtures.py). Written for this purpose - assembly, so that every register is chosen by hand.
 *
 *   regs.elf      assembled as is and linked at 0x10000 (with the stubs below)   - the "original", a linked executable
 *   regs_wip.o    assembled with -DWIP                                           - a restoration that does the same with other registers
 * Build (regen.sh next to this file):  arm-linux-gnueabi-gcc-4.9 -c regs.S [-DWIP | -DSTUBS], arm-linux-gnueabi-ld -Ttext=0x10000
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
#endif
