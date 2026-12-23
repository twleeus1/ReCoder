"""Public tests of `recoder exec` (emu.py, emulib.py, execcmp.py) on the packaged fixtures tests/fixtures/exec/ - small objects built
from the C sources next to them (ops.c, beh.c, un.c; build.sh says how), no compiler needed to run the tests:
  - the emulator against a real CPU model: every t_* function of ops.c (integer, 64-bit, shifts, division, bit fields, switch tables,
    structures, recursion, calls through pointers, variable arguments, float / double arithmetic and conversions) must give the result
    the same code gave under qemu-arm (ops.json) - as ARMv5 soft float, Thumb-2 hard float and ARM VFP objects, with the compiler
    runtime helpers answered by the library models;
  - the comparison: functions that behave the same in other code are no difference; a different constant, message, text built on the
    stack, floating-point result is found (the world generator has to find the input); an uninitialised read is set aside as uninit,
    an endless loop as cut; a callee one build has inlined is followed; a linked shared object pair (PLT) works like the objects;
  - the pieces: printf / scanf / number parsing, prototypes of C sources, argument specifications, plants, the procedure call
    standard, the rules for unknown argument counts and cut runs, the limit on processes, the command and its contract;
  - the drivers a world finds by itself (kv.c): a constant the function compares a block argument or a static buffer with, a number
    it compares a member or a global with, a pointer where a run faulted on a word of the world (to data, to a function), the end of a function that never returns (--stop-at), a
    larger heap (--heap), fortified library calls answered under the name of their base function, the parameters of a hook, where a
    cut run stopped, the mark on a result with little coverage;
  - C++ member functions (cx.cpp): the object with the virtual table of its class, a std::string and a class object returned by
    callees, the constants of a jump table, a static object found by its source name, a symbol version in the linked original;
  - a number that is an address inside one of the two files only (ta.c): what a callee may write through a pointer is decided
    alike in both builds; which functions a hook of the command line is laid over, the drivers registered in the configuration for
    a run on files (the unit found by its original, --target, --no-registered), and what the result says about them;
  - what is no argument and what is one (ts.c): the mode word of open() / openat() without O_CREAT, the words of system call
    wrappers (the request of ioctl, a left-over third word), and worlds in which both builds stop early - counted apart, the
    call a fault ended both runs in compared when it writes memory or goes through a pointer.
  - a callee declared to return bool (bo.cpp): answered with 0 / 1 only, so that a test of the whole word and a test of the low
    byte of its result are the same program.
Nothing is written outside the scratch space. run(verbose, out) -> (passed, failed)."""
import os, sys, json, struct
from .. import emu, emulib, execcmp as X

TITLE = 'exec (emulator against qemu results · behaviour comparison on fixtures · library models · world rules · command)'
FX = os.path.dirname(os.path.abspath(__file__)) + '/fixtures/exec'
TESTS = []
def test(f): TESTS.append(f); return f

def _cmp(o, r, fn, n=300, **kw):
    kw.setdefault('time', 0)
    return X.compare_function(FX + '/' + o, FX + '/' + r, fn, kw.pop('rsym', fn), X.api_options(worlds=n, **kw))

@test
def e1_emulator_against_qemu():
    """Every t_* function of ops.c on the recorded inputs: the result word of the emulator = the result under qemu-arm."""
    T = json.load(open(FX + '/ops.json')); msgs = []
    for obj, key in (('ops_arm.o', 'soft'), ('ops_thumb.o', 'hard'), ('ops_vfp.o', 'hard')):
        img = emu.Image(FX + '/' + obj); c = emu.Cpu(img); sg = emulib.Sigs(FX + '/' + obj, img.hard); bad = []
        assert img.hard == (key == 'hard'), (obj, img.hard)
        for t, a, b, cc, want in T[key]:
            for junk in (0, 1):
                c.reset(junk); c.follow = {'*'}
                lib = emulib.Lib(c, sg, dict(seed=0, ret=0, plan={}))
                st = c.run(c.start('t_' + T['names'][t], [a, b, cc]), lib, 2000000)
                if st != 'ok' or c.r[0] != want: bad.append((T['names'][t], hex(a), hex(b), hex(cc), st, hex(c.r[0]), hex(want)))
        assert not bad, (obj, len(bad), bad[:3])
        msgs.append('%s: %d runs agree with qemu' % (obj, 2 * len(T[key])))
    return msgs

@test
def e2_same_behaviour_in_other_code():
    msgs = []
    for o, r in (('beh_o_arm.o', 'beh_r_arm.o'), ('beh_o_thumb.o', 'beh_r_thumb.o')):
        for fn, kw in (('s_sum', {}), ('s_text', {}), ('s_user', dict(args='D', ret='d'))):
            x = _cmp(o, r, fn, **kw)
            assert not x['error'] and x['differ'] == 0 and x['uninit'] == 0 and x['same'] >= 250, (o, fn, {k: x[k] for k in ('error', 'same', 'differ', 'uninit', 'cut', 'arity')}, x['examples'][:1])
            assert x['cov']['orig'][0] >= 0.8 * x['cov']['orig'][1], (o, fn, x['cov'])
        msgs.append('%s: s_sum (stores in another order) · s_text · s_user: no difference' % o[6:-2])
    return msgs

@test
def e3_differences_are_found():
    msgs = []
    for o, r in (('beh_o_arm.o', 'beh_r_arm.o'), ('beh_o_thumb.o', 'beh_r_thumb.o')):
        x = _cmp(o, r, 'd_const'); f = x['first']
        assert x['differ'] > 0 and f and 'ext_log(1, text"mode 2 of 7' in f['orig'][0] and 'mode 1 of 7' in f['rebuilt'][0], (o, x['differ'], f)
        x = _cmp(o, r, 'd_parse', n=600); f = x['first']                    # needs strtod to set *end, and a negative number among the words
        assert x['differ'] > 0 and 'size too small' in f['orig'][0] and 'out of range' in f['rebuilt'][0], (o, x['differ'], f)
        x = _cmp(o, r, 'd_text'); f = x['first']                            # text formatted into a buffer on the stack, seen when it is passed on
        assert x['differ'] > 0 and 'ext_emit(stack"v=' in f['orig'][0] and f['orig'][0] != f['rebuilt'][0], (o, x['differ'], f)
        x = _cmp(o, r, 'd_word', n=600); f = x['first']                     # the word "close" comes from the strings of the function / what strcmp saw (as a string argument, or put into a block argument)
        assert x['differ'] > 0 and 'ext_get(2)' in f['orig'][0] and 'ext_get(3)' in f['rebuilt'][0] and '"close"' in f['input'], (o, x['differ'], f)
        x = _cmp(o, r, 'd_scale', args='D ?'); f = x['first']               # a double result: d0 with hard float, r0:r1 with soft float (read off the caller s_user)
        assert x['differ'] > 0 and x['ret'].startswith('d0' if 'thumb' in o else 'r0:r1') and f['orig'][0].startswith('return ') and f['orig'][0] != f['rebuilt'][0], (o, x['ret'], f)
        msgs.append('%s: constant argument · message after strtod · text on the stack · word found for strcmp · double result' % o[6:-2])
    return msgs

@test
def e4_uninit_cut_follow():
    x = _cmp('un_o_arm.o', 'un_r_arm.o', 'u_ret')                            # r is read without a value for k <= 5: stack junk against register junk
    assert x['differ'] == 0 and x['uninit'] > 0 and x['same'] > 0, {k: x[k] for k in ('same', 'differ', 'uninit', 'cut')}
    y = _cmp('beh_o_arm.o', 'beh_r_arm.o', 's_loop', steps=20000)            # g_mode == 5: the loop never ends - cut, and no difference up to there
    assert y['differ'] == 0 and y['cut'] > 0 and y['same'] > 0 and any(k.startswith('steps') for k in y['stops']), {k: y[k] for k in ('same', 'differ', 'cut', 'stops')}
    z = _cmp('beh_o_thumb.o', 'beh_r_thumb.o', 's_follow'); f = z['first']   # the rebuild calls helper(), the original has it inlined
    assert z['differ'] > 0 and 'call helper(' in f['rebuilt'][0] and 'ext_emit("helper"' in f['orig'][0], f
    assert any('--follow helper' in n for n in z['notes']), z['notes']      # ... and the result says so
    w = _cmp('beh_o_thumb.o', 'beh_r_thumb.o', 's_follow', follow=['helper'])
    assert w['differ'] == 0 and w['same'] >= 250, {k: w[k] for k in ('same', 'differ', 'uninit', 'cut')}
    return ['u_ret: uninit %d / differ 0' % x['uninit'], 's_loop: cut %d (%s)' % (y['cut'], ', '.join(y['stops'])), 's_follow: differs without --follow helper (%d), same with it' % z['differ']]

@test
def e5_linked_shared_objects():
    """The same functions from two linked shared objects: calls go through the PLT (named by their relocations), globals through the GOT."""
    img = emu.Image(FX + '/beh_o.so')
    assert not img.rel and img.bias and {'ext_log', 'ext_get', 'ext_emit', 'sprintf', 'strtod', 'strcmp'} <= set(img.ext) and img.tramp, (img.bias, sorted(img.ext)[:8])
    x = _cmp('beh_o.so', 'beh_r.so', 'd_const'); f = x['first']
    assert x['differ'] > 0 and 'mode 2 of 7' in f['orig'][0] and 'mode 1 of 7' in f['rebuilt'][0], f
    y = _cmp('beh_o.so', 'beh_r.so', 's_sum'); z = _cmp('beh_o.so', 'beh_r.so', 'd_parse', n=600)
    assert y['differ'] == 0 and y['same'] >= 250 and z['differ'] > 0 and 'out of range' in z['first']['rebuilt'][0], (y['same'], y['differ'], z['differ'])
    for fx in ('beh_o.so', 'beh_r.so', 'beh_r_thumb.o', 'beh_o_arm.o'):       # the globals a function refers to: through the GOT, a movw / movt pair, a literal
        sd = X.Side(FX + '/' + fx, X.DEFAULTS)
        assert 'g_state' in sd.describe('s_sum')['objs'] and 'g_mode' in sd.describe('s_loop')['objs'], (fx, sd.describe('s_sum')['objs'])
    t = _cmp('beh_o.so', 'beh_r_thumb.o', 's_sum')                           # a linked original against a relocatable rebuild
    assert t['differ'] == 0 and t['same'] >= 250, {k: t[k] for k in ('error', 'same', 'differ')}
    return ['PLT calls named: %s ...' % ', '.join(sorted(n for n in img.ext if n.startswith('ext_'))), 'd_const / d_parse differ, s_sum same; linked original against .o: same']

class _Mem:
    def __init__(self): self.b = {}
    def cstr(self, a, mx=0): return self.b.get(a)
    def r32(self, a): return self.w[a]
    def w32(self, a, v): self.b[('w', a)] = v
    def wr(self, a, bs): self.b[('b', a)] = bs
class _Cpu:
    """Just what cfmt / cscanf / fetch use of a Cpu."""
    def __init__(self, r, stack=(), s=None): self.r = list(r) + [0] * (13 - len(r)) + [0x1000, 0, 0]; self.mem = _Mem(); self.mem.w = {0x1000 + 4 * i: v for i, v in enumerate(stack)}; self.s = s or [0] * 32
    def cstr(self, a, mx=0): return self.mem.cstr(a)

