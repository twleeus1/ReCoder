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
