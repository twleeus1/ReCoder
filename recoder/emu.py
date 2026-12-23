"""A small concrete emulator for ARM code (A32 and Thumb-2, VFP) - the engine of `recoder exec` (execcmp.py).

It runs ONE function of an ELF file (a linked file or a relocatable .o) on concrete inputs and stops at every call that leaves the
function: the caller of run() answers those calls (a model of the C library, a stub that returns what the world says - emulib.py).
Nothing of the program runs natively and no file, device or network is touched.

  img = Image(path)                 the file laid out in memory: segments (linked) or sections with their relocations applied (.o),
                                    function / object symbols, PLT and IRELATIVE slots named, float ABI and instruction set from the
                                    build attributes
  cpu = Cpu(img, stack=..., heap=...)
  cpu.reset(junk)                   memory back to the image (an undo journal - the image is not copied per run), stack and
                                    registers filled with a junk pattern (what an uninitialised read sees; two patterns tell whether
                                    a run depends on one)
  st = cpu.run(name, hook)          -> status: 'ok' | 'steps' | 'fault: ...' | 'unhandled: ...' | 'exit: ...'
                                    hook(cpu, name, addr) answers a call that leaves the function (sets r0 ...; raises Stop)

What is modelled: the integer instruction set of ARMv5T..ARMv7-A in both states (conditional execution, IT blocks, interworking,
table branches, load/store multiple, exclusive access as plain access - one thread), VFPv2/v3 scalar arithmetic in single and double
precision (the registers are kept as raw bits; a NaN keeps its payload through moves), the TLS register read. Not modelled: NEON,
saturating arithmetic, system instructions - an instruction that is not modelled stops the run with 'unhandled' (never guessed).
Requires capstone and pyelftools (the same optional packages as lint)."""
import struct, re, math, bisect, mmap
from time import time as _time

try:
    import capstone as _cs
    from capstone import arm as A
    from elftools.elf.elffile import ELFFile
    HAVE = True
except Exception as _e:                                 # reported by the command (`recoder exec` needs them), not at import
    HAVE = False; _cs = A = ELFFile = None

M32 = 0xffffffff
_FT = ('STT_FUNC', 'STT_GNU_IFUNC', 'STT_LOOS')              # function symbols (pyelftools names an indirect function STT_LOOS)
M64 = (1 << 64) - 1
TAIL = 256                                              # instructions run beyond the step limit (see Cpu.stopinfo)
RET = 0xfffe0000                                        # return address given to the function under test
STACK_TOP = 0x7f000000
ARGAREA = 0x10000                                       # bytes above the entry sp (incoming stack arguments, a struct passed by value)
HEAP0 = 0x60000000
INBUF0 = 0x50000000
CALLBACKS0 = 0x4e000000                                 # the callbacks of a world (16 bytes each)
TLS0 = 0x58000000
_U32 = struct.Struct('<I').unpack_from
_P32 = struct.Struct('<I').pack_into
_U16 = struct.Struct('<H').unpack_from
_F32 = struct.Struct('<f'); _F64 = struct.Struct('<d'); _I32 = struct.Struct('<I'); _I64 = struct.Struct('<Q')

def s32(v):
    v &= M32
    return v - (1 << 32) if v & 0x80000000 else v
def f2u(x):
    try: return _I32.unpack(_F32.pack(x))[0]
    except OverflowError: return 0x7f800000 if x > 0 else 0xff800000
def u2f(u): return _F32.unpack(_I32.pack(u & M32))[0]
def d2u(x): return _I64.unpack(_F64.pack(x))[0]
def u2d(u): return _F64.unpack(_I64.pack(u & M64))[0]

class Stop(Exception):
    """The run ends: Stop(kind, detail) - kind 'exit' (a call that does not return), 'fault', 'unhandled', 'steps', 'limit'."""
    def __init__(self, kind, detail=''): Exception.__init__(self, kind, detail); self.kind = kind; self.detail = detail

_CLONE = re.compile(r'\.(constprop|part|isra|cold|lto_priv|localalias)(\.\d+)?')
_VENEER = re.compile(r'^__(.+)_(veneer|from_thumb|from_arm)$')
def norm_name(n):
    """Symbol name for comparing two builds: clone suffixes, linker veneers and the numbers of static locals dropped."""
    m = _VENEER.match(n)
    if m: n = m.group(1)
    return _CLONE.sub('', n)
def clone_of(n):
    """The clone kinds in a symbol name ('constprop', 'isra', 'part'): a clone may take other arguments than its function."""
    return tuple(sorted(set(k for k, _ in _CLONE.findall(n) if k in ('constprop', 'isra', 'part'))))

# ================================================================ memory
BIG = 16 << 20
LEND = 8 << 20          # address space a .o keeps for objects of its linked peer that a hook asks for by name (Image.lend)
class Region:
    __slots__ = ('lo', 'hi', 'd', 'name', 'ro', 'track')
    def __init__(self, lo, size, data, name, ro, track):
        self.lo = lo; self.hi = lo + size; self.name = name; self.ro = ro; self.track = track
        self.d = mmap.mmap(-1, size) if size > BIG else bytearray(size)       # (a large zero-filled segment costs no memory until it is touched)
        self.d[:len(data)] = data

class Mem:
    """Address space: a few regions of bytes. Writes to tracked regions go to an undo journal (reset without copying the image; the
    journal is also what tells which bytes a stretch of the run changed)."""
    def __init__(self): self.regs = []; self.j = []; self.last = None
    def add(self, lo, size, data=b'', name='', ro=False, track=True):
        g = Region(lo, size, data, name, ro, track); self.regs.append(g)
        if self.last is None: self.last = g
        return g
    def find(self, a, n=1):
        for g in self.regs:
            if g.lo <= a and a + n <= g.hi: self.last = g; return g
        raise Stop('fault', 'address 0x%x' % (a & M32))
    def region(self, a):
        for g in self.regs:
            if g.lo <= a < g.hi: return g
        return None
    def rd(self, a, n):
        g = self.last
        if not (g.lo <= a and a + n <= g.hi): g = self.find(a, n)
        o = a - g.lo; return bytes(g.d[o:o + n])
    def wr(self, a, bs, force=False):
        n = len(bs)
        if not n: return
        g = self.last
        if not (g.lo <= a and a + n <= g.hi): g = self.find(a, n)
        if g.ro and not force: raise Stop('fault', 'write to read-only 0x%x' % a)
        o = a - g.lo
        if g.track: self.j.append((g, o, bytes(g.d[o:o + n])))
        g.d[o:o + n] = bs
    def r32(self, a):
        g = self.last
        if not (g.lo <= a and a + 4 <= g.hi): g = self.find(a, 4)
        return _U32(g.d, a - g.lo)[0]
    def w32(self, a, v, force=False): self.wr(a, _I32.pack(v & M32), force)
    def r8(self, a): return self.rd(a, 1)[0]
    def cstr(self, a, mx=4096):
        """Bytes of the NUL-terminated string at a (without the NUL) or None (unmapped, or no NUL within mx bytes)."""
        g = self.region(a)
        if g is None: return None
        o = a - g.lo; e = g.d.find(b'\0', o, min(len(g.d), o + mx + 1))
        return bytes(g.d[o:e]) if e >= 0 else None
    def undo(self, upto=0):
        j = self.j
        for g, o, old in reversed(j[upto:]): g.d[o:o + len(old)] = old
        del j[upto:]
    def changed(self, mark):
        """The words that differ from their content at journal position mark -> {aligned address: (bytes before, bytes now)} (tracked
        regions; a byte written back to what it was is no change). Large writes are compared block by block, not byte by byte."""
        first = {}; big = []                                # address -> byte before (small writes); (region, offset, bytes before) of large ones, in order
        for g, o, old in self.j[mark:]:
            n = len(old)
            if n > 64: big.append((g, o, old)); continue
            base = g.lo + o; cov = [(bo, bo + len(bold)) for bg, bo, bold in big if bg is g and bo < o + n and o < bo + len(bold)]
            for k in range(n):
                a = base + k
                if a not in first and not any(lo <= o + k < hi for lo, hi in cov): first[a] = old[k]
        def before(a):                                      # the byte at a when the stretch began: the earliest write there tells
            if a in first: return first[a]
            for g, o, old in big:
                if g.lo + o <= a < g.lo + o + len(old): return old[a - g.lo - o]
            return None
        cand = set()
        for a, b in first.items():
            g = self.region(a)
            if g.d[a - g.lo] != b: cand.add(a & ~3)
        for g, o, old in big:
            n = len(old); cur = bytes(g.d[o:o + n])
            if cur == old: continue
            for k in range(0, n, 256):
                if cur[k:k + 256] == old[k:k + 256]: continue
                for q in range(k, min(k + 256, n)):
                    if cur[q] != old[q]: cand.add((g.lo + o + q) & ~3)
        out = {}
        for w in cand:
            g = self.region(w); o = w - g.lo; now = bytes(g.d[o:o + 4])
            was = bytes(now[k] if (b := before(w + k)) is None else b for k in range(len(now)))
            if was != now: out[w] = (was, now)
        return out

# ================================================================ the ELF file in memory
R_ABS32, R_REL32, R_PC24, R_THM_CALL, R_GLOB_DAT, R_JUMP_SLOT, R_RELATIVE, R_GOTOFF, R_BASE_PREL, R_GOT_BREL, R_CALL, R_JUMP24, R_THM_JUMP24, R_TARGET1, R_V4BX, R_TARGET2, R_PREL31, \
    R_MOVW, R_MOVT, R_THM_MOVW, R_THM_MOVT, R_THM_JUMP19, R_GOT_PREL, R_IRELATIVE, R_NONE, R_COPY, R_THM_JUMP11, R_THM_JUMP8, R_PLT32 = 2, 3, 1, 10, 21, 22, 23, 24, 25, 26, 28, 29, 30, 38, 40, 41, 42, 43, 44, 47, 48, 51, 96, 160, 0, 20, 102, 103, 27

def is_rel(path):
    """Is the file a relocatable ELF object (e_type ET_REL) - read from its header alone."""
    try:
        with open(path, 'rb') as f: h = f.read(18)
        return h[:4] == b'\x7fELF' and len(h) == 18 and struct.unpack('<H' if h[5] == 1 else '>H', h[16:18])[0] == 1
    except OSError: return False

