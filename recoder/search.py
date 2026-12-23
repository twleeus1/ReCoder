"""The runner: generate variants -> compile and score the CU in copies (parallel, hash cache) -> improvement candidates and beam combinations. The real src is never touched."""
import os, re, sys, json, time, hashlib, shutil, subprocess
from concurrent.futures import ProcessPoolExecutor, as_completed
from concurrent.futures.process import BrokenProcessPool
from . import core
from .core import TARGETS, SP, P, db, now
from . import patterns as PT

# ---------------------------------------------------------------- applying text
LEGACY_GUESS = '\ucd94\uc815'            # state value written by early versions (kept readable)

def read_src(t, srcdir=None):
    d = srcdir or core.srcroot(t)
    return {f: open(d + '/' + f).read() for f, _ in core.src_files(t, srcdir)}

def make_ctx(t, fn, files):
    name = core.src_name(t, fn)
    for f in sorted(files, key=lambda f: (f.replace('.src', '').endswith('.h'), f)):
        L = files[f].split('\n'); r = core.find_func(L, name)
        if r:
            is_cpp = core.cu_of_src(t, f) is None or TARGETS[t]['cus'].get(core.cu_of_src(t, f), '').endswith('.cpp')
            return PT.Ctx(t, fn, name, f, L, r[0], r[1], files, is_cpp)
    return None

def apply_variant(t, files, ctx, v):
    """A new dict with one variant applied to files (file name -> text); the whole dict, not only the changed files."""
    F = dict(files)
    own = ctx.all
    if v.lines is not None:
        own = own[:ctx.a] + v.lines + own[ctx.b + 1:]
    new_b = ctx.a + (len(v.lines) if v.lines is not None else ctx.b - ctx.a + 1) - 1
    F[ctx.fname] = '\n'.join(own)
    for f, cal, G in v.other:
        L = F[f].split('\n'); r = core.find_func(L, cal)
        if not r: raise ValueError('other func not found')
        L = L[:r[0]] + G + L[r[1] + 1:]; F[f] = '\n'.join(L)
        if f == ctx.fname:   # same file: locate the wanted function again
            rr = core.find_func(L, ctx.name); ctx_a, new_b = rr if rr else (ctx.a, new_b)
    for rx, rep in v.gsubs:
        for f in F:
            if f == ctx.fname:
                L = F[f].split('\n'); r = core.find_func(L, ctx.name) or (ctx.a, new_b)
                pre = re.sub(rx, rep, '\n'.join(L[:r[0]])); post = re.sub(rx, rep, '\n'.join(L[r[1] + 1:]))
                F[f] = '\n'.join([x for x in (pre, '\n'.join(L[r[0]:r[1] + 1]), post)])
            else:
                F[f] = re.sub(rx, rep, F[f])
    return F

def diff_files(base, F): return {f: s for f, s in F.items() if base.get(f) != s}

def jhash(t, cu, mods, extra=''):
    h = hashlib.sha1(('%s|%s|%s|' % (t, cu, extra)).encode())
    for f in sorted(mods): h.update(f.encode()); h.update(mods[f].encode('utf-8', 'surrogateescape'))      # (bytes of a source that are no text travel as surrogates - variants.read_sources)
    return h.hexdigest()[:16]

# ---------------------------------------------------------------- evaluation (worker process)
def evaluate(job):
    """job = (t, cu, mods, fns, extra, base[, 'lint' | 'code']) -> result dict (cached). With the seventh item 'lint' the result also carries
    the semantic state of the compiled CU (res['lint'] = lint.state: lint items per function that does not match); with 'code' the state of
    the code itself (res['code'] = core.code_state: digests of what the object loads, per function) and res['linedist'] (rows of the line
    table that differ, per function whose code matches) - what line_judge reads - and, where the target has line tables, the rows of
    every function as the apply path counts them (core._linestate sig): res['rowsig'] = {function: [rows, rows by which its row
    multiset - line, discriminator, `!` - differs from the original's, digest of the row list]} and for the wanted functions
    res['rowbag'] = {function: dict(bag = the multiset, missing / surplus = the rows the original has more of / fewer of, by name)},
    and where the things of the CU stand against the original (place_state): res['ordgap'] = [functions emitted at another place
    among the others, their names], res['dies'] = the entries of .debug_info out of place (dies.state).
    Each is cached under a key of its own.
    Where the original has debug information for functions every result carries the scope trees too (core.scope_state): res['scopes'] =
    {function: [calls, blocks, extents, decls, kinds, digest]} for the functions whose inlined call sites (DW_AT_call_line), lexical
    blocks, declaration lines or extents differ from the original's, res['scoped'] = the lines that name the differences of the
    wanted functions.
    An eighth item names a file the compiled object is copied to (`recoder variants --keep`), together with whatever else the compiler
    wrote next to it (dump files of the extra options) and, when it said something, its output as <CU>.log: the CU is compiled again
    when the result is cached and that file, or the note of what it was compiled from (keep_stamp), is not there or another one."""
    t, cu, mods, fns, extra, base = job[:6]; sem = len(job) > 6 and job[6] == 'lint'; cod = len(job) > 6 and job[6] == 'code'
    keep = job[7] if len(job) > 7 else None
    from . import fcmp
    nv = '|ord%d' % core.ORDER_VERSION if core.feat(t, 'numgap') == 'order' else ''     # (a target whose num is the function order: a result counted the old way is not taken)
    h = jhash(t, cu, mods, extra + '|' + ','.join(fns) + '|' + os.path.basename(base) + '|fcmp%d' % fcmp.VERSION + nv)   # a new comparer version invalidates the cache
    if sem:
        from . import lint; h = jhash(t, cu, mods, extra + '|' + ','.join(fns) + '|' + os.path.basename(base) + '|fcmp%d|lint%d' % (fcmp.VERSION, lint.VERSION) + nv)
    if cod: h = jhash(t, cu, mods, extra + '|' + ','.join(fns) + '|' + os.path.basename(base) + '|fcmp%d|code%d' % (fcmp.VERSION, core.CODE_VERSION) + nv)
    c = core.db().execute('select result from cache where hash=?', (h,)).fetchone()
    if c and not (keep and not kept_is(keep, h)):
        r = json.loads(c[0])
        rows_ok = not core.feat(t, 'lines') or (r.get('rowsv') == core.ROWS_VERSION and (not cod or 'rowsig' in r))
        if 'error' in r or (rows_ok and (r.get('scopesv') == core._scopes.VERSION or not core.scopes_on(t))): r['cached'] = True; return h, r
        # (a result stored before the line rows or the scope trees were kept, or with another form of them: scored again and stored under the same key)
    w = '%s/work/%s/v_%s_%d' % (SP, t, h, os.getpid())
    shutil.rmtree(w, ignore_errors=True)
    subprocess.run(['cp', '-al', base, w], check=True)
    err = None
    for f, s in mods.items():
        p = w + '/src/' + f
        if os.path.lexists(p): os.unlink(p)
        with open(p, 'w', errors='surrogateescape', newline='') as fh: fh.write(s)
        dst = dict(core.src_files(t, w + '/src')).get(f)
        if dst: err = err or core.gen_one(t, p, w + '/' + dst, f)
    if err: r = dict(error='gen: ' + err)
    else:
        if os.path.lexists(w + '/out'): shutil.rmtree(w + '/out')
        o, e = core.compile_cu(t, w, cu, extra)
        if keep: keep_products(t, w, o, e, keep, h)
        if e: r = dict(error='cc: ' + e)
        else:
            said = option_notes(getattr(core.tc(t), 'last_output', '') or '') if extra else []
            s = core.score(t, o, cu, fns, rowsig=cod)
            r = dict(match=s['match'], total=s['total'], numgap=s['numgap'], line=len(s['linebad']),
                     linebad=s['linebad'], rows=s['rows'], rowsv=core.ROWS_VERSION, fdiff=s['fdiff'], exact=s['exact'], align=s['align'], notes=s['notes'],
                     funcs={k: v for k, v in s['funcs'].items()})
            if 'weak' in s: r['weak'] = s['weak']
            if core.scopes_on(t):
                r['scopesv'] = core._scopes.VERSION
                if 'scopes' in s: r['scopes'] = s['scopes']; r['scoped'] = s['scoped']
            if sem:
                try: r['lint'] = lint.state(core.orig(t), o)
                except Exception as ex: r['lint_error'] = repr(ex)[:200]
            if cod:
                r['code'] = core.code_state(o, obj=True); r['linedist'] = s['linedist']; r.update(row_state(s, fns))      # (obj: the digest of the whole object - what build_seen asks where the code says nothing)
                r.update(place_state(t, o, cu))                              # where things stand against the original: the order of the functions, of the entries of .debug_info
                try:
                    from . import signs
                    sg = signs.state(core.orig(t), o, s.get('fpick') or {})           # the sign-sensitive instructions of the wanted functions, original and rebuild
                    if sg is not None: r['signs'] = sg
                except Exception as ex: r['signs_error'] = repr(ex)[:200]
                try:
                    from . import frames
                    fr = frames.state(core.orig(t), o, s.get('fpick') or {})         # the stack frame of the wanted functions against the original's: size, slots that pair with another offset
                    if fr is not None: r['frames'] = fr
                except Exception as ex: r['frames_error'] = repr(ex)[:200]
            if said: r['optnote'] = said
            fcmp.forget(o); core._scopes.forget(o)           # (the object goes with the work copy: a worker does not keep hundreds of them loaded)
    if not os.environ.get('RECODER_KEEP'): shutil.rmtree(w, ignore_errors=True)
    con = core.db()                      # the connection of this worker process (core.db opens one per process)
    for _ in range(5):
        try: con.execute('insert or replace into cache values(?,?)', (h, json.dumps(r))); con.commit(); break
        except Exception:
            try: con.rollback()
            except Exception: pass
            time.sleep(0.5)
    return h, r

