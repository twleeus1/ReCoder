"""`recoder variants` - compile a list of hand-written source variants and tabulate what each does.

The pattern search (`recoder run`) makes its variants itself. This command takes the ones you wrote: a specification file lists
variants, each a few text replacements in the sources of a target; every variant is applied to a copy, only the CUs it concerns are
compiled (in parallel, results cached), and one table says per variant how far the watched functions are from the original
(grade, diff line count d, branch targets bt, line rows), which other functions changed their grade, size or place among the
functions of the CU, and which variants are the same code with the same line rows. Nothing is written to the sources; `--keep DIR` leaves each variant as a directory
`recoder apply-patch <target> DIR/<variant>` takes - the edited files, the compiled <CU>.o, the dump files its compiler options made
and what the compiler said (<CU>.log) - and the current sources compiled the same way in DIR/_base/.

Line rows: `rows N` of a function is the number of rows by which its line table differs from the original's as a multiset of
(file, line, discriminator, statement start or not) - each row as often as it is there, the offsets left out. It is the measure of
the row check of `recoder apply-patch` (line rows of the edited function(s), before -> after), so a variant that moves a
discriminator or turns a row into one that starts no statement shows here as it will there. `rows +N line +M` at the end of a line
is the same sum over every function of the compiled CUs against the baseline, and the functions with a matching code whose table
differs; `--rows` names the rows. Variants are `= <name>` of an earlier one only when the code and every row list are the same -
and with them the num, the order of the functions and the names of the numbered symbols (`CSWTCH.N`, static locals, clones).

Debug scopes: where the original has debug information for functions, `scopes N` of a function is the number of entries by which its
scope tree differs from the original's (scopes.py: inlined call sites - callee, call line DW_AT_call_line, order, nesting -, lexical
blocks, declaration lines, extents). The line table shows none of it: a closing parenthesis moved to another line changes the call
line of an inlined call and no row. `scopes +N` at the end of a line is the sum over the compiled CUs against the baseline. Which
entries differ stands below the line of the baseline, and below a variant whose tree is another one: the first lines of detail
(`call line <callee> original <file:line> | rebuilt <file:line>`, `call moved ...`) - `--rows`
names all of them -, and a variant with the code and the rows of the baseline and another scope tree is `scopes-only`, not `no-change`.

Where things stand: two more figures say how far a compiled CU is from the original in what no function holds. `order N` - the
functions the object emits at another place among the others than they stand in the original (layout.order_obj; for a target
whose `num` already is that count it is left out) - and `dies N` - the entries directly below the unit of .debug_info that stand
at another place (dies.py): the abstract instance of every inlined function is written when the compiler first inlines it, so
their order follows the order the early passes take the functions in, and an edit that changes that order (a call more, a
function that becomes a leaf) changes the bytes of .debug_info and nothing else. A variant line says `order A→B` / `dies A→B`
(names behind it) where it changes them against the baseline; with the code, the rows and the scope trees of the baseline and
another order of the entries it is `dies-only`, not `no-change`, and is no `= <name>` of a variant with another order.
`dies` counts every entry out of place; the verdict reads the abstract instances among themselves (the other entries follow the
functions - `order` and the cells say that already). `attrs N` are the attributes of the entries the object and the original
pair that are not the original's (dies.attr_diff: DW_AT_inline of an abstract instance - `static inline` where the original has
`static` -, the type of a parameter or a local, a declaration line; nothing that follows from the code): `attrs A→B (f
DW_AT_inline 1 → 3)` in the line of a variant that changes them, `dies-only` when that is all it changes, and part of what
`better` / `worse` read (an entry with fewer / more such rows than in the baseline).

Code bytes: `same` says that the watched functions are as far from the original as in the baseline - not that their code
stayed. A function that keeps its grade, its figures and its size and has other bytes is named in the line: `bytes-changed: f,
g - the grade and the size of the baseline, other code bytes` (with --keep the bytes that differ: `f 101 B`; where the functions
of a CU share a section a branch into a neighbour that moved counts too).

Rows at other offsets: a function whose code matches can have the rows of the original, each as often, at other offsets (`rows
0`, and its table differs all the same - `line` counts it). `--rows` names them below the line of the function: `N row(s) at
another place than in the original - offset and row, original | rebuild: +0x1a 1234 | +0x1e 1234; ...`.

Directive pins: a pin `@N` of a source with line pins is a line of the generated file and cannot go back. An edit that writes two
blocks in another order than their line numbers says `@#N` in front of the block that is to be counted as line N - a `#line N`
is generated in its place - and `@#` behind it (`#line <the generated line of that directive + 1>`: back to the lines of the
file); a pin `@M` that follows returns by itself (the line in front of M becomes `#line M`). Each directive takes a line, which
the stretch must have free. The files of --keep hold the directives, so `recoder apply-patch` takes them as they are
(tools.linepad.directives; apply-patch converts the markers of an edited copy the same way).

The other functions of the compiled CUs: an edit in one function of a large CU can change another one - its place among the others
(the compiler emits the functions in another order), or its code (the inlining budget of the unit). `num A→B` at the end of a line
says that the num of the CUs - the measure of `recoder status` and of apply: how far the numbered symbols, or for a target scored by
function order the order of the functions, are from the original's - is another one than in the baseline, `(order: f +1)` names the
functions the variant emits at another place among the others than the baseline does (places further back +, to the front -), and
`LOST MATCH: f` in front of the cells names a function of the CU that matched in the baseline and does not any more (watched or
not; `also changed:` lists the rest - another grade or size).

Stack frame: a watched function that differs shows `frame A/B` - the bytes its prologue takes from sp for locals (`sub sp`), original /
rebuild, one figure when they agree - and `slots N/M`: N of the M sp offsets of the original that the alignment of the two
instruction sequences pairs with another offset in the rebuild (frames.py; a slot that only moved with a larger frame does not
count). `frame` differs: the rebuild has a local or temporary more or fewer. `frame` the same and `slots` large: the same locals in
another order - the order of the declarations, of the case bodies of a switch, of the branches of an if. In the line of a variant
a figure it changes reads `404→412` / `slots 40→28/140`; `--rows` names the slots (`sp+32 → sp+56`). Not part of the verdict.

Link check: a variant judged match / better / mixed / suspect (`--link all`: every variant that compiles, `--link none`: none) is
also built whole in a copy - every CU and the link, what `recoder verify` does - next to the current sources, and its linked file
is compared with the original's and the baseline's (layout.py): the size of `.text`, filesz / memsz of each LOAD segment and
where the later ones begin, the size of the file. The (base) line then ends in `link:` with the figures of the current sources
(`=` behind a figure: the original's) and the SHA-256 of the linked file; the line of a variant that was built ends in the
digest of its own linked file - `sha256 ... (the file of the baseline, byte for byte | another file than the baseline's ...;
original ...)`, also where its figures are the baseline's: equal sizes do not say that the bytes are equal. The figures are taken apart - per function its code,
its unwind entry, its line program; per section what the functions leave of it (layout.decompose) - and a variant is held to
the parts it alters: one that moves such a part away from the original says `LINK AWAY: .text padding 320 -> 324 (original 316),
.text 0x148a4 -> 0x148ac (original 0x148a4)` in front of its cells and is `mixed`, not better or match - a function that
comes 4 bytes closer to its original size can push `.text` 8 bytes away from it (the padding in front of an aligned function
behind it), and the cells of the functions do not show it. A figure that ends further from the original only by functions the
variant does not alter (one function reaches the original, others still differ the other way) is not held against it: `link:
<figure> ... further, by parts the change does not alter`. `link =`: the figures of the baseline; `link: <figure> ... closer`:
it moved towards the original. The builds run up to -j at a time, each in a verify copy of its own, and are cached per source
text. `num` in a line is the num of the compiled CUs alone; `num(all CUs) A→B` behind the link figures that of the whole target
- what `recoder apply-patch` and `recoder status -v` print.

Linked files: the builds of the link check leave nothing behind - the output directory goes with the verify copy. `--keep DIR
--keep-linked` leaves the linked file of every variant that is built whole (the link check, --full), and of the current sources,
in DIR/<name>/<product> (`_base` for the current sources) and lists the paths below the table: the files `recoder exec <unit>
--rebuilt <file> <function...>` runs, before anything is applied. `--exec [WORLDS]` runs that comparison itself - the watched
functions of each linked file against the original in the emulator - and ends the line of a variant in `exec: no difference
in N function(s), W worlds` or `EXEC DIFFERS: f K of W worlds (not in the baseline: f)`; it is not part of the verdict.

Verdicts: match (a watched function newly matches) - better (the watched functions are closer: d + bt + pool smaller) - mixed (closer
or a new match, and it costs something: the size of a watched function is further from the original's than before - `size gap
A→B` -, the functions of a CU are emitted in an order further from the original's - `num A→B` -, the linked file is further from
the original's - `LINK AWAY` -, or a function of the CU that
matched does not any more - `LOST MATCH`) - suspect (closer, and the
sign-sensitive instructions of a watched function - signed / unsigned conditions, asr / lsr, sxt / uxt, the conversions and the
signed / unsigned run-time helpers; signs.py - are further from the original's than before: `sign A→B` with the counts. Fewer
differing lines because a `< 0` check is gone or two bodies became one is another program, not an improvement) - same - illusory -
worse - rows-only - scopes-only (the code and the rows of the baseline, another scope tree in the debug information) - dies-only
(code, rows and scope trees of the baseline, the entries of .debug_info in another order: `dies A→B`) - no-change -
error (the compiler rejects it; a worker that died) - bad (an edit does not fit).
A variant whose watched functions are as far from the original as in the baseline is judged by where things stand: `better`
when num, `order` or the abstract instances of `dies` come closer to the original and none moves away, `worse` when one moves
away (`mixed`: both), `same` when they stay; a variant that is closer in its functions and moves `order` or them away is `mixed`. The link check also
compares the order of the functions and of the entries of .debug_info of the linked file (`order A→B`, `dies A→B` behind
`link:`; further from the original: LINK AWAY), and builds a `dies-only` variant that comes closer.
The (base) line names, per watched function, the sign-sensitive instructions the original has more / fewer of (`sign N`): a pair
that moved in opposite directions says that a declaration has the other signedness there.

Type variants (`--types FUNCTION[,FUNCTION]`, typesweep.py): instead of - or on top of - a specification the variants are made
from the sources: every declaration of an integer type in the functions (return type with its prototypes, parameters in C, locals,
for-declarations, casts) gets the other types of its width, one site at a time. `--kinds ret,param,local,cast` narrows the sites,
`--to width|sign|both|all` the alternatives, `--alias NAME=TYPE` names a typedef of the project, `--with NAME[,NAME]` makes
variants part of BASE and sweeps on top of them, `--emit FILE` writes the variants as a specification file to edit by hand.
`--combine line` adds every combination of the types of the variables one source line declares (each variant of a line replaces
the whole line, so they cannot be put together from `--emit`), `--combine K` every combination of two .. K sites; `--callees [N]`
takes the return type and the parameters of the functions the named ones call (defined in the same file or a header, N levels
deep) into the sweep - the watched functions stay the named ones.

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
from . import core, search, guards, signs, frames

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

def with_types(t, spec, funcs=(), kinds=None, to='both', alias=None, take=(), combine=None, callees=0, limit=None):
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
        try: return typesweep.sweep(t, list(funcs), F=B0, kinds=kinds or typesweep.KINDS, to=to, alias=alias, combine=combine, callees=callees, limit=limit or typesweep.LIMIT)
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
        spec['notes'].append('type variants (%s): %s' % (sw['model'], '; '.join('%s%s %s:%d-%d %d site(s), %d variant(s)' % (v['name'], ' (called by %s)' % v['callee_of'] if v.get('callee_of') else '', v['file'], v['first'], v['last'], v['sites'], v['variants']) for v in sw['funcs'].values())))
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
RANK.update({'rows-only': 7, 'scopes-only': 7, 'dies-only': 7, 'no-change': 8, 'error': 9, 'bad': 10})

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
    if bg and bg.get('places'): c['rows_places'] = bg['places']       # (the code matches and the table differs: the rows that stand at another offset, original | rebuild - core.row_places)
    if r.get('scopes') is not None:                 # the scope tree of the debug information (core.scope_state): entries that differ from the original's
        sc = r['scopes'].get(fn); c['scopes'] = sum(sc[:4]) if sc else 0; c['_scope'] = sc
        c['scope_tree'] = [search.scope_tree(sc), sc[2] if sc else 0]      # (entries that differ in the tree itself - call sites, blocks, declaration lines -, and in the extents: the extents are compared only where the tree agrees)
        if sc: c['scope_kinds'] = dict(calls=sc[0], blocks=sc[1], extents=sc[2], decls=sc[3], kinds=sc[4]); c['scope_detail'] = (r.get('scoped') or {}).get(fn) or []
    ss = (r.get('signs') or {}).get(fn)             # [multiset of the original, of the rebuild] of the sign-sensitive instructions (signs.py)
    if ss and ss[0] is not None and ss[1] is not None:
        c['sign'] = 0 if ok else signs.dist(ss[0], ss[1]); c['signs'] = {} if ok else signs.delta(ss[0], ss[1]); c['_sg'] = ss
    fr = (r.get('frames') or {}).get(fn)            # the stack frame against the original's (frames.py): [original, rebuild] bytes of the `sub sp`, of the pushes, and the slots that pair with another offset
    if fr and not ok: c['frame'] = fr['frame']; c['push'] = fr['push']; c['slots'] = fr['slots']; c['slots_of'] = fr['of']; c['slot_pairs'] = fr['pairs']; c['slots_unpaired'] = fr['unpaired']
    return c

def verdict(code_same, rows_moved, dcu, newmatch, ddist, sign_away=False, size_away=False, scopes_moved=False, num_away=False, lost=False, link_away=False,
            dies_moved=False, place_closer=False, place_away=False):
    """The verdict of a variant that compiles. code_same: every loaded byte is that of the baseline (rows_moved: a line row is not;
    scopes_moved: the rows are and a scope tree of the debug information is not - the call line of an inlined call, a lexical block);
    dcu: matches of the CUs against the baseline; newmatch: a watched function newly matches; ddist: the distance (d + bt + pool) of
    the watched functions against the baseline; sign_away / size_away: a watched function that still differs has its
    sign-sensitive instructions / its size further from the original's than in the baseline; num_away: the functions of a CU
    are emitted in an order further from the original's (`num`: what the linker lays out - an edit in one function can move another
    one of the CU); lost: a function of the CU that matched in the baseline does not any more; link_away: the linked file of the
    whole target is further from the original's than that of the baseline - the size of `.text`, a LOAD segment, the size of the
    file (the link check, layout.compare). A variant that is closer and pays with any of them is `mixed`, a new match too.
    Where things stand: dies_moved - the entries of .debug_info of a CU stand in another order than in the baseline (the abstract
    instances of inlined functions: with the code, the rows and the scope trees of the baseline that alone is `dies-only`, not
    `no-change` - the linked file is another one); place_away / place_closer - the order the functions are emitted in (order),
    their numbered symbols (num) or the entries of .debug_info (dies) end further from / closer to the original's. A variant
    whose watched functions are as far as in the baseline is `better` when only that comes closer, `worse` when it moves away
    (`mixed`: both), `same` when it stays; a variant that is closer in its functions and pays with it is `mixed`."""
    if code_same: return 'rows-only' if rows_moved else ('scopes-only' if scopes_moved else ('dies-only' if dies_moved else 'no-change'))
    if dcu < 0: return 'worse'
    away = num_away or place_away
    if newmatch: return 'mixed' if (away or lost or link_away) else 'match'
    if dcu > 0 and ddist >= 0: return 'illusory'            # more matches in the CU, none of them a watched function and those no closer: the functions behind the edit fell into place (alignment)
    if ddist < 0: return 'suspect' if sign_away else ('mixed' if (size_away or away or lost or link_away) else 'better')      # closer in differing lines - and further in what the lines do, in size, in the order of the functions, in the linked file, or at the price of a match?
    if ddist > 0: return 'worse'
    if away: return 'mixed' if place_closer else 'worse'    # the watched functions as far as before: what the variant does to where things stand (the order of the functions, num, the entries of .debug_info)
    if place_closer: return 'mixed' if (lost or link_away) else 'better'
    return 'same'

LINK_JUDGES = ('match', 'better', 'mixed', 'suspect')          # the verdicts whose variants the link check builds by default (--link auto): what one would apply

_CLONE = re.compile(r'(?:\.(?:constprop|part|isra|cold|lto_priv)(?:\.\d+)?)+$')
def _clone_sfx(sym, shown):
    """The clone suffix of a symbol (`.part.10`, `.constprop.3`) when the name shown for it does not carry it: a clone the
    compiler split off is another function than the one it was split from."""
    m = _CLONE.search(sym)
    return m.group(0) if (m and not shown.endswith(m.group(0))) else ''

def _bytes_count(keep, name, bchg):
    """How many bytes of the functions of bchg differ between the object of a variant and that of the baseline, both left in
    the directory of --keep (<keep>/<variant>/<CU>.o, <keep>/_base/<CU>.o): x['bytes'] = the count at the same offsets (0: the
    bytes are the same and a relocation differs); left out when an object cannot be read or the sizes differ."""
    from . import fcmp
    def body(o):
        O = fcmp.load(o); out = {}
        for n, si in O.func_syms():
            _, sh, v, sz, t, bd = O.syms[si]
            if isinstance(sh, int): out.setdefault(n, O.sdata(sh)[(v & ~1):(v & ~1) + sz])
        return out
    for cu in sorted({x['cu'] for x in bchg}):
        try: A = body('%s/%s/%s.o' % (keep, BASE_DIR, cu)); B = body('%s/%s/%s.o' % (keep, name, cu))
        except Exception: continue
        for x in bchg:
            a, b = A.get(x['func']), B.get(x.get('symbol') or x['func'])
            if x['cu'] == cu and a is not None and b is not None and len(a) == len(b): x['bytes'] = sum(1 for p, q in zip(a, b) if p != q)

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

def _orderchg(b, r, link, cu):
    """The functions of a CU that the candidate r emits at another place among the others than the baseline b does (code_state
    order; the functions both have, the candidate's symbols) -> [dict(func, cu, by = places further back (+) or to the front (-))]
    for the fewest functions that have to move to turn one order into the other; None when a result carries no order."""
    ob, orr = (b.get('code') or {}).get('order'), (r.get('code') or {}).get('order')
    if ob is None or orr is None: return None
    have = set(orr); A = [link[f] for f in ob if link.get(f) in have]; inb = set(A); Bq = [f for f in orr if f in inb]
    if A == Bq: return []
    from . import scopes
    pos = {f: k for k, f in enumerate(Bq)}; keep = scopes._stay([pos[f] for f in A])
    return [dict(func=f, cu=cu, by=pos[f] - k) for k, f in enumerate(A) if k not in keep]

def _place(R, CUS):
    """Where the things of the compiled CUs stand against the original, summed (search.place_state of each result) -> dict(
    ord = functions emitted at another place among the others (None: a result does not carry it, or num counts just that),
    ord_first = their names, dies = entries of .debug_info out of place (None: no debug information), dies_first = their names,
    dies_abs = the abstract instances among them, compared among themselves - what a variant is judged by: the other entries
    follow the functions, which `order` and the cells already say; names = numbered local symbols - `CSWTCH.N`, static locals,
    clones - whose name is not the original's, names_first = the first of them as `original -> rebuild` (None: not known),
    attrs = attributes of the entries of .debug_info the object and the original pair that are not the original's (dies.attr_diff;
    None: not compared), attrs_first = the first of them as `entry attribute original → rebuild`))."""
    from . import dies as D
    out = dict(ord=None, ord_first=[], dies=None, dies_first=[], dies_abs=None, names=None, names_first=[], attrs=None, attrs_first=[])
    if CUS and all(R[cu].get('numnames') is not None for cu in CUS):       # numbered local symbols whose name is not the original's (search.place_state numnames)
        out['names'] = sum(R[cu]['numnames'][0] for cu in CUS); out['names_first'] = [x for cu in CUS for x in R[cu]['numnames'][1]][:6]
    if CUS and all(R[cu].get('ordgap') is not None for cu in CUS):
        out['ord'] = sum(R[cu]['ordgap'][0] for cu in CUS); out['ord_first'] = [x for cu in CUS for x in R[cu]['ordgap'][1]][:6]
    if CUS and all(R[cu].get('dies') is not None for cu in CUS):
        out['dies'] = sum(R[cu]['dies']['dist'] for cu in CUS); out['dies_first'] = [D.first_text([f], 1, cu=len(CUS) > 1) for cu in CUS for f in R[cu]['dies'].get('first') or ()][:6]
        out['dies_abs'] = sum(R[cu]['dies'].get('abs', R[cu]['dies']['dist']) for cu in CUS)
        if all(R[cu]['dies'].get('attrs') is not None for cu in CUS):      # the attributes of the entries the object and the original pair that differ (dies.attr_diff: DW_AT_inline, a type, a declaration line)
            out['attrs'] = sum(R[cu]['dies']['attrs'] for cu in CUS); out['attrs_first'] = [D.attr_row(x, cu=len(CUS) > 1) for cu in CUS for x in R[cu]['dies'].get('attrs_first') or ()][:6]
    return out

def _dies_dig(r):
    """The order of the entries of .debug_info of a compiled CU, as a digest (None: the result does not carry it)."""
    d = r.get('dies')
    return None if not d else sorted((k, v[1]) for k, v in (d.get('state') or {}).items())

def _attrs_dig(r):
    """The attributes of the entries of .debug_info of a compiled CU that differ from the original's, as a digest (None: the
    result does not carry them)."""
    d = r.get('dies')
    return None if (not d or d.get('attrs') is None) else sorted((k, tuple(v[3:5])) for k, v in (d.get('state') or {}).items())

def _scopechg(b, r, link):
    """The functions of a CU (symbols of the candidate r) whose scope tree is another one than in the baseline b: another count of
    entries that differ from the original, or the same count in another tree. None when the results carry no trees."""
    sb, sr = b.get('scopes'), r.get('scopes')
    if sb is None or sr is None: return None
    back = {v: k for k, v in link.items()}
    return sorted(f for f in set(sr) | {link[x] for x in sb if x in link} if sb.get(back.get(f, f)) != sr.get(f))

def linked_path(t, keep, name):
    """Where the linked file of a variant (or of `_base`) is left below the directory keep."""
    return '%s/%s/%s' % (keep, name, os.path.basename(core.product(t)))

def link_check(t, live, baserow, link='auto', J=1, notes=None, progress=None, bfull=None, keep=None):
    """The link check of a run: the variants of `live` (rows that carry their verdict, `_vargs` and `_mods`) that look like
    progress (link 'auto': LINK_JUDGES) - or all that compiled ('all') - are built whole in a copy, next to the current sources,
    and the linked files compared with the original's (layout.compare): r['link'] = dict(rows, away[], closer[], changed[], equal,
    size, identical, sha, num (over all CUs), dnum, text) or dict(error); baserow['link'] = the figures of the current sources,
    baserow['num_all'] their num over all CUs. A variant whose linked file moves away from the original is judged again with
    link_away (match / better -> mixed; r['judge_unlinked'] = what it was) and carries r['link_away'] = the figures.
    A variant the full build of --full already built is read from that build. Nothing is built when no variant qualifies.
    keep: a directory - the linked file of every variant that is built, and of the current sources, is left there as
    <keep>/<variant>/<product> (linked_path; `_base` for the current sources) and named in r['link']['kept'] /
    baserow['link']['kept']: the files `recoder exec <unit> --rebuilt <file> <function...>` runs. A result of the cache is
    taken only while its file is there, else the variant is built again for it."""
    from . import layout
    notes = notes if notes is not None else []
    if link not in ('auto', 'all'): return
    cand = [r for r in live if '_mods' in r and r.get('judge') not in (None, 'error', 'bad') and (link == 'all' or r['judge'] in LINK_JUDGES or (r['judge'] == 'dies-only' and ((r.get('ddies') or 0) < 0 or (r.get('dabs') or 0) < 0 or r.get('attrs_closer'))))]      # (dies-only and closer: the linked file may be the original now)
    if not cand: return
    todo = [r for r in cand if not (r.get('_full') and 'layout' in r['_full'])]
    say = progress or (lambda s: None); t0 = __import__('time').time(); done = [0]
    say('  [variants] link check: %d variant(s) judged %s%s, each built whole in a copy and its linked file compared with the original (.text, LOAD segments, size) ...' % (
        len(cand), ' / '.join(sorted({r['judge'] for r in cand}, key=lambda k: RANK.get(k, 9))), ' and the current sources' if bfull is None else ''))
    def tick(i):
        done[0] += 1; el = __import__('time').time() - t0; n = len(todo) + (bfull is None)
        if done[0] < n: say('  [variants] link check: %d/%d build(s), %d s elapsed, about %d s left' % (done[0], n, el, el / done[0] * (n - done[0])))
    try:
        if keep: L = search.link_states(t, ([{}] if bfull is None else []) + [r['_mods'] for r in todo], J, tick, keep=([linked_path(t, keep, BASE_DIR)] if bfull is None else []) + [linked_path(t, keep, r.get('dir') or r['name']) for r in todo])
        else: L = search.link_states(t, ([{}] if bfull is None else []) + [r['_mods'] for r in todo], J, tick)
    except Exception as e:
        notes.append('link check: failed (%r) - no variant was checked against the linked original' % (e,)); return
    lb = L[0] if bfull is None else bfull; res = dict(zip([id(r) for r in todo], L[(bfull is None):]))
    ke = sorted({x['keep_error'] for x in [lb] + list(L) + [r['_full'] for r in cand if r.get('_full')] if x.get('keep_error')})
    if ke: notes.append('linked files: not all could be left in %s (%s)' % (keep, '; '.join(ke)[:300]))
    if 'error' in lb or not (lb.get('layout') or {}).get('elf'):
        notes.append('link check: the current sources do not build to a linked ELF file in a copy (%s) - no variant was checked against the linked original' % (lb.get('error') or lb.get('layout_error') or 'no ELF product')[-200:]); return
    O = layout.read(core.orig(t))
    if 'detail' not in O:                                         # (its parts - per function, per section: what a variant is held to, layout.judge)
        try: O = dict(O, **{k: v for k, v in layout.full(core.orig(t)).items() if k == 'detail'})
        except Exception: pass
    c0 = layout.compare(O, None, lb['layout'])
    baserow['link'] = dict(rows=c0['rows'], equal=c0['equal'], size=lb['size'], identical=lb.get('identical'), sha=lb['layout'].get('sha'), orig_sha=O.get('sha'), place=_link_place(None, lb))
    if lb.get('kept'): baserow['link']['kept'] = lb['kept']
    baserow['num_all'] = lb.get('numgap')
    for r in cand:
        lv = r['_full'] if id(r) not in res else res[id(r)]
        if 'error' in lv or not (lv.get('layout') or {}).get('elf'): r['link'] = dict(error=(lv.get('error') or lv.get('layout_error') or 'no ELF product')[-300:]); continue
        sv = search.seen_verdict(baserow.get('_code'), r['_code'], lb.get('code_all'), lv.get('code_all'), (baserow.get('_obj'), r.get('_obj'), lb.get('obj_all'), lv.get('obj_all'))) if r.get('_code') else {}
        blind = [cu for cu, x in sv.items() if x == 'blind']
        if blind:                                                 # the full build did not compile the variant: its linked file is that of the current sources, whatever the variant does - nothing is read from it
            r['link'] = dict(error='BUILD BLIND', blind=blind)
            if not any(n.startswith('link check: BUILD BLIND') for n in notes):
                notes.append('link check: BUILD BLIND - the full build in a copy did not compile the variants (CU %s: compiled alone the variant changes the object - its code, or with the same code its line rows -, the object of the full build is that of the current sources). The linked files say nothing about the variants: the build script reads its sources from outside the directory it is run in - give the build of the target the copy (recoder.toml: `build = { cmd = [...], env = { ..., <VARIABLE> = "{root}" } }`)' % ', '.join(blind))
            continue
        c = layout.compare(O, lb['layout'], lv['layout'])
        r['link'] = dict(rows=c['rows'], away=c['away'], held=c['held'], explained=c['explained'], breakdown=layout.breakdown(c, 'variant'), closer=c['closer'], changed=c['changed'], equal=c['equal'], size=lv['size'],
                         held_kind=c.get('held_kind'), held_where=c.get('held_where'), by_section=layout.sections_text(c),
                         identical=bool(lv.get('identical')), sha=lv['layout'].get('sha'), base_sha=lb['layout'].get('sha'), orig_sha=O.get('sha'), num=lv.get('numgap'), dnum=(lv.get('numgap') or 0) - (lb.get('numgap') or 0), text=layout.held_text(c),
                         place=_link_place(lb, lv))
        if lv.get('kept'): r['link']['kept'] = lv['kept']
        pa = _place_away(r['link']['place'])                      # the order of the functions / of the abstract instances of the linked file ends further from the original's
        if (c['held'] or pa) and not lv.get('identical'):         # (held to the parts it alters - a sum that ends further only by parts it does not alter is no regression)
            r['link_away'] = list(c['held']) + ['%s of the linked file' % {'order': 'the order of the functions', 'attrs': 'the attributes of the entries of .debug_info'}.get(k, 'the abstract instances of .debug_info') for k in pa]
            j0 = r['judge']; r['judge'] = verdict(*r['_vargs'], link_away=True, **(r.get('_vkw') or {}))
            if r['judge'] != j0: r['judge_unlinked'] = j0

def _link_place(lb, lv):
    """Where things stand in the linked file of a variant lv against that of the baseline lb (link results; lb None: lv is the
    baseline) -> {'order': [before, after, names], 'dies': [before, after, names], 'attrs': [before, after, rows]} - the functions that stand at another place
    among the others than in the original, the entries of .debug_info that do (behind the names: the abstract instances among
    themselves, before and after - what counts as further from the original); a figure the results do not carry is left out.
    'glue': [before, after, names] = the stubs of the linker out of place (layout.is_glue), where there are any - told (`linker
    stubs N`), not part of what a variant is held to."""
    from . import dies
    out = {}
    o = lv.get('order'); d = lv.get('dies')
    if o is not None: out['order'] = [((lb.get('order') or {}).get('moved') if lb is not None else None), o['moved'], ['%s %+d' % (m['func'][:32], m['by']) for m in o.get('first') or ()][:4]]
    if o is not None and (o.get('glue') or (lb is not None and (lb.get('order') or {}).get('glue'))):      # the stubs of the linker out of place: said, never held against a variant (no source moves them)
        out['glue'] = [((lb.get('order') or {}).get('glue') if lb is not None else None), o.get('glue') or 0, ['%s %+d' % (m['func'][:32], m['by']) for m in o.get('glue_first') or ()][:4]]
    if d is not None:
        bd = (lb.get('dies') or {}) if lb is not None else {}
        out['dies'] = [bd.get('dist') if lb is not None else None, d['dist'], [dies.first_text([f], 1) for f in (d.get('first') or ())[:4]], bd.get('abs', bd.get('dist')) if lb is not None else None, d.get('abs', d['dist'])]
        if d.get('attrs') is not None and (lb is None or bd.get('attrs') is not None):      # the attributes of the paired entries of the linked file that are not the original's
            out['attrs'] = [bd.get('attrs') if lb is not None else None, d['attrs'], [dies.attr_row(x)[:90] for x in (d.get('attrs_first') or ())[:4]],
                            list((dies.delta(bd, d) or {}).get('attrs_away') or ()) if lb is not None else []]      # ([3]: the units where an entry has more rows than in the baseline - what counts as further from the original)
    return out

def _place_away(pl):
    """The figures of _link_place that end further from the original: the functions out of place, the abstract instances."""
    out = []
    for k, v in (pl or {}).items():
        if k == 'glue': continue                                  # (stubs of the linker: counted apart, no variant is held to them)
        if k == 'attrs':                                          # (the attributes of the entries: by the entries that have more rows than before, not by the sum - an entry the baseline lacked is compared for the first time)
            if len(v) > 3 and v[3]: out.append(k)
            continue
        b, a = (v[3], v[4]) if (k == 'dies' and len(v) > 4) else (v[0], v[1])
        if b is not None and a > b: out.append(k)
    return out

def _place_text(pl, base=False):
    """_link_place as text: ` order 5→0` / ` dies 0→3 (main.c: memcpy -12, ...)`; base: the figures of the baseline alone."""
    s = ''
    for k in ('order', 'dies', 'attrs', 'glue'):
        v = (pl or {}).get(k)
        if not v: continue
        n = 'linker stubs' if k == 'glue' else k
        if base:
            if v[1]: s += '  %s %d (%s%s)' % (n, v[1], ', '.join(v[2][:3]), ' ...' if v[1] > len(v[2][:3]) else '')
        elif v[0] is not None and v[0] != v[1]: s += '  %s %d→%d%s' % (n, v[0], v[1], ' (%s%s)' % (', '.join(v[2][:3]), ' ...' if v[1] > len(v[2][:3]) else '') if v[1] else '')
    return s

def _link_tail(r):
    """What the link check says of a variant, for its line -> (text in front of the cells, text behind them)."""
    from . import layout
    lk = r.get('link')
    if not lk: return '', ''
    if lk.get('blind'): return '   LINK NOT CHECKED (BUILD BLIND: the full build did not compile the variant - CU %s; see the note above)' % ', '.join(lk['blind']), ''
    if 'error' in lk: return '', '   link: not built (%s)' % ' '.join(lk['error'].split())[-100:]
    nm = '  num(all CUs) %d→%d' % (lk['num'] - lk['dnum'], lk['num']) if lk.get('dnum') else ''
    if lk.get('identical'): return '', '   link: IDENTICAL to the original' + (' (sha256 %s)' % lk['sha'][:16] if lk.get('sha') else '')
    # the digest of the linked file of the variant, every time: figures that are the baseline's do not say whether the bytes are
    sh = '   sha256 %s (%s; original %s)' % ((lk.get('sha') or '?')[:16], 'the file of the baseline, byte for byte' if (lk.get('sha') and lk.get('sha') == lk.get('base_sha')) else 'another file than the baseline\'s %s' % (lk.get('base_sha') or '?')[:16],
                                             (lk.get('orig_sha') or '?')[:16]) if lk.get('sha') else ''
    pa = _place_away(lk.get('place'))
    nm += _place_text({k: v for k, v in (lk.get('place') or {}).items() if k not in pa})      # (the order of the functions / of the entries of .debug_info of the linked file, where the variant changes it; what ends further is said in front)
    held = lk.get('held', lk['away'])                             # (what the variant is held to: the parts it alters - layout.judge; a record of before: the figures that end further)
    also = lambda x: x['name'] in lk['changed'] and not (x['away'] and x['name'] in held)
    if held or pa:
        cells = '  '.join(layout.cell(x) for x in lk['rows'] if also(x))
        tag = ' (not loaded)' if (held and lk.get('held_where') == 'not loaded') else ''      # (held only to debug sections / the symbol table / the size of the file: `.text` and the LOAD segments are not what moved)
        fo = ' [what follows only: padding, alignment]' if (held and lk.get('held_kind') == 'follows') else ''
        return '   LINK AWAY%s: %s%s' % (tag, ', '.join(x for x in (lk['text'] if held else '', ' '.join(_place_text({k: lk['place'][k]}).strip() for k in pa)) if x), fo), (('   link also: ' + cells + nm) if cells else ('   link also:' + nm if nm else '')) + sh
    if lk['changed']: return '', '   link: ' + '  '.join(layout.cell(x) for x in lk['rows'] if x['name'] in lk['changed']) + nm + sh
    return '', '   link = (the figures of the baseline)' + nm + sh

def run(t, spec, funcs=(), cus=(), J=8, keep=None, only=None, full='none', out=print, dump=None, taken=(), link='auto', progress=None, keep_linked=None):
    """-> dict(target, cus, watched, base{...}, variants[{name, judge, ...}], counts{judge: n}, jobs, kept, dump, notes[],
    with_base = the line of BASE alone (a variant record, name '(BASE)') when the specification has a BASE)
    only = the variants to run; taken = the variants `--with` made part of BASE (with_types): they are no variants of the
    specification any more, so one that only names as well is answered by the line (BASE) - with nothing else in only, that line
    alone is the result.
    link: 'auto' (the variants judged match / better / mixed / suspect), 'all' (every variant that compiles) or 'none' - the
    variants whose linked file is compared with the original's and the baseline's (the link check: the whole target built in a
    copy, search.link_states; a variant that moves a part it alters - of a function, of a section - away from the original is
    `mixed`, and says LINK AWAY). progress: where the lines about the link check go (a function of one string).
    keep_linked: a directory (--keep-linked: that of --keep) - the linked file of every variant the link check or --full
    builds, and of the current sources, is left there as <directory>/<variant>/<product> (`_base`: the current sources);
    the result names them: linked = {variant | '(base)' | '(BASE)': path}."""
    from . import dies as dies_
    F0 = read_sources(t); enc = spec.get('encoding'); nm = guards.src_namer(t); dump = (dump if dump is not None else spec.get('dump') or '').strip()
    link_mode = link                                  # (`link` is the symbol pairing of a CU further down)
    B0, err = apply_edits(F0, spec['base'], enc)
    if not err: B0, err = core.pin_directives(t, B0)      # (directive pins `@#N` / `@#` of the edits become `#line` directives: a block that is counted as earlier lines)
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
        if not err: G, err = core.pin_directives(t, G)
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
    named = [] if want else [core.base_name(x) for x in spec.get('watch_named') or ()]      # (--types --callees: the functions named, where they have a symbol - else what the edits touch, as without it)
    b0 = dict(zip(CUS, [r for _, r in search.pool([(t, cu, {}, (), '', base, 'code') for cu in CUS], J)]))
    for cu, r in b0.items():
        if 'error' in r: raise SpecError('the baseline of CU %s does not compile: %s' % (cu, r['error']))
    watch = {}
    for cu in CUS:
        syms = sorted(b0[cu]['funcs'])
        if want: watch[cu] = tuple(s for s in syms if s in want or core.base_name(s) in want or nm(s) in want)
        else: watch[cu] = tuple(s for s in syms if nm(s) in edited or core.base_name(s) in edited)
    if named:
        wn = {cu: tuple(s for s in sorted(b0[cu]['funcs']) if s in named or core.base_name(s) in named or nm(s) in named) for cu in CUS}
        if any(wn.values()): watch = wn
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
    baserow = dict(cu={cu: [B[cu]['match'], B[cu]['total']] for cu in CUS}, funcs=basecell, line=sum(B[cu].get('line', 0) for cu in CUS), rowdist=sum(_rowdist(B[cu]) for cu in CUS),
                   num=sum(B[cu].get('numgap') or 0 for cu in CUS))            # (num: how far the numbered symbols / the order of the functions of the CUs are from the original's - core._numgap)
    baserow['_code'] = {cu: (B[cu].get('code') or {}).get('all') for cu in CUS}; baserow['_obj'] = {cu: (B[cu].get('code') or {}).get('obj') for cu in CUS}
    baserow.update(_place(B, CUS))                           # (ord: functions the CUs emit at another place among the others than the original has them; dies: entries of .debug_info out of place - search.place_state)
    if all(B[cu].get('scopes') is not None for cu in CUS) and CUS: baserow['scopedist'] = sum(search.scope_dist(B[cu]) for cu in CUS)      # (entries of the scope trees that differ from the original, over the CUs)
    on = sorted({n for cu in CUS for n in B[cu].get('optnote', ())})
    if on: baserow['optnote'] = on
    seen = {}; near = {}                                    # digest of the code of all CUs -> first variant with it (near: without the num / order / numbered names)
    for r in live:
        R = r.pop('res'); errs = ['%s: %s' % (cu, R[cu]['error']) for cu in CUS if 'error' in R[cu]]
        if keep:                                            # the variant as a directory apply-patch takes: the edited files under their names
            for f, s in r['mods'].items(): write_text('%s/%s/%s' % (keep, r.get('dir') or r['name'], os.path.basename(f)), s)
        mods = r.pop('mods')
        if errs: r.update(judge='error', why='; '.join(errs)[:400] + core.pin_hint('; '.join(errs))); continue
        on = sorted({n for cu in CUS for n in R[cu].get('optnote', ())} - set(baserow.get('optnote', ())))      # (what the baseline was told too is said once, at the baseline)
        if on: r['optnote'] = on
        r['cu'] = {cu: [R[cu]['match'], R[cu]['total']] for cu in CUS}; r['dcu'] = sum(R[cu]['match'] - B[cu]['match'] for cu in CUS)
        r['line'] = sum(R[cu].get('line', 0) for cu in CUS); r['rowdist'] = sum(_rowdist(R[cu]) for cu in CUS)
        r['num'] = sum(R[cu].get('numgap') or 0 for cu in CUS); r['dnum'] = r['num'] - baserow['num']; order = []
        r.update(_place(R, CUS)); r['dord'] = (r['ord'] - baserow['ord']) if (r.get('ord') is not None and baserow.get('ord') is not None) else 0
        r['ddies'] = (r['dies'] - baserow['dies']) if (r.get('dies') is not None and baserow.get('dies') is not None) else 0
        r['dnames'] = (r['names'] - baserow['names']) if (r.get('names') is not None and baserow.get('names') is not None) else 0
        r['dabs'] = (r['dies_abs'] - baserow['dies_abs']) if (r.get('dies_abs') is not None and baserow.get('dies_abs') is not None) else 0
        r['dieschg'] = [cu for cu in CUS if _dies_dig(B[cu]) != _dies_dig(R[cu])] if (r.get('dies') is not None and baserow.get('dies') is not None) else None
        r['dattrs'] = (r['attrs'] - baserow['attrs']) if (r.get('attrs') is not None and baserow.get('attrs') is not None) else 0      # (attributes of entries of .debug_info that differ from the original: against the baseline)
        r['attrchg'] = [cu for cu in CUS if _attrs_dig(B[cu]) != _attrs_dig(R[cu])] if (r.get('attrs') is not None and baserow.get('attrs') is not None) else None
        adl = [dies_.delta(B[cu].get('dies'), R[cu].get('dies')) or {} for cu in CUS]      # (entry by entry: an entry with more rows than in the baseline is away; one the baseline lacked is compared for the first time - dies._attr_moves)
        r['attrs_away'] = bool(r['attrchg']) and any(d.get('attrs_away') for d in adl); r['attrs_closer'] = bool(r['attrchg']) and any(d.get('attrs_closer') for d in adl) and not r['attrs_away']
        cells = {}; other = []; code_same = True; moved = 0; rowchg = []; scopechg = []; bchg = []
        for cu in CUS:
            link = search.relink(B[cu]['funcs'], R[cu]['funcs']); cb, cr = (B[cu].get('code') or {}), (R[cu].get('code') or {})
            if cb.get('all') != cr.get('all'): code_same = False
            ch = _rowchg(B[cu], R[cu], link)
            if ch is None: rowchg = None
            elif rowchg is not None: rowchg += ch
            sch = _scopechg(B[cu], R[cu], link)
            if sch is None: scopechg = None
            elif scopechg is not None: scopechg += sch
            och = _orderchg(B[cu], R[cu], link, cu)
            if och is None: order = None
            elif order is not None: order += och
            for s in watch[cu]:
                k = link.get(s); c = cells[s] = _cell(R[cu], k) if k else None
                if c is None: continue
                if k != s: c['symbol'] = k
                bc = basecell.get(s)
                if bc and (cb.get('funcs') or {}).get(s) != (cr.get('funcs') or {}).get(k) and c['state'] == bc['state'] and c['rsize'] == bc['rsize'] and (c.get('d'), c.get('bt'), c.get('pool')) == (bc.get('d'), bc.get('bt'), bc.get('pool')):
                    c['bytes_changed'] = True; bchg.append(dict(func=s, symbol=k, cu=cu, grade=c['state'], watched=True))      # the grade, the figures and the size of the baseline - and other bytes: not the same code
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
                elif (cb.get('funcs') or {}).get(s) != (cr.get('funcs') or {}).get(k): moved += 1; bchg.append(dict(func=s, symbol=k, cu=cu, grade=w[2], watched=False))      # other bytes, the same grade and size: its code changed all the same (or a branch into a neighbour that moved, where the functions share a section)
            other += [dict(func=k, cu=cu, before=None, after=R[cu]['funcs'][k][2]) for k in sorted(set(R[cu]['funcs']) - set(link.values()))]
        r['funcs'] = cells; r['other'] = other; r['moved'] = moved; r['rowchg'] = rowchg; r['scopechg'] = scopechg; r['order'] = order
        r['bytes_changed'] = bchg                               # (functions with the grade and the size they have in the baseline and other code bytes - watched or not; with --keep: how many bytes, _bytes_count)
        if keep and bchg: _bytes_count(keep, r.get('dir') or r['name'], bchg)
        if 'scopedist' in baserow and all(R[cu].get('scopes') is not None for cu in CUS):
            r['scopedist'] = sum(search.scope_dist(R[cu]) for cu in CUS); r['dscopes'] = r['scopedist'] - baserow['scopedist']
            try: r['scopes_blind'] = [[core.src_name(t, f), n] for cu in CUS for f, n in search.scopes_blind(B[cu], R[cu])]      # (functions whose extents are not compared any more: `scopes -N` is no gain there)
            except Exception: r['scopes_blind'] = []
        # the same variant = the same code and, function by function, the same row list (lines, discriminators, statement flags, offsets); without row lists the lines that have code
        dig = '|'.join(str((R[cu].get('code') or {}).get('all')) for cu in CUS) + '|' + '|'.join('%s:%s' % (cu, sorted((f, v[2]) for f, v in R[cu]['rowsig'].items()) if R[cu].get('rowsig') is not None
                                                                                                   else sorted((R[cu].get('rows') or {}).items())) for cu in CUS) + '|%d' % r['line']
        dig += '|' + '|'.join(repr(sorted((R[cu].get('scopes') or {}).items())) for cu in CUS)             # (... and the same scope trees)
        dig += '|' + '|'.join(repr(_dies_dig(R[cu])) for cu in CUS)                                        # (... and the entries of .debug_info in the same order: the order of the abstract instances of inlined functions)
        dig += '|' + '|'.join(repr(_attrs_dig(R[cu])) for cu in CUS)                                       # (... with the same attributes that differ from the original)
        dig0 = dig; dig += '|num%s|ord%s|' % (r['num'], r.get('ord')) + '|'.join(str(R[cu].get('numsig')) for cu in CUS)   # (... and the same num, the same order of the functions, the same numbered symbol names: what `num` and the symbol table of the linked file read)
        if dig in seen: r['same_as'] = seen[dig]
        else:
            seen[dig] = r['name']
            if dig0 in near: r['near'] = near[dig0]              # the code, rows, scopes and entries of an earlier variant - with another num, order of the functions or numbered symbol names: said, not `=`
            else: near[dig0] = r['name']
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
        r['_vargs'] = (code_same, rows_moved, r['dcu'], bool(newm), r['ddist'], bool(r['sign_away']), bool(r['size_away']), bool(scopechg), r['dnum'] > 0, bool(r['lostmatch']))
        r['_vkw'] = dict(dies_moved=bool(r['dieschg'] or r['attrchg']), place_closer=r['dnum'] < 0 or r['dord'] < 0 or r['dabs'] < 0 or r['attrs_closer'], place_away=r['dord'] > 0 or r['dabs'] > 0 or r['attrs_away'])      # (the entries of .debug_info: by the abstract instances - the others follow the functions -, and by the attributes of the paired entries)
        r['judge'] = verdict(*r['_vargs'], **r['_vkw']); r['_mods'] = mods
        r['_code'] = {cu: (R[cu].get('code') or {}).get('all') for cu in CUS}      # (what the CUs of the variant load, compiled alone: what the link check holds the objects of its full build against - search.seen_verdict)
        r['_obj'] = {cu: (R[cu].get('code') or {}).get('obj') for cu in CUS}       # (and their objects as a whole: a variant that leaves the code as it is and moves line rows)
        if full == 'all' or (full == 'best' and r['judge'] in ('match', 'better')):
            v = search.verify_copy(t, mods, keep=linked_path(t, keep_linked, r.get('dir') or r['name'])) if keep_linked else search.verify_copy(t, mods); r['_full'] = v
            r['full'] = dict(error=v['error'][:300]) if 'error' in v else {k: v.get(k) for k in ('match', 'line', 'numgap', 'size', 'identical')}
    bfull = None
    if full != 'none' and any('full' in r for r in rows):
        bfull = v = search.verify_copy(t, keep=linked_path(t, keep_linked, BASE_DIR)) if keep_linked else search.verify_copy(t)
        baserow['full'] = dict(error=v['error'][:300]) if 'error' in v else {k: v.get(k) for k in ('match', 'line', 'numgap', 'size', 'identical')}
    if keep_linked: link_check(t, live, baserow, link_mode, J, notes, progress, bfull, keep=keep_linked)
    else: link_check(t, live, baserow, link_mode, J, notes, progress, bfull)
    linked = {}
    if keep_linked:                                       # where the linked files were left: of the link check, else of the full build
        kb = (baserow.get('link') or {}).get('kept') or (bfull or {}).get('kept')
        if kb: linked['(base)'] = kb
        for r in live:
            k = (r.get('link') or {}).get('kept') or (r.get('_full') or {}).get('kept')
            if k: linked[r['name']] = k; r['linked'] = k
        if not linked: notes.append('linked files: none was left in %s - the link check builds the variants judged match / better / mixed / suspect (`--link all`: every variant that compiles; `--full all`: the full build of each)%s' % (
            keep_linked, '; --link none switches it off' if link_mode == 'none' else ''))
    for r in live:
        for k in ('_vargs', '_vkw', '_mods', '_full', '_code', '_obj'): r.pop(k, None)
    baserow.pop('_code', None); baserow.pop('_obj', None)
    ncu = len(core.TARGETS[t]['cus'])
    if CUS and ncu > len(CUS) and (baserow.get('num') or baserow.get('num_all') or any(r.get('dnum') for r in live)):
        notes.append('num: here the num of the compiled CU(s) %s alone%s - `apply-patch` and `status -v` count all %d CUs of the target%s' % (
            ' '.join(CUS), ' (%d)' % baserow['num'], ncu, ' (%d now)' % baserow['num_all'] if baserow.get('num_all') is not None else ''))
    counts = {}
    for r in rows: counts[r['judge']] = counts.get(r['judge'], 0) + 1
    if spec['base']:
        fl = sorted({file_name(F0, e['file']) or e['file'] for e in spec['base']})
        notes.insert(0, 'BASE: %d edit(s) in %s are applied before every variant - the line (base) is the current sources without them, the line (BASE) those edits alone' % (len(spec['base']), ', '.join(fl)))
    tv = [r for r in rows if r.get('types')]              # type variants: what the same-signedness swaps (int <-> long) did
    wd = [r for r in tv if not r['types']['flip'] and r['judge'] not in ('bad', 'error')]
    if len(wd) >= 6 and all(r['judge'] == 'no-change' for r in wd):
        notes.append('type variants: none of the %d swaps within one signedness (int <-> long) changes the code here - a compiler before GCC 4.9 treats the two as one type throughout; `--to sign` leaves them out' % len(wd))
    out = dict(target=t, cus=CUS, watched=[s for cu in CUS for s in watch[cu]], base=baserow, variants=rows, counts=counts, jobs=len(jobs), kept=keep,
               kept_base='%s/%s' % (keep, BASE_DIR) if keep and CUS else None, dump=dump, notes=notes)
    if keep_linked: out['linked'] = linked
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
    if c.get('scopes'): s += ' scopes %d' % c['scopes'] + _scope_blind(c, b)
    if c.get('frame') is not None and not core.is_ok(c['state']):      # (the frame of a function that differs: `frame 444/404` original / rebuild, `slots N/M` - frames.brief; against the baseline `404→412`)
        s += ' ' + frames.brief(_frame_of(c), _frame_of(b) if (b is not None and b.get('frame') is not None) else None)
    if b is None and c.get('sign'): s += ' sign %d' % c['sign']
    if b is not None and not core.is_ok(c['state']) and c.get('dist') is not None and b.get('dist') is not None and c['dist'] != b['dist']: s += ' (%+d)' % (c['dist'] - b['dist'])
    if b is not None and not core.is_ok(c['state']):
        if _gap(c) > _gap(b): s += ' size gap %d→%d' % (_gap(b), _gap(c))          # (said when the size moves away from the original's: what makes a closer variant `mixed`)
        if c.get('sign') is not None and b.get('sign') is not None and (c['sign'] != b['sign'] or c.get('sign_delta')):
            dl = c.get('sign_delta') or {}
            s += ' sign %d→%d' % (b['sign'], c['sign']) + (' [%s]' % ', '.join('%s %d→%d (original %d)' % (k, v[0], v[1], v[2]) for k, v in list(dl.items())[:4]) + (' +%d' % (len(dl) - 4) if len(dl) > 4 else '') if dl else '')
    return s

def _scope_blind(c, b):
    """What stands behind `scopes N` of a cell when the figure is not comparable with the baseline's: the tree of the function
    differs in its call sites or blocks now, the baseline's differed in extents only - and extents are compared only where the
    call sites and blocks agree. The figure is smaller and nothing got better."""
    x, y = (b or {}).get('scope_tree'), (c or {}).get('scope_tree')
    if not x or not y or not x[1] or x[0] or not y[0]: return ''
    return ' [call sites / blocks differ now: its extents are not compared any more (the baseline: extents %d) - not fewer]' % x[1]

def _frame_of(c):
    """The frame figures of a cell as frames.brief / frames.lines read them."""
    return dict(frame=c['frame'], push=c.get('push') or [0, 0], slots=c.get('slots') or 0, of=c.get('slots_of') or 0, pairs=c.get('slot_pairs') or [], unpaired=c.get('slots_unpaired') or [0, 0])

def _frame_lines(short, s, c, b=None):
    """--rows: the slots of one watched function that pair with another offset in the rebuild (original → rebuild); for a variant
    only when they are other ones than the baseline's (cell b)."""
    if not c or c.get('frame') is None or not (c.get('slots') or any(c.get('slots_unpaired') or ())): return []
    if b is not None and b.get('slot_pairs') == c.get('slot_pairs') and b.get('slots_unpaired') == c.get('slots_unpaired'): return []
    return ['      %s slots %d/%d (original → rebuild): %s' % (short(s), c['slots'], c.get('slots_of') or 0, '; '.join(frames.lines(_frame_of(c))))]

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

