"""dies - the order of the entries of the debug information (.debug_info), per compilation unit, against the original.

Two builds can agree in every function, every line row and every scope tree and still not be the same file: the entries
that stand directly below a compilation unit - the abstract instance of each function that was inlined somewhere (written when
the compiler first inlines it: their order is the order in which the early passes came to the functions), the functions with
code, variables, types - stand in another order. Their sizes are the same, so no section size says it; the offsets inside
`.debug_info` (DW_AT_abstract_origin, DW_AT_sibling) and with them the bytes of the section differ. This module reads that order:

  units(path)                 the compilation units of a file -> [dict(name (DW_AT_name), base (its file name), dies = [labels],
                              kinds = {label: 'abstract' | 'concrete' | 'decl' | tag})] - a label is `name` for a function
                              (`@name`: the code of an inline function, by its abstract instance; `^name`: by its declaration),
                              `tag:name` for anything else; a label that stands several times in a unit is numbered (`name#2`)
  compare(original, rebuilt)  unit by unit (paired by name; an object file: with the unit of the original that has its name)
                              -> dict(cus, dies, dist, abs, differ = {unit: dict(n, dist, abs, moved = [dict(die, by, kind)]
                              - the fewest entries that stand at another place among the others than in the original (by:
                              places further back +, to the front -) -, only_orig = [labels], only_rebuilt = [labels])},
                              state = {unit: [dist, digest of its order, abs]}, unpaired = [units of the rebuild the
                              original has not]) or None when one of the files has no debug information to read.
                              dist counts every entry out of place; abs the abstract instances alone, compared among
                              themselves (moved, or on one side only) - the part that follows from nothing but the order
                              the compiler inlines in: where a function with code stands, and whether it is there at all,
                              is what the function comparer and the order of the functions say
  state(original, rebuilt)    the part of compare a result keeps (dist, abs, cus, state, first = the first entries out of place)
  delta(before, after)        two states -> dict(away = [units whose abstract instances end further from the order of the
                              original - what an edit is held to], closer = [...], changed = [units with another order])
  text(c) / lines(c)          one line / the units that differ, with the entries by name
  side(original, rebuilt, unit)   one unit entry by entry where the two orders differ, aligned

Nothing here compiles; the files are only read (pyelftools)."""
import os, hashlib

VERSION = 2            # form of state() (2: the abstract instances counted apart - state[unit][2], abs)

_UNITS = {}

def _str(v):
    return v.decode('utf-8', 'replace') if isinstance(v, bytes) else str(v)

def _name(d, depth=0):
    """What an entry is called: its DW_AT_name - else that of the entry it is an instance of (`@name`: DW_AT_abstract_origin) or
    the definition of (`^name`: DW_AT_specification), else for a type without a name `>` and the name of the type it is made of."""
    a = d.attributes
    if 'DW_AT_name' in a: return _str(a['DW_AT_name'].value)
    if depth < 6:
        for k, pre in (('DW_AT_abstract_origin', '@'), ('DW_AT_specification', '^'), ('DW_AT_type', '>')):
            if k in a:
                try: return pre + _name(d.get_DIE_from_attribute(k), depth + 1)
                except Exception: return pre + '?'
    return ''

def _kind(d):
    a = d.attributes; tag = (d.tag if isinstance(d.tag, str) else 'DW_TAG_%s' % d.tag).replace('DW_TAG_', '')
    if tag == 'subprogram':
        if 'DW_AT_inline' in a: return 'abstract'
        if 'DW_AT_abstract_origin' in a: return 'concrete'
        if 'DW_AT_declaration' in a: return 'decl'
    return tag

