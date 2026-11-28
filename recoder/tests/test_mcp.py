"""The MCP server (`recoder mcp`) over its real transport: a child process, one JSON-RPC message per line on standard input / output.

  m1-m3  need no compiler: the protocol (initialize with version negotiation, tools/list, ping, errors), the tools that work without a
         project (search_patterns, env_detect, fcmp and lint on fixture files) - each returns the same JSON document as the command line
  m4-m6  on a scratch copy of the example project (they compile; skipped without the Docker image of the example): status, fcmp, lint,
         probe, and submit_patch - accepted edits, every kind of rejection, and the automatic revert; after each rejection the sources
         are byte-identical with before
run(verbose, out) -> (passed, failed)."""
import os, json
from . import demo

TITLE = 'MCP server over stdio (protocol · tools without a project · submit_patch: accepted, rejected, reverted)'
NAMES = ['status', 'fcmp', 'lint', 'search_patterns', 'env_detect', 'probe', 'submit_patch']
P = {}

def _doc_ok(doc, cmd):
    assert doc['schema'] == 1 and doc['command'] == cmd and isinstance(doc['result'], dict) and isinstance(doc['evidence'], list) and isinstance(doc['limitations'], list), doc
    assert set(doc) == {'schema', 'command', 'argv', 'target', 'ok', 'exit', 'result', 'evidence', 'limitations', 'versions'}, sorted(doc)

def m1_protocol():
    """initialize (version negotiation), notifications, tools/list (7 tools with input schemas), ping, unknown method / tool, malformed input."""
    s = demo.Mcp()
    try:
        r = s.init('2025-06-18')['result']
        assert r['protocolVersion'] == '2025-06-18' and r['capabilities'] == {'tools': {'listChanged': False}} and r['serverInfo']['name'] == 'recoder' and 'submit_patch' in r['instructions'], r
        tl = s.request('tools/list')['result']['tools']
        assert [t['name'] for t in tl] == NAMES, [t['name'] for t in tl]
        for t in tl:
            sch = t['inputSchema']; assert sch['type'] == 'object' and t['description'] and 'include_text' in sch['properties'] and set(sch['required']) <= set(sch['properties']), t['name']
        sp = {t['name']: t for t in tl}['submit_patch']
        assert 'force' not in sp['inputSchema']['properties'] and sp['inputSchema']['required'] == ['target'] and sp['annotations']['readOnlyHint'] is False
        assert s.request('ping') == dict(jsonrpc='2.0', id=s.n, result={})
        assert s.request('no/such')['error']['code'] == -32601 and s.request('tools/call', dict(name='nope', arguments={}))['error']['code'] == -32602
        s.p.stdin.write('this is not json\n'); s.p.stdin.flush(); assert s.recv()['error']['code'] == -32700
        s.p.stdin.write(json.dumps([dict(jsonrpc='2.0', id=901, method='ping'), dict(jsonrpc='2.0', method='notifications/initialized')]) + '\n'); s.p.stdin.flush()
        assert s.recv() == [dict(jsonrpc='2.0', id=901, result={})]                                  # a batch: one answer, the notification has none
        for a, why in ((dict(query=1), 'must be of type string'), (dict(query='x', force=True), 'unknown argument'), (dict(), None)):
            doc, raw = s.tool('search_patterns', **a)
            if why: assert doc is None and raw['result']['isError'] and why in raw['result']['content'][0]['text'], raw
            else: assert doc is not None
        doc, raw = s.tool('env_detect'); assert doc is None and 'missing argument: path' in raw['result']['content'][0]['text']
        doc, raw = s.tool('env_detect', path='--help'); assert doc is None and 'must not start with' in raw['result']['content'][0]['text']
        doc, raw = s.tool('submit_patch', target='demo'); assert doc is None and 'exactly one of patch' in raw['result']['content'][0]['text']
        doc, raw = s.tool('submit_patch', target='demo', files={'../x.c': 'int a;'}); assert doc is None and 'plain file name' in raw['result']['content'][0]['text']
    finally: assert s.close() == 0
    s = demo.Mcp()                                           # an older client: its protocol revision is spoken, without structuredContent
    try:
        assert s.init('2024-11-05')['result']['protocolVersion'] == '2024-11-05'
        doc, res = s.tool('search_patterns', query='single return'); assert doc and 'structuredContent' not in res and res['isError'] is False
    finally: s.close()
    s = demo.Mcp()
    try: assert s.init('1999-01-01')['result']['protocolVersion'] == '2025-06-18'            # unknown revision: the server answers with its newest
    finally: s.close()

