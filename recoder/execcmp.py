"""`recoder exec` - run a function of the original and the same function of the rebuild in the same worlds and compare what a caller
could observe (the emulator: emu.py; the calls that leave the function: emulib.py).

A world is everything the function can read that is not its own code: its arguments, the globals it refers to, what every call out
returns and writes. Both builds get the same world (addresses differ, so values are planted by symbol name and compared normalised).
Observed: the calls out in order with their arguments (strings and formatted text by content), text written to streams, the memory
outside the stack that changed between two calls, the returned value. Worlds are drawn at random and then bred: a world that reaches
code no world reached before is kept and varied (arguments, the value a call returns, what it writes back, the seed of the globals);
strings a comparison saw become argument words.

Verdict per world:
  same     the same observations
  differ   a difference that is there with either junk pattern: behaviour of the two builds differs in this world
  uninit   one build shows a value nothing wrote, or the difference vanishes or moves with the junk pattern (the function reads a
           register / stack slot / heap block nothing wrote: undefined in the source), or both builds show bytes that are neither a
           named object nor text (a world value used as an index beyond a table). No difference of the rebuild
  cut      a run stopped early (step limit, fault, an instruction that is not modelled) and the observations agree up to there
  arity    the only difference is in the second or a later argument register of a call whose argument count is not known - a left-over
           of an earlier computation, or an argument (give the count: nargs / protos)
A function 'differs' when at least one world differs. No difference found is not a proof of equality: see the coverage figures."""
import os, re, sys, time, json, random, struct, fnmatch, hashlib
from . import emu, emulib
from .emu import M32, Stop, norm_name, clone_of, src_names
from .emulib import hval, canon, family

DEFAULTS = dict(worlds=500, steps=200000, time=60, seed=1, ctx=0x4000, struct=0x4000, stack=0x100000, heap=0x800000, show=2, events=4000, weak=30)
MAXJOBS = 16
WORDS = ['0', '1', '2', '3', '4', '7', '8', '9', '15', '16', '17', '100', '255', '256', '300', '1000', '-1', '0x10', '1.5', 'abc', 'ON', 'OFF', 'on', 'off', '', 'A1', '/tmp/x', '-5', '0.0',
         '65535', '1e3', '5', '6', '10', '12', '32', '64', '128', '0x1f', '-2', '2.5', '1000000', '-100', '-0.5']
INTS = [0, 1, 2, 3, 4, 5, 7, 8, 9, 10, 16, 17, 31, 32, 64, 100, 255, 256, -1, -2, 0x1000]
BYTES = [0, 0, 0, 1, 1, 2, 3, 4, 0x1c, 0x1e, 0x30, 0x31, 0x39, 0x41, 0x61, 0x0a, 0x20, 0xff, 0x10, 0x80]
DBLS = [0.0, 1.0, -1.0, 1.5, 300.0, 1000.0, -5.0, 0.25, 1234.567, 1e9, 2.0, 100.0]
GUARD = 0x7b3a9c00
NULLFREE = ('free', '_ZdlPv', '_ZdaPv')                  # (by family: __libc_free, _ZdlPvj ...) a null pointer passed to these does nothing
OPEN_MODE = 'open() mode without O_CREAT'                # (label of the count in a result: see emulib.OPENMODE)
IGNORED = {'free(NULL) one side': 'a call that does nothing - one build makes it, the other does not',
           OPEN_MODE: 'the mode word of an open() / openat() whose flags make no file (neither O_CREAT nor O_TMPFILE): the callee does not read it and the builds left other values there'}
CUT = ('steps', 'fault', 'unhandled', 'limit')
SKIPOBJ = re.compile(r'^(__stack_chk_guard|stdout|stderr|stdin|_IO_.*|__FUNCTION__.*|__PRETTY_FUNCTION__.*|__func__.*|environ|__environ|errno|_GLOBAL_OFFSET_TABLE_|__dso_handle|_nl_.*|__libc_.*'
                     r'|_ZSt.*|_ZNS[tsaiod].*|_ZT[VISTC].*)$')       # (the last line: objects of the C++ library - streams, the empty string - and tables of the compiler: no state of the program)

# ================================================================ argument specifications
def parse_specs(text):
    """'N' fixed integer, '?' integer of the world, 's:TEXT' string, 'S' / 'S:a|b' string of the world (one of), 'b:SIZE' zeroed buffer,
    'B:SIZE' bytes of the world, 'ctx[:SIZE]' block of words of the world, 'v[:SIZE]' the same passed by value, 'd:X' double, 'D' double
    of the world, 'F' float of the world, 'Q' 64-bit integer of the world, 'f:SYM' / 'g:SYM' address of a function / object, 'a' anything
    (integer, block or string - the world chooses), 'argc' + 'argv' a count and that many strings of the world ('argv:a|b|c': these
    strings), 'cs' a std::string object of libstdc++ before GCC 5 (counted representation) holding a string of the world, 'this[:SIZE]'
    the object a C++ member function is called on (a block of words of the world whose first word is the virtual table of the class
    when both builds have one), 'null'."""
    out = []
    for t in ([x for x in re.split(r'[\s,]+', text.strip()) if x] if isinstance(text, str) else list(text)):
        k, _, v = t.partition(':')
        if re.fullmatch(r'[-+]?(0[xX][0-9a-fA-F]+|\d+)', t): out.append(('int', int(t, 0)))
        elif k == 's': out.append(('s', v))
        elif k == 'S': out.append(('S', v.split('|') if v else None))
        elif k in ('b', 'B', 'ctx', 'v', 'this'): out.append((k, int(v, 0) if v else None))
        elif k == 'd': out.append(('d', float(v)))
        elif k in ('f', 'g'): out.append((k, v))
        elif k == 'argv' and _: out.append(('argv', v.split('|') if v else []))
        elif t in ('?', 'D', 'F', 'Q', 'a', 'argc', 'argv', 'null', 'cs'): out.append((t, None))
        else: raise SystemExit('exec: argument specification %r is not understood (see `recoder exec -h`)' % t)
    return out

def fmt_specs(specs):
    return ' '.join(k if v is None else ('%d' % v if k == 'int' else '%s:%s' % (k, '|'.join(v) if isinstance(v, list) else ('0x%x' % v if isinstance(v, int) else v))) for k, v in specs)

def _segs(sym, hard):
    """Parameter types of a mangled function name as pieces of the name -> (takes this, [pieces], variadic) or None."""
    from . import lint
    try:
        m = lint._Mg(sym.split('.')[0], hard); member, tmpl, kind = m.name(); out = []
        if tmpl and kind is None and m.type() == 'cls': out.append('P?')
        var = False; t = m.t
        while m.i < len(t):
            j = m.i; c = m.type()
            if c == 'z': var = True; break
            if c != 'v': out.append((c, t[j:m.i]))
        return member, out, var
    except (IndexError, ValueError): return None

def auto_specs(sym, sigs, opts):
    """Argument specifications for a function nothing was said about: from its prototype in the project sources, else from its mangled
    name, else as many 'a' as its code reads argument words."""
    hard = sigs.hard; p = sigs.proto(sym)
    if p is not None and '?' in p[1] and sym.startswith('_Z') and _segs(sym, hard) is not None: p = None      # (a type the prototype reader does not know: the mangled name tells class from scalar)
    if p is not None and not clone_of(sym):
        out = []
        for i, k in enumerate(p[1]):
            if k in 'sS': out.append(('S', None))
            elif k == 'A':
                if out and out[-1][0] == '?': out[-1] = ('argc', None)
                out.append(('argv', None))
            elif k in 'pP': out.append(('ctx', None))
            elif k == 'd': out.append(('D', None))
            elif k == 'f': out.append(('F', None))
            elif k == 'x': out.append(('Q', None))
            elif k == '?': out.append(('a', None))
            else: out.append(('?', None))
        return out, 'prototype'
    sg = _segs(sym, hard) if (sym.startswith('_Z') and not clone_of(sym)) else None
    if sg is not None:
        member, ps, var = sg; out = [('this', None)] if member else []
        for c, seg in ps:
            if re.fullmatch(r'PK?PK?c', seg) and out and out[-1][0] == '?': out[-1] = ('argc', None); out.append(('argv', None))
            elif seg in ('PKc', 'Pc'): out.append(('S', None))
            elif seg in ('Ss', 'RKSs', 'RSs', 'PSs', 'PKSs'): out.append(('cs', None))       # std::string (by value = by invisible reference)
            elif c == 'w' and seg[:1] in 'PRA': out.append(('ctx', None))
            elif c == 'd': out.append(('D', None))
            elif c == 'f': out.append(('F', None))
            elif c == 'x': out.append(('Q', None))
            elif c == 'cls': out.append(('v', None))
            else: out.append(('?', None))
        L = sigs.lint(); src = 'mangled name'
        if L:                                               # a class result is not in the name: when the code reads one argument word more, its address comes first
            from . import lint
            try: w = lint._argwords(L, sym)
            except Exception: w = None
            nw = lambda o_: emulib._nwords(['x' if k == 'Q' else 'd' if k == 'D' else 'f' if k == 'F' else 'w' for k, v in o_], hard)
            if w is not None and not w[1] and any(k == 'v' for k, v in out) and w[0] == nw(out):          # every class type takes one word in the code: enumerations, one-word structs
                out = [('a', None) if k == 'v' else (k, v) for k, v in out]
            if w is not None and not w[1] and w[0] == emulib._nwords(['x' if k == 'Q' else 'd' if k == 'D' else 'f' if k == 'F' else 'w' for k, v in out if k != 'v'], hard) + 1 and not any(k == 'v' for k, v in out):
                out.insert(0, ('b', 256)); src = 'mangled name + the address of a class result'
            # one class passed by value, the rest one word each: its size is what the code reads of the argument words - the registers and
            # the stack words above the frame - less the words of the others (the name tells the class, not its size; with the default
            # size whatever follows the structure would be looked for in the wrong word)
            if sum(1 for k, v in out if k == 'v') == 1 and all(k in ('v', 'this', 'ctx', '?', 'S', 'cs', 'a', 'argc', 'argv', 'b', 'B', 'null', 'int') for k, v in out):
                try: sw = lint._stackwords(L, sym)
                except Exception: sw = None
                if sw and w is not None and not w[1]:
                    n_ = 4 + sw - (len(out) - 1)
                    if 1 <= n_ <= 0x4000: out = [('v', 4 * n_) if k == 'v' else (k, v) for k, v in out]; src = 'mangled name + the stack words the code reads'
        return out, src
    n = None; L = sigs.lint()
    if L:
        from . import lint
        try: w = lint._argwords(L, sym)
        except Exception: w = None
        if w is not None: n = max(w[0], min(w[3], 4)) if not w[1] else 4
    return [('a', None)] * (4 if n is None else min(n, 8)), 'code (%s argument word(s) read)' % ('?' if n is None else n)

