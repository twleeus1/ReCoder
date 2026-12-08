"""`recoder variants` - compile a list of hand-written source variants and tabulate what each does.

The pattern search (`recoder run`) makes its variants itself. This command takes the ones you wrote: a specification file lists
variants, each a few text replacements in the sources of a target; every variant is applied to a copy, only the CUs it concerns are
compiled (in parallel, results cached), and one table says per variant how far the watched functions are from the original
(grade, diff line count d, branch targets bt, line rows), which other functions changed their grade or size, and which variants are the
same code with the same line rows. Nothing is written to the sources; `--keep DIR` leaves each variant as a directory
`recoder apply-patch <target> DIR/<variant>` takes - the edited files, the compiled <CU>.o, the dump files its compiler options made
and what the compiler said (<CU>.log) - and the current sources compiled the same way in DIR/_base/.

Line rows: `rows N` of a function is the number of rows by which its line table differs from the original's as a multiset of
(file, line, discriminator, statement start or not) - each row as often as it is there, the offsets left out. It is the measure of
the row check of `recoder apply-patch` (line rows of the edited function(s), before -> after), so a variant that moves a
discriminator or turns a row into one that starts no statement shows here as it will there. `rows +N line +M` at the end of a line
is the same sum over every function of the compiled CUs against the baseline, and the functions with a matching code whose table
differs; `--rows` names the rows. Variants are `= <name>` of an earlier one only when the code and every row list are the same.

Debug scopes: where the original has debug information for functions, `scopes N` of a function is the number of entries by which its
scope tree differs from the original's (scopes.py: inlined call sites - callee, call line DW_AT_call_line, order, nesting -, lexical
blocks, declaration lines, extents). The line table shows none of it: a closing parenthesis moved to another line changes the call
line of an inlined call and no row. `scopes +N` at the end of a line is the sum over the compiled CUs against the baseline, `--rows`
names the entries, and a variant with the code and the rows of the baseline and another scope tree is `scopes-only`, not `no-change`.

Verdicts: match (a watched function newly matches) - better (the watched functions are closer: d + bt + pool smaller) - mixed (closer,
and the size of a watched function is further from the original's than before: `size gap A→B`) - suspect (closer, and the
sign-sensitive instructions of a watched function - signed / unsigned conditions, asr / lsr, sxt / uxt, the conversions and the
signed / unsigned run-time helpers; signs.py - are further from the original's than before: `sign A→B` with the counts. Fewer
differing lines because a `< 0` check is gone or two bodies became one is another program, not an improvement) - same - illusory -
worse - rows-only - scopes-only (the code and the rows of the baseline, another scope tree in the debug information) - no-change -
error (the compiler rejects it; a worker that died) - bad (an edit does not fit).
The (base) line names, per watched function, the sign-sensitive instructions the original has more / fewer of (`sign N`): a pair
that moved in opposite directions says that a declaration has the other signedness there.

Type variants (`--types FUNCTION[,FUNCTION]`, typesweep.py): instead of - or on top of - a specification the variants are made
from the sources: every declaration of an integer type in the functions (return type with its prototypes, parameters in C, locals,
for-declarations, casts) gets the other types of its width, one site at a time. `--kinds ret,param,local,cast` narrows the sites,
`--to width|sign|both|all` the alternatives, `--alias NAME=TYPE` names a typedef of the project, `--with NAME[,NAME]` makes
variants part of BASE and sweeps on top of them, `--emit FILE` writes the variants as a specification file to edit by hand.

Specification: a Python file (run as it is: build the list with loops and the helpers below) or a JSON file, with these names.
In a Python file they are read in upper case exactly as written here - any other name (`base`, `file`, `funcs`, a loop variable) is
yours to use; a JSON file may write them in lower case.
  FILE      default source file of the edits (a name of the target's src directory; `x.c` finds `x.c.src`)
  BASE      edits applied before those of every variant (optional). The table says so, and shows what BASE alone does as the line
            `(BASE)`; a variant that repeats the edits of BASE is an error (BASE is a name of the specification - call a helper
            list of your own something else)
  DUMP      compiler options added to every compile, the baseline too (optional; `--dump` on the command line): made for dump
            options (-fdump-tree-..., -fdump-rtl-..., -fopt-info) - with --keep the files they make are left next to each <CU>.o
  VARIANTS  {name: edits} or [(name, edits)] - also `V`. edits = a list of
              (old, new)                  in FILE
              (file, old, new)            in another file
              dict(file=, old=, new=, count=1 | N | 'all')
            or dict(edits=[...], extra='-fno-...') to add compiler options for that variant (their dump files are kept by --keep too)
  FUNCS     functions to watch (optional; default: the functions the edits touch)        CU        CUs to compile (optional)
  ENCODING  encoding the texts of the edits are written to the file in when it is not UTF-8 (e.g. 'cp949')
An `old` text has to occur exactly once (or `count` times): a variant whose edit does not fit is reported as `bad` and not built.
A variant name is made of letters, digits and _.+=,@- (it names a directory of --keep); `_base` and `_BASE` are taken.
An upper-case name that is nearly one of the above (FUNC, VARIANT, FILES, DUMPS) is not read - the loader says so.
Files are read and written byte for byte: bytes that are no valid text and the line ends (CRLF) of a file stay as they are, and an
edit written with `\\n` fits a CRLF file.

Helpers for specification files (`from recoder.variants import grid, insert_each`):
  grid(old, new, **choices)                 one variant per combination: `new` is a template with {name} places, each choice a list or
                                            {label: text} -> {'<label>.<label>': [(old, new filled in)]}
  insert_each(anchors, lines, after=True)   one variant per (anchor, line): the line is put behind (or in front of) the anchor text
                                            -> {'<anchor label><line label>': [(anchor, anchor + line)]}
  types(target, functions, kinds=, to=)     the type variants of `--types` as {name: edits}, to join with your own"""
import os, re, sys, json, shutil, locale, itertools, runpy, difflib
from . import core, search, guards, signs

_ENC = locale.getpreferredencoding(False) or 'utf-8'      # the encoding recoder reads and writes sources in (open() without one)

class SpecError(Exception): pass

# ---------------------------------------------------------------- helpers for specification files
def _labelled(c):
    if isinstance(c, dict): return [(str(k), v) for k, v in c.items()]
    return [(str(i + 1), v) for i, v in enumerate(c)]

