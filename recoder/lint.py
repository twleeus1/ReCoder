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
A conditional branch that an earlier one has decided - the value it compares is a constant on every way to it (`cmp r4, #0 ; bne` and later
`rsb r3, r4, #0 ; tst r5, r3 ; bne`: r3 is 0) - has one edge only: the edge not taken and the blocks only it leads to are no paths.
Value sources (where a value comes from, whatever register or stack slot carries it). The argument words of every call site and the
value in the return register at every return are followed back through copies, spills and joins to what produced them: a constant,
the result of a call (which one), a value the function was entered with (an argument), a load from memory (a global, a member at an
offset, the stack), something computed, or nothing at all. Where a branch has compared the value with a constant it is that constant on
the equal side (`bl f ; subs r3, r0, #0 ; bne ... ; use r3` passes 0; `cmn r5, #1 ; beq` tells -1; a compare with the address of an
object tells that address, whether the file is linked or not) and not that constant on the other side: a value that was 0 on one way
into a join and is tested behind it (`if (p) use(p)`) has no source 0 where it is used. A conditional run reads as the arm that ran
wherever the flags are known - under the same condition (IT block, conditional execution), and on each edge of the conditional branch
that follows on the same flags, also when an unconditional instruction lies between (`movlt r4, r5 ; ldr r2, [sp] ; blt`: r4 is r5 on
the taken edge). free(0) / delete of a null pointer does nothing: a 0 only one side passes there is no finding (the compiler may
skip the call on that way). Call sites are paired like for the path facts (target + constant arguments, and the target as a whole);
how many words a call takes comes from the prototype tables, the format string, the code of the callee in the linked original, or a
mangled C++ name - a call of which nothing is known is not looked at.
Argument words (v9). The constant arguments of a call (arg) and the key of a call site are read from the words the target takes, in
this order: the tables of fixed prototypes; a function with a format string: every word (the site decides); the code of the function
in the linked original - 1 + the highest of r0-r3 it reads before writing - when it is conclusive, i.e. no argument register can
reach unwritten a call whose own arguments are not known (through a pointer, to a function that is neither in the tables nor
defined in the original nor named with its parameter types); where the code leaves that open, or there is no such code, the
parameter list of a mangled C++ name (the larger of the two: a name may be one short - a class result - or one long - a static
member -, the code never reads too many); a target of which none of these tells: every word, as before v9. A register beyond the
words - one that holds a constant set early for another path (`movw r2, #half` in front of a branch, `bl f(int, char)` on one side
of it) - is no argument, no key and no integer constant of the function; an argument word the function never reads is no behaviour.
Locals, stack slots, computed values, bit tests (v10).
  which local   Two sides that pass the address of a local pass the same local when its other roles agree: a local is known by the
          argument words that are its address and no other's, at the sites of a call key both sides have (a stack position says
          nothing across two builds). A role that pairs two locals each of which shares more roles with another local is an
          argument source finding, each side named by such a role: `log('... %s') arg6=&local (arg0 of sprintf('%s/%s'))`
          against `&local (arg0 of sprintf('%s &'))`. One role against one, or a local without another role, tells nothing.
  stack slots   A load from a slot of the function's own whose content the state does not hold (two ways join, one of them without
          the slot; no slot is trusted across a call because the address of a local is handed out at a position that is not
          known) is followed back to the stores that reach it, path by path - a spill slot that holds one pointer for most of the
          function and is used again on one way gives each load what was stored on the ways to it. Own slots are those below
          the lowest local whose address the function takes at a known position. What a later branch told of the stored value
          (`str r0, [sp, #4] ; cmp r0, #0 ; bne`) holds for the load. `ldm` / `stm` through a register that holds a stack address
          read and write slots like the sp-relative forms.
  computed      A computed value carries what it is computed from (an argument, a local, anything else that is known). Computed on
          one side against `argument + n` / `&local` on the other is no finding only when the computation starts from that
          argument / from a local, or it is not known what from (an element of an array inside the object); `table[index]` through
          a loaded pointer against `this + n` is one.
  bit tests     A flag-setting shift by a constant is the test of the bits it moves into the flags, the same relation as the `tst` /
          `cmp` of that test (`lsls r3, r0, #22 ; bmi` = `tst r0, #512 ; bne`; see guard_rel); so is a compare with 0 of a value
          made by `and` / `bic` / `ubfx` / a shift right with a constant (`ubfx r3, r0, #0, #12 ; cbz r3`). The mask of such a test is
          an integer constant of the function as far as the other side uses it.
  asrc    argument source: an argument word whose sources differ (`note('start(%d)') arg1=0` against `arg1=[+0x4]`)
  awid    argument width (v11): how wide an argument word is as it is handed over - narrowed to 8 / 16 bits on its way into the
          register (uxtb / sxth, a byte or halfword load - also of a word spilled to a slot of the function's own -, `and` 0xff /
          0xffff, a shift left and back by 24 / 16) on one side, a whole word on the other (`f((unsigned char)x)` against `f(x)`
          where both sources read `computed`). A value is as wide as where it is made; a constant has no width; a word with
          several widths on a side, or an unknown one, tells nothing.
  rsrc    return value source: the same for the returned value - r0, r0:r1 for a double-word value, d0 when the object uses the hard-float
          calling convention (read from its build attributes) and the function sets d0 for the caller; a function that sets none of them
          on either side returns nothing and is not compared
  rundef  return value undefined: on one side a return is reached with the register as a call left it that leaves no value there, or
          holding what a temporary left (`return;` in a function with a result, the end of a function without a return)
Register numbers, block placement, instruction order, literal-pool positions and the stack frame do not enter the result (stack-relative accesses are dropped).
Grades  A certain (strings, call targets, floats, global names, log lines)  B likely (large integer constants, call counts, constant arguments, global offsets,
          call always followed by, call condition reversed, argument source, return value source, return value undefined)
        C for reference (call conditions - comparisons that mean the same after an earlier test read differently -, small constants, field offsets,
          returns, stores, order of global stores, items only in an expanded body, addresses into the middle of a string, a float constant
          whose words the other side has as integers (0.0 always: `vstr` of a loaded 0.0 against two integer zero words) - these also
          change with optimisation differences)
A function's own .part pieces are merged into the body; when a call target exists on one side only, is a user function, and traces of its
body are found on the other side, the body is expanded (an inlining difference) and the comparison repeated.
A value of the original (linked file) that may be an integer or an address is decided by looking at the rebuilt side (certain through relocations).
Where two such values are added (an anchor plus an offset that happens to lie in the address range of the code) the one in whose section the sum lies is the address.
A block whose predecessors are unknown (a landing pad of the unwinder) takes over r4-r11 only where the register holds one value in the whole function.
What is placed after a call that does not return (`bl __stack_chk_fail` behind the epilogue, a throw) or after a trap (`udf`: __builtin_trap, the end of a path
the compiler has proved undefined) is not reached from it: the state of such a tail does not flow on, and the trap is a way out of the function for the path facts.
A section anchor names an object only where it is used with its offset (`.bss+0` put away in a stack slot and read back as base of `[rX, #4]` is the object at +4,
not the first object of the section - and an anchor behind the end of the data of a linked executable is no integer constant); the slots below every stack position
whose address the function takes are the compiler's own and keep their value across calls.