@test
def e6_library_pieces():
    c = _Cpu([0, 0x300, 42, 0xffffffff], stack=[0x2a, 65, 7, 0xdead] + list(struct.unpack('<II', struct.pack('<d', 0.1)))); c.mem.b[0x300] = b'abc'
    t = emulib.cfmt(c, '%s=%d|%5u|%-4x|%c|%03d|%.2f|%%', emulib.Va(c, start=1))        # words r1.. then the stack; a double in an even pair of words
    assert t == 'abc=42|4294967295|2a  |A|007|0.10|%', t
    c = _Cpu([0, 0, 0x300, 0xfffffffb], stack=[0x12345678, 1]); c.mem.b[0x300] = b'abc'
    assert emulib.cfmt(c, '%s %d %llx', emulib.Va(c, start=2)) == 'abc -5 112345678', emulib.cfmt(c, '%s %d %llx', emulib.Va(c, start=2))
    class _N:                                                # a pointer printed with %x / %d is named by its conversion: digits alone do not tell hexadecimal from decimal
        def nv(self, v): return '&tab+8' if v == 0x49647c else v
        def ctext(self, t): return t.replace('49647c', '<&tab+8>')
    c = _Cpu([0, 0x49647c, 0x49647c, 496478], stack=[0x300]); c.mem.b[0x300] = b'at 49647c'
    t, n = emulib.cfmt(c, 'p=%x q=%d r=%d %s', emulib.Va(c, start=1), _N())
    assert t == 'p=49647c q=4809852 r=496478 at 49647c' and n == 'p=<&tab+8> q=<&tab+8> r=496478 at <&tab+8>', (t, n)
    assert emulib.parse_int('  -0x1fz', 0) == (-31, 7) and emulib.parse_int('077', 0) == (63, 3) and emulib.parse_int('12ab', 10) == (12, 2) and emulib.parse_int('x', 10) == (0, 0)
    assert emulib.parse_float(' -2.5e1q') == (-25.0, 7) and emulib.parse_float('.5') == (0.5, 2) and emulib.parse_float('abc') == (0.0, 0)
    c = _Cpu([0, 0, 0x400, 0x404], stack=[0x408]); n = emulib.cscanf(c, '12 0x1f word', '%d %x %s', emulib.Va(c, start=2))
    assert n == 3 and c.mem.b[('w', 0x400)] == 12 and c.mem.b[('w', 0x404)] == 31 and c.mem.b[('b', 0x408)] == b'word\0', (n, c.mem.b)
    P = emulib.parse_protos('int f(int a, const char *b, double *c);\nvoid g(void);\nchar *h(struct x *p, unsigned long long q, ...);\nstatic double k(unsigned n, char **argv, void *arg) {\n return 0; }\nint twice(int);\nlong twice(long, long);\n')
    assert P['f'] == ('w', ['w', 'S', 'p'], False) and P['g'] == ('v', [], False) and P['h'] == ('s', ['p', 'x'], True) and P['k'] == ('d', ['w', 'A', 'p'], False) and 'twice' not in P, P
    # the procedure call standard: a 64-bit value in an even pair of words, doubles in VFP registers when the file passes them there
    c = _Cpu([1, 0xaa, 0x11, 0x22], stack=[5, 6, 7, 8], s=[0] * 2 + list(struct.unpack('<II', struct.pack('<d', 2.5))) + [0] * 28)
    assert emulib.fetch(c, 'wxwx', False) == [('w', 1), ('x', 0x2200000011), ('w', 5), ('x', 0x800000007)], emulib.fetch(c, 'wxwx', False)
    c.s[0:2] = struct.unpack('<II', struct.pack('<d', 1.5))
    assert emulib.fetch(c, 'dwd', True) == [('d', 1.5), ('w', 1), ('d', 2.5)] and emulib.fetch(c, 'wd', False)[1][0] == 'd', emulib.fetch(c, 'dwd', True)
    assert emulib.canon('__libc_malloc') == 'malloc' and emulib.canon('f.constprop.3') == 'f' and emulib.canon('__memcpy_from_thumb') == 'memcpy' and emu.clone_of('f.isra.2.constprop.9') == ('constprop', 'isra')
    assert emu.src_names('_ZN3Box3setEi') == ('set', 'Box::set') and emu.src_names('_ZL3runPv') == ('run',) and emu.src_names('plain') == ()
    for nm in ('strlen', 'memcpy', 'sprintf', 'strtod', 'strtol', 'malloc', 'free', '_Znwj', '_ZdlPv', '__aeabi_idivmod', '__aeabi_dadd', 'pow', 'sincos', 'sscanf', 'strtok'): assert nm in emulib.MODELS, nm
    assert '_ZNSsC1EPKcRKSaIcE' in emulib.OPTIONAL['cow-string'] and emulib.RETVALS['access'] == (0, -1)
    c = emu.Cpu(emu.Image(FX + '/beh_o_arm.o')); c.reset(0); N = emulib.Norm(c); jb = bytes([c.J & 0xff])
    b1 = c.inbuf('t1', b'volt=1,cur=' + jb * 8 + b'\0'); b2 = c.inbuf('t2', b'ab' + jb * 8 + b'\0'); b3 = c.inbuf('t3', b'whole text\0')
    assert N.ptr(b1)[0].endswith('"volt=1,cur=\u2026"') and '"' not in str(N.ptr(b2)[0]) and N.ptr(b3)[0].endswith('"whole text"'), (N.ptr(b1), N.ptr(b2), N.ptr(b3))
    return ['printf / scanf / number parsing / prototypes / argument words / names / text that runs into bytes nothing wrote']

@test
def e7_world_rules():
    S = X.parse_specs('3 ? s:hi S:a|b b:16 B:8 ctx:0x40 v:0x20 d:1.5 D F Q f:fn g:obj a argc argv null argv:x|y cs')
    assert [k for k, v in S] == ['int', '?', 's', 'S', 'b', 'B', 'ctx', 'v', 'd', 'D', 'F', 'Q', 'f', 'g', 'a', 'argc', 'argv', 'null', 'argv', 'cs'] and S[3][1] == ['a', 'b'] and S[6][1] == 0x40 and S[18][1] == ['x', 'y'], S
    p = X.parse_plant('tab+0x10+8*4:1=0/1/s:on/&sym/blob')
    assert (p['name'], p['off'], p['stride'], p['count'], p['size'], p['values']) == ('tab', 16, 8, 4, 1, ['0', '1', 's:on', '&sym', 'blob']), p
    call = lambda name, items, open_=False, clone=(): ('call', name, tuple(items), open_, clone)
    A = dict(status='ok', ev=[call('f', [(1, 1), ('"x"', 0x20000)]), ('ret', ((0, 0),)), ('end', 'ok')])
    same = lambda B: X.compare(A, B)
    assert same(dict(status='ok', ev=[call('f', [(1, 1), ('"x"', 0x30000)]), ('ret', ((0, 0),)), ('end', 'ok')])) == ('same', None)            # another address, the same string
    assert same(dict(status='ok', ev=[call('f', [(1, 1), (0x20000, 0x20000)]), ('ret', ((0, 0),)), ('end', 'ok')])) == ('same', None)          # the same number read two ways: a constant that falls on a string of one build
    assert same(dict(status='ok', ev=[call('f', [(1, 1), ('"y"', 0x20000)]), ('ret', ((0, 0),)), ('end', 'ok')])) == ('differ', 0)             # two texts at the same address of both builds: two values
    assert X.same_item(('"\u2026R\n"', 0x30000), ('"abc"', 0x30000)) and X.same_item(('""', 0x30000), ('"abc"', 0x30000))        # a number that falls inside a constant / on an empty one: the same number
    assert X.same_item(('"\u2026line"', 0x30000), ('"line"', 0x31000)) and not X.same_item(('"\u2026line"', 0x30000), ('"lime"', 0x31000))     # the tail of a merged constant against a constant of its own
    ind = lambda v: dict(status='ok', ev=[call('indirect', [('blob', 0x50000000), (v, v), (9, 9)], True), ('end', 'ok')])                        # a call through a pointer: target and first word count
    assert X.compare(ind(1), ind(2)) == ('differ', 0) and X.compare(ind(1), ind(1)) == ('same', None)
    assert same(dict(status='ok', ev=[call('f', [(2, 2), ('"x"', 0x20000)]), ('ret', ((0, 0),)), ('end', 'ok')])) == ('differ', 0)
    assert same(dict(status='ok', ev=[call('g', [(1, 1), ('"x"', 0x20000)]), ('ret', ((0, 0),)), ('end', 'ok')])) == ('differ', 0)
    assert X.same_item(('&dot+0"."', 0x20000), ('"."', 0x31000)) and not X.same_item(('&a+0"."', 0x20000), ('&b+0"."', 0x31000)) and not X.same_item(('"."', 1), ('","', 2))   # a literal merged into a named object
    st = lambda t: ('stack"%s"' % t, 0x7effff00)                                                                                   # the same stack address in both builds, other text: a difference
    assert X.compare(dict(status='ok', ev=[call('f', [st('ab')]), ('end', 'ok')]), dict(status='ok', ev=[call('f', [st('ac')]), ('end', 'ok')])) == ('differ', 0)
    O = dict(status='ok', ev=[call('f', [(1, 1), (9, 9)], True), ('end', 'ok')])                                                   # argument count not known: the shorter list decides, a difference is 'arity'
    assert X.compare(O, dict(status='ok', ev=[call('f', [(1, 1)], True), ('end', 'ok')])) == ('same', None)
    assert X.compare(O, dict(status='ok', ev=[call('f', [(1, 1), (8, 8)], True), ('end', 'ok')])) == ('arity', 0)
    assert X.compare(O, dict(status='ok', ev=[call('f', [(2, 2), (9, 9)], True), ('end', 'ok')])) == ('differ', 0)                 # ... but the first word is an argument
    assert X.compare(dict(status='ok', ev=[call('f', [(1, 1)], False, ('constprop',)), ('end', 'ok')]), dict(status='ok', ev=[call('f', [(1, 1), (5, 5)]), ('end', 'ok')])) == ('same', None)   # another clone of the callee
    assert X.compare(dict(status='ok', ev=[call('f', [(1, 1), ('-', None)]), ('end', 'ok')]), dict(status='ok', ev=[call('f', [(1, 1), (7, 7)]), ('end', 'ok')])) == ('same', None)             # a word the callee never reads
    assert X.compare(dict(status='ok', ev=[('ret', (('undef', None),)), ('end', 'ok')]), dict(status='ok', ev=[('ret', ((5, 5),)), ('end', 'ok')])) == ('uninit', 0)                      # junk against a value
    cut = dict(status='steps', ev=[call('f', [(1, 1), ('"x"', 0x20000)]), ('end', 'steps')])                                      # cut after the first event: agrees up to there
    assert same(cut) == ('cut', 1) and X.compare(cut, cut) == ('cut', None)
    assert same(dict(status='fault: x', ev=[call('g', []), ('end', 'fault')])) == ('differ', 0)                                   # differs before the cut
    m = lambda v: ('mem', (('&g+0', v, v), ('&g+4', 1, 1)))
    assert X.compare(dict(status='ok', ev=[m(5), ('end', 'ok')]), dict(status='ok', ev=[m(5), ('end', 'ok')])) == ('same', None) and X.compare(dict(status='ok', ev=[m(5), ('end', 'ok')]), dict(status='ok', ev=[m(6), ('end', 'ok')])) == ('differ', 0)
    assert 1 <= X.default_jobs(100) <= 8 and X.default_jobs(1) == 1 and X.MAXJOBS == 16
    assert X.run_jobs([], 64)[0] == [] and X.fmt_specs(X.parse_specs('argc argv ctx:0x40')) == 'argc argv ctx:0x40'
    return ['argument specifications · plants · raw / normalised values · unknown argument counts · clones · cut runs · process limit']