class Image:
    """An ELF file laid out at addresses. Linked file: its PT_LOAD segments (a shared object is moved up and its dynamic relocations
    applied). Relocatable file: its allocated sections one after the other, COMMON symbols, relocations applied; a symbol that is not
    defined gets a slot in the 'outside' area (functions: an address that is a call out; data: a zeroed block).
    names: address -> function name for everything a call can reach (functions, PLT and IRELATIVE slots, the outside area).
    peer (for a relocatable file): the linked file it is compared with. What the object leaves open is settled as that file has it:
    a weak reference the linked file resolved (`pthread_cancel` - the test by which libstdc++ tells a threaded program) is an address
    here too, not 0, and a name without a type that is a function there is a function here (a thread entry whose address is only
    passed on). Read alone, the object took the other branch at every such test and named the function as an object."""
    def __init__(self, path, peer=None):
        if not HAVE: raise RuntimeError('recoder exec needs the Python packages capstone and pyelftools (pip install "recoder[exec]")')
        self.path = path; f = ELFFile(open(path, 'rb')); self.elf = f; self.peer = peer if (peer is not None and not peer.rel) else None
        if f['e_machine'] != 'EM_ARM': raise ValueError('%s: not an ARM ELF file (%s)' % (path, f['e_machine']))
        self.rel = f['e_type'] == 'ET_REL'
        self.segs = []                                  # (addr, size, data, read-only, name)
        self.funcs = {}; self.fsyms = []                # name -> (addr, size, thumb); [(addr, size, name)] sorted
        self.names = {}                                 # addr -> name of a function
        self.objs = []                                  # (addr, size, name) of data objects, sorted
        self.secs = []                                  # (addr, size, name, flags)
        self.maps = []                                  # mapping symbols (addr, '$a' | '$t' | '$d'), sorted
        self.ext = {}; self.extdata = {}                # name -> address in the outside area
        self.extsize = {}                               # name -> bytes of an outside object that is not the 1 KB every other one gets (xsize)
        self.tramp = []                                 # (lo, hi) of .plt / .iplt: code that only passes a call on
        self.notes = []; self._nk = {}; self.nosize = set()
        self.hard = self._hardfp(f); self.arch = self._attr(f, 'TAG_CPU_NAME') or ''
        if self.rel: self._load_rel(f)
        else: self._load_linked(f)
        fs = sorted((a, n) for n, (a, s, t) in self.funcs.items()); starts = sorted({a for a, n in fs})
        for a, n in fs:                                   # a function symbol without a size (assembly): it runs up to the next function, 4 KB at most
            if not self.funcs[n][1]:
                k = bisect.bisect_right(starts, a); sec = self.sec_at(a)
                end = min(starts[k] if k < len(starts) else a + 0x1000, a + 0x1000, (sec[1] + next(sz for lo, sz, nm, fl in self.secs if lo == sec[1])) if sec else a)
                if end > a: self.funcs[n] = (a, end - a, self.funcs[n][2]); self.nosize.add(n)
        have = {a for a, m in self.maps}                  # a function of an object whose mapping symbols were stripped: its start is code whatever the last mark before it says
        if self.maps: self.maps += [(a, '$t' if t else '$a') for n, (a, s, t) in self.funcs.items() if s and a not in have and n not in self.nosize]
        self.fsyms = sorted((a, s, n) for n, (a, s, t) in self.funcs.items()); self.objs.sort(); self.maps.sort()
        self._fa = [x[0] for x in self.fsyms]; self._oa = [x[0] for x in self.objs]; self._ma = [x[0] for x in self.maps]
        # targets for function pointers a world plants (calls out named callback<k>): at one address for every file, so that a word of a
        # world that holds one is the same number in both builds (a byte of it stored back, a compare with it - two files of another
        # size, a linked file against a .o, would see two numbers); behind the file only when that address is taken
        top = (max([a + s for a, s, _, _, _ in self.segs] + [0x10000]) + 0xfff) & ~0xfff
        cb = CALLBACKS0 if all(a + s <= CALLBACKS0 or a >= CALLBACKS0 + 0x1000 for a, s, _, _, _ in self.segs) else top
        self.segs.append((cb, 0x1000, b'', False, 'outside')); self.callbacks = [cb + 16 * k for k in range(16)]
        for k, a in enumerate(self.callbacks): self.names[a] = self.ext['callback%d' % k] = 'callback%d' % k; self.ext['callback%d' % k] = a
        self.lo = min(a for a, _, _, _, _ in self.segs); self.end = top if cb == CALLBACKS0 else cb + 0x1000
        self.extlo = min([a for n, a in self.ext.items() if not (cb == CALLBACKS0 and n.startswith('callback'))] + list(self.extdata.values()) + [self.end])

    def xsize(self, name):
        """Bytes of the block an outside object has (extdata): 1 KB, or - in a .o read with its linked peer - the size of the object there."""
        return self.extsize.get(name, 0x400)
    def bytes_at(self, a, n):
        """n bytes of the file at address a (the zero-filled tail of a segment as zeros), or None where the file has nothing."""
        for lo, sz, d, ro, nm in self.segs:
            if lo <= a and a + n <= lo + sz: b = bytes(d[a - lo:a - lo + n]); return b + bytes(n - len(b))
        return None
    def _peer_object(self, name):
        """(A .o read with its linked peer.) An object of another unit as the linked file has it -> (bytes of its block, its bytes there):
        as large as the object (1 KB - 1 MB), with the values it starts with - a table of numbers, a default - except the words that
        are addresses of that file, which mean nothing in this one and stay 0. Without it every such object was 1 KB of zeros here: a
        member behind the first kilobyte was other memory, and a world that leaves a global as the file has it differed between the builds."""
        p = self.peer; a = p.find_obj(name); o = p.obj_at(a) if a is not None else None
        if o is None or o[1] != a or not o[2]: return 0x400, b''
        n = min(o[2], 1 << 20); data = p.bytes_at(a, n)
        if data is None or not data.strip(b'\0'): return max(0x400, (n + 0x3ff) & ~0x3ff), b''
        spans = sorted((lo, lo + sz) for lo, sz, d, ro, nm in p.segs); b = bytearray(data)
        for i in range(0, n - 3, 4):
            w = _U32(b, i)[0]
            if w >= 0x1000 and any(lo <= w < hi for lo, hi in spans): _P32(b, i, 0)
        return max(0x400, (n + 0x3ff) & ~0x3ff), bytes(b)

    _lend = None
    def lend(self, name):
        """(A .o read with its linked peer.) The address of a zeroed block for an object the linked file has and this object does not
        mention, or None. A hook that sets up a world by symbol name - a table planted at a global of another unit - then makes the
        same blocks in both builds; without it the block was left out here, the heap blocks behind it were numbered otherwise and the
        two builds ran in two worlds. The block is as large as the object there (at least 1 KB, at most 1 MB)."""
        p = self.peer
        if p is None or self._lend is None or name == '_GLOBAL_OFFSET_TABLE_': return None      # (the table of the linker is no object of the program)
        if name in self.extdata: return self.extdata[name]
        a = p.find_obj(name); o = p.obj_at(a) if a is not None else None
        if a is None: return None
        size = (max(0x400, min(o[2] if (o is not None and o[1] == a) else 0x400, 1 << 20)) + 15) & ~15
        if self._lend[0] + size > self._lend[1]: return None
        q = self._lend[0]; self._lend[0] += size; self.extdata[name] = q
        if size != 0x400: self.extsize[name] = size
        return q

    def knows(self, name):
        """What this file has under a name: 'fn' a function it defines or calls outside itself, 'obj' an object it defines or refers
        to outside itself, None nothing."""
        if name in self.funcs or name in self.ext: return 'fn'
        if name in self.extdata or self.find_obj(name) is not None: return 'obj'
        return None

    # ---- attributes
    @staticmethod
    def _attr(f, tag):
        try:
            for s in f.iter_sections():
                if s['sh_type'] != 'SHT_ARM_ATTRIBUTES': continue
                for ss in s.iter_subsections():
                    for sss in ss.iter_subsubsections():
                        for a in sss.iter_attributes():
                            if a.tag == tag: return a.value
        except Exception: pass
        return None
    def _hardfp(self, f):
        """Floating-point arguments in VFP registers? Tag_ABI_VFP_args of the build attributes, else the float-ABI bits of e_flags."""
        v = self._attr(f, 'TAG_ABI_VFP_ARGS')
        if v is not None: return v == 1
        if f['e_flags'] & 0x600: return bool(f['e_flags'] & 0x400)
        return False

    # ---- symbols
    def _sym(self, name, addr, size, typ, bind, defined=True, absolute=False):
        if '@' in name: name = name.split('@', 1)[0]      # (a symbol version of the linked file - `name@@VERSION` - is no part of the name: a .o has the plain name)
        if name[:1] == '$':
            if name[:2] in ('$a', '$t', '$d'): self.maps.append((addr, name[:2]))
            return
        if not defined or not name: return
        if typ in _FT:
            a = addr & ~1; old = self.funcs.get(name)
            if old is None or (size and not old[1]): self.funcs[name] = (a, size, addr & 1)
            k = (len(name) - len(name.lstrip('_')), name.startswith('_IO_'), bind == 'STB_LOCAL', len(name), name)     # of the aliases at one address the plainest name
            if a not in self._nk or k < self._nk[a]: self._nk[a] = k; self.names[a] = name
        elif typ in ('STT_OBJECT', 'STT_TLS', 'STT_COMMON') and size: self.objs.append((addr, size, name))
        elif typ == 'STT_NOTYPE' and bind != 'STB_LOCAL' and not size and name not in self.funcs and not absolute: self.names.setdefault(addr & ~1, name)
        # (an absolute symbol - SHN_ABS: a flag of the C library with the value 1 - is a number, no place of
        #  the file: it names no address. Taken as one it gave address 0 a name in the linked file, and a call through a pointer
        #  that holds 1 - a Thumb jump to 0 - was a call of that symbol there and a fault in an object, which has no such symbol)

    def _load_linked(self, f):
        dyn = f['e_type'] == 'ET_DYN'; lo = min([s['p_vaddr'] for s in f.iter_segments() if s['p_type'] == 'PT_LOAD'] or [0])
        bias = self.bias = 0x400000 if (dyn and lo < 0x10000) else 0
        for s in f.iter_segments():
            if s['p_type'] == 'PT_LOAD': self.segs.append((s['p_vaddr'] + bias, s['p_memsz'], s.data(), not (s['p_flags'] & 2), 'seg'))
        for x in f.iter_sections():
            if x['sh_addr'] and x['sh_flags'] & 2:
                self.secs.append((x['sh_addr'] + bias, x['sh_size'], x.name, x['sh_flags']))
                if x.name in ('.plt', '.iplt'): self.tramp.append((x['sh_addr'] + bias, x['sh_addr'] + bias + x['sh_size']))
        xsec = {i for i, x in enumerate(f.iter_sections()) if x['sh_flags'] & 4}
        for tn in ('.symtab', '.dynsym'):
            st = f.get_section_by_name(tn)
            if st is None: continue
            for s in st.iter_symbols():
                if s.name[:1] == '$' and s['st_shndx'] not in xsec: continue        # (a mapping symbol of a section that is no code - debug frames - says nothing about code)
                self._sym(s.name, s['st_value'] + (bias if s['st_shndx'] not in ('SHN_UNDEF', 'SHN_ABS') else 0), s['st_size'], s['st_info']['type'], s['st_info']['bind'], s['st_shndx'] != 'SHN_UNDEF', s['st_shndx'] == 'SHN_ABS')
        self.patch = []                                 # (address, word) written over the image: GOT slots of calls that leave the file
        nx = [(max([a + s for a, s, _, _, _ in self.segs] + [0]) + 0xffff) & ~0xffff]
        def slot(name, data=False):
            d = self.extdata if data else self.ext
            if name not in d:
                d[name] = nx[0]; nx[0] += 0x400 if data else 16
                if not data: self.names[d[name]] = name
            return d[name]
        for rs in f.iter_sections():
            if rs['sh_type'] != 'SHT_REL' or not (rs['sh_flags'] & 2 or rs.name in ('.rel.dyn', '.rel.plt', '.rel.iplt')): continue
            st = f.get_section(rs['sh_link']) if rs['sh_link'] else None
            for r in rs.iter_relocations():
                t = r['r_info_type']; p = r['r_offset'] + bias; sy = st.get_symbol(r['r_info_sym']) if (st is not None and r['r_info_sym']) else None
                if t == R_IRELATIVE:                    # the slot holds the resolver: a call through it is a call of the function the resolver stands for
                    res = self._word(p) & ~1; nm = self._ifunc_name(f, res)
                    self.patch.append((p, slot(nm or 'ifunc?')))
                elif t in (R_JUMP_SLOT, R_GLOB_DAT, R_ABS32) and sy is not None:
                    if sy['st_shndx'] != 'SHN_UNDEF':
                        if dyn: self.patch.append((p, (sy['st_value'] + bias + (self._word(p) if t == R_ABS32 else 0)) & M32))
                    else:
                        fn = t == R_JUMP_SLOT or sy['st_info']['type'] in _FT
                        self.patch.append((p, slot(sy.name, data=not fn)))
                elif t == R_RELATIVE and dyn: self.patch.append((p, (self._word(p) + bias) & M32))
        self.extend = nx[0]
        if self.ext or self.extdata: self.segs.append((self._extlo(), nx[0] - self._extlo(), b'', False, 'outside'))

    def _extlo(self): return (max([a + s for a, s, _, _, n in self.segs if n != 'outside'] + [0]) + 0xffff) & ~0xffff
    def _word(self, a):
        for lo, sz, data, ro, nm in self.segs:
            if lo <= a and a + 4 <= lo + len(data): return _U32(data, a - lo)[0]
        return 0
    def _ifunc_name(self, f, res):
        st = f.get_section_by_name('.symtab'); best = None
        if st is None: return None
        for s in st.iter_symbols():
            if (s['st_value'] & ~1) == res and s.name[:1] != '$' and s['st_info']['type'] in _FT:
                if s['st_info']['type'] != 'STT_FUNC' and s['st_info']['bind'] != 'STB_LOCAL': return s.name.split('@', 1)[0]
                best = best or s.name.split('@', 1)[0]
        return best

    def _load_rel(self, f):
        base = 0x10000; addr = base; where = {}; self.bias = 0; self.patch = []
        secs = list(f.iter_sections())
        st = f.get_section_by_name('.symtab'); symaddr = {}; common = []
        syms = list(st.iter_symbols()) if st is not None else []
        # the sections in three groups - code, other data of the file, zero-filled data - with the slots of the outside functions
        # right behind the code: a call (`bl`: +-16 MB in Thumb) reaches its target whatever the size of the data (a large .bss
        # between the code and the slots made every call out of a big C++ object a call through a wild address)
        grp = lambda x: 0 if x['sh_flags'] & 4 else (2 if x['sh_type'] == 'SHT_NOBITS' else 1)
        near = [0, 0]
        for g in (0, 1, 2):
            for i, x in enumerate(secs):
                if grp(x) != g: continue
                if not (x['sh_flags'] & 2) or x['sh_type'] not in ('SHT_PROGBITS', 'SHT_NOBITS', 'SHT_INIT_ARRAY', 'SHT_FINI_ARRAY', 'SHT_ARM_EXIDX') or not x['sh_size']:
                    if x['sh_flags'] & 2: where[i] = addr
                    continue
                al = max(x['sh_addralign'], 4); addr = (addr + al - 1) & ~(al - 1); where[i] = addr
                data = x.data() if x['sh_type'] != 'SHT_NOBITS' else b''
                self.segs.append((addr, x['sh_size'], data, not (x['sh_flags'] & 1), x.name)); self.secs.append((addr, x['sh_size'], x.name, x['sh_flags']))
                addr += x['sh_size']
            if g == 0:
                n_ = sum(1 for s in syms if s['st_shndx'] == 'SHN_UNDEF' and s.name)
                if n_:
                    addr = (addr + 0xfff) & ~0xfff; near = [addr, addr + ((16 * n_ + 0xfff) & ~0xfff)]
                    self.segs.append((addr, near[1] - addr, b'', False, 'outside')); addr = near[1]
        for k, s in enumerate(syms):
            sh = s['st_shndx']
            if isinstance(sh, int) and sh in where:
                if s.name[:1] == '$' and not secs[sh]['sh_flags'] & 4: continue
                a = where[sh] + s['st_value']; symaddr[k] = a
                self._sym(s.name, a, s['st_size'], s['st_info']['type'], s['st_info']['bind'])
            elif sh == 'SHN_COMMON': common.append((k, s))
            elif sh == 'SHN_ABS': symaddr[k] = s['st_value']
        addr = (addr + 15) & ~15; c0 = addr
        for k, s in common:
            al = max(s['st_value'], 1); addr = (addr + al - 1) & ~(al - 1); symaddr[k] = addr
            self.objs.append((addr, s['st_size'], s.name)); addr += s['st_size']
        if addr > c0: self.segs.append((c0, addr - c0, b'', False, 'COMMON')); self.secs.append((c0, addr - c0, '.bss', 3))
        e0 = (addr + 0xfff) & ~0xfff; nx = [e0]; got = {}; gotw = []
        peer = self.peer; pk = {}; init = []               # init: (address, bytes) of outside objects that start with the values the peer has
        def known(name):                                    # what the linked file of the comparison has under the name ('fn' / 'obj' / None)
            if peer is None: return None
            if name not in pk: pk[name] = peer.knows(name)
            return pk[name]
        def outside(k):
            s = syms[k]; fn = s['st_info']['type'] in _FT or (s['st_info']['type'] == 'STT_NOTYPE' and (k in called or known(s.name) == 'fn'))
            d = self.ext if fn else self.extdata
            if s.name not in d:
                if fn and near[0] + 16 <= near[1]: d[s.name] = near[0]; near[0] += 16
                elif fn: d[s.name] = nx[0]; nx[0] += 16
                else:                                       # an object of another unit: 1 KB of zeros, or what the linked peer has under the name
                    size, data = self._peer_object(s.name) if peer is not None else (0x400, b'')
                    d[s.name] = nx[0]; nx[0] += size
                    if size != 0x400: self.extsize[s.name] = size
                    if data: init.append((d[s.name], data))
                if fn: self.names[d[s.name]] = s.name
            return d[s.name]
        rels = []
        for rs in secs:
            if rs['sh_type'] != 'SHT_REL' or rs['sh_info'] not in where: continue
            for r in rs.iter_relocations(): rels.append((where[rs['sh_info']] + r['r_offset'], r['r_info_type'], r['r_info_sym'], rs.name))
        called = {k for p, t, k, _ in rels if t in (R_CALL, R_JUMP24, R_PC24, R_PLT32, R_THM_CALL, R_THM_JUMP24, R_THM_JUMP19)}
        # a section is copied (to have its relocations applied) when a relocation points into it - never a zero-filled one as a whole:
        # a .bss of hundreds of megabytes stays a size, as the zero-filled tail of a segment of a linked file does (materialised it
        # cost its size in every process, twice while loading, and the processes of a run met their memory limit)
        buf = {}; meta = {a: (sz, d) for a, sz, d, ro, nm in self.segs}; los = sorted(meta)
        def at(p):
            lo = los[bisect.bisect_right(los, p) - 1]
            if lo not in buf: sz, d = meta[lo]; buf[lo] = bytearray(d) + bytearray(sz - len(d))
            return buf[lo], p - lo
        gotbase = [None]
        for p, t, k, rn in rels:
            if t in (R_NONE, R_V4BX): continue
            S = symaddr.get(k); th = 0
            if S is None: S = 0 if (syms[k]['st_info']['bind'] == 'STB_WEAK' and k not in called and not known(syms[k].name)) else outside(k)
            else: th = 1 if (syms[k]['st_info']['type'] in _FT and syms[k]['st_value'] & 1) else 0; S &= ~1 if th else M32
            b, o = at(p)
            if t in (R_ABS32, R_TARGET1): _P32(b, o, (_U32(b, o)[0] + (S | th)) & M32)
            elif t == R_REL32: _P32(b, o, (_U32(b, o)[0] + (S | th) - p) & M32)
            elif t == R_PREL31:
                w = _U32(b, o)[0]; ad = (w & 0x7fffffff) - (0x80000000 if w & 0x40000000 else 0)
                _P32(b, o, (w & 0x80000000) | ((ad + (S | th) - p) & 0x7fffffff))
            elif t in (R_CALL, R_JUMP24, R_PC24, R_PLT32):
                w = _U32(b, o)[0]; ad = ((w & 0xffffff) << 2); ad -= (1 << 26) if ad & (1 << 25) else 0
                off = S + ad - p
                if th and t == R_CALL: w = 0xfa000000 | ((off >> 1) & 1) << 24 | (w & 0); w |= (off >> 2) & 0xffffff   # bl -> blx: the callee is Thumb
                else: w = (w & 0xff000000) | ((off >> 2) & 0xffffff)
                _P32(b, o, w)
            elif t in (R_THM_CALL, R_THM_JUMP24):
                hi, lo_ = _U16(b, o)[0], _U16(b, o + 2)[0]
                s_ = (hi >> 10) & 1; j1 = (lo_ >> 13) & 1; j2 = (lo_ >> 11) & 1
                ad = (s_ << 24) | ((~(j1 ^ s_) & 1) << 23) | ((~(j2 ^ s_) & 1) << 22) | ((hi & 0x3ff) << 12) | ((lo_ & 0x7ff) << 1); ad -= (1 << 25) if s_ else 0
                arm = (syms[k]['st_info']['type'] in _FT and symaddr.get(k) is not None and not th and t == R_THM_CALL)
                off = S + ad - (p if not arm else (p & ~3))
                s_ = (off >> 24) & 1; i1 = (off >> 23) & 1; i2 = (off >> 22) & 1
                hi = (hi & 0xf800) | (s_ << 10) | ((off >> 12) & 0x3ff)
                lo_ = (lo_ & 0xd000) | ((~(i1 ^ s_) & 1) << 13) | ((~(i2 ^ s_) & 1) << 11) | ((off >> 1) & 0x7ff)
                if arm: lo_ &= ~0x1001                                                                                 # bl -> blx: the callee is ARM
                struct.pack_into('<HH', b, o, hi, lo_)
            elif t in (R_MOVW, R_MOVT):
                w = _U32(b, o)[0]; ad = ((w >> 4) & 0xf000) | (w & 0xfff); ad -= 0x10000 if ad & 0x8000 else 0
                v = (S + ad) | th; v = (v >> 16) if t == R_MOVT else v
                _P32(b, o, (w & 0xfff0f000) | ((v & 0xf000) << 4) | (v & 0xfff))
            elif t in (R_THM_MOVW, R_THM_MOVT):
                hi, lo_ = _U16(b, o)[0], _U16(b, o + 2)[0]
                ad = ((hi & 0xf) << 12) | ((hi >> 10 & 1) << 11) | ((lo_ >> 12 & 7) << 8) | (lo_ & 0xff); ad -= 0x10000 if ad & 0x8000 else 0
                v = (S + ad) | th; v = (v >> 16) if t == R_THM_MOVT else v
                hi = (hi & 0xfbf0) | ((v >> 12) & 0xf) | (((v >> 11) & 1) << 10); lo_ = (lo_ & 0x8f00) | (((v >> 8) & 7) << 12) | (v & 0xff)
                struct.pack_into('<HH', b, o, hi, lo_)
            elif t in (R_GOT_BREL, R_GOT_PREL, R_TARGET2, R_BASE_PREL, R_GOTOFF):
                if gotbase[0] is None: gotbase[0] = nx[0] = (nx[0] + 0x3ff) & ~0x3ff; nx[0] += 0x2000
                if t == R_BASE_PREL: _P32(b, o, (_U32(b, o)[0] + gotbase[0] - p) & M32)
                elif t == R_GOTOFF: _P32(b, o, (_U32(b, o)[0] + (S | th) - gotbase[0]) & M32)
                else:
                    if k not in got:
                        got[k] = gotbase[0] + 4 * len(got); gotw.append((got[k], S | th))
                        if 4 * len(got) > 0x2000: raise ValueError('%s: more GOT entries than the scratch table holds' % self.path)
                    _P32(b, o, (_U32(b, o)[0] + got[k] - (gotbase[0] if t == R_GOT_BREL else p)) & M32)
            else:
                self.notes.append('relocation type %d (%s) is not applied' % (t, rn))
        self.segs = [(a, sz, bytes(buf[a]) if a in buf else d, ro, nm) for a, sz, d, ro, nm in self.segs]
        if nx[0] > e0:
            ob = bytearray(nx[0] - e0)
            for a, bs in init: ob[a - e0:a - e0 + len(bs)] = bs
            for a, v in gotw: _P32(ob, a - e0, v & M32)
            self.segs.append((e0, nx[0] - e0, bytes(ob), False, 'outside'))
        if peer is not None:                                # room for the objects of the linked file that a hook asks for by name (lend)
            l0 = (max(nx[0], e0) + 0xfff) & ~0xfff; self._lend = [l0, l0 + LEND]
            self.segs.append((l0, LEND, b'', False, 'outside')); nx[0] = l0 + LEND
        self.extend = nx[0]

    # ---- lookups
    def func_at(self, a):
        """(name, start, size) of the function that contains address a, or None."""
        i = bisect.bisect_right(self._fa, a) - 1
        while i >= 0:
            lo, sz, nm = self.fsyms[i]
            if lo <= a < lo + max(sz, 1): return nm, lo, sz
            if a - lo > 0x100000: break
            i -= 1
        return None
    def obj_at(self, a):
        i = bisect.bisect_right(self._oa, a) - 1
        while i >= 0 and i > bisect.bisect_right(self._oa, a) - 6:
            lo, sz, nm = self.objs[i]
            if lo <= a < lo + sz: return nm, lo, sz
            i -= 1
        return None
    def sec_at(self, a):
        for lo, sz, nm, fl in self.secs:
            if lo <= a < lo + sz: return nm, lo, fl
        return None
    def is_data(self, a):
        """Does a mapping symbol say that address a holds data (a literal pool, a jump table)?"""
        i = bisect.bisect_right(self._ma, a) - 1
        return i >= 0 and self.maps[i][1] == '$d'
    def find_obj(self, name):
        """Address of the data object a name stands for, or None: the symbol itself, a static local without its number (`buf` for
        `buf.1234`), a C++ object by its source name (`table` or `ns::table` for `_ZL5table` / `_ZN2ns5tableE`, `count` or `run::count`
        for the static local `_ZZ3runvE5count`). Of several objects with that source name the one whose symbol sorts first."""
        ix = self._oix
        if ix is None:
            ix = self._oix = {}; rest = {}
            for a, sz, n in self.objs:
                ix.setdefault(n, a)
                for k in {re.sub(r'\.\d+$', '', n)} | set(obj_names(n)):
                    if k != n and (k not in rest or n < rest[k][0]): rest[k] = (n, a)
            for n, a in self.extdata.items():
                ix.setdefault(n, a)
                for k in obj_names(n):
                    if k not in rest or n < rest[k][0]: rest[k] = (n, a)
            for k, (n, a) in rest.items(): ix.setdefault(k, a)
        return ix.get(name)
    _oix = None
    def find(self, name):
        """Functions a name stands for: the symbol itself, else the functions whose name without clone suffixes is name, else the
        C++ functions whose source name is name (`set` or `Box::set` for `_ZN3Box3setEi`) -> [symbol name], best first."""
        if name in self.funcs and self.funcs[name][1]: return [name]
        c = [n for n in self.funcs if norm_name(n) == name and self.funcs[n][1]]
        if not c: c = [n for n in self.funcs if self.funcs[n][1] and name in src_names(n)]
        return sorted(c, key=lambda n: (bool(clone_of(n)), len(n), n))