def _read(path):
    from elftools.elf.elffile import ELFFile
    out = []
    with open(path, 'rb') as f:
        e = ELFFile(f)
        if not e.has_dwarf_info(): return None
        dw = e.get_dwarf_info()
        for cu in dw.iter_CUs():
            top = cu.get_top_DIE(); name = _str(top.attributes['DW_AT_name'].value) if 'DW_AT_name' in top.attributes else '?'
            seen = {}; dies = []; kinds = {}
            for c in top.iter_children():
                k = _kind(c); n = _name(c); lab = n if k in ('abstract', 'concrete', 'decl', 'subprogram') else '%s:%s' % (k, n)
                seen[lab] = seen.get(lab, 0) + 1
                if seen[lab] > 1: lab = '%s#%d' % (lab, seen[lab])
                dies.append(lab); kinds[lab] = k
            out.append(dict(name=name, base=os.path.basename(name), dies=dies, kinds=kinds))
    return out or None

def units(path):
    """The compilation units of a file with the entries directly below each (see the module text); None when the file has no
    debug information or is no ELF file. Kept per (path, size, time of the file)."""
    try: st = os.stat(path)
    except OSError: return None
    k = (os.path.abspath(path), st.st_size, st.st_mtime_ns)
    if k not in _UNITS:
        try: u = _read(path)
        except Exception: u = None
        while len(_UNITS) >= 8: _UNITS.pop(next(iter(_UNITS)))
        _UNITS[k] = u
    return _UNITS[k]

def _lis(seq):
    from .layout import _lis as f
    return f(seq)

def seq_diff(a, b, kinds=None):
    """Two orders of labels - a the original's, b the rebuild's -> dict(n = labels both have, moved = [dict(die, by, kind)] the
    fewest labels that stand at another place among the others (in the order of the rebuild), only_orig, only_rebuilt, dist,
    kinds = {label: kind} of the labels one side only has)."""
    sb = set(b); sa = set(a); x = [n for n in a if n in sb]; y = [n for n in b if n in sa]; kinds = kinds or {}
    moved = []
    if x != y:
        pos = {n: k for k, n in enumerate(x)}; keep = _lis([pos[n] for n in y])
        moved = [dict(die=n, by=k - pos[n], kind=kinds.get(n, '')) for k, n in enumerate(y) if k not in keep]
    oo = [n for n in a if n not in sb]; orb = [n for n in b if n not in sa]
    return dict(n=len(x), moved=moved, only_orig=oo, only_rebuilt=orb, dist=len(moved) + len(oo) + len(orb), kinds={n: kinds.get(n, '') for n in oo + orb})

def _pairs(O, R):
    """The units of the rebuild R with the unit of the original O each stands for -> [(unit of R, unit of O | None)]: the same
    name in the same turn among the units of that name (a library member that is linked in several times); a unit whose name
    the original does not have by the file name, when one unit of the original alone has it (an object compiled elsewhere)."""
    by = {}; bybase = {}
    for u in O: by.setdefault(u['name'], []).append(u); bybase.setdefault(u['base'], []).append(u)
    turn = {}; out = []
    for u in R:
        k = turn.get(u['name'], 0); turn[u['name']] = k + 1; c = by.get(u['name'])
        if c: out.append((u, c[k] if k < len(c) else None)); continue
        c = bybase.get(u['base']) or []
        out.append((u, c[0] if len(c) == 1 else None))
    return out

def _abstract(u):
    """The abstract instances of a unit, in their order."""
    return [x for x in u['dies'] if u['kinds'].get(x) == 'abstract']

def compare(orig, rebuilt):
    """The order of the entries below each compilation unit of `rebuilt` (a linked file or one object) against the original
    (see the module text). None when either file has no debug information that can be read."""
    O = units(orig); R = units(rebuilt)
    if not O or not R: return None
    out = dict(cus=0, dies=0, dist=0, abs=0, differ={}, state={}, unpaired=[]); seen = {}
    for u, o in _pairs(O, R):
        if o is None: out['unpaired'].append(u['base']); continue
        key = u['base']; seen[key] = seen.get(key, 0) + 1
        if seen[key] > 1: key = '%s#%d' % (key, seen[key])
        d = seq_diff(o['dies'], u['dies'], dict(o['kinds'], **u['kinds']))
        d['abs'] = seq_diff(_abstract(o), _abstract(u))['dist'] if d['dist'] else 0          # (the abstract instances among themselves)
        out['cus'] += 1; out['dies'] += len(u['dies']); out['dist'] += d['dist']; out['abs'] += d['abs']
        out['state'][key] = [d['dist'], hashlib.sha1('\n'.join(u['dies']).encode('utf-8', 'replace')).hexdigest()[:12], d['abs']]
        if d['dist']: out['differ'][key] = d
    return out

