"""`recoder selftest`: (1) pattern registration and ORDER (2) variant generation from the example input of each pattern (3) the package
tests (tests/test_generic.py: probe and crossport porting rules, marker rejection, toolchain plug-ins, evidence / JSON, contract
document, environment detection - they run without fixtures) (4) wiring of the apply path and the provenance rules
(5) public tests: tests/test_fixtures.py (the packaged .o fixtures: comparer grades, diff line counts and branch targets, lint findings,
patterns, strict rules - no compiler needed), tests/test_exec.py (`recoder exec`: the emulator against results recorded under qemu-arm, the behaviour comparison on object
fixtures), tests/test_example.py (the example project end to end on a scratch copy), tests/test_mcp.py (the MCP server over stdio) and
tests/test_parallel.py (commands running side by side on one project); the tests that compile need the Docker image of the example and
are skipped without it
(6) project tests: the test_*.py modules in [tests] dir of the configuration are loaded in turn and run(verbose, out) -> (passed, failed)
called (fixtures live with the project).
Without a project configuration the selftest runs on a scratch copy of the example project (steps 1-5).
Sources and DB are not changed (read only; temporary files such as tampered .o files go to tests_tmp of the configuration)."""
import os, sys, json, sqlite3, importlib.util
HERE = os.path.dirname(os.path.abspath(__file__))

def check_patterns(out):
    from . import patterns as PT, seed, core
    bad = []
    if not PT.PATTERNS: bad.append('PATTERNS is empty')
    if list(PT.ORDER) != list(PT.PATTERNS): bad.append('ORDER differs from the full PATTERNS (missing: %s)' % sorted(set(PT.PATTERNS) - set(PT.ORDER)))
    names = [r[0] for r in seed.PATTERN_INFO]
    if len(names) != len(set(names)): bad.append('duplicate names in the knowledge files: %s' % sorted({n for n in names if names.count(n) > 1}))
    for r in seed.PATTERN_INFO:
        if len(r) == 4 and r[0] not in PT.PATTERNS: bad.append('knowledge file says kind = code but there is no variant code: ' + r[0])
    con = sqlite3.connect('file:%s?mode=ro' % core.DB, uri=True)
    rows = {r[0]: r for r in con.execute('select name, kind, variant, cause from patterns')}
    for p in PT.PATTERNS:
        if p not in rows: bad.append('not in the DB patterns table: %s (add it to knowledge/*.toml and run recoder init, or use pat add)' % p)
        elif not (rows[p][3] or '').strip(): bad.append('no cause text in the DB: ' + p)
    for n, r in rows.items():
        if r[1] == 'code' and (r[2] or n) not in PT.PATTERNS: bad.append('code pattern of the DB without variant code: ' + n)
    out('  %s pattern registry: %d in code, %d in ORDER, %d DB rows (%d knowledge)' % ('FAIL' if bad else 'ok  ', len(PT.PATTERNS), len(PT.ORDER), len(rows),
                                                              sum(1 for r in rows.values() if r[1] == 'knowledge')))
    for b in bad: out('         ! ' + b)
    return bad

def check_examples(out, verbose):
    """Does every pattern produce variants from its example input (JSON: {pattern: {t, fn, name, fname, is_cpp, files{}, first}}). The example file is [tests] pattern_examples of the configuration."""
    from . import patterns as PT, core, search
    path = core.C.pattern_examples
    if not path or not os.path.exists(path):
        out('  --   example variants per pattern: no example input ([tests] pattern_examples of the configuration) - skipped'); return []
    ex = json.load(open(path)); bad = []; n = 0
    for p in PT.ORDER:
        e = ex.get(p)
        if not e: bad.append('%s: no example input (%s)' % (p, os.path.basename(path))); continue
        F = e['files']; L = F[e['fname']].split('\n'); r = core.find_func(L, e['name'])
        if not r: bad.append('%s: function %s not found in the example' % (p, e['name'])); continue
        ctx = PT.Ctx(e['t'], e['fn'], e['name'], e['fname'], L, r[0], r[1], F, e['is_cpp'])
        try: list(PT.PATTERNS[p](ctx)); vs = search.gen_variants(ctx, [p])       # direct call (to see exceptions) + the runner path (resolves duplicate names)
        except Exception as x: bad.append('%s: exception while generating variants %r' % (p, x)); continue
        if not vs: bad.append('%s: 0 variants from example %s' % (p, e['name'])); continue
        if any(v.pat != p for v in vs): bad.append('%s: variant names carry another pattern %s' % (p, {v.pat for v in vs}))
        if len({v.name for v in vs}) != len(vs): bad.append('%s: duplicate variant names (site tags)' % p)
        try: G = search.apply_variant(e['t'], F, ctx, vs[0])
        except Exception as x: bad.append('%s: exception while applying a variant %r' % (p, x)); continue
        if G == F: bad.append('%s: the first variant does not change the source' % p); continue
        if vs[0].name != e['first']: bad.append('%s: the name of the first variant differs from the record (%s -> %s) - update the example when this is intended' % (p, e['first'], vs[0].name)); continue
        n += 1
        if verbose: out('         · %-18s %s %s -> %d variants, first %s' % (p, e['t'], e['name'], len(vs), vs[0].name[:50]))
    out('  %s example variants per pattern: %d / %d patterns' % ('FAIL' if bad else 'ok  ', n, len(PT.ORDER)))
    for b in bad: out('         ! ' + b)
    return bad

