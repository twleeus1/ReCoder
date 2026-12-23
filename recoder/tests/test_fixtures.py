"""Public fixture tests - they need no compiler and no project configuration.

Fixtures (tests/fixtures/demo, built by examples/demo/regen.sh from sources written for this purpose):
  demo.elf      the "original": a small statically linked ARM image (GCC 4.9, -g1 -O2, compiled at /src/demo)
  codec.o       the same CU compiled from an unfinished restoration - functions written differently on purpose, so that every grade
                of the comparer and every kind of lint finding occurs:   find_slot (several returns instead of one), pick_entry (&& instead
                of nested ifs), gain_of (unchanged, but shifted: align), kind_label (wrong string), rate_limit (wrong constant),
                store_rec (wrong callee), reset_all + its helper clone (not restored: missing), slot_free (not static: extra),
                scale.constprop (clone number differs: renum), grow_len (match)
  util.o main.o CUs restored completely (all match)
  codec.c.src   the source text codec.o was compiled from (for the pattern tests)
run(verbose, out) -> (passed, failed)."""
import os, re, hashlib
from .. import fcmp, lint, srctext, guards, scrub
from .. import patterns as PT
from . import demo

TITLE = 'public fixture tests (comparer grades · diff line counts and branch targets · lint findings · lint path facts · lint value tracking · lint 64-bit compares · lint value sources · lint branch edges and traps · lint argument words · candidate semantic check · pattern variants · env detect · strict rules · fixture hygiene · scope trees of the debug information · block order of real bbro dumps · entry order of .debug_info and early order · who points at an abstract instance · scopes in why)'
ELF = demo.fix('demo.elf')

def _grades(o):
    r = fcmp.compare_obj(ELF, demo.fix(o))
    return r, {x['name']: ('renum' if x['renum'] else x['grade']) for x in r['funcs']}, {x['name']: x for x in r['funcs']}

def f1_grades():
    """fcmp grades of the unfinished CU: match, align, diff, missing, extra and renum each occur where they were planted."""
    r, g, by = _grades('codec.o')
    assert g == {'find_slot': 'diff', 'pick_entry': 'diff', 'gain_of': 'align', 'kind_label': 'diff', 'rate_limit': 'diff', 'store_rec': 'diff', 'grow_len': 'match',
                 'scale.constprop.0': 'renum', 'slot_free': 'extra', 'reset_all': 'missing', 'wipe.constprop.1': 'missing'}, g
    assert r['count'] == dict(match=1, align=1, diff=5, missing=2, extra=1, renum=1, foreign=0) and r['cu'] == 'codec.c' and r['unver'] == 0, r['count']
    assert by['kind_label']['why'] == 'sym' and by['kind_label']['osize'] == by['kind_label']['rsize']          # same code, the string it points to differs
    assert by['store_rec']['why'] == 'target'                                                                      # the call goes to another function
    assert by['scale.constprop.0']['oname'] == 'scale.constprop.2' and 'clone number differs' in by['scale.constprop.0']['note']
    n = by['gain_of']['note']; assert n.startswith('alignment only') and 'size difference of preceding functions' in n and by['gain_of']['osize'] != by['gain_of']['rsize'], n
    # ... and where the shift is taken up: the padding in front of the 8-byte aligned literal pool of gain_of (4 B in the original, none
    # in the rebuild - its size 44 -> 40), what the shift in front of it is made of (two functions of other size and one the original
    # does not have), and what is left of it behind the function
    g = by['gain_of']; assert g['pads'] == [dict(at=0x1c, next='pool', align=8, orig=4, rebuilt=0)] and (g['osize'], g['rsize']) == (44, 40) and (g['shift'], g['shift_after']) == (12, 8), (g['pads'], g.get('shift'), g.get('shift_after'))
    for k in ('taken up here: padding in front of the 8-byte aligned literal pool at +0x1c: 4 B in the original, 0 B in the rebuild', 'start shifted +12 B, size 44->40, shift behind this function +8 B',
              'a multiple of 8', '+12 B in total, 2 preceding functions differ in size: find_slot -8, pick_entry +4; only in the rebuild: slot_free +16; nearest pick_entry 48->52'): assert k in n, (k, n)
    assert g['cause'] == 'pick_entry' and 'pads' not in by['grow_len'] and 'pads' not in by['find_slot']
    same = fcmp.compare_obj(demo.fix('codec.o'), demo.fix('codec.o')); assert same['count']['align'] == 0 and not any('pads' in x for x in same['funcs'])      # a file against itself: no padding differs
    t = fcmp.fmt(r); assert 'MATCH 1 / ALIGN 1 / DIFF 5 / MISSING 2 / not in original 1 / renumbered 1' in t, t.splitlines()[-1]

def f2_complete_cus_and_self():
    """Completely restored CUs are all match; the original compared with itself (linked file against linked file) matches in every function."""
    for o, n in (('util.o', 3), ('main.o', 1)):
        r, g, by = _grades(o); assert set(g.values()) == {'match'} and len(g) == n and r['count']['match'] == n, (o, g)
    r = fcmp.compare_obj(ELF, ELF); assert r['count']['match'] == 14 and sum(r['count'].values()) == 14, r['count']

def f3_named_and_difflines():
    """Comparing selected functions only; diff line counts shrink to 0 for a match and are positive for a diff."""
    r = fcmp.compare_obj(ELF, demo.fix('codec.o'), ['grow_len', 'pick_entry'], diff=True)
    assert sorted(x['name'] for x in r['funcs']) == ['grow_len', 'pick_entry'] and r['count']['missing'] == 0, r['funcs']
    d = fcmp.difflines(ELF, demo.fix('codec.o'), ['grow_len', 'pick_entry', 'find_slot', 'reset_all'])
    assert d['grow_len'][2] == 0 and d['pick_entry'][2] > 0 and d['find_slot'][2] > 0 and d['reset_all'][1] == 0, d

def f4_lint_findings():
    """lint: the planted behaviour differences are found with their grade (A string, A call target, B integer constant); the two functions
    that differ only in shape (find_slot, pick_entry) have no A / B item."""
    rows = {x['name']: x for x in lint.lint_obj(ELF, demo.fix('codec.o'))}
    assert set(rows) == {'find_slot', 'pick_entry', 'kind_label', 'rate_limit', 'store_rec'}, sorted(rows)
    assert {n: x['top'] for n, x in rows.items()} == {'find_slot': None, 'pick_entry': 'C', 'kind_label': 'A', 'rate_limit': 'B', 'store_rec': 'A'}
    assert rows['kind_label']['diff']['str'] == ([b'overflow'], [b'overrun'])
    assert rows['store_rec']['diff']['call'] == (['fold16'], ['clamp_to'])
    assert rows['rate_limit']['diff']['num'] == ([250000], [25000])
    assert lint.keyset(rows['find_slot']['diff']) == set() and lint.keyset(rows['pick_entry']['diff']) == set()
    assert ('str', 'o', "'overflow'") in lint.keyset(rows['kind_label']['diff']) and ('call', 'r', 'clamp_to') in lint.keyset(rows['store_rec']['diff'])
    t = '\n'.join(lint.fmt_row(rows['kind_label'])); assert "original only: 'overflow'" in t and "rebuilt only: 'overrun'" in t, t
    assert lint.lint_obj(ELF, demo.fix('util.o')) == [] and len(lint.lint_obj(ELF, demo.fix('util.o'), all_funcs=True)) == 3

def _ctx(name):
    L = open(demo.fix('codec.c.src')).read().split('\n'); r = srctext.find_func(L, name)
    return PT.Ctx('demo', name, name, 'codec.c.src', L, r[0], r[1], {'codec.c.src': '\n'.join(L)}, False)

def f5_pattern_single_return():
    """Pattern single_return on find_slot: every return goes through one exit (`goto out_`), the declaration fills the blank line after
    the brace (so no line moves) and the '@N' pins stay."""
    ctx = _ctx('find_slot'); vs = {v.name: v for v in PT.PATTERNS['single_return'](ctx)}
    assert set(vs) == {'single_return@goto', 'single_return@goto_init0'}, sorted(vs)
    N = vs['single_return@goto'].lines; t = '\n'.join(N)
    assert N[1] == '{' and N[2] == '\tint ret_;' and N[3] == '\tint i;', N[:6]
    assert '\t\tif (slot_free(&r[i])) { ret_ = i; goto out_; }' in N and '\t\tif (r[i].len > SLOT_MAX) { ret_ = -2; goto out_; }' in N and '\tret_ = -1;' in N, t
    assert N[-2].replace(' ', '').replace('\t', '') == 'out_:returnret_;' and N[-1] == '}' and len(N) == len(ctx.L) + 1 and 'return i;' not in t
    assert vs['single_return@goto_init0'].lines[2] == '\tint ret_ = 0;'
    assert not list(PT.PATTERNS['single_return'](_ctx('grow_len')))                    # one return only: nothing to do

def f6_pattern_cond_split():
    """Pattern cond_split on pick_entry: `if (A && B) S` becomes nested ifs on the same line; no variant of any pattern carries a diagnostic marker."""
    ctx = _ctx('pick_entry'); vs = list(PT.PATTERNS['cond_split'](ctx))
    assert [v.name for v in vs] == ['cond_split@and:if_(idx_>=_0_&&_idx_<_n)_return_'], [v.name for v in vs]
    assert vs[0].lines[2] == '\tif (idx >= 0) if (idx < n) return (int)fold16(r[idx].buf, r[idx].len);' and len(vs[0].lines) == len(ctx.L), vs[0].lines
    for fn in ('find_slot', 'pick_entry', 'kind_label', 'rate_limit', 'store_rec'):
        c = _ctx(fn)
        for p, gen in PT.PATTERNS.items():
            for v in gen(c):
                assert not guards.diag_hits({'f': '\n'.join(c.L)}, {'f': '\n'.join(v.lines or [])}), (fn, v.name)

def f7_env_detect():
    """env detect on the fixture original: compiler and package revision, recorded options, build path, CU order; the Dockerfile draft pins the package."""
    from .. import env
    r = env.detect(ELF); it = {x['key']: x for x in r['items']}
    assert it['compiler.user']['value']['version'] == '4.9.3' and it['compiler.user']['confidence'] == env.CERTAIN, it['compiler.user']
    assert it['distro']['value']['release'] == '16.04' and it['distro']['value']['package_revision'] == '4.9.3-13ubuntu2' and it['distro']['confidence'] == env.INFERRED
    fl = it['flags.c']['value']; assert all(x in fl for x in ('-g1', '-O2', '-std=c11', '-mfloat-abi=softfp', '-mfpu=vfp')), fl
    assert it['path.source_root']['value'] == '/src/demo/lib' and it['arm.code_mode']['value'] == 'ARM' and it['elf.kind']['value'].startswith('statically linked')
    assert [os.path.basename(x) for x in it['cu.order']['value']] == ['util.c', 'codec.c', 'main.c'], it['cu.order']['value']
    text, notes = env.dockerfile(r)
    assert 'FROM ubuntu:16.04' in text and 'gcc-4.9-arm-linux-gnueabi=4.9.3-13ubuntu2' in text and demo.BANNER in text, text

def f8_func_spans():
    """Function spans by brace matching: attributes, multi-line headers, one-line bodies; struct / initialiser / macro blocks are not functions."""
    L = open(demo.fix('codec.c.src')).read().split('\n')
    assert [n for a, b, c, n in srctext.func_spans(L)] == ['slot_free', 'scale', 'find_slot', 'pick_entry', 'gain_of', 'kind_label', 'rate_limit', 'store_rec', 'grow_len']
    for a, b, c, n in srctext.func_spans(L): assert srctext.find_func(L, n) == (a, c), n
    T = ['struct a { int x; };', 'static const int tab[] = { 1, 2 };', 'int Foo::bar(int a,', '             int b) const', '{', '\tif (a) { return 1; } /* } */', '\treturn 0; // {', '}',
         'enum e { A, B };', 'int g(void) { return 1; }', '#define M(x) do { \\', '   x } while (0)', 'static __attribute__((noinline)) void h(struct a v)', '{', '\tputs("}{");', '}']
    assert srctext.func_spans(T) == [(2, 4, 7, 'Foo::bar'), (9, 9, 9, 'g'), (12, 13, 15, 'h')], srctext.func_spans(T)

def _st(**g): return {n: dict(grade=v, keys=set(), c=set(), cu='x') for n, v in g.items()}

def f9_strict_rules():
    """The strict rules of apply-patch --strict (guards.strict): an illusory gain (the count rises, no edited function newly matches),
    calls added to a function that does not match (calls of a matching function pass), edits outside functions, no state."""
    A = 'int k;\nint f(int a)\n{\n\treturn a + 1;\n}\nint g(int a)\n{\n\treturn a;\n}\nint h(int a)\n{\n\treturn a * 2;\n}\n'
    ident = lambda s: s
    S = lambda F, b, v, mb, mv: guards.strict('t', {'x.c': A}, {'x.c': F}, dict(match=mb, lint=_st(**b)), dict(match=mv, lint=_st(**v)), name_of=ident)
    B = A.replace('return a + 1;', 'return 1 + a;')                                              # f edited, but it is h that newly matches
    r = S(B, dict(f='diff', g='match', h='diff'), dict(f='diff', g='match', h='match'), 1, 2)
    assert r['illusory'] and r['new_match'] == ['h'] and r['edited'] == ['f'] and not r['scope_change'] and r['call_added'] == [], r
    r = S(B, dict(f='diff', g='match', h='diff'), dict(f='match', g='match', h='match'), 1, 3); assert not r['illusory'] and r['new_match'] == ['f', 'h'], r
    r = S(B, dict(f='diff', g='match', h='diff'), dict(f='diff', g='match', h='diff'), 1, 1); assert not r['illusory'], r       # no gain, nothing illusory
    C = A.replace('int k;', 'long k;')                                                           # an edit outside functions cannot be attributed
    r = S(C, dict(f='diff', g='match', h='diff'), dict(f='diff', g='match', h='match'), 1, 2); assert r['scope_change'] and not r['illusory'] and r['edited'] == [], r
    D = A.replace('return a + 1;', 'return put(a) + 1;')                                         # a call added to f
    r = S(D, dict(f='diff', g='match', h='diff'), dict(f='diff', g='match', h='diff'), 1, 1); assert r['call_added'] == ['put'], r
    r = S(D, dict(f='diff', g='match', h='diff'), dict(f='match', g='match', h='diff'), 1, 2); assert r['call_added'] == [] and not r['illusory'], r   # f matches: its calls are proven by bytes
    E = A + 'int extra(int a)\n{\n\treturn put(a);\n}\n'                                         # a new function that is not in the original at all
    r = S(E, dict(f='diff', g='match', h='diff'), dict(f='diff', g='match', h='diff'), 1, 1); assert r['call_added'] == ['put'] and r['edited'] == ['extra'], r
    G = A.replace('return a;', 'return a; /* note("x") in a comment, "call(" in a string is none either */').replace('int k;', 'int k; int proto(int);')
    r = S(G, dict(f='diff', g='match', h='diff'), dict(f='diff', g='match', h='diff'), 1, 1); assert r['call_added'] == [], r
    r = guards.strict('t', {'x.c': A}, {'x.c': B}, dict(match=1), dict(match=2), name_of=ident); assert r['state'] is False and not r['illusory'], r
    r = S(B, dict(f='diff', **{'s.constprop': 'renum'}), dict(f='diff', **{'s.constprop': 'match'}), 0, 1); assert r['illusory'] and r['new_match'] == ['s.constprop'], r

def f10_fixture_hygiene():
    """The fixtures carry no trace of the machine they were built on: every path inside them is below /src/demo, no home directory, no
    e-mail address; and the fixture original is the file of the example project."""
    for f in sorted(os.listdir(demo.FIX)):
        b = open(demo.fix(f), 'rb').read(); t = scrub.binary_text(b, demo.fix(f)) if b'\0' in b[:8192] else b.decode()
        for lab, rx in scrub.PATTERNS: assert not rx.search(t), (f, lab, rx.search(t).group(0))
        paths = set(re.findall(r'/[A-Za-z0-9_][A-Za-z0-9_.-]+(?:/[A-Za-z0-9_][A-Za-z0-9_.-]+)+', t)) if b'\0' in b[:8192] else set()
        assert all(p.startswith('/src/demo') for p in paths), (f, sorted(paths))
        assert len(b) < 16384, (f, len(b))
    assert len(scrub.binary_text(open(ELF, 'rb').read(), ELF).split('\n')) > 40 and 'find_slot' in scrub.binary_text(open(ELF, 'rb').read())
    if demo.example_dir():
        h = lambda p: hashlib.sha256(open(p, 'rb').read()).hexdigest()
        assert h(ELF) == h(demo.EXAMPLE + '/orig/demo.elf') and h(demo.fix('codec.c.src')) == h(demo.EXAMPLE + '/src/demo/src/codec.c.src'), 'fixtures and example differ: run examples/demo/regen.sh'

PATHS = os.path.join(os.path.dirname(demo.FIX), 'paths')

def f11_path_facts():
    """lint path facts (fixtures/paths, built from paths.c): two objects that call the same functions with the same arguments and use the same
    constants, but in the original an empty event skips the reset (`continue`) while the restoration always runs it. The difference is found as
    grade B `call always followed by` - for a real call and for an inlined memset (block fill) - with the deciding comparison as grade C; a
    function whose blocks are merely laid out differently has no finding, and neither has an object compared with itself."""
    rows = {x['name']: x for x in lint.lint_obj(PATHS + '/paths_orig.o', PATHS + '/paths_wip.o', all_funcs=True)}
    assert {n: r['grade'] for n, r in rows.items()} == {'pump': 'diff', 'pump_inline': 'diff', 'drain': 'diff'}, {n: r['grade'] for n, r in rows.items()}
    for name, item in (('pump', 'reset after note'), ('pump_inline', '(fill) after note')):
        d = rows[name]['diff']
        assert set(d) == {'follow', 'path'} and rows[name]['top'] == 'B', (name, sorted(d))                    # no call, count, argument or constant differs
        assert lint.keyset(d) == {('follow', 'r', item)} and d['follow'][0] == [], (name, lint.keyset(d))      # only the restoration always resets after the note
        t = '\n'.join(lint.fmt_row(rows[name])); assert 'B call always followed by | rebuilt only: ' + item in t and 'C call condition original only: ' in t, t
        who = item.split(' ')[0]
        assert (who, None, ('!=', 0)) in d['path'][0] and (who, None, ('>=', 1)) in d['path'][1], (name, d['path'])   # original: decided by `code != 0`; restoration: only by `n > 0` of the read
    assert rows['drain']['diff'] == {} and rows['drain']['osize'] == rows['drain']['rsize']
    assert all(not r['diff'] for r in lint.lint_obj(PATHS + '/paths_orig.o', PATHS + '/paths_orig.o', all_funcs=True))
    assert all(not r['diff'] for r in lint.lint_obj(PATHS + '/paths_wip.o', PATHS + '/paths_wip.o', all_funcs=True))
    for f in sorted(os.listdir(PATHS)):                                                                         # hygiene as for the other fixtures: no machine path, no personal data
        b = open(PATHS + '/' + f, 'rb').read(); t = scrub.binary_text(b, PATHS + '/' + f) if b'\0' in b[:8192] else b.decode()
        for lab, rx in scrub.PATTERNS: assert not rx.search(t), (f, lab, rx.search(t).group(0))
        if b'\0' in b[:8192]: assert not re.findall(r'/[A-Za-z0-9_][A-Za-z0-9_.-]+(?:/[A-Za-z0-9_][A-Za-z0-9_.-]+)+', t) and len(b) < 8192, f

REGS = os.path.join(os.path.dirname(demo.FIX), 'regs')

