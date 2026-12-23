"""fcmp - the function comparer (one module). Function of the original (linked ELF, .ko) against the function of a rebuilt .o (or linked file).

Grades
  match   equal byte for byte (a relocated place must point to the same target)
  align   instructions, constants and targets are equal; only alignment nops / literal-pool padding / pool position differ (nothing
          to fix in the function itself - the cause is the size of the functions before it)
  diff    the instructions differ
  missing in the CU of the original but not in the rebuild        extra  only in the rebuild (not in the original)
  renum   the code is match/align but only the clone number (.part.N/.constprop.N/.isra.N) differs (shown separately, not counted as match)

Accuracy rules
  * Masking happens only at places that have a relocation in the rebuilt .o. Even there the value of the original is decoded by
    relocation type and the target (symbol name + offset, string content, position inside the function) must be the same -> another
    symbol, another string or another addend is a diff. Words without a relocation are compared as they are (constants such as 0xbff00000).
  * pc-relative branches and literal loads are compared by the item they point to, not by the offset (a branch out of the function by
    the name of its target: the `b foo.part.0` tail-call wrapper).
  * The diff line count d (-d) aligns the two bodies and counts instructions; where a branch inside the function leads is counted
    apart as bt (branch targets that differ through the alignment), and with equal instructions the literal loads that use another
    pool slot as pool. d0 with bt > 0 is another block order, not alignment: only grade align (and d0 bt0) is 'alignment only'.
  * Names are never truncated (overloads stay apart). With several local functions of the same name every candidate is compared and
    the best taken (the STT_FILE group first).
  * A place that could only be masked without confirmation counts as unverified (TLS and the like).
ARM (A32: GCC 4.6 armv6 -fPIC / GCC 4.9 armel / GCC 4.7 kernel) and Thumb-2 (GCC 5 armhf, GCC 4.8) are supported, using the $a/$t/$d mapping symbols.

Usage: python -m recoder.fcmp <original ELF> <rebuilt .o> [function...] [-v] [-d]      (-v: first difference, -d: diff line counts d, branch-target differences bt)
Module: compare_obj(orig, obj) -> dict(funcs=[...], count={...});  difflines(orig, obj, [functions]);  compare_linked(orig, rebuilt)"""
import os, re, sys, struct, bisect, difflib

VERSION = 6            # bump when the judging rules change (part of the cache key of the search)
M32 = 0xffffffff
SHF_WRITE, SHF_ALLOC, SHF_EXEC, SHF_MERGE, SHF_STRINGS = 1, 2, 4, 0x10, 0x20
GRADES = ('match', 'align', 'diff', 'missing', 'extra', 'renum', 'foreign')

_CLONE = re.compile(r'\.(constprop|part|isra|clone|lto_priv)\.\d+')
_VEN = re.compile(r'^__(.+)_(?:from_thumb|from_arm|veneer)$')
def nclone(n): return _CLONE.sub(r'.\1', n)
def norm(n):
    """For name comparison: ignore interworking veneers, clone numbers and static-local numbers (buf.1234)."""
    n = n.split('@')[0]
    m = _VEN.match(n)
    if m: n = m.group(1)
    return re.sub(r'\.\d+$', '.#', nclone(n))

def u16(b, i): return b[i] | (b[i + 1] << 8)
def u32(b, i): return struct.unpack_from('<I', b, i)[0]
def sx(v, bits): return (v ^ (1 << (bits - 1))) - (1 << (bits - 1))

# relocation types (ARM ELF)
R_NONE, R_ABS32, R_REL32, R_THM_CALL, R_GOTOFF, R_BASE_PREL, R_GOT_BREL, R_PLT32, R_CALL, R_JUMP24, R_THM_JUMP24 = 0, 2, 3, 10, 24, 25, 26, 27, 28, 29, 30
R_TARGET1, R_V4BX, R_MOVW, R_MOVT, R_THM_MOVW, R_THM_MOVT, R_THM_JUMP19, R_GOT_PREL, R_THM_JUMP11, R_THM_JUMP8 = 38, 40, 43, 44, 47, 48, 51, 96, 102, 103
BRANCH_A = (R_PLT32, R_CALL, R_JUMP24); BRANCH_T = (R_THM_CALL, R_THM_JUMP24, R_THM_JUMP19, R_THM_JUMP11, R_THM_JUMP8)
MOVS = (R_MOVW, R_MOVT, R_THM_MOVW, R_THM_MOVT)

# ================================================================ one ELF
class Zeros:
    """The contents of a section without bytes in the file (SHT_NOBITS: .bss) - zeros that are made only for the piece that is read.
    A .bss of a gigabyte (a static frame buffer) is not a gigabyte of memory per loaded object."""
    __slots__ = ('n',)
    def __init__(self, n): self.n = n
    def __len__(self): return self.n
    def __getitem__(self, k):
        if isinstance(k, slice): return bytes(len(range(*k.indices(self.n))))
        if not -self.n <= k < self.n: raise IndexError(k)
        return 0
    def __bytes__(self): return bytes(self.n)

