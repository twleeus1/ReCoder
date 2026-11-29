/* Fixture of the semantic check of candidates (lint.state / lint.moved_away; tests/test_fixtures.py). Written for this purpose.
 *
 *   cand_orig.o    compiled as is            - the "original"
 *   cand_base.o    -DWIP                     - the restoration as it stands: each function is written another way and compiles to
 *                                              other code, but does the same (no lint A / B item)
 * Candidates = the restoration with one edit that brings the code closer to the original in bytes or not, and changes what it does:
 *   cand_cut.o     -DWIP -DCUT               - `feed` no longer makes the trace() call that the original makes
 *   cand_ptr.o     -DWIP -DPTR               - `worker` ends with leave(&ret); the original passes 0
 *   cand_static.o  -DWIP -DSTATIC            - the buffer of `label` becomes a static object of another size
 * and one that changes nothing of that kind:
 *   cand_good.o    -DWIP -DGOOD              - `feed` written as in the original (it matches), `label` with two statements exchanged
 * Build (regen.sh next to this file):  arm-linux-gnueabi-gcc-4.9 -O2 -c cand.c [-DWIP [-DCUT | -DPTR | -DSTATIC | -DGOOD]]
 */
struct pkt { long long ts; int len; int spare; };
extern int read_block(int fd, void *p, int n);
extern void trace(const char *fmt, ...);
extern void leave(void *ret);
extern void fill(char *p, int n);
extern int put(const char *s);

int feed(int fd, long long *stamp)
{
    struct pkt pkt; int n = 0;
#if !defined(WIP) || defined(GOOD)
    while (read_block(fd, &pkt, sizeof(pkt)) == sizeof(pkt)) {
        if (pkt.len == 0) continue;
        trace("seq %lld accepted\n", pkt.ts);
        *stamp = pkt.ts;
        n++;
    }
    return n;
#else
    for (;;) {
        int got = read_block(fd, &pkt, sizeof(pkt));
        if (got == sizeof(pkt) && pkt.len != 0) {
            n++;
#ifndef CUT
            trace("seq %lld accepted\n", pkt.ts);
#endif
            *stamp = pkt.ts;
        } else if (got != sizeof(pkt))
            return n;
    }
#endif
}

void *worker(void *arg)
{
    int ret = 0; char buf[32];
#ifndef WIP
    int n;
    while ((n = read_block(*(int *)arg, buf, sizeof(buf))) > 0) ret += n;
#else
    int n = 0;
    do {
        ret += n;
        n = read_block(*(int *)arg, buf, sizeof(buf));
    } while (n > 0);
#endif
    trace("worker done %d\n", ret);
#if defined(WIP) && defined(PTR)
    leave(&ret);
#else
    leave(0);
#endif
    return 0;
}

int label(int code)
{
#if defined(WIP) && defined(STATIC)
    static char buf[256];
#else
    char buf[16];
#endif
    fill(buf, sizeof(buf));
#ifndef WIP
    buf[0] = code ? 'b' : 'i';
    buf[1] = 0;
    return put(buf);
#elif !defined(GOOD)
    buf[1] = 0;
    if (code) buf[0] = 'b'; else buf[0] = 'i';
    return put(buf);
#else
    if (code) buf[0] = 'b'; else buf[0] = 'i';
    buf[1] = 0;
    return put(buf);
#endif
}
