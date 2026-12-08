"""Sign-sensitive instructions of a function, as a multiset - the check behind the `sign` column of `recoder variants`.

A variant that changes the signedness of a declaration (int -> unsigned) can come closer to the original in differing lines and
still be another program: `len < 0` is always false for an unsigned len and the compiler drops the check, two bodies that differed
only in a signed / unsigned conversion become the same and are merged. Such a variant has fewer differing lines because code is
gone, not because the code is that of the original. What tells the two apart is the instructions whose meaning depends on the sign:

  cc.s / cc.u / cc.n    an instruction under a signed condition (lt ge gt le), an unsigned one (hi ls hs lo), the sign bit (mi pl) -
                        by class and not by code, because the layout of the blocks turns blt into bge and back
  asr / lsr             the two right shifts (as an instruction or as the shift of an operand)
  sxtb sxth / uxtb uxth the extensions (sxtab and the like count as the extension they contain)
  ldrsb ldrsh / ldrb ldrh   the narrow loads
  sdiv / udiv, smull smlal / umull umlal
  vcvt.<to>.<from>      the conversions between integers and floating point (vcvt.s32.f64, vcvt.f64.u32, ...)
  call:<name>           calls of the run-time helpers that come in a signed and an unsigned kind (__aeabi_idiv / __aeabi_uidiv,
                        __aeabi_i2d / __aeabi_ui2d, __aeabi_d2iz / __aeabi_d2uiz, __divsi3 / __udivsi3, ...)

`sig(body)` counts them for one function body (fcmp.Body), `dist(a, b)` is the number of instructions by which two such multisets
differ, `state(original, object, picked)` gives both multisets for the functions a comparison has paired (fcmp.difflines picked).
A variant whose multiset moves away from the original's while its diff line count falls is a suspect, not an improvement; one whose
multiset comes closer says that the original does compare / convert the other way. Needs capstone (the package of lint and exec);
without it there is no sign column."""
import re

try:
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM, CS_MODE_THUMB
    from capstone import arm_const as _AC
    HAVE = True
except Exception:                                   # pragma: no cover
    HAVE = False

_MD = {}
def _md(thumb):
    m = _MD.get(thumb)
    if m is None: m = _MD[thumb] = Cs(CS_ARCH_ARM, CS_MODE_THUMB if thumb else CS_MODE_ARM); m.detail = True
    return m

if HAVE:
    _CC = {_AC.ARM_CC_LT: 'cc.s', _AC.ARM_CC_GE: 'cc.s', _AC.ARM_CC_GT: 'cc.s', _AC.ARM_CC_LE: 'cc.s',
           _AC.ARM_CC_HI: 'cc.u', _AC.ARM_CC_LS: 'cc.u', _AC.ARM_CC_HS: 'cc.u', _AC.ARM_CC_LO: 'cc.u',
           _AC.ARM_CC_MI: 'cc.n', _AC.ARM_CC_PL: 'cc.n'}
    _SFT = {_AC.ARM_SFT_ASR: 'asr', _AC.ARM_SFT_ASR_REG: 'asr', _AC.ARM_SFT_LSR: 'lsr', _AC.ARM_SFT_LSR_REG: 'lsr'}
    _CALLS = (_AC.ARM_INS_BL, _AC.ARM_INS_BLX, _AC.ARM_INS_B)

_PLAIN = {'sdiv', 'udiv', 'smull', 'umull', 'smlal', 'umlal', 'ldrsb', 'ldrsh', 'ldrb', 'ldrh', 'asr', 'lsr'}
_EXT = re.compile(r'^([su])xta?([bh])(?:16)?$')
_VCVT = re.compile(r'^vcvtr?[a-z]{0,2}((?:\.[suf]\d+){2})$')
# run-time helpers with a signed and an unsigned kind (EABI names and the libgcc names behind them)
CALL = re.compile(r'^(?:__aeabi_(?:u?idiv(?:mod)?|u?ldivmod|u?[il]2[fd]|[fd]2u?[il]z)|__(?:u?div|u?mod|u?divmod)[sd]i[34]|__float(?:un)?[sd]i[sd]f|__fix(?:uns)?[sd]f[sd]i)$')
_VEN = re.compile(r'^__(.+)_(?:from_thumb|from_arm|veneer)$')
# the libgcc names of the EABI helpers (one function, two names: a linked file may show either)
_ALIAS = {'__divsi3': '__aeabi_idiv', '__udivsi3': '__aeabi_uidiv', '__floatsidf': '__aeabi_i2d', '__floatunsidf': '__aeabi_ui2d', '__floatsisf': '__aeabi_i2f',
          '__floatunsisf': '__aeabi_ui2f', '__fixdfsi': '__aeabi_d2iz', '__fixunsdfsi': '__aeabi_d2uiz', '__fixsfsi': '__aeabi_f2iz', '__fixunssfsi': '__aeabi_f2uiz',
          '__floatdidf': '__aeabi_l2d', '__floatundidf': '__aeabi_ul2d', '__floatdisf': '__aeabi_l2f', '__floatundisf': '__aeabi_ul2f', '__fixdfdi': '__aeabi_d2lz',
          '__fixunsdfdi': '__aeabi_d2ulz', '__fixsfdi': '__aeabi_f2lz', '__fixunssfdi': '__aeabi_f2ulz'}
