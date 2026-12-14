"""The scope tree of a function in the debug information (DWARF .debug_info), original against rebuild.

Below the entry of a function that has code (DW_TAG_subprogram with an address) the compiler writes one DW_TAG_inlined_subroutine for
every call it inlined - the callee, the file and the line of the call (DW_AT_call_file / DW_AT_call_line) - and one
DW_TAG_lexical_block for every nested scope it keeps, nested as the scopes are and in the order of the code. None of this is in the
line table: a call whose closing parenthesis sits on another line, a declaration that opens a scope of its own, an inline function
declared one line further down leave every line row where it is and still change the bytes of .debug_info. This module reads the
trees of two files and compares them function by function:

  calls     the inlined call sites: nesting, callee, file:line of the call, in their order. The two sequences are laid side by
            side (_align); a site with another line, a site one side alone has and a site at another place count once each (at
            another place with another line: twice). Kinds of difference:
              line    the same callee at the same place, another file:line (what line breaks and line pins move)
              order   the same call sites in another order (the order of the scopes they sit in)
              inline  a call that is inlined on one side only, or nested differently
  blocks    lexical blocks: a nested scope with declarations on one side only (kind block)
  decls     the line a function is declared on (the function itself, or an inlined callee), or a function that is an instance of an
            inline function (DW_AT_abstract_origin) on one side only (kind decl)
  extents   where the code of an inlined call or of a block begins and ends inside the function (kind extent) - compared only when
            the bytes of the function are the same and its tree agrees, since the offsets of a function that differs say nothing

Where the bytes of a function are the same, the code of every entry sits at the same offset on both sides: the entries are then
paired by where their code begins (_pair) - the callee, the nesting and the offset of the first instruction - and that pairing says
for each call site of the rebuild which call line the original has there (diff -> 'bysite'). The count of such a function is the
count of that pairing: a site with another call line, a site at another place in the order of the entries and a site without a
partner one each (a site whose code begins elsewhere on the other side is paired with what is left by order). The reading by order
pairs the n-th with the n-th and misreads a line where the order differs as well, so it is kept for the functions whose code
differs - there an offset is that of its own side. sites() gives the whole table of a function - every entry of both sides, paired
by offset (the same bytes) or by order (code that differs) - for `recoder cmp --sites`.

The functions are paired by the comparer (fcmp.compare_obj) and found in the debug information by address - in a relocatable object
by the section and offset the relocation of DW_AT_low_pc points to - so clones (.isra, .constprop, .part), static functions of one
name and C++ functions without a linkage name (-g1) are told apart. A file without debug information has no tree (compare -> None).
The parsed tree of a file that does not change (the original) is kept in CACHE when the caller asks for it."""
import os, sys, hashlib, pickle, difflib, collections

VERSION = 4             # form of the trees and of the comparison (part of the cache key; search.evaluate scores a result of another version again)
CACHE = None            # directory for the parsed trees of the originals (set by core from the configuration; None: kept in the process only)
KINDS = ('line', 'order', 'inline', 'block', 'decl', 'extent')
COUNTS = ('calls', 'blocks', 'extents', 'decls')
DETAIL = 24             # lines of detail kept per function

_WALK = frozenset(('DW_TAG_compile_unit', 'DW_TAG_partial_unit', 'DW_TAG_namespace', 'DW_TAG_module', 'DW_TAG_subprogram', 'DW_TAG_lexical_block',
                   'DW_TAG_inlined_subroutine', 'DW_TAG_structure_type', 'DW_TAG_class_type', 'DW_TAG_union_type'))

def _s(v): return v.decode(errors='replace') if isinstance(v, bytes) else str(v)

def _relsecs(e, name):
    """(relocatable object) {offset inside section `name`: index of the section its relocation refers to}."""
    out = {}
    for p in ('.rel', '.rela'):
        s = e.get_section_by_name(p + name)
        if s is None: continue
        symt = e.get_section(s['sh_link']); c = {}
        for r in s.iter_relocations():
            i = r['r_info_sym']
            if i not in c: c[i] = symt.get_symbol(i)['st_shndx']
            out[r['r_offset']] = c[i]
    return out