@test
def e8_command_and_contract():
    """`recoder exec <original> <rebuilt> <function...>`: text and JSON result, exit code 5 when a function differs; contract and evidence."""
    from .. import cli, contracts, report
    ps = cli.build_parser(); assert 'exec' in contracts.CONTRACTS and not contracts.missing(ps)
    a = ps.parse_args(['exec', FX + '/beh_o_arm.o', FX + '/beh_r_arm.o', 'd_const', 's_sum', 'nosuch', '-n', '200', '-j', '2', '--time', '0'])
    with report.capture() as buf: r = cli.p_exec(a)
    txt = buf.getvalue(); by = {f['name']: f for f in r['funcs']}
    assert r['_exit'] == 5 and r['differ'] == 1 and r['missing'] == ['nosuch'] and by['d_const']['differ'] > 0 and by['s_sum']['differ'] == 0, (r['_exit'], r['differ'], r['missing'])
    assert 'DIFFERS' in txt and 'no difference' in txt and 'not run: no such function' in txt and 'mode 2 of 7' in txt, txt[:600]
    for k in ('worlds', 'same', 'differ', 'uninit', 'cut', 'arity', 'cov', 'first', 'examples', 'args', 'ret', 'abi', 'status', 'cuts', 'weak'): assert k in by['d_const'], k
    rep = report.Report('exec', []); report.attach(rep, a, r)
    assert any(e['kind'] == 'run' for e in rep.evidence) and any(l['kind'] == 'coverage' and 'not equality' in l['what'] for l in rep.limitations), (rep.evidence, rep.limitations)
    json.dumps(rep.doc(), default=report._js)
    a = ps.parse_args(['exec', FX + '/beh_o_thumb.o', FX + '/beh_r_thumb.o', 's_follow', '--follow', 'helper', '-n', '100', '--time', '0'])
    with report.capture() as buf: r = cli.p_exec(a)
    assert not r.get('_exit') and r['differ'] == 0, r
    a = ps.parse_args(['exec', FX + '/kv_o_arm.o', FX + '/kv_r_arm.o', 's_main', 's_big', '--stop-at', 'sleep:2', '--heap', '32M', '--nargs', 'ext_put=2', '-n', '20', '--time', '0', '-j', '1', '-v'])
    with report.capture() as buf: r = cli.p_exec(a)
    by = {f['name']: f for f in r['funcs']}
    assert by['s_main']['same'] == 20 and by['s_big']['same'] == 20 and r['weak'] == 0, {k: (v['same'], v['cut']) for k, v in by.items()}
    a = ps.parse_args(['exec', FX + '/kv_o_arm.o', FX + '/kv_r_arm.o', 's_big', '-n', '10', '--time', '0', '-j', '1'])
    with report.capture() as buf: r = cli.p_exec(a)
    assert 'WEAK' in buf.getvalue() and 'weak: the worlds reached under 30%' in buf.getvalue() and '--heap' in buf.getvalue(), buf.getvalue()[:500]
    return ['text + JSON result, exit 5 on a difference, contract and evidence wired; --stop-at / --heap; WEAK mark']

def _kv(fn, n=300, arch='arm', **kw):
    return _cmp('kv_o_%s.o' % arch, 'kv_r_%s.o' % arch, fn, n, **kw)

@test
def e9_drivers_found_by_the_worlds():
    msgs = []
    for arch in ('arm', 'thumb'):
        x = _kv('d_chan', arch=arch); f = x['first']                         # strcmp(block->name, "spidev"): a later world holds the constant in the block
        assert x['differ'] > 0 and 'chan three' in f['orig'][0] and 'chan 3' in f['rebuilt'][0] and 'arg0+0x4: "spidev"' in f['input'], (arch, x['differ'], f)
        y = _kv('d_rx', arch=arch); f = y['first']                           # strncmp(static buffer, "VOLT", 4): the same for a static object (and two texts at one address are two values)
        assert y['differ'] > 0 and 'volt line' in f['orig'][0] and 'VOLT line' in f['rebuilt'][0] and '&rx_line+0x0: "VOLT"...' in f['input'], (arch, y['differ'], f)
        z = _kv('d_ptr', arch=arch, show=40); f = z['first']      # d->first->next->id, then a call through d->first->cb: a block, a block in it, a callback
        assert z['differ'] > 0 and f['orig'][0].startswith('call ') and f['orig'][0] != f['rebuilt'][0] and 'block(' in f['input'], (arch, z['differ'], f)
        assert any('callback' in e['input'] and e['orig'][0].startswith('call callback') for e in z['examples']), [e['input'] for e in z['examples']]      # ... also with a callback where the null pointer was
        assert z['cov']['orig'][0] == z['cov']['orig'][1], z['cov']
        v = _kv('d_num', 600, arch=arch, lib=dict(nargs={'ext_put': 2})); f = v['first']    # c->id == 74565 and g_level == 9001: a traced run of a world that reached new code tells what the two are compared with
        assert v['differ'] > 0 and 'ext_put(1, ' in f['orig'][0] and 'ext_put(2, ' in f['rebuilt'][0] and 'arg0+0x0: 74565' in f['input'] and '&g_level+0x0: 9001' in f['input'], (arch, v['differ'], f)
        msgs.append('%s: constant put into a block argument / a static buffer; pointers put where a run faulted; numbers a member and a global are compared with (%d + %d + %d + %d worlds differ)' % (arch, x['differ'], y['differ'], z['differ'], v['differ']))
    return msgs

@test
def e10_stop_heap_aliases_cut_position():
    L = dict(nargs={'ext_put': 2})
    x = _kv('s_main', 40, args='?', lib=dict(L, events=300)); q = x['cuts'][0]            # never returns: every world is cut - and the result says where
    assert x['same'] == 0 and x['cut'] == 40 and x['weak'] is False and q['func'] == 's_main' and q['in_call'] in ('ext_put', 'sleep') and q['n'] > 0 and 'in the call of' in list(x['stops'])[0], (x['cut'], x['cuts'][:1], x['stops'])
    y = _kv('s_main', 200, args='?', lib=dict(L, stop_at=['sleep:3']))                    # ... ended at the third sleep: compared as a whole
    assert y['same'] == 200 and y['cut'] == 0 and list(y['status']) == ['exit'], (y['same'], y['cut'], y['status'])
    z = _kv('d_main', 100, args='?', lib=dict(L, stop_at=['sleep:3'])); f = z['first']
    assert z['differ'] > 0 and 'ext_put(100, 1)' in f['orig'][0] and 'ext_put(100, 2)' in f['rebuilt'][0], f
    w = _kv('d_main', 100, args='?', lib=dict(L, stop_at=['sleep']))                      # ended at the first sleep: before the difference of the second round
    assert w['differ'] == 0 and w['same'] == 100, (w['differ'], w['same'])
    a = _kv('s_big', 30); q = a['cuts'][0]                                                # 12 MB from a heap of 8 MB: cut, marked weak, the reason names the option
    assert a['cut'] == 30 and a['weak'] and '--heap' in q['reason'] and q['in_call'] == 'malloc' and q['offset'] > 0, (a['cut'], a['weak'], a['cuts'][:1])
    b = _kv('s_big', 30, heap=64 << 20)
    assert b['same'] == 30 and b['cut'] == 0 and not b['weak'], (b['same'], b['cut'])
    assert X.size_arg('64M') == 64 << 20 and X.size_arg('0x1000') == 4096 and X.size_arg('8k') == 8192
    # fortified calls: __poll_chk / __read_chk answered by what a hook says for poll / read, with the arguments of the base function
    h = _kv('s_rd', 60, hook=FX + '/kv_hook.py'); t = _kv('s_rd', 60, arch='thumb', hook=FX + '/kv_hook.py', hook_args={'n': '4'})
    assert h['same'] == 60 and h['cov']['orig'][0] >= 0.9 * h['cov']['orig'][1] and t['same'] == 60 and t['cov']['orig'][0] < h['cov']['orig'][0] * 1.0 + 1, (h['same'], h['cov'], t['cov'])
    assert emulib.family('__poll_chk') == 'poll' and emulib.family('__read') == 'read' and emulib.family('__sprintf_chk') == 'sprintf' and emulib.family('strlen') == 'strlen'
    assert emulib.base_args('__sprintf_chk', [1, 2, 3, 4, 5]) == [1, 4, 5] and emulib.base_args('__read_chk', [3, 9, 16, 32]) == [3, 9, 16] and emulib.base_args('read', [1, 2, 3]) == [1, 2, 3]
    ft = emulib.famtable({'__read': 1, 'poll': 2, '__memcpy_chk': 3}); assert ft['read'] == 1 and ft['poll'] == 2 and ft['memcpy'] == 3 and ft['__memcpy_chk'] == 3, ft
    assert emulib.retvals({'poll': [7]}, '__poll_chk') == [7] and emulib.retvals(None, '__open_2') == emulib.RETVALS['open']
    c = _kv('s_loop', 40) if False else _cmp('beh_o_arm.o', 'beh_r_arm.o', 's_loop', 200, steps=20000)
    lp = [q for q in c['cuts'] if q['reason'].startswith('steps')]
    assert lp and lp[0]['loop'] and lp[0]['loop'][0][0] == 's_loop' and any('in the loop' in k for k in c['stops']), (c['cuts'][:2], c['stops'])
    return ['s_main: cut %d without --stop-at, same %d with sleep:3; d_main differs in the second round only' % (x['cut'], y['same']), 's_big: heap 8M cut (%s), 64M same' % q['reason'][:40],
            's_rd: hook answers for read / poll reach the fortified calls (coverage %d/%d)' % tuple(h['cov']['orig']), 'cut position: %s' % list(c['stops'])[0]]

@test
def e11_cxx_member_functions():
    o = X.api_options(models=['cow-string'])
    S = X.Side(FX + '/cx_o_arm.o', o); E = X.Side(FX + '/cx_o.elf', o)
    assert X.vtable_of('_ZN3Box5d_runEi') == '_ZTV3Box' and X.vtable_of('_ZN2ns3BoxC1Ev') == '_ZTVN2ns3BoxE' and X.vtable_of('_ZN3BoxaSERKS_') == '_ZTV3Box' and X.vtable_of('_Z5s_outi') is None
    for sd in (S, E):
        assert sd.result_layout('_ZN3Box5labelEi') == [(0, 'str')], sd.result_layout('_ZN3Box5labelEi')                    # a std::string is constructed on the address in the first argument word
        lay = dict(sd.result_layout('_ZN3Box4nextEv')); assert lay.get(0) == 'w' and lay.get(4) == 'w' and 8 in lay, lay   # Item: kind, text, val
        assert {150, 152, 155} <= sd.describe('_ZN3Box5d_runEi')['ints'] and sd.cpu.sym('n_calls') == sd.cpu.sym('_ZL7n_calls') is not None       # the cases of the jump table; a static by its source name
    assert '_ZSt4cout' in [n for a, z, n in E.img.objs] and not any('@' in n for a, z, n in E.img.objs) and E.target(E.img.funcs['_Z5s_outi'][0] + 0) is not None      # the symbol version is no part of the name
    assert emu.obj_names('_ZL5table') == ('table',) and emu.obj_names('_ZZN1A3runEvE5count_0') == ('count', 'A::run::count') and emu.obj_names('_ZTV3Box') == ()
    x = _cmp('cx_o_arm.o', 'cx_r_arm.o', '_ZN3Box5d_runEi', 400, models=['cow-string']); f = x['first']
    assert x['args'].startswith('this ?') and x['differ'] > 0 and 'kind 152' in f['orig'][0] and 'one-five-two' in f['rebuilt'][0] and x['cov']['orig'][0] >= 0.75 * x['cov']['orig'][1], (x['args'], x['differ'], x['cov'], f)
    y = _cmp('cx_o_arm.o', 'cx_r_arm.o', '_ZN3Box5d_runEi', 150, models=['cow-string'], specs=X.parse_specs('ctx ?'))           # without the table the first virtual call is where it ends
    assert y['differ'] == 0 and y['cov']['orig'][0] < x['cov']['orig'][0], (y['differ'], y['cov'], x['cov'])
    z = _cmp('cx_o.elf', 'cx_r_arm.o', '_ZN3Box5s_runEi', 300, models=['cow-string']); w = _cmp('cx_o.elf', 'cx_r_arm.o', '_Z5s_outi', 100, models=['cow-string'])    # linked original against a .o
    assert z['differ'] == 0 and z['same'] >= 250 and z['cov']['orig'][0] >= 0.75 * z['cov']['orig'][1] and w['differ'] == 0 and w['same'] == 100, ({k: z[k] for k in ('same', 'differ', 'cut')}, z['cov'], w['differ'], w['examples'][:1])
    return ['Box::d_run: virtual table, std::string and Item results, jump table - difference found, coverage %d/%d (without the table %d)' % (x['cov']['orig'][0], x['cov']['orig'][1], y['cov']['orig'][0]),
            'linked original against .o: Box::s_run / s_out same (static by name, cout without its symbol version)']

