/* Fixture of the jump-table comparison (recoder/switches.py): which case value leads to which body, and in which order the case
   bodies stand in the source. Compiled twice - as it is (the original) and with -DWIP (a restoration that differs in one way per
   function). The two branches of every #if have as many lines, so the line numbers behind them agree.
   -DSTUBS: the functions the others call, compiled without debug information. */
#ifdef STUBS
int sink(int a) { return a; }
int note(int a) { return a + 1; }
int mark(int a) { return a + 2; }
#else
extern int sink(int);
extern int note(int);
extern int mark(int);

int same(int k, int a)                                  /* nothing differs */
{
    switch (k) {
    case 0: a = sink(a + 10); break;
    case 1: a = note(a + 20); break;
    case 2: a = mark(a + 30); break;
    case 3: a = sink(a) + note(41); break;
    case 4: a = mark(a) + note(51); break;
    case 5: a = sink(a) + mark(61); break;
    default: a = -1;
    }
    return sink(a);
}

int order(int k, int a)                                 /* the case bodies are written in another order: every body at its case */
{
    switch (k) {
#ifdef WIP
    case 0:
        a = sink(a) + note(101) + mark(102);
        break;
    case 1: case 2:
        a = note(a) + mark(201) + sink(202);
        break;
#else
    case 1: case 2:
        a = note(a) + mark(201) + sink(202);
        break;
    case 0:
        a = sink(a) + note(101) + mark(102);
        break;
#endif
    case 3:
        a = mark(a) + sink(301);
        break;
    case 4:
        a = sink(a) + sink(401);
        break;
    case 5:
        a = note(a) + note(501);
        break;
    default:
        a = -1;
    }
    return sink(a);
}

#ifdef WIP
#define A 1
#define B 0
#else
#define A 0
#define B 1
#endif
int labels(int k, int a)                                /* two case labels are exchanged: another program */
{
    switch (k) {
    case A:
        a = sink(a) + note(111) + mark(112) + sink(113);
        break;
    case B:
        a = mark(a) + mark(211) + note(212) + note(213);
        break;
    case 2:
        a = mark(a) + sink(311);
        break;
    case 3:
        a = sink(a) + sink(411);
        break;
    case 4:
        a = note(a) + note(511);
        break;
    case 5:
        a = note(a) + mark(611);
        break;
    default:
        a = -1;
    }
    return sink(a);
}

int plain(int k, int a)                                 /* a switch the compiler turns into compares: no table */
{
    switch (k) {
    case 0: return sink(a);
    case 7: return note(a);
    }
    return a;
}
#endif