def _scope_brief(short, s, c, b=None, n=2):
    """Without --rows: which entries of the scope tree of a watched function differ from the original - the first lines of
    detail (`call line <callee> original <file:line> | rebuilt <file:line>`, `call moved ...`, `block ...`): the figure
    `scopes N` alone does not say whether a call line, the order of the sites or a block is meant. For a variant only when its
    tree is another one than the baseline's (cell b)."""
    L = _scope_lines(short, s, c, b, n)
    if len(L) > n + 1: L[-1] = L[-1].replace(' more)', ' more: --rows)')
    return L

ROW_KEYS = ('rows', 'nrows', 'rows_missing', 'rows_surplus', 'rows_places')

def rows_as_base(c, b):
    """Are the rows of a watched function in a variant (cell c) those it has in the baseline (cell b)? Then --rows does not
    print them again below the variant: the line of the baseline has them."""
    if c is None or b is None or 'rows_missing' not in c or 'rows_missing' not in b: return False
    return all(c.get(k) == b.get(k) for k in ROW_KEYS) and not (c.get('rows_lost') or c.get('rows_new') or c.get('rows_changed'))

def _row_lines(short, s, c, base=False, b=None):
    """--rows: the rows of one watched function against the original, and what the variant did to them against the baseline.
    b = the cell of the baseline: a function whose rows are the baseline's (rows_as_base) gets no line of its own."""
    if c is None or 'rows_missing' not in c: return []
    if not base and b is not None and rows_as_base(c, b): return []
    few = lambda L, n=12: ', '.join(L[:n]) + (' ... (+%d)' % (len(L) - n) if len(L) > n else '')
    x = '      %s rows %d' % (short(s), c['rows'])
    if c['rows_missing'] or c['rows_surplus']: x += ': the original has more of %s; the rebuild has more of %s' % (few(c['rows_missing']) or '-', few(c['rows_surplus']) or '-')
    else: x += ': the rows of the original, each as often%s' % ('' if c.get('nrows') is None else ' (%d)' % c['nrows'])
    if not base and (c.get('rows_lost') or c.get('rows_new')): x += '   | against the baseline: lost %s, new %s' % (few(c.get('rows_lost') or [], 8) or '-', few(c.get('rows_new') or [], 8) or '-')
    elif not base and c.get('rows_changed'): x += '   | against the baseline: the same rows in another order or at other offsets'
    pl = c.get('rows_places')
    if not pl: return [x]
    # the code is the original's, so an offset is the same instruction in both: which row stands where (a function with the rows of the original, each as often, differs by this alone)
    return [x, '        %d row(s) at another place than in the original - offset and row, original | rebuild: %s' % (pl['n'], core.place_text(pl, 16))]