Usage: python -m recoder.lint <original ELF> <rebuilt .o|linked file> [function...] [-a (matching functions too)] [-v] [-d (print fact sets)]      module: lint_obj(), findings()"""
import os, re, sys, struct, hashlib, collections
from . import fcmp
from .fcmp import u16, u32, sx, M32, norm
from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM, CS_MODE_THUMB
from capstone import arm_const as AC

VERSION = 13           # 2: stack arguments of stm sp,{...,lr}; per-edge state for a conditional-execution run followed by a conditional branch
                       # 3: path facts (call always followed by, call condition); stack arguments are the contiguous slots the function does not read back;
                       #    Thumb-2 word switch tables (adr + ldr.w pc) and the length of tbb / tbh tables
                       # 4: lr as a value register in compares / index operands; a block with unknown predecessors inherits a register only when
                       #    nothing else is ever put into it; anchor + offset of a linked executable when the offset falls into the image
                       # 5: no flow from a call that does not return into the block placed after it; the compiler's own stack slots survive calls in a
                       #    function that hands out the address of a local; an anchor that is only put away, or is the base of a memory operand, does
                       #    not name the object in front of it; no arguments beyond the prototype of a C library function
                       # 6: double-word (64-bit) compares are comparisons of the path facts (cmp + cmpeq, cmp + sbcs); a call condition both sides
                       #    have the other way round with a constant that is no small number is grade B (flip)
                       # 7: value sources - where the arguments of a call and the returned value come from (argument source, return value source,
                       #    return value undefined); a stack slot that holds two values at a join stays one named unknown; a float constant whose words
                       #    the other side has as integers is grade C; the edge a decided branch never takes is no path; movw + movt of one relocated
                       #    address pair up across an instruction of the opposite condition
                       # 8: value sources - a trap (udf) ends its path; the unequal side of a compare with a constant (a tested value is not that
                       #    constant behind the test); the condition of a branch holds for the conditional runs ahead of it on the same flags; a
                       #    compare with an address tells the same in a linked file and in an object; free(0) is no argument difference
                       # 9: the constant arguments of a call (arg, the key of a call site) are the words the target takes - by the prototype tables,
                       #    the code of the function in the linked original where it is conclusive, else a mangled C++ name - not every register that
                       #    holds a constant at the call; where the code leaves open whether a register is handed on, the name decides (value sources too)
                       # 10: which local an argument is the address of (by its roles in other calls, not its stack position); a load from a stack
                       #    slot of the function's own is followed to the stores that reach it, path by path (also through ldm / stm with another
                       #    base register); a computed value knows what it is computed from - against `argument + n` / `&local` it is no finding only
                       #    when it may start there; a flag-setting shift by a constant, and a compare with 0 of a masked or shifted value, read as
                       #    the bit test / compare they are (and their mask is no integer constant on one side only)
                       # 11: argument width - a value narrowed on its way into an argument register on one side only (awid, grade B); the
                       #    stack words a function reads above its frame without the limit of STKARGS (_stackwords: the size of a structure
                       #    passed by value, for `recoder exec`)
                       # 12: `call always followed by` of a destructor one side calls and the other has inlined (the inlined body of ~string
                       #    leaves a call of _M_destroy on a path of its own, and every site of the first call can reach one) is grade C (finl)
                       # 13: the calls that do not return are those the files of ONE lint show (the original, the object, its peers) - not
                       #    those of every file linted before in the process; what is kept per loaded file is kept under that set and per
                       #    what a file holds (an object rewritten at its path - the build before and after an edit - is read again)
CAP = 6                      # size limit of a value set (beyond it: 'unknown')
OPDEPTH = 6                  # how far back a computed value is followed for what it is computed from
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
               ('cmp', ('CMP', 'CMN', 'TST', 'TEQ')), ('it', ('IT',)), ('nop', ('NOP',)), ('udf', ('UDF',))):
    for _i in _ids(*_n): _K[_i] = _k
_W = {}
for _n, _w in (('LDR', 4), ('LDRB', 1), ('LDRH', 2), ('LDRSB', 1), ('LDRSH', 2), ('LDRD', 8), ('STR', 4), ('STRB', 1), ('STRH', 2), ('STRD', 8)):
    for _i in _ids(_n): _W[_i] = _w
_ID = {n: getattr(AC, 'ARM_INS_' + n, -1) for n in ('CMN', 'ORR', 'AND', 'BIC', 'EOR', 'LSL', 'LSR', 'ASR', 'BLX', 'TBH', 'LDMIB', 'LDMDB', 'LDMDA', 'STMDB', 'STMDA', 'STMIB', 'CBZ', 'TST', 'TEQ', 'CMP', 'SBC')}
_SHK = {_ID['LSL']: 'lsl', _ID['LSR']: 'lsr', _ID['ASR']: 'asr'}       # flag-setting shifts by a constant: kinds of a flag source (guard_rel)
_CCN = {getattr(AC, 'ARM_CC_' + n): n for n in ('EQ', 'NE', 'HS', 'LO', 'MI', 'PL', 'VS', 'VC', 'HI', 'LS', 'GE', 'LT', 'GT', 'LE')}
_CCINV = dict(EQ='NE', NE='EQ', HS='LO', LO='HS', MI='PL', PL='MI', VS='VC', VC='VS', HI='LS', LS='HI', GE='LT', LT='GE', GT='LE', LE='GT')
_CCSWAP = dict(EQ='EQ', NE='NE', HS='LS', LS='HS', LO='HI', HI='LO', GE='LE', LE='GE', LT='GT', GT='LT')      # condition after exchanging the two compared operands
_DREG = {}                   # capstone VFP register -> mask of the double registers it covers (s2k / s2k+1 = dk, qk = d2k + d2k+1)
for _i in range(32): _DREG[AC.ARM_REG_D0 + _i] = 1 << _i; _DREG[AC.ARM_REG_S0 + _i] = 1 << (_i // 2)
for _i in range(16): _DREG[AC.ARM_REG_Q0 + _i] = 3 << (2 * _i)
_FCONST = frozenset(_ids('FCONSTD', 'FCONSTS'))
_EXTW = {getattr(AC, 'ARM_INS_' + n, -1): w for n, w in (('UXTB', 'ub'), ('SXTB', 'sb'), ('UXTH', 'uh'), ('SXTH', 'sh'))}      # ... and how wide it leaves the value (width, v11)
_EXT = frozenset(_ids('UXTB', 'UXTH', 'SXTB', 'SXTH'))      # a narrowed copy of a register: the same value as far as its source goes
_MD = {}
def _md(thumb):
    m = _MD.get(thumb)
    if m is None:
        m = _MD[thumb] = Cs(CS_ARCH_ARM, CS_MODE_THUMB if thumb else CS_MODE_ARM); m.detail = True
    return m

class Ins:
    __slots__ = ('o', 'n', 'k', 'id', 'cc', 'ccv', 'sf', 'ops', 'wb', 'rr', 'rw', 'p', 'rel', 'mn', 'w', 'x', 'flow', 'thumb', 'vw', 'vr')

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
                I.p = None; I.rel = None; I.mn = '?'; I.w = 0; I.x = None; I.flow = None; I.thumb = k == 'T'; I.vw = I.vr = 0; out.append(I); pos += I.n
        i = j
    _flows(B, out)
    tg = set()
    for I in out:
        f = I.flow
        if f and f[0] == 'br' and f[1] is not None: tg.add(f[1])
        elif f and f[0] == 'tbl': tg.update(f[1])
    for i, I in enumerate(out):                             # movw + movt pair (no relocation, no branch target in between): movw carries the whole value, movt becomes an empty instruction
        if I.k != 'mov' or len(I.ops) != 2 or I.ops[1][0] != 'i' or I.ops[0][1] < 0 or not 0 <= I.ops[1][1] <= 0xffff: continue
        if I.rel is not None and I.rel[0] not in fcmp.MOVS: continue
        rd = I.ops[0][1]
        for J in out[i + 1:i + 14]:
            if J.o in tg: break                             # tail-merged movt (shared by several movw) - handled by value tracking
            if J.k == 'movt' and J.ops[0][1] == rd and J.ccv == I.ccv:
                if I.rel is None and J.rel is None: I.ops = [I.ops[0], ('i', ((J.ops[1][1] & 0xffff) << 16) | I.ops[1][1])]; J.k = 'nop'
                elif I.rel is not None and J.rel is not None and J.rel[0] in fcmp.MOVS and J.rel[1] == I.rel[1]: J.k = 'nop'     # the pair of a relocated address: the movw stands for the whole
                break                                                                                                              # (an instruction of the opposite condition may lie between the two)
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
    I.rr = [RN[q] for q in r if q in RN]; I.rw = [RN[q] for q in w if q in RN]; I.vw = I.vr = 0
    for q in w: I.vw |= _DREG.get(q, 0)                      # VFP registers written / read, as masks of d0-d31
    for q in r: I.vr |= _DREG.get(q, 0)
    k = B.item_at(I.o); I.p = B.pc.get(k) if k is not None else None; I.rel = B.rel.get(I.o); I.w = _W.get(c.id, 4); I.flow = None
    return I

def _flows(B, ins):
    """Flow kind: ('br', target inside the function|None, condition) ('ret',) ('jr', register) ('tbl', [targets]) ('trap',) - a call is not flow.
    ('trap',): `udf`, the permanently undefined instruction the compiler puts where the code must not go on (__builtin_trap, a path
    it has proved undefined): nothing follows it - what is placed behind it is reached from elsewhere only."""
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
        elif k == 'udf' and not I.cc: f = ('trap',)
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
    s = {}
    for k, v in a.s.items():                            # a stack slot both states hold: the same value stays; two values become one unknown named by the join
        w = b.s.get(k)                                  # (a spilled variable that is set on two paths - its sources can be looked up through the name)
        if w == v: s[k] = v
        elif w is not None: s[k] = opq(('stk', tag, k))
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
    __slots__ = ('val', 'flt', 'call', 'cref', 'off', 'arg', 'ret', 'store', 'ncode', 'seq', 'guard', 'ckey', 'nparts', 'amb', 'after', 'mayafter', 'asrc', 'aloc', 'awid', 'rsrc', 'rk', 'rleft')
    def __init__(self):
        self.val = set(); self.flt = set(); self.call = collections.Counter(); self.cref = {}; self.off = set(); self.arg = set(); self.ret = set(); self.store = set(); self.ncode = 0; self.seq = []
        self.after = set()                                  # (call X, call E): after every X site an E call follows on every path out of the function
        self.mayafter = set()                               # (call X, target M) for the calls M an inlined body leaves (INLINED): every X site can reach an M call
        self.amb = set()                                    # call targets with a site whose constant argument has several values (merged tails): compared by target only
        self.guard = set(); self.ckey = set(); self.nparts = 0      # guard: (call, constant arguments|None, flag source, constant, operands exchanged, condition); ckey: (call, constant arguments) of every call site
        self.asrc = set()                                   # value sources of call arguments: (call target, constant arguments of the site, argument word, source)
        self.aloc = set()                                   # which local an argument word is the address of: (call target, constant arguments, argument word, (stack position, frame) | None: not known)
        self.awid = set()                                   # how wide an argument word is as it is handed over: (call target, constant arguments, argument word, 'ub' | 'sb' | 'uh' | 'sh' | 'w')
        self.rsrc = set(); self.rk = {}                     # value sources of the returned value: (register 'r0' / 'r1' / 'd0', source); rk: register -> kinds of the instructions that write it last before a return
        self.rleft = set()                                  # (register, source) at a return that no write for the caller reaches: what a temporary left there
    def copy(self):
        f = Facts(); f.val = set(self.val); f.flt = set(self.flt); f.call = collections.Counter(self.call); f.cref = dict(self.cref); f.off = set(self.off)
        f.arg = set(self.arg); f.ret = set(self.ret); f.store = set(self.store); f.ncode = self.ncode; f.seq = list(self.seq)
        f.guard = set(self.guard); f.ckey = set(self.ckey); f.nparts = self.nparts; f.amb = set(self.amb); f.after = set(self.after); f.mayafter = set(self.mayafter)
        f.asrc = set(self.asrc); f.aloc = set(self.aloc); f.awid = set(self.awid); f.rsrc = set(self.rsrc); f.rk = {k: set(v) for k, v in self.rk.items()}; f.rleft = set(self.rleft); return f
    def merge(self, g, n=1, ret=False):
        self.val |= g.val; self.flt |= g.flt; self.off |= g.off; self.arg |= g.arg; self.store |= g.store; self.seq = self.seq + [(o + (1 << 24), n, f) for o, n, f in g.seq]
        self.guard |= g.guard; self.ckey |= g.ckey; self.amb |= g.amb; self.after |= g.after; self.mayafter |= g.mayafter; self.asrc |= g.asrc; self.aloc |= g.aloc; self.awid |= g.awid
        if ret:
            self.ret |= g.ret; self.rsrc |= g.rsrc; self.rleft |= g.rleft
            for k, v in g.rk.items(): self.rk.setdefault(k, set()).update(v)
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
        self.slowk = None                                   # the lowest of the positions that are known (some may not be: a pointer that is one of two locals) - see _sources (slot)
        self._taken = None                                  # collecting pass: the positions seen
        self.wide = _wide_pairs(self.ins); self._wv = {}    # double-word compares: offset of the second instruction -> (kind, first instruction); operand constants seen at the first
        self.hard = _hardfp(obj)
        if self.hard is None and self.L is not None: self.hard = _hardfp(self.L)
        self.pic = (obj.e['e_type'] == 'ET_DYN') if not obj.rel else any(r[0] in (fcmp.R_BASE_PREL, fcmp.R_GOT_BREL, fcmp.R_GOTOFF, fcmp.R_GOT_PREL) for r in B.rel.values())
        self.dead = set()                                   # edges (block, block) of branches that are decided: never taken (set by run)
        self.rec = None                                     # final pass: what the value sources need (states at calls and returns, addresses of loads, joins of conditional runs, compared values)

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
        succ = [[] for _ in L]; nr = NORETURN | _noret(self.L)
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
        self.slow = None; self.slowk = None; solve()
        if self.escaped:
            lows = []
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
                lows += [x for x in self._taken if x is not None]
                lo = None if (None in self._taken or not self._taken) else min(self._taken); self._taken = None
                if lo is None:
                    if self.slow is not None: self.slow = None; solve()
                    break
                if self.slow is not None and lo >= self.slow: break
                self.slow = lo; solve()
            else: self.slow = None; solve()             # still moving: trust no slot
            self.slowk = min(lows) if lows else None
        self.rec = dict(call=[], ret=[], ld={}, cc={}, cv={}, tr={}, cn={}, vld={}, vmv={}, spd=set(), alu={}, tst={}, sst={}, opr={})
        for i in range(len(L)):
            self.block(L[i], ends[i], (IN[i] or unknown(i)).copy(), F)
        dead = self.dead = self._sources(F, L, ends, succ, pred, at, OUT, TK, edge)
        self._paths(F, L, ends, succ, pred, at, dead)
        self.rec = None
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
            if I.id == _ID['CMP'] and ops[1] == ('i', 0) and ops[0][0] == 'r' and not ops[0][2]:      # `and r3, r0, #512 ; cmp r3, #0`: the bits of r0
                d = self._defkey(ops[0][1], st)
                if d is not None: return d
            b = cv(ops[1]); a = cv(ops[0]) if b is None and ops[1][0] == 'r' and not ops[1][2] else None
            K, rev = (b, False) if b is not None else ((a, True) if a is not None else (None, False))
            return (kind, neg(K) if I.id == _ID['CMN'] else K, rev)
        if k == 'sub': return ('cmp', cv(ops[-1]), False)
        if k == 'add': return ('cmp', neg(cv(ops[-1])), False)
        if k == 'rsb': return ('cmp', cv(ops[-1]), True)
        if k == 'log' and I.id == _ID['AND']: return ('tst', cv(ops[-1]), False)
        if k == 'mov' and len(ops) == 2 and ops[1][0] == 'r' and not ops[1][2]: return ('cmp', 0, False)
        if k in ('bl', 'icall', 'bad'): return None
        if k == 'sh' and I.id in _SHK:                      # `lsls rd, rm, #n` (`movs rd, rm, lsl #n`): a test of bits of rm, read by guard_rel with the condition
            amt = None
            if len(ops) == 3 and ops[2][0] == 'i' and ops[1][0] == 'r' and not ops[1][2]: amt = ops[2][1]
            elif len(ops) == 2 and ops[1][0] == 'r' and ops[1][3] and ops[1][2]: amt = ops[1][3]
            elif len(ops) == 2 and ops[1][0] == 'i': amt = ops[1][1]
            if amt is not None and 0 < amt < 32: return (_SHK[I.id], amt, False)
        return ('f:' + I.mn.split('.')[0], next((op[1] for op in ops if op[0] == 'i'), None), False)
    def _index(self, o):
        at = self.__dict__.get('_idx')
        if at is None: at = self._idx = {J.o: n for n, J in enumerate(self.ins)}
        return at.get(o)
    def _defkey(self, r, st):
        """A register that is compared with 0 (`cmp rX, #0`, cbz / cbnz) and holds what one earlier instruction made of another
        register by masking (and, bic, ubfx, sbfx) or shifting right with a constant -> ('tst0', mask, False): equal / not equal is
        the test of those bits of that register, as `tst` would ask it (`ubfx r3, r0, #9, #1 ; cbz r3` and `and r3, r0, #512 ;
        cmp r3, #0` are `tst r0, #512`; `lsr r3, r0, #5 ; cmp r3, #0` is `r0 u>= 32`); None otherwise. A narrowed copy (uxtb) is no
        such test - it is the value of a variable of that type -, nor is a value shifted left (a count scaled to a size)."""
        if not 0 <= r < 15: return None
        v = st.r[r]; a = next(iter(v)) if len(v) == 1 else None
        if a is None or a[0] != 'o' or a[2] or not isinstance(a[1], tuple) or len(a[1]) != 2 or not isinstance(a[1][0], int) or not isinstance(a[1][1], int): return None
        n = self._index(a[1][0]); J = self.ins[n] if n is not None else None       # (the register compared may be a copy of the one the instruction wrote)
        if J is None or J.cc or not J.ops or J.ops[0][:2] != ('r', a[1][1]): return None
        ops = J.ops; imm = ops[-1][1] if ops[-1][0] == 'i' else None; plain = all(op[0] == 'i' or (op[0] == 'r' and not op[2]) for op in ops)
        if not plain or imm is None: return None
        if J.k == 'log' and J.id in (_ID['AND'], _ID['BIC']) and len(ops) in (2, 3): m = imm & M32 if J.id == _ID['AND'] else ~imm & M32
        elif J.k == 'sh' and J.id in (_ID['LSR'], _ID['ASR']) and len(ops) in (2, 3) and 0 < imm < 32: m = (M32 << imm) & M32
        elif J.mn.split('.')[0] in ('ubfx', 'sbfx') and len(ops) == 4 and ops[2][0] == 'i' and 0 < imm <= 32 - ops[2][1]: m = ((1 << imm) - 1) << ops[2][1]
        else: return None
        return ('tst0', m, False) if m else None
    def _shiftmask(self, I, fk, F):
        """A flag-setting shift that tests bits (see guard_rel) uses no constant where a `tst` or `cmp` of the same test does: the
        mask, or the bound, of the test it is - by the condition of the next instruction that reads its flags - is a constant of
        the function as far as the other side has it ('weak': `lsls r3, r0, #22 ; bmi` against `tst r0, #512 ; bne` is no
        integer constant 512 on one side only)."""
        n = self._index(I.o); ins = self.ins; cc = None
        for J in ins[n + 1:n + 6] if n is not None else ():
            if J.k == 'it': continue
            if J.cc or J.k == 'cb': cc = _CCN.get(J.ccv) if J.cc else None; break
            if J.sf or J.flow is not None or J.k in ('bl', 'icall'): break
        r = guard_rel(fk[0], fk[1], False, cc) if cc is not None else None
        if r is not None and isinstance(r[1], int): self._maskfact(r, F)
    def _maskfact(self, r, F):
        """The constants a `tst` / `cmp` of the test r (a relation of guard_rel, or a mask) would use: 'weak' integer constants."""
        if isinstance(r, int): r = _bits(r, True)
        ks = {r[1]}
        if r[0] in ('u<', 'u>=') and r[1] > 0: ks |= {r[1] - 1, -r[1]}       # `cmp x, #2^n - 1 ; bhi`, `tst x, #-2^n`
        elif r[0] in ('<', '>=') and r[1] == 0: ks = {0x80000000}
        for K in ks:
            d = self.desc(('c', K & M32))
            if d is not None and d[0] == 'c': F.val.add(('weak', d))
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
    def _paths(self, F, L, ends, succ, pred, at, dead=()):
        """Path facts. A block 'must' reach call C when every path from its start to an exit of the function passes a C call (an endless
        loop exits at its entry block: 'before the next round').
          after  (X, C) when C must follow every X site;
          guard  a conditional branch (or return, or tail call) with one outcome that must and one that need not is the comparison that
                 decides C; so is the condition of a conditionally executed call.
        Sites of one call key (target, or target + constant arguments) count as one, so merged or duplicated tails give the same facts.
        dead: edges of branches that are decided (Fn._sources) - such an edge is none, and a block only it leads to is not there."""
        if not self.sites and not self.cst: return
        import bisect
        ins = self.ins; nb = len(L); N = len(ins); bidx = {s_: i for i, s_ in enumerate(L)}
        alive = None; decided = {i for i, j in dead}
        if dead:
            succ = [[j for j in ss if (i, j) not in dead] for i, ss in enumerate(succ)]
            alive = {0} | {i for i in range(nb) if not pred[i]}; todo = list(alive)
            while todo:
                for j in succ[todo.pop()]:
                    if j not in alive: alive.add(j); todo.append(j)
            succ = [ss if i in alive else [] for i, ss in enumerate(succ)]; pred = [[] for _ in range(nb)]
            for i, ss in enumerate(succ):
                for j in ss:
                    if i not in pred[j]: pred[j].append(i)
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
            if n is not None and (alive is None or bisect.bisect_right(L, n) - 1 in alive): bs[bisect.bisect_right(L, n) - 1].append((n, cb, sg, cc)); F.ckey.add((cb, sg))
        for b in bs: b.sort(key=lambda x: x[0])
        nr = NORETURN | _noret(self.L); cut = set()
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
            if i in cut or i in decided or f is None or not (X.cc or X.k == 'cb') or f[0] == 'tbl': continue
            if X.k == 'cb': fs = self.fk.get(X.o) or ('cmp', 0, False); cc = 'EQ' if X.id == _ID['CBZ'] else 'NE'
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
        for mk in set(INLINED.values()):                    # the call an inlined body leaves: which calls can reach one (after them the inlined function may run)
            mb = {}
            for i, q in xs.get((mk, None), ()): mb[i] = max(q, mb.get(i, -1))
            if not mb: continue
            can = back(list(mb))                            # blocks from which a block with such a call is reached (those blocks themselves too)
            for xk, ss in xs.items():
                if xk[0] != mk and all(q < mb.get(i, -1) or any(j in can for j in succ[i]) for i, q in ss): F.mayafter.add((xk, mk))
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

    # ---- value sources: where the arguments of a call and the returned value come from
    def _cmprec(self, I, st):
        """A flag-setting instruction (or cbz / cbnz) that compares one tracked value with a constant: rec['cv'][offset] = (name of the
        value, K) - on the way where the values are equal (Z set / cbz taken) the value named so is K, on the other way it is not K.
        `subs rd, rn, #K`, `adds`, `movs rd, rm` and `tst rn, rn` read like the compare they contain; `cmn rn, #K` compares with -K.
        K is a number, or the address atom of a relocatable file (`cmp r0, r3` with r3 = &object: in a linked file that address is a
        number - both kinds of file tell the same)."""
        if I.cc: return
        k = I.k; ops = I.ops; reg = None; K = None
        adr = lambda op: next((a for a in st.r[op[1]] if a[0] in ('a', 'X')), None) if (op[0] == 'r' and 0 <= op[1] < 15 and not op[2] and len(st.r[op[1]]) == 1) else None
        imm = lambda op: op[1] if op[0] == 'i' else (next((a[1] for a in st.r[op[1]] if a[0] == 'c'), None) if (op[0] == 'r' and 0 <= op[1] < 15 and not op[2] and len(st.r[op[1]]) == 1) else None)
        if k == 'cb': reg = ops[0][1]; K = 0
        elif k == 'cmp':
            if len(ops) != 2 or ops[0][0] != 'r' or ops[0][2]: return
            if I.id in (_ID['CMP'], _ID['CMN']):
                reg = ops[0][1]; K = imm(ops[1]); K = -K if (K is not None and I.id == _ID['CMN']) else K
                if K is None and I.id == _ID['CMP']: K = adr(ops[1])
            elif I.id == _ID['TST'] and ops[1][:2] == ('r', ops[0][1]) and not ops[1][2]: reg = ops[0][1]; K = 0
            elif I.id == _ID['TST']: self.rec['tst'][I.o] = [st.r[op[1]] if (op[0] == 'r' and 0 <= op[1] < 15 and not op[2]) else (op[1] if op[0] == 'i' else None) for op in ops]
        elif k in ('sub', 'add') and len(ops) in (2, 3) and ops[-2][0] == 'r' and not (len(ops) == 3 and ops[-2][2]):
            reg = ops[-2][1]; K = imm(ops[-1]); K = -K if (K is not None and k == 'add') else K
            if K is None and k == 'sub': K = adr(ops[-1])
        elif k == 'mov' and len(ops) == 2 and ops[1][0] == 'r' and not ops[1][2]: reg = ops[1][1]; K = 0
        if reg is None or K is None or not 0 <= reg < 15 or reg == 13: return
        v = st.r[reg]
        if len(v) == 1:
            a = next(iter(v))
            if a[0] == 'o': self.rec['cv'][I.o] = (a[1], (K - a[2]) & M32 if isinstance(K, int) else (addc1(K, -a[2]) or K))

    def _alurec(self, I, st):
        """A logical operation, shift or reverse subtraction of one register and a constant whose result the emulation does not know:
        rec['alu'][(offset, destination)] = (operation, value of the register, constant) - folded later where a branch has told the value."""
        ops = I.ops; k = I.k; plain = lambda op: op[0] == 'r' and 0 <= op[1] < 15 and not op[2]
        if not ops or ops[0][0] != 'r' or ops[0][1] < 0: return
        if k == 'log' and len(ops) in (2, 3) and plain(ops[-2]) and ops[-1][0] == 'i': x = (I.id, st.r[ops[-2][1]], ops[-1][1] & M32)
        elif k == 'rsb' and len(ops) == 3 and plain(ops[1]) and ops[2][0] == 'i': x = ('rsb', st.r[ops[1][1]], ops[2][1] & M32)
        elif k == 'mvn' and len(ops) == 2 and plain(ops[1]): x = ('mvn', st.r[ops[1][1]], 0)
        elif k == 'sh' and len(ops) == 3 and ops[2][0] == 'i' and plain(ops[1]): x = (I.id, st.r[ops[1][1]], ops[2][1])
        elif k == 'sh' and len(ops) == 2 and ops[1][0] == 'i': x = (I.id, st.r[ops[0][1]], ops[1][1])
        else: return
        self.rec['alu'][(I.o, ops[0][1])] = x
    def _cdesc(self, v): return self.desc(('c', v & M32))
    def _ldsrc(self, x, stk, base):
        """Source of a value loaded from memory, by the address: a global (+offset), a member (offset from a pointer that is itself a
        plain value - base(name) tells: with a pointer that is computed the offset says nothing, one computed from the stack pointer
        points into the stack), the stack, unknown."""
        if x is None or x[0] is None: return {('ld', ('stk',) if stk else ('?',))}
        out = set()
        for a in x[0]:
            if x[1]: a = addc1(a, 4 * x[1]) or ('?',)
            k = a[0]
            if k == 'o': b = base(a[1]); out.add(('ld', ('stk',) if '&' in b else (('?',) if ('op' in b or 'unk' in b) else ('+', a[2]))))
            elif k == 'sp': out.add(('ld', ('stk',)))
            elif k in ('a', 'A', 'X', 'c'):
                d = self.desc(a if k != 'c' or self.rel else ('A', a[1]))
                if d is not None and d[0] == 'g' and self.pic: d = ('gw',) + d[1:]      # position-independent code: which object stands behind the GOT base is not always followed
                out.add(('ld', d) if d is not None and d[0] in ('g', 'gw', 's') else ('ld', ('?',)))
            else: out.add(('ld', ('?',)))
        return out

    def _argcap(self, name):
        """How many argument words of a call are looked at for its constant arguments (F.arg, the key of the call site): the number the
        target takes where that is known without the site - the tables of fixed prototypes, the code of the function in the linked
        original (below four words and no variable argument list: what such a function gets on the stack is seen at the site), a
        mangled C++ name - else all (12: r0-r3 and the stack words written for the call; a function with a format string too).
        A register beyond that number which holds a constant at the call (set early for a later use) is no argument."""
        c = self.__dict__.setdefault('_capc', {}); n = c.get(name)
        if n is None:
            cb = cbase(name); n = ARGWORDS.get(cb, ARGWORDS2.get(cb))
            if n is None and cb not in VARFMT:
                w = _argwords(self.L, name) if self.L is not None else None
                if w is None: n = _mangled_words(name, bool(self.hard))
                elif not w[1]: n = self._fixwords(name, w)
                if w is not None and w[0] >= 4: n = None             # (four words or more: what goes on the stack is seen at the site)
            c[name] = n = 12 if n is None else n
        return n
    def _fixwords(self, name, w):
        """Argument words of a function whose code in the linked original is w (_argwords; no variable argument list): what the code
        reads where that is conclusive; where an argument register may only be handed on to a call whose arguments are not known,
        the parameter list of a mangled C++ name when that is longer (the code never reads too many, a name may be one short - a
        class result - or one long - a static member - so it only decides what the code leaves open); None when neither tells."""
        if w[3] == w[0]: return w[0]
        m = _mangled_words(name, bool(self.hard))
        return None if m is None else max(w[0], m)
    def _callwords(self, name):
        """Argument registers of a call target, as far as they are known -> (core words | None, mask of d0-d7 | None)."""
        if name is None: return None, None
        cb = cbase(name); n = ARGWORDS.get(cb, ARGWORDS2.get(cb))
        if n is not None: return n, 0
        if cb in VARFMT: return None, 0
        w = _argwords(self.L, name) if self.L is not None else None
        if w is not None: return (4 if w[1] else w[0]), w[2]
        return _mangled_words(name, bool(self.hard)), None
    def _nwords(self, name, regs, stk):
        """Number of argument words (r0-r3, then stack words) of the call -> (number, or None when it is not known; open: the function
        takes all four registers and what goes on the stack is seen at the site only). From the table of fixed prototypes; for a
        function with a format string (table, or a function of the linked original whose first instruction saves argument
        registers) from the conversions of the string passed at this site; else from the code of the function in the linked original
        (argument registers read before they are written, loads from above its frame); else from a mangled C++ name."""
        cb = cbase(name); n = ARGWORDS.get(cb, ARGWORDS2.get(cb))
        if n is not None: return n, False
        word = lambda i: regs[i] if i < 4 else stk.get(i - 4)
        def fmt(i, scan=False):
            """Words of the call when word i is its format string (a merged site may hold several strings: the longest list); i + 1 when it is no known string."""
            v = word(i); n = i + 1
            for a in (v if (v is not None and len(v) <= CAP) else ()):
                d = self.desc(a) if a[0] in ('c', 'a', 'A', 'X') else None
                if d is not None and d[0] == 'amb': d = d[2]
                if d is None or d[0] not in ('s', 'ps'): return i + 1
                n = max(n, _fmtwords(bytes(d[1]), i + 1, scan))
            return n
        p = VARFMT.get(cb)
        if p is not None: return fmt(p, cb in SCANF), False
        w = _argwords(self.L, name) if self.L is not None else None
        if w is None:
            m = _mangled_words(name, bool(self.hard))
            if m is None:                               # nothing known of the target (a call through a pointer, a library function that is not in the tables): only a
                for i in range(4):                      # format string with conversions among r0-r3 tells - the words that follow it are its arguments
                    v = regs[i]
                    if len(v) == 1 and next(iter(v))[0] in ('c', 'a', 'A', 'X') and fmt(i) > i + 1: return fmt(i), False
            return m, False
        if not w[1]:
            n = self._fixwords(name, w)
            return (w[0] if n is None else n), w[0] >= 4
        return fmt(4 - w[1]), False                     # variable argument list: the compiler saves the last named argument with the unnamed ones - that one (word 4 - pushed) is the format

    def _sources(self, F, L, ends, succ, pred, at, OUT, TK, edge):
        """Value sources of call arguments (F.asrc) and of the returned value (F.rsrc, F.rk), from the states of the final
        pass. A value is followed back through copies, spills and joins (the names the emulation gives to joined values are looked up
        again at the join) to what produced it:
          ('c', n) ('s', text) ('g', name, offset)   a constant / address        ('call', f, r)   what call f left in register r (0, 1, 'd')
          ('in', r)      the value register r had at entry (an argument)           ('ld', where)    loaded from memory: where = ('g', name, offset) a
          ('op',)        computed                                                                   global, ('+', offset) a member, ('stk',) the stack
          ('junk',)      nothing set (clobbered by a call, a callee-saved register at entry)        ('&',)  address of a local
          ('off', source, n)  source + n          ('flt', ('d'|'f', bytes))  a floating-point constant     ('unk',) ('lbl',)  not known
        Where a branch has compared the value with a constant (`cmp x, #K ; beq`), it is that constant on the equal side (EQ) and not
        that constant on the other (NQ: a way on which the value would be K is not followed from there). A conditional run is one
        arm, not the join of both, where the condition of its flags is known (ctx_at)."""
        rec = self.rec; ins = self.ins; nb = len(L); N = len(ins)
        if not rec['call'] and not rec['ret']: return set()
        import bisect
        bof = lambda n: bisect.bisect_right(L, n) - 1
        def idpos(id):
            """Where a value name is given -> (block, instruction index, or -1 at the entry of the block); None: at the entry of the function."""
            t = id[0]
            if t == 'stk' and isinstance(id[1], tuple): t = id[1]
            if isinstance(t, tuple):
                if t[0] == 'm': return (t[1], -1)
                if t[0] == 'e': return (t[1], ends[t[1]] - 1)
                n = at.get(t[1]) if t[0] == 'cc' else None
            elif isinstance(t, int): n = at.get(t)
            elif t in ('ld', 'pop', 'stk'): n = at.get(id[1])
            elif t == 'b': return (id[1], -1)
            else: return None
            return None if n is None else (bof(n), n)
        def flagdef(i, n):
            """Offset of the flag-setting instruction that the instruction at index n of block i depends on (back through single predecessors)."""
            for _ in range(6):
                m = n - 1
                while m >= L[i]:
                    J = ins[m]
                    if J.k in ('bl', 'icall'): return None
                    if J.sf: return J.o
                    m -= 1
                if len(pred[i]) != 1 or pred[i][0] == i: return None
                i = pred[i][0]; n = ends[i]
            return None
        gen = {}                                            # (block, successor) -> (value name, K): equal on that edge
        gne = {}                                            # (block, successor) -> (value name, K): not equal on that edge (the other side of the same branch)
        bcond = {}                                          # (block, successor) -> (offset of the flag-setting instruction, condition that holds on that edge)
        for i in range(nb):
            X = ins[ends[i] - 1]; f = X.flow
            if f is None or f[0] != 'br' or f[1] is None or not (X.cc or X.k == 'cb'): continue
            tb = bof(at[f[1]]); e = ends[i]; ftb = bof(e) if (e < N and ins[e].o == X.o + X.n) else None
            if tb == ftb: continue
            if X.k == 'cb': cv = rec['cv'].get(X.o); eqt = X.id == _ID['CBZ']
            else:
                c = _CCN.get(X.ccv); o = flagdef(i, ends[i] - 1)
                if o is not None and c in _CCINV:
                    bcond[(i, tb)] = (o, c)
                    if ftb is not None: bcond[(i, ftb)] = (o, _CCINV[c])
                if c not in ('EQ', 'NE'): continue
                cv = rec['cv'].get(o) if o is not None else None; eqt = c == 'EQ'
            if cv is None: continue
            j = tb if eqt else ftb
            if j is not None: gen[(i, j)] = cv
            j = ftb if eqt else tb
            if j is not None: gne[(i, j)] = cv
        _ctx = {}
        def ctx_at(i):
            """Conditions of the flags that hold wherever block i runs: those of the branches on the one way into it (back through single
            predecessors) -> ((offset of the flag-setting instruction, condition), ...). A conditional run on the same flags that lies
            on that way ran, or did not, as the branch went: its join is the value of one arm there."""
            r = _ctx.get(i)
            if r is None:
                out = []; seen = set(); j = i
                while len(pred[j]) == 1 and pred[j][0] != j and j not in seen and len(seen) < 8:
                    seen.add(j); p = pred[j][0]; c = bcond.get((p, j)); j = p
                    if c is not None and not any(o == c[0] for o, _ in out): out.append(c)
                r = _ctx[i] = tuple(out)
            return r
        def ctx_ins(i, n):
            """ctx_at for the instruction at index n of block i: with the condition it is executed under."""
            r = ctx_at(i); X = ins[n]; c = _CCN.get(X.ccv) if X.cc else None
            if c in _CCINV:
                o = flagdef(i, n)
                if o is not None and not any(x[0] == o for x in r): r = ((o, c),) + r
            return r
        def ectx(p, i):
            """The same on the edge from block p to block i: the condition of the branch that ends p, and what holds in p."""
            c = bcond.get((p, i)); r = ctx_at(p)
            return r if c is None else (c,) + tuple(x for x in r if x[0] != c[0])
        EQ = [None] * nb; EQ[0] = {}                        # equalities that hold at the entry of a block on every way into it (None: not reached yet)
        for i in range(1, nb):
            if not pred[i]: EQ[i] = {}                      # (a block whose predecessors are not known - a landing pad: nothing is known there)
        _pos = {}
        def pos(k):
            r = _pos.get(k, 0)
            if r == 0: r = _pos[k] = idpos(k)
            return r
        def out_eq(i):
            d = EQ[i]
            return {k: v for k, v in d.items() if (pos(k) or (None,))[0] != i} if d else {}
        def edge_eq(p, i):
            d = out_eq(p); g = gen.get((p, i))
            if g is not None: d[g[0]] = g[1]
            return d
        if gen:
            work = collections.deque(range(1, nb)); inw = set(work)
            while work:
                i = work.popleft(); inw.discard(i); new = None
                for p in pred[i]:
                    if EQ[p] is None: continue
                    d = edge_eq(p, i); new = d if new is None else {k: v for k, v in new.items() if d.get(k) == v}
                if new is None or (EQ[i] is not None and EQ[i] == new): continue
                EQ[i] = new
                for j in succ[i]:
                    if j and j not in inw: work.append(j); inw.add(j)
        def eq_at(i, n, cond=False):
            """Equalities in front of the instruction at index n of block i (with cond: for a conditionally executed instruction, its condition included)."""
            d = EQ[i]; out = {}
            for k, v in (d or {}).items():
                p = pos(k)
                if p is None or p[0] != i or p[1] >= n: out[k] = v
            if cond and ins[n].cc and _CCN.get(ins[n].ccv) == 'EQ':
                o = flagdef(i, n); cv = rec['cv'].get(o) if o is not None else None
                if cv is not None: out[cv[0]] = cv[1]
            return out
        # The unequal side of the same branches: {value name: constants the value is not}, on every way into a block. A value that was a
        # constant on one way into a join and has since been tested against that constant is not that constant behind the test
        # (`x = p ? f() : 0 ; ... ; if (x) use(x)`: 0 is no source of the argument of use).
        NQ = [None] * nb; NQ[0] = {}
        for i in range(1, nb):
            if not pred[i]: NQ[i] = {}
        def out_ne(i):
            d = NQ[i]
            return {k: v for k, v in d.items() if (pos(k) or (None,))[0] != i} if d else {}
        def edge_ne(p, i):
            d = out_ne(p); g = gne.get((p, i))
            if g is not None: d[g[0]] = d.get(g[0], frozenset()) | {g[1]}
            return d
        if gne:
            work = collections.deque(range(1, nb)); inw = set(work)
            while work:
                i = work.popleft(); inw.discard(i); new = None
                for p in pred[i]:
                    if NQ[p] is None: continue
                    d = edge_ne(p, i); new = d if new is None else {k: v & d[k] for k, v in new.items() if k in d and v & d[k]}
                if new is None or (NQ[i] is not None and NQ[i] == new): continue
                NQ[i] = new
                for j in succ[i]:
                    if j and j not in inw: work.append(j); inw.add(j)
        def ne_at(i, n, cond=False):
            """Like eq_at: the constants a value is known not to be in front of the instruction at index n of block i."""
            d = NQ[i]; out = {}
            for k, v in (d or {}).items():
                p = pos(k)
                if p is None or p[0] != i or p[1] >= n: out[k] = v
            if cond and ins[n].cc and _CCN.get(ins[n].ccv) == 'NE':
                o = flagdef(i, n); cv = rec['cv'].get(o) if o is not None else None
                if cv is not None: out[cv[0]] = out.get(cv[0], frozenset()) | {cv[1]}
            return out
        memo = {}; dead = set()
        def expand(id):
            """One step back from a value name -> (sources that end here, [(value set | None, equalities there, inequalities there,
            condition of the flags on this way, kind)] to follow). Kinds: 'cc' one arm of a conditional run (condition: (flag-setting
            instruction, condition of the arm) | None), 'edge' the state a predecessor passes on and 'tr' a narrowed copy (condition: what
            holds there, see ctx_at), '' other."""
            r = memo.get(id)
            if r is not None: return r
            lv = set(); kids = []; t = id[0]; slot = t == 'stk' and isinstance(id[1], tuple)
            if slot or isinstance(t, tuple):                # a join: the values that flow together
                tag, key = (id[1], id[2]) if slot else (t, id[1])
                pick = (lambda r_, s_: s_.get(key)) if slot else (lambda r_, s_: r_[key])
                if tag[0] == 'm':
                    b = tag[1]
                    if b == 0 and not slot: kids.append((opq(('in', key)), {}, {}, (), ''))
                    for p in pred[b]:
                        if OUT[p] is not None and (p, b) not in dead: e = edge(p, b); kids.append((pick(e.r, e.s), edge_eq(p, b), edge_ne(p, b), ectx(p, b), 'edge'))
                elif tag[0] == 'cc' and tag[1] in rec['cc'] and tag[1] in at:
                    c = rec['cc'][tag[1]]; n = at[tag[1]]; i = bof(n); d0 = eq_at(i, n); de = d0; n0 = ne_at(i, n); nd = n0; cn = _CCN.get(c[4]); o = flagdef(i, n)
                    if cn in ('EQ', 'NE'):
                        cv = rec['cv'].get(o) if o is not None else None
                        if cv is not None: de = dict(d0); de[cv[0]] = cv[1]; nd = dict(n0); nd[cv[0]] = nd.get(cv[0], frozenset()) | {cv[1]}
                    ok = o is not None and cn in _CCINV          # the two ways of a conditional run: each holds under its condition of the flags set at o
                    kids.append((pick(c[0], c[1]), de if cn == 'EQ' else d0, nd if cn == 'NE' else n0, (o, cn) if ok else None, 'cc'))
                    kids.append((pick(c[2], c[3]), de if cn == 'NE' else d0, nd if cn == 'EQ' else n0, (o, _CCINV[cn]) if ok else None, 'cc'))
                elif tag[0] == 'e' and OUT[tag[1]] is not None:
                    p = tag[1]; d = out_eq(p); dn = out_ne(p); kids.append((pick(OUT[p].r, OUT[p].s), d, dn, (), ''))
                    if TK[p] is not None: kids.append((pick(TK[p].r, TK[p].s), d, dn, (), ''))
                else: lv.add(('unk',))
            elif t == 'in': lv.add(('in', id[1]) if id[1] < 4 else ('junk',))
            elif t == 'pop': lv.add(('junk',))
            elif t in ('ld', 'stk'):
                memo[id] = ({('ld', ('?',))}, [])               # (while the pointer is looked at: a chain of pointers leads back here)
                ds = slotdefs(id) if t == 'stk' else None
                if ds is None: lv |= self._ldsrc(rec['ld'].get((id[1], id[2])), t == 'stk', basek)
                else:                                           # what a later branch told of the value stored holds at the load too, as far as the value is set in the block
                    nl = at[id[1]]; el = eq_at(bof(nl), nl); ql = ne_at(bof(nl), nl)       # of the store ahead of it (whenever it is set anew, it is stored anew)
                    if not ds: lv.add(('ld', ('stk',)))
                    for m, v in ds:
                        if m is None or v is None: lv.add(('ld', ('stk',))); continue        # a way on which nothing followed is stored: content of the stack
                        j = bof(m); keq = eq_at(j, m, True); kne = ne_at(j, m, True)
                        if not ins[m].cc:
                            near = lambda k: pos(k) is not None and pos(k)[0] == j and pos(k)[1] < m
                            for k, K in el.items():
                                if near(k): keq[k] = K
                            for k, K in ql.items():
                                if near(k): kne[k] = kne.get(k, frozenset()) | K
                        kids.append((v, keq, kne, ctx_ins(j, m), 'slot'))
            elif isinstance(t, int):
                n = at.get(t)
                if id in rec['spd']: lv.add(('&', None, self.si))
                elif id[1] == 'ix' or n is None: lv.add(('op',))
                elif t in rec['cn']: lv.add(('call', cbase(rec['cn'][t]), id[1]) if id[1] in (0, 1) else ('junk',))
                elif (t, id[1]) in rec['tr']: kids.append((rec['tr'][(t, id[1])], eq_at(bof(n), n), ne_at(bof(n), n), ctx_at(bof(n)), 'tr'))
                elif (t, id[1]) in rec['alu']:                  # one register and a constant: a constant where the register is known to be one here
                    memo[id] = ({('op',)}, []); op, v, c = rec['alu'][(t, id[1])]; S = srcs(v, eq_at(bof(n), n), ne_at(bof(n), n), ctx_at(bof(n))); K = next(iter(S)) if len(S) == 1 else None
                    lv.add(self._cdesc(_alufold(op, K[1] & M32, c)) if (K is not None and K[0] == 'c') else opsrc(id, n, (S,)))
                else: lv.add(('ld', ('?',)) if ins[n].k in ('ld', 'ldm') else opsrc(id, n))
            else: lv.add(('unk',))
            memo[id] = (lv, kids); return memo[id]
        opdepth = [0]
        def opsrc(id, n, known=None):
            """The source 'computed' of the value named id, written by the instruction at index n: ('op', what it is computed from) -
            the leaves (_leaves) of the sources of its register operands - or ('op',) where that is not known (an operand whose
            source is not known, a value carried round a loop, a chain longer than OPDEPTH)."""
            vals = rec['opr'].get((id[0], id[1]))
            if (vals is None and known is None) or opdepth[0] >= OPDEPTH: return ('op',)
            memo[id] = ({('op',)}, []); opdepth[0] += 1; out = set()
            try:
                if known is None: i = bof(n); eq = eq_at(i, n); ne = ne_at(i, n); cx = ctx_at(i)
                for S in (known if known is not None else [srcs(v, eq, ne, cx) for v in vals]):
                    for l in S:
                        b = _leaves(l)
                        if b is None: return ('op',)
                        out |= b
            finally: opdepth[0] -= 1
            return ('op', frozenset(out))
        _sst = {}
        def slotdefs(id):
            """The stores that reach a load from a stack slot of the function's own -> [(index of the store, value stored | None: not
            followed)] with (None, None) for a way from the entry (or from a block whose predecessors are not known) on which nothing is
            stored; None when the load is not such a one (a slot at or above the lowest local whose address is taken - a callee may write
            there -, a position that is not known, a part of a word). The slot is looked at per path: a slot that holds one value in
            most of the function and is written again on one way (a spill slot the compiler uses twice) gives each load what was
            stored on the ways to it."""
            x = rec['ld'].get((id[1], id[2])); n = at.get(id[1])
            if x is None or x[0] is None or len(x[0]) != 1 or n is None or ins[n].w not in (4, 8): return None
            a = next(iter(x[0]))
            if a[0] != 'sp' or a[1] is None or a[1] & 3: return None
            slot = a[1] + 4 * x[1]
            if self.escaped and not (self.slowk is not None and slot < self.slowk): return None
            if not _sst:                                        # block -> its stores to the stack in order: (index, slot | None: any, value)
                _sst[-1] = None
                for o, ws in rec['sst'].items():
                    m = at.get(o)
                    if m is not None: _sst.setdefault(bof(m), []).extend((m, q, v) for q, v in ws)
                for b in _sst.values():
                    if b: b.sort(key=lambda e: e[0])
            out = []; seen = set(); work = [(bof(n), n)]
            while work:
                i, upto = work.pop(); hit = False
                for m, q, v in reversed(_sst.get(i) or ()):
                    if m >= upto or (q is not None and q != slot): continue
                    out.append((m, v if q is not None else None))
                    if q is None or not ins[m].cc: hit = True; break
                if hit: continue
                ps = [p_ for p_ in pred[i] if (p_, i) not in dead and OUT[p_] is not None]
                if i == 0 or not ps: out.append((None, None))
                for p_ in ps:
                    if p_ not in seen: seen.add(p_); work.append((p_, ends[p_]))
            return out
        def width(v, depth=0):
            """How wide the value named by the set v is where it is made -> a set of 'ub' / 'sb' / 'uh' / 'sh' (narrowed to 8 / 16 bits,
            zero- or sign-extended: uxtb & co, a byte / halfword load, `and` with 0xff / 0xffff, a shift left and back by 24 / 16) and
            'w' (a whole word: a word load from memory, a result of a call, an argument, something computed, a floating-point value
            moved over), or None when that is not known of one of its values. A constant has no width of its own; a word read back
            from a slot of the function's own is as wide as what was stored there (a spill), read back as a byte it is a byte."""
            if v is None or depth > 6: return None
            ws = set()
            for a in v:
                if a[0] == 'c': continue
                if a[0] != 'o' or a[2]: ws.add('w'); continue
                id = a[1]; t = id[0]
                if t in ('ld', 'stk'):
                    n = at.get(id[1]); I = ins[n] if n is not None else None
                    if I is None or I.k != 'ld': return None
                    if I.w in (1, 2): ws.add(('s' if I.mn.startswith('ldrs') else 'u') + ('b' if I.w == 1 else 'h')); continue
                    if t == 'stk':
                        ds = slotdefs(id)
                        if not ds: return None
                        for m, sv in ds:
                            w_ = width(sv, depth + 1) if (m is not None and sv is not None) else None
                            if w_ is None: return None
                            ws |= w_
                        continue
                    ws.add('w'); continue
                if t == 'in': ws.add('w'); continue
                if not isinstance(t, int) or len(id) != 2 or id[1] == 'ix': return None
                n = at.get(t)
                if n is None: return None
                I = ins[n]
                if I.id in _EXTW: ws.add(_EXTW[I.id]); continue
                x = rec['alu'].get((t, id[1]))
                if x is not None and x[0] == _ID['AND'] and x[2] in (0xff, 0xffff): ws.add('ub' if x[2] == 0xff else 'uh'); continue
                if x is not None and x[0] in (_ID['LSR'], _ID['ASR']) and x[2] in (24, 16) and x[1] is not None and len(x[1]) == 1:       # `lsl #24 ; lsr #24`: the narrowing of a core without uxtb
                    b = next(iter(x[1])); y = rec['alu'].get((b[1][0], b[1][1])) if (b[0] == 'o' and not b[2] and len(b[1]) == 2 and isinstance(b[1][0], int)) else None
                    if y is not None and y[0] == _ID['LSL'] and y[2] == x[2]: ws.add(('u' if x[0] == _ID['LSR'] else 's') + ('b' if x[2] == 24 else 'h')); continue
                if I.k in ('ld', 'ldm', 'pop'): return None
                ws.add('w')
            return ws or None
        def shift(l, off):
            """A source with a constant added: an argument + n stays (a pointer and a member offset), a loaded value or a result + n is computed."""
            if not off: return l
            if l[0] == 'in': return ('off', l, sx(off & M32, 32))
            if l[0] not in ('ld', 'call'): return l
            b = _leaves(l); return ('op',) if b is None else ('op', b)
        def basek(id): return {l[0] for l in srcs(V(('o', id, 0)), {})}
        NOBAN = frozenset()
        kadd = lambda K, off: (K + off) & M32 if isinstance(K, int) else (addc1(K, off) or K)       # what a compare told (a number, or an address atom) + an offset
        kdesc = lambda K: self._cdesc(K) if isinstance(K, int) else (self.desc(K) or ('lbl',))
        def cckey(id):
            """Is the name that of a join of a conditional run (the conditions assumed on the way matter for such a name only)."""
            t = id[1] if (id[0] == 'stk' and isinstance(id[1], tuple)) else id[0]
            return isinstance(t, tuple) and t[0] == 'cc'
        def srcs(v, eq, ne=None, ctx=()):
            """Sources of the value set v, seen where the equalities eq, the inequalities ne (value name -> constants it is not) and the
            conditions ctx of the flags (ctx_at) hold."""
            out = set(); seen = {}; work = collections.deque(((v, eq, ne or {}, 0, ctx, NOBAN),))     # (nearest first: a name is followed with the offset it is first met with)
            while work:                                         # ctx: conditions of the flags assumed on this way (one conditional run after another on the same flags, and
                v, eq, ne, add, ctx, ban = work.popleft()       #      the branch that led out of the block of such a run); ban: what the value followed (+ add) is known not to be
                if v is None: out.add(('ld', ('stk',))); continue
                for a in v:
                    k = a[0]
                    if k == 'o':
                        id = a[1]; off = a[2] + add; K = eq.get(id); nk = ne.get(id)
                        bn = (ban | {kadd(q, off) for q in nk}) if nk else ban
                        if K is not None:
                            if kadd(K, off) not in bn: out.add(kdesc(kadd(K, off)))
                            continue
                        if ctx and not cckey(id): ctx = ()
                        sn = seen.get((id, ctx))
                        if sn is not None:
                            if sn[0] != off: out.add(('op',)); continue         # met again with something added (carried round a loop: a counter, a moving pointer): computed
                            if bn >= sn[1]: continue
                            bn = bn & sn[1]                                     # met again on a way that excludes less: followed once more with what both ways exclude
                        seen[(id, ctx)] = (off, bn); lv, kids = expand(id)
                        for l in lv:
                            if not (bn and l[0] in ('c', 'amb') and (l[1] + off) & M32 in bn): out.add(shift(l, off))
                        for kv, keq, kne, cond, kind in kids:
                            kb = NOBAN if kind == 'tr' else bn                  # (a narrowed copy is another number than its source)
                            if kind != 'cc': work.append((kv, keq, kne, off, cond, kb)); continue
                            if cond is None: work.append((kv, keq, kne, off, (), kb)); continue
                            have = next((nm for fo, nm in ctx if fo == cond[0]), None)
                            if have is None: work.append((kv, keq, kne, off, ctx + (cond,), kb))
                            elif have != _CCINV[cond[1]]: work.append((kv, keq, kne, off, ctx, kb))     # (the opposite condition holds on this way: that arm did not run)
                    elif k == 'c':
                        if (a[1] + add) & M32 not in ban: out.add(self._cdesc(a[1] + add))
                    elif k in ('a', 'A', 'X'):
                        q = (addc1(a, add) or a) if add else a
                        if not (ban and (q in ban or (k == 'A' and q[1] & M32 in ban))): out.add(self.desc(q) or ('lbl',))
                    elif k == 'sp': out.add(('&', None if a[1] is None else a[1] + add, self.si))       # which local: its position in this frame
                    else: out.add(('unk',))
            return out
        # ---- branches that are decided: the value compared is a constant on every way to the branch (an earlier branch has tested it), or
        # a tst with an operand that is 0 there - the edge not taken is none (a path that cannot be run is no source and no path fact)
        for i in range(nb):
            X = ins[ends[i] - 1]; f = X.flow
            if EQ[i] is None or f is None or f[0] != 'br' or f[1] is None or not (X.cc or X.k == 'cb'): continue
            c = _CCN.get(X.ccv) if X.k != 'cb' else ('EQ' if X.id == _ID['CBZ'] else 'NE'); o = X.o if X.k == 'cb' else flagdef(i, ends[i] - 1)
            if c not in ('EQ', 'NE') or o is None or o not in at: continue
            m = at[o]; e_ = eq_at(bof(m), m); cv = rec['cv'].get(o); Z = None
            if cv is not None and cv[0] in e_:                  # (two different numbers are not equal; of two addresses, or an address and a number, that is not known)
                Z = True if e_[cv[0]] == cv[1] else (False if (isinstance(cv[1], int) and isinstance(e_[cv[0]], int)) else None)
            elif any(v == 0 if isinstance(v, int) else (v is not None and srcs(v, e_) == {('c', 0)}) for v in rec['tst'].get(o, ())): Z = True
            tb = bof(at[f[1]]); e = ends[i]; ftb = bof(e) if (e < N and ins[e].o == X.o + X.n) else None
            if Z is not None and ftb is not None and tb != ftb: dead.add((i, ftb) if Z == (c == 'EQ') else (i, tb))
        alive = None
        if dead:
            memo.clear(); alive = {0} | {i for i in range(nb) if not pred[i]}; todo = list(alive)
            while todo:
                i = todo.pop()
                for j in succ[i]:
                    if (i, j) not in dead and j not in alive: alive.add(j); todo.append(j)
        # ---- arguments
        for o, name, si, regs, stk, sp in rec['call']:
            n = at.get(o)
            if n is None or (alive is not None and bof(n) not in alive): continue
            eq = eq_at(bof(n), n, True); ne = ne_at(bof(n), n, True); cx = ctx_ins(bof(n), n); sg = self.sites[si][2]; words, opn = self._nwords(name, regs, stk)
            if words is None: continue                          # argument count not known: not looked at
            if opn:                                             # the stack words written for this call (not the slots the function reads back: locals and spills next to them);
                k = 0                                           # when one of them is a format string, no more than its conversions take
                while k in stk and (sp + 4 * k) not in self.spread: k += 1
                for q in range(k):
                    v = stk[q]; d = self.desc(next(iter(v))) if (v is not None and len(v) == 1) else None
                    d = d[2] if (d is not None and d[0] == 'amb') else d
                    if d is not None and d[0] in ('s', 'ps') and b'%' in bytes(d[1]): k = min(k, _fmtwords(bytes(d[1]), 4 + q + 1) - 4); break
                words = max(words, 4 + k)
            for p in range(min(words, 4 + STKARGS)):
                v = regs[p] if p < 4 else stk.get(p - 4, 0)
                S = {('unk',)} if v == 0 else (srcs(v, eq, ne, cx) or srcs(v, eq, None, cx))
                S = {('junk',) if (d[0] == 'call' and d[2] == 1) else d for d in S}     # (r1 as a call left it: the high word of a double-word result at best)
                for d in S:
                    if d[0] == '&': F.aloc.add((name, sg, p, d[1:] if d[1] is not None else None)); d = ('&',)      # the source is 'address of a local'; which one is a fact of its own
                    F.asrc.add((name, sg, p, d))
                if p < 4 and v != 0:                            # how wide the value in the register is (v11)
                    wd = width(v)
                    if wd is not None and len(wd) == 1: F.awid.add((name, sg, p, next(iter(wd))))
        # ---- returned value
        def back(n):
            """Indexes of the instructions that may run right before the one at index n (-1: the entry of the function)."""
            i = bof(n)
            if n > L[i]: return [n - 1]
            return [ends[p] - 1 for p in pred[i] if (p, i) not in dead] + ([-1] if i == 0 else [])
        def flags_used(m):
            """Do conditional instructions follow that read the flags the instruction at index m sets (`adds r1, r0, #1 ; beq`: the sum is not what it is for)."""
            q = m + 1; e = ends[bof(m)]
            while q < e:
                X = ins[q]
                if X.cc or X.k == 'it': return True
                if X.sf or X.k in ('bl', 'icall'): return False
                q += 1
            return False
        def nexts(m):
            i = bof(m)
            return [m + 1] if m + 1 < ends[i] else [L[j] for j in succ[i] if (i, j) not in dead]
        used = {}
        def is_used(m, reg, vfp=False):
            """Is the value the instruction at index m writes into a register (core register reg, or the VFP register of mask reg) used by
            anything before it is overwritten or the function returns: read by an instruction, or an argument of a call it reaches
            (as far as the argument registers of the call are known - a value set up for a call ahead of a branch is no returned
            value on the other way out; the check of the stack protector calls a function that takes none)."""
            r = used.get((m, reg, vfp))
            if r is not None: return r
            seen = set(); work = nexts(m); r = False; steps = 0
            while work and not r:
                q = work.pop()
                if q in seen: continue
                seen.add(q); X = ins[q]; steps += 1
                f = X.flow; call = X.k in ('bl', 'icall') or (f is not None and (f[0] == 'jr' or (f[0] == 'br' and f[1] is None and X.k == 'b')))
                if steps > 2000 or ((X.vr & reg) if vfp else (reg in X.rr)): r = True; break
                if call:
                    w = self._callwords(rec['cn'].get(X.o))
                    if (w[1] is None or w[1] & reg) if vfp else (reg < 4 and (w[0] is None or reg < w[0])): r = True; break
                    if not X.cc and ((reg & 0xffff00ff) if vfp else reg in (0, 1, 2, 3, 12, 14)): continue      # no argument of the call: gone with it
                if f is not None and f[0] == 'ret' and not X.cc: continue
                if not X.cc and ((X.vw & reg) if vfp else (reg in X.rw)): continue
                if call and not X.cc and f is not None: continue            # (a tail call: the function ends here)
                work.extend(nexts(q))
            used[(m, reg, vfp)] = r; return r
        def rdefs(n, reg):
            """Kinds of the instructions that write core register reg last before the instruction at index n: 'set' - nothing reads the
            register between that write and the return (compiled code holds no dead write: this is the returned value), 'temp' - it is
            read in between or on another way from the write (is_used), or the write is there for the flags it sets (a temporary;
            perhaps returned too), ('call', name) - left by a call, 'entry', 'pop', 'unk'."""
            out = set(); seen = set(); work = [(m, False) for m in back(n)]
            if not work: out.add('unk')
            while work:
                m, rd = work.pop()
                if (m, rd) in seen: continue
                seen.add((m, rd))
                if m < 0: out.add('entry'); continue
                J = ins[m]; d = None
                if J.flow is None and J.o in rec['cn']: d = ('call', cbase(rec['cn'][J.o]))
                elif reg in J.rw: d = 'pop' if J.k in ('pop', 'ldm') else ('temp' if (rd or (J.sf and flags_used(m)) or is_used(m, reg)) else 'set')
                if d is not None: out.add(d)
                if d is None or J.cc:
                    b = back(m); rd = rd or reg in J.rr
                    if not b: out.add('unk')
                    work.extend((q, rd) for q in b)
            return out
        def fdefs(n):
            """d0 before the instruction at index n -> (sources, kinds): the instructions that write it last, copies between VFP registers followed."""
            out = set(); kinds = set(); seen = set(); work = [(m, 1, False) for m in back(n)]
            if not work: kinds.add('unk')
            while work:
                m, bit, rd = work.pop()
                if (m, bit, rd) in seen: continue
                seen.add((m, bit, rd))
                if m < 0: kinds.add('entry'); out.add(('in', 'd0') if bit == 1 else ('junk',)); continue
                J = ins[m]; d = None; kd = 'temp' if (rd or (bool(J.vw & bit) and is_used(m, bit, True))) else 'set'; nxt = None
                if J.flow is None and J.o in rec['cn']:
                    if bit & 0xffff00ff: d = ('call', cbase(rec['cn'][J.o]), 'd') if bit == 1 else ('junk',); kd = d[:2] if bit == 1 else 'pop'
                elif J.vw & bit:
                    if J.k == 'vpop' or J.mn.startswith('vldm'): d = ('junk',); kd = 'pop'
                    elif J.k == 'vld':
                        if J.p and J.p[0] == 'ld' and J.p[2] is not None:
                            b = bytes(self.B.d[J.p[2]:J.p[2] + J.p[3]]); d = ('flt', ('d' if len(b) == 8 else 'f', b)) if len(b) in (4, 8) else ('op',)
                        else:
                            x = rec['vld'].get(J.o); d = next(iter(self._ldsrc(x, False, basek))) if (x is not None and x[0] is not None and len(x[0]) == 1) else ('ld', ('?',))
                    elif J.k == 'vmov' or J.id in _FCONST:              # (the disassembler names a vmov of an immediate apart)
                        fp = next((op[1] for op in J.ops if op[0] == 'f'), None); src = J.ops[1] if len(J.ops) == 2 else None
                        if fp is not None: d = ('flt', ('d', struct.pack('<d', float(fp))) if 'f64' in J.mn else ('f', struct.pack('<f', float(fp))))
                        elif src is not None and src[0] == 'r' and _DREG.get(src[4]): nxt = _DREG[src[4]] & -_DREG[src[4]]
                        elif src is not None and src[0] == 'i' and src[1] == 0: d = ('flt', ('d', bytes(8)))
                        else:
                            ws = rec['vmv'].get(J.o); cs = [next(iter(w))[1] for w in (ws or ()) if len(w) == 1 and next(iter(w))[0] == 'c']
                            if ws and len(cs) == len(ws) == 2: d = ('flt', ('d', struct.pack('<II', cs[0], cs[1])))
                            elif ws and len(cs) == len(ws) == 1: d = ('flt', ('f', struct.pack('<I', cs[0])))
                            else: d = ('op',)
                    else: d = ('op',)
                if d is not None: out.add(d); kinds.add(kd)
                if nxt is not None: kinds.add(kd); work.extend((q, nxt, True) for q in back(m))      # (a copy: the write of d0 counts, its source is followed for what it is)
                if (d is None and nxt is None) or J.cc:
                    b = back(m); rd = rd or bool(J.vr & bit)
                    if not b: kinds.add('unk')
                    work.extend((q, bit, rd) for q in b)
            return out, kinds
        hard = self.hard
        for o, r0, r1 in rec['ret']:
            n = at.get(o)
            if n is None or (alive is not None and bof(n) not in alive): continue
            if r0 == 'tail':
                cb = cbase(r1); F.rsrc.add(('r0', ('call', cb, 0))); F.rsrc.add(('r1', ('call', cb, 1)))
                F.rk.setdefault('r0', set()).add(('call', cb)); F.rk.setdefault('r1', set()).add(('call', cb))
                if hard: F.rsrc.add(('d0', ('call', cb, 'd'))); F.rk.setdefault('d0', set()).add(('call', cb))
                continue
            eq = eq_at(bof(n), n, True); ne = ne_at(bof(n), n, True); cx = ctx_ins(bof(n), n); k0 = rdefs(n, 0); k1 = rdefs(n, 1)
            for reg, v, ks in (('r0', r0, k0), ('r1', r1, k1)):
                for d in (srcs(v, eq, ne, cx) or srcs(v, eq, None, cx)):
                    if d[0] == '&': d = ('&',)
                    F.rsrc.add((reg, d))
                    if 'temp' in ks and 'set' not in ks and d[0] not in ('call', 'in', 'junk'): F.rleft.add((reg, _plain(d)))       # a temporary reaches this return, nothing written for the caller does
                F.rk.setdefault(reg, set()).update(ks)
            if hard:
                ds, kd = fdefs(n)
                for d in ds:
                    if d[0] == '&': d = ('&',)
                    F.rsrc.add(('d0', d))
                    if 'temp' in kd and 'set' not in kd and d[0] not in ('call', 'in', 'junk'): F.rleft.add(('d0', _plain(d)))
                F.rk.setdefault('d0', set()).update(kd)
        return dead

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
        if F is not None and self.rec is not None and I.id in _EXT and len(I.ops) == 2 and I.ops[1][0] == 'r' and 0 <= I.ops[1][1] < 15 and I.ops[0][1] >= 0:
            self.rec['tr'][(I.o, I.ops[0][1])] = st.r[I.ops[1][1]]
        if F is not None and self.rec is not None and I.k in ('log', 'rsb', 'sh', 'mvn'): self._alurec(I, st)
        if F is not None and self.rec is not None and I.rw and I.k in ('add', 'sub', 'rsb', 'log', 'sh', 'mov', 'mvn', 'gen'):      # what a computed value is computed from
            vals = tuple(st.r[n] for n in I.rr if 0 <= n < 15)
            for n in I.rw: self.rec['opr'][(I.o, n)] = vals
        if F is not None and self.rec is not None and I.rw and I.k in ('add', 'sub', 'rsb', 'log', 'sh', 'mov', 'gen'):       # computed from an address of the stack: an address of the stack
            spd = self.rec['spd']
            if any(a[0] == 'sp' or (a[0] == 'o' and a[1] in spd) for n in I.rr if 0 <= n < 15 for a in st.r[n]): spd.update((I.o, n) for n in I.rw)
        mem = set()                                         # the base of a memory operand is an address: maddr names what is accessed (base + displacement) - the
        for op in I.ops:                                    # base alone is no value of its own (an anchor is not the object in front of it, a pointer + offset no integer)
            if op[0] == 'm':
                av = self.maddr(I, st, op, F, store=I.k in ('st', 'vst', 'stm')); mem.add(op[1])
                if I.k == 'vst' or I.mn.startswith(('vst', 'strex')):       # a store the emulation does not follow (a floating-point register): the slots it writes hold no known value
                    a = next(iter(av)) if (av is not None and len(av) == 1) else None; rec = self.rec if F is not None else None
                    if a is not None and a[0] == 'sp' and a[1] is not None:
                        if I.k == 'vst':
                            for q in ((a[1] & ~3, (a[1] & ~3) + 4) if self.dreg(I) else (a[1] & ~3,)):
                                st.s.pop(q, None)
                                if rec is not None: rec['sst'].setdefault(I.o, []).append((q, None))
                        elif rec is not None and not (self.slowk is not None and a[1] >= self.slowk): rec['sst'].setdefault(I.o, []).append((None, None))     # (several words, below every local)
                    elif rec is not None and op[1] in (13, 7, 11) and (av is None or any(x[0] == 'sp' for x in av)): rec['sst'].setdefault(I.o, []).append((None, None))
        for n in I.rr:
            if n not in mem: self.use(st, n, F)
        for n in I.rw: self.wr(st, I, n, None)
    def step(self, I, st, F):
        if F is not None and I.sf:
            w = self.wide.get(I.o)
            if w is not None: self.fk[I.o] = self._widekey(I, st, w)
            else:
                self.fk[I.o] = fk = self._flagkey(I, st)
                if I.id == _ID['CMP'] and not I.cc: self._wv[I.o] = [self._word(op, st) for op in I.ops[:2]]
                if fk is not None and fk[0] in ('lsl', 'lsr', 'asr'): self._shiftmask(I, fk, F)
                elif fk is not None and fk[0] == 'tst0': self._maskfact(fk[1], F)
        elif F is not None and I.k == 'cb' and I.ops and I.ops[0][0] == 'r':
            fk = self._defkey(I.ops[0][1], st)
            if fk is not None: self.fk[I.o] = fk; self._maskfact(fk[1], F)
        if F is not None and self.rec is not None and (I.sf or I.k == 'cb'): self._cmprec(I, st)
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
            if F is not None and self.rec is not None: self.rec['cc'][I.o] = (st.r, st.s, other.r, other.s, c)
            q = meet(st, other, ('cc', I.o)); st.r = q.r; st.f = q.f; st.s = q.s; st.sf = q.sf; n = m
        return st
    def spk(self, st):
        v = st.r[13]
        if len(v) == 1:
            a = next(iter(v))
            if a[0] == 'sp': return a[1]
        return None
    def _stkpos(self, v):
        """The stack position a value is the address of (a word boundary), when it is one that is known."""
        a = next(iter(v)) if len(v) == 1 else None
        return a[1] if (a is not None and a[0] == 'sp' and a[1] is not None and not a[1] & 3) else None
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
            cb = cbase(name); sg = []; nw = self._argcap(name)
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
            if self.rec is not None:                            # for the value sources: what the argument registers and the stack words written for this call hold
                stk = {}; self.rec['cn'][I.o] = name
                for k in range(0, 4 * STKARGS, 4):
                    if sp is None or (sp + k) not in st.sf: break
                    stk[k // 4] = st.s.get(sp + k)
                self.rec['call'].append((I.o, name, len(self.sites), tuple(st.r[:4]), stk, sp))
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
                    if F is not None and self.rec is not None: self.rec['ret'].append((I.o, 'tail', nm))
                    if s0 is not None: st.r = s0.r; st.f = s0.f; st.s = s0.s; st.sf = s0.sf
                return
            if f[0] == 'ret':
                if F is not None and st.f & 1:
                    for d in self.kdescs(R[0]): F.ret.add(d)
                if F is not None and self.rec is not None: self.rec['ret'].append((I.o, R[0], R[1]))
                if k == 'pop' or k == 'ldm':
                    for op in ops:
                        if op[0] == 'r' and 0 <= op[1] < 13: self.wr(st, I, op[1], None)
                return
            if f[0] == 'jr':
                r = f[1]
                if 0 <= r < 15 and R[r] and all(a[0] == 'o' and a[1][0] in ('pop', 'stk') for a in R[r]):           # return through an address popped from the stack
                    if F is not None and self.rec is not None: self.rec['ret'].append((I.o, R[0], R[1]))
                    return
                self.icall(I, st, F, r)
                if F is not None and self.rec is not None: self.rec['ret'].append((I.o, 'tail', self.rec['cn'].get(I.o, '(indirect)')))
                return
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
            for q, (r, v) in enumerate(zip(rds, vals)):
                if v is None and F is not None and self.rec is not None: self.rec['ld'][(I.o, r)] = (av, q)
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
                    if F is not None and self.rec is not None:              # for the value sources: which slot is written here, and with what
                        if spo is None:                                     # (the stack pointer itself is not known here: any slot)
                            if m[1] in (13, 7, 11): self.rec['sst'].setdefault(I.o, []).append((None, None))
                        elif I.w in (4, 8) and not spo & 3: self.rec['sst'].setdefault(I.o, []).append((spo + 4 * i, v))
                        else: self.rec['sst'].setdefault(I.o, []).extend(((spo & ~3, None),) + ((((spo & ~3) + 4, None),) if (spo & 3) + I.w > 4 else ()))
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
            if F is not None and self.rec is not None and I.o:      # (not the prologue) words pushed in the body: the slots hold values that are not followed
                self.rec['sst'].setdefault(I.o, []).extend([(None, None)] if sp is None else [(sp - 4 * q, None) for q in range(1, n + 1)])
            R[13] = V(('sp', None if sp is None else sp - 4 * n)); return
        if k == 'pop':
            sp = self.spk(st); n = len(ops)
            for op in ops:
                if op[0] == 'r' and 0 <= op[1] < 13: self.wr(st, I, op[1], opq(('pop', I.o, op[1])))
                elif op[0] == 'r' and op[1] == 14: R[14] = opq(('pop', I.o, 14))
            R[13] = V(('sp', None if sp is None else sp + 4 * n)); return
        if k in ('vpush', 'vpop'):
            sp = self.spk(st); R[13] = V(('sp', None if sp is None else sp + (I.x if k == 'vpop' else -I.x)))
            if k == 'vpush' and F is not None and self.rec is not None:
                self.rec['sst'].setdefault(I.o, []).extend([(None, None)] if sp is None else [(sp - 4 * q, None) for q in range(1, I.x // 4 + 1)])
            return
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
            spb = self.spk(st) if base == 13 else self._stkpos(bv)        # (`add r4, sp, #60 ; ldm r4, {r4, r5, sl}`: slots read back through another register)
            for i, r in enumerate(rs):
                v = self.lit(o + 4 * i) if o is not None else None
                if v is None and spb is not None:
                    v = st.s.get(spb + dec + 4 * i); self.spread.add(spb + dec + 4 * i)
                    if v is None:
                        v = opq(('stk', I.o, r))
                        if F is not None and self.rec is not None: self.rec['ld'][(I.o, r)] = (V(('sp', spb + dec + 4 * i)), 0)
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
                spb = self._stkpos(bv)                              # (`add r4, sp, #60 ; stm r4, {r1, r2, r3}`: slots written through another register)
                for i, r in enumerate(rs):
                    if spb is not None and 0 <= r < 15 and r != 13:
                        st.s[spb + dec + 4 * i] = R[r]; st.sf.add(spb + dec + 4 * i)
                        if F is not None and self.rec is not None: self.rec['sst'].setdefault(I.o, []).append((spb + dec + 4 * i, R[r]))
                    elif spb is not None: st.s.pop(spb + dec + 4 * i, None)
                for r in rs: self.use(st, r, F)
            else:                                                   # several stores to the stack (stmib sp, {...}): same as per-slot stores
                dec = -4 * len(rs) if I.id == _ID['STMDB'] else (-4 * (len(rs) - 1) if I.id == _ID['STMDA'] else (4 if I.id == _ID['STMIB'] else 0))
                sp = self.spk(st)
                for i, r in enumerate(rs):
                    if r < 0 or r == 13 or r > 14: continue             # lr (r14) is used as a value register as well (stm sp, {r8, lr} - stack arguments)
                    if sp is not None:
                        st.s[sp + dec + 4 * i] = R[r]; st.sf.add(sp + dec + 4 * i)
                    if F is not None and self.rec is not None: self.rec['sst'].setdefault(I.o, []).append((None, None) if sp is None else (sp + dec + 4 * i, R[r]))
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
                if F is not None and self.rec is not None: self.rec['vld'][I.o] = (av, 0)
                if av is not None and len(av) == 1:
                    b = self.readat(next(iter(av)), 8 if I.mn.endswith('64') or self.dreg(I) else 4)
                    if b is not None:
                        self.fltlit(F, b); return
                self.maddr(I, st, m, F)
            return
        if k == 'vmov':
            for op in ops:
                if op[0] == 'f' and F is not None: F.flt.add(('d', struct.pack('<d', float(op[1]))) if 'f64' in I.mn else ('f', struct.pack('<f', float(op[1]))))
            if F is not None and self.rec is not None and I.vw and len(ops) >= 2 and all(op[0] == 'r' and 0 <= op[1] < 15 for op in ops[1:]):
                self.rec['vmv'][I.o] = [st.r[op[1]] for op in ops[1:]]      # a VFP register filled from core registers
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

_NRSCAN = {}                 # (path of the original, path of an object, what the object holds: _file_sig) -> result of noret_scan
NR_KEPT = ('_lint_facts', '_lint_unit', '_lint_fn', '_lint_argw', '_lint_argmask', '_lint_stkfar', '_lint_noval')      # what is kept on a loaded file (fcmp.Obj) and was worked out under the calls that do not return then in force

def _noret(L):
    """The calls that do not return in force for the linked original L (beyond NORETURN): those of the last lint against it.
    Kept by the address of the loaded file, with its path: a file loaded later at a freed address is another one."""
    return _NORET.get(id(L), frozenset()) if _NORET_AT.get(id(L)) == L.path else frozenset()

def _under(X, L, nr):
    """The facts kept on the loaded file X were worked out for the linked original L under a set of calls that do not return
    (a call in it ends its block: the paths, the argument words, what a function returns follow). Under another set - or for
    another original that came to stand at the address of L - they are dropped. Before: they stayed, and the lint of a
    function depended on which objects the process had linted earlier (the original's facts from one set, the rebuild's from
    another)."""
    tok = (L.path, nr)
    if X.__dict__.get('_lint_under') != tok:
        for k in NR_KEPT: X.__dict__.pop(k, None)
        X.__dict__['_lint_under'] = tok

def _file_sig(p):
    """What a file holds, for the key of something kept per file: its size and a digest of its bytes. Not its path alone and
    not its time: the apply gate lints the objects of the build before an edit and of the build with it in one process, and
    both stand at the same path of the same copy - a scan kept by the path was that of the build before."""
    h = hashlib.sha1(); n = 0
    with open(p, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''): h.update(b); n += len(b)
    return n, h.hexdigest()
_NORET = {}                  # id(linked original or reference object) -> names of calls that do not return (what the files of the last lint against it show, beyond NORETURN)
_NORET_AT = {}               # id(...) -> the path of the file the entry of _NORET is of (_noret)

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
def _bits(mask, set_):
    """The test `value & mask` (set_: is not 0 / is 0) as a relation. A mask of the top bits down to bit n is a comparison with 2^n
    (`tst x, #0xff000000 ; bne` = `x u>= 0x1000000`), the sign bit alone one with 0 (`x < 0`)."""
    mask &= M32
    if mask == 0x80000000: return ('<' if set_ else '>=', 0)
    n = (mask & -mask).bit_length() - 1 if mask else 0
    if n and mask == (M32 << n) & M32: return ('u>=' if set_ else 'u<', 1 << n)
    return ('&!=0' if set_ else '&==0', mask)

def guard_rel(kind, K, rev, cc):
    """Flag source + condition -> normalised relation (relation, constant|None) or None. `> K` reads as `>= K+1`, unsigned `>= 1` as `!= 0`;
    without a constant only the class of the relation stays (operand order unknown: `<` and `>` are one class, `>=` and `<=` another).
    A flag-setting shift by a constant n is the test of the bits it moves into the flags (v10) - the same relation as the `tst` or
    `cmp` that asks the same of the value:
      lsls #n   mi / pl  bit 31-n (the bit moved into the sign)      eq / ne  the low 32-n bits      cs / cc  bit 32-n (the last bit moved out)
      lsrs #n, asrs #n   eq / ne  `u< 2^n` / `u>= 2^n` (nothing above the bits moved out)          cs / cc  bit n-1      asrs  mi / pl  `< 0` / `>= 0`
    Any other condition of a shift keeps the mnemonic and the condition (`lsls hi`)."""
    if kind == 'switch': return ('switch', None)
    if kind == 'tst0':                                  # a value made by masking or shifting, compared with 0 (Fn._defkey): the bit test, or the compare it is
        if cc in ('EQ', 'NE'): return _bits(K, cc == 'NE')
        kind = 'cmp'; K = 0
    if kind in ('lsl', 'lsr', 'asr'):
        if cc is None or not isinstance(K, int) or not 0 < K < 32: return None
        if cc in ('HS', 'LO'): return _bits(1 << (32 - K if kind == 'lsl' else K - 1), cc == 'HS')
        if kind == 'lsl':
            if cc in ('MI', 'PL'): return _bits(1 << (31 - K), cc == 'MI')
            if cc in ('EQ', 'NE'): return _bits((1 << (32 - K)) - 1, cc == 'NE')
        else:
            if cc in ('EQ', 'NE'): return _bits((M32 << K) & M32, cc == 'NE')
            if kind == 'asr' and cc in ('MI', 'PL'): return ('<' if cc == 'MI' else '>=', 0)
        return (kind + 's ' + cc.lower(), None)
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
            if u == 0x80000000: return ('<' if r == 'u>=' else '>=', 0)       # (the sign bit, asked the unsigned way)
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
        return ('&==0' if cc == 'EQ' else '&!=0', None) if K is None else _bits(K, cc == 'NE')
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
        X = O.__dict__.get('_lint_fn', {}).pop(si, None) if L is O else None       # (decoded already for its argument words)
        try: c[k] = (X or Fn(O, si, L)).run()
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
    if F.nparts:                                        # what a piece returns is what the function returns: 'the result of the piece' is no source of its own
        F.rsrc = {x for x in F.rsrc if not (x[1][0] == 'call' and x[1][1] == me)}
        for v in F.rk.values(): v.discard(('call', me))
    c[k] = F; return F

# ================================================================ value sources: argument words, float ABI, calls that leave no value
STKARGS = 12                 # stack words of a call that are looked at
STKFAR = 0x4000              # ... of a function's own arguments when the size of a structure passed by value is wanted (_stackwords)
# more fixed prototypes (argument words), used for the value sources only
ARGWORDS2 = dict(
    read=3, write=3, close=1, lseek=3, pread=4, pwrite=4, send=4, recv=4, socket=3, bind=3, connect=3, listen=2, accept=3, shutdown=2, select=5, setsockopt=5, getsockopt=5,
    sendto=6, recvfrom=6, inet_addr=1, inet_ntoa=1, inet_aton=2, htons=1, htonl=1, ntohs=1, ntohl=1, gethostbyname=1, poll=3, sleep=1, time=1, localtime=1, localtime_r=2, gmtime=1,
    mktime=1, gettimeofday=2, settimeofday=2, clock_gettime=2, nanosleep=2, strftime=4, system=1, remove=1, rename=2, mkdir=2, chmod=2, chown=3, stat=2, lstat=2, fstat=2,
    __xstat=3, __lxstat=3, __fxstat=3, __xstat64=3, __lxstat64=3, __fxstat64=3, readdir64=1, scandir=4, toupper=1, tolower=1, isspace=1, isdigit=1, isalpha=1, isalnum=1,
    isxdigit=1, isupper=1, islower=1, isprint=1, ispunct=1, abs=1, labs=1, rand=0, srand=1, random=0, getpid=0, getppid=0, getuid=0, fork=0, vfork=0, wait=1, waitpid=3, kill=2,
    signal=2, alarm=1, pause=0, dup=1, dup2=2, pipe=1, sync=0, fsync=1, fdatasync=1, ftruncate=2, munmap=2, msync=3, mlock=2, popen=2, pclose=1, tmpfile=0, ungetc=2,
    getc=1, putc=2, getchar=0, fputc=2, vprintf=2, vfprintf=3, vsprintf=3, vsnprintf=4, __vprintf_chk=3, __vfprintf_chk=4, __vsprintf_chk=5, __vsnprintf_chk=6, setenv=3,
    pthread_exit=1, unsetenv=1, putenv=1, getcwd=2, readlink=3, symlink=2, link=2, basename=1, dirname=1, __xpg_basename=1, realpath=2, mkstemp=1, tcgetattr=2, tcsetattr=3, cfsetispeed=2,
    cfsetospeed=2, tcflush=2, tcdrain=1, cfmakeraw=1, isatty=1, ttyname=1, pthread_self=0, pthread_attr_init=1, pthread_attr_destroy=1, pthread_attr_setdetachstate=2,
    pthread_attr_setstacksize=2, pthread_cond_init=2, pthread_cond_wait=2, pthread_cond_signal=1, pthread_cond_broadcast=1, pthread_cond_destroy=1, pthread_cond_timedwait=3,
    pthread_mutex_trylock=1, pthread_kill=2, pthread_setcancelstate=2, pthread_setcanceltype=2, pthread_testcancel=0, sem_trywait=1, sem_getvalue=2, sem_timedwait=2,
    __errno_location=0, qsort=4, bsearch=5, strnlen=2, stpcpy=2, strcoll=2, strxfrm=3, strerror_r=3, strsignal=1, index=2, rindex=2, memmem=4, memccpy=4, memrchr=3, wcslen=1,
    __strdup=1, strndup=2, __memcpy_chk=4, __strncpy_chk=4, __stpcpy_chk=3, __fread_chk=5, __read_chk=4, __recv_chk=5, __realpath_chk=3, __fdelt_chk=1, __fdelt_warn=1,
    __cxa_atexit=3, __cxa_guard_acquire=1, __cxa_guard_release=1, __cxa_guard_abort=1, __cxa_begin_catch=1, __cxa_end_catch=0, __cxa_allocate_exception=1, __cxa_free_exception=1,
    __cxa_throw=3, __cxa_rethrow=0, _Unwind_Resume=1, __cxa_end_cleanup=0, __stack_chk_fail=0, abort=0, exit=1, _exit=1, atexit=1, __assert_fail=4, __gxx_personality_v0=0,
    __aeabi_memcpy=3, __aeabi_memcpy4=3, __aeabi_memcpy8=3, __aeabi_memmove=3, __aeabi_memset=3, __aeabi_memset4=3, __aeabi_memset8=3, __aeabi_memclr=2, __aeabi_memclr4=2,
    __aeabi_memclr8=2, __aeabi_i2d=1, __aeabi_ui2d=1, __aeabi_i2f=1, __aeabi_ui2f=1, __aeabi_d2iz=2, __aeabi_d2uiz=2, __aeabi_f2iz=1, __aeabi_f2uiz=1, __aeabi_f2d=1, __aeabi_d2f=2,
    __aeabi_dadd=4, __aeabi_dsub=4, __aeabi_dmul=4, __aeabi_ddiv=4, __aeabi_fadd=2, __aeabi_fsub=2, __aeabi_fmul=2, __aeabi_fdiv=2, __aeabi_dcmpeq=4, __aeabi_dcmplt=4,
    __aeabi_dcmple=4, __aeabi_dcmpge=4, __aeabi_dcmpgt=4, __aeabi_dcmpun=4, __aeabi_fcmpeq=2, __aeabi_fcmplt=2, __aeabi_fcmple=2, __aeabi_fcmpge=2, __aeabi_fcmpgt=2,
    __aeabi_l2d=2, __aeabi_ul2d=2, __aeabi_d2lz=2, __aeabi_d2ulz=2, __aeabi_ldivmod=4, __aeabi_uldivmod=4, __aeabi_lmul=4,
    __floatsidf=1, __floatunsidf=1, __fixdfsi=2, __fixunsdfsi=2, __adddf3=4, __subdf3=4, __muldf3=4, __divdf3=4, __extendsfdf2=1, __truncdfsf2=2, __eqdf2=4, __nedf2=4,
    __ltdf2=4, __ledf2=4, __gtdf2=4, __gedf2=4, __floatdidf=2, __fixdfdi=2, __divdi3=4, __udivdi3=4, __moddi3=4, __umoddi3=4, __muldi3=4)
# C library functions with a format string: number of the argument word that holds it (the variable arguments follow it)
VARFMT = dict(printf=0, fprintf=1, sprintf=1, snprintf=2, dprintf=1, asprintf=1, syslog=1, __printf_chk=1, __fprintf_chk=2, __sprintf_chk=3, __snprintf_chk=4,
              __dprintf_chk=2, __asprintf_chk=2, __syslog_chk=2, scanf=0, sscanf=1, fscanf=1, __isoc99_scanf=0, __isoc99_sscanf=1, __isoc99_fscanf=1)
SCANF = frozenset(('scanf', 'sscanf', 'fscanf', '__isoc99_scanf', '__isoc99_sscanf', '__isoc99_fscanf'))
# C library functions that return a floating-point value / that return nothing
FPRET = frozenset(('strtod', 'strtof', 'strtold', 'atof', 'sqrt', 'sqrtf', 'pow', 'powf', 'floor', 'floorf', 'ceil', 'ceilf', 'fabs', 'fabsf', 'round', 'roundf', 'trunc', 'fmod', 'fmodf',
                   'exp', 'expf', 'log', 'logf', 'log10', 'log2', 'sin', 'cos', 'tan', 'asin', 'acos', 'atan', 'atan2', 'sinf', 'cosf', 'tanf', 'difftime', 'ldexp', 'frexp', 'modf'))
VOIDFN = frozenset(('free', '_ZdlPv', '_ZdaPv', 'srand', 'srandom', 'rewind', 'perror', 'bzero', 'sync', 'qsort', 'setbuf', 'clearerr', 'tzset', 'closelog', 'openlog', 'syslog',
                    '__syslog_chk', 'freeaddrinfo', 'pthread_exit', 'abort', 'exit', '_exit'))
_CONV = re.compile(rb"%([-+ #0']*)(\*|\d+)?(?:\.(\*|\d*))?(hh|h|ll|l|q|j|z|t|L)?([a-zA-Z%\[])")

def _fmtwords(f, start, scan=False):
    """Argument words of a call with format string f whose first variable argument is word number start -> number of words in all.
    printf: an int or a pointer is one word, a long long or a double two words that begin at an even word, `*` one more word;
    scanf: one pointer for each conversion that stores."""
    w = start
    for m in _CONV.finditer(f):
        fl, wd, pr, ln, cv = m.groups()
        if cv == b'%': continue
        if scan:
            if wd != b'*': w += 1
            continue
        w += (wd == b'*') + (pr == b'*')
        if cv == b'm': continue
        if cv in b'fFeEgGaA' or (ln in (b'll', b'q', b'j') and cv in b'diouxX'): w += (w & 1) + 2
        else: w += 1
    return w

_MGOPS = frozenset('nw na dl da ps ng ad de co pl mi ml dv rm an or eo aS pL mI mL dV rM aN oR eO ls rs lS rS eq ne lt gt le ge nt aa oo pp mm cm pm pt cl ix qu'.split())
_MGNS = ('St', '__gnu_cxx', '__cxxabiv1', '_GLOBAL__N_1')
class _Mg:
    """Just enough of the Itanium C++ name mangling to count the argument words of a function from its name: the name itself (nested,
    template arguments, substitutions), then the parameter types. What cannot be read raises (-> not known)."""
    def __init__(self, t, hard): self.t = t; self.i = 2; self.hard = hard
    def num(self):
        j = self.i
        while self.t[self.i].isdigit(): self.i += 1
        return int(self.t[j:self.i])
    def src(self):
        n = self.num(); s = self.t[self.i:self.i + n]
        if len(s) < n or not n: raise ValueError
        self.i += n; return s
    def upto(self, ch):
        self.i = self.t.index(ch, self.i) + 1
    def subst(self):
        c = self.t[self.i]
        if c in 'tabsiod': self.i += 1; return c
        self.upto('_'); return '_'
    def targs(self):
        while self.t[self.i] != 'E':
            c = self.t[self.i]
            if c == 'L':
                self.i += 1
                if self.t.startswith('_Z', self.i): raise ValueError
                self.type(); self.upto('E')
            elif c == 'X': raise ValueError
            elif c == 'J': self.i += 1; self.targs()
            else: self.type()
        self.i += 1
    def unq(self):
        t = self.t; c = t[self.i]
        if c.isdigit(): return None, self.src()
        if c == 'C' and t[self.i + 1] in '123': self.i += 2; return 'ctor', ''
        if c == 'D' and t[self.i + 1] in '012': self.i += 2; return 'dtor', ''
        op = t[self.i:self.i + 2]
        if op == 'cv': self.i += 2; self.type(); return 'conv', ''
        if op in _MGOPS: self.i += 2; return None, 'operator'
        raise ValueError
    def name(self):
        """-> (takes a this pointer, is a template instance, 'ctor' / 'dtor' / 'conv' / None)"""
        t = self.t
        if t[self.i] == 'L': self.i += 1
        if t[self.i] == 'N':
            self.i += 1; cv = False; comps = []; tmpl = False; kind = None; last = ''
            while t[self.i] in 'rVKRO': self.i += 1; cv = True
            while t[self.i] != 'E':
                c = t[self.i]
                if c == 'S': self.i += 1; comps.append('St' if self.subst() == 't' else '?'); tmpl = False; last = ''
                elif c == 'T': self.i += 1; self.upto('_'); comps.append('?'); tmpl = False
                elif c == 'I': self.i += 1; self.targs(); tmpl = True
                elif c == 'L': self.i += 1
                elif c == 'B': self.i += 1; self.src()
                else: kind, last = self.unq(); comps.append(last); tmpl = False
            self.i += 1
            ns = all(x in _MGNS for x in comps[:-1])        # only namespaces in front: a free function (a class in front: a member, unless named like a static one)
            return cv or kind is not None or (not ns and not last.startswith('_S_')), tmpl, kind
        if t[self.i] == 'Z': raise ValueError
        if t.startswith('St', self.i): self.i += 2
        kind, last = self.unq(); tmpl = False
        if t[self.i:self.i + 1] == 'I': self.i += 1; self.targs(); tmpl = True
        return False, tmpl, kind
    def type(self):
        """One type -> 'v' void, 'w' one word, 'x' a 64-bit integer, 'd' double, 'f' float, 'z' ellipsis, 'cls' a class (passed as one word: by invisible reference, or small)."""
        t = self.t; c = t[self.i]
        if c in 'rVKCG': self.i += 1; return self.type()
        if c in 'PRO': self.i += 1; self.type(); return 'w'
        if c == 'F':
            self.i += 1
            while t[self.i] != 'E': self.type()
            self.i += 1; return 'w'
        if c == 'A': self.i += 1; self.upto('_'); self.type(); return 'w'
        if c == 'M': raise ValueError
        if c == 'N': self.name(); return 'cls'
        if c in 'ST' or c.isdigit():
            if c == 'S':
                self.i += 1
                if self.subst() == 't': self.unq()
            elif c == 'T': self.i += 1; self.upto('_')
            else: self.src()
            if t[self.i:self.i + 1] == 'I': self.i += 1; self.targs()
            return 'cls'
        if c == 'D':
            d = t[self.i + 1]; self.i += 2
            if d == 'p': return self.type()
            if d in 'isan': return 'w'
            raise ValueError
        if c == 'u': self.i += 1; self.src(); return 'w'
        self.i += 1
        if c in 'vzf': return c
        if c in 'xy': return 'x'
        if c in 'de': return 'd'
        if c in 'wbcahstijlm': return 'w'
        raise ValueError
    def words(self):
        member, tmpl, kind = self.name(); w = 1 if member else 0
        if tmpl and kind is None and self.type() == 'cls': w += 1      # a template instance names its result type: a class is returned through a pointer passed first
        while self.i < len(self.t):
            c = self.type()
            if c == 'z': break
            if c == 'x' or (c == 'd' and not self.hard): w += (w & 1) + 2
            elif c == 'v' or (c in 'df' and self.hard): pass
            else: w += 1
        return w

def _mangled_words(name, hard=False):
    """Argument words (r0-r3, then the stack) of a C++ function, by its mangled name -> number or None (no such name, a clone with a
    changed argument list, a form this reader does not know). A class result of a function that is no template is not in the name:
    the count is then one short (the address of the result comes first), never too long."""
    if not name.startswith('_Z') or '.' in name: return None
    try: return _Mg(name, hard).words()
    except (IndexError, ValueError): return None

def _alufold(op, v, c):
    """Result of a recorded operation (Fn._alurec) on the 32-bit value v with constant c."""
    if op == 'rsb': return (c - v) & M32
    if op == 'mvn': return ~v & M32
    if op == _ID['ORR']: return v | c
    if op == _ID['AND']: return v & c
    if op == _ID['BIC']: return v & ~c & M32
    if op == _ID['EOR']: return v ^ c
    if op == _ID['LSL']: return (v << c) & M32
    if op == _ID['LSR']: return v >> c
    return (sx(v, 32) >> c) & M32

def _hardfp(X):
    """Does the object pass floating-point arguments and results in VFP registers: Tag_ABI_VFP_args of its build attributes (a linked file
    of an older linker carries no flag for it), else the float-ABI bits of e_flags -> True / False / None (not stated)."""
    r = X.__dict__.get('_lint_hard', 0)
    if r != 0: return r
    r = None
    try:
        for s in X.secs:
            if s['sh_type'] != 'SHT_ARM_ATTRIBUTES': continue
            r = False                                   # no tag: the base standard (core registers)
            for ss in s.iter_subsections():
                for sss in ss.iter_subsubsections():
                    for a in sss.iter_attributes():
                        if a.tag == 'TAG_ABI_VFP_ARGS': r = a.value == 1
    except Exception: r = None
    if r is None and not X.rel and X.e['e_flags'] & 0x600: r = bool(X.e['e_flags'] & 0x400)
    X._lint_hard = r; return r

def _fbodies(L, name, exact=False):
    """Symbol indexes of the functions the object L defines under a name (any alias; clone numbers ignored, with exact=False the whole clone suffix)."""
    ix = L.__dict__.get('_lint_fbod')
    if ix is None:
        ix = L._lint_fbod = ({}, {})
        for n, sis in L.funcs.items():
            for si in sis:
                if L.syms[si][3] and L.syms[si][1] != 'SHN_UNDEF': ix[0].setdefault(norm(n), []).append(si); ix[1].setdefault(cbase(norm(n)), []).append(si)
    return ix[0].get(name, ()) if exact else ix[1].get(cbase(name), ())

def _argwords(L, name, depth=0):
    """Argument words of a function defined in L, read off its code -> (words, pushed, VFP mask, most) or None (not defined there, or
    bodies of that name disagree). words: 1 + the highest of r0-r3 that is read before it is written on some path (4 + the stack
    words read above the frame when there are any); pushed: how many of r0-r3 the first instruction pushes and nothing else - a
    function with a variable argument list saves them next to its stack arguments (0 otherwise); VFP mask: which of d0-d7 are read
    before they are written (floating-point arguments of the hard-float calling convention); most: the same count when every call
    whose arguments are not known (through a pointer, a target that is neither in the tables nor defined in L nor named with its
    parameter types) is taken to read all of r0-r3 - most == words: the code is conclusive, no argument register can reach such a
    call unwritten; most > words: a register above the count may be an argument that the function only hands on."""
    c = L.__dict__.setdefault('_lint_argw', {})
    if name in c: return c[name]
    c[name] = None                                      # (while it is worked out: a cycle of calls)
    rs = {_argwords1(L, si, depth) for si in list(_fbodies(L, name, True))[:4]}
    c[name] = r = next(iter(rs)) if len(rs) == 1 else None
    return r

def _argmask(L, name):
    """Which of r0-r3 a function defined in L reads before it writes them (bit n = rn), as _argwords found it -> mask, or None (not
    defined there, or its bodies disagree). A word below the count of _argwords that is not in the mask is padding - the odd
    register in front of a 64-bit argument: the function never reads it."""
    if _argwords(L, name) is None: return None
    ms = {L.__dict__.get('_lint_argmask', {}).get(si) for si in list(_fbodies(L, name, True))[:4]}
    return next(iter(ms)) if len(ms) == 1 else None

def _argwords1(L, si, depth):
    try: X = Fn(L, si, L)
    except Exception: return None
    if (si, id(L)) not in L.__dict__.get('_lint_facts', ()): L.__dict__.setdefault('_lint_fn', {})[si] = X      # decoded once: raw_facts takes it from here
    ins = X.ins; N = len(ins)
    if not N: return None
    at = {I.o: n for n, I in enumerate(ins)}; I0 = ins[0]; pushed = 0
    if I0.k == 'push' and I0.ops and all(op[0] == 'r' and 0 <= op[1] < 4 for op in I0.ops) and max(op[1] for op in I0.ops) == 3: pushed = len(I0.ops)
    def cwords(nm):
        cb = cbase(nm); w = ARGWORDS.get(cb, ARGWORDS2.get(cb))
        if w is not None: return w
        if cb in VARFMT: return VARFMT[cb] + 1
        w = _argwords(L, nm, depth + 1) if depth < 3 else None
        if w is None: return _mangled_words(nm, bool(X.hard)) if not _fbodies(L, nm, True) else None       # (not defined here: a C++ name tells its parameters)
        return w[0] if not w[1] else 4 - w[1]
    use = [0] * N; kill = [0] * N; suc = [()] * N; wr = [0] * N; fuse = [0] * N; fkill = [0] * N; unk = [0] * N
    for n, I in enumerate(ins):
        f = I.flow; nxt = [n + 1] if (n + 1 < N and ins[n + 1].o == I.o + I.n) else []; u = 0; k = 0
        tail = f is not None and f[0] == 'br' and f[1] is None and I.k == 'b' and not (f[3] is not None and 0 <= f[3] < X.B.size)
        if I.k in ('bl', 'icall') or tail or (f is not None and f[0] == 'jr'):
            direct = tail or (I.k == 'bl' and bool(I.ops) and I.ops[0][0] != 'r')
            cw = cwords(X.callee(I)[0]) if direct else None
            u = (1 << min(cw, 4)) - 1 if cw is not None else 0
            if cw is None: unk[n] = 15
            for q in I.rr:
                if q < 4: u |= 1 << q
            k = 15; fkill[n] = 0 if I.cc else 0xff
        elif I.k != 'push':
            fuse[n] = I.vr & 0xff; fkill[n] = 0 if I.cc else I.vw & 0xff
            for q in I.rr:
                if q < 4: u |= 1 << q
            for q in I.rw:
                if q < 4: k |= 1 << q
        use[n] = u; wr[n] = k; kill[n] = 0 if I.cc else k
        if f is None: suc[n] = nxt
        elif f[0] == 'br': suc[n] = ([at[f[1]]] if f[1] is not None else []) + (nxt if f[2] else [])
        elif f[0] == 'tbl': suc[n] = [at[t] for t in f[1] if t in at] + (nxt if (I.cc or not f[1]) else [])
        else: suc[n] = nxt if I.cc else []
    for n, I in enumerate(ins):                         # conditional execution: a write under one condition and a later one under the opposite condition set the register
        if not I.cc or I.k == 'it': continue            # between them; a read under a condition after a write under the same condition reads that write
        m = n - 1; oc = I.ccv + 1 if I.ccv & 1 else I.ccv - 1
        while m >= 0 and n - m <= 10:
            J = ins[m]
            if J.flow is not None or J.sf or J.k in ('bl', 'icall') or ins[m + 1].o != J.o + J.n: break
            if J.cc and J.k != 'it':
                if J.ccv == I.ccv: use[n] &= ~wr[m]
                elif J.ccv == oc: kill[m] |= wr[m] & wr[n]
            m -= 1
    live = [0] * N; flive = [0] * N; most = [0] * N
    for _ in range(64):
        ch = False
        for n in range(N - 1, -1, -1):
            o = fo = mo = 0
            for s in suc[n]: o |= live[s]; fo |= flive[s]; mo |= most[s]
            v = use[n] | (o & ~kill[n]); fv = fuse[n] | (fo & ~fkill[n]); mv = use[n] | unk[n] | (mo & ~kill[n])
            if v != live[n] or fv != flive[n] or mv != most[n]: live[n] = v; flive[n] = fv; most[n] = mv; ch = True
        if not ch: break
    words = (live[0] & 15).bit_length(); hi = max(words, (most[0] & 15).bit_length())
    far = -1                                            # the same without the limit of STKARGS (a structure passed by value takes many words): see _stackwords
    if not pushed:                                      # stack arguments: loads from above the frame the prologue sets up
        frame = 0; m = 0; top = -1
        while m < N and ins[m].flow is None and ins[m].k not in ('bl', 'icall'):
            I = ins[m]
            if I.k == 'push': frame += 4 * len(I.ops)
            elif I.k == 'vpush': frame += I.x
            elif I.k == 'sub' and I.ops and I.ops[0][:2] == ('r', 13) and I.ops[-1][0] == 'i' and (len(I.ops) == 2 or I.ops[1][:2] == ('r', 13)): frame += I.ops[-1][1]
            elif 13 in I.rw: break
            elif I.k == 'ld':                           # (a load between the steps of the prologue: above the frame as it is there - a stack argument
                mo = next((op for op in I.ops if op[0] == 'm'), None)                                  # taken into a register before the first branch)
                if mo is not None and mo[1] == 13 and mo[2] < 0 and not I.wb and frame <= mo[3] < frame + 4 * STKFAR: far = max(far, (mo[3] - frame + I.w - 1) // 4)
                if mo is not None and mo[1] == 13 and mo[2] < 0 and not I.wb and frame <= mo[3] < frame + 4 * STKARGS: top = max(top, (mo[3] - frame + I.w - 1) // 4)
            m += 1
        if not any(13 in I.rw and I.k in ('push', 'sub', 'vpush') for I in ins[m:]):
            for I in ins[m:]:
                if I.k != 'ld': continue
                mo = next((op for op in I.ops if op[0] == 'm'), None)
                if mo is not None and mo[1] == 13 and mo[2] < 0 and not I.wb and frame <= mo[3] < frame + 4 * STKARGS: top = max(top, (mo[3] - frame + I.w - 1) // 4)
        for I in ins[m:]:                               # (for the far count: the loads up to where the stack pointer moves again)
            if 13 in I.rw and I.k in ('push', 'sub', 'vpush'): break
            if I.k != 'ld': continue
            mo = next((op for op in I.ops if op[0] == 'm'), None)
            if mo is not None and mo[1] == 13 and mo[2] < 0 and not I.wb and frame <= mo[3] < frame + 4 * STKFAR: far = max(far, (mo[3] - frame + I.w - 1) // 4)
        if top >= 0: words = 4 + top + 1
    L.__dict__.setdefault('_lint_stkfar', {})[si] = far
    L.__dict__.setdefault('_lint_argmask', {})[si] = live[0] & 15      # which of r0-r3 are read (see _argmask)
    return (words, pushed, flive[0], max(words, hi))

def _stackwords(L, name):
    """How many words above its frame a function defined in L reads (1 + the highest stack word loaded, up to STKFAR words - a
    structure passed by value lies there, and whatever follows it), 0 when it reads none -> the count, or None (not defined there,
    its bodies disagree, a variable argument list, a stack pointer that moves behind the prologue)."""
    w = _argwords(L, name)
    if w is None or w[1]: return None
    fs = {L.__dict__.get('_lint_stkfar', {}).get(si) for si in list(_fbodies(L, name, True))[:4]}
    if len(fs) != 1 or None in fs: return None
    return next(iter(fs)) + 1

_NVBUSY = set()
def _novalue(L, name, reg, depth=0):
    """Is the function known to leave no value in the return register reg ('r0', 'r1', 'd0'): a C library function that returns nothing
    (for d0: one with a fixed prototype that returns no floating-point value), or a function defined in L none of whose returns is
    reached by a write of the register - only by calls that leave no value themselves (for d0 also by the entry or by a temporary
    that is read again: a function that never sets it for the caller). False when that is not known."""
    cb = cbase(name); c = L.__dict__.setdefault('_lint_noval', {}); r = c.get((cb, reg))
    if r is not None: return r
    sis = _fbodies(L, cb)
    if cb in VOIDFN or cb in FPRET or (reg == 'd0' and (cb in ARGWORDS or cb in ARGWORDS2 or cb in VARFMT)) or not sis:      # (the tables first: a statically linked original holds the C library too)
        r = (cb in ARGWORDS or cb in ARGWORDS2 or cb in VARFMT or cb in VOIDFN) and cb not in FPRET if reg == 'd0' else cb in VOIDFN
        c[(cb, reg)] = r; return r
    if (cb, reg) in _NVBUSY or depth > 2: return False
    _NVBUSY.add((cb, reg)); r = True
    try:
        for si in sis[:4]:
            ks = raw_facts(L, si, L).rk.get(reg)
            if not ks: r = False; break
            for k in ks:
                if k == 'pop' or (k in ('entry', 'temp') and reg == 'd0'): continue
                if not (isinstance(k, tuple) and _novalue(L, k[1], reg, depth + 1)): r = False; break
            if not r: break
    finally: _NVBUSY.discard((cb, reg))
    if depth == 0 or r: c[(cb, reg)] = r
    return r

# ================================================================ comparison
CATS = ('str', 'call', 'flt', 'glob', 'line', 'num', 'cnt', 'arg', 'asrc', 'awid', 'rundef', 'rsrc', 'goff', 'rb', 'follow', 'flip', 'path', 'small', 'fint', 'pathv', 'finl', 'off', 'ret', 'store', 'ord', 'inl', 'smid')
# A function that one side may call and the other inline, and the call its inlined body still makes on a path of its own: the
# destructor of a std::string of the counted representation (GCC before 5: _M_dispose inlined, _M_destroy called when the count
# of references falls to zero) - the complete-object and the base-object destructor.
INLINED = {'_ZNSsD1Ev': '_ZNSs4_Rep10_M_destroyERKSaIcE', '_ZNSsD2Ev': '_ZNSs4_Rep10_M_destroyERKSaIcE'}
CATNAME = dict(str='string', call='call target', flt='float constant', glob='global / function address', line='log line number', num='integer constant', cnt='call count', arg='call argument',
               asrc='argument source', awid='argument width', rundef='return value undefined', rsrc='return value source', fint='float constant as integer',
               goff='global offset', rb='read-only data', follow='call always followed by', finl='call always followed by (inlined on the other side)', flip='call condition reversed', path='call condition', pathv='call condition (no constant)', small='small constant', off='field offset', ret='return constant', store='constant store', ord='order of global stores', inl='only in expanded body', smid='address inside a string')
GRADE = dict(str='A', call='A', flt='A', glob='A', line='A', num='B', cnt='B', arg='B', asrc='B', awid='B', rundef='B', rsrc='B', goff='B', rb='B', follow='B', flip='B', finl='C', path='C', pathv='C', small='C', fint='C', off='C', ret='C', store='C', ord='C', inl='C', smid='C')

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
    asrc = {(nm, ssig(cbase(nm), sg), p_, d) for nm, sg, p_, d in F.asrc if linepos.get(cbase(nm)) != p_}
    aloc = {(nm, ssig(cbase(nm), sg), p_, d) for nm, sg, p_, d in F.aloc if linepos.get(cbase(nm)) != p_}
    awid = {(nm, ssig(cbase(nm), sg), p_, d) for nm, sg, p_, d in F.awid if linepos.get(cbase(nm)) != p_}
    return out, {(cb, ssig(cb, sg)) for cb, sg in F.ckey}, {((x[0], ssig(*x)), (e[0], ssig(*e))) for x, e in F.after}, asrc, aloc, awid, {((x[0], ssig(*x)), m) for x, m in F.mayafter}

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
    p, c['pkey'], c['follow'], c['asrc'], c['aloc'], c['awid'], c['mfol'] = _path(F, other, linepos)
    c['rsrc'] = F.rsrc; c['rk'] = F.rk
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
        if k in ('inl', 'smid', 'flip', 'rundef', 'fint', 'finl'): continue
        if k == 'awid':
            x, y = _argwid(a, b)
            if x or y: out[k] = (x, y)
            continue
        if k in ('asrc', 'rsrc'):
            x, y = _argsrc(a, b) if k == 'asrc' else _retsrc(a, b)
            if k == 'asrc' and 'arg' in out:                # a constant the call argument category names already
                x = [q for q in x if (cbase(q[0]), q[2], q[3]) not in out['arg'][0]]; y = [q for q in y if (cbase(q[0]), q[2], q[3]) not in out['arg'][1]]
            if x or y: out[k] = (x, y)
            continue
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
                if x != y:
                    # `E always follows X` on one side only, E a function whose inlined body leaves a call of its own (INLINED: the
                    # destructor of a counted std::string -> _M_destroy when the last reference goes), and on the other side every X
                    # site can reach such a call: there E is inlined behind X - the same destructor, as a call here and as its body
                    # there. No finding of its own (grade C, `finl`); how many are inlined is what the call counts say.
                    inl = lambda only, oth: {q for q in only if q[1][0] in INLINED and (q[0], INLINED[q[1][0]]) in oth.get('mfol', ())}
                    xo, yo = lean(x - y), lean(y - x); io, ir = inl(xo, b), inl(yo, a); xo -= io; yo -= ir
                    if xo or yo: out[k] = (sorted(xo, key=repr), sorted(yo, key=repr))
                    if io or ir: out['finl'] = (sorted(io, key=repr), sorted(ir, key=repr))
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
    if 'flt' in out:                                    # a floating-point constant whose words the other side has as integer constants (a zero always: 0.0 is stored
        def asint(x, oth):                              # and passed in many shapes - `vstr d9` of a loaded 0.0 against two integer words): the same value, another shape
            ints = oth['num'] | oth['small']
            return all(w == 0 or sx(w, 32) in ints for w in struct.unpack('<%dI' % (len(x[1]) // 4), x[1]))
        o, r = out['flt']; io = [x for x in o if asint(x, b)]; ir = [x for x in r if asint(x, a)]
        if io or ir:
            o = [x for x in o if x not in io]; r = [x for x in r if x not in ir]; out['fint'] = (io, ir)
            if o or r: out['flt'] = (o, r)
            else: del out['flt']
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

_WILD = (('ld', ('stk',)), ('unk',), ('lbl',), ('junk',))
def _leaves(l):
    """What a value source contributes to a value computed from it -> a set of ('in', r) an argument, ('&',) an address of a local,
    ('x',) anything else that is known (a loaded value, the result of a call, a global); a constant contributes nothing; None: not
    known (content of the stack that was not followed, a register nothing set, a computed value whose own leaves are not known)."""
    k = l[0]
    if k in ('c', 'flt'): return frozenset()
    if k == 'in': return frozenset((l,))
    if k == 'off': return _leaves(l[1])
    if k == '&': return frozenset((('&',),))
    if k == 'op': return l[1] if len(l) > 1 else None
    if _wild(l): return None
    return frozenset((('x',),))
def _opleaves(S):
    """What the computed sources of the set S are computed from, together (_leaves); None when that is not known of one of them."""
    out = set()
    for d in S:
        if d[0] == 'op':
            if len(d) < 2: return None
            out |= d[1]
    return out
def _plain(d):
    """A value source without what only tells two of its kind apart (what a computed value is computed from, which local)."""
    return (d[0],) if d[0] in ('op', '&') else d
NULLFREE = frozenset(('free', '_ZdlPv', '_ZdaPv', '_ZdlPvj', '_ZdaPvj', '_ZdlPvm', '_ZdaPvm'))     # a null pointer passed to these does nothing: the compiler may leave the call out on that way
def _wild(d): return d in _WILD or (d[0] == 'off' and d[1] in _WILD)
def _srcdiff(A, B):
    """Two sets of value sources -> (original only, rebuilt only). A side that holds a source that is not known (content of the stack that
    was not followed, an unknown block) may hide anything behind it: what the other side has more is then no finding. Likewise a
    register that nothing set (a variable that is not initialised on some path): what the other side has in its place may be whatever
    was left there."""
    la = _opleaves(A); lb = _opleaves(B); A = {_plain(d) for d in A}; B = {_plain(d) for d in B}
    A = _settle(A, B); B = _settle(B, A)
    if any(d[0] == 'ld' and d[1][0] == 'gw' for d in A | B):       # loads from globals of position-independent code: 'a global', not which one
        A = {('ld', ('gw',)) if (d[0] == 'ld' and d[1][0] in ('g', 'gw')) else d for d in A}; B = {('ld', ('gw',)) if (d[0] == 'ld' and d[1][0] in ('g', 'gw')) else d for d in B}
    wa = any(_wild(d) for d in A); wb = any(_wild(d) for d in B)
    def only(X, Y, w, lx, ly):                          # 'computed' on one side and 'argument + n' / an address of a local on the other may be the same address (an element
        if w: return []                                 # of an array) - when the computation starts from that argument / from a local, or it is not known what from (v10)
        op = ('op',) in Y; both = op and ('op',) in X                                                   # computed on both sides: the constants each side
        mem = lambda d: d[0] == 'ld' and d[1][0] in ('+', '?')                                          # lists next to it are steps of a count
        ldq = ('ld', ('?',)) in Y; ldm = any(mem(d) for d in Y)        # a load through a pointer that was not followed (an index, a chosen address) may be any member
        base = lambda d: ('&',) if d[0] == '&' else d[1]
        opc = lambda d: op and (ly is None or base(d) in ly)            # d = argument + n / &local of X against the computed value of Y
        off = any(d[0] in ('off', '&') and (lx is None or base(d) in lx) for d in Y)       # the computed value of X against those of Y
        return sorted((d for d in X - Y if not _wild(d) and not (d[0] in ('off', '&') and opc(d)) and not (off and d == ('op',))
                       and not (both and d[0] == 'c') and not (ldq and mem(d)) and not (ldm and d == ('ld', ('?',)))), key=repr)
    return only(A, B, wb, la, lb), only(B, A, wa, lb, la)

def _argwid(a, b):
    """How wide an argument word is as it is handed over (v11): per call site key both sides have, and per target as a whole - a
    finding where each side has one width for the word and the two are not the same (`f((unsigned char)x)` against `f(x)`: one side
    narrows the value on its way into the register - uxtb, a byte load of a spilled word, `and` 0xff - and the other hands over the
    whole word). A word with several widths on a side (sites merged, a join) and a width that is not known tell nothing."""
    def group(S):
        g = {}; k = {}
        for nm, sg, p, w in S: g.setdefault((nm, p), set()).add(w); k.setdefault((nm, sg, p), set()).add(w)
        return g, k
    ga, ka = group(a.get('awid', ())); gb, kb = group(b.get('awid', ())); xo = []; xr = []; hit = set()
    if not ga or not gb: return xo, xr
    keys = (a['pkey'] & b['pkey']) - _overlap(a['pkey'], b['pkey'])
    one = lambda X, Y: len(X) == 1 and len(Y) == 1 and X != Y
    for nm, sg, p in sorted(set(ka) & set(kb), key=repr):
        if not sg or (cbase(nm), sg) not in keys or not one(ka[(nm, sg, p)], kb[(nm, sg, p)]): continue
        xo.append((nm, sg, p, next(iter(ka[(nm, sg, p)])))); xr.append((nm, sg, p, next(iter(kb[(nm, sg, p)])))); hit.add((nm, p))
    for nm, p in sorted(set(ga) & set(gb), key=repr):
        if nm == '(indirect)' or (nm, p) in hit or not one(ga[(nm, p)], gb[(nm, p)]): continue
        xo.append((nm, None, p, next(iter(ga[(nm, p)])))); xr.append((nm, None, p, next(iter(gb[(nm, p)]))))
    return xo, xr

def _argsrc(a, b):
    """Value sources of call arguments: per call site key both sides have (target + the same constant arguments), and per target as a
    whole (all sites together - merged or duplicated tails give the same sets); only the argument words both sides look at."""
    def group(S, A):
        g = {}; k = {}; loc = {}
        for nm, sg, p, d in S: g.setdefault(nm, {}).setdefault(p, set()).add(d); k.setdefault((nm, sg), {}).setdefault(p, set()).add(d)
        for nm, sg, p, q in A: loc.setdefault((nm, sg, p), set()).add(q); loc.setdefault((nm, None, p), set()).add(q)      # which local: (position, frame) - None when the position is not known
        return g, k, loc
    ga, ka, la = group(a['asrc'], a.get('aloc', ())); gb, kb, lb = group(b['asrc'], b.get('aloc', ())); xo = []; xr = []; hit = set()
    for g in (ga, gb, ka, kb):                          # free(0): no call as far as the behaviour goes - one side may pass the 0 where the other skips the call
        for key, ws in g.items():
            if cbase(key if isinstance(key, str) else key[0]) in NULLFREE and 0 in ws: ws[0] = ws[0] - {('c', 0)}
    keys = (a['pkey'] & b['pkey']) - _overlap(a['pkey'], b['pkey'])
    for nm, sg in sorted(set(ka) & set(kb), key=repr):
        if not sg or (cbase(nm), sg) not in keys: continue
        for p in sorted(set(ka[(nm, sg)]) & set(kb[(nm, sg)])):
            x, y = _srcdiff(ka[(nm, sg)][p], kb[(nm, sg)][p])
            xo += [(nm, sg, p, d) for d in x]; xr += [(nm, sg, p, d) for d in y]; hit |= {(nm, p, d, 0) for d in x} | {(nm, p, d, 1) for d in y}
    for nm in sorted(set(ga) & set(gb)):
        if nm == '(indirect)': continue                     # calls through a pointer are not one target: by site key only
        for p in sorted(set(ga[nm]) & set(gb[nm])):
            x, y = _srcdiff(ga[nm][p], gb[nm][p])
            xo += [(nm, None, p, d) for d in x if (nm, p, d, 0) not in hit]; xr += [(nm, None, p, d) for d in y if (nm, p, d, 1) not in hit]
    # ---- which local (v10). Both sides pass the address of a local: is it the same one? A stack position says nothing across two builds;
    # a local is known by its roles - the argument words that are the address of this local and of no other, at the sites of a call
    # key both sides have (or of a target as a whole). A role pairs the local of the original with the one of the rebuild that has
    # it. Where a role pairs two locals each of which is paired with another local by more roles, the two sides pass different
    # locals in that word (`log("... %s", path)` against `log("... %s", cmd)`, path and cmd each the destination of its own
    # sprintf on both sides).
    def roles(k, g, loc):
        r = {}
        for (nm, sg), ws in k.items():
            if (cbase(nm), sg) not in keys: continue
            for p, S in ws.items():
                bs = loc.get((nm, sg, p))
                if S == {('&',)} and bs is not None and len(bs) == 1 and None not in bs: r[(nm, sg, p)] = next(iter(bs))
        for nm, ws in g.items():
            if nm == '(indirect)': continue
            for p, S in ws.items():
                bs = loc.get((nm, None, p))
                if S == {('&',)} and bs is not None and len(bs) == 1 and None not in bs: r[(nm, None, p)] = next(iter(bs))
        return r
    ra = roles(ka, ga, la) if la and lb else {}; rb = roles(kb, gb, lb) if ra else {}
    common = set(ra) & set(rb); common -= {r for r in common if r[1] is None and any(q[0] == r[0] and q[2] == r[2] and q[1] is not None for q in common)}
    if len(common) > 2:
        vote = collections.Counter((ra[r], rb[r]) for r in common); order = sorted(common, key=repr)
        def best(mine, other, side):                    # the local of the other side that shares most roles with this one, apart from `other` -> (number of roles, one of them)
            c = [(n, q) for q, n in vote.items() if q[side] == mine and q[1 - side] != other]
            if not c: return 0, None
            n, q = max(c, key=lambda e: (e[0], repr(e[1])))
            return n, min((r for r in order if (ra[r], rb[r]) == q), key=lambda r: (r[2], repr(r)))     # (named by its lowest argument word: the buffer a call fills)
        for r in order:
            bo, br = ra[r], rb[r]; n = vote[(bo, br)]; no, lo = best(bo, br, 0); nr, lr = best(br, bo, 1)
            if no > n and nr > n: xo.append(r + (('&', lo),)); xr.append(r + (('&', lr),))
    return xo, xr

def _retregs(a, b):
    """The registers that carry the returned value, as far as the code of either side shows: a register that some instruction writes and
    nothing reads before a return ('set') - d0 (hard-float; r0 is then scratch), else r0, with r1 when that is set so too (a
    double-word value). None of them: nothing is returned."""
    st = lambda reg: 'set' in a['rk'].get(reg, ()) or 'set' in b['rk'].get(reg, ())
    if st('d0'): return ['d0']
    if st('r0'): return ['r0'] + (['r1'] if st('r1') else [])
    return []

def _retsrc(a, b):
    xo = []; xr = []
    for reg in _retregs(a, b):
        x, y = _srcdiff({d for r, d in a['rsrc'] if r == reg}, {d for r, d in b['rsrc'] if r == reg})
        xo += [(reg, d) for d in x]; xr += [(reg, d) for d in y]
    return xo, xr

def _undef(d, Fo, Fr, O):
    """Return value sources that are no value at all -> category rundef: the register is as a call left it (nothing writes it between
    that call and the return) and the call is known to leave no value there (_novalue); or it holds what a temporary left, at a
    return that no write for the caller reaches."""
    if 'rsrc' not in d: return
    un = ([], []); rest = ([], [])
    for side, F in ((0, Fo), (1, Fr)):
        for reg, s in d['rsrc'][side]:
            (un if ((s[0] == 'call' and ('call', s[1]) in F.rk.get(reg, ()) and _novalue(O, s[1], reg)) or (reg, s) in F.rleft) else rest)[side].append((reg, s))
    if un[0] or un[1]: d['rundef'] = un
    if rest[0] or rest[1]: d['rsrc'] = rest
    else: del d['rsrc']

def _weight(d): return sum((100 if GRADE[k] == 'A' else (10 if GRADE[k] == 'B' else 1)) * (len(v[0]) + len(v[1])) for k, v in d.items())

_REG = {}
def registry(O, objs, sig=None):
    """Functions defined by the rebuilt .o files: name (clone suffix removed) -> (object, symbol index). Used to decide whether something is an expandable 'user function' and to find bodies in other .o files.
    Kept per what the files hold (sig = {path: _file_sig}; read here when not given): objects rewritten at their paths are other objects."""
    k = (O.path, tuple((p, (sig or {}).get(p) or _file_sig(p)) for p in objs))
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
    if notes or nopath:                                 # likewise after expanding an inlined body (conditions inside the body are relative to its own entry, and so are its arguments and what it returns)
        for k in ('path', 'pathv', 'follow', 'finl', 'flip', 'asrc', 'awid', 'rsrc'): d.pop(k, None)
    _undef(d, Fo, Fr, O)
    if notes:                                           # one-sided item that came from the expanded body -> inl
        so = _split(Eo, Fr, linepos); sr = _split(Er, Fo, linepos); inl_o = []; inl_r = []
        for k in list(d):
            if k in ('cnt', 'ord', 'inl', 'smid', 'follow', 'finl', 'flip', 'path', 'pathv', 'asrc', 'awid', 'rsrc', 'rundef', 'fint'): continue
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
    if k in ('flt', 'fint'): return '%s%r' % ('' if x[0] == 'd' else '(float)', struct.unpack('<d' if x[0] == 'd' else '<f', x[1])[0])
    if k == 'cnt': return '%s %d→%d' % x
    if k in ('goff', 'ord'): return '%s+%d' % x if x[1] else x[0]
    if k == 'inl': return x[:70]
    if k == 'rb': return bytes(x).hex()
    if k == 'arg': return '%s(arg%d=%s)' % (x[0], x[1], _fmt_desc(x[2]))
    if k in ('follow', 'finl'): return '%s after %s' % (_fmt_key(x[1]), _fmt_key(x[0]))
    if k in ('path', 'pathv', 'flip'):
        if x[2][0] == 'switch': return '%s by switch' % x[0]
        rel, K = x[2]; wide = rel.endswith(WIDE)
        if wide: rel = rel[:-len(WIDE)]
        return '%s when %s%s%s' % (_fmt_key(x[:2]), '(64-bit) ' if wide else '', rel,
                                   '' if K is None and not rel[:1] in '=!<>u' else (' ?' if K is None else (' %d' % K if abs(K) < 4096 else ' 0x%x' % (K & (M64 if wide else M32)))))
    if k == 'store': return '%s←%s' % ('+0x%x' % x[0][1] if x[0][0] == '+' else _fmt_desc(x[0]), _fmt_desc(x[2]))
    if k == 'asrc': return '%s arg%d=%s' % (_fmt_key((x[0], x[1])), x[2], _fmt_src(x[3]))
    if k == 'awid': return '%s arg%d: %s' % (_fmt_key((x[0], x[1])), x[2], {'w': 'whole word', 'ub': '8 bits (zero-extended)', 'sb': '8 bits (sign-extended)', 'uh': '16 bits (zero-extended)', 'sh': '16 bits (sign-extended)'}.get(x[3], x[3]))
    if k == 'rsrc': return '%s=%s' % (x[0], _fmt_src(x[1]))
    if k == 'rundef': return ('%s after %s()' % (x[0], x[1][1])) if x[1][0] == 'call' else '%s left over (%s)' % (x[0], _fmt_src(x[1]))
    return str(x)
def _fmt_key(k): return k[0] + ('' if k[1] is None else '(%s)' % ','.join('arg%d=%s' % (i, _fmt_desc(d)) for i, d in k[1]))
def _fmt_desc(d):
    if d[0] == 'c': return '%d' % d[1]
    if d[0] == 's': return repr(bytes(d[1]).decode('utf-8', 'replace'))[:40]
    if d[0] == 'g': return d[1] + ('+%d' % d[2] if d[2] else '')
    if d[0] == '+': return '+0x%x' % d[1]
    return str(d)

def _fmt_src(d):
    k = d[0]
    if k in ('c', 's', 'g'): return _fmt_desc(d)
    if k == 'in': return 'argument %s' % (d[1] if isinstance(d[1], str) else 'r%d' % d[1])
    if k == 'call': return d[1] + '()' + (' high word' if d[2] == 1 else '')
    if k == 'ld':
        w = d[1]
        if w[0] == 'gw': return '[%s]' % ('global' if len(w) == 1 else _fmt_desc(('g',) + w[1:]))
        return '[%s]' % ('stack' if w[0] == 'stk' else ('?' if w[0] == '?' else (('+0x%x' % w[1] if w[1] >= 0 else '-0x%x' % -w[1]) if w[0] == '+' else _fmt_desc(w))))
    if k == 'off': return '%s%+d' % (_fmt_src(d[1]), d[2])
    if k == 'flt': return _fmt_item('flt', d[1])
    if k == '&' and len(d) == 2: return '&local (arg%d of %s)' % (d[1][2], _fmt_key(d[1][:2]))      # which local: the one that is this other argument too
    return {'op': 'computed', 'junk': 'not set', '&': '&local'}.get(k, '?')

def top_grade(d):
    g = [GRADE[k] for k in d]
    return min(g) if g else None

def lint_obj(orig, obj, names=None, all_funcs=False, linepos=None, peers=None, same=False):
    """Original ELF against a rebuilt .o (or linked file): semantic differences per function.
    -> [dict(name, oname, grade (fcmp grade), top (A/B/C/None), diff={category: (original only, rebuilt only)}, notes)]  (default: only functions whose bytes differ)
    With same=True each row also lists the constant call arguments both sides pass (same_args, as text)."""
    O = fcmp.load(orig); R = fcmp.load(obj); res = fcmp.compare_obj(orig, obj); out = []
    nr = set(); sig = {}                                 # calls that do not return, as the original and the rebuilt objects of THIS lint show them (scanned once per file - per what it holds: an object rewritten at its path is scanned again); not those of the files linted before
    for p_ in [orig] + sorted(set(peers or []) | {obj}):
        sig[p_] = _file_sig(p_); k_ = (O.path, p_, sig[p_])
        if k_ not in _NRSCAN:
            if len(_NRSCAN) > 400: _NRSCAN.clear()
            _NRSCAN[k_] = frozenset(noret_scan(O if p_ == orig else (R if p_ == obj else fcmp.load(p_)), L=O))
        nr |= _NRSCAN[k_]
    nr = _NORET[id(O)] = frozenset(nr); _NORET_AT[id(O)] = O.path
    _under(O, O, nr); _under(R, O, nr)
    rows = [x for x in res['funcs'] if x['grade'] in ('match', 'align', 'diff') and not x.get('foreign')]
    oidx = {}
    for x in rows:
        c = [i for i in O.funcs.get(x['oname'], ()) if (O.syms[i][2] & ~1) == x['oaddr']]
        if c: oidx[x['name']] = c[0]
    if linepos is None: linepos = line_positions(O, sorted(set(oidx.values())))
    want = set(names) if names else None
    reg = registry(O, sorted(set(peers or []) | {obj}), sig)
    for X_ in {id(v[0]): v[0] for v in reg.values()}.values(): _under(X_, O, nr)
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
    out.append('  asrc   %s' % ', '.join(sorted(_fmt_item('asrc', x) for x in F.asrc)))               # value sources: every argument word looked at, per call site
    out.append('  aloc   %s' % ', '.join(sorted('%s arg%d=&[%s]' % (_fmt_key((x[0], x[1])), x[2], '?' if x[3] is None else 'entry sp%+d' % x[3][0]) for x in F.aloc)))     # which local (its position in this frame)
    out.append('  rsrc   %s   written last before a return: %s' % (', '.join(sorted(_fmt_item('rsrc', x) for x in F.rsrc)), {k: sorted(map(str, v)) for k, v in sorted(F.rk.items())}))
    out.append('  call   %s' % dict(F.call)); return '\n'.join(out)

# ================================================================ per target (uses the build copy of status - the source tree is read only)
def _stale(t):
    """Does the status build copy differ from the current sources (True when the sources changed or products are missing)."""
    from . import status
    return not os.path.isdir(status.root_of(t)) or not status.objs_of(t) or status.stale(t) is not None

def target_objs(name, build=None, log=print):
    """Target (status name) -> (path of the original, [.o], status target). build=None: rebuild only when the copy is stale, True: always, False: never."""
    from . import status
    t = status.BYNAME[name]
    wait = (lambda how: (lambda: log('  %s: waiting for the build copy (%s) ...' % (name, how)))) if log else (lambda how: None)
    if not build:
        # the copy is read under the shared lock, and whether it is stale is checked under it too: commands on one unit run side by side
        # (the exclusive lock is for the rebuild alone - held for the whole check it made every command wait for the one before it)
        status.use_copy(t, on_wait=wait('another command is rebuilding it'))
        if build is False or not _stale(t): return status.EB + '/' + t['prod'][0][0], status.objs_of(t), t
    # stale, or a rebuild was asked for: one process rebuilds (it waits until the readers are done); commands started together wait here
    # in turn and find the copy fresh
    status.use_copy(t, exclusive=True, on_wait=wait('other commands are reading it; it is rebuilt when they are done'))
    if build or _stale(t):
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
