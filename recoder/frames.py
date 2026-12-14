"""Stack frame of a function, original against rebuild - the `frame` and `slots` figures of `recoder variants` and `recoder cmp --frames`.

Two builds of one function can differ in nothing but where the locals live: the frame is larger or smaller (one temporary more, a
spill slot more), or it has the same size and the variables stand in another order in it (the compiler lays the slots out by the
order and the sizes of the declarations and temporaries it meets). Every instruction that touches a local then differs in its
offset, the diff line count is large and says nothing about the cause. This module reads, per function:

  frame   the bytes the prologue takes from sp for locals: the `sub sp, sp, #N` of the prologue (two of them for a frame no single
          immediate holds; a `sub sp, sp, rX` whose rX was loaded from the literal pool just before)
  push    the bytes pushed in front of it (push / stmdb sp! / `str lr, [sp, #-4]!` / vpush); a `sub sp` in front of the pushes is
          the area for the argument registers (a variadic function, a structure passed by value) and counts for neither
  slots   the sp offsets the body uses: a memory operand `[sp, #N]` and an address `add rX, sp, #N`

and compares the slots through an alignment of the two instruction sequences: the instructions are paired by their shape
(mnemonic, condition, kinds of the operands - registers and sp offsets left out, a call by its target), and every pair that uses a
slot on both sides says `the original's sp+X is the rebuild's sp+Y`. A slot of the original counts as differing when most of its
pairs name another offset - another one than its own and, where the frames differ by D bytes, than its own + D (a slot that only
moved with the frame). `slots N/M`: N of the M slots of the original that were paired differ.

Reading: `frame` differs - the rebuild has a local or temporary more or fewer (the difference is its size; 4 or 8 bytes: a spill
slot or an alignment). `frame` the same and `slots` large - the same locals in another order: the order of declarations, of the
case bodies of a switch (each body brings its temporaries), of the branches of an if. The pairing is by position in the code, so a
function with many bodies of one shape pairs some of them crosswise - the figure is a measure to compare variants by, not a count of
variables. Needs capstone; without it there are no figures."""
import collections, difflib

try:
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM, CS_MODE_THUMB
    from capstone import arm_const as _AC
    HAVE = True
except Exception:                                   # pragma: no cover
    HAVE = False

PAIRS = 12              # slot pairs a result names
BIG = 36_000_000        # product of the two instruction counts beyond which the alignment drops the commonest shapes (difflib autojunk)

_MD = {}
def _md(thumb):
    m = _MD.get(thumb)
    if m is None: m = _MD[thumb] = Cs(CS_ARCH_ARM, CS_MODE_THUMB if thumb else CS_MODE_ARM); m.detail = True
    return m