def table(res, sort=False, quiet=False, rows=False):
    """Lines of the text output. rows: below each line the rows of the watched functions by name (--rows)."""
    t = res['target']; B = res['base']; W = res['watched']; short = lambda s: core.src_name(t, s)[:28]
    ed = sorted({f for r in res['variants'] for f in r.get('edited') or ()})
    none = ('(no function: %s no symbol of its own in the compiled CUs - inlined into its callers? name them with --fn)' % ('%s has' % ed[0] if len(ed) == 1 else 'none of %s has' % ', '.join(ed[:4])) if ed
            else '(no function: the edits are outside functions - name some with --fn)')
    L = ['variants of %s: %d - CU %s - watched: %s' % (t, len(res['variants']), ' '.join(res['cus']) or '-', ' '.join(short(s) for s in W) or none)]
    wn = max([len(r['name']) for r in res['variants']] + [8])
    cu = lambda d: ' '.join('%d/%d' % tuple(v) for v in d.values())
    lkb = ''
    if B.get('link'):                                        # the linked file of the current sources against the original's (`=` behind a figure: the original's), at the end of the line
        from . import layout
        lk = B['link']
        lkb = '   link: %s   sha256 %s (original %s)%s' % ('IDENTICAL to the original' if lk.get('identical') else layout.text(lk, base=False), (lk.get('sha') or '?')[:16], (lk.get('orig_sha') or '?')[:16],
                                                           ('   num over all CUs %d' % B['num_all'] if B.get('num_all') else '') + _place_text(lk.get('place'), base=True))
    place0 = ('   order %d (%s%s)' % (B['ord'], ', '.join(_short_move(short, x) for x in B.get('ord_first', [])[:3]), ' ...' if B['ord'] > 3 else '') if B.get('ord') else '') + \
             ('   dies %d (%s%s)' % (B['dies'], ', '.join(B.get('dies_first', [])[:3]), ' ...' if B['dies'] > 3 else '') if B.get('dies') else '') + ('   attrs %d (%s%s)' % (B['attrs'], ', '.join(B.get('attrs_first', [])[:3]), ' ...' if B['attrs'] > 3 else '') if B.get('attrs') else '') + \
             ('   names %d (%s%s)' % (B['names'], ', '.join(B.get('names_first', [])[:3]), ' ...' if B['names'] > 3 else '') if B.get('names') else '')      # (against the original: functions emitted at another place among the others, entries of .debug_info out of place, numbered symbols with another name)
    L.append('  %-*s %-9s cu %s   %s%s%s%s%s%s' % (wn, '(base)', '', cu(B['cu']), ' | '.join('%s %s' % (short(s), _fmt_cell(B['funcs'][s])) for s in W), '   num %d' % B['num'] if B.get('num') else '', place0, lkb,
                                                  '   [full build: %s]' % _fmt_full(B['full']) if 'full' in B else '', '   ' + _fmt_exec(B['exec']) if B.get('exec') else ''))
    if rows: L += [x for s in W for x in _row_lines(short, s, B['funcs'][s], True) + _scope_lines(short, s, B['funcs'][s]) + _frame_lines(short, s, B['funcs'][s])]
    else: L += [x for s in W for x in _scope_brief(short, s, B['funcs'][s])]
    L += [x for s in W for x in _sign_lines(short, s, B['funcs'][s])]
    for n in B.get('optnote') or (): L.append('  ! the compiler about its options: %s' % n)
    for n in res.get('notes') or (): L.append('  note: %s' % n)
    order = sorted(res['variants'], key=lambda r: (RANK.get(r['judge'], 99), r.get('ddist') or 0, -(r.get('dcu') or 0))) if sort else res['variants']
    for r in ([res['with_base']] if res.get('with_base') else []) + list(order):
        if quiet and r['judge'] in ('no-change', 'same') and not r.get('full') and r is not res.get('with_base'): continue
        if r['judge'] in ('bad', 'error'): L.append('  %-*s %-9s %s' % (wn, r['name'], r['judge'], r['why'])); continue
        named = False; lfront, lback = _link_tail(r)                       # (the link check: LINK AWAY in front of the cells, like a lost match - it is the price of what they gain)
        if r.get('same_as'): tail = '= %s%s%s' % (r['same_as'], lfront, lback)
        elif r['judge'] == 'no-change': tail = 'the code and the line rows are those of the baseline%s%s%s%s' % (', the debug scopes too' if r.get('scopechg') is not None else '', ', the order of the entries of .debug_info too' if r.get('dieschg') is not None else '', (_place_tail(r, B, short) if (r.get('dnames') or r.get('near')) else '') + lfront, lback)
        elif r['judge'] == 'dies-only': tail = 'the code, the line rows and the debug scopes are those of the baseline - %s%s%s%s' % (' and '.join(x for x in (
            'the entries of .debug_info stand in another order (the abstract instances of inlined functions: the order the compiler first inlines them in)' if r.get('dieschg') else '',
            'entries of .debug_info carry other attributes (DW_AT_inline, a type, a declaration line: what the declarations say, at the same size of the section)' if r.get('attrchg') else '') if x), _place_tail(r, B, short), lfront, lback)
        else:
            named = rows
            lost = [short(f) for f in r.get('lostmatch') or ()]            # (said in front: a function of the CU that matched and does not any more - the price of whatever the cells gain)
            tail = 'cu %s%s%s%s   %s' % (cu(r['cu']), ' (%+d)' % r['dcu'] if r['dcu'] else '', '   LOST MATCH: %s' % ', '.join(lost) if lost else '', lfront, ' | '.join('%s %s' % (short(s), _fmt_cell(r['funcs'][s], B['funcs'][s])) for s in W))
            od = r.get('order') or []
            if r.get('dnum') or od:                        # the order the functions of the CU are emitted in (what the linker lays out): against the original (num), against the baseline (order)
                tail += '   num %d→%d' % (B.get('num') or 0, r.get('num') or 0) if r.get('dnum') else '   num %d' % (r.get('num') or 0)
                if od: tail += ' (order: %s%s)' % (', '.join('%s %+d' % (short(x['func']), x['by']) for x in od[:3]), ' +%d more' % (len(od) - 3) if len(od) > 3 else '')
            tail += _place_tail(r, B, short)                 # ... and against the original: functions emitted at another place among the others (order), entries of .debug_info out of place (dies)
            ch = r.get('rowchg') or []
            if r['drows'] or r['dline'] or (ch and r['judge'] == 'rows-only'):
                tail += '   rows %+d line %+d' % (r['drows'], r['dline'])
                if ch and r['judge'] == 'rows-only': tail += ' (rows changed in %s%s)' % (', '.join(short(s) for s in ch[:3]), ' +%d' % (len(ch) - 3) if len(ch) > 3 else '')
            sch = r.get('scopechg') or []
            if r.get('dscopes') or (sch and r['judge'] in ('rows-only', 'scopes-only')):     # the scope trees of the debug information: entries that differ from the original, against the baseline
                tail += '   scopes %+d' % (r.get('dscopes') or 0)
                if r.get('scopes_blind'): tail += ' [no gain: the call sites / blocks of %s differ now, so %d extent(s) are not compared any more]' % (', '.join(x[0][:28] for x in r['scopes_blind'][:3]) + (' ...' if len(r['scopes_blind']) > 3 else ''), sum(x[1] for x in r['scopes_blind']))
                if sch and r['judge'] in ('rows-only', 'scopes-only'): tail += ' (debug scopes changed in %s%s)' % (', '.join(short(s) for s in sch[:3]), ' +%d' % (len(sch) - 3) if len(sch) > 3 else '')
            if r['other']:
                oth = sorted(r['other'], key=lambda x: not (x['before'] and core.is_ok(x['before']) and not (x['after'] and core.is_ok(x['after']))))      # (the lost matches first: the list is cut)
                ch = ['%s %s' % (short(x['func']), x['after'] if x['before'] == x['after'] else '%s->%s' % (x['before'] or '-', x['after'] or '-')) for x in oth[:4]]
                tail += '   also changed: ' + ', '.join(ch) + (' (+%d)' % (len(r['other']) - 4) if len(r['other']) > 4 else '')
            bc = r.get('bytes_changed') or []
            if bc:                                         # the grade and the size of the baseline, other bytes: said by name - `same` is the distance to the original, not the code
                one = lambda x: '%s%s%s' % (short(x['func']), _clone_sfx(x['func'], short(x['func'])), ' %d B' % x['bytes'] if x.get('bytes') else (' (relocations)' if x.get('bytes') == 0 else ''))
                tail += '   bytes-changed: %s%s - the grade and the size of the baseline, other code bytes' % (', '.join(one(x) for x in sorted(bc, key=lambda x: not x['watched'])[:5]), ' (+%d)' % (len(bc) - 5) if len(bc) > 5 else '')
            if r.get('file_scope') and not r.get('edited'): tail += '   (file-scope edit)'
            tail += lback
        for n in r.get('optnote') or (): tail += '   ! compiler: %s' % n
        if r.get('types') and r['judge'] in ('match', 'better', 'mixed', 'suspect'): tail += '   {%s}' % _fmt_types(r['types'])
        if 'full' in r: tail += '   [full build: %s]' % _fmt_full(r['full'])
        if r.get('exec'): tail += '   ' + _fmt_exec(r['exec'])              # (--exec: the watched functions run in the linked file of the variant against the original)
        L.append('  %-*s %-9s %s' % (wn, r['name'], r['judge'], tail))
        if named:
            every = bool(res.get('rows_all'))                     # (--rows-all: also the functions whose rows are the baseline's)
            L += [x for s in W for x in _row_lines(short, s, r['funcs'][s], False, None if every else B['funcs'][s]) + _scope_lines(short, s, r['funcs'][s], B['funcs'][s]) + _frame_lines(short, s, r['funcs'][s], B['funcs'][s])]
            same = [short(s) for s in W if not every and rows_as_base(r['funcs'].get(s), B['funcs'].get(s))]
            if same and len(W) > 1: L.append('      (rows as in the baseline, not repeated: %s%s)' % (', '.join(same[:6]), ' +%d' % (len(same) - 6) if len(same) > 6 else ''))
        elif r.get('funcs') and not r.get('same_as') and r['judge'] not in ('no-change',): L += [x for s in W for x in _scope_brief(short, s, r['funcs'].get(s), B['funcs'][s])]
    lk = res.get('linked') or {}
    if lk:                                                   # (--keep-linked: the linked files, for `recoder exec`)
        L.append('linked files kept (run functions of one against the original: recoder exec %s --rebuilt <file> <function...>):' % res.get('exec_unit', '<build unit>'))
        wl = max(len(k) for k in lk)
        L += ['  %-*s %s' % (wl, k, p) for k, p in lk.items()]
    c = res['counts']; order = sorted(c, key=lambda k: RANK.get(k, 9))
    L.append('%s  (%d job(s)%s)' % (' / '.join('%s %d' % (k, c[k]) for k in order) or 'no variants', res['jobs'],
                                    ', variants kept in %s%s' % (res['kept'], ' (the current sources: %s/)' % BASE_DIR if res.get('kept_base') else '') if res.get('kept') else ''))
    return L

