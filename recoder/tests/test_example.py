"""The example project end to end (examples/demo), on a scratch copy and through the command line: environment check, status, scan,
variant search, apply through the gate, manual edits through apply-patch, the revert of a forced regression, and the finish - a
rebuild that is byte-identical with the original. These tests compile, so they need the Docker image of the example (see demo.image);
without it they are skipped. The example directory itself is never written to. run(verbose, out) -> (passed, failed)."""
import os, re, shutil, hashlib
from . import demo

TITLE = 'example project end to end (env verify · status · semantic state and line rows of a candidate · variants · run · apply · apply-patch · revert · byte-identical finish)'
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

VSPEC = r"""from recoder.variants import grid
FILE = 'codec.c'                                   # the file is codec.c.src
VARIANTS = {
    'str':   [('note("overrun", r->len)', 'note("overflow", r->len)')],                       # the string of the original: kind_label matches
    'str2':  [('return note("overrun", r->len);', 'return note("overflow", (r->len));')],     # the same code written another way
    'cut':   [('\t\tnote("clipped", v);\n', '\n')],                                           # drops a call the original makes
    'noop':  [('note("overrun", r->len);', 'note("overrun", r->len);   /* a remark */')],
    'nofit': [('no such text', 'x')],
    'twice': [('return note(', 'return NOTE(')],
    'opt':   dict(edits=[('note("overrun", r->len)', 'note("overflow", r->len)')], extra='-O1'),                # the right string, another optimisation level
}
VARIANTS.update(grid('note("free", 0)', 'note("free", {v})', v={'zero': '0', 'one': '1'}))
"""

def x3d_variants():
    """variants: hand-written variants from a specification file are compiled in copies and tabulated - the one that corrects the string
    makes kind_label match (judged match, CU +1), the same code written another way is `= str`, an edit that changes nothing is
    no-change, edits that do not fit are bad and never built; --keep leaves the edited source (a directory apply-patch takes) and the
    object, and the object of the current sources in _base/; an edit in a header compiles the CUs that include it. The sources are
    not touched."""
    p = _p(); spec = p + '/vspec.py'; keep = p + '/vkeep'; open(spec, 'w').write(VSPEC)
    d = demo.cli(p, 'variants', 'demo', spec, '--list'); L = {x['name']: x for x in d['result']['listed']}
    assert d['exit'] == 1 and [n for n in L if not L[n]['ok']] == ['nofit', 'twice'] and L['str']['files'] == ['codec.c.src'] and 'occurs 3 time(s)' in L['twice']['why'], d['result']['listed']
    d = demo.cli(p, 'variants', 'demo', spec, '--keep', keep, '-j', '4'); r = d['result']; v = {x['name']: x for x in r['variants']}
    assert d['exit'] == 0 and r['cus'] == ['codec'] and r['watched'] == ['kind_label', 'rate_limit'] and r['base']['cu'] == dict(codec=[2, 8]), (d['exit'], r.get('cus'), r.get('watched'), r['text'][-3:])
    b = r['base']['funcs']; assert b['kind_label']['state'] == 'DIFF' and b['kind_label']['d'] == 1 and b['kind_label']['bt'] == 0 and b['kind_label']['dist'] == 1 and b['rate_limit']['d'] > 0, b
    assert {n: x['judge'] for n, x in v.items()} == dict(str='match', str2='match', cut=v['cut']['judge'], noop='no-change', nofit='bad', twice='bad', opt='worse', zero='no-change', one=v['one']['judge']), {n: x['judge'] for n, x in v.items()}
    s = v['str']; assert s['dcu'] == 1 and s['cu'] == dict(codec=[3, 8]) and s['funcs']['kind_label']['state'] == 'MATCH' and s['newmatch'] == ['kind_label'] and s['edited'] == ['kind_label'] and s['other'] == [] and 'same_as' not in s, s
    assert v['str2']['same_as'] == 'str' and v['zero']['same_as'] == 'noop' and v['nofit']['why'].startswith('edit 1: the old text is not in codec.c.src') and 'expected 1' in v['twice']['why']
    c = v['cut']; assert c['judge'] in ('worse', 'better', 'same') and c['edited'] == ['rate_limit'] and c['funcs']['rate_limit']['state'] == 'DIFF' and {k_: c['funcs']['kind_label'][k_] for k_ in b['kind_label']} == b['kind_label'] and c['funcs']['kind_label']['rows_changed'] is False and c['dcu'] == 0, c
    o = v['one']; assert o['judge'] == 'worse' and o['funcs']['kind_label']['state'] == 'DIFF' and o['ddist'] > 0 and o['other'] == [] and o['moved'] >= 1, o          # (the functions behind it only moved)
    assert v['opt']['extra'] == '-O1' and v['opt']['dcu'] < 0 and v['opt']['lostmatch'] and 'same_as' not in v['opt'], v['opt']
    t = '\n'.join(r['text']); assert 'variants of demo: 9 - CU codec - watched: kind_label rate_limit' in t and 'cu 3/8 (+1)   kind_label MATCH' in t and '= str' in t and 'bad' in t, t
    assert sorted(os.listdir(keep)) == ['_base', 'cut', 'noop', 'one', 'opt', 'str', 'str2', 'zero'] and sorted(f for f in os.listdir(keep + '/str') if not f.startswith('.')) == ['codec.c.src', 'codec.o'], sorted(os.listdir(keep))
    assert sorted(f for f in os.listdir(keep + '/_base') if not f.startswith('.')) == ['codec.o'] and r['kept_base'] == keep + '/_base'                     # the current sources, compiled the same way
    assert open(keep + '/str/codec.c.src').read() == P['base']['codec.c.src'].replace('"overrun"', '"overflow"') and demo.src_state(p) == P['base']
    d = demo.cli(p, 'cmp', 'orig/demo.elf', keep + '/str/codec.o', 'kind_label', 'rate_limit', '-d'); g = {x['name']: x for x in d['result']['funcs']}
    assert g['kind_label']['grade'] == 'match' and g['rate_limit']['grade'] == 'diff' and g['rate_limit']['d'] == b['rate_limit']['d'] and g['rate_limit']['bt'] == b['rate_limit']['bt'], g
    d = demo.cli(p, 'apply-patch', 'demo', keep + '/str', '--dry-run'); assert d['result']['reason'] != 'name-mismatch' and d['result']['after']['match'] == d['result']['before']['match'] + 1, d['result']
    d = demo.cli(p, 'variants', 'demo', spec, '--only', 'str,cut', '--full', 'best', '--sort'); r = d['result']; v = {x['name']: x for x in r['variants']}       # (cached compiles; the full build of the best)
    assert list(v) == ['str', 'cut'] and v['str']['full']['match'] == r['base']['full']['match'] + 1 and v['str']['full']['identical'] is False and 'full' not in v['cut'] and r['text'][2].split()[0] == 'str', (v, r['base'])
    open(spec, 'w').write("VARIANTS = {'h': [('demo.h', '#define SLOT_MAX   100', '#define SLOT_MAX   100 ')], 'h2': [('demo.h', '#define SLOT_MAX   100', '#define SLOT_MAX   101')]}\nFUNCS = ['kind_label']\n")
    d = demo.cli(p, 'variants', 'demo', spec); r = d['result']; v = {x['name']: x for x in r['variants']}             # a header: the CUs that include it
    assert r['cus'] == ['util', 'codec', 'main'] and r['watched'] == ['kind_label'] and v['h']['judge'] == 'no-change' and v['h']['file_scope'] and v['h2']['judge'] in ('worse', 'same') and v['h2']['funcs']['kind_label']['state'] == 'DIFF', (r['cus'], v)
    d = demo.cli(p, 'variants', 'demo', spec, '--fn', 'no_such_function'); assert d['exit'] == 1 and any('no function no_such_function' in l for l in d['result']['text']), d
    d = demo.cli(p, 'variants', 'demo', 'variants_example.py'); r = d['result']; v = {x['name']: x['judge'] for x in r['variants']}            # the specification that ships with the example
    assert d['exit'] == 0 and v['overflow'] == 'match' and v['remark'] == 'no-change' and v['free0'] == 'no-change' and 'bad' not in v.values() and 'error' not in v.values() and len(v) == 6, v
    os.unlink(spec); shutil.rmtree(keep); assert demo.src_state(p) == P['base']

