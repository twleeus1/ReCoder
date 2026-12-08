@ spill.S - fixture of the lint tests, hand-written so that the shapes are fixed: a stack slot of the compiler's own that is read on
@ several ways, and flag-setting shifts that test a bit. Assembled twice (regen.sh): as the "original" and, with -DWIP, as the restoration.
@   is_listed    takes three arguments (its code tells)
@   seek_name    the pointer obj + 64 is put into a slot and read back for three calls of is_listed(); on the element way the
@                original passes table + index * 12 and uses the slot again for the scaled index;   restoration: the slot there too.
@                (the function hands out one of two locals, so no slot is trusted across a call: the loads are followed back to
@                the stores that reach them)
@   keep_status  original: returns the saved result from its slot on the way where `cmp r0, #0 ; bne` told it is 0;
@                restoration: the constant 0 (no finding)
@   keep_three   original: three registers put away and read back through another register (`add r4, sp, #8 ; stm r4, {...}` ...
@                `ldm r4, {r4, r5, r6}`);   restoration: kept in registers (no finding: stack slots, not a load through a pointer)
@   shift_flag   original: `lsrs r3, r0, #10 ; bcc` (the carry is bit 9);   restoration: `tst r0, #512 ; beq` (no finding)
@   top_bits     original: `lsrs r3, r0, #24 ; beq`;                         restoration: `tst r0, #0xff000000 ; beq` (no finding)
@   sign_bit     original: `lsls r3, r0, #1 ; bcs` (the carry is bit 31);    restoration: `cmp r0, #0 ; blt` (no finding)
@   other_bit    original: `lsls r3, r0, #22 ; bmi` (bit 9);                 restoration: `tst r0, #1024 ; bne` (bit 10)
	.syntax unified
	.arch armv6
	.arm
	.text

	.global is_listed
	.type is_listed, %function
is_listed:
	ldr r3, [r0]
	ldrb r1, [r1]
	add r0, r3, r1
	add r0, r0, r2
	bx lr
	.size is_listed, .-is_listed

	.global seek_name
	.type seek_name, %function
seek_name:
	push {r4, r5, r6, lr}
	sub sp, sp, #88
	mov r4, r0
	add r3, r0, #64
	str r3, [sp, #12]
	cmp r1, #0
	addeq r5, sp, #20
	addne r5, sp, #52
	mov r0, r5
	bl fill_name
1:	mov r0, r4
	bl next_index
	cmn r0, #1
	beq 3f
	ldrb r3, [r4, #4]
	cmp r3, #0
	bne 2f
	add r3, r0, r0, lsl #1
	ldr r1, [r4, #8]
	lsl r3, r3, #2
#ifndef WIP
	add r1, r1, r3
	str r3, [sp, #12]
#else
	ldr r1, [sp, #12]
#endif
	mov r2, #1
	mov r0, r4
	bl is_listed
	b 4f
2:	mov r0, r4
	ldr r1, [sp, #12]
	mov r2, #1
	bl is_listed
	cmp r0, #0
	beq 1b
	b 4f
3:	mov r0, r4
	ldr r1, [sp, #12]
	mov r2, #1
	bl is_listed
4:	add sp, sp, #88
	pop {r4, r5, r6, pc}
	.size seek_name, .-seek_name

	.global keep_status
	.type keep_status, %function
keep_status:
	push {r4, r5, lr}
	sub sp, sp, #52
	mov r4, r0
	cmp r1, #0
	addeq r5, sp, #8
	addne r5, sp, #28
	mov r0, r5
	bl fill_name
	mov r0, r4
	bl next_index
	cmp r0, #0
	str r0, [sp, #4]
	blt 2f
	bne 1f
	mov r0, r4
	bl drop_entry
#ifndef WIP
	ldr r0, [sp, #4]
#else
	mov r0, #0
#endif
	b 3f
1:	mov r0, r4
	bl drop_entry
	ldr r0, [sp, #4]
	b 3f
2:	mvn r0, #0
3:	add sp, sp, #52
	pop {r4, r5, pc}
	.size keep_status, .-keep_status

	.global keep_three
	.type keep_three, %function
keep_three:
	push {r4, r5, r6, lr}
#ifndef WIP
	sub sp, sp, #24
	add r4, sp, #8
	stm r4, {r0, r1, r2}
	bl next_index
	add r4, sp, #8
	ldm r4, {r4, r5, r6}
#else
	mov r4, r0
	mov r5, r1
	mov r6, r2
	bl next_index
#endif
	mov r0, r4
	mov r1, r5
	mov r2, r6
	bl is_listed
#ifndef WIP
	add sp, sp, #24
#endif
	pop {r4, r5, r6, pc}
	.size keep_three, .-keep_three

	.global shift_flag
	.type shift_flag, %function
shift_flag:
	push {r4, lr}
#ifndef WIP
	lsrs r3, r0, #10
	bcc 1f
#else
	tst r0, #512
	beq 1f
#endif
	ldr r0, =2001
	bl mark
1:	pop {r4, pc}
	.ltorg
	.size shift_flag, .-shift_flag

	.global top_bits
	.type top_bits, %function
top_bits:
	push {r4, lr}
#ifndef WIP
	lsrs r3, r0, #24
#else
	tst r0, #0xff000000
#endif
	beq 1f
	ldr r0, =2002
	bl mark
1:	pop {r4, pc}
	.ltorg
	.size top_bits, .-top_bits

	.global sign_bit
	.type sign_bit, %function
sign_bit:
	push {r4, lr}
#ifndef WIP
	lsls r3, r0, #1
	bcs 1f
#else
	cmp r0, #0
	blt 1f
#endif
	ldr r0, =2003
	bl mark
1:	pop {r4, pc}
	.ltorg
	.size sign_bit, .-sign_bit

	.global other_bit
	.type other_bit, %function
other_bit:
	push {r4, lr}
#ifndef WIP
	lsls r3, r0, #22
	bmi 1f
#else
	tst r0, #1024
	bne 1f
#endif
	ldr r0, =2004
	bl mark
1:	pop {r4, pc}
	.ltorg
	.size other_bit, .-other_bit
