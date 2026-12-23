"""secdiff - where two linked files differ when their functions do not say: section by section, and what kind of difference it is.

`recoder status` grades functions (fcmp) and compares the SHA-256 of the linked file. A unit can have every function at `match`
and still not be the original: the comparer reads a relocated word by what it points to, so a string that stands at another
place of `.rodata` (the same strings, another order), a stub of the linker at another place, another build-id are all
invisible to it. This module reads the two files and says where the bytes differ:

  diff(original, rebuilt)   -> dict(
      secs = [dict(name, osize, rsize, differ (bytes that differ, place by place over the common length, plus the bytes one
              side has more), first (offset of the first difference in the section), addr (its address when the section is
              loaded), runs (stretches of differing bytes; None when the sizes differ - everything behind the first
              difference may only be shifted), syms = [[symbol of the rebuild that holds differing bytes, bytes]] (loaded
              sections of one size: functions and objects by address), kind ('' | 'debug' | 'symbols' | 'build-id' | 'code'
              | 'data'))] - the sections whose bytes are not the same, in the order of the file,
      only_orig / only_rebuilt = [names of sections one side only has],
      headers = bytes outside every section that differ (ELF header, program headers, section headers; None: other sizes),
      buildid = [original, rebuilt] (hex; None: neither has a .note.gnu.build-id) and buildid_only = no other section differs,
      strings = None | dict(n (strings of `.rodata` both files have), same_set (the two hold the same strings, counted),
              moved = [dict(s, by (places further back +, to the front -), addr (in the rebuild), refs = [functions of the
              rebuild that reference it])] - the fewest strings that stand at another place among the others than in the
              original -, nmoved, only_orig = [strings], only_rebuilt = [strings]),
      stubs = None | dict(orig = [names in the order of their addresses], rebuilt = [...], same_set, same_order) - the
              stubs the linker wrote (layout.is_glue: `__f_from_thumb`, veneers),
      kinds = [what the difference is made of, one clause each - the summary])
  summary(d)                one line for the default output of `recoder status`
  lines(d)                  the sections one by one, for `status -v`

Nothing here compiles or links; the files are only read (pyelftools)."""
import struct, bisect

VERSION = 1
MIN_STR = 4            # a run of printable bytes ended by NUL counts as a string from this length on (three printable bytes and a NUL are as often an address)
NEAR = 16              # how many halfwords / words behind a movw its movt is looked for (the scheduler may put instructions between the two)
CAP = 200000           # differing offsets kept per section (to hand them to symbols)

def _kind(name, flags):
    if name == '.note.gnu.build-id': return 'build-id'
    if name.startswith(('.debug', '.stab', '.comment', '.ARM.attributes')): return 'debug'
    if name in ('.symtab', '.strtab', '.shstrtab', '.dynsym', '.dynstr', '.hash', '.gnu.hash', '.gnu.version', '.gnu.version_r'): return 'symbols'
    if flags & 4: return 'code'
    return 'data' if flags & 2 else ''

def _bytes_diff(a, b):
    """Two byte strings -> (bytes that differ over the common length, offset of the first difference | None, [offsets that
    differ] up to CAP, stretches of differing bytes)."""
    n = min(len(a), len(b)); cnt = 0; first = None; offs = []; runs = 0; last = -2
    for p in range(0, n, 4096):
        x = a[p:min(p + 4096, n)]; y = b[p:min(p + 4096, n)]
        if x == y: continue
        for i in range(len(x)):
            if x[i] != y[i]:
                q = p + i; cnt += 1
                if first is None: first = q
                if q != last + 1: runs += 1
                last = q
                if len(offs) < CAP: offs.append(q)
    if first is None and len(a) != len(b): first = n
    return cnt, first, offs, runs

def _secs(e):
    out = {}; order = []
    for s in e.iter_sections():
        if not s.name or s.name in out: continue
        out[s.name] = s; order.append(s.name)
    return out, order

def _symspans(e):
    """Functions and objects of a file that have a size -> sorted [(address, size, name)]."""
    st = e.get_section_by_name('.symtab'); out = []
    for s in (st.iter_symbols() if st is not None else ()):
        ty = s['st_info']['type']
        if ty not in ('STT_FUNC', 'STT_OBJECT') or not s['st_size'] or s['st_shndx'] == 'SHN_UNDEF' or not s.name: continue
        out.append(((s['st_value'] & ~1) if ty == 'STT_FUNC' else s['st_value'], s['st_size'], s.name, ty == 'STT_FUNC'))
    out.sort()
    return out