@test
def e12_junk_in_front_of_a_difference_and_objects():
    """An event with junk does not hide the difference behind it; an object with data larger than a branch reaches, the address of
    the callbacks, text with a number one side only reads as an address (tw.c)."""
    NA = dict(nargs=dict(ext_get=1, ext_put=1, ext_open=2))
    x = _cmp('tw_o0_arm.o', 'tw_r_arm.o', 'w_after', lib=NA); f = x['first']     # ext_put(r) with r not set for k <= 5 - then fopen-like "a" against "w"
    assert x['differ'] > 0 and f and 'ext_open(' in f['orig'][0] and f['orig'][0] != f['rebuilt'][0], ({k: x[k] for k in ('same', 'differ', 'uninit', 'cut')}, f)
    y = _cmp('tw_o0_arm.o', 'tw_r_arm.o', 'w_after_eq', lib=NA)                  # ... without that difference: junk only
    assert y['differ'] == 0 and y['uninit'] > 0 and y['same'] > 0, {k: y[k] for k in ('same', 'differ', 'uninit', 'cut')}
    ea = [('call', 'f', (('undef', None),), False, ()), ('call', 'g', (('"a"', 1),), False, ()), ('end', 'ok')]
    eb = [('call', 'f', ((7, 7),), False, ()), ('call', 'g', (('"w"', 2),), False, ()), ('end', 'ok')]; inf = {}
    assert X.compare(dict(ev=ea, status='ok'), dict(ev=eb, status='ok'), inf) == ('differ', 1) and inf['undef'] == 0
    assert X.compare(dict(ev=ea[:1] + ea[2:], status='ok'), dict(ev=eb[:1] + eb[2:], status='ok')) == ('uninit', 0)
    assert not X._wild('"\u2026a"') and X._wild('ro:0011') and X._wild('"\x01\xff"')      # the mark of a text inside a constant is no byte of the text
    assert X.diff_sig(('call', 'g', (('stack"/x\u2026"', 5), ('"a"', 1)), False, ()), ('call', 'g', (('stack"/x\u2026"', 5), ('"w"', 2)), False, ())) == ('call', 'g', ((1, '"a"', '"w"'),))
    # an object whose .bss lies between the code and the outside functions: the call is a call of ext_get, not one through a wild address
    z = _cmp('tw_o_thumb.o', 'tw_r_thumb.o', 'w_far', n=60, lib=NA)
    I = emu.Image(FX + '/tw_o_thumb.o'); far = max(a + sz for a, sz, nm, fl in I.secs); code = [a for a, sz, nm, fl in I.secs if fl & 4]
    assert z['differ'] == 0 and z['same'] == 60 and far - min(code) > (16 << 20) and abs(I.ext['ext_get'] - max(code)) < (1 << 20), ({k: z[k] for k in ('same', 'differ', 'cut')}, hex(I.ext['ext_get']))
    t = _cmp('tw_o_thumb.o', 'tw_r_thumb.o', 'w_far', n=3, trace=True, lib=NA)
    assert any(e.startswith('call ext_get(') for e in t['trace']['orig']) and any(e.startswith('call ext_get(') for e in t['trace']['rebuilt']), t['trace']
    # the callbacks of a world: one address in every file (the rebuild is three pages larger) - the page of a pointer of the world is the same number
    R = emu.Image(FX + '/tw_r_thumb.o')
    assert I.callbacks == R.callbacks and I.callbacks[0] == emu.CALLBACKS0 and I.end != R.end, (I.callbacks[:1], R.callbacks[:1])
    w = _cmp('tw_o_thumb.o', 'tw_r_thumb.o', 'w_page', n=200, args='ctx', lib=NA)
    assert w['differ'] == 0 and w['same'] == 200, {k: w[k] for k in ('same', 'differ', 'uninit', 'cut')}
    # the same text, a number in it named on one side only
    assert X.same_item(('stack"ID<&table+8274>"', 'stack"ID3604534"'), ('stack"ID3604534"', 0x7effff00)) and not X.same_item(('stack"ID<&table+8274>"', 'stack"ID3604534"'), ('stack"ID3604535"', 0x7effff00))
    return ['w_after: differ %d behind an event with junk; w_after_eq: uninit %d' % (x['differ'], y['uninit']), 'w_far: the call out of an object with %d MB between code and data ends' % ((far - min(code)) >> 20),
            'callbacks at 0x%x in both files; w_page same %d' % (I.callbacks[0], w['same'])]

@test
def e13_drivers_from_the_code():
    """A class passed by value gets its size from the stack words the code reads; the values of a range test are integers of the
    worlds; a value inside a function is a number (tv.cpp, tw.c)."""
    v = _cmp('tv_o_arm.o', 'tv_o_arm.o', '_Z6v_take3BigP3Ctx', n=200)
    assert v['args'].startswith('v:0x50 ctx') and 'stack words' in v['args'] and v['cut'] == 0 and v['cov']['orig'][0] == v['cov']['orig'][1], (v['args'], v['cut'], v['cov'])
    o = X.api_options(worlds=10); S = X.side(FX + '/tw_o_arm.o', o); ints = S.describe('w_range')['ints']
    assert set(range(192, 213)) <= ints, sorted(ints)
    r = _cmp('tw_o_arm.o', 'tw_o_arm.o', 'w_range', n=300)
    assert r['cov']['orig'][0] == r['cov']['orig'][1] and r['same'] == 300, (r['cov'], r['same'])
    c = emu.Cpu(S.img); N = emulib.Norm(c); a, sz, th = S.img.funcs['w_range']
    assert N.nv(a | th) == 'fn:w_range' and N.nv(a + 8) == a + 8, (N.nv(a | th), N.nv(a + 8))
    return ['v_take: %s' % v['args'], 'w_range: 192..212 among the integers, coverage %d/%d' % tuple(r['cov']['orig']), 'a value inside a function is a number']

@test
def e14_hook_arguments_command_order_width():
    """The report shows the arguments a hook chose; function names may follow the options; lint tells a narrowed argument (tw.c)."""
    from .. import cli, lint
    h = _cmp('tw_o_arm.o', 'tw_r_arm.o', 'w_args', n=40, hook=FX + '/tw_hook.py', lib=dict(nargs=dict(ext_get=1))); f = h['first']
    assert h['differ'] == 40 and f['input'].startswith('hook args=[3, ["7", "@x", "end"]]'), (h['differ'], f and f['input'])
    ap, a = cli.parse_command(['exec', FX + '/tw_o_arm.o', '--rebuilt', FX + '/tw_r_arm.o', 'w_range', 'w_args', '-n', '5'])
    assert a.funcs == ['w_range', 'w_args'] and a.rebuilt.endswith('tw_r_arm.o'), a.funcs
    import io, contextlib
    try:
        with contextlib.redirect_stderr(io.StringIO()): cli.parse_command(['exec', FX + '/tw_o_arm.o', '--no-such-option'])
        raise AssertionError('an unknown option was accepted')
    except SystemExit: pass
    msgs = []
    for o_, r_ in (('tw_o_thumb.o', 'tw_r_thumb.o'), ('tw_o_arm.o', 'tw_r_arm.o')):      # vcvt + vmov against uxtb · a result of the runtime against `and` 255
        rows = {x['name']: x for x in lint.lint_obj(FX + '/' + o_, FX + '/' + r_, ['w_width', 'w_range', 'w_page'], all_funcs=True)}
        d = rows['w_width']['diff'].get('awid')
        assert d and d[0][0][0] == 'use3' and d[0][0][2:] == (0, 'w') and d[1][0][2:] == (0, 'ub') and rows['w_width']['top'] == 'B', (o_, rows['w_width']['diff'])
        assert 'awid' not in rows['w_range']['diff'] and 'awid' not in rows['w_page']['diff']
        same = {x['name']: x for x in lint.lint_obj(FX + '/' + o_, FX + '/' + o_, ['w_width'], all_funcs=True)}
        assert 'awid' not in same['w_width']['diff']
        msgs.append('%s: %s' % (o_, lint._fmt_item('awid', d[0][0]) + ' | ' + lint._fmt_item('awid', d[1][0])))
    return ['hook args shown: %s' % f['input'][:40], 'functions behind --rebuilt accepted'] + msgs

