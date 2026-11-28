"""env - work out the build environment of an original ELF from the traces it carries.

`recoder env detect <ELF...>`      read-only inspection; every item is reported with a confidence and the evidence it rests on
`recoder env dockerfile <ELF>`     draft Dockerfile for a cross toolchain from the official Ubuntu archive (pinned where known)
`recoder env verify <target>`      compile one short CU with the configured toolchain and compare .comment / producer /
                                   attributes with the original

Confidence levels
    certain    read directly from the file (a recorded string, a header field, a section layout rule of GNU ld)
    inferred   deduced from indirect traces or from a built-in table; check before relying on it
    unknown    the file carries no usable trace

Sources used: .comment, DWARF (producer, name, comp_dir, language, DIE shapes), .ARM.attributes, ELF header and program
headers, .dynamic, symbol tables (STT_FILE order, mapping symbols, clone suffixes), version requirements, .rodata strings
(build timestamps, library version banners), .modinfo, and any bytes after the end of the ELF image.

Nothing here is project specific; the tables below hold public facts about compilers, distributions and libraries."""
import os, re, struct

CERTAIN, INFERRED, UNKNOWN = 'certain', 'inferred', 'unknown'
VERSION = 1

# ---------------------------------------------------------------- public knowledge tables
# GCC source-package revision -> (Ubuntu release, codename). Revisions that carry '~NN.NN' name their release themselves and need
# no entry. Entries are from the release pockets; "verified" marks the ones checked against a real installation.
UBUNTU_GCC = {
    '4.6.3-1ubuntu5': ('12.04', 'precise', False), '4.7.2-2ubuntu1': ('12.10', 'quantal', False), '4.7.3-1ubuntu1': ('13.04', 'raring', False),
    '4.8.1-10ubuntu8': ('13.10', 'saucy', False), '4.8.1-10ubuntu9': ('13.10', 'saucy', False),
    '4.8.2-19ubuntu1': ('14.04', 'trusty', True), '4.7.3-12ubuntu1': ('14.04', 'trusty', True),
    '4.9.1-16ubuntu6': ('14.10', 'utopic', False), '4.9.2-10ubuntu13': ('15.04', 'vivid', False), '5.2.1-22ubuntu2': ('15.10', 'wily', False),
    '5.3.1-14ubuntu2': ('16.04', 'xenial', True), '4.9.3-13ubuntu2': ('16.04', 'xenial', True),
    '7.3.0-16ubuntu3': ('18.04', 'bionic', False), '9.3.0-10ubuntu2': ('20.04', 'focal', False), '11.2.0-19ubuntu1': ('22.04', 'jammy', False),
}
UBUNTU_CODENAME = {'12.04': 'precise', '14.04': 'trusty', '16.04': 'xenial', '18.04': 'bionic', '20.04': 'focal', '22.04': 'jammy', '24.04': 'noble'}
UBUNTU_BINUTILS = {'precise': '2.22', 'trusty': '2.24', 'xenial': '2.26.1', 'bionic': '2.30', 'focal': '2.34', 'jammy': '2.38'}
# Cross-package version suffixes seen in real installations: (codename, gcc revision) -> cross package version.
UBUNTU_CROSS_PIN = {('xenial', '4.9.3-13ubuntu2'): '4.9.3-13ubuntu2cross1', ('xenial', '5.4.0-6ubuntu1~16.04.9'): '5.4.0-6ubuntu1~16.04.9cross1'}
UBUNTU_LIBC_CROSS_PIN = {('xenial', '2.23-0ubuntu3'): '2.23-0ubuntu3cross1'}
DEBIAN_GCC = {'4.6.3-14': 'wheezy', '4.7.2-5': 'wheezy', '4.9.2-10': 'jessie', '6.3.0-18': 'stretch', '8.3.0-6': 'buster', '10.2.1-6': 'bullseye', '12.2.0-14': 'bookworm'}
OLD_RELEASES = ('quantal', 'raring', 'saucy', 'utopic', 'vivid', 'wily')         # non-LTS releases live on old-releases.ubuntu.com

# Version banners of libraries that are commonly linked statically: (library, regex with the version in group 1).
LIB_SIGNATURES = (
    ('zlib', rb'(?:deflate|inflate) (\d+\.\d+(?:\.\d+){0,2}) Copyright 1995-\d{4} '),
    ('libpng', rb'libpng version (\d+\.\d+\.\d+[\w.]*)'),
    ('libjpeg', rb'(?<![\w.])(\d[a-z]?  \d\d-[A-Z][a-z]{2}-\d{4})\x00'),
    ('libjpeg-turbo', rb'libjpeg-turbo version (\d+\.\d+\.\d+)'),
    ('freetype', rb'FreeType[- ](\d+\.\d+(?:\.\d+)?)'),
    ('openssl', rb'OpenSSL (\d+\.\d+\.\d+[a-z]*) +\d+ [A-Z][a-z]{2} \d{4}'),
    ('sqlite', rb'(20\d\d-\d\d-\d\d \d\d:\d\d:\d\d [0-9a-f]{40})'),
    ('expat', rb'expat_(\d+\.\d+\.\d+)'),
    ('libcurl', rb'libcurl/(\d+\.\d+\.\d+)'),
    ('bzip2', rb'(\d\.\d\.\d+, \d+-[A-Z][a-z]+-\d{4})'),
    ('libxml2', rb'libxml2-(\d+\.\d+\.\d+)'),
    ('busybox', rb'BusyBox v(\d+\.\d+\.\d+)'),
    ('uClibc', rb'uClibc(?:-ng)? (\d+\.\d+\.\d+)'),
    ('glibc', rb'GNU C Library \(([^)]*)\) (?:stable|development) release version (\d+\.\d+(?:\.\d+)?)'),
)
# Source directory names that identify bundled third-party code in DW_AT_name / DW_AT_comp_dir.
THIRD_PARTY_DIR = re.compile(r'(?i)(?:^|[/\\])((?:lib)?(?:freetype|jpeg|png|z|zlib|tiff|ssl|openssl|crypto|curl|expat|xml2|sqlite\d?|bz2|bzip2|lzma|xz|ffi|usb|uv|event|protobuf|boost)(?:-turbo)?)[-_]?(\d+(?:\.\d+)+[\w.]*)?(?=[/\\]|$)')
# Build directories of distribution packages (Debian sbuild: /build/<package>-<6 random characters>/..., /build/buildd/...) and of the
# C library / compiler runtime: CUs from there are runtime objects, not project code.
RUNTIME_DIR = re.compile(r'^/build/(?:buildd/|[\w.+-]+-[A-Za-z0-9_]{6}/)|(?:^|/)(?:e?glibc|gcc|libgcc|newlib|uclibc|musl|binutils|cross-toolchain-base)[-/_]?\d|/sysdeps/|/libgcc/')
# Static-archive members that identify a system library (static links only).
ARCHIVE_MEMBERS = (('librt', re.compile(r'^(?:shm_open|shm_unlink|mq_\w+|timer_create|timer_settime|aio_\w+|librt-cancellation)\.o$')),
                   ('libpthread', re.compile(r'^pthread_create\.(?:c|o)$')),
                   ('libm', re.compile(r'^(?:[esk]_(?:sin|cos|tan|exp|log|pow|sqrt|atan2?|ceil|floor|fmod|rint)f?|w_(?:pow|exp|log|sqrt)f?)\.o$')),
                   ('libdl', re.compile(r'^(?:dlopen|dlsym|dlclose)\.o$')),
                   ('libstdc++', re.compile(r'^(?:eh_alloc|eh_throw|eh_personality|new_op|del_op|vterminate|ios_init)\.o$')),
                   ('libgomp', re.compile(r'^(?:parallel|team|loop)\.o$')))
MONTHS = 'Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec'
DATE_MACRO = re.compile((r'(?:%s) [ \d]\d \d{4}' % MONTHS).encode())               # __DATE__  "Mmm dd yyyy"
TIME_MACRO = re.compile(rb'(?<!\d)[0-2]\d:[0-5]\d:[0-5]\d(?!\d)')                   # __TIME__  "hh:mm:ss"
DATE_OTHER = re.compile(rb'(?<!\d)(?:19|20)\d\d[-/.][01]\d[-/.][0-3]\d(?!\d)')     # generated stamps such as 2021/05/07
DW_LANG = {0x1: 'C89', 0x2: 'C', 0x4: 'C++', 0xc: 'C99', 0x1a: 'C++11', 0x1d: 'C11', 0x21: 'C++14', 0x8001: 'assembler'}
OPT_GOALS = {1: 'speed (-O1)', 2: 'aggressive speed (-O2/-O3)', 3: 'size', 4: 'aggressive size (-Os)', 5: 'debugging', 6: 'aggressive debugging (-O0)'}
CPU_ARCH = {0: 'pre-v4', 1: 'v4', 2: 'v4T', 3: 'v5T', 4: 'v5TE', 5: 'v5TEJ', 6: 'v6', 7: 'v6KZ', 8: 'v6T2', 9: 'v6K', 10: 'v7', 11: 'v6-M', 12: 'v6S-M', 13: 'v7E-M', 14: 'v8'}
FP_ARCH = {0: None, 1: 'VFPv1', 2: 'VFPv2', 3: 'VFPv3', 4: 'VFPv3-D16', 5: 'VFPv4', 6: 'VFPv4-D16', 7: 'FP-ARMv8', 8: 'FPv5/FP-D16-ARMv8'}
# Options the compiler driver of a distribution adds by itself (they show up in DW_AT_producer although nobody typed them).
DISTRO_IMPLIED = {'Ubuntu': ('-fstack-protector-strong', '-fstack-protector', '-Wformat', '-Wformat-security')}
NOT_RECORDED = '-I -D -U -W* -w -o -c -L -l -M* and other options that do not affect code generation are never recorded'


# ---------------------------------------------------------------- result container
class Facts:
    """Ordered list of findings: key, value (JSON-able), confidence, evidence."""
    def __init__(self): self.items = []
    def add(self, key, value, conf, evidence):
        self.items.append(dict(key=key, value=value, confidence=conf if value is not None else UNKNOWN, evidence=evidence)); return value
    def get(self, key, default=None):
        for x in self.items:
            if x['key'] == key: return x['value']
        return default
    def conf(self, key):
        for x in self.items:
            if x['key'] == key: return x['confidence']
        return UNKNOWN


def _s(b):
    return b.decode('utf-8', 'replace') if isinstance(b, (bytes, bytearray)) else b


# ---------------------------------------------------------------- .comment
_GCC = re.compile(r'GCC: \((?P<vendor>.*)\) (?P<ver>\d+\.\d+(?:\.\d+)?)(?: (?P<date>\d{8}))?(?P<rest>.*)$')

