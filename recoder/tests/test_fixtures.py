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

TITLE = 'public fixture tests (comparer grades · lint findings · lint path facts · lint value tracking · lint 64-bit compares · lint value sources · candidate semantic check · pattern variants · env detect · strict rules · fixture hygiene)'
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
        assert ('release', 0, ('+', 16)) in f('orphan_temp').arg and not any(d[0] == 'g' and d[2] == 16 for d in f('orphan_temp').val), sorted(f('orphan_temp').arg, key=repr)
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
        assert lint._argwords(O, 'note') == (0, 4, 0) and lint._argwords(O, 'status_of')[:2] == (1, 0) and lint._argwords(O, 'reload')[:2] == (2, 0) and lint._argwords(O, 'put_mark') is None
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
    assert lint._argwords(O, 'say') == (0, 2, 0) and lint._hardfp(O) is False
    def facts(X, n):
        F = lint.Fn(X, [i for m, i in X.func_syms() if m == n][0], O); return F, F.run()
    Fo, fo = facts(O, 'decided'); Fr, fr = facts(R, 'decided')
    assert fo.guard == fr.guard and fo.after == fr.after and not any(g[2] == 'tst' for g in fo.guard) and len(Fo.ins) == len(Fr.ins) + 3, sorted(fo.guard, key=repr)
    assert {(p_, d) for nm, sg_, p_, d in facts(O, 'zero_const')[1].asrc} == {(p_, d) for nm, sg_, p_, d in facts(R, 'zero_const')[1].asrc} == {(0, ('c', 1)), (1, ('c', 255)), (2, ('s', b'start(%d)\n')), (3, ('c', 0))}
    for f in ('paths_orig.o', 'paths_wip.o'): assert all(not r['diff'] for r in lint.lint_obj(VSRC + '/' + f, VSRC + '/' + f, all_funcs=True)), f

TESTS = [f1_grades, f2_complete_cus_and_self, f3_named_and_difflines, f4_lint_findings, f5_pattern_single_return, f6_pattern_cond_split, f7_env_detect, f8_func_spans,
         f9_strict_rules, f10_fixture_hygiene, f11_path_facts, f12_value_tracking, f13_candidate_moves_away, f14_dead_ends_and_anchors, f15_double_word_compares, f16_value_sources, f17_told_values_and_decided_branches]

def run(verbose=False, out=print, toolchain=True):
    if not demo.have_fixtures():
        out('  --   fixtures missing (%s)' % demo.FIX); return 0, 1
    return demo.run_tests(TESTS, verbose, out)
