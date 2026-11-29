"""Commands running side by side on one project (the example project, a scratch copy): several agents - or one agent with several
shells - use the same state DB and the same work directories at once. Nothing may fail with a traceback, and every command must see a
whole build copy, not one that another command is rebuilding.

  q1     needs no compiler: the first opening of a new DB by several processes, and writers to one DB at once
  q2-q4  compile (skipped without the Docker image of the example): `cmp` of a unit whose build copy is missing started twelve times
         (built once, twelve equal answers); a mix of scan / run / lint / cmp / verify / status / log right after a source edit (the
         baseline copy, the status copy and the verify copy are all stale); two apply-patch runs on one target (one after the other)
The example directory itself is never written to. run(verbose, out) -> (passed, failed)."""
import os, difflib
from . import demo

TITLE = 'commands side by side (new DB · DB writers · stale build copy built once · mixed commands after an edit · apply-patch one at a time)'
P = {}

def _p():
    if 'dir' not in P: P['dir'] = demo.project('parallel')
    return P['dir']

def _clean(res, ok=(0,)):
    """Every command ended with an allowed exit code, gave its JSON document and printed no traceback."""
    for args, rc, doc, err in res:
        assert 'Traceback' not in err and 'Traceback' not in '\n'.join((doc or {}).get('result', {}).get('text', [])), (args, err[-600:])
        assert rc in ok and doc is not None, (args, rc, err[-400:])
    return [doc for _, _, doc, _ in res]

def q1_db_side_by_side():
    """A project without a DB opened by eight processes at once (init), then sixteen writers and eight readers on that DB: all end normally and every record is there."""
    p = demo.project('pardb', init=False); P['db'] = p
    _clean(demo.side_by_side(p, [('init',)] * 8))
    cmds = [('log', 'demo', 'find_slot', 'side-by-side-%d' % i, '--result', 'tried') for i in range(16)] + [('log', 'demo', 'find_slot', '-n', '100')] * 4 + [('pat', 'list')] * 4
    _clean(demo.side_by_side(p, cmds))
    d = demo.cli(p, 'log', 'demo', 'find_slot', '-n', '100'); seen = {l.split()[2] for l in d['result']['text'] if 'side-by-side-' in l}
    assert seen == {'side-by-side-%d' % i for i in range(16)}, sorted(seen)

def q2_stale_copy_built_once():
    """Twelve `cmp demo` at once while the build copy does not exist yet: one of them builds it, the others wait, and all give the same answer."""
    docs = _clean(demo.side_by_side(_p(), [('cmp', 'demo', '-q')] * 12))
    assert len({str(sorted(d['result']['count'].items())) for d in docs}) == 1 and docs[0]['result']['count']['match'] == 5, [d['result']['count'] for d in docs]
    built = sum(1 for d in docs if any('building the copy' in l for l in d['result']['text'])); assert built == 1, built
    assert all(len(d['result']['funcs']) == len(docs[0]['result']['funcs']) for d in docs)

def q3_mixed_after_edit():
    """Right after a source edit (baseline copy, status copy and verify copy are stale) scan, run, lint, cmp, verify, status, probe and log start together: all end normally with equal answers."""
    p = _p(); _clean([(('scan',),) + demo.finish(demo.spawn(p, 'scan', 'demo'))])
    f = p + '/src/demo/src/util.c'; open(f, 'a').write('/* edited while nothing was running */\n')
    cmds = ([('run', 'demo', 'find_slot', '-j', '2')] * 3 + [('scan', 'demo', '-j', '2')] * 2 + [('lint', 'demo')] * 3 + [('cmp', 'demo', '-q')] * 3 + [('verify', 'demo')] * 2 +
            [('status', 'demo', '--no-record')] * 2 + [('probe', 'demo', 'find_slot', '-j', '2', '--no-natural')] + [('log', 'demo', 'find_slot', 'mixed-%d' % i) for i in range(4)] + [('todo', 'demo')] * 2)
    res = demo.side_by_side(p, cmds); docs = _clean(res); by = {}
    for (args, rc, doc, err) in res: by.setdefault(args[0], []).append(doc['result'])
    assert len({str(sorted(r['count'].items())) for r in by['cmp']}) == 1 and len({str(sorted(r['targets']['demo'].items())) for r in by['lint']}) == 1, (by['cmp'], by['lint'])
    assert all(r['match'] == by['verify'][0]['match'] and 'error' not in r for r in by['verify']), by['verify']
    assert all({(c['func'], c['variant']) for c in r['candidates']} == {(c['func'], c['variant']) for c in by['run'][0]['candidates']} and r['candidates'] for r in by['run']), by['run']
    assert all(r['rows'][0]['built'] == 1 and r['rows'][0]['total'] == by['status'][0]['rows'][0]['total'] for r in by['status']), by['status']
    assert sum(1 for r in by['lint'] + by['cmp'] if any('building the copy' in l for l in r['text'])) <= 1          # the status copy was rebuilt by whoever came first (status itself, or one lint / cmp)

def q4_apply_patch_one_at_a_time():
    """Two apply-patch runs on one target started together (each adds a comment to another file): they run one after the other, both are applied, each with its own backup."""
    p = _p(); st = demo.src_state(p); cmds = []
    for k, f in enumerate(('util.c', 'main.c')):
        b = st[f] + '/* side by side %d */\n' % k; pf = '%s/side%d.patch' % (p, k)
        open(pf, 'w').write(''.join(difflib.unified_diff(st[f].splitlines(True), b.splitlines(True), f, f))); cmds.append(('apply-patch', 'demo', pf, '--note', 'side %d' % k))
    docs = _clean(demo.side_by_side(p, cmds)); r = [d['result'] for d in docs]
    assert all(x['applied'] and x['reason'] == 'applied' for x in r) and r[0]['backup'] != r[1]['backup'] and all(os.path.isdir(x['backup']) for x in r), r
    now = demo.src_state(p); assert now['util.c'].endswith('/* side by side 0 */\n') and now['main.c'].endswith('/* side by side 1 */\n')
    first, second = sorted(r, key=lambda x: x['backup']); f2 = 'util.c' if second is r[1] else 'main.c'           # the later one started from the sources the earlier one left
    assert ('/* side by side' in open(second['backup'] + '/src/' + f2).read()) and first['after']['match'] == second['before']['match'], (first, second)
    for k in (0, 1): os.unlink('%s/side%d.patch' % (p, k))

TESTS = [q1_db_side_by_side, q2_stale_copy_built_once, q3_mixed_after_edit, q4_apply_patch_one_at_a_time]
NEED = [q2_stale_copy_built_once, q3_mixed_after_edit, q4_apply_patch_one_at_a_time]

def run(verbose=False, out=print, toolchain=True):
    if not demo.example_dir():
        out('  --   the example project is not part of this installation (examples/demo of a checkout) - skipped'); return 0, 0
    try: return demo.run_tests(TESTS, verbose, out, need_toolchain=NEED, toolchain=toolchain)
    finally:
        for k in ('dir', 'db'): demo.drop(P.pop(k, None))
        P.clear()