_MGID = re.compile(r'(\d+)')
def src_names(sym):
    """Source names of a mangled C++ function symbol: ('set', 'Box::set') for `_ZN3Box3setEi`, ('run',) for `_ZL3runPv`; () for others."""
    m = re.match(r'_Z(L?)(N?)(K?)', sym)
    if not sym.startswith('_Z'): return ()
    i = m.end(); ids = []
    while i < len(sym) and sym[i].isdigit():
        j = i
        while j < len(sym) and sym[j].isdigit(): j += 1
        n = int(sym[i:j]); ids.append(sym[j:j + n]); i = j + n
        if not m.group(2): break
    if not ids: return ()
    return (ids[-1], '::'.join(ids)) if len(ids) > 1 else (ids[0],)

def obj_names(sym):
    """Source names of a mangled C++ data symbol: ('table',) for `_ZL5table`, ('table', 'ns::table') for `_ZN2ns5tableE`, ('count',
    'run::count') for the static local `_ZZ3runvE5count` (also `_ZZN1A3runEvE5count_0`); () for others (guard variables, virtual tables,
    type information and C names)."""
    if not sym.startswith('_Z') or sym.startswith(('_ZGV', '_ZT', '_ZGR')): return ()
    sym = _CLONE.sub('', sym)
    if sym.startswith('_ZZ'):
        for m in reversed(list(re.finditer(r'E(\d+)', sym))):       # the last `E<length><name>` whose length fits is the object; before it stands the function
            j = m.end(1); n = int(m.group(1)); nm = sym[j:j + n]
            if len(nm) == n and re.fullmatch(r'(_\d*)?', sym[j + n:]) and re.fullmatch(r'[A-Za-z_]\w*', nm):
                fn = src_names('_Z' + sym[3:m.start()]); return (nm,) + ((fn[-1] + '::' + nm,) if fn else ())
        return ()
    return src_names(sym)