@test
def e15_null_free_heap_stack_arguments_layout():
    """free(NULL) one build makes and the other does not is no difference (and is counted); the heap behind the blocks of a run is not
    what an earlier run left; a fifth argument on the stack is compared; a number that falls on two different texts in two files
    that are not laid out alike is a number (tw.c)."""
    from .. import lint, fcmp
    NA = dict(nargs=dict(ext_get=1, ext_put=1))
    f = _cmp('tw_o_arm.o', 'tw_r_arm.o', 'w_free', lib=NA)
    assert f['differ'] == 0 and f['same'] == f['worlds'] and f['ignored'].get('free(NULL) one side', 0) > 0, ({k: f[k] for k in ('same', 'differ', 'uninit', 'cut')}, f['ignored'])
    assert any(l.strip().startswith('ignored: free(NULL) one side') for l in X.fmt_result(f)), X.fmt_result(f)
    s = _cmp('tw_o_arm.o', 'tw_r_arm.o', 'w_free', lib=NA, strict=True); assert s['differ'] > 0 and not s['ignored'], (s['differ'], s['ignored'])      # --strict compares every call
    m = _cmp('tw_o_arm.o', 'tw_r_arm.o', 'w_free_miss', lib=NA); e = m['first']
    assert m['differ'] > 0 and e['orig'][0].startswith('call free(heap') and not e['rebuilt'][0].startswith('call free('), (m['differ'], e)         # a block that is not freed is one
    # the heap between two runs: a block of 64 bytes, then - after the reset - one of 8: behind it there is nothing of the first
    c = emu.Cpu(emu.Image(FX + '/tw_o_arm.o')); c.reset(0); a = c.malloc(64); c.mem.wr(a + 40, b'\x55' * 8); c.reset(0); b = c.malloc(8)
    assert a == b and c.mem.rd(b + 40, 8) == bytes(8), c.mem.rd(b + 40, 8)
    h1 = _cmp('tw_o_arm.o', 'tw_r_arm.o', 'w_heap', n=120, lib=NA); _cmp('tw_o_arm.o', 'tw_r_arm.o', 'w_free', n=50, lib=NA); h2 = _cmp('tw_o_arm.o', 'tw_r_arm.o', 'w_heap', n=120, lib=NA)
    key = lambda r: (r['same'], r['cut'], r['uninit'], r['cov'], r['status'])
    assert key(h1) == key(h2) and h1['differ'] == 0, (key(h1), key(h2))                              # the same result whatever ran before in this process
    # five(a, b, c, d, e): e is loaded from the stack in front of the first branch
    L = fcmp.load(FX + '/tw_o_arm.o'); T = fcmp.load(FX + '/tw_o_thumb.o')
    assert lint._argwords(L, 'five')[0] == 5 and lint._argwords(T, 'five')[0] == 5, (lint._argwords(L, 'five'), lint._argwords(T, 'five'))
    for o_, r_ in (('tw_o_arm.o', 'tw_r_arm.o'), ('tw_o_thumb.o', 'tw_r_thumb.o')):
        v = _cmp(o_, r_, 'w_five', n=40, lib=NA); e = v['first']
        assert v['differ'] == 40 and e['orig'][0].endswith(', 3, 4)') and e['rebuilt'][0].endswith(', 3, 5)'), (o_, v['differ'], e and (e['orig'][:1], e['rebuilt'][:1]))
    # two texts at one address: a changed constant in files laid out alike - a difference; a coincidence in files laid out otherwise - a number
    p_, q_ = ('"mode a"', 0x9000), ('"mode w"', 0x9000); old = X._LAYOUT[0]
    try:
        X._LAYOUT[0] = None; assert not X.same_item(p_, q_)
        X._LAYOUT[0] = lambda v: True; assert not X.same_item(p_, q_)
        X._LAYOUT[0] = lambda v: False; assert X.same_item(p_, q_) and not X.same_item(p_, ('"mode w"', 0x9004))
    finally: X._LAYOUT[0] = old
    return ['w_free: no difference, ignored %d; --strict differs %d; w_free_miss differs %d' % (f['ignored']['free(NULL) one side'], s['differ'], m['differ']),
            'w_heap: the same result before and after another function', 'w_five: the fifth argument is compared (ARM and Thumb)', 'a number on two texts: by the layout in front of it']

@test
def e16_a_number_inside_one_file_only():
    """A word both builds hold as the same number - 'E', 0, '2', 0 - lies inside the file of the original only (it has a large array):
    the write of an unknown callee through the pointer is left out in both builds or made in both, never in one (ta.c)."""
    NA = dict(nargs=dict(ext_scan=1, ext_put=1)); V = 0x00320045
    O = emu.Cpu(emu.Image(FX + '/ta_o_arm.o')); R = emu.Cpu(emu.Image(FX + '/ta_r_arm.o'))
    assert O.mem.region(V) is not None and R.mem.region(V) is None, 'the fixture no longer has the number in one file only'
    w = _cmp('ta_o_arm.o', 'ta_r_arm.o', 'w_word', lib=NA); p = _cmp('ta_o_arm.o', 'ta_r_arm.o', 'w_ptr', lib=NA)
    for r in (w, p): assert not r['error'] and r['differ'] == 0 and r['uninit'] == 0 and r['same'] == r['worlds'] == 300, {k: r[k] for k in ('error', 'same', 'differ', 'uninit', 'cut')}
    v = _cmp('ta_r_arm.o', 'ta_o_arm.o', 'w_word', lib=NA); assert v['differ'] == 0 and v['same'] == 300, v['differ']            # ... whichever of the two is the larger file
    # the rule itself: a word is an address when it is mapped in this run or lies inside the file of the other build
    R.reset(0); lib = emulib.Lib(R, emulib.Sigs(FX + '/ta_r_arm.o', R.img.hard), dict(seed=0, ret=0, plan={})); a = R.stack.hi - 0x400
    R.mem.w32(a, V); R.mem.w32(a + 4, 0x31); R.mem.w32(a + 8, R.stack.lo + 64)
    assert not lib.address(V) and not lib.pointers(a, 4) and lib.pointers(a + 8, 4) and not lib.pointers(a + 4, 4)
    lib.alien = tuple((lo, lo + sz) for lo, sz, _d, _ro, _n in O.img.segs)
    assert lib.address(V) and lib.pointers(a, 4) and not lib.pointers(a + 4, 4) and not lib.address(0x31)
    import inspect
    src = inspect.getsource(X.Runner); assert 'lib.alien = self.spans[1 - k]' in src and 'self.spans = (spans(O), spans(R))' in src
    # a store through a number of the world that lands inside a large object of each file: between a .o and a linked file the object
    # begins elsewhere, so the place has two names (`&pool+4096` / `&pool+8192`) for one address - paired by the address there, and
    # only there: two files laid out alike keep the names (an index off by the shift of an object would read as the same address)
    ev = lambda place, v, at: dict(status='ok', ev=[('mem', ((place, v, v),), (at,)), ('end', 'ok')])
    a, b = ev('&pool+4096', 7, 0x51000), ev('&pool+8192', 7, 0x51000); old = X._APART[0]
    try:
        X._APART[0] = False; assert X.compare(a, b) == ('differ', 0) and X.compare(a, ev('&pool+4096', 7, 0x52000)) == ('same', None)
        X._APART[0] = True
        assert X.compare(a, b) == ('same', None) and X.compare(a, ev('&pool+8192', 8, 0x51000)) == ('differ', 0)         # the same address, another value
        assert X.compare(a, ev('&pool+8192', 7, 0x52000)) == ('differ', 0)                                                # another address
        assert X.compare(ev('heap1+8', 7, 0x51000), ev('heap2+8', 7, 0x51000)) == ('differ', 0)                           # names of the run are not paired this way
        two = lambda n1, n2: dict(status='ok', ev=[('mem', tuple(sorted(((n1, 1, 1), (n2, 2, 2)), key=lambda t: str(t[0]))), tuple(k for _, k in sorted(((n1, 0x51000), (n2, 0x51004))))), ('end', 'ok')])
        assert X.compare(two('&pool+4096', '&pool+4100'), two('&zone+16', '&zone+20')) == ('same', None)                 # several words: each with the word at its address
        assert X.compare(dict(status='ok', ev=[('mem', (('&g+0', 5, 5),)), ('end', 'ok')]), dict(status='ok', ev=[('mem', (('&h+0', 5, 5),)), ('end', 'ok')])) == ('differ', 0)   # (events without addresses)
    finally: X._APART[0] = old
    c = emu.Cpu(emu.Image(FX + '/ta_o_arm.o')); c.reset(0); lib = emulib.Lib(c, emulib.Sigs(FX + '/ta_o_arm.o', c.img.hard), dict(seed=0, ret=0, plan={}))
    g = c.sym('cell'); lib.mark = len(c.mem.j); c.mem.w32(g, 5); lib.flush()
    assert lib.ev[-1][0] == 'mem' and lib.ev[-1][1] == (('&cell', 5, 5),) and lib.ev[-1][2] == (g,), lib.ev[-1]                # the event carries the address of each item
    assert "_APART[0] = bool(O.img.rel) != bool(R.img.rel)" in inspect.getsource(X.compare_function)
    return ['w_word: 300 worlds the same in both orders (a number inside the larger file only)', 'w_ptr: a real pointer stays in both builds',
            'a store to one address named in two ways: the same between a .o and a linked file, a difference between files laid out alike']

@test
def e18_an_object_against_a_linked_file():
    """What a .o leaves open is settled as the linked file it is compared with has it (ta.c w_weak): a weak reference that file
    resolved is an address, a name without a type that is a function there is a function, an object of another unit is as large
    as there and starts with the values it has there, an object only that file has gets a block when a hook asks for it by name.
    Zero-filled sections are not copied. The two names of a compiler runtime helper are one function (w_conv)."""
    class Peer:                                              # stands for the image of a linked file (emu.Image): what it has under a name
        rel = False; path = 'peer'
        def __init__(self, fn=(), obj=(), data=None): self.fn = set(fn); self.obj = dict(obj); self.data = data or {}; self.segs = [(0x7000, 0x4000, b'', False, 'seg')]
        def knows(self, name): return 'fn' if name in self.fn else ('obj' if name in self.obj else None)
        def find_obj(self, name): return self.obj[name][0] if name in self.obj else None
        def obj_at(self, a): return next(((n, lo, sz) for n, (lo, sz) in self.obj.items() if lo <= a < lo + sz), None)
        def bytes_at(self, a, n): return (self.data.get(a, b'') + bytes(n))[:n]
    NA = dict(nargs=dict(ext_put=1))
    def run(img):
        c = emu.Cpu(img); c.reset(0); lib = emulib.Lib(c, emulib.Sigs(img.path, img.hard, NA), dict(seed=0, ret=0, plan={}), NA)
        assert c.run(c.start('w_weak', [5]), lib, 100000) == 'ok'
        return c, [e[2][0][0] for e in lib.ev if e[0] == 'call' and e[1] == 'ext_put'], c.r[0]
    alone = emu.Image(FX + '/ta_r_arm.o'); c, puts, ret = run(alone)
    assert puts == [2, '&ext_cb'] and 'ext_cb' in alone.extdata and 'opt_fn' not in alone.ext and c.sym('only_there') is None and alone.peer is None, (puts, sorted(alone.ext))
    assert ret == 5 and alone.xsize('ext_cell') == 0x400                                                    # an object of another unit: 1 KB of zeros
    peer = Peer(fn=('opt_fn', 'ext_cb'), obj=dict(only_there=(0x5000, 0x1800), small=(0x9000, 8), ext_cell=(0x8000, 0x900)),
                data={0x8000: struct.pack('<III', 41, 0x7abc, 9)})                                          # ext_cell there: 41, an address of that file, 9
    with_ = emu.Image(FX + '/ta_r_arm.o', peer=peer); c, puts, ret = run(with_)
    assert puts == [1, 'fn:ext_cb'] and 'ext_cb' in with_.ext and 'opt_fn' in with_.ext and 'ext_cb' not in with_.extdata, (puts, sorted(with_.ext))
    x = c.sym('ext_cell'); assert ret == 46 and with_.xsize('ext_cell') == 0xc00 and c.mem.rd(x, 12) == struct.pack('<III', 41, 0, 9), (ret, with_.xsize('ext_cell'), c.mem.rd(x, 12))   # as large as there, its values there - an address of that file is none here
    N = emulib.Norm(c); assert N.nv(x + 0x800) == '&ext_cell+2048' and emulib.Lib(c, emulib.Sigs(with_.path, False), dict(seed=0, ret=0, plan={})).place(x + 0x800) == ('obj', 'ext_cell', 0x800)
    a = c.sym('only_there'); b = c.sym('small')
    assert a is not None and c.sym('only_there') == a and b == a + 0x1800 and c.sym('not_anywhere') is None and c.mem.region(a) is not None and c.mem.rd(a, 8) == bytes(8), (a, b)
    c.mem.w32(a, 77); c.reset(0); assert c.mem.r32(a) == 0                                                  # what a hook plants there is undone with the world
    assert emu.Image(FX + '/ta_r_arm.o', peer=emu.Image(FX + '/ta_o_arm.o')).peer is None                    # two objects: each read by itself
    assert emu.is_rel(FX + '/ta_r_arm.o') and not emu.is_rel(FX + '/cx_o.elf') and not emu.is_rel(FX + '/no_such_file')
    X._SIDES.clear()                                                                                         # (the few files kept from earlier comparisons: the next lines look at which are kept)
    O, R = X.sides(FX + '/cx_o.elf', FX + '/cx_o_arm.o', X.api_options()); assert R.img.peer is O.img and O.img.peer is None
    R2, O2 = X.sides(FX + '/cx_o_arm.o', FX + '/cx_o.elf', X.api_options()); assert R2 is R and O2 is O                 # ... whichever of the two is the object
    A, B = X.sides(FX + '/ta_o_arm.o', FX + '/ta_r_arm.o', X.api_options()); assert A.img.peer is None and B.img.peer is None
    # zero-filled sections: a size, not bytes (tw.c has 17 MB of them; the linked loader keeps the tail of a segment the same way)
    big = emu.Image(FX + '/tw_o_arm.o'); assert sum(sz for a_, sz, d, ro, nm in big.segs) > (17 << 20) and sum(len(d) for a_, sz, d, ro, nm in big.segs) < (1 << 20)
    far = _cmp('tw_o_arm.o', 'tw_r_arm.o', 'w_far', n=60, lib=dict(nargs=dict(ext_get=1))); assert far['differ'] == 0 and far['same'] == 60, far['differ']
    # the two names of a runtime helper
    for alias, name in (('__fixunsdfdi', '__aeabi_d2ulz'), ('__floatundidf', '__aeabi_ul2d'), ('__fixsfdi', '__aeabi_f2lz'), ('__fixunssfdi', '__aeabi_f2ulz'), ('__floatdisf', '__aeabi_l2f'),
                        ('__floatundisf', '__aeabi_ul2f'), ('__fixdfdi', '__aeabi_d2lz'), ('__floatdidf', '__aeabi_l2d')):
        assert emulib.canon(alias) == name and name in emulib.MODELS, alias
    w = _cmp('ta_o_arm.o', 'ta_r_arm.o', 'w_conv', n=80); assert w['differ'] == 0 and w['same'] == 80 and w['cov']['orig'][0] == w['cov']['orig'][1], (w['differ'], w['cov'])
    c = emu.Cpu(emu.Image(FX + '/ta_o_arm.o')); c.reset(0); lib = emulib.Lib(c, emulib.Sigs(FX + '/ta_o_arm.o', False, NA), dict(seed=0, ret=0, plan={}), NA)
    lo, hi = struct.unpack('<II', struct.pack('<d', 4294967301.5))
    assert c.run(c.start('w_conv', [lo, hi]), lib, 100000) == 'ok' and struct.unpack('<d', struct.pack('<II', c.r[0], c.r[1]))[0] == 4294967302.0     # (2^32 + 5) + 1: computed, not drawn
    assert [e[2][0][0] for e in lib.ev if e[0] == 'call' and e[1] == 'ext_put'] == [1] and not any(e[0] == 'call' and 'aeabi' in e[1] for e in lib.ev)
    return ['w_weak alone: 2, &ext_cb, ext_cell 0 - with the linked file as peer: 1, fn:ext_cb, ext_cell as large as there with its values; an object only the peer has gets a block',
            'zero-filled sections stay a size (%d MB of address space, %d KB of bytes)' % (sum(sz for a_, sz, d, ro, nm in big.segs) >> 20, sum(len(d) for a_, sz, d, ro, nm in big.segs) >> 10),
            '__fixunsdfdi = __aeabi_d2ulz, __floatundidf = __aeabi_ul2d ...: one model under either name']