def place_state(t, o, cu):
    """Where the things of a compiled CU stand against the original, beyond what its functions hold -> dict(
    ordgap = [functions the object emits at another place among the others than they stand in the original (layout.order_obj),
              the first of them as `name +by`] - None for a target whose num already is that count (numgap = 'order'),
    dies = dies.state of the object against the unit of the original with its name: the entries directly below the unit of
           .debug_info that stand at another place - the abstract instances of inlined functions come in the order the compiler
           first inlines them, which changes with the order the early passes take the functions in - None without debug
           information),
    numsig = digest of the names of the numbered local symbols of the object (tools.numsyms.numbered) - two variants with the
           same code and other numbers are not the same variant: `recoder variants` keeps them apart,
    numnames = [numbered local symbols of the object whose name is not the original's, the first of them as `original -> object`]
           (tools.numsyms.name_diff_obj; None: no FILE symbols to pair by) - a count the gap measure `num` does not have: every
           number of a unit shifted alike leaves the gaps as they are).
    What an edit in one function does to these shows in no function's bytes."""
    out = dict(ordgap=None, dies=None, numsig=None, numnames=None)
    try:                                                          # the numbered local symbols of the object by name (`CSWTCH.N`, static locals, clones), as a digest - and those whose name is not the original's
        out['numsig'] = hashlib.sha1(repr(core._numsyms.numbered(o)).encode()).hexdigest()[:10]
        nd = core._numsyms.name_diff_obj(core.orig(t), o)
        if nd is not None: out['numnames'] = [len(nd), ['%s -> %s' % (a or '-', b or '-') for a, b in nd[:6]]]
    except Exception: pass
    if core.feat(t, 'numgap') != 'order':
        try:
            from . import layout
            od = layout.order_obj(core.orig(t), o); out['ordgap'] = [len(od['moved']), ['%s %+d' % (m['func'], m['by']) for m in od['moved'][:6]]]
        except Exception: pass
    try:
        from . import dies
        out['dies'] = dies.state(core.orig(t), o)
    except Exception: pass
    return out

def row_state(s, fns=()):
    """The rows of every function of a scored CU (core.score with rowsig=True) as a compile result keeps them -> dict(rowsig = {function:
    [rows, rows by which its row multiset (line, discriminator, statement flag) differs from the original's, digest of its row
    list]}, rowbag = {function: dict(bag, missing[], surplus[][, places])} for the functions fns - the multiset itself and, by name, the rows the
    original has more of / fewer of; places (core.row_places) = for a function whose code matches the rows that stand at another
    offset than in the original, original against rebuild). {} for a target without line tables."""
    from . import fcmp
    sg = s.get('rowsig')
    if sg is None: return {}
    want = {fcmp.nclone(x) for x in fns}
    return dict(rowsig={f: [v['n'], v['dist'], v['dig']] for f, v in sg.items()},
                rowbag={f: dict(dict(bag=v['bag'], missing=core.bag_less(v['obag'], v['bag']), surplus=core.bag_less(v['bag'], v['obag'])), **({'places': v['places']} if v.get('places') else {})) for f, v in sg.items() if fcmp.nclone(f) in want})

DUMP_NAME = re.compile(r'\.\d{3}[tri]\.[\w-]+$')       # a dump file of GCC: <source>.<pass number><t | r | i>.<pass>

def keep_stamp(keep): return '%s/.%s.key' % (os.path.dirname(keep), os.path.basename(keep))

def kept_is(keep, h):
    """Is the object kept at `keep` the one of job hash h (keep_products wrote the hash next to it)? A directory of kept variants that
    is used again holds the objects of whatever was compiled under the same names before."""
    try: return os.path.exists(keep) and open(keep_stamp(keep)).read().strip() == h
    except OSError: return False

def keep_products(t, w, o, err, keep, h):
    """Leave what a compile in work directory w made in the directory of `keep`: the object (as `keep`), every other file the compiler
    wrote into its output directory (the dump files of -fdump-... / -d... options: GCC puts them next to the object) under its own
    name, and the output of the compiler (-fopt-info, -Q, warnings, the errors of a compile that failed) as <object name>.log when
    there is any. Files left there by an earlier compile of the same CU (other dumps, a log) are removed first."""
    d = os.path.dirname(keep); stem = os.path.basename(keep)[:-2] if keep.endswith('.o') else os.path.basename(keep); os.makedirs(d, exist_ok=True)
    try: old = open(keep_stamp(keep) + '.files').read().split('\n')
    except OSError: old = []
    for f in old + [os.path.basename(keep), stem + '.log']:
        if f and os.sep not in f and os.path.isfile(d + '/' + f): os.unlink(d + '/' + f)
    made = []; od = os.path.dirname(o) if o else w + '/out'
    if o and os.path.exists(o): shutil.copyfile(o, keep)
    for f in sorted(os.listdir(od)) if os.path.isdir(od) else ():
        p = od + '/' + f
        if not os.path.isfile(p) or (o and os.path.abspath(p) == os.path.abspath(o)) or f.endswith('.o'): continue
        shutil.copyfile(p, d + '/' + f); made.append(f)
    for f in sorted(os.listdir(w)):                         # (a compiler that names its dumps after the source alone writes them where it runs: new files there that are named like a dump)
        p = w + '/' + f
        if DUMP_NAME.search(f) and os.path.isfile(p) and not os.path.islink(p) and os.stat(p).st_nlink == 1 and f not in made: shutil.copyfile(p, d + '/' + f); made.append(f)
    said = core.tc(t).last_output if hasattr(core.tc(t), 'last_output') else ''
    if err and not said: said = err
    if said and said.strip():
        with open('%s/%s.log' % (d, stem), 'w', errors='replace') as fh: fh.write(said)
    with open(keep_stamp(keep) + '.files', 'w') as fh: fh.write('\n'.join(made))
    with open(keep_stamp(keep), 'w') as fh: fh.write(h)
    return made

OPTION_NOTE = re.compile(r'(?i)(unrecogni[sz]ed|unknown|ignoring|invalid|not supported|no such)\b.*\b(option|argument|parameter|param|switch|pass|dump)|command[- ]line')
def option_notes(said, n=2):
    """What a compiler that did compile said about its options -> the first n such lines ('warning: ignoring unknown option ...'):
    extra options that are not taken leave a compile that looks like every other one, and the dump files they were given for are
    not there."""
    out = []
    for l in said.splitlines():
        l = l.strip()
        if l and OPTION_NOTE.search(l) and l not in out: out.append(l[:200])
    return out[:n]

POOL_ROUNDS = 3         # how often the jobs a dead worker left behind are given to a new, smaller pool before each runs alone
class PoolError(RuntimeError): pass