# ================================================================ one build
class Side:
    """One build of the function: the file in the emulator and what the function refers to."""
    def __init__(self, path, opts, peer=None):
        self.path = path; self.img = emu.Image(path, peer=peer)
        self.cpu = emu.Cpu(self.img, stack=opts['stack'] & ~0xffff or 0x10000, heap=opts['heap'])
        self.info = {}; self.plt = {}
    def describe(self, sym, follow=()):
        """What function sym refers to: address constants (literal words, movw / movt pairs) -> strings, writable objects, compared
        integers; the number of its instructions."""
        key = (sym, tuple(sorted(follow)))
        if key in self.info: return self.info[key]
        img = self.img; c = self.cpu; a, sz, T = img.funcs[sym]; base = norm_name(sym)
        rs = [(a, a + sz, T)]
        for n, (fa, fs, ft) in img.funcs.items():
            if n != sym and fs and ((norm_name(n) == base and ('part' in clone_of(n) or '.cold' in n)) or n in follow or norm_name(n) in follow or any(x in follow for x in src_names(n))): rs.append((fa, fa + fs, ft))
        consts = set(); ints = set(); own = set()         # own: the instructions of the function and of its .part / .cold pieces (what coverage counts)
        pcs = set()                                       # values of pc that position independent code adds to a literal word
        offs = [0]                                        # constants added to a register / displacements of loads and stores: how far the function reaches into an object
        for lo, hi, t in rs:
            ads = c.sweep(lo, hi, t); code = set(ads)
            if (lo, hi) == (a, a + sz) or norm_name(img.names.get(lo, '')) == base: own |= code
            last = {}; bias = {}; sw = None               # bias: register -> constant just subtracted from it; sw: (limit, bias, instructions left) of a compare that may guard a jump table
            lit = {}                                      # register -> address constant it holds (a section anchor: the objects are at constant + displacement)
            for ad in ads:
                i = c.cache.get(ad | 1) or c.cache.get(ad)
                if i is None: continue
                f = i.f
                if f is emu._ldlit:
                    try: lit[i.a] = c.mem.r32(i.b) if i.x[0] == 4 else None
                    except Stop: lit.pop(i.a, None)
                elif f is emu._movc: lit[i.a] = i.b
                elif f is emu._movt:
                    if lit.get(i.a) is not None: lit[i.a] = (lit[i.a] & 0xffff) | i.b
                elif f is emu._mov and isinstance(i.a, int):
                    if i.c[0] == 0 and not i.x: lit[i.a] = i.c[1]
                    elif i.c[0] == 1 and not i.x and lit.get(i.c[1]) is not None and not i.cc: lit[i.a] = lit[i.c[1]]
                    else: lit.pop(i.a, None)
                elif f is emu._alu and isinstance(i.a, int):
                    if i.x == 4 and i.c[0] == 1 and i.b not in (13, 15) and (lit.get(i.c[1]) or 0) < 0x100000 and lit.get(i.b) is None: offs.append(lit.get(i.c[1]) or 0)      # base + constant in a register
                    if i.x in (2, 4) and i.c[0] == 0 and lit.get(i.b) is not None: lit[i.a] = (lit[i.b] + (i.c[1] if i.x == 4 else -i.c[1])) & M32; consts.add(lit[i.a])
                    else: lit.pop(i.a, None)
                elif f in (emu._ldr, emu._str, emu._ldrd, emu._strd, emu._vldr, emu._vstr):
                    m_ = i.c
                    if lit.get(m_[0]) is not None and m_[2] == -1: consts.add((lit[m_[0]] + m_[1]) & M32)
                    if m_[2] >= 0 and not m_[4] and lit.get(m_[0]) is None and (lit.get(m_[2]) or 0) < 0x100000: offs.append(lit.get(m_[2]) or 0)      # [base, constant in a register]
                    if f in (emu._ldr, emu._ldrd):
                        lit.pop(i.a, None)
                        if f is emu._ldrd: lit.pop(i.b, None)
                elif f in (emu._bl, emu._blxr):
                    for q in (0, 1, 2, 3, 12, 14): lit.pop(q, None)
                elif f not in (emu._cmp, emu._b, emu._bx, emu._cbz, emu._tb, emu._nop, emu._stm, emu._vstm, emu._vcmp, emu._vmrs):
                    for q in ((i.b if isinstance(i.b, list) else [i.a, i.b]) if f in (emu._ldm, emu._mull, emu._vmov2) else [i.a]):
                        if isinstance(q, int): lit.pop(q, None)
                if sw is not None:                        # `cmp r, #N` followed by a table jump: every value bias .. bias + N selects a case of its own
                    if i.f is emu._tb or (i.f in (emu._ldr, emu._alu) and i.a == 15 and i.cc): ints.update(range(sw[1], sw[1] + sw[0] + 1)); sw = None
                    else: sw = (sw[0], sw[1], sw[2] - 1) if sw[2] > 1 else None
                if i.f is emu._alu and i.x == 4 and (i.b == 15 or (i.c[0] == 1 and i.c[1] == 15)): pcs.add(ad + (4 if t else 8))
                if i.f is emu._alu and i.x in (2, 4) and i.c[0] == 0 and isinstance(i.a, int):
                    if i.b not in (13, 15) and i.c[1] < 0x100000 and i.x == 4: offs.append(i.c[1])
                    v = i.c[1] if i.x == 2 else (-i.c[1]) & M32
                    if v < 0x10000 and i.b not in (13, 15): bias[i.a] = v
                    else: bias.pop(i.a, None)
                else:
                    if i.f is not emu._cmp and isinstance(i.a, int): bias.pop(i.a, None)
                    if i.f in (emu._ldr, emu._str) and i.c[0] not in (13, 15) and i.c[2] == -1 and 0 < i.c[1] < 0x100000: offs.append(i.c[1])
                if i.f is emu._movc: last[i.a] = i.b; consts.add(i.b)
                elif i.f is emu._mov and i.c[0] == 0 and not i.x: last[i.a] = i.c[1]            # (Thumb movw reads as a plain mov)
                elif i.f is emu._movt and i.a in last: consts.add(last.pop(i.a) & 0xffff | i.b)
                elif i.f is emu._cmp and i.c[0] == 0:
                    ints.update((i.c[1], (i.c[1] + 1) & M32, (i.c[1] - 1) & M32))
                    b_ = bias.get(i.a, 0) if isinstance(i.a, int) else 0
                    if b_ and not i.x and i.c[1] < 0x10000:  # `sub r, x, #B ; cmp r, #N` - a range test of x: its two ends and their neighbours, and for a short
                        n_ = i.c[1]                          # range every value in it (a bit mask may follow: `(1 << (x - B)) & mask` gives each value its own way)
                        ints.update(((b_ - 1) & M32, b_, (b_ + 1) & M32, (b_ + n_ - 1) & M32, (b_ + n_) & M32, (b_ + n_ + 1) & M32))
                        if n_ <= 64: ints.update((b_ + q) & M32 for q in range(n_ + 1))
                    if not i.x and 1 < i.c[1] <= 512: sw = (i.c[1], bias.get(i.a, 0), 3)
                elif i.f is emu._ldlit:
                    try: consts.add(c.mem.r32(i.b))
                    except Stop: pass
            p = (lo + 3) & ~3
            while p + 4 <= hi:
                if img.is_data(p) or (not img.maps and p not in code and (p + 2) not in code):
                    try: consts.add(c.mem.r32(p))
                    except Stop: pass
                p += 4
        got = [(lo, lo + sz) for lo, sz, nm, fl in img.secs if nm in ('.got', '.got.plt') and sz]
        if got:                                           # position independent code: literal + pc (or + the table's address) is a slot of the
            wr = [(lo, lo + sz) for lo, sz, nm, fl in img.secs if fl & 1 and fl & 2 and sz and (lo, lo + sz) not in got]   # table or the object
            g = c.sym('_GLOBAL_OFFSET_TABLE_'); bases = pcs | {lo for lo, hi in got} | ({g} if g else set())
            for v in [(b + w) & M32 for w in consts for b in bases]:
                if any(lo <= v < hi for lo, hi in got):
                    try: consts.add(c.mem.r32(v & ~3))
                    except Stop: pass
                elif any(lo <= v < hi for lo, hi in wr) and img.obj_at(v) is not None: consts.add(v)
        lits = set(); objs = {}; refs = set()
        offs += [v for v in consts if 0x100 <= v < 0x40000 and v & (v + 1) and not img.lo <= v < img.end]      # (not 0xff, 0xffff ...: masks; no address of the file)
        for v in consts:
            sec = img.sec_at(v)
            if sec is None: continue
            if not sec[2] & 1 and not sec[2] & 4:
                s = c.mem.cstr(v, 64)
                if s and 0 < len(s) < 40 and emulib._printable(s) and b'%' not in s and b'\n' not in s: lits.add(s.decode('latin1'))
            o = img.obj_at(v)
            if o is not None: refs.add(o[0])
            if o is not None and sec[2] & 1 and not SKIPOBJ.match(o[0]): objs[o[0]] = (o[1], o[2])
        for nme, ad in img.extdata.items():
            if any(ad <= v < ad + img.xsize(nme) for v in consts): refs.add(nme)
            if ad in consts and not SKIPOBJ.match(nme): objs[nme] = (ad, img.xsize(nme))
        d = self.info[key] = dict(lits=lits, objs=objs, ints={s for s in (emu.s32(v) for v in ints) if -0x10000 < s < 0x100000}, total=len(own), own=own, refs=refs,
                                  reach=max(offs) + sorted(set(offs))[-2:][0] if len(set(offs)) > 1 else max(offs))      # (a large offset is often split in two immediates)
        return d

    # ---- what the code tells about calls
    def target(self, a, T=0):
        """Name of the function a direct call to address a reaches - through an entry of the procedure linkage table: the function
        its slot stands for (the few instructions of the entry are run on registers of their own) - or None."""
        img = self.img; nm = img.names.get(a)
        if nm is not None or not any(lo <= a < hi for lo, hi in img.tramp): return nm
        if a in self.plt: return self.plt[a]
        c = self.cpu; old = c.r; c.r = [0] * 16; pc = a; nm = None
        try:
            for _ in range(8):
                i = c.cache.get(pc | T) or c.decode(pc, T); c.r[15] = pc + (4 if T else 8)
                npc = i.f(c, i)
                if npc is None: pc += i.n
                else: T = npc & 1; pc = npc & ~1
                if not any(lo <= pc < hi for lo, hi in img.tramp): nm = img.names.get(pc); break
        except Exception: nm = None
        finally: c.r = old
        self.plt[a] = nm; return nm

    def result_layout(self, sym, depth=0, seen=()):
        """What function sym writes through the address in its first argument word - the members of a class object it returns (or
        constructs) there -> [(offset, kind)] sorted, kind: 'str' (a std::string of the counted representation: a string constructor
        runs on that address, or the pointer a representation maker returned is stored there), 'w' / 'h' / 'b' (a store of that size),
        'd' (a double from a VFP register). Read off the code in address order: the registers and stack slots that hold the address are
        followed through moves, additions of a constant and spills; a callee that gets the address is read the same way."""
        key = ('lay', sym)
        if key in self.info: return self.info[key]
        img = self.img; c = self.cpu
        if sym not in img.funcs or not img.funcs[sym][1] or sym in img.ext: return None
        a, sz, T = img.funcs[sym]; ads = c.sweep(a, a + sz, T)
        reg = {0: 0}; slot = {}; sp = 0; spok = True; rp = set(); out = {}
        def put(off, kd):
            if 0 <= off < 0x2000 and out.get(off) != 'str': out[off] = kd
        E = emu
        for ad in ads:
            i = c.cache.get(ad | T)
            if i is None: continue
            f = i.f
            if f is E._mov and not i.x and i.c[0] == 1 and isinstance(i.a, int):
                d, src = i.a, i.c[1]
                if i.cc or src not in reg: reg.pop(d, None)
                else: reg[d] = reg[src]
                (rp.add if (src in rp and not i.cc) else rp.discard)(d)
                if d == 13: spok = False
            elif f is E._alu and i.x in (2, 4) and i.c[0] == 0 and isinstance(i.a, int):
                v = i.c[1] if i.x == 4 else -i.c[1]
                if i.a == 13 and i.b == 13:
                    if i.cc: spok = False
                    else: sp += v
                elif i.b in reg and not i.cc: reg[i.a] = reg[i.b] + v
                else: reg.pop(i.a, None)
                (rp.add if (i.b in rp and not i.cc) else rp.discard)(i.a)
            elif f is E._str:
                n, sg_, mode = i.x; b, disp, idx = i.c[0], i.c[1], i.c[2]
                if idx == -1 and mode == 0:
                    if b == 13:
                        if spok and i.a in reg and n == 4 and not i.cc: slot[sp + disp] = reg[i.a]
                        else: slot.pop(sp + disp, None)
                    elif b in reg: put(reg[b] + disp, 'str' if (i.a in rp and n == 4) else {4: 'w', 2: 'h', 1: 'b'}[n])
                elif b in reg and b != 13 and idx == -1 and mode == 1: put(reg[b] + disp, {4: 'w', 2: 'h', 1: 'b'}[n]); reg[b] += disp
                elif mode: reg.pop(b, None)
            elif f is E._strd:
                b, disp, idx = i.c[0], i.c[1], i.c[2]
                if b in reg and b != 13 and idx == -1 and i.x == 0: put(reg[b] + disp, 'w'); put(reg[b] + disp + 4, 'w')
            elif f is E._vstr:
                b, disp = i.c[0], i.c[1]
                if b in reg and b != 13 and i.c[6] is None: put(reg[b] + disp, 'd' if i.a[0] == 'd' else 'w')
            elif f is E._ldr:
                n, sg_, mode = i.x; b, disp, idx = i.c[0], i.c[1], i.c[2]; d = i.a
                v = slot.get(sp + disp) if (b == 13 and idx == -1 and mode == 0 and spok and n == 4 and not i.cc) else None
                if v is not None: reg[d] = v
                else: reg.pop(d, None)
                rp.discard(d)
                if d == 13 or (mode and b == 13): spok = False
            elif f is E._stm and i.a != 13:
                if i.a in reg and i.x[0] in ('ia', 'ib'):
                    for q in range(len(i.b)): put(reg[i.a] + 4 * q + (4 if i.x[0] == 'ib' else 0), 'w')
                    if i.x[1]: reg[i.a] += 4 * len(i.b)
                elif i.x[1]: reg.pop(i.a, None)
            elif f is E._stm and i.a == 13 and i.x == ('db', True):
                rs_ = sorted(i.b); sp -= 4 * len(rs_)
                for q, r_ in enumerate(rs_):
                    if r_ in reg: slot[sp + 4 * q] = reg[r_]
                    else: slot.pop(sp + 4 * q, None)
            elif f is E._ldm:
                for r_ in i.b: reg.pop(r_, None); rp.discard(r_)
                if i.a == 13 and i.x[1]: sp += 4 * len(i.b)
            elif f in (E._bl, E._blxr) or (f is E._b and not a <= (i.a & ~1) < a + sz):
                tgt = self.target(i.a & ~1, i.a & 1) if f is not E._blxr else None; cn = canon(tgt) if tgt else ''
                if 0 in reg and tgt is not None:
                    k = reg[0]
                    if _STRCTOR.match(cn) or cn in emulib.SRET_STR or cn.startswith(emulib._STRPLUS): put(k, 'str')
                    elif depth < 2 and tgt not in seen and tgt != sym:
                        for off, kd in self.result_layout(tgt, depth + 1, tuple(seen) + (sym,)) or (): put(k + off, kd)
                for q in (0, 1, 2, 3, 12, 14): reg.pop(q, None); rp.discard(q)
                if _REPMAKE.match(cn): rp.add(0)
            elif f in (E._cmp, E._b, E._bx, E._cbz, E._tb, E._nop, E._stm, E._strex, E._vldr, E._vstm, E._vldm, E._vcmp, E._vmrs, E._unh, E._trap): pass
            else:
                for d in (i.a, i.b if f in (E._ldrd, E._mull, E._vmov2) else None):
                    if isinstance(d, int):
                        reg.pop(d, None); rp.discard(d)
                        if d == 13: spok = False
        if set(out) == {0} and out[0] == 'w' and depth == 0 and _EMPTYREP in self.describe(sym)['refs']: out[0] = 'str'      # one word, and the code handles the shared empty string: a copy of a std::string
        r = self.info[key] = sorted(out.items())
        return r

_STRCTOR = re.compile(r'^_ZNSsC[12]E')                   # constructors of std::string (counted representation)
_REPMAKE = re.compile(r'^_ZNSs(12_S_constructI|4_Rep8_M_cloneE|4_Rep7_M_grabE)')       # functions that return the character pointer of a new representation
_EMPTYREP = '_ZNSs4_Rep20_S_empty_rep_storageE'

def vtable_of(sym):
    """Symbol of the virtual table of the class a mangled member function name belongs to (`_ZTV3Box` for `_ZN3Box3setEi`,
    `_ZTVN2ns3BoxE` for `_ZN2ns3BoxC1Ev`), or None (no member of a plain class: a template, a free function)."""
    t = sym.split('.')[0]; i = 2
    if not t.startswith('_Z'): return None
    if t[i:i + 1] == 'L': i += 1
    if t[i:i + 1] != 'N': return None
    i += 1
    while t[i:i + 1] in ('r', 'V', 'K', 'R', 'O'): i += 1
    comps = []
    while t[i:i + 1].isdigit():
        j = i
        while t[i:i + 1].isdigit(): i += 1
        n = int(t[j:i]); i += n
        if i > len(t): return None
        comps.append(t[j:i])
    rest = t[i:]
    if rest[:1] == 'E': comps = comps[:-1]
    elif not re.match(r'(C[123]|D[012]|[a-z][a-zA-Z])', rest): return None
    if not comps: return None
    return '_ZTV' + (comps[0] if len(comps) == 1 else 'N' + ''.join(comps) + 'E')

