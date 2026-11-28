"""Package tests - they run without fixtures: probe (finding branches, inserting markers, natural forms, prediction combination, dump
reading), rejection of diagnostic markers on apply, crossport porting rules, finding class member functions, toolchain plug-ins (a real
compile with local, command assembly for docker / wine), linepad methods, the configuration loader, the forbidden-word check with its
allow list, environment detection helpers, evidence / limitations / JSON, the contract document.
Sources and the main DB are not changed (temporary files go to tests_tmp of the configuration). run(verbose, out) -> (passed, failed)."""
import os, re, sys, json, shutil, tempfile, inspect
from .. import core, toolchain, probe, crossport, guards, report, contracts, config, scrub, srctext, cli
from .. import patterns as PT
from ..tools import linepad

TITLE = 'package tests (probe · crossport · diagnostic markers · toolchain plug-ins · linepad · configuration · scrub · env · evidence / contracts)'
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
    for nm, var, kind in probe.natural_variants(ctx, B):
        assert not any(m in '\n'.join(var.lines or []) for m in C.diag_markers), nm

def g4_ds_hints():
    """Prediction combination (DS) and combination hints: 28, 71 and 4 percent combine to 3.8 percent; a one-step change that lands in the 18-22 percent window is found."""
    assert abs(probe.ds([28, 71, 4]) - 3.8) < 0.1 and abs(probe.ds([28, 29]) - 13.7) < 0.1 and probe.ds([]) is None
    pool = [('call', 71.0), ('call', 29.0), ('opcode values nonequal', 72.0), ('negative return', 4.0)]
    hs = probe.hints([('opcode values nonequal', 28.0), ('call', 71.0), ('negative return', 4.0)], pool, 18, 22)
    assert any(abs(v - 20.8) < 0.1 for v, how, c in hs) and all(18 < v < 22 for v, how, c in hs), hs

def g5_profile_parse():
    """Per-bb predictions and condition line numbers are read from a profile_estimate dump and mapped to src lines through the @N pins."""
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
    gl = probe.gen_lineno(SAMPLE); assert gl[3] == 12 and gl[4] == 13 and gl[0] == 1 and 2 not in gl, gl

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
    """Line pinning: the text after '@N' lands on line N. pad only fills, trim removes blank lines before, fit removes all blank lines and then joins lines, fit-tail starts with the blank lines at the end."""
    assert linepad.pad('a\n@4\nb\n') == 'a\n\n\nb\n'
    try: linepad.pad('a\nb\nc\n@2\nd\n'); raise AssertionError('a passed line was accepted')
    except linepad.LinepadError: pass
    assert linepad.trim('a\n\n\n@2\nb\n') == 'a\nb\n'
    assert linepad.fit('a\n\nb\n\nc\n@4\nd\n') == 'a\nb\nc\nd\n' and linepad.fit_tail('a\n\nb\n\nc\n@5\nd\n') == 'a\n\nb\nc\nd\n'
    assert linepad.fit('x = 1;\ny = 2;\n#if A\nz;\n@4\nd\n') == 'x = 1; y = 2;\n#if A\nz;\nd\n'            # preprocessor lines are not joined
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

TESTS = [g1_branches, g2_inject, g3_natural_forms, g4_ds_hints, g5_profile_parse, g6_diag_gate, h1_port_exact, h2_port_other_version, h3_families,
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
