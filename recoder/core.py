"""Shared: link to the project configuration, the DB, target adapters (single-CU compile), scoring, locating functions.
All project values (paths, toolchains, targets, diagnostic markers, crossport groups) come from recoder.toml (config.py); the toolchain interface is in toolchain/."""
import os, re, sys, json, sqlite3, hashlib, shutil, subprocess, time, fnmatch, threading, contextlib
from . import config, toolchain
from .srctext import cxx_parts, base_name, _strip, find_func
from .tools import linepad as _linepad, linetable as _lt, numsyms as _numsyms, funcorder as _funcorder

C = config.get()
P = C.project
HERE = os.path.dirname(os.path.abspath(__file__))
DB = C.db
SP = C.search_dir
PY = sys.executable
_lt.LD = C.ld; _lt.READELF = C.readelf; _lt.NM = C.nm; _numsyms.READELF = C.readelf; _funcorder.READELF = C.readelf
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
    """Scoring features per target: lines (line-table comparison), numgap (numbered-symbol gaps: True | 'order' = function order | False), dwarf (CU table of the original), weakpass."""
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

def _linebad(t, o, fns):
    ds = tuple(TARGETS[t].get('line_defsym', ())); main = _line_main(t); thumb = feat(t, 'thumb_lines', False)
    Ro, Fo = _orig_lines(t); Ko = [r[0] for r in Ro]
    Rx = sorted(_lt.rows(o, ds), key=lambda r: r[0]); Fx = _lt.funcs(o, ds); Kx = [r[0] for r in Rx]
    bad = []
    for f in fns:
        if f not in Fo or f not in Fx: continue
        A = _lt.fmt(Ro, Ko, *Fo[f], main=main); B = _lt.fmt(Rx, Kx, *Fx[f], main=main)
        if thumb:   # Thumb odd addresses: drop the row where the end of a function (first row of the next one) shows up as s-1
            A = [x for x in A if not x.startswith('%d:' % (Fo[f][1] - 1))]; B = [x for x in B if not x.startswith('%d:' % (Fx[f][1] - 1))]
        if A != B: bad.append(f)
    return bad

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

def score(t, o, cu, fns=(), lines=True):
    """Whole CU: matches/total, per function (orig, rec, state), numgap, functions with line-table differences, diff of the wanted functions.
    The verdict comes from fcmp (the one comparer). state: MATCH / ALIGN (alignment only - counted as match) / DIFF / RENUM (same code, only the clone number differs - not counted as match).
    'Copies of another CU' of weak symbols (foreign) and functions absent from the original are left out. match = MATCH + ALIGN, exact = MATCH only."""
    from . import fcmp
    r = fcmp.compare_obj(orig(t), o)
    funcs = {}; grades = {}
    for x in r['funcs']:
        if x['grade'] in ('missing', 'extra') or x.get('foreign'): continue
        st = 'RENUM' if x['renum'] else {'match': 'MATCH', 'align': 'ALIGN', 'diff': 'DIFF'}[x['grade']]
        funcs[x['name']] = (x['osize'], x['rsize'], st); grades[x['name']] = x.get('note') or ''
    ok = [k for k, v in funcs.items() if is_ok(v[2])]
    res = dict(match=len(ok), total=len(funcs), funcs=funcs, numgap=_numgap(t, o, cu),
               exact=sum(1 for v in funcs.values() if v[2] == 'MATCH'), align=sum(1 for v in funcs.values() if v[2] == 'ALIGN'),
               notes={k: v for k, v in grades.items() if v}, unver=r['unver'])
    res['linebad'] = _linebad(t, o, ok) if (lines and feat(t, 'lines')) else []
    if feat(t, 'weakpass', False):          # names of weak symbols (inline / template copies) - used when the target is looked at as a whole (search.baseline)
        R = fcmp.load(o); res['weak'] = sorted({x['name'] for x in r['funcs'] if 'si' in x and R.syms[x['si']][5] == 'STB_WEAK'})
    res['fdiff'] = {}
    if fns:
        for fn, v in fcmp.difflines(orig(t), o, list(fns)).items(): res['fdiff'][fn] = v  # (orig, rec, diff lines)
    return res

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
    def acquire(self, shared=False):
        if fcntl is None: return self
        if self.fd is None:
            os.makedirs(os.path.dirname(self.path), exist_ok=True); self.fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o666)
        fcntl.flock(self.fd, fcntl.LOCK_SH if shared else fcntl.LOCK_EX); return self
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
    env = dict(os.environ); env['RECODER_PYTHON'] = PY
    root = os.path.dirname(HERE); pp = [x for x in env.get('PYTHONPATH', '').split(os.pathsep) if x]
    if root not in pp: env['PYTHONPATH'] = os.pathsep.join([root] + pp)
    return env