RSPEC = r"""FILE = 'codec.c'
FUNCS = ['find_slot', 'kind_label']
base = 'a name of this file, not BASE'
F = '\tfor (i = 0; i < n; i++) {\n'
K = '\tif (r->kind == 0) return note("free", 0);\n'
VARIANTS = {
    'eif':  [(F, '\tif (n) {} for (i = 0; i < n; i++) {\n')],                                  # an empty statement in front: the same code, the loop blocks one discriminator on
    'eif2': [(F, '\tif (n) {} if (r) {} for (i = 0; i < n; i++) {\n')],                        # and two on
    'init': [('\n\tint i;\n\n' + F, '\n\tint i = 0;\n\n\tfor (; i < n; i++) {\n')],            # as far from the original as before - with another row
    'kl2':  [(K, '\tif (r->len < 0) {} if (r->kind == 0) return note("free", 0);\n')],         # kind_label: the rows of the original, then a discriminator moves
    'join': [(K + '\treturn note("used", r->kind);\n', K[:-1] + ' return note("used", r->kind);\n\n')],
    'semi': [(F, '\t; ' + F[1:])],
    'rem':  dict(edits=[(F, F[:-1] + '   /* a remark */\n')], extra='-fdump-rtl-expand'),
}
"""

def x3e_variants_rows_keep_and_cmp_names():
    """variants counts line rows as apply-patch does - a multiset of line, discriminator and statement flag: a variant that only moves
    a discriminator is rows-only (not no-change), two variants with the same code and other discriminators are two variants, and
    the number is the one the row check of apply-patch prints. --keep leaves the dump files and the current sources compiled the
    same way (_base/), and compiles a name again when it stands for another variant. cmp takes the unit by its label, a CU by its
    name and a function by its source name."""
    p = _p(); spec = p + '/rspec.py'; keep = p + '/rkeep'; open(spec, 'w').write(RSPEC)
    d = demo.cli(p, 'variants', 'demo', spec, '--keep', keep, '--rows', '--dump', '-fdump-tree-optimized', '-j', '4'); r = d['result']; v = {x['name']: x for x in r['variants']}; t = '\n'.join(r['text'])
    assert d['exit'] == 0 and r['watched'] == ['find_slot', 'kind_label'] and r['dump'] == '-fdump-tree-optimized' and r['kept_base'] == keep + '/_base', (d['exit'], r.get('watched'), r['text'][-3:])
    b = r['base']['funcs']; assert (b['kind_label']['rows'], b['kind_label']['lines'], b['kind_label']['rows_missing'], b['kind_label']['rows_surplus']) == (0, 0, [], []) and b['find_slot']['rows'] == 5 and b['find_slot']['nrows'] > 5, b
    assert {n: x['judge'] for n, x in v.items()} == dict(eif='rows-only', eif2='rows-only', init='rows-only', kl2='rows-only', join='rows-only', semi='no-change', rem='no-change'), {n: x['judge'] for n, x in v.items()}
    k = v['kl2']['funcs']['kind_label']                                                                # the lines that have code are those of the original - the old measure saw no change
    assert (k['rows'], k['lines'], k['rows_missing'], k['rows_surplus'], k['rows_lost'], k['rows_new'], k['rows_changed']) == (2, 0, ['58/d1'], ['58/d2'], ['58/d1'], ['58/d2'], True) and v['kl2']['rowchg'] == ['kind_label'] and v['kl2']['drows'] == 2, (k, v['kl2'])
    e1, e2 = v['eif']['funcs']['find_slot'], v['eif2']['funcs']['find_slot']
    assert 'same_as' not in v['eif2'] and e1['rows'] == e2['rows'] == 7 and e1['rows_new'] == ['33/d3'] and e2['rows_new'] == ['33/d4'] and e1['rows_lost'] == e2['rows_lost'] == ['33/d2'] and e1['lines'] == e2['lines'] == b['find_slot']['lines'], (e1, e2)
    i = v['init']; assert i['drows'] == 0 and i['rowchg'] == ['find_slot'] and i['funcs']['find_slot']['rows'] == 5 and i['funcs']['find_slot']['rows_lost'] == ['33/d2'] and i['funcs']['find_slot']['rows_new'] == ['33'], i
    j = v['join']['funcs']['kind_label']; assert '58/d1!' in j['rows_surplus'] and '59' in j['rows_missing'] and j['lines'] == 1, j                 # a row that starts no statement is a row of its own
    assert v['rem']['same_as'] == 'semi' and v['semi']['rowchg'] == [] and v['rem']['extra'] == '-fdump-rtl-expand'
    assert 'kl2  ' in t and '(rows changed in kind_label)' in t and '      kind_label rows 2: the original has more of 58/d1; the rebuild has more of 58/d2   | against the baseline: lost 58/d1, new 58/d2' in t, t
    assert '      kind_label rows 0: the rows of the original, each as often (6)' in t and 'rows +0 line +0 (rows changed in find_slot)' in t and '(the current sources: _base/)' in t, t
    # the same numbers as the row check of the apply path
    d = demo.cli(p, 'apply-patch', 'demo', keep + '/kl2', '--dry-run'); a = d['result']
    assert a['rows_changed']['edited'] == [dict(func='kind_label', before=0, after=2, changed=True)] and any('kind_label 0 -> 2 (farther)' in l for l in a['text']), a['rows_changed']
    d = demo.cli(p, 'apply-patch', 'demo', keep + '/eif', '--dry-run'); assert d['result']['rows_changed']['edited'] == [dict(func='find_slot', before=5, after=7, changed=True)], d['result']['rows_changed']
    # --keep: the dumps of DUMP and of extra, the baseline, the note of what an object was compiled from
    vis = lambda x: sorted(f for f in os.listdir(keep + '/' + x) if not f.startswith('.'))
    assert sorted(os.listdir(keep)) == ['_base', 'eif', 'eif2', 'init', 'join', 'kl2', 'rem', 'semi'], sorted(os.listdir(keep))
    bf = vis('_base'); assert len(bf) == 2 and bf[1] == 'codec.o' and re.match(r'codec\.c\.\d+t\.optimized$', bf[0]) and 'find_slot' in open(keep + '/_base/' + bf[0]).read(), bf
    rf = vis('rem'); assert len(rf) == 4 and rf[0] == 'codec.c.%s' % bf[0].split('.', 2)[2] and re.match(r'codec\.c\.\d+r\.expand$', rf[1]) and rf[2:] == ['codec.c.src', 'codec.o'], rf
    assert vis('kl2') == [bf[0], 'codec.c.src', 'codec.o'] and open(keep + '/_base/codec.o', 'rb').read() != open(keep + '/kl2/codec.o', 'rb').read()
    d = demo.cli(p, 'cmp', 'orig/demo.elf', keep + '/_base/codec.o', 'kind_label', '-d'); assert d['result']['funcs'][0]['grade'] == 'diff' and d['result']['funcs'][0]['d'] == b['kind_label']['d'], d['result']['funcs']
    open(spec, 'w').write(RSPEC.replace("'kl2':  [(K, '\\tif (r->len < 0) {} if (r->kind == 0) return note(\"free\", 0);\\n')]", "'kl2':  [('note(\"overrun\", r->len)', 'note(\"overflow\", r->len)')]")); assert 'overflow' in open(spec).read()
    d = demo.cli(p, 'variants', 'demo', spec, '--keep', keep, '--only', 'kl2,semi'); r = d['result']; v2 = {x['name']: x for x in r['variants']}        # the same name and directory, another edit
    assert v2['kl2']['judge'] == 'match' and v2['semi']['judge'] == 'no-change' and vis('kl2') == ['codec.c.src', 'codec.o'] and vis('_base') == ['codec.o'], (v2['kl2']['judge'], vis('kl2'), vis('_base'))
    d = demo.cli(p, 'cmp', 'orig/demo.elf', keep + '/kl2/codec.o', 'kind_label'); assert d['result']['funcs'][0]['grade'] == 'match', d['result']['funcs']          # the object is the one of the new edit
    assert demo.src_state(p) == P['base']
    # cmp: the unit by its label, a CU by its name, a function by its source name
    d = demo.cli(p, 'cmp', 'demo.elf', 'kind_label', '-d'); c = d['result']; assert d['exit'] == 0 and c['unit'] == 'demo' and [(x['name'], x['grade'], x['cu']) for x in c['funcs']] == [('kind_label', 'diff', 'codec')], c
    d = demo.cli(p, 'cmp', 'codec', '-q'); c2 = d['result']; assert c2['unit'] == 'demo' and c2['objects'] == ['codec.o'] and {x['cu'] for x in c2['funcs']} == {'codec'} and c2['count']['diff'] >= 1, c2
    d = demo.cli(p, 'cmp', 'demo', '--cu', 'codec', '-q'); assert d['result']['objects'] == ['codec.o'] and d['result']['count'] == c2['count']
    d = demo.cli(p, 'cmp', 'demo', 'codec.o', 'kind_label'); assert d['result']['objects'] == ['codec.o'] and [x['name'] for x in d['result']['funcs']] == ['kind_label']
    for args, why in ((('democ',), 'democ is no build unit, no CU of one and no file. Forms: recoder cmp <unit> [--cu <CU>] [function...]'), (('demo', '--cu', 'nocu'), 'no CU nocu in the build copy of demo (CUs: codec main util)'),
                      (('demo', 'nofile.o'), 'no file nofile.o, and the build copy of demo has no CU nofile'), (('orig/demo.elf', 'nofile.o'), 'no file nofile.o - the second argument is the rebuilt .o')):
        d = demo.cli(p, 'cmp', *args); assert d['exit'] == 1 and any(why in l for l in d['result']['text']), (args, d['result']['text'])
    os.unlink(spec); shutil.rmtree(keep); assert demo.src_state(p) == P['base']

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