def check_gate_and_prov(out):
    """Is the semantic check wired into the apply path (apply / apply-patch) + the attempts.lint and functions.prov columns + provenance rules + grade and warning rules."""
    import inspect
    from . import core, search, prov, cli, fcmp, status
    bad = []
    for fn in ('p_apply', 'p_apply_patch'):
        src = inspect.getsource(getattr(cli, fn))
        if 'lint_gate(' not in src or '_lint_ok(' not in src or 'lint=True' not in src: bad.append('%s has no semantic check (lint_gate/_lint_ok)' % fn)
        if src.find('_lint_ok(') > src.find('search.backup(') > 0: bad.append('%s: the semantic check comes after backup / apply' % fn)
    if "'lint-rejected'" not in inspect.getsource(cli._lint_ok): bad.append('_lint_ok does not record the rejection in attempts')
    con = sqlite3.connect('file:%s?mode=ro' % core.DB, uri=True)
    ac = [r[1] for r in con.execute('pragma table_info(attempts)')]; fc = [r[1] for r in con.execute('pragma table_info(functions)')]
    if 'lint' not in ac: bad.append('no attempts.lint column (created the first time recoder runs)')
    if 'prov' not in fc or 'provnote' not in fc: bad.append('no functions.prov/provnote columns')
    S = lambda g, *k: dict(grade=g, keys=set(k), c=set(), cu='x'); K = ('flt', 'r', '0.0')
    w, b_, j = search.lint_gate(dict(lint={'f': S('diff')}), dict(lint={'f': S('diff', K)}))
    if w != [('f', [K])] or json.loads(j)['worse'][0][0] != 'f': bad.append('search.lint_gate: did not catch a function that moved away %r' % (w,))
    if search.lint_gate(dict(lint={'f': S('diff', K)}), dict(lint={'f': S('match')}))[0] != []: bad.append('search.lint_gate: rejects a function that became a match')
    if search.lint_gate({}, {})[0] is not None: bad.append('search.lint_gate: not None without a state')
    for g, n, want in (('match', None, 'confirmed'), ('align', [], 'confirmed'), ('match', [('placeholder', 'x')], 'bytes-only'), ('diff', None, 'unverified'),
                       ('match', [('mention', 'x')], 'confirmed'), ('match', [('mention', 'x'), ('doc', 'y')], 'bytes-only'), ('align', [('grade', 'x')], 'confirmed'),
                       ('missing', None, 'unverified'), ('renum', None, 'unverified'), ('foreign', None, None), ('extra', None, None)):
        if prov.classify(g, n) != want: bad.append('prov.classify(%s, %s) != %s' % (g, n, want))
    for sym, want in (('_ZN3Foo3barEPKc', ['Foo', 'bar']), ('_ZL4procPv', ['proc']), ('_Z3cmdjPPcPv.part.12', ['cmd']), ('plain_name', ['plain_name']), ('_ZN3FooC1Ev', ['Foo', 'Foo'])):
        if prov.symparts(sym) != want: bad.append('prov.symparts(%s) = %s' % (sym, prov.symparts(sym)))
    if prov.has_kw('ordinary plain line') or (prov.PAD and not prov.has_kw('int %s3;' % prov.PAD)): bad.append('prov.has_kw: wrong keyword verdict')
    if not (core.is_ok('MATCH') and core.is_ok('ALIGN') and not core.is_ok('DIFF') and not core.is_ok('RENUM')): bad.append('core.is_ok mapping is wrong')
    if set(fcmp.GRADES) != {'match', 'align', 'diff', 'missing', 'extra', 'renum', 'foreign'}: bad.append('GRADES changed')
    base = dict(built=1, sha_ok=1, total=dict(match=10, align=1, diff=2, missing=0), cu={'a': dict(match=10, align=1, diff=2, missing=0)})   # the 'got worse' warning rules of status
    def var(**kw):
        d = dict(base, total=dict(base['total']), cu={'a': dict(base['cu']['a'])}); t = {k: v for k, v in kw.items() if k in d['total']}
        d['total'].update(t); d['cu']['a'].update(t); d.update({k: v for k, v in kw.items() if k not in d['total']}); return d
    if status.worse(base, var()) or status.worse(None, base) or status.worse(base, var(match=11, diff=1)): bad.append('status.worse: warns although equal or better')
    for kw in (dict(sha_ok=0), dict(built=0), dict(match=9, diff=3), dict(missing=1), dict(match=9, align=2)):
        if not status.worse(base, var(**kw)): bad.append('status.worse: no warning although worse %s' % kw)
    n = con.execute("select count(distinct target) from functions where prov is not null").fetchone()[0]
    out('  %s apply-path semantic check wired · attempts.lint · provenance rules · grade / warning rules (%d targets with provenance records)' % ('FAIL' if bad else 'ok  ', n))
    for b in bad: out('         ! ' + b)
    return bad

