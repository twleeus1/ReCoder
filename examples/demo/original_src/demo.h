/* demo.h - a tiny record table. Written for the ReCoder example project (MIT licence, see LICENSE of the repository). */
#ifndef DEMO_H
#define DEMO_H

#define SLOT_MAX   100          /* longest payload a slot accepts */
#define NOTE_LIMIT 250000       /* larger values are clipped */

struct rec {
	int kind;                   /* 0 = free slot */
	int len;                    /* payload length */
	int flags;
	unsigned char *buf;         /* payload */
};

/* util.c */
extern int note_total;
int note(const char *tag, int v);
unsigned int fold16(const unsigned char *p, int n);
int clamp_to(int v, int lo, int hi);

/* codec.c */
int find_slot(const struct rec *r, int n);
int pick_entry(int idx, int n, const struct rec *r);
double gain_of(int kind);
int kind_label(struct rec *r);
int rate_limit(int v);
int store_rec(struct rec *r, unsigned char *p, int n);
void reset_all(struct rec *r, int n);
int grow_len(struct rec *r);

/* main.c */
int demo_entry(void);

#endif
