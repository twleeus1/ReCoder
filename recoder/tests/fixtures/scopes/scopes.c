/* Fixture of the scope-tree comparison (recoder/scopes.py): what the debug information says about the inlined calls and the nested
   scopes of a function and the line table does not. Compiled twice - as it is (the original) and with -DWIP (a restoration that
   differs in one way per function). The two branches of every #if have as many lines, so the line numbers behind them agree.
   -DSTUBS: the functions the others call, compiled without debug information. */
#ifdef STUBS
int sink(int a) { return a; }
int note(int a) { return a + 1; }
#else
extern int sink(int);
#ifdef WIP
#define SWAP(p, q) q p

#else
#define SWAP(p, q) p q
extern int note(int);
#endif

static inline int twice(int a) { return sink(a) + sink(a + 1); }
static inline int pick(int a) { return twice(a) ^ 5; }
#ifdef WIP
static inline int
moved(int a) { return sink(a) - 3; }
#else
static inline int moved(int a)
{ return sink(a) - 3; }
#endif

int same(int a) { return pick(a) + twice(a + 2); }      /* nothing differs: a nested and a plain call site */

int call_line(int a)                                    /* the call sits on another line */
{
#ifdef WIP
	return
	    twice(a) + 1;
#else
	return twice(a)
	    + 1;
#endif
}

int call_order(int a, int b)                            /* the same call sites in the other order */
{
	SWAP(int x = twice(a);, int y = pick(b);)
	return x * y;
}

int extra_block(int a)                                  /* WIP has no prototype of note(): the call declares it in the nested scope */
{
	if (a > 2) { a += twice(a); a = note(a); }
	return a;
}

int inline_only(int a)                                  /* inlined in the original, written out in the rebuild */
{
#ifdef WIP
	return (sink(a) + sink(a + 1)) * 7;
#else
	return twice(a) * 7;
#endif
}

int decl_line(int a) { return moved(a) * 2; }           /* the inlined callee is declared on another line */
#endif