PAIRS = (('cc.s', 'cc.u'), ('asr', 'lsr'), ('sxtb', 'uxtb'), ('sxth', 'uxth'), ('ldrsb', 'ldrb'), ('ldrsh', 'ldrh'), ('sdiv', 'udiv'), ('smull', 'umull'), ('smlal', 'umlal'))

def _call_name(B, c):
    """Name of the function a branch instruction goes to when it is one of the helpers, else None."""
    off = c.address - B.start; rel = B.rel.get(off); names = ()
    if rel is not None:
        n = B.o.syms[rel[1]][0]; names = (n.split('@')[0],) if n else ()
    elif not B.o.rel:
        t = next((op.imm for op in c.operands if op.type == _AC.ARM_OP_IMM), None)
        if t is not None and not (B.start <= (t & ~1) < B.start + B.size): names = B.o.names_at(None, t & ~1)
    names = sorted({_ALIAS.get(n, n) for n in (_VEN.sub(r'\1', x) for x in names)})        # (a veneer is the function it goes to; the two names of a helper are one)
    return next((n for n in names if CALL.match(n)), None)

def sig(B):
    """fcmp.Body -> {key: count} of its sign-sensitive instructions (the keys of the module text); None without capstone."""
    if not HAVE: return None
    out = {}; it = B.items; i = 0; N = len(it); d = B.d
    def add(k): out[k] = out.get(k, 0) + 1
    while i < N:
        o, n, k, _ = it[i]
        if k not in 'AT': i += 1; continue
        j = i + 1
        while j < N and it[j][2] == k and it[j][0] == it[j - 1][0] + it[j - 1][1]: j += 1
        end = it[j - 1][0] + it[j - 1][1]; pos = o
        while pos < end:                                # (one run of code at a time: the conditions of an IT block reach its instructions)
            last = pos
            for c in _md(k == 'T').disasm(d[pos:end], B.start + pos):
                last = c.address - B.start + c.size; name = c.insn_name() or ''
                if c.id == _AC.ARM_INS_IT: continue
                cc = _CC.get(c.cc)
                if cc: add(cc)
                if name in _PLAIN: add(name)
                else:
                    m = _EXT.match(name)
                    if m: add('%sxt%s' % (m.group(1), m.group(2)))
                    elif name.startswith('vcvt'):
                        m = _VCVT.match(c.mnemonic.split()[0]) or re.search(r'((?:\.[suf]\d+){2})', c.mnemonic)
                        if m: add('vcvt' + m.group(1))
                    elif c.id in _CALLS:
                        n_ = _call_name(B, c)
                        if n_: add('call:' + n_)
                if name not in ('asr', 'lsr'):
                    for op in c.operands:
                        s = _SFT.get(op.shift.type) if op.shift.type else None
                        if s: add(s)
            pos = last if last > pos else pos + (4 if k == 'A' else 2)       # an instruction that does not decode is skipped
        i = j
    return out

def dist(a, b):
    """Number of instructions by which two multisets differ (None when one of them is not known)."""
    if a is None or b is None: return None
    return sum(abs(a.get(k, 0) - b.get(k, 0)) for k in set(a) | set(b))

def delta(a, b):
    """The keys whose counts differ -> {key: [count in a, count in b]} (sorted by key)."""
    if a is None or b is None: return {}
    return {k: [a.get(k, 0), b.get(k, 0)] for k in sorted(set(a) | set(b)) if a.get(k, 0) != b.get(k, 0)}

def state(orig, obj, picked):
    """picked = {function: (symbol index in the original | None, symbol index in the object | None)} (fcmp.difflines) ->
    {function: [multiset of the original | None, multiset of the object | None]}; None without capstone."""
    if not HAVE: return None
    from . import fcmp
    O = fcmp.load(orig); R = fcmp.load(obj); out = {}
    for fn, (oi, ri) in picked.items():
        try: out[fn] = [sig(O.body(oi)) if oi is not None else None, sig(R.body(ri)) if ri is not None else None]
        except Exception: out[fn] = [None, None]
    return out

def hint(o, r):
    """What the difference between the original's multiset o and the rebuild's r suggests, as a short text, or ''. A pair that
    moved by the same count in opposite directions is the signature of a declaration with the other signedness."""
    if not o or r is None: return ''
    out = []
    for s, u in PAIRS:
        ds = r.get(s, 0) - o.get(s, 0); du = r.get(u, 0) - o.get(u, 0)
        if ds > 0 and du < 0: out.append('the original has %d more %s and %d fewer %s: something signed here is unsigned there' % (-du, u, ds, s))
        elif ds < 0 and du > 0: out.append('the original has %d more %s and %d fewer %s: something unsigned here is signed there' % (-ds, s, du, u))
    return '; '.join(out)
