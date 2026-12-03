/* vsrc.c - fixture of the lint tests: value sources (where the arguments of a call and the returned value come from).
 * Built twice (regen.sh): as the "original" and, with -DWIP, as a restoration that calls the same functions with the same strings
 * and constants - but passes or returns a value of another origin; and once each in ARM (soft float) and Thumb-2 (hard float) code.
 *   reload      original: note(..., 0) after the comparison told the word matches;  restoration: the count of the box
 *   tail_of     original: returns what find_part() found;                          restoration: the start of the line
 *   level_of    original: ends without a value after note() (a double function);    restoration: return 0
 *   status_of   original: `return;` on the error path after free();                 restoration: return 0
 *   known_zero  the same value written two ways (the result that is known to be 0 / the constant 0): no finding
 *   tails       two calls with their own format against one call with the format chosen before: no finding
 *   pick, mood  a value chosen by ?: against if / else: no finding
 *   clear_gain  0.0 kept in a floating-point register against integer zero words: grade C, not a float constant difference */
struct box { int id; int count; char *name; double gain; };

extern int same_word(const char *a, const char *b);
extern char *find_part(const char *s, const char *part);
extern void put_mark(char *s);
extern void free(void *p);
extern int vprintf(const char *fmt, __builtin_va_list ap);

__attribute__((noinline)) void note(const char *fmt, ...)
{
	__builtin_va_list ap;

	__builtin_va_start(ap, fmt);
	vprintf(fmt, ap);
	__builtin_va_end(ap);
}

int reload(const char *sub, struct box *b)
{
	if (same_word(sub, "RELOAD") != 0) return -1;
#ifndef WIP
	note("reload start(%d)\n", 0);
#else
	note("reload start(%d)\n", b->count);
#endif
	return b->id;
}

char *tail_of(char *line)
{
	char *p = find_part(line, "=");

	if (!p) return 0;
	put_mark(p);
#ifndef WIP
	return p;
#else
	return line;
#endif
}

double level_of(struct box *b)
{
	if (b->count < 0) return -1.0;
	if (b->count <= 8) return b->gain * 0.5;
	note("too many %d\n", b->count);
#ifdef WIP
	return 0;
#endif
}

int status_of(struct box *b)
{
	if (b->id == 0) {
		free(b->name);
#ifndef WIP
		return;
#else
		return 0;
#endif
	}
	return b->count + 1;
}

int known_zero(const char *s, struct box *b)
{
	int r = same_word(s, b->name);

	if (r != 0) return -1;
#ifndef WIP
	note("same %d %d\n", r, b->id);
#else
	note("same %d %d\n", 0, b->id);
#endif
	return 0;
}

int tails(struct box *b)
{
#ifndef WIP
	if (b->id == 1) { note("one %d\n", b->count); return 1; }
	if (b->id == 2) { note("two %d\n", b->count); return 1; }
	return 0;
#else
	const char *f;

	if (b->id == 1) f = "one %d\n";
	else if (b->id == 2) f = "two %d\n";
	else return 0;
	note(f, b->count);
	return 1;
#endif
}

int pick(struct box *b, int n)
{
#ifndef WIP
	int v = n > 5 ? b->count : b->id;
#else
	int v;

	if (n <= 5) v = b->id;
	else v = b->count;
#endif
	note("pick %d of %s\n", v, b->name);
	return v;
}

int mood(struct box *b, int n)
{
	int v = b->count;

#ifndef WIP
	if (n == 0) v = 7;
	put_mark(b->name);
#else
	put_mark(b->name);
	if (!n) v = 7;
#endif
	note("mood %d\n", v);
	return v + n;
}

void clear_gain(struct box *b, int n)
{
#ifndef WIP
	double z = 0.0;

	if (n > 2) z = b->gain * 2.0;
	b->gain = z;
#else
	if (n > 2) b->gain = b->gain * 2.0;
	else __builtin_memset(&b->gain, 0, sizeof b->gain);
#endif
	put_mark(b->name);
}
