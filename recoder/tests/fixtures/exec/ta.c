/* Fixture of `recoder exec` (tests/test_exec.py e16): a number both builds hold - two characters of a text in one word - that is an
   address inside the file of one build only.
   w_word   hands the address of a word holding 'E', 0, '2', 0 (0x00320045) to an outside function whose prototype is not known, then
            hands on what the word holds. The original carries a large zero-filled array (the number lies inside it), the rebuild
            does not. What an unknown callee may write through a pointer leaves `a word that holds an address` alone: asked of each
            file by itself, the original kept the word and the rebuild had it overwritten - a difference no source has.
   w_ptr    the same with a real pointer in the word (the address of an object of the file): it stays in both builds.
   w_weak   tests a weak reference (`opt_fn`: 0 while nothing defines it - the way libstdc++ asks whether the program has threads),
            hands on the address of a function it never calls (`ext_cb`: a name without a type in the object) and reads an object of
            another unit (`ext_cell`): what a .o leaves open is settled as the linked file it is compared with has it.
   w_conv   converts a double to an unsigned 64-bit integer and back: the compiler runtime helpers have two names each
            (__aeabi_d2ulz = __fixunsdfdi, __aeabi_ul2d = __floatundidf) and a linked file may show either. */
extern int ext_scan(void *p);
extern void ext_put(int v);
extern int opt_fn(void) __attribute__((weak));
extern void ext_cb(void);
extern int ext_cell;

#ifndef REBUILT
static char big[5 << 20];
int w_big(int k) { big[k & 1023] = 1; return big[3]; }
#endif

static int cell;

int w_word(int k)
{
	union { unsigned w; char c[4]; } u;
	u.w = 0x00320045u;
	ext_put(ext_scan(&u));
	ext_put(u.c[0]);
	ext_put(u.c[2]);
	return k;
}

int w_ptr(int k)
{
	int *p = &cell;
	ext_put(ext_scan(&p));
	ext_put(p == &cell);
	return k;
}

int w_weak(int k)
{
	ext_put(opt_fn ? 1 : 2);
	ext_put((int)(unsigned long)&ext_cb);
	return ext_cell + k;
}

double w_conv(double x)
{
	unsigned long long n = (unsigned long long)x;
	ext_put((int)(n >> 32));
	return (double)(n + 1);
}