def fillblock(rng, n, strs, blob, cbs, bytew=None):
    """n words of a world: mostly small integers, addresses of strings / of a block that points to itself / of callbacks, bytes - and, at
    one even place in eight, a double (a structure of measurements reads as numbers, not as denormals)."""
    bw = BYTEW if bytew is None else bytew
    pop = [0, 1, 2, 5, 0x28, M32, blob] + list(cbs[:4]) + [3, 7, 9, 16, 64, 100, 255] + list(strs) + bw
    wts = [5, 2, 1, 1, 1, 1, 1] + [0.25] * len(cbs[:4]) + [1 / 7.0] * 7 + [4.0 / len(strs)] * len(strs) + [3.0 / len(bw)] * len(bw)
    ws = rng.choices(pop, weights=wts, k=n)
    if n >= 16:
        for i in rng.sample(range(0, n - 1, 2), n // 16): ws[i], ws[i + 1] = struct.unpack('<II', struct.pack('<d', rng.choice(FDBL)))
    return struct.pack('<%dI' % n, *ws)
FDBL = [0.0, 1.0, 2.0, 3.0, 5.0, 12.5, 100.0, 1234.567, 5000.1, -3.3, 99999.9, 0.25, 4500.77, -1.0]
_r = random.Random(7)                                   # words made of four small bytes: flags and counters that are bytes of a structure
BYTEW = [sum(_r.choice((0, 0, 1, 1, 1, 2, 3, 0xff)) << (8 * k) for k in range(4)) for _ in range(96)]

_PLANT = re.compile(r'^([A-Za-z_][\w.:]*?)(?:\+(\w+))?(?:\+(\w+)\*(\w+))?(?::(\d+))?=(.+)$')
def parse_plant(t):
    """NAME[+OFFSET][+STRIDE*COUNT][:SIZE]=VALUE[/VALUE...] - NAME a global object or arg<k> (the block argument number k);
    VALUE an integer, s:TEXT (address of that string), &SYMBOL (address of a function or object), blob (a block that points to itself)."""
    m = _PLANT.match(t)
    if not m: raise SystemExit('exec: plant %r is not NAME[+OFFSET][+STRIDE*COUNT][:SIZE]=VALUE[/VALUE...]' % t)
    nm, off, st, cnt, sz, vs = m.groups()
    return dict(name=nm, off=int(off, 0) if off else 0, stride=int(st, 0) if st else 0, count=int(cnt, 0) if cnt else 1, size=int(sz) if sz else 4, values=vs.split('/'), text=t)

class Runner:
    """Runs one function pair in worlds. shared: what both builds must agree on (the words a world draws from)."""
    def __init__(self, O, R, osym, rsym, sigs, opts, hook=None):
        self.O, self.R, self.osym, self.rsym, self.sigs, self.opts, self.hook = O, R, osym, rsym, sigs, opts, hook or {}
        fo = set(opts.get('follow') or ())
        do = O.describe(osym, fo); dr = R.describe(rsym, fo)
        self.total = (do['total'], dr['total']); self.own = (do['own'], dr['own'])
        self.words = list(dict.fromkeys(WORDS + list(opts.get('words') or ()) + sorted(do['lits'] | dr['lits'])))
        self.ints = sorted(set(INTS) | do['ints'] | dr['ints'])
        self.pool = ['1', '0', 'abc', 'ON', 'OFF', 'name', '/tmp/x', '12'] + sorted(do['lits'] | dr['lits'])[:56]
        # the objects a world fills: those either build refers to - in each build under its own symbol - and of each as many bytes as both
        # builds have of it (an object one build only declares has no size there)
        nk = lambda nm: re.sub(r'\.\d+$', '', nm); objs = [dict(do['objs']), dict(dr['objs'])]; self.osize = {}
        for k, S_ in enumerate((O, R)):
            have = {nk(nm) for nm in objs[k]}
            for nm in sorted(objs[1 - k]):
                if nk(nm) in have: continue
                a_ = S_.img.find_obj(nm) if nm == nk(nm) else None       # (a static local of the other build is not looked up by its bare name: another function may have one of that name)
                o_ = S_.img.obj_at(a_) if a_ is not None else None
                if o_ is not None and o_[1] == a_ and (S_.img.sec_at(a_) or ('', 0, 0))[2] & 1: objs[k][o_[0]] = (a_, o_[2]); have.add(nk(nm))
                elif a_ is not None and nm in S_.img.extdata: objs[k][nm] = (a_, S_.img.xsize(nm)); have.add(nk(nm))
        for d_ in objs:
            for nm, (a_, z_) in d_.items(): self.osize[nk(nm)] = min(z_, self.osize.get(nk(nm), 1 << 30))
        self.objs = tuple(objs)
        self.oaddr = tuple({nk(nm): a_ for nm, (a_, z_) in sorted(d_.items(), reverse=True)} for d_ in objs)      # name without the number of a static local -> address, per build
        self.ptrs = {}                                    # places / calls whose value a run used as a pointer -> (kind of place, kind of pointer)
        self.proven = set()                               # ... of them those where the pointer got a world past the place of its fault
        self.resfix = {}                                  # (callee, offset) of a word of a class result a run used as a string / pointer -> 'str' | 'ptr'
        self.intw = {}                                    # place of the world -> [size, range low, range high, values] the function compared it with (see probe)
        self.bytew = [w for w in BYTEW if O.cpu.mem.region(w) is None and R.cpu.mem.region(w) is None] or [0]     # (no value that is an address of either file - and the same list for both builds)
        self.cow = 'cow-string' in (opts.get('models') or ())
        def spans(S_):                                    # the file of a build as address ranges (what the other build takes for an address too - emulib.Lib.address)
            out = []
            for lo, sz, _d, _ro, _nm in sorted(S_.img.segs, key=lambda x: x[0]):
                if out and lo <= out[-1][1]: out[-1][1] = max(out[-1][1], lo + sz)
                else: out.append([lo, lo + sz])
            return tuple((lo, hi) for lo, hi in out)
        self.spans = (spans(O), spans(R))
        vt = vtable_of(osym); self.vt = vt if (vt and all(S_.img.find_obj(vt) is not None and S_.img.sec_at(S_.img.find_obj(vt)) is not None for S_ in (O, R))) else None
        self.thissize = min(max(opts['ctx'], (max(do['reach'], dr['reach']) + 0x13ff) & ~0xfff), 0x40000)
        self.plants = [parse_plant(t) if isinstance(t, str) else t for t in (opts.get('plant') or ())]
        self.conf = dict(opts.get('lib') or {})
        self.rk = opts.get('ret') or 'auto'
        if self.rk == 'auto':
            p = sigs.proto(osym)
            self.rk = {'s': 'w', 'p': 'w', '?': 'w'}.get(p[0], p[0]) if p is not None else callers_read(O, osym, sigs)
        self.rk = {'r0': 'w', 'r0r1': 'x', 'd0': 'd', 's0': 'f', 'none': 'v'}.get(self.rk, self.rk)
        if opts.get('specs') is not None: self.specs, self.specsrc = list(opts['specs']), 'given'
        else: self.specs, self.specsrc = auto_specs(osym, sigs, opts)

    # ---- worlds
    def first(self):
        a = []
        for k, v in self.specs:
            a.append(0 if k in ('?', 'Q') else (v[0] if v else '1') if k in ('S', 'cs') else bytes(v or 16) if k == 'B' else 0.0 if k in ('D', 'F') else ('i', 0) if k == 'a' else (list(v) if v is not None else []) if k == 'argv' else None)
        return dict(seed=0, ret=0, plan={}, a=a, mem={})
    def draw(self, rnd, dic=()):
        ws = self.words + list(dic); a = []
        for k, v in self.specs:
            if k == '?': a.append(rnd.choice(self.ints))
            elif k in ('S', 'cs'): a.append(rnd.choice(v or ws))
            elif k == 'B': a.append(bytes(rnd.choice(BYTES) for _ in range(v or 16)))
            elif k in ('D', 'F'): a.append(rnd.choice(DBLS))
            elif k == 'Q': a.append(rnd.choice(INTS))
            elif k == 'a': a.append(rnd.choice([('i', rnd.choice(self.ints)), ('i', rnd.choice(self.ints)), ('p',), ('p',), ('s', rnd.choice(ws))]))
            elif k == 'argv': a.append(list(v) if v is not None else [rnd.choice(ws) for _ in range(rnd.choice([0, 1, 1, 2, 2, 3, 3, 4, 5, 6]))])
            else: a.append(None)
        W = dict(seed=rnd.randrange(1, 1 << 16), ret=rnd.choice([0, 0, 0, 1, -1, 5, 'hash', 'hash']), plan={}, a=a, mem={})
        self.learned(rnd, W, 0.5); return W
    def learned(self, rnd, W, p):
        """The places earlier runs used as pointers (self.ptrs: place / call -> kind, see repair) hold one in world W - each with
        probability p (a null or wild pointer there is a world too), and only those where the pointer got a world past the fault
        (self.proven: a pointer in one word of a pair - the begin of a range whose end stays what it was - leads nowhere)."""
        for where, (kd, kind) in self.ptrs.items():
            if where not in self.proven or rnd.random() >= p: continue
            if kd == 'ret':
                if where not in W['plan']: W['plan'][where] = ('ptr', None)
            elif where not in W['mem']:
                W['mem'][where] = ('fn', rnd.randrange(16)) if kind == 'fn' else rnd.choice([('ptr', 's', rnd.randrange(64)), ('ptr', 'w', 0x2000)] if kind == 'str' else [('ptr', 'w', 0x2000), ('ptr', 'z', 0x8000)])
    def mutate(self, rnd, W, seen, dic, cmpw=()):
        ws = self.words + list(dic); c = dict(W, plan=dict(W['plan']), a=[list(x) if isinstance(x, list) else x for x in W['a']], mem=dict(W.get('mem') or {}))
        if self.proven and rnd.random() < 0.25: self.learned(rnd, c, 0.5)
        mut = [i for i, (k, v) in enumerate(self.specs) if k in ('?', 'S', 'cs', 'B', 'D', 'F', 'Q', 'a') or (k == 'argv' and v is None)]
        for _ in range(rnd.choice([1, 1, 2, 3])):
            r = rnd.random()
            if cmpw and rnd.random() < 0.3:                 # a constant the function compared a place of the world with: the world holds it there
                loc, data = rnd.choice(cmpw); c['mem'][loc] = data
            elif self.intw and rnd.random() < 0.35:         # ... the same for a number
                loc = rnd.choice(list(self.intw)); size, lo_, hi_, vs = self.intw[loc]
                v = rnd.randrange(lo_, hi_ + 1) if (lo_ is not None and (not vs or rnd.random() < 0.6)) else rnd.choice(vs)
                c['mem'][loc] = ('int', size, v & ((1 << 8 * size) - 1))
            elif c['mem'] and rnd.random() < 0.03: c['mem'].pop(rnd.choice(sorted(c['mem'])))
            elif r < 0.4 and seen:
                key = rnd.choice(seen); nm = key.rsplit('#', 1)[0]
                vs = emulib.retvals(self.conf.get('values'), nm) or (emulib.BOOLVALS if (self.conf.get('bool_returns', True) is not False and self.sigs.isbool(nm)) else None)
                fl = rnd.choice(emulib.FILLS)
                if fl is not None and fl[0] == 's' and rnd.random() < 0.5 and ws: fl = ('s', rnd.choice(ws).encode('latin1') + (b'\n' if rnd.random() < 0.3 else b''))
                c['plan'][key] = (rnd.choice(vs) if vs else rnd.choice(emulib.VALS), fl)
            elif r < 0.85 and mut:
                i = rnd.choice(mut); k, v = self.specs[i]
                if k == '?': c['a'][i] = rnd.choice(self.ints) if rnd.random() < 0.7 else rnd.randrange(-300, 3000)
                elif k in ('S', 'cs'): c['a'][i] = rnd.choice(v or ws)
                elif k == 'B':
                    b = bytearray(c['a'][i])
                    for _ in range(rnd.choice([1, 2, 4])):
                        if b: b[rnd.randrange(len(b))] = rnd.choice(BYTES)
                    c['a'][i] = bytes(b)
                elif k in ('D', 'F'): c['a'][i] = rnd.choice(DBLS) if rnd.random() < 0.7 else rnd.uniform(-1000, 70000)
                elif k == 'Q': c['a'][i] = rnd.choice(INTS)
                elif k == 'a': c['a'][i] = rnd.choice([('i', rnd.choice(self.ints)), ('p',), ('s', rnd.choice(ws))])
                elif k == 'argv':
                    av = c['a'][i]; j = rnd.randrange(len(av)) if av else 0
                    if av and rnd.random() < 0.3 and re.fullmatch(r'[-+]?\d+(\.\d+)?', av[j]):       # a number: another number near it, its negative
                        x = float(av[j]); x = rnd.choice([-abs(x) or -1, x + 1, x - 1, x * 2, -x, x / 2]); av[j] = ('%d' % x) if x == int(x) else repr(x)
                    elif len(av) > 1 and rnd.random() < 0.1: av[j] = av[rnd.randrange(len(av))]
                    elif av and rnd.random() < 0.7: av[j] = rnd.choice(ws)
                    elif rnd.random() < 0.5 and av: av.pop()
                    else: av.append(rnd.choice(ws))
            elif r < 0.93: c['seed'] = rnd.randrange(0, 1 << 16)
            else: c['ret'] = rnd.choice([0, 1, -1, 5, 'hash'])
        return c

    def probe(self, W):
        """World W reached new code: it is run once more, traced, and every place of the world whose value the function compared
        with a constant - a member of a block argument, a global, a word behind a pointer the world gave - is kept with the values
        that make the comparison go either way (self.intw: place -> [size, lowest, highest of a table range or None, values]); a
        later world is bred by putting one of them there."""
        for loc, size, delta, x, imm in self.run(0, W, 0, trace=True).get('icmp') or ():
            base = (imm - delta) & M32; e = self.intw.get(loc)
            if e is None:
                if len(self.intw) >= 300: continue
                e = self.intw[loc] = [size, None, None, []]
            vs = [imm & M32, 0] if x == 2 else [base, (base + 1) & M32, (base - 1) & M32]      # (tst: the mask, or none of its bits)
            for v in vs:
                if v not in e[3] and len(e[3]) < 48: e[3].append(v)
            if x == 0 and 1 < imm <= 512 and delta <= 0 and (e[1] is None or imm > e[2] - e[1]): e[1], e[2] = (-delta) & M32, ((-delta) & M32) + imm      # maybe the bound of a jump table: every value up to it
    def repair(self, W, want):
        """The worlds that follow from world W when a run of it faulted on a pointer the world gave (want, see run): W with a block
        of zeros / of words of the world / a string / a callback at that place, or with a pointer as the result of that call."""
        if not want: return []
        out = []; kd, where, kind = want
        if kd == 'res':                                     # what a callee returns is typed for every world from now on; this world is run again
            if where in self.resfix: return []
            self.resfix[where] = kind
            return [dict(W, plan=dict(W['plan']), a=[list(x) if isinstance(x, list) else x for x in W['a']], mem=dict(W.get('mem') or {}), fix=len(self.resfix))]
        if len(self.ptrs) < 256: self.ptrs.setdefault(where, (kd, kind))
        def child(**kw):
            c = dict(W, plan=dict(W['plan']), a=[list(x) if isinstance(x, list) else x for x in W['a']], mem=dict(W.get('mem') or {}))
            if kw.get('mem') is not None: c['mem'][where] = kw['mem']
            if kw.get('plan') is not None: c['plan'][where] = kw['plan']
            if not c['seed']: c['seed'] = 1 + hval('repair', repr(where)) % 60000      # (the first world has nothing planted: its children are worlds like the others)
            return c
        if kd == 'ret':
            if (W['plan'].get(where) or (None,))[0] != 'ptr': out.append(child(plan=('ptr', (W['plan'].get(where) or (None, None))[1])))
        elif where not in (W.get('mem') or {}):
            h = hval(W['seed'], repr(where))
            if kind == 'fn': out.append(child(mem=('fn', h % 16)))
            else:
                if kind == 'str': out.append(child(mem=('ptr', 's', h)))
                out.append(child(mem=('ptr', 'w', 0x2000))); out.append(child(mem=('ptr', 'z', 0x8000)))
        return out

    def show_calls(self, c, calls):
        """The arguments a hook left for the function (after its setup and args), read from the memory of the run: integers, strings,
        `argc, argv` as the list of strings (null for an empty cell), blocks by their name."""
        def one(v, prev):
            if not isinstance(v, int): return '?'
            v &= M32
            if c.mem.region(v) is None or v < 0x1000: return '%d' % v if v < 0x100000 else '0x%x' % v
            def text(a):
                t = c.mem.cstr(a, 200) if c.mem.region(a) is not None else None
                return t.decode('latin1') if (t is not None and emulib._printable(t)) else None
            if isinstance(prev, int) and 0 < prev <= 64 and c.mem.region(v + 4 * prev - 1) is not None:      # (argc, argv)
                cells = [c.mem.r32(v + 4 * j) for j in range(prev)]; ts = [None if not a else text(a) for a in cells]
                if all(a == 0 or t is not None for a, t in zip(cells, ts)): return json.dumps(ts, ensure_ascii=False)
            n = emulib.Norm(c).nv(v)
            if isinstance(n, str) and n[:1] not in '"&' and not n.startswith(('fn:', 'ro:')):
                t = text(v)
                if t is not None and (len(t) > 1 or n.startswith(('arg', 'hv', 's'))) and not re.fullmatch(r'(arg\d+|ctx|this)', n): return json.dumps(t, ensure_ascii=False)
                return n
            return str(n)
        shown = []
        for ws, fa in calls[:3]:
            shown.append('[%s]' % ', '.join(one(v, ws[i - 1] if i else None) for i, v in enumerate(ws[:12])) + (' + %d more' % (len(ws) - 12) if len(ws) > 12 else ''))
        return 'hook args=' + shown[0] if len(calls) == 1 else 'hook calls=%d: %s%s' % (len(calls), ' '.join(shown), ' ...' if len(calls) > 3 else '')

    def describe(self, W):
        """A world as text (for the report). With a hook: the arguments it left for the function (what the function was called with -
        its setup and args may have replaced what the world drew), read from the memory of the last run of the original."""
        out = []
        if self.hook and getattr(self, 'hooked', None) and self.hooked[0] is W: out.append(self.hooked[1])
        else:
          for (k, v), x in zip(self.specs, W['a']):
            if k == 'argv': out.append('argv=%s' % json.dumps(x))
            elif k == 'argc': continue
            elif x is not None: out.append('%s=%s' % (k, x.hex() if isinstance(x, bytes) else json.dumps(x)))
        out.append('seed=%d ret=%s' % (W['seed'], W['ret']))
        if W['plan']: out.append('plan={%s}' % ', '.join('%s: %s%s' % (k, v[0], '' if v[1] is None else ' fill %s=%r' % v[1]) for k, v in sorted(W['plan'].items())))
        if W.get('mem'):
            fv = lambda v: (json.dumps(v[:-1].decode('latin1')) if v[-1:] == b'\0' else json.dumps(v.decode('latin1')) + '...') if isinstance(v, bytes) else ('%d' % v[2] if v[0] == 'int' else 'callback%d' % v[1] if v[0] == 'fn' else 'string %d' % v[2] if v[1] == 's' else 'block(%s, 0x%x)' % ('zeros' if v[1] == 'z' else 'world', v[2]))
            out.append('mem={%s}' % ', '.join('%s+0x%x: %s' % (('&' if k[0] == 'obj' else '') + k[1], k[2], fv(v)) for k, v in sorted(W['mem'].items(), key=lambda kv: (len(kv[0][1]), kv[0]))))
        return ' '.join(out)

    # ---- one run
    def plant_all(self, side, k, W, bufs):
        c = side.cpu; seed = W['seed']; img = side.img
        g = c.sym('__stack_chk_guard')
        if g is not None: c.mem.w32(g, GUARD, force=True)
        if self.cow:                                        # (counted strings: every string of the world has {length, capacity, reference count} in front - the same address is a C string and a std::string)
            strs = [c.inbuf('s%d' % i, struct.pack('<III', len(w), len(w), 0) + w.encode('latin1') + bytes(24)) + 12 for i, w in enumerate(self.pool)]
        else: strs = [c.inbuf('s%d' % i, w.encode('latin1') + bytes(24)) for i, w in enumerate(self.pool)]
        blob = c.inbuf('blob', b'', 256); c.mem.wr(blob, struct.pack('<I', blob) * 64)
        side.bytew = self.bytew
        self.env = (strs, blob, img.callbacks)
        if seed:
            for nm in sorted(self.objs[k]):
                lo, sz = self.objs[k][nm]; kn = re.sub(r'\.\d+$', '', nm); rng = random.Random(hval(seed, kn)); n = min(sz, self.osize.get(kn, sz), 0x20000) // 4
                if not n: continue
                data = fillblock(rng, n, strs, blob, img.callbacks, side.bytew)
                sec = img.sec_at(lo)
                if sec is None or sec[0].startswith(('.bss', '.sbss', '.tbss', 'COMMON')):
                    if hval(seed, 'initial', kn) % 3 == 0: continue        # (an object without initial values: zero - the state at program start - in every third world)
                else:
                    # an object with initial values (a table, a default): in every second world it is what the file says - a difference
                    # between the tables of the two builds must show - and in the others the words that hold an address of the file stay
                    if hval(seed, 'initial', kn) % 2 == 0: continue
                    cur = c.mem.rd(lo, 4 * n); ws = struct.unpack('<%dI' % n, cur); lo_, hi_ = img.lo, img.end
                    if any(lo_ <= w < hi_ for w in ws):
                        nw = list(struct.unpack('<%dI' % n, data))
                        for q, w in enumerate(ws):
                            if lo_ <= w < hi_: nw[q] = w
                        data = struct.pack('<%dI' % n, *nw)
                c.mem.wr(lo, data)
        return strs, blob
    def value(self, side, t, W, key):
        c = side.cpu
        if t.startswith('s:'): return c.inbuf('p.' + key, t[2:].encode('latin1') + bytes(32))
        if t.startswith('&'):
            a = c.sym(t[1:])
            if a is None: raise Stop('limit', 'plant: no symbol %s' % t[1:])
            return a
        if t == 'blob': return self.env[1]
        try: return int(t, 0) & M32
        except ValueError: raise Stop('limit', 'plant: value %r' % t)
    def plant_mem(self, side, W, block=None):
        """What earlier worlds asked for (W['mem']: place -> value): a constant a comparison wanted at a place (bytes, see
        emulib.Lib.cmp), a pointer where a run faulted on a word of the world used as one (('ptr', fill, size): a new block of zeros
        'z' / words of the world 'w' named p:<place>, or a string of the world 's'; ('fn', k): a callback). Places inside such a block
        come after it. block: only the places inside the block of that name (one that was just made: what a call out returned)."""
        c = side.cpu; mem = W.get('mem')
        if not mem: return
        strs, blob, cbs = self.env
        for (kd, nm, off), val in sorted(mem.items(), key=lambda kv: (len(kv[0][1]), kv[0])):
            if block is not None and not (kd == 'in' and (nm == block or nm.startswith('p:' + block + '+') or ('p:' + block + '+') in nm)): continue
            n_ = len(val) if isinstance(val, bytes) else val[1] if val[0] == 'int' else 4
            if kd == 'in':
                b = next(((lo, n) for nme, lo, n in reversed(c.inbufs) if nme == nm), None)
                a = b[0] + off if (b is not None and off + n_ <= b[1]) else None
            else:                                           # (an object the function refers to - else one whose symbol is exactly this name: a static local of another function may share the bare name)
                a = self.oaddr[0 if side is self.O else 1].get(nm)
                if a is None:
                    if not hasattr(side, 'onames'): side.onames = {n3 for a3, z3, n3 in side.img.objs}
                    if nm in side.onames: a = side.img.find_obj(nm)
                if a is None and nm in side.img.extdata: a = side.img.extdata[nm]
                g = c.mem.region(a + off) if a is not None else None
                a = a + off if (g is not None and not g.ro and c.mem.region(a + off + n_ - 1) is g) else None
            if a is None: continue
            if isinstance(val, bytes): c.mem.wr(a, val)
            elif val[0] == 'int': c.mem.wr(a, val[2].to_bytes(val[1], 'little'))
            elif val[0] == 'fn': c.mem.w32(a, cbs[val[1] % len(cbs)])
            elif val[1] == 's': c.mem.w32(a, strs[val[2] % len(strs)])
            elif c.ip + val[2] + 0x40000 <= c.inr.hi:       # (never so many blocks that the arguments of the next call would not fit)
                pn = 'p:%s%s+%x' % ('&' if kd == 'obj' else '', nm, off)
                c.mem.w32(a, c.inbuf(pn, bytes(val[2]) if val[1] == 'z' else fillblock(random.Random(hval(W['seed'], pn)), val[2] // 4, strs, blob, cbs, side.bytew)))

    def apply_plants(self, side, W, bufs):
        c = side.cpu
        self.plant_mem(side, W)
        for n, p in enumerate(self.plants):
            m = re.fullmatch(r'arg(\d+)', p['name'])
            if p['name'] == 'ctx': base = next((b for b in bufs if b), None)
            elif m: base = bufs[int(m.group(1))] if int(m.group(1)) < len(bufs) else None
            else: base = c.sym(p['name'])
            if base is None:
                if m or p['name'] == 'ctx': raise Stop('limit', 'plant: %s is no block argument' % p['name'])
                continue                                                         # an object this build does not have
            vs = p['values']; t = vs[hval(W['seed'], 'plant', n) % len(vs)] if W['seed'] else vs[0]
            v = self.value(side, t, W, '%d' % n)
            for q in range(p['count']):
                c.mem.wr((base & ~1 if p['size'] == 0 else base) + p['off'] + p['stride'] * q, (v & ((1 << (8 * p['size'])) - 1)).to_bytes(p['size'], 'little'), force=True)
    def build_args(self, side, W):
        """The arguments of the world in the memory of one build -> (core words, VFP values, addresses of the block arguments)."""
        c = side.cpu; hard = side.img.hard; words = []; fargs = []; bufs = []; free = 0xffff; strs, blob, cbs = self.env
        def block(name, n, seed):
            if seed: data = fillblock(random.Random(hval(seed, name)), n // 4, strs, blob, cbs, side.bytew)
            else: data = bytes(n)
            return data
        def selfptrs(data, i, base):                        # an object whose pointer members lead back into itself (every second word, at random)
            rng = random.Random(hval(W['seed'], 'self', i)); n_ = len(data) // 4; data = bytearray(data)
            for q in rng.sample(range(n_), n_ // 2): struct.pack_into('<I', data, 4 * q, base + 4 * rng.randrange(0, min(n_, 64)))
            return bytes(data)
        for i, ((k, v), x) in enumerate(zip(self.specs, W['a'])):
            b = None
            if k == 'int': words.append(v)
            elif k == '?': words.append(x)
            elif k == 'null': words.append(0)
            elif k in ('s', 'S'): b = c.inbuf('arg%d' % i, (v if k == 's' else x).encode('latin1') + bytes(64)); words.append(b)
            elif k == 'cs':                                 # {pointer to the characters}; in front of them {length, capacity, reference count}
                t = x.encode('latin1'); rp = c.inbuf('arg%d.rep' % i, struct.pack('<III', len(t), len(t), 0) + t + bytes(16))
                b = c.inbuf('arg%d' % i, struct.pack('<I', rp + 12) + bytes(12)); words.append(b)
            elif k == 'b': b = c.inbuf('arg%d' % i, bytes(v or 256)); words.append(b)
            elif k == 'B': b = c.inbuf('arg%d' % i, x + bytes(64)); words.append(b)
            elif k in ('ctx', 'this'):
                sz_ = v or (self.thissize if k == 'this' else self.opts['ctx']); data = block('arg%d' % i, sz_, W['seed'])
                if W['seed'] and hval(W['seed'], 'shape', i) % 4 == 0: data = selfptrs(data, i, c.ip)      # one world in four (c.ip: where the block is about to be put)
                b = c.inbuf('arg%d' % i, data); words.append(b)
                if k == 'this' and self.vt:                 # the object of a class with virtual functions: its first word is the table (a virtual call is then a call of the method by name)
                    c.mem.w32(b, side.img.find_obj(self.vt) + 8)
            elif k == 'v':                                  # passed by value: kept as a block until the plants and the hook have run, then spread over the argument words
                data = block('arg%d' % i, v or self.opts['struct'], W['seed']); b = c.inbuf('arg%d' % i, data); words.append(('v', b, len(data) & ~3))
            elif k in ('f', 'g'):
                a = c.sym(v); words.append(a if a is not None else 0)
            elif k in ('d', 'D', 'F'):
                val = v if k == 'd' else x
                if hard:
                    if k == 'F':
                        j = next((j for j in range(16) if free >> j & 1), 0); free &= ~(1 << j); fargs.append((j, emu.f2u(val)))
                    else:
                        j = next((j for j in range(0, 16, 2) if (free >> j & 3) == 3), 0); free &= ~(3 << j); q = emu.d2u(val); fargs += [(j, q & M32), (j + 1, q >> 32)]
                elif k == 'F': words.append(emu.f2u(val))
                else:
                    if len(words) & 1: words.append(c.J)
                    q = emu.d2u(val); words += [q & M32, q >> 32]
            elif k == 'Q':
                if len(words) & 1: words.append(c.J)
                words += [x & M32, (x >> 32) & M32]
            elif k == 'a':
                if x[0] == 'i': words.append(x[1])
                elif x[0] == 's': b = c.inbuf('arg%d' % i, x[1].encode('latin1') + bytes(64)); words.append(b)
                else: b = c.inbuf('arg%d' % i, block('arg%d' % i, 0x400, W['seed'] or 1)); words.append(b)
            elif k == 'argc': words.append(len(W['a'][i + 1]))
            elif k == 'argv':
                x = x if x is not None else []
                ps = [c.inbuf('argv%d' % j, s.encode('latin1') + bytes(64)) for j, s in enumerate(x)]
                b = c.inbuf('argv', b''.join(struct.pack('<I', p) for p in ps) + bytes(16)); words.append(b)
            bufs.append(b)
        return words, fargs, bufs

    def run(self, k, W, junk=0, trace=False):
        """Function of build k (0 original, 1 rebuild) in world W -> dict(status, ev, cov, seen, cmps, steps)."""
        side = (self.O, self.R)[k]; sym = (self.osym, self.rsym)[k]; c = side.cpu; opts = self.opts; hk = self.hook
        c.reset(junk); lib = None; st = None
        try:
            self.plant_all(side, k, W, None)
            words, fargs, bufs = self.build_args(side, W)
            self.apply_plants(side, W, bufs)
            c.bufs = bufs
            if hk.get('setup'): hk['setup'](c, W)
            ws = []
            for x in words:
                if isinstance(x, tuple): ws += list(struct.unpack('<%dI' % (x[2] // 4), c.mem.rd(x[1], x[2])))
                else: ws.append(x)
            words = ws; calls = [(words, fargs)]
            if hk.get('args'):                              # one call, or a list of calls made one after the other in the same world
                r = hk['args'](c, W)
                if r is not None:
                    rs = r if (isinstance(r, list) and r and isinstance(r[0], (list, dict))) else [r]
                    calls = [(list(x.get('args', words)), [(2 * i + h, (emu.d2u(v) >> (32 * h)) & M32) for i, v in enumerate(x.get('fargs', ())) for h in (0, 1)] or fargs) if isinstance(x, dict) else (list(x), fargs) for x in rs]
            if hk and k == 0 and junk == 0 and not trace:
                try: self.hooked = (W, self.show_calls(c, calls))
                except (Stop, struct.error, KeyError, IndexError, ValueError, TypeError): self.hooked = None
            rets = dict(opts.get('returns') or {})
            if hk.get('rets'): rets.update(hk['rets'](c, W) or {})
            lib = emulib.Lib(c, self.sigs, W, self.conf, strict=bool(opts.get('strict')), rets=rets, models=opts.get('models') or ())
            lib.guard = GUARD if c.sym('__stack_chk_guard') is not None else None
            lib.ints = self.ints; lib.wordpool = self.words; lib.resfix = self.resfix; lib.alien = self.spans[1 - k]
            lib.onblock = (lambda name, side=side, W=W: self.plant_mem(side, W, name)) if W.get('mem') else None
            c.follow = set(opts.get('follow') or ())
            cov = set(); steps = 0
            c.deadline = time.time() + max(5.0, opts['steps'] / 20000.0)       # (a run that crawls - large library copies, deep followed callees - is cut like one out of steps)
            for n, (ws, fa) in enumerate(calls):
                entry = c.start(sym, ws, fa)
                if n == 0: lib.mark = len(c.mem.j)
                c.steps = 0; st = c.run(entry, lib, opts['steps'], trace=trace); cov |= c.cov; steps += c.steps
                if st != 'ok': break
                if n + 1 < len(calls): lib.flush(); lib.ev.append(('ret', tuple(self.retval(c, lib))))
            c.cov = cov; c.steps = steps
        except Stop as e: st = e.kind + (': ' + e.detail if e.detail else '')
        except (struct.error, KeyError, IndexError, ValueError, TypeError, OverflowError, UnicodeError) as e:
            st = 'unhandled: %s in a library model (%s)' % (type(e).__name__, str(e)[:60])
        ev = list(lib.ev) if lib is not None else []
        kind = st.split(':')[0]; want = None
        if lib is not None and lib.reswant is not None and not trace and junk == 0: want = ('res', lib.reswant, 'str')      # (a string model was handed a number as a string)
        elif kind == 'fault' and lib is not None and c.pc and not trace and junk == 0:    # a word of the world used as a pointer? The world is run once more, traced
            want = self.run(k, W, junk, trace=True)['want']
        elif trace:                                         # ... and where the pointer came from is where a later world gets a good one
            og = None
            if kind == 'fault' and lib is not None and c.pc:
                try: og = c.origin(st)
                except (Stop, KeyError, IndexError, TypeError): og = None
            if og is not None and og[0] == 'mem':
                rw = lib.resw.get(og[1]); loc = lib.place(og[1]) if rw is None else None
                if loc is not None and loc[0] == 'obj' and SKIPOBJ.match(loc[1]): loc = None
                if rw is not None: want = ('res', rw, 'str' if og[3] in (-4, -12) else 'ptr')      # a member of a class result a callee stored a word to
                elif loc is not None: want = ('mem', loc, og[2])
            elif og is not None and lib.seen: want = ('ret', lib.seen[-1], og[2])
            ic = []                                         # the places of the world whose value the function compared with a constant (or with another value)
            for ad, size, delta, x, imm in (c.icmp if lib is not None else ()):
                loc = lib.place(ad)
                if loc is not None and not (loc[0] == 'obj' and SKIPOBJ.match(loc[1])): ic.append((loc, size, delta, x, imm & M32))
            return dict(want=want, icmp=ic)
        if lib is not None and kind not in CUT:
            lib.flush(); ev = list(lib.ev)
            if hk.get('observe'):
                for x in hk['observe'](c, W) or (): ev.append(('obs', str(x)))
            if st == 'ok': ev.append(('ret', tuple(self.retval(c, lib))))
        ev.append(('end', st if kind not in CUT else kind))
        nf = 0                                              # free(NULL) / delete of a null pointer does nothing: no event (a compiler may leave the call out on
        if not opts.get('strict'):                          # that way, a source may test the pointer first) - counted, so that the result can say it
            kept = [e for e in ev if not (e[0] == 'call' and family(e[1]) in NULLFREE and e[2] and e[2][0][0] == 0)]
            nf = len(ev) - len(kept); ev = kept
        return dict(status=st, free0=nf, nomode=list(lib.nomode) if lib is not None else [], stopcall=lib.stopcall if (lib is not None and kind == 'fault') else None, ev=ev, cov=set(c.cov), seen=list(lib.seen) if lib else [], cmps=list(lib.cmps) if lib else [], steps=c.steps, bools=sorted(lib.boolseen) if lib else [], fills=bool(lib and lib.fills),
                    cmpw=[x for x in lib.cmpw if not (x[0][0] == 'obj' and SKIPOBJ.match(x[0][1]))] if lib else [], want=want, at=c.stopinfo() if (kind in CUT and c.pc) else None)
    def retval(self, c, lib):
        rk = self.rk; r = c.r; hard = c.img.hard
        if rk == 'v': return []
        if rk == 'x': return [lib.item('p', r[0]), lib.item('p', r[1])]
        if rk == 'd': return [(repr(c.dget(0) if hard else emu.u2d(r[0] | r[1] << 32)), None)]
        if rk == 'f': return [(repr(emu.u2f(c.s[0] if hard else r[0])), None)]
        return [lib.item('p', r[0])]

def callsites(S):
    """Direct calls of the file by target: {address of the callee: [(return address, thumb)]} - bl / blx found in the bytes of every function."""
    if getattr(S, 'calls', None) is not None: return S.calls
    img = S.img; mem = S.cpu.mem; out = {}
    for nm, (a, sz, T) in img.funcs.items():
        if not sz or sz > 0x40000: continue
        try: data = mem.rd(a, sz)
        except Stop: continue
        if T:
            for o in range(0, sz - 3, 2):
                hi = data[o] | data[o + 1] << 8
                if hi & 0xf800 != 0xf000: continue
                lo = data[o + 2] | data[o + 3] << 8
                if lo & 0xc000 != 0xc000: continue
                s_ = (hi >> 10) & 1; j1 = (lo >> 13) & 1; j2 = (lo >> 11) & 1
                off = (s_ << 24) | ((~(j1 ^ s_) & 1) << 23) | ((~(j2 ^ s_) & 1) << 22) | ((hi & 0x3ff) << 12) | ((lo & 0x7ff) << 1); off -= (1 << 25) if s_ else 0
                p = a + o + 4; t = (p + off) if lo & 0x1000 else ((p & ~3) + off) & ~3
                out.setdefault(t & M32, []).append((a + o + 4, 1))
        else:
            for o in range(0, sz - 3, 4):
                w = struct.unpack_from('<I', data, o)[0]
                if (w >> 25) & 7 != 5: continue
                if w >> 28 == 15: h = (w >> 24) & 1
                elif w >> 24 & 1: h = 0
                else: continue
                off = (w & 0xffffff) << 2; off -= (1 << 26) if off & (1 << 25) else 0
                out.setdefault((a + o + 8 + off + 2 * h) & M32, []).append((a + o + 4, 0))
    S.calls = out; return out

def callers_read(S, sym, sigs=None):
    """Where function sym returns its value, by what its callers in the file do after the call: 'd' / 'f' when one reads d0 / s0 first
    (hard float), 'x' when one reads r1, 'v' when every caller writes r0 before reading it, else 'w' (r0; also when it is only called
    through pointers)."""
    A = emu.A; img = S.img; cs = callsites(S).get(img.funcs[sym][0], ()); md = S.cpu.md; mem = S.cpu.mem
    if not cs: return 'w'
    R0, R1 = A.ARM_REG_R0, A.ARM_REG_R1; D0, S0, S1 = A.ARM_REG_D0, A.ARM_REG_S0, A.ARM_REG_S1
    def nwords(name):
        if not name: return None
        from . import lint
        cb = lint.cbase(emulib.canon(name)); n = lint.ARGWORDS.get(cb, lint.ARGWORDS2.get(cb))
        if n is None and sigs is not None and sigs.lint():
            try: w = lint._argwords(sigs.lint(), name)
            except Exception: w = None
            n = w[0] if w else None
        return n
    used0 = 0; dead0 = 0; r1 = fd = fs = False
    for ra, T in cs[:40]:
        g = mem.region(ra)
        if g is None: continue
        data = mem.rd(ra, min(48, g.hi - ra))
        st = {}                                              # register -> 'r' read first / 'w' written first
        for x in md[T].disasm(data, ra):
            try: rr, rw = x.regs_access()
            except Exception: break
            nm = x.insn_name()
            if nm in ('bl', 'blx') and x.operands and x.operands[0].type == A.ARM_OP_IMM:           # handed on to the next call as its first argument words?
                n = nwords(img.names.get(x.operands[0].imm & ~1))
                for k, q in enumerate((R0, R1)):
                    if n is not None and n > k: st.setdefault(q, 'r')
            if nm in ('bl', 'blx', 'b', 'bx', 'cbz', 'cbnz', 'tbb', 'tbh', 'pop', 'it') or A.ARM_REG_PC in rw: break
            cond = x.cc not in (0, 15)
            for q in rr: st.setdefault(q, 'r')
            if not cond:
                for q in rw: st.setdefault(q, 'w')
        if st.get(R0) == 'r': used0 += 1
        elif st.get(R0) == 'w': dead0 += 1
        r1 |= st.get(R1) == 'r'
        if img.hard: fd |= st.get(D0) == 'r'; fs |= st.get(S0) == 'r' and st.get(D0) != 'r'
    if fd: return 'd'
    if fs: return 'f'
    if r1 and used0: return 'x'
    if dead0 and not used0 and dead0 == len(cs[:40]): return 'v'
    return 'w'

# ================================================================ comparing two runs
_LAYOUT = [None]                                         # address -> are the two files of the comparison under way laid out alike in front of it (compare_function)
_APART = [False]                                         # the two files of the comparison under way are laid out far apart: a relocatable object against a linked file (compare_function)
_LIT = re.compile(r'^(&[^"]*)?"(.*)"$', re.S)
def same_item(p, q):
    if p[0] == q[0] or p[0] == '-' or q[0] == '-': return True
    if isinstance(p[0], str) and isinstance(q[0], str) and p[0][-1:] == '"' and q[0][-1:] == '"':      # a string literal the linker merged into a named object of one build
        m, n = _LIT.match(p[0]), _LIT.match(q[0])
        if m and n:
            a, b = m.group(2), n.group(2); ia, ib = a[:1] == '\u2026', b[:1] == '\u2026'; a = a[1:] if ia else a; b = b[1:] if ib else b      # ('…': inside a constant, see emulib.Norm.nv)
            if a == b and (not m.group(1) or not n.group(1)): return True
            # two string constants, each at its start: two values, also when both builds have them at the same address (a changed text in
            # a rebuild of the same layout). A number that merely falls on text - inside a constant, on an empty one - is judged below
            # ... unless the two files are not laid out alike there (the bytes in front of the address differ): then the number is no
            # pointer to `the same` constant - a stored pixel, a length, a word of the world that falls on the start of some text in
            # each file - and is judged as the number it is (below)
            if a != b and a and b and not ia and not ib and not m.group(1) and not n.group(1):
                if not (isinstance(p[1], int) and p[1] == q[1] and _LAYOUT[0] is not None and not _LAYOUT[0](p[1])): return False
    # the same text behind the same kind of pointer, with a number in it named on one side only (digits that are an address in one file
    # and none in the other: a .o against a linked file)
    tp = p[1] if isinstance(p[1], str) else (p[0] if (isinstance(p[0], str) and p[0][-1:] == '"') else None)
    tq = q[1] if isinstance(q[1], str) else (q[0] if (isinstance(q[0], str) and q[0][-1:] == '"') else None)
    if tp is not None and tp == tq and (isinstance(p[1], str) or isinstance(q[1], str)): return True
    # the same number read in two ways: a constant (bytes of a string, a size) that falls on an address of one build - not for an address
    # of the stack / heap / input blocks, which is the same in both builds while what it points to (shown with it) is not
    return p[1] is not None and p[1] == q[1] and not (isinstance(p[1], int) and emu.INBUF0 <= p[1] < emu.STACK_TOP + emu.ARGAREA)
def _items(a, b):
    """Two item lists of the same length -> None same / 'undef' the first difference has junk on one side / 'diff'."""
    for p, q in zip(a, b):
        if not same_item(p, q): return 'undef' if ('undef' in (p[0], q[0]) or (_wild(p[0]) and _wild(q[0]))) else 'diff'
    return None
def _wild(n):
    """Is a normalised value bytes that are neither a named object nor text: read-only data without a symbol shown by its bytes, a
    'string' with bytes no text has? When both builds have such a value and they differ, a world value (an index beyond a table, an
    integer used as a pointer) made both read what happens to lie there."""
    return isinstance(n, str) and (n[:3] == 'ro:' or any((ord(ch) > 126 and ch != '\u2026') or (ord(ch) < 32 and ch not in '\t\n\r') for ch in n))      # ('…' is the mark of emulib.Norm - inside a constant, text that runs into junk -, no byte of the text)
def ev_cmp(x, y):
    """None when two events agree, else 'diff' / 'arity' (the difference is in a later argument word of a call whose count is not known) /
    'undef' (one build passes, stores or returns a value nothing wrote where the other has a value)."""
    if x[0] != y[0]: return 'diff'
    t = x[0]
    if t == 'call':
        if x[1] != y[1]: return 'diff'
        if x[4] != y[4]: return None                                                    # another clone of the callee: it takes other arguments
        a, b = x[2], y[2]
        if x[3] or y[3]:                                    # argument count not known: the first word counts, later words may be left-overs
            n = min(len(a), len(b)); c = min(n, max(int(x[3]), int(y[3]), 2 if x[1] == 'indirect' else 1))      # (a call through a pointer: its target, then the first word; k: the first k words - emulib.SOFTARGS)
            k = _items(a[:c], b[:c]) if n else None
            if k: return k
            return None if _items(a[c:n], b[c:n]) is None else 'arity'
        return _items(a, b) if len(a) == len(b) else 'diff'
    if t == 'mem':
        a, b = x[1], y[1]
        if len(a) != len(b): return 'diff'
        if any(p[0] != q[0] for p, q in zip(a, b)):
            # the places have other names. Between a .o and a linked file no object lies at the same address, so one number that both
            # builds store to is no pointer to an object: a word of the world used as an address, which lands inside some large
            # object of each file (`&buffer+509191296` here, `&buffer+510791732` there). Such stores are paired by their address
            # and compared by what is stored - names of the file on both sides only; the stack, the heap and the blocks of the world
            # are at the same addresses in both builds and keep their names. Two linked files, or two objects, are laid out too much
            # alike for this: there an index that is off by the shift of an object would read as the same address.
            if not (_APART[0] and len(x) > 2 and len(y) > 2): return 'diff'
            da, db = dict(zip(x[2], a)), dict(zip(y[2], b))
            if len(da) != len(a) or len(db) != len(b) or set(da) != set(db): return 'diff'
            ks = sorted(da)
            if any(da[k][0] != db[k][0] and not (str(da[k][0])[:1] == '&' and str(db[k][0])[:1] == '&') for k in ks): return 'diff'
            return _items([da[k][1:] for k in ks], [db[k][1:] for k in ks])
        return _items([p[1:] for p in a], [q[1:] for q in b])
    if t == 'ret': return _items(x[1], y[1]) if len(x[1]) == len(y[1]) else 'diff'
    if t == 'out': return None if (x[1] == y[1] and (x[2] == y[2] or x[3] == y[3])) else ('undef' if (x[1] == y[1] and _wild(x[2]) and _wild(y[2])) else 'diff')       # (the text with its addresses named, or as it is)
    return None if x[1:] == y[1:] else 'diff'
def is_cut(t): return t['status'].split(':')[0] in CUT
STOPCMP = ('mem', 'out', 'str', 'jump')                  # classes of a call a fault ended a run in whose arguments are compared (see sync_stops)
def sync_stops(a, b):
    """Two runs of one world that both ended with a fault inside the same call - a library function the model executes (memcpy with
    a bad pointer, a size no block has) or a call through a pointer that is no function: that call becomes the last event of both in
    front of 'end', with its arguments, and is compared like every call out. Such a call is no event otherwise (what a modelled
    function computes and writes shows in what follows it) - here nothing follows. Only where the order of the calls is the order of
    the source: a function that writes memory or a stream, a call through a pointer. Two calls of a function that only reads
    (strlen, strtod) may be made in either order by code that behaves the same, so a run that ends in one of them is compared with
    its peer by the kind of stop only (stop_sig). Nothing is added when one of the runs went on or stopped elsewhere."""
    x, y = a.get('stopcall'), b.get('stopcall')
    if not x or not y or x[0] != y[0] or x[0] not in STOPCMP or x[1][1] != y[1][1] or a.get('synced') or b.get('synced'): return False
    for t, s in ((a, x), (b, y)):
        if not t['ev'] or t['ev'][-1][0] != 'end': return False
    for t, s in ((a, x), (b, y)): t['ev'] = t['ev'][:-1] + [s[1], t['ev'][-1]]; t['synced'] = True
    return True
def stop_sig(t):
    """What the stop of a cut run is compared by when both builds stopped: the kind, the reason without its numbers, the call it came in
    and the last call out before it (by family), the number of events up to it. Not the place: the two builds have other code."""
    at = t.get('at') or {}
    return (re.sub(r'\+?0x[0-9a-f]+|\+\d+', 'N', t['status'])[:70], family(at['incall']) if at.get('incall') else None, family(at['last'][0]) if at.get('last') else None, len(t['ev']))
def same_stop(a, b):
    """Are the stops of two cut runs alike: stop_sig, and - when both ended inside a modelled call (one that only reads: the others are
    events, see sync_stops) - the arguments of that call, compared like those of every call (junk on one side is no value)."""
    if stop_sig(a) != stop_sig(b): return False
    x, y = a.get('stopcall'), b.get('stopcall')
    if not x or not y: return not x and not y
    return ev_cmp(x[1], y[1]) in (None, 'undef')
def compare(a, b, info=None):
    """Two runs -> ('same' | 'cut' | 'differ' | 'uninit' | 'arity', index of the first event that differs or None).
    An event in which one build has a value nothing wrote (or both show bytes that are neither an object nor text) does not end the
    comparison: the events behind it are compared too, and a difference there is 'differ' at its index - 'uninit' is the answer only
    when nothing else differs. info (a dict) receives 'undef': the index of the first such event, or None."""
    ea, eb = a['ev'], b['ev']; soft = None; un = None
    if info is not None: info['undef'] = None
    for i in range(min(len(ea), len(eb))):
        k = ev_cmp(ea[i], eb[i])
        if k is None: continue
        if (ea[i][0] == 'end' and is_cut(a)) or (eb[i][0] == 'end' and is_cut(b)): return un or soft or ('cut', i)
        if k == 'arity':
            soft = soft or ('arity', i); continue
        if k == 'undef':
            if un is None:
                un = ('uninit', i)
                if info is not None: info['undef'] = i
            continue
        return 'differ', i
    if un: return un
    if soft: return soft
    if is_cut(a) or is_cut(b): return 'cut', None
    return 'same', None

def diff_sig(x, y):
    """What two events that differ differ in - without whatever else they carry: the callee and the argument words that differ, the
    stored words that differ, the kinds of two events of different kinds. A difference is behaviour when it is there again, the same,
    with another junk pattern; the rest of the two events may change with the pattern (a path built from a buffer nothing filled is
    text up to other bytes) without making the difference one of junk."""
    if x[0] != y[0]: return (x[0], x[1] if x[0] == 'call' else None, y[0], y[1] if y[0] == 'call' else None)
    t = x[0]
    if t == 'call':
        if x[1] != y[1] or len(x[2]) != len(y[2]): return ('call', x[1], y[1], len(x[2]), len(y[2]))
        return ('call', x[1], tuple((k, p[0], q[0]) for k, (p, q) in enumerate(zip(x[2], y[2])) if not same_item(p, q)))
    if t == 'ret':
        if len(x[1]) != len(y[1]): return ('ret', len(x[1]), len(y[1]))
        return ('ret', tuple((k, p[0], q[0]) for k, (p, q) in enumerate(zip(x[1], y[1])) if not same_item(p, q)))
    if t == 'mem':
        if len(x[1]) != len(y[1]) or any(p[0] != q[0] for p, q in zip(x[1], y[1])): return ('mem', tuple(p[0] for p in x[1]), tuple(q[0] for q in y[1]))
        return ('mem', tuple((p[0], p[1], q[1]) for p, q in zip(x[1], y[1]) if not same_item(p[1:], q[1:])))
    return (repr(x), repr(y))

def fmt_stop(status, at, name):
    """Where a cut run stopped, as text: ' at <function>+0x<offset>' (the function under test: just '+0x<offset>'), ' in the call of X'
    when the stop came while a call out was being answered, ', last call X' otherwise, and for a run out of steps the stretch of the
    function the last instructions ran in (' in the loop +0x.. to +0x..')."""
    if not at: return ''
    w = lambda fn, off: ('+0x%x' % off) if fn in (name, norm_name(name)) else '%s+0x%x' % (fn, off)
    if status.startswith('steps') and at['loop']:
        lo, hi = at['loop']; t = (' in the loop %s to %s' % (w(*lo), w(*hi) if hi[0] != lo[0] else '+0x%x' % hi[1])) if lo != hi else ' in the loop at %s' % w(*lo)
    else: t = ' at %s' % w(at['func'], at['off'])
    if at['incall']: t += ' in the call of %s' % canon(at['incall'])
    elif at['last']: t += ', last call %s' % canon(at['last'][0])
    return t
def fmt_item(p): return str(p[0]) if not isinstance(p[0], int) else ('%d' % p[0] if -4096 < p[0] < 0x10000 else '0x%x' % p[0])
def fmt_event(e):
    t = e[0]
    if t == 'call': return 'call %s(%s)%s' % (e[1], ', '.join(fmt_item(p) for p in e[2]), ('  [argument count not known]' if int(e[3]) < 2 else '  [words after the first %d may be left-overs]' % e[3]) if e[3] else '')
    if t == 'out': return 'out %s %s' % (e[1], json.dumps(e[2]))
    if t == 'mem': return 'mem ' + ', '.join('%s=%s' % (a, fmt_item((v, r))) for a, v, r in e[1][:12]) + (' ... (%d words)' % len(e[1]) if len(e[1]) > 12 else '')
    if t == 'ret': return 'return ' + (', '.join(fmt_item(p) for p in e[1]) or '(nothing)')
    if t == 'obs': return 'observe ' + e[1]
    return 'end ' + str(e[1])

# ================================================================ one function pair
_SIDES = {}
def side(path, opts, peer=None):
    """The file in an emulator (kept for the next function of the same file). peer: the image of the linked file a .o is compared
    with (emu.Image)."""
    key = (path, os.path.getmtime(path), opts['stack'], opts['heap'], peer.path if peer is not None else None)
    if key not in _SIDES:
        if len(_SIDES) >= 4: _SIDES.clear()
        _SIDES[key] = Side(path, opts, peer)
    return _SIDES[key]
def sides(orig, rebuilt, opts):
    """The two files of a comparison. A .o against a linked file is read with that file as its peer (emu.Image), whichever of the two
    it is; two files of one kind are read each by itself."""
    orel, rrel = emu.is_rel(orig), emu.is_rel(rebuilt)
    if orel and not rrel:
        R = side(rebuilt, opts); return side(orig, opts, R.img), R
    O = side(orig, opts)
    return O, side(rebuilt, opts, O.img if (rrel and not orel) else None)
_SIGS = {}
def sigs_for(path, hard, opts):
    key = (path, json.dumps(opts.get('lib') or {}, sort_keys=True, default=str), tuple(opts.get('protos') or ()), tuple(opts.get('bool_sources') or ()))
    if key not in _SIGS:
        pr = {}; bl = {}
        for f in list(opts.get('protos') or ()) + [f for f in (opts.get('bool_sources') or ()) if f not in (opts.get('protos') or ())]:
            try: text = open(f, errors='replace').read()
            except OSError: continue
            if f in (opts.get('protos') or ()): pr.update(emulib.parse_protos(text))
            emulib.bool_results(text, bl)
        _SIGS[key] = emulib.Sigs(path, hard, opts.get('lib') or {}, pr); _SIGS[key].bools = bl
    return _SIGS[key]
def load_hook(path, params=None):
    """The functions of a hook file. The file is run with the global HOOK: a dict with 'func' (symbol of the function under test),
    'name' (its source name), 'target' (the build unit or None) and the entries of hook_args ([[exec.func]] hook_args = {...},
    --hook-arg KEY=VALUE) - so one file can serve several functions or editions. A top-level `HOOK_FOR = [...]` of the file names the
    functions it is for when it is given with --hook and no names (hook_funcs; read from the text, not from the run)."""
    if not path: return {}
    g = {'__file__': path, '__name__': 'recoder_exec_hook', 'HOOK': dict(params or {})}
    exec(compile(open(path).read(), path, 'exec'), g)
    return {k: g[k] for k in ('setup', 'args', 'rets', 'observe') if callable(g.get(k))}

def run_inits(S, sigs, opts):
    """Functions to run before every world (static initialisers): their effects become the state a world starts from."""
    if getattr(S, 'inited', None) == tuple(opts.get('init') or ()): return []
    notes = []; c = S.cpu; c.reset(0)
    for nm in opts.get('init') or ():
        f = S.img.find(nm)
        if not f: notes.append('init: no function %s in %s' % (nm, os.path.basename(S.path))); continue
        lib = emulib.Lib(c, sigs, dict(seed=0, ret=0, plan={}), opts.get('lib') or {}, models=opts.get('models') or ()); lib.quiet = True
        try: st = c.run(c.start(f[0], []), lib, 4000000)
        except Stop as e: st = e.kind + ': ' + e.detail
        if st != 'ok': notes.append('init: %s ended with %s' % (nm, st))
        c.steps = 0
    c.commit(); S.inited = tuple(opts.get('init') or ()); return notes

def compare_function(orig, rebuilt, osym, rsym, opts):
    """Run one function pair -> result dict (see the contract of `recoder exec`)."""
    t0 = time.time(); res = dict(func=osym, rebuilt=rsym, name=(src_names(osym) or (norm_name(osym),))[-1], worlds=0, same=0, differ=0, uninit=0, cut=0, arity=0, status={}, cov=None,
                                 first=None, examples=[], notes=[], error=None, orig_file=orig, rebuilt_file=rebuilt, ignored={},
                                 both_stopped=dict(worlds=0, same=0, other=0, examples=[]))
    try:
        O, R = sides(orig, rebuilt, opts)
        if osym not in O.img.funcs or rsym not in R.img.funcs: raise ValueError('no function %s in %s' % ((osym, os.path.basename(orig)) if osym not in O.img.funcs else (rsym, os.path.basename(rebuilt))))
        if O.img.hard != R.img.hard: res['notes'].append('the two files use different float ABIs (original %s, rebuilt %s)' % tuple('hard' if x.img.hard else 'soft' for x in (O, R)))
        sg = sigs_for(orig, O.img.hard, opts)
        if sg.sretfn is None: sg.sretfn = O.result_layout
        res['notes'] += run_inits(O, sg, opts) + run_inits(R, sg, opts) + O.img.notes[:3] + R.img.notes[:3]
        X = Runner(O, R, osym, rsym, sg, opts, load_hook(opts.get('hook'), dict(opts.get('hook_args') or {}, func=osym, name=res['name'], target=opts.get('target'))))
    except (ValueError, RuntimeError, OSError, KeyError) as e:
        res['error'] = '%s: %s' % (type(e).__name__, e); res['sec'] = round(time.time() - t0, 2); return res
    def alike(v, mo=O.cpu.mem, mr=R.cpu.mem):
        try: return mo.rd(v - 24, 24) == mr.rd(v - 24, 24)
        except Stop: return True
    _LAYOUT[0] = alike; _APART[0] = bool(O.img.rel) != bool(R.img.rel)
    res['args'] = '%s  (from: %s)' % (fmt_specs(X.specs) or '(none)', X.specsrc); res['abi'] = '%s, %s float' % ('Thumb' if O.img.funcs[osym][2] else 'ARM', 'hard' if O.img.hard else 'soft')
    res['ret'] = {'w': 'r0', 'x': 'r0:r1', 'd': 'd0' if O.img.hard else 'r0:r1 (double)', 'f': 's0' if O.img.hard else 'r0 (float)', 'v': 'none'}.get(X.rk, X.rk)
    rnd = random.Random(opts['seed']); cov = [set(), set()]; corpus = []; sigseen = {}; opens = {}; stops = {}; cuts = {}; others = {}; W = X.first(); n = 0; nslow = 0; bools = set()
    N = opts['worlds']; tmax = opts.get('time') or 0
    pending = []; asked = set(); cw = []; tried = {}; gained = {}
    while n < N and not (tmax and n >= 8 and time.time() - t0 > tmax):
        if n and pending: W = pending.pop()
        elif n:                                             # (a world that ran to its end is bred four times as often as one that was cut: what follows a fault is mostly the same fault)
            W = X.draw(rnd, corpus[rnd.randrange(len(corpus))][2] if corpus else ()) if (not corpus or rnd.random() < 0.15 or n < min(16, N // 8)) else X.mutate(rnd, *rnd.choices(corpus, weights=cw)[0])
        n += 1
        a = X.run(0, W); b = X.run(1, W); sync_stops(a, b)
        for nm_ in (a.get('bools') or []) + (b.get('bools') or []): bools.add(nm_)
        if a.get('free0', 0) != b.get('free0', 0): res['ignored']['free(NULL) one side'] = res['ignored'].get('free(NULL) one side', 0) + abs(a.get('free0', 0) - b.get('free0', 0))
        nm = sum(1 for p_, q_ in zip(a.get('nomode') or (), b.get('nomode') or ()) if not same_item(p_, q_))      # (counted where the two builds have other words there)
        if nm: res['ignored'][OPEN_MODE] = res['ignored'].get(OPEN_MODE, 0) + nm
        new = (a['cov'] - cov[0]) or (b['cov'] - cov[1])
        if W.get('rep') and not any(is_cut(t) and t.get('at') and (t['at']['func'], t['at']['off']) == W['rep'][0] for t in (a, b)):      # the repair got this world past the place of the fault
            gained[W['rep'][0]] = gained.get(W['rep'][0], 0) + 1
            if W['rep'][3] is not None: X.proven.add(W['rep'][3])
        slow = a['status'] == 'steps' or b['status'] == 'steps'; nslow += slow
        if new and not (slow and nslow > 12):               # (worlds that run into the step limit cost the most and show the least: only the first few are bred)
            cov[0] |= a['cov']; cov[1] |= b['cov']
            dic = []
            for x, y in a['cmps'] + b['cmps']:
                for s in (x, y):
                    if 0 < len(s) < 40 and emulib._printable(s): dic.append(s.decode('latin1'))
            corpus.append((W, sorted(set(a['seen']) | set(b['seen'])), list(dict.fromkeys(dic))[:60], list(dict.fromkeys(a['cmpw'] + b['cmpw']))[:80]))
            whole = not (is_cut(a) or is_cut(b)); cw.append(1.0 if whole else 0.25)
            if not slow: X.probe(W)
            if len(corpus) > 400: q_ = rnd.randrange(len(corpus) // 2); corpus.pop(q_); cw.pop(q_)
        inf = {}; cls, at = compare(a, b, inf)
        if cls in ('differ', 'arity'):
            # is it there with another junk pattern too - at the same place, the same difference (diff_sig: what the two events differ
            # in; the rest of them may hold junk in both builds alike - a buffer a failed read left unwritten, text that runs into
            # bytes nothing wrote)? A difference behind an event with junk on one side has to be there with every pattern: what follows
            # such an event may be a consequence of the junk.
            sg = diff_sig(a['ev'][at], b['ev'][at])
            for jk in ((1, 2) if (cls == 'differ' and inf.get('undef') is not None) else (1,)):
                a1 = X.run(0, W, jk); b1 = X.run(1, W, jk); sync_stops(a1, b1); cls1, at1 = compare(a1, b1)
                if cls1 not in ('differ', 'arity') or at1 != at or diff_sig(a1['ev'][at], b1['ev'][at]) != sg: cls = 'uninit'; break
            if cls == 'uninit' and inf.get('undef') is not None: at = inf['undef']
        for t in (a, b):                                    # a run that faulted on a word of the world used as a pointer: the same world with a pointer there comes next
            if not t.get('want'): continue
            # ... unless that leads nowhere: the fault stays at the same instruction (a loop over a range the world gave: every
            # element would need its own pointer), or the world already is the twelfth of such a line
            site = (t['at']['func'], t['at']['off']) if t.get('at') else None; ps, pn, depth = (W.get('rep') or (None, 0, 0))[:3]
            pn = pn + 1 if site == ps else 1
            if pn > 3 or depth >= 12: continue
            if tried.get(site, 0) >= 8 and 4 * gained.get(site, 0) < tried[site]: continue      # eight worlds and more repaired at this place and under a quarter of them got past it: no more
            tried[site] = tried.get(site, 0) + 1
            for c_ in X.repair(W, t['want']):
                c_['rep'] = (site, pn, depth + 1, t['want'][1] if t['want'][0] != 'res' else None)
                k_ = repr(sorted(c_['mem'].items(), key=repr)) + repr(sorted(c_['plan'].items())) + repr((c_['seed'], c_['a'], c_.get('fix')))
                if k_ not in asked and len(pending) < 64: asked.add(k_); pending.append(c_)
        st = a['status'].split(':')[0]; res['status'][st] = res['status'].get(st, 0) + 1
        res[cls] += 1
        if cls == 'cut' and is_cut(a) and is_cut(b):         # both builds stopped: counted apart, and by whether the two stops are alike
            bs = res['both_stopped']; bs['worlds'] += 1
            if same_stop(a, b): bs['same'] += 1
            else:
                bs['other'] += 1; ko = (stop_sig(a), stop_sig(b))      # (one example per pair of kinds: the first world, with the arguments of the call it stopped in)
                q = others.get(ko)
                if q is None:
                    tx = [re.sub(r'0x[0-9a-f]+', 'N', t['status'])[:70] + fmt_stop(t['status'], t.get('at'), osym) + ((' - ' + fmt_event(t['stopcall'][1])) if t.get('stopcall') else '') for t in (a, b)]
                    q = others[ko] = dict(original=tx[0], rebuilt=tx[1], events=[len(a['ev']), len(b['ev'])], n=0, world=n - 1, input=X.describe(W)[:400])
                q['n'] += 1
        if cls == 'cut':
            for t, who in ((a, 'original'), (b, 'rebuild')):
                if is_cut(t):
                    k = re.sub(r'0x[0-9a-f]+', 'N', t['status'])[:70]; sa = t.get('at'); wh = fmt_stop(t['status'], sa, osym)
                    stops[k + wh] = stops.get(k + wh, 0) + 1
                    q = cuts.get((k, wh, who))
                    if q is None:
                        q = cuts[(k, wh, who)] = dict(reason=k, build=who, n=0, world=n - 1, input=X.describe(W)[:400], status=t['status'][:200])
                        if sa: q.update(func=sa['func'], offset=sa['off'], in_call=sa['incall'], last_call=sa['last'][0] if sa['last'] else None,
                                        last_call_return=sa['last'][1] if sa['last'] else None, loop=[list(sa['loop'][0]), list(sa['loop'][1])] if sa['loop'] else None)
                    q['n'] += 1
        if cls in ('differ', 'arity', 'uninit'):
            ea, eb = a['ev'], b['ev']; i = at if at is not None else 0
            key = (cls, fmt_event(ea[i]) if i < len(ea) else '', fmt_event(eb[i]) if i < len(eb) else '')
            sigseen[key] = sigseen.get(key, 0) + 1
            if cls == 'arity' and i < len(ea): opens[ea[i][1]] = opens.get(ea[i][1], 0) + 1
            if sigseen[key] == 1 and (cls == 'differ' or len(res['examples']) < 2):
                ex = dict(kind=cls, world=n - 1, input=X.describe(W), at=i, fills=a['fills'] or b['fills'],
                          before=[fmt_event(e) for e in ea[max(0, i - 2):i]], orig=[fmt_event(e) for e in ea[i:i + 3]], rebuilt=[fmt_event(e) for e in eb[i:i + 3]])
                if opts.get('trace'): ex['trace'] = dict(orig=[fmt_event(e) for e in ea], rebuilt=[fmt_event(e) for e in eb])
                if cls == 'differ' and res['first'] is None:
                    res['first'] = ex
                    for me, other, S_, who in ((ea, eb, O, 'original'), (eb, ea, R, 'rebuild')):          # a call of a function of the file that the other build never makes: inlined there?
                        if i < len(me) and me[i][0] == 'call' and not any(e[0] == 'call' and e[1] == me[i][1] for e in other):
                            c_ = [n_ for n_ in S_.img.funcs if S_.img.funcs[n_][1] and canon(n_) == me[i][1] and n_ not in S_.img.ext]
                            if c_: res['notes'].append('the %s calls %s where the other build makes no such call: if that build has it inlined, run again with --follow %s' % (who, me[i][1], norm_name(c_[0])))
                if len(res['examples']) < max(opts.get('show') or 0, 1) + 2: res['examples'].append(ex)
    if opts.get('trace') and res['first'] is None and n:
        a = X.run(0, X.first()); b = X.run(1, X.first()); res['trace'] = dict(orig=[fmt_event(e) for e in a['ev']], rebuilt=[fmt_event(e) for e in b['ev']])
    res['worlds'] = n; res['distinct'] = sum(1 for k in sigseen if k[0] == 'differ'); res['stops'] = dict(sorted(stops.items(), key=lambda kv: -kv[1])[:6])
    res['cuts'] = sorted(cuts.values(), key=lambda q: -q['n'])[:12]; res['both_stopped']['examples'] = sorted(others.values(), key=lambda q: -q['n'])[:6]
    f0 = O.img.funcs[osym][0]; miss = sorted(X.own[0] - cov[0]); rg = []
    for x in miss:
        if rg and x - rg[-1][1] <= 4: rg[-1][1] = x
        else: rg.append([x, x])
    res['uncovered'] = ['+0x%x' % (p_ - f0) if p_ == q_ else '+0x%x-0x%x' % (p_ - f0, q_ - f0) for p_, q_ in rg][:60]
    try:                                                      # the instructions no world reached, of both builds, as offsets from the start of the function: what `apply-patch --exec` holds the instructions an edit changes against
        ur = {}
        for k_, S_, sy in (('orig', O, osym), ('rebuilt', R, rsym)):
            b0 = S_.img.funcs[sy][0]; g = []
            for x in sorted(X.own[k_ == 'rebuilt'] - cov[k_ == 'rebuilt']):
                if g and x - g[-1][1] <= 4: g[-1][1] = x
                else: g.append([x, x])
            ur[k_] = [[p_ - b0, q_ - b0] for p_, q_ in g][:2000]
        res['unreached'] = ur
    except Exception: pass
    res['cov'] = dict(orig=[len(cov[0] & X.own[0]), X.total[0]], rebuilt=[len(cov[1] & X.own[1]), X.total[1]]); res['open_calls'] = dict(sorted(opens.items(), key=lambda kv: -kv[1])[:8])
    if bools: res['bool_calls'] = sorted(bools)           # (the calls out answered with 0 / 1 only: their callee is declared to return bool)
    wk = int(opts.get('weak') or 0)                         # under this share of the instructions reached, 'no difference' says little
    res['weak_below'] = wk; res['weak'] = bool(not res['differ'] and min(100 * res['cov'][k_][0] // max(res['cov'][k_][1], 1) for k_ in ('orig', 'rebuilt')) < wk)
    res['sec'] = round(time.time() - t0, 2)
    res['asked'] = N
    if tmax and n < N:                                    # (the only bound that ends a run before its worlds: seconds per function - no bound of the coverage, of the cut worlds or of the corpus does)
        res['limit'] = dict(kind='time', sec=tmax, worlds=n, asked=N)
        res['notes'].append('stopped after %d of %d worlds: the time limit of %d s per function was reached (--time S or `time` of [exec]; 0 = no limit)' % (n, N, tmax))
    return res

def api_options(**kw):
    """Options for compare_function when it is called from Python: the defaults, then kw (args = specification text; lib = the
    library settings of [exec]: nargs, format, values, strings, alloc, noreturn, nofill, pure, stub, dump)."""
    o = dict(DEFAULTS, lib={}, protos=[], mem=0)
    if 'args' in kw: o['specs'] = parse_specs(kw.pop('args'))
    o.update(kw); return o

def _job(j):
    orig, rebuilt, osym, rsym, opts = j
    try:
        import resource
        lim = int(opts.get('mem') or 0)
        if lim:                                             # (the address space of the two files comes on top: a large .bss is mapped, not used)
            lim = (lim << 20) + sum(image_size(p) for p in (orig, rebuilt)) + 2 * max(0, int(opts.get('heap') or 0) - DEFAULTS['heap'])
            resource.setrlimit(resource.RLIMIT_AS, (lim, lim))
    except Exception: pass
    try: return compare_function(orig, rebuilt, osym, rsym, opts)
    except MemoryError: return dict(func=osym, rebuilt=rsym, name=norm_name(osym), worlds=0, same=0, differ=0, uninit=0, cut=0, arity=0, error='memory limit of %s MB reached' % opts.get('mem'), notes=[], examples=[], first=None, cov=None, status={})
    except Exception as e:
        import traceback
        return dict(func=osym, rebuilt=rsym, name=norm_name(osym), worlds=0, same=0, differ=0, uninit=0, cut=0, arity=0, error='%s: %s (%s)' % (type(e).__name__, e, traceback.format_exc().strip().split('\n')[-3].strip()[:120]), notes=[], examples=[], first=None, cov=None, status={})

def image_size(path):
    """Bytes of address space the segments (sections of a .o) of an ELF file take."""
    try:
        from elftools.elf.elffile import ELFFile
        with open(path, 'rb') as f:
            e = ELFFile(f)
            return sum(s['p_memsz'] for s in e.iter_segments() if s['p_type'] == 'PT_LOAD') or sum(x['sh_size'] for x in e.iter_sections() if x['sh_flags'] & 2)
    except Exception: return 0

def default_jobs(n):
    """Processes to run side by side: half the CPUs, one per 1.5 GB of free memory, at most 8 (MAXJOBS when asked for more)."""
    cpus = os.cpu_count() or 2; mem = None
    try:
        for l in open('/proc/meminfo'):
            if l.startswith('MemAvailable:'): mem = int(l.split()[1]) // 1024
    except OSError: pass
    j = max(1, min(8, cpus // 2, (mem // 1536) if mem else 8))
    return max(1, min(j, n))

def run_jobs(jobs, J=0, progress=None):
    J = default_jobs(len(jobs)) if not J else max(1, min(J, MAXJOBS, len(jobs)))
    if not jobs: return [], 1
    import multiprocessing as mp
    from concurrent.futures import ProcessPoolExecutor
    out = [None] * len(jobs)
    with ProcessPoolExecutor(max_workers=J, mp_context=mp.get_context('fork')) as ex:
        futs = {ex.submit(_job, j): k for k, j in enumerate(jobs)}
        from concurrent.futures import as_completed
        for f in as_completed(futs):
            k = futs[f]
            try: out[k] = f.result()
            except Exception as e: out[k] = dict(func=jobs[k][2], rebuilt=jobs[k][3], name=norm_name(jobs[k][2]), worlds=0, same=0, differ=0, uninit=0, cut=0, arity=0, error='worker died: %r' % (e,), notes=[], examples=[], first=None, cov=None, status={})
            if progress: progress(out[k])
    return out, J

# ================================================================ pairing and the command
def pair(O, R, name):
    """A function name -> [(original symbol, rebuilt symbol | None)]: every clone of the function in the original that is called on its
    own (the .part / .cold pieces run with their function), with the rebuilt symbol of the same name and clone kinds."""
    os_ = [s for s in O.find(name) if 'part' not in clone_of(s) and '.cold' not in s] or O.find(name)
    out = []
    for s in os_:
        if s in R.funcs and R.funcs[s][1]: out.append((s, s)); continue
        c = [r for r in R.funcs if R.funcs[r][1] and norm_name(r) == norm_name(s) and clone_of(r) == clone_of(s)]
        c.sort(key=lambda r: (len(r), r))
        out.append((s, c[0] if c else None))
    return out

def fmt_result(r, show=2, v=False):
    L = []
    if r.get('error'): return ['%-40s not run: %s' % (r['name'][:40], r['error'])]
    cv = r['cov']; pc = lambda x: '%d/%d (%d%%)' % (x[0], x[1], 100 * x[0] // max(x[1], 1))
    verdict = 'DIFFERS' if r['differ'] else ('no difference' if r['same'] else 'not compared')
    lim = r.get('limit') or {}
    L.append('%-40s %-13s worlds %d%s: same %d, differ %d, uninit %d, cut %d, arity %d   coverage original %s rebuilt %s%s   %.1fs' % (
        r['name'][:40], verdict, r['worlds'], ' of %d (time limit %d s)' % (lim['asked'], lim['sec']) if lim else '', r['same'], r['differ'], r['uninit'], r['cut'], r['arity'], pc(cv['orig']), pc(cv['rebuilt']), '  WEAK' if r.get('weak') else '', r.get('sec', 0)))
    if r.get('ignored'): L.append('    ignored: ' + ', '.join('%s \u00d7%d' % kv for kv in sorted(r['ignored'].items())) + '   (%s; --strict compares it)' % '; '.join(IGNORED.get(k_, k_) for k_ in sorted(r['ignored'])))
    if v: L.append('    %s -> %s   arguments: %s   returns: %s   %s' % (r['func'], r['rebuilt'], r.get('args'), r.get('ret'), r.get('abi')))
    dv = r.get('driver') or {}
    if v and (dv.get('entries') or dv.get('hook')):
        L.append('    driver: %d [[exec.func]] entr%s%s' % (dv.get('entries') or 0, 'y' if dv.get('entries') == 1 else 'ies', (', hook %s (%s%s)' % (
            os.path.basename(dv['hook']), dv.get('hook_from'), ', in place of the registered %s' % os.path.basename(dv['replaced']) if dv.get('replaced') else '')) if dv.get('hook') else ''))
    k = 0
    for ex in r['examples']:
        if ex['kind'] != 'differ' and r['differ']: continue
        if k >= show: break
        k += 1
        L.append('    %s in world %d (%s)%s' % ({'differ': 'difference', 'uninit': 'uninitialised read', 'arity': 'argument count not known'}[ex['kind']], ex['world'], ex['input'][:300],
                                                 '  [a planned write through a pointer argument is involved]' if ex.get('fills') else ''))
        for l in ex['before'][-1:]: L.append('          %s' % l[:300])
        for l in ex['orig'][:2]: L.append('        - original: %s' % l[:300])
        for l in ex['rebuilt'][:2]: L.append('        + rebuilt:  %s' % l[:300])
        if ex.get('trace'):
            for s_ in ('orig', 'rebuilt'):
                L.append('      trace of the %s:' % ('original' if s_ == 'orig' else 'rebuild'))
                for l in ex['trace'][s_]: L.append('          %s' % l[:400])
    if r.get('trace'):
        for s_ in ('orig', 'rebuilt'):
            L.append('      trace of the %s (first world):' % ('original' if s_ == 'orig' else 'rebuild'))
            for l in r['trace'][s_]: L.append('          %s' % l[:400])
    if r['differ'] and r.get('distinct', 0) > k: L.append('    %d distinct difference(s) in all' % r['distinct'])
    bs = r.get('both_stopped') or {}
    if bs.get('worlds'):
        L.append('    both stopped: in %d of the %d cut world(s) the original and the rebuild both stopped early - %d with the same kind of stop%s   (compared up to the stop; not the stores after the last call out)' % (
            bs['worlds'], r['cut'], bs['same'], (', %d with another' % bs['other']) if bs.get('other') else ''))
        for q in (bs.get('examples') or [])[:show if not v else 6]:
            L.append('      another stop x%d, first in world %d (%s)' % (q['n'], q['world'], q['input'][:200]))
            L.append('        - original: %s   [%d event(s)]' % (q['original'][:260], q['events'][0])); L.append('        + rebuilt:  %s   [%d event(s)]' % (q['rebuilt'][:260], q['events'][1]))
    if r['cut'] and (v or not r['same'] or r.get('weak')):
        L.append('    cut: ' + '; '.join('%s x%d' % kv for kv in r.get('stops', {}).items()))
        if v:
            for q in r.get('cuts', [])[:4]: L.append('      %s%s x%d, first in world %d of the %s (%s)' % (q['reason'], fmt_stop(q['status'], dict(func=q['func'], off=q['offset'], incall=q['in_call'], last=(q['last_call'], q['last_call_return']) if q['last_call'] else None, loop=q['loop']) if 'func' in q else None, r['func']), q['n'], q['world'], q['build'], q['input'][:200]))
    if r.get('weak'): L.append('    weak: the worlds reached under %d%% of the instructions - no difference found says little here; see the cut reasons and the ranges not reached (-v), then a better driver (--args, --plant, --returns, --stop-at, a hook)' % r.get('weak_below', 30))
    if v and r.get('uncovered'): L.append('    not reached in the original: ' + ' '.join(r['uncovered'][:40]))
    if v and r.get('bool_calls'): L.append('    bool results: %s answered with 0 / 1 only (declared to return bool in the sources or the debug information; `[exec] bool_returns = false` / --no-bool-returns: any value)' % ', '.join(r['bool_calls'][:8]) + (' ...' if len(r['bool_calls']) > 8 else ''))
    if r.get('open_calls'): L.append('    argument count not known for: ' + ', '.join('%s (%d)' % kv for kv in r['open_calls'].items()) + '  - set nargs / protos in [exec]')
    for n in r.get('notes', []): L.append('    note: ' + n)
    return L

def options(cfg, a, target=None, unit=None):
    """The options of a run: defaults, then [exec] of the configuration, then the [[exec.func]] entries (resolved per function later),
    then the command line. target: the directory of the build unit (the {target} of `protos`); unit: its name - the sources of the
    target of that name are read for functions declared to return bool."""
    o = dict(DEFAULTS); ex = dict((cfg.raw.get('exec') or {}) if cfg is not None else {})
    S = (lambda v: cfg_subst(cfg, v)) if cfg is not None else (lambda v: v)
    funcs = [S(dict(f)) for f in ex.pop('func', [])]
    o['registered'] = len(funcs)
    if getattr(a, 'no_registered', False): funcs = []     # --no-registered: the run is driven by the command line alone ([exec] itself stays)
    ex = S(ex)
    for k in ('worlds', 'steps', 'time', 'seed', 'ctx', 'struct', 'stack', 'heap', 'events', 'mem', 'weak'):
        if k in ex: o[k] = int(ex[k])
    pr = []
    import glob
    for g in ex.get('protos') or ():                      # ({target}: the directory of the build unit)
        if '{target}' in g and not target: continue
        g = g.replace('{target}', target or '')
        pr += sorted(glob.glob(g if os.path.isabs(g) else os.path.join(cfg.project, g), recursive=True))
    o['protos'] = pr
    # where the result type bool of a callee is read from (emulib.bool_results): the prototypes, the files of `bool_protos`, and the
    # sources of the build unit itself - a declaration `bool f();` at the head of a source file is no header of `protos`
    bs = []
    for g in ex.get('bool_protos') or ():
        if '{target}' in g and not target: continue
        g = g.replace('{target}', target or '')
        bs += sorted(glob.glob(g if os.path.isabs(g) else os.path.join(cfg.project, g), recursive=True))
    if unit or target:
        try:
            from . import core
            tn = next((x for x in (unit, target) if x in core.TARGETS), None)
            if tn: bs += sorted(os.path.join(core.srcroot(tn), f) for f, _ in core.src_files(tn))
        except Exception: pass
    o['bool_sources'] = list(dict.fromkeys(pr + bs))
    o['lib'] = {k: ex[k] for k in ('nargs', 'format', 'values', 'strings', 'alloc', 'noreturn', 'nofill', 'pure', 'stub', 'events', 'stop_at', 'bool_returns') if k in ex}
    if getattr(a, 'no_bool_returns', False): o['lib']['bool_returns'] = False
    o['words'] = list(ex.get('words') or ()); o['models'] = list(ex.get('models') or ()); o['funcs'] = funcs
    cli = {}
    for k, v in (('worlds', a.worlds), ('steps', a.steps), ('time', a.time), ('seed', a.seed), ('show', a.show), ('mem', a.mem)):
        if v is not None:
            o[k] = v
            if k in ('worlds', 'steps', 'time'): cli[k] = v
    o.setdefault('mem', 2048)
    if getattr(a, 'heap', None): o['heap'] = size_arg(a.heap)
    o['strict'] = bool(a.strict); o['trace'] = bool(a.trace)
    if a.args is not None: cli['args'] = a.args
    if a.cmdform: cli['args'] = 'argc argv ctx'
    if a.follow: cli['follow'] = [x for x in a.follow.split(',') if x]
    if a.init: cli['init'] = [x for x in a.init.split(',') if x]
    if a.plant: cli['plant'] = list(a.plant)
    if a.ret: cli['ret'] = a.ret
    hooks = hook_specs(a.hook)
    if hooks:
        o['hooks'] = hooks                                # [(patterns | None, file)] - main() says which functions a file without patterns is for (hook_rules)
        if hooks[-1][0] is None: cli['hook'] = hooks[-1][1]      # (options used without main(): the file is the hook of the function the options are made for)
    if a.model: cli['models'] = [x for m in a.model for x in m.split(',') if x]
    if a.returns: cli['returns'] = dict(_kv(t) for t in a.returns)
    if a.nargs: cli['nargs'] = {t.split('=')[0]: int(t.split('=')[1], 0) for t in a.nargs}
    if a.dump: cli['dump'] = list(a.dump)
    if getattr(a, 'stop_at', None): cli['stop_at'] = list(a.stop_at)
    if getattr(a, 'hook_arg', None): cli['hook_args'] = dict(t.split('=', 1) if '=' in t else (t, '1') for t in a.hook_arg)
    o['cli'] = cli
    return o

def size_arg(t):
    """A size given on the command line: bytes, with k / M / G for the binary multiples ('64M', '0x4000000')."""
    m = re.fullmatch(r'(0[xX][0-9a-fA-F]+|\d+)\s*([kKmMgG]?)[bB]?', str(t).strip())
    if not m: raise SystemExit('exec: size %r is not a number of bytes (with k, M or G)' % (t,))
    return int(m.group(1), 0) << {'': 0, 'k': 10, 'm': 20, 'g': 30}[m.group(2).lower()]

def _kv(t):
    k, _, v = t.partition('=')
    vs = [int(x, 0) for x in v.split('/')]
    return k, (vs if len(vs) > 1 else vs[0])
def cfg_subst(cfg, v):
    from . import config
    return config._subst(v, cfg.vars)

def func_options(o, target, sym):
    """Options for one function: the [[exec.func]] entries that match it (match = symbol or source name patterns, target = target
    patterns; later entries win), then the command line."""
    r = {k: v for k, v in o.items() if k not in ('funcs', 'cli')}; r['lib'] = {k: (dict(v) if isinstance(v, dict) else list(v) if isinstance(v, list) else v) for k, v in o['lib'].items()}
    names = (sym, norm_name(sym)) + tuple(src_names(sym))
    def take(d, base):
        for k, v in d.items():
            if k in ('match', 'target'): continue
            if k == 'args': r['specs'] = parse_specs(v)
            elif k in ('follow', 'init', 'plant', 'models', 'words'): r[k] = list(r.get(k) or ()) + [x for x in (v if isinstance(v, list) else [v])]
            elif k in ('returns', 'hook_args'): r[k] = dict(r.get(k) or {}, **v)
            elif k in ('nargs', 'format', 'values', 'strings', 'alloc'): r['lib'][k] = dict(r['lib'].get(k) or {}, **v)
            elif k in ('noreturn', 'nofill', 'pure', 'stub', 'stop_at'): r['lib'][k] = list(r['lib'].get(k) or ()) + list([v] if isinstance(v, str) else v)
            elif k == 'dump':
                d_ = dict(r['lib'].get('dump') or {})
                for t in v:
                    nm, ai, ln = t.split(':'); d_.setdefault(nm, []).append((int(ai), int(ln, 0)))
                r['lib']['dump'] = d_
            elif k == 'hook': r['hook'] = v if os.path.isabs(v) or not base else os.path.join(base, v)
            elif k in ('worlds', 'steps', 'time', 'ctx', 'struct'): r[k] = int(v)
            else: r[k] = v
    r['target'] = target; used = 0
    for f in o['funcs']:
        if f.get('target') and not any(fnmatch.fnmatch(target or '', p) for p in ([f['target']] if isinstance(f['target'], str) else f['target'])): continue
        if f.get('match') and not any(fnmatch.fnmatch(n, p) for n in names for p in ([f['match']] if isinstance(f['match'], str) else f['match'])): continue
        take(f, o.get('base')); used += 1
    reg = r.get('hook'); cli = o['cli']; mine = None
    if o.get('hook_rules') is not None:                   # --hook: laid over the functions it is for; every other function keeps its registered driver
        cli = {k: v for k, v in cli.items() if k != 'hook'}
        for pats, path in o['hook_rules']:
            if any(fnmatch.fnmatch(n, p) for n in names for p in pats): mine = path
    take(cli, None)
    if mine is not None: r['hook'] = mine
    r['driver'] = dict(entries=used, hook=r.get('hook'), hook_from=None if not r.get('hook') else ('registered' if (r['hook'] == reg and mine is None and 'hook' not in cli) else 'command line'),
                       replaced=reg if (reg and r.get('hook') != reg) else None)
    return r

def hook_specs(specs):
    """--hook values -> [(name patterns | None, file)]. `FILE`: a hook for the functions the file names itself (HOOK_FOR = [...]) or, without
    that, for the functions named on the command line; `NAME[,NAME...]=FILE`: for the functions of those names (symbol or source
    name, shell patterns; `*` = every function that is run). A text that is a file as it stands is a file, whatever it holds."""
    out = []
    for t in ([specs] if isinstance(specs, str) else list(specs or ())):
        if '=' in t and not os.path.isfile(t):
            names, _, path = t.partition('=')
            pats = [x for x in names.split(',') if x]
            if not pats or not path: raise SystemExit('exec: --hook %s: write NAME[,NAME...]=FILE (or FILE alone)' % t)
            out.append((pats, path))
        else: out.append((None, t))
    return out

def hook_funcs(path):
    """The functions a hook file says it is for: its top-level `HOOK_FOR = [...]` (names or shell patterns, a list / tuple of string
    constants or one string) - read from the text of the file, which is not run for it. None when the file does not say."""
    import ast
    try: tree = ast.parse(open(path).read(), path)
    except (OSError, SyntaxError, ValueError): return None
    for n in tree.body:
        if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'HOOK_FOR' for t in n.targets):
            try: v = ast.literal_eval(n.value)
            except (ValueError, SyntaxError): return None
            v = [v] if isinstance(v, str) else v
            return [x for x in v if isinstance(x, str)] if isinstance(v, (list, tuple, set, frozenset)) else None
    return None

def hook_rules(hooks, named, everything=False):
    """The hooks of the command line -> [(name patterns, file)], later entries win. A file given without names is for the functions it
    names itself (hook_funcs), else for the functions named on the command line (named), else - only when the registered drivers are
    off (everything) - for every function that is run. Else it is refused: laid over every function of a unit, the hook of one
    function replaced the registered hook of every other one and chose their arguments."""
    out = []
    for pats, path in hooks:
        if not os.path.isfile(path): raise SystemExit('exec: --hook %s: no such file' % path)
        if pats is None:
            pats = hook_funcs(path)
            if pats is None: pats = ['*'] if (named or everything) else None      # (functions named: every function of the run is one of them)
            if pats is None:
                raise SystemExit('exec: --hook %s: which functions is it for? No function is named on the command line and the file does not say (HOOK_FOR = [...]).\n'
                                 '  --hook NAME[,NAME...]=%s   the hook for those functions, every other function keeps its registered driver ([[exec.func]])\n'
                                 '  --hook \'*=%s\'   the hook for every function that is run (in place of their registered hooks)\n'
                                 '  --no-registered   the run without the [[exec.func]] entries: the hook is then for every function' % (path, os.path.basename(path), os.path.basename(path)))
        out.append((list(pats), path))
    return out

def unit_of(status, orig):
    """The build unit of the configuration whose original the file orig is (the same file, or a copy with the same bytes), or None."""
    try: st = os.stat(orig)
    except OSError: return None
    ps = [(name, status.EB + '/' + pr[0]) for name, t in status.BYNAME.items() for pr in t['prod']]
    for name, p in ps:
        try:
            if os.path.samefile(p, orig): return name
        except OSError: continue
    for name, p in ps:
        try:
            if os.path.getsize(p) == st.st_size and open(p, 'rb').read() == open(orig, 'rb').read(): return name
        except OSError: continue
    return None

def drivers(o, jobs, target, how, noreg, origname):
    """What drives the functions of a run, said before it: whether the drivers registered in the configuration ([[exec.func]]) are in
    use and for which unit, and which functions a hook of the command line is laid over. -> dict(target, by (unit | original | --target |
    None), registered (entries in the configuration), off (--no-registered), used (functions an entry matched), functions, hooks
    [{file, names[] (the patterns it is for), funcs[] (the functions of the run it is laid over), replaced[] (registered hooks it stands in
    for)}], text (the lines), rows (the functions of the run))."""
    n = o.get('registered', 0); L = []; ds = [(j[2], j[4].get('driver') or {}) for j in jobs]
    used = sum(1 for _, d in ds if d.get('entries'))
    nm = lambda sym: (src_names(sym) or (norm_name(sym),))[-1]
    if n:
        if noreg: L.append('drivers: --no-registered - the %d [[exec.func]] entries of the configuration are not used' % n)
        elif how == 'unit': L.append('drivers: registered ([[exec.func]]) for %s - used for %d of %d function(s)' % (target, used, len(ds)))
        elif how == 'original': L.append('drivers: %s is the original of the build unit %s - its registered drivers ([[exec.func]]) are used, for %d of %d function(s) (--no-registered: without them)' % (origname, target, used, len(ds)))
        elif how == '--target': L.append('drivers: --target %s - its registered drivers ([[exec.func]]) are used, for %d of %d function(s)' % (target, used, len(ds)))
        else: L.append('drivers: %s is not the original of a build unit of the configuration - the [[exec.func]] entries registered for a unit are NOT used (name the unit: --target NAME)' % origname)
    hooks = []
    for pats, path in o.get('hook_rules') or ():
        fs = [(nm(s), d.get('replaced')) for s, d in ds if d.get('hook') == path and d.get('hook_from') == 'command line']
        hooks.append(dict(file=path, names=list(pats), funcs=[f for f, _ in fs], replaced=sorted({os.path.basename(x) for _, x in fs if x})))
        rest = len(ds) - len(fs)
        L.append('drivers: --hook %s for %s%s%s' % (os.path.basename(path), ('%d function(s): %s%s' % (len(fs), ', '.join(f for f, _ in fs[:6]), ' ...' if len(fs) > 6 else '')) if fs else 'NO function of this run (its names: %s)' % ', '.join(pats[:6]),
                 (' (in place of the registered %s)' % ', '.join(hooks[-1]['replaced'])) if hooks[-1]['replaced'] else '',
                 ('; the other %s %s' % ('one keeps its' if rest == 1 else '%d keep their' % rest, ('registered driver' if (n and not noreg and how) else 'default world') + ('' if rest == 1 else 's'))) if (fs and rest) else ''))
    return dict(target=target, by=how, registered=n, off=noreg, used=used, functions=len(ds), hooks=hooks, text=L, rows=[dict(name=nm(s_)) for s_, _ in ds])

def differing(orig, objs):
    """Names of the functions of .o files the comparer does not grade as a match."""
    from . import fcmp
    out = []
    for o in objs:
        try: r = fcmp.compare_obj(orig, o, None)
        except Exception: continue
        out += [x['name'] for x in r['funcs'] if x['grade'] in ('diff', 'align', 'renum')]
    return list(dict.fromkeys(out))

def main(a, out=print):
    """The command: -> result dict (printed as text unless --json)."""
    from . import config
    if not emu.HAVE: raise SystemExit('recoder exec needs the Python packages capstone and pyelftools (pip install "recoder[exec]")')
    cfg = config.get(required=False); status = None
    if cfg is not None: from . import status
    names = list(a.funcs); target = None; objs = []; how = None; unit = getattr(a, 'unit', None); named = list(a.funcs)
    if status is not None and a.target in status.BYNAME and not os.path.isfile(a.target):
        from . import lint
        if unit and unit != a.target: raise SystemExit('exec: --target %s names another build unit than %s (--target is for a run on files: recoder exec <original ELF> --rebuilt <file> --target <unit>)' % (unit, a.target))
        target = a.target; how = 'unit'; orig, objs, t = lint.target_objs(target, True if a.build else (False if a.no_build else None), log=out)
        rebuilt = a.rebuilt
        if not rebuilt:
            p = status.root_of(t) + '/' + t['prod'][0][1]
            rebuilt = p if os.path.isfile(p) else None
        if not names: names = differing(orig, objs)
    else:
        orig = a.target
        if not os.path.isfile(orig): raise SystemExit('exec: %s is neither a build unit of the configuration nor a file' % orig)
        rebuilt = a.rebuilt
        if not rebuilt and names and os.path.isfile(names[0]): rebuilt = names.pop(0)
        if not rebuilt: raise SystemExit('usage: recoder exec <build unit> [function...]   or   recoder exec <original ELF> <rebuilt ELF | .o> [function...]')
        named = list(names)
        # files, not a unit: the drivers registered for a unit ([[exec.func]] with target = ...) and its prototypes belong to the run when
        # the original is that of a unit - found by the file, or named with --target
        if unit:
            if status is None or unit not in status.BYNAME: raise SystemExit('exec: --target %s: no such build unit in the configuration%s' % (unit, '' if status is not None else ' (no configuration found)'))
            target = unit; how = '--target'
        elif status is not None:
            target = unit_of(status, orig); how = 'original' if target else None
    o = options(cfg, a, status.BYNAME[target]['dir'] if target else None, unit=target); o['base'] = cfg.project if cfg is not None else None
    noreg = bool(getattr(a, 'no_registered', False))
    if o.get('hooks'): o['hook_rules'] = hook_rules(o['hooks'], named, everything=noreg or not o['funcs'])
    O = emu.Image(orig); jobs = []; missing = []; seen = set()
    Rs = {}
    def rimg(p):
        if p not in Rs: Rs[p] = emu.Image(p)
        return Rs[p]
    cands = [rebuilt] if rebuilt else list(objs)
    if not cands: raise SystemExit('exec: %s has neither a linked product nor .o files in its build copy (build it: recoder status %s)' % (target, target))
    if not names:
        if len(cands) == 1 and rimg(cands[0]).rel: names = sorted(n for n, f in rimg(cands[0]).funcs.items() if f[1] and O.find(n))
        else: raise SystemExit('exec: name the functions to run (a linked rebuild has too many to run them all)')
    names = list(dict.fromkeys(norm_name(n) if ('part' in clone_of(n) or '.cold' in n) else n for n in names))       # a .part / .cold piece is run with its function, not alone
    for nm in names:
        found = False
        for p in cands:
            R = rimg(p)
            for osym, rsym in pair(O, R, nm):
                if rsym is None: continue
                found = True
                if (osym, rsym) not in seen: seen.add((osym, rsym)); jobs.append((orig, p, osym, rsym, func_options(o, target, osym)))
            if found: break
        if not found: missing.append(nm)
    drv = drivers(o, jobs, target, how, noreg, os.path.basename(orig))
    idle = [h for h in drv['hooks'] if not h['funcs']]
    if idle and jobs:                                     # a hook that is laid over nothing: said as an error, not found out from the coverage
        raise SystemExit('exec: --hook %s: none of the functions of this run is one of %s (run: %s%s)' % (
            os.path.basename(idle[0]['file']), ', '.join(idle[0]['names']), ', '.join(r_['name'] for r_ in drv['rows'][:8]), ' ...' if len(drv['rows']) > 8 else ''))
    del drv['rows']
    for l in drv.pop('text'): out(l)
    res, J = run_jobs(jobs, a.j or 0, progress=None)
    rows = []
    for r, j in zip(res, jobs):
        r['target'] = target or os.path.basename(orig); r['driver'] = j[4].get('driver'); rows.append(r)
        for l in fmt_result(r, o['show'], a.v): out(l)
    for nm in missing: out('%-40s not run: no such function in %s' % (nm[:40], 'the original' if not O.find(nm) else 'the rebuild'))
    nd = sum(1 for r in rows if r['differ']); ne = sum(1 for r in rows if r.get('error')) + len(missing); nc = sum(1 for r in rows if not r['differ'] and not r.get('error') and not r['same'])
    nw = sum(1 for r in rows if r.get('weak') and r['same'])
    out('%s: %d function(s) run with %d process(es): %d differ, %d without a difference%s, %d not compared (every world cut / set aside), %d not run' % (
        target or os.path.basename(orig), len(rows), J, nd, sum(1 for r in rows if not r['differ'] and not r.get('error') and r['same']),
        (' (%d of them weak: under %d%% of the instructions reached)' % (nw, o.get('weak') or 0)) if nw else '', nc, ne))
    return dict(target=target, original=orig, rebuilt=rebuilt or '(objects of the build copy)', jobs=J, funcs=rows, missing=missing, differ=nd, not_compared=nc, not_run=ne, weak=nw, drivers=drv,
                _exit=5 if nd else (1 if ne and not rows else 0), _orig=orig)