def grid(old, new, **choices):
    """One variant per combination of the choices: {label.label...: [(old, new.format(name=text, ...))]}."""
    names = list(choices); out = {}
    for combo in itertools.product(*[_labelled(choices[n]) for n in names]):
        out['.'.join(l for l, _ in combo)] = [(old, new.format(**{n: v for n, (_, v) in zip(names, combo)}))]
    return out

def insert_each(anchors, lines, after=True, file=None):
    """One variant per (anchor, line): {anchor label + line label: [(anchor, anchor + line)]} (after=False: line + anchor)."""
    out = {}
    for (la, a), (ll, l) in itertools.product(_labelled(anchors), _labelled(lines)):
        e = (a, a + l) if after else (a, l + a)
        out[la + ll] = [e if file is None else (file,) + e]
    return out

def types(target, funcs, **kw):
    """The type variants of `recoder variants --types` for specification files -> {name: edits} (typesweep.sweep: kinds, to, alias)."""
    from . import typesweep
    try: return typesweep.variants(target, funcs, **kw)
    except typesweep.SweepError as e: raise SpecError(str(e))

# ---------------------------------------------------------------- reading the specification
NAMES = ('FILE', 'BASE', 'VARIANTS', 'V', 'FUNCS', 'CU', 'CUS', 'ENCODING', 'DUMP')
RESERVED = ('_base', '_BASE')        # directories of --keep: the current sources, and BASE alone

def empty_spec():
    return dict(file=None, base=[], variants=[], funcs=[], cus=[], encoding=None, dump='', notes=[], meta={})

def load_spec(path, need_variants=True):
    """-> dict(file, base[edits], variants[(name, edits, extra)], funcs[], cus[], encoding, dump, notes[], meta{}). Edits are not
    checked against the sources here. need_variants = False: a specification without VARIANTS is one without variants (`--types`
    brings them). notes: what the loader has to say - an upper-case name that is nearly a name of the specification."""
    if path.endswith('.json'):
        with open(path, encoding='utf-8') as f: g = json.load(f)
        if not isinstance(g, dict): raise SpecError('%s: a JSON object with VARIANTS is expected' % path)
    else:
        try: g = runpy.run_path(path, run_name='recoder_variants_spec')
        except SpecError: raise
        except Exception as e: raise SpecError('%s: %s: %s' % (path, type(e).__name__, e))
    low = path.endswith('.json')                      # (a Python file is full of names of its own: only the exact upper-case names are the specification)
    get = lambda *ks: next((g[k] for k in ks + (tuple(k.lower() for k in ks) if low else ()) if k in g and g[k] is not None), None)
    V = get('VARIANTS', 'V'); notes = []
    if not low:                                       # a name that is nearly one of the specification's and is not read
        for k, v in g.items():
            if k in NAMES or not k.isupper() or k.startswith('_') or callable(v) or isinstance(v, type(os)): continue
            near = difflib.get_close_matches(k, [n for n in NAMES if len(n) > 1], 1, 0.8)
            if near: notes.append('the specification sets %s, which is not read - is %s meant? (the names are %s)' % (k, near[0], ' '.join(NAMES)))
    if V is None and not need_variants: V = {}
    if V is None: raise SpecError('%s: no VARIANTS (a dict {name: edits} or a list of (name, edits))%s' % (path, ' - the names of a specification are read in upper case: `variants` is there in lower case' if g.get('variants') is not None else ''))
    if not isinstance(V, (dict, list, tuple)): raise SpecError('%s: VARIANTS is a dict {name: edits} or a list of (name, edits), not %s' % (path, type(V).__name__))
    items = list(V.items()) if isinstance(V, dict) else [tuple(x) for x in V]
    file = get('FILE'); out = []; seen = set()
    for k in ('FILE', 'ENCODING', 'DUMP'):
        if get(k) is not None and not isinstance(get(k), str): raise SpecError('%s: %s is a text, not %s' % (path, k, type(get(k)).__name__))
    if get('BASE') is not None and not isinstance(get('BASE'), (list, tuple)): raise SpecError('%s: BASE is a list of edits, not %s' % (path, type(get('BASE')).__name__))
    for it in items:
        if len(it) != 2: raise SpecError('%s: a variant is (name, edits): %r' % (path, it))
        name, ed = str(it[0]), it[1]; extra = ''
        if name in RESERVED: raise SpecError('%s: variant name %r is taken (the directory of --keep that holds %s) - give it another name' % (path, name, 'the current sources' if name == BASE_DIR else 'BASE alone'))
        if not re.match(r'^[A-Za-z0-9_][A-Za-z0-9_.+=,@-]*$', name): raise SpecError('%s: variant name %r - a name is made of letters, digits and _.+=,@- and begins with a letter, a digit or _ (it names a directory): %s' % (
            path, name, 'the character %r is none of them' % next((ch for ch in name if not re.match(r'[A-Za-z0-9_.+=,@-]', ch)), name[:1]) if name else 'it is empty'))
        if name in seen: raise SpecError('%s: variant %r is there twice' % (path, name))
        seen.add(name)
        if isinstance(ed, dict) and 'edits' in ed: extra = str(ed.get('extra') or ''); ed = ed['edits']
        out.append((name, [_edit(e, file, '%s: variant %s' % (path, name)) for e in ed], extra))
    L = lambda v: [v] if isinstance(v, str) else list(v or [])
    base = [_edit(e, file, '%s: BASE' % path) for e in (get('BASE') or [])]
    rep = [n for n, ed, _ in out if base and ed[:len(base)] == base]
    if rep: raise SpecError('%s: variant %s repeats the edits of BASE (%d variant(s) do). BASE is applied before every variant by itself - leave its edits out of the variants, or, when BASE is a list of your own, give it another name (`base`)' % (path, rep[0], len(rep)))
    return dict(file=file, base=base, variants=out, funcs=L(get('FUNCS')),
                cus=L(get('CU', 'CUS')), encoding=get('ENCODING'), dump=(get('DUMP') or '').strip(), notes=notes, meta={})