def _first(c, n=6):
    """The first entries that differ, by name: [[unit, label, by | 'original only' | 'rebuild only', kind]]."""
    out = []
    for cu, d in c['differ'].items():
        out += [[cu, m['die'], m['by'], m['kind']] for m in d['moved']] + [[cu, x, 'original only', d['kinds'].get(x, '')] for x in d['only_orig']] + [[cu, x, 'rebuild only', d['kinds'].get(x, '')] for x in d['only_rebuilt']]
    out.sort(key=lambda f: f[3] != 'abstract')                   # (the abstract instances in front: they are what an edit is held to)
    return out[:n]

def state(orig, rebuilt, only=None):
    """What a build result keeps of compare(): dict(v, cus, dist, abs, state = {unit: [dist, digest of its order, abs]}, differ =
    {unit: [moved, original only, rebuild only]}, first = [[unit, label, by, kind]] the first entries out of place - the
    abstract instances in front) - None when there is nothing to compare. only: the units to keep (by file name, with or without its ending) - the others are left out."""
    try: c = compare(orig, rebuilt)
    except Exception: c = None
    if c is None or not c['cus']: return None
    if only is not None:
        want = set(only) | {os.path.splitext(x)[0] for x in only}
        keep = {k for k in c['state'] if k in want or os.path.splitext(k.split('#')[0])[0] in want}
        c['state'] = {k: v for k, v in c['state'].items() if k in keep}; c['differ'] = {k: v for k, v in c['differ'].items() if k in keep}
        c['cus'] = len(c['state']); c['dist'] = sum(v[0] for v in c['state'].values()); c['abs'] = sum(v[2] for v in c['state'].values())
    return dict(v=VERSION, cus=c['cus'], dist=c['dist'], abs=c['abs'], state=c['state'], first=_first(c),
                differ={k: [len(d['moved']), len(d['only_orig']), len(d['only_rebuilt'])] for k, d in c['differ'].items()})

def _abs(v):
    """The abstract-instance figure of a unit of a state (a state kept before it was counted: every entry)."""
    return v[2] if len(v) > 2 else v[0]

def delta(b, a):
    """Two states (state(): before b, after a) -> dict(away = [units whose abstract instances end further from the order of
    the original's - what an edit is held to], closer = [units where they, or the entries as a whole, end closer], changed =
    [units whose order is another one], before, after = the sums over every entry, abs = [before, after] the sums over the
    abstract instances) - None when either is missing."""
    if not b or not a or 'state' not in b or 'state' not in a: return None
    away = []; closer = []; changed = []
    for cu, v in a['state'].items():
        p = b['state'].get(cu)
        if p is None: continue
        if p[1] != v[1]: changed.append(cu)
        if _abs(v) > _abs(p): away.append(cu)
        elif _abs(v) < _abs(p) or v[0] < p[0]: closer.append(cu)
    S = lambda s_: sum(_abs(v) for v in s_['state'].values())
    return dict(away=away, closer=closer, changed=changed, before=b.get('dist', 0), after=a.get('dist', 0), abs=[S(b), S(a)])

def _by(x): return ('%+d' % x) if isinstance(x, int) else x

def first_text(first, n=5, cu=True):
    return ', '.join('%s%s %s%s' % ('%s: ' % f[0] if cu else '', f[1][:40], _by(f[2]), ' (abstract instance)' if f[3] == 'abstract' else '') for f in first[:n])

