"""Shared part of the toolchain plug-ins: the registry and the assembly of the compile command."""
import os, re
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
EXPECT_DIR = '.recoder-expect'          # directory inside the work copy that holds the diagnostic copy of the compiler proper
_EXPECT_OK = {}                         # (path, mtime, size) of the compilers proper whose predictor table was found -> its hit rate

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

    def expect(self, T, w, cu, extra):
        """The extra options as the compiler gets them: with caps.expect_patch (and no caps.expect_prob) `--param builtin-expect-probability=N`
        becomes `-B<EXPECT_DIR>/`, after the copy of the compiler proper with hit rate N was written there (relative to the work directory, where
        every plug-in runs the compiler - the toolchain itself is not touched). Everything else is passed on as it is."""
        m = EXPECT_OPT.search(extra or '')
        if not m or self.caps.get('expect_prob') or not self.caps.get('expect_patch'): return extra
        from ..tools import expectpatch
        src = self.expect_source(T, cu)
        if not src: raise expectpatch.ExpectPatchError('caps.expect_patch names no %s' % ('cc1plus' if self.is_cxx(T['cus'][cu]) else 'cc1'))
        os.makedirs(w + '/' + EXPECT_DIR, exist_ok=True)
        expectpatch.write(src, '%s/%s/%s' % (w, EXPECT_DIR, os.path.basename(src)), int(m.group(1)))
        return EXPECT_OPT.sub(lambda _: '-B%s/' % EXPECT_DIR, extra)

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
        r = self.run(T, w, self.command(T, cu, extra))
        self.last_output = (getattr(r, 'stdout', '') or '') + (getattr(r, 'stderr', '') or '')        # (what the compiler said in the last compile of this process: kept with the object by `recoder variants --keep`)
        if r.returncode or not os.path.exists(o):
            err = r.stderr or ''
            return None, ' / '.join([l for l in err.splitlines() if 'error' in l][:2])[:300] or err.strip()[-300:] or 'compile fail rc=%s (no compiler output)' % r.returncode
        return o, None

    def describe(self):
        return dict(name=self.name, kind=self.kind, cc=self.cc, cxx=self.cxx, note=self.note)
