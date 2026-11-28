"""Shared part of the toolchain plug-ins: the registry and the assembly of the compile command."""
import os

REG = {}

def register(tc):
    REG[tc.name] = tc; return tc

def get(name):
    if name not in REG: raise KeyError('unregistered toolchain: %s (available: %s)' % (name, ' '.join(sorted(REG))))
    return REG[name]

DUMPS_DEFAULT = dict(fnsplit='-fdump-tree-fnsplit-details', inline='-fdump-ipa-inline-details', ira='-fdump-rtl-ira',
                     profile='-fdump-tree-profile_estimate-details-lineno')

class Toolchain:
    kind = 'abstract'
    def __init__(self, name, cc, cxx, c_flags='', cxx_flags='', caps=None, note=''):
        self.name, self.cc, self.cxx, self.c_flags, self.cxx_flags, self.note = name, cc, cxx, c_flags, cxx_flags, note
        self.caps = dict(expect_prob=True, dumps=dict(DUMPS_DEFAULT)); self.caps.update(caps or {})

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
        r = self.run(T, w, self.command(T, cu, extra))
        if r.returncode or not os.path.exists(o):
            err = r.stderr or ''
            return None, ' / '.join([l for l in err.splitlines() if 'error' in l][:2])[:300] or err[-300:] or 'compile fail rc=%s' % r.returncode
        return o, None

    def describe(self):
        return dict(name=self.name, kind=self.kind, cc=self.cc, cxx=self.cxx, note=self.note)