def _edit(e, file, where):
    if isinstance(e, dict):
        d = dict(file=e.get('file') or file, old=e.get('old'), new=e.get('new'), count=e.get('count', 1))
        if e.get('raw'): d['raw'] = True              # the texts are those of the file as recoder reads it: no encoding, no line-end translation (the edits of --types)
    elif isinstance(e, (list, tuple)) and len(e) == 2: d = dict(file=file, old=e[0], new=e[1], count=1)
    elif isinstance(e, (list, tuple)) and len(e) == 3: d = dict(file=e[0], old=e[1], new=e[2], count=1)
    else: raise SpecError('%s: an edit is (old, new), (file, old, new) or dict(file, old, new, count): %r' % (where, e))
    if not isinstance(d['old'], str) or not isinstance(d['new'], str) or not d['old']: raise SpecError('%s: old and new are texts, old not empty: %r' % (where, e))
    if not d['file']: raise SpecError('%s: no file for the edit %r (give FILE, or (file, old, new))' % (where, d['old'][:40]))
    if not (d['count'] == 'all' or (isinstance(d['count'], int) and d['count'] >= 1)): raise SpecError("%s: count is a number or 'all': %r" % (where, d['count']))
    return d

def with_types(t, spec, funcs=(), kinds=None, to='both', alias=None, take=()):
    """`--types` / `--with`: add the type variants of the functions `funcs` (typesweep.sweep) to a specification, and make the
    variants named in `take` part of its BASE. The type variants are made from the sources with BASE applied, and made again after
    each variant taken into BASE (the lines around it have changed); a variant of the specification itself keeps its name over one
    of the sweep. -> the result of the last sweep (None without funcs); spec['meta'] = {name: what the variant changes}."""
    from . import typesweep
    enc = spec.get('encoding'); F0 = read_sources(t); hand = list(spec['variants']); have = {n for n, _, _ in hand}; taken = []
    def gen():
        if not funcs: return None
        B0, err = apply_edits(F0, spec['base'], enc)
        if err: raise SpecError('BASE: ' + err)
        try: return typesweep.sweep(t, list(funcs), F=B0, kinds=kinds or typesweep.KINDS, to=to, alias=alias)
        except typesweep.SweepError as e: raise SpecError(str(e))
    sw = gen()
    for n in take:
        cur = {v[0]: v[1] for v in hand}; cur.update({v[0]: v[1] for v in (sw['variants'] if sw else ()) if v[0] not in have})
        if n not in cur: raise SpecError('--with: no variant %s%s' % (n, ' (after %s was taken into BASE the variants of its declaration have other names)' % ', '.join(taken) if taken else ''))
        spec['base'] = list(spec['base']) + list(cur[n]); taken.append(n); hand = [v for v in hand if v[0] != n]
        sw = gen()
    spec['variants'] = hand + [(n, e, '') for n, e, m in (sw['variants'] if sw else ()) if n not in have]
    if sw:
        spec['meta'] = {n: m for n, e, m in sw['variants'] if n not in have}; spec['notes'] = list(spec.get('notes') or []) + sw['notes']
        spec['notes'].append('type variants (%s): %s' % (sw['model'], '; '.join('%s %s:%d-%d %d site(s), %d variant(s)' % (v['name'], v['file'], v['first'], v['last'], v['sites'], v['variants']) for v in sw['funcs'].values())))
    return sw

# ---------------------------------------------------------------- applying edits (byte for byte)
def read_sources(t, srcdir=None):
    """{file: text} of the target's sources, byte for byte: bytes that are no text in the encoding recoder reads sources in come back as
    they were when the text is written (surrogateescape), and line ends are not translated."""
    d = srcdir or core.srcroot(t)
    return {f: read_text(d + '/' + f) for f, _ in core.src_files(t, srcdir)}

def read_text(path):
    with open(path, encoding=_ENC, errors='surrogateescape', newline='') as h: return h.read()

def write_text(path, s):
    with open(path, 'w', encoding=_ENC, errors='surrogateescape', newline='') as h: h.write(s)

def _in_file(s, text, enc):
    """A text of an edit as it stands in a file: written in the file's encoding when that is given (the bytes, read back the way the
    file was read), and with the file's line ends."""
    if enc and enc.lower().replace('-', '') != _ENC.lower().replace('-', ''):
        try: s = s.encode(enc).decode(_ENC, 'surrogateescape')
        except UnicodeError as e: raise SpecError('cannot write %r in ENCODING %s: %s' % (s[:30], enc, e))
    if '\r\n' in text and '\r' not in s: s = s.replace('\n', '\r\n')
    return s

def file_name(F, name):
    """A file of the edits by its name in the src directory, its generated name (x.c for x.c.src) or a unique base name."""
    if name in F: return name
    if name + '.src' in F: return name + '.src'
    c = [f for f in F if os.path.basename(f) in (os.path.basename(name), os.path.basename(name) + '.src')]
    return c[0] if len(c) == 1 else None

def apply_edits(F, edits, enc=None):
    """F = {file: text} -> (new dict, None) or (None, why the edits do not fit). An old text has to occur as often as the edit says."""
    G = dict(F)
    for k, e in enumerate(edits, 1):
        f = file_name(G, e['file'])
        if f is None: return None, 'edit %d: no source file %s' % (k, e['file'])
        old, new = (e['old'], e['new']) if e.get('raw') else (_in_file(e['old'], G[f], enc), _in_file(e['new'], G[f], enc)); n = G[f].count(old)
        if n == 0: return None, 'edit %d: the old text is not in %s: %r' % (k, f, e['old'][:60])
        if e['count'] != 'all' and n != e['count']: return None, 'edit %d: the old text occurs %d time(s) in %s, expected %s: %r' % (k, n, f, e['count'], e['old'][:60])
        G[f] = G[f].replace(old, new)
    return G, None

# ---------------------------------------------------------------- which CUs, which functions
def _includers(t, F, f):
    """CUs whose source includes file f (through other source files too), by the include lines of the texts."""
    gen = {x: os.path.basename(core.gen_name(t, x)) for x in F}; want = {f}; found = set(); grew = True
    while grew:
        grew = False; names = {gen[x] for x in want}
        for x, s in F.items():
            if x in want: continue
            if any(re.search(r'#\s*include\s*["<](?:[^">]*/)?%s[">]' % re.escape(n), s) for n in names): want.add(x); grew = True
    for x in want:
        cu = core.cu_of_src(t, x)
        if cu: found.add(cu)
    return found