def f12_value_tracking():
    """lint value tracking (fixtures/regs, assembled from regs.S; the original is a linked executable): the two sides do the same with other
    registers, so nothing may be reported - a constant compared from lr or used as index from lr is a constant like in any other register;
    a block that no branch leads to does not take over a register that also carries other things (no invented table+16), but does take
    over one that holds an address and nothing else (table+8 against table+12 is found); an anchor plus an offset that happens to lie in
    the address range of the code is one address (big+65636), not an anchor and an integer."""
    rows = {x['name']: x for x in lint.lint_obj(REGS + '/regs.elf', REGS + '/regs_wip.o', all_funcs=True)}
    assert {n: rows[n]['grade'] for n in ('lr_compare', 'lr_index', 'orphan_temp', 'orphan_anchor', 'far_element')} == dict(lr_compare='diff', lr_index='diff', orphan_temp='diff', orphan_anchor='diff', far_element='diff'), {n: r['grade'] for n, r in rows.items()}
    for n in ('lr_compare', 'lr_index', 'orphan_temp', 'far_element'): assert rows[n]['diff'] == {} and rows[n]['top'] is None, (n, rows[n]['diff'])
    assert rows['orphan_anchor']['diff'] == {'goff': ([('table', 8)], [('table', 12)])} and rows['orphan_anchor']['top'] == 'B', rows['orphan_anchor']['diff']
    O = fcmp.load(REGS + '/regs.elf'); R = fcmp.load(REGS + '/regs_wip.o')
    fo = lambda n: lint.raw_facts(O, O.funcs[n][0], O); fr = lambda n: lint.raw_facts(R, [i for m, i in R.func_syms() if m == n][0], O)
    for f in (fo, fr):                                                                                          # the facts are there on both sides (not dropped on both)
        assert ('c', 261) in f('lr_compare').val and ('c', 33125) in f('lr_index').val, (sorted(f('lr_compare').val, key=repr), sorted(f('lr_index').val, key=repr))
        assert ('g', 'big', 65636) in f('far_element').val and not any(d[0] == 'c' and d[1] == 0x10044 for d in f('far_element').val), sorted(f('far_element').val, key=repr)
        assert not any(d[0] == 'g' and d[2] == 16 for d in f('orphan_temp').val), sorted(f('orphan_temp').val, key=repr)
    for X, si in ((O, O.funcs['orphan_temp'][0]), (R, [i for m, i in R.func_syms() if m == 'orphan_temp'][0])):    # release is a stub that reads nothing (no argument word of it is looked at):
        E = lint.Fn(X, si, O); E._capc = {'release': 1}; F = E.run()                                              # told that it takes one, the block passes the object + 16 - not table + 16
        assert ('release', 0, ('+', 16)) in F.arg and lint.Fn(X, si, O)._argcap('release') == 0, sorted(F.arg, key=repr)
    assert O.e['e_type'] == 'ET_EXEC' and O.kind(None, 0x10044) == 'text' and O.kind(None, O.byname['big'][0]) == 'bss'
    for f in sorted(os.listdir(REGS)):                                                                          # hygiene as for the other fixtures
        b = open(REGS + '/' + f, 'rb').read(); t = scrub.binary_text(b, REGS + '/' + f) if b'\0' in b[:8192] else b.decode()
        for lab, rx in scrub.PATTERNS: assert not rx.search(t), (f, lab, rx.search(t).group(0))
        if b'\0' in b[:8192]: assert not re.findall(r'/[A-Za-z0-9_][A-Za-z0-9_.-]+(?:/[A-Za-z0-9_][A-Za-z0-9_.-]+)+', t) and len(b) < 8192, f

def f14_dead_ends_and_anchors():
    """lint value tracking, second part (the same fixture; every function differs in bytes and does the same on both sides, so nothing may
    be reported): nothing flows from a call that does not return into the block placed after it (cold_tail - the loop keeps table in
    r5); an anchor put into a stack slot below the local whose address is handed out is read back after the call (spill_anchor - the
    store goes to flag = anchor + 4 on both sides, and head, the object the anchor happens to point at, is no finding); an anchor
    as base of a vstr names the object accessed, not the one in front (base_of_store); an anchor behind the end of the image that the
    original puts into a stack slot is no integer constant, and what is read through it is flag on both sides (past_end); a constant
    loaded early into r3 is no fourth argument of strlen (early_load). The slot that IS the handed-out local is not trusted after
    the call (local_ptr: only the field offsets 8 / 12 - which is also what the function returns: the member at +8 against the one
    at +12, a return value source -, no table+8 / table+12), and a real difference behind an anchor is still found (orphan_anchor)."""
    rows = {x['name']: x for x in lint.lint_obj(REGS + '/regs.elf', REGS + '/regs_wip.o', all_funcs=True)}
    new = ('cold_tail', 'spill_anchor', 'local_ptr', 'base_of_store', 'past_end', 'early_load')
    assert all(rows[n]['grade'] == 'diff' for n in new), {n: rows[n]['grade'] for n in new}
    for n in ('cold_tail', 'spill_anchor', 'base_of_store', 'past_end', 'early_load'): assert rows[n]['diff'] == {} and rows[n]['top'] is None, (n, rows[n]['diff'])
    assert rows['local_ptr']['diff'] == {'off': ([8], [12]), 'rsrc': ([('r0', ('ld', ('+', 8)))], [('r0', ('ld', ('+', 12)))])} and rows['local_ptr']['top'] == 'B', rows['local_ptr']['diff']
    assert rows['orphan_anchor']['diff'] == {'goff': ([('table', 8)], [('table', 12)])}
    O = fcmp.load(REGS + '/regs.elf'); R = fcmp.load(REGS + '/regs_wip.o')
    fo = lambda n: lint.raw_facts(O, O.funcs[n][0], O); fr = lambda n: lint.raw_facts(R, [i for m, i in R.func_syms() if m == n][0], O)
    for f in (fo, fr):                                                                                          # the facts are there on both sides (not dropped on both)
        assert {('g', 'table', 8), ('g', 'table', 12)} <= f('cold_tail').val and not f('cold_tail').off, (sorted(f('cold_tail').val, key=repr), f('cold_tail').off)
        assert f('spill_anchor').store == {(('g', 'flag', 0), 1, ('c', 1))} and ('g', 'head', 0) not in f('spill_anchor').val, (f('spill_anchor').store, sorted(f('spill_anchor').val, key=repr))
        assert ('g', 'wide', 0) in f('base_of_store').val and not any(d[0] in ('g', 'amb') and 'head' in repr(d) for d in f('base_of_store').val), sorted(f('base_of_store').val, key=repr)
        assert ('c', 70000) in f('early_load').val and {(c, i) for c, i, d in f('early_load').arg} == {('strlen', 0)}, sorted(f('early_load').arg, key=repr)
        assert not any(d[0] == 'g' and d[1] == 'table' and d[2] for d in f('local_ptr').val), sorted(f('local_ptr').val, key=repr)
    assert ('weak', ('g', 'head', 0)) in fr('spill_anchor').val                                                 # the anchor that was put away: a fact only when the other side has it too
    far = O.byname['head'][0] + 0x200; assert not O.in_image(far) and lint._behind_data(O, far) and not lint._behind_data(O, far + lint.ANCHOR_REACH) and not lint._behind_data(O, 0x10044)
    assert ('weak', ('c', far)) in fo('past_end').val and ('c', far) not in fo('past_end').val and ('g', 'flag', 0) in fo('past_end').val and ('g', 'flag', 0) in fr('past_end').val, sorted(fo('past_end').val, key=repr)
    assert lint._settle({('weak', ('g', 'head', 0))}, {('g', 'flag', 0)}) == set() and lint._settle({('weak', ('g', 'head', 0))}, {('g', 'head', 0)}) == {('g', 'head', 0)}
    F = lint.Fn(R, [i for m, i in R.func_syms() if m == 'spill_anchor'][0], O); F.run(); assert F.escaped and F.slow == -24, F.slow       # the handed-out local: 8 above sp = 24 below the stack pointer at entry
    F = lint.Fn(R, [i for m, i in R.func_syms() if m == 'local_ptr'][0], O); F.run(); assert F.escaped and F.slow == -16, F.slow
    assert lint.ARGWORDS['strlen'] == 1 and lint.ARGWORDS['memset'] == 3 and 'printf' not in lint.ARGWORDS and 'open' not in lint.ARGWORDS      # variable argument lists are not listed
    assert 'abort' in lint.NORETURN and O.kind(None, O.byname['head'][0]) == 'bss' and O.byname['flag'][0] == O.byname['head'][0] + 4

CAND = os.path.join(os.path.dirname(demo.FIX), 'cand')

def f13_candidate_moves_away():
    """The semantic check of a candidate edit (fixtures/cand, built from cand.c; lint.state before / after, lint.moved_away): a candidate
    that drops a call the original makes, one that passes a pointer where the original passes 0, and one that turns a local buffer into a
    static object of another size are named with the items they add - whatever they do to the number of differing bytes; a candidate that
    only brings the code closer has none. The baseline restoration itself differs from the original in every function without any item."""
    st = lambda n: lint.state(CAND + '/cand_orig.o', CAND + '/cand_%s.o' % n)
    base = st('base'); assert set(base) == {'feed', 'worker', 'label'} and all(not v[0] for v in base.values()), base
    assert 'leave(arg0=0)' in base['worker'][1] and 'fill(arg1=16)' in base['label'][1] and not any(x.startswith('__stack_chk_fail') for v in base.values() for x in v[1]), base
    w = dict(lint.moved_away(base, st('cut')))
    assert set(w) == {'feed'} and {('call', 'o', 'trace'), ('str', 'o', "'seq %lld accepted\\n'")} <= set(w['feed']), w
    w = dict(lint.moved_away(base, st('ptr'))); assert w == {'worker': [('arg', 'o', 'leave(arg0=0)')]}, w             # no lint A / B item differs: only the shared constant argument is gone
    assert st('ptr')['worker'][0] == [] and lint.keyset({}) == set()
    w = dict(lint.moved_away(base, st('static')))
    assert set(w) == {'label'} and {('glob', 'r', 'buf.#'), ('arg', 'r', 'fill(arg1=256)'), ('arg', 'o', 'fill(arg1=16)')} <= set(w['label']), w
    good = st('good'); assert 'feed' not in good and 'label' in good and lint.moved_away(base, good) == [], (good, lint.moved_away(base, good))     # feed matches now, label still differs: nothing new
    assert lint.moved_away(base, base) == [] and lint.moved_away({}, base) == []                                    # nothing changed; a function that matched before and has no item now
    assert lint.moved_away({}, st('cut')) and lint.moved_away(st('cut'), base) == []                                # items of a function that matched before count; items that go away do not
    rows = {r['name']: r for r in lint.lint_obj(CAND + '/cand_orig.o', CAND + '/cand_base.o')}; assert all('same' not in r for r in rows.values())      # the shared arguments are listed on request only
    for f in sorted(os.listdir(CAND)):                                                                          # hygiene as for the other fixtures
        b = open(CAND + '/' + f, 'rb').read(); t = scrub.binary_text(b, CAND + '/' + f) if b'\0' in b[:8192] else b.decode()
        for lab, rx in scrub.PATTERNS: assert not rx.search(t), (f, lab, rx.search(t).group(0))
        if b'\0' in b[:8192]: assert not re.findall(r'/[A-Za-z0-9_][A-Za-z0-9_.-]+(?:/[A-Za-z0-9_][A-Za-z0-9_.-]+)+', t) and len(b) < 8192, f

WIDE = os.path.join(os.path.dirname(demo.FIX), 'wide')

def f15_double_word_compares():
    """lint and 64-bit compares (fixtures/wide, built from wide.c in ARM and in Thumb-2 code): a function that gives up while LESS than a
    limit has passed against one that gives up once the limit has passed - the same calls, strings and constants, only the branch after
    the double-word compare (`cmp ; cmpeq`, `cmp ; it eq ; cmpeq`, `cmp ; sbcs`) goes the other way. That is found as grade B `call
    condition reversed`, unsigned and signed; with a small limit it stays grade C like any small constant. The same comparison laid out
    the other way round (opposite condition to the opposite block) is no finding, a 32-bit compare against a 64-bit one is another
    comparison (C), not a reversed one, and ARM against Thumb-2 code of the same source (`cmp #99` + ls against `cmp #100` + lo, the
    constant on the other side) agrees on every condition."""
    U = lambda rel, K: (rel + lint.WIDE, K)
    for o, w in (('wide_orig.o', 'wide_wip.o'), ('wide_t2_orig.o', 'wide_t2_wip.o')):
        rows = {x['name']: x for x in lint.lint_obj(WIDE + '/' + o, WIDE + '/' + w, all_funcs=True)}
        assert {n: r['grade'] for n, r in rows.items()} == dict(wait_unsigned='diff', wait_signed='diff', wait_layout='diff', wait_narrow='diff', wait_small='diff'), {n: r['grade'] for n, r in rows.items()}
        for name, lt, ge in (('wait_unsigned', U('u<', 1000), U('u>=', 1000)), ('wait_signed', U('<', 100000), U('>=', 100000))):
            d = rows[name]['diff']; assert set(d) == {'flip'} and rows[name]['top'] == 'B', (o, name, d)
            assert d['flip'] == ([('note', None, lt), ('ready', None, ge)], [('note', None, ge), ('ready', None, lt)]), (o, name, d['flip'])     # the note when LESS has passed / the next poll otherwise - and the other way round
        t = '\n'.join(lint.fmt_row(rows['wait_unsigned'])); assert 'B call condition reversed original only: note when (64-bit) u< 1000, ready when (64-bit) u>= 1000 | rebuilt only: note when (64-bit) u>= 1000' in t, t
        assert ('flip', 'o', 'note when (64-bit) < 0x186a0') in lint.keyset(rows['wait_signed']['diff']) and len(lint.keyset(rows['wait_signed']['diff'])) == 4
        assert rows['wait_layout']['diff'] == {} and rows['wait_layout']['top'] is None, rows['wait_layout']['diff']
        d = rows['wait_small']['diff']; assert set(d) == {'path'} and d['path'][0] == [('note', None, U('u<', 100)), ('ready', None, U('u>=', 100))] and rows['wait_small']['top'] == 'C', d
        d = rows['wait_narrow']['diff']; assert 'flip' not in d and d['path'] == ([('note', None, ('u>=', 1000)), ('ready', None, ('u<', 1000))], [('note', None, U('u>=', 1000)), ('ready', None, U('u<', 1000))]), d
    for a, b in (('wide_orig.o', 'wide_t2_orig.o'), ('wide_wip.o', 'wide_t2_wip.o'), ('wide_t2_orig.o', 'wide_orig.o')):     # the same source in the other instruction set: no condition differs
        for r in lint.lint_obj(WIDE + '/' + a, WIDE + '/' + b, all_funcs=True): assert not ({'flip', 'path', 'pathv', 'follow'} & set(r['diff'])), (a, b, r['name'], r['diff'])
    for f in ('wide_orig.o', 'wide_wip.o', 'wide_t2_orig.o', 'wide_t2_wip.o'): assert all(not r['diff'] for r in lint.lint_obj(WIDE + '/' + f, WIDE + '/' + f, all_funcs=True)), f
    O = fcmp.load(WIDE + '/wide_t2_orig.o'); A = fcmp.load(WIDE + '/wide_orig.o')
    def keys(X, n):
        F = lint.Fn(X, [i for m, i in X.func_syms() if m == n][0], X); F.run(); return sorted((k, P.mn) for k, P in F.wide.values()), sorted(v for o_, v in F.fk.items() if o_ in F.wide)
    assert keys(O, 'wait_unsigned') == ([('cmp64', 'cmp')], [('cmp64', 999, True)]) and keys(A, 'wait_unsigned') == ([('cmp64', 'cmp')], [('cmp64', 999, False)])     # Thumb-2 has the constant on the left (both words in registers)
    assert keys(O, 'wait_signed') == ([('cmp64s', 'cmp')], [('cmp64s', 99999, True)]) and keys(O, 'wait_small') == ([('cmp64', 'cmp')], [('cmp64', 100, False)]) and keys(A, 'wait_small')[1] == [('cmp64', 99, False)]
    assert keys(O, 'wait_narrow') == ([], []) and keys(fcmp.load(WIDE + '/wide_t2_wip.o'), 'wait_narrow')[1] == [('cmp64', 999, True)]
    for f in sorted(os.listdir(WIDE)):                                                                          # hygiene as for the other fixtures
        b = open(WIDE + '/' + f, 'rb').read(); t = scrub.binary_text(b, WIDE + '/' + f) if b'\0' in b[:8192] else b.decode()
        for lab, rx in scrub.PATTERNS: assert not rx.search(t), (f, lab, rx.search(t).group(0))
        if b'\0' in b[:8192]: assert not re.findall(r'/[A-Za-z0-9_][A-Za-z0-9_.-]+(?:/[A-Za-z0-9_][A-Za-z0-9_.-]+)+', t) and len(b) < 8192, f

VSRC = os.path.join(os.path.dirname(demo.FIX), 'vsrc')