def parse_comment(s):
    """One .comment string -> dict(raw, compiler, version, date, vendor, kind, distro, pkgver, release, codename, release_conf)."""
    d = dict(raw=s, compiler=None, version=None, date=None, vendor=None, kind='other', distro=None, pkgver=None, release=None, codename=None, release_conf=UNKNOWN)
    m = _GCC.match(s)
    if not m:
        if 'clang' in s: d['compiler'] = 'clang'
        return d
    d.update(compiler='gcc', version=m.group('ver'), date=m.group('date'), vendor=m.group('vendor'))
    v = m.group('vendor'); tok = v.split()
    if tok and tok[0].split('/')[0] in ('Ubuntu', 'Debian', 'Raspbian') and len(tok) >= 2:
        d['kind'] = 'distro'; d['distro'] = tok[0].split('/')[0]; d['pkgver'] = tok[-1]
        if '+rpi' in d['pkgver'] or d['distro'] == 'Raspbian': d['distro'] = 'Raspbian'
        if d['distro'] == 'Ubuntu':
            r = re.search(r'~(\d\d\.\d\d)', d['pkgver'])
            if r:
                d.update(release=r.group(1), codename=UBUNTU_CODENAME.get(r.group(1)), release_conf=CERTAIN)
            elif d['pkgver'] in UBUNTU_GCC:
                rel, code, ok = UBUNTU_GCC[d['pkgver']]; d.update(release=rel, codename=code, release_conf=INFERRED)
        else:
            base = re.sub(r'\+(rpi|deb)\w*', '', d['pkgver'])
            r = re.search(r'\+deb(\d+)', d['pkgver'])
            code = {'7': 'wheezy', '8': 'jessie', '9': 'stretch', '10': 'buster', '11': 'bullseye', '12': 'bookworm'}.get(r.group(1)) if r else DEBIAN_GCC.get(base)
            if code: d.update(codename=code, release_conf=CERTAIN if r else INFERRED)
    elif v in ('GNU', ''): d['kind'] = 'upstream'                    # plain FSF build (self-built, or an SDK that kept the default)
    else: d['kind'] = 'vendor'                                        # Linaro release, crosstool-NG, Buildroot, Sourcery, ...
    return d

def read_comments(e):
    sec = e.get_section_by_name('.comment')
    if sec is None: return []
    out = []
    for s in sec.data().split(b'\0'):
        s = _s(s).strip()
        if s and s not in out: out.append(s)
    return out


# ---------------------------------------------------------------- .ARM.attributes
ATTR_NAMES = {'TAG_' + n.upper(): 'Tag_' + n for n in (
    'CPU_raw_name', 'CPU_name', 'CPU_arch', 'CPU_arch_profile', 'ARM_ISA_use', 'THUMB_ISA_use', 'FP_arch', 'WMMX_arch', 'Advanced_SIMD_arch', 'PCS_config',
    'ABI_PCS_R9_use', 'ABI_PCS_RW_data', 'ABI_PCS_RO_data', 'ABI_PCS_GOT_use', 'ABI_PCS_wchar_t', 'ABI_FP_rounding', 'ABI_FP_denormal', 'ABI_FP_exceptions',
    'ABI_FP_user_exceptions', 'ABI_FP_number_model', 'ABI_align_needed', 'ABI_align_preserved', 'ABI_enum_size', 'ABI_HardFP_use', 'ABI_VFP_args',
    'ABI_WMMX_args', 'ABI_optimization_goals', 'ABI_FP_optimization_goals', 'compatibility', 'CPU_unaligned_access', 'FP_HP_extension', 'ABI_FP_16bit_format',
    'MPextension_use', 'DIV_use', 'T2EE_use', 'Virtualization_use', 'conformance')}

def read_arm_attrs(e):
    """-> {tag name: value} of the file-level build attributes (empty if the section is missing)."""
    out = {}
    sec = e.get_section_by_name('.ARM.attributes')
    if sec is None or not hasattr(sec, 'iter_subsections'): return out
    try:
        for sub in sec.iter_subsections():
            for ss in sub.iter_subsubsections():
                for a in ss.iter_attributes():
                    if a.tag in ('TAG_FILE', 'TAG_SECTION', 'TAG_SYMBOL'): continue
                    out[ATTR_NAMES.get(a.tag, a.tag)] = a.value
    except Exception as x: out['_error'] = repr(x)
    return out


# ---------------------------------------------------------------- symbols
class Syms:
    """Symbol table view: defined functions, FILE groups (in table order), mapping symbols, undefined names."""
    def __init__(self, e):
        self.files = []            # [(name, [(symname, value, shndx, type)] local symbols following the FILE symbol)]
        self.funcs = {}            # name -> (value, size, bind)
        self.undef = set(); self.defined = set(); self.maps = []; self.has_symtab = False
        self.secname = {i: s.name for i, s in enumerate(e.iter_sections())}
        st = e.get_section_by_name('.symtab'); dy = e.get_section_by_name('.dynsym')
        if st is not None:
            self.has_symtab = True; cur = None
            for s in st.iter_symbols():
                t = s['st_info']['type']; b = s['st_info']['bind']; sh = s['st_shndx']; n = s.name
                if t == 'STT_FILE':
                    cur = (n, []); self.files.append(cur); continue
                if b != 'STB_LOCAL': cur = None
                if sh == 'SHN_UNDEF':
                    if n: self.undef.add(n)
                    continue
                if n[:2] in ('$a', '$t', '$d') and (len(n) == 2 or n[2] == '.'):
                    if isinstance(sh, int): self.maps.append((s['st_value'], n[:2], sh))
                    if cur is not None and isinstance(sh, int): cur[1].append((n[:2], s['st_value'], sh, 'MAP'))
                    continue
                if n: self.defined.add(n)
                if t == 'STT_FUNC': self.funcs[n] = (s['st_value'], s['st_size'], b, sh)
                if cur is not None and isinstance(sh, int) and t in ('STT_FUNC', 'STT_OBJECT', 'STT_NOTYPE'): cur[1].append((n, s['st_value'], sh, t))
        if dy is not None:
            for s in dy.iter_symbols():
                if s['st_shndx'] == 'SHN_UNDEF':
                    if s.name: self.undef.add(s.name)
                elif s.name:
                    self.defined.add(s.name)
                    if s['st_info']['type'] == 'STT_FUNC' and s.name not in self.funcs: self.funcs[s.name] = (s['st_value'], s['st_size'], s['st_info']['bind'], s['st_shndx'])
        self.maps.sort()

SOURCE_EXT = ('.c', '.cc', '.cpp', '.cxx', '.C', '.c++', '.S', '.s')
def _is_user_file(n):
    return n.endswith(SOURCE_EXT) and os.path.basename(n) not in ('crtstuff.c',) and not n.startswith('/usr/lib/')

def link_order(sy, names=None, entry=0):
    """Order of the object files on the link line, derived from addresses of file-local symbols.
    Key of a file = address of its first local symbol (in symbol-table order) in the regular text. GNU ld places
    .text.unlikely/.text.startup/... of all files ahead of the regular text, so addresses below the first crt object (the first
    crtstuff.c group, or the entry point) are skipped; later symbols of a group may belong to an object without a FILE symbol.
    Files without regular text are placed by their .init_array/.bss/.data/.rodata symbols when both neighbours agree.
    -> (ordered names, names whose position cannot be derived)"""
    def first(loc, sec, lo=0):
        return next((v & ~1 for sn, v, sh, t in loc if sy.secname.get(sh, '') == sec and (v & ~1) >= lo), None)
    crt = [first(loc, '.text') for n, loc in sy.files if os.path.basename(n) == 'crtstuff.c' and first(loc, '.text') is not None]
    bound = min([x for x in crt[:1] + ([entry & ~1] if entry else []) if x] or [0])
    rows = []; rest = []
    for i, (n, loc) in enumerate(sy.files):
        if names is not None and os.path.basename(n) not in names: continue
        if names is None and not _is_user_file(n): continue
        a = first(loc, '.text', bound)
        if a is not None: rows.append((a, i, n, loc))
        else: rest.append((n, loc))
    rows.sort(key=lambda r: r[:2])
    order = [(n, loc) for _, _, n, loc in rows]; lost = []
    for n, loc in rest:
        done = False
        for sec in ('.init_array', '.bss', '.data', '.rodata'):
            ku = first(loc, sec)
            if ku is None: continue
            ks = [(first(l2, sec), k) for k, (n2, l2) in enumerate(order) if first(l2, sec) is not None]
            pred = max([x for x in ks if x[0] < ku], default=None); succ = min([x for x in ks if x[0] > ku], default=None)
            if pred and succ and succ[1] == pred[1] + 1:
                order.insert(succ[1], (n, loc)); done = True; break
        if not done: lost.append(n)
    return [n for n, _ in order], lost


# ---------------------------------------------------------------- DWARF
def _attr(d, name):
    a = d.attributes.get(name)
    return _s(a.value) if a is not None else None

def split_producer(p):
    """'GNU C11 5.4.0 20160609 -mthumb -O3' -> (language word, version, date, [options])."""
    if not p: return None, None, None, []
    m = re.match(r'(GNU \S+(?: \S+)?) (\d+\.\d+(?:\.\d+)?)(?: (\d{8}))?(?: \([^)]*\))*((?: -.*)?)$', p)
    if not m: return p, None, None, []
    opts = m.group(4).split() if m.group(4) else []
    return m.group(1), m.group(2), m.group(3), opts

def cu_role(name, comp_dir, producer):
    path = (comp_dir or '') + '/' + (name or '')
    if (producer or '').startswith('GNU AS') or any(RUNTIME_DIR.search(x.replace('\\', '/')) for x in (comp_dir, name) if x): return 'runtime', None
    m = THIRD_PARTY_DIR.search(path)
    if m: return 'third-party', (m.group(1), m.group(2))
    return 'project', None

def path_kind(p):
    if p is None: return None
    if re.match(r'^[A-Za-z]:[\\/]', p): return 'windows-drive'
    if p.startswith('\\\\'): return 'windows-unc'
    if p.startswith('/'): return 'absolute'
    return 'relative'