def cus_for(t, F0, mods, given=()):
    if given:
        bad = [c for c in given if c not in core.TARGETS[t]['cus']]
        if bad: raise SpecError('no CU %s in target %s (CUs: %s)' % (', '.join(bad), t, ' '.join(core.TARGETS[t]['cus'])))
        return list(given)
    cus = set()
    for f in mods:
        c = core.cu_of_src(t, f)
        if c: cus.add(c)
        else:
            inc = _includers(t, F0, f)
            if not inc: raise SpecError('%s is no CU source and no CU source includes it by name: say which CUs to compile (--cu, or CU in the specification)' % f)
            cus |= inc
    return [c for c in core.TARGETS[t]['cus'] if c in cus]

# ---------------------------------------------------------------- the run
RANK = dict(match=0, better=1, mixed=2, suspect=3, same=4, illusory=5, worse=6)
RANK.update({'rows-only': 7, 'scopes-only': 7, 'no-change': 8, 'error': 9, 'bad': 10})

BASE_DIR = '_base'      # the directory of --keep that holds the current sources compiled (no variant can have the name)
BASE_ROW = '_BASE'      # ... and the one that holds BASE alone; the line of the table is `(BASE)`

def _cell(r, fn):
    """What a compile result says about one function -> dict(state, osize, rsize, dist, d, bt, pool, rows, lines, lost[], surplus[],
    nrows, rows_missing[], rows_surplus[]).
    rows = the rows by which the line table of the function differs from the original's as a multiset of (line, discriminator,
    statement start or not) - the measure of the apply path (core.bag_dist); rows_missing / rows_surplus name them (the original has
    more of / fewer of each). lines = the source lines that have code on one side only, the coarser set measure (lost / surplus name
    them) - what a target whose results carry no row lists falls back to for `rows`."""
    fs = r.get('funcs') or {}
    if fn not in fs: return None
    o, x, st = fs[fn]; fd = (r.get('fdiff') or {}).get(fn); rw = (r.get('rows') or {}).get(fn); ok = core.is_ok(st)
    sg = (r.get('rowsig') or {}).get(fn); bg = (r.get('rowbag') or {}).get(fn); ln = (rw[0] + rw[1]) if rw else 0
    c = dict(state=st, osize=o, rsize=x, dist=0 if ok else (fd[2] if fd else None), d=0 if ok else (fd[3] if fd and len(fd) > 3 else None),
             bt=0 if ok else (fd[4] if fd and len(fd) > 4 else None), pool=0 if ok else (fd[5] if fd and len(fd) > 5 else None), rows=sg[1] if sg else ln, lines=ln)
    if rw and len(rw) > 3: c['lost'] = rw[2]; c['surplus'] = rw[3]
    if sg: c['nrows'] = sg[0]; c['_dig'] = sg[2]
    if bg: c['rows_missing'] = bg['missing']; c['rows_surplus'] = bg['surplus']; c['_bag'] = bg['bag']
    if r.get('scopes') is not None:                 # the scope tree of the debug information (core.scope_state): entries that differ from the original's
        sc = r['scopes'].get(fn); c['scopes'] = sum(sc[:4]) if sc else 0; c['_scope'] = sc
        if sc: c['scope_kinds'] = dict(calls=sc[0], blocks=sc[1], extents=sc[2], decls=sc[3], kinds=sc[4]); c['scope_detail'] = (r.get('scoped') or {}).get(fn) or []
    ss = (r.get('signs') or {}).get(fn)             # [multiset of the original, of the rebuild] of the sign-sensitive instructions (signs.py)
    if ss and ss[0] is not None and ss[1] is not None:
        c['sign'] = 0 if ok else signs.dist(ss[0], ss[1]); c['signs'] = {} if ok else signs.delta(ss[0], ss[1]); c['_sg'] = ss
    return c

def verdict(code_same, rows_moved, dcu, newmatch, ddist, sign_away=False, size_away=False, scopes_moved=False):
    """The verdict of a variant that compiles. code_same: every loaded byte is that of the baseline (rows_moved: a line row is not;
    scopes_moved: the rows are and a scope tree of the debug information is not - the call line of an inlined call, a lexical block);
    dcu: matches of the CUs against the baseline; newmatch: a watched function newly matches; ddist: the distance (d + bt + pool) of
    the watched functions against the baseline; sign_away / size_away: a watched function that still differs has its
    sign-sensitive instructions / its size further from the original's than in the baseline."""
    if code_same: return 'rows-only' if rows_moved else ('scopes-only' if scopes_moved else 'no-change')
    if dcu < 0: return 'worse'
    if newmatch: return 'match'
    if dcu > 0 and ddist >= 0: return 'illusory'            # more matches in the CU, none of them a watched function and those no closer: the functions behind the edit fell into place (alignment)
    if ddist < 0: return 'suspect' if sign_away else ('mixed' if size_away else 'better')      # closer in differing lines - and further in what the lines do, or in size?
    return 'worse' if ddist > 0 else 'same'

def _gap(c):
    """How far the size of a function is from the original's."""
    return abs((c.get('rsize') or 0) - (c.get('osize') or 0)) if c else 0

def _rowdist(r):
    """Rows by which the line tables of a compiled CU differ from the original, over all its functions: the multiset measure where the
    result carries the row lists, else the set of lines (search.row_dist)."""
    sg = r.get('rowsig')
    return sum(v[1] for v in sg.values()) if sg is not None else search.row_dist(r)

def _rowchg(b, r, link):
    """The functions of a CU (symbols of the candidate r) whose row list is another one than in the baseline b - a row, a
    discriminator, a statement flag, the order or an offset. None when the results carry no row lists."""
    sb, sr = b.get('rowsig'), r.get('rowsig')
    if sb is None or sr is None: return None
    return sorted(link[f] for f, v in sb.items() if link.get(f) in sr and sr[link[f]][2] != v[2])

def _scopechg(b, r, link):
    """The functions of a CU (symbols of the candidate r) whose scope tree is another one than in the baseline b: another count of
    entries that differ from the original, or the same count in another tree. None when the results carry no trees."""
    sb, sr = b.get('scopes'), r.get('scopes')
    if sb is None or sr is None: return None
    back = {v: k for k, v in link.items()}
    return sorted(f for f in set(sr) | {link[x] for x in sb if x in link} if sb.get(back.get(f, f)) != sr.get(f))