def parse(path):
    """-> dict(v, dwarf, funcs={(section index | None, address): record}): one record per function that has code,
    record = dict(name, decl ('file:line' | ''), abs (it is an instance of an inline function), ents=[entry...]),
    entry = (depth below the function, inline nesting, 'I' | 'B', callee, 'file:line' of the call, 'file:line' the callee is declared on,
             extents ((section | None, begin, end), ...) | None, index of the enclosing entry | -1).
    The key is the address of a linked file, (section, offset) of a relocatable one; a function in several pieces has one key each.
    dwarf is False when the file has no function with debug information."""
    from elftools.elf.elffile import ELFFile
    out = dict(v=VERSION, dwarf=False, funcs={})
    with open(path, 'rb') as fh:
        e = ELFFile(fh)
        if e.get_section_by_name('.debug_info') is None: return out
        rel = e['e_type'] == 'ET_REL'; dw = e.get_dwarf_info()
        ri = _relsecs(e, '.debug_info') if rel else {}; rr = _relsecs(e, '.debug_ranges') if rel else {}
        try: RL = dw.range_lists()
        except Exception: RL = None
        F = out['funcs']; twice = set(); files = {}; names = {}
        def ftab(cu):
            if cu.cu_offset not in files:
                try: lp = dw.line_program_for_CU(cu); files[cu.cu_offset] = [_s(x.name) for x in lp.header['file_entry']] if lp is not None else []
                except Exception: files[cu.cu_offset] = []
            return files[cu.cu_offset]
        def fname(cu, i):
            L = ftab(cu); k = i if cu['version'] >= 5 else i - 1
            return L[k] if 0 <= k < len(L) else '#%d' % i
        def origin(d):
            for k in ('DW_AT_abstract_origin', 'DW_AT_specification'):
                if k in d.attributes:
                    try: return d.get_DIE_from_attribute(k)
                    except Exception: return None
            return None
        def name(d, n=0):
            if d.offset in names: return names[d.offset]
            a = d.attributes; r = None
            for k in ('DW_AT_linkage_name', 'DW_AT_MIPS_linkage_name'):
                if k in a: r = _s(a[k].value); break
            if r is None:
                o = origin(d) if n < 8 else None
                r = name(o, n + 1) if o is not None else (_s(a['DW_AT_name'].value) if 'DW_AT_name' in a else '?')
            names[d.offset] = r; return r
        def decl(d):
            for _ in range(8):
                if d is None: break
                a = d.attributes
                if 'DW_AT_decl_line' in a: return '%s:%d' % (fname(d.cu, a['DW_AT_decl_file'].value) if 'DW_AT_decl_file' in a else '', a['DW_AT_decl_line'].value)
                d = origin(d)
            return ''
        for cu in dw.iter_CUs():
            top = cu.get_top_DIE(); A = top.attributes; asz = cu['address_size']
            base = A['DW_AT_low_pc'].value if 'DW_AT_low_pc' in A else 0
            bsec = ri.get(A['DW_AT_low_pc'].offset) if (rel and 'DW_AT_low_pc' in A) else None
            def extents(d):
                a = d.attributes
                try:
                    if 'DW_AT_low_pc' in a:
                        lo = a['DW_AT_low_pc'].value; h = a.get('DW_AT_high_pc')
                        hi = lo if h is None else (h.value if h.form == 'DW_FORM_addr' else lo + h.value)
                        return ((ri.get(a['DW_AT_low_pc'].offset) if rel else None, lo, hi),)
                    if 'DW_AT_ranges' not in a or RL is None or a['DW_AT_ranges'].form == 'DW_FORM_rnglistx': return None
                    off = a['DW_AT_ranges'].value; ex = []; b0 = base; s0 = bsec
                    try: L = RL.get_range_list_at_offset(off, cu)
                    except TypeError: L = RL.get_range_list_at_offset(off)
                    for k, x in enumerate(L):
                        eo = off + 2 * asz * k                  # (.debug_ranges: every entry is two addresses - where its relocation sits)
                        if hasattr(x, 'base_address'): b0 = x.base_address; s0 = rr.get(eo + asz, s0) if rel else None; continue
                        b = 0 if getattr(x, 'is_absolute', False) else b0
                        ex.append((rr.get(eo, s0) if rel else None, b + x.begin_offset, b + x.end_offset))
                    return tuple(ex)
                except Exception: return None
            def walk(d, cur, dd, idp, par):
                t = d.tag; a = d.attributes
                if t == 'DW_TAG_subprogram':
                    if 'DW_AT_low_pc' in a or 'DW_AT_ranges' in a:
                        cur = dict(name=name(d), decl=decl(d), abs='DW_AT_abstract_origin' in a, ents=[]); dd = idp = 0; par = -1
                        for s, lo, hi in extents(d) or ():
                            k = (s, lo & ~1)
                            if F.setdefault(k, cur) is not cur: twice.add(k)
                    else: cur = None                         # a declaration or the abstract instance of an inline function: no code below it
                elif cur is not None and t in ('DW_TAG_inlined_subroutine', 'DW_TAG_lexical_block'):
                    dd += 1
                    if t == 'DW_TAG_inlined_subroutine':
                        idp += 1; call = ''
                        if 'DW_AT_call_line' in a:
                            call = '%s:%d' % (fname(cu, a['DW_AT_call_file'].value) if 'DW_AT_call_file' in a else '', a['DW_AT_call_line'].value)
                            if 'DW_AT_call_column' in a: call += ':%d' % a['DW_AT_call_column'].value
                        cur['ents'].append((dd, idp, 'I', name(d), call, decl(origin(d)), extents(d), par))
                    else: cur['ents'].append((dd, idp, 'B', '', '', '', extents(d), par))
                    par = len(cur['ents']) - 1
                if d.has_children and t in _WALK:
                    for c in d.iter_children(): walk(c, cur, dd, idp, par)
            walk(top, None, 0, 0, -1)
        for k in twice: del F[k]                             # an address several functions claim (0 for what the linker dropped): nobody's
    out['dwarf'] = bool(out['funcs'])
    return out