def read_dwarf(e, sy, deep=True, budget=1500000):
    """-> dict(present, cus=[...], groups=[...], stats) ; deep=True also walks the DIEs of project CUs."""
    R = dict(present=False, cus=[], groups=[], versions=[], stats={}, truncated=False)
    if not e.has_dwarf_info(): return R
    try: dw = e.get_dwarf_info()
    except Exception as x:
        R['error'] = repr(x); return R
    R['macro'] = any(e.get_section_by_name(n) is not None for n in ('.debug_macinfo', '.debug_macro'))
    reloc = e['e_type'] == 'ET_REL'
    thumb = {}
    for n, (v, sz, b, sh) in sy.funcs.items(): thumb[v & ~1] = v & 1
    G = {}; S = dict(funcs=0, removed=[], removed_cus=set(), kept_cus=set(), inlined=0, loclist=0, exprloc=0, types=0, vars=0, thumb=0, arm=0, main_cu=None, dies=0)
    for cu in dw.iter_CUs():
        try: top = cu.get_top_DIE()
        except Exception: continue
        prod = _attr(top, 'DW_AT_producer'); name = _attr(top, 'DW_AT_name'); cdir = _attr(top, 'DW_AT_comp_dir')
        lang = top.attributes.get('DW_AT_language'); lang = lang.value if lang is not None else None
        role, lib = cu_role(name, cdir, prod)
        word, ver, date, opts = split_producer(prod)
        c = dict(name=name, comp_dir=cdir, producer=prod, language=DW_LANG.get(lang, lang), role=role, lib=lib, version=cu['version'],
                 ranges='DW_AT_ranges' in top.attributes, name_kind=path_kind(name), comp_dir_kind=path_kind(cdir))
        R['cus'].append(c)
        if cu['version'] not in R['versions']: R['versions'].append(cu['version'])
        k = (role, prod, cdir if role != 'project' else None, lib)
        g = G.setdefault(k, dict(role=role, producer=prod, lang_word=word, gcc_version=ver, gcc_date=date, options=opts, comp_dirs=[], names=[], count=0, lib=lib,
                                 language=DW_LANG.get(lang, lang), dwarf_version=cu['version']))
        g['count'] += 1; g['names'].append(name)
        if cdir not in g['comp_dirs']: g['comp_dirs'].append(cdir)
        if not deep or role != 'project' or R['truncated']: continue
        nloc = 0
        try:
            for d in cu.iter_DIEs():
                S['dies'] += 1
                if S['dies'] > budget: R['truncated'] = True; break
                tag = d.tag
                if tag == 'DW_TAG_subprogram':
                    lo = d.attributes.get('DW_AT_low_pc')
                    if lo is None: continue
                    S['funcs'] += 1
                    if lo.value == 0 and not reloc:
                        nm = _die_symbol(d)
                        if nm and nm not in sy.defined: S['removed'].append(nm); S['removed_cus'].add(name)
                    else:
                        S['kept_cus'].add(name)
                        t = None if reloc else thumb.get(lo.value & ~1)
                        if t is not None: S['thumb' if t else 'arm'] += 1
                        if _attr(d, 'DW_AT_name') == 'main': S['main_cu'] = name
                elif tag == 'DW_TAG_inlined_subroutine': S['inlined'] += 1
                elif tag in ('DW_TAG_variable', 'DW_TAG_formal_parameter'):
                    a = d.attributes.get('DW_AT_location')
                    if a is not None:
                        S['vars'] += 1
                        if a.form in ('DW_FORM_sec_offset', 'DW_FORM_data4', 'DW_FORM_data8', 'DW_FORM_loclistx'): S['loclist'] += 1
                        else: S['exprloc'] += 1
                elif tag == 'DW_TAG_base_type': S['types'] += 1
        except Exception as x: R['error'] = repr(x)
    R['present'] = bool(R['cus'])
    R['groups'] = list(G.values())
    S['removed_cus'] = sorted(x for x in S['removed_cus'] if x); S['kept_cus'] = sorted(x for x in S['kept_cus'] if x)
    R['stats'] = S
    return R

def _die_symbol(d, depth=0):
    """Link name of a subprogram DIE (follows DW_AT_specification / DW_AT_abstract_origin)."""
    for an in ('DW_AT_linkage_name', 'DW_AT_MIPS_linkage_name'):
        v = _attr(d, an)
        if v: return v
    for an in ('DW_AT_specification', 'DW_AT_abstract_origin'):
        if an in d.attributes and depth < 3:
            try: return _die_symbol(d.get_DIE_from_attribute(an), depth + 1)
            except Exception: return None
    return _attr(d, 'DW_AT_name')


# ---------------------------------------------------------------- pieces of detect()
def _elf_end(e):
    end = e['e_shoff'] + e['e_shnum'] * e['e_shentsize'] if e['e_shoff'] else 0
    for s in e.iter_sections():
        if s['sh_type'] != 'SHT_NOBITS': end = max(end, s['sh_offset'] + s['sh_size'])
    for p in e.iter_segments(): end = max(end, p['p_offset'] + p['p_filesz'])
    return max(end, e['e_phoff'] + e['e_phnum'] * e['e_phentsize'])

def _preview(b, n=80):
    return ''.join(chr(c) if 32 <= c < 127 else {13: '\\r', 10: '\\n', 9: '\\t', 0: '\\0'}.get(c, '\\x%02x' % c) for c in b[:n]) + ('...' if len(b) > n else '')

def _user_compiler(F, comments, dw, sy, kind):
    """Pick the .comment string of the compiler that built the project code."""
    P = [parse_comment(s) for s in comments]
    F.add('comment.strings', comments or None, CERTAIN, '.comment section, in file order' if comments else 'no .comment section')
    gcc = [p for p in P if p['compiler'] == 'gcc']
    if not gcc:
        return F.add('compiler.user', None, UNKNOWN, 'no "GCC: (...)" string in .comment'), P
    proj = [g for g in dw['groups'] if g['role'] == 'project' and g['gcc_version']]
    runt = [g for g in dw['groups'] if g['role'] == 'runtime' and g['gcc_version']]
    pv = {g['gcc_version'] for g in proj}; rv = {g['gcc_version'] for g in runt}
    pick = None; conf = INFERRED; why = ''
    if len(gcc) == 1:
        pick, conf = gcc[0], CERTAIN
        why = 'the only GCC string in .comment' + ('' if kind == 'relocatable' or not proj else '; project CUs report GNU %s' % '/'.join(sorted(pv)))
        if proj and gcc[0]['version'] not in pv: conf, why = INFERRED, 'the only GCC string, but project CUs report GNU %s (objects without .comment?)' % '/'.join(sorted(pv))
    else:
        c = [g for g in gcc if g['version'] in pv] if pv else []
        if len(c) == 1:
            pick, conf, why = c[0], CERTAIN, 'DW_AT_producer of the project CUs says GNU %s; only this .comment string has that version' % c[0]['version']
        else:
            pool = c or gcc
            rest = [g for g in pool if g['version'] not in rv] if rv else pool
            if len(rest) == 1 and rv:
                pick, why = rest[0], 'the other string(s) match the compiler of the runtime CUs (GNU %s)' % '/'.join(sorted(rv))
                conf = CERTAIN if c else INFERRED
            else:
                pool = rest or pool
                ven = [g for g in pool if g['kind'] in ('vendor', 'upstream')]
                if ven and len(ven) < len(pool):
                    pick = ven[0]; why = 'a toolchain-vendor string next to distribution-package string(s) of the same version: the package strings come from the sysroot (crt/libc objects), the vendor string from the cross compiler'
                else:
                    def rank(g): return [int(x) for x in re.findall(r'\d+', g['version'] + ' ' + (g['pkgver'] or ''))]
                    pick = max(pool, key=rank); why = 'several candidate strings; the newest revision is taken as the project compiler (runtime objects are usually built with the release compiler, user code with the updated one)'
    v = dict(raw=pick['raw'], version=pick['version'], date=pick['date'], vendor=pick['vendor'], kind=pick['kind'], package_revision=pick['pkgver'])
    F.add('compiler.user', v, conf, why)
    others = [p['raw'] for p in P if p is not pick]
    if others: F.add('compiler.other', others, INFERRED, 'remaining .comment strings: compilers that built statically linked runtime objects (crt*.o, libc pieces) or bundled libraries')
    return pick, P

def _distro(F, pick):
    if pick is None: return
    if pick['kind'] == 'distro':
        if pick['release'] or pick['codename']:
            F.add('distro', dict(name=pick['distro'], release=pick['release'], codename=pick['codename'], package_revision=pick['pkgver']), pick['release_conf'],
                  'release named by the package revision suffix (~%s)' % pick['release'] if pick['release_conf'] == CERTAIN and pick['distro'] == 'Ubuntu'
                  else ('revision suffix +deb/+rpi' if pick['release_conf'] == CERTAIN else 'built-in table of GCC package revisions per release (confirm with `apt-cache madison`)'))
        else:
            F.add('distro', dict(name=pick['distro'], release=None, codename=None, package_revision=pick['pkgver']), INFERRED,
                  'distribution named in .comment; revision %s is not in the built-in table, release unknown' % pick['pkgver'])
    elif pick['kind'] == 'vendor':
        F.add('distro', None, UNKNOWN, 'vendor toolchain "%s": not a distribution package (not installable from the Ubuntu archive)' % pick['vendor'])
    else:
        F.add('distro', None, UNKNOWN, 'upstream GCC build "(GNU)": self-built or SDK toolchain, no distribution trace')

def _flags(F, dw, pick):
    proj = [g for g in dw['groups'] if g['role'] == 'project']
    if not proj:
        F.add('flags.recorded', None, UNKNOWN, 'no DWARF for project code' if not dw['present'] else 'no project CU in DWARF'); return {}
    by = {}
    for g in proj:
        lw = g['lang_word'] or ''
        lang = 'c++' if 'C++' in lw else ('asm' if 'AS' in lw else 'c')
        by.setdefault(lang, []).append(g)
    rec = {}
    for lang, gs in by.items():
        sets = []
        for g in gs:
            if g['options'] not in sets: sets.append(g['options'])
        any_rec = any(sets) and all(sets)
        if not any_rec:
            F.add('flags.' + lang, None, UNKNOWN, 'DW_AT_producer is "%s" with no options (recorded by default only since GCC 4.8; -grecord-gcc-switches)' % gs[0]['producer'])
            continue
        rec[lang] = sets
        F.add('flags.' + lang, sets[0] if len(sets) == 1 else sets, CERTAIN,
              'DW_AT_producer of %d project CU(s): "%s"%s. Order is kept inside each driver group (-m*, -g*, -O*, -std, -f*), not across groups; %s'
              % (sum(g['count'] for g in gs), gs[0]['producer'], '' if len(sets) == 1 else ' (%d different option sets)' % len(sets), NOT_RECORDED))
        opts = sets[0]
        std = [o for o in opts if o.startswith('-std=') or o == '-ansi']
        lw = gs[0]['lang_word']
        if std: F.add('std.' + lang, std[-1], CERTAIN, 'recorded option %s' % std[-1])
        elif re.search(r'C(\+\+)?\d\d', lw or ''): F.add('std.' + lang, 'default of the compiler (%s)' % lw, CERTAIN, 'no -std option recorded; producer language word "%s"' % lw)
        else: F.add('std.' + lang, 'default of the compiler', CERTAIN, 'no -std option recorded')
        ol = [o for o in opts if re.match(r'-O(\d|s|g|fast)?$', o)]
        F.add('opt.' + lang, ol[-1] if ol else '-O0', CERTAIN, 'recorded option' if ol else 'no -O option recorded (default -O0)')
        gl = [o for o in opts if re.match(r'-g(\d|gdb\d?|dwarf\S*)?$', o)]
        if gl: F.add('debug.' + lang, gl, CERTAIN, 'recorded option(s)')
        implied = [o for o in opts if pick and pick['kind'] == 'distro' and o in DISTRO_IMPLIED.get(pick['distro'], ())]
        cand = [o for o in opts if o not in implied and not o.startswith('-m')]
        march = [o for o in opts if o.startswith('-m')]
        F.add('flags.' + lang + '.typed', cand, INFERRED,
              'recorded options minus target options (%s: usually the defaults of the compiler)%s' % (' '.join(march) or 'none', (' and minus options the %s driver adds by itself (%s)' % (pick['distro'], ' '.join(implied))) if implied else ''))
    return rec

