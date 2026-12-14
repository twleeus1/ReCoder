"""What lies outside the function that `recoder exec` runs: the calls it makes (emu.py stops at each of them).

  Sigs      how many argument words a call takes and of what kind, and what it returns - in the order lint v9 uses for argument
            words: the prototype tables (the C library models here, prototypes of the project sources named in the configuration,
            lint's tables), a format string, the code of the callee in the linked original where it is conclusive, a mangled C++
            name. A call of which none tells takes the registers written since the previous call and is marked 'open'.
  Lib       the hook of emu.Cpu.run: a model for the core of the C library (strings, memory, formatting, strtod / strtol with
            endptr, malloc / free / new / delete, libm, the integer and soft-float helpers of the compiler runtime) and a stub for
            everything else - recorded as an event with its arguments (strings and formatted text by content), answered with the
            value the world plans for that call, output arguments filled as the plan says.
  Events    ('call', name, items, open, clone) / ('out', stream, text) - what a caller of the function could observe (open: False -
            every item is an argument; True - only the first is for certain; k >= 2 - the first k are). Pure library
            functions (strlen, strcmp ...) and library writes are not events: what they compute and write shows in what follows
            (strict=True records every call).
A value is recorded twice: normalised (symbol+offset, string content, heap block number, 'stack' ...) so that two builds with other
addresses compare equal, and raw."""
import os, re, math, struct, fnmatch
from .emu import M32, M64, s32, f2u, u2f, d2u, u2d, Stop, norm_name, clone_of, STACK_TOP, ARGAREA, HEAP0, INBUF0, TLS0

ALIAS = {}
for _a, _b in (('malloc', '__libc_malloc __malloc'), ('free', '__libc_free __cfree cfree __free'), ('calloc', '__libc_calloc __calloc'), ('realloc', '__libc_realloc __realloc'),
               ('memalign', '__libc_memalign'), ('fopen', '_IO_fopen _IO_new_fopen fopen64 __fopen_internal'), ('fclose', '_IO_fclose _IO_new_fclose'), ('strtol', '__strtol_internal ____strtol_l_internal __strtol'),
               ('strtoul', '__strtoul_internal ____strtoul_l_internal __strtoul'), ('strtoll', '__strtoll_internal ____strtoll_l_internal strtoq'), ('strtoull', '__strtoull_internal ____strtoull_l_internal strtouq'),
               ('strtod', '__strtod_internal ____strtod_l_internal __strtod'), ('strtof', '__strtof_internal ____strtof_l_internal'), ('open', '__open __libc_open open64 __open64 __open_nocancel'),
               ('close', '__close __libc_close __close_nocancel'), ('ioctl', '__ioctl'), ('read', '__libc_read __read __read_nocancel'), ('write', '__libc_write __write __write_nocancel'),
               ('printf', '_IO_printf'), ('system', '__libc_system'), ('access', '__access'), ('unlink', '__unlink'), ('usleep', '__usleep'), ('sleep', '__sleep'), ('puts', '_IO_puts'),
               ('strdup', '__strdup'), ('strcmp', '__GI_strcmp'), ('strcasecmp', '__strcasecmp'), ('strncasecmp', '__strncasecmp'), ('memcpy', '__memcpy __GI_memcpy __memcpy_arm'), ('memset', '__memset __GI_memset'),
               ('stat', '__xstat _xstat __xstat64 stat64'), ('fstat', '__fxstat __fxstat64 fstat64'), ('lstat', '__lxstat __lxstat64 lstat64'), ('sscanf', '__isoc99_sscanf _IO_sscanf'),
               ('gettimeofday', '__gettimeofday'), ('nanosleep', '__nanosleep __libc_nanosleep'), ('poll', '__poll __libc_poll'), ('select', '__select __libc_select'), ('mkdir', '__mkdir'),
               ('opendir', '__opendir'), ('readdir', '__readdir readdir64 __readdir64'), ('closedir', '__closedir'), ('popen', '__popen _IO_new_popen _IO_popen'), ('pclose', '__pclose _IO_new_pclose'),
               ('fgets', '_IO_fgets'), ('fread', '_IO_fread'), ('fwrite', '_IO_fwrite'), ('fprintf', '__fprintf _IO_fprintf'), ('fflush', '_IO_fflush __fflush'), ('fputs', '_IO_fputs'),
               ('vsnprintf', '__vsnprintf _IO_vsnprintf'), ('vsprintf', '_IO_vsprintf __vsprintf'), ('sprintf', '_IO_sprintf __sprintf'), ('snprintf', '__snprintf'), ('pread', '__libc_pread __pread pread64 __pread64'),
               ('lseek', '__lseek __libc_lseek lseek64'), ('fcntl', '__fcntl __libc_fcntl'), ('getpid', '__getpid'), ('time', '__time'), ('localtime_r', '__localtime_r'), ('mktime', '__mktime'),
               ('pthread_exit', '__pthread_exit'), ('memmove', '__memmove __GI_memmove'), ('strlen', '__strlen __GI_strlen'), ('strcpy', '__strcpy __GI_strcpy'), ('strchr', '__strchr __GI_strchr index'),
               ('strrchr', '__strrchr rindex'), ('strstr', '__strstr __GI_strstr'), ('memcmp', 'bcmp __memcmp'), ('fseek', 'fseeko fseeko64 _IO_fseek'), ('ftell', 'ftello ftello64 _IO_ftell'),
               ('sem_init', '__new_sem_init'), ('sem_wait', '__new_sem_wait'), ('sem_post', '__new_sem_post'), ('recv', '__recv __libc_recv'), ('send', '__send __libc_send'),
               ('__aeabi_idiv', '__divsi3'), ('__aeabi_uidiv', '__udivsi3'), ('__aeabi_dadd', '__adddf3'), ('__aeabi_dsub', '__subdf3'), ('__aeabi_dmul', '__muldf3'), ('__aeabi_ddiv', '__divdf3'),
               ('__aeabi_i2d', '__floatsidf'), ('__aeabi_ui2d', '__floatunsidf'), ('__aeabi_d2iz', '__fixdfsi'), ('__aeabi_d2uiz', '__fixunsdfsi'), ('__aeabi_f2d', '__extendsfdf2'), ('__aeabi_d2f', '__truncdfsf2'),
               ('__aeabi_l2d', '__floatdidf'), ('__aeabi_d2lz', '__fixdfdi'), ('__aeabi_lmul', '__muldi3'), ('__aeabi_fadd', '__addsf3'), ('__aeabi_fsub', '__subsf3'), ('__aeabi_fmul', '__mulsf3'),
               ('__aeabi_fdiv', '__divsf3'), ('__aeabi_i2f', '__floatsisf'), ('__aeabi_ui2f', '__floatunsisf'), ('__aeabi_f2iz', '__fixsfsi'), ('__aeabi_f2uiz', '__fixunssfsi'),
               ('__aeabi_d2ulz', '__fixunsdfdi'), ('__aeabi_ul2d', '__floatundidf'), ('__aeabi_f2lz', '__fixsfdi'), ('__aeabi_f2ulz', '__fixunssfdi'), ('__aeabi_l2f', '__floatdisf'), ('__aeabi_ul2f', '__floatundisf'),
               ('_Znwj', '_Znwm _ZnwjRKSt9nothrow_t'), ('_Znaj', '_Znam _ZnajRKSt9nothrow_t'), ('_ZdlPv', '_ZdlPvj _ZdlPvm'), ('_ZdaPv', '_ZdaPvj _ZdaPvm'), ('pow', '__pow __ieee754_pow'), ('sqrt', '__sqrt __ieee754_sqrt'),
               ('sin', '__sin'), ('cos', '__cos'), ('sincos', '__sincos'), ('exp', '__exp'), ('log', '__log'), ('floor', '__floor'), ('ceil', '__ceil'), ('atan2', '__atan2'), ('fmod', '__fmod'),
               ('_ZNSsC1EPKcRKSaIcE', '_ZNSsC2EPKcRKSaIcE'), ('_ZNSsC1ERKSs', '_ZNSsC2ERKSs'), ('_ZNSsD1Ev', '_ZNSsD2Ev'), ('_ZNSsC1Ev', '_ZNSsC2Ev')):
    for _x in _b.split(): ALIAS[_x] = _a

for _x in ('__open_2', '__open64_2'): ALIAS[_x] = 'open'
for _x in ('openat64', '__openat', '__openat64', '__libc_openat', '__libc_openat64', '__openat_nocancel', '__openat64_nocancel', '__openat_2', '__openat64_2'): ALIAS[_x] = 'openat'

def canon(name):
    """Name of a call target as it is compared: clone suffixes and veneers dropped, the aliases of a library function as one."""
    n = norm_name(name); return ALIAS.get(n, n)

# A fortified variant of a library function (`__read_chk`, `__sprintf_chk` ...) does what its base function does and takes the size of
# the destination (and, for the printf family, a flag) besides: (base function, positions of the argument words the base does not take).
CHK = {}
for _n, _b, _d in (('__sprintf_chk', 'sprintf', (1, 2)), ('__snprintf_chk', 'snprintf', (2, 3)), ('__vsprintf_chk', 'vsprintf', (1, 2)), ('__vsnprintf_chk', 'vsnprintf', (2, 3)),
                   ('__printf_chk', 'printf', (0,)), ('__fprintf_chk', 'fprintf', (1,)), ('__vprintf_chk', 'vprintf', (0,)), ('__vfprintf_chk', 'vfprintf', (1,)), ('__dprintf_chk', 'dprintf', (1,)),
                   ('__syslog_chk', 'syslog', (1,)), ('__vsyslog_chk', 'vsyslog', (1,)), ('__asprintf_chk', 'asprintf', (1,)), ('__vasprintf_chk', 'vasprintf', (1,)),
                   ('__memcpy_chk', 'memcpy', (3,)), ('__memmove_chk', 'memmove', (3,)), ('__mempcpy_chk', 'mempcpy', (3,)), ('__memset_chk', 'memset', (3,)), ('__strcpy_chk', 'strcpy', (2,)),
                   ('__stpcpy_chk', 'stpcpy', (2,)), ('__strncpy_chk', 'strncpy', (3,)), ('__stpncpy_chk', 'stpncpy', (3,)), ('__strcat_chk', 'strcat', (2,)), ('__strncat_chk', 'strncat', (3,)),
                   ('__read_chk', 'read', (3,)), ('__pread_chk', 'pread', (4,)), ('__recv_chk', 'recv', (3,)), ('__recvfrom_chk', 'recvfrom', (3,)), ('__fgets_chk', 'fgets', (1,)),
                   ('__fgets_unlocked_chk', 'fgets', (1,)), ('__fread_chk', 'fread', (1,)), ('__fread_unlocked_chk', 'fread', (1,)), ('__gets_chk', 'gets', (1,)), ('__poll_chk', 'poll', (3,)),
                   ('__ppoll_chk', 'ppoll', (5,)), ('__getcwd_chk', 'getcwd', (2,)), ('__readlink_chk', 'readlink', (3,)), ('__readlinkat_chk', 'readlinkat', (4,)), ('__realpath_chk', 'realpath', (2,)),
                   ('__gethostname_chk', 'gethostname', (2,)), ('__getdomainname_chk', 'getdomainname', (2,)), ('__ttyname_r_chk', 'ttyname_r', (3,)), ('__ptsname_r_chk', 'ptsname_r', (3,)),
                   ('__confstr_chk', 'confstr', (3,)), ('__getgroups_chk', 'getgroups', (2,)), ('__longjmp_chk', 'longjmp', ())):
    CHK[_n] = (_b, _d)

def family(name):
    """The function a call stands for when it is answered: the canonical name, a fortified variant as its base function
    (`__poll_chk` and `__poll` as `poll`, `__read_chk` and `__read` as `read`, `__sprintf_chk` as `sprintf`)."""
    n = canon(name); b = CHK.get(n)
    return canon(b[0]) if b else n
def base_args(name, vals):
    """The argument words of a call as its base function takes them: those of a fortified variant without the words only it has."""
    b = CHK.get(canon(name))
    if not b or not b[1]: return vals
    return [v for i, v in enumerate(vals) if i not in b[1]]
def famtable(d):
    """A table keyed by function name as given by a user (hook, configuration, command line) -> the same with every entry also under
    its canonical name and under its family (a name given exactly wins over an alias, an alias over the family)."""
    out = dict(d or {})
    for f in (canon, family):
        for k, v in (d or {}).items(): out.setdefault(f(k), v)
    return out
def famset(names): return set(names or ()) | {canon(k) for k in names or ()} | {family(k) for k in names or ()}
def retvals(values, name):
    """The values a call may return when a range is known: [exec] values, else the table of the library - by name, alias or family."""
    return (values or {}).get(name) or (values or {}).get(family(name)) or RETVALS.get(name) or RETVALS.get(family(name))

# ================================================================ values as they are compared
def _printable(b): return all(32 <= c < 127 or c in (9, 10, 13) for c in b)

