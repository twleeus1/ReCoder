/* Fixture of the lint value sources (tests/test_fixtures.py): what a branch tells about a value on each of its edges, and where a path ends.
 * Written for this purpose - assembly, so that every shape is fixed by hand.
 *
 *   edges.elf      assembled as is and linked at 0x10000 (with the stubs below)   - the "original", a linked executable
 *   edges_orig.o   the same, not linked                                           - the "original" as a relocatable object
 *   edges_wip.o    assembled with -DWIP                                           - a restoration that does the same another way
 * Build (regen.sh next to this file):  arm-linux-gnueabi-gcc-4.9 -c edges.S [-DWIP | -DSTUBS], arm-linux-gnueabi-ld -Ttext=0x10000
 *
 * No finding - the two sides pass the same value, written two ways:
 *   it_told         (Thumb-2) `cmp.w r8, #1 ; itt ne ; movne ; strne ; beq`: behind the branch r8 is 1, and the original passes the register
 *                   where the restoration passes the constant 1. The block is placed behind a path that ends in a trap (`udf`, what
 *                   the compiler leaves of a path it has proved undefined): on that path r8 is 4 - nothing flows on from a trap
 *   trap_arm        the same in ARM code (`udf #0`): r5 is 2 behind `cmp r5, #2 ; beq`
 *   told_minus_one  `cmn r5, #1 ; beq`: r5 is -1 on the equal side (original: the register, restoration: `mvn r1, #0`)
 *   split_run       a conditional run that an unconditional instruction interrupts (`movlt r4, r5 ; ldr r2, ... ; ldrlt r5, ... ; blt`):
 *                   on the taken edge of `blt` the first part did run - r4 is r5 (-1 behind `cmn`), not what it held before (the
 *                   address of table); the restoration writes `mvnlt r4, #0`
 *   tested_nonzero  a pointer that is 0 on one way into a join and is tested behind the join (`subs r0, r5, #0 ; beq`): 0 is no source of
 *                   the argument passed on the other side of that test. The restoration sends the 0 way straight past the use
 *                   (jump threading), so its join never holds the 0
 *   not_shared      `cmp r4, r6 ; beq` with r6 = &empty_rep: on the unequal side r4 is not that address (the block is released), on the
 *                   equal side it is. In the linked original the address is a number, in the object a relocated symbol - the same
 *   null_free       the original calls free(p) where p may be 0, the restoration tests p first: free(0) does nothing
 * A finding that has to stay (the control):
 *   still_zero      the original sets the argument to 0 on one way and nothing tests it before the call; the restoration passes
 *                   the member on every way - `argument source original only: arg1=0`
 */
        .syntax unified
        .arch   armv7-a
#ifdef STUBS
        .text
        .arm
        .macro  stub name
        .global \name
        .type   \name, %function
\name:  bx      lr
        .size   \name, .-\name
        .endm
        stub    printf
        stub    strlen
        stub    malloc
        stub    free
        stub    mark
        stub    probe
        stub    use_table
        .bss
        .global table
        .type   table, %object
table:  .space  32
        .size   table, .-table
        .global empty_rep
        .type   empty_rep, %object
empty_rep: .space 16
        .size   empty_rep, .-empty_rep
#else
        .text
        .thumb
        .thumb_func
        .global it_told
        .type   it_told, %function
