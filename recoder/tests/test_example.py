"""The example project end to end (examples/demo), on a scratch copy and through the command line: environment check, status, scan,
variant search, apply through the gate, manual edits through apply-patch, the revert of a forced regression, and the finish - a
rebuild that is byte-identical with the original. These tests compile, so they need the Docker image of the example (see demo.image);
without it they are skipped. The example directory itself is never written to. run(verbose, out) -> (passed, failed)."""
import os, hashlib
from . import demo

TITLE = 'example project end to end (env verify · status · semantic state and line rows of a candidate · run · apply · apply-patch · revert · byte-identical finish)'
P = {}                       # the scratch project shared by the steps (they run in order)
SINGLE = 'single_return@goto'; SPLIT = 'cond_split@and:if_(idx_>=_0_&&_idx_<_n)_return_'

def _p():
    if 'dir' not in P: P['dir'] = demo.project('example')
    return P['dir']
def _row(doc): return doc['result']['rows'][0]

def x1_env_verify():
    """env verify: the configured toolchain reproduces .comment, DW_AT_producer and the ARM attributes of the original."""
    d = demo.cli(_p(), 'env', 'verify', 'demo'); r = d['result']['results'][0]
    assert d['exit'] == 0 and r['ok'] and r['different'] == 0 and '/src/demo/lib/' in r['command'], (d['exit'], r.get('error'), [x for x in r['rows'] if x['verdict'] == 'different'])

def x2_status_baseline():
    """status --all on the unfinished restoration: SHA differs; match 5, align 1, diff 5, missing 2, renum 1, extra 1 - and evidence / limitations are attached."""
    d = demo.cli(_p(), 'status', '--all'); r = _row(d)
    assert r['built'] == 1 and r['sha_ok'] == 0 and {k: r['total'][k] for k in ('match', 'align', 'diff', 'missing', 'renum', 'extra')} == dict(match=5, align=1, diff=5, missing=2, renum=1, extra=1), r
    assert d['exit'] == 0 and any(e['kind'] == 'build' for e in d['evidence']) and any(l['kind'] == 'masked' for l in d['limitations']), (d['evidence'], d['limitations'])
    P['base'] = demo.src_state(_p())

def x3_scan_todo_lint():
    """scan fills the per-function table (codec 2 of 8); todo lists the open functions; lint reports the planted A / B findings."""
    d = demo.cli(_p(), 'scan', 'demo'); assert d['result']['cu']['demo'] == dict(util=[3, 3], codec=[2, 8], main=[1, 1]), d['result']
    d = demo.cli(_p(), 'todo', 'demo'); st = {r[0]: r[2] for r in d['result']['rows']}
    assert st['find_slot'] == 'diff' and st['gain_of'] == 'align' and st['reset_all'] == 'missing' and st['scale.constprop.0'] == 'renum', st
    d = demo.cli(_p(), 'lint', 'demo'); f = {x['func']: x['top'] for x in d['result']['findings']}
    assert f == dict(find_slot=None, pick_entry='C', kind_label='A', rate_limit='B', store_rec='A') and d['result']['targets']['demo']['A'] == 2, f

SEM = """import json
from recoder import core, search, lint
b = core.base_dir('demo'); F = search.read_src('demo'); src = F['codec.c.src']
job = lambda mods, *sem: search.evaluate(('demo', 'codec', mods, (), '', b) + sem)
h0, base = job({}, 'lint'); h1, plain = job({})
cut = dict(job({'codec.c.src': src.replace('\\t\\tnote("clipped", v);\\n', '\\n')}, 'lint')[1])
fix = dict(job({'codec.c.src': src.replace('"overrun"', '"overflow"')}, 'lint')[1])
print(json.dumps(dict(base=base.get('lint'), err=base.get('lint_error'), plain='lint' in plain, keys=h0 != h1, match=[base['match'], cut.get('match'), fix.get('match')],
                      cut=lint.moved_away(base['lint'], cut['lint']), fix=lint.moved_away(base['lint'], fix['lint']), again=job({}, 'lint')[1].get('cached', False))))
"""

