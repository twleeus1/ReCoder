"""Shared: link to the project configuration, the DB, target adapters (single-CU compile), scoring, locating functions.
All project values (paths, toolchains, targets, diagnostic markers, crossport groups) come from recoder.toml (config.py); the toolchain interface is in toolchain/."""
import os, re, sys, json, sqlite3, hashlib, shutil, subprocess, time, fnmatch, threading, contextlib
from . import config, toolchain
from .srctext import cxx_parts, base_name, _strip, find_func, LineMap
from .tools import linepad as _linepad, linetable as _lt, numsyms as _numsyms, funcorder as _funcorder

C = config.get()
P = C.project
HERE = os.path.dirname(os.path.abspath(__file__))
DB = C.db
SP = C.search_dir
PY = sys.executable
_lt.LD = C.ld; _lt.READELF = C.readelf; _lt.NM = C.nm; _numsyms.READELF = C.readelf; _funcorder.READELF = C.readelf
from . import scopes as _scopes
_scopes.CACHE = SP + '/cache'
toolchain.load(C)
from . import patterns as _patterns
_patterns.OPTIONS.update(C.pattern_options)

# ---------------------------------------------------------------- target adapters
# new target: add one [target.<name>] table to recoder.toml (README.md, "Project configuration").
TARGETS = C.targets
def tc_name(t):
    """Name of the toolchain plug-in of a target (toolchain key of the target table)."""
    return TARGETS[t]['tc']
def tc(t): return toolchain.get(tc_name(t))
def feat(t, k, default=True):
    """Scoring features per target: lines (line-table comparison), numgap (numbered-symbol gaps: True | 'order' = function order | False), dwarf (CU table of the original), weakpass,
    scopes (the scope trees of the debug information - inlined call sites, lexical blocks: scopes.py; on wherever the original has them)."""
    return TARGETS[t].get('features', {}).get(k, default)
def is_flat(t): return TARGETS[t].get('layout') == 'flat'

def tdir(t): return C.sources + '/' + TARGETS.get(t, {}).get('dir', t)
def orig(t): return TARGETS[t]['orig']
def product(t): return TARGETS[t]['product']
def srcroot(t, root=None):
    """Directory of the editable sources: <target>/src in the default layout, <target> itself in the flat layout."""
    root = root or tdir(t)
    return root if is_flat(t) else root + '/src'
def gen_name(t, f):
    """Name in src -> generated name (util.c.src -> util.c; with gen_ext, App.src -> App.cpp)."""
    g = TARGETS[t].get('genname')
    return g(f) if g else (f[:-4] if f.endswith('.src') else f)

def src_files(t, srcdir=None):
    """(file name, relative path it is generated to | None) of the target's src/. In the flat layout only files matching srcglob (a generated X.cpp is skipped when X.src exists)."""
    T = TARGETS[t]; d = srcdir or srcroot(t); r = []
    names = sorted(os.listdir(d)); have = set(names)
    for f in names:
        n = gen_name(t, f)
        if any(fnmatch.fnmatch(n, s) for s in T['skip']) or any(fnmatch.fnmatch(f, s) for s in T['skip']): continue
        if is_flat(t):
            if not any(fnmatch.fnmatch(f, g) for g in T['srcglob']) or not os.path.isfile(d + '/' + f): continue
            if not f.endswith('.src') and any(gen_name(t, x) == f for x in have if x.endswith('.src')): continue     # generated from a .src
        r.append((f, T['dest'](n) + '/' + n))
    return r

def dest_dirs(t, srcdir=None):
    return set(TARGETS[t]['dest'].values) | set(TARGETS[t]['dest'](n) for n in [gen_name(t, f) if is_flat(t) else f[:-4] for f, _ in src_files(t, srcdir)])

def make_workdir(t, srcdir, w):
    """Build work directory w (copy of the target root: w/src = editable sources, the rest = generated) from the sources in srcdir. Returns an error text or None."""
    os.makedirs(w + '/src')
    for d in dest_dirs(t, srcdir): os.makedirs(w + '/' + d, exist_ok=True)
    for f, dst in src_files(t, srcdir):
        shutil.copyfile(srcdir + '/' + f, w + '/src/' + f)
        e = gen_one(t, w + '/src/' + f, w + '/' + dst, f)
        if e: return 'gen fail %s: %s' % (f, e)
    for src, dst in TARGETS[t].get('prep', ()):            # headers from outside the toolchain and the like (what build.sh copies into OUT/inc)
        p = w + '/' + dst
        if os.path.exists(p): continue
        os.makedirs(os.path.dirname(p), exist_ok=True)
        if os.path.isdir(src): shutil.copytree(src, p, symlinks=False)
        else: shutil.copyfile(src, p)
    return None

