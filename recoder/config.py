"""Loader of the project configuration (recoder.toml) - every project-specific value enters here (none is in the code).

Lookup order: environment variable RECODER_CONFIG (`-` = no project), then recoder.toml in the current directory or any parent.
Strings of the file may use variables:  ${project} (directory of the file) ${sources} ${originals} ${scratch} ${home} ${name} (name of that
entry) and the values of the [vars] table (a [vars] value can be overridden per machine with the environment variable RECODER_VAR_<NAME>). Plain braces such as `{root}` and `{out}` are placeholders filled in at run time (root of a build copy, ...).

  [project]   sources, originals, db, scratch, review_doc, review_tag, link_dirs, build_dir, backup_prefix, snapshot_formats
  [paths]     search, status, stage3, audit, backups, tests_tmp        (default: below scratch)
  [tools]     ld, readelf, nm                                           (temporary link for the line-table comparison, ...)
  [toolchain.<name>]  kind = docker | wine | local | script, cc, cxx, c_flags, cxx_flags, image, note, caps ...
  [template.<name>]   shared values that targets and build units inherit with `template = "<name>"`
  [target.<name>]     target of single-CU compilation and scoring (search adapter)
                      env = { NAME = "value" }: more environment for its full builds; `{root}` (the directory the build runs in -
                      the copy) and `{out}` are filled in as in build.env - a build script that takes its source directory
                      from a variable must get `{root}` there, else the gate builds the current sources (BUILD BLIND)
                      build_files = ["build.sh"]: files of the target directory outside its sources that `recoder apply-patch`
                      may write through the gate (the build script - a link line); none by default
  [unit.<name>]       unit of the full build / SHA report (status)
  [families]  crossport groups          [[rule]]  rules for the skill documents
  [crossport] evidence, evidence_mark, evidence_words (comments that cite the original of the source variant - crossport.evidence_cfg);
              alias = [["name", "other name"], ...]: groups of names one function carries in different variants - crossport
              pairs a function of the destination with the function of the source that is in its group (crossport.alias_map)
  [probe] [diag] [provenance] [tests] [scrub] [knowledge]
  [exec] and [[exec.func]]   settings and per-function drivers of `recoder exec` (read by execcmp.options from the raw table);
              bool_returns = false: a call out whose callee is declared to return bool gets any value of the world, not 0 / 1 only;
              bool_protos = [globs]: more files to read such declarations from (besides `protos` and the sources of the unit)
  [wait]      limit = seconds one `recoder wait` takes at most (it then ends with exit code 3 and is called again; cli.wait_limit);
              mine = true: `recoder wait <word>` / --any look at the commands of this session only - the ones with the same
              RECODER_CONTAINER_PREFIX in their environment (cli.wait_mine; --all on the command line looks at every one);
              words = false: `recoder wait <word>` is an error with the usage - processes are waited for by number only
              (--pid; cli.wait_words, RECODER_WAIT_WORDS overrides)
The keys are described in docs/ko/config.md (Korean) and README.md."""
import os, re, fnmatch, tomllib

ENV_CONFIG = 'RECODER_CONFIG'
ENV_VAR = 'RECODER_VAR_'
NAME = 'recoder.toml'

DEFAULT_DIAG = ('__builtin_expect', '__builtin_expect_with_probability', 'RECODER_PROBE', 'builtin-expect-probability')
DEFAULT_PROBS = (50, 55, 65, 75, 85, 90, 95, 99)   # hit rates for --param builtin-expect-probability: with the two directions of a marker they cover 1..99 %, 50 once (no direction)
DEFAULT_RULES = (
    ('behavior-check', 'check that behaviour is unchanged before applying (lint semantic check passes, no added calls)'),
    ('no-diag-markers', 'diagnostic markers (__builtin_expect, --param) only in scratch copies - never applied'),
    ('pure-guards', 'duplicate / dead guards only with pure expressions (no call, assignment, increment)'),
    ('apply-only', 'sources are changed only through recoder apply / apply-patch'),
)
DEFAULT_PROV = dict(
    keywords=[r'\bguess(ed|es)?\b', r'\bplaceholder\b', r'\bunverified\b', r'\bno evidence\b', '__uidpad_'],     # regexes that mark a guessed form in comments / documents
    noise='',                                                                                                   # regex of phrases that contain a keyword but are not guesses
    dead=r'dup_guard|delete_guard|duplicate guard|dead guard|dead store|\bdead\b',
    placeholder='__uidpad_', docs=[], stop_names=['main', 'printf', 'string', 'vector'], skip=['*.old', '*.reordered'],
    src_ext=['.c', '.cpp', '.h', '.inc', '.item', '.src'], subdirs=[])


