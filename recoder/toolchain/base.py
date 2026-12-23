"""Shared part of the toolchain plug-ins: the registry and the assembly of the compile command."""
import os, re, time, shutil
from .. import exc_text

REG = {}

def register(tc):
    REG[tc.name] = tc; return tc

def get(name):
    if name not in REG: raise KeyError('unregistered toolchain: %s (available: %s)' % (name, ' '.join(sorted(REG))))
    return REG[name]

DUMPS_DEFAULT = dict(fnsplit='-fdump-tree-fnsplit-details', inline='-fdump-ipa-inline-details', ira='-fdump-rtl-ira',
                     profile='-fdump-tree-profile_estimate-details-lineno')

EXPECT_OPT = re.compile(r'--param[ =]builtin-expect-probability=(\d+)')
MARKED_OPT = re.compile(r'--recoder-marked-probability=(\d+)')      # (no option of any compiler: `recoder isolate` - the hit rate of `__builtin_expect(c, non-zero)` alone, carried out by a copy of the compiler proper: tools/expectpatch find_split)
PREDICT_OPT = re.compile(r'--recoder-predict=(continue|hot_label):(\d+)')     # (no option of any compiler: `recoder isolate`, the statement marker - a predictor of the table made a first match with a hit rate in 1/10000, carried out by a copy of the compiler proper: tools/expectpatch patched_predict)
EXPECT_DIR = '.recoder-expect'          # directory inside the work copy that holds the diagnostic copy of the compiler proper
_EXPECT_OK = {}                         # (path, mtime, size) of the compilers proper whose predictor table was found -> its hit rate

_PROPER = {}
def _proper(src):
    """The bytes of a compiler proper (read once per process and state of the file)."""
    st = os.stat(src); k = (src, st.st_mtime_ns, st.st_size)
    if k not in _PROPER:
        _PROPER.clear()
        with open(src, 'rb') as f: _PROPER[k] = f.read()
    return _PROPER[k]

def save_temps(extra):
    """The extra options of a compile -> (the options as the compiler gets them, are the temporary files of the driver wanted).
    `-save-temps=obj` is handed on as plain `-save-temps`: with an output path that is relative (`-o out/x.o`) GCC 4.6 looks for
    the dump files of the same compile in `out/out/` and the compile fails ("could not open dump file"). The files are moved
    next to the object afterwards (Toolchain.move_temps), which is what the option asks for."""
    toks = (extra or '').split(); want = any(x == '-save-temps' or x.startswith('-save-temps=') for x in toks)
    if not want: return extra, False
    return ' '.join('-save-temps' if (x == '-save-temps' or x.startswith('-save-temps=')) else x for x in toks), True