class Obj:
    def __init__(self, path):
        from elftools.elf.elffile import ELFFile
        from elftools.elf.relocation import RelocationSection
        self.path = path; self.e = e = ELFFile(open(path, 'rb'))
        self.rel = e['e_type'] == 'ET_REL'
        self.secs = list(e.iter_sections()); self._d = {}
        self.syms = []; self.funcs = {}; self.nfuncs = {}; self.at = {}; self._sized = {}; self._szsorted = {}
        self._maps = {}; self.file_of = {}; self.byname = {}; self._size = {}
        st = e.get_section_by_name('.symtab')
        cur = None
        if st is not None:
            for i, s in enumerate(st.iter_symbols()):
                inf = s['st_info']; t = inf['type']; sh = s['st_shndx']; v = s['st_value']; n = s.name
                self.syms.append((n, sh, v, s['st_size'], t, inf['bind']))
                if t == 'STT_FILE': cur = n; continue
                if inf['bind'] == 'STB_LOCAL': self.file_of[i] = cur
                if sh == 'SHN_UNDEF' or t == 'STT_SECTION' or not n: continue
                k = sh if self.rel else None
                if k is None and isinstance(sh, int) and not (self.secs[sh]['sh_flags'] & SHF_ALLOC): continue   # $d of .debug_* and the like (the value is not an address)
                if n[0] == '$' and n[:2] in ('$a', '$t', '$d') and (len(n) == 2 or n[2] == '.'):
                    self._maps.setdefault(k, []).append((v, n[1])); continue
                if n.startswith('.L'): continue                      # local labels (.LC0, .LANCHOR0): handled by position only
                if sh == 'SHN_ABS': self.byname.setdefault(n, []).append(v); continue
                isf = t in ('STT_FUNC', 'STT_GNU_IFUNC', 'STT_LOOS')
                a = v & ~1 if isf else v
                if '@' in n: n = n.split('@')[0]                     # stderr@@GLIBC_2.4 → stderr
                if s['st_size']: self._size[(k, a)] = max(self._size.get((k, a), 0), s['st_size'])
                self.at.setdefault((k, a), []).append(n)
                self.byname.setdefault(n, []).append(a)
                if s['st_size'] and t in ('STT_FUNC', 'STT_OBJECT', 'STT_TLS'):
                    self._sized.setdefault(k, []).append((a, s['st_size'], n))
                if t == 'STT_FUNC':
                    self.funcs.setdefault(n, []).append(i); self.nfuncs.setdefault(nclone(n), []).append(i)
        for k in self._maps: self._maps[k].sort()
        self._mk = {k: [a for a, _ in v] for k, v in self._maps.items()}
        self.relocs = {}                      # (REL) shndx → {offset: (type, symidx, addend|None)}
        self.dynrel = {}                      # (linked file) address -> (type, symbol name)
        for s in self.secs:
            if not isinstance(s, RelocationSection): continue
            if self.rel:
                d = self.relocs.setdefault(s['sh_info'], {})
                for r in s.iter_relocations():
                    t = r['r_info_type']
                    if t in (R_NONE, R_V4BX): continue
                    d[r['r_offset']] = (t, r['r_info_sym'], r.entry.get('r_addend'))
            else:
                symt = e.get_section(s['sh_link']) if s['sh_link'] else None
                for r in s.iter_relocations():
                    nm = symt.get_symbol(r['r_info_sym']).name if (symt is not None and r['r_info_sym']) else ''
                    self.dynrel[r['r_offset']] = (r['r_info_type'], nm)
        self.lsecs = sorted((s['sh_addr'], s['sh_addr'] + s['sh_size'], i) for i, s in enumerate(self.secs)
                            if (s['sh_flags'] & SHF_ALLOC) and s['sh_size'] and not self.rel)
        self._lk = [a for a, _, _ in self.lsecs]
        self.plt = [(s['sh_addr'], s['sh_addr'] + s['sh_size']) for s in self.secs if s.name in ('.plt', '.iplt')] if not self.rel else []
        g = self.byname.get('_GLOBAL_OFFSET_TABLE_')
        self.got = g[0] if g else next((s['sh_addr'] for s in self.secs if s.name in ('.got.plt', '.got')), None)
        self._body = {}; self._cu = None; self._norm = None; self._relk = {}; self._szk = {}; self._neark = {}; self._fa = None

    def relkeys(self, sec):
        k = self._relk.get(sec)
        if k is None: k = self._relk[sec] = sorted(self.relocs[sec])
        return k
    # ---- reading
    def sdata(self, i):
        if i not in self._d:
            s = self.secs[i]; self._d[i] = Zeros(s['sh_size']) if s['sh_type'] == 'SHT_NOBITS' else s.data()
        return self._d[i]
    def secidx(self, addr):
        k = bisect.bisect_right(self._lk, addr) - 1
        while k >= 0:
            a, b, i = self.lsecs[k]
            if a <= addr < b: return i
            if addr - a > 0x4000000: break
            k -= 1
        return None
    def read(self, sec, addr, n):
        if sec is None:
            i = self.secidx(addr)
            if i is None: return b''
            return self.sdata(i)[addr - self.secs[i]['sh_addr']:addr - self.secs[i]['sh_addr'] + n]
        return self.sdata(sec)[addr:addr + n]
    def in_image(self, addr): return self.secidx(addr) is not None
    def kind(self, sec, addr=None):
        i = self.secidx(addr) if sec is None else sec
        if i is None: return None
        s = self.secs[i]; f = s['sh_flags']
        if f & SHF_EXEC: return 'text'
        if s['sh_type'] == 'SHT_NOBITS': return 'bss'
        return 'data' if f & SHF_WRITE else 'ro'
    def reloc_in(self, sec, addr, n):
        if not self.rel or sec not in self.relocs: return False
        K = self.relkeys(sec); k = bisect.bisect_left(K, addr)
        return k < len(K) and K[k] < addr + n
    def cstr(self, sec, addr, ent=1):
        i = self.secidx(addr) if sec is None else sec
        if i is None: return None
        d = self.sdata(i); o = addr - (self.secs[i]['sh_addr'] if sec is None else 0); z = b'\0' * ent; e = o
        while e + ent <= len(d) and d[e:e + ent] != z: e += ent
        return d[o:e]

    # ---- symbols
    def names_at(self, sec, addr):
        r = self.at.get((sec, addr))
        if r: return r
        if sec is None and self.plt:
            n = self.plt_name(addr)
            if n: return n
        return ()
    def containing(self, sec, addr):
        """Sized symbol that contains addr -> (names, offset) or None."""
        L = self._szsorted.get(sec)
        if L is None:
            L = self._szsorted[sec] = sorted(self._sized.get(sec, ())); self._szk[sec] = [x[0] for x in L]
        K = self._szk[sec]; k = bisect.bisect_right(K, addr) - 1; n = 0
        while k >= 0 and n < 8:
            a, sz, nm = L[k]
            if a <= addr < a + sz: return [x[2] for x in L[max(0, k - 4):k + 5] if x[0] == a], addr - a
            k -= 1; n += 1
        return None
    def nearest(self, sec, addr):
        """Nearest symbol at or below addr -> (names, offset) or None."""
        K = self._neark.get(sec)
        if K is None: K = self._neark[sec] = sorted(a for (s_, a) in self.at if s_ == sec)
        k = bisect.bisect_right(K, addr) - 1
        if k < 0: return None
        return self.at[(sec, K[k])], addr - K[k]
    def norm_addrs(self, name):
        if self._norm is None:
            self._norm = {}
            for n, v in self.byname.items(): self._norm.setdefault(norm(n), []).extend(v)
        return self._norm.get(norm(name), ())
    def state(self, sec, addr, default='a'):
        K = self._mk.get(sec)
        if not K: return default
        k = bisect.bisect_right(K, addr) - 1
        return self._maps[sec][k][1] if k >= 0 else default
    def mapstates(self, sec, start, size, default):
        """[(offset from the function start, state)] - the first entry has offset 0."""
        out = [(0, self.state(sec, start, default))]; K = self._mk.get(sec)
        if K:
            k = bisect.bisect_right(K, start)
            while k < len(K) and K[k] < start + size:
                s = self._maps[sec][k][1]
                if s != out[-1][1]: out.append((K[k] - start, s))
                k += 1
        return out

    # ---- PLT / GOT (linked file)
    def plt_name(self, addr):
        if not any(a <= addr < b for a, b in self.plt): return None
        d = self.read(None, addr, 16)
        if len(d) >= 4 and u16(d, 0) == 0x4778: addr += 4; d = d[4:]          # Thumb entry stub (bx pc; nop)
        if len(d) < 12: return None
        w = [u32(d, 0), u32(d, 4), u32(d, 8)]
        def ror(x): r = ((x >> 8) & 0xf) * 2; v = x & 0xff; return ((v >> r) | (v << (32 - r))) & M32 if r else v
        if (w[0] & 0xfffff000) != 0xe28fc000 or (w[1] & 0xfffff000) != 0xe28cc000 or (w[2] & 0xfffff000) != 0xe5bcf000: return None
        slot = (addr + 8 + ror(w[0]) + ror(w[1]) + (w[2] & 0xfff)) & M32
        return self.slot_names(slot)
    def slot_names(self, slot):
        """GOT slot -> names of the symbol the slot refers to (name of the dynamic relocation, else the symbol at the address in the slot)."""
        r = self.dynrel.get(slot)
        if r and r[1]: return [r[1]]
        d = self.read(None, slot, 4)
        if len(d) < 4: return ()
        c = u32(d, 0)
        return list(self.at.get((None, c), ())) + list(self.at.get((None, c & ~1), ())) if c & 1 else self.at.get((None, c), ())

    # ---- function bodies
    def body(self, si):
        b = self._body.get(si)
        if b is None:
            n, sh, v, sz, t, bd = self.syms[si]
            b = self._body[si] = Body(self, sh if self.rel else None, v & ~1, sz, bool(v & 1), n)
        return b
    def func_addrs(self):
        if self._fa is None: self._fa = sorted({v & ~1 for n, sh, v, sz, t, bd in self.syms if t == 'STT_FUNC' and sh != 'SHN_UNDEF' and sz})
        return self._fa
    def func_syms(self):
        """Defined FUNC symbols [(name, symbol index)] (size 0 excluded)."""
        return [(n, i) for i, (n, sh, v, sz, t, bd) in enumerate(self.syms) if t == 'STT_FUNC' and sh != 'SHN_UNDEF' and sz]
    def cuname(self):
        for n, sh, v, sz, t, bd in self.syms:
            if t == 'STT_FILE' and n: return os.path.basename(n)
        return None
    def cu_funcs(self):
        """(linked file) CU file name -> set of function symbols. From DWARF .debug_aranges, else the STT_FILE groups (local functions only)."""
        if self._cu is not None: return self._cu
        r = {}; self._cu_dwarf = False
        try:
            dw = self.e.get_dwarf_info() if self.e.has_dwarf_info() else None
            ar = dw.get_aranges() if dw else None
        except Exception: ar = None
        if ar is not None:
            names = {}
            for cu in dw.iter_CUs():
                n = cu.get_top_DIE().attributes.get('DW_AT_name')
                if n: names[cu.cu_offset] = os.path.basename(n.value.decode(errors='replace').replace('\\', '/'))
            for i, (n, sh, v, sz, t, bd) in enumerate(self.syms):
                if t != 'STT_FUNC' or not sz or sh == 'SHN_UNDEF': continue
                off = ar.cu_offset_at_addr(v & ~1)
                if off in names: r.setdefault(names[off], set()).add(n)
            self._cu_dwarf = bool(r)
        if not r:
            for i, f in self.file_of.items():
                n, sh, v, sz, t, bd = self.syms[i]
                if f and t == 'STT_FUNC' and sz: r.setdefault(os.path.basename(f), set()).add(n)
        self._cu = r; return r

_OBJ = {}
def load(path):
    # (the process is part of the key: an object loaded before a fork holds an open file whose position the parent and all its
    # worker processes would share - each process reads the file through a handle of its own)
    st = os.stat(path); k = (os.path.abspath(path), st.st_mtime_ns, st.st_size, os.getpid())
    if k not in _OBJ:
        if len(_OBJ) > 24: _OBJ.clear()
        _OBJ[k] = Obj(path)
    return _OBJ[k]

def forget(path):
    """Drop a loaded file from the cache of load (an object of a work copy that is about to be removed: a worker that compiles
    hundreds of candidates would keep the last 25 of them, each with its sections read)."""
    p = os.path.abspath(path)
    for k in [k for k in _OBJ if k[0] == p]: del _OBJ[k]

# ================================================================ instruction decoding (only what is needed: length, pc-relative, nop)
def arm_info(w, off):
    """-> (kind, key, target offset, load width) | None.  kind: br (branch) ld (pc-relative load) adr"""
    if (w & 0x0e000000) == 0x0a000000:
        t = off + 8 + (sx(w & 0xffffff, 24) << 2)
        if (w >> 28) == 0xf: return ('br', ('call',), t + ((w >> 23) & 2), 0)
        return ('br', ('call',) if (w >> 24) == 0xeb else (w >> 24,), t, 0)
    if (w & 0x0f2f0000) == 0x050f0000:
        return ('ld', (w & ~0x00800fff,), off + 8 + ((w & 0xfff) if w & 0x800000 else -(w & 0xfff)), 1 if w & 0x400000 else 4)
    if (w & 0x0f3f0e00) == 0x0d1f0a00:
        i = (w & 0xff) * 4
        return ('ld', (w & ~0x008000ff,), off + 8 + (i if w & 0x800000 else -i), 8 if w & 0x100 else 4)
    if (w & 0x0fef0000) in (0x028f0000, 0x024f0000):
        r = ((w >> 8) & 0xf) * 2; v = w & 0xff; v = ((v >> r) | (v << (32 - r))) & M32 if r else v
        return ('adr', (w & 0xf00ff000,), off + 8 + (v if (w & 0x00800000) else -v), 0)
    if (w & 0x0f6f0090) == 0x014f0090:
        i = ((w >> 4) & 0xf0) | (w & 0xf)
        return ('ld', (w & ~0x00800f0f,), off + 8 + (i if w & 0x800000 else -i), 8 if (w & 0x001000f0) == 0xd0 else 2)
    return None

def thumb_info(d, off, n, start):
    hw = u16(d, off); al = ((start + off + 4) & ~3) - start
    if n == 2:
        if (hw & 0xf000) == 0xd000 and ((hw >> 8) & 0xf) < 0xe: return ('br', (hw & 0xff00,), off + 4 + (sx(hw & 0xff, 8) << 1), 0)
        if (hw & 0xf800) == 0xe000: return ('br', (0xe000,), off + 4 + (sx(hw & 0x7ff, 11) << 1), 0)
        if (hw & 0xf500) == 0xb100: return ('br', (hw & 0xfd07,), off + 4 + (((((hw >> 9) & 1) << 5) | ((hw >> 3) & 0x1f)) << 1), 0)
        if (hw & 0xf800) == 0x4800: return ('ld', (hw & 0xff00,), al + (hw & 0xff) * 4, 4)
        if (hw & 0xf800) == 0xa000: return ('adr', (hw & 0xff00,), al + (hw & 0xff) * 4, 0)
        return None
    h2 = u16(d, off + 2)
    if (hw & 0xf800) == 0xf000 and (h2 & 0x8000):
        k = h2 & 0xd000; S = (hw >> 10) & 1; J1 = (h2 >> 13) & 1; J2 = (h2 >> 11) & 1
        if k in (0xd000, 0xc000, 0x9000):
            imm = sx((S << 24) | ((1 - (J1 ^ S)) << 23) | ((1 - (J2 ^ S)) << 22) | ((hw & 0x3ff) << 12) | ((h2 & 0x7ff) << 1), 25)
            if k == 0xc000: return ('br', ('call',), al + imm, 0)
            return ('br', ('call',) if k == 0xd000 else (0x9000,), off + 4 + imm, 0)
        if k == 0x8000 and ((hw >> 6) & 0xf) < 0xe:
            imm = sx((S << 20) | (J2 << 19) | (J1 << 18) | ((hw & 0x3f) << 12) | ((h2 & 0x7ff) << 1), 21)
            return ('br', (0x8000, (hw >> 6) & 0xf), off + 4 + imm, 0)
        return None
    if (hw & 0xfbff) in (0xf20f, 0xf2af) and not (h2 & 0x8000):
        i = (((hw >> 10) & 1) << 11) | (((h2 >> 12) & 7) << 8) | (h2 & 0xff)
        return ('adr', ('w', h2 & 0x0f00), al + (i if (hw & 0xfbff) == 0xf20f else -i), 0)
    if (hw & 0xfe1f) == 0xf81f:
        i = h2 & 0xfff
        return ('ld', (hw & ~0x80, h2 & 0xf000), al + (i if hw & 0x80 else -i), (1, 2, 4, 4)[(hw >> 5) & 3])
    if (hw & 0xff7f) == 0xe95f:
        i = (h2 & 0xff) * 4
        return ('ld', (hw & ~0x80, h2 & 0xff00), al + (i if hw & 0x80 else -i), 8)
    if (hw & 0xff3f) == 0xed1f and (h2 & 0x0e00) == 0x0a00:
        i = (h2 & 0xff) * 4
        return ('ld', (hw & ~0x80, h2 & 0xff00), al + (i if hw & 0x80 else -i), 8 if h2 & 0x100 else 4)
    if hw == 0xe8df and (h2 & 0xffe0) == 0xf000: return ('tb', (h2,), None, 0)
    return None

