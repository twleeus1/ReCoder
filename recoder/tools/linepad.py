"""Line-pinning generator - from an edited source with '@N' markers (.src) produce a source in which the text after each marker
lands exactly on line N.

Methods (chosen per target with linepad / linepad_rules in recoder.toml):
  pad       only fills with blank lines (an error if the line was already passed)
  trim      if the line was passed, deletes the blank lines just before it
  fit       if the preceding stretch overflows, deletes all its blank lines and, if still too long, joins short neighbouring lines
  fit-tail  if the preceding stretch overflows, deletes only as many blank lines as needed from its end, then joins short neighbours
(Preprocessor lines and lines with a // comment are never joined.)

Two line numbers therefore exist for a line of a .src: its line in the .src (what is edited) and its line in the generated source
(what the compiler counts: __LINE__, the line table, the dumps). linemap gives the second for every line of the first. It is not
"pin + distance from the pin": a stretch that overflows loses blank lines or has lines joined, and every line behind them moves up.
The generator and linemap are one code path (each generated line carries the .src lines it was made of), so they cannot disagree.

A pin cannot go back (the line is passed). A block that is to be counted as lines that stand earlier in the file - two blocks
written in another order than their numbers - takes a `#line` directive; the directive pins `@#N` / `@#` of an edited text
(`recoder variants`, `recoder apply-patch`) are turned into such directives by directives(), with the number that returns to
the generated file filled in."""

from .. import exc_text

class LinepadError(Exception):
    pass

# A generated line is (text, origins): origins = the indices of the .src lines it was made of - one for a line taken over, several
# for joined lines, none for a blank line the generator filled in.
def _lines(text): return [(l, (i,)) for i, l in enumerate(text.split('\n'))]
def _pin(l): return int(l[1:].split()[0])
def _blank(x): return x[0].strip() == ''
_FILL = ('', ())

def _finish(out): return '\n'.join(x[0] for x in out).rstrip('\n') + '\n'

def _pad(text, where=''):
    out = []
    for l in _lines(text):
        if l[0].startswith('@'):
            n = _pin(l[0])
            if not len(out) < n: raise LinepadError('line %d already passed (at %d)' % (n, len(out) + 1))
            while len(out) < n - 1: out.append(_FILL)
        else: out.append(l)
    return out

def _trim(text, where=''):
    out = []
    for i, l in enumerate(_lines(text)):
        if l[0].startswith('@'):
            n = _pin(l[0])
            while len(out) >= n and out and _blank(out[-1]): out.pop()
            if not len(out) < n: raise LinepadError('%s:%d: line %d already passed (at %d)' % (where, i + 1, n, len(out) + 1))
            while len(out) < n - 1: out.append(_FILL)
        else: out.append(l)
    return out

def _join(seg, k, where):
    while len(seg) > k:
        best = None
        for i in range(len(seg) - 1):
            a, b = seg[i][0], seg[i + 1][0]
            if a.lstrip().startswith('#') or b.lstrip().startswith('#') or '//' in a: continue
            c = len(a.strip()) + len(b.strip())
            if best is None or c < best[0]: best = (c, i)
        if best is None: raise LinepadError('cannot fit at %s' % where)
        i = best[1]; seg[i:i + 2] = [(seg[i][0].rstrip() + ' ' + seg[i + 1][0].strip(), seg[i][1] + seg[i + 1][1])]
    return seg

def _fit_all(seg, k, where):
    if len(seg) <= k: return seg
    seg = [x for x in seg if not _blank(x)]
    if len(seg) <= k: return seg
    return _join(seg, k, where)

def _fit_tail(seg, k, where):
    if len(seg) <= k: return seg
    seg = list(seg); i = len(seg) - 1
    while len(seg) > k and i >= 0:                  # remove blank lines one by one from the end
        if _blank(seg[i]): del seg[i]
        i -= 1
    if len(seg) <= k: return seg
    return _join(seg, k, where)

def _fit(text, fitter):
    segs = []; cur = []; marks = []
    for l in _lines(text):
        if l[0].startswith('@'):
            segs.append(cur); cur = []; marks.append(_pin(l[0]))
        else: cur.append(l)
    segs.append(cur); out = []
    for idx, seg in enumerate(segs):
        if idx < len(marks):
            k = marks[idx] - 1 - len(out)
            if k < 0: raise LinepadError('@%d unreachable (already %d lines)' % (marks[idx], len(out)))
            out += fitter(seg, k, '@%d' % marks[idx])
            while len(out) < marks[idx] - 1: out.append(_FILL)
        else: out += seg
    return out

_RUN = {'pad': _pad, 'trim': _trim, 'fit': lambda text, where='': _fit(text, _fit_all), 'fit-tail': lambda text, where='': _fit(text, _fit_tail)}

def pad(text, where=''): return _finish(_pad(text, where))
def trim(text, where=''): return _finish(_trim(text, where))
def fit(text, where=''): return _finish(_RUN['fit'](text, where))
def fit_tail(text, where=''): return _finish(_RUN['fit-tail'](text, where))

METHODS = {'pad': pad, 'trim': trim, 'fit': fit, 'fit-tail': fit_tail}

