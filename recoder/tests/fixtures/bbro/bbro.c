/* Fixture of the block order simulator (recoder bbro): three functions with loops, a switch, calls and branches of even
   odds.  -DVAR marks some branches as likely / rare: other probabilities and block frequencies, the same control flow. */
extern int get(int);
extern void put(int, int);
extern void note(const char *, ...);
struct ev { int code, value, t; };
#ifdef VAR
#define LIKELY(x) __builtin_expect(!!(x), 1)
#define RARE(x) __builtin_expect(!!(x), 0)
#else
#define LIKELY(x) (x)
#define RARE(x) (x)
#endif

int scan(struct ev *e, int n, int *out)
{
    int i, k = 0;
    for (i = 0; i < n; i++) {
        if (RARE(e[i].code == 0))
            continue;
        switch (e[i].code) {
        case 1: note("one %d\n", e[i].value); break;
        case 2: note("two %d\n", e[i].value); break;
        case 3: put(e[i].value, 3); break;
        case 9: if (e[i].value) put(1, 9); else put(0, 9); break;
        default: note("other %d\n", e[i].code); break;
        }
        if (LIKELY(e[i].value > 0)) {
            if (e[i].t == 13)
                out[k++] = e[i].value;
            else if (e[i].t == 14)
                out[k++] = -e[i].value;
            else if (get(e[i].t))
                put(e[i].t, k);
        }
    }
    return k;
}

int pick(int a, int b, int c)
{
    int r = 0;
    if (a > 0) {
        if (LIKELY(b > 0)) r = get(a); else r = get(b);
    } else if (a == 0) {
        r = c;
    } else {
        while (c-- > 0) {
            if (RARE(get(c) < 0))
                break;
            r += c;
        }
    }
    if (r == b)
        note("same\n");
    return r;
}

void poll_loop(int *fds, int n, volatile int *stop)
{
    while (!*stop) {
        int i, got = get(n);
        if (got == 0) {
            note("idle\n");
            continue;
        }
        if (LIKELY(got > 0)) {
            for (i = 0; i < n; i++) {
                if (fds[i] & 1)
                    put(fds[i], i);
                else if (RARE(fds[i] & 2)) {
                    if (get(i) != 1)
                        continue;
                    put(i, 2);
                } else {
                    if (fds[i] & 8)
                        note("err\n");
                    continue;
                }
                fds[i] = 0;
            }
        }
    }
    note("end\n");
}
