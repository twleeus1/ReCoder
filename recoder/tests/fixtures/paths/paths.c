/* Fixture of the path facts of lint (tests/test_fixtures.py). Written for this purpose.
 *
 *   paths_orig.o   compiled as is                 - the "original"
 *   paths_wip.o    compiled with -DWIP            - a restoration that calls the same functions with the same arguments and uses the
 *                                                   same constants, but takes another path between the calls
 * Build (regen.sh next to this file):  arm-linux-gnueabi-gcc-4.9 -O2 -c paths.c [-DWIP]
 *
 *   pump         an empty event skips reset() in the original (`continue`); the restoration always calls it
 *   pump_inline  the same with an inlined memset: no call differs at all, only whether the stores run
 *   drain        equal on both sides apart from the block layout (the restoration writes the test the other way round): no finding
 */
struct ev { unsigned short type, code; int value; int spare; };
extern int next_event(int fd, struct ev *e, int n);
extern void note(const char *fmt, ...);
extern void reset(struct ev *e);
extern void *memset(void *, int, unsigned);

int pump(int fd, void (*cb)(struct ev *, void *), void *arg)
{
    struct ev e[3]; int n = 0;
    for (;;) {
        if (next_event(fd, e, 3) <= 0) break;
        switch (e[0].code) {
        case 1: note("up %d\n", e[0].value); break;
        case 2: note("down %d\n", e[0].value); break;
        }
#ifndef WIP
        if (e[0].code == 0) continue;
        if (cb) cb(e, arg);
#else
        if (e[0].code != 0) {
            if (cb) cb(e, arg);
        }
#endif
        reset(e);
        n++;
    }
    return n;
}

int pump_inline(int fd, void (*cb)(struct ev *, void *), void *arg)
{
    struct ev e[3]; int n = 0;
    for (;;) {
        if (next_event(fd, e, 3) <= 0) break;
        switch (e[0].code) {
        case 1: note("up %d\n", e[0].value); break;
        case 2: note("down %d\n", e[0].value); break;
        }
#ifndef WIP
        if (e[0].code == 0) continue;
        if (cb) cb(e, arg);
#else
        if (e[0].code != 0) {
            if (cb) cb(e, arg);
        }
#endif
        memset(e, 0, sizeof(e));
        n++;
    }
    return n;
}

int drain(int fd)
{
    struct ev e[1]; int n = 0;
#ifndef WIP
    while (next_event(fd, e, 1) > 0) {
        if (e[0].type == 7) { note("skip %d\n", e[0].value); continue; }
        reset(e);
        n++;
    }
#else
    for (;;) {
        if (next_event(fd, e, 1) <= 0) break;
        if (e[0].type != 7) { reset(e); n++; }
        else note("skip %d\n", e[0].value);
    }
#endif
    return n;
}