def load_module(path):
    name = 'recoder_project_tests.' + os.path.splitext(os.path.basename(path))[0]
    spec = importlib.util.spec_from_file_location(name, path); m = importlib.util.module_from_spec(spec); sys.modules[name] = m; spec.loader.exec_module(m); return m

def project_modules():
    """Paths of the test modules in [tests] dir of the configuration (in the order of modules when given, else test_*.py by name)."""
    from . import core
    d = core.C.tests_dir
    if not d or not os.path.isdir(d): return []
    names = core.C.tests_modules or sorted(f for f in os.listdir(d) if f.startswith('test_') and f.endswith('.py'))
    return [d + '/' + n for n in names]

def run_module(m, verbose, out, **kw):
    """run(verbose, out) of a module -> (passed, failed). The title is the module's TITLE."""
    title = getattr(m, 'TITLE', None) or m.__name__.split('.')[-1]
    try: ok, nb = m.run(verbose, out, **kw)
    except Exception as e:
        out('  FAIL %s: exception %r' % (title, e)); return ['%s raised an exception' % title]
    out('  %s %s: passed %d / failed %d' % ('FAIL' if nb else 'ok  ', title, ok, nb))
    return ['%s: %d failed' % (title, nb)] if nb else []

def use_example(out):
    """No project configuration: run on a scratch copy of the example project (examples/demo of a checkout) -> its directory, or None when
    the example is not there (an installation without it: only the tests that need no project run)."""
    from . import config
    from .tests import demo
    if not demo.example_dir(): return None
    p = demo.project('selftest', init=False)
    os.environ[config.ENV_CONFIG] = p + '/recoder.toml'
    if demo.image(): os.environ['RECODER_VAR_IMAGE'] = demo.image()
    config.reset()
    from . import core, seed; seed.seed(core.db())
    out('  --   no project configuration: running on a scratch copy of the example project (examples/demo)')
    return p

def main(verbose=False, out=print, toolchain=True):
    from . import config
    from .tests import demo, test_fixtures, test_exec, test_example, test_mcp, test_parallel
    bad = []; scratch = None
    if config.get(required=False) is None: scratch = use_example(out)
    try:
        if config.get(required=False) is not None:
            bad += check_patterns(out)
            bad += check_examples(out, verbose)
            from .tests import test_generic
            bad += run_module(test_generic, verbose, out)
            bad += check_gate_and_prov(out)
        else: out('  --   no project configuration and no example project: only the tests that need neither are run')
        bad += run_module(test_fixtures, verbose, out)                              # public tests: fixtures, the example project end to end, the MCP server
        bad += run_module(test_exec, verbose, out)                                  # the emulator and the behaviour comparison of `recoder exec`
        bad += run_module(test_example, verbose, out, toolchain=toolchain)
        bad += run_module(test_mcp, verbose, out, toolchain=toolchain)
        bad += run_module(test_parallel, verbose, out, toolchain=toolchain)
        mods = project_modules() if (config.get(required=False) is not None and scratch is None) else []
        if not mods: out('  --   no project tests ([tests] dir of the configuration)')
        for p in mods:
            try: m = load_module(p)
            except Exception as e:
                out('  FAIL %s: could not be loaded %r' % (os.path.basename(p), e)); bad.append('%s could not be loaded' % os.path.basename(p)); continue
            bad += run_module(m, verbose, out)
    finally:
        if scratch: demo.drop(scratch)
    out('selftest: %s' % ('all passed' if not bad else '%d failure(s)' % len(bad)))
    return 1 if bad else 0