_T = {}
def load(path, cache=False):
    """The parsed tree of a file (parse), kept per process; with cache also on disk (CACHE) under the path, size and time of the file."""
    st = os.stat(path); k = (os.path.abspath(path), st.st_mtime_ns, st.st_size)
    if k in _T: return _T[k]
    T = None; cf = None
    if cache and CACHE:
        cf = '%s/scopes_%s.pkl' % (CACHE, hashlib.sha1(repr((k, VERSION)).encode()).hexdigest()[:16])
        try:
            with open(cf, 'rb') as fh: T = pickle.load(fh)
            if T.get('v') != VERSION: T = None
        except Exception: T = None
    if T is None:
        try: T = parse(path)
        except Exception as ex:                              # (said once per file: nothing is compared, and a silent '-' would look like 'no debug information')
            T = dict(v=VERSION, dwarf=False, funcs={}, error=repr(ex)[:200])
            sys.stderr.write('scopes: the debug information of %s could not be read (%s) - its scope trees are not compared\n' % (path, T['error']))
        if cf and 'error' not in T:
            try:
                os.makedirs(CACHE, exist_ok=True); tmp = '%s.tmp%d' % (cf, os.getpid())
                with open(tmp, 'wb') as fh: pickle.dump(T, fh)
                os.replace(tmp, cf)
            except OSError: pass
    if len(_T) > 32: _T.clear()
    _T[k] = T; return T

def forget(path):
    """Drop a parsed file from the cache of the process (an object of a work copy that is about to be removed)."""
    p = os.path.abspath(path)
    for k in [k for k in _T if k[0] == p]: del _T[k]

# ---------------------------------------------------------------- comparing two records
def _chain(E, i):
    """Names of the entries around entry i, outermost first, the entry itself last ('{}' for a lexical block)."""
    out = []
    while i >= 0: out.append(E[i][3] if E[i][2] == 'I' else '{}'); i = E[i][7]
    return out[::-1]

def _where(E, i):
    c = _chain(E, i)[:-1]
    return (' in ' + ' > '.join(c)) if c else ''

def _site(E, i): return '%s @%s%s' % (E[i][3], E[i][4] or '?', _where(E, i))

def _relx(ext, key):
    """Extents relative to the start of the function key = (section, address); a piece in another section by its length alone."""
    if ext is None: return None
    return [(lo - key[1], hi - key[1]) if s == key[0] else ('other section', hi - lo) for s, lo, hi in ext]

def _fmtx(x): return ', '.join('+0x%x..+0x%x' % p if isinstance(p[0], int) else '%d B in another section' % p[1] for p in x) or '-'

def _align(A, B, like=True):
    """Two sequences of call sites (nesting, callee, file:line) laid side by side -> [(i, j)] in order: the pairs that stand at the
    same place - the same site or, with like, the same callee at the same nesting with another line - chosen so that as few
    sites as possible differ (a pair with another line and a site without a partner cost one each; dynamic programming, the
    diagonal first where it is as good; for sequences too long for the table difflib pairs the equal stretches)."""
    n, m = len(A), len(B)
    if n * m > 1000000:
        return [(i1 + k, j1 + k) for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, A, B, autojunk=False).get_opcodes() if tag == 'equal' for k in range(i2 - i1)]
    cost = lambda x, y: 0 if x == y else (1 if (like and x[:2] == y[:2]) else None)
    L = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n + 1): L[i][m] = n - i
    for j in range(m + 1): L[n][j] = m - j
    for i in range(n - 1, -1, -1):
        Li, Ln, x = L[i], L[i + 1], A[i]
        for j in range(m - 1, -1, -1):
            v = min(Ln[j], Li[j + 1]) + 1; c = cost(x, B[j])
            Li[j] = v if c is None else min(v, Ln[j + 1] + c)
    out = []; i = j = 0
    while i < n and j < m:
        c = cost(A[i], B[j])
        if c is not None and L[i][j] == L[i + 1][j + 1] + c: out.append((i, j)); i += 1; j += 1
        elif L[i][j] == L[i + 1][j] + 1: i += 1
        else: j += 1
    return out

def _entry(x):
    """Offset of the first instruction of an entry (x = _relx(...): the first range is the one the entry begins in - DW_AT_entry_pc) | None."""
    return x[0][0] if x and isinstance(x[0][0], int) else None

def _pair(EA, EB, ka, kb):
    """The entries of two trees of one function whose bytes are the same, paired by where their code is: the same kind, inline
    nesting and callee with the same ranges, then - of the rest - with the same first instruction, then with ranges that share
    code. Several entries with one key pair in their order. -> ({index in EA: index in EB}, relative extents of EA, of EB)."""
    RA = [_relx(e[6], ka) for e in EA]; RB = [_relx(e[6], kb) for e in EB]; pa = {}; used = set()
    for key in (lambda E, R, i: (E[i][2], E[i][1], E[i][3], tuple(R[i])) if R[i] else None,
                lambda E, R, i: (E[i][2], E[i][1], E[i][3], _entry(R[i])) if _entry(R[i]) is not None else None):
        idx = collections.defaultdict(list)
        for j in range(len(EB)):
            k = key(EB, RB, j) if j not in used else None
            if k is not None: idx[k].append(j)
        for i in range(len(EA)):
            k = key(EA, RA, i) if i not in pa else None
            if k is not None and idx.get(k): j = idx[k].pop(0); pa[i] = j; used.add(j)
    over = lambda x, y: any(isinstance(p[0], int) and isinstance(q[0], int) and p[0] < q[1] and q[0] < p[1] for p in x for q in y)
    for i in range(len(EA)):                                 # (what is left: the same entry when its ranges share code - an entry that begins a few bytes earlier on one side)
        if i in pa or not RA[i]: continue
        j = next((j for j in range(len(EB)) if j not in used and RB[j] and EB[j][1:4] == EA[i][1:4] and over(RA[i], RB[j])), None)
        if j is not None: pa[i] = j; used.add(j)
    return pa, RA, RB