def _paths(F, dw):
    proj = [c for c in dw['cus'] if c['role'] == 'project']
    if not proj:
        F.add('path.sources', None, UNKNOWN, 'no project CU in DWARF'); return
    kinds = sorted({c['name_kind'] for c in proj if c['name_kind']}); cd = []
    for c in proj:
        if c['comp_dir'] and c['comp_dir'] not in cd: cd.append(c['comp_dir'])
    names = [c['name'] for c in proj]
    F.add('path.name_kind', kinds[0] if len(kinds) == 1 else kinds, CERTAIN, 'DW_AT_name of the project CUs = the source path as typed on the compiler command line (e.g. %s)' % names[0])
    if cd:
        F.add('path.comp_dir', cd[0] if len(cd) == 1 else cd, CERTAIN, 'DW_AT_comp_dir = working directory of the compiler (%s path)' % path_kind(cd[0]))
    else:
        F.add('path.comp_dir', None, UNKNOWN, 'no DW_AT_comp_dir (GCC omits it when the source path is absolute and nothing relative is referenced)')
    absn = [n.replace('\\', '/') for n, c in zip(names, proj) if c['name_kind'] in ('absolute', 'windows-drive')]
    if absn:
        root = os.path.commonpath(absn) if len(absn) > 1 else os.path.dirname(absn[0])
        if len(absn) > 1 and root in absn: root = os.path.dirname(root)
        F.add('path.source_root', root, CERTAIN if len(absn) > 1 else INFERRED, 'common directory of %d absolute CU paths' % len(absn))
    elif cd:
        F.add('path.source_root', cd[0], INFERRED, 'sources were given relative to the compiler working directory')
    win = [x for x in cd + names if path_kind(x) in ('windows-drive', 'windows-unc')]
    if win: F.add('host.os', 'Windows', CERTAIN, 'the compiler ran with a Windows working directory / source path (%s): a Windows-hosted cross compiler' % win[0])
    elif cd or absn: F.add('host.os', 'POSIX (Linux/Unix)', CERTAIN, 'POSIX build paths in DWARF')

def _toolchain_layout(F, sy, attrs, interp, hard, kmod=False):
    """Cross / native layout and target triple from the crt1.o path that `ld -r` left in a FILE symbol."""
    triple = series = None
    for n, _ in sy.files:
        m = re.match(r'^(/.*?)/lib/(gcc(?:-cross)?)/([\w.-]+)/([\d.]+)/', n)
        if m:
            triple, series = m.group(3), m.group(4)
            if m.group(2) == 'gcc-cross':
                F.add('toolchain.layout', 'cross compiler, Debian/Ubuntu gcc-cross layout', CERTAIN, 'FILE symbol %s (path the driver passed to the linker)' % n)
            elif m.group(1) == '/usr':
                F.add('toolchain.layout', 'compiler installed under /usr/lib/gcc/%s (native layout: built on the target architecture, in a chroot/emulator, or a /usr-prefixed cross build)' % triple, INFERRED, 'FILE symbol %s' % n)
            else:
                F.add('toolchain.layout', 'toolchain installed under %s' % m.group(1), CERTAIN, 'FILE symbol %s' % n)
            F.add('toolchain.triple', triple, CERTAIN, 'directory name in the crt1.o path')
            F.add('toolchain.gcc_series', series, CERTAIN, 'directory name in the crt1.o path')
            return triple, series
    if kmod:
        F.add('toolchain.triple', None, UNKNOWN, 'kernel code is built without floating point by any ARM toolchain: the float ABI of the compiler leaves no trace')
    elif hard is not None:
        triple = 'arm-linux-gnueabihf' if hard else 'arm-linux-gnueabi'
        F.add('toolchain.triple', triple, INFERRED, 'conventional GNU triple for the %s float ABI%s' % ('hard' if hard else 'soft', (', interpreter ' + interp) if interp else ''))
    return triple, series

def _profile(v):
    return {0x41: 'A', 0x52: 'R', 0x4d: 'M', 0x53: 'S'}.get(v, v) if isinstance(v, int) else v

def _arm(F, e, attrs, interp):
    fl = e['e_flags']; hard = None
    if not attrs:
        F.add('arm.attributes', None, UNKNOWN, 'no .ARM.attributes section'); return None
    arch = attrs.get('Tag_CPU_arch'); name = attrs.get('Tag_CPU_name')
    merged = '' if e['e_type'] == 'ET_REL' else ' (file-level attributes of a linked file are the merge of all objects, libraries included)'
    F.add('arm.arch', dict(cpu_arch=CPU_ARCH.get(arch, arch), cpu_name=name, profile=_profile(attrs.get('Tag_CPU_arch_profile'))), CERTAIN, 'Tag_CPU_arch / Tag_CPU_name' + merged)
    fp = attrs.get('Tag_FP_arch', attrs.get('Tag_VFP_arch', 0)); simd = attrs.get('Tag_Advanced_SIMD_arch', 0)
    F.add('arm.fpu', dict(fp_arch=FP_ARCH.get(fp, fp), neon=bool(simd)), CERTAIN, 'Tag_FP_arch%s' % (' / Tag_Advanced_SIMD_arch' if simd else '') + merged)
    va = attrs.get('Tag_ABI_VFP_args', 0)
    if va == 1: hard = True; ab = 'hard (armhf): floating-point arguments in VFP registers'
    elif fp: hard = False; ab = 'softfp (armel calling convention, VFP instructions allowed)'
    else: hard = False; ab = 'soft (armel)'
    ev = 'Tag_ABI_VFP_args = %s, Tag_FP_arch = %s' % (va, FP_ARCH.get(fp, fp))
    if fl & 0x400: ev += ', e_flags EF_ARM_ABI_FLOAT_HARD'
    if fl & 0x200: ev += ', e_flags EF_ARM_ABI_FLOAT_SOFT'
    if interp: ev += ', interpreter ' + interp
    if e.get_section_by_name('.modinfo') is not None and e['e_type'] == 'ET_REL': ab += ' - kernel code, says nothing about the ABI of user space'
    F.add('arm.float_abi', ab, CERTAIN, ev)
    th = attrs.get('Tag_THUMB_ISA_use', 0)
    F.add('arm.thumb_isa', {0: 'not allowed', 1: 'Thumb-1', 2: 'Thumb-2'}.get(th, th), CERTAIN, 'Tag_THUMB_ISA_use (instruction sets the code may use, not the mode it was compiled in)')
    og = attrs.get('Tag_ABI_optimization_goals')
    if og is not None:
        F.add('arm.optimization_goals', OPT_GOALS.get(og, og), CERTAIN if e['e_type'] == 'ET_REL' else INFERRED,
              'Tag_ABI_optimization_goals = %s%s' % (og, '' if e['e_type'] == 'ET_REL' else ' (the linker keeps the value of the first object that has one - often a crt object)'))
    return hard

def _code_mode(F, sy, dw, user_span):
    st = dw['stats'] if dw['present'] else {}
    if st.get('thumb') or st.get('arm'):
        t, a = st['thumb'], st['arm']
        F.add('arm.code_mode', 'Thumb' if t > a else 'ARM', CERTAIN if not (t and a) else INFERRED, 'project functions (DWARF low_pc -> symbol address bit 0): %d Thumb, %d ARM' % (t, a)); return
    fs = [(v, sz) for n, (v, sz, b, sh) in sy.funcs.items() if sz and (user_span is None or user_span[0] <= (v & ~1) <= user_span[1])]
    if not fs:
        F.add('arm.code_mode', None, UNKNOWN, 'no function symbols'); return
    t = sum(1 for v, _ in fs if v & 1); a = len(fs) - t
    F.add('arm.code_mode', 'Thumb' if t > a else 'ARM', INFERRED if user_span is None or (t and a) else CERTAIN,
          'function symbols %s: %d Thumb (odd address), %d ARM' % ('in the project address range' if user_span else 'of the whole file (runtime code included)', t, a))

def _user_span(sy, dw):
    """Address range of project code: local .text symbols of the project source files."""
    names = {os.path.basename(c['name'].replace('\\', '/')) for c in dw['cus'] if c['role'] == 'project' and c['name']} if dw['present'] else None
    a = []
    for n, loc in sy.files:
        b = os.path.basename(n)
        if (names and b not in names) or (not names and not _is_user_file(n)): continue
        a += [v & ~1 for sn, v, sh, t in loc if sy.secname.get(sh, '').startswith('.text')]
    return (min(a), max(a)) if a else None

def _function_sections(F, e, sy, span, dw):
    v, conf, ev = _fsec_symbols(e, sy, span)
    st = dw['stats'] if dw['present'] else {}
    both = sorted(set(st.get('removed_cus') or ()) & set(st.get('kept_cus') or ())) if e['e_type'] != 'ET_REL' else []
    if both:
        ev2 = 'CUs that lost some functions at link time and kept others (%s): each function had its own section' % ', '.join(both[:4])
        v, conf, ev = True, CERTAIN, ev2 + ('; ' + ev if v else '')
    return F.add('compile.function_sections', v, conf, ev)

def _fsec_symbols(e, sy, span):
    """-ffunction-sections: every function starts its own input section, so the assembler put a mapping symbol at its first
    instruction even when the bytes before it are code as well. In one shared .text a new mapping symbol appears only after data."""
    if e['e_type'] == 'ET_REL':
        n = sum(1 for s in e.iter_sections() if s.name.startswith('.text.') and not s.name.startswith(('.text.unlikely', '.text.startup', '.text.exit', '.text.hot')) and s['sh_size'])
        base = e.get_section_by_name('.text'); nb = base['sh_size'] if base is not None else 0
        if n >= 2 and nb == 0: return (True, CERTAIN, '%d .text.<name> sections and an empty .text' % n)
        return (bool(n >= 2 and nb < 16), CERTAIN if not n else INFERRED, '%d .text.<name> sections, .text size %d' % (n, nb))
    if not sy.has_symtab or span is None or not sy.maps:
        return (None, UNKNOWN, 'needs a symbol table with mapping symbols')
    maps = [(a, k) for a, k, sh in sy.maps if span[0] <= a <= span[1]]
    at = {}
    for a, k in maps: at.setdefault(a, k)
    addrs = sorted(at)
    import bisect
    own = shared = 0
    for n, (v, sz, b, sh) in sy.funcs.items():
        a = v & ~1
        if not sz or b == 'STB_WEAK' or not span[0] < a <= span[1]: continue
        i = bisect.bisect_left(addrs, a)
        if i == 0: continue
        prev = at[addrs[i - 1]]
        if prev == '$d': continue                       # data (literal pool) before the function: a mapping symbol is needed either way
        if i < len(addrs) and addrs[i] == a: own += 1
        else: shared += 1
    tot = own + shared
    if tot < 3: return (None, UNKNOWN, 'too few functions that directly follow code (%d)' % tot)
    r = own / tot
    ev = '%d of %d non-weak project functions that directly follow code start with their own mapping symbol' % (own, tot)
    if r >= 0.9: return (True, CERTAIN if tot >= 5 else INFERRED, ev)
    if r <= 0.1: return (False, CERTAIN if tot >= 5 else INFERRED, ev)
    return (r >= 0.5, INFERRED, ev + ' (mixed: objects built with different options)')

