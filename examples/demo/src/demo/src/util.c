/* util.c - helpers of the record table (ReCoder example project) */
#include "demo.h"

int note_total;
static const char *note_last;

/* remember the last tag and count the non-zero notes */
int note(const char *tag, int v)
{
	note_last = tag;
	if (v != 0) note_total++;
	return v;
}

/* folded 16-bit sums of n bytes */
unsigned int fold16(const unsigned char *p, int n)
{
	unsigned int a = 1, b = 0;
	int i;

	for (i = 0; i < n; i++) {
		a += p[i];
		b += a;
	}
	a = (a & 0xffff) + (a >> 16);
	b = (b & 0xffff) + (b >> 16);
	return (b << 16) | (a & 0xffff);
}

int clamp_to(int v, int lo, int hi)
{
	if (v < lo) return lo;
	if (v > hi) return hi;
	return v;
}
