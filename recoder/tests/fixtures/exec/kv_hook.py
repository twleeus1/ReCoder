# Hook of the fixture function s_rd (tests/test_exec.py): the answers are given for `read` and `poll` - the function calls the
# fortified variants, which are answered like their base functions and hand over the arguments the base functions take.
N = int(HOOK.get('n', 5))

def rets(E, world):
    def read(lib, E, a):
        assert len(a) == 3, a                      # (fd, buffer, count) - not the destination size __read_chk takes besides
        E.mem.wr(a[1], b'hello'[:N]); return N
    def poll(lib, E, a): return 1 if len(a) == 3 else 0
    return {'read': read, 'poll': poll}

def observe(E, world): return ['rx_seen at %s' % ('known' if E.sym('rx_seen') is not None else 'unknown'), 'function %s' % HOOK['name']]
