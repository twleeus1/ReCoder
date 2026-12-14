"""why - what kind of difference keeps a rebuilt function from matching the original (`recoder why`).

`recoder cmp -d` says how far a function is from the original (d, bt, pool); it does not say what kind of difference it is. This
module reads both bodies as instructions (capstone), makes them comparable step by step - registers left out, stack offsets left
out, blocks allowed to stand elsewhere - and says which of these steps explains how much of the difference:

  align     only alignment / padding (the grade of the comparer)
  pool      the same instructions and branch targets; literals stand in another order in the pool
  regs      the same instructions with other registers (register allocation); the substitutions are named
  slots     the same instructions with other sp offsets (spill slots / locals in another order, a frame of another size)
  layout    the same instructions in blocks that stand in another order: moved stretches, inverted conditional branches,
            unconditional jumps one side alone has
  order     the same instructions in another order inside a block (statement / store order, scheduling)
  ifconv    conditional execution on one side where the other has a branch (Thumb `it` blocks, conditional ARM instructions)
  tail      a tail - the instructions in front of an unconditional jump or return - that one side has more often than the other
            (cross jumping / tail merging), and calls one side has more of: told apart (tail_verdict) into merged tails - every
            path still sets its arguments, one call serves them: the same calls - and calls that are missing
  sign      instructions whose meaning depends on the signedness differ in number (signs.py)
  data      paired instructions that reach the same static object through another offset from its anchor: the static data of
            the unit is laid out another way (an object in between has another size, the objects stand in another order) - the
            cause is outside the function, and usually one cause for a group of functions
  const     paired instructions that differ in a constant or in the symbol they name (a candidate behaviour difference: `recoder lint`)
  struct    what none of the above explains: instructions only one side has. The first of them is shown

How it is done. Each body becomes a list of tokens, one per instruction (padding and literal-pool words left out; a literal load
carries what it loads, a call its target, a movw / movt pair the address it builds). The tokens are compared on a key without
register names and sp offsets: an ordered alignment gives the instructions that stand in place, further rounds over what is left
give the stretches that stand elsewhere (moved), and what is still left is paired by position on a looser key (constants,
conditions) or belongs to one side only. Every paired instruction is then looked at exactly: the same, another register, another
sp offset. The shares are counts of instructions; the kind with the largest share is the primary kind, `pure` when nothing else
has a share. The first difference in address order is shown, and the stretches that differ by size (spans): the first one can
be the consequence of a later one. An aid for choosing what to try, not a proof - the comparer (fcmp) alone decides whether a
function matches.

Hints: per kind a few lines of advice. The packaged ones (knowledge/why.toml) are general; a project adds its own - the numbered
solutions of its notes - in the file `[knowledge] why` of its configuration (default: <project>/.recoder/knowledge/why.toml).

  classify(A, B, L=None, lines=None) -> dict   two fcmp.Body (original, rebuild)
  explain(orig, obj, names=None, ...)  -> [dict]  the functions of an object that differ
  fmt(row, hints, v=False)             -> text lines
Needs capstone."""
import os, re, bisect, collections, difflib
from . import fcmp

try:
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM, CS_MODE_THUMB
    from capstone import arm_const as _AC
    HAVE = True
except Exception:                                   # pragma: no cover
    HAVE = False

VERSION = 1
KINDS = ('align', 'pool', 'regs', 'slots', 'layout', 'order', 'ifconv', 'tail', 'sign', 'data', 'const', 'struct')
PURE = 0.9              # share from which a kind alone names the function
CAUSE = 0.2             # share of instructions only one side has (struct + tail), or of conditional execution one side alone has (ifconv), from which it names the function, whatever else has more
SHOW = 6                # items a detail line names
MINMOVE = 2             # instructions a stretch must have to count as moved (a single equal instruction elsewhere says nothing)
ROUNDS = 8

_CC = {1: 'eq', 2: 'ne', 3: 'hs', 4: 'lo', 5: 'mi', 6: 'pl', 7: 'vs', 8: 'vc', 9: 'hi', 10: 'ls', 11: 'ge', 12: 'lt', 13: 'gt', 14: 'le'}
_INV = {'eq': 'ne', 'ne': 'eq', 'hs': 'lo', 'lo': 'hs', 'mi': 'pl', 'pl': 'mi', 'vs': 'vc', 'vc': 'vs', 'hi': 'ls', 'ls': 'hi', 'ge': 'lt', 'lt': 'ge', 'gt': 'le', 'le': 'gt'}

_MD = {}
def _md(thumb):
    m = _MD.get(thumb)
    if m is None: m = _MD[thumb] = Cs(CS_ARCH_ARM, CS_MODE_THUMB if thumb else CS_MODE_ARM); m.detail = True
    return m

class Ins:
    """One instruction (or jump-table / label word) of a body.
      i, off, n   item index, offset in the function, bytes
      mn, cc, sf  mnemonic without condition, condition ('' = always), sets the flags
      ops         operands: ('r', name[, shift, amount]) ('i', value) ('m', base, index, disp, shift) ('L', names) ('x', text)
      kind        op | br (branch inside the function) | call (bl / blx / a branch out of the function) | ld (literal load) | adr |
                  tb (table branch) | J (table entry / label word) | ret
      to          offset the branch / table entry leads to (inside the function)
      sym         what a call, literal load, movw / movt or label word names: ('n', name, offset) ('s', string) ('v', value) ('f', offset) ...
      it          Thumb: position in an `it` block (0 = the `it` itself, 1.. = its instructions), else None"""
    __slots__ = ('i', 'off', 'n', 'mn', 'cc', 'sf', 'ops', 'kind', 'to', 'sym', 'text', 'it', 'wb', 'addr')
    def __repr__(self): return '<+0x%x %s>' % (self.off, self.text)

# ---------------------------------------------------------------- reading a body
def _names_key(names, L, off=0):
    n = fcmp._canon(list(names), L)
    return ('n', n, off)

def _ro_key(X, sec, addr, names=None, off=0, L=None):
    """Read-only data: its bytes up to the first NUL (a string, whatever it is called on either side - a string constant and a
    named constant array with the same text are the same place to the comparer); what does not read as text by its name."""
    s = X.o.cstr(sec, addr)
    if s is None: return ('a', 'ro')
    s = bytes(s[:120])
    if names and not (s and (0x20 <= s[0] < 0x7f or s[0] in (9, 10, 13, 0x1b) or s[0] >= 0x80)): return _names_key(names, L, off)
    return ('s', s)

def _addr_key(X, L, W):
    """What the address W of a linked file names."""
    w = W & ~1; k = X.o.kind(None, W)
    if X.start <= w < X.start + X.size and k == 'text': return ('f', w - X.start)
    ns = X.o.names_at(None, W) or (X.o.names_at(None, w) if k == 'text' else ())          # (bit 0 of the address of a Thumb function)
    c = None if ns else X.o.containing(None, W)
    if k == 'ro': return _ro_key(X, None, W, ns or (c[0] if c else None), c[1] if c else 0, L)
    if ns: return _names_key(ns, L)
    if c: return _names_key(c[0], L, c[1])
    if k in ('data', 'bss'):
        c = X.o.nearest(None, W)
        if c: return _names_key(c[0], L, c[1])
    return ('a', k)

def _rel_key(X, L, si, k):
    """What symbol si + k of a relocatable object names (fcmp.Pair.desc, with one name per target)."""
    d = fcmp.Pair.desc(None, X, si, k)
    if d[0] == 'n':
        name, sh, value, size, typ, bind = X.o.syms[si]
        if isinstance(sh, int) and X.o.kind(sh) == 'ro': return _ro_key(X, sh, value + k, d[1], d[2], L)
        return _names_key(d[1], L, d[2])
    if d[0] == 'f':
        t = d[1]
        if t is None: return ('f', None)
        o = X.items[X.keep[t[0]]][0] + t[1] if t[0] < len(X.keep) else X.size
        return ('f', o)
    if d[0] == 's': return ('s', bytes((d[1] or b'')[:120]))
    if d[0] == 'u':
        name, sh, value, size, typ, bind = X.o.syms[si]
        if isinstance(sh, int) and X.o.kind(sh) == 'ro': return _ro_key(X, sh, value + k)
        if isinstance(sh, int) and X.o.kind(sh) in ('data', 'bss'):
            c = X.o.nearest(sh, value + k)
            if c: return _names_key(c[0], L, c[1])
        return ('a', d[1])
    return ('a', None)

def _word_key(X, L, off, plain=()):
    """What the 4-byte word at offset off of the body is: a constant, or what the address in it names. plain: values the other
    side has as constants without a relocation - in a linked file such a value is taken as that constant, not as an address."""
    if off < 0 or off + 4 > len(X.d): return ('v', None)
    W = fcmp.u32(X.d, off); r = X.rel.get(off)
    if r is not None:
        t, si, ad = r; k = fcmp.sx(W, 32) if ad is None else ad
        if t in (fcmp.R_ABS32, fcmp.R_TARGET1): return _rel_key(X, L, si, k)
        return ('rel', t, _rel_key(X, L, si, 0))
    if not X.o.rel and W >= 0x1000 and W not in plain and X.o.in_image(W): return _addr_key(X, L, W)
    return ('v', W)

def _word_addr(X, off, plain=()):
    """Where the address in the 4-byte word at offset off of the body points: ('abs', address) in a linked file, ('sec', section,
    offset) in a relocatable object; None when the word is no address."""
    if off < 0 or off + 4 > len(X.d): return None
    W = fcmp.u32(X.d, off); r = X.rel.get(off)
    if r is not None:
        t, si, ad = r
        if t not in (fcmp.R_ABS32, fcmp.R_TARGET1): return None
        sy = X.o.syms[si]
        return ('sec', sy[1], sy[2] + (fcmp.sx(W, 32) if ad is None else ad)) if isinstance(sy[1], int) else None
    if not X.o.rel and W >= 0x1000 and W not in plain and X.o.in_image(W): return ('abs', W)
    return None

def _object_at(X, addr, disp):
    """The static object an address + displacement lies in -> (names without numbers, offset inside it, what tells it apart: the
    text of read-only data, else its size) | None when it is in no data section or nothing names the place."""
    if addr is None: return None
    sec, a = (None, addr[1] + disp) if addr[0] == 'abs' else (addr[1], addr[2] + disp)
    k = X.o.kind(sec, a) if sec is None else X.o.kind(sec)
    if k not in ('data', 'bss', 'ro'): return None
    ns = X.o.names_at(sec, a); off = 0; a0 = a
    if not ns:
        c = X.o.containing(sec, a)
        if c: ns, off, a0 = c[0], c[1], a - c[1]
    if not ns:
        if k != 'ro': return None
        s = X.o.cstr(sec, a)
        return (frozenset(), 0, bytes(s[:64])) if s else None
    tell = bytes((X.o.cstr(sec, a0) or b'')[:64]) if k == 'ro' else X.o._size.get((sec, a0), 0)
    return (frozenset(fcmp.norm(n) for n in ns), off, tell)

def _basedisp(x):
    """(base register, displacement) of an instruction that adds a constant to a register or reaches memory at register + constant."""
    if x.mn in ('add', 'sub', 'adds', 'subs', 'addw', 'subw') and len(x.ops) == 3 and x.ops[1][0] == 'r' and len(x.ops[1]) == 2 and x.ops[2][0] == 'i':
        return x.ops[1][1], x.ops[2][1] if x.mn.startswith('add') else -x.ops[2][1]
    for p in x.ops:
        if p[0] == 'm' and p[1] and p[2] is None and isinstance(p[3], int): return p[1], p[3]
    return None