def f16_value_sources():
    """lint value sources (fixtures/vsrc, built from vsrc.c in ARM soft-float and in Thumb-2 hard-float code): the two sides call the same
    functions with the same strings, yet a value comes from elsewhere. Found as grade B: an argument (the original passes 0 where
    the restoration passes a member - `argument source`, named by the format string of the call), the returned value (the result
    of a call against the start of the buffer - `return value source`), and a return without a value (`return;` after free(), the
    end of a double function after a call that leaves nothing in d0 - `return value undefined`; with soft float the same end shows
    as a return value source, r0:r1 being what the call left). Not found, though the bytes differ: the same value written two ways
    (a result known to be 0 after its test / the constant 0), one call with the format chosen before against two calls, ?: against
    if / else. A 0.0 that one side keeps in a floating-point register and the other stores as integer words is grade C, not a
    float constant difference. The float ABI is read from the object."""
    S = lambda t: ((0, ('s', t)),)
    for o, w, hard in (('vsrc_orig.o', 'vsrc_wip.o', False), ('vsrc_t2_orig.o', 'vsrc_t2_wip.o', True)):
        rows = {x['name']: x for x in lint.lint_obj(VSRC + '/' + o, VSRC + '/' + w, all_funcs=True)}; new = lambda n: {k: v for k, v in rows[n]['diff'].items() if k in ('asrc', 'rsrc', 'rundef')}
        assert set(rows) == {'note', 'reload', 'tail_of', 'level_of', 'status_of', 'known_zero', 'tails', 'pick', 'mood', 'clear_gain'}, sorted(rows)
        assert lint._hardfp(fcmp.load(VSRC + '/' + o)) is hard and lint._hardfp(fcmp.load(VSRC + '/' + w)) is hard
        assert all(rows[n]['grade'] == 'diff' for n in ('reload', 'tail_of', 'level_of', 'status_of', 'tails', 'clear_gain')), {n: r['grade'] for n, r in rows.items()}
        assert new('reload') == {'asrc': ([('note', S(b'reload start(%d)\n'), 1, ('c', 0))], [('note', S(b'reload start(%d)\n'), 1, ('ld', ('+', 4)))])} and rows['reload']['top'] == 'B', new('reload')
        assert ('asrc', 'o', "note(arg0='reload start(%d)\\n') arg1=0") in lint.keyset(rows['reload']['diff']) and ('asrc', 'r', "note(arg0='reload start(%d)\\n') arg1=[+0x4]") in lint.keyset(rows['reload']['diff'])
        assert new('tail_of') == {'rsrc': ([('r0', ('call', 'find_part', 0))], [('r0', ('c', 0)), ('r0', ('in', 0))])}, new('tail_of')
        assert new('status_of') == {'rundef': ([('r0', ('call', 'free', 0))], [])} and lint.keyset(rows['status_of']['diff']) == {('rundef', 'o', 'r0 after free()')}, new('status_of')
        if hard:
            assert new('level_of') == {'rundef': ([('d0', ('call', 'note', 'd'))], []), 'rsrc': ([], [('d0', ('flt', ('d', bytes(8))))])}, new('level_of')
            assert rows['clear_gain']['diff']['fint'] == ([('d', bytes(8))], []) and 'flt' not in rows['clear_gain']['diff'] and 'flt' not in rows['level_of']['diff'], rows['clear_gain']['diff']
            t = '\n'.join(lint.fmt_row(rows['level_of'])); assert 'B return value undefined original only: d0 after note()' in t and 'B return value source | rebuilt only: d0=0.0' in t and 'C float constant as integer' in t, t
        else:
            assert new('level_of') == {'rsrc': ([('r0', ('call', 'note', 0)), ('r1', ('call', 'note', 1))], [('r1', ('c', 0))])}, new('level_of')     # (r0 is 0 on both sides: the low word of -1.0)
        for n in ('note', 'known_zero', 'tails', 'pick', 'mood', 'clear_gain'): assert new(n) == {}, (o, n, new(n))
        assert not lint.keyset(rows['pick']['diff']) and not lint.keyset(rows['mood']['diff']) and not lint.keyset(rows['known_zero']['diff'])
        O = fcmp.load(VSRC + '/' + o); fo = lambda n: lint.raw_facts(O, O.funcs[n][0], O)
        assert lint._argwords(O, 'note')[:3] == (0, 4, 0) and lint._argwords(O, 'status_of')[:2] == (1, 0) and lint._argwords(O, 'reload')[:2] == (2, 0) and lint._argwords(O, 'put_mark') is None
        assert lint._novalue(O, 'note', 'd0') is hard and not lint._novalue(O, 'note', 'r0') and lint._novalue(O, 'free', 'r0') and not lint._novalue(O, 'find_part', 'r0')
        assert {(p_, d) for nm, sg, p_, d in fo('reload').asrc} == {(0, ('s', b'reload start(%d)\n')), (1, ('c', 0))}       # two words: the format and one conversion (no third register)
        assert {(p_, d) for nm, sg, p_, d in fo('known_zero').asrc if nm == 'note'} == {(0, ('s', b'same %d %d\n')), (1, ('c', 0)), (2, ('ld', ('+', 0)))}    # the result of same_word() is 0 here
        assert 'set' in fo('level_of').rk['d0' if hard else 'r0'] and ('call', 'note') in fo('level_of').rk['d0' if hard else 'r0'] and 'set' not in fo('note').rk.get('r0', ())
        assert ('d0' in fo('level_of').rk) is hard and ('call', 'free') in fo('status_of').rk['r0']
    for f in ('vsrc_orig.o', 'vsrc_wip.o', 'vsrc_t2_orig.o', 'vsrc_t2_wip.o'): assert all(not r['diff'] for r in lint.lint_obj(VSRC + '/' + f, VSRC + '/' + f, all_funcs=True)), f
    for a, b in (('vsrc_orig.o', 'vsrc_t2_orig.o'), ('vsrc_wip.o', 'vsrc_t2_wip.o'), ('vsrc_t2_orig.o', 'vsrc_orig.o')):       # the same source in the other instruction set: the same arguments
        for r in lint.lint_obj(VSRC + '/' + a, VSRC + '/' + b, all_funcs=True): assert 'asrc' not in r['diff'], (a, b, r['name'], r['diff']['asrc'])
    for f in sorted(os.listdir(VSRC)):                                                                          # hygiene as for the other fixtures
        b = open(VSRC + '/' + f, 'rb').read(); t = scrub.binary_text(b, VSRC + '/' + f) if b'\0' in b[:8192] else b.decode()
        for lab, rx in scrub.PATTERNS: assert not rx.search(t), (f, lab, rx.search(t).group(0))
        if b'\0' in b[:8192]: assert not re.findall(r'/[A-Za-z0-9_][A-Za-z0-9_.-]+(?:/[A-Za-z0-9_][A-Za-z0-9_.-]+)+', t) and len(b) < 8192, f

def f17_told_values_and_decided_branches():
    """lint value sources on hand-written code (fixtures/vsrc/paths.S, both sides assembled): a register that holds the result of a call
    is 0 behind the branch that tested it - passed on as the %d argument it reads `0`, against a member on the other side (the shape of
    a real case: one word of a 60-instruction-long argument list differs, nothing else does); the same register against the constant 0
    is no finding. The argument count of the call comes from its format string - the callee saves r2 and r3 with its first instruction,
    so its third argument is the format. A branch that an earlier one has decided (`cmp r4, #0 ; bne` ... `rsb r3, r4, #0 ; tst r5, r3 ;
    bne`: r3 is 0) has one edge only: the path facts are those of the code without the test."""
    P = VSRC + '/paths_orig.o'; Q = VSRC + '/paths_wip.o'
    rows = {x['name']: x for x in lint.lint_obj(P, Q, all_funcs=True)}
    assert {n: r['grade'] for n, r in rows.items()} == dict(say='match', reuse_zero='diff', zero_const='diff', decided='diff'), {n: r['grade'] for n, r in rows.items()}
    sg = ((0, ('c', 1)), (1, ('c', 255)), (2, ('s', b'start(%d)\n')))
    assert rows['reuse_zero']['diff'] == {'asrc': ([('say', sg, 3, ('c', 0))], [('say', sg, 3, ('ld', ('+', 4)))]), 'off': ([], [4])} and rows['reuse_zero']['top'] == 'B', rows['reuse_zero']['diff']
    assert lint.keyset(rows['reuse_zero']['diff']) == {('asrc', 'o', "say(arg0=1,arg1=255,arg2='start(%d)\\n') arg3=0"), ('asrc', 'r', "say(arg0=1,arg1=255,arg2='start(%d)\\n') arg3=[+0x4]")}
    assert rows['zero_const']['diff'] == {'small': ([], [0])} and not lint.keyset(rows['zero_const']['diff']) and rows['decided']['diff'] == {} and rows['say']['diff'] == {}, (rows['zero_const']['diff'], rows['decided']['diff'])
    O = fcmp.load(P); R = fcmp.load(Q)
    assert lint._argwords(O, 'say')[:3] == (0, 2, 0) and lint._hardfp(O) is False
    def facts(X, n):
        F = lint.Fn(X, [i for m, i in X.func_syms() if m == n][0], O); return F, F.run()
    Fo, fo = facts(O, 'decided'); Fr, fr = facts(R, 'decided')
    assert fo.guard == fr.guard and fo.after == fr.after and not any(g[2] == 'tst' for g in fo.guard) and len(Fo.ins) == len(Fr.ins) + 3, sorted(fo.guard, key=repr)
    assert {(p_, d) for nm, sg_, p_, d in facts(O, 'zero_const')[1].asrc} == {(p_, d) for nm, sg_, p_, d in facts(R, 'zero_const')[1].asrc} == {(0, ('c', 1)), (1, ('c', 255)), (2, ('s', b'start(%d)\n')), (3, ('c', 0))}
    for f in ('paths_orig.o', 'paths_wip.o'): assert all(not r['diff'] for r in lint.lint_obj(VSRC + '/' + f, VSRC + '/' + f, all_funcs=True)), f

EDGES = os.path.join(os.path.dirname(demo.FIX), 'edges')

def f18_branch_edges_and_traps():
    """lint value sources on hand-written code (fixtures/edges/edges.S: the "original" linked and as an object, and a restoration): what
    a branch tells about a value on each of its edges, and where a path ends. No finding where the two sides pass the same value
    written two ways - a register that `cmp.w r8, #1 ; itt ne ; ... ; beq` (Thumb-2) or `cmp r5, #2 ; beq` has told against the
    constant, in a block placed behind a path that ends in a trap (`udf`: nothing flows on from it); -1 behind `cmn r5, #1 ; beq`; a
    conditional run that an unconditional instruction interrupts and whose branch of the same condition leads on (`movlt r4, r5 ;
    ldr ... ; ldrlt ... ; blt`: on the taken edge r4 is r5, not what it held before); a pointer that is 0 on one way into a join and
    tested behind it (`subs r0, r5, #0 ; beq`: 0 is no source on the other side - the restoration sends the 0 way straight past
    the use); a pointer compared with an address (not that address on the unequal side, that address on the equal side - a number
    in the linked file, a relocated symbol in the object); free(p) with p possibly 0 against `if (p) free(p)`. The control - an
    argument that is 0 on one way with no test before the call - stays a grade B finding."""
    names = {'it_told', 'trap_arm', 'told_minus_one', 'split_run', 'tested_nonzero', 'not_shared', 'null_free', 'still_zero'}
    W = fcmp.load(EDGES + '/edges_wip.o'); arg = lambda X, n, L=None: {(nm, p, d) for nm, sg, p, d in lint.raw_facts(X, [i for m, i in X.func_syms() if m == n][0], L or X).asrc if p > 0 or nm == 'free'}
    for o in ('edges.elf', 'edges_orig.o'):
        rows = {x['name']: x for x in lint.lint_obj(EDGES + '/' + o, EDGES + '/edges_wip.o', all_funcs=True)}; new = lambda n: {k: v for k, v in rows[n]['diff'].items() if k in ('asrc', 'rsrc', 'rundef')}
        assert set(rows) == names and all(r['grade'] == 'diff' for r in rows.values()), {n: r['grade'] for n, r in rows.items()}
        for n in sorted(names - {'still_zero'}): assert new(n) == {}, (o, n, new(n))
        for n in ('it_told', 'trap_arm', 'told_minus_one', 'split_run', 'tested_nonzero', 'not_shared'): assert rows[n]['diff'] == {} and rows[n]['top'] is None, (o, n, rows[n]['diff'])
        sg = ((0, ('s', b'level %d\n')),)
        assert new('still_zero') == {'asrc': ([('printf', sg, 1, ('c', 0))], [])} and rows['still_zero']['top'] == 'B', new('still_zero')
        assert lint.keyset(rows['still_zero']['diff']) == {('asrc', 'o', "printf(arg0='level %d\\n') arg1=0")}, lint.keyset(rows['still_zero']['diff'])
        O = fcmp.load(EDGES + '/' + o); lk = o.endswith('.elf')
        assert arg(O, 'it_told') == arg(W, 'it_told', O) == {('printf', 1, ('c', 1))} and arg(O, 'trap_arm') == arg(W, 'trap_arm', O) == {('printf', 1, ('c', 2))}      # (not the 4 / the sum of the trap path)
        assert arg(O, 'told_minus_one') == arg(W, 'told_minus_one', O) == arg(O, 'split_run') == arg(W, 'split_run', O) == {('printf', 1, ('c', -1))}, arg(O, 'split_run')
        assert arg(O, 'tested_nonzero') == arg(W, 'tested_nonzero', O) == {('printf', 1, ('ld', ('+', 8))), ('printf', 1, ('ld', ('+', 16))), ('printf', 2, ('op', frozenset({('x',)})))}, arg(O, 'tested_nonzero')    # (computed from loaded values)
        adr = {d for nm, p, d in arg(O, 'not_shared') if nm == 'printf'}                                                 # the equal side: that address (a number that is also an address, in the linked file)
        assert {d for nm, p, d in arg(O, 'not_shared') if nm == 'free'} == {d for nm, p, d in arg(W, 'not_shared', O) if nm == 'free'} == {('ld', ('+', 0))}, arg(O, 'not_shared')
        assert len(adr) == 1 and (next(iter(adr))[2] if lk else next(iter(adr))) == ('g', 'empty_rep', 0) and (next(iter(adr))[0] == 'amb') is lk, adr
        assert arg(O, 'null_free') == {('free', 0, ('c', 0)), ('free', 0, ('call', 'malloc', 0))} and arg(W, 'null_free', O) == {('free', 0, ('call', 'malloc', 0))}       # the facts differ; free(0) is no finding
        Fo = lint.Fn(O, [i for m, i in O.func_syms() if m == 'it_told'][0], O)
        assert [I.flow for I in Fo.ins if I.k == 'udf'] == [('trap',)] and [I.thumb for I in Fo.ins if I.k == 'udf'] == [True]
        Fo = lint.Fn(O, [i for m, i in O.func_syms() if m == 'trap_arm'][0], O); assert [I.flow for I in Fo.ins if I.k == 'udf'] == [('trap',)]
    for f in ('edges.elf', 'edges_orig.o', 'edges_wip.o'): assert all(not r['diff'] for r in lint.lint_obj(EDGES + '/' + f, EDGES + '/' + f, all_funcs=True)), f
    assert all(not r['diff'] for r in lint.lint_obj(EDGES + '/edges.elf', EDGES + '/edges_orig.o', all_funcs=True))     # the linked file against its own object: the same facts
    for f in sorted(os.listdir(EDGES)):                                                                         # hygiene as for the other fixtures
        b = open(EDGES + '/' + f, 'rb').read(); t = scrub.binary_text(b, EDGES + '/' + f) if b'\0' in b[:8192] else b.decode()
        for lab, rx in scrub.PATTERNS: assert not rx.search(t), (f, lab, rx.search(t).group(0))
        if b'\0' in b[:8192]: assert not re.findall(r'/[A-Za-z0-9_][A-Za-z0-9_.-]+(?:/[A-Za-z0-9_][A-Za-z0-9_.-]+)+', t) and len(b) < 8192, f

ARGW = os.path.join(os.path.dirname(demo.FIX), 'argw')

def f19_argument_words():
    """lint call arguments on hand-written code (fixtures/argw/argw.S): a register beyond the argument words of a call that holds a
    constant at the call - set early for the other path - is no argument. The words of a call come from the prototype tables, else
    from the code of the function in the linked original where that is conclusive (set_mode reads r0 and r1; get_kind reads none),
    and from the parameter list of a mangled C++ name where the code leaves it open - Dev::send only hands its registers on to a
    jump through a pointer (one word read, up to three possible; the name says two) - or where there is no linked original. A
    function of which neither tells (forward: C, a jump through a pointer) is looked at in every word, as before. The real
    differences stay: send(1000) against send(2000), forward(.., .., 3000) against 4000."""
    O = fcmp.load(ARGW + '/argw.elf'); c = lambda v: ('c', v)
    assert lint._argwords(O, '_Z8set_modeih') == (2, 0, 0, 2) and lint._argwords(O, 'get_kind') == (0, 0, 0, 0) and lint._argwords(O, '_ZN3Dev4sendEi') == (1, 0, 0, 3) and lint._argwords(O, 'forward') == (0, 0, 0, 4)
    assert lint._mangled_words('_Z8set_modeih') == 2 == lint._mangled_words('_ZN3Dev4sendEi') and lint._mangled_words('forward') is None
    E = lint.Fn(O, O.funcs['early_half'][0], O)
    assert [E._argcap(n) for n in ('_Z8set_modeih', 'get_kind', '_ZN3Dev4sendEi', 'forward', 'strlen', 'printf', 'close')] == [2, 0, 2, 12, 1, 12, 1]
    rows = {x['name']: x for x in lint.lint_obj(ARGW + '/argw.elf', ARGW + '/argw_wip.o', all_funcs=True)}
    assert all(rows[n]['grade'] == 'diff' for n in ('early_half', 'kind_user', 'member_arg', 'forward_arg')), {n: r['grade'] for n, r in rows.items()}
    assert rows['early_half']['diff'] == {} == rows['kind_user']['diff'] and rows['early_half']['top'] is None, (rows['early_half']['diff'], rows['kind_user']['diff'])
    assert rows['member_arg']['diff'] == {'num': ([1000], [2000]), 'arg': ([('_ZN3Dev4sendEi', 1, c(1000))], [('_ZN3Dev4sendEi', 1, c(2000))])} and rows['member_arg']['top'] == 'B', rows['member_arg']['diff']
    assert rows['forward_arg']['diff'] == {'num': ([3000], [4000]), 'arg': ([('forward', 2, c(3000))], [('forward', 2, c(4000))])}, rows['forward_arg']['diff']
    fo = lambda n: lint.raw_facts(O, O.funcs[n][0], O)
    assert not any(q[2] == c(16944) for q in fo('early_half').arg | fo('member_arg').arg) and c(16944) not in fo('early_half').val      # the half is no argument and no value of its own
    obj = {x['name']: x for x in lint.lint_obj(ARGW + '/argw_orig.o', ARGW + '/argw_wip.o', all_funcs=True)}         # no linked original: the names still tell, the code of a C function is not there
    assert obj['early_half']['diff'] == {} and obj['kind_user']['diff'] == {'arg': ([('get_kind', 0, c(4660))], [])} and ('_ZN3Dev4sendEi', 2, c(16944)) not in obj['member_arg']['diff']['arg'][0], (obj['kind_user']['diff'], obj['member_arg']['diff'])
    for f in ('argw.elf', 'argw_orig.o', 'argw_wip.o'): assert all(not r['diff'] for r in lint.lint_obj(ARGW + '/' + f, ARGW + '/' + f, all_funcs=True)), f
    assert all(not r['diff'] for r in lint.lint_obj(ARGW + '/argw.elf', ARGW + '/argw_orig.o', all_funcs=True))
    for f in sorted(os.listdir(ARGW)):                                                                          # hygiene as for the other fixtures
        b = open(ARGW + '/' + f, 'rb').read(); t = scrub.binary_text(b, ARGW + '/' + f) if b'\0' in b[:8192] else b.decode()
        for lab, rx in scrub.PATTERNS: assert not rx.search(t), (f, lab, rx.search(t).group(0))
        if b'\0' in b[:8192]: assert not re.findall(r'/[A-Za-z0-9_][A-Za-z0-9_.-]+(?:/[A-Za-z0-9_][A-Za-z0-9_.-]+)+', t) and len(b) < 8192, f

SLOTS = os.path.join(os.path.dirname(demo.FIX), 'slots')