class Norm:
    """Values of one run made comparable between two builds."""
    def __init__(self, cpu): self.cpu = cpu; self.img = cpu.img; self._ext = None
    def nv(self, v):
        v &= M32; c = self.cpu
        if v == c.J: return 'undef'
        if v < 0x1000: return v
        if v >= 0xfffff000: return v - (1 << 32)
        img = self.img
        if -0x10000 < v - img.callbacks[0] < 0x10000 and not img.lo <= v < img.end:      # a callback of the world (emu.CALLBACKS0: outside the file), or a number of bytes away from them
            nm = img.names.get(v & ~1)
            return 'fn:' + canon(nm) if nm is not None else 'fn:callback0%+d' % (v - img.callbacks[0])
        if img.lo <= v < img.end:
            nm = img.names.get(v & ~1)
            if nm is not None and v >= img.extlo: return 'fn:' + canon(nm)
            for nme, a in img.extdata.items():
                if a <= v < a + img.xsize(nme): return '&%s+%d' % (nme, v - a) if v != a else '&' + nme
            sec = img.sec_at(v)
            if sec is None and v >= img.extlo:              # near the slot of an outside function (arithmetic on a function pointer of the world): by that function, not by the address
                e = self._ext
                if e is None: e = self._ext = sorted((a, n) for n, a in img.ext.items())
                import bisect
                k = bisect.bisect_right(e, (v, '\xff')) - 1
                if k >= 0 and v - e[k][0] < 16: return 'fn:%s+%d' % (canon(e[k][1]), v - e[k][0])
            if sec is None and -0x10000 < v - img.callbacks[0] < 0x10000: return 'fn:callback0%+d' % (v - img.callbacks[0])     # ... or a number of bytes away from the callbacks a world plants
            if sec is not None:
                if nm is not None and sec[2] & 4: return 'fn:' + canon(nm)
                o = img.obj_at(v)
                if o is not None: return ('&%s+%d' % (re.sub(r'\.\d+$', '', o[0]), v - o[1])) if v != o[1] else '&' + re.sub(r'\.\d+$', '', o[0])
                if not sec[2] & 1 and not sec[2] & 4:               # read-only data without a symbol: a string literal, else its bytes
                    s = c.mem.cstr(v, 4096)
                    if s is not None and _printable(s):       # (a string constant; '…' in front: the address is inside one, not at its start)
                        try: mid = bool(s) and v > sec[1] and c.mem.r8(v - 1) != 0
                        except Stop: mid = False
                        return '"%s%s"' % ('\u2026' if mid else '', s.decode('latin1'))
                    try: return 'ro:' + c.mem.rd(v, 8).hex()
                    except Stop: return '&' + sec[0]
                if sec[2] & 4:                              # inside a function, not its start: a number (a length, a colour - 80000 is no pointer into
                    return v if img.func_at(v) else '&' + sec[0]      # the code; were it named `function+offset`, two different numbers could read the same)
                return '&' + sec[0]
            return v
        if HEAP0 <= v < c.heapr.hi:
            h = c.heap_of(v)
            return 'heap%d+%d' % (h[0], v - h[1]) if h else 'heap?'
        if INBUF0 <= v < c.inr.hi:
            for nme, lo, n in c.inbufs:
                if lo <= v < lo + n + 8: return '%s+%d' % (nme, v - lo) if v != lo else nme
            return 'in?'
        if c.stack.lo <= v < c.stack.hi: return 'stack' if v < c.sp0 else 'arg+%d' % (v - c.sp0)
        if TLS0 <= v < TLS0 + 0x1000: return 'tls+%d' % (v - TLS0)
        return v
    _NUM = re.compile(r'(?<![0-9a-zA-Z.])(0[xX][0-9a-fA-F]{5,8})(?![0-9a-zA-Z.])|(?<![0-9a-zA-Z.])(?=[0-9]*[a-fA-F])(?=[a-fA-F]*[0-9])([0-9a-fA-F]{5,8})(?![0-9a-zA-Z.])|(?<![0-9.])([0-9]{5,10})(?![0-9.])')
    def ctext(self, t):
        """Text as it is compared: a number in it that is an address (a pointer printed with %p / %x / %d - of the stack, the heap, a
        symbol) is replaced by what the address stands for, so that two builds with other addresses print the same. This is the
        reading of text whose making was not seen (a string in memory): 0x... and decimal digits as before; hexadecimal digits
        without 0x only when a letter is among them and the address names an object or a block of the run. Text the library layer
        formats itself is named conversion by conversion (cfmt with norm=)."""
        if not any(ch.isdigit() for ch in t): return t
        def rp(m):
            if m.group(2):
                n = self.nv(int(m.group(2), 16)) if int(m.group(2), 16) >= 0x8000 else None
                return '<%s>' % n if (isinstance(n, str) and n != 'undef' and n[:1] != '"' and n[:3] not in ('ro:', 'fn:') and n[:2] != '&.') else m.group(2)
            v = int(m.group(1), 16) if m.group(1) else int(m.group(3))
            if v > M32 or v < 0x8000: return m.group(0)
            n = self.nv(v)
            return '<%s>' % n if isinstance(n, str) and n != 'undef' else m.group(0)
        return self._NUM.sub(rp, t)
    def q(self, prefix, t, c=None):
        """An item for text t: (prefix"text with addresses named", prefix"text as it is"); c: the text with its addresses named
        already (by cfmt)."""
        if c is None: c = self.ctext(t)
        return ('%s"%s"' % (prefix, c), '%s"%s"' % (prefix, t) if c != t else None)
    def ptr(self, v):
        """A value that may point to a string -> (normalised value, with the text when the bytes there are a printable string; the same
        with the text as it is when naming the addresses in it changed it, else None)."""
        n = self.nv(v)
        if not isinstance(n, str) or n[:1] == '"' or n[:3] in ('fn:', 'und', 'ro:'): return n, None
        c = self.cpu
        if n[:1] == '&' and c.xlo <= (v & M32) < c.xhi: return n, None
        s = c.mem.cstr(v & M32, 4096)
        if s and _printable(s):                             # (an empty 'string' says nothing: a buffer that is yet to be filled begins with any byte)
            t = s.decode('latin1'); ct = self.ctext(t)
            return '%s"%s"' % (n, ct), ('%s"%s"' % (n, t) if ct != t else None)
        k = s.find(bytes([c.J & 0xff])) if s else -1        # text that runs into bytes nothing wrote (a `%s` of a buffer that was not filled):
        if k >= 4 and _printable(s[:k]):                    # the text up to there is behaviour, the rest is not
            t = s[:k].decode('latin1'); ct = self.ctext(t)
            return '%s"%s\u2026"' % (n, ct), ('%s"%s\u2026"' % (n, t) if ct != t else None)
        return n, None
    def text(self, v):
        """A value known to point to a string: its text (None for a null pointer)."""
        if v & M32 == 0: return None
        c = self.cpu
        if c.xlo <= (v & M32) < c.xhi: return '<code>'
        s = c.mem.cstr(v & M32, 4096)
        if s is None: return '<bad pointer>'
        k = s.find(bytes([c.J & 0xff]))                     # bytes nothing wrote (a buffer the callee is to fill): shown as '…', whatever lies behind them
        return s.decode('latin1') if k < 0 else s[:k].decode('latin1') + '\u2026'

# ================================================================ printf / scanf
_CONV = re.compile(r"%([-+ #0']*)(\*|\d+)?(?:\.(\*|\d*))?(hh|h|ll|l|q|j|z|t|L)?([a-zA-Z%])")

class Va:
    """Variable arguments of a call: words r0-r3 then the stack (start = index of the first one), or the words at a va_list address."""
    def __init__(self, cpu, start=None, addr=None):
        self.c = cpu; self.i = start; self.a = addr; self.sp = cpu.r[13]
    def word(self):
        c = self.c
        if self.a is not None: v = c.mem.r32(self.a); self.a += 4; return v
        i = self.i; self.i += 1
        return c.r[i] if i < 4 else c.mem.r32(self.sp + 4 * (i - 4))
    def dword(self):
        if self.a is not None: self.a = (self.a + 7) & ~7
        else: self.i += self.i & 1
        lo = self.word(); return lo | (self.word() << 32)

def cfmt(cpu, fmt, va, norm=None):
    """C printf formatting of the string fmt (text) with the arguments of va -> text (Latin-1). norm (a Norm): -> (text, the text
    as it is compared): a 32-bit integer or pointer conversion whose value is an address of the run reads `<what it stands for>`
    there - the conversion says whether the digits are decimal or hexadecimal - and a string argument is named by Norm.ctext."""
    out = []; i = 0; mem = cpu.mem; alt = {}                    # alt: index in out -> the piece as it is compared
    def named(v):
        v &= M32
        if norm is None or v < 0x8000: return
        n = norm.nv(v)
        if isinstance(n, str) and n != 'undef': alt[len(out)] = '<%s>' % n
    while i < len(fmt):
        c = fmt[i]
        if c != '%': out.append(c); i += 1; continue
        m = _CONV.match(fmt, i)
        if not m: out.append(c); i += 1; continue
        i = m.end(); fl, wd, pr, ln, cv = m.groups(); fl = fl.replace("'", '')
        if cv == '%': out.append('%'); continue
        if wd == '*':
            w = s32(va.word()); wd = str(abs(w)); fl += '-' if w < 0 else ''
        if pr == '*': p = s32(va.word()); pr = str(p) if p >= 0 else None
        spec = '%' + fl + (wd or '') + ('.' + pr if pr is not None else '')
        try:
            if cv in 'fFeEgGaA': out.append((spec + (cv if cv not in 'aAF' else 'f' if cv == 'F' else 'e')) % u2d(va.dword()))
            elif cv in 'diouxX':
                if ln in ('ll', 'q', 'j', 'L'):
                    v = va.dword(); v -= (1 << 64) if (cv in 'di' and v >> 63) else 0
                else:
                    v = va.word()
                    if ln == 'h': v &= 0xffff; v -= 0x10000 if (cv in 'di' and v & 0x8000) else 0
                    elif ln == 'hh': v &= 0xff; v -= 0x100 if (cv in 'di' and v & 0x80) else 0
                    else:
                        named(v)
                        if cv in 'di': v = s32(v)
                sp2 = spec if cv in 'di' else spec.replace('+', '').replace(' ', '')
                out.append((sp2 + ('d' if cv in 'diu' else cv)) % v)
            elif cv == 's':
                p = va.word(); s = cpu.cstr(p, 1 << 16) if p else b'(null)'
                t_ = (spec + 's') % ('<bad pointer>' if s is None else s.decode('latin1'))
                if norm is not None and s is not None:
                    n_ = norm.ctext(t_)
                    if n_ != t_: alt[len(out)] = n_
                out.append(t_)
            elif cv == 'c': out.append((spec + 'c') % chr(va.word() & 0xff))
            elif cv == 'p': v = va.word(); named(v); out.append((spec + 's') % ('0x%x' % v if v else '(nil)'))
            elif cv == 'n': mem.w32(va.word(), len(''.join(out)))
            elif cv == 'm': out.append('Success')
            else: out.append(m.group(0))
        except (ValueError, TypeError): out.append(m.group(0))
    if norm is None: return ''.join(out)
    return ''.join(out), ''.join(alt.get(k, x) for k, x in enumerate(out))

_NUMRE = {10: re.compile(r'[-+]?\d+'), 16: re.compile(r'[-+]?(?:0[xX])?[0-9a-fA-F]+'), 8: re.compile(r'[-+]?[0-7]+'), 0: re.compile(r'[-+]?(?:0[xX][0-9a-fA-F]+|0[0-7]*|[1-9]\d*)')}
_FLTRE = re.compile(r'[-+]?(?:0[xX][0-9a-fA-F]+(?:\.[0-9a-fA-F]*)?(?:[pP][-+]?\d+)?|(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?|inf(?:inity)?|nan)', re.I)

def parse_int(s, base):
    """strtol: (value, characters used) of text s."""
    k = len(s) - len(s.lstrip(' \t\n\v\f\r'))
    if base not in (0, 8, 10, 16):
        digs = '0123456789abcdefghijklmnopqrstuvwxyz'[:max(2, min(base, 36))]
        m = re.compile(r'[-+]?[%s]+' % digs, re.I).match(s, k)
        return (int(m.group(0), base), m.end()) if m else (0, 0)
    m = _NUMRE[base].match(s, k)
    if not m: return 0, 0
    t = m.group(0)
    if base == 0 and re.fullmatch(r'[-+]?0[0-7]+', t): return int(t, 8), m.end()
    try: return int(t, base if base else 0), m.end()
    except ValueError: return int(t.lower().replace('0x', ''), 16), m.end()
def parse_float(s):
    k = len(s) - len(s.lstrip(' \t\n\v\f\r')); m = _FLTRE.match(s, k)
    if not m: return 0.0, 0
    t = m.group(0)
    try: return (float.fromhex(t) if 'x' in t.lower() else float(t)), m.end()
    except (ValueError, OverflowError): return 0.0, m.end()
def _clampi(v, bits, signed):
    if signed: return max(-(1 << (bits - 1)), min((1 << (bits - 1)) - 1, v))
    return v & ((1 << bits) - 1)

def cscanf(cpu, text, fmt, va):
    """sscanf of text with format fmt (both text): stores through the pointers of va -> number of conversions stored."""
    i = 0; p = 0; n = 0; mem = cpu.mem
    while i < len(fmt):
        c = fmt[i]
        if c.isspace():
            while p < len(text) and text[p].isspace(): p += 1
            i += 1; continue
        if c != '%':
            if p < len(text) and text[p] == c: p += 1; i += 1; continue
            break
        m = re.compile(r'%(\*)?(\d+)?(hh|h|ll|l|L|q|j|z|t)?(\[\^?\]?[^\]]*\]|[a-zA-Z%])').match(fmt, i)
        if not m: break
        i = m.end(); sup, wd, ln, cv = m.groups(); wd = int(wd) if wd else None
        if cv == '%':
            if p < len(text) and text[p] == '%': p += 1; continue
            break
        if cv == 'n':
            if not sup: mem.w32(va.word(), p)
            continue
        if cv[0] not in 'c[':
            while p < len(text) and text[p].isspace(): p += 1
        if p >= len(text): return n if n else M32
        seg = text[p:p + wd] if wd else text[p:]
        if cv in 'diuxXo':
            v, k = parse_int(seg, {'d': 10, 'u': 10, 'i': 0, 'x': 16, 'X': 16, 'o': 8}[cv])
            if not k: break
            if not sup:
                a = va.word()
                if ln in ('ll', 'q', 'j', 'L'): mem.wr(a, struct.pack('<Q', v & M64))
                elif ln == 'h': mem.wr(a, struct.pack('<H', v & 0xffff))
                elif ln == 'hh': mem.wr(a, bytes([v & 0xff]))
                else: mem.w32(a, v)
                n += 1
            p += k
        elif cv in 'fFeEgGaA':
            v, k = parse_float(seg)
            if not k: break
            if not sup:
                a = va.word(); mem.wr(a, struct.pack('<d', v) if ln in ('l', 'L') else struct.pack('<I', f2u(v))); n += 1
            p += k
        elif cv == 's':
            k = 0
            while k < len(seg) and not seg[k].isspace(): k += 1
            if not k: break
            if not sup: mem.wr(va.word(), seg[:k].encode('latin1') + b'\0'); n += 1
            p += k
        elif cv == 'c':
            k = wd or 1
            if len(seg) < k: break
            if not sup: mem.wr(va.word(), seg[:k].encode('latin1')); n += 1
            p += k
        elif cv[0] == '[':
            neg = cv[1] == '^'; body = cv[2 if neg else 1:-1]; chars = set(); j = 0
            while j < len(body):
                if j + 2 < len(body) and body[j + 1] == '-': chars.update(chr(x) for x in range(ord(body[j]), ord(body[j + 2]) + 1)); j += 3
                else: chars.add(body[j]); j += 1
            k = 0
            while k < len(seg) and ((seg[k] in chars) != neg): k += 1
            if not k: break
            if not sup: mem.wr(va.word(), seg[:k].encode('latin1') + b'\0'); n += 1
            p += k
        else: break
    return n

# ================================================================ models of library functions
# name: (argument kinds, class, function(lib, cpu, a) -> int | ('d', float) | ('f', float) | ('x', 64-bit int) | None (no value))
#   kinds: p pointer / i integer word, x 64-bit integer, d double, f float; a trailing * : variable arguments follow
#   class: pure (computes only) / mem (writes memory) / out (text to a stream) / rec (recorded as a call event) / exit (does not return)
MODELS = {}
def model(names, kinds, cls='pure'):
    def deco(f):
        for n in names.split(): MODELS[n] = (kinds, cls, f)
        return f
    return deco
def _cs(c, a, mx=1 << 16):
    s = c.cstr(a, mx)
    if s is None: raise Stop('fault', 'string at 0x%x' % (a & M32))
    return s
def _sgn(a, b): return ((a > b) - (a < b)) & M32