def m2_tools_without_project():
    """search_patterns, env_detect, fcmp and lint on files, with no project configuration: each returns the --json document of its command (evidence and limitations included)."""
    s = demo.Mcp(); elf = demo.fix('demo.elf'); obj = demo.fix('codec.o')
    try:
        s.init()
        doc, res = s.tool('search_patterns', query='single return', limit=3); _doc_ok(doc, 'pat')
        assert doc['result']['patterns'][0]['name'] == 'single_return' and doc['result']['patterns'][0]['kind'] == 'code' and res['structuredContent'] == doc, doc['result']
        assert doc['evidence'] and doc['limitations'] and doc == demo.cli(None, 'pat', 'search', 'single', 'return', '--limit', '3')          # the same document as the command line
        doc, res = s.tool('search_patterns', query='no_such_word_anywhere'); assert doc['result']['patterns'] == []
        doc, res = s.tool('env_detect', path=elf); _doc_ok(doc, 'env'); it = {x['key']: x['value'] for x in doc['result']['files'][0]['items']}
        assert it['compiler.user']['version'] == '4.9.3' and it['path.source_root'] == '/src/demo/lib' and any(l['kind'] == 'coverage' for l in doc['limitations']), it
        doc, res = s.tool('fcmp', original=elf, object=obj, only_bad=True); _doc_ok(doc, 'cmp')
        assert doc['result']['count'] == dict(match=1, align=1, diff=5, missing=2, extra=1, renum=1, foreign=0) and len(doc['result']['funcs']) == 10, doc['result']['count']
        assert any(e['kind'] == 'bytes' and e.get('orig_sha256') for e in doc['evidence']) and any(l['kind'] == 'masked' for l in doc['limitations'])
        doc, res = s.tool('fcmp', original=elf, object=obj, functions=['kind_label'], include_text=False)
        assert [x['grade'] for x in doc['result']['funcs']] == ['diff'] and 'text' not in doc['result'], doc['result']
        doc, res = s.tool('lint', original=elf, object=obj); _doc_ok(doc, 'lint')
        assert {x['func']: x['top'] for x in doc['result']['findings']} == dict(find_slot=None, pick_entry='C', kind_label='A', rate_limit='B', store_rec='A'), doc['result']['findings']
        assert any("original only: 'overflow'" in l for l in doc['result']['text']) and any(e['kind'] == 'semantic' for e in doc['evidence'])
        doc, raw = s.tool('status'); assert doc is None and raw['result']['isError'] and 'recoder.toml' in raw['result']['content'][0]['text'], raw      # a project tool without a project: a tool error, not a crash
        assert s.request('ping')['result'] == {}
    finally: assert s.close() == 0

def m3_cancel_and_order():
    """Tool calls run on a worker: a ping sent after a call is answered, the calls are answered in turn, and closing the input lets a running call finish."""
    s = demo.Mcp()
    try:
        s.init(); a = s.send('tools/call', dict(name='env_detect', arguments=dict(path=demo.fix('demo.elf')))); b = s.send('tools/call', dict(name='search_patterns', arguments=dict(query='guard')))
        c = s.send('ping'); s.p.stdin.close()
        got = {}
        for _ in range(3): m = s.recv(); got[m['id']] = m
        assert set(got) == {a, b, c} and got[c]['result'] == {} and not got[a]['result']['isError'] and not got[b]['result']['isError'], sorted(got)
        assert s.p.wait(timeout=60) == 0
    finally: s.close()

# ---------------------------------------------------------------- on the example project
def _srv():
    if 'srv' not in P:
        P['dir'] = demo.project('mcp'); P['srv'] = demo.Mcp(P['dir']); P['srv'].init(); P['base'] = demo.src_state(P['dir'])
    return P['srv'], P['dir']

def _submit(**a):
    s, p = _srv(); doc, raw = s.tool('submit_patch', target='demo', **a)
    assert doc is not None, raw
    _doc_ok(doc, 'apply-patch'); assert '--strict' in doc['argv'] and '--force' not in doc['argv'], doc['argv']
    return doc['result']