def gen_one(t, srcpath, dstpath, name):
    n = gen_name(t, name)
    if os.path.lexists(dstpath): os.unlink(dstpath)       # unlink first so that hard-linked copies are not modified
    if not name.endswith('.src'):
        shutil.copyfile(srcpath, dstpath); return None
    return _linepad.generate(TARGETS[t]['linepad'](n), srcpath, dstpath)

def pin_directives(t, F):
    """The directive pins of edited source texts ({file: text}; `@#N`: count the next line as N, `@#`: back to the lines of
    the generated file - tools.linepad.directives) turned into `#line` directives, each .src with the line generator method
    of its file -> ({file: text}, None) - the same dict when no text uses them - or (None, why they do not fit)."""
    if not any(f.endswith('.src') and _linepad.has_directive_pins(s) for f, s in F.items()): return F, None
    G = dict(F)
    for f, s in F.items():
        if not f.endswith('.src') or not _linepad.has_directive_pins(s): continue
        try: G[f] = _linepad.directives(TARGETS[t]['linepad'](gen_name(t, f)), s, f)
        except (_linepad.LinepadError, ValueError, IndexError) as e: return None, 'directive pins of %s: %s' % (f, str(e) or type(e).__name__)
    return G, None

PIN_HINT = ' - a pin `@N` is a line of the generated file and cannot go back; to count a block that stands later in the file as earlier lines write `@#N` in front of it (a `#line N` is generated) and `@#` behind it, or let the next pin return (docs: variants, directive pins)'
def pin_hint(err):
    """PIN_HINT when a generator message says that a pin lies behind the line the text has reached, else ''."""
    return PIN_HINT if ('unreachable (already' in err or 'already passed' in err) else ''

def target_key(name):
    """A search target by what it may be called -> its name in the configuration, or None: the name itself, the label of the
    build unit of that name, the file name of its original or of its product (`prog.exe` for the target `prog`) - also
    without regard to case. A name that fits several targets is none of them."""
    if name in TARGETS: return name
    if not isinstance(name, str) or not name: return None
    low = name.lower(); hit = []
    lab = {u['name']: str(u.get('label', '')).lower() for u in getattr(C, 'units', ()) or ()}
    for t, T in TARGETS.items():
        names = {t.lower(), lab.get(t, ''), os.path.basename(T.get('orig') or '').lower(), os.path.basename(str(T.get('product') or '')).lower()} - {''}
        if low in names: hit.append(t)
    return hit[0] if len(hit) == 1 else None

def unit_key(name):
    """A build unit by what it may be called -> its name, or None: the name, its label, the file name of its original - also
    without regard to case; a name that fits several units is none of them."""
    us = list(getattr(C, 'units', ()) or ())
    if any(u['name'] == name for u in us): return name
    if not isinstance(name, str) or not name: return None
    low = name.lower()
    hit = [u['name'] for u in us if low in {u['name'].lower(), str(u.get('label', '')).lower()} | {os.path.basename(o).lower() for o, p in u['prod']}]
    return hit[0] if len(hit) == 1 else None

def line_map(t, f, lines, method=None):
    """The line numbers of source file f (name in src) of target t whose text is lines -> srctext.LineMap: for every line its number in
    the generated file and the (file, line) the compiler counts. A .src goes through the line generator of the target itself (the
    method of linepad / linepad_rules, or method), so a stretch that overflows - blank lines deleted, lines joined - is numbered as
    it is generated; when the generator rejects the text the numbers are read from the pins alone and the map says so (exact = False)."""
    name = os.path.basename(gen_name(t, f)) if t in TARGETS else (f[:-4] if f.endswith('.src') else f)
    if not f.endswith('.src'): return LineMap(name, f, lines)
    method = method or TARGETS[t]['linepad'](gen_name(t, f))
    try: return LineMap(name, f, lines, _linepad.linemap(method, '\n'.join(lines), f))
    except (_linepad.LinepadError, ValueError, IndexError) as e:
        return LineMap(name, f, lines, _linepad.approx(lines), False, (str(e) or type(e).__name__)[-200:])

def base_dir(t):
    """Baseline work directory made from the current state of the target's src (reused while the source hash is the same)."""
    h = hashlib.sha1()
    for f, _ in src_files(t): h.update(f.encode()); h.update(open(srcroot(t) + '/' + f, 'rb').read())
    w = '%s/work/%s/base_%s' % (SP, t, h.hexdigest()[:10])
    if os.path.exists(w + '/.ok'): return w
    with lock('%s/locks/base-%s.lock' % (SP, t)):          # several commands started at once after a source change: one makes the copy, the others wait for it
        if os.path.exists(w + '/.ok'): return w
        shutil.rmtree(w, ignore_errors=True)
        e = make_workdir(t, srcroot(t), w)
        if e: raise SystemExit('base ' + e)
        open(w + '/.ok', 'w').close()
    return w

