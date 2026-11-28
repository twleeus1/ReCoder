"""Line-pinning generator - from an edited source with '@N' markers (.src) produce a source in which the text after each marker
lands exactly on line N.

Methods (chosen per target with linepad / linepad_rules in recoder.toml):
  pad       only fills with blank lines (an error if the line was already passed)
  trim      if the line was passed, deletes the blank lines just before it
  fit       if the preceding stretch overflows, deletes all its blank lines and, if still too long, joins short neighbouring lines
  fit-tail  if the preceding stretch overflows, deletes only as many blank lines as needed from its end, then joins short neighbours
(Preprocessor lines and lines with a // comment are never joined.)"""

class LinepadError(Exception):
    pass

def _finish(out): return '\n'.join(out).rstrip('\n') + '\n'

def pad(text, where=''):
    out = []
    for l in text.split('\n'):
        if l.startswith('@'):
            n = int(l[1:].split()[0])
            if not len(out) < n: raise LinepadError('line %d already passed (at %d)' % (n, len(out) + 1))
            while len(out) < n - 1: out.append('')
        else: out.append(l)
    return _finish(out)

def trim(text, where=''):
    out = []
    for i, l in enumerate(text.split('\n')):
        if l.startswith('@'):
            n = int(l[1:].split()[0])
            while len(out) >= n and out and out[-1].strip() == '': out.pop()
            if not len(out) < n: raise LinepadError('%s:%d: line %d already passed (at %d)' % (where, i + 1, n, len(out) + 1))
            while len(out) < n - 1: out.append('')
        else: out.append(l)
    return _finish(out)

def _join(seg, k, where):
    while len(seg) > k:
        best = None
        for i in range(len(seg) - 1):
            a, b = seg[i], seg[i + 1]
            if a.lstrip().startswith('#') or b.lstrip().startswith('#') or '//' in a: continue
            c = len(a.strip()) + len(b.strip())
            if best is None or c < best[0]: best = (c, i)
        if best is None: raise LinepadError('cannot fit at %s' % where)
        i = best[1]; seg[i:i + 2] = [seg[i].rstrip() + ' ' + seg[i + 1].strip()]
    return seg

def _fit_all(seg, k, where):
    if len(seg) <= k: return seg
    seg = [x for x in seg if x.strip() != '']
    if len(seg) <= k: return seg
    return _join(seg, k, where)

def _fit_tail(seg, k, where):
    if len(seg) <= k: return seg
    seg = list(seg); i = len(seg) - 1
    while len(seg) > k and i >= 0:                  # remove blank lines one by one from the end
        if seg[i].strip() == '': del seg[i]
        i -= 1
    if len(seg) <= k: return seg
    return _join(seg, k, where)

def _fit(text, fitter):
    segs = []; cur = []; marks = []
    for l in text.split('\n'):
        if l.startswith('@'):
            segs.append(cur); cur = []; marks.append(int(l[1:].split()[0]))
        else: cur.append(l)
    segs.append(cur); out = []
    for idx, seg in enumerate(segs):
        if idx < len(marks):
            k = marks[idx] - 1 - len(out)
            if k < 0: raise LinepadError('@%d unreachable (already %d lines)' % (marks[idx], len(out)))
            out += fitter(seg, k, '@%d' % marks[idx])
            while len(out) < marks[idx] - 1: out.append('')
        else: out += seg
    return _finish(out)

def fit(text, where=''): return _fit(text, _fit_all)
def fit_tail(text, where=''): return _fit(text, _fit_tail)

METHODS = {'pad': pad, 'trim': trim, 'fit': fit, 'fit-tail': fit_tail}

def generate(method, srcpath, dstpath):
    """Read srcpath and write dstpath. Returns an error text or None."""
    if method not in METHODS: return 'linepad: unknown method %r (available: %s)' % (method, ' '.join(METHODS))
    try: s = METHODS[method](open(srcpath).read(), srcpath)
    except (LinepadError, ValueError, AssertionError) as e: return (str(e) or 'linepad fail')[-300:]
    open(dstpath, 'w').write(s); return None

if __name__ == '__main__':          # python -m recoder.tools.linepad <method> <in.src> <out>   (for gen / build scripts; $RECODER_PYTHON is the interpreter recoder runs with)
    import sys
    if len(sys.argv) != 4: sys.exit('usage: python -m recoder.tools.linepad <%s> <in.src> <out>' % '|'.join(METHODS))
    err = generate(sys.argv[1], sys.argv[2], sys.argv[3])
    if err: sys.exit('linepad: %s: %s' % (sys.argv[2], err))