def _pair_all(EA, EB, ka, kb):
    """_pair, and the inlined call sites it leaves over - a site whose code begins elsewhere on the other side - paired among
    themselves by their order (_read) -> ({index in EA: index in EB}, {the pairs made by order}, relative extents of EA, of EB)."""
    pa, RA, RB = _pair(EA, EB, ka, kb); hit = set(pa.values()); rest = {}
    la = [i for i, e in enumerate(EA) if e[2] == 'I' and i not in pa]; lb = [j for j, e in enumerate(EB) if e[2] == 'I' and j not in hit]
    if la and lb:
        _, p, _, _, mv, _, _ = _read([(EA[i][1], EA[i][3], EA[i][4]) for i in la], [(EB[j][1], EB[j][3], EB[j][4]) for j in lb])
        rest = {la[x]: lb[y] for x, y in list(p.items()) + list(mv.items())}
    pa = dict(pa); pa.update(rest)
    return pa, rest, RA, RB

def _stay(P):
    """A sequence of distinct numbers -> the set of positions of one longest increasing run (what keeps its place when the rest moves)."""
    import bisect
    tails = []; ti = []; prev = [-1] * len(P)
    for k, v in enumerate(P):
        x = bisect.bisect_left(tails, v)
        if x == len(tails): tails.append(v); ti.append(k)
        else: tails[x] = v; ti[x] = k
        prev[k] = ti[x - 1] if x else -1
    out = set(); k = ti[-1] if ti else -1
    while k >= 0: out.add(k); k = prev[k]
    return out

def _at(x): return '+0x%x' % x if x is not None else '+?'

def _bysite(a, b, ka, kb):
    """The inlined call sites of a function whose bytes are the same, read by offset (_pair) -> None when no site pairs, else
    dict(sites = [original, rebuilt], paired = sites paired by where their code begins, rest = sites paired by their order because
    their code begins elsewhere on the other side (what _pair leaves over, read as _read reads two sequences), line = paired sites
    with another call line, moved = paired sites at another place in the order of the entries, only = [original, rebuilt] sites
    without a partner, n = line + moved + only: the sites that differ - the count of the function -, head = one line,
    text = [a line per difference])."""
    EA, EB = a['ents'], b['ents']; pa, rest, RA, RB = _pair_all(EA, EB, ka, kb)
    ia = [i for i, e in enumerate(EA) if e[2] == 'I']; ib = [j for j, e in enumerate(EB) if e[2] == 'I']
    npair = sum(1 for i in ia if i in pa and i not in rest)
    if not npair: return None
    hit = set(pa.values()); P = [i for i in ia if i in pa]
    na = {i: k for k, i in enumerate(ia)}; nb = {j: k for k, j in enumerate(ib)}
    keep = _stay([nb[pa[i]] for i in P]); moved = [i for k, i in enumerate(P) if k not in keep]
    nline = [i for i in P if EA[i][4] != EB[pa[i]][4]]
    oa = [i for i in ia if i not in pa]; ob = [j for j in ib if j not in hit]; T = []
    at = lambda i: _at(_entry(RA[i])) if i not in rest else '%s | %s (paired by order: its code begins elsewhere)' % (_at(_entry(RA[i])), _at(_entry(RB[pa[i]])))
    for i in P:
        j = pa[i]
        if i in nline: T.append('call line   %s %s%s  original %s | rebuilt %s' % (EA[i][3], at(i), _where(EA, i), EA[i][4] or '?', EB[j][4] or '?'))
    for i in moved:
        j = pa[i]; T.append('call moved  %s %s @%s%s  original: call site %d of %d | rebuilt: %d of %d' % (EA[i][3], at(i), EA[i][4] or '?', _where(EA, i), na[i] + 1, len(ia), nb[j] + 1, len(ib)))
    T += ['- %s %s  (the original alone has a site that begins here)' % (_site(EA, i), _at(_entry(RA[i]))) for i in oa]
    T += ['+ %s %s  (the rebuild alone has a site that begins here)' % (_site(EB, j), _at(_entry(RB[j]))) for j in ob]
    what = []
    if nline: what.append('%d with another call line' % len(nline))
    if moved: what.append('%d at another place in the order of the entries' % len(moved))
    if oa or ob: what.append('%d of the original and %d of the rebuild without a partner' % (len(oa), len(ob)))
    head = 'by offset   %d of %d call site(s) pair with the original by where their code begins (the bytes of the function are the same)%s: %s' % (
        npair, len(ia), ', %d more by their order' % len(rest) if rest else '', ', '.join(what) or 'all as in the original')
    if not nline and not oa and not ob and moved: head += ' - every call line is the original\'s, only the order of the entries differs (the scope each call sits in: where its variables are declared)'
    return dict(sites=[len(ia), len(ib)], paired=npair, rest=len(rest), line=len(nline), moved=len(moved), only=[len(oa), len(ob)], n=len(nline) + len(moved) + len(oa) + len(ob), head=head, text=T)