NOP_A = (0xe1a00000, 0xe320f000); NOP_T = (0xbf00, 0x46c0); NOP_TW = 0xf3af8000

class Body:
    """One function split into items (instruction A/T, data D, jump table J). items[i] = (offset, size, kind, aux)."""
    def __init__(self, obj, sec, start, size, thumb, name):
        self.o = obj; self.sec = sec; self.start = start; self.size = size; self.name = name; self.thumb = thumb
        self.d = d = obj.read(sec, start, size)
        if len(d) < size: self.size = size = len(d)
        self.rel = {}
        if obj.rel and sec in obj.relocs:
            R = obj.relocs[sec]; K = obj.relkeys(sec)
            for x in range(bisect.bisect_left(K, start), bisect.bisect_left(K, start + size)): self.rel[K[x] - start] = R[K[x]]
        st = obj.mapstates(sec, start, size, 't' if thumb else 'a')
        def split(cut):
            """The items of the body. cut = {offset of a tbb / tbh table: where it ends} - without an entry a table runs to the
            end of its data stretch."""
            it = []; tb = None
            for k, (o, s) in enumerate(st):
                end = st[k + 1][0] if k + 1 < len(st) else size
                if s == 'd':
                    if tb:
                        te = min(end, cut.get(o, end))
                        while o + tb[0] <= te: it.append((o, tb[0], 'J', tb[1])); o += tb[0]
                        if te < end:                                 # what follows the table in the same data stretch: padding up to the next word, then the words of a literal pool
                            while o < end and (start + o) % 4:
                                n = 1 if (start + o) % 2 or end - o < 2 else 2
                                it.append((o, n, 'D', None)); o += n
                    tb = None
                    while o < end:
                        n = 4 if end - o >= 4 else (2 if end - o >= 2 else 1)
                        it.append((o, n, 'D', None)); o += n
                elif s == 'a':
                    tb = None
                    while o + 4 <= end: it.append((o, 4, 'A', None)); o += 4
                    while o < end: it.append((o, 1, 'D', None)); o += 1
                else:
                    while o + 2 <= end:
                        hw = u16(d, o); n = 4 if (hw >> 11) in (0x1d, 0x1e, 0x1f) and o + 4 <= end else 2
                        it.append((o, n, 'T', None)); tb = None
                        if n == 4 and hw == 0xe8df and (u16(d, o + 2) & 0xffe0) == 0xf000: tb = (2 if u16(d, o + 2) & 0x10 else 1, o + 4)
                        o += n
                    while o < end: it.append((o, 1, 'D', None)); o += 1
            return it
        it = split({})
        if any(x[2] == 'J' for x in it):
            cut = self._table_ends(it)
            if cut: it = split(cut)
        self.items = it
        self.offs = [x[0] for x in it]
        self.pc = {}; ref = set(); self.loads = {}
        for i, (o, n, k, _) in enumerate(it):
            p = arm_info(u32(d, o), o) if k == 'A' else (thumb_info(d, o, n, start) if k == 'T' else None)
            if p:
                self.pc[i] = p
                if p[0] in ('ld', 'adr') and p[2] is not None:
                    for x in range(p[2], p[2] + max(p[3], 1)): ref.add(x)
                    if p[0] == 'ld': self.loads.setdefault(p[2], []).append(i)
        self.ref = ref
        # padding: nop encodings / zeros before a pool or at the end of the function / zero data nobody reads
        pad = set(); N = len(it)
        def zero_run(i):          # only nops / zeros from i to the data or the end?
            while i < N:
                o, n, k, _ = it[i]
                if k in 'DJ': return True
                v = u32(d, o) if n == 4 else u16(d, o)
                if v and not ((k == 'A' and v in NOP_A) or (k == 'T' and (v in NOP_T or v == 0x8000f3af))): return False
                i += 1
            return True
        for i, (o, n, k, _) in enumerate(it):
            if o in self.rel: continue
            if k == 'A':
                w = u32(d, o)
                if w in NOP_A or (w == 0 and zero_run(i)): pad.add(i)
            elif k == 'T':
                if n == 2:
                    hw = u16(d, o)
                    if hw in NOP_T or (hw == 0 and zero_run(i)): pad.add(i)
                elif u16(d, o) == 0xf3af and u16(d, o + 2) == 0x8000: pad.add(i)
            elif not any(d[o:o + n]) and not any((o + x) in ref for x in range(n)): pad.add(i)
        self.pad = pad
        self.keep = [i for i in range(N) if i not in pad]
        self.kidx = {i: j for j, i in enumerate(self.keep)}
        self._mov = None
    def _table_ends(self, it):
        """Where the tbb / tbh tables of a first reading end -> {offset of the table: offset of its end}, for the tables that do
        not fill their data stretch. A literal pool may follow a table without a mapping symbol in between (one `$d` for both):
        the words of the pool are no table entries. A table ends in front of the first byte a pc-relative load of the function
        reads and in front of the first relocated place (a table entry is a distance the assembler fills in: it has no
        relocation and nothing loads it), and - where the bound check `cmp rN, #K ; bhi` stands in front of the tbb / tbh on
        rN - behind K + 1 entries, when that is earlier (the bytes between are padding)."""
        d = self.d; ref = set(); out = {}
        for o, n, k, _ in it:                                    # the places the code loads from (the code items of a first reading are right: a table and its pool hold none)
            if k not in 'AT': continue
            p = arm_info(u32(d, o), o) if k == 'A' else thumb_info(d, o, n, self.start)
            if p and p[0] in ('ld', 'adr') and p[2] is not None: ref.update(range(p[2], p[2] + max(p[3], 1)))
        i = 0; N = len(it)
        while i < N:
            if it[i][2] != 'J': i += 1; continue
            j = i
            while j < N and it[j][2] == 'J' and it[j][3] == it[i][3]: j += 1
            o0 = it[i][0]; es = it[i][1]; end = it[j - 1][0] + es
            lit = next((o for o, n, _, _ in it[i:j] if any((o + x) in ref or (o + x) in self.rel for x in range(n))), None)
            if lit is not None and lit > o0:
                te = lit; K = self._table_bound(it, i)
                if K is not None and o0 + (K + 1) * es < te: te = o0 + (K + 1) * es
                out[o0] = te
            i = j
        return out
    def _table_bound(self, it, i):
        """The K of `cmp rN, #K ; bhi <default> ; tbb / tbh [pc, rN]` in front of the table whose first entry is it[i] (the
        table then has K + 1 entries), None when the three do not stand there like that."""
        if i < 3 or any(it[i - x][2] != 'T' for x in (1, 2, 3)): return None
        d = self.d; ot, nt = it[i - 1][:2]; ob, nb = it[i - 2][:2]; oc, nc = it[i - 3][:2]
        if nt != 4 or u16(d, ot) != 0xe8df: return None
        rn = u16(d, ot + 2) & 0xf; hb = u16(d, ob)
        if not ((nb == 2 and (hb & 0xff00) == 0xd800) or (nb == 4 and (hb & 0xfbc0) == 0xf200 and (u16(d, ob + 2) & 0xd000) == 0x8000)): return None      # bhi / bhi.w
        hc = u16(d, oc)
        if nc == 2 and (hc & 0xf800) == 0x2800 and ((hc >> 8) & 7) == rn: return hc & 0xff
        if nc == 4 and (hc & 0xfbf0) == 0xf1b0 and (hc & 0xf) == rn and not hc & 0x0400 and (u16(d, oc + 2) & 0xff00) == 0x0f00: return u16(d, oc + 2) & 0xff      # cmp.w rN, #imm8
        return None
    def abs(self, off): return self.start + off
    def item_at(self, off):
        """Index of the item that contains the offset (None when there is none)."""
        k = bisect.bisect_right(self.offs, off) - 1
        if k < 0: return None
        o, n, _, _ = self.items[k]
        return k if o <= off < o + n else None
    def tindex(self, off):
        """Offset in the function -> (ordinal of the item with padding left out, offset inside the item). None outside the function. Padding maps to the next real item."""
        if off == self.size: return (len(self.keep), 0)
        if off is None or off < 0 or off > self.size: return None
        k = self.item_at(off)
        if k is None: return None
        sub = off - self.items[k][0]
        while k in self.pad:
            k += 1; sub = 0
            if k >= len(self.items): return (len(self.keep), 0)
        return (self.kidx[k], sub)
    def movs(self):
        """(REL) movw/movt relocations: (symbol, addend) -> {'lo': [items], 'hi': [items]}"""
        if self._mov is None:
            self._mov = {}
            for o, (t, si, ad) in self.rel.items():
                if t in MOVS:
                    i = self.item_at(o)
                    if i is None: continue
                    self._mov.setdefault((si, imm16(self, i, True)), {}).setdefault('lo' if t in (R_MOVW, R_THM_MOVW) else 'hi', []).append(i)
        return self._mov