@test
def e17_hooks_and_registered_drivers():
    """--hook is laid over the functions it is for (NAME=FILE, the HOOK_FOR of the file, the functions named) and every other function
    keeps the driver registered in the configuration; a run on files uses the drivers of the unit whose original the first file
    is (or --target), --no-registered runs without them, and the result says which it was."""
    import tempfile, shutil
    d = tempfile.mkdtemp(prefix='recoder_hook_')
    try:
        mine = d + '/mine.py'; named = d + '/named.py'; bad = d + '/bad.py'
        open(mine, 'w').write('def observe(E, world): return ["mine"]\n')
        open(named, 'w').write('# a hook that says which functions it is for\nHOOK_FOR = ["s_fol*", "d_const"]\ndef observe(E, world): return ["named"]\n')
        open(bad, 'w').write('HOOK_FOR = names()\n')
        assert X.hook_specs(None) == [] and X.hook_specs(mine) == [(None, mine)] and X.hook_specs(['a,b*=' + mine, named]) == [(['a', 'b*'], mine), (None, named)]
        eq = d + '/odd=name.py'; shutil.copyfile(mine, eq); assert X.hook_specs([eq]) == [(None, eq)]                    # a file as it stands is a file
        assert X.hook_funcs(named) == ['s_fol*', 'd_const'] and X.hook_funcs(mine) is None and X.hook_funcs(bad) is None and X.hook_funcs(d + '/none.py') is None
        other = d + '/other.py'; open(other, 'w').write('FUNCS = ["ON", "OFF"]      # a list of its own under another name is no statement about functions\ndef observe(E, world): return []\n'); assert X.hook_funcs(other) is None
        assert X.hook_rules([(None, named)], [], False) == [(['s_fol*', 'd_const'], named)]                              # the file says so itself
        assert X.hook_rules([(None, mine)], ['f'], False) == [(['*'], mine)] and X.hook_rules([(None, mine)], [], True) == [(['*'], mine)]
        assert X.hook_rules([(['g'], mine)], [], False) == [(['g'], mine)]
        for hooks, why in (([(None, mine)], 'which functions is it for'), ([(['f'], d + '/none.py')], 'no such file')):
            try: X.hook_rules(hooks, [], False); raise AssertionError('accepted: %r' % (hooks,))
            except SystemExit as e: assert why in str(e), str(e)
        try: X.hook_specs(['=' + mine]); raise AssertionError('accepted')
        except SystemExit: pass
        # per function: registered entries by unit and name, then the hook of the command line where its rules say so
        reg = d + '/reg.py'; shutil.copyfile(mine, reg)
        o = dict(X.DEFAULTS, lib={}, protos=[], base=None, cli={}, funcs=[dict(target=['unit*'], match=['s_sum'], hook=reg, steps=777), dict(target=['other'], match=['s_text'], hook=reg)])
        drv = lambda o_, t, f: X.func_options(o_, t, f)['driver']
        assert drv(o, 'unit1', 's_sum') == dict(entries=1, hook=reg, hook_from='registered', replaced=None) and X.func_options(o, 'unit1', 's_sum')['steps'] == 777
        assert drv(o, 'unit1', 's_text') == dict(entries=0, hook=None, hook_from=None, replaced=None) and drv(o, None, 's_sum')['entries'] == 0     # no unit: the entries of a unit are not used
        h = dict(o, hook_rules=[(['s_text'], mine)], cli=dict(hook=mine))
        assert drv(h, 'unit1', 's_sum') == dict(entries=1, hook=reg, hook_from='registered', replaced=None)                 # the hook is for s_text: s_sum keeps its own
        assert drv(h, 'unit1', 's_text') == dict(entries=0, hook=mine, hook_from='command line', replaced=None)
        h = dict(o, hook_rules=[(['*'], mine)]); x = X.func_options(h, 'unit1', 's_sum')
        assert x['driver'] == dict(entries=1, hook=mine, hook_from='command line', replaced=reg) and x['steps'] == 777      # laid over: the other settings of the entry stay
        assert drv(dict(o, cli=dict(hook=mine)), 'unit1', 's_sum')['hook'] == mine                                          # (options made without the command: the hook of that function)
        # the command on two files: no unit is known for them; hooks by name / by HOOK_FOR / for the functions named; a hook for nothing is an error
        from .. import cli, report, config
        def run(*args):
            a = cli.parse_command(['exec', FX + '/beh_o_arm.o', '--rebuilt', FX + '/beh_r_arm.o'] + list(args) + ['-n', '20', '--time', '0', '-j', '1'])[1]
            with report.capture() as buf: r = cli.p_exec(a)
            return r, buf.getvalue(), {f['name']: f['driver'] for f in r['funcs']}
        r, txt, by = run('s_sum', 's_text', 's_follow', '--hook', 's_text=' + mine, '--hook', named)
        assert by['s_sum']['hook'] is None and by['s_text'] == dict(entries=0, hook=mine, hook_from='command line', replaced=None) and by['s_follow']['hook'] == named, by
        assert [(os.path.basename(h_['file']), h_['funcs']) for h_ in r['drivers']['hooks']] == [('mine.py', ['s_text']), ('named.py', ['s_follow'])], r['drivers']
        assert 'drivers: --hook mine.py for 1 function(s): s_text' in txt and 'the other 2 keep their' in txt and r['drivers']['by'] is None, txt[:400]
        r, txt, by = run('s_sum', 's_text', '--hook', mine); assert by['s_sum']['hook'] == by['s_text']['hook'] == mine and r['drivers']['hooks'][0]['funcs'] == ['s_sum', 's_text'], by
        try: run('s_sum', '--hook', 'nosuch*=' + mine); raise AssertionError('a hook for no function was accepted')
        except SystemExit as e: assert 'none of the functions of this run is one of nosuch*' in str(e), str(e)
        cfg = config.get(required=False)
        if cfg is not None and (cfg.raw.get('exec') or {}).get('func'):                              # a configuration with registered drivers: the run says that they are not in use here
            assert 'is not the original of a build unit of the configuration' in txt and 'NOT used' in txt and '--target NAME' in txt, txt[:300]
            try: run('s_sum', '--target', 'no_such_unit_'); raise AssertionError('accepted')
            except SystemExit as e: assert 'no such build unit' in str(e), str(e)
        # the unit of an original: the same file, a copy with the same bytes, nothing for another file
        class St: EB = d; BYNAME = {'u1': dict(prod=[['one.elf', 'x']]), 'u2': dict(prod=[['a.elf', 'x'], ['two.elf', 'y']])}
        for n, data in (('one.elf', b'\x7fELF one'), ('a.elf', b'\x7fELF a'), ('two.elf', b'\x7fELF two'), ('copy.bin', b'\x7fELF two'), ('else.bin', b'\x7fELF 2wo')): open(d + '/' + n, 'wb').write(data)
        assert X.unit_of(St, d + '/one.elf') == 'u1' and X.unit_of(St, d + '/two.elf') == 'u2' and X.unit_of(St, d + '/copy.bin') == 'u2' and X.unit_of(St, d + '/else.bin') is None and X.unit_of(St, d + '/gone') is None
        # what is said before the run
        jobs = [(None, None, 's_sum', 's_sum', dict(driver=dict(entries=1, hook=reg, hook_from='registered', replaced=None))), (None, None, 's_text', 's_text', dict(driver=dict(entries=0, hook=mine, hook_from='command line', replaced=None)))]
        t = lambda how, noreg=False, **kw: X.drivers(dict(registered=2, hook_rules=kw.get('rules', ())), jobs, 'u1' if how else None, how, noreg, 'one.elf')
        assert t('original')['text'][0].startswith('drivers: one.elf is the original of the build unit u1 - its registered drivers ([[exec.func]]) are used, for 1 of 2 function(s)')
        assert 'NOT used' in t(None)['text'][0] and t('--target')['text'][0].startswith('drivers: --target u1') and t('unit')['text'][0] == 'drivers: registered ([[exec.func]]) for u1 - used for 1 of 2 function(s)'
        assert t('unit', True)['text'][0] == 'drivers: --no-registered - the 2 [[exec.func]] entries of the configuration are not used'
        x = t('unit', rules=[(['s_text'], mine)]); assert x['hooks'] == [dict(file=mine, names=['s_text'], funcs=['s_text'], replaced=[])] and x['used'] == 1 and x['functions'] == 2, x['hooks']
        assert X.drivers(dict(registered=0), jobs, None, None, False, 'one.elf')['text'] == []      # nothing registered, no hook: nothing to say
        ps = cli.build_parser(); a = ps.parse_args(['exec', 'x', '--hook', 'a=b', '--hook', 'c', '--no-registered', '--target', 'u'])
        assert a.hook == ['a=b', 'c'] and a.no_registered and a.unit == 'u' and a.target == 'x'
        from .. import contracts
        for k in ('drivers{', 'driver{entries, hook, hook_from'): assert k in contracts.CONTRACTS['exec'][2], k
    finally: shutil.rmtree(d, ignore_errors=True)
    return ['NAME=FILE · HOOK_FOR of the file · the functions named: every other function keeps its driver', 'a hook for no function of the run is an error',
            'the unit of an original by file or content; --target; --no-registered; the drivers line']