def f20_locals_slots_and_bit_tests():
    """lint v10 (fixtures/slots: slots.c and bits.c built in ARM and Thumb-2 code, spill.S hand-written). Which local: both sides pass
    the address of a local to the same call, but another one - the buffer the first snprintf fills against the one the other two
    fill; a stack position says nothing across two builds, the other arguments the local is tell (grade B, each side named by
    such a role); the same locals in another frame are no finding. A stack slot of the function's own is followed per path to the
    stores that reach the load - also where no slot is trusted across a call (the function hands out one of two locals): three
    calls read the spilled pointer back, on one way the original passes table + index (and uses the slot again); computed from a
    loaded pointer is not the argument + offset the other side passes (grade B), while an element of an array inside the object
    (computed from that argument) still is no finding. A value read back from its slot is the constant the branch behind the store
    told; registers put away and read back through another register (`stm r4, {...}` / `ldm r4, {...}`) are stack slots, not loads
    through a pointer. One bit test in two shapes reads the same: `tst` against a flag-setting shift (bit by sign or by carry, low bits, top
    bits), against a compare with 0 of an extracted field - and its mask is no integer constant on one side only; another bit is
    still a difference."""
    S = lambda *a: tuple((i, (('s', v) if isinstance(v, bytes) else ('c', v))) for i, v in a)
    for o, w in (('slots_orig.o', 'slots_wip.o'), ('slots_t2_orig.o', 'slots_t2_wip.o')):
        rows = {x['name']: x for x in lint.lint_obj(SLOTS + '/' + o, SLOTS + '/' + w, all_funcs=True)}
        assert {n: r['grade'] for n, r in rows.items()} == dict(is_free='match', launch='diff', launch_same='diff', place='diff', place_same='match'), {n: r['grade'] for n, r in rows.items()}
        note = ('note', S((0, b'launch line : %s\n')), 1)
        assert rows['launch']['diff'] == {'asrc': ([note + (('&', ('snprintf', S((1, 128), (2, b'%s/bin/%s')), 0)),)], [note + (('&', ('snprintf', S((1, 160), (2, b'%s &')), 0)),)])} and rows['launch']['top'] == 'B', rows['launch']['diff']
        assert lint.keyset(rows['launch']['diff']) == {('asrc', 'o', "note(arg0='launch line : %s\\n') arg1=&local (arg0 of snprintf(arg1=128,arg2='%s/bin/%s'))"),
                                                       ('asrc', 'r', "note(arg0='launch line : %s\\n') arg1=&local (arg0 of snprintf(arg1=160,arg2='%s &'))")}, lint.keyset(rows['launch']['diff'])
        assert rows['launch_same']['diff'] == {} and rows['place_same']['diff'] == {} and rows['place']['diff']['asrc'] == ([('is_free', None, 1, ('op',))], []), (rows['launch_same']['diff'], rows['place']['diff'])
        assert ('asrc', 'o', 'is_free arg1=computed') in lint.keyset(rows['place']['diff'])
        O = fcmp.load(SLOTS + '/' + o); R = fcmp.load(SLOTS + '/' + w); fo = lambda X, n: lint.raw_facts(X, X.funcs[n][0], O)
        loc = lambda X, n: {(nm, sg[-1][1][1] if sg else None, p_): d[0] for nm, sg, p_, d in fo(X, n).aloc}
        assert {d for nm, sg, p_, d in fo(O, 'launch').asrc if nm == 'snprintf' and p_ == 0} == {('&',)} and len({d for nm, sg, p_, d in fo(O, 'launch').aloc if nm == 'snprintf' and p_ == 0}) == 2     # the source stays `&local`; which local is a fact of its own
        a, b = loc(O, 'launch_same'), loc(R, 'launch_same')                                    # the frames differ, the roles do not
        assert set(a) == set(b) and len(set(a.values())) == len(set(b.values())) == 2 and set(a.values()) != set(b.values()) and all(isinstance(v, int) for v in list(a.values()) + list(b.values())), (a, b)
        assert {k for k in a if a[k] == a[('snprintf', b'%s/etc/%s', 0)]} == {k for k in b if b[k] == b[('snprintf', b'%s/etc/%s', 0)]} and len({k for k in a if a[k] == a[('snprintf', b'%s/etc/%s', 0)]}) == 4, (a, b)
        assert {d for nm, sg, p_, d in fo(O, 'place').asrc if p_ == 1} == {('off', ('in', 0), 124), ('op', frozenset({('x',), ('in', 1)}))} and {d for nm, sg, p_, d in fo(R, 'place').asrc if p_ == 1} == {('off', ('in', 0), 124)}     # (from a loaded pointer and the index)
        assert ('op', frozenset({('in', 0), ('in', 1)})) in {d for nm, sg, p_, d in fo(O, 'place_same').asrc if p_ == 1}       # an element of the array inside the object: computed from that argument
    for a, b in (('slots_orig.o', 'slots_t2_orig.o'), ('slots_wip.o', 'slots_t2_wip.o'), ('slots_t2_orig.o', 'slots_orig.o')):     # the same source in the other instruction set: the same locals
        for r in lint.lint_obj(SLOTS + '/' + a, SLOTS + '/' + b, all_funcs=True): assert 'asrc' not in r['diff'], (a, b, r['name'], r['diff']['asrc'])
    # hand-written: a spill slot read on three ways and used again on the fourth; a value read back from its slot behind the test; shifts that test a bit
    P = SLOTS + '/spill_orig.o'; Q = SLOTS + '/spill_wip.o'; rows = {x['name']: x for x in lint.lint_obj(P, Q, all_funcs=True)}
    assert {n: r['grade'] for n, r in rows.items()} == dict(is_listed='match', seek_name='diff', keep_status='diff', keep_three='diff', shift_flag='diff', top_bits='diff', sign_bit='diff', other_bit='diff'), {n: r['grade'] for n, r in rows.items()}
    assert rows['seek_name']['diff'] == {'asrc': ([('is_listed', S((2, 1)), 1, ('op',))], [])} and lint.keyset(rows['seek_name']['diff']) == {('asrc', 'o', 'is_listed(arg2=1) arg1=computed')}, rows['seek_name']['diff']
    assert rows['keep_status']['diff'] == {} and rows['shift_flag']['diff'] == {} and rows['top_bits']['diff'] == {} and rows['sign_bit']['diff'] == {'small': ([], [0])}, [rows[n]['diff'] for n in ('keep_status', 'shift_flag', 'top_bits', 'sign_bit')]
    assert rows['other_bit']['diff'] == {'num': ([], [1024]), 'path': ([('mark', None, ('&==0', 512))], [('mark', None, ('&==0', 1024))])}, rows['other_bit']['diff']
    O = fcmp.load(P); R = fcmp.load(Q)
    def facts(X, n):
        F = lint.Fn(X, [i for m, i in X.func_syms() if m == n][0], O); return F, F.run()
    Fo, fo = facts(O, 'seek_name'); Fr, fr = facts(R, 'seek_name'); a1 = lambda f: {d for nm, sg, p_, d in f.asrc if p_ == 1}
    assert Fo.escaped and Fo.slow is None and Fo.slowk == Fr.slowk == -84 and lint._argwords(O, 'is_listed')[:2] == (3, 0)        # one of two locals is handed out: no slot survives a call
    assert a1(fo) == {('off', ('in', 0), 64), ('op', frozenset({('x',)}))} and a1(fr) == {('off', ('in', 0), 64)}, (a1(fo), a1(fr))    # ... and still no load reads `[stack]`
    assert {x for x in facts(O, 'keep_status')[1].rsrc if x[0] == 'r0'} == {x for x in facts(R, 'keep_status')[1].rsrc if x[0] == 'r0'} == {('r0', ('c', -1)), ('r0', ('c', 0)), ('r0', ('call', 'next_index', 0))}
    k3 = lambda X: {(p_, d) for nm, sg, p_, d in facts(X, 'keep_three')[1].asrc}                # slots written and read through r4: content of the stack (not `[?]`, a load through a pointer)
    assert rows['keep_three']['diff'] == {} and k3(O) == {(0, ('ld', ('stk',))), (1, ('ld', ('stk',))), (2, ('ld', ('stk',)))} and k3(R) == {(0, ('in', 0)), (1, ('in', 1)), (2, ('in', 2))}, (rows['keep_three']['diff'], k3(O), k3(R))
    fk = lambda X, n: sorted(facts(X, n)[0].fk.values(), key=repr)
    assert fk(O, 'shift_flag') == [('lsr', 10, False)] and fk(R, 'shift_flag') == [('tst', 512, False)] and fk(O, 'sign_bit') == [('lsl', 1, False)] and fk(O, 'top_bits') == [('lsr', 24, False)]
    assert ('weak', ('c', 512)) in facts(O, 'shift_flag')[1].val and ('c', 512) in facts(R, 'shift_flag')[1].val and ('weak', ('c', -16777216)) in facts(O, 'top_bits')[1].val
    # compiled: every test of bits.c reads the same in ARM (tst, movs with a shift) and in Thumb-2 (lsls + bmi / bpl, ubfx + cbnz, lsrs + bne)
    names = {'on_flag', 'off_flag', 'low_bits', 'high_part', 'both_flags', 'kept', 'on_flag_wip'}
    for a, b in (('bits_orig.o', 'bits_t2_orig.o'), ('bits_t2_orig.o', 'bits_orig.o'), ('bits_wip.o', 'bits_t2_wip.o')):
        rows = {x['name']: x for x in lint.lint_obj(SLOTS + '/' + a, SLOTS + '/' + b, all_funcs=True)}
        assert set(rows) == names and all(r['grade'] == 'diff' and r['diff'] == {} for r in rows.values()), (a, b, {n: r['diff'] for n, r in rows.items() if r['diff']})
    X = fcmp.load(SLOTS + '/bits_t2_orig.o'); A = fcmp.load(SLOTS + '/bits_orig.o')
    def keys(Y, n):
        F = lint.Fn(Y, Y.funcs[n][0], Y); F.run(); return sorted(F.fk.values(), key=repr)
    assert keys(X, 'on_flag') == [('lsl', 22, False)] and keys(A, 'on_flag') == [('tst', 512, False)] and keys(X, 'low_bits') == [('tst0', 4095, False)] and keys(A, 'low_bits') == [('lsl', 20, False)], (keys(X, 'on_flag'), keys(X, 'low_bits'), keys(A, 'low_bits'))
    assert keys(X, 'high_part') == keys(A, 'high_part') == [('lsr', 5, False)] and ('lsl', 15, False) in keys(X, 'kept') and ('tst', 65536, False) in keys(A, 'kept')
    for a, b, num in (('bits_orig.o', 'bits_t2_wip.o', ([512], [])), ('bits_t2_orig.o', 'bits_wip.o', ([], [256])), ('bits_orig.o', 'bits_wip.o', ([512], [256])), ('bits_t2_orig.o', 'bits_t2_wip.o', ([], []))):
        rows = {x['name']: x for x in lint.lint_obj(SLOTS + '/' + a, SLOTS + '/' + b, all_funcs=True)}; d = rows['on_flag_wip']['diff']       # another bit: found in every pairing
        assert d['path'] == ([('mark', None, ('&!=0', 512))], [('mark', None, ('&!=0', 256))]) and d.get('num', ([], [])) == num and set(d) <= {'path', 'num'}, (a, b, d)
        assert all(not r['diff'] for n, r in rows.items() if n != 'on_flag_wip'), (a, b)
    for f in sorted(x for x in os.listdir(SLOTS) if x.endswith('.o')): assert all(not r['diff'] for r in lint.lint_obj(SLOTS + '/' + f, SLOTS + '/' + f, all_funcs=True)), f
    for f in sorted(os.listdir(SLOTS)):                                                                         # hygiene as for the other fixtures
        b = open(SLOTS + '/' + f, 'rb').read(); t = scrub.binary_text(b, SLOTS + '/' + f) if b'\0' in b[:8192] else b.decode()
        for lab, rx in scrub.PATTERNS: assert not rx.search(t), (f, lab, rx.search(t).group(0))
        if b'\0' in b[:8192]: assert not re.findall(r'/[A-Za-z0-9_][A-Za-z0-9_.-]+(?:/[A-Za-z0-9_][A-Za-z0-9_.-]+)+', t) and len(b) < 8192, f

ORDER = os.path.join(os.path.dirname(demo.FIX), 'order')
def f21_branch_targets_and_block_order():
    """cmp -d: the diff line count d aligns the instructions and does not see where a branch inside the function leads - that is counted
    apart (bt), so the same instructions in another block order are not read as 'alignment only': d0 bt4 for two exchanged blocks of
    equal instructions, d0 bt2 for the same behind a tbb table, d0 bt1 for one branch to another label, pool2 for two literals in
    the other pool order. Code only one side has does not move the places behind it (d1 bt0, d2 bt0), and a function that is
    alignment only (grade align) has d0 bt0 - as every match has, a function that calls itself included. Linked original and relocatable
    original give the same counts."""
    want = dict(swap_cold=('diff', 0, 4, 0, True), swap_tbb=('diff', 0, 2, 0, True), retarget=('diff', 0, 1, 0, False), extra_head=('diff', 1, 0, None, False),
                pool_order=('diff', 0, 0, 2, False), grow=('diff', 2, 0, None, False), pad_only=('align', 0, 0, 0, False), recur=('diff', 1, 0, None, False))
    for o in ('order.elf', 'order_orig.o'):
        r = fcmp.compare_obj(ORDER + '/' + o, ORDER + '/order_wip.o', diff=True); by = {x['name']: x for x in r['funcs']}
        got = {n: (x['grade'], x['diff'], x['bt'], x['pool'], x['bt_swap']) for n, x in by.items()}; assert got == want, (o, got)
        assert by['swap_cold']['why'] == 'target' and by['swap_tbb']['why'] == 'table' and by['pool_order']['why'] == 'lit'
        assert [(s['at'], s['to'], s['rto']) for s in by['swap_cold']['bt_sites']] == [(12, 36, 44), (24, 44, 36), (40, 16, 28), (48, 28, 16)], by['swap_cold']['bt_sites']
        assert [(s['at'], s['why'], s['to'], s['rto']) for s in by['swap_tbb']['bt_sites']] == [(10, 'table', 12, 18), (11, 'table', 18, 12)], by['swap_tbb']['bt_sites']
        assert by['swap_cold']['layout'] == 'the same instructions, 4 branch targets differ: blocks of equal instructions are in another order - not alignment', by['swap_cold']['layout']
        assert by['retarget']['layout'] == 'the same instructions, 1 branch target differs: the branches lead to another place of the function - not alignment', by['retarget']['layout']
        assert by['pool_order']['layout'] == 'the same instructions and branch targets, 2 literal loads use another pool slot (pool order)' and by['grow']['layout'] == '' == by['pad_only']['layout']
        t = fcmp.fmt(r)
        for k in ('DIFF @+0xc(target) d0 bt4  {the same instructions, 4 branch targets differ', 'DIFF @+0x18(bytes) d1 bt0\n', 'ALIGN d0 bt0  [alignment only', 'd0 bt0 pool2  {the same instructions and branch targets'): assert k in t, (o, k, t)
        d = fcmp.difflines(ORDER + '/' + o, ORDER + '/order_wip.o', list(want))               # what a search minimises: d + bt + pool (so exchanged blocks are not 'diff 0')
        assert {n: v[2:] for n, v in d.items()} == dict(swap_cold=(4, 0, 4, 0), swap_tbb=(2, 0, 2, 0), retarget=(1, 0, 1, 0), extra_head=(1, 1, 0, 0), pool_order=(2, 0, 0, 2), grow=(2, 2, 0, 0), pad_only=(0, 0, 0, 0), recur=(1, 1, 0, 0)), d      # (recur: the call of itself is not a difference)
        assert 'd0' not in fcmp.fmt(fcmp.compare_obj(ORDER + '/' + o, ORDER + '/order_wip.o'))                 # without -d nothing is counted
    for a in ('order.elf', 'order_orig.o', 'order_wip.o'):                                    # a file against itself: every function matches, nothing is counted
        r = fcmp.compare_obj(ORDER + '/' + a, ORDER + '/' + a, diff=True); assert r['count']['match'] == len(r['funcs']) >= 8 and not any('diff' in x for x in r['funcs']), a
    r = fcmp.compare_obj(ORDER + '/order.elf', ORDER + '/order_orig.o', diff=True); assert r['count']['match'] == 8, r['count']
    O = fcmp.load(ORDER + '/order.elf'); Q = fcmp.load(ORDER + '/order_orig.o')                           # every function that matches is 0 away - also the one that calls itself
    for n_, si in Q.func_syms(): x = fcmp.body_diff(O.body(O.funcs[n_][0]), Q.body(si), True); assert (x['d'], x['bt'], x['pool'], x['total']) == (0, 0, 0, 0), (n_, x)
    # the strict comparison (the grades) is what it was: with no alignment given the places are compared by their ordinals
    P = fcmp.Pair(None, None); assert P.cols is None and P.teq(None, (3, 0), None, (3, 0)) and not P.teq(None, (3, 0), None, (4, 0)) and P.teq(None, None, None, None) and not P.teq(None, None, None, (0, 0))
    r = fcmp.compare_obj(ELF, demo.fix('codec.o'), diff=True); by = {x['name']: x for x in r['funcs']}        # the demo CU: the function that is alignment only has d0 bt0
    assert (by['gain_of']['grade'], by['gain_of']['diff'], by['gain_of']['bt'], by['gain_of']['pool']) == ('align', 0, 0, 0) and by['find_slot']['diff'] > 0 and 'diff' not in by['grow_len']
    for f in sorted(os.listdir(ORDER)):                                                                           # hygiene as for the other fixtures
        b = open(ORDER + '/' + f, 'rb').read(); t = scrub.binary_text(b, ORDER + '/' + f) if b'\0' in b[:8192] else b.decode()
        for lab, rx in scrub.PATTERNS: assert not rx.search(t), (f, lab, rx.search(t).group(0))
        if b'\0' in b[:8192]: assert not re.findall(r'/[A-Za-z0-9_][A-Za-z0-9_.-]+(?:/[A-Za-z0-9_][A-Za-z0-9_.-]+)+', t) and len(b) < 8192, f

SCOPES = os.path.join(os.path.dirname(demo.FIX), 'scopes')