def text(s, show=5):
    """One line for a state: `in the order of the original (N entries of M units)` or the entries out of place by name."""
    if not s: return ''
    if not s['dist']: return 'the entries of .debug_info stand in the order of the original (%d unit(s) compared)' % s['cus']
    return '%d entr%s of .debug_info not at the place of the original in %d of %d unit(s): %s%s' % (s['dist'], 'y' if s['dist'] == 1 else 'ies', len(s['differ']), s['cus'],
                                                                                       first_text(s['first'], show), ' ...' if s['dist'] > min(show, len(s['first'])) else '')

def away_text(b, a, dl=None):
    """What moved away between two states, for a rejection: `main.c 0 -> 2 abstract instances out of place (memcpy -12, ...)`."""
    dl = dl or delta(b, a)
    if not dl: return ''
    mine = lambda cu: [f for f in a.get('first') or () if f[0] == cu and f[3] in ('abstract', '')]
    return ', '.join('%s %d -> %d abstract instance(s) of .debug_info out of place%s' % (cu, _abs(b['state'][cu]), _abs(a['state'][cu]),
                     (' (%s)' % first_text(mine(cu), 4, cu=False)) if mine(cu) else '') for cu in dl['away'])

def lines(c, show=12):
    """compare() as text lines: per unit that differs the entries out of place, by name."""
    L = []
    for cu, d in c['differ'].items():
        L.append('%s: %d of %d entries the two have stand at another place%s%s%s' % (cu, len(d['moved']), d['n'], ', %d only in the original' % len(d['only_orig']) if d['only_orig'] else '',
                                                                                 ', %d only in the rebuild' % len(d['only_rebuilt']) if d['only_rebuilt'] else '',
                                                                                 ' - %d abstract instance(s) among them' % d['abs'] if d.get('abs') and d['abs'] != d['dist'] else ''))
        for m in d['moved'][:show]: L.append('    %-44s %+d%s' % (m['die'][:44], m['by'], '   abstract instance (written when the function is first inlined)' if m['kind'] == 'abstract' else ('   ' + m['kind'] if m['kind'] else '')))
        if len(d['moved']) > show: L.append('    ... %d more' % (len(d['moved']) - show))
        nm = lambda x: x[:40] + (' (%s)' % {'abstract': 'abstract instance', 'concrete': 'code of an inline function', 'decl': 'declaration'}.get(d['kinds'].get(x), d['kinds'].get(x)) if d['kinds'].get(x) in ('abstract', 'concrete', 'decl') else '')
        if d['only_orig']: L.append('    only in the original: %s%s' % (', '.join(nm(x) for x in d['only_orig'][:show]), ' ...' if len(d['only_orig']) > show else ''))
        if d['only_rebuilt']: L.append('    only in the rebuild: %s%s' % (', '.join(nm(x) for x in d['only_rebuilt'][:show]), ' ...' if len(d['only_rebuilt']) > show else ''))
    return L

def side(orig, rebuilt, cu, around=3):
    """The entries of one unit side by side where the two orders differ, aligned (an entry one side only has stands against
    nothing), with `around` entries of context -> [(place in the original | None, its label, place in the rebuild | None, its
    label, same)] - [] when the orders are the same, None when the unit is not in both."""
    import difflib
    O = units(orig); R = units(rebuilt)
    if not O or not R: return None
    for u, o in _pairs(O, R):
        if o is None or cu not in (u['base'], os.path.splitext(u['base'])[0], u['name']): continue
        a, b = o['dies'], u['dies']; rows = []
        if a == b: return []
        ops = difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes()
        for k, (op, i1, i2, j1, j2) in enumerate(ops):
            if op == 'equal':
                keep = sorted(set(([] if k == 0 else list(range(i1, min(i2, i1 + around)))) + ([] if k == len(ops) - 1 else list(range(max(i1, i2 - around), i2)))))
                rows += [(i, a[i], j1 + i - i1, b[j1 + i - i1], True) for i in keep]
            else:
                for d in range(max(i2 - i1, j2 - j1)):
                    rows.append((i1 + d if i1 + d < i2 else None, a[i1 + d] if i1 + d < i2 else '', j1 + d if j1 + d < j2 else None, b[j1 + d] if j1 + d < j2 else '', False))
        return rows
    return None