def pool(jobs, J, fn=None, out=None, tick=None):
    """Run the jobs in J worker processes -> their results in the order of the jobs. A worker that dies (killed for memory, a crash of
    the interpreter) breaks the whole pool of the standard library: the jobs that have no result yet are then run again in a new
    pool with half the workers (POOL_ROUNDS times), at last one by one, each in a process of its own - so one job that kills its
    worker costs its own result only: (None, dict(error='worker died ...')) for the compile jobs of evaluate. Results that were
    finished are kept (and cached by evaluate), nothing is compiled twice. An exception a job raises is passed on as it is.
    tick(index of the job, its result): called in this process each time a job is finished (progress lines)."""
    if not jobs: return []
    fn = fn or evaluate; say = out or (lambda s: print(s, file=sys.stderr))
    core.toolchain.containers.ensure()                   # (before the workers are made: they name their containers in the session of this process, which removes what is left of it)
    res = [None] * len(jobs); todo = list(range(len(jobs))); done = set(); j = max(1, J); rounds = 0
    while todo:
        alone = rounds >= POOL_ROUNDS
        batches = [[i] for i in todo] if alone else [todo]
        left = []
        for batch in batches:
            try:
                with ProcessPoolExecutor(1 if alone else min(j, len(batch))) as ex:
                    futs = {ex.submit(fn, jobs[i]): i for i in batch}
                    for f in as_completed(futs):
                        i = futs[f]
                        try: res[i] = f.result(); done.add(i)
                        except BrokenProcessPool: continue
                        if tick:
                            try: tick(i, res[i])
                            except Exception: pass
            except BrokenProcessPool: pass
            dead = [i for i in batch if i not in done]
            if alone:
                for i in dead: res[i] = (None, dict(error='worker died: the process that ran this job was killed (out of memory?) - also when it ran alone')); done.add(i)
            else: left += dead
        if left:
            rounds += 1; j = max(1, j // 2)
            say('  ! a worker process died (killed - out of memory?): %d of %d job(s) have no result; running them again %s' % (
                len(left), len(jobs), 'one by one' if rounds >= POOL_ROUNDS else 'with %d worker(s)' % j))
        todo = left
    return res

# ---------------------------------------------------------------- baseline and the functions table
_OCU = {}
def orig_cu_funcs(t):
    """Original ELF: CU file name -> set of function symbols (from .debug_aranges)."""
    if t in _OCU: return _OCU[t]
    if not core.feat(t, 'dwarf'): _OCU[t] = {}; return {}        # no debug information in the original: functions missing per CU are estimated by status from the address range
    from elftools.elf.elffile import ELFFile
    f = open(core.orig(t), 'rb'); e = ELFFile(f); dw = e.get_dwarf_info()
    ar = dw.get_aranges(); names = {}
    for cu in dw.iter_CUs():
        n = cu.get_top_DIE().attributes.get('DW_AT_name')
        if n: names[cu.cu_offset] = os.path.basename(n.value.decode())
    st = e.get_section_by_name('.symtab'); r = {}
    for s in st.iter_symbols():
        if s['st_info']['type'] != 'STT_FUNC' or not s['st_size']: continue
        off = ar.cu_offset_at_addr(s['st_value'] & ~1)
        if off in names: r.setdefault(names[off], set()).add(s.name)
    _OCU[t] = r; f.close(); return r

def norm(n): return re.sub(r'\.(constprop|part|isra)\.\d+', r'.\1', n)

def _cnum(sym):
    """Clone numbers of a symbol: 'f.isra.3.constprop.12' -> (3, 12)."""
    return tuple(int(x) for x in re.findall(r'\.(?:constprop|part|isra)\.(\d+)', sym))

def relink(old, new):
    """{symbol of `old`: the symbol of `new` that names the same function} for two sets of function symbols of one CU (the functions
    table of the last scan and the current compile; a baseline and a candidate). A clone number (.constprop.N, .part.N, .isra.N)
    counts the clones the compiler made before, so it moves when another function changes. Symbols that differ in these numbers
    only are paired in the order of their numbers (the clones of one function keep their order); when their count differs, equal
    names first and then the single one left on each side. A symbol without a counterpart is left out."""
    g = {}
    for i, names in enumerate((old, new)):
        for x in names: g.setdefault(norm(x), ([], []))[i].append(x)
    out = {}
    for a, b in g.values():
        a = sorted(set(a), key=lambda x: (_cnum(x), x)); b = sorted(set(b), key=lambda x: (_cnum(x), x))
        if len(a) == len(b): out.update(zip(a, b)); continue
        ra = [x for x in a if x not in b]; rb = [x for x in b if x not in a]
        out.update((x, x) for x in a if x in b)
        if len(ra) == len(rb) == 1: out[ra[0]] = rb[0]
    return out

def verdict_in(r, fn, b=None):
    """(symbol, verdict) of function fn in the compile result r, or (None, None). fn is a symbol of the functions table or of the
    baseline b: the clone number in it may be another one in r (the table is as old as the last scan, and a candidate can move the
    numbers itself), so the symbol is looked up through relink."""
    fs = r.get('funcs') or {}; bf = (b or {}).get('funcs') or {}
    k = relink(bf if fn in bf else [fn], fs).get(fn)
    return (k, fs[k][2]) if k is not None else (None, None)

def baseline(t, cus=None, J=8, store=True):
    base = core.base_dir(t); cus = cus or list(TARGETS[t]['cus'])
    res = pool([(t, cu, {}, (), '', base) for cu in cus], J)
    out = {}
    oc = orig_cu_funcs(t)
    for cu, (h, r) in zip(cus, res):
        if 'error' in r: print('baseline %s %s: %s' % (t, cu, r['error'])); continue
        out[cu] = r
    if core.feat(t, 'weakpass', False):
        # weak symbols (the linker keeps one copy): when the copy of another CU matches the original, the mismatch of this CU is a 'foreign copy' (same rule as status.grade)
        okw = {k for r in out.values() for k, v in r['funcs'].items() if core.is_ok(v[2])}
        for cu, r in out.items():
            for k in r.get('weak', ()):
                v = r['funcs'].get(k)
                if v and v[2] == 'DIFF' and k in okw: r['funcs'][k] = (v[0], v[1], 'FOREIGN'); r['total'] -= 1
    RANK = {'match': 5, 'guess': 5, LEGACY_GUESS: 5, 'align': 4, 'renum': 3, 'diff': 2, 'foreign': 1}; best = {}; wp = core.feat(t, 'weakpass', False)
    for cu in [c for c in cus if c in out]:
        r = out[cu]
        if not store: continue
        con = db(); src = TARGETS[t]['cus'][cu].split('/')[-1]
        have = {norm(k) for k in r['funcs']}
        for k, v in r['funcs'].items():
            st = {'MATCH': 'match', 'ALIGN': 'align', 'RENUM': 'renum', 'FOREIGN': 'foreign'}.get(v[2], 'diff')
            old = con.execute('select state, note from functions where target=? and func=?', (t, k)).fetchone()
            if old and old[0] in ('guess', LEGACY_GUESS) and st == 'match': st = 'guess'
            if wp:                                           # the same name in several CUs (weak symbol): keep the best verdict seen in this scan
                if RANK.get(st, 0) <= best.get(k, 0): continue
                best[k] = RANK.get(st, 0)
            note = old[1] if old else None; auto = ('alignment only', 'clone number differs', '\uc815\ub82c\ub9cc \ub2e4\ub984', '\ud074\ub860 \ubc88\ud638 \ub2e4\ub984')     # automatic notes (cause of align, renum) are refreshed, hand-written notes kept
            if not note or note.startswith(auto): note = (r.get('notes') or {}).get(k) if st in ('align', 'renum', 'diff') else None
            con.execute('insert into functions(target,cu,func,base,state,osize,rsize,diff,note,updated) values(?,?,?,?,?,?,?,?,?,?) '
                        'on conflict(target,func) do update set cu=excluded.cu, base=excluded.base, state=excluded.state, osize=excluded.osize, '
                        'rsize=excluded.rsize, diff=excluded.diff, note=excluded.note, updated=excluded.updated',
                        (t, cu, k, core.src_name(t, k), st, v[0], v[1], None, note, now()))
        for k in sorted(oc.get(src, ())):
            if norm(k) not in have and not k.startswith(('__', '_GLOBAL_')) and '.' not in k.replace('.part', '').replace('.constprop', '').replace('.isra', ''):
                con.execute('insert into functions(target,cu,func,base,state,updated) values(?,?,?,?,?,?) on conflict(target,func) '
                            'do update set state=excluded.state, updated=excluded.updated', (t, cu, k, core.base_name(k), 'missing', now()))
        # remove old entries that are not in this baseline (changed symbol numbers and the like)
        keep = set(r['funcs']) | {k for k in oc.get(src, ()) if norm(k) not in have}
        for k, st0 in con.execute('select func, state from functions where target=? and cu=?', (t, cu)).fetchall():
            if wp and (k in best or st0 in ('foreign', 'missing')): continue      # rows recorded from another CU or managed by prov (foreign copies, target-level missing)
            if k not in keep: con.execute('delete from functions where target=? and func=?', (t, k))
        con.commit()
    return out

def fill_diff_lines(t, J=8):
    """Refresh the diff line counts of the functions table - mismatching functions only."""
    base = core.base_dir(t); con = db(); jobs = []
    for cu in TARGETS[t]['cus']:
        fns = tuple(r[0] for r in con.execute("select func from functions where target=? and cu=? and state='diff'", (t, cu)))
        if fns: jobs.append((t, cu, {}, fns, '', base))
    for h, r in pool(jobs, J):
        for fn, v in r.get('fdiff', {}).items():
            con.execute('update functions set diff=?, osize=?, rsize=? where target=? and func=?', (v[2], v[0], v[1], t, fn))
    con.commit()

# ---------------------------------------------------------------- search
def key(r, fn):
    """(rank of a compile result - larger is better, diff lines of function fn). The rank: CU matches, diff of fn, numbered-symbol gaps,
    functions with a line-table difference, the line rows that differ from the original over all functions (row_dist) and last the
    entries of the scope trees that do (scope_dist: inlined call sites, lexical blocks)."""
    fd = r.get('fdiff', {}).get(fn); d = fd[2] if fd else 10 ** 6
    return (r['match'], -d, -r['numgap'], -r['line'], -row_dist(r), -(scope_dist(r) or 0)), d

def scope_dist(r):
    """Entries of the scope trees of a compile result that differ from the original (inlined call sites, lexical blocks, declaration
    lines, extents - core.scope_state), over all functions; None when the result carries no trees."""
    sc = r.get('scopes')
    return None if sc is None else sum(sum(v[:4]) for v in sc.values())

def scopes_delta(b, r):
    """What a candidate r does to the scope trees against the baseline b, per function
    -> dict(known, before / after = [functions whose tree differs from the original, entries that differ],
            worse / closer = [(function, entries before, entries after, kinds after)] for the functions that end farther from / closer
            to the original, moved = functions with as many entries as before in another tree, blind = [(function, extents of the
            baseline)] - the functions among `worse` whose sum of entries did not rise because their extents are no longer compared,
            shown = [(function, extents of the candidate)] - the functions among `closer` whose sum did not fall because their
            extents are compared now and were not).
    Farther / closer is read from the tree first (call sites, blocks, declaration lines: scope_tree) and from the extents only
    between two trees with as many entries there. The sum of all four alone (the rule before) reads two cases the wrong way
    round, both because the extents are compared only where the tree agrees: a tree whose call sites come to differ loses
    its extent count (5 -> 2: farther, the sum falls), and a tree whose call sites come to agree gets its extents compared
    for the first time (2 -> 4: closer, the sum rises - the extents that differ were there before and were not counted).
    known is False (and the lists empty) when either result carries no trees."""
    out = dict(known=False, before=[0, 0], after=[0, 0], worse=[], closer=[], moved=[], blind=[], shown=[])
    sb, sr = b.get('scopes'), r.get('scopes')
    if sb is None or sr is None or 'funcs' not in r: return out
    out.update(known=True, before=[len(sb), sum(sum(v[:4]) for v in sb.values())], after=[len(sr), sum(sum(v[:4]) for v in sr.values())])
    link = relink(b.get('funcs') or {}, r['funcs']); back = {v: k for k, v in link.items()}
    for fr in sorted(set(sr) | {link.get(f, f) for f in sb}):
        fb = back.get(fr, fr); x = sb.get(fb); y = sr.get(fr); nx = sum(x[:4]) if x else 0; ny = sum(y[:4]) if y else 0
        if fb not in (b.get('funcs') or {}) or fr not in r['funcs']: continue          # a function one side alone has: nothing to compare
        # The extents of a tree are compared only where its call sites and blocks agree (scopes.diff): a tree whose call sites
        # come to differ loses its extent count, and the sum falls although nothing got better. So the tree itself - call
        # sites, blocks, declaration lines - is read first, the extents only between two trees that agree in it.
        tx, ty = scope_tree(x), scope_tree(y)
        if ty > tx or (ty == tx and ny > nx): out['worse'].append((fr, nx, ny, y[4]))
        elif ty < tx or ny < nx: out['closer'].append((fr, nx, ny, y[4] if y else []))
        elif x and y and x[5] != y[5]: out['moved'].append(fr)
        if ty > tx and ny <= nx and x and x[2]: out['blind'].append((fr, x[2]))        # (fewer entries in the sum, by the extents that are no longer compared)
        if ty < tx and ny >= nx and y and y[2]: out['shown'].append((fr, y[2]))        # (no fewer entries in the sum, by the extents that are compared now)
    return out

def scope_tree(v):
    """The entries of a scope tree (its short form [calls, blocks, extents, decls, ...]) that differ in the tree itself: call
    sites, lexical blocks, declaration lines - without the extents, which are compared only where these agree."""
    return (v[0] + v[1] + v[3]) if v else 0

def scopes_blind(b, r):
    """The functions of a candidate r whose scope tree comes to differ from the original in its call sites or blocks while the
    baseline b differed in extents only: their extents are not compared any more, so the count of entries falls without a
    gain -> [(function, extents of the baseline)]."""
    return scopes_delta(b, r)['blind']

def scopes_text(sd, r=None, n=3):
    """scopes_delta -> one line naming the functions whose scope tree ends farther from the original (the first n), with the first line
    of detail where the result r keeps it; '' when none does."""
    if not sd['worse']: return ''
    dt = (r or {}).get('scoped') or {}
    one = lambda f, a, z, k: '%s %d -> %d%s%s' % (core.base_name(f), a, z, ' (%s)' % ', '.join(k) if k else '', (': ' + ' '.join(dt[f][0].split())) if dt.get(f) else '')
    return '; '.join(one(*x) for x in sd['worse'][:n]) + (' … (+%d functions)' % (len(sd['worse']) - n) if len(sd['worse']) > n else '')

def row_dist(r):
    """Line rows of a compile result that differ from the original: rows missing + rows the original does not have, over all functions."""
    return sum(v[0] + v[1] for v in (r.get('rows') or {}).values())

def rows_delta(b, r):
    """What a candidate r does to the line rows against the baseline b, per function. A row here is a source line that has code
    ('[file:]line', core._rowset - no addresses), so functions whose code differs are covered, which the count of line-table
    differences `line` is not.
    -> dict(lost = rows of the original that the baseline has and the candidate has not, back = rows of the original the candidate
    regains, new / gone = rows the original does not have that appear / disappear, funcs = {function: dict(lost=[row...], back=[row...],
    new=n, gone=n)} for the functions that changed). The rows are named where both results keep them by name (the wanted functions);
    elsewhere the counts are compared and a row is written '?' (equal counts with another digest = at least one lost and one regained).
    Empty counts when either result carries no rows."""
    out = dict(lost=0, back=0, new=0, gone=0, funcs={})
    rb, rr = b.get('rows'), r.get('rows')
    if rb is None or rr is None or 'funcs' not in r: return out
    link = relink(b.get('funcs') or {}, r['funcs'])
    nm = lambda v, i: v[i] if (len(v) == 4 and v[i] is not None) else None
    dg = lambda v: v[2] if len(v) == 3 else (core.row_digest(v[2]) if v[2] is not None else None)
    for fb in sorted(k for k, v in link.items() if k in rb or v in rr):
        fr = link[fb]; x = rb.get(fb) or [0, 0, [], []]; y = rr.get(fr) or [0, 0, [], []]; d = dict(lost=[], back=[], new=0, gone=0)
        if nm(x, 2) is not None and nm(y, 2) is not None:
            d['lost'] = [k for k in y[2] if k not in x[2]]; d['back'] = [k for k in x[2] if k not in y[2]]
        else:
            n = y[0] - x[0]; d['lost' if n > 0 else 'back'] += ['?'] * abs(n)
            if n == 0 and y[0] and dg(x) is not None and dg(y) is not None and dg(x) != dg(y): d['lost'].append('?'); d['back'].append('?')
        if nm(x, 3) is not None and nm(y, 3) is not None:
            d['new'] = len([k for k in y[3] if k not in x[3]]); d['gone'] = len([k for k in x[3] if k not in y[3]])
        else: n = y[1] - x[1]; d['new' if n > 0 else 'gone'] += abs(n)
        if d['lost'] or d['back'] or d['new'] or d['gone']:
            out['funcs'][fr] = d; out['lost'] += len(d['lost']); out['back'] += len(d['back']); out['new'] += d['new']; out['gone'] += d['gone']
    return out

def rows_text(rd, n=3):
    """rows_delta -> one line naming the rows of the original that are lost, per function (the first n functions); '' when none is lost."""
    fs = [(f, d) for f, d in rd['funcs'].items() if d['lost']]
    if not fs: return ''
    def one(f, d):
        named = [x for x in d['lost'] if x != '?']
        return '%s %s' % (core.base_name(f), (', '.join(named[:8]) + (' …' if len(named) > 8 else '')) if named else '%d row%s' % (len(d['lost']), 's' if len(d['lost']) > 1 else ''))
    return '; '.join(one(f, d) for f, d in fs[:n]) + (' … (+%d functions)' % (len(fs) - n) if len(fs) > n else '')

def new_matches(b, r):
    """Functions that did not match in the baseline and are MATCH after the variant (symbol names; .part/.constprop numbers ignored)."""
    was = {norm(k) for k, v in b.get('funcs', {}).items() if core.is_ok(v[2])}
    return [k for k, v in r.get('funcs', {}).items() if core.is_ok(v[2]) and norm(k) not in was]

def touched_funcs(t, files, F, names):
    """Those of names (symbols) whose body the variant changed (function text compared per file)."""
    out = []
    for k in names:
        nm = core.src_name(t, k)
        for f in F:
            if F[f] == files.get(f): continue
            A = files[f].split('\n'); B_ = F[f].split('\n'); ra = core.find_func(A, nm); rb = core.find_func(B_, nm)
            if ra and rb and A[ra[0]:ra[1] + 1] != B_[rb[0]:rb[1] + 1]: out.append(k); break
    return out

def classify(b, r, fn, touched=None):
    """touched: newly matching functions that the variant edited (None = the old rule). When only the CU match count rises and no edited
    function newly matches (and the function diff did not shrink either) the result is 'illusory' - an effect of alignment nops /
    literal-pool alignment of the functions that follow.
    A smaller diff is 'better' only when nothing else moves away from the original - the numbered-symbol gaps, the line tables of the
    matching functions, the line rows of any function (rows_delta: a row of the original that is lost) and the scope trees of the
    debug information (scopes_delta: an inlined call site whose call line, order or nesting moves away, a lexical block) - else 'mixed'."""
    if 'error' in r: return 'error', None
    kb, db_ = key(b, fn); kr, dr = key(r, fn)
    if r['match'] < b['match']: return 'worse', dr
    if r['match'] > b['match']:
        if touched is None or touched or dr < db_: return 'better', dr
        return 'illusory', dr
    lost = rows_delta(b, r)['lost']                  # lines of the original the candidate leaves without code (also in functions that do not match: `line` counts matching functions only)
    lost = lost or len(scopes_delta(b, r)['worse'])   # ... and functions whose inlined call sites / blocks end farther from the original (the line table does not show them)
    if dr < db_:
        return ('better' if (r['numgap'] <= b['numgap'] and r['line'] <= b['line'] and not lost) else 'mixed'), dr
    if dr == db_ and (r['numgap'] < b['numgap'] or r['line'] < b['line']) and r['numgap'] <= b['numgap'] and r['line'] <= b['line'] and not lost:
        return 'better', dr
    return 'same' if dr == db_ else 'worse', dr

def line_judge(b, r, fn):
    """Judge a candidate that is to change the line table only: b / r = the results of the baseline and of the candidate compiled with
    the code state (evaluate with 'code'), fn = the wanted function (its code matches, its line table differs)
    -> (class, dict(changed, before, after, cu_before, cu_after, fixed, worse, lost)):
      error    it does not compile
      code     the code is not the same any more - changed = the functions of the CU whose bytes or relocations differ ('(data)' when only
               something outside the functions does). Not a line-table candidate, whatever it does to the rows
      better   fewer rows of the line tables differ from the original over the functions of the CU whose code matches (cu_before ->
               cu_after), no function has more differing rows than before (worse), no line row of the original is lost in any
               function (lost: rows_delta - what the apply path warns about) and no scope tree of the debug information ends farther
               from the original (calls_worse: scopes_delta - inlined call sites, lexical blocks); also when the rows stay as
               they are and the scope trees come closer (calls = [entries that differ before, after] over the CU, fcalls = of
               the wanted function)
      mixed    the rows of the wanted function (before -> after) or of the CU get fewer, or the scope trees come closer, but a
               function gets worse or a row is lost
      same     the same counts            worse  more rows differ, or the same rows and a scope tree farther from the original
    fixed = the functions whose line table agrees with the original now."""
    if 'error' in r: return 'error', None
    cb = b.get('code') or {}; cr = r.get('code') or {}; fb = cb.get('funcs') or {}; fr = cr.get('funcs') or {}
    changed = sorted(k for k in set(fb) | set(fr) if fb.get(k) != fr.get(k))
    if not changed and cb.get('all') != cr.get('all'): changed = ['(data)']
    db_ = b.get('linedist') or {}; dr = r.get('linedist') or {}; k = verdict_in(r, fn, b)[0]
    info = dict(changed=changed, before=db_.get(fn, 0), after=dr.get(k if k is not None else fn, 0), cu_before=sum(db_.values()), cu_after=sum(dr.values()),
                fixed=sorted(f for f in db_ if f not in dr), worse=sorted(f for f in dr if dr[f] > db_.get(f, 0)), lost=rows_delta(b, r)['lost'])
    sd = scopes_delta(b, r); tot = lambda x, f: sum(((x.get('scopes') or {}).get(f) or [0])[:4])
    info.update(calls=[sd['before'][1], sd['after'][1]], fcalls=[tot(b, fn), tot(r, k if k is not None else fn)], calls_worse=[x[0] for x in sd['worse']], calls_closer=[x[0] for x in sd['closer']])
    if changed: return 'code', info
    clean = not info['worse'] and not info['lost'] and not sd['worse']
    if info['cu_after'] < info['cu_before'] and clean: return 'better', info
    if info['cu_after'] == info['cu_before'] and sd['after'][1] < sd['before'][1] and clean: return 'better', info
    if info['cu_after'] < info['cu_before'] or info['after'] < info['before'] or sd['closer']: return 'mixed', info
    return ('same' if (dr == db_ and not sd['worse']) else 'worse'), info

def line_key(r, info):
    """Rank of a line-table candidate (larger is better): differing rows over the CU, of the wanted function, rows of the original lost,
    functions that got worse, the line rows that differ as sets over all functions (row_dist) and last the entries of the scope trees
    that differ (inlined call sites, lexical blocks)."""
    return (-info['cu_after'], -info['after'], -info['lost'], -len(info['worse']), -row_dist(r), -(info.get('calls') or [0, 0])[1])

def gen_variants(ctx, pats=None):
    """Variants per pattern. When the same name (pattern@site) appears again the later ones get #1, #2 ... appended
    (the site tag is the first 32 characters of the line, so two similar lines collide and show/apply/combinations would always pick the first). The first keeps its name."""
    out = []
    for name in (pats or PT.ORDER):
        seen = {}
        try:
            for v in PT.PATTERNS[name](ctx):
                k = seen.get(v.name, 0); seen[v.name] = k + 1
                if k: v.site = '%s#%d' % (v.site, k)
                out.append(v)
        except Exception as e:
            print('  ! pattern %s: %s' % (name, e), file=sys.stderr)
    return out

from .srctext import call_added, _KW          # (kept here under their old names)

def judge(t, files, F, b, r, fn):
    """(result, dr, newly matching functions, edited newly matching functions). With added calls the result is 'risky' instead of better/mixed (never an automatic candidate)."""
    if 'error' in r: return 'error', None, [], []
    nm = new_matches(b, r); tc = touched_funcs(t, files, F, nm) if nm else []
    if any(core.base_name(k) == core.base_name(fn) for k in nm) and not tc: tc = [k for k in nm if core.base_name(k) == core.base_name(fn)]
    c, dr = classify(b, r, fn, tc)
    if c in ('better', 'mixed') and call_added(files, F): c = 'risky'
    return c, dr, nm, tc

def record(t, fn, pat, h, b, r, res, dr, nm=(), tc=(), lint=None):
    db_ = key(b, fn)[1]
    db().execute('insert into attempts(target,func,pattern,src_hash,cu_before,cu_after,fdiff_before,fdiff_after,numgap_d,line_d,result,at,newmatch,touched,lint) '
                 'values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                 (t, fn, pat, h, b['match'], r.get('match'), db_, dr, (r['numgap'] - b['numgap']) if 'numgap' in r else None,
                  (r['line'] - b['line']) if 'line' in r else None, res if 'error' not in r else 'error:' + r['error'][:120], now(),
                  ','.join(nm), ','.join(tc), lint))