def pick_only(only, names, taken=()):
    """--only -> the variants it names, in the order of the specification: `only` = the values of the option (it may be given
    several times; each a comma separated list), a value that is no name of a variant and holds `*`, `?` or `[` is a pattern
    over the names (fnmatch: `num_*`, `g[12]?`). A name that fits nothing is kept as it is (the run says which names the
    specification has). None when the option was not given."""
    import fnmatch
    if not only: return None
    pats = [x for v in ([only] if isinstance(only, str) else only) for x in v.split(',') if x]; every = list(names) + [n for n in taken if n not in names]; out = []
    for p in pats:
        hit = [p] if p in every else ([n for n in every if fnmatch.fnmatchcase(n, p)] if any(c in p for c in '*?[') else [])
        for n in hit or [p]:
            if n not in out: out.append(n)
    return sorted(out, key=lambda n: every.index(n) if n in every else len(every))

TSV = ('variant', 'judge', 'same_as', 'cu', 'dcu', 'function', 'grade', 'd', 'bt', 'osize', 'rsize', 'rows', 'scopes', 'num', 'drows', 'dline', 'dscopes', 'link', 'sha256', 'why')

def tsv(res):
    """The result as tab separated lines with the same columns on every line (TSV, the first line names them): one line per
    variant and watched function - a variant without watched functions one line -, the baseline first as `(base)`. A cell
    that does not apply is `-`: a function that matches has d 0 and bt 0, the sizes are always there. What the text table
    says in words (also changed, lost matches, the order of the functions, exec) is in --json.
      variant judge same_as cu(matches/functions per CU) dcu function grade d bt osize rsize rows scopes num drows dline dscopes
      link(= | AWAY | changed | IDENTICAL | error | -) sha256(of the linked file) why(a variant that does not fit or compile)"""
    t = res['target']; W = res['watched']; short = lambda s: core.src_name(t, s); B = res['base']; L = ['\t'.join(TSV)]
    v = lambda x: '-' if x is None or x == '' else str(x).replace('\t', ' ').replace('\n', ' ')
    cu = lambda d: ' '.join('%d/%d' % tuple(x) for x in (d or {}).values())
    def link(r):
        lk = r.get('link')
        if not lk: return '-', '-'
        if 'error' in lk: return 'error', '-'
        if lk.get('identical'): return 'IDENTICAL', lk.get('sha')
        if r.get('link_away'): return 'AWAY', lk.get('sha')
        return ('changed' if lk.get('changed') else '='), lk.get('sha')
    def lines(name, r, base=False):
        fs = r.get('funcs') or {}; lk, sha = link(r); out = []
        head = [name, 'base' if base else r.get('judge'), r.get('same_as'), cu(r.get('cu')), None if base else r.get('dcu')]
        tail = [r.get('num'), None if base else r.get('drows'), None if base else r.get('dline'), None if base else r.get('dscopes'), lk, sha, r.get('why')]
        for s in (W if fs else [None]):
            c = fs.get(s) if s is not None else None
            if c is None: cell = [short(s) if s is not None else None] + ['(gone)' if (s is not None and fs) else None] + [None] * 6
            else:
                ok = core.is_ok(c['state'])
                cell = [short(s), c['state'], 0 if ok else c.get('d'), 0 if ok else c.get('bt'), c.get('osize'), c.get('rsize'), c.get('rows') or 0, c.get('scopes') or 0]
                cell = cell[:8]
            out.append('\t'.join(v(x) for x in head + cell + tail))
        return out
    L += lines('(base)', B, True)
    for r in ([res['with_base']] if res.get('with_base') else []) + list(res['variants']): L += lines(r['name'], r)
    return L