def linemap(method, text, where=''):
    """.src text -> [line number in the generated source (1-based) of each line of the text, in order]. None for an '@N' pin line and
    for a blank line the method deletes; lines the method joins have the same number. Raises what the generator raises (LinepadError
    for pins it cannot honour, ValueError for a pin that is no number) - approx is the fallback for a text that does not generate."""
    out = [None] * (text.count('\n') + 1)
    for n, (_, src) in enumerate(_RUN[method](text, where)):
        for i in src: out[i] = n + 1
    return out

def approx(lines):
    """Line numbers by the pins alone, for a text the generator rejects: the line after '@N' is line N and the lines behind it count on
    from there (a pin that is no number is passed over). Right wherever no stretch overflows; None for the pin lines."""
    out = []; n = 0
    for l in lines:
        if l.startswith('@'):
            try: n = _pin(l) - 1
            except (ValueError, IndexError): pass
            out.append(None)
        else: n += 1; out.append(n)
    return out

# ---------------------------------------------------------------- directive pins: a block that takes the lines of an earlier one
# A pin '@N' is a line of the generated file, so it cannot go back: a block that stands later in the file than the lines it is
# to be counted as (two blocks written in another order than their line numbers) needs a `#line N` directive - and one more
# behind it that returns to the count of the generated file, whose number is the generated line of that directive + 1 (known
# only when the file is generated). The edited text may say so with two markers, which directives() turns into the lines:
#   @#N      the text behind it is counted as line N (a `#line N` is written in its place - it takes one line)
#   @#       back to the lines of the generated file (`#line <its own generated line + 1>`)
# A pin '@M' behind a '@#N' returns by itself: the line in front of line M becomes `#line M` (the pin moves one line up and the
# directive takes that line), so the text behind a pin always stands on, and is counted as, the line of the pin.
_DPIN = None
def has_directive_pins(text):
    """Does a text use the directive pins `@#N` / `@#`?"""
    return text.startswith('@#') or '\n@#' in text

def directives(method, text, where=''):
    """A text with directive pins (`@#N`: count the next line as N; `@#`: back to the lines of the generated file) -> the text
    with `#line` directives in their place, which the generator takes like any other line. `@#N` becomes `#line N`; `@#`
    becomes `#line G+1` with G the line the directive itself gets in the generated file; an ordinary pin `@M` that follows a
    `@#N` with no `@#` in between becomes `@M-1` and `#line M`. The number of lines of the generated file stays what the pins
    say: each directive takes a line of its own, which the stretch in front of the next pin must have free (the generator says
    so when it has not). A text without such pins comes back as it is. Raises LinepadError for a marker that is no `@#N` /
    `@#`, and whatever the generator raises for the text."""
    global _DPIN
    if not has_directive_pins(text): return text
    import re
    _DPIN = _DPIN or re.compile(r'^@#\s*(\d*)\s*$')
    L = text.split('\n'); out = []; shifted = False; back = []
    for i, l in enumerate(L):
        if l.startswith('@#'):
            m = _DPIN.match(l)
            if not m: raise LinepadError('%s:%d: %r is no directive pin (`@#N`: count the next line as N, `@#`: back to the lines of the generated file)' % (where, i + 1, l[:40]))
            if m.group(1): out.append('#line %s' % m.group(1)); shifted = True
            else:
                if not shifted: raise LinepadError('%s:%d: `@#` without a `@#N` in front of it - the lines are those of the generated file there already' % (where, i + 1))
                back.append(len(out)); out.append('#line 0'); shifted = False
        elif l.startswith('@') and shifted:
            n = _pin(l)
            if n < 2: raise LinepadError('%s:%d: the pin @%d behind a directive pin has no line in front of it for the `#line` that returns to it' % (where, i + 1, n))
            out += ['@%d' % (n - 1), '#line %d' % n]; shifted = False
        else: out.append(l)
    if back:                                              # the generated line of each returning directive: known once the text is laid out
        gen = linemap(method, '\n'.join(out), where)
        for k in back: out[k] = '#line %d' % (gen[k] + 1)
    return '\n'.join(out)

def generate(method, srcpath, dstpath):
    """Read srcpath and write dstpath. Returns an error text or None."""
    if method not in METHODS: return 'linepad: unknown method %r (available: %s)' % (method, ' '.join(METHODS))
    try: s = METHODS[method](open(srcpath).read(), srcpath)
    except (LinepadError, ValueError, AssertionError) as e: return (str(e) or 'linepad fail: ' + exc_text(e))[-300:]      # (an exception without a message still says what it is and where it was raised)
    open(dstpath, 'w').write(s); return None

if __name__ == '__main__':          # python -m recoder.tools.linepad <method> <in.src> <out>   (for gen / build scripts; $RECODER_PYTHON is the interpreter recoder runs with)
    import sys
    if len(sys.argv) != 4: sys.exit('usage: python -m recoder.tools.linepad <%s> <in.src> <out>' % '|'.join(METHODS))
    err = generate(sys.argv[1], sys.argv[2], sys.argv[3])
    if err: sys.exit('linepad: %s: %s' % (sys.argv[2], err))