def _opt_guess(F, e, sy, dw, span, rec, data, attrs):
    """Optimisation level when DW_AT_producer has no options."""
    if rec: return
    clues = []; level = None
    names = [n for n, (v, sz, b, sh) in sy.funcs.items() if span is None or span[0] <= (v & ~1) <= span[1]]
    clones = [n for n in names if re.search(r'\.(constprop|isra|part)\.\d+$', n)]
    st = dw['stats'] if dw['present'] else {}
    if clones: level = '-O2 or higher'; clues.append('%d clone symbols (.constprop/.isra/.part, e.g. %s): interprocedural passes of -O2' % (len(clones), clones[0]))
    if st.get('inlined'): clues.append('%d DW_TAG_inlined_subroutine in project CUs' % st['inlined']); level = level or '-O1 or higher'
    if st.get('loclist'): clues.append('%d of %d variable locations are location lists' % (st['loclist'], st['vars'])); level = level or '-O1 or higher'
    # frame-pointer prologue at the first instruction of each project function
    fp = n = 0
    secs = [(s['sh_addr'], s['sh_addr'] + s['sh_size'], s['sh_offset']) for s in e.iter_sections() if s['sh_type'] == 'SHT_PROGBITS' and s['sh_flags'] & 4 and s['sh_addr']]
    for nm, (v, sz, b, sh) in sy.funcs.items():
        if not sz or sz < 8 or (span is not None and not span[0] <= (v & ~1) <= span[1]): continue
        a = v & ~1; off = next((o + a - lo for lo, hi, o in secs if lo <= a < hi), None)
        if off is None: continue
        n += 1
        if v & 1:
            h0, h1, h2 = struct.unpack_from('<HHH', data, off)
            if h0 in (0xb580, 0xb480) and (h1 == 0xaf00 or h2 == 0xaf00 or (h1 & 0xff80) == 0xb080): fp += 1
        else:
            w0, w1 = struct.unpack_from('<II', data, off)
            if (w0 in (0xe92d4800, 0xe52db004) or (w0 & 0xffff4800) == 0xe92d4800) and (w1 & 0xfffff000) in (0xe28db000, 0xe1a0b000): fp += 1
    if n >= 1:
        if fp / n >= 0.9 and not clones and not st.get('inlined') and not st.get('loclist'):
            level = '-O0'; clues.append('%d of %d project functions open with a frame-pointer prologue and there are no clones / inlined calls / location lists' % (fp, n))
        else:
            clues.append('%d of %d project functions open with a frame-pointer prologue' % (fp, n))
            if n >= 3 and fp / n <= 0.1 and level is None: level = '-O1 or higher'; clues.append('GCC keeps the frame pointer in every function at -O0')
    if st.get('vars') and not st.get('loclist') and not st.get('inlined') and level is None:
        level = '-O0'; clues.append('all %d variable locations are fixed expressions, no inlined calls' % st['vars'])
    og = attrs.get('Tag_ABI_optimization_goals') if e['e_type'] == 'ET_REL' else None
    if og in (1, 2, 4, 6):
        level = {1: '-O1', 2: '-O2 or higher', 4: '-Os', 6: '-O0'}[og]
        clues.insert(0, 'Tag_ABI_optimization_goals = %d in a relocatable object (GCC writes 1 for -O1, 2 for -O2 and above, 4 for -Os, 6 for -O0)' % og)
    F.add('opt.guess', level, INFERRED, '; '.join(clues) if clues else 'no usable trace (no clone symbols, no DWARF shapes)')
    if dw['present'] and st.get('funcs'):
        g = '-g3' if dw.get('macro') else ('-g (level 2)' if st.get('types') or st.get('vars') else '-g1')
        F.add('debug.guess', g, INFERRED, 'DWARF v%s; %s' % ('/'.join(map(str, dw['versions'])), 'macro section present' if dw.get('macro') else ('types and variables described' if g != '-g1' else 'functions only, no types or variables')))

def _link(F, e, sy, dw, data):
    et = e['e_type']
    segs = list(e.iter_segments()); dyn = next((p for p in segs if p['p_type'] == 'PT_DYNAMIC'), None)
    interp = next((_s(p.get_interp_name()) for p in segs if p['p_type'] == 'PT_INTERP'), None)
    T = {}
    if dyn is not None:
        for t in dyn.iter_tags(): T.setdefault(t.entry.d_tag, []).append(t)
    if et == 'ET_REL':
        kind = 'relocatable'
        mod = e.get_section_by_name('.modinfo')
        F.add('elf.kind', 'kernel module (relocatable object with .modinfo)' if mod is not None else 'relocatable object (not linked)', CERTAIN, 'e_type ET_REL')
        if mod is not None:
            mi = dict(x.split('=', 1) for x in _s(mod.data()).split('\0') if '=' in x)
            F.add('kernel.module', {k: mi[k] for k in ('vermagic', 'srcversion', 'license', 'depends') if k in mi}, CERTAIN, '.modinfo (vermagic names the kernel release and its configuration flags)')
    elif dyn is None:
        kind = 'static'; F.add('elf.kind', 'statically linked executable', CERTAIN, 'e_type %s, no PT_DYNAMIC / PT_INTERP' % et)
    elif et == 'ET_DYN':
        pie = bool(interp) and 'DT_SONAME' not in T
        kind = 'pie' if pie else 'shared'
        F.add('elf.kind', 'position-independent executable' if pie else 'shared object', CERTAIN if not pie else INFERRED, 'e_type ET_DYN%s' % (', has PT_INTERP and no DT_SONAME' if pie else ''))
    else:
        kind = 'dynamic'; F.add('elf.kind', 'dynamically linked executable', CERTAIN, 'e_type ET_EXEC with PT_DYNAMIC')
    F.add('elf.machine', '%s, %s, %s-endian, EABI v%d' % (e['e_machine'], 'ELF32' if e.elfclass == 32 else 'ELF64', 'little' if e.little_endian else 'big', e['e_flags'] >> 24), CERTAIN, 'ELF header (e_flags 0x%x)' % e['e_flags'])
    if kind == 'relocatable': return kind, interp
    if interp: F.add('link.interp', interp, CERTAIN, 'PT_INTERP')
    # RELRO / BIND_NOW
    relro = next((p for p in segs if p['p_type'] == 'PT_GNU_RELRO'), None)
    F.add('link.relro', relro is not None, CERTAIN, 'PT_GNU_RELRO %s (-z relro%s)' % ('present' if relro is not None else 'absent', '' if relro is not None else ' not used'))
    now = None
    fl = T['DT_FLAGS'][0].entry.d_val if 'DT_FLAGS' in T else 0; fl1 = T['DT_FLAGS_1'][0].entry.d_val if 'DT_FLAGS_1' in T else 0
    if 'DT_BIND_NOW' in T or fl & 0x8 or fl1 & 0x1: now = True; ev = 'DT_BIND_NOW / DF_BIND_NOW / DF_1_NOW in .dynamic'
    elif dyn is not None: now = False; ev = 'no BIND_NOW flag in .dynamic (lazy binding)'
    else: ev = None
    got = e.get_section_by_name('.got')
    if relro is not None and got is not None and got['sh_size']:
        lo, hi = relro['p_vaddr'], relro['p_vaddr'] + relro['p_memsz']
        inside = lo <= got['sh_addr'] and got['sh_addr'] + got['sh_size'] <= hi
        if now is None:
            now = inside
            ev = '.got (0x%x..0x%x) lies %s PT_GNU_RELRO (0x%x..0x%x): GNU ld puts the whole GOT in the read-only-after-relocation area only with -z now' % (
                got['sh_addr'], got['sh_addr'] + got['sh_size'], 'inside' if inside else 'outside', lo, hi)
        else: ev += '; .got %s PT_GNU_RELRO' % ('inside' if inside else 'outside')
    F.add('link.bind_now', now, CERTAIN if now is not None else UNKNOWN, ev or 'no PT_GNU_RELRO or no .got to judge from')
    # dynamic tags
    if dyn is not None:
        needed = [_s(t.needed) for t in T.get('DT_NEEDED', [])]
        F.add('link.needed', needed, CERTAIN, 'DT_NEEDED in link order')
        if 'DT_SONAME' in T: F.add('link.soname', _s(T['DT_SONAME'][0].soname), CERTAIN, 'DT_SONAME (-Wl,-soname,...)')
        for tag, key in (('DT_RPATH', 'link.rpath'), ('DT_RUNPATH', 'link.runpath')):
            if tag in T: F.add(key, _s(getattr(T[tag][0], tag[3:].lower())), CERTAIN, '%s (-Wl,-rpath,...%s)' % (tag, '' if tag == 'DT_RPATH' else ' with --enable-new-dtags'))
        impl = re.compile(r'^(libstdc\+\+|libm|libgcc_s|libc|ld-linux[\w-]*|ld-[\w.-]+|libgomp)\.so')
        cut = next((i for i, n in enumerate(needed) if impl.match(n)), len(needed))
        user = ['-l' + re.sub(r'^lib|\.so.*$', '', n) for n in needed[:cut]]
        cxx = any(n.startswith('libstdc++') for n in needed)
        F.add('link.libs', user, INFERRED, 'DT_NEEDED entries listed before the libraries the driver adds itself (libstdc++/libm/libgcc_s/libc); entries after them come from --copy-dt-needed-entries or explicit -l after the objects')
        F.add('link.driver', 'g++' if cxx else 'gcc', INFERRED, 'libstdc++ %s in DT_NEEDED' % ('is' if cxx else 'is not'))
        F.add('link.hash_style', '+'.join(x for x, s in (('sysv', '.hash'), ('gnu', '.gnu.hash')) if e.get_section_by_name(s) is not None) or None, CERTAIN, 'presence of .hash / .gnu.hash')
    else:
        libs = []
        for n, _ in sy.files:
            for lib, rx in ARCHIVE_MEMBERS:
                if rx.match(os.path.basename(n)) and lib not in libs: libs.append(lib)
        cxx = 'libstdc++' in libs or any(n.startswith(('_ZSt', '__cxa_')) for n in sy.defined)
        if sy.has_symtab:
            F.add('link.static_libs', libs, INFERRED, 'archive member names among the FILE symbols (librt needs an explicit -lrt; libpthread comes from -pthread or -lpthread); bundled third-party libraries are listed under libs.static')
            F.add('link.driver', 'g++' if cxx else 'gcc', INFERRED, 'C++ runtime symbols %s in the image' % ('present' if cxx else 'absent'))
    bid = e.get_section_by_name('.note.gnu.build-id')
    F.add('link.build_id', bid is not None, CERTAIN, '.note.gnu.build-id %s (--build-id; some distribution drivers pass it by default)' % ('present' if bid is not None else 'absent'))
    if e.get_section_by_name('.note.gnu.gold-version') is not None: F.add('link.linker', 'gold', CERTAIN, '.note.gnu.gold-version')
    abi = e.get_section_by_name('.note.ABI-tag')
    if abi is not None and abi['sh_size'] >= 32:
        d = abi.data(); w = struct.unpack_from('<4I', d, 16)
        F.add('libc.min_kernel', '%d.%d.%d' % w[1:], CERTAIN, '.note.ABI-tag from crt1.o: minimum kernel the C library was configured for')
    return kind, interp