def _short_move(short, x):
    """`symbol +by` of an order figure with the name of the function as the source has it."""
    n, _, by = x.rpartition(' ')
    return '%s %s' % (short(n), by) if n else x

def _place_tail(r, B, short):
    """What a variant does to where things stand against the original, for its line: `   order 5→0` - the functions the
    compiled CUs emit at another place among the others than the original has them - and `   dies 0→2 (memcpy -12, ...)` -
    the entries of .debug_info out of place (the abstract instances of inlined functions); a figure that stays is said
    only when the order itself is another one (`dies 2 (another order: ...)`). `   names 0→1 (buf.12 -> buf.13)`: the numbered
    local symbols whose name is not the original's, and for a variant that has the code and the rows of an earlier one and
    differs from it in num, order or those names: `[the code and the rows of <name> - ...]` (it is no `= <name>`)."""
    s = ''
    if r.get('ord') is not None and B.get('ord') is not None and r.get('dord'):
        s += '   order %d→%d%s' % (B['ord'], r['ord'], ' (%s%s)' % (', '.join(_short_move(short, x) for x in r.get('ord_first', [])[:3]), ' ...' if r['ord'] > 3 else '') if r['ord'] else '')
    if r.get('dies') is not None and B.get('dies') is not None and (r.get('ddies') or r.get('dieschg')):
        nm = ' (%s%s)' % (', '.join(r.get('dies_first', [])[:3]), ' ...' if r['dies'] > 3 else '') if r['dies'] else ''
        s += '   dies %d→%d%s' % (B['dies'], r['dies'], nm) if r.get('ddies') else '   dies %d, in another order than the baseline%s' % (r['dies'], nm)
    if r.get('attrs') is not None and B.get('attrs') is not None and (r.get('dattrs') or r.get('attrchg')):      # attributes of entries of .debug_info that are not the original's: said when the count or the rows change
        nm = ' (%s%s)' % (', '.join(r.get('attrs_first', [])[:3]), ' ...' if r['attrs'] > 3 else '') if r['attrs'] else ''
        s += '   attrs %d→%d%s' % (B['attrs'], r['attrs'], nm) if r.get('dattrs') else '   attrs %d, other ones than in the baseline%s' % (r['attrs'], nm)
    if r.get('names') is not None and B.get('names') is not None and (r.get('dnames') or r.get('near')):      # numbered symbols whose name is not the original's: said when the count changes, and for a variant that is an earlier one but for them
        s += '   names %d→%d%s' % (B['names'], r['names'], ' (%s%s)' % (', '.join(r.get('names_first', [])[:3]), ' ...' if r['names'] > 3 else '') if r['names'] else '')
    if r.get('near'): s += '   [the code and the rows of %s - another num, order of the functions or numbered symbol names: not the same variant]' % r['near']
    return s