def m4_project_tools():
    """status (build), fcmp and lint on the build unit, probe - on the example project through the server."""
    s, p = _srv()
    doc, res = s.tool('status', build=True, verbose=True); _doc_ok(doc, 'status'); r = doc['result']['rows'][0]
    assert r['sha_ok'] == 0 and (r['total']['match'], r['total']['align'], r['total']['diff'], r['total']['missing']) == (5, 1, 5, 2), r
    doc, res = s.tool('status'); assert doc['result']['no_build'] is True and doc['result']['rows'][0]['total']['match'] == 5       # the record just written
    doc, raw = s.tool('status', targets=['demo']); assert doc is None and 'only used with build' in raw['result']['content'][0]['text']
    doc, res = s.tool('fcmp', target='demo', functions=['kind_label', 'reset_all', 'grow_len']); _doc_ok(doc, 'cmp')
    assert {x['name']: x['grade'] for x in doc['result']['funcs']} == dict(kind_label='diff', reset_all='missing', grow_len='match') and doc['result']['unit'] == 'demo', doc['result']['funcs']
    doc, res = s.tool('lint', target='demo', functions=['store_rec'], min_grade='A'); _doc_ok(doc, 'lint')
    assert [(x['func'], x['top']) for x in doc['result']['findings']] == [('store_rec', 'A')] and any('fold16' in l for l in doc['result']['text']), doc['result']
    demo.cli(p, 'scan', 'demo')
    doc, res = s.tool('probe', target='demo', function='find_slot', probs=[90], depth=1); _doc_ok(doc, 'probe')
    assert doc['result']['nbranch'] == 3 and any(x['ok'] and x['name'].startswith('single_return@') for x in doc['result']['natural']['found']), doc['result'].get('natural')
    assert any(e['kind'] == 'diag' for e in doc['evidence']) and demo.src_state(p) == P['base']

def m5_submit_patch_rejections():
    """submit_patch refuses, and leaves the sources untouched: a diagnostic marker, a regression, semantic drift, an illusory gain, an added call in unverified code, a patch that does not apply."""
    s, p = _srv(); same = lambda: demo.src_state(p) == P['base']
    r = _submit(patch=demo.edit_patch(p, [('if (idx >= 0 && idx < n) return', 'if (__builtin_expect(!!(idx >= 0 && idx < n), 1)) return')]))
    assert (r['applied'], r['reason']) == (False, 'diag-marker') and same(), r
    r = _submit(patch=demo.edit_patch(p, [('\tif (v < lo) return lo;', '\tif (v <= lo) return lo;')], 'util.c'), function='clamp_to', note='regression')
    assert (r['applied'], r['reason']) == (False, 'match-decreased') and r['gates']['match_decreased'] and r['after']['match'] == r['before']['match'] - 1 and same(), r
    r = _submit(patch=demo.edit_patch(p, [('note("clipped", v);', 'note("cut", v);')]))
    assert (r['applied'], r['reason']) == (False, 'lint-rejected') and r['gates']['lint_worse'][0][0] == 'rate_limit' and same(), r
    ill = [('@4\nint slot_free', '@4\nstatic int slot_free'),
           ('@27\n', '@18\nstatic __attribute__((noinline)) void wipe(struct rec *r, int keep)\n{\n\tr->buf = 0; if (!keep) r->flags = 0; r->len = 0; r->kind = 0;\n}\n'
                     'void reset_all(struct rec *r, int n)\n{\n\tint i; for (i = n - 1; i >= 0; i--) wipe(&r[i], 0); note("reset", n);\n}\n\n@27\n')]
    r = _submit(patch=demo.edit_patch(p, ill), note='wrong bodies that only fix a clone number')
    assert (r['applied'], r['reason']) == (False, 'illusory') and r['after']['match'] == r['before']['match'] + 1 and r['gates']['new_match'] == ['scale'], r
    assert set(r['gates']['edited']) == {'slot_free', 'wipe', 'reset_all'} and r['gates']['lint_worse'] == [] and same(), r['gates']
    r = _submit(patch=demo.edit_patch(p, [('\treturn r->len;\n}\n', '\treturn r->len;\n}\n\nint probe_len(struct rec *r)\n{\n\treturn note("probe", r->len);\n}\n')]))
    assert (r['applied'], r['reason']) == (False, 'call-added') and r['gates']['call_added'] == ['note'] and same(), r
    r = _submit(patch='--- codec.c.src\n+++ codec.c.src\n@@ -1,3 +1,3 @@\n no such line\n-nor this\n+x\n'); assert (r['applied'], r['reason']) == (False, 'patch-failed') and same(), r
    r = _submit(files={'codec.c.src': P['base']['codec.c.src']}); assert (r['applied'], r['reason']) == (False, 'no-change'), r
    t = '\n'.join(demo.cli(p, 'log', 'demo', '(manual)', '-n', '20')['result']['text'] + demo.cli(p, 'log', 'demo', 'clamp_to')['result']['text'])
    for w in ('diag-rejected', 'manual-rejected', 'lint-rejected', 'manual-rejected:illusory', 'manual-rejected:call-added'): assert w in t, (w, t)        # every refusal is on record
    assert 'manual:mcp:regression' in t and not os.path.exists(p + '/.recoder/work/backups'), t                                    # nothing was ever written, so nothing was backed up