def run(t, fns=None, J=12, beam=3, pats=None, quiet=False, combos=True):
    t0 = time.time(); base = core.base_dir(t); files = read_src(t, base + '/src')
    con = db()
    if not fns:
        fns = [r[0] for r in con.execute("select func from functions where target=? and state='diff' order by cu, func", (t,))]
    else:
        fns = [resolve(t, f) for f in fns]
    byf = {}
    for fn in fns:
        row = con.execute('select cu from functions where target=? and func=?', (t, fn)).fetchone()
        ctx = make_ctx(t, fn, files)
        if not row or not ctx: print('skip %s (no CU / source position)' % fn); continue
        byf[fn] = (row[0], ctx)
    cus = sorted(set(c for c, _ in byf.values()))
    B = {}
    for cu, (h, r) in zip(cus, pool([(t, cu, {}, tuple(f for f in byf if byf[f][0] == cu), '', base) for cu in cus], J)):
        B[cu] = r
    jobs = []; meta = []
    for fn, (cu, ctx) in byf.items():
        seen = set()
        for v in gen_variants(ctx, pats):
            try: F = apply_variant(t, files, ctx, v)
            except Exception as e: continue
            mods = diff_files(files, F)
            if not mods: continue
            h = jhash(t, cu, mods, '|' + fn + '|' + os.path.basename(base))
            if h in seen: continue
            seen.add(h)
            jobs.append((t, cu, mods, (fn,), '', base)); meta.append((fn, cu, v))
    print('%s: %d functions, %d variants, %d parallel jobs' % (t, len(byf), len(jobs), J), flush=True)
    res = pool(jobs, J)
    good = {}; stats = {}; ill = {}; metaF = {}
    for (fn, cu, v), j, (h, r) in zip(meta, jobs, res): metaF[h] = j[2]
    for (fn, cu, v), (h, r) in zip(meta, res):
        F = dict(files); F.update(metaF.get(h, {}))
        c, dr, nm, tc = judge(t, files, F, B[cu], r, fn)
        record(t, fn, v.name, h, B[cu], r, c, dr, nm, tc)
        stats[c] = stats.get(c, 0) + 1
        if c == 'illusory': ill.setdefault(fn, []).append((v.name, nm))
        if c in ('better', 'mixed'): good.setdefault(fn, []).append((key(r, fn)[0], v, r, c))
    con.commit()
    # beam: combinations of the top 2-3 candidates
    if combos:
        cjobs = []; cmeta = []; mods_of = {}
        for fn, L in good.items():
            L.sort(key=lambda x: x[0], reverse=True)
            top = [x[1] for x in L[:beam]]
            cu, ctx = byf[fn]
            combs = [(a, b) for i, a in enumerate(top) for b in top[i + 1:]] + ([tuple(top[:3])] if len(top) >= 3 else [])
            for cmb in combs[:4]:
                F = combine(t, files, fn, [v.name for v in cmb])
                if F is None: continue
                mods = diff_files(files, F)
                cjobs.append((t, cu, mods, (fn,), '', base)); cmeta.append((fn, cu, '+'.join(v.name for v in cmb)))
                mods_of[(fn, cmeta[-1][2])] = mods
        if cjobs:
            print('combination %d' % len(cjobs), flush=True)
            for (fn, cu, nm), (h, r) in zip(cmeta, pool(cjobs, J)):
                F = dict(files); F.update(mods_of[(fn, nm)])
                c, dr, nmt, tc = judge(t, files, F, B[cu], r, fn)
                record(t, fn, nm, h, B[cu], r, c, dr, nmt, tc); stats[c] = stats.get(c, 0) + 1
                if c == 'illusory': ill.setdefault(fn, []).append((nm, nmt))
                if c in ('better', 'mixed'):
                    good.setdefault(fn, []).append((key(r, fn)[0], type('V', (), {'name': nm, 'risky': False})(), r, c))
            con.commit()
    dt = time.time() - t0
    print('result: %s  (%.0f s)' % (' '.join('%s=%d' % kv for kv in sorted(stats.items())), dt))
    if ill:
        print('illusory (only the CU match count rose, the edited function did not newly match): %d - the newly matching functions are in attempts.newmatch:' % sum(len(x) for x in ill.values()))
        for fn, L in ill.items():
            print('  %-28s %d, e.g. %s -> new match %s' % (core.base_name(fn)[:28], len(L), L[0][0][:40], ','.join(core.base_name(k) for k in L[0][1])[:70]))
    for fn, L in good.items():
        b = B[byf[fn][0]]; bd = key(b, fn)[1]
        L.sort(key=lambda x: x[0], reverse=True)
        for k, v, r, c in L[:5]:
            rd = rows_delta(b, r); sd = scopes_delta(b, r)
            print('  %-28s %-48s CU %d→%d  diff %d→%d  num %+d line %+d %s%s%s%s' % (
                core.base_name(fn)[:28], v.name[:48], b['match'], r['match'], bd, key(r, fn)[1],
                r['numgap'] - b['numgap'], r['line'] - b['line'], c, ' (risky)' if getattr(v, 'risky', False) else '',
                (' · line rows of the original lost: ' + rows_text(rd)) if rd['lost'] else '',
                (' · debug scopes farther from the original: ' + scopes_text(sd, r)) if sd['worse'] else ''))
    return good, stats, dt, len(jobs)