def run(t, spec, funcs=(), cus=(), J=8, keep=None, only=None, full='none', out=print, dump=None, taken=()):
    """-> dict(target, cus, watched, base{...}, variants[{name, judge, ...}], counts{judge: n}, jobs, kept, dump, notes[],
    with_base = the line of BASE alone (a variant record, name '(BASE)') when the specification has a BASE)
    only = the variants to run; taken = the variants `--with` made part of BASE (with_types): they are no variants of the
    specification any more, so one that only names as well is answered by the line (BASE) - with nothing else in only, that line
    alone is the result."""
    F0 = read_sources(t); enc = spec.get('encoding'); nm = guards.src_namer(t); dump = (dump if dump is not None else spec.get('dump') or '').strip()
    B0, err = apply_edits(F0, spec['base'], enc)
    if err: raise SpecError('BASE: ' + err)
    rows = []; edited = set(); allmods = {}; meta = spec.get('meta') or {}; notes = list(spec.get('notes') or []); brow = None
    if spec['base']:                                  # BASE alone, as a line of its own: what every variant starts from
        mods = search.diff_files(F0, B0); ed, scope = guards.edited_funcs(F0, B0, linkage=True); edited |= ed
        if mods:
            brow = dict(name='(BASE)', judge=None, mods=mods, extra='', files=sorted(mods), edited=sorted(ed), file_scope=bool(scope), dir=BASE_ROW)
            for f in mods: allmods[f] = 1
    for name, edits, extra in spec['variants']:
        if only and name not in only: continue
        G, err = apply_edits(B0, edits, enc)
        if err: rows.append(dict(name=name, judge='bad', why=err)); continue
        mods = search.diff_files(F0, G)
        ed, scope = guards.edited_funcs(F0, G, linkage=True); edited |= ed
        rows.append(dict(name=name, judge=None, mods=mods, extra=extra, files=sorted(mods), edited=sorted(ed), file_scope=bool(scope)))
        if name in meta: rows[-1]['types'] = meta[name]
        for f in mods: allmods[f] = 1
    if only:
        missing = [n for n in only if n not in {r['name'] for r in rows} and n not in taken]
        if missing:
            have = [v[0] for v in spec['variants']]; near = [m for n in missing for m in difflib.get_close_matches(n, have, 3, 0.6)]
            raise SpecError('no variant %s in the specification (--only names variants as --list shows them%s; it has %d: %s%s)' % (
                ', '.join(missing), ' - close: ' + ', '.join(dict.fromkeys(near)) if near else '', len(have), ', '.join(have[:8]), ' ...' if len(have) > 8 else ''))
        inbase = [n for n in only if n in taken]
        if inbase:                                    # (`--with X --only X`: X is in BASE - its result is the line (BASE), not a variant on top of itself)
            notes.append('--only %s: part of BASE by --with - what %s is the line (BASE)%s%s' % (', '.join(inbase), 'it does' if len(inbase) == 1 and len(taken) == 1 else 'BASE (%s) does together' % ', '.join(taken),
                         '' if brow is not None else ' (none here: BASE changes no source text)', '' if rows else '; no other variant was asked for - name more in --only, or leave --only out to try every other variant on top'))
    live = ([brow] if brow else []) + [r for r in rows if r['judge'] is None]
    CUS = cus_for(t, F0, allmods, tuple(cus) or tuple(spec.get('cus') or ())) if (live or cus or spec.get('cus')) else []
    base = core.base_dir(t)
    # the functions to watch: the ones asked for, else the ones the edits touch - as the symbols of the baseline compile of each CU
    want = [core.base_name(x) for x in (list(funcs) or list(spec.get('funcs') or []))]
    b0 = dict(zip(CUS, [r for _, r in search.pool([(t, cu, {}, (), '', base, 'code') for cu in CUS], J)]))
    for cu, r in b0.items():
        if 'error' in r: raise SpecError('the baseline of CU %s does not compile: %s' % (cu, r['error']))
    watch = {}
    for cu in CUS:
        syms = sorted(b0[cu]['funcs'])
        if want: watch[cu] = tuple(s for s in syms if s in want or core.base_name(s) in want or nm(s) in want)
        else: watch[cu] = tuple(s for s in syms if nm(s) in edited or core.base_name(s) in edited)
    if want:
        got = {core.base_name(s) for c in watch.values() for s in c} | {nm(s) for c in watch.values() for s in c} | {s for c in watch.values() for s in c}
        missing = [w for w in want if w not in got]
        if missing: raise SpecError('no function %s in the CU(s) %s of the baseline' % (', '.join(missing), ' '.join(CUS)))
    if keep: os.makedirs(keep, exist_ok=True)
    def kept(name, cu):
        if not keep: return ()
        os.makedirs('%s/%s' % (keep, name), exist_ok=True); return ('%s/%s/%s.o' % (keep, name, cu),)
    jobs = [(t, cu, {}, watch[cu], dump, base, 'code') + kept(BASE_DIR, cu) for cu in CUS]; idx = []       # the baseline: the current sources (with the dump options, which every compile gets)
    for r in live:
        for cu in CUS: jobs.append((t, cu, r['mods'], watch[cu], (dump + ' ' + r['extra']).strip(), base, 'code') + kept(r.get('dir') or r['name'], cu)); idx.append((r, cu))
    res = search.pool(jobs, J); B = dict(zip(CUS, [x[1] for x in res[:len(CUS)]]))
    for cu, r in B.items():
        if 'error' in r: raise SpecError('the baseline of CU %s does not compile: %s' % (cu, r['error']))
    for (r, cu), (h, x) in zip(idx, res[len(CUS):]): r.setdefault('res', {})[cu] = x
    basecell = {s: _cell(B[cu], s) for cu in CUS for s in watch[cu]}
    basebag = {s: (c or {}).pop('_bag', None) for s, c in basecell.items()}; basedig = {s: (c or {}).pop('_dig', None) for s, c in basecell.items()}
    basesg = {s: (c or {}).pop('_sg', None) for s, c in basecell.items()}
    for c in basecell.values(): (c or {}).pop('_scope', None)
    for s, c in basecell.items():                           # what the difference to the original's sign-sensitive instructions suggests
        h = signs.hint(*basesg[s]) if (c and basesg[s] and c.get('sign')) else ''
        if h: c['sign_hint'] = h
    baserow = dict(cu={cu: [B[cu]['match'], B[cu]['total']] for cu in CUS}, funcs=basecell, line=sum(B[cu].get('line', 0) for cu in CUS), rowdist=sum(_rowdist(B[cu]) for cu in CUS))
    if all(B[cu].get('scopes') is not None for cu in CUS) and CUS: baserow['scopedist'] = sum(search.scope_dist(B[cu]) for cu in CUS)      # (entries of the scope trees that differ from the original, over the CUs)
    on = sorted({n for cu in CUS for n in B[cu].get('optnote', ())})
    if on: baserow['optnote'] = on
    seen = {}                                               # digest of the code of all CUs -> first variant with it
    for r in live:
        R = r.pop('res'); errs = ['%s: %s' % (cu, R[cu]['error']) for cu in CUS if 'error' in R[cu]]
        if keep:                                            # the variant as a directory apply-patch takes: the edited files under their names
            for f, s in r['mods'].items(): write_text('%s/%s/%s' % (keep, r.get('dir') or r['name'], os.path.basename(f)), s)
        mods = r.pop('mods')
        if errs: r.update(judge='error', why='; '.join(errs)[:400]); continue
        on = sorted({n for cu in CUS for n in R[cu].get('optnote', ())} - set(baserow.get('optnote', ())))      # (what the baseline was told too is said once, at the baseline)
        if on: r['optnote'] = on
        r['cu'] = {cu: [R[cu]['match'], R[cu]['total']] for cu in CUS}; r['dcu'] = sum(R[cu]['match'] - B[cu]['match'] for cu in CUS)
        r['line'] = sum(R[cu].get('line', 0) for cu in CUS); r['rowdist'] = sum(_rowdist(R[cu]) for cu in CUS)
        cells = {}; other = []; code_same = True; moved = 0; rowchg = []; scopechg = []
        for cu in CUS:
            link = search.relink(B[cu]['funcs'], R[cu]['funcs']); cb, cr = (B[cu].get('code') or {}), (R[cu].get('code') or {})
            if cb.get('all') != cr.get('all'): code_same = False
            ch = _rowchg(B[cu], R[cu], link)
            if ch is None: rowchg = None
            elif rowchg is not None: rowchg += ch
            sch = _scopechg(B[cu], R[cu], link)
            if sch is None: scopechg = None
            elif scopechg is not None: scopechg += sch
            for s in watch[cu]:
                k = link.get(s); c = cells[s] = _cell(R[cu], k) if k else None
                if c is None: continue
                if k != s: c['symbol'] = k
                bag = c.pop('_bag', None); dig = c.pop('_dig', None); sg = c.pop('_sg', None); c.pop('_scope', None)
                if sg and basesg.get(s):                    # against the baseline: the sign-sensitive instructions whose count the variant changes -> [baseline, variant, original]
                    dl = signs.delta(basesg[s][1], sg[1])
                    if dl: c['sign_delta'] = {key: v + [sg[0].get(key, 0)] for key, v in dl.items()}
                if dig is not None and basedig.get(s) is not None: c['rows_changed'] = dig != basedig[s]
                if bag is not None and basebag.get(s) is not None:             # against the baseline: the rows the function had and has no more / has now and had not
                    c['rows_lost'] = core.bag_less(basebag[s], bag); c['rows_new'] = core.bag_less(bag, basebag[s])
            for s, v in sorted(B[cu]['funcs'].items()):
                if s in watch[cu]: continue
                k = link.get(s)
                if k is None: other.append(dict(func=s, cu=cu, before=v[2], after=None)); continue
                w = R[cu]['funcs'][k]
                if v[2] != w[2] or v[1] != w[1]: other.append(dict(func=s, cu=cu, before=v[2], after=w[2], rsize=[v[1], w[1]]))      # another grade or another size: its code changed
                elif (cb.get('funcs') or {}).get(s) != (cr.get('funcs') or {}).get(k): moved += 1               # other bytes, the same grade and size: mostly a function that only moved (padding, a branch to a neighbour)
            other += [dict(func=k, cu=cu, before=None, after=R[cu]['funcs'][k][2]) for k in sorted(set(R[cu]['funcs']) - set(link.values()))]
        r['funcs'] = cells; r['other'] = other; r['moved'] = moved; r['rowchg'] = rowchg; r['scopechg'] = scopechg
        if 'scopedist' in baserow and all(R[cu].get('scopes') is not None for cu in CUS): r['scopedist'] = sum(search.scope_dist(R[cu]) for cu in CUS); r['dscopes'] = r['scopedist'] - baserow['scopedist']
        # the same variant = the same code and, function by function, the same row list (lines, discriminators, statement flags, offsets); without row lists the lines that have code
        dig = '|'.join(str((R[cu].get('code') or {}).get('all')) for cu in CUS) + '|' + '|'.join('%s:%s' % (cu, sorted((f, v[2]) for f, v in R[cu]['rowsig'].items()) if R[cu].get('rowsig') is not None
                                                                                                   else sorted((R[cu].get('rows') or {}).items())) for cu in CUS) + '|%d' % r['line']
        dig += '|' + '|'.join(repr(sorted((R[cu].get('scopes') or {}).items())) for cu in CUS)             # (... and the same scope trees)
        if dig in seen: r['same_as'] = seen[dig]
        else: seen[dig] = r['name']
        dist = lambda C: sum((c or {}).get('dist') or 0 for c in C.values()) + sum(10 ** 6 for c in C.values() if c is None or c.get('dist') is None)
        newm = [s for s in cells if cells[s] and core.is_ok(cells[s]['state']) and not (basecell[s] and core.is_ok(basecell[s]['state']))]
        r['newmatch'] = newm + [x['func'] for x in other if x['after'] and core.is_ok(x['after']) and not (x['before'] and core.is_ok(x['before']))]
        r['lostmatch'] = [s for s in cells if basecell[s] and core.is_ok(basecell[s]['state']) and not (cells[s] and core.is_ok(cells[s]['state']))] + \
                         [x['func'] for x in other if x['before'] and core.is_ok(x['before']) and not (x['after'] and core.is_ok(x['after']))]
        r['ddist'] = dist(cells) - dist(basecell); r['drows'] = r['rowdist'] - baserow['rowdist']; r['dline'] = r['line'] - baserow['line']
        diffs = [s for s in cells if cells[s] and basecell[s] and not core.is_ok(cells[s]['state'])]
        # a watched function that still differs and whose sign-sensitive instructions / whose size moved away from the original's
        r['sign_away'] = [s for s in diffs if cells[s].get('sign') is not None and basecell[s].get('sign') is not None and cells[s]['sign'] > basecell[s]['sign']]
        r['size_away'] = [s for s in diffs if _gap(cells[s]) > _gap(basecell[s])]
        rows_moved = bool(r['drows'] or r['dline'] or rowchg or any((cells[s] or {}).get('rows') != (basecell[s] or {}).get('rows') for s in cells))
        r['judge'] = verdict(code_same, rows_moved, r['dcu'], bool(newm), r['ddist'], bool(r['sign_away']), bool(r['size_away']), bool(scopechg))
        if full == 'all' or (full == 'best' and r['judge'] in ('match', 'better')):
            v = search.verify_copy(t, mods)
            r['full'] = dict(error=v['error'][:300]) if 'error' in v else {k: v.get(k) for k in ('match', 'line', 'numgap', 'size', 'identical')}
    counts = {}
    for r in rows: counts[r['judge']] = counts.get(r['judge'], 0) + 1
    if full != 'none' and any('full' in r for r in rows):
        v = search.verify_copy(t); baserow['full'] = dict(error=v['error'][:300]) if 'error' in v else {k: v.get(k) for k in ('match', 'line', 'numgap', 'size', 'identical')}
    if spec['base']:
        fl = sorted({file_name(F0, e['file']) or e['file'] for e in spec['base']})
        notes.insert(0, 'BASE: %d edit(s) in %s are applied before every variant - the line (base) is the current sources without them, the line (BASE) those edits alone' % (len(spec['base']), ', '.join(fl)))
    tv = [r for r in rows if r.get('types')]              # type variants: what the same-signedness swaps (int <-> long) did
    wd = [r for r in tv if not r['types']['flip'] and r['judge'] not in ('bad', 'error')]
    if len(wd) >= 6 and all(r['judge'] == 'no-change' for r in wd):
        notes.append('type variants: none of the %d swaps within one signedness (int <-> long) changes the code here - a compiler before GCC 4.9 treats the two as one type throughout; `--to sign` leaves them out' % len(wd))
    out = dict(target=t, cus=CUS, watched=[s for cu in CUS for s in watch[cu]], base=baserow, variants=rows, counts=counts, jobs=len(jobs), kept=keep,
               kept_base='%s/%s' % (keep, BASE_DIR) if keep and CUS else None, dump=dump, notes=notes)
    if brow is not None: out['with_base'] = brow
    return out