def x4b_build_script_through_the_gate():
    """apply-patch takes an edit of the build script - a file outside the sources - when `build_files` of the target names it: the
    same gate (full build in a copy before and after, link layout and SHA-256 of the linked file, backup, rebuild in place); without
    the key it is refused with the key said, --strict refuses it, a script that does not build is a build error and nothing is written."""
    import difflib
    p = _p(); bs = p + '/src/demo/build.sh'; old = open(bs).read(); w = p + '/bedit'; os.makedirs(w + '/dir', exist_ok=True)
    swap = old.replace('/out/util.o /out/codec.o /out/main.o', '/out/codec.o /out/util.o /out/main.o'); assert swap != old
    open(w + '/build.sh', 'w').write(swap)
    d = demo.cli(p, 'apply-patch', 'demo', w + '/build.sh', '--dry-run'); r = d['result']                       # not allowed by the configuration: said, with the key
    assert r['applied'] is False and r['reason'] == 'build-file-not-allowed' and r['input'] == 'build.sh' and any('build_files = ["build.sh"] in [target.demo]' in l for l in r['text']), r
    cfg = open(p + '/recoder.toml').read(); assert 'bakskip = ["_build", "_rcbuild"]' in cfg
    open(p + '/recoder.toml', 'w').write(cfg.replace('bakskip = ["_build", "_rcbuild"]', 'bakskip = ["_build", "_rcbuild"]\nbuild_files = ["build.sh"]', 1))
    d = demo.cli(p, 'apply-patch', 'demo', w + '/build.sh', '--dry-run'); r = d['result']                       # the link line with two objects in the other order: built, the linked file is another one, nothing written
    assert r['reason'] == 'dry-run' and r['files'] == [] and r['build_files'] == ['build.sh'] and r['after']['match'] == r['before']['match'] and r['layout']['sha'][0] != r['layout']['sha'][1], r
    assert any(l.startswith('changed build files (outside the sources') for l in r['text']) and any(l.strip().startswith('+$CC -nostdlib') for l in r['text']) and r['place']['order'][1] > r['place']['order'][0], r['text']
    assert open(bs).read() == old and demo.src_state(p) == P['base']
    d = demo.cli(p, 'apply-patch', 'demo', w + '/build.sh', '--dry-run', '--strict'); assert d['result']['reason'] == 'build-file-strict' and d['result']['build_files'] == ['build.sh'], d['result']
    open(w + '/b.patch', 'w').write(''.join(difflib.unified_diff(old.splitlines(True), swap.splitlines(True), 'a/src/demo/build.sh', 'b/src/demo/build.sh')))      # a diff that names the file
    d = demo.cli(p, 'apply-patch', 'demo', w + '/b.patch', '--dry-run'); assert d['result']['reason'] == 'dry-run' and d['result']['build_files'] == ['build.sh'], d['result']
    note = old.replace('set -e\ncd ', '# a comment of the test\nset -e\ncd ', 1); assert note != old
    open(w + '/dir/build.sh', 'w').write(note)                                                                # a directory of edited copies; a change that leaves the linked file as it is: applied, with a backup
    d = demo.cli(p, 'apply-patch', 'demo', w + '/dir', '--note', 'build comment'); r = d['result']
    assert r['applied'] is True and r['build_files'] == ['build.sh'] and r['layout']['sha'][0] == r['layout']['sha'][1] and open(bs).read() == note and open(r['backup'] + '/build.sh').read() == old and os.access(bs, os.R_OK), r
    open(w + '/dir/build.sh', 'w').write(old.replace('set -e\ncd ', 'set -e\nexit 3\ncd ', 1))               # a script that does not build
    d = demo.cli(p, 'apply-patch', 'demo', w + '/dir'); r = d['result']; assert r['applied'] is False and r['reason'] == 'build-error' and r['broken'] == 'edit' and open(bs).read() == note, r
    d = demo.cli(p, 'apply-patch', 'demo', w + '/keep.sh', '--as', 'build.sh') if not open(w + '/keep.sh', 'w').write(old) is None else None      # back to the script of the example, by a copy under another name
    assert d['result']['applied'] is True and open(bs).read() == old and demo.src_state(p) == P['base'], d['result']
    shutil.rmtree(w, ignore_errors=True)

