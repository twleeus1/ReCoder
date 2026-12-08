/* slots.c - fixture of the lint tests: which local a call gets, and what a computed argument is computed from.
 * Built twice (regen.sh): as the "original" and, with -DWIP, as a restoration that calls the same functions with the same strings
 * and constants; once each in ARM and in Thumb-2 code.
 *   launch       original: the log line prints `where` (the buffer the first snprintf fills);  restoration: `line` (the one the
 *                second and third fill) - both are addresses of locals, at other stack positions in the two builds
 *   launch_same  the same buffers passed the same way, in buffers of other sizes (another frame): no finding
 *   place        original: the name of the indexed shelf (computed from a loaded pointer);  restoration: the name of the spare
 *                shelf, the address the other call site passes on both sides (argument + offset)
 *   place_same   an element of an array inside the object (computed from the argument) on both sides: no finding */
extern int snprintf(char *buf, unsigned size, const char *fmt, ...);
extern void note(const char *fmt, ...);
extern int run_line(const char *line, int flags);
extern const char *base_dir(void);

int launch(const char *name, int repeat)
{
	char where[128];
	char line[160];

	snprintf(where, sizeof where, "%s/bin/%s", base_dir(), name);
	if (repeat > 1) snprintf(line, sizeof line, "(repeat %d; %s) &", repeat, where);
	else snprintf(line, sizeof line, "%s &", where);
	run_line(line, 0);
#ifndef WIP
	note("launch line : %s\n", where);
#else
	note("launch line : %s\n", line);
#endif
	return 0;
}

int launch_same(const char *name, int repeat)
{
#ifndef WIP
	char where[128];
	char line[160];
#else
	char line[224];
	char where[192];
#endif

	snprintf(where, 128, "%s/etc/%s", base_dir(), name);
	if (repeat > 1) snprintf(line, 160, "(again %d; %s) &", repeat, where);
	else snprintf(line, 160, "%s ;", where);
	run_line(line, 1);
	note("same line : %s\n", where);
	return 0;
}

struct shelf { int used; char name[24]; };
struct desk { int count; struct shelf *shelves; struct shelf row[4]; struct shelf spare; };

__attribute__((noinline)) int is_free(struct desk *d, const char *name, int kind)
{
	return d->count > kind && name[0] != 0;
}

int place(struct desk *d, int idx, int mode)
{
	if (mode == 0) return is_free(d, d->spare.name, 1);
	d->count++;
#ifndef WIP
	return is_free(d, d->shelves[idx].name, 1);
#else
	return is_free(d, d->spare.name, 1);
#endif
}

int place_same(struct desk *d, int idx, int mode)
{
	if (mode == 0) return is_free(d, d->spare.name, 2);
	d->count++;
	return is_free(d, d->row[idx].name, 2);
}
