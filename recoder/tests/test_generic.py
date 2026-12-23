"""Package tests - they run without fixtures: probe (finding branches, inserting markers, natural forms, prediction combination, dump
reading, the three ways a probability reaches a compiler and the patched copy of a compiler proper, the line numbers of a source with
'@N' pins and #line directives), the case guards of fall-through label groups, the provenance rule (which text is a record of
guessing, clones counted with their function), rejection of diagnostic markers on
apply, crossport porting rules (pins, applicability, helpers), line rows per function, locks between processes, finding class member functions, toolchain plug-ins (a real
compile with local, command assembly for docker / wine), linepad methods, the configuration loader, the forbidden-word check with its
allow list, environment detection helpers, evidence / limitations / JSON, the contract document.
Sources and the main DB are not changed (temporary files go to tests_tmp of the configuration). run(verbose, out) -> (passed, failed)."""
import os, re, sys, json, shutil, tempfile, inspect, subprocess
from .. import core, toolchain, probe, crossport, guards, report, contracts, config, scrub, srctext, cli, search, prov
from .. import patterns as PT
from ..tools import linepad

TITLE = 'package tests (probe · case guards · provenance rule · crossport · locks · diagnostic markers · toolchain plug-ins · linepad · configuration · scrub · env · evidence / contracts)'
C = core.C

SAMPLE = '''int f(int a, char *p)
{
@12
	int r = 0;
	if (a == -1) return -1;
	r = g(a);
	if (a > 3 && p != NULL) {
		r++;
	}
	for (r = 0; r < a; r++) h(r);
	while (1) { if (q("x(") == 0) break; }
	return r;
}'''.split('\n')

def _ctx(L=SAMPLE):
    r = core.find_func(L, 'f'); return PT.Ctx('demo', 'f', 'f', 'x.c.src', L, r[0], r[1], {'x.c.src': '\n'.join(L)}, False)

def _tmp(prefix):
    os.makedirs(C.tests_tmp, exist_ok=True); return tempfile.mkdtemp(prefix=prefix, dir=C.tests_tmp)

def _has(d, want):
    """Does dict d hold every item of want (a result that carries more keys than a test names)?"""
    return isinstance(d, dict) and all(k in d and d[k] == v for k, v in want.items())

# ---------------------------------------------------------------- case guards of label groups that are entered in several ways
ROUTE = """int route(int v)
{
	int n = 0;
	switch (v) {
	case 1:
	case 2:
	case 6:
		n += 10;
		break;
	case 7: n += 1;        // runs on
	case 8:
		n += 2;
		break;
	case 9: case 10: n += 3; break;
	case 11:
		v = 0;
	case 12:
		n += 4;
		break;
	case 13:
		if (n) break;
	case 14:
		n += 5;
		break;
	}
	return n;
}""".split('\n')

PICK = """int pick(int k, int *out)
{
	int n = 0;
	switch (mode) {
	case 1: n = step(1);
	case 2: n += 2; break;
	}
	switch (k) {
	case 1: n = step(1);
	case 2: n += 2; break;
	default: n = -1;
	case 3: n += 6; break;
	case 4: n++; break; case 5: n--; break;
	case 20: n += 7; break;
	again:
	case 21: n += 8; break;
	case 22: n = 0; goto again;
	}
	*out = n;
	return n;
}""".split('\n')

def _fctx(L, name):
    r = core.find_func(L, name); return PT.Ctx('demo', name, name, 'x.c.src', L, r[0], r[1], {'x.c.src': '\n'.join(L)}, False)

def _runs(cc, d, lines, name, extra=''):
    """Compile the function with a driver that calls it for v = -2 .. 24 and return what it prints (None when it does not compile)."""
    src = '%s/%s.c' % (d, name); exe = '%s/%s.exe' % (d, name)
    open(src, 'w').write('#include <stdio.h>\n%s\n%s\nint main(void) { int v; for (v = -2; v < 25; v++) printf("%%d:%%d ", v, route(v)); return 0; }\n' % (extra, '\n'.join(lines)))
    if subprocess.run([cc, '-O1', '-w', '-o', exe, src], capture_output=True).returncode: return None
    return subprocess.run([exe], capture_output=True, text=True, timeout=20).stdout

def g11_case_guard_entries():
    """dup_guard on a case body names every label the body can be entered with (stacked labels, a body above that runs on); no variant with `default` or a goto label on the way in; risky when the statements on the way may change the operand. The variants behave like the source (compiled and run), the guard of the last label alone does not."""
    ctx = _fctx(ROUTE, 'route'); V = {v.name: v for v in search.gen_variants(ctx, ['dup_guard'])}
    line = lambda n, k: V[n].lines[k].strip()
    assert list(V) == ['dup_guard@case:%s' % k for k in (1, 2, 6, 7, 8, 10, 11, 12, 13, 14)], list(V)
    assert line('dup_guard@case:1', 4) == 'case 1: if (v == 1) { }' and line('dup_guard@case:2', 5) == 'case 2: if (v == 2) { }'           # a label without statements: an empty guard of its own
    assert line('dup_guard@case:6', 6) == 'case 6: if (v == 1 || v == 2 || v == 6) {' and line('dup_guard@case:6', 8) == 'break; }'       # stacked labels: all of them
    assert line('dup_guard@case:7', 9) == 'case 7: if (v == 7) { n += 1; }        // runs on'                                              # (the brace goes in front of the comment)
    assert line('dup_guard@case:8', 10) == 'case 8: if (v == 7 || v == 8) {'                                                              # the body above runs on into this one
    assert line('dup_guard@case:10', 13) == 'case 9: case 10: if (v == 9 || v == 10) { n += 3; break; }'                                  # labels on one line: the guard behind the last
    assert line('dup_guard@case:12', 16) == 'case 12: if (v == 11 || v == 12) {' and line('dup_guard@case:14', 21) == 'case 14: if (v == 13 || v == 14) {'   # `if (n) break;` may run on
    assert [n.split(':')[-1] for n, v in V.items() if v.risky] == ['12'], [n for n, v in V.items() if v.risky]                             # `v = 0;` runs before the guard of case 12
    ctx = _fctx(PICK, 'pick'); P = {v.name: v for v in search.gen_variants(ctx, ['dup_guard'])}
    assert list(P) == ['dup_guard@case:1', 'dup_guard@case:2', 'dup_guard@case:1#1', 'dup_guard@case:2#1', 'dup_guard@case:20', 'dup_guard@case:22'], list(P)
    assert P['dup_guard@case:2'].risky and not P['dup_guard@case:2#1'].risky       # a call on the way in: it may change a global operand, not a parameter whose address is never taken
    assert P['dup_guard@case:2#1'].lines[9].strip() == 'case 2: if (k == 1 || k == 2) { n += 2; break; }'
    ctx = _fctx([l.replace('*out = n;', 'grab(&k);') for l in PICK], 'pick')        # ... unless its address is taken somewhere in the function
    assert {v.name: v.risky for v in search.gen_variants(ctx, ['dup_guard'])}['dup_guard@case:2#1']
    c2 = _fctx(PICK, 'pick')
    for var, body, want in (('k', 'n = step(1);', False), ('k', '*out = 0;', False), ('k', 'k = 3;', True), ('k', 'k >>= 1;', True), ('k', 'n = k++;', True), ('k', 'grab(&k);', True), ('k', 'if (k == 3 && n <= k) n = 1;', False),
                            ('mode', 'n = 1;', True), ('mode', 'if (n == 1) { }', False), ('mode', 'step(1);', True), ('p->mode', '*out = 0;', True), ('p->mode', 'p->mode = 1;', True), ('tab[k]', 'k++;', True)):
        assert PT.may_change(c2, var, [body]) == want, (var, body)
    # (case 3: `default` runs on into it; case 4 / 5: a label in the middle of a line; case 21: reached by `goto again` with any value)
    E = PT.case_entries(ctx, PT.switches(ctx)[1]); by = {tuple(e['labs']): e for e in E}
    assert by[('3',)]['entry'] == [None, '3'] and by[('4',)]['opaque'] and by[('21',)]['entry'] is None and by[('2',)]['entry'] == ['1', '2'] and by[('2',)]['before'] and by[('22',)]['entry'] == ['22'], E
    for s, want in (('break;', False), ('x(); return 1;', False), ('{ x(); break; }', False), ('x(); goto out;', False), ('if (c) { } break;', False), ('do { x(); } while (0); continue;', False),
                    ('', True), ('x();', True), ('if (c) break;', True), ('if (c) { x(); return 1; }', True), ('if (c) return 1; else return 2;', True), ('for (;;) { break; }', True),
                    ('#if A\nbreak;\n#endif', True), ('x(; break;', True), ('break; out:', True)):
        assert PT.falls_through(s) == want, s
    cc = shutil.which('cc') or shutil.which('gcc')
    if cc:                                                                            # behaviour: every variant that is not risky prints what the source prints
        d = _tmp('dg_')
        try:
            base = _runs(cc, d, ROUTE, 'base'); assert base and '6:10 ' in base and '2:10 ' in base and '7:3 ' in base, base
            for k, (n, v) in enumerate(V.items()):
                got = _runs(cc, d, v.lines, 'v%d' % k); assert got is not None, n
                assert (got == base) != v.risky, (n, got, base)
            old = list(ROUTE); old[6] = '\tcase 6: if (v == 6) {'; old[8] = '\t\tbreak; }'                # the guard of the last label alone: case 1 and case 2 no longer reach the body
            got = _runs(cc, d, old, 'old'); assert got and got != base and '6:10 ' in got and '2:10 ' not in got, got
        finally: shutil.rmtree(d, ignore_errors=True)

def g12_case_groups_that_run_on():
    """switch_default does not move `default` and case_merge does not join two bodies when a group may run on into the next one (`if (c) break;` as its last statement)."""
    S = 'int f(int v, int n)\n{\n\tswitch (v) {\n\tcase 1:\n\t\tn = g(n);\n\t\t%s\n\tdefault:\n\t\tn = 2;\n\t\tbreak;\n\tcase 3:\n\t\tn = 3;\n\t\tbreak;\n\t}\n\treturn n;\n}'
    names = lambda L, pat: [v.name for v in search.gen_variants(_fctx(L, 'f'), [pat])]
    assert names((S % 'break;').split('\n'), 'switch_default') == ['switch_default@first@2', 'switch_default@last@2']
    assert names((S % 'if (n) break;').split('\n'), 'switch_default') == [] and names((S % 'if (n) { n++; break; }').split('\n'), 'switch_default') == []
    M = 'int f(int v, int n)\n{\n\tswitch (v) {\n\tcase 1:\n\t\tn = g(n);\n%s\n\tcase 3:\n\t\tn = g(n);\n%s\n\t}\n\treturn n;\n}'
    assert names((M % ('\t\tbreak;', '\t\tbreak;')).split('\n'), 'case_merge') == ['case_merge@case1+case3@2']
    assert names((M % ('\t\tif (n)\n\t\t\tbreak;', '\t\tif (n)\n\t\t\tbreak;')).split('\n'), 'case_merge') == []      # before: g twice when n == 0; merged: once

# ---------------------------------------------------------------- provenance: which text is a record of guessing
DOC = """## round 7 app_v2 [rv:app_v2]
- (b) net_poll(d10): tried a `t` placeholder in read_frame and a guess at the order in open_port - no gain | not applied.
- **net_open matches** [rv:app_v2:net_open]: the initial value 2 is a guess (chosen by bytes), close_port was not touched.
- [rv:app_v1:net_close] guess: the order of the flags
- a plain line about read_frame
## notes
- read_frame guess under a heading that names no target
"""

def p1_prov_marks_and_mentions():
    """Provenance: a keyword line of a document makes a function bytes-only only when it carries the tag of that function for that target; a name near a keyword in prose is a mention and leaves the label alone."""
    keep = (prov.KW, prov._TMPNOISE, prov.TAG)
    prov.KW = re.compile(r'\bguess(ed)?\b|\bplaceholder\b'); prov._TMPNOISE = None; prov.TAG = 'rv'
    try:
        docs = prov.read_doc('NOTES.md', DOC, [('app_v1', ['app_v1']), ('app_v2', ['app_v2'])])
        assert [(r[0], sorted(r[1] or ()), sorted(r[3])) for r in docs] == [('NOTES.md:2', ['app_v2'], []), ('NOTES.md:3', ['app_v2'], [('app_v2', 'net_open')]), ('NOTES.md:4', ['app_v1'], [('app_v1', 'net_close')]),
                                                                           ('NOTES.md:7', [], [])], docs
        names = {'net_poll', 'read_frame', 'open_port', 'net_open', 'net_close', 'close_port'}
        N, loose = prov.doc_notes('app_v2', 'app_v2', names, docs, stop=set())
        kinds = {n: sorted({k for k, _ in v}) for n, v in N.items()}
        assert kinds == dict(net_poll=['mention'], read_frame=['mention'], open_port=['mention'], net_open=['doc'], close_port=['mention']) and not loose, kinds
        assert prov.classify('match', N['read_frame']) == 'confirmed' and prov.classify('align', N['net_poll']) == 'confirmed' and prov.classify('match', N['net_open']) == 'bytes-only'
        assert prov.classify('diff', N['read_frame']) == 'unverified' and prov.marks(N['read_frame']) == [] and len(prov.marks(N['net_open'])) == 1
        N1, _ = prov.doc_notes('app_v1', 'app_v1', names, docs, stop=set())
        assert {n: [k for k, _ in v] for n, v in N1.items()} == dict(net_close=['doc']), N1                # the tag names the target: app_v2 gets nothing from that line
        for k in prov.MARKS: assert prov.classify('match', [(k, 'x')]) == 'bytes-only', k
        for k in prov.OTHER: assert prov.classify('match', [(k, 'x')]) == 'confirmed', k
        note = prov.note_text(N['read_frame'] + [('placeholder', 'io.c:3 int pad_1;'), ('mention', 'Z1'), ('mention', 'Z2'), ('mention', 'Z3')])
        assert note.startswith('placeholder: io.c:3') and note.count(' | ') == 4 and note.endswith('mention: (+1 more lines)') and 'gain / not applied' in note, note    # marks first, a `|` of the text is no separator
        assert prov.kinds(note) == ['mention', 'placeholder'] and prov.kinds('doc: a | cut text: b | 자리표시: c') == ['doc', 'placeholder']
    finally: prov.KW, prov._TMPNOISE, prov.TAG = keep

def p2_prov_counts_functions():
    """Provenance counts the function of the source: the clones of a function are one entry with the highest label of its symbols."""
    T = prov.tally([('io', 'read_frame', 'confirmed'), ('io', 'read_frame.part.0', 'bytes-only'), ('io', '_Z4openi.constprop.3', 'confirmed'), ('io', '_Z4openi', 'unverified'),
                    ('net', 'read_frame', 'confirmed'), ('net', 'poll.isra.2.constprop.5', 'confirmed'), ('net', 'gone', None)])
    assert T == {('io', 'read_frame'): ('bytes-only', ['read_frame', 'read_frame.part.0']), ('io', '_Z4openi'): ('unverified', ['_Z4openi.constprop.3', '_Z4openi']),
                 ('net', 'read_frame'): ('confirmed', ['read_frame']), ('net', 'poll'): ('confirmed', ['poll.isra.2.constprop.5'])}, T
    assert prov.fname('f.part.12') == 'f' and prov.fname('plain') == 'plain'
    assert 'tally(' in inspect.getsource(prov.counts) and 'tally(' in inspect.getsource(prov.functions) and 'functions(key)' in inspect.getsource(prov.summary)

# ---------------------------------------------------------------- probe
def g1_branches():
    """Finding branches: if/while/for conditions and && operands; constant conditions and brackets inside strings are excluded."""
    ctx = _ctx(); B = probe.branches(ctx.L, ctx.ob)
    got = [(b['kind'], b['cond']) for b in B]
    want = [('if', 'a == -1'), ('if', 'a > 3 && p != NULL'), ('if&&', 'a > 3'), ('if&&', 'p != NULL'), ('for', 'r < a'), ('if', 'q("x(") == 0')]
    assert got == want, got

def g2_inject():
    """Inserting diagnostic markers: exact text; overlaps on one line are refused, different lines combine."""
    ctx = _ctx(); B = probe.branches(ctx.L, ctx.ob)
    N = probe.inject(ctx.L, [(B[0], 0)])
    assert N[4] == '\tif (__builtin_expect(!!(a == -1), 0)) return -1;', N[4]
    assert probe.inject(ctx.L, [(B[1], 1), (B[2], 0)]) is None
    N = probe.inject(ctx.L, [(B[2], 1), (B[3], 0)])
    assert N[6] == '\tif (__builtin_expect(!!(a > 3), 1) && __builtin_expect(!!(p != NULL), 0)) {', N[6]
    N = probe.inject(ctx.L, [(B[0], 1), (B[4], 0)])
    assert 'for (r = 0; __builtin_expect(!!(r < a), 0); r++)' in N[9] and N[2] == '@12'
    assert [l for l in N if l.startswith('@')] == ['@12']

def g3_natural_forms():
    """Natural-form candidates carry no diagnostic markers and keep the behaviour: nested duplicate guard, dead negated guard (pure expressions only)."""
    ctx = _ctx(); B = probe.branches(ctx.L, ctx.ob)
    v = list(probe.nat_dup_nested(ctx, B[0])); assert v and v[0].lines[4] == '\tif (a == -1) if (a == -1) return -1;', v and v[0].lines[4]
    v = list(probe.nat_dup_nested(ctx, B[1])); assert v and v[0].lines[6].endswith('{ if (a > 3 && p != NULL) {') and v[0].lines[8].strip() == '} }'
    v = list(probe.nat_dead_neg(ctx, B[0])); assert v and v[0].lines[5] == '\tif (a != -1) r = g(a);', v and v[0].lines[5]
    assert not list(probe.nat_dup_nested(ctx, B[5]))                       # a condition with a call is not duplicated
    probe.locate(ctx, B, core.line_map(None, ctx.fname, ctx.all, 'pad')); V = probe.natural_variants(ctx, B)
    for nm, var, kind in V:
        assert not any(m in '\n'.join(var.lines or []) for m in C.diag_markers), nm
    own = sorted(nm for nm, var, kind in V if kind == 'probe')            # named after the line of the branch as the compiler counts it (@12: `if (a == -1)` is line 13)
    assert own and all(re.search(r'#L(13|15)$', nm) for nm in own) and any(nm.startswith('nat_dead_neg@') and nm.endswith('#L13') for nm in own), own

def g4_ds_hints():
    """Prediction combination (DS) and combination hints: 28, 71 and 4 percent combine to 3.8 percent; a one-step change that lands in the 18-22 percent window is found."""
    assert abs(probe.ds([28, 71, 4]) - 3.8) < 0.1 and abs(probe.ds([28, 29]) - 13.7) < 0.1 and probe.ds([]) is None
    pool = [('call', 71.0), ('call', 29.0), ('opcode values nonequal', 72.0), ('negative return', 4.0)]
    hs = probe.hints([('opcode values nonequal', 28.0), ('call', 71.0), ('negative return', 4.0)], pool, 18, 22)
    assert any(abs(v - 20.8) < 0.1 for v, how, c in hs) and all(18 < v < 22 for v, how, c in hs), hs

def g5_profile_parse():
    """Per-bb predictions and condition line numbers are read from a profile_estimate dump and attached to the lines of the function by the (file, line) the compiler counts for them."""
    txt = ''';; Function f (f, funcdef_no=1)
Predictions for bb 2
  DS theory heuristics: 3.8%
  first match heuristics (ignored): 28.0%
  combined heuristics: 3.8%
  opcode values nonequal (on trees) heuristics: 28.0%
  call heuristics: 71.0%

f (int a)
{
  <bb 2>:
  [/x/y.c : 13:5] if (a_1 == -1)
    goto <bb 3>;
}

;; Function g (g, funcdef_no=2)
Predictions for bb 2
  combined heuristics: 50.0%
'''
    info = probe.profile_info(txt, 'f', 'f')
    assert list(info) == [2] and info[2]['comb'] == 3.8 and info[2]['line'] == 13 and info[2]['heur'] == [('opcode values nonequal', 28.0), ('call', 71.0)], info
    gl = linepad.linemap('pad', '\n'.join(SAMPLE)); assert gl[3] == 12 and gl[4] == 13 and gl[0] == 1 and gl[2] is None, gl
    ctx = _ctx(); lm = core.line_map(None, ctx.fname, ctx.all, 'pad')
    assert probe.attach(ctx, lm, probe.by_line(info, lm)) == {}                                           # line 13 of another file (y.c) is not line 13 of x.c
    info = probe.profile_info(txt.replace('/x/y.c', '/w/x.c'), 'f', 'f')
    assert probe.attach(ctx, lm, probe.by_line(info, lm)) == {4: [dict(bb=2, comb=3.8, heur=[('opcode values nonequal', 28.0), ('call', 71.0)])]}      # index 4 of the function = line 5 of x.c.src = line 13 for the compiler

def g6_diag_gate():
    """The apply path rejects diagnostic markers (no override): guards + the wiring in apply / apply-patch / crossport --apply."""
    old = {'a.c': 'int f(){\n if (x) return 1;\n}\n', 'b.c': 'y = __builtin_expect(z, 1);\n'}
    assert guards.diag_hits(old, {'a.c': old['a.c'].replace('if (x)', 'if (__builtin_expect(!!(x), 0))')}) [0][:3] == ('a.c', '__builtin_expect', 2)
    assert guards.diag_hits(old, {'b.c': old['b.c'] + 'w = 1;\n'}) == []          # a line that was already there is not a new marker
    assert not guards.check(old, {'a.c': 'int f(){ /* --param builtin-expect-probability=80 */ }'}, out=lambda *a: None)
    for fn in ('p_apply', 'p_apply_patch'):
        src = inspect.getsource(getattr(cli, fn))
        assert 'guards.check(' in src and 0 < src.find('guards.check(') < src.find('search.backup('), fn
        assert 'force' not in src[src.find('guards.check(') - 80:src.find('guards.check(') + 60], fn + ': the diagnostic-marker check is skipped with --force'
    src = inspect.getsource(cli.p_crossport); assert 'p_apply_patch(' in src and 'force=False' in src

def _fake_cc1(kind, decoy=True, slot=True, more=()):
    """Bytes shaped like a GCC compiler proper as far as tools/expectpatch looks: an ELF / PE header with one loaded range, the names of
    the first predictors, and the predictor table {name, hitrate, flags} (kind: 'elf32' | 'elf64be' | 'pe32')."""
    import struct
    names = [b'combined', b'DS theory', b'first match', b'no prediction', b'unconditional jump', b'loop iterations', b'__builtin_expect', b'guessed loop iterations', b'continue']
    rates = [(10000, 0), (10000, 0), (10000, 0), (10000, 0), (10000, 1), (10000, 1), (9996, 1), (10000, 1), (5000, 0)]
    for n_, h_, f_ in more: names.append(n_); rates.append((h_, f_))                       # (further entries behind `continue`)
    ps, bo = (8, '>') if kind == 'elf64be' else (4, '<'); pf = bo + ('Q' if ps == 8 else 'I')
    hdr = {'elf32': 52 + 32, 'elf64be': 64 + 56, 'pe32': 0x40 + 24 + 96 + 40}[kind]; va0 = 0x400000 + (0x1000 if kind == 'pe32' else 0)
    blob = b'\0'; at = {}
    for n in names: at[n] = hdr + len(blob); blob += n + b'\0'
    if decoy: at['decoy'] = hdr + len(blob); blob += b'__builtin_expect\0'                    # the name of the built-in itself, as the compiler has it a second time
    blob += b'\0' * (-len(blob) % 8)
    va = lambda off: va0 + off - (hdr if kind == 'pe32' else 0)                               # (the PE section starts behind the headers, the ELF segment at offset 0)
    tab = b''.join(struct.pack(pf, va(at[n]) if (slot or n != b'__builtin_expect') else 0) + struct.pack(bo + 'ii', h, f) for n, (h, f) in zip(names, rates))
    tab += struct.pack(pf, 0) * 2
    if decoy: tab += struct.pack(pf, va(at['decoy'])) + struct.pack(bo + 'iI', 114104, 0xce160000)     # a slot that holds the address but is no table entry
    body = blob + tab; n = hdr + len(body)
    if kind == 'elf32':
        h = b'\x7fELF\x01\x01\x01' + b'\0' * 9 + struct.pack('<HHIIIIIHHHHHH', 2, 40, 1, va0, 52, 0, 0, 52, 32, 1, 0, 0, 0) + struct.pack('<IIIIIIII', 1, 0, va0, va0, n, n, 5, 0x1000)
    elif kind == 'elf64be':
        h = b'\x7fELF\x02\x02\x01' + b'\0' * 9 + struct.pack('>HHIQQQIHHHHHH', 2, 21, 1, va0, 64, 0, 0, 64, 56, 1, 0, 0, 0) + struct.pack('>IIQQQQQQ', 1, 5, 0, va0, va0, n, n, 0x1000)
    else:
        opt = struct.pack('<H', 0x10b) + b'\0' * 26 + struct.pack('<I', 0x400000) + b'\0' * 64
        h = b'MZ' + b'\0' * 0x3a + struct.pack('<I', 0x40) + b'PE\0\0' + struct.pack('<HHIIIHH', 0x14c, 1, 0, 0, 0, 96, 0x102) + opt + b'.rdata\0\0' + struct.pack('<IIII', len(body), 0x1000, len(body), hdr) + b'\0' * 16
    assert len(h) == hdr, (kind, len(h), hdr)
    return h + body

def g7_expect_patch():
    """A compiler without --param builtin-expect-probability (GCC before 4.9) gets a probability through a diagnostic copy of its compiler
    proper: the hit rate of the "__builtin_expect" predictor is found in the table by content (ELF 32 / 64, PE; a slot that merely holds the
    address of the name is not taken) and that one number replaced. The plug-in turns the option into -B<copy> inside the work directory;
    a compiler that has the option, or no caps.expect_patch, is left alone."""
    import struct
    from ..tools import expectpatch as X
    for kind, ps in (('elf32', 4), ('elf64be', 8), ('pe32', 4)):
        b = _fake_cc1(kind); at = X.find(b)
        assert (at['hitrate'], at['ptr'], at['index']) == (9996, ps, 6), (kind, at)
        c = X.patched(b, 70); diff = [i for i in range(len(b)) if b[i] != c[i]]
        assert len(c) == len(b) and diff and set(diff) <= set(range(at['offset'], at['offset'] + 4)) and X.find(c)['hitrate'] == 7000, (kind, diff)       # one number, nothing else
        assert struct.unpack_from(at['order'] + 'i', X.patched(b, 5), at['offset'])[0] == 500
    b = _fake_cc1('elf32')
    for bad, word in ((b.replace(b'__builtin_expect', b'__builtin_expekt'), 'not a GCC compiler proper'), (_fake_cc1('elf32', slot=False), 'predictor table was not found'), (b'#!/bin/sh\n', 'neither an ELF nor a PE')):
        try: X.find(bad); raise AssertionError('found a table in: ' + word)
        except X.ExpectPatchError as e: assert word in str(e), e
    for pct in (0, 100, 250):
        try: X.patched(b, pct); raise AssertionError('accepted %d' % pct)
        except X.ExpectPatchError: pass
    d_ = _tmp('exp_')
    try:
        open(d_ + '/cc1', 'wb').write(b); open(d_ + '/cc1plus.exe', 'wb').write(_fake_cc1('pe32')); open(d_ + '/notcc', 'wb').write(b'plain text\n'); w = d_ + '/w'; os.makedirs(w)
        caps = dict(expect_prob=False, expect_patch=[d_ + '/cc1', d_ + '/cc1plus.exe']); T = dict(cus={'a': 'a.c', 'b': 'b.cpp'}, inc='')
        old = toolchain.from_config('t-old', dict(kind='local', cc='xcc', cxx='x++', caps=caps))
        assert old.expect_mode(T, 'a') == old.expect_mode(T, 'b') == old.expect_mode() == ('patch', None) and old.expect_source(T, 'b').endswith('/cc1plus.exe') and old.expect_own(T, 'a') == 99.96
        assert old.expect(T, w, 'a', '-fz --param builtin-expect-probability=70') == '-fz -B%s/' % toolchain.base.EXPECT_DIR
        cp = '%s/%s/cc1' % (w, toolchain.base.EXPECT_DIR); assert X.find(open(cp, 'rb').read())['hitrate'] == 7000 and os.access(cp, os.X_OK) and open(d_ + '/cc1', 'rb').read() == b       # the copy is patched, the compiler is not
        assert old.expect(T, w, 'b', '--param=builtin-expect-probability=55') == '-B%s/' % toolchain.base.EXPECT_DIR and X.find(open(cp + 'plus.exe', 'rb').read())['hitrate'] == 5500
        assert old.expect(T, w, 'a', '-O2') == '-O2' and old.expect(T, w, 'a', '') == ''                           # no option, nothing to do
        new = toolchain.from_config('t-new', dict(kind='local', cc='xcc', cxx='x++', caps=dict(expect_patch=caps['expect_patch'])))
        assert new.expect_mode(T, 'a') == ('param', None) and new.expect(T, w, 'a', '--param builtin-expect-probability=70') == '--param builtin-expect-probability=70' and new.expect_own(T, 'a') is None     # the compiler takes the option itself
        wn = toolchain.from_config('t-w', dict(kind='wine', image='i', exe='c:\\x\\{tool}.exe'))
        m, why = wn.expect_mode(dict(cus={'a': 'a.cpp'}), 'a'); assert m == 'fixed' and 'expect_patch' in why and wn.expect(T, w, 'a', '--param builtin-expect-probability=70').startswith('--param')
        for files, cu, word in (([d_ + '/cc1'], 'b', 'names no cc1plus'), ([d_ + '/gone/cc1'], 'a', 'cc1:'), ([d_ + '/notcc', d_ + '/cc1'], None, 'neither an ELF nor a PE')):
            m, why = toolchain.from_config('t-x', dict(kind='local', cc='c', cxx='c', caps=dict(expect_prob=False, expect_patch=files))).expect_mode(*((T, cu) if cu else ()))
            assert m == 'fixed' and word in why, (files, why)
        fake = d_ + '/fakecc'; open(fake, 'w').write('#!/bin/sh\nprintf "%s\\n" "$*" > args.txt\nls ' + toolchain.base.EXPECT_DIR + ' > seen.txt\nmkdir -p out && : > out/a.o\n'); os.chmod(fake, 0o755)
        tc = toolchain.LocalGcc('t-old2', fake, fake, c_flags='-O2', caps=caps)
        o, e = tc.compile(T, w, 'a', '--param builtin-expect-probability=85'); a = open(w + '/args.txt').read()
        assert o and e is None and ('-B%s/' % toolchain.base.EXPECT_DIR) in a and '--param' not in a and open(w + '/seen.txt').read().split() == ['cc1', 'cc1plus.exe'], (o, e, a)
        assert X.find(open(cp, 'rb').read())['hitrate'] == 8500
        o, e = toolchain.LocalGcc('t-old3', fake, fake, caps=dict(expect_prob=False, expect_patch=[d_ + '/notcc', d_ + '/cc1plus.exe'])).compile(T, w, 'a', '--param builtin-expect-probability=85')
        assert o is None and e.startswith('expect-patch:'), (o, e)                                                    # reported as a compile error of that job, with the reason
    finally: shutil.rmtree(d_, ignore_errors=True)

def g8_probe_expect_modes():
    """probe with the three ways a probability reaches the compiler (Toolchain.expect_mode). The fake function matches when its first branch
    is true 60-80 % of the time - which the compiler's own __builtin_expect (practically never / always) cannot show:
      fixed  only the two own settings are compiled; the output says why and what to configure, and that there are no hints
      patch  the configured probabilities are swept as well (the own setting stays, as 0 / 100), the window is found and hints are given;
             a control compile without markers says when the function moves with the hit rate by itself
      param  as before: the option itself, no own setting, no control."""
    import sqlite3
    t = next(iter(core.TARGETS)); fn = 'f'; ctx = _ctx(); text = '\n'.join(SAMPLE); calls = []
    con = sqlite3.connect(':memory:'); con.execute('create table functions(target, cu, func, base, state)'); con.execute('insert into functions values(?,?,?,?,?)', (t, 'x', fn, fn, 'diff'))
    class TC:
        caps = dict(expect_prob=False, dumps={})
        def __init__(self, mode): self.mode = mode
        def expect_mode(self, T=None, cu=None): return (self.mode, 'no caps.expect_patch (test)' if self.mode == 'fixed' else None)
        def expect_own(self, T, cu): return 99.96
    def fake(job, drift=False):
        tt, cu, mods, fns, extra, base = job[:6]; calls.append((bool(mods), extra))
        m = re.search(r'builtin-expect-probability=(\d+)', extra); N = int(m.group(1)) if m else None
        marks = re.findall(r'__builtin_expect\(!!\((.*?)\), (\d)\)', mods.get('x.c.src', '')); d = 40
        for cond, way in marks:
            if cond != 'a == -1': continue
            pr = (N if way == '1' else 100 - N) if N is not None else (99.96 if way == '1' else 0.04)
            d = 0 if 60 <= pr <= 80 else (30 if pr < 1 else 40)
        if not marks and drift and N == 90: d = 38
        return 'h', dict(match=5 + (d == 0), total=9, numgap=0, line=0, linebad=[], rows={}, funcs={fn: (64, 64, 'MATCH' if d == 0 else 'DIFF')}, fdiff={fn: (64, 64, d)})
    keep = (probe.db, search.resolve, core.base_dir, search.read_src, search.make_ctx, core.tc, search.evaluate, search.pool, probe.predicted)
    def go(mode, drift=False, **kw):
        L = []; calls.clear(); probe.POOL[(t, 'x')] = [('call', 71.0), ('call', 29.0), ('early return', 39.0)]
        core.tc = lambda _t: TC(mode); search.evaluate = lambda job: fake(job, drift); search.pool = lambda jobs, J: [fake(j, drift) for j in jobs]
        return probe.run(t, fn, J=1, natural=False, save=False, out=L.append, **kw), '\n'.join(L)
    try:
        probe.db = lambda: con; search.resolve = lambda _t, f: f; core.base_dir = lambda _t: '/nonexistent/base'; search.read_src = lambda _t, d=None: {'x.c.src': text}; search.make_ctx = lambda _t, f, files: ctx
        probe.predicted = lambda *a: {4: [dict(bb=2, comb=20.7, heur=[('early return', 39.0), ('call', 29.0)])]}
        r, txt = go('fixed')
        assert r['expect'] == 'fixed' and r['probs'] == [None] and r['verdict'] == 'probability-partial' and r['best']['p'] == [1] and r['hints'] is None, (r['verdict'], r['best'])
        assert set(r['branches'][0]['cells']) == {'1', '99'} and all(x == '' for m_, x in calls), r['branches'][0]['cells']          # nothing but the compiler's own setting
        assert 'only the compiler\'s own __builtin_expect setting is tried' in txt and 'expect_patch = [' in txt and 'no caps.expect_patch (test)' in txt and 'hints: not available' in txt, txt
        r, txt = go('patch')
        e = r['branches'][0]; assert r['expect'] == 'patch' and r['probs'] == list(C.probe_probs) + [None] and {'0', '100'} < set(e['cells']) and {str(x) for x in C.probe_probs} <= set(e['cells']), sorted(e['cells'])
        assert r['verdict'] == 'probability-cause' and r['best']['ok'] and min(r['best']['p']) >= 60 and max(r['best']['p']) <= 80 and e['cells']['100']['diff'] == 40 and e['cells']['0']['diff'] == 30, r['best']
        assert r['control'] and all(v == dict(ok=False, diff=40) for v in r['control'].values()) and '! control' not in txt and 'patched copy of the compiler proper' in txt
        assert r['hints'] and r['hints']['window'][0] < 60 and r['hints']['window'][1] > 80 and any('call 71%' in h['how'] for h in r['hints']['found']), r['hints']       # early return 39 % with call 71 % instead of call 29 % = 61 %
        assert '0 / 100 = the compiler\'s own __builtin_expect, 0.04 / 99.96 %' in txt and any(x == '' and m_ for m_, x in calls) and any('=65' in x for m_, x in calls)
        r, txt = go('patch', drift=True); assert '! control: without any marker the function changes with the hit rate (90:38)' in txt and r['control']['90'] == dict(ok=False, diff=38), txt
        r, txt = go('patch', probs=[0, 70, 100]); assert r['probs'] == [70, None] and r['best']['ok']                 # the copy takes 1..99; the ends are the own setting
        r, txt = go('param')
        e = r['branches'][0]; assert r['expect'] == 'param' and r['probs'] == list(C.probe_probs) and not ({'0', '100'} & set(e['cells'])) and 'control' not in r and r['best']['ok'] and r['hints'], (r['probs'], sorted(e['cells']))
        assert all(x for m_, x in calls if m_) and 'probabilities %s' % ','.join(map(str, C.probe_probs)) in txt.split('\n')[0] and 'own' not in txt.split('\n')[0] and '! ' not in txt, txt.split('\n')[0]
    finally: probe.db, search.resolve, core.base_dir, search.read_src, search.make_ctx, core.tc, search.evaluate, search.pool, probe.predicted = keep; probe.POOL.pop((t, 'x'), None)

def g9_probe_two_branches():
    """probe, two branches together. The fake function matches only when its first branch is true a little more than half of the time and
    its loop condition a little less - the product of the two (a block is moved when the path through both is likely enough) decides,
    as it does in a scheduler threshold. Neither branch gets there alone, and the branch that helps most alone is another one, so a
    search that layers a second branch onto the best single setting (its direction, its N) never compiles the setting. The pair stage
    gives each branch its own direction at every hit rate of the sweep, ranks the settings by the single-branch results, stops at the
    match, sweeps finely for the window and gives hints per branch; the number of compiles is limited."""
    import sqlite3
    t = next(iter(core.TARGETS)); fn = 'f'; ctx = _ctx(); text = '\n'.join(SAMPLE); calls = []
    con = sqlite3.connect(':memory:'); con.execute('create table functions(target, cu, func, base, state)'); con.execute('insert into functions values(?,?,?,?,?)', (t, 'x', fn, fn, 'diff'))
    class TC:
        caps = dict(expect_prob=True, dumps={})
        def expect_mode(self, T=None, cu=None): return ('param', None)
        def expect_own(self, T, cu): return None
    def fake(job):
        tt, cu, mods, fns, extra, base = job[:6]
        m = re.search(r'builtin-expect-probability=(\d+)', extra); N = int(m.group(1)) if m else None
        pr = {cond: (N if way == '1' else 100 - N) for cond, way in re.findall(r'__builtin_expect\(!!\((.*?)\), (\d)\)', mods.get('x.c.src', ''))}
        calls.append((tuple(sorted(pr.items())), N)); d = 20
        if pr.get('a == -1', 97) < 50: d = 30                                   # alone, either of the two only makes it worse on the wrong side of 50 %
        if pr.get('r < a', 3) > 50: d = 28
        if pr.get('a > 3', 50) >= 90: d = min(d, 12)                            # the best single branch: closer, no match
        if pr.get('q("x(") == 0', 50) < 10: d = 25
        if 'a == -1' in pr and 'r < a' in pr and pr['a == -1'] > 50 > pr['r < a'] and pr['a == -1'] * (100 - pr['r < a']) < 4000: d = 0
        return 'h', dict(match=5 + (d == 0), total=9, numgap=0, line=0, linebad=[], rows={}, funcs={fn: (64, 64, 'MATCH' if d == 0 else 'DIFF')}, fdiff={fn: (64, 64, d)})
    keep = (probe.db, search.resolve, core.base_dir, search.read_src, search.make_ctx, core.tc, search.evaluate, search.pool, probe.predicted)
    def go(**kw):
        L = []; calls.clear(); probe.POOL[(t, 'x')] = [('call', 71.0), ('call', 29.0), ('early return', 39.0), ('loop exit', 97.0), ('loop exit', 3.0), ('pointer', 40.0), ('pointer', 60.0)]
        return probe.run(t, fn, J=1, natural=False, save=False, out=L.append, **kw), '\n'.join(L)
    try:
        probe.db = lambda: con; search.resolve = lambda _t, f: f; core.base_dir = lambda _t: '/nonexistent/base'; search.read_src = lambda _t, d=None: {'x.c.src': text}; search.make_ctx = lambda _t, f, files: ctx
        core.tc = lambda _t: TC(); search.evaluate = fake; search.pool = lambda jobs, J: [fake(j) for j in jobs]
        probe.predicted = lambda *a: {4: [dict(bb=2, comb=97.0, heur=[('loop exit', 97.0)])], 9: [dict(bb=7, comb=3.0, heur=[('loop exit', 3.0)])]}
        brs = probe.branches(ctx.L, ctx.ob); k = {b['cond']: b['k'] for b in brs}; ka, kf, kw_, kp, kq = k['a == -1'], k['r < a'], k['a > 3 && p != NULL'], k['p != NULL'], k['q("x(") == 0']
        r, txt = go()
        assert r['best']['k'] == k['a > 3'] and not r['best']['ok'] and r['best']['diff'] == 12, r['best']                 # alone: another branch, and no match
        c = r['combo']; assert c and c['ok'] and c['diff'] == 0 and r['verdict'] == 'probability-cause', (c, r['verdict'])
        assert [(x['k'], x['dir']) for x in c['sets']] == [(ka, 1), (kf, 0)] and c['window'] == list(range(51, 64)) and c['N'] in c['window'], c    # 63 * 63 < 4000 <= 64 * 64
        assert c['sets'][0]['ps'] == list(range(51, 64)) and c['sets'][1]['ps'] == list(range(37, 50)) and c['sets'][0]['p'] + c['sets'][1]['p'] == 100, c['sets']
        assert c['cells']['64'] == dict(ok=False, diff=20, cu=5) and c['cells']['99']['diff'] == 20 and c['cells']['55']['ok'], c['cells']
        P = r['pairs']; assert P['stop'] == 'match' and P['tried'] < P['limit'] <= C.probe_max_combo and P['tried'] < P['of'] and P['tier'] == 0, P
        assert c['sets'][0]['hints']['window'] == [50, 64] and c['sets'][1]['hints']['window'] == [36, 50], (c['sets'][0]['hints'], c['sets'][1]['hints'])   # a marker keeps its side of 50 %
        assert any(h['how'] == 'replace loop exit 97% -> pointer 60%' for h in c['sets'][0]['hints']['found']) and any(h['how'] == 'replace loop exit 3% -> pointer 40%' for h in c['sets'][1]['hints']['found'])
        assert 'two-branch combination: #%d L13 (src 5) `a == -1` true 51~63%% + #%d L18 (src 10) `r < a` true 37~49%% -> match, diff 0' % (ka, kf) in txt and 'markers #%d=1, #%d=0 at hit rate N=51~63' % (ka, kf) in txt, txt
        assert 'stopped at a match' in txt and 'hints for #%d of the combination (both branches at once) (window 50-64%%' % ka in txt and 'at true-probability 51~63% + ' in txt, txt
        both = [x for x in calls if len(x[0]) == 2]; assert both and all(len(x[0]) <= 2 for x in calls) and len(both) == P['tried'] + len(c['cells']) - sum(1 for x in both[:P['tried']] if dict(x[0]).keys() == {'a == -1', 'r < a'} and dict(x[0])['a == -1'] > 50 > dict(x[0])['r < a'])
        r, txt = go(combos=0); assert r['combo'] is None and r['pairs'] == dict(tried=0, of=r['pairs']['of'], limit=0, stop='limit', tier=None) and r['verdict'] == 'probability-partial' and 'limit 0' in txt, (r['pairs'], r['verdict'])
        r, txt = go(depth=1); assert r['combo'] is None and r['pairs'] is None and 'two-branch' not in txt
        r, txt = go(refine=False); assert r['combo']['ok'] and r['combo']['window'] == [55], r['combo']['window']              # without the fine sweep: the swept hit rates only
        # the plan itself: every setting once, overlapping ranges left out, the settings whose halves are harmless alone first, a branch that never moves anything last
        probs = list(C.probe_probs); m0 = (False, 20, 5); tab = {}
        for b in brs:
            for d in (1, 0):
                for N in probs:
                    mm = fake((t, 'x', {'x.c.src': '\n'.join(probe.inject(ctx.L, [(b, d)]))}, (fn,), '--param builtin-expect-probability=%d' % N, ''))[1]; tab[(b['k'], d, N)] = (False, mm['fdiff'][fn][2], 5)
        plan = probe.pair_plan(brs, tab, probs, m0); keys = [x[1:] for x in plan]
        assert len(set(keys)) == len(keys) and all(a[0] < b[0] for a, b, N in keys) and [x[0] for x in plan] == sorted(x[0] for x in plan)
        pairs = {(a[0], b[0]) for a, b, N in keys}; assert (kw_, kp) not in pairs and (kw_, k['a > 3']) not in pairs and (k['a > 3'], kp) in pairs and len(keys) == len(pairs) * (4 * len(probs) - 3 * (50 in probs)), sorted(pairs)       # (at N = 50 the directions are one setting)
        tier = {x[1:]: x[0] for x in plan}
        assert tier[((ka, 1), (kf, 0), 55)] == 0 and tier[((ka, 0), (kf, 0), 55)] == 1 and tier[((ka, 0), (kf, 1), 55)] == 2 and tier[((ka, 1), (kp, 1), 55)] == 3 and tier[((ka, 0), (kp, 0), 55)] == 4, [tier[((ka, d1), (kf, d2), 55)] for d1 in (1, 0) for d2 in (1, 0)]
        lead = [(k['a > 3'], 1, 90)]; pl = probe.pair_plan(brs, tab, probs, m0, lead)                                   # what the best single setting is layered with comes first
        assert [x[0] for x in pl[:8]] == [-1] * 8 and pl[8][0] == 0 and all((k['a > 3'], 1) in x[1:3] and x[3] == 90 for x in pl[:8]) and sorted(x[1:] for x in pl) == sorted(keys), pl[:9]
        tab[(ka, 1, 72)] = (False, 20, 5); pl = probe.pair_plan(brs, tab, probs, m0, [(ka, 1, 72)]); del tab[(ka, 1, 72)]  # a best setting from the fine sweep: the other half was not compiled alone at that N
        assert len(pl) == len(plan) + 10 and all(x[0] == -1 and x[3] == 72 and (ka, 1) in x[1:3] for x in pl[:10]) and pl[10][3] != 72, pl[:11]
        tab[(kq, 1, 99)] = None; plan2 = probe.pair_plan(brs, tab, probs, m0)                                           # a half that does not compile alone
        assert not any(N == 99 and (kq, 1) in (a, b) for _, a, b, N in plan2) and len(plan2) == len(plan) - 2 * (len({p_ for p_ in pairs if kq in p_}))
        assert probe._ptrue(1, 70, None) == 70 and probe._ptrue(0, 70, None) == 30 and probe._ptrue(1, None, (100, 0)) == 100 and probe._ptrue(0, None, (99, 1)) == 1
    finally: probe.db, search.resolve, core.base_dir, search.read_src, search.make_ctx, core.tc, search.evaluate, search.pool, probe.predicted = keep; probe.POOL.pop((t, 'x'), None)

# A source with '@N' pins whose first stretch overflows: four blank lines too many in front of '@5', which the line generator deletes.
# Every line behind them is four lines further up in the generated file than a count through the edited file says.
PINNED = """/* dev.c - synthetic */
#include "dev.h"
static int limit = 8;
static int count;




@5
int dev_cmd(unsigned int n, char **v, struct dev *d)
{
	if (d->type == 0)
		return 0;
	trace(n, v);
	if (n == 0) return -1;
@12
	int on = 0;
	int ch = parse(v[0]);
	if (n > 2)
		on = parse(v[2]);

@20
	if (ch <= limit)
		dev_set(ch, on);
	else {
		report(d, "channel over\\n");
		return -1;
	}
	return 0;
}
""".split('\n')
# What the compiler says about it (profile_estimate dump): the conditional of each bb with the line it counts.
PINNED_DUMP = """;; Function dev_cmd (dev_cmd, funcdef_no=3, decl_uid=4100, symbol_order=3)
Predictions for bb 2
  DS theory heuristics: 61.0%
  combined heuristics: 61.0%
  call heuristics: 71.0%
  early return (on trees) heuristics: 39.0%
Predictions for bb 3
  DS theory heuristics: 61.0%
  combined heuristics: 61.0%
  call heuristics: 71.0%
  early return (on trees) heuristics: 39.0%
Predictions for bb 4
  call heuristics: 29.0%
  combined heuristics: 29.0%
Predictions for bb 6
  early return (on trees) heuristics: 39.0%
  combined heuristics: 39.0%

dev_cmd (unsigned int n, char * * v, struct dev * d)
{
  <bb 2>:
  [%(b2)s:5] if (_3 == 0)
    goto <bb 9>;
  else
    goto <bb 3>;

  <bb 3>:
  [%(b3)s:5] if (n_5(D) == 0)
    goto <bb 9>;
  else
    goto <bb 4>;

  <bb 4>:
  [%(b4)s:5] if (n_5(D) > 2)
    goto <bb 5>;
  else
    goto <bb 6>;

  <bb 6>:
  [%(b6)s:5] if (ch_9 <= limit.0_10)
    goto <bb 7>;
  else
    goto <bb 8>;
}
"""
def g13_probe_sweep_with_50():
    """probe, the sweep of hit rates. The default sweep starts at 50: a branch that has to be true between 45 and 55 % of the time
    (the fake function matches from 46 to 54 %) is found, where a sweep of 55 and up tries 45 and 55 and misses it - and the fine
    sweep goes on on both sides of 50. At N = 50 both directions of a marker are the same compile: it is run once per branch, and
    once per pair of branches. A probability below 50 given by hand is the hit rate 100 - p of the other direction (5,30,50,70,95
    -> 50,70,95: no setting twice, also when the CU match count moves with the hit rate for other reasons - two settings for one
    true-probability used to leave the best result without a probability, and the hints without a window). A branch with one
    heuristic that wants 50 %: removing it is a hint (no prediction left), with how an opcode prediction is taken off; a sweep
    from the configuration that has no 50 is said."""
    import sqlite3
    assert probe.fold([5, 15, 30, 50, 70, 85, 95]) == [50, 70, 85, 95] and probe.fold([55, 45, 55]) == [55] and probe.fold([0, 70, 100]) == [70, 100] and probe.fold(config.DEFAULT_PROBS) == list(config.DEFAULT_PROBS)
    assert config.DEFAULT_PROBS[0] == 50 and all(x > 50 for x in config.DEFAULT_PROBS[1:])
    pool = [('call', 71.0), ('call', 29.0), ('opcode values positive', 27.0)]
    hs = probe.hints([('opcode values positive', 27.0)], pool, 45, 75); assert (50.0, 'remove opcode values positive 27%', []) in hs and probe.ds([]) is None, hs
    assert not any(not c for v, how, c in probe.hints([('opcode values positive', 27.0)], pool, 20, 40))          # 50 % is outside that window
    t = next(iter(core.TARGETS)); fn = 'f'; ctx = _ctx(); text = '\n'.join(SAMPLE); calls = []
    con = sqlite3.connect(':memory:'); con.execute('create table functions(target, cu, func, base, state)'); con.execute('insert into functions values(?,?,?,?,?)', (t, 'x', fn, fn, 'diff'))
    class TC:
        caps = dict(expect_prob=True, dumps={})
        def expect_mode(self, T=None, cu=None): return ('param', None)
        def expect_own(self, T, cu): return None
    def fake(job):
        tt, cu, mods, fns, extra, base = job[:6]
        m = re.search(r'builtin-expect-probability=(\d+)', extra); N = int(m.group(1)) if m else None
        marks = re.findall(r'__builtin_expect\(!!\((.*?)\), (\d)\)', mods.get('x.c.src', '')); calls.append((tuple(marks), N)); d = 40
        for cond, way in marks:
            if cond == 'a == -1': d = 0 if 45 < (N if way == '1' else 100 - N) < 55 else 40
        other = 5 + (N is not None and N >= 60)                      # the CU match count moves with the hit rate (a __builtin_expect of another function)
        return 'h', dict(match=other + (d == 0), total=9, numgap=0, line=0, linebad=[], rows={}, funcs={fn: (64, 64, 'MATCH' if d == 0 else 'DIFF')}, fdiff={fn: (64, 64, d)})
    keep = (probe.db, search.resolve, core.base_dir, search.read_src, search.make_ctx, core.tc, search.evaluate, search.pool, probe.predicted, C.probe_probs, C.raw)
    def go(**kw):
        L = []; calls.clear(); probe.POOL[(t, 'x')] = pool
        return probe.run(t, fn, J=1, natural=False, save=False, out=L.append, **kw), '\n'.join(L)
    try:
        probe.db = lambda: con; search.resolve = lambda _t, f: f; core.base_dir = lambda _t: '/nonexistent/base'; search.read_src = lambda _t, d=None: {'x.c.src': text}; search.make_ctx = lambda _t, f, files: ctx
        core.tc = lambda _t: TC(); search.evaluate = fake; search.pool = lambda jobs, J: [fake(j) for j in jobs]
        probe.predicted = lambda *a: {4: [dict(bb=2, comb=27.0, heur=[('opcode values positive', 27.0)])]}
        brs = probe.branches(ctx.L, ctx.ob); nb = len(brs); ka = next(b['k'] for b in brs if b['cond'] == 'a == -1')
        r, txt = go(probs=list(config.DEFAULT_PROBS))                                     # the default sweep
        b = r['best']; e = next(x for x in r['branches'] if x['k'] == ka)
        assert r['probs'] == list(config.DEFAULT_PROBS) and b['ok'] and b['k'] == ka and b['p'] == list(range(46, 55)) and r['verdict'] == 'probability-cause', (r['probs'], b)
        assert e['cells']['50']['ok'] and not e['cells']['45']['ok'] and not e['cells']['55']['ok'] and e['cells']['47']['dir'] == 0 and e['cells']['53']['dir'] == 1, e['cells']
        one = [c for c in calls if len(c[0]) == 1 and c[1] == 50]; assert len(one) == nb and all(c[0][0][1] == '1' for c in one), one          # 50: one compile per branch, written with direction 1
        assert sum(1 for c in calls if len(c[0]) == 1 and c[1] in config.DEFAULT_PROBS) == nb * (2 * len(config.DEFAULT_PROBS) - 1)
        assert r['hints'] and r['hints']['window'] == [45, 55] and [h for h in r['hints']['found'] if h['p'] == 50.0 and h['combo'] == [] and h['how'] == 'remove opcode values positive 27%'], r['hints']
        assert 'no heuristic left (50%)' in txt and 'non-short-circuit `&`' in txt and 'at true-probability 46~54%' in txt and 'note: the sweep' not in txt, txt
        r, txt = go(probs=[55, 65, 75, 85, 90, 95, 99], refine=False)                    # the sweep without 50: 45 and 55 are tried, the window between them is not
        assert not r['best']['ok'] and r['verdict'] == 'not-probability' and '50' not in next(x for x in r['branches'] if x['k'] == ka)['cells'], r['best']
        r, txt = go(probs=[5, 15, 30, 50, 70, 85, 95])                                    # probabilities on both sides of 50: folded, every true-probability compiled once
        e = next(x for x in r['branches'] if x['k'] == ka)
        assert r['probs'] == [50, 70, 85, 95] and r['best']['ok'] and r['best']['p'] and 50 in r['best']['p'] and r['hints'] and r['hints']['window'][0] < 50 < r['hints']['window'][1], (r['probs'], r['best'], r['hints'])
        assert {'5', '15', '30', '50', '70', '85', '95'} <= set(e['cells']) and 'the sweep is 50,70,85,95 - true-probabilities 5,15,30,50,70,85,95' in txt, (sorted(e['cells']), txt.split('\n')[1])
        assert len({c for c in calls if len(c[0]) == 1}) == len([c for c in calls if len(c[0]) == 1]), 'a setting compiled twice'
        for x in r['branches']: assert x['best'] is None or x['best']['p'], x                 # the best result of a branch always has a probability
        # two branches at N = 50: one setting per pair (the plan), compiled with direction 1 for both
        probs = [50, 55, 90]; m0 = (False, 40, 5); tab = {(b_['k'], d, N): (False, 40, 5) for b_ in brs for d in (1, 0) for N in probs}
        plan = probe.pair_plan(brs, tab, probs, m0); at50 = [x for x in plan if x[3] == 50]; npair = len({(x[1][0], x[2][0]) for x in plan})
        assert at50 and len(at50) == npair and all(x[1][1] == 1 and x[2][1] == 1 for x in at50) and len(plan) == npair * 9, (len(at50), npair, len(plan))
        C.probe_probs = (55, 65, 75); C.raw = dict(C.raw, probe=dict(probs=[55, 65, 75]))  # a configured sweep without 50 and no match: said once
        r, txt = go(refine=False); assert 'note: the sweep of [probe] probs has no 50' in txt and '50,55,65,75,85,90,95,99' in txt, txt
        r, txt = go(probs=[55, 65, 75], refine=False); assert 'note: the sweep' not in txt                         # (given by hand: the choice of the caller)
    finally: probe.db, search.resolve, core.base_dir, search.read_src, search.make_ctx, core.tc, search.evaluate, search.pool, probe.predicted, C.probe_probs, C.raw = keep; probe.POOL.pop((t, 'x'), None)

def _pinned_dump(*where):
    """The dump with the conditionals of bb 2, 3, 4 and 6 at the given lines (a number = that line of /w/dev/dev.c, or 'path : line')."""
    s = PINNED_DUMP
    for b, w in zip((2, 3, 4, 6), where): s = s.replace('%%(b%d)s' % b, w if isinstance(w, str) else '/w/dev/dev.c : %d' % w)
    return s

def g10_line_numbers():
    """One numbering for every line probe names: the line as the compiler counts it. A branch gets the prediction of its own bb also behind
    a stretch of '@N' pins that overflows and behind a #line directive; the line of the edited file is given next to it where it differs."""
    L = PINNED; text = '\n'.join(L); r = core.find_func(L, 'dev_cmd'); idx = lambda frag: next(i for i, l in enumerate(L) if frag in l)
    i_type, i_n0, i_n2, i_ch = idx('d->type == 0'), idx('n == 0'), idx('n > 2'), idx('ch <= limit')
    # ---- the map is the generator: each line of the edited file is where the generated text has it, for every method that accepts the text
    for m in ('trim', 'fit', 'fit-tail'):
        G = linepad.METHODS[m](text).split('\n'); gl = linepad.linemap(m, text)
        assert [gl[i] for i in (r[0], i_type, i_n0, i_n2, i_ch)] == [5, 7, 10, 14, 20] and gl[8] is None and gl[4:8] == [None] * 4, (m, gl)
        assert all(g is None or g > len(G) or G[g - 1] == L[i] for i, g in enumerate(gl)), m
    assert (i_n0 + 1, i_n2 + 1) == (15, 19)                                   # the lines of the edited file: not the numbers the compiler has for them
    try: linepad.linemap('pad', text); raise AssertionError('pad accepted a passed line')
    except linepad.LinepadError: pass
    lm = core.line_map(None, 'dev.c.src', L, 'fit-tail')
    assert lm.exact and not lm.same and lm.name == 'dev.c' and lm.cc[i_n0] == ('dev.c', 10) and lm.gen[i_n0] == 10 and lm.cc[8] is None
    assert lm.label(i_n0) == 'L10' and lm.where(i_n0) == 'L10 (src 15)' and lm.where(0) == 'L1' and lm.back()[('dev.c', 14)] == [i_n2] and 'L = line of dev.c as compiled' in lm.legend() and '(src N) = its line in dev.c.src' in lm.legend()
    lp = core.line_map(None, 'dev.c.src', L, 'pad')                           # a text the generator rejects: numbered by the pins alone, and said so
    assert not lp.exact and 'already passed' in lp.why and lp.cc[i_n0] == ('dev.c', 10) and 'approximate' in lp.legend(), (lp.exact, lp.why)
    # lines the generator joins share a line (fit: no blank line left to delete in front of '@4', so the two shortest neighbours are joined)
    J = ['static int pick_one_of_two(int a)', '{ int nothing_to_see_here = 0;', '\tif (a) x();', '\tif (!a) y();', '@4', '\treturn 0;', '}']; jl = linepad.linemap('fit', '\n'.join(J))
    assert jl == [1, 2, 3, 3, None, 4, 5] and linepad.fit('\n'.join(J)).split('\n')[2] == '\tif (a) x(); if (!a) y();' and linepad.approx(J) == [1, 2, 3, 4, None, 4, 5], jl
    cj = PT.Ctx('demo', 'g', 'pick_one_of_two', 'j.c.src', J, 0, 6, {'j.c.src': '\n'.join(J)}, False); lj = core.line_map(None, 'j.c.src', J, 'fit')
    aj = probe.attach(cj, lj, {('j.c', 3): [dict(bb=2, comb=50.0, heur=[]), dict(bb=3, comb=40.0, heur=[])], ('j.c', 4): [dict(bb=9, comb=1.0, heur=[])]})
    assert {i: [q['bb'] for q in v] for i, v in aj.items()} == {2: [2, 3], 3: [2, 3], 5: [9]} and lj.back()[('j.c', 3)] == [2, 3], aj      # two branches on one line of the compiler: both get both (no telling them apart, so no hint)
    t0 = next(iter(core.TARGETS)); assert crossport.linenos(J) == linepad.approx(J) and crossport.linenos(L, t0, 'dev.c.src')[i_n0] == core.line_map(t0, 'dev.c.src', L).gen[i_n0] == 10
    assert crossport.linenos(L, t0, 'dev.c')[i_n0] == i_n0 + 1                # not a .src: the file is compiled as it is
    # ---- #line: the compiler counts on from the directive, under the name it gives
    P = ['int a;', '#line 300 "gen/table.y"', 'int b;', '/*', '#line 7', '*/', 'int c;', '# 40 "other.c" 2', 'int d;', '#line 90', 'int e;']
    assert srctext.presumed(P) == [(None, 1), (None, 2), ('table.y', 300), ('table.y', 301), ('table.y', 302), ('table.y', 303), ('table.y', 304), ('table.y', 305), ('other.c', 40), ('other.c', 41), ('other.c', 90)], srctext.presumed(P)
    assert srctext.presumed(['a', 'b', 'c'], [3, None, 4]) == [(None, 3), None, (None, 4)]
    pl = core.line_map(None, 'p.c', P); assert not pl.same and pl.label(0) == 'L1' and pl.where(2) == 'table.y:300 (src 3)' and pl.back()[('other.c', 90)] == [10] and '#line directives applied' in pl.legend()
    assert core.line_map(None, 'q.c', ['int a;', 'int b;']).same and core.line_map(None, 'q.c', ['int a;']).legend() == 'L = line of q.c'
    # ---- the prediction of a branch is that of its own bb
    ctx = PT.Ctx('demo', 'dev_cmd', 'dev_cmd', 'dev.c.src', L, r[0], r[1], {'dev.c.src': text}, False)
    info = probe.profile_info(_pinned_dump(7, 10, 14, 20), 'dev_cmd', 'dev_cmd'); assert {b: d['line'] for b, d in info.items()} == {2: 7, 3: 10, 4: 14, 6: 20}, info
    at = probe.attach(ctx, lm, probe.by_line(info, lm)); bbs = {i + ctx.a: [q['bb'] for q in v] for i, v in at.items()}
    assert bbs == {i_type: [2], i_n0: [3], i_n2: [4], i_ch: [6]} and at[i_n0 - ctx.a] == [dict(bb=3, comb=61.0, heur=[('call', 71.0), ('early return', 39.0)])], bbs   # (counted through the edited file without going back at '@5', `n == 0` is on 14 - the line of `n > 2`, bb 4, 29 %)
    B = probe.locate(ctx, probe.branches(ctx.L, ctx.ob), lm)
    assert [(b['cond'], b['line'], b['src'], b['at'], b['file']) for b in B] == [('d->type == 0', 7, 12, 'L7 (src 12)', 'dev.c'), ('n == 0', 10, 15, 'L10 (src 15)', 'dev.c'), ('n > 2', 14, 19, 'L14 (src 19)', 'dev.c'), ('ch <= limit', 20, 23, 'L20 (src 23)', 'dev.c')], B
    assert probe._dump_line(info[3], lm, lm.back()) == '10 (src 15)' and probe._dump_line(info[3], None, {}) == '10' and probe._dump_line(dict(line=None, file=None), lm, {}) == '?'
    # the same function without pins (a plain .c): one numbering, nothing in brackets
    N = [l for l in L if not l.startswith('@')]; rn = core.find_func(N, 'dev_cmd'); cn = PT.Ctx('demo', 'dev_cmd', 'dev_cmd', 'dev.c', N, rn[0], rn[1], {'dev.c': '\n'.join(N)}, False); ln = core.line_map(None, 'dev.c', N)
    Bn = probe.locate(cn, probe.branches(cn.L, cn.ob), ln); assert [(b['line'], b['src'], b['at']) for b in Bn] == [(11, 11, 'L11'), (14, 14, 'L14'), (17, 17, 'L17'), (20, 20, 'L20')], Bn
    an = probe.attach(cn, ln, probe.by_line(probe.profile_info(_pinned_dump(11, 14, 17, 20), 'dev_cmd', 'dev_cmd'), ln))
    assert {i + cn.a + 1: [q['bb'] for q in v] for i, v in an.items()} == {11: [2], 14: [3], 17: [4], 20: [6]}, an
    # behind a #line the dump names the other file: the branch is found there, not at the same number of this file
    Q = N[:rn[0] + 5] + ['#line 500 "gen/rules.y"'] + N[rn[0] + 5:]; rq = core.find_func(Q, 'dev_cmd'); cq = PT.Ctx('demo', 'dev_cmd', 'dev_cmd', 'dev.c', Q, rq[0], rq[1], {'dev.c': '\n'.join(Q)}, False); lq = core.line_map(None, 'dev.c', Q)
    Bq = probe.locate(cq, probe.branches(cq.L, cq.ob), lq); assert [(b['file'], b['line'], b['at']) for b in Bq][:2] == [('dev.c', 11, 'L11'), ('rules.y', 500, 'rules.y:500 (src 15)')] and Bq[2]['at'] == 'rules.y:503 (src 18)', Bq
    dq = _pinned_dump(11, '/w/dev/gen/rules.y : 500', '/w/dev/dev.c : 503', 20)                                # bb 4 on line 503 of dev.c itself: not the branch on rules.y:503
    aq = probe.attach(cq, lq, probe.by_line(probe.profile_info(dq, 'dev_cmd', 'dev_cmd'), lq)); assert [q['bb'] for q in aq[Bq[1]['i']]] == [3] and Bq[0]['i'] in aq and Bq[2]['i'] not in aq, aq
    # ---- probe.run: the branch list, the verdict and the hints speak of that line and that prediction
    import sqlite3
    t = t0; fn = 'dev_cmd'; d_ = _tmp('ln_')
    con = sqlite3.connect(':memory:'); con.execute('create table functions(target, cu, func, base, state)'); con.execute('insert into functions values(?,?,?,?,?)', (t, 'x', fn, fn, 'diff'))
    class TC:
        caps = dict(expect_prob=True, dumps=dict(profile='-fdump-tree-profile_estimate-details-lineno'))
        def expect_mode(self, T=None, cu=None): return ('param', None)
        def expect_own(self, T, cu): return None
    def fake(job):
        tt, cu, mods, fns, extra, base = job[:6]
        m = re.search(r'builtin-expect-probability=(\d+)', extra); N_ = int(m.group(1)) if m else None
        pr = {cond: (N_ if way == '1' else 100 - N_) for cond, way in re.findall(r'__builtin_expect\(!!\((.*?)\), (\d)\)', mods.get('dev.c.src', ''))}
        d = 0 if 39 <= pr.get('n == 0', 61) <= 48 else 13                                # the function matches when the early return is taken a little less than half of the time
        return 'h', dict(match=5 + (d == 0), total=9, numgap=0, line=0, linebad=[], rows={}, funcs={fn: (64, 64, 'MATCH' if d == 0 else 'DIFF')}, fdiff={fn: (64, 64, d)})
    def dumped(tt, cu, flags, tag):
        w = d_ + '/dump'; os.makedirs(w, exist_ok=True); open(w + '/dev.c.033t.profile_estimate', 'w').write(_pinned_dump(7, 10, 14, 20)); return w, dict(profile=w + '/dev.c.033t.profile_estimate'), None
    keep = (probe.db, search.resolve, core.base_dir, search.read_src, search.make_ctx, core.tc, search.evaluate, search.pool, probe._dump_compile, core.src_name, probe._src_lines, core.line_map)
    try:
        probe.db = lambda: con; search.resolve = lambda _t, f: f; core.base_dir = lambda _t: '/nonexistent/base'; search.read_src = lambda _t, d=None: {'dev.c.src': text}; search.make_ctx = lambda _t, f, files: ctx
        core.tc = lambda _t: TC(); search.evaluate = fake; search.pool = lambda jobs, J: [fake(j) for j in jobs]; probe._dump_compile = dumped; core.src_name = lambda _t, s: s
        core.line_map = lambda _t, f, lines, method=None: keep[-1](None, f, lines, 'fit-tail')                 # (the method of the synthetic source, whatever the configured targets use)
        out = []; res = probe.run(t, fn, J=1, natural=False, save=False, out=out.append); txt = '\n'.join(out)
        e = {x['cond']: x for x in res['branches']}; b = res['best']
        assert res['gen_file'] == 'dev.c' and res['file'] == 'dev.c.src' and res['lines'] == 'exact' and (b['cond'], b['line'], b['src_line'], b['file'], b['at']) == ('n == 0', 10, 15, 'dev.c', 'L10 (src 15)'), b
        assert [(x['line'], x['src_line'], [q['bb'] for q in x['pred']]) for x in res['branches']] == [(7, 12, [2]), (10, 15, [3]), (14, 19, [4]), (20, 23, [6])], res['branches']
        assert b['pred'] == [dict(bb=3, comb=61.0, heur=[('call', 71.0), ('early return', 39.0)])] and res['verdict'] == 'probability-cause' and min(b['p']) >= 39 and max(b['p']) <= 48, b
        assert 'L10 (src 15) if     n == 0' in txt and 'prediction for the current source (bb 3): true 61%  <- call 71%, early return 39%' in txt and 'L = line of dev.c as compiled' in txt, txt
        assert '`n == 0` at true-probability 39~48%, diff 13->0 (prediction for the current source 61%)' in txt, txt
        h = res['hints']; assert h and h['current']['comb'] == 61.0 and any(x['how'] == 'remove call 71%' and x['p'] == 39.0 for x in h['found']) and 'now 61% = call 71% + early return 39%' in txt, h
        probe._src_lines = lambda _t, _f: (lm, lm.back()); r2 = probe.dump(t, fn, out=lambda x: None)           # --dump names the same two numbers
        assert r2['profile'][:2] == ['bb 2   line 7 (src 12) predicted true  61.0%  <- call 71%, early return 39%', 'bb 3   line 10 (src 15) predicted true  61.0%  <- call 71%, early return 39%'] and len(r2['profile']) == 4 and r2['line_note'].startswith('line = line of dev.c as compiled'), r2['profile']
    finally:
        probe.db, search.resolve, core.base_dir, search.read_src, search.make_ctx, core.tc, search.evaluate, search.pool, probe._dump_compile, core.src_name, probe._src_lines, core.line_map = keep
        probe.POOL.pop((t, 'x'), None); shutil.rmtree(d_, ignore_errors=True)

# ---------------------------------------------------------------- crossport
BEF = ['int f(int a)', '{', '@20', '\tint i, n;', '\tfor (i = 0; i < a; i++) {', '\t\tn += i;', '\t}', '@30', '\tif (n) return 1;', '\treturn 0;', '}']
AFT = ['int f(int a)', '{', '@20', '\tint n, k;', '\tfor (k = 0; k < a; k++) {', '\t\tn += k;', '\t}', '@30', '\tif (n) return 1;', '\tif (n) return 1;', '\treturn 0;', '}']
def h1_port_exact():
    """When the destination text equals the text before the change: mode lines = the text after the change, mode keep = line count and @N lines as they are (added lines appended to the previous line)."""
    D = dict((lab, N) for lab, N, pv in crossport.port(list(BEF), BEF, AFT))
    assert [x[1] for x in crossport.code(D['all2.lines'])] == [x[1] for x in crossport.code(AFT)], D.get('all2.lines')
    K = D['all2.keep']; assert len(K) == len(BEF) and [l for l in K if l.startswith('@')] == ['@20', '@30'] and [i for i, l in enumerate(K) if l.startswith('@')] == [2, 7], K
    assert ' '.join(x[1] for x in crossport.code(K)) == ' '.join(x[1] for x in crossport.code(AFT)), K          # only the line breaks differ, the text is the same
    assert set(D) >= {'h0.keep', 'h1.keep'} and crossport.port(list(AFT), BEF, AFT) == []          # no candidate when already equal

def h2_port_other_version():
    """For another variant (slightly different surroundings) only hunks whose neighbouring lines agree are carried over, and the function head is left alone. Nothing is carried over when several places fit."""
    T = ['long f(int a, int b)', '{', '\tint i, n;', '\tb = 0;', '\tfor (i = 0; i < a; i++) {', '\t\tn += i;', '\t}', '\tif (n) return 1;', '\treturn 0;', '}']
    D = crossport.port(T, BEF, AFT)
    assert D and all(N[0] == 'long f(int a, int b)' for lab, N, pv in D), D
    assert any('if (n) return 1; if (n) return 1;' in ' '.join(x[1] for x in crossport.code(N)) for lab, N, pv in D)
    assert all('int i, n;' in N[2] for lab, N, pv in D)          # a hunk with another line (b = 0;) in between is not carried over
    assert crossport._place(['x', 'a', 'y', 'x', 'a', 'y'], ['x', 'a', 'y'], 1, 2) is None           # the same place twice
    assert crossport._place(['p', 'a', 'q'], ['x', 'a', 'y'], 1, 2) is None                            # both neighbours differ
    hb = crossport.port(['int f(void)', '{', '\treturn 0;', '}'], ['int f(void)', '{', '\treturn 0;', '}'], ['long f(void)', '{', '\treturn 0;', '}'])
    assert hb == [], hb

def h3_families():
    """Families: all members of [families] of the configuration are registered targets, family_of leaves out the target itself and --all gives all. run does not write to the sources."""
    for fam, ts in C.families.items():
        assert all(t in core.TARGETS for t in ts), fam
        for t in ts: assert t not in crossport.family_of(t) and set(crossport.family_of(t)) >= set(ts) - {t}, (fam, t)
    for t in list(core.TARGETS)[:1]: assert set(crossport.family_of(t, True)) == set(core.TARGETS) - {t}
    src = inspect.getsource(crossport.run)
    assert 'apply-patch' in src and 'srcroot' not in src and "open(core.tdir" not in src

def h4_source_queries():
    """The queries that pick the source functions run on the project DB with every state of OKST (the placeholders follow the tuple), and
    --any-state widens the choice: it is a superset of the matching functions and leaves out functions without a body in the rebuild."""
    con = core.db()
    assert crossport.OKSQL.count('?') == len(crossport.OKST) and search.LEGACY_GUESS in crossport.OKST
    for t in list(core.TARGETS)[:3]:
        ok = crossport._source_funcs(con, t); every = crossport._source_funcs(con, t, True)
        assert set(ok) <= set(every), t
        assert set(every) == {r[0] for r in con.execute("select base from functions where target=? and state not in ('missing','foreign','extra')", (t,))}, t
        assert crossport.backup_changes(t, only=['no_such_function_']) == [] and crossport.backup_changes(t, only=['no_such_function_'], any_state=True) == []
    src = inspect.getsource(crossport); assert 'in (?,?,?)' not in src                    # no hand-counted placeholder list
    p = cli.build_parser().parse_args(['crossport', 'x', '--any-state']); assert p.any_state and 'any_state=' in inspect.getsource(cli.p_crossport)

# two variants of one shared source: v1 = the source of a port (the newer text), v2 = the destination (older text, other line numbers)
V1 = {'dev.h': 'typedef struct {\n\tint fd;\n\tint opened;\n\tlong stamp;\n} port_t;\nint port_open(unsigned int n, const char *speed);\n',
      'dev.c.src': """#include "dev.h"
@100
static port_t ports[4];
@110
static int set_speed(int fd, const char *speed)
{
	long v;
@114
	if ((v = atol(speed) / 100) == 0 && speed[0] != '0')
		v = -1;
@117
	switch (v) {
	case 96: v = 13; break;
	default: v = 4098; break;
	}
@122
	if (fd < 0) return -1; apply_speed(fd, v);

	return 0;
}

@140
static void *reader_main(void *arg)
{
	return arg;
}

@150
int port_open(unsigned int n, const char *speed)
{
@152
	int fd;
	int tries = 0;
	int mode = 2;
@155
	if (!is_open(n) && n < 4) {
		fd = open_dev(n, mode);
	} else
		return -1;
@160
	set_speed(fd, speed);
	ports[n].fd = fd;
	ports[n].opened = 1;
	ports[n].stamp = 0;
@164
	spawn_reader(reader_main, &ports[n]);
	wait_ready(n);
	return fd + tries;
}
"""}
V2 = {'dev.h': 'typedef struct {\n\tint fd;\n\tlong stamp;\n} port_t;\nint port_open(unsigned int n, const char *speed);\n',
      'dev.c.src': """#include "dev.h"
@300
static port_t ports[4];
@310
static int set_speed(int fd, const char *speed)
{
	unsigned v;
@314
	switch (atol(speed) / 100) {
	case 0:
		v = 4098;
		break;
	case 96: v = 13; break;
	default: v = 4098; break;
	}
@322
	if (fd < 0) return -1;
	apply_speed(fd, v);
	return 0;
}

@340
static void *rx_main(void *arg)
{
	return arg;
}

@350
int port_open(unsigned int n, const char *speed)
{
@352
	int fd;
	char name[16];
	int mode = 2;
@355
	if (n < 4 && !is_open(n)) {
		fd = open_dev(n, mode);
	} else
		return -1;
@360
	set_speed(fd, speed);
	ports[n].fd = fd;
	ports[n].stamp = 0;
@364
	spawn_reader(rx_main, &ports[n]);
	wait_ready(n);
	set_name(name, n);
	return fd;
}
"""}
def _fn(F, name, f='dev.c.src'):
    L = F[f].split('\n'); r = core.find_func(L, name); return L, r[0], r[1]

def h6_port_pins():
    """Form pin: the lines of the source come with their '@N' pins moved by the distance between the two variants at that place, blank
    lines included; the pin of the unchanged line behind the hunk stays the destination's. Hunks that only balance their braces together are one hunk."""
    LS, a, b = _fn(V1, 'set_speed'); LT, c, d = _fn(V2, 'set_speed')
    cands, H = crossport.candidates(LT[c:d + 1], LT[c:d + 1], LS[a:b + 1], 32, crossport.linenos(LT)[c:d + 1], crossport.linenos(LS)[a:b + 1])
    D = {x['tag']: x['N'] for x in cands}; N = D['all2.pin']
    assert [l for l in N if l.startswith('@')] == ['@314', '@317', '@322'], N                      # 114 / 117 / 122 of the source + 200
    assert N[N.index('@322') + 1].endswith('apply_speed(fd, v);') and N[N.index('@322') + 2] == '' and N[N.index('@322') + 3] == '\treturn 0;', N    # the blank line keeps `return 0;` on its line
    assert [x[1] for x in crossport.code(N)] == [x[1] for x in crossport.code(LS[a:b + 1])]
    assert [l for l in D['all2.lines'] if l.startswith('@')] == ['@322'] and len(D['all2.keep']) == d - c + 1 and '@314' in D['all2.keep']      # lines: without the pins of the source (and of the replaced lines); keep: the lines and pins of the destination
    assert crossport.linenos(['a', '@10', 'b', 'c', '@x', 'd']) == [1, None, 10, 11, None, 12]
    T = ['int f(int a)', '{', '\tif (a) {', '\t\tg();', '\t} else {', '\t\th();', '\t}', '\treturn 0;', '}']
    A = ['int f(int a)', '{', '\tif (a)', '\t\tg();', '\tif (!a)', '\t\th();', '\tk();', '\treturn 0;', '}']
    H = crossport.Hunks(T, T, A); assert [len(g) for g in H.placed] == [3] and H.label([0]) == 'h0', H.placed       # `if (a) {` -> `if (a)` cannot be carried without the hunks that drop the other braces
    assert not srctext.closes_early(H.build([0], 'lines')) and srctext.closes_early(['int f(void)', '{', '\tg();', '}', '\telse h();', '}'])

def h7_port_precheck():
    """The applicability check names what the destination lacks instead of compiling: a function of the other variant, a struct member, a
    local whose declaration is not carried or is dropped, a second declaration, a pin that cannot be honoured; names of neither variant are left to the compiler."""
    si = crossport.info('v1', V1); ti = crossport.info('v2', V2)
    assert 'reader_main' in si['top'] and 'reader_main' not in ti['ids'] and ti['vars']['ports'] == 'port_t' and ti['types']['port_t'] == {'fd', 'stamp'}
    LS, a, b = _fn(V1, 'port_open'); LT, c, d = _fn(V2, 'port_open'); S = LS[a:b + 1]; T = LT[c:d + 1]
    chk = lambda N: crossport.precheck(T, N, S, ti, si)
    cands, H = crossport.candidates(T, T, S, 32, crossport.linenos(LT)[c:d + 1], crossport.linenos(LS)[a:b + 1], chk)
    by = {}
    for x in cands: by.setdefault(x['tag'].split('.')[0], x['na'])
    assert {k: by[k] for k in ('all5', 'h0', 'h1', 'h2', 'h3', 'h4')} == dict(all5='missing-member:opened', h0=None, h1=None, h2='missing-member:opened', h3='missing-identifier:reader_main', h4='needs-local:tries'), by
    kp = {}
    for x in cands: kp.setdefault(x['tag'].split('.')[0], x['kept'])
    assert kp['h0'] == ['name'] and kp['h1'] == [] and kp['h0+h4'] == [] and chk(H.build([0], 'keep')) == 'drops-local:name', kp           # h0 drops a declaration the lines that stay still use: the candidate keeps that declaration (before: not applicable)
    ok = {x['tag'].split('.')[0] for x in cands if not x['na']}; assert ok == {'h0', 'h1', 'h0+h1', 'h0+h4'}, ok           # the condition order alone; the declaration swap - alone with the old declaration kept, or together with the hunk that uses the new one
    assert sum(1 for x in cands if x['na']) == len({x['tag'].split('.')[0] for x in cands if x['na']})          # one record per hunk set that is not applicable
    assert chk(T[:3] + ['\tint fd;'] + T[3:]) == 'redeclares-local:fd' and chk(T[:-2] + ['\tlog_it(fd);'] + T[-2:]) is None           # log_it is declared by neither variant: left to the compiler
    assert chk(T[:-2] + ['\tports[n].stamp = 0;'] + T[-2:]) is None and chk(T[:-2] + ['\tports[n].fd = ports[n].late;'] + T[-2:]) == 'missing-member:late'
    assert srctext.uses(['a.b = c->d; p->q[i].r = x . y; z = 1.5e3;']) == ({'a', 'c', 'p', 'i', 'x', 'z'}, {'b', 'd', 'q', 'r', 'y'})                  # a member is read after `.` as after `->`
    assert chk(T[:-2] + ['\tfd = hub->slot[n].opened;'] + T[-2:]) == 'missing-member:opened' and chk(T[:-2] + ['\tfd = hub->slot[n].stamp;'] + T[-2:]) is None   # a base that is no local or global: the member the source variant declares and this one never writes
    op = srctext.scope('struct big {\n#include "part.h"\n\tint a;\n};\nstruct big g;'.split('\n')); assert srctext.OPEN in op['types']['big'] and op['vars']['g'] == 'big'     # fields behind #include: not relied on
    sc = srctext.scope('typedef struct node { int v; union { int i; float f; }; struct node *next; } node_t;\nenum mode { M_A, M_B = 4 };\n#define LIMIT 9\nextern node_t *head, pool[8];\nstatic int cmp(const node_t *a) { return a->v; }\nvoid (*hook)(int);'.split('\n'))
    assert sc['types']['node_t'] == {'v', 'i', 'f', 'next'} and {'node', 'node_t', 'mode', 'M_A', 'M_B', 'LIMIT', 'head', 'pool', 'cmp', 'hook'} <= sc['top'] and sc['vars']['head'] == 'node_t', sc
    ls = srctext.local_scan(['int f(int a, const char *s)', '{', '\tunsigned long n = 0, *p;', '\tif (a) { int inner = 1; n += inner; }', '\tn += inner;', '\treturn n + g(s);', '}'])
    assert set(ls['decls']) == {'a', 's', 'n', 'p', 'inner'} and 'inner' in ls['unseen'] and 'n' not in ls['unseen'] and 'g' in ls['unseen'] and not ls['dup'], ls
    for e, want in (("x.c:3:5: error: 'dev' undeclared (first use in this function)", 'undeclared:dev'), ("error: 'port_t' has no member named 'opened'", 'no-member:opened'),
                    ("gen: @537 unreachable (already 540 lines)", 'line-pin:@537'), ("error: expected ';' before '}' token", "syntax:expected ';' before '}' token"), ("error: too few arguments to function 'f'", 'too-few-args:f')):
        assert crossport.err_reason(e) == want, (e, crossport.err_reason(e))
    assert crossport._reasons(__import__('collections').Counter({'missing-member:a': 2, 'missing-member:b': 1, 'unbalanced:braces': 1})).startswith('missing-member 3 (a 2, b 1)')
    t = next(iter(core.TARGETS)); T0 = core.TARGETS[t]; f = 'x.c.src'
    if T0['linepad'](core.gen_name(t, f)) == 'pad':
        assert crossport.pins_fail(t, {f: 'a\n@5\nb\n@5\nc\n'}) == 'line-pin:@5' and crossport.pins_fail(t, {f: 'a\n@5\nb\n@9\nc\n'}) is None

# two variants of a shared header that declare one function with another number of parameters (and a caller of it)
W1 = {'var.h': 'int put_var(const char *lib, const char *name, void *data, int count, int type);\nint say(const char *fmt, ...);\nint tune(int a, int b);\n#define CLAMP(a, lo, hi) ((a) < (lo) ? (lo) : (a))\n',
      'io.c.src': """#include "var.h"
@20
int read_all(unsigned int n, int *buf)
{
	int got = 0;
@23
	got = fetch(n, buf);
	if (put_var("io", "last", buf,
	            got, 8) != 0)
		return -1;
	say("read %d\\n", got, n);
	tune(got, 2);
	return CLAMP(got, 0, 9);
}
"""}
W2 = {'var.h': 'int put_var(const char *lib, const char *name, void *data, int count);\nint say(const char *fmt, ...);\nint tune(int a, int b = 0);\n#define CLAMP(a, hi) ((a) > (hi) ? (hi) : (a))\n',
      'io.c.src': """#include "var.h"
@40
int read_all(unsigned int n, int *buf)
{
	int got = 0;
@43
	got = fetch(n, buf);
	if (put_var("io", "last", buf, got) != 0)
		return -1;
	say("read %d\\n", got);
	tune(got);
	return CLAMP(got, 9);
}
"""}

def h14_error_reasons():
    """A candidate that does not compile is counted under a reason that says what happened: kind and what are never empty (the name
    concerned, or the message itself), the report names the place and the candidate, and an exception without a message still shows
    its class and where it was raised."""
    for e, want in (("cc: /m/d/io.c:31:61: error: too many arguments to function ‘int put_var(const char*, const char*, void*, int)’ / /m/d/var.h:1:5: note: declared here", 'too-many-args:put_var'),
                    ("cc: /m/d/io.c:9:3: error: too few arguments to function 'dev_t* find_dev(unsigned ch", 'too-few-args:find_dev'),          # cut off behind the name
                    ("cc: /m/d/io.c:9:3: error: too few arguments to function 'in", "type:too few arguments to function 'in"),              # cut off inside it: no name is made up
                    ("cc: x.c:1:2: error: conflicting types for 'g'", 'conflicting:g'), ("cc: a.cpp:6:9: error: conflicting declaration 'run(unsigned int, char**)::<anonymous struct> cfg'", 'conflicting:cfg'),
                    ("cc: a.cpp:8:42: error: cannot convert 'dev_t {aka struct dev}' to 'const void*' for argument '2' to 'int put(int, const void*)'", 'conversion:dev_t to const void*'),
                    ("cc: a.cpp:8:42: error: invalid conversion from 'unsigned char' to 'dev_t*' [-fpermissive]", 'conversion:unsigned char to dev_t*'),
                    ("cc: a.c:14:2: error: 'else' without a previous 'if'", "syntax:'else' without a previous 'if'"), ("cc: a.c:14:2: error: duplicate case value / a.c:9:2: error: previously used here", 'syntax:duplicate case value'),
                    ("cc: a.cpp:20:1: error: a function-definition is not allowed here before '{' token", "syntax:a function-definition is not allowed here before '{' token"),
                    ("cc: a.c:5:9: error: incompatible types when assigning to type 'int[4]' from type 'int'", "type:incompatible types when assigning to type 'int[4]' from type 'i…"),            # a message is cut at 64 characters
                    ("cc: a.c:5:9: error: subscripted value is neither array nor pointer nor vector", 'other:subscripted value is neither array nor pointer nor vector'),
                    ("cc: a.c:3:5: error: 'dev' undeclared (first use in this function) / a.c:1:1: error: expected ';' before 'int'", 'undeclared:dev'),      # a name before a message
                    ('gen: line 12 already passed (at 14)', 'line-pin:@12'), ('gen: io2.c.src:7: line 30 already passed (at 31)', 'line-pin:@30'), ('gen: cannot fit at @88', 'line-pin:@88'),
                    ("gen: invalid literal for int() with base 10: 'x'", "line-pin:invalid literal for int() with base 10: 'x'"),            # no pin in the text: not the first number in it
                    ('cc: compile fail rc=1 (no compiler output)', 'other:compile fail rc=1 (no compiler output)'), ('cc: docker: Error response from daemon: no such image', 'other:docker: Error response from daemon: no such image'),
                    ('', 'other:no error text'), (None, 'other:no error text'), ('cc: ', 'other:no error text'), ('cc:  \n ', 'other:no error text'), ('gen: ', 'line-pin:no message from the line generator')):
        got = crossport.err_reason(e); assert got == want, (e, got)
        kind, _, what = got.partition(':'); assert kind and what.strip(), (e, got)
    assert crossport.err_where("cc: /m/d/io.c:31:61: error: too many arguments to function ‘int put_var(int)’ / /m/d/var.h:1:5: error: declared here") == "io.c:31:61: too many arguments to function 'int put_var(int)'"
    assert crossport.err_where('cc: c:\\w\\src\\a.cpp:12:3: error: stray @ in program') == 'a.cpp:12:3: stray @ in program' and crossport.err_where('cc: no such image') == 'no such image' and crossport.err_where('') == ''
    assert crossport.err_diags('cc: a.c:1:2: error: one / b.h:3: fatal error: two') == [('a.c:1:2', 'one'), ('b.h:3', 'two')]
    # the report: every error with its place, message and candidate; in the text one example per reason
    who = dict(target='v2', func='read_all', name='read_all', src='v1', via='current', hunk='h1.keep', preview='- a  + b')
    errs = [crossport.err_record("cc: /m/d/io.c:31:61: error: too many arguments to function 'int put_var(const char*, const char*, void*, int)'", **who),
            crossport.err_record("cc: /m/d/io.c:40:2: error: 'else' without a previous 'if'", **dict(who, hunk='h3.keep')), crossport.err_record("cc: /m/d/io.c:41:2: error: 'else' without a previous 'if'", **dict(who, hunk='h3.lines')), crossport.err_record('', **who)]
    assert errs[0]['reason'] == 'too-many-args:put_var' and errs[0]['at'].startswith('io.c:31:61: too many arguments') and errs[0]['message'].startswith('cc: /m/d/io.c:31:61') and errs[0]['hunk'] == 'h1.keep'
    L = crossport.error_lines(errs)
    assert L[0] == "  compile errors 4: syntax 2 ('else' without a previous 'if' 2), too-many-args 1 (put_var 1), other 1 (no error text 1)", L[0]
    assert len(L) == 4 and "syntax:'else' without a previous 'if' ×2: io.c:40:2: 'else' without a previous 'if'  [v2 read_all ← v1 current h3.keep]" in L[1] and 'too-many-args:put_var ×1: io.c:31:61:' in L[2], L
    assert crossport.error_lines(errs, 1)[-1].lstrip().startswith('… 2 more reason(s)') and crossport.error_lines([]) == []
    assert all(x['reason'].partition(':')[2] and x['at'] is not None for x in errs)
    # exceptions: str() of an exception may be empty or a bare value - the text built from one names the class and the place
    from .. import exc_text
    def boom(text, where=''): raise KeyError('')
    def hush(text, where=''): raise AssertionError()
    for ex in (KeyError(''), AssertionError(), ValueError()): assert str(ex) in ('', "''") and exc_text(ex).startswith(type(ex).__name__ + '(')
    try: boom('')
    except KeyError as ex: assert exc_text(ex) == "KeyError('') at test_generic.py:%d (boom)" % ex.__traceback__.tb_next.tb_lineno, exc_text(ex)
    t = next(iter(core.TARGETS)); f = 'x.c.src'; m = core.TARGETS[t]['linepad'](core.gen_name(t, f)); keep = linepad.METHODS[m]
    try:
        r = crossport.pins_fail(t, {f: 'a\n@x9\nb\n'}); assert r.startswith('line-pin:ValueError(') and 'linepad.py:' in r and '@10' not in r, r     # a pin that is no number: "base 10" of the message is no pin
        linepad.METHODS[m] = boom; r = crossport.pins_fail(t, {f: 'a\n@5\nb\n'}); assert r.startswith("line-pin:KeyError('') at test_generic.py:"), r
        linepad.METHODS[m] = hush; d_ = _tmp('ex_'); open(d_ + '/a.src', 'w').write('a\n@3\nb\n')
        r = linepad.generate(m, d_ + '/a.src', d_ + '/a.c'); assert r.startswith('linepad fail: AssertionError() at test_generic.py:') and crossport.err_reason('gen: ' + r).startswith('line-pin:linepad fail: AssertionError()'), r
    finally: linepad.METHODS[m] = keep; shutil.rmtree(locals().get('d_', ''), ignore_errors=True)
    class Quiet(toolchain.Toolchain):
        name = 'quiet'; kind = 'local'; cc = cxx = 'cc'; c_flags = cxx_flags = ''; caps = {}; note = ''
        def __init__(self, err, exc=None): self.err = err; self.exc = exc
        def run(self, T, w, cmd): return type('R', (), dict(returncode=3, stderr=self.err))()
        def expect(self, T, w, cu, extra):
            if self.exc: raise self.exc
            return extra
    d_ = _tmp('tq_')
    try:
        T = dict(cus={'a': 'a.c'}, inc='')
        assert Quiet('  \n')
        o, e = Quiet(' \n ').compile(T, d_, 'a'); assert o is None and e == 'compile fail rc=3 (no compiler output)' and crossport.err_reason('cc: ' + e) == 'other:' + e, e
        o, e = Quiet('', KeyError('')).compile(T, d_, 'a'); assert o is None and e.startswith("expect-patch: KeyError('') at test_generic.py:"), e
        o, e = Quiet('', OSError('no room')).compile(T, d_, 'a'); assert e == 'expect-patch: no room', e
    finally: shutil.rmtree(d_, ignore_errors=True)
    old = search.baseline                                        # a target that cannot be built here: the verdicts fall back to the functions table - and the run says why
    try:
        def gone(*a, **k): raise SystemExit('base gen fail x.c.src: @5 unreachable (already 9 lines)')
        def bare(*a, **k): raise KeyError('')
        search.baseline = gone; n = crossport.states_now(t); assert n == {} and n.err.startswith("SystemExit('base gen fail x.c.src: @5 unreachable") and 'test_generic.py:' in n.err, n.err
        search.baseline = bare; n = crossport.states_now(t); assert n.err.startswith("KeyError('') at test_generic.py:"), n.err
        search.baseline = lambda *a, **k: {}; assert crossport.states_now(t).err is None
    finally: search.baseline = old
    src = inspect.getsource(crossport.run)
    assert 'err_record(' in src and 'error_lines(errs)' in src and 'errors=errs' in src and 'nobase=nobase' in src and "do not compile" in src and 'if n.err: out(' in src
    for k in ('errors[', 'nobase[', 'reason, at, message'): assert k in contracts.CONTRACTS['crossport'][2], k

def h15_port_arg_count():
    """A call carried from a variant that declares the function with another number of parameters is not applicable (arg-count),
    told before compiling - only where the declarations of the destination fix the number: variadic functions, default arguments,
    macros and locals are left to the compiler."""
    si = crossport.info('w1', W1); ti = crossport.info('w2', W2)
    assert si['sigs']['put_var'] == {5} and ti['sigs']['put_var'] == {4} and ti['sigs']['say'] == {None} and ti['sigs']['tune'] == {None} and si['sigs']['tune'] == {2} and 'CLAMP' in ti['macros'] and ti['sigs']['read_all'] == {2}
    LS, a, b = _fn(W1, 'read_all', 'io.c.src'); LT, c, d = _fn(W2, 'read_all', 'io.c.src'); S = LS[a:b + 1]; T = LT[c:d + 1]
    chk = lambda N: crossport.precheck(T, N, S, ti, si)
    cands, H = crossport.candidates(T, T, S, 32, crossport.linenos(LT)[c:d + 1], crossport.linenos(LS)[a:b + 1], chk)
    by = {}
    for x in cands: by.setdefault(H.preview(x['ks']).split('  + ')[1][:12], set()).add(x['na'])
    assert {k: v for k, v in by.items() if 'put_var' in k} and all(v == {'arg-count:put_var'} for k, v in by.items() if 'put_var' in k), by          # the call that spans two lines, five arguments against four
    one = lambda l: chk(T[:-2] + [l] + T[-2:])
    assert one('\tput_var("io", "n", buf, got, 8);') == 'arg-count:put_var' and one('\tput_var("io", "a,b(", buf, got);') is None and one('\tput_var("io", "n", buf,') == 'unbalanced:braces'
    assert one('\tsay("x", 1, 2, 3);') is None and one('\ttune(got, 2);') is None and one('\tgot = CLAMP(got, 0, 9);') is None           # `...`, a default argument, a macro
    assert one('\tgot = buf->put_var(1);') is None and one('\tgot = fetch(n, buf, 3);') is None                                          # a member; a function neither variant declares
    assert crossport.arg_count(T, T[:-2] + ['\tput_var("io", "n", buf, got, 8);'] + T[-2:], ti, si, {'put_var'}) is None                   # a local of that name (a pointer to a function)
    assert crossport.arg_count(T, T, ti, si) is None and crossport.arg_count(T, T[:-2] + ['\tput_var(1, 2, 3);'] + T[-2:], ti, si) is None  # nothing added; a count neither variant has
    cs = srctext.call_args(['int f(int a)', '{', '\tif (g("a,)", h(1, 2),', '\t      a) != 0) k();', '\tm(x<int, int>(a));', '#define Q(a) r(a, 1)', '\treturn p->q(1) + s . t(2);', '}'], body=True)
    assert cs == [(2, 3, 'g', 3), (2, 2, 'h', 2), (3, 3, 'k', 0)], cs
    for h, want in (('int f(int a, char *b)', 2), ('int f(void)', 0), ('int f()', None), ('int f(const char *fmt, ...)', None), ('int f(int a, int b = 3)', None), ('void (*hook)(int)', 1), ('int f(int a) __attribute__((noinline))', 1),
                    ('int C::get(int a) const', 1), ('int f(std::map<int, int> m)', None), ('int f', None)):
        assert srctext.param_count(h) == want, (h, srctext.param_count(h))
    sc = srctext.scope('int f(int a);\nint f(int a, int b) { return a; }\ntypedef void (*cb_t)(int);\nstruct S { int get(int a) const; };\nint x = g(1, 2);\nenum e { A = 1 };'.split('\n'))
    assert sc['sigs'] == {'f': {1, 2}, 'get': {1}} and sc['macros'] == set(), sc['sigs']
    src = inspect.getsource(crossport.run)
    assert "startswith('arg-count:')" in src and "in state" in src and "it['arity']" in src          # a bundle that edits the called function is left to the compiler; alone the hunk is not grown upon
    assert 'arg-count' in inspect.getsource(report.attach) or 'argument count' in inspect.getsource(report)

# two variants of one function that pair their statements differently: the `else` of the outer `if` sits behind another brace, the second half is a switch in one and an if / else in the other
Y1 = {'chan.h': 'int to_num(const char *s);\nint note(const char *fmt, ...);\nint set_len(int ch, int len);\n#define CHECK(x) if (!(x)) return -1\n',
      'chan.c.src': """#include "chan.h"
@30
int pick(int argc, char **argv)
{
	int ch = 0;
@33
	if (argc < 2)
		return -1;
	if (argv[0] != 0) {
		ch = to_num(argv[0]);
		if (ch < 2) {
			note("channel %d\\n", ch);
		} else
			return -1;
	} else {
		note("no channel\\n");
		return -1;
	}
@46
	switch (argv[1][0]) {
	case 'w':
		set_len(ch, 8);
		break;
	case 'r':
		set_len(ch, 16);
		break;
	}
	return 0;
}
"""}
Y2 = {'chan.h': Y1['chan.h'],
      'chan.c.src': """#include "chan.h"
@50
int pick(int argc, char **argv)
{
	int ch = 0;
@53
	if (argc < 2)
		return -1;
	if (argv[0] != 0) {
		ch = to_num(argv[0]);
		if (ch < 2) {
			note("channel %d\\n", ch);
		}
		else
			return -1;
	}
	else {
		note("no channel\\n");
	}
@66
	if (argv[1][0] == 'w')
		set_len(ch, 8);
	else {
		set_len(ch, 16);
	}
	return 0;
}
"""}

def h16_port_structure():
    """A hunk that carries half of a statement is not applicable, told before compiling: an `else` that no `if` takes, a case /
    break outside its switch or loop, a case label twice, a goto without its label, a label twice - where the braces still balance. Only where the reading is certain: the
    whole change stays applicable, and conditional directives, macros that stand for part of a statement and a text that reads
    wrong in its own variant are left to the compiler."""
    st = lambda body, mac=(): srctext.structure(['int f(int a)', '{'] + body.split('\n') + ['}'], mac)
    for body, want in (
            ('if (a) g(); else h();', ''), ('if (a) { g(); } else if (a > 2) { h(); } else { k(); }', ''), ('if (a) if (a > 1) g(); else h(); else k();', ''),
            ('if (a) { g(); } else { h(); } else { k(); }', 'unbalanced:else'), ('if (a) g(); h(); else k();', 'unbalanced:else'), ('if (a) if (a > 1) g(); else h(); else k(); else m();', 'unbalanced:else'),
            ('switch (a) { case 0: { if (a) { g(); } }\nelse if (a == 1) { h(); }\nbreak; }', 'unbalanced:else'),                       # the brace in front of the else closes the block of the label, not an if
            ('// else\n/* else\n else */ s = "else {"; c = \'"\'; x = R"(else } {)"; if (a) g(); /* x */ else h();', ''),              # comments, strings, character constants
            ('#define X(a) else\n#define Y(a) do { \\\n else \\\n } while (0)\ng();', ''),                                                 # a #define with its continuation lines
            ('if (a)\n@12\n\tg();\n@14\nelse\n\th();', ''),                                                                            # '@N' pin lines
            ('#if A\nif (a) g();\n#endif\nelse h();', None), ('#include "x.inc"\nelse h();', None),                                       # lines the compiler may skip, text that is not here
            ('while (a) { if (a) break; else continue; }', ''), ('do g(); while (a); do { if (a) break; } while (0);', ''), ('for (;;) switch (a) { case 1: break; default: continue; }', ''),
            ('break;', 'unbalanced:break'), ('continue;', 'unbalanced:continue'), ('switch (a) { case 1: break; default: continue; }', 'unbalanced:continue'),
            ('case 1: g();', 'unbalanced:case'), ('default: g();', 'unbalanced:default'), ('switch (a) { case 1: g(); break; }\ncase 2: h();', 'unbalanced:case'),
            ('switch (a) { case 1: g(); case 0x1: h(); }', 'duplicate-case:1'), ("switch (a) { case 'a': g(); case A::B: h(); case 'a': k(); }", "duplicate-case:'a'"),
            ('switch (a) { default: g(); default: h(); }', 'duplicate-case:default'), ('switch (a) { case 1: while (a) { case 2: g(); } case 2: h(); }', 'duplicate-case:2'),
            ('switch (a) { case 1: switch (a + 1) { case 1: g(); } break; case 2: h(); default: k(); }', ''),                             # a label belongs to the innermost switch
            ('int t[] = { 1, 2 }; struct { int v; } cfg; struct p q = { .v = 1 }; auto fn = [&](int x) { if (x) return 1; else return 2; };', ''),      # braces of an expression are not blocks
            ('out: if (a) goto out; else return 1; return a ? 1 : 2;', ''), ('try { g(); } catch (...) { h(); } if (a) g(); else h();', ''),
            ('EACH(i, a) { if (i) break; g(); }', ''), ('EACH(i, a) { g(); } else h();', None), ('EACH(i, a) if (i) g(); else h();', None),  # a macro that heads a block or a statement: a loop or a condition for all the reading knows
            ('if (a) goto out; g();\nout: return 1;', ''), ('if (a) goto out; g(); return 1;', 'needs-label:out'), ('out: g(); if (a) goto out;\nout: return 1;', 'redeclares-label:out'),
            ('goto *p; x = a ? b : c; goto b;', ''), ('x = ({ if (a) goto in; 1; in: 2; }); goto in;', ''), ('{ __label__ l; l: g(); } { __label__ l; l: g(); }', ''),        # a computed goto; a name the text may hold as a label; labels of one block
            ('WHEN(a) g(); else h();', None), ('if (a) g() else h();', None), ('s = "abc', None), ('g(a); else h();', 'unbalanced:else')):
        assert st(body) == want, (body, st(body), want)
    for body, want in (('CHECK(a); else h();', None), ('if (a) CHECK(a); else g(); else h();', None), ('{ CHECK(a); } else h();', 'unbalanced:else'), ('if (a) { CHECK(a); } else g(); else h();', 'unbalanced:else')):
        assert st(body, {'CHECK'}) == want, (body, st(body, {'CHECK'}))                 # a statement led by a known macro may leave an `if` open - not one inside a closed block
    assert srctext.structure(['int f(int a)', '{', '\tif (a) {', '\t\tg();', '\t}', '}', '\telse h();', '}']) is None       # the function closes early: the brace check tells that
    si = crossport.info('y1', Y1); ti = crossport.info('y2', Y2)
    LS, a, b = _fn(Y1, 'pick', 'chan.c.src'); LT, c, d = _fn(Y2, 'pick', 'chan.c.src'); S = LS[a:b + 1]; T = LT[c:d + 1]
    assert srctext.structure(S) == '' and srctext.structure(T) == ''
    chk = lambda N: crossport.precheck(T, N, S, ti, si)
    cands, H = crossport.candidates(T, T, S, 64, crossport.linenos(LT)[c:d + 1], crossport.linenos(LS)[a:b + 1], chk)
    by = {}
    for x in cands: by.setdefault(x['tag'].split('.')[0], x['na'])
    assert by == {'all3': None, 'h0': 'unbalanced:else', 'h1': None, 'h2': 'unbalanced:break', 'h0+h1': None, 'h0+h2': 'unbalanced:else', 'h1+h2': None}, by
    bad = [x for x in cands if x['na']]; assert len(bad) == 3 and not any(srctext.closes_early(x['N']) for x in bad)           # one record per hunk set; the braces of every one balance
    assert all(srctext.structure(x['N']) == '' for x in cands if not x['na']) and '} else / return -1; / } else {' in H.preview([0])     # h0 gives the outer if its else and the destination keeps the one it had
    one = lambda l, k=-2: chk(T[:k] + l.split('\n') + T[k:])
    assert one('\telse note("x");') == 'unbalanced:else' and one('\tcase 3: ch = 1;') == 'unbalanced:case' and one('\tbreak;') == 'unbalanced:break' and one('\tnote("else");') is None
    assert one('\tif (ch) goto fail;') == 'needs-label:fail' and one('fail:\n\tif (ch) goto fail;') is None and one('fail:\n\tnote("x");\nfail:\n\tif (ch) goto fail;') == 'redeclares-label:fail'
    assert one('\tCHECK(ch); else note("x");') is None and one('#ifdef LATE\n\telse note("x");\n#endif') is None                 # left to the compiler
    odd = T[:-2] + ['\tCHECK(ch) + 1; else note("x");'] + T[-2:]; N = odd[:3] + ['\telse note("y");'] + odd[3:]                  # a destination (or a source) this reader does not read: no verdict on what is carried
    assert 'CHECK' in ti['macros'] and srctext.structure(odd, ti['macros']) is None and srctext.structure(N, ti['macros']) == 'unbalanced:else' and crossport.precheck(odd, N, S, ti, si) is None and crossport.precheck(T, T[:-2] + ['\telse note("y");'] + T[-2:], odd, ti, si) is None
    assert [crossport.half(w) for w in (None, 'unbalanced:else', 'unbalanced:break', 'duplicate-case:3', 'needs-label:out', 'redeclares-label:out', 'unbalanced:braces', 'missing-member:a', 'arg-count:f')] == [None, True, True, True, True, True, False, False, False]
    A = ['int f(int a)', '{', '\tint n = 0;', '\tif (a > 1)', '\t\tn = g(a);', '\telse', '\t\tn = 1;', '\tk(n);', '\tn = late;', '\treturn n;', '}']      # (late: a name only the source variant declares)
    B = ['int f(int a)', '{', '\tint n = 0;', '\tn = g(a);', '\tn = 1;', '\tk(n);', '\tn = 0;', '\treturn n;', '}']
    sj = dict(si, top=si['top'] | {'late'}); c2, H2 = crossport.candidates(B, B, A, 64, None, None, lambda N: crossport.precheck(B, N, A, ti, sj)); by2 = {}
    for x in c2: by2.setdefault(x['tag'].split('.')[0], x['na'])
    assert len(H2.placed) == 3 and (by2['all3'], by2['h0'], by2['h1'], by2['h2']) == ('missing-identifier:late', None, 'unbalanced:else', 'missing-identifier:late'), (by2, H2.placed)
    assert by2['h0+h1'] is None and [x['tag'].split('.')[0] for x in c2][1] == 'h0+h1', by2       # carried whole it is not applicable: the joint set keeps the hunk that is half of a statement on its own, with the hunk that brings the `if`
    assert 'unbalanced' in inspect.getsource(report) and 'half of a statement' in inspect.getsource(report)

def h9_states_of_current_sources():
    """Which functions match is asked of the current sources: the functions table holds the verdicts of the last scan, so a function that
    came to match through a later apply still reads 'diff' there - and with it the changes of its helpers (functions without a row of
    their own, judged by their callers) were left out. The verdict of the compile decides; the table only where the compile says nothing."""
    import sqlite3
    con = sqlite3.connect(':memory:'); con.execute('create table functions(target, cu, func, base, state)')
    con.executemany('insert into functions values(?,?,?,?,?)', [('v1', 'dev', 'port_open', 'port_open', 'diff'), ('v1', 'dev', 'reader_main', 'reader_main', 'match'),
                    ('v1', 'dev', 'flush_all', 'flush_all', 'match'), ('v1', 'dev', 'scale.constprop.3', 'scale', 'diff'), ('v1', 'dev', 'gone', 'gone', 'missing'), ('v1', 'dev', 'idle', 'idle', 'diff')])
    now = {'port_open': 'MATCH', 'reader_main': 'MATCH', 'flush_all': 'DIFF', 'scale.constprop': 'ALIGN'}        # (idle: its CU did not compile - the table decides)
    tab = crossport._source_funcs(con, 'v1'); cur = crossport._source_funcs(con, 'v1', False, now)
    assert set(tab) == {'reader_main', 'flush_all'} and cur == {'port_open': 'port_open', 'reader_main': 'reader_main', 'scale': 'scale.constprop.3'}, (tab, cur)
    assert set(crossport._source_funcs(con, 'v1', True, now)) == {'port_open', 'reader_main', 'flush_all', 'scale', 'idle'}          # --any-state: every function with a body
    assert set(crossport._diff_funcs(con, 'v1')) == {'port_open', 'scale', 'idle'} and set(crossport._diff_funcs(con, 'v1', now)) == {'flush_all', 'idle'}
    assert crossport._source_funcs(con, 'v1', False, {}) == tab and crossport._diff_funcs(con, 'v1', {}) == crossport._diff_funcs(con, 'v1')    # no verdict at all (the target cannot be built here): the table as it is
    si = crossport.info('v1', V1); own = {'port_open', 'reader_main'}
    assert crossport._callers(tab, si, own) == {} and crossport._callers(cur, si, own) == {'set_speed': ['port_open']}      # the helper is a source through the caller that matches now
    old = search.baseline
    try:
        search.baseline = lambda t, cus=None, J=8, store=True: {'a': dict(funcs={'f': (8, 8, 'DIFF'), 'g.part.2': (4, 4, 'ALIGN')}), 'b': dict(funcs={'f': (8, 8, 'MATCH'), 'h': (4, 4, 'FOREIGN')})}
        assert crossport.states_now('v1') == {'f': 'MATCH', 'g.part': 'ALIGN', 'h': 'FOREIGN'}                   # of a name in several CUs the best verdict; clone numbers removed
        def boom(*a, **k): raise SystemExit('base: no toolchain')
        search.baseline = boom; assert crossport.states_now('v1') == {}
    finally: search.baseline = old
    src = inspect.getsource(crossport.run)
    assert 'states_now(' in src and '_source_funcs(con, S, any_state, None if any_state else now_of(S))' in src and '_diff_funcs(con, T, now_of(T))' in src and 'store=False' in inspect.getsource(crossport.states_now)

def h20_skipped_pairs():
    """The default mode takes the text of a function only when it matches in its own target. A pair that is left out for it (the
    function does not match here, and the same-named function of the source variant does not match there either) used to be dropped
    without a word, so a change in the backup chain of such a source function stayed unseen until someone ran `--any-state`. It is
    reported with what `--any-state` would carry (changes in the backup chain, the text differs); the other pairs that got no
    candidate are counted by reason."""
    import sqlite3
    con = sqlite3.connect(':memory:'); con.execute('create table functions(target, cu, func, base, state)')
    con.executemany('insert into functions values(?,?,?,?,?)', [('v1', 'dev', 'port_open', 'port_open', 'diff'), ('v1', 'dev', 'reader_main', 'reader_main', 'match'),
                    ('v1', 'dev', 'flush_all', 'flush_all', 'match'), ('v1', 'dev', 'scale.constprop.3', 'scale', 'diff'), ('v1', 'dev', 'gone', 'gone', 'missing'), ('v1', 'dev', 'idle', 'idle', 'diff')])
    now = {'port_open': 'MATCH', 'reader_main': 'MATCH', 'flush_all': 'DIFF', 'scale.constprop': 'ALIGN'}        # (idle: its CU did not compile - the table decides)
    oks = crossport._source_funcs(con, 'v1', False, now); nos = crossport.not_sources(con, 'v1', oks, now)
    assert nos == {'flush_all': ('flush_all', 'now'), 'idle': ('idle', 'table')}, nos                                # (gone has no body: neither a source nor left out)
    assert set(oks) | set(nos) == set(crossport._source_funcs(con, 'v1', True, now)) and crossport.not_sources(con, 'v1', oks, now, {'idle'}) == {'idle': ('idle', 'table')}
    rows = {'flush_all': 'flush_all', 'idle': 'idle.part.2', 'port_open': 'port_open', 'reader_main': 'reader_main', 'scale': 'scale', 'lonely': 'lonely'}       # the functions of the destination v2 that do not match
    R = crossport.skip_records('v1', 'v2', rows, oks, nos, got={'port_open'}, has={'port_open', 'scale'}, why={'reader_main': 'unlike'}, frm='both', xchg={'flush_all': 2}, xcur={'idle'}, xrel={'flush_all': 'same-text'})
    by = {x['name']: x for x in R}
    assert set(by) == {'flush_all', 'idle', 'reader_main', 'scale'}, sorted(by)                                      # port_open got a candidate; v1 has no `lonely` (no pair)
    assert by['flush_all'] == dict(target='v2', func='flush_all', name='flush_all', src='v1', reason='source-differs', judged='now', backup=2, text='same', carry=True, last=None), by['flush_all']
    assert by['idle'] == dict(target='v2', func='idle.part.2', name='idle', src='v1', reason='source-differs', judged='table', backup=0, text='differs', carry=True, last=None), by['idle']
    assert by['reader_main']['reason'] == 'unlike' and by['scale']['reason'] == 'no-place' and 'carry' not in by['scale']
    b2 = {x['name']: x for x in crossport.skip_records('v1', 'v2', rows, oks, nos, frm='backups', xchg={'flush_all': 1})}
    assert (b2['flush_all']['backup'], b2['flush_all']['text'], b2['flush_all']['carry']) == (1, None, True) and (b2['idle']['backup'], b2['idle']['carry']) == (0, False) and b2['port_open']['reason'] == 'no-change'
    c2 = {x['name']: x for x in crossport.skip_records('v1', 'v2', rows, oks, nos, frm='current', xcur={'flush_all'}, xrel={'idle': 'unlike'})}
    assert (c2['flush_all']['backup'], c2['flush_all']['text'], c2['flush_all']['carry']) == (None, 'differs', True) and (c2['idle']['text'], c2['idle']['carry']) == ('unlike', False) and c2['port_open']['reason'] == 'same-text'
    assert [x['name'] for x in crossport.skip_records('v1', 'v2', rows, oks, nos, only={'idle'})] == ['idle']
    L = crossport.skip_lines(R + [dict(target='v2', func='lonely', name='lonely', src=None, reason='no-source')])
    assert L[0].startswith('  not tried (source-differs): 2 (function, source) pair(s)') and '2 of them have something to carry' in L[0], L[0]
    assert 'flush_all' in L[1] and '2 backup change(s)' in L[1] and 'idle' in L[2] and L[2].rstrip().endswith('text differs') and '← v1' in L[1], L[1:3]        # most backup changes first
    assert '--any-state' in L[3] and '1 of the pairs are judged by the functions table' in L[4] and '`recoder scan v1`' in L[4] and L[5].startswith('  no candidate: no-place=1 no-source=1 unlike=1'), L[3:]
    quiet = crossport.skip_lines([dict(by['flush_all'], backup=0, carry=False)])
    assert len(quiet) == 1 and 'none of them has anything to carry' in quiet[0] and crossport.skip_lines([]) == []
    many = crossport.skip_lines([dict(by['flush_all'], name='f%d' % i) for i in range(crossport.SKIP_SHOWN + 3)])
    assert sum(1 for l in many if '←' in l) == crossport.SKIP_SHOWN and any('… 3 more' in l for l in many)
    assert set(crossport.SKIPS) == {'source-differs', 'same-text', 'unlike', 'no-change', 'no-place', 'no-text', 'no-source'}
    src = inspect.getsource(crossport.run); cc = inspect.getsource(crossport.current_changes)
    assert 'not_sources(con, S, oks, now_of(S), only)' in src and 'skip=sk' in src and 'skip_lines(SKIP)' in src and 'skipped=SKIP' in src and "reason='no-source'" in src
    assert "skip[basen] = 'no-text'" in cc and "skip[basen] = 'unlike'" in cc and "skip[basen] = 'same-text'" in cc
    for k in ('skipped[', 'skip{reason: n}', 'source-differs'): assert k in contracts.CONTRACTS['crossport'][2], k

def h11_clone_numbers_follow_the_compile():
    """A function is named, compiled and judged by its symbol of the current compile. The functions table keeps the clone number of the
    last scan (f.constprop.50); the number counts the clones made before the function and moves when another function changes
    (.constprop.49 now). The symbols of the table are paired with those of the compile inside their CU (search.relink); a candidate
    that moves the numbers itself is followed the same way (search.verdict_in); attempts stay under the symbol of the table."""
    import sqlite3
    R = search.relink
    assert R(['f.constprop.50', 'g', 'h.part.3'], ['f.constprop.49', 'g', 'h.part.3', 'k']) == {'f.constprop.50': 'f.constprop.49', 'g': 'g', 'h.part.3': 'h.part.3'}
    assert R(['a.constprop.78', 'a.constprop.79'], ['a.constprop.77', 'a.constprop.78']) == {'a.constprop.78': 'a.constprop.77', 'a.constprop.79': 'a.constprop.78'}   # two clones of one function keep their order
    assert R(['a.constprop.78', 'a.constprop.79'], ['a.constprop.78', 'a.constprop.80', 'a.constprop.81']) == {'a.constprop.78': 'a.constprop.78'}                    # a clone more: only what is certain
    assert R(['a.constprop.5', 'a.constprop.9'], ['a.constprop.5']) == {'a.constprop.5': 'a.constprop.5'} and R(['a.constprop.9'], ['a.constprop.5', 'b']) == {'a.constprop.9': 'a.constprop.5'}
    assert R(['a.isra.3.constprop.12', 'a.isra.3'], ['a.isra.2.constprop.9', 'a.isra.2']) == {'a.isra.3.constprop.12': 'a.isra.2.constprop.9', 'a.isra.3': 'a.isra.2'} and R(['x'], ['y']) == {}
    assert search._cnum('f.isra.3.constprop.12') == (3, 12) and search._cnum('f') == () and R(['a.part.10', 'a.part.9'], ['a.part.2', 'a.part.11']) == {'a.part.9': 'a.part.2', 'a.part.10': 'a.part.11'}   # by number, not by text
    con = sqlite3.connect(':memory:'); con.execute('create table functions(target, cu, func, base, state)')
    con.executemany('insert into functions values(?,?,?,?,?)', [('v1', 'dev', 'pick.constprop.50', 'pick', 'diff'), ('v1', 'dev', 'port_open', 'port_open', 'match'), ('v1', 'dev', 'two.constprop.7', 'two', 'diff'),
                    ('v1', 'dev', 'two.constprop.8', 'two', 'diff'), ('v1', 'dev', 'gone', 'gone', 'missing'), ('v1', 'bad', 'idle.part.4', 'idle', 'diff')])
    now = crossport.Now({'pick.constprop': 'DIFF', 'port_open': 'DIFF', 'two.constprop': 'MATCH'})
    now.cus = {'dev': {'pick.constprop.49': 'DIFF', 'port_open': 'DIFF', 'two.constprop.6': 'MATCH', 'two.constprop.7': 'DIFF', 'fresh': 'MATCH'}, 'io': {'pick.constprop.50': 'MATCH'}}     # (CU `bad` did not compile)
    vw = {f0: (f, v, cu) for b, f, v, st, cu, f0 in crossport._view(con, 'v1', now)}
    assert vw['pick.constprop.50'] == ('pick.constprop.49', 'DIFF', 'dev'), vw                                   # the symbol of the compile - within the CU of the row (CU io has a function that carries the old name)
    assert vw['two.constprop.7'] == ('two.constprop.6', 'MATCH', 'dev') and vw['two.constprop.8'] == ('two.constprop.7', 'DIFF', 'dev'), vw     # each clone its own verdict (not the best of the two)
    assert vw['idle.part.4'] == ('idle.part.4', None, 'bad') and 'gone' not in vw and vw['port_open'] == ('port_open', 'DIFF', 'dev'), vw    # not compiled: the row as it is, the table decides
    assert crossport._diff_funcs(con, 'v1', now) == {'pick': 'pick.constprop.49', 'port_open': 'port_open', 'two': 'two.constprop.7', 'idle': 'idle.part.4'}
    assert crossport._source_funcs(con, 'v1', False, now) == {'two': 'two.constprop.6'} and crossport._source_funcs(con, 'v1', True, now)['pick'] == 'pick.constprop.49'
    assert crossport._diff_funcs(con, 'v1', {'pick.constprop': 'MATCH'}) == {'two': 'two.constprop.8', 'idle': 'idle.part.4'}      # verdicts without symbols (a plain dict): the names of the table
    old = search.baseline
    try:
        search.baseline = lambda t, cus=None, J=8, store=True: {'dev': dict(funcs={'pick.constprop.49': (8, 8, 'DIFF'), 'two.constprop.6': (4, 4, 'MATCH')}), 'io': dict(funcs={'two.constprop.9': (4, 4, 'DIFF')})}
        n = crossport.states_now('v1'); assert n == {'pick.constprop': 'DIFF', 'two.constprop': 'MATCH'} and n.cus == {'dev': {'pick.constprop.49': 'DIFF', 'two.constprop.6': 'MATCH'}, 'io': {'two.constprop.9': 'DIFF'}}, (n, n.cus)
        def boom(*a, **k): raise SystemExit('base: no toolchain')
        search.baseline = boom; n = crossport.states_now('v1'); assert n == {} and n.cus == {}
    finally: search.baseline = old
    b = dict(funcs={'two.constprop.6': (4, 4, 'DIFF'), 'two.constprop.7': (4, 4, 'DIFF'), 'pick.constprop.49': (8, 8, 'DIFF')})
    r = dict(funcs={'two.constprop.5': (4, 4, 'MATCH'), 'two.constprop.6': (4, 4, 'DIFF'), 'pick.constprop.48': (8, 8, 'ALIGN')})       # the candidate removed a clone in front: every number one lower
    assert search.verdict_in(r, 'two.constprop.6', b) == ('two.constprop.5', 'MATCH') and search.verdict_in(r, 'two.constprop.7', b) == ('two.constprop.6', 'DIFF')
    assert search.verdict_in(r, 'pick.constprop.49', b) == ('pick.constprop.48', 'ALIGN') and search.verdict_in(r, 'pick.constprop.50') == ('pick.constprop.48', 'ALIGN')    # (a symbol of the table, no baseline)
    assert search.verdict_in(dict(error='cc: x'), 'pick.constprop.49', b) == (None, None) and search.verdict_in(r, 'absent', b) == (None, None) and not core.is_ok(None)
    assert probe._metric(dict(funcs={'pick.constprop.48': (8, 8, 'MATCH')}, fdiff={}, match=3), 'pick.constprop.50') == (True, 0, 3)          # probe: the table symbol against a compile with another number
    src = inspect.getsource(crossport.run)
    assert 'table_of(T)[fnT][1]' in src and 'search.record(T, key, pat' in src and 'verdict_in(r, fnT, b)' in src and "func=? and pattern=? and src_hash=?', (T, key, pat" in src
    assert 'select cu from functions' not in src and "get('funcs', {}).get(" not in src                           # nothing in the run looks a function up by the symbol of the table any more

def h10_semantic_verdict_wired():
    """crossport compares a candidate judged better / mixed with the baseline by lint (lint.state through the compile job, lint.moved_away)
    and reports it as risky with the items; such a candidate is neither combined further nor applied. The rules themselves are tested on fixtures (public fixture tests)."""
    from .. import lint
    src = inspect.getsource(crossport.run)
    assert "lint.moved_away(b, a)" in src and "e['cls'] = 'risky'" in src and "'lint')" in src and "not e.get('sem')" in src and 'semantic=e.get' in src
    ev = inspect.getsource(search.evaluate); assert "job[6] == 'lint'" in ev and 'lint.state(core.orig(t), o)' in ev and "'|fcmp%d|lint%d'" in ev      # a cache key of its own: results without the state stay valid
    assert "x['judge'] != 'better'" in inspect.getsource(cli.p_crossport)                                         # --apply takes better only
    b = {'f': [[], ['stop(arg0=0)']], 'g': [[['cnt', 'o', 'log']], []]}
    assert lint.moved_away(b, {'f': [[], []], 'g': [[['cnt', 'o', 'log']], []]}) == [('f', [('arg', 'o', 'stop(arg0=0)')])]
    assert lint.moved_away(b, {'g': [[['cnt', 'o', 'log'], ['str', 'o', "'x'"]], []]}) == [('g', [('str', 'o', "'x'")])] and lint.moved_away(b, {}) == []
    assert 'semantic' in contracts.CONTRACTS['crossport'][2]

def h8_port_helpers():
    """A helper (a called function without a row of its own: merged into its caller by the compiler) is found through the calls of the
    function, and its change is carried as a change of the caller; a called function that has its own row is not a helper."""
    si = crossport.info('v1', V1); ti = crossport.info('v2', V2)
    assert crossport.helpers_of('port_open', si, own={'port_open', 'reader_main'}) == ['set_speed'] and crossport.helpers_of('port_open', si, own={'set_speed', 'reader_main'}) == []
    assert crossport._locate(ti, 'set_speed')[0] == 'dev.c.src' and crossport._locate(ti, 'no_such_function') is None
    src = inspect.getsource(crossport.run); assert "'bundle'" in src and "'grow'" in src and 'precheck(' in src and 'pins_fail(' in src
    p = cli.build_parser().parse_args(['crossport', 'x', '--no-helpers', '--no-check', '--depth', '0']); assert p.no_helpers and p.no_check and p.depth == 0
    for k in ('helpers=', 'check=', 'depth='): assert k in inspect.getsource(cli.p_crossport), k

def h22_evidence_comments():
    """A comment a change carries along that cites the original of the source variant (an offset, an address, a quoted instruction, the
    word original) is marked in the candidate - or left out; other comments and the lines the destination had are not touched; a
    marked comment is the same text as the comment it came from."""
    ev = ('mark',) + crossport.evidence_cfg('app_v1')[1:]; mk = ev[1]; assert 'app_v1' in mk      # (the text of the mark is the configuration's)
    T = ['int pick(int a)', '{', '    if (a != 3 && a != 9)', '        a++;', '    return a; /* original +0x10: mov r0, r4 */', '}']
    A = ['int pick(int a)', '{', '    if (a != 3 & a != 9) /* original +0x1c: cmp r0, #3 ; cmpne r0, #9 */', '        a++; // counts once',
         '    s = "/* no comment 0x1234 */"; // see 0x8f20', '    return a; /* original +0x10: mov r0, r4 */', '}']
    assert crossport._comments('x = "a // b"; /* c */ y; // d') == [(14, 21, 16, 19), (25, 29, 27, 29)]
    M = crossport.mark_evidence(A, T, ev)
    assert M[2].endswith('/* %s original +0x1c: cmp r0, #3 ; cmpne r0, #9 */' % mk) and M[3] == A[3] and M[5] == A[5], M     # carried evidence marked; a plain remark and a line of the destination not
    assert M[4] == '    s = "/* no comment 0x1234 */"; // %s see 0x8f20' % mk and crossport.mark_evidence(M, T, ev) == M           # (once)
    D = crossport.mark_evidence(A, T, ('drop',) + ev[1:]); assert D[2] == '    if (a != 3 & a != 9)' and D[4] == '    s = "/* no comment 0x1234 */";' and D[3] == A[3], D
    assert crossport.mark_evidence(A, T, ('keep',) + ev[1:]) == A and crossport.code(M) == crossport.code(A)
    B = [l for l in T]; B2 = [A[0], A[1], A[2], A[3], A[5], A[6]]
    cs, H = crossport.candidates(T, B, B2, dirs=dict(evidence=ev))
    assert cs and all(mk + ' original +0x1c' in '\n'.join(c['N']) for c in cs), [c['N'] for c in cs][:1]
    cs0, _ = crossport.candidates(T, B, B2); assert cs0 and not any(mk in '\n'.join(c['N']) for c in cs0)
    assert crossport.evidence_cfg('app_v1')[0] in ('mark', 'drop', 'keep') and 'app_v1' in crossport.evidence_cfg('app_v1')[1]

def k2_lock_waits_are_told():
    """A lock that is not free at once tells so before it waits (on_wait); shared holders do not wait for each other."""
    import threading, time
    d = tempfile.mkdtemp(prefix='recoder_lock_'); p = d + '/x.lock'; said = []
    try:
        a = core.Lock(p); b = core.Lock(p)
        a.acquire(shared=True); b.acquire(shared=True, on_wait=lambda: said.append('b')); assert said == []
        a.release(); b.release(); a.acquire()
        t = threading.Timer(0.3, a.release); t.start(); t0 = time.time()
        b.acquire(shared=True, on_wait=lambda: said.append('b')); t.join()
        assert said == ['b'] and time.time() - t0 >= 0.2, (said, time.time() - t0)
        b.release()
        from .. import lint
        src = inspect.getsource(lint.target_objs)
        assert src.index('use_copy(t, on_wait') < src.index('exclusive=True') and 'waiting for the build copy' in src       # stale is checked under the shared lock
    finally: shutil.rmtree(d, ignore_errors=True)

def h12_line_rows():
    """`line` counts the functions whose code matches and whose line table differs - a function that does not match yet is not in it, so a
    candidate that joins two lines there ("call; compare" of this original written as one `if (call() != 0)`, as another variant has it)
    passed as better with line +0. For every function the source lines that have line rows are compared with the original as a set
    (file:line; addresses, row counts and discriminators follow the block layout and are left out); a candidate that leaves a line of the
    original without code which the baseline had code for is mixed at best, and the lines are named."""
    A = {'10', '11', 'inc.h:5', '12', '9'}; B = {'10', '11', 'inc.h:5', '13'}
    assert core.row_diff(A, set(A)) is None and core.row_diff(A, B) == [2, 1, ['9', '12'], ['13']] and core.row_diff(B, A) == [1, 2, ['13'], ['9', '12']]
    assert core.row_diff(A, B, named=False) == [2, 1, core.row_digest(['12', '9'])] and core.row_diff(set(), {str(i) for i in range(core.ROWS_KEEP + 1)}) == [0, core.ROWS_KEEP + 1, None, None]
    R = [(0x100, 'm.c', 10, 0, 1), (0x104, 'm.c', 11, 0, 1), (0x108, 'inc.h', 5, 0, 1), (0x10c, 'm.c', 11, 2, 0), (0x110, 'm.c', 20, 0, 1)]; K = [r[0] for r in R]
    assert core._rowset(R, K, 0x101, 0x10, ('m.c',)) == {'10', '11', 'inc.h:5'} and core._rowset(R, K, 0x110, 4, ()) == {'m.c:20'}     # (bit 0 of a Thumb symbol; the next function starts at 0x110; a second row of line 11 is the same line)
    def res(d, rows, fn='pick.constprop.5', m=10, **kw):
        return dict(dict(match=m, total=12, numgap=0, line=2, linebad=['u', 'v'], funcs={fn: (80, 80, 'DIFF'), 'caller': (40, 40, 'DIFF'), 'other': (8, 8, 'MATCH')}, fdiff={fn: (80, 80, d)}, rows=rows), **kw)
    dg = core.row_digest
    b = res(50, {'pick.constprop.5': [1, 1, ['30'], ['31']], 'caller': [1, 0, dg(['30'])], 'other': [3, 0, dg(['7', '8', '9'])]})
    lose = {'caller': [3, 0, dg(['30', '61', '62'])], 'other': [3, 0, dg(['7', '8', '9'])]}; mine = [3, 2, ['30', '61', '62'], ['31', '63']]
    one = res(39, dict(lose, **{'pick.constprop.5': mine})); ren = res(39, dict(lose, **{'pick.constprop.4': mine}), fn='pick.constprop.4')      # (ren: the clone number moved with the candidate)
    two = res(39, dict(b['rows']))                                                                               # the same code with the line breaks of this original
    rd = search.rows_delta(b, ren)
    assert (rd['lost'], rd['back'], rd['new'], rd['gone']) == (4, 0, 1, 0) and rd['funcs'] == {'pick.constprop.4': dict(lost=['61', '62'], back=[], new=1, gone=0), 'caller': dict(lost=['?', '?'], back=[], new=0, gone=0)}, rd
    assert search.rows_delta(b, one)['funcs']['pick.constprop.5'] == rd['funcs']['pick.constprop.4']
    assert search.rows_text(rd) == 'caller 2 rows; pick 61, 62' and search.rows_delta(b, two)['funcs'] == {} and search.rows_text(search.rows_delta(b, two)) == ''
    assert one['line'] == b['line'] and search.classify(b, one, 'pick.constprop.5') == ('mixed', 39) and search.classify(b, two, 'pick.constprop.5') == ('better', 39)      # line +0 both times
    assert search.key(two, 'pick.constprop.5')[0] > search.key(one, 'pick.constprop.5')[0] > search.key(b, 'pick.constprop.5')[0] and search.row_dist(one) == 11
    old = {k: v for k, v in one.items() if k != 'rows'}                                                          # a result without rows (no line tables, or stored before): judged as before
    assert search.classify(b, old, 'pick.constprop.5') == ('better', 39) and search.rows_delta(b, old)['lost'] == 0 and search.rows_delta(old, one)['lost'] == 0
    swap = res(50, {'pick.constprop.5': [1, 1, ['44'], ['31']], 'caller': [1, 0, dg(['44'])], 'other': [3, 0, dg(['7', '8', '9'])]}); rd = search.rows_delta(b, swap)
    assert rd['funcs'] == {'pick.constprop.5': dict(lost=['44'], back=['30'], new=0, gone=0), 'caller': dict(lost=['?'], back=['?'], new=0, gone=0)} and search.classify(b, swap, 'pick.constprop.5') == ('same', 50), rd   # a row lost for a row regained is still a loss
    back = res(50, {'caller': [1, 0, dg(['30'])], 'other': [3, 0, dg(['7', '8', '9'])]}, line=1); assert search.classify(b, back, 'pick.constprop.5') == ('better', 50)
    assert search.classify(b, res(50, dict(b['rows'], other=[5, 0, dg(['5', '6', '7', '8', '9'])]), line=1), 'pick.constprop.5') == ('same', 50)       # fewer functions with a line difference, but two rows of the original gone
    assert search.classify(b, res(60, dict(one['rows']), m=11), 'pick.constprop.5', ['x'])[0] == 'better'                              # a new match stays better - the rows are shown with it
    full = lambda r: dict(rows={'cu': dict(rows=r['rows'], funcs=r['funcs'])})
    assert search.rows_lost(full(b), full(one)) == (4, 'caller 2 rows; pick 61, 62') and search.rows_lost(full(b), full(two)) == (0, '') and search.rows_lost({}, {}) == (0, '')
    src = inspect.getsource(crossport.run); ev = inspect.getsource(search.evaluate)
    assert 'search.rows_delta(b, r)' in src and "'rows -%d/+%d '" in src and 'line rows of the original lost' in src and "[:4] == start[k]['key'][:4]" in src
    assert "r.get('rowsv') == core.ROWS_VERSION" in ev and "rows=s['rows'], rowsv=core.ROWS_VERSION" in ev and 'rownames=True if lint else None' in inspect.getsource(search.fullbuild)      # results stored before are scored again under their key
    for f in (cli.p_apply, cli.p_apply_patch): assert '_rows_warn(b, v)' in inspect.getsource(f), f.__name__
    for c in ('crossport', 'apply', 'apply-patch'): assert 'rows_lost' in contracts.CONTRACTS[c][2], c

def h13_line_rows_of_fixture():
    """The rows of the packaged fixture (the unfinished CU against its original): find_slot is written with other returns - line 39 of the
    original has no code there and line 38 has - which the count of line-table differences does not see, since its code does not match.
    pick_entry differs in a discriminator only (block layout: not a row difference), and the other functions whose code differs have code
    on the lines of the original."""
    from ..tools import linetable as lt
    from . import demo
    if not demo.have_fixtures() or not shutil.which(C.readelf) or not shutil.which(C.nm): return
    d_ = _tmp('rows_')
    try:
        o = d_ + '/codec.obj'; shutil.copyfile(demo.fix('codec.o'), o)                 # (not named .o: read as it is, no temporary link next to it)
        Ro = sorted(lt.rows(demo.fix('demo.elf'))); Fo = lt.funcs(demo.fix('demo.elf')); Rx = sorted(lt.rows(o)); Fx = lt.funcs(o)
        if not Fx or not Rx: return                                                    # binutils of this host do not read the object
        bag = lambda R, F, f: core._rowset(R, [r[0] for r in R], F[f][0], F[f][1], ('codec.c',))
        d = {f: core.row_diff(bag(Ro, Fo, f), bag(Rx, Fx, f)) for f in ('find_slot', 'pick_entry', 'kind_label', 'rate_limit', 'store_rec', 'gain_of', 'grow_len')}
        assert d['find_slot'] == [1, 1, ['39'], ['38']] and bag(Ro, Fo, 'pick_entry') == {'43', '44', '46'}, d
        assert d['pick_entry'] is d['kind_label'] is d['rate_limit'] is d['store_rec'] is d['gain_of'] is d['grow_len'] is None, d
    finally: shutil.rmtree(d_, ignore_errors=True)

# ---------------------------------------------------------------- crossport: the line-table stage
# One function in two variants. In v1 (the source) the line table agrees: the result of the call is compared on the next line, a blank
# line follows, note() stands three lines below the store. In v2 (the destination, 200 lines further down) the code is the same and
# the lines stand differently: call and compare on one line, no blank line, note() pinned five lines below the store.
LS = '''@100
int relay_set(int ch, int on)
{
	int ret;
	ret = dev_ioctl(ch, on);
	if (ret != 0) return -1;

	state[ch] = on;
@109
	note(ch);
	return 0;
}'''.split('\n')
LD = '''@300
int relay_set(int ch, int on)
{
	int ret;
	if ((ret = dev_ioctl(ch, on)) != 0)
		return -1;
	state[ch] = on;
@310
	note(ch);
	return 0;
}'''.split('\n')

def h17_line_layout():
    """The line-table stage carries the way the lines stand: where the text is the same and a line stands at another distance from the
    line in front of it (blank lines, pins), that is a hunk of its own (g<n>), carried with the lines of the source in between. Form
    layout puts the unchanged line behind a text hunk where the source has it; pins are moved by the distance between the variants
    at the line in front, counted with the hunks above already carried. Without the stage nothing of this exists (the code stage
    compares the code lines only)."""
    S = LS[1:]; T = LD[1:]; sn = crossport.linenos(LS)[1:]; tn = crossport.linenos(LD)[1:]
    assert (sn[0], sn[6], sn[8], tn[0], tn[5], tn[7]) == (100, 106, 109, 300, 305, 310)
    assert not crossport.layout_same(T, tn, S, sn) and crossport.layout_same(S, sn, crossport._shift(S, 200), [n + 200 if n else n for n in sn])
    H = crossport.Hunks(T, T, S, tn, sn, layout=True)
    assert len(H.placed) == 2 and H.gaps == {1: (5, 3)} and H.order == crossport.LFORMS and H.label([1]) == 'g1' and H.label([0]) == 'h0' and H.label([0, 1]) == 'all2', (H.placed, H.gaps)
    assert '3 line(s) below' in H.preview([1]) and H.preview([1]).startswith('~ note(ch);')
    N = H.build([1], 'layout'); assert N[6] == '@308' and N[:6] == T[:6] and N[7:] == T[7:], N                    # alone: three lines below the store, where the store stands now (305)
    A = H.build([0, 1], 'layout'); assert A == S[:7] + ['@309'] + S[8:], A                                          # all of it: the text of the source, its pin 109 + 200 (the store has moved down one line)
    assert list(H.forms([0])) == ['layout', 'lines'] and list(H.forms([1])) == ['layout'] and H.forms([0])['layout'][3:7] == S[3:7] and H.forms([0])['lines'][3:6] == S[3:5] + S[6:7]     # forms pin and layout give the same text here: it has the name closest to the source. lines: without the blank line
    cands, H2 = crossport.candidates(T, T, S, 16, tn, sn, None, True)
    assert [c['tag'] for c in cands] == ['all2.layout', 'all2.lines', 'h0.layout', 'g1.layout', 'h0.lines'] and cands[0]['N'] == A, [c['tag'] for c in cands]
    P = crossport.Hunks(T, T, S, tn, sn); assert len(P.placed) == 1 and P.gaps == {} and P.order == crossport.FORMS and set(P.forms([0])) <= set(crossport.FORMS)     # the code stage: the text hunk only, its forms as before
    same = crossport._shift(S, 200); same[7] = '@311'; mn = crossport.linenos(['@300'] + same)[1:]                   # the same text, one pin elsewhere: nothing for the code stage, one layout hunk here
    assert crossport.Hunks(same, same, S, mn, sn).placed == [] and crossport.candidates(same, same, S, 16, mn, sn)[0] == []
    c3, H3 = crossport.candidates(same, same, S, 16, mn, sn, None, True); assert [c['tag'] for c in c3] == ['g0.layout'] and c3[0]['N'] == crossport._shift(S, 200), c3
    # form pin keeps the pin of the destination on the unchanged line behind a text hunk, form layout takes the place the source gives it
    T3 = T[:5] + ['@307'] + T[5:]; n3 = crossport.linenos(['@300'] + T3)[1:]; H4 = crossport.Hunks(T3, T3, S, n3, sn, layout=True); f4 = H4.forms([0])
    assert list(f4) == ['layout', 'pin'] and '@307' in f4['pin'] and '@307' not in f4['layout'] and f4['layout'][5:7] == ['', '\tstate[ch] = on;'], f4
    # two places that differ, the second only because of the first: carried together the second pin stays where it is
    U = ['a();', 'b();', '@14', 'c();', 'd();', '@18', 'e();']; V = ['a();', 'b();', '@115', 'c();', 'd();', '@118', 'e();']
    un = [10, 11, None, 14, 15, None, 18]; vn = [110, 111, None, 115, 116, None, 118]
    H5 = crossport.Hunks(['f()', '{'] + V, ['f()', '{'] + V, ['f()', '{'] + U, [108, 109] + vn, [8, 9] + un, layout=True)
    assert H5.gaps == {0: (4, 3), 1: (2, 3)} and H5.build([0], 'layout')[2:] == ['a();', 'b();', '@114', 'c();', 'd();', '@118', 'e();'] == H5.build([0, 1], 'layout')[2:]
    assert H5.build([1], 'layout')[2:] == ['a();', 'b();', '@115', 'c();', 'd();', '@119', 'e();'] and crossport._renum(['x', '@7', 'y', 'z']) == [1, None, 7, 8]
    # two candidates of one file: each directory holds the whole file with one of them, so the second copied over the first takes it back - the diffs do not
    F0 = {'dev.c.src': '\n'.join(LD + ['@400'] + [l.replace('relay_set', 'relay_clr') for l in T]) + '\n'}; L0 = F0['dev.c.src'].split('\n'); k2 = len(LD) + 1
    m1 = {'dev.c.src': '\n'.join(LD[:1] + H.build([0], 'layout') + L0[len(LD):])}; m2 = {'dev.c.src': '\n'.join(L0[:k2 + 3] + S[3:6] + L0[k2 + 5:])}
    d1 = crossport.udiff(m1, F0); d2 = crossport.udiff(m2, F0)
    assert d1.startswith('--- dev.c.src\n+++ dev.c.src\n@@ ') and '+\tret = dev_ioctl(ch, on);\n' in d1 and crossport.udiff({}, F0) == '' and crossport.udiff({'dev.c.src': 'a\nb'}, {'dev.c.src': 'a\nc'}).endswith('+b\n\\ No newline at end of file\n')
    if shutil.which('patch'):
        d_ = _tmp('udiff_')
        try:
            open(d_ + '/dev.c.src', 'w').write(F0['dev.c.src'])
            for d in (d1, d2):
                open(d_ + '/x.patch', 'w').write(d); r = subprocess.run(['patch', '-p0', '--batch', '--forward', '--no-backup-if-mismatch', '-d', d_, '-i', d_ + '/x.patch'], capture_output=True, text=True); assert r.returncode == 0, r.stdout
            both = open(d_ + '/dev.c.src').read(); assert both.count('\tif (ret != 0) return -1;') == 2 and m2['dev.c.src'].count('\tif (ret != 0) return -1;') == 1, both
        finally: shutil.rmtree(d_, ignore_errors=True)
    assert "x['patch'] = x['diff'] if x['kind'] == 'line' else d" in inspect.getsource(crossport.run) and "patch=x.get('diff') or x['patch']" in inspect.getsource(cli.p_crossport)
    src = inspect.getsource(crossport.run)
    for k in ("current_changes(S, T, only, False, helpers, ok=dict(lok, **part), bad=lbad, layout=True, skip=lsk, ren=am)", "search.line_judge(b, r, fnT)", "('code',) if e['line'] else ()", "kind='line' if e['line'] else 'code'", "'crossport%s:%s:%s:%s' % ('-line'"): assert k in src, k
    a = cli.build_parser().parse_args(['crossport', '--only-lines']); assert a.only_lines and not a.no_lines and "lines=not getattr(a, 'no_lines', False)" in inspect.getsource(cli.p_crossport)
    for k in ('kind (code | line)', 'lines{before, after', 'lines{on, targets'): assert k in contracts.CONTRACTS['crossport'][2], k

# One function in two variants again. The source (v1) gives two statements another line with `#line` and returns to the line of the
# generated file in front of the next pin (`#line 115` stands on line 114); the destination (v2, 200 lines further down) has the plain
# text, with a pin in the middle of the stretch.
ZS = '''@100
int link_up(int ch)
{
	int n;
	if (ch < 0) {
		n = 4;
#line 104
		mark(ch);
#line 106
	} else {
		n = 8;
#line 61 "/opt/sdk/include/fast.h"
		mark(n);
#line 108 "/src/v1/drv/link.c"
	}
#line 115
@118
	note(ch, n);
	return 0;
}'''.split('\n')
ZD = '''@300
int link_up(int ch)
{
	int n;
	if (ch < 0) {
		n = 4;
		mark(ch);
	} else {
@307
		n = 8;
		mark(n);
	}
@318
	note(ch, n);
	return 0;
}'''.split('\n')

def h19_line_directives():
    """`#line` directives are carried as the zone they form: from the first directive to the one that returns to the line of the
    generated file the compiler counts other lines than the file has, so the directives, the lines between them and their blank
    lines are one hunk (z<n>) - carried one by one each directive is one more line in a stretch that the pin of the destination
    behind it leaves no room for, which the line generator rejects (the pin check: line-pin). The numbers of the directives that
    count the file itself move with the pins, a directive that names a header keeps its number (and the unnamed one behind it,
    which counts that header), the name of the file itself is the path below the mount point of the destination, and the
    directive in front of a pin is the line it has in the generated file + 1 whatever stands above it."""
    S = ZS[1:]; T = ZD[1:]; sn = crossport.linenos(ZS)[1:]; tn = crossport.linenos(ZD)[1:]
    dirs = dict(own={'link.c'}, name=('link.c', 'link.c'), ren=('/src/v1', '/src/v2'))
    assert (sn[4], sn[5], sn[14], sn[16], tn[4], tn[8], tn[12]) == (104, 105, 114, 118, 304, 307, 318), (sn, tn)
    assert crossport.zones(S, sn, {'link.c'}) == [(5, 14)] == crossport.zones(S) and crossport.zones(T, tn) == [] and crossport.zones(S[:8], sn[:8]) == [(5, 7)]     # never returns: up to the last directive
    two = S[:6] + ['#line 107', 'x();'] + S[6:]; n2 = list(range(100, 100 + len(two)))
    assert crossport.zones(two, n2, {'link.c'})[0] == (5, 6) and len(crossport.zones(two, n2, {'link.c'})) == 2          # a directive that names its own next line closes a zone
    assert crossport.is_directive('  # line 12 "a.h"') and not crossport.is_directive('#define line 3') and not crossport.is_directive('x = 1; /* #line 4 */')
    sh = crossport._shift(['@10', '#line 104', 'a();', '#line 61 "/opt/sdk/include/fast.h"', '#line 70', '#line 108 "/src/v1/drv/link.c"', '#line 115'], 200, dirs)
    assert sh == ['@210', '#line 304', 'a();', '#line 61 "/opt/sdk/include/fast.h"', '#line 70', '#line 308 "/src/v2/drv/link.c"', '#line 315'], sh
    assert crossport._shift(['#line 5', '#line 9 "x.c"'], 3) == ['#line 8', '#line 9 "x.c"'] and crossport._shift(['@7 x'], -2) == ['@5 x']      # without the names: an unnamed directive at the start counts the file
    H = crossport.Hunks(T, T, S, tn, sn, layout=True, dirs=dirs)
    assert len(H.placed) == 1 and H.zoned == {0} and H.gaps == {} and H.label([0]) == 'z0' and H.preview([0]).startswith('#line zone, 5 line(s) → 10: + #line 104 / #line 106'), (H.placed, H.preview([0]))
    assert list(H.forms([0])) == ['layout'] and crossport.Hunks(T, T, S, tn, sn, dirs=dirs).forms([0]).keys() == {'pin'}       # the zone as it stands in the source: no form without its lines (pin and layout are the same text here)
    N = H.build([0], 'layout')
    want = T[:5] + ['#line 304', S[6], '#line 306', S[8], S[9], '#line 61 "/opt/sdk/include/fast.h"', S[11], '#line 308 "/src/v2/drv/link.c"', S[13], '#line 315', '@318'] + T[12:]
    assert N == want and '@307' not in N, N                                                 # the pin inside the zone is gone: the directives say which line is which
    text = '\n'.join(ZD[:1] + N); assert linepad.pad(text).split('\n')[313] == '#line 315' and crossport.resync(None, 'link.c.src', text, None, 'pad') == (text, None)
    lm = core.line_map(None, 'link.c.src', text.split('\n'), 'pad'); k = text.split('\n').index('\tnote(ch, n);')
    assert lm.cc[k] == ('link.c', 318) and lm.cc[k - 3] == ('link.c', 308) and lm.cc[k - 5] == ('fast.h', 61) and lm.cc[k - 7] == ('link.c', 307) and lm.cc[k - 10] == ('link.c', 304), lm.cc[k - 12:k + 1]
    one = '\n'.join(ZD[:6] + ['#line 304'] + ZD[6:]); e = None                               # one directive alone, as it used to be carried: a line more in front of the pin
    try: linepad.pad(one)
    except linepad.LinepadError as x: e = str(x)
    assert e and crossport._pin_of(e) == '@307', e
    up = '\n'.join(ZD[:3] + [''] + N[2:])                                                    # a line more above the zone: the last directive stands one line lower - and says so
    r, why = crossport.resync(None, 'link.c.src', up, None, 'pad'); L = r.split('\n')
    assert why is None and '#line 316' in L and '#line 315' not in L and [l for l in L if l.startswith('#line')][:4] == ['#line 304', '#line 306', '#line 61 "/opt/sdk/include/fast.h"', '#line 308 "/src/v2/drv/link.c"'], L
    assert crossport.resync(None, 'link.c.src', up, [(0, 5)], 'pad') == (up, None)             # only the edited lines are looked at
    hd = '\n'.join(ZD[:1] + N[:11] + ['@318'] + N[16:])                                      # a pin right behind the header directive: no number makes that a line of this file
    assert crossport.resync(None, 'link.c.src', hd, None, 'pad') == (hd, 'line-pin:@318 behind #line "fast.h"')
    cands, H2 = crossport.candidates(T, T, S, 16, tn, sn, None, True, dirs); assert [c['tag'] for c in cands] == ['z0.layout'] and cands[0]['N'] == N, [c['tag'] for c in cands]
    back = crossport.Hunks(S, S, T, sn, tn, layout=True, dirs=dirs)                            # the other way round: the zone of the destination goes as a whole
    assert len(back.placed) == 1 and back.zoned == {0} and [l for l in back.build([0], 'layout') if crossport.is_directive(l)] == [], back.placed
    src = inspect.getsource(crossport.run); assert 'resync(T, f, F[f], spans)' in src and 'dirs = dict(own=' in src and "core.TARGETS[c['src']].get('mount'" in src

def h18_line_judge():
    """A line-table candidate is judged by the code and by the rows: `code` as soon as a byte or relocation of any function of the CU
    differs from the baseline (whatever the rows do), `better` when fewer rows of the line tables differ from the original, no
    function has more than before and no row of the original is lost, `mixed` when one of the two does not hold. Which functions
    are destinations and sources: every clone must match in code; a function is clean only when every clone is."""
    assert core.line_dist(['0:10', '4:11', '8:12'], ['0:10', '4:11', '8:12']) == 0 and core.line_dist(['0:10', '4:11', '8:12'], ['0:10', '4:12', '8:11']) == 2
    assert core.line_dist(['0:10', '4:11', '8:12'], ['0:10', '8:12']) == 1 and core.line_dist(['0:10', '4:11/d2'], ['0:10', '4:11']) == 1 and core.line_dist([], ['0:1', '4:2']) == 2
    def res(dist, code=None, rows=None, **kw):
        return dict(dict(match=2, total=3, numgap=0, line=len(dist), linebad=sorted(dist), linedist=dist, rows=rows or {}, fdiff={'f.part.3': (8, 8, 0)},
                         funcs={'f.part.3': (8, 8, 'MATCH'), 'g': (8, 8, 'ALIGN'), 'h': (8, 8, 'DIFF')}, code=dict(all='A', funcs=dict({'f.part.3': '1', 'g': '2', 'h': '3'}, **(code or {})))), **kw)
    b = res({'f.part.3': 3, 'g': 1}); J = lambda r: search.line_judge(b, r, 'f.part.3')
    c, i = J(res({'g': 1})); assert c == 'better' and (i['before'], i['after'], i['cu_before'], i['cu_after'], i['fixed'], i['worse'], i['changed'], i['lost']) == (3, 0, 4, 1, ['f.part.3'], [], [], 0), (c, i)
    c, i = J(res({'f.part.3': 1, 'g': 1})); assert c == 'better' and (i['after'], i['fixed']) == (1, [])                           # fewer rows, not all of them: better, not done
    c, i = J(res({'g': 1}, code={'h': '9'})); assert c == 'code' and i['changed'] == ['h']                                          # the rows agree and another function compiles differently: out
    c, i = J(dict(res({'g': 1}), code=dict(all='B', funcs=b['code']['funcs']))); assert c == 'code' and i['changed'] == ['(data)']
    c, i = J(res({'f.part.3': 1, 'g': 2})); assert c == 'mixed' and i['worse'] == ['g']
    c, i = J(res({'g': 1}, rows={'h': [1, 0, ['61'], []]})); assert c == 'mixed' and i['lost'] == 1                                 # a row of the original lost in a function that does not match
    assert J(res({'f.part.3': 3, 'g': 1}))[0] == 'same' and J(res({'f.part.3': 3, 'g': 2}))[0] == 'worse' and J(res({'f.part.3': 2, 'g': 2}))[0] == 'mixed' and J(dict(error='cc: x')) == ('error', None)
    K = lambda r: search.line_key(r, J(r)[1])
    assert K(res({'g': 1})) > K(res({'f.part.3': 1, 'g': 1})) > K(res({'f.part.3': 1, 'g': 2})) > K(b)
    import sqlite3
    con = sqlite3.connect(':memory:'); con.execute('create table functions(target, cu, func, base, state)')
    con.executemany('insert into functions values(?,?,?,?,?)', [('v2', 'dev', 'relay_set', 'relay_set', 'match'), ('v2', 'dev', 'scale', 'scale', 'match'), ('v2', 'dev', 'scale.part.2', 'scale', 'match'),
                    ('v2', 'dev', 'probe', 'probe', 'match'), ('v2', 'dev', 'probe.constprop.1', 'probe', 'diff'), ('v2', 'dev', 'idle', 'idle', 'match'), ('v2', 'io', 'flush', 'flush', 'match')])
    now = crossport.Now({'relay_set': 'MATCH', 'scale': 'MATCH', 'scale.part': 'ALIGN', 'probe': 'MATCH', 'probe.constprop': 'DIFF', 'idle': 'MATCH'})
    now.cus = {'dev': {'relay_set': 'MATCH', 'scale': 'MATCH', 'scale.part.4': 'ALIGN', 'probe': 'MATCH', 'probe.constprop.1': 'DIFF', 'idle': 'MATCH'}}
    assert crossport._line_funcs(con, 'v2', now) == ({}, {}, {})                                                                   # no line state (no line tables, or the target could not be built)
    now.linebad = {'dev': {'relay_set', 'scale.part.4', 'probe'}}
    bad, clean, n = crossport._line_funcs(con, 'v2', now, {'dev': {'relay_set': 5, 'scale.part.4': 2}})
    assert bad == {'relay_set': 'relay_set', 'scale': 'scale.part.4'} and clean == {'idle': 'idle'} and n == {'relay_set': 5, 'scale': 2}, (bad, clean, n)      # probe: a clone does not match in code - the code stage; flush: its CU was not compiled
    from . import demo
    if not demo.have_fixtures(): return
    from elftools.elf.elffile import ELFFile
    d_ = _tmp('code_')
    try:
        o = d_ + '/util.obj'; shutil.copyfile(demo.fix('util.o'), o); st = core.code_state(o); assert st['funcs'] and len(st['all']) == 16
        with open(o, 'rb') as f:
            e = ELFFile(f); dl = e.get_section_by_name('.debug_line'); tx = next(s for s in e.iter_sections() if s.name.startswith('.text') and s['sh_size'])
            off_l = dl['sh_offset'] + dl['sh_size'] - 2; off_t = tx['sh_offset']
            fn = min((s['st_value'] & ~1, s.name) for s in e.get_section_by_name('.symtab').iter_symbols() if s['st_info']['type'] == 'STT_FUNC' and s['st_size'] and e.get_section(s['st_shndx']).name == tx.name)[1]
        def poke(path, off):
            raw = bytearray(open(o, 'rb').read()); raw[off] ^= 0x40; open(path, 'wb').write(bytes(raw)); return core.code_state(path)
        assert poke(d_ + '/lines.obj', off_l) == st and 'obj' not in st                                                             # another line table: the same code
        so, sl = core.code_state(o, obj=True), core.code_state(d_ + '/lines.obj', obj=True); assert {k: v for k, v in so.items() if k != 'obj'} == st and so['all'] == sl['all'] and so['obj'] != sl['obj'] and len(so['obj']) == 16      # ... and, asked for, another object (obj: what tells a build that did not compile an edit of line rows)
        t = poke(d_ + '/text.obj', off_t); assert t['all'] != st['all'] and [k for k in st['funcs'] if st['funcs'][k] != t['funcs'][k]] == [fn], fn      # one byte of the first function
    finally: shutil.rmtree(d_, ignore_errors=True)

# ---------------------------------------------------------------- running commands in parallel
def k1_locks():
    """Locks between processes: a lock file is held by one holder at a time (exclusive) or by several readers (shared), nesting in one
    process works, and a kept lock survives `with`. The DB connection is per process, waits for locks and starts write transactions at once."""
    import threading, time
    d = _tmp('lock_'); path = d + '/a.lock'
    try:
        inside = [0]; worst = [0]; n = [0]
        def work():
            L = core.Lock(path)                              # one object per holder, as separate processes have
            for _ in range(20):
                with L:
                    inside[0] += 1; worst[0] = max(worst[0], inside[0]); n[0] += 1; time.sleep(0.0005); inside[0] -= 1
        ts = [threading.Thread(target=work) for _ in range(8)]
        for t in ts: t.start()
        for t in ts: t.join()
        assert worst[0] == 1 and n[0] == 160, (worst, n)
        a = core.Lock(path).acquire(shared=True); b = core.Lock(path).acquire(shared=True)          # two readers at once
        got = []
        c = core.Lock(path); w = threading.Thread(target=lambda: (c.acquire(), got.append(time.time()))[1]); w.start(); time.sleep(0.15)
        assert not got; t0 = time.time(); a.release(); b.release(); w.join(5); assert got and got[0] >= t0, got       # the writer waited for both
        c.release()
        L = core.lock(path); assert core.lock(path) is L and L is not core.lock(d + '/b.lock')
        with L:
            with L: assert L.depth == 2
            assert L.fd is not None
        assert L.fd is None and L.depth == 0
        L.acquire(shared=True); L.keep = True
        with L: pass
        assert L.fd is not None; L.release(); assert L.fd is None and not L.keep
        got = []; x = core.Lock(path)
        with core.shared([path, path]):                      # a build that reads files of a neighbouring copy keeps that copy from being rebuilt
            w = threading.Thread(target=lambda: (x.acquire(), got.append(1))[1]); w.start(); time.sleep(0.15); assert not got
        w.join(5); assert got; x.release()
    finally: shutil.rmtree(d, ignore_errors=True)
    con = core.db(); assert con.isolation_level == 'IMMEDIATE' and core.DB_TIMEOUT >= 60
    pid = core._DB_PID; core._DB_PID = -1                     # as in a forked worker: the inherited connection is set aside, a new one opened
    try: c2 = core.db(); assert c2 is not con and con in core._DB_FORKED and core._DB_PID == os.getpid() and c2.execute('select count(*) from patterns').fetchone()
    finally: core._DB_PID = os.getpid() if core._DB is not con else pid
    for fn, what in ((core.base_dir, 'lock('), (search.verify_copy, 'core.lock('), (search.evaluate, 'core.db()')): assert what in inspect.getsource(fn), fn.__name__
    from .. import status, lint, audit
    assert status.aux_owners(['b/x.sh', 'b/y.sh', 'c/z', 'a/own.sh'], {'a': 'A', 'b': 'B'}, 'a', '/l/%s.lock') == ['/l/B.lock'] and 'core.shared(' in inspect.getsource(status.build)
    assert 'copy_lock(t)' in inspect.getsource(status.build) and 'use_copy(' in inspect.getsource(lint.target_objs) and 'executemany' in inspect.getsource(status.run_all)
    assert '_lock(t)' in inspect.getsource(audit.workdir) and all('_one_at_a_time' in inspect.getsource(f) for f in (cli.p_apply, cli.p_apply_patch))

def h5_patch_names():
    """apply-patch finds the files of a unified diff by name whatever prefix their paths carry (git a/ b/, src/, the target directory, an absolute
    path, mixed in one patch); a path that is no source file is reported, hunk lines that look like headers are left alone."""
    names = ['util.c.src', 'io.item.src', 'lib/util.c.src']
    H = lambda a, b: ['--- ' + a, '+++ ' + b, '@@ -1,2 +1,2 @@', ' keep', '-old', '+new']
    P = H('a/src/util.c.src', 'b/src/util.c.src') + ['diff --git a/src/io.item.src b/src/io.item.src', 'index 111..222 100644'] + H('app/src/io.item.src\t2024-01-01', 'app/src/io.item.src\t2024-01-02') \
        + H('/abs/path/app/src/lib/util.c.src', '/abs/path/app/src/lib/util.c.src') + H('util.c.src', 'util.c.src')
    txt, bad = cli._patch_names('\n'.join(P), names)
    assert bad == [] and [l for l in txt.split('\n') if l.startswith(('--- ', '+++ '))] == ['--- util.c.src', '+++ util.c.src', '--- io.item.src', '+++ io.item.src',
                                                                                         '--- lib/util.c.src', '+++ lib/util.c.src', '--- util.c.src', '+++ util.c.src'], txt
    assert 'diff --git' not in txt and 'index 111' not in txt and txt.count('@@ -1,2 +1,2 @@') == 4 and txt.count('-old') == 4
    txt, bad = cli._patch_names('\n'.join(H('a/src/other.c.src', 'b/src/other.c.src') + H('/dev/null', 'b/src/new.c.src')), names)
    assert bad == ['b/src/other.c.src a/src/other.c.src', 'b/src/new.c.src'], bad
    body = ['--- util.c.src', '+++ util.c.src', '@@ -1,3 +1,3 @@', ' a', '--- gone', '+++ come', ' @@ not a header', ' z']          # removed / added lines that begin with "-- " / "++ "
    txt, bad = cli._patch_names('\n'.join(body), names); assert bad == [] and txt.split('\n') == body, txt

def h21_edited_copy_names():
    """apply-patch knows an edited copy by its name. A copy kept under another name is no patch: it used to go to patch(1), which said
    only that it found garbage. Such an input is reported as what it is (name-mismatch) with the source file it is most like, and
    --as names the file it replaces; a diff, a copy under its own name and a directory of copies are read as before."""
    import io, contextlib, difflib
    old = 'int f(int a)\n{\n\tint n = a + 1;\n\tif (n > 4) n = 4;\n\treturn n;\n}\n\nint g(int a)\n{\n\treturn a * 2;\n}\n'; new = old.replace('n > 4', 'n >= 4')
    F0 = {'util.c.src': old, 'io.item.src': 'void put(int c)\n{\n\tout(c);\n}\n', 'lib/util.c.src': 'long h(long a)\n{\n\treturn a - 1;\n}\n'}
    ud = ''.join(difflib.unified_diff(old.splitlines(True), new.splitlines(True), 'a/src/util.c.src', 'b/src/util.c.src'))
    cd = ''.join(difflib.context_diff(old.splitlines(True), new.splitlines(True), 'util.c.src', 'util.c.src'))
    assert cli._is_diff(ud) and cli._is_diff('diff --git a/src/util.c.src b/src/util.c.src\nindex 1..2 100644\n' + ud) and cli._is_diff(cd)
    assert not cli._is_diff(new) and not cli._is_diff('') and not cli._is_diff('4c4\n< \tif (n > 4) n = 4;\n---\n> \tif (n >= 4) n = 4;\n') and not cli._is_diff('--- a\n+++ b\n')
    N = cli._src_named
    assert N(F0, '/tmp/w/util.c.src') == 'util.c.src' and N(F0, '/tmp/w/lib/util.c.src') == 'lib/util.c.src' and N(F0, 'io.item.src') == 'io.item.src' and N(F0, '/tmp/w/util_v2.src') is None and N(F0, '/tmp/w/xutil.c.src') is None
    near = cli._closest_src(new, F0); assert near[0][0] == 'util.c.src' and near[0][1] >= 0.8 > cli.CLOSE and len(near) == 3 and near[1][1] < cli.CLOSE, near
    assert cli._closest_src('', F0) == [] and cli._closest_src('some notes\n', F0)[0][1] == 0
    p = cli.build_parser().parse_args(['apply-patch', 't', 'x.src', '--as', 'util.c.src', '--dry-run']); assert p.as_file == 'util.c.src' and p.dry_run
    assert "getattr(a, 'as_file', None)" in inspect.getsource(cli.p_apply_patch) and 'name-mismatch' in contracts.CONTRACTS['apply-patch'][2] and 'closest[' in contracts.CONTRACTS['apply-patch'][2]
    if not core.TARGETS: return
    t = list(core.TARGETS)[0]; d = _tmp('names_'); keep = search.read_src
    def M(spec, as_=None):
        why = {}; buf = io.StringIO()
        with contextlib.redirect_stdout(buf): m = cli._manual_files(t, spec, as_, why)
        return m, why, buf.getvalue()
    try:
        search.read_src = lambda tt, dd=None: dict(F0)
        for n, s_ in (('util_v2.src', new), ('util.c.src', new), ('notes.txt', 'some notes\n'), ('same.src', old), ('u.patch', ud)): open(d + '/' + n, 'w').write(s_)
        m, why, o = M(d + '/util_v2.src')
        assert m is None and why['reason'] == 'name-mismatch' and why['input'] == 'util_v2.src' and why['closest'][0] == dict(file='util.c.src', likeness=near[0][1]), why
        assert 'neither a diff nor named like a source file' in o and 'closest by content: util.c.src' in o and o.rstrip().endswith('--as util.c.src') and 'garbage' not in o, o
        m, why, o = M(d + '/notes.txt'); assert m is None and why['reason'] == 'name-mismatch' and 'no source file of %s is like it' % t in o and '--as' not in o, o
        assert M(d + '/util_v2.src', 'util.c.src')[0] == {'util.c.src': new} and M(d + '/util_v2.src', 'b/src/lib/util.c.src')[0] == {'lib/util.c.src': new} and M(d + '/same.src', 'util.c.src')[0] == {}
        m, why, o = M(d + '/util_v2.src', 'util.c'); assert m is None and why['reason'] == 'name-mismatch' and 'close names: util.c.src' in o, o
        assert M(d + '/util.c.src')[:2] == ({'util.c.src': new}, {})                                  # under its own name: as before
        for bad in ((d + '/u.patch', 'util.c.src'), (d, 'util.c.src')):                                # --as is for one edited copy
            try: M(*bad); raise AssertionError('--as accepted for %s' % bad[0])
            except SystemExit as e: assert '--as' in str(e), e
        assert M(d)[0] == {'util.c.src': new}                                                         # a directory: the files named like source files
        os.mkdir(d + '/other'); open(d + '/other/util.c.src.new', 'w').write(new); m, why, o = M(d + '/other')
        assert m is None and why['reason'] == 'name-mismatch' and 'no file of the directory' in o and 'util.c.src.new' in o and 'closest by content: util.c.src' in o, o
        if shutil.which('patch'): assert M(d + '/u.patch')[:2] == ({'util.c.src': new}, {})           # a diff goes to patch(1) as before
    finally: search.read_src = keep; shutil.rmtree(d, ignore_errors=True)

def l1_guard_relations():
    """lint path facts, the parts that need no binary: comparisons are normalised (`> K` is `>= K+1`, unsigned `>= 1` is `!= 0`, exchanged operands,
    a compare without a constant keeps only its class) - double-word compares the same way over 64 bits, with the conditions their flags
    really carry -, a register constant counts as a compare constant only when no immediate could hold it,
    call keys that may name other sites on the two sides are found, and the calls that do not return are known."""
    from .. import lint
    R = lint.guard_rel
    assert R('cmp', 5, False, 'GT') == ('>=', 6) and R('cmp', 5, False, 'LE') == ('<', 6) and R('cmp', 5, False, 'HI') == ('u>=', 6) and R('cmp', 5, False, 'LS') == ('u<', 6)
    assert R('cmp', 0, False, 'HI') == ('!=', 0) and R('cmp', 0, False, 'LS') == ('==', 0) and R('cmp', 1, False, 'HS') == ('!=', 0) and R('cmp', 1, False, 'LO') == ('==', 0)
    assert R('cmp', 0, False, 'MI') == ('<', 0) and R('cmp', 0, False, 'PL') == ('>=', 0) and R('cmp', -1, False, 'EQ') == ('==', -1) and R('cmp', 0xffffffff, False, 'NE') == ('!=', -1)
    assert R('cmp', 5, True, 'LT') == R('cmp', 5, False, 'GT') and R('cmp', 5, True, 'HS') == R('cmp', 5, False, 'LS')                    # 5 < x  is  x > 5
    assert R('cmp', None, False, 'LT') == R('cmp', None, False, 'GT') == ('<', None) and R('cmp', None, False, 'GE') == R('cmp', None, False, 'LE') == ('>=', None)
    assert R('cmp', None, False, 'EQ') == ('==', None) != R('cmp', None, False, 'NE') and R('cmp', 3, False, 'VS') is None
    assert R('tst', 4, False, 'NE') == ('&!=0', 4) and R('tst', 4, False, 'EQ') == ('&==0', 4) and R('tst', 4, False, 'MI') is None and R('teq', 7, False, 'EQ') == ('==', 7)
    assert R('switch', None, False, 'EQ') == ('switch', None) and R('f:lsls', 31, False, 'MI') == ('lsls mi', None)
    W = lambda rel, K: (rel + lint.WIDE, K)                                                                          # double-word compares: the same normalisation over 64 bits, named apart
    assert R('cmp64', 999, True, 'HS') == R('cmp64', 1000, False, 'LO') == R('cmp64', 999, False, 'LS') == W('u<', 1000) != R('cmp', 1000, False, 'LO')      # 999 >= x  is  x < 1000  is  x <= 999
    assert R('cmp64', 999, True, 'LO') == R('cmp64', 999, False, 'HI') == R('cmp64', 1000, False, 'HS') == W('u>=', 1000) and R('cmp64', 53, False, 'HI') == R('cmp64', 54, False, 'HS')
    assert R('cmp64', 1 << 32, False, 'EQ') == W('==', 1 << 32) and R('cmp64', 0, False, 'HI') == W('!=', 0) and R('cmp64', lint.M64, False, 'LS') == W('u<=', -1) and R('cmp64', (1 << 32) - 1, False, 'HI') == W('u>=', 1 << 32)
    assert R('cmp64s', 99999, True, 'GE') == R('cmp64s', 100000, False, 'LT') == W('<', 100000) and R('cmp64s', lint.M64, False, 'GE') == W('>=', -1) and R('cmp64s', 5, False, 'LO') == W('u<', 5)
    assert R('cmp64', 5, False, 'GE') is None and R('cmp64', 5, False, 'MI') is None and R('cmp64s', 5, False, 'EQ') is None and R('cmp64s', 5, False, 'HI') is None and R('cmp64s', 5, True, 'LS') is None   # flags the pair does not set
    assert R('cmp64', None, False, 'LO') == R('cmp64', None, True, 'HI') == W('u<', None) != R('cmp', None, False, 'LO') and R('cmp64s', None, False, 'GE') == W('>=', None)
    N = lint._negrel; assert N('u<' + lint.WIDE) == 'u>=' + lint.WIDE and N('>=') == '<' and N('==') == '!=' and N('&!=0') == '&==0' and N('u<=') == 'u>' and N('switch') is None and N('lsls mi') is None
    assert lint.GRADE['flip'] == 'B' and lint.CATS.index('flip') < lint.CATS.index('path') and lint._fmt_item('flip', ('f', None, W('u<', 1 << 40))) == 'f when (64-bit) u< 0x10000000000' and lint._fmt_item('path', ('f', None, ('<', -5000))) == 'f when < 0xffffec78'
    assert all(lint._immediate(v) for v in (0, 1, 255, 0x3fc, 0xff000000, -1, -256, 0x00ab00ab, 0xcdcdcdcd, 0x1fe00)) and not any(lint._immediate(v) for v in (0x12345, 1001, 0x2e3b))
    K = lambda cb, **a: (cb, tuple(sorted(((int(k[1:]), ('c', v)) for k, v in a.items()), key=repr)))
    both = {K('log', a0=4, a5=1), K('log', a0=4, a5=2), K('put', a1=1)}
    assert lint._overlap(both, set(both)) == set()                                                                  # the same keys on both sides: nothing is tainted
    assert lint._overlap(both | {K('log', a0=4)}, both) == {K('log', a0=4, a5=1), K('log', a0=4, a5=2)}             # a site without the telling argument, on one side only
    assert lint._overlap(both | {('put', ())}, both) == {K('put', a1=1)} and lint._overlap(both | {K('log', a0=3, a5=1)}, both) == set()
    assert lint._keydesc(('amb', 0x12345, ('s', b'text'))) == ('s', b'text') and lint._keydesc(('amb', 0x12345, ('g', 'tab', 8))) == ('c', 0x12345) and lint._keydesc(('c', 3)) == ('c', 3)
    assert {'abort', '__stack_chk_fail', '_Unwind_Resume', '__cxa_throw'} <= lint.NORETURN and lint.GRADE['follow'] == 'B' and lint.GRADE['path'] == lint.GRADE['pathv'] == 'C'
    assert lint._sccs([0, 1, 2, 3], [[1], [2], [1, 3], []]) and sorted(map(sorted, lint._sccs([0, 1, 2, 3], [[1], [2], [1, 3], []]))) == [[0], [1, 2], [3]]

# ---------------------------------------------------------------- names, plug-ins, tools
def i3_cxx_names():
    """Finding class member functions: mangled name -> name parts, position of the definition in the source (declarations and calls are skipped)."""
    assert srctext.cxx_parts('_ZN6Parser11parse_blockEv') == ['Parser', 'parse_block'] and srctext.cxx_parts('_ZN6ParserD1Ev') == ['Parser', '~Parser']
    assert srctext.cxx_parts('_Z8InfoRespv') is None and srctext.base_name('_Z8InfoRespv') == 'InfoResp' and srctext.base_name('_ZL4procPv.part.3') == 'proc' and srctext.base_name('main') == 'main'
    L = ['int Parser::parse_block();', 'void g() { p->parse_block(); }', 'int Parser::parse_block() {', '\treturn 1;', '}', 'int parse_block() { return 2; }']
    assert core.find_func(L, 'Parser::parse_block') == (2, 4) and core.find_func(L, 'parse_block') == (5, 5)
    assert core.find_func(['int main(int argc, char** argv)', '{', '}'], 'main') == (0, 2)

def i10_brackets_in_comments():
    """The extent of a function is found with the brackets of the code only: a brace, a bracket or a semicolon inside a `/* */`
    comment - on the line of the closing brace, on the header line, over several lines -, `//` inside such a comment and a `"`
    inside a character constant are no code. (A note such as `/* row of the closing } */` in front of the last brace used to end
    the function one line early: every carried text of that function then read as `unbalanced:braces`.)"""
    ct = srctext.code_text
    assert ct('int f(int a) { /* the closing } */') == ('int f(int a) {  ', False) and ct('/* see http://x.y */ }') == ('  }', False)
    assert ct("if (c == '\"') { x = '\"'; }") == ("if (c == ' ') { x = ' '; }", False) and ct('s = "/* no comment {"; }')[0].count('{') == 0
    assert ct('a = 1; // it\'s a "{" is not') == ('a = 1; ', False) and ct('x = 1; /* open {') == ('x = 1;  ', True)
    assert ct('still inside } */ y = "}"; /* again {', True) == (' y = " ";  ', True) and ct('no end here }', True) == ('', True) and ct('/*/ } */ {') == ('  {', False)
    L = ['int g(int a);',
         'int f(int a) /* why { and ; here */',
         '{',
         '@12',
         "\tif (a == '\"') { a = '{'; }",
         '\t/* a brace } in',
         '\t   a comment } over // lines */',
         '\treturn a; /* the closing } follows */',
         '/* row of the closing brace (`}` line) */',
         '}',
         '',
         'struct pair { int a, b; }; int h(int x) { /* the opening { on the line of the name */',
         '\treturn x;',
         '} /* the row of the } - the blank line goes behind it */',
         '',
         'int k(void) { return 1; }']
    assert core.find_func(L, 'f') == (1, 9) and core.find_func(L, 'h') == (11, 13) and core.find_func(L, 'k') == (15, 15) and core.find_func(L, 'g') is None, [core.find_func(L, n) for n in 'fhkg']
    assert core.find_func(['const char *n = "name(";', 'name("x");'], 'name') is None                                # a name in a string, then a call: no definition (and no exception)
    assert not srctext.closes_early(L[1:10]) and srctext.closes_early(L[1:9])
    assert srctext._nocomment(['a(); /* b( */ c();', '@7', '/* x', '} y */ }'])[0].count('(') == 2 and srctext._nocomment(['/* x', '} y */ }'])[1].strip() == '}'
    # crossport: a carried line whose comment holds a brace does not make its hunk one that 'only balances with its neighbours'
    Tt = ['int f(int a)', '{', '\tg(a);', '\treturn 0;', '}']
    A = ['int f(int a)', '{', '\tg(a + 1); /* until the } below */', '\treturn 0;', '\t/* row of the closing } */', '}']
    cands, H = crossport.candidates(Tt, Tt, A, 8, crossport.linenos(Tt), crossport.linenos(A), lambda N: 'unbalanced:braces' if srctext.closes_early(N) else None)
    assert cands and not any(x['na'] for x in cands) and all(x['N'][-1] == '}' for x in cands), [(x['tag'], x['na'], x['N'][-2:]) for x in cands]
    # a header line that also holds a type closes a brace in front of the body: the count says nothing about such a text - no verdict
    si = crossport.info('v1', V1); ti = crossport.info('v2', V2); Th = L[11:14]
    assert srctext.closes_early(Th) and crossport.precheck(Th, Th[:1] + ['\tx++;'] + Th[1:], Th, ti, si) is None
    assert crossport.precheck(Tt, Tt[:3] + ['\tif (a) {'] + Tt[3:], Tt, ti, si) == 'unbalanced:braces' and crossport.precheck(Tt, Tt[:2] + ['\tg((a);'] + Tt[3:], Tt, ti, si) == 'unbalanced:braces'

def i4_plugin_interface():
    """Shared plug-in interface: every registered toolchain has compile / command / describe / caps, and a real compile works with the local plug-in. For docker and wine only the command assembly is checked."""
    for n, tc in toolchain.REG.items():
        assert isinstance(tc, toolchain.Toolchain) and callable(tc.compile) and callable(tc.command) and set(tc.caps) >= {'expect_prob', 'dumps'} and tc.describe()['kind'] in ('docker', 'wine', 'local'), n
    for t in core.TARGETS: assert core.tc_name(t) in toolchain.REG, t
    try: toolchain.get('no-such-kind'); raise AssertionError('an unregistered toolchain was accepted')
    except KeyError: pass
    T = dict(cus={'a': 'd/a.c', 'b': 'd/b.cpp'}, inc='-Iinc', mount='/m', datecu=['a'], date=('Jan  1 2020', '00:00:00'))
    d = toolchain.from_config('t-docker', dict(kind='docker', image='img', cc='xcc -std=c11', cxx='x++', c_flags='-O2', cxx_flags='-O3'))
    assert d.command(T, 'a', 'X') == "xcc -std=c11 -Iinc -O2 -Wno-builtin-macro-redefined '-D__DATE__=\"Jan  1 2020\"' '-D__TIME__=\"00:00:00\"' X -c /m/d/a.c -o /m/out/a.o"
    assert d.command(T, 'b') == 'x++ -Iinc -O3  -c /m/d/b.cpp -o /m/out/b.o' and d.argv(T, '/W', 'CMD')[-6:] == ['-w', '/m', 'img', 'sh', '-c', 'CMD'] and d.caps['expect_prob']
    w = toolchain.from_config('t-wine', dict(kind='wine', image='wimg', exe='c:\\tc\\bin\\arm-{tool}.exe', volumes=['/a:/b'], env={'K': 'v'}, caps={'dumps': {'profile': '-fdump-x'}}))
    T2 = dict(cus={'a': 'a.cpp'}, flags='-O2 -w')
    assert w.command(T2, 'a', '-fz') == 'g++ -O2 -w -fz -c a.cpp -o out/a.o' and not w.caps['expect_prob'] and w.caps['dumps']['profile'] == '-fdump-x' and w.caps['dumps']['ira'] == '-fdump-rtl-ira'
    av = w.argv(T2, '/W', w.command(T2, 'a'))
    assert av[:3] == ['docker', 'run', '--rm'] and ['-e', 'K=v'] == av[5:7] and '/W:/work' in av and av[av.index('wimg') + 1:] == ['wine', 'c:\\tc\\bin\\arm-g++.exe', '-O2', '-w', '-c', 'a.cpp', '-o', 'out/a.o'], av
    try: toolchain.from_config('x', dict(kind='nope', cc='c', cxx='c')); raise AssertionError('an unknown kind was accepted')
    except KeyError: pass
    cc = shutil.which('cc') or shutil.which('gcc')
    if cc:
        d_ = _tmp('tc_')
        try:
            open(d_ + '/a.c', 'w').write('int f(int x) { return x + 1; }\n')
            tc = toolchain.LocalGcc('local-test', cc, cc, c_flags='-O1')
            o, e = tc.compile(dict(cus={'a': 'a.c'}, inc=''), d_, 'a'); assert o and os.path.getsize(o) > 0 and e is None, e
            o, e = tc.compile(dict(cus={'a': 'nope.c'}, inc=''), d_, 'a'); assert o is None and e
        finally: shutil.rmtree(d_, ignore_errors=True)

def i6_linepad():
    """Line pinning: the text after '@N' lands on line N. pad only fills, trim removes blank lines before, fit removes all blank lines and then joins lines, fit-tail starts with the blank lines at the end; linemap says where each line went."""
    assert linepad.pad('a\n@4\nb\n') == 'a\n\n\nb\n'
    try: linepad.pad('a\nb\nc\n@2\nd\n'); raise AssertionError('a passed line was accepted')
    except linepad.LinepadError: pass
    assert linepad.trim('a\n\n\n@2\nb\n') == 'a\nb\n'
    assert linepad.fit('a\n\nb\n\nc\n@4\nd\n') == 'a\nb\nc\nd\n' and linepad.fit_tail('a\n\nb\n\nc\n@5\nd\n') == 'a\n\nb\nc\nd\n'
    assert linepad.fit('x = 1;\ny = 2;\n#if A\nz;\n@4\nd\n') == 'x = 1; y = 2;\n#if A\nz;\nd\n'            # preprocessor lines are not joined
    assert linepad.linemap('fit-tail', 'a\n\nb\n\nc\n@5\nd\n') == [1, 2, 3, None, 4, None, 5, 6] and linepad.linemap('fit', 'x = 1;\ny = 2;\n#if A\nz;\n@4\nd\n') == [1, 1, 2, 3, None, 4, 5]   # where each line of the .src went: a deleted blank line nowhere, joined lines to one line
    assert linepad.linemap('pad', 'a\n@4\nb\n') == [1, None, 4, 5] and linepad.approx(['a', '@4', 'b', '@x', 'c']) == [1, None, 4, None, 5]
    d_ = _tmp('lp_')
    try:
        open(d_ + '/a.src', 'w').write('a\n@3\nb\n')
        assert linepad.generate('pad', d_ + '/a.src', d_ + '/a.c') is None and open(d_ + '/a.c').read() == 'a\n\nb\n'
        assert linepad.generate('nope', d_ + '/a.src', d_ + '/a.c') and linepad.generate('pad', d_ + '/a.c', d_ + '/b.c') is None
        open(d_ + '/b.src', 'w').write('a\nb\nc\n@2\nd\n'); assert linepad.generate('pad', d_ + '/b.src', d_ + '/b.c')
    finally: shutil.rmtree(d_, ignore_errors=True)

def i7_config():
    """Configuration loader: template inheritance, ${variables}, dest / linepad rules, defaults, errors for missing keys."""
    d_ = _tmp('cfg_')
    try:
        open(d_ + '/recoder.toml', 'w').write('''
[project]
sources = "rs"
originals = "ob"
scratch = "wk"
[vars]
INC = "${project}/inc"
[toolchain.loc]
kind = "local"
cc = "cc"
cxx = "c++"
[template.base]
toolchain = "loc"
orig = "${name}.bin"
dest_default = "lib"
dest_rules = [{ dir = "app", match = ["*_main.c", "*.item"] }]
linepad = "pad"
linepad_rules = [{ match = ["big.c"], method = "fit" }]
features = { lines = false }
[target.one]
template = "base"
inc = "-I${INC}"
date = ["Jan  1 2020", "00:00:00"]
cus = { big = "lib/big.c", one_main = "app/one_main.c" }
features = { numgap = "order" }
[unit.one]
prod = [["one.bin", "_build/one.bin"]]
[families]
f = ["one"]
''')
        c = config.Config(d_ + '/recoder.toml', env={})
        T = c.targets['one']
        assert c.sources == d_ + '/rs' and c.db == d_ + '/.recoder/recoder.db' and c.search_dir == d_ + '/wk/search' and T['orig'] == d_ + '/ob/one.bin' and T['product'] == 'one.bin'
        assert T['inc'] == '-I%s/inc' % d_ and T['date'] == ('Jan  1 2020', '00:00:00') and T['tc'] == 'loc' and T['features'] == dict(lines=False, numgap='order')
        assert T['dest']('one_main.c') == 'app' and T['dest']('x.item') == 'app' and T['dest']('big.c') == 'lib' and T['linepad']('big.c') == 'fit' and T['linepad']('x.c') == 'pad'
        assert c.units[0]['name'] == 'one' and c.units[0]['prod'] == [('one.bin', '_build/one.bin')] and not c.units[0]['done'] and c.families == {'f': ['one']}
        assert c.diag_markers == config.DEFAULT_DIAG and c.rules == config.DEFAULT_RULES and c.review_tag == 'recoder'
        assert config.Config(d_ + '/recoder.toml', env={'RECODER_DB': '/x/y.db'}).db == '/x/y.db'
        open(d_ + '/bad.toml', 'w').write('[target.t]\ntoolchain = "loc"\ncus = { a = "a.c" }\n')
        try: config.Config(d_ + '/bad.toml', env={}); raise AssertionError('a target without orig was accepted')
        except SystemExit: pass
    finally: shutil.rmtree(d_, ignore_errors=True)

def i8_scrub():
    """Forbidden-word check: words (identifier boundaries, case sensitive), phrases, case-insensitive substrings, file names, binaries through their printable strings (compressed containers by name only), the allow list with reasons. List building runs when a compiler is available."""
    d_ = _tmp('scrub_')
    try:
        os.makedirs(d_ + '/tree/sub')
        scrub.write_list([('w', 'secret_fn', 'sym'), ('p', 'Vendor Panel Init v2', 'str'), ('i', 'AcmeCorp', 'manual')], d_ + '/words.txt')
        open(d_ + '/tree/a.py', 'w').write('x = secret_fn(1)\ny = my_secret_fn2()\n# Vendor Panel Init v2 done\n')
        open(d_ + '/tree/sub/b.md', 'w').write('made at acmecorp labs; Secret_Fn is not a hit\n')
        open(d_ + '/tree/sub/acmecorp.bin', 'wb').write(b'\0\1\2secret_fn\0\3V\0e\0n\0d\0o\0r\0 \0P\0a\0n\0e\0l\0 \0I\0n\0i\0t\0 \0v\x002\0\0\0xx')
        import gzip
        with gzip.open(d_ + '/tree/packed.gz', 'wb') as f: f.write(b'secret_fn inside a compressed file')
        open(d_ + '/tree/clean.txt', 'w').write('nothing here\n')
        r = scrub.check([d_ + '/tree'], d_ + '/words.txt')
        by = {x['file']: dict(x['words']) for x in r['by_file']}
        assert by['a.py'] == {'secret_fn': 1, 'Vendor Panel Init v2': 1} and by['sub/b.md'] == {'acmecorp': 1} and 'clean.txt' not in by, by
        assert by['sub/acmecorp.bin'] == {'(file name) acmecorp': 1, 'secret_fn': 1, 'Vendor Panel Init v2': 1}, by          # ASCII and UTF-16 strings inside a binary
        assert r['binaries'] == ['sub/acmecorp.bin'] and r['skipped'] == ['packed.gz'] and 'packed.gz' not in by and r['hits'] == 6 and r['files'] == 3, r
        t = scrub.fmt(r); assert '3 files with forbidden words' in t and '1 binaries checked through their printable strings' in t and 'NOT looked into' in t and 'packed.gz' in t, t
        cc = shutil.which('cc') or shutil.which('gcc')
        if cc:
            import subprocess
            open(d_ + '/v.c', 'w').write('const char *vnd_banner = "Vendor Panel Init v2 for model QX"; int vnd_panel_init(int open) { return open + 1; }\n')
            if subprocess.run([cc, '-g', '-c', d_ + '/v.c', '-o', d_ + '/v.o'], capture_output=True).returncode == 0:
                rows, cnt = scrub.build_list([d_ + '/v.o'])
                ws = {(k, w) for k, w, s in rows}
                assert ('w', 'vnd_panel_init') in ws and ('w', 'vnd_banner') in ws and ('w', 'open') not in ws and ('p', 'Vendor Panel Init v2 for model QX') in ws, sorted(ws)[:20]
    finally: shutil.rmtree(d_, ignore_errors=True)

def i9_scrub_allow():
    """Allow list: public names (packaged list with reasons, project words) are reported as allowed and not counted; everything else still counts."""
    d_ = _tmp('allow_')
    try:
        os.makedirs(d_ + '/tree')
        scrub.write_list([('w', 'crtstuff', 'sym'), ('w', '__stack_chk_fail', 'sym'), ('w', 'ubuntu2', 'str'), ('w', 'secret_fn', 'sym'), ('i', 'VendorTool', 'manual')], d_ + '/words.txt')
        open(d_ + '/tree/a.md', 'w').write('crtstuff and __stack_chk_fail, package 4.9.3-13ubuntu2; secret_fn; made with vendortool\n')
        r = scrub.check([d_ + '/tree'], d_ + '/words.txt')
        assert dict(r['by_file'][0]['words']) == {'secret_fn': 1, 'vendortool': 1} and r['hits'] == 2, r['by_file']
        al = {w: why for w, n, why in r['allowed']}
        assert set(al) == {'crtstuff', '__stack_chk_fail', 'ubuntu2'} and all(al.values()), al
        assert 'allowed, not counted: 3 hits of 3 words' in scrub.fmt(r)
        r = scrub.check([d_ + '/tree'], d_ + '/words.txt', allow=['VendorTool'])
        assert r['hits'] == 1 and any(w == 'vendortool' for w, n, why in r['allowed']), r
        r = scrub.check([d_ + '/tree'], d_ + '/words.txt', packaged_allow=False)
        assert r['hits'] == 5 and not r['allowed'], r
        a = scrub.default_allow()
        assert a.reason('__memcpy_chk') and a.reason('ubuntu13') and a.reason('secret_fn') is None
    finally: shutil.rmtree(d_, ignore_errors=True)

def e1_env_parsers():
    """env: .comment strings, DW_AT_producer, path kinds and CU roles are parsed without touching a file."""
    from .. import env
    c = env.parse_comment('GCC: (Ubuntu/Linaro 5.4.0-6ubuntu1~16.04.9) 5.4.0 20160609')
    assert (c['version'], c['date'], c['kind'], c['distro'], c['pkgver'], c['release'], c['codename'], c['release_conf']) == \
           ('5.4.0', '20160609', 'distro', 'Ubuntu', '5.4.0-6ubuntu1~16.04.9', '16.04', 'xenial', env.CERTAIN), c
    c = env.parse_comment('GCC: (Ubuntu/Linaro 4.9.3-13ubuntu2) 4.9.3'); assert c['release'] == '16.04' and c['release_conf'] == env.INFERRED, c
    c = env.parse_comment('GCC: (Ubuntu 99.9.9-1ubuntu1) 99.9.9'); assert c['kind'] == 'distro' and c['release'] is None, c
    c = env.parse_comment('GCC: (Raspbian 6.3.0-18+rpi1+deb9u1) 6.3.0 20170516'); assert c['distro'] == 'Raspbian' and c['codename'] == 'stretch', c
    assert env.parse_comment('GCC: (Linaro GCC 4.6-2012.02) 4.6.3')['kind'] == 'vendor' and env.parse_comment('GCC: (GNU) 4.8.1')['kind'] == 'upstream'
    assert env.parse_comment('clang version 3.8.0')['compiler'] == 'clang'
    w, v, d, o = env.split_producer('GNU C11 5.4.0 20160609 -march=armv7-a -mthumb -g1 -O3 -std=c11 -fexceptions')
    assert (w, v, d) == ('GNU C11', '5.4.0', '20160609') and o == ['-march=armv7-a', '-mthumb', '-g1', '-O3', '-std=c11', '-fexceptions'], (w, v, d, o)
    assert env.split_producer('GNU C++ 4.6.3') == ('GNU C++', '4.6.3', None, []) and env.split_producer(None) == (None, None, None, [])
    assert [env.path_kind(x) for x in ('/build/app/a.c', 'lib/a.c', 'D:\\work\\app', None)] == ['absolute', 'relative', 'windows-drive', None]
    assert env.cu_role('pthread_create.c', '/build/glibc-AbCd12/glibc-2.23/nptl', 'GNU C11 5.3.1')[0] == 'runtime'
    assert env.cu_role('/work/third/expat-2.2.5/lib/xmlparse.c', None, 'GNU C89 5.4.0') == ('third-party', ('expat', '2.2.5'))
    assert env.cu_role('/build/app/lib/util.c', None, 'GNU C 4.9.3')[0] == 'project' and env.cu_role('../sysdeps/unix/syscall-template.S', '/x', 'GNU AS 2.26')[0] == 'runtime'

def e2_env_dockerfile():
    """env dockerfile: pins what is known, adds the banner check, and says so when the compiler is not an archive package."""
    from .. import env
    I = lambda k, v, c=env.CERTAIN: dict(key=k, value=v, confidence=c, evidence='test')
    res = dict(file='app.elf', size=1, cus=[], items=[
        I('compiler.user', dict(raw='GCC: (Ubuntu/Linaro 4.9.3-13ubuntu2) 4.9.3', version='4.9.3', date=None, vendor='Ubuntu/Linaro 4.9.3-13ubuntu2', kind='distro', package_revision='4.9.3-13ubuntu2')),
        I('distro', dict(name='Ubuntu', release='16.04', codename='xenial', package_revision='4.9.3-13ubuntu2'), env.INFERRED),
        I('toolchain.triple', 'arm-linux-gnueabi'), I('toolchain.gcc_series', '4.9'), I('arm.float_abi', 'soft (armel)'), I('link.driver', 'g++', env.INFERRED),
        I('path.source_root', '/build/app')])
    text, notes = env.dockerfile(res)
    assert 'FROM ubuntu:16.04' in text and 'gcc-4.9-arm-linux-gnueabi=4.9.3-13ubuntu2cross1 g++-4.9-arm-linux-gnueabi=4.9.3-13ubuntu2cross1' in text, text
    assert "arm-linux-gnueabi-gcc-4.9 --version | head -1 | grep -F '(Ubuntu/Linaro 4.9.3-13ubuntu2) 4.9.3'" in text and 'libc6-dev-armel-cross' in text and 'mkdir -p /build/app' in text
    res['items'][0]['value'].update(raw='GCC: (Ubuntu/Linaro 4.8.4-2ubuntu1~14.04) 4.8.4', version='4.8.4', vendor='Ubuntu/Linaro 4.8.4-2ubuntu1~14.04', package_revision='4.8.4-2ubuntu1~14.04')
    res['items'][1]['value'].update(release='14.04', codename='trusty', package_revision='4.8.4-2ubuntu1~14.04'); res['items'][3]['value'] = '4.8'
    text, notes = env.dockerfile(res)
    assert 'FROM ubuntu:14.04' in text and 'CHECK' in text and '=4.8.4' not in text.split('RUN apt-get')[1].split('\n')[1] and any('exact cross package version unknown' in n for n in notes), (text, notes)
    res['items'][0]['value'].update(raw='GCC: (Linaro GCC 4.6-2012.02) 4.6.3', version='4.6.3', vendor='Linaro GCC 4.6-2012.02', kind='vendor', package_revision=None)
    res['items'][1] = I('distro', None, env.UNKNOWN); res['items'].append(I('host.os', 'Windows'))
    text, notes = env.dockerfile(res)
    assert 'NOT AVAILABLE FROM THE UBUNTU ARCHIVE' in text and 'wine' in text and 'apt-get install' in text and len(notes) == 2, (text, notes)

def e3_env_detect_host_object():
    """env detect on an object built with the host compiler: no crash off ARM, compiler string and recorded options come back with confidences."""
    from .. import env
    cc = shutil.which('cc') or shutil.which('gcc')
    if not cc: return
    import subprocess
    d_ = _tmp('env_')
    try:
        open(d_ + '/unit.c', 'w').write('static int twice(int v) { return v * 2; }\nint entry(int v) { return twice(v) + 1; }\n')
        if subprocess.run([cc, '-g', '-O1', '-c', 'unit.c', '-o', 'unit.o'], cwd=d_, capture_output=True).returncode: return
        r = env.detect(d_ + '/unit.o'); it = {x['key']: x for x in r['items']}
        assert all(x['confidence'] in (env.CERTAIN, env.INFERRED, env.UNKNOWN) and x['evidence'] for x in r['items'])
        assert 'relocatable' in it['elf.kind']['value'] and it['file.tail']['value'] == dict(size=0)
        if it['comment.strings']['value']: assert it['compiler.user']['confidence'] == env.CERTAIN
        if it.get('flags.c') and it['flags.c']['value']: assert '-O1' in it['flags.c']['value'] and it['opt.c']['value'] == '-O1' and it['path.name_kind']['value'] == 'relative', it['flags.c']
        assert r['cus'] and r['cus'][0]['name'] == 'unit.c' and r['cus'][0]['role'] == 'project', r['cus']
        open(d_ + '/unit.o', 'ab').write(b' trailer-1.2\n')
        assert env.item(env.detect(d_ + '/unit.o', deep=False), 'file.tail')['size'] == 13
        json.dumps(r, default=str); assert 'elf.kind' in env.fmt(r)
        rows = env.compare_object(r, d_ + '/unit.o', d_ + '/unit.o', 'unit.c')
        assert rows and all(x['verdict'] in ('same', 'n/a', 'compatible') for x in rows), rows
    finally: shutil.rmtree(d_, ignore_errors=True)

# ---------------------------------------------------------------- evidence and contracts
def r1_report():
    """Every command gets evidence and limitations (structured + JSON serialisable)."""
    ps = cli.build_parser(); n = 0; t0 = next(iter(core.TARGETS), None)
    for name, hlp, usage, opts in contracts.commands(ps):
        assert any(o[0] == '--json' for o in opts) and any(o[0] == '--no-evidence' for o in opts), name
        rep = report.Report(name, [name], target=t0 if name in ('probe', 'scan', 'run', 'apply', 'fn') else None)
        report.attach(rep, None, dict(unver=3, targets=[t0] if t0 else [], natural={}))
        d = json.loads(json.dumps(rep.doc(), ensure_ascii=False, default=report._js))
        assert set(d) >= {'schema', 'command', 'argv', 'ok', 'exit', 'result', 'evidence', 'limitations', 'versions'}, name
        assert all(e['kind'] in report.EV_KINDS and e['what'] for e in d['evidence']) and all(e['kind'] in report.LIM_KINDS and e['what'] for e in d['limitations']), name
        if name not in ('pat', 'log', 'note', 'init'): assert d['evidence'], '%s: no evidence' % name; n += 1
        if name in ('cmp', 'scan', 'status', 'lint', 'apply', 'apply-patch', 'probe', 'crossport', 'audit', 'prov', 'verify', 'run', 'export', 'import', 'scrub-check'): assert d['limitations'], '%s: no limitations' % name
    rep = report.Report('cmp', []); report.attach(rep, None, dict(unver=2)); assert any(l['kind'] == 'masked' and l.get('count') == 2 for l in rep.limitations)
    assert n >= 18, n

def r5_contracts():
    """Command list and I/O contracts: every command is in the contract table and the generated reference in the repository (docs/commands.md) equals the generator output."""
    ps = cli.build_parser()
    assert contracts.missing(ps) == [], contracts.missing(ps)
    doc = cli.contracts_doc()
    if os.path.isfile(doc): assert contracts.in_sync(ps, doc), 'the command reference is stale - recoder contracts --write'
    md = contracts.markdown(ps); assert md.count('\n| `') == len(contracts.commands(ps)) and '`probe`' in md and '`scrub-check`' in md
    for c in contracts.CONTRACTS: assert hasattr(cli, 'p_' + c.replace('-', '_')), c

def l2_value_source_rules():
    """lint value sources, the parts that need no binary: the argument words of a call by its format string (64-bit and double values take
    two words that begin at an even word, `*` one more, scanf one pointer per stored conversion) and by a mangled C++ name (this
    pointer, 64-bit integers, doubles by float ABI, a class result of a template instance); comparing two sets of sources - an
    unknown on one side hides what the other has more, computed against base + offset is no finding, neither are the steps of a
    count next to computed on both sides, nor a member against a load through a pointer that was not followed; which registers
    carry the returned value; the texts of the items."""
    from .. import lint
    W = lint._fmtwords
    assert W(b'plain', 1) == 1 and W(b'%d %s', 1) == 3 and W(b'a %lld', 1) == 4 and W(b'a %lld', 2) == 4 and W(b'%f', 2) == 4 and W(b'%f', 3) == 6 and W(b'%d %g %c', 1) == 5
    assert W(b'100%% %*d %.*s', 1) == 5 and W(b'%-08.3lx|%hhu|%zu|%p', 3) == 7 and W(b'%m %%', 2) == 2 and W(b'%d %*d %s %[a-z]', 2, True) == 5
    M = lint._mangled_words
    assert M('_Z3fooi') == 1 and M('_Z3foov') == 0 and M('_ZN3Box4pushEPKci') == 3 and M('_ZNK3Box4sizeEv') == 1 and M('_ZN3BoxC1ERKS_') == 2 and M('_ZN3BoxD1Ev') == 1
    assert M('_Z3fooxd') == 4 and M('_Z3fooxd', True) == 2 and M('_Z3fooixi') == 5 and M('_Z3foofd', True) == 0 and M('_Z3foofd') == 4 and M('_Z3logPKcz') == 1
    assert M('_ZNSs6assignERKSs') == 2 and M('_ZNKSs7compareEPKc') == 2 and M('_ZNSs4_Rep9_S_createEjjRKSaIcE') == 3 and M('_ZSt18_Rb_tree_incrementPSt18_Rb_tree_node_base') == 1
    assert M('_ZN9__gnu_cxx18__exchange_and_addEPVii') == 2 and M('_ZStplIcSt11char_traitsIcESaIcEESbIT_T0_T1_ERKS6_PKS3_') == 3 and M('_ZL4procPv') == 1 and M('_ZdlPv') == 1
    assert M('printf') is None and M('_ZN3Box4pushEi.isra') is None and M('_Z') is None and M('_ZN3Box4pushEPM1Xi') is None and lint.cbase('_ZN3Box4pushEi.isra') == '_ZN3Box4pushEi'
    D = lint._srcdiff; c = lambda v: ('c', v); op = ('op',); stk = ('ld', ('stk',)); call = ('call', 'find', 0); mem = lambda n: ('ld', ('+', n)); arg = lambda r, n=0: ('off', ('in', r), n) if n else ('in', r)
    assert D({c(0)}, {op}) == ([c(0)], [op]) and D({c(0), call}, {c(0), mem(8)}) == ([call], [mem(8)]) and D({call}, {call}) == ([], [])
    assert D({c(0), stk}, {call}) == ([c(0)], []) and D({c(0)}, {call, ('unk',)}) == ([], [call]) and D({c(0), ('junk',)}, {mem(4)}) == ([c(0)], [])       # an unknown hides what the other side has more
    assert D({arg(2, 24040), op}, {arg(2, 22472), op}) == ([], []) and D({arg(2, 8)}, {op}) == ([], []) and D({('&',)}, {op}) == ([], []) and D({arg(2, 8)}, {arg(2, 12)}) == ([arg(2, 8)], [arg(2, 12)])
    assert D({c(0), c(4), op}, {c(5), op}) == ([], []) and D({c(0), c(4)}, {op}) == ([c(0), c(4)], [op]) and D({c(1), call, op}, {c(2), op}) == ([call], [])     # steps of a count next to computed
    assert D({('ld', ('?',))}, {mem(0), mem(4)}) == ([], []) and D({mem(0)}, {mem(4)}) == ([mem(0)], [mem(4)]) and D({('ld', ('g', 'tab', 8))}, {('ld', ('g', 'tab', 12))})[0] == [('ld', ('g', 'tab', 8))]
    assert D({('ld', ('gw', 'tab', 8))}, {('ld', ('g', 'buf', 0))}) == ([], []) and D({('amb', 0x12345, ('s', b'text'))}, {('s', b'text')}) == ([], [])    # position-independent code: a global, not which one
    K = lambda **kw: dict(rk={k: set(v) for k, v in kw.items()})
    assert lint._retregs(K(r0=['set'], r1=[('call', 'f')]), K(r0=['temp'])) == ['r0'] and lint._retregs(K(r0=['set'], r1=['set']), K()) == ['r0', 'r1'] and lint._retregs(K(r0=['temp', ('call', 'f')]), K(r0=['entry'])) == []
    assert lint._retregs(K(r0=['set'], d0=[('call', 'f')]), K(r0=['temp'], d0=['set'])) == ['d0'] and lint._retregs(K(r1=['set']), K()) == []
    assert lint._alufold('rsb', 0, 1) == 1 and lint._alufold('mvn', 0, 0) == 0xffffffff and lint._alufold(lint._ID['EOR'], 0, 1) == 1 and lint._alufold(lint._ID['LSL'], 3, 4) == 48 and lint._alufold(lint._ID['ASR'], 0x80000000, 31) == 0xffffffff
    T = lint._fmt_item; sg = ((0, ('c', 1)), (2, ('s', b'start(%d)')))
    assert T('asrc', ('put', sg, 3, c(0))) == "put(arg0=1,arg2='start(%d)') arg3=0" and T('asrc', ('put', None, 1, mem(-12))) == 'put arg1=[-0xc]' and T('asrc', ('put', None, 0, arg(1, 8))) == 'put arg0=argument r1+8'
    assert T('rsrc', ('r0', call)) == 'r0=find()' and T('rsrc', ('d0', ('flt', ('d', bytes(8))))) == 'd0=0.0' and T('rsrc', ('r1', ('call', 'f', 1))) == 'r1=f() high word' and T('rsrc', ('r0', ('ld', ('g', 'tab', 4)))) == 'r0=[tab+4]'
    assert T('rundef', ('d0', ('call', 'log', 'd'))) == 'd0 after log()' and T('rundef', ('r0', op)) == 'r0 left over (computed)' and T('rsrc', ('r0', ('junk',))) == 'r0=not set' and T('rsrc', ('r0', ('&',))) == 'r0=&local'
    assert lint.GRADE['asrc'] == lint.GRADE['rsrc'] == lint.GRADE['rundef'] == 'B' and lint.GRADE['fint'] == 'C' and lint.VERSION >= 7 and {'asrc', 'rsrc', 'rundef', 'fint'} <= set(lint.CATS) == set(lint.CATNAME) == set(lint.GRADE)
    assert lint.VARFMT['printf'] == 0 and lint.VARFMT['__snprintf_chk'] == 4 and 'printf' not in lint.ARGWORDS and 'free' in lint.VOIDFN and 'strtod' in lint.FPRET and lint.ARGWORDS2['__stack_chk_fail'] == 0

def l3_bit_tests_locals_and_computed():
    """lint v10, the parts that need no binary: a flag-setting shift by a constant reads as the test of the bits it moves into the flags
    (lsls + mi / pl: one bit, + eq / ne: the low bits, + cs / cc: the last bit moved out; lsrs / asrs + eq / ne: a bound, + cs / cc:
    one bit), a mask of the top bits as the unsigned compare it is, the sign bit as `< 0`, and a value made by masking that is
    compared with 0 as the bit test; a computed source and `argument + n` / `&local` may be the same address only when the
    computation starts from that argument / from a local (or it is not known what from); two sides that pass the address of a
    local pass the same local when its other roles agree - a role that pairs two locals each of which has more roles in common
    with another one is a finding, named by such a role."""
    from .. import lint
    R = lint.guard_rel
    assert R('lsl', 22, False, 'MI') == R('tst', 512, False, 'NE') == ('&!=0', 512) and R('lsl', 22, False, 'PL') == R('tst', 512, False, 'EQ') == ('&==0', 512)
    assert R('lsl', 31, False, 'MI') == ('&!=0', 1) and R('lsl', 20, False, 'NE') == R('tst', 0xfff, False, 'NE') == ('&!=0', 4095) and R('lsl', 24, False, 'EQ') == ('&==0', 255)
    assert R('lsl', 23, False, 'HS') == ('&!=0', 512) and R('lsl', 23, False, 'LO') == ('&==0', 512) and R('lsr', 10, False, 'HS') == ('&!=0', 512) and R('asr', 1, False, 'LO') == ('&==0', 1)
    assert R('lsr', 5, False, 'NE') == R('asr', 5, False, 'NE') == R('cmp', 31, False, 'HI') == R('cmp', 32, False, 'HS') == R('tst', 0xffffffe0, False, 'NE') == ('u>=', 32)
    assert R('lsr', 24, False, 'EQ') == R('tst', 0xff000000, False, 'EQ') == R('cmp', 0x1000000, False, 'LO') == ('u<', 0x1000000)
    assert R('lsl', 1, False, 'HS') == R('tst', 0x80000000, False, 'NE') == R('cmp', 0, False, 'LT') == R('cmp', 0x80000000, False, 'HS') == R('lsr', 31, False, 'NE') == R('asr', 7, False, 'MI') == ('<', 0)
    assert R('lsl', 1, False, 'LO') == R('cmp', 0, False, 'GE') == R('cmp', 0x7fffffff, False, 'LS') == R('asr', 7, False, 'PL') == ('>=', 0)
    assert R('lsl', 22, False, 'HI') == ('lsls hi', None) and R('lsr', 3, False, 'MI') == ('lsrs mi', None) and R('lsl', 0, False, 'MI') is None and R('lsl', 22, False, None) is None
    assert R('tst', 0xffffffff, False, 'NE') == ('&!=0', 0xffffffff) and R('tst', 0x600, False, 'NE') == ('&!=0', 0x600) and R('tst', None, False, 'EQ') == ('&==0', None)
    assert R('tst0', 512, False, 'NE') == ('&!=0', 512) and R('tst0', 0xfff, False, 'EQ') == ('&==0', 4095) and R('tst0', 0xffffffe0, False, 'NE') == ('u>=', 32) and R('tst0', 512, False, 'GT') == R('cmp', 0, False, 'GT') == ('>=', 1)
    assert lint._bits(1 << 9, True) == ('&!=0', 512) and lint._bits(0xfffffe00, False) == ('u<', 512) and lint._negrel('&!=0') == '&==0' and lint.VERSION >= 10
    # computed against argument + n / &local
    D = lint._srcdiff; op = ('op',); arg = lambda r, n=0: ('off', ('in', r), n) if n else ('in', r); L = lambda *a: ('op', frozenset(a)); x = ('x',); loc = ('&', -64, 3)
    assert lint._leaves(('c', 5)) == frozenset() and lint._leaves(arg(0, 8)) == {('in', 0)} and lint._leaves(loc) == {('&',)} and lint._leaves(('call', 'f', 0)) == lint._leaves(('ld', ('+', 8))) == {x}
    assert lint._leaves(('ld', ('stk',))) is None and lint._leaves(op) is None and lint._leaves(L(x, ('in', 1))) == {x, ('in', 1)} and lint._plain(L(x)) == op and lint._plain(arg(1, 4)) == arg(1, 4)
    assert D({arg(0, 64), L(x)}, {arg(0, 64)}) == ([op], []) and D({arg(0, 64)}, {arg(0, 64), L(x, ('in', 1))}) == ([], [op])        # computed from a loaded pointer: not the argument + 64 of the other side
    assert D({arg(0, 64), L(('in', 0), ('in', 1))}, {arg(0, 64)}) == ([], []) and D({arg(0, 64), op}, {arg(0, 64)}) == ([], [])       # from that argument, or not known what from: may be the same address
    assert D({arg(0, 8)}, {L(x)}) == ([arg(0, 8)], [op]) and D({arg(0, 8)}, {L(('in', 0))}) == ([], []) and D({arg(0, 8)}, {L(('in', 1))}) == ([arg(0, 8)], [op])
    loc = ('&',)
    assert D({loc}, {L(x)}) == ([('&',)], [op]) and D({loc}, {L(('&',), x)}) == ([], []) and D({loc}, {op}) == ([], []) and D({loc}, {('&',)}) == ([], [])
    assert D({L(x), ('c', 4)}, {L(('in', 2)), ('c', 5)}) == ([], []) and D({L(x)}, {L(('in', 2))}) == ([], [])                        # computed on both sides: not compared by what from
    # which local
    S = lambda t: ((1, ('s', t)),); A = lambda nm, t, p, d: (nm, S(t), p, d)
    def side(s_, keys=()):                                  # facts of one side: every word is the address of a local (asrc), which one in aloc
        return dict(asrc={(nm, sg, p_, ('&',)) for nm, sg, p_, d in s_}, aloc=set(s_), pkey={(nm, sg) for nm, sg, p_, d in s_} | set(keys))
    def sides(extra_o, extra_r, ko=(), kr=()):
        X, Y, X2, Y2 = (-100, 1), (-200, 1), (-60, 7), (-300, 7)
        o = {A('fill', b'a', 0, X), A('join', b'j', 2, X), A('fill', b'b', 0, Y), A('join', b'j', 0, Y)} | extra_o(X, Y)
        r = {A('fill', b'a', 0, X2), A('join', b'j', 2, X2), A('fill', b'b', 0, Y2), A('join', b'j', 0, Y2)} | extra_r(X2, Y2)
        return lint._argsrc(side(o, ko), side(r, kr))
    show = lambda t, p=1: lambda X, Y: {A('show', t, p, X)}; showy = lambda t, p=1: lambda X, Y: {A('show', t, p, Y)}
    xo, xr = sides(show(b's'), showy(b's'))
    assert xo == [A('show', b's', 1, ('&', ('fill', S(b'a'), 0)))] and xr == [A('show', b's', 1, ('&', ('fill', S(b'b'), 0)))], (xo, xr)
    assert lint._fmt_item('asrc', xo[0]) == "show(arg1='s') arg1=&local (arg0 of fill(arg1='a'))" and lint._fmt_item('asrc', xr[0]) == "show(arg1='s') arg1=&local (arg0 of fill(arg1='b'))"
    assert sides(show(b's'), show(b's')) == ([], []) and sides(showy(b's'), showy(b's')) == ([], [])                                   # the same local in another frame
    assert sides(show(b's'), lambda X, Y: {A('show', b's', 1, None)}) == ([], [])                                                      # a position that is not known: no role
    assert sides(show(b's'), lambda X, Y: {A('show', b's', 1, X), A('show', b's', 1, Y)}) == ([], [])                                  # two locals at the sites of one key: no role
    assert sides(show(b's'), lambda X, Y: {A('show', b's', 1, (-400, 7))}) == ([], [])                                                 # a local with no other role: its pair is not known
    xo, xr = sides(show(b's'), showy(b's'), ko=[('show', ())])                                                                         # a site of show() without a known argument on one side: the key
    assert xo == [('show', None, 1, ('&', ('fill', S(b'a'), 0)))] and xr == [('show', None, 1, ('&', ('fill', S(b'b'), 0)))], (xo, xr)       # may name other sites - by target as a whole
    one = lambda nm, t, p, d: {(nm, S(t), p, d)}
    o = one('fill', b'a', 0, (-8, 1)) | one('show', b's', 1, (-8, 1)) | one('fill', b'b', 0, (-16, 1)); r = one('fill', b'a', 0, (-8, 2)) | one('show', b's', 1, (-16, 2)) | one('fill', b'b', 0, (-16, 2))
    assert lint._argsrc(side(o), side(r)) == ([], [])                                                                                  # one role against one: not told which differs
    assert lint._argsrc(dict(asrc=side(o)['asrc'], pkey=side(o)['pkey']), side(r)) == ([], [])                                         # (facts without the positions: nothing to tell)

ROWSRC = """#include "inc.h"
extern "C" {
static inline int helper(int v)
{
	return v + 1;
}
}
int edit_me(int a)
{
	int r = helper(a);
	return r;
}
int quiet(int a) { return a * 2; }
int caller(int a)
{
	return quiet(a) + 3;
}
int disc(int *p, int n)
{
	int i; for (i = 0; i < n; i++) p[i] = 0;
	return n;
}
int steady(void) { return 7; }
"""

def h23_rows_of_functions_an_edit_does_not_touch():
    """The apply path compares the line rows of every function before and after an edit, as multisets (line and discriminator, each
    row as often as it is there): `line` counts only functions whose code matches and rows_lost only source lines that lose their
    code, so a row that moves to another line of a function nobody edited, or a discriminator that changes there, passed without a
    word. The functions the edit writes get a summary, the others a warning (not a rejection)."""
    import hashlib
    L = ['0:10', '4:11', '8:11/d2', '12:inc.h:5', '16:11/d2', '20:12!']
    assert core.row_bag(L) == {'10': 1, '11': 1, '11/d2': 2, 'inc.h:5': 1, '12!': 1} and core.row_bag([]) == {}
    assert core.bag_dist(core.row_bag(L), core.row_bag(L)) == 0 and core.bag_dist({'10': 3, '11': 1}, {'10': 1, '12': 2}) == 5 and core.bag_dist({}, {'9': 2}) == 2
    O = dict(edit_me=['0:8', '4:10', '8:11'], quiet=['0:13', '4:105', '8:105', '12:105'], caller=['0:14', '4:16', '8:16', '12:13'], disc=['0:18', '4:20/d4', '8:20/d5!', '12:21'], steady=['0:23'], gone=['0:30'])
    def sig(orig, rows): return dict(n=len(rows), dist=core.bag_dist(core.row_bag(orig), core.row_bag(rows)), dig=hashlib.sha1('\n'.join(rows).encode()).hexdigest()[:10], bag=core.row_bag(rows))
    def build(rows, code): return dict(rows={'m': dict(rows={}, funcs={k: (8, 8, 'DIFF') for k in rows}, sig={k: sig(O.get(re.sub(r'\.constprop\.\d+', '', k), []), r) for k, r in rows.items()}, code=code)})
    b = build({'edit_me': ['0:8', '4:9', '8:9', '12:12'], 'quiet': O['quiet'], 'caller.constprop.3': ['0:14', '4:17', '8:17', '12:13'], 'disc': O['disc'], 'steady': O['steady'], 'gone': O['gone']},
              {'edit_me': 'e0', 'quiet': 'q0', 'caller.constprop.3': 'c0', 'disc': 'd0', 'steady': 's0', 'gone': 'g0'})
    v = build({'edit_me': ['0:8', '4:10', '8:11', '12:12'], 'quiet': ['0:13', '4:103', '8:103', '12:103'], 'caller.constprop.4': ['0:14', '4:16', '8:17', '12:13'], 'disc': ['0:18', '4:20/d3', '8:20/d4!', '12:21'], 'steady': O['steady'], 'fresh': ['0:40']},
              {'edit_me': 'e1', 'quiet': 'q0', 'caller.constprop.4': 'c1', 'disc': 'd0', 'steady': 's0', 'fresh': 'f1'})
    st = {x['func']: x for x in search.rows_state(b, v)}
    assert st['quiet'] == dict(cu='m', func='quiet', was='quiet', before=0, after=6, changed=True, code_same=True, lost=['105 x3'], new=['103 x3']), st['quiet']
    assert (st['disc']['before'], st['disc']['after'], st['disc']['code_same'], st['disc']['lost'], st['disc']['new']) == (0, 4, True, ['20/d4', '20/d5!'], ['20/d3', '20/d4!']), st['disc']        # the same lines, other discriminators
    c = st['caller.constprop.4']; assert (c['was'], c['before'], c['after'], c['changed'], c['code_same']) == ('caller.constprop.3', 4, 2, True, False), c                  # the clone number moved with the edit
    assert not st['steady']['changed'] and st['steady']['code_same'] and (st['edit_me']['before'], st['edit_me']['after']) == (5, 1)
    assert (st['gone']['after'], st['fresh']['before'], st['fresh']['was']) == (None, None, None)
    assert search.rows_state({}, {}) is None and search.rows_state(dict(rows={'m': dict(rows={}, funcs={})}), v) is None                                                   # (a target without line tables, a result without the row lists)
    assert search.rows_lost(b, v) == (0, '')                                                                                                                               # what the older check sees of it: nothing
    F0 = {'m.c.src': ROWSRC}; mods = {'m.c.src': ROWSRC.replace('\tint r = helper(a);\n\treturn r;', '\tint r;\n\tr = helper(a);\n\treturn r;').replace('int steady(void)', 'static int fresh(void) { return 1; }\nint steady(void)')}
    assert guards.edited_funcs(F0, mods) == ({'edit_me', 'fresh'}, False) and guards.edited_funcs(F0, mods, linkage=True) == ({'edit_me', 'fresh'}, False)
    hdr = dict(F0); hdr2 = {'m.c.src': ROWSRC.replace('return v + 1;', 'return 1 + v;')}
    assert guards.edited_funcs(hdr, hdr2) == (set(), True) and guards.edited_funcs(hdr, hdr2, linkage=True) == ({'helper'}, False)                                          # a function inside `extern "C" { }`
    sp = srctext.func_spans(ROWSRC.split('\n')); spl = srctext.func_spans(ROWSRC.split('\n'), True)
    assert 'helper' not in [n for _, _, _, n in sp] and [n for _, _, _, n in spl] == ['helper', 'edit_me', 'quiet', 'caller', 'disc', 'steady'], (sp, spl)
    assert [n for _, _, _, n in srctext.func_spans('namespace ns {\nint f(void)\n{\n\treturn 1;\n}\n}\nstruct s { int a; };\nint g(void) { return 2; }'.split('\n'), True)] == ['f', 'g']
    with report.capture() as buf: r = cli._rows_changed('no_such_target_', F0, mods, b, v)
    txt = buf.getvalue()
    assert r['known'] and (r['worse'], r['closer'], r['same']) == (2, 1, 0) and sorted(x['func'] for x in r['other']) == ['caller.constprop.4', 'disc', 'quiet'], r
    assert sorted((x['func'], x['before'], x['after']) for x in r['edited']) == [('edit_me', 5, 1), ('fresh', None, 1)], r['edited']
    assert r['unpaired'] == ['gone'] and 'note: 1 function symbol(s) outside the edit are there before or after only' in txt and '-gone' in txt, (r['unpaired'], txt)
    assert 'line rows of the edited function(s) (rows away from the original, before -> after): edit_me 5 -> 1, fresh - -> 1' in txt, txt
    assert 'warning: line rows changed in 3 function(s) the edit does not touch - 2 farther from the original, 1 closer, 0 as far as before (2 of them with their code unchanged: rows only)' in txt, txt
    assert re.search(r'  quiet +0 -> 6 rows away from the original   105 x3 -> 103 x3', txt) and re.search(r'  caller +4 -> 2 rows away from the original  \(its code changed too\)', txt) and 'the edit is not rejected for it' in txt, txt
    with report.capture() as buf: r = cli._rows_changed('no_such_target_', F0, mods, b, b)
    assert buf.getvalue().strip().endswith('(rows unchanged)') and r['other'] == [] and r['worse'] == 0, buf.getvalue()
    with report.capture() as buf: r = cli._rows_changed('no_such_target_', F0, mods, {}, {})
    assert buf.getvalue() == '' and r == dict(known=False, edited=[], other=[], worse=0, closer=0, same=0, unpaired=[])
    worse = dict(v, rows={'m': dict(v['rows']['m'], sig=dict(v['rows']['m']['sig'], edit_me=sig(O['edit_me'], ['0:8', '4:9', '8:9', '12:9', '16:12'])))})
    with report.capture() as buf: cli._rows_changed('no_such_target_', F0, mods, b, worse)
    assert 'edit_me 5 -> 6 (farther)' in buf.getvalue(), buf.getvalue()
    for f in (cli.p_apply, cli.p_apply_patch): assert '_rows_changed(t, F0, mods, b, v)' in inspect.getsource(f) and '_drift_warn(t, F0, mods, v)' in inspect.getsource(f), f.__name__
    assert 'rowsig=bool(lint)' in inspect.getsource(search.fullbuild) and "rows[cu]['code'] = core.code_state(o)['funcs']" in inspect.getsource(search.fullbuild)
    for c_ in ('apply', 'apply-patch'): assert 'rows_changed' in contracts.CONTRACTS[c_][2] and 'line_drift' in contracts.CONTRACTS[c_][2], c_

DRIFT = """int a(void)
{
@10
	return 1;
}
#line 30
static int copy(void) { return 2; }
%s
@16
int b(void)
{
@20
	return copy();
}
"""

def h24_line_directive_still_in_force_at_a_pin():
    """A `#line` that renumbers a stretch (a copy of a function given the lines of another place) has to be ended by a `#line` that names
    the real line again. One that does not - `#line 12` where the generated file is at line 15 - leaves the compiler counting from
    the wrong number: every row behind it, in the functions that follow too, is off, with no change of code to show it. The text
    behind a pin '@N' is line N, so a directive still in force there is found from the source alone (apply path, lint)."""
    def drift(text):
        L = text.split('\n'); return srctext.line_drift(L, srctext.LineMap('m.c', 'm.c.src', L, linepad.linemap('pad', text)))
    assert drift(DRIFT % '#line 15') == [] and drift(DRIFT % '#line 15 "m.c"') == [] and drift(DRIFT % '#line 15 "/src/v1/lib/m.c"') == []      # ended: the directive stands on line 14
    d = drift(DRIFT % '#line 12')
    assert d == [dict(line=8, text='#line 12', pin=16, at=10, counted=('m.c', 13), off=-3, pins=2, until=None)], d
    two = drift((DRIFT % '#line 12') + '#line 40\nint c(void) { return 3; }\n'); assert len(two) == 1 and two[0]['until'] == 15 and two[0]['pins'] == 2, two      # the stretch ends at the next directive
    d = drift(DRIFT % '/* not ended */'); assert len(d) == 1 and (d[0]['line'], d[0]['text'], d[0]['counted'], d[0]['off'], d[0]['pins']) == (6, '#line 30', ('m.c', 33), 17, 2), d      # the copy's own directive runs on
    d = drift(DRIFT % '#line 15 "inc.h"'); assert len(d) == 1 and d[0]['counted'] == ('inc.h', 16) and d[0]['off'] is None, d                # the number is right, the file is another one
    assert drift('int a(void)\n{\n\treturn 1;\n}\n#line 40\nint b(void) { return 2; }\n') == []                                               # no pin says which line it is: not judged
    bad = 'int a(void)\n{\n@2\n\treturn 1;\n}\n'; L = bad.split('\n')
    assert srctext.line_drift(L, srctext.LineMap('m.c', 'm.c.src', L, linepad.approx(L), False, 'line 2 already passed')) == []               # a text the generator rejects is not judged here
    x = drift(DRIFT % '#line 12')[0]; t = cli._drift_text('m.c.src', x)
    assert t == 'm.c.src:8 `#line 12` is still in force at the pin @16 (line 10): the compiler counts line 13 there, so every row behind it is 3 line(s) low, over 2 pins - end the renumbered stretch with `#line 16` in front of the pin', t
    T = next(iter(core.TARGETS)); f = 'zz_no_such_file.c.src'
    try: m = core.TARGETS[T]['linepad'](core.gen_name(T, f))
    except Exception: m = None
    if m in ('pad', 'trim', 'fit', 'fit-tail'):                                                                                               # through the line generator of a configured target
        good = {f: DRIFT % '#line 15'}; worse = {f: DRIFT % '#line 12'}
        assert cli._drift(T, good) == {} and [x['line'] for x in cli._drift(T, worse)[f]] == [8]
        with report.capture() as buf: w = cli._drift_warn(T, good, worse)
        assert len(w) == 1 and w[0]['file'] == f and w[0]['off'] == -3 and buf.getvalue().startswith('warning: %s:8 `#line 12` is still in force at the pin @16' % f), (w, buf.getvalue())
        with report.capture() as buf: w = cli._drift_warn(T, worse, dict(worse))
        assert w == [] and buf.getvalue() == ''                                                                                               # only what the edit brings is said
    assert "print('  source: ' + _drift_text(f_, x))" in inspect.getsource(cli.p_lint) and 'source[{target, file, check' in contracts.CONTRACTS['lint'][2] and 'source_ok[' in contracts.CONTRACTS['lint'][2]

def k3_log_options_need_a_name():
    """`recoder log <target> <function> --note ...` without the name of what was tried used to list the records, write nothing and end
    with 0. The options of a record without a name are now an error that says how to write the record."""
    ps = cli.build_parser()
    for opts, said in ((['--note', 'x'], '--note belongs to a record'), (['--result', 'worse', '--note', 'x'], '--result / --note belong to a record'), (['--hash', 'h'], '--hash belongs')):
        a = ps.parse_args(['log', 'tgt_', 'fn_'] + opts)
        try: cli.p_log(a); raise AssertionError('listed instead of refusing: %r' % (opts,))
        except SystemExit as e:
            assert e.code and 'log: nothing recorded' in str(e.code) and said in str(e.code) and 'recoder log tgt_ fn_ <name> %s ...' % opts[0] in str(e.code), str(e.code)
    a = ps.parse_args(['log', 'tgt_', 'fn_', 'what-was-tried', '--result', 'worse', '--note', 'x']); assert a.pattern == 'what-was-tried' and a.note == 'x'
    src = inspect.getsource(cli.p_log); assert src.index('raise SystemExit') < src.index('con = db()')                                        # refused before anything is read or written
    assert '0 / 1' in contracts.CONTRACTS['log'][3]

def i11_container_names():
    """Every container started below a recoder command has a name (<prefix><session>_<pid>[_<n>]) and is removed by it: the plug-ins
    name their own `docker run`, a `docker run` of a build script is named by the shim on PATH, a start that fails is cleaned up at
    once, and what is left of a session is removed when it ends - by the full form of the name, never by the prefix alone.
    (A stub stands in for the docker program: nothing is started.)"""
    from ..toolchain import containers as CT
    CT.ensure()                                                  # (whatever this process had is put back at the end: the test names with its own prefix and session)
    d_ = _tmp('ct_'); log = d_ + '/log'; stub = d_ + '/docker-stub'; keep = {k: os.environ.get(k) for k in (CT.ENV_PREFIX, CT.ENV_SESSION, CT.ENV_DOCKER, CT.ENV_MARK, 'PATH')}
    open(stub, 'w').write('#!/bin/sh\n# stands in for docker: logs its arguments, answers `ps` from a file, exits with $STUB_RC for run\n'
                          'for a in "$@"; do printf "%s\\037" "$a"; done >> "$STUB_LOG"; printf "\\n" >> "$STUB_LOG"\n'
                          'case "$*" in *"sleep 5"*) exec sleep 5 ;; esac\n'
                          'case "$1" in ps) cat "$STUB_PS" 2>/dev/null; exit 0 ;; run|create) exit ${STUB_RC:-0} ;; esac\nexit 0\n'); os.chmod(stub, 0o755)
    calls = lambda: [l.split('\x1f')[:-1] for l in open(log).read().split('\n') if l] if os.path.exists(log) else []
    def reset():
        if os.path.exists(log): os.unlink(log)
    try:
        os.environ.update({CT.ENV_DOCKER: stub, CT.ENV_PREFIX: 'job7_unit_', CT.ENV_SESSION: 's%dt1f' % os.getpid(), CT.ENV_MARK: d_ + '/mark', 'STUB_LOG': log, 'STUB_PS': d_ + '/ps'})
        pfx = 'job7_unit_s%dt1f_' % os.getpid()
        # names: prefix + session + pid + count; a command that names its container is left as it is
        a, n1 = CT.named(['docker', 'run', '--rm', '-v', '/w:/m', 'img', 'sh', '-c', 'x']); a2, n2 = CT.named(['docker', 'run', '--rm', 'img'])
        assert a[:4] == ['docker', 'run', '--name', n1] and a[4:] == ['--rm', '-v', '/w:/m', 'img', 'sh', '-c', 'x'] and n1 != n2 and re.match('^' + re.escape(pfx) + r'%d_\d+$' % os.getpid(), n1) and CT.name_re().match(n1), (a, n1)
        assert CT.named(['docker', 'run', '--name', 'mine', 'img']) == (['docker', 'run', '--name', 'mine', 'img'], 'mine') and CT.named(['docker', 'run', '--name=mine', 'img'])[1] == 'mine' and CT.named(['docker', 'ps'])[1] is None
        # run: a start that fails (exit code 125 and above - `--rm` does not cover it) is removed by name at once; a compile error (1) is not
        for rc, cleaned in ((0, False), (1, False), (125, True), (127, True)):
            reset(); os.environ['STUB_RC'] = str(rc); r = CT.run([stub, 'run', '--rm', 'img', 'true'], capture_output=True); c = calls()
            assert r.returncode == rc and c[0][:3] == ['run', '--name', c[0][2]] and CT.name_re().match(c[0][2]) and ([x[:2] for x in c[1:]] == ([['rm', '-f']] if cleaned else [])) and (not cleaned or c[1][2] == c[0][2]), (rc, c)
        assert os.path.exists(d_ + '/mark')                      # (a container was started in this session: the owner looks for leftovers when it ends)
        reset(); os.environ['STUB_RC'] = '0'
        try: CT.run([stub, 'run', '--rm', 'img', 'sleep', '5'], timeout=0.3); raise AssertionError('no timeout')        # the wait is cut off: removed by name
        except subprocess.TimeoutExpired: pass
        c = calls(); assert c[-1][:2] == ['rm', '-f'] and CT.name_re().match(c[-1][2]), c
        # the plug-ins: the command is named when it is run (argv stays what the configuration says)
        d = toolchain.from_config('t-docker-ct', dict(kind='docker', image='img', cc='xcc', cxx='x++')); T = dict(cus={'a': 'a.c'}, inc='', mount='/m')
        assert '--name' not in d.argv(T, '/W', 'CMD') and 'containers.run(' in inspect.getsource(toolchain.DockerGcc.run) and 'containers.run(' in inspect.getsource(toolchain.WineDocker.run) and 'containers.child_env()' in inspect.getsource(toolchain.WineScript.run)
        assert 'containers.ensure()' in inspect.getsource(core.build_env) and 'containers.ensure()' in inspect.getsource(cli.main)
        # the shim: `docker run` / `docker create` without a name get one, everything else is passed on untouched
        sd = CT._write_shim(); shim = sd + '/docker'; assert os.access(shim, os.X_OK) and open(shim).read() == CT.SHIM
        os.unlink(d_ + '/mark'); reset(); env = dict(os.environ)
        for av in (['run', '--rm', '-v', '/a b:/c', 'img', 'sh', '-c', 'echo "x  y"'], ['create', 'img'], ['run', '--name', 'own', 'img'], ['run', '--name=own', 'img'], ['ps', '-a'], ['image', 'inspect', 'img'], ['rm', '-f', 'x']):
            assert subprocess.run([shim] + av, env=env, capture_output=True).returncode == 0, av
        c = calls(); assert c[0][:2] == ['run', '--name'] and re.match('^' + re.escape(pfx) + r'\d+$', c[0][2]) and c[0][3:] == ['--rm', '-v', '/a b:/c', 'img', 'sh', '-c', 'echo "x  y"'] and CT.name_re().match(c[0][2]), c[0]
        assert c[1][:2] == ['create', '--name'] and c[1][3:] == ['img'] and c[2:] == [['run', '--name', 'own', 'img'], ['run', '--name=own', 'img'], ['ps', '-a'], ['image', 'inspect', 'img'], ['rm', '-f', 'x']], c[1:]
        assert os.path.exists(d_ + '/mark')                      # (the shim marks the session too)
        r = subprocess.run([shim, 'run', 'img'], env=dict(env, **{CT.ENV_DOCKER: d_ + '/nope'}), capture_output=True, text=True); assert r.returncode == 127 and 'RECODER_DOCKER' in r.stderr, r
        e2 = CT.child_env(dict(PATH='/usr/bin', HOME='/h')); assert e2['PATH'] == os.environ['PATH'] and e2[CT.ENV_SESSION] == os.environ[CT.ENV_SESSION] and e2['HOME'] == '/h' and e2[CT.ENV_DOCKER] == stub
        assert os.path.realpath(os.environ['PATH'].split(os.pathsep)[0]) == os.path.realpath(sd)                 # ensure() put the shim first for everything this process starts
        # listing and removal go by the full form of the name: other containers that merely start with the prefix are never touched
        mine = pfx + '4242_3'; shimmed = pfx + '4243'; other = 'job7_unit_s1t2b_77_1'
        open(d_ + '/ps', 'w').write(''.join('%s\t%s\tup\timg\t/w\n' % (n, st) for n, st in ((mine, 'created'), (shimmed, 'exited'), (other, 'running'), ('job7_unit_db', 'running'), ('job7_unit_s1t2b_x', 'running'), ('job7_unit_', 'running'))))
        L = CT.listing(); assert [x['name'] for x in L] == [mine, shimmed, other] and L[0]['owner'] == os.getpid() and L[0]['alive'] and L[2]['owner'] == 1 and L[0]['state'] == 'created', L
        assert [x['name'] for x in CT.listing(session='s1t2b')] == [other] and CT.listing('other_pfx_') == []
        reset(); assert CT.sweep() == [mine, shimmed] and calls()[-1] == ['rm', '-f', mine, shimmed] and not os.path.exists(d_ + '/mark')      # the session of this process, and nothing else
        reset(); assert CT.sweep() == [] and calls() == []                                                                                 # nothing was started since: docker is not even asked
        e3, s3 = CT.sub_session(); assert s3 != os.environ[CT.ENV_SESSION] and CT.owner_pid(s3) == os.getpid() and e3[CT.ENV_SESSION] == s3 and e3[CT.ENV_MARK] != os.environ[CT.ENV_MARK]
        # the shim lives in a private directory of this user: a directory others can write to (or a link) is refused, and then nothing is put on PATH
        st_ = os.lstat(sd); assert st_.st_uid == os.getuid() and not (st_.st_mode & 0o022) and os.path.dirname(e3[CT.ENV_MARK]) == sd, (sd, oct(st_.st_mode))
        os.mkdir(d_ + '/open', 0o777); os.chmod(d_ + '/open', 0o777); os.symlink(d_ + '/open', d_ + '/link')
        for bad_dir in (d_ + '/open', d_ + '/link'):
            try: CT._private(bad_dir); raise AssertionError('accepted %s' % bad_dir)
            except OSError: pass
        assert CT._private(d_ + '/mine') == d_ + '/mine' and (os.lstat(d_ + '/mine').st_mode & 0o777) == 0o700
        dp = subprocess.Popen([sys.executable, '-c', 'pass'], stdin=subprocess.DEVNULL); dp.wait()                 # the marks of sessions: the one of a process that is gone is removed, those of running processes stay
        gone = sd + '/ct-s%dt7e57' % dp.pid; live = CT._mark_path(os.environ[CT.ENV_SESSION]); init = sd + '/ct-s1t7e57'      # (pid 1 is not ours to ask: it counts as running)
        try:
            for f in (gone, live, init): open(f, 'w').close()
            assert CT.clean_marks() >= 1 and not os.path.exists(gone) and os.path.exists(live) and os.path.exists(init)
        finally:
            for f in (gone, live, init):
                if os.path.exists(f): os.unlink(f)
        # SIGTERM: the process that owns a session removes what is left of it, then ends by the signal
        import signal
        env = {k: v for k, v in os.environ.items() if k not in (CT.ENV_SESSION, CT.ENV_MARK)}; env['PYTHONPATH'] = os.pathsep.join([os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))] + [x for x in env.get('PYTHONPATH', '').split(os.pathsep) if x])
        code = "import os, time\nfrom recoder.toolchain import containers as C\nC.ensure(); n = C.new_name(); open(os.environ['STUB_PS'], 'w').write(n + '\\tcreated\\tx\\timg\\t\\n'); C._mark(); print(n, flush=True); time.sleep(60)\n"
        reset(); ch = subprocess.Popen([sys.executable, '-c', code], env=env, stdout=subprocess.PIPE, text=True, stdin=subprocess.DEVNULL)
        try:
            nm_ = ch.stdout.readline().strip(); assert CT.name_re('job7_unit_').match(nm_) and CT.owner_pid(nm_[len('job7_unit_'):].split('_')[0]) == ch.pid, nm_
            ch.send_signal(signal.SIGTERM); assert ch.wait(timeout=30) == -signal.SIGTERM, ch.returncode
        finally:
            if ch.poll() is None: ch.kill(); ch.wait()
            ch.stdout.close()
        assert calls()[-1] == ['rm', '-f', nm_], calls()
        for bad in ('', 'x', 'ab', '-abc', 'a b c', 'a/b_c', 'x' * 60):
            try: CT.check_prefix(bad); raise AssertionError('accepted the prefix %r' % bad)
            except CT.PrefixError: pass
        assert CT.check_prefix('r41_unit-a.b_') == 'r41_unit-a.b_' and CT.DEFAULT_PREFIX == 'recoder_'
        ps = cli.build_parser(); a = ps.parse_args(['containers', 'run', '--', 'sh', '-c', 'x']); assert (a.op, a.args) == ('run', ['sh', '-c', 'x']) and ps.parse_args(['containers']).op == 'list' and ps.parse_args(['containers', 'rm', '--force']).force
        assert 'containers' in cli.NOCFG and 'containers' in contracts.CONTRACTS
    finally:
        for k, v in keep.items():
            if v is None: os.environ.pop(k, None)
            else: os.environ[k] = v
        for k in ('STUB_LOG', 'STUB_PS', 'STUB_RC'): os.environ.pop(k, None)
        shutil.rmtree(d_, ignore_errors=True)

def i12_variants_spec_and_edits():
    """recoder variants: the specification (a Python file that is run, or JSON), the helpers that make lists of variants, edits that
    have to fit exactly, sources read and written byte for byte (bytes that are no text, CRLF line ends, another encoding), the CUs
    of an edited header, and the table. (No compile here - the example-project test runs the command end to end.)"""
    from .. import variants as V
    d_ = _tmp('var_')
    try:
        open(d_ + '/spec.py', 'w').write("from recoder.variants import grid, insert_each\nFILE = 'codec.c'\nFUNCS = 'find_slot'\nBASE = [('int r = -1;', 'int r = -2;')]\n"
                                         "VARIANTS = {'one': [('a', 'b'), ('util.c.src', 'x + 1', 'x + 2')], 'opt': dict(edits=[dict(old='k', new='q', count='all')], extra='-fno-x')}\n"
                                         "VARIANTS.update(grid('return r;', 'return {v}{w};', v={'plain': 'r', 'cast': '(int)r'}, w=[' + 0', '']))\n"
                                         "VARIANTS.update(insert_each({'a': 'L1;\\n', 'b': 'L2;\\n'}, {'1': 'X;\\n'}, after=False))\n")
        s = V.load_spec(d_ + '/spec.py')
        assert s['file'] == 'codec.c' and s['funcs'] == ['find_slot'] and s['base'] == [dict(file='codec.c', old='int r = -1;', new='int r = -2;', count=1)] and s['cus'] == [] and s['encoding'] is None
        assert [n for n, e, x in s['variants']] == ['one', 'opt', 'plain.1', 'plain.2', 'cast.1', 'cast.2', 'a1', 'b1'], [n for n, e, x in s['variants']]
        by = {n: (e, x) for n, e, x in s['variants']}
        assert by['one'][0][1] == dict(file='util.c.src', old='x + 1', new='x + 2', count=1) and by['opt'] == ([dict(file='codec.c', old='k', new='q', count='all')], '-fno-x')
        assert by['cast.1'][0] == [dict(file='codec.c', old='return r;', new='return (int)r + 0;', count=1)] and by['plain.2'][0][0]['new'] == 'return r;' and by['a1'][0][0]['new'] == 'X;\nL1;\n'
        assert V.insert_each(['A'], ['B'], file='f.c') == {'11': [('f.c', 'A', 'AB')]}
        json.dump(dict(file='a.c', variants=[['v1', [['x', 'y']]]], cu='codec', encoding='cp949'), open(d_ + '/spec.json', 'w'))
        j = V.load_spec(d_ + '/spec.json'); assert j['variants'] == [('v1', [dict(file='a.c', old='x', new='y', count=1)], '')] and j['cus'] == ['codec'] and j['encoding'] == 'cp949'
        for txt, why in (("X = 1\n", 'no VARIANTS'), ("VARIANTS = {'a b': []}\n", 'variant name'), ("VARIANTS = {'a': [('x', 'y')]}\n", 'no file for the edit'), ("FILE = 'f'\nVARIANTS = {'a': [('', 'y')]}\n", 'old not empty'),
                         ("FILE = 'f'\nVARIANTS = [('a', []), ('a', [])]\n", 'twice'), ("FILE = 'f'\nVARIANTS = {'a': [dict(old='x', new='y', count=0)]}\n", 'count is'), ("VARIANTS = {'a': [1 / 0]}\n", 'ZeroDivisionError')):
            open(d_ + '/bad.py', 'w').write(txt)
            try: V.load_spec(d_ + '/bad.py'); raise AssertionError('accepted: %r' % txt)
            except V.SpecError as e: assert why in str(e), (why, str(e))
        # edits fit exactly - or the variant is not built
        F = {'codec.c.src': 'int f(int n)\n{\n    int r = -1;\n    return r;\n}\nint g(void) { return 1; }\n', 'util.h.src': 'int f(int n);\n', 'dir/main.c.src': '#include "inc/util.h"\nint m;\n'}
        E = lambda *e: [V._edit(x, 'codec.c', 't') for x in e]
        G, err = V.apply_edits(F, E(('int r = -1;', 'int r = 0;'), ('util.h', 'int n', 'unsigned n'))); assert err is None and 'int r = 0;' in G['codec.c.src'] and G['util.h.src'] == 'int f(unsigned n);\n' and F['util.h.src'] == 'int f(int n);\n'
        assert search.diff_files(F, G).keys() == {'codec.c.src', 'util.h.src'} and V.file_name(F, 'main.c') == 'dir/main.c.src' and V.file_name(F, 'nope.c') is None
        for e, why in [((('nothing', 'x'),), 'edit 1: the old text is not in codec.c.src'), ((('return', 'x'),), 'edit 1: the old text occurs 2 time(s) in codec.c.src, expected 1'), ((('int r', 'int q'), ('zz.c', 'a', 'b')), 'edit 2: no source file zz.c')]:
            G, err = V.apply_edits(F, E(*e)); assert G is None and err.startswith(why), err
        G, err = V.apply_edits(F, E(dict(old='return', new='RET', count='all'))); assert err is None and G['codec.c.src'].count('RET') == 2
        G, err = V.apply_edits(F, E(dict(old='return', new='RET', count=2))); assert err is None and G['codec.c.src'].count('RET') == 2
        assert V.apply_edits(F, E(dict(old='return', new='RET', count=3)))[1].endswith("expected 3: 'return'")
        # byte for byte: bytes that are no text and CRLF line ends survive; an edit written with \n fits a CRLF file; ENCODING writes the edit in the file's encoding
        raw = b'int a;\r\n/* \xb0\xa1\xb3\xaa */\r\nint b;\r\n'; open(d_ + '/x.c', 'wb').write(raw); t = V.read_text(d_ + '/x.c'); V.write_text(d_ + '/y.c', t); assert open(d_ + '/y.c', 'rb').read() == raw
        G, err = V.apply_edits({'x.c': t}, [V._edit(('int a;\nint q;\n', 'x'), 'x.c', 't')]); assert G is None
        G, err = V.apply_edits({'x.c': t}, [V._edit(('*/\nint b;\n', '*/\nlong b;\n'), 'x.c', 't')]); assert err is None; V.write_text(d_ + '/y.c', G['x.c']); assert open(d_ + '/y.c', 'rb').read() == raw.replace(b'int b', b'long b')
        G, err = V.apply_edits({'x.c': t}, [V._edit(('/* 가나 */', '/* 다 */'), 'x.c', 't')], 'cp949'); assert err is None, err
        V.write_text(d_ + '/y.c', G['x.c']); assert open(d_ + '/y.c', 'rb').read() == b'int a;\r\n/* \xb4\xd9 */\r\nint b;\r\n'
        assert V.apply_edits({'x.c': t}, [V._edit(('/* 가나 */', 'x'), 'x.c', 't')])[1].startswith('edit 1: the old text is not in x.c')           # (without ENCODING the UTF-8 text is not in the file)
        assert search.jhash('t', 'cu', {'x.c': t}) != search.jhash('t', 'cu', {'x.c': t.replace('int a', 'int c')}) and "errors='surrogateescape'" in inspect.getsource(search.evaluate)
        # the table: cells with d and bt, the change of the distance against the baseline, same code, edits that do not fit
        c = lambda st, d=None, bt=None, rows=0, o=48, r=56: dict(state=st, osize=o, rsize=r, dist=None if d is None else d + bt, d=d, bt=bt, pool=0, rows=rows)
        res = dict(target='zz', cus=['codec'], watched=['find_slot'], jobs=5, kept=None, counts=dict(match=1, worse=1, bad=1, same=1) | {'no-change': 1},
                   base=dict(cu=dict(codec=[6, 11]), funcs=dict(find_slot=c('DIFF', 9, 2, 1)), line=0, rowdist=3),
                   variants=[dict(name='early', judge='match', cu=dict(codec=[7, 11]), dcu=1, funcs=dict(find_slot=c('MATCH', 0, 0)), other=[], drows=-1, dline=0, ddist=-11),
                             dict(name='swap', judge='worse', cu=dict(codec=[6, 11]), dcu=0, funcs=dict(find_slot=c('DIFF', 0, 12, 1, 48, 48)), other=[dict(func='scale', cu='codec', before='MATCH', after='DIFF')], drows=0, dline=0, ddist=1),
                             dict(name='noop', judge='no-change', cu=dict(codec=[6, 11]), dcu=0, funcs=dict(find_slot=c('DIFF', 9, 2, 1)), other=[], drows=0, dline=0, ddist=0),
                             dict(name='noop2', judge='same', same_as='swap', cu=dict(codec=[6, 11]), dcu=0, funcs=dict(find_slot=c('DIFF', 0, 12, 1)), other=[], drows=0, dline=0, ddist=1),
                             dict(name='nofit', judge='bad', why='edit 1: the old text is not in codec.c.src: \'zz\'')])
        keep = core.TARGETS.get('zz'); core.TARGETS['zz'] = dict(cxxnames=False)
        try: T = V.table(res); Ts = V.table(res, sort=True); Tq = V.table(res, quiet=True)
        finally:
            if keep is None: core.TARGETS.pop('zz', None)
            else: core.TARGETS['zz'] = keep
        assert T[0] == 'variants of zz: 5 - CU codec - watched: find_slot' and T[1].split() == '(base) cu 6/11 find_slot DIFF d9 bt2 48/56 rows 1'.split(), T[:2]
        assert T[2].split() == 'early match cu 7/11 (+1) find_slot MATCH rows -1 line +0'.split(), T[2]
        assert T[3].split() == 'swap worse cu 6/11 find_slot DIFF d0 bt12 48/48 rows 1 (+1) also changed: scale MATCH->DIFF'.split(), T[3]      # d0 with exchanged blocks is farther away, not closer
        assert T[4].split()[:2] == ['noop', 'no-change'] and T[5].split() == 'noop2 same = swap'.split() and T[6].split()[:3] == ['nofit', 'bad', 'edit'] and T[7].startswith('match 1 / same 1 / worse 1 / no-change 1 / bad 1  (5 job(s))'), T[4:]
        assert [l.split()[0] for l in Ts[2:7]] == ['early', 'noop2', 'swap', 'noop', 'nofit'] and [l.split()[0] for l in Tq[2:-1]] == ['early', 'swap', 'nofit']
        ps = cli.build_parser(); a = ps.parse_args(['variants', 'tgt', 'spec.py', '--fn', 'f', '--fn', 'g', '--keep', 'D', '--full', 'best', '--only', 'a,b', '-q'])
        assert (a.target, a.spec, a.fn, a.keep, a.full, a.only, a.q, a.sort, a.list, a.j) == ('tgt', 'spec.py', ['f', 'g'], 'D', 'best', 'a,b', True, False, False, 8) and 'variants' in contracts.CONTRACTS
        assert 'job[7] if len(job) > 7' in inspect.getsource(search.evaluate) and 'keep_products(t, w, o, e, keep, h)' in inspect.getsource(search.evaluate)
    finally: shutil.rmtree(d_, ignore_errors=True)

FIRST_DUMP = ''';; Function f (f, funcdef_no=1)
Predictions for bb 2
  DS theory heuristics (ignored): 19.5%
  first match heuristics: 9.0%
  combined heuristics: 9.0%
  call heuristics (ignored): 71.0%
  loop exit heuristics: 9.0%
Predictions for bb 3
  DS theory heuristics: 61.0%
  first match heuristics (ignored): 71.0%
  combined heuristics: 61.0%
  call heuristics: 71.0%
  early return (on trees) heuristics: 39.0%
Predictions for bb 4
  DS theory heuristics (ignored): 99.3%
  first match heuristics: 100.0%
  combined heuristics: 100.0%
  noreturn call heuristics: 100.0%
  loop exit heuristics (ignored): 91.0%
  pointer (on trees) heuristics (ignored): 85.0%
Predictions for bb 5
  DS theory heuristics: 96.0%
  first match heuristics (ignored): 96.0%
  combined heuristics: 96.0%
  negative return heuristics: 96.0%

f (int a)
{
  <bb 2>:
  [/w/x.c : 13:5] if (a_1 == -1)
    goto <bb 3>;
}
'''

def g14_probe_first_match():
    """The compiler combines the predictions of a branch all together (DS theory) or, when one of them decides alone, takes that one
    (first match) and marks the others `(ignored)`. probe reads which: a prediction that is not used is shown as not used, and a
    hint is worked out the way the compiler would - a heuristic that decides alone is not combined with the rest."""
    info = probe.profile_info(FIRST_DUMP, 'f', 'f')
    assert info[2] == dict(comb=9.0, heur=[('call', 71.0), ('loop exit', 9.0)], line=13, file='x.c', how='first match', ignored=[('call', 71.0)]), info[2]
    assert 'how' not in info[3] and 'ignored' not in info[3] and info[3]['heur'] == [('call', 71.0), ('early return', 39.0)] and info[4]['ignored'] == [('loop exit', 91.0), ('pointer', 85.0)], (info[3], info[4])
    assert probe.pred_text(info[2]) == 'first match: loop exit 9% (not used: call 71%)' and probe.pred_text(info[3]) == 'call 71%, early return 39%' and probe.pred_text(info[3], ' + ') == 'call 71% + early return 39%'
    assert probe.pred_text(info[4]) == 'first match: noreturn call 100% (not used: loop exit 91%, pointer 85%)' and probe.pred_text(dict(heur=[])) == '-'
    ctx = _ctx(); lm = core.line_map(None, ctx.fname, ctx.all, 'pad'); at = probe.attach(ctx, lm, probe.by_line(info, lm))
    assert at == {4: [dict(bb=2, comb=9.0, heur=[('call', 71.0), ('loop exit', 9.0)], how='first match', ignored=[('call', 71.0)])]}, at        # the entry of a branch carries it (JSON: branches[].pred)
    K = probe.kinds_of(FIRST_DUMP)
    assert K == dict(first={'loop exit', 'noreturn call'}, ds={'call', 'early return', 'negative return'}, over={('noreturn call', 'loop exit')}), K     # `pointer` was only ever ignored: in neither set
    cb = lambda *c: probe.combine(list(c), K)
    assert cb(('call', 71.0), ('loop exit', 9.0)) == (9.0, [('loop exit', 9.0)]) and cb(('call', 71.0)) == (71.0, [('call', 71.0)]) and cb() == (50.0, [])
    assert abs(cb(('call', 71.0), ('early return', 39.0))[0] - 61.0) < 0.1 and cb(('loop exit', 9.0), ('noreturn call', 100.0), ('call', 29.0))[0] == 100.0
    assert cb(('loop exit', 9.0), ('loop exit', 91.0)) == (None, None) and cb(('pointer', 85.0), ('call', 71.0)) == (None, None) and cb(('pointer', 85.0)) == (85.0, [('pointer', 85.0)])
    assert abs(probe.combine([('call', 71.0), ('loop exit', 9.0)])[0] - 19.5) < 0.1                                  # without the kinds: everything by DS theory, as before
    cur = [('call', 71.0), ('loop exit', 9.0)]; pool = [('call', 71.0), ('early return', 39.0), ('loop exit', 9.0), ('negative return', 96.0), ('noreturn call', 100.0)]
    old = probe.hints(cur, pool, 84, 89); new = probe.hints(cur, pool, 84, 89, kinds=K)
    assert any(how == 'add negative return 96%' for v, how, c in old) and not any('loop exit' in [n for n, p in c] for v, how, c in new), (old, new)     # DS of all three is 85 %; the loop exit decides alone: still 9 %
    new = probe.hints(cur, pool, 60, 80, kinds=K); assert (71.0, 'remove loop exit 9%', [('call', 71.0)]) in new, new
    assert probe.combo_text([('call', 71.0), ('loop exit', 9.0)], K) == 'first match: loop exit 9% (not used: call 71%)' and probe.combo_text([('call', 71.0), ('early return', 39.0)], K) == 'call 71% + early return 39%'

def g15_probe_control():
    """One compile has one hit rate for every __builtin_expect in it, so a function that carries one of its own moves with the sweep
    without any marker. The control - the unchanged source at every hit rate - is run in patch mode always and with the option when
    the preprocessed CU holds a __builtin_expect; a hit rate at which the control differs from the baseline is shown in brackets
    and read nowhere: not for the best, the combinations, the verdict or the hints."""
    import sqlite3
    t = next(iter(core.TARGETS)); fn = 'f'; ctx = _ctx(); text = '\n'.join(SAMPLE); calls = []; shifted = []
    con = sqlite3.connect(':memory:'); con.execute('create table functions(target, cu, func, base, state)'); con.execute('insert into functions values(?,?,?,?,?)', (t, 'x', fn, fn, 'diff'))
    class TC:
        caps = dict(expect_prob=False, dumps={})
        def __init__(self, mode): self.mode = mode
        def expect_mode(self, T=None, cu=None): return (self.mode, None)
        def expect_own(self, T, cu): return 99.96
    def fake(job, drift):
        tt, cu, mods, fns, extra, base = job[:6]; calls.append((bool(mods), extra))
        m = re.search(r'builtin-expect-probability=(\d+)', extra); N = int(m.group(1)) if m else None
        marks = re.findall(r'__builtin_expect\(!!\((.*?)\), (\d)\)', mods.get('x.c.src', '')); d = 40
        for cond, way in marks:
            if cond != 'a == -1': continue
            pr = (N if way == '1' else 100 - N) if N is not None else (99.96 if way == '1' else 0.04)
            d = 0 if 60 <= pr <= 80 else (30 if pr < 1 else 40)
        if any(cond in shifted for cond, way in marks): d = 41                                      # (a marker that changes the code by itself: never the baseline, whatever the hit rate)
        if not marks and N is not None and (drift == 'all' or N in drift): d = 38                 # the function moves by itself at these hit rates
        return 'h', dict(match=5 + (d == 0), total=9, numgap=0, line=0, linebad=[], rows={}, funcs={fn: (64, 64, 'MATCH' if d == 0 else 'DIFF')}, fdiff={fn: (64, 64, d)})
    keep = (probe.db, search.resolve, core.base_dir, search.read_src, search.make_ctx, core.tc, search.evaluate, search.pool, probe.predicted, probe.foreign_expect)
    def go(mode, drift=(), seen=None, **kw):
        L = []; calls.clear(); probe.POOL[(t, 'x')] = [('call', 71.0), ('call', 29.0), ('early return', 39.0)]; probe.foreign_expect = lambda *a: seen
        core.tc = lambda _t: TC(mode); search.evaluate = lambda job: fake(job, drift); search.pool = lambda jobs, J: [fake(j, drift) for j in jobs]
        return probe.run(t, fn, J=1, natural=False, save=False, out=L.append, **kw), '\n'.join(L)
    try:
        probe.db = lambda: con; search.resolve = lambda _t, f: f; core.base_dir = lambda _t: '/nonexistent/base'; search.read_src = lambda _t, d=None: {'x.c.src': text}; search.make_ctx = lambda _t, f, files: ctx
        probe.predicted = lambda *a: {4: [dict(bb=2, comb=20.7, heur=[('early return', 39.0), ('call', 29.0)])]}
        # the option itself, a CU without any __builtin_expect: no control, as before
        r, txt = go('param', seen={}); assert 'control' not in r and 'unstable' not in r and r['best']['ok'] and r['verdict'] == 'probability-cause' and not any(not m_ and x for m_, x in calls), r.get('control')
        assert all(e['reference'] for e in r['branches']) and r['marker_changes'] == [] and r['best']['reference'] and '! marker' not in txt and 'statement' not in r['best']            # the baseline comes back with every marker; nothing is measured again unless asked (verify)
        shifted.append('a > 3'); r2, txt2 = go('param', seen={}); shifted.clear(); k_ = next(e['k'] for e in r2['branches'] if e['cond'] == 'a > 3')
        assert r2['marker_changes'] == [k_] and [e['k'] for e in r2['branches'] if not e['reference']] == [k_] and r2['best']['ok'] and r2['best']['reference'], (r2['marker_changes'], [(e['k'], e['cond'], e['reference']) for e in r2['branches']])
        assert '! marker: with the marker on #%d the function is the baseline at no setting of the sweep' % k_ in txt2 and '`recoder isolate %s f --grid` measures a branch with a statement marker' % t in txt2 and txt2.count('! marker: the baseline comes back at no setting') == 1, txt2
        r, txt = go('param', seen=None); assert 'control' not in r and r['best']['ok']                                 # (a CU that cannot be preprocessed: nothing is known, nothing is added)
        # the option itself, the CU holds a __builtin_expect: the control is compiled; it is stable - nothing changes
        r, txt = go('param', seen={'stdio.h': 7}); assert set(r['control']) == {str(N) for N in C.probe_probs} and 'unstable' not in r and '! control' not in txt and r['best']['ok'] and r['hints'], txt
        assert sum(1 for m_, x in calls if not m_ and x) == len(C.probe_probs)
        # the control moves exactly where the marked branch would match: those columns are shown in brackets and not read
        r, txt = go('param', drift=(65, 75), seen={'stdio.h': 7, 'basic_string.h': 3}); e = r['branches'][0]
        assert r['unstable'] == [65, 75] and r['foreign_expect'] == {'stdio.h': 7, 'basic_string.h': 3} and r['control']['65'] == dict(ok=False, diff=38), (r.get('unstable'), r.get('control'))
        assert e['cells']['65'] == dict(ok=True, diff=0, cu=6, dir=1, N=65, unstable=True) and 'unstable' not in e['cells']['55'] and not r['best']['ok'] and r['verdict'] == 'not-probability', (e['cells']['65'], r['best'], r['verdict'])
        assert '! control: without any marker the function changes with the hit rate (65:38 75:38)' in txt and '(65:M)' in txt and '(75:M)' in txt and ' 55:40' in txt and 'Hit rates that count: %s' % ', '.join(str(N) for N in C.probe_probs if N not in (65, 75)) in txt, txt
        assert '__builtin_expect in what this CU compiles: stdio.h x7, basic_string.h x3' in txt and 'the control is unstable at 65, 75' in txt.split('verdict:')[1] and 'fine sweep' not in txt, txt
        assert not any('=%d' % N in x for m_, x in calls for N in range(56, 65) if m_)                                # no hit rate between the swept ones is added
        # every hit rate of the option moves: nothing can be read
        r, txt = go('param', drift='all', seen={'stdio.h': 7}); assert r['verdict'] == 'control-unstable' and r['best'] is None and r['unstable'] == list(C.probe_probs) and 'verdict: undecided' in txt and 'Hit rates that count: none' in txt, (r['verdict'], txt)
        # a compiler without the option: the control is always run; with every swept hit rate unstable the compiler's own setting is what is left
        r, txt = go('patch', drift='all'); e = r['branches'][0]
        assert r['unstable'] == list(C.probe_probs) and r['best'] == dict(r['best'], ok=False, diff=30, N=None, dir=0, p=[0]) and r['verdict'] == 'probability-partial' and r['hints'] is None, (r['best'], r['verdict'])
        assert "Hit rates that count: the compiler's own setting (p = 0 / 100)" in txt and '0:30 (1:40)' in txt and '(99:40) 100:40' in txt and 'read from the hit rates own only' in txt and 'hints: none - the control is unstable at every swept hit rate' in txt, txt
        r, txt = go('patch', drift=(90,)); assert r['unstable'] == [90] and r['best']['ok'] and r['verdict'] == 'probability-cause' and min(r['best']['p']) >= 60 and '(90:' in txt and r['hints'], (r['best'], txt)
    finally: probe.db, search.resolve, core.base_dir, search.read_src, search.make_ctx, core.tc, search.evaluate, search.pool, probe.predicted, probe.foreign_expect = keep; probe.POOL.pop((t, 'x'), None)

def i13_variants_rows_keep_and_names():
    """recoder variants after its first round of use: the row measure is that of the apply path (a multiset of line, discriminator and
    statement flag), the names of a specification are read in upper case only, --keep leaves the dumps and the output of the
    compiler with the object and notes what an object was compiled from, DUMP / --dump gives options to every compile."""
    from .. import variants as V
    d_ = _tmp('var2_')
    try:
        # names: a Python file is full of names of its own - only the exact upper-case ones are the specification
        open(d_ + '/s.py', 'w').write("base = 'codec'\nfile = 3\nfuncs = None; cu = 5; encoding = 1; dump = 2; variants = 7\nFILE = base + '.c'\nDUMP = ' -fdump-tree-optimized '\nVARIANTS = {'a': [('x', 'y')]}\n")
        s = V.load_spec(d_ + '/s.py'); assert (s['file'], s['base'], s['funcs'], s['cus'], s['encoding'], s['dump']) == ('codec.c', [], [], [], None, '-fdump-tree-optimized'), s
        json.dump(dict(file='a.c', base=[['p', 'q']], variants={'v': [['x', 'y']]}, funcs='f', cu=['c1'], dump='-fopt-info'), open(d_ + '/s.json', 'w'))
        j = V.load_spec(d_ + '/s.json'); assert (j['file'], len(j['base']), j['funcs'], j['cus'], j['dump']) == ('a.c', 1, ['f'], ['c1'], '-fopt-info'), j                  # JSON: lower case too
        for txt, why in (("FILE = 'f'\nvariants = {'a': [('x', 'y')]}\n", 'read in upper case'), ("FILE = 'f'\nBASE = 'codec'\nVARIANTS = {}\n", 'BASE is a list of edits'), ("FILE = 3\nVARIANTS = {}\n", 'FILE is a text'),
                         ("VARIANTS = 'x'\n", 'VARIANTS is a dict'), ("FILE = 'f'\nDUMP = ['-fdump']\nVARIANTS = {}\n", 'DUMP is a text')):
            open(d_ + '/bad.py', 'w').write(txt)
            try: V.load_spec(d_ + '/bad.py'); raise AssertionError('accepted: %r' % txt)
            except V.SpecError as e: assert why in str(e), (why, str(e))
        # the measure: rows as a multiset
        A = {'5': 3, '7/d1': 1, 'a.h:2!': 1, '9': 1}; B = {'5': 1, '7/d2': 1, '9': 1}
        assert core.bag_less(A, B) == ['5 x2', '7/d1', 'a.h:2!'] and core.bag_less(B, A) == ['7/d2'] and core.bag_dist(A, B) == 5 and core.rowkey('a.h:12/d3!') == ('a.h', 12, 'a.h:12/d3!') and search._rowkey is core.rowkey
        res = lambda dist, dig, bag, miss, sur, rows=None: dict(funcs=dict(f=(48, 56, 'DIFF'), g=(8, 8, 'MATCH')), fdiff=dict(f=(48, 56, 9, 7, 2, 0)), rows=rows or {},
                                                                 rowsig=dict(f=[6, dist, dig], g=[2, 0, 'gg']), rowbag=dict(f=dict(bag=bag, missing=miss, surplus=sur)))
        b = res(0, 'd0', {'5': 2, '7/d1': 1}, [], []); r = res(2, 'd1', {'5': 2, '7/d2': 1}, ['7/d1'], ['7/d2'])              # the same lines, another discriminator
        cb, cr = V._cell(b, 'f'), V._cell(r, 'f')
        assert (cb['rows'], cb['lines'], cb['nrows']) == (0, 0, 6) and (cr['rows'], cr['lines'], cr['rows_missing'], cr['rows_surplus']) == (2, 0, ['7/d1'], ['7/d2']) and cr['_dig'] == 'd1' and cr['_bag'] == {'5': 2, '7/d2': 1}, (cb, cr)
        assert V._rowdist(b) == 0 and V._rowdist(r) == 2 and V._rowchg(b, r, dict(f='f', g='g')) == ['f'] and V._rowchg(b, b, dict(f='f', g='g')) == [] and V._rowchg(dict(funcs={}), r, {}) is None
        old = dict(funcs=dict(f=(48, 56, 'DIFF')), fdiff={}, rows=dict(f=[1, 2, ['77'], ['78', '79']])); co = V._cell(old, 'f')
        assert (co['rows'], co['lines'], co['lost'], co['surplus']) == (3, 3, ['77'], ['78', '79']) and 'nrows' not in co and V._rowdist(old) == 3              # a result without row lists: the lines that have code
        src = inspect.getsource(V.run); assert "R[cu]['rowsig'].items()" in src and 'rowchg or' in src and "kept(BASE_DIR, cu)" in src and V.BASE_DIR == '_base' and not re.match(r'^[A-Za-z0-9]', V.BASE_DIR)
        # the table: --rows names the rows; a rows-only variant says where the rows changed
        c = lambda st, rows, miss=(), sur=(), lost=(), new=(), ch=False: dict(state=st, osize=48, rsize=48, dist=3, d=3, bt=0, pool=0, rows=rows, lines=0, nrows=6, rows_missing=list(miss), rows_surplus=list(sur), rows_lost=list(lost), rows_new=list(new), rows_changed=ch)
        R = dict(target='zz', cus=['codec'], watched=['f'], jobs=4, kept='/k', kept_base='/k/_base', counts={'rows-only': 2, 'no-change': 1},
                 base=dict(cu=dict(codec=[6, 11]), funcs=dict(f=c('DIFF', 0)), line=0, rowdist=3),
                 variants=[dict(name='disc', judge='rows-only', cu=dict(codec=[6, 11]), dcu=0, funcs=dict(f=c('DIFF', 2, ['58/d1'], ['58/d2'], ['58/d1'], ['58/d2'], True)), other=[], drows=2, dline=0, ddist=0, rowchg=['f']),
                           dict(name='moved', judge='rows-only', cu=dict(codec=[6, 11]), dcu=0, funcs=dict(f=c('DIFF', 0, ch=True)), other=[], drows=0, dline=0, ddist=0, rowchg=['f', 'g', 'h', 'k']),
                           dict(name='noop', judge='no-change', cu=dict(codec=[6, 11]), dcu=0, funcs=dict(f=c('DIFF', 0)), other=[], drows=0, dline=0, ddist=0, rowchg=[])])
        keep = core.TARGETS.get('zz'); core.TARGETS['zz'] = dict(cxxnames=False)
        try: T = V.table(R); Tr = V.table(R, rows=True)
        finally:
            if keep is None: core.TARGETS.pop('zz', None)
            else: core.TARGETS['zz'] = keep
        assert T[2].split() == 'disc rows-only cu 6/11 f DIFF d3 bt0 48/48 rows 2 rows +2 line +0 (rows changed in f)'.split() and T[3].endswith('rows +0 line +0 (rows changed in f, g, h +1)'), T[2:4]
        assert T[-1] == 'rows-only 2 / no-change 1  (4 job(s), variants kept in /k (the current sources: _base/))' and len(T) == 6, T
        assert Tr[2] == '      f rows 0: the rows of the original, each as often (6)' and Tr[4] == '      f rows 2: the original has more of 58/d1; the rebuild has more of 58/d2   | against the baseline: lost 58/d1, new 58/d2', Tr
        assert Tr[6].endswith('| against the baseline: the same rows in another order or at other offsets') and len(Tr) == 9 and Tr[7].split()[:2] == ['noop', 'no-change'], Tr
        # the command line: a value of --dump that starts with a dash
        ap, a = cli.parse_command(['variants', 'tgt', 's.py', '--dump', '-fdump-tree-optimized -fdump-rtl-expand', '--rows', '--keep', 'D']); assert (a.dump, a.rows, a.keep) == ('-fdump-tree-optimized -fdump-rtl-expand', True, 'D')
        ap, a = cli.parse_command(['variants', 'tgt', 's.py']); assert a.dump is None and a.rows is False
        # --keep: the object, what the compiler wrote next to it, what it said - and the note of what the object was compiled from
        t = next(iter(core.TARGETS)); tc = core.tc(t); had = getattr(tc, 'last_output', None); w = d_ + '/w'; os.makedirs(w + '/out'); k = d_ + '/keep/v1/cu.o'
        wr = lambda p, s='x': open(p, 'w').write(s)
        wr(w + '/out/cu.o', 'OBJ1'); wr(w + '/out/cu.c.123t.optimized'); wr(w + '/out/other.o'); wr(w + '/cu.c.150r.expand'); wr(w + '/notes.txt'); os.link(w + '/notes.txt', w + '/x.c.001t.tu')
        try:
            tc.last_output = 'cu.c:3: note: something\n'
            assert not search.kept_is(k, 'h1') and search.keep_products(t, w, w + '/out/cu.o', None, k, 'h1') == ['cu.c.123t.optimized', 'cu.c.150r.expand']
            assert sorted(os.listdir(d_ + '/keep/v1')) == ['.cu.o.key', '.cu.o.key.files', 'cu.c.123t.optimized', 'cu.c.150r.expand', 'cu.log', 'cu.o'] and open(d_ + '/keep/v1/cu.log').read() == 'cu.c:3: note: something\n'
            assert search.kept_is(k, 'h1') and not search.kept_is(k, 'h2')                                               # the same name, another variant: compiled again
            os.unlink(w + '/out/cu.c.123t.optimized'); os.unlink(w + '/cu.c.150r.expand'); wr(w + '/out/cu.o', 'OBJ2'); wr(w + '/out/cu.c.200r.ira'); tc.last_output = ''
            assert search.keep_products(t, w, w + '/out/cu.o', None, k, 'h2') == ['cu.c.200r.ira'] and sorted(os.listdir(d_ + '/keep/v1')) == ['.cu.o.key', '.cu.o.key.files', 'cu.c.200r.ira', 'cu.o'] and open(k).read() == 'OBJ2'
            os.unlink(w + '/out/cu.o'); tc.last_output = ''
            search.keep_products(t, w, None, 'cc: x.c:1: error: boom', k, 'h3'); assert sorted(os.listdir(d_ + '/keep/v1')) == ['.cu.o.key', '.cu.o.key.files', 'cu.c.200r.ira', 'cu.log'] and 'boom' in open(d_ + '/keep/v1/cu.log').read()
            assert not search.kept_is(k, 'h3')                                                                          # (no object: nothing is kept as compiled)
        finally:
            if had is None: tc.__dict__.pop('last_output', None)
            else: tc.last_output = had
        src = inspect.getsource(search.evaluate); assert 'kept_is(keep, h)' in src and 'keep_products(t, w, o, e, keep, h)' in src and 'rowsig=cod' in src and "'rowsig' in r" in src
    finally: shutil.rmtree(d_, ignore_errors=True)

def i14_cmp_names():
    """recoder cmp: the build unit by its name, its label or the file name of its original; a CU name that one unit alone has stands
    for the unit and the CU; a function by its name in the source. A name that is none of these ends with the forms to write."""
    from .. import status
    syms = ['_Z9dev_writejPPcPv', '_ZN6Parser9next_itemEv', '_ZN6Parser4peekEv', '_ZN5Lexer4peekEv', 'main', 'fold.part.3']
    N = lambda *n: cli._cmp_names('zz', syms, list(n))
    assert N('dev_write') == ['_Z9dev_writejPPcPv'] and N('Parser::next_item') == ['_ZN6Parser9next_itemEv'] and N('next_item') == ['_ZN6Parser9next_itemEv'] and N('peek') == ['_ZN6Parser4peekEv', '_ZN5Lexer4peekEv']
    assert N('main', 'fold', 'fold.part.3', '_Z9dev_writejPPcPv', 'nope') == ['main', 'fold.part.3', 'fold.part.3', '_Z9dev_writejPPcPv', 'nope']        # (a piece the compiler split off answers to the name of its function)
    U = [dict(name='alpha', label='alpha.lib', prod=[['alpha.lib', 'out/alpha.lib']], objs=None), dict(name='beta', label='BETA R1', prod=[['beta.bin', 'out/beta.bin']], objs=None),
         dict(name='beta_old', label='BETA R0', prod=[['beta.bin', 'old/beta.bin']], objs=None)]
    keep = (status.TARGETS, status.BYNAME, dict(core.TARGETS))
    try:
        status.TARGETS = U; status.BYNAME = {u['name']: u for u in U}
        core.TARGETS.update(alpha=dict(cus=dict(main='m.c', io='io.c')), beta=dict(cus=dict(main='m.c', net='n.c')), gamma=dict(cus=dict(x='x.c')))
        assert cli._cmp_unit('alpha', None) == ('alpha', None) and cli._cmp_unit('alpha.lib', ['io']) == ('alpha', ['io']) and cli._cmp_unit('beta r1', None) == ('beta', None)
        assert cli._cmp_unit('io', None) == ('alpha', ['io']) and cli._cmp_unit('net.o', ['main']) == ('beta', ['main', 'net']) and cli._cmp_unit('gamma', None) == (None, None) and cli._cmp_unit('some/dir/x.elf', None) == (None, None)
        for name, why in (('main', 'main is a CU of the build units alpha, beta - say which one: recoder cmp <unit> --cu main'), ('beta.bin', 'names several build units (beta, beta_old)'),
                          ('alhpa', 'is no build unit, no CU of one and no file. Forms: recoder cmp <unit> [--cu <CU>] [function...]'), ('alhpa', 'Units: alpha')):
            try: cli._cmp_unit(name, None); raise AssertionError('accepted: %s' % name)
            except SystemExit as e: assert why in str(e), (why, str(e))
    finally:
        status.TARGETS, status.BYNAME = keep[:2]; core.TARGETS.clear(); core.TARGETS.update(keep[2])
    a = cli.build_parser().parse_args(['cmp', 'unit', 'f', 'g', '--cu', 'a', '--cu', 'b', '-d']); assert (a.orig, a.obj, a.funcs, a.cu, a.d) == ('unit', 'f', ['g'], ['a', 'b'], True)

TS_C = '''#include "util.h"
static int helper(int v) { return v + 1; }
int scale(int n, unsigned int k)
{
\tint r = 0, *p = &r, lim;
\tstatic long calls;
\tunsigned int i, len;
\tchar buf[8];
\tfor (int j = 0; j < n; j++) r += (int)k + (unsigned)j;
\tlen = sizeof(int) + va_arg(ap, int);   /* int in a comment */
\tlong double x; short s; int *q; const char *msg = "int here";
\tint first = helper(n), second = 2;
\tsize_t sz = 0; u32 w = 0;
\tuse(&lim);
\treturn r;
}
int other(int a)
{
\tint i;
\treturn a;
}
int third(int a)
{
\tint i;
\treturn a + 1;
}
'''
TS_H = 'extern int scale(int n, unsigned int k);\nint other(int a);\n'
TS_O = 'static int scale(int a, unsigned int b) { return a; }\nint use_it(void) { return scale(1, 2); }\n'
TS_CPP = '#include "app.h"\nint App::run(int n)\n{\n\tunsigned int u = n;\n\tint t = 0;\n\ttake(&t);\n\treturn static_cast<int>(u) + t;\n}\n'
TS_HPP = 'class Other {\n\tint run(int n);\n};\nclass App {\npublic:\n\tint run(int n);\n\tint stop();\n};\n'

def i15_type_sweep():
    """recoder variants --types: one variant per declaration site and alternative type of the same width - the return type with its
    prototypes, parameters in C (not in C++), locals, for-declarations, casts and va_arg; pointers, sizeof and other widths are left
    alone; a line of several variables is split on its line; the edits are unique whole lines taken byte for byte."""
    from .. import variants as V, typesweep as TS
    assert TS.classify('unsigned  int', {}) == 'u' and TS.classify('long unsigned', {}) == 'ul' and TS.classify('signed', {}) == 'i' and TS.classify('long long int', {}) == 'll'
    assert TS.classify('unsigned char', {}) is None and TS.classify('short int', {}) is None and TS.classify('size_t', TS.ALIAS['ilp32']) == 'u' and TS.classify('size_t', TS.ALIAS['lp64']) == 'ul'
    A = TS.alternatives
    assert A('i') == ['l', 'u'] and A('u') == ['ul', 'i'] and A('l') == ['i', 'ul'] and A('ul') == ['u', 'l'] and A('ll') == ['ull'] and A('i', to='all') == ['l', 'u', 'ul']
    assert A('i', to='width') == ['l'] and A('i', to='sign') == ['u'] and A('i', 'lp64') == ['u'] and A('l', 'lp64') == ['ll', 'ul'] and A('ull', 'lp64', 'width') == ['ul']
    bl = ['@12', '#define X int', '\tint a; /* int b; */ char *s = "int c"; // int d', '/* open', 'int e; */ int f;']; b = TS.blank(bl)
    assert [len(x) for x in b] == [len(x) for x in bl] and b[2].count('int') == 1 and b[4].strip() == 'int f;' and not b[0].strip() and not b[1].strip() and not b[3].strip(), b
    keep = core.TARGETS.get('zz'); core.TARGETS['zz'] = dict(cxxnames=True, cus={'codec': 'src/codec.c', 'other': 'src/other.c', 'app': 'app.cpp'})
    try:
        F = {'codec.c.src': TS_C, 'util.h.src': TS_H, 'other.c.src': TS_O, 'app.cpp.src': TS_CPP, 'app.h.src': TS_HPP}
        sw = TS.sweep('zz', ['scale'], F=F, mdl='ilp32', alias={'u32': 'unsigned int'}); v = {n: (e, m) for n, e, m in sw['variants']}; names = list(v)
        ap = lambda n: V.apply_edits(F, [V._edit(e, None, 't') for e in v[n][0]])
        # the return type: definition and prototype together; the static function of the same name in another source is not touched
        G, err = ap('scale.ret.long'); assert err is None and 'long scale(int n, unsigned int k)\n{' in G['codec.c.src'] and G['util.h.src'].startswith('extern long scale(int n, unsigned int k);') and G['other.c.src'] == TS_O, (err, G and G['util.h.src'])
        G, err = ap('scale.ret.uint'); assert err is None and G['codec.c.src'].count('unsigned int scale(') == 1 and 'extern unsigned int scale(' in G['util.h.src'] and v['scale.ret.uint'][1]['flip'] and not v['scale.ret.long'][1]['flip']
        # parameters (a C source): by name, in the definition and the prototype
        G, err = ap('scale.arg.n.long'); assert err is None and 'int scale(long n, unsigned int k)' in G['codec.c.src'] and 'scale(long n, unsigned int k);' in G['util.h.src'], G['util.h.src']
        G, err = ap('scale.arg.k.int'); assert err is None and 'int scale(int n, int k)\n' in G['codec.c.src'] and 'extern int scale(int n, int k);' in G['util.h.src']
        # locals: the pointer and the variable whose type others fix are left alone; the line is split variable by variable and keeps its number
        assert 'scale.L5.all.long' not in v and 'scale.L5.p.long' not in v and 'scale.L5.r.long' in v and 'scale.L5.lim.long' in v, [n for n in names if '.L5.' in n]
        G, err = ap('scale.L5.r.long'); assert err is None and '\tlong r = 0; int *p = &r, lim;\n' in G['codec.c.src'] and G['codec.c.src'].count('\n') == TS_C.count('\n')
        G, err = ap('scale.L5.lim.uint'); assert err is None and '\tint r = 0, *p = &r; unsigned int lim;\n' in G['codec.c.src']
        G, err = ap('scale.L6.calls.int'); assert err is None and '\tstatic int calls;' in G['codec.c.src'] and v['scale.L6.calls.int'][1]['kind'] == 'static'
        G, err = ap('scale.L7.all.int'); assert err is None and '\tint i, len;' in G['codec.c.src']
        G, err = ap('scale.L7.len.ulong'); assert err is None and '\tunsigned int i; unsigned long len;\n' in G['codec.c.src']
        G, err = ap('scale.L9.j.uint'); assert err is None and 'for (unsigned int j = 0; j < n; j++)' in G['codec.c.src'] and v['scale.L9.j.uint'][1]['kind'] == 'for'
        # casts and va_arg - not sizeof, not what stands in a comment or a string; no char / short / long double; a typedef that is known or named
        casts = sorted(n for n in names if 'cast_c' in n or 'va_arg_c' in n)
        assert [n.split('.')[1] for n in casts] == ['L10'] * 2 + ['L9'] * 4 and all('va_arg_c' in n for n in casts[:2]), casts
        G, err = ap('scale.L10.va_arg_c33.long'); assert err is None and 'sizeof(int) + va_arg(ap, long);   /* int in a comment */' in G['codec.c.src'], G['codec.c.src'].split('\n')[9]
        assert not [n for n in names if '.L11.' in n] and not [n for n in names if '.L8.' in n], [n for n in names if '.L11.' in n or '.L8.' in n]
        G, err = ap('scale.L12.second.long'); assert err is None and '\tint first = helper(n); long second = 2;' in G['codec.c.src']
        G, err = ap('scale.L13.sz.int'); assert err is None and '\tint sz = 0; u32 w = 0;' in G['codec.c.src']
        G, err = ap('scale.L13.w.ulong'); assert err is None and '\tsize_t sz = 0; unsigned long w = 0;' in G['codec.c.src'] and 'scale.L13.w.ulong' not in {n for n, e, m in TS.sweep('zz', ['scale'], F=F, mdl='ilp32')['variants']}
        assert sw['funcs']['scale']['first'] == 3 and sw['funcs']['scale']['last'] == 16 and sw['funcs']['scale']['variants'] == len(names) and all(e['raw'] and e['count'] == 1 for n in names for e in v[n][0])
        # the same line in two functions: the edit takes neighbours until it is unique; every edit fits the sources it was made from
        s2 = TS.sweep('zz', ['third'], F=F, mdl='ilp32', kinds=['local'], to='width'); (n2, e2, m2), = s2['variants']
        assert n2 == 'third.L24.i.long' and e2[0]['old'].count('\n') >= 1 and F['codec.c.src'].count(e2[0]['old']) == 1 and m2['line'] == 24, (n2, e2)
        for n in names: assert ap(n)[1] is None, (n, ap(n)[1])
        # options: kinds, to, the data model; a function that is not there
        assert {n.split('.')[1] for n, e, m in TS.sweep('zz', ['scale'], F=F, mdl='ilp32', kinds=['ret'])['variants']} == {'ret'}
        assert all(m['flip'] for n, e, m in TS.sweep('zz', ['scale'], F=F, mdl='ilp32', to='sign')['variants']) and not any(m['flip'] for n, e, m in TS.sweep('zz', ['scale'], F=F, mdl='ilp32', to='width')['variants'])
        l64 = {n for n, e, m in TS.sweep('zz', ['scale'], F=F, mdl='lp64')['variants']}; assert 'scale.ret.uint' in l64 and 'scale.ret.long' not in l64 and 'scale.L6.calls.llong' in l64, sorted(l64)[:8]
        for bad, why in ((dict(kinds=['locals']), '--kinds'), (dict(to='wide'), '--to'), (dict(alias={'x': 'char'}), '--alias')):
            try: TS.sweep('zz', ['scale'], F=F, mdl='ilp32', **bad); raise AssertionError('accepted %r' % (bad,))
            except TS.SweepError as e: assert why in str(e), e
        try: TS.sweep('zz', ['nowhere'], F=F, mdl='ilp32'); raise AssertionError('found nowhere')
        except TS.SweepError as e: assert 'no definition of nowhere' in str(e)
        so = TS.sweep('zz', ['other.c:scale'], F=F, mdl='ilp32', kinds=['ret'], to='width'); (n4, e4, m4), = so['variants']      # `file:function`: the static function of that file (its own file only)
        assert n4 == 'scale.ret.long' and [e['file'] for e in e4] == ['other.c.src'] and e4[0]['new'].startswith('static long scale(int a, unsigned int b)'), (n4, e4)
        try: TS.sweep('zz', ['other.c:third'], F=F, mdl='ilp32'); raise AssertionError('found third in other.c')
        except TS.SweepError as e: assert 'no definition of third in other.c.src' in str(e)
        # C++: the return type with the declaration in its own class only; no parameter variants (the symbol name has them); &t is left alone; the cast in <>
        sc = TS.sweep('zz', ['App::run'], F=F, mdl='ilp32'); vc = {n: (e, m) for n, e, m in sc['variants']}
        G, err = V.apply_edits(F, [V._edit(e, None, 't') for e in vc['App.run.ret.long'][0]])
        assert err is None and 'long App::run(int n)' in G['app.cpp.src'] and G['app.h.src'] == TS_HPP.replace('public:\n\tint run', 'public:\n\tlong run'), G['app.h.src']
        assert not [n for n in vc if '.arg.' in n] and any('part of the symbol name in C++' in x for x in sc['notes']) and any('t left alone' in x and '&x' in x for x in sc['notes']), sc['notes']
        assert 'App.run.L4.u.int' in vc and not [n for n in vc if '.L5.' in n] and [n for n in vc if 'cast_c' in n] == ['App.run.L7.cast_c21.long', 'App.run.L7.cast_c21.uint'], sorted(vc)
        # CRLF sources stay CRLF; --emit writes a specification that loads to the same edits; --with takes a variant into BASE and sweeps again on top of it
        Fc = {'codec.c.src': TS_C.replace('\n', '\r\n'), 'util.h.src': TS_H}
        (n3, e3, m3), = [x for x in TS.sweep('zz', ['third'], F=Fc, mdl='ilp32', kinds=['local'], to='width')['variants']]
        G, err = V.apply_edits(Fc, [V._edit(e, None, 't') for e in e3]); assert err is None and G['codec.c.src'] == Fc['codec.c.src'].replace('\tint i;\r\n\treturn a + 1;', '\tlong i;\r\n\treturn a + 1;')
        d_ = _tmp('ts_')
        try:
            spec = V.empty_spec(); rs = V.read_sources; V.read_sources = lambda t, srcdir=None: dict(F)
            try:
                sw2 = V.with_types('zz', spec, ['third', 'other'], to='width'); assert [n for n, e, x in spec['variants']] == ['third.ret.long', 'third.arg.a.long', 'third.L24.i.long', 'other.ret.long', 'other.arg.a.long', 'other.L19.i.long'], spec['variants']
                assert spec['meta']['third.L24.i.long']['was'] == 'int i;' and spec['meta']['third.L24.i.long']['now'] == 'long i;' and any(x.startswith('type variants (') for x in spec['notes'])
                TS.emit(d_ + '/emitted.py', 'zz', spec, sw2); L = V.load_spec(d_ + '/emitted.py'); assert L['variants'] == spec['variants'] and L['base'] == [], L['variants'][:1]
                sp2 = V.empty_spec(); V.with_types('zz', sp2, ['third'], to='both', take=['third.L24.i.long'])
                assert len(sp2['base']) == 1 and sp2['base'][0]['new'].count('long i;') == 1 and 'third.L24.i.long' not in [n for n, e, x in sp2['variants']] and {'third.L24.i.int', 'third.L24.i.ulong'} <= {n for n, e, x in sp2['variants']}
                B0, err = V.apply_edits(F, sp2['base']); assert err is None
                for n, e, x in sp2['variants']: assert V.apply_edits(B0, e)[1] is None, n              # (made from the text with BASE applied)
                try: V.with_types('zz', V.empty_spec(), ['third'], take=['third.nope']); raise AssertionError('took a variant that is not there')
                except V.SpecError as e: assert '--with: no variant third.nope' in str(e)
            finally: V.read_sources = rs
        finally: shutil.rmtree(d_, ignore_errors=True)
    finally:
        if keep is None: core.TARGETS.pop('zz', None)
        else: core.TARGETS['zz'] = keep

class _SBody:
    """A function body as signs.sig reads it: code bytes, items, relocations by offset, the symbols of its object."""
    def __init__(self, words, rel=None, syms=()):
        import struct
        self.d = b''.join(struct.pack('<I', w) for w in words); self.start = 0x1000; self.size = len(self.d); self.items = [(4 * i, 4, 'A', None) for i in range(len(words))]
        self.rel = rel or {}
        class O: pass
        self.o = O(); self.o.syms = list(syms); self.o.rel = True

def _pool_job(job):
    """A job for search.pool: 'die' kills its worker every time, 'once:<file>' the first time only (the file remembers)."""
    import signal
    if job == 'die': os.kill(os.getpid(), signal.SIGKILL)
    if isinstance(job, str) and job.startswith('once:'):
        p = job[5:]
        if not os.path.exists(p): open(p, 'w').close(); os.kill(os.getpid(), signal.SIGKILL)
    return job, dict(done=job)

def i16_signs_verdicts_and_a_pool_that_survives():
    """variants: the sign-sensitive instructions of a function as a multiset (a variant that drops a signed compare is a suspect, not
    better), the size distance (mixed), what the compiler says about options, a worker that is killed costs its own job only, a
    .bss of a gigabyte is not memory, an object loaded before a fork is opened again, and the names of a specification."""
    from .. import variants as V, signs, fcmp
    # ---- the multiset: conditions by class, shifts as instruction and operand, extensions, conversions, divisions, helper calls by one name
    if signs.HAVE:
        W = [0xba000000, 0xa3a00001, 0x8a000000, 0x3a000000, 0x4a000000, 0xe1a00141, 0xe1a00121, 0xe08101c2, 0xe1d100f0, 0xe6bf0071, 0xe6ef0071,
             0xeebd0bc0, 0xeeb80b40, 0xe710f211, 0xe730f211, 0xe0c10392, 0xebfffffe, 0xebfffffe, 0xebfffffe, 0xe1a00000]
        syms = [('__aeabi_uidiv',), ('__divsi3',), ('memcpy',)]; rel = {64: (28, 0, None), 68: (28, 1, None), 72: (28, 2, None)}
        s = signs.sig(_SBody(W, rel, syms))
        assert s == {'cc.s': 2, 'cc.u': 2, 'cc.n': 1, 'asr': 2, 'lsr': 1, 'ldrsh': 1, 'sxth': 1, 'uxtb': 1, 'vcvt.s32.f64': 1, 'vcvt.f64.u32': 1, 'sdiv': 1, 'udiv': 1, 'smull': 1,
                     'call:__aeabi_uidiv': 1, 'call:__aeabi_idiv': 1}, s                      # (__divsi3 is __aeabi_idiv; memcpy is no helper)
        t = dict(s); t['cc.s'] = 1; t['cc.u'] = 3
        assert signs.dist(s, s) == 0 and signs.dist(s, t) == 2 and signs.delta(s, t) == {'cc.s': [2, 1], 'cc.u': [2, 3]} and signs.dist(None, s) is None
        assert 'something signed here is unsigned there' in signs.hint(t, s) and 'something unsigned here is signed there' in signs.hint(s, t) and signs.hint(s, s) == ''
    # ---- the verdict: closer in lines and further in signs = suspect; closer and further in size = mixed
    v = V.verdict
    assert v(True, False, 0, False, 0) == 'no-change' and v(True, True, 0, False, 0) == 'rows-only' and v(False, False, -1, False, -5) == 'worse' and v(False, False, 1, True, -5, True, True) == 'match'
    assert v(False, False, 1, False, 0) == 'illusory' and v(False, False, 0, False, -3) == 'better' and v(False, False, 0, False, -3, False, True) == 'mixed' and v(False, False, 0, False, -3, True, True) == 'suspect'
    assert v(False, False, 0, False, 3, True, True) == 'worse' and v(False, False, 0, False, 0, True) == 'same' and V.RANK['better'] < V.RANK['mixed'] < V.RANK['suspect'] < V.RANK['same']
    c = lambda st, d, bt, o, r, sign=None, **kw: dict(dict(state=st, osize=o, rsize=r, dist=d + bt, d=d, bt=bt, pool=0, rows=0), **({} if sign is None else dict(sign=sign)), **kw)
    fx = lambda r: dict(funcs={'f': [r['osize'], r['rsize'], r['state']]}, fdiff={'f': [r['osize'], r['rsize'], r['dist'], r['d'], r['bt'], 0]}, signs=r.get('_s'))
    cell = V._cell(dict(funcs={'f': [100, 108, 'DIFF']}, fdiff={'f': [100, 108, 30, 28, 2, 0]}, signs={'f': [{'cc.s': 3, 'cc.u': 1}, {'cc.s': 2, 'cc.u': 2}]}), 'f')
    assert cell['sign'] == 2 and cell['signs'] == {'cc.s': [3, 2], 'cc.u': [1, 2]} and V._gap(cell) == 8 and V._cell(dict(funcs={'f': [100, 100, 'MATCH']}, signs={'f': [{'cc.s': 3}, {'cc.s': 3}]}), 'f')['sign'] == 0
    base = c('DIFF', 28, 2, 100, 104, 0, signs={}); bad = c('DIFF', 20, 2, 100, 112, 1, sign_delta={'cc.s': [3, 2, 3]})
    res = dict(target='zz', cus=['codec'], watched=['f'], jobs=3, kept=None, counts=dict(suspect=1, mixed=1), notes=['BASE: 1 edit(s) in codec.c.src are applied before every variant'],
               base=dict(cu=dict(codec=[6, 11]), funcs=dict(f=dict(c('DIFF', 28, 2, 100, 104, 2, signs={'cc.s': [3, 2], 'cc.u': [1, 2]}), sign_hint='the original has 1 more cc.s')), line=0, rowdist=0, optnote=["warning: ignoring unknown option 'q'"]),
               with_base=dict(name='(BASE)', judge='same', cu=dict(codec=[6, 11]), dcu=0, funcs=dict(f=c('DIFF', 28, 2, 100, 104, 2)), other=[], drows=0, dline=0, ddist=0),
               variants=[dict(name='u', judge='suspect', cu=dict(codec=[6, 11]), dcu=0, funcs=dict(f=dict(bad, sign=3)), other=[], drows=0, dline=0, ddist=-8, optnote=['error-ish: unrecognized option'],
                              types=dict(file='codec.c.src', line=7, kind='local', what='len', old='int', new='unsigned int', flip=True, was='int len;', now='unsigned int len;')),
                         dict(name='m', judge='mixed', cu=dict(codec=[6, 11]), dcu=0, funcs=dict(f=c('DIFF', 20, 2, 100, 112, 2)), other=[], drows=0, dline=0, ddist=-8)])
    keep = core.TARGETS.get('zz'); core.TARGETS['zz'] = dict(cxxnames=False)
    try: T = V.table(res); Ts = V.table(res, sort=True)
    finally:
        if keep is None: core.TARGETS.pop('zz', None)
        else: core.TARGETS['zz'] = keep
    assert T[1].endswith('f DIFF d28 bt2 100/104 sign 2') and T[2] == '      f sign 2: cc.s 3/2, cc.u 1/2 (original/rebuild)' and T[3].startswith('        -> the original has 1 more cc.s'), T[:4]
    assert T[4] == "  ! the compiler about its options: warning: ignoring unknown option 'q'" and T[5].startswith('  note: BASE: 1 edit(s)') and T[6].split()[:2] == ['(BASE)', 'same'], T[4:7]
    u = next(l for l in T if l.split()[:2] == ['u', 'suspect']); m = next(l for l in T if l.split()[:2] == ['m', 'mixed'])
    assert 'd20 bt2 100/112 (-8) size gap 4→12 sign 2→3 [cc.s 3→2 (original 3)]' in u and '! compiler: error-ish: unrecognized option' in u and '{codec.c.src:7 local len: int → unsigned int (signedness)}' in u, u
    assert 'size gap 4→12' in m and 'sign' not in m and [l.split()[0] for l in Ts[-3:-1]] == ['m', 'u'] and T[-1].startswith('mixed 1 / suspect 1'), (m, Ts[-3:])
    # ---- what a compiler that did compile said about its options
    assert search.option_notes("cc1: warning: ignoring unknown option 'q' in '-fdump-tree-optimized-q'\nfoo.c:3:1: warning: unused variable 'x'\n") == ["cc1: warning: ignoring unknown option 'q' in '-fdump-tree-optimized-q'"]
    assert search.option_notes('foo.c: In function f:\nfoo.c:3:1: warning: comparison is always false\n') == [] and len(search.option_notes('a: unrecognized command line option 1\nb: unrecognized command line option 2\nc: invalid option 3\n')) == 2
    # ---- a worker that is killed: its jobs run again; a job that always kills its worker is the only one without a result
    d_ = _tmp('pool_'); said = []
    try:
        jobs = ['a', 'once:' + d_ + '/k1', 'b', 'c', 'die', 'd', 'e']
        R = search.pool(jobs, 3, fn=_pool_job, out=said.append)
        assert [r[0] for r in R] == ['a', 'once:' + d_ + '/k1', 'b', 'c', None, 'd', 'e'] and R[4][1]['error'].startswith('worker died') and R[1][1] == dict(done=jobs[1]), R
        assert said and all('a worker process died' in x for x in said) and 'one by one' in said[-1], said
        assert [r[0] for r in search.pool(['x', 'y'], 2, fn=_pool_job, out=said.append)] == ['x', 'y'] and search.pool([], 2) == []
    finally: shutil.rmtree(d_, ignore_errors=True)
    # ---- a section without bytes is not made of bytes; the cache of loaded objects belongs to one process
    z = fcmp.Zeros(1 << 40); assert len(z) == 1 << 40 and z[5:9] == b'\0' * 4 and z[(1 << 40) - 2:(1 << 40) + 6] == b'\0\0' and z[7] == 0 and z[3:3] == b''
    try: z[1 << 40]; raise AssertionError('index past the end')
    except IndexError: pass
    src = inspect.getsource(fcmp.load); assert 'os.getpid()' in src and 'Zeros(' in inspect.getsource(fcmp.Obj.sdata) and "!= 'SHT_NOBITS'" in inspect.getsource(core.code_state)
    o = os.path.dirname(os.path.abspath(__file__)) + '/fixtures/demo/codec.o'
    if os.path.exists(o):
        a = fcmp.load(o); assert fcmp.load(o) is a; fcmp.forget(o); assert fcmp.load(o) is not a
    # ---- the names of a specification: BASE repeated in a variant, a name that is nearly one, names that begin with _
    d_ = _tmp('spn_')
    try:
        def load(txt, **kw):
            open(d_ + '/s.py', 'w').write(txt); return V.load_spec(d_ + '/s.py', **kw)
        try: load("FILE = 'a.c'\nBASE = [('x', 'y')]\nVARIANTS = {'a': BASE + [('p', 'q')]}\n"); raise AssertionError('BASE repeated in a variant was accepted')
        except V.SpecError as e: assert 'variant a repeats the edits of BASE' in str(e) and '`base`' in str(e), e
        s = load("FILE = 'a.c'\nbase = [('x', 'y')]\nFUNC = ['f']\nDUMPS = '-fdump-tree-optimized'\nSRC = '/x'\nVARIANTS = {'_a': base + [('p', 'q')], 'b.1': [('p', 'q')]}\n")
        assert [n for n, e, x in s['variants']] == ['_a', 'b.1'] and s['base'] == [] and s['funcs'] == [] and len(s['notes']) == 2 and 'FUNC, which is not read - is FUNCS meant?' in s['notes'][0] and 'DUMPS' in s['notes'][1], s['notes']
        for name, why in (('_base', 'is taken'), ('_BASE', 'is taken'), ('a/b', "the character '/' is none of them"), ('.a', 'begins with a letter, a digit or _')):
            try: load("FILE = 'a.c'\nVARIANTS = {%r: [('p', 'q')]}\n" % name); raise AssertionError('accepted the name %r' % name)
            except V.SpecError as e: assert why in str(e), (name, str(e))
        assert load("FILE = 'a.c'\nBASE = [('x', 'y')]\n", need_variants=False)['variants'] == []
        try: load("FILE = 'a.c'\nBASE = [('x', 'y')]\n"); raise AssertionError('no VARIANTS was accepted')
        except V.SpecError as e: assert 'no VARIANTS' in str(e)
        G, err = V.apply_edits({'a.c': 'int a;\r\nint b;\r\n'}, [V._edit(dict(old='int a;\r\nint b;', new='long a;\r\nint b;', raw=True), 'a.c', 't')]); assert err is None and G['a.c'] == 'long a;\r\nint b;\r\n'
    finally: shutil.rmtree(d_, ignore_errors=True)
    # ---- the specification is optional (--types) and still found behind options
    pc = lambda *a: cli.parse_command(list(a))[1]
    assert pc('variants', 'zz', '--keep', 'd', 'spec.py').spec == 'spec.py' and pc('variants', 'zz', 'spec.py', '--list').spec == 'spec.py' and pc('variants', 'zz', '--types', 'f,g', '--types', 'h').spec is None
    a_ = pc('variants', 'zz', '--types', 'f', '--to', 'sign', '--kinds', 'ret,local', '--with', 'f.ret.long', '--emit', 'o.py', '--alias', 'u32=unsigned int', '--dump', '-fdump-tree-optimized', 's.py')
    assert (a_.types, a_.to, a_.kinds, a_.with_, a_.emit, a_.alias, a_.dump, a_.spec) == (['f'], 'sign', 'ret,local', 'f.ret.long', 'o.py', ['u32=unsigned int'], '-fdump-tree-optimized', 's.py'), vars(a_)
    assert pc('probe', 'zz', 'f', '--quick').quick is True and pc('probe', 'zz', 'f').quick is False
    # ---- `recoder lint <not a file> <target>`: an argument error, not a traceback
    import argparse
    try: cli.p_lint(argparse.Namespace(target='no_such_file_v11', funcs=['also_none.o'], g='C', a=False, v=False, d=False, build=False, no_build=False)); raise AssertionError('lint took a missing file')
    except SystemExit as e: assert "'no_such_file_v11' is no file (the original of" in str(e.code) and 'usage: recoder lint' in str(e.code), e.code

def h25_pins_locals_and_heads():
    """crossport: a pin of the destination in front of replaced lines stays when it names the line the source's blank line gives; a
    dropped declaration that the lines which stay still use is kept (not when it calls something); the heads of two variants are
    compared; the pairs left out as source-differs name when the source function was last changed."""
    T = ['int f(int argc, char **argv)', '{', '@117', '\tlog("in");', '\tshow(argc, argv);', '@120', '\tif (argc == 0 || argv == NULL)', '\t\treturn -1;', '@123', '\tint on = g(argv[0]);', '\treturn on;', '}']
    A = ['int f(int argc, char **argv)', '{', '@128', '\tlog("in");', '\tshow(argc, argv);', '', '\tif (argv == NULL || argc == 0)', '\t\treturn -1;', '', '\tint on = g(argv[0]);', '\treturn on;', '}']
    cs = crossport.candidates(T, T, A, 16, crossport.linenos(T), crossport.linenos(A))[0]
    assert cs and all(c['N'][5] == '@120' and c['N'][6] == '\tif (argv == NULL || argc == 0)' for c in cs), [(c['tag'], c['N'][4:8]) for c in cs]       # (before: the pin form put the blank line of the source there)
    A2 = A[:5] + ['', ''] + A[6:]                              # the source has one more blank line: its line is another one - the pin form moves the pin, it does not keep it
    c2 = {c['form']: c['N'] for c in crossport.candidates(T, T, A2, 16, crossport.linenos(T), crossport.linenos(A2))[0]}
    assert c2['keep'][5] == '@120' and 'pin' in c2 and c2['pin'][5:7] == ['', ''] and '@120' not in c2['pin'], c2.get('pin')
    assert crossport._after_gap(118, ['@120']) == 120 == crossport._after_gap(118, ['']) and crossport._after_gap(None, ['']) is None and crossport._after_gap(5, ['x = 1;']) is None and crossport._after_gap(None, ['', '@9']) == 9
    # ---- drops-local: the declaration comes back where it stood
    T = ['int del(const char *name)', '{', '\tint i;', '\tint ret = -1;', '\tchar *p = find(name);', '\tfor (i = 0; i < 4; i++) {', '\t\tif (slot[i] == p) ret = i;', '\t}', '\tif (ret < 0) warn(name);', '\treturn ret;', '}']
    N = ['int del(const char *name)', '{', '\tint i;', '\tchar *p = find(name);', '\tfor (i = 0; i < 4; i++) {', '\t\tif (slot[i] == p) return i;', '\t}', '\tif (ret < 0) warn(name);', '\treturn -1;', '}']
    chk2 = lambda T_, X: crossport.precheck(T_, X, None, dict(vars={}, alias={}, types={}, members=set(), muse=set(), ids=set(), top=set(), macros=set(), sigs={}), dict(members=set(), top=set(), macros=set(), sigs={}))
    chk = lambda X: chk2(T, X)
    assert chk(N) == 'drops-local:ret' and crossport.decl_line(T, 'ret') == 3 and crossport.decl_line(T, 'i') == 2 and crossport.decl_line(T, 'p') is None and crossport.decl_line(T, 'zz') is None       # (p is initialised by a call)
    K, kept = crossport.keep_locals(T, N, chk); assert kept == ['ret'] and K == N[:3] + ['\tint ret = -1;'] + N[3:] and chk(K) is None, (kept, K)
    N3 = [l for l in N if 'char *p' not in l]; assert chk(N3) in ('drops-local:p', 'drops-local:ret'); K3, k3 = crossport.keep_locals(T, N3, chk); assert K3 == N3 and k3 == []      # a declaration that calls is not put back
    assert crossport.keep_locals(T, N, None) == (N, []) and crossport.keep_locals(T, T, chk) == (T, [])
    T2 = [T[0], T[1], '\tint i, ret = -1, *q;'] + T[4:]; N2 = [T[0], T[1], '\tint i;'] + N[3:]              # a line that declares several: the one that is needed, alone
    assert chk2(T2, N2) == 'drops-local:ret' and crossport.decl_line(T2, 'ret', True) == (2, '\tint ret = -1;') and crossport.decl_line(T2, 'q', True) == (2, '\tint *q;') and crossport.decl_line(T2, 'i', True) == (2, '\tint i;')
    K2, k2 = crossport.keep_locals(T2, N2, lambda X: chk2(T2, X)); assert k2 == ['ret'] and K2 == N2[:3] + ['\tint ret = -1;'] + N2[3:], K2
    assert crossport.head_of(['@12', 'unsigned int  del(const char *name) /* c */', '{', 'x;']) == 'unsigned int del(const char *name)' and crossport.head_of(T) == 'int del(const char *name)'
    # ---- the head: an integer return type of the source variant, with the declaration the destination lacks (no line of the header moves)
    keep = core.TARGETS.get('zz'); core.TARGETS['zz'] = dict(cxxnames=False, cus={'codec': 'src/codec.c'}, orig='/no/such/original')
    try:
        Fd = {'codec.c.src': 'int use(void) { return del("x"); }\nint del(const char *name)\n{\n\treturn -1;\n}\n', 'util.h.src': 'int a(void);\nint b(void);\n\nint c(void);\n'}
        Fs = {'codec.c.src': 'unsigned int del(const char *name)\n{\n\treturn -1;\n}\n', 'util.h.src': 'int a(void);\nint z(void);\nunsigned int del(const char *name);\nint c(void);\n'}
        hd, hs = 'int del(const char *name)', 'unsigned int del(const char *name)'
        G, what = crossport.head_return('zz', 'del', Fd, hd, hs, 'zz', Fs)
        assert what == 'return type int → unsigned int + its declaration in util.h.src' and G['codec.c.src'] == Fd['codec.c.src'].replace('\nint del(', '\nunsigned int del('), (what, G and G['codec.c.src'])
        assert G['util.h.src'] == 'int a(void); unsigned int del(const char *name);\nint b(void);\n\nint c(void);\n', G['util.h.src']
        Fb = dict(Fd, **{'util.h.src': 'int a(void);\n\nint c(void);\n'}); G, what = crossport.head_return('zz', 'del', Fb, hd, hs, 'zz', Fs); assert G['util.h.src'] == 'int a(void);\nunsigned int del(const char *name);\nint c(void);\n', G['util.h.src']     # a blank line takes it
        Fp = dict(Fd, **{'util.h.src': 'int a(void);\nint del(const char *name);\n'}); G, what = crossport.head_return('zz', 'del', Fp, hd, hs, 'zz', Fs)
        assert what == 'return type int → unsigned int' and G['util.h.src'] == 'int a(void);\nunsigned int del(const char *name);\n'                         # the destination has a declaration: it is changed with the definition
        assert crossport.head_return('zz', 'del', Fd, hd, 'unsigned int del(char *name)', 'zz', Fs) == (None, None) and crossport.head_return('zz', 'del', Fd, hd, hd, 'zz', Fs) == (None, None)
        assert crossport.head_return('zz', 'del', Fd, hd, 'char *del(const char *name)', 'zz', Fs) == (None, None) and crossport.head_return('zz', 'del', Fd, hd, 'long long del(const char *name)', 'zz', Fs) == (None, None)
    finally:
        if keep is None: core.TARGETS.pop('zz', None)
        else: core.TARGETS['zz'] = keep
    # ---- source-differs: the function that was changed last in its source comes first, with the time
    sk = crossport.skip_records('S', 'T', {'a': 'a', 'b': 'b', 'c': 'c'}, {}, {'a': ('a', 'now'), 'b': ('b', 'now'), 'c': ('c', 'now')}, frm='both', xchg={'a': 3, 'b': 1, 'c': 1}, xcur={'a', 'b', 'c'},
                                xlast={'a': '2026-01-02 10:00:00', 'b': 'now', 'c': '2026-01-03 09:00:00'})
    keep = core.TARGETS.get('T'); core.TARGETS.setdefault('T', dict(cxxnames=False))
    try: L = crossport.skip_lines(sk)
    finally:
        if keep is None: core.TARGETS.pop('T', None)
    assert [x['last'] for x in sk] == ['2026-01-02 10:00:00', 'now', '2026-01-03 09:00:00'] and [l.split()[1] for l in L[1:4]] == ['b', 'c', 'a'], L
    assert '1 backup change(s), last since the last backup' in L[1] and '3 backup change(s), last 2026-01-02 10:00:00' in L[3], L[1:4]

def g16_probe_quick_and_progress():
    """probe --quick reads 'the function is as it was' from the comparer's numbers of a result; a long sweep says how far it is."""
    b0 = dict(match=5, funcs={'f': [40, 44, 'DIFF']}, fdiff={'f': [40, 44, 9, 8, 1, 0]})
    assert probe._sig(b0, 'f') == probe._sig(json.loads(json.dumps(b0)), 'f') and probe._sig(dict(b0, match=6), 'f') != probe._sig(b0, 'f') and probe._sig(dict(error='cc: x'), 'f') is None
    assert probe._sig(dict(b0, fdiff={'f': [40, 44, 9, 7, 2, 0]}), 'f') != probe._sig(b0, 'f')
    src = inspect.getsource(probe.run); assert "quick=False" in src and "res['inert']" in src and '_progress(jobs, J' in src
    said = []; keep = search.pool; search.pool = lambda jobs, J: [(None, dict(cached=(j % 2 == 0))) for j in jobs]
    try:
        R = probe._progress(list(range(10)), 2, 'sweep', said.append, 0); assert len(R) == 10 and not said                 # few jobs: one piece, no line
        R = probe._progress(list(range(100)), 2, 'sweep', said.append); assert len(R) == 100 and not said                  # many jobs that are fast: no line either
        R = probe._progress(list(range(100)), 2, 'sweep', said.append, 0, ' - hint'); assert len(R) == 100 and len(said) == 4 and said[0].startswith('  ... sweep: 24 of 100 compiles (12 from the cache)') and said[0].endswith('left - hint') and said[1].endswith('left'), said
    finally: search.pool = keep

def g17_probe_bisect():
    """probe --bisect sweeps by bisection: the two ends and the middle of every line, then the middle of every stretch whose ends
    give another function. A step function of the hit rate is found whole with fewer compiles than the grid; what lies between
    two equal ends is not compiled (assumed); the two directions of a branch share the compile at 50 %; known results are not
    compiled again; the strongest hit rate that gives the function of 50 % again does not hide what lies between."""
    grid = [50, 55, 65, 75, 85, 90, 95, 99]
    step = {('a', 1): lambda N: 'x' if N < 80 else 'y', ('a', 0): lambda N: 'x', ('b', 1): lambda N: 'p' if N < 60 else ('q' if N < 93 else 'r'), ('b', 0): lambda N: 'p' if N < 99 else 'z',
            ('c', 1): lambda N: 'u' if N in (50, 99) else 'w', ('c', 0): lambda N: 'u'}             # c: the extreme gives the function of 50 % again
    calls = []
    def run(todo): calls.append(list(todo)); return [step[k](N) for k, N in todo]
    alias = lambda k, N: ((k[0], 1), N) if N == 50 else (k, N)
    res, assumed, n = probe.bisect_sweep({k: list(grid) for k in step}, run, lambda x, y: x == y, alias=alias)
    assert res == {(k, N): f(N) for k, f in step.items() for N in grid}, res                                   # every cell of the grid, as the full sweep gives it
    full = sum(1 for k in step for N in grid if not (N == 50 and k[1] == 0))
    assert n == sum(len(c) for c in calls) and n < full * 0.75 and len(calls) <= 4, (n, full, len(calls))       # fewer compiles, a few rounds (each one pool)
    assert sorted(k for c in calls for k, N in c if N == 50) == [('a', 1), ('b', 1), ('c', 1)]                  # 50 %: one compile per branch, whatever the direction
    assert all(sorted(N for k, N in calls[0] if k == key) in ([50, 99], [99]) for key in step) and all(sorted(N for k, N in calls[1] if k == key) == [75] for key in step)     # the ends, then the middle of every line
    assert {N for k, N in assumed if k == ('a', 0)} == {55, 65, 85, 90, 95} and (('a', 1), 75) not in assumed and not [x for x in assumed if x[1] in (50, 75, 99)]
    assert all(res[c] == step[c[0]](c[1]) for c in assumed)
    calls.clear(); res2, as2, n2 = probe.bisect_sweep({('a', 0): list(grid)}, run, lambda x, y: x == y, known={(('a', 0), 99): 'x', (('a', 0), 50): 'x'})
    assert n2 == 1 and calls == [[(('a', 0), 75)]] and len(as2) == 5 and set(res2.values()) == {'x'}            # the ends are known: only the middle is compiled
    res3, as3, n3 = probe.bisect_sweep({'k': [50, 99]}, lambda todo: ['u' for _ in todo], lambda x, y: x == y); assert (n3, as3, res3) == (2, set(), {('k', 50): 'u', ('k', 99): 'u'})
    src = inspect.getsource(probe.run); assert 'bisect_sweep(' in src and "res['sweep'] = dict(mode='bisect'" in src and "c['assumed'] = True" in src and "mode='grid'" in src and 'bisect=False' in src
    assert 'assumed' in contracts.CONTRACTS['probe'][2] and 'sweep{mode (grid | bisect' in contracts.CONTRACTS['probe'][2]
    ap, a = cli.parse_command(['probe', 'tgt', 'f', '--quick', '--bisect']); assert a.quick and a.bisect and not cli.parse_command(['probe', 'tgt', 'f', '--quick'])[1].bisect

def j1_scope_trees():
    """The scope tree of the debug information (scopes.py): inlined call sites - callee, call line, order, nesting -, lexical blocks,
    declaration lines, extents. What differs is counted per kind and named; a candidate whose scope tree ends farther from the
    original is not `better`; a line-table candidate that only brings the scope trees closer is; `recoder variants` tells a
    variant that changes nothing else (`scopes-only`); status warns when more entries differ than at the last record."""
    from .. import scopes, status, variants as V
    I = lambda dd, idp, callee, call, par=-1, decl='h.h:3', ext=None: (dd, idp, 'I', callee, call, decl, ext, par)
    B = lambda dd, idp, par=-1, ext=None: (dd, idp, 'B', '', '', '', ext, par)
    rec = lambda ents, decl='a.c:10', abs_=False: dict(name='f', decl=decl, abs=abs_, ents=ents)
    a = rec([I(1, 1, 'put', 'a.c:12'), I(2, 2, 'low', 'h.h:5', 0), I(1, 1, 'get', 'a.c:14')])
    assert scopes.diff(a, rec(list(a['ents']))) is None
    d = scopes.diff(a, rec([I(1, 1, 'put', 'a.c:13'), I(2, 2, 'low', 'h.h:5', 0), I(1, 1, 'get', 'a.c:14')]))          # the call ends on another line
    assert (d['calls'], d['blocks'], d['decls'], d['extents'], d['kinds']) == (1, 0, 0, 0, ['line']) and d['detail'] == ['call line   put  original a.c:12 | rebuilt a.c:13'], d
    d = scopes.diff(a, rec([I(1, 1, 'get', 'a.c:14'), I(1, 1, 'put', 'a.c:12'), I(2, 2, 'low', 'h.h:5', 0)]))          # the same call sites in another order
    assert d['kinds'] == ['order'] and d['calls'] == 1 and d['detail'][0].startswith('call order  original: put:12 low:5 get:14 | rebuilt: get:14 put:12 low:5') and 'call moved  get @a.c:14  original: call site 3 of 3 | rebuilt: 1 of 3' in d['detail'], d
    d = scopes.diff(a, rec([I(1, 1, 'get', 'a.c:15'), I(1, 1, 'put', 'a.c:12'), I(2, 2, 'low', 'h.h:5', 0)]))          # at another place and with another line: both count
    assert d['calls'] == 2 and d['kinds'] == ['line', 'order'] and 'call moved  get @a.c:14  original: call site 3 of 3 (in the rebuild at a.c:15) | rebuilt: 1 of 3' in d['detail'], d
    two = rec([I(1, 1, 'log', 'a.c:20'), I(1, 1, 'log', 'a.c:21'), I(1, 1, 'get', 'a.c:30')])                           # two calls of one callee in the other order: order, not two wrong lines
    d = scopes.diff(two, rec([I(1, 1, 'log', 'a.c:21'), I(1, 1, 'log', 'a.c:20'), I(1, 1, 'get', 'a.c:30')]))
    assert (d['calls'], d['kinds']) == (1, ['order']) and d['detail'][0].startswith('call order  original: log:20 log:21 get:30 | rebuilt: log:21 log:20 get:30') and len(d['detail']) == 2 and d['detail'][1].startswith('call moved  log @a.c:2'), d
    d = scopes.diff(two, rec([I(1, 1, 'log', 'a.c:22'), I(1, 1, 'log', 'a.c:23'), I(1, 1, 'get', 'a.c:30')])); assert (d['calls'], d['kinds'], len(d['detail'])) == (2, ['line'], 2), d      # each line of detail is one entry counted
    d = scopes.diff(two, rec([I(1, 1, 'get', 'a.c:30'), I(1, 1, 'log', 'a.c:20'), I(1, 1, 'log', 'a.c:25')]))           # moved, and behind it an entry at its place with another line
    assert d['kinds'] == ['line', 'order'] and 'call line   log  original a.c:21 | rebuilt a.c:25' in d['detail'] and d['calls'] == 2, d
    sh = rec([I(1, 1, 'io', 'a.c:36'), I(1, 1, 'io', 'a.c:33'), I(1, 1, 'io', 'a.c:37')])                                # every line three lines up - one of them the line of another call: lines, not a new order
    d = scopes.diff(sh, rec([I(1, 1, 'io', 'a.c:33'), I(1, 1, 'io', 'a.c:30'), I(1, 1, 'io', 'a.c:34')])); assert (d['calls'], d['kinds']) == (3, ['line']) and d['detail'][0] == 'call line   io  original a.c:36 | rebuilt a.c:33', d
    gr = rec([I(1, 1, 'a', 'a.c:1'), I(1, 1, 'a', 'a.c:2'), I(1, 1, 'a', 'a.c:3'), I(1, 1, 'a', 'a.c:4'), I(1, 1, 'a', 'a.c:5')])   # a stretch of calls that changed places: order, no new lines
    d = scopes.diff(gr, rec([I(1, 1, 'a', 'a.c:4'), I(1, 1, 'a', 'a.c:5'), I(1, 1, 'a', 'a.c:1'), I(1, 1, 'a', 'a.c:2'), I(1, 1, 'a', 'a.c:3')])); assert (d['calls'], d['kinds']) == (2, ['order']), d
    assert scopes._align([(1, 'a', 'x:1'), (1, 'b', 'x:2'), (1, 'a', 'x:3')], [(1, 'b', 'x:2'), (1, 'a', 'x:4')]) == [(1, 0), (2, 1)] and scopes._align([(1, 'a', 'x:1')], [(1, 'a', 'x:2')], like=False) == []
    d = scopes.diff(a, rec([I(1, 1, 'put', 'a.c:12'), I(1, 1, 'get', 'a.c:14')]))                                       # a call inlined on one side only
    assert d['kinds'] == ['inline'] and d['calls'] == 1 and d['detail'] == ['- low @h.h:5 in put  (the original alone has it)'], d
    d = scopes.diff(a, rec([I(1, 1, 'put', 'a.c:12'), I(2, 2, 'low', 'h.h:5', 0), B(1, 0), I(2, 1, 'get', 'a.c:14', 2)]))   # a nested scope the debug information keeps
    assert (d['calls'], d['blocks'], d['kinds']) == (0, 1, ['block']) and d['detail'][0].startswith('lexical block  in the scope of the function: original 0 | rebuilt 1'), d
    d = scopes.diff(a, rec([I(1, 1, 'put', 'a.c:12', decl='h.h:4'), I(2, 2, 'low', 'h.h:5', 0), I(1, 1, 'get', 'a.c:14')], decl='a.c:11'))
    assert (d['decls'], d['kinds']) == (2, ['decl']) and 'declared    (the function itself)  original a.c:10 | rebuilt a.c:11' in d['detail'] and 'declared    put  original h.h:3 | rebuilt h.h:4' in d['detail'], d
    assert scopes.diff(a, rec(list(a['ents']), abs_=True))['decls'] == 1
    x = rec([I(1, 1, 'put', 'a.c:12', ext=((None, 0x1010, 0x1020),))]); y = rec([I(1, 1, 'put', 'a.c:12', ext=((7, 0x10, 0x28),))])
    assert scopes.diff(x, y, (None, 0x1000), (7, 0)) is None                                                            # extents are compared only where the bytes are the same ...
    d = scopes.diff(x, y, (None, 0x1000), (7, 0), exact=True); assert (d['extents'], d['kinds']) == (1, ['extent']) and d['detail'] == ['extent      put @a.c:12  original +0x10..+0x20 | rebuilt +0x10..+0x28'], d
    assert scopes.diff(x, rec([I(1, 1, 'put', 'a.c:12', ext=((7, 0x50, 0x60),))]), (None, 0x1000), (7, 0x40), exact=True) is None      # ... relative to the start of the function
    T = scopes.totals({'f': scopes.diff(a, rec([I(1, 1, 'put', 'a.c:13'), I(2, 2, 'low', 'h.h:5', 0), I(1, 1, 'get', 'a.c:14')])), 'g': d})
    assert T == dict(calls=[1, 1], blocks=[0, 0], extents=[1, 1], decls=[0, 0]) and scopes.cells(T) == ('1/1', '0/0/1') and scopes.cells(None) == ('-', '-') and scopes.add(T, T)['calls'] == [2, 2]
    assert scopes.brief(d) == 'extents 1' and scopes.brief([2, 1, 0, 0, ['line', 'order', 'block'], 'x']) == 'calls 2 (line, order) blocks 1' and scopes.total([2, 1, 0, 3, [], 'x']) == 6
    assert scopes.summary(scopes.totals({})) == 'debug scopes: as in the original' and 'inline call sites differ in 1 function(s) (1 site(s))' in scopes.summary(T, 9)
    # ---- judging candidates: compile results that carry the trees
    def res(sc, d=40, dist=None, **kw):
        return dict(dict(match=2, total=3, numgap=0, line=len(dist or {}), linebad=sorted(dist or {}), linedist=dist or {}, rows={}, fdiff={'f': (8, 8, d)}, scopes=sc,
                         funcs={'f': (8, 8, 'DIFF'), 'g.part.3': (8, 8, 'MATCH'), 'h': (8, 8, 'MATCH')}, code=dict(all='A', funcs={'f': '1', 'g.part.3': '2', 'h': '3'})), **kw)
    b = res({'g.part.3': [2, 0, 0, 0, ['line'], 'aa']})
    sd = search.scopes_delta(b, res({'g.part.4': [3, 0, 0, 0, ['line'], 'bb']}, funcs={'f': (8, 8, 'DIFF'), 'g.part.4': (8, 8, 'MATCH'), 'h': (8, 8, 'MATCH')}))      # the clone number moved: the same function
    assert sd['known'] and sd['worse'] == [('g.part.4', 2, 3, ['line'])] and sd['before'] == [1, 2] and sd['after'] == [1, 3] and not sd['closer'], sd
    sd = search.scopes_delta(b, res({'h': [0, 1, 0, 0, ['block'], 'cc']})); assert [x[0] for x in sd['worse']] == ['h'] and [x[:3] for x in sd['closer']] == [('g.part.3', 2, 0)]
    assert search.scopes_delta(b, res({'g.part.3': [2, 0, 0, 0, ['line'], 'zz']}))['moved'] == ['g.part.3'] and not search.scopes_delta(dict(b, scopes=None), b)['known']
    assert search.scope_dist(b) == 2 and search.scope_dist(dict(error='x')) is None
    assert search.classify(b, res(b['scopes'], d=30), 'f') == ('better', 30)                                            # closer, the trees as they were
    assert search.classify(b, res({'g.part.3': [2, 0, 0, 0, ['line'], 'aa'], 'h': [1, 0, 0, 0, ['line'], 'dd']}, d=30), 'f') == ('mixed', 30)      # closer in code, a call line of another function farther away
    assert search.key(res({}), 'f')[0] > search.key(b, 'f')[0]
    t = search.scopes_text(search.scopes_delta(b, res({'g.part.3': [4, 0, 0, 0, ['line'], 'ee']})), dict(scoped={'g.part.3': ['call line   put  original a.c:12 | rebuilt a.c:13']}))
    assert t == 'g 2 -> 4 (line): call line put original a.c:12 | rebuilt a.c:13', t
    bl = res({'g.part.3': [2, 0, 0, 0, ['line'], 'aa']}, dist={'h': 1}); J = lambda r: search.line_judge(bl, r, 'h')
    c, i = J(res({}, dist={'h': 1})); assert c == 'better' and i['calls'] == [2, 0] and i['fcalls'] == [0, 0] and i['calls_closer'] == ['g.part.3'] and not i['calls_worse'], (c, i)      # the rows as they were, the call lines agree now
    assert search.line_judge(bl, res({}, dist={'h': 1}), 'g.part.3')[1]['fcalls'] == [2, 0]
    assert crossport.scope_bad(bl) == {'g.part.3'} and crossport.scope_bad(res({'f': [2, 0, 0, 0, ['line'], 'x'], 'h': [0, 1, 1, 0, ['block', 'extent'], 'y']})) == set() and crossport.scope_bad(res({'h': [0, 0, 0, 1, ['decl'], 'z']})) == {'h'}
    assert 'scope_bad(x)' in inspect.getsource(crossport.states_now)                                                    # a matching function whose call lines differ is a destination of the line-table stage
    c, i = J(res({'g.part.3': [3, 0, 0, 0, ['line'], 'ff']}, dist={})); assert c == 'mixed' and i['calls_worse'] == ['g.part.3'], (c, i)     # the rows agree, a call line moved away
    assert J(res({'g.part.3': [3, 0, 0, 0, ['line'], 'ff']}, dist={'h': 1}))[0] == 'worse' and J(res(bl['scopes'], dist={'h': 1}))[0] == 'same' and J(res(bl['scopes'], dist={}))[0] == 'better'
    assert search.line_key(res({}, dist={'h': 1}), J(res({}, dist={'h': 1}))[1]) > search.line_key(bl, J(bl)[1])
    # ---- variants: a variant with the code and the rows of the baseline and another scope tree; status: more entries than at the last record
    assert V.verdict(True, False, 0, False, 0) == 'no-change' and V.verdict(True, False, 0, False, 0, scopes_moved=True) == 'scopes-only' and V.verdict(True, True, 0, False, 0, scopes_moved=True) == 'rows-only'
    assert V.verdict(False, False, 0, False, -3, scopes_moved=True) == 'better' and 'scopes-only' in V.RANK
    link = {'f': 'f', 'g.part.3': 'g.part.4', 'h': 'h'}
    assert V._scopechg(b, res({'g.part.4': [2, 0, 0, 0, ['line'], 'aa']}), link) == [] and V._scopechg(b, res({'g.part.4': [1, 0, 0, 0, ['line'], 'gg']}), link) == ['g.part.4'] and V._scopechg(b, res({}), link) == ['g.part.4']
    assert V._scopechg(b, dict(res({}), scopes=None), link) is None
    c = V._cell(dict(b, scoped={'g.part.3': ['call line   put  original a.c:12 | rebuilt a.c:13']}), 'g.part.3'); assert c['scopes'] == 2 and c['scope_kinds']['kinds'] == ['line'] and ' scopes 2' in V._fmt_cell(dict(c, rows=0))
    assert V._cell(b, 'h')['scopes'] == 0 and 'scopes' not in V._cell(dict(b, scopes=None), 'h')
    T0 = dict(calls=[2, 3], blocks=[0, 0], extents=[1, 1], decls=[0, 0]); base = dict(built=1, sha_ok=0, total=dict(match=10, align=0, diff=2, missing=0, scopes=T0), cu={})
    cur = lambda **kw: dict(base, total=dict(base['total'], scopes=dict(T0, **kw)))
    assert not status.worse(base, cur()) and not status.worse(base, cur(calls=[1, 2])) and not status.worse(dict(base, total=dict(match=10, align=0, diff=2, missing=0)), cur(calls=[9, 9]))
    w = status.worse(base, cur(calls=[2, 4], blocks=[1, 1])); assert len(w) == 2 and w[0].startswith('inline call sites that differ') and w[0].endswith('3 → 4') and w[1] == 'lexical blocks that differ 0 → 1', w
    tb = status.table([('u', 'u.lib', False, dict(base, total=dict(base['total'], scopes=dict(T0, calls=[2, 4]))), base, '')])
    assert ' calls ' in tb.split('\n')[0] and 'blk/d/x' in tb.split('\n')[0] and '     2/4    0/0/1' in tb.split('\n')[1] and 'calls+1' in tb.split('\n')[1] and tb.split('\n')[2].startswith('(calls F/N'), tb
    assert '     -        -' in status.table([('u', 'u.lib', False, dict(base, total=dict(match=10, align=0, diff=2, missing=0)), None, '')]).split('\n')[1]
    for c_ in ('apply', 'apply-patch', 'cmp', 'status', 'verify'): assert 'scopes' in contracts.CONTRACTS[c_][2], c_
    assert 'scopes-only' in contracts.CONTRACTS['variants'][2] and 'scopechg' in contracts.CONTRACTS['variants'][2] and 'calls_worse' in contracts.CONTRACTS['crossport'][2]
    for fn in ('p_apply', 'p_apply_patch'): assert '_scopes_changed(t, b, v)' in inspect.getsource(getattr(cli, fn)), fn
    assert "scopes.attach(orig, o, r, tables=" in inspect.getsource(cli.p_cmp) and 'a.calls' in inspect.getsource(cli.p_cmp) and "r.get('scopesv') == core._scopes.VERSION" in inspect.getsource(search.evaluate)

def j2_call_sites_by_offset():
    """Where the bytes of a function are the same its call sites are also paired by the offset their code begins at (scopes._pair):
    that pairing names for each site the call line the original has there, whatever the order of the entries - the reading by
    order pairs the n-th with the n-th and takes a line for another one where the order differs as well. The count of such a
    function is that of the pairing by offset (a site with another line, a site at another place, a site without a partner one
    each; a site whose code begins elsewhere pairs with what is left by order) - the head line and the count say the same;
    `cmp --sites` prints the whole table of both sides (by offset for the same bytes, by order else)."""
    from .. import scopes, fcmp
    I = lambda dd, idp, callee, call, ext, par=-1: (dd, idp, 'I', callee, call, 'h.h:3', ext, par)
    B = lambda dd, idp, ext, par=-1: (dd, idp, 'B', '', '', '', ext, par)
    rec = lambda ents: dict(name='f', decl='a.c:10', abs=False, ents=ents); E = lambda lo, hi: ((None, 0x1000 + lo, 0x1000 + hi),); R = lambda lo, hi: ((7, lo, hi),)
    ka, kb = (None, 0x1000), (7, 0)
    # the original: log@20 +0x10, log@21 +0x20, log@22 +0x30, get@30 +0x40 - the rebuild has the second and third entry the other way round, and the line of one of them off by one
    a = rec([I(1, 1, 'log', 'a.c:20', E(0x10, 0x18)), I(1, 1, 'log', 'a.c:21', E(0x20, 0x28)), I(1, 1, 'log', 'a.c:22', E(0x30, 0x38)), I(1, 1, 'get', 'a.c:30', E(0x40, 0x48))])
    b = rec([I(1, 1, 'log', 'a.c:20', R(0x10, 0x18)), I(1, 1, 'log', 'a.c:23', R(0x30, 0x38)), I(1, 1, 'log', 'a.c:21', R(0x20, 0x28)), I(1, 1, 'get', 'a.c:30', R(0x40, 0x48))])
    d0 = scopes.diff(a, b); d = scopes.diff(a, b, ka, kb, exact=True)
    assert 'bysite' not in d0 and 'by' not in d0 and (d0['calls'], d0['kinds']) == (2, ['line']) and d['dig'] != scopes.diff(a, b, ka, (7, 4), exact=True)['dig'], d0      # code that differs: the reading by order, as before
    assert d0['detail'] == ['call line   log  original a.c:21 | rebuilt a.c:23', 'call line   log  original a.c:22 | rebuilt a.c:21'], d0['detail']                             # by order: two lines, both wrong
    bs = d['bysite']; assert (bs['sites'], bs['paired'], bs['line'], bs['moved'], bs['only'], bs['rest'], bs['n']) == ([4, 4], 4, 1, 1, [0, 0], 0, 2), bs
    assert (d['by'], d['calls'], d['kinds'], d['detail']) == ('offset', 2, ['line', 'order'], bs['text']), d                                                                  # the same bytes: the count is that of the pairing by offset - one line, one entry at another place
    assert bs['text'] == ['call line   log +0x30  original a.c:22 | rebuilt a.c:23', 'call moved  log +0x20 @a.c:21  original: call site 2 of 4 | rebuilt: 3 of 4'], bs['text']   # by offset: one line (the right pair), one entry at another place
    L = scopes.lines(d); assert L[0].startswith('by offset   4 of 4 call site(s) pair with the original by where their code begins') and '1 with another call line, 1 at another place' in L[0] and L[1:] == bs['text'], L
    assert scopes.lines(d, head=False) == bs['text'] + [bs['head']] and scopes.lines(d0) == d0['detail']
    # only the order differs: every call line is the original's
    c = rec([a['ents'][0], I(1, 1, 'log', 'a.c:22', R(0x30, 0x38)), I(1, 1, 'log', 'a.c:21', R(0x20, 0x28)), I(1, 1, 'get', 'a.c:30', R(0x40, 0x48))]); c['ents'][0] = I(1, 1, 'log', 'a.c:20', R(0x10, 0x18))
    x = scopes.diff(a, c, ka, kb, exact=True); assert x['bysite']['line'] == 0 and x['bysite']['moved'] == 1 and "every call line is the original's, only the order of the entries differs" in x['bysite']['head'], x['bysite']
    assert (x['calls'], x['kinds']) == (1, ['order'])
    # a site that begins a few bytes earlier on one side pairs by the code it shares (the extent differs, the site is the same); one without code in common has no partner
    e1 = rec([I(1, 1, 'cp', 'a.c:40', E(0x10, 0x20))]); e2 = rec([I(1, 1, 'cp', 'a.c:40', R(0x14, 0x20))]); e3 = rec([I(1, 1, 'cp', 'a.c:41', R(0x50, 0x58))])
    assert scopes._pair(e1['ents'], e2['ents'], ka, kb)[0] == {0: 0} and scopes._pair(e1['ents'], e3['ents'], ka, kb)[0] == {}
    y = scopes.diff(e1, e3, ka, kb, exact=True); assert 'bysite' not in y and scopes.lines(y) == y['detail']                                                          # nothing pairs: the reading by order alone
    two = rec([I(1, 1, 'cp', 'a.c:40', E(0x10, 0x20)), I(1, 1, 'cp', 'a.c:44', E(0x60, 0x68))]); z = scopes.diff(two, rec([I(1, 1, 'cp', 'a.c:41', R(0x10, 0x20)), I(1, 1, 'cp', 'a.c:45', R(0x70, 0x78))]), ka, kb, exact=True)
    assert z['bysite']['only'] == [0, 0] and (z['bysite']['paired'], z['bysite']['rest'], z['bysite']['line'], z['calls'], z['kinds']) == (1, 1, 2, 2, ['line']), z['bysite']      # a site whose code begins elsewhere pairs with what is left by order
    assert 'by offset   1 of 2 call site(s) pair' in z['bysite']['head'] and ', 1 more by their order' in z['bysite']['head'] and 'call line   cp +0x60 | +0x70 (paired by order: its code begins elsewhere)  original a.c:44 | rebuilt a.c:45' in z['detail'], z['detail']
    zt = scopes.sites(two, rec([I(1, 1, 'cp', 'a.c:41', R(0x10, 0x20)), I(1, 1, 'cp', 'a.c:45', R(0x70, 0x78))]), ka, kb, exact=True); assert [(r['o'], r['r'], r['at'], r['marks']) for r in zt['rows']] == [(1, 1, [0x10, 0x10], ['line']), (2, 2, [0x60, 0x70], ['line', 'extent'])], zt['rows']
    assert '+0x60 | +0x70' in '\n'.join(scopes.fmt_sites(zt))
    w = scopes.diff(two, rec([I(1, 1, 'cp', 'a.c:40', R(0x10, 0x20)), I(1, 1, 'mv', 'a.c:44', R(0x70, 0x78))]), ka, kb, exact=True)                                              # ... and one that pairs with nothing is a site one side alone has: one each
    assert (w['calls'], w['kinds'], w['bysite']['only']) == (2, ['inline'], [1, 1]) and any(l.startswith('- cp @a.c:44 +0x60') for l in w['detail']) and any(l.startswith('+ mv @a.c:44 +0x70') for l in w['detail']), w['detail']
    assert scopes.VERSION == 4
    assert scopes._stay([1, 3, 2, 4]) in ({0, 1, 3}, {0, 2, 3}) and scopes._stay([]) == set() and scopes._stay([5, 1, 2, 3]) == {1, 2, 3}
    # the whole table: by offset (rows in the order of the original, the place in the rebuild beside it), with a block and a nested call
    n1 = rec([I(1, 1, 'put', 'a.c:12', E(0x10, 0x30)), I(2, 2, 'low', 'h.h:5', E(0x14, 0x18), 0), B(1, 0, E(0x40, 0x60)), I(2, 1, 'get', 'a.c:14', E(0x44, 0x48), 2)])
    n2 = rec([I(1, 1, 'put', 'a.c:13', R(0x10, 0x30)), I(2, 2, 'low', 'h.h:5', R(0x14, 0x18), 0), B(1, 0, R(0x40, 0x60)), I(2, 1, 'get', 'a.c:14', R(0x44, 0x4c), 2)])
    t = scopes.sites(n1, n2, ka, kb, exact=True); assert t['by'] == 'offset' and t['n'] == [3, 3] and [(r['o'], r['r'], r['kind'], r['callee'], r['marks']) for r in t['rows']] == [
        (1, 1, 'I', 'put', ['line']), (2, 2, 'I', 'low', []), (None, None, 'B', '{}', []), (3, 3, 'I', 'get', ['extent'])], t['rows']
    assert t['rows'][0]['at'] == [0x10, 0x10] and (t['rows'][0]['orig'], t['rows'][0]['rebuilt']) == ('a.c:12', 'a.c:13')
    F = scopes.fmt_sites(t); assert F[0].startswith('sites       original 3 | rebuilt 3 inlined call site(s), paired by where their code begins') and 'a.c:12 | a.c:13' in F[2] and F[2].rstrip().endswith('line') and '    low' in F[3] and '{}' in F[4], F
    t = scopes.sites(a, b, ka, kb, exact=True); assert [(r['o'], r['r'], r['marks']) for r in t['rows']] == [(1, 1, []), (2, 3, ['moved']), (3, 2, ['line']), (4, 4, [])], t['rows']
    # code that differs: by order (the reading of the count), each side with its own offset; a site one side alone has stands where it is in that side
    t = scopes.sites(a, rec(b['ents'][:3] + [I(1, 1, 'new', 'a.c:29', R(0x3c, 0x40))] + b['ents'][3:]), ka, kb); assert t['by'] == 'order' and [r['marks'] for r in t['rows']][-2:] == [['rebuilt only'], []], t['rows']
    assert 'paired by their order' in scopes.fmt_sites(t)[0] and 'at: o | r' in scopes.fmt_sites(t)[1]
    assert scopes.fmt_sites(dict(by='order', n=[0, 0], rows=[])) == ['sites       no inlined call site and no lexical block on either side']
    # the text of a comparison: the cut at DETAIL lines names --sites, which prints every line and the table
    many = rec([I(1, 1, 'log', 'a.c:%d' % (100 + k), E(0x10 * k, 0x10 * k + 8)) for k in range(1, 31)]); other = rec([I(1, 1, 'log', 'a.c:%d' % (200 + k), R(0x10 * k, 0x10 * k + 8)) for k in range(1, 31)])
    dm = scopes.diff(many, other, ka, kb, exact=True); assert dm['bysite']['line'] == 30 and len(scopes.lines(dm)) == 31
    res = dict(funcs=[dict(name='f', grade='match', osize=8, rsize=8, renum=False, at=None, why='', note='', unver=0, scopes=dm, sites=scopes.sites(many, other, ka, kb, exact=True))],
               count=dict(match=1, align=0, diff=0, missing=0, extra=0, renum=0, foreign=0), unver=0)
    T = fcmp.fmt(res, calls=True); assert '... (7 more line(s): --sites prints every line and the whole table of the call sites)' in T and 'sites       original' not in T and T.count('call line   log +0x') == 23, T[-400:]
    T = fcmp.fmt(res, sites=True); assert 'more line(s)' not in T and T.count('call line   log +0x') == 30 and 'sites       original 30 | rebuilt 30' in T and 'a.c:130 | a.c:230' in T
    ps = cli.build_parser(); assert ps.parse_args(['cmp', 'u', '--sites']).sites and not ps.parse_args(['cmp', 'u', '--calls']).sites
    assert 'bysite{' in contracts.CONTRACTS['cmp'][2] and 'sites{by' in contracts.CONTRACTS['cmp'][2] and 'scopes.lines(d, head=False)' in inspect.getsource(core.scope_state)

def h26_line_directive_judged_by_the_line_table():
    """A `#line` directive that is still in force at a pin is a mistake - or meant: a stretch renumbered on purpose, whose pins are
    lines of the generated file (the directive lines take up lines there too). The source cannot tell the two apart; the line
    rows of a build can (cli._drift_verdict): the rows on the lines behind the directive are compared with the original's as the
    compiler counts them and as the pins number them. intended / consistent is a note (lint: -v), differs / unverified a warning."""
    text = (DRIFT % '#line 12') ; L = text.split('\n'); x = srctext.line_drift(L, srctext.LineMap('m.c', 'm.c.src', L, linepad.linemap('pad', text)))[0]
    T = next(iter(core.TARGETS)); f = 'zz_no_such_file.c.src'
    try: m = core.TARGETS[T]['linepad'](core.gen_name(T, f))
    except Exception: m = None
    if m not in ('pad', 'trim', 'fit', 'fit-tail'): return
    name = os.path.basename(core.gen_name(T, f)); pre = '' if name in core._line_main(T) else name + ':'
    k = lambda n, sfx='': '%s%d%s' % (pre, n, sfx)
    # the stretch: `int b(void)` (pin 16, counted 13), `{` 14, `return copy();` (pin 20, counted 17), `}` 18
    V = lambda cus: cli._drift_verdict(T, f, x, text, cus)
    fn = lambda state, bag, obag: dict(funcs={'b': (8, 8, state)}, sig={'b': dict(bag=bag, obag=obag)})
    v = V(dict(m=fn('MATCH', {k(13): 1, k(17): 2, k(18): 1}, {k(13): 1, k(17): 2, k(18): 1})))                    # the rows the compiler counts are the original's
    assert v['verdict'] == 'intended' and v['rows']['same'] == [('m', 'b', 4)] and not v['rows']['differ'], v
    t = cli._drift_text(f, v); assert 'the compiler counts line 13 there, 3 line(s) lower than the pin says, over 2 pins - and so does the original' in t and '(nothing to do)' in t and 'end the renumbered' not in t, t
    v = V(dict(m=fn('MATCH', {k(13): 1, k(17): 2, k(18): 1}, {k(16): 1, k(20): 2, k(21): 1})))                    # the original has the numbers of the pins: the directive is the mistake
    assert v['verdict'] == 'differs' and v['rows']['differ'][0][:2] == ('m', 'b') and v['rows']['differ'][0][4] is True, v
    t = cli._drift_text(f, v); assert 'the line rows behind it differ from the original in 1 function(s) whose code matches' in t and "counted as the pins say the rows of all of them are the original's" in t and t.endswith('end the renumbered stretch with `#line 16` in front of the pin'), t
    v = V(dict(m=fn('MATCH', {k(13): 1, k(17, '/d1'): 1}, {k(13): 1, k(17): 1})))                                   # another difference on those lines: not what the pins would repair
    assert v['verdict'] == 'differs' and v['rows']['differ'][0][4] is False and 'or move the lines to the rows the original has' in cli._drift_text(f, v)
    v = V(dict(m=fn('DIFF', {k(13): 1, k(17): 5}, {k(13): 2, k(17): 1})))                                           # the code differs: the lines that have code are compared, not the rows
    assert v['verdict'] == 'consistent' and v['rows']['weak'] == [('m', 'b', 2)] and 'no row of the line table says otherwise' in cli._drift_text(f, v), v
    v = V(dict(m=fn('DIFF', {k(13): 1, k(17): 5}, {k(16): 2, k(20): 1})))                                           # ... and they are the original's as the pins count them
    assert v['verdict'] == 'differs' and v['rows']['shifted'] == [('m', 'b', 2)] and 'counted as the pins say the lines that have code behind it are exactly the original' in cli._drift_text(f, v), v
    v = V(dict(m=fn('DIFF', {k(13): 1}, {k(19): 1})))
    assert v['verdict'] == 'unverified' and v['rows']['unjudged'] == [('m', 'b')] and 'the line table cannot say which count is meant (the 1 function(s) with code behind the directive differ in code' in cli._drift_text(f, v), v
    v = V(dict(m=fn('MATCH', {k(3): 1}, {k(3): 1}))); assert v['verdict'] == 'unverified' and 'no function has code on the lines behind the directive' in cli._drift_text(f, v)      # no function has code there
    v = V(None); assert v['verdict'] == 'unverified' and 'no line rows of a build at hand' in cli._drift_text(f, v)
    # numbers that a renumbered copy outside the stretch has too are no evidence of their own (consistent, not intended)
    dup = text.replace('#line 30\n', '#line 13\n'); Ld = dup.split('\n'); xd = srctext.line_drift(Ld, srctext.LineMap('m.c', 'm.c.src', Ld, linepad.linemap('pad', dup)))[0]
    v = cli._drift_verdict(T, f, xd, dup, dict(m=fn('MATCH', {k(13): 2}, {k(13): 2})))
    assert v['verdict'] == 'consistent' and v['rows']['shared'] == [('m', 'b', 2)] and not v['rows']['same'] and 'cannot be told apart' in cli._drift_text(f, v), v
    # the apply path: a note for what the build confirms, a warning otherwise; the entry carries the verdict
    good = {f: DRIFT % '#line 15'}; worse = {f: text}
    with report.capture() as buf: w = cli._drift_warn(T, good, worse, dict(rows=dict(m=fn('MATCH', {k(13): 1, k(17): 2}, {k(13): 1, k(17): 2}))))
    assert len(w) == 1 and w[0]['verdict'] == 'intended' and w[0]['same'] == [['m', 'b', 3]] and buf.getvalue().startswith('note: %s:8 `#line 12` is still in force at the pin @16' % f), (w, buf.getvalue())
    with report.capture() as buf: w = cli._drift_warn(T, good, worse, dict(rows=dict(m=fn('MATCH', {k(13): 1}, {k(16): 1}))))
    assert w[0]['verdict'] == 'differs' and w[0]['differ'][0]['as_pinned'] and buf.getvalue().startswith('warning: '), (w, buf.getvalue())
    with report.capture() as buf: w = cli._drift_warn(T, good, worse)
    assert 'verdict' not in w[0] and 'so every row behind it is 3 line(s) low' in buf.getvalue()                    # no build to ask: as before
    assert "rows[cu]['linebad']" in inspect.getsource(search.fullbuild) and 'judge=True' in inspect.getsource(cli.p_lint) and "srcok.append" in inspect.getsource(cli.p_lint)

def h27_directive_paths_stay_the_destination_s():
    """The file name of a `#line` directive is written as the destination writes it before the two variants are compared
    (crossport._rename): a directive that differs in the path of the variant alone is no hunk - it showed as a change of the
    candidate ('- #line 412 "<destination>/x.c" + #line 412 "<source>/x.c"'), and a form that takes lines as they are would
    have written the path of the source variant. The file itself gets the path the destination's own directives use."""
    dirs = dict(own={'link.c'}, name=('link.c', 'link.c'), ren=('/src/v1', '/src/v2'))
    assert crossport._dirname('/src/v1/drv/link.c', dirs) == '/src/v2/drv/link.c' and crossport._dirname('/src/v1/inc/fast.h', dirs) == '/src/v2/inc/fast.h' and crossport._dirname('/opt/sdk/include/fast.h', dirs) == '/opt/sdk/include/fast.h'
    assert crossport._dirname('/src/v1/drv/link.c', dict(dirs, path='/mnt/b/drv/link.c')) == '/mnt/b/drv/link.c' and crossport._dirname('/x/y.h', dict(own=set(), ren=('', '/src/v2'))) == '/x/y.h'       # no mount point of the source: nothing is below it
    assert crossport._dirname('/src/v1/a/old.c', dict(own={'old.c', 'new.c'}, name=('old.c', 'new.c'), ren=('/src/v1', '/src/v2'))) == '/src/v2/a/new.c'
    L = ['a();', '#line 61 "/opt/sdk/include/fast.h"', 'b(); /* #line 9 "/src/v1/drv/link.c" */', '#line 108 "/src/v1/drv/link.c"', 'c();']
    assert crossport._rename(L, dirs) == L[:3] + ['#line 108 "/src/v2/drv/link.c"', 'c();'] and crossport._rename(L, None) is L and crossport._rename(L, dict(own={'link.c'})) is L
    assert crossport.own_path(['x();', '#line 5 "/mnt/b/drv/link.c"'], 'link.c') == '/mnt/b/drv/link.c' and crossport.own_path(['/* #line 5 "/q/link.c" */', '#line 5 "/q/other.c"'], 'link.c') is None
    # two variants whose function differs in one statement - and in the path of a directive both have
    T = ['int f(int a)', '{', '\tint n = a;', '#line 61 "/opt/sdk/include/fast.h"', '\tn += fast(a);', '#line 6 "/src/v2/drv/link.c"', '\tn++;', '\treturn n;', '}']
    S = ['int f(int a)', '{', '\tint n = a;', '#line 61 "/opt/sdk/include/fast.h"', '\tn += fast(a);', '#line 6 "/src/v1/drv/link.c"', '\tn += 2;', '\treturn n;', '}']
    tn = list(range(1, len(T) + 1))
    H = crossport.Hunks(T, T, S, tn, tn, dirs=dict(dirs, path=crossport.own_path(T, 'link.c')))
    assert len(H.placed) == 1 and '#line' not in H.preview([0]) and 'n += 2' in H.preview([0]), (H.placed, H.preview([0]))             # one hunk: the statement
    for form, N in H.forms([0]).items(): assert '#line 6 "/src/v2/drv/link.c"' in N and not any('/src/v1/' in l for l in N) and '\tn += 2;' in N, (form, N)
    H0 = crossport.Hunks(T, T, S, tn, tn)                                                                             # (without the names the directive is a change like any other: what the candidates used to show)
    assert any('/src/v1/drv/link.c' in H0.preview([k]) for k in range(len(H0.placed)))
    S2 = [l.replace('n += 2;', 'n++;') for l in S]; assert crossport.Hunks(T, T, S2, tn, tn, dirs=dirs).placed == []                                 # the path alone differs: nothing to carry
    cands, H = crossport.candidates(T, T, S, 8, tn, tn, None, True, dict(dirs, path='/src/v2/drv/link.c')); assert cands and all(not any('/src/v1/' in l for l in c['N']) for c in cands), [c['tag'] for c in cands]
    assert 'path=own_path(all_lines, o_t)' in inspect.getsource(crossport.run)

def h28_a_definition_the_carried_call_needs():
    """A carried line calls a function the source variant defines with a parameter list the destination does not have - an overload
    that was added there, a helper whose parameter became const. The compiler reads the call against the definition that is
    there ('invalid conversion from const T* to T*') and says nothing of the cause. crossport names it (errors[].cause =
    needs-definition:name(types), with where the source defines it) and tries the candidate once more with the definition
    written on the line of the head that is there (with_defs)."""
    P = crossport.params_of
    assert P('static struct rec *find_free(const struct rec *c)', 'find_free') == ('const struct rec*',) and P('static struct rec *find_free(struct rec *p)', 'find_free') == ('struct rec*',)
    assert P('int f(void)', 'f') == () and P('int f()', 'f') == () and P('int f(unsigned int, char **argv, void *arg, struct rec, const char name[32], double x = 1.0)', 'f') == ('unsigned int', 'char**', 'void*', 'struct rec', 'const char[32]', 'double')
    assert P('void A::g(std::map<int, long> &m, unsigned)', 'A::g') == ('std::map<int,long>&', 'unsigned') and P('int g(int a', 'g') is None and P('int h(int)', 'g') is None
    SRC = ['struct rec { const char *name; };', '#line 9', 'static struct rec *find_free(const struct rec *c) { struct rec *p = (struct rec *)c; int i; // the pointer form', '#line 15',
           '\tfor (i = 0; i < 4; i++, p++) { if (p->name == 0) return p; } return 0; } /* "}" */', '#line 9', '@10', 'static struct rec *find_free(struct rec *p)', '{', '\tint i;', '@16', '\tfor (i = 0; i < 4; i++) { if (p[i].name == 0)', '\t\t\treturn &p[i];', '\t}', '\treturn 0;', '}',
           'int use(struct rec *t)', '{', '\tstruct rec *r = find_free((const struct rec *)t);', '\treturn r != 0;', '}']
    DST = ['struct rec { const char *name; };', '@10', 'static struct rec *find_free(struct rec *p)', '{', '\tint i;', '@16', '\tfor (i = 0; i < 4; i++) { if (p[i].name == 0)', '\t\t\treturn &p[i];', '\t}', '\treturn 0;', '}',
           'static struct rec *find_free_p(struct rec *p) { int i; for (i = 0; i < 4; i++, p++) { if (p->name == 0) return p; } return 0; }', 'int use(struct rec *t)', '{', '\tstruct rec *r = find_free_p(t);', '\treturn r != 0;', '}']
    assert [(a, b, sg) for a, b, sg in crossport.defs_of(SRC, 'find_free')] == [(2, 4, ('const struct rec*',)), (7, 15, ('struct rec*',))] and [x[:2] for x in crossport.defs_of(DST, 'find_free')] == [(2, 10)]
    assert crossport.called_names(['\tr = find_free((const struct rec *)t); /* old_name(x) */ if (r) log("call(%d)", sizeof(int));']) == ['find_free', 'log']
    FS = {'m.cpp.src': '\n'.join(SRC)}; FD = {'m.cpp.src': '\n'.join(DST)}
    nd = crossport.missing_defs([SRC[18]], [DST[14]], FS, FD)
    assert len(nd) == 1 and (nd[0]['name'], nd[0]['text'], nd[0]['file'], nd[0]['line'], nd[0]['here'], nd[0]['here_file'], nd[0]['was']) == ('find_free', 'find_free(const struct rec*)', 'm.cpp.src', 3, ['find_free(struct rec*)'], 'm.cpp.src', ['find_free_p']), nd
    t = crossport.needs_text(nd[0], 'v1'); assert 'v1 defines find_free(const struct rec*) (m.cpp.src:3) where this variant has only find_free(struct rec*)' in t and 'the lines they replace call find_free_p, which v1 no longer defines' in t, t
    assert crossport.missing_defs([SRC[18]], [], FS, FS) == [] and crossport.missing_defs(['\tx = other(1);'], [], FS, FD) == [] and crossport.missing_defs([SRC[18]], [], FS, {'m.cpp.src': 'int use(void) { return 0; }'}) == []     # nothing is missing; a name the destination does not define at all is not this
    G, what = crossport.with_defs(FD, nd); N = G['m.cpp.src'].split('\n')
    assert what == ['find_free(const struct rec*)'] and len(N) == len(DST) and [i for i, (p, q) in enumerate(zip(DST, N)) if p != q] == [2], what                                  # one line changes, none moves
    assert N[2] == 'static struct rec *find_free(const struct rec *c) { struct rec *p = (struct rec *)c; int i; for (i = 0; i < 4; i++, p++) { if (p->name == 0) return p; } return 0; } static struct rec *find_free(struct rec *p)', N[2]
    assert crossport.defs_of(N, 'find_free') == [(2, 2, ('const struct rec*',)), (2, 10, ('struct rec*',))], crossport.defs_of(N, 'find_free')      # two definitions that share a line
    assert crossport._body_end(['int f(void) { g("}"); /* } */ if (x) { y(); } } int h;'], 0) == (0, 47) and crossport.missing_defs([SRC[18]], [], FS, G) == []
    assert crossport._uncomment(['a = "//x"; // c', 'x = 1; /* a */ y = 2; /* d', 'e */ f();', 's = "/* no */";']) == ['a = "//x"; ', 'x = 1;   y = 2; ', '  f();', 's = "/* no */";']
    bad = [dict(nd[0], lines=nd[0]['lines'][:1] + ['#ifdef X'] + nd[0]['lines'][1:])]; assert crossport.with_defs(FD, bad) == (None, 'a preprocessor line inside find_free(const struct rec*)')
    e = crossport.err_record("cc: /w/m.cpp:15:40: error: invalid conversion from 'const rec*' to 'rec*' [-fpermissive]", target='v2', func='use', name='use', src='v1', via='current', hunk='h0.pin', preview='', kind='code')
    e['needs'] = [dict(nd[0], src='v1')]; L = crossport.error_lines([e])
    assert e['reason'] == 'conversion:const rec* to rec*' and any(l.strip().startswith('cause: the carried lines call find_free, and v1 defines find_free(const struct rec*)') for l in L), L
    src = inspect.getsource(crossport.run); assert "er_[-1]['cause'] = 'needs-definition:'" in src and 'with_defs(e[\'F\'], e[\'needs\'])' in src and "'+def(%s)'" in src and 'endswith(CXX_EXT)' in src

def k4_wait_finds_commands_by_their_own_arguments():
    """`recoder wait` waits for processes by pid and for recoder commands found by their own argument vector (/proc/<pid>/cmdline:
    `python -m recoder <command> ...`). A shell whose command line merely contains the words is none - `pgrep -f "recoder status"`
    finds the waiting shell itself and a loop built on it never ends."""
    import tempfile, shutil, subprocess, io
    d = tempfile.mkdtemp(prefix='recoder_proc_')
    try:
        def proc(pid, argv, ppid=1, state='S', comm='python3'):
            os.makedirs('%s/%d' % (d, pid)); open('%s/%d/cmdline' % (d, pid), 'wb').write(b'\0'.join(x.encode() for x in argv) + b'\0'); open('%s/%d/stat' % (d, pid), 'w').write('%d (%s) %s %d 0 0' % (pid, comm, state, ppid))
        proc(100, ['/usr/bin/python3', '-m', 'recoder', 'status', '--all', '-j', '4']); proc(101, ['/usr/bin/python3', '-m', 'recoder', 'status', '--all', '-j', '4'], ppid=100)      # a worker of its pool
        proc(200, ['sh', '-c', 'while pgrep -f "recoder status"; do sleep 5; done'], comm='sh (x) y'); proc(300, ['/usr/bin/python3', '-m', 'recoder', '--json', 'probe', 'demo', 'f'])
        proc(400, ['/usr/bin/python3', '-m', 'recoder', 'cmp', 'demo'], state='Z'); proc(500, ['/usr/bin/python3', '/opt/venv/bin/recoder', 'lint', 'demo']); proc(600, ['vim', 'recoder', 'status']); os.makedirs(d + '/self')
        P = cli.recoder_procs(d)
        assert [(x['pid'], x['cmd'], x['worker']) for x in P] == [(100, 'status', False), (101, 'status', True), (300, 'probe', False), (500, 'lint', False)], P
        assert P[2]['args'] == ['--json', 'probe', 'demo', 'f'] and cli._alive(100, d) and not cli._alive(400, d) and not cli._alive(999, d)
    finally: shutil.rmtree(d, ignore_errors=True)
    ps = cli.build_parser(); a = ps.parse_args(['wait', 'status', 'demo', '--pid', '7', '--pid', '8', '--timeout', '5'])
    assert (a.words, a.pid, a.timeout, a.any, a.interval) == (['status', 'demo'], [7, 8], 5.0, False, 2) and 'wait' in cli.NOCFG and 'wait' in contracts.CONTRACTS
    if not os.path.isdir('/proc/%d' % os.getpid()): return
    p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(0.6)'])
    with report.capture() as buf: r = cli.p_wait(ps.parse_args(['wait', '--pid', str(p.pid), '--interval', '0.2', '--timeout', '20']))
    p.wait(); assert r['ended'] == [p.pid] and r['left'] == [] and not r['timeout'] and 'waiting for %d' % p.pid in buf.getvalue() and 'ended after' in buf.getvalue(), (r, buf.getvalue())
    with report.capture() as buf: r = cli.p_wait(ps.parse_args(['wait', '--pid', str(p.pid)]))
    assert r['ended'] == [] and 'not running' in buf.getvalue() and 'nothing to wait for' in buf.getvalue(), buf.getvalue()
    with report.capture() as buf: r = cli.p_wait(ps.parse_args(['wait', '--pid', str(os.getpid()), '--interval', '0.2', '--timeout', '0.5']))
    assert r['timeout'] and r['_exit'] == 3 and r['left'] == [os.getpid()] and 'timeout after' in buf.getvalue(), r
    with report.capture() as buf: r = cli.p_wait(ps.parse_args(['wait', 'crossport', 'no-such-target-xyzzy']))            # a recoder command by its name, none of them running
    assert r == dict(waited=r['waited'], ended=[], gone=[], left=[], timeout=False, mine=r['mine'], skipped=[]) and 'nothing to wait for' in buf.getvalue()
    with report.capture() as buf: r = cli.p_wait(ps.parse_args(['wait', 'no-such-command-word-xyzzy']))                   # a word that is no recoder command and that none carries: refused with the usage (it used to end with "nothing to wait for")
    if cli.wait_words(): assert r.get('_exit') == 2 and 'names no recoder command' in buf.getvalue() and cli.WAIT_USAGE in buf.getvalue(), (r, buf.getvalue())
    else: assert r.get('_exit') == 2 and 'are switched off here' in buf.getvalue() and cli.WAIT_USAGE in buf.getvalue(), (r, buf.getvalue())      # (a project that takes no words refuses every one)

def j3_variants_tell_function_order_and_lost_matches():
    """`recoder variants` says what a variant does to the functions it does not watch: `num A→B` when the functions of a CU are
    emitted in an order further from (or nearer to) the original's - with the functions that changed places against the baseline
    (core.code_state order, variants._orderchg) -, and `LOST MATCH: f` in front of the cells when a function of the CU that
    matched does not any more. A variant that is closer, or a new match, and pays with either is `mixed`: an edit in one function
    of a large CU can move another one or push it over the inlining budget, and the table of the watched functions alone hid it."""
    from .. import variants as V, fcmp
    from . import demo
    Vd = V.verdict
    assert Vd(False, False, 0, False, -5) == 'better' and Vd(False, False, 0, False, -5, num_away=True) == 'mixed' and Vd(False, False, 0, False, -5, lost=True) == 'mixed'
    assert Vd(False, False, 0, True, -5) == 'match' and Vd(False, False, 0, True, -5, num_away=True) == 'mixed' and Vd(False, False, 0, True, -5, lost=True) == 'mixed'      # a match gained and one lost (dcu 0): mixed
    assert Vd(False, False, -1, False, -5, lost=True) == 'worse' and Vd(False, False, 0, False, 3, num_away=True) == 'worse' and Vd(False, False, 0, False, 0, num_away=True) == 'worse' and Vd(False, False, 0, False, 0) == 'same'      # (the watched functions as far as before and the order further: worse - it used to be `same`)
    assert Vd(False, False, 0, False, -5, sign_away=True, num_away=True) == 'suspect' and Vd(True, False, 0, False, 0, num_away=True) == 'no-change'
    b = dict(code=dict(order=['a', 'b', 'c', 'd', 'e'])); link = {k: k for k in 'abcde'}
    assert V._orderchg(b, dict(code=dict(order=['a', 'b', 'c', 'd', 'e'])), link, 'x') == [] and V._orderchg(b, dict(code={}), link, 'x') is None and V._orderchg(dict(), b, link, 'x') is None
    assert V._orderchg(b, dict(code=dict(order=['a', 'c', 'd', 'b', 'e'])), link, 'x') == [dict(func='b', cu='x', by=2)]                              # one function two places further back
    assert V._orderchg(b, dict(code=dict(order=['e', 'a', 'b', 'c', 'd'])), link, 'x') == [dict(func='e', cu='x', by=-4)]
    assert V._orderchg(b, dict(code=dict(order=['a', 'c.part.1', 'b', 'd', 'new'])), dict(link, c='c.part.1'), 'x') == [dict(func='b', cu='x', by=1)]      # a clone under another number is the same function; one only one side has does not count
    if demo.have_fixtures():
        st = core.code_state(demo.fix('util.o')); assert st['order'] and set(st['order']) == set(st['funcs']) and len(st['order']) == len(set(st['order'])), st['order']
    assert core.CODE_VERSION >= 4 and "'|fcmp%d|code%d' % (fcmp.VERSION, core.CODE_VERSION)" in inspect.getsource(search.evaluate)                    # (a result cached without the order is compiled again)
    cell = lambda d: dict(state='DIFF', osize=8, rsize=8, dist=d, d=d, bt=0, pool=0, rows=0, lines=0)
    row = dict(name='v1', judge='mixed', cu={'c': [3, 4]}, dcu=0, funcs={'f': cell(3)}, drows=0, dline=0, rowchg=[], scopechg=None, moved=0, lostmatch=['g'], num=2, dnum=2,
               order=[dict(func='h', cu='c', by=1)], other=[dict(func='k', cu='c', before='DIFF', after='DIFF', rsize=[8, 12]), dict(func='g', cu='c', before='MATCH', after='DIFF', rsize=[4, 4])])
    res = dict(target='demo', cus=['c'], watched=['f'], base=dict(cu={'c': [3, 4]}, funcs={'f': cell(5)}, num=0), variants=[row, dict(row, name='v2', judge='better', lostmatch=[], other=[], num=0, dnum=0, order=[])], counts={'mixed': 1, 'better': 1}, jobs=3, kept=None)
    T = V.table(res); l1 = next(l for l in T if l.lstrip().startswith('v1')); l2 = next(l for l in T if l.lstrip().startswith('v2'))
    assert 'mixed' in l1 and 'cu 3/4   LOST MATCH: g   f DIFF d3' in l1 and 'num 0→2 (order: h +1)' in l1 and 'also changed: g MATCH->DIFF, k DIFF' in l1, l1                 # the lost match in front, and first among the others
    assert 'num' not in l2 and 'LOST' not in l2 and 'num' not in T[1], (l2, T[1])                                                                                     # nothing is said where nothing moved
    res['base']['num'] = 2; row2 = dict(row, name='v3', judge='better', lostmatch=[], other=[], num=0, dnum=-2, order=[dict(func='h', cu='c', by=-1)]); res['variants'] = [row2]
    T = V.table(res); assert T[1].rstrip().endswith('num 2') and 'num 2→0 (order: h -1)' in T[2], T[1:3]                                                              # ... the baseline says its own num, a variant that brings the order back shows it
    for k in ('lostmatch[]', 'dnum', 'order[{func, cu, by}]', 'emitted in an order further'): assert k in contracts.CONTRACTS['variants'][2], k
    assert 'num A→B' in V.__doc__ and 'LOST MATCH' in V.__doc__

def j4_jump_tables_parse_and_text():
    """`recoder cmp --cases` (switches.py): the option, the contract and the text of a table whose case bodies stand in another
    order in the source - the fixture test (test_fixtures f23) compares real objects."""
    import collections
    from .. import switches as SW, fcmp
    ps = cli.build_parser(); assert ps.parse_args(['cmp', 'u', 'f', '--cases']).cases and not ps.parse_args(['cmp', 'u']).cases
    assert 'cases[{at[' in contracts.CONTRACTS['cmp'][2] and 'switches.attach' in inspect.getsource(cli.p_cmp) and 'cases=' in inspect.getsource(fcmp.fmt).split('"""')[0]
    assert SW._values([1, 2, 6]) == '1,2,6' and SW._values([3, 4, 5, 6, 9]) == '3-6,9' and SW._values([0]) == '0' and SW._values([]) == ''
    assert SW.label(dict(values=[1, 2], default=False)) == '1,2' and SW.label(dict(values=[], default=True)) == 'default' and SW.label(dict(values=[3, 5], default=True)) == '3,5+default'
    C = collections.Counter; assert SW.sim(C(), C()) == 1.0 and SW.sim(C(a=2, b=1), C(a=1, c=1)) == 0.25 and SW.sim(C(a=1), C(b=1)) == 0.0
    assert SW._moved(['4', '0', '1,2,6'], ['4', '1,2,6', '0']) in (['0'], ['1,2,6']) and SW._moved(['a', 'b'], ['a', 'b']) == []
    assert SW._pair_tables([dict(n=5, low=0), dict(n=33, low=4)], [dict(n=33, low=4), dict(n=5, low=0)]) == [(0, 1), (1, 0)]                    # the tables of a function that differs may come in another order
    assert SW._pair_tables([dict(n=5, low=0)], [dict(n=5, low=0), dict(n=7, low=0)]) == [(0, 0), (None, 1)] and SW._pair_tables([dict(n=5, low=0)], [dict(n=6, low=0)]) == [(0, 0)]
    side = lambda at, a, b: dict(at=at, size=16, lines=[a, b], mid=a, file='a.c', entered=[], content=['#1'], calls=[])
    d = dict(at=[0x20, 0x24], n=[3, 3], low=[0, 0], flags=['order', 'layout'], layout=dict(orig=['2', '0', '1'], rebuilt=['2', '1', '0'], same=False),
             order=dict(by='line', file=['a.c', 'a.c'], orig=['1', '0', '2'], rebuilt=['0', '1', '2'], first=[[10, 14, 18], [10, 14, 18]], same=False),
             bodies=[dict(label='0', values=[0], default=False, orig=side(0x40, 14, 16), rebuilt=side(0x60, 10, 12), sim=1.0), dict(label='1', values=[1], default=False, orig=side(0x60, 10, 12), rebuilt=side(0x40, 14, 16), sim=1.0)])
    d['text'] = SW._verdict(d); L = SW.fmt([d], full=False)
    assert 'SOURCE ORDER differs: the case bodies of the original stand in the order 1 → 0 → 2, those of the rebuild 0 → 1 → 2' in L[0] and 'lines of a.c' in L[0] and 'at +0x20 | +0x24' in L[0], L[0]
    assert any('case 0' in l and '+0x40 lines 14-16 | +0x60 lines 10-12' in l for l in L) and 'first lines, original: 1@10  0@14  2@18' in L[-2], L
    assert SW.brief([d]) == 'tables 1 (source order differs, layout differs)' and SW.flags([d], False) == ['order'] and 'another order in the source in 1: f' in SW.summary({'f': [d]}) and SW.summary({}).startswith('jump tables: none')
    same = dict(d, flags=[], order=dict(d['order'], rebuilt=['1', '0', '2'], same=True), layout=dict(orig=['a'], rebuilt=['a'], same=True)); same['text'] = SW._verdict(same)
    assert same['text'] == 'source order as in the original (1 → 0 → 2)' and len(SW.fmt([same], full=False)) == 1 and len(SW.fmt([same], full=True)) == 3              # the rows only where something differs, or for a function asked for
    assert 'every value leads to the same body' in SW.summary({'f': [same]})
    res = dict(funcs=[dict(name='f', grade='match', osize=8, rsize=8, renum=False, at=None, why='', note='', unver=0, cases=[d]), dict(name='g', grade='match', osize=8, rsize=8, renum=False, at=None, why='', note='', unver=0, cases=[same])],
               count=dict(match=2, align=0, diff=0, missing=0, extra=0, renum=0, foreign=0), unver=0)
    T = fcmp.fmt(res, only_bad=True, cases=True); assert 'MATCH  {tables 1 (source order differs, layout differs)}' in T and 'switch 1    at +0x20 | +0x24' in T and '\ng ' not in T, T      # -q keeps a matching function whose tables differ
    assert '{tables' not in fcmp.fmt(res) and 'g ' in fcmp.fmt(res, cases=True)

def k5_wait_limit():
    """One `recoder wait` can be limited (`[wait] limit` of the configuration, RECODER_WAIT_LIMIT): it ends with exit code 3 after
    that many seconds whatever --timeout says, and tells to run it again - a caller that moves a long foreground command to the
    background (an agent harness) never has a wait that goes on unseen."""
    old = os.environ.get('RECODER_WAIT_LIMIT')
    try:
        os.environ['RECODER_WAIT_LIMIT'] = '0.4'; assert cli.wait_limit() == 0.4
        ps = cli.build_parser()
        if os.path.isdir('/proc/%d' % os.getpid()):
            for tm in ('500', '0'):                                  # a long timeout and no timeout at all: both end at the limit
                with report.capture() as buf: r = cli.p_wait(ps.parse_args(['wait', '--pid', str(os.getpid()), '--interval', '0.2', '--timeout', tm]))
                assert r['timeout'] and r['_exit'] == 3 and r['limit'] == 0.4 and r['waited'] < 5 and 'run the same wait again' in buf.getvalue() and 'one wait is limited to 0 s' not in buf.getvalue() and 'RECODER_WAIT_LIMIT' in buf.getvalue(), (r, buf.getvalue())
            os.environ['RECODER_WAIT_LIMIT'] = '60'
            with report.capture() as buf: r = cli.p_wait(ps.parse_args(['wait', '--pid', str(os.getpid()), '--interval', '0.2', '--timeout', '0.4']))
            assert r['timeout'] and 'run the same wait again' in buf.getvalue() and 'limited' not in buf.getvalue(), buf.getvalue()                 # (the timeout of the caller itself: no word about a limit)
        os.environ['RECODER_WAIT_LIMIT'] = 'x'; assert cli.wait_limit() == 0.0
        os.environ['RECODER_WAIT_LIMIT'] = '0'; assert cli.wait_limit() == 0.0
    finally:
        if old is None: os.environ.pop('RECODER_WAIT_LIMIT', None)
        else: os.environ['RECODER_WAIT_LIMIT'] = old
    h = inspect.getsource(cli.build_parser)
    assert '--timeout 150' in h and 'RECODER_WAIT_LIMIT' in h and 'limit' in contracts.CONTRACTS['wait'][2] and '[wait]' in config.__doc__

def m1_tables_one_side_has():
    """`recoder cmp --cases`: a table only one side has (the other decides the switch by compares) is told with its bodies - each
    carries that one side - and the text of it is written like any other (it raised KeyError: 'rebuilt' for a whole unit); the
    value outside the table goes where a conditional jump falls through to, not to a branch in front of the bound compare (the
    fixture test f24 reads real code)."""
    from .. import switches as SW
    side = lambda at: dict(at=at, size=16, lines=[10, 12], mid=10, file='a.c', entered=[], content=['#1', 'sink()'], calls=[])
    for key, flag, col in (('orig', 'original only', '+0x40 lines 10-12 | -'), ('rebuilt', 'rebuilt only', '- | +0x40 lines 10-12')):
        d = dict(at=[0x20, None] if key == 'orig' else [None, 0x20], n=[3, None] if key == 'orig' else [None, 3], low=[0, None] if key == 'orig' else [None, 0], order=None, layout=None, flags=[flag],
                 bodies=[{'label': '0', 'values': [0], 'default': False, key: side(0x40)}, {'label': 'default', 'values': [], 'default': True, key: dict(side(0x60), entered=['0', '1'])}],
                 text='the %s alone has this table' % ('original' if key == 'orig' else 'rebuild'))
        L = SW.fmt([d], full=False); assert len(L) == 3 and 'values 0..2, 2 bodies' in L[0] and col in L[1].replace('   ', ' ').replace('  ', ' ') and 'case 0' in L[1], L
        assert '2 other bodies run into it' in L[2] and SW.brief([d]) == 'tables 1 (%s)' % flag and SW.flags([d], False) == [flag] and ('a table the %s alone has in 1: f' % ('original' if key == 'orig' else 'rebuild')) in SW.summary({'f': [d]})
    src = inspect.getsource(SW.tables); assert 'if I.cc and n + 1 < len(ins)' in src and 'kc + 1 if kc is not None' in src and "'push'" in src     # (the default: the fall-through of a conditional jump; the low value across a prologue)

def m2_wait_sessions():
    """`recoder wait <word>` looks at every recoder command of the machine, another session's too (another agent runs `recoder status`
    as well). --mine narrows the words and --any to the commands whose environment has the same RECODER_CONTAINER_PREFIX as this
    one; `[wait] mine` / RECODER_WAIT_MINE make that the default, --all undoes it; what is left out, or taken in from another
    session, is said. --pid is never narrowed."""
    ps = cli.build_parser(); a = ps.parse_args(['wait', 'status', '--mine']); assert a.mine and not a.all and ps.parse_args(['wait', 'status', '--all']).all
    old = {k: os.environ.get(k) for k in ('RECODER_WAIT_MINE', 'RECODER_CONTAINER_PREFIX')}
    try:
        os.environ.pop('RECODER_WAIT_MINE', None)
        base = cli.wait_mine(ps.parse_args(['wait', 'x']))                                  # (what the configuration of the run says)
        os.environ['RECODER_WAIT_MINE'] = '1'; assert cli.wait_mine(ps.parse_args(['wait', 'x'])) and not cli.wait_mine(ps.parse_args(['wait', 'x', '--all']))
        os.environ['RECODER_WAIT_MINE'] = '0'; assert not cli.wait_mine(ps.parse_args(['wait', 'x'])) and cli.wait_mine(ps.parse_args(['wait', 'x', '--mine']))
        if not os.path.isdir('/proc/%d' % os.getpid()): return
        assert cli.proc_session(os.getpid()) == (old['RECODER_CONTAINER_PREFIX'] or '') and cli.proc_session(2 ** 22 + 12345) is None
        os.environ['RECODER_CONTAINER_PREFIX'] = 'k5a_'; word = 'xyzzy%d' % os.getpid()
        # a fake recoder command (`python -c ... -m recoder status <word>`), started by a process between that is none: the child of a
        # recoder command is one of its workers (this test may run below `recoder selftest`), and a wait leaves workers out
        mid = 'import subprocess, sys; subprocess.call([sys.executable, "-c", "import time; time.sleep(%s)", "-m", "recoder", "status", "%s"])'
        fake = lambda secs, pfx: subprocess.Popen([sys.executable, '-c', mid % (secs, word)], env=dict(os.environ, RECODER_CONTAINER_PREFIX=pfx))
        started = [fake(1.5, 'k5a_'), fake(4.0, 'k5b_')]; pids = []
        try:
            import time
            for _ in range(40):
                P = {x['session']: x for x in cli.recoder_procs() if word in x['args']}
                if {'k5a_', 'k5b_'} <= set(P): break
                time.sleep(0.1)
            assert {'k5a_', 'k5b_'} <= set(P) and not P['k5a_']['worker'] and not P['k5b_']['worker'], P
            mine, other = P['k5a_']['pid'], P['k5b_']['pid']; pids = [mine, other]
            with report.capture() as buf: r = cli.p_wait(ps.parse_args(['wait', 'status', word, '--mine', '--interval', '0.2', '--timeout', '20']))
            t = buf.getvalue(); assert r['ended'] == [mine] and r['skipped'] == [other] and r['mine'] and not r['timeout'] and cli._alive(other), (r, t)
            assert 'not waited for (--mine: 1 matching command(s) of another session' in t and '--all waits for them too' in t, t
            with report.capture() as buf: r = cli.p_wait(ps.parse_args(['wait', 'status', word, '--all', '--interval', '0.2', '--timeout', '0.6']))      # every session: the other one is waited for, and marked
            t = buf.getvalue(); assert r['timeout'] and r['left'] == [other] and not r['mine'] and '[another session]' in t and '--mine waits for the commands of this session only' in t, (r, t)
            with report.capture() as buf: r = cli.p_wait(ps.parse_args(['wait']))
            run = {x['pid']: x for x in r['running']}; assert run[other]['mine'] is False and run[other]['session'] == 'k5b_' and 'another session: RECODER_CONTAINER_PREFIX=k5b_' in buf.getvalue(), r
        finally:
            for q in pids:
                try: os.kill(q, 9)
                except OSError: pass
            for q in started:
                if q.poll() is None: q.kill()
                q.wait()
    finally:
        for k, v in old.items():
            if v is None: os.environ.pop(k, None)
            else: os.environ[k] = v
    h = inspect.getsource(cli.build_parser); assert '--mine' in h and 'RECODER_WAIT_MINE' in h and 'mine' in contracts.CONTRACTS['wait'][2] and 'mine' in config.__doc__

TS_L = '''#include "util.h"
static long pick(unsigned int n) { return n + 1; }
int gather(int k)
{
\tint cnt; unsigned int buf[2]; long kind; unsigned int raw;
\tint a, b;
\tfd = pick(k); buf[0] = cnt; kind = buf[0]; raw = kind + helper2(k);
\ta = b = raw;
\treturn a + b + grab(k);
}
'''
TS_LH = 'static inline int grab(int v) { return v * 2; }\nextern int helper2(int v);\n'

def m3_type_sweep_combinations_and_callees():
    """recoder variants --types --combine / --callees: the variants are built from sites, so several changes of one source line are
    one new line - `--combine line` gives every combination of the types of the variables a line declares (what the edits of
    `--emit` cannot be put together to: each replaces the whole line), `--combine K` every combination of up to K sites;
    `--callees` takes the return type and the parameters of the functions called (defined in the same file or a header) into the
    sweep. One site per variant stays what it was."""
    from .. import variants as V, typesweep as TS
    keep = core.TARGETS.get('zz'); core.TARGETS['zz'] = dict(cxxnames=True, cus={'codec': 'src/codec.c'})
    try:
        F = {'codec.c.src': TS_L, 'util.h.src': TS_LH}; ap = lambda e: V.apply_edits(F, [V._edit(x, None, 't') for x in e])
        line = lambda G, n: G['codec.c.src'].split('\n')[n - 1]
        one = TS.sweep('zz', ['gather'], F=F, mdl='ilp32', kinds=['local'], to='all'); n1 = [n for n, e, m in one['variants']]
        assert len(n1) == 12 + 9 and 'gather.L5.kind.uint' in n1 and 'gather.L6.all.long' in n1 and not any('+' in n for n in n1), n1
        sw = TS.sweep('zz', ['gather'], F=F, mdl='ilp32', kinds=['local'], to='all', combine='line'); v = {n: (e, m) for n, e, m in sw['variants']}
        assert list(v)[:len(n1)] == n1 and {n: v[n][0] for n in n1} == {n: e for n, e, m in one['variants']}                                  # the single sites first, as without --combine
        L5 = [n for n in v if '+' in n and 'L5.' in n]; L6 = [n for n in v if '+' in n and 'L6.' in n]
        assert len(L5) == 243 and len(L6) == 9 and not [n for n in v if 'L5.' in n and 'L6.' in n] and not [n for n in L6 if '.all.' in n], (len(L5), len(L6))
        grid = set()
        for n in [x for x in v if 'L5.' in x]:
            G, err = ap(v[n][0]); assert err is None, (n, err)
            grid.add(line(G, 5)); assert G['codec.c.src'].count('\n') == TS_L.count('\n') and line(G, 6) == line(F, 6)
        assert len(grid) == 4 ** 4 - 1 and line(F, 5) not in grid                                                                             # every type combination of the four variables but the one that is there
        G, err = ap(v['gather.L5.kind.uint+L5.raw.int'][0]); assert err is None and line(G, 5) == '\tint cnt; unsigned int buf[2]; unsigned int kind; int raw;', line(G, 5)
        G, err = ap(v['gather.L5.cnt.ulong+L5.buf.long+L5.kind.int+L5.raw.long'][0]); assert line(G, 5) == '\tunsigned long cnt; long buf[2]; int kind; long raw;', line(G, 5)
        G, err = ap(v['gather.L6.a.long+L6.b.uint'][0]); assert line(G, 6) == '\tlong a; unsigned int b;', line(G, 6)
        G, err = ap(v['gather.L6.a.long+L6.b.long'][0]); assert line(G, 6) == '\tlong a, b;', line(G, 6)                                    # (neighbours of one type stay one declaration)
        m = v['gather.L5.kind.uint+L5.raw.int'][1]
        assert m['kind'] == 'combo' and m['what'] == 'kind+raw' and m['old'] == 'long, unsigned int' and m['new'] == 'unsigned int, int' and m['flip'] and m['line'] == 5 and len(m['parts']) == 2 and m['now'].endswith('unsigned int kind; int raw;'), m
        assert 'combo kind+raw: long, unsigned int → unsigned int, int (signedness)' in V._fmt_types(m) and any(x.startswith('combinations (--combine line): 252 of the 273') for x in sw['notes']), sw['notes']
        # a number: every combination of up to K sites of the whole sweep - across lines too; the whole declaration never with one of its variables
        s2 = TS.sweep('zz', ['gather'], F=F, mdl='ilp32', kinds=['local'], to='width', combine=2); v2 = {n: (e, m) for n, e, m in s2['variants']}
        assert 'gather.L5.cnt.long+L6.a.long' in v2 and 'gather.L5.cnt.long+L5.buf.ulong' in v2 and not [n for n in v2 if 'L6.all' in n and ('L6.a.' in n or 'L6.b.' in n)], sorted(v2)[:6]
        G, err = ap(v2['gather.L5.cnt.long+L6.a.long'][0]); assert err is None and line(G, 5).startswith('\tlong cnt; unsigned int buf[2];') and line(G, 6) == '\tlong a; int b;', (err, G and line(G, 6))
        assert len(v2) == 7 + (6 * 5 // 2 + 6 * 1 - 0 - 2) and all(ap(e)[1] is None for e, m in v2.values()), len(v2)                       # 7 single ones; pairs of the 7 sites less the two of `all` with its own variables
        both = TS.sweep('zz', ['gather'], F=F, mdl='ilp32', kinds=['local'], to='width', combine=['line', '2']); assert set(v2) <= {n for n, e, m in both['variants']} and 'gather.L5.cnt.long+L5.buf.ulong+L5.kind.int+L5.raw.ulong' in {n for n, e, m in both['variants']}
        P = TS._File('x.c', 'int a, b;\nint c; long d;\n'); sp = dict(qs=0, end=8, parts=[('a', 'plain', 'a'), ('b', 'plain', 'b')], quals='', ty='int')
        assert TS._render([[('split', P, 0, dict(sp, n=0), 'long')], [('split', P, 0, dict(sp, n=1), 'unsigned int')]])[P][0] == 'long a; unsigned int b;'
        assert TS._render([[('sub', P, 0, 0, 3, 'long')], [('split', P, 0, dict(sp, n=1), 'long')]]) is None and TS._render([[('split', P, 0, dict(sp, n=1), 'long')], [('split', P, 0, dict(sp, n=1), 'int')]]) is None
        assert TS._render([[('sub', P, 1, 0, 3, 'unsigned int')], [('sub', P, 1, 7, 11, 'int')]])[P][1] == 'unsigned int c; int d;'      # two stretches of one line: from the right, the columns stay true
        # the functions called: return type and parameters of what is defined in the file or a header - not what is only declared, not their locals
        sc = TS.sweep('zz', ['gather'], F=F, mdl='ilp32', kinds=['ret'], to='width', callees=1); vc = {n: (e, m) for n, e, m in sc['variants']}
        assert list(vc) == ['gather.ret.long', 'pick.ret.int', 'pick.arg.n.ulong', 'grab.ret.long', 'grab.arg.v.long'], list(vc)
        assert sc['funcs']['callee:pick']['callee_of'] == 'gather' and sc['funcs']['callee:grab']['file'] == 'util.h.src' and 'callee:helper2' not in sc['funcs'] and sc['funcs']['gather']['variants'] == 1, sc['funcs']
        G, err = ap(vc['pick.ret.int'][0]); assert err is None and 'static int pick(unsigned int n)' in G['codec.c.src']
        G, err = ap(vc['grab.arg.v.long'][0]); assert err is None and G['util.h.src'].startswith('static inline int grab(long v)') and G['codec.c.src'] == TS_L
        assert not TS.sweep('zz', ['gather'], F=F, mdl='ilp32', kinds=['ret'], to='width')['funcs'].get('callee:pick')
        sp2 = TS.sweep('zz', ['gather'], F=F, mdl='ilp32', kinds=['ret'], to='width', callees=1, combine=2); n2 = [n for n, e, m in sp2['variants']]
        assert 'gather.ret.long+pick.ret.int' in n2 and 'pick.ret.int+arg.n.ulong' in n2 and len(n2) == 5 + 10, n2                          # (another function: its name in front; the same one: the site alone)
        G, err = ap(dict((n, e) for n, e, m in sp2['variants'])['pick.ret.int+arg.n.ulong']); assert err is None and 'static int pick(unsigned long n)' in G['codec.c.src']
        for bad, why in ((dict(combine='lines'), '--combine'), (dict(combine=1), '--combine'), (dict(combine='line', to='all', limit=40), '--limit')):
            try: TS.sweep('zz', ['gather'], F=F, mdl='ilp32', kinds=['local'], **bad); raise AssertionError('accepted %r' % (bad,))
            except TS.SweepError as e: assert why in str(e), e
        spec = V.empty_spec(); rs = V.read_sources; V.read_sources = lambda t, srcdir=None: dict(F)
        try:
            V.with_types('zz', spec, ['gather'], kinds=['local'], to='sign', combine=['line'], take=['gather.L5.kind.ulong+L5.raw.int'])
            assert len(spec['base']) == 1 and 'unsigned long kind; int raw;' in spec['base'][0]['new'] and 'gather.L5.kind.long+L5.raw.uint' in [n for n, e, x in spec['variants']], [n for n, e, x in spec['variants']][:6]
            sp3 = V.empty_spec(); sw3 = V.with_types('zz', sp3, ['gather'], kinds=['ret'], callees=1); assert any('pick (called by gather)' in x for x in sp3['notes']), sp3['notes']
        finally: V.read_sources = rs
    finally:
        if keep is None: core.TARGETS.pop('zz', None)
        else: core.TARGETS['zz'] = keep
    ps = cli.build_parser(); a = ps.parse_args(['variants', 'demo', '--types', 'f', '--combine', 'line,2', '--callees', '--limit', '50'])
    assert a.combine == ['line,2'] and a.callees == 1 and a.limit == 50 and ps.parse_args(['variants', 'demo', '--types', 'f', '--callees', '2']).callees == 2 and ps.parse_args(['variants', 'demo', '--types', 'f']).callees == 0
    try: cli.p_variants(ps.parse_args(['variants', next(iter(core.TARGETS), 'demo'), 'spec.py', '--combine', 'line'])); raise AssertionError('--combine without --types')
    except SystemExit as e: assert '--combine belongs to --types' in str(e.code) or 'no target' in str(e.code), e.code
    assert '--combine line' in V.__doc__ and '--callees' in V.__doc__ and 'combine' in TS.__doc__ and 'callees' in TS.__doc__
    assert "spec['watch_named']" in inspect.getsource(cli.p_variants) and "spec.get('watch_named')" in inspect.getsource(V.run)      # (--callees: the named functions stay the watched ones - where they have a symbol)

def m4_stack_frames():
    """The stack frame of a function against the original's (frames.py): `frame A/B` - the bytes the prologue takes from sp -
    and `slots N/M` - the sp offsets of the original that the aligned instructions pair with another offset of the rebuild; a
    slot that only moved with a larger frame does not count. In the cells of `recoder variants` (a figure the variant changes
    reads `308→316`), below them with --rows, and behind the grade of `recoder cmp --frames`. The fixture test f25 reads real code."""
    from .. import frames as FR, variants as V, fcmp
    K = lambda *ks: [(4 * i, (k,), s) for i, (k, s) in enumerate(ks)]
    a = dict(frame=64, push=8, ins=K(('ld', 4), ('add', 36), ('st', 4), ('mov', None), ('ld', 36), ('st', 8)))
    b = dict(frame=64, push=8, ins=K(('ld', 36), ('add', 4), ('st', 36), ('mov', None), ('ld', 4), ('st', 8)))
    c = FR.compare(a, b); assert c == dict(frame=[64, 64], push=[8, 8], slots=2, of=3, pairs=[[4, 36, 2, 2], [36, 4, 2, 2]], unpaired=[0, 0]), c
    assert FR.brief(c) == 'frame 64 slots 2/3' and FR.lines(c) == ['sp+4 → sp+36 (2 of 2 uses)', 'sp+36 → sp+4 (2 of 2 uses)'] and FR.compare(a, a)['slots'] == 0 and FR.brief(FR.compare(a, a)) == 'frame 64'
    big = dict(frame=88, push=12, ins=K(('ld', 28), ('add', 60), ('st', 28), ('mov', None), ('ld', 60), ('st', 8), ('x', 16)))      # 24 bytes more: every slot above moved with the frame, the one at the bottom stayed
    d = FR.compare(a, big); assert d['frame'] == [64, 88] and d['slots'] == 0 and d['of'] == 3 and d['unpaired'] == [0, 1] and FR.brief(d) == 'frame 64/88 push 8/12', (d, FR.brief(d))
    assert FR.brief(d, base=c) == 'frame 64/64→88 push 8/12 slots 2→0/3' and FR.brief(c, base=c) == 'frame 64 slots 2/3' and FR.brief(None) == '' and 'not paired: 0 slot(s) only the original uses, 1 only the rebuild' in FR.lines(d)
    assert FR.brief(dict(c, frame=[None, 64])) == 'frame -/64 slots 2/3'                                                              # (a form of the prologue that is not read)
    cell = lambda fr, st='DIFF': dict(state=st, osize=100, rsize=104, dist=7, d=7, bt=0, pool=0, rows=0, lines=0, frame=fr['frame'], push=fr['push'], slots=fr['slots'], slots_of=fr['of'], slot_pairs=fr['pairs'], slots_unpaired=fr['unpaired'])
    assert V._fmt_cell(cell(c)) == 'DIFF d7 bt0 100/104 frame 64 slots 2/3' and V._fmt_cell(cell(d), cell(c)).startswith('DIFF d7 bt0 100/104 frame 64/64→88 push 8/12 slots 2→0/3'), (V._fmt_cell(cell(c)), V._fmt_cell(cell(d), cell(c)))
    assert V._frame_lines(str, 'f', cell(c)) == ['      f slots 2/3 (original → rebuild): sp+4 → sp+36 (2 of 2 uses); sp+36 → sp+4 (2 of 2 uses)'] and V._frame_lines(str, 'f', cell(c), cell(c)) == [] and V._frame_lines(str, 'f', cell(FR.compare(a, a))) == []
    r = dict(funcs={'f': [100, 104, 'DIFF']}, fdiff={'f': [100, 104, 7, 7, 0, 0]}, frames={'f': c}); cc = V._cell(r, 'f'); assert cc['frame'] == [64, 64] and cc['slots'] == 2 and cc['slots_of'] == 3 and cc['slot_pairs'][0] == [4, 36, 2, 2], cc
    assert 'frame' not in V._cell(dict(funcs={'f': [100, 100, 'MATCH']}, frames={'f': c}), 'f') and 'frame' not in V._cell(dict(funcs={'f': [100, 104, 'DIFF']}, fdiff={'f': [100, 104, 7, 7, 0, 0]}), 'f')
    assert core.CODE_VERSION >= 5 and 'frames.state(core.orig(t), o' in inspect.getsource(search.evaluate) and 'slots N/M' in V.__doc__ and 'frame A/B' in V.__doc__
    ps = cli.build_parser(); assert ps.parse_args(['cmp', 'u', '--frames']).frames and not ps.parse_args(['cmp', 'u']).frames and 'frame{frame[' in contracts.CONTRACTS['cmp'][2] and 'slots' in contracts.CONTRACTS['variants'][2]
    res = dict(funcs=[dict(name='f', osize=8, rsize=8, grade='diff', renum=False, at=4, why='bytes', note='', unver=0, frame=c)], count=dict(match=0, align=0, diff=1, missing=0, extra=0, renum=0, foreign=0), unver=0)
    t = fcmp.fmt(res, frames=True); assert '[frame 64 slots 2/3]' in t and 'slots (original → rebuild): sp+4 → sp+36 (2 of 2 uses)' in t and '[frame' not in fcmp.fmt(res), t

def m5_lint_inlined_destructor():
    """lint v12: `E always follows X` on one side only, where E is a destructor the other side has inlined - the inlined body of
    ~string still calls _M_destroy on a path of its own, and every X site of that side can reach such a call - is the same
    destructor as a call here and as its body there: grade C (`call always followed by (inlined on the other side)`), not B, so
    it is no reason for `apply-patch` to refuse. Without that call on the other side it stays the B finding it was."""
    from .. import lint
    import collections
    D, A, M = '_ZNSsD1Ev', '_ZNSs6assignEPKcj', '_ZNSs4_Rep10_M_destroyERKSaIcE'
    def side(follow=(), mfol=(), calls=(D, A, M)):
        c = {k: set() for k in lint.CATS}; c['inl'] = []; c['ord'] = []; c['cnt'] = collections.Counter({n: 1 for n in calls}); c['call'] = set(calls)
        c['pkey'] = {(A, None), (D, None)}; c['follow'] = set(follow); c['mfol'] = set(mfol); c['aloc'] = set(); c['rk'] = {}; return c
    item = ((A, None), (D, None))
    d = lint._diff(side([item]), side([], [((A, None), M)])); assert 'follow' not in d and d['finl'] == ([item], []), d
    d = lint._diff(side([], [((A, None), M)]), side([item])); assert 'follow' not in d and d['finl'] == ([], [item]), d                   # the other way round: the rebuild calls, the original has it inlined
    d = lint._diff(side([item]), side([], [])); assert d.get('follow') == ([item], []) and 'finl' not in d, d                            # no _M_destroy that X can reach on the other side: the finding stays
    other = ((A, None), ('free', None)); d = lint._diff(side([item, other], calls=(D, A, M, 'free')), side([], [((A, None), M)], calls=(D, A, M, 'free')))
    assert d['finl'] == ([item], []) and 'follow' not in d or d.get('follow'), d                                                             # (a follower that is no such destructor is judged as before)
    assert lint.VERSION >= 12 and lint.GRADE['finl'] == 'C' and lint.GRADE['follow'] == 'B' and 'finl' in lint.CATS and lint.INLINED[D] == M and 'inlined on the other side' in lint.CATNAME['finl']
    assert lint.keyset(dict(finl=([item], []))) == set() and len(lint.keyset(dict(follow=([item], [])))) == 1 and lint._fmt_item('finl', item) == '%s after %s' % (D, A)
    F = lint.Facts(); F.mayafter.add(((A, None), M)); G = F.copy(); H = lint.Facts(); H.merge(G); assert G.mayafter == F.mayafter == H.mayafter

def m6_bool_results_of_callees():
    """`recoder exec`: which callees return bool is read from the sources (declarations and definitions with the result type bool;
    a name declared in two ways is not) and from the debug information; such a call out is answered with 0 / 1 only, unless
    `[exec] bool_returns = false` / --no-bool-returns (test_exec e22 runs the fixture)."""
    from .. import emulib, execcmp as X
    T = '''bool ready(int x);
static inline bool   quick (void) { return true; }
int count(int x);
bool Box::full() const { return n > 7; }
int Box::size() const { return n; }
   virtual bool open(const char *name) = 0;
bool twice(int a);
int twice(double a);
/* bool hidden(int); */
bool *where(bool *p);
    return ready(3);
    bool flag = ready(4);
_Bool c_style(void);
'''
    b = emulib.bool_results(T)
    assert b['ready'] == {True} and b['quick'] == {True} and b['count'] == {False} and b['Box::full'] == {True} and b['full'] == {True} and b['size'] == {False} and b['open'] == {True} and b['c_style'] == {True}, b
    assert b['twice'] == {True, False} and b['where'] == {False} and 'hidden' not in b and 'flag' not in b, b
    sg = emulib.Sigs(None, False); sg.bools = b
    assert sg.isbool('ready') and sg.isbool('_Z5readyi') and sg.isbool('_ZNK3Box4fullEv') and sg.isbool('ready.constprop.3') and not sg.isbool('count') and not sg.isbool('twice') and not sg.isbool('_ZNK3Box4sizeEv') and not sg.isbool('nowhere')
    sg2 = emulib.Sigs(None, False); sg2.bools = dict(b, **{'Other::full': {False}}); assert sg2.isbool('_ZNK3Box4fullEv') and not sg2.isbool('_ZNK5Other4fullEv')      # the qualified name decides where the sources have one
    assert emulib.BOOLVALS == (0, 1) and 'bool_returns' in inspect.getsource(X.options) and 'bool_sources' in inspect.getsource(X.sigs_for) and 'boolret' in inspect.getsource(emulib.Lib.stub)
    ps = cli.build_parser(); assert ps.parse_args(['exec', 'u', '--no-bool-returns']).no_bool_returns and not ps.parse_args(['exec', 'u']).no_bool_returns
    assert 'bool_returns' in config.__doc__ and 'bool_calls' in contracts.CONTRACTS['exec'][2]

def _fake_cc1_code(extra_pred=None, one_site=False):
    """_fake_cc1('elf32') with code behind the table, shaped like the part of predict.c that tools/expectpatch.find_split reads: a
    function that reads the hit-rate column of the table, and calls of it with the predictor as a constant argument on the stack -
    "__builtin_expect" (6) with the outcome 0 and with the outcome 1, another predictor (11), and extra_pred when given."""
    import struct
    from ..tools import expectpatch as X
    b = bytearray(_fake_cc1('elf32')); at = X.find(bytes(b)); tab = 0x400000 + at['offset'] - 4 - 6 * 12
    b += b'\x90' * (-len(b) % 16); fn = len(b)
    b += b'\x8b\x4c\x24\x08' + b'\x8b\x14\x95' + struct.pack('<I', tab + 4) + b'\xc3'                 # mov ecx, [esp+8] ; mov edx, [edx*4 + table + 4] ; ret
    b += b'\x90' * 5
    def call(pred, outcome):
        nonlocal b
        b += b'\xc7\x44\x24\x08' + struct.pack('<I', outcome) + b'\xc7\x44\x24\x04'; at_ = len(b); b += struct.pack('<I', pred) + b'\x89\x3c\x24'
        b += b'\xe8' + struct.pack('<i', fn - (len(b) + 5)) + b'\x90\x90\x90'; return at_
    zero = call(6, 0); one = None if one_site else call(6, 1); call(11, 1)
    if extra_pred is not None: call(extra_pred, 1)
    struct.pack_into('<II', b, 52 + 16, len(b), len(b))                                                  # the loaded range covers the code too
    return bytes(b), zero, one

def m7_isolate_pruning_and_marked_probability():
    """`recoder isolate` without a compiler. Pruning: the function under test and what its text names stay, every other function
    body goes - a plain function becomes a declaration, a member function is removed -, the lines keep their numbers,
    preprocessor lines and pins stay; level `data` also keeps the functions that touch static data. The marker is one the
    neutral macro leaves alone. A hit rate for the non-zero expectation alone: tools/expectpatch.find_split finds the two calls
    that predict an expectation and a free first-match entry in front of "__builtin_expect"; the copy changes one byte of code
    and that entry's hit rate; the plug-in turns --recoder-marked-probability=N into -B<copy>."""
    import struct
    from .. import isolate as IS, srctext
    from ..tools import expectpatch as X
    C = ('#include <stdio.h>\nstatic int counter;\nstatic int helper(int x)\n{\n    return x + 1;\n}\nint other(int a)\n{\n#if 1\n    static int memo;\n#endif\n    memo += a;\n    return memo;\n}\n'
         'int unrelated(int a) {\n    return a * 2;   /* } */\n}\n@40\nint bump(void)\n{\n    return ++counter;\n}\nint target(int a)\n{\n    if (a > 3 && helper(a)) return 1;\n    return 0;\n}\n')
    L = C.split('\n'); sp = IS.spans(L); assert [x[4] for x in sp] == ['helper', 'other', 'unrelated', 'bump', 'target'] and sp[2][1:4] == (14, 21, 16), sp
    a, b = srctext.find_func(L, 'target')
    mods, info = IS.prune({'m.c': C}, 'm.c', a, b, 'closure'); N = mods['m.c'].split('\n')
    assert len(N) == len(L) and info['kept'] == 2 and info['stripped'] == 3 and info['functions'] == 5 and info['kept_names'] == ['helper', 'target'], info
    assert N[2:6] == L[2:6] and N[a:b + 1] == L[a:b + 1] and N[6] == 'int other(int a)' and N[7] == ';' and N[8] == '#if 1' and N[9] == '' and N[10] == '#endif' and N[11:14] == ['', '', ''], N[:14]
    assert N[14] == 'int unrelated(int a) ;' and N[15] == N[16] == '' and N[17] == '@40' and N[18] == 'int bump(void)' and N[19] == ';', N[14:20]
    mods, info = IS.prune({'m.c': C}, 'm.c', a, b, 'data'); N = mods['m.c'].split('\n')                 # a function-local static, a variable of the file: those functions stay
    assert info['kept_names'] == ['bump', 'helper', 'other', 'target'] and N[6:14] == L[6:14] and N[18:22] == L[18:22] and N[14] == 'int unrelated(int a) ;', (info, N[14])
    assert IS.prune({'m.c': C}, 'm.c', a, b, 'unit') == ({}, dict(level='unit', functions=None, kept=None, stripped=0, kept_names=[]))
    P = 'struct K { int a; K(); int m(int); };\nK::K() : a(1)\n{\n}\nint K::m(int x)\n{\n    return x + a;\n}\ntemplate <class T> T twice(T v)\n{\n    return v + v;\n}\nint target(int v)\n{\n    return v + 1;\n}\n'
    LP = P.split('\n'); a2, b2 = srctext.find_func(LP, 'target'); mods, info = IS.prune({'k.cpp': P}, 'k.cpp', a2, b2, 'closure'); N = mods['k.cpp'].split('\n')
    assert len(N) == len(LP) and N[0] == LP[0] and N[1:8] == [''] * 7 and N[8] == 'template <class T> T twice(T v)' and N[9] == ';' and N[10:12] == ['', ''] and N[12:16] == LP[12:16], N        # the members are removed, the template is declared
    # the marker
    from .. import probe
    F = L[a:b + 1]; brs = probe.branches(F, 1); assert [x['cond'] for x in brs] == ['a > 3 && helper(a)', 'a > 3', 'helper(a)'], brs
    M = IS.mark(F, [(brs[0], 1)]); assert M[2] == '    if ((__builtin_expect)(!!(a > 3 && helper(a)), 1)) return 1;' and M[:2] == F[:2] and IS.MARK not in '\n'.join(F), M[2]
    assert IS.mark(F, [(brs[1], 1), (brs[2], 0)])[2] == '    if ((__builtin_expect)(!!(a > 3), 1) && !(__builtin_expect)(!(helper(a)), 1)) return 1;' and IS.mark(F, [(brs[0], 1), (brs[1], 1)]) is None
    assert '__builtin_expect(' in IS.NEUTRAL and '(e)' in IS.NEUTRAL and not re.search(r'\b__builtin_expect\(', M[2])               # (the function-like macro does not touch the marker)
    assert IS._ranges([1, 3, 5, 20, 99], [1, 3, 5, 7, 20, 50, 99]) == '1..5, 20, 99' and len(IS.PROBS) == len(set(IS.PROBS)) and all(0 < q < 100 for q in IS.PROBS)
    res = dict(probs=[10, 50, 90], dist_now=7, marked=dict(mode='control', unstable=[10]), branches=[
        dict(k=0, at='L5', kind='if', cond='a > b', match=[90], best=0, best_at=[90], moved=[90], errors=[], cells={}),
        dict(k=1, at='L6', kind='for', cond='i < n', match=[], best=3, best_at=[50], moved=[50, 90], errors=[], cells={}),
        dict(k=2, at='L7', kind='if', cond='p', match=[], best=7, best_at=[50, 90], moved=[], errors=[], cells={})])
    t = '\n'.join(IS.table(res)); assert 'MATCH at 90' in t and 'closer: d3 at 50' in t and 'does nothing' in t and 'hit rates 10 are left out' in t, t
    # the non-zero expectation apart
    b, zero, one = _fake_cc1_code(); at = X.find_split(b)
    assert (at['site'], at['zero_site'], at['spare'], at['spare_name'], at['index'], at['hitrate'], at['spare_hitrate']) == (one, zero, 5, 'loop iterations', 6, 9996, 10000), at
    c = X.patched_split(b, 30, at); diff = [i for i in range(len(b)) if b[i] != c[i]]
    assert len(c) == len(b) and c[one] == 5 and b[one] == 6 and c[zero] == 6 and struct.unpack_from('<i', c, at['spare_offset'])[0] == 3000 and X.find(c)['hitrate'] == 9996 and set(diff) <= {one} | set(range(at['spare_offset'], at['spare_offset'] + 4)), diff
    b5, _, _ = _fake_cc1_code(extra_pred=5); assert X.find_split(b5)['spare'] == 4 and X.find_split(b5)['spare_name'] == 'unconditional jump'       # (an entry some call names is not free)
    for bad, word in ((_fake_cc1_code(one_site=True)[0], 'found 1 (outcome 0)'), (_fake_cc1('elf32'), 'no instruction reads the hit-rate column'), (_fake_cc1('elf64be'), '32-bit little-endian x86 code only')):
        try: X.find_split(bad); raise AssertionError('found the sites in: ' + word)
        except X.ExpectPatchError as e: assert word in str(e), e
    for pct in (0, 100):
        try: X.patched_split(b, pct); raise AssertionError('accepted %d' % pct)
        except X.ExpectPatchError: pass
    d_ = _tmp('spl_')
    try:
        open(d_ + '/cc1', 'wb').write(b); open(d_ + '/cc1plus', 'wb').write(_fake_cc1('elf32')); w = d_ + '/w'; os.makedirs(w); T = dict(cus={'a': 'a.c', 'b': 'b.cpp'}, inc='')
        tc = toolchain.from_config('t-split', dict(kind='local', cc='xcc', cxx='x++', caps=dict(expect_prob=False, expect_patch=[d_ + '/cc1', d_ + '/cc1plus'])))
        assert tc.marked_mode(T, 'a') == (True, None) and tc.marked_mode(T, 'b')[0] is False and 'cc1plus' in tc.marked_mode(T, 'b')[1], (tc.marked_mode(T, 'a'), tc.marked_mode(T, 'b'))
        assert tc.expect(T, w, 'a', '-fz --recoder-marked-probability=70') == '-fz -B%s/' % toolchain.base.EXPECT_DIR
        cp = open('%s/%s/cc1' % (w, toolchain.base.EXPECT_DIR), 'rb').read(); assert cp[one] == 5 and struct.unpack_from('<i', cp, at['spare_offset'])[0] == 7000 and X.find(cp)['hitrate'] == 9996 and open(d_ + '/cc1', 'rb').read() == b
        assert tc.expect(T, w, 'a', '--param builtin-expect-probability=60') == '-B%s/' % toolchain.base.EXPECT_DIR and X.find(open('%s/%s/cc1' % (w, toolchain.base.EXPECT_DIR), 'rb').read())['hitrate'] == 6000       # (the ordinary option: the one hit rate of every expectation, as before)
        none = toolchain.from_config('t-nosplit', dict(kind='local', cc='xcc', cxx='x++')); assert none.marked_mode(T, 'a')[0] is False and 'caps.expect_patch' in none.marked_mode(T, 'a')[1]
        try: none.expect(T, w, 'a', '--recoder-marked-probability=70'); raise AssertionError('no error without caps.expect_patch')
        except X.ExpectPatchError as e: assert 'caps.expect_patch' in str(e)
    finally: shutil.rmtree(d_, ignore_errors=True)

def g18_branches_not_in_comments_and_over_lines():
    """The branch list reads the code only: an `if (...)` inside a `/* */` comment (on one line, or begun on an earlier line),
    behind `//`, in a string, on a preprocessor line or under `#if 0` is no branch, and a condition that ends on a later line is
    one (with its operands, each on its line) - the marker goes round it across the lines, pins and comments in between stay."""
    from .. import srctext, isolate as IS
    L = ['int f(int a, char **v)', '{', '    if (a > 1 /* was: `if (ctx != NULL)` and', '       `if (old)` */', '@40', "        && (v[0][0] == '0' || q(v[0], \"if (x)\") == 0)) a++;   // if (dead)",
         '#if 0', '    if (e) a--;', '#else', '    if (live) a -= 2;', '#endif', '#define CHECK(x) \\', '    if (x) return -1', '    if (r != 0) if (r != 0) LOG("x"); /* inner if(always true) */', '    while (a < 3 &&', '           v != 0) a++;',
         '    for (i = 0; i < a; i++) { if (v[i]) a--; }', '    return a;', '}']
    M = srctext.code_mask(L); assert [len(x) for x in M] == [len(x) for x in L] and M[3].strip() == '' and M[7].strip() == '' and M[9] == L[9] and M[12].strip() == '' and 'if' not in M[5][M[5].index('q('):] and M[4] == '   ', M
    B = probe.branches(L, 1); got = [(b['k'], b['kind'], b['cond'], b['i'], b.get('i2')) for b in B]
    assert got == [(0, 'if', "a > 1 && (v[0][0] == '0' || q(v[0], \"if (x)\") == 0)", 2, 5), (1, 'if&&', 'a > 1', 2, None), (2, 'if&&', "(v[0][0] == '0' || q(v[0], \"if (x)\") == 0)", 5, None), (3, 'if', 'live', 9, None),
                   (4, 'if', 'r != 0', 13, None), (5, 'if', 'r != 0', 13, None), (6, 'while', 'a < 3 && v != 0', 14, 15), (7, 'while&&', 'a < 3', 14, None), (8, 'while&&', 'v != 0', 15, None), (9, 'for', 'i < a', 16, None), (10, 'if', 'v[i]', 16, None)], got
    N = probe.inject(L, [(B[0], 1)]); assert N[2].startswith('    if (__builtin_expect(!!(a > 1 /* was:') and N[3] == L[3] and N[4] == '@40' and N[5].endswith('== 0)), 1)) a++;   // if (dead)') and len(N) == len(L), N[2:6]
    N = probe.inject(L, [(B[1], 1), (B[2], 0)]); assert N[2].startswith('    if (__builtin_expect(!!(a > 1), 1) /* was:') and "&& __builtin_expect(!!((v[0][0] == '0' ||" in N[5] and N[5].count('), 0)') == 1, (N[2], N[5])
    assert probe.inject(L, [(B[0], 1), (B[2], 0)]) is None and probe.inject(L, [(B[6], 1), (B[8], 1)]) is None                    # a whole condition and one of its operands, also across lines
    N = IS.mark(L, [(B[6], 0)]); assert N[14] == '    while (!(__builtin_expect)(!(a < 3 &&' and N[15] == '           v != 0), 1)) a++;', N[14:16]
    assert not list(probe.nat_dup_nested(_ctx(), dict(B[0], kind='if'))) and probe.branches(['void g(void) {', '    /* if (a) */ // if (b)', '    if (MACRO(x) { y; }', '}'], 0) == []      # (a natural form is offered for a one-line condition only; brackets a macro leaves open make no branch)

def m8_isolate_grid_passes_verdicts_pairs():
    """`recoder isolate --grid` without a compiler: the passes (the ends and the middle of the coarse list for every branch, the
    rest of the coarse list and then the whole list only where the function is not the same at all of them - a window between
    two coarse points is found, a branch that does nothing costs three compiles, one that moves at the very end of the list is seen), the verdict of a row (the marker is read as a
    probability only when the marked function is the reference at some probability; else `marker changes the code`, constant
    or not, and nothing of it counts as a match), the natural probabilities tried, the pairs (named branches whatever they do
    alone; the branch that gets closest with every other one), the label marker, and the text with d and bt apart."""
    from .. import isolate as IS
    P = list(IS.PROBS); C = IS.coarse_of(P); assert C == [1, 5, 17, 30, 50, 70, 83, 95, 99] and IS.first_of(C) == [1, 50, 99] and IS.coarse_of([10, 50, 90]) == [10, 50, 90] and IS.first_of([50, 70, 83, 95]) == [50, 70, 83, 95]
    assert IS.coarse_of([p for p in P if p >= 50]) == [50, 70, 83, 95, 99] and IS.first_of([50, 70, 83, 95, 99]) == [50, 83, 99] and len(IS.coarse_of(list(range(2, 100, 2)))) == 9
    # ---- a session that answers from a table: branch k at probability N -> (distance, signature)
    src = ['int f(int a, int b, int c, int d)', '{', '    if (a > 0) b++;', '    if (b > 1) c++;', '    if (c > 2) d++;', '    if (d > 3) a++;', '    if (a && b) c--;', '    return a + b + c + d;', '}']
    brs = probe.branches(src, 1); assert [x['cond'] for x in brs] == ['a > 0', 'b > 1', 'c > 2', 'd > 3', 'a && b', 'a', 'b']
    for x in brs: x.update(at='L%d' % (x['i'] + 1), line=x['i'] + 1)
    def world(marked, N):
        """What the 'compiler' gives: branch 0 does nothing; 1 has a window at 20..25 where the function matches; 2 never gives the
        reference back but moves; 3 is one other function at every probability; 4 gets closer from 60 up; 5 + 6 match together at 91."""
        ks = sorted(k for k, d in marked); ref = dict(dist=9, d=8, bt=1, sig='ref', same=True)
        if ks == [0]: return ref
        if ks == [1]: return dict(dist=0, d=0, bt=0, sig='m') if 20 <= N <= 25 else (ref if N < 20 else dict(dist=12, d=10, bt=2, sig='w'))
        if ks == [2]: return dict(dist=7, d=7, bt=0, sig='c7') if N >= 80 else dict(dist=11, d=9, bt=2, sig='c11')
        if ks == [3]: return dict(dist=10, d=10, bt=0, sig='k', ref_d=4)
        if ks == [4]: return dict(dist=5, d=4, bt=1, sig='g') if N >= 60 else ref
        if ks == [5]: return ref
        if ks == [6]: return dict(dist=9, d=9, bt=0, sig='s') if N >= 97 else ref
        if ks == [5, 6]: return dict(dist=0, d=0, bt=0, sig='M') if (N == 91 and all(d == 1 for k, d in marked)) else (ref if N < 97 else dict(dist=9, d=9, bt=0, sig='s'))
        return dict(dist=9, d=8, bt=1, sig='o%s%d' % (ks, N // 40))
    class S:
        pruned = {}; F = {'f.c': '\n'.join(src)}; prefix = ''; root = 'root'; ref = 'ref.o'; rootkey = 'k'; extra0 = ''; opt = '-N=%d'; bad = {}; mode = 'param'; log = []
        ctx = type('C', (), dict(fname='f.c', a=0, b=len(src) - 1))
        def control(self, Ns): return list(Ns)
        def job(self, root, mods=None, extra='', **kw): return dict(mods=mods, extra=extra)
        def cpp(self, f): return False
        def run(self, jobs, label=None, groups=None):
            out = []
            for j in jobs:
                t = j['mods']['f.c'].split('\n'); marked = []
                for x in brs:
                    seg = t[x['i']]
                    if 'i2' not in x and (IS.MARK + '(!!(' + x['cond'] + '), 1)') in seg: marked.append((x['k'], 1))
                    elif 'i2' not in x and ('!' + IS.MARK + '(!(' + x['cond'] + '), 1)') in seg: marked.append((x['k'], 0))
                marked = [m for m in marked if not (m[0] in (5, 6) and any(q[0] == 4 for q in marked))]            # (the whole condition holds the text of its operands)
                N = int(j['extra'].split('=')[1]); r = dict(grade='diff', rsize=100, pool=0, **world(marked, N)); r['same'] = bool(r.get('same')); r['grade'] = 'match' if r['dist'] == 0 else 'diff'
                self.log.append((tuple(marked), N)); out.append(r)
            return out
    s_ = S(); G = IS.Grid(s_, brs, P, C); keys = [((x['k'], 1),) for x in brs]; n = G.sweep(keys, 'grid')
    per = {k[0][0]: len(G.R[k]) for k in keys}; assert per == {0: 3, 1: 29, 2: 29, 3: 3, 4: 29, 5: 3, 6: 29} and n == sum(per.values()) == len(s_.log), (per, n)        # 125 compiles where the whole list takes 203
    E = {x['k']: IS.judge(G.R[((x['k'], 1),)], set(P), 9, natural=(30,) if x['k'] in (2, 3) else ()) for x in brs}
    assert E[0]['marker'] == 'neutral' and not E[0]['moved'] and E[0]['const'] and E[0]['points'] == 3
    assert E[1]['marker'] == 'neutral' and E[1]['match'] == [20, 25] and E[1]['best'] == 0, E[1]                                # the window between the coarse points 17 and 30
    assert E[2]['marker'] == 'changes' and not E[2]['const'] and E[2]['match'] == [] and E[2]['with']['best'] == 7 and E[2]['with']['closer'] and E[2]['natural'] == [30] and E[2]['with']['at_natural'] == 'd9 bt2', E[2]
    assert E[3]['marker'] == 'changes' and E[3]['const'] and E[3]['best_dbt'] == 'd10 bt0' and E[3]['with']['from_ref'] == 4 and E[2]['with']['from_ref'] is None and E[4]['marker'] == 'neutral' and E[4]['best'] == 5 and E[4]['best_dbt'] == 'd4 bt1' and E[4]['best_at'][0] == 61, (E[3], E[4])
    assert IS.judge({50: dict(dist=3, d=3, bt=0, rsize=8, sig='a'), 70: dict(dist=4, d=4, bt=0, rsize=8, sig='b')}, {50, 70}, 9)['marker'] == 'unverified' and IS.judge({50: dict(error='x')}, {50}, 9)['marker'] == 'error'
    a = IS.judge({50: dict(dist=0, d=0, bt=0, rsize=8, sig='a'), 70: dict(dist=4, d=4, bt=0, rsize=8, sig='b')}, {50, 70}, 9, natural=(70,)); assert a['marker'] == 'changes' and a['match'] == [] and a['with']['match'] == [50], a      # a match with a marker that is not neutral is not counted
    # ---- the natural probabilities of the dump, by line
    nat = {2: [dict(comb=28.0)], 6: [dict(comb=71.0), dict(comb=13.76)]}; np_ = IS.natural_of(brs, nat)
    assert np_ == {0: [28], 4: [71, 13, 14], 5: [71], 6: [13, 14]}, np_
    # ---- pairs
    rows = [dict(E[x['k']], k=x['k']) for x in brs]
    assert IS.pair_plan([r for r in rows if r['k'] in (5, 6)], 'auto', named=True) == [(5, 6, 'named')]                          # named: branch 5 does nothing alone
    assert [p[:2] for p in IS.pair_plan(rows, 'moving')] == [(1, 4), (1, 2), (1, 6), (2, 4), (4, 6), (2, 6)]                      # the closest first; branch 2 moves the function though its marker is not neutral, 0 / 3 / 5 do not
    lead = IS.pair_plan(rows, 'lead'); assert [p[:2] for p in lead] == [(0, 1), (1, 2), (1, 3), (1, 4), (1, 5), (1, 6)] and {p[2] for p in lead} == {'lead'}
    auto = IS.pair_plan(rows, 'auto'); assert [p[2] for p in auto].count('moving') == 6 and [p[:2] for p in auto if p[2] == 'lead'] == [(0, 1), (1, 3), (1, 5)], auto
    G2 = IS.Grid(s_, [x for x in brs if x['k'] in (5, 6)], P, C); G2.sweep([((5, 1), (6, 1)), ((5, 1), (6, 0))], 'pairs')
    c = G2.R[((5, 1), (6, 1))]; assert len(c) == 29 and [N for N in c if c[N]['dist'] == 0] == [91], sorted(c)                 # the pair is swept like a branch: the match at 91 lies between the coarse points 83 and 95
    assert IS.Grid(s_, brs, P, C).mods(((4, 1), (5, 1))) is None                                                                                    # a whole condition with one of its operands
    b0 = len(s_.log); G3 = IS.Grid(s_, brs, P, C); assert G3.sweep(keys, 'grid', budget=10) == 10 and len(s_.log) == b0 + 10
    Gf = IS.Grid(s_, brs[:1], P, C, full=True); assert Gf.sweep(keys[:1], 'grid') == 29
    # ---- the functions a function takes in (--inlined): named in its text, defined in the sources, not called in the object
    src2 = 'static int small(int x)\n{\n    if (x > 2) return 1;\n    return deep(x);\n}\nstatic int deep(int x) { return x ? 2 : 3; }\nstatic int big(int x)\n{\n    return x * 3;\n}\nint target(int a)\n{\n    if (small(a) && big(a)) return helper(a);\n    return 0;\n}\n'
    fake = type('S', (), dict(F={'m.c': src2}, pruned={}, ref='r.o', fn='target', ctx=type('C', (), dict(fname='m.c', a=10, b=14, L=src2.split('\n')[10:15]))))()
    keep = IS._calls_of; IS._calls_of = lambda o, sym: {'_ZL3bigi': 1, 'helper': 1}
    try: got = IS.Session.inlined(fake)
    finally: IS._calls_of = keep
    assert got == [('small', 'm.c', 0, 4, 1), ('deep', 'm.c', 5, 5, 5)], got                                                      # big is called (its mangled name), helper is not defined here; deep comes in through small
    # ---- progress lines (stderr of the command): the stretch, compiles done / to do, branches through, what came from the cache, time
    said = []; keep = (IS.search.pool, IS.PROGRESS_EVERY)
    def fake_pool(jobs, J, fn=None, tick=None):
        out = []
        for i, j in enumerate(jobs):
            out.append(('k%d' % i, dict(cached=i < 2)))
            if tick: tick(i, out[-1])
        return out
    IS.search.pool = fake_pool; IS.PROGRESS_EVERY = 0
    try:
        fs = type('S', (), dict(res=dict(jobs=0, name='f'), J=2, progress=said.append, stay=False, _pool=IS.Session._pool))(); R = IS.Session.run(fs, [1, 2, 3, 4], label='grid, pass 1 of 3', groups=['a', 'a', 'b', 'b'])
        quiet = type('S', (), dict(res=dict(jobs=0, name='f'), J=2, progress=None, stay=False, _pool=IS.Session._pool))(); assert len(IS.Session.run(quiet, [1, 2], label='x')) == 2
    finally: IS.search.pool, IS.PROGRESS_EVERY = keep
    assert len(R) == 4 and fs.res['jobs'] == 4 and len(said) == 4 and said[-1].startswith('  [isolate f] grid, pass 1 of 3: 4/4 compile(s), branch 2/2 (2 from the cache), 0:00 elapsed') and 'left' not in said[-1], said
    assert said[0].startswith('  [isolate f] grid, pass 1 of 3: 1/4 compile(s), branch 0/2 (1 from the cache), 0:00 elapsed, about 0:00 left'), said[0]
    # ---- a marker without temporaries
    Lc = ['int f(int a)', '{', '    if (a > 1) {', '        a++;', '    }', '    if (a == 2) a = 0;', '    if (a == 3) return -1;', '    if (a == 4) { goto out; }', '    while (a < 9 && a) a++;', '    do { a--; } while (a > 3);', '    for (;a < 5; a++) if (a) a--;', '    return a;', '}']
    bl = probe.branches(Lc, 1); by = {x['cond']: x for x in bl}
    assert IS.mark_label(Lc, by['a > 1'], True)[2] == '    if (a > 1) { %s: __attribute__((hot));' % (IS.LABEL % 0) and IS.mark_label(Lc, by['a == 2'], False)[5] == '    if (a == 2) %s: __attribute__((cold)) a = 0;' % (IS.LABEL % 0)
    assert IS.mark_label(Lc, by['a == 2'], False, cpp=True)[5] == '    if (a == 2) { %s: __attribute__((cold)); a = 0; }' % (IS.LABEL % 0)
    for c_ in ('a == 3', 'a == 4', 'a > 3', 'a < 9'): assert IS.mark_label(Lc, by[c_], True) is None, c_                         # a body that only leaves, a do-while, an operand
    assert IS.mark_label(Lc, by['a < 5'], True)[10] == '    for (;a < 5; a++) %s: __attribute__((hot)) if (a) a--;' % (IS.LABEL % 0) and IS.mark_label(Lc, by['a < 5'], True, cpp=True) is None
    assert len(IS.mark_label(Lc, by['a < 9 && a'], True)) == len(Lc)
    # ---- the text
    res = dict(probs=P, allprobs=P, dist_now=9, now='d8 bt1', marked=dict(mode='neutral'), branches=[dict(E[x['k']], k=x['k'], at=x['at'], kind=x['kind'], cond=x['cond'], errors=[], cells={}) for x in brs])
    res['branches'][2]['label'] = dict(never=dict(grade='diff', d=8, bt=1, pool=0, dist=9, rsize=100, same=True), always=dict(grade='diff', d=5, bt=0, pool=0, dist=5, rsize=100, same=False))
    tr = [e for e in res['branches'] if e['marker'] == 'neutral']
    res['summary'] = dict(branches=7, trusted=len(tr), changes=[2, 3], unverified=[], match=[dict(k=1, at=[20, 25])], closer=[], with_marker_match=[], label_match=[], compiles=125)
    res['pairs'] = dict(rows=[dict(a=5, b=6, opposite=False, why='named', match=[91], best=0, best_dbt='match', best_at=[91], points=29, alone=9, trusted=True)], jobs=58, sec=1, mode='named', pairs=1)
    t = '\n'.join(IS.table(res))
    for k in ('(now d8 bt1; d = instructions that differ, bt = branch targets', 'does nothing (the function is the reference at every probability tried: 3)', 'MATCH at 20..25', 'closer: d4 bt1 at 61..99',
              'marker changes the code (structure, not probability): the reference comes back at no probability, the natural 30 % (d9 bt2) included; with the marker: best d7 bt0 at 80..99',
              'without temporaries (a cold / hot label in the body): never taken = the reference, always taken = d5 bt0 - closer', 'marker changes the code (structure, not probability): d10 bt0 at every probability tried (3), 4 instruction(s) from the reference - the probability of this branch does nothing',
              'read as probability: 5 of 7 branch(es)', 'marker changes the code: 2 (#2, #3)', 'MATCH: #1 at 20..25', '#5 + #6  MATCH at N = 91'): assert k in t, (k, t)
    uv = dict(IS.judge({50: dict(dist=3, d=3, bt=0, rsize=8, sig='a'), 70: dict(dist=4, d=4, bt=0, rsize=8, sig='b')}, {50, 70}, 9), k=0, at='L9', kind='if', cond='p == 0', errors=[], cells={}, natural_p=[2])
    t = '\n'.join(IS.table(dict(probs=[50, 70], dist_now=9, now='d9 bt0', marked=dict(mode='split'), branches=[uv])))
    assert 'not verified (marker or probability): the reference comes back at no probability tried and the natural probability of the branch (2 %) is none of the hit rates that can be given here; with the marker: best d3 bt0 at 50' in t, t
    assert IS._dbt(dict(dist=12, d=9, bt=2, pool=1)) == 'd9 bt2 pool1' and IS._dbt(dict(dist=0)) == 'match' and IS._hms(75) == '1:15' and IS._hms(3725) == '1:02:05'

def m9_statement_marker_and_predictor_copy():
    """The statement marker of `recoder isolate`: a statement the compiler takes a prediction from and nothing else - no
    temporary, the condition untouched. `do { continue; } while (0);` at the head of the guarded block (the predictor
    "continue": 50 % and combined in the table, so it says nothing as the compiler stands), or a label with the attribute hot
    (behind the if statement where the body only leaves). A copy of the compiler proper makes the entry a first match with a
    hit rate of its own - in the table, and in the code where the compiler carries the hit rate of a predictor it names itself
    as a constant; one copy carries that and a patched __builtin_expect together. The probability of the branch decides the
    hit rate by the side the statement stands on; the dump's predictions are put together exactly for the control at the
    natural probability."""
    import struct
    from .. import isolate as IS
    from ..tools import expectpatch as X
    b = _fake_cc1('elf32'); T = X.table(b); assert [x[1] for x in T][-3:] == ['__builtin_expect', 'guessed loop iterations', 'continue'] and T[-1][2:4] == (5000, 0) and T[6][2:4] == (9996, 1), T
    at = X.find_predict(b); assert (at['index'], at['hitrate'], at['flags'], at['code']) == (8, 5000, 0, []), at
    c = X.patched_predict(b, 9500); T2 = X.table(c); assert T2[-1][2:4] == (9500, 1) and T2[:-1] == T[:-1] and sum(1 for i in range(len(b)) if b[i] != c[i]) <= 8 and X.find(c)['hitrate'] == 9996, T2[-1]
    for bad in (0, 10000):
        try: X.patched_predict(b, bad); raise AssertionError('accepted %d' % bad)
        except X.ExpectPatchError: pass
    try: X.find_predict(b, X.HOT_LABEL); raise AssertionError('found a hot label')
    except X.ExpectPatchError as e: assert 'no entry "hot label"' in str(e), e
    # a compiler that was built with optimisation: the call that predicts a hot label passes its hit rate as a constant next to the predictor's number
    b2 = bytearray(_fake_cc1('elf32', more=((b'hot label', 8500, 0),)))
    b2 += b'\x90' * 7 + b'\xba'; site = len(b2); b2 += struct.pack('<I', 8500) + b'\xbe' + struct.pack('<I', 9) + b'\x4c\x89\xe7\xe8\0\0\0\0'      # mov edx, 8500 ; mov esi, 9 ; mov rdi, r12 ; call
    b2 += b'\x90' * 5 + b'\xba'; other = len(b2); b2 += struct.pack('<I', 8500) + b'\xbe' + struct.pack('<I', 3) + b'\xc3'; b2 = bytes(b2)            # the same figure with another predictor: left alone
    at2 = X.find_predict(b2, X.HOT_LABEL); assert (at2['index'], at2['hitrate'], at2['code']) == (9, 8500, [site]), at2
    c2 = X.patched_predict(b2, 300, X.HOT_LABEL); assert X.table(c2)[-1][2:4] == (300, 1) and struct.unpack_from('<I', c2, site)[0] == 300 and struct.unpack_from('<I', c2, other)[0] == 8500 and X.table(c2)[8][2:4] == (5000, 0)
    d_ = _tmp('prd_')
    try:
        open(d_ + '/cc1', 'wb').write(b); open(d_ + '/cc1plus', 'wb').write(b2); w = d_ + '/w'; os.makedirs(w); T_ = dict(cus={'a': 'a.c', 'b': 'b.cpp'}, inc='')
        tc = toolchain.from_config('t-pred', dict(kind='local', cc='xcc', cxx='x++', caps=dict(expect_prob=False, expect_patch=[d_ + '/cc1', d_ + '/cc1plus'])))
        assert tc.predict_mode(T_, 'a') == ('continue', None) and tc.predict_mode(T_, 'b') == ('label', None) and tc.predictors(T_, 'a')['continue'] == (8, False) and tc.predictors(T_, 'b')['hot label'] == (9, False) and tc.predictors(T_, 'a')['loop iterations'] == (5, True)
        ED = toolchain.base.EXPECT_DIR
        assert tc.expect(T_, w, 'a', '-fz --recoder-predict=continue:9500') == '-fz -B%s/' % ED and X.table(open('%s/%s/cc1' % (w, ED), 'rb').read())[-1][2:4] == (9500, 1) and open(d_ + '/cc1', 'rb').read() == b
        assert tc.expect(T_, w, 'a', '--param builtin-expect-probability=60 --recoder-predict=continue:2000') == '-B%s/' % ED                 # one copy carries both
        cp = open('%s/%s/cc1' % (w, ED), 'rb').read(); assert X.find(cp)['hitrate'] == 6000 and X.table(cp)[-1][2:4] == (2000, 1)
        assert tc.expect(T_, w, 'b', '--recoder-predict=hot_label:300') == '-B%s/' % ED and struct.unpack_from('<I', open('%s/%s/cc1plus' % (w, ED), 'rb').read(), site)[0] == 300
        tp = toolchain.from_config('t-predparam', dict(kind='local', cc='xcc', cxx='x++', caps=dict(expect_prob=True, expect_patch=[d_ + '/cc1', d_ + '/cc1plus'])))
        assert tp.expect_mode(T_, 'a')[0] == 'param' and tp.expect(T_, w, 'a', "'-Dm(e)=(e)' --param builtin-expect-probability=60 --recoder-predict=continue:2000") == "'-Dm(e)=(e)' --param builtin-expect-probability=60 -B%s/" % ED
        cp = open('%s/%s/cc1' % (w, ED), 'rb').read(); assert X.find(cp)['hitrate'] == 9996 and X.table(cp)[-1][2:4] == (2000, 1)             # (the compiler takes --param itself: the copy carries the predictor alone)
        forced = toolchain.from_config('t-predforce', dict(kind='local', cc='xcc', cxx='x++', caps=dict(expect_patch=[d_ + '/cc1', d_ + '/cc1plus'], predict_marker=dict(cxx='continue'))))
        assert forced.predict_mode(T_, 'b') == ('continue', None)
        none = toolchain.from_config('t-nopred', dict(kind='local', cc='xcc', cxx='x++')); assert none.predict_mode(T_, 'a')[0] is None and 'caps.expect_patch' in none.predict_mode(T_, 'a')[1] and none.predictors(T_, 'a') == {}
        try: none.expect(T_, w, 'a', '--recoder-predict=continue:70'); raise AssertionError('no error without caps.expect_patch')
        except X.ExpectPatchError as e: assert 'caps.expect_patch' in str(e)
        open(d_ + '/cc1', 'wb').write(X.patched_predict(b, 7000))                                    # a compiler whose "continue" already says something: the statement would not be neutral
        odd = toolchain.from_config('t-oddpred', dict(kind='local', cc='xcc', cxx='x++', caps=dict(expect_patch=[d_ + '/cc1'])))
        assert odd.predict_mode(T_, 'a')[0] is None and 'not 50 %' in odd.predict_mode(T_, 'a')[1], odd.predict_mode(T_, 'a')
    finally: shutil.rmtree(d_, ignore_errors=True)
    # ---- where the statement goes
    L = ['int f(int a, char **v)', '{', '    if (a > 1) {', '        a++;', '    }', '    if (a == 2) a = 0;', '    if (a == 3)', '        return f(1,', '              v);', '    a += 2;', '    for (i = 0; i < a; i++) if (v[i]) a--; else a++;',
         '    while (a < 9 && v) a++;', '    do { a--; } while (a > 3);', '    if (a == 8) goto out;', 'out:', '    if (a == 9) { return 1; }', '    else a = 4;', '    if (a == 5) { break; }', '}']
    B = {x['cond']: x for x in probe.branches(L, 1)}; P_ = IS.PREDICT
    def one(cond, kind):
        r = IS.mark_stmt(L, B[cond], kind, 7)
        return None if r is None else ([x for x, y in zip(r[0], L) if x != y], r[1])
    assert one('a > 1', 'continue') == (['    if (a > 1) { ' + P_], 'body') and one('a == 2', 'continue') == (['    if (a == 2) { %s a = 0; }' % P_], 'body')
    assert one('a == 3', 'continue') == (['        { %s return f(1,' % P_, '              v); }'], 'body') and one('i < a', 'continue') == (['    for (i = 0; i < a; i++) { %s if (v[i]) a--; else a++; }' % P_], 'body')
    assert one('v[i]', 'continue') == (['    for (i = 0; i < a; i++) if (v[i]) { %s a--; } else a++;' % P_], 'body') and one('a == 8', 'continue') == (['    if (a == 8) { %s goto out; }' % P_], 'body')
    for c_ in ('a < 9', 'v', 'a > 3'): assert one(c_, 'continue') is None and one(c_, 'label') is None, c_             # operands, a do-while
    lab = '%s: __attribute__((hot));' % (IS.STMT_LABEL % 7)
    assert one('a > 1', 'label') == (['    if (a > 1) { ' + lab], 'body') and one('a == 2', 'label') == (['    if (a == 2) { %s a = 0; }' % lab], 'body') and one('a < 9 && v', 'label') == (['    while (a < 9 && v) { %s a++; }' % lab], 'body')
    assert one('a == 3', 'label') == (['              v); ' + lab], 'after')                                           # the body only leaves: the label goes behind the statement (the way past the body)
    assert one('a == 8', 'label') is None and one('a == 9', 'label') is None and one('a == 5', 'label') is None        # ... unless a label, an else or the end of the block follows
    assert all(len(IS.mark_stmt(L, x, k)[0]) == len(L) for x in B.values() for k in ('continue', 'label') if IS.mark_stmt(L, x, k))   # no line is added
    # ---- the function's own `continue` statements as plain jumps (they are predicted by the table entry the marker uses)
    Lc = ['void f(int n)', '{', '    for (i = 0; i < n; i++) {', '        if (a[i]) continue;   /* continue; */', '        while (b) { if (c) continue; b--; }', '        do if (d) continue; while (e);', '        x("continue;");', '    }', '    for (;;) if (z) continue; else break;', '}']
    Nc, nc = IS.plain_continues(Lc); c0, c1, c2, c3 = (IS.CONT_LABEL % q for q in range(4))
    assert nc == 4 and len(Nc) == len(Lc) and Nc[3] == '        if (a[i]) goto %s;   /* continue; */' % c0 and Nc[4] == '        while (b) { if (c) goto %s; b--;  %s: ; }' % (c1, c1) and Nc[5] == '        do { if (d) goto %s; %s: ; } while (e);' % (c2, c2), Nc
    assert Nc[6] == Lc[6] and Nc[7] == '     %s: ; }' % c0 and Nc[8] == '    for (;;) { if (z) goto %s; else break; %s: ; }' % (c3, c3) and IS.plain_continues(Lc[:2] + ['    return;', '}']) == (Lc[:2] + ['    return;', '}'], 0), Nc[6:9]
    # ---- the hit rate by the side, the options of a setting
    class S:
        pruned = {}; F = {'f.c': '\n'.join(L)}; prefix = ''; root = 'r'; ref = 'ref.o'; rootkey = 'k'; extra0 = "'-DN'"; opt = '--param x=%d'; pkind = 'continue'; pbad = {}; seen = []
        ctx = type('C', (), dict(fname='f.c', a=0, b=len(L) - 1))
        praw = IS.Session.praw; popt = IS.Session.popt
        def control(self, Ns): return [N for N in Ns if N != 30]
        def pcontrol(self, raws): self.seen += raws; return [r for r in raws if r != 2000]
        def cpp(self, f): return False
    brs = probe.branches(L, 1); k = {x['cond']: x['k'] for x in brs}; s_ = S(); G = IS.Grid(s_, brs, [20, 30, 80], [20, 30, 80])
    kp = ((k['a > 1'], 'p'),); assert P_ in G.mods(kp)['f.c'] and G.side[k['a > 1']] == 'body' and G.opts(kp, 25) == '--recoder-predict=continue:7500' and G.opts(kp, 47.52) == '--recoder-predict=continue:5248'
    assert G.ok(kp, [20, 30, 80]) == [20, 30] and s_.seen == [2000, 7000, 8000]                                         # the control of the statement marker goes by the hit rate of the table entry
    ke = ((k['a == 2'], 1),); assert G.opts(ke, 25) == "'-DN' --param x=25" and G.opts(ke, 47.52) is None and G.ok(ke, [20, 30, 80]) == [20, 80]
    km = ((k['a > 1'], 'p'), (k['a == 2'], 0)); t_ = G.mods(km)['f.c']; assert P_ in t_ and '!%s(!(a == 2), 1)' % IS.MARK in t_ and G.opts(km, 80) == "'-DN' --param x=80 --recoder-predict=continue:2000" and G.ok(km, [20, 30, 80]) == [20]
    assert G.mods(((k['a < 9 && v'], 'p'), (k['a < 9'], 1))) is None and G.mods(((k['a < 9'], 'p'),)) is None           # a condition with one of its operands; an operand has no place
    s_.pkind = 'label'; G2 = IS.Grid(s_, brs, [20, 80], [20, 80]); ka = ((k['a == 3'], 'p'),); kb = ((k['a > 1'], 'p'),)
    assert G2.mods(ka) and G2.side[k['a == 3']] == 'after' and G2.opts(ka, 20) == '--recoder-predict=hot_label:8000' and G2.opts(kb, 20) == '--recoder-predict=hot_label:2000'
    assert G2.opts(((k['a == 3'], 'p'), (k['a > 1'], 'p')), 20) is None and G2.opts(((k['a == 3'], 'p'), (k['a > 1'], 'p')), 50) == '--recoder-predict=hot_label:5000'      # one table entry has one hit rate
    # ---- the natural probability, exactly
    assert IS.exact_units(dict(comb=71.0, heur=[('call', 71.0)])) == 7100 and IS.exact_units(dict(comb=2.0, heur=[('opcode values positive', 27.0), ('call', 71.0), ('loop exit', 2.0)], how='first match', ignored=[('opcode values positive', 27.0), ('call', 71.0)])) == 200
    assert IS.exact_units(dict(comb=47.5, heur=[('opcode values positive', 27.0), ('call', 71.0)])) == 4752 and IS.exact_units(dict(comb=50.0, heur=[])) == 5000 and IS.exact_units(dict(comb=13.7, heur=[('a', 28.0), ('b', 39.0), ('c', 50.0)])) == 1370
    rows = IS.natural_rows([dict(x, **{}) for x in brs], {2: [dict(comb=28.0, heur=[])], 11: [dict(comb=71.0, heur=[]), dict(comb=13.76, heur=[])]})
    assert [r['comb'] for r in rows[k['a > 1']]] == [28.0] and [r['comb'] for r in rows[k['a < 9 && v']]] == [71.0, 13.76] and [r['comb'] for r in rows[k['a < 9']]] == [71.0] and [r['comb'] for r in rows[k['v']]] == [13.76]
    assert IS._n(47.0) == 47 and IS._n(47.52) == 47.52 and IS._num('2') == 2 and IS._num('13.71') == 13.71 and IS._ranges([1, 2, 13.71, 50], [1, 2, 13.71, 50, 99]) == '1..50' and IS._ranges([13.71], [1, 13.71]) == '13.71'
    # ---- the text: which marker a row was measured with, and where the two differ
    res = dict(probs=[20, 80], allprobs=[20, 80], dist_now=9, now='d8 bt1', marked=dict(mode='neutral'), branches=[
        dict(k=0, at='L3', kind='if', cond='a > 1', how='stmt', marker='neutral', const=False, same=[20], match=[80], best=0, best_at=[80], moved=[80], errors=[], cells={'20': {}, '80': {}},
             expr=dict(marker='changes', const=False, match=[], best=5, best_dbt='d5 bt0', best_at=[20], agrees=False)),
        dict(k=1, at='L6', kind='if||', cond='a == 2', how='expr', marker='neutral', const=True, same=[20, 80], match=[], best=9, best_at=[20, 80], moved=[], errors=[], cells={'20': {}, '80': {}}, points=2, note='no place for a statement marker (an operand guards no block of its own)'),
        dict(k=2, at='L7', kind='if', cond='x', how=None, marker='none', const=False, same=[], match=[], best=None, best_at=[], moved=[], errors=[], cells={}, note='no place for a statement marker (a do-while)')],
        summary=dict(branches=3, trusted=2, statement=1, changes=[], unverified=[], none=[2], match=[dict(k=0, at=[80], how='stmt')], closer=[], with_marker_match=[], label_match=[], disagree=[0], compiles=9))
    t = '\n'.join(IS.table(res))
    for x in ('(s = statement marker: no temporaries', ' s MATCH at 80   [the expression marker differs: marker changes the code; best d5 bt0 at 20]', ' e does nothing (the function is the reference at every probability)   [expression marker: no place for a statement marker',
              'no marker: no place for a statement marker (a do-while)', 'no marker: 1; with the statement marker: 1', 'the two markers differ at: #0 - the statement marker is the one that leaves the function as it is'): assert x in t, (x, t)

def m10_containers_that_stay():
    """A command that compiles many times keeps one container per worker process and work directory (toolchain/containers
    run_kept): the first compile starts it (`docker run -d --rm`, named like every container), every compile is a `docker
    exec` into it - with the user, the working directory and the environment of the run -, a container that ended in the
    meantime is started once more, and the containers are removed by the names noted in the directory of
    RECODER_KEEP_CONTAINERS. Without that directory every compile is its own `docker run`, as before. The wine plug-in
    leaves a wine server running in the container. (A stub stands in for the docker program: nothing is started.)"""
    from ..toolchain import containers as CT
    CT.ensure()
    d_ = _tmp('kc_'); log = d_ + '/log'; stub = d_ + '/docker-stub'; keep = {k: os.environ.get(k) for k in (CT.ENV_PREFIX, CT.ENV_SESSION, CT.ENV_DOCKER, CT.ENV_MARK, CT.KEEP_ENV, 'PATH')}; kept0 = dict(CT._kept)
    open(stub, 'w').write('#!/bin/sh\nfor a in "$@"; do printf "%s\\037" "$a"; done >> "$STUB_LOG"; printf "\\n" >> "$STUB_LOG"\n'
                          'case "$1" in exec) if [ -e "$STUB_GONE" ]; then rm -f "$STUB_GONE"; echo "Error response from daemon: Container abc is not running" >&2; exit 126; fi; echo out; exit ${STUB_RC:-0} ;; esac\nexit 0\n'); os.chmod(stub, 0o755)
    calls = lambda: [l.split('\x1f')[:-1] for l in open(log).read().split('\n') if l] if os.path.exists(log) else []
    try:
        kd = d_ + '/kept'; os.makedirs(kd)
        os.environ.update({CT.ENV_DOCKER: stub, CT.ENV_PREFIX: 'job8_unit_', CT.ENV_SESSION: 's%dt2f' % os.getpid(), CT.ENV_MARK: d_ + '/mark', 'STUB_LOG': log, 'STUB_GONE': d_ + '/gone'})
        d = toolchain.from_config('t-docker-kc', dict(kind='docker', image='img', cc='xcc', cxx='x++')); T = dict(cus={'a': 'a.c'}, inc='', mount='/m'); uid = '%d:%d' % (os.getuid(), os.getgid())
        os.environ.pop(CT.KEEP_ENV, None); assert CT.keep_dir() is None
        r = d.run(T, '/W', 'CMD'); c = calls(); assert len(c) == 1 and c[0][0] == 'run' and c[0][3] == '--rm' and c[0][-3:] == ['sh', '-c', 'CMD'], c          # as before: a container for the compile
        os.unlink(log); os.environ[CT.KEEP_ENV] = kd; assert CT.keep_dir() == kd
        r = d.run(T, '/W', 'CMD'); c = calls(); name = c[0][2]
        assert c[0][:2] == ['run', '--name'] and CT.name_re().match(name) and c[0][3:5] == ['-d', '--rm'] and c[0][5:11] == ['-u', uid, '-v', '/W:/m', '-w', '/m'] and c[0][11:14] == ['img', 'sh', '-c'] and 'recoder-used' in c[0][14] and 'wineserver' not in c[0][14], c[0]
        assert c[1] == ['exec', '-u', uid, '-w', '/m', name, 'sh', '-c', ': > /tmp/.recoder-used; exec "$@"', 'sh', 'sh', '-c', 'CMD'] and r.returncode == 0 and r.stdout == 'out\n', c[1]
        assert os.listdir(kd) == ['%d.%s' % (os.getpid(), name)] and open(kd + '/' + os.listdir(kd)[0]).read() == name
        os.environ['STUB_RC'] = '1'; r = d.run(T, '/W', 'CMD2'); c = calls(); assert len(c) == 3 and c[2][0] == 'exec' and c[2][5] == name and r.returncode == 1          # the same container; a compile error is the compiler's
        os.environ['STUB_RC'] = '0'; r = d.run(T, '/W2', 'CMD'); c = calls(); assert len(c) == 5 and c[3][0] == 'run' and c[3][2] != name and '/W2:/m' in c[3] and c[4][5] == c[3][2]      # another work directory: its own container
        open(d_ + '/gone', 'w').close(); r = d.run(T, '/W', 'CMD3'); c = calls()                                         # it ended in the meantime (unused for a while): started once more
        assert [x[0] for x in c[5:]] == ['exec', 'run', 'exec'] and c[5][5] == name and c[7][5] == c[6][2] != name and r.returncode == 0 and len(os.listdir(kd)) == 3, c[5:]
        wn = toolchain.from_config('t-wine-kc', dict(kind='wine', image='wimg', exe='c:\\tc\\{tool}.exe', volumes=['/p:/wp'], env=dict(HOME='/wp'))); os.makedirs(d_ + '/ww')
        r = wn.run(dict(cus={'a': 'a.cpp'}, flags='-O2'), d_ + '/ww', 'g++ -O2 -c a.cpp -o out/a.o'); c = calls(); wname = c[-2][2]
        assert c[-2][0] == 'run' and c[-2][3:5] == ['-d', '--rm'] and '-e' in c[-2] and 'HOME=/wp' in c[-2] and '/p:/wp' in c[-2] and c[-2][-1].startswith('wineserver -p'), c[-2]
        assert c[-1][:8] == ['exec', '-u', uid, '-w', '/work', '-e', 'HOME=/wp', wname] and c[-1][-7:] == ['wine', 'c:\\tc\\g++.exe', '-O2', '-c', 'a.cpp', '-o', 'out/a.o'], c[-1]
        os.unlink(log); names = CT.remove_kept(kd); c = calls()
        assert len(names) == 4 and name in names and wname in names and c == [['rm', '-f'] + names] and os.listdir(kd) == [], (names, c)
        open(kd + '/x', 'w').write('somebody-elses-container'); os.unlink(log); assert CT.remove_kept(kd) == [] and calls() == []      # only what this scheme named is removed
    finally:
        for k, v in keep.items():
            if v is None: os.environ.pop(k, None)
            else: os.environ[k] = v
        for k in ('STUB_LOG', 'STUB_GONE', 'STUB_RC'): os.environ.pop(k, None)
        CT._kept.clear(); CT._kept.update(kept0); shutil.rmtree(d_, ignore_errors=True)

class _FakeObj:
    """What fcmp.Body reads of an object: the bytes of one section, its mapping states and its relocations."""
    rel = True
    def __init__(self, data, maps, relocs=None): self.d = bytes(data); self.maps = maps; self.relocs = {0: dict(relocs or {})}
    def read(self, sec, a, n): return self.d[a:a + n]
    def mapstates(self, sec, start, size, default): return list(self.maps)
    def relkeys(self, sec): return sorted(self.relocs[sec])

def n1_a_jump_table_ends_where_its_literal_pool_begins():
    """A literal pool can follow a tbb / tbh table in the same data stretch (one `$d` for both): the words of the pool are no
    table entries. The table ends in front of the first byte a pc-relative load reads and in front of the first relocation,
    and after K + 1 entries where `cmp rN, #K ; bhi ; tbb [pc, rN]` stands in front. A table that fills its stretch is read as before."""
    import struct
    from .. import fcmp
    h = lambda *ws: b''.join(struct.pack('<H', w) for w in ws)
    # +0 ldr r0,[pc,#12] (-> +0x10)  +2 cmp r4,#5  +4 bhi  +6 tbb [pc,r4]  +0xa six entries  +0x10 two pool words  +0x18 code
    code = h(0x4803, 0x2c05, 0xd80a, 0xe8df, 0xf004) + bytes([7, 7, 8, 8, 9, 9]) + struct.pack('<II', 0x120, 0x12345678) + h(0x2001, 0x2002, 0x4770)
    maps = [(0, 't'), (0x0a, 'd'), (0x18, 't')]
    B = fcmp.Body(_FakeObj(code, maps, {0x10: (fcmp.R_ABS32, 3, None)}), 0, 0, len(code), True, 'f'); it = {x[0]: x for x in B.items}
    assert [it[o][1:3] for o in range(0x0a, 0x10)] == [(1, 'J')] * 6 and it[0x10][1:3] == (4, 'D') and it[0x14][1:3] == (4, 'D') and it[0x18][2] == 'T' and len(B.items) == 4 + 6 + 2 + 3, B.items
    assert B._table_bound(B.items, B.items.index(it[0x0a])) == 5 and it[0x0a][3] == 0x0a and 0x10 in B.ref and B.loads[0x10] == [0]
    B2 = fcmp.Body(_FakeObj(code, maps), 0, 0, len(code), True, 'f')                         # a linked file: no relocation - the load alone says where the pool is
    assert [x[:3] for x in B2.items] == [x[:3] for x in B.items]
    c3 = h(0x4803, 0x2c07, 0xd80a, 0xe8df, 0xf004) + code[10:]                                # the bound says eight entries, the pool begins after six: the pool wins
    B3 = fcmp.Body(_FakeObj(c3, maps), 0, 0, len(c3), True, 'f'); assert [x[:3] for x in B3.items if x[2] in 'JD'] == [x[:3] for x in B.items if x[2] in 'JD']
    c4 = h(0x4803, 0x2c04, 0xd80a, 0xe8df, 0xf004) + bytes([7, 7, 8, 8, 9, 0]) + code[16:]    # five entries and a byte of padding in front of the pool
    B4 = fcmp.Body(_FakeObj(c4, maps), 0, 0, len(c4), True, 'f'); i4 = {x[0]: x for x in B4.items}
    assert [i4[o][2] for o in range(0x0a, 0x0f)] == ['J'] * 5 and i4[0x0f][1:3] == (1, 'D') and B4.items.index(i4[0x0f]) in B4.pad and i4[0x10][1:3] == (4, 'D'), B4.items
    c5 = h(0x2000, 0x2c05, 0xd80a, 0xe8df, 0xf004) + bytes([7, 7, 8, 8, 9, 9, 10, 10]) + h(0x2001, 0x2002, 0x4770, 0x4770)      # nothing loads from the stretch: every byte of it is an entry, as before
    B5 = fcmp.Body(_FakeObj(c5, [(0, 't'), (0x0a, 'd'), (0x12, 't')]), 0, 0, len(c5), True, 'f'); assert [x[2] for x in B5.items].count('J') == 8 and not any(x[2] == 'D' for x in B5.items)
    # tbh: entries of two bytes; cmp.w / bhi.w in front
    c6 = h(0x4804, 0xf1b4, 0x0f02, 0xf200, 0x8008, 0xe8df, 0xf014) + h(9, 9, 10) + struct.pack('<I', 0xcafe0000) + h(0x2001, 0x2002, 0x4770)
    B6 = fcmp.Body(_FakeObj(c6, [(0, 't'), (0x0e, 'd'), (0x18, 't')]), 0, 0, len(c6), True, 'f'); i6 = {x[0]: x for x in B6.items}
    assert [i6[o][1:3] for o in (0x0e, 0x10, 0x12)] == [(2, 'J')] * 3 and i6[0x14][1:3] == (4, 'D') and B6._table_bound(B6.items, B6.items.index(i6[0x0e])) == 2, B6.items
    assert fcmp.VERSION >= 6 and 'anchor_same' in inspect.getsource(fcmp.Pair.match_target)   # (an anchor outside its section: by the objects it can reach - the project tests hold a real one)

def n2_link_layout_figures_and_what_moves_away():
    """layout.py: the figures of a linked file (`.text`, filesz / memsz of the LOAD segments, the offset of the later ones, the
    size), compared with the original and with the build before - away / closer -, the order of the functions, and the gate of
    the apply path on them (cli._layout_check; rejected before the backup)."""
    from .. import layout as LY, cli
    from . import demo
    mk = lambda text, rx, rwoff, size, sha='s': dict(size=size, sha=sha, elf=True, type='ET_DYN', sections={'.text': [0x56c8, text], '.rodata': [0, 0x25bc]},
                                                     loads=[dict(name='RX', offset=0, vaddr=0, filesz=rx, memsz=rx), dict(name='RW', offset=rwoff, vaddr=0x24c40, filesz=0x37efe8, memsz=0x37f834)])
    O = mk(0x148a4, 0x1cbfc, 0x1cc40, 3811573, 'o'); B = mk(0x148a4, 0x1cbfc, 0x1cc40, 3811573, 'b'); A = mk(0x148ac, 0x1cc04, 0x1cc40, 3811573, 'a')
    assert list(LY.measures(O)) == ['.text', 'RX filesz', 'RX memsz', 'RW offset', 'RW filesz', 'RW memsz', 'size']
    c = LY.compare(O, B, A); assert c['away'] == ['.text', 'RX filesz', 'RX memsz'] and c['closer'] == [] and c['changed'] == c['away'] and not c['equal'] and not c['sections']
    assert LY.away_text(c) == '.text 0x148a4 -> 0x148ac (original 0x148a4), RX filesz 0x1cbfc -> 0x1cc04 (original 0x1cbfc), RX memsz 0x1cbfc -> 0x1cc04 (original 0x1cbfc)'
    assert LY.cell(c['rows'][0]) == '.text 0x148ac (original 0x148a4, +8; before 0x148a4: AWAY)' and LY.cell(c['rows'][-1]) == 'size 3811573 ='
    c2 = LY.compare(O, A, B); assert c2['closer'] == c['away'] and not c2['away'] and c2['equal'] and LY.compare(O, None, A)['away'] == [] and 'before 0x148ac: closer' in LY.cell(c2['rows'][0]) and LY.cell(c2['rows'][0], False) == '.text 0x148a4 ='
    far = mk(0x14890, 0x1cbe8, 0x1cc40, 3811573); assert LY.compare(O, far, mk(0x148b8, 0x1cc10, 0x1cc40, 3811573))['away'] == [] and LY.compare(O, far, mk(0x148bc, 0x1cc14, 0x1cc40, 3811573))['away'] == ['.text', 'RX filesz', 'RX memsz']      # as far on the other side is not away, further is
    A2 = mk(0x148a4, 0x1cbfc, 0x1dc40, 3815669); A2['sections']['.rodata'][1] = 0x25c0; c3 = LY.compare(O, B, A2)
    assert c3['away'] == ['RW offset', 'size'] and c3['sections'] == [dict(name='.rodata', orig=0x25bc, before=0x25bc, after=0x25c0)]
    assert LY._lis([0, 1, 5, 2, 3, 4]) == {0, 1, 3, 4, 5} and LY._lis([]) == set() and len(LY._lis([3, 2, 1])) == 1
    if demo.have_fixtures():
        L = LY.read(demo.fix('util.o')); m = LY.measures(L); assert L['elf'] and L['type'] == 'ET_REL' and not L['loads'] and m['.text'] > 0 and m['size'] == os.path.getsize(demo.fix('util.o')) and len(L['sha']) == 64
        od = LY.order(demo.fix('util.o'), demo.fix('util.o')); assert od['same'] and od['funcs'] > 0 and LY.unwind(demo.fix('util.o'), demo.fix('util.o')) is None
    # the gate of the apply path: printed, named, and in front of the backup
    said = []; keep = cli._ORIG_LAYOUT.get('t?'); cli._ORIG_LAYOUT['t?'] = O
    try:
        import io, contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf): r = cli._layout_check('t?', dict(layout=B, num={'a': 2}), dict(layout=A, num={'a': 2}))
        t_ = buf.getvalue()
        assert r['known'] and r['away'] == ['.text', 'RX filesz', 'RX memsz'] and r['sha'] == ['b', 'a', 'o'] and '! LINK REGRESSION: the edit moves .text, RX filesz, RX memsz away from the original' in t_ and 'sha256 b -> a (original o)' in t_, t_
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf): r = cli._layout_check('t?', dict(layout=B), dict(layout=B))
        assert r['away'] == [] and r['equal'] and 'LINK REGRESSION' not in buf.getvalue() and '.text 0x148a4 =' in buf.getvalue()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf): r = cli._layout_check('t?', dict(layout_error='x'), dict(layout=B))
        assert not r['known'] and r['away'] == []
    finally:
        if keep is None: cli._ORIG_LAYOUT.pop('t?', None)
    for fn in ('p_apply', 'p_apply_patch'):
        src = inspect.getsource(getattr(cli, fn)); assert '_layout_check(' in src and "'layout-regressed'" in src and 0 < src.find("'layout-regressed'") < src.find('search.backup('), fn
    assert "'manual-rejected:layout'" in inspect.getsource(cli.p_apply_patch) and 'layout_away' in inspect.getsource(cli.p_apply_patch)
    for k in ('layout-regressed', 'layout{known, rows'): assert k in contracts.CONTRACTS['apply-patch'][2], k

def n3_variants_link_check_and_num_labels():
    """`recoder variants`: a variant that looks like progress is built whole and its linked file compared (link_check): one that
    moves `.text` away from the original is mixed and says LINK AWAY in front of its cells; the num of the table is that of the
    compiled CUs and says so; the mode of the link check is not lost to the symbol pairing of the same name inside run()."""
    from .. import variants as V, layout as LY
    Vd = V.verdict
    assert Vd(False, False, 0, False, -5, link_away=True) == 'mixed' and Vd(False, False, 0, True, -5, link_away=True) == 'mixed' and Vd(False, False, 0, False, -5, sign_away=True, link_away=True) == 'suspect'
    assert Vd(False, False, 0, False, 3, link_away=True) == 'worse' and Vd(True, False, 0, False, 0, link_away=True) == 'no-change' and Vd(False, False, 0, False, -5) == 'better'
    mk = lambda text, size=100: dict(size=size, sha='s%x' % text, elf=True, sections={'.text': [0, text]}, loads=[dict(name='RX', offset=0, vaddr=0, filesz=text + 0x100, memsz=text + 0x100)])
    O = mk(0x40); vargs = (False, False, 0, False, -5, False, False, False, False, False)
    rows = [dict(name='a', judge='better', _mods={'f': '1'}, _vargs=vargs), dict(name='b', judge='better', _mods={'f': '2'}, _vargs=vargs), dict(name='c', judge='same', _mods={'f': '3'}, _vargs=vargs),
            dict(name='d', judge='match', _mods={'f': '4'}, _vargs=(False, False, 1, True, -9, False, False, False, False, False)), dict(name='e', judge='error', why='x')]
    base = dict(num=1); asked = []; said = []; keep = (V.search.link_states, LY.read)
    def fake(t, jobs, J=1, tick=None):
        asked.append([m.get('f') for m in jobs]); out = []
        for k, m in enumerate(jobs):
            if tick: tick(k)
            out.append(dict(size=100, identical=m.get('f') == '4', layout=mk({None: 0x38, '1': 0x3c, '2': 0x30, '4': 0x40}[m.get('f')]), num={'x': 1, 'y': 2}, numgap=3 + (m.get('f') == '2')))
        return out
    tn = next(iter(core.TARGETS))                                                       # (any target: its original is not read - the layouts are the ones above)
    try:
        V.search.link_states = fake; LY.read = lambda p, digest=True: O; notes = []
        V.link_check(tn, rows, base, 'auto', 2, notes, said.append)
        assert asked == [[None, '1', '2', '4']] and not notes and base['num_all'] == 3 and base['link']['rows'][0]['after'] == 0x38 and not base['link']['equal']      # the candidates only (not `same`, not the error), next to the current sources
        a, b, c, d = rows[:4]
        assert a['judge'] == 'better' and a['link']['closer'] == ['.text', 'RX filesz', 'RX memsz'] and 'link_away' not in a
        assert b['judge'] == 'mixed' and b['judge_unlinked'] == 'better' and b['link_away'] == ['.text', 'RX filesz', 'RX memsz'] and b['link']['dnum'] == 1 and 'link' not in c
        assert d['judge'] == 'match' and d['link']['identical'] and d['link']['equal']
        assert any('link check: 3 variant(s) judged match / better and the current sources' in s for s in said) and any('build(s)' in s and 'left' in s for s in said), said
        assert V._link_tail(b)[0].startswith('   LINK AWAY: .text 0x38 -> 0x30 (original 0x40)') and 'num(all CUs) 3→4' in V._link_tail(b)[1] and V._link_tail(d) == ('', '   link: IDENTICAL to the original (sha256 s40)') and V._link_tail(c) == ('', '')
        assert V._link_tail(a)[1].startswith('   link: .text 0x3c (original 0x40, -4; before 0x38: closer)') and V._link_tail(a)[1].endswith('   sha256 s3c (another file than the baseline\'s s38; original s40)')      # (the digest of the variant, of the baseline, of the original - every time)
        assert a['link']['base_sha'] == 's38' and a['link']['orig_sha'] == 's40' and '   sha256 s30 (another file than the baseline\'s s38; original s40)' in V._link_tail(b)[1]
        same = dict(link=dict(a['link'], changed=[], held=[], away=[], sha='s38', dnum=0))                                     # the figures of the baseline: the digest says whether the bytes are too
        assert V._link_tail(same) == ('', '   link = (the figures of the baseline)   sha256 s38 (the file of the baseline, byte for byte; original s40)')
        assert V._link_tail(dict(link=dict(same['link'], sha='s39')))[1] == '   link = (the figures of the baseline)   sha256 s39 (another file than the baseline\'s s38; original s40)'
        asked.clear(); r2 = [dict(name='z', judge='worse', _mods={'f': '2'}, _vargs=(False, False, 0, False, 3, False, False, False, False, False))]; V.link_check(tn,r2, dict(), 'auto', 1, []); assert asked == [] and 'link' not in r2[0]      # nothing qualifies: nothing is built
        V.link_check(tn,r2, dict(), 'all', 1, []); assert asked == [[None, '2']] and r2[0]['judge'] == 'worse' and r2[0]['link_away']
        asked.clear(); V.link_check(tn,[dict(rows[0], judge='better')], dict(), 'none', 1, []); assert asked == []
        V.search.link_states = lambda *a_, **k: [dict(error='no product: ld failed')] * 2; notes = []; r3 = [dict(name='q', judge='better', _mods={'f': '1'}, _vargs=vargs)]
        V.link_check(tn,r3, dict(), 'auto', 1, notes); assert r3[0]['judge'] == 'better' and 'link' not in r3[0] and 'do not build to a linked ELF file' in notes[0], notes
    finally: V.search.link_states, LY.read = keep
    src = inspect.getsource(V.run); assert 'link_mode = link' in src and 'link_check(t, live, baserow, link_mode,' in src and src.count('link = search.relink(') == 1      # (the parameter is read before the pairing takes the name)
    assert "'--link'" in inspect.getsource(cli.build_parser) and '--link' in cli.VARIANT_FLAGS and 'LINK AWAY' in V.__doc__ and 'num(all CUs)' in V.__doc__
    for k in ('link{rows', 'link_away[]', 'judge_unlinked', 'num_all'): assert k in contracts.CONTRACTS['variants'][2], k

def n4_isolate_says_what_it_is_at():
    """`recoder isolate`: the plan of a grid before it starts (branches, compiles of the first pass, the most the later passes
    can take, the time at the pace of a compile), a line when a long stretch begins, done / total with elapsed, left and the
    count of the whole run every PROGRESS_EVERY seconds, and a heartbeat when nothing was said for HEARTBEAT seconds."""
    import time
    from .. import isolate as IS
    L = IS.plan_lines('f', 646, 3, 9, 29, False, 3.3, 2)
    assert len(L) == 2 and 'grid plan: 646 branch(es); pass 1: 1938 compile(s) (3 probabilities each), about 53:18' in L[0] and 'up to 16796 more' in L[0] and 'at most about 7:41:53' in L[0] and '-j 2' in L[0] and '--branch LIST' in L[1], L
    L = IS.plan_lines('f', 4, 3, 9, 9, True, 2.0, 4); assert len(L) == 1 and '4 branch(es) x 9 probabilities = 36 compile(s), about 0:18 at 2.0 s a compile with -j 4' in L[0], L
    assert 'about' not in IS.plan_lines('f', 4, 3, 9, 29, False, None, 4)[0] and '232 compile(s)' in IS.plan_lines('f', 4, 3, 9, 29, True, None, 4, both=True)[0]
    S = IS.Session.__new__(IS.Session); said = []; now = time.time()
    S.progress = said.append; S.res = dict(name='f', jobs=0); S.J = 2; S.t0 = now - 100; S.ndone = 7; S.nhit = 0; S.csec = 2.0; S.phase = 'placing the markers of 646 branch(es)'; S.cur = None; S.last_said = S.t_result = now - 70; S._beat = S._beat_stop = None
    b = S.beat_line(now); assert 'still running - placing the markers of 646 branch(es); 7 compile(s) done in all, 1:40 elapsed, the last result 1:10 ago' in b and 'a compile takes about 2.0 s here, -j 2' in b, b
    S.cur = dict(label='grid, pass 1 of 3 (1, 50, 99 %)', n=10, N=40, t0=now - 20); b = S.beat_line(now); assert 'grid, pass 1 of 3 (1, 50, 99 %): 10/40 compile(s), about 1:00 left' in b, b
    S.cur = dict(label='control', n=0, N=40, t0=now - 20); assert 'control: 0/40 compile(s), about 0:40 left' in S.beat_line(now)                      # nothing came back yet: at the pace so far
    S.cur = None; keep = IS.PROGRESS_EVERY
    def pool(jobs, tick=None):                                                               # (the compiles: each takes 'a second' of a clock that is moved by hand)
        out = []
        for i, j in enumerate(jobs):
            r = ('k%d' % i, dict(sec=6.0, cached=(i == 1))); out.append(r); S._clock[0] += 6
            if tick: tick(i, r)
        return out
    S._pool = pool; S._clock = [now]; real = time.time; S.csec = 4.0
    try:
        IS.PROGRESS_EVERY = 10; time.time = lambda: S._clock[0]
        R = S.run([dict(i=k) for k in range(6)], label='grid, pass 1 of 3', groups=[0, 0, 0, 1, 1, 1])
    finally: time.time = real; IS.PROGRESS_EVERY = keep
    assert len(R) == 6 and S.ndone == 13 and S.nhit == 1 and S.cur is None and S.res['jobs'] == 6 and 4.0 < S.csec < 6.0
    assert said[0].startswith('  [isolate f] grid, pass 1 of 3: 6 compile(s) to do for 2 branch(es), about 0:12 at 4.0 s a compile with -j 2') and 'so far 7 compile(s), 1:40 elapsed' in said[0], said[0]
    assert len(said) == 4 and '2/6 compile(s), branch 0/2 (1 from the cache), 0:12 elapsed, about 0:24 left; run: 9 compile(s), 1:52' in said[1] and '6/6 compile(s), branch 2/2 (1 from the cache), 0:36 elapsed; run: 13 compile(s), 2:16' in said[3], said[1:]
    said.clear(); S._clock = [now]; R = S.run([dict(i=0)]); assert said == [] and S.ndone == 14                                                       # a single compile without a label: counted, not announced
    src = inspect.getsource(IS.run); assert 'plan_lines(' in src and "S.at('the reference compile" in src and "S.at('the grid of" in src
    assert IS.HEARTBEAT >= 3 * IS.PROGRESS_EVERY and '_beat_stop.set()' in inspect.getsource(IS.Session.close) and 'progress=say' in inspect.getsource(cli.p_isolate)
    S2 = IS.Session.__new__(IS.Session); out2 = []; S2.progress = out2.append; S2.res = dict(name='g', jobs=0); S2.J = 1; S2.t0 = time.time() - 5; S2.ndone = 0; S2.nhit = 0; S2.csec = None; S2.phase = 'x'; S2.cur = None; S2._beat = S2._beat_stop = None
    S2.last_said = S2.t_result = time.time() - 2 * IS.HEARTBEAT; keepb = IS.HEARTBEAT
    try:
        IS.HEARTBEAT = 0.2; S2.last_said = time.time() - 1; S2.at('the profile dump'); deadline = time.time() + 5
        while not out2 and time.time() < deadline: time.sleep(0.05)
    finally:
        IS.HEARTBEAT = keepb
        if S2._beat_stop is not None: S2._beat_stop.set()
    assert out2 and 'still running - the profile dump' in out2[0], out2                                                                                # the heartbeat thread speaks by itself

def n5_status_names_the_linked_file_and_the_num():
    """`recoder status -v`: a line per unit for the linked file - SHA-256 next to the original's, the layout figures, the order
    of the functions, the unwind tables, the num as apply-patch counts it -, and a warning when a figure is further from the
    original than in the previous record; the num of the apply path says what it sums."""
    from .. import status as ST, layout as LY
    import io, contextlib
    rows = [dict(name='.text', orig=0x40, before=None, after=0x48, away=False, closer=False), dict(name='size', orig=100, before=None, after=100, away=False, closer=False)]
    lk = dict(sha='a' * 64, orig_sha='b' * 64, size=100, identical=False, rows=rows, sections=[dict(name='.ARM.extab', orig=0x10, before=None, after=0x18)], m={'.text': 0x48, 'size': 100}, o={'.text': 0x40, 'size': 100},
              order=dict(funcs=12, moved=2, first=[dict(func='f', by=-1), dict(func='g', by=3)], only_orig=0, only_rebuilt=1),
              unwind=dict(funcs=10, same=9, differ=[dict(func='h', why='opcodes')], unverified=0, only_orig=0, only_rebuilt=0, extab=[0x10, 0x18], exidx=[0x20, 0x20]))
    T = ST.link_lines([('u', 'U.lib', False, dict(link=lk, num={'a': 0, 'b': 2, 'c': 1}), None, ''), ('v', 'V.lib', True, dict(link=dict(lk, identical=True, rows=[dict(rows[1])])), None, ''), ('w', 'W', False, dict(), None, '')])
    assert len(T) == 5 and 'U.lib' in T[0] and 'sha256 aaaaaaaaaaaaaaaa (original bbbbbbbbbbbbbbbb)   .text 0x48 (original 0x40, +8)  size 100 =' in T[0], T[0]
    assert 'other loaded sections: .ARM.extab 0x18 (original 0x10)' in T[1] and 'order: 12 functions both have, 2 out of place (f -1, g +3); only in the original 0, only in the rebuild 1   num 3 over 3 CU(s) (b 2, c 1)' in T[2], T[1:3]
    assert 'unwind: .ARM.exidx 0x20 = .ARM.extab 0x18 (original 0x10): 10 function entries, 1 differ: h (opcodes)' in T[3] and '= the original (IDENTICAL)' in T[4], T[3:]
    base = dict(built=1, sha_ok=0, total=dict(match=3, align=0, diff=1, missing=0), cu={}, link=dict(m={'.text': 0x40, 'size': 100}, o={'.text': 0x40, 'size': 104}))
    cur = dict(base, link=dict(m={'.text': 0x44, 'size': 102}, o={'.text': 0x40, 'size': 104}))
    assert ST.worse(base, cur) == ['link layout: .text 0x40 → 0x44, further from the original (0x40)'] and ST.worse(cur, base) == ['link layout: size 102 → 100, further from the original (104)']
    assert not ST.worse(dict(base, link=None), cur) and not ST.worse(base, dict(cur, sha_ok=1))            # no figures in the previous record: nothing to compare; a file that is the original is not away
    assert "tot.pop('link', None)" in inspect.getsource(ST.last) and 'rec_total' in inspect.getsource(ST.run_all)                                       # (the figures ride with the totals in the record and are taken out again: `total` stays the grade counts)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf): cli._num_note(next(iter(core.TARGETS)), dict(num={'a': 2, 'b': 0, 'c': 1}), dict(num={'a': 2, 'b': 0, 'c': 3}))
    t_ = buf.getvalue(); assert 'summed over all 3 CU(s) of the target: a 2, c 1 -> 3' in t_ and '`status -v` prints this sum' in t_ and 'renum' in t_, t_
    for k in ('link{sha', 'num{CU'): assert k in contracts.CONTRACTS['status'][2], k
    src = inspect.getsource(cli.p_status); assert 'status.link_lines(rows)' in src and 'link=c.get(' in src and "cur['link'] = link_info(orig, prod" in inspect.getsource(ST.run_all)

def n6_block_order_simulator():
    """bbro.py (`recoder bbro`): the heap gives equal keys back in the order of GCC's fibheap, the functions of a dump are named
    for both header forms (GCC 4.6; 4.7 and later), a dump of GCC 4.7+ without blocks and edges (the plain -fdump-rtl-bbro) is
    refused with the option to use, and the command line reads block frequencies and edge probabilities."""
    from .. import bbro as BB
    h = BB.H(); nodes = {k: h.insert(key, k) for k, key in (('a', -5), ('b', -9), ('c', -5), ('d', -1), ('e', -9))}
    assert h.n == 5 and h.extract().data == 'b' and h.extract().data == 'e'                    # the smallest key first; equal keys in the order the lists hold them
    nodes['d'] = h.replace(nodes['d'], -7); assert h.extract().data == 'd'; h.delete(nodes['a']); assert h.extract().data == 'c' and h.n == 0 and h.extract() is None
    d_ = _tmp('bbro_'); p5 = d_ + '/x.c.254r.bbro'; p46 = d_ + '/y.c.206r.bbro'; p0 = d_ + '/z.c.254r.bbro'
    try:
        open(p5, 'w').write('\n;; Function f (f, funcdef_no=3, decl_uid=1234, cgraph_uid=3)\n\nSTC - round 1\nTrace 1 (round 1):  2 [10000]\nFinal order:\n2 \nReordered sequence:\n 2 bb 2  [10000]\n\n(note 1 0 2 NOTE_INSN_DELETED)\n')
        open(p46, 'w').write('\n;; Function int g(int) (_Z1gi)\n\n(note 1 0 2 NOTE_INSN_DELETED)\n\n;; Function h (h)\n\n')
        open(p0, 'w').write('\n(note 1 0 2 NOTE_INSN_DELETED)\n')
        assert BB.functions(p46) == ['_Z1gi', 'h'] and BB.functions(p5) == ['f'] and BB.is5(p5) and BB.is5(p5, 'f') and not BB.is5(p46) and not BB.is5(p5, 'g')
        try: BB.graph(p5, 'f'); assert False
        except BB.DumpError as e: assert 'no block listing' in str(e) and BB.DUMP5 in str(e) and BB.DUMP5 == '-fdump-rtl-bbro-details-blocks', str(e)      # the log is there, the blocks are not: the plain dump of GCC 4.7+
        try: BB.graph(p46, 'nope'); assert False
        except BB.DumpError as e: assert 'no function nope in the dump (its functions: _Z1gi, h)' in str(e), str(e)
        out = []; r = BB.run(p46, ['_Z1gi'], out=out.append); assert not r['ok'] and 'cannot be read' in out[0] and r['funcs'][0]['error'], out      # a function without a trace log: said, not raised
        out = []; r = BB.run(p5, out=out.append); assert not r['ok'] and BB.DUMP5 in out[0] and out[1].startswith('1 function(s): the compiler\'s order reproduced for 0, not 0, unreadable / not comparable 1'), out
        try: BB.run(p0, out=out.append); assert False
        except BB.DumpError as e: assert 'no function of a bbro dump' in str(e)
    finally: shutil.rmtree(d_, ignore_errors=True)
    assert BB.moved([1, 2, 3, 4], [1, 3, 2, 4]) == (2, 1) and BB.moved([1, 2], [1, 2]) == (0, -1) and BB.moved([1, 2], [1, 2, 3]) == (1, 2)
    ps = cli.build_parser(); a = ps.parse_args(['bbro', 'd.bbro', 'f', '--freq', '540=11,541=3', '--freq', 'bb7=0']); assert a.funcs == ['f'] and a.freq == ['540=11,541=3', 'bb7=0'] and a.against is None
    a = ps.parse_args(['bbro', 'd.bbro', 'f', '--freq', '126=x2.4', '--prob', '112-113=60', '--no-flow', '--blocks']); assert a.prob == ['112-113=60'] and a.no_flow and a.blocks
    assert 'bbro' in cli.NOCFG and 'bbro' in contracts.CONTRACTS and BB.EXACT is True and 'against(base, variant, symbol)' in BB.__doc__ and BB.DUMP5 in BB.__doc__ and BB.DUMP5 in contracts.CONTRACTS['bbro'][0]

_BBRO5 = r''';; Function f (f, funcdef_no=0, decl_uid=4100, cgraph_uid=0, symbol_order=0)%(mark)s

STC - round 1
Getting bb 2
Basic block 2 was visited in trace 0
  Possible start of this round: 4 (key: -5000)
Basic block 3 was visited in trace 0
Block 5 can't be copied because its size = 6.
Basic block 5 was visited in trace 0
Getting bb 4
Basic block 4 was visited in trace 1
STC - round 2
STC - round 3
STC - round 4
Trace 1 (round 1):  2 [10000] 3 [5000] 5 [10000]
Trace 2 (round 1):  4 [5000]
Connection: 4 5 exit
Redirecting fallthru edge 4->5 to 6
Duplicated bb 5 (created bb 6)
Final order:
2 3 5 4 6
Reordered sequence:
 2 bb 2  [10000]
 3 bb 3  [5000]
 4 bb 5  [5000]
 5 bb 4  [5000]
 6 duplicate of 5  [5000]

7 basic blocks, 7 edges.
basic block 0, loop depth 0, count 0, freq 10000, maybe hot
 prev block (nil), next block 2, flags: (RTL)
 pred:
 succ:       2 [100.0%]  (FALLTHRU)

basic block 2, loop depth 0, count 0, freq 10000, maybe hot
 prev block 0, next block 3, flags: (REACHABLE, RTL, MODIFIED)
 pred:       ENTRY [100.0%]  (FALLTHRU)
(note 5 1 6 2 [bb 2] NOTE_INSN_BASIC_BLOCK)
(insn 6 5 7 2 (set (reg:CC 100 cc)
        (compare:CC (reg:SI 0 r0 [ a ])
            (const_int 0 [0]))) t.c:3 186 {*arm_cmpsi_insn}
     (nil))
(jump_insn 7 6 8 2 (set (pc)
        (if_then_else (ne (reg:CC 100 cc)
                (const_int 0 [0]))
            (label_ref 20)
            (pc))) t.c:3 194 {arm_cond_branch}
     (expr_list:REG_DEAD (reg:CC 100 cc)
        (int_list:REG_BR_PROB 5000 (nil)))
 -> 20)
 succ:       3 [50.0%]  (FALLTHRU,CAN_FALLTHRU)
             5 [50.0%]  (CAN_FALLTHRU)

basic block 3, loop depth 0, count 0, freq 5000, maybe hot
 prev block 2, next block 4, flags: (REACHABLE, RTL, MODIFIED)
 pred:       2 [50.0%]  (FALLTHRU,CAN_FALLTHRU)
(note 8 7 9 3 [bb 3] NOTE_INSN_BASIC_BLOCK)
(insn 9 8 10 3 (set (reg:SI 4 r4 [orig:110 r ] [110])
        (const_int 1 [0x1])) t.c:4 613 {*thumb2_movsi_vfp}
     (nil))
(jump_insn 10 9 11 3 (set (pc)
        (label_ref 30)) t.c:4 201 {*arm_jump}
     (nil)
 -> 30)
 succ:       4 [100.0%]  (CAN_FALLTHRU)

basic block 4, loop depth 0, count 0, freq 5000, maybe hot
 prev block 3, next block 5, flags: (REACHABLE, RTL, MODIFIED)
 pred:       3 [100.0%]  (CAN_FALLTHRU)
(code_label 30 22 31 4 2 "" [1 uses])
(note 31 30 32 4 [bb 4] NOTE_INSN_BASIC_BLOCK)
(insn 32 31 33 4 (set (reg/i:SI 0 r0)
        (reg:SI 4 r4 [orig:110 r ] [110])) t.c:7 613 {*thumb2_movsi_vfp}
     (nil))
(insn 33 32 34 4 (use (reg/i:SI 0 r0)) t.c:7 -1
     (nil))
(jump_insn 34 33 35 4 (parallel [
            (return)
            (set/f (reg/f:SI 13 sp)
                (plus:SI (reg/f:SI 13 sp)
                    (const_int 8 [0x8])))
        ]) t.c:7 293 {*pop_multiple_with_writeback_and_return}
     (nil)
 -> return)
 succ:       EXIT [100.0%]

basic block 5, loop depth 0, count 0, freq 5000, maybe hot
 prev block 4, next block 6, flags: (REACHABLE, RTL, MODIFIED)
 pred:       2 [50.0%]  (CAN_FALLTHRU)
(code_label 20 11 21 5 3 "" [1 uses])
(note 21 20 22 5 [bb 5] NOTE_INSN_BASIC_BLOCK)
(insn 22 21 40 5 (set (reg:SI 4 r4 [orig:110 r ] [110])
        (const_int 2 [0x2])) t.c:6 613 {*thumb2_movsi_vfp}
     (nil))
 succ:       6 [100.0%]  (FALLTHRU,CAN_FALLTHRU)

basic block 6, loop depth 0, count 0, freq 5000, maybe hot
 prev block 5, next block 1, flags: (REACHABLE, RTL, MODIFIED)
 pred:       5 [100.0%]  (FALLTHRU,CAN_FALLTHRU)
(note 41 40 42 6 [bb 6] NOTE_INSN_BASIC_BLOCK)
(insn 42 41 43 6 (set (reg/i:SI 0 r0)
        (reg:SI 4 r4 [orig:110 r ] [110])) t.c:7 613 {*thumb2_movsi_vfp}
     (nil))
(insn 43 42 44 6 (use (reg/i:SI 0 r0)) t.c:7 -1
     (nil))
(jump_insn 44 43 45 6 (parallel [
            (return)
            (set/f (reg/f:SI 13 sp)
                (plus:SI (reg/f:SI 13 sp)
                    (const_int 8 [0x8])))
        ]) t.c:7 293 {*pop_multiple_with_writeback_and_return}
     (nil)
 -> return)
 succ:       EXIT [100.0%]

basic block 1, loop depth 0, count 0, freq 10000, maybe hot
 prev block 6, next block (nil), flags: (REACHABLE, RTL)
 pred:       4 [100.0%]
             6 [100.0%]
 succ:

Reordered sequence:
 2 bb 2  [10000]
 3 bb 3  [5000]
 4 bb 4  [5000]
 5 bb 5  [5000]
 6 bb 6  [5000]

(note 1 0 5 NOTE_INSN_DELETED)
'''

def n7_block_order_of_gcc5():
    """bbro.py on a dump of GCC 4.7+ (written by hand in the form `-fdump-rtl-bbro-details-blocks` of GCC 5 gives: an if / else that
    meets again, `if (a) r = 1; else r = 2; return r;` with even odds): the blocks, edges, exact probabilities and sizes are read,
    the pass (sim5) gives the order and the log of the dump - the tie between the two arms goes to the one that stood behind the
    branch, the block both arms reach (two insns, 6 bytes: more than a 2-byte jump, so it stays in the trace; not more than 16,
    so the end of the other trace gets a copy of it) -; with a lower frequency for the other arm the order turns round (the
    successor with the clearly lower frequency is the better one), with another probability the frequencies follow (flow), and
    a function that is `unlikely executed` keeps the original order (the pass for size)."""
    from .. import bbro as BB
    d_ = _tmp('bbro5_'); p = d_ + '/t.c.254r.bbro'; q = d_ + '/u.c.254r.bbro'
    try:
        open(p, 'w').write('\n' + _BBRO5.replace('%(mark)s', '')); open(q, 'w').write('\n' + _BBRO5.replace('%(mark)s', ' (unlikely executed)'))
        g = BB.graph(p, 'f', learned=False)
        assert g.gcc == 5 and g.thumb and g.ujl == 2 and g.final == [2, 3, 5, 4, 5] and g.freq == {2: 10000, 3: 5000, 4: 5000, 5: 10000} and g.entry == 2 and g.entryfreq == 10000, (g.final, g.freq)
        S = {b: [(e[0], e[1], sorted(e[2])) for e in es] for b, es in g.succ.items()}
        assert S[2] == [(3, 5000, ['can_fallthru', 'fallthru']), (4, 5000, ['can_fallthru'])] and S[3] == [(5, 10000, ['can_fallthru'])] and S[4] == [(5, 10000, ['can_fallthru', 'fallthru'])] and S[5] == [(-1, 10000, [])], S
        assert [e[3] for e in g.pred[5]] == [3, 4] and g.exact == {2} and g.size == {5: 6} and g.est == {2: 4, 3: 6, 4: 4, 5: 6} and g.adj == {(2, 3), (4, 5)} and g.dupins == {6: 5} and not g.calls and g.condjump == {2}, (g.est, g.adj)
        assert BB.order(g) == g.final and BB.logdiff(g) is None                                    # the order and, line by line, the log of the dump
        r = BB.replay(p, 'f'); assert r['same'] and r['blocks'] == 5
        w = BB.what_if(p, 'f', {4: 4000}); assert w['order'] == [2, 4, 5, 3, 5] and w['places'] == 2 and w['at'] == 1 and w['freq'] == {4: [5000, 4000]} and w['learned'], w        # the arm with the lower frequency first
        assert BB.what_if(p, 'f', {4: ('x', 0.8), 9: 1})['order'] == w['order'] and BB.what_if(p, 'f', {4: ('x', 0.8), 9: 1})['unknown'] == [9]
        assert BB.what_if(p, 'f', {4: 4600})['order'] == g.final                                   # within a tenth: still a tie, the arm behind the branch
        fr, P = BB.flow(g, {(2, 4): 9000}); assert P == {(2, 3): 1000, (2, 4): 9000} and fr == {3: 1000, 4: 9000}, (fr, P)
        w = BB.what_if(p, 'f', prob={(2, 4): 9000, (7, 8): 1}); assert w['prob'] == {'2-3': [5000, 1000], '2-4': [5000, 9000]} and w['flow'] == {3: [5000, 1000], 4: [5000, 9000]} and w['bad_edges'] == ['7-8'] and w['order'] == [2, 4, 5, 3, 5], w
        assert BB.what_if(p, 'f', prob={(2, 4): 9000}, flowed=False)['flow'] == {}
        B = BB.blocks(p, 'f'); assert [(x['bb'], x['freq'], x['size'], x['est'], x['lines'], x['copy']) for x in B] == [(2, 10000, 4, True, [3, 3], False), (3, 5000, 6, True, [4, 4], False), (5, 10000, 6, False, [7, 7], False), (4, 5000, 4, True, [6, 6], False), (5, 10000, 6, False, [7, 7], True)], B
        out = []; res = BB.run(p, ['f'], out=out.append); assert res['ok'] and "the simulated order is the compiler's" in out[0], out
        out = []; res = BB.run(p, ['f'], freq={4: 4000}, prob={(2, 4): 9000}, out=out.append); assert 'bb 4 5000 -> 4000' in out[0] and 'edge 2-4 50.00% -> 90.00%' in out[0] and 'first at 1: dump 2 3 5 4 5 | with the frequencies 2 4 5 3 5' in out[0], out
        out = []; res = BB.run(p, ['f'], listing=True, out=out.append); assert len(out) == 7 and '#N: the number the block carries in the block listing' in out[1] and 'bb 5 ' in out[4] and '#4 ' in out[4] and 'size  6' in out[4] and '-> exit (100.0%, no fall-through)' in out[4] and out[6].endswith('[copy]') and [x['no'] for x in res['funcs'][0]['rows']] == [2, 3, 4, 5, 6], out
        a = BB.against(p, p, 'f'); assert a['comparable'] and a['same_cfg'] and a['right'] and a['changed'] == {} and a['probs'] == 0 and a['other_flags'] == 0 and a['other_code'] == 0 and 'renumbered' not in a, a
        gs = BB.graph(q, 'f', learned=False); assert gs.unlikely and not g.unlikely and BB.order(gs) == [2, 3, 4, 5], BB.order(gs)        # for size: the original order, no copy
    finally: shutil.rmtree(d_, ignore_errors=True)

def n8_link_layout_taken_apart():
    """layout.py: the figures taken apart per function (code, unwind entry, line program) and per section (detail, decompose),
    and the rule a change is held to (judge): a function that reaches the original while others - which the change does not
    alter - still differ the other way moves the sums away from the original and is no regression (`explained`); an own part
    that ends further is one whatever the sums do; padding that ends further while the function the change alters is not the
    original's yet is one (4 bytes closer in the function, 8 further in `.text`), and is none when that function ends as in the
    original. Shown by the apply path (the lines `link parts`) and used by the link check of `recoder variants`."""
    from .. import layout as LY, variants as V
    from . import demo
    import io, copy, struct, contextlib
    def mk(sha, funcs, text, extab=0, rodata=0x100, dline=0):
        a = 0x1000; secs = {}; sections = {}
        for n, sz in (('.text', text), ('.rodata', rodata), ('.ARM.extab', extab), ('.ARM.exidx', 8 * len(funcs))):
            secs[n] = [a, a, sz, 1]; sections[n] = [a, sz]; a += sz
        rw = 0x10000 + a; secs['.data'] = [rw, a, 0x40, 1]; sections['.data'] = [rw, 0x40]; secs['.bss'] = [rw + 0x40, a + 0x40, 0x100, 3]; sections['.bss'] = [rw + 0x40, 0x100]
        if dline: secs['.debug_line'] = [0, a + 0x40, dline, 0]
        return dict(size=a + 0x40 + dline + 0x200, sha=sha, elf=True, type='ET_EXEC', sections=sections, loads=[dict(name='RX', offset=0, vaddr=0, filesz=a, memsz=a), dict(name='RW', offset=a, vaddr=rw, filesz=0x40, memsz=0x140)],
                    detail=dict(v=LY.DETAIL, secs=secs, funcs={n: ['.text'] + list(r) + [8, 0, 0, 0] for n, r in funcs.items()}, unwind=True, line=bool(dline)))
    # one function reaches the original, two others still differ: the sums end further, nothing the change alters does
    O = mk('o', dict(f=[100, 120], g=[200, 60], h=[300, 32]), 608, 212); B = mk('b', dict(f=[100, 124], g=[200, 32], h=[300, 40]), 608, 196); A = mk('a', dict(f=[100, 120], g=[200, 32], h=[300, 40]), 608, 192)
    c = LY.compare(O, B, A)
    assert c['away'] == ['RX filesz', 'RX memsz', 'RW offset', 'size'] and c['held'] == [] and c['explained'] == ['.ARM.extab', 'RX filesz', 'RX memsz', 'RW offset', 'size'], (c['away'], c['held'], c['explained'])
    T = [p for p in c['parts']['parts'] if p['touched']]; assert len(T) == 1 and (T[0]['func'], T[0]['kind'], T[0]['o'], T[0]['b'], T[0]['a'], T[0]['own'], T[0]['away'], T[0]['closer']) == ('f', 'extab', 120, 124, 120, True, False, True), T
    s = next(x for x in c['parts']['secs'] if x['name'] == '.ARM.extab'); assert (s['u'], s['nb'], s['na'], s['raw'], s['away']) == (-20, 4, 0, True, False) and [(p['func'], p['b'] - p['o']) for p in s['still']] == [('g', -28), ('h', 8)], s
    r = {x['name']: x for x in c['rows']}; assert r['RX filesz']['explained'] and r['RX filesz']['u'] == -20 and r['RX filesz']['net'] == [4, 0] and r['RX filesz']['feed'] == ['.ARM.extab'] and 'held' not in r['RX filesz']
    bd = LY.breakdown(c)
    assert bd[0] == 'link parts: ok - nothing the edit alters (1 part(s)) is held against it; .ARM.extab, RX filesz, RX memsz, RW offset, size end further from the original by parts it does not alter', bd[0]
    assert bd[1] == '  f: unwind entry 124 -> 120 (original 120) =' and bd[2] == '  .ARM.extab 0xc4 -> 0xc0 (original 0xd4, -16 -> -20): further only by parts the edit does not alter (g unwind entry -28, h unwind entry +8)', bd[1:3]
    assert bd[3] == '  RX filesz 0x143c -> 0x1438 (original 0x144c, -16 -> -20): further only by parts the edit does not alter (.ARM.extab -20)' and len(bd) == 7, bd[3:]
    assert LY.held_text(c) == '' and 'RX filesz 0x1438 (original 0x144c, -20; before 0x143c: further, by parts the change does not alter)' in LY.text(c)
    c = LY.compare(O, A, B)                                                              # the other way round: the sums end closer, the function further
    assert c['away'] == [] and c['held'] == ['f unwind entry'] and c['explained'] == [] and LY.held_text(c) == 'f unwind entry 120 -> 124 (original 120), .ARM.extab 0xc0 -> 0xc4 (original 0xd4)', (c['held'], LY.held_text(c))
    assert LY.breakdown(c)[:3] == ['link parts: REGRESSION - the edit is held to f unwind entry', '  f: unwind entry 120 -> 124 (original 120) AWAY', '  .ARM.extab 0xc0 -> 0xc4 (original 0xd4, -20 -> -16): AWAY - f unwind entry'], LY.breakdown(c)[:3]
    # kept without the functions of the original (the cache of the link checks), and through JSON: the same; of another original: no parts, the figures alone
    Bs = LY.slim(copy.deepcopy(B), O); As = LY.slim(copy.deepcopy(A), O); assert list(Bs['detail']['funcs']) == ['f', 'g', 'h'] and list(As['detail']['funcs']) == ['g', 'h'] and As['detail']['slim'] == 'o' and As['detail']['gone'] == []
    c = LY.compare(O, json.loads(json.dumps(Bs)), json.loads(json.dumps(As))); assert c['held'] == [] and c['explained'][0] == '.ARM.extab' and LY.breakdown(c)[1] == bd[1]
    c = LY.compare(dict(O, sha='x'), Bs, As); assert c['parts'] is None and c['held'] == c['away'] == ['RX filesz', 'RX memsz', 'RW offset', 'size'] and LY.breakdown(c) == [] and LY.held_text(c) == LY.away_text(c)
    O2 = mk('o', dict(f=[100, 120], g=[200, 60], h=[300, 32], k=[40, 0]), 648, 212); Bk = LY.slim(copy.deepcopy(B), O2); assert Bk['detail']['gone'] == ['k'] and 'k' not in LY._frows(Bk['detail'], O2) and len(LY._frows(Bk['detail'], O2)) == 3
    # 4 bytes closer in the function, 8 further in the section (the padding in front of an aligned function behind it): held to the padding
    O = mk('o', dict(s=[88, 0], r=[40, 0], q=[64, 0]), 204); B = mk('b', dict(s=[80, 0], r=[44, 0], q=[64, 0]), 204); A = mk('a', dict(s=[84, 0], r=[44, 0], q=[64, 0]), 212)
    c = LY.compare(O, B, A)
    assert c['away'] == ['.text', 'RX filesz', 'RX memsz', 'RW offset', 'size'] and c['held'] == ['.text padding', 'RX filesz', 'RX memsz', 'RW offset', 'size'] and c['explained'] == [] and not c['parts']['excused'], (c['away'], c['held'])
    assert LY.held_text(c).startswith('.text padding 16 -> 20 (original 12), .text 0xcc -> 0xd4 (original 0xcc), RX filesz 0x11e4 -> 0x11ec (original 0x11e4)'), LY.held_text(c)
    bd = LY.breakdown(c, 'variant')
    assert bd[0] == 'link parts: REGRESSION - the variant is held to .text padding, RX filesz, RX memsz, RW offset, size' and bd[1] == '  s: code 80 -> 84 (original 88) closer', bd[:2]
    assert bd[2] == "  .text 0xcc -> 0xd4 (original 0xcc, +0 -> +8), padding 16 -> 20 (original 12) further: AWAY - padding ends further, and s code is not the original's yet" and bd[3].endswith('(original 0x11e4, +0 -> +8): AWAY - by .text'), bd[2:4]
    assert 'before 0xcc: AWAY)' in LY.cell(c['rows'][0]) and c['rows'][0]['held']
    A2 = mk('a2', dict(s=[88, 0], r=[44, 0], q=[64, 0]), 216); c = LY.compare(O, B, A2)       # the function ends as in the original: the padding follows the function the change does not alter
    assert c['away'][0] == '.text' and c['held'] == [] and c['explained'][0] == '.text' and c['parts']['excused'] and next(x for x in c['parts']['secs'] if x['name'] == '.text')['excused']
    bd = LY.breakdown(c)
    assert bd[2] == '  .text 0xcc -> 0xd8 (original 0xcc, +0 -> +12), padding 16 -> 20 (original 12) further: further by parts the edit does not alter (r code +4); what ends further follows them - every own part the edit alters ends as in the original', bd[2]
    assert bd[3].startswith('  RX filesz 0x11e4 -> 0x11f0 (original 0x11e4, +0 -> +12): further by parts the edit does not alter (.text +4); what follows of what it alters (padding, alignment) follows them') and bd[4] == '  RX memsz 0x11e4 -> 0x11f0 (original 0x11e4, +0 -> +12): as RX filesz', bd[3:5]
    A3 = mk('a3', dict(s=[76, 0], r=[44, 0], q=[64, 0]), 200); c = LY.compare(O, B, A3)       # the function further: held to it, whatever the section does
    assert c['held'][0] == 's code' and '  s: code 80 -> 76 (original 88) AWAY' in LY.breakdown(c)
    A4 = mk('a4', dict(s=[84, 0], r=[44, 0], q=[64, 0]), 208); c = LY.compare(O, B, A4)       # 4 closer, the padding as it was: the section 4 further only by r
    assert c['away'][0] == '.text' and c['held'] == [] and c['explained'][0] == '.text'
    B5 = mk('b5', dict(s=[88, 0], r=[40, 0], q=[64, 0]), 204); A5 = mk('a5', dict(s=[88, 0], r=[40, 0], q=[64, 0]), 204, rodata=0x104); c = LY.compare(O, B5, A5)      # a section no function is counted in: held to itself
    assert c['held'] == ['.rodata', 'RX filesz', 'RX memsz', 'RW offset', 'size'] and LY.breakdown(c)[1] == '  .rodata 0x100 -> 0x104 (original 0x100, +0 -> +4): AWAY', LY.breakdown(c)
    c = LY.compare(O, B5, B5); assert c['held'] == [] and LY.breakdown(c) == ['link parts: the edit alters no size (code, unwind entries, line programs, sections)']
    # a function the original does not have (its name may stand for another one there) is not judged by itself: it counts with what follows - held only where the section ends further
    B6 = mk('b6', dict(s=[80, 0], r=[40, 0]), 132); A6 = mk('a6', dict(s=[80, 0], r=[40, 0], x=[16, 0]), 148); c = LY.compare(O, B6, A6)
    assert c['held'] == [] and c['away'] == [] and '  x: code 0 -> 16 (original has none) further, unwind index 0 -> 8 (original has none) further' in LY.breakdown(c), (c['held'], LY.breakdown(c))
    A7 = mk('a7', dict(s=[88, 0], r=[40, 0], q=[64, 0], x=[16, 0]), 220); c = LY.compare(O, B5, A7); assert c['held'][:2] == ['x code', 'x unwind index'] and c['away'][0] == '.text', c['held']
    assert LY.compare(O, None, B)['held'] == [] and LY.compare(O, None, B)['parts'] is None
    # the line program of a function: its rows, its bytes, the bytes of the way in (they depend on the neighbour) - a program written by hand
    hdr = bytes([2, 1, 0xfb, 14, 13]) + bytes([0, 1, 1, 1, 1, 0, 0, 0, 1, 0, 0, 1]) + b'\0' + b'a.c\0\0\0\0' + b'\0'
    prog = b'\x00\x05\x02' + struct.pack('<I', 0x1000) + bytes([20, 47, 2, 6, 18, 33, 2, 7, 0, 1, 1])
    unit = struct.pack('<H', 2) + struct.pack('<I', len(hdr)) + hdr + prog; dl = struct.pack('<I', len(unit)) + unit
    at = lambda a: 'f' if 0x1000 <= a < 0x1010 else ('g' if 0x1010 <= a < 0x1020 else None)
    assert LY._line_parts(dl, at) == {'f': [2, 1, 8], 'g': [2, 1, 8]} and LY._line_parts(dl + dl, at) == {'f': [4, 2, 16], 'g': [4, 2, 16]} and LY._line_parts(dl[:-3], at) == {}, LY._line_parts(dl, at)
    assert sum(sum(x[1:]) for x in LY._line_parts(dl, at).values()) == len(prog)                                    # (every byte of the program is somebody's - the end of the sequence the last function's way out; the header nobody's)
    O = mk('o', dict(f=[16, 0], g=[16, 0]), 32, dline=len(dl)); O['detail']['funcs']['f'][4:] = [2, 1, 8]; O['detail']['funcs']['g'][4:] = [2, 1, 8]
    B = copy.deepcopy(O); B['sha'] = 'b'; B['detail']['funcs']['g'][4:] = [3, 4, 8]; B['detail']['secs']['.debug_line'][2] += 3; B['size'] += 3
    A = copy.deepcopy(B); A['sha'] = 'a'; A['detail']['funcs']['g'][4:] = [4, 7, 8]; A['detail']['secs']['.debug_line'][2] += 3; A['size'] += 3
    c = LY.compare(O, B, A); assert c['held'] == ['g line program', 'size'] and '  g: line program 4 -> 7 (original 1, rows 3 -> 4 of 2) AWAY' in LY.breakdown(c), (c['held'], LY.breakdown(c))
    c = LY.compare(O, A, B); assert c['held'] == [] and c['closer'] == ['size'] and '  g: line program 7 -> 4 (original 1, rows 4 -> 3 of 2) closer' in LY.breakdown(c)
    # the unwind tables: what each entry of the index takes in .ARM.extab
    class Img:
        def sec(self, n): return {'.ARM.exidx': (0x2000, ix), '.ARM.extab': (0x3000, bytes(0x18))}.get(n)
    rel = lambda to, at_: (to - at_) & 0x7fffffff
    ix = b''.join(struct.pack('<II', rel(fn_, 0x2000 + 8 * k), w if w is not None else rel(xt, 0x2004 + 8 * k)) for k, (fn_, w, xt) in enumerate(((0x1000, None, 0x3000), (0x1010, 0x80b0b0b0, 0), (0x1020, 1, 0), (0x1031, None, 0x3010))))
    assert LY._unwind_sizes(Img()) == {0x1000: [16, 8], 0x1010: [0, 8], 0x1020: [0, 8], 0x1030: [8, 8]}, LY._unwind_sizes(Img())
    if demo.have_fixtures(): assert LY.detail(demo.fix('util.o')) == {} and LY.detail('/nonexistent') == {}                 # (a relocatable file: no parts - the figures alone)
    assert LY._short('_ZN4CWsc9interpretEv') == 'CWsc::interpret' and LY._short('_ZL3fooi.isra#2') == 'foo#2' and LY._CLONE.sub(r'.\1', 'f.isra.3.constprop.12') == 'f.isra.constprop'
    # the apply path prints the parts and is held to them; the link check of `recoder variants` likewise
    O = mk('o', dict(f=[100, 120], g=[200, 60], h=[300, 32], s=[88, 0]), 700, 212); B = mk('b', dict(f=[100, 124], g=[200, 32], h=[300, 40], s=[80, 0]), 700, 196); A = mk('a', dict(f=[100, 120], g=[200, 32], h=[300, 40], s=[80, 0]), 700, 192)
    Fs = mk('f', dict(f=[100, 124], g=[200, 32], h=[300, 40], s=[84, 0]), 708, 196)                                    # s 4 closer, `.text` 8 further
    keep = cli._ORIG_LAYOUT.get('t?'); cli._ORIG_LAYOUT['t?'] = O
    try:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf): r = cli._layout_check('t?', dict(layout=B), dict(layout=A))
        assert r['away'] == ['RX filesz', 'RX memsz', 'RW offset', 'size'] and r['held'] == [] and r['explained'][0] == '.ARM.extab' and r['text'] == '' and r['breakdown'][0].startswith('link parts: ok') and 'LINK REGRESSION' not in buf.getvalue() and '\n  link parts: ok - nothing the edit alters' in buf.getvalue() and '\n    f: unwind entry 124 -> 120 (original 120) =' in buf.getvalue(), buf.getvalue()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf): r = cli._layout_check('t?', dict(layout=B), dict(layout=Fs))
        assert r['held'] == ['.text padding'] and r['away'] == ['.text'] and '! LINK REGRESSION: the edit moves .text padding away from the original - .text padding 20 -> 24 (original 12), .text 0x2bc -> 0x2c4 (original 0x2bc)' in buf.getvalue(), buf.getvalue()      # (the segment ends closer - the unwind table is short -, the section it alters further)
    finally:
        if keep is None: cli._ORIG_LAYOUT.pop('t?', None)
        else: cli._ORIG_LAYOUT['t?'] = keep
    for fn in ('p_apply', 'p_apply_patch'): assert "['held']" in inspect.getsource(getattr(cli, fn)) and "['away']" not in inspect.getsource(getattr(cli, fn)), fn
    assert 'layout.detail(lib)' in inspect.getsource(search.fullbuild) and 'layout.slim(' in inspect.getsource(search.fullbuild) and LY.VERSION >= 2
    vargs = (False, False, 0, False, -5, False, False, False, False, False); rows = [dict(name='a', judge='match', _mods={'f': 'a'}, _vargs=(False, False, 1, True, -9, False, False, False, False, False)), dict(name='F', judge='better', _mods={'f': 'F'}, _vargs=vargs)]
    keep = (V.search.link_states, LY.read); tn = next(iter(core.TARGETS)); base = {}
    try:
        V.search.link_states = lambda t, jobs, J=1, tick=None: [dict(size=1, identical=False, layout={None: B, 'a': A, 'F': Fs}[m.get('f')], num={}, numgap=0) for m in jobs]; LY.read = lambda p, digest=True: O
        V.link_check(tn, rows, base, 'auto', 1, [])
    finally: V.search.link_states, LY.read = keep
    a, f = rows
    assert a['judge'] == 'match' and 'link_away' not in a and a['link']['held'] == [] and a['link']['away'] == ['RX filesz', 'RX memsz', 'RW offset', 'size'] and a['link']['explained'][0] == '.ARM.extab' and a['link']['breakdown'][0].startswith('link parts: ok - nothing the variant alters'), a['link']
    assert V._link_tail(a)[0] == '' and V._link_tail(a)[1].startswith('   link: ' + '  '.join(LY.cell(x) for x in a['link']['rows'] if x['name'] in a['link']['changed']) + '   sha256 ') and 'further, by parts the change does not alter' in V._link_tail(a)[1] and 'AWAY' not in V._link_tail(a)[1]
    assert f['judge'] == 'mixed' and f['judge_unlinked'] == 'better' and f['link_away'][0] == '.text padding' and V._link_tail(f)[0].startswith('   LINK AWAY: .text padding 20 -> 24 (original 12), .text 0x2bc -> 0x2c4 (original 0x2bc)'), (f['judge'], V._link_tail(f))
    for k in ('held[]', 'explained[]', 'breakdown[]'): assert k in contracts.CONTRACTS['apply-patch'][2] and k in contracts.CONTRACTS['variants'][2], k

def n9_where_things_stand():
    """What no function holds and no size shows: the order of the entries of .debug_info (the abstract instances of inlined
    functions - dies.py) and the order the functions are emitted in. status has a column and a line for it and warns when it
    grows; apply / apply-patch hold an edit to it (dies-regressed); variants judges by it - `dies-only` instead of `no-change`,
    `better` / `worse` instead of `same` when only the order, num or the entries move - and does not fold variants whose
    entries stand in another order."""
    from .. import dies as D, status as ST, variants as V, search, layout as LY
    import io, contextlib
    # the measure: the fewest entries that have to move, and those one side only has
    o = ['memset', 'sprintf', 'pwm', 'memcpy', 'setvar', 'key_up', 'atoi', 'strncat', 'main']; r = ['memset', 'sprintf', 'pwm', 'setvar', 'key_up', 'atoi', 'memcpy', 'strncat', 'extra', 'main']
    d = D.seq_diff(o, r, {'memcpy': 'abstract', 'extra': 'abstract'})                          # one entry that stands three places further back (not: three that each stand one further to the front), and one the rebuild alone has
    assert d['n'] == 9 and d['moved'] == [dict(die='memcpy', by=3, kind='abstract')] and d['only_rebuilt'] == ['extra'] and not d['only_orig'] and d['dist'] == 2 and d['kinds'] == {'extra': 'abstract'}, d
    assert D.seq_diff(o, o)['dist'] == 0 and D.seq_diff(o, list(reversed(o)))['dist'] == len(o) - 1 and D.seq_diff(['a', 'b'], ['b'])['only_orig'] == ['a']
    sb = dict(v=1, cus=2, dist=0, abs=0, state={'m.c': [0, 'aa', 0], 'n.c': [0, 'bb', 0]}, first=[], differ={}); sa = dict(v=1, cus=2, dist=3, abs=2, state={'m.c': [3, 'cc', 2], 'n.c': [0, 'bb', 0]}, first=[['m.c', 'memcpy', -12, 'abstract'], ['m.c', 'key_up', 4, 'abstract'], ['m.c', 'x', 'rebuild only', 'subprogram']], differ={'m.c': [2, 0, 1]})
    same_n = dict(sa, state={'m.c': [3, 'dd', 2], 'n.c': [0, 'bb', 0]}); fn_only = dict(sb, dist=1, state={'m.c': [1, 'ee', 0], 'n.c': [0, 'bb', 0]}, first=[['m.c', 'probe', 'rebuild only', 'subprogram']])
    assert _has(D.delta(sb, sa), dict(away=['m.c'], closer=[], changed=['m.c'], before=0, after=3, abs=[0, 2], attrs=None, attrs_away=[])) and _has(D.delta(sa, same_n), dict(away=[], closer=[], changed=['m.c'], before=3, after=3, abs=[2, 2])) and D.delta({}, sa) is None
    assert _has(D.delta(sb, fn_only), dict(away=[], closer=[], changed=['m.c'], before=0, after=1, abs=[0, 0])) and D.delta(fn_only, sb)['closer'] == ['m.c']      # a function with code the rebuild alone has: counted, not what an edit is held to
    assert D.delta(dict(state={'m.c': [0, 'aa']}), dict(state={'m.c': [2, 'bb']}))['away'] == ['m.c']                                                # (a state kept before the abstract instances were counted apart: every entry)
    assert D.text(sa) == '3 entries of .debug_info not at the place of the original in 1 of 2 unit(s): m.c: memcpy -12 (abstract instance), m.c: key_up +4 (abstract instance), m.c: x rebuild only' and D.text(None) == '' and 'order of the original (2 unit(s) compared)' in D.text(sb), D.text(sa)
    assert D.away_text(sb, sa) == 'm.c 0 -> 2 abstract instance(s) of .debug_info out of place (memcpy -12 (abstract instance), key_up +4 (abstract instance))', D.away_text(sb, sa)
    # status: the column, the line of -v (with the CU of a function out of place), the warning
    base = dict(built=1, sha_ok=0, total=dict(match=10, align=0, diff=0, missing=0, dies=0), cu={}); cur = dict(base, total=dict(base['total'], dies=3))
    tb = ST.table([('u', 'u.lib', False, cur, base, '')]).split('\n'); assert tb[0].split()[10:13] == ['calls', 'blk/d/x', 'dies'] and tb[1].split()[10:13] == ['-', '-', '3'] and 'dies+3' in tb[1] and tb[-1].startswith('(dies: entries directly below the compilation units'), tb
    assert ST.table([('u', 'u.lib', False, dict(base, total=dict(match=1, align=0, diff=0, missing=0)), None, '')]).split('\n')[1].split()[10:13] == ['-', '-', '-']        # (no debug information: no figure)
    w = ST.worse(base, cur); assert len(w) == 1 and w[0].startswith('entries of .debug_info out of place') and w[0].endswith('0 → 3') and not ST.worse(cur, base) and not ST.worse(dict(base, total=dict(match=10, align=0, diff=0, missing=0)), cur), w      # (a record of before the figure was kept: nothing to compare)
    rows = [dict(name='size', orig=100, before=None, after=100, away=False, closer=False)]
    lk = dict(sha='a' * 64, orig_sha='b' * 64, size=100, identical=False, rows=rows, sections=[], m={'size': 100}, o={'size': 100}, order=dict(funcs=9, moved=2, first=[dict(func='conv#2', by=-1, cu='video'), dict(func='pick', by=-1, cu='codec')], only_orig=0, only_rebuilt=0), unwind=None, dies=sa)
    T = ST.link_lines([('u', 'U.lib', False, dict(link=lk), None, '')]); assert 'order: 9 functions both have, 2 out of place (video: conv#2 -1, codec: pick -1)' in T[1] and T[2].strip().startswith('dies: 3 entries of .debug_info not at the place of the original in 1 of 2 unit(s): m.c: memcpy -12 (abstract instance)'), T
    src = inspect.getsource(ST.link_info); assert 'dies.state(orig, prod)' in src and 'layout.owners(prod, objs)' in src and "cur['total']['dies']" in inspect.getsource(ST.run_all)
    for k in ('dies{cus, dist', 'cu (the object that defines it)', 'stale ('): assert k in contracts.CONTRACTS['status'][2], k
    # status --no-build: a copy that is not of the current sources is said, warned about and not recorded
    d_ = _tmp('stale_'); os.makedirs(d_ + '/src/sub'); os.makedirs(d_ + '/copy/sub'); os.makedirs(d_ + '/src/_build')
    for root in ('src', 'copy'):
        open('%s/%s/a.c' % (d_, root), 'w').write('int a;\n'); open('%s/%s/sub/b.h' % (d_, root), 'w').write('int b;\n')
    open(d_ + '/src/_build/x.o', 'w').write('o'); t = dict(name='zz', dir='zz'); keep = ST.SKIP
    try:
        ST.SKIP = ['_build*']
        assert ST.stale(t, d_ + '/copy', d_ + '/src') is None and ST.stale(t, d_ + '/nope', d_ + '/src') == 'no build copy'
        open(d_ + '/src/sub/b.h', 'w').write('int b; /* edited */\n'); assert ST.stale(t, d_ + '/copy', d_ + '/src') == 'sub/b.h differs from the copy'
        open(d_ + '/src/c.c', 'w').write('int c;\n'); assert ST.stale(t, d_ + '/copy', d_ + '/src') == 'c.c is not in the copy'
    finally: ST.SKIP = keep; shutil.rmtree(d_, ignore_errors=True)
    src = inspect.getsource(ST.run_all); assert 'stale(t)' in src and "cur['stale']" in src and "if record and not cur.get('stale')" in src and 'STALE COPY' in src and "stale=c.get('stale')" in inspect.getsource(cli.p_status)
    assert 'status.stale(t)' in inspect.getsource(__import__('recoder.lint', fromlist=['x'])._stale)
    # the apply path: a unit whose entries end further from the order of the original is a regression (the gate), said with the entries
    tn = next(iter(core.TARGETS)); buf = io.StringIO()
    with contextlib.redirect_stdout(buf): pl = cli._place_check(tn, dict(dies=sb, order=dict(funcs=9, moved=0, first=[])), dict(dies=sa, order=dict(funcs=9, moved=1, first=[dict(func='g', by=2)])))
    t_ = buf.getvalue(); assert pl['known'] and pl['held'] == ['m.c'] and pl['dies'] == [0, 3] and pl['abs'] == [0, 2] and pl['order'] == [0, 1] and pl['text'].startswith('m.c 0 -> 2 abstract instance(s) of .debug_info out of place'), pl
    assert 'function order of the linked file' in t_ and ': 0 -> 1 (g +2)' in t_ and '0 -> 3 out of place (abstract instances among themselves: 0 -> 2): m.c: memcpy -12 (abstract instance)' in t_ and '! DEBUG-INFO REGRESSION' in t_, t_
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf): p2 = cli._place_check(tn, dict(dies=sa), dict(dies=sb)); p3 = cli._place_check(tn, dict(dies=sa), dict(dies=same_n)); p4 = cli._place_check(tn, dict(), dict(dies=sa)); p5 = cli._place_check(tn, dict(dies=sb), dict(dies=fn_only))
    assert p2['held'] == [] and p2['closer'] == ['m.c'] and p3['held'] == [] and p3['changed'] == ['m.c'] and p4['known'] is False and 'REGRESSION' not in buf.getvalue() and 'the same number in another order in m.c' in buf.getvalue(), buf.getvalue()
    assert p5['held'] == [] and p5['dies'] == [0, 1] and p5['abs'] == [0, 0] and '0 -> 1 out of place (abstract instances among themselves: 0 -> 0): m.c: probe rebuild only' in buf.getvalue(), buf.getvalue()      # a new function is said and is no regression of the debug information
    for fn in ('p_apply', 'p_apply_patch'):
        src = inspect.getsource(getattr(cli, fn)); assert '_place_check(' in src and "'dies-regressed'" in src and 0 < src.find("'dies-regressed'") < src.find('search.backup('), fn      # (checked before anything is written)
    src = inspect.getsource(cli.p_apply_patch); assert "'manual-rejected:dies'" in src and 'dies_away' in src and ':dies-forced' in src and "res['order'] = link_order(t, lib); res['dies'] = link_dies(t, lib)" in inspect.getsource(search.fullbuild)
    for k in ('dies-regressed', 'place{known, order[before, after]', 'held[] (units whose abstract instances end further', 'abs[before, after]', 'dies_away[]'): assert k in contracts.CONTRACTS['apply-patch'][2], k
    assert 'order' in search.LINK_KEYS and 'dies' in search.LINK_KEYS and LY.VERSION >= 4 and core.CODE_VERSION >= 6 and 'place_state(t, o, cu)' in inspect.getsource(search.evaluate)
    # variants: the verdicts
    v = V.verdict
    assert v(True, False, 0, False, 0, dies_moved=True) == 'dies-only' and v(True, False, 0, False, 0) == 'no-change' and v(True, False, 0, False, 0, scopes_moved=True, dies_moved=True) == 'scopes-only' and V.RANK['dies-only'] == V.RANK['scopes-only']
    assert v(False, False, 0, False, 0) == 'same' and v(False, False, 0, False, 0, place_closer=True) == 'better' and v(False, False, 0, False, 0, place_away=True) == 'worse' and v(False, False, 0, False, 0, num_away=True) == 'worse'      # the watched functions as far as before: the order decides
    assert v(False, False, 0, False, 0, place_closer=True, place_away=True) == 'mixed' and v(False, False, 0, False, 0, place_closer=True, link_away=True) == 'mixed' and v(False, False, 0, False, -3, place_away=True) == 'mixed' and v(False, False, 1, True, -3, place_away=True) == 'mixed'
    assert v(False, False, 0, False, -3, place_closer=True) == 'better' and v(False, False, 0, False, 4, place_closer=True) == 'worse' and v(False, False, -1, False, 0, place_closer=True) == 'worse'
    # ... what a compiled CU carries, summed, and what a line says of it
    mk = lambda og, dd, dig, first=(), ab=None: dict(ordgap=og, dies=None if dd is None else dict(dist=dd, abs=dd if ab is None else ab, state={'m.c': [dd, dig, dd if ab is None else ab]}, first=[list(f) for f in first]))
    B = {'m': mk([5, ['_Z2k1v +1', '_Z2k2v +2']], 0, 'aa')}; R = {'m': mk([0, []], 2, 'bb', [('m.c', 'memcpy', -12, 'abstract'), ('m.c', 'strncat', 3, 'abstract')])}
    pb = V._place(B, ['m']); pr = V._place(R, ['m']); assert pb == dict(ord=5, ord_first=['_Z2k1v +1', '_Z2k2v +2'], dies=0, dies_first=[], dies_abs=0, names=None, names_first=[], attrs=None, attrs_first=[]) and pr['ord'] == 0 and pr['dies'] == 2 and pr['dies_abs'] == 2 and pr['dies_first'] == ['memcpy -12 (abstract instance)', 'strncat +3 (abstract instance)'], (pb, pr)
    assert V._place({'m': mk([0, []], 5, 'cc', [('m.c', '@k1', -5, 'concrete')], ab=0)}, ['m'])['dies_abs'] == 0                                  # (entries that follow the functions: counted in dies, not in what the verdict reads)
    assert V._place({'m': mk(None, None, '')}, ['m']) == dict(ord=None, ord_first=[], dies=None, dies_first=[], dies_abs=None, names=None, names_first=[], attrs=None, attrs_first=[]) and V._dies_dig(B['m']) != V._dies_dig(R['m']) and V._dies_dig({}) is None
    row = dict(pr, dord=-5, ddies=2, dieschg=['m']); short = lambda s_: s_.replace('_Z2', '').replace('v', '')
    assert V._place_tail(row, pb, short) == '   order 5→0   dies 0→2 (memcpy -12 (abstract instance), strncat +3 (abstract instance))', V._place_tail(row, pb, short)
    assert V._place_tail(dict(pr, dord=0, ddies=0, dieschg=['m']), dict(pb, dies=2), short) == '   dies 2, in another order than the baseline (memcpy -12 (abstract instance), strncat +3 (abstract instance))' and V._place_tail(dict(pb, dord=0, ddies=0, dieschg=[]), pb, short) == ''
    res = dict(target=tn, cus=['m'], watched=[], notes=[], counts={'dies-only': 1, 'better': 1, 'same': 1}, jobs=4, kept=None,
               base=dict(cu={'m': [3, 4]}, funcs={}, line=0, rowdist=0, num=0, **pb),
               variants=[dict(name='d1', judge='dies-only', cu={'m': [3, 4]}, dcu=0, funcs={}, other=[], moved=0, drows=0, dline=0, num=0, dnum=0, order=[], rowchg=[], scopechg=[], lostmatch=[], **dict(pr, ord=5, dord=0, ddies=2, dieschg=['m'])),
                         dict(name='o1', judge='better', cu={'m': [3, 4]}, dcu=0, funcs={}, other=[], moved=3, drows=0, dline=0, num=0, dnum=0, order=[dict(func='_Z2k1v', cu='m', by=-1)], rowchg=[], scopechg=[], lostmatch=[], **dict(pb, ord=0, ord_first=[], dord=-5, ddies=0, dieschg=[])),
                         dict(name='s1', judge='same', cu={'m': [3, 4]}, dcu=0, funcs={}, other=[], moved=0, drows=0, dline=0, num=0, dnum=0, order=[], rowchg=[], scopechg=[], lostmatch=[], **dict(pb, dord=0, ddies=0, dieschg=[]))])
    L = V.table(res); assert 'order 5 (k1 +1, k2 +2 ...)' in L[1] and 'dies-only' in L[2] and 'the entries of .debug_info stand in another order' in L[2] and 'dies 0→2 (memcpy -12 (abstract instance)' in L[2], L[1:3]
    assert 'better' in L[3] and 'order 5→0' in L[3] and '(order: k1 -1)' in L[3] and 'same' in L[4] and 'order' not in L[4] and 'dies' not in L[4], L[3:5]
    src = inspect.getsource(V.run); assert "_dies_dig(R[cu])" in src and "r['_vkw'] = dict(dies_moved=" in src and "r['dabs'] < 0" in src and "r['dabs'] > 0" in src and 'verdict(*r[\'_vargs\'], **r[\'_vkw\'])' in src           # (the digest that folds equal variants carries the order of the entries; the verdict the three figures)
    # ... and the link check: the order of the functions / of the entries of the linked file, further from the original = LINK AWAY; a dies-only variant that comes closer is built
    Lb = dict(sections={'.text': [0x1000, 0x40]}, loads=[], size=100, elf=True, sha='b' * 64); vargs = (False, False, 0, False, -5, False, False, False, False, False)
    rows = [dict(name='a', judge='better', _mods={'f': 'a'}, _vargs=vargs, _vkw={}), dict(name='c', judge='dies-only', ddies=-2, dabs=-2, _mods={'f': 'c'}, _vargs=(True, False, 0, False, 0, False, False, False, False, False), _vkw=dict(dies_moved=True, place_closer=True)),
            dict(name='n', judge='dies-only', ddies=1, _mods={'f': 'n'}, _vargs=vargs), dict(name='s', judge='same', _mods={'f': 's'}, _vargs=vargs)]
    keep = (V.search.link_states, LY.read); asked = []; base = {}
    def fake(t, jobs, J=1, tick=None):
        asked.append([m.get('f') for m in jobs])
        return [dict(size=100, identical=False, layout=Lb, num={}, numgap=0, order=dict(funcs=9, moved={None: 1, 'a': 3, 'c': 1}[m.get('f')], first=[dict(func='g', by=2)]), dies={None: sa, 'a': sa, 'c': sb}[m.get('f')]) for m in jobs]
    try:
        V.search.link_states = fake; LY.read = lambda p, digest=True: dict(Lb, sha='o' * 64)
        V.link_check(tn, rows, base, 'auto', 1, [])
    finally: V.search.link_states, LY.read = keep
    a_, c_, n_, s_ = rows
    assert asked == [[None, 'a', 'c']] and 'link' not in n_ and 'link' not in s_ and base['link']['place'] == {'order': [None, 1, ['g +2']], 'dies': [None, 3, ['m.c: memcpy -12 (abstract instance)', 'm.c: key_up +4 (abstract instance)', 'm.c: x rebuild only'], None, 2]}, (asked, base['link'].get('place'))
    assert a_['link']['place']['order'][:2] == [1, 3] and a_['judge'] == 'mixed' and a_['judge_unlinked'] == 'better' and a_['link_away'] == ['the order of the functions of the linked file'] and V._link_tail(a_)[0] == '   LINK AWAY: order 1→3 (g +2 ...)', (a_['judge'], a_.get('link_away'), V._link_tail(a_))
    assert c_['link']['place']['dies'][:2] == [3, 0] and c_['link']['place']['dies'][3:] == [2, 0] and V._place_away(dict(dies=[0, 1, [], 0, 0], order=[2, 2, []])) == [] and V._place_away(dict(dies=[1, 1, [], 0, 1])) == ['dies'] and c_['judge'] == 'dies-only' and 'link_away' not in c_ and V._link_tail(c_)[0] == '' and V._link_tail(c_)[1].startswith('   link = (the figures of the baseline)  dies 3→0   sha256 '), V._link_tail(c_)
    assert V._place_text(base['link']['place'], base=True).startswith('  order 1 (g +2)  dies 3 (m.c: memcpy -12 (abstract instance), ') and V._link_tail(a_)[1].startswith('   sha256 ')
    for k in ('dies-only (code, rows and scope trees of the baseline', 'ord, dord, ord_first[], dies, ddies', 'place{order: [before, after, names]'): assert k in contracts.CONTRACTS['variants'][2], k
    assert 'dies-only' in V.__doc__ and '`order N`' in V.__doc__

def n10_names_of_clones_and_an_object_of_ones_own():
    """`recoder why` / `recoder cmp`: a clone the compiler split off answers to the name the source has for it with its suffix
    (`f.part.14` / `f.part` for `_Z1fjPPcPv.part.14`) - plain `f` stands for the function and its clones alike -, and `why <unit>
    <file.o> [function...]` compares that object with the original of the unit (it used to show the build copy and then say the
    object is no function). The new commands are registered: dies, early."""
    syms = ['_Z4statjPPcPv', '_Z4statjPPcPv.part.14', '_ZN6Parser4peekEv.constprop.3', 'fold.isra.5', 'fold', '_ZL4procPv.part.2.cold.7']
    N = lambda *n: cli._cmp_names('zz', syms, list(n))
    assert N('stat.part.14') == ['_Z4statjPPcPv.part.14'] and N('stat.part') == ['_Z4statjPPcPv.part.14'] and N('stat') == ['_Z4statjPPcPv', '_Z4statjPPcPv.part.14'] and N('_Z4statjPPcPv.part') == ['_Z4statjPPcPv.part']
    assert N('Parser::peek.constprop.3') == ['_ZN6Parser4peekEv.constprop.3'] and N('peek.constprop') == ['_ZN6Parser4peekEv.constprop.3'] and N('peek') == ['_ZN6Parser4peekEv.constprop.3'] and N('fold.isra') == ['fold.isra'] and N('fold') == ['fold']
    assert N('proc.part.2.cold.7') == ['_ZL4procPv.part.2.cold.7'] and N('proc.part.cold') == ['_ZL4procPv.part.2.cold.7'] and N('stat.part.9') == ['stat.part.9'] and N('nope.part') == ['nope.part']      # (another clone number, a name nobody has: left as asked - `no such function`)
    assert cli._src_forms('_Z4statjPPcPv.part.14') == {'stat', 'stat.part.14', 'stat.part', '_Z4statjPPcPv.part.14', '_Z4statjPPcPv.part'} and cli._src_forms('main') == {'main'}
    src = inspect.getsource(cli.p_why); assert '_why_file(a, status.EB' in src and 'given[0]' in src and "funcs[1:]" in src and 'no such function in %s' in inspect.getsource(cli._why_file)
    ps = cli.build_parser(); a = ps.parse_args(['why', 'unit', 'x/y.o', 'f']); assert a.target == 'unit' and a.funcs == ['x/y.o', 'f']
    a = ps.parse_args(['dies', 'unit', 'x.elf', '--cu', 'm', '--cu', 'n', '--around', '1']); assert a.orig == 'unit' and a.rebuilt == 'x.elf' and a.cu == ['m', 'n'] and a.around == 1 and ps.parse_args(['dies', 'unit']).rebuilt is None
    a = ps.parse_args(['early', 'v.dump', '--einline', 'e.dump', '--addr', 'f', '--drop', 'g:h', '--range', '3,9', '--tree']); assert a.dump == 'v.dump' and a.einline == 'e.dump' and a.addr == ['f'] and a.drop == ['g:h'] and a.range == '3,9' and a.tree
    for c in ('dies', 'early'): assert c in cli.NOCFG and c in contracts.CONTRACTS, c
    for bad in (['early', 'v', '--range', 'x'], ['early', 'v', '--drop', 'nocolon']):
        try: cli.p_early(ps.parse_args(bad)); assert False, bad
        except SystemExit as e: assert str(e.code).startswith('early: --'), e.code

_RE_SYM = '%6d: %08x %5d %-7s %-6s DEFAULT %4s %s'
def _readelf_syms(tables):
    """Text as `readelf -sW` prints it: tables = [(table name, [(value, size, type, bind, section index, name)])]."""
    out = []
    for tn, rows in tables:
        out += ['', "Symbol table '%s' contains %d entries:" % (tn, len(rows) + 1), '   Num:    Value  Size Type    Bind   Vis      Ndx Name', _RE_SYM % (0, 0, 0, 'NOTYPE', 'LOCAL', 'UND', '')]
        out += [_RE_SYM % ((i + 1,) + r) for i, r in enumerate(rows)]
    return '\n'.join(out) + '\n'

def o1_function_order_reads_one_symbol_table():
    """num of a target scored by function order (tools.funcorder): `readelf -sW` prints `.dynsym` and `.symtab`, so a global
    function stood twice in the list and was taken for a name with several addresses - the range of the object was then read
    from its local functions alone, and of a local function several units define under one name (a `static` helper of a
    header) the copy of another unit was picked: the count stayed where it was whatever order the object had. One symbol
    table is read now (`.symtab`, else `.dynsym`), and such a function is the copy below the FILE symbol of the object."""
    from ..tools import funcorder as FO
    F = lambda v, name, bind='GLOBAL', ty='FUNC', sec='7', size=16: (v, size, ty, bind, sec, name)
    dyn = [F(0x3000, 'g_one'), F(0x3400, 'g_two'), F(0x3800, 'g_three'), F(0x100, 'other')]
    sym = [F(0, 'a.c', 'LOCAL', 'FILE', 'ABS', 0), F(0x200, 'helper', 'LOCAL'), F(0x240, 'twin', 'LOCAL'),
           F(0, 'b.c', 'LOCAL', 'FILE', 'ABS', 0), F(0x3200, 'only_b', 'LOCAL'), F(0x4000, 'helper', 'LOCAL'), F(0x4040, 'twin', 'LOCAL'),
           F(0x100, 'other'), F(0x3000, 'g_one'), F(0x3400, 'g_two'), F(0x3800, 'g_three')]
    orig = _readelf_syms([('.dynsym', dyn), ('.symtab', sym)])
    def obj(order):
        secs = '\n'.join('  [%2d] .text.%-16s PROGBITS        00000000 000034 000010 00  AX  0   0  4' % (i + 1, n) for i, n in enumerate(order))
        return secs, _readelf_syms([('.symtab', [F(0, 'b.c', 'LOCAL', 'FILE', 'ABS', 0)] + [F(0, n, 'LOCAL' if n in ('helper', 'twin', 'only_b') else 'GLOBAL', sec=str(i + 1)) for i, n in enumerate(order)])])
    cur = {}
    box = [orig]
    def sh(*a): return box[0] if a[2] == 'orig' else cur['o'][0 if a[1] == '-SW' else 1]
    old = FO._sh; FO._sh = sh
    try:
        S = [x for x in FO.symbols('orig') if x[4]]; assert len(S) == len(sym) - 2 and [x for x in S if x[4] == 'helper'] == [(0x200, 'FUNC', 'LOCAL', '7', 'helper', 'a.c'), (0x4000, 'FUNC', 'LOCAL', '7', 'helper', 'b.c')] and [x[5] for x in S if x[4] == 'g_one'] == [None], S
        right = ['g_one', 'only_b', 'g_two', 'g_three', 'helper', 'twin']                    # the order of the original: the copies of b.c stand behind its global functions
        cur['o'] = obj(right); ok, mine, ref = FO.order('orig', 'o'); assert ok and mine == ref == right and FO.diff_count('orig', 'o') == 0, (mine, ref)
        cur['o'] = obj(['helper', 'twin', 'g_one', 'only_b', 'g_two', 'g_three'])            # (what the count took for the order of the original before: the copies of a.c, in front)
        ok, mine, ref = FO.order('orig', 'o'); assert not ok and ref == right and FO.diff_count('orig', 'o') == 4, (mine, ref, FO.diff_count('orig', 'o'))
        cur['o'] = obj(['g_one', 'only_b', 'g_two', 'g_three', 'twin', 'helper']); assert FO.diff_count('orig', 'o') == 2                 # two functions exchanged: counted
        box[0] = _readelf_syms([('.dynsym', dyn)])                                               # a file without `.symtab`: the dynamic symbols
        assert [x[4] for x in FO.symbols('orig') if x[4]] == ['g_one', 'g_two', 'g_three', 'other']; box[0] = orig
    finally: FO._sh = old
    src = inspect.getsource(search.evaluate); assert "core.ORDER_VERSION" in src and core.ORDER_VERSION >= 2 and core.CODE_VERSION >= 8      # (a compile result counted the old way is not taken from the cache)
    from .. import layout; assert layout.VERSION >= 6 and 'layout.VERSION' in inspect.getsource(search.link_key)

def o2_stubs_of_the_linker_are_no_functions():
    """The order of the functions of a linked file (layout.order): the stubs the linker makes itself - ARM / Thumb interworking
    stubs `__f_from_thumb`, veneers - were counted as functions out of place; no source line says where they stand. They are
    counted apart (glue), said with what they are, and no variant or edit is held to them. The apply path says the order of the
    functions every time (cli._order_line) - `0 -> 0, in the order of the original` too -, so no `status -v` is needed for it."""
    from .. import layout as LY, variants as V, status
    for n in ('__fill_from_thumb', '___done_from_thumb', '__f_from_arm', '__f_veneer', '__f_change_to_arm', '__bx_r3', '__move_from_thumb#2'): assert LY.is_glue(n), n
    for n in ('memset', '__libc_csu_fini', 'from_thumb', '__aeabi_from_thumbs', '_Z4mainv', '__veneer'): assert not LY.is_glue(n), n
    A = ['a', 'b', 'c', '__x_from_thumb', '__y_from_thumb', '__z_from_thumb', 'd', 'e']
    old = LY._funcs
    def fake(order): return lambda path: [(n, 0, 0x100 * i, 8) for i, n in enumerate(order[path])]
    try:
        LY._funcs = fake(dict(o=A, r=['a', 'b', 'c', '__z_from_thumb', '__y_from_thumb', '__x_from_thumb', 'd', 'e']))
        od = LY.order('o', 'r'); assert od['funcs'] == 5 and od['moved'] == [] and od['same'] and od['nglue'] == 3 and [m['func'] for m in od['glue']] in (['__z_from_thumb', '__y_from_thumb'], ['__y_from_thumb', '__x_from_thumb'], ['__z_from_thumb', '__x_from_thumb']), od
        LY._funcs = fake(dict(o=A, r=['a', 'c', 'b', '__x_from_thumb', '__y_from_thumb', '__z_from_thumb', 'e', 'd']))
        od = LY.order('o', 'r'); assert od['funcs'] == 5 and len(od['moved']) == 2 and od['glue'] == [] and not od['same'], od            # functions exchanged, the stubs in place
        LY._funcs = fake(dict(o=A, r=['__x_from_thumb', 'a', 'b', 'c', '__y_from_thumb', '__z_from_thumb', 'd', 'e']))
        od = LY.order('o', 'r'); assert od['moved'] == [] and od['glue'] == [dict(func='__x_from_thumb', by=-3)], od                      # a stub in front of functions it stood behind
        LY._funcs = fake(dict(o=A, r=A)); od = LY.order('o', 'r'); assert od['same'] and od['glue'] == [] and od['nglue'] == 3
    finally: LY._funcs = old
    t = LY.glue_text([dict(func='__fill_from_thumb', by=-2), dict(func='__move_from_thumb', by=0)]); assert t.startswith('2 stub(s) of the linker out of place (__fill_from_thumb -2, __move_from_thumb +0)') and 'no edit moves them' in t and LY.glue_text([]) == ''
    lb = dict(order=dict(moved=0, first=[], glue=2, glue_first=[dict(func='__a_from_thumb', by=1)])); lv = dict(order=dict(moved=0, first=[], glue=3, glue_first=[dict(func='__a_from_thumb', by=1)]))
    pl = V._link_place(lb, lv); assert pl['glue'] == [2, 3, ['__a_from_thumb +1']] and pl['order'][:2] == [0, 0] and V._place_away(pl) == [] and 'linker stubs 2→3' in V._place_text(pl), pl      # more stubs out of place: told, held against nothing
    assert V._place_away(dict(order=[0, 1, []], glue=[0, 5, []])) == ['order'] and 'glue' not in V._link_place(None, dict(order=dict(moved=0, first=[])))
    O = lambda moved, first=(), glue=0, gf=(): dict(funcs=40, moved=moved, first=list(first), glue=glue, glue_first=list(gf))
    L = cli._order_line(O(0), O(0)); assert L == 'function order of the linked file: 0 -> 0, in the order of the original (40 functions)', L
    L = cli._order_line(O(2, [dict(func='f', by=1), dict(func='g', by=-1)]), O(0)); assert '2 -> 0' in L and 'stand in the order of the original now' in L, L
    L = cli._order_line(O(0), O(1, [dict(func='f', by=3)])); assert '0 -> 1 (f +3)' in L and 'ORDER AWAY' in L, L
    L = cli._order_line(O(1, [dict(func='f', by=3)]), O(1, [dict(func='f', by=3)]), 'edit'); assert '1 -> 1, the edit does not change it' in L and '(f +3)' in L, L
    L = cli._order_line(O(0, glue=2, gf=[dict(func='__m_from_thumb', by=-2)]), O(0, glue=2, gf=[dict(func='__m_from_thumb', by=-2)])); assert 'in the order of the original' in L and '2 stub(s) of the linker out of place (__m_from_thumb -2 ...)' in L and 'no edit moves them' in L, L
    src = inspect.getsource(cli._place_check); assert '_order_line(ob, ov, what)' in src and "out['glue']" in src and 'glue=len(' in inspect.getsource(search.link_order) and 'glue_text' in inspect.getsource(status.link_lines)
    for k in ('glue, glue_first', 'no source moves them'): assert k in contracts.CONTRACTS['status'][2], k

def o3_numbered_names_lines_and_what_status_says():
    """`recoder status -v`: (1) the numbered local symbols whose NAME is not the original's (tools.numsyms.name_diff: `CSWTCH.25`
    here, `CSWTCH.30` there) - a target scored by function order has no count for them, and the gap count of the others does
    not see a unit whose numbers are all shifted alike; (2) the `line` of the unit as apply-patch counts it, with the functions
    and the rows that differ (status.unit_lines, core.line_funcs). The apply path says the names too (search.link_names)."""
    from ..tools import numsyms as NS
    from .. import status
    R = lambda name, ty='OBJECT', bind='LOCAL', sec='3': (0x10, 4, ty, bind, sec, name)
    FILE = lambda n: (0, 0, 'FILE', 'LOCAL', 'ABS', n)
    a = _readelf_syms([('.dynsym', [R('shared.9', bind='GLOBAL')]), ('.symtab', [FILE('a.c'), R('CSWTCH.25'), R('buf.101'), R('f.part.3', 'FUNC'), R('plain'), FILE('b.c'), R('tab.7'), R('tab.9'), R('gone.4'), R('g.12', bind='GLOBAL')])])
    b = _readelf_syms([('.symtab', [FILE('a.c'), R('buf.101'), R('CSWTCH.30'), R('f.part.3', 'FUNC'), FILE('b.c'), R('tab.9'), R('tab.8'), R('$d.5', 'NOTYPE')])])
    class _P:
        def __init__(self, t): self.stdout = t
    old = NS.subprocess.run; NS.subprocess.run = lambda cmd, **kw: _P({'o': a, 'r': b, 'n': _readelf_syms([('.symtab', [R('x.1')])])}[cmd[-1]])
    try:
        assert NS.numbered('o') == [('a.c', [('CSWTCH', 25, 'OBJECT'), ('buf', 101, 'OBJECT'), ('f.part', 3, 'FUNC')]), ('b.c', [('tab', 7, 'OBJECT'), ('tab', 9, 'OBJECT'), ('gone', 4, 'OBJECT')])], NS.numbered('o')
        d = NS.name_diff('o', 'r'); assert d == dict(n=6, differ=3, cus={'a.c': [['CSWTCH.25', 'CSWTCH.30']], 'b.c': [['tab.7', 'tab.8'], ['gone.4', None]]}), d      # (a name both have is no difference wherever it stands: buf.101, tab.9)
        assert NS.name_diff('o', 'o')['differ'] == 0 and NS.name_text(NS.name_diff('o', 'o')) == '' and NS.name_diff('o', 'n') is None                               # (no FILE symbols: nothing to pair by)
        t = NS.name_text(d, 2); assert t == '3 numbered symbol name(s) differ (a.c: CSWTCH.25 -> CSWTCH.30, b.c: tab.7 -> tab.8 ...)', t
        assert NS.name_text(d).endswith('b.c: gone.4 only in the original)')
    finally: NS.subprocess.run = old
    ln = {'main': {'_Z4drawiPc': [3, 2], 'init': [1, 1], 'late': [0, 4]}, 'util': {}, 'bad': None}
    t = status.line_text(ln); assert t == 'line 3 over 3 CU(s), 4 row(s) differ (main: draw 3, main: init 1, main: late 0 (the rows of the original at other places: 4)); not read: bad', t
    assert status.line_text({'a': {}, 'b': {}}) == 'line 0 over 2 CU(s)' and status.line_text(None) == ''
    lk = dict(sha='a' * 64, orig_sha='b' * 64, identical=False, size=10, rows=[], sections=[], m={}, o={}, order=dict(funcs=9, moved=0, first=[], only_orig=0, only_rebuilt=0, glue=1, glue_first=[dict(func='__f_from_thumb', by=-1)]),
              names=dict(n=6, differ=1, cus={'a.c': [['CSWTCH.25', 'CSWTCH.30']]}), dies=None, unwind=None)
    L = status.link_lines([('k', 'unit', False, dict(link=lk, num={'main': 0}, line={'main': {'init': [2, 2]}}), None, '')]); T = '\n'.join(L)
    assert 'order: 9 functions both have, in the order of the original; 1 stub(s) of the linker out of place (__f_from_thumb -1)' in T and 'num 0 over 1 CU(s)   line 1 over 1 CU(s), 2 row(s) differ (main: init 2)' in T, T
    assert 'names: 1 numbered symbol name(s) differ (a.c: CSWTCH.25 -> CSWTCH.30)' in T and '`num` counts gaps' in T, T
    L = status.link_lines([('k', 'unit', False, dict(link=dict(lk, names=dict(n=6, differ=0, cus={}), order=dict(lk['order'], glue=0)), num=None, line=None), None, '')]); assert 'names:' not in '\n'.join(L) and 'line ' not in '\n'.join(L) and 'stub' not in '\n'.join(L)
    for f, k in ((status.grade, 'line=unit_lines('), (status.unit_lines, 'core.line_funcs('), (status.link_info, 'numsyms.name_diff('), (search.fullbuild, "res['names'] = link_names("), (cli._place_check, "out['names']"), (cli.p_status, 'line=c.get')):
        assert k in inspect.getsource(f), (f.__name__, k)
    assert 'names' in search.LINK_KEYS and 'line{CU: {function: [rows that differ as a multiset' in contracts.CONTRACTS['status'][2] and 'names{n, differ, cus' in contracts.CONTRACTS['status'][2]
    assert inspect.signature(core.line_funcs).parameters.keys() >= {'t', 'o', 'r'}

def o4_variants_keep_num_apart_and_name_the_scopes():
    """`recoder variants`: (1) two variants with the same code and the same rows were one line (`= <variant>`) although their num,
    the order of their functions or the names of their numbered symbols differed - the key of that grouping holds them now
    (search.place_state numsig: the numbered local symbols of the object by name); (2) the figure `scopes N` said how many
    entries of the scope tree differ, not which - a call line, the order of the sites, a block: the first lines of detail
    stand below the line without --rows too (the call line of the original and of the rebuild)."""
    from .. import variants as V
    src = inspect.getsource(V.run) if hasattr(V, 'run') else inspect.getsource(V)
    assert "'|num%s|ord%s|' % (r['num'], r.get('ord'))" in inspect.getsource(V) and "R[cu].get('numsig')" in inspect.getsource(V) and "out['numsig']" in inspect.getsource(search.place_state)
    det = ['call line   sprintf  original main.c:229 | rebuilt main.c:531', 'call moved  f @main.c:289  original: call site 11 of 18 | rebuilt: 17 of 18', 'block      original 3 | rebuilt 4', 'extent x']
    cell = lambda st, sc=None, d=None: dict(dict(state=st, osize=8, rsize=8, dist=0, d=0, bt=0, pool=0, rows=0, lines=0), **(dict(scopes=sum(sc[:4]), scope_kinds=dict(calls=sc[0], blocks=sc[1], extents=sc[2], decls=sc[3], kinds=sc[4]), scope_detail=d) if sc else dict(scopes=0)))
    base = dict(cu={'c': [4, 4]}, funcs={'f': cell('MATCH', [2, 1, 1, 0, ['line', 'order']], det)}, num=0)
    row = lambda name, c, **kw: dict(dict(name=name, judge='scopes-only', cu={'c': [4, 4]}, dcu=0, funcs={'f': c}, drows=0, dline=0, rowchg=[], scopechg=['f'], dscopes=-1, moved=0, lostmatch=[], num=0, dnum=0, order=[], other=[]), **kw)
    v1 = row('v1', cell('MATCH', [1, 1, 1, 0, ['order']], det[1:])); v2 = row('v2', cell('MATCH', [2, 1, 1, 0, ['line', 'order']], det), judge='rows-only', dscopes=0, scopechg=[])
    v3 = row('v3', cell('MATCH'), dscopes=-4); v4 = row('v4', cell('MATCH', [1, 1, 1, 0, ['order']], det[1:]), same_as='v1')
    res = dict(target='demo', cus=['c'], watched=['f'], base=base, variants=[v1, v2, v3, v4], counts={'scopes-only': 3, 'rows-only': 1}, jobs=5, kept=None)
    T = V.table(res); i0 = next(i for i, l in enumerate(T) if l.lstrip().startswith('(base)'))
    assert 'scopes 4' in T[i0] and 'calls 2 (line, order) blocks 1 extents 1' in T[i0 + 1] and T[i0 + 2].strip() == det[0] and T[i0 + 3].strip() == det[1] and T[i0 + 4].strip() == '... (2 more: --rows)', T[i0:i0 + 6]      # the baseline: which entries, by the first lines
    i1 = next(i for i, l in enumerate(T) if l.lstrip().startswith('v1 ')); assert 'scopes -1' in T[i1] and T[i1 + 2].strip() == det[1] and 'call line' not in T[i1 + 2], T[i1:i1 + 4]      # a variant with another tree: its lines
    i2 = next(i for i, l in enumerate(T) if l.lstrip().startswith('v2 ')); assert T[i2 + 1].lstrip().startswith('v3 '), T[i2:i2 + 2]                               # the tree of the baseline: not said again
    i4 = next(i for i, l in enumerate(T) if l.lstrip().startswith('v4 ')); assert '= v1' in T[i4] and (i4 + 1 == len(T) or 'call' not in T[i4 + 1]), T[i4:]
    Tr = V.table(res, rows=True); assert sum(1 for l in Tr if l.strip() in det) >= 4 + 3 and not any('more: --rows' in l for l in Tr)                                 # --rows: every line, as before
    # the numbered symbols whose name is not the original's: summed over the CUs, said against the baseline, and a variant that is an earlier one but for them is no `=`
    P = V._place({'c': dict(numnames=[2, ['buf.12 -> buf.13', 'CSWTCH.4 -> CSWTCH.5']], ordgap=[0, []]), 'd': dict(numnames=[1, ['tab.7 -> -']], ordgap=[0, []])}, ['c', 'd'])
    assert P['names'] == 3 and P['names_first'] == ['buf.12 -> buf.13', 'CSWTCH.4 -> CSWTCH.5', 'tab.7 -> -'] and V._place({'c': dict(ordgap=[0, []])}, ['c'])['names'] is None, P
    base2 = dict(base, names=0, names_first=[]); n1 = row('n1', cell('MATCH'), judge='no-change', dscopes=0, scopechg=[], names=1, dnames=1, names_first=['buf.12 -> buf.13'], dieschg=[])
    n2 = row('n2', cell('MATCH'), judge='no-change', dscopes=0, scopechg=[], names=0, dnames=0, names_first=[], dieschg=[]); n3 = row('n3', cell('MATCH'), judge='rows-only', dscopes=0, scopechg=[], names=1, dnames=1, names_first=['buf.12 -> buf.13'], near='n9', drows=-1)
    T = V.table(dict(res, base=base2, variants=[n1, n2, n3])); g = lambda n: next(l for l in T if l.lstrip().startswith(n + ' '))
    assert 'names 0→1 (buf.12 -> buf.13)' in g('n1') and 'names' not in g('n2') and 'names 0→1' in g('n3') and '[the code and the rows of n9 - another num, order of the functions or numbered symbol names: not the same variant]' in g('n3'), (g('n1'), g('n3'))
    T = V.table(dict(res, base=dict(base, names=2, names_first=['a.1 -> a.2', 'b.3 -> -']), variants=[])); assert 'names 2 (a.1 -> a.2, b.3 -> -)' in next(l for l in T if l.lstrip().startswith('(base)'))
    assert "r['near'] = near[dig0]" in inspect.getsource(V) and "out['numnames']" in inspect.getsource(search.place_state)
    from ..tools import numsyms as NS
    FILE = lambda n: (0, 0, 'FILE', 'LOCAL', 'ABS', n); R = lambda name: (0x10, 4, 'OBJECT', 'LOCAL', '3', name)
    tx = dict(o=_readelf_syms([('.symtab', [FILE('a.c'), R('buf.12'), R('tab.3'), FILE('b.c'), R('other.9')])]), x=_readelf_syms([('.symtab', [FILE('a.c'), R('buf.13'), R('tab.3')])]), z=_readelf_syms([('.symtab', [FILE('z.c'), R('q.1')])]))
    class _P:
        def __init__(self, t): self.stdout = t
    old = NS.subprocess.run; NS.subprocess.run = lambda cmd, **kw: _P(tx[cmd[-1]])
    try: assert NS.name_diff_obj('o', 'x') == [['buf.12', 'buf.13']] and NS.name_diff_obj('o', 'o') == [] and NS.name_diff_obj('o', 'z') is None, NS.name_diff_obj('o', 'x')      # the unit of the object alone: b.c of the original is not its business
    finally: NS.subprocess.run = old

def o5_exec_says_when_the_time_limit_ended_a_run():
    """`recoder exec` / `--exec` of apply-patch and variants: a run of 500 worlds that ended at 412 said `412 worlds` and nothing
    else. The one bound that ends a run before its worlds is the time limit per function (60 s unless [exec] time / --time says
    otherwise): the head line says `worlds 412 of 500 (time limit 60 s)`, the line of apply-patch / variants names the function
    and the limit, and `--exec-time S` sets it there. And: an absolute symbol (SHN_ABS - a flag of the C library with the value
    1) is a number, no place of the file - taken as one it gave address 0 a name in the linked file, so a call through a
    pointer that held 1 was a call of that symbol there and a fault in an object: `another stop` in the one, none in the other."""
    from .. import execcmp as X, variants as V, emu
    r = dict(name='f', func='f', rebuilt='f', worlds=412, asked=500, limit=dict(kind='time', sec=60, worlds=412, asked=500), same=400, differ=0, uninit=0, cut=12, arity=0, cov=dict(orig=[50, 100], rebuilt=[50, 100]), examples=[], notes=[], sec=60.4)
    L = X.fmt_result(r); assert 'worlds 412 of 500 (time limit 60 s): same 400' in L[0], L[0]
    L = X.fmt_result(dict(r, limit=None, worlds=500, same=488)); assert 'worlds 500: same 488' in L[0] and 'limit' not in L[0], L[0]
    f = dict(name='f', sym='f', verdict='no difference', worlds=412, asked=500, limit=r['limit'], same=400, differ=0, cut=12, weak=False)
    t = V._fmt_exec(dict(funcs=[f])); assert t == 'exec: no difference in 1 function(s), 412 worlds [f 412 of 500 worlds: the time limit of 60 s per function ended the run before its worlds - --exec-time S, 0 = no limit]', t
    assert V._fmt_exec(dict(funcs=[dict(f, limit=None, worlds=500)])) == 'exec: no difference in 1 function(s), 500 worlds'
    src = inspect.getsource(X.compare_function); assert "res['asked'] = N" in src and "res['limit'] = dict(kind='time'" in src
    ps = cli.build_parser(); a = ps.parse_args(['apply-patch', 't', 'p', '--exec', '500', '--exec-time', '0']); assert a.exec_ == 500 and a.exec_time == 0
    a = ps.parse_args(['variants', 't', 's.py', '--exec', '--exec-time', '300']); assert a.exec_time == 300 and '--exec-time' in cli.VARIANT_FLAGS and "'--time', str(tlimit)" in inspect.getsource(cli._exec_linked)
    if emu.HAVE:
        I = object.__new__(emu.Image); I.maps = []; I.funcs = {}; I._nk = {}; I.names = {}; I.objs = []
        I._sym('flag_used', 1, 0, 'STT_NOTYPE', 'STB_GLOBAL', True, True); assert I.names == {}, I.names                      # an absolute symbol names no address
        I._sym('entry', 0x8001, 0, 'STT_NOTYPE', 'STB_GLOBAL', True, False); I._sym('f', 0x9001, 8, 'STT_FUNC', 'STB_GLOBAL'); assert I.names == {0x8000: 'entry', 0x9000: 'f'} and I.funcs['f'] == (0x9000, 8, 1), I.names
        assert "s['st_shndx'] == 'SHN_ABS'" in inspect.getsource(emu.Image._load_linked) and 'if pc >= 0x1000 else None' in inspect.getsource(emu.Cpu.leave)

XD_H = """#ifndef UTIL_H
#define UTIL_H
/* the message macro */
#define SAY(h, k, ...)   { int _i; for (_i = 0; _i < COUNT; _i++) if (list[_i].code == (k)) break; \\
                           emit(h, list[_i].msg, ##__VA_ARGS__); }
#define COUNT 8
typedef void (*notify_t)(struct event *ev, void *arg);   /* the callback */
typedef struct {
    int fd;
    notify_t cb;
    void *arg;
} dev_t;
@40
int emit(int h, const char *msg, ...);
unsigned int kind_of(void);
static inline int twice(int v) { typedef int local_t; return v + v; }
#endif
"""
XD_C = """#include "util.h"
int set(int h, int n)
{
    if (n > COUNT) { SAY(h, 3, n); return -1; }
    return twice(n);
}
int fire(dev_t *d, struct event *ev)
{
    if (d->cb) d->cb(ev, d->arg);
    return kind_of();
}
"""
def o6_crossport_definitions_a_function_depends_on():
    """crossport carries hunks of the text of a function - a macro of a header the function uses, or the typedef of a callback
    it calls, is no part of that text. A candidate that needs the macro of the source variant was judged `code` without it
    (a line-table solution was never found), and a function whose text is the same in both variants got no candidate at all
    (same-text) although the type of a callback it calls returned another type there. The definitions a function depends on
    that the two variants write differently are found now (file_defs, dep_names, dep_diffs: macros with their continuation
    lines, typedefs - also by way of the struct member the function reads -, prototypes), told with the pair, and the macros
    and typedefs among them are tried as candidates of their own (with_deps: on the line of the definition, no line of the
    header moves) - with the fullest change of the function, and alone; the stage `dependencies`, --no-deps switches it off."""
    X = crossport
    H2 = XD_H.replace('if (list[_i].code == (k)) break; \\\n                           emit(h, list[_i].msg, ##__VA_ARGS__); }', 'if (list[_i].code == (k)) { emit(h, list[_i].msg, ##__VA_ARGS__); break; } }')
    H2 = H2.replace('typedef void (*notify_t)', 'typedef int (*notify_t)').replace('unsigned int kind_of(void);', 'int kind_of(void);')
    assert H2.count('\n') == XD_H.count('\n') - 1
    FT = {'util.h.src': XD_H, 'm.c.src': XD_C}; FS = {'util.h.src': H2, 'm.c.src': XD_C}
    D, M = X.file_defs(FT); k = lambda n: [(d['kind'], d['line'], d['last']) for d in D[n]]
    assert k('SAY') == [('macro', 3, 4)] and k('COUNT') == [('macro', 5, 5)] and k('notify_t') == [('typedef', 6, 6)] and k('dev_t') == [('typedef', 7, 11)] and k('emit') == [('proto', 13, 13)] and k('kind_of') == [('proto', 14, 14)], {n: k(n) for n in D}
    assert 'local_t' not in D and 'UTIL_H' in D and k('twice') == [('head', 15, 15)] and D['twice'][0]['col'] == 31 and D['twice'][0]['norm'] == 'static inline int twice(int v)' and D['twice'][0]['calls'] == [] and M['cb'] == {'notify_t cb;'} and 'fd' in M and D['SAY'][0]['norm'].startswith('#define SAY(h,k,...){int _i;for(') and '\\' not in D['SAY'][0]['norm'] and 'message macro' not in D['SAY'][0]['norm'], (M, D['SAY'])
    assert X._typedef_name('typedef struct a { int x; } *pa, a_t;') is None and X._typedef_name('typedef unsigned long word_t;') == 'word_t' and X._typedef_name('typedef char name_t[32];') == 'name_t' and X._typedef_name('typedef int (*cb_t)(int, char *);') == 'cb_t'
    fn = lambda F, name: (lambda L, r: L[r[0]:r[1] + 1])(F['m.c.src'].split('\n'), core.find_func(F['m.c.src'].split('\n'), name))
    used = X.dep_names([fn(FT, 'fire')], D, M); assert {'notify_t', 'kind_of', 'dev_t', 'cb'} <= used and 'SAY' not in used, sorted(used)          # (d->cb leads to the declaration `notify_t cb;`, and that to the typedef)
    ds = X.dep_diffs([fn(FT, 'set')], [fn(FS, 'set')], (D, M), X.file_defs(FS))
    assert [(d['kind'], d['name'], d['here'], d['there'], d['carry']) for d in ds] == [('macro', 'SAY', 'util.h.src:4', 'util.h.src:4', True)] and ds[0]['text_there'].endswith('break; } }') and '\\' not in ds[0]['text_there'], ds
    df = X.dep_diffs([fn(FT, 'fire')], [fn(FS, 'fire')], (D, M), X.file_defs(FS))
    assert [(d['kind'], d['name'], d['carry']) for d in df] == [('typedef', 'notify_t', True), ('proto', 'kind_of', True)], df                     # a prototype on one line that differs is carried too (another return type, a parameter of another type)
    assert X.dep_diffs([fn(FT, 'set')], [fn(FT, 'set')], (D, M), (D, M)) == []
    G, done = X.with_deps(FT, ds + df); L0 = XD_H.split('\n'); L1 = G['util.h.src'].split('\n')
    assert done == ['SAY', 'notify_t', 'kind_of'] and len(L1) == len(L0) and L1[3] == ds[0]['text_there'] and L1[4] == '' and L1[6] == 'typedef int (*notify_t)(struct event *ev, void *arg);' and L1[14] == 'int kind_of(void);' and [i for i in range(len(L0)) if L0[i] != L1[i]] == [3, 4, 6, 14] and G['m.c.src'] == XD_C, L1[:8]
    assert X.with_deps(FT, [dict(d, carry=False) for d in df]) == (None, 'nothing to carry') and X.dep_diffs([fn(G, 'set')], [fn(FS, 'set')], X.file_defs(G), X.file_defs(FS)) == []      # carried: the two agree
    FP = dict(FT, **{'util.h.src': XD_H.replace('#define COUNT 8', '@7\n#define COUNT 8').replace('if (list[_i].code == (k)) break; \\\n', 'if (list[_i].code == (k)) break; \\\n@5\n')})
    dp = X.dep_diffs([fn(FP, 'set')], [fn(FS, 'set')], X.file_defs(FP), X.file_defs(FS)); assert dp and X.with_deps(FP, dp) == (None, 'a pin inside the definition of SAY'), dp
    FB = dict(FS, **{'util.h.src': H2.replace('    void *arg;\n} dev_t;', '    void *arg; int more;\n} dev_t;')})                                    # a struct with another member: told, not carried
    db = [d for d in X.dep_diffs([fn(FT, 'fire')], [fn(FB, 'fire')], (D, M), X.file_defs(FB)) if d['name'] == 'dev_t']; assert db and db[0]['kind'] == 'typedef' and db[0]['carry'] is False, db
    two = {'util.h.src': XD_H, 'util.h.other.src': XD_H.replace('#define COUNT 8', '#define COUNT 9'), 'm.c.src': XD_C}                             # a copy of the header for another variant: each file with its namesake
    assert X.dep_diffs([fn(two, 'set')], [fn(FT, 'set')], X.file_defs(two), (D, M)) == []
    t = X.deps_text(ds + df, 'other'); assert t.startswith('definitions the function depends on differ from those of other - no hunk of the function carries them: macro SAY (here util.h.src:4, there util.h.src:4); typedef notify_t (') and 'proto kind_of' in t, t
    src = inspect.getsource(X.run)
    for k_ in ("rec.get('reason') != 'same-text'", 'dep_submit(T, fnT, S, ds, e)', "lab='dep(%s)'", "'+dep(%s)'", 'deps_text(x[', "deps=dict(on=bool(deps)", 'DEPONLY.append('): assert k_ in src, k_
    assert inspect.signature(X.run).parameters['deps'].default is True and cli.build_parser().parse_args(['crossport', '--no-deps']).no_deps and 'never applied by --apply' in inspect.getsource(cli.build_parser)
    assert "if x.get('deps'): print('  skipped (replaces the definition" in inspect.getsource(cli.p_crossport) and 'deps (the stage `dependencies`' in X.run.__doc__

def q1_same_distance_other_bytes_rows_at_other_offsets_and_the_digest():
    """`recoder variants`: a variant whose functions are as far from the original as in the baseline was `same`, and nothing said
    that the code of a function had changed - the grade and the size of the baseline, 101 other bytes. Such functions are
    named (`bytes-changed:`, with --keep the bytes counted in the kept objects). A function with the rows of the original,
    each as often, at other offsets read `rows 0` and nothing else: --rows names the rows with their offsets, original |
    rebuild (core.row_places)."""
    from .. import variants as V
    A = ['0:10', '4:11', '8:12', '12:13', '16:x.h:7/d1', '20:14!']; B = ['0:10', '4:12', '8:11', '12:13', '16:x.h:7/d1', '20:14!']
    assert core.row_bag(A) == core.row_bag(B) and core.bag_dist(core.row_bag(A), core.row_bag(B)) == 0 and core.line_dist(A, B) == 2      # the multiset measure says 0, the tables differ at two places
    p = core.row_places(A, B); assert p['n'] == 2 and len(p['pairs']) == 2 and sorted(x for pr in p['pairs'] for x in pr if x) == ['4:11', '4:12', '8:11', '8:12'], p
    assert core.row_places(A, A) == dict(n=0, pairs=[]) and core.row_places(['0:1'], ['0:1', '4:2'])['pairs'] == [['', '4:2']] and core.row_places(A, ['%d:1' % i for i in range(200)])['pairs'].__len__() == core.PLACES_MAX
    assert core.place_text(dict(n=2, pairs=[['4:11', '4:12'], ['8:x.h:7/d1', '']])) == '+0x4 11 | +0x4 12; +0x8 x.h:7/d1 | -' and core.place_text(dict(n=40, pairs=[['4:11', '4:12']] * 3), 2).endswith(' ... (+38)')
    cell = dict(rows=0, nrows=6, rows_missing=[], rows_surplus=[], rows_places=p); L = V._row_lines(lambda s: s, 'f', cell, True)
    assert L[0] == '      f rows 0: the rows of the original, each as often (6)' and L[1].startswith('        2 row(s) at another place than in the original - offset and row, original | rebuild: ') and '+0x4 11' in L[1] and '+0x8 11' in L[1], L
    assert len(V._row_lines(lambda s: s, 'f', dict(cell, rows_places=None), True)) == 1
    src = inspect.getsource(core._linestate); assert "sig[f]['places'] = row_places(A, B)" in src and 'f in okset' in src and "'places': v['places']" in inspect.getsource(search.row_state) and "c['rows_places'] = bg['places']" in inspect.getsource(V._cell)
    # the functions with the grade and the size of the baseline and other bytes
    tn = next(iter(core.TARGETS))
    bc = [dict(func='_Z4readv.part.10', symbol='_Z4readv.part.10', cu='m', grade='DIFF', watched=False, bytes=101), dict(func='w', symbol='w', cu='m', grade='MATCH', watched=True, bytes=0), dict(func='x', symbol='x', cu='m', grade='DIFF', watched=False)]
    res = dict(target=tn, cus=['m'], watched=[], notes=[], counts={'same': 1}, jobs=2, kept=None, base=dict(cu={'m': [3, 4]}, funcs={}, line=0, rowdist=0, num=0),
               variants=[dict(name='lpu', judge='same', cu={'m': [3, 4]}, dcu=0, funcs={}, other=[], moved=2, bytes_changed=bc, drows=0, dline=0, num=0, dnum=0, order=[], rowchg=[], scopechg=[], lostmatch=[])])
    L = V.table(res); assert 'same' in L[2] and 'bytes-changed: w (relocations), ' in L[2] and '.part.10 101 B' in L[2] and ', x - the grade and the size of the baseline, other code bytes' in L[2] and 'more with other bytes' not in L[2], L[2]
    src = inspect.getsource(V.run); assert "c['bytes_changed'] = True" in src and "r['bytes_changed'] = bchg" in src and '_bytes_count(keep' in src and "(c.get('d'), c.get('bt'), c.get('pool')) == (bc.get('d'), bc.get('bt'), bc.get('pool'))" in src
    d_ = _tmp('bytes_')                                              # --keep: the bytes that differ, counted in the two kept objects
    try:
        fx = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fixtures', 'dies'); os.makedirs(d_ + '/_base'); os.makedirs(d_ + '/v1')
        if os.path.isfile(fx + '/dies_orig.o'):
            raw = open(fx + '/dies_orig.o', 'rb').read(); from .. import fcmp as FC
            O = FC.load(fx + '/dies_orig.o'); n, si = next((n, si) for n, si in O.func_syms() if n == 'leaf'); _, sh, v, sz, ty, bd = O.syms[si]; off = O.secs[sh]['sh_offset'] + (v & ~1)
            mod = bytearray(raw); mod[off] ^= 0xff; mod[off + 2] ^= 0x01
            open(d_ + '/_base/m.o', 'wb').write(raw); open(d_ + '/v1/m.o', 'wb').write(bytes(mod))
            bq = [dict(func='leaf', symbol='leaf', cu='m', grade='DIFF', watched=True), dict(func='first', symbol='first', cu='m', grade='MATCH', watched=False), dict(func='nope', symbol='nope', cu='m', grade='DIFF', watched=False)]
            V._bytes_count(d_, 'v1', bq); assert bq[0]['bytes'] == 2 and bq[1]['bytes'] == 0 and 'bytes' not in bq[2], bq
            V._bytes_count(d_, 'gone', bq)                           # (objects that are not there: nothing is counted, nothing raised)
    finally: shutil.rmtree(d_, ignore_errors=True)
    for k in ('bytes_changed[{func, symbol, cu, grade, watched, bytes', 'rows_places{n, pairs'): assert k in contracts.CONTRACTS['variants'][2], k
    assert 'bytes-changed:' in V.__doc__ and 'Rows at other offsets' in V.__doc__ and 'sha256 ... (the file of the baseline, byte for byte' in V.__doc__

def q2_directive_pins():
    """A pin '@N' is a line of the generated file and cannot go back: a block that stands later in the file than the lines it
    is to be counted as needed `#line` directives written by hand, the returning one with a number worked out from the pin in
    front and the lines between. The directive pins `@#N` / `@#` of an edited text are turned into those directives
    (tools.linepad.directives; core.pin_directives for the files of an edit - `recoder variants`, `recoder apply-patch`)."""
    src = 'int f(int a)\n{\n@10\n\tif (a) {\n\t\tlate();\n\t}\n@#5\n\tearly1();\n\tearly2();\n@#\n\ttail();\n@20\n\treturn 0;\n}'
    for m in linepad.METHODS:
        t = linepad.directives(m, src, 'x.c.src'); g = linepad.METHODS[m](t).split('\n')
        assert [(i + 1, l) for i, l in enumerate(g) if l.startswith('#line')] == [(13, '#line 5'), (16, '#line 17')] and g[13] == '\tearly1();' and g[16] == '\ttail();' and g[19] == '\treturn 0;' and len(g) == 22, (m, g)      # the directive that returns names its own line + 1
    t2 = linepad.directives('fit', src.replace('@#\n\ttail();\n', ''))                                   # no `@#`: the next pin returns by itself - the line in front of it becomes the directive
    assert t2.split('\n')[9:12] == ['@19', '#line 20', '\treturn 0;'] and linepad.fit(t2).split('\n')[18:20] == ['#line 20', '\treturn 0;']
    assert linepad.directives('pad', 'a\n@4\nb\n') == 'a\n@4\nb\n' and linepad.has_directive_pins('a\n@#3\n') and linepad.has_directive_pins('@#\n') and not linepad.has_directive_pins('a @#3\n@4\n')
    lm = core.LineMap('x.c', 'x.c.src', linepad.directives('pad', src).split('\n'), linepad.linemap('pad', linepad.directives('pad', src)))
    assert lm.cc[7] == ('x.c', 5) and lm.cc[8] == ('x.c', 6) and lm.cc[10] == ('x.c', 17) and lm.gen[10] == 17 and lm.cc[12] == ('x.c', 20)      # the block is counted as lines 5 and 6, the text behind `@#` as the lines it stands on
    for bad, why in (('@#x\n', 'is no directive pin'), ('a\n@#\n', 'without a `@#N` in front of it'), ('a\n@#3\nb\n@1\nc', 'has no line in front of it')):
        try: linepad.directives('pad', bad, 'x.c.src'); assert False, bad
        except linepad.LinepadError as e: assert why in str(e) and str(e).startswith('x.c.src:'), e
    try: linepad.pad(linepad.directives('pad', 'a\nb\nc\n@#1\nd\n@3\ne\n')); assert False                # the directive takes a line the stretch has not: the generator says so
    except linepad.LinepadError as e: assert 'already passed' in str(e), e
    tn = next(iter(core.TARGETS)); F = {'a.c.src': src, 'b.c.src': 'x\n@3\ny\n', 'n.h': '@#5\n'}
    G, err = core.pin_directives(tn, F); assert err is None and G['a.c.src'].count('#line') == 2 and '@#' not in G['a.c.src'] and G['b.c.src'] == F['b.c.src'] and G['n.h'] == '@#5\n' and core.pin_directives(tn, {'b.c.src': 'x\n'})[0] == {'b.c.src': 'x\n'}
    G, err = core.pin_directives(tn, {'a.c.src': 'a\n@#\n'}); assert G is None and err.startswith('directive pins of a.c.src: ') and 'without a `@#N`' in err, err
    assert core.pin_hint('gen: @553 unreachable (already 556 lines)') == core.PIN_HINT and core.pin_hint('gen: line 4 already passed (at 9)') == core.PIN_HINT and core.pin_hint('cc: error') == '' and '`@#N`' in core.PIN_HINT
    from .. import variants as V
    src_ = inspect.getsource(V.run); assert src_.count('core.pin_directives(t, ') == 2 and "core.pin_hint('; '.join(errs))" in src_ and 'core.pin_directives(t, mods)' in inspect.getsource(cli.p_apply_patch)
    assert 'Directive pins' in V.__doc__ and '`@#N`' in linepad.__doc__

def q3_json_is_one_document_and_targets_by_any_of_their_names():
    """`--json`: the document is all a command prints. What it writes to standard error - progress lines, notes - is the list
    `stderr` of the document, and nothing follows it, so a caller that reads the two streams as one still parses one JSON
    document (it failed with "Extra data"). And one way to name a target for every command: the name of the configuration,
    the label of its build unit, the file name of its original (`variants prog.exe` said `no target` where `why prog.exe`
    worked)."""
    import io, contextlib
    err = []; e0 = sys.stderr
    with report.capture(err) as buf:
        print('out 1'); print('progress 1', file=sys.stderr); sys.stderr.write('note\n\npartial'); print('out 2')
    assert buf.getvalue() == 'out 1\nout 2\n' and err == ['progress 1', 'note', 'partial'] and sys.stderr is e0
    with report.capture() as buf: print('x', file=sys.stderr if False else sys.stdout)
    assert buf.getvalue() == 'x\n'
    rep = report.Report('why', ['why', 'u', '--json']); assert 'stderr' not in rep.doc(); rep.stderr.append('l'); assert rep.doc()['stderr'] == ['l']
    keep = (cli.p_contracts, sys.stderr, sys.stdout); out = io.StringIO(); real_err = io.StringIO()
    def fake(a): print('table'); print('  [x] 1/2 build(s)', file=sys.stderr); return dict(commands=1)
    try:
        cli.p_contracts = fake; sys.stderr = real_err; sys.stdout = out
        try: cli.main(['contracts', '--json'])
        except SystemExit as e: code = e.code
        after = sys.stderr
    finally: cli.p_contracts, sys.stderr, sys.stdout = keep
    doc = json.loads(out.getvalue()); assert out.getvalue().count('\n') == 1 and code == 0 and doc['result']['text'] == ['table'] and doc['stderr'] == ['  [x] 1/2 build(s)'] and real_err.getvalue() == '', (out.getvalue()[:200], real_err.getvalue())
    assert isinstance(after, report._Null) and after.write('late') == 4 and after.flush() is None                 # what an exit handler says once the document is out is dropped
    # ... and what a process below the command writes to the descriptors it inherits: a child that prints to both streams
    d_ = _tmp('json_'); so_ = d_ + '/out'; se_ = d_ + '/err'
    try:
        prog = ('import sys, subprocess\nfrom recoder import cli\n'
                'def fake(a):\n    print("table")\n    subprocess.run([sys.executable, "-c", "import sys; print(\'child out\'); print(\'child err\', file=sys.stderr)"])\n    return dict(commands=1)\n'
                'cli.p_contracts = fake\ncli.main(["contracts", "--json"])\n')
        env = dict(os.environ, PYTHONPATH=os.pathsep.join([os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))] + [x for x in os.environ.get('PYTHONPATH', '').split(os.pathsep) if x]))
        with open(so_, 'wb') as fo: r = subprocess.run([sys.executable, '-c', prog], stdout=fo, stderr=subprocess.STDOUT, env=env, stdin=subprocess.DEVNULL, timeout=300)      # (the two streams as one)
        txt = open(so_).read(); doc = json.loads(txt); assert r.returncode == 0 and txt.count('\n') == 1 and doc['result']['text'] == ['table'] and doc['stray'] == ['child out'] and doc['stderr'] == ['child err'], txt[:400]
    finally: shutil.rmtree(d_, ignore_errors=True)
    fc = report.FdCapture(); os.write(1, b'raw out\n'); os.write(2, b'raw err\n\n'); a_, b_ = fc.stop(); assert (a_, b_) == (['raw out'], ['raw err']) and fc.stop() == ([], []), (a_, b_)
    assert 'report.FdCapture()' in inspect.getsource(cli.main) and 'stray[lines]' in contracts.markdown(cli.build_parser())
    import argparse as _ap                                           # `containers run` passes the output of its command on as it comes (standard error), the document alone on standard output
    assert cli._passes_output(_ap.Namespace(cmd='containers', op='run')) and not cli._passes_output(_ap.Namespace(cmd='containers', op='list')) and not cli._passes_output(_ap.Namespace(cmd='why')) and 'stdout=sys.__stderr__ if a.json else None' in inspect.getsource(cli.p_containers)
    assert 'stderr[lines]' in contracts.markdown(cli.build_parser()) and 'report.capture(rep.stderr)' in inspect.getsource(cli.main) and 'report.quiet_stderr()' in inspect.getsource(cli.main)
    # target names
    tn = next(iter(core.TARGETS)); T = core.TARGETS[tn]; ob = os.path.basename(T['orig'])
    assert core.target_key(tn) == tn and core.target_key(tn.upper()) == tn and core.target_key('no-such-target') is None and core.target_key('') is None and core.target_key(None) is None
    if sum(1 for x in core.TARGETS.values() if os.path.basename(x['orig']).lower() == ob.lower()) == 1 and ob.lower() not in {k.lower() for k in core.TARGETS if k != tn}: assert core.target_key(ob) == tn and core.target_key(ob.upper()) == tn
    for u in C.units:
        assert core.unit_key(u['name']) == u['name']
        lab = str(u.get('label') or '')
        if lab and sum(1 for w in C.units if lab.lower() in {w['name'].lower(), str(w.get('label', '')).lower()} | {os.path.basename(o).lower() for o, p in w['prod']}) == 1: assert core.unit_key(lab) == u['name'], lab
    assert core.unit_key('no-such-unit') is None
    import argparse
    a = argparse.Namespace(cmd='variants', target=tn.upper(), spec='s.py'); cli._target_names(a, C); assert a.target == tn
    a = argparse.Namespace(cmd='variants', target='no-such-target'); cli._target_names(a, C); assert a.target == 'no-such-target'      # (left for the command to report)
    a = argparse.Namespace(cmd='crossport', to='%s,nope' % tn.upper(), sources=[tn.upper()], target=None); cli._target_names(a, C); assert a.to == '%s,nope' % tn and a.sources == [tn]
    a = argparse.Namespace(cmd='why', target=tn.upper()); cli._target_names(a, C); assert a.target == tn.upper()                        # (cmp / why / lint / dies read a unit, a CU or a file themselves)
    a = argparse.Namespace(cmd='status', targets=[C.units[0]['name'].upper()], target=None); cli._target_names(a, C); assert a.targets == [C.units[0]['name']]
    assert 'variants' in cli.TARGET_CMDS and 'apply-patch' in cli.TARGET_CMDS and 'isolate' in cli.TARGET_CMDS and 'why' not in cli.TARGET_CMDS and '_target_names(a, cfg)' in inspect.getsource(cli.main)

def q4_every_line_function_and_probabilities_for_gcc46():
    """`status -v` cut the list of the functions whose line table differs after five (`...`) - the sixth had to be looked up
    elsewhere: -v names them all. `recoder bbro --prob` was refused for a dump of GCC 4.6; there too an edge takes the
    frequency of its source block x the probability asked for."""
    from .. import status as ST, bbro as BB
    ln = {'m': {'f%d' % i: [i, i + 1] for i in range(1, 8)}, 'n': {'g': [0, 2]}}
    t5 = ST.line_text(ln); tall = ST.line_text(ln, show=None)
    assert t5.startswith('line 8 over 2 CU(s), 28 row(s) differ (m: f1 1, ') and t5.endswith(' ...)') and 'f6' not in t5 and tall.endswith('m: f7 7, n: g 0 (the rows of the original at other places: 2))') and ' ...' not in tall and 'f6 6' in tall, (t5, tall)
    assert 'line_text(cur.get(\'line\'), show=None)' in inspect.getsource(ST.link_lines) and ST.line_text(None, show=None) == ''
    g = BB.G(); g.freq = {2: 1000, 3: 700, 4: 300, 5: 1000}; mk = lambda d, p, s: [d, p, {'can_fallthru'}, s, (g.freq[s] * p + 5000) // 10000]
    g.succ = {2: [mk(3, 7000, 2), mk(4, 3000, 2)], 3: [mk(5, 10000, 3)], 4: [mk(5, 10000, 4)], 5: []}; g.pred = {b: [e for es in g.succ.values() for e in es if e[0] == b] for b in g.succ}
    h = BB._reprob(g, {(2, 3): 2000, (2, 4): 8000}); assert [e[1] for e in h.succ[2]] == [2000, 8000] and [e[4] for e in h.succ[2]] == [200, 800] and [e[4] for e in g.succ[2]] == [700, 300] and [(e[3], e[0]) for e in h.pred[5]] == [(3, 5), (4, 5)]      # the edge: its source block's frequency x the new probability (the graph asked is a copy)
    g.final = [2, 3, 4, 5]; g.entry = 2
    fl, P = BB.flow(g, {(2, 3): 2000}); assert P == {(2, 3): 2000, (2, 4): 8000} and fl == {3: 200, 4: 800}, (fl, P)                      # the other edge of the block shares the rest; the frequencies that follow
    src = inspect.getsource(BB.what_if); assert 'can be given for a dump of GCC 4.7 or later only' not in src and 'fl, P = flow(g, pr)' in src and 'g.entry = getattr(g, \'entry\', None) or g.first' in inspect.getsource(BB.graph)
    hlp = inspect.getsource(cli.build_parser); assert 'what-if: the probability P in per cent of the edge from block SRC to block DST (repeatable; dumps of GCC 4.6 and of 4.7 and later)' in hlp and 'dumps of GCC 4.6 as well' in contracts.CONTRACTS['bbro'][2]

def q5_crossport_one_function_under_two_names():
    """A function that carries another name in another variant (`poll_thread` here, `poll_thr` there) got no candidate from
    it: the pairs are made by name. `[crossport] alias` of the configuration lists such names; a function of the destination
    is paired with the function of the source that carries another name of its group, and the text of the source is read
    with the names of the destination, so no hunk renames the function."""
    X = crossport; G = [['poll_thread', 'poll_thr'], ['open_dev', 'dev_open', 'open_device']]
    assert X.alias_map(G, {'poll_thread', 'main', 'dev_open'}, {'poll_thr', 'main', 'open_dev'}) == {'poll_thread': 'poll_thr', 'dev_open': 'open_dev'}
    assert X.alias_map(G, {'poll_thread'}, {'poll_thread', 'poll_thr'}) == {} and X.alias_map(G, {'poll_thread'}, {'main'}) == {} and X.alias_map(G, {'dev_open', 'open_device'}, {'open_dev'}) == {} and X.alias_map([], {'a'}, {'b'}) == {}      # the same name on both sides, no partner, two candidates: nothing
    ren = {'poll_thread': 'poll_thr'}; L = ['static void *poll_thread(void *arg)', '{', '\tlog("poll_thread");  /* poll_thread_x, s.poll_thread */', '\treturn poll_thread2(arg) ? poll_thread : 0;', '}']
    R = X.alias_lines(L, ren); assert R[0] == 'static void *poll_thr(void *arg)' and R[2] == '\tlog("poll_thr");  /* poll_thread_x, s.poll_thread */' and R[3] == '\treturn poll_thread2(arg) ? poll_thr : 0;' and X.alias_lines(L, {}) is L and X.alias_lines(['x'], ren) == ['x']
    assert X._ren_keys({'poll_thread': 1, 'main': 2}, ren) == {'poll_thr': 1, 'main': 2} and X._ren_keys({'a': 1}, {}) == {'a': 1}
    import collections
    k = X._ren_keys(collections.Counter({'poll_thread': 3}), ren); assert isinstance(k, collections.Counter) and k['poll_thr'] == 3
    c = dict(src='S', name='poll_thread', before=L, after=L, when='now'); c2 = X._ren_change(c, ren); assert c2['name'] == 'poll_thr' and c2['after'][0] == R[0] and c['after'] is L and X._ren_change(dict(c, name='other', before=['x'], after=['y']), ren)['name'] == 'other'
    h = X._ren_change(dict(c, name='main', hname='poll_thread'), ren); assert h['name'] == 'main' and h['hname'] == 'poll_thr'
    keep = core.C.raw.get('crossport')
    try:
        core.C.raw['crossport'] = dict(keep or {}, alias=[['a', 'b'], ['solo'], 'nolist', ['x', 'y', 'z']]); assert X.alias_groups() == [['a', 'b'], ['x', 'y', 'z']]
        core.C.raw['crossport'] = {}; assert X.alias_groups() == []
    finally:
        if keep is None: core.C.raw.pop('crossport', None)
        else: core.C.raw['crossport'] = keep
    src = inspect.getsource(X.run)
    for k_ in ('AL = alias_groups()', 'am = alias_map(AL, _own_rows(con, S), _own_rows(con, T)) if AL else {}', 'oks = _ren_keys(oks0, am)', 'chg = [_ren_change(c, am) for c in chg0]', 'skip=sk, ren=am)', 'only |= {n for g in AL if only & set(g) for n in g}', 'back.get(rec[\'name\'], rec[\'name\'])'): assert k_ in src, k_
    src = inspect.getsource(X.current_changes); assert 'SL = alias_lines(cs.L, ren)' in src and "' [%s there]' % sname" in src and 'h = ren.get(h, h)' in src and 'alias = [["name", "other name"], ...]' in config.__doc__ and '`[crossport] alias' in X.__doc__

def q6_crossport_prototypes_heads_and_the_inline_functions_of_a_header():
    """A change of a type in a header - the parameter of an inline function `int size` there, `unsigned int size` here, the
    prototype of the function it passes the value on to - decides the line rows of the functions the inline function is
    inlined into, and crossport carried none of it: a prototype was told and not carried, the head of a definition was not
    looked at, a pair whose text is the same in both variants was no pair of the line-table stage, and an inline function
    with a body of its own was no helper. The dependencies of a function are now also the prototypes and the heads of the
    functions it calls - through the inline functions among them -, a name with a prototype in a header and a definition in a
    source file is carried in both files, and of a definition the head alone is replaced."""
    X = crossport
    Hh = '#define LIM 4\nextern "C" {\nint lib(int a, int size);\nstatic inline int get(int id, int size)\n{\n\treturn lib(id, size);\n}\nstatic int twice(int a) { return a + a; } /* note */\n}\n'
    Cc = '#include "x.h"\nint user(int a)\n{\n\treturn get(a, 3) + twice(a);\n}\nint lib(int a,\n        int size)\n{\treturn a + size;\n}\n'
    Fh = {'x.h.src': Hh, 'm.c.src': Cc}
    Ft = {'x.h.src': Hh.replace('int lib(int a, int size);', 'int lib(int a, unsigned int size);').replace('get(int id, int size)', 'get(int id, unsigned int size)').replace('static int twice', 'static inline int twice'),
          'm.c.src': Cc.replace('int lib(int a,\n        int size)', 'int lib(int a,\n        unsigned int size)')}
    (D, M) = dh = X.file_defs(Fh); dt = X.file_defs(Ft); k = lambda n: [(d['kind'], d['file'], d['line'], d['last'], d.get('col')) for d in D[n]]
    assert k('get') == [('head', 'x.h.src', 3, 4, 0)] and D['get'][0]['calls'] == ['lib'] and D['get'][0]['norm'] == 'static inline int get(int id,int size)' and k('twice') == [('head', 'x.h.src', 7, 7, 24)] and D['twice'][0]['calls'] == []      # (inside `extern "C" { }` too)
    assert k('lib') == [('head', 'm.c.src', 5, 7, 0), ('proto', 'x.h.src', 2, 2, None)] and 'calls' not in D['lib'][0] and k('user') == [('head', 'm.c.src', 1, 2, 0)] and 'calls' not in D['user'][0]      # (a plain function of a source file is not inlined into the callers of another unit: its body is not followed)
    user = Cc.split('\n')[1:5]; used = X.dep_names([user], D, M); assert {'get', 'twice', 'lib'} <= used                                 # lib: by way of the inline function that calls it
    ds = X.dep_diffs([user], [user], dh, dt)
    assert [(d['name'], d['kind'], d['here'], d['carry']) for d in ds] == [('get', 'head', 'x.h.src:4', True), ('lib', 'head', 'm.c.src:6', True), ('lib', 'proto', 'x.h.src:3', True), ('twice', 'head', 'x.h.src:8', True)], ds
    assert ds[0]['text_there'] == 'static inline int get(int id, unsigned int size)' and ds[1]['text_there'] == 'int lib(int a, unsigned int size)' and ds[2]['text_there'] == 'int lib(int a, unsigned int size);'
    G, what = X.with_deps(Fh, ds); Lh = G['x.h.src'].split('\n'); Lc = G['m.c.src'].split('\n')
    assert what == ['get', 'lib', 'twice'] and Lh == Ft['x.h.src'].split('\n') and Lc[5:8] == ['int lib(int a, unsigned int size)', '', '{\treturn a + size;'] and len(Lc) == len(Cc.split('\n')), (Lh, Lc)      # the head on its first line, the brace and the body where they were, no line of a file moves
    assert Lh[7] == 'static inline int twice(int a) { return a + a; } /* note */' and X.dep_diffs([user], [user], X.file_defs(G), dt) == []   # (a body behind the brace on the line of the head stays; carried: the two agree)
    assert X.with_deps(Fh, [ds[2]])[1] == ['lib'] and X.with_deps({'x.h.src': Hh.replace('static inline int get', '@4\nstatic inline int get').replace('get(int id, int size)\n', 'get(int id, int size)\n@6\n'), 'm.c.src': Cc}, [ds[0]])[0] is None
    Fu = dict(Ft, **{'x.h.src': Ft['x.h.src'].replace('int lib(int a, unsigned int size);', 'int lib(int a, count_t size);').replace('get(int id, unsigned int size)', 'get(int id, unsigned int len)')})
    du = {(d['name'], d['kind']): d['carry'] for d in X.dep_diffs([user], [user], dh, X.file_defs(Fu))}
    assert du[('lib', 'proto')] is False and du[('get', 'head')] is False and du[('lib', 'head')] is True and du[('twice', 'head')] is True, du      # a type this variant does not define, a parameter under another name: told, not carried
    assert X.DEP_KINDS == ('macro', 'typedef', 'proto', 'head') and X._HEADER.search('a/x.h.src') and X._HEADER.search('y.inc') and not X._HEADER.search('m.c.src')
    inf = X.info('zz', Fh); assert 'get' not in inf['funcs'] and inf['wrapped'].get('get') == 'x.h.src' and inf['funcs'].get('user') == 'm.c.src'
    assert X.helpers_of('user', inf, set()) == [] and X.helpers_of('user', inf, set(), wide=True) == ['get', 'twice', 'lib'] and X.helpers_of('user', inf, {'get', 'lib'}, wide=True) == ['twice']      # the line-table stage follows the inline functions of a wrapped header
    src = inspect.getsource(X.run)
    for k_ in ("LSAME += [(T, lbad[b], S) for b, w in lsk.items() if w == 'same-text' and b in lbad]", 'for T, fnT, S in LSAME:', 'DEPONLY.append((T, fnT, S, d)); LINE.add((T, fnT))', '(BL if (T, fnT) in LINE else B).get((T, ctxs[(T, fnT)][2]))', 'same_text=LDEPS',
               'not (lay and en not in rws and en not in rows)'): assert k_ in src, k_
    src = inspect.getsource(X.current_changes); assert "if layout: own = own - {n for n, f in (si.get('wrapped') or si['funcs']).items() if _HEADER.search(f)}" in src and 'helpers_of(sname, si, own, wide=layout)' in src
    for k_ in ('kind (macro | typedef | proto | head', 'lines.same_text[{target, func, name, src, deps[], tried{judge: n}}]', '`[crossport] alias` of the configuration'): assert k_ in contracts.CONTRACTS['crossport'][2], k_
    assert 'head of a function it calls' in X.__doc__ and "d.get('calls', ())" in inspect.getsource(X.dep_names)

def _mini_elf(path, secs, syms=(), loads=None, etype=2):
    """A small ARM ELF file written by hand, for the tests that read a linked file: secs = [(name, type (1 PROGBITS, 8 NOBITS),
    flags (2 alloc, 4 exec, 1 write), address, bytes, alignment)], syms = [(name, value, size, info (type | bind << 4), section
    name)] - all local -; one LOAD segment over the loaded sections (loads: [(flags, first section, last section)] for more).
    -> path."""
    import struct
    names = [''] + [s[0] for s in secs] + ['.symtab', '.strtab', '.shstrtab']; idx = {n: i for i, n in enumerate(names)}
    strtab = b'\0'; so = {'': 0}
    for s in syms:
        if s[0] not in so: so[s[0]] = len(strtab); strtab += s[0].encode() + b'\0'
    symtab = bytes(16) + b''.join(struct.pack('<IIIBBH', so[n], v, sz, info, 0, idx[sn]) for n, v, sz, info, sn in syms)
    shstr = b'\0'; sho = {}
    for n in names[1:]: sho[n] = len(shstr); shstr += n.encode() + b'\0'
    every = list(secs) + [('.symtab', 2, 0, 0, symtab, 4), ('.strtab', 3, 0, 0, strtab, 1), ('.shstrtab', 3, 0, 0, shstr, 1)]
    loads = loads or [(5, next(s[0] for s in secs if s[2] & 2), [s[0] for s in secs if s[2] & 2][-1])]
    off = 52 + 32 * len(loads); body = b''; hdrs = [bytes(40)]; at = {}
    for n, ty, fl, addr, data, al in every:
        body += bytes((-(off + len(body))) % al); o = off + len(body); at[n] = (o, addr, len(data), ty)
        if ty != 8: body += data
        hdrs.append(struct.pack('<10I', sho[n], ty, fl, addr, o, len(data), idx['.strtab'] if n == '.symtab' else 0, len(syms) + 1 if n == '.symtab' else 0, al, 16 if n == '.symtab' else 0))
    body += bytes((-(off + len(body))) % 4); shoff = off + len(body)
    ph = b''
    for fl, a, b in loads:
        fsz = sum(1 for _ in ()) or (at[b][0] + (at[b][2] if at[b][3] != 8 else 0) - at[a][0]); msz = at[b][1] + at[b][2] - at[a][1]
        ph += struct.pack('<8I', 1, at[a][0], at[a][1], at[a][1], fsz, msz, fl, 0x1000)
    eh = b'\x7fELF' + bytes([1, 1, 1, 0]) + bytes(8) + struct.pack('<HHIIIIIHHHHHH', etype, 40, 1, 0, 52, shoff, 0x5000000, 52, 32, len(loads), 40, len(hdrs), idx['.shstrtab'])
    with open(path, 'wb') as f: f.write(eh + ph + body + b''.join(hdrs))
    return path

def t1_link_gate_counts_veneers_debug_shares_and_the_alignment_behind_the_image_apart():
    """layout.py (DETAIL 3): what the link gate of `apply-patch` / `variants` holds an edit to, where the sizes move for reasons
    that are not the edit's: the veneers of the linker (function symbols without a name - Cortex-A8 erratum veneers: code in
    `.text`, symbols in `.symtab`) are counted apart and never held; the shares the functions have of `.debug_ranges` and
    `.debug_frame` are own parts (a function whose range lists reach the original while another function's differ the other
    way is no regression; one whose lists end further is, and so is the remainder of the section); the alignment between the
    sections that are not loaded is said and not held (the same edit was accepted in one target and rejected in the other by
    2 bytes of it) - only the bytes that are exactly what the alignment of the section behind them asks for (sh_addralign),
    no allowance; the padding of a loaded code section is excused by the code of that section or by the veneers that changed
    there, as far as alignment goes (twice the alignment of the section per function or veneer, and the bytes of the
    veneers) - nothing else that follows is, and no figure is by the parts of one section; a debug section whose shares one
    of the three files does not give is judged whole. Each rule with what it accepts now and what it still rejects; the
    parts read from a file written by hand."""
    from .. import layout as LY, variants as V
    import io, struct, contextlib, copy
    def mk(sha, funcs, text, symtab=0x100, ven=(), tailpad=0, rwgap=0, other=(0, 0), al=None, rodata=0, linehdr=0x20, noal=False):
        # funcs = {name: [code, unwind entry, line program, range lists, frame entry]}; other = bytes of .debug_ranges / .debug_frame that are no function's;
        # al = {section | 'shdr': alignment} (`.text` 4, the others 1 when not given: no gaps), tailpad = bytes in front of the section header table that are no alignment,
        # rodata = bytes of a `.rodata` behind the unwind tables, noal = a record without the alignments (rows of four items, no shoff / shal)
        AL = dict({'.text': 4}, **(al or {})); A_ = lambda n: AL.get(n, 1)
        a = 0x1000; secs = {}; sections = {}; rows = {n: ['.text', r[0], r[1], 8, 0, r[2], 0] for n, r in funcs.items()}
        for n, sz in (('.text', text), ('.ARM.extab', sum(r[1] for r in funcs.values())), ('.ARM.exidx', 8 * len(funcs)), ('.rodata', rodata)):
            if n == '.rodata' and not sz: continue
            secs[n] = [a, a, sz, 1, A_(n)]; sections[n] = [a, sz]; a += sz
        rxend = a; a += rwgap; rw = 0x10000 + a; secs['.data'] = [rw, a, 0x40, 1, A_('.data')]; sections['.data'] = [rw, 0x40]; a += 0x40
        for n, sz in (('.debug_line', linehdr + sum(r[2] for r in funcs.values())), ('.debug_ranges', other[0] + sum(r[3] for r in funcs.values())), ('.debug_frame', other[1] + sum(r[4] for r in funcs.values())), ('.symtab', symtab)):
            a += (-a) % A_(n); secs[n] = [0, a, sz, 0, A_(n)]; a += sz
        shdr = 40 * (len(secs) + 1); shoff = a + (-a) % A_('shdr') + tailpad
        d = dict(v=LY.DETAIL, secs=secs, funcs=rows, unwind=True, line=True, dbg={n: [r[3], r[4]] for n, r in funcs.items() if r[3] or r[4]}, glue=dict(veneers=[list(v) for v in ven], stubs={}), shdr=shdr, shoff=shoff, shal=A_('shdr'))
        if noal: d['secs'] = {n: r[:4] for n, r in secs.items()}; d.pop('shoff'); d.pop('shal')
        return dict(size=shoff + shdr, sha=sha, elf=True, type='ET_EXEC', sections=sections, loads=[dict(name='RX', offset=0, vaddr=0, filesz=rxend, memsz=rxend), dict(name='RW', offset=rxend + rwgap, vaddr=rw, filesz=0x40, memsz=0x40)], detail=d)
    # (1) a veneer of the linker: a function reaches the original, the addresses behind it move, the linker mends a branch of a library function
    ven = [0x1f000, 10, 3, '.text', 'g', 0x8ffe]; Fn = dict(f=[100, 0, 30, 0, 0], g=[200, 0, 30, 0, 0]); O = mk('o', Fn, 320); B = mk('b', dict(Fn, f=[96, 0, 30, 0, 0]), 316)
    c = LY.compare(O, B, mk('a', Fn, 332, symtab=0x100 + 48, ven=[ven]))                     # before: held to `.symtab` (+48) - now accepted, and said
    assert c['held'] == [] and c['explained'] == ['.text', '.symtab', 'RX filesz', 'RX memsz', 'RW offset', 'size'] and c['held_kind'] is None and c['parts']['veneers'] == [[], [], [ven]], (c['held'], c['explained'])
    bd = LY.breakdown(c)
    assert bd[0].endswith('end further from the original by parts it does not alter or by veneers of the linker') and bd[2].startswith('  veneers of the linker: 0 -> 1 (original 0) - .text +0 B -> +10 B against the original, .symtab +0 B -> +48 B against the original; they follow the addresses') and bd[3] == '    veneer of the edit at 0x1f000 (10 B, 3 symbols) for the branch at 0x8ffe in g', bd[:4]
    assert '  .symtab 0x100 -> 0x130 (original 0x100, +0 -> +48), veneers of the linker 0 -> 48 B (original 0; not held): further by the veneers of the linker alone' in bd and LY.sections_text(c).startswith('.symtab +0 -> +48 B: veneers of the linker +0 -> +48 (not held) | .text -4 -> +12 B: veneers of the linker +0 -> +10 (not held), f code -4 -> +0, padding +0 -> +2'), (bd, LY.sections_text(c))
    c = LY.compare(O, mk('b', Fn, 320), mk('a', Fn, 332, symtab=0x100 + 48, ven=[ven])); assert c['held'] == [] and '.symtab' in c['explained']      # the veneer alone (an instruction at the boundary became a branch): not held either
    c = LY.compare(O, B, mk('a', dict(Fn, f=[96, 0, 30, 0, 0]), 316, symtab=0x100 + 16))       # still rejected: a symbol more that is no veneer's
    assert c['held'] == ['.symtab', 'size'] and c['held_kind'] == 'own' and c['held_where'] == 'not loaded' and LY.sections_text(c) == '.symtab +0 -> +16 B: the section +0 -> +16 AWAY', (c['held'], LY.sections_text(c))
    c = LY.compare(O, B, mk('a', dict(Fn, f=[92, 0, 30, 0, 0]), 324, symtab=0x100 + 48, ven=[ven]))        # still rejected: the function further, whatever the veneer does
    assert c['held'] == ['f code', 'size'] and c['held_kind'] == 'own' and c['held_where'] == 'loaded' and '.symtab' in c['explained']
    c = LY.compare(O, B, mk('a', dict(Fn, f=[98, 0, 30, 0, 0]), 336, symtab=0x100 + 48, ven=[ven]))        # still rejected: the function closer and not the original's, the padding 8 further (the veneer taken out of the padding first)
    assert c['held'][0] == '.text padding' and c['held_kind'] == 'follows' and LY.held_text(c).startswith('.text padding 20 -> 28 (original 20), .text 0x13c -> 0x150 (original 0x140)') and LY.breakdown(c)[-1].startswith('  (held to what follows only: every own part the edit alters ends closer to the original or as far as before'), (c['held'], LY.breakdown(c)[-1])
    assert 'padding +0 -> +8 AWAY, veneers of the linker +0 -> +10 (not held), f code -4 -> -2' in LY.sections_text(c) and 'in what is loaded' in LY.kind_text(c)
    # (2) the shares of .debug_ranges and .debug_frame: f's lists reach the original, g's - which the edit does not alter - are 16 bytes over
    Fn = dict(f=[100, 0, 33, 80, 16], g=[200, 0, 30, 368, 20]); O = mk('o', Fn, 320, other=(16, 16)); B = mk('b', dict(f=[100, 0, 29, 72, 16], g=[200, 0, 30, 384, 20]), 320, other=(16, 16))
    c = LY.compare(O, B, mk('a', dict(f=[100, 0, 33, 80, 16], g=[200, 0, 30, 384, 20]), 320, other=(16, 16)))      # before: held to `.debug_ranges` (+8 -> +16)
    assert c['held'] == [] and c['explained'] == ['.debug_ranges', 'size'] and '  .debug_ranges 0x1d8 -> 0x1e0 (original 0x1d0, +8 -> +16): further only by parts the edit does not alter (g range lists +16)' in LY.breakdown(c), (c['held'], LY.breakdown(c))
    assert LY.breakdown(c)[1] == '  f: line program 29 -> 33 (original 33) =, range lists 72 -> 80 (original 80) =' and LY.sections_text(c) == '.debug_ranges +8 -> +16 B: f range lists -8 -> +0; not altered +16 (g range lists +16)'
    c = LY.compare(O, B, mk('a', dict(f=[100, 0, 29, 64, 16], g=[200, 0, 30, 384, 20]), 320, other=(16, 16)))      # still rejected: f's lists further - although the section ends AT the original's size
    assert c['held'] == ['f range lists'] and c['held_where'] == 'not loaded' and LY.held_text(c) == 'f range lists 72 -> 64 (original 80), .debug_ranges 0x1d8 -> 0x1d0 (original 0x1d0)', (c['held'], LY.held_text(c))
    c = LY.compare(O, B, mk('a', dict(f=[100, 0, 29, 72, 16], g=[200, 0, 30, 384, 20]), 320, other=(24, 16)))      # still rejected: the remainder (the lists of the units) - no function's, judged by itself
    assert c['held'] == ['.debug_ranges lists of no function', 'size'] and c['held_kind'] == 'own'
    c = LY.compare(O, B, mk('a', dict(f=[100, 0, 29, 80, 16], g=[200, 0, 30, 384, 24]), 320, other=(16, 16)))      # still rejected: a frame entry further
    assert c['held'] == ['g frame entry', 'size'] and c['explained'] == ['.debug_ranges'] and '  g: frame entry 20 -> 24 (original 20) AWAY' in LY.breakdown(c)
    # (3) the alignment behind the loaded image (`.debug_frame`, `.symtab` and the section header table aligned to 4): every section closer, the
    # sum further, the gap in front of `.debug_frame` one byte shorter - before: held to `size` by it. Taken out of what follows are the bytes
    # that ARE alignment: a gap that is exactly what the alignment of the section behind it asks for - no allowance of a few bytes per section
    al4 = {'.debug_frame': 4, '.symtab': 4, 'shdr': 4}; k3 = dict(other=(16, 16), al=al4)
    O3 = mk('o', Fn, 320, **k3); B = mk('b', dict(f=[100, 0, 27, 88, 16], g=[200, 0, 24, 368, 20]), 320, symtab=0x100 - 32, **k3); fa = dict(f=[100, 0, 31, 81, 16], g=[200, 0, 24, 368, 20])
    assert [LY._tail_pad(x) for x in (O3, B)] == [(1, 4, 1), (1, 4, 1)] and LY._tail_pad(mk('a', fa, 320, symtab=0x100 - 32, **k3)) == (0, 4, 0)
    c = LY.compare(O3, B, mk('a', fa, 320, symtab=0x100 - 32, **k3)); r = c['rows'][-1]
    assert c['held'] == [] and c['explained'] == ['size'] and not c['parts']['excused'] and r['name'] == 'size' and r['tail'] == [1, 1, 0] and r['before'] - r['orig'] == -36 and r['after'] - r['orig'] == -40, (c['held'], r)
    assert LY.breakdown(c)[-1].endswith('; the alignment between the sections that are not loaded +0 -> -1 B against the original (it follows their sizes: not held)'), LY.breakdown(c)[-1]
    c = LY.compare(O3, B, mk('a', fa, 320, symtab=0x100 - 32, rwgap=4, **k3))                       # still rejected: alignment INSIDE the loaded image (where the RW segment begins)
    assert c['held'] == ['RW offset'] and c['held_kind'] == 'follows' and c['held_where'] == 'loaded' and '  RW offset 0x1150 -> 0x1154 (original 0x1150, +0 -> +4): AWAY - by the alignment between its sections (+0 -> +4)' in LY.breakdown(c), (c['held'], LY.breakdown(c))
    A = mk('a', fa, 320, symtab=0x100 - 32, tailpad=80, **k3); c = LY.compare(O3, B, A)              # still rejected: bytes behind the image that are no alignment (80 in front of the table, where its alignment asks for none)
    assert c['held'] == ['size'] and LY._tail_pad(A) == (80, 4, 0) and c['rows'][-1]['tail'] == [1, 1, 0] and c['rows'][-1]['by'] == ['the alignment between its sections (+0 -> +80)'], (c['held'], c['rows'][-1])
    A = mk('a', fa, 320, symtab=0x100 - 32, tailpad=3, **k3); c = LY.compare(O3, B, A)               # still rejected: 3 bytes - far below the 4 x (sections + 1) a rule of thumb let pass - that no alignment asks for
    assert LY._tail_pad(A) == (3, 4, 0) and c['held'] == ['size'] and c['rows'][-1]['tail'] == [1, 1, 0] and c['rows'][-1]['by'] == ['the alignment between its sections (+0 -> +3)'], (LY._tail_pad(A), c['held'], c['rows'][-1])
    k3n = dict(k3, noal=True); c = LY.compare(mk('o', Fn, 320, **k3n), mk('b', dict(f=[100, 0, 27, 88, 16], g=[200, 0, 24, 368, 20]), 320, symtab=0x100 - 32, **k3n), mk('a', fa, 320, symtab=0x100 - 32, **k3n))
    assert c['held'] == ['size'] and 'tail' not in c['rows'][-1] and LY._tail_pad(mk('o', Fn, 320, **k3n)) == (1, 4, None)      # a record without the alignments: nothing is taken for alignment
    # (4) what follows in a section is excused by the own parts of THAT section: the code reaches the original, the line program does not yet
    Fn = dict(s=[88, 0, 40, 0, 0], r=[40, 0, 30, 0, 0], q=[64, 0, 30, 0, 0]); O = mk('o', Fn, 204); B = mk('b', dict(Fn, s=[80, 0, 30, 0, 0], r=[44, 0, 30, 0, 0]), 204)
    c = LY.compare(O, B, mk('a', dict(Fn, s=[88, 0, 36, 0, 0], r=[44, 0, 30, 0, 0]), 216))                         # before: held to `.text padding` (the line program is not the original's: nothing was excused)
    assert c['held'] == [] and c['explained'][0] == '.text' and not c['parts']['excused'] and next(x for x in c['parts']['secs'] if x['name'] == '.text')['excused'], (c['held'], c['explained'])
    c = LY.compare(O, B, mk('a', dict(Fn, s=[84, 0, 36, 0, 0], r=[44, 0, 30, 0, 0]), 212))                         # still rejected: the code closer and not the original's, the padding further
    assert c['held'] == ['.text padding', 'RX filesz', 'RX memsz', 'RW offset'] and c['held_kind'] == 'follows'
    # ... and that excuse is the PADDING of a loaded code section, as far as alignment goes - nothing wider:
    A4 = mk('a', dict(Fn, s=[88, 0, 36, 0, 0], r=[44, 0, 30, 0, 0]), 216); c = LY.compare(O, B, A4); st = next(x for x in c['parts']['secs'] if x['name'] == '.text')
    assert st['excused_by'] == 'code' and st['pad_cap'] == 8 and [p['kind'] for p in st['padx']] == ['rest'] and c['rows'][1]['padx'] and not c['rows'][1].get('held'), (st['excused_by'], st['pad_cap'], c['rows'][1])
    assert any(l.endswith('; the padding follows them - the code of every function the edit alters in this section ends as in the original (it moves by 4 B, within what the alignment of the section allows: 8 B)') for l in LY.breakdown(c)), LY.breakdown(c)
    c = LY.compare(O, B, mk('a', dict(Fn, s=[88, 0, 36, 0, 0], r=[44, 0, 30, 0, 0]), 224))                         # still rejected: the padding moves by 12 B - more than twice the alignment of `.text` (4) for the one function
    assert c['held'][0] == '.text padding' and '  (.text: the padding moves by 12 B - more than the 8 B the alignment of the section and the veneers allow; not excused)' in LY.breakdown(c), (c['held'], LY.breakdown(c))
    c = LY.compare(O, B, mk('a', dict(Fn, s=[88, 0, 36, 0, 0], r=[44, 0, 30, 0, 0]), 224, al={'.text': 8})); assert c['held'] == [] and c['parts']['secs'][0]['pad_cap'] == 16      # (a section aligned to 8: within it)
    c = LY.compare(mk('o', Fn, 204, noal=True), mk('b', dict(Fn, s=[80, 0, 30, 0, 0], r=[44, 0, 30, 0, 0]), 204, noal=True), mk('a', dict(Fn, s=[88, 0, 36, 0, 0], r=[44, 0, 30, 0, 0]), 216, noal=True))
    assert c['held'][0] == '.text padding' and c['parts']['secs'][0]['pad_cap'] is None                           # still rejected: a record without the alignments - nothing says how far the padding may move
    # the headers of the line programs are no padding (`.debug_line` is not loaded): the line program reaches the original, the code comes closer, the file table grows 8 away
    F2 = dict(f=[100, 0, 33, 0, 0], g=[200, 0, 30, 0, 0]); O5 = mk('o', F2, 320)
    c = LY.compare(O5, mk('b', dict(F2, f=[92, 0, 29, 0, 0]), 312), mk('a', dict(F2, f=[96, 0, 33, 0, 0]), 316, linehdr=0x28))
    assert c['held'] == ['.debug_line headers'] and c['held_kind'] == 'follows' and c['held_where'] == 'not loaded', (c['held'], c['held_kind'])
    # a function only the edit has (64 B of code) is no padding either: f's code reaches the original, its line program does not
    c = LY.compare(O5, mk('b', dict(F2, f=[96, 0, 29, 0, 0]), 316), mk('a', dict(F2, f=[100, 0, 31, 0, 0], h=[64, 0, 0, 0, 0]), 384))
    assert c['held'][:2] == ['h code', 'h unwind index'] and 'RX filesz' in c['held'], c['held']
    # the alignment between the loaded sections is no part of one section: f's code reaches the original (its line program comes closer), `.rodata`
    # - a section whole, altered and not the original's yet - comes closer, the RW segment begins 64 bytes later
    O6 = mk('o', F2, 320, rodata=64); B6 = mk('b', dict(F2, f=[96, 0, 113, 0, 0]), 316, rodata=56)
    c = LY.compare(O6, B6, mk('a', dict(F2, f=[100, 0, 35, 0, 0]), 320, rodata=60, rwgap=64)); r = next(x for x in c['rows'] if x['name'] == 'RW offset')
    assert c['held'] == ['RW offset'] and r['by'] == ['the alignment between its sections (+0 -> +64)'] and c['held_kind'] == 'follows' and c['held_where'] == 'loaded', (c['held'], r)
    # ... and a section-whole part the edit alters and leaves away from the original takes the excuse of the padding away in the figures it is part of
    Fq = dict(s=[88, 0, 40, 0, 0], r=[40, 0, 30, 0, 0], q=[64, 0, 30, 0, 0]); O7 = mk('o', Fq, 204, rodata=64); B7 = mk('b', dict(Fq, s=[80, 0, 30, 0, 0], r=[44, 0, 30, 0, 0]), 204, rodata=60)
    c = LY.compare(O7, B7, mk('a', dict(Fq, s=[88, 0, 36, 0, 0], r=[44, 0, 30, 0, 0]), 216, rodata=60)); assert c['held'] == [] and 'RX filesz' in c['explained'], c['held']      # (`.rodata` as before: the padding is excused in the figure too)
    c = LY.compare(O7, B7, mk('a', dict(Fq, s=[88, 0, 36, 0, 0], r=[44, 0, 30, 0, 0]), 216, rodata=62)); r = next(x for x in c['rows'] if x['name'] == 'RX filesz')
    assert c['held'] == ['RX filesz', 'RX memsz', 'RW offset'] and r['by'] == ['what follows from where its parts stand'] and not r['padx'] and next(x for x in c['parts']['secs'] if x['name'] == '.text')['excused'], (c['held'], r)
    # (5) a veneer excuses the padding next to it as far as a veneer and the alignment go: 10 B of veneer + 2 x 4 (the alignment of `.text`)
    ven2 = [0x1f000, 10, 3, '.text', 'g', 0x8ffe]; O8 = mk('o', F2, 320); B8 = mk('b', F2, 320)
    for pad, held in ((18, False), (20, True), (2000, True)):                                                 # no function's part altered, one veneer comes
        c = LY.compare(O8, B8, mk('a', F2, 320 + 10 + pad, symtab=0x100 + 48, ven=[ven2])); st = c['parts']['secs'][0]
        assert (c['held'][:1] == ['.text padding']) == held and st['pad_cap'] == 18 and bool(st['padx']) != held and (st['excused_by'] == 'glue') != held, (pad, c['held'], st['pad_cap'])
    assert '  (.text: the padding moves by 2000 B - more than the 18 B the alignment of the section and the veneers allow; not excused)' in LY.breakdown(c)
    c = LY.compare(O8, mk('b', F2, 330, symtab=0x100 + 48, ven=[ven2]), mk('a', F2, 320 + 2000)); assert c['held'][0] == '.text padding' and c['held_kind'] == 'follows', c['held']      # ... or goes: the same bound
    c = LY.compare(O8, mk('b', F2, 330, symtab=0x100 + 48, ven=[ven2]), mk('a', F2, 320 + 12)); assert c['held'] == [], c['held']
    # (6) the shares of the debug sections that one of the three files does not give: the section is judged whole (as a record of form 2 is) - a share
    # that cannot be read is not a share of 0. Before: f's lists 8 further (72 -> 64, original 80) passed when the build before and the edit gave none
    F3 = dict(f=[100, 0, 33, 80, 16], g=[200, 0, 30, 368, 20]); mk3 = lambda sha, fr: mk(sha, dict(f=[100, 0, 33, fr, 16], g=[200, 0, 30, 360, 20]), 320, other=(16, 16)); O9 = mk('o', F3, 320, other=(16, 16))
    c = LY.compare(O9, mk3('b', 72), mk3('a', 64)); assert c['held'] == ['f range lists', 'size'] and c['parts']['whole'] == [], c['held']                # all three read
    for none in (None, {}):                                                                                   # could not be read (None) / nobody's share in a section that has bytes, next to a file that has shares
        for who in ((1, 2), (1,), (2,), (0,)):
            X = [O9, mk3('b', 72), mk3('a', 64)]
            for i in who: X[i] = copy.deepcopy(X[i]); X[i]['detail']['dbg'] = none
            c = LY.compare(*X); assert c['held'] == ['.debug_ranges', 'size'] and c['parts']['whole'] == ['.debug_frame', '.debug_ranges'] and c['parts']['form'] == 3, (none, who, c['held'], c['parts']['whole'])
    assert LY.breakdown(c)[-1] == '  (.debug_frame, .debug_ranges: the shares of the functions cannot be had from all three files - the sections are judged whole)', LY.breakdown(c)[-1]
    X = [O9, LY.slim(copy.deepcopy(mk3('b', 72)), O9), LY.slim(copy.deepcopy(dict(mk3('a', 64), detail=dict(mk3('a', 64)['detail'], dbg=None))), O9)]      # kept slim, through JSON: None stays None
    assert X[2]['detail']['dbg'] is None and 'dbg_gone' not in X[2]['detail'] and LY.compare(O9, json.loads(json.dumps(X[1])), json.loads(json.dumps(X[2])))['held'] == ['.debug_ranges', 'size']
    # a record of the form before (DETAIL 2: no shares of the debug sections, no veneers) next to files of this form: all three are taken apart as form 2 did -
    # the section whole, the veneers in the padding, the alignment behind the image in the group
    Fn2 = dict(f=[100, 0, 33, 80, 16], g=[200, 0, 30, 368, 20]); O2 = mk('o', Fn2, 320, other=(16, 16)); B2 = mk('b', dict(f=[100, 0, 29, 72, 16], g=[200, 0, 30, 384, 20]), 320, other=(16, 16)); A2 = mk('a', dict(f=[100, 0, 33, 80, 16], g=[200, 0, 30, 384, 20]), 320, other=(16, 16))
    assert LY.compare(O2, B2, A2)['held'] == [] and LY.compare(O2, B2, A2)['parts']['form'] == 3
    for x in (B2, A2): x['detail']['v'] = 2; x['detail'].pop('dbg'); x['detail'].pop('glue'); x['detail'].pop('shdr')
    c = LY.compare(O2, B2, A2); assert c['parts']['form'] == 2 and c['held'] == ['.debug_ranges', 'size'] and c['parts']['veneers'] == [[], [], []], (c['held'], c['parts']['form'])
    old = mk('b', Fn, 204); old['detail']['v'] = 1; assert LY.compare(O, old, mk('a', Fn, 208))['parts'] is None and LY._glue_sums(dict(glue=dict(veneers=[ven, [0x1f010, 4, 2, '.text', None, None]]))) == {'.text': 14, '.symtab': 80}
    # kept without what is the original's (the cache of the link checks), and through JSON: the same verdict
    Bs = LY.slim(copy.deepcopy(mk('b', dict(f=[100, 0, 29, 72, 16], g=[200, 0, 30, 384, 20]), 320, other=(16, 16))), O2); As = LY.slim(copy.deepcopy(mk('a', dict(f=[100, 0, 33, 80, 16], g=[200, 0, 30, 384, 20]), 320, other=(16, 16))), O2)
    assert Bs['detail']['dbg'] == {'f': [72, 16], 'g': [384, 20]} and As['detail']['dbg'] == {'g': [384, 20]} and As['detail']['dbg_gone'] == []
    c = LY.compare(O2, json.loads(json.dumps(Bs)), json.loads(json.dumps(As))); assert c['held'] == [] and c['explained'] == ['.debug_ranges', 'size'], (c['held'], c['explained'])
    assert LY.veneer_text([0x1f010, 4, 2, '.text', None, None]) == '0x1f010 (4 B, 2 symbols)' and LY.DETAIL == 3 and LY.VERSION >= 9
    # the parts read from a file: a veneer (a function symbol without a name) with the branch it stands in for, range lists and frame entries per function
    assert LY._thumb_branch(0xf7ff, 0xbfff, 0x8ffe) == 0x9000 and LY._thumb_branch(0xf000, 0xf800, 0x8000) == 0x8004 and LY._thumb_branch(0x4770, 0xbf00, 0) is None and LY._thumb_branch(0xf43f, 0xaffe, 0x9000) == 0x9000      # b.w, bl, (no branch), beq.w
    d = _tmp('t1_')
    try:
        text = bytearray(0x1008); text[0xffe:0x1002] = bytes([0xff, 0xf7, 0xff, 0xbf])                              # a `b.w` two bytes in front of the 4 KiB boundary, to the veneer at 0x9000
        abbrev = bytes([1, 0x11, 1, 3, 8, 0x11, 1, 0, 0,  2, 0x2e, 1, 3, 8, 0x11, 1, 0x12, 1, 0, 0,  3, 0x0b, 0, 0x55, 6, 0, 0,  0])
        die = lambda n, lo, hi, r: bytes([2]) + n + b'\0' + struct.pack('<II', lo, hi) + bytes([3]) + struct.pack('<I', r) + b'\0'
        body = struct.pack('<HIB', 2, 0, 4) + bytes([1]) + b'a.c\0' + struct.pack('<I', 0x8000) + die(b'f', 0x8000, 0x8010, 0) + die(b'g', 0x8010, 0x8020, 24) + b'\0'
        ranges = struct.pack('<6I', 0x8002, 0x8006, 0x8008, 0x800c, 0, 0) + struct.pack('<4I', 0x8012, 0x8014, 0, 0) + struct.pack('<4I', 0x8000, 0x9008, 0, 0)       # f: 24 bytes, g: 16, the unit's own: 16
        frame = struct.pack('<II', 12, 0xffffffff) + bytes(8) + struct.pack('<IIII', 12, 0, 0x8000, 0x10) + struct.pack('<IIII', 16, 0, 0x8010, 0x10) + bytes(4)
        p = _mini_elf(d + '/v.elf', [('.text', 1, 6, 0x8000, bytes(text), 4), ('.debug_abbrev', 1, 0, 0, abbrev, 1), ('.debug_info', 1, 0, 0, struct.pack('<I', len(body)) + body, 1), ('.debug_ranges', 1, 0, 0, ranges, 1), ('.debug_frame', 1, 0, 0, frame, 4)],
                      [('f', 0x8000, 0x10, 2, '.text'), ('g', 0x8010, 0x10, 2, '.text'), ('h', 0x8f00, 0x102, 2, '.text'), ('__alpha_from_thumb', 0x8020, 8, 2, '.text'), ('', 0x9001, 4, 2, '.text'), ('$t', 0x9000, 0, 0, '.text'), ('$t', 0x8000, 0, 0, '.text')])
        dt = LY.detail(p)['detail']
        assert dt['v'] == 3 and dt['glue'] == dict(veneers=[[0x9000, 4, 2, '.text', 'h', 0x8ffe]], stubs={'__alpha_from_thumb': 1}) and dt['shdr'] == 40 * 9, dt['glue']
        assert dt['funcs']['f'] == ['.text', 16, 0, 0, 0, 0, 0] and dt['dbg'] == {'f': [24, 16], 'g': [16, 20]} and len(dt['funcs']['h']) == 7, (dt['funcs'], dt['dbg'])
        L = dict(LY.read(p), **LY.detail(p)); pad = L['size'] - 0x1008 - (52 + 32) - sum(dt['secs'][n][2] for n in dt['secs'] if n != '.text') - dt['shdr']
        assert LY._tail_pad(L) == (pad, 7, pad) and pad > 0 and dt['secs']['.debug_frame'][4] == 4 and dt['secs']['.text'][4] == 4 and dt['shal'] == 4 and dt['shoff'] == L['size'] - dt['shdr'], (LY._tail_pad(L), dt['secs'])      # every gap there is alignment, and counted as such
        with open(p, 'ab') as f: f.write(b'x' * 5)                                                    # bytes behind the table are none
        L2 = dict(LY.read(p), **LY.detail(p)); assert LY._tail_pad(L2) == (pad + 5, 7, pad)
        keep_dp = LY._debug_parts                                                                     # debug sections that cannot be read: dbg = None (not an empty table), the rest of the parts as they are
        try:
            def boom(*a): raise ValueError('bad .debug_frame')
            LY._debug_parts = boom; dn = LY.detail(p)['detail']
        finally: LY._debug_parts = keep_dp
        assert dn['dbg'] is None and dn['funcs'] == dt['funcs'] and dn['glue'] == dt['glue'] and LY.detail(p)['detail']['dbg'] == dt['dbg']
        assert LY._glue_sums(dt) == {'.text': 4, '.symtab': 32}
    finally: shutil.rmtree(d, ignore_errors=True)
    # the apply path says it section by section, and says what kind of thing the edit is held to; `recoder variants` marks what is held outside the loaded image
    O = mk('o', dict(s=[88, 0, 40, 0, 0], r=[40, 0, 30, 0, 0]), 140); B = mk('b', dict(s=[80, 0, 30, 0, 0], r=[44, 0, 30, 0, 0]), 140); A = mk('a', dict(s=[84, 0, 36, 0, 0], r=[44, 0, 30, 0, 0]), 148)
    keep = cli._ORIG_LAYOUT.get('t?'); cli._ORIG_LAYOUT['t?'] = O
    try:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf): r = cli._layout_check('t?', dict(layout=B), dict(layout=A))
        assert r['held'][0] == '.text padding' and r['held_kind'] == 'follows' and r['held_where'] == 'loaded' and r['veneers'] == [0, 0, 0] and r['by_section'].startswith('.text +0 -> +8 B: padding +4 -> +8 AWAY, s code -8 -> -4; not altered +4 (r code +4)'), r['by_section']
        assert '\n    by section: .text +0 -> +8 B: padding +4 -> +8 AWAY' in buf.getvalue() and '\n    kind: every own part the edit alters ends closer to the original or as far as before; it is held only to what follows' in buf.getvalue(), buf.getvalue()
    finally:
        if keep is None: cli._ORIG_LAYOUT.pop('t?', None)
        else: cli._ORIG_LAYOUT['t?'] = keep
    lk = dict(rows=[], away=['size'], held=['f range lists'], changed=[], text='f range lists 72 -> 64 (original 80)', held_where='not loaded', held_kind='own', sha='a', base_sha='b', orig_sha='o', place={})
    assert V._link_tail(dict(link=lk))[0] == '   LINK AWAY (not loaded): f range lists 72 -> 64 (original 80)' and V._link_tail(dict(link=dict(lk, held_where='loaded', held_kind='follows')))[0] == '   LINK AWAY: f range lists 72 -> 64 (original 80) [what follows only: padding, alignment]'
    for fn in ('p_apply', 'p_apply_patch'): assert "by_section" in inspect.getsource(getattr(cli, fn)), fn
    for k in ('by_section', 'held_kind', 'veneers'): assert k in contracts.CONTRACTS['apply-patch'][2], k

def t2_status_says_where_the_bytes_differ_when_the_functions_do_not():
    """secdiff.py / `recoder status`: a unit whose functions all match and whose SHA-256 is not the original's - the sections
    whose bytes differ with the first difference and the symbol it lies in, the strings of `.rodata` in another order (the
    string that moved and the function that references it: a movw / movt pair with instructions between the two, a word
    of a literal pool), the stubs of the linker in another order, the build-id; one line in the default output (only for a
    unit with at most a few functions that do not match), every section under -v."""
    from .. import secdiff as SD, status as ST
    import struct
    def movw(rd, v): return struct.pack('<HH', 0xf240 | ((v >> 12) & 0xf) | (((v >> 11) & 1) << 10), (((v >> 8) & 7) << 12) | (rd << 8) | (v & 0xff))
    def movt(rd, v): return struct.pack('<HH', 0xf2c0 | ((v >> 12) & 0xf) | (((v >> 11) & 1) << 10), (((v >> 8) & 7) << 12) | (rd << 8) | (v & 0xff))
    def build(path, order, stubs, bid, extra=b''):
        strs = {'A': b'first message\n\0', 'B': b'second message %d\n\0', 'C': b'third\0', 'D': b'not yet\n\0'}
        ro = b''; at = {}
        for k in order: at[k] = 0x20000 + len(ro); ro += strs[k]
        ro += bytes((-len(ro)) % 4) + extra
        # f (0x10000): movw / movt of "D" with an instruction between the two; g (0x10020): the address of "B" in a literal pool
        at.setdefault('D', at['A'])
        f = movw(0, at['D'] & 0xffff) + b'\x00\xbf' + movt(0, at['D'] >> 16) + bytes(22); g = bytes(12) + struct.pack('<I', at['B']) + bytes(16)
        text = f + g + bytes(16)
        syms = [('f', 0x10001, 32, 2, '.text'), ('g', 0x10021, 32, 2, '.text')] + [(n, 0x10041 + 8 * i, 8, 2, '.text') for i, n in enumerate(stubs)]
        note = struct.pack('<III', 4, 20, 3) + b'GNU\0' + bid
        return _mini_elf(path, [('.note.gnu.build-id', 7, 2, 0xff00, note, 4), ('.text', 1, 6, 0x10000, text, 4), ('.rodata', 1, 2, 0x20000, ro, 4)], syms)
    d = _tmp('t2_')
    try:
        o = build(d + '/o.elf', 'ABCD', ['__alpha_from_thumb', '__beta_from_thumb'], bytes(range(20)))
        r = build(d + '/r.elf', 'ABDC', ['__beta_from_thumb', '__alpha_from_thumb'], bytes(range(1, 21)))
        x = SD.diff(o, r); by = {s['name']: s for s in x['secs']}
        assert sorted(by) == ['.note.gnu.build-id', '.rodata', '.strtab', '.symtab', '.text'] and by['.text']['kind'] == 'code' and by['.rodata']['kind'] == 'data' and by['.symtab']['kind'] == 'symbols', sorted(by)
        assert by['.text']['syms'] == [['f', 1]] and by['.text']['first'] == 2 and by['.text']['addr'] == 0x10002 and by['.text']['runs'] == 1 and by['.note.gnu.build-id']['differ'] == 20, by['.text']      # (the low half of the address in f's movw; g's pool word names "B", which did not move)
        st = x['strings']; assert st['same_set'] and st['n'] == 4 and st['nmoved'] == 1 and (st['moved'][0]['s'], st['moved'][0]['by'], st['moved'][0]['refs']) in (('not yet\n', -1, ['f']), ('third', 1, [])), st['moved']
        assert x['stubs'] == dict(orig=['__alpha_from_thumb', '__beta_from_thumb'], rebuilt=['__beta_from_thumb', '__alpha_from_thumb'], same_set=True, same_order=False, n=[2, 2]) and x['buildid'][0] == bytes(range(20)).hex() and not x['buildid_only'] and x['headers'] == 0
        s = SD.summary(x)
        assert s.startswith('bytes differ in .text 1 B (1 stretch, first at +0x2 = 0x10002; in f 1), .rodata ') and '.rodata: the same strings in another order - 1 moved ("not yet\\n" -1, referenced by f)' in s and 'stubs of the linker in another order: __beta_from_thumb __alpha_from_thumb (original: __alpha_from_thumb __beta_from_thumb)' in s and s.endswith('build-id differs (a digest of the link: it follows every other difference)'), s
        L = SD.lines(x); assert any(l.startswith('.rodata strings    the same 4 strings, 1 at another place') for l in L) and any('"not yet\\n" -1  at 0x20022  referenced by f' in l for l in L) and any(l.startswith('linker stubs       rebuild : __beta_from_thumb __alpha_from_thumb') for l in L) and L[-1].startswith('build-id           0102'), L
        # the references: a literal pool word and a movw / movt pair
        from elftools.elf.elffile import ELFFile
        with open(r, 'rb') as fh: rf = SD.refs_to(ELFFile(fh), [0x2000f, 0x20022, 0x20000])
        assert rf == {0x2000f: ['g'], 0x20022: ['f'], 0x20000: []}, rf
        # nothing but the build-id; the same file; another set of strings; a section of another size
        b2 = build(d + '/b.elf', 'ABCD', ['__alpha_from_thumb', '__beta_from_thumb'], bytes(20)); y = SD.diff(o, b2)
        assert [s_['name'] for s_ in y['secs']] == ['.note.gnu.build-id'] and y['buildid_only'] and y['strings'] is None and y['stubs']['same_order'] and 'build-id differs and nothing else does' in SD.summary(y)
        assert SD.diff(o, o)['secs'] == [] and SD.summary(SD.diff(o, o)) == 'no section differs' and SD.diff(o, d) is None and SD.summary(None) == ''
        z = SD.diff(o, build(d + '/z.elf', 'ABC', ['__alpha_from_thumb'], bytes(range(20)), extra=b'other one\0'))
        assert not z['strings']['same_set'] and z['strings']['n_only'] == [1, 1] and z['strings']['only_orig'] == ['not yet\n'] and not z['stubs']['same_set'] and 'other stubs of the linker: 1 (original 2)' in SD.summary(z) and '.rodata: other strings - 1 only in the original ("not yet\\n"), 1 only in the rebuild ("other one")' in SD.summary(z), SD.summary(z)
        w = SD.diff(o, build(d + '/w.elf', 'ABCD', ['__alpha_from_thumb', '__beta_from_thumb'], bytes(range(20)), extra=bytes(8)))
        assert SD.summary(w).startswith('sections of another size: .rodata +8') and next(s_ for s_ in w['secs'] if s_['name'] == '.rodata')['runs'] is None
        assert SD.strings_of(b'ab\0abcd\0\x01bcde\0tail', 0x100) == [(0x103, 'abcd')] and SD.string_order([(0, 'a'), (1, 'b'), (2, 'a')], [(0, 'a'), (1, 'b'), (2, 'a')]) is None and SD._bytes_diff(b'abcdef', b'abXdeY12') == (2, 2, [2, 5], 2)
        # `recoder status`: the line of the default output - for a unit with (nearly) every function at match -, the lines under -v, the JSON key
        row = lambda bad, sha_ok=0, why=x: ('u', 'unit.lib', False, dict(built=1, sha_ok=sha_ok, total=dict(match=9, diff=bad, align=0, missing=0, renum=0), link=dict(why=why) if why else {}), None, '')
        wl = ST.why_lines([row(0), row(2), row(ST.WHY_FEW + 1), row(0, 1), row(0, 0, None)])
        assert len(wl) == 2 and wl[0].startswith('  unit.lib             every function matches, sha256 differs - bytes differ in .text 1 B') and wl[1].startswith('  unit.lib             2 function(s) do not match, sha256 differs - '), wl
        lk = dict(sha='a' * 64, orig_sha='b' * 64, identical=False, rows=[], why=x); ll = ST.link_lines([('u', 'unit.lib', False, dict(link=lk), None, '')])
        assert any('bytes that differ, section by section' in l for l in ll) and any('.rodata strings    the same 4 strings' in l for l in ll), ll
    finally: shutil.rmtree(d, ignore_errors=True)
    src = inspect.getsource(cli.p_status); assert 'status.why_lines(rows) if not a.v' in src and 'why=status.why_lines(' in src and "out['why'] = w" in inspect.getsource(ST.link_info)
    for k in ('why[]', 'link.why{secs'): assert k in contracts.CONTRACTS['status'][2], k

def t3_variants_only_patterns_tsv_and_scope_figures_that_compare():
    """`recoder variants`: --only takes several names, several times, and patterns (pick_only), and --list takes it too; --tsv prints
    the same columns on every line (a function that matches has its d, bt and sizes too); a scope tree whose call sites come to
    differ loses its extent count - the sum falls and nothing got better: read as worse (search.scopes_delta: the tree first, the
    extents only between trees with as many entries there), and said in the cell and behind `scopes -N`. The same rule the other
    way round: a tree whose call sites come to agree gets its extents compared for the first time - the sum rises (2 -> 4) and
    the function is closer, where the sum alone called it worse; the apply path marks it (`shown`)."""
    from .. import variants as V
    names = ['num_a', 'num_b', 'g1x', 'g2y', 'g3z', 'plain', 'a[1]']
    assert V.pick_only(None, names) is None and V.pick_only([], names) is None and V.pick_only('g1x', names) == ['g1x'] and V.pick_only(['plain,num_a'], names) == ['num_a', 'plain']
    assert V.pick_only(['num_*', 'g[12]?'], names) == ['num_a', 'num_b', 'g1x', 'g2y'] and V.pick_only(['a[1]'], names) == ['a[1]'] and V.pick_only(['*'], names) == names          # (a name that holds a bracket is the name)
    assert V.pick_only(['nosuch', 'zz*', 'g3z'], names) == ['g3z', 'nosuch', 'zz*'] and V.pick_only(['T', 'g1x'], names, taken=['T']) == ['g1x', 'T']                                # (what fits nothing is kept: the run says which names there are)
    a = cli.build_parser().parse_args(['variants', 't', 's.py', '--only', 'a,b', '--only', 'c*', '--tsv', '--list']); assert a.only == 'a,b,c*' and a.tsv and a.list
    # --tsv
    tn = next(iter(core.TARGETS)); cell = lambda st, d=None, bt=None, o=100, r=100, rows=0, sc=0: dict(state=st, d=d, bt=bt, osize=o, rsize=r, rows=rows, scopes=sc)
    res = dict(target=tn, watched=['f', 'g'], base=dict(cu={'a': [3, 4]}, funcs=dict(f=cell('DIFF', 12, 3, 100, 96), g=cell('MATCH')), num=0),
               variants=[dict(name='v1', judge='match', cu={'a': [4, 4]}, dcu=1, funcs=dict(f=cell('MATCH'), g=cell('MATCH', rows=2)), num=0, drows=2, dline=0, dscopes=0, link=dict(identical=False, changed=[], sha='ab' * 32)),
                         dict(name='v2', judge='worse', cu={'a': [3, 4]}, dcu=0, funcs=dict(f=cell('DIFF', 14, 3, 100, 104), g=None), num=1, drows=0, dline=0, link=dict(error='x')),
                         dict(name='v3', judge='bad', why='edit 1: the text\tis not in a.c'), dict(name='v4', judge='same', same_as='v1', cu={'a': [4, 4]}, dcu=1, funcs=dict(f=cell('MATCH'), g=cell('MATCH')), link_away=['.text'], link=dict(changed=['.text'], sha='cd' * 32))])
    T = [l.split('\t') for l in V.tsv(res)]
    assert T[0] == list(V.TSV) and all(len(l) == len(V.TSV) for l in T) and len(T) == 1 + 2 + 2 + 2 + 1 + 2, [len(l) for l in T]
    assert T[1][:13] == ['(base)', 'base', '-', '3/4', '-', 'f', 'DIFF', '12', '3', '100', '96', '0', '0'] and T[2][5:11] == ['g', 'MATCH', '0', '0', '100', '100'] and T[3][:9] == ['v1', 'match', '-', '4/4', '1', 'f', 'MATCH', '0', '0'] and T[3][-3:] == ['=', 'ab' * 32, '-']
    assert T[6][5:8] == ['g', '(gone)', '-'] and T[5][-3] == 'error' and T[7][:2] == ['v3', 'bad'] and T[7][-1] == 'edit 1: the text is not in a.c' and T[8][2] == 'v1' and T[8][-3] == 'AWAY', T[5:]
    # the scope figures: [calls, blocks, extents, decls, kinds, digest] per function
    b = dict(scopes={'f': [0, 0, 5, 0, ['extent'], 'x1'], 'g': [2, 0, 0, 0, ['order'], 'x2'], 'h': [1, 0, 0, 0, ['line'], 'x3']}, funcs={'f': 1, 'g': 1, 'h': 1, 'k': 1})
    r = dict(scopes={'f': [2, 0, 0, 0, ['order'], 'y1'], 'g': [0, 0, 4, 0, ['extent'], 'y2'], 'h': [1, 0, 0, 0, ['line'], 'y3'], 'k': [0, 0, 1, 0, ['extent'], 'y4']}, funcs={'f': 1, 'g': 1, 'h': 1, 'k': 1})
    sd = search.scopes_delta(b, r)
    assert sd['worse'] == [('f', 5, 2, ['order']), ('k', 0, 1, ['extent'])] and sd['closer'] == [('g', 2, 4, ['extent'])] and sd['moved'] == ['h'] and sd['blind'] == [('f', 5)] and search.scopes_blind(b, r) == [('f', 5)], sd      # before: f (5 -> 2) counted as closer, g (2 -> 4) as worse
    assert search.scope_tree([2, 1, 7, 3, [], '']) == 6 and search.scope_tree(None) == 0 and search.scopes_delta(b, b)['worse'] == [] and search.scopes_delta({}, r)['known'] is False
    c = dict(cell('MATCH', sc=2), scope_tree=[2, 0]); cb = dict(cell('MATCH', sc=5), scope_tree=[0, 5])      # (scope_tree: [entries of the tree itself that differ, extents that differ] - kept in the cell)
    assert V._fmt_cell(c, cb) == 'MATCH scopes 2 [call sites / blocks differ now: its extents are not compared any more (the baseline: extents 5) - not fewer]' and V._fmt_cell(cb) == 'MATCH scopes 5' and V._scope_blind(cb, c) == '' and V._scope_blind(c, None) == ''
    # both ways round, and the cases between: the tree first, the extents only between trees with as many entries there
    S2 = lambda x, y: search.scopes_delta(dict(scopes={'f': x} if x else {}, funcs={'f': 1}), dict(scopes={'f': y} if y else {}, funcs={'f': 1}))
    w, cl = (lambda x, y: [v[:3] for v in S2(x, y)['worse']]), (lambda x, y: [v[:3] for v in S2(x, y)['closer']])
    assert w([0, 0, 5, 0, [], 'a'], [1, 0, 0, 0, [], 'b']) == [('f', 5, 1)] and cl([1, 0, 0, 0, [], 'a'], [0, 0, 5, 0, [], 'b']) == [('f', 1, 5)]      # a call site comes to differ / to agree: farther with fewer entries, closer with more
    assert w([1, 0, 0, 0, [], 'a'], [1, 1, 0, 0, [], 'b']) == [('f', 1, 2)] and cl([1, 1, 0, 0, [], 'a'], [1, 0, 0, 0, [], 'b']) == [('f', 2, 1)]      # the tree by itself
    assert w([0, 0, 2, 0, [], 'a'], [0, 0, 3, 0, [], 'b']) == [('f', 2, 3)] and cl([0, 0, 3, 0, [], 'a'], [0, 0, 2, 0, [], 'b']) == [('f', 3, 2)]      # the trees agree: the extents decide
    assert w(None, [0, 0, 1, 0, [], 'b']) == [('f', 0, 1)] and cl([0, 0, 0, 1, [], 'a'], None) == [('f', 1, 0)] and S2([1, 0, 0, 0, [], 'a'], [0, 0, 5, 0, [], 'b'])['shown'] == [('f', 5)] and sd['shown'] == [('g', 4)], sd['shown']
    st = search.scopes_state(dict(rows={'c': b}), dict(rows={'c': dict(r, scoped={})}))                           # the apply path: the closer one is marked - its count rose
    assert [(x['func'], x['before'], x['after'], x.get('shown')) for x in st['closer']] == [('g', 2, 4, 4)] and [x['func'] for x in st['worse']] == ['f', 'k'] and all('shown' not in x for x in st['worse'])
    import io, contextlib
    keep = search.scopes_state; buf = io.StringIO()
    try:
        search.scopes_state = lambda b_, v_: st
        with contextlib.redirect_stdout(buf): sc = cli._scopes_changed(tn, {}, {})
    finally: search.scopes_state = keep
    assert 'debug scopes closer to the original in 1 function(s): g 2 -> 4 (its call sites / blocks agree now: 4 extent(s) are compared that were not)' in buf.getvalue() and sc['closer'][0]['shown'] == 4 and 'warning: the debug scopes of 2 function(s) end farther' in buf.getvalue(), buf.getvalue()
    # what the table says behind `scopes -N` of a variant whose count fell by extents that are not compared any more; the cell of a compiled function keeps the tree apart from the extents
    R0 = lambda sc: dict(funcs={'f': [100, 100, 'MATCH'], 'g': [100, 96, 'DIFF']}, fdiff={'g': [0, 0, 3, 3, 0, 0]}, scopes={'f': sc}, scoped={'f': ['call moved x']})
    cb_, cv_ = V._cell(R0([0, 0, 5, 0, ['extent'], 'x1']), 'f'), V._cell(R0([2, 0, 0, 0, ['order'], 'y1']), 'f'); cg = V._cell(R0(None), 'g')
    assert (cb_['scopes'], cb_['scope_tree'], cv_['scopes'], cv_['scope_tree'], cg['scope_tree']) == (5, [0, 5], 2, [2, 0], [0, 0]), (cb_, cv_)
    resT = dict(target=tn, cus=['a'], watched=['f', 'g'], base=dict(cu={'a': [1, 2]}, funcs=dict(f=cb_, g=cg)), counts={'rows-only': 1}, jobs=2,
                variants=[dict(name='v1', judge='rows-only', cu={'a': [1, 2]}, dcu=0, funcs=dict(f=cv_, g=dict(cg)), drows=0, dline=0, dscopes=-3, scopes_blind=[['f', 5]], scopechg=['f'], other=[])])
    line = next(l for l in V.table(resT) if l.lstrip().startswith('v1 '))
    assert '   scopes -3 [no gain: the call sites / blocks of f differ now, so 5 extent(s) are not compared any more] (debug scopes changed in f)' in line and 'f MATCH scopes 2 [call sites / blocks differ now: its extents are not compared any more (the baseline: extents 5) - not fewer]' in line, line
    # --only / --tsv / --rows-all through the command: what the run is given, and what is printed (the compiles stubbed)
    d = _tmp('t3_'); keep = (V.run, V.read_sources, V.table, V.tsv)
    try:
        open(d + '/s.py', 'w').write("FILE = 'a.c'\nVARIANTS = {'num_a': [('x', 'y')], 'num_b': [('x', 'z')], 'plain': [('x', 'w')]}\n")
        got = {}; res0 = lambda: dict(resT, variants=[dict(v) for v in resT['variants']])
        def run_(t, spec, **kw): got.update(kw, names=[v[0] for v in spec['variants']]); return res0()
        V.run = run_; V.read_sources = lambda t: {'a.c.src': 'int x;\n'}; seen = {}
        V.table = lambda res, sort=False, quiet=False, rows=False: seen.update(table=dict(rows=rows, rows_all=res.get('rows_all'))) or ['TABLE']
        V.tsv = lambda res: seen.update(tsv=True) or ['TSV']
        P = cli.build_parser()
        def call(*args):
            b_ = io.StringIO()
            with contextlib.redirect_stdout(b_), contextlib.redirect_stderr(io.StringIO()): r_ = cli.p_variants(P.parse_args(['variants', tn, d + '/s.py'] + list(args)))
            return r_, b_.getvalue()
        r_, txt = call('--only', 'num_*', '--only', 'plain', '--tsv'); assert got['only'] == ['num_a', 'num_b', 'plain'] and got['names'] == ['num_a', 'num_b', 'plain'] and txt == 'TSV\n' and 'table' not in seen, (got, txt, seen)
        seen.clear(); r_, txt = call('--only', 'num_b'); assert got['only'] == ['num_b'] and txt == 'TABLE\n' and seen == dict(table=dict(rows=False, rows_all=None)), (got, seen)
        seen.clear(); r_, txt = call('--rows-all'); assert got['only'] is None and seen == dict(table=dict(rows=True, rows_all=True)) and r_['rows_all'] is True, seen      # (--rows-all: the rows of every function, below every variant)
        r_, txt = call('--list', '--only', 'num_*'); assert [x['name'] for x in r_['listed']] == ['num_a', 'num_b'] and '2 variant(s) of 3 (--only)' in txt and 'plain' not in txt, txt      # (--list takes --only as a run does)
    finally: V.run, V.read_sources, V.table, V.tsv = keep; shutil.rmtree(d, ignore_errors=True)
    for k in ('--tsv', 'scopes_blind'): assert k in contracts.CONTRACTS['variants'][2], k

def t4_wait_refuses_stray_words_status_exit_codes_short_help_and_brief():
    """`recoder wait x7.py` - a word that names no recoder command and that no running one carries - is an error with the usage
    (exit code 2), not "nothing to wait for"; a project can refuse every word; a --pid that is gone counts as ended.
    `recoder status --lenient`: a warning that is only a size of the linked file is no failure. `recoder help [command]`: the
    short help. --brief / RECODER_BRIEF: no Evidence / Limitations lines, no legends."""
    from .. import status as ST
    import io, contextlib
    P = cli.build_parser(); keep = (cli.recoder_procs, cli.wait_limit, os.environ.get('RECODER_WAIT_WORDS'), os.environ.get('RECODER_BRIEF'), os.environ.get('RECODER_WAIT_MINE'))
    def wait(*args):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf): r = cli.p_wait(P.parse_args(['wait', '--interval', '0.2'] + list(args)))
        return r, buf.getvalue()
    try:
        os.environ.pop('RECODER_WAIT_WORDS', None); os.environ['RECODER_WAIT_MINE'] = '0'; cli.wait_limit = lambda: 0
        cli.recoder_procs = lambda root='/proc': []
        r, t = wait('x7.py'); assert r['_exit'] == 2 and r['words'] == ['x7.py'] and t.startswith('recoder wait: `x7.py` names no recoder command, and no running recoder command has it in its arguments') and t.rstrip().split('\n')[-1] == cli.WAIT_USAGE, t
        r, t = wait('12345'); assert r['_exit'] == 2 and 'a process is named with --pid: recoder wait --pid 12345' in t, t
        r, t = wait('status', 'demo'); assert '_exit' not in r and r['ended'] == [] and t.startswith('nothing to wait for: no running recoder command has `status demo` in its arguments'), t      # (a recoder command by its name: as before, and said)
        tn = next(iter(core.TARGETS)); un = next((u['name'] for u in getattr(core.C, 'units', ()) or ()), None)       # a target / a build unit of the configuration by its name, nothing running: as before too (exit 0) - only a word that means nothing is refused
        for w in [tn, tn.upper()] + ([un] if un else []):
            if core.target_key(w) is None and core.unit_key(w) is None: continue                    # (a name that fits several is none of them)
            r, t = wait(w); assert '_exit' not in r and r['ended'] == [] and t.startswith('nothing to wait for: no running recoder command has `%s` in its arguments' % w), (w, r, t)
        r, t = wait(tn + '.no-such-file.py'); assert r['_exit'] == 2 and 'a command, a target or a build unit by its name' in t, t
        gone = 2 ** 22 + 12345; r, t = wait('--pid', str(gone)); assert '_exit' not in r and r['ended'] == [] and r['gone'] == [gone] and 'not running (ended already, or no such process): %d' % gone in t and 'nothing to wait for - ended already: %d' % gone in t, t
        os.environ['RECODER_WAIT_WORDS'] = '0'                                                      # the project takes no words
        r, t = wait('status'); assert r['_exit'] == 2 and 'WORD arguments (`status`) are switched off here' in t and cli.WAIT_USAGE in t and not cli.wait_words(), t
        r, t = wait('--pid', str(gone)); assert '_exit' not in r                                    # (numbers are taken as ever)
        os.environ['RECODER_WAIT_WORDS'] = '1'; assert cli.wait_words()
        cli.recoder_procs = lambda root='/proc': [dict(pid=gone, ppid=1, cmd='crossport', args=['crossport', '--to', 'x7.py'], since=0, worker=False, session='')]
        r, t = wait('x7.py', '--timeout', '0.3'); assert r['_exit'] == 3 and r['left'] == [gone] and t.startswith('waiting for %d  recoder crossport --to x7.py' % gone), t      # (a word a running recoder command carries: waited for)
    finally:
        cli.recoder_procs, cli.wait_limit = keep[:2]
        for k, v in (('RECODER_WAIT_WORDS', keep[2]), ('RECODER_BRIEF', keep[3]), ('RECODER_WAIT_MINE', keep[4])):
            if v is None: os.environ.pop(k, None)
            else: os.environ[k] = v
    for k in ('0 / 2 (WORD arguments', 'error + words[]'): assert k in ' '.join(contracts.CONTRACTS['wait'][2:]), k
    # status: soft warnings and failures
    assert ST.soft('link layout: size 5 → 9, further from the original (4)') and not ST.soft('match 10 → 9') and not ST.soft('SHA equal -> different') and not ST.soft('--no-build: the build copy is not of the current sources')
    src = inspect.getsource(cli.p_status); assert "res['failures'] = len(hard)" in src and 'if lenient and not hard:' in src and "res['_exit'] = 2" in src and 'RECODER_STATUS_LENIENT' in src
    a = P.parse_args(['status', 'x', '--lenient', '--brief']); assert a.lenient and a.brief and not P.parse_args(['status']).lenient
    assert '--lenient' in contracts.CONTRACTS['status'][3] and 'failures' in contracts.CONTRACTS['status'][2]
    # the short help
    L = cli.short_help(); names = [l.split()[0] for l in L[1:]]; assert 'status' in names and 'help' in names and all(len(l) < 170 for l in L[1:]) and len('\n'.join(L)) < 4000, max(len(l) for l in L)
    H = cli.short_help('wait'); assert H[0] == 'recoder wait: wait until processes have ended' and H[1].startswith('usage: recoder wait [-h]') and any(l.split()[:2] == ['--pid', 'PID'] for l in H) and H[-2].startswith('exit codes: 0 / 2 (WORD arguments') and len('\n'.join(H)) < 2500, H
    assert len('\n'.join(cli.short_help('apply-patch'))) < 0.45 * len(P._subparsers._group_actions[0].choices['apply-patch'].format_help())                  # (the whole text is several times as long)
    try: cli.short_help('nosuch'); raise AssertionError('an unknown command was described')
    except SystemExit as e: assert 'no command nosuch' in str(e)
    assert cli._first_sentence('WORD / --any: only the commands of this session - those whose environment has it') == 'WORD / --any: only the commands of this session' and cli._first_sentence('wait for this process (repeatable; any process)') == 'wait for this process (repeatable; any process)'
    assert cli._first_sentence('a ' * 100, 40).endswith(' ...') and 'help' in cli.NOCFG and 'help' in contracts.CONTRACTS
    # --brief
    try:
        os.environ.pop('RECODER_BRIEF', None); assert not report.brief()
        row = ('u', 'unit.lib', False, dict(built=1, sha_ok=0, total=dict(match=9, diff=0, align=0, missing=0, renum=0, foreign=0, extra=0, dies=1, scopes=dict(calls=[1, 2], blocks=[0, 0], extents=[0, 0], decls=[0, 0])), cu={}), None, '')
        full = ST.table([row]); os.environ['RECODER_BRIEF'] = '1'; short = ST.table([row])
        assert report.brief() and '(calls F/N:' in full and '(dies:' in full and '(calls F/N:' not in short and short == '\n'.join(full.split('\n')[:2]), short
        os.environ['RECODER_BRIEF'] = '0'; assert not report.brief()
    finally:
        if keep[3] is None: os.environ.pop('RECODER_BRIEF', None)
        else: os.environ['RECODER_BRIEF'] = keep[3]
    src = inspect.getsource(cli.main); assert "os.environ['RECODER_BRIEF'] = '1'" in src and 'report.brief()' in src

def t5_directive_at_the_pin_dump_twice_save_temps_and_clone_numbers():
    """Smaller repairs: a pin whose text is the `#line` that ends a renumbered stretch is no drift (it was warned about);
    `variants --dump` given twice adds up; `-save-temps=obj` is handed to the compiler as `-save-temps` and the files moved next
    to the object (GCC 4.6 looked for its dump files in out/out/ and the compile failed); a clone is found by the name the
    source has for it; the callers an inlined function is run through."""
    from ..toolchain import base as TB
    def drift(text):
        L = text.split('\n'); return srctext.line_drift(L, srctext.LineMap('m.c', 'm.c.src', L, linepad.linemap('pad', text)))
    head = 'int a(void)\n{\n@3\n\treturn 1;\n#line 30\n\tx();\n\ty();\n@9\n'
    assert drift(head + '#line 10\n\tz();\n}\n') == [] and drift(head + '\n/* note */\n#line 12\n\tz();\n}\n') == []                      # the stretch is ended at the pin (by the pinned line itself, or behind blank lines / a comment)
    d = drift(head + '\tz();\n#line 11\n}\n'); assert len(d) == 1 and (d[0]['text'], d[0]['pin'], d[0]['off']) == ('#line 30', 9, 25), d   # still told: code stands on the pinned line
    # --dump twice
    a = cli.parse_command(['variants', 't', 's.py', '--dump', '-fdump-rtl-expand', '--dump=-dA -save-temps=obj', '--only', 'a,b', '--only', 'c*'])[1]; assert a.dump == '-fdump-rtl-expand -dA -save-temps=obj' and a.only == 'a,b,c*', (a.dump, a.only)      # (before: the last --dump alone)
    assert cli.parse_command(['variants', 't', 's.py', '--dump='])[1].dump == '' and cli.parse_command(['variants', 't', 's.py'])[1].dump is None and cli.parse_command(['variants', 't', 's.py'])[1].only is None
    # -save-temps
    assert TB.save_temps('-dA -save-temps=obj -fdump-rtl-expand') == ('-dA -save-temps -fdump-rtl-expand', True) and TB.save_temps('-save-temps') == ('-save-temps', True) and TB.save_temps('-dA') == ('-dA', False) and TB.save_temps('') == ('', False)
    class Fake(TB.Toolchain):
        kind = 'local'
        def run(self, T, w, cmd):
            self.cmds.append(cmd); open(w + '/out/a.o', 'w').write('o')
            if '-save-temps' in cmd.split(): open(w + '/a.s', 'w').write('s'); open(w + '/a.i', 'w').write('i')
            return subprocess.CompletedProcess(cmd, 0, '', '')
    w = _tmp('t5_')
    try:
        os.makedirs(w + '/d'); open(w + '/d/a.c', 'w').write('int f;\n'); open(w + '/old.s', 'w').write('a source of the target')
        tc = Fake('fake', 'cc', 'c++'); tc.cmds = []; T = dict(cus={'a': 'd/a.c'})
        o, e = tc.compile(T, w, 'a', '-save-temps=obj -fdump-rtl-expand')
        assert o == w + '/out/a.o' and e is None and '-save-temps=obj' not in tc.cmds[0] and ' -save-temps ' in tc.cmds[0] and sorted(os.listdir(w + '/out')) == ['a.i', 'a.o', 'a.s'] and not os.path.exists(w + '/a.s') and os.path.exists(w + '/old.s'), (tc.cmds, os.listdir(w + '/out'))
        o, e = tc.compile(T, w, 'a', '-dA'); assert ' -dA ' in tc.cmds[1] and sorted(os.listdir(w + '/out')) == ['a.i', 'a.o', 'a.s']
    finally: shutil.rmtree(w, ignore_errors=True)
    # a clone by the name the source has for it (checked: `why` / `cmp` find it with and without its number; another number is left as asked)
    syms = ['_ZL5writejPPcPv.part.21', '_ZL5writejPPcPv', 'main', 'g.constprop.3']
    N = lambda n: cli._cmp_names('x', syms, [n]); assert N('write.part.21') == ['_ZL5writejPPcPv.part.21'] and N('write.part') == ['_ZL5writejPPcPv.part.21'] and N('g.constprop') == ['g.constprop'] and N('write.part.22') == ['write.part.22']
    # the callers of an inlined function, from the debug information: `inl` is inlined into f and g, h.part.0 holds a call inlined two deep
    import struct
    d = _tmp('t5e_')
    try:
        ab = bytes([1, 0x11, 1, 3, 8, 0, 0,  2, 0x2e, 0, 3, 8, 0x20, 0x0b, 0, 0,  3, 0x2e, 1, 3, 8, 0x11, 1, 0x12, 1, 0, 0,  4, 0x1d, 1, 0x31, 0x13, 0, 0,  5, 0x1d, 0, 0x31, 0x13, 0, 0,  0])
        body = struct.pack('<HIB', 2, 0, 4) + bytes([1]) + b'a.c\0'; off = lambda: 4 + len(body)
        o_inl = off(); body += bytes([2]) + b'inl\0' + bytes([1]); o_mid = off(); body += bytes([2]) + b'mid\0' + bytes([1])
        sub = lambda n, lo, hi, kids: bytes([3]) + n + b'\0' + struct.pack('<II', lo, hi) + kids + b'\0'
        body += sub(b'f', 0x8000, 0x8010, bytes([5]) + struct.pack('<I', o_inl)) + sub(b'g', 0x8010, 0x8020, bytes([5]) + struct.pack('<I', o_inl) + bytes([5]) + struct.pack('<I', o_mid))
        body += sub(b'h', 0x8020, 0x8030, bytes([4]) + struct.pack('<I', o_mid) + bytes([5]) + struct.pack('<I', o_inl) + b'\0') + sub(b'k', 0x8030, 0x8040, b'') + b'\0'
        p = _mini_elf(d + '/i.elf', [('.text', 1, 6, 0x8000, bytes(0x40), 4), ('.debug_abbrev', 1, 0, 0, ab, 1), ('.debug_info', 1, 0, 0, struct.pack('<I', len(body)) + body, 1)],
                      [('f', 0x8000, 0x10, 2, '.text'), ('g', 0x8011, 0x10, 2, '.text'), ('h.part.0', 0x8020, 0x10, 2, '.text'), ('k', 0x8030, 0x10, 2, '.text')])
        from .. import dies as DI
        assert DI.inlined_into(p, ['inl', 'mid', 'C::inl', 'nosuch']) == {'inl': ['f', 'g', 'h'], 'mid': ['g', 'h'], 'C::inl': ['f', 'g', 'h']}, DI.inlined_into(p, ['inl', 'mid', 'C::inl', 'nosuch'])
        assert DI.inlined_into(_mini_elf(d + '/n.elf', [('.text', 1, 6, 0x8000, bytes(8), 4)], [('f', 0x8000, 8, 2, '.text')]), ['inl']) == {}
        # apply-patch --exec: the function without code of its own is taken out, its callers are run and carry `via`
        keep = cli._exec_linked; ran = []
        def fake(t, path, funcs, worlds=None, J=None, tlimit=None):
            ran.append(list(funcs)); return dict(file=path, worlds=5, funcs=[dict(name=n, sym=n, verdict='no difference', worlds=5, same=5, differ=0, cut=0, weak=False) for n in funcs], differ=0, not_compared=0, not_run=0, text=['t'], error=None)
        try:
            cli._exec_linked = fake
            x = dict(funcs=[dict(name='inl', sym='inl', verdict='not run', worlds=0, same=0, differ=0, cut=0, weak=False, missing=True), dict(name='k', sym='k', verdict='no difference', worlds=5, same=5, differ=0, cut=0, weak=False)], differ=0, not_run=1, not_compared=0, text=[])
            c = cli._exec_callers('t', p, x); assert c == {'inl': ['f', 'g', 'h']} and ran == [['f', 'g', 'h']] and [(f['name'], f.get('via')) for f in x['funcs']] == [('k', None), ('f', 'inl'), ('g', 'inl'), ('h', 'inl')] and x['not_run'] == 0 and x['worlds'] == 5, (c, x)
            y = dict(funcs=[dict(name='k', sym='k', verdict='no difference', worlds=5, same=5, differ=0, cut=0, weak=False)], differ=0, not_run=0, not_compared=0, text=[]); assert cli._exec_callers('t', p, y) == {} and len(ran) == 1
            old = cli.EXEC_CALLERS; cli.EXEC_CALLERS = 2
            try:
                x = dict(funcs=[dict(name='inl', sym='inl', verdict='not run', worlds=0, same=0, differ=0, cut=0, weak=False, missing=True)], differ=0, not_run=1, not_compared=0, text=[])
                c = cli._exec_callers('t', p, x); assert c == {'inl': ['f', 'g', 'h'], '(not run)': ['h']} and ran[-1] == ['f', 'g'], c
            finally: cli.EXEC_CALLERS = old
        finally: cli._exec_linked = keep
    finally: shutil.rmtree(d, ignore_errors=True)
    assert '_exec_callers(t, v[' in inspect.getsource(cli._edit_exec) and 'missing=True' in inspect.getsource(cli._exec_linked)

def t6_build_files_of_a_target():
    """`build_files` of a target: the files outside its sources `apply-patch` may write (the build script) - read from the
    configuration (paths below the target directory only), found in an input as source files are (an edited copy by its name, a
    file of a directory, a file a diff names), kept apart from the sources (the key BUILD), refused with the key said when the
    configuration does not allow the script. (The whole path - builds, backup, revert - runs in the example project.)"""
    C2 = config.Config.__new__(config.Config); C2.originals = '/o'; C2.templates = {}
    S = lambda d, name=None: d
    T = config.Config._target(C2, 'x', dict(toolchain='tc', orig='a.elf', cus={'a': 'a.c'}, build_files=['build.sh', './link/cmd.txt']), S); assert T['build_files'] == ('build.sh', 'link/cmd.txt')
    assert config.Config._target(C2, 'x', dict(toolchain='tc', orig='a.elf', cus={'a': 'a.c'}), S)['build_files'] == () and config.Config._target(C2, 'x', dict(toolchain='tc', orig='a.elf', cus={'a': 'a.c'}, build_files='build.sh'), S)['build_files'] == ('build.sh',)
    for bad in ('../build.sh', '/etc/passwd', 'a/../../b'):
        try: config.Config._target(C2, 'x', dict(toolchain='tc', orig='a.elf', cus={'a': 'a.c'}, build_files=[bad]), S); raise AssertionError('a path outside the target directory was accepted: %s' % bad)
        except config.ConfigError as e: assert 'build_files' in str(e)
    assert cli._split_build({'a.c.src': 'A', cli.BUILD + 'build.sh': 'B'}) == ({'a.c.src': 'A'}, {'build.sh': 'B'}) and cli._split_build({}) == ({}, {})
    d = _tmp('t6_'); keep = (search.read_src, cli.build_files, cli._build_script_names, core.srcroot, search.SP)
    try:
        F0 = {'a.c.src': 'int a;\n', 'b.c.src': 'int b;\n'}; B0 = {'build.sh': 'cc -o x a.o b.o\n'}; allow = [True]
        search.read_src = lambda t, srcdir=None: dict(F0); cli.build_files = lambda t: dict(B0) if allow[0] else {}; cli._build_script_names = lambda t: {'build.sh'}; core.srcroot = lambda t, root=None: '/nowhere/src'; search.SP = d
        os.makedirs(d + '/e/dir'); open(d + '/e/build.sh', 'w').write('cc -o x b.o a.o\n'); open(d + '/e/dir/build.sh', 'w').write('cc -o x a.o b.o -lm\n'); open(d + '/e/dir/a.c.src', 'w').write('int a2;\n'); open(d + '/e/same.sh', 'w').write(B0['build.sh'])
        assert cli._manual_files('x', d + '/e/build.sh') == {cli.BUILD + 'build.sh': 'cc -o x b.o a.o\n'} and cli._manual_files('x', d + '/e/dir') == {'a.c.src': 'int a2;\n', cli.BUILD + 'build.sh': 'cc -o x a.o b.o -lm\n'}
        assert cli._manual_files('x', d + '/e/same.sh', 'build.sh') == {} and cli._manual_files('x', d + '/e/build.sh', 'x/build.sh') == {cli.BUILD + 'build.sh': 'cc -o x b.o a.o\n'}
        if shutil.which('patch'):
            open(d + '/e/p.patch', 'w').write('--- a/x/build.sh\n+++ b/x/build.sh\n@@ -1 +1 @@\n-cc -o x a.o b.o\n+cc -o x a.o b.o -lrt\n--- a/x/src/b.c.src\n+++ b/x/src/b.c.src\n@@ -1 +1 @@\n-int b;\n+int b2;\n')
            assert cli._manual_files('x', d + '/e/p.patch') == {'b.c.src': 'int b2;\n', cli.BUILD + 'build.sh': 'cc -o x a.o b.o -lrt\n'}
        import io, contextlib
        allow[0] = False; why = {}; buf = io.StringIO()                                               # the configuration does not name it: refused, with the key
        with contextlib.redirect_stdout(buf): r = cli._manual_files('x', d + '/e/build.sh', None, why)
        assert r is None and why == dict(reason='build-file-not-allowed', input='build.sh') and 'build_files = ["build.sh"] in [target.x] of recoder.toml' in buf.getvalue(), (why, buf.getvalue())
        if shutil.which('patch'):
            why = {}; buf = io.StringIO()
            open(d + '/e/q.patch', 'w').write('--- a/x/build.sh\n+++ b/x/build.sh\n@@ -1 +1 @@\n-cc -o x a.o b.o\n+cc -o x a.o b.o -lrt\n')
            with contextlib.redirect_stdout(buf): r = cli._manual_files('x', d + '/e/q.patch', None, why)
            assert r is None and why.get('reason') == 'build-file-not-allowed', (why, buf.getvalue())
    finally:
        search.read_src, cli.build_files, cli._build_script_names, core.srcroot, search.SP = keep; shutil.rmtree(d, ignore_errors=True)
    src = inspect.getsource(cli.p_apply_patch)
    for k in ('mods, bmods = _split_build(mods)', "'build-file-strict'", 'build=bmods', "shutil.copyfile(bak + '/' + f, core.tdir(t) + '/' + f)", "RL['build_files'] = sorted(bmods)"): assert k in src, k
    assert src.find("'build-file-strict'") < src.find('search.verify_copy(') and 'build=None' in inspect.getsource(search.verify_copy) and 'build-file-not-allowed' in contracts.CONTRACTS['apply-patch'][2]

def t7_a_build_that_does_not_compile_the_edit_is_told():
    """The apply path and the link check of `recoder variants` judge an edit by a full build in a copy. A build script that reads
    its sources from outside the directory it is run in (a path of the project written into a script it calls, a variable for the
    source directory that the build of the target does not set) builds the current sources twice: every figure is that of
    before - IDENTICAL, where the target is finished - and an edit that breaks a function passed every gate. Told now: the CUs
    the edit writes are compiled alone and held against the objects of the two full builds (search.seen_verdict, build_seen);
    a build that did not compile the edit is BUILD BLIND - nothing is judged, also in a dry run, and --force does not help.
    Where the check itself says nothing it says so: an edit of a header goes on through the CUs until it changes one (a bound,
    and a warning at it); an edit that leaves the code as it is and moves line rows is judged by the object as a whole
    (core.code_state obj); a CU that cannot be compiled alone, and an edit that changes no object, are `BUILD NOT CHECKED`
    in a line of their own and in the result. The cache key of a link check holds what the build is made with besides the
    sources (search.build_sig). Below a variant `--rows` names only the functions whose rows are not the baseline's."""
    from .. import variants as V
    import io, contextlib
    a0 = dict(a='A', b='B', c='C', d='D', e='E', f=None); a1 = dict(a='A', b='B2', c='C2', d='D2', e='E2', f='F2')
    cb = dict(a='A', b='B', c='C', d='D', e='Ex', f='F'); cv = dict(a='A', b='B2', c='C', d='Dy', e='Ex', f='F')
    assert search.seen_verdict(a0, a1, cb, cv) == dict(a='unchanged', b='seen', c='blind', d='other', e='suspect', f='unknown')
    assert search.seen_verdict(a0, a1, None, cv)['c'] == 'unknown' and search.seen_verdict({}, {}, cb, cv) == {} and 'code_all' in search.LINK_KEYS and 'obj_all' in search.LINK_KEYS
    # the code is the same (CU a): the object as a whole decides - alone current / alone edit / build before / build after
    ov = lambda *p: search.seen_verdict(a0, a1, cb, cv, tuple(dict(a=x) for x in p))['a']
    assert (ov('P', 'P2', 'P', 'P'), ov('P', 'P2', 'Q', 'Q'), ov('P', 'P2', 'P', 'P2'), ov('P', 'P2', 'Q', 'Q3'), ov('P', 'P', 'Q', 'Q'), ov('P', 'P2', None, 'P'), ov(None, 'P2', 'P', 'P')) == ('blind', 'suspect', 'seen', 'other', 'unchanged', 'unchanged', 'unchanged')
    assert search.seen_verdict(a0, a1, cb, cv, (dict(b='P'), dict(b='P2'), dict(b='P'), dict(b='P')))['b'] == 'seen'      # (where the code changes the code decides, as before)
    # build_seen: the CUs whose own source the edit writes, compiled alone (the compiles stubbed)
    tn = next(iter(core.TARGETS)); keep = (search.evaluate, core.base_dir, core.src_files, search.TARGETS)
    try:
        search.TARGETS = {tn: dict(core.TARGETS[tn], cus={'x': 'lib/x.c', 'y': 'lib/y.c', 'z': 'lib/z.c'})}; core.base_dir = lambda t: '/base'
        core.src_files = lambda t, srcdir=None: [('x.c.src', 'lib/x.c'), ('y.c.src', './lib/y.c'), ('h.h', 'lib/h.h'), ('z.c.src', 'lib/z.c')]; asked = []
        def ev(job): asked.append((job[1], bool(job[2]))); return 'h', dict(code=dict(all='%s%s' % (job[1], '+' if job[2] else '')))
        search.evaluate = ev
        b = dict(code_all=dict(x='x', y='y', z='z')); blind = dict(code_all=dict(x='x', y='y', z='z')); seen = dict(code_all=dict(x='x+', y='y', z='z'))
        S = search.build_seen(tn, {'x.c.src': 'edit'}, b, blind); assert S == dict(known=True, cus={'x': 'blind'}, blind=['x'], suspect=[], seen=[], via={'x': 'code'}, errors={}, tried=1, left=0, unjudged=None) and asked == [('x', False), ('x', True)], (S, asked)
        assert search.build_seen(tn, {'x.c.src': 'edit'}, b, seen)['seen'] == ['x'] and search.build_seen(tn, {'y.c.src': 'e'}, b, blind)['blind'] == ['y']
        assert sorted(search.build_seen(tn, {'h.h': 'edit'}, b, blind)['blind']) == ['x', 'y', 'z']                         # an edit of a header alone: the CUs of the target
        none = dict(known=False, cus={}, blind=[], suspect=[], seen=[], via={}, errors={}, tried=0, left=0, unjudged=None)
        assert search.build_seen(tn, {}, b, blind) == none and search.build_seen(tn, {'x.c.src': 'e'}, {}, blind) == dict(none, unjudged='no-digests')      # nothing edited: nothing to say / a result without digests: said
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf): S = cli._seen_check(tn, {'x.c.src': 'edit'}, b, blind)
        assert S['blind'] == ['x'] and S['text'].startswith('the full build in the copy did not compile the edit - CU x:') and buf.getvalue().startswith('! BUILD BLIND: the full build in the copy did not compile the edit') and '<VARIABLE> = "{root}"' in buf.getvalue(), buf.getvalue()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf): S = cli._seen_check(tn, {'x.c.src': 'edit'}, b, seen)
        assert not S['blind'] and S['text'] == '' and buf.getvalue() == ''
        b2 = dict(code_all=dict(x='other', y='y', z='z')); buf = io.StringIO()                                              # the two ways of compiling do not agree on the current sources: a warning, no verdict
        with contextlib.redirect_stdout(buf): S = cli._seen_check(tn, {'x.c.src': 'edit'}, b2, b2)
        assert S['suspect'] == ['x'] and not S['blind'] and buf.getvalue().startswith('warning: the object(s) of CU x did not change in the full build of the edit')
        # --- where the check judged nothing, it says so
        def check(mods, ev_, bb=None, vv=None, **kw):
            search.evaluate = ev_; buf = io.StringIO(); bb = bb or dict(code_all={c: c for c in cus6}); vv = vv or dict(code_all={c: c for c in cus6})
            with contextlib.redirect_stdout(buf): S = cli._seen_check(tn, mods, bb, vv) if not kw else search.build_seen(tn, mods, bb, vv, **kw)
            return S, buf.getvalue()
        cus6 = {c: 'lib/%s.c' % c for c in 'abcdef'}; search.TARGETS = {tn: dict(core.TARGETS[tn], cus=cus6)}
        core.src_files = lambda t, srcdir=None: [('%s.c.src' % c, 'lib/%s.c' % c) for c in 'abcdef'] + [('h.h', 'lib/h.h')]
        code = lambda f: (lambda job: ('h', dict(code=dict(all=job[1] + ('+' if (job[2] and f(job[1])) else '')))))
        # a header only the fifth and sixth CU read: before, the first four were compiled and the blind build passed without a word
        S, out = check({'h.h': 'x'}, code(lambda cu: cu in 'ef')); assert S['blind'] == ['e'] and S['tried'] == 5 and S['left'] == 1 and S['cus']['d'] == 'unchanged' and out.startswith('! BUILD BLIND:'), (S, out)
        S, out = check({'h.h': 'x'}, code(lambda cu: cu in 'ef'), wide=4); assert S['unjudged'] == 'limit' and (S['tried'], S['left'], S['known']) == (4, 2, False), S      # the bound: said
        keep_w = search.SEEN_WIDE
        try:
            search.SEEN_WIDE = 4; search.build_seen.__defaults__ = (search.SEEN_CUS, 4)
            S, out = check({'h.h': 'x'}, code(lambda cu: cu in 'ef'))
        finally: search.SEEN_WIDE = keep_w; search.build_seen.__defaults__ = (search.SEEN_CUS, keep_w)
        assert S['warning'].startswith('BUILD NOT CHECKED: whether the full build in the copy compiled the edit is not shown - compiled alone the edit changes nothing of the objects of the 4 CU(s) tried (a, b, c, d); 2 more CU(s) were not compiled') and out == 'warning: ' + S['warning'] + '\n', out
        S, out = check({'h.h': 'x', 'a.c.src': 'y'}, code(lambda cu: cu == 'f')); assert list(S['cus']) == list('abcdef') and S['blind'] == ['f'], S      # (a source file and a header: its own CU first, then on)
        S, out = check({'a.c.src': 'x'}, code(lambda cu: False)); assert list(S['cus']) == ['a'] and S['unjudged'] == 'unchanged' and 'changes nothing of the object(s) of CU a - not the code, not the line rows' in out, (S, out)      # (its own source file alone: no other CU reads it)
        # the CU cannot be compiled alone (the compiler says no / the compile raises): before `unknown`, and not a word
        S, out = check({'a.c.src': 'x'}, lambda job: ('h', dict(error='cc: a.c:3: error: expected `;`') if job[2] else dict(code=dict(all=job[1]))))
        assert S['unjudged'] == 'unknown' and S['cus'] == {'a': 'unknown'} and S['errors'] == {'a': 'the edit: cc: a.c:3: error: expected `;`'} and out.startswith('warning: BUILD NOT CHECKED: ') and 'CU a could not be compiled alone (a - the edit: cc: a.c:3: error: expected `;`)' in out, (S, out)
        def boom(job):
            if job[2]: raise RuntimeError('boom')
            return 'h', dict(code=dict(all=job[1]))
        S, out = check({'a.c.src': 'x'}, boom); assert S['unjudged'] == 'unknown' and "RuntimeError('boom')" in S['errors']['a'] and 'BUILD NOT CHECKED' in out and not S['blind'], (S, out)
        search.evaluate = boom; buf = io.StringIO(); keep_bs = search.build_seen                    # the check itself fails: said too
        try:
            search.build_seen = lambda *a_, **k_: 1 / 0
            with contextlib.redirect_stdout(buf): S = cli._seen_check(tn, {'a.c.src': 'x'}, {}, {})
        finally: search.build_seen = keep_bs
        assert S['unjudged'] == 'error' and 'the check failed (ZeroDivisionError' in buf.getvalue() and S['blind'] == []
        # the code stays, the line rows move: judged by the object as a whole
        objs = lambda f: (lambda job: ('h', dict(code=dict(all=job[1], obj=job[1] + ('~' if job[2] and f(job[1]) else '')))))
        full = lambda **o: dict(code_all={c: c for c in cus6}, obj_all=dict({c: c for c in cus6}, **o))
        S, out = check({'a.c.src': 'x'}, objs(lambda cu: True), full(), full()); assert S['blind'] == ['a'] and S['via'] == {'a': 'debug'} and 'the edit changes what its object carries besides the code (line rows, debug sections, the symbol table), and the object the build script made in the copy is that of the current sources, byte for byte' in out and out.startswith('! BUILD BLIND:'), (S, out)
        S, out = check({'a.c.src': 'x'}, objs(lambda cu: True), full(), full(a='a~')); assert S['seen'] == ['a'] and S['via'] == {'a': 'debug'} and out == '' and S['warning'] == '', (S, out)
        S, out = check({'a.c.src': 'x'}, objs(lambda cu: True), full(a='q'), full(a='q')); assert S['suspect'] == ['a'] and 'changes the object - its line rows, its debug sections; the code stays - when the CU is compiled alone' in out, (S, out)
        S, out = check({'a.c.src': 'x'}, objs(lambda cu: False), full(), full()); assert S['unjudged'] == 'unchanged' and 'BUILD NOT CHECKED' in out      # (nothing of the object changes: nothing a build could show)
        S, out = check({'h.h': 'x'}, objs(lambda cu: cu == 'f'), full(), full()); assert S['blind'] == ['f'] and S['tried'] == 6, S      # (a header that moves line rows of the last CU only)
        # --- the apply path stops at a blind build before any figure is read, also in a dry run (the builds stubbed; no gate behind it is asked, nothing is written)
        keep2 = (cli._manual_files, search.read_src, cli.build_files, search.verify_copy, search.lint_gate, search.backup, cli.resolve, search.combine)
        try:
            def never(*a_, **k_): raise AssertionError('asked behind a blind build')
            search.TARGETS = {tn: dict(core.TARGETS[tn], cus={'x': 'lib/x.c'})}; core.src_files = lambda t, srcdir=None: [('x.c.src', 'lib/x.c')]; search.evaluate = code(lambda cu: True)
            F0 = {'x.c.src': 'int f(void) { return 1; }\n'}; F1 = {'x.c.src': 'int f(void) { return 2; }\n'}; built = []
            cli._manual_files = lambda t, spec, as_=None, why=None: dict(F1); search.read_src = lambda t, srcdir=None: dict(F0); cli.build_files = lambda t: {}
            def vc(t, F=None, **kw): built.append(bool(F)); return dict(match=3, line=0, numgap=0, size=10, identical=True, code_all={'x': 'x'}, obj_all={'x': 'x'})
            search.verify_copy = vc; search.lint_gate = never; search.backup = never
            a = cli.build_parser().parse_args(['apply-patch', tn, '/nowhere/x.c.src', '--dry-run']); buf = io.StringIO()
            with contextlib.redirect_stdout(buf): r = cli.p_apply_patch(a)
            assert (r['applied'], r['reason'], r['_exit']) == (False, 'build-blind', 7) and r['build_seen']['blind'] == ['x'] and built == [False, True] and 'dry-run: not applied, and a real apply would be rejected: the full build in the copy did not compile the edit' in buf.getvalue(), (r, buf.getvalue())
            a = cli.build_parser().parse_args(['apply-patch', tn, '/nowhere/x.c.src', '--dry-run', '--force']); buf = io.StringIO()      # --force does not get past it
            with contextlib.redirect_stdout(buf): r = cli.p_apply_patch(a)
            assert r['reason'] == 'build-blind' and r['_exit'] == 7
            cli.resolve = lambda t, f: f; search.combine = lambda t, F, fn, names: dict(F1); buf = io.StringIO()                         # `apply` of a pattern variant: the same
            with contextlib.redirect_stdout(buf): r = cli.p_apply(cli.build_parser().parse_args(['apply', tn, 'f', 'v1']))
            assert (r['applied'], r['reason'], r['_exit']) == (False, 'build-blind', 7) and r['build_seen']['blind'] == ['x'] and 'not applied: the full build in the copy did not compile the variant' in buf.getvalue(), (r, buf.getvalue())
        finally: cli._manual_files, search.read_src, cli.build_files, search.verify_copy, search.lint_gate, search.backup, cli.resolve, search.combine = keep2
    finally: search.evaluate, core.base_dir, core.src_files, search.TARGETS = keep
    _t7_build()
    assert 'build-blind' in contracts.CONTRACTS['apply-patch'][2] and contracts.CONTRACTS['apply-patch'][3].startswith('0 / 7 (build-blind') and 'unjudged (null, or why no CU was judged' in contracts.CONTRACTS['apply-patch'][2] and 'BUILD NOT CHECKED' in contracts.CONTRACTS['apply-patch'][2]
    # the link check of `recoder variants`: a variant the full build did not compile is not judged by its linked file
    O = dict(size=10, sha='o', elf=True, type='ET_EXEC', sections={'.text': [0, 8]}, loads=[]); Lb = dict(O, sha='b')
    rows = [dict(name='v1', judge='better', _mods={'f': '1'}, _vargs=(False, False, 0, False, -5, False, False, False, False, False), _code={'x': 'x+'}),
            dict(name='v2', judge='better', _mods={'f': '2'}, _vargs=(False, False, 0, False, -5, False, False, False, False, False), _code={'x': 'x++'})]
    from .. import layout as LYm
    base = dict(_code={'x': 'x'}); notes = []; keep = (V.search.link_states, LYm.read)
    try:
        V.search.link_states = lambda t, jobs, J=1, tick=None: [dict(size=10, identical=True, layout=Lb, num={}, numgap=0, code_all={'x': 'x'}), dict(size=10, identical=True, layout=Lb, num={}, numgap=0, code_all={'x': 'x'}),
                                                               dict(size=10, identical=False, layout=dict(Lb, sha='v'), num={}, numgap=0, code_all={'x': 'x++'})]
        LYm.read = lambda p, digest=True: O
        V.link_check(tn, rows, base, 'auto', 1, notes)
    finally: V.search.link_states = keep[0]; LYm.read = keep[1]
    assert rows[0]['link'] == dict(error='BUILD BLIND', blind=['x']) and rows[0]['judge'] == 'better' and 'link_away' not in rows[0] and len(notes) == 1 and notes[0].startswith('link check: BUILD BLIND - the full build in a copy did not compile the variants (CU x:'), (rows[0]['link'], notes)
    assert V._link_tail(rows[0])[0].startswith('   LINK NOT CHECKED (BUILD BLIND: the full build did not compile the variant - CU x') and 'error' not in rows[1]['link'] and rows[1]['link']['sha'] == 'v'
    # --rows below a variant: the functions whose rows are not the baseline's
    cell = lambda **kw: dict(dict(rows=1, nrows=6, rows_missing=['5'], rows_surplus=[], rows_places=None), **kw); sh = lambda s: s
    assert V.rows_as_base(cell(), cell()) and not V.rows_as_base(cell(rows=2), cell()) and not V.rows_as_base(cell(rows_lost=['7']), cell()) and not V.rows_as_base(cell(rows_changed=True), cell()) and not V.rows_as_base(None, cell()) and not V.rows_as_base(cell(), None)
    assert V._row_lines(sh, 'f', cell(), False, cell()) == [] and len(V._row_lines(sh, 'f', cell(), False, None)) == 1 and len(V._row_lines(sh, 'f', cell(rows=2, rows_surplus=['9']), False, cell())) == 1 and len(V._row_lines(sh, 'f', cell(), True, cell())) == 1
    a = cli.build_parser().parse_args(['variants', 't', 's.py', '--rows-all']); assert a.rows_all and not a.rows      # (what the command makes of it: t3)
    c2 = lambda **kw: dict(dict(state='DIFF', d=2, bt=0, osize=8, rsize=8, scopes=0), **cell(**kw))
    resR = lambda: dict(target=tn, cus=['a'], watched=['f', 'g'], base=dict(cu={'a': [0, 2]}, funcs=dict(f=c2(), g=c2())), counts={'rows-only': 1}, jobs=2,
                        variants=[dict(name='v1', judge='rows-only', cu={'a': [0, 2]}, dcu=0, funcs=dict(f=c2(rows=2, rows_surplus=['9']), g=c2()), drows=1, dline=0, other=[])])
    L1 = V.table(resR(), rows=True); L2 = V.table(dict(resR(), rows_all=True), rows=True)
    assert '      (rows as in the baseline, not repeated: g)' in L1 and not any('not repeated' in l for l in L2) and len(L2) == len(L1), (L1, L2)      # (--rows: g, whose rows are the baseline's, is named in one line; --rows-all: its rows again)

def t8_lint_of_a_function_does_not_depend_on_what_was_linted_before():
    """lint: the calls that do not return (a call in the set ends its block - the paths, the argument sources, the return values
    follow) are those the files of ONE lint show: the original, the object, its peers. Before, the set of a loaded original
    grew with every object linted against it, the facts kept on the loaded files stayed as they were worked out under the set
    of that moment, and what was kept per file was kept by its path - so the lint of a function depended on which objects
    the process had linted earlier (a regression test that passed alone failed behind others), and the apply gate, which
    lints the objects of the build before an edit and of the build with it at the same paths, read the second with the scan
    of the first."""
    from . import demo
    from .. import fcmp, lint
    if not demo.have_fixtures(): return
    orig = demo.fix('demo.elf'); obj = demo.fix('codec.o'); FXD = os.path.dirname(demo.FIX)
    items = lambda rows: sorted((r['name'], k, s, tuple(sorted(lint._fmt_item(k, x) for x in side))) for r in rows for k, v in r['diff'].items() for s, side in enumerate(v))
    d = _tmp('t8_'); real = lint.noret_scan; keep = (dict(lint._NRSCAN), dict(lint._NORET), dict(lint._NORET_AT), dict(lint._REG))
    try:
        peer = d + '/peer.o'; shutil.copyfile(demo.fix('util.o'), peer)
        def scan(X, sis=None, L=None): return set(real(X, sis, L)) | ({'note'} if X.path == peer else set())      # (a peer that shows `note` as a call that does not return)
        lint.noret_scan = scan
        def three(first_with_peer):
            lint._NRSCAN.clear(); lint._NORET.clear(); lint._REG.clear(); fcmp.forget(orig); fcmp.forget(obj); fcmp.forget(peer)
            plain = lambda: items(lint.lint_obj(orig, obj, all_funcs=True)); withp = lambda: items(lint.lint_obj(orig, obj, all_funcs=True, peers=[peer]))
            return (withp(), plain(), withp()) if first_with_peer else (plain(), withp(), plain())
        p1, w1, p2 = three(False); w2, p3, w3 = three(True)
        assert p1 != w1, 'the fixture no longer tells `note` returning from not returning'       # (else the test says nothing)
        assert p1 == p2 == p3 and w1 == w2 == w3, [len(x) for x in (p1, w1, p2, w2, p3, w3)]      # whatever was linted before (before: w1 == p1 - the facts of the lint before were taken)
        O = fcmp.load(orig); lint.lint_obj(orig, obj, peers=[peer]); assert 'note' in lint._NORET[id(O)] and lint._noret(O) == lint._NORET[id(O)] and O.__dict__['_lint_under'] == (O.path, lint._NORET[id(O)])
        lint.lint_obj(orig, obj); assert 'note' not in lint._NORET[id(O)] and O.__dict__['_lint_under'][1] == lint._NORET[id(O)]      # the set of this lint - not what the lints before left
        lint._NORET_AT[id(O)] = '/another/original.elf'; assert lint._noret(O) == frozenset()      # (an entry of a file that stood at this address before is not this file's)
        # an object rewritten at its path - the build before and the build with the edit - is scanned and registered again
        lint.noret_scan = real; p = d + '/x.o'; A = FXD + '/exec/cx_o_arm.o'; names = lambda q: set(lint.registry(O, [q]))
        shutil.copyfile(A, p); lint.lint_obj(orig, obj, peers=[p]); sa = lint._NORET[id(O)]; ra = names(p)
        fcmp.forget(p); shutil.copyfile(demo.fix('util.o'), p); os.utime(p, ns=(1, 1)); lint.lint_obj(orig, obj, peers=[p]); sb = lint._NORET[id(O)]; rb = names(p)
        assert '__cxa_end_cleanup' in sa and '__cxa_end_cleanup' not in sb and sb == frozenset(real(fcmp.load(orig), L=fcmp.load(orig))) | frozenset(real(fcmp.load(obj), L=fcmp.load(orig))), (sorted(sa), sorted(sb))
        assert ra == names(A) and rb == names(demo.fix('util.o')) and ra != rb and lint._file_sig(p) == lint._file_sig(demo.fix('util.o')) != lint._file_sig(A), (sorted(ra)[:4], sorted(rb)[:4])
        assert lint.VERSION >= 13
    finally:
        lint.noret_scan = real; shutil.rmtree(d, ignore_errors=True)
        for x in (peer, d + '/x.o', orig, obj): fcmp.forget(x)
        for m, k in zip((lint._NRSCAN, lint._NORET, lint._NORET_AT, lint._REG), keep): m.clear(); m.update(k)

def _t7_build():
    """The full build of a target in a copy (search.fullbuild; a build command written here, no compiler): the digests of the
    objects it leaves, `{root}` in the environment of the target, and the cache key of the link check."""
    from .demo import fix
    tn = next(iter(core.TARGETS)); d = _tmp('t7_'); keep = (search.TARGETS, core.orig, core.product, core.tdir, core.base_dir)
    try:
        root = d + '/copy'; os.makedirs(root); open(root + '/build.sh', 'w').write('mkdir -p "$OUT" && cp "$FIX/codec.o" "$OUT/codec.o" && cp "$FIX/demo.elf" "$OUT/demo.elf" && echo "$SRCDIR" > "$OUT/srcdir.txt"\n')
        T = dict(core.TARGETS[tn], cus={'codec': 'lib/codec.c', 'gone': 'lib/gone.c'}, build=dict(cmd=['sh', '{root}/build.sh'], env={'OUT': '{out}', 'FIX': os.path.dirname(fix('demo.elf'))}, cwd=None, out='abs'),
                 env={'SRCDIR': '{root}/src'}, build_files=('build.sh',), aux=[])
        search.TARGETS = {tn: T}; core.orig = lambda t: fix('demo.elf'); core.product = lambda t: 'demo.elf'; core.tdir = lambda t: root; core.base_dir = lambda t: '/base/abc'
        res = search.fullbuild(tn, root, score=False, keep=d + '/kept.elf'); st = core.code_state(fix('codec.o'), obj=True)
        assert 'error' not in res and res['identical'] and res['code_all'] == {'codec': st['all'], 'gone': None} and res['obj_all'] == {'codec': st['obj'], 'gone': None} and st['obj'] != st['all'], res
        assert open(d + '/kept.elf', 'rb').read() == open(fix('demo.elf'), 'rb').read() and not os.path.exists(root + '/' + core.C.build_dir)      # (the output directory goes, the linked file is kept where asked)
        # the cache key of a link check: the sources, and what the build is made with besides them
        k0 = search.link_key(tn, {}); s0 = search.build_sig(tn); assert k0 == search.link_key(tn, {}) and k0 != search.link_key(tn, {'a.c.src': 'x'})
        T['env'] = {'SRCDIR': '/somewhere/else'}; k1 = search.link_key(tn, {}); assert k1 != k0 and search.build_sig(tn) != s0      # the environment of the target (a build that was blind until it got `{root}`)
        T['env'] = {'SRCDIR': '{root}/src'}; assert search.link_key(tn, {}) == k0
        T['build'] = dict(T['build'], env=dict(T['build']['env'], LINK='1')); assert search.link_key(tn, {}) != k0; T['build'] = dict(T['build'], env={k: v for k, v in T['build']['env'].items() if k != 'LINK'}); assert search.link_key(tn, {}) == k0
        T['build'] = dict(T['build'], cmd=['sh', '{root}/build.sh', '-x']); assert search.link_key(tn, {}) != k0; T['build'] = dict(T['build'], cmd=['sh', '{root}/build.sh']); assert search.link_key(tn, {}) == k0
        open(root + '/build.sh', 'a').write('# another link line\n'); k2 = search.link_key(tn, {}); assert k2 != k0                 # the build script itself
        T['build_files'] = (); assert search.link_key(tn, {}) == k2                                                              # (the script the command names counts whether `build_files` names it or not)
    finally: search.TARGETS, core.orig, core.product, core.tdir, core.base_dir = keep; shutil.rmtree(d, ignore_errors=True)
    # the digest of the whole object: the same code with other line rows is another object; the sections that carry the compile directory do not count
    from .. import fcmp
    d = _tmp('t7o_')
    try:
        import struct
        def obj(path, line, info):                                                      # one function, one `.debug_line` / `.debug_info` / `.debug_str` each (bytes that stand for them)
            return _mini_elf(path, [('.text', 1, 6, 0, bytes([0x1e, 0xff, 0x2f, 0xe1]), 4), ('.debug_line', 1, 0, 0, line, 1), ('.debug_info', 1, 0, 0, info, 1), ('.debug_str', 1, 0x30, 0, info + b'\0', 1)], [('f', 0, 4, 0x12, '.text')], etype=1)
        S = [core.code_state(obj(d + '/%d.o' % i, ln, inf), obj=True) for i, (ln, inf) in enumerate(((b'rows-1', b'/work/a'), (b'rows-2', b'/work/a'), (b'rows-1', b'/elsewhere/b')))]
        assert S[0]['all'] == S[1]['all'] == S[2]['all'] and S[0]['funcs'] == S[1]['funcs'] and S[0]['obj'] != S[1]['obj'] and S[0]['obj'] == S[2]['obj'] and core.CODE_VERSION >= 13, S
        for i in range(3): fcmp.forget(d + '/%d.o' % i)
    finally: shutil.rmtree(d, ignore_errors=True)

TESTS = [g1_branches, g2_inject, g3_natural_forms, g4_ds_hints, g5_profile_parse, g6_diag_gate, g7_expect_patch, g8_probe_expect_modes, g9_probe_two_branches, g13_probe_sweep_with_50, g14_probe_first_match, g15_probe_control, g10_line_numbers, g11_case_guard_entries, g12_case_groups_that_run_on, p1_prov_marks_and_mentions, p2_prov_counts_functions, h1_port_exact, h2_port_other_version, h3_families, h4_source_queries, h6_port_pins, h7_port_precheck, h14_error_reasons, h15_port_arg_count, h16_port_structure, h8_port_helpers, h9_states_of_current_sources, h20_skipped_pairs, h10_semantic_verdict_wired, h11_clone_numbers_follow_the_compile, h12_line_rows, h13_line_rows_of_fixture, h17_line_layout, h19_line_directives, h18_line_judge, h23_rows_of_functions_an_edit_does_not_touch, h24_line_directive_still_in_force_at_a_pin, h26_line_directive_judged_by_the_line_table, h27_directive_paths_stay_the_destination_s, h28_a_definition_the_carried_call_needs, k1_locks, k2_lock_waits_are_told, k3_log_options_need_a_name, k4_wait_finds_commands_by_their_own_arguments, k5_wait_limit, h5_patch_names, h21_edited_copy_names, h22_evidence_comments, l1_guard_relations, l2_value_source_rules, l3_bit_tests_locals_and_computed,
         i3_cxx_names, i10_brackets_in_comments, i4_plugin_interface, i11_container_names, i12_variants_spec_and_edits, i13_variants_rows_keep_and_names, i14_cmp_names, i15_type_sweep, i16_signs_verdicts_and_a_pool_that_survives, h25_pins_locals_and_heads, g16_probe_quick_and_progress, g17_probe_bisect, j1_scope_trees, j2_call_sites_by_offset, j3_variants_tell_function_order_and_lost_matches, j4_jump_tables_parse_and_text, i6_linepad, i7_config, i8_scrub, i9_scrub_allow, e1_env_parsers, e2_env_dockerfile, e3_env_detect_host_object, r1_report, r5_contracts,
         m1_tables_one_side_has, m2_wait_sessions, m3_type_sweep_combinations_and_callees, m4_stack_frames, m5_lint_inlined_destructor, m6_bool_results_of_callees, m7_isolate_pruning_and_marked_probability, g18_branches_not_in_comments_and_over_lines, m8_isolate_grid_passes_verdicts_pairs, m9_statement_marker_and_predictor_copy, m10_containers_that_stay,
         n1_a_jump_table_ends_where_its_literal_pool_begins, n2_link_layout_figures_and_what_moves_away, n3_variants_link_check_and_num_labels, n4_isolate_says_what_it_is_at, n5_status_names_the_linked_file_and_the_num, n6_block_order_simulator, n7_block_order_of_gcc5, n8_link_layout_taken_apart, n9_where_things_stand, n10_names_of_clones_and_an_object_of_ones_own,
         o1_function_order_reads_one_symbol_table, o2_stubs_of_the_linker_are_no_functions, o3_numbered_names_lines_and_what_status_says, o4_variants_keep_num_apart_and_name_the_scopes, o5_exec_says_when_the_time_limit_ended_a_run, o6_crossport_definitions_a_function_depends_on,
         q1_same_distance_other_bytes_rows_at_other_offsets_and_the_digest, q2_directive_pins, q3_json_is_one_document_and_targets_by_any_of_their_names, q4_every_line_function_and_probabilities_for_gcc46, q5_crossport_one_function_under_two_names,
         q6_crossport_prototypes_heads_and_the_inline_functions_of_a_header,
         t1_link_gate_counts_veneers_debug_shares_and_the_alignment_behind_the_image_apart, t2_status_says_where_the_bytes_differ_when_the_functions_do_not, t3_variants_only_patterns_tsv_and_scope_figures_that_compare,
         t4_wait_refuses_stray_words_status_exit_codes_short_help_and_brief, t5_directive_at_the_pin_dump_twice_save_temps_and_clone_numbers, t6_build_files_of_a_target,
         t7_a_build_that_does_not_compile_the_edit_is_told, t8_lint_of_a_function_does_not_depend_on_what_was_linted_before]

def run(verbose=False, out=print):
    ok = bad = 0
    for t in TESTS:
        try: t(); ok += 1; res = 'ok  '
        except AssertionError as e: bad += 1; res = 'FAIL'; msg = repr(e)[:300]
        except Exception as e: bad += 1; res = 'FAIL'; msg = 'exception %r' % (e,)
        if verbose or res == 'FAIL': out('  %s %-26s %s' % (res, t.__name__, (t.__doc__ or '').strip().split('\n')[0]))
        if res == 'FAIL': out('         ! ' + msg)
    return ok, bad