def read(B, L=None):
    """fcmp.Body -> dict(frame = bytes of the `sub sp` of the prologue (0: none; None: a form that is not read), push = bytes pushed
    in front, args = bytes of a `sub sp` in front of the pushes (the area the argument registers of a variadic function or of a
    structure passed by value are stored to), ins = [(offset, shape key, slot | None)]); None without capstone. L: the linked file of the pair
    (call targets are named as fcmp names them, so that both sides give the same key)."""
    if not HAVE: return None
    from . import fcmp
    SP = _AC.ARM_REG_SP; REG, IMM, MEM = _AC.ARM_OP_REG, _AC.ARM_OP_IMM, _AC.ARM_OP_MEM
    out = []; frame = 0; push = 0; args = 0; d = B.d; seen_sub = False; run = False; pro = True; first = None; head = False
    for i, (o, n, k, _) in enumerate(B.items):
        if k not in 'AT' or i in B.pad: continue
        if first is None: first = i
        c = next(iter(_md(k == 'T').disasm(bytes(d[o:o + n]), B.start + o, 1)), None)
        if c is None: out.append((o, ('?',), None)); run = False; continue
        ops = c.operands; cid = c.id; slot = None; nm = c.insn_name() or ''
        # ---- the prologue: what is pushed, and the `sub sp` behind it
        if (cid in (_AC.ARM_INS_PUSH, _AC.ARM_INS_VPUSH)) and head and run:      # `sub sp, #16 ; push {...}` at the very start: the first is the argument area
            args += frame or 0; frame = 0; seen_sub = False; pro = True; head = False
        if cid == _AC.ARM_INS_PUSH:
            if pro: push += 4 * len(ops)
            out.append((o, ('push',), None)); run = False; continue
        if cid == _AC.ARM_INS_VPUSH:
            if pro: push += sum(8 if _AC.ARM_REG_D0 <= x.reg <= _AC.ARM_REG_D31 else 4 for x in ops if x.type == REG)
            out.append((o, ('vpush',), None)); run = False; continue
        if nm == 'str' and c.writeback and len(ops) == 2 and ops[1].type == MEM and ops[1].mem.base == SP and ops[1].mem.disp == -4:
            if pro: push += 4
            out.append((o, ('push',), None)); run = False; continue
        if nm in ('sub', 'subw') and ops and ops[0].type == REG and ops[0].reg == SP and (len(ops) == 2 or (ops[1].type == REG and ops[1].reg == SP)):
            v = None
            if ops[-1].type == IMM: v = ops[-1].imm
            elif ops[-1].type == REG and i > 0:                     # `ldr ip, =N ; sub sp, sp, ip`
                p = B.pc.get(i - 1)
                if p and p[0] == 'ld' and p[2] is not None and p[2] not in B.rel and 0 <= p[2] <= len(d) - 4: v = int.from_bytes(bytes(d[p[2]:p[2] + 4]), 'little')
            if not seen_sub or run:
                frame = None if (v is None or frame is None) else frame + v
                if not seen_sub: head = i == first
                seen_sub = True; run = True; pro = False
            out.append((o, ('subsp',), None)); continue
        run = False
        if seen_sub or nm in ('bl', 'blx'): pro = False      # (what is pushed behind the prologue - an argument of a call - is no part of it)
        # ---- the shape of the instruction and the slot it uses
        p = B.pc.get(i)
        if p is not None:                                    # pc-relative: a branch (a call by its target), a literal load, an address
            try: key = ('pc',) + tuple(fcmp._skey(B, i, L) if p[0] == 'br' else (p[0],))
            except Exception: key = ('pc', p[0])
            out.append((o, key, None)); continue
        hassp = any((x.type == REG and x.reg == SP) or (x.type == MEM and x.mem.base == SP) for x in ops); sh = []
        for x in ops:
            if x.type == REG: sh.append('sp' if x.reg == SP else 'r')
            elif x.type == IMM: sh.append('i' if hassp else x.imm)
            elif x.type == MEM:
                if x.mem.base == SP:
                    sh.append(('m', 'sp', bool(x.mem.index)))
                    if not x.mem.index and not c.writeback: slot = x.mem.disp
                else: sh.append(('m', 'r', bool(x.mem.index), x.mem.disp))
            else: sh.append('x')
        if nm in ('add', 'addw', 'adds') and len(ops) == 3 and ops[0].type == REG and ops[0].reg != SP and ops[1].type == REG and ops[1].reg == SP and ops[2].type == IMM: slot = ops[2].imm
        elif nm in ('add', 'adds') and len(ops) == 2 and ops[0].type == REG and ops[0].reg != SP and ops[1].type == REG and ops[1].reg == SP: slot = 0
        elif nm == 'mov' and len(ops) == 2 and ops[0].type == REG and ops[0].reg != SP and ops[1].type == REG and ops[1].reg == SP: slot = 0
        out.append((o, (nm.split('.')[0], c.cc if k == 'A' else 0, tuple(sh)), slot))
    return dict(frame=frame, push=push, args=args, ins=out)