def compile_cu(t, w, cu, extra=''):
    """Compile one CU in work directory w (copy of the target root) -> w/out/<cu>.o  (toolchain plug-in: toolchain/, registered from recoder.toml)."""
    return tc(t).compile(TARGETS[t], w, cu, extra)

def compile_cmd(t, cu, extra=''):
    """For the evidence of a verdict: the command string the compiler actually receives."""
    return tc(t).command(TARGETS[t], cu, extra)

# ---------------------------------------------------------------- scoring
def _numgap(t, o, cu):
    k = feat(t, 'numgap')
    if not k: return 0
    if k == 'order':        # target without debug information: function order inside the .o instead of numbered symbols (a different placement changes the linked file)
        return _funcorder.diff_count(orig(t), o)
    src = TARGETS[t]['cus'][cu].split('/')[-1]
    return _numsyms.gap_count(orig(t), o, src)

def _line_main(t):
    """The 'main files' whose name is omitted in line-table notation (the CU sources of the target)."""
    return tuple(p.split('/')[-1] for p in TARGETS[t]['cus'].values())

_LRD = {}
def _orig_lines(t):
    import pickle
    if t in _LRD: return _LRD[t]
    ds = tuple(TARGETS[t].get('line_defsym', ()))
    c = '%s/cache/lines_%s.pkl' % (SP, t)
    if os.path.exists(c): R = pickle.load(open(c, 'rb'))
    else:
        os.makedirs(os.path.dirname(c), exist_ok=True)
        Ro = sorted(_lt.rows(orig(t), ds), key=lambda r: r[0]); R = (Ro, _lt.funcs(orig(t), ds))
        pickle.dump(R, open(c + '.tmp%d' % os.getpid(), 'wb')); os.replace(c + '.tmp%d' % os.getpid(), c)
    _LRD[t] = R; return R

ROWS_KEEP = 48          # per function: the lines that differ are kept by name up to this many, beyond that only counted
ROWS_VERSION = 1        # form of the `rows` of a compile result (search.evaluate scores a cached result of another form again)

def _rowset(R, K, a, s, main):
    """The source lines that function [a, a+s) has line rows for, as a set of '[file:]line' (the name of a file listed in main is
    omitted, as in linetable.fmt). Addresses, the number of rows per line and the discriminators are left out: they follow the block
    layout, so they differ wherever the code differs - which lines have code at all does not, it follows the line breaks of the source."""
    import bisect
    out = set(); a &= ~1; i = bisect.bisect_left(K, a)                 # (a Thumb symbol carries bit 0)
    while i < len(R) and R[i][0] < a + s:
        ad, f, ln, dd, st = R[i]; i += 1; out.add('%s%d' % ('' if f in main else f + ':', ln))
    return out

def _rowsort(rows):
    """Row names in the order of file and line number."""
    return sorted(rows, key=lambda x: (x.rpartition(':')[0], int(x.rpartition(':')[2])))

def row_digest(miss):
    """Short digest of a list of row names (what the short form of row_diff keeps of the missing rows)."""
    return hashlib.sha1('\n'.join(_rowsort(miss)).encode()).hexdigest()[:8]

def row_diff(A, B, named=True):
    """Two row sets (original, rebuilt) -> None when they agree, else
      named:  [rows missing in the rebuild, rows the original does not have, [missing row...] | None, [surplus row...] | None]
              (the rows by name while they are few - ROWS_KEEP - else only the counts)
      else:   [rows missing, rows the original does not have, digest of the missing rows]  (the short form kept for the functions nobody asked about)."""
    miss = _rowsort(set(A) - set(B)); extra = _rowsort(set(B) - set(A))
    if not miss and not extra: return None
    if not named: return [len(miss), len(extra), row_digest(miss)]
    few = len(miss) <= ROWS_KEEP and len(extra) <= ROWS_KEEP
    return [len(miss), len(extra), miss if few else None, extra if few else None]

def line_dist(A, B):
    """Number of line-table rows in which two row lists of one function (linetable.fmt: offset:line...) differ: rows of one list that the
    other does not have at that place, a replaced stretch counted by its longer side. 0 = the same table."""
    if A == B: return 0
    import difflib
    return sum(max(i2 - i1, j2 - j1) for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, A, B, autojunk=False).get_opcodes() if tag != 'equal')

PLACES_MAX = 80
def row_places(A, B):
    """Two row lists of one function whose code is the same (linetable.fmt: offset:[file:]line[/dN][!]; A the original's, B the
    rebuild's), place by place -> dict(n = rows that differ place by place (line_dist), pairs = [[row of the original | '', row of
    the rebuild | '']] the stretches that differ, aligned - at most PLACES_MAX). A table with the rows of the original, each as
    often, can still have them at other offsets: the multiset measure says 0 and this names the offsets."""
    import difflib
    out = []; n = 0
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, A, B, autojunk=False).get_opcodes():
        if tag == 'equal': continue
        k = max(i2 - i1, j2 - j1); n += k
        out += [[A[i1 + d] if i1 + d < i2 else '', B[j1 + d] if j1 + d < j2 else ''] for d in range(k)]
    return dict(n=n, pairs=out[:PLACES_MAX])

