"""Compare the order of the .text.* sections of a rebuilt .o (= the order of the functions after linking) with the order of the
same functions in the original ELF. On the original side only functions present in the .o are kept and sorted by address (weak
template functions are left out: the original may hold the copy of another file).
Used instead of the numbered-symbol metric for targets without debug information (-ffunction-sections builds)."""
import re, difflib, subprocess

READELF = 'readelf'

def _sh(*a): return subprocess.run(a, capture_output=True, text=True).stdout

def order(orig, obj):
    """-> (equal?, order in the .o, order in the original)"""
    secs = []
    for l in _sh(READELF, '-SW', obj).splitlines():
        m = re.search(r'\]\s+\.text\.(\S+)\s+PROGBITS', l)
        if m:
            n = m.group(1)
            if n.startswith('startup.'): continue
            secs.append(re.sub(r'^unlikely\.', '', n))
    weak = set()
    for l in _sh(READELF, '-sW', obj).splitlines():
        f = l.split()
        if len(f) >= 8 and f[3] == 'FUNC' and f[4] == 'WEAK': weak.add(f[7])
    addr = {}
    for l in _sh(READELF, '-sW', orig).splitlines():
        f = l.split()
        if len(f) >= 8 and f[3] == 'FUNC' and f[6] != 'UND': addr.setdefault(f[7], []).append(int(f[1], 16))
    mine = [s for s in secs if s not in weak]
    # several local functions of the same name: take the address closest to this file's range
    known = [addr[s][0] for s in mine if s in addr and len(addr[s]) == 1]
    lo, hi = (min(known), max(known)) if known else (0, 1 << 32)
    def pick(s):
        c = addr.get(s, [])
        if not c: return None
        inr = [a for a in c if lo - 0x400 <= a <= hi + 0x400]
        return (inr or c)[0]
    ref = sorted([s for s in mine if pick(s) is not None], key=pick)
    return mine == ref, mine, ref

def diff_count(orig, obj):
    """Number of functions that are out of place compared with the original (+/- lines of the order diff). 0 when equal."""
    ok, mine, ref = order(orig, obj)
    if ok: return 0
    a = [x for x in mine if x in ref]; b = ref
    if a == b: return 0
    return sum(1 for l in difflib.unified_diff(b, a, 'orig', 'mine', n=1, lineterm='') if l[:1] in '+-' and l[:3] not in ('+++', '---'))
