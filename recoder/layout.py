"""layout - what the linker laid out, read from a linked file and compared with the original and with the build before a change.

The function comparer (fcmp) grades functions one by one; whether the linked file can come out byte for byte also depends on what
the functions add up to: the size of `.text`, where the LOAD segments end and begin, the size of the file. A function that
comes 4 bytes closer to the original can move `.text` away from it (the padding in front of an 8-byte aligned function behind
it takes the change up, or stops taking it up), and one more page of a segment moves everything behind it. This module reads
those figures and says which of them a change moves away from the original:

  measures(read(path))            the figures of a file: `.text` (size), `RX` / `RW` ... `filesz` and `memsz` of each LOAD segment
                                  (named by its flags), the file offset of every LOAD segment after the first, `size` (the file)
  compare(original, before, after)  per figure: original, before, after, and `away` when after is further from the original
                                  than before (|after - original| > |before - original|), `closer` the other way; and - with
                                  the parts of the three files - `held`: what the change is held to
  detail(path)                    the parts the figures are made of: per function its code, its unwind entry, its line
                                  program; every section
  decompose(original, before, after)  the parts a change alters, and per section whether it ends further from the original by
                                  them or only by parts the change does not alter (judge: the rule; breakdown: the text)
  order(original, rebuilt)        the functions (FUNC symbols by address) that stand at another place among the others than in
                                  the original - the fewest that have to move; owners(linked, objects): which object each is of
  order_obj(original, object)     the same for one relocatable object: the order it emits its functions in
  unwind(original, rebuilt)       the ARM unwind tables (.ARM.exidx / .ARM.extab), entry by entry of the functions both have

Nothing here compiles or links; the files are only read (pyelftools)."""
import os, re, bisect, hashlib, struct

VERSION = 5            # form of the figures (part of the cache key of a link check); 2: with the parts (detail), 3: DETAIL 2, 4: with the order of the functions and of the entries of .debug_info, 5: the abstract instances counted apart

def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''): h.update(b)
    return h.hexdigest()

def _flags(p):
    f = p['p_flags']; return ('R' if f & 4 else '') + ('W' if f & 2 else '') + ('X' if f & 1 else '')

def read(path, digest=True):
    """-> dict(size, sha (with digest), type ('ET_DYN' ...), sections = {name: [address, size]} of the sections that are loaded
    (SHF_ALLOC; a name that stands twice keeps its first), loads = [dict(name 'RX' | 'RW' | 'R' ... (a second one of the same flags:
    'RW2'), offset, vaddr, filesz, memsz)], elf (False: not an ELF file - only size and sha)). What the figures are made of -
    per function, per section - is read by detail(path) and laid next to it: dict(read(path), **detail(path))."""
    return _read(path, digest)

def _read(path, digest=True):
    from elftools.elf.elffile import ELFFile
    from elftools.common.exceptions import ELFError
    out = dict(size=os.path.getsize(path), sections={}, loads=[], elf=True, type=None)
    if digest: out['sha'] = sha256(path)
    try:
        with open(path, 'rb') as f:
            e = ELFFile(f); out['type'] = e['e_type']
            for s in e.iter_sections():
                if s['sh_flags'] & 2 and s.name and s.name not in out['sections']: out['sections'][s.name] = [s['sh_addr'], s['sh_size']]
            seen = {}
            for p in e.iter_segments():
                if p['p_type'] != 'PT_LOAD': continue
                n = _flags(p); seen[n] = seen.get(n, 0) + 1
                out['loads'].append(dict(name=n if seen[n] == 1 else '%s%d' % (n, seen[n]), offset=p['p_offset'], vaddr=p['p_vaddr'], filesz=p['p_filesz'], memsz=p['p_memsz']))
    except (ELFError, OSError, struct.error, KeyError): out['elf'] = False
    return out

def measures(L):
    """The figures of a layout, in a fixed order -> {name: number}."""
    m = {}
    if '.text' in L.get('sections', {}): m['.text'] = L['sections']['.text'][1]
    for k, p in enumerate(L.get('loads') or ()):
        if k: m['%s offset' % p['name']] = p['offset']
        m['%s filesz' % p['name']] = p['filesz']; m['%s memsz' % p['name']] = p['memsz']
    m['size'] = L['size']
    return m

def compare(O, B, A):
    """Layouts of the original O, of the build before a change B (None: there is none) and after it A -> dict(
    rows = [dict(name, orig, before, after, away, closer)] for the figures the original has,
    away = [names] (after is further from the original than before - with no `before`: nothing is), closer = [names],
    equal = every figure of `after` is the original's, changed = [names whose figure is another one than before],
    sections = [dict(name, orig, before, after)] for the other loaded sections whose size is not the original's or changed)."""
    mo, ma = measures(O), measures(A); mb = measures(B) if B is not None else None; rows = []
    for n, o in mo.items():
        a = ma.get(n); b = mb.get(n) if mb is not None else None
        r = dict(name=n, orig=o, before=b, after=a, away=False, closer=False)
        if a is not None and b is not None: r['away'] = abs(a - o) > abs(b - o); r['closer'] = abs(a - o) < abs(b - o)
        rows.append(r)
    secs = []
    for n, (ad, sz) in O.get('sections', {}).items():
        if n == '.text': continue
        a = (A.get('sections', {}).get(n) or [None, None])[1]; b = (B.get('sections', {}).get(n) or [None, None])[1] if B is not None else None
        if a != sz or (B is not None and b != a): secs.append(dict(name=n, orig=sz, before=b, after=a))
    for n in A.get('sections', {}):
        if n not in O.get('sections', {}): secs.append(dict(name=n, orig=None, before=(B.get('sections', {}).get(n) or [None, None])[1] if B is not None else None, after=A['sections'][n][1]))
    return judge(dict(rows=rows, away=[r['name'] for r in rows if r['away']], closer=[r['name'] for r in rows if r['closer']],
                      equal=all(r['after'] == r['orig'] for r in rows), changed=[r['name'] for r in rows if r['before'] is not None and r['before'] != r['after']], sections=secs), O, B, A)

def _num(n, v):
    return '-' if v is None else ('%d' % v if n == 'size' else '%#x' % v)

def cell(r, base=True):
    """One figure as text: `.text 0x148ac (original 0x148a4, before 0x148a4: +8 AWAY)` - or `.text 0x148a4 =` when it is the
    original's. base = False: without the figure before (the line of a build by itself)."""
    n, o, b, a = r['name'], r['orig'], r['before'], r['after']
    if a == o and (b is None or b == a or not base): return '%s %s =' % (n, _num(n, a))
    s = '%s %s (original %s' % (n, _num(n, a), _num(n, o))
    if a is not None and o is not None: s += ', %+d' % (a - o)
    if base and b is not None and b != a:
        w = ('further, by parts the change does not alter' if r.get('explained') else 'AWAY') if r['away'] else ('closer' if r['closer'] else 'as far')
        s += '; before %s: %s' % (_num(n, b), w + (', a part of it AWAY' if r.get('held') and not r['away'] else ''))
    return s + ')'