def _anchor_of(I, j, reg):
    """The address the register holds at instruction j: that of the nearest literal load / movw-movt in front of it into that
    register, when nothing else writes the register in between (a straight reading of the text - no data flow). An index added
    to the register itself (`add r3, r3, ip, lsl #2`) leaves it the address of the same object."""
    for q in range(j - 1, -1, -1):
        y = I[q]
        if y.ops and y.ops[0] == ('r', reg) and y.mn not in ('cmp', 'cmn', 'tst', 'teq', 'str', 'strb', 'strh', 'strd', 'push', 'vstr', 'bl', 'blx', 'b', 'cb'):
            if y.mn == 'add' and len(y.ops) == 3 and y.ops[1] == ('r', reg) and y.ops[2][0] == 'r': continue
            return y.addr if (y.kind == 'ld' or y.mn in ('movw', 'movt')) else None
    return None

def _first_use(I, j, n=16):
    """The first instruction behind the address load I[j] that reaches memory at (or adds a constant to) the loaded register -
    through an index added to it and a copy of it too -> the displacement, or None when the register is written or the
    straight line ends first."""
    regs = {I[j].ops[0][1]} if I[j].ops and I[j].ops[0][0] == 'r' else set()
    for y in I[j + 1:j + 1 + n]:
        if not regs or y.kind in ('br', 'ret', 'tb', 'J'): return None
        bd = _basedisp(y)
        if bd and bd[0] in regs: return bd[1]
        for p in y.ops:
            if p[0] == 'm' and p[1] in regs and p[2] is None and p[3] == 0: return 0
        rd = y.ops[0][1] if y.ops and y.ops[0][0] == 'r' else None
        if y.kind == 'call': regs -= {'r0', 'r1', 'r2', 'r3', 'ip', 'r12', 'lr'}; continue
        if rd is None or y.mn in ('cmp', 'cmn', 'tst', 'teq', 'str', 'strb', 'strh', 'strd', 'push', 'vstr'): continue
        if y.mn in ('movw', 'movt') and rd in regs and y.addr is not None: continue                      # (the other half of the same address)
        if y.mn == 'add' and len(y.ops) == 3 and y.ops[1][0] == 'r' and y.ops[1][1] in regs and y.ops[2][0] == 'r': regs.add(rd); continue
        if y.mn == 'mov' and len(y.ops) == 2 and y.ops[1][0] == 'r' and len(y.ops[1]) == 2 and y.ops[1][1] in regs: regs.add(rd); continue
        regs.discard(rd)
    return None

_CALLEE_SAVED = frozenset(('r4', 'r5', 'r6', 'r7', 'r8', 'sb', 'r9', 'sl', 'r10', 'fp', 'r11'))
def _movpairs(X, I):
    """The movw / movt pairs of a body: {index of either half: (index of the movw, index of the movt)}. A movt belongs to the
    nearest movw in front of it whose value its register holds, with nothing else writing that register in between: the two
    usually stand together, but the low half may be made in one register and copied (`movw r2; mov r3, r2; movt r3`), and
    instructions - a call too, for a register a call keeps - may stand between them. What a register holds is forgotten where
    the straight line ends (an unconditional jump, a return, a table branch). A movw without a movt is a 16-bit constant."""
    out = {}; last = {}
    for j, x in enumerate(I):
        if x.kind in ('ret', 'tb', 'J') or (x.kind == 'br' and x.cc == ''): last.clear(); continue
        if x.kind == 'br': continue
        if x.kind == 'call':
            for r in [r for r in last if r[1] not in _CALLEE_SAVED]: del last[r]
            continue
        m = fcmp.movkey(X, x.i) if x.kind == 'op' else None
        rd = x.ops[0] if x.ops and x.ops[0][0] == 'r' else None
        if m and m[0] == 'mw': last[rd] = j; continue
        if m and m[0] == 'mt':
            k = last.pop(rd, None)
            if k is not None and j - k <= 48:
                out[j] = (k, j)
                if k not in out: out[k] = (k, j)
            continue
        if rd is not None and x.mn == 'mov' and len(x.ops) == 2 and x.ops[1][0] == 'r' and len(x.ops[1]) == 2 and x.cc == '' and x.ops[1] in last: last[rd] = last[x.ops[1]]; continue      # a copy: the low half is in both
        if rd is not None and x.mn not in ('cmp', 'cmn', 'tst', 'teq', 'str', 'strb', 'strh', 'strd', 'push', 'vstr'): last.pop(rd, None)
    return out

def plain_words(B):
    """The 4-byte values a relocatable body holds without a relocation (literal-pool words, movw / movt pairs): constants."""
    out = set()
    if not B.o.rel: return out
    for o, n, k, _ in B.items:
        if k == 'D' and n == 4 and o not in B.rel: out.add(fcmp.u32(B.d, o))
    lo = {}
    for i, (o, n, k, _) in enumerate(B.items):
        m = fcmp.movkey(B, i) if k in 'AT' else None
        if not m or o in B.rel: continue
        rd = (fcmp.u32(B.d, o) >> 12) & 0xf if k == 'A' else (fcmp.u16(B.d, o + 2) >> 8) & 0xf
        if m[0] == 'mw': lo[rd] = fcmp.imm16(B, i); out.add(lo[rd])
        elif rd in lo: out.add((fcmp.imm16(B, i) << 16) | lo[rd])
    return out

def decode(B, L=None, plain=()):
    """fcmp.Body -> [Ins] in the order of the function: its instructions and the table / label words nobody loads; padding and
    literal-pool words are left out. L: the linked file of the pair (names are taken as fcmp takes them, so both sides agree);
    plain: plain_words of the other side (see _word_key)."""
    md = _md(B.thumb); d = B.d; out = []; N = len(B.items); k = 0
    REG, IMM, MEM = _AC.ARM_OP_REG, _AC.ARM_OP_IMM, _AC.ARM_OP_MEM
    def data(i, o, n, kind, tab):
        x = Ins(); x.i = i; x.off = o; x.n = n; x.mn = '.word' if kind == 'D' else '.tbl'; x.cc = ''; x.sf = False; x.ops = (); x.kind = 'J'; x.to = None; x.it = None; x.wb = False; x.addr = None
        if kind == 'J':
            x.to = tab + 2 * int.from_bytes(bytes(d[o:o + n]), 'little'); x.sym = ('f', x.to)
        else:
            x.sym = _word_key(B, L, o, plain) if n == 4 else ('v', int.from_bytes(bytes(d[o:o + n]), 'little'))
            if x.sym[0] == 'f': x.to = x.sym[1]
        x.text = '%s %s' % (x.mn, _symtext(x.sym)); return x
    while k < N:
        o, n, kind, aux = B.items[k]
        if kind in 'DJ':
            if k not in B.pad and not (kind == 'D' and any((o + q) in B.ref for q in range(n))): out.append(data(k, o, n, kind, aux))
            k += 1; continue
        j = k
        while j < N and B.items[j][2] == kind: j += 1                # one run of code: decoded in one go, so that the state of an `it` block is kept
        end = B.items[j - 1][0] + B.items[j - 1][1]; pos = o; itleft = 0; itpos = 0
        while pos < end:
            got = False
            for c in md.disasm(bytes(d[pos:end]), B.start + pos):
                got = True; co = c.address - B.start; i = B.item_at(co)
                if i is None or B.items[i][0] != co: break
                pos = co + c.size
                if i in B.pad and itleft == 0: continue
                x = Ins(); x.i = i; x.off = co; x.n = c.size; x.mn = (c.insn_name() or '?'); x.sf = bool(c.update_flags); x.wb = bool(c.writeback)
                x.cc = _CC.get(c.cc, '') ; x.kind = 'op'; x.to = None; x.sym = None; x.it = None; x.addr = None
                ops = []
                for p in c.operands:
                    if p.type == REG:
                        r = c.reg_name(p.reg)
                        ops.append(('r', r, p.shift.type, p.shift.value) if p.shift.type else ('r', r))
                    elif p.type == IMM: ops.append(('i', p.imm))
                    elif p.type == MEM:
                        ops.append(('m', c.reg_name(p.mem.base) if p.mem.base else None, c.reg_name(p.mem.index) if p.mem.index else None, p.mem.disp, (p.shift.type, p.shift.value, bool(p.subtracted))))
                    else: ops.append(('x', str(p.type)))
                if x.mn in ('push', 'pop', 'ldm', 'stm', 'ldmdb', 'stmdb', 'ldmib', 'stmib', 'ldmda', 'stmda', 'vpush', 'vpop'):
                    hd = 0 if x.mn in ('push', 'pop', 'vpush', 'vpop') else 1
                    ops = ops[:hd] + [('L', tuple(q[1] for q in ops[hd:]))]
                x.ops = tuple(ops); x.text = ('%s %s' % (c.mnemonic, c.op_str)).strip()
                if x.mn == 'it':
                    x.ops = (('x', c.mnemonic),); itleft = len(c.mnemonic) - 1; itpos = 0; x.it = 0
                elif itleft: itpos += 1; itleft -= 1; x.it = itpos
                p = B.pc.get(i)
                if p is not None:
                    if p[0] == 'br':
                        sk = fcmp._skey(B, i, L)
                        inside = p[2] is not None and 0 <= p[2] < B.size and len(sk) == 1 + len(p[1])
                        if x.mn in ('cbz', 'cbnz'): x.ops = x.ops[:1]; x.cc = 'eq' if x.mn == 'cbz' else 'ne'; x.mn = 'cb'      # (compare and branch: a branch with the condition eq / ne)
                        else: x.ops = ()
                        if inside and x.mn not in ('bl', 'blx'): x.kind = 'br'; x.to = p[2]
                        else:
                            x.kind = 'call'; x.sym = ('n', sk[-1] if len(sk) > 1 + len(p[1]) else None, 0)
                            x.text = '%s %s' % (c.mnemonic, x.sym[1] or '?')
                            if x.mn == 'blx': x.mn = 'bl'                # (bl / blx of a named function: the linker turns one into the other for a callee in the other instruction set)
                    elif p[0] == 'ld':
                        x.kind = 'ld'; x.ops = x.ops[:1] + (('w', p[3]),)
                        if p[2] is not None and p[3] <= 4: x.sym = _word_key(B, L, p[2], plain); x.addr = _word_addr(B, p[2], plain)
                        elif p[2] is not None: x.sym = ('v', bytes(d[p[2]:p[2] + p[3]]))
                        x.text = '%s %s, =%s' % (c.mnemonic, x.ops[0][1] if x.ops and x.ops[0][0] == 'r' else '?', _symtext(x.sym))
                    elif p[0] == 'adr': x.kind = 'adr'; x.ops = x.ops[:1]; x.to = p[2]
                    elif p[0] == 'tb': x.kind = 'tb'
                elif x.mn in ('bx', 'blx', 'bl', 'b'):
                    if x.mn == 'bx' and x.ops == (('r', 'lr'),): x.kind = 'ret'
                    elif x.mn in ('blx', 'bl'): x.kind = 'call'; x.sym = ('n', None, 0)
                if x.kind == 'op' and (x.mn in ('pop', 'ldm') and x.ops and x.ops[-1][0] == 'L' and 'pc' in x.ops[-1][1]): x.kind = 'ret'
                if x.kind == 'op' and x.ops and x.ops[0] == ('r', 'pc') and x.mn in ('mov', 'ldr', 'add'): x.kind = 'ret' if x.mn == 'mov' else 'tb'
                out.append(x)
            if not got or pos < end:                                  # what does not decode: one item is taken as it is, and decoding goes on behind it
                i = B.item_at(pos)
                if i is None: break
                oo, nn = B.items[i][0], B.items[i][1]
                if got and oo + nn <= pos: break
                x = Ins(); x.i = i; x.off = oo; x.n = nn; x.mn = '?'; x.cc = ''; x.sf = False; x.ops = (('x', bytes(d[oo:oo + nn]).hex()),); x.kind = 'op'; x.to = None; x.sym = None; x.it = None; x.wb = False; x.addr = None
                x.text = '.inst 0x%s' % bytes(d[oo:oo + nn])[::-1].hex(); out.append(x); pos = oo + nn; itleft = 0
        k = j
    # movw / movt: the address the pair builds
    mp = _movpairs(B, out) if not B.o.rel else {}
    for j, x in enumerate(out):
        if x.kind != 'op': continue
        m = fcmp.movkey(B, x.i)
        if not m: continue
        x.mn = 'movw' if m[0] == 'mw' else 'movt'
        r = B.rel.get(x.off)
        if r is not None:
            k_ = fcmp.imm16(B, x.i, True) if r[2] is None else r[2]; x.sym = _rel_key(B, L, r[1], k_); sy = B.o.syms[r[1]]
            if isinstance(sy[1], int): x.addr = ('sec', sy[1], sy[2] + k_)
        elif j in mp:
            W = (fcmp.imm16(B, out[mp[j][1]].i) << 16) | fcmp.imm16(B, out[mp[j][0]].i)
            if W >= 0x1000 and W not in plain and B.o.in_image(W): x.sym = _addr_key(B, L, W); x.addr = ('abs', W)
        if x.sym is not None:
            x.ops = x.ops[:1]; x.text = '%s %s, #:%s:%s' % (x.mn, x.ops[0][1] if x.ops else '?', 'lower16' if m[0] == 'mw' else 'upper16', _symtext(x.sym))
    return out

