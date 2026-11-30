/* Fixture of the double-word (64-bit) compares of lint (tests/test_fixtures.py). Written for this purpose.
 *
 *   wide_orig.o / wide_wip.o         compiled as is / with -DWIP, ARM code        (cmp ; cmpeq ; b<cond>  and  cmp ; sbcs ; b<cond>)
 *   wide_t2_orig.o / wide_t2_wip.o   the same in Thumb-2 code                     (cmp ; it eq ; cmpeq ; b<cond>)
 * Build (regen.sh next to this file):  arm-linux-gnueabi-gcc-4.9 -O2 -c wide.c [-DWIP] [-march=armv7-a -mthumb]
 *
 * Every function polls ready() and gives up with a note after comparing the time that has passed with a limit. Calls, strings and
 * constants are the same on both sides; what differs is the comparison:
 *   wait_unsigned  the original gives up while LESS than the limit has passed (the kind of slip an original can have - a restoration
 *                  that writes what was meant behaves differently), the restoration once the limit has passed: the branch of an
 *                  unsigned 64-bit compare goes the other way
 *   wait_signed    the same with signed 64-bit values
 *   wait_layout    the same comparison on both sides; the restoration only lays the blocks out the other way round (the branch
 *                  condition is the opposite one, to the opposite block): no finding
 *   wait_narrow    the original compares the low 32 bits only, the restoration all 64: another comparison, not a reversed one
 *   wait_small     the reversed compare with a small limit (the constant fits an immediate; with exchanged operands both of its
 *                  words are in registers all the same)
 */
extern unsigned long long ticks(void);
extern long long stamp(void);
extern int ready(int fd);
extern void pause_us(int us);
extern void note(const char *fmt, ...);

int wait_unsigned(int fd)
{
    unsigned long long t0 = ticks();
    while (!ready(fd)) {
        pause_us(1);
#ifndef WIP
        if (ticks() - t0 < 1000) { note("unsigned: no answer from %d\n", fd); return -110; }
#else
        if (ticks() - t0 >= 1000) { note("unsigned: no answer from %d\n", fd); return -110; }
#endif
    }
    return 0;
}

int wait_signed(int fd)
{
    long long t0 = stamp();
    while (!ready(fd)) {
        pause_us(1);
#ifndef WIP
        if (stamp() - t0 < 100000) { note("signed: no answer from %d\n", fd); return -110; }
#else
        if (stamp() - t0 >= 100000) { note("signed: no answer from %d\n", fd); return -110; }
#endif
    }
    return 0;
}

int wait_layout(int fd)
{
    unsigned long long t0 = ticks();
    while (!ready(fd)) {
        pause_us(1);
#ifndef WIP
        if (ticks() - t0 >= 1000) { note("layout: no answer from %d\n", fd); return -110; }
#else
        if (__builtin_expect(ticks() - t0 >= 1000, 1)) { note("layout: no answer from %d\n", fd); return -110; }
#endif
    }
    return 0;
}

int wait_narrow(int fd)
{
    unsigned long long t0 = ticks();
    while (!ready(fd)) {
        pause_us(1);
#ifndef WIP
        if ((unsigned)(ticks() - t0) >= 1000) { note("narrow: no answer from %d\n", fd); return -110; }
#else
        if (ticks() - t0 >= 1000) { note("narrow: no answer from %d\n", fd); return -110; }
#endif
    }
    return 0;
}

int wait_small(int fd)
{
    unsigned long long t0 = ticks();
    while (!ready(fd)) {
        pause_us(1);
#ifndef WIP
        if (ticks() - t0 < 100) { note("small: no answer from %d\n", fd); return -110; }
#else
        if (ticks() - t0 >= 100) { note("small: no answer from %d\n", fd); return -110; }
#endif
    }
    return 0;
}
