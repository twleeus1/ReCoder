"""Diagnostic copy of a GCC compiler proper (cc1 / cc1plus, ELF or PE) in which __builtin_expect stands for another probability.

GCC before 4.9 has no `--param builtin-expect-probability`: the probability that `__builtin_expect(c, 1)` gives a branch is the hit rate
of the "__builtin_expect" entry in the predictor table of the compiler (predict.c, predictor_info[] = {name, hitrate, flags}; the hit
rate is counted in 1/10000 and is 9996 there, so a branch can only be made "practically always" or "practically never"). The option of
later versions does nothing else than replace that hit rate by percent * 100, so a copy of the compiler proper with that one number
changed behaves like the later compiler given the option - every other byte, and so all other code generation, is the same.

  find(data)            -> dict(offset of the hit-rate field, hitrate now, pointer size, entry index) | raises ExpectPatchError
  patched(data, pct)    -> bytes with the hit rate set to pct per cent
  write(src, dst, pct)  -> writes the patched copy (executable), returns find() of the source

The table is found by its content: the address of the string "__builtin_expect" stored in a slot that is followed by (hitrate, flags)
and has neighbours of the same shape, the first of them named "combined". Formats: ELF (32 / 64 bit, either byte order) and PE
(PE32 / PE32+) whose slots hold the address itself - a position-independent ELF executable that keeps it in relocations is not handled
(such compilers are recent enough to have the option).
The copy is for diagnosis in a work directory only (probe); the toolchain itself is never written to, and nothing built with the copy is
a result - a probability found this way has to be reached with a natural source form."""
import os, struct

NAME = b'__builtin_expect'
BASE = 10000                # REG_BR_PROB_BASE: hit rates are counted in 1/10000


class ExpectPatchError(Exception):
    pass


def _layout(b):
    """-> (pointer size, byte order '<' | '>', [(file offset, virtual address, size in the file)])."""
    if b[:4] == b'\x7fELF':
        ps = 4 if b[4] == 1 else 8; bo = '<' if b[5] == 1 else '>'
        if ps == 4: segoff, segsz, nseg = struct.unpack_from(bo + 'I', b, 28)[0], *struct.unpack_from(bo + 'HH', b, 42)
        else: segoff, segsz, nseg = struct.unpack_from(bo + 'Q', b, 32)[0], *struct.unpack_from(bo + 'HH', b, 54)
        segs = []
        for i in range(nseg):
            o = segoff + i * segsz
            if ps == 4: typ, off, va, pa, fsz = struct.unpack_from(bo + 'IIIII', b, o)
            else: typ, fl, off, va, pa, fsz = struct.unpack_from(bo + 'IIQQQQ', b, o)
            if typ == 1 and fsz: segs.append((off, va, fsz))
        return ps, bo, segs
    if b[:2] == b'MZ' and len(b) > 0x40:
        pe = struct.unpack_from('<I', b, 0x3c)[0]
        if b[pe:pe + 4] != b'PE\0\0': raise ExpectPatchError('not a PE image')
        nsec, optsz = struct.unpack_from('<H', b, pe + 6)[0], struct.unpack_from('<H', b, pe + 20)[0]; opt = pe + 24
        magic = struct.unpack_from('<H', b, opt)[0]
        if magic == 0x10b: ps = 4; base = struct.unpack_from('<I', b, opt + 28)[0]
        elif magic == 0x20b: ps = 8; base = struct.unpack_from('<Q', b, opt + 24)[0]
        else: raise ExpectPatchError('unknown PE optional header %#x' % magic)
        segs = []
        for i in range(nsec):
            o = opt + optsz + 40 * i; vsz, va, rsz, roff = struct.unpack_from('<IIII', b, o + 8)
            if rsz and roff: segs.append((roff, base + va, rsz))
        return ps, '<', segs
    raise ExpectPatchError('neither an ELF nor a PE file')


def find(b):
    """Where the hit rate of __builtin_expect sits in the bytes of a compiler proper -> dict(offset, hitrate, ptr, index)."""
    ps, bo, segs = _layout(b)
    def va_of(off):
        for o, va, n in segs:
            if o <= off < o + n: return va + off - o
    def off_of(va):
        for o, v, n in segs:
            if v <= va < v + n: return o + va - v
    def name_at(va):
        o = off_of(va)
        if o is None: return None
        e = b.find(b'\0', o, o + 64)
        s = b[o:e] if e > o else b''
        return s if s and all(32 <= c < 127 for c in s) else None
    pf = bo + ('I' if ps == 4 else 'Q'); ent = ps + 8
    def entry(o):
        """(name, hitrate, flags) of a table entry at file offset o, or None when it does not look like one."""
        if o < 0 or o + ent > len(b): return None
        n = name_at(struct.unpack_from(pf, b, o)[0]); h, f = struct.unpack_from(bo + 'ii', b, o + ps)
        return (n, h, f) if (n and 0 <= h <= BASE and f in (0, 1)) else None
    hits = []; i = -1; nstr = 0
    while True:
        i = b.find(b'\0' + NAME + b'\0', i + 1)
        if i < 0: break
        va = va_of(i + 1)
        if va is None: continue
        nstr += 1; pat = struct.pack(pf, va); j = -1
        while True:
            j = b.find(pat, j + 1)
            if j < 0: break
            e = entry(j)
            if not e or not e[1]: continue
            k = 0
            while entry(j - (k + 1) * ent): k += 1                 # walk back to the start of the table
            first = entry(j - k * ent)
            if k and first[0] == b'combined' and entry(j + ent): hits.append(dict(offset=j + ps, hitrate=e[1], ptr=ps, index=k, order=bo))
    if not nstr: raise ExpectPatchError('the string "%s" is not in the file - not a GCC compiler proper (cc1 / cc1plus)' % NAME.decode())
    if not hits: raise ExpectPatchError('the predictor table was not found (no slot holds the address of "%s" in front of a hit rate - another table layout, or a position-independent executable that keeps the address in relocations)' % NAME.decode())
    if len(hits) > 1: raise ExpectPatchError('%d places look like the predictor entry - not patched' % len(hits))
    return hits[0]


def patched(b, percent, at=None):
    """The bytes with the hit rate of __builtin_expect set to `percent` per cent (1..99; HITRATE of predict.c = percent * 100)."""
    if not 0 < percent < 100: raise ExpectPatchError('probability %r is outside 1..99' % (percent,))
    at = at or find(b); out = bytearray(b)
    struct.pack_into(at['order'] + 'i', out, at['offset'], int(percent) * BASE // 100)
    return bytes(out)


def write(src, dst, percent):
    """Write the patched copy of compiler proper `src` to `dst` (made executable) -> find() of the source."""
    with open(src, 'rb') as f: b = f.read()
    at = find(b); tmp = '%s.tmp%d' % (dst, os.getpid())
    with open(tmp, 'wb') as f: f.write(patched(b, percent, at))
    os.chmod(tmp, 0o755); os.replace(tmp, dst)
    return at


if __name__ == '__main__':
    import sys
    if len(sys.argv) == 2:
        with open(sys.argv[1], 'rb') as f: print(find(f.read()))
    elif len(sys.argv) == 4: print(write(sys.argv[1], sys.argv[2], int(sys.argv[3])))
    else: sys.exit('usage: python -m recoder.tools.expectpatch <cc1> [<copy> <percent>]')
