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
        pairs = {(a[0], b[0]) for a, b, N in keys}; assert (kw_, kp) not in pairs and (kw_, k['a > 3']) not in pairs and (k['a > 3'], kp) in pairs and len(keys) == len(pairs) * 4 * len(probs), sorted(pairs)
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
    assert {k: by[k] for k in ('all5', 'h0', 'h1', 'h2', 'h3', 'h4')} == dict(all5='missing-member:opened', h0='drops-local:name', h1=None, h2='missing-member:opened', h3='missing-identifier:reader_main', h4='needs-local:tries'), by
    ok = {x['tag'].split('.')[0] for x in cands if not x['na']}; assert ok == {'h1', 'h0+h4'}, ok           # the condition order alone; the declaration swap together with the hunk that uses it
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

TESTS = [g1_branches, g2_inject, g3_natural_forms, g4_ds_hints, g5_profile_parse, g6_diag_gate, g7_expect_patch, g8_probe_expect_modes, g9_probe_two_branches, g10_line_numbers, g11_case_guard_entries, g12_case_groups_that_run_on, p1_prov_marks_and_mentions, p2_prov_counts_functions, h1_port_exact, h2_port_other_version, h3_families, h4_source_queries, h6_port_pins, h7_port_precheck, h14_error_reasons, h15_port_arg_count, h16_port_structure, h8_port_helpers, h9_states_of_current_sources, h10_semantic_verdict_wired, h11_clone_numbers_follow_the_compile, h12_line_rows, h13_line_rows_of_fixture, h17_line_layout, h18_line_judge, k1_locks, h5_patch_names, l1_guard_relations, l2_value_source_rules,
         i3_cxx_names, i4_plugin_interface, i6_linepad, i7_config, i8_scrub, i9_scrub_allow, e1_env_parsers, e2_env_dockerfile, e3_env_detect_host_object, r1_report, r5_contracts]

def run(verbose=False, out=print):
    ok = bad = 0
    for t in TESTS:
        try: t(); ok += 1; res = 'ok  '
        except AssertionError as e: bad += 1; res = 'FAIL'; msg = repr(e)[:300]
        except Exception as e: bad += 1; res = 'FAIL'; msg = 'exception %r' % (e,)
        if verbose or res == 'FAIL': out('  %s %-26s %s' % (res, t.__name__, (t.__doc__ or '').strip().split('\n')[0]))
        if res == 'FAIL': out('         ! ' + msg)
    return ok, bad