def text(c, base=True, all_rows=True):
    """The figures of a comparison in one line (`=` behind a figure: the original's). all_rows = False: only the figures that
    are not the original's or changed."""
    rows = [r for r in c['rows'] if all_rows or r['after'] != r['orig'] or (r['before'] is not None and r['before'] != r['after'])]
    return '  '.join(cell(r, base) for r in rows) or 'every figure is the original\'s'

def away_text(c):
    """What moved away, for a rejection: `.text 0x148a4 -> 0x148ac (original 0x148a4), RX filesz ...`."""
    return ', '.join('%s %s -> %s (original %s)' % (r['name'], _num(r['name'], r['before']), _num(r['name'], r['after']), _num(r['name'], r['orig'])) for r in c['rows'] if r['away'])

# ---------------------------------------------------------------- the order of the functions
def _fsyms(path):
    """FUNC symbols of a file that have a size -> [(section index (0 in a linked file), address, name, size, weak, name of the
    section)] sorted by section and address, a symbol that stands twice in the table once."""
    from elftools.elf.elffile import ELFFile
    out = []
    with open(path, 'rb') as f:
        e = ELFFile(f); st = e.get_section_by_name('.symtab'); rel = e['e_type'] == 'ET_REL'
        if st is None: return []
        for s in st.iter_symbols():
            if s['st_info']['type'] != 'STT_FUNC' or not s['st_size'] or s['st_shndx'] == 'SHN_UNDEF' or not s.name: continue
            sh = s['st_shndx']; sn = e.get_section(sh).name if (rel and isinstance(sh, int)) else ''
            out.append((sh if rel else 0, s['st_value'] & ~1, s.name, s['st_size'], s['st_info']['bind'] == 'STB_WEAK', sn))
    out.sort(key=lambda x: (str(x[0]) if not isinstance(x[0], int) else '', x[0] if isinstance(x[0], int) else 0, x[1], x[2])); res = []; last = None
    for x in out:
        if x[:3] == last: continue
        last = x[:3]; res.append(x)
    return res

def _funcs(path):
    """FUNC symbols of a file that have a size, in the order of their addresses (per section in a relocatable file)
    -> [(name, section, address, size)]; a name that stands several times (local functions of several units) is numbered
    `name#2` in that order."""
    seen = {}; res = []
    for sh, a, n, sz, weak, sn in _fsyms(path):
        seen[n] = seen.get(n, 0) + 1
        res.append((n if seen[n] == 1 else '%s#%d' % (n, seen[n]), sh, a, sz))
    return res

def owners(prod, objs):
    """Which object defines each function of a linked file -> {name as order() names it (`name`, `name#2`): CU (the file name
    of the object without `.o`)}. A name one object alone defines is that object's; a local function that several objects
    define under one name is told apart by where it stands: among the functions that only one object defines (the code of
    an object stands together), else by its turn among the objects that define it. A function no object says is left out."""
    P = _funcs(prod); defs = {}; cus = []
    for o in objs:
        cu = os.path.basename(o); cu = cu[:-2] if cu.endswith('.o') else cu; cus.append(cu)
        try: names = {x[2] for x in _fsyms(o)}
        except Exception: continue
        for n in names: defs.setdefault(n, []).append(cu)
    base = lambda n: n.rsplit('#', 1)[0] if ('#' in n and n.rsplit('#', 1)[1].isdigit()) else n
    cnt = {}
    for n, sh, a, sz in P: cnt[base(n)] = cnt.get(base(n), 0) + 1
    span = {}
    for n, sh, a, sz in P:
        if cnt[n if n in cnt else base(n)] == 1 and len(defs.get(n, ())) == 1:
            cu = defs[n][0]; lo, hi = span.get(cu, (a, a)); span[cu] = (min(lo, a), max(hi, a))
    out = {}; turn = {}
    for n, sh, a, sz in P:
        b = base(n); c = defs.get(b)
        if not c: continue
        k = turn.get(b, 0); turn[b] = k + 1
        if len(c) == 1 and cnt[b] == 1: out[n] = c[0]; continue
        inside = [cu for cu in c if cu in span and span[cu][0] <= a <= span[cu][1]]
        if len(inside) == 1: out[n] = inside[0]
        else:
            byplace = sorted(c, key=lambda cu: (span.get(cu, (1 << 62,))[0], cus.index(cu)))
            if k < len(byplace): out[n] = byplace[k]
    return out

_CLASSES = ('.text.unlikely', '.text.exit', '.text.startup', '.text.hot')

def order_obj(orig, obj):
    """The order in which one relocatable object emits its functions against the order the same functions stand in in the
    linked original -> dict(funcs = functions compared, moved = [dict(func, by)] - the fewest that stand at another place
    among the others (by: places further back +, to the front -, in the order of the object) -, same). What the linker lays
    out follows this order (with -ffunction-sections: the order of the .text.* sections), so an edit in one function that
    moves another one of the CU shows here before anything is linked. Weak functions are left out (the original may hold the
    copy of another file); of a name the original has several times (a local function of several units) the one that
    stands next to the neighbours of the function in the object is taken; functions of the sections the linker gathers elsewhere (.text.unlikely, .text.exit, .text.startup,
    .text.hot) are compared among themselves."""
    R = [x for x in _fsyms(obj) if not x[4]]; addr = {}
    for sh, a, n, sz, weak, sn in _fsyms(orig): addr.setdefault(n, []).append(a)
    one = [addr[x[2]][0] if len(addr.get(x[2], ())) == 1 else None for x in R]; at = {}
    for i, x in enumerate(R):                                     # a name the original has several times: the one that stands next to the neighbours of the function in the object
        c = addr.get(x[2]) or []
        if len(c) == 1: at.setdefault(x[2], c[0])
        elif c:
            near = next((one[j] for d in range(1, len(R)) for j in (i - d, i + d) if 0 <= j < len(R) and one[j] is not None), None)
            if near is not None: at.setdefault(x[2], min(c, key=lambda v: abs(v - near)))
    pick = at.get
    cls = lambda sn: next((c for c in _CLASSES if sn == c or sn.startswith(c + '.')), '')
    groups = {}; seen = set()
    for sh, a, n, sz, weak, sn in R:
        if n in seen or pick(n) is None: continue
        seen.add(n); groups.setdefault(cls(sn), []).append(n)
    moved = []; total = 0
    for g, mine in groups.items():
        ref = sorted(mine, key=pick); total += len(mine)
        if mine == ref: continue
        pos = {n: k for k, n in enumerate(ref)}; keep = _lis([pos[n] for n in mine])
        moved += [dict(func=n, by=k - pos[n]) for k, n in enumerate(mine) if k not in keep]
    return dict(funcs=total, moved=moved, same=not moved)

def _lis(seq):
    """Indexes of a longest increasing subsequence of seq."""
    tails = []; idx = []; prev = [-1] * len(seq)
    for i, v in enumerate(seq):
        k = bisect.bisect_left(tails, v)
        if k == len(tails): tails.append(v); idx.append(i)
        else: tails[k] = v; idx[k] = i
        prev[i] = idx[k - 1] if k else -1
    keep = set(); i = idx[-1] if idx else -1
    while i >= 0: keep.add(i); i = prev[i]
    return keep