class ConfigError(SystemExit):
    pass


def find(start=None):
    p = os.environ.get(ENV_CONFIG)
    if p == '-': return None                       # RECODER_CONFIG=- : run without a project even inside a project directory
    if p:
        if not os.path.isfile(p): raise ConfigError('the configuration file named by %s does not exist: %s' % (ENV_CONFIG, p))
        return os.path.abspath(p)
    d = os.path.abspath(start or os.getcwd())
    while True:
        if os.path.isfile(os.path.join(d, NAME)): return os.path.join(d, NAME)
        n = os.path.dirname(d)
        if n == d: return None
        d = n


def _subst(v, env):
    """Fill in ${name} in a string (and in lists / tables that contain strings). An unknown name is an error."""
    if isinstance(v, str):
        def rep(m):
            k = m.group(1)
            if k not in env: raise ConfigError('configuration: unknown variable ${%s}' % k)
            return str(env[k])
        return re.sub(r'\$\{(\w+)\}', rep, v)
    if isinstance(v, list): return [_subst(x, env) for x in v]
    if isinstance(v, dict): return {k: _subst(x, env) for k, x in v.items()}
    return v


def _rules(default, rules, key):
    """[{match=[pattern...], <key>=value}] + default -> function from a name to a value (first matching rule)."""
    rules = [(tuple(r.get('match', ())), r[key]) for r in (rules or ())]
    def f(n):
        for pats, val in rules:
            if any(fnmatch.fnmatch(n, p) for p in pats): return val
        return default
    f.values = [default] + [v for _, v in rules]
    return f


MERGE_KEYS = ('features',)          # tables that are merged when inherited from a template (other keys are replaced as a whole - env, build, cus stay as written)

