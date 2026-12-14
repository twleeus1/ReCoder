/* Fixture of the stack-frame figures (recoder/frames.py) and of two readings of the jump tables (recoder/switches.py).
   Compiled twice - as it is (the original) and with -DWIP (a restoration that differs in one way per function) -, each as ARM
   and as Thumb-2 code. The two branches of every #if have as many lines.
   -DSTUBS: the functions the others call. */
#ifdef STUBS
int sink(int a) { return a; }
int take(int *p, int n) { return p[0] + n; }
#else
extern int sink(int);
extern int take(int *p, int n);

int swapped(int k)                                      /* two locals of one size declared the other way round: the frame is the same, their slots are exchanged */
{
#ifdef WIP
    int b[8]; int a[8];
#else
    int a[8]; int b[8];
#endif
    take(a, 8); take(b, 8);
    a[1] += b[2]; b[3] += a[4];
    take(b, 4); take(a, 4);
    return a[k & 7] + b[(k >> 3) & 7];
}

int larger(int k)                                       /* one local more: the frame is larger */
{
    int a[8];
#ifdef WIP
    int c[6];
    take(c, 6);
    k += c[k & 3];
#else
    k += 6;
    k += sink(k & 3);
    k -= 1;
#endif
    take(a, 8);
    return a[k & 7];
}

int steady(int k)                                       /* another constant, the same frame and slots */
{
    int a[8];
    take(a, 8);
#ifdef WIP
    return a[k & 7] + 5;
#else
    return a[k & 7] + 4;
#endif
}

struct wide { int v[12]; };
int byvalue(struct wide w, int k)                       /* a structure passed by value: the argument registers are stored above the frame */
{
    int a[8];
    take(a, 8);
#ifdef WIP
    return a[k & 7] + w.v[2] + 1;
#else
    return a[k & 7] + w.v[2] + 2;
#endif
}

int pretest(int k, int a)                               /* one value is tested in front of the switch: that branch is no bound check */
{
    a = sink(a) + 3;
    if (k == 153) return sink(a + 7);
    switch (k) {
    case 150: a = sink(a + 10); break;
    case 151: a = sink(a + 20) + sink(21); break;
    case 152: a = sink(a + 30) + sink(31) + sink(32); break;
    case 154: a = sink(a + 40) + sink(a); break;
    case 155: a = sink(a + 50) + sink(51) + sink(a); break;
#ifdef WIP
    case 156: a = sink(a + 61); break;
#else
    case 156: a = sink(a + 60); break;
#endif
    default: a = -1;
    }
    return sink(a);
}

int onesided(int k, int a)                              /* a switch on one side, two compares on the other: a table only the original has */
{
#ifdef WIP
    if (k == 0) a = sink(a + 10);
    else if (k == 5) a = sink(a) + sink(61);
    else a = -1;
    k = 0;
    k = 0;
    k = 0;
    k = 0;
    k = 0;
    k = 0;
#else
    switch (k) {
    case 0: a = sink(a + 10); break;
    case 1: a = sink(a + 20) + sink(21); break;
    case 2: a = sink(a + 30) + sink(31) + sink(32); break;
    case 3: a = sink(a) + sink(41); break;
    case 4: a = sink(a) + sink(51) + sink(a); break;
    case 5: a = sink(a) + sink(61); break;
    default: a = -1;
    }
#endif
    return sink(a);
}
#endif
