/* Fixture of `recoder exec` / `recoder lint` (tests/test_exec.py e12 - e14): small functions written for these tests.
   w_after     an event with junk on one side (the original reads r without a value for k <= 5 and hands over stack junk, the rebuild
               starts it with k) and, behind it, a call whose argument differs between the builds - a difference, not `uninit`
   w_after_eq  the same without the difference behind: `uninit`
   w_far       a call out of an object whose zero-filled data is larger than a branch reaches (the slots of outside functions are laid
               next to the code)
   w_page      hands over the page of a pointer found in a block of the world: a callback of the world is one address in every file
   w_range     a range test `(unsigned)(x - 193) <= 18` with a bit mask behind it: the worlds draw the values of the range
   w_width     hands over a converted number as a whole word (original) or narrowed to a byte (-DREBUILT): `argument width` of lint
   w_args      the difference a hook shows with the arguments it chose
   w_free      free() of a pointer that is null for k <= 5: the original calls it in any case, the rebuild tests the pointer first - the
               same behaviour (free(NULL) does nothing); w_free_miss: the rebuild never frees - a difference
   w_heap      reads behind a small block: what an earlier run left in the heap is not there
   w_five      a call with a fifth argument on the stack, which the callee takes into a register before its first branch */
extern int ext_get(int key);
extern void ext_put(int v);
extern int ext_open(const char *path, const char *mode);
extern int ext_use(unsigned v, char *b, int n);
extern double ext_num(const char *s);

int w_after(int k)
{
#ifdef REBUILT
	int r = k;
#else
	int r;
#endif
	if (k > 5) r = ext_get(k);
	ext_put(r);
#ifdef REBUILT
	ext_open("log.txt", "w");
#else
	ext_open("log.txt", "a");
#endif
	return 0;
}

int w_after_eq(int k)
{
#ifdef REBUILT
	int r = k;
#else
	int r;
#endif
	if (k > 5) r = ext_get(k);
	ext_put(r);
	ext_open("log.txt", "a");
	return 0;
}

static char big[17 << 20];
#ifdef REBUILT
static char more[3 << 12];
int w_pad(int k) { more[k & 4095] = 2; return more[7]; }
#endif
int w_far(int k)
{
	big[k & 1023] = 1;
	return ext_get(k) + big[3];
}

int w_page(void **p)
{
	return ext_get((int)((unsigned long)p[0] >> 12)) + ext_get((int)((unsigned long)p[1] >> 12));
}

int w_range(int x)
{
	unsigned d = (unsigned)x - 193u;
	if (d > 18u) return ext_get(0);
	if ((0x41041u >> d) & 1) return ext_get(x);
	return ext_get(1);
}

__attribute__((noinline)) int use3(unsigned v, char *b, int n) { return ext_use(v + n, b, b[0]); }
int w_width(const char *s, char *b)
{
#ifdef REBUILT
	return use3((unsigned char)ext_num(s), b, 4) + 1;
#else
	return use3((unsigned)ext_num(s), b, 4) + 1;
#endif
}

int w_args(int n, char **v)
{
#ifdef REBUILT
	if (n == 3 && v[1][0] == '@') return ext_get(n + 1);
#endif
	return ext_get(n);
}

extern void *malloc(unsigned n);
extern void free(void *p);
int w_free(int k)
{
	char *p = k > 5 ? malloc(8) : 0;
	ext_put(k);
#ifdef REBUILT
	if (p) free(p);
#else
	free(p);
#endif
	return 0;
}

int w_free_miss(int k)
{
	char *p = k > 5 ? malloc(8) : 0;
	ext_put(k);
#ifndef REBUILT
	free(p);
#endif
	return 0;
}

int w_heap(int k)
{
	char *p = malloc(k > 5 ? 64 : 8);
	return ext_get(p[40]);
}

__attribute__((noinline)) int five(int a, int b, int c, int d, int e)
{
	int t = e;
	if (a > 3) t += b;
	return ext_get(t + c + d);
}
int w_five(int k)
{
#ifdef REBUILT
	return five(k, 1, 2, 3, 5);
#else
	return five(k, 1, 2, 3, 4);
#endif
}
