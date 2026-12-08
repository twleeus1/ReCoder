/* Fixture of the diff line count of the comparer (tests/test_fixtures.py): what differs when the instructions are the same.
 * Written for this purpose - assembly, so that every shape is fixed by hand.
 *
 *   order.elf      assembled as is and linked at 0x10000 (with the stub below)   - the "original", a linked executable
 *   order_orig.o   the same, not linked                                          - the "original" as a relocatable object
 *   order_wip.o    assembled with -DWIP                                          - a restoration with the same instructions, laid out another way
 * Build (regen.sh next to this file):  arm-linux-gnueabi-gcc-4.9 -c order.S [-DWIP | -DSTUBS], arm-linux-gnueabi-ld -Ttext=0x10000
 *
 *   swap_cold    (ARM) two out-of-line blocks with the same instructions (`bl note ; b back`), in the other order in the restoration:
 *                not one instruction differs, four branches lead to another place          -> d0 bt4, blocks in another order
 *   swap_tbb   (Thumb-2) the same with the blocks a `tbb` table leads to: two table entries differ   -> d0 bt2
 *   retarget     (Thumb-2) one branch that goes to another label - no exchange of blocks   -> d0 bt1
 *   extra_head   (ARM) the restoration has one instruction more at the head of a block branches lead to: the branches still lead
 *                to the head of that block                                                 -> d1 bt0
 *   pool_order   (ARM) two literals in the other order in the pool                         -> d0 bt0 pool2
 *   grow         (ARM) two instructions more in the restoration - they shift what follows  -> d2 bt0
 *   pad_only     (ARM) the same code behind it: only the padding in front of its 8-byte aligned pool differs   -> grade align, d0 bt0
 *   recur        (ARM) a function that calls itself, with one other constant in the restoration: the call of itself is the same
 *                instruction on both sides (a branch to its own start in the linked file, a relocation with its name in the object)   -> d1 bt0
 */
        .syntax unified
        .arch   armv7-a
#ifdef STUBS
        .text
        .arm
        .global note
        .type   note, %function
note:   bx      lr
        .size   note, .-note
#else
        .text
        .arm
        .global swap_cold
        .type   swap_cold, %function
swap_cold:
        push    {r4, lr}
        mov     r4, r0
        cmp     r0, #0
        blt     .Lc1
.Lb1:   add     r4, r4, #1
        cmp     r1, #0
        blt     .Lc2
.Lb2:   mov     r0, r4
        pop     {r4, pc}
#ifndef WIP
.Lc1:   bl      note
        b       .Lb1
.Lc2:   bl      note
        b       .Lb2
#else
.Lc2:   bl      note
        b       .Lb2
.Lc1:   bl      note
        b       .Lb1
#endif
        .size   swap_cold, .-swap_cold

        .global extra_head
        .type   extra_head, %function
extra_head:
        cmp     r0, #0
        beq     .Le1
        add     r0, r0, #1
        cmp     r1, #0
        beq     .Le1
        add     r0, r0, #4
.Le1:
#ifdef WIP
        mov     r1, #0
#endif
        add     r0, r0, #2
        bx      lr
        .size   extra_head, .-extra_head

        .global pool_order
        .type   pool_order, %function
pool_order:
        ldr     r0, .Lq1
        ldr     r1, .Lq2
        add     r0, r0, r1
        bx      lr
#ifndef WIP
.Lq1:   .word   0x11111111
.Lq2:   .word   0x22222222
#else
.Lq2:   .word   0x22222222
.Lq1:   .word   0x11111111
#endif
        .size   pool_order, .-pool_order

        .global grow
        .type   grow, %function
grow:
        add     r0, r0, #7
#ifdef WIP
        add     r0, r0, #0
        add     r0, r0, #0
#endif
        bx      lr
        .size   grow, .-grow

        .global pad_only
        .type   pad_only, %function
pad_only:
        cmp     r0, #0
        beq     .Lp1
        vldr    d0, .Lpd
        bx      lr
.Lp1:   mov     r0, #1
        bx      lr
        .balign 8
.Lpd:   .word   0x9999999a, 0x3fb99999
        .size   pad_only, .-pad_only

        .global recur
        .type   recur, %function
recur:
        push    {r4, lr}
        subs    r4, r0, #1
        ble     .Lrc1
        mov     r0, r4
        bl      recur
#ifndef WIP
        add     r0, r0, #1
#else
        add     r0, r0, #2
#endif
.Lrc1:  pop     {r4, pc}
        .size   recur, .-recur

        .thumb
        .thumb_func
        .global swap_tbb
        .type   swap_tbb, %function
swap_tbb:
        push    {r4, lr}
        cmp     r0, #1
        bhi     .Lt9
        tbb     [pc, r0]
.Ltab:  .byte   (.Lt0 - .Ltab) / 2
        .byte   (.Lt1 - .Ltab) / 2
#ifndef WIP
.Lt0:   bl      note
        b       .Lt9
.Lt1:   bl      note
        b       .Lt9
#else
.Lt1:   bl      note
        b       .Lt9
.Lt0:   bl      note
        b       .Lt9
#endif
.Lt9:   movs    r0, #0
        pop     {r4, pc}
        .size   swap_tbb, .-swap_tbb

        .thumb_func
        .global retarget
        .type   retarget, %function
retarget:
        cmp     r0, #0
#ifndef WIP
        beq     .Lr2
#else
        beq     .Lr3
#endif
        adds    r0, #1
.Lr2:   adds    r0, #2
.Lr3:   adds    r0, #3
        bx      lr
        .size   retarget, .-retarget
#endif