def place_text(p, show=12):
    """row_places as text: `+0x1a 1234 | +0x1e 1234; +0x1e 1240/d1 | -` (offset and row of the original | of the rebuild)."""
    one = lambda x: '-' if not x else '+%#x %s' % (int(x.split(':', 1)[0]), x.split(':', 1)[1])
    return '; '.join('%s | %s' % (one(a), one(b)) for a, b in p['pairs'][:show]) + (' ... (+%d)' % (p['n'] - show) if p['n'] > show else '')

def row_bag(L):
    """The rows of a function (linetable.fmt: offset:[file:]line[/d<discriminator>][!]) without their offsets, as a multiset
    {'[file:]line[/dN][!]': how many}. The offsets follow the code; which rows there are, and how many of each, follows the source
    lines and the blocks - what an edit elsewhere must leave alone."""
    import collections
    return dict(collections.Counter(x.split(':', 1)[1] for x in L))

def bag_dist(A, B):
    """Rows by which two row multisets differ: those of A that B lacks + those of B that A lacks (each as often as it is missing)."""
    return sum(max(n - B.get(k, 0), 0) for k, n in A.items()) + sum(max(n - A.get(k, 0), 0) for k, n in B.items())

def rowkey(k):
    """Sort key of a row '[file:]line[/dN][!]': file, line, the text."""
    f, _, ln = k.split('/')[0].rstrip('!').rpartition(':')
    return (f, int(ln) if ln.isdigit() else 0, k)

def bag_less(A, B):
    """The rows of multiset A that B lacks, by name in the order of file and line: ['row', 'row x3' (three times more in A), ...]."""
    return ['%s%s' % (k, ' x%d' % (n - B.get(k, 0)) if n - B.get(k, 0) > 1 else '') for k, n in sorted(A.items(), key=lambda kv: rowkey(kv[0])) if n > B.get(k, 0)]

def _linestate(t, o, ok, pairs=None, named=(), dist=None, sig=None):
    """Line table of a rebuilt .o against the original -> (bad, rows).
    bad  = the functions of ok (code matches) whose rows differ - compared row by row with the offsets (linetable.fmt).
           dist (a dict, when given) receives for each of them the number of rows that differ (line_dist).
    rows = {function: row_diff} of every paired function whose row set (_rowset: the lines that have code) differs from the original's,
           whether its code matches or not: the offsets of a function that differs cannot be compared, the lines it has rows for can -
           a change that leaves a line of the original without code (two statements joined on one line) shows there.
           pairs = {rebuilt symbol: (symbol in the original, its address, size)} from the comparer (a clone may carry another number
           in the original); without it the functions of ok under their own names.
           named = the functions whose rows are kept by name (True: all; clone numbers ignored), the others in the short form.
    sig (a dict, when given) receives for every paired function dict(n = its rows, dist = rows by which its row multiset differs from
           that of the original (bag_dist: line, discriminator and the `!` of a row that is no statement start, each row as often
           as it is there - finer than rows, which is a set of lines), dig = digest of its row list with the offsets, bag = the
           multiset, obag = that of the original[, places = row_places: the rows that stand at another offset, original against
           rebuild - for a function of ok whose table differs]) - what the apply path compares before and after an edit for the
           functions the edit does not touch (search.rows_state), and the row distance `recoder variants` shows."""
    from . import fcmp
    ds = tuple(TARGETS[t].get('line_defsym', ())); main = _line_main(t); thumb = feat(t, 'thumb_lines', False)
    Ro, Fo = _orig_lines(t); Ko = [r[0] for r in Ro]
    Rx = sorted(_lt.rows(o, ds), key=lambda r: r[0]); Fx = _lt.funcs(o, ds); Kx = [r[0] for r in Rx]
    bad = []; okset = set(ok)
    for f in ok:
        if f not in Fo or f not in Fx: continue
        A = _lt.fmt(Ro, Ko, *Fo[f], main=main); B = _lt.fmt(Rx, Kx, *Fx[f], main=main)
        if thumb:   # Thumb odd addresses: drop the row where the end of a function (first row of the next one) shows up as s-1
            A = [x for x in A if not x.startswith('%d:' % (Fo[f][1] - 1))]; B = [x for x in B if not x.startswith('%d:' % (Fx[f][1] - 1))]
        if A != B:
            bad.append(f)
            if dist is not None: dist[f] = line_dist(A, B)
    rows = {}; want = named if named is True else {fcmp.nclone(x) for x in named}
    for f, (on, oa, osz) in (pairs if pairs is not None else {f: (f, None, None) for f in ok}).items():
        if f not in Fx: continue
        if on in Fo and (oa is None or (Fo[on][0] & ~1) == oa): a, s = Fo[on]
        elif oa is not None and osz: a, s = oa, osz                   # a name several units define: the body the comparer paired
        else: continue
        d = row_diff(_rowset(Ro, Ko, a, s, main), _rowset(Rx, Kx, Fx[f][0], Fx[f][1], main), want is True or fcmp.nclone(f) in want)
        if d: rows[f] = d
        if sig is not None:
            A = _lt.fmt(Ro, Ko, a & ~1, s, main=main); B = _lt.fmt(Rx, Kx, Fx[f][0] & ~1, Fx[f][1], main=main)
            if thumb: A = [x for x in A if not x.startswith('%d:' % (s - 1))]; B = [x for x in B if not x.startswith('%d:' % (Fx[f][1] - 1))]
            bg = row_bag(B); ob = row_bag(A); sig[f] = dict(n=len(B), dist=bag_dist(ob, bg), dig=hashlib.sha1('\n'.join(B).encode()).hexdigest()[:10], bag=bg, obag=ob)
            if f in okset and A != B: sig[f]['places'] = row_places(A, B)      # (the code matches: the offsets of the two tables are the same code - which row stands at which offset)
    return bad, rows

