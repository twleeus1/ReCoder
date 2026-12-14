/* Fixture of `recoder why` (tests/test_fixtures.py): one function per kind of difference between an original and a restoration.
 * Written for this purpose - assembly, so that every shape is fixed by hand.
 *
 *   why.elf      assembled as is and linked at 0x10000 (with the stubs below)   - the "original", a linked executable
 *   why_orig.o   the same, not linked                                           - the "original" as a relocatable object
 *   why_wip.o    assembled with -DWIP                                           - a restoration that differs in one way per function
 * Build (regen.sh next to this file):  arm-linux-gnueabi-gcc-4.9 -c why.S [-DWIP | -DSTUBS], arm-linux-gnueabi-ld -N -Ttext=0x10000
 *
 *   k_regs     (ARM) the same instructions with r4 and r5 exchanged                               -> regs, one consistent renaming
 *   k_slots    (ARM) two locals at exchanged sp offsets                                           -> slots, the frame is the same
 *   k_layout   (ARM) the cold block stands in front of the hot one, the branch is inverted        -> layout
 *   k_order    (ARM) two stores of one block in the other order                                   -> order
 *   k_ifconv   (ARM) `moveq` in the original, a branch around a `mov` in the restoration          -> ifconv, only the original
 *   k_it     (Thumb-2) a branch around two instructions in the original, `itt hi` in the restoration   -> ifconv, only the rebuild
 *   k_tail     (ARM) the clean-up tail twice in the original, once (shared) in the restoration    -> tail
 *   k_const    (ARM) one other constant                                                           -> const
 *   k_data     (ARM) a static object that stands 4 bytes further from its anchor                  -> data (the same object at another offset)
 *   k_struct   (ARM) a test the restoration lacks                                                 -> struct
 *   k_same     (ARM) the same function                                                            -> match
 *   k_merged   (ARM) a call on each of two paths in the original, one call both paths jump to in the restoration - each path
 *              still sets its own arguments                                                       -> tail, merged tails (same calls)
 *   k_missing  (ARM) a call on each of two paths in the original, the second path has none in the restoration -> tail, calls missing
 *   k_far      (ARM) the address of a table minus 32 as the base (an address far from any symbol: it lies inside the filler in
 *              front of the table, which has another text in the restoration) used with the displacement 32 -> the same place
 *   k_copy     (ARM) the low half of an address made in one register, copied, the high half put into the copy; a call between
 *              the halves of a second address in a register a call keeps                          -> both pairs are read as addresses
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
        .global done
        .type   done, %function
done:   bx      lr
        .size   done, .-done
#else
#ifdef WIP
#define RA r5
#define RB r4
#define S1 8
#define S2 4
#else
#define RA r4
#define RB r5
#define S1 4
#define S2 8
#endif
        .text
        .arm
        .global k_regs
        .type   k_regs, %function
k_regs:
        push    {r4, r5, r6, lr}
        mov     RA, r0
        mov     RB, r1
        bl      note
        add     r0, RA, RB, lsl #2
        cmp     RB, #3
        addgt   r0, r0, RA
        ldr     r3, [RA, #8]
        add     r0, r0, r3
        pop     {r4, r5, r6, pc}
        .size   k_regs, .-k_regs

        .global k_slots
        .type   k_slots, %function
k_slots:
        push    {r4, lr}
        sub     sp, sp, #16
        str     r0, [sp, #S1]
        str     r1, [sp, #S2]
        add     r0, sp, #S1
        bl      note
        ldr     r0, [sp, #S1]
        ldr     r1, [sp, #S2]
        add     r0, r0, r1
        add     sp, sp, #16
        pop     {r4, pc}
        .size   k_slots, .-k_slots

        .global k_layout
        .type   k_layout, %function
k_layout:
        push    {r4, lr}
        mov     r4, r0
        cmp     r0, #0
#ifndef WIP
        bne     .Ll_cold
        add     r4, r4, #1
        mov     r0, r4
        bl      note
.Ll_out:
        mov     r0, r4
        pop     {r4, pc}
.Ll_cold:
        mov     r0, #7
        bl      done
        sub     r4, r4, #2
        b       .Ll_out
#else
        beq     .Ll_hot
        mov     r0, #7
        bl      done
        sub     r4, r4, #2
.Ll_out:
        mov     r0, r4
        pop     {r4, pc}
.Ll_hot:
        add     r4, r4, #1
        mov     r0, r4
        bl      note
        b       .Ll_out
#endif
        .size   k_layout, .-k_layout

        .global k_order
        .type   k_order, %function
k_order:
        mov     r3, #0
        mov     r2, #5
#ifndef WIP
        str     r3, [r0, #4]
        str     r2, [r0, #12]
        strb    r3, [r0, #16]
        str     r3, [r0, #8]
#else
        str     r3, [r0, #8]
        str     r3, [r0, #4]
        str     r2, [r0, #12]
        strb    r3, [r0, #16]
#endif
        add     r0, r0, r1
        bx      lr
        .size   k_order, .-k_order

        .global k_ifconv
        .type   k_ifconv, %function
k_ifconv:
        push    {r4, lr}
        mov     r4, r0
        bl      note
        cmp     r0, #0
#ifndef WIP
        moveq   r4, #13
#else
        bne     .Li_1
        mov     r4, #13
.Li_1:
#endif
        add     r0, r4, #1
        pop     {r4, pc}
        .size   k_ifconv, .-k_ifconv

        .global k_tail
        .type   k_tail, %function
k_tail:
        push    {r4, lr}
        mov     r4, r0
        cmp     r0, #1
        beq     .Lt_a
        cmp     r0, #2
        beq     .Lt_b
        mov     r0, #0
        pop     {r4, pc}
#ifndef WIP
.Lt_a:  add     r4, r4, #10
        mov     r0, r4
        bl      done
        mov     r0, r4
        bl      note
        mvn     r0, #0
        pop     {r4, pc}
.Lt_b:  add     r4, r4, #20
        mov     r0, r4
        bl      done
        mov     r0, r4
        bl      note
        mvn     r0, #0
        pop     {r4, pc}
#else
.Lt_a:  add     r4, r4, #10
        b       .Lt_c
.Lt_b:  add     r4, r4, #20
.Lt_c:  mov     r0, r4
        bl      done
        mov     r0, r4
        bl      note
        mvn     r0, #0
        pop     {r4, pc}
#endif
        .size   k_tail, .-k_tail

        .global k_const
        .type   k_const, %function
k_const:
        cmp     r0, #5
        movgt   r0, #5
#ifndef WIP
        add     r0, r0, #100
#else
        add     r0, r0, #96
#endif
        bx      lr
        .size   k_const, .-k_const

        .global k_struct
        .type   k_struct, %function
k_struct:
        push    {r4, lr}
        mov     r4, r0
#ifndef WIP
        rsb     r3, r4, #0
        tst     r1, r3
        beq     .Ls_1
#endif
        mov     r0, r4
        bl      note
.Ls_1:  mov     r0, r4
        pop     {r4, pc}
        .size   k_struct, .-k_struct

        .global k_same
        .type   k_same, %function
k_same:
        add     r0, r0, r1
        bx      lr
        .size   k_same, .-k_same

        .global k_data
        .type   k_data, %function
k_data:
        ldr     r3, .Ld_pool
#ifndef WIP
        ldr     r0, [r3, #8]
        add     r1, r3, #8
#else
        ldr     r0, [r3, #12]
        add     r1, r3, #12
#endif
        add     r0, r0, #1
        bx      lr
.Ld_pool:
        .word   d_anchor
        .size   k_data, .-k_data

        .data
        .align  2
        .type   d_anchor, %object
d_anchor:
        .word   1
        .size   d_anchor, 4
        .type   d_between, %object
d_between:
        .word   2
#ifdef WIP
        .word   0
        .size   d_between, 8
#else
        .size   d_between, 4
#endif
        .type   d_object, %object
d_object:
        .word   3
        .size   d_object, 4
        .text
        .arm

        .thumb
        .global k_it
        .type   k_it, %function
k_it:
        push    {r4, lr}
        mov     r4, r0
        ldr     r3, [r1]
        cmp     r3, #40
#ifndef WIP
        bls     .Lq_1
        movs    r3, #0
        str     r3, [r1, #4]
.Lq_1:
#else
        itt     hi
        movhi   r3, #0
        strhi   r3, [r1, #4]
#endif
        adds    r0, r4, #1
        pop     {r4, pc}
        .size   k_it, .-k_it
        .arm
        .global k_merged
        .type   k_merged, %function
k_merged:
        push    {r4, lr}
        cmp     r0, #1
        beq     .Lm_a
        cmp     r0, #2
        beq     .Lm_b
        mov     r0, #0
        pop     {r4, pc}
#ifndef WIP
.Lm_a:  ldr     r0, .Lm_pool
        movw    r1, #0x101
        bl      note
        mov     r4, #1
        mov     r0, r4
        pop     {r4, pc}
.Lm_b:  ldr     r0, .Lm_pool + 4
        movw    r1, #0x102
        bl      note
        mov     r4, #2
        mov     r0, r4
        pop     {r4, pc}
#else
.Lm_a:  ldr     r0, .Lm_pool
        movw    r1, #0x101
        mov     r4, #1
        b       .Lm_c
.Lm_b:  ldr     r0, .Lm_pool + 4
        movw    r1, #0x102
        mov     r4, #2
.Lm_c:  bl      note
        mov     r0, r4
        pop     {r4, pc}
#endif
.Lm_pool:
        .word   s_first
        .word   s_second
        .size   k_merged, .-k_merged

        .global k_missing
        .type   k_missing, %function
k_missing:
        push    {r4, lr}
        cmp     r0, #1
        beq     .Ln_a
        cmp     r0, #2
        beq     .Ln_b
        mov     r0, #0
        pop     {r4, pc}
.Ln_a:  ldr     r0, .Ln_pool
        movw    r1, #0x111
        bl      note
        mov     r0, #1
        pop     {r4, pc}
#ifndef WIP
.Ln_b:  ldr     r0, .Ln_pool + 4
        movw    r1, #0x112
        bl      note
        mov     r0, #2
        pop     {r4, pc}
#else
.Ln_b:  mov     r0, #2
        pop     {r4, pc}
#endif
.Ln_pool:
        .word   s_third
#ifndef WIP
        .word   s_fourth
#endif
        .size   k_missing, .-k_missing

        .global k_far
        .type   k_far, %function
k_far:
        ldr     r3, .Lf_pool
        ldr     r2, .Lf_pool + 4
        add     r3, r3, r0, lsl #2
        ldr     r0, [r3, #32]
        add     r0, r0, r2
        bx      lr
.Lf_pool:
        .word   .Lf_table - 32
        .word   0x1234
        .size   k_far, .-k_far

        .global k_copy
        .type   k_copy, %function
k_copy:
        push    {r4, r5, r6, lr}
        movw    r2, #:lower16:s_first
        movw    r6, #:lower16:s_second
        mov     r3, r2
        ldr     r2, [r0]
        movt    r3, #:upper16:s_first
        str     r3, [r1]
        mov     r0, r2
        bl      note
        movt    r6, #:upper16:s_second
#ifndef WIP
        str     r6, [r1, #4]
#else
        str     r6, [r1, #8]
#endif
        pop     {r4, r5, r6, pc}
        .size   k_copy, .-k_copy

        .section .rodata
        .align  2
        .type   s_first, %object
s_first:        .asciz  "the first path"
        .size   s_first, .-s_first
        .type   s_second, %object
s_second:       .asciz  "the second path"
        .size   s_second, .-s_second
        .type   s_third, %object
s_third:        .asciz  "path three"
        .size   s_third, .-s_third
        .type   s_fourth, %object
s_fourth:       .asciz  "path four"
        .size   s_fourth, .-s_fourth
        .align  2
#ifndef WIP
.Lf_fill:       .ascii  "filler of the original, forty-eight bytes long.."
#else
.Lf_fill:       .ascii  "another filler in the restoration: 48 bytes too."
#endif
.Lf_table:      .word   10, 20, 30, 40
        .text
#endif