def x4c_a_build_that_reads_other_sources_is_blind():
    """A build script that compiles the sources of another directory than the one it is run in (here: the project's own, by an absolute
    path) builds the current sources also in the copy the apply path builds an edit in: every figure would be that of before. The apply
    path says BUILD BLIND and judges nothing - with --dry-run, without it, with --force; with the script as it was the same edit is
    judged (the match count drops). An edit that leaves the code as it is and moves line rows is told the same way, by the object
    as a whole; and an edit that changes no object at all - a comment - cannot show whether the build compiles the copy: that is
    said (BUILD NOT CHECKED), and the edit is judged as it is."""
    p = _p(); bs = p + '/src/demo/build.sh'; old = open(bs).read(); patch = p + '/blind.patch'; rows = p + '/blind_rows.patch'; note = p + '/blind_note.patch'
    open(patch, 'w').write(demo.edit_patch(p, [('\tif (v < lo) return lo;', '\tif (v <= lo) return lo;')], 'util.c'))
    open(rows, 'w').write(demo.edit_patch(p, [('\tint i;\n\n\tfor (i = 0; i < n; i++) {', '\tint i;\n\tfor (i = 0; i < n; i++) {')]))      # find_slot: the loop one line up - the same code, other line rows
    open(note, 'w').write(demo.edit_patch(p, [('\tif (v < lo) return lo;', '\tif (v < lo) return lo;   /* as it was */')], 'util.c'))
    blind = old.replace('cd "$(dirname "$0")"', 'cd "%s/src/demo"' % p); assert blind != old
    try:
        open(bs, 'w').write(blind)
        d = demo.cli(p, 'apply-patch', 'demo', patch, '--dry-run'); r = d['result']
        assert r['applied'] is False and r['reason'] == 'build-blind' and r['build_seen']['blind'] == ['util'] and d['exit'] == 7 and any(l.startswith('! BUILD BLIND:') for l in r['text']) and not any(l.startswith('now match') for l in r['text']), (d['exit'], r)
        d = demo.cli(p, 'apply-patch', 'demo', patch, '--force'); r = d['result']
        assert r['applied'] is False and r['reason'] == 'build-blind' and demo.src_state(p) == P['base'], r                # nothing is written, also with --force
        d = demo.cli(p, 'apply-patch', 'demo', rows, '--dry-run'); r = d['result']; S = r['build_seen']                    # the code stays, the line rows move: blind all the same
        assert r['reason'] == 'build-blind' and d['exit'] == 7 and S['blind'] == ['codec'] and S['via'] == {'codec': 'debug'} and any('changes what its object carries besides the code' in l for l in r['text']), (d['exit'], r)
    finally: open(bs, 'w').write(old)
    d = demo.cli(p, 'apply-patch', 'demo', rows, '--dry-run'); r = d['result']; S = r['build_seen']                         # ... and seen by the script of the example (the object of the full build is the one the CU compiled alone gives)
    assert r['reason'] != 'build-blind' and S['cus'] == {'codec': 'seen'} and S['via'] == {'codec': 'debug'} and S['unjudged'] is None and S['warning'] == '' and d['exit'] == 0, r
    d = demo.cli(p, 'apply-patch', 'demo', note, '--dry-run'); r = d['result']; S = r['build_seen']                         # a comment: no object changes - nothing shows that the build compiled the copy, and that is said
    assert S['cus'] == {'util': 'unchanged'} and S['unjudged'] == 'unchanged' and S['warning'].startswith('BUILD NOT CHECKED: ') and any(l.startswith('warning: BUILD NOT CHECKED: ') for l in r['text']) and r['reason'] != 'build-blind' and d['exit'] == 0, r
    os.unlink(rows); os.unlink(note)
    d = demo.cli(p, 'apply-patch', 'demo', patch, '--dry-run'); r = d['result']                                             # the script of the example: the edit is seen, and judged
    assert r['reason'] == 'match-decreased' and r['after']['match'] == r['before']['match'] - 1 and d['exit'] == 0, r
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
    zero = dict(calls=[0, 0], blocks=[0, 0], extents=[0, 0], decls=[0, 0])                 # (the original has debug information: the scope trees - inlined call sites, blocks - agree as well)
    assert r['sha_ok'] == 1 and r['total'] == dict(match=14, align=0, diff=0, missing=0, renum=0, foreign=0, extra=0, scopes=zero, dies=0, attrs=0) and r['scopes'] == [] and d['result']['sha_ok'] == 1, r      # (dies: the entries of .debug_info stand in the order of the original; attrs: their attributes are the original's)
    h = lambda f: hashlib.sha256(open(f, 'rb').read()).hexdigest()
    built = p + '/.recoder/work/status/src/demo/_build/demo.elf'; assert h(built) == h(p + '/orig/demo.elf') == h(demo.fix('demo.elf'))
    d = demo.cli(p, 'lint', 'demo'); assert d['result']['findings'] == [], d['result']['findings']
    d = demo.cli(p, 'cmp', 'demo', 'find_slot', 'reset_all'); assert d['result']['count']['match'] == 2 and {x['cu'] for x in d['result']['funcs']} == {'codec'}, d['result']
    d = demo.cli(p, 'log', 'demo', '(manual)'); assert d['exit'] == 0