_SCOPES = {}
def scopes_on(t):
    """Are the scope trees of the debug information compared for target t (scopes.py: inlined call sites with their call lines,
    lexical blocks)? Yes when its original has debug information for functions, unless the feature `scopes` is switched off."""
    if t not in _SCOPES:
        try: _SCOPES[t] = bool(feat(t, 'scopes')) and bool(_scopes.load(orig(t), cache=True)['dwarf'])
        except OSError: _SCOPES[t] = False
    return _SCOPES[t]

def scope_state(t, o, r, named=()):
    """The scope trees of a rebuilt .o against the original (scopes.compare; r = the result of the comparer for the pair)
    -> None when the target has none, else (short, detail): short = {function: [calls, blocks, extents, decls, kinds, digest]} for the
    functions whose tree differs (entries that differ per kind - scopes.short), detail = {function: [lines]} for those of them that
    are named (True: all; clone numbers ignored)."""
    from . import fcmp
    if not scopes_on(t): return None
    sc = _scopes.compare(orig(t), o, r)
    if sc is None: return None
    want = named if named is True else {fcmp.nclone(x) for x in named}
    return ({f: _scopes.short(d) for f, d in sc['funcs'].items()},
            {f: _scopes.lines(d, head=False)[:_scopes.DETAIL] for f, d in sc['funcs'].items() if want is True or fcmp.nclone(f) in want})

def line_funcs(t, o, r=None):
    """The functions of a rebuilt .o whose code matches the original and whose line table differs from it row by row - the
    `line` of apply-patch and of variants (score: linebad) - -> {function: [rows by which its row multiset - line, discriminator,
    statement flag - differs from the original's (bag_dist: the `rows` of variants and of apply-patch), rows that differ place by
    place with the offsets (line_dist; never 0 here: the same rows at other offsets differ too)]}; None for a target whose line
    tables are not compared. r = the result of the comparer for the pair, when it is at hand."""
    from . import fcmp
    if not feat(t, 'lines'): return None
    r = r or fcmp.compare_obj(orig(t), o); ok = []; pairs = {}
    for x in r['funcs']:
        if x['grade'] in ('missing', 'extra') or x.get('foreign'): continue
        pairs[x['name']] = (x['oname'], x.get('oaddr'), x['osize'])
        if not x['renum'] and x['grade'] in ('match', 'align'): ok.append(x['name'])
    rel = fcmp.load(orig(t)).rel; dist = {}; sig = {}
    bad, _ = _linestate(t, o, ok, {k: (on, None if rel else oa, osz) for k, (on, oa, osz) in pairs.items()}, (), dist, sig)
    return {f: [(sig.get(f) or {}).get('dist', dist.get(f, 0)), dist.get(f, 0)] for f in bad}

def fullname(names, short):
    """Turn a truncated name (prefix) back into the full symbol."""
    if short in names: return short
    c = [n for n in names if n.startswith(short)]
    return c[0] if len(c) == 1 else short

def osyms(o):
    out = subprocess.run([C.readelf, '-sW', o], capture_output=True, text=True).stdout
    return [l.split()[7] for l in out.splitlines() if len(l.split()) >= 8 and l.split()[3] == 'FUNC' and l.split()[6] != 'UND']