def imm16(B, i, signed=False):
    o, n, k, _ = B.items[i]
    if k == 'A': w = u32(B.d, o); v = ((w >> 4) & 0xf000) | (w & 0xfff)
    else: h1 = u16(B.d, o); h2 = u16(B.d, o + 2); v = ((h1 & 0xf) << 12) | (((h1 >> 10) & 1) << 11) | (((h2 >> 12) & 7) << 8) | (h2 & 0xff)
    return sx(v, 16) if signed else v
def movkey(B, i):
    """('mw'|'mt', masked instruction) for movw/movt, else None."""
    o, n, k, _ = B.items[i]
    if k == 'A':
        w = u32(B.d, o)
        if (w & 0x0ff00000) == 0x03000000: return ('mw', w & 0xfff0f000)
        if (w & 0x0ff00000) == 0x03400000: return ('mt', w & 0xfff0f000)
    elif k == 'T' and n == 4:
        h1 = u16(B.d, o); h2 = u16(B.d, o + 2)
        if (h1 & 0xfbf0) == 0xf240 and not h2 & 0x8000: return ('mw', h2 & 0x8f00)
        if (h1 & 0xfbf0) == 0xf2c0 and not h2 & 0x8000: return ('mt', h2 & 0x8f00)
    return None

def same_data(X, xs, xa, Y, ys, ya):
    """Are two objects whose names differ only by a number the same thing: symbol size and, when read-only, the content (the part without relocations)."""
    if X.kind(xs, xa) == 'text' or Y.kind(ys, ya) == 'text': return True      # functions (clone numbers) by name only - the body is that function's own verdict
    a = X._size.get((xs, xa), 0); b = Y._size.get((ys, ya), 0)
    if a and b and a != b: return False
    n = min(a or b, b or a, 512)
    if n and X.kind(xs, xa) == 'ro' and Y.kind(ys, ya) == 'ro' and not X.reloc_in(xs, xa, n) and not Y.reloc_in(ys, ya, n):
        return X.read(xs, xa, n) == Y.read(ys, ya, n)
    return True

def section_base(R, sh, L):
    """Where section sh of the relocatable object R begins in the linked file L, as its named symbols say it: every symbol of
    the section whose name L has exactly once gives (address in L - offset in R); the value the most symbols agree on is the
    beginning - when at least two symbols and a quarter of those asked say so, else None (no telling). Kept per pair of files."""
    c = getattr(R, '_secbase', None)
    if c is None: c = R._secbase = {}
    k = (sh, L.path)
    if k not in c:
        votes = {}; n = 0
        for (s_, a), names in R.at.items():
            if s_ != sh: continue
            for nm in names:
                ad = L.byname.get(nm)
                if ad and len(set(ad)) == 1: n += 1; b = (ad[0] - a) & M32; votes[b] = votes.get(b, 0) + 1; break
        best = max(votes.items(), key=lambda kv: kv[1]) if votes else None
        c[k] = best[0] if best and best[1] >= 2 and best[1] * 4 >= n else None
    return c[k]

def ro_same(X, sx_, ax, Y, sy, ay):
    """Unnamed read-only data (strings, constant tables): when it starts with a letter compare up to the NUL, else the first 8 bytes (4 when it starts with 0)."""
    a = X.read(sx_, ax, 8)
    if not a: return False
    if 0x20 <= a[0] < 0x7f or a[0] in (9, 10, 13) or a[0] >= 0x80: return X.cstr(sx_, ax) == Y.cstr(sy, ay)
    n = 8 if a[0] else (4 if ax % 4 == 0 else 1)
    return a[:n] == Y.read(sy, ay, n)[:n]