def _gc_sections(F, e, dw):
    if e['e_type'] == 'ET_REL': return
    st = dw['stats'] if dw['present'] else {}
    if not st.get('funcs'):
        F.add('link.gc_sections', None, UNKNOWN, 'no function DIEs to compare with the symbol table (needs DWARF of project code; run without --fast)'); return
    rm = st['removed']
    if rm:
        both = sorted(set(st['removed_cus']) & set(st['kept_cus']))
        F.add('link.gc_sections', True, CERTAIN, '%d function DIEs have low_pc 0 and no symbol (e.g. %s): their sections were discarded at link time (--gc-sections)%s'
              % (len(rm), ', '.join(rm[:3]), ('; %d CU(s) lost some functions and kept others, so each function had its own section (-ffunction-sections)' % len(both)) if both else ''))
    else:
        F.add('link.gc_sections', False, INFERRED, 'all %d project function DIEs have code; nothing was discarded (either --gc-sections was not used or nothing was unreferenced)' % st['funcs'])

def _features(F, e, sy, kind, dw, rec):
    un = sy.undef; df = sy.defined
    allrec = [o for sets in rec.values() for s in sets for o in s]
    sp = [o for o in allrec if o.startswith('-fstack-protector') or o == '-fno-stack-protector']
    if sp: F.add('hardening.stack_protector', sp[-1], CERTAIN, 'recorded in DW_AT_producer (may be added by the distribution driver rather than typed)')
    elif '__stack_chk_fail' in un or '__stack_chk_guard' in un or ('__stack_chk_fail' in df and kind == 'static'):
        F.add('hardening.stack_protector', 'on', INFERRED if kind != 'static' else UNKNOWN,
              '__stack_chk_fail is %s: some object was compiled with a stack protector (explicit -fstack-protector* or a toolchain default)' % ('imported' if '__stack_chk_fail' in un else 'linked in (static libc pulls it in as well)'))
    elif sy.has_symtab or un: F.add('hardening.stack_protector', 'no trace', INFERRED, 'no reference to __stack_chk_fail: the protector was off, or no function needed a canary (no local arrays)')
    chk = sorted(n for n in un if re.match(r'^__\w+_chk$', n) and not n.startswith('__stack_chk'))
    if chk: F.add('hardening.fortify', '_FORTIFY_SOURCE >= 1', INFERRED, 'imports %s: fortified libc wrappers (explicit -D_FORTIFY_SOURCE with optimisation, or a toolchain default)' % ', '.join(chk[:4]))
    elif kind in ('dynamic', 'shared', 'pie'): F.add('hardening.fortify', 'no trace', INFERRED, 'no __*_chk imports: _FORTIFY_SOURCE was off, the code was not optimised, or no fortifiable call was made')
    gomp = sorted(n for n in un | df if n.startswith(('GOMP_', 'omp_')))
    need = [n for n in (F.get('link.needed') or []) if n.startswith('libgomp')]
    if gomp or need:
        F.add('feature.openmp', True, CERTAIN if gomp and (need or kind == 'static') else INFERRED,
              '%s%s (-fopenmp: the driver adds libgomp at link time; GOMP_* calls come from compiled OpenMP pragmas)' % (('references ' + ', '.join(gomp[:3])) if gomp else 'no OpenMP symbol referenced', (', DT_NEEDED ' + need[0]) if need else ''))
    ztv = [n for n in df if n.startswith('_ZTV') and not n.startswith(('_ZTVN10__cxxabiv', '_ZTVSt', '_ZTVN9__gnu_cxx', '_ZTVNSt'))]
    zti = [n for n in df if n.startswith('_ZTI') and not n.startswith(('_ZTIN10__cxxabiv', '_ZTISt', '_ZTIN9__gnu_cxx', '_ZTINSt'))]
    if ztv or zti:
        if ztv and not zti: F.add('feature.rtti', '-fno-rtti', INFERRED, '%d project vtables (_ZTV*) and no typeinfo objects (_ZTI*)' % len(ztv))
        else: F.add('feature.rtti', 'on (default)', INFERRED if '-frtti' not in allrec else CERTAIN, '%d typeinfo objects (_ZTI*) for %d vtables%s' % (len(zti), len(ztv), '; -frtti recorded' if '-frtti' in allrec else ''))
    if kind in ('shared', 'pie'): F.add('feature.pic', '-fPIC / -fpic' if kind == 'shared' else '-fPIE / -fpie', CERTAIN if kind == 'shared' else INFERRED, 'position-independent image (ET_DYN); GOT-relative data access')
    if kind in ('dynamic', 'shared', 'pie'):
        vr = e.get_section_by_name('.gnu.version_r'); top = {}
        if vr is not None:
            for need, auxs in vr.iter_versions():
                for a in auxs:
                    m = re.match(r'^(GLIBC|GLIBCXX|CXXABI|GCC)_(\d+(?:\.\d+)*)$', a.name)
                    if m:
                        v = tuple(int(x) for x in m.group(2).split('.'))
                        if v > top.get(m.group(1), ((), ''))[0]: top[m.group(1)] = (v, a.name)
        if top: F.add('libc.symbol_versions', {k: v[1] for k, v in sorted(top.items())}, CERTAIN, 'highest required symbol versions (.gnu.version_r): lower bounds for the libraries linked against')

def _timestamps(F, e, data, end):
    secs = [(s.name, s['sh_offset'], s['sh_size']) for s in e.iter_sections() if s['sh_type'] == 'SHT_PROGBITS' and (s.name.startswith(('.rodata', '.data')) or s.name in ('.modinfo',))]
    out = []
    for name, off, size in secs:
        blob = data[off:off + size]
        for m in DATE_MACRO.finditer(blob):
            d = _s(m.group(0)); rest = blob[m.end():m.end() + 12]; t = None
            tm = TIME_MACRO.search(rest)
            if tm and tm.start() <= 2: t = _s(tm.group(0))
            out.append(dict(date=d, time=t, form='__DATE__' + (' + __TIME__' if t else ''), section=name, offset=off + m.start(), context=_preview(blob[max(0, m.start() - 8):m.end() + 12], 44)))
        for m in DATE_OTHER.finditer(blob):
            rest = blob[m.end():m.end() + 10]; tm = TIME_MACRO.search(rest); t = _s(tm.group(0)) if tm and tm.start() <= 2 else None
            if not t: continue                                   # a bare yyyy-mm-dd is too common (copyright lines); keep date + time pairs only
            out.append(dict(date=_s(m.group(0)), time=t, form='generated stamp', section=name, offset=off + m.start(), context=_preview(blob[max(0, m.start() - 8):m.end() + 10], 44)))
    seen = set(); uniq = []
    for x in out:
        k = (x['date'], x['time'])
        if k not in seen: seen.add(k); uniq.append(x)
    macro = [x for x in uniq if x['form'].startswith('__DATE__')]
    F.add('build.timestamps', uniq or None, INFERRED if uniq else UNKNOWN,
          ('%d candidate(s) in read-only data; "Mmm dd yyyy" directly followed by "hh:mm:ss" is the shape of __DATE__ / __TIME__' % len(uniq)) if macro
          else ('date + time strings in read-only data (not the __DATE__ shape: produced by a build script or a revision header)' if uniq else 'no date/time string in .rodata/.data'))

def _tail(F, data, end):
    n = len(data) - end
    if n > 0: F.add('file.tail', dict(size=n, offset=end, preview=_preview(data[end:], 80)), CERTAIN, '%d bytes after the end of the ELF image (appended after linking; not covered by the build-id)' % n)
    else: F.add('file.tail', dict(size=0), CERTAIN, 'file ends with the ELF image')

def _libs(F, data, dw, kind):
    found = []; seen = set()
    for g in dw['groups']:
        if g['role'] == 'third-party' and g['lib']:
            nm, ver = g['lib']; k = nm.lower().replace('lib', '')
            found.append(dict(name=nm, version=ver, source='DWARF path %s' % (g['comp_dirs'][0] or g['names'][0]), cus=g['count'], options=' '.join(g['options']) or None, confidence=CERTAIN if ver else INFERRED))
            seen.add(k)
    libc = None
    for nm, rx in LIB_SIGNATURES:
        for m in re.finditer(rx, data):
            if nm == 'glibc':
                libc = dict(kind='glibc', version=_s(m.group(2)), package=_s(m.group(1)), banner=_s(m.group(0))); break
            ver = _s(m.group(1)); k = nm.lower().replace('lib', '')
            if nm == 'sqlite' and b'SQLite format 3' not in data: break
            hit = next((x for x in found if x['name'].lower().replace('lib', '') == k or (k == 'z' and x['name'].lower() == 'zlib')), None)
            if hit:
                if not hit.get('banner'): hit['banner'] = ver; hit['version'] = hit['version'] or ver; hit['confidence'] = CERTAIN
            else: found.append(dict(name=nm, version=ver, source='version string in the image', banner=ver, confidence=CERTAIN))
            break
    F.add('libs.static', found or None, CERTAIN if found else UNKNOWN,
          'version banners in the image and third-party source directories named in DWARF' if found else 'no known library banner (see LIB_SIGNATURES) and no third-party source path in DWARF')
    return libc