def _owner(spans, keys, a, funcs=False):
    k = bisect.bisect_right(keys, a) - 1
    while k >= 0 and k > bisect.bisect_right(keys, a) - 6:                # (symbols at one address, or one inside another: the first that holds it)
        ad, sz, n, isf = spans[k]
        if ad <= a < ad + sz and (isf or not funcs): return n
        k -= 1
    return None

def strings_of(data, base=0):
    """The strings of a section: runs of printable bytes of MIN_STR or more that end in NUL -> [(address, text)]."""
    out = []; p = 0; n = len(data)
    while p < n:
        q = data.find(b'\0', p)
        if q < 0: break
        if q - p >= MIN_STR:
            s = data[p:q]
            if all(32 <= c < 127 or c in (9, 10, 13) for c in s): out.append((base + p, s.decode('ascii')))
        p = q + 1
    return out

def _numbered(seq):
    seen = {}; out = []
    for s in seq:
        seen[s] = seen.get(s, 0) + 1; out.append((s, seen[s]))
    return out

def _lis(seq):
    tails = []; idx = []; prev = [-1] * len(seq)
    for i, v in enumerate(seq):
        k = bisect.bisect_left(tails, v)
        if k == len(tails): tails.append(v); idx.append(i)
        else: tails[k] = v; idx[k] = i
        prev[i] = idx[k - 1] if k else -1
    keep = set(); i = idx[-1] if idx else -1
    while i >= 0: keep.add(i); i = prev[i]
    return keep

def string_order(so, sr):
    """Two lists [(address, text)] - the strings of the original and of the rebuild in the order they stand in -> dict(n,
    same_set, moved = [dict(s, by, addr)] (the fewest strings of the rebuild that stand at another place among the strings
    both have), nmoved, only_orig, only_rebuilt); None when the two lists are the same."""
    A = _numbered([s for _, s in so]); B = _numbered([s for _, s in sr])
    if A == B: return None
    sa, sb = set(A), set(B); a = [x for x in A if x in sb]; pos = {x: k for k, x in enumerate(a)}
    bi = [(i, x) for i, x in enumerate(B) if x in sa]; keep = _lis([pos[x] for _, x in bi])
    moved = [dict(s=x[0], by=k - pos[x], addr=sr[i][0]) for k, (i, x) in enumerate(bi) if k not in keep]
    return dict(n=len(a), same_set=sa == sb, moved=moved[:40], nmoved=len(moved), only_orig=[x[0] for x in A if x not in sb][:20], only_rebuilt=[x[0] for x in B if x not in sa][:20],
                n_only=[sum(1 for x in A if x not in sb), sum(1 for x in B if x not in sa)])