def order(orig, rebuilt):
    """The order of the functions in two files -> dict(funcs = functions both have, moved = [dict(func, by)] - the fewest
    functions that stand at another place among the others than in the original (by: places further back +, to the front -, in
    the order of the rebuild), only_orig / only_rebuilt = number of functions one side only has, same = the order is the same).
    A function that several units define under one name is paired by its turn among them."""
    A = [x[0] for x in _funcs(orig)]; B = [x[0] for x in _funcs(rebuilt)]; sb = set(B); sa = set(A)
    a = [n for n in A if n in sb]; b = [n for n in B if n in sa]; pos = {n: k for k, n in enumerate(a)}
    seq = [pos[n] for n in b]; keep = _lis(seq)
    moved = [dict(func=n, by=k - pos[n]) for k, n in enumerate(b) if k not in keep]
    return dict(funcs=len(a), moved=moved, only_orig=len(A) - len(a), only_rebuilt=len(B) - len(b), same=not moved)

# ---------------------------------------------------------------- ARM unwind tables
class _Img:
    def __init__(self, path):
        from elftools.elf.elffile import ELFFile
        self.f = open(path, 'rb'); self.e = ELFFile(self.f); self.rel = self.e['e_type'] == 'ET_REL'
        self.secs = [(s['sh_addr'], s['sh_size'], s) for s in self.e.iter_sections() if s['sh_flags'] & 2 and s['sh_size'] and s['sh_type'] != 'SHT_NOBITS']
        self.names = {}; self._d = {}
        st = self.e.get_section_by_name('.symtab')
        for s in (st.iter_symbols() if st is not None else ()):
            if s['st_info']['type'] in ('STT_FUNC', 'STT_OBJECT') and s['st_shndx'] != 'SHN_UNDEF' and s.name:
                a = s['st_value'] & ~1 if s['st_info']['type'] == 'STT_FUNC' else s['st_value']
                if a not in self.names or s['st_info']['type'] == 'STT_FUNC': self.names[a] = s.name
    def sec(self, name):
        s = self.e.get_section_by_name(name)
        return None if s is None or not s['sh_size'] else (s['sh_addr'], s.data())
    def read(self, a, n):
        for ad, sz, s in self.secs:
            if ad <= a < ad + sz:
                if id(s) not in self._d: self._d[id(s)] = s.data()
                return self._d[id(s)][a - ad:a - ad + n]
        return b''
    def dynrel(self):
        """{address: name of the symbol a dynamic relocation puts there} (a slot the loader fills: GLOB_DAT, ABS32)."""
        if getattr(self, '_dr', None) is None:
            self._dr = {}
            for s in self.e.iter_sections():
                if s['sh_type'] not in ('SHT_REL', 'SHT_RELA') or not s.name.startswith(('.rel.dyn', '.rela.dyn')): continue
                st = self.e.get_section(s['sh_link'])
                for r in s.iter_relocations():
                    if r['r_info_sym']:
                        nm = st.get_symbol(r['r_info_sym']).name
                        if nm: self._dr[r['r_offset']] = nm
        return self._dr
    def close(self): self.f.close()

def _prel31(w, at): return (at + (((w & 0x7fffffff) ^ 0x40000000) - 0x40000000)) & 0xffffffff

def _entries(I):
    """The unwind entries of a linked ARM file -> {function name: (kind, bytes, personality, address of the bytes)}: kind
    'cantunwind' | 'inline' (the unwind opcodes stand in the index: bytes = the word) | 'table' (bytes = the entry of .ARM.extab
    from its second word on up to the next entry - the opcodes and, for a C++ function, the table of its call sites and handlers -;
    personality = the name of the routine the first word points to, or `compact N`). None when the file has no index."""
    ix = I.sec('.ARM.exidx'); xt = I.sec('.ARM.extab')
    if ix is None: return None
    a0, d = ix; raw = []; starts = []
    for k in range(0, len(d) - 7, 8):
        w0, w1 = struct.unpack_from('<II', d, k); fn = _prel31(w0, a0 + k) & ~1
        if w1 == 1: raw.append((fn, 'cantunwind', None))
        elif w1 & 0x80000000: raw.append((fn, 'inline', w1))
        else: t = _prel31(w1, a0 + k + 4); raw.append((fn, 'table', t)); starts.append(t)
    starts = sorted(set(starts)); end = (xt[0] + len(xt[1])) if xt is not None else 0; out = {}; seen = {}
    for fn, kind, x in raw:
        n = I.names.get(fn)
        if n is None: continue
        seen[n] = seen.get(n, 0) + 1
        if seen[n] > 1: n = '%s#%d' % (n, seen[n])
        if kind == 'cantunwind': out[n] = (kind, b'', None, None)
        elif kind == 'inline': out[n] = (kind, struct.pack('<I', x), None, None)
        else:
            j = bisect.bisect_right(starts, x); e = starts[j] if j < len(starts) else end
            b = I.read(x, max(0, e - x))
            if len(b) < 4: out[n] = (kind, b, None, x); continue
            w = struct.unpack_from('<I', b, 0)[0]
            if w & 0x80000000: out[n] = (kind, b, 'compact %d' % ((w >> 24) & 0xf), x)     # (the first word holds opcodes: compared with the rest)
            else: out[n] = (kind, b[4:], I.names.get(_prel31(w, x) & ~1) or '?', x + 4)
    return out

def _leb(b, i, signed=False):
    """A LEB128 number of b at i -> (value, index behind it)."""
    v = 0; s = 0
    while True:
        c = b[i]; i += 1; v |= (c & 0x7f) << s; s += 7
        if not c & 0x80: break
    if signed and c & 0x40: v -= 1 << s
    return v, i

def _lsda_types(b):
    """The type table of the handler data of a C++ function: b = its entry of .ARM.extab behind the word of the personality
    routine (the word with the count of further opcode words, the opcodes, then what GCC writes for __gxx_personality_v0 - the
    header, the call sites, the action records, and at the end the table of the types its handlers catch, one word each)
    -> the offsets in b of the words that stand for a type, in their order: the table in front of the place the header
    names, and behind it the lists of the exception specifications (`throw (T)`: on ARM a list of such words that ends in 0);
    [] when the entry has none; None when the entry is not of that form. These words are the only pointers of the entry:
    each stands for a type (R_ARM_TARGET2: on Linux the distance from the word to the slot that holds the address of the type
    information), so it follows the addresses while every other byte - offsets and lengths inside the function, numbers of
    types - does not."""
    try:
        i = 4 + 4 * (b[3] if len(b) >= 4 else 0)
        if b[i] != 0xff: return None                                  # (a landing-pad base of its own: not what the compiler writes here)
        tt = b[i + 1]; i += 2
        if tt == 0xff: return []
        off, i = _leb(b, i); base = i + off; spec = set()
        if b[i] != 0x01 or base > len(b): return None                 # (call sites in uleb128)
        ln, i = _leb(b, i + 1); end = i + ln
        if end > base: return None
        acts = set(); j = i
        while j < end:
            for _ in range(3): _, j = _leb(b, j)
            a, j = _leb(b, j)
            if a: acts.add(a)
        mx = 0; seen = set(); todo = sorted(acts)
        while todo:
            a = todo.pop()
            if a in seen: continue
            seen.add(a); p = end + a - 1
            if not end <= p < base: return None
            f, q = _leb(b, p, True); nx, _ = _leb(b, q, True)
            if f > 0: mx = max(mx, f)
            elif f < 0:                                               # (an exception specification: a list of words behind the table, ended by 0)
                k = base + 4 * (-f - 1)
                while struct.unpack_from('<I', b, k)[0]: spec.add(k); k += 4
            if nx: todo.append(q + nx - end + 1)
        lo = base - 4 * mx
        return (list(range(lo, base, 4)) + sorted(spec)) if lo >= end else None
    except (IndexError, struct.error): return None