# ================================================================ decoder
class Ins:
    __slots__ = ('f', 'cc', 'n', 'a', 'b', 'c', 'd', 'S', 'x', 'txt')
    def __init__(self, f, n, cc=0, a=None, b=None, c=None, d=None, S=False, x=None, txt=''):
        self.f = f; self.n = n; self.cc = cc; self.a = a; self.b = b; self.c = c; self.d = d; self.S = S; self.x = x; self.txt = txt

_CCS = ('', 'eq', 'ne', 'hs', 'lo', 'mi', 'pl', 'vs', 'vc', 'hi', 'ls', 'ge', 'lt', 'gt', 'le', '')
_REG = {}
def _regmap():
    if _REG: return _REG
    for i in range(13): _REG[getattr(A, 'ARM_REG_R%d' % i)] = i
    _REG[A.ARM_REG_SP] = 13; _REG[A.ARM_REG_LR] = 14; _REG[A.ARM_REG_PC] = 15
    for k, v in (('SB', 9), ('SL', 10), ('FP', 11), ('IP', 12)):
        if hasattr(A, 'ARM_REG_' + k): _REG[getattr(A, 'ARM_REG_' + k)] = v
    for i in range(32): _REG[getattr(A, 'ARM_REG_S%d' % i)] = ('s', i)
    for i in range(32): _REG[getattr(A, 'ARM_REG_D%d' % i)] = ('d', i)
    return _REG

SH_NONE, SH_ASR, SH_LSL, SH_LSR, SH_ROR, SH_RRX = 0, 1, 2, 3, 4, 5
def _thumb_plain_imm(v):
    """Thumb-2 modified immediate of the forms that leave the carry alone (a byte, or a byte repeated)."""
    b = v & 0xff
    return v <= 0xff or v == (b << 16 | b) or v == ((v >> 8 & 0xff) << 24 | (v >> 8 & 0xff) << 8) or v == b * 0x01010101

def shift_c(v, st, n, carry):
    """(value, carry out) of a shift by a constant or register amount n (already the amount; 0 with LSL = no shift)."""
    if st == SH_LSL:
        if n == 0: return v, carry
        if n >= 32: return 0, (v & 1) if n == 32 else 0
        return (v << n) & M32, (v >> (32 - n)) & 1
    if st == SH_LSR:
        if n == 0: return v, carry
        if n >= 32: return 0, (v >> 31) if n == 32 else 0
        return v >> n, (v >> (n - 1)) & 1
    if st == SH_ASR:
        if n == 0: return v, carry
        if n >= 32: return (M32 if v & 0x80000000 else 0), v >> 31
        return (s32(v) >> n) & M32, (v >> (n - 1)) & 1
    if st == SH_ROR:
        if n == 0: return v, carry
        n &= 31
        if n == 0: return v, v >> 31
        r = ((v >> n) | (v << (32 - n))) & M32; return r, r >> 31
    if st == SH_RRX: return ((carry << 31) | (v >> 1)) & M32, v & 1
    return v, carry