it_told:
        push    {r4, r5, r6, r7, r8, lr}
        sub     sp, #8
        mov     r4, r0
        ldr.w   r8, [r4, #8]
        cmp.w   r8, #0
        beq     2f
        cmp.w   r8, #1
        itt     ne
        movne   r3, #0
        strne   r3, [sp, #4]
        beq     3f
        ldr     r0, [sp, #4]
        bl      mark
        mov.w   r0, #-1
        b       9f
2:      add.w   r8, r8, #4
        mov     r0, r8
        bl      mark
        movs    r3, #0
        ldrb    r3, [r3, #0]
        udf     #255
3:      ldr     r0, =.LF0
#ifndef WIP
        mov     r1, r8
#else
        movs    r1, #1
#endif
        bl      printf
        movs    r0, #0
9:      add     sp, #8
        pop     {r4, r5, r6, r7, r8, pc}
        .ltorg
        .size   it_told, .-it_told

        .arm
        .global trap_arm
        .type   trap_arm, %function
trap_arm:
        push    {r4, r5, r6, lr}
        mov     r4, r0
        ldr     r5, [r4, #8]
        cmp     r5, #2
        beq     3f
        add     r5, r5, #4
        mov     r0, r5
        bl      mark
        mov     r3, #0
        ldrb    r3, [r3]
        udf     #0
3:      ldr     r0, =.LF1
#ifndef WIP
        mov     r1, r5
#else
        mov     r1, #2
#endif
        bl      printf
        mov     r0, #0
        pop     {r4, r5, r6, pc}
        .ltorg
        .size   trap_arm, .-trap_arm

        .global told_minus_one
        .type   told_minus_one, %function
told_minus_one:
        push    {r4, r5, r6, lr}
        mov     r4, r0
        ldr     r5, [r4, #44]
        cmn     r5, #1
        beq     1f
        mov     r0, r5
        bl      mark
        mov     r0, #0
        pop     {r4, r5, r6, pc}
1:      ldr     r0, =.LF2
#ifndef WIP
        mov     r1, r5
#else
        mvn     r1, #0
#endif
        bl      printf
        mov     r0, #1
        pop     {r4, r5, r6, pc}
        .ltorg
        .size   told_minus_one, .-told_minus_one

        .global split_run
        .type   split_run, %function
split_run:
        push    {r4, r5, r6, lr}
        sub     sp, sp, #8
        mov     r6, r0
        str     r1, [sp, #4]
        ldr     r4, =table
        ldr     r5, [r6, #44]
        mov     r0, r4
        bl      use_table
        cmn     r5, #1
        bne     3f
        bl      probe
        cmp     r0, #0
#ifndef WIP
        movlt   r4, r5
        ldr     r2, [sp, #4]
        ldrlt   r5, [r6, #44]
        blt     1f
#else
        ldr     r2, [sp, #4]
        mvnlt   r4, #0
        ldrlt   r5, [r6, #44]
        blt     1f
#endif
        mov     r0, r2
        bl      mark
3:      mov     r0, #0
        add     sp, sp, #8
        pop     {r4, r5, r6, pc}
1:      ldr     r0, =.LF3
        mov     r1, r4
        bl      printf
        mov     r0, r5
        bl      mark
        mov     r0, #1
        add     sp, sp, #8
        pop     {r4, r5, r6, pc}
        .ltorg
        .size   split_run, .-split_run

        .global tested_nonzero
        .type   tested_nonzero, %function
tested_nonzero:
        push    {r4, r5, r6, lr}
        mov     r4, r0
        ldr     r5, [r4, #8]
        ldr     r3, [r4, #12]
        cmp     r3, #1
        bhi     1f
        ldr     r5, [r4, #16]
        cmp     r5, #0
#ifndef WIP
        beq     1f
#else
        beq     2f
#endif
        mov     r0, r5
        bl      mark
1:      subs    r0, r5, #0
        beq     2f
        bl      strlen
        mov     r1, r5
        mov     r5, #0
        add     r2, r0, #1
        ldr     r0, =.LF4
        bl      printf
2:      mov     r0, r5
        pop     {r4, r5, r6, pc}
        .ltorg
        .size   tested_nonzero, .-tested_nonzero

        .global not_shared
        .type   not_shared, %function
not_shared:
        push    {r4, r5, r6, lr}
        mov     r5, r0
        ldr     r6, =empty_rep
        ldr     r3, [r5, #4]
        cmp     r3, #0
        moveq   r4, r6
        ldrne   r4, [r5]
#ifndef WIP
        cmp     r4, r6
#else
        ldr     r3, =empty_rep
        cmp     r4, r3
#endif
        beq     1f
        mov     r0, r4
        bl      free
        mov     r0, #0
        pop     {r4, r5, r6, pc}
1:      ldr     r0, =.LF5
        mov     r1, r4
        bl      printf
        mov     r0, #1
        pop     {r4, r5, r6, pc}
        .ltorg
        .size   not_shared, .-not_shared

        .global null_free
        .type   null_free, %function
null_free:
        push    {r4, r5, r6, lr}
        mov     r4, r0
        mov     r5, #0
        ldr     r3, [r4, #4]
        cmp     r3, #0
        beq     1f
        mov     r0, r3
        bl      malloc
        mov     r5, r0
        bl      mark
1:
#ifdef WIP
        cmp     r5, #0
        beq     2f
#endif
        mov     r0, r5
        bl      free
2:      mov     r0, #0
        pop     {r4, r5, r6, pc}
        .size   null_free, .-null_free

        .global still_zero
        .type   still_zero, %function
still_zero:
        push    {r4, r5, r6, lr}
        mov     r4, r0
        ldr     r5, [r4, #8]
        ldr     r3, [r4, #12]
        cmp     r3, #1
#ifndef WIP
        movhi   r5, #0
#else
        nop
#endif
        ldr     r0, =.LF6
        mov     r1, r5
        bl      printf
        mov     r0, #0
        pop     {r4, r5, r6, pc}
        .ltorg
        .size   still_zero, .-still_zero

        .section .rodata.str1.4, "aMS", %progbits, 1
.LF0:   .asciz  "mode %d\n"
        .balign 4
.LF1:   .asciz  "kind %d\n"
        .balign 4
.LF2:   .asciz  "cached %d\n"
        .balign 4
.LF3:   .asciz  "pin %d\n"
        .balign 4
.LF4:   .asciz  "name %s (%d)\n"
        .balign 4
.LF5:   .asciz  "shared %p\n"
        .balign 4
.LF6:   .asciz  "level %d\n"
#endif