def lines(d, head=True):
    """The lines that name the differences of one function (d = diff(...)). Where the call sites were paired by offset
    (d['bysite']: the bytes are the same) the summary line of that reading comes first (head) or after its lines (a list that is
    cut after a few lines then begins with the differences)."""
    bs = d.get('bysite')
    if not bs: return list(d['detail'])
    n = len(bs['text'])                                      # (the detail of such a function begins with the lines of that reading)
    return ([bs['head']] + list(d['detail'])) if head else (list(d['detail'][:n]) + [bs['head']] + list(d['detail'][n:]))

def sites(a, b, ka, kb, exact=False):
    """The whole table of the entries of one function, original a against rebuild b
    -> dict(by = 'offset' (exact: the bytes are the same - _pair) | 'order' (the two sequences laid side by side - _align),
            n = [inlined call sites of the original, of the rebuild],
            rows = [dict(o / r = place among the inlined call sites of each side (1-based; None for a block or a side without it),
                         depth, kind 'I' | 'B', callee, orig / rebuilt = call line, at = [offset in the original, in the rebuild],
                         marks = ['line' | 'moved' | 'extent' | 'original only' | 'rebuilt only'])])."""
    EA, EB = a['ents'], b['ents']
    ia = [i for i, e in enumerate(EA) if e[2] == 'I']; ib = [j for j, e in enumerate(EB) if e[2] == 'I']
    na = {i: k + 1 for k, i in enumerate(ia)}; nb = {j: k + 1 for k, j in enumerate(ib)}
    RA = [_relx(e[6], ka) if ka is not None else None for e in EA]; RB = [_relx(e[6], kb) if kb is not None else None for e in EB]
    byoff = exact and ka is not None and kb is not None
    if byoff:
        pa = _pair_all(EA, EB, ka, kb)[0]; P = [i for i in ia if i in pa]; keep = _stay([nb[pa[i]] for i in P]); moved = {i for k, i in enumerate(P) if k not in keep}
    else:                                                    # (the reading by order of diff() for the call sites; the k-th block inside the same entries with the k-th)
        _, p, _, _, mv, _, _ = _read([(EA[i][1], EA[i][3], EA[i][4]) for i in ia], [(EB[j][1], EB[j][3], EB[j][4]) for j in ib])
        pa = {ia[x]: ib[y] for x, y in list(p.items()) + list(mv.items())}; moved = {ia[x] for x in mv}; q = collections.defaultdict(list)
        for j, e in enumerate(EB):
            if e[2] == 'B': q[' > '.join(_chain(EB, j))].append(j)
        for i, e in enumerate(EA):
            if e[2] == 'B' and q.get(' > '.join(_chain(EA, i))): pa[i] = q[' > '.join(_chain(EA, i))].pop(0)
    # the rows in the order of the original; an entry the rebuild alone has behind the row of the nearest paired entry in front of it
    back = {j: i for i, j in pa.items() if i not in moved}; after = collections.defaultdict(list); hit = set(pa.values()); last = None
    for j in range(len(EB)):
        if j in back: last = back[j]
        elif j not in hit: after[last].append(j)
    order = [(None, j) for j in after[None]]
    for i in range(len(EA)): order += [(i, pa.get(i))] + [(None, j) for j in after[i]]
    rows = []
    for i, j in order:
        e = EA[i] if i is not None else EB[j]; m = []
        if i is None: m.append('rebuilt only')
        elif j is None: m.append('original only')
        else:
            if e[2] == 'I' and EA[i][4] != EB[j][4]: m.append('line')
            if i in moved: m.append('moved')
            if byoff and RA[i] is not None and RB[j] is not None and RA[i] != RB[j]: m.append('extent')
        rows.append(dict(o=na.get(i), r=nb.get(j), depth=e[0], kind=e[2], callee=e[3] if e[2] == 'I' else '{}', orig=EA[i][4] if i is not None else None, rebuilt=EB[j][4] if j is not None else None,
                         at=[_entry(RA[i]) if i is not None else None, _entry(RB[j]) if j is not None else None], marks=m))
    return dict(by='offset' if byoff else 'order', n=[len(ia), len(ib)], rows=rows)

