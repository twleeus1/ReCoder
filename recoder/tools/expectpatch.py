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
a result - a probability found this way has to be reached with a natural source form.

Marked branches only (`recoder isolate`): with one hit rate for every __builtin_expect of a compile, the ones a function carries by
itself (header code it inlines) move together with a marked branch. The compiler predicts an expectation at two call sites of
predict_edge_def - one for an expected value of zero, one for any other - both with the predictor "__builtin_expect". A second kind
of copy changes the predictor constant of the non-zero site to a table entry nothing else reads (a first-match entry in front of
"__builtin_expect": "loop iterations", whose predictions never take their probability from the table) and gives that entry the hit
rate: `__builtin_expect(c, 1)` then stands for N per cent, `__builtin_expect(c, 0)` for what it always stood for. Sources written
so that every expectation of their own is of the zero kind (a macro can do that) keep their probabilities, a marker of the
non-zero kind gets N.

  find_split(data)           -> dict(site, spare, spare_offset, ...) | raises ExpectPatchError (32-bit x86 code that passes arguments on the stack only)
  patched_split(data, pct)   -> bytes: the non-zero site predicts with the spare entry, whose hit rate is pct per cent
  write_split(src, dst, pct) -> writes that copy

A probability without an expression (`recoder isolate`, the statement marker): `__builtin_expect` is an expression - it puts
temporaries into the function, and the numbers of the temporaries behind it change with them. Two statements predict and are
nothing else:
  `do { continue; } while (0);`   the front end notes the predictor "continue" (not taken) for the way into the block the
                                  statement stands in (C front ends, and the C++ front end of GCC 4.6 - not that of 4.9 / 5)
  `label: __attribute__((hot));`  the way into a block that begins with such a label is predicted by "hot label" (GCC 4.8 on)