def x3b_candidate_semantic_state():
    """The compile job with the semantic state (the check crossport runs on candidates that improve): the baseline lists the lint items of
    the functions that do not match; an edit that deletes a note() call the original makes is named as moving away from the original,
    an edit that corrects a string is not; the state is cached under a key of its own."""
    import sys, json, subprocess
    r = subprocess.run([sys.executable, '-c', SEM], cwd=_p(), env=demo.child_env(_p()), capture_output=True, text=True, timeout=900, stdin=subprocess.DEVNULL)
    assert r.returncode == 0, r.stderr[-600:]
    d = json.loads(r.stdout.strip().splitlines()[-1])
    assert d['err'] is None and not d['plain'] and d['keys'] and d['again'], d
    assert set(d['base']) == {'find_slot', 'pick_entry', 'kind_label', 'rate_limit', 'store_rec'} and ['str', 'o', "'overflow'"] in d['base']['kind_label'][0] and d['base']['find_slot'][0] == [], d['base']
    assert [fn for fn, ks in d['cut']] == ['rate_limit'] and ['str', 'o', "'clipped'"] in d['cut'][0][1], d['cut']        # the original makes that call
    assert d['fix'] == [] and d['match'][2] == d['match'][0] + 1 and d['match'][1] == d['match'][0], (d['fix'], d['match'])       # kind_label matches after the string fix
    assert demo.src_state(_p()) == P['base']

ROWS = r"""import json
from recoder import core, search
b = core.base_dir('demo'); F = search.read_src('demo'); src = F['codec.c.src']; fn = 'store_rec'
job = lambda text: search.evaluate(('demo', 'codec', {'codec.c.src': text} if text != src else {}, (fn,), '', b))[1]
two = src.replace('r->flags = clamp_to(n, 0, 255) & 0xff;', 'r->flags = (int)fold16(p, 0) & 0xff;')        # closer to the original: the right callee, one argument still off
one = two.replace('\tr->buf = p;\n\tr->len = n;\n', '\tr->buf = p; r->len = n;\n\n')                    # the same code with two statements of the original on one line
base = job(src); r2 = job(two); r1 = job(one); c = lambda r: list(search.classify(base, r, fn)); rd = search.rows_delta(base, r1)
print(json.dumps(dict(ok=two != src and one != two, base=[base['line'], base['fdiff'][fn][2], base['rows'].get(fn)], two=[r2['line'], c(r2), r2['rows'].get(fn)], one=[r1['line'], c(r1), r1['rows'].get(fn)],
                      delta=[rd['lost'], rd['back'], rd['new'], rd['gone'], rd['funcs']], text=search.rows_text(rd), short=base['rows'].get('find_slot'), rank=search.key(r2, fn)[0] > search.key(r1, fn)[0], again=job(one).get('cached', False))))
"""

def x3c_candidate_line_rows():
    """A candidate that brings a function closer but puts two statements of the original on one line: the function does not match, so the
    count of line-table differences stays (line +0) - the rows of the function show the lost row, and the candidate is mixed, not better."""
    import sys, json, subprocess
    r = subprocess.run([sys.executable, '-c', ROWS], cwd=_p(), env=demo.child_env(_p()), capture_output=True, text=True, timeout=900, stdin=subprocess.DEVNULL)
    assert r.returncode == 0, r.stderr[-600:]
    d = json.loads(r.stdout.strip().splitlines()[-1])
    assert d['ok'] and d['base'] == [0, 6, None] and d['two'] == [0, ['better', 1], None], (d['base'], d['two'])                 # the rows of store_rec are those of the original
    assert d['one'] == [0, ['mixed', 1], [1, 0, ['77'], []]] and d['delta'] == [1, 0, 0, 0, {'store_rec': dict(lost=['77'], back=[], new=0, gone=0)}] and d['text'] == 'store_rec 77', (d['one'], d['delta'])
    assert d['short'] and len(d['short']) == 3 and d['short'][:2] == [1, 1] and d['rank'] and d['again'], d                      # other functions: counts and a digest; the result is cached with its rows
    assert demo.src_state(_p()) == P['base']

def x4_forced_regression_is_reverted():
    """A forced edit that lowers the match count is written, rebuilt in place, found worse and reverted from the backup: sources are byte-identical afterwards."""
    p = _p(); patch = p + '/regress.patch'
    open(patch, 'w').write(demo.edit_patch(p, [('\tif (v < lo) return lo;', '\tif (v <= lo) return lo;')], 'util.c'))
    d = demo.cli(p, 'apply-patch', 'demo', patch); r = d['result']
    assert r['applied'] is False and r['reason'] == 'match-decreased' and r['after']['match'] == r['before']['match'] - 1, r          # without --force it is not even written
    d = demo.cli(p, 'apply-patch', 'demo', patch, '--force'); r = d['result']
    assert r['applied'] is False and r['reason'] == 'reverted' and os.path.isdir(r['backup']) and r['rebuilt']['match'] == r['before']['match'] - 1, r
    assert demo.src_state(p) == P['base'] and any(l.startswith('reverted') for l in r['text']), r['text']
    d = demo.cli(p, 'apply-patch', 'demo', patch, '--force', '--strict'); assert d['exit'] != 0 and d['ok'] is False, d            # --strict has no --force
    os.unlink(patch)