# ================================================================ comparing two functions
class Pair:
    def __init__(self, A, B):
        self.A, self.B = A, B; self.unver = 0; self.m = {}; self.weak = 0
        self.cols = None                     # (body_diff) per side {ordinal of tindex: place in the alignment of the two bodies} - see teq
    def setmap(self, pairs):
        self.m = {}
        for x, y in pairs: self.m[(0, x)] = y; self.m[(1, y)] = x
    def corr(self, X, i):
        return self.m.get((0 if X is self.A else 1, i))
    def teq(self, X, tx, Y, ty):
        """Are two places inside the functions (tindex of X and of Y) the same place. Without an alignment (the strict comparison:
        both bodies have the same items) the ordinals are compared. With one (body_diff: the bodies may differ in length) the places
        are compared through it: ('c', lo, hi) = columns of the alignment an instruction stands for - one column, or a range for the
        instruction that follows a stretch only the other body has - and two places are the same when their columns overlap;
        ('q', n) = the n-th literal of the pools."""
        if self.cols is None or tx is None or ty is None: return tx == ty
        cx = self.cols[0 if X is self.A else 1].get(tx[0]); cy = self.cols[0 if Y is self.A else 1].get(ty[0])
        if tx[1] != ty[1] or cx is None or cy is None or cx[0] != cy[0]: return False
        return (cx[1] <= cy[2] and cy[1] <= cx[2]) if cx[0] == 'c' else cx == cy

    # ---- same target?
    def names_eq(self, a, b, X=None, xs=None, xa=None, Y=None, ys=None, ya=None):
        """Do the two name sets refer to the same thing. Without an exactly equal name, names that differ only by a number (buf.1234 vs buf.1240,
        foo.part.3 vs .4) are accepted only when, with positions given, the size (and for read-only data the content) is equal too
        (so that another __FUNCTION__.N of the same CU is not mistaken for it)."""
        if not a or not b: return False
        if set(a) & set(b): return True
        nb = {norm(x) for x in b}
        if any(norm(x) in nb for x in a):
            if X is not None and Y is not None and isinstance(xs, (int, type(None))) and not same_data(X.o, xs, xa, Y.o, ys, ya): return False
            self.weak += 1; return True
        return False
    def same_loc(self, X, sx_, ax, Y, sy, ay):
        """Do two positions (section, address) refer to the same thing - name (+offset), string content."""
        nx = X.o.names_at(sx_, ax); ny = Y.o.names_at(sy, ay)
        if nx or ny: return self.names_eq(nx, ny, X, sx_, ax, Y, sy, ay)
        cx = X.o.containing(sx_, ax); cy = Y.o.containing(sy, ay)
        if cx or cy: return bool(cx and cy and cx[1] == cy[1] and self.names_eq(cx[0], cy[0], X, sx_, ax - cx[1], Y, sy, ay - cy[1]))
        kx = X.o.kind(sx_, ax); ky = Y.o.kind(sy, ay)
        if kx != ky or kx is None: return False
        if kx == 'ro' and not X.o.reloc_in(sx_, ax, 4) and not Y.o.reloc_in(sy, ay, 4): return ro_same(X.o, sx_, ax, Y.o, sy, ay)
        self.unver += 1; return True
    def match_target(self, R, sym, k, L, T, relaxed=False):
        """Is the relocation target sym+k of R (.o) the same thing as address T of L (linked file)."""
        name, sh, value, size, typ, bind = sym
        if not (typ == 'STT_SECTION' or not name or name.startswith('.L')):
            nn = None
            for c in ((T - k) & M32, ((T & ~1) - k) & M32):
                ns = L.o.names_at(None, c)
                if name in ns: return True
                if ns:
                    nn = nn or norm(name)
                    if any(norm(x) == nn for x in ns):
                        if isinstance(sh, int) and not same_data(R.o, sh, value & ~1 if typ == 'STT_FUNC' else value, L.o, None, c): continue
                        self.weak += 1; return True
            if sh == 'SHN_UNDEF' and bind == 'STB_WEAK' and T == 0: return True
            return False
        if not isinstance(sh, int): return False
        loc = value + k
        lc = loc & ~1 if R.thumb else loc
        if sh == R.sec and R.start <= lc <= R.start + R.size:            # inside the function itself (jump table, label address; Thumb bit 0 handled apart)
            tr = R.tindex(lc - R.start); t = T & ~1 if R.thumb else T
            tl = L.tindex(t - L.start) if L.start <= t <= L.start + L.size else None
            return tl is not None and (loc ^ T) & (1 if R.thumb else 0) == 0 and (relaxed or self.teq(R, tr, L, tl))
        ns = R.o.names_at(sh, loc) or (R.o.names_at(sh, loc & ~1) if loc & 1 else ())
        if ns:
            if L.o.names_at(None, T): return self.names_eq(ns, L.o.names_at(None, T), R, sh, loc, L, None, T)
            return self.names_eq(ns, L.o.names_at(None, T & ~1), R, sh, loc & ~1, L, None, T & ~1)
        c = R.o.containing(sh, loc)
        if c:
            return self.names_eq(c[0], L.o.names_at(None, (T - c[1]) & M32), R, sh, loc - c[1], L, None, (T - c[1]) & M32) or \
                   (lambda x: bool(x and x[1] == c[1] and self.names_eq(c[0], x[0], R, sh, loc - c[1], L, None, T - c[1])))(L.o.containing(None, T))
        s = R.o.secs[sh]; f = s['sh_flags']
        if f & SHF_STRINGS:
            ent = s['sh_entsize'] or 1; a = R.o.cstr(sh, loc, ent)
            return a is not None and a == L.o.cstr(None, T, ent) and L.o.kind(None, T) == 'ro'
        if f & SHF_MERGE and s['sh_entsize']:
            n = s['sh_entsize']; return R.o.read(sh, loc, n) == L.o.read(None, T, n)
        c = R.o.nearest(sh, loc)                                             # outside any symbol (anchor + large offset): relative to the nearest symbol before it
        if c and R.o.kind(sh) in ('data', 'bss'):
            return self.names_eq(c[0], L.o.names_at(None, (T - c[1]) & M32), R, sh, loc - c[1], L, None, (T - c[1]) & M32)
        if not 0 <= loc < s['sh_size']: return self.anchor_same(R, sh, loc, L, T)      # an address outside the section itself: a section anchor that stands beyond its last object
        if L.o.names_at(None, T): return False                               # only one side has a name
        kr, kl = R.o.kind(sh), L.o.kind(None, T)
        if kr != kl: return False
        if kr == 'ro' and not R.o.reloc_in(sh, loc, 4): return ro_same(R.o, sh, loc, L.o, None, T)
        self.unver += 1
        return True

    ANCHOR_REACH = 4096                  # how far from a section anchor the objects it serves stand (the offset of a load / an add: 12 bits)
    def anchor_same(self, R, sh, loc, L, T):
        """A relocation target section+loc of R (.o) that lies outside the section - no byte of the object is there, so no name
        and no content says what it is: a section anchor (-fsection-anchors puts one every so many bytes, the last one beyond
        the last object; the code reaches a switch table CSWTCH.N, a constant, with anchor - offset). It is the place T of the
        linked file L when both hold: (1) T stands where the section of this object begins in the linked file plus loc - the
        beginning as most of the named objects of the section say it (section_base: each symbol the linked file has once
        under the same name gives its address minus its offset, the value most of them agree on counts; objects at the end
        that are laid out another way do not outvote it); (2) an object the anchor can reach stands at the same distance
        from both - a symbol of the section within ANCHOR_REACH of loc whose name (and size, and content when read-only)
        the linked file has at T minus that distance. An anchor four bytes off fails (1) even when some object of a part
        that is laid out another way happens to stand at the new distance."""
        base = section_base(R.o, sh, L.o)
        if base is None or (base + loc) & M32 != T: return False
        R.o.nearest(sh, loc); K = R.o._neark[sh]; k = bisect.bisect_right(K, loc); cand = []
        for j in range(k - 1, -1, -1):
            if loc - K[j] > self.ANCHOR_REACH: break
            cand.append(K[j])
        for j in range(k, len(K)):
            if K[j] - loc > self.ANCHOR_REACH: break
            cand.append(K[j])
        for a in sorted(cand, key=lambda a: abs(loc - a)):
            t = (T - (loc - a)) & M32; ln = L.o.names_at(None, t)
            if ln and same_data(R.o, sh, a, L.o, None, t) and self.names_eq(R.o.at[(sh, a)], ln, R, sh, a, L, None, t): return True
        return False

    # ---- find the PIC base instruction (.LPICn): the first instruction that uses the register loaded from the literal together with pc
    def picbase(self, R, olit):
        for i in R.loads.get(olit, ()):
            o, n, k, _ = R.items[i]
            if k == 'A': rd = (u32(R.d, o) >> 12) & 0xf
            elif n == 2: rd = (u16(R.d, o) >> 8) & 7
            else: rd = u16(R.d, o + 2) >> 12
            for j in range(i + 1, min(i + 40, len(R.items))):
                o2, n2, k2, _ = R.items[j]
                if k2 == 'A':
                    w = u32(R.d, o2); rm = w & 0xf; rn = (w >> 16) & 0xf
                    if (w & 0x0c000ff0) in (0x00000000, 0x04000000) or (w & 0x0e400090) == 0x00000090:
                        if (rn == 15 and rm == rd) or (rm == 15 and rn == rd): return o2
                elif k2 == 'T' and n2 == 2:
                    hw = u16(R.d, o2)
                    if (hw & 0xff78) == 0x4478 and ((hw & 7) | ((hw >> 4) & 8)) == rd: return o2
        return None

    # ---- one pair of items
    def eq(self, ia, ib, relaxed=False):
        """Are A.items[ia] and B.items[ib] equal -> None (equal) or the reason."""
        A, B = self.A, self.B
        oa, na, ka, xa = A.items[ia]; ob, nb, kb, xb = B.items[ib]
        if ka != kb or na != nb: return 'kind'
        ra = A.rel.get(oa); rb = B.rel.get(ob)
        if ra is None and rb is None: return self.eq_plain(ia, ib, relaxed)
        if ra is not None and rb is not None: return self.eq_relrel(ia, ib, ra, rb, relaxed)
        if rb is not None: return 'reloc' if A.o.rel else self.eq_rel(B, ib, rb, A, ia, relaxed)
        return 'reloc' if B.o.rel else self.eq_rel(A, ia, ra, B, ib, relaxed)

    def out_target(self, X, off):
        """(section, address) of a branch target outside the function."""
        return X.sec, X.start + off

    def eq_plain(self, ia, ib, relaxed):
        A, B = self.A, self.B
        oa, n, k, xa = A.items[ia]; ob, _, _, xb = B.items[ib]
        da = A.d[oa:oa + n]; db = B.d[ob:ob + n]
        pa = A.pc.get(ia); pb = B.pc.get(ib)
        if pa is None and pb is None:
            if k == 'J':
                if relaxed: return None
                va = int.from_bytes(da, 'little'); vb = int.from_bytes(db, 'little')
                return None if self.teq(A, A.tindex(xa + 2 * va), B, B.tindex(xb + 2 * vb)) else 'table'
            if da == db: return None
            if not A.o.rel and not B.o.rel: return self.eq_linked(ia, ib)
            return 'bytes'
        if pa is None or pb is None or pa[0] != pb[0] or pa[1] != pb[1]: return 'insn'
        cls = pa[0]
        if cls == 'tb': return None
        ta = A.tindex(pa[2]); tb = B.tindex(pb[2])
        if cls == 'br':
            if ta is not None and tb is not None:
                if pa[1] == ('call',) and (pa[2] == 0) != (pb[2] == 0): return 'call'      # call of itself vs inner branch
                return None if relaxed or self.teq(A, ta, B, tb) else 'target'
            if ta is None and tb is None:
                sa, aa = self.out_target(A, pa[2]); sb, ab = self.out_target(B, pb[2])
                return None if self.same_loc(A, sa, aa, B, sb, ab) else 'call'
            return 'target'
        if ta is None or tb is None: return None if (ta is None and tb is None and da == db) else 'lit'
        if cls == 'adr' or not relaxed: return None if relaxed or self.teq(A, ta, B, tb) else 'lit'
        for x in range(0, max(pa[3], 1), 4):                    # relaxed: by content, not by pool position
            ja = A.item_at(pa[2] + x); jb = B.item_at(pb[2] + x)
            if ja is None or jb is None: return 'lit'
            if A.items[ja][0] != pa[2] + x or B.items[jb][0] != pb[2] + x or A.items[ja][2] not in 'D' or B.items[jb][2] not in 'D':
                if A.d[pa[2] + x:pa[2] + x + 4] != B.d[pb[2] + x:pb[2] + x + 4]: return 'lit'
                continue
            if self.eq(ja, jb, True): return 'lit'
        return None

    def eq_linked(self, ia, ib):
        """Linked file against linked file (no relocation information): differing words that are both addresses inside the image and refer to the same thing are taken as equal (a guess)."""
        A, B = self.A, self.B
        oa, n, k, _ = A.items[ia]; ob = B.items[ib][0]
        if k == 'D' and n == 4:
            wa, wb = u32(A.d, oa), u32(B.d, ob)
            if A.o.in_image(wa) and B.o.in_image(wb) and self.same_loc(A, None, wa, B, None, wb): return None
            if A.o.in_image(wa & ~1) and B.o.in_image(wb & ~1) and (wa & 1) == (wb & 1) and self.same_loc(A, None, wa & ~1, B, None, wb & ~1): return None
            return 'bytes'
        ma, mb = movkey(A, ia), movkey(B, ib)
        if ma and ma == mb:
            def full(X, i):
                kind = movkey(X, i)[0]; rd = (u32(X.d, X.items[i][0]) >> 12) & 0xf if X.items[i][2] == 'A' else (u16(X.d, X.items[i][0] + 2) >> 8) & 0xf
                for j in list(range(i + 1, min(i + 6, len(X.items)))) + list(range(max(0, i - 5), i))[::-1]:
                    mk = movkey(X, j)
                    if mk and mk[0] != kind:
                        rj = (u32(X.d, X.items[j][0]) >> 12) & 0xf if X.items[j][2] == 'A' else (u16(X.d, X.items[j][0] + 2) >> 8) & 0xf
                        if rj == rd:
                            lo, hi = (imm16(X, i), imm16(X, j)) if kind == 'mw' else (imm16(X, j), imm16(X, i))
                            return (hi << 16) | lo
                return None
            ta, tb = full(A, ia), full(B, ib)
            if ta is not None and tb is not None and A.o.in_image(ta & ~1) and B.o.in_image(tb & ~1) and (ta & 1) == (tb & 1) \
               and self.same_loc(A, None, ta & ~1, B, None, tb & ~1): return None
        return 'bytes'

    def eq_rel(self, R, ir, r, L, il, relaxed):
        """R = the side with relocations (.o), L = the linked file. The value of L is decoded by relocation type and the targets compared."""
        t, si, _ = r; sym = R.o.syms[si]
        orr, n, k, _ = R.items[ir]; ol = L.items[il][0]
        dr = R.d[orr:orr + n]; dl = L.d[ol:ol + n]
        arm = not R.thumb
        if t in BRANCH_A or t in BRANCH_T:
            pr = R.pc.get(ir); pl = L.pc.get(il)
            if not pr or not pl or pr[0] != 'br' or pl[0] != 'br' or pr[1] != pl[1]: return 'insn'
            return None if self.match_target(R, sym, pr[2] - orr, L, L.start + pl[2], relaxed) else 'call'
        if t in MOVS:
            mr, ml = movkey(R, ir), movkey(L, il)
            if not mr or mr != ml: return 'insn'
            ar = imm16(R, ir, True); il16 = imm16(L, il); half = 'lo' if mr[0] == 'mw' else 'hi'
            grp = R.movs().get((si, ar), {})
            for j in grp.get('hi' if half == 'lo' else 'lo', ()):
                jl = self.corr(R, j)
                if jl is None or not movkey(L, jl): continue
                o16 = imm16(L, jl); T = ((o16 << 16) | il16) if half == 'lo' else ((il16 << 16) | o16)
                return None if self.match_target(R, sym, ar, L, T, relaxed) else 'sym'
            name = sym[0]                                           # no partner: check forward by name
            if name and not name.startswith('.L') and sym[4] != 'STT_SECTION':
                for a in list(L.o.byname.get(name, ())) or list(L.o.norm_addrs(name)):
                    for v in ((a + ar) & M32, ((a + ar) | 1) & M32):
                        if (v & 0xffff if half == 'lo' else v >> 16) == il16: return None
                return 'sym'
            self.unver += 1; return None
        if k not in 'D' or n != 4:
            self.unver += 1; return None
        ar = sx(u32(dr, 0), 32); W = u32(dl, 0); bias = 8 if arm else 4; G = L.o.got
        if t in (R_ABS32, R_TARGET1): return None if self.match_target(R, sym, ar, L, W, relaxed) else 'sym'
        if t == R_GOTOFF:
            if G is None: self.unver += 1; return None
            return None if self.match_target(R, sym, ar, L, (G + W) & M32, relaxed) else 'sym'
        if t == R_GOT_BREL:
            if G is None: self.unver += 1; return None
            ns = L.o.slot_names((G + W - ar) & M32); name = sym[0]
            if name in ns: return None
            if sym[4] == 'STT_SECTION' or not name:
                d = L.o.read(None, (G + W - ar) & M32, 4)
                return None if len(d) == 4 and self.match_target(R, sym, 0, L, u32(d, 0), relaxed) else 'sym'
            return None if self.names_eq([name], ns) else 'sym'
        if t == R_BASE_PREL:
            lp = orr - bias - ar
            if G is None or R.item_at(lp) is None: self.unver += 1; return None
            tr = R.tindex(lp); a = (G - bias - W) & M32
            tl = L.tindex(a - L.start) if L.start <= a < L.start + L.size else None
            return None if tl is not None and (relaxed or self.teq(R, tr, L, tl)) else 'pic'
        if t == R_REL32:
            lp = self.picbase(R, orr); name = sym[0]
            if lp is None and name and sym[4] != 'STT_SECTION':
                c = orr - bias - ar; j = R.item_at(c)
                if j is not None and R.items[j][0] == c and R.items[j][2] in 'AT': lp = c
            if lp is None: self.unver += 1; return None
            jl = self.corr(R, R.item_at(lp))
            if jl is None: return 'pic'
            kk = ar - (orr - lp - bias); T = (W + L.start + L.items[jl][0] + bias) & M32
            return None if self.match_target(R, sym, kk, L, T, relaxed) else 'sym'
        self.unver += 1                                              # TLS and the like: masked only
        return None

    def desc(self, X, si, k):
        name, sh, value, size, typ, bind = X.o.syms[si]
        if not (typ == 'STT_SECTION' or not name or name.startswith('.L')): return ('n', frozenset([norm(name)]), k)
        if not isinstance(sh, int): return ('?', sh, k)
        loc = value + k
        if sh == X.sec and X.start <= loc <= X.start + X.size: return ('f', X.tindex(loc - X.start), 0)
        ns = X.o.names_at(sh, loc)
        if ns: return ('n', frozenset(norm(x) for x in ns), 0)
        c = X.o.containing(sh, loc)
        if c: return ('n', frozenset(norm(x) for x in c[0]), c[1])
        s = X.o.secs[sh]
        if s['sh_flags'] & SHF_STRINGS: return ('s', X.o.cstr(sh, loc, s['sh_entsize'] or 1), 0)
        return ('u', X.o.kind(sh), None)
    def eq_relrel(self, ia, ib, ra, rb, relaxed):
        """Both sides relocatable (.ko against .o)."""
        A, B = self.A, self.B
        if ra[0] != rb[0]: return 'reloc'
        oa, n, k, _ = A.items[ia]; ob = B.items[ib][0]; t = ra[0]
        if t in BRANCH_A or t in BRANCH_T:
            pa, pb = A.pc.get(ia), B.pc.get(ib)
            if not pa or not pb or pa[1] != pb[1]: return 'insn'
            ka, kb = pa[2] - oa, pb[2] - ob
        elif t in MOVS:
            if movkey(A, ia) != movkey(B, ib): return 'insn'
            ka, kb = imm16(A, ia, True), imm16(B, ib, True)
        elif n == 4 and k == 'D': ka, kb = sx(u32(A.d, oa), 32), sx(u32(B.d, ob), 32)
        else:
            self.unver += 1; return None if A.d[oa:oa + n] == B.d[ob:ob + n] else 'bytes'
        if ra[2] is not None: ka += ra[2]; kb += rb[2] or 0
        x, y = self.desc(A, ra[1], ka), self.desc(B, rb[1], kb)
        if x[0] != y[0]: return 'sym'
        if x[0] == 'n': return None if (x[1] & y[1]) and x[2] == y[2] else 'sym'
        if x[0] == 'f': return None if relaxed or self.teq(A, x[1], B, y[1]) else 'target'
        if x[0] == 'u': self.unver += 1
        return None if x == y else 'sym'