def fmt_sites(t):
    """sites(...) -> text lines: one row per entry, nested entries indented, the call line once where both sides have the same."""
    R = t['rows']
    if not R: return ['sites       no inlined call site and no lexical block on either side']
    L = ['sites       original %d | rebuilt %d inlined call site(s), paired by %s' % (t['n'][0], t['n'][1],
         'where their code begins (the bytes of the function are the same)' if t['by'] == 'offset' else 'their order (the code differs: an offset is that of its own side)')]
    short = lambda c: c.rpartition('/')[2] if c else '?'
    N = [('  ' * (r['depth'] - 1)) + r['callee'] for r in R]; w = min(max(len(x) for x in N), 56)
    C = []
    for r in R:
        if r['kind'] == 'B': C.append('')
        elif r['o'] is None: C.append('- | %s' % short(r['rebuilt']))
        elif r['r'] is None: C.append('%s | -' % short(r['orig']))
        else: C.append(short(r['orig']) if r['orig'] == r['rebuilt'] else '%s | %s' % (short(r['orig']), short(r['rebuilt'])))
    wc = max([len(x) for x in C] + [20]); AT = []
    for r in R:
        ao, ar = r['at']
        AT.append(_at(ao if ao is not None else ar) if (ao is None or ar is None or (t['by'] == 'offset' and ao == ar)) else '%s | %s' % (_at(ao), _at(ar)))
    wa = max(len(x) for x in AT)
    L.append(('  %4s %4s  %-*s  %-*s  %-*s' % ('o#', 'r#', wa, 'at' if t['by'] == 'offset' else 'at: o | r', w, 'entry', wc, 'call line: original | rebuilt')).rstrip())
    for r, n, c, at in zip(R, N, C, AT):
        L.append(('  %4s %4s  %-*s  %-*s  %-*s  %s' % (r['o'] or '-', r['r'] or '-', wa, at, w, n, wc, c, ', '.join(r['marks']))).rstrip())
    return L

def _read(A, B):
    """Two sequences of call sites (nesting, callee, file:line) read by their order -> (sites that differ, {i: j} the sites that stand at
    the same place, [i] the original alone has, [j] the rebuild alone has, {i: j} the sites at another place, how many of the sites
    at the same place have another line, how many of the moved ones). Read both ways - a site with another line may stand at its
    place, or only equal sites do (then the others have moved) - and the reading with fewer differences is taken."""
    best = None
    for like in (True, False):
        pairs = _align(A, B, like=like); pa = dict(pairs); gone = [i for i in range(len(A)) if i not in pa]; come = [j for j in range(len(B)) if j not in set(pa.values())]
        moved = {}                                       # i -> j
        for key in (lambda x: x, lambda x: x[:2]):
            for i in list(gone):
                j = next((j for j in come if key(B[j]) == key(A[i])), None)
                if j is not None: moved[i] = j; gone.remove(i); come.remove(j)
        nline = sum(1 for i, j in pairs if A[i] != B[j]); nml = sum(1 for i, j in moved.items() if A[i] != B[j])
        n = nline + len(moved) + nml + len(gone) + len(come)             # (at another place and with another line: both count)
        if best is None or n < best[0]: best = (n, pa, gone, come, moved, nline, nml)
    return best