def _fmt_exec(x):
    """What `--exec` found for one linked file -> 'exec: ...' (the functions that differ with their worlds, or that none does)."""
    if x.get('error'): return 'exec: not run (%s)' % ' '.join(str(x['error']).split())[:120]
    fs = x.get('funcs') or []; d = [f for f in fs if f['verdict'] == 'DIFFERS']; nc = [f for f in fs if f['verdict'] not in ('DIFFERS', 'no difference')]
    w = max([f.get('worlds') or 0 for f in fs] + [0]); lim = [f for f in fs if f.get('limit')]
    if d: s = 'EXEC DIFFERS: ' + ', '.join('%s %d of %d worlds' % (f['name'][:32], f['differ'], f['worlds']) for f in d[:4]) + (' +%d' % (len(d) - 4) if len(d) > 4 else '') + \
              ('' if x.get('new') is None else ' (not in the baseline: %s)' % ', '.join(n[:32] for n in x['new'][:4]) if x['new'] else ' (as the baseline)')
    else: s = 'exec: no difference in %d function(s), %d worlds' % (len(fs) - len(nc), w)
    if lim:                                               # a run that ended before its worlds: the time limit per function (the one bound that does) - said with the count
        s += ' [%s: the time limit of %d s per function ended the run before its worlds - --exec-time S, 0 = no limit]' % (', '.join('%s %d of %d worlds' % (f['name'][:32], f['limit']['worlds'], f['limit']['asked']) for f in lim[:4]) + (' +%d' % (len(lim) - 4) if len(lim) > 4 else ''), lim[0]['limit']['sec'])
    if nc: s += '; not compared: ' + ', '.join('%s (%s)' % (f['name'][:32], f['verdict']) for f in nc[:4])
    cv = exec_cover(fs)
    if cv: s += '; ' + cv
    if any(f.get('weak') for f in fs): s += ' [weak coverage: %s]' % ', '.join(f['name'][:32] for f in fs if f.get('weak'))[:120]
    return s