def f22_scope_trees():
    """The scope trees of the debug information (fixtures/scopes: scopes.c compiled as it is - linked and relocatable - and as a
    restoration that differs in one way per function, with -g1): a call that sits on another line, the same call sites in another
    order, a call inlined on one side only, a nested scope the debug information keeps (a call without a prototype declares the
    function there) and an inlined callee declared on another line are found, counted per kind and named - in functions whose
    bytes match, which no line row tells. The functions are paired by address, in the object by section and offset; the original
    against its own object agrees; fcmp.fmt says it behind the grade and keeps such a function under only_bad."""
    from .. import scopes
    want = dict(call_line=('match', 1, 0, 0, ['line']), call_order=('diff', 1, 0, 0, ['order']), extra_block=('match', 0, 1, 0, ['block']),
                inline_only=('match', 1, 0, 0, ['inline']), decl_line=('match', 0, 0, 1, ['decl']))
    for o in ('scopes.elf', 'scopes_orig.o'):
        r = scopes.compare(SCOPES + '/' + o, SCOPES + '/scopes_wip.o', cache=False); F = r['funcs']
        assert {n: (d['grade'], d['calls'], d['blocks'], d['decls'], d['kinds']) for n, d in F.items()} == want and r['paired'] == 6 and 'same' not in F, (o, F)
        assert all(d['extents'] == 0 and len(d['dig']) == 8 for d in F.values())
        assert F['call_line']['detail'] == ['call line   twice +0x8  original scopes.c:36 | rebuilt scopes.c:34'] and F['call_line']['by'] == 'offset', F['call_line']['detail']      # (the same bytes: paired - and counted - by offset)
        assert F['call_order']['detail'] == ['call order  original: twice:43 pick:43 twice:19 | rebuilt: pick:43 twice:19 twice:43', 'call moved  twice @scopes.c:43  original: call site 1 of 3 | rebuilt: 3 of 3'], F['call_order']['detail']
        assert F['inline_only']['detail'] == ['- twice @scopes.c:58  (the original alone has it)'] and F['decl_line']['detail'] == ['declared    moved  original scopes.c:24 | rebuilt scopes.c:22']
        assert F['extra_block']['detail'][0].startswith('lexical block  in the scope of the function: original 0 | rebuilt 1') and 'without a prototype' in F['extra_block']['detail'][0]
        assert scopes.totals(F) == dict(calls=[3, 3], blocks=[1, 1], extents=[0, 0], decls=[1, 1]) and scopes.cells(scopes.totals(F)) == ('3/3', '1/1/0')
        assert scopes.compare(SCOPES + '/' + o, SCOPES + '/scopes_orig.o', cache=False) == dict(paired=6, funcs={}, unpaired=0), o        # the original against its own object
        res = fcmp.compare_obj(SCOPES + '/' + o, SCOPES + '/scopes_wip.o'); assert scopes.attach(SCOPES + '/' + o, SCOPES + '/scopes_wip.o', res, cache=False) is not None
        t = fcmp.fmt(res, only_bad=True)
        for k in ('MATCH  <calls 1 (line)>', 'DIFF @+0x0(bytes)  <calls 1 (order)>', 'MATCH  <blocks 1>', 'MATCH  <decls 1>', 'MATCH  <calls 1 (inline)>',
                  'debug scopes: inline call sites differ in 3 function(s) (3 site(s)), lexical blocks in 1 (1), declaration lines in 1 (1), extents in 0 (0)  - of 6 function(s)'): assert k in t, (o, k, t)
        tc = fcmp.fmt(res, only_bad=True, calls=True)                                                                       # the same bytes: the call site paired by the offset its code begins at - the call line the original has at that very call
        assert 'same ' not in t and 'call line   twice' not in t and '      call line   twice +0x8  original scopes.c:36 | rebuilt scopes.c:34' in tc and '      by offset   1 of 1 call site(s) pair with the original' in tc and 'sites       original' not in tc, tc
        bs = F['call_line']['bysite']; assert (bs['sites'], bs['paired'], bs['line'], bs['moved'], bs['only']) == ([1, 1], 1, 1, 0, [0, 0]) and 'bysite' not in F['call_order'] and 'bysite' not in F['inline_only'], bs      # (code that differs, a site without a partner: the reading by order)
        r2 = fcmp.compare_obj(SCOPES + '/' + o, SCOPES + '/scopes_wip.o'); scopes.attach(SCOPES + '/' + o, SCOPES + '/scopes_wip.o', r2, cache=False, tables='all'); S = {x['name']: x['sites'] for x in r2['funcs'] if x.get('sites')}
        assert set(S) == set(want) | {'same'} and S['call_line']['by'] == 'offset' and [(x['o'], x['r'], x['callee'], x['orig'], x['rebuilt'], x['at'], x['marks']) for x in S['call_line']['rows']] == [(1, 1, 'twice', 'scopes.c:36', 'scopes.c:34', [8, 8], ['line'])], S['call_line']
        assert S['call_order']['by'] == 'order' and [(x['o'], x['r'], x['marks']) for x in S['call_order']['rows']] == [(1, 3, ['moved']), (2, 1, []), (3, 2, [])] and [x['marks'] for x in S['inline_only']['rows']] == [['original only']]
        assert [(x['kind'], x['marks']) for x in S['extra_block']['rows']] == [('B', ['rebuilt only']), ('I', [])] and all(not x['marks'] for x in S['same']['rows']) and len(S['same']['rows']) == 3
        ts = fcmp.fmt(r2, only_bad=True, sites=True); assert 'sites       original 1 | rebuilt 1 inlined call site(s), paired by where their code begins' in ts and 'paired by their order (the code differs' in ts and 'scopes.c:36 | scopes.c:34' in ts, ts
        assert '<' not in fcmp.fmt(fcmp.compare_obj(SCOPES + '/' + o, SCOPES + '/scopes_wip.o'))                                   # nothing is said where nobody asked for the trees
    T = scopes.parse(SCOPES + '/scopes.elf'); R = scopes.parse(SCOPES + '/scopes_wip.o')
    assert T['dwarf'] and all(k[0] is None for k in T['funcs']) and all(isinstance(k[0], int) for k in R['funcs']) and len(T['funcs']) == len(R['funcs']) == 6
    same = next(v for v in T['funcs'].values() if v['name'] == 'same')                                                            # a nested call site: pick > twice, then twice
    assert [(e[0], e[1], e[2], e[3], e[4], e[7]) for e in same['ents']] == [(1, 1, 'I', 'pick', 'scopes.c:28', -1), (2, 2, 'I', 'twice', 'scopes.c:19', 0), (1, 1, 'I', 'twice', 'scopes.c:28', -1)], same['ents']
    assert same['decl'] == 'scopes.c:28' and not same['abs'] and all(e[5] in ('scopes.c:18', 'scopes.c:19') and e[6] for e in same['ents'])
    assert scopes.compare(demo.fix('demo.elf'), demo.fix('util.o'), cache=False)['funcs'] == {}                                    # the demo CUs that are restored completely agree here too
    assert scopes.compare(SCOPES + '/scopes.elf', os.path.join(os.path.dirname(demo.FIX), 'order', 'order_wip.o'), cache=False) is None      # an object without debug information: nothing to compare
    for f in sorted(os.listdir(SCOPES)):                                                                                           # hygiene: the only path inside is the directory the fixture was compiled in
        b = open(SCOPES + '/' + f, 'rb').read(); t = scrub.binary_text(b, SCOPES + '/' + f) if b'\0' in b[:8192] else b.decode()
        for lab, rx in scrub.PATTERNS: assert not rx.search(t), (f, lab, rx.search(t).group(0))
        if b'\0' in b[:8192]: assert set(re.findall(r'/[A-Za-z0-9_][A-Za-z0-9_.-]+(?:/[A-Za-z0-9_][A-Za-z0-9_.-]+)+', t)) <= {'/src/scopes'} and len(b) < 8192, (f, len(b))

CASES = os.path.join(os.path.dirname(demo.FIX), 'cases')

def f23_jump_tables():
    """The jump tables of a function (fixtures/cases: cases.c compiled as it is - linked and relocatable - and as a restoration
    that differs in one way per function, with -g1): which case value leads to which body, what the body does, the source lines
    it stands on - and from the lines the order the case bodies are written in. `order` has every body at its case and the
    bodies of case 0 and case 1,2 written the other way round: the source order differs, the values and the content agree.
    `labels` has two case labels exchanged: the content of the two bodies is exchanged (another program). `same` agrees,
    `plain` (two cases: compares) has no table. Without the line tables the bodies are paired by content alone."""
    from .. import switches as SW
    for o in ('cases.elf', 'cases_orig.o'):
        r = SW.compare(CASES + '/' + o, CASES + '/cases_wip.o', cache=False)
        assert set(r) == {'same', 'order', 'labels'} and all(len(T) == 1 for T in r.values()), (o, sorted(r))
        d = r['order'][0]; B = {x['label']: x for x in d['bodies']}
        assert d['flags'] == ['order'] and d['n'] == [6, 6] and d['low'] == [0, 0] and set(B) == {'0', '1,2', '3', '4', '5', 'default'} and d['at'][0] == d['at'][1], (o, d['flags'], sorted(B))
        assert d['order']['orig'][:3] == ['1,2', '0', '3'] and d['order']['rebuilt'][:3] == ['0', '1,2', '3'] and not d['order']['same'] and d['order']['file'] == ['cases.c', 'cases.c'] and d['layout']['same'], d['order']
        assert B['0']['orig']['lines'][0] > B['1,2']['orig']['lines'][0] and B['0']['rebuilt']['lines'][0] < B['1,2']['rebuilt']['lines'][0] and B['3']['orig']['lines'] == B['3']['rebuilt']['lines']
        assert B['0']['sim'] == 1.0 and '#101' in B['0']['orig']['content'] and '#201' in B['1,2']['rebuilt']['content'] and any(c.startswith('note()') for c in B['0']['orig']['content']) and not any(x.get('content_of') or x.get('rlabel') for x in d['bodies'])
        assert B['0']['orig']['at'] == B['0']['rebuilt']['at'] and B['default']['default'] and B['1,2']['values'] == [1, 2]                                    # (the layout is the same here: the compiler sorts these bodies by value)
        assert 'SOURCE ORDER differs: the case bodies of the original stand in the order 1,2 → 0 → 3 → 4 → 5 → default, those of the rebuild 0 → 1,2 → 3 → 4 → 5 → default' in d['text'], d['text']
        e = r['labels'][0]; L = {x['label']: x for x in e['bodies']}
        assert 'content' in e['flags'] and L['0']['content_of'] == '1' and L['1']['content_of'] == '0' and not L['2'].get('content_of') and L['0']['sim'] < 0.6, (o, e['flags'], L['0'])
        assert 'CONTENT: case 0 of the rebuild has the content of case 1 of the original; case 1 of the rebuild has the content of case 0 of the original - the case labels are exchanged (another program)' in e['text']
        g = r['same'][0]; assert g['flags'] == [] and g['order']['same'] and g['order']['orig'] == ['0', '1', '2', '3', '4', '5', 'default'] and g['text'].startswith('source order as in the original (0 → 1 → 2')
        T = '\n'.join(SW.fmt(r['order'])); assert 'switch 1    at +0x8 | +0x8 (original | rebuilt): values 0..5, 6 bodies, lines of cases.c' in T and 'first lines, original: 1,2@' in T and 'first lines, rebuilt:  0@' in T, T
        assert SW.brief(r['order']) == 'tables 1 (source order differs)' and 'another order in the source in 2: labels, order' in SW.summary(r) and 'exchanged in 1: labels' in SW.summary(r)
        res = fcmp.compare_obj(CASES + '/' + o, CASES + '/cases_wip.o'); SW.attach(CASES + '/' + o, CASES + '/cases_wip.o', res, cache=False)
        by = {x['name']: x for x in res['funcs']}; assert 'cases' in by['order'] and 'cases' not in by['plain'] and by['same']['grade'] == 'match', sorted(by)
        t = fcmp.fmt(res, only_bad=True, cases=True); assert '{tables 1 (source order differs)}' in t and 'SOURCE ORDER differs' in t and '\nsame ' not in t and '{tables' not in fcmp.fmt(res), t
        n = SW.compare(CASES + '/' + o, CASES + '/cases_wip.o', cache=False, lines=False)                                                                     # without line tables: values and content, no source order
        assert n['order'][0]['order'] is None and n['order'][0]['flags'] == [] and 'no line table to read the source order from' in n['order'][0]['text'] and 'content' in n['labels'][0]['flags'] and 'order' not in n['labels'][0]['flags']
        assert SW.compare(CASES + '/' + o, CASES + '/cases_orig.o', cache=False)['order'][0]['flags'] == []                                                      # the original against its own object
    X = fcmp.load(CASES + '/cases.elf'); S = SW.Side(X, X.funcs['order'][0], X); tb = S.tables[0]                                                              # the table itself: `cmp r0, #5 ; ldrls pc, [pc, r0, lsl #2]`
    assert (tb['n'], tb['low'], tb['reg'], len(set(tb['entries']))) == (6, 0, 0, 5) and tb['default'] is not None and tb['entries'][1] == tb['entries'][2]
    Bd = SW.bodies(S.F, tb, S.S, S.at); assert [SW.label(b) for b in Bd] == ['0', '1,2', '3', '4', '5', 'default'] and all(b['ins'] and not b['from'] for b in Bd[:5])
    assert not SW.Side(X, X.funcs['plain'][0], X).tables and not [f for f in os.listdir(CASES) if f.endswith('.lt.elf')]                                      # (the temporary link of the line table is removed again)
    for f in sorted(os.listdir(CASES)):                                                                                             # hygiene: the only path inside is the directory the fixture was compiled in
        b = open(CASES + '/' + f, 'rb').read(); t = scrub.binary_text(b, CASES + '/' + f) if b'\0' in b[:8192] else b.decode()
        for lab, rx in scrub.PATTERNS: assert not rx.search(t), (f, lab, rx.search(t).group(0))
        if b'\0' in b[:8192]: assert set(re.findall(r'/[A-Za-z0-9_][A-Za-z0-9_.-]+(?:/[A-Za-z0-9_][A-Za-z0-9_.-]+)+', t)) <= {'/src/cases'} and len(b) < 8192, (f, len(b))

FRAMES = os.path.join(os.path.dirname(demo.FIX), 'frames')

def f24_tables_one_side_and_the_value_outside():
    """Two readings of a jump table (fixtures/frames: frames.c as ARM and as Thumb-2 code, original and restoration).
    `pretest` tests one value in front of its switch - `cmp r4, #153 ; ... ; beq L ; sub r4, r4, #150 ; cmp r4, #6 ; ldrls pc` -:
    that branch is no bound check; a value outside the table goes where the conditional jump falls through to (`b default` behind
    it; in Thumb the `bhi` between the bound compare and tbb), and the tested value 153 has the body of the default as the source
    says. `onesided` is a switch on one side and two compares on the other: the table of the one side is told with its bodies,
    as text too."""
    from .. import switches as SW
    for o, w in (('frames.elf', 'frames_wip.o'), ('frames_orig.o', 'frames_wip.o'), ('frames_t_orig.o', 'frames_t_wip.o')):
        X = fcmp.load(FRAMES + '/' + o); S = SW.Side(X, X.funcs['pretest'][0], X); tb, = S.tables; pre = [I for I in S.F.ins[:tb['_i']] if I.flow and I.flow[0] == 'br' and I.flow[2]]
        assert (tb['n'], tb['low']) == (7, 150) and pre and tb['default'] is not None and tb['default'] != SW._final(S.F, S.at, pre[0].flow[1]), (o, tb['n'], tb['low'], tb['default'])     # (not where the test of 153 goes)
        assert tb['entries'][3] == tb['default'] and [SW.label(b) for b in SW.bodies(S.F, tb, S.S, S.at)] == ['150', '151', '152', '153+default', '154', '155', '156'], (o, [SW.label(b) for b in SW.bodies(S.F, tb, S.S, S.at)])
        r = SW.compare(FRAMES + '/' + o, FRAMES + '/' + w, cache=False); assert set(r) == {'pretest', 'onesided'}, (o, sorted(r))
        d, = r['pretest']; assert d['flags'] == [] and d['low'] == [150, 150] and [x['label'] for x in d['bodies']] == ['150', '151', '152', '153+default', '154', '155', '156'] and not any(x.get('rlabel') for x in d['bodies']), (o, d['flags'], [x['label'] for x in d['bodies']])
        assert 'values 150..156, 7 bodies' in SW.fmt(r['pretest'])[0] and d['order']['same'], SW.fmt(r['pretest'])[0]
        e, = r['onesided']; L = SW.fmt(r['onesided'], full=False)
        assert e['flags'] == ['original only'] and e['at'][1] is None and len(e['bodies']) == 7 and all('orig' in x and 'rebuilt' not in x for x in e['bodies']) and 'the original alone has this table' in e['text'], (o, e['flags'])
        assert len(L) == 8 and all(' | -' in l for l in L[1:]) and 'case 0' in L[1] and L[-1].lstrip().startswith('default') and SW.brief(r['onesided']) == 'tables 1 (original only)', L
        b = SW.compare(FRAMES + '/' + w, FRAMES + '/' + w.replace('wip', 'orig'), cache=False) if o.endswith('.o') else None                    # the other way round: the table is the rebuild's alone
        if b: f, = b['onesided']; M = SW.fmt(b['onesided']); assert f['flags'] == ['rebuilt only'] and all('rebuilt' in x and 'orig' not in x for x in f['bodies']) and all('- | +0x' in l for l in M[1:]), M
        res = fcmp.compare_obj(FRAMES + '/' + o, FRAMES + '/' + w); SW.attach(FRAMES + '/' + o, FRAMES + '/' + w, res, cache=False)
        t = fcmp.fmt(res, only_bad=True, cases=True); assert '{tables 1 (original only)}' in t and 'a table the original alone has in 1: onesided' in SW.summary(r), t                    # (the text of a whole object: it raised KeyError)

def f25_stack_frames():
    """The stack frame of a function against the original's (frames.py; fixtures/frames as ARM and Thumb-2 code): `swapped` has
    two locals of one size declared the other way round - the frame is the same, the slots are exchanged; `larger` has one local
    more - the frame is larger, and what moved with it is no slot that differs; `steady` differs in a constant - the same frame
    and slots; `byvalue` takes a structure by value - the `sub sp` in front of the pushes is the area of the argument
    registers, not the locals."""
    from .. import frames as FR
    for o, w in (('frames.elf', 'frames_wip.o'), ('frames_orig.o', 'frames_wip.o'), ('frames_t_orig.o', 'frames_t_wip.o')):
        res = fcmp.compare_obj(FRAMES + '/' + o, FRAMES + '/' + w); fr = FR.attach(FRAMES + '/' + o, FRAMES + '/' + w, res); by = {x['name']: x for x in res['funcs']}
        assert set(fr) == {'swapped', 'larger', 'steady', 'byvalue', 'pretest', 'onesided'} and by['swapped']['frame'] is fr['swapped'], (o, sorted(fr))
        s = fr['swapped']; assert s['frame'] == [64, 64] and s['push'][0] == s['push'][1] and s['slots'] == 4 and s['of'] == 6 and s['pairs'][0][:2] == [4, 36] and [44, 12] in [p[:2] for p in s['pairs']], (o, s)
        assert FR.brief(s) == 'frame 64 slots 4/6' and FR.lines(s)[0] == 'sp+4 → sp+36 (2 of 2 uses)', (FR.brief(s), FR.lines(s))
        l = fr['larger']; assert l['frame'] == [32, 56] and l['slots'] == 0 and l['unpaired'] == [0, 1] and FR.brief(l) == 'frame 32/56', (o, l)                 # 24 bytes more: `a` moved with the frame
        assert fr['steady'] == dict(frame=[32, 32], push=fr['steady']['push'], slots=0, of=2, pairs=[], unpaired=[0, 0]) and FR.brief(fr['steady']) == 'frame 32', fr['steady']
        O = fcmp.load(FRAMES + '/' + o); rd = FR.read(O.body(O.funcs['byvalue'][0])); assert (rd['frame'], rd['args']) == (32, 16) and rd['push'] >= 8 and fr['byvalue']['frame'] == [32, 32] and fr['byvalue']['slots'] == 0, (o, rd['frame'], rd['push'], rd['args'])
        assert FR.read(O.body(O.funcs['pretest'][0]))['frame'] == 0 and fr['onesided']['frame'] == [8, 0]
        t = fcmp.fmt(res, frames=True); assert '[frame 64 slots 4/6]' in t and 'slots (original → rebuild): sp+4 → sp+36 (2 of 2 uses)' in t and '[frame 32/56]' in t and '[frame' not in fcmp.fmt(res), t
        st = FR.state(FRAMES + '/' + o, FRAMES + '/' + w, {'swapped': (O.funcs['swapped'][0], by['swapped']['si']), 'gone': (None, None)}); assert st['swapped'] == s and st['gone'] is None
    same = fcmp.compare_obj(FRAMES + '/frames.elf', FRAMES + '/frames_orig.o'); assert FR.attach(FRAMES + '/frames.elf', FRAMES + '/frames_orig.o', same) == {}                     # (a matching function has the frame of the original)
    from .. import emulib
    dw = emulib.dwarf_bool_results(FRAMES + '/boolret.o'); assert dw == {'_Z8is_readyi', '_Z7is_flagi', '_ZNK3Box4fullEv', '_ZN3Box3anyEi'}, sorted(dw)                           # bool by the debug information: through the typedef too; not int, unsigned char, bool *
    assert emulib.dwarf_bool_results(FRAMES + '/frames_orig.o') == frozenset() and emulib.dwarf_bool_results(FRAMES + '/nowhere.o') == frozenset()                               # (-g1: no types)
    sg = emulib.Sigs(FRAMES + '/boolret.o', False); assert sg.isbool('_Z7is_flagi') and sg.isbool('_ZN3Box3anyEi') and not sg.isbool('_Z5counti') and not sg.isbool('_Z3lowi')
    b = emulib.bool_results(open(FRAMES + '/boolret.cpp').read()); assert b['is_ready'] == {True} and b['Box::full'] == {True} and b['count'] == {False} and b['is_flag'] == {False} and b['where'] == {False}, b
    for f in sorted(os.listdir(FRAMES)):                                                                                            # hygiene: the only path inside is the directory the fixture was compiled in
        b = open(FRAMES + '/' + f, 'rb').read(); t = scrub.binary_text(b, FRAMES + '/' + f) if b'\0' in b[:8192] else b.decode()
        for lab, rx in scrub.PATTERNS: assert not rx.search(t), (f, lab, rx.search(t).group(0))
        if b'\0' in b[:8192]: assert set(re.findall(r'/[A-Za-z0-9_][A-Za-z0-9_.-]+(?:/[A-Za-z0-9_][A-Za-z0-9_.-]+)+', t)) <= {'/src/frames'} and len(b) < 8192, (f, len(b))

