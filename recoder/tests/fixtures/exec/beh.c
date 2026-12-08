/* Fixture of `recoder exec`: one source, two builds. -DREBUILT is the "rebuild": a function named d_* then behaves differently
   for some input, a function named s_* does the same in another way. Everything named ext_* is outside (answered by the world). */
extern int ext_get(int key);
extern void ext_emit(const char *text);
extern void ext_log(int level, const char *fmt, ...);
extern void ext_put(int a, unsigned long long b);
extern double strtod(const char *, char **);
extern int sprintf(char *, const char *, ...);
extern int strcmp(const char *, const char *);
int g_state[4];
int g_mode;

#ifdef REBUILT
#define R(a, b) (b)
#else
#define R(a, b) (a)
#endif

/* same: other arithmetic, the two globals stored in the other order */
int s_sum(int n, int k)
{
	int i, sum = 0;
	if (n > 8) n = 8;
#ifdef REBUILT
	for (i = 0; i < n; i++) { int t = ext_get(i); sum += t + t + t; }
	g_state[1] = k; g_state[0] = sum;
#else
	for (i = 0; i < n; i++) sum += 3 * ext_get(i);
	g_state[0] = sum; g_state[1] = k;
#endif
	return sum + k;
}

/* differs for one value of k: the constant handed to the log */
int d_const(int k)
{
	int v = 0;
	switch (k) { case 3: v = 4; break; case 7: v = R(2, 1); break; case 12: v = 9; break; }
	ext_log(1, "mode %d of %d\n", v, k);
	return v;
}

/* differs for a negative number that parses to its end: needs strtod with the end pointer */
int d_parse(const char *s)
{
	char *end;
	double v = strtod(s, &end);
	if (end == s || *end) { ext_emit("not a number"); return -1; }
	if ((int)v < 0) { ext_emit(R("size too small", "out of range")); return -2; }
	return (int)v * 2;
}

/* differs in text built in a buffer on the stack */
void d_text(int a, int b)
{
	char buf[48];
	sprintf(buf, R("v=%d/%03d", "v=%d/%3d"), a, b & 0xff);
	ext_emit(buf);
}

/* same text, built another way */
void s_text(int a)
{
	char buf[48];
#ifdef REBUILT
	sprintf(buf, "%s%d]", "[n=", a);
#else
	sprintf(buf, "[n=%d]", a);
#endif
	ext_emit(buf);
}

/* a string compared with words the world has to find */
int d_word(const char *s)
{
	if (strcmp(s, "open") == 0) return ext_get(1);
	if (strcmp(s, "close") == 0) return ext_get(R(2, 3));
	return 0;
}

/* never ends when the global says so */
int s_loop(int k)
{
	while (g_mode == 5) k++;
	return ext_get(k);
}

/* the helper is a function of its own in the rebuild only */
#ifdef REBUILT
__attribute__((noinline)) void helper(int k) { ext_emit("helper"); ext_put(k, 0x100000002ULL * (unsigned)k); }
#else
static inline __attribute__((always_inline)) void helper(int k) { ext_emit("helper"); ext_put(k, 0x100000002ULL * (unsigned)k); }
#endif
int s_follow(int k)
{
	helper(k + 1);
	return k;
}

/* floating point: argument and result */
__attribute__((noinline)) double d_scale(double x, int n) { return x * n + R(0.5, n == 3 ? 0.25 : 0.5); }
double s_user(double x) { return d_scale(x, 3) + 1.0; }