def _typeinfo(I, at, v):
    """What a word of a type table stands for: v = the word, at = where it stands -> '(any)' for 0 (catch all), the name of the
    type information the slot at `at + v` holds (a slot the loader fills: the symbol of its dynamic relocation; a slot with an
    address: the symbol there) or that stands there itself, None when no symbol says."""
    if v == 0: return '(any)'
    t = (at + v) & 0xffffffff; n = I.dynrel().get(t)
    if n: return n
    w = I.read(t, 4)
    if len(w) == 4:
        n = I.names.get(struct.unpack('<I', w)[0])
        if n and n.startswith('_ZTI'): return n
    n = I.names.get(t)
    return n if n and n.startswith('_ZTI') else None

def unwind(orig, rebuilt):
    """The ARM unwind tables of two linked files, entry by entry of the functions both have -> None when either has no
    .ARM.exidx (or is relocatable), else dict(funcs = entries both have, same, differ = [dict(func, why)] - why: `kind a/b`
    (no entry needed / opcodes in the index / an entry of .ARM.extab), `opcodes`, `personality a/b`, `length a/b` (the entry of
    .ARM.extab), `bytes N` (N bytes of it differ), `types N` (N handlers catch another type), `words N` (only whole words
    differ, and the table stands at another address in the two files: pointers inside it follow the addresses; not shown to be
    a difference) -, unverified = the `words` among them, types = entries whose bytes differ only in the type table of a C++
    function while every word of it stands for the same type in both files (_lsda_types, _typeinfo: the words are distances to
    the slots that hold the type informations, so they differ wherever the table moved - also by one byte, also when they are
    small; such an entry is the original's and is counted as same), only_orig, only_rebuilt, extab / exidx = [size in the
    original, in the rebuild])."""
    A = _Img(orig); B = _Img(rebuilt)
    try:
        if A.rel or B.rel: return None
        ea, eb = _entries(A), _entries(B)
        if ea is None or eb is None: return None
        sz = lambda I, n: (I.e.get_section_by_name(n)['sh_size'] if I.e.get_section_by_name(n) is not None else 0)
        ad = lambda I, n: (I.e.get_section_by_name(n)['sh_addr'] if I.e.get_section_by_name(n) is not None else 0)
        moved = ad(A, '.ARM.extab') != ad(B, '.ARM.extab') or ad(A, '.text') != ad(B, '.text') or sz(A, '.text') != sz(B, '.text')
        both = [n for n in ea if n in eb]; differ = []; unver = 0
        types = 0
        for n in both:
            why = _entry_cmp(A, B, ea[n], eb[n], moved)
            if why == 'types': types += 1
            elif why is not None:
                differ.append(dict(func=n, why=why, **({'unverified': True} if why.startswith('words ') else {}))); unver += why.startswith('words ')
        return dict(funcs=len(both), same=len(both) - len(differ), differ=differ, unverified=unver, types=types, only_orig=len(ea) - len(both), only_rebuilt=len(eb) - len(both),
                    extab=[sz(A, '.ARM.extab'), sz(B, '.ARM.extab')], exidx=[sz(A, '.ARM.exidx'), sz(B, '.ARM.exidx')])
    finally: A.close(); B.close()

def _entry_cmp(A, B, x, y, moved=True):
    """One unwind entry of the original (image A) and of the rebuild (B) - x, y = their tuples of _entries -> None (the same
    bytes), 'types' (the bytes differ only in words that stand for types, and each stands for the same type in both files:
    the same entry at another address), or what differs: `kind a/b`, `opcodes`, `personality a/b`, `length a/b`, `bytes N`,
    `types N`, `words N` (not shown to differ - unwind)."""
    (ka, ba, pa, xa), (kb, bb, pb, xb) = x, y
    if ka != kb: return 'kind %s/%s' % (ka, kb)
    if ka == 'inline': return 'opcodes' if ba != bb else None
    if ka != 'table' or (ba == bb and pa == pb): return None
    if pa != pb: return 'personality %s/%s' % (pa, pb)
    if len(ba) != len(bb): return 'length %d/%d' % (len(ba), len(bb))
    d = [i for i in range(len(ba)) if ba[i] != bb[i]]; words = {i & ~3 for i in d}
    ta = tb = None
    if (pa or '').startswith('compact'):                                  # one of the standard routines: opcodes (no pointer among them), then nothing a C or C++ compiler writes
        k = 4 + 4 * (ba[2] if (pa != 'compact 0' and len(ba) >= 4) else 0)
        if any(i < k for i in d): return 'opcodes'
    else: ta, tb = _lsda_types(ba), _lsda_types(bb)
    if ta is not None and tb is not None:                                 # the handler data of a C++ function, read on both sides
        # outside the type words nothing follows the addresses (offsets and lengths inside the function, numbers of types): a byte that differs there differs
        rest = [i for i in d if (i & ~3) not in ta] if ta == tb else d
        if rest: return 'bytes %d' % len(rest)
        # only type words differ: each is the distance to a slot, and stands for the type the slot names
        ty = [(_typeinfo(A, xa + w, struct.unpack_from('<I', ba, w)[0]), _typeinfo(B, xb + w, struct.unpack_from('<I', bb, w)[0])) for w in ta]
        if all(p is not None and p == q for p, q in ty): return 'types'                       # the same types: the entry is the original's
        if all(p is not None and q is not None for p, q in ty): return 'types %d' % sum(1 for p, q in ty if p != q)
        return 'words %d' % len(words)                                    # (a type no symbol names: not shown to differ)
    if moved and len(words) * 4 <= len(ba) // 2 + 4 and all(_inimg(A, ba, w) and _inimg(B, bb, w) for w in words): return 'words %d' % len(words)
    return 'bytes %d' % len(d)

def _unwind_sizes(I):
    """What each entry of .ARM.exidx takes -> {address the entry stands for: [bytes of its entry in .ARM.extab (0: the opcodes
    stand in the index, or cantunwind), bytes in the index (8 an entry)]}; None when the file has no index."""
    ix = I.sec('.ARM.exidx'); xt = I.sec('.ARM.extab')
    if ix is None: return None
    a0, d = ix; raw = []; starts = []
    for k in range(0, len(d) - 7, 8):
        w0, w1 = struct.unpack_from('<II', d, k); t = None
        if w1 != 1 and not w1 & 0x80000000: t = _prel31(w1, a0 + k + 4); starts.append(t)
        raw.append((_prel31(w0, a0 + k) & ~1, t))
    starts = sorted(set(starts)); end = (xt[0] + len(xt[1])) if xt is not None else 0; out = {}
    for fn, t in raw:
        x = out.setdefault(fn, [0, 0]); x[1] += 8
        if t is not None:
            j = bisect.bisect_right(starts, t); x[0] += max(0, (starts[j] if j < len(starts) else end) - t)
    return out

