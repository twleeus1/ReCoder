// Fixture of a callee that returns bool (test_exec e22): the original tests the whole result word (`cmp r0, #0`), the
// restoration - which took the callee for a function that returns int - tests its low byte (`tst r0, #255`). The same program as
// long as the callee returns 0 or 1; a world that answers the call with 256 or -1 tells them apart. gate_level does the same with
// a callee that does return int: there the difference is one.
#ifdef REBUILT
#define bool int
#endif
#include "bo.h"
#undef bool
int gate(int x)
{
#ifdef REBUILT
    if ((unsigned char)ready(x) == 0) return note(1);
#else
    if (!ready(x)) return note(1);
#endif
    return note(2) + x;
}
int gate_level(int x)
{
#ifdef REBUILT
    if ((unsigned char)level(x) == 0) return note(3);
#else
    if (level(x) == 0) return note(3);
#endif
    return note(4) + x;
}