@model('strlen', 'p')
def _m(L, c, a): return len(_cs(c, a[0]))
@model('strnlen', 'pi')
def _m(L, c, a): return min(len(_cs(c, a[0], a[1]) if c.mem.cstr(a[0], a[1]) is not None else b'x' * a[1]), a[1])
@model('strcmp strcoll', 'pp')
def _m(L, c, a): x = _cs(c, a[0]); y = _cs(c, a[1]); L.cmp(x, y, a[0], a[1], True); return _sgn(x, y)
@model('strncmp', 'ppi')
def _m(L, c, a): x = _cs(c, a[0])[:a[2]]; y = _cs(c, a[1])[:a[2]]; L.cmp(x, y, a[0], a[1]); return _sgn(x, y)
@model('strcasecmp', 'pp')
def _m(L, c, a): x = _cs(c, a[0]); y = _cs(c, a[1]); L.cmp(x, y, a[0], a[1], True); return _sgn(x.lower(), y.lower())
@model('strncasecmp', 'ppi')
def _m(L, c, a): x = _cs(c, a[0])[:a[2]]; y = _cs(c, a[1])[:a[2]]; L.cmp(x, y, a[0], a[1]); return _sgn(x.lower(), y.lower())
@model('memcmp', 'ppi')
def _m(L, c, a):
    if not a[2]: return 0
    x = c.mem.rd(a[0], a[2]); y = c.mem.rd(a[1], a[2]); L.cmp(x, y, a[0], a[1]); return _sgn(x, y)
@model('strchr', 'pi')
def _m(L, c, a):
    s = _cs(c, a[0]); ch = a[1] & 0xff
    if ch == 0: return a[0] + len(s)
    k = s.find(bytes([ch])); return 0 if k < 0 else a[0] + k
@model('strrchr', 'pi')
def _m(L, c, a):
    s = _cs(c, a[0]); ch = a[1] & 0xff
    if ch == 0: return a[0] + len(s)
    k = s.rfind(bytes([ch])); return 0 if k < 0 else a[0] + k
@model('memchr', 'pii')
def _m(L, c, a):
    if not a[2]: return 0
    k = c.mem.rd(a[0], a[2]).find(bytes([a[1] & 0xff])); return 0 if k < 0 else a[0] + k
@model('strstr', 'pp')
def _m(L, c, a): h = _cs(c, a[0]); nd = _cs(c, a[1]); L.cmp(h, nd, a[0], a[1]); k = h.find(nd); return 0 if k < 0 else a[0] + k
@model('strcasestr', 'pp')
def _m(L, c, a): h = _cs(c, a[0]); nd = _cs(c, a[1]); L.cmp(h, nd, a[0], a[1]); k = h.lower().find(nd.lower()); return 0 if k < 0 else a[0] + k
@model('strpbrk', 'pp')
def _m(L, c, a):
    s = _cs(c, a[0]); acc = _cs(c, a[1])
    for k, ch in enumerate(s):
        if ch in acc: return a[0] + k
    return 0
@model('strspn', 'pp')
def _m(L, c, a):
    s = _cs(c, a[0]); acc = _cs(c, a[1]); k = 0
    while k < len(s) and s[k] in acc: k += 1
    return k
@model('strcspn', 'pp')
def _m(L, c, a):
    s = _cs(c, a[0]); acc = _cs(c, a[1]); k = 0
    while k < len(s) and s[k] not in acc: k += 1
    return k
@model('atoi atol', 'p')
def _m(L, c, a): return _clampi(parse_int(_cs(c, a[0]).decode('latin1'), 10)[0], 32, True) & M32
@model('atoll', 'p')
def _m(L, c, a): return ('x', parse_int(_cs(c, a[0]).decode('latin1'), 10)[0] & M64)
@model('atof', 'p')
def _m(L, c, a): return ('d', parse_float(_cs(c, a[0]).decode('latin1'))[0])
def _strtol(bits, signed):
    def f(L, c, a):
        s = _cs(c, a[0]).decode('latin1'); v, k = parse_int(s, s32(a[2]))
        if a[1]: c.mem.w32(a[1], a[0] + k)
        if signed: v = max(-(1 << (bits - 1)), min((1 << (bits - 1)) - 1, v))
        else: v = ((1 << bits) - 1) if abs(v) >> bits else v
        return (v & M32) if bits == 32 else ('x', v & M64)
    return f
MODELS['strtol'] = ('ppi', 'mem', _strtol(32, True)); MODELS['strtoul'] = ('ppi', 'mem', _strtol(32, False))
MODELS['strtoll'] = ('ppi', 'mem', _strtol(64, True)); MODELS['strtoull'] = ('ppi', 'mem', _strtol(64, False))
@model('strtod', 'pp', 'mem')
def _m(L, c, a):
    v, k = parse_float(_cs(c, a[0]).decode('latin1'))
    if a[1]: c.mem.w32(a[1], a[0] + k)
    return ('d', v)
@model('strtof', 'pp', 'mem')
def _m(L, c, a):
    v, k = parse_float(_cs(c, a[0]).decode('latin1'))
    if a[1]: c.mem.w32(a[1], a[0] + k)
    return ('f', v)
@model('abs labs', 'i')
def _m(L, c, a): return abs(s32(a[0])) & M32
for _n, _f in (('toupper', lambda ch: ch - 32 if 97 <= ch <= 122 else ch), ('tolower', lambda ch: ch + 32 if 65 <= ch <= 90 else ch), ('isdigit', lambda ch: 48 <= ch <= 57),
               ('isalpha', lambda ch: 65 <= ch <= 90 or 97 <= ch <= 122), ('isalnum', lambda ch: 48 <= ch <= 57 or 65 <= ch <= 90 or 97 <= ch <= 122), ('isspace', lambda ch: ch in (32, 9, 10, 11, 12, 13)),
               ('isxdigit', lambda ch: 48 <= ch <= 57 or 65 <= ch <= 70 or 97 <= ch <= 102), ('isupper', lambda ch: 65 <= ch <= 90), ('islower', lambda ch: 97 <= ch <= 122),
               ('isprint', lambda ch: 32 <= ch < 127), ('ispunct', lambda ch: 33 <= ch < 127 and not (48 <= ch <= 57 or 65 <= ch <= 90 or 97 <= ch <= 122))):
    MODELS[_n] = ('i', 'pure', (lambda f: lambda L, c, a: int(f(s32(a[0]))) & M32)(_f))
# ---- writers
@model('strcpy', 'pp', 'mem')
def _m(L, c, a): c.mem.wr(a[0], _cs(c, a[1]) + b'\0'); return a[0]
@model('__strcpy_chk', 'ppi', 'mem')
def _m(L, c, a): c.mem.wr(a[0], _cs(c, a[1]) + b'\0'); return a[0]
@model('stpcpy __stpcpy_chk', 'pp', 'mem')
def _m(L, c, a): s = _cs(c, a[1]); c.mem.wr(a[0], s + b'\0'); return a[0] + len(s)
@model('strncpy __strncpy_chk', 'ppi', 'mem')
def _m(L, c, a):
    L.big(a[2]); s = (c.mem.cstr(a[1], a[2]) or c.mem.rd(a[1], a[2]))[:a[2]]; c.mem.wr(a[0], s + b'\0' * (a[2] - len(s))); return a[0]
@model('strcat __strcat_chk', 'pp', 'mem')
def _m(L, c, a): c.mem.wr(a[0] + len(_cs(c, a[0])), _cs(c, a[1]) + b'\0'); return a[0]
@model('strncat __strncat_chk', 'ppi', 'mem')
def _m(L, c, a): c.mem.wr(a[0] + len(_cs(c, a[0])), _cs(c, a[1])[:a[2]] + b'\0'); return a[0]
@model('memcpy memmove __memcpy_chk __memmove_chk __aeabi_memcpy __aeabi_memcpy4 __aeabi_memcpy8 __aeabi_memmove __aeabi_memmove4 __aeabi_memmove8', 'ppi', 'mem')
def _m(L, c, a):
    L.big(a[2])
    if a[2]: c.mem.wr(a[0], c.mem.rd(a[1], a[2]))
    return a[0]
@model('mempcpy', 'ppi', 'mem')
def _m(L, c, a):
    L.big(a[2])
    if a[2]: c.mem.wr(a[0], c.mem.rd(a[1], a[2]))
    return a[0] + a[2]
@model('memset __memset_chk', 'pii', 'mem')
def _m(L, c, a): L.big(a[2]); c.mem.wr(a[0], bytes([a[1] & 0xff]) * a[2]); return a[0]
@model('__aeabi_memset __aeabi_memset4 __aeabi_memset8', 'pii', 'mem')
def _m(L, c, a): L.big(a[1]); c.mem.wr(a[0], bytes([a[2] & 0xff]) * a[1]); return None
@model('bzero __aeabi_memclr __aeabi_memclr4 __aeabi_memclr8', 'pi', 'mem')
def _m(L, c, a): L.big(a[1]); c.mem.wr(a[0], bytes(a[1])); return None
def _tok(L, c, s, delim, save):
    """strtok_r on memory: save = address of the saved position (a word)."""
    p = s or c.mem.r32(save)
    if not p: return 0
    d = _cs(c, delim)
    while True:
        ch = c.mem.r8(p)
        if ch == 0: c.mem.w32(save, 0); return 0
        if ch not in d: break
        p += 1
    st = p
    while True:
        ch = c.mem.r8(p)
        if ch == 0: c.mem.w32(save, 0); return st
        if ch in d: c.mem.wr(p, b'\0'); c.mem.w32(save, p + 1); return st
        p += 1
@model('strtok', 'pp', 'mem')
def _m(L, c, a): return _tok(L, c, a[0], a[1], L.static('strtok', 4))
@model('strtok_r __strtok_r', 'ppp', 'mem')
def _m(L, c, a): return _tok(L, c, a[0], a[1], a[2])
@model('strsep', 'pp', 'mem')
def _m(L, c, a):
    p = c.mem.r32(a[0])
    if not p: return 0
    d = _cs(c, a[1]); s = _cs(c, p)
    for k, ch in enumerate(s):
        if ch in d: c.mem.wr(p + k, b'\0'); c.mem.w32(a[0], p + k + 1); return p
    c.mem.w32(a[0], 0); return p
# ---- formatting
def _sprintf(fi, lim=None, va=False):
    def f(L, c, a):
        w = L.words(fi + 2)
        fmt = _cs(c, w[fi]).decode('latin1')
        txt = cfmt(c, fmt, Va(c, addr=w[fi + 1]) if va else Va(c, start=fi + 1)).encode('latin1')
        if lim is None: c.mem.wr(w[0], txt + b'\0')
        elif w[lim]: c.mem.wr(w[0], txt[:w[lim] - 1] + b'\0')
        return len(txt)
    return f
for _n, _fi, _lim, _va in (('sprintf', 1, None, 0), ('__sprintf_chk', 3, None, 0), ('snprintf', 2, 1, 0), ('__snprintf_chk', 4, 1, 0), ('vsprintf', 1, None, 1), ('__vsprintf_chk', 3, None, 1),
                           ('vsnprintf', 2, 1, 1), ('__vsnprintf_chk', 4, 1, 1)):
    MODELS[_n] = ('*', 'mem', _sprintf(_fi, _lim, _va))
def _printf(fi, stream=None, va=False):
    def f(L, c, a):
        w = L.words(fi + 2); fmt = _cs(c, w[fi]).decode('latin1')
        txt, ntxt = cfmt(c, fmt, Va(c, addr=w[fi + 1]) if va else Va(c, start=fi + 1), L.N)
        L.out('stdout' if stream is None else L.N.nv(w[stream]), txt, ntxt); return len(txt)
    return f
for _n, _fi, _st, _va in (('printf', 0, None, 0), ('__printf_chk', 1, None, 0), ('fprintf', 1, 0, 0), ('__fprintf_chk', 2, 0, 0), ('vprintf', 0, None, 1), ('__vprintf_chk', 1, None, 1),
                          ('vfprintf', 1, 0, 1), ('__vfprintf_chk', 2, 0, 1), ('dprintf', 1, 0, 0), ('__dprintf_chk', 2, 0, 0)):
    MODELS[_n] = ('*', 'out', _printf(_fi, _st, _va))
@model('puts', 'p', 'out')
def _m(L, c, a): L.out('stdout', _cs(c, a[0]).decode('latin1') + '\n'); return 1
@model('putchar putchar_unlocked', 'i', 'out')
def _m(L, c, a): L.out('stdout', chr(a[0] & 0xff)); return a[0] & 0xff
@model('fputs fputs_unlocked', 'pp', 'out')
def _m(L, c, a): L.out(L.N.nv(a[1]), _cs(c, a[0]).decode('latin1')); return 1
@model('fputc putc _IO_putc', 'ip', 'out')
def _m(L, c, a): L.out(L.N.nv(a[1]), chr(a[0] & 0xff)); return a[0] & 0xff
@model('fwrite fwrite_unlocked', 'piip', 'out')
def _m(L, c, a):
    n = a[1] * a[2]; L.big(n); L.out(L.N.nv(a[3]), c.mem.rd(a[0], n).decode('latin1') if n else ''); return a[2]
@model('sscanf', '*', 'mem')
def _m(L, c, a):
    w = L.words(2); return cscanf(c, _cs(c, w[0]).decode('latin1'), _cs(c, w[1]).decode('latin1'), Va(c, start=2)) & M32
@model('vsscanf __isoc99_vsscanf', 'ppp', 'mem')
def _m(L, c, a): return cscanf(c, _cs(c, a[0]).decode('latin1'), _cs(c, a[1]).decode('latin1'), Va(c, addr=a[2])) & M32
# ---- allocation: recorded (the sizes are behaviour), answered by the allocator of the emulator
@model('malloc _Znwj _Znaj', 'i', 'rec')
def _m(L, c, a): return L.alloc(a[0])
@model('calloc', 'ii', 'rec')
def _m(L, c, a): return L.alloc(a[0] * a[1], zero=True)
@model('realloc', 'pi', 'rec')
def _m(L, c, a):
    if not a[0]: return L.alloc(a[1])
    h = c.heap_of(a[0]); p = L.alloc(a[1])
    if p and h is not None and min(h[2], a[1]): c.mem.wr(p, c.mem.rd(h[1], min(h[2], a[1])))
    if p and h is not None: c.heaps[h[0]][2] = True
    return p
@model('free _ZdlPv _ZdaPv', 'p', 'rec')
def _m(L, c, a):
    h = c.heap_of(a[0])
    if h is not None: c.heaps[h[0]][2] = True
    return None
@model('strdup', 'p', 'rec')
def _m(L, c, a):
    s = _cs(c, a[0]); p = L.alloc(len(s) + 1)
    if p: c.mem.wr(p, s + b'\0')
    return p
@model('strndup', 'pi', 'rec')
def _m(L, c, a):
    s = _cs(c, a[0])[:a[1]]; p = L.alloc(len(s) + 1)
    if p: c.mem.wr(p, s + b'\0')
    return p
# ---- integer helpers of the compiler runtime
def _idiv(a, b):
    if b == 0: return 0, 0
    q = abs(a) // abs(b); q = -q if (a < 0) != (b < 0) else q
    return q, a - q * b