def _inimg(I, b, w):
    """Could the word at offset w of an unwind entry be a pointer (absolute, or relative to where it stands - not known here: any
    value whose low half is not small counts)? A call-site table is made of small numbers (uleb128 offsets and lengths)."""
    return w + 4 <= len(b) and struct.unpack_from('<I', b, w)[0] > 0xffff

def unwind_text(u, show=6):
    if u is None: return ''
    s = '.ARM.exidx %#x%s .ARM.extab %#x%s: %d function entries, ' % (u['exidx'][1], ' =' if u['exidx'][0] == u['exidx'][1] else ' (original %#x)' % u['exidx'][0],
                                                                    u['extab'][1], ' =' if u['extab'][0] == u['extab'][1] else ' (original %#x)' % u['extab'][0], u['funcs'])
    real = [x for x in u['differ'] if not x.get('unverified')]
    if not u['differ']: s += 'all as in the original' + (' (%d with the same types at other addresses)' % u['types'] if u.get('types') else '')
    else:
        s += '%d differ' % len(real) + (' (+%d whose words follow the addresses - not shown to differ)' % u['unverified'] if u['unverified'] else '') + (' (%d more with the same types at other addresses: same)' % u['types'] if u.get('types') else '')
        if real: s += ': ' + ', '.join('%s (%s)' % (x['func'][:40], x['why']) for x in real[:show]) + (' ... +%d' % (len(real) - show) if len(real) > show else '')
    if u['only_orig'] or u['only_rebuilt']: s += '; entries of one side only: original %d, rebuild %d' % (u['only_orig'], u['only_rebuilt'])
    return s

# ---------------------------------------------------------------- what the figures are made of
# A figure (the size of `.text`, of a LOAD segment, of the file) is a sum: of sections, and a section of what each function puts
# into it. A change that brings one function to the original can move the sum away from the original, because other functions
# - that the change does not alter - still differ the other way. So the sum is taken apart (detail, decompose), and a change is
# held to the parts it alters.
DETAIL = 2             # form of the parts (2: the end of a sequence of line rows is no function's own)
KINDS = ('code', 'extab', 'exidx', 'line', 'line-in')        # the parts of a function
_KIDX = {'code': 1, 'extab': 2, 'exidx': 3, 'line': 5, 'line-in': 6}      # where its row holds them ([4]: the rows of its line program)
_KSEC = {'extab': '.ARM.extab', 'exidx': '.ARM.exidx', 'line': '.debug_line', 'line-in': '.debug_line'}
_KLABEL = {'code': 'code', 'extab': 'unwind entry', 'exidx': 'unwind index', 'line': 'line program', 'line-in': 'line program (way in / out)'}
OWN = ('code', 'extab', 'line', 'all')                       # parts that are a function's (a section's) own: each is judged by itself
_CLONE = re.compile(r'\.(constprop|part|isra|lto_priv|cold)\.\d+')
_SEQ = object()

def _uleb(d, p):
    v = s = 0
    while True:
        b = d[p]; p += 1; v |= (b & 0x7f) << s; s += 7
        if not b & 0x80: return v, p