def _symtext(s):
    if s is None: return '?'
    if s[0] == 'n': return '%s%s' % (s[1], ('+%d' % s[2]) if len(s) > 2 and s[2] else '')
    if s[0] == 's': return repr(s[1].decode('latin-1')[:40])
    if s[0] == 'v': return ('0x%x' % s[1]) if isinstance(s[1], int) else ('<%s>' % (s[1].hex() if isinstance(s[1], bytes) else s[1]))
    if s[0] == 'f': return '<+0x%x>' % s[1] if s[1] is not None else '<function>'
    return '<%s>' % (s[1],)

# ---------------------------------------------------------------- keys
_KEEPREG = ('sp', 'pc')
def _opkey(p, regs, slots, imms, hassp):
    t = p[0]
    if t == 'r':
        r = p[1] if (regs or p[1] in _KEEPREG) else 'r'
        return ('r', r) + tuple(p[2:])
    if t == 'i':
        if not imms or (hassp and not slots): return ('i',)
        return p
    if t == 'm':
        base, index, disp, sh = p[1:]
        if base == 'sp' and index is None and not slots: disp = 's'
        elif not imms: disp = 'i'
        return ('m', base if (regs or base in _KEEPREG) else 'r', index if (regs or index in _KEEPREG or index is None) else 'r', disp, sh)
    if t == 'L': return p if regs else ('L', len(p[1]), 'pc' in p[1], 'lr' in p[1])
    return p

def key(x, regs=True, slots=True, imms=True, cond=True):
    """The key of an instruction. regs / slots / imms False: register names / sp offsets / constants and symbols are left out;
    cond False: the condition and the flag-setting form are left out too. A branch inside the function never carries its target."""
    hassp = any((p[0] == 'r' and p[1] == 'sp') or (p[0] == 'm' and p[1] == 'sp') for p in x.ops) and x.mn in ('add', 'sub', 'addw', 'subw')
    k = (x.kind if x.kind in ('br', 'call', 'ld', 'J', 'tb') else '', x.mn if x.kind != 'br' or x.mn == 'cb' else 'b') + ((x.cc, x.sf) if cond else ())
    k += tuple(_opkey(p, regs, slots, imms, hassp) for p in x.ops)
    if x.sym is not None and imms: k += (x.sym if x.kind != 'J' or x.sym[0] != 'f' else ('f',),)
    if x.wb: k += ('!',)
    return k

def k_exact(x): return key(x)
def k_struct(x): return key(x, regs=False, slots=False)
def k_shape(x): return key(x, regs=False, slots=False, imms=False, cond=False)

# ---------------------------------------------------------------- blocks
def blocks(I, size=None):
    """[Ins] -> (block number of every instruction, [first index of each block]). A block begins at the first instruction, at
    every place a branch or a table entry leads to, and behind every branch, return and table branch."""
    at = {x.off: j for j, x in enumerate(I)}; lead = {0}
    for j, x in enumerate(I):
        if x.to is not None and x.kind in ('br', 'J'):
            t = at.get(x.to)
            if t is None:                                            # (a target that is padding: the next instruction)
                ks = sorted(at); q = bisect.bisect_left(ks, x.to); t = at[ks[q]] if q < len(ks) else None
            if t is not None: lead.add(t)
        if x.kind in ('br', 'ret', 'tb') or (x.kind == 'call' and x.mn in ('b', 'bx')):
            if j + 1 < len(I): lead.add(j + 1)
    starts = sorted(lead); num = []; b = -1
    for j in range(len(I)):
        if b + 1 < len(starts) and starts[b + 1] == j: b += 1
        num.append(b)
    return num, starts

def _ends(x):
    """Does control never fall through behind this instruction?"""
    return (x.kind == 'br' and x.cc == '' and x.mn == 'b') or (x.kind in ('ret', 'tb') and x.cc == '') or (x.kind == 'call' and x.mn in ('b', 'bx') and x.cc == '')

# ---------------------------------------------------------------- tiling
def tile(ka, kb, minmove=MINMOVE, rounds=ROUNDS):
    """Two key sequences -> [(index in a, index in b, length, round)]: round 0 = the ordered alignment (what stands in place),
    later rounds = equal stretches of what was left (what stands elsewhere), each at least minmove long."""
    out = []; fa = list(range(len(ka))); fb = list(range(len(kb)))
    for rnd in range(rounds):
        if not fa or not fb: break
        sa = [ka[i] for i in fa]; sb = [kb[i] for i in fb]; got = []
        sm = difflib.SequenceMatcher(None, sa, sb, autojunk=False)
        for i, j, n in sm.get_matching_blocks():
            q = 0
            while q < n:                                              # (what was left is not contiguous: a match is cut where either side jumps)
                e = q + 1
                while e < n and fa[i + e] == fa[i + e - 1] + 1 and fb[j + e] == fb[j + e - 1] + 1: e += 1
                if e - q >= (1 if rnd == 0 else minmove): got.append((fa[i + q], fb[j + q], e - q, rnd))
                q = e
        if not got: break
        out += got
        ua = {i + q for i, j, n, r in got for q in range(n)}; ub = {j + q for i, j, n, r in got for q in range(n)}
        fa = [i for i in fa if i not in ua]; fb = [j for j in fb if j not in ub]
    return out, fa, fb

# ---------------------------------------------------------------- one pair of instructions
def _pairdiff(x, y):
    """Two instructions with the same structural key -> set of what differs exactly: 'reg', 'slot' (empty: the same)."""
    if key(x) == key(y): return set()
    out = set()
    if key(x, slots=False) != key(y, slots=False): out.add('reg')
    if key(x, regs=False) != key(y, regs=False): out.add('slot')
    return out or {'reg'}

def _regsub(x, y, cnt):
    for p, q in zip(x.ops, y.ops):
        if p[0] == 'r' and q[0] == 'r' and p[1] != q[1]: cnt[(p[1], q[1])] += 1
        elif p[0] == 'm' and q[0] == 'm':
            for a, b in ((p[1], q[1]), (p[2], q[2])):
                if a and b and a != b: cnt[(a, b)] += 1

def _onesided(x):
    """The class of an instruction only one side has."""
    if x.kind == 'br': return 'jump' if x.cc == '' and x.mn == 'b' else 'branch'
    if x.mn == 'it': return 'it'
    if x.kind == 'call': return 'call'
    if x.kind == 'ret': return 'ret'
    if x.kind == 'J': return 'table'
    if x.mn in ('push', 'pop', 'vpush', 'vpop') or (x.mn in ('ldm', 'stm', 'stmdb')): return 'save'
    if x.mn in ('mov', 'mvn') and len(x.ops) == 2 and x.ops[0][0] == 'r' and x.ops[1][0] == 'r' and len(x.ops[1]) == 2 and not x.sf: return 'copy'
    if any(p[0] == 'm' and p[1] == 'sp' for p in x.ops) and x.mn in ('ldr', 'str', 'ldrb', 'strb', 'ldrh', 'strh', 'vldr', 'vstr', 'ldrd', 'strd'): return 'spill'
    if x.kind == 'ld': return 'load'
    if x.mn in ('cmp', 'cmn', 'tst', 'teq'): return 'compare'
    return 'other'

# ---------------------------------------------------------------- conditional execution
def cond_groups(I):
    """The stretches of conditional execution of a body -> [dict(at, n, cc, form, keys, text)]: a Thumb `it` block with its
    instructions, or a run of conditional ARM instructions that are no branches."""
    out = []; j = 0
    while j < len(I):
        x = I[j]
        if x.mn == 'it':
            n = len(x.ops[0][1]) - 1; body = I[j + 1:j + 1 + n]
            out.append(dict(at=x.off, idx=j, n=n, cc=x.cc, form=x.ops[0][1], keys=tuple(key(b, regs=False, slots=False, cond=False) for b in body), text='%s %s; %s' % (x.ops[0][1], x.cc, '; '.join(b.text for b in body))))
            j += 1 + n; continue
        if x.cc and x.kind in ('op', 'ld', 'adr') and x.it is None:
            e = j
            while e < len(I) and I[e].cc and I[e].kind in ('op', 'ld', 'adr') and I[e].it is None and I[e].cc in (x.cc, _INV.get(x.cc)): e += 1
            body = I[j:e]
            out.append(dict(at=x.off, idx=j, n=len(body), cc=x.cc, form=''.join('t' if b.cc == x.cc else 'e' for b in body), keys=tuple(key(b, regs=False, slots=False, cond=False) for b in body), text='; '.join(b.text for b in body)))
            j = e; continue
        j += 1
    return out

def _groupdiff(ga, gb):
    """Groups only one side has (compared by condition class and the instructions inside, registers and sp offsets left out)."""
    def k(g): return (min(g['cc'], _INV.get(g['cc'], g['cc'])), g['keys'])
    ca = collections.Counter(k(g) for g in ga); cb = collections.Counter(k(g) for g in gb)
    oa = []; ob = []
    for side, G, mine, other in ((oa, ga, ca, cb), (ob, gb, cb, ca)):
        left = dict((kk, max(0, mine[kk] - other.get(kk, 0))) for kk in mine)
        for g in reversed(G):
            if left.get(k(g), 0) > 0: left[k(g)] -= 1; side.append(g)
        side.reverse()
    return oa, ob

# ---------------------------------------------------------------- tails
def tails(I, kf=k_struct, lo=3, hi=10):
    """Counter of the instruction sequences (as keys) that stand in front of a place where control leaves the straight line - an
    unconditional jump or a return -, for the lengths lo..hi, the leaving instruction included when it is a return."""
    num, starts = blocks(I); c = collections.Counter(); where = {}
    for j, x in enumerate(I):
        if not _ends(x): continue
        b0 = starts[num[j]]; seq = I[b0:j + (0 if x.kind == 'br' else 1)]
        if len(seq) < lo: continue
        ks = tuple(kf(s) for s in seq)
        for n in range(lo, min(hi, len(ks)) + 1):
            c[ks[-n:]] += 1; where.setdefault(ks[-n:], []).append(seq[-n].off)
    return c, where