def diff(a, b, ka=None, kb=None, exact=False):
    """Two records of one function (original a, rebuild b) -> None when their trees agree, else
    dict(calls, blocks, extents, decls (entries that differ, see the module text), kinds[...], detail[lines], dig (digest of the tree of b);
         by = 'offset' and bysite (_bysite) where the bytes are the same and the call sites were paired - and counted - by offset).
    ka / kb = the keys the function was found under (for the extents); exact: the bytes of the function are the same."""
    EA, EB = a['ents'], b['ents']; C = collections.Counter
    ia = [i for i, e in enumerate(EA) if e[2] == 'I']; ib = [i for i, e in enumerate(EB) if e[2] == 'I']
    A = [(EA[i][1], EA[i][3], EA[i][4]) for i in ia]; B = [(EB[i][1], EB[i][3], EB[i][4]) for i in ib]
    sa = [x[:2] for x in A]; sb = [x[:2] for x in B]
    out = dict(calls=0, blocks=0, extents=0, decls=0, kinds=[], detail=[]); K = out['kinds']; D = out['detail']
    line = lambda i, j: D.append('call line   %s%s  original %s | rebuilt %s' % (EA[i][3], _where(EA, i), EA[i][4] or '?', EB[j][4] or '?'))
    bs = _bysite(a, b, ka, kb) if (A != B and exact and ka is not None and kb is not None) else None
    if bs and bs['n']:
        # the same bytes: every entry has its code at the same offset on both sides, so the sites are paired by where their code
        # begins and counted as that pairing says - a site with another call line, a site at another place in the order of the
        # entries and a site without a partner one each. (The reading by order pairs the n-th with the n-th: where the order
        # differs as well it names lines that belong to other calls, and counts them.)
        out['calls'] = bs['n']; out['by'] = 'offset'; out['bysite'] = bs; D += bs['text']
        if bs['only'] != [0, 0]: K.append('inline')
        if bs['moved']: K.append('order')
        if bs['line']: K.append('line')
    elif A != B:
        # the sites that stand at the same place (the same site, or the same callee with another line); of the rest, what both sides
        # have stands at another place (with the same line, or with another one as well); what is left only one side has
        # Read both ways - a site with another line may stand at its place, or only equal sites do (then the others have moved) -
        # and the reading with fewer differences is taken: lines that all shift by one are not a new order, a stretch of calls
        # that changed places has not got new lines.
        out['calls'], pa, gone, come, moved, nline, nml = _read(A, B)
        if gone or come: K.append('inline')
        if moved: K.append('order')
        if nline or nml: K.append('line')
        if moved:
            few = lambda E, I: ' '.join('%s:%s' % (E[i][3], E[i][4].rpartition(':')[2] if E[i][4].count(':') == 1 else E[i][4]) for i in I[:14]) + (' ...' if len(I) > 14 else '')
            D.append('call order  original: %s | rebuilt: %s' % (few(EA, ia), few(EB, ib)))
        for i in range(len(A)):
            if i in moved:
                j = moved[i]
                D.append('call moved  %s  original: call site %d of %d%s | rebuilt: %d of %d' % (
                    _site(EA, ia[i]), i + 1, len(A), '' if A[i] == B[j] else ' (in the rebuild at %s)' % (B[j][2] or '?'), j + 1, len(B)))
            elif i in pa and A[i] != B[pa[i]]: line(ia[i], ib[pa[i]])
            elif i not in pa: D.append('- %s  (the original alone has it)' % _site(EA, ia[i]))
        D += ['+ %s  (the rebuild alone has it)' % _site(EB, ib[j]) for j in come]
    ba = C(' > '.join(_chain(EA, i)) for i, e in enumerate(EA) if e[2] == 'B'); bb = C(' > '.join(_chain(EB, i)) for i, e in enumerate(EB) if e[2] == 'B')
    shape = [(e[0], e[2]) for e in EA] == [(e[0], e[2]) for e in EB]
    if ba != bb:
        out['blocks'] = sum((ba - bb).values()) + sum((bb - ba).values()); K.append('block')
        for s in sorted(set(ba) | set(bb)):
            if ba[s] != bb[s]:
                inside = s[:-5] if s.endswith(' > {}') else ''
                D.append('lexical block  %s: original %d | rebuilt %d  (a nested scope that declares something - at -g1 only a function, also implicitly by a call without a prototype in sight, or a struct / union / enum type)' % (
                    'inside ' + inside if inside else 'in the scope of the function', ba[s], bb[s]))
    elif A == B and not shape:
        out['blocks'] = 1; K.append('block'); D.append('lexical block  the blocks and the call sites nest or follow each other in another way')
    nd = 0
    if a['decl'] and b['decl'] and a['decl'] != b['decl']: nd += 1; D.append('declared    (the function itself)  original %s | rebuilt %s' % (a['decl'], b['decl']))
    if bool(a.get('abs')) != bool(b.get('abs')):
        nd += 1; D.append('declared    an instance of an inline function (DW_AT_abstract_origin) in the %s only: it is inlined somewhere in that CU, and nowhere in the other' % ('original' if a.get('abs') else 'rebuild'))
    if sa == sb:
        seen = set()
        for i, j in zip(ia, ib):
            x = (EA[i][3], EA[i][5], EB[j][5])
            if x[1] and x[2] and x[1] != x[2] and x not in seen: seen.add(x); nd += 1; D.append('declared    %s  original %s | rebuilt %s' % x)
    if nd: out['decls'] = nd; K.append('decl')
    if exact and ka is not None and kb is not None and A == B and shape and ba == bb:
        for i, (x, y) in enumerate(zip(EA, EB)):
            p = _relx(x[6], ka); q = _relx(y[6], kb)
            if p is None or q is None or p == q: continue
            out['extents'] += 1; D.append('extent      %s  original %s | rebuilt %s' % (_site(EA, i) if x[2] == 'I' else 'lexical block' + _where(EA, i), _fmtx(p), _fmtx(q)))
        if out['extents']: K.append('extent')
    if not any(out[k] for k in COUNTS): return None
    out['kinds'] = [k for k in KINDS if k in K]
    out['dig'] = hashlib.sha1(repr(([(e[0], e[2], e[3], e[4], e[5], _relx(e[6], kb) if kb is not None else None) for e in EB], b['decl'], bool(b.get('abs')))).encode()).hexdigest()[:8]
    return out

def compare(orig, obj, res=None, names=None, cache=True, tables=False):
    """The scope trees of the functions of a rebuilt object (or linked file) against the original.
    res = the result of fcmp.compare_obj(orig, obj) when the caller has it (else it is computed, for names when given).
    -> None when either file has no debug information for functions, else dict(paired = functions found in the debug information of
    both files, funcs = {symbol in the rebuild: diff(...) + grade} for those that differ, unpaired = functions with an entry on one
    side only). Functions the comparer does not pair (missing, extra) and foreign copies of weak symbols are left out.
    tables: also sites = {symbol: sites(...)} - the whole table of the entries - for the functions that differ (True) or for every
    paired function that has an entry ('all')."""
    from . import fcmp
    TO = load(orig, cache=cache)
    if not TO['dwarf']: return None
    TR = load(obj)
    if not TR['dwarf']: return None
    O = fcmp.load(orig); R = fcmp.load(obj)
    if res is None: res = fcmp.compare_obj(orig, obj, names)
    out = {}; n = 0; un = 0; tabs = {}
    for x in res['funcs']:
        if 'si' not in x or x['grade'] in ('extra', 'missing') or x.get('foreign') or x.get('oaddr') is None: continue
        _, sh, v, sz, _, _ = R.syms[x['si']]; kb = (sh if R.rel else None, v & ~1); ka = (None, x['oaddr'])
        if O.rel:                                            # a relocatable original: the section of the symbol the comparer paired
            ka = next(((O.syms[i][1], x['oaddr']) for i in O.funcs.get(x['oname'], ()) if (O.syms[i][2] & ~1) == x['oaddr']), ka)
        a = TO['funcs'].get(ka); b = TR['funcs'].get(kb)
        if a is None or b is None:
            un += (a is None) != (b is None); continue
        n += 1
        exact = x['grade'] == 'match' and x.get('osize') == x.get('rsize')
        d = diff(a, b, ka, kb, exact=exact)
        if d: d['grade'] = 'renum' if x.get('renum') else x['grade']; out[x['name']] = d
        if tables and (d or (tables == 'all' and (a['ents'] or b['ents']))): tabs[x['name']] = sites(a, b, ka, kb, exact=exact)
    return dict(paired=n, funcs=out, unpaired=un, sites=tabs) if tables else dict(paired=n, funcs=out, unpaired=un)