def x3f_type_variants():
    """variants --types: the type variants of functions are made from the sources - a local, the return type with its prototype in
    the header (the CUs that include it are compiled), a parameter, a cast; --with takes one into BASE (shown as the line (BASE))
    and sweeps on top of it - named by --only as well, the line (BASE) is its answer (it used to end with `no variant ... in the
    specification`); --emit writes them as a specification that loads; the sign column is there. And `lint` with its
    arguments in the wrong order is an argument error."""
    p = _p(); keep = p + '/tkeep'; em = p + '/tspec.py'
    d = demo.cli(p, 'variants', 'demo', '--types', 'find_slot,pick_entry', '--list'); L = {x['name']: x for x in d['result']['listed']}
    kinds = {x['types']['kind'] for x in L.values()}; whats = {(x['types']['func'], x['types']['what']) for x in L.values()}
    assert d['exit'] == 0 and all(x['ok'] for x in L.values()) and kinds == {'ret', 'param', 'local', 'cast'} and {('find_slot', 'ret'), ('find_slot', 'n'), ('find_slot', 'i'), ('pick_entry', 'idx')} <= whats, (d['exit'], kinds, whats)
    assert any(n.startswith('pick_entry.L') and '.cast_c' in n for n in L) and any('type variants (ilp32)' in n for n in d['result']['notes']) and 'find_slot.ret.long' in L and 'find_slot.arg.n.uint' in L, sorted(L)
    d = demo.cli(p, 'variants', 'demo', '--types', 'find_slot', '--kinds', 'local,ret', '--keep', keep, '--emit', em, '-j', '4'); r = d['result']; v = {x['name']: x for x in r['variants']}
    assert d['exit'] == 0 and len(v) == 4 and all(x['judge'] in ('match', 'better', 'mixed', 'suspect', 'same', 'worse', 'rows-only', 'no-change', 'illusory') and x['types']['func'] == 'find_slot' for x in v.values()), {n: x.get('judge') for n, x in v.items()}
    assert r['cus'] == ['util', 'codec', 'main'] and 'find_slot' in r['watched'] and v['find_slot.ret.uint']['files'] == ['codec.c.src', 'demo.h'] and v['find_slot.ret.uint']['types']['flip'] and not v['find_slot.ret.long']['types']['flip'], (r['cus'], v['find_slot.ret.uint']['files'])
    iv = next(n for n, x in v.items() if x['types']['what'] == 'i' and x['types']['new'] == 'long'); b = r['base']['funcs']['find_slot']
    from recoder import signs
    if signs.HAVE: assert isinstance(b.get('sign'), int) and all('sign' in x['funcs']['find_slot'] for x in v.values() if x.get('funcs')), b
    assert 'unsigned int find_slot(const struct rec *r, int n);' in open(keep + '/find_slot.ret.uint/demo.h').read() and os.path.exists(keep + '/_base/codec.o') and any(l.startswith('  note: type variants (ilp32): find_slot') for l in r['text'])
    d = demo.cli(p, 'variants', 'demo', em, '--list'); assert d['exit'] == 0 and [x['name'] for x in d['result']['listed']] == list(v) and all(x['ok'] for x in d['result']['listed']), d['result']       # the emitted specification is those variants
    d = demo.cli(p, 'variants', 'demo', '--types', 'find_slot', '--kinds', 'local', '--with', iv, '-j', '4'); r = d['result']; w = {x['name']: x for x in r['variants']}
    assert d['exit'] == 0 and r['with_base']['name'] == '(BASE)' and r['with_base']['judge'] == v[iv]['judge'] and r['notes'][0].startswith('BASE: 1 edit(s) in codec.c.src') and iv not in w, (r.get('notes'), list(w))
    assert {x['types']['new'] for x in w.values()} == {'int', 'unsigned long'} and all(x['types']['old'] == 'long' for x in w.values()) and any(l.split()[:1] == ['(BASE)'] for l in r['text']), w
    d = demo.cli(p, 'variants', 'demo', '--types', 'find_slot', '--kinds', 'local', '--with', iv, '--only', iv, '-j', '4'); r2 = d['result']                 # the variant taken into BASE, asked for by --only as well: the line (BASE) answers
    assert d['exit'] == 0 and r2['variants'] == [] and r2['with_base']['name'] == '(BASE)' and r2['with_base']['judge'] == v[iv]['judge'] and any(n.startswith('--only %s: part of BASE by --with' % iv) and 'no other variant was asked for' in n for n in r2['notes']), (d['exit'], r2.get('notes'), r2['text'][-3:])
    other = next(n for n in w if n != iv); d = demo.cli(p, 'variants', 'demo', '--types', 'find_slot', '--kinds', 'local', '--with', iv, '--only', '%s,%s' % (iv, other), '-j', '4'); r2 = d['result']
    assert d['exit'] == 0 and [x['name'] for x in r2['variants']] == [other] and any(n.startswith('--only %s: part of BASE by --with' % iv) and 'no other variant' not in n for n in r2['notes']), (r2.get('notes'), [x['name'] for x in r2['variants']])
    back = next(x for x in w.values() if x['types']['new'] == 'int'); assert back['judge'] in ('no-change', 'rows-only', 'same') or back['judge'] == v[iv]['judge'], back['judge']       # long -> int on top of BASE is the current source again
    for args, why in ((('variants', 'demo'), 'give a specification file, or --types'), (('variants', 'demo', em, '--kinds', 'ret'), '--kinds belongs to --types'), (('variants', 'demo', '--types', 'nowhere'), 'no definition of nowhere'),
                      (('variants', 'demo', '--types', 'find_slot', '--with', 'find_slot.nope'), '--with: no variant find_slot.nope'), (('variants', 'demo', '--types', 'find_slot', '--kinds', 'local', '--only', 'find_slot.nope'), 'no variant find_slot.nope in the specification (--only names variants as --list shows them'), (('lint', 'v11', 'demo'), "'v11' is no file")):
        d = demo.cli(p, *args); assert d['exit'] == 1 and any(why in l for l in d['result'].get('text', []) + d.get('text', [])), (args, d['exit'], d['result'].get('text', [])[-3:])
    d = demo.cli(p, 'lint', 'v11', 'demo'); assert any('demo is a target: the target comes first' in l for l in d['result'].get('text', []) + d.get('text', [])), d
    os.unlink(em); shutil.rmtree(keep); assert demo.src_state(p) == P['base']