# ---------------------------------------------------------------- the table
def _fmt_cell(c, b=None):
    if c is None: return '(gone)'
    if core.is_ok(c['state']): s = c['state']
    else:
        s = '%s d%s bt%s' % (c['state'], '?' if c['d'] is None else c['d'], '?' if c['bt'] is None else c['bt']) + (' pool%d' % c['pool'] if c.get('pool') else '')
        s += ' %s/%s' % (c['osize'], c['rsize'])
    if c['rows']: s += ' rows %d' % c['rows']
    if c.get('scopes'): s += ' scopes %d' % c['scopes']
    if b is None and c.get('sign'): s += ' sign %d' % c['sign']
    if b is not None and not core.is_ok(c['state']) and c.get('dist') is not None and b.get('dist') is not None and c['dist'] != b['dist']: s += ' (%+d)' % (c['dist'] - b['dist'])
    if b is not None and not core.is_ok(c['state']):
        if _gap(c) > _gap(b): s += ' size gap %d→%d' % (_gap(b), _gap(c))          # (said when the size moves away from the original's: what makes a closer variant `mixed`)
        if c.get('sign') is not None and b.get('sign') is not None and (c['sign'] != b['sign'] or c.get('sign_delta')):
            dl = c.get('sign_delta') or {}
            s += ' sign %d→%d' % (b['sign'], c['sign']) + (' [%s]' % ', '.join('%s %d→%d (original %d)' % (k, v[0], v[1], v[2]) for k, v in list(dl.items())[:4]) + (' +%d' % (len(dl) - 4) if len(dl) > 4 else '') if dl else '')
    return s

