"""lint - semantic comparison of functions (candidate behaviour differences). Even when the bytes of a function differ, does it 'do the same thing' as the original.

For each function the original (linked file) and the rebuild (.o or linked file) are lightly emulated (register value tracking, fixed
point per block), a set of facts is extracted on each side, and the sets are compared.
  str    content of referenced strings                  num    integer constants used (mov / movw+movt / literal pool / immediates, where the value is *used*)
  flt    vldr literals, vmov immediates                 call   call targets (clone suffix ignored) and counts, number of indirect calls
  glob   names of referenced globals / functions (+offset)     off    field offsets from a pointer (add #0x400 + [#5] is merged to 0x405)
  line   the __LINE__ argument of log functions (the argument position is found from statistics of the original)    arg    constant call arguments (function, position, value)
  ret    constant in r0 right before return             store  constants stored to fields / globals (target, value)
Path facts (the same calls and constants, another way between them). A call site is named by its target, and by target + constant
arguments (the __LINE__ argument left out); a block that stores the same small constant to FILL bytes or more (an inlined memset, an
aggregate initialisation) counts as a call of the pseudo target (fill)(value, bytes). On the block graph (cut at calls that do not return):
  follow  (X, E): after every X call an E call follows on every path out of the function (an endless loop leaves at its entry block) -
          e.g. the original skips a clean-up with `continue` where the rebuild always runs it
  path    the comparison that decides whether a call happens: (call, relation, constant) for a conditional branch (return, tail call,
          conditionally executed call) one outcome of which leads to the call on every path while the other can leave without it;
          pathv the same without a constant (register against register: only the class of the relation), or decided by a switch table
          A double-word compare (`cmp aH, bH ; cmpeq aL, bL` with an unsigned condition, `cmp aL, bL ; sbcs t, aH, bH` with ge / lt) is one
          comparison of 64-bit values (relations written `u< 1000` + "64-bit"): its constant is the two words together, and which way the
          branch goes is compared like for a single-word compare (`999 >= x` reads `x u< 1000`).
  flip    a path fact both sides have with the relation the other way round (`x u< 1000` decides the call in the original, `x u>= 1000` in
          the rebuild) and a constant that is no small number: the behaviour is reversed, whatever the layout
Register numbers, block placement, instruction order, literal-pool positions and the stack frame do not enter the result (stack-relative accesses are dropped).
Grades  A certain (strings, call targets, floats, global names, log lines)  B likely (large integer constants, call counts, constant arguments, global offsets,
          call always followed by, call condition reversed)
        C for reference (call conditions - comparisons that mean the same after an earlier test read differently -, small constants, field offsets,
          returns, stores, order of global stores, items only in an expanded body, addresses into the middle of a string - these also change with
          optimisation differences)
A function's own .part pieces are merged into the body; when a call target exists on one side only, is a user function, and traces of its
body are found on the other side, the body is expanded (an inlining difference) and the comparison repeated.
A value of the original (linked file) that may be an integer or an address is decided by looking at the rebuilt side (certain through relocations).
Where two such values are added (an anchor plus an offset that happens to lie in the address range of the code) the one in whose section the sum lies is the address.
A block whose predecessors are unknown (a landing pad of the unwinder) takes over r4-r11 only where the register holds one value in the whole function.
What is placed after a call that does not return (`bl __stack_chk_fail` behind the epilogue, a throw) is not reached from it: the state of such a tail does not flow on.
A section anchor names an object only where it is used with its offset (`.bss+0` put away in a stack slot and read back as base of `[rX, #4]` is the object at +4,
not the first object of the section - and an anchor behind the end of the data of a linked executable is no integer constant); the slots below every stack position
whose address the function takes are the compiler's own and keep their value across calls.

Usage: python -m recoder.lint <original ELF> <rebuilt .o|linked file> [function...] [-a (matching functions too)] [-v] [-d (print fact sets)]      module: lint_obj(), findings()"""
import os, re, sys, struct, collections
from . import fcmp
from .fcmp import u16, u32, sx, M32, norm
from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM, CS_MODE_THUMB
from capstone import arm_const as AC

VERSION = 6            # 2: stack arguments of stm sp,{...,lr}; per-edge state for a conditional-execution run followed by a conditional branch
                       # 3: path facts (call always followed by, call condition); stack arguments are the contiguous slots the function does not read back;
                       #    Thumb-2 word switch tables (adr + ldr.w pc) and the length of tbb / tbh tables
                       # 4: lr as a value register in compares / index operands; a block with unknown predecessors inherits a register only when
                       #    nothing else is ever put into it; anchor + offset of a linked executable when the offset falls into the image
                       # 5: no flow from a call that does not return into the block placed after it; the compiler's own stack slots survive calls in a
                       #    function that hands out the address of a local; an anchor that is only put away, or is the base of a memory operand, does
                       #    not name the object in front of it; no arguments beyond the prototype of a C library function
                       # 6: double-word (64-bit) compares are comparisons of the path facts (cmp + cmpeq, cmp + sbcs); a call condition both sides
                       #    have the other way round with a constant that is no small number is grade B (flip)
CAP = 6                      # size limit of a value set (beyond it: 'unknown')
FILL = 12                    # a block that stores the same small constant to this many bytes or more is an inlined memset / aggregate initialisation (a pseudo call for the path facts)
FILLNAME = '(fill)'
TINY = 255                   # integer constants with |v| <= TINY are grade C
RN = {AC.ARM_REG_R0 + i: i for i in range(13)}; RN[AC.ARM_REG_SP] = 13; RN[AC.ARM_REG_LR] = 14; RN[AC.ARM_REG_PC] = 15
_CL = re.compile(r'\.(constprop|part|isra|clone|lto_priv)(\.\d+)?')
def cbase(n): return _CL.sub('', n)

def _ids(*names): return [getattr(AC, 'ARM_INS_' + n) for n in names if hasattr(AC, 'ARM_INS_' + n)]
_K = {}
for _k, _n in (('mov', ('MOV', 'MOVW')), ('movt', ('MOVT',)), ('mvn', ('MVN',)), ('add', ('ADD', 'ADDW')), ('sub', ('SUB', 'SUBW')), ('rsb', ('RSB',)),
               ('log', ('ORR', 'AND', 'BIC', 'EOR')), ('sh', ('LSL', 'LSR', 'ASR')), ('ld', ('LDR', 'LDRB', 'LDRH', 'LDRSB', 'LDRSH', 'LDRD')),
               ('st', ('STR', 'STRB', 'STRH', 'STRD')), ('vld', ('VLDR',)), ('vst', ('VSTR',)), ('vmov', ('VMOV',)), ('push', ('PUSH',)), ('pop', ('POP',)),
               ('vpush', ('VPUSH',)), ('vpop', ('VPOP',)), ('ldm', ('LDM', 'LDMIB', 'LDMDA', 'LDMDB')), ('stm', ('STM', 'STMIB', 'STMDA', 'STMDB')),
               ('bl', ('BL', 'BLX')), ('bx', ('BX', 'BXJ')), ('b', ('B',)), ('cb', ('CBZ', 'CBNZ')), ('tb', ('TBB', 'TBH')), ('adr', ('ADR',)),
               ('cmp', ('CMP', 'CMN', 'TST', 'TEQ')), ('it', ('IT',)), ('nop', ('NOP',))):
    for _i in _ids(*_n): _K[_i] = _k
_W = {}
for _n, _w in (('LDR', 4), ('LDRB', 1), ('LDRH', 2), ('LDRSB', 1), ('LDRSH', 2), ('LDRD', 8), ('STR', 4), ('STRB', 1), ('STRH', 2), ('STRD', 8)):
    for _i in _ids(_n): _W[_i] = _w
_ID = {n: getattr(AC, 'ARM_INS_' + n, -1) for n in ('CMN', 'ORR', 'AND', 'BIC', 'EOR', 'LSL', 'LSR', 'ASR', 'BLX', 'TBH', 'LDMIB', 'LDMDB', 'LDMDA', 'STMDB', 'STMDA', 'STMIB', 'CBZ', 'TST', 'TEQ', 'CMP', 'SBC')}
_CCN = {getattr(AC, 'ARM_CC_' + n): n for n in ('EQ', 'NE', 'HS', 'LO', 'MI', 'PL', 'VS', 'VC', 'HI', 'LS', 'GE', 'LT', 'GT', 'LE')}
_CCINV = dict(EQ='NE', NE='EQ', HS='LO', LO='HS', MI='PL', PL='MI', VS='VC', VC='VS', HI='LS', LS='HI', GE='LT', LT='GE', GT='LE', LE='GT')
_CCSWAP = dict(EQ='EQ', NE='NE', HS='LS', LS='HS', LO='HI', HI='LO', GE='LE', LE='GE', LT='GT', GT='LT')      # condition after exchanging the two compared operands
_MD = {}
def _md(thumb):
    m = _MD.get(thumb)
    if m is None:
        m = _MD[thumb] = Cs(CS_ARCH_ARM, CS_MODE_THUMB if thumb else CS_MODE_ARM); m.detail = True
    return m

class Ins:
    __slots__ = ('o', 'n', 'k', 'id', 'cc', 'ccv', 'sf', 'ops', 'wb', 'rr', 'rw', 'p', 'rel', 'mn', 'w', 'x', 'flow', 'thumb')

def decode(B):
    """Body -> [Ins] (code items only; disassembled per contiguous run - keeps IT-block conditions)."""
    out = []; it = B.items; i = 0; N = len(it); d = B.d
    while i < N:
        o, n, k, _ = it[i]
        if k not in 'AT': i += 1; continue
        j = i + 1
        while j < N and it[j][2] == k and it[j][0] == it[j - 1][0] + it[j - 1][1]: j += 1
        end = it[j - 1][0] + it[j - 1][1]; m = _md(k == 'T'); pos = o
        while pos < end:
            for c in m.disasm(d[pos:end], B.start + pos):
                out.append(_mk(B, c, k == 'T')); pos = c.address - B.start + c.size
            if pos < end:                                   # instruction that could not be decoded: skipped
                I = Ins(); I.o = pos; I.n = 4 if k == 'A' else 2; I.k = 'bad'; I.id = 0; I.cc = False; I.ccv = 0; I.sf = False; I.ops = []; I.wb = False; I.rr = []; I.rw = []
                I.p = None; I.rel = None; I.mn = '?'; I.w = 0; I.x = None; I.flow = None; I.thumb = k == 'T'; out.append(I); pos += I.n
        i = j
    _flows(B, out)
    tg = set()
    for I in out:
        f = I.flow
        if f and f[0] == 'br' and f[1] is not None: tg.add(f[1])
        elif f and f[0] == 'tbl': tg.update(f[1])
    for i, I in enumerate(out):                             # movw + movt pair (no relocation, no branch target in between): movw carries the whole value, movt becomes an empty instruction
        if I.k != 'mov' or I.rel is not None or len(I.ops) != 2 or I.ops[1][0] != 'i' or I.ops[0][1] < 0 or not 0 <= I.ops[1][1] <= 0xffff: continue
        rd = I.ops[0][1]
        for J in out[i + 1:i + 14]:
            if J.o in tg: break                             # tail-merged movt (shared by several movw) - handled by value tracking
            if J.k == 'movt' and J.ops[0][1] == rd and J.ccv == I.ccv:
                if J.rel is None: I.ops = [I.ops[0], ('i', ((J.ops[1][1] & 0xffff) << 16) | I.ops[1][1])]; J.k = 'nop'
                break
            if J.k in ('b', 'bx', 'cb', 'tb', 'bl') or (rd in J.rw and (J.ccv == I.ccv or not J.cc)): break
    return out


def _mk(B, c, thumb):
    I = Ins(); I.o = c.address - B.start; I.n = c.size; I.mn = c.mnemonic; I.id = c.id; I.k = _K.get(c.id, 'gen'); I.thumb = thumb
    I.cc = c.cc not in (AC.ARM_CC_AL, AC.ARM_CC_INVALID); I.ccv = c.cc; I.sf = bool(c.update_flags) or I.k == 'cmp'; ops = []; x = 0
    for op in c.operands:
        t = op.type
        if t == AC.ARM_OP_REG:
            ops.append(('r', RN.get(op.reg, -1), op.shift.type, op.shift.value, op.reg))
            if I.k in ('vpush', 'vpop'): x += 8 if c.reg_name(op.reg)[:1] == 'd' else (16 if c.reg_name(op.reg)[:1] == 'q' else 4)
        elif t == AC.ARM_OP_IMM: ops.append(('i', op.imm))
        elif t == AC.ARM_OP_MEM:
            ops.append(('m', RN.get(op.mem.base, -1), RN.get(op.mem.index, -1) if op.mem.index else -1, op.mem.disp, op.subtracted, op.shift.value if op.shift.type else 0))
        elif t == AC.ARM_OP_FP: ops.append(('f', op.fp))
        else: ops.append(('?',))
    I.ops = ops; I.wb = c.writeback; I.x = x
    try: r, w = c.regs_access()
    except Exception: r, w = (), ()
    I.rr = [RN[q] for q in r if q in RN]; I.rw = [RN[q] for q in w if q in RN]
    k = B.item_at(I.o); I.p = B.pc.get(k) if k is not None else None; I.rel = B.rel.get(I.o); I.w = _W.get(c.id, 4); I.flow = None
    return I

def _flows(B, ins):
    """Flow kind: ('br', target inside the function|None, condition) ('ret',) ('jr', register) ('tbl', [targets]) - a call is not flow."""
    at = {I.o: n for n, I in enumerate(ins)}; prev = None
    for n, I in enumerate(ins):
        k = I.k; ops = I.ops; f = None
        icall = prev is not None and prev.k == 'mov' and len(prev.ops) == 2 and prev.ops[0][1] == 14 and prev.ops[1][:2] == ('r', 15)   # mov lr, pc
        if k == 'b' or k == 'cb':
            if I.p and I.p[0] == 'br': t = I.p[2]
            else: t = next((op[1] for op in ops if op[0] == 'i'), None); t = None if t is None else t - B.start
            if I.rel is not None and t is not None:                 # branch with a relocation: a named symbol is outside the function, a section symbol means value + addend
                sym = B.o.syms[I.rel[1]]
                if sym[4] != 'STT_SECTION' and sym[0] and not sym[0].startswith('.L'):
                    t = ((sym[2] & ~1) - B.start + (t - I.o)) if (sym[1] == B.sec and (sym[2] & ~1) == B.start and t != I.o) else None
                elif sym[1] == B.sec: t = ((sym[2] + t - I.o) & ~1) - B.start
                else: t = None
            f = ('br', t if (t is not None and 0 <= t < B.size and t in at) else None, I.cc or k == 'cb', t)
        elif k == 'bx':
            r = ops[0][1] if ops else -1
            if icall: I.k = 'icall'
            else: f = ('ret',) if r == 14 else ('jr', r)
        elif k == 'pop' and any(op[1] == 15 for op in ops): f = ('ret',)
        elif k == 'ldm' and any(op[1] == 15 for op in ops[1:]): f = ('ret',)
        elif k == 'mov' and ops and ops[0][1] == 15:
            if icall: I.k = 'icall'
            else: f = ('ret',) if ops[1][1] == 14 else ('jr', ops[1][1])
        elif k == 'ld' and ops and ops[0][1] == 15:
            m = next((op for op in ops if op[0] == 'm'), None)
            if icall: I.k = 'icall'
            elif m and m[1] == 15 and m[2] >= 0: f = ('tbl', _table(B, I, at))
            elif m and m[1] == 13: f = ('ret',)
            else:
                f = ('jr', -1)
                if m and m[2] >= 0 and m[5] == 2:           # Thumb-2 switch with a word table: adr rX, table ; ldr.w pc, [rX, rY, lsl #2]
                    for J in reversed(ins[max(0, n - 4):n]):
                        if J.k == 'adr' and J.ops and J.ops[0][1] == m[1] and J.p and J.p[0] == 'adr' and J.p[2] is not None:
                            ts = _table(B, I, at, J.p[2])
                            if ts: f = ('tbl', ts)
                            break
                        if m[1] in J.rw or J.flow is not None: break
        elif k == 'add' and ops and ops[0][1] == 15:
            ts = []; q = n + 2
            while q < len(ins) and ins[q].k == 'b' and not ins[q].cc and ins[q].o == ins[q - 1].o + ins[q - 1].n: ts.append(ins[q].o); q += 1
            f = ('tbl', ts)
        elif k == 'tb':
            ts = []; lim = None
            for J in reversed(ins[max(0, n - 4):n]):            # `cmp rX, #N ; bhi default ; tbb [pc, rX]`: the table has N + 1 entries (padding after it is not an entry)
                if J.k == 'cmp' and len(J.ops) == 2 and J.ops[1][0] == 'i' and not J.cc: lim = J.ops[1][1] + 1; break
                if J.sf: break
            for o, sz, kind, base in B.items:
                if kind == 'J' and base == I.o + 4:
                    if lim is not None and (o - base) // sz >= lim: continue
                    t = base + 2 * int.from_bytes(B.d[o:o + sz], 'little')
                    if t in at: ts.append(t)
            f = ('tbl', ts)
        I.flow = f; prev = I