def refs_to(e, addrs, spans=None):
    """Which functions of a linked ARM file reference the addresses addrs -> {address: [function names]}: a word of a loaded
    section that holds the address (a literal pool, a table of pointers), or a movw / movt pair - Thumb-2 or ARM - that
    builds it. The code is scanned as both encodings at every even offset: only a match with one of the addresses counts."""
    want = set(addrs); out = {a: [] for a in want}
    if not want: return out
    spans = spans if spans is not None else _symspans(e); keys = [x[0] for x in spans]
    def note(a, at):
        n = _owner(spans, keys, at, funcs=True) or _owner(spans, keys, at) or '(no symbol, %#x)' % at
        if n not in out[a]: out[a].append(n)
    for s in e.iter_sections():
        if not s['sh_flags'] & 2 or s['sh_type'] == 'SHT_NOBITS' or not s['sh_size']: continue
        d = s.data(); base = s['sh_addr']; n = len(d) & ~3
        for i, w in enumerate(struct.unpack('<%dI' % (n // 4), d[:n])):
            if w in want: note(w, base + 4 * i)
        if not s['sh_flags'] & 4: continue
        h = struct.unpack('<%dH' % (len(d) // 2), d[:len(d) & ~1]); nh = len(h); low = {x & 0xffff for x in want}
        imm = lambda x, y: ((x & 0xf) << 12) | (((x >> 10) & 1) << 11) | (((y >> 12) & 7) << 8) | (y & 0xff)
        for i in range(nh - 1):                                   # Thumb-2: movw rd, #lo16 ... movt rd, #hi16
            a = h[i]
            if a & 0xfbf0 != 0xf240: continue
            b = h[i + 1]
            if b & 0x8000: continue
            lo = imm(a, b)
            if lo not in low: continue
            rd = (b >> 8) & 0xf
            for j in range(i + 2, min(i + 2 + NEAR, nh - 1)):
                c, e2 = h[j], h[j + 1]
                if c & 0xfbf0 == 0xf2c0 and not e2 & 0x8000 and (e2 >> 8) & 0xf == rd:
                    v = lo | (imm(c, e2) << 16)
                    if v in want: note(v, base + 2 * i)
                    break
        w = struct.unpack('<%dI' % (n // 4), d[:n]); nw = len(w)
        for i in range(nw - 1):                                   # ARM: movw rd, #lo16 ... movt rd, #hi16
            a = w[i]
            if a & 0x0ff00000 != 0x03000000: continue
            lo = ((a >> 16) & 0xf) << 12 | (a & 0xfff)
            if lo not in low: continue
            for j in range(i + 1, min(i + 1 + NEAR, nw)):
                b = w[j]
                if b & 0x0ff00000 == 0x03400000 and (a >> 12) & 0xf == (b >> 12) & 0xf:
                    v = lo | ((((b >> 16) & 0xf) << 12 | (b & 0xfff)) << 16)
                    if v in want: note(v, base + 4 * i)
                    break
    return out

def diff(orig, rebuilt):
    """-> the dict the module text describes; None when one of the files is no ELF file."""
    from elftools.elf.elffile import ELFFile
    from elftools.common.exceptions import ELFError
    from . import layout
    try:
        with open(orig, 'rb') as fo, open(rebuilt, 'rb') as fr:
            eo = ELFFile(fo); er = ELFFile(fr); So, oo = _secs(eo); Sr, orr = _secs(er)
            spans = _symspans(er); keys = [x[0] for x in spans]; secs = []; covered = [[], []]
            for n in orr:
                r = Sr[n]
                if n not in So: continue
                o = So[n]
                if o['sh_type'] == 'SHT_NOBITS' or r['sh_type'] == 'SHT_NOBITS':
                    if o['sh_size'] != r['sh_size']: secs.append(dict(name=n, osize=o['sh_size'], rsize=r['sh_size'], differ=0, first=None, addr=None, runs=None, syms=[], kind=_kind(n, r['sh_flags']), nobits=True))
                    continue
                covered[0].append((o['sh_offset'], o['sh_size'])); covered[1].append((r['sh_offset'], r['sh_size']))
                a = o.data(); b = r.data()
                if a == b: continue
                cnt, first, offs, runs = _bytes_diff(a, b); same = len(a) == len(b); syms = []
                if same and r['sh_flags'] & 2:
                    by = {}
                    for q in offs:
                        nm = _owner(spans, keys, r['sh_addr'] + q)
                        by[nm] = by.get(nm, 0) + 1
                    syms = sorted(([k or '(no symbol)', v] for k, v in by.items()), key=lambda x: -x[1])[:12]
                secs.append(dict(name=n, osize=len(a), rsize=len(b), differ=cnt + abs(len(a) - len(b)), first=first, addr=(r['sh_addr'] + first) if (r['sh_flags'] & 2 and first is not None) else None,
                                 runs=runs if same else None, syms=syms, kind=_kind(n, r['sh_flags'])))
            out = dict(secs=secs, only_orig=[n for n in oo if n not in Sr], only_rebuilt=[n for n in orr if n not in So], headers=None, buildid=None, buildid_only=False, strings=None, stubs=None)
            # outside the sections: the headers of the file
            fo.seek(0); fr.seek(0); A = fo.read(); B = fr.read()
            if len(A) == len(B) and sorted(covered[0]) == sorted(covered[1]):
                mask = bytearray(len(A))
                for off, sz in covered[0]: mask[off:off + sz] = b'\1' * sz
                out['headers'] = sum(1 for i in range(len(A)) if not mask[i] and A[i] != B[i]) if A != B else 0
            bo, br = So.get('.note.gnu.build-id'), Sr.get('.note.gnu.build-id')
            if bo is not None or br is not None:
                hx = lambda s: s.data()[16:].hex() if s is not None else None
                out['buildid'] = [hx(bo), hx(br)]; out['buildid_only'] = bool(secs) and all(s['name'] == '.note.gnu.build-id' for s in secs) and not out['headers']
            ro, rr = So.get('.rodata'), Sr.get('.rodata')
            if ro is not None and rr is not None and ro.data() != rr.data():
                so = strings_of(ro.data(), ro['sh_addr']); sr = strings_of(rr.data(), rr['sh_addr'])
                st = string_order(so, sr)
                if st is not None:
                    try:
                        rf = refs_to(er, [m['addr'] for m in st['moved'][:12]], spans)
                        for m in st['moved'][:12]: m['refs'] = rf.get(m['addr'], [])[:6]
                    except Exception: pass
                    out['strings'] = st
            no = [n for _, n in sorted(((s[0], s[2]) for s in _symspans_all(eo) if layout.is_glue(s[2])))]
            nr = [n for _, n in sorted(((s[0], s[2]) for s in _symspans_all(er) if layout.is_glue(s[2])))]
            if no or nr: out['stubs'] = dict(orig=no[:40], rebuilt=nr[:40], same_set=sorted(no) == sorted(nr), same_order=no == nr, n=[len(no), len(nr)])
            out['kinds'] = _kinds(out)
            return out
    except (ELFError, OSError, struct.error): return None

def _symspans_all(e):
    return [s for s in _symspans(e) if s[3]]

def _kinds(d):
    """The clauses of the summary: what the difference is made of."""
    K = []; secs = {s['name']: s for s in d['secs']}
    st = d.get('strings')
    if st:
        if st['nmoved']:
            m = st['moved'][0]
            K.append('.rodata: %s in another order - %d moved (%s %+d%s%s)' % ('the same strings' if st['same_set'] else 'strings', st['nmoved'], _q(m['s']), m['by'], ', referenced by %s' % ', '.join(_nm(x) for x in m['refs'][:3]) if m.get('refs') else '', ' ...' if st['nmoved'] > 1 else ''))
        if not st['same_set']:
            K.append('.rodata: other strings - %d only in the original%s, %d only in the rebuild%s' % (st['n_only'][0], ' (%s)' % _q(st['only_orig'][0]) if st['only_orig'] else '', st['n_only'][1], ' (%s)' % _q(st['only_rebuilt'][0]) if st['only_rebuilt'] else ''))
    sb = d.get('stubs')
    if sb and not sb['same_order']:
        if sb['same_set']: K.append('stubs of the linker in another order: %s (original: %s)' % (' '.join(sb['rebuilt'][:6]), ' '.join(sb['orig'][:6])))
        else: K.append('other stubs of the linker: %d (original %d)' % (sb['n'][1], sb['n'][0]))
    if d.get('buildid') and d['buildid'][0] != d['buildid'][1]:
        K.append('build-id differs%s' % (' and nothing else does: the bytes of the sections are the original\'s - the id is a digest the linker takes over its input, so what went into the link differs in something no section keeps (the link line, a path, the order or the bytes of an input)' if d.get('buildid_only') else ' (a digest of the link: it follows every other difference)'))
    return K

def _nm(n):
    """A symbol as the source names it (`Class::method`, `f`)."""
    try:
        from . import layout; return layout._short(n)
    except Exception: return n

def _q(s, n=40):
    t = s.replace('\\', '\\\\').replace('\n', '\\n').replace('\t', '\\t').replace('\r', '\\r')
    return '"%s%s"' % (t[:n], '...' if len(t) > n else '')

def _sec_text(s, syms=3):
    if s.get('nobits'): return '%s size %#x (original %#x)' % (s['name'], s['rsize'], s['osize'])
    t = '%s %d B' % (s['name'], s['differ'])
    if s['osize'] != s['rsize']: t += ' (size %+d: from +%#x on the bytes may only be shifted)' % (s['rsize'] - s['osize'], s['first'] or 0)
    else:
        t += ' (%sfirst at +%#x%s' % ('%d stretch%s, ' % (s['runs'], '' if s['runs'] == 1 else 'es') if s['runs'] else '', s['first'] or 0, ' = %#x' % s['addr'] if s['addr'] is not None else '')
        if s['syms']: t += '; in %s%s' % (', '.join('%s %d' % (_nm(n)[:40], c) for n, c in s['syms'][:syms]), ' ...' if len(s['syms']) > syms else '')
        t += ')'
    return t

def summary(d, show=4):
    """One line: the sections whose bytes differ (the loaded ones first), then what kind of difference it is."""
    if d is None: return ''
    rank = {'code': 0, 'data': 1, '': 2, 'build-id': 3, 'symbols': 4, 'debug': 5}
    S = sorted(d['secs'], key=lambda s: rank.get(s['kind'], 2)); sized = [s for s in S if s['osize'] != s['rsize']]
    if any(s['kind'] in ('code', 'data') for s in sized):         # a loaded section of another size: what stands behind it has other addresses - the sections that differ by that are not listed one by one
        parts = ['sections of another size: %s%s' % (', '.join('%s %+d' % (s['name'], s['rsize'] - s['osize']) for s in sized[:6]), ' ...' if len(sized) > 6 else ''),
                 '%d more section(s) differ (the addresses behind a loaded section of another size are shifted: mostly a consequence)' % (len(S) - len(sized))] if len(S) > len(sized) else ['sections of another size: %s' % ', '.join('%s %+d' % (s['name'], s['rsize'] - s['osize']) for s in sized[:6])]
    else:
        parts = [_sec_text(s, 2) for s in S[:show]]
        if len(S) > show: parts.append('+%d more section(s): %s' % (len(S) - show, ', '.join('%s %d' % (s['name'], s['differ']) for s in S[show:show + 6])))
    if d.get('headers'): parts.append('headers %d B' % d['headers'])
    for k in ('only_orig', 'only_rebuilt'):
        if d.get(k): parts.append('sections %s: %s' % ('only in the original' if k == 'only_orig' else 'only in the rebuild', ', '.join(d[k][:4])))
    if not parts: return 'no section differs' + ('; headers %d B' % d['headers'] if d.get('headers') else '')
    return ('' if parts[0].startswith('sections of another size') else 'bytes differ in ') + ', '.join(parts) + ('; ' + '; '.join(d['kinds']) if d.get('kinds') else '')

def lines(d, show=12):
    """The sections one by one, then the strings that moved, the stubs and the build-id (`status -v`)."""
    if d is None: return []
    L = ['%-18s %s' % (s['kind'] or '-', _sec_text(s, 6)) for s in d['secs']]
    if d.get('headers'): L.append('%-18s %d B differ outside the sections (ELF header, program headers, section headers)' % ('headers', d['headers']))
    for k, w in (('only_orig', 'only in the original'), ('only_rebuilt', 'only in the rebuild')):
        if d.get(k): L.append('%-18s sections %s: %s' % ('-', w, ', '.join(d[k][:8])))
    st = d.get('strings')
    if st:
        if st['same_set']: L.append('%-18s the same %d strings, %d at another place among the others than in the original:' % ('.rodata strings', st['n'], st['nmoved']))
        else: L.append('%-18s %d strings both have, %d only in the original (%s), %d only in the rebuild (%s); %d at another place:' % ('.rodata strings', st['n'], st['n_only'][0], ', '.join(_q(x, 24) for x in st['only_orig'][:3]), st['n_only'][1], ', '.join(_q(x, 24) for x in st['only_rebuilt'][:3]), st['nmoved']))
        for m in st['moved'][:show]: L.append('%-18s   %s %+d  at %#x%s' % ('', _q(m['s'], 60), m['by'], m['addr'], '  referenced by %s' % ', '.join(_nm(x) for x in m['refs']) if m.get('refs') else ''))
        if st['nmoved'] > show: L.append('%-18s   ... +%d' % ('', st['nmoved'] - show))
    sb = d.get('stubs')
    if sb and not sb['same_order']:
        L.append('%-18s rebuild : %s' % ('linker stubs', ' '.join(sb['rebuilt'][:show])))
        L.append('%-18s original: %s   (no source line moves them: the order the linker meets the branches that need them - the order of its inputs, the link line)' % ('', ' '.join(sb['orig'][:show])))
    if d.get('buildid') and d['buildid'][0] != d['buildid'][1]: L.append('%-18s %s (original %s)%s' % ('build-id', d['buildid'][1] or '-', d['buildid'][0] or '-', ' - the only difference' if d.get('buildid_only') else ''))
    return L