def exec_cover(fs, show=4):
    """The coverage of an `--exec` run, per function: the share of the instructions some world ran - original and rebuild - and,
    where the edit (the variant) changes the code of the function, how many of the instructions it changes were run (`THE EDIT
    WAS NOT RUN` when none was: no difference found says nothing about the edit then). '' when the rows carry no figures."""
    out = []
    for f in fs[:show]:
        c = f.get('cov')
        if not c: continue
        pc = lambda x: '%d/%d (%d%%)' % (x[0], x[1], 100 * x[0] // max(x[1], 1))
        t = '%s original %s rebuilt %s' % (f['name'][:32], pc(c['orig']), pc(c['rebuilt']))
        e = f.get('edit')
        if e is not None:
            if not e['changed'] and not e['gone']: t += ', the edit changes no instruction of it'
            elif not e['changed']: t += ', the edit only takes instructions away (%d place(s))' % e['gone']
            else:
                t += ', the edit changes %d instruction(s): %d reached' % (e['changed'], e['reached'])
                if e['reached'] == 0: t += ' - THE EDIT WAS NOT RUN'
                elif e['missed']: t += ' (not reached: %s%s)' % (' '.join(e['missed'][:5]), ' ...' if e['changed'] - e['reached'] > 5 else '')
        out.append(t)
    if not out: return ''
    return 'coverage (instructions run / all): ' + '; '.join(out) + (' ... +%d function(s)' % (len(fs) - show) if len(fs) > show else '')

def _fmt_full(f):
    if 'error' in f: return 'error %s' % f['error'][:80]
    return 'match %s line %s num %s size %s%s' % (f['match'], f['line'], f['numgap'], f['size'], ' IDENTICAL' if f.get('identical') else '')