def is_ok(state):
    """Is the function verdict 'code matches' (MATCH = same bytes, ALIGN = only alignment / padding differs)."""
    return state in ('MATCH', 'ALIGN')

def score(t, o, cu, fns=(), lines=True, rownames=None, rowsig=False):
    """Whole CU: matches/total, per function (orig, rec, state), numgap, functions with line-table differences (linebad: matching
    functions, row by row, linedist: how many rows of each differ; rows: every function, the rows it lacks / has too many - _linestate;
    by name for the wanted functions fns, or for rownames when given - True = all), diff of the wanted functions.
    The verdict comes from fcmp (the one comparer). state: MATCH / ALIGN (alignment only - counted as match) / DIFF / RENUM (same code, only the clone number differs - not counted as match).
    'Copies of another CU' of weak symbols (foreign) and functions absent from the original are left out. match = MATCH + ALIGN, exact = MATCH only.
    Where the original has debug information for functions: scopes = {function: [calls, blocks, extents, decls, kinds, digest]} for the
    functions whose scope tree differs (scope_state: inlined call sites - DW_AT_call_line -, lexical blocks, declaration lines, extents),
    scoped = the lines that name the differences, for the same functions as the rows."""
    from . import fcmp
    r = fcmp.compare_obj(orig(t), o)
    funcs = {}; grades = {}; pairs = {}
    for x in r['funcs']:
        if x['grade'] in ('missing', 'extra') or x.get('foreign'): continue
        st = 'RENUM' if x['renum'] else {'match': 'MATCH', 'align': 'ALIGN', 'diff': 'DIFF'}[x['grade']]
        funcs[x['name']] = (x['osize'], x['rsize'], st); grades[x['name']] = x.get('note') or ''; pairs[x['name']] = (x['oname'], x.get('oaddr'), x['osize'])
    ok = [k for k, v in funcs.items() if is_ok(v[2])]
    res = dict(match=len(ok), total=len(funcs), funcs=funcs, numgap=_numgap(t, o, cu),
               exact=sum(1 for v in funcs.values() if v[2] == 'MATCH'), align=sum(1 for v in funcs.values() if v[2] == 'ALIGN'),
               notes={k: v for k, v in grades.items() if v}, unver=r['unver'])
    if lines and feat(t, 'lines'):
        rel = fcmp.load(orig(t)).rel                     # a relocatable original: its addresses are those of the temporary link of linetable, not the comparer's
        res['linedist'] = {}
        if rowsig: res['rowsig'] = {}                  # (rows of every function as a multiset with a digest - _linestate; for the apply path)
        res['linebad'], res['rows'] = _linestate(t, o, ok, {k: (on, None if rel else oa, osz) for k, (on, oa, osz) in pairs.items()}, fns if rownames is None else rownames, res['linedist'], res.get('rowsig'))
    else: res['linebad'] = []; res['rows'] = {}; res['linedist'] = {}
    if lines:
        try:
            sc = scope_state(t, o, r, fns if rownames is None else rownames)
            if sc is not None: res['scopes'], res['scoped'] = sc
        except Exception as ex: res['scopes_error'] = repr(ex)[:200]
    if feat(t, 'weakpass', False):          # names of weak symbols (inline / template copies) - used when the target is looked at as a whole (search.baseline)
        R = fcmp.load(o); res['weak'] = sorted({x['name'] for x in r['funcs'] if 'si' in x and R.syms[x['si']][5] == 'STB_WEAK'})
    res['fdiff'] = {}; res['fpick'] = {}                 # fpick: which body of the original each wanted function was compared with (fcmp.difflines picked)
    if fns:
        for fn, v in fcmp.difflines(orig(t), o, list(fns), res['fpick']).items(): res['fdiff'][fn] = v  # (orig, rec, diff lines)
    return res