def _ts(fn, arch='arm', n=120, **kw):
    kw.setdefault('lib', dict(nargs=dict(ext_put=1)))
    return _cmp('ts_o_%s.o' % arch, 'ts_r_%s.o' % arch, fn, n=n, **kw)

@test
def e19_open_mode_without_o_creat():
    """The third argument word of open() - the fourth of openat() - is read by the callee only when the flags make a file (O_CREAT, the
    bit of O_TMPFILE): without them the word is what the build left in the register and is not compared, counted as ignored;
    --strict compares it. With them, and for the flags themselves, a changed value is a difference (ts.c)."""
    sg = emulib.Sigs(FX + '/ts_o_arm.o', False)
    assert sg.of('open').n == 3 and sg.of(emulib.canon('open64')).n == 3 and sg.of(emulib.canon('__openat64')).n == 4 and emulib.canon('__open_2') == 'open', (sg.of('open'), sg.of('openat'))
    assert emulib.open_needs_mode(0x42) and emulib.open_needs_mode(0x404002) and not emulib.open_needs_mode(0x101002) and not emulib.open_needs_mode(0x4000)      # (O_DIRECTORY alone is no O_TMPFILE)
    msgs = []
    for arch in ('arm', 'thumb'):
        for fn in ('o_plain', 'o_at'):
            r = _ts(fn, arch)
            assert not r['error'] and r['differ'] == 0 and r['uninit'] == 0 and r['arity'] == 0 and r['same'] == r['worlds'] == 120, (arch, fn, {k: r[k] for k in ('error', 'same', 'differ', 'uninit', 'cut', 'arity')})
            assert r['ignored'].get(X.OPEN_MODE, 0) > 0 and list(r['ignored']) == [X.OPEN_MODE], r['ignored']
            t = X.fmt_result(r); assert any(l.strip().startswith('ignored: %s \u00d7' % X.OPEN_MODE) and '--strict compares it' in l for l in t), t
            s = _ts(fn, arch, strict=True); e = s['first']
            assert s['differ'] > 0 and not s['ignored'] and e['orig'][0].startswith('call open') and e['orig'][0] != e['rebuilt'][0], (arch, fn, s['differ'], s['ignored'], e)
        for fn, a, b in (('o_creat', 'call open(', ', 66, 420)'), ('o_tmp', 'call open(', ', 0x404002, 420)'), ('o_flags', 'call open(', ', 2, -)'), ('o_at_creat', 'call openat(', ', 65, 420)')):
            r = _ts(fn, arch); e = r['first']
            assert r['differ'] == 120 and not r['ignored'] and e['orig'][0].startswith(a) and e['orig'][0].endswith(b) and e['rebuilt'][0] != e['orig'][0], (arch, fn, r['differ'], r['ignored'], e and (e['orig'][:1], e['rebuilt'][:1]))
        msgs.append('%s: open / openat without O_CREAT: the mode word is ignored (counted), --strict differs; O_CREAT / O_TMPFILE mode and the flags differ' % arch)
    # free(NULL) and the mode word in one result: each label with its count, each with its explanation
    l = X.fmt_result(dict(name='f', func='f', rebuilt='f', worlds=2, same=2, differ=0, uninit=0, cut=0, arity=0, cov=dict(orig=[1, 1], rebuilt=[1, 1]), examples=[], ignored={X.OPEN_MODE: 3, 'free(NULL) one side': 2}))[1]
    assert l.strip().startswith('ignored: free(NULL) one side \u00d72, %s \u00d73   (a call that does nothing' % X.OPEN_MODE) and 'the mode word of an open()' in l, l
    return msgs

@test
def e20_both_builds_stop():
    """Worlds in which the original and the rebuild both stop early are counted apart (both_stopped), with whether the two stops are
    alike. A fault that ends both runs inside the same call - a library function that writes memory, a call through a pointer -
    makes that call the last event of both: other arguments are a difference. A function that only reads (strlen) and a fault in
    the code of the function itself are compared by the kind of stop only: never a difference (ts.c)."""
    msgs = []
    for arch in ('arm', 'thumb'):
        c = _ts('p_copy', arch); e = c['first']
        assert c['differ'] == 120 and c['cut'] == 0 and e['orig'][:2] == ['call memcpy(%s, 0, 8)' % e['orig'][0].split('(')[1].split(',')[0], 'end fault'] and e['rebuilt'][0].endswith(', 16, 8)') and e['before'][-1].startswith('call ext_put('), (arch, c['differ'], e)
        s = _ts('p_copy_same', arch); bs = s['both_stopped']
        assert s['differ'] == 0 and s['cut'] == 120 and bs['worlds'] == 120 and bs['same'] == 120 and bs['other'] == 0 and not bs['examples'], (arch, {k: s[k] for k in ('same', 'differ', 'cut')}, bs)
        t = X.fmt_result(s); assert any(l.strip().startswith('both stopped: in 120 of the 120 cut world(s)') and '120 with the same kind of stop' in l and 'with another' not in l for l in t), t
        p = _ts('p_len', arch); bs = p['both_stopped']; q = bs['examples'][0]
        assert p['differ'] == 0 and p['cut'] == 120 and bs['worlds'] == 120 and bs['other'] == 120 and bs['same'] == 0 and len(bs['examples']) == 1, (arch, {k: p[k] for k in ('same', 'differ', 'cut')}, bs)
        assert q['n'] == 120 and 'in the call of strlen - call strlen(' in q['original'] and q['original'] != q['rebuilt'] and q['events'] == [2, 2], q
        t = X.fmt_result(p); assert any('0 with the same kind of stop, 120 with another' in l for l in t) and any(l.strip().startswith('another stop x120, first in world 0') for l in t), t
        j = _ts('p_jump', arch); e = j['first']
        assert j['differ'] == 120 and e['orig'][0].startswith('call indirect(') and e['orig'][1] == 'end fault' and e['rebuilt'][0] != e['orig'][0], (arch, j['differ'], e)
        o = _ts('p_own', arch); bs = o['both_stopped']
        assert o['differ'] == 0 and o['cut'] == 120 and bs['worlds'] == 120 and bs['same'] == 120, (arch, {k: o[k] for k in ('same', 'differ', 'cut')}, bs)
        n = _ts('p_one', arch); bs = n['both_stopped']                       # one build stops inside the call, the other goes on: cut as before, nothing is added
        assert n['differ'] == 0 and n['cut'] == 120 and bs['worlds'] == 0, (arch, {k: n[k] for k in ('same', 'differ', 'cut')}, bs)
        x = _ts('p_copy', arch, strict=True); assert x['differ'] == 120 and x['first']['orig'][0].startswith('call memcpy('), (arch, x['differ'], x['first'])      # --strict has the call as an event already: once
        assert sum(1 for l in x['first']['orig'] if l.startswith('call memcpy(')) == 1, x['first']['orig']
        msgs.append('%s: p_copy / p_jump differ (the call both runs stopped in), p_copy_same / p_own both stopped alike, p_len both stopped with another strlen argument (no difference), p_one cut' % arch)
    # the rules by themselves
    call = lambda name, *items: ('call', name, tuple((v, v) for v in items), False, ())
    run = lambda st, sc, ev=(): dict(status=st, ev=list(ev) + [('end', st.split(':')[0])], stopcall=sc, at=dict(func='f', off=4, incall=sc and sc[1][1], last=None, loop=None))
    a, b = run('fault: address 0x10', ('mem', call('memcpy', 0, 16, 8))), run('fault: address 0x20', ('mem', call('memcpy', 0, 32, 8)))
    assert X.sync_stops(a, b) and a['ev'][-2] == call('memcpy', 0, 16, 8) and X.compare(a, b) == ('differ', 0) and not X.sync_stops(a, b) and len(a['ev']) == 2
    a, b = run('fault: address 0x10', ('mem', call('memcpy', 0, 16, 8))), run('fault: address 0x10', ('mem', call('memcpy', 0, 16, 8)))
    assert X.sync_stops(a, b) and X.compare(a, b) == ('cut', None) and X.same_stop(a, b)
    a, b = run('fault: string at 0x10', ('pure', call('strlen', 16))), run('fault: string at 0x20', ('pure', call('strlen', 32)))
    assert not X.sync_stops(a, b) and X.compare(a, b) == ('cut', None) and not X.same_stop(a, b) and X.stop_sig(a) == X.stop_sig(b)       # a function that only reads: reported, no difference
    a, b = run('fault: address 0x10', ('mem', call('memcpy', 0, 16, 8))), run('fault: address 0x10', ('mem', call('memmove', 0, 16, 8)))
    assert not X.sync_stops(a, b) and not X.same_stop(a, b)                                                                              # another callee: not compared as a call
    a, b = run('fault: address 0x10', ('mem', call('memcpy', 0, 16, 8))), run('steps', None)
    assert not X.sync_stops(a, b) and X.compare(a, b)[0] == 'cut' and not X.same_stop(a, b)                                           # a fault against the step limit: cut
    a, b = run('fault: address 0x10', None), run('fault: address 0x7f000010', None)
    assert X.same_stop(a, b) and X.stop_sig(run('unhandled: error at f+0x6f50', None)) == X.stop_sig(run('unhandled: error at f+0x6f3c', None))
    from .. import contracts
    assert 'both_stopped{' in contracts.CONTRACTS['exec'][2]
    return msgs + ['sync_stops / same_stop / stop_sig: the same call that writes - compared; a call that only reads, another callee, another kind of stop - cut']