def combine(t, files, fn, names):
    """Apply a list of variant names one after another (each time the function is located again and the variant of that name regenerated)."""
    F = dict(files)
    for nm in names:
        ctx = make_ctx(t, fn, F)
        if ctx is None: return None
        pat = nm.split('@')[0]
        vs = [v for v in gen_variants(ctx, [pat]) if v.name == nm]
        if not vs: return None
        F = apply_variant(t, F, ctx, vs[0])
    return F

def resolve(t, f):
    r = db().execute('select func from functions where target=? and (func=? or base=?) order by state', (t, f, f)).fetchall()
    if not r and '::' not in f:                         # class member by its short name: only when there is exactly one
        r2 = db().execute("select func from functions where target=? and base like ? order by state", (t, '%::' + f)).fetchall()
        if len(r2) == 1: r = r2
    return r[0][0] if r else f

# ---------------------------------------------------------------- full-build check and adoption
def keep_linked(lib, keep):
    """Copy the linked file of a full build to `keep` (the output directory of the build goes with its copy) -> None, or why not."""
    try:
        os.makedirs(os.path.dirname(os.path.abspath(keep)), exist_ok=True); tmp = '%s.%d.tmp' % (keep, os.getpid())
        shutil.copyfile(lib, tmp); shutil.copymode(lib, tmp); os.replace(tmp, keep); return None
    except OSError as e: return repr(e)[:200]

