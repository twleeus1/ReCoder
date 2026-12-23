"""Compare the order of the .text.* sections of a rebuilt .o (= the order of the functions after linking) with the order of the
same functions in the original ELF. On the original side only functions present in the .o are kept and sorted by address (weak
template functions are left out: the original may hold the copy of another file).
Used instead of the numbered-symbol metric for targets without debug information (-ffunction-sections builds)."""
import re, difflib, subprocess

READELF = 'readelf'

def _sh(*a): return subprocess.run(a, capture_output=True, text=True).stdout

def symbols(path):
    """The symbols of one symbol table of a file: `.symtab` where the file has one, `.dynsym` otherwise - `readelf -sW` prints both
    and a global function stands in both, which must not make two addresses of it.
    -> [(value, type, bind, section index text, name, FILE symbol it stands below | None)] in the order of the table."""
    tabs = {}; cur = None; fil = None
    for l in _sh(READELF, '-sW', path).splitlines():
        m = re.match(r"Symbol table '([^']+)'", l)
        if m: cur = tabs.setdefault(m.group(1), []); fil = None; continue
        f = l.split()
        if cur is None or len(f) < 7 or not f[0].endswith(':') or not f[0][:-1].isdigit(): continue
        name = f[7] if len(f) > 7 else ''
        if f[3] == 'FILE': fil = name; continue
        if f[4] != 'LOCAL': fil_ = None                    # (global and weak symbols follow the local ones: they belong to no FILE symbol)
        else: fil_ = fil
        try: v = int(f[1], 16)
        except ValueError: continue
        cur.append((v, f[3], f[4], f[6], name, fil_))
    for k in ('.symtab', '.dynsym'):
        if tabs.get(k): return tabs[k]
    for v in tabs.values():
        if v: return v
    return []

def _sections(obj):
    secs = []
    for l in _sh(READELF, '-SW', obj).splitlines():
        m = re.search(r'\]\s+\.text\.(\S+)\s+PROGBITS', l)
        if m:
            n = m.group(1)
            if n.startswith('startup.'): continue
            secs.append(re.sub(r'^unlikely\.', '', n))
    return secs

def order(orig, obj):
    """-> (equal?, order in the .o, order in the original)"""
    secs = _sections(obj); weak = set(); files = set()
    for l in _sh(READELF, '-sW', obj).splitlines():
        f = l.split()
        if len(f) >= 8 and f[3] == 'FUNC' and f[4] == 'WEAK': weak.add(f[7])
        if len(f) >= 8 and f[3] == 'FILE': files.add(f[7])
    addr = {}; own = {}
    for v, ty, bind, shn, name, fil in symbols(orig):
        if ty != 'FUNC' or shn == 'UND': continue
        L = addr.setdefault(name, [])
        if v not in L: L.append(v)                          # (the same address twice is one function)
        if fil is not None and fil in files: own.setdefault(name, []).append(v)      # a local function below the FILE symbol of this object: its own copy
    mine = [s for s in secs if s not in weak]
    # several local functions of the same name: the copy below the FILE symbol of this object, else the address closest to this file's range
    known = [(own.get(s) or addr[s])[0] for s in mine if s in addr and (len(addr[s]) == 1 or len(own.get(s, ())) == 1)]
    lo, hi = (min(known), max(known)) if known else (0, 1 << 32)
    def pick(s):
        c = addr.get(s, [])
        if not c: return None
        if len(c) == 1: return c[0]
        o = own.get(s)
        if o and len(o) == 1: return o[0]
        inr = [a for a in (o or c) if lo - 0x400 <= a <= hi + 0x400] or [a for a in c if lo - 0x400 <= a <= hi + 0x400]
        return (inr or o or c)[0]
    ref = sorted([s for s in mine if pick(s) is not None], key=pick)
    return mine == ref, mine, ref

def diff_count(orig, obj):
    """Number of functions that are out of place compared with the original (+/- lines of the order diff). 0 when equal."""
    ok, mine, ref = order(orig, obj)
    if ok: return 0
    a = [x for x in mine if x in ref]; b = ref
    if a == b: return 0
    return sum(1 for l in difflib.unified_diff(b, a, 'orig', 'mine', n=1, lineterm='') if l[:1] in '+-' and l[:3] not in ('+++', '---'))
