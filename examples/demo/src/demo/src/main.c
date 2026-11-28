/* main.c - entry point of the example image (ReCoder example project) */
#include "demo.h"

static struct rec table[4];
static unsigned char pool[64];

int demo_entry(void)
{
	int i, s;

	for (i = 0; i < 64; i++) pool[i] = (unsigned char)(i * 7);
	s = find_slot(table, 4);
	if (s >= 0) {
		table[s].kind = 1;
		store_rec(&table[s], pool, 48);
	}
	if (gain_of(table[0].kind) > 1.0) note("gain", 1);
	return pick_entry(s, 4, table) + kind_label(&table[0]) + rate_limit(grow_len(&table[0]));
}