@test
def e21_argument_words_of_system_call_wrappers():
    """ioctl / fcntl / mq_send / creat hand their words to the kernel: the code of a C library linked into the original reads none of
    them (the count taken from that code was 1 for ioctl - the request was never compared). Their words come from a table: the
    request of ioctl is an argument in every call, the third word may be a left-over (`ioctl(fd, TIOCEXCL)`) and is compared like a
    word of a call whose argument count is not known (`arity`); `[exec] nargs` makes it an argument (ts.c)."""
    sg = emulib.Sigs(FX + '/ts_o_arm.o', False); io = sg.of('ioctl'); fc = sg.of('fcntl')
    assert (io.n, io.soft, io.src) == (3, 2, 'table') and (fc.n, fc.soft) == (3, 2) and sg.of('mq_send').n == 4 and sg.of('mq_receive').n == 4 and sg.of('creat').n == 2 and sg.of('mq_send').soft is None, (io, fc)
    assert emulib.Sigs(FX + '/ts_o_arm.o', False, dict(nargs=dict(ioctl=3))).of('ioctl').soft is None
    msgs = []
    for arch in ('arm', 'thumb'):
        r = _ts('i_req', arch, lib={}); e = r['first']
        assert r['differ'] == 120 and ', 21505, ' in e['orig'][0] and ', 21506, ' in e['rebuilt'][0] and e['orig'][0].startswith('call ioctl(') and e['orig'][0].endswith('[words after the first 2 may be left-overs]'), (arch, r['differ'], e)
        l = _ts('i_left', arch, lib={})
        assert l['differ'] == 0 and l['arity'] > 0 and l['arity'] + l['same'] == 120 and l['open_calls'] == {'ioctl': l['arity']}, (arch, {k: l[k] for k in ('same', 'differ', 'uninit', 'cut', 'arity')}, l['open_calls'])
        assert any('argument count not known for: ioctl' in x for x in X.fmt_result(l)), X.fmt_result(l)
        n = _ts('i_left', arch, lib=dict(nargs=dict(ioctl=3))); assert n['differ'] > 0 and n['arity'] == 0, (arch, n['differ'], n['arity'])      # nargs: every word an argument
        s = _ts('i_left', arch, lib={}, strict=True); assert s['differ'] > 0 and s['arity'] == 0, (arch, s['differ'], s['arity'])                 # --strict compares it
        q = _ts('q_prio', arch, lib={}); e = q['first']
        assert q['differ'] == 120 and e['orig'][0].endswith(', 8, 1)') and e['rebuilt'][0].endswith(', 8, 2)'), (arch, q['differ'], e)
        msgs.append('%s: ioctl request differs; a left-over third word is arity (%d), a difference with nargs / --strict; mq_send priority differs' % (arch, l['arity']))
    call = lambda name, items, open_=False: ('call', name, tuple((v, v) for v in items), open_, ())
    assert X.ev_cmp(call('ioctl', [3, 0x5401, 7], 2), call('ioctl', [3, 0x5401, 8], 2)) == 'arity' and X.ev_cmp(call('ioctl', [3, 0x5401, 7], 2), call('ioctl', [3, 0x5402, 7], 2)) == 'diff'
    assert X.ev_cmp(call('ioctl', [3, 0x5401, 7], 2), call('ioctl', [3, 0x5401, 7], 2)) is None and X.ev_cmp(call('f', [3, 5], True), call('f', [3, 6], True)) == 'arity' and X.ev_cmp(call('f', [3, 5]), call('f', [3, 6])) == 'diff'
    return msgs

@test
def e22_a_callee_that_returns_bool():
    """bo.cpp: the original tests the whole word a callee returned (`cmp r0, #0`), the restoration its low byte (`tst r0, #255`).
    With the callee declared to return bool (bo.h, read by emulib.bool_results) it gets 0 or 1 in every world and the two are
    the same program; without the declaration - or with bool_returns off - a world that answers with 256 tells them apart, and
    for a callee that returns int the difference is one. A range given in the configuration (values) goes before the declaration."""
    fn = '_Z4gatei'; cmpf = lambda f, **kw: X.compare_function(FX + '/bo_o_arm.o', FX + '/bo_r_arm.o', f, f, X.api_options(worlds=300, time=0, **kw))
    a = cmpf(fn); assert not a['error'] and a['differ'] >= 1 and not a.get('bool_calls'), {k: a[k] for k in ('error', 'same', 'differ')}
    b = cmpf(fn, bool_sources=[FX + '/bo.h']); assert not b['error'] and b['differ'] == 0 and b['same'] == 300 and b['bool_calls'] == ['_Z5readyi'], {k: b.get(k) for k in ('error', 'same', 'differ', 'bool_calls')}
    assert any('bool results: _Z5readyi answered with 0 / 1 only' in l for l in X.fmt_result(b, v=True)) and not any('bool results' in l for l in X.fmt_result(b))
    c = cmpf(fn, bool_sources=[FX + '/bo.h'], lib=dict(bool_returns=False)); assert c['differ'] >= 1 and not c.get('bool_calls'), c['differ']
    d = cmpf('_Z10gate_leveli', bool_sources=[FX + '/bo.h']); assert d['differ'] >= 1 and not d.get('bool_calls'), d['differ']                # `int level(int)`: any value, and the builds do differ
    e = cmpf(fn, bool_sources=[FX + '/bo.h'], lib=dict(values={'_Z5readyi': [0, 256]})); assert e['differ'] >= 1 and not e.get('bool_calls'), e['differ']
    bl = emulib.bool_results(open(FX + '/bo.h').read()); assert bl == {'ready': {True}, 'level': {False}, 'note': {False}}, bl
    return ['gate: %d world(s) differ without the declaration, 0 with `bool ready(int)` (0 / 1 only), %d with bool_returns off; gate_level (int): %d' % (a['differ'], c['differ'], d['differ'])]

@test
def e23_coverage_and_the_instructions_an_edit_changes():
    """The exec line of `apply-patch --exec` / `variants --exec`: per function the instructions the worlds ran of all (original and
    rebuild), and whether the instructions the edit changes were among them - read from the two builds (fcmp.changed_in) and the
    ranges of the rebuild no world reached (`unreached` of the result)."""
    from .. import fcmp, cli, core, variants as V
    x = _cmp('beh_o_arm.o', 'beh_r_arm.o', 'd_parse'); u = x['unreached']
    assert set(u) == {'orig', 'rebuilt'} and all(lo <= hi for k in u for lo, hi in u[k]) and x['cov']['rebuilt'][0] + sum((hi - lo) // 4 + 1 for lo, hi in u['rebuilt']) == x['cov']['rebuilt'][1], (x['cov'], u)
    c = fcmp.changed_in(FX + '/beh_o_arm.o', FX + '/beh_r_arm.o', 'd_parse'); s = fcmp.changed_in(FX + '/beh_o_arm.o', FX + '/beh_o_arm.o', 'd_parse')
    assert c['changed'] and all(0 <= o < c['size'][1] for o in c['changed']) and s == dict(changed=[], gone=[], size=[c['size'][0]] * 2) and fcmp.changed_in(FX + '/beh_o_arm.o', FX + '/beh_r_arm.o', 'nosuch') is None, (c, s)
    row = lambda **kw: dict(dict(name='d_parse', sym='d_parse', verdict='no difference', worlds=300, same=300, differ=0, cut=0, weak=False, cov=x['cov'], unreached=u['rebuilt']), **kw)
    r = cli._edit_cover(FX + '/beh_o_arm.o', FX + '/beh_r_arm.o', [row()])[0]; e = r['edit']
    assert 'unreached' not in r and e['changed'] == len(c['changed']) and e['reached'] + len(e['missed']) == e['changed'] and e['size'] == c['size'], e
    miss = cli._edit_cover(FX + '/beh_o_arm.o', FX + '/beh_r_arm.o', [row(unreached=[[0, c['size'][1]]])])[0]['edit']        # no world reached any of it
    assert miss['reached'] == 0 and miss['missed'][0] == '+0x%x' % c['changed'][0]
    same = cli._edit_cover(FX + '/beh_o_arm.o', FX + '/beh_o_arm.o', [row()])[0]['edit']; assert same['changed'] == 0 and same['gone'] == 0
    assert cli._edit_cover(None, FX + '/beh_r_arm.o', [row()])[0]['edit'] is None and cli._edit_cover(FX + '/beh_o_arm.o', FX + '/beh_r_arm.o', [row(sym='nosuch')])[0]['edit'] is None
    pc = lambda v: '%d/%d (%d%%)' % (v[0], v[1], 100 * v[0] // v[1]); head = 'coverage (instructions run / all): d_parse original %s rebuilt %s' % (pc(x['cov']['orig']), pc(x['cov']['rebuilt']))
    assert V.exec_cover([dict(row(), edit=same)]) == head + ', the edit changes no instruction of it' and V.exec_cover([dict(row(), edit=miss)]).startswith(head + ', the edit changes %d instruction(s): 0 reached - THE EDIT WAS NOT RUN' % miss['changed'])
    assert V.exec_cover([dict(row(), edit=dict(changed=3, reached=2, missed=['+0x1c'], gone=0, size=[8, 8]))]) == head + ', the edit changes 3 instruction(s): 2 reached (not reached: +0x1c)' and V.exec_cover([dict(name='f', verdict='not run')]) == ''
    line = V._fmt_exec(dict(funcs=[dict(row(), edit=miss, weak=True)])); assert line.startswith('exec: no difference in 1 function(s), 300 worlds; coverage (instructions run / all): d_parse original') and line.endswith('[weak coverage: d_parse]'), line
    # the runs of `apply-patch --exec` and `variants --exec`: the run on a linked file keeps the ranges no world reached, and each function is
    # handed to _edit_cover with the linked file of the current sources and that of the edit (the emulator stubbed with the result above)
    keep = (X.main, core.orig, cli.resolve); ran = []
    try:
        def fake(a, out=print): ran.append(a.rebuilt); return dict(funcs=[dict(name='d_parse', func='d_parse', same=300, differ=0, worlds=300, cov=x['cov'], unreached=dict(orig=list(u['orig']), rebuilt=list(u['rebuilt'])))], differ=0, not_compared=0, not_run=0)
        X.main = fake; core.orig = lambda t: FX + '/beh_o_arm.o'; cli.resolve = lambda t, f: f
        xl = cli._exec_linked('t', FX + '/beh_r_arm.o', ['d_parse'])
        assert xl['error'] is None and xl['funcs'][0]['unreached'] == u['rebuilt'] and xl['funcs'][0]['cov'] == x['cov'] and ran == [FX + '/beh_r_arm.o'], (xl, ran)
        EXr = cli._edit_exec('t', {}, {}, 'd_parse', dict(kept=FX + '/beh_o_arm.o'), dict(kept=FX + '/beh_r_arm.o')); f = EXr['edit']['funcs'][0]
        assert EXr['error'] is None and f['edit'] == e and 'unreached' not in f, EXr
        res = dict(linked={'(base)': FX + '/beh_o_arm.o', 'v1': FX + '/beh_r_arm.o', 'v0': FX + '/beh_o_arm.o'}, watched=['d_parse'], base={}, variants=[dict(name='v1'), dict(name='v0'), dict(name='not linked')])
        cli._variants_exec('t', res); ev = [r.get('exec') for r in res['variants']]
        assert ev[0]['funcs'][0]['edit'] == e and ev[1]['funcs'][0]['edit']['changed'] == 0 and ev[2] is None and 'unreached' not in res['base']['exec']['funcs'][0] and 'unreached' not in ev[0]['funcs'][0], ev
    finally: X.main, core.orig, cli.resolve = keep
    g = fcmp.changed_in(FX + '/beh_o_arm.o', FX + '/beh_r_arm.o', 's_follow'); assert g['changed'] and g['gone'] and g['size'][0] > g['size'][1], g      # (instructions taken away: the place is told)
    return ['d_parse: %d instruction(s) changed between the two builds, %d reached' % (e['changed'], e['reached'])]

def run(verbose=False, out=print):
    if not emu.HAVE:
        out('       -- exec tests skipped: the Python packages capstone and pyelftools are not installed (pip install "recoder[exec]")'); return 0, 0
    ok = bad = 0
    for t in TESTS:
        try: msgs = t() or []
        except AssertionError as e:
            bad += 1; out('         ! %s: %s' % (t.__name__, str(e)[:900])); continue
        except Exception as e:
            bad += 1; out('         ! %s: exception %r' % (t.__name__, e)); continue
        ok += 1
        if verbose:
            for m in msgs: out('         · %s: %s' % (t.__name__, m))
    return ok, bad
