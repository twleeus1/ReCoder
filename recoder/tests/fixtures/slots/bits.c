/* bits.c - fixture of the lint tests: one bit test, written by the compiler as `tst` (ARM) or as a flag-setting shift (Thumb-2:
 * `lsls rY, rX, #22 ; bmi` for bit 9). Built in ARM and in Thumb-2 code, as the "original" and with -DWIP (regen.sh).
 *   on_flag, off_flag, low_bits, high_part, both_flags, kept   the same test in both builds
 *   on_flag_wip  original: bit 9;  restoration: bit 8 (-DWIP)   - a difference whatever the instruction set */
extern void mark(int n);
extern unsigned probe(void);

void on_flag(unsigned x) { if (x & 512) mark(1001); }
void off_flag(unsigned x) { if (!(x & 512)) mark(1002); }
void low_bits(unsigned x) { if (x & 0xfff) mark(1003); }
void high_part(unsigned x) { if (x >> 5) mark(1004); }
void both_flags(unsigned x) { if (x & 1) mark(1005); if (x & 2) mark(1006); }
void kept(void) { unsigned f = probe(); if (f & 512) mark(1007); if (f & 4) mark(1008); if (f & 0x10000) mark(1009); mark(f); }
#ifndef WIP
void on_flag_wip(unsigned x) { if (x & 512) mark(1010); }
#else
void on_flag_wip(unsigned x) { if (x & 256) mark(1010); }
#endif
