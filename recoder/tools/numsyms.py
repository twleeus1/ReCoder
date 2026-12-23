"""List the numbered local symbols (name.N: __FUNCTION__, static locals, ...) of each CU (FILE symbol) in numeric order and put the
number gaps of original and rebuild side by side. The gaps of the per-declaration counter of the compiler (DECL_UID) must be the
same as in the original for the numbered symbol names to come out equal."""
import re, subprocess

READELF = 'readelf'

def numsyms(p, flt=None):
    """-> text lines: a '== <CU> <count>' header + '<number> +<gap> <name> <string>' lines (numbers below 100 are left out)."""
    sidx = {}
    for l in subprocess.run([READELF, '-SW', p], capture_output=True, text=True).stdout.splitlines():
        m2 = re.match(r'\s*\[\s*(\d+)\]\s+(\S+)\s+\S+\s+([0-9a-f]+)\s+([0-9a-f]+)\s+([0-9a-f]+)', l)
        if m2: sidx[int(m2.group(1))] = (int(m2.group(3), 16), int(m2.group(4), 16))
    d = open(p, 'rb').read(); cu = None; R = {}
    for l in subprocess.run([READELF, '-sW', p], capture_output=True, text=True).stdout.splitlines():
        f = l.split()
        if len(f) < 8: continue
        if f[3] == 'FILE': cu = f[7]; continue
        m = re.match(r'^(.+)\.(\d+)$', f[7])
        if not m or f[4] != 'LOCAL' or f[3] not in ('OBJECT', 'FUNC'): continue
        nm = m.group(1); n = int(m.group(2)); s = ''
        if nm == '__FUNCTION__' or nm == '__func__' or nm == '__PRETTY_FUNCTION__':
            a = int(f[1], 16)
            if f[6].isdigit() and int(f[6]) in sidx:
                ad, of = sidx[int(f[6])]; s = d[of + a - ad:of + a - ad + int(f[2]) - 1].decode('latin1')
        R.setdefault(cu, []).append((n, nm, s))
    out = []
    for cu, L in R.items():
        if flt and cu is None: break                    # a numbered symbol ahead of any FILE symbol (unnamed CU): stop here
        if flt and flt not in cu: continue
        L.sort(); out.append('== %s %d' % (cu, len(L))); pa = None
        for n, nm, s in L:
            if n < 100: continue
            out.append('%6d +%-5s %s %s' % (n, '' if pa is None else n - pa, nm, s)); pa = n
    return out

def _get(p, cu):
    r = []
    for l in numsyms(p, cu)[1:]:
        f = l.split(); r.append((int(f[0]), f[2], f[3] if len(f) > 3 else ''))
    return r

def numcmp(orig, obj, cu):
    """-> text lines: original number/gap | rebuilt number/gap | gap difference (original - rebuilt)  off = running difference.
    (When the CU name matches several FILE symbols there is more than one header and nothing can be read - an empty list then.)"""
    try: A = _get(orig, cu); B = _get(obj, cu)
    except (ValueError, IndexError): return []
    bn = {}
    for n, nm, s in B: bn.setdefault((nm, s), []).append(n)
    pa = pb = None; cum = 0; out = []
    for n, nm, s in A:
        L = bn.get((nm, s)); m = L.pop(0) if L else None
        da = None if pa is None else n - pa; db = None if (pb is None or m is None) else m - pb
        dd = '' if da is None or db is None else da - db
        if m is not None: cum = n - m
        out.append('%-34s %6d +%-5s | %6s +%-5s | %5s  off %d' % ((s or nm + ':'), n, '' if da is None else da, m, '' if db is None else db, dd if dd != 0 else '', cum))
        pa = n; pb = m if m is not None else pb
    return out

def gap_count(orig, obj, cu):
    """Number of numbered symbols whose gap differs from the original."""
    return sum(1 for l in numcmp(orig, obj, cu) if re.search(r'\|\s+-?\d+\s+off', l))

_NUMBERED = re.compile(r'^(.+)\.(\d+)$')

_NUMBERED_OF = {}
def numbered(path):
    """The numbered local symbols of a file by compilation unit, as its symbol table lists them -> [(FILE symbol, [(stem, number,
    type)])] in the order of the table (`.symtab` alone: readelf prints `.dynsym` too). A numbered symbol is a local OBJECT / FUNC
    / TLS symbol `stem.N`: a static local, a switch table (`CSWTCH.N`), `__FUNCTION__.N`, a clone (`f.part.N`, `f.constprop.N`).
    Kept per (path, size, time of the file): the original is asked for every object that is compared with it."""
    import os
    try: st = os.stat(path); key = (os.path.abspath(path), st.st_size, st.st_mtime_ns)
    except OSError: key = None
    if key is not None and key in _NUMBERED_OF: return _NUMBERED_OF[key]
    r = _numbered(path)
    if key is not None:
        while len(_NUMBERED_OF) >= 16: _NUMBERED_OF.pop(next(iter(_NUMBERED_OF)))
        _NUMBERED_OF[key] = r
    return r

