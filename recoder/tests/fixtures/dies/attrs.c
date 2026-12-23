/* Fixture of the attributes of the debug-information entries (dies.attr_diff).
   An entry of .debug_info can stand at the place of the original and still not be the original's: with -DWIP `full` and
   `empty` are declared `static inline` - their abstract instances carry DW_AT_inline 3 (declared inline and inlined) instead
   of 1 (inlined, not declared inline) - and the parameter of `scale` is unsigned instead of int.  The code of every function,
   the line rows, the order of the entries and the size of every section are those of the plain compile; three attribute
   values of .debug_info differ.  */
#ifdef WIP
#define INL inline
#define PT unsigned
#else
#define INL
#define PT int
#endif
extern int sink(int);

static INL int full(int id);
static INL int empty(int id);
static inline int get(int id) { return id * 3; }

unsigned both(unsigned u, int i) { return u + (unsigned)i; }

int push(int id)
{
    if (full(id)) return -1;
    return sink(get(id));
}

int pop(int id)
{
    if (empty(id)) return -1;
    return sink(id);
}

static INL int full(int id)
{
    return id > 7;
}

static INL int empty(int id)
{
    return id < 1;
}

int scale(PT n)
{
    return sink((int)n + 1);
}
