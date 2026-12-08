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

def _fake_cc1(kind, decoy=True, slot=True):
    """Bytes shaped like a GCC compiler proper as far as tools/expectpatch looks: an ELF / PE header with one loaded range, the names of
    the first predictors, and the predictor table {name, hitrate, flags} (kind: 'elf32' | 'elf64be' | 'pe32')."""
    import struct
    names = [b'combined', b'DS theory', b'first match', b'no prediction', b'unconditional jump', b'loop iterations', b'__builtin_expect', b'guessed loop iterations', b'continue']
    rates = [(10000, 0), (10000, 0), (10000, 0), (10000, 0), (10000, 1), (10000, 1), (9996, 1), (10000, 1), (5000, 0)]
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
    for k in ("current_changes(S, T, only, False, helpers, ok=dict(lok, **part), bad=lbad, layout=True)", "search.line_judge(b, r, fnT)", "('code',) if e['line'] else ()", "kind='line' if e['line'] else 'code'", "'crossport%s:%s:%s:%s' % ('-line'"): assert k in src, k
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
        assert poke(d_ + '/lines.obj', off_l) == st                                                                                 # another line table: the same code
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
    t = next(iter(core.TARGETS)); fn = 'f'; ctx = _ctx(); text = '\n'.join(SAMPLE); calls = []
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
    order pairs the n-th with the n-th and takes a line for another one where the order differs as well. The counts stay those
    of the reading by order; `cmp --sites` prints the whole table of both sides (by offset for the same bytes, by order else)."""
    from .. import scopes, fcmp
    I = lambda dd, idp, callee, call, ext, par=-1: (dd, idp, 'I', callee, call, 'h.h:3', ext, par)
    B = lambda dd, idp, ext, par=-1: (dd, idp, 'B', '', '', '', ext, par)
    rec = lambda ents: dict(name='f', decl='a.c:10', abs=False, ents=ents); E = lambda lo, hi: ((None, 0x1000 + lo, 0x1000 + hi),); R = lambda lo, hi: ((7, lo, hi),)
    ka, kb = (None, 0x1000), (7, 0)
    # the original: log@20 +0x10, log@21 +0x20, log@22 +0x30, get@30 +0x40 - the rebuild has the second and third entry the other way round, and the line of one of them off by one
    a = rec([I(1, 1, 'log', 'a.c:20', E(0x10, 0x18)), I(1, 1, 'log', 'a.c:21', E(0x20, 0x28)), I(1, 1, 'log', 'a.c:22', E(0x30, 0x38)), I(1, 1, 'get', 'a.c:30', E(0x40, 0x48))])
    b = rec([I(1, 1, 'log', 'a.c:20', R(0x10, 0x18)), I(1, 1, 'log', 'a.c:23', R(0x30, 0x38)), I(1, 1, 'log', 'a.c:21', R(0x20, 0x28)), I(1, 1, 'get', 'a.c:30', R(0x40, 0x48))])
    d0 = scopes.diff(a, b); d = scopes.diff(a, b, ka, kb, exact=True)
    assert 'bysite' not in d0 and (d['calls'], d['kinds'], d['detail']) == (d0['calls'], d0['kinds'], d0['detail']) and d['dig'] != scopes.diff(a, b, ka, (7, 4), exact=True)['dig'], d      # the count and the lines by order are what they were
    assert d['detail'] == ['call line   log  original a.c:21 | rebuilt a.c:23', 'call line   log  original a.c:22 | rebuilt a.c:21'], d['detail']                               # by order: two lines, both wrong
    bs = d['bysite']; assert (bs['sites'], bs['paired'], bs['line'], bs['moved'], bs['only']) == ([4, 4], 4, 1, 1, [0, 0]), bs
    assert bs['text'] == ['call line   log +0x30  original a.c:22 | rebuilt a.c:23', 'call moved  log +0x20 @a.c:21  original: call site 2 of 4 | rebuilt: 3 of 4'], bs['text']   # by offset: one line (the right pair), one entry at another place
    L = scopes.lines(d); assert L[0].startswith('by offset   4 of 4 call site(s) pair with the original by where their code begins') and '1 with another call line, 1 at another place' in L[0] and L[1:] == bs['text'], L
    assert scopes.lines(d, head=False) == bs['text'] + [bs['head']] and scopes.lines(d0) == d0['detail']
    # only the order differs: every call line is the original's
    c = rec([a['ents'][0], I(1, 1, 'log', 'a.c:22', R(0x30, 0x38)), I(1, 1, 'log', 'a.c:21', R(0x20, 0x28)), I(1, 1, 'get', 'a.c:30', R(0x40, 0x48))]); c['ents'][0] = I(1, 1, 'log', 'a.c:20', R(0x10, 0x18))
    x = scopes.diff(a, c, ka, kb, exact=True); assert x['bysite']['line'] == 0 and x['bysite']['moved'] == 1 and "every call line is the original's, only the order of the entries differs" in x['bysite']['head'], x['bysite']
    # a site that begins a few bytes earlier on one side pairs by the code it shares (the extent differs, the site is the same); one without code in common has no partner
    e1 = rec([I(1, 1, 'cp', 'a.c:40', E(0x10, 0x20))]); e2 = rec([I(1, 1, 'cp', 'a.c:40', R(0x14, 0x20))]); e3 = rec([I(1, 1, 'cp', 'a.c:41', R(0x50, 0x58))])
    assert scopes._pair(e1['ents'], e2['ents'], ka, kb)[0] == {0: 0} and scopes._pair(e1['ents'], e3['ents'], ka, kb)[0] == {}
    y = scopes.diff(e1, e3, ka, kb, exact=True); assert 'bysite' not in y and scopes.lines(y) == y['detail']                                                          # nothing pairs: the reading by order alone
    two = rec([I(1, 1, 'cp', 'a.c:40', E(0x10, 0x20)), I(1, 1, 'cp', 'a.c:44', E(0x60, 0x68))]); z = scopes.diff(two, rec([I(1, 1, 'cp', 'a.c:41', R(0x10, 0x20)), I(1, 1, 'cp', 'a.c:45', R(0x70, 0x78))]), ka, kb, exact=True)
    assert z['bysite']['only'] == [1, 1] and z['bysite']['paired'] == 1 and any(l.startswith('by order') for l in scopes.lines(z)) and all(l in scopes.lines(z) for l in z['detail']), scopes.lines(z)   # not every site pairs: both readings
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
    with report.capture() as buf: r = cli.p_wait(ps.parse_args(['wait', 'no-such-command-word-xyzzy']))
    assert r == dict(waited=r['waited'], ended=[], left=[], timeout=False) and 'nothing to wait for' in buf.getvalue()

TESTS = [g1_branches, g2_inject, g3_natural_forms, g4_ds_hints, g5_profile_parse, g6_diag_gate, g7_expect_patch, g8_probe_expect_modes, g9_probe_two_branches, g13_probe_sweep_with_50, g14_probe_first_match, g15_probe_control, g10_line_numbers, g11_case_guard_entries, g12_case_groups_that_run_on, p1_prov_marks_and_mentions, p2_prov_counts_functions, h1_port_exact, h2_port_other_version, h3_families, h4_source_queries, h6_port_pins, h7_port_precheck, h14_error_reasons, h15_port_arg_count, h16_port_structure, h8_port_helpers, h9_states_of_current_sources, h20_skipped_pairs, h10_semantic_verdict_wired, h11_clone_numbers_follow_the_compile, h12_line_rows, h13_line_rows_of_fixture, h17_line_layout, h19_line_directives, h18_line_judge, h23_rows_of_functions_an_edit_does_not_touch, h24_line_directive_still_in_force_at_a_pin, h26_line_directive_judged_by_the_line_table, h27_directive_paths_stay_the_destination_s, h28_a_definition_the_carried_call_needs, k1_locks, k2_lock_waits_are_told, k3_log_options_need_a_name, k4_wait_finds_commands_by_their_own_arguments, h5_patch_names, h21_edited_copy_names, h22_evidence_comments, l1_guard_relations, l2_value_source_rules, l3_bit_tests_locals_and_computed,
         i3_cxx_names, i10_brackets_in_comments, i4_plugin_interface, i11_container_names, i12_variants_spec_and_edits, i13_variants_rows_keep_and_names, i14_cmp_names, i15_type_sweep, i16_signs_verdicts_and_a_pool_that_survives, h25_pins_locals_and_heads, g16_probe_quick_and_progress, g17_probe_bisect, j1_scope_trees, j2_call_sites_by_offset, i6_linepad, i7_config, i8_scrub, i9_scrub_allow, e1_env_parsers, e2_env_dockerfile, e3_env_detect_host_object, r1_report, r5_contracts]

def run(verbose=False, out=print):
    ok = bad = 0
    for t in TESTS:
        try: t(); ok += 1; res = 'ok  '
        except AssertionError as e: bad += 1; res = 'FAIL'; msg = repr(e)[:300]
        except Exception as e: bad += 1; res = 'FAIL'; msg = 'exception %r' % (e,)
        if verbose or res == 'FAIL': out('  %s %-26s %s' % (res, t.__name__, (t.__doc__ or '').strip().split('\n')[0]))
        if res == 'FAIL': out('         ! ' + msg)
    return ok, bad