CODE_VERSION = 13       # form of code_state (part of the cache key of the results that carry it); 8: with the digest of the numbered symbol names (search.place_state numsig), 9: and those whose name is not that of the original (numnames), 10 - 12: the attributes of the entries of .debug_info (dies.state v5), the rows of a function place by place (rowbag places), 13: a compile result carries the digest of the whole object too (code_state obj=True)
ORDER_VERSION = 2       # how the num of a target scored by function order is counted (tools.funcorder; part of the cache key of its compile results); 2: one symbol table, the copy below the FILE symbol of the object
def code_state(o, obj=False):
    """What a relocatable object loads, as digests: dict(all = one digest over every section that is loaded (SHF_ALLOC: code, literal
    pools, data, read-only data, unwind tables - not the debug sections, not the symbol table) with its relocations, funcs = {function
    symbol: digest of its bytes and of the relocations inside it}). Two compiles of one CU with the same state have the same code: a
    change of the source that only moves line rows leaves it as it is. A relocation is taken with the name of its symbol (of a section
    symbol the name of the section), so a symbol that merely moves in the symbol table does not count.
    order = the function symbols in the order the compiler emitted them (by section, then by address: with -ffunction-sections the
    order of the .text.* sections) - what the linker lays out, and what an edit in one function can change for another.
    With obj=True also obj = one digest over the object as a whole: `all`, and the bytes of every section that is not loaded
    - the line number programs, the frame entries, the range and location lists, the symbol table, the relocations - except
    the sections that carry the directory the compiler ran in (OBJ_SKIP: `.debug_info`, `.debug_str` and what relocates
    them), so that two compiles of the same source in two work directories still agree. An edit that leaves the code as it
    is and moves line rows changes it: what search.build_seen holds a full build against when the code says nothing. (Asked
    for, not part of the state itself: two objects with the same code have the same state whatever their debug sections say.)"""
    from . import fcmp
    O = fcmp.load(o); H = hashlib.sha1(); funcs = {}
    def rname(si):
        n, sh, v, sz, t, bd = O.syms[si]
        return ('%s+%x' % (O.secs[sh].name, v)) if (t == 'STT_SECTION' and isinstance(sh, int)) else n
    rel = {i: sorted((off, ty, rname(si), ad) for off, (ty, si, ad) in d.items()) for i, d in O.relocs.items()}
    for i, s in enumerate(O.secs):
        if not (s['sh_flags'] & 2) or not s['sh_size']: continue                 # SHF_ALLOC
        H.update(('%s|%d|%s|' % (s.name, s['sh_size'], s['sh_type'])).encode())
        if s['sh_type'] != 'SHT_NOBITS': H.update(O.sdata(i))                    # (.bss has a size and no bytes: a gigabyte of zeros is not made to be hashed)
        H.update(repr(rel.get(i, [])).encode())
    place = []
    for n, si in O.func_syms():
        _, sh, v, sz, t, bd = O.syms[si]
        if not isinstance(sh, int): continue
        a = v & ~1; h = hashlib.sha1(O.sdata(sh)[a:a + sz]); h.update(repr([(off - a, ty, rn, ad) for off, ty, rn, ad in rel.get(sh, []) if a <= off < a + sz]).encode())
        funcs[n] = hashlib.sha1((funcs.get(n, '') + h.hexdigest()).encode()).hexdigest()[:12]      # (a name defined twice: both bodies)
        place.append((sh, a, n))
    out = dict(all=H.hexdigest()[:16], funcs=funcs, order=list(dict.fromkeys(n for _, _, n in sorted(place))))
    if obj:
        W = hashlib.sha1(H.digest())
        for s in O.secs:
            n = s.name; b = n[5:] if n.startswith('.rela.') else (n[4:] if n.startswith('.rel.') else n)
            if (s['sh_flags'] & 2) or not s['sh_size'] or s['sh_type'] in ('SHT_NOBITS', 'SHT_NULL') or b in OBJ_SKIP: continue
            W.update(('%s|%d|%s|' % (n, s['sh_size'], s['sh_type'])).encode()); W.update(s.data())
        out['obj'] = W.hexdigest()[:16]
    return out

OBJ_SKIP = ('.debug_info', '.debug_str', '.debug_line_str', '.debug_types')       # sections of an object that carry the directory it was compiled in (DW_AT_comp_dir, directly or as a string offset): left out of the digest of the whole object (code_state obj)

def fn_cu(t, fn):
    """Function -> CU from the functions table of the DB."""
    r = db().execute('select cu, func from functions where target=? and (func=? or base=?)', (t, fn, fn)).fetchone()
    return r

# ---------------------------------------------------------------- locating functions (.src)
def src_name(t, sym):
    """Name to look for in the source: 'Class::method' for class members (targets with cxxnames only), base_name otherwise."""
    if t in TARGETS and TARGETS[t].get('cxxnames'):
        p = cxx_parts(sym)
        if p: return '::'.join(p)
    return base_name(sym)

def locate(t, fn, srcdir=None):
    """The .src file and line range of a function definition. With several hits the first (.c/.item/.cpp preferred)."""
    name = src_name(t, fn); hits = []
    for f, dst in src_files(t, srcdir):
        L = open((srcdir or srcroot(t)) + '/' + f, errors='replace').read().split('\n')
        r = find_func(L, name)
        if r: hits.append((0 if not f.replace('.src', '').endswith('.h') else 1, f, r))
    if not hits: return None
    hits.sort(); return hits[0][1], hits[0][2]

def cu_of_src(t, f):
    n = gen_name(t, f)
    for cu, p in TARGETS[t]['cus'].items():
        if p == n or p.endswith('/' + n): return cu
    return None

# ---------------------------------------------------------------- locks between processes
try: import fcntl
except ImportError: fcntl = None            # no flock on this platform: the locks do nothing, so do not run commands in parallel there