def kept_linked_is(keep, res):
    """Is the file at `keep` the linked file the link result res was read from (its SHA-256)?"""
    sha = ((res or {}).get('layout') or {}).get('sha')
    try:
        if not sha or not os.path.isfile(keep): return False
        h = hashlib.sha256()
        with open(keep, 'rb') as f:
            for blk in iter(lambda: f.read(1 << 20), b''): h.update(blk)
        return h.hexdigest() == sha
    except OSError: return False

def fullbuild(t, root, lint=False, score=True, keep=None):
    """Run the build script in root (the target directory or a copy; build settings of the target) -> matches per CU, link size, IDENTICAL.
    With lint=True the semantic state per function (audit.state_of: grade + lint A/B items) is put into res['lint'] (for the apply gate audit.gate)
    and the line rows per CU that differ from the original into res['rows'] ({CU: dict(rows, funcs)} - rows_lost), with the scope trees of
    the debug information that differ ({CU: dict(..., scopes, scoped)} - scopes_state). Where the original has debug information for
    functions res['scopes'] = {'calls': [functions, entries], 'blocks': ..., 'extents': ..., 'decls': ...} counts them over the target.
    res['layout'] = what the linker laid out (layout.read of the product: its SHA-256, the size of `.text`, the LOAD segments, the
    loaded sections) - what the apply path holds an edit to (layout.compare) - and res['num'] = {CU: num} (the parts of numgap).
    res['order'] = the functions of the linked file that stand at another place among the others than in the original (link_order),
    res['dies'] = the entries of its .debug_info that do (link_dies: dies.state - the abstract instances of inlined functions, whose
    order no size shows); None where the two cannot be compared. res['names'] = the numbered local symbols of its symbol table whose
    name is not the original's (link_names).
    score=False: the link check alone - size, identical, layout, num / numgap; no function is compared (`recoder variants`).
    keep: a path the linked file is copied to before the output directory is removed (res['kept'] = the path; res['keep_error']
    when it could not be written) - the file `recoder exec <unit> --rebuilt <path> <function...>` runs."""
    bd = core.C.build_dir; out = root + '/' + bd; shutil.rmtree(out, ignore_errors=True)
    B = TARGETS[t]['build']; env = core.build_env()
    fm = dict(root=root, out=bd if B['out'] == 'rel' else out)            # out='rel': a toolchain whose wrapper mounts only the current directory -> relative path
    cmd = [c.format(**fm) for c in B['cmd']]; env.update({k: v.format(**fm) for k, v in B['env'].items()})
    cwd = B['cwd'].format(**fm) if B.get('cwd') else None
    env.update({k: str(x).replace('{root}', fm['root']).replace('{out}', fm['out']) for k, x in TARGETS[t].get('env', {}).items()})      # extra environment variables of the target (location of prebuilt libraries and the like; `{root}` = the directory the build runs in - the copy -, `{out}` as for build.env)
    r = subprocess.run(cmd, capture_output=True, text=True, env=env, cwd=cwd, errors='replace', stdin=subprocess.DEVNULL)
    lib = out + '/' + core.product(t)
    if not os.path.exists(lib): return dict(error=(r.stdout + r.stderr)[-400:].strip() or 'the build command ended with exit code %s and left no product (%s); it printed nothing' % (r.returncode, core.product(t)))      # (never empty: the callers tell a failed build by this text)
    res = dict(size=os.path.getsize(lib), identical=open(lib, 'rb').read() == open(core.orig(t), 'rb').read(), cu={})
    if keep:
        e = keep_linked(lib, keep)
        if e is None: res['kept'] = keep
        else: res['keep_error'] = e
    try:
        from . import layout; res['layout'] = dict(layout.read(lib), **layout.detail(lib))      # (with its parts - per function, per section -, of which those are kept that are not the original's)
        try: layout.slim(res['layout'], layout.full(core.orig(t)))
        except Exception: pass
    except Exception as e: res['layout_error'] = repr(e)[:200]
    res['order'] = link_order(t, lib); res['dies'] = link_dies(t, lib); res['names'] = link_names(t, lib)
    res['code_all'] = {}; res['obj_all'] = {}                    # per CU a digest of what its object loads, and one of the object as a whole - line rows, debug sections, symbol table - (core.code_state all / obj): what build_seen holds against the CU compiled alone - did this build compile the sources of the copy?
    for cu in TARGETS[t]['cus']:
        try: st = core.code_state(out + '/%s.o' % cu, obj=True) if os.path.exists(out + '/%s.o' % cu) else {}
        except Exception: st = {}
        res['code_all'][cu] = st.get('all'); res['obj_all'][cu] = st.get('obj')
    if not score:
        res['num'] = {}
        for cu in TARGETS[t]['cus']:
            o = out + '/%s.o' % cu
            try: res['num'][cu] = core._numgap(t, o, cu) if os.path.exists(o) else None
            except Exception: res['num'][cu] = None
        res['numgap'] = sum(v or 0 for v in res['num'].values())
        shutil.rmtree(out, ignore_errors=True); return res
    tot = 0; lines = 0; num = 0; rows = {}; sct = None
    for cu in TARGETS[t]['cus']:
        o = out + '/%s.o' % cu
        s = core.score(t, o, cu, rownames=True if lint else None, rowsig=bool(lint))
        res['cu'][cu] = (s['match'], s['total'], s['numgap'], len(s['linebad'])); tot += s['match']; lines += len(s['linebad']); num += s['numgap']
        rows[cu] = dict(rows=s['rows'], funcs=s['funcs'])
        if 'scopes' in s:
            rows[cu].update(scopes=s['scopes'], scoped=s['scoped'])
            sct = core._scopes.add(sct, {k: [sum(1 for v in s['scopes'].values() if v[i]), sum(v[i] for v in s['scopes'].values())] for i, k in enumerate(core._scopes.COUNTS)})
        if lint and 'rowsig' in s:                    # (rows_state: the rows of every function, and whether its code is the same)
            rows[cu]['sig'] = s['rowsig']; rows[cu]['linebad'] = list(s['linebad']); rows[cu]['linedist'] = dict(s.get('linedist') or {})      # (linebad / linedist: the functions `line` counts, and how many rows of each differ - cli._line_funcs)
            try: rows[cu]['code'] = core.code_state(o)['funcs']
            except Exception: rows[cu]['code'] = {}
    res['match'] = tot; res['line'] = lines; res['numgap'] = num; res['num'] = {cu: v[2] for cu, v in res['cu'].items()}
    if sct is not None: res['scopes'] = sct
    if lint: res['rows'] = rows                      # (for the apply path - rows_lost; left out of the plain result that `verify` prints)
    if lint:
        try:
            from . import audit; res['lint'] = audit.state_of(t, {cu: out + '/%s.o' % cu for cu in TARGETS[t]['cus']})
        except Exception as e: res['lint_error'] = repr(e)[:200]
    shutil.rmtree(out, ignore_errors=True)
    return res

def link_order(t, lib):
    """The order of the functions of a linked file of target t against the original's (layout.order) -> dict(funcs, moved = how
    many stand at another place among the others, first = [dict(func, by)] the first of them, glue = how many stubs of the linker
    - interworking stubs, veneers: layout.is_glue - stand at another place, glue_first = the first of them; they are counted apart,
    no source moves them) - None when it cannot be read."""
    try:
        from . import layout
        od = layout.order(core.orig(t), lib); return dict(funcs=od['funcs'], moved=len(od['moved']), first=od['moved'][:6], glue=len(od.get('glue') or ()), glue_first=(od.get('glue') or [])[:4])
    except Exception: return None

def link_names(t, lib):
    """The numbered local symbols of a linked file of target t whose name is not the original's (tools.numsyms.name_diff:
    `CSWTCH.N`, static locals, clones, per FILE symbol) -> dict(n, differ, first = ['unit: name in the original -> name in the
    rebuild']) - None when the files carry no FILE symbols."""
    try:
        nd = core._numsyms.name_diff(core.orig(t), lib)
        if nd is None: return None
        return dict(n=nd['n'], differ=nd['differ'], first=['%s: %s -> %s' % (cu, o or '-', r or '-') for cu, rows in nd['cus'].items() for o, r in rows][:8])
    except Exception: return None

def link_dies(t, lib):
    """The entries of .debug_info of a linked file of target t against the original's (dies.state) - None without debug information."""
    try:
        from . import dies
        return dies.state(core.orig(t), lib)
    except Exception: return None

