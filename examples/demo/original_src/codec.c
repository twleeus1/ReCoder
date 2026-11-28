/* codec.c - the record table (ReCoder example project). This is the "original" source: in a real project you do not have it. */
#include "demo.h"

static int slot_free(const struct rec *r)
{
	return r->kind == 0;
}

/* rounded v * num / 2^shift; every caller passes the same shift, so the compiler makes a clone */
static __attribute__((noinline)) int scale(int v, int num, int shift)
{
	int t = v * num;

	if (t < 0) return 0;
	return (t + (1 << (shift - 1))) >> shift;
}

/* empty one slot; the only caller passes keep = 0 */
static __attribute__((noinline)) void wipe(struct rec *r, int keep)
{
	r->kind = 0;
	r->len = 0;
	if (!keep) r->flags = 0;
	r->buf = 0;
}

/* index of the first free slot; -2 when an oversized record comes first, -1 when the table is full */
int find_slot(const struct rec *r, int n)
{
	int ret;
	int i;

	for (i = 0; i < n; i++) {
		if (slot_free(&r[i])) { ret = i; goto out; }
		if (r[i].len > SLOT_MAX) { ret = -2; goto out; }
	}
	ret = -1;
out:	return ret;
}

/* folded sum of entry idx, -1 when idx is out of range */
int pick_entry(int idx, int n, const struct rec *r)
{
	if (idx >= 0) if (idx < n) return (int)fold16(r[idx].buf, r[idx].len);
	return -1;
}

/* gain of a record kind */
double gain_of(int kind)
{
	return kind > 2 ? 0.0025 : 1048576.5;
}

/* note what a slot holds */
int kind_label(struct rec *r)
{
	if (r->len > SLOT_MAX) return note("overflow", r->len);
	if (r->kind == 0) return note("free", 0);
	return note("used", r->kind);
}

/* clip, then scale by 3/4 */
int rate_limit(int v)
{
	if (v > NOTE_LIMIT) {
		note("clipped", v);
		v = NOTE_LIMIT;
	}
	return scale(v, 3, 2);
}

/* put n bytes into a slot; returns the scaled length */
int store_rec(struct rec *r, unsigned char *p, int n)
{
	if (n > SLOT_MAX) return -1;
	r->buf = p;
	r->len = n;
	r->flags = (int)fold16(p, n) & 0xff;
	return scale(n, 5, 2);
}

/* empty the whole table */
void reset_all(struct rec *r, int n)
{
	int i;

	for (i = 0; i < n; i++) wipe(&r[i], 0);
	note("reset", n);
}

/* grow the payload length by a quarter */
int grow_len(struct rec *r)
{
	r->len = scale(r->len, 5, 2);
	return r->len;
}