def _numbered(path):
    out = []; cur = None; on = False
    for l in subprocess.run([READELF, '-sW', path], capture_output=True, text=True).stdout.splitlines():
        if l.startswith('Symbol table'): on = "'.symtab'" in l; cur = None; continue
        f = l.split()
        if not on or len(f) < 8 or not f[0].endswith(':'): continue
        if f[3] == 'FILE': cur = [f[7], []]; out.append(cur); continue
        if f[4] != 'LOCAL' or f[3] not in ('OBJECT', 'FUNC', 'TLS') or f[6] == 'UND': continue
        m = _NUMBERED.match(f[7])
        if not m: continue
        if cur is None: cur = [None, []]; out.append(cur)
        cur[1].append((m.group(1), int(m.group(2)), f[3]))
    return [(n, L) for n, L in out]

def name_diff(orig, rebuilt):
    """The numbered local symbols whose NAME is not the original's, per compilation unit (FILE symbol; one that stands several
    times is paired by its turn) -> dict(n = symbols compared, differ = how many names of the rebuild the original does not
    have (or the other way round, the larger count), cus = {FILE symbol: [[name in the original | None, name in the rebuild |
    None]]}) - the names of one stem are paired by their turn in the table; a name both have is no difference wherever it
    stands. None when a file has no FILE symbols. The number of such a symbol is the compiler's running count of declarations
    (and of clones), so another name is another count in front of it: something in the unit is declared, inlined or cloned in
    another order than in the original - and the symbol table of the linked file differs by it, whatever the code says."""
    A = numbered(orig); B = numbered(rebuilt)
    if not any(n is not None for n, _ in A) or not any(n is not None for n, _ in B): return None
    def by_cu(X):
        d = {}; seen = {}
        for n, L in X:
            seen[n] = seen.get(n, 0) + 1; d['%s%s' % (n, '' if seen[n] == 1 else '#%d' % seen[n])] = L
        return d
    a, b = by_cu(A), by_cu(B); total = 0; differ = 0; cus = {}
    for cu in list(a) + [c for c in b if c not in a]:
        la, lb = a.get(cu, []), b.get(cu, []); total += max(len(la), len(lb))
        if cu is None or 'None' == cu: continue
        ca = {}; cb = {}
        for st, n, ty in la: ca.setdefault(st, []).append(n)
        for st, n, ty in lb: cb.setdefault(st, []).append(n)
        rows = []
        for st in list(ca) + [s for s in cb if s not in ca]:
            xa, xb = ca.get(st, []), cb.get(st, []); common = []
            ra = list(xa); rb = list(xb)
            for v in xa:
                if v in rb: rb.remove(v); ra.remove(v)
            for i in range(max(len(ra), len(rb))):
                rows.append(['%s.%d' % (st, ra[i]) if i < len(ra) else None, '%s.%d' % (st, rb[i]) if i < len(rb) else None])
        if rows: cus[cu] = rows; differ += len(rows)
    return dict(n=total, differ=differ, cus=cus)

def name_diff_obj(orig, obj):
    """name_diff for one relocatable object against the linked original: the compilation units the object has (its FILE
    symbols) alone - the other units of the original are not the object's business -> [[name in the original | None, name in
    the object | None]]; None when the files carry no FILE symbols or the original has no unit of that name."""
    d = name_diff(orig, obj)
    if d is None: return None
    mine = {n for n, _ in numbered(obj) if n is not None}; have = {n for n, _ in numbered(orig) if n is not None}
    if not mine & have: return None
    return [r for cu, rows in d['cus'].items() if cu.split('#')[0] in mine for r in rows]

def name_text(d, show=4):
    """name_diff in one clause: `3 numbered symbol name(s) differ (a.c: CSWTCH.25 -> CSWTCH.30, ...)`; '' when none does."""
    if not d or not d.get('differ'): return ''
    parts = ['%s: %s' % (cu, '%s -> %s' % (o, r) if o and r else ('%s only in the original' % o if o else '%s only in the rebuild' % r)) for cu, rows in d['cus'].items() for o, r in rows]
    return '%d numbered symbol name(s) differ (%s%s)' % (d['differ'], ', '.join(parts[:show]), ' ...' if len(parts) > show else '')