class Lock:
    """Advisory lock between recoder processes: flock on a lock file. It guards a work directory that is rebuilt in place and shared by
    every command (baseline copy, status build copy, verify copy, snapshot compile) and the apply path of a target.
    `with lock(path):` holds it exclusively and may be nested in one process. acquire(shared=True) turns it into a shared lock (flock
    converts by letting go first, so a process never deadlocks on its own lock); with keep set, leaving `with` does not let go.
    The lock goes away with the process (or with the last worker process forked while it was held)."""
    def __init__(self, path): self.path = path; self.fd = None; self.depth = 0; self.keep = False
    def acquire(self, shared=False, on_wait=None):
        """on_wait(): called once when the lock is not free at once (another process holds it) - before waiting for it."""
        if fcntl is None: return self
        if self.fd is None:
            os.makedirs(os.path.dirname(self.path), exist_ok=True); self.fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o666)
        how = fcntl.LOCK_SH if shared else fcntl.LOCK_EX
        if on_wait is not None:
            try: fcntl.flock(self.fd, how | fcntl.LOCK_NB); return self
            except OSError: on_wait()
        fcntl.flock(self.fd, how); return self
    def release(self):
        self.keep = False
        if self.fd is not None: os.close(self.fd); self.fd = None
    def __del__(self):
        try: self.release()
        except Exception: pass
    def __enter__(self):
        if self.depth == 0: self.acquire()
        self.depth += 1; return self
    def __exit__(self, *exc):
        self.depth -= 1
        if self.depth == 0 and not self.keep: self.release()

_LOCKS = {}; _LOCKS_GUARD = threading.Lock()
def lock(path):
    """The Lock object of this process for a lock file (one per path, so nesting works)."""
    with _LOCKS_GUARD:
        if path not in _LOCKS: _LOCKS[path] = Lock(path)
        return _LOCKS[path]

@contextlib.contextmanager
def shared(paths):
    """Hold shared locks on other lock files while a block runs - for a build that reads files inside the copy of another unit (aux of the
    configuration): that copy is not rebuilt meanwhile. The handles are this block's own, so they wait for an exclusive holder even inside this process."""
    held = [Lock(p).acquire(shared=True) for p in sorted(set(paths))]
    try: yield
    finally:
        for L in held: L.release()

def target_lock(t):
    """Lock of the apply path of target t (apply / apply-patch write the sources, back up and rebuild in place: one at a time per target)."""
    return lock('%s/locks/apply-%s.lock' % (SP, t))

# ---------------------------------------------------------------- DB
SCHEMA = open(HERE + '/db/schema.sql', encoding='utf-8').read()
DB_TIMEOUT = 120                      # seconds a statement waits for the lock of another process before it fails
_DB = None; _DB_PID = None; _DB_FORKED = []
def db():
    """The connection of this process to the state DB. Commands may run in parallel on one DB: a write waits for the lock (busy
    timeout), write transactions start with BEGIN IMMEDIATE (the lock is taken where waiting is possible - a deferred transaction that
    has read first fails at once instead of waiting) and are kept short (compute first, then write and commit).
    A worker process made by fork opens its own connection: the one inherited from the parent is neither used nor closed."""
    global _DB, _DB_PID
    if _DB is None or _DB_PID != os.getpid():
        if _DB is not None: _DB_FORKED.append(_DB)
        os.makedirs(os.path.dirname(DB) or '.', exist_ok=True)
        _DB = sqlite3.connect(DB, timeout=DB_TIMEOUT, isolation_level='IMMEDIATE'); _DB_PID = os.getpid()
        _DB.executescript(SCHEMA)
        for tab, col in (('attempts', 'newmatch'), ('attempts', 'touched'), ('attempts', 'lint'),      # compatibility with old DBs: add missing columns
                         ('functions', 'prov'), ('functions', 'provnote')):
            try: _DB.execute('alter table %s add column %s text' % (tab, col)); _DB.commit()
            except sqlite3.OperationalError: pass
    return _DB

def now(): return time.strftime('%Y-%m-%d %H:%M:%S')

def build_env():
    """Environment of build / gen scripts: the caller's environment plus RECODER_PYTHON (the interpreter recoder runs with) and a PYTHONPATH
    that finds this package, so that a script can call `$RECODER_PYTHON -m recoder.tools.linepad ...` whether or not recoder is installed."""
    toolchain.containers.ensure()                         # (a `docker run` of a build script gets a name through the shim on PATH)
    env = dict(os.environ); env['RECODER_PYTHON'] = PY
    root = os.path.dirname(HERE); pp = [x for x in env.get('PYTHONPATH', '').split(os.pathsep) if x]
    if root not in pp: env['PYTHONPATH'] = os.pathsep.join([root] + pp)
    return env