def compare(A, B):
    """-> dict(grade, at (offset of the first difference in the original), why, unver, weak)."""
    P = Pair(A, B); ka, kb = A.keep, B.keep; at = why = None
    if len(ka) == len(kb):
        P.setmap(zip(ka, kb))
        for x, y in zip(ka, kb):
            r = P.eq(x, y)
            if r: at, why = A.items[x][0], r; break
    else:
        P.setmap(zip(ka, kb))
        for x, y in zip(ka, kb):
            r = P.eq(x, y)
            if r: at, why = A.items[x][0], r; break
        if why is None: at, why = (A.items[ka[min(len(ka), len(kb))]][0] if len(ka) > len(kb) else A.size), 'length'
    if why is None:
        exact = A.size == B.size and len(A.items) == len(B.items) and all(a[:3] == b[:3] for a, b in zip(A.items, B.items)) and \
                all(A.d[A.items[i][0]:A.items[i][0] + A.items[i][1]] == B.d[B.items[i][0]:B.items[i][0] + B.items[i][1]] for i in A.pad)
        g = 'match' if exact else 'align'
    else: g = 'diff'
    r = dict(grade=g, at=at, why=why, unver=P.unver, weak=P.weak, osize=A.size, rsize=B.size)
    if g == 'align': r['pads'] = pad_diff(A, B)
    return r

def pad_runs(X):
    """The padding of a function body by what follows it: {ordinal of the next item that is no padding (len(keep): the end of the
    function): (offset of the first padding byte, bytes)}."""
    out = {}; it = X.items; i = 0; N = len(it)
    while i < N:
        if i not in X.pad: i += 1; continue
        j = i
        while j < N and j in X.pad: j += 1
        out[X.kidx[j] if j < N else len(X.keep)] = (it[i][0], it[j - 1][0] + it[j - 1][1] - it[i][0]); i = j
    return out

def pad_diff(A, B):
    """Where two bodies with the same items differ in padding -> [dict(at: offset in the original of what follows the padding, next: 'pool'
    (data the code loads) / 'table' (jump table) / 'code' / 'end', align: the power of two - at most 16 - both builds have that place
    at (8: the padding in front of an 8-byte aligned literal pool), orig / rebuilt: bytes of padding)], in the order of the function.
    The padding of such a place depends on where the function starts: this is where a function takes up a shift of the code in front
    of it (its size changes by the difference, and what follows it is shifted by that much less or more)."""
    pa, pb = pad_runs(A), pad_runs(B); out = []
    for j in sorted(set(pa) | set(pb)):
        x = pa.get(j, (None, 0)); y = pb.get(j, (None, 0))
        if x[1] == y[1]: continue
        oa = A.items[A.keep[j]][0] if j < len(A.keep) else A.size; ob = B.items[B.keep[j]][0] if j < len(B.keep) else B.size
        k = A.items[A.keep[j]][2] if j < len(A.keep) else None
        al = 16
        while al > 1 and ((A.start + oa) % al or (B.start + ob) % al): al >>= 1
        out.append(dict(at=oa, next='end' if k is None else 'pool' if k == 'D' else 'table' if k == 'J' else 'code', align=al, orig=x[1], rebuilt=y[1]))
    return out

def _canon(names, L):
    """Representative name of a call target (so that both sides give the same string): the shortest alias at the same address in the linked file L."""
    best = None
    for n in names:
        al = [n]
        if L is not None and not L.rel:
            a = L.byname.get(n)
            if a: al = L.at.get((None, a[0]), al)
        for x in al:
            x = norm(x)
            if best is None or (len(x), x) < (len(best), best): best = x
    return best

def _skey(X, i, L=None):
    o, n, k, _ = X.items[i]
    if k == 'D': return 'D'
    if k == 'J': return 'J'
    p = X.pc.get(i)
    if p and p[0] == 'br':
        r = X.rel.get(o); nm = None
        if r is not None:
            sym = X.o.syms[r[1]]
            if sym[4] != 'STT_SECTION' and sym[0] and not sym[0].startswith('.L'): nm = _canon([sym[0]], L)
            elif isinstance(sym[1], int): nm = _canon(X.o.names_at(sym[1], (sym[2] + p[2] - o) & ~1), L)
        elif p[2] is not None and not 0 <= p[2] < X.size:
            nm = _canon(X.o.names_at(X.sec, X.start + p[2]), L)
        elif p[1] == ('call',) and p[2] == 0:                 # a call of the function itself: in a linked file (and for a local function in an object) a branch to its own start,
            nm = _canon(X.o.names_at(X.sec, X.start) or [X.name], L)          # in an object a relocation with its name - the same key on both sides
        if nm or r is not None or not 0 <= p[2] < X.size: return ('br',) + tuple(p[1]) + (nm,)
    if p: return (p[0],) + tuple(p[1])
    m = movkey(X, i)
    if m: return m
    return X.d[o:o + n]

def body_diff(A, B, detail=False):
    """Normalised diff line count d: the two bodies are aligned structurally (instruction by instruction, a branch inside the function
    by its kind and condition only), then the matched pairs are compared precisely (pool content, relocation targets). Where a branch
    inside the function goes is not part of d: detail=True counts that apart and returns
      dict(d, bt, pool, swap, sites, total)
        bt     matched instructions (and jump-table / label words) that are equal but lead to another place of the function - the place
               is taken through the alignment, so code that only one body has does not shift what follows it. bt > 0 with d == 0 is
               the same instructions in another block order (or a branch to another of several equal blocks): not an alignment matter
        swap   the places the differing branches lead to are the same set in both bodies (blocks of equal instructions changed places)
        pool   (d == 0 only, else None) literal loads of equal content that use another slot of the literal pools
        sites  [(offset in the original, offset in the rebuild, reason, target offset in the original, in the rebuild)] of bt
        total  d + bt + (pool or 0): what a search minimises (difflines)."""
    def seq(X): return [i for i in X.keep if not (X.items[i][2] == 'D' and X.items[i][0] in X.ref)]
    sa, sb = seq(A), seq(B)
    L = A.o if not A.o.rel else (B.o if not B.o.rel else None)
    ka, kb = [_skey(A, i, L) for i in sa], [_skey(B, i, L) for i in sb]
    d = 0; pairs = []; ca = {}; cb = {}; col = 0; ga = gb = None
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, ka, kb, autojunk=False).get_opcodes():
        la, lb = i2 - i1, j2 - j1
        if op == 'equal':
            pairs += zip(sa[i1:i2], sb[j1:j2])
            for k in range(la): ca[sa[i1 + k]] = cb[sb[j1 + k]] = (col + k, col + k)
            if ga is not None: ca[sa[i1]] = (ga, col)             # (the instruction after a stretch only the other body has stands for that stretch too)
            if gb is not None: cb[sb[j1]] = (gb, col)
            ga = gb = None; col += la
        else:
            m = max(la, lb); d += m
            for k in range(la): ca[sa[i1 + k]] = (col + k, col + k)
            for k in range(lb): cb[sb[j1 + k]] = (col + k, col + k)
            ga = col + la if la < lb else None; gb = col + lb if lb < la else None; col += m
    P = Pair(A, B); P.setmap(pairs); same = []
    for x, y in pairs:
        if P.eq(x, y, True): d += 1
        else: same.append((x, y))
    if not detail: return d
    cols = []
    for X, c, g in ((A, ca, ga), (B, cb, gb)):
        f = {}; n = 0
        for j, i in enumerate(X.keep):
            if i in c: f[j] = ('c',) + c[i]
            else: f[j] = ('q', n); n += 1
        f[len(X.keep)] = ('c', col if g is None else g, col); cols.append(f)
    P.cols = tuple(cols); bt = pool = 0; sites = []; ta = []; tb = []
    for x, y in same:
        r = P.eq(x, y, False)
        if not r: continue
        if r == 'lit': pool += 1; continue
        bt += 1; pa, pb = A.pc.get(x), B.pc.get(y)
        oa = pa[2] if pa and pa[0] == 'br' else None; ob = pb[2] if pb and pb[0] == 'br' else None
        if A.items[x][2] == 'J':                                  # (an entry of a tbb / tbh table: where it leads)
            oa = A.items[x][3] + 2 * int.from_bytes(A.d[A.items[x][0]:A.items[x][0] + A.items[x][1]], 'little')
            ob = B.items[y][3] + 2 * int.from_bytes(B.d[B.items[y][0]:B.items[y][0] + B.items[y][1]], 'little')
        sites.append((A.items[x][0], B.items[y][0], r, oa, ob))
        if oa is not None and ob is not None:
            xa, xb = A.tindex(oa), B.tindex(ob)
            if xa is not None and xb is not None: ta.append(cols[0].get(xa[0], ('?',))[-1:] + (xa[1],)); tb.append(cols[1].get(xb[0], ('?',))[-1:] + (xb[1],))
    if d: pool = None
    return dict(d=d, bt=bt, pool=pool, swap=bool(ta) and len(ta) == bt and sorted(ta) == sorted(tb), sites=sites, total=d + bt + (pool or 0))