def _wide_pairs(ins):
    """Double-word (64-bit) compares: {offset of the second instruction: (kind, first instruction)}.
      cmp64   `cmp aH, bH ; cmpeq aL, bL` (Thumb-2: an `it eq` in between) - the flags are those of the high words where they differ and
              of the low words otherwise: Z and C are those of the whole comparison (eq ne hs lo hi ls), N and V are not
      cmp64s  `cmp aL, bL ; sbcs tmp, aH, bH` - the subtraction carried through both words: N, V and C are those of the whole
              comparison (ge lt hs lo), Z is that of the high words only
    The second instruction follows the first directly and is no branch target of its own."""
    out = {}; tg = set()
    for I in ins:
        f = I.flow
        if f and f[0] == 'br' and f[1] is not None: tg.add(f[1])
        elif f and f[0] == 'tbl': tg.update(f[1])
    plain = lambda I: I.id == _ID['CMP'] and len(I.ops) == 2 and all(op[0] == 'i' or (op[0] == 'r' and 0 <= op[1] < 15 and not op[2]) for op in I.ops)
    for n, I in enumerate(ins):
        if n == 0 or I.o in tg: continue
        P = ins[n - 1]
        if I.cc and _CCN.get(I.ccv) == 'EQ' and plain(I):
            if P.k == 'it' and n >= 2 and P.o not in tg and P.o + P.n == I.o: I2 = P; P = ins[n - 2]
            else: I2 = I
            if not P.cc and plain(P) and P.o + P.n == I2.o: out[I.o] = ('cmp64', P)
        elif I.id == _ID['SBC'] and I.sf and not I.cc and len(I.ops) in (2, 3) and not P.cc and plain(P) and P.o + P.n == I.o:
            if all(op[0] == 'i' or (op[0] == 'r' and 0 <= op[1] < 15 and not op[2]) for op in I.ops[-2:]): out[I.o] = ('cmp64s', P)
    return out

def _table(B, I, at, start=None):
    """Address table after ldr pc, [pc, rX, lsl #2] (or at offset start) -> target offsets inside the function."""
    o = start if start is not None else (I.o + 8 if not I.thumb else ((B.start + I.o + 4) & ~3) - B.start + 0)
    ts = []; k = B.item_at(o)
    while k is not None and k < len(B.items) and B.items[k][2] == 'D' and B.items[k][1] == 4:
        off = B.items[k][0]; w = u32(B.d, off); r = B.rel.get(off)
        if r is not None:
            sym = B.o.syms[r[1]]; t = ((sym[2] + (sx(w, 32) if r[2] is None else r[2])) & ~1) - B.start if sym[1] == B.sec else None
        else: t = (w & ~1) - B.start
        if t is None or t not in at: break
        ts.append(t); k += 1
    return ts

# ================================================================ values
def V(*a): return frozenset(a)
def opq(i): return frozenset((('o', i, 0),))
_ADDABLE = ('c', 'a', 'A', 'X', 'o', 'sp', 'pc')
_ADDRK = ('a', 'A', 'X', 'slot', 'got')
_SETK = ('c', 'a', 'A', 'X', 'gotslot', 'gotoff', 'pcrel', 'gotpc', 'slotpc', 'slot', 'got')
def addc1(a, c):
    k = a[0]
    if k == 'c': return ('c', (a[1] + c) & M32)
    if k == 'A': return ('A', (a[1] + c) & M32)
    if k == 'a' or k == 'X' or k == 'o': return (k, a[1], a[2] + c)
    if k == 'sp': return ('sp', None if a[1] is None else a[1] + c)
    if k == 'pc': return ('pc', a[1] + c)
    return None
def addc(v, c):
    out = []
    for a in v:
        r = addc1(a, c)
        if r is None: return None
        out.append(r)
    return frozenset(out)
def known(v):
    for a in v:
        k = a[0]
        if k in ('c', 'a', 'A', 'X') or (k == 'o' and a[2] != 0): return True
    return False

class St:
    __slots__ = ('r', 'f', 's', 'sf')
    def __init__(self, r, f=0, s=None, sf=None): self.r = r; self.f = f; self.s = s if s is not None else {}; self.sf = sf if sf is not None else set()
    def copy(self): return St(list(self.r), self.f, dict(self.s), set(self.sf))
    def same(self, o): return self.r == o.r and self.f == o.f and self.s == o.s and self.sf == o.sf

def meet(a, b, tag):
    """Join of two states: equal values stay, differing constants / addresses form a union (up to CAP), anything else is 'unknown' (a name fixed by tag)."""
    r = []
    for i in range(15):
        x, y = a.r[i], b.r[i]
        if x == y: r.append(x); continue
        u = x | y
        if i == 13 or any(q[0] == 'sp' for q in u): r.append(V(('sp', None)) if all(q[0] == 'sp' for q in u) else opq((tag, i))); continue
        if len(u) > CAP or any(q[0] not in _SETK for q in u): r.append(opq((tag, i)))
        else: r.append(u)
    s = {k: v for k, v in a.s.items() if b.s.get(k) == v}
    return St(r, a.f | b.f, s, {k for k in (a.sf | b.sf) if k in s} | (a.sf & b.sf))

def _textlike(b):
    for enc in ('utf-8', 'euc-kr'):
        try: s = b.decode(enc)
        except Exception: continue
        if all(ch.isprintable() or ch in '\t\n\r\x1b\x07\x08\x0c' for ch in s): return True
    return False

_NUMBERED = re.compile(r'\.\d+$')
def _lstr(X, sec, addr, names):
    """A numbered local read-only object (__FUNCTION__.1234, dot.4992) that is a string is looked at by content -
    in a linked file a merged string constant can coincide with the address of somebody else's local symbol."""
    if not all(_NUMBERED.search(n) for n in names) or X.kind(sec, addr) != 'ro': return None
    sz = X._size.get((sec, addr), 0)
    if not sz or sz > 512 or X.reloc_in(sec, addr, sz): return None
    b = bytes(X.read(sec, addr, sz))
    if b[-1:] != b'\0' or b'\0' in b[:-1] or not _textlike(b[:-1]): return None
    return ('s', b[:-1])

def rodesc(X, sec, addr):
    """Unnamed read-only data -> ('s', string) or ('rb', first 4 bytes)."""
    b = X.cstr(sec, addr)
    if b is None: return None
    b = bytes(b[:2048])
    w = bytes(X.read(sec, addr, 4))
    if X.reloc_in(sec, addr, 4): return ('rb', b'ptr')                                         # address table (.o: relocated places)
    if not X.rel and len(b) <= 3 and addr % 4 == 0 and len(w) == 4 and u32(w, 0) >= 0x1000 and X.kind(None, u32(w, 0)) in ('text', 'ro', 'data'):
        return ('ps', b) if (b == b'' or _textlike(b)) else ('rb', b'ptr')         # may be a short string or an address table (decided by the other side at comparison time)
    if b == b'' or _textlike(b): return ('s', b)
    return ('rb', w)

# ================================================================ fact sets
class Facts:
    __slots__ = ('val', 'flt', 'call', 'cref', 'off', 'arg', 'ret', 'store', 'ncode', 'seq', 'guard', 'ckey', 'nparts', 'amb', 'after')
    def __init__(self):
        self.val = set(); self.flt = set(); self.call = collections.Counter(); self.cref = {}; self.off = set(); self.arg = set(); self.ret = set(); self.store = set(); self.ncode = 0; self.seq = []
        self.after = set()                                  # (call X, call E): after every X site an E call follows on every path out of the function
        self.amb = set()                                    # call targets with a site whose constant argument has several values (merged tails): compared by target only
        self.guard = set(); self.ckey = set(); self.nparts = 0      # guard: (call, constant arguments|None, flag source, constant, operands exchanged, condition); ckey: (call, constant arguments) of every call site
    def copy(self):
        f = Facts(); f.val = set(self.val); f.flt = set(self.flt); f.call = collections.Counter(self.call); f.cref = dict(self.cref); f.off = set(self.off)
        f.arg = set(self.arg); f.ret = set(self.ret); f.store = set(self.store); f.ncode = self.ncode; f.seq = list(self.seq)
        f.guard = set(self.guard); f.ckey = set(self.ckey); f.nparts = self.nparts; f.amb = set(self.amb); f.after = set(self.after); return f
    def merge(self, g, n=1, ret=False):
        self.val |= g.val; self.flt |= g.flt; self.off |= g.off; self.arg |= g.arg; self.store |= g.store; self.seq = self.seq + [(o + (1 << 24), n, f) for o, n, f in g.seq]
        self.guard |= g.guard; self.ckey |= g.ckey; self.amb |= g.amb; self.after |= g.after
        if ret: self.ret |= g.ret
        for k, v in g.call.items(): self.call[k] += v * n
        for k, v in g.cref.items(): self.cref.setdefault(k, v)