def _sign_lines(short, s, c):
    """Below the (base) line: the sign-sensitive instructions of a watched function that the original has more / fewer of."""
    if not c or not c.get('sign') or not c.get('signs'): return []
    d = c['signs']; x = '      %s sign %d: %s (original/rebuild)' % (short(s), c['sign'], ', '.join('%s %d/%d' % (k, v[0], v[1]) for k, v in list(d.items())[:8]) + (' +%d' % (len(d) - 8) if len(d) > 8 else ''))
    return [x] + (['        -> ' + c['sign_hint']] if c.get('sign_hint') else [])

def _fmt_types(m):
    return '%s:%d %s %s: %s → %s%s' % (m['file'], m['line'], m['kind'], m['what'], m['old'], m['new'], ' (signedness)' if m['flip'] else '')

def _scope_lines(short, s, c, b=None, n=6):
    """--rows: the scope tree of one watched function against the original (inlined call sites, lexical blocks, declaration lines,
    extents) - the lines that name what differs; for a variant only when its tree is another one than the baseline's (cell b)."""
    if c is None or not c.get('scopes') or (b is not None and b.get('scope_detail') == c.get('scope_detail')): return []
    from . import scopes
    d = c.get('scope_detail') or []; sc = c['scope_kinds']
    return ['      %s %s' % (short(s), scopes.brief([sc['calls'], sc['blocks'], sc['extents'], sc['decls'], sc['kinds']]))] + ['          ' + x for x in d[:n]] + (['          ... (%d more)' % (len(d) - n)] if len(d) > n else [])