class Cpu:
    def __init__(self, img, stack=0x100000, heap=0x800000, inbuf=0x200000):
        self.img = img; self.mem = Mem(); self.cache = {}
        for lo, sz, data, ro, nm in img.segs: self.mem.add(lo, sz, data, nm, ro=ro)
        for a, v in getattr(img, 'patch', ()): self.mem.wr(a, _I32.pack(v & M32), force=True)
        self.mem.j.clear()
        self.stack = self.mem.add(STACK_TOP - stack, stack + ARGAREA, b'', 'stack', track=False)
        self.heapr = self.mem.add(HEAP0, heap, b'', 'heap'); self.inr = self.mem.add(INBUF0, inbuf, b'', 'in'); self.tls = self.mem.add(TLS0, 0x1000, b'', 'tls')
        self.md = {0: _cs.Cs(_cs.CS_ARCH_ARM, _cs.CS_MODE_ARM), 1: _cs.Cs(_cs.CS_ARCH_ARM, _cs.CS_MODE_THUMB)}
        for m in self.md.values(): m.detail = True
        _regmap()
        self.r = [0] * 16; self.s = [0] * 64; self.N = self.Z = self.C = self.V = 0; self.fl = (0, 0, 0, 0)
        self.heaps = []; self.hp = HEAP0; self.inbufs = []; self.ip = INBUF0
        self.ranges = []; self.follow = {}; self.cov = set(); self.steps = 0; self.fsteps = 0; self.J = self.JUNK[0]
        self.heaps0 = []; self.hp0 = HEAP0; self.inbufs0 = []; self.ip0 = INBUF0
        self.swept = {}
        xs = [(lo, lo + sz) for lo, sz, nm, fl in img.secs if fl & 4 and nm not in ('.plt', '.iplt')]
        self.xlo = min([lo for lo, hi in xs] + [1 << 32]); self.xhi = max([hi for lo, hi in xs] + [0])
        if any(not (fl & 4) and self.xlo <= lo < self.xhi for lo, sz, nm, fl in img.secs): self.xlo = self.xhi = 0        # data between the code sections: no telling

    # ---- memory helpers
    JUNK = (0xa5a5a5a5, 0x12121212, 0xc3c3c3c3)         # (the second is positive as an integer: a decision on the sign of junk shows too)
    def reset(self, junk=0):
        """Memory back to the state of the last commit; the stack, fresh heap blocks and every register nothing has written hold the
        junk value number `junk` (a byte repeated - never ASCII, never NUL, no mapped address): what an uninitialised read sees."""
        m = self.mem; m.undo(); J = self.J = self.JUNK[junk % len(self.JUNK)]
        self.stack.d[:] = bytes([J & 0xff]) * len(self.stack.d)
        # the heap behind the blocks of the committed state is what it is in a fresh process - zeros - before every run: blocks are
        # written past the journal, so what the last run used is cleared here. What a run reads behind or between its blocks is then
        # not what an earlier run - or an earlier function run by the same process - left there (the result of a function does not
        # depend on what ran before it). A fresh block itself holds junk, as before (malloc).
        top = getattr(self, 'hptop', self.hp0)
        if top > self.hp0: g = self.heapr; g.d[self.hp0 - g.lo:top - g.lo] = bytes(top - self.hp0)
        self.hptop = self.hp0
        self.heaps = list(self.heaps0); self.hp = self.hp0; self.inbufs = list(self.inbufs0); self.ip = self.ip0; self.cov = set(); self.steps = 0; self.fsteps = 0
        self.tail = []; self.incall = self.lastcall = None; self.pc = 0
    def commit(self):
        """What has run so far (static initialisers) becomes the state every reset returns to."""
        self.mem.j.clear(); self.heaps0 = [list(h) for h in self.heaps]; self.hp0 = self.hp; self.inbufs0 = list(self.inbufs); self.ip0 = self.ip
    def sym(self, name):
        """Address of an object or function of the file by name, or None. An object also by its source name: a static local
        `buf.1234` as `buf`, a C++ object `_ZL5table` / `_ZN2ns5tableE` as `table` / `ns::table`, a C++ static local `_ZZ3runvE5count` as
        `count` / `run::count`; a function by its source name as for the command line."""
        img = self.img
        if name in img.funcs: return img.funcs[name][0] | img.funcs[name][2]
        if name in img.extdata: return img.extdata[name]
        a = img.find_obj(name)
        if a is not None: return a
        f = img.find(name)
        if f: return img.funcs[f[0]][0] | img.funcs[f[0]][2]
        return img.lend(name)                               # (a .o compared with a linked file: an object only that file has - Image.lend)
    def malloc(self, n, zero=False):
        n = max(int(n), 0)
        if n > self.heapr.hi - self.hp - 64: return 0
        a = self.hp; sz = (n + 23) & ~7; self.hp += sz; self.heaps.append([a, n, False])
        if self.hp > getattr(self, 'hptop', 0): self.hptop = self.hp
        # the fresh block (with its padding) holds junk, or zeros: written past the undo journal - a block is filled anew whenever it is
        # handed out, so there is nothing to restore, and the fill is no store of the function
        g = self.heapr; o = a - g.lo; g.d[o:o + sz] = (bytes(n) + bytes([self.J & 0xff]) * (sz - n)) if zero else bytes([self.J & 0xff]) * sz
        return a
    def heap_of(self, a):
        for k, (lo, n, fr) in enumerate(self.heaps):
            if lo <= a < lo + max(n, 1) + 8: return k, lo, n
        return None
    def inbuf(self, name, data, size=None):
        if isinstance(data, str): data = data.encode('latin1')
        n = size if size is not None else len(data)
        a = self.ip; self.ip += (n + 23) & ~7
        if self.ip > self.inr.hi: raise Stop('limit', 'input buffers exceed %d bytes' % (self.inr.hi - self.inr.lo))
        self.mem.wr(a, bytes(data)[:n]); self.inbufs.append((name, a, n)); return a

    # ---- decoding
    def sweep(self, lo, hi, thumb):
        """Decode [lo, hi) in address order (data ranges of the mapping symbols skipped) -> the instruction addresses. A Thumb IT block is
        decoded as a whole, so each instruction carries its condition."""
        key = (lo, hi)
        if key in self.swept: return self.swept[key]
        img = self.img; out = []; a = lo; T = thumb
        ma = img._ma; i = bisect.bisect_right(ma, lo) - 1
        marks = [(lo, img.maps[i][1] if i >= 0 else ('$t' if thumb else '$a'))] + [m for m in img.maps[i + 1:bisect.bisect_left(ma, hi)]] + [(hi, 'end')]
        if len(marks) == 2 and not img.maps: marks = None
        if marks is None: spans = [(lo, hi, thumb)]
        else: spans = [(marks[k][0], marks[k + 1][0], marks[k][1] == '$t') for k in range(len(marks) - 1) if marks[k][1] != '$d' and marks[k + 1][0] > marks[k][0]]
        for s, e, T in spans:
            try: data = self.mem.rd(s, e - s)
            except Stop: continue
            a = s
            while a < e:
                n = 0
                for x in self.md[T].disasm(data[a - s:], a):
                    self.cache[x.address | T] = self.mk(x, T); out.append(x.address); n = x.address + x.size - a
                a += n
                if a < e:
                    if marks is None: break               # no mapping symbols: stop at the first undecodable word (a literal pool)
                    a += 2 if T else 4
        self.swept[key] = out; return out

    def decode(self, pc, T):
        try: data = self.mem.rd(pc, 4)
        except Stop:
            try: data = self.mem.rd(pc, 2)
            except Stop: raise Stop('fault', 'execute 0x%x' % pc)
        x = next(self.md[T].disasm(data, pc), None)
        if x is None: raise Stop('unhandled', 'undecodable instruction at 0x%x' % pc)
        if T and x.insn_name() == 'it':
            n = len(x.mnemonic) - 1
            blk = list(self.md[T].disasm(self.mem.rd(pc, 2 + 4 * n), pc, n + 1))
            for y in blk: self.cache[y.address | 1] = self.mk(y, 1)
            return self.cache[pc | 1]
        i = self.cache[pc | T] = self.mk(x, T); return i

    def mk(self, x, T):
        try: return self._mk(x, T)
        except Stop as e: return Ins(_unh, x.size, 0, a=e.detail or (x.mnemonic + ' ' + x.op_str))
        except (KeyError, IndexError, StopIteration): return Ins(_unh, x.size, 0, a=x.mnemonic + ' ' + x.op_str)

    def _mk(self, x, T):
        """capstone instruction -> Ins (handler + operands read once)."""
        nm = x.insn_name(); mn = x.mnemonic; ops = x.operands; cc = x.cc if x.cc not in (0, 15) else 0
        if mn[0] == 'v' or nm[0] == 'f': nm = mn.split('.')[0]; nm = nm[:-2] if (cc and nm.endswith(_CCS[cc])) else nm
        if nm == 'it': return Ins(_nop, x.size)
        head = mn.split('.')[0]
        if cc and head.endswith(_CCS[cc]): head = head[:-2]
        if nm == 'movs': nm = 'mov'                         # (Thumb `movs rd, rm` has an instruction id of its own)
        R = _REG; S = head == nm + 's'; n = x.size; pcv = x.address + (4 if T else 8); txt = mn + ' ' + x.op_str      # (capstone's update_flags is also set for adc / sbc without S)
        def reg(o): return R[o.reg]
        def op2(o):
            """shifter operand -> (kind, ...): 0 imm (value, carry | None) / 1 reg / 2 reg shifted by a constant / 3 reg shifted by a register"""
            if o.type == A.ARM_OP_IMM:
                v = o.imm & M32
                co = None if (v <= 0xff or (T and _thumb_plain_imm(v))) else v >> 31
                return (0, v, co)
            r = R[o.reg]; st = o.shift.type
            if st == 0: return (1, r)
            if st <= 5: return (2, r, st, o.shift.value)
            return (3, r, st - 5, R[o.shift.value])
        def mem(o, post=None):
            """memory operand -> (base, disp, index | -1, shift type, shift amount, sign, literal address | None)"""
            b = R[o.mem.base]; lit = None
            if o.mem.index:
                return (b, 0, R[o.mem.index], o.shift.type if o.shift.type else SH_LSL, o.shift.value if o.shift.type else o.mem.lshift, -1 if o.subtracted else 1, None)
            if b == 15: lit = ((pcv & ~3) + o.mem.disp) & M32
            return (b, o.mem.disp, -1, 0, 0, 1, lit)
        def idx():
            """addressing mode of a load / store -> (mem tuple, mode 0 offset | 1 pre-indexed | 2 post-indexed, post offset operand)"""
            mi = next(k for k, o in enumerate(ops) if o.type == A.ARM_OP_MEM); m_ = mem(ops[mi])
            if mi + 1 < len(ops):
                po = ops[mi + 1]
                return m_, 2, ((0, po.imm) if po.type == A.ARM_OP_IMM else (1, R[po.reg], po.shift.type, po.shift.value, -1 if po.subtracted else 1))
            return m_, (1 if x.writeback else 0), None
        I = lambda f, **kw: Ins(f, n, cc, txt=txt, **kw)
        def rot(a_, b_):                                    # an ARM immediate shown as byte and rotation (`add ip, pc, #0, #12`)
            v = a_.imm & 0xff; r_ = b_.imm & 31; v = ((v >> r_) | (v << (32 - r_))) & M32
            return (0, v, None if not r_ else v >> 31)
        two = len(ops) >= 3 and ops[-1].type == A.ARM_OP_IMM and ops[-2].type == A.ARM_OP_IMM and not T
        if nm in _ALU:
            k = _ALU[nm]
            if two and len(ops) == 4: rd, rn, o2 = reg(ops[0]), reg(ops[1]), rot(ops[2], ops[3])
            elif two: rd = rn = reg(ops[0]); o2 = rot(ops[1], ops[2])
            elif len(ops) == 3: rd, rn, o2 = reg(ops[0]), reg(ops[1]), op2(ops[2])
            else: rd = rn = reg(ops[0]); o2 = op2(ops[1])
            if T and rn == 15 and o2[0] == 0 and nm in ('add', 'sub') and not S:        # adr / addw / subw of pc: Align(pc, 4)
                return I(_movc, a=rd, b=((pcv & ~3) + (o2[1] if nm == 'add' else -o2[1])) & M32)
            return I(_alu, a=rd, b=rn, c=o2, x=k, S=S)
        if nm in ('cmp', 'cmn', 'tst', 'teq'): return I(_cmp, a=reg(ops[0]), c=rot(ops[1], ops[2]) if two else op2(ops[1]), x=('cmp', 'cmn', 'tst', 'teq').index(nm))
        if nm in ('mov', 'mvn'):
            o2 = rot(ops[1], ops[2]) if two else op2(ops[1]); rd = reg(ops[0])
            if isinstance(rd, tuple): raise Stop('unhandled', txt)
            return I(_mov, a=rd, c=o2, x=nm == 'mvn', S=S)
        if nm == 'movw': return I(_movc, a=reg(ops[0]), b=ops[1].imm & 0xffff)
        if nm == 'movt': return I(_movt, a=reg(ops[0]), b=(ops[1].imm & 0xffff) << 16)
        if nm == 'adr': return I(_movc, a=reg(ops[0]), b=((pcv & ~3) + ops[1].imm) & M32)
        if nm in ('lsl', 'lsr', 'asr', 'ror', 'rrx'):
            st = {'lsl': SH_LSL, 'lsr': SH_LSR, 'asr': SH_ASR, 'ror': SH_ROR, 'rrx': SH_RRX}[nm]; rd = reg(ops[0])
            if nm == 'rrx': return I(_mov, a=rd, c=(2, reg(ops[1]), SH_RRX, 1), x=False, S=S)
            if len(ops) == 2:
                o = ops[1]
                if o.type == A.ARM_OP_IMM: return I(_mov, a=rd, c=(2, rd, st, o.imm), x=False, S=S)
                if o.shift.type: return I(_mov, a=rd, c=op2(o), x=False, S=S)                # ARM: `lsl rd, rm, #n` is shown with the shift on rm
                return I(_mov, a=rd, c=(3, rd, st, reg(o)), x=False, S=S)                    # Thumb `lsls rd, rm`: rd = rd << rm
            o = ops[2]
            if o.type == A.ARM_OP_IMM: return I(_mov, a=rd, c=(2, reg(ops[1]), st, o.imm), x=False, S=S)
            return I(_mov, a=rd, c=(3, reg(ops[1]), st, reg(o)), x=False, S=S)
        if nm in _LDST:
            ld, sz, sg = _LDST[nm]; m_, mode, po = idx()
            if sz == 8: return I(_ldrd if ld else _strd, a=reg(ops[0]), b=reg(ops[1]), c=m_, d=po, x=mode)
            if ld and m_[6] is not None and mode == 0: return I(_ldlit, a=reg(ops[0]), b=m_[6], x=(sz, sg))
            return I(_ldr if ld else _str, a=reg(ops[0]), c=m_, d=po, x=(sz, sg, mode))
        if nm in ('push', 'pop'):
            rs = [reg(o) for o in ops]
            return I(_ldm if nm == 'pop' else _stm, a=13, b=rs, x=('ia' if nm == 'pop' else 'db', True))
        if nm[:3] in ('ldm', 'stm') and nm[3:] in ('', 'ia', 'ib', 'da', 'db', 'fd', 'ed', 'fa', 'ea'):
            md = nm[3:] or 'ia'; ld = nm[:3] == 'ldm'
            md = {'fd': 'ia' if ld else 'db', 'ed': 'ib' if ld else 'da', 'fa': 'da' if ld else 'ib', 'ea': 'db' if ld else 'ia'}.get(md, md)
            return I(_ldm if ld else _stm, a=reg(ops[0]), b=[reg(o) for o in ops[1:]], x=(md, bool(x.writeback)))
        if nm == 'b':
            return I(_b, a=(ops[0].imm & M32) | T)
        if nm == 'bl': return I(_bl, a=(ops[0].imm & M32) | T, b=(x.address + n) | T)
        if nm == 'blx':
            if ops[0].type == A.ARM_OP_IMM: return I(_bl, a=(ops[0].imm & M32 & ~1) | (T ^ 1), b=(x.address + n) | T)
            return I(_blxr, a=reg(ops[0]), b=(x.address + n) | T)
        if nm == 'bx': return I(_bx, a=reg(ops[0]))
        if nm in ('cbz', 'cbnz'): return I(_cbz, a=reg(ops[0]), b=(ops[1].imm & M32) | 1, x=nm == 'cbz')
        if nm in ('tbb', 'tbh'):
            o = ops[0]; return I(_tb, a=R[o.mem.base], b=R[o.mem.index], x=nm == 'tbh', c=pcv)
        if nm in ('mul', 'mla', 'mls'):
            if len(ops) == 2: return I(_mul, a=reg(ops[0]), b=reg(ops[0]), c=reg(ops[1]), d=None, x=0, S=S)
            return I(_mul, a=reg(ops[0]), b=reg(ops[1]), c=reg(ops[2]), d=reg(ops[3]) if len(ops) > 3 else None, x=('mul', 'mla', 'mls').index(nm), S=S)
        if nm in ('umull', 'smull', 'umlal', 'smlal', 'umaal'): return I(_mull, a=reg(ops[0]), b=reg(ops[1]), c=reg(ops[2]), d=reg(ops[3]), x=nm, S=S)
        if re.match(r'sm(ul|la)[bt][bt]$', nm):
            return I(_smulxy, a=reg(ops[0]), b=reg(ops[1]), c=reg(ops[2]), d=reg(ops[3]) if len(ops) > 3 else None, x=(nm[-2] == 't', nm[-1] == 't'))
        if nm in ('smulwb', 'smulwt', 'smlawb', 'smlawt'):
            return I(_smulw, a=reg(ops[0]), b=reg(ops[1]), c=reg(ops[2]), d=reg(ops[3]) if len(ops) > 3 else None, x=nm[-1] == 't')
        if nm in ('smmul', 'smmla', 'smmls'): return I(_smmul, a=reg(ops[0]), b=reg(ops[1]), c=reg(ops[2]), d=reg(ops[3]) if len(ops) > 3 else None, x=nm, S=mn.rstrip(_CCS[cc] if cc else '\0').endswith('r'))
        if nm in ('udiv', 'sdiv'): return I(_div, a=reg(ops[0]), b=reg(ops[1 if len(ops) > 2 else 0]), c=reg(ops[-1]), x=nm == 'sdiv')
        if nm in ('clz', 'rev', 'rev16', 'revsh', 'rbit'): return I(_bitop, a=reg(ops[0]), b=reg(ops[1]), x=nm)
        if nm in ('uxtb', 'uxth', 'sxtb', 'sxth'):
            o = ops[1]; return I(_ext, a=reg(ops[0]), b=reg(o), c=o.shift.value if o.shift.type == SH_ROR else 0, x=nm, d=None)
        if nm in ('uxtab', 'uxtah', 'sxtab', 'sxtah'):
            o = ops[2]; return I(_ext, a=reg(ops[0]), b=reg(o), c=o.shift.value if o.shift.type == SH_ROR else 0, x=nm[:3] + nm[4:], d=reg(ops[1]))
        if nm in ('ubfx', 'sbfx'): return I(_bfx, a=reg(ops[0]), b=reg(ops[1]), c=ops[2].imm, d=ops[3].imm, x=nm == 'sbfx')
        if nm == 'bfi': return I(_bfi, a=reg(ops[0]), b=reg(ops[1]), c=ops[2].imm, d=ops[3].imm)
        if nm == 'bfc': return I(_bfi, a=reg(ops[0]), b=None, c=ops[1].imm, d=ops[2].imm)
        if nm in ('ldrex', 'ldrexb', 'ldrexh'): return I(_ldr, a=reg(ops[0]), c=mem(ops[1]), d=None, x=({'': 4, 'b': 1, 'h': 2}[nm[5:]], False, 0))
        if nm in ('strex', 'strexb', 'strexh'): return I(_strex, a=reg(ops[0]), b=reg(ops[1]), c=mem(ops[2]), x={'': 4, 'b': 1, 'h': 2}[nm[5:]])
        if nm in ('hint', 'nop', 'pld', 'pldw', 'pli', 'dmb', 'dsb', 'isb', 'clrex', 'yield', 'mcr'): return I(_nop)
        if nm == 'mrc':
            if [o.imm for o in ops if o.type != A.ARM_OP_REG] == [15, 0, 13, 0, 3]: return I(_movc, a=next(R[o.reg] for o in ops if o.type == A.ARM_OP_REG), b=TLS0 + 0x800)
            raise Stop('unhandled', txt)
        if nm in ('svc', 'bkpt', 'udf'): return I(_trap, a=txt)
        if nm[0] == 'v': return self._mkv(x, nm, mn, I, mem, T)
        return Ins(_unh, n, 0, a=txt)

    def _mkv(self, x, nm, mn, I, mem, T):
        ops = x.operands; R = _REG; txt = mn + ' ' + x.op_str
        ty = mn.split('.')[1:]
        def vr(o):
            v = R.get(o.reg)
            if v is None: raise Stop('unhandled', txt)
            return v
        if nm in ('vldr', 'vstr'):
            m_ = mem(ops[1]); return I(_vldr if nm == 'vldr' else _vstr, a=vr(ops[0]), c=m_)
        if nm in ('vpush', 'vpop', 'vldmia', 'vldmdb', 'vstmia', 'vstmdb'):
            if nm in ('vpush', 'vpop'): base = 13; rs = [vr(o) for o in ops]; wb = True; db = nm == 'vpush'; ld = nm == 'vpop'
            else: base = R[ops[0].reg]; rs = [vr(o) for o in ops[1:]]; wb = bool(x.writeback); db = nm.endswith('db'); ld = nm[1:3] == 'ld'
            return I(_vldm if ld else _vstm, a=base, b=rs, x=(db, wb))
        if nm == 'vmov':
            if len(ops) == 2 and ops[1].type == A.ARM_OP_FP:
                d = vr(ops[0]); v = ops[1].fp
                return I(_vset, a=d, b=d2u(v) if d[0] == 'd' else f2u(v))
            if len(ops) == 2 and ops[1].type == A.ARM_OP_IMM: raise Stop('unhandled', txt)
            if len(ops) == 2:
                d, s_ = vr(ops[0]), vr(ops[1]); vi0, vi1 = ops[0].vector_index, ops[1].vector_index
                if vi0 != -1 or vi1 != -1:
                    if ty[:1] != ['32']: raise Stop('unhandled', txt)
                    if vi0 != -1: return I(_vmov, a=('s', 2 * d[1] + vi0), b=s_)
                    return I(_vmov, a=d, b=('s', 2 * s_[1] + vi1))
                return I(_vmov, a=d, b=s_)
            a_, b_, c_ = vr(ops[0]), vr(ops[1]), vr(ops[2])
            return I(_vmov2, a=a_, b=b_, c=c_)
        if nm in ('vmrs', 'fmstat'):
            return I(_vmrs, a=None if x.op_str.lower().startswith('apsr') else R[ops[0].reg])
        if nm == 'vmsr': return I(_nop)
        if nm in ('vcmp', 'vcmpe'):
            return I(_vcmp, a=vr(ops[0]), b=vr(ops[1]) if (len(ops) > 1 and ops[1].type == A.ARM_OP_REG) else None)
        if nm in ('vcvt', 'vcvtr'):
            if len(ops) == 3 and ops[2].type == A.ARM_OP_IMM and len(ty) == 2 and all(t in ('f32', 'f64', 's32', 'u32', 's16', 'u16') for t in ty):
                return I(_vcvtfx, a=vr(ops[0]), b=ops[2].imm, x=(ty[0], ty[1]))                    # between floating point and fixed point, in place
            if len(ops) != 2 or len(ty) != 2 or not all(t in ('f32', 'f64', 's32', 'u32') for t in ty): raise Stop('unhandled', txt)
            return I(_vcvt, a=vr(ops[0]), b=vr(ops[1]), x=(ty[0], ty[1], nm == 'vcvtr'))
        if nm in ('vadd', 'vsub', 'vmul', 'vdiv', 'vnmul', 'vmla', 'vmls', 'vnmla', 'vnmls'):
            if ty[:1] not in (['f32'], ['f64']): raise Stop('unhandled', txt)
            d = vr(ops[0])
            if len(ops) == 3: return I(_varith, a=d, b=vr(ops[1]), c=vr(ops[2]), x=nm)
            return I(_varith, a=d, b=d, c=vr(ops[1]), x=nm)
        if nm in ('vneg', 'vabs', 'vsqrt'):
            if ty[:1] not in (['f32'], ['f64']): raise Stop('unhandled', txt)
            return I(_vun, a=vr(ops[0]), b=vr(ops[1]), x=nm)
        return Ins(_unh, x.size, 0, a=txt)

    # ---- helpers used by the handlers
    def op2(self, o):
        k = o[0]
        if k == 0: return o[1], (self.C if o[2] is None else o[2])
        if k == 1: return self.r[o[1]], self.C
        if k == 2: return shift_c(self.r[o[1]], o[2], o[3] if (o[3] or o[2] in (SH_LSL, SH_RRX)) else 32, self.C)
        n = self.r[o[3]] & 0xff
        if n == 0: return self.r[o[1]], self.C
        if o[2] == SH_ROR and n & 31 == 0: v = self.r[o[1]]; return v, v >> 31
        return shift_c(self.r[o[1]], o[2], n, self.C)
    def addc(self, a, b, c):
        t = a + b + c; res = t & M32
        self.C = 1 if t > M32 else 0; self.V = 1 if ((~(a ^ b) & (a ^ res)) & 0x80000000) else 0; self.N = res >> 31; self.Z = 1 if res == 0 else 0
        return res
    def ea(self, m):
        b = self.r[m[0]]
        if m[2] >= 0:
            iv = shift_c(self.r[m[2]], m[3], m[4], self.C)[0] if m[4] else self.r[m[2]]
            return (b + m[5] * iv) & M32
        return (b + m[1]) & M32
    def ld(self, a, n, signed=False):
        if self.xlo <= a < self.xhi: self.xread(a)
        m = self.mem; g = m.last
        if not (g.lo <= a and a + n <= g.hi): g = m.find(a, n)
        o = a - g.lo
        if n == 4: return _U32(g.d, o)[0]
        v = g.d[o] if n == 1 else _U16(g.d, o)[0]
        if signed and v >> (8 * n - 1): v = (v - (1 << (8 * n))) & M32
        return v
    def xread(self, a):
        """A load from executable sections: fine inside the code that is running (literal pools, jump tables), else the address came
        from a world value that happens to fall on code - the bytes there differ between two builds for no reason of the function."""
        for lo, hi in self.ranges:
            if lo - 0x40 <= a < hi + 0x1000: return
        for lo, hi in self.img.tramp:
            if lo <= a < hi: return
        raise Stop('fault', 'read of code as data (0x%x)' % a)
    def cstr(self, a, mx=4096):
        """The string at a for a library model (None: no string there). Code is no string: see xread."""
        a &= M32
        if self.xlo <= a < self.xhi: self.xread(a)
        return self.mem.cstr(a, mx)
    def st(self, a, v, n):
        m = self.mem; g = m.last
        if not (g.lo <= a and a + n <= g.hi): g = m.find(a, n)
        o = a - g.lo
        if g.track:
            if g.ro: raise Stop('fault', 'write to read-only 0x%x' % a)
            m.j.append((g, o, bytes(g.d[o:o + n])))
        if n == 4: _P32(g.d, o, v & M32)
        elif n == 1: g.d[o] = v & 0xff
        else: g.d[o:o + 2] = (v & 0xffff).to_bytes(2, 'little')
    def cond(self, cc):
        if cc == 1: return self.Z
        if cc == 2: return not self.Z
        if cc == 3: return self.C
        if cc == 4: return not self.C
        if cc == 5: return self.N
        if cc == 6: return not self.N
        if cc == 7: return self.V
        if cc == 8: return not self.V
        if cc == 9: return self.C and not self.Z
        if cc == 10: return (not self.C) or self.Z
        if cc == 11: return self.N == self.V
        if cc == 12: return self.N != self.V
        if cc == 13: return (not self.Z) and self.N == self.V
        if cc == 14: return self.Z or self.N != self.V
        return True
    # VFP registers: raw bits
    def vget(self, v):
        if v[0] == 's': return self.s[v[1]]
        return self.s[2 * v[1]] | (self.s[2 * v[1] + 1] << 32)
    def vset(self, v, x):
        if v[0] == 's': self.s[v[1]] = x & M32
        else: self.s[2 * v[1]] = x & M32; self.s[2 * v[1] + 1] = (x >> 32) & M32
    def vf(self, v): return u2f(self.s[v[1]]) if v[0] == 's' else u2d(self.vget(v))
    def vfset(self, v, x):
        if v[0] == 's': self.s[v[1]] = f2u(x)
        else: self.vset(v, d2u(x))
    def dget(self, i): return u2d(self.s[2 * i] | (self.s[2 * i + 1] << 32))
    def dset(self, i, x): q = d2u(x); self.s[2 * i] = q & M32; self.s[2 * i + 1] = q >> 32

    # ---- running
    def start(self, name, args=(), fargs=(), stackargs=()):
        """Registers for a call of function name: junk everywhere, then the arguments (core words r0-r3 + stack, VFP d0.. for fargs)."""
        if name not in self.img.funcs: raise KeyError(name)
        sym = name; a, sz, T = self.img.funcs[name]
        self.fn = sym; self.f0 = a; self.fend = a + sz
        J = self.J; self.r = [J] * 16; self.s = [J] * 64
        self.N = self.Z = self.C = self.V = (J >> 4) & 1; self.fl = (0, 0, 0, 0)
        sp = STACK_TOP; self.r[13] = sp; self.r[14] = RET | T; self.sp0 = sp
        ws = list(args)
        for k, v in enumerate(ws[:4]): self.r[k] = v & M32
        ws = ws[4:] + list(stackargs)
        if 4 * len(ws) > ARGAREA: raise Stop('limit', 'more stack arguments than the %d bytes above the stack pointer hold' % ARGAREA)
        if ws: self.stack.d[sp - self.stack.lo:sp - self.stack.lo + 4 * len(ws)] = b''.join(_I32.pack(v & M32) for v in ws)
        for k, v in enumerate(fargs):
            if isinstance(v, tuple): self.s[v[0]] = v[1] & M32                 # ('s' register number, raw bits)
            else: self.dset(k, v)
        self.ranges = [(a, a + sz)]
        self.sweep(a, a + sz, T)
        return a | T

    def run(self, entry, hook, maxsteps=400000, trace=False):
        """Run from entry (address | thumb bit) until the function returns -> status string. hook(cpu, name, addr) answers calls out.
        trace: also keep where the value of every register was loaded from (see _traced, origin)."""
        if trace: return self._traced(entry, hook, maxsteps)
        r = self.r; cache = self.cache; cov = self.cov; pc = entry & ~1; T = entry & 1; f0, fend = self.f0, self.fend
        left = maxsteps - self.steps; cond = self.cond; status = 'ok'; tail = self.tail = []; self.incall = None; self.lastcall = None; self.pc = pc
        try:
            while True:
                if not (f0 <= pc < fend):
                    if pc == RET & ~1: break
                    pc, T = self.leave(pc, T, hook)
                    if pc == RET & ~1: break
                    continue
                i = cache.get(pc | T)
                if i is None:
                    if self.img.is_data(pc): raise Stop('fault', 'execution runs into data at 0x%x' % pc)
                    i = self.decode(pc, T)
                left -= 1
                if left < 0:                                # out of steps: a few more are run and their addresses kept - they tell where the loop is
                    if left < -TAIL: raise Stop('steps')
                    tail.append(pc)
                if not left & 0x3fff and self.deadline and _time() > self.deadline: raise Stop('limit', 'the run takes longer than its time limit')
                cov.add(pc)
                r[15] = pc + (4 if T else 8)
                if i.cc and not cond(i.cc): pc += i.n; continue
                self.pc = pc
                npc = i.f(self, i)
                if npc is None: pc += i.n
                else: T = npc & 1; pc = npc & ~1
        except Stop as e:
            status = e.kind + (': ' + e.detail if e.detail else '')
            self.stop_pc = pc
        except (struct.error, OverflowError, ZeroDivisionError, IndexError) as e:
            status = 'unhandled: %s at %s+0x%x' % (type(e).__name__, self.fn, pc - f0); self.stop_pc = pc
        self.steps = maxsteps - left
        return status

    def stopinfo(self):
        """Where the last run stopped -> dict(func, off: the instruction that ran last - or, when a call out was being answered, the
        instruction after that call - as function name + offset; incall: the name of that call or None; last: (name, offset of its return
        address in the function under test) of the last call out before the stop or None; loop: (first, last) offset of the instructions
        of the function that ran after the step limit was reached, or None)."""
        img = self.img; f0 = self.f0
        def where(a):
            if f0 <= a < self.fend: return norm_name(self.fn), a - f0
            f = img.func_at(a)
            return (norm_name(f[0]), a - f[1]) if f else ('?', a)
        ic = self.incall; pc = (ic[1] if ic else self.pc); fn, off = where(pc)
        lc = self.lastcall; own = [p for p in self.tail if f0 <= p < self.fend] or list(self.tail)
        return dict(func=fn, off=off, incall=ic[0] if ic else None, last=(lc[0], lc[1] - f0 if f0 <= lc[1] < self.fend else None) if lc else None,
                    loop=(where(min(own)), where(max(own))) if own else None)

    def origin(self, status):
        """After a traced run (run(..., trace=True)) that stopped on a bad pointer - a fault on a load / store, in a library model, or
        on a call through a register: where the function got that pointer from -> ('mem', address of the word it was loaded
        from, kind, delta) / ('ret', None, kind, 0) (the value the last call out returned) / None (not told: a computed value).
        kind: 'ptr' a pointer to data, 'str' to a string, 'fn' to a function; delta: the constant the function added to the word
        before it used it (-4 or -12: the count fields in front of the characters of a counted string)."""
        if not status.startswith('fault') or self.fn not in self.img.funcs or not self.f0 <= self.pc < self.fend: return None
        T = self.img.funcs[self.fn][2]; r = self.r; m = re.search(r'0x([0-9a-f]+)', status); ic = self.incall; kind = 'ptr'
        i = self.cache.get(self.pc | T)
        if ic is not None and 'jump to' in status:
            if i is None or i.f is not _blxr: return None
            rb = i.a; kind = 'fn'
        elif ic is not None:
            if m is None: return None
            A = int(m.group(1), 16); rb = next((q for q in (0, 1, 2, 3) if r[q] == A), None); kind = 'str' if 'string at' in status else 'ptr'
        elif i is not None and i.f in (_ldr, _str, _ldrd, _strd, _vldr, _vstr, _strex): rb = i.c[0]
        elif i is not None and i.f in (_ldm, _stm, _vldm, _vstm): rb = i.a
        else: return None
        o = self.org.get(rb) if isinstance(rb, int) else None
        if o is None or (o != 'ret' and self.osz.get(rb, 4) != 4): return None
        return ('ret', None, kind, 0) if o == 'ret' else ('mem', o, kind, self.odl.get(rb, 0))

    def _traced(self, entry, hook, maxsteps):
        """run() that also keeps, for every core register, the address of the word its value was loaded from (self.org: register ->
        address, or 'ret' for the result of a call out) - through moves, additions of a constant or a register, and words spilled to
        memory and read back. Slower than run(): used to run a world again whose run faulted on a pointer."""
        r = self.r; cache = self.cache; cov = self.cov; pc = entry & ~1; T = entry & 1; f0, fend = self.f0, self.fend
        left = maxsteps - self.steps; cond = self.cond; status = 'ok'; self.tail = []; self.incall = None; self.lastcall = None; self.pc = pc
        org = self.org = {}; morg = {}; odl = self.odl = {}; osz = self.osz = {}; ic = self.icmp = []
        try:
            while True:
                if not (f0 <= pc < fend):
                    if pc == RET & ~1: break
                    pc, T = self.leave(pc, T, hook)
                    for q in (1, 2, 3, 12, 14): org.pop(q, None)
                    org[0] = 'ret'
                    if pc == RET & ~1: break
                    continue
                i = cache.get(pc | T)
                if i is None:
                    if self.img.is_data(pc): raise Stop('fault', 'execution runs into data at 0x%x' % pc)
                    i = self.decode(pc, T)
                left -= 1
                if left < 0: raise Stop('steps')
                cov.add(pc)
                r[15] = pc + (4 if T else 8)
                if i.cc and not cond(i.cc): pc += i.n; continue
                self.pc = pc; f = i.f; a = None
                if f is _ldr or f is _str:
                    if i.x[0] == 4 or f is _ldr:
                        mm = i.c; a = r[mm[0]] if i.x[2] == 2 else ((r[mm[0]] + mm[1]) & M32 if mm[2] < 0 else self.ea(mm))
                elif f is _cmp or f is _cbz:                # a value loaded from memory is compared: with what (see execcmp.Runner.probe)
                    oa = org.get(i.a)
                    if len(ic) < 400:
                        if f is _cbz:
                            if isinstance(oa, int): ic.append((oa, osz.get(i.a, 4), odl.get(i.a, 0), 0, 0))
                        elif i.c[0] == 0:
                            if isinstance(oa, int): ic.append((oa, osz.get(i.a, 4), odl.get(i.a, 0), i.x, i.c[1]))
                        elif i.c[0] == 1 and not i.x:
                            ob = org.get(i.c[1])
                            if isinstance(oa, int): ic.append((oa, osz.get(i.a, 4), odl.get(i.a, 0), 0, r[i.c[1]]))
                            if isinstance(ob, int): ic.append((ob, osz.get(i.c[1], 4), odl.get(i.c[1], 0), 0, r[i.a]))
                elif f is _stm and i.a == 13 and i.x == ('db', True):
                    b = (r[13] - 4 * len(i.b)) & M32
                    for q, rg in enumerate(sorted(x for x in i.b if isinstance(x, int))):
                        if org.get(rg) is not None: morg[b + 4 * q] = org[rg]
                        else: morg.pop(b + 4 * q, None)
                elif f is _ldm and i.a == 13 and i.x[0] == 'ia': a = r[13]
                npc = f(self, i)
                if f is _ldr:
                    if isinstance(i.a, int): org[i.a] = (morg.get(a, a) if i.x[0] == 4 else a) if a is not None else None; odl[i.a] = 0; osz[i.a] = i.x[0]
                    if i.x[2]: org.pop(i.c[0], None) if i.c[0] != i.a else None
                elif f is _str:
                    if a is not None:
                        if org.get(i.a) is not None and osz.get(i.a, 4) == 4 and not odl.get(i.a): morg[a] = org[i.a]
                        else: morg.pop(a, None)
                elif f is _mov:
                    if isinstance(i.a, int):
                        org[i.a] = org.get(i.c[1]) if (i.c[0] == 1 and not i.x) else None
                        if org[i.a] is not None: odl[i.a] = odl.get(i.c[1], 0); osz[i.a] = osz.get(i.c[1], 4)
                elif f is _alu:
                    if isinstance(i.a, int):
                        if i.x in (2, 4) and i.c[0] == 0: org[i.a] = org.get(i.b); odl[i.a] = odl.get(i.b, 0) + (i.c[1] if i.x == 4 else -i.c[1]); osz[i.a] = osz.get(i.b, 4)
                        elif i.x == 4 and i.c[0] in (1, 2): org[i.a] = org.get(i.b) if org.get(i.b) is not None else org.get(i.c[1])
                        else: org[i.a] = None
                elif f is _ldm:
                    for q, rg in enumerate(sorted(x for x in i.b if isinstance(x, int))): org[rg] = morg.get((a + 4 * q) & M32) if a is not None else None
                elif f in (_cmp, _b, _bx, _cbz, _tb, _nop, _stm, _strd, _vstr, _vstm, _vcmp, _vmrs, _bl, _blxr): pass
                elif f is _ext and isinstance(i.a, int) and i.d is None: org[i.a] = org.get(i.b); odl[i.a] = odl.get(i.b, 0); osz[i.a] = min(osz.get(i.b, 4), 1 if i.x[-1] == 'b' else 2)      # (uxtb / sxth of a loaded value: still that value)
                else:
                    for q in ((i.a, i.b) if f in (_ldrd, _mull, _vmov2) else (i.a,)):
                        if isinstance(q, int): org[q] = None
                if npc is None: pc += i.n
                else: T = npc & 1; pc = npc & ~1
        except Stop as e:
            status = e.kind + (': ' + e.detail if e.detail else '')
            self.stop_pc = pc
        except (struct.error, OverflowError, ZeroDivisionError, IndexError) as e:
            status = 'unhandled: %s at %s+0x%x' % (type(e).__name__, self.fn, pc - f0); self.stop_pc = pc
        self.steps = maxsteps - left
        return status

    def leave(self, pc, T, hook):
        """pc is outside the function: code that only passes the call on (.plt / .iplt) and callees to follow run here; anything
        else is a call out - answered by the hook, then execution returns to lr."""
        img = self.img; r = self.r; cache = self.cache
        while True:
            fr = None
            for lo, hi in self.ranges[1:]:
                if lo <= pc < hi: fr = (lo, hi); break
            if fr is None:
                for lo, hi in img.tramp:
                    if lo <= pc < hi: fr = (lo, hi); break
            if fr is None:
                nm = img.names.get(pc) if pc >= 0x1000 else None      # (the first page is no code in either kind of file: a jump there is a call through a null pointer, whatever symbol has that number)
                if nm is not None and nm != self.fn and nm in img.funcs and img.funcs[nm][1] and ((self.follow and (nm in self.follow or norm_name(nm) in self.follow or ('*' in self.follow and nm not in img.ext) or any(x in self.follow for x in src_names(nm)))) or (clone_of(nm) != clone_of(self.fn) and norm_name(nm) == norm_name(self.fn) and 'part' in clone_of(nm)) or '.cold' in nm and norm_name(nm) == norm_name(self.fn)):
                    a, sz, t = img.funcs[nm]; self.ranges.append((a, a + sz)); self.sweep(a, a + sz, t); fr = (a, a + sz)
            if fr is None:
                if nm is None:
                    f = img.func_at(pc)
                    if f is not None and f[1] != pc:
                        if '*' in self.follow: self.ranges.append((f[1], f[1] + f[2])); self.sweep(f[1], f[1] + f[2], T); continue
                        raise Stop('fault', 'jump into the middle of %s' % norm_name(f[0]))
                lr = r[14]; self.incall = self.lastcall = (nm or 'indirect', lr & ~1); hook(self, nm, pc); self.incall = None
                pc = lr & ~1; T = lr & 1
                if self.f0 <= pc < self.fend or pc == RET & ~1: return pc, T
                continue
            lo, hi = fr
            while lo <= pc < hi:
                i = cache.get(pc | T) or self.decode(pc, T)
                self.fsteps += 1; self.cov.add(pc)
                if self.fsteps > self.maxfollow: raise Stop('steps')
                if not self.fsteps & 0x3fff and self.deadline and _time() > self.deadline: raise Stop('limit', 'the run takes longer than its time limit')
                r[15] = pc + (4 if T else 8)
                if i.cc and not self.cond(i.cc): pc += i.n; continue
                self.pc = pc
                npc = i.f(self, i)
                if npc is None: pc += i.n
                else: T = npc & 1; pc = npc & ~1
            if self.f0 <= pc < self.fend or pc == RET & ~1: return pc, T
    maxfollow = 4000000
    tail = (); incall = None; lastcall = None; pc = 0; org = {}; odl = {}; osz = {}; icmp = ()
    deadline = 0                                        # wall-clock time (time.time()) after which a run is cut