class Fn:
    """Emulation of one function. L = the reference for name matching (the linked original)."""
    def __init__(self, obj, si, L=None):
        self.o = obj; self.si = si; self.B = B = obj.body(si); self.rel = obj.rel; self.L = L if L is not None else (None if obj.rel else obj)
        self.exe = (not obj.rel) and obj.e['e_type'] == 'ET_EXEC'
        self.ins = decode(B); self.bias = 4 if B.thumb else 8; self._res = {}; self._tk = {}      # _tk: block start -> state along the taken path of a conditional branch (block)
        self.sites = []; self.fk = {}                       # call sites of the final pass (offset, target, constant arguments, condition) and flag sources (offset of a flag-setting instruction -> what it compares)
        self.trace = None                                   # debugging: set to {} before run() to collect guard fact -> offsets of the deciding instructions
        self.spread = set()                                 # stack slots (offset from the stack pointer at entry) that the function reads back: locals and spills, never outgoing arguments
        self.cst = []                                       # stores of a small constant in the final pass (offset, value, bytes, condition) - a block that stores the same constant FILL bytes or more is an inlined memset / aggregate initialisation
        self.gotv = V(('got', 0)) if obj.rel else (V(('A', obj.got)) if obj.got is not None else None)
        self.escaped = any(I.k in ('add', 'mov') and len(I.ops) >= 2 and I.ops[0][1] not in (13, 7, 11) and any(op[:2] == ('r', 13) for op in I.ops[1:]) for I in self.ins)
        self.slow = None                                    # lowest stack position (offset from the stack pointer at entry) whose address the function takes; None: not known
        self._taken = None                                  # collecting pass: the positions seen
        self.wide = _wide_pairs(self.ins); self._wv = {}    # double-word compares: offset of the second instruction -> (kind, first instruction); operand constants seen at the first

    # ---- names and targets
    def canon(self, names):
        return fcmp._canon(list(names), self.L) or (sorted(names)[0] if names else None)
    def res_rel(self, si, add):
        R = self.o; name, sh, value, size, typ, bind = R.syms[si]
        if not (typ == 'STT_SECTION' or not name or name.startswith('.L')):
            isfn = isinstance(sh, int) and bool(R.secs[sh]['sh_flags'] & fcmp.SHF_EXEC)
            if isfn and sh == self.B.sec and (value & ~1) == self.B.start and add: return ('lbl',)
            if isinstance(sh, int) and not isfn and not add:
                d = _lstr(R, sh, value, [name])
                if d: return d
            if add and not isfn and self.L is not None and not self.L.rel:
                la = _laddr(self.L, name.split('@')[0], bind)
                if la is not None:
                    c = self.L.containing(None, (la + add) & M32)
                    if c: return ('g', self.canon(c[0]), c[1])
            return ('g', self.canon([name.split('@')[0]]), 0 if isfn else add)
        if not isinstance(sh, int): return None
        loc = value + add; f = R.secs[sh]['sh_flags']
        if f & fcmp.SHF_EXEC:
            lc = loc & ~1
            if sh == self.B.sec and self.B.start <= lc < self.B.start + self.B.size: return ('lbl',)
            ns = R.names_at(sh, lc)
            if ns: return ('g', self.canon(ns), 0)
            c = R.containing(sh, lc)
            return ('g', self.canon(c[0]), 0) if c else None
        ns = R.names_at(sh, loc)
        if ns: return _lstr(R, sh, loc, ns) or ('g', self.canon(ns), 0)
        c = R.containing(sh, loc)
        if c: return ('g', self.canon(c[0]), c[1])
        if (f & fcmp.SHF_STRINGS) or R.kind(sh) == 'ro': return rodesc(R, sh, loc)
        return None
    def res_abs(self, v, definite=True):
        O = self.o; k = O.kind(None, v)
        if k is None and v & 1: k = O.kind(None, v & ~1)
        if k is None: return None
        if k == 'text':
            a = v & ~1
            if self.B.start <= a < self.B.start + self.B.size: return ('lbl',) if definite else None
            ns = O.names_at(None, a)
            if ns: return ('g', self.canon(ns), 0)
            if not definite: return None
            c = O.containing(None, a)
            return ('g', self.canon(c[0]), 0) if c else None
        ns = O.names_at(None, v)
        if ns: return _lstr(O, None, v, ns) or ('g', self.canon(ns), 0)
        c = O.containing(None, v)
        if c: return ('g', self.canon(c[0]), c[1])
        if k == 'ro': return rodesc(O, None, v)
        return None
    def desc(self, a):
        """Atom -> fact value: ('c', v) ('s', b) ('g', name, offset) ('rb', b) ('amb', v, value seen as an address) or None."""
        r = self._res.get(a, 0)
        if r != 0: return r
        k = a[0]; r = None
        if k == 'c':
            v = a[1]; r = ('c', sx(v, 32))
            if self.exe and v >= 0x1000 and (self.o.in_image(v) or self.o.in_image(v & ~1)):
                d = self.res_abs(v, False)
                if d is not None and d[0] != 'lbl': r = ('amb', sx(v, 32), d)
        elif k == 'a': r = self.res_rel(a[1], a[2])
        elif k == 'A': r = self.res_abs(a[1])
        elif k == 'X': r = ('g', self.canon([a[1]]), a[2])
        elif k == 'o' and a[2] != 0: r = ('c', sx(a[2] & M32, 32))
        if r is not None and r[0] == 'lbl': r = None
        self._res[a] = r; return r
    def descs(self, v): return [d for d in map(self.desc, v) if d is not None]
    def kdescs(self, v, ptr=False):
        """Constant / address atoms only (with ptr=True a pointer+offset becomes ('+', offset))."""
        out = []
        for a in v:
            if a[0] in ('c', 'a', 'A', 'X'):
                d = self.desc(a)
                if d is not None: out.append(d)
            elif ptr and a[0] == 'o' and a[2]: out.append(('+', a[2]))
        return out
    def consume(self, v, F):
        if F is None: return
        for a in v:
            d = self.desc(a)
            if d is not None: F.val.add(d)
    def inself(self, a):
        """Atom that points into the function itself -> offset."""
        if a[0] == 'pc': return a[1] if 0 <= a[1] < self.B.size else None
        if a[0] == 'A' and self.B.start <= a[1] < self.B.start + self.B.size: return a[1] - self.B.start
        if a[0] == 'a':
            name, sh, value, size, typ, bind = self.o.syms[a[1]]
            if sh == self.B.sec and self.B.start <= value + a[2] < self.B.start + self.B.size and (typ == 'STT_SECTION' or (value & ~1) == self.B.start): return value + a[2] - self.B.start
        return None

    def lit(self, off):
        """Value of a literal-pool word."""
        B = self.B
        if off is None or off < 0 or off + 4 > len(B.d): return None
        w = u32(B.d, off); r = B.rel.get(off)
        if r is None: return V(('c', w))
        t, si, ad = r; ar = sx(w, 32) if ad is None else ad
        if t in (fcmp.R_ABS32, fcmp.R_TARGET1): return V(('a', si, ar))
        if t == fcmp.R_REL32: return V(('pcrel', si, ar - off))
        if t == fcmp.R_BASE_PREL: return V(('gotpc', ar - off))
        if t == fcmp.R_GOT_BREL: return V(('gotslot', si))
        if t == fcmp.R_GOTOFF: return V(('gotoff', si, ar))
        if t == fcmp.R_GOT_PREL: return V(('slotpc', si, ar - off))
        return V(('rel', t, si))
    def ambv(self, v): return self.exe and v >= 0x1000 and self.o.in_image(v)
    def addv(self, A, Bv):
        """Add two value sets (only when the combinations stay within CAP and all can be computed)."""
        if not A or not Bv or len(A) * len(Bv) > CAP: return None
        out = []
        for x in A:
            for y in Bv:
                r = self.add2(x, y)
                if r is None: return None
                out.append(r)
        return frozenset(out)
    def add2(self, x, y):
        if x[0] == 'c' and y[0] == 'c' and self.ambv(x[1]) and self.ambv(y[1]): return self.addamb(x[1], y[1])
        for a, b in ((x, y), (y, x)):
            ka, kb = a[0], b[0]
            if kb == 'c' and ka in _ADDABLE:
                if ka == 'o' and not -0x8000 < sx(b[1], 32) < 0x8000: return None
                return addc1(a, b[1] if ka in ('c', 'A') else sx(b[1], 32))
            if ka == 'pc':
                if kb == 'pcrel': return ('a', b[1], b[2] + a[1])
                if kb == 'gotpc': return ('got', b[1] + a[1])
                if kb == 'slotpc': return ('slot', b[1])
            if ka == 'got':
                if kb == 'gotoff': return ('a', b[1], b[2])
                if kb == 'gotslot': return ('slot', b[1])
        return None
    def addamb(self, x, y):
        """Sum of two constants of a linked executable that both lie inside the image (either may be an address). Registers are added only
        when the compiler could not fold the sum, so one is an address and the other an offset into its object: the sum stays in the
        section of the address. When it lies in the section of exactly one of the two, that one is the address (an anchor in .bss plus
        an offset that happens to fall into the code range); otherwise unknown."""
        O = self.o; s = (x + y) & M32; i = O.secidx(s)
        if i is None or (O.secidx(x) == i) == (O.secidx(y) == i): return None
        return ('A', s)
    def load(self, a, width):
        """Value read from a known address (GOT slot, literal inside the function)."""
        k = a[0]
        if k == 'slot': return V(('a', a[1], 0))
        o = self.inself(a)
        if o is not None and width == 4: return self.lit(o)
        if not self.rel and k in ('A', 'c'):
            O = self.o; i = O.secidx(a[1])
            if i is not None and O.secs[i].name.startswith('.got'):
                ns = O.dynrel.get(a[1])
                if ns and ns[1]: return V(('X', ns[1].split('@')[0], 0))
                d = O.read(None, a[1], 4)
                if len(d) == 4: return V(('A', u32(d, 0)))
        return None
    def callee(self, I):
        """Direct branch / call target -> (name, symbol index in this object|None)."""
        B = self.B; O = self.o; p = I.p
        t = p[2] if (p and p[0] == 'br') else (next((op[1] for op in I.ops if op[0] == 'i'), 0) - B.start)
        if self.rel:
            r = I.rel
            if r is not None:
                sym = O.syms[r[1]]
                if sym[4] != 'STT_SECTION' and sym[0] and not sym[0].startswith('.L'):
                    return self.canon([sym[0].split('@')[0]]), (r[1] if isinstance(sym[1], int) else None)
                if isinstance(sym[1], int):
                    a = (sym[2] + t - I.o) & ~1; ns = O.names_at(sym[1], a)
                    return (self.canon(ns) if ns else '(?)'), _fidx(O).get((sym[1], a))
                return '(?)', None
            ns = O.names_at(B.sec, B.start + t)
            return (self.canon(ns) if ns else '(?)'), _fidx(O).get((B.sec, B.start + t))
        a = (B.start + t) & M32; ns = O.names_at(None, a) or O.names_at(None, a & ~1)
        if not ns:
            c = O.containing(None, a & ~1); ns = c[0] if c else ()
        return (self.canon(ns) if ns else '(?)'), _fidx(O).get((None, a & ~1))

    # ---- blocks and the fixed point
    def run(self):
        ins = self.ins; F = Facts(); F.ncode = len(ins)
        if not ins: return F
        N = len(ins); at = {I.o: n for n, I in enumerate(ins)}
        lead = {0}
        for n, I in enumerate(ins):
            f = I.flow
            if n + 1 < N and (f is not None or ins[n + 1].o != I.o + I.n): lead.add(n + 1)
            if f is not None:
                if f[0] == 'br' and f[1] is not None: lead.add(at[f[1]])
                elif f[0] == 'tbl':
                    for t in f[1]:
                        if t in at: lead.add(at[t])
        L = sorted(lead); bidx = {s: i for i, s in enumerate(L)}; ends = L[1:] + [N]
        succ = [[] for _ in L]; nr = NORETURN | _NORET.get(id(self.L), frozenset())
        for i, s in enumerate(L):
            I = ins[ends[i] - 1]; f = I.flow; e = ends[i]
            ft = e < N and ins[e].o == I.o + I.n
            if f is None:
                if ft and not self._noret(I, nr): succ[i].append(bidx[e])
            else:
                if f[0] == 'br':
                    if f[1] is not None: succ[i].append(bidx[at[f[1]]])
                    if f[2] and ft: succ[i].append(bidx[e])
                elif f[0] == 'tbl':
                    for t in f[1]:
                        if t in at: succ[i].append(bidx[at[t]])
                    if ft and (I.cc or not f[1]): succ[i].append(bidx[e])
                elif I.cc and ft: succ[i].append(bidx[e])
        pred = [[] for _ in L]
        for i, ss in enumerate(succ):
            for j in ss:
                if i not in pred[j]: pred[j].append(i)
        ent = St([opq(('in', r)) for r in range(15)]); ent.r[13] = V(('sp', 0))
        IN = [None] * len(L); OUT = [None] * len(L); IN[0] = ent
        def unknown(i):
            s = St([opq(('b', i, r)) for r in range(15)]); s.r[13] = V(('sp', None)); return s
        nb = len(L); TK = [None] * nb
        orphans = [i for i in range(1, nb) if not pred[i]]
        def edge(p, i):
            """State passed from block p to i: when p ends in 'conditional-execution run + conditional branch' the taken path (TK) differs from the fall-through (OUT)."""
            if TK[p] is None: return OUT[p]
            I = ins[ends[p] - 1]; e = ends[p]
            tgt = bidx[at[I.flow[1]]] == i; ft = e < N and ins[e].o == I.o + I.n and bidx[e] == i
            if tgt and ft: return meet(OUT[p], TK[p], ('e', p))
            return TK[p] if tgt else OUT[p]
        def fix(work):
            inw = set(work); rounds = 0
            while work and rounds < 40 * nb + 200:
                i = work.popleft(); inw.discard(i); rounds += 1
                if i == 0:
                    st = ent
                    for p in pred[0]:
                        if OUT[p] is not None: st = meet(st, edge(p, 0), ('m', 0))
                elif not pred[i]: st = IN[i]
                else:
                    st = None
                    for p in pred[i]:
                        if OUT[p] is not None: st = edge(p, i) if st is None else meet(st, edge(p, i), ('m', i))
                    if st is None: continue
                if OUT[i] is not None and IN[i] is not None and IN[i].same(st): continue
                IN[i] = st; cur = self.block(L[i], ends[i], st.copy(), None); tk = self._tk.get(L[i])
                if OUT[i] is None or not OUT[i].same(cur) or (tk is None) != (TK[i] is None) or (tk is not None and not tk.same(TK[i])):
                    OUT[i] = cur; TK[i] = tk
                    for j in succ[i]:
                        if j not in inw: work.append(j); inw.add(j)
        def solve():
            for i in range(nb): IN[i] = OUT[i] = TK[i] = None
            IN[0] = ent
            for i in orphans: IN[i] = unknown(i)
            fix(collections.deque(range(nb)))
            if not orphans: return                      # block with unknown predecessors (landing pad, table branch): it inherits r4-r11 whose value is constant across the function (GOT base, anchors)
            reach = [IN[i] for i in range(1, nb) if IN[i] is not None and OUT[i] is not None and pred[i]]
            keep = {}
            for r in range(4, 12):                      # exactly one known value (the rest unknown) and it holds in at least half of the blocks
                vs = collections.Counter(o.r[r] for o in reach if o.r[r] and all(a[0] in ('a', 'A', 'X', 'got', 'c') for a in o.r[r]))
                if len(vs) == 1 and next(iter(vs.values())) >= 2 and self._fixed(r, next(iter(vs)), L, ends, OUT, TK): keep[r] = next(iter(vs))
            sps = collections.Counter(o.r[13] for o in reach); ksp = None; kslot = {}
            if sps:                                     # likewise the stack pointer when it is the same in most blocks, and frame slots that hold a constant address (GOT base) in that frame
                v, n = sps.most_common(1)[0]
                if len(v) == 1 and next(iter(v))[0] == 'sp' and next(iter(v))[1] is not None and n * 5 >= len(reach) * 3:
                    ksp = v; same = [o for o in reach if o.r[13] == v]; cand = collections.Counter()
                    for o in same:
                        for off, val in o.s.items():
                            if val and all(a[0] in ('a', 'A', 'X', 'got') for a in val): cand[(off, val)] += 1
                    offs = collections.Counter(off for off, val in cand)
                    kslot = {off: val for (off, val), c in cand.items() if offs[off] == 1 and c * 2 >= len(same)}
            if keep or kslot:                           # start over (so that an 'unknown' of the previous round does not survive through a cycle)
                for i in range(nb): IN[i] = OUT[i] = TK[i] = None
                IN[0] = ent
                for i in orphans:
                    IN[i] = unknown(i)
                    for r, v in keep.items(): IN[i].r[r] = v
                    if ksp is not None and kslot: IN[i].r[13] = ksp; IN[i].s = dict(kslot)
                fix(collections.deque(range(nb)))
        self.slow = None; solve()
        if self.escaped:
            # A function that hands out the address of a local: a callee may write to that local, so stack slots are not trusted across
            # a call. The compiler's own slots (spilled registers, outgoing arguments) lie below every local, and nothing but the
            # function itself writes them: once the lowest position whose address is taken is known (from a first solution that trusts
            # no slot), the slots below it are kept across calls and the function is solved again - until that position stays.
            # A block whose stack pointer is not known (a landing pad takes the addresses of locals for their destructors) is read with
            # the stack pointer of the body, the one most blocks have; an address taken at an unknown position leaves no slot trusted.
            for _ in range(4):
                sps = collections.Counter(self.spk(IN[i]) for i in range(nb) if IN[i] is not None); sps.pop(None, None)
                body = V(('sp', sps.most_common(1)[0][0])) if sps else None
                self._taken = set(); keep = (dict(self._tk), set(self.spread))
                for i in range(nb):
                    if IN[i] is None: continue
                    st = IN[i].copy()
                    if body is not None and self.spk(st) is None: st.r[13] = body
                    self.block(L[i], ends[i], st, None)
                self._tk, self.spread = keep
                lo = None if (None in self._taken or not self._taken) else min(self._taken); self._taken = None
                if lo is None:
                    if self.slow is not None: self.slow = None; solve()
                    break
                if self.slow is not None and lo >= self.slow: break
                self.slow = lo; solve()
            else: self.slow = None; solve()             # still moving: trust no slot
        for i in range(len(L)):
            self.block(L[i], ends[i], (IN[i] or unknown(i)).copy(), F)
        self._paths(F, L, ends, succ, pred, at)
        return F

    def _noret(self, I, nr):
        """Is I an unconditional direct call of a function that does not return (what follows it in the layout is then not reached from it:
        the state of an error tail - `bl __stack_chk_fail` behind the epilogue, a throw - must not flow into the block placed after it)."""
        return I.k == 'bl' and not I.cc and bool(I.ops) and I.ops[0][0] != 'r' and cbase(self.callee(I)[0]) in nr

    def _fixed(self, r, v, L, ends, OUT, TK):
        """Does register r hold v wherever the function sets it: every block that writes r (restoring it from the stack at the end of
        the function aside) leaves with v. A register that also carries other things in between (a temporary, another address) says
        nothing about its value in a block whose predecessors are unknown."""
        ins = self.ins
        for i, s in enumerate(L):
            if OUT[i] is None: continue
            for I in ins[s:ends[i]]:
                if r in I.rw and not (I.k == 'pop' or (I.k == 'ldm' and I.ops and I.ops[0][1] == 13) or (I.flow is not None and I.flow[0] == 'ret')):
                    if OUT[i].r[r] != v or (TK[i] is not None and TK[i].r[r] != v): return False
                    break
        return True

    # ---- path facts: the comparison that decides whether a call happens
    def _flagkey(self, I, st):
        """What a flag-setting instruction compares -> (kind, constant|('amb', value)|None, operands exchanged) or None (not usable).
        `subs rd, rn, #K` reads as `cmp rn, #K`, `adds` as `cmn`, `ands` as `tst`, `movs rd, rm` as `cmp rm, #0`; other flag setters keep their mnemonic."""
        if I.cc: return None                                # a conditional compare (cmpne ...) builds a compound condition
        k = I.k; ops = I.ops
        def cv(op):
            if op[0] == 'i': return op[1]
            if op[0] == 'r' and 0 <= op[1] < 15 and not op[2]:
                v = st.r[op[1]]
                if len(v) == 1:                             # a constant in a register counts only when it does not fit an immediate: a register that holds an
                    a = next(iter(v))                       # encodable constant is a variable that happens to be constant here (initial value of a loop counter)
                    if a[0] == 'c' and not _immediate(a[1]): return ('amb', a[1]) if self.ambv(a[1]) else a[1]
            return None
        neg = lambda K: (-K) if isinstance(K, int) else None
        if not ops: return None
        if k == 'cmp':
            if len(ops) != 2: return None
            kind = 'tst' if I.id == _ID['TST'] else ('teq' if I.id == _ID['TEQ'] else 'cmp')
            b = cv(ops[1]); a = cv(ops[0]) if b is None and ops[1][0] == 'r' and not ops[1][2] else None
            K, rev = (b, False) if b is not None else ((a, True) if a is not None else (None, False))
            return (kind, neg(K) if I.id == _ID['CMN'] else K, rev)
        if k == 'sub': return ('cmp', cv(ops[-1]), False)
        if k == 'add': return ('cmp', neg(cv(ops[-1])), False)
        if k == 'rsb': return ('cmp', cv(ops[-1]), True)
        if k == 'log' and I.id == _ID['AND']: return ('tst', cv(ops[-1]), False)
        if k == 'mov' and len(ops) == 2 and ops[1][0] == 'r' and not ops[1][2]: return ('cmp', 0, False)
        if k in ('bl', 'icall', 'bad'): return None
        return ('f:' + I.mn.split('.')[0], next((op[1] for op in ops if op[0] == 'i'), None), False)
    def _word(self, op, st):
        """One word of a double-word compare operand -> its constant (0 .. 2^32-1) or None. Here a constant in a register counts whatever its
        size: the constant of a double-word compare with exchanged operands (`K >= x`) has to be in registers."""
        if op[0] == 'i': return op[1] & M32
        if op[0] == 'r' and 0 <= op[1] < 15 and not op[2]:
            v = st.r[op[1]]
            if len(v) == 1:
                a = next(iter(v))
                if a[0] == 'c': return a[1] & M32
        return None
    def _widekey(self, I, st, w):
        """Flag source of the second instruction of a double-word compare (see _wide_pairs) -> (kind, 64-bit constant|None, operands exchanged):
        the constant when both words of one operand are constants and the other operand is not."""
        kind, P = w; first = self._wv.get(P.o)
        if first is None: return None                       # the first instruction was not run in this pass (unreachable layout)
        second = [self._word(op, st) for op in I.ops[-2:]]
        hi, lo = (first, second) if kind == 'cmp64' else (second, first)
        a = None if hi[0] is None or lo[0] is None else (hi[0] << 32 | lo[0]); b = None if hi[1] is None or lo[1] is None else (hi[1] << 32 | lo[1])
        if (a is None) == (b is None): return (kind, None, False)
        K, rev = (b, False) if b is not None else (a, True)
        if self.ambv(K >> 32) or self.ambv(K & M32): K = ('amb', K)      # a word that may be an address of the linked file: an integer only when the other side compares with it too
        return (kind, K, rev)
    def _paths(self, F, L, ends, succ, pred, at):
        """Path facts. A block 'must' reach call C when every path from its start to an exit of the function passes a C call (an endless
        loop exits at its entry block: 'before the next round').
          after  (X, C) when C must follow every X site;
          guard  a conditional branch (or return, or tail call) with one outcome that must and one that need not is the comparison that
                 decides C; so is the condition of a conditionally executed call.
        Sites of one call key (target, or target + constant arguments) count as one, so merged or duplicated tails give the same facts."""
        if not self.sites and not self.cst: return
        import bisect
        ins = self.ins; nb = len(L); N = len(ins); bidx = {s_: i for i, s_ in enumerate(L)}
        bs = [[] for _ in range(nb)]; fill = {}
        for o, v, w, cc in self.cst:                        # stores of one constant in one block, added up: FILL bytes or more count as a call of the pseudo target (fill)(value, bytes)
            n = at.get(o)
            if n is None: continue
            q = fill.setdefault((bisect.bisect_right(L, n) - 1, v, cc), [n, 0]); q[0] = min(q[0], n); q[1] += w
        sites = list(self.sites)
        for (i, v, cc), (n, w) in fill.items():
            if w >= FILL: sites.append((ins[n].o, FILLNAME, ((1, ('c', v)), (2, ('c', w))), cc))
        for o, cb, sg, cc in sites:
            n = at.get(o)
            if n is not None: bs[bisect.bisect_right(L, n) - 1].append((n, cb, sg, cc)); F.ckey.add((cb, sg))
        for b in bs: b.sort(key=lambda x: x[0])
        nr = NORETURN | _NORET.get(id(self.L), frozenset()); cut = set()
        for i in range(nb):                                 # a call that does not return ends its block here: what follows in the layout is not a successor
            q = next((q for q, x in enumerate(bs[i]) if x[3] is None and x[1] in nr), None)
            if q is not None and not (bs[i][q][0] == ends[i] - 1 and not succ[i]): del bs[i][q + 1:]; cut.add(i)
        if cut:
            succ = [[] if i in cut else ss for i, ss in enumerate(succ)]; pred = [[] for _ in range(nb)]
            for i, ss in enumerate(succ):
                for j in ss:
                    if i not in pred[j]: pred[j].append(i)
        last = [ins[ends[i] - 1] for i in range(nb)]; ex = [False] * nb
        for i in range(nb):
            f = last[i].flow
            ex[i] = (not succ[i]) or (f is not None and (f[0] in ('ret', 'jr') or (f[0] == 'br' and f[1] is None) or (f[0] == 'tbl' and not f[1])))
        def back(start, stop=None):
            seen = set(start); st = list(start)
            while st:
                i = st.pop()
                for p in pred[i]:
                    if p not in seen and (stop is None or p not in stop): seen.add(p); st.append(p)
            return seen
        reach = back([i for i in range(nb) if ex[i]])
        if len(reach) < nb:                                 # blocks that never leave (endless loop): each terminal cycle exits at its entry blocks
            for comp in _sccs([i for i in range(nb) if i not in reach], succ):
                cs = set(comp)
                if any(j not in cs for i in comp for j in succ[i]): continue
                ent = [i for i in comp if i == 0 or any(p not in cs for p in pred[i])] or [min(comp)]
                for i in ent: ex[i] = True
        def flagsrc(n, i):
            """The flag-setting instruction that an instruction at index n of block i depends on (searched back through single predecessors)."""
            for _ in range(6):
                m = n - 1
                while m >= L[i]:
                    J = ins[m]
                    if J.k in ('bl', 'icall'): return None
                    if J.sf: return self.fk.get(J.o)
                    m -= 1
                if len(pred[i]) != 1 or pred[i][0] == i: return None
                i = pred[i][0]; n = ends[i]
            return None
        conds = []                                          # (block, taken block|None, fall-through block|None, flag source, condition of the taken outcome, key of a conditional tail call)
        for i in range(nb):
            X = last[i]; f = X.flow
            if i in cut or f is None or not (X.cc or X.k == 'cb') or f[0] == 'tbl': continue
            if X.k == 'cb': fs = ('cmp', 0, False); cc = 'EQ' if X.id == _ID['CBZ'] else 'NE'
            else: fs = flagsrc(ends[i] - 1, i); cc = _CCN.get(X.ccv)
            if fs is None or cc is None: continue
            e = ends[i]; ftb = bidx[e] if (e < N and ins[e].o == X.o + X.n) else None
            tb = bidx[at[f[1]]] if (f[0] == 'br' and f[1] is not None) else None
            tail = next(((cb, sg) for n, cb, sg, c_ in bs[i] if n == e - 1), None) if tb is None else None
            if tb is not None and tb == ftb: continue
            conds.append((i, tb, ftb, fs, cc, tail))
        tbls = [i for i in range(nb) if i not in cut and last[i].flow is not None and last[i].flow[0] == 'tbl' and len(succ[i]) > 1]
        csites = []                                         # conditionally executed calls inside a block: (block, position in bs, target, arguments, flag source, condition)
        for i in range(nb):
            for q, (n, cb, sg, cc) in enumerate(bs[i]):
                if cc is None or (n == ends[i] - 1 and ins[n].flow is not None): continue
                fs = flagsrc(n, i)
                if fs is not None: csites.append((i, q, cb, sg, fs, cc))
        keys = set()
        for b in bs:
            for n, cb, sg, cc in b: keys.add((cb, None)); keys.add((cb, sg))
        # loops (cycles of blocks): a branch in front of a loop whose other outcome goes where the loop leaves to is the copied loop test
        # (`if (n > 0) do ... while (i < n)`), not a condition of its own - whether the compiler copies the test must not change the facts
        loop = {}; xto = {}
        def canon(i):                                       # through blocks that only pass on (no call, one successor)
            seen = set()
            while i is not None and i not in seen and not bs[i] and not ex[i] and len(succ[i]) == 1 and i not in loop: seen.add(i); i = succ[i][0]
            return i
        for q, comp in enumerate(_sccs(list(range(nb)), succ)):
            if len(comp) > 1 or comp[0] in succ[comp[0]]:
                for i in comp: loop[i] = q
        for i, q in loop.items():
            for j in succ[i]:
                if loop.get(j) != q: xto.setdefault(canon(j), set()).add(q)
        lsites = {}
        for i, q in loop.items(): lsites.setdefault(q, []).append(i)
        def enters(m, x, q):
            seen = {m}; fr = [m]
            for _ in range(4):
                if any(loop.get(i) == q for i in fr): return True
                fr = [j for i in fr for j in succ[i] if j != x and j not in seen and not seen.add(j)]
            return False
        if self.trace is not None: self.trace[None] = dict(bs=bs, succ=succ, ex=ex, starts=L, ends=ends)
        exits = [i for i in range(nb) if ex[i]]
        xs = {}                                             # key -> its sites (block, position among the sites of the block)
        for i in range(nb):
            for q, (n, cb, sg, cc) in enumerate(bs[i]): xs.setdefault((cb, None), []).append((i, q)); xs.setdefault((cb, sg), []).append((i, q))
        for key in keys:
            kc, ks = key
            hit = lambda cb, sg: cb == kc and (ks is None or sg == ks)
            lastq = {}                                          # block -> position of its last unconditional site of this call
            for i, q in xs[key]:
                if bs[i][q][3] is None: lastq[i] = max(q, lastq.get(i, -1))
            has = set(lastq)
            miss = back([i for i in exits if i not in has], has)          # blocks from whose start an exit is reachable without the call
            endm = {i for i in range(nb) if not ex[i] and succ[i] and all(j not in miss for j in succ[i])}
            for xk, ss in xs.items():                           # after every X site, is this call inevitable (the stores of a fill have no place among the calls of their block)
                if xk[0] == kc: continue
                if kc == FILLNAME or xk[0] == FILLNAME: ok = all(i in endm for i, q in ss)
                else: ok = all(q < lastq.get(i, -1) or i in endm for i, q in ss)
                if ok: F.after.add((xk, key))
            for i, tb, ftb, fs, cc, tail in conds:
                mt = (tb not in miss) if tb is not None else (tail is not None and hit(*tail))
                mf = (ftb not in miss) if ftb is not None else False
                if mt != mf:
                    m, x = (tb, ftb) if mt else (ftb, tb)
                    if x is not None and m is not None and any(loop.get(i) != q and any(j in has for j in lsites[q]) and enters(m, x, q) for q in xto.get(canon(x), ())): continue
                    g = (kc, ks, fs[0], fs[1], fs[2], cc if mt else _CCINV[cc]); F.guard.add(g)
                    if self.trace is not None: self.trace.setdefault(g, []).append(last[i].o)
            for i in tbls:                                  # a table branch whose targets differ: decided by a switch
                if len({j in miss for j in succ[i]}) == 2: F.guard.add((kc, ks, 'switch', None, False, 'EQ'))
            for i, q, cb, sg, fs, cc in csites:
                if not hit(cb, sg): continue
                if any(c_ is None and hit(cb2, sg2) for n, cb2, sg2, c_ in bs[i][q + 1:]): continue
                if not ex[i] and succ[i] and all(j not in miss for j in succ[i]): continue
                F.guard.add((kc, ks, fs[0], fs[1], fs[2], cc))
                if self.trace is not None: self.trace.setdefault((kc, ks, fs[0], fs[1], fs[2], cc), []).append(ins[bs[i][q][0]].o)

    # ---- one instruction
    def rv(self, st, I, n):
        if n == 15: return V(('pc', I.o + self.bias)) if self.rel else V(('A', (self.B.start + I.o + self.bias) & M32))
        return st.r[n]
    def wr(self, st, I, n, v):
        if n == 15 or n < 0: return
        if v is None: v = V(('sp', None)) if n == 13 else opq((I.o, n))
        elif self._taken is not None and n not in (13, 7, 11):         # the address of a stack position in a register (not the frame pointer)
            for a in v:
                if a[0] == 'sp': self._taken.add(a[1])
        st.r[n] = v
        if n < 4: st.f = (st.f | (1 << n)) if known(v) else (st.f & ~(1 << n))
    def use(self, st, n, F):
        if n in (13, 15) or n < 0: return
        self.consume(st.r[n], F)
        if n < 4: st.f &= ~(1 << n)
    def anchored(self, a):
        """Is the atom an address of writable data that may be a mere anchor: a section + offset of a relocatable file, or an address
        in the data of a linked file (where a section anchor and the address of the first object behind it are the same number).
        An anchor may also lie behind the end of its section (the compiler places it so that offsets in both directions reach the
        objects): in a linked executable a constant up to ANCHOR_REACH behind the end of a data section is such an address."""
        k = a[0]
        if k == 'a':
            name, sh, value, size, typ, bind = self.o.syms[a[1]]
            return isinstance(sh, int) and (typ == 'STT_SECTION' or not name or name.startswith('.L')) and self.o.kind(sh) in ('data', 'bss')
        if self.rel or k not in ('A', 'c'): return False
        if k == 'A' or self.ambv(a[1]): return self.o.kind(None, a[1]) in ('data', 'bss')
        return self.exe and _behind_data(self.o, a[1])
    def spill(self, st, n, F):
        """A register stored to the stack. Like any use - except for the address of writable data that is only put away (a section
        anchor kept in a slot): which object it stands for shows where it is used, with the offset added there. The name of the object
        that happens to lie at the anchor is a fact only when the other side refers to that object too ('weak')."""
        if n in (13, 15) or n < 0: return
        if F is not None:
            for a in st.r[n]:
                d = self.desc(a)
                if d is not None: F.val.add(('weak', d) if self.anchored(a) else d)
        if n < 4: st.f &= ~(1 << n)
    def generic(self, I, st, F):
        mem = set()                                         # the base of a memory operand is an address: maddr names what is accessed (base + displacement) - the
        for op in I.ops:                                    # base alone is no value of its own (an anchor is not the object in front of it, a pointer + offset no integer)
            if op[0] == 'm': self.maddr(I, st, op, F, store=I.k in ('st', 'vst', 'stm')); mem.add(op[1])
        for n in I.rr:
            if n not in mem: self.use(st, n, F)
        for n in I.rw: self.wr(st, I, n, None)
    def step(self, I, st, F):
        if F is not None and I.sf:
            w = self.wide.get(I.o)
            if w is not None: self.fk[I.o] = self._widekey(I, st, w)
            else:
                self.fk[I.o] = self._flagkey(I, st)
                if I.id == _ID['CMP'] and not I.cc: self._wv[I.o] = [self._word(op, st) for op in I.ops[:2]]
        self._step(I, st, F)
    def block(self, lo, hi, st, F):
        """Run a block. Conditionally executed instructions: the run with one condition (then) and the directly following run with the opposite condition (else) are executed apart and joined."""
        ins = self.ins; n = lo; self._tk.pop(lo, None)
        while n < hi:
            I = ins[n]
            if not I.cc or I.k in ('b', 'cb', 'it'):
                self.step(I, st, F); n += 1; continue
            c = I.ccv; s0 = st.copy(); m = n
            while m < hi and ins[m].cc and ins[m].ccv == c and ins[m].k not in ('b', 'cb', 'it'):
                self.step(ins[m], st, F); m += 1
                if ins[m - 1].sf: break
            oc = c + 1 if c & 1 else c - 1; other = s0
            if m < hi and ins[m].cc and ins[m].ccv == oc and ins[m].k not in ('b', 'cb', 'it') and not ins[m - 1].sf:
                other = s0.copy()
                while m < hi and ins[m].cc and ins[m].ccv == oc and ins[m].k not in ('b', 'cb', 'it'):
                    self.step(ins[m], other, F); m += 1
                    if ins[m - 1].sf: break
            B_ = ins[m] if m == hi - 1 else None
            if (B_ is not None and B_.k == 'b' and B_.cc and B_.ccv in (c, oc) and B_.flow and B_.flow[0] == 'br' and B_.flow[1] is not None
                    and not any(ins[q].sf for q in range(n, m))):
                # the `movne r7,#0 ; beq L` shape: the states of the taken path (condition false) and the fall-through (condition true) differ - passed per edge instead of joined (edge of run)
                tk, ft = (st, other) if B_.ccv == c else (other, st)
                self._tk[lo] = tk.copy()
                if ft is not st: st.r = list(ft.r); st.f = ft.f; st.s = dict(ft.s); st.sf = set(ft.sf)
                return st
            q = meet(st, other, ('cc', I.o)); st.r = q.r; st.f = q.f; st.s = q.s; st.sf = q.sf; n = m
        return st
    def spk(self, st):
        v = st.r[13]
        if len(v) == 1:
            a = next(iter(v))
            if a[0] == 'sp': return a[1]
        return None
    def num(self, F, v):
        if F is not None: F.val.add(self.desc(('c', v & M32)))

    def maddr(self, I, st, m, F, store=False, post=False):
        """Memory operand -> address value (None when unknown). Emits the access facts (field offset, global)."""
        base, index, disp = m[1], m[2], (0 if post else m[3])
        if base < 0: return None
        bv = self.rv(st, I, base); av = None
        if index >= 0:
            iv = st.r[index] if index != 15 else None
            if iv is not None and not m[5] and not m[4]:
                av = self.addv(bv, iv)
                if av is not None:
                    if index < 4: st.f &= ~(1 << index)
                    if index != base and any(self.gotrel(x, y) for x in bv for y in iv): st.r[index] = opq((I.o, 'ix', index))     # an index constant used as a GOT offset is dropped (not an integer)
            if av is None:
                if iv is not None and index != 13:                 # (lr holds values as well)
                    self.consume(iv, F)
                    if index < 4: st.f &= ~(1 << index)
        else: av = addc(bv, disp)
        if not store and av is not None:
            for a in av:
                if a[0] == 'sp' and a[1] is not None: self.spread.add(a[1] & ~3); self.spread.add((a[1] + I.w - 1) & ~3)
        if base < 4: st.f &= ~(1 << base)
        if F is not None:
            for a in (av if av is not None else bv):
                k = a[0]
                if k == 'o':
                    if a[2]: F.off.add(a[2])
                else: self.baseref(a, F)
        return av
    def gotrel(self, base, idx):
        """Is base + idx a GOT-relative computation (idx is a GOT offset - not an integer constant)."""
        if self.rel: return idx[0] in ('gotoff', 'gotslot')
        return idx[0] == 'c' and base[0] == 'A' and self.o.got is not None and base[1] == self.o.got
    def baseref(self, a, F):
        """Atoms used as the base address of a memory access (a constant of the linked file is then known to be an address)."""
        k = a[0]
        if k in ('a', 'A', 'X'):
            d = self.desc(a)
            if d is not None: F.val.add(d)
        elif k == 'c':
            d = self.desc(('A', a[1])) if not self.rel else None
            F.val.add(d if d is not None else ('c', sx(a[1], 32)))
    def wback(self, I, st, m, post):
        base = m[1]
        if base < 0 or base == 15: return
        d = post if post is not None else m[3]
        self.wr(st, I, base, addc(st.r[base], d) if isinstance(d, int) else None)
        if base < 4: st.f &= ~(1 << base)

    def call(self, I, st, F, name, handle=None):
        if F is not None:
            F.call[name] += 1
            if handle is not None: F.cref[name] = handle
            cb = cbase(name); sg = []; nw = ARGWORDS.get(cb, 12)
            for i in range(min(4, nw)):
                if st.f >> i & 1:
                    for d in self.kdescs(st.r[i], True):
                        F.arg.add((cb, i, d))
                        if d[0] != '+': sg.append((i, _keydesc(d)))     # the key of a call site: constants, strings and globals (a pointer + offset left in a register depends on register allocation)
                    self.consume(st.r[i], F)
            sp = self.spk(st)
            if sp is not None:                                  # stack arguments: the slots from sp upward that were written since the previous call, up to the first
                for k in range(0, 4 * max(0, nw - 4), 4):       # one that was not written or that the function reads back (a spilled constant next to the arguments)
                    if (sp + k) not in st.sf or (sp + k) in self.spread: break
                    v = st.s.get(sp + k)
                    if v is None or not known(v): continue
                    for d in self.kdescs(v, True):
                        F.arg.add((cb, 4 + k // 4, d))
                        if d[0] != '+': sg.append((4 + k // 4, _keydesc(d)))
            self.sites.append((I.o, cb, tuple(sorted(set(sg), key=repr)), _CCN.get(I.ccv) if I.cc else None))
        for r in (0, 1, 2, 3, 12, 14): st.r[r] = opq((I.o, r))
        st.f = 0; st.sf = set()
        if self.escaped and st.s:                                   # function that leaks the address of a local: stack slots cannot be trusted after a call (only slots holding
            g = self.gotv; lo = self.slow                           # the GOT base and the slots below every position whose address is taken - spilled registers - are kept)
            st.s = {k: v for k, v in st.s.items() if v == g or (lo is not None and k < lo)}
    def icall(self, I, st, F, reg):
        name = '(indirect)'
        if reg >= 0 and reg != 15:
            ds = [d for d in self.descs(st.r[reg]) if d[0] == 'g' or (d[0] == 'amb' and d[2][0] == 'g')]
            if len(ds) == 1: name = ds[0][1] if ds[0][0] == 'g' else ds[0][2][1]
            if reg < 4: st.f &= ~(1 << reg)
        self.call(I, st, F, name)

    def _step(self, I, st, F):
        k = I.k; ops = I.ops; R = st.r; f = I.flow
        if f is not None:
            if f[0] == 'br':
                if f[1] is None and k == 'b':                      # branch out of the function = tail call
                    if f[3] is not None and 0 <= f[3] < self.B.size: return
                    nm, h = self.callee(I)
                    s0 = st.copy() if I.cc else None; self.call(I, st, F, nm, h)
                    if s0 is not None: st.r = s0.r; st.f = s0.f; st.s = s0.s; st.sf = s0.sf
                return
            if f[0] == 'ret':
                if F is not None and st.f & 1:
                    for d in self.kdescs(R[0]): F.ret.add(d)
                if k == 'pop' or k == 'ldm':
                    for op in ops:
                        if op[0] == 'r' and 0 <= op[1] < 13: self.wr(st, I, op[1], None)
                return
            if f[0] == 'jr':
                r = f[1]
                if 0 <= r < 15 and R[r] and all(a[0] == 'o' and a[1][0] in ('pop', 'stk') for a in R[r]): return     # return through an address popped from the stack
                self.icall(I, st, F, r); return
            return                                                  # tbl
        if k == 'mov':
            if len(ops) == 2 and ops[0][0] == 'r' and ops[0][1] >= 0:
                d = ops[0][1]; s = ops[1]
                if s[0] == 'i':
                    if I.rel is not None and I.rel[0] in fcmp.MOVS: self.wr(st, I, d, V(('a', I.rel[1], sx(s[1] & 0xffff, 16))))
                    else: self.wr(st, I, d, V(('c', s[1] & M32)))
                    return
                if s[0] == 'r' and s[1] >= 0 and not s[2]:
                    self.wr(st, I, d, self.rv(st, I, s[1])); return
            return self.generic(I, st, F)
        if k == 'movt':
            d = ops[0][1]
            if I.rel is not None and I.rel[0] in fcmp.MOVS:
                if not any(a[0] == 'a' for a in R[d]): self.wr(st, I, d, None)
                return
            v = R[d]
            if v and all(a[0] == 'c' for a in v): self.wr(st, I, d, frozenset(('c', ((ops[1][1] & 0xffff) << 16) | (a[1] & 0xffff)) for a in v))
            else: self.wr(st, I, d, None)
            return
        if k == 'mvn':
            if len(ops) == 2 and ops[1][0] == 'i': self.wr(st, I, ops[0][1], V(('c', ~ops[1][1] & M32))); return
            return self.generic(I, st, F)
        if k in ('add', 'sub'):
            if len(ops) == 3: d, n, x = ops[0][1], ops[1], ops[2]
            elif len(ops) == 2: d, n, x = ops[0][1], ops[0], ops[1]
            else: return self.generic(I, st, F)
            if n[0] != 'r' or n[1] < 0 or d < 0 or (len(ops) == 3 and n[2]): return self.generic(I, st, F)
            a = self.rv(st, I, n[1]); sg = 1 if k == 'add' else -1
            if x[0] == 'i':
                r = addc(a, sg * x[1])
                if r is not None: self.wr(st, I, d, r); return
                return self.generic(I, st, F)
            if x[0] == 'r' and x[1] >= 0 and not x[2]:
                b = self.rv(st, I, x[1]); r = None
                if k == 'add': r = self.addv(a, b)
                elif len(b) == 1 and next(iter(b))[0] == 'c' and not self.ambv(next(iter(b))[1]) and (-0x8000 < sx(next(iter(b))[1], 32) < 0x8000 or all(q[0] in ('c', 'sp') for q in a)):
                    r = addc(a, -sx(next(iter(b))[1], 32))
                if r is not None:
                    self.wr(st, I, d, r)
                    for q in (n[1], x[1]):
                        if q < 4 and q != d: st.f &= ~(1 << q)
                        if q != d and 0 <= q < 13:
                            bs, ix = (a, b) if q == x[1] else (b, a)
                            if any(self.gotrel(u, w) for u in bs for w in ix): st.r[q] = opq((I.o, 'ix', q))
                    return
            return self.generic(I, st, F)
        if k == 'rsb':
            if len(ops) == 3 and ops[2][0] == 'i' and ops[1][0] == 'r' and ops[1][1] >= 0:
                a = R[ops[1][1]] if ops[1][1] != 15 else ()
                if a and all(q[0] == 'c' and not self.ambv(q[1]) for q in a): self.wr(st, I, ops[0][1], frozenset(('c', (ops[2][1] - q[1]) & M32) for q in a)); return
                if ops[2][1]: self.num(F, ops[2][1])
            return self.generic(I, st, F)
        if k == 'log':
            if len(ops) == 3: d, n, x = ops[0][1], ops[1], ops[2]
            elif len(ops) == 2: d, n, x = ops[0][1], ops[0], ops[1]
            else: return self.generic(I, st, F)
            if n[0] == 'r' and 0 <= n[1] < 15 and x[0] == 'i':
                a = R[n[1]]; c = x[1] & M32
                if a and all(q[0] == 'c' and not self.ambv(q[1]) for q in a):
                    fn = {_ID['ORR']: lambda v: v | c, _ID['AND']: lambda v: v & c, _ID['BIC']: lambda v: v & ~c & M32, _ID['EOR']: lambda v: v ^ c}.get(I.id)
                    if fn: self.wr(st, I, d, frozenset(('c', fn(q[1])) for q in a)); return
                self.num(F, c if I.id != _ID['BIC'] else c)
            return self.generic(I, st, F)
        if k == 'sh':
            amt = None; src = None
            if len(ops) == 3 and ops[2][0] == 'i' and ops[1][0] == 'r': amt, src = ops[2][1], ops[1][1]
            elif len(ops) == 2 and ops[1][0] == 'r' and ops[1][3] and ops[1][2]: amt, src = ops[1][3], ops[1][1]
            elif len(ops) == 2 and ops[1][0] == 'i': amt, src = ops[1][1], ops[0][1]
            if amt is not None and 0 <= src < 15:
                a = R[src]
                if a and all(q[0] == 'c' and not self.ambv(q[1]) for q in a):
                    fn = {_ID['LSL']: lambda v: (v << amt) & M32, _ID['LSR']: lambda v: v >> amt, _ID['ASR']: lambda v: (sx(v, 32) >> amt) & M32}.get(I.id)
                    if fn: self.wr(st, I, ops[0][1], frozenset(('c', fn(q[1])) for q in a)); return
            return self.generic(I, st, F)
        if k == 'ld':
            mi = next((i for i, op in enumerate(ops) if op[0] == 'm'), None)
            if mi is None: return self.generic(I, st, F)
            m = ops[mi]; rds = [op[1] for op in ops[:mi] if op[0] == 'r']; post = ops[mi + 1] if mi + 1 < len(ops) else None
            if I.p and I.p[0] == 'ld' and I.p[2] is not None:
                t = I.p[2]
                if I.w == 8 and len(rds) == 2: self.wr(st, I, rds[0], self.lit(t)); self.wr(st, I, rds[1], self.lit(t + 4))
                elif I.w == 4 and rds: self.wr(st, I, rds[0], self.lit(t))
                else:
                    for r in rds: self.wr(st, I, r, None)
                return
            if post is not None and post[0] != 'i':
                return self.generic(I, st, F)
            av = self.maddr(I, st, m, F, post=post is not None); vals = [None] * len(rds)
            if av is not None and len(av) == 1:
                a = next(iter(av))
                if a[0] == 'sp':
                    if a[1] is not None and I.w == 4: vals[0] = st.s.get(a[1])
                    elif a[1] is not None and I.w == 8: vals = [st.s.get(a[1]), st.s.get(a[1] + 4)]
                else:
                    vals[0] = self.load(a, I.w if I.w != 8 else 4)
                    if I.w == 8 and len(rds) == 2:
                        b = addc1(a, 4); vals[1] = self.load(b, 4) if b else None
            elif av is not None and len(av) > 1 and I.w == 4 and rds:
                ls = [self.load(a, 4) for a in av]
                if all(x is not None for x in ls) and len(frozenset().union(*ls)) <= CAP: vals[0] = frozenset().union(*ls)
            if I.wb: self.wback(I, st, m, post[1] if post is not None else None)
            stk = av is not None and all(a[0] == 'sp' for a in av)
            for r, v in zip(rds, vals):
                self.wr(st, I, r, v if v is not None else opq(('stk' if stk else 'ld', I.o, r)))
            return
        if k == 'st':
            mi = next((i for i, op in enumerate(ops) if op[0] == 'm'), None)
            if mi is None: return self.generic(I, st, F)
            m = ops[mi]; rs = [op[1] for op in ops[:mi] if op[0] == 'r']; post = ops[mi + 1] if mi + 1 < len(ops) else None
            if post is not None and post[0] != 'i': return self.generic(I, st, F)
            av = self.maddr(I, st, m, F, store=True, post=post is not None)
            spo = None
            if av is not None and len(av) == 1 and next(iter(av))[0] == 'sp': spo = next(iter(av))[1]
            stack = av is not None and all(a[0] == 'sp' for a in av)
            for i, r in enumerate(rs):
                if r < 0 or r == 15: continue
                v = R[r] if r != 13 else V(('sp', None))
                if F is not None and len(v) == 1 and av is not None:
                    a = next(iter(v))
                    if a[0] == 'c' and abs(sx(a[1], 32)) < 0x1000: self.cst.append((I.o, sx(a[1], 32), I.w if I.w != 8 else 4, _CCN.get(I.ccv) if I.cc else None))
                if stack:
                    if spo is not None and I.w in (4, 8):
                        st.s[spo + 4 * i] = v; st.sf.add(spo + 4 * i)       # sf: slots written since the previous call (whether the value is known is asked at the call)
                    elif spo is not None:
                        st.s.pop(spo & ~3, None); st.sf.add(spo & ~3)
                elif F is not None and av is not None:
                    for a in av:
                        dd = ('+', a[2] + 4 * i) if a[0] == 'o' else self.desc(a if a[0] != 'c' or self.rel else ('A', a[1]))
                        if dd is None: continue
                        for d in self.kdescs(v):
                            F.store.add((dd, I.w if I.w != 8 else 4, d))
                            if dd[0] == 'g': F.seq.append((I.o, dd[1], dd[2]))
                if stack: self.spill(st, r, F)
                else: self.use(st, r, F)
            if I.wb: self.wback(I, st, m, post[1] if post is not None else None)
            return
        if k == 'push':
            sp = self.spk(st); n = len(ops)
            for op in ops:
                if op[0] == 'r' and 0 <= op[1] < 4: st.f &= ~(1 << op[1])
            R[13] = V(('sp', None if sp is None else sp - 4 * n)); return
        if k == 'pop':
            sp = self.spk(st); n = len(ops)
            for op in ops:
                if op[0] == 'r' and 0 <= op[1] < 13: self.wr(st, I, op[1], opq(('pop', I.o, op[1])))
                elif op[0] == 'r' and op[1] == 14: R[14] = opq(('pop', I.o, 14))
            R[13] = V(('sp', None if sp is None else sp + 4 * n)); return
        if k in ('vpush', 'vpop'):
            sp = self.spk(st); R[13] = V(('sp', None if sp is None else sp + (I.x if k == 'vpop' else -I.x))); return
        if k == 'ldm':
            base = ops[0][1]; rs = [op[1] for op in ops[1:] if op[0] == 'r']; bv = R[base] if 0 <= base < 15 else ()
            o = self.inself(next(iter(bv))) if len(bv) == 1 else None
            if o is not None and I.id == _ID['LDMDB']: o -= 4 * len(rs)
            elif o is not None and I.id == _ID['LDMDA']: o -= 4 * (len(rs) - 1)
            elif o is not None and I.id == _ID['LDMIB']: o += 4
            dec = -4 * len(rs) if I.id == _ID['LDMDB'] else (-4 * (len(rs) - 1) if I.id == _ID['LDMDA'] else (4 if I.id == _ID['LDMIB'] else 0))
            if F is not None and base != 13:
                for a in bv:
                    if a[0] == 'o' and len(rs) > 1:
                        for i in range(len(rs)):
                            if a[2] + dec + 4 * i: F.off.add(a[2] + dec + 4 * i)
                    else: self.baseref(addc1(a, dec) or a, F)
            spb = self.spk(st) if base == 13 else None
            for i, r in enumerate(rs):
                v = self.lit(o + 4 * i) if o is not None else None
                if v is None and spb is not None: v = st.s.get(spb + dec + 4 * i) or opq(('stk', I.o, r)); self.spread.add(spb + dec + 4 * i)
                self.wr(st, I, r, v)
            if I.wb and base not in rs:
                self.wr(st, I, base, addc(bv, 4 * len(rs)) if (bv and I.id not in (_ID['LDMDB'], _ID['LDMDA'])) else None)
            if base < 4 and base >= 0 and base not in rs: st.f &= ~(1 << base)
            return
        if k == 'stm':
            base = ops[0][1]; rs = [op[1] for op in ops[1:] if op[0] == 'r']; bv = R[base] if 0 <= base < 15 else ()
            if base != 13:
                dec = -4 * len(rs) if I.id == _ID['STMDB'] else (-4 * (len(rs) - 1) if I.id == _ID['STMDA'] else (4 if I.id == _ID['STMIB'] else 0))
                if F is not None:
                    for a in bv:
                        if a[0] == 'o':
                            for i in range(len(rs)):
                                if a[2] + dec + 4 * i: F.off.add(a[2] + dec + 4 * i)
                        else: self.baseref(addc1(a, dec) or a, F)
                for r in rs: self.use(st, r, F)
            else:                                                   # several stores to the stack (stmib sp, {...}): same as per-slot stores
                dec = -4 * len(rs) if I.id == _ID['STMDB'] else (-4 * (len(rs) - 1) if I.id == _ID['STMDA'] else (4 if I.id == _ID['STMIB'] else 0))
                sp = self.spk(st)
                for i, r in enumerate(rs):
                    if r < 0 or r == 13 or r > 14: continue             # lr (r14) is used as a value register as well (stm sp, {r8, lr} - stack arguments)
                    if sp is not None:
                        st.s[sp + dec + 4 * i] = R[r]; st.sf.add(sp + dec + 4 * i)
                    self.spill(st, r, F)
            if I.wb: self.wr(st, I, base, addc(bv, 4 * len(rs)) if (bv and I.id not in (_ID['STMDB'], _ID['STMDA'])) else (addc(bv, -4 * len(rs)) if bv else None))
            return
        if k == 'bl':
            if ops and ops[0][0] == 'r': self.icall(I, st, F, ops[0][1]); return
            nm, h = self.callee(I); self.call(I, st, F, nm, h); return
        if k == 'icall':
            r = ops[0][1] if (ops and ops[0][0] == 'r') else -1
            if r == 15: r = ops[1][1] if (len(ops) > 1 and ops[1][0] == 'r') else -1
            self.icall(I, st, F, r); return
        if k == 'adr':
            t = I.p[2] if (I.p and I.p[0] == 'adr') else None
            if t is None: return self.generic(I, st, F)
            self.wr(st, I, ops[0][1], V(('pc', t))); return     # a place inside the function, the same value kind in a linked file and in a .o (a switch table base stays live into the case blocks)
        if k == 'cmp':
            for op in ops:
                if op[0] == 'r' and op[1] >= 0 and op[1] not in (13, 15):   # lr included: a spare register once it is saved (`ldr lr, =K ; cmp r0, lr`)
                    if F is not None:
                        for a in R[op[1]]:
                            d = self.desc(a) if a[0] in ('c', 'o') else None
                            if d is not None: F.val.add(('cmpamb', d[1]) if d[0] == 'amb' else d)
                    if op[1] < 4: st.f &= ~(1 << op[1])
                elif op[0] == 'i': self.num(F, -op[1] if I.id == _ID['CMN'] else op[1])
            return
        if k == 'vld':
            m = next((op for op in ops if op[0] == 'm'), None)
            if I.p and I.p[0] == 'ld' and I.p[2] is not None:
                self.fltlit(F, self.B.d[I.p[2]:I.p[2] + I.p[3]]); return
            if m is not None:
                av = self.maddr(I, st, m, None)
                if av is not None and len(av) == 1:
                    b = self.readat(next(iter(av)), 8 if I.mn.endswith('64') or self.dreg(I) else 4)
                    if b is not None:
                        self.fltlit(F, b); return
                self.maddr(I, st, m, F)
            return
        if k == 'vmov':
            for op in ops:
                if op[0] == 'f' and F is not None: F.flt.add(('d', struct.pack('<d', float(op[1]))) if 'f64' in I.mn else ('f', struct.pack('<f', float(op[1]))))
            return self.generic(I, st, F)
        if k in ('it', 'nop', 'cb', 'b', 'tb', 'bad'): return
        return self.generic(I, st, F)
    def dreg(self, I):
        return bool(I.ops) and I.ops[0][0] == 'r' and AC.ARM_REG_D0 <= I.ops[0][4] <= AC.ARM_REG_D0 + 31
    def fltlit(self, F, b):
        if F is None: return
        if len(b) == 4 and 0 < u32(bytes(b), 0) < 0x10000: F.val.add(('c', u32(bytes(b), 0))); return     # an integer loaded with vldr (for vcvt)
        if len(b) in (4, 8): F.flt.add(('d' if len(b) == 8 else 'f', bytes(b)))
    def readat(self, a, n):
        """Content at a read-only position (only where there is no relocation)."""
        o = self.inself(a)
        if o is not None: return self.B.d[o:o + n] if not any((o + i) in self.B.rel for i in range(0, n, 4)) else None
        O = self.o
        if a[0] == 'a':
            name, sh, value, size, typ, bind = O.syms[a[1]]
            if isinstance(sh, int) and O.kind(sh) == 'ro' and not O.reloc_in(sh, value + a[2], n): return O.read(sh, value + a[2], n)
        elif a[0] in ('A', 'c') and not self.rel and O.kind(None, a[1]) == 'ro': return O.read(None, a[1], n)
        return None

# calls that do not return (C library / C++ runtime); a call found as the last instruction of a code run is added per object (noret)
NORETURN = frozenset(('abort', 'exit', '_exit', '_Exit', 'quick_exit', '__stack_chk_fail', '__chk_fail', '__fortify_fail', '__assert_fail', '__assert_perror_fail', '__assert',
                      'pthread_exit', 'longjmp', 'siglongjmp', '_longjmp', '__longjmp_chk', '_Unwind_Resume', '__cxa_throw', '__cxa_rethrow', '__cxa_bad_cast', '__cxa_bad_typeid',
                      '__cxa_pure_virtual', '__cxa_deleted_virtual', '__cxa_throw_bad_array_new_length', '__cxa_call_unexpected', '_ZSt9terminatev', '_ZSt10unexpectedv',
                      '_ZSt17__throw_bad_allocv', '_ZSt16__throw_bad_castv', '_ZSt18__throw_bad_typeidv', '_ZSt21__throw_bad_exceptionv', '_ZSt25__throw_bad_function_callv',
                      '_ZSt19__throw_logic_errorPKc', '_ZSt20__throw_length_errorPKc', '_ZSt20__throw_out_of_rangePKc', '_ZSt24__throw_out_of_range_fmtPKcz',
                      '_ZSt24__throw_invalid_argumentPKc', '_ZSt20__throw_domain_errorPKc', '_ZSt21__throw_runtime_errorPKc', '_ZSt19__throw_range_errorPKc',
                      '_ZSt22__throw_overflow_errorPKc', '_ZSt23__throw_underflow_errorPKc', '_ZSt19__throw_ios_failurePKc', '_ZSt20__throw_system_errori',
                      '__aeabi_unwind_cpp_pr0', 'err', 'errx', 'verr', 'verrx'))
# Number of argument words (r0-r3, then the stack) of C library / compiler runtime functions with a fixed prototype: a register beyond it
# that happens to hold a constant at the call (loaded early for a later use) is no argument. Functions that take a variable number of
# arguments or floating-point values are not listed (their register use depends on the call and on the float ABI).
ARGWORDS = dict(
    strlen=1, strdup=1, strcpy=2, strcat=2, strcmp=2, strcasecmp=2, strchr=2, strrchr=2, strstr=2, strcasestr=2, strpbrk=2, strspn=2, strcspn=2, strtok=2, strsep=2,
    strncpy=3, strncat=3, strncmp=3, strncasecmp=3, strtok_r=3, strtol=3, strtoul=3, strtoll=3, strtoull=3, strtod=2, strtof=2, atoi=1, atol=1, atoll=1, atof=1,
    memset=3, memcpy=3, memmove=3, memcmp=3, bcmp=3, memchr=3, bzero=2, malloc=1, calloc=2, realloc=2, free=1, strerror=1, getenv=1, perror=1, puts=1, putchar=1,
    __strcpy_chk=3, __strcat_chk=3, __strncpy_chk=4, __strncat_chk=4, __memcpy_chk=4, __memmove_chk=4, __memset_chk=4, __fgets_chk=4,
    fopen=2, fopen64=2, fdopen=2, fclose=1, fflush=1, feof=1, ferror=1, fileno=1, ftell=1, rewind=1, fseek=3, fread=4, fwrite=4, fgets=3, fputs=2, fputc=2, fgetc=1,
    access=2, unlink=1, rmdir=1, chdir=1, opendir=1, readdir=1, closedir=1, usleep=1,
    pthread_mutex_lock=1, pthread_mutex_unlock=1, pthread_mutex_destroy=1, pthread_mutex_init=2, pthread_create=4, pthread_join=2, pthread_detach=1, pthread_cancel=1,
    sem_wait=1, sem_post=1, sem_destroy=1, sem_init=3, _Znwj=1, _Znaj=1, _ZdlPv=1, _ZdaPv=1,
    __divsi3=2, __udivsi3=2, __modsi3=2, __umodsi3=2, __aeabi_idiv=2, __aeabi_uidiv=2, __aeabi_idivmod=2, __aeabi_uidivmod=2)

_NRSCAN = {}                 # (path of the original, path of an object) -> result of noret_scan
_NORET = {}                  # id(linked original or reference object) -> names of calls that do not return (NORETURN + what the objects show)

def noret_scan(X, sis=None, L=None):
    """Calls that end a code run (`bl f` followed by data or by the end of the function): f does not return. -> {name} (clone suffix removed)."""
    c = X.__dict__.setdefault('_lint_noret', {}); out = set()
    for si in (sis if sis is not None else [i for n, i in X.func_syms()]):
        r = c.get(si)
        if r is None:
            r = c[si] = set(); B = X.body(si); it = B.items; d = B.d
            for q, (o, n, k, _) in enumerate(it):
                if k not in 'AT' or (q + 1 < len(it) and it[q + 1][2] == k and it[q + 1][0] == o + n): continue
                e = o + n
                if e - 4 < 0 or e - 4 < (it[q][0] if k == 'T' and n >= 4 else 0): continue
                if k == 'A':
                    w = u32(d, e - 4)
                    if (w & 0xff000000) != 0xeb000000: continue
                    t = (e - 4 + 8 + (sx(w & 0xffffff, 24) << 2))
                else:
                    h1, h2 = u16(d, e - 4), u16(d, e - 2)
                    if (h1 & 0xf800) != 0xf000 or (h2 & 0xc000) != 0xc000: continue
                    S = (h1 >> 10) & 1; j1 = (h2 >> 13) & 1; j2 = (h2 >> 11) & 1
                    v = (S << 24) | ((~(j1 ^ S) & 1) << 23) | ((~(j2 ^ S) & 1) << 22) | ((h1 & 0x3ff) << 12) | ((h2 & 0x7ff) << 1)
                    t = e - 4 + 4 + sx(v, 25)
                    if not h2 & 0x1000: t &= ~3
                rl = B.rel.get(e - 4); ns = ()
                if X.rel:
                    if rl is None: continue
                    sym = X.syms[rl[1]]
                    if sym[4] != 'STT_SECTION' and sym[0] and not sym[0].startswith('.L'): ns = [sym[0].split('@')[0]]
                    elif isinstance(sym[1], int): ns = X.names_at(sym[1], (sym[2] + t - (e - 4)) & ~1)
                else:
                    a = (B.start + t) & M32 & ~1; ns = X.names_at(None, a)
                if ns: r.add(cbase(fcmp._canon(list(ns), L if L is not None else (None if X.rel else X)) or sorted(ns)[0]))
        out |= r
    return out

def _sccs(nodes, succ):
    """Strongly connected components of the subgraph induced by nodes (iterative Tarjan) -> [[node...]]."""
    ns = set(nodes); idx = {}; low = {}; on = set(); stack = []; out = []; c = 0
    for r in nodes:
        if r in idx: continue
        work = [(r, 0)]
        while work:
            v, pi = work[-1]
            if pi == 0: idx[v] = low[v] = c; c += 1; stack.append(v); on.add(v)
            ss = [w for w in succ[v] if w in ns]; adv = False
            while pi < len(ss):
                w = ss[pi]; pi += 1
                if w not in idx: work[-1] = (v, pi); work.append((w, 0)); adv = True; break
                if w in on: low[v] = min(low[v], idx[w])
            if adv: continue
            work.pop()
            if work: u = work[-1][0]; low[u] = min(low[u], low[v])
            if low[v] == idx[v]:
                comp = []
                while True:
                    w = stack.pop(); on.discard(w); comp.append(w)
                    if w == v: break
                out.append(comp)
    return out

ANCHOR_REACH = 4096          # how far behind the end of a data section a section anchor may lie (the offset range of a load from an anchor)
def _behind_data(O, v):
    """Does address v lie behind the end of a writable data section of the linked file O, within the reach of a section anchor."""
    e = getattr(O, '_lint_dend', None)
    if e is None: e = O._lint_dend = [x['sh_addr'] + x['sh_size'] for i, x in enumerate(O.secs) if x['sh_addr'] and x['sh_size'] and O.kind(i) in ('data', 'bss')]
    return any(q <= v < q + ANCHOR_REACH for q in e)

def _immediate(v):
    """Does a constant (or its negation / complement) fit the immediate of a compare: ARM (8 bits rotated by an even amount) or Thumb-2 (8 bits shifted, repeated byte patterns)."""
    for x in (v & M32, -v & M32, ~v & M32):
        if x < 256: return True
        for r in range(0, 32, 2):
            if ((x << r) | (x >> (32 - r))) & M32 < 256: return True
        n = x.bit_length()
        if x >> (n - 8) << (n - 8) == x: return True
        b = x & 0xff
        if x in (b | b << 16, (b | b << 16) << 8, b * 0x01010101): return True
    return False

M64 = (1 << 64) - 1
WIDE = '/64'                 # suffix of the relation of a double-word compare
_WIDECC = dict(cmp64=('EQ', 'NE', 'HS', 'LO', 'HI', 'LS'), cmp64s=('GE', 'LT', 'HS', 'LO'))
def guard_rel(kind, K, rev, cc):
    """Flag source + condition -> normalised relation (relation, constant|None) or None. `> K` reads as `>= K+1`, unsigned `>= 1` as `!= 0`;
    without a constant only the class of the relation stays (operand order unknown: `<` and `>` are one class, `>=` and `<=` another)."""
    if kind == 'switch': return ('switch', None)
    if kind in _WIDECC:                                 # a double-word compare: the same relations over 64 bits, named apart ('u</64') - a compare of
        if cc not in _WIDECC[kind]: return None         # another width is another comparison; only the conditions whose flags the pair really sets
        cc = _CCSWAP.get(cc) if rev else cc
        if K is None:
            return (dict(EQ='==', NE='!=', LT='<', GT='<', GE='>=', LE='>=', LO='u<', HI='u<', HS='u>=', LS='u>=')[cc] + WIDE, None)
        if cc in ('EQ', 'NE'): return (('==' if cc == 'EQ' else '!=') + WIDE, sx(K & M64, 64))
        if cc in ('HS', 'LO', 'HI', 'LS'):
            u = K & M64
            if cc in ('HI', 'LS'):
                if u == M64: return (('u>' if cc == 'HI' else 'u<=') + WIDE, -1)
                u += 1
            r = 'u>=' if cc in ('HS', 'HI') else 'u<'
            if u == 1: return (('!=' if r == 'u>=' else '==') + WIDE, 0)
            return (r + WIDE, sx(u, 64))
        v = sx(K & M64, 64)
        if cc in ('GT', 'LE'):
            if v == (1 << 63) - 1: return (('>' if cc == 'GT' else '<=') + WIDE, v)
            v += 1
        return (('>=' if cc in ('GE', 'GT') else '<') + WIDE, v)
    if rev: cc = _CCSWAP.get(cc)
    if cc is None: return None
    if kind == 'cmp' or kind == 'teq':
        if kind == 'teq' and cc not in ('EQ', 'NE'): return None
        if K is None:
            r = dict(EQ='==', NE='!=', LT='<', GT='<', GE='>=', LE='>=', LO='u<', HI='u<', HS='u>=', LS='u>=').get(cc)
            return (r, None) if r else None
        if cc == 'EQ': return ('==', sx(K & M32, 32))
        if cc == 'NE': return ('!=', sx(K & M32, 32))
        if cc in ('HS', 'LO', 'HI', 'LS'):
            u = K & M32
            if cc in ('HI', 'LS'):
                if u == M32: return ('u>' if cc == 'HI' else 'u<=', -1)
                u += 1
            r = 'u>=' if cc in ('HS', 'HI') else 'u<'
            if u == 1: return ('!=' if r == 'u>=' else '==', 0)
            return (r, sx(u, 32))
        if cc in ('GE', 'LT', 'GT', 'LE', 'MI', 'PL'):
            v = sx(K & M32, 32)
            if cc in ('GT', 'LE'):
                if v == 0x7fffffff: return ('>' if cc == 'GT' else '<=', v)
                v += 1
            return ('>=' if cc in ('GE', 'GT', 'PL') else '<', v)
        return None
    if kind == 'tst':
        if cc not in ('EQ', 'NE'): return None
        return ('&==0' if cc == 'EQ' else '&!=0', None if K is None else K & M32)
    return (kind[2:] + ' ' + cc.lower(), None)      # other flag setters (shifts, float compares): the mnemonic and the condition only

_NEGREL = {'==': '!=', '<': '>=', 'u<': 'u>=', '>': '<=', 'u>': 'u<=', '&==0': '&!=0'}; _NEGREL.update({v: k for k, v in list(_NEGREL.items())})
def _negrel(rel):
    """The relation that holds exactly when rel does not (None when it has no such counterpart)."""
    w = WIDE if rel.endswith(WIDE) else ''; n = _NEGREL.get(rel[:len(rel) - len(w)])
    return n + w if n else None

def _keydesc(d):
    """Argument value as part of a call-site key: by content, not by address (the same string at two addresses is one value). A value of a
    linked file that may be an address or an integer is read as the address when that is the likelier reading."""
    if d[0] == 'amb': return d[2] if _addr_first(d[2]) else ('c', d[1])
    if d[0] == 'ps': return ('s', d[1])
    return d

def _laddr(L, name, bind):
    """Address of a name in the linked file L (the global one when several share the name; None when locals collide)."""
    g = getattr(L, '_lint_gaddr', None)
    if g is None:
        g = L._lint_gaddr = {}; L._lint_und = set()
        for n, sh, v, sz, t, bd in L.syms:
            if bd == 'STB_LOCAL' or not n: continue
            if sh == 'SHN_UNDEF': L._lint_und.add(n.split('@')[0])
            else: g.setdefault(n.split('@')[0], v & ~1 if t == 'STT_FUNC' else v)
    if bind != 'STB_LOCAL':
        return g.get(name) if name not in L._lint_und or name in g else None       # a symbol imported from outside has no address in this linked file
    c = set(L.byname.get(name, ()))
    return next(iter(c)) if len(c) == 1 else None

def _fidx(O):
    m = getattr(O, '_lint_fidx', None)
    if m is None:
        m = O._lint_fidx = {}
        for i, (n, sh, v, sz, t, bd) in enumerate(O.syms):
            if t == 'STT_FUNC' and sh != 'SHN_UNDEF' and sz: m.setdefault((sh if O.rel else None, v & ~1), i)
    return m

def raw_facts(O, si, L):
    c = O.__dict__.setdefault('_lint_facts', {}); k = (si, id(L))
    if k not in c:
        try: c[k] = Fn(O, si, L).run()
        except RecursionError: c[k] = Facts()
    return c[k]

def unit_facts(O, si, L, seen=None):
    """Fact set of a function merged with its own .part pieces."""
    c = O.__dict__.setdefault('_lint_unit', {}); k = (si, id(L))
    if k in c: return c[k]
    F = raw_facts(O, si, L).copy(); me = cbase(norm(O.syms[si][0])); seen = (seen or set()) | {si}
    for nm in list(F.call):
        h = F.cref.get(nm)
        if '.part' in nm and cbase(nm) == me and h is not None and h not in seen:
            n = F.call.pop(nm); U = unit_facts(O, h, L, seen); F.merge(U, n, ret=True); F.nparts += 1 + U.nparts
    c[k] = F; return F

# ================================================================ comparison
CATS = ('str', 'call', 'flt', 'glob', 'line', 'num', 'cnt', 'arg', 'goff', 'rb', 'follow', 'flip', 'path', 'small', 'pathv', 'off', 'ret', 'store', 'ord', 'inl', 'smid')
CATNAME = dict(str='string', call='call target', flt='float constant', glob='global / function address', line='log line number', num='integer constant', cnt='call count', arg='call argument',
               goff='global offset', rb='read-only data', follow='call always followed by', flip='call condition reversed', path='call condition', pathv='call condition (no constant)', small='small constant', off='field offset', ret='return constant', store='constant store', ord='order of global stores', inl='only in expanded body', smid='address inside a string')
GRADE = dict(str='A', call='A', flt='A', glob='A', line='A', num='B', cnt='B', arg='B', goff='B', rb='B', follow='B', flip='B', path='C', pathv='C', small='C', off='C', ret='C', store='C', ord='C', inl='C', smid='C')

def _alts(d):
    """Candidate readings of a fact value (a value of a linked file that may be an address or an integer, data that may be a short string or an address table)."""
    if not isinstance(d, tuple) or not d: return [d]
    k = d[0]
    if k == 'amb':
        a = _alts(d[2]); return (a + [('c', d[1])]) if _addr_first(d[2]) else ([('c', d[1])] + a)
    if k == 'ps': return [('s', d[1]), ('rb', b'ptr')]
    if k == 'cmpamb': return [('c', d[1])]
    if k == 'weak': return _alts(d[1])
    if k in ('c', 's', 'g', 'rb', '+'): return [d]
    out = [()]
    for x in d:
        al = _alts(x) if isinstance(x, tuple) else [x]
        out = [o + (y,) for o in out for y in al]
    return out
def _addr_first(d):
    return (d[0] in ('s', 'ps') and len(d[1]) >= 2) or (d[0] == 'g' and d[2] == 0)
def _settle(mine, other):
    """Settle an amb value: take the reading that the other side has (the default reading otherwise)."""
    uni = set()
    for d in other: uni.update(_alts(d))
    out = set()
    for d in mine:
        al = _alts(d)
        if isinstance(d, tuple) and d and d[0] == 'cmpamb' and al[0] not in uni: continue      # seen as the address used in a comparison (end pointer)
        if isinstance(d, tuple) and d and d[0] == 'weak' and not any(x in uni for x in al): continue      # an anchor that was only put away (Fn.spill)
        out.add(next((x for x in al if x in uni), al[0]))
    return out

def _path(F, other, linepos={}):
    """Path facts with ambiguous values settled against the other side -> ({(call, arguments|None, (relation, constant))}, {(call, arguments)}, {(call X, call E)})."""
    uni = {x for cb, sg in other.ckey for i, d in sg for x in _alts(d)}
    ks = {g[3] for g in other.guard if isinstance(g[3], int)} | {g[3][1] for g in other.guard if isinstance(g[3], tuple)}
    memo = {}
    def ssig(cb, sg):                                   # the __LINE__ argument of a log call is left out (compared as 'line'): a shifted line is the same site
        if sg is None: return None
        r = memo.get((cb, sg))
        if r is None:
            lp = linepos.get(cb)
            r = memo[(cb, sg)] = tuple(sorted({(i, next((x for x in _alts(d) if x in uni), _alts(d)[0])) for i, d in sg if i != lp}, key=repr))
        return r
    out = set()
    for cb, sg, kind, K, rev, cc in F.guard:
        if isinstance(K, tuple): K = K[1] if K[1] in ks else None       # a constant of the linked file that may be an address: an integer only when the other side compares with it too
        r = guard_rel(kind, K, rev, cc)
        if r is not None: out.add((cb, ssig(cb, sg), r))
    return out, {(cb, ssig(cb, sg)) for cb, sg in F.ckey}, {((x[0], ssig(*x)), (e[0], ssig(*e))) for x, e in F.after}

def _overlap(ka, kb):
    """Call keys (target, arguments) of both sides that may not name the same sites on the two sides: a key that only one side has and that
    cannot be told apart from a common key of the same target (no argument position in common, or equal values at every common position -
    a merged tail carries the values of several sites, a site whose argument is unknown lacks the position) taints that common key."""
    by = {}; out = set()
    for cb, sg in ka ^ kb: by.setdefault(cb, []).append(sg)     # (a site without any known argument is a key too: it may be any of the others)
    if not by: return out
    def D(sg):
        d = {}
        for i, v in sg: d.setdefault(i, set()).add(v)
        return d
    for cb, sg in ka & kb:
        if not sg or cb not in by: continue
        dc = D(sg)
        for u in by[cb]:
            du = D(u); c = set(dc) & set(du)
            if not c or all(dc[i] & du[i] for i in c): out.add((cb, sg)); break
    return out

def _split(F, other, linepos):
    """Fact set -> sets per category (after settling amb values)."""
    val = _settle(F.val, other.val); arg = _settle(F.arg, other.arg); store = _settle(F.store, other.store)
    c = {k: set() for k in CATS}; c['inl'] = []
    for d in val:
        if d[0] == 's': c['str'].add(d[1])
        elif d[0] == 'c': (c['small'] if abs(d[1]) <= TINY else c['num']).add(d[1])
        elif d[0] == 'g':
            c['glob'].add(d[1])
            if d[2]: c['goff'].add((d[1], d[2]))
        elif d[0] == 'rb': c['rb'].add(d[1])
    c['flt'] = set(F.flt); c['off'] = {x for x in F.off if x}
    c['ret'] = {d[1] for d in _settle(F.ret, other.ret) if d[0] == 'c'}
    for cal, i, d in arg:
        if linepos.get(cal) == i and d[0] == 'c': c['line'].add(d[1])
        elif d[0] == 'c' and abs(d[1]) <= TINY: pass
        else: c['arg'].add((cal, i, d))
    c['store'] = store
    sq = []
    for o, n, off in sorted(F.seq):
        if not sq or sq[-1] != (n, off): sq.append((n, off))
    c['ord'] = sq
    calls = collections.Counter()
    for n, v in F.call.items(): calls[cbase(n)] += v
    c['call'] = set(calls); c['cnt'] = calls
    p, c['pkey'], c['follow'] = _path(F, other, linepos)
    c['path'] = {q for q in p if q[2][1] is not None}; c['pathv'] = {q for q in p if q[2][1] is None}
    return c

def _diff(a, b):
    """-> {category: (original only, rebuilt only)} (only those that differ)."""
    out = {}
    for k in CATS:
        if k == 'cnt':
            x = sorted((n, a[k][n], b[k][n]) for n in set(a[k]) & set(b[k]) if a[k][n] != b[k][n])
            if x: out[k] = (x, [])
            continue
        if k in ('inl', 'smid', 'flip'): continue
        if k == 'ord':                                  # only the order of storing constants into the same globals differs (same behaviour; a hint that the source statements are ordered differently)
            if a[k] != b[k] and sorted(a[k]) == sorted(b[k]) and len(a[k]) == len(set(a[k])): out[k] = (a[k], b[k])
            continue
        if k == 'arg':                                  # arguments of call targets that exist on one side only or whose clone shape differs are not compared
            both = a['call'] & b['call']; x = {q for q in a[k] if q[0] in both}; y = {q for q in b[k] if q[0] in both}
        elif k in ('path', 'pathv', 'follow'):          # path facts: only for calls that both sides have (by target, and by target + the same constant arguments
            both = a['call'] & b['call']                    # where those tell the sites of a target apart)
            if any(q[0] == FILLNAME for q in a['pkey']) and any(q[0] == FILLNAME for q in b['pkey']): both = both | {FILLNAME}
            keys = (a['pkey'] & b['pkey']) - _overlap(a['pkey'], b['pkey'])
            ok = lambda q: q[0] in both and (q[1] is None or (q[1] and (q[0], q[1]) in keys))
            if k == 'follow':
                x = {q for q in a[k] if ok(q[0]) and ok(q[1])}; y = {q for q in b[k] if ok(q[0]) and ok(q[1])}
                def lean(only):                             # a pair that a more general differing pair covers (the target as a whole instead of target + arguments) is left out
                    g = lambda q: [((q[0][0], a_), (q[1][0], b_)) for a_ in {q[0][1], None} for b_ in {q[1][1], None} if (a_, b_) != (q[0][1], q[1][1])]
                    return {q for q in only if not any(h in only for h in g(q))}
                if x != y: out[k] = (sorted(lean(x - y), key=repr), sorted(lean(y - x), key=repr))
                continue
            x = {q for q in a[k] if ok(q)}; y = {q for q in b[k] if ok(q)}
            if k == 'path':                             # a call that one side decides by a switch table and the other by compares: the compare constants are not comparable
                sw = {(q[0], q[1]) for q in a['pathv'] ^ b['pathv'] if q[2][0] == 'switch'}
                x = {q for q in x if (q[0], q[1]) not in sw}; y = {q for q in y if (q[0], q[1]) not in sw}
            gen = {(q[0], q[2]) for q in x ^ y if q[1] is None}          # already said for the target as a whole: the per-argument items are left out
            x = {q for q in x if q[1] is None or (q[0], q[2]) not in gen}; y = {q for q in y if q[1] is None or (q[0], q[2]) not in gen}
        else: x, y = a[k], b[k]
        if x != y: out[k] = (sorted(x - y, key=repr), sorted(y - x, key=repr))
    if 'path' in out:                                   # the same call decided by the same comparison with a constant that is no small number, the other way round
        o, r = out['path']; rs = set(r)                 # (`< 1000` against `>= 1000`): no reading of an earlier test explains that - grade B, as a pair
        fl = [(q, (q[0], q[1], (_negrel(q[2][0]), q[2][1]))) for q in o if _negrel(q[2][0]) and abs(q[2][1]) > TINY]
        fl = [(q, n) for q, n in fl if n in rs]
        if fl:
            fo = {q for q, n in fl}; fr = {n for q, n in fl}
            out['flip'] = ([q for q, n in fl], [n for q, n in fl]); o = [q for q in o if q not in fo]; r = [q for q in r if q not in fr]
            if o or r: out['path'] = (o, r)
            else: del out['path']
    if 'str' in out:                                    # tails of another string (an address into the middle of a string: split copies, end pointers) and empty strings go to C
        alls = a['str'] | b['str']
        mid = lambda x: x == b'' or any(y != x and y.endswith(x) for y in alls)
        o, r = out['str']; mo = [x for x in o if mid(x)]; mr = [x for x in r if mid(x)]
        if mo or mr:
            o = [x for x in o if not mid(x)]; r = [x for x in r if not mid(x)]
            if o or r: out['str'] = (o, r)
            else: del out['str']
            out['smid'] = (mo, mr)
    return out

def _weight(d): return sum((100 if GRADE[k] == 'A' else (10 if GRADE[k] == 'B' else 1)) * (len(v[0]) + len(v[1])) for k, v in d.items())

_REG = {}
def registry(O, objs):
    """Functions defined by the rebuilt .o files: name (clone suffix removed) -> (object, symbol index). Used to decide whether something is an expandable 'user function' and to find bodies in other .o files."""
    k = (O.path, tuple(objs))
    if k not in _REG:
        if len(_REG) > 8: _REG.clear()
        m = {}
        for p in objs:
            X = fcmp.load(p)
            for n, i in X.func_syms():
                if '.part.' in n: continue
                m.setdefault(cbase(fcmp._canon([n], O) or n), (X, i))
        _REG[k] = m
    return _REG[k]

def compare_units(O, oi, R, ri, linepos, depth=2, reg=None):
    """Original function (oi) against rebuilt function (ri) -> (difference dict, notes).
    When the body of a call target that exists on one side only is in that side's objects, it is expanded (assuming the other side
    inlined it) and compared again. Items that occur only in the expanded body and not on the other side may be 'branches that vanished in the
    inlined copy' and are demoted to grade C (inl)."""
    Fo = unit_facts(O, oi, O); Fr = unit_facts(R, ri, O); notes = []; Eo = Facts(); Er = Facts()
    d = _diff(_split(Fo, Fr, linepos), _split(Fr, Fo, linepos))
    nopath = Fo.nparts != Fr.nparts                     # split differently (.part pieces): the conditions of the two sides are not comparable
    for _ in range(depth):
        if 'call' not in d: break
        ao, ar = d['call']; Fo2, Fr2 = Fo.copy(), Fr.copy(); did = []
        for side, names, F, X, E, oth in (('original', ao, Fo2, O, Eo, 1), ('rebuilt', ar, Fr2, R, Er, 0)):
            for nm in names:
                if reg is not None and nm not in reg: continue                      # not a user function (libc and the like)
                hs = [(X, h) for k, h in F.cref.items() if cbase(k) == nm]
                if not hs and X is R and reg is not None and nm in reg: hs = [reg[nm]]   # function defined in another .o
                if not hs: continue
                U = unit_facts(hs[0][0], hs[0][1], O); su = _split(U, Fo if oth == 0 else Fr, linepos)
                # evidence: items that exist on the other side only (strings, globals, calls, lines, large constants) are in this body = the other side inlined this function
                if not any(x in su[k] for k in ('str', 'glob', 'call', 'line', 'num') if k in d for x in d[k][oth]): continue
                n = sum(F.call.pop(k, 0) for k in list(F.call) if cbase(k) == nm)
                F.merge(U, n); E.merge(U, n); did.append('expanded the body of %s on the %s side' % (side, _base(nm)))
        if not did: break
        d = _diff(_split(Fo2, Fr2, linepos), _split(Fr2, Fo2, linepos)); Fo, Fr = Fo2, Fr2; notes += did
    if notes or nopath: d.pop('path', None); d.pop('pathv', None); d.pop('follow', None); d.pop('flip', None)             # likewise after expanding an inlined body (conditions inside the body are relative to its own entry)
    if notes:                                           # one-sided item that came from the expanded body -> inl
        so = _split(Eo, Fr, linepos); sr = _split(Er, Fo, linepos); inl_o = []; inl_r = []
        for k in list(d):
            if k in ('cnt', 'ord', 'inl', 'smid', 'follow', 'flip', 'path', 'pathv'): continue
            a, b = d[k]
            ea = [x for x in a if x in so[k]]; eb = [x for x in b if x in sr[k]]
            if not ea and not eb: continue
            inl_o += ['%s %s' % (CATNAME[k], _fmt_item(k, x)) for x in ea]; inl_r += ['%s %s' % (CATNAME[k], _fmt_item(k, x)) for x in eb]
            a = [x for x in a if x not in ea]; b = [x for x in b if x not in eb]
            if a or b: d[k] = (a, b)
            else: del d[k]
        if inl_o or inl_r: d['inl'] = (inl_o, inl_r)
    return d, notes

def same_args(O, oi, R, ri, linepos):
    """Constant call arguments that the original function (oi) and the rebuilt one (ri) both pass: {(callee, position, value)} - small
    constants included, which are no finding when they differ (they move between registers and merged tails too easily). They serve
    the comparison of two rebuilds: an edit after which one of them is gone moved a call away from the original (0 -> a pointer)."""
    Fo = unit_facts(O, oi, O); Fr = unit_facts(R, ri, O)
    pick = lambda s: {q for q in s if q[2][0] == 'c' and linepos.get(q[0]) != q[1] and q[0] != '__stack_chk_fail'}      # (a call the compiler adds; it takes no argument)
    return pick(_settle(Fo.arg, Fr.arg)) & pick(_settle(Fr.arg, Fo.arg))

def line_positions(O, sis):
    """Argument position of __LINE__ in log functions: per call target, the position 'where many different integers arrive' (statistics of the original)."""
    st = {}
    for si in sis:
        for cal, i, d in raw_facts(O, si, O).arg:
            v = d[1] if d[0] in ('c', 'amb') else None
            if v is not None and 1 < v < 100000: st.setdefault(cal, {}).setdefault(i, set()).add(v)
    pos = {}
    for cal, m in st.items():
        i, vs = max(m.items(), key=lambda kv: len(kv[1]))
        if len(vs) >= 8: pos[cal] = i
    return pos

def _fmt_item(k, x):
    if k in ('str', 'smid'): return repr(bytes(x).decode('utf-8', 'replace'))[:70]
    if k in ('num', 'small', 'off', 'ret', 'line'): return ('%d' % x) if abs(x) < 4096 or k == 'line' else ('%d(0x%x)' % (x, x & M32))
    if k == 'flt': return '%s%r' % ('' if x[0] == 'd' else '(float)', struct.unpack('<d' if x[0] == 'd' else '<f', x[1])[0])
    if k == 'cnt': return '%s %d→%d' % x
    if k in ('goff', 'ord'): return '%s+%d' % x if x[1] else x[0]
    if k == 'inl': return x[:70]
    if k == 'rb': return bytes(x).hex()
    if k == 'arg': return '%s(arg%d=%s)' % (x[0], x[1], _fmt_desc(x[2]))
    if k == 'follow': return '%s after %s' % (_fmt_key(x[1]), _fmt_key(x[0]))
    if k in ('path', 'pathv', 'flip'):
        if x[2][0] == 'switch': return '%s by switch' % x[0]
        rel, K = x[2]; wide = rel.endswith(WIDE)
        if wide: rel = rel[:-len(WIDE)]
        return '%s when %s%s%s' % (_fmt_key(x[:2]), '(64-bit) ' if wide else '', rel,
                                   '' if K is None and not rel[:1] in '=!<>u' else (' ?' if K is None else (' %d' % K if abs(K) < 4096 else ' 0x%x' % (K & (M64 if wide else M32)))))
    if k == 'store': return '%s←%s' % ('+0x%x' % x[0][1] if x[0][0] == '+' else _fmt_desc(x[0]), _fmt_desc(x[2]))
    return str(x)
def _fmt_key(k): return k[0] + ('' if k[1] is None else '(%s)' % ','.join('arg%d=%s' % (i, _fmt_desc(d)) for i, d in k[1]))
def _fmt_desc(d):
    if d[0] == 'c': return '%d' % d[1]
    if d[0] == 's': return repr(bytes(d[1]).decode('utf-8', 'replace'))[:40]
    if d[0] == 'g': return d[1] + ('+%d' % d[2] if d[2] else '')
    if d[0] == '+': return '+0x%x' % d[1]
    return str(d)

def top_grade(d):
    g = [GRADE[k] for k in d]
    return min(g) if g else None

def lint_obj(orig, obj, names=None, all_funcs=False, linepos=None, peers=None, same=False):
    """Original ELF against a rebuilt .o (or linked file): semantic differences per function.
    -> [dict(name, oname, grade (fcmp grade), top (A/B/C/None), diff={category: (original only, rebuilt only)}, notes)]  (default: only functions whose bytes differ)
    With same=True each row also lists the constant call arguments both sides pass (same_args, as text)."""
    O = fcmp.load(orig); R = fcmp.load(obj); res = fcmp.compare_obj(orig, obj); out = []
    nr = set(_NORET.get(id(O), ()))                      # calls that do not return, as the original and the rebuilt objects show them (scanned once per file)
    for p_ in [orig] + sorted(set(peers or []) | {obj}):
        k_ = (O.path, p_)
        if k_ not in _NRSCAN:
            if len(_NRSCAN) > 400: _NRSCAN.clear()
            _NRSCAN[k_] = frozenset(noret_scan(O if p_ == orig else (R if p_ == obj else fcmp.load(p_)), L=O))
        nr |= _NRSCAN[k_]
    _NORET[id(O)] = frozenset(nr)
    rows = [x for x in res['funcs'] if x['grade'] in ('match', 'align', 'diff') and not x.get('foreign')]
    oidx = {}
    for x in rows:
        c = [i for i in O.funcs.get(x['oname'], ()) if (O.syms[i][2] & ~1) == x['oaddr']]
        if c: oidx[x['name']] = c[0]
    if linepos is None: linepos = line_positions(O, sorted(set(oidx.values())))
    want = set(names) if names else None
    reg = registry(O, sorted(set(peers or []) | {obj}))
    badpart = {cbase(x['name']) for x in rows if '.part.' in x['name'] and x['grade'] == 'diff'}
    for x in rows:
        if want is not None and x['name'] not in want and fcmp.nclone(x['name']) not in want and cbase(x['name']) not in want and _base(x['name']) not in want: continue
        if x['name'] not in oidx: continue
        if '.part.' in x['name'] and want is None: continue           # pieces are looked at merged into the body
        if not all_funcs and want is None and x['grade'] != 'diff' and cbase(x['name']) not in badpart: continue
        d, notes = compare_units(O, oidx[x['name']], R, x['si'], linepos, reg=reg)
        out.append(dict(name=x['name'], oname=x['oname'], grade='renum' if x['renum'] else x['grade'], top=top_grade(d), diff=d, notes=notes,
                        partdiff=x['grade'] != 'diff' and cbase(x['name']) in badpart,
                        osize=x['osize'], rsize=x['rsize'], at=x.get('at'), why=x.get('why')))
        if same: out[-1]['same'] = sorted('%s(arg%d=%d)' % (c, i, v[1]) for c, i, v in same_args(O, oidx[x['name']], R, x['si'], linepos))
    return out

def _base(sym):
    s = _CL.sub('', sym); m = re.match(r'_ZL?(\d+)', s)
    if m: n = int(m.group(1)); i = m.end(); return s[i:i + n]
    return s

def keyset(d, grades='AB'):
    """Difference dict -> set of items for comparison {(category, side, item text)} - used for the 'moved away from the original' verdict around an apply."""
    s = set()
    for k, (a, b) in d.items():
        if GRADE[k] not in grades: continue
        if k == 'ord': s.add((k, 'o', '→'.join(_fmt_item(k, x) for x in a))); continue
        for x in a: s.add((k, 'o', _fmt_item(k, x) if k != 'cnt' else x[0]))
        for x in b: s.add((k, 'r', _fmt_item(k, x)))
    return s

def findings(orig, obj, all_funcs=False, linepos=None, peers=None):
    """{function name (clone number removed): [[category, side, item], ...]} - a summary that can be stored as JSON (grades A and B only)."""
    out = {}
    for r in lint_obj(orig, obj, all_funcs=all_funcs, linepos=linepos, peers=peers):
        ks = sorted(keyset(r['diff']))
        if ks: out[fcmp.nclone(r['name'])] = [list(k) for k in ks]
    return out

def state(orig, obj):
    """Semantic state of one rebuilt .o for comparing a candidate edit with the baseline -> {function (clone number removed):
    [lint A/B items [[category, side, item], ...], constant call arguments shared with the original [text, ...]]} of the functions that
    do not match (a function that is not listed matches). Plain lists: the result of a compile job is stored as JSON."""
    return {fcmp.nclone(r['name']): [sorted(list(k) for k in keyset(r['diff'])), r.get('same', [])] for r in lint_obj(orig, obj, same=True)}

def moved_away(before, after):
    """Did a candidate (after) move functions away from the original compared with the baseline (before)? Both are state() results.
    -> [(function, [(category, side, item), ...])]: per function that does not match after the candidate, the lint A/B items it gained
    and the constant call arguments it no longer shares with the original (category 'arg', side 'o': the original passes the
    constant, the candidate does not any more). Items the baseline already has are not counted; a function that matches after the
    candidate is fine whatever it was before."""
    out = []
    for fn, (keys, same) in after.items():
        b = before.get(fn)
        new = {tuple(k) for k in keys} - ({tuple(k) for k in b[0]} if b else set())
        if b: new |= {('arg', 'o', x) for x in set(b[1]) - set(same)}
        if new: out.append((fn, sorted(new)))
    return out

def fmt_row(r, v=False, mingrade='C'):
    L = []; d = r['diff']
    shown = [k for k in CATS if k in d and GRADE[k] <= mingrade]
    if not shown and not v: return L
    L.append('[%s] %-52s %-5s %s/%s B%s' % (top_grade({k: d[k] for k in shown}) or '-', r['name'][:52], r['grade'], r['osize'], r['rsize'],
                                            '  (' + '; '.join(r['notes']) + ')' if r['notes'] else ''))
    for k in shown:
        a, b = d[k]
        if k == 'cnt': L.append('      %s %-12s %s' % (GRADE[k], CATNAME[k], ', '.join(_fmt_item(k, x) for x in a[:8]) + (' …' if len(a) > 8 else ''))); continue
        if k == 'ord': L.append('      %s %-12s original %s | rebuilt %s' % (GRADE[k], CATNAME[k], '→'.join(_fmt_item(k, x) for x in a[:8]), '→'.join(_fmt_item(k, x) for x in b[:8]))); continue
        s = '      %s %-12s' % (GRADE[k], CATNAME[k])
        if a: s += ' original only: ' + ', '.join(_fmt_item(k, x) for x in a[:8]) + (' …(%d)' % len(a) if len(a) > 8 else '')
        if b: s += ' | rebuilt only: ' + ', '.join(_fmt_item(k, x) for x in b[:8]) + (' …(%d)' % len(b) if len(b) > 8 else '')
        L.append(s)
    return L

def dump(O, si, L=None):
    F = unit_facts(O, si, L if L is not None else O); out = []
    for k in ('val', 'flt', 'off', 'arg', 'ret', 'store', 'guard', 'after'):
        out.append('  %-6s %s' % (k, sorted(getattr(F, k), key=repr)))
    out.append('  call   %s' % dict(F.call)); return '\n'.join(out)

# ================================================================ per target (uses the build copy of status - the source tree is read only)
def _stale(t):
    """Does the status build copy differ from the current sources (True when the sources changed or products are missing)."""
    import fnmatch, filecmp; from . import status
    root = status.root_of(t); src = status.C.sources + '/' + t['dir']
    if not os.path.isdir(root) or not status.objs_of(t): return True
    for d, ds, fs in os.walk(src):
        ds[:] = [x for x in ds if not any(fnmatch.fnmatch(x, p) for p in status.SKIP)]
        rel = os.path.relpath(d, src)
        for f in fs:
            if any(fnmatch.fnmatch(f, p) for p in status.SKIP) or f.endswith(('.o', '.pyc')): continue
            a = os.path.join(d, f); b = os.path.join(root, rel, f)
            if not os.path.exists(b) or not filecmp.cmp(a, b, shallow=False): return True
    return False

def target_objs(name, build=None, log=print):
    """Target (status name) -> (path of the original, [.o], status target). build=None: rebuild only when the copy is stale, True: always, False: never."""
    from . import status
    t = status.BYNAME[name]
    status.use_copy(t, exclusive=True)                    # commands started together: one checks and rebuilds, the others wait and find the copy fresh
    if build or (build is None and _stale(t)):
        if log: log('  %s: building the copy (%s) ...' % (name, 'requested' if build else 'sources changed'))
        r = status.build(t)
        if log: log('  %s: built in %.0f s, rc %d' % (name, r['sec'], r['rc']))
    status.use_copy(t)                                    # kept (shared) while this process reads the .o files
    return status.EB + '/' + t['prod'][0][0], status.objs_of(t), t

def lint_target(name, funcs=None, all_funcs=False, build=None, log=print):
    """-> [(CU name, row dict)] - by default only functions whose bytes differ."""
    orig, objs, t = target_objs(name, build, log); out = []
    for o in objs:
        for r in lint_obj(orig, o, funcs, all_funcs=all_funcs, peers=objs): out.append((os.path.basename(o)[:-2], r))
    return out

def summary(rows):
    """[(CU, row)] -> dict(n, A, B, C, none, cats={category: number of functions})"""
    c = collections.Counter(r['top'] or 'none' for _, r in rows); cats = collections.Counter(k for _, r in rows for k in r['diff'])
    return dict(n=len(rows), A=c['A'], B=c['B'], C=c['C'], none=c['none'], cats=dict(cats))

def fmt_target(name, rows, v=False, mingrade='C'):
    L = []; s = summary(rows)
    for cu, r in sorted(rows, key=lambda x: (x[1]['top'] or 'Z', x[0], x[1]['name'])):
        for l in fmt_row(r, v, mingrade): L.append(('%-14s ' % cu[:14] if l.startswith('[') else ' ' * 15) + l)
    L.append('%s: %d differing functions - candidate behaviour differences A %d / B %d / C (reference) %d / none %d   functions per category: %s' % (
        name, s['n'], s['A'], s['B'], s['C'], s['none'], ' '.join('%s %d' % (CATNAME[k], s['cats'][k]) for k in CATS if k in s['cats']) or '-'))
    return '\n'.join(L)

if __name__ == '__main__':
    a = [x for x in sys.argv[1:] if not x.startswith('-')]
    if len(a) < 2: print(__doc__); sys.exit(1)
    rows = lint_obj(a[0], a[1], a[2:] or None, all_funcs='-a' in sys.argv)
    for r in rows:
        for l in fmt_row(r, v='-v' in sys.argv): print(l)
        if '-d' in sys.argv:
            O = fcmp.load(a[0]); R = fcmp.load(a[1])
            oi = [i for i in O.funcs.get(r['oname'], ())][0]
            print(' original'); print(dump(O, oi)); print(' rebuilt'); print(dump(R, [i for n, i in R.func_syms() if n == r['name']][0], O))
    n = collections.Counter(r['top'] or '-' for r in rows)
    print('%d functions: A %d / B %d / C %d / none %d' % (len(rows), n['A'], n['B'], n['C'], n['-']))