WHY = os.path.join(os.path.dirname(demo.FIX), 'why')

def f26_kinds_of_difference():
    """`recoder why` (why.py; fixtures/why: one function per kind, linked and relocatable original): the same instructions with
    two registers exchanged are `regs` with one consistent renaming, two locals at exchanged sp offsets `slots` with the same
    frame, blocks in another order with the branch inverted `layout`, stores in another order inside a block `order`, a
    conditional instruction against a branch `ifconv` (the side that executes conditionally is named - ARM and a Thumb `it`
    block), a clean-up tail the original has twice and the restoration once `tail`, another constant `const`, a static object
    reached at another offset from its anchor (the data in between is larger in the restoration) `data`, a test only the
    original has `struct` with the place of the first difference; a function that matches is not listed. The hints come from the
    packaged file, a project file is read in front of it, and a hint with `when` is given only for a result that has the tag.
    Calls one side has more of: where every path still sets its own arguments and one call serves them all the verdict is
    `merged tails - same calls`, where a string the calls are given is nowhere on the other side `calls missing`; a callee one
    side does not call at all is another inlining decision. An address far from any symbol (the base `table - 32`, which lies in
    other data) is the same place when both sides use it with the same displacement into the same object; the low half of an
    address made in one register and copied, and a pair with a call in between, are read as addresses in a linked file. The
    stretches that differ are listed by size, and the first difference is said to be possibly a consequence."""
    from .. import why
    want0 = dict(k_regs='regs', k_slots='slots', k_layout='layout', k_order='order', k_ifconv='ifconv', k_it='ifconv', k_tail='tail', k_const='const', k_struct='struct', k_data='data', k_merged='tail', k_missing='tail', k_copy='const', k_far='const')
    H = why.load_hints(extra=[])
    assert set(why.KINDS) <= set(H) and all(H[k]['hints'] and H[k]['title'] and H[k]['means'] for k in why.KINDS if k != 'sign'), sorted(H)
    for o in ('why.elf', 'why_orig.o'):
        rows = why.explain(WHY + '/' + o, WHY + '/why_wip.o'); by = {r['name']: r for r in rows}
        want = {k: v for k, v in want0.items() if not (k == 'k_far' and o == 'why_orig.o')}          # (two relocatable objects name the place the same way: the comparer has no difference there)
        assert {n: r['kind'] for n, r in by.items()} == want, (o, {n: r['kind'] for n, r in by.items()})
        for n in ('k_regs', 'k_slots', 'k_layout', 'k_order', 'k_ifconv', 'k_it', 'k_const', 'k_struct', 'k_data'): assert by[n]['pure'] and len(by[n]['kinds']) == 1, (o, n, by[n]['kinds'])
        r = by['k_regs']; assert 'reg-permutation' in r['tags'] and sorted(x[:2] for x in r['subs']) == [['r4', 'r5'], ['r5', 'r4']] and r['counts']['reg'] == 6 and r['counts']['same'] == 4, (o, r['subs'], r['counts'])
        r = by['k_slots']; assert 'slot-swap' in r['tags'] and r['frame']['frame'] == [16, 16] and r['counts']['slot'] == 5 and r['counts']['reg'] == 0, (o, r['tags'], r['frame'], r['counts'])
        r = by['k_layout']; assert r['counts']['moved_blocks'] == 5 and r['counts']['inverted'] == 1 and r['inverted'][0]['original'] == 'bne' and r['inverted'][0]['rebuilt'] == 'beq' and r['first']['at'] == 12, (o, r['counts'], r['inverted'], r['first'])
        r = by['k_order']; assert 'store-order' in r['tags'] and r['counts']['moved_inside'] >= 1 and r['counts']['moved_blocks'] == 0, (o, r['counts'])
        r = by['k_ifconv']; assert 'ifconv-original' in r['tags'] and r['groups_only']['original'][0]['text'].startswith('moveq r4') and not r['groups_only']['rebuilt'] and r['dsize'] == 4, (o, r['groups_only'])
        r = by['k_it']; assert 'ifconv-rebuilt' in r['tags'] and r['thumb'] and r['groups_only']['rebuilt'][0]['form'] == 'itt' and r['groups_only']['rebuilt'][0]['cc'] == 'hi' and r['groups_only']['rebuilt'][0]['at'] == 8, (o, r['groups_only'])
        assert any('the original has a branch `bls`' in l for l in r['detail']['ifconv']) and 'struct' not in r['detail'], r['detail']
        r = by['k_tail']; assert r['calls'] == {'done': [2, 1], 'note': [2, 1]} and r['tails'][0]['n'] == 6 and (r['tails'][0]['orig'], r['tails'][0]['rebuilt']) == (2, 1) and 'tail-fewer' in r['tags'] and 'calls-differ' in r['tags'] and r['dsize'] == -20, (o, r['calls'], r['tails'], r['tags'])
        r = by['k_const']; assert any('#0x64' in l and '#0x60' in l for l in r['detail']['const']), r['detail']
        r = by['k_data']; assert r['counts']['data'] == 2 and r['counts']['const'] == 0 and any('(d_object)' in l for l in r['detail']['data']) and r['first']['what'].startswith('the same static object'), (o, r['counts'], r['detail'])
        r = by['k_struct']; assert r['first']['at'] == 8 and r['first']['original'].startswith('rsb') and r['first']['what'] == 'only the original has it' and r['counts']['only_original'] == {'other': 1, 'compare': 1, 'branch': 1}, (o, r['first'], r['counts'])
        # calls one side has more of: merged tails / calls missing
        r = by['k_merged']; assert r['tail_verdict'] == 'merged' and 'tail-merged' in r['tags'] and r['calls'] == {'note': [2, 1]} and r['tail_lost'] is None, (o, r['tail_verdict'], r['tags'], r['calls'])
        r = by['k_missing']; assert r['tail_verdict'] == 'missing' and 'calls-missing' in r['tags'] and r['tail_lost']['strings'] == ['path four'] and r['tail_lost']['side'] == 'original', (o, r['tail_verdict'], r['tail_lost'])
        assert by['k_tail']['tail_verdict'] == 'merged' and by['k_struct']['tail_verdict'] is None and 'tail-merged' not in by['k_struct']['tags']
        assert why.tail_verdict([], [], {'f': [0, 1], 'g': [3, 2]}) == ('inlined', dict(callees=['f'])) and why.tail_verdict([], [], {}) == (None, {})
        # an address far from any symbol; the halves of an address apart
        if 'k_far' in by: r = by['k_far']; assert r['counts']['same'] == 6 and r['counts']['const'] == 0 and 'const' not in r['detail'] and not r['counts']['only_original'] and not r['counts']['only_rebuilt'], (o, r['counts'], r['detail'])
        r = by['k_copy']; assert r['counts']['same'] == 11 and r['counts']['const'] == 1 and not r['counts']['only_original'] and not r['counts']['only_rebuilt'] and '[r1, #4]' in r['detail']['const'][0], (o, r['counts'], r['detail'])
        # the stretches that differ
        for n, r in by.items(): assert r['nspans'] == len(r['spans']) >= (0 if n == 'k_far' else 1) and all(z['end'] > z['at'] and z['n'] >= 1 for z in r['spans']), (o, n, r['spans'])
        z = by['k_struct']['spans'][0]; assert (z['at'], z['hard'], z['only_original'], z['regs']) == (8, 3, 3, 0) and why.span_text(z).startswith('+0x8..+0x14: 3 instruction(s) - 3 only the original; begins `rsb r3, r4, #0`'), (o, z, why.span_text(z))
        two = dict(by['k_struct'], nspans=2, spans=[z, dict(z, at=40, end=44, n=1, hard=0, only_original=0, regs=1, text='mov r0, r1')])
        t2 = '\n'.join(why.fmt(two, H)); assert 'largest stretches that differ (2 in all; the first difference in address order can be the consequence of a later one' in t2 and 'another register / sp offset' not in t2 and 'largest stretches' not in '\n'.join(why.fmt(by['k_struct'], H)), t2
        assert 'k_same' not in by and why.explain(WHY + '/' + o, WHY + '/why_wip.o', ['k_same'])[0]['kind'] == 'match'
        t = '\n'.join(l for r in rows for l in why.fmt(r, H)); tb = '\n'.join(why.table(rows, H))
        for k in ('kind: register allocation - nothing else', 'one consistent renaming explains them: r4->r5, r5->r4', 'kind: if-conversion', 'only the rebuild: +0x8 `itt hi; movhi r3, #0; strhi r3, [r1, #4]`',
                  'x2 in the original, x1 in the rebuild', 'first difference: +0x8  original `rsb r3, r4, #0` - only the original has it', 'try [layout] isolate --grid:'): assert k in t, (o, k, t)
        for k in ('== register allocation (1)', '== block layout (1)', '== if-conversion (2)', '== shared tails / calls (3)', '== static data layout (1)', '== structure (1)', 'regs (only)  [reg-permutation]', 'tail (calls missing) (only)  [calls-differ calls-missing]', 'tail (merged tails - same calls, likely the same behaviour) 86% + layout 14%'): assert k in tb, (o, k, tb)
        for k in ('kind: shared tails / calls (calls missing) - nothing else', 'kind: shared tails / calls (merged tails - same calls, likely the same behaviour)', "calls missing: the original gives its calls strings the other side has nowhere ('path four')", 'try [tail] exec:'): assert k in t, (o, k, t)
        hk = [x for x in why.hints_for(by['k_ifconv'], H, 9)]; assert any('the original converts and the rebuild does not' in x[2] for x in hk) and not any('the rebuild converts and the original does not' in x[2] for x in hk), hk
    from .. import isolate as IS                                                                                               # the reason `recoder isolate` gives when a level does not give the reference back (reference | level)
    wd = {f: IS._why_differs(WHY + '/why_orig.o', WHY + '/why_wip.o', f) for f in ('k_order', 'k_regs', 'k_struct', 'k_tail', 'k_same')}
    assert wd['k_order'].startswith('the code differs (order (only)); first at +0x14 `str r3, [r0, #8]` - stands elsewhere in this level (+0x8); this level has `add r0, r0, r1` at that place') and not any(re.search(r'`([^`]+)` \| `\1`', x) for x in wd.values()), wd
    assert '`mov r4, r0` | `mov r5, r0` - another register / sp offset' in wd['k_regs'] and 'only the reference has it' in wd['k_struct'] and wd['k_same'] == 'the same bytes' and 'inlining' not in wd['k_tail'] and 'tail (merged tails' in wd['k_tail'], wd
    same = why.explain(WHY + '/why.elf', WHY + '/why_orig.o'); assert same == [], same                                       # the original against itself: nothing differs
    O = fcmp.load(WHY + '/why.elf'); tx = [x.text for x in why.decode(O.body(O.funcs['k_copy'][0]), O)]                        # a linked file: no relocation says what a movw / movt builds
    for k in ("movw r2, #:lower16:'the first path'", "movt r3, #:upper16:'the first path'", "movw r6, #:lower16:'the second path'", "movt r6, #:upper16:'the second path'"): assert k in tx, (k, tx)
    r = why.explain(ORDER + '/order.elf', ORDER + '/order_wip.o'); by = {x['name']: x for x in r}                           # the fixtures of cmp -d: pool order, equal blocks exchanged, alignment only
    assert by['pool_order']['kind'] == 'pool' and by['swap_cold']['kind'] == 'layout' and 'equal-blocks' in by['swap_cold']['tags'] and by['pad_only']['kind'] == 'align' and by['grow']['kind'] == 'struct', {n: x['kind'] for n, x in by.items()}
    # a project file: its hints stand in front of the packaged ones, its title replaces the packaged one
    import tempfile
    with tempfile.NamedTemporaryFile('w', suffix='.toml', delete=False) as f:
        f.write('[kind.regs]\ntitle = "registers (project)"\n[[kind.regs.hint]]\nref = "(7)"\ntext = "the note of the project"\n[[kind.regs.hint]]\nref = "(8)"\ntext = "only for a mixed one"\nwhen = "reg-mixed"\n'); pf = f.name
    try:
        HP = why.load_hints(extra=[pf]); rr = why.explain(WHY + '/why.elf', WHY + '/why_wip.o', ['k_regs'])[0]
        assert HP['regs']['title'] == 'registers (project)' and HP['regs']['hints'][0]['ref'] == '(7)' and len(HP['regs']['hints']) == len(H['regs']['hints']) + 2
        hk = why.hints_for(rr, HP, 9); assert ('regs', '(7)', 'the note of the project') in hk and not any(x[1] == '(8)' for x in hk), hk
    finally: os.unlink(pf)
    # the size balance of a unit and the room behind it
    S = why.sizes([dict(name='a', osize=10, rsize=14), dict(name='b', osize=20, rsize=12), dict(name='c', osize=8, rsize=8)]); assert S['net'] == -4 and S['larger'] == [['a', 4]] and S['smaller'] == [['b', -8]] and S['room'] is None, S
    S['room'] = dict(gap=0, ogap=0, align=4, shift=0, next='x'); L = why.size_lines(dict(name='b', dsize=-8), S)
    assert any('matching this function alone (+8 B) moves what follows the unit' in l and 'a +4' in l for l in L), L
    for f in sorted(os.listdir(WHY)):                                                                                       # hygiene as for the other fixtures
        b = open(WHY + '/' + f, 'rb').read(); t = scrub.binary_text(b, WHY + '/' + f) if b'\0' in b[:8192] else b.decode()
        for lab, rx in scrub.PATTERNS: assert not rx.search(t), (f, lab, rx.search(t).group(0))
        if b'\0' in b[:8192]: assert not re.findall(r'/[A-Za-z0-9_][A-Za-z0-9_.-]+(?:/[A-Za-z0-9_][A-Za-z0-9_.-]+)+', t) and len(b) < 8192, f

BBRO = os.path.join(os.path.dirname(demo.FIX), 'bbro')

def f27_block_order_of_real_dumps():
    """The block order simulator on dumps a compiler really wrote (fixtures/bbro: bbro.c - loops, a switch, calls, branches of
    even odds - compiled with -O3 -fdump-rtl-bbro-details-blocks by GCC 4.9 as ARM code and by GCC 5 as Thumb-2 code, as it is
    and with -DVAR, which marks some branches likely / rare; of each dump the part `recoder bbro` reads). Replay: every
    function of the four dumps comes out in the order the compiler gave it, with the compiler's log line by line and without
    learning - the copies it made at trace ends included. Against: the graph of the plain compile with the block frequencies
    and edge probabilities of the -DVAR compile gives the order of the -DVAR compile; in poll_loop that is another order than
    the plain one (the rare arm moves behind the others). The sizes the logs name show the length a jump is counted with: 2
    bytes in Thumb and in ARM code alike (an ARM block of two insns and a jump is `size = 10`)."""
    import gzip, shutil, tempfile
    from .. import bbro as BB
    d_ = tempfile.mkdtemp(prefix='recoder_bbro_'); P = {}
    try:
        for n in ('base49', 'var49', 'base5', 'var5'):
            os.makedirs(d_ + '/' + n); P[n] = d_ + '/' + n + '/bbro.c.254r.bbro'
            with gzip.open(BBRO + '/%s.bbro.gz' % n, 'rb') as f, open(P[n], 'wb') as g: shutil.copyfileobj(f, g)
            assert BB.functions(P[n]) == ['scan', 'pick', 'poll_loop'] and BB.is5(P[n]), n
            for s, nb in (('scan', 19 if n.endswith('49') else 21), ('pick', 10), ('poll_loop', 18)):
                r = BB.replay(P[n], s); g = BB.graph(P[n], s, learned=False)
                assert r['same'] and r['blocks'] == nb and BB.logdiff(g) is None and g.gcc == 5 and g.ujl == 2 and g.thumb == n.endswith('5') and not g.unlikely and not g.early_copy, (n, s, r['same'], r['blocks'], BB.logdiff(g))
            g = BB.graph(P[n], 'pick'); assert g.learned and not g.nocf and not g.nodup and g.dupins == {11: 10} and g.final.count(10) == 2 and BB.order(g) == g.final, (n, g.dupins)      # block 10 stands twice: once as the copy behind another trace
        g49 = BB.graph(P['base49'], 'pick', learned=False); g5 = BB.graph(P['base5'], 'pick', learned=False)
        assert g49.size == {8: 6, 10: 16, 6: 14} and g5.size == {8: 4, 10: 6, 6: 10} and g49.est[10] == 16 and g5.est[10] == 6, (g49.size, g5.size, g49.est[10], g5.est[10])        # ARM: 4 bytes an insn, 2 the jump
        for b, v in (('base49', 'var49'), ('base5', 'var5')):
            for s, moved, pr in (('scan', 0, 4), ('pick', 0, 2), ('poll_loop', 3, 4)):
                a = BB.against(P[b], P[v], s)
                assert a['comparable'] and a['same_cfg'] and a['learned'] and a['right'] and a['real_moved'] == moved and a['probs'] == pr and a['changed'] and not a['other_flags'] and not a['other_code'] and 'renumbered' not in a, (b, s, {k: a.get(k) for k in ('right', 'real_moved', 'probs', 'other_flags')})
            a = BB.against(P[b], P[v], 'poll_loop'); assert a['real'][-6:] == [14, 11, 12, 4, 17, 18] and BB.graph(P[b], 'poll_loop').final[-6:] == [11, 12, 14, 4, 17, 18]
            out = []; res = BB.run(P[b], variant=P[v], out=out.append); assert res['ok'] and out[-1].startswith('3 function(s): the variant\'s real order predicted for 3, not 0'), out
            out = []; res = BB.run(P[b], out=out.append); assert res['ok'] and out[-1].startswith('3 function(s): the compiler\'s order reproduced for 3, not 0, unreadable / not comparable 0'), out
        w = BB.what_if(P['base5'], 'poll_loop', {14: ('x', 0.1)}); assert w['places'] > 0 and w['learned'] and BB.what_if(P['base5'], 'poll_loop', {14: ('x', 1.0)})['places'] == 0, w['places']
        B = BB.blocks(P['base5'], 'pick'); assert [x['bb'] for x in B] == BB.graph(P['base5'], 'pick').final and B[-1]['copy'] and B[-1]['bb'] == 10 and all(x['file'] == 'bbro.c' for x in B if x['file']) and B[0]['lines'][0] >= 40, B[0]
    finally: shutil.rmtree(d_, ignore_errors=True)
    for f in sorted(os.listdir(BBRO)):                                                                                          # hygiene: the dumps name the source as it was compiled (bbro.c), nothing else
        b = open(BBRO + '/' + f, 'rb').read(); t = gzip.decompress(b).decode() if f.endswith('.gz') else b.decode()
        for lab, rx in scrub.PATTERNS: assert not rx.search(t), (f, lab, rx.search(t).group(0))
        if f.endswith('.gz'): assert not re.findall(r'/(?:home|src|tmp|work|usr)/[A-Za-z0-9_.-]+', t) and len(b) < 16384, (f, len(b), re.findall(r'/(?:home|src|tmp|work|usr)/[A-Za-z0-9_.-]+', t)[:3])

DIES = os.path.join(os.path.dirname(demo.FIX), 'dies')

