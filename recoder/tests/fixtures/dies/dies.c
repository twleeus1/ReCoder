/* Fixture of the debug-information entry order (dies.py) and of the early order (early.py).
   The abstract instance of an inline function is written into .debug_info when the compiler first inlines it, so the order
   of those entries follows the order in which the early passes take the functions.  With -DWIP `second` holds a call of
   `scale` in an arm that is never taken: the early inliner expands it there before the arm is folded away, so `scale` is
   first inlined in `second` instead of in `third` - the code of every function, the line rows and the sizes are those of the
   plain compile, only the entries of .debug_info stand in another order.  */
extern int sink(int);
extern int table[];

static inline int twice(int x) { return x + x; }
static inline int scale(int x) { return x * 3 + 1; }
static inline int clip(int x) { return x > 255 ? 255 : x; }

int leaf(int a) { return a ^ 0x55; }

int first(int a)
{
    return sink(twice(a));
}

int second(int a)
{
#ifdef WIP
    if (__FUNCTION__[0] == 0) return scale(a);
#endif
    return sink(clip(a) + leaf(a));
}

int third(int a)
{
    return sink(scale(a) + twice(a));
}

static int helper(int a) { return sink(a) + table[a & 3]; }

int (*pick(int which))(int)
{
    return which ? helper : leaf;
}

int top(int a)
{
    return first(a) + second(a) + third(a) + helper(a);
}