def _libc(F, e, sy, dw, libc, interp, kind):
    ev = []; v = {}
    if libc:
        v.update(kind='glibc', version=libc['version'], package=libc['package']); ev.append('banner "%s"' % libc['banner'])
    rt = [g for g in dw['groups'] if g['role'] == 'runtime' and g['comp_dirs'] and g['comp_dirs'][0]]
    for g in rt:
        m = re.search(r'/(e?glibc)-(\d+\.\d+(?:\.\d+)?)', g['comp_dirs'][0])
        if m:
            v.setdefault('kind', 'glibc'); v.setdefault('version', m.group(2)); v['build_dir'] = g['comp_dirs'][0]; v['built_with'] = g['producer']
            ev.append('DWARF of libc objects: comp_dir %s' % g['comp_dirs'][0]); break
    if interp:
        k = 'glibc' if 'ld-linux' in interp else ('uClibc' if 'uClibc' in interp else ('musl' if 'musl' in interp else None))
        if k: v.setdefault('kind', k); ev.append('interpreter %s' % interp)
    nd = F.get('link.needed') or []
    if 'kind' not in v and any(n.startswith('libc.so.6') for n in nd): v['kind'] = 'glibc'; ev.append('DT_NEEDED libc.so.6')
    if 'kind' not in v and any(n.startswith('libc.so.0') for n in nd): v['kind'] = 'uClibc'; ev.append('DT_NEEDED libc.so.0')
    if v: F.add('libc', v, CERTAIN if libc or rt else INFERRED, '; '.join(ev))
    elif kind != 'relocatable': F.add('libc', None, UNKNOWN, 'no banner, no runtime DWARF, no interpreter')


# ---------------------------------------------------------------- detect
def detect(path, deep=True):
    """Inspect one ELF file. -> dict(file, size, items=[{key, value, confidence, evidence}], cus, link_order, version)."""
    from elftools.elf.elffile import ELFFile
    data = open(path, 'rb').read()
    if data[:4] != b'\x7fELF': raise SystemExit('%s: not an ELF file' % path)
    F = Facts()
    with open(path, 'rb') as f:
        e = ELFFile(f)
        sy = Syms(e)
        kind, interp = _link(F, e, sy, None, data)
        dw = read_dwarf(e, sy, deep)
        comments = read_comments(e)
        pick, P = _user_compiler(F, comments, dw, sy, kind)
        _distro(F, pick)
        attrs = read_arm_attrs(e) if e['e_machine'] == 'EM_ARM' else {}
        hard = _arm(F, e, attrs, interp) if e['e_machine'] == 'EM_ARM' else None
        kmod = bool(F.get('kernel.module'))
        _toolchain_layout(F, sy, attrs, interp, hard, kmod)
        if dw['present']:
            F.add('dwarf', dict(version=dw['versions'], cus=len(dw['cus']), groups=[dict(role=g['role'], count=g['count'], producer=g['producer'], comp_dir=g['comp_dirs'][0], lib=g['lib']) for g in dw['groups']]),
                  CERTAIN, '.debug_info: %d CUs in %d groups (same producer and build directory)%s' % (len(dw['cus']), len(dw['groups']), '; DIE walk stopped at the budget' if dw['truncated'] else ''))
        else: F.add('dwarf', None, UNKNOWN, 'no debug information')
        rec = _flags(F, dw, pick)
        _paths(F, dw)
        span = _user_span(sy, dw)
        if e['e_machine'] == 'EM_ARM': _code_mode(F, sy, dw, span)
        _function_sections(F, e, sy, span, dw)
        _gc_sections(F, e, dw)
        _opt_guess(F, e, sy, dw, span, rec, data, attrs)
        _features(F, e, sy, kind, dw, rec)
        end = _elf_end(e)
        _timestamps(F, e, data, end)
        _tail(F, data, end)
        libc = _libs(F, data, dw, kind)
        _libc(F, e, sy, dw, libc, interp, kind)
        # CU list and link order
        proj = [c['name'] for c in dw['cus'] if c['role'] == 'project']
        if proj: F.add('cu.order', proj, CERTAIN, 'project CUs in .debug_info order = order of the objects on the link line')
        if kind != 'relocatable' and sy.has_symtab:
            names = {os.path.basename(n.replace('\\', '/')) for n in proj} if proj else None
            order, rest = link_order(sy, names, e['e_entry'] if kind in ('static', 'dynamic') else 0)
            if order: F.add('link.order', order, INFERRED, 'source files ordered by the address of their first file-local symbol in the regular text (files without one: by .init_array/.bss/.data neighbours)%s' % ((' (position not derivable: %s)' % ', '.join(rest)) if rest else ''))
        elif kind != 'relocatable': F.add('link.order', None, UNKNOWN, 'no .symtab (stripped)')
    return dict(file=path, size=len(data), items=F.items, cus=dw['cus'], schema=VERSION)


def item(res, key, default=None):
    for x in res['items']:
        if x['key'] == key: return x['value']
    return default

def confidence(res, key):
    for x in res['items']:
        if x['key'] == key: return x['confidence']
    return UNKNOWN

def _short(v, width=96):
    if v is None: return '-'
    if v == [] or v == {}: return '(none)'
    if isinstance(v, bool): return 'yes' if v else 'no'
    if isinstance(v, (list, tuple)):
        s = ' '.join(_short(x, width) if not isinstance(x, str) else x for x in v) if all(isinstance(x, (str, int)) for x in v) else '; '.join(_short(x, width) for x in v)
    elif isinstance(v, dict): s = ', '.join('%s=%s' % (k, _short(x, 60)) for k, x in v.items() if x not in (None, '', [], False))
    else: s = str(v)
    return s if len(s) <= width else s[:width - 3] + '...'

def fmt(res, wide=False):
    """Text table: item, value, confidence, evidence."""
    L = ['%s  (%d bytes)' % (res['file'], res['size']), '%-30s %-9s %s' % ('item', 'conf.', 'value / evidence')]
    for x in res['items']:
        L.append('%-30s %-9s %s' % (x['key'], x['confidence'], _short(x['value'], 400 if wide else 110)))
        L.append('%-30s %-9s   <- %s' % ('', '', x['evidence'] if wide else _short(x['evidence'], 150)))
    return '\n'.join(L)


# ---------------------------------------------------------------- dockerfile
def dockerfile(res):
    """Draft Dockerfile (text) and notes from a detect() result. Pins what the binary names; everything else is checked at build time."""
    cu = item(res, 'compiler.user'); di = item(res, 'distro'); tri = item(res, 'toolchain.triple'); layout = item(res, 'toolchain.layout') or ''
    libc = item(res, 'libc') or {}; host = item(res, 'host.os'); fl = item(res, 'arm.float_abi') or ''
    cxx = bool(item(res, 'flags.c++')) or item(res, 'link.driver') == 'g++'
    notes = []; L = ['# Draft generated by `recoder env dockerfile` from %s' % os.path.basename(res['file']), '# Review every line marked CHECK before building.']
    if not cu:
        return '\n'.join(L + ['# No GCC version string was found in the binary: nothing to pin.']) + '\n', ['no compiler string']
    banner = '(%s) %s' % (cu['vendor'], cu['version'])
    if not di or di.get('name') != 'Ubuntu':
        what = ('vendor toolchain "%s"' % cu['vendor']) if cu['kind'] == 'vendor' else (('%s package %s' % (di['name'], di.get('package_revision'))) if di else 'upstream GCC build')
        notes.append('%s is not available from the Ubuntu archive' % what)
        L += ['#', '# NOT AVAILABLE FROM THE UBUNTU ARCHIVE: the project compiler is %s (GCC %s).' % (what, cu['version']),
              '# Obtain that exact toolchain yourself and copy it into the image; an archive compiler of the same GCC version is a different',
              '# build and will not reproduce the code byte for byte.']
        if di and di.get('name') in ('Debian', 'Raspbian'):
            L += ['# %s packages come from that distribution\'s own archive/snapshot service (release: %s).' % (di['name'], di.get('codename') or 'unknown')]
        L += ['FROM ubuntu:22.04', 'RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates%s && rm -rf /var/lib/apt/lists/*' % (' wine' if host == 'Windows' else '')]
        if host == 'Windows':
            notes.append('the original was compiled on Windows: use the Windows-hosted build of the toolchain (under Wine)')
            L += ['# The original objects were compiled on a Windows host. A Windows-hosted cross compiler can differ from the Linux-hosted',
                  '# build of the same release, so run the Windows executables under Wine (toolchain kind "wine" in recoder.toml).',
                  '# CHECK: copy the unpacked toolchain into the build context first.', 'COPY toolchain/ /opt/toolchain/']
        else: L += ['# CHECK: copy the unpacked toolchain into the build context first.', 'COPY toolchain/ /opt/toolchain/', 'ENV PATH=/opt/toolchain/bin:$PATH']
        L += ['# Expected `gcc --version` banner: %s' % banner]
        return '\n'.join(L) + '\n', notes
    code = di.get('codename'); rel = di.get('release'); rev = di['package_revision']
    series = item(res, 'toolchain.gcc_series') or ('.'.join(cu['version'].split('.')[:2]) if int(cu['version'].split('.')[0]) < 5 else cu['version'].split('.')[0])
    km = item(res, 'kernel.module')
    if km and not tri:
        tri = 'arm-linux-gnueabihf'
        notes.append('kernel module: the float ABI of the toolchain leaves no trace; armhf packages are used as an example')
    tri = tri or ('arm-linux-gnueabihf' if fl.startswith('hard') else 'arm-linux-gnueabi')
    arch = 'armhf' if tri.endswith('hf') else 'armel'
    native = 'native layout' in layout
    if not rel:
        notes.append('Ubuntu release unknown for GCC package revision %s' % rev)
        L += ['# CHECK: the GCC package revision %s is not in the built-in table; find the release that shipped it' % rev, '#        (https://launchpad.net/ubuntu/+source/gcc-%s/%s) and set the base image accordingly.' % (series, rev)]
    L += ['#', '# Project compiler : GCC %s, package revision %s (%s)' % (cu['version'], rev, confidence(res, 'compiler.user')),
          '# Ubuntu release   : %s %s (%s)' % (rel or '?', code or '?', confidence(res, 'distro')),
          '# Target           : %s (%s)%s' % (tri, arch, ', built with a %s' % layout if layout else '')]
    L += ['FROM ubuntu:%s' % (rel or 'CHECK-RELEASE')]
    if code in OLD_RELEASES:
        L += ['# This release is end-of-life and was moved to old-releases.ubuntu.com.',
              "RUN sed -i -E 's#http://(archive|security)\\.ubuntu\\.com#http://old-releases.ubuntu.com#g' /etc/apt/sources.list"]
    else:
        L += ['# If `apt-get update` answers 404, the release has moved: replace archive.ubuntu.com / security.ubuntu.com with',
              '# old-releases.ubuntu.com in /etc/apt/sources.list.']
    pin = UBUNTU_CROSS_PIN.get((code, rev))
    gcc = 'gcc-%s-%s' % (series, tri); gxx = 'g++-%s-%s' % (series, tri)
    pk = [gcc] + ([gxx] if cxx else [])
    dev = 'libc6-dev-%s-cross' % arch
    lpin = None
    if libc.get('package'):
        m = re.search(r'GLIBC (\S+)', libc['package'])
        if m: lpin = UBUNTU_LIBC_CROSS_PIN.get((code, m.group(1))); libc_rev = m.group(1)
    L += ['# Cross compiler from the official archive. Package versions are pinned where the exact cross revision is known;',
          '# otherwise the newest revision is installed and the banner check below fails the build if it is not the right one.']
    if pin: inst = ' '.join('%s=%s' % (p, pin) for p in pk)
    else:
        inst = ' '.join(pk); notes.append('exact cross package version unknown (expected %scross<N>): banner check added' % rev)
        L += ['# CHECK: list available revisions with `apt-cache madison %s`; the wanted one is %scross<N>.' % (gcc, rev),
              '#        A revision that was superseded in -updates is no longer in the archive index (fetch the .deb files from',
              '#        the cross source package on Launchpad: gcc-%s-%s-cross or gcc-%s-cross, depending on the release).' % (series, arch, series)]
    inst += ' %s%s binutils-%s' % (dev, ('=' + lpin) if lpin else '', tri)
    L += ['RUN apt-get update && apt-get install -y --no-install-recommends \\', '      %s \\' % inst, '    && rm -rf /var/lib/apt/lists/*']
    L += ['# Fail early when the archive no longer serves the compiler revision recorded in the binary.',
          "RUN %s-gcc-%s --version | head -1 | grep -F '%s'" % (tri, series, banner)]
    if libc.get('package') and not lpin:
        L += ['# C library headers/objects (%s): the binary was linked against "%s". CHECK the installed revision:' % (dev, libc['package']),
              "RUN dpkg-query -W -f='${Version}\\n' %s" % dev]
    if native:
        notes.append('the original used a natively installed compiler (/usr/lib/gcc/%s); the cross package of the same revision normally generates the same code, a native build under QEMU is the fallback' % tri)
        L += ['#', '# The original was built with a compiler installed under /usr/lib/gcc/%s (native layout). If the cross package' % tri,
              '# does not reproduce it, use the native package inside an emulated target-architecture image instead:',
              '#   FROM --platform=linux/arm/v7 ubuntu:%s      (packages from ports.ubuntu.com)' % (rel or '?'),
              '#   RUN apt-get update && apt-get install -y gcc-%s=%s%s' % (series, rev, (' g++-%s=%s' % (series, rev)) if cxx else '')]
    tp = item(res, 'libs.static') or []
    if tp:
        L += ['#', '# Statically linked third-party libraries found in the binary (build them with the same compiler, or install -dev packages):']
        for x in tp: L.append('#   %s %s  [%s]%s' % (x['name'], x.get('version') or '(version unknown)', x['source'], ('  options: ' + x['options']) if x.get('options') else ''))
    root = item(res, 'path.source_root') or item(res, 'path.comp_dir')
    if km:
        kt = item(res, 'path.comp_dir')
        L += ['#', '# Kernel module (vermagic "%s"). CHECK: the target triple above is an example - kernel code is soft-float with any ARM' % km.get('vermagic', '?').strip(),
              '# compiler. Build against the configured kernel tree of that release%s:' % ((', placed at ' + kt) if isinstance(kt, str) else ''),
              '#   make -C %s M=%s ARCH=arm CROSS_COMPILE=%s- modules' % (kt if isinstance(kt, str) else '<kernel tree>', root if isinstance(root, str) else '<module dir>', tri)]
        for d in (kt, root):
            if isinstance(d, str) and d.startswith('/'): L.append('RUN mkdir -p %s' % d)
    elif root and isinstance(root, str) and root.startswith('/'):
        L += ['#', '# The original sources were compiled at %s; mount your tree there so DWARF paths match:' % root, '#   docker run --rm -v "$PWD":%s -w %s <image> ...' % (root, root), 'RUN mkdir -p %s' % root]
    return '\n'.join(L) + '\n', notes