def layout_note(x):
    """One sentence for what body_diff(detail=True) found besides d (empty when nothing)."""
    if not x['bt'] and not x['pool']: return ''
    if x['bt']:
        s = '%d branch target%s differ%s' % (x['bt'], '' if x['bt'] == 1 else 's', 's' if x['bt'] == 1 else '')
        s += ': blocks of equal instructions are in another order' if x['swap'] else ': the branches lead to another place of the function'
        if not x['d']: s = 'the same instructions, ' + s + ' - not alignment'
        if x['pool']: s += '; %d literal load%s use%s another pool slot' % (x['pool'], '' if x['pool'] == 1 else 's', 's' if x['pool'] == 1 else '')
        return s
    return 'the same instructions and branch targets, %d literal load%s use%s another pool slot (pool order)' % (x['pool'], '' if x['pool'] == 1 else 's', 's' if x['pool'] == 1 else '')

# ================================================================ one .o / one linked file
_SKIPMISS = ('__', '_GLOBAL_')
def _pick(O, R, name, si, used):
    """Candidates in the original for one rebuilt function -> (symbol indexes of the original, renum?)."""
    c = O.funcs.get(name); ren = False
    if not c:
        c = O.nfuncs.get(nclone(name), ()); ren = bool(c)
    if not c: return [], False
    c = [x for x in c if x not in used] or list(c)
    if len(c) > 1 and R.syms[si][5] == 'STB_LOCAL':
        f = R.file_of.get(si); fb = os.path.basename(f) if f else None
        pref = [x for x in c if O.file_of.get(x) and os.path.basename(O.file_of[x]) == fb]
        if pref: c = pref + [x for x in c if x not in pref]
    return c, ren

_RANK = {'match': 3, 'align': 2, 'diff': 1}
def compare_obj(orig, obj, names=None, diff=False, cu=None):
    """Compare all functions (or names) of the original ELF and a rebuilt .o (or linked file).
    -> dict(funcs=[dict(name, oname, grade, renum, osize, rsize, at, why, note, unver, diff)], count={grade: n}, unver, cu)"""
    O = load(orig); R = load(obj); out = []; used = set(); byname = {}
    fs = R.func_syms()
    if names:
        want = set(names); fs = [(n, i) for n, i in fs if n in want or nclone(n) in want]
    for name, si in sorted(fs):
        cands, ren = _pick(O, R, name, si, used)
        if not cands:
            out.append(dict(name=name, oname=None, grade='extra', renum=False, osize=None, rsize=R.syms[si][3], at=None, why=None, note='not in the original', unver=0, si=si)); continue
        rb = R.body(si); best = None
        for c in cands:
            r = compare(O.body(c), rb)
            key = (_RANK[r['grade']], -abs(r['osize'] - r['rsize']))
            if best is None or key > best[0]: best = (key, r, c)
            if r['grade'] == 'match': break
        _, r, c = best; used.add(c)
        r.update(name=name, oname=O.syms[c][0], renum=ren and r['grade'] != 'diff', note='', si=si, oaddr=O.syms[c][2] & ~1)
        if ren: r['note'] = 'clone number differs (original %s)' % O.syms[c][0]
        if diff and r['grade'] in ('diff', 'align'):
            try: x = body_diff(O.body(c), rb, True)
            except Exception as e: x = None; r['diff_error'] = repr(e)[:160]          # (the counts are an aid: a function they cannot be taken of keeps its grade)
            if x is not None:
                r['diff'] = x['d']; r['bt'] = x['bt']; r['pool'] = x['pool']; r['bt_swap'] = x['swap']; r['layout'] = layout_note(x)
                r['bt_sites'] = [dict(at=s_[0], rat=s_[1], why=s_[2], to=s_[3], rto=s_[4]) for s_ in x['sites'][:16]]
        out.append(r)
    _foreign(O, R, out, cu or R.cuname())
    _causes(R, out)
    # missing: functions of the original CU that are not in the rebuild
    cun = cu or R.cuname(); miss = []
    if cun and not names and not O.rel:
        have = {nclone(n) for n, _ in R.func_syms()}
        for n in sorted(O.cu_funcs().get(cun, ())):
            if nclone(n) in have or n.startswith(_SKIPMISS): continue
            if '.' in _CLONE.sub('', n): continue
            sz = max((O.syms[i][3] for i in O.funcs.get(n, ())), default=0)
            miss.append(dict(name=n, oname=n, grade='missing', renum=False, osize=sz, rsize=None, at=None, why=None, note='not in the rebuild', unver=0))
    out += miss
    cnt = {g: 0 for g in GRADES}
    for r in out: cnt['foreign' if r.get('foreign') else ('renum' if r['renum'] else r['grade'])] += 1
    return dict(funcs=out, count=cnt, unver=sum(r['unver'] for r in out), cu=cun, cu_dwarf=getattr(O, '_cu_dwarf', False))

def _foreign(O, R, out, cun):
    """A weak (COMDAT) function that differs: the copy linked into the original may not be the one of this CU (the linker keeps the first
    copy) -> marked foreign. With DWARF the CU of the original decides; without it, whether the neighbouring functions in address
    order of the original are strong functions of this .o (below)."""
    weak = [r for r in out if r['grade'] in ('diff', 'align') and R.syms[r['si']][5] == 'STB_WEAK']
    if not weak or O.rel: return
    cf = O.cu_funcs() if getattr(O, '_cu_dwarf', None) is not False else {}
    if getattr(O, '_cu_dwarf', False) and cun in cf:
        for r in weak:
            if r['oname'] not in cf[cun]: r['foreign'] = True; r['note'] = 'the copy of another CU was linked (weak symbol)'
        return
    # no DWARF: decided by whether the neighbouring non-weak function in address order of the original is a strong function of this .o.
    #   With per-function sections (-ffunction-sections) COMDAT functions sit between the strong ones, so either neighbour counts;
    #   in a single-.text build the COMDAT functions follow the .text of that object, so only the preceding neighbour is looked at.
    K = O.func_addrs()
    strong = {r['oaddr'] for r in out if r.get('oaddr') is not None and R.syms[r['si']][5] != 'STB_WEAK'}
    if not strong: return
    skip = {r['oaddr'] for r in out if r.get('oaddr') is not None and R.syms[r['si']][5] == 'STB_WEAK'}
    fsec = sum(1 for r in out if 'si' in r and isinstance(R.syms[r['si']][1], int) and R.secs[R.syms[r['si']][1]].name.startswith('.text.')) * 2 > len(out)
    for r in weak:
        i = bisect.bisect_left(K, r['oaddr']); j = i - 1
        while j >= 0 and K[j] in skip: j -= 1
        k = i + 1
        while k < len(K) and K[k] in skip: k += 1
        own = (j >= 0 and K[j] in strong) or (fsec and k < len(K) and K[k] in strong)
        if not own: r['foreign'] = True; r['note'] = 'the copy of another CU was linked (weak symbol; in the original it is not next to functions of this CU)'