def verify_copy(t, F=None, lint=False, slot=0, score=True, keep=None, build=None):
    """Copy the target directory to a work directory (replacing src when asked) and run the full build.
    slot: which verify copy (0: the one every command shares; link checks that run side by side take one each - verify_1, ...);
    score=False: the link check alone (fullbuild); keep: a path the linked file is left at (fullbuild).
    build: {path below the target directory: text} - files outside the sources that are replaced in the copy as well (the
    build script of an `apply-patch` that edits it: `build_files` of the target)."""
    from . import status
    sfx = '_%d' % slot if slot else ''
    V = SP + '/verify' + sfx; status.link_project_dirs(V)
    root = '%s/%s/%s' % (V, core.C.sources_rel, t)
    others = status.aux_owners(TARGETS[t].get('aux', ()), {TARGETS[x].get('dir', x): x for x in TARGETS}, TARGETS[t].get('dir', t), SP + '/locks/verify' + sfx + '-%s.lock')
    with core.lock('%s/locks/verify%s-%s.lock' % (SP, sfx, t)), core.shared(others):           # the verify copy of a target is one directory: one build at a time (and the copies its aux files sit in stay)
        shutil.rmtree(root, ignore_errors=True)
        if TARGETS[t].get('bakskip'): shutil.copytree(core.tdir(t), root, symlinks=True, ignore=shutil.ignore_patterns(*TARGETS[t]['bakskip']))
        else: subprocess.run(['cp', '-a', core.tdir(t), root], check=True)
        for x in core.C.verify_clean: shutil.rmtree(root + '/' + x, ignore_errors=True)
        if F:
            for f, s in F.items():
                with open(core.srcroot(t, root) + '/' + f, 'w', errors='surrogateescape', newline='') as fh: fh.write(s)
        for f, s in (build or {}).items():                        # (open for writing keeps the mode of the file: a script stays executable)
            with open(root + '/' + f, 'w', errors='surrogateescape', newline='') as fh: fh.write(s)
        status.copy_aux(V, TARGETS[t].get('aux', ()))
        return fullbuild(t, root, lint=lint, score=score, keep=keep)

LINK_KEYS = ('size', 'identical', 'layout', 'num', 'numgap', 'order', 'dies', 'names', 'code_all', 'obj_all')

def seen_verdict(a0, a1, cb, cv, objs=None):
    """Did a full build in a copy compile an edit? Per CU four digests of what its object loads (core.code_state 'all'):
    a0 / a1 = the CU compiled alone by the toolchain of the configuration, from the current sources / with the edit;
    cb / cv = its object in the full build (the build script, run in a copy) of the current sources / of the edit.
    objs = the same four for the object as a whole (core.code_state 'obj': with the line rows, the debug sections, the symbol
    table), (alone current, alone edit, build before, build after) - asked where the code says nothing: an edit that leaves
    the code as it is and moves line rows is judged by them the same way ('seen' / 'other' / 'blind' / 'suspect').
    -> {CU: verdict} for the CUs of a1:
      'unchanged'  the edit does not change the code of the CU (a0 == a1) - nor, where objs gives all four, anything else
                   of its object: nothing to see
      'seen'       the full build made the code the edit makes (cv == a1)
      'other'      the full build changed the object, to another code than the single compile makes: it saw an edit
      'blind'      the two ways of compiling agree on the current sources (a0 == cb), the edit changes the code (a1 != a0),
                   and the object of the full build is still that of the current sources (cv == cb): the build script did
                   not compile the file of the copy - it reads sources from somewhere else
      'suspect'    the same, but the two ways of compiling do not agree on the current sources either: not shown
      'unknown'    a digest is missing"""
    out = {}
    for cu in a1:
        x0, x1, y0, y1 = (a0 or {}).get(cu), a1.get(cu), (cb or {}).get(cu), (cv or {}).get(cu)
        if None in (x0, x1, y0, y1): out[cu] = 'unknown'
        elif x0 == x1:
            p0, p1, q0, q1 = [(d or {}).get(cu) for d in (objs or (None,) * 4)]
            if None in (p0, p1, q0, q1) or p0 == p1: out[cu] = 'unchanged'
            elif q0 != q1: out[cu] = 'seen' if q1 == p1 else 'other'
            else: out[cu] = 'blind' if p0 == q0 else 'suspect'
        elif y1 == x1: out[cu] = 'seen'
        elif y0 != y1: out[cu] = 'other'
        else: out[cu] = 'blind' if x0 == y0 else 'suspect'
    return out

SEEN_CUS = 4           # how many CUs build_seen compiles alone for one edit (the CUs whose own source file the edit writes first)
SEEN_WIDE = 16         # how many it compiles at most when none of those shows anything and the edit writes a file that is no CU's own (a header): on from there, one CU at a time, until the edit changes one

def build_seen(t, mods, b, v, limit=SEEN_CUS, wide=SEEN_WIDE):
    """The check behind every figure of the apply path: did the full build of the edit (v; b = that of the current sources,
    both search.fullbuild results of a copy) compile the edited sources at all? A build script that reads its sources from
    outside the directory it is run in - a path of the project written into it or into a script it calls, a variable for the
    source directory that the build of the target does not set - builds the current sources twice: every function matches as
    before, the linked file is the one of before (IDENTICAL, where the target is finished), and an edit that breaks a
    function passes every gate. So the CUs the edit writes are compiled alone, the way `recoder variants` and `run` compile -
    current sources and edit, search.evaluate - and held against the objects of the two full builds (seen_verdict): by
    the digest of what the object loads and, where the edit leaves the code as it is, by the digest of the whole object
    (line rows, debug sections - via[CU] = 'debug').
    Which CUs: those whose own source file the edit writes, the first `limit` of them; an edit that writes a file that is
    no CU's own (a header) goes on through the other CUs of the target. When none of the first `limit` shows anything
    (every one `unchanged` or `unknown`) it goes on one CU at a time until one does - `wide` CUs at most.
    -> dict(known (a CU was judged: seen / other / blind / suspect), cus = {CU: verdict}, blind = [CUs], suspect = [CUs],
    seen = [CUs], via = {judged CU: 'code' | 'debug'}, errors = {CU: why it could not be compiled alone}, tried = CUs
    compiled, left = CUs that could have been and were not (the bound `wide`),
    unjudged = None, or why NO CU was judged although the edit writes files - nothing then says that the build compiled
    them (the apply path says so: cli._seen_check): 'no-digests' (a full build carries no digests of its objects), 'unknown'
    (a CU could not be compiled alone: errors), 'limit' (the edit changes none of the `wide` CUs compiled, `left` more
    were not), 'unchanged' (compiled alone the edit changes no object it could change)."""
    out = dict(known=False, cus={}, blind=[], suspect=[], seen=[], via={}, errors={}, tried=0, left=0, unjudged=None)
    cb, cv = (b or {}).get('code_all'), (v or {}).get('code_all')
    if not mods: return out
    if not cb or not cv: out['unjudged'] = 'no-digests'; return out
    T = TARGETS[t]; gen = {os.path.normpath(g): f for f, g in core.src_files(t)}; srcs = {gen.get(os.path.normpath(p)) for p in T['cus'].values()}
    own = [cu for cu, p in T['cus'].items() if gen.get(os.path.normpath(p)) in mods]
    cands = own + ([cu for cu in T['cus'] if cu not in own] if not own or any(f not in srcs for f in mods) else [])
    base = core.base_dir(t); real = ('seen', 'other', 'blind', 'suspect'); objs = ({}, {}, (b or {}).get('obj_all') or {}, (v or {}).get('obj_all') or {})
    for k, cu in enumerate(cands):
        if k >= limit and (k >= wide or any(x in real for x in out['cus'].values())): break
        a = [None, None]
        for i, m in enumerate(({}, mods)):
            try:
                r = evaluate((t, cu, m, (), '', base, 'code'))[1]; c = r.get('code') or {}; a[i] = c.get('all'); objs[i][cu] = c.get('obj')
                if a[i] is None: out['errors'].setdefault(cu, '%s: %s' % ('the edit' if i else 'the current sources', str(r.get('error') or 'no code state')[-160:]))
            except Exception as e: out['errors'].setdefault(cu, ('%s: %r' % ('the edit' if i else 'the current sources', e))[:200])
        out['cus'].update(seen_verdict({cu: a[0]}, {cu: a[1]}, cb, cv, objs)); out['tried'] += 1
        if out['cus'][cu] in real: out['via'][cu] = 'code' if a[0] != a[1] else 'debug'
    out['left'] = len(cands) - out['tried']; out['known'] = any(x in real for x in out['cus'].values())
    for k in ('blind', 'suspect', 'seen'): out[k] = [cu for cu, x in out['cus'].items() if x == k]
    if not out['known']: out['unjudged'] = 'unknown' if 'unknown' in out['cus'].values() else ('limit' if out['left'] else 'unchanged')
    return out

def build_sig(t):
    """What the full build of target t is made with besides the sources, as one digest: the build command, its environment
    and working directory as the configuration gives them (build = {cmd, env, cwd, out} and env of the target), and the
    text of the files the build runs - `build_files` of the target, the scripts its command names in the target directory,
    the scripts of other targets it calls (aux). Part of the cache key of a link check (link_key): a result made by another
    script or with other settings - a build that was BUILD BLIND until the configuration gave it the copy - is not taken."""
    T = TARGETS[t]; B = T.get('build') or {}
    h = hashlib.sha1(json.dumps([list(B.get('cmd') or ()), sorted((str(k), str(x)) for k, x in (B.get('env') or {}).items()), B.get('cwd'), B.get('out'),
                                 sorted((str(k), str(x)) for k, x in (T.get('env') or {}).items())]).encode())
    files = {f: core.tdir(t) + '/' + f for f in T.get('build_files') or ()}
    for c in B.get('cmd') or ():
        n = os.path.basename(str(c).replace('{root}', '').replace('{out}', ''))
        if n and os.path.isfile(core.tdir(t) + '/' + n): files.setdefault(n, core.tdir(t) + '/' + n)
    for rel in T.get('aux') or (): files.setdefault('aux:' + rel, core.C.sources + '/' + rel)
    for f in sorted(files):
        h.update(('|%s|' % f).encode())
        try:
            with open(files[f], 'rb') as fh: h.update(hashlib.sha1(fh.read()).digest())
        except OSError: h.update(b'-')
    return h.hexdigest()[:12]