def _row_lines(short, s, c, base=False):
    """--rows: the rows of one watched function against the original, and what the variant did to them against the baseline."""
    if c is None or 'rows_missing' not in c: return []
    few = lambda L, n=12: ', '.join(L[:n]) + (' ... (+%d)' % (len(L) - n) if len(L) > n else '')
    x = '      %s rows %d' % (short(s), c['rows'])
    if c['rows_missing'] or c['rows_surplus']: x += ': the original has more of %s; the rebuild has more of %s' % (few(c['rows_missing']) or '-', few(c['rows_surplus']) or '-')
    else: x += ': the rows of the original, each as often%s' % ('' if c.get('nrows') is None else ' (%d)' % c['nrows'])
    if not base and (c.get('rows_lost') or c.get('rows_new')): x += '   | against the baseline: lost %s, new %s' % (few(c.get('rows_lost') or [], 8) or '-', few(c.get('rows_new') or [], 8) or '-')
    elif not base and c.get('rows_changed'): x += '   | against the baseline: the same rows in another order or at other offsets'
    return [x]

def table(res, sort=False, quiet=False, rows=False):
    """Lines of the text output. rows: below each line the rows of the watched functions by name (--rows)."""
    t = res['target']; B = res['base']; W = res['watched']; short = lambda s: core.src_name(t, s)[:28]
    ed = sorted({f for r in res['variants'] for f in r.get('edited') or ()})
    none = ('(no function: %s no symbol of its own in the compiled CUs - inlined into its callers? name them with --fn)' % ('%s has' % ed[0] if len(ed) == 1 else 'none of %s has' % ', '.join(ed[:4])) if ed
            else '(no function: the edits are outside functions - name some with --fn)')
    L = ['variants of %s: %d - CU %s - watched: %s' % (t, len(res['variants']), ' '.join(res['cus']) or '-', ' '.join(short(s) for s in W) or none)]
    wn = max([len(r['name']) for r in res['variants']] + [8])
    cu = lambda d: ' '.join('%d/%d' % tuple(v) for v in d.values())
    L.append('  %-*s %-9s cu %s   %s%s' % (wn, '(base)', '', cu(B['cu']), ' | '.join('%s %s' % (short(s), _fmt_cell(B['funcs'][s])) for s in W),
                                            '   [full build: %s]' % _fmt_full(B['full']) if 'full' in B else ''))
    if rows: L += [x for s in W for x in _row_lines(short, s, B['funcs'][s], True) + _scope_lines(short, s, B['funcs'][s])]
    L += [x for s in W for x in _sign_lines(short, s, B['funcs'][s])]
    for n in B.get('optnote') or (): L.append('  ! the compiler about its options: %s' % n)
    for n in res.get('notes') or (): L.append('  note: %s' % n)
    order = sorted(res['variants'], key=lambda r: (RANK.get(r['judge'], 99), r.get('ddist') or 0, -(r.get('dcu') or 0))) if sort else res['variants']
    for r in ([res['with_base']] if res.get('with_base') else []) + list(order):
        if quiet and r['judge'] in ('no-change', 'same') and not r.get('full') and r is not res.get('with_base'): continue
        if r['judge'] in ('bad', 'error'): L.append('  %-*s %-9s %s' % (wn, r['name'], r['judge'], r['why'])); continue
        named = False
        if r.get('same_as'): tail = '= %s' % r['same_as']
        elif r['judge'] == 'no-change': tail = 'the code and the line rows are those of the baseline%s' % (', the debug scopes too' if r.get('scopechg') is not None else '')
        else:
            named = rows
            tail = 'cu %s%s   %s' % (cu(r['cu']), ' (%+d)' % r['dcu'] if r['dcu'] else '', ' | '.join('%s %s' % (short(s), _fmt_cell(r['funcs'][s], B['funcs'][s])) for s in W))
            ch = r.get('rowchg') or []
            if r['drows'] or r['dline'] or (ch and r['judge'] == 'rows-only'):
                tail += '   rows %+d line %+d' % (r['drows'], r['dline'])
                if ch and r['judge'] == 'rows-only': tail += ' (rows changed in %s%s)' % (', '.join(short(s) for s in ch[:3]), ' +%d' % (len(ch) - 3) if len(ch) > 3 else '')
            sch = r.get('scopechg') or []
            if r.get('dscopes') or (sch and r['judge'] in ('rows-only', 'scopes-only')):     # the scope trees of the debug information: entries that differ from the original, against the baseline
                tail += '   scopes %+d' % (r.get('dscopes') or 0)
                if sch and r['judge'] in ('rows-only', 'scopes-only'): tail += ' (debug scopes changed in %s%s)' % (', '.join(short(s) for s in sch[:3]), ' +%d' % (len(sch) - 3) if len(sch) > 3 else '')
            if r['other']:
                ch = ['%s %s' % (short(x['func']), x['after'] if x['before'] == x['after'] else '%s->%s' % (x['before'] or '-', x['after'] or '-')) for x in r['other'][:4]]
                tail += '   also changed: ' + ', '.join(ch) + (' (+%d)' % (len(r['other']) - 4) if len(r['other']) > 4 else '')
            if r.get('moved'): tail += '   (%d more with other bytes, the same grade and size)' % r['moved']
            if r.get('file_scope') and not r.get('edited'): tail += '   (file-scope edit)'
        for n in r.get('optnote') or (): tail += '   ! compiler: %s' % n
        if r.get('types') and r['judge'] in ('match', 'better', 'mixed', 'suspect'): tail += '   {%s}' % _fmt_types(r['types'])
        if 'full' in r: tail += '   [full build: %s]' % _fmt_full(r['full'])
        L.append('  %-*s %-9s %s' % (wn, r['name'], r['judge'], tail))
        if named: L += [x for s in W for x in _row_lines(short, s, r['funcs'][s]) + _scope_lines(short, s, r['funcs'][s], B['funcs'][s])]
    c = res['counts']; order = sorted(c, key=lambda k: RANK.get(k, 9))
    L.append('%s  (%d job(s)%s)' % (' / '.join('%s %d' % (k, c[k]) for k in order) or 'no variants', res['jobs'],
                                    ', variants kept in %s%s' % (res['kept'], ' (the current sources: %s/)' % BASE_DIR if res.get('kept_base') else '') if res.get('kept') else ''))
    return L

def _fmt_full(f):
    if 'error' in f: return 'error %s' % f['error'][:80]
    return 'match %s line %s num %s size %s%s' % (f['match'], f['line'], f['numgap'], f['size'], ' IDENTICAL' if f.get('identical') else '')