def tail_diff(IA, IB):
    """Tails both sides have, but not equally often -> [dict(n: instructions, orig: times, rebuilt: times, at: [offsets in the
    original], rat: [offsets in the rebuild], text, _k: the keys)] - the longest of each family. (classify keeps the ones whose
    extra copies are made of instructions the other side has no counterpart for.)"""
    ca, wa = tails(IA); cb, wb = tails(IB); out = []
    ka = [k_struct(x) for x in IA]; kb = [k_struct(x) for x in IB]; ng = {}
    for ks in sorted(set(ca) | set(cb), key=lambda k: -len(k)):
        n = len(ks)
        if n not in ng: ng[n] = (_ngrams(ka, n), _ngrams(kb, n))
        if ng[n][0][ks] == ng[n][1][ks] or not ng[n][0][ks] or not ng[n][1][ks]: continue      # (as often on both sides: only the jump behind it differs - block order, not a shared tail; on one side only: other code)
        if any(len(o['_k']) > len(ks) and o['_k'][-len(ks):] == ks for o in out): continue
        if not any(k[0] == 'call' for k in ks) and len(ks) < 4: continue
        I_, w_ = (IA, wa) if ks in wa else (IB, wb); j0 = w_[ks][0]; seq = [x for x in I_ if j0 <= x.off][:len(ks)]
        out.append(dict(n=len(ks), orig=ng[n][0][ks], rebuilt=ng[n][1][ks], at=wa.get(ks, [])[:SHOW], rat=wb.get(ks, [])[:SHOW], text='; '.join(x.text for x in seq), _k=ks))
    return out

def calls(I):
    return collections.Counter((x.sym[1] if x.sym else None) or '?' for x in I if x.kind == 'call')

def _loads(I):
    """What a stretch of instructions loads: (strings, constants) - the texts its literal loads and movw / movt pairs name, and
    the immediate values of its moves and literal loads."""
    st = collections.Counter(); cs = collections.Counter()
    for x in I:
        if x.sym is not None and x.sym[0] == 's' and x.kind in ('ld', 'op') and x.mn != 'movt': st[x.sym[1]] += 1
        elif x.kind == 'ld' and x.sym is not None and x.sym[0] == 'v' and isinstance(x.sym[1], int): cs[x.sym[1]] += 1
        elif x.kind == 'op' and x.mn in ('mov', 'movs', 'movw', 'mvn') and len(x.ops) == 2 and x.ops[1][0] == 'i': cs[x.ops[1][1] if x.mn != 'mvn' else ~x.ops[1][1]] += 1
    return st, cs

def call_args(I, callee):
    """What the calls of one callee are given, as far as the text shows it: for each call the strings and constants loaded in
    front of it in its block (from the call before it on) -> [(offset of the call, strings, constants)]."""
    num, starts = blocks(I); out = []
    for j, x in enumerate(I):
        if x.kind != 'call' or ((x.sym[1] if x.sym else None) or '?') != callee: continue
        q = j
        while q > starts[num[j]] and I[q - 1].kind != 'call': q -= 1
        st, cs = _loads(I[q:j]); out.append((x.off, st, cs))
    return out

def tail_verdict(IA, IB, cdiff):
    """Calls one side has more of: the same calls with their tails put together, or calls the other side lacks?
    cdiff = {callee: [original, rebuild]} (the callees whose numbers differ). Where several paths share one call (cross jumping
    - the instructions behind the call are the same, so the compiler keeps them once), each path still sets its own arguments
    before it jumps to the shared call: what the side with more calls loads in front of them - the strings, the constants (a
    line number, a code) - is then somewhere on the other side too. A call that is not there leaves its arguments out.
    -> (verdict, dict(strings=[text one side lacks], consts=[value one side lacks], side='original' | 'rebuild' (the side with more calls))):
      merged    nothing the calls of the fuller side are given is absent from the other side: same calls, likely the same behaviour
      missing   a string is: calls (code) one side lacks
      unclear   only constants are (they may be made another way there)
      inlined   a callee is called on one side only (dict(callees=[...])): it is inlined on the other, the calls of its body count there
      None      no callee differs in number"""
    if not cdiff: return None, {}
    zero = [k for k, (na, nb) in cdiff.items() if not min(na, nb)]
    if zero: return 'inlined', dict(callees=zero[:SHOW])
    sa, ca_ = _loads(IA); sb, cb_ = _loads(IB); lost_s = []; lost_c = []; side = None
    for k, (na, nb) in cdiff.items():
        M, (os_, oc_) = (IA, (sb, cb_)) if na > nb else (IB, (sa, ca_)); side = side or ('original' if na > nb else 'rebuild')
        for off, st, cs in call_args(M, k):
            for t in st:
                if t not in os_ and t not in lost_s: lost_s.append(t)
            for v in cs:
                if v not in oc_ and not -16 <= v <= 16 and v not in lost_c: lost_c.append(v)
    return ('missing' if lost_s else ('unclear' if lost_c else 'merged')), dict(strings=[t.decode('latin-1')[:40] for t in lost_s[:SHOW]], consts=lost_c[:SHOW], side=side)

# ---------------------------------------------------------------- lines
class Lines:
    """Line rows of one function: offset -> 'file:line' (the name of a file of `main` left out)."""
    def __init__(self, rows, keys, addr, size, main=()):
        self.r = []; i = bisect.bisect_left(keys, addr)
        while i < len(rows) and rows[i][0] < addr + size:
            ad, f, ln, dd, st = rows[i]; self.r.append((ad - addr, ('%d' % ln) if f in main else '%s:%d' % (f, ln))); i += 1
        self.k = [x[0] for x in self.r]
    def at(self, off):
        if not self.r or off is None: return None
        i = bisect.bisect_right(self.k, off) - 1
        return self.r[i][1] if i >= 0 else None
    def span(self, a, b):
        """The lines of the offsets a..b (exclusive), in the order they first occur."""
        out = []
        i = max(0, bisect.bisect_right(self.k, a) - 1)
        while i < len(self.r) and self.r[i][0] < b:
            if self.r[i][1] not in out: out.append(self.r[i][1])
            i += 1
        return out

def _ln(L, off):
    s = L.at(off) if L is not None else None
    return ' (line %s)' % s if s else ''

def _lnspan(L, a, b):
    if L is None: return ''
    s = L.span(a, b)
    if not s: return ''
    return ' (line%s %s)' % ('s' if len(s) > 1 else '', ', '.join(s[:4]) + (' ...' if len(s) > 4 else ''))

# ---------------------------------------------------------------- classification
def _ngrams(keys, n):
    c = collections.Counter()
    for i in range(len(keys) - n + 1): c[tuple(keys[i:i + n])] += 1
    return c

def _greedy(ra, rb, kf):
    """Pair what is left on both sides by an equal key, whatever the place: the n-th of a key here with the n-th there."""
    by = collections.defaultdict(list); out = []
    for q, y in enumerate(rb): by[kf(y)].append(q)
    ub = set(); ua = set()
    for p, x in enumerate(ra):
        l = by.get(kf(x))
        if l: q = l.pop(0); out.append((p, q)); ua.add(p); ub.add(q)
    return out, [x for p, x in enumerate(ra) if p not in ua], [y for q, y in enumerate(rb) if q not in ub]

def k_nocond(x): return key(x, regs=False, slots=False, cond=False)