# ================================================================ instruction handlers (cpu, ins) -> None | new pc with the Thumb bit
_ALU = dict(zip(('and', 'eor', 'sub', 'rsb', 'add', 'adc', 'sbc', 'rsc', 'orr', 'bic', 'orn'), range(11)))
_ALU['addw'] = 4; _ALU['subw'] = 2
_LDST = dict(ldr=(1, 4, 0), ldrb=(1, 1, 0), ldrh=(1, 2, 0), ldrsb=(1, 1, 1), ldrsh=(1, 2, 1), ldrd=(1, 8, 0), str=(0, 4, 0), strb=(0, 1, 0), strh=(0, 2, 0), strd=(0, 8, 0))

def _nop(c, i): return None
def _unh(c, i): raise Stop('unhandled', 'instruction `%s`' % re.sub(r'\s+', ' ', i.a.strip()))
def _trap(c, i): raise Stop('exit', i.a.strip())
def _wpc(c, v):
    """A value written to pc by a data-processing instruction: ARM state interworks on bit 0, Thumb state stays Thumb."""
    return (v | 1) if (c.r[15] - c.pc == 4) else v
def _alu(c, i):
    r = c.r; a = r[i.b]; o = i.c; k = i.x
    if o[0] == 1: b = r[o[1]]; co = c.C
    elif o[0] == 0: b = o[1]; co = c.C if o[2] is None else o[2]
    else: b, co = c.op2(o)
    if i.S:
        if k == 4: v = c.addc(a, b, 0)
        elif k == 2: v = c.addc(a, b ^ M32, 1)
        elif k == 3: v = c.addc(b, a ^ M32, 1)
        elif k == 5: v = c.addc(a, b, c.C)
        elif k == 6: v = c.addc(a, b ^ M32, c.C)
        elif k == 7: v = c.addc(b, a ^ M32, c.C)
        else:
            v = (a & b) if k == 0 else (a ^ b) if k == 1 else (a | b) if k == 8 else (a & ~b & M32) if k == 9 else (a | (b ^ M32))
            c.N = v >> 31; c.Z = 1 if v == 0 else 0; c.C = co
    else:
        if k == 4: v = (a + b) & M32
        elif k == 2: v = (a - b) & M32
        elif k == 3: v = (b - a) & M32
        elif k == 0: v = a & b
        elif k == 8: v = a | b
        elif k == 1: v = a ^ b
        elif k == 9: v = a & ~b & M32
        elif k == 5: v = (a + b + c.C) & M32
        elif k == 6: v = (a - b - 1 + c.C) & M32
        elif k == 7: v = (b - a - 1 + c.C) & M32
        else: v = a | (b ^ M32)
    if i.a == 15: return _wpc(c, v)
    r[i.a] = v
