@ paths.S - fixture of the lint tests, hand-written so that the shapes are fixed: a value that a branch has told, and a branch that is decided.
@ Assembled twice (regen.sh): as the "original" and, with -DWIP, as the restoration.
@   say          a function with a variable argument list: the first instruction saves r2 and r3 (the format is the third argument)
@   reuse_zero   original: the result of same_word() - 0 behind `bne` - is passed on as the %d argument;   restoration: a member
@   zero_const   original: the same register;                                                              restoration: the constant 0 (no finding)
@   decided      original: `rsb r3, r4, #0 ; tst r5, r3 ; bne` behind `cmp r4, #0 ; bne` - r3 is 0, the branch is never taken, the call
@                it would skip always happens;   restoration: no such test (no finding: the edge not taken is none)
	.syntax unified
	.arch armv6
	.arm
	.text

	.global say
	.type say, %function
say:	push {r2, r3}
	push {r4, lr}
	add r2, sp, #12
	ldr r1, [sp, #8]
	bl emit
	pop {r4, lr}
	add sp, sp, #8
	bx lr
	.size say, .-say

	.global reuse_zero
	.type reuse_zero, %function
reuse_zero:
	push {r4, lr}
	mov r4, r1
	ldr r1, =.LC0
	bl same_word
	subs r3, r0, #0
	bne 1f
	mov r0, #1
	mov r1, #255
	ldr r2, =.LC1
#ifdef WIP
	ldr r3, [r4, #4]
#endif
	bl say
	mov r0, #0
	pop {r4, pc}
1:	mvn r0, #0
	pop {r4, pc}
	.ltorg
	.size reuse_zero, .-reuse_zero

	.global zero_const
	.type zero_const, %function
zero_const:
	push {r4, lr}
	mov r4, r1
	ldr r1, =.LC0
	bl same_word
	subs r3, r0, #0
	bne 1f
	mov r0, #1
	mov r1, #255
	ldr r2, =.LC1
#ifdef WIP
	mov r3, #0
	nop
#endif
	bl say
	mov r0, r4
	pop {r4, pc}
1:	mvn r0, #0
	pop {r4, pc}
	.ltorg
	.size zero_const, .-zero_const

	.global decided
	.type decided, %function
decided:
	push {r4, r5, r6, lr}
	mov r4, r0
	mov r5, r1
	cmp r4, #0
	bne 1f
#ifndef WIP
	rsb r3, r4, #0
	tst r5, r3
	bne 2f
#endif
	bl mark_a
2:	bl mark_b
	mov r0, #0
	pop {r4, r5, r6, pc}
1:	bl mark_c
	mov r0, #1
	pop {r4, r5, r6, pc}
	.size decided, .-decided

	.section .rodata.str1.4, "aMS", %progbits, 1
.LC0:	.asciz "RELOAD"
	.balign 4
.LC1:	.asciz "start(%d)\n"