def _line_parts(d, func_at):
    """The line number programs of a .debug_line section (DWARF 2 - 4), their bytes handed to the functions whose rows they
    write -> {function (what func_at(address) gives; None: no function): [rows, bytes inside the function (behind the first
    row of a run of its rows up to the last), bytes of the way in and out (what stands in front of the first row of a run of
    its rows - the address and the line are set from where the function before left them - and, behind the last function of a
    sequence, the end of the sequence: these depend on the neighbours)]}. The headers and the file tables are in nobody's
    count."""
    out = {}; p = 0; n = len(d)
    while p + 4 <= n:
        ln = struct.unpack_from('<I', d, p)[0]; q = p + 4; w = 4
        if ln == 0xffffffff:
            if q + 8 > n: break
            ln = struct.unpack_from('<Q', d, q)[0]; q += 8; w = 8
        end = q + ln
        if end > n or ln < 10: break
        ver = struct.unpack_from('<H', d, q)[0]; q += 2
        hl = struct.unpack_from('<Q' if w == 8 else '<I', d, q)[0]; q += w; prog = q + hl
        if not 2 <= ver <= 4 or prog > end: p = end; continue
        mil = d[q]; q += 2 if ver >= 4 else 1                  # (version 4: maximum_operations_per_instruction)
        lr = d[q + 2]; ob = d[q + 3]; oplen = d[q + 4:q + 3 + ob]
        if not lr: p = end; continue
        q = at = prog; addr = 0; cur = _SEQ
        while q < end:
            op = d[q]; q += 1; row = fin = False
            if op >= ob: addr += ((op - ob) // lr) * mil; row = True
            elif op == 0:
                l, q = _uleb(d, q)
                if l and d[q] == 1: fin = True
                elif l and d[q] == 2: addr = int.from_bytes(d[q + 1:q + l], 'little')
                q += l
            elif op == 1: row = True
            elif op == 2: v, q = _uleb(d, q); addr += v * mil
            elif op == 8: addr += ((255 - ob) // lr) * mil
            elif op == 9: addr += struct.unpack_from('<H', d, q)[0]; q += 2
            else:
                for _ in range(oplen[op - 1] if op - 1 < len(oplen) else 0): _, q = _uleb(d, q)
            if row:
                f = func_at(addr); x = out.setdefault(f, [0, 0, 0]); x[0] += 1; x[1 if f == cur else 2] += q - at; at = q; cur = f
            elif fin:
                out.setdefault(None if cur is _SEQ else cur, [0, 0, 0])[2] += q - at; at = q; cur = _SEQ
        p = end
    return out

def detail(path):
    """The parts of a linked file -> {'detail': dict(v, secs = {section: [address, file offset, size, flags (1 loaded, 2 takes no
    bytes of the file, 4 thread-local)]} for every section (a name that stands twice keeps its first), funcs = {function:
    [section, code bytes (the size of its symbol), bytes of its entry in .ARM.extab, bytes of its entry in .ARM.exidx, rows of the
    line table, bytes of its line program inside it, bytes of the way in and out]}, unwind / line = the file has the tables)} - or {}
    when the file cannot be read that way (no ELF file, relocatable, no symbol table). A function is named by its symbol without
    clone numbers (`f.isra.3` -> `f.isra`), a name that stands several times numbered by address (`name#2`); symbols at one
    address are one function."""
    try: d = _detail(path)
    except Exception: d = None
    return {'detail': d} if d else {}

def _detail(path):
    I = _Img(path)
    try:
        e = I.e; st = e.get_section_by_name('.symtab')
        if I.rel or st is None: return None
        secs = {}; spans = []
        for s in e.iter_sections():
            if not s.name or s.name in secs: continue
            fl = (1 if s['sh_flags'] & 2 else 0) | (2 if s['sh_type'] == 'SHT_NOBITS' else 0) | (4 if s['sh_flags'] & 0x400 else 0)
            secs[s.name] = [s['sh_addr'], s['sh_offset'], s['sh_size'], fl]
            if fl == 1 and s['sh_size']: spans.append((s['sh_addr'], s['sh_addr'] + s['sh_size'], s.name))
        spans.sort(); sa = [x[0] for x in spans]; fs = {}
        for s in st.iter_symbols():
            if s['st_info']['type'] != 'STT_FUNC' or not s['st_size'] or s['st_shndx'] == 'SHN_UNDEF' or not s.name: continue
            a = s['st_value'] & ~1
            if a not in fs or (s.name, s['st_size']) < fs[a]: fs[a] = (s.name, s['st_size'])
        addrs = sorted(fs); seen = {}; names = []; rows = []
        for a in addrs:
            n = _CLONE.sub(r'.\1', fs[a][0]); seen[n] = seen.get(n, 0) + 1; names.append(n if seen[n] == 1 else '%s#%d' % (n, seen[n]))
            k = bisect.bisect_right(sa, a) - 1
            rows.append([spans[k][2] if k >= 0 and a < spans[k][1] else '', fs[a][1], 0, 0, 0, 0, 0])
        def at(x):
            k = bisect.bisect_right(addrs, x) - 1
            return k if k >= 0 and x < addrs[k] + rows[k][1] else None
        uw = _unwind_sizes(I)
        for a, (xt, ix) in (uw or {}).items():
            k = at(a)
            if k is not None: rows[k][2] += xt; rows[k][3] += ix
        dl = e.get_section_by_name('.debug_line'); line = dl is not None and dl['sh_size'] > 0 and dl['sh_type'] != 'SHT_NOBITS'
        if line:
            for k, x in _line_parts(dl.data(), at).items():
                if k is not None: rows[k][4] += x[0]; rows[k][5] += x[1]; rows[k][6] += x[2]
        return dict(v=DETAIL, secs=secs, funcs=dict(zip(names, rows)), unwind=uw is not None, line=bool(line))
    finally: I.close()

_FULL = {}
def full(path):
    """read() and detail() of a file that stays as it is (the original), kept per (path, size, time of the file)."""
    st = os.stat(path); k = (path, st.st_size, st.st_mtime_ns)
    if k not in _FULL: _FULL[k] = dict(_read(path), **detail(path))
    return _FULL[k]

def slim(L, O):
    """Leave of the function rows of a layout L (in place) those that are not the original's: detail['slim'] = the SHA-256 of
    the original the rest is to be read from, detail['gone'] = functions of the original that L does not have. A static
    program has thousands of functions of its libraries; a result that is kept (the cache of the link checks) holds the few
    that differ. -> L"""
    d = L.get('detail'); do = (O or {}).get('detail')
    if not d or not do or d.get('slim') or do.get('slim') or not O.get('sha') or d.get('v') != do.get('v'): return L
    fo = do['funcs']; f = d['funcs']
    d['gone'] = [n for n in fo if n not in f]; d['funcs'] = {n: r for n, r in f.items() if fo.get(n) != r}; d['slim'] = O['sha']
    return L

def _frows(d, O):
    """The function rows of a detail (a slim one filled up from the original O) - None when they cannot be had."""
    if not d.get('slim'): return d['funcs']
    do = (O or {}).get('detail')
    if not do or do.get('slim') or d['slim'] != O.get('sha'): return None
    gone = set(d.get('gone') or ())
    return dict({n: r for n, r in do['funcs'].items() if n not in gone}, **d['funcs'])

def _further(o, b, a): return abs(a - o) > abs(b - o)

def _feeds(L):
    """Which sections a figure of layout L is made of -> {figure: {section names}}: `<segment> filesz` / `memsz` the loaded
    sections that lie in the segment (memsz: also those that take no bytes of the file), `<segment> offset` the loaded
    sections in front of it in the file, `size` every section that takes bytes of the file."""
    d = L['detail']['secs']; out = {'size': {n for n, s in d.items() if not s[3] & 2}}
    for k, p in enumerate(L.get('loads') or ()):
        ins = {n for n, s in d.items() if s[3] & 1 and p['vaddr'] <= s[0] < p['vaddr'] + max(p['memsz'], 1)}
        out['%s filesz' % p['name']] = {n for n in ins if not d[n][3] & 2}; out['%s memsz' % p['name']] = {n for n in ins if d[n][3] & 6 != 6}
        if k: out['%s offset' % p['name']] = {n for n, s in d.items() if s[3] & 1 and not s[3] & 2 and s[1] < p['offset']}
    return out

def decompose(O, B, A):
    """The linked files of the original O, of the build before a change B and after it A (layouts with their detail), taken
    apart -> None when one of them has no detail, else dict(
    parts = [dict(sec, kind, func, o, b, a, paired, own, touched, away, closer)] - the parts that are not the same in all
            three: kind `code` (the function's bytes in its section), `extab` (its entry in .ARM.extab), `line` (its line
            program) - the OWN parts of a function that all three files have (paired), as is `all` (a section no function is
            counted in) -, and the parts that FOLLOW
            from where the functions stand and what stands next to them: `exidx` (the index entry of a function: the linker
            merges equal neighbours), `line-in` (the way into its line program and out of it), `rest` (what the functions leave of a
            section: padding between them, code without a symbol, the headers of the line programs).
            touched = the change alters it (b != a); away / closer = it ends further from / nearer to the original,
    excused = the change alters own parts of functions and every one of them ends as in the original (what follows - padding,
            alignment - then follows from the functions it does not alter),
    secs = [dict(name, o, b, a, u, nb, na, touched, raw, held, away, excused, still)] per section: raw = its size ends
            further from the original; u = what the parts the change does not alter differ from the original by (the same
            before and after), nb / na = the rest of the difference - the sum over the parts the change alters; held = [the
            parts the section is held to], away = there are some; still = [the parts it does not alter that differ]),
    by = {section: its parts}).
    The rule (judge): (1) an own part that the change alters must not end further from the original - whatever the sizes add
    up to; (2) a section whose size ends further from the original is taken apart: that is accepted when the parts that
    follow do not end further as a group (how far each is, summed; as far: their sum) - or when `excused` -, else the section
    is held to them (a function 4 bytes closer to the original and still not the original's, the padding behind it 4 bytes
    further: `.text padding`); (3) a figure - a LOAD segment, the file - that ends further is held when one of its sections
    is, or when what follows in its sections together with the alignment between them ends further as a group and is not
    excused. A size that ends further while the change is not held to it is `explained`: it is further by parts - functions -
    that the change leaves as they are (still)."""
    D = [(L or {}).get('detail') for L in (O, B, A)]
    if not all(D) or len({d.get('v') for d in D}) != 1 or D[0].get('slim'): return None
    F = [_frows(d, O) for d in D]
    if any(f is None for f in F): return None
    S = [d['secs'] for d in D]; sums = {}; parts = []
    for n in list(F[2]) + [x for x in F[1] if x not in F[2]] + [x for x in F[0] if x not in F[2] and x not in F[1]]:
        R = [f.get(n) for f in F]; paired = all(R)
        for k in KINDS:
            i = _KIDX[k]
            if k == 'code':
                by = {}
                for x, r in enumerate(R):
                    if r: by.setdefault(r[0], [0, 0, 0])[x] = r[1]
            else: by = {_KSEC[k]: [r[i] if r else 0 for r in R]}
            for sec, v in by.items():
                if not any(v): continue
                s = sums.setdefault(sec, [0, 0, 0]); s[0] += v[0]; s[1] += v[1]; s[2] += v[2]
                if not v[0] == v[1] == v[2]: parts.append(dict(sec=sec, kind=k, func=n, o=v[0], b=v[1], a=v[2], paired=paired, rows=[r[4] if r else 0 for r in R] if k == 'line' else None))
    secs = []
    for n in list(S[2]) + [x for x in S[1] if x not in S[2]] + [x for x in S[0] if x not in S[2] and x not in S[1]]:
        z = [s[n][2] if n in s else 0 for s in S]; sm = sums.get(n); r = [z[i] - sm[i] for i in range(3)] if sm else z
        if not r[0] == r[1] == r[2]: parts.append(dict(sec=n, kind='rest' if sm else 'all', func=None, o=r[0], b=r[1], a=r[2], paired=True, rows=None))
        secs.append(dict(name=n, o=z[0], b=z[1], a=z[2]))
    by = {}
    for p in parts:
        p['touched'] = p['b'] != p['a']; p['away'] = p['touched'] and _further(p['o'], p['b'], p['a']); p['closer'] = p['touched'] and _further(p['o'], p['a'], p['b'])
        p['own'] = p['kind'] in OWN and p['paired']; by.setdefault(p['sec'], []).append(p)       # (a function that one of the three does not have is not judged by itself - its name may stand for another one there: it counts with what follows)
    own = [p for p in parts if p['touched'] and p['own'] and p['func'] is not None]; excused = bool(own) and all(p['a'] == p['o'] for p in own)
    for s in secs:
        ps = by.get(s['name'], ()); s['u'] = sum(p['b'] - p['o'] for p in ps if not p['touched'])
        s['nb'] = s['b'] - s['o'] - s['u']; s['na'] = s['a'] - s['o'] - s['u']; s['touched'] = any(p['touched'] for p in ps); s['raw'] = _further(s['o'], s['b'], s['a'])
        fl = [p for p in ps if p['touched'] and not p['own']]
        worse = s['raw'] and bool(fl) and _worse(sum(abs(p['b'] - p['o']) for p in fl), sum(abs(p['a'] - p['o']) for p in fl), sum(p['b'] - p['o'] for p in fl), sum(p['a'] - p['o'] for p in fl))
        s['held'] = [p for p in ps if p['own'] and p['away']] + (([p for p in fl if p['away']] or fl) if worse and not excused else [])
        s['away'] = bool(s['held']); s['excused'] = worse and excused
        s['still'] = sorted((p for p in ps if not p['touched'] and p['b'] != p['o']), key=lambda p: -abs(p['b'] - p['o']))
    return dict(parts=parts, secs=secs, by=by, excused=excused)

def _worse(lb, la, nb, na):
    """Do parts end further from the original? lb / la: how far they are, each by itself, before / after; nb / na: their sum."""
    return la > lb or (la == lb and abs(na) > abs(nb))

def _short(n):
    """A function of the detail as the source names it (`Class::method`, `f`, `f#2`)."""
    from .srctext import cxx_parts, base_name
    b, _, k = n.partition('#'); p = cxx_parts(b)
    return ('::'.join(p) if p else base_name(b)) + ('#' + k if k else '')

def _rest(sec): return 'headers' if sec == '.debug_line' else ('entries of no function' if sec in ('.ARM.exidx', '.ARM.extab') else 'padding')

def _plabel(p):
    if p['func'] is not None: return '%s %s' % (_short(p['func']), _KLABEL[p['kind']])
    return p['sec'] if p['kind'] == 'all' else '%s %s' % (p['sec'], _rest(p['sec']))

def judge(c, O, B, A):
    """The comparison c of compare(O, B, A) under the rule of decompose -> c with
    held = [what the change is held to: the parts it moves away from the original (`render code`, `.text padding`,
           `.rodata`), then the figures of c['rows'] that end further by them (`RX filesz`) - without detail (parts = None):
           the figures that end further, c['away']],
    explained = [sections and figures that end further from the original only by parts the change does not alter],
    parts = decompose(O, B, A) | None. A row of c['rows'] of a figure gets u (what the parts the change does not alter differ
    by), net = [before, after] (its difference from the original without them), between = [original, before, after] (what
    lies between its sections: alignment, headers), feed = [its sections that hold parts the change does not alter and
    that differ], follows = a part that follows (padding, alignment) ends further in it, by = [what it is held by];
    held / explained = True where it is."""
    try: D = decompose(O, B, A) if B is not None else None
    except Exception: D = None                                      # (parts that cannot be read: the figures alone)
    c['parts'] = D
    if D is None: c['held'] = list(c['away']); c['explained'] = []; return c
    sec = {s['name']: s for s in D['secs']}; feed = {}
    for L in (A, B, O):
        for k, v in _feeds(L).items(): feed.setdefault(k, set()).update(v)
    held = [_plabel(p) for s in D['secs'] for p in s['held']]; expl = [s['name'] for s in D['secs'] if s['raw'] and not s['away']]
    for r in c['rows']:
        n = r['name']
        if n in sec: r['net'] = [sec[n]['nb'], sec[n]['na']]; r['u'] = sec[n]['u']; r['held'] = sec[n]['away']; r['explained'] = n in expl; continue
        if r['before'] is None or r['after'] is None or r['orig'] is None: continue
        fs = [sec[x] for x in feed.get(n, ()) if x in sec]; g = [r[k] - sum(s[j] for s in fs) for k, j in (('orig', 'o'), ('before', 'b'), ('after', 'a'))]
        u = sum(s['u'] for s in fs) + (g[1] - g[0] if g[1] == g[2] else 0)
        r['u'] = u; r['net'] = [r['before'] - r['orig'] - u, r['after'] - r['orig'] - u]; r['between'] = g
        r['feed'] = sorted((s['name'] for s in fs if s['u']), key=lambda x: -abs(sec[x]['u'])); r['by'] = [s['name'] for s in fs if s['away']]
        fl = [p for s in fs for p in D['by'].get(s['name'], ()) if p['touched'] and not p['own']] + ([dict(o=g[0], b=g[1], a=g[2])] if g[1] != g[2] else [])      # (what follows: the padding and the like of its sections, and the alignment between them - one group)
        r['follows'] = any(_further(p['o'], p['b'], p['a']) for p in fl)
        if r['away'] and fl and not r['by'] and not D['excused'] and _worse(sum(abs(p['b'] - p['o']) for p in fl), sum(abs(p['a'] - p['o']) for p in fl), sum(p['b'] - p['o'] for p in fl), sum(p['a'] - p['o'] for p in fl)):
            r['by'].append('the alignment between its sections (%+d -> %+d)' % (g[1] - g[0], g[2] - g[0]) if g[1] != g[2] and _further(g[0], g[1], g[2]) else 'what follows from where its parts stand')
        if r['away'] and r['by']: r['held'] = True; held.append(n)
        elif r['away']: r['explained'] = True; expl.append(n)
    c['held'] = held; c['explained'] = expl
    return c

def held_text(c):
    """What a change is held to, for a rejection: `.text padding 320 -> 324 (original 316), .text 0x148a4 -> 0x148ac
    (original 0x148a4), RX filesz ...` - without detail the figures that moved away (away_text)."""
    D = c.get('parts')
    if D is None: return away_text(c)
    out = []
    for s in D['secs']:
        out += ['%s %d -> %d (original %s)' % (_plabel(p), p['b'], p['a'], p['o'] if p['paired'] or p['o'] else 'has none') for p in s['held'] if p['kind'] != 'all']
        if s['away'] and s['b'] != s['a']: out.append('%s %#x -> %#x (original %#x)' % (s['name'], s['b'], s['a'], s['o']))
    out += ['%s %s -> %s (original %s)' % (r['name'], _num(r['name'], r['before']), _num(r['name'], r['after']), _num(r['name'], r['orig'])) for r in c['rows'] if r.get('held') and 'feed' in r]
    return ', '.join(out)

def breakdown(c, what='edit', show=6):
    """The parts a change alters and what it is held to, as lines of text (none without detail): the verdict; the functions
    whose parts it alters; the sections it alters and the figures that end further - for each that ends further from the
    original whether that is the change (AWAY, and the part) or parts it does not alter (named, with what they differ by)."""
    D = c.get('parts')
    if D is None: return []
    T = [p for p in D['parts'] if p['touched']]; L = []
    mark = lambda p: ' AWAY' if p['away'] and p['own'] else (' =' if p['a'] == p['o'] else (' closer' if p['closer'] else (' further' if p['away'] else ' as far')))
    val = lambda p: '%s %d -> %d (original %s)%s' % (_KLABEL[p['kind']] if p['func'] is not None else _rest(p['sec']), p['b'], p['a'], (('%d' % p['o']) + (', rows %d -> %d of %d' % (p['rows'][1], p['rows'][2], p['rows'][0]) if p['rows'] and p['rows'][1] != p['rows'][2] else '')) if p['paired'] or p['o'] else 'has none', mark(p))
    if c['held']: L.append('link parts: REGRESSION - the %s is held to %s' % (what, ', '.join(c['held'])))
    elif not T: L.append('link parts: the %s alters no size (code, unwind entries, line programs, sections)' % what)
    else: L.append('link parts: ok - nothing the %s alters (%d part(s)) is held against it%s' % (what, len(T), ('; %s end%s further from the original by parts it does not alter' % (', '.join(c['explained']), 's' if len(c['explained']) == 1 else '')) if c['explained'] else ''))
    fn = {}
    for p in T:
        if p['func'] is not None: fn.setdefault(p['func'], []).append(p)
    order = sorted(fn, key=lambda n: (not any(p['away'] and p['own'] for p in fn[n]), not any(p['own'] for p in fn[n]), not any(p['away'] for p in fn[n]), -sum(abs(p['a'] - p['b']) for p in fn[n])))
    for n in order[:show]: L.append('  %s: %s' % (_short(n), ', '.join(val(p) for p in fn[n])))
    if len(order) > show:
        rest = [p for n in order[show:] for p in fn[n]]
        L.append('  ... +%d function(s): %d part(s) closer or as in the original, %d as far, %d further' % (len(order) - show, sum(1 for p in rest if p['closer']), sum(1 for p in rest if not p['closer'] and not p['away']), sum(1 for p in rest if p['away'])))
    still = lambda ps: ', '.join('%s %+d' % (_plabel(p), p['b'] - p['o']) for p in ps[:show]) + (' ... +%d (%+d)' % (len(ps) - show, sum(p['b'] - p['o'] for p in ps[show:])) if len(ps) > show else '')
    own_left = [p for p in T if p['own'] and p['func'] is not None and p['a'] != p['o']]
    for s in D['secs']:
        if not s['touched']: continue
        t = '  %s %#x -> %#x (original %#x, %+d -> %+d)' % (s['name'], s['b'], s['a'], s['o'], s['b'] - s['o'], s['a'] - s['o']) if s['b'] != s['a'] else '  %s %#x (original %#x, %+d), its parts change' % (s['name'], s['a'], s['o'], s['a'] - s['o'])
        rest = [p for p in T if p['sec'] == s['name'] and p['kind'] == 'rest']
        if rest: t += ', ' + val(rest[0])
        hf = [p for p in s['held'] if not p['own']]
        if s['away']:
            t += ': AWAY' + (' - ' + ', '.join(_plabel(p) for p in s['held'][:3] if p['own'] and p['func'] is not None) if any(p['own'] and p['func'] is not None for p in s['held']) else '')
            if hf: t += '%s %s end%s further, and %s' % (';' if t.endswith(tuple(_KLABEL.values())) else ' -',', '.join(_plabel(p) if p['func'] is not None else _rest(p['sec']) for p in hf[:3]), 's' if len(hf) == 1 else '', ('%s %s not the original\'s yet' % (', '.join(_plabel(p) for p in own_left[:3]), 'is' if len(own_left) == 1 else 'are')) if own_left else 'the %s alters no part of a function\'s own' % what)
        elif s['raw']:
            soft = any(p['away'] for p in T if p['sec'] == s['name'])
            t += ': further %sby parts the %s does not alter (%s)' % ('' if soft else 'only ', what, still(s['still']))
            if s['excused']: t += '; what ends further follows them - every own part the %s alters ends as in the original' % what
            elif soft: t += '; what it alters ends no further as a group'
        L.append(t)
    sec = {s['name']: s for s in D['secs']}; said = {}
    for r in c['rows']:
        if 'feed' not in r or not r['away']: continue
        n = r['name']; h = '  %s %s -> %s (original %s, %+d -> %+d)' % (n, _num(n, r['before']), _num(n, r['after']), _num(n, r['orig']), r['before'] - r['orig'], r['after'] - r['orig']); t = ''
        if r.get('held'): t += ': AWAY - by %s' % ', '.join(r['by'])
        else:
            t += ': further %sby parts the %s does not alter (%s)' % ('' if r['follows'] else 'only ', what, ', '.join('%s %+d' % (x, sec[x]['u']) for x in r['feed'][:show]) + (' ...' if len(r['feed']) > show else ''))
            if r['follows']: t += '; what follows of what it alters (padding, alignment%s) %s' % (': between its sections %+d -> %+d' % (r['between'][1] - r['between'][0], r['between'][2] - r['between'][0]) if r['between'][1] != r['between'][2] else '',
                                                                                             'follows them - every own part the %s alters ends as in the original' % what if D['excused'] else 'ends no further as a group')
        L.append(h + (': as %s' % said[t] if t in said else t)); said.setdefault(t, n)       # (the same said of several figures: once)
    return L