_PADWHAT = dict(pool='%sliteral pool', table='%sjump table', code='%scode', end='end of the function%s')
def _causes(R, out):
    """Cause of an align grade: the closest preceding function of the same section whose size changed."""
    bysec = {}
    extra = {}                                             # functions of the rebuild only: they shift what follows them by their size
    for r in out:
        n, sh, v, sz, t, bd = R.syms[r['si']]
        if r['grade'] in ('extra',): extra.setdefault(sh, []).append((v & ~1, r)); continue
        bysec.setdefault(sh, []).append((v & ~1, r))
    for sh in bysec: bysec[sh].sort(key=lambda x: x[0])
    for sh, L in bysec.items():
        for k, (v, r) in enumerate(L):
            if r['grade'] != 'align': continue
            prevd = [r2 for v2, r2 in L[:k] if r2['osize'] != r2['rsize']]
            mo = r.get('oaddr', 0) % 8; mr = v % 8
            shift = (v - L[0][0]) - (r.get('oaddr', 0) - L[0][1].get('oaddr', 0)) if k else 0
            r['cause'] = prevd[-1]['name'] if prevd else None
            # where the shift is taken up: the padding of this function that differs (in front of an aligned literal pool, mostly) -
            # its size changes by that much, and so does the shift of everything behind it
            ps = r.get('pads') or []; took = ''
            if ps:
                d = sum(p['rebuilt'] - p['orig'] for p in ps); r['shift'] = shift; r['shift_after'] = shift + d
                took = ' - taken up here: %s; start shifted %+d B, size %d->%d, shift behind this function %+d B' % (
                    '; '.join('padding in front of the %s at +0x%x: %d B in the original, %d B in the rebuild' % (_PADWHAT[p['next']] % ('%d-byte aligned ' % p['align'] if p['align'] >= 4 else ''), p['at'], p['orig'], p['rebuilt'])
                              for p in ps[:3]) + (' (and %d more)' % (len(ps) - 3) if len(ps) > 3 else ''), shift, r['osize'], r['rsize'], shift + d)
                m = max(p['align'] for p in ps)
                if m >= 4 and prevd: took += ' (it ends when the size differences in front add up to a multiple of %d)' % m
            xs = sorted((v2, r2) for v2, r2 in extra.get(sh, ()) if L[0][0] <= v2 < v) if k else []
            rest = shift - sum(x['rsize'] - x['osize'] for x in prevd) - sum(x['rsize'] or 0 for _, x in xs)
            more = ''                                      # what the size differences of the functions both builds have do not account for
            if xs: more += '; only in the rebuild: ' + ', '.join('%s %+d' % (x['name'], x['rsize'] or 0) for _, x in xs[-3:]) + (' (and %d more)' % (len(xs) - 3) if len(xs) > 3 else '')
            if rest: more += '; %+d B besides (functions only in the original, the order of the functions, padding between them)' % rest
            if prevd:
                c = prevd[-1]; show = prevd[-4:]
                lst = ', '.join('%s %+d%s' % (x['name'], x['rsize'] - x['osize'], ' (align: its padding)' if x['grade'] == 'align' else '') for x in show)
                txt = 'alignment only (start %%8: original %d, rebuilt %d)%s - cause: size difference of preceding functions (%+d B in total, %d preceding functions differ in size: %s%s%s; nearest %s %d->%d)' % (
                    mo, mr, took, shift, len(prevd), '... ' if len(prevd) > len(show) else '', lst, more, c['name'], c['osize'], c['rsize'])
            elif more:
                txt = 'alignment only (start %%8: original %d, rebuilt %d)%s - no size difference in preceding functions both builds have (%+d B in total%s)' % (mo, mr, took, shift, more)
            else:
                txt = 'alignment only (start %%8: original %d, rebuilt %d)%s - no size difference in preceding functions (check the section start and the function order)' % (mo, mr, took)
            r['note'] = (r['note'] + ' ' if r['note'] else '') + txt

def changed_offsets(A, B):
    """The instructions of body B that are not those of body A -> (offsets in B - from the start of the function - of the items
    that only B has or that differ from their partner in A, as body_diff aligns and compares the two: relocation targets and
    pool contents count, where a branch inside the function goes does not; offsets in B at which items stood that only A
    has). What an edit changes in the code of a function, read from the build before and the build after."""
    def seq(X): return [i for i in X.keep if not (X.items[i][2] == 'D' and X.items[i][0] in X.ref)]
    sa, sb = seq(A), seq(B)
    L = A.o if not A.o.rel else (B.o if not B.o.rel else None)
    ka, kb = [_skey(A, i, L) for i in sa], [_skey(B, i, L) for i in sb]
    offs = set(); gone = set(); pairs = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, ka, kb, autojunk=False).get_opcodes():
        if op == 'equal': pairs += zip(sa[i1:i2], sb[j1:j2]); continue
        offs.update(B.items[i][0] for i in sb[j1:j2])
        if i2 - i1 > j2 - j1: gone.add(B.items[sb[j2]][0] if j2 < len(sb) else B.size)
    P = Pair(A, B); P.setmap(pairs)
    for x, y in pairs:
        if P.eq(x, y, True): offs.add(B.items[y][0])
    return sorted(offs), sorted(gone)

def changed_in(before, after, name):
    """changed_offsets for the function `name` (a symbol; clone numbers aside) of two files - linked files or objects: the
    build before an edit and the build after it -> dict(changed = [offsets in the function of the file after], gone = [offsets
    where instructions of the file before stood], size = [before, after]); None when one of the files does not have it."""
    X = load(before); Y = load(after)
    def sym(O):
        return next((i for n, i in O.func_syms() if n == name), None) or next((i for n, i in O.func_syms() if nclone(n) == nclone(name)), None)
    a, b = sym(X), sym(Y)
    if a is None or b is None: return None
    ch, gone = changed_offsets(X.body(a), Y.body(b))
    return dict(changed=ch, gone=gone, size=[X.syms[a][3], Y.syms[b][3]])

def difflines(orig, obj, names, picked=None):
    """Per function (original size, rebuilt size, distance) - the distance is what a search minimises: the normalised diff line count
    d plus the branch targets that differ (bt) plus, with equal instructions, the literal loads that use another pool slot (body_diff).
    A function both sides have: (original size, rebuilt size, distance, d, bt, pool).
    picked: a dict that is filled with {function: (symbol index of the body of the original it was compared with | None, symbol
    index in the object | None)} - for whoever looks at the two bodies again (signs.state)."""
    O = load(orig); R = load(obj); res = {}
    for fn in names:
        si = next((i for n, i in R.func_syms() if n == fn), None) or next((i for n, i in R.func_syms() if nclone(n) == nclone(fn)), None)
        if si is None:
            c = O.funcs.get(fn) or O.nfuncs.get(nclone(fn), ())
            res[fn] = (O.syms[c[0]][3] if c else 0, 0, (O.syms[c[0]][3] // 4) if c else 10 ** 6)
            if picked is not None: picked[fn] = (c[0] if c else None, None)
            continue
        cands, _ = _pick(O, R, R.syms[si][0], si, set())
        if not cands:
            res[fn] = (0, R.syms[si][3], R.syms[si][3] // 4)
            if picked is not None: picked[fn] = (None, si)
            continue
        rb = R.body(si); best = None; bc = None
        for c in cands:
            d = body_diff(O.body(c), rb, True)
            if best is None or d['total'] < best[2]: best = (O.syms[c][3], R.syms[si][3], d['total'], d['d'], d['bt'], d['pool'] or 0); bc = c
        res[fn] = best
        if picked is not None: picked[fn] = (bc, si)
    return res

def compare_linked(orig, rebuilt, lo=None, hi=None):
    """Linked file against linked file (functions of the same name, chosen by address range). Without relocation information address words are masked by guess."""
    return compare_obj(orig, rebuilt)

def fmt(res, v=False, only_bad=False, calls=False, sites=False, cases=False, frames=False):
    """Text of a comparison. A function whose scope tree in the debug information differs (r['scopes'], put there by scopes.attach:
    inlined call sites, lexical blocks, declaration lines, extents) says so behind its grade - also a matching one, which only_bad
    then keeps; calls: the lines that name the differences below it (scopes.lines - the first scopes.DETAIL of them); sites: every
    such line, and the whole table of the entries of the function where the result carries it (r['sites']).
    cases: the jump tables of the functions that have one (r['cases'], put there by switches.attach) - a line per table, and the
    rows of its bodies where something differs ('all': of every table); a matching function whose tables differ is kept by only_bad.
    frames: the stack frame of the functions that differ (r['frame'], put there by frames.attach) - `[frame 444/404 slots 5/40]`
    behind the grade and a line that names the slots."""
    from . import scopes, switches
    from . import frames as _fr
    L = []
    for r in res['funcs']:
        g = r['grade']; tag = {'match': 'MATCH', 'align': 'ALIGN', 'diff': 'DIFF', 'missing': '(not in the rebuild)', 'extra': '(not in the original)'}[g]
        tb = r.get('cases') if cases else None
        if only_bad and g == 'match' and not r['renum'] and not r.get('scopes') and not (tb and switches.flags(tb, False)): continue
        s = '%-56s orig=%-6s rec=%-6s %s' % (r['name'], r['osize'] if r['osize'] is not None else '-', r['rsize'] if r['rsize'] is not None else '-', tag)
        if r['renum']: s += '*'
        if r.get('foreign'): s += '(foreign copy)'
        if g == 'diff' and r['at'] is not None: s += ' @+0x%x(%s)' % (r['at'], r['why'])
        if 'diff' in r:
            s += ' d%d bt%d' % (r['diff'], r.get('bt', 0)) + (' pool%d' % r['pool'] if r.get('pool') else '')
            if r.get('layout') and (not r['diff'] or r.get('bt_swap') or r.get('pool')): s += '  {%s}' % r['layout']
        if r['note'] and (v or g in ('align',) or r['renum']): s += '  [%s]' % r['note']
        if r['unver'] and v: s += '  (unverified masks %d)' % r['unver']
        if r.get('scopes'): s += '  <%s>' % scopes.brief(r['scopes'])
        if tb: s += '  {%s}' % switches.brief(tb)
        fr = r.get('frame') if frames else None
        if fr: s += '  [%s]' % _fr.brief(fr)
        L.append(s)
        if fr and (fr['slots'] or any(fr['unpaired'])): L.append('      slots (original → rebuild): ' + '; '.join(_fr.lines(fr)))
        if (calls or sites) and r.get('scopes'):
            D = scopes.lines(r['scopes'])
            L += ['      ' + x for x in (D if sites else D[:scopes.DETAIL])] + (['      ... (%d more line(s): --sites prints every line and the whole table of the call sites)' % (len(D) - scopes.DETAIL)] if len(D) > scopes.DETAIL and not sites else [])
        if sites and r.get('sites'): L += ['      ' + x for x in scopes.fmt_sites(r['sites'])]
        if tb: L += ['      ' + x for x in switches.fmt(tb, full=cases == 'all')]
    c = res['count']
    L.append('MATCH %d / ALIGN %d / DIFF %d / MISSING %d / not in original %d / renumbered %d / foreign copy %d   (unverified masks %d)' % (
        c['match'], c['align'], c['diff'], c['missing'], c['extra'], c['renum'], c['foreign'], res['unver']))
    if res.get('scopes'): L.append(scopes.summary(res['scopes']['total'], res['scopes']['paired']))
    return '\n'.join(L)

if __name__ == '__main__':
    a = [x for x in sys.argv[1:] if not x.startswith('-')]
    if len(a) < 2: print(__doc__); sys.exit(1)
    r = compare_obj(a[0], a[1], a[2:] or None, diff='-d' in sys.argv)
    from . import scopes; scopes.attach(a[0], a[1], r, cache=False, tables=('all' if a[2:] else True) if '--sites' in sys.argv else False)
    print(fmt(r, v='-v' in sys.argv, only_bad='-q' in sys.argv, calls='-d' in sys.argv or '--calls' in sys.argv, sites='--sites' in sys.argv))