class Toolchain:
    kind = 'abstract'
    def __init__(self, name, cc, cxx, c_flags='', cxx_flags='', caps=None, note=''):
        self.name, self.cc, self.cxx, self.c_flags, self.cxx_flags, self.note = name, cc, cxx, c_flags, cxx_flags, note
        self.caps = dict(expect_prob=True, dumps=dict(DUMPS_DEFAULT)); self.caps.update(caps or {})

    # ---- compilers without --param builtin-expect-probability (GCC before 4.9): caps.expect_patch
    def expect_source(self, T, cu):
        """Host path of the compiler proper (cc1 for C, cc1plus for C++) that caps.expect_patch names for this CU, or None."""
        want = 'cc1plus' if self.is_cxx(T['cus'][cu]) else 'cc1'
        return next((f for f in self.caps.get('expect_patch') or () if os.path.splitext(os.path.basename(f))[0] == want), None)

    def expect_mode(self, T=None, cu=None):
        """How a probability other than the fixed one of __builtin_expect is given to this compiler -> (mode, why not | None):
          'param'  the compiler takes --param builtin-expect-probability=N (caps.expect_prob)
          'patch'  it does not, and caps.expect_patch names its compiler proper: the option is carried out by a diagnostic copy of it in
                   the work directory whose __builtin_expect hit rate is N (tools/expectpatch), put first with -B
          'fixed'  neither - only the compiler's own setting; the second value says why (nothing configured, file missing, table not found)."""
        from ..tools import expectpatch
        if self.caps.get('expect_prob'): return 'param', None
        files = self.caps.get('expect_patch')
        if not files: return 'fixed', 'no --param builtin-expect-probability (GCC before 4.9) and no caps.expect_patch'
        for f in ([self.expect_source(T, cu)] if T is not None else files):
            if not f: return 'fixed', 'caps.expect_patch names no %s' % ('cc1plus' if self.is_cxx(T['cus'][cu]) else 'cc1')
            try:
                st = os.stat(f); k = (f, st.st_mtime_ns, st.st_size)
                if k not in _EXPECT_OK:
                    with open(f, 'rb') as h: _EXPECT_OK[k] = expectpatch.find(h.read())['hitrate']
            except (OSError, expectpatch.ExpectPatchError) as e: return 'fixed', 'caps.expect_patch %s: %s' % (os.path.basename(f), e)
        return 'patch', None

    def expect_own(self, T, cu):
        """The probability in per cent that the compiler's own __builtin_expect stands for (the hit rate found in the compiler proper of
        caps.expect_patch, e.g. 99.96), or None when it is not known."""
        f = self.expect_source(T, cu) if self.expect_mode(T, cu)[0] == 'patch' else None
        return next((v / 100.0 for k, v in _EXPECT_OK.items() if k[0] == f), None)

    def marked_mode(self, T, cu):
        """Can this toolchain give `__builtin_expect(c, non-zero)` a hit rate of its own (MARKED_OPT) -> (True, None) | (False, why not):
        caps.expect_patch names the compiler proper and its code has the two call sites tools/expectpatch.find_split reads."""
        from ..tools import expectpatch
        f = self.expect_source(T, cu) if self.caps.get('expect_patch') else None
        if not f: return False, 'no caps.expect_patch for this compiler (the compiler proper is not at hand to make a copy of)'
        try:
            st = os.stat(f); k = ('split', f, st.st_mtime_ns, st.st_size)
            if k not in _EXPECT_OK:
                with open(f, 'rb') as h: _EXPECT_OK[k] = expectpatch.find_split(h.read())
            return True, None
        except (OSError, expectpatch.ExpectPatchError) as e: return False, '%s: %s' % (os.path.basename(f), e)

    def predict_mode(self, T, cu):
        """Can this toolchain give the way into a block that holds a statement marker a probability of its own (PREDICT_OPT), and
        with which statement -> (kind, None) | (None, why not). caps.expect_patch must name the compiler proper.
          'continue'  `do { continue; } while (0);` - the table entry "continue" is 50 % and combined (it says nothing as the
                      compiler stands). C; C++ where the table has no "hot label" (GCC 4.6: its C++ front end notes the
                      predictor, those of 4.9 / 5 do not)
          'label'     a label with the attribute hot - the table has the entry "hot label". C++ of such a compiler
        caps.predict_marker = "continue" | "label" (or {c = ..., cxx = ...}) says it for a compiler this rule is wrong for.
        Also -> self.predictors(T, cu): {predictor name: index in the table}."""
        from ..tools import expectpatch
        f = self.expect_source(T, cu) if self.caps.get('expect_patch') else None
        if not f: return None, 'no caps.expect_patch for this compiler (the compiler proper is not at hand to make a copy of)'
        try:
            st = os.stat(f); k = ('table', f, st.st_mtime_ns, st.st_size)
            if k not in _EXPECT_OK:
                with open(f, 'rb') as h: _EXPECT_OK[k] = expectpatch.table(h.read())
            tab = {x[1]: x for x in _EXPECT_OK[k]}
        except (OSError, expectpatch.ExpectPatchError) as e: return None, '%s: %s' % (os.path.basename(f), e)
        cxx = self.is_cxx(T['cus'][cu]); want = self.caps.get('predict_marker')
        if isinstance(want, dict): want = want.get('cxx' if cxx else 'c')
        kind = want or ('label' if (cxx and expectpatch.HOT_LABEL in tab) else 'continue')
        if kind == 'label':
            if expectpatch.HOT_LABEL not in tab: return None, '%s: the predictor table has no entry "hot label" (labels with the attribute hot are GCC 4.8 and later)' % os.path.basename(f)
            return 'label', None
        c = tab.get(expectpatch.CONTINUE)
        if c is None: return None, '%s: the predictor table has no entry "continue"' % os.path.basename(f)
        if c[2] != expectpatch.BASE // 2 or c[3]: return None, '%s: the predictor "continue" is not 50 %% and combined in this compiler (hit rate %d, flags %d) - the statement would not be neutral' % (os.path.basename(f), c[2], c[3])
        return 'continue', None

    def predictors(self, T, cu):
        """{name of a predictor (without ` (on trees)`): (its index in the table of the compiler proper, is it a first match)}; {} when the table is not at hand."""
        from ..tools import expectpatch
        f = self.expect_source(T, cu) if self.caps.get('expect_patch') else None
        try:
            st = os.stat(f); k = ('table', f, st.st_mtime_ns, st.st_size)
            if k not in _EXPECT_OK:
                with open(f, 'rb') as h: _EXPECT_OK[k] = expectpatch.table(h.read())
            out = {}
            for i, n, h, fl, o in _EXPECT_OK[k]: out.setdefault(n.replace(' (on trees)', ''), (i, bool(fl)))
            return out
        except (OSError, TypeError, expectpatch.ExpectPatchError): return {}

    def expect(self, T, w, cu, extra):
        """The extra options as the compiler gets them. Three of them are carried out by a copy of the compiler proper written to
        <EXPECT_DIR> of the work directory (relative to it, where every plug-in runs the compiler - the toolchain itself is not
        touched) and put first with `-B<EXPECT_DIR>/`:
          --recoder-predict=<entry>:H       the statement marker: the predictor `continue` / `hot_label` a first match with the hit rate H / 10000 (PREDICT_OPT)
          --recoder-marked-probability=N    the hit rate of the non-zero expectation alone (MARKED_OPT)
          --param builtin-expect-probability=N   with caps.expect_patch and no caps.expect_prob: the hit rate of __builtin_expect
        One copy carries every one of them that is asked for. Everything else is passed on as it is."""
        extra = extra or ''
        mp = PREDICT_OPT.search(extra); ms = MARKED_OPT.search(extra); m = EXPECT_OPT.search(extra)
        if m and (self.caps.get('expect_prob') or not self.caps.get('expect_patch')): m = None       # (the compiler takes the option itself, or there is nothing to make a copy of: passed on)
        if not (mp or ms or m): return extra
        from ..tools import expectpatch
        src = self.expect_source(T, cu) if self.caps.get('expect_patch') else None
        if not src:
            if mp or ms: raise expectpatch.ExpectPatchError('%s needs caps.expect_patch (the compiler proper to make a copy of)' % ('--recoder-predict' if mp else '--recoder-marked-probability'))
            raise expectpatch.ExpectPatchError('caps.expect_patch names no %s' % ('cc1plus' if self.is_cxx(T['cus'][cu]) else 'cc1'))
        b = _proper(src)
        if ms: b = expectpatch.patched_split(b, int(ms.group(1)))
        elif m: b = expectpatch.patched(b, int(m.group(1)))
        if mp: b = expectpatch.patched_predict(b, int(mp.group(2)), mp.group(1).replace('_', ' '))
        os.makedirs(w + '/' + EXPECT_DIR, exist_ok=True); dst = '%s/%s/%s' % (w, EXPECT_DIR, os.path.basename(src)); tmp = '%s.tmp%d' % (dst, os.getpid())
        with open(tmp, 'wb') as f: f.write(b)
        os.chmod(tmp, 0o755); os.replace(tmp, dst)
        done = [False]
        def once(_):
            if done[0]: return ''
            done[0] = True; return '-B%s/' % EXPECT_DIR
        for rx in (PREDICT_OPT, MARKED_OPT) + ((EXPECT_OPT,) if m else ()): extra = rx.sub(once, extra)
        return ' '.join(extra.split())

    # ---- shared: assemble the compile command
    def is_cxx(self, f): return f.endswith(('.cpp', '.cc', '.cxx'))

    def flags(self, T, cu, extra=''):
        f = T['cus'][cu]; cpp = self.is_cxx(f)
        if cpp: c = '%s %s %s' % (self.cxx, T.get('cxxinc', T.get('inc', '')), T.get('cxx_flags', self.cxx_flags))
        else: c = '%s %s %s' % (self.cc, T.get('inc', ''), T.get('c_flags', self.c_flags))
        if cu in T.get('datecu', ()):
            c += " -Wno-builtin-macro-redefined '-D__DATE__=\"%s\"' '-D__TIME__=\"%s\"'" % T['date']
        c += ' ' + extra
        if cpp and T.get('cxxpost'): c += ' ' + T['cxxpost']
        return c

    def src_path(self, T, cu): return T['cus'][cu]                      # source path as the compiler sees it
    def out_path(self, T, cu): return 'out/%s.o' % cu                   # output path as the compiler sees it

    def command(self, T, cu, extra=''):
        return '%s -c %s -o %s' % (self.flags(T, cu, extra), self.src_path(T, cu), self.out_path(T, cu))

    def run(self, T, w, cmd):
        raise NotImplementedError

    def compile(self, T, w, cu, extra=''):
        os.makedirs(w + '/out', exist_ok=True)
        o = w + '/out/' + cu + '.o'
        if os.path.exists(o): os.unlink(o)
        try: extra = self.expect(T, w, cu, extra)
        except Exception as e:                           # (the message of an error this step raises itself; of anything else the class and the place - str() of a KeyError is a bare value, of an assert nothing)
            from ..tools import expectpatch
            return None, 'expect-patch: %s' % (str(e) if isinstance(e, (OSError, expectpatch.ExpectPatchError)) and str(e).strip() else exc_text(e))
        extra, temps = save_temps(extra); t0 = time.time()
        r = self.run(T, w, self.command(T, cu, extra))
        if temps: self.move_temps(T, w, cu, t0)
        self.last_output = (getattr(r, 'stdout', '') or '') + (getattr(r, 'stderr', '') or '')        # (what the compiler said in the last compile of this process: kept with the object by `recoder variants --keep`)
        if r.returncode or not os.path.exists(o):
            err = r.stderr or ''
            return None, ' / '.join([l for l in err.splitlines() if 'error' in l][:2])[:300] or err.strip()[-300:] or 'compile fail rc=%s (no compiler output)' % r.returncode
        return o, None

    def move_temps(self, T, w, cu, since):
        """-save-temps: the files the driver keeps - <source>.s, .i, .ii - are written where the compiler runs (the work
        directory); they are moved next to the object as out/<CU>.s ..., the place `-save-temps=obj` names, so that whoever
        keeps what a compile made (`recoder variants --keep`) finds them with the dump files. -> the files moved."""
        stem = os.path.splitext(os.path.basename(self.src_path(T, cu)))[0]; out = []
        for ext in ('.s', '.i', '.ii'):
            p = '%s/%s%s' % (w, stem, ext)
            try:
                if os.path.isfile(p) and not os.path.islink(p) and os.stat(p).st_mtime >= since - 2: shutil.move(p, '%s/out/%s%s' % (w, cu, ext)); out.append(cu + ext)
            except OSError: pass
        return out

    def describe(self):
        return dict(name=self.name, kind=self.kind, cc=self.cc, cxx=self.cxx, note=self.note)