def _merge(base, over, deep=None):
    d = dict(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(d.get(k), dict) and (deep is None or k in deep): d[k] = _merge(d[k], v)
        else: d[k] = v
    return d


class Config:
    """The loaded configuration. Modules only read attributes of this object (core.C)."""
    def __init__(self, path, env=None):
        env = os.environ if env is None else env
        self.path = os.path.abspath(path); self.project = os.path.dirname(self.path)
        with open(self.path, 'rb') as f: raw = tomllib.load(f)
        self.raw = raw
        pj = raw.get('project', {})
        self.name = pj.get('name', os.path.basename(self.project))
        V = dict(project=self.project, home=os.path.expanduser('~'))
        ab = lambda p: p if os.path.isabs(p) else os.path.normpath(os.path.join(self.project, p))
        self.sources_rel = _subst(pj.get('sources', 'src'), V); self.sources = ab(self.sources_rel); V['sources'] = self.sources
        self.originals_rel = _subst(pj.get('originals', 'orig'), V); self.originals = ab(self.originals_rel); V['originals'] = self.originals
        self.scratch = env.get('RECODER_SCRATCH') or ab(_subst(pj.get('scratch', '.recoder/work'), V)); V['scratch'] = self.scratch
        for k, v in raw.get('vars', {}).items(): V[k] = env.get(ENV_VAR + k) or _subst(v, V)      # RECODER_VAR_<NAME> overrides a [vars] value (image names, tool paths that differ per machine)
        self.vars = V
        S = lambda v, **kw: _subst(v, dict(V, **kw))
        self.db = env.get('RECODER_DB') or ab(S(pj.get('db', '.recoder/recoder.db')))
        px = S(raw.get('paths', {}))
        def path(key, envname, default):
            return env.get(envname) or (ab(px[key]) if key in px else self.scratch + '/' + default)
        self.search_dir = path('search', 'RECODER_SEARCH', 'search')          # work directories and cache of the single-CU search
        self.status_dir = path('status', 'RECODER_STATUS', 'status')          # copies for full builds
        self.stage_dir = path('stage3', 'RECODER_STAGE', 'stage')             # temporary directories of probe, crossport, export
        self.audit_dir = path('audit', 'RECODER_AUDIT', 'audit')
        self.backup_dir = path('backups', 'RECODER_BACKUPS', 'backups')       # backup chain written by apply
        self.tests_tmp = path('tests_tmp', 'RECODER_TESTTMP', 'tests_tmp')
        self.review_doc = ab(S(pj['review_doc'])) if pj.get('review_doc') else None       # document of unsolved problems (the fn command looks up tagged lines in it)
        self.review_tag = pj.get('review_tag', 'recoder')                                 # tag: [<tag>:<target>:<function>]
        self.link_dirs = list(pj.get('link_dirs', []))                                    # project directories to symlink next to a build copy
        self.build_dir = pj.get('build_dir', '_rcbuild')                                  # name of the product directory of verification builds
        self.backup_prefix = pj.get('backup_prefix', '')
        self.snapshot_formats = list(pj.get('snapshot_formats', []))
        self.copy_skip = tuple(pj.get('copy_skip', ('_build*', '_try', self.build_dir, '__pycache__')))        # left out when a status copy is made
        self.verify_clean = tuple(pj.get('verify_clean', ('_build', self.build_dir)))                        # product directories removed from a verify copy
        tl = S(raw.get('tools', {}))
        self.ld = tl.get('ld', 'arm-linux-gnueabi-ld'); self.readelf = tl.get('readelf', 'readelf'); self.nm = tl.get('nm', 'nm')
        self.templates = raw.get('template', {})
        self.toolchains = {n: S(d, name=n) for n, d in raw.get('toolchain', {}).items()}
        self.targets = {n: self._target(n, d, S) for n, d in raw.get('target', {}).items()}
        self.units = [self._unit(n, d, S) for n, d in raw.get('unit', {}).items()]
        self.families = {k: list(v) for k, v in raw.get('families', {}).items()}
        self.rules = tuple((r['id'], r['text']) for r in raw.get('rule', [])) or DEFAULT_RULES
        dg = raw.get('diag', {}); self.diag_markers = tuple(dg.get('markers', DEFAULT_DIAG))
        pb = raw.get('probe', {}); self.probe_probs = tuple(pb.get('probs', DEFAULT_PROBS)); self.probe_max_branch = pb.get('max_branch', 40)
        self.probe_max_combo = pb.get('max_combo', 240)       # compiles of the two-branch stage of probe (it stops at a match; `--combos N` overrides)
        pv = _merge(DEFAULT_PROV, S(raw.get('provenance', {}))); pv['docs'] = [ab(x) for x in pv['docs']]; self.prov = pv
        ts = S(raw.get('tests', {}))
        self.tests_dir = ab(ts['dir']) if ts.get('dir') else None
        self.tests_modules = list(ts.get('modules', []))
        self.tests_fixtures = ab(ts['fixtures']) if ts.get('fixtures') else (self.tests_dir + '/fixtures' if self.tests_dir else None)
        self.pattern_examples = ab(ts['pattern_examples']) if ts.get('pattern_examples') else None
        self.tests = ts
        sc = S(raw.get('scrub', {})); self.scrub_words = ab(sc['words']) if sc.get('words') else None; self.scrub = sc
        kn = S(raw.get('knowledge', {})); self.knowledge = [ab(x) for x in kn.get('files', [])]
        self.why_hints = ab(kn['why']) if kn.get('why') else os.path.join(self.project, '.recoder', 'knowledge', 'why.toml')      # hints of `recoder why` per kind of difference (the numbered solutions of the project's notes)
        self.skills_dir = ab(S(raw.get('skills', {}).get('dir'))) if raw.get('skills', {}).get('dir') else None
        self.pattern_options = raw.get('patterns', {})     # [patterns.<name>] per-pattern options
        self.text = raw.get('text', {})                    # project-side descriptions for report texts (optional)

    def _inherit(self, d, kind):
        tn = d.get('template')
        if not tn: return dict(d)
        if tn not in self.templates: raise ConfigError('configuration: no such template %r (%s)' % (tn, kind))
        base = self._inherit(self.templates[tn], kind)
        out = _merge(base, {k: v for k, v in d.items() if k != 'template'}, MERGE_KEYS); return out

    def _target(self, n, d, S):
        d = S(self._inherit(d, 'target'), name=n)
        T = dict(d); T.pop('template', None)
        if 'toolchain' not in T: raise ConfigError('configuration: [target.%s] has no toolchain' % n)
        T['tc'] = T.pop('toolchain')
        T.setdefault('dir', n); T.setdefault('layout', 'src'); T.setdefault('mount', '/work')
        if 'orig' not in T: raise ConfigError('configuration: [target.%s] has no orig (original file)' % n)
        if not os.path.isabs(T['orig']): T['orig'] = self.originals + '/' + T['orig']
        T.setdefault('product', os.path.basename(T['orig']))
        T['date'] = tuple(T['date']) if T.get('date') else None
        T.setdefault('datecu', []); T.setdefault('skip', []); T.setdefault('inc', '')
        if 'cus' not in T: raise ConfigError('configuration: [target.%s] has no cus (CU table)' % n)
        T['dest'] = _rules(T.pop('dest_default', '.'), T.pop('dest_rules', None), 'dir')
        T['linepad'] = _rules(T.pop('linepad', 'pad'), T.pop('linepad_rules', None), 'method')
        ge = T.pop('gen_ext', None)                         # X.src -> X<gen_ext> (default: only .src is removed)
        if ge: T['genname'] = (lambda e: (lambda f: f[:-4] + e if f.endswith('.src') else f))(ge)
        if 'srcglob' in T: T['srcglob'] = tuple(T['srcglob'])
        if 'bakskip' in T: T['bakskip'] = tuple(T['bakskip'])
        T['prep'] = [tuple(x) for x in T.get('prep', ())]
        b = T.get('build') or {}
        T['build'] = dict(cmd=list(b.get('cmd', ['sh', '{root}/build.sh'])), env=dict(b.get('env', {'OUT': '{out}'})), cwd=b.get('cwd'), out=b.get('out', 'abs'))
        T.setdefault('aux', [])
        T.setdefault('line_defsym', [])
        # build_files: files of the target directory outside its sources that `recoder apply-patch` may write through the gate
        # (the build script: a link line) - paths relative to the target directory; none unless the configuration names them
        bf = T.get('build_files') or ()
        if isinstance(bf, str): bf = (bf,)
        for x in bf:
            if os.path.isabs(x) or '..' in x.replace('\\', '/').split('/'): raise ConfigError('configuration: [target.%s] build_files: %r is not a path below the target directory' % (n, x))
        T['build_files'] = tuple(os.path.normpath(x).replace('\\', '/') for x in bf)
        return T

    def _unit(self, n, d, S):
        d = S(self._inherit(d, 'unit'), name=n)
        t = dict(d); t.pop('template', None); t['name'] = n
        t.setdefault('label', n); t.setdefault('dir', n); t.setdefault('cmd', ['sh', 'build.sh']); t.setdefault('env', {})
        if 'prod' not in t: raise ConfigError('configuration: [unit.%s] has no prod (list of products)' % n)
        t['prod'] = [tuple(x) for x in t['prod']]
        t.setdefault('objs', None); t.setdefault('done', False); t.setdefault('mode', ''); t.setdefault('aux', [])
        return t


_CFG = None
def get(required=True):
    """The configuration of the current project (read once). Without one: an error when required, else None."""
    global _CFG
    if _CFG is None:
        p = find()
        if p is None:
            if required: raise ConfigError('project configuration %s not found - run inside the project directory or set %s (see README.md, "Project configuration")' % (NAME, ENV_CONFIG))
            return None
        _CFG = Config(p)
    return _CFG

def reset():
    global _CFG; _CFG = None