def compare(a, b):
    """Two read() results (original, rebuild) -> dict(frame = [original, rebuild], push = [original, rebuild],
    slots = slots of the original that pair with another offset in the rebuild, of = slots of the original that were paired,
    pairs = [[offset in the original, offset in the rebuild, pairs that say so, pairs of that slot] ...] for the slots that differ
    (the first PAIRS, the most often used first), unpaired = [slots only the original uses, slots only the rebuild uses] - by
    offset, as far as no pair names them)."""
    ka = [x[1] for x in a['ins']]; kb = [x[1] for x in b['ins']]
    sm = difflib.SequenceMatcher(None, ka, kb, autojunk=len(ka) * len(kb) > BIG)
    by = collections.defaultdict(collections.Counter); ua = set(); ub = set()
    for i, j, n in sm.get_matching_blocks():
        for q in range(n):
            x, y = a['ins'][i + q][2], b['ins'][j + q][2]
            if x is not None and y is not None: by[x][y] += 1; ua.add(x); ub.add(y)
    fa, fb = a['frame'] or 0, b['frame'] or 0; dl = fb - fa; bad = []
    for x in sorted(by):
        c = by[x]; top = max(c.values()); best = [y for y in c if c[y] == top]
        if x in best or (dl and x + dl in best): continue
        bad.append([x, sorted(best)[0], top, sum(c.values())])
    bad.sort(key=lambda r: (-r[3], r[0]))
    sa = {x[2] for x in a['ins'] if x[2] is not None}; sb = {x[2] for x in b['ins'] if x[2] is not None}
    return dict(frame=[a['frame'], b['frame']], push=[a['push'], b['push']], slots=len(bad), of=len(by), pairs=bad[:PAIRS],
                unpaired=[len(sa - ua), len(sb - ub)])

def of_bodies(A, B):
    """Two fcmp.Body (original, rebuild) -> compare(...) | None (no capstone, or a body that cannot be read)."""
    if not HAVE: return None
    L = A.o if not A.o.rel else (B.o if not B.o.rel else None)
    try: return compare(read(A, L), read(B, L))
    except Exception: return None

def state(orig, obj, picked):
    """picked = {function: (symbol index in the original | None, symbol index in the object | None)} (fcmp.difflines) ->
    {function: compare(...) | None}; None without capstone."""
    if not HAVE: return None
    from . import fcmp
    O = fcmp.load(orig); R = fcmp.load(obj); out = {}
    for fn, (oi, ri) in picked.items():
        out[fn] = of_bodies(O.body(oi), R.body(ri)) if (oi is not None and ri is not None) else None
    return out

def brief(f, base=None):
    """One compare() result as the words of a table cell: `frame 444/404` (original / rebuild; one figure when they agree),
    ` push 36/32` when what is pushed differs, ` slots 5/40` when slots differ. base: the result of the baseline of a variant -
    a figure the variant changes is shown as `404→412`."""
    if not f: return ''
    fo, fr = f['frame']; n = lambda v: '-' if v is None else str(v)
    br = base['frame'][1] if base else fr
    cur = n(fr) if br == fr else '%s→%s' % (n(br), n(fr))
    s = 'frame %s' % (n(fo) if (fo == fr and br == fr) else '%s/%s' % (n(fo), cur))
    if f['push'][0] != f['push'][1]: s += ' push %d/%d' % tuple(f['push'])
    bs = base['slots'] if base else f['slots']
    if f['slots'] or bs: s += ' slots %s/%d' % (str(f['slots']) if bs == f['slots'] else '%d→%d' % (bs, f['slots']), f['of'])
    return s

def lines(f, n=PAIRS):
    """The slots that differ, by name: ['sp+32 → sp+56 (12 of 14 uses)', ...] and what was not paired."""
    if not f: return []
    out = ['sp+%d → sp+%d (%d of %d uses)' % tuple(p) for p in f['pairs'][:n]]
    if f['slots'] > len(f['pairs'][:n]): out.append('... (%d more)' % (f['slots'] - len(f['pairs'][:n])))
    if any(f['unpaired']): out.append('not paired: %d slot(s) only the original uses, %d only the rebuild' % tuple(f['unpaired']))
    return out

def attach(orig, obj, res):
    """Put the frames into a result of fcmp.compare_obj: x['frame'] = compare(...) for every function both sides have and whose
    code differs (a matching function has the frame of the original). -> {function: compare(...)}."""
    from . import fcmp
    out = {}
    if not HAVE: return out
    O = fcmp.load(orig); R = fcmp.load(obj)
    for x in res['funcs']:
        if 'si' not in x or x['grade'] in ('extra', 'missing', 'match') or x.get('foreign') or x.get('oaddr') is None: continue
        osi = next((i for i in (O.funcs.get(x['oname']) or ()) if (O.syms[i][2] & ~1) == x['oaddr']), None)
        if osi is None: continue
        f = of_bodies(O.body(osi), R.body(x['si']))
        if f is not None: x['frame'] = out[x['name']] = f
    return out