def f28_debug_info_entry_order_and_early_order():
    """The order of the entries of .debug_info (dies.py) and the order of the early passes (early.py) on what a compiler really
    wrote (fixtures/dies: dies.c compiled by GCC 4.9 with -O2 -g1, as it is and with -DWIP - a call of an inline function in
    an arm that is never taken - and with -fno-toplevel-reorder). The -DWIP object is the case no other check sees: every
    function matches the original byte for byte, the functions are emitted in the same order, and the abstract instance of
    `scale` stands two places further to the front - the early inliner first expands it in another function. The comparer
    names the entry, by object and by linked file; a state before / after says which unit moved away. The object with another
    emission order shows in order_obj. The early order simulated from the symbol table of the visibility dump is the order of
    the einline dump of the same compile, and a what-if moves a function."""
    import gzip, shutil, tempfile, io, contextlib
    from .. import dies as D, early as E, layout as LY, cli
    P = lambda n: DIES + '/' + n; has = lambda d, want: all(d.get(k) == v for k, v in want.items())      # (a result carries more keys than are named here)
    r = fcmp.compare_obj(P('dies.elf'), P('dies_wip.o')); assert r['count']['match'] == 7 and not r['count']['diff'], r['count']      # the code is the original's ...
    assert LY.order_obj(P('dies.elf'), P('dies_wip.o')) == dict(funcs=7, moved=[], same=True) and not LY.order(P('dies.elf'), P('dies_wip.elf'))['moved']      # ... in the order of the original ...
    for a, b in (('dies_orig.o', 'dies_wip.o'), ('dies.elf', 'dies_wip.elf'), ('dies.elf', 'dies_wip.o')):                 # ... and the entries of .debug_info are not
        c = D.compare(P(a), P(b)); d = c['differ']['dies.c']
        assert c['cus'] == 1 and c['dies'] == 15 and c['dist'] == 1 and c['abs'] == 1 and d['abs'] == 1 and d['moved'] == [dict(die='scale', by=-2, kind='abstract')] and not d['only_orig'] and not d['only_rebuilt'] and d['n'] == 15 and not c['unpaired'], (a, b, c)
    c0 = D.compare(P('dies.elf'), P('dies_orig.o')); assert c0['dist'] == 0 and not c0['differ'] and c0['state']['dies.c'][0] == 0
    u = D.units(P('dies_orig.o')); assert len(u) == 1 and u[0]['base'] == 'dies.c' and u[0]['dies'][:4] == ['twice', 'clip', 'leaf', 'scale'] and u[0]['kinds']['scale'] == 'abstract' and u[0]['kinds']['@leaf'] == 'concrete' and u[0]['kinds']['pick'] == 'subprogram', u
    assert D.units(P('dies_wip.o'))[0]['dies'][:4] == ['twice', 'scale', 'clip', 'leaf'] and D.units(os.path.join(os.path.dirname(demo.FIX), 'order', 'order_wip.o')) is None      # (an object without debug information: nothing to read)
    sb = D.state(P('dies.elf'), P('dies_orig.o')); sa = D.state(P('dies.elf'), P('dies_wip.o')); dl = D.delta(sb, sa)
    assert sb['dist'] == 0 and sa['dist'] == 1 and sa['abs'] == 1 and sa['state']['dies.c'][2] == 1 and sa['first'] == [['dies.c', 'scale', -2, 'abstract']] and sa['differ'] == {'dies.c': [1, 0, 0]} and has(dl, dict(away=['dies.c'], closer=[], changed=['dies.c'], before=0, after=1, abs=[0, 1], attrs=[0, 0], attrs_away=[])), (sa, dl)
    assert D.delta(sa, sb)['closer'] == ['dies.c'] and has(D.delta(sa, sa), dict(away=[], closer=[], changed=[], before=1, after=1, abs=[1, 1])) and D.delta(None, sa) is None
    so = D.state(P('dies.elf'), P('dies_ord.o')); assert so['dist'] == 1 and so['abs'] == 0 and D.delta(sb, so)['away'] == [] and D.delta(sb, so)['changed'] == ['dies.c']      # the code of a function at another place: counted, and not what an edit is held to (the order of the functions says it)
    assert D.away_text(sb, sa) == 'dies.c 0 -> 1 abstract instance(s) of .debug_info out of place (scale -2 (abstract instance))' and 'stand in the order of the original (1 unit(s) compared)' in D.text(sb) and D.text(sa).startswith('1 entry of .debug_info not at the place of the original in 1 of 1 unit(s): dies.c: scale -2 (abstract instance)'), (D.away_text(sb, sa), D.text(sa))
    assert D.state(P('dies.elf'), P('dies_wip.o'), only=['dies'])['dist'] == 1 and D.state(P('dies.elf'), P('dies_wip.o'), only=['other'])['cus'] == 0 and D.state(P('dies.elf'), os.path.join(os.path.dirname(demo.FIX), 'order', 'order_wip.o')) is None
    rows = D.side(P('dies.elf'), P('dies_wip.elf'), 'dies'); assert [x for x in rows if not x[4]] == [(None, '', 1, 'scale', False), (3, 'scale', None, '', False)] and rows[0] == (0, 'twice', 0, 'twice', True) and D.side(P('dies.elf'), P('dies_orig.o'), 'dies.c') == [] and D.side(P('dies.elf'), P('dies_wip.o'), 'nope') is None, rows
    L = D.lines(D.compare(P('dies.elf'), P('dies_wip.elf'))); assert L[0] == 'dies.c: 1 of 15 entries the two have stand at another place' and 'scale' in L[1] and '-2' in L[1] and 'abstract instance' in L[1], L
    # the object that emits its functions in another order: order_obj names the function, the entries of its code follow
    od = LY.order_obj(P('dies.elf'), P('dies_ord.o')); assert od == dict(funcs=7, moved=[dict(func='helper', by=3)], same=False), od
    assert D.compare(P('dies.elf'), P('dies_ord.o'))['differ']['dies.c']['moved'] == [dict(die='@helper', by=3, kind='concrete')]
    assert LY.owners(P('dies_wip.elf'), [P('dies_wip.o')])['helper'] == 'dies_wip' and LY.owners(P('dies_wip.elf'), []) == {}
    # the command
    ps = cli.build_parser(); buf = io.StringIO()
    with contextlib.redirect_stdout(buf): res = cli.p_dies(ps.parse_args(['dies', P('dies.elf'), P('dies_wip.elf'), '--cu', 'dies']))
    t = buf.getvalue(); assert res['compared'] and res['dist'] == 1 and res['differ']['dies.c']['moved'][0]['die'] == 'scale' and res['_exit'] == 0 and res['sides']['dies'], res
    assert '1 entry in 1 unit(s) not at the place of the original' in t and 'entry by entry where the two orders differ' in t and re.search(r'\*\s+1 scale', t) and re.search(r'3 scale\s+\*', t), t
    with contextlib.redirect_stdout(buf): r0 = cli.p_dies(ps.parse_args(['dies', P('dies.elf'), P('dies_orig.o')])); r1 = cli.p_dies(ps.parse_args(['dies', P('dies.elf'), os.path.join(os.path.dirname(demo.FIX), 'order', 'order_wip.o')]))
    assert r0['dist'] == 0 and r0['_exit'] == 0 and r1['compared'] is False and r1['_exit'] == 1 and 'every entry stands at the place of the original' in buf.getvalue() and 'no debug information to compare' in buf.getvalue()
    # the early order
    d_ = tempfile.mkdtemp(prefix='recoder_early_')
    try:
        V = d_ + '/dies.c.013i.visibility'; I = d_ + '/dies.c.018t.einline'
        for src, dst in (('early.visibility.gz', V), ('early.einline.gz', I)):
            with gzip.open(P(src), 'rb') as f, open(dst, 'wb') as g: shutil.copyfileobj(f, g)
        ck = E.check(V, I); assert ck == dict(sim=10, dump=10, same=True, differ=0, first=[]), ck
        nodes = E.load(V); proc, parent = E.order(nodes); assert proc == ['twice', 'scale', 'clip', 'leaf', 'helper', 'first', 'second', 'third', 'pick', 'top'] == E.dump_order(I), proc
        assert [x for x in E.first_inlined(I) if x[2]] == [(5, 'first', ['twice']), (6, 'second', ['leaf', 'clip']), (7, 'third', ['scale']), (9, 'top', ['helper', 'third', 'second', 'first'])]
        assert E.order(nodes, addr=['first'])[0][4:6] == ['first', 'helper'] and E.order(nodes, drop=[('helper', 'top')])[0] == proc and E.resolve(nodes, 'helper') == 'helper'
        out = []; r = E.run(V, einline=I, out=out.append); assert r['ok'] and r['check']['same'] and out == ["early order: 10 functions simulated, 10 in the einline dump - the simulated order is the compiler's"], out
        out = []; r = E.run(V, addr=['first'], out=out.append); assert r['what_if'] and [m['func'] for m in r['moved']] == ['first', 'helper'] and out[0].startswith('what-if (address of first taken): 2 of 10 functions are taken at another place than in the dump: first 5 -> 4, helper 4 -> 5') and len(out) == 1, out
        out = []; r = E.run(V, rng=(4, 5), tree=True, out=out.append); assert len(out) == 3 and out[1].split()[:2] == ['4', 'helper'] and '<-' in out[1] + out[2], out
        out = []; r = E.run(V, callers='twice', out=out.append); assert r['callers'] == [(5, 'first'), (7, 'third')] and out == ['callers of twice by their place in the early order: 5 first, 7 third'], out
        out = []; r = E.run(V, einline=I, first=True, out=out.append); assert [x['func'] for x in r['first']] == ['first', 'second', 'third', 'top'] and 'scale' in out[-2] and out[-2].split()[:2] == ['7', 'third'], out
        try: E.run(V, addr=['nope'], out=out.append); assert False
        except E.DumpError as e: assert 'no function nope in the symbol table' in str(e)
        try: E.load(I); assert False
        except E.DumpError as e: assert 'no `Symbol table:`' in str(e) and E.DUMP in str(e)
        try: E.dump_order(V); assert False
        except E.DumpError as e: assert E.EINLINE in str(e)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf): res = cli.p_early(ps.parse_args(['early', V, '--einline', I])); res2 = cli.p_early(ps.parse_args(['early', V, '--drop', 'helper:top', '--range', '0,2']))
        assert res['_exit'] == 0 and res['check']['same'] and res2['_exit'] == 0 and res2['moved'] == [] and "the simulated order is the compiler's" in buf.getvalue()
        open(d_ + '/swapped', 'w').write(open(I).read().replace('(twice, funcdef_no', '(XX, funcdef_no').replace('(scale, funcdef_no', '(twice, funcdef_no').replace('(XX, funcdef_no', '(scale, funcdef_no'))
        bad = E.check(V, d_ + '/swapped'); assert not bad['same'] and bad['differ'] == 2 and bad['first'][0] == (0, 'twice', 'scale'), bad      # another order in the dump: said, with the place
        with contextlib.redirect_stdout(buf): assert cli.p_early(ps.parse_args(['early', V, '--einline', d_ + '/swapped']))['_exit'] == 6
    finally: shutil.rmtree(d_, ignore_errors=True)
    for f in sorted(os.listdir(DIES)):                                                                                          # hygiene: the fixtures name the source as it was compiled (/src/dies/dies.c), nothing else
        b = open(DIES + '/' + f, 'rb').read(); t = gzip.decompress(b).decode() if f.endswith('.gz') else b.decode('latin-1')
        for lab, rx in scrub.PATTERNS: assert not rx.search(t), (f, lab, rx.search(t).group(0))
        assert set(re.findall(r'/(?:home|src|tmp|work|usr)/[A-Za-z0-9_.-]+', t)) <= {'/src/dies'} and len(b) < 16384, (f, len(b), set(re.findall(r'/(?:home|src|tmp|work|usr)/[A-Za-z0-9_.-]+', t)))

def f29_block_listing_numbers():
    """`recoder bbro --blocks` on a dump of GCC 4.7+: behind `Reordered sequence:` the pass has renumbered the blocks in the final
    order, so `basic block N` of the listing - and the `pred:` / `succ:` lines there - is not bb N of the pass. Each row carries
    both: bb (what `Final order:`, the log, --freq and --prob name) and no (the number in the listing: entry k of the final
    order is block k + 2); the successors are named by bb, and they are the successors the listing gives under its own numbers."""
    import gzip, shutil, tempfile
    from .. import bbro as BB
    d_ = tempfile.mkdtemp(prefix='recoder_bbro_')
    try:
        p = d_ + '/bbro.c.254r.bbro'
        with gzip.open(BBRO + '/base5.bbro.gz', 'rb') as f, open(p, 'wb') as g: shutil.copyfileobj(f, g)
        for s in ('scan', 'pick', 'poll_loop'):
            B = BB.blocks(p, s); g = BB.graph(p, s, learned=False)
            assert [x['no'] for x in B] == list(range(2, len(B) + 2)) and [x['bb'] for x in B] == g.final and any(x['no'] != x['bb'] for x in B), (s, [(x['bb'], x['no']) for x in B])
            T = BB._text5(p); a_, z_, _h = T['idx'][s]; L = T['t'][a_:z_].split('\n'); r1 = next(i for i, l in enumerate(L) if l.startswith('Reordered sequence:'))
            no2bb = {x['no']: x['bb'] for x in B}; cur = None; succ = {}
            for l in L[r1:]:                                                                  # the listing itself: `basic block N` ... ` succ:  M [p%] (flags)` in ITS numbers
                m = re.match(r'basic block (\d+), loop', l)
                if m: cur = int(m.group(1)); mode = None; continue
                if l.startswith('Reordered sequence:') and cur is not None and succ: break
                if cur is None or cur < 2: continue
                if l.startswith(' succ:'): mode = 's'; l = l[6:]
                elif l.startswith(' pred:') or not l.startswith('             '): mode = None
                if mode == 's':
                    m = re.match(r'\s+(\d+|EXIT)', l)
                    if m: succ.setdefault(cur, []).append(m.group(1))
            for x in B:
                if x['copy']: continue
                want = ['exit' if d in ('EXIT', '1') else no2bb[int(d)] for d in succ.get(x['no'], [])]
                root = lambda b: g.dupins.get(b, b) if hasattr(g, 'dupins') else b
                assert [root(e[0]) if e[0] != 'exit' else 'exit' for e in x['succ']] == [root(w) if w != 'exit' else 'exit' for w in want] or s == 'pick', (s, x['bb'], x['no'], x['succ'], want)
        out = []; BB.run(p, ['poll_loop'], out=out.append, listing=True)
        assert '#N: the number the block carries in the block listing of the dump' in out[1] and re.match(r'    bb \d+\s+#2\s+freq ', out[2]) and all(re.match(r'    bb \d+\s+#\d+\s+freq ', l) for l in out[2:]), out[:4]
    finally: shutil.rmtree(d_, ignore_errors=True)

def f30_who_points_at_an_abstract_instance_and_scopes_in_why():
    """`recoder dies --origins`: `f#2 only in the rebuild` said that the rebuild has a second abstract instance of a function,
    not where it comes from - who points at each entry (DW_AT_abstract_origin) does: the functions a call of it was inlined
    into, with the call lines, and its own out-of-line code (dies.origins, origin_lines; fixtures/dies). And `recoder why`
    names the scope trees that differ for the object it looks at - also of a function whose bytes are the original's, which
    is no row of `why` (cli._why_scopes; fixtures/scopes)."""
    import io, contextlib
    from .. import dies as D, cli
    P = lambda n: DIES + '/' + n
    o = D.origins(P('dies_wip.o'), 'dies.c', ['scale', 'leaf'])
    assert list(o) == ['scale', 'leaf'] and o['scale']['at'] == 1 and o['scale']['decl'] == 'dies.c:11' and o['scale']['kind'] == 'abstract' and o['scale']['inline'] == 3, o
    assert o['scale']['uses'] == [dict(owner='@third', how='inlined', call='dies.c:31', depth=0), dict(owner='top', how='inlined', call='dies.c:31', depth=1)], o['scale']['uses']      # inlined into third, and with third into top
    assert o['leaf']['uses'][0] == dict(owner='@leaf', how='code', call='', depth=0) and [u['owner'] for u in o['leaf']['uses']] == ['@leaf', '@second', 'top'], o['leaf']['uses']      # a function that also has code of its own
    assert D.origins(P('dies_orig.o'), 'dies', ['scale'])['scale']['at'] == 3 and D.origins(P('dies.elf'), 'dies.c')['twice']['uses'] and set(D.origins(P('dies.elf'), 'dies.c')) >= {'twice', 'scale', 'clip', 'leaf'}
    assert D.origins(P('dies_wip.o'), 'nope.c') is None and D.origins(os.path.join(os.path.dirname(demo.FIX), 'order', 'order_wip.o'), 'x') is None
    c = D.compare(P('dies.elf'), P('dies_wip.elf')); assert D.origin_names(c, 'dies.c') == ['scale'] and D.origin_names(c, 'other.c') == []
    L, res = D.origin_lines(P('dies.elf'), P('dies_wip.elf'), 'dies.c', ['scale'])
    assert L[0] == 'scale: 1 entry in the original, 1 in the rebuild' and L[1].startswith('  original scale') and 'entry 3, declared dies.c:11, DW_AT_inline 3: 2 pointer(s)' in L[1] and L[2].strip() == '<- @third at dies.c:31' and L[3].strip() == '<- top at dies.c:31 [inside 1 inlined call(s)]' and 'entry 1,' in L[4], L
    assert set(res['scale']) == {'original', 'rebuilt'} and D.origin_lines(P('dies.elf'), P('dies_wip.elf'), 'nope') is None
    two = dict(A={'f': dict(kind='abstract', at=4, decl='a.c:9', inline=1, params=['p'], uses=[dict(owner='g', how='inlined', call='a.c:20', depth=0), dict(owner='h', how='inlined', call='a.c:30', depth=0)])},
               B={'f': dict(kind='abstract', at=4, decl='a.c:9', inline=1, params=['p'], uses=[dict(owner='g', how='inlined', call='a.c:20', depth=0)]), 'f#2': dict(kind='abstract', at=9, decl='a.c:12', inline=1, params=['p', 'q'], uses=[dict(owner='h', how='inlined', call='a.c:30', depth=0)])})
    old = D.origins; D.origins = lambda path, unit, names=None: two[path]
    try: L, res = D.origin_lines('A', 'B', 'a.c', ['f'])
    finally: D.origins = old
    assert L[0].startswith("f: 1 entry in the original, 2 in the rebuild - the compiler took the rebuild's for 2 different functions") and any(l.startswith('  rebuild  f#2') and 'declared a.c:12' in l and 'parameters (p, q)' in l for l in L) and L[-1].strip() == '<- h at a.c:30', L      # the second declaration, and the caller that took it
    ps = cli.build_parser(); a = ps.parse_args(['dies', P('dies.elf'), P('dies_wip.elf'), '--origins'])
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf): r = cli.p_dies(a)
    t = buf.getvalue(); assert 'dies.c, the abstract instances and what points at each' in t and '<- @third at dies.c:31' in t and list(r['origins']) == ['dies.c'] and set(r['origins']['dies.c']) == {'scale'}, t
    with contextlib.redirect_stdout(io.StringIO()): r = cli.p_dies(ps.parse_args(['dies', P('dies.elf'), P('dies_orig.o'), '--origins', 'leaf', '--cu', 'dies']))
    assert list(r['origins']['dies']) == ['leaf'] and cli.p_dies.__doc__ and 'origins' in contracts_text('dies')
    # why: the scope trees of the object looked at
    S = lambda n: SCOPES + '/' + n
    sc = cli._why_scopes(S('scopes.elf'), S('scopes_wip.o'), None, 'scopes_wip'); by = {x['func']: x for x in sc}
    assert set(by) == {'call_line', 'call_order', 'decl_line', 'extra_block', 'inline_only'} and by['call_line']['grade'] == 'match' and by['call_line']['brief'] == 'calls 1 (line)' and by['call_line']['detail'][0].startswith('call line   twice +0x8  original scopes.c:36 | rebuilt scopes.c:34') and by['call_line']['cu'] == 'scopes_wip', sc
    assert [x['func'] for x in cli._why_scopes(S('scopes.elf'), S('scopes_wip.o'), ['call_order'])] == ['call_order'] and cli._why_scopes(S('scopes.elf'), S('scopes_orig.o')) == [] and cli._why_scopes(ORDER + '/order.elf', ORDER + '/order_wip.o') is None
    a = ps.parse_args(['why', S('scopes.elf'), S('scopes_wip.o'), 'call_line']); buf = io.StringIO()
    with contextlib.redirect_stdout(buf): r = cli.p_why(a)
    t = buf.getvalue(); assert 'debug scopes that differ from the original' in t and 'call line   twice +0x8  original scopes.c:36 | rebuilt scopes.c:34' in t and [x['func'] for x in r['scopes']] == ['call_line'], t      # a function whose code matches: no row of why, and its call line is named