def classify(A, B, L=None, lines=None, rlines=None, grade=None, diff=None):
    """Two fcmp.Body (original, rebuild) -> dict: kind (the primary kind), pure, kinds [[kind, share, instructions]], counts,
    detail {kind: [lines]}, tags (for the hints), first (the first instruction of the original that is not in place and the same).
    lines / rlines: Lines of the original / the rebuild; grade, diff: what the comparer said (compare / body_diff detail)."""
    if not HAVE: return dict(kind=None, error='capstone is not installed')
    if L is None: L = A.o if not A.o.rel else (B.o if not B.o.rel else None)
    if grade is None: grade = fcmp.compare(A, B)
    if diff is None and grade['grade'] != 'match':
        try: diff = fcmp.body_diff(A, B, True)
        except Exception: diff = None
    res = dict(grade=grade['grade'], osize=A.size, rsize=B.size, dsize=B.size - A.size, at=grade.get('at'), why=grade.get('why'), tags=[], detail={}, kinds=[], thumb=bool(A.thumb),
               d=diff['d'] if diff else None, bt=diff['bt'] if diff else None, pool=diff['pool'] if diff else None)
    T = res['tags']; T.append('thumb' if A.thumb else 'arm')
    if B.size != A.size: T.append('size-larger' if B.size > A.size else 'size-smaller')
    if grade['grade'] == 'match': res.update(kind='match', pure=True); return res
    if grade['grade'] == 'align':
        res.update(kind='align', pure=True, kinds=[['align', 1.0, 0]]); res['detail']['align'] = ['only alignment / padding differs: the cause is the size of the code in front of the function']; return res
    IA = decode(A, L, plain_words(B)); IB = decode(B, L, plain_words(A))
    sa = [k_struct(x) for x in IA]; sb = [k_struct(x) for x in IB]
    tiles, fa, fb = tile(sa, sb)
    res['insns'] = [len(IA), len(IB)]
    numA, stA = blocks(IA); numB, stB = blocks(IB)
    posA = {id(x): i for i, x in enumerate(IA)}; posB = {id(x): j for j, x in enumerate(IB)}
    pairB = {}; rnd = {}
    for i, j, n, r in tiles:
        for q in range(n): pairB[i + q] = j + q; rnd[i + q] = r
    # ---- what is left: (1) the same instruction somewhere else, (2) the same but for the condition, (3) by position on the loosest key, (4) one side only
    ra = [IA[i] for i in fa]; rb = [IB[j] for j in fb]
    g1, ra, rb = _greedy(ra, rb, k_struct)
    singles = []                                                     # (indexes into the lists before this step are gone: taken again below)
    ra0 = [IA[i] for i in fa]; rb0 = [IB[j] for j in fb]
    for p, q in g1:
        i, j = posA[id(ra0[p])], posB[id(rb0[q])]; pairB[i] = j; rnd[i] = 99; singles.append((i, j, 1, 99))
    g2, ra2, rb2 = _greedy(ra, rb, k_nocond)
    condx = [(ra[p], rb[q]) for p, q in g2 if not (ra[p].kind == 'br' and _INV.get(ra[p].cc) == rb[q].cc)]
    inv0 = [(ra[p], rb[q]) for p, q in g2 if ra[p].kind == 'br' and _INV.get(ra[p].cc) == rb[q].cc]
    sm = difflib.SequenceMatcher(None, [k_shape(x) for x in ra2], [k_shape(x) for x in rb2], autojunk=False)
    loose = []; ua = set(); ub = set()
    for i, j, n in sm.get_matching_blocks():
        for q in range(n): loose.append((ra2[i + q], rb2[j + q])); ua.add(i + q); ub.add(j + q)
    onlyA = [x for q, x in enumerate(ra2) if q not in ua]; onlyB = [x for q, x in enumerate(rb2) if q not in ub]
    inv = inv0; const = []; form = []; P = fcmp.Pair(A, B); unsure = 0; asame = set()      # asame: paired address loads that name the same place differently (the same by content / by what they are used for)
    def same_lit(x, y):
        """Do two literal loads read the same content by the rules of the comparer (which decodes an address by the relocation of the other side)?"""
        pa, pb = A.pc.get(x.i), B.pc.get(y.i)
        if not pa or not pb or pa[2] is None or pb[2] is None or pa[3] != pb[3]: return False
        ja, jb = A.item_at(pa[2]), B.item_at(pb[2])
        try: return ja is not None and jb is not None and P.eq(ja, jb, True) is None
        except Exception: return False
    def same_use(x, y):
        """Two address loads (a literal, a movw / movt half) whose addresses are named differently: do they reach the same
        static object where the address is used - the same displacement from it on both sides, into an object of the same name
        (or the same text) at the same offset? An address a compiler takes as the base for several objects, or one that stands
        in front of its object (`table - 4`), lies far from any symbol and reads as whatever happens to stand there."""
        if not (x.addr and y.addr and x.ops[:1] == y.ops[:1] and (x.kind == y.kind == 'ld' or (x.mn == y.mn and x.mn in ('movw', 'movt')))): return False
        da, db = _first_use(IA, posA[id(x)]), _first_use(IB, posB[id(y)])
        if da is None or da != db: return False
        oa, ob = _object_at(A, x.addr, da), _object_at(B, y.addr, db)
        return bool(oa and ob and oa[1] == ob[1] and oa[2] == ob[2] and (oa[0] & ob[0] or (not oa[0] and not ob[0])))
    for x, y in loose:
        if x.kind == 'br' and y.kind == 'br' and x.cc != y.cc:
            (inv if _INV.get(x.cc) == y.cc else form).append((x, y))
        elif k_nocond(x) == k_nocond(y) or key(x, regs=False, slots=False, imms=False) != key(y, regs=False, slots=False, imms=False): condx.append((x, y))
        elif (x.kind == 'ld' and y.kind == 'ld' and same_lit(x, y)) or same_use(x, y):         # (the keys of the two sides name it differently - an address far from any symbol)
            i, j = posA[id(x)], posB[id(y)]; pairB[i] = j; rnd[i] = 0; unsure += 1; asame.add(i)
        else: const.append((x, y))
    # a constant that is an offset from an anchor: the same static object reached another way (the layout of the static data differs)
    datap = []; anchors = []; rest_c = []
    for x, y in const:
        bx, by = _basedisp(x), _basedisp(y)
        if x.kind == 'ld' and y.kind == 'ld' and x.addr and y.addr and x.ops[:1] == y.ops[:1]: anchors.append((x, y)); continue
        if bx and by and k_shape(x) == k_shape(y):
            oa = _object_at(A, _anchor_of(IA, posA[id(x)], bx[0]), bx[1]); ob = _object_at(B, _anchor_of(IB, posB[id(y)], by[0]), by[1])
            if oa and ob and oa[1] == ob[1] and oa[2] == ob[2] and (oa[0] & ob[0] or (not oa[0] and not ob[0])):
                datap.append((x, y, sorted(oa[0])[0] if oa[0] else repr(oa[2].decode('latin-1')[:24]))); continue
        rest_c.append((x, y))
    if datap: datap += [(x, y, 'anchor') for x, y in anchors]              # (two loads of different anchors, where an offset from one of them was seen to reach the same object)
    else: rest_c += anchors
    const = rest_c
    ifc = [(x, y) for x, y in condx if (x.cc == '') != (y.cc == '')]             # conditional on one side only: an if-conversion
    regform = []
    for x, y in condx:
        if (x.cc == '') != (y.cc == ''): continue
        # the same instruction in another form (flag-setting / wide encoding) with other registers: the form follows from the registers (a 16-bit Thumb form needs low registers)
        if x.cc == y.cc and key(x, cond=False) != key(y, cond=False) and key(x, slots=False, cond=False) != key(y, slots=False, cond=False): regform.append((x, y))
        else: form.append((x, y))                                                 # another condition / flag-setting form on both
    # compare-and-branch against compare + branch: the reach of the branch (a consequence of the layout)
    reach = 0
    for mine, other in ((onlyA, onlyB), (onlyB, onlyA)):
        cbs = [y for y in other if y.kind == 'br' and y.mn == 'cb']; drop = set()
        for u, v in zip(mine, mine[1:]):
            if cbs and u.mn == 'cmp' and u.ops and u.ops[-1] == ('i', 0) and v.kind == 'br' and v.mn == 'b' and v.cc in ('eq', 'ne') and v.off == u.off + u.n:
                y = cbs.pop(0); drop |= {id(u), id(v), id(y)}; reach += 1
        if drop: mine[:] = [x for x in mine if id(x) not in drop]; other[:] = [x for x in other if id(x) not in drop]
    # ---- paired instructions: the same / another register / another sp offset
    c = collections.Counter(); subs = collections.Counter(); slot_at = []; reg_at = []
    for i, j in sorted(pairB.items()):
        dd = _pairdiff(IA[i], IB[j]) if i not in asame else (set() if key(IA[i], imms=False) == key(IB[j], imms=False) else {'reg'})
        if not dd: c['same'] += 1; continue
        if dd == {'reg'}: c['reg'] += 1; reg_at.append(i)
        elif dd == {'slot'}: c['slot'] += 1; slot_at.append(i)
        else: c['regslot'] += 1; reg_at.append(i); slot_at.append(i)
        if 'reg' in dd: _regsub(IA[i], IB[j], subs)
    for x, y in regform: c['reg'] += 1; _regsub(x, y, subs)
    # ---- moved stretches: another block order, or another order inside a block
    inplaceB = collections.defaultdict(set)
    for i, j in pairB.items():
        if rnd[i] == 0: inplaceB[numA[i]].add(numB[j])
    moved = []; n_block = n_intra = 0
    for i, j, n, r in sorted(tiles + singles):
        if r == 0: continue
        intra = numA[i] == numA[i + n - 1] and numB[j] == numB[j + n - 1] and numB[j] in inplaceB.get(numA[i], ())
        moved.append(dict(at=IA[i].off, end=IA[i + n - 1].off + IA[i + n - 1].n, rat=IB[j].off, n=n, intra=intra, text=IA[i].text))
        if intra: n_intra += n
        else: n_block += n
    # ---- calls one side has more of: what that side alone has in the blocks of those calls is a copy of a tail (or code the other lacks)
    tailtok = set()
    for only, num_, pos_ in ((onlyA, numA, posA), (onlyB, numB, posB)):
        cb_ = {num_[pos_[id(x)]] for x in only if x.kind == 'call'}
        tailtok |= {id(x) for x in only if num_[pos_[id(x)]] in cb_}
    n_callblk = len(tailtok)
    tailA = [x for x in onlyA if id(x) in tailtok]; tailB = [x for x in onlyB if id(x) in tailtok]
    onlyA = [x for x in onlyA if id(x) not in tailtok]; onlyB = [x for x in onlyB if id(x) not in tailtok]
    oneA = collections.Counter(_onesided(x) for x in onlyA); oneB = collections.Counter(_onesided(x) for x in onlyB)
    one = lambda k: oneA.get(k, 0) + oneB.get(k, 0)
    # ---- conditional execution: the groups only one side has
    ga, gb = cond_groups(IA), cond_groups(IB); goa, gob = _groupdiff(ga, gb)
    n_brcp = min(oneA.get('branch', 0), len(gob)) + min(oneB.get('branch', 0), len(goa))      # the branch one side has where the other has the condition on the instructions
    n_if = 2 * len(ifc) + one('it') + n_brcp if (goa or gob or ifc) else 0
    # ---- tails and calls
    td = []; pairedB = set(pairB.values())
    for t in tail_diff(IA, IB):                                     # a tail one side has more often: its extra copies must be instructions without a counterpart
        I_, ks_, free = (IA, sa, lambda q: q not in pairB) if t['orig'] > t['rebuilt'] else (IB, sb, lambda q: q not in pairedB)
        k = list(t.pop('_k')); n = len(k)
        occ = [q for q in range(len(ks_) - n + 1) if ks_[q:q + n] == k]
        if sum(1 for q in occ if sum(1 for z in range(q, q + n) if free(z)) * 2 >= n) >= 1: td.append(t)
    td = td[:SHOW]; ca, cb = calls(IA), calls(IB)
    cdiff = {k: [ca.get(k, 0), cb.get(k, 0)] for k in sorted(set(ca) | set(cb)) if ca.get(k, 0) != cb.get(k, 0)}
    n_tail = sum(t['n'] * abs(t['orig'] - t['rebuilt']) for t in td)
    tv, tinfo = tail_verdict(IA, IB, cdiff)
    # ---- signs, frame
    sg = None; fr = None
    try:
        from . import signs
        if signs.HAVE: sg = signs.delta(signs.sig(A), signs.sig(B))
    except Exception: sg = None
    try:
        from . import frames
        fr = frames.of_bodies(A, B)
    except Exception: fr = None
    # ---- the shares
    n_one = len(onlyA) + len(onlyB)
    w = collections.OrderedDict()
    w['regs'] = c['reg'] + c['regslot'] / 2.0 + one('copy') + one('save')
    w['slots'] = c['slot'] + c['regslot'] / 2.0 + one('spill')
    w['layout'] = n_block + one('jump') + 2 * len(inv) + 3 * reach
    w['order'] = n_intra
    w['ifconv'] = n_if
    rest = n_one - one('copy') - one('save') - one('spill') - one('jump') - (one('it') + n_brcp if n_if else 0) + 2 * len(form)
    w['tail'] = n_callblk + (min(n_tail, max(0, rest)) if (n_tail and not n_callblk) else 0)
    w['data'] = 2 * len(datap)
    w['const'] = 2 * len(const)
    w['struct'] = max(0, rest - (w['tail'] - n_callblk))
    total = sum(w.values())
    if total == 0:                                                  # the instructions are the same on both sides: what differs is where branches lead, the pool, or data
        if diff and diff['d'] == 0 and diff['bt'] == 0 and diff['pool']: res.update(kind='pool', pure=True, kinds=[['pool', 1.0, diff['pool']]])
        elif diff and diff['bt']: res.update(kind='layout', pure=True, kinds=[['layout', 1.0, diff['bt']]]); T.append('equal-blocks')
        else: res.update(kind='const', pure=True, kinds=[['const', 1.0, 0]]); T.append('data')
    else:
        ks = sorted(((k, v / total, v) for k, v in w.items() if v), key=lambda t: -t[1])
        res['kinds'] = [[k, round(s, 3), int(round(v))] for k, s, v in ks]
        res['kind'] = ks[0][0]; res['pure'] = ks[0][1] >= PURE
        # code only one side has is a cause, other registers and places are (also) its consequences: with a fair share of it the function is named by it
        sh = {k: v / total for k, v in w.items()}; cause = sh['struct'] + sh['tail']
        if res['kind'] in ('regs', 'slots', 'layout', 'order'):
            if cause >= CAUSE or (cause >= CAUSE / 2 and abs(B.size - A.size) > max(16, A.size // 25)):
                res['kind'] = 'tail' if sh['tail'] > sh['struct'] else 'struct'; res['pure'] = False; T.append('named-by-cause')
            elif sh['ifconv'] >= CAUSE: res['kind'] = 'ifconv'; res['pure'] = False; T.append('named-by-cause')      # (a conversion decision is a cause as well)
    res['counts'] = dict(same=c['same'], reg=c['reg'], slot=c['slot'], regslot=c['regslot'], moved_blocks=n_block, moved_inside=n_intra, inverted=len(inv), const=len(const), data=len(datap), cond=len(ifc), form=len(form),
                         only_original=dict(collections.Counter(_onesided(x) for x in onlyA + tailA)), only_rebuilt=dict(collections.Counter(_onesided(x) for x in onlyB + tailB)), groups=[len(ga), len(gb)], total=int(round(total)))
    # ---- details
    D = res['detail']
    if c['reg'] or c['regslot'] or one('copy') or one('save'):
        top = subs.most_common(SHOW); perm = _is_perm(subs); t = []
        if c['reg'] + c['regslot']: t.append('%d paired instruction(s) differ in registers only%s%s' % (c['reg'] + c['regslot'], ' (%d of them in an sp offset too)' % c['regslot'] if c['regslot'] else '',
                                                                                                    ' (%d of them in the form that follows from the register: flag-setting / wide)' % len(regform) if regform else ''))
        if top: t.append('substitutions (original -> rebuild): ' + ', '.join('%s->%s x%d' % (a, b, n) for (a, b), n in top) + (' ...' if len(subs) > SHOW else ''))
        if perm: t.append('one consistent renaming explains them: ' + ', '.join('%s->%s' % p for p in sorted(perm.items()))); T.append('reg-permutation')
        elif top: T.append('reg-mixed')
        sv = lambda I_: next((x for x in I_ if x.mn in ('push', 'vpush') or (x.mn in ('stmdb', 'stm') and x.ops and x.ops[0][:2] == ('r', 'sp'))), None)
        pa, pb = sv(IA), sv(IB)
        if pa is not None and pb is not None and pa.ops != pb.ops: t.append('saved registers: original `%s` | rebuild `%s`' % (pa.text, pb.text)); T.append('push-differs')
        if one('copy'): t.append('register copies only one side has: original %d, rebuild %d' % (oneA.get('copy', 0), oneB.get('copy', 0)))
        if reg_at: t.append('first at +0x%x%s: `%s` | `%s`' % (IA[reg_at[0]].off, _ln(lines, IA[reg_at[0]].off), IA[reg_at[0]].text, IB[pairB[reg_at[0]]].text))
        D['regs'] = t
    if c['slot'] or c['regslot'] or one('spill') or (fr and (fr['frame'][0] != fr['frame'][1] or fr['slots'])):
        t = ['%d paired instruction(s) differ in an sp offset only' % c['slot']] if c['slot'] else []
        if fr:
            from . import frames
            t.append(frames.brief(fr))
            if frames.lines(fr, SHOW): t.append('slots (original -> rebuild): ' + '; '.join(frames.lines(fr, SHOW)))
            if fr['frame'][0] != fr['frame'][1]: T.append('frame-differs')
            elif fr['slots']: T.append('slot-swap')
            if fr['push'][0] != fr['push'][1] and 'push-differs' not in T: T.append('push-differs')
        if one('spill'): t.append('stack loads / stores only one side has: original %d, rebuild %d' % (oneA.get('spill', 0), oneB.get('spill', 0)))
        if slot_at: t.append('first at +0x%x%s: `%s` | `%s`' % (IA[slot_at[0]].off, _ln(lines, IA[slot_at[0]].off), IA[slot_at[0]].text, IB[pairB[slot_at[0]]].text))
        if t: D['slots'] = t
    mb = [m for m in moved if not m['intra']]; mi = [m for m in moved if m['intra']]
    if mb or inv or one('jump') or reach:
        t = []
        if mb: t.append('%d instruction(s) in %d stretch(es) stand elsewhere: ' % (n_block, len(mb)) + '; '.join('+0x%x..+0x%x%s -> rebuild +0x%x (%d)' % (m['at'], m['end'], _lnspan(lines, m['at'], m['end']), m['rat'], m['n']) for m in sorted(mb, key=lambda m: -m['n'])[:SHOW]) + (' ...' if len(mb) > SHOW else ''))
        if inv: t.append('%d conditional branch(es) inverted: ' % len(inv) + '; '.join('+0x%x%s %s | %s' % (x.off, _ln(lines, x.off), x.text.split()[0], y.text.split()[0]) for x, y in inv[:SHOW]) + (' ...' if len(inv) > SHOW else ''))
        if one('jump'): t.append('unconditional jumps only one side has: original %d, rebuild %d' % (oneA.get('jump', 0), oneB.get('jump', 0)))
        if reach: t.append('%d compare-and-branch (cbz / cbnz) on one side is compare + branch on the other: the reach of the branch' % reach)
        D['layout'] = t
    elif res.get('kind') == 'layout' and diff and diff.get('sites'):
        D['layout'] = ['%d branch(es) / table entries lead to another place: ' % diff['bt'] + '; '.join('+0x%x%s' % (s[0], _ln(lines, s[0])) for s in diff['sites'][:SHOW])]
    if mi:
        D['order'] = ['%d instruction(s) in %d stretch(es) stand at another place of the same block: ' % (n_intra, len(mi)) + '; '.join('+0x%x%s `%s` -> rebuild +0x%x (%d)' % (m['at'], _ln(lines, m['at']), m['text'], m['rat'], m['n']) for m in mi[:SHOW]) + (' ...' if len(mi) > SHOW else '')]
        if any(m['text'].startswith(('str', 'stm', 'vstr')) for m in mi): T.append('store-order')
    if goa or gob or ifc:
        t = ['conditional execution: original %d group(s), rebuild %d' % (len(ga), len(gb))]
        back = {v: k for k, v in pairB.items()}
        for side, G, I_, LN, oth, othname, pr in (('original', goa, IA, lines, IB, 'rebuild', pairB), ('rebuild', gob, IB, rlines, IA, 'original', back)):
            for g in G[:SHOW]:
                cp = _counterpart(g, I_, pr, oth)
                t.append('only the %s: +0x%x%s `%s`%s' % (side, g['at'], _ln(LN, g['at']), g['text'][:90], '  <- the %s has %s' % (othname, cp) if cp else ''))
            if len(G) > SHOW: t.append('... %d more only in the %s' % (len(G) - SHOW, side))
        if ifc and not (goa or gob): t.append('%d instruction(s) are conditional on one side only: ' % len(ifc) + '; '.join('+0x%x%s `%s` | `%s`' % (x.off, _ln(lines, x.off), x.text, y.text) for x, y in ifc[:3]))
        if gob and not goa: T.append('ifconv-rebuilt')
        if goa and not gob: T.append('ifconv-original')
        D['ifconv'] = t
    if td or cdiff or tailA or tailB:
        t = []
        for x in td: t.append('%d instruction(s) in front of a jump / return x%d in the original, x%d in the rebuild: %s `%s`' % (x['n'], x['orig'], x['rebuilt'], ('+0x%x%s' % (x['at'][0], _ln(lines, x['at'][0]))) if x['at'] else 'rebuild +0x%x' % x['rat'][0], x['text'][:100]))
        if cdiff: t.append('calls (original/rebuild): ' + ', '.join('%s %d/%d' % (k, v[0], v[1]) for k, v in list(cdiff.items())[:SHOW]) + (' ...' if len(cdiff) > SHOW else '')); T.append('calls-differ')
        if tv == 'merged':
            T.append('tail-merged')
            t.append('merged tails - same calls, likely the same behaviour: every string and constant the calls of the %s are given stands in the other side too - there one call serves several paths (cross jumping: the instructions behind the call are the same, each path sets its arguments and jumps to it). Confirm with `recoder exec <unit> <function>`; `recoder lint` reads an argument that differs per path as a constant on one side only' % tinfo['side'])
        elif tv == 'missing':
            T.append('calls-missing')
            t.append('calls missing: the %s gives its calls strings the other side has nowhere (%s) - calls (code) one side lacks. `recoder lint <unit> <function>` names the calls and their arguments, `recoder exec <unit> <function>` runs both' % (tinfo['side'], ', '.join(repr(x) for x in tinfo['strings'])))
        elif tv == 'inlined':
            T.append('inline-differs')
            t.append('another inlining decision: %s called on one side only - on the other side its body stands in the function, and the calls of that body count there. The numbers of the other calls say nothing until the two agree (`recoder probe <target> <function> --dump`, `recoder isolate`)' % ', '.join(tinfo['callees']))
        elif tv == 'unclear':
            T.append('calls-unclear')
            t.append('merged tails or calls missing - not decided: the %s gives its calls constants the other side has nowhere (%s; they may be made another way there). `recoder exec <unit> <function>` runs both, `recoder lint` names the calls' % (tinfo['side'], ', '.join('0x%x' % (v & 0xffffffff) for v in tinfo['consts'])))
        if tailA or tailB: t.append('instructions only one side has in the blocks of those calls: original %d, rebuild %d%s' % (len(tailA), len(tailB), '; first +0x%x%s `%s`' % (tailA[0].off, _ln(lines, tailA[0].off), tailA[0].text) if tailA else '; first rebuild +0x%x `%s`' % (tailB[0].off, tailB[0].text)))
        if td: T.append('tail-fewer' if sum(x['rebuilt'] - x['orig'] for x in td) < 0 else 'tail-more')
        D['tail'] = t
    if sg:
        D['sign'] = ['sign-sensitive instructions (original/rebuild): ' + ', '.join('%s %d/%d' % (k, v[0], v[1]) for k, v in list(sg.items())[:SHOW])]; T.append('sign')
    if datap:
        objs = collections.Counter(n for x, y, n in datap if n != 'anchor')
        D['data'] = ['%d paired instruction(s) reach the same static object through another offset (the static data of the unit is laid out another way): ' % len(datap) + '; '.join('+0x%x%s `%s` | `%s` (%s)' % (x.off, _ln(lines, x.off), x.text, y.text, n) for x, y, n in datap[:SHOW]) + (' ...' if len(datap) > SHOW else ''),
                     'objects: ' + ', '.join('%s x%d' % kv for kv in objs.most_common(SHOW))]
    if const:
        D['const'] = ['%d paired instruction(s) differ in a constant or a symbol: ' % len(const) + '; '.join('+0x%x%s `%s` | `%s`' % (x.off, _ln(lines, x.off), x.text, y.text) for x, y in const[:SHOW]) + (' ...' if len(const) > SHOW else '')]
    skip = ('copy', 'save', 'spill', 'jump') + (('it',) if n_if else ())
    so = [x for x in onlyA if _onesided(x) not in skip]; sr = [x for x in onlyB if _onesided(x) not in skip]
    if n_if:                                                        # (the branch one side has where the other executes conditionally belongs to the conversion)
        for lst, n_ in ((so, min(oneA.get('branch', 0), len(gob))), (sr, min(oneB.get('branch', 0), len(goa)))):
            for x in [x for x in lst if _onesided(x) == 'branch'][:n_]: lst.remove(x)
    if so or sr or form:
        t = ['instructions only one side has: original %d (%s), rebuild %d (%s)' % (len(so), _cnt(collections.Counter(_onesided(x) for x in so)), len(sr), _cnt(collections.Counter(_onesided(x) for x in sr)))]
        if so: t.append('original only, first: ' + '; '.join('+0x%x%s `%s`' % (x.off, _ln(lines, x.off), x.text) for x in so[:SHOW]))
        if sr: t.append('rebuild only, first: ' + '; '.join('+0x%x%s `%s`' % (x.off, _ln(rlines, x.off), x.text) for x in sr[:SHOW]))
        if form: t.append('%d paired instruction(s) of another condition / flag-setting form: ' % len(form) + '; '.join('+0x%x%s `%s` | `%s`' % (x.off, _ln(lines, x.off), x.text, y.text) for x, y in form[:3]))
        D['struct'] = t
    # ---- the first instruction of the original that is not in place and the same
    lp = {id(x): (y, 'another constant / symbol') for x, y in const}; lp.update({id(x): (y, 'conditional on one side only') for x, y in ifc})
    lp.update({id(x): (y, 'the same static object at another offset from its anchor') for x, y, n in datap})
    lp.update({id(x): (y, 'the branch is inverted') for x, y in inv}); lp.update({id(x): (y, 'another condition / form') for x, y in form})
    first = None; prev = None
    for i, x in enumerate(IA):
        j = pairB.get(i); ln = lines.at(x.off) if lines else None
        if j is not None and rnd.get(i, 0) == 0:
            if key(x) != key(IB[j]) and not (i in asame and key(x, imms=False) == key(IB[j], imms=False)): first = dict(at=x.off, line=ln, original=x.text, rebuilt=IB[j].text, rat=IB[j].off, what='another register / sp offset'); break
            prev = j; continue
        if j is not None: first = dict(at=x.off, line=ln, original=x.text, rebuilt=IB[j].text, rat=IB[j].off, what='stands elsewhere in the rebuild (+0x%x)' % IB[j].off)
        elif id(x) in lp: y, wh = lp[id(x)]; first = dict(at=x.off, line=ln, original=x.text, rebuilt=y.text, rat=y.off, what=wh)
        else: first = dict(at=x.off, line=ln, original=x.text, rebuilt=None, what='only the original has it')
        nx = (prev + 1) if prev is not None else 0
        if nx < len(IB): first['here'] = dict(at=IB[nx].off, text=IB[nx].text)                 # what the rebuild has at this place
        break
    if first is None and len(IB) > len(pairB):
        j = next(j for j in range(len(IB)) if j not in set(pairB.values()))
        first = dict(at=None, line=None, original=None, rebuilt=IB[j].text, rat=IB[j].off, what='only the rebuild has it')
    res['first'] = first
    # ---- the stretches of the original that differ, the largest first (the first difference in address order can be the consequence of a later one)
    pB = set(pairB.values()); loosely = {id(y) for d_ in (const, ifc, inv, form) for x_, y in d_} | {id(y) for x_, y, n_ in datap} | {id(y) for x_, y in condx}
    extra = collections.Counter(); prev_i = -1; inv_pair = {j: i for i, j in pairB.items() if rnd.get(i, 0) == 0}
    for j, y in enumerate(IB):                                       # what the rebuild alone has, at the place of the original it stands behind
        if j in inv_pair: prev_i = inv_pair[j]
        elif j not in pB and id(y) not in loosely: extra[min(len(IA) - 1, prev_i + 1)] += 1
    cat = []
    for i, x in enumerate(IA):
        j = pairB.get(i)
        if j is not None and rnd.get(i, 0) == 0: cat.append('' if (key(x) == key(IB[j]) or i in asame) else 'reg')
        elif j is not None: cat.append('moved')
        elif id(x) in lp: cat.append('pair')
        else: cat.append('only')
    spans = []; i = 0; GAP = 2
    while i < len(IA):
        if not cat[i] and not extra[i]: i += 1; continue
        e = i; q = i + 1
        while q < len(IA) and q - e <= GAP + 1:
            if cat[q] or extra[q]: e = q
            q += 1
        cn = collections.Counter(cat[z] for z in range(i, e + 1) if cat[z]); ex = sum(extra[z] for z in range(i, e + 1))
        hard = cn['moved'] + cn['pair'] + cn['only'] + ex
        spans.append(dict(at=IA[i].off, end=IA[e].off + IA[e].n, n=e - i + 1, hard=hard, only_original=cn['only'], only_rebuilt=ex, moved=cn['moved'], other=cn['pair'], regs=cn['reg'],
                          lines=lines.span(IA[i].off, IA[e].off + IA[e].n)[:4] if lines else [], text=IA[i].text))
        i = e + 1
    res['spans'] = sorted(spans, key=lambda z: (-z['hard'], -z['regs'], z['at']))[:8]; res['nspans'] = len(spans)
    res['moved'] = moved[:24]
    res['groups_only'] = dict(original=[dict(at=g['at'], line=lines.at(g['at']) if lines else None, cc=g['cc'], form=g['form'], n=g['n'], text=g['text']) for g in goa],
                              rebuilt=[dict(at=g['at'], line=rlines.at(g['at']) if rlines else None, cc=g['cc'], form=g['form'], n=g['n'], text=g['text']) for g in gob])
    res['tails'] = td; res['calls'] = cdiff; res['frame'] = fr; res['sign'] = sg; res['tail_verdict'] = tv; res['tail_lost'] = tinfo if tv in ('missing', 'unclear') else None
    res['subs'] = [[a, b, n] for (a, b), n in subs.most_common(12)]
    res['inverted'] = [dict(at=x.off, line=lines.at(x.off) if lines else None, original=x.text.split()[0], rebuilt=y.text.split()[0]) for x, y in inv[:24]]
    return res

def _cnt(c): return ', '.join('%s %d' % kv for kv in c.most_common(5)) or '-'

def _is_perm(subs):
    """Do the register substitutions form one consistent renaming (a -> b always, and no two to the same)? -> the mapping, or None."""
    m = {}
    for (a, b), n in subs.items():
        if m.setdefault(a, b) != b: return None
    return m if len(set(m.values())) == len(m) and m else None

def _counterpart(g, I, pair, O):
    """What the other side has where this side has a conditional group: the conditional branch in front of the instruction that is
    paired with the one behind the group (or with the one in front of it) -> text, or None."""
    j = g['idx'] + g['n'] + (1 if I[g['idx']].mn == 'it' else 0)
    cand = []
    for q in list(range(j, min(j + 4, len(I)))) + list(range(g['idx'] - 1, max(-1, g['idx'] - 4), -1)):
        p = pair.get(q)
        if p is not None: cand.append(p)
    for p in cand:
        for q in range(max(0, p - 8), min(len(O), p + 8)):
            y = O[q]
            if y.kind == 'br' and y.cc in (g['cc'], _INV.get(g['cc'])): return 'a branch `%s` at +0x%x' % (y.text.split()[0], y.off)
    return None

# ---------------------------------------------------------------- hints
def load_hints(extra=None):
    """Hints per kind: the packaged file, then the project's (its hints come first) -> {kind: dict(title, means, hints[dict(ref, text, when)])}."""
    import tomllib
    out = {}; files = [os.path.dirname(os.path.abspath(__file__)) + '/knowledge/why.toml']
    if extra is None:
        try:
            from . import config
            c = config.get(required=False)
            if c is not None and getattr(c, 'why_hints', None): extra = c.why_hints
        except BaseException: extra = None
    for f in files + ([extra] if isinstance(extra, str) else list(extra or ())):
        if not f or not os.path.isfile(f): continue
        with open(f, 'rb') as fh: d = tomllib.load(fh)
        for k, v in (d.get('kind') or {}).items():
            e = out.setdefault(k, dict(title=k, means='', hints=[]))
            if v.get('title'): e['title'] = v['title']
            if v.get('means'): e['means'] = v['means']
            hs = [dict(ref=str(h.get('ref', '')), text=h.get('text', ''), when=h.get('when')) for h in v.get('hint', [])]
            e['hints'] = hs + e['hints'] if f != files[0] else e['hints'] + hs
    return out

def hints_for(row, H, n=3):
    """The hints of the kinds of one result, the primary kind first: [(kind, ref, text)]. A hint with `when` is given only when
    the result has that tag; such a hint comes before the general ones."""
    out = []; tags = set(row.get('tags') or ())
    ks = [x for x in (row.get('kinds') or []) if x[0] == row.get('kind')] or [[row.get('kind'), 1, 0]]
    ks += [x for x in (row.get('kinds') or []) if x[0] != row.get('kind')]
    for k, share, cnt in ks[:3]:
        hs = [h for h in (H.get(k) or {}).get('hints', []) if not h['when'] or h['when'] in tags]
        hs.sort(key=lambda h: 0 if h['when'] else 1)
        for h in hs[:n if k == row.get('kind') else max(1, n - 1)]: out.append((k, h['ref'], h['text']))
    if 'sign' in tags and row.get('kind') != 'sign':
        for h in (H.get('sign') or {}).get('hints', [])[:1]: out.append(('sign', h['ref'], h['text']))
    return out

# ---------------------------------------------------------------- an object against the original
def explain(orig, obj, names=None, lines=None, rlines=None, every=False):
    """The functions of object obj that differ from the original (or the named ones; every: the matching ones too) -> [dict]:
    name, oname, grade, osize, rsize, kind, ... (classify). lines / rlines: callables name, address, size -> Lines | None."""
    O = fcmp.load(orig); R = fcmp.load(obj); out = []
    r = fcmp.compare_obj(orig, obj, names or None, diff=True)
    for x in r['funcs']:
        if x['grade'] in ('missing', 'extra') or x.get('foreign'):
            if names: out.append(dict(name=x['name'], grade=x['grade'], kind=None, note=x.get('note') or x['grade']))
            continue
        if x['grade'] == 'match' and not (every or names): continue
        c = next((i for i in O.funcs.get(x['oname'], ()) if (O.syms[i][2] & ~1) == x.get('oaddr')), None)
        if c is None: c = (O.funcs.get(x['oname']) or [None])[0]
        if c is None: continue
        A = O.body(c); B = R.body(x['si'])
        la = lines(x['oname'], A.start, A.size) if lines else None; lb = rlines(x['name'], B.start, B.size) if rlines else None
        try: row = classify(A, B, lines=la, rlines=lb)
        except Exception as e: row = dict(kind=None, error='%s: %s' % (type(e).__name__, str(e)[:160]), grade=x['grade'], osize=x['osize'], rsize=x['rsize'], dsize=(x['rsize'] or 0) - (x['osize'] or 0), tags=[], kinds=[], detail={})
        row.update(name=x['name'], oname=x['oname'], renum=bool(x.get('renum')), oaddr=x.get('oaddr'))
        if x.get('layout'): row['layout'] = x['layout']
        row['gap'] = _gap(O, x.get('oaddr'), x['osize'])
        out.append(row)
    return out

def _gap(O, addr, size):
    """Bytes between the end of the function and the next function of the original (None when not known / a relocatable original)."""
    if O.rel or addr is None or not size: return None
    K = O.func_addrs(); i = bisect.bisect_right(K, addr)
    return K[i] - (addr + size) if i < len(K) and 0 <= K[i] - (addr + size) < 64 else None

# ---------------------------------------------------------------- sizes: what a change of size does to the code behind the unit
def _unit_end(P, names):
    """Where the last of the named functions ends in linked file P (names: {symbol: size}; a function is taken by name and size) -> address | None."""
    end = None
    for n, sz in names.items():
        for si in P.funcs.get(n, ()):
            a = P.syms[si][2] & ~1
            if P.syms[si][3] == sz and (end is None or a + sz > end): end = a + sz
    return end

def link_room(orig, prod, osizes, rsizes):
    """What stands behind the code of a unit in the rebuilt linked product, against the original.
    osizes / rsizes: {function symbol: size} of the unit in the original / in its objects. -> dict | None:
      gap     bytes between the end of the unit's last function and the next function of the rebuilt product (padding: the unit
              can grow by that much before what follows moves)        ogap   the same in the original
      align   the alignment the next function stands on in both files (a power of two, at most 4096 - an upper bound of its real
              alignment: shrinking by align - gap or more can move it)
      shift   address of that next function in the rebuild minus its address in the original (0: what follows the unit stands
              where it does in the original), None when the two files have another function there
      next    its name"""
    try: P = fcmp.load(prod); O = fcmp.load(orig)
    except Exception: return None
    if P.rel or O.rel: return None
    er, eo = _unit_end(P, rsizes), _unit_end(O, osizes)
    if er is None or eo is None: return None
    def nxt(X, e):
        K = X.func_addrs(); i = bisect.bisect_left(K, e)
        return K[i] if i < len(K) else None
    nr, no = nxt(P, er), nxt(O, eo)
    if nr is None or no is None: return None
    na, nb = set(P.names_at(None, nr)) | set(P.names_at(None, nr | 1)), set(O.names_at(None, no)) | set(O.names_at(None, no | 1))
    al = 1
    while al < 4096 and nr % (al * 2) == 0 and no % (al * 2) == 0: al *= 2
    return dict(gap=nr - er, ogap=no - eo, align=al, shift=(nr - no) if (na & nb) else None, next=sorted(na & nb or na)[0] if (na or nb) else None)

def sizes(rows, orig=None, prod=None, osizes=None, rsizes=None):
    """The size balance of a unit: rows = every function of its objects that differs (dicts with name, osize, rsize) ->
    dict(net: bytes the rebuild's functions are larger in sum, larger / smaller: [[name, bytes]] by amount,
    room: link_room of the rebuilt product against the original)."""
    d = [(r['name'], (r.get('rsize') or 0) - (r.get('osize') or 0)) for r in rows if r.get('osize') is not None and r.get('rsize') is not None]
    d = [x for x in d if x[1]]
    out = dict(net=sum(x[1] for x in d), larger=sorted([list(x) for x in d if x[1] > 0], key=lambda x: -x[1]), smaller=sorted([list(x) for x in d if x[1] < 0], key=lambda x: x[1]), room=None)
    if prod and orig and rsizes and osizes and os.path.isfile(prod): out['room'] = link_room(orig, prod, osizes, rsizes)
    return out

def room_text(S):
    r = S.get('room') if S else None
    if not r: return ''
    if r['shift'] == 0:
        return 'the code behind the unit (%s) stands where it does in the original, %d B behind the end of the unit: the unit can grow by %d B before it moves (and shrink by at most %d B: it stands on a multiple of %d)' % (
            r['next'], r['gap'], r['gap'], max(0, r['align'] - r['gap'] - 1), r['align'])
    if r['shift'] is None: return 'the code behind the unit is not that of the original (%s)' % r['next']
    return 'the code behind the unit (%s) stands %+d B from its place in the original (padding in front of it: rebuild %d B, original %d B)' % (r['next'], r['shift'], r['gap'], r['ogap'])

def size_lines(row, S):
    """What the size of one function means for the unit (S = sizes(...)) -> text lines."""
    ds = row.get('dsize') or 0; L = []
    if S is None: return L
    L.append('unit: the functions of the rebuild are %+d B in sum against the original (%d larger, %d smaller)' % (S['net'], len(S['larger']), len(S['smaller'])))
    r = S.get('room')
    if r: L.append(room_text(S))
    if ds and r and r['shift'] == 0:
        need = -ds                                                   # matching this function changes the unit by this many bytes
        fits = (need <= r['gap']) if need > 0 else (-need <= r['align'] - r['gap'] - 1)
        if fits: L.append('matching this function alone (%+d B) leaves what follows the unit in place' % need)
        else:
            other = S['larger'] if need > 0 else S['smaller']; cand = [x for x in other if x[0] != row['name']][:5]
            L.append('matching this function alone (%+d B) moves what follows the unit - pair it with %s elsewhere%s' % (
                need, ('%d B or more saved' % (need - r['gap'])) if need > 0 else ('%d B or more added' % (-need - (r['align'] - r['gap'] - 1))),
                (': ' + ', '.join('%s %+d' % (n, v) for n, v in cand)) if cand else ' (no function of the unit is %s than in the original)' % ('larger' if need > 0 else 'smaller')))
    elif ds and r and r['shift']:
        L.append('matching this function (%+d B) brings what follows %s its place (%+d B -> %+d B)' % (-ds, 'closer to' if abs(r['shift'] - ds) < abs(r['shift']) else 'further from', r['shift'], r['shift'] - ds))
    return L

# ---------------------------------------------------------------- text
def title(row, H):
    k = row.get('kind')
    if k is None: return row.get('note') or row.get('error') or '?'
    t = (H.get(k) or {}).get('title') or k
    return t

def span_text(z):
    """One stretch of res['spans'] as text."""
    what = ', '.join(t for t in ('%d only the original' % z['only_original'] if z['only_original'] else '', '%d only the rebuild' % z['only_rebuilt'] if z['only_rebuilt'] else '', '%d stand elsewhere' % z['moved'] if z['moved'] else '',
                                 '%d another constant / condition' % z['other'] if z['other'] else '', '%d another register / sp offset' % z['regs'] if z['regs'] else '') if t)
    return '+0x%x..+0x%x%s: %d instruction(s) - %s; begins `%s`' % (z['at'], z['end'], (' (line%s %s)' % ('s' if len(z['lines']) > 1 else '', ', '.join(z['lines']))) if z.get('lines') else '', z['n'], what, z['text'])

TAIL_TEXT = {'tail-merged': 'merged tails - same calls, likely the same behaviour', 'calls-missing': 'calls missing', 'calls-unclear': 'merged tails or calls missing - not decided', 'inline-differs': 'another inlining decision'}
def tail_note(row):
    """` (merged tails - ...)` / ` (calls missing)` for a result whose calls differ in number, else ''."""
    return next((' (%s)' % v for k, v in TAIL_TEXT.items() if k in (row.get('tags') or ())), '')

def brief(row):
    """`kind [pure | + others]` for one result."""
    k = row.get('kind')
    if k in (None, 'match', 'align'): return k or '-'
    ks = row.get('kinds') or []
    kt = k + (tail_note(row) if k == 'tail' else '')
    if len(ks) < 2: return '%s (only)' % kt
    own = next((s for kk, s, n in ks if kk == k), 0)
    return '%s %d%% + ' % (kt, round(own * 100)) + ' '.join('%s %d%%' % (kk, round(s * 100)) for kk, s, n in [x for x in ks if x[0] != k][:3])

def fmt(row, H=None, v=False, nhints=3, S=None):
    """One result as text lines. S: sizes(...) of the unit (for what a change of size does to the link)."""
    H = H if H is not None else load_hints(); L = []
    if row.get('kind') is None:
        return ['%s  %s' % (row['name'], row.get('note') or row.get('error') or 'not classified')]
    ds = row.get('dsize') or 0
    head = '%s  %s  orig=%s rec=%s (%s B)' % (row['name'], (row.get('grade') or '').upper(), row.get('osize'), row.get('rsize'), ('%+d' % ds) if ds else '+0')
    if row.get('d') is not None: head += '  d%d bt%d%s' % (row['d'], row['bt'] or 0, ' pool%d' % row['pool'] if row.get('pool') else '')
    L.append(head)
    ks = row.get('kinds') or []
    L.append('  kind: %s%s%s' % (title(row, H), tail_note(row) if row.get('kind') == 'tail' else '', (' - nothing else' if len(ks) < 2 else ' - almost nothing else') if row.get('pure') else ''))
    if ks and not (row.get('pure') and len(ks) == 1): L.append('  shares (instructions): ' + ', '.join('%s %d%% (%d)' % (k, round(s * 100), n) for k, s, n in ks))
    m = (H.get(row['kind']) or {}).get('means')
    if m and v: L.append('  what it means: %s' % m)
    c = row.get('counts')
    if c and row.get('insns'):
        L.append('  instructions: original %d, rebuild %d - %d the same, %d another register, %d another sp offset, %d both; %d moved (%d to another block place, %d inside a block); %d branch(es) inverted; only the original %d, only the rebuild %d' % (
            row['insns'][0], row['insns'][1], c['same'], c['reg'], c['slot'], c['regslot'], c['moved_blocks'] + c['moved_inside'], c['moved_blocks'], c['moved_inside'], c['inverted'], sum(c['only_original'].values()), sum(c['only_rebuilt'].values())))
    f = row.get('first')
    if f and f.get('at') is not None:
        L.append('  first difference: +0x%x%s  original `%s`%s - %s%s' % (f['at'], ' (line %s)' % f['line'] if f.get('line') else '', f['original'], ' | rebuild `%s`' % f['rebuilt'] if f.get('rebuilt') and 'here' not in f else '', f['what'],
                                                                 '; the rebuild has `%s` here (+0x%x)' % (f['here']['text'], f['here']['at']) if f.get('here') else ''))
    elif f: L.append('  first difference: the rebuild alone has `%s` (+0x%x)' % (f['rebuilt'], f['rat']))
    elif row.get('at') is not None: L.append('  first difference: +0x%x (%s)' % (row['at'], row.get('why')))
    sp = [z for z in (row.get('spans') or []) if z['hard']] or (row.get('spans') or [])
    if row.get('nspans', 0) > 1 and sp:
        L.append('  largest stretches that differ (%d in all; the first difference in address order can be the consequence of a later one - registers and block places are decided for the whole function):' % row['nspans'])
        for z in sp[:None if v else 4]: L.append('          ' + span_text(z))
    order = [k for k, s, n in ks] + [k for k in KINDS if k in row.get('detail', {}) and k not in [kk for kk, s, n in ks]]
    for k in order:
        for i, t in enumerate(row['detail'].get(k, ())[:None if v else 5]): L.append('  %-7s %s' % ((k + ':') if i == 0 else '', t))
    if ds or S:
        t = '  size:   rebuild %+d B against the original' % ds if ds else '  size:   as the original'
        if row.get('gap') is not None and ds: t += '; %d B of padding behind the function in the original' % row['gap']
        L.append(t)
        for x in size_lines(row, S) if (ds or v) else (): L.append('          %s' % x)
    for k, ref, text in hints_for(row, H, nhints): L.append('  try [%s] %s: %s' % (k, ref, text))
    return L

def table(rows, H=None, hints=True, nhints=2):
    """The functions of a unit grouped by their primary kind -> text lines."""
    H = H if H is not None else load_hints(); L = []; by = collections.OrderedDict()
    for k in KINDS + (None,): by[k] = []
    for r in rows: by.setdefault(r.get('kind'), []).append(r)
    wn = max([len(r['name']) for r in rows] + [8])
    for k, rs in by.items():
        if not rs or k == 'match': continue
        L.append('== %s (%d)%s' % ((H.get(k) or {}).get('title') or k or 'not classified', len(rs), '  - %s' % H[k]['means'] if k in H and H[k].get('means') else ''))
        for r in sorted(rs, key=lambda r: (not r.get('pure'), -(r.get('kinds') or [[0, 0, 0]])[0][1], r['name'])):
            if k is None: L.append('  %-*s %s' % (wn, r['name'], r.get('note') or r.get('error') or '')); continue
            ds = r.get('dsize') or 0
            L.append('  %-*s %-13s %5s/%-5s %-6s %-9s %s' % (wn, r['name'], r.get('cu') or '', r.get('osize'), r.get('rsize'), ('%+d' % ds) if ds else '=', 'd%s bt%s' % (r.get('d'), r.get('bt')) if r.get('d') is not None else '',
                                                    brief(r) + ('  [%s]' % ' '.join(t for t in r.get('tags', ()) if t not in ('thumb', 'arm', 'size-larger', 'size-smaller')) if r.get('tags') else '')))
        if hints and k is not None:
            seen = {}
            for r in rs:
                for kk, ref, text in hints_for(r, H, nhints):
                    if kk == k and (ref, text) not in seen: seen[(ref, text)] = 1
            for ref, text in list(seen)[:4]: L.append('     try %s: %s' % (ref, text))
    return L