def x5_run_finds_variants():
    """run: single_return makes find_slot match and cond_split makes pick_entry match (CU 2 -> 3 each, diff -> 0), judged better."""
    d = demo.cli(_p(), 'run', 'demo', 'find_slot', 'pick_entry'); c = {(x['func'], x['variant']): x for x in d['result']['candidates']}
    for fn, v in (('find_slot', SINGLE), ('pick_entry', SPLIT)):
        assert (fn, v) in c and c[(fn, v)]['judge'] == 'better' and c[(fn, v)]['cu'] == 3 and c[(fn, v)]['diff'] == 0, (fn, sorted(k[1] for k in c if k[0] == fn))
    assert demo.src_state(_p()) == P['base']                                           # the search itself writes nothing

def x6_apply_variants():
    """apply: both variants pass the gate (full build before / after, semantic check, backup, rebuild in place); match 6 -> 7 -> 8, the align grade goes away."""
    d = demo.cli(_p(), 'apply', 'demo', 'find_slot', SINGLE); r = d['result']
    assert r['applied'] and (r['before']['match'], r['after']['match']) == (6, 7) and os.path.isdir(r['backup']), r
    d = demo.cli(_p(), 'apply', 'demo', 'pick_entry', SPLIT); r = d['result']
    assert r['applied'] and (r['before']['match'], r['after']['match']) == (7, 8) and r['after']['line'] == 0, r
    s = demo.src_state(_p())['codec.c.src']; assert 'goto out_;' in s and 'if (idx >= 0) if (idx < n)' in s and s.count('\n@') == P['base']['codec.c.src'].count('\n@')
    r = _row(demo.cli(_p(), 'status', '--all')); assert (r['total']['match'], r['total']['align'], r['total']['diff']) == (8, 0, 3) and r['prev']['match'] == 5, r

def x7_patches_to_identical():
    """apply-patch --strict with the two edits of the walk-through (fix the lint findings; add the missing functions): the rebuild becomes byte-identical."""
    p = _p()
    d = demo.cli(p, 'apply-patch', 'demo', 'patches/01-lint-findings.patch', '--strict', '--note', 'lint findings'); r = d['result']
    assert r['applied'] and (r['before']['match'], r['after']['match']) == (8, 11) and r['gates']['new_match'] == ['kind_label', 'rate_limit', 'store_rec'], r
    assert r['gates']['call_added'] == [] and r['gates']['scope_change'] is True and not r['gates']['illusory'], r['gates']       # the added fold16 call sits in a function that now matches
    d = demo.cli(p, 'apply-patch', 'demo', 'patches/02-missing-functions.patch', '--strict'); r = d['result']
    assert r['applied'] and r['after']['identical'] is True and r['after']['match'] == 14 and set(r['gates']['new_match']) == {'reset_all', 'scale', 'wipe'}, r
    assert any(e['kind'] == 'semantic' for e in d['evidence']) and any('--strict' in e['what'] for e in d['evidence']), d['evidence']

def x8_identical_finish():
    """status --all at the end: SHA identical, 14 of 14 functions match, nothing missing / extra / renumbered; the generated source differs from the original source only in names."""
    p = _p(); d = demo.cli(p, 'status', '--all'); r = _row(d)
    assert r['sha_ok'] == 1 and r['total'] == dict(match=14, align=0, diff=0, missing=0, renum=0, foreign=0, extra=0) and d['result']['sha_ok'] == 1, r
    h = lambda f: hashlib.sha256(open(f, 'rb').read()).hexdigest()
    built = p + '/.recoder/work/status/src/demo/_build/demo.elf'; assert h(built) == h(p + '/orig/demo.elf') == h(demo.fix('demo.elf'))
    d = demo.cli(p, 'lint', 'demo'); assert d['result']['findings'] == [], d['result']['findings']
    d = demo.cli(p, 'cmp', 'demo', 'find_slot', 'reset_all'); assert d['result']['count']['match'] == 2 and {x['cu'] for x in d['result']['funcs']} == {'codec'}, d['result']
    d = demo.cli(p, 'log', 'demo', '(manual)'); assert d['exit'] == 0

TESTS = [x1_env_verify, x2_status_baseline, x3_scan_todo_lint, x3b_candidate_semantic_state, x3c_candidate_line_rows, x4_forced_regression_is_reverted, x5_run_finds_variants, x6_apply_variants, x7_patches_to_identical, x8_identical_finish]

def run(verbose=False, out=print, toolchain=True):
    if not demo.example_dir():
        out('  --   the example project is not part of this installation (examples/demo of a checkout) - skipped'); return 0, 0
    try: return demo.run_tests(TESTS, verbose, out, need_toolchain=TESTS, toolchain=toolchain)
    finally: demo.drop(P.pop('dir', None)); P.clear()