def _cmp(c, i):
    a = c.r[i.a]; o = i.c
    if o[0] == 1: b = c.r[o[1]]; co = c.C
    elif o[0] == 0: b = o[1]; co = c.C if o[2] is None else o[2]
    else: b, co = c.op2(o)
    k = i.x
    if k == 0: c.addc(a, b ^ M32, 1)
    elif k == 1: c.addc(a, b, 0)
    else:
        v = (a & b) if k == 2 else (a ^ b)
        c.N = v >> 31; c.Z = 1 if v == 0 else 0; c.C = co
def _mov(c, i):
    o = i.c
    if o[0] == 1: v = c.r[o[1]]; co = c.C
    elif o[0] == 0: v = o[1]; co = c.C if o[2] is None else o[2]
    else: v, co = c.op2(o)
    if i.x: v ^= M32
    if i.S: c.N = v >> 31; c.Z = 1 if v == 0 else 0; c.C = co
    if i.a == 15: return _wpc(c, v)
    c.r[i.a] = v
def _movc(c, i): c.r[i.a] = i.b
def _movt(c, i): c.r[i.a] = (c.r[i.a] & 0xffff) | i.b
def _ldlit(c, i):
    v = c.ld(i.b, i.x[0], i.x[1])
    if i.a == 15: return v
    c.r[i.a] = v
def _post(c, m, po):
    b = c.r[m[0]]
    if po[0] == 0: off = po[1]
    else:
        off = shift_c(c.r[po[1]], po[2], po[3], c.C)[0] if po[2] else c.r[po[1]]
        off *= po[4]
    c.r[m[0]] = (b + off) & M32