def contracts_text(cmd):
    from .. import contracts
    return ' '.join(str(x) for x in contracts.CONTRACTS[cmd])

def f31_attributes_of_debug_info_entries():
    """An entry of .debug_info can stand at the place of the original and still not be the original's (fixtures/dies: attrs.c
    compiled by GCC 4.9 with -O2 -g, as it is and with -DWIP - two helpers declared `static inline` instead of `static`, a
    parameter `unsigned` instead of `int`). Every function of the -DWIP object matches byte for byte, the entries stand in
    the order of the original, the sections have the sizes of the original - and three bytes of .debug_info differ: DW_AT_inline
    3 instead of 1 twice, the type of a parameter. Only the digest of the file showed it. dies compares the attributes of the
    entries the two files pair (attr_diff), status counts them next to the order (`dies N (attrs M)`), apply-patch holds an
    edit to them like to the order (dies-regressed), variants says `attrs A→B` and judges by them."""
    import io, contextlib, inspect
    from .. import dies as D, status as ST, variants as V, cli, core, contracts
    P = lambda n: DIES + '/' + n; a, b = P('attrs_orig.o'), P('attrs_wip.o')
    assert os.path.getsize(a) == os.path.getsize(b) and sum(1 for x, y in zip(open(a, 'rb').read(), open(b, 'rb').read()) if x != y) == 3      # the same size, three bytes
    r = fcmp.compare_obj(a, b); assert r['count']['match'] == 4 and not r['count']['diff'], r['count']                                 # ... none of them in a function
    c = D.compare(a, b); rows = c['adiff']['attrs.c']
    assert c['dist'] == 0 and c['abs'] == 0 and not c['differ'] and c['attrs'] == 3 and c['state']['attrs.c'][:4] == [0, c['state']['attrs.c'][1], 0, 3], c       # the order is the original's, three attributes are not
    assert rows == [['full', 'DW_AT_inline', '1', '3'], ['empty', 'DW_AT_inline', '1', '3'], ['scale/formal_parameter:n', 'DW_AT_type', '<base_type:int>', '<base_type:unsigned int>']], rows
    c0 = D.compare(a, a); assert c0['attrs'] == 0 and c0['adiff'] == {} and c0['state']['attrs.c'][3:] == [0, ''] and D.attr_diff(a, a) == {}
    for x, y in (('dies.elf', 'dies_wip.elf'), ('dies.elf', 'dies_orig.o')):                                                          # another order of the entries: the attributes of the paired entries are the original's
        assert D.compare(P(x), P(y))['attrs'] == 0, (x, y)
    ro = D.compare(P('dies.elf'), P('dies_ord.o'))['adiff']['dies.c']                                                                  # the object compiled with one option more: the entry of the unit itself says so (DW_AT_producer)
    assert len(ro) == 1 and ro[0][:2] == [D.CU_LABEL, 'DW_AT_producer'] and ro[0][3].endswith('-fno-toplevel-reorder"') and not ro[0][2].endswith('-fno-toplevel-reorder"'), ro
    u = D.units(a)[0]; assert set(u['sigs']) == set(u['dies']) | {D.CU_LABEL} and u['sigs']['full'] != D.units(b)[0]['sigs']['full'] and u['sigs']['get'] == D.units(b)[0]['sigs']['get'] and u['sigs'][D.CU_LABEL] == D.units(b)[0]['sigs'][D.CU_LABEL]
    # what follows from the code is no attribute of a declaration; a reference counts by the entry it names
    for k in ('DW_AT_low_pc', 'DW_AT_high_pc', 'DW_AT_location', 'DW_AT_ranges', 'DW_AT_sibling', 'DW_AT_frame_base', 'DW_AT_call_line', 'DW_AT_call_file', 'DW_AT_stmt_list', 'DW_AT_entry_pc', 'DW_AT_GNU_all_call_sites'): assert k in D.ATTR_SKIP, k
    assert 'DW_AT_inline' not in D.ATTR_SKIP and 'DW_AT_decl_line' not in D.ATTR_SKIP and 'DW_AT_type' not in D.ATTR_SKIP and 'DW_TAG_inlined_subroutine' in D.CODE_TAGS and 'DW_TAG_GNU_call_site' in D.CODE_TAGS and D.FLAT_TAGS == frozenset(('DW_TAG_lexical_block',))
    A = {'': (('name', 'strp', 'f'), ('decl_line', 'data1', 7)), 'formal_parameter:n': (('type', 'ref4', '<base_type:int>'),), 'variable:i': (('decl_line', 'data1', 9),), 'variable:i/x:y': ()}
    B = {'': (('decl_line', 'data1', 7), ('name', 'strp', 'f')), 'formal_parameter:n': (('type', 'ref4', '<base_type:int>'), ('artificial', 'flag_present', True)), 'variable:j': (('decl_line', 'data2', 9),)}
    rd = D._rows_diff('f', A, B)
    assert rd == [['f', '(order of the attributes)', 'name decl_line', 'decl_line name'], ['f/formal_parameter:n', 'DW_AT_artificial', None, 'True'], ['f/variable:i', '(entry)', 'there', None], ['f/variable:j', '(entry)', None, 'there']], rd      # (what stands below an entry one side lacks is not counted again)
    assert D._rows_diff('f', {'': (('byte_size', 'data1', 4),)}, {'': (('byte_size', 'data2', 4),)}) == [['f', 'DW_AT_byte_size (form)', 'data1', 'data2']] and D._rows_diff('f', A, A) == []
    assert D.attr_row(['m.c', 'f', 'DW_AT_inline', '1', '3']) == 'm.c: f DW_AT_inline 1 → 3' and D.attr_row(['f/variable:i', '(entry)', 'there', None]) == 'f/variable:i only in the original' and D.attr_row(['m.c', 'f', 'DW_AT_noreturn', None, 'True'], cu=False) == 'f DW_AT_noreturn (none) → True'
    # the state a build keeps, and what an edit is held to
    sb = D.state(a, a); sa = D.state(a, b); dl = D.delta(sb, sa)
    assert sb['attrs'] == 0 and sb['v'] == D.VERSION >= 4 and sa['attrs'] == 3 and sa['attrs_first'][0] == ['attrs.c', 'full', 'DW_AT_inline', '1', '3'] and sa['arows'] == {'attrs.c': {'full': 1, 'empty': 1, 'scale': 1}} and sa['solo'] == {} and sa['dist'] == 0
    assert dl['attrs'] == [0, 3] and dl['attrs_away'] == ['attrs.c'] and dl['away'] == [] and dl['attrs_changed'] == ['attrs.c'] and D.delta(sa, sb)['attrs_closer'] == ['attrs.c'] and D.delta(sa, sb)['attrs_away'] == [] and D.delta(sa, sa)['attrs_changed'] == []
    assert D.attrs_away_text(sb, sa).startswith('attrs.c 0 -> 3 attribute(s) of entries of .debug_info that differ from the original (full DW_AT_inline 1 → 3, empty DW_AT_inline 1 → 3, ') and D.attrs_away_text(sa, sb) == ''
    assert D.attrs_text(sa).startswith('3 attribute(s) of the entries of .debug_info differ from the original (original → rebuild): attrs.c: full DW_AT_inline 1 → 3, ') and D.attrs_text(sb) == '' and D.attrs_text(None) == ''
    old = dict(sb, state={'attrs.c': sb['state']['attrs.c'][:3]}); old.pop('attrs'); assert D.delta(old, sa)['attrs'] is None and D.delta(old, sa)['attrs_away'] == []      # (a state kept before the attributes were compared: no verdict)
    # an entry the build before lacked is compared for the first time: its rows are not a step away (the function is there now)
    lacked = dict(sb, state={'attrs.c': [1, 'x', 0, 0, '']}, solo={'attrs.c': ['scale']}, arows={}); now = dict(sa, arows={'attrs.c': {'scale': 1}}, state={'attrs.c': [0, 'y', 0, 1, 'q']}, attrs=1)
    assert D.delta(lacked, now)['attrs_away'] == [] and D.delta(dict(lacked, solo={}), now)['attrs_away'] == ['attrs.c'] and D.delta(dict(lacked, solo={'attrs.c': ['...']}), now)['attrs_away'] == []
    assert D.delta(dict(lacked, arows={'attrs.c': {'full': 1}}), dict(now, arows={'attrs.c': {'full': 2, 'scale': 1}}))['attrs_away'] == ['attrs.c']                       # ... an entry both have with more rows is
    assert D.state(a, b, only=['attrs'])['attrs'] == 3 and D.state(a, b, only=['other'])['attrs'] == 0
    # the command
    ps = cli.build_parser(); buf = io.StringIO()
    with contextlib.redirect_stdout(buf): res = cli.p_dies(ps.parse_args(['dies', a, b])); r0 = cli.p_dies(ps.parse_args(['dies', a, a]))
    t = buf.getvalue(); assert res['attrs'] == 3 and res['dist'] == 0 and res['attr_rows']['attrs.c'][0] == dict(entry='full', attribute='DW_AT_inline', original='1', rebuilt='3') and r0['attrs'] == 0 and r0['attr_rows'] == {}, res
    assert 'every entry stands at the place of the original' in t and '3 differ in 1 unit(s) - the bytes of .debug_info differ by them, at the size of the original' in t and '      scale/formal_parameter:n DW_AT_type <base_type:int> → <base_type:unsigned int>' in t and 'every one is the original\'s' in t, t
    # status: the column, the line of -v, the warning, the record
    base = dict(built=1, sha_ok=0, total=dict(match=4, align=0, diff=0, missing=0, dies=0, attrs=0), cu={}); cur = dict(base, total=dict(base['total'], attrs=3))
    tb = ST.table([('u', 'u.lib', False, cur, base, ''), ('v', 'v.lib', False, base, base, '')]).split('\n')
    assert tb[0].split()[12] == 'dies' and '0 (attrs 3)' in tb[1] and 'attrs+3' in tb[1] and tb[2].split()[12] == '0' and 'attrs' not in tb[2] and '`(attrs M)`: attributes of entries the two files pair' in tb[-1], tb
    w = ST.worse(base, cur); assert len(w) == 1 and w[0].startswith('attributes of entries of .debug_info that differ from the original') and w[0].endswith('0 → 3') and not ST.worse(cur, base) and not ST.worse(dict(base, total=dict(match=4, align=0, diff=0, missing=0, dies=0)), cur), w
    rows = [dict(name='size', orig=100, before=None, after=100, away=False, closer=False)]
    lk = dict(sha='a' * 64, orig_sha='b' * 64, size=100, identical=False, rows=rows, sections=[], m={'size': 100}, o={'size': 100}, order=None, unwind=None, dies=sa)
    T = ST.link_lines([('u', 'U.lib', False, dict(link=lk), None, '')]); assert 'dies: the entries of .debug_info stand in the order of the original (1 unit(s) compared); attrs: 3 attribute(s) of the entries of .debug_info differ from the original (original → rebuild): attrs.c: full DW_AT_inline 1 → 3' in T[1], T
    assert 'attrs: every attribute of the paired entries is the original\'s' in ST.link_lines([('u', 'U.lib', False, dict(link=dict(lk, dies=sb)), None, '')])[1]
    src = inspect.getsource(ST.run_all); assert "cur['total']['attrs'] = ds['attrs']" in src and "cur['total']['attrs'] = 0" in src
    # the apply path: more attribute rows in an entry both builds have is a regression, like the order
    tn = next(iter(core.TARGETS)); buf = io.StringIO()
    with contextlib.redirect_stdout(buf): pl = cli._place_check(tn, dict(dies=sb), dict(dies=sa)); p2 = cli._place_check(tn, dict(dies=sa), dict(dies=sb)); p3 = cli._place_check(tn, dict(dies=lacked), dict(dies=now)); p4 = cli._place_check(tn, dict(dies=sb), dict(dies=sb))
    t = buf.getvalue()
    assert pl['attrs'] == [0, 3] and pl['attrs_held'] == ['attrs.c'] and pl['held'] == [] and pl['held_all'] == ['attrs.c'] and pl['attrs_text'].startswith('attrs.c 0 -> 3 attribute(s)') and p2['attrs_held'] == [] and p2['attrs_closer'] == ['attrs.c'] and p3['held_all'] == [] and p4['attrs'] == [0, 0], pl
    assert 'debug info attrs of the edit' in t and ': 0 -> 3 differ from the original: attrs.c: full DW_AT_inline 1 → 3' in t and t.count('! DEBUG-INFO REGRESSION: the edit moves attributes of entries of .debug_info away from the original') == 1 and '3 -> 0 differ from the original - every attribute is the original\'s now' in t, t
    assert cli._dies_what(pl) == 'attributes of entries of .debug_info move away from the original (%s)' % pl['attrs_text'] and cli._dies_what(dict(pl, held=['m.c'], text='T')).startswith('the abstract instances of .debug_info move away from the order of the original (T) and attributes of entries')
    for fn in ('p_apply', 'p_apply_patch'):
        src = inspect.getsource(getattr(cli, fn)); assert "['held_all']" in src and '_dies_what(' in src and 0 < src.find("'dies-regressed'") < src.find('search.backup('), fn
    assert "attrs_away=list(PL['attrs_held'])" in inspect.getsource(cli.p_apply_patch)
    for k in ('attrs_held[]', 'attrs_away[]', 'an entry the build before lacked is compared for the first time'): assert k in contracts.CONTRACTS['apply-patch'][2], k
    for k in ('attr_rows{unit: [{entry', 'attrs (attribute rows of the entries the two files pair'): assert k in contracts.CONTRACTS['dies'][2], k
    assert '`N (attrs M)`' in contracts.CONTRACTS['status'][2] and 'attrs_first[[unit, entry path, attribute, original, rebuild]]' in contracts.CONTRACTS['status'][2]
    # variants: the figure of a compiled CU, the line, the verdict, the link check
    mk = lambda s_: dict(ordgap=[0, []], dies=s_); Bv = {'m': mk(sb)}; Rv = {'m': mk(sa)}
    pb = V._place(Bv, ['m']); pr = V._place(Rv, ['m']); assert pb['attrs'] == 0 and pr['attrs'] == 3 and pr['attrs_first'][0] == 'full DW_AT_inline 1 → 3' and pr['dies'] == 0, pr
    assert V._attrs_dig(Bv['m']) != V._attrs_dig(Rv['m']) and V._dies_dig(Bv['m']) == V._dies_dig(Rv['m']) and V._attrs_dig({}) is None and V._attrs_dig(dict(dies=old)) is None
    short = lambda s_: s_; row = dict(pr, dord=0, ddies=0, dieschg=[], dattrs=3, attrchg=['m'])
    assert V._place_tail(row, pb, short) == '   attrs 0→3 (full DW_AT_inline 1 → 3, empty DW_AT_inline 1 → 3, scale/formal_parameter:n DW_AT_type <base_type:int> → <base_type:unsigned int>)', V._place_tail(row, pb, short)
    assert V._place_tail(dict(pr, dord=0, ddies=0, dieschg=[], dattrs=0, attrchg=['m']), dict(pb, attrs=3), short).startswith('   attrs 3, other ones than in the baseline (') and V._place_tail(dict(pb, dord=0, ddies=0, dieschg=[], dattrs=0, attrchg=[]), pb, short) == ''
    res = dict(target=tn, cus=['m'], watched=[], notes=[], counts={'dies-only': 1}, jobs=2, kept=None, base=dict(cu={'m': [3, 4]}, funcs={}, line=0, rowdist=0, num=0, **dict(pb, attrs=1, attrs_first=['g DW_AT_external (none) → True'])),
               variants=[dict(name='i1', judge='dies-only', cu={'m': [3, 4]}, dcu=0, funcs={}, other=[], moved=0, drows=0, dline=0, num=0, dnum=0, order=[], rowchg=[], scopechg=[], lostmatch=[], **row)])
    L = V.table(res); assert 'attrs 1 (g DW_AT_external (none) → True)' in L[1] and 'dies-only' in L[2] and 'entries of .debug_info carry other attributes (DW_AT_inline, a type, a declaration line' in L[2] and 'stand in another order' not in L[2] and 'attrs 1→3 (full DW_AT_inline 1 → 3' in L[2], L[1:3]
    src = inspect.getsource(V.run); assert "dies_moved=bool(r['dieschg'] or r['attrchg'])" in src and "or r['attrs_closer']" in src and "or r['attrs_away'])" in src and '_attrs_dig(R[cu])' in src and "dies_.delta(B[cu].get('dies'), R[cu].get('dies'))" in src
    pl_ = V._link_place(dict(dies=sb), dict(dies=sa)); assert pl_['attrs'][:2] == [0, 3] and pl_['attrs'][3] == ['attrs.c'] and V._place_away(pl_) == ['attrs'] and V._place_away(V._link_place(dict(dies=sa), dict(dies=sb))) == [] and V._place_away(V._link_place(dict(dies=lacked), dict(dies=now))) == []
    assert V._place_text(pl_).strip().startswith('attrs 0→3 (attrs.c: full DW_AT_inline 1 → 3') and 'attrs' not in V._link_place(dict(dies=old), dict(dies=sa)) and "r.get('attrs_closer')" in inspect.getsource(V.link_check)
    for k in ('attrs + attrs_first[]', 'attrchg[CUs whose entries carry other attribute rows', 'attrs: [null, attribute rows that differ'): assert k in contracts.CONTRACTS['variants'][2], k
    assert '`attrs N`' in V.__doc__ and 'attr_diff(original, rebuilt)' in D.__doc__ and core.CODE_VERSION >= 11 and 'dies%d' in inspect.getsource(__import__('recoder.search', fromlist=['x']).link_key)

TESTS = [f1_grades, f2_complete_cus_and_self, f3_named_and_difflines, f4_lint_findings, f5_pattern_single_return, f6_pattern_cond_split, f7_env_detect, f8_func_spans,
         f9_strict_rules, f10_fixture_hygiene, f11_path_facts, f12_value_tracking, f13_candidate_moves_away, f14_dead_ends_and_anchors, f15_double_word_compares, f16_value_sources, f17_told_values_and_decided_branches, f18_branch_edges_and_traps, f19_argument_words, f20_locals_slots_and_bit_tests, f21_branch_targets_and_block_order, f22_scope_trees, f23_jump_tables, f24_tables_one_side_and_the_value_outside, f25_stack_frames, f26_kinds_of_difference, f27_block_order_of_real_dumps, f28_debug_info_entry_order_and_early_order, f29_block_listing_numbers, f30_who_points_at_an_abstract_instance_and_scopes_in_why, f31_attributes_of_debug_info_entries]

def run(verbose=False, out=print, toolchain=True):
    if not demo.have_fixtures():
        out('  --   fixtures missing (%s)' % demo.FIX); return 0, 1
    return demo.run_tests(TESTS, verbose, out)