def m6_submit_patch_applies_and_reverts():
    """submit_patch applies a good edit (dry run first, then for real: backup, rebuild in place, match 6 -> 9) and reverts one whose rebuild in place fails."""
    s, p = _srv(); good = open(p + '/patches/01-lint-findings.patch').read()
    r = _submit(patch=good, dry_run=True)
    assert (r['applied'], r['reason']) == (False, 'dry-run') and r['after']['match'] == 9 and r['gates']['illusory'] is False and demo.src_state(p) == P['base'], r
    r = _submit(patch=good, note='fix lint findings')
    assert r['applied'] is True and r['reason'] == 'applied' and (r['before']['match'], r['after']['match']) == (6, 9) and sorted(r['files']) == ['codec.c.src', 'demo.h'], r
    now = demo.src_state(p); assert now != P['base'] and 'note("overflow"' in now['codec.c.src'] and 'NOTE_LIMIT 250000' in now['demo.h']
    bak = r['backup']; assert os.path.isdir(bak) and open(bak + '/src/codec.c.src').read() == P['base']['codec.c.src']              # the backup holds the state before
    doc, res = s.tool('lint', target='demo'); assert not [x for x in doc['result']['findings'] if x['top'] in ('A', 'B')], doc['result']['findings']
    # the same kind of edit given as whole files; the product directory of the in-place rebuild is blocked, so that rebuild fails after the write
    new = dict(now); new['codec.c.src'] = now['codec.c.src'].replace('if (idx >= 0 && idx < n) return', 'if (idx >= 0) if (idx < n) return'); assert new != now
    open(p + '/src/demo/_rcbuild', 'w').close()
    try:
        r = _submit(files={'codec.c.src': new['codec.c.src']}, function='pick_entry')
        assert (r['applied'], r['reason']) == (False, 'reverted') and r['after']['match'] == 10 and 'error' in r['rebuilt'] and os.path.isdir(r['backup']), r
        assert demo.src_state(p) == now, 'the sources were not restored'
    finally: os.unlink(p + '/src/demo/_rcbuild')
    r = _submit(files={'codec.c.src': new['codec.c.src']}, function='pick_entry')                                               # unblocked: the very same edit goes through
    assert r['applied'] is True and (r['before']['match'], r['after']['match']) == (9, 10) and demo.src_state(p) == new, r
    doc, res = s.tool('status', build=True); r = doc['result']['rows'][0]; assert (r['total']['match'] + r['total']['align'], r['total']['diff'], r['prev']['match']) == (10, 1, 5) and doc['exit'] == 0, r
    t = '\n'.join(demo.cli(p, 'log', 'demo', '(manual)', '-n', '30')['result']['text'] + demo.cli(p, 'log', 'demo', 'pick_entry', '-n', '30')['result']['text'])
    assert 'manual-reverted' in t and 'manual:mcp:fix lint findings' in t, t

TESTS = [m1_protocol, m2_tools_without_project, m3_cancel_and_order, m4_project_tools, m5_submit_patch_rejections, m6_submit_patch_applies_and_reverts]
NEED = [m4_project_tools, m5_submit_patch_rejections, m6_submit_patch_applies_and_reverts]

def run(verbose=False, out=print, toolchain=True):
    try: return demo.run_tests(TESTS, verbose, out, need_toolchain=NEED if demo.example_dir() else NEED, toolchain=toolchain)
    finally:
        if 'srv' in P: P['srv'].close()
        demo.drop(P.pop('dir', None)); P.clear()