def x3g_why_and_isolate():
    """why: the functions of the unit that differ come with the kind of their difference, shares, the first difference with its
    line and the size balance of the unit. isolate: the function is compiled in a copy with the other bodies taken out and has
    the bytes it has in the whole CU (else the next level is used and the reason said); its marked branches can be given a
    probability alone; --grid sweeps the branches and says per branch where the function matches or is closest - and whether
    the marked function is the reference at some probability (only then the row is read as a probability); two named branches
    are paired whatever each does alone; --inlined lists the functions the function takes in; several functions give one line
    each. The sources are not touched."""
    from recoder import why as W, isolate as IS
    p = _p()
    d = demo.cli(p, 'why', 'demo'); r = d['result']; by = {x['name']: x for x in r['funcs']}
    assert d['exit'] == 0 and r['unit'] == 'demo' and {'find_slot', 'kind_label', 'rate_limit'} <= set(by) and all(x['kind'] in W.KINDS for x in by.values()), (d['exit'], {n: x.get('kind') for n, x in by.items()})
    assert by['gain_of']['kind'] == 'align' and by['kind_label']['kind'] == 'const' and by['rate_limit']['kind'] == 'const' and sorted(r['kinds']) == sorted({x['kind'] for x in by.values()}), {n: x['kind'] for n, x in by.items()}
    f = by['find_slot']; assert f['kinds'] and abs(sum(k[1] for k in f['kinds']) - 1) < 0.02 and f['first']['at'] is not None and f['first'].get('line') and f['insns'][0] > 0 and f['cu'] == 'codec', f
    assert r['sizes']['net'] == sum((x['rsize'] or 0) - (x['osize'] or 0) for x in by.values()) and 'room' in r['sizes'] and r['sizes']['larger'] and set(W.KINDS) <= set(r['hints']) and any('differ' in l for l in r['text']), r['sizes']
    d1 = demo.cli(p, 'why', 'demo', 'find_slot'); t = '\n'.join(d1['result']['text'])
    assert d1['exit'] == 0 and [x['name'] for x in d1['result']['funcs']] == ['find_slot'] and '  kind: ' in t and 'first difference: +0x' in t and '(line ' in t and '  try [' in t and 'size:' in t, t
    d1 = demo.cli(p, 'why', 'orig/demo.elf', p + '/.recoder/work/status/src/demo/_build/codec.o', 'kind_label'); assert d1['exit'] == 0 and d1['result']['funcs'][0]['kind'] == 'const', d1['result']       # the file form
    d1 = demo.cli(p, 'why', 'demo', 'no_such_function'); assert d1['exit'] == 1 and d1['result']['funcs'][0]['kind'] is None, d1['result']
    d = demo.cli(p, 'isolate', 'demo', 'find_slot', '--grid', '--probs', '10,50,90', '-j', '4'); r = d['result']
    assert d['exit'] == 0 and r['isolated'] is True and r['level'] in IS.LEVELS and r['levels'][-1]['ok'] and r['base']['grade'] == 'diff' and r['cu'] == 'codec' and r['full_build'] in (True, None), (d['exit'], r.get('levels'), r.get('why'))
    assert r['marked']['mode'] in ('neutral', 'control') and r['probs'] == [10, 50, 90] == r['coarse'] and r['branches'] and all({'10', '50', '90'} <= set(b['cells']) and 'error' not in ''.join(map(str, b['cells'].values())) for b in r['branches']), (r['marked'], r.get('branches'))
    assert all(b['marker'] in ('neutral', 'changes', 'unverified') and (b['marker'] == 'neutral') == bool(b['same']) and (b['marker'] == 'neutral' or (not b['match'] and 'with' in b)) for b in r['branches']), [(b['k'], b['marker'], b['same']) for b in r['branches']]
    sm = r['summary']; assert sm['branches'] == len(r['branches']) and sm['trusted'] == sum(1 for b in r['branches'] if b['marker'] == 'neutral') and sm['trusted'] + len(sm['changes']) + len(sm['unverified']) == sm['branches'], sm
    assert r['now'] == 'd%d bt%d' % (r['base']['d'], r['base']['bt']) and any('read as probability: %d of %d branch(es)' % (sm['trusted'], sm['branches']) in l for l in r['text']) and any('(now %s; d = instructions that differ' % r['now'] in l for l in r['text']), r['text'][-8:]
    assert all(b['how'] in ('stmt', 'expr') for b in r['branches']) and 'statement' in r and (r['statement']['kind'] is not None or all(b['how'] == 'expr' for b in r['branches'])), (r.get('statement'), [b['how'] for b in r['branches']])
    ks = [b['k'] for b in r['branches']][:2]
    if len(ks) == 2:
        d2 = demo.cli(p, 'isolate', 'demo', 'find_slot', '--grid', '--probs', '10,50,90', '--branch', '%d,%d' % tuple(ks), '--pairs', '--inlined', '-j', '4'); r2 = d2['result']
        assert d2['exit'] == 0 and [b['k'] for b in r2['branches']] == ks and r2['pairs']['mode'] == 'named' and isinstance(r2.get('inlined'), list), (d2['exit'], r2.get('pairs'))
        assert r2['pairs']['pairs'] in (0, 1) and (r2['pairs']['pairs'] == 0 or (r2['pairs']['rows'] and r2['pairs']['jobs'] >= 0 and {x['why'] for x in r2['pairs']['rows']} == {'named'})), r2['pairs']       # (0: the two are a condition and its operand)
    assert all(isinstance(b['best'], int) and b['at'].startswith('L') for b in r['branches']) and r['dist_now'] == r['base']['dist'] > 0 and any(l.lstrip().startswith('#0 ') for l in r['text']), r['text'][-6:]
    if r['level'] != 'unit': assert r['levels'][-1]['kept'] < r['levels'][-1]['functions'], r['levels']                    # bodies were taken out
    d = demo.cli(p, 'isolate', 'demo', 'find_slot', 'rate_limit', '-j', '4'); r = d['result']
    assert d['exit'] == 0 and [x['func'] for x in r['funcs']] == ['find_slot', 'rate_limit'] and all(x['isolated'] for x in r['funcs']) and sum(r['levels'].values()) == 2 and sum(r['marked'].values()) == 2, r
    d = demo.cli(p, 'isolate', 'demo', '--all', '-j', '4'); assert d['exit'] == 0 and {'find_slot', 'rate_limit', 'kind_label'} <= {x['func'] for x in d['result']['funcs']}, d['result']
    d = demo.cli(p, 'isolate', 'demo', 'no_such_function'); assert d['exit'] == 1, d
    assert demo.src_state(p) == P['base'] and not [x for x in os.listdir(p + '/.recoder/work/search/work/demo') if x.startswith(('iso_', 'isow_', 'isoref_'))], os.listdir(p + '/.recoder/work/search/work/demo')

TESTS = [x1_env_verify, x2_status_baseline, x3_scan_todo_lint, x3b_candidate_semantic_state, x3c_candidate_line_rows, x3d_variants, x3e_variants_rows_keep_and_cmp_names, x3f_type_variants, x3g_why_and_isolate, x4_forced_regression_is_reverted, x4b_build_script_through_the_gate, x4c_a_build_that_reads_other_sources_is_blind, x5_run_finds_variants, x6_apply_variants, x7_patches_to_identical, x8_identical_finish]

def run(verbose=False, out=print, toolchain=True):
    if not demo.example_dir():
        out('  --   the example project is not part of this installation (examples/demo of a checkout) - skipped'); return 0, 0
    try: return demo.run_tests(TESTS, verbose, out, need_toolchain=TESTS, toolchain=toolchain)
    finally: demo.drop(P.pop('dir', None)); P.clear()