In the table "continue" is 50 %, combined with the others: it says nothing, the statement changes nothing. A third kind of copy
makes one of the two entries a first match with a hit rate of its own: the way into the block then has that probability,
unless the compiler's own first match for the branch stands in front of the entry in the table ("loop iterations", and for
"hot label" also "loop exit", "noreturn call" ...). The `continue` statements the sources have themselves get the hit rate
too: the unchanged source is compiled with the copy as a control.

  table(data)                             -> [(index, name, hitrate, flags, offset of the hit rate)]
  find_predict(data, name)                -> dict(offset, hitrate, flags, index) | raises ExpectPatchError
  patched_predict(data, hitrate, name)    -> bytes: the entry is a first match with that hit rate (in 1/10000)
  write_predict(src, dst, hitrate, name)  -> writes that copy"""
import os, struct

VERSION = 2               # of what a copy is (part of the key a compile made with a copy is cached under)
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


# ---------------------------------------------------------------- the expectation of a non-zero value apart from the expectation of zero
MOV_ARG1 = b'\xc7\x44\x24\x04'      # mov dword ptr [esp + 4], imm32  (the second argument of a call that passes its arguments on the stack)
MOV_ARG2 = b'\xc7\x44\x24\x08'      # mov dword ptr [esp + 8], imm32
FIRST_MATCH = 1
BACK = 48                            # bytes in front of a call that are looked at for its constant arguments

def find_split(b):
    """Where the compiler proper predicts `__builtin_expect(c, non-zero)`, and a table entry that can take its place ->
    dict(site = file offset of the predictor constant (one byte is changed), zero_site = the same of the call for an expected
    zero (left alone), spare = index of the entry, spare_offset = file offset of its hit rate, spare_name, index = that of
    "__builtin_expect"). Raises ExpectPatchError when the code does not have the shape this reads: 32-bit x86, arguments stored
    with `mov [esp + n], imm32`, exactly two calls with the predictor "__builtin_expect" as a constant - one with the outcome 0
    and one with 1 - into one function that reads the hit-rate column of the table."""
    at = find(b); ps, bo, segs = _layout(b)
    if ps != 4 or bo != '<': raise ExpectPatchError('the two call sites are read from 32-bit little-endian x86 code only (this file: %d-bit)' % (ps * 8))
    def va_of(off):
        for o, va, n in segs:
            if o <= off < o + n: return va + off - o
    ent = ps + 8; tab_off = at['offset'] - ps - at['index'] * ent; tab = va_of(tab_off)
    need = struct.pack('<I', tab + ps); occ = []; i = -1
    while True:                                                    # where the hit-rate column is read
        i = b.find(need, i + 1)
        if i < 0: break
        v = va_of(i)
        if v is not None: occ.append(v)
    if not occ: raise ExpectPatchError('no instruction reads the hit-rate column of the predictor table by its address')
    lo, hi = min(occ) - 0x40, max(occ)
    sites = {}; i = -1                                             # call target (a function that reads the column in its first bytes) -> [(file offset of the call, predictor constant offset | None, predictor, outcome)]
    while True:
        i = b.find(b'\xe8', i + 1)
        if i < 0: break
        va = va_of(i)
        if va is None or i + 5 > len(b): continue
        t = (va + 5 + struct.unpack_from('<i', b, i + 1)[0]) & 0xffffffff
        if not (lo <= t <= hi) or not any(t <= q < t + 0x40 for q in occ): continue
        w = b[max(0, i - BACK):i]; j = w.rfind(MOV_ARG1); k = w.rfind(MOV_ARG2)
        pred = struct.unpack_from('<I', w, j + 4)[0] if 0 <= j <= len(w) - 8 else None
        outc = struct.unpack_from('<I', w, k + 4)[0] if 0 <= k <= len(w) - 8 else None
        sites.setdefault(t, []).append((i, (max(0, i - BACK) + j + 4) if pred is not None else None, pred, outc))
    if not sites: raise ExpectPatchError('no call into a function that reads the hit-rate column was found')
    idx = at['index']; mine = [(t, s) for t, S in sites.items() for s in S if s[2] == idx]
    if len(mine) != 2 or mine[0][0] != mine[1][0] or sorted(s[3] for t, s in mine) != [0, 1]:
        raise ExpectPatchError('expected two calls with the predictor "%s" as a constant, one with the outcome 0 and one with 1 - found %d (%s)' % (NAME.decode(), len(mine), ', '.join('outcome %s' % s[3] for t, s in mine) or 'none'))
    used = {s[2] for S in sites.values() for s in S if s[2] is not None}
    def entry(k):
        o = tab_off + k * ent; h, f = struct.unpack_from(bo + 'ii', b, o + ps)
        e = b.find(b'\0', _off(segs, struct.unpack_from('<I', b, o)[0]) or 0)
        nm = b[_off(segs, struct.unpack_from('<I', b, o)[0]):e].decode('latin-1') if _off(segs, struct.unpack_from('<I', b, o)[0]) is not None else '?'
        return nm, h, f, o + ps
    spare = None
    for k in range(idx - 1, 0, -1):                               # a first-match entry in front of "__builtin_expect" that no call names
        nm, h, f, o = entry(k)
        if f == FIRST_MATCH and k not in used: spare = (k, nm, o, h); break
    if spare is None: raise ExpectPatchError('no first-match entry in front of "%s" is free (every one is the predictor of some call)' % NAME.decode())
    one = next(s for t, s in mine if s[3] == 1); zero = next(s for t, s in mine if s[3] == 0)
    if b[one[1]:one[1] + 4] != struct.pack('<I', idx): raise ExpectPatchError('the predictor constant was not found where it was read')
    return dict(site=one[1], zero_site=zero[1], spare=spare[0], spare_name=spare[1], spare_offset=spare[2], spare_hitrate=spare[3], index=idx, hitrate=at['hitrate'], calls=sum(len(S) for S in sites.values()))

def _off(segs, va):
    for o, v, n in segs:
        if v <= va < v + n: return o + va - v
    return None

def patched_split(b, percent, at=None):
    """The bytes with `__builtin_expect(c, non-zero)` predicted by the spare entry at `percent` per cent (1..99); the entry
    "__builtin_expect" - what an expected zero is predicted with - keeps its hit rate."""
    if not 0 < percent < 100: raise ExpectPatchError('probability %r is outside 1..99' % (percent,))
    at = at or find_split(b); out = bytearray(b)
    out[at['site']] = at['spare']
    struct.pack_into('<i', out, at['spare_offset'], int(percent) * BASE // 100)
    return bytes(out)

def write_split(src, dst, percent):
    """Write that copy of compiler proper `src` to `dst` (made executable) -> find_split() of the source."""
    with open(src, 'rb') as f: b = f.read()
    at = find_split(b); tmp = '%s.tmp%d' % (dst, os.getpid())
    with open(tmp, 'wb') as f: f.write(patched_split(b, percent, at))
    os.chmod(tmp, 0o755); os.replace(tmp, dst)
    return at


# ---------------------------------------------------------------- a statement that predicts: a table entry made a first match
CONTINUE = 'continue'            # the predictor a `continue` statement leaves for the way into its block (outcome: not taken)
HOT_LABEL = 'hot label'          # the predictor of the way into a block that begins with a label of the attribute `hot` (outcome: taken)

def table(b):
    """The predictor table of a compiler proper -> [(index, name, hitrate, flags, file offset of the hit rate)] (the flags follow
    the hit rate, 4 bytes on)."""
    at = find(b); ps, bo, segs = _layout(b); ent = ps + 8; tab = at['offset'] - ps - at['index'] * ent; out = []; k = 0
    pf = bo + ('I' if ps == 4 else 'Q')
    while tab + (k + 1) * ent <= len(b):
        o = tab + k * ent; so = _off(segs, struct.unpack_from(pf, b, o)[0])
        if so is None: break
        e = b.find(b'\0', so, so + 64); nm = b[so:e] if e > so else b''
        h, f = struct.unpack_from(bo + 'ii', b, o + ps)
        if not nm or not all(32 <= c < 127 for c in nm) or not 0 <= h <= BASE or f not in (0, 1): break
        out.append((k, nm.decode(), h, f, o + ps)); k += 1
    return out

def find_predict(b, name=CONTINUE):
    """Where the predictor `name` sits in the table -> dict(offset of its hit rate, hitrate, flags, index, order, name);
    raises ExpectPatchError when the table has no such entry."""
    bo = _layout(b)[1]; T = table(b)
    e = next((x for x in T if x[1] == name), None)
    if e is None: raise ExpectPatchError('the predictor table has no entry "%s"' % name)
    return dict(offset=e[4], hitrate=e[2], flags=e[3], index=e[0], order=bo, name=name, code=_folded(b, e[0], e[2], T[0][4], T[-1][4] + 8) if e[2] not in (0, BASE) else [])

def _folded(b, index, hitrate, tab_lo, tab_hi):
    """Where the code holds the hit rate of a predictor as a constant: a compiler that was built with optimisation reads the
    table of a predictor it names itself (`predict_edge_def (e, PRED_HOT_LABEL, TAKEN)`) at build time, so the call passes the
    hit rate as an immediate next to the predictor's number - x86 / x86-64 `mov r32, imm32` twice within a few bytes. -> the
    file offsets of those hit-rate immediates (outside the table)."""
    hv = struct.pack('<I', hitrate); iv = struct.pack('<I', index); out = []; i = -1
    while True:
        i = b.find(hv, i + 1)
        if i < 0: break
        if tab_lo - 16 <= i <= tab_hi or i < 1 or not 0xb8 <= b[i - 1] <= 0xbf: continue
        for j in (i - 6, i + 5, i - 7, i + 6, i - 11, i + 10, i - 12, i + 11):      # the other mov: right in front or behind (a REX prefix or one more mov may stand between)
            if j >= 1 and b[j:j + 4] == iv and 0xb8 <= b[j - 1] <= 0xbf: out.append(i); break
    return out

def patched_predict(b, hitrate, name=CONTINUE, at=None):
    """The bytes with the predictor `name` made a first match with the hit rate `hitrate` / 10000 (1..9999) - in the table, and
    where the code carries the hit rate as a constant (find_predict()['code']). What the way into
    the block gets is the hit rate for a predictor noted as taken ("hot label") and 10000 - hit rate for one noted as not
    taken ("continue")."""
    hitrate = int(hitrate)
    if not 0 < hitrate < BASE: raise ExpectPatchError('hit rate %r / 10000 is outside 1..9999' % (hitrate,))
    at = at or find_predict(b, name); out = bytearray(b)
    struct.pack_into(at['order'] + 'ii', out, at['offset'], hitrate, FIRST_MATCH)
    for o in at.get('code') or (): struct.pack_into('<I', out, o, hitrate)          # (the hit rate the code carries as a constant)
    return bytes(out)

def write_predict(src, dst, hitrate, name=CONTINUE):
    """Write that copy of compiler proper `src` to `dst` (made executable) -> find_predict() of the source."""
    with open(src, 'rb') as f: b = f.read()
    at = find_predict(b, name); tmp = '%s.tmp%d' % (dst, os.getpid())
    with open(tmp, 'wb') as f: f.write(patched_predict(b, hitrate, name, at))
    os.chmod(tmp, 0o755); os.replace(tmp, dst)
    return at


if __name__ == '__main__':
    import sys
    if len(sys.argv) == 2:
        with open(sys.argv[1], 'rb') as f: print(find(f.read()))
    elif len(sys.argv) == 4: print(write(sys.argv[1], sys.argv[2], int(sys.argv[3])))
    else: sys.exit('usage: python -m recoder.tools.expectpatch <cc1> [<copy> <percent>]')
