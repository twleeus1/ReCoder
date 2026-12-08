/* Fixture of the lint call arguments (tests/test_fixtures.py): how many argument words of a call are looked at.
 * Written for this purpose - assembly, so that every shape is fixed by hand.
 *
 *   argw.elf      assembled as is and linked at 0x10000 (with the functions below)   - the "original", a linked executable
 *   argw_orig.o   the same, not linked                                               - the "original" as a relocatable object
 *   argw_wip.o    assembled with -DWIP                                               - a restoration that does the same another way
 * Build (regen.sh next to this file):  arm-linux-gnueabi-gcc-4.9 -c argw.S [-DWIP | -DSTUBS], arm-linux-gnueabi-ld -Ttext=0x10000
 *
 * The functions that are called (part of the linked original):
 *   _Z8set_modeih    set_mode(int, unsigned char): reads r0 and r1 - two words by its code and by its name
 *   get_kind         a C function without parameters: reads no argument register
 *   _ZN3Dev4sendEi   Dev::send(int): reads r0 and jumps through a pointer of the object - whether r1 and r2 travel on to that
 *                    function the code does not tell; the name does (this + int: two words)
 *   forward          the same in C: no name that tells, so every word is looked at as before
 * No finding - a register beyond the words of the call holds a constant that is set early for the other path:
 *   early_half       `movw r2, #0x4230` (the low half of a constant that the other path completes with movt) stands in front of the
 *                    branch in the original and behind it in the restoration: at `bl set_mode` r2 is no third argument
 *   kind_user        the same with r0 in front of `bl get_kind`
 * Findings that have to stay:
 *   member_arg       send(1000) against send(2000) - r1 is an argument by the name, although the code of send only hands it on;
 *                    the early constant in r2 next to it is none
 *   forward_arg      forward(.., .., 3000) against 4000 - nothing limits the words of forward
 */
        .syntax unified
        .arch   armv7-a
        .text
        .arm
#ifdef STUBS
        .global _Z8set_modeih
        .type   _Z8set_modeih, %function
_Z8set_modeih:
        add     r0, r0, r1
        bx      lr
        .size   _Z8set_modeih, .-_Z8set_modeih

        .global get_kind
        .type   get_kind, %function
get_kind:
        ldr     r3, =kind
        ldr     r0, [r3]
        bx      lr
        .ltorg
        .size   get_kind, .-get_kind

        .global _ZN3Dev4sendEi
        .type   _ZN3Dev4sendEi, %function
_ZN3Dev4sendEi:
        ldr     r3, [r0]
        bx      r3
        .size   _ZN3Dev4sendEi, .-_ZN3Dev4sendEi

        .global forward
        .type   forward, %function
forward:
        ldr     r12, =hook
        ldr     r12, [r12]
        bx      r12
        .ltorg
        .size   forward, .-forward

        .global note
        .type   note, %function
note:   bx      lr
        .size   note, .-note

        .bss
        .global kind
        .type   kind, %object
kind:   .space  4
        .size   kind, .-kind
        .global hook
        .type   hook, %object
hook:   .space  4
        .size   hook, .-hook
#else
        .global early_half
        .type   early_half, %function
early_half:
        push    {r4, lr}
        mov     r4, r0
#ifndef WIP
        movw    r2, #0x4230
#endif
        cmp     r4, #0
        beq     1f
        mov     r0, r4
        mov     r1, #1
        bl      _Z8set_modeih
        b       2f
1:
#ifdef WIP
        movw    r2, #0x4230
#endif
        movt    r2, #0x45
        mov     r0, r2
        bl      note
2:      pop     {r4, pc}
        .size   early_half, .-early_half

        .global kind_user
        .type   kind_user, %function
kind_user:
        push    {r4, lr}
        mov     r4, r0
#ifndef WIP
        movw    r0, #0x1234
#endif
        cmp     r4, #0
        bne     1f
        bl      get_kind
        b       2f
1:
#ifdef WIP
        movw    r0, #0x1234
#endif
        bl      note
2:      pop     {r4, pc}
        .size   kind_user, .-kind_user

        .global member_arg
        .type   member_arg, %function
member_arg:
        push    {r4, lr}
        mov     r4, r1
#ifndef WIP
        movw    r2, #0x4230
        movw    r1, #1000
#else
        movw    r1, #2000
#endif
        cmp     r4, #0
        beq     1f
        bl      _ZN3Dev4sendEi
        b       2f
1:
#ifdef WIP
        movw    r2, #0x4230
#endif
        mov     r0, r2
        bl      note
2:      pop     {r4, pc}
        .size   member_arg, .-member_arg

        .global forward_arg
        .type   forward_arg, %function
forward_arg:
        push    {r4, lr}
#ifndef WIP
        movw    r2, #3000
#else
        movw    r2, #4000
#endif
        mov     r1, #2
        bl      forward
        pop     {r4, pc}
        .size   forward_arg, .-forward_arg
#endif