# ---------------------------------------------------------------- verify
ATTR_EQUAL = ('Tag_ABI_VFP_args', 'Tag_ABI_PCS_wchar_t', 'Tag_ABI_enum_size', 'Tag_ABI_align_needed', 'Tag_ABI_align_preserved', 'Tag_ABI_FP_number_model')
ATTR_LEQ = ('Tag_CPU_arch', 'Tag_THUMB_ISA_use', 'Tag_FP_arch', 'Tag_Advanced_SIMD_arch')
FP_RANK = {0: 0, 1: 1, 2: 2, 4: 3, 3: 4, 6: 5, 5: 6, 8: 7, 7: 8}            # Tag_FP_arch values ordered by capability (the -D16 variants are subsets)
ATTR_SHOW = {'Tag_CPU_arch': CPU_ARCH, 'Tag_FP_arch': FP_ARCH, 'Tag_THUMB_ISA_use': {0: 'none', 1: 'Thumb-1', 2: 'Thumb-2'}, 'Tag_ABI_VFP_args': {0: 'base (soft-float calls)', 1: 'VFP registers (hard-float calls)'},
             'Tag_Advanced_SIMD_arch': {0: 'none', 1: 'NEONv1', 2: 'NEONv1 + FMA'}}

def compare_object(orig_res, orig_path, obj_path, cu_basename=None):
    """Compare a freshly compiled object with the original. -> [dict(item, original, rebuilt, verdict, note)]"""
    from elftools.elf.elffile import ELFFile
    rows = []
    def row(it, o, r, verdict=None, note=''):
        rows.append(dict(item=it, original=o, rebuilt=r, verdict=verdict or ('same' if o == r else 'different'), note=note))
    with open(obj_path, 'rb') as f:
        e = ELFFile(f); rc = read_comments(e); ra = read_arm_attrs(e); rdw = read_dwarf(e, Syms(e), deep=False)
    ou = item(orig_res, 'compiler.user')
    row('.comment (project compiler)', ou['raw'] if ou else None, rc[0] if len(rc) == 1 else rc, None if ou else 'n/a',
        'confidence of the original string: %s' % confidence(orig_res, 'compiler.user'))
    oc = None
    if cu_basename:
        oc = next((c for c in orig_res['cus'] if c['name'] and os.path.basename(c['name'].replace('\\', '/')) == cu_basename and c['role'] == 'project'), None)
    rcu = rdw['cus'][0] if rdw['cus'] else None
    if oc is not None and rcu is not None:
        row('DW_AT_producer', oc['producer'], rcu['producer'])
        row('DW_AT_name', oc['name'], rcu['name'])
        row('DW_AT_comp_dir', oc['comp_dir'], rcu['comp_dir'])
        row('DW_AT_language', oc['language'], rcu['language'])
        row('DWARF version', oc['version'], rcu['version'])
    elif oc is None and rcu is None: row('DWARF', None, None, 'n/a', 'neither side has debug information for this CU')
    else: row('DWARF', 'present' if oc is not None else 'absent', 'present' if rcu is not None else 'absent', 'different' if oc is not None else 'n/a',
              'the original has no DWARF for this CU; the rebuilt object does' if oc is None else 'the rebuilt object has no DWARF (missing -g?)')
    with open(orig_path, 'rb') as f: oa = read_arm_attrs(ELFFile(f))
    show = lambda t, v: ATTR_SHOW.get(t, {}).get(v, v) or 'none'
    linked = item(orig_res, 'elf.kind', '').find('relocatable') < 0 and 'kernel module' not in item(orig_res, 'elf.kind', '')
    for t in ATTR_EQUAL:
        if t in oa or t in ra: row(t, show(t, oa.get(t, 0)), show(t, ra.get(t, 0)))
    for t in ATTR_LEQ:
        if t in oa or t in ra:
            o, r = oa.get(t, 0), ra.get(t, 0)
            rank = (lambda v: FP_RANK.get(v, v)) if t == 'Tag_FP_arch' else (lambda v: v)
            less = isinstance(o, int) and isinstance(r, int) and rank(r) < rank(o) and linked
            row(t, show(t, o), show(t, r), 'same' if o == r else ('compatible' if less else 'different'),
                '' if o == r else ('the linked original merges all objects; a library may have raised this tag' if less else 'the object needs more than the original declares'))
    if 'Tag_CPU_name' in oa or 'Tag_CPU_name' in ra:
        o, r = oa.get('Tag_CPU_name'), ra.get('Tag_CPU_name'); row('Tag_CPU_name', o, r, 'same' if o == r else 'compatible', '' if o == r else 'informational; merged from all objects')
    return rows

def verify(target, cu=None):
    """Compile one CU of a configured target (the shortest source unless `cu` is given) and compare it with the original."""
    import shutil
    from . import core
    if target not in core.TARGETS: raise SystemExit('unknown target %r (configured: %s)' % (target, ' '.join(core.TARGETS)))
    T = core.TARGETS[target]; orig = core.orig(target)
    res = detect(orig, deep=False)
    w = '%s/envverify/%s' % (core.C.stage_dir, target)
    shutil.rmtree(w, ignore_errors=True)
    err = core.make_workdir(target, core.srcroot(target), w)
    if err: return dict(target=target, error=err, rows=[])
    if cu is None:
        def size(c):
            p = w + '/' + T['cus'][c]
            return os.path.getsize(p) if os.path.exists(p) else 1 << 60
        cu = min(T['cus'], key=size)
    elif cu not in T['cus']: raise SystemExit('unknown CU %r of %s (configured: %s)' % (cu, target, ' '.join(T['cus'])))
    o, err = core.compile_cu(target, w, cu)
    cmd = core.compile_cmd(target, cu)
    if o is None: return dict(target=target, cu=cu, command=cmd, error=err, rows=[])
    rows = compare_object(res, orig, o, os.path.basename(T['cus'][cu]))
    bad = [r for r in rows if r['verdict'] == 'different']
    return dict(target=target, cu=cu, source=T['cus'][cu], command=cmd, object=o, original=orig, toolchain=core.tc(target).describe(), rows=rows, different=len(bad), ok=not bad)

def fmt_verify(r):
    L = ['%s: CU %s (%s)' % (r['target'], r.get('cu'), r.get('source', '-'))]
    if r.get('command'): L.append('  command: ' + r['command'])
    if r.get('error'): return '\n'.join(L + ['  compile failed: %s' % r['error']])
    L.append('  %-28s %-10s %s' % ('item', 'verdict', 'original | rebuilt'))
    for x in r['rows']:
        if x['verdict'] in ('same', 'n/a') and x['original'] == x['rebuilt']: L.append('  %-28s %-10s %s' % (x['item'], x['verdict'], _short(x['original'], 150)))
        else:
            L.append('  %-28s %-10s %s' % (x['item'], x['verdict'], _short(x['original'], 200)))
            L.append('  %-28s %-10s %s%s' % ('', '', _short(x['rebuilt'], 200), ('   (%s)' % x['note']) if x['note'] else ''))
    L.append('  result: %s' % ('toolchain reproduces .comment / producer / attributes' if r['ok'] else '%d item(s) differ' % r['different']))
    return '\n'.join(L)