@model('__aeabi_idiv', 'ii')
def _m(L, c, a): return _idiv(s32(a[0]), s32(a[1]))[0] & M32
@model('__aeabi_uidiv', 'ii')
def _m(L, c, a): return a[0] // a[1] if a[1] else 0
@model('__modsi3', 'ii')
def _m(L, c, a): return _idiv(s32(a[0]), s32(a[1]))[1] & M32
@model('__umodsi3', 'ii')
def _m(L, c, a): return a[0] % a[1] if a[1] else 0
@model('__aeabi_idivmod', 'ii')
def _m(L, c, a): q, r = _idiv(s32(a[0]), s32(a[1])); return ('x', (q & M32) | (r & M32) << 32)
@model('__aeabi_uidivmod', 'ii')
def _m(L, c, a): return ('x', (a[0] // a[1]) | (a[0] % a[1]) << 32) if a[1] else ('x', 0)
def _s64(v): return v - (1 << 64) if v >> 63 else v
@model('__aeabi_ldivmod', 'xx')
def _m(L, c, a): q, r = _idiv(_s64(a[0]), _s64(a[1])); c.r[2] = r & M32; c.r[3] = (r >> 32) & M32; L.keep = 0xc; return ('x', q & M64)
@model('__aeabi_uldivmod', 'xx')
def _m(L, c, a):
    q, r = (a[0] // a[1], a[0] % a[1]) if a[1] else (0, 0)
    c.r[2] = r & M32; c.r[3] = (r >> 32) & M32; L.keep = 0xc; return ('x', q)
@model('__divdi3', 'xx')
def _m(L, c, a): return ('x', _idiv(_s64(a[0]), _s64(a[1]))[0] & M64)
@model('__moddi3', 'xx')
def _m(L, c, a): return ('x', _idiv(_s64(a[0]), _s64(a[1]))[1] & M64)
@model('__udivdi3', 'xx')
def _m(L, c, a): return ('x', a[0] // a[1] if a[1] else 0)
@model('__umoddi3', 'xx')
def _m(L, c, a): return ('x', a[0] % a[1] if a[1] else 0)
@model('__aeabi_lmul', 'xx')
def _m(L, c, a): return ('x', (a[0] * a[1]) & M64)
@model('__aeabi_llsl __ashldi3', 'xi')
def _m(L, c, a): return ('x', (a[0] << (a[1] & 63)) & M64)
@model('__aeabi_llsr __lshrdi3', 'xi')
def _m(L, c, a): return ('x', a[0] >> (a[1] & 63))
@model('__aeabi_lasr __ashrdi3', 'xi')
def _m(L, c, a): return ('x', (_s64(a[0]) >> (a[1] & 63)) & M64)
@model('__clzsi2', 'i')
def _m(L, c, a): return 32 - a[0].bit_length()
@model('__ctzsi2', 'i')
def _m(L, c, a): return (a[0] & -a[0]).bit_length() - 1 if a[0] else 32
@model('__popcountsi2', 'i')
def _m(L, c, a): return bin(a[0]).count('1')
# ---- soft-float helpers (the values travel in core registers whatever the float ABI: kinds X = the bits of a double, W = of a float)
def _fop(f):
    def g(*a):
        try: return f(*a)
        except (OverflowError, ValueError): return math.inf
        except ZeroDivisionError: return math.nan if (a[0] != a[0] or a[0] == 0) else math.copysign(math.inf, a[0]) * math.copysign(1.0, a[1])
    return g
_add = _fop(lambda x, y: x + y); _sub = _fop(lambda x, y: x - y); _mul = _fop(lambda x, y: x * y); _dv = _fop(lambda x, y: x / y)
def _dbl(names, f, n=2):
    for nm in names.split(): MODELS[nm] = ('x' * n, 'pure', (lambda f: lambda L, c, a: ('x', d2u(f(*[u2d(v) for v in a]))))(f))
def _flt(names, f, n=2):
    for nm in names.split(): MODELS[nm] = ('i' * n, 'pure', (lambda f: lambda L, c, a: f2u(u2f(f2u(f(*[u2f(v) for v in a])))))(f))
_dbl('__aeabi_dadd', _add); _dbl('__aeabi_dsub', _sub); _dbl('__aeabi_drsub', lambda x, y: _sub(y, x)); _dbl('__aeabi_dmul', _mul); _dbl('__aeabi_ddiv', _dv); _dbl('__negdf2 __aeabi_dneg', lambda x: -x, 1)
_flt('__aeabi_fadd', _add); _flt('__aeabi_fsub', _sub); _flt('__aeabi_frsub', lambda x, y: _sub(y, x)); _flt('__aeabi_fmul', _mul); _flt('__aeabi_fdiv', _dv); _flt('__negsf2 __aeabi_fneg', lambda x: -x, 1)
for _n, _f in (('eq', lambda x, y: x == y), ('lt', lambda x, y: x < y), ('le', lambda x, y: x <= y), ('gt', lambda x, y: x > y), ('ge', lambda x, y: x >= y), ('un', lambda x, y: x != x or y != y)):
    MODELS['__aeabi_dcmp' + _n] = ('xx', 'pure', (lambda f: lambda L, c, a: int(f(u2d(a[0]), u2d(a[1]))))(_f))
    MODELS['__aeabi_fcmp' + _n] = ('ii', 'pure', (lambda f: lambda L, c, a: int(f(u2f(a[0]), u2f(a[1]))))(_f))
def _cmp3(un):
    def f(x, y):
        if x != x or y != y: return un
        return (x > y) - (x < y)
    return f
for _n, _u in (('__eqdf2', 1), ('__nedf2', 1), ('__ltdf2', 1), ('__ledf2', 1), ('__gtdf2', -1), ('__gedf2', -1), ('__cmpdf2', 1)):
    MODELS[_n] = ('xx', 'pure', (lambda g: lambda L, c, a: g(u2d(a[0]), u2d(a[1])) & M32)(_cmp3(_u)))
for _n, _u in (('__eqsf2', 1), ('__nesf2', 1), ('__ltsf2', 1), ('__lesf2', 1), ('__gtsf2', -1), ('__gesf2', -1), ('__cmpsf2', 1)):
    MODELS[_n] = ('ii', 'pure', (lambda g: lambda L, c, a: g(u2f(a[0]), u2f(a[1])) & M32)(_cmp3(_u)))
def _f2i(x, lo, hi):
    if x != x: return 0
    if x in (math.inf, -math.inf): return hi if x > 0 else lo
    return max(lo, min(hi, int(x)))
MODELS['__aeabi_d2iz'] = ('x', 'pure', lambda L, c, a: _f2i(u2d(a[0]), -(1 << 31), (1 << 31) - 1) & M32)
MODELS['__aeabi_d2uiz'] = ('x', 'pure', lambda L, c, a: _f2i(u2d(a[0]), 0, M32))
MODELS['__aeabi_d2lz'] = ('x', 'pure', lambda L, c, a: ('x', _f2i(u2d(a[0]), -(1 << 63), (1 << 63) - 1) & M64))
MODELS['__aeabi_d2ulz'] = ('x', 'pure', lambda L, c, a: ('x', _f2i(u2d(a[0]), 0, M64)))
MODELS['__aeabi_f2iz'] = ('i', 'pure', lambda L, c, a: _f2i(u2f(a[0]), -(1 << 31), (1 << 31) - 1) & M32)
MODELS['__aeabi_f2uiz'] = ('i', 'pure', lambda L, c, a: _f2i(u2f(a[0]), 0, M32))
MODELS['__aeabi_f2lz'] = ('i', 'pure', lambda L, c, a: ('x', _f2i(u2f(a[0]), -(1 << 63), (1 << 63) - 1) & M64))
MODELS['__aeabi_f2ulz'] = ('i', 'pure', lambda L, c, a: ('x', _f2i(u2f(a[0]), 0, M64)))
MODELS['__aeabi_i2d'] = ('i', 'pure', lambda L, c, a: ('x', d2u(float(s32(a[0])))))
MODELS['__aeabi_ui2d'] = ('i', 'pure', lambda L, c, a: ('x', d2u(float(a[0]))))
MODELS['__aeabi_l2d'] = ('x', 'pure', lambda L, c, a: ('x', d2u(float(_s64(a[0])))))
MODELS['__aeabi_ul2d'] = ('x', 'pure', lambda L, c, a: ('x', d2u(float(a[0]))))
MODELS['__aeabi_i2f'] = ('i', 'pure', lambda L, c, a: f2u(float(s32(a[0]))))
MODELS['__aeabi_ui2f'] = ('i', 'pure', lambda L, c, a: f2u(float(a[0])))
MODELS['__aeabi_l2f'] = ('x', 'pure', lambda L, c, a: f2u(float(_s64(a[0]))))
MODELS['__aeabi_ul2f'] = ('x', 'pure', lambda L, c, a: f2u(float(a[0])))
MODELS['__aeabi_f2d'] = ('i', 'pure', lambda L, c, a: ('x', d2u(u2f(a[0]))))
MODELS['__aeabi_d2f'] = ('x', 'pure', lambda L, c, a: f2u(u2d(a[0])))
# ---- libm (double arguments and result follow the float ABI of the file)
def _m1(f):
    def g(L, c, a):
        try: return ('d', float(f(a[0])))
        except (ValueError, OverflowError): return ('d', math.nan if not (a[0] == a[0] and f is math.exp) else math.inf)
    return g
def _m2(f):
    def g(L, c, a):
        try: return ('d', float(f(a[0], a[1])))
        except (ValueError, ZeroDivisionError): return ('d', math.nan)
        except OverflowError: return ('d', math.inf)
    return g
def _round(x): return math.floor(x + 0.5) if x >= 0 else -math.floor(-x + 0.5)
for _n, _f in (('sqrt', math.sqrt), ('sin', math.sin), ('cos', math.cos), ('tan', math.tan), ('asin', math.asin), ('acos', math.acos), ('atan', math.atan), ('exp', math.exp), ('log', math.log),
               ('log10', math.log10), ('log2', math.log2), ('floor', lambda x: float(math.floor(x)) if x == x and abs(x) != math.inf else x), ('ceil', lambda x: float(math.ceil(x)) if x == x and abs(x) != math.inf else x),
               ('fabs', math.fabs), ('round', lambda x: float(_round(x)) if x == x and abs(x) != math.inf else x), ('trunc', lambda x: float(math.trunc(x)) if x == x and abs(x) != math.inf else x),
               ('sinh', math.sinh), ('cosh', math.cosh), ('tanh', math.tanh)):
    MODELS[_n] = ('d', 'pure', _m1(_f))
    MODELS[_n + 'f'] = ('f', 'pure', (lambda g: lambda L, c, a: ('f', g(L, c, a)[1]))(_m1(_f)))
for _n, _f in (('pow', math.pow), ('atan2', math.atan2), ('fmod', math.fmod), ('fmax', max), ('fmin', min), ('hypot', math.hypot)):
    MODELS[_n] = ('dd', 'pure', _m2(_f))
    MODELS[_n + 'f'] = ('ff', 'pure', (lambda g: lambda L, c, a: ('f', g(L, c, a)[1]))(_m2(_f)))
@model('sincos', 'dpp', 'mem')
def _m(L, c, a):
    try: sv, cv = math.sin(a[0]), math.cos(a[0])
    except ValueError: sv = cv = math.nan
    c.mem.wr(a[1], struct.pack('<d', sv)); c.mem.wr(a[2], struct.pack('<d', cv)); return None
@model('lround lrint', 'd')
def _m(L, c, a): return _f2i(float(_round(a[0])) if a[0] == a[0] and abs(a[0]) != math.inf else a[0], -(1 << 31), (1 << 31) - 1) & M32
# ---- small state of the C library
@model('__errno_location', '')
def _m(L, c, a): return L.static('errno', 4)
@model('strerror', 'i')
def _m(L, c, a): p = L.static('strerror', 32); c.mem.wr(p, ('error %d' % s32(a[0])).encode()[:30] + b'\0'); return p
@model('time', 'p', 'mem')
def _m(L, c, a):
    L.tick += 1; t = 1000 + L.tick
    if a[0]: c.mem.w32(a[0], t)
    return t
@model('gettimeofday', 'pp', 'mem')
def _m(L, c, a):
    L.tick += 1; t = L.tick
    if a[0]: c.mem.w32(a[0], 1000 + t // 4); c.mem.w32(a[0] + 4, (t % 4) * 250000)
    return 0
@model('clock_gettime', 'ip', 'mem')
def _m(L, c, a):
    L.tick += 1; t = L.tick
    if a[1]: c.mem.w32(a[1], 1000 + t // 4); c.mem.w32(a[1] + 4, (t % 4) * 250000000)
    return 0
@model('__cxa_guard_acquire', 'p', 'mem')
def _m(L, c, a): return 0 if c.mem.r8(a[0]) & 1 else 1
@model('__cxa_guard_release', 'p', 'mem')
def _m(L, c, a): c.mem.wr(a[0], b'\x01'); return None
NORETURN = set('exit _exit _Exit abort pthread_exit __stack_chk_fail __assert_fail __assert_perror_fail __cxa_throw __cxa_rethrow _Unwind_Resume __cxa_end_cleanup __cxa_bad_cast __cxa_bad_typeid '
               '__cxa_pure_virtual _ZSt9terminatev longjmp siglongjmp __longjmp_chk __fortify_fail __chk_fail __libc_fatal quick_exit _ZSt17__throw_bad_allocv _ZSt20__throw_length_errorPKc '
               '_ZSt20__throw_out_of_rangePKc _ZSt19__throw_logic_errorPKc _ZSt24__throw_out_of_range_fmtPKcz _ZSt16__throw_bad_castv _ZSt21__throw_runtime_errorPKc __cxa_throw_bad_array_new_length'.split())
# what a library function that is not modelled can return (a world never plans another value for it; [exec] values overrides)
RETVALS = {}
for _ns, _vs in (('access unlink close mkdir rmdir chdir stat fstat lstat remove rename chmod chown fclose fflush fseek nanosleep bind connect listen setsockopt getsockopt pipe kill tcgetattr tcsetattr '
                  'tcflush tcdrain fsync fdatasync ftruncate munmap msync mlock putenv setenv unsetenv symlink link sem_init sem_wait sem_post sem_destroy sem_trywait sem_timedwait settimeofday shutdown '
                  'cfsetispeed cfsetospeed closedir pthread_setcancelstate pthread_setcanceltype sigaction sigemptyset sigaddset sigprocmask', (0, -1)),
                 ('usleep sleep sync pthread_mutex_lock pthread_mutex_unlock pthread_mutex_init pthread_mutex_destroy pthread_detach pthread_attr_init pthread_attr_destroy pthread_attr_setdetachstate '
                  'pthread_attr_setstacksize pthread_cond_init pthread_cond_signal pthread_cond_broadcast pthread_cond_destroy pthread_cond_wait atexit __cxa_atexit __aeabi_atexit alarm', (0,)),
                 ('pthread_create pthread_join pthread_cancel pthread_kill pthread_mutex_trylock pthread_cond_timedwait', (0, 11)), ('open socket accept dup dup2 fileno creat epoll_create eventfd', (3, 4, 0, -1)),
                 ('feof ferror isatty', (0, 1)), ('system pclose', (0, -1, 256, 1)), ('fork vfork', (0, 100, -1)), ('select', (0, 1, -1)), ('waitpid wait', (100, -1)), ('lseek', (0, 16, -1)),
                 ('fopen fdopen popen opendir readdir getenv localtime gmtime tmpfile mmap freopen dlopen dlsym', ('ptr', 0)), ('getpid getppid pthread_self', (100,)), ('getuid geteuid', (0, 1000)),
                 ('rand random', (0, 1, 12345, 0x7fffffff)), ('write send sendto pwrite', ('n', -1, 0)), ('fputs', (1, -1))):
    for _x in _ns.split(): RETVALS[_x] = _vs
# input from the world: (buffer argument, size argument or (size, count) arguments)
READERS = dict(read=(1, 2), pread=(1, 2), recv=(1, 2), recvfrom=(1, 2), fread=(0, (1, 2)), fgets=(0, 1), __read_chk=(1, 2), __fgets_chk=(0, 2), __fread_chk=(0, (2, 3)), readlink=(1, 2), getcwd=(0, 1))
WRITERS = dict(write=(1, 2), send=(1, 2), sendto=(1, 2), pwrite=(1, 2))                        # recorded with the bytes they are given: (buffer argument, size argument)
# open(path, flags[, mode]) / openat(dir, path, flags[, mode]): (flags argument, mode argument). The callee reads the mode only when the
# flags ask for a file to be made - O_CREAT, or the bit of O_TMPFILE (the values of Linux on ARM, the machine the emulator runs). In a
# call without them the third word is whatever an earlier computation left in the register: no argument, and not compared (strict=True
# compares it). The count of argument words is known for both (the code of a C library linked into the original need not be asked).
OPENMODE = dict(open=(1, 2), openat=(2, 3))
# Argument words of system call wrappers whose code does not tell (the words go to the kernel in their registers: a C library linked
# into the original reads none of them, or the result register only) and that no other table has. ARGN: all of them are arguments.
# SOFTARGS: (words, of which the first k are always arguments) - a later word is an argument in some calls and a left-over in others
# (`ioctl(fd, TIOCEXCL)`, `fcntl(fd, F_GETFL)`): compared like a word of a call whose argument count is not known (class `arity`,
# never `differ`; `[exec] nargs` makes all of them arguments where every call of the project passes them).
ARGN = dict(creat=2, mq_send=4, mq_receive=4, mq_timedsend=5, mq_timedreceive=5)
SOFTARGS = dict(ioctl=(3, 2), fcntl=(3, 2))
O_CREAT = 0x40; O_TMPFILE_BIT = 0x400000
def open_needs_mode(flags): return bool(flags & (O_CREAT | O_TMPFILE_BIT))

# ---- libstdc++ strings with a shared, counted representation (GCC < 5 std::string, 32-bit) - an optional model (models = ["cow-string"])
def _rep(L, c, s):
    if isinstance(s, str): s = s.encode('latin1')
    r = L.alloc(12 + len(s) + 1, quiet=True); m = c.mem
    m.w32(r, len(s)); m.w32(r + 4, len(s)); m.w32(r + 8, 0); m.wr(r + 12, s + b'\0'); return r + 12
def _sget(c, obj):
    p = c.mem.r32(obj)
    if p < 12 or c.mem.region(p - 12) is None: return b''
    n = c.mem.r32(p - 12)
    return c.mem.rd(p, n) if 0 < n < (1 << 20) else b''
def _sset(L, c, obj, s): c.mem.w32(obj, _rep(L, c, s))
def _isrep(c, p): return HEAP0 + 12 <= p < c.heapr.hi
def _rel(c, p):
    if _isrep(c, p): c.mem.w32(p - 4, c.mem.r32(p - 4) - 1)
def _share(c, obj, p):
    c.mem.w32(obj, p)
    if _isrep(c, p): c.mem.w32(p - 4, c.mem.r32(p - 4) + 1)
def _bytes(c, a, n=None): return (c.mem.rd(a, n) if n else b'') if n is not None else _cs(c, a)
COW = {}
def cow(names, kinds):
    def deco(f):
        for n in names.split(): COW[n] = (kinds, 'str', f)
        return f
    return deco
NPOS = M32
@cow('_ZNSsC1Ev', 'p')
def _m(L, c, a): _sset(L, c, a[0], b''); return a[0]
@cow('_ZNSsC1EPKcRKSaIcE', 'pp')
def _m(L, c, a): _sset(L, c, a[0], _bytes(c, a[1])); return a[0]
@cow('_ZNSsC1EPKcjRKSaIcE _ZNSsC2EPKcjRKSaIcE', 'ppi')
def _m(L, c, a): _sset(L, c, a[0], _bytes(c, a[1], a[2])); return a[0]
@cow('_ZNSsC1ERKSs', 'pp')
def _m(L, c, a): _share(c, a[0], c.mem.r32(a[1])); return a[0]
@cow('_ZNSsC1ERKSsjj _ZNSsC2ERKSsjj', 'ppii')
def _m(L, c, a): s = _sget(c, a[1]); _sset(L, c, a[0], s[a[2]:a[2] + a[3]] if a[3] != NPOS else s[a[2]:]); return a[0]
@cow('_ZNSsD1Ev', 'p')
def _m(L, c, a): _rel(c, c.mem.r32(a[0])); return a[0]
@cow('_ZNSs4_Rep10_M_destroyERKSaIcE _ZNSs12_M_leak_hardEv _ZNSs7reserveEj', 'p')
def _m(L, c, a): return 0
@cow('_ZNSs6assignERKSs _ZNSsaSERKSs', 'pp')
def _m(L, c, a):
    old = c.mem.r32(a[0]); new = c.mem.r32(a[1])
    if old != new: _share(c, a[0], new); _rel(c, old)
    return a[0]
def _mut(f):
    def g(L, c, a): old = c.mem.r32(a[0]); _sset(L, c, a[0], f(c, a)); _rel(c, old); return a[0]
    return g
for _n, _k, _f in (('_ZNSs6assignEPKc _ZNSsaSEPKc', 'pp', lambda c, a: _bytes(c, a[1])), ('_ZNSs6assignEPKcj', 'ppi', lambda c, a: _bytes(c, a[1], a[2])),
                   ('_ZNSs6appendERKSs _ZNSspLERKSs', 'pp', lambda c, a: _sget(c, a[0]) + _sget(c, a[1])), ('_ZNSs6appendEPKc _ZNSspLEPKc', 'pp', lambda c, a: _sget(c, a[0]) + _bytes(c, a[1])),
                   ('_ZNSs6appendEPKcj', 'ppi', lambda c, a: _sget(c, a[0]) + _bytes(c, a[1], a[2])), ('_ZNSs9push_backEc _ZNSspLEc', 'pi', lambda c, a: _sget(c, a[0]) + bytes([a[1] & 0xff])),
                   ('_ZNSs7replaceEjjPKc', 'piip', lambda c, a: _sget(c, a[0])[:a[1]] + _bytes(c, a[3]) + _sget(c, a[0])[a[1] + a[2]:]),
                   ('_ZNSs7replaceEjjPKcj', 'piipi', lambda c, a: _sget(c, a[0])[:a[1]] + _bytes(c, a[3], a[4]) + _sget(c, a[0])[a[1] + a[2]:]),
                   ('_ZNSs5eraseEjj', 'pii', lambda c, a: _sget(c, a[0])[:a[1]] + (_sget(c, a[0])[a[1] + a[2]:] if a[2] != NPOS else b'')),
                   ('_ZNSs6insertEjPKc', 'pip', lambda c, a: _sget(c, a[0])[:a[1]] + _bytes(c, a[2]) + _sget(c, a[0])[a[1]:])):
    for _x in _n.split(): COW[_x] = (_k, 'str', _mut(_f))
@cow('_ZNKSs7compareEPKc', 'pp')
def _m(L, c, a): x = _sget(c, a[0]); y = _bytes(c, a[1]); L.cmp(x, y); return _sgn(x, y)
@cow('_ZNKSs7compareERKSs', 'pp')
def _m(L, c, a): x = _sget(c, a[0]); y = _sget(c, a[1]); L.cmp(x, y); return _sgn(x, y)
@cow('_ZNKSs4findEPKcjj', 'ppii')
def _m(L, c, a): return _sget(c, a[0]).find(_bytes(c, a[1], a[3]), a[2]) & M32
@cow('_ZNKSs4findEPKcj', 'ppi')
def _m(L, c, a): return _sget(c, a[0]).find(_bytes(c, a[1]), a[2]) & M32
@cow('_ZNKSs4findERKSsj', 'ppi')
def _m(L, c, a): return _sget(c, a[0]).find(_sget(c, a[1]), a[2]) & M32
@cow('_ZNKSs4findEcj', 'pii')
def _m(L, c, a): return _sget(c, a[0]).find(bytes([a[1] & 0xff]), a[2]) & M32
@cow('_ZNKSs5rfindEPKcjj', 'ppii')
def _m(L, c, a):
    s = _sget(c, a[0]); t = _bytes(c, a[1], a[3]); return s.rfind(t, 0, (a[2] + len(t)) if a[2] != NPOS else len(s)) & M32
@cow('_ZNKSs5rfindEcj', 'pii')
def _m(L, c, a):
    s = _sget(c, a[0]); return s.rfind(bytes([a[1] & 0xff]), 0, (a[2] + 1) if a[2] != NPOS else len(s)) & M32
@cow('_ZNKSs6substrEjj', 'ppii')
def _m(L, c, a): s = _sget(c, a[1]); _sset(L, c, a[0], s[a[2]:a[2] + a[3]] if a[3] != NPOS else s[a[2]:]); return a[0]
@cow('_ZStplIcSt11char_traitsIcESaIcEESbIT_T0_T1_ERKS6_S8_', 'ppp')
def _m(L, c, a): _sset(L, c, a[0], _sget(c, a[1]) + _sget(c, a[2])); return a[0]
@cow('_ZStplIcSt11char_traitsIcESaIcEESbIT_T0_T1_ERKS6_PKS3_', 'ppp')
def _m(L, c, a): _sset(L, c, a[0], _sget(c, a[1]) + _bytes(c, a[2])); return a[0]
@cow('_ZStplIcSt11char_traitsIcESaIcEESbIT_T0_T1_EPKS3_RKS6_', 'ppp')
def _m(L, c, a): _sset(L, c, a[0], _bytes(c, a[1]) + _sget(c, a[2])); return a[0]
OPTIONAL = {'cow-string': COW}

# ================================================================ prototypes of project sources
_SCAL = set('char short int long unsigned signed bool size_t ssize_t off_t uint8_t uint16_t uint32_t int8_t int16_t int32_t uintptr_t intptr_t u8 u16 u32 s8 s16 s32 BOOL BYTE WORD DWORD UINT INT ULONG LONG UCHAR USHORT enum wchar_t pid_t time_t'.split())
def _ckind(t):
    """C parameter / result type text -> kind: s (char pointer), S (const char pointer), A (pointer to char pointers), p pointer, P pointer to const, d double, f float, x 64-bit,
    w word, v void, ? other (a struct by value)."""
    t = re.sub(r'\b(register|volatile|restrict|__restrict|struct|union|static|extern|inline)\b', ' ', t).strip()
    if '*' in t or '[' in t or '(' in t:
        const = bool(re.search(r'\bconst\b', t.split('*')[0])); base = re.sub(r'\bconst\b', '', t.split('*')[0]).split()
        lv = t.count('*') + t.count('['); ch = base[:1] in (['char'], ['signed'], ['unsigned']) and 'char' in base
        if lv == 1 and ch: return 'S' if const else 's'
        if lv == 2 and ch: return 'A'                                                           # an array of strings (argv)
        return 'P' if const else 'p'
    ws = [w for w in re.sub(r'\bconst\b', '', t).split()]
    if not ws or ws == ['void']: return 'v'
    if 'double' in ws: return 'd'
    if 'float' in ws: return 'f'
    if ws.count('long') >= 2 or any(w in ('int64_t', 'uint64_t', 'u64', 's64', 'off64_t', 'loff_t', '__int64') for w in ws): return 'x'
    if all(w in _SCAL or re.fullmatch(r'u?int(_least|_fast)?\d+_t', w) for w in ws) or ws[0] == 'enum': return 'w'
    return '?'
_PROTO = re.compile(r'^[ \t]*((?:[A-Za-z_][\w]*[ \t\*]+)+?\**)[ \t]*([A-Za-z_]\w*)[ \t]*\(([^;{}()]*(?:\([^()]*\)[^;{}()]*)*)\)[ \t\n]*(?:;|\{|__attribute__)', re.M)
def parse_protos(text):
    """C source / header text -> {name: (result kind, [parameter kinds], variadic)}; a name declared in two ways is left out."""
    text = re.sub(r'/\*.*?\*/', ' ', text, flags=re.S); text = re.sub(r'//[^\n]*', '', text); text = re.sub(r'^[ \t]*#[^\n]*(?:\\\n[^\n]*)*', '', text, flags=re.M)
    out = {}; bad = set()
    for m in _PROTO.finditer(text):
        rt, nm, ps = m.group(1), m.group(2), m.group(3).strip()
        if nm in ('if', 'while', 'for', 'switch', 'return', 'sizeof', 'defined') or re.search(r'\b(return|else|typedef|case|goto)\b', rt): continue
        ks = []; var = False
        if ps not in ('', 'void'):
            for p in re.split(r',(?![^()]*\))', ps):
                p = p.strip()
                if p == '...': var = True; continue
                if not re.search(r'[\*\[]', p) or True:
                    mm = re.match(r'(.*?)([A-Za-z_]\w*)?(\s*\[[^\]]*\])*\s*$', p, re.S)
                    ty = p
                    if mm and mm.group(2) and (mm.group(1).strip() and mm.group(2) not in _SCAL and mm.group(2) not in ('void', 'double', 'float')): ty = mm.group(1) + (mm.group(3) or '')
                ks.append(_ckind(ty))
        v = (_ckind(rt), ks, var)
        if nm in out and out[nm] != v: bad.add(nm)
        out[nm] = v
    for nm in bad: out.pop(nm, None)
    return out

# ---- functions that return bool
# The code of a caller may test only the low byte of a bool result (`tst r0, #255`) or the whole word (`cmp r0, #0`): both are the
# same program as long as the callee returns 0 or 1, and a world that answers such a call with -1 or 0x100 shows a difference no
# run of the program has. Which callees return bool is read from the sources (declarations and definitions with the result type
# `bool` / `_Bool`) and from the debug information of the original (a subprogram whose DW_AT_type is a boolean base type).
_BOOLDECL = re.compile(r'^[ \t]*((?:[A-Za-z_]\w*[ \t\*&]+)+?[\*&]*)[ \t]*((?:[A-Za-z_]\w*[ \t]*::[ \t]*)*[A-Za-z_]\w*)[ \t]*\(([^;{}()]*(?:\([^()]*\)[^;{}()]*)*)\)[ \t\n]*(?:const\b[ \t\n]*)?(?:;|\{|__attribute__|=[ \t]*0)', re.M)
_BOOLQUAL = frozenset('static inline virtual extern friend explicit const constexpr __inline__ __inline volatile'.split())
def bool_results(text, out=None):
    """C / C++ source or header text -> {name: {True | False, ...}}: for every function declared or defined there whether its result
    type is bool (`bool f(...)`, `bool Class::f(...)`; a member declared in its class counts under its bare name, a qualified name
    under both). A name with both True and False is declared in two ways (overloads, methods of two classes): not known to be bool."""
    text = re.sub(r'/\*.*?\*/', ' ', text, flags=re.S); text = re.sub(r'//[^\n]*', '', text); text = re.sub(r'^[ \t]*#[^\n]*(?:\\\n[^\n]*)*', '', text, flags=re.M)
    out = {} if out is None else out
    for m in _BOOLDECL.finditer(text):
        rt, nm = m.group(1), re.sub(r'\s+', '', m.group(2))
        if nm in ('if', 'while', 'for', 'switch', 'return', 'sizeof', 'defined') or re.search(r'\b(return|else|typedef|case|goto|new|delete|throw|operator)\b', rt): continue
        ws = [w for w in rt.replace('*', ' * ').replace('&', ' & ').split() if w not in _BOOLQUAL]
        b = ws in (['bool'], ['_Bool'])
        out.setdefault(nm, set()).add(b)
        if '::' in nm: out.setdefault(nm.rsplit('::', 1)[1], set()).add(b)
    return out

_DWBOOL = {}
def dwarf_bool_results(path, limit=64 << 20):
    """The functions of an ELF file whose result is a boolean by its debug information -> {linkage name or name}: subprograms whose
    DW_AT_type leads (through typedefs and qualifiers) to a base type of the encoding DW_ATE_boolean. Empty without debug information
    or without types in it (-g1), and for a .debug_info larger than limit bytes (read once per file)."""
    try: st = os.stat(path); key = (os.path.abspath(path), st.st_mtime_ns, st.st_size)
    except OSError: return frozenset()
    if key in _DWBOOL: return _DWBOOL[key]
    out = set()
    try:
        from elftools.elf.elffile import ELFFile
        with open(path, 'rb') as fh:
            e = ELFFile(fh); sec = e.get_section_by_name('.debug_info')
            if sec is not None and sec['sh_size'] <= limit:
                dw = e.get_dwarf_info(); isb = {}
                def boolean(d, n=0):
                    if d is None or n > 8: return False
                    if d.offset in isb: return isb[d.offset]
                    if d.tag == 'DW_TAG_base_type': r = d.attributes.get('DW_AT_encoding') is not None and d.attributes['DW_AT_encoding'].value == 2
                    elif d.tag in ('DW_TAG_typedef', 'DW_TAG_const_type', 'DW_TAG_volatile_type') and 'DW_AT_type' in d.attributes: r = boolean(d.get_DIE_from_attribute('DW_AT_type'), n + 1)
                    else: r = False
                    isb[d.offset] = r; return r
                def follow(d, attr, n=0):
                    """An attribute of a subprogram, or of the declaration / abstract instance it refers to."""
                    while d is not None and n < 6:
                        if attr in d.attributes: return d, d.attributes[attr]
                        k = next((k for k in ('DW_AT_specification', 'DW_AT_abstract_origin') if k in d.attributes), None)
                        d = d.get_DIE_from_attribute(k) if k else None; n += 1
                    return None, None
                def walk(d):
                    for c in d.iter_children():
                        if c.tag == 'DW_TAG_subprogram':
                            td, ta = follow(c, 'DW_AT_type')
                            if ta is None or not boolean(td.get_DIE_from_attribute('DW_AT_type')): continue
                            for k in ('DW_AT_linkage_name', 'DW_AT_MIPS_linkage_name', 'DW_AT_name'):
                                nd, na = follow(c, k)
                                if na is not None: out.add(na.value.decode(errors='replace') if isinstance(na.value, bytes) else str(na.value)); break
                        elif c.tag in ('DW_TAG_namespace', 'DW_TAG_class_type', 'DW_TAG_structure_type') and c.has_children: walk(c)
                for cu in dw.iter_CUs(): walk(cu.get_top_DIE())
    except Exception: pass
    _DWBOOL[key] = frozenset(out); return _DWBOOL[key]

BOOLVALS = (0, 1)

# ================================================================ signatures
class Sig:
    """What is known of a call target. kinds: one per argument (w word, p / P pointer, s / S string pointer, x 64-bit, d double, f float)
    or None; n: argument words r0-r3 + stack when only the count is known; fmt: word index of a printf format (the arguments after
    it follow the conversions); mask: which of r0-r3 the code of the callee reads (None: all of the n); vmask: which of d0-d7 it
    reads; ret: v nothing, w word, x two words, d double, f float, p pointer, s string pointer, m... r0 and maybe more (see Sigs._ret),
    None not known; src: where from; sret: None, or - for a function that returns a class object through the address in its first
    argument word - what it writes there as [(offset, kind)] (kind: str a std::string of the counted representation, w word, h half
    word, b byte, d double; an empty list when its code does not tell)."""
    __slots__ = ('kinds', 'n', 'fmt', 'scan', 'mask', 'vmask', 'ret', 'src', 'var', 'lo', 'hi', 'sret', 'soft')
    def __init__(self, src, kinds=None, n=None, fmt=None, scan=False, mask=None, vmask=0, ret=None, var=False, lo=0, hi=4, sret=None, soft=None):
        self.src = src; self.kinds = kinds; self.n = n; self.fmt = fmt; self.scan = scan; self.mask = mask; self.vmask = vmask; self.ret = ret; self.var = var; self.sret = sret
        self.soft = soft                                    # with n: the first `soft` words are arguments in every call, a later one may be a left-over (SOFTARGS)
        self.lo = lo; self.hi = hi                          # nothing known but the code of the callee: it reads at least lo and at most hi of r0-r3
    def __repr__(self): return 'Sig(%s kinds=%s n=%s fmt=%s mask=%s ret=%s)' % (self.src, self.kinds, self.n, self.fmt, self.mask, self.ret)

class Sigs:
    """Signatures by (canonical) name, decided once from the original and used for both builds."""
    def __init__(self, orig_path, hard, conf=None, protos=None):
        self.hard = hard; self.conf = conf or {}; self.protos = protos or {}; self.c = {}; self.L = None; self.path = orig_path
        self.nargs = dict(self.conf.get('nargs') or {}); self.format = dict(self.conf.get('format') or {})
        self.sretfn = None                                  # (set by execcmp: symbol of the original -> what the function writes through its result address)
        self.bools = {}; self._isbool = {}                  # (bools: {source name: {True | False}} of the declarations read - bool_results; set by execcmp)
    def isbool(self, name, raw=None):
        """Is a call target declared to return bool: by a declaration of the sources (its qualified name where the sources have
        one, else its bare name - a name declared in two ways is not), or by the debug information of the original?"""
        k = (name, raw)
        if k not in self._isbool:
            r = False; dw = dwarf_bool_results(self.path) if self.path else ()
            for sym in dict.fromkeys(x for x in (raw, name) if x):
                n = norm_name(sym)
                if sym in dw or n in dw: r = True; break
                if n.startswith('_Z'):
                    from .emu import src_names
                    sn = src_names(n); q = next((x for x in sn[::-1] if x in self.bools), None)      # (the qualified name first)
                    if q is not None: r = self.bools[q] == {True}; break
                    if sn and sn[0] in dw: r = True; break
                elif n in self.bools: r = self.bools[n] == {True}; break
            self._isbool[k] = r
        return self._isbool[k]
    def proto(self, sym):
        """The prototype read from the project sources for a symbol: by its name, a free C++ function by its source name. A member
        function (`_ZN...`) has none: the declaration in its class does not show the object it is called on."""
        if sym in self.protos: return self.protos[sym]
        n = norm_name(sym)
        if n in self.protos: return self.protos[n]
        if sym.startswith('_Z') and not sym.startswith('_ZN') and not clone_of(sym): return self.protos.get(_src(sym))
        return None
    def lint(self):
        if self.L is None:
            from . import fcmp, lint
            try: self.L = fcmp.load(self.path)
            except Exception: self.L = False
        return self.L
    def of(self, name, raw=None):
        s = self.c.get(name)
        if s is None: s = self.c[name] = self._of(name, raw or name)
        return s
    def _of(self, name, raw):
        from . import lint
        if name in self.nargs: return Sig('configuration', n=int(self.nargs[name]), fmt=self.format.get(name))
        if name in self.format: return Sig('configuration', fmt=int(self.format[name]), var=True)
        p = self.proto(raw) or self.protos.get(name)
        if p is not None and '?' not in p[1]:
            ks = list(p[1]); fmt = None
            if p[2]:
                w = _nwords(ks, self.hard); fmt = (w - 1) if (ks and ks[-1] in 'sS') else None
                if fmt is None: return Sig('prototype', kinds=ks, ret=p[0], var=True)
                return Sig('prototype', fmt=fmt, ret=p[0], var=True)
            return Sig('prototype', kinds=ks, ret=p[0])
        md = MODELS.get(name)
        if md is not None and md[0] != '*': return Sig('model', kinds=['p' if k == 'p' else 'w' if k == 'i' else k for k in md[0]])
        if name in OPENMODE: return Sig('table', n=OPENMODE[name][1] + 1, ret='w')
        if name in ARGN: return Sig('table', n=ARGN[name], ret='w')
        if name in SOFTARGS: return Sig('table', n=SOFTARGS[name][0], ret='w', soft=SOFTARGS[name][1])
        if name in SRET_STR or name.startswith(_STRPLUS):   # a libstdc++ function that returns a std::string: the address of the result comes first
            mk = _mkinds(name, self.hard)
            if mk is not None: return Sig('table', kinds=['p'] + mk[0], ret='p', sret=[(0, 'str')])
        cb = lint.cbase(name); n = lint.ARGWORDS.get(cb, lint.ARGWORDS2.get(cb))
        ret = 'v' if cb in lint.VOIDFN else ('d' if cb in lint.FPRET else None)
        if n is not None: return Sig('table', n=n, ret=ret or 'w')
        if cb in lint.VARFMT: return Sig('format', fmt=lint.VARFMT[cb], scan=cb in lint.SCANF, var=True, ret='w')
        L = self.lint(); w = None; mk = _mkinds(raw, self.hard) if (raw.startswith('_Z') and '.' not in raw) else None      # (a clone may have dropped arguments: its name does not tell)
        if L:
            try: w = lint._argwords(L, raw) or (lint._argwords(L, name) if name != raw else None)
            except Exception: w = None
        ret = self._ret(L, raw) if L else None
        if w is not None:
            if w[1]: return Sig('code', fmt=4 - w[1], var=True, ret=ret)                    # a variable argument list: the last named argument is the format
            if mk is not None and not mk[1]:
                nm_ = _nwords(mk[0], self.hard)
                if nm_ >= w[0] and (w[3] != w[0] or nm_ == w[0] or w[0] >= 4): return Sig('name', kinds=mk[0], ret=ret, vmask=w[2])
                if w[0] == nm_ + 1:                                                                                     # the code reads one word more than the name tells: a class result - its address comes first
                    lay = None
                    if self.sretfn is not None:
                        try: lay = self.sretfn(raw)
                        except Exception: lay = None
                    return Sig('name', kinds=['p'] + mk[0], ret=ret, vmask=w[2], sret=lay or [])
            if w[3] == w[0]: return Sig('code', n=w[0], mask=lint._argmask(L, raw if lint._argwords(L, raw) else name), vmask=w[2], ret=ret)
            if mk is None: return Sig('code?', lo=min(w[0], 4), hi=min(w[3], 4), vmask=w[2], ret=ret)                   # the code hands registers on to a call of which nothing is known
        if mk is not None:
            if mk[1]:
                ks = mk[0]; return Sig('name', fmt=_nwords(ks, self.hard) - 1, var=True, ret=ret) if (ks and ks[-1] in 'sS') else Sig('name', kinds=ks, var=True, ret=ret)
            return Sig('name', kinds=mk[0], ret=ret)
        return Sig('unknown', ret=ret)
    def _ret(self, L, raw):
        """What a function of the original may return, read off its code like lint does: 'v' nothing, else 'm' + '1' (it also sets r1) +
        'd' (it also sets d0, hard float) - a stub then puts the planned value in each of them."""
        from . import lint
        try:
            sis = lint._fbodies(L, raw, True) or lint._fbodies(L, raw)
            if not sis: return None
            rk = {}
            for si in list(sis)[:4]:
                for k, v in lint.raw_facts(L, si, L).rk.items(): rk.setdefault(k, set()).update(v)
            st = lambda reg: 'set' in rk.get(reg, ())
            if lint._novalue(L, raw, 'r0') and not st('r0') and not (self.hard and st('d0')): return 'v'
            return 'm' + ('1' if st('r1') else '') + ('d' if (self.hard and st('d0')) else '')      # r0, and the registers its code sets besides: a temporary left there, or a wide / floating-point result
        except Exception: pass
        return None

# libstdc++ functions (strings of the counted representation, GCC before 5) that return a std::string by value
SRET_STR = set('_ZNKSs6substrEjj _ZNKSt15basic_stringbufIcSt11char_traitsIcESaIcEE3strEv _ZNKSt19basic_ostringstreamIcSt11char_traitsIcESaIcEE3strEv '
               '_ZNKSt18basic_stringstreamIcSt11char_traitsIcESaIcEE3strEv _ZNKSt19basic_istringstreamIcSt11char_traitsIcESaIcEE3strEv'.split())
_STRPLUS = '_ZStplIcSt11char_traitsIcESaIcEESbIT_T0_T1_E'   # operator+ of std::string
def _src(sym):
    from .emu import src_names
    s = src_names(sym); return s[0] if s else sym
def _mkinds(name, hard):
    """Argument kinds of a C++ function by its mangled name -> ([kinds], variadic) or None (lint's reader of mangled names)."""
    from . import lint
    try:
        m = lint._Mg(name, hard); member, tmpl, kind = m.name(); ks = ['p'] if member else []
        if tmpl and kind is None and m.type() == 'cls': ks.append('p')
        var = False; t = m.t
        while m.i < len(t):
            j = m.i; c = m.type(); seg = t[j:m.i]
            if c == 'z': var = True; break
            if c == 'v': continue
            if c == 'w': ks.append('S' if seg == 'PKc' else 's' if seg == 'Pc' else 'P' if seg[:2] == 'PK' or seg[:2] == 'RK' else 'p' if seg[:1] in 'PRA' else 'w')
            elif c == 'cls': ks.append('c')
            else: ks.append(c)
        return ks, var
    except (IndexError, ValueError): return None
def _nwords(kinds, hard):
    w = 0
    for k in kinds:
        if k == 'x' or (k == 'd' and not hard): w += (w & 1) + 2
        elif k in 'df' and hard: pass
        else: w += 1
    return w

def fetch(cpu, kinds, hard, var=False):
    """The arguments of a call by the procedure call standard -> [(kind, value)]: core words r0-r3 then the stack (a 64-bit value in an
    even pair), VFP registers for double / float when the file passes them there and the function is not variadic."""
    r = cpu.r; sp = r[13]; w = 0; free = 0xffff; out = []; mem = cpu.mem
    def word(i): return r[i] if i < 4 else mem.r32(sp + 4 * (i - 4))
    for k in kinds:
        if k in 'df' and hard and not var:
            if k == 'f':
                i = next((i for i in range(16) if free >> i & 1), None)
                if i is None: out.append((k, u2f(word(max(w, 4))))); w = max(w, 4) + 1; continue
                free &= ~(1 << i); out.append((k, u2f(cpu.s[i])))
            else:
                i = next((i for i in range(0, 16, 2) if (free >> i & 3) == 3), None)
                if i is None: w = max(w, 4); w += w & 1; out.append((k, u2d(word(w) | word(w + 1) << 32))); w += 2; free = 0; continue
                free &= ~(3 << i); out.append((k, u2d(cpu.s[i] | cpu.s[i + 1] << 32)))
        elif k == 'x' or k == 'd':
            w += w & 1; v = word(w) | (word(w + 1) << 32); w += 2
            out.append((k, u2d(v) if k == 'd' else v))
        elif k == 'f': out.append((k, u2f(word(w)))); w += 1
        else: out.append((k, word(w))); w += 1
    return out

# ================================================================ the hook
VALS = (0, 1, -1, 2, 3, 4, 5, 8, 16, 24, 64, 80, 256, 0x1000, 10, 7, 'ptr', -2, 0x7fffffff, 100)
RESD = (0.0, 1.0, -1.0, 2.0, 0.5, 100.0, 255.0, 256.0, -128.0, 1000.0, 65535.0, 1e9)       # doubles for the members of a class result
FILLS = (None, ('i', 1), ('i', 0), ('i', -1), ('i', 0x101), ('i', 5), ('s', b'1'), ('s', b'abc'), ('s', b'ON'), ('s', b''), ('d', 1.0), ('d', 0.0), ('d', -1.5), ('d', 300.0))

def hval(*k):
    import hashlib
    return int.from_bytes(hashlib.md5(repr(k).encode()).digest()[:4], 'little')

class Lib:
    """Answers the calls of one run and records what could be observed. One per (build, run)."""
    def __init__(self, cpu, sigs, world, conf=None, strict=False, rets=None, models=()):
        self.c = cpu; self.sigs = sigs; self.w = world; self.conf = conf or {}; self.strict = strict; self.N = Norm(cpu)
        self.ev = []; self.occ = {}; self.seen = []; self.cmps = []; self.tick = 0; self.statics = {}; self.keep = 0; self.mark = len(cpu.mem.j)
        self.nomode = []                                    # the mode words left out of open() calls that make no file, in the order of the calls (see OPENMODE)
        self.stopcall = None                                # (class, call event) of the modelled call - or the call through a pointer - a fault ended the run in, when that call is no event yet
        self.rets0 = rets or {}; self.rets = famtable(rets); self.models = dict(MODELS)
        for m in models: self.models.update(OPTIONAL[m])
        self.values = famtable(self.conf.get('values')); self.strings = famtable(self.conf.get('strings')); self.allocs = famtable(self.conf.get('alloc'))
        self.noret = NORETURN | famset(self.conf.get('noreturn')); self.nofill = famset(self.conf.get('nofill'))
        self.pure = famset(self.conf.get('pure')); self.dump = self.conf.get('dump') or {}; self.stubs = famset(self.conf.get('stub'))
        self.maxev = int(self.conf.get('events') or 4000); self.hard = cpu.img.hard; self.quiet = False; self.fills = False
        self.resfix = {}; self.resw = {}; self.reswant = None
        self.boolret = self.conf.get('bool_returns', True) is not False; self.boolseen = set()       # (a callee declared to return bool is answered with 0 / 1: the names so answered)
        self.focc = {}; self.stopat = {}; self.cmpw = []; self.ints = (0, 1, 2, 3, -1); self.wordpool = ('',)       # (ints / words: what the world draws members of a class result from - set by the runner)
        for t in self.conf.get('stop_at') or ():           # NAME[:N] - the run ends, as if the function returned there, at the N-th call of NAME (default the first)
            nm, _, n = str(t).partition(':'); self.stopat[family(nm)] = int(n) if n else 1
    # ---- helpers of the models
    def words(self, n):
        c = self.c; sp = c.r[13]
        return [c.r[i] if i < 4 else c.mem.r32(sp + 4 * (i - 4)) for i in range(n)]
    def cmp(self, x, y, ax=None, ay=None, whole=False):
        """A comparison of two byte strings (at the addresses ax, ay) a model made: its two sides become words of later worlds; when
        one side is constant data of the file and the other lies in a block of the world (an argument block, a global object), a later
        world may hold that constant at that place (whole: with its terminating NUL)."""
        if len(self.cmps) < 400: self.cmps.append((x[:48], y[:48]))
        if ax is None or len(self.cmpw) >= 200: return
        for aw, ac, data in ((ax, ay, y), (ay, ax, x)):
            if not data or len(data) > 64 or not self.const(ac): continue
            loc = self.place(aw)
            if loc is not None: self.cmpw.append((loc, bytes(data) + (b'\0' if whole else b'')))
    def const(self, a):
        sec = self.c.img.sec_at(a & M32)
        return sec is not None and not sec[2] & 1
    def place(self, a):
        """An address inside a block the world fills -> ('in', block name, offset) for a block argument, ('obj', symbol, offset) for a
        writable object of the file with a name; None for everything else (the stack, the heap, strings of the world, constants)."""
        c = self.c; a &= M32
        if INBUF0 <= a < c.inr.hi:
            for nme, lo, n in c.inbufs:
                if lo <= a < lo + n: return ('in', nme, a - lo) if re.fullmatch(r'arg\d+|p:.*|ret\..*', nme) else None
            return None
        img = c.img
        if img.lo <= a < img.end:
            sec = img.sec_at(a)
            if sec is None:
                for nme, lo in img.extdata.items():
                    if lo <= a < lo + img.xsize(nme): return ('obj', nme, a - lo)
                return None
            if not sec[2] & 1: return None
            o = img.obj_at(a)
            if o is not None: return ('obj', re.sub(r'\.\d+$', '', o[0]), a - o[1])
        return None
    def big(self, n):
        if n > 0x400000: raise Stop('fault', 'a library call with the size 0x%x' % n)
    def out(self, stream, text, named=None): self.event(('out', stream, self.N.ctext(text) if named is None else named, text))
    def static(self, name, n):
        a = self.statics.get(name)
        if a is None: a = self.statics[name] = self.c.inbuf('lib.' + name, bytes(n))
        return a
    def alloc(self, n, zero=False, quiet=False):
        if n > max(0x1000000, self.c.heapr.hi - self.c.heapr.lo): return 0     # (a request no heap of this size could hold fails as malloc fails; one that only finds the heap used up cuts the run)
        p = self.c.malloc(n, zero)
        if not p: raise Stop('limit', 'the heap (%d bytes) is used up: --heap' % (self.c.heapr.hi - self.c.heapr.lo))
        return p
    # ---- events
    def flush(self):
        """The memory the run changed since the last event becomes an event of its own (addresses in order: when between two calls
        each store happens is not seen by anybody)."""
        c = self.c; ch = c.mem.changed(self.mark); self.mark = len(c.mem.j)
        if not ch: return
        N = self.N; items = []; at = []; ads = sorted(ch); i = 0; c_ = self.c      # at: the address of each item (execcmp.ev_cmp - the same store named in two ways)
        while i < len(ads):
            a = ads[i]; j = i
            while j + 1 < len(ads) and ads[j + 1] == ads[j] + 4: j += 1
            an = N.nv(a); run = ads[i:j + 1]; i = j + 1
            if isinstance(an, int) or an in ('heap?', 'in?') or an[:4] == 'lib.': continue
            if len(run) > 1:                                # a run of changed words: text built in a buffer is one item, a large block is one item by its digest
                bs = b''.join(ch[x][1] for x in run); t = bs.split(b'\0')[0]
                if len(t) >= 5 and _printable(t) and not any(bs[len(t):]): items.append((an,) + N.q('text', t.decode('latin1'))); at.append(a); continue
                if len(run) > 64:
                    import hashlib
                    items.append((an, 'block of %d words %s' % (len(run), hashlib.sha1(bs).hexdigest()[:16]), None)); at.append(a); continue
            for x in run:
                now = ch[x][1]; ax = an if x == a else N.nv(x); at.append(x)
                if len(now) == 4: v = struct.unpack('<I', now)[0]; items.append((ax, N.nv(v), v if v != c_.J else None))
                else: items.append((ax, 'bytes:' + now.hex(), None))
        if items:
            order = sorted(range(len(items)), key=lambda k: str(items[k][0]))
            self.ev.append(('mem', tuple(items[k] for k in order), tuple(at[k] for k in order)))
    def event(self, e):
        if self.quiet: return
        self.flush(); self.ev.append(e)
        if len(self.ev) > self.maxev: raise Stop('limit', 'more than %d events' % self.maxev)
    def item(self, kind, v):
        """One argument as (normalised, raw)."""
        if kind in ('d', 'f'): return (repr(v), None)
        if kind == 'x': return (v if v < 0x1000 else '0x%x' % v, v)
        if kind in 'sS':
            t = self.N.text(v); n = self.N.nv(v)
            if isinstance(n, str) and n[:1] == '"': return (n, v)
            if t is None: return (0, v)
            ct = self.N.ctext(t)
            return ('%s"%s"' % (n, ct), '%s"%s"' % (n, t) if ct != t else v)
        if v & M32 == self.c.J: return ('undef', None)     # (no raw value: junk is junk whatever its pattern)
        n, rt = self.N.ptr(v)
        return (n, rt if rt is not None else v & M32)

    def __call__(self, cpu, raw, addr):
        c = self.c; r = c.r; lr = r[14]
        if raw is None:
            if addr < 0x1000 or not (c.f0 <= (lr & ~1) < c.fend or any(lo <= (lr & ~1) < hi for lo, hi in c.ranges)):      # (also a call through a null pointer)
                self.stopcall = ('jump', ('call', 'indirect', ((self.N.nv(addr), addr & M32),), False, ())); raise Stop('fault', 'jump to 0x%x' % addr)
            name = 'indirect'; raw = name
        else: name = canon(raw)
        k = self.occ.get(name, 0); self.occ[name] = k + 1; key = '%s#%d' % (name, k)
        self.keep = 0; res = None; done = False; void = False
        fam = family(name); ov = self.rets.get(name)
        if ov is None and fam != name: ov = self.rets.get(fam)
        if self.stopat:
            kf = self.focc[fam] = self.focc.get(fam, 0) + 1
            if self.stopat.get(fam) == kf:                  # the call is seen, then the run ends as if the function returned there
                sg = self.sigs.of(name, raw); self.event(('call', name, tuple(self.args(sg, name)[0]), False, ())); raise Stop('exit', 'stop-at %s:%d' % (fam, kf))
        if name in self.noret or fam in self.noret:
            sg = self.sigs.of(name, raw); self.event(('call', name, tuple(self.args(sg, name)[0]), False, ())); raise Stop('exit', name)
        md = None if (ov is not None or name in self.stubs or fam in self.stubs) else self.models.get(name)
        if md is not None:
            kinds, cls, f = md
            a = [v for _, v in fetch(c, kinds.rstrip('*'), self.hard, False)] if kinds != '*' else None
            if cls == 'str' and self.resw and a and self.reswant is None:      # a string model handed a word a callee returned as a member of a class object: is it a string?
                for v in a[:3]:
                    rw = self.resw.get(v)
                    if rw is not None:
                        try: q = c.mem.r32(v)
                        except Stop: q = 0
                        if q < 12 or c.mem.region(q - 12) is None or c.mem.region(q) is None: self.reswant = rw
            if cls in ('rec',) or self.strict and cls != 'out':
                self.event(('call', name, tuple(self.item('d' if kd in 'df' else 'x' if kd == 'x' else 'p', v) for kd, v in zip(kinds, a or ())) if a is not None else tuple(self.args(self.sigs.of(name, raw), name)[0]), False, ()))
            try: res = f(self, c, a)
            except Stop as e:
                # a fault inside the model (a bad pointer, a size no block has): the call ends the run, so nothing behind it shows what
                # it was given - it is kept, with its arguments as values (a pointer by what it points into, not by the bytes there:
                # a destination holds whatever was there), for the comparison of two runs that both end in it (execcmp.sync_stops)
                if e.kind == 'fault' and a is not None and not (cls in ('rec',) or self.strict and cls != 'out'):
                    self.stopcall = (cls, ('call', family(name), tuple((repr(v), None) if kd in 'df' else ((v if v < 0x1000 else '0x%x' % v, v) if kd == 'x' else (self.N.nv(v), v & M32)) for kd, v in zip(kinds, a)), False, ()))
                raise
            done = True; void = res is None
        else:
            sg = self.sigs.of(name, raw)
            items, vals, open_ = self.args(sg, name, addr if name == 'indirect' else None)
            self.seen.append(key)
            if not ((name in self.pure or fam in self.pure) and not self.strict): self.event(('call', name, tuple(items), open_, clone_of(raw)))
            else: self.flush()
            if ov is not None:                              # (an answer given for the base function gets the arguments as the base function takes them)
                res = ov(self, c, vals if (name in self.rets0 or raw in self.rets0) else base_args(name, vals)) if callable(ov) else ov
                if isinstance(res, (list, tuple)) and not (res and res[0] in ('d', 'f', 'x')): res = res[hval(self.w.get('seed', 0), name, k) % len(res)] if res else 0
            else: res = self.stub(name, sg, vals, key, k)
            void = res is None
            self.mark = len(c.mem.j)                        # (what the world wrote for the callee - an output argument, a returned buffer - is no store of the function)
        # the result, and everything a callee may clobber
        J = c.J; keep = self.keep
        if isinstance(res, tuple):
            kd = res[0]; v = res[1]
            if kd == 'x': r[0] = v & M32; r[1] = (v >> 32) & M32; keep |= 3
            elif kd == 'm':
                r[0] = v & M32; keep |= 1
                if '1' in res[2]: r[1] = (v >> 32) & M32; keep |= 2
                if 'd' in res[2]: c.dset(0, float(v)); keep |= 0x300
            elif kd == 'd':
                if self.hard: c.dset(0, v); keep |= 0x300
                else: q = d2u(v); r[0] = q & M32; r[1] = q >> 32; keep |= 3
            elif kd == 'f':
                if self.hard: c.s[0] = f2u(v); keep |= 0x100
                else: r[0] = f2u(v); keep |= 1
        elif res is not None: r[0] = res & M32; keep |= 1
        for q in (0, 1, 2, 3, 12):
            if not keep >> q & 1: r[q] = J
        s_ = c.s
        for q in range(16):
            if not keep >> (8 + q) & 1: s_[q] = J
        c.N = c.Z = c.C = c.V = (J >> 4) & 1
        r[14] = J                                           # (the emulator took the return address before the hook ran)

    def args(self, sg, name, target=None):
        """Arguments of a call for its event -> ([(normalised, raw)], [values], open)."""
        c = self.c; r = c.r; N = self.N; items = []; vals = []; open_ = False
        if target is not None: items.append((N.nv(target), target))
        if sg.fmt is not None:
            w = self.words(sg.fmt + 1); f = c.mem.cstr(w[sg.fmt], 4096)
            for v in w[:sg.fmt]: items.append(self.item('p', v))
            vals = list(w)
            if f is None: items.append((N.nv(w[sg.fmt]), w[sg.fmt]))
            elif sg.scan: items.append(('fmt"%s"' % f.decode('latin1'), None))
            else:
                try: items.append(N.q('text', *cfmt(c, f.decode('latin1'), Va(c, start=sg.fmt + 1), N)))
                except Stop: items.append(('fmt"%s"' % f.decode('latin1'), None))
        elif sg.kinds is not None:
            for kd, v in fetch(c, ['w' if k == 'c' else k for k in sg.kinds], self.hard, sg.var): items.append(self.item(kd, v)); vals.append(v)
        elif sg.n is not None:
            w = self.words(sg.n); vals = list(w)
            for i, v in enumerate(w):
                if sg.mask is not None and i < 4 and not sg.mask >> i & 1: items.append(('-', None))
                else: items.append(self.item('p', v))
            for d in range(8):
                if sg.vmask >> d & 1: items.append(('d%d=%r' % (d, c.dget(d)) if c.s[2 * d + 1] != c.J else 's%d=%r' % (2 * d, u2f(c.s[2 * d])), None))
            if sg.soft is not None and len(w) > sg.soft and not self.strict: open_ = sg.soft      # (the event says how many of its words are arguments for certain)
        else:                                               # nothing known: the registers written since the previous call; a format string among them tells the rest
            w = [r[0], r[1], r[2], r[3]]; n = 4
            while n > sg.lo and w[n - 1] == c.J: n -= 1
            n = min(n, max(sg.hi, sg.lo))
            fi = None
            for i in range(n):
                s = c.mem.cstr(w[i], 2048) if w[i] >= 0x1000 else None
                if s is not None and b'%' in s and _printable(s) and str(N.nv(w[i]))[:1] == '"' and _CONV.search(s.decode('latin1').replace('%%', '')): fi = i; break
            vals = w[:n]
            if fi is not None:
                for v in w[:fi]: items.append(self.item('p', v))
                try: items.append(N.q('text', *cfmt(c, c.mem.cstr(w[fi], 2048).decode('latin1'), Va(c, start=fi + 1), N)))
                except Stop: items.append(self.item('p', w[fi]))
            else:
                for v in w[:n]: items.append(self.item('p', v))
                open_ = n > sg.lo
        for ai, ln in self.dump.get(name, ()):               # bytes a caller-named pointer argument points to
            if ai < len(vals):
                try: items.append(('@%d=%s' % (ai, c.mem.rd(vals[ai] & M32, int(ln)).hex()), None))
                except Stop: items.append(('@%d=<bad pointer>' % ai, None))
        fam = family(name)
        if fam in READERS and sg.fmt is None:               # read(fd, buf, n), fgets(buf, n, f) ...: the buffer is written by the callee - what it held before (a stale part of the stack) is no argument
            b = READERS[fam][0]; q = b + (1 if target is not None else 0)       # (the same place in the fortified variants: what they take besides comes after the buffer)
            if b < len(vals) and q < len(items): items[q] = (N.nv(vals[b]), vals[b] & M32)
        om = OPENMODE.get(fam)                              # open(path, flags, <left-over>): the mode of a call that makes no file is no argument
        if om is not None and not self.strict and sg.fmt is None and om[1] < len(vals) and vals[om[0]] & M32 != c.J and not open_needs_mode(vals[om[0]]):
            q = om[1] + (1 if target is not None else 0)
            if q < len(items): self.nomode.append(items[q]); items[q] = ('-', None)
        if family(name) in WRITERS and len(vals) >= 3:
            b, n = WRITERS[family(name)]
            try: items.append(('bytes=%s' % c.mem.rd(vals[b], min(vals[n], 256)).hex(), None))
            except Stop: pass
        return items, vals, open_

    def stub(self, name, sg, vals, key, k):
        """A call that is not modelled: the value the world plans for it (default: the world's default), output arguments as planned."""
        c = self.c; w = self.w; seed = w.get('seed', 0); plan = w.get('plan') or {}
        rv, fl = plan.get(key, (None, None))
        fam = family(name); bv = base_args(name, vals)      # (a fortified variant is answered like its base function)
        ss = self.strings.get(name) or self.strings.get(fam)
        if ss:
            s = ss[(rv if isinstance(rv, int) else hval(seed, name, k)) % len(ss)]
            return c.inbuf('ret.' + name, s.encode('latin1') + bytes(64))
        if name in self.allocs or fam in self.allocs:
            i = self.allocs[name] if name in self.allocs else self.allocs[fam]; n = vals[i] if i < len(vals) else 64
            return 0 if rv == -1 else self.alloc(n if n < 0x100000 else 64)
        if sg.sret is not None and vals and name not in self.nofill and fam not in self.nofill: return self.result(name, sg, vals[0], key, rv, fl)
        if fam in READERS and len(bv) >= 2: return self.reader(fam, bv, key, k)
        if fam == 'poll' and len(bv) >= 2 and seed:
            cnt = 0
            for i in range(min(bv[1], 16)):
                ev = (0, 0, 1, 2, 8, 0x10, 3)[hval(seed, key, i, 'p') % 7]; c.mem.wr(bv[0] + 8 * i + 6, bytes([ev, 0])); cnt += ev != 0
            return ((cnt, cnt, cnt, 0, -1)[hval(seed, key, 'pr') % 5]) & M32
        if name == 'ioctl' and len(vals) >= 3: return self.ioctl(vals, key)
        vs = retvals(self.values, name)
        if not vs and self.boolret and sg.ret not in ('d', 'f', 'x', 'p', 's') and self.sigs.isbool(name):      # declared to return bool: true or false, never another word
            vs = BOOLVALS; self.boolseen.add(name)
        if rv is None or (vs and rv not in vs):
            pol = w.get('ret', 0)
            if vs: rv = pol if (pol != 'hash' and pol in vs) else vs[hval(seed, name, k) % len(vs)]       # (a function with a known range never returns another value)
            else: rv = VALS[hval(seed, name, k) % len(VALS)] if pol == 'hash' else pol
        if rv == 'n': rv = bv[WRITERS[fam][1]] if (fam in WRITERS and len(bv) > WRITERS[fam][1]) else 0       # as many bytes as it was given
        ret = sg.ret
        if ret in ('p', 's') and not vs:                    # a function declared to return a pointer: a valid one unless the plan says it fails (or, with random returns, one time in eight)
            pl = plan.get(key, (None, None))[0]
            rv = 0 if (pl in (0, -1) or (w.get('ret') == 'hash' and pl is None and hval(seed, name, k, 'null') % 8 == 0)) else 'ptr'
        if rv == 'ptr' or (ret in ('p', 's') and rv not in (0, None)):
            if ret == 's': rv = c.inbuf('ret.' + name, (b'name', b'1', b'abc', b'/tmp/x')[hval(seed, name, k, 's') % 4] + bytes(64))
            elif vs: rv = self.blob('ret.' + name)
            else:                                           # a function of the program that returns an object: the same one every time (a getter), large enough for members
                rv = self.statics.get('ret.' + name)
                if rv is None:
                    rv = self.statics['ret.' + name] = self.blob('ret.' + name, 1024)
                    if self.onblock is not None: self.onblock('ret.' + name)
        if fl is not None and name not in self.nofill and fam not in self.nofill and sg.fmt is None: self.fill(sg, vals, fl)
        if ret == 'v': return None
        if ret and ret[0] == 'm': return ('m', rv, ret)
        if ret == 'd': return ('d', float(rv))
        if ret == 'f': return ('f', float(rv))
        if ret == 'x': return ('x', rv & M64)
        return rv & M32
    def result(self, name, sg, a, key, rv, fl):
        """A call that returns a class object through the address a in its first argument word: the members its code is seen to
        write are filled from the world - a std::string with a string, numbers with the integers the function under test compares
        with - and the address is returned (the procedure call standard). Never past a stack guard or the frame of the caller.
        resfix: what earlier runs showed about a member the callee stores a word to ({(callee, offset): 'str' | 'ptr'}: the function
        under test used that word as the characters of a counted string / as a pointer)."""
        c = self.c; seed = self.w.get('seed', 0); salt = rv if isinstance(rv, int) else 0; a &= M32
        for off, kd in sg.sret:
            if kd == 'w':
                self.resw[a + off] = (name, off); kd = self.resfix.get((name, off), kd)      # (a word: a pointer or a string when an earlier run used it as one)
            n = {'str': 4, 'ptr': 4, 'w': 4, 'd': 8, 'h': 2, 'b': 1}[kd]
            if self.writable(a + off, n) != n: continue
            h = hval(seed, key, off, salt)
            if kd == 'ptr':
                b = self.statics.get('res.blob')
                if b is None: b = self.statics['res.blob'] = self.blob('res.blob', 1024)
                c.mem.w32(a + off, b)
            elif kd == 'str':
                t = b''
                if seed: t = fl[1] if (fl is not None and fl[0] == 's') else self.wordpool[h % len(self.wordpool)].encode('latin1', 'replace')
                c.mem.w32(a + off, _rep(self, c, t))
            elif kd == 'd': c.mem.wr(a + off, struct.pack('<d', float(RESD[h % len(RESD)]) if seed else 0.0))
            else: c.mem.wr(a + off, ((self.ints[h % len(self.ints)] if seed else 0) & ((1 << 8 * n) - 1)).to_bytes(n, 'little'))
        if sg.sret: self.fills = True
        return a
    def blob(self, name, n=256):
        """A block whose every word points to the block itself: whatever the caller reads through it is a valid pointer again."""
        c = self.c; a = c.inbuf(name, b'', n); c.mem.wr(a, struct.pack('<I', a) * (n // 4)); return a
    def writable(self, p, n):
        """How many of n bytes at p may be filled: inside one writable region, below the return area, up to a stack guard word."""
        c = self.c; g = c.mem.region(p)
        if g is None or g.ro: return 0
        n = min(n, g.hi - p)
        if g is c.stack:
            n = min(n, max(0, c.sp0 - p))
            if self.guard is not None:
                o = (p + 3) & ~3
                while o + 4 <= p + n:
                    if c.mem.r32(o) == self.guard: n = o - p; break
                    o += 4
        return max(n, 0)
    guard = None; onblock = None
    alien = ()                                              # [(low, high)] of the file of the other build of the comparison (set by the runner)
    def address(self, w):
        """Is the number w an address of the comparison: mapped in this run, or inside the file of the other build. What a callee is
        taken to write (a word that holds a pointer stays) has to come out the same in both builds for a word both hold as the same
        number - two characters of a text, a count: asked of the own file alone, a number that falls into one of the two files only (a .o
        against a linked file, two linked files of another size) was a pointer in one build and none in the other, and the builds
        went on with different memory."""
        if self.c.mem.region(w) is not None: return True
        for lo, hi in self.alien:
            if lo <= w < hi: return True
        return False
    def pointers(self, p, n):
        """Does one of the words in [p, p + n) hold an address (of this run or of the file of the other build - address)?"""
        c = self.c
        for o in range(p & ~3, p + n, 4):
            try: w = c.mem.r32(o)
            except Stop: return True
            if w >= 0x1000 and w != c.J and self.address(w): return True
        return False
    def fill(self, sg, vals, fl):
        c = self.c; kind, val = fl; self.fills = True
        ks = sg.kinds if (sg.kinds is not None and len(sg.kinds) == len(vals)) else None
        for i, v in enumerate(vals):
            if not isinstance(v, int) or v < 0x1000: continue
            if ks is not None and ks[i] not in 'ps': continue                                    # a prototype tells which pointers the callee may write through
            if kind == 'd': bs = struct.pack('<d', val)
            elif kind == 'i': bs = struct.pack('<i', val)
            else: bs = val + b'\0'
            if ks is not None and ks[i] == 's' and kind != 's': bs = (b'1' if val else b'') + b'\0'
            if ks is None and kind == 's': bs = bs[:4]
            nx = vals[i + 1] if i + 1 < len(vals) else None      # (buffer, length): the length that follows a pointer bounds what is written through it
            if isinstance(nx, int) and 0 < nx <= 4096: bs = bs[:nx]
            n = self.writable(v, len(bs))
            if n != len(bs) or self.pointers(v, n): continue                                     # (a word that holds a pointer stays: the callee is not known to write there)
            if kind == 's' and len(bs) in (3, 4) and self.address(int.from_bytes(bs.ljust(4, b'\0'), 'little')): continue    # text that reads as an address of either file
            c.mem.wr(v, bs)
    def reader(self, name, vals, key, k):
        c = self.c; seed = self.w.get('seed', 0); b, n = READERS[name]; plan = (self.w.get('plan') or {}).get(key, (None, None))
        buf = vals[b]; size = vals[n] if isinstance(n, int) else vals[n[0]] * vals[n[1]]
        if size > 0x100000: size = 0
        size = self.writable(buf, size)
        if name == 'fgets':
            txt = plan[1][1] if (plan[1] and plan[1][0] == 's') else (b'1\n', b'0\n', b'abc\n', b'', b'12 34\n')[hval(seed, key) % 5] if seed else b''
            txt = txt[:max(size - 1, 0)]
            if not txt: return 0
            c.mem.wr(buf, txt + b'\0'); return buf
        ch = hval(seed, key, 'n') % 4 if seed else 2
        m = plan[0] if isinstance(plan[0], int) else (size, 1, 0, -1)[ch]
        m = min(m, size) if m > 0 else m
        if m > 0:
            data = plan[1][1] if (plan[1] and plan[1][0] == 's') else bytes((0x30, 0x31, 0x32, 0x0a, 0, 1, 2, 3)[hval(seed, key, i) % 8] for i in range(min(m, 4096)))
            data = (data * (m // max(len(data), 1) + 1))[:m] if data else bytes(m)
            c.mem.wr(buf, data)
        if isinstance(n, tuple): return (m // max(vals[n[0]], 1)) & M32 if m > 0 else 0
        return m & M32
    def ioctl(self, vals, key):
        """ioctl(fd, request, arg): when the request number carries a direction and a size (the _IOR / _IOWR encoding) and the kernel
        writes, that many bytes at arg are filled from the world - words that hold a pointer stay, a stack guard is never crossed."""
        c = self.c; seed = self.w.get('seed', 0); req = vals[1]; arg = vals[2]; plan = (self.w.get('plan') or {}).get(key, (None, None))
        size = (req >> 16) & 0x3fff; rd = (req >> 30) & 2
        if seed and rd and size and arg >= 0x1000:
            n = self.writable(arg, size)
            for o in range(0, n - 3, 4):
                if not self.address(c.mem.r32(arg + o)): c.mem.w32(arg + o, hval(seed, key, o) % 4)
        rv = plan[0] if isinstance(plan[0], int) else ((0, 0, 0, -1)[hval(seed, key, 'r') % 4] if seed else 0)
        return rv & M32