def attach(orig, obj, res, cache=True, tables=False):
    """Put the scope comparison into a result of fcmp.compare_obj: x['scopes'] = diff(...) for every function whose tree differs and
    res['scopes'] = dict(total = totals, paired, unpaired) - what fcmp.fmt prints. Nothing is put where the files have no debug
    information for functions (-> None), or when the trees cannot be read (res['scopes_error']). tables (compare): x['sites'] = the
    whole table of the entries of a function."""
    try: sc = compare(orig, obj, res, cache=cache, tables=tables)
    except Exception as ex: res['scopes_error'] = repr(ex)[:200]; return None
    if sc is None: return None
    for x in res['funcs']:
        if x.get('name') in sc['funcs'] and 'si' in x: x['scopes'] = sc['funcs'][x['name']]
        if tables and x.get('name') in sc['sites'] and 'si' in x: x['sites'] = sc['sites'][x['name']]
    res['scopes'] = dict(total=totals(sc['funcs']), paired=sc['paired'], unpaired=sc['unpaired'])
    return sc

# ---------------------------------------------------------------- counts and text
def total(d):
    """The entries of one function that differ, over all kinds (0 for None)."""
    if not d: return 0
    return sum(d[k] for k in COUNTS) if isinstance(d, dict) else sum(d[:4])

def totals(funcs):
    """{function: diff} -> {'calls': [functions, entries], 'blocks': [...], 'extents': [...], 'decls': [...]}."""
    return {k: [sum(1 for d in funcs.values() if d[k]), sum(d[k] for d in funcs.values())] for k in COUNTS}

def add(A, B):
    """Sum of two totals (either may be None / empty)."""
    return {k: [(A or {}).get(k, [0, 0])[i] + (B or {}).get(k, [0, 0])[i] for i in (0, 1)] for k in COUNTS}

def brief(d):
    """One function in a few words: 'calls 3 (line, order) blocks 1' - d a diff dict or its short form [calls, blocks, extents, decls, kinds, ...]."""
    if not d: return ''
    c = [d[k] for k in COUNTS] if isinstance(d, dict) else list(d[:4]); kinds = d['kinds'] if isinstance(d, dict) else d[4]
    ck = [k for k in kinds if k in ('line', 'order', 'inline')]
    out = []
    if c[0]: out.append('calls %d%s' % (c[0], ' (%s)' % ', '.join(ck) if ck else ''))
    if c[1]: out.append('blocks %d' % c[1])
    if c[3]: out.append('decls %d' % c[3])
    if c[2]: out.append('extents %d' % c[2])
    return ' '.join(out)

def short(d):
    """The form a compile result keeps of one function: [calls, blocks, extents, decls, kinds, digest]."""
    return [d['calls'], d['blocks'], d['extents'], d['decls'], d['kinds'], d['dig']]

def cells(T):
    """totals -> ('F/N' of the call sites, 'b/d/x' = functions whose blocks / declarations / extents differ) for a table; '-' without totals."""
    if not T: return '-', '-'
    return '%d/%d' % tuple(T['calls']), '%d/%d/%d' % (T['blocks'][0], T['decls'][0], T['extents'][0])

def summary(T, paired=None):
    """totals -> one line."""
    c, b, x, d = (T[k] for k in COUNTS)
    if not any(v[1] for v in T.values()): return 'debug scopes: as in the original%s' % ('' if paired is None else ' (%d function(s) with debug entries on both sides)' % paired)
    return 'debug scopes: inline call sites differ in %d function(s) (%d site(s)), lexical blocks in %d (%d), declaration lines in %d (%d), extents in %d (%d)%s' % (
        c[0], c[1], b[0], b[1], d[0], d[1], x[0], x[1], '' if paired is None else '  - of %d function(s) with debug entries on both sides' % paired)

if __name__ == '__main__':
    a = [x for x in sys.argv[1:] if not x.startswith('-')]
    if len(a) < 2: print(__doc__); sys.exit(1)
    full = '--sites' in sys.argv
    r = compare(a[0], a[1], names=a[2:] or None, cache=False, tables=('all' if a[2:] else True) if full else False)
    if r is None: print('no debug information for functions in one of the files'); sys.exit(0)
    for f in sorted(set(r['funcs']) | set(r.get('sites') or ())):
        d = r['funcs'].get(f)
        print('%-48s %-6s %s' % (f, d['grade'], brief(d)) if d else '%-48s (debug scopes as in the original)' % f)
        for l in (lines(d) if full else lines(d)[:DETAIL]) if d else (): print('      ' + l)
        for l in fmt_sites(r['sites'][f]) if full and f in r['sites'] else (): print('      ' + l)
    print(summary(totals(r['funcs']), r['paired']))