def link_key(t, mods):
    """Cache key of the link check of the current sources with the files of mods replaced: the sources, the form of what is
    read from the linked file, and what the build is made with besides the sources (build_sig)."""
    from . import layout, dies
    return jhash(t, '(link)', mods, 'link%d|dies%d|%s|build%s' % (layout.VERSION, dies.VERSION, os.path.basename(core.base_dir(t)), build_sig(t)))

def link_states(t, jobs, J=1, tick=None, keep=None):
    """The link check (verify_copy with score=False: the whole target built in a copy, the linked file read - layout.read) for each
    {file: text} of jobs ({} = the current sources) -> [dict(size, identical, layout, num, numgap, cached) | dict(error)].
    A result is kept in the cache of the DB under the sources it was built from, so a set of variants that is run again links
    nothing twice. Up to J builds run side by side, each in a verify copy of its own. tick(index): a job is through.
    keep: per job a path its linked file is left at, or None (`recoder variants --keep-linked`) - the result then carries
    kept = the path (keep_error when it could not be written). A cached result is taken only when the file at that path is the
    linked file it was read from (its SHA-256); else the job is built again, for the file."""
    import queue, threading
    from concurrent.futures import ThreadPoolExecutor
    con = core.db(); keys = [link_key(t, m) for m in jobs]; res = [None] * len(jobs); todo = []
    keep = list(keep) if keep else [None] * len(jobs); first = {}
    for i, h in enumerate(keys):
        j = first.setdefault(h, i)
        if keep[i] and not keep[j]: keep[j] = keep[i]         # (the same sources twice: built once, the file copied)
    for i, h in enumerate(keys):
        c = con.execute('select result from cache where hash=?', (h,)).fetchone()
        if c and not (keep[i] and not kept_linked_is(keep[i], json.loads(c[0]))):
            res[i] = dict(json.loads(c[0]), cached=True)
            if keep[i]: res[i]['kept'] = keep[i]
            if tick: tick(i)
        elif first[h] != i: pass                              # (the same sources twice: built once)
        else: todo.append(i)
    if todo:
        n = max(1, min(J, len(todo))); slots = queue.Queue(); made = {}
        for k in range(n): slots.put(k + 1)                   # (slot 0 is the copy apply / verify use)
        def one(i):
            s = slots.get()
            try: v = verify_copy(t, jobs[i] or None, slot=s, score=False, keep=keep[i]) if keep[i] else verify_copy(t, jobs[i] or None, slot=s, score=False)
            except Exception as e: v = dict(error='link check failed: %r' % (e,))
            finally: slots.put(s)
            return i, v
        core.toolchain.containers.ensure()
        with ThreadPoolExecutor(n) as ex:
            for i, v in ex.map(one, todo):
                res[i] = v if 'error' in v else {k: v.get(k) for k in LINK_KEYS}; made[i] = {k: v[k] for k in ('kept', 'keep_error') if k in v}
                if tick: tick(i)
        for i in todo:                                        # (written here: the connection belongs to this thread)
            if 'error' in res[i]: continue
            for _ in range(5):
                try: con.execute('insert or replace into cache values(?,?)', (keys[i], json.dumps(res[i]))); con.commit(); break
                except Exception:
                    try: con.rollback()
                    except Exception: pass
                    time.sleep(0.5)
            res[i].update(made.get(i) or {})                  # (where the file was left: of this run, not of the cache)
    for i, h in enumerate(keys):
        if res[i] is None:
            res[i] = dict(res[first[h]]); src = res[i].pop('kept', None); res[i].pop('keep_error', None)
            if keep[i] and src:
                e = keep_linked(src, keep[i]) if os.path.abspath(src) != os.path.abspath(keep[i]) else None
                res[i].update(kept=keep[i]) if e is None else res[i].update(keep_error=e)
    return res

def rows_lost(b, v):
    """Line rows of the original that a full build v loses against the full build b (fullbuild results) -> (number, text naming them per
    function) - (0, '') when none. For the apply path: `line` counts functions whose code matches, the rows also cover the others."""
    n = 0; txt = []
    for cu, x in (b.get('rows') or {}).items():
        y = (v.get('rows') or {}).get(cu)
        if not y: continue
        rd = rows_delta(x, y)
        if rd['lost']: n += rd['lost']; txt.append(rows_text(rd))
    return n, '; '.join(txt)

_rowkey = core.rowkey

def rows_state(b, v):
    """The line rows of every function in two full builds (fullbuild results with lint=True): before b, after v.
    -> [dict(cu, func (symbol after), was (symbol before), before / after = rows by which the row multiset of the function differs
    from the original's (core.bag_dist; None: the function is not there on that side), changed (its row list is another one - rows,
    their discriminators, order or offsets), code_same (the bytes of the function and its relocations are the same before and after),
    lost / new = rows the function had before and has no more / has now and had not, as multisets ('row' or 'row x3'))].
    None when either build carries no row lists (a target without line tables). `line` counts the functions whose code matches the
    original and whose table differs, rows_lost the source lines of the original that lose their code; this sees every other change
    too: a row that moves to another line in a function whose code does not match, a discriminator, a row count."""
    rb, rv = b.get('rows'), v.get('rows')
    if not rb or not rv or not any('sig' in x for x in rb.values()) or not any('sig' in x for x in rv.values()): return None
    out = []
    for cu, x in rb.items():
        y = rv.get(cu)
        if not y or 'sig' not in x or 'sig' not in y: continue
        sx, sy = x['sig'], y['sig']; cx, cy = x.get('code') or {}, y.get('code') or {}
        link = relink(sx, sy)
        for fb in sorted(sx):
            fr = link.get(fb)
            if fr is None or fr not in sy: out.append(dict(cu=cu, func=fb, was=fb, before=sx[fb]['dist'], after=None, changed=True, code_same=False, lost=[], new=[])); continue
            p, q = sx[fb], sy[fr]; A, B = p['bag'], q['bag']
            m = core.bag_less
            out.append(dict(cu=cu, func=fr, was=fb, before=p['dist'], after=q['dist'], changed=p['dig'] != q['dig'], code_same=bool(cx.get(fb)) and cx.get(fb) == cy.get(fr), lost=m(A, B), new=m(B, A)))
        for fr in sorted(set(sy) - set(link.values())): out.append(dict(cu=cu, func=fr, was=None, before=None, after=sy[fr]['dist'], changed=True, code_same=False, lost=[], new=[]))
    return out

def scopes_state(b, v):
    """The scope trees of the debug information in two full builds (fullbuild results with lint=True): before b, after v
    -> None when either carries none (a target whose original has no debug information), else dict(before / after = [functions whose
    tree differs from the original, entries that differ], worse / closer = [dict(cu, func, before, after, kinds, detail[lines])] for
    the functions that end farther from / closer to the original (a closer one with shown = N when its entries did not fall
    because N extents are compared now that were not - scopes_delta), moved = [dict(cu, func, n)] (as many entries, another tree))."""
    rb, rv = b.get('rows'), v.get('rows')
    if not rb or not rv or not any('scopes' in x for x in rb.values()) or not any('scopes' in x for x in rv.values()): return None
    out = dict(before=[0, 0], after=[0, 0], worse=[], closer=[], moved=[])
    for cu, x in rb.items():
        y = rv.get(cu)
        if not y or 'scopes' not in x or 'scopes' not in y: continue
        sd = scopes_delta(x, y); sh = dict(sd.get('shown') or ())
        for k in ('before', 'after'): out[k] = [out[k][0] + sd[k][0], out[k][1] + sd[k][1]]
        for k in ('worse', 'closer'): out[k] += [dict(dict(cu=cu, func=f, before=p, after=q, kinds=ks, detail=(y.get('scoped') or {}).get(f) or []), **({'shown': sh[f]} if k == 'closer' and f in sh else {})) for f, p, q, ks in sd[k]]
        out['moved'] += [dict(cu=cu, func=f, n=sum(y['scopes'][f][:4])) for f in sd['moved']]
    return out

def lint_gate(b, v):
    """Compare the semantic state of the full builds before (b) and after (v) -> (functions that moved away [(function, new items)], number that came closer, JSON for attempts).
    Without a state (lint error): (None, 0, reason)."""
    from . import audit
    if 'lint' not in b or 'lint' not in v:
        return None, 0, json.dumps(dict(error=b.get('lint_error') or v.get('lint_error') or 'no lint state'), ensure_ascii=False)
    w, better = audit.gate(b['lint'], v['lint'])
    return w, better, json.dumps(dict(worse=[[fn, [list(k) for k in ks]] for fn, ks in w], better=better), ensure_ascii=False)

def backup(t):
    d = '%s/%s%s_%s' % (core.C.backup_dir, core.C.backup_prefix, t, time.strftime('%Y%m%d_%H%M%S'))
    os.makedirs(os.path.dirname(d), exist_ok=True)
    if TARGETS[t].get('bakskip'): shutil.copytree(core.tdir(t), d, symlinks=True, ignore=shutil.ignore_patterns(*TARGETS[t]['bakskip']))    # flat layout: leave out the build directories
    else: subprocess.run(['cp', '-a', core.tdir(t), d], check=True)
    return d