def _ldr(c, i):
    sz, sg, mode = i.x; m = i.c
    if mode == 2: a = c.r[m[0]]
    elif m[2] < 0: a = (c.r[m[0]] + m[1]) & M32
    else: a = c.ea(m)
    v = c.ld(a, sz, sg)
    if mode == 1: c.r[m[0]] = a
    elif mode == 2: _post(c, m, i.d)
    if i.a == 15: return v
    c.r[i.a] = v
def _str(c, i):
    sz, sg, mode = i.x; m = i.c
    if mode == 2: a = c.r[m[0]]
    elif m[2] < 0: a = (c.r[m[0]] + m[1]) & M32
    else: a = c.ea(m)
    c.st(a, c.r[i.a], sz)
    if mode == 1: c.r[m[0]] = a
    elif mode == 2: _post(c, m, i.d)
def _ldrd(c, i):
    m = i.c; mode = 2 if i.d is not None else i.x
    a = c.r[m[0]] if mode == 2 else (m[6] if m[6] is not None else c.ea(m))
    lo = c.ld(a, 4); hi = c.ld((a + 4) & M32, 4)
    if mode == 1: c.r[m[0]] = a
    elif mode == 2: _post(c, m, i.d)
    c.r[i.a] = lo; c.r[i.b] = hi
def _strd(c, i):
    m = i.c; mode = 2 if i.d is not None else i.x
    a = c.r[m[0]] if mode == 2 else c.ea(m)
    c.st(a, c.r[i.a], 4); c.st((a + 4) & M32, c.r[i.b], 4)
    if mode == 1: c.r[m[0]] = a
    elif mode == 2: _post(c, m, i.d)
def _strex(c, i):
    c.st(c.ea(i.c), c.r[i.b], i.x); c.r[i.a] = 0
def _ldm(c, i):
    r = c.r; md, wb = i.x; rs = i.b; b = r[i.a]; k = len(rs)
    a = b if md == 'ia' else b + 4 if md == 'ib' else b - 4 * k + 4 if md == 'da' else b - 4 * k
    end = b + 4 * k if md in ('ia', 'ib') else b - 4 * k; npc = None
    if wb and i.a not in rs: r[i.a] = end & M32
    for q in rs:
        v = c.ld(a & M32, 4); a += 4
        if q == 15: npc = v
        else: r[q] = v
    return npc
def _stm(c, i):
    r = c.r; md, wb = i.x; rs = i.b; b = r[i.a]; k = len(rs)
    a = b if md == 'ia' else b + 4 if md == 'ib' else b - 4 * k + 4 if md == 'da' else b - 4 * k
    for q in rs:
        c.st(a & M32, r[q], 4); a += 4
    if wb: r[i.a] = (b + 4 * k if md in ('ia', 'ib') else b - 4 * k) & M32
def _b(c, i): return i.a
def _bl(c, i): c.r[14] = i.b; return i.a
def _blxr(c, i): t = c.r[i.a]; c.r[14] = i.b; return t
def _bx(c, i): return c.r[i.a]
def _cbz(c, i):
    if (c.r[i.a] == 0) == i.x: return i.b
def _tb(c, i):
    b = i.c if i.a == 15 else c.r[i.a]; k = c.r[i.b]
    e = c.ld((b + 2 * k) & M32, 2) if i.x else c.ld((b + k) & M32, 1)
    return ((i.c + 2 * e) & M32) | 1
def _mul(c, i):
    r = c.r; v = r[i.b] * r[i.c]
    if i.x == 1: v += r[i.d]
    elif i.x == 2: v = r[i.d] - v
    v &= M32; r[i.a] = v
    if i.S: c.N = v >> 31; c.Z = 1 if v == 0 else 0
def _mull(c, i):
    r = c.r; a = r[i.c]; b = r[i.d]; nm = i.x
    if nm[0] == 's': a = s32(a); b = s32(b)
    v = a * b
    if nm.endswith('lal'): v += (r[i.b] << 32) | r[i.a]
    elif nm == 'umaal': v += r[i.a] + r[i.b]
    v &= M64; r[i.a] = v & M32; r[i.b] = v >> 32
    if i.S: c.N = v >> 63; c.Z = 1 if v == 0 else 0
def _h16(v, top):
    v = (v >> 16) if top else (v & 0xffff)
    return v - 0x10000 if v & 0x8000 else v
def _smulxy(c, i):
    r = c.r; v = _h16(r[i.b], i.x[0]) * _h16(r[i.c], i.x[1])
    if i.d is not None: v += s32(r[i.d])
    r[i.a] = v & M32
def _smulw(c, i):
    r = c.r; v = (s32(r[i.b]) * _h16(r[i.c], i.x)) >> 16
    if i.d is not None: v += s32(r[i.d])
    r[i.a] = v & M32
def _smmul(c, i):
    r = c.r; v = s32(r[i.b]) * s32(r[i.c])
    if i.x == 'smmla': v += s32(r[i.d]) << 32
    elif i.x == 'smmls': v = (s32(r[i.d]) << 32) - v
    if i.S: v += 0x80000000
    r[i.a] = (v >> 32) & M32
def _div(c, i):
    r = c.r; a = r[i.b]; b = r[i.c]
    if b == 0: v = 0
    elif i.x:
        a = s32(a); b = s32(b); v = abs(a) // abs(b); v = -v if (a < 0) != (b < 0) else v
    else: v = a // b
    r[i.a] = v & M32
def _bitop(c, i):
    v = c.r[i.b]; k = i.x
    if k == 'clz': v = 32 - v.bit_length()
    elif k == 'rev': v = int.from_bytes(v.to_bytes(4, 'little'), 'big')
    elif k == 'rev16': v = ((v & 0xff00ff) << 8) | ((v >> 8) & 0xff00ff)
    elif k == 'revsh': v = ((v & 0xff) << 8) | ((v >> 8) & 0xff); v = (v - 0x10000) & M32 if v & 0x8000 else v
    else: v = int('{:032b}'.format(v)[::-1], 2)
    c.r[i.a] = v
def _ext(c, i):
    v = c.r[i.b]; k = i.x
    if i.c: v = ((v >> i.c) | (v << (32 - i.c))) & M32
    if k == 'uxtb': v &= 0xff
    elif k == 'uxth': v &= 0xffff
    elif k == 'sxtb': v = (v & 0xff) - (0x100 if v & 0x80 else 0)
    else: v = (v & 0xffff) - (0x10000 if v & 0x8000 else 0)
    if i.d is not None: v += c.r[i.d]
    c.r[i.a] = v & M32
def _bfx(c, i):
    v = (c.r[i.b] >> i.c) & ((1 << i.d) - 1)
    if i.x and v >> (i.d - 1): v -= 1 << i.d
    c.r[i.a] = v & M32
def _bfi(c, i):
    mk = ((1 << i.d) - 1) << i.c; v = c.r[i.a] & ~mk
    if i.b is not None: v |= (c.r[i.b] << i.c) & mk
    c.r[i.a] = v & M32
# ---- VFP
def _vea(c, m): return m[6] if m[6] is not None else (c.r[m[0]] + m[1]) & M32
def _vldr(c, i):
    a = _vea(c, i.c); v = i.a
    if v[0] == 'd': c.s[2 * v[1]] = c.ld(a, 4); c.s[2 * v[1] + 1] = c.ld((a + 4) & M32, 4)
    else: c.s[v[1]] = c.ld(a, 4)
def _vstr(c, i):
    a = _vea(c, i.c); v = i.a
    if v[0] == 'd': c.st(a, c.s[2 * v[1]], 4); c.st((a + 4) & M32, c.s[2 * v[1] + 1], 4)
    else: c.st(a, c.s[v[1]], 4)
def _vwords(rs):
    out = []
    for v in rs: out += [2 * v[1], 2 * v[1] + 1] if v[0] == 'd' else [v[1]]
    return out
def _vldm(c, i):
    ws = _vwords(i.b); db, wb = i.x; b = c.r[i.a]; a = b - 4 * len(ws) if db else b
    for k in ws: c.s[k] = c.ld(a & M32, 4); a += 4
    if wb: c.r[i.a] = (b - 4 * len(ws) if db else b + 4 * len(ws)) & M32
def _vstm(c, i):
    ws = _vwords(i.b); db, wb = i.x; b = c.r[i.a]; a = b - 4 * len(ws) if db else b
    for k in ws: c.st(a & M32, c.s[k], 4); a += 4
    if wb: c.r[i.a] = (b - 4 * len(ws) if db else b + 4 * len(ws)) & M32
def _vset(c, i): c.vset(i.a, i.b)
def _vmov(c, i):
    d, s_ = i.a, i.b
    if isinstance(d, tuple):
        if isinstance(s_, tuple):
            if d[0] != s_[0]: raise Stop('unhandled', 'vmov between register sizes')
            c.vset(d, c.vget(s_))
        else: c.s[d[1] if d[0] == 's' else 2 * d[1]] = c.r[s_]
    else: c.r[d] = c.s[s_[1] if s_[0] == 's' else 2 * s_[1]]
def _vmov2(c, i):
    a, b, d = i.a, i.b, i.c
    if isinstance(a, tuple):                            # vmov dN, rA, rB  /  vmov sN, sN+1, rA, rB is not produced by compilers
        c.vset(a, c.r[b] | (c.r[d] << 32))
    else:
        v = c.vget(d); c.r[a] = v & M32; c.r[b] = (v >> 32) & M32
def _vmrs(c, i):
    if i.a is None: c.N, c.Z, c.C, c.V = c.fl
    else: f = c.fl; c.r[i.a] = (f[0] << 31) | (f[1] << 30) | (f[2] << 29) | (f[3] << 28)
def _vcmp(c, i):
    a = c.vf(i.a); b = c.vf(i.b) if i.b is not None else 0.0
    if a != a or b != b: c.fl = (0, 0, 1, 1)
    elif a == b: c.fl = (0, 1, 1, 0)
    elif a < b: c.fl = (1, 0, 0, 0)
    else: c.fl = (0, 0, 1, 0)
def _vcvt(c, i):
    to, fr, rnd = i.x; d, s_ = i.a, i.b
    if fr[0] == 'f':
        v = c.vf(s_)
        if to[0] == 'f': c.vfset(d, v); return
        if v != v: q = 0
        else:
            if v in (math.inf, -math.inf): q = (1 << 40) if v > 0 else -(1 << 40)
            else: q = int(round(v)) if rnd else int(v)                # vcvt rounds toward zero; vcvtr with the mode of FPSCR (round to nearest even)
            lo, hi = (-(1 << 31), (1 << 31) - 1) if to == 's32' else (0, M32)
            q = max(lo, min(hi, q))
        c.s[d[1] if d[0] == 's' else 2 * d[1]] = q & M32
    else:
        q = c.s[s_[1] if s_[0] == 's' else 2 * s_[1]]
        c.vfset(d, float(s32(q) if fr == 's32' else q))
def _vcvtfx(c, i):
    to, fr = i.x; d = i.a; fb = i.b
    if fr[0] == 'f':                                    # floating point -> fixed point (toward zero, saturating), extended to the register
        v = c.vf(d); bits = int(to[1:]); sg = to[0] == 's'
        if v != v: q = 0
        elif v in (math.inf, -math.inf): q = (1 << 70) if v > 0 else -(1 << 70)
        else: q = int(v * (1 << fb)) if abs(v) < 1e300 else (1 << 70) * (1 if v > 0 else -1)
        lo, hi = (-(1 << (bits - 1)), (1 << (bits - 1)) - 1) if sg else (0, (1 << bits) - 1)
        q = max(lo, min(hi, q))
        c.vset(d, q & (M64 if d[0] == 'd' else M32))
    else:
        bits = int(fr[1:]); q = c.vget(d) & ((1 << bits) - 1)
        if fr[0] == 's' and q >> (bits - 1): q -= 1 << bits
        c.vfset(d, q / float(1 << fb))
def _fdiv(a, b):
    if b != 0: return a / b
    if a != a or a == 0: return math.nan
    return math.copysign(math.inf, a) * math.copysign(1.0, b)
def _varith(c, i):
    d = i.a; k = i.x; a = c.vf(i.b); b = c.vf(i.c); sp = d[0] == 's'
    rn = (lambda v: u2f(f2u(v))) if sp else (lambda v: v)
    try:
        if k == 'vadd': v = a + b
        elif k == 'vsub': v = a - b
        elif k == 'vmul': v = a * b
        elif k == 'vdiv': v = _fdiv(a, b)
        elif k == 'vnmul': v = -rn(a * b)
        elif k == 'vmla': v = c.vf(d) + rn(a * b)
        elif k == 'vmls': v = c.vf(d) - rn(a * b)
        elif k == 'vnmla': v = -c.vf(d) - rn(a * b)
        else: v = -c.vf(d) + rn(a * b)
    except OverflowError: v = math.inf
    c.vfset(d, v)
def _vun(c, i):
    k = i.x
    if k == 'vneg': c.vset(i.a, c.vget(i.b) ^ (1 << (31 if i.a[0] == 's' else 63))); return
    if k == 'vabs': c.vset(i.a, c.vget(i.b) & ~(1 << (31 if i.a[0] == 's' else 63))); return
    a = c.vf(i.b); c.vfset(i.a, math.sqrt(a) if a >= 0 else math.nan)
