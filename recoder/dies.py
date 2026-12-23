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
  origins(path, unit, names)  who points at the abstract instances of one unit (DW_AT_abstract_origin): per entry the functions
                              a call of it was inlined into, with the call lines, and its own out-of-line code; where a name
                              has two entries (`f`, `f#2`) this says which callers took which declaration
                              (origin_lines: the two files side by side - `recoder dies --origins`)

Attributes: an entry can stand at the place of the original and still not be the entry of the original - the abstract instance
of a function with DW_AT_inline 3 (declared inline and inlined) where the original has 1 (inlined, not declared inline), a
parameter of another type, a declaration on another line. The section has the size of the original then, and its bytes differ.
The entries the two files pair (by label, unit by unit) are therefore compared attribute by attribute, with everything below
them (parameters, locals, members, enumerators):
  attr_diff(original, rebuilt)  -> {unit: [[entry path, attribute, value in the original | None, value in the rebuild | None]]}
                              - an entry below a paired one that only one side has is one row (attribute '(entry)').
                              What follows from the code and not from the declarations is left out: addresses, locations, ranges,
                              the frame base, DW_AT_sibling (an offset), the call line of an inlined call and the whole subtree
                              of an inlined call or a call site (the scope trees - scopes.py - compare those), the constant value
                              the optimiser gave a variable. A reference counts by the entry it names, a file number by the file.
                              compare() carries the count (attrs, adiff), state() keeps it per unit (state[unit][3], [4] = a
                              digest of the rows), delta() says where it rose (attrs_away): what an edit is held to like the order.

Nothing here compiles; the files are only read (pyelftools)."""
import os, hashlib

VERSION = 5            # form of state() (2: the abstract instances counted apart - state[unit][2], abs; 3: the attributes of the entries - state[unit][3], [4], attrs; 4, 5: arows, solo, attrs_first)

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
            dies = []; kinds = {}; kids = _labelled(top)
            for lab, k, c in kids: dies.append(lab); kinds[lab] = k
            try: sigs = {lab: hashlib.sha1(repr(sorted(rows.items())).encode('utf-8', 'replace')).hexdigest()[:12] for lab, rows in _attr_rows(dw, cu, top, kids).items()}
            except Exception: sigs = None                               # (attributes that cannot be read: the order is compared all the same)
            out.append(dict(name=name, base=os.path.basename(name), dies=dies, kinds=kinds, sigs=sigs))
    return out or None

def _labelled(top):
    """The entries directly below the entry of a unit with their labels -> [(label, kind, entry)]."""
    seen = {}; out = []
    for c in top.iter_children():
        k = _kind(c); n = _name(c); lab = n if k in ('abstract', 'concrete', 'decl', 'subprogram') else '%s:%s' % (k, n)
        seen[lab] = seen.get(lab, 0) + 1
        if seen[lab] > 1: lab = '%s#%d' % (lab, seen[lab])
        out.append((lab, k, c))
    return out

# ---------------------------------------------------------------- the attributes of the entries
# What follows from the code, not from the declarations (addresses, locations, extents, offsets into other sections, the call
# site of an inlined call) - left out of the comparison:
ATTR_SKIP = frozenset('DW_AT_' + x for x in (
    'low_pc high_pc entry_pc ranges location frame_base sibling stmt_list macro_info macros GNU_macros start_scope segment '
    'call_file call_line call_column GNU_all_call_sites GNU_all_tail_call_sites GNU_all_source_call_sites call_all_calls call_all_tail_calls call_all_source_calls '
    'GNU_locviews GNU_entry_view static_link return_addr rnglists_base loclists_base addr_base str_offsets_base GNU_ranges_base GNU_addr_base GNU_dwo_name GNU_dwo_id dwo_name').split())
CODE_TAGS = frozenset('DW_TAG_' + x for x in 'inlined_subroutine GNU_call_site GNU_call_site_parameter call_site call_site_parameter'.split())      # the subtree is the code's (scopes.py compares the inlined calls)
FLAT_TAGS = frozenset(('DW_TAG_lexical_block',))                     # the block itself is the code's; what is declared in it counts for the entry above
_REF = frozenset('DW_FORM_ref' + x for x in ('1', '2', '4', '8', '_udata', '_addr'))      # the forms of a reference to another entry
CU_LABEL = '(unit)'                                                  # the label of the entry of the unit itself (DW_TAG_compile_unit: producer, language, name, directory)

def _tag(d): return (d.tag if isinstance(d.tag, str) else 'DW_TAG_%s' % d.tag).replace('DW_TAG_', '')

def _filetab(dw, cu):
    """The files of the line program of a unit by the number DW_AT_decl_file gives: directory/name as the table writes them."""
    try:
        lp = dw.line_program_for_CU(cu)
        if lp is None: return {}
        h = lp.header; v5 = h['version'] >= 5; dirs = [_str(x) for x in h.get('include_directory', ())]; out = {}
        for i, f in enumerate(h['file_entry']):
            di = f.dir_index if v5 else f.dir_index - 1
            out[i if v5 else i + 1] = (dirs[di] + '/' if 0 <= di < len(dirs) else '') + _str(f.name)
        return out
    except Exception: return {}

def _attr_rows(dw, cu, top, kids):
    """The attributes of the entries of one unit that are compared (see the module text) -> {label of an entry directly below
    the unit (CU_LABEL: the entry of the unit itself): {path below it ('' = the entry itself, 'formal_parameter:n',
    'variable:i#2', 'member:x/...'): ((attribute, form, value), ...) in the order of the entry}}. A reference is the label /
    path of the entry it names, DW_AT_decl_file the file of the line table, bytes text. kids = _labelled(top)."""
    files = _filetab(dw, cu); base = cu.cu_offset
    key = {}; nodes = []                                             # offset -> 'label/path'; [(label, path, entry)]
    def walk(d, lab, path, seen):
        for ch in d.iter_children():
            if ch.tag is None or ch.tag in CODE_TAGS: continue
            if ch.tag in FLAT_TAGS:
                if ch.has_children: walk(ch, lab, path, seen)
                continue
            k = '%s:%s' % (_tag(ch), _name(ch)); seen[k] = seen.get(k, 0) + 1
            p = (path + '/' if path else '') + (k if seen[k] == 1 else '%s#%d' % (k, seen[k]))
            key[ch.offset] = '%s/%s' % (lab, p); nodes.append((lab, p, ch))
            if ch.has_children: walk(ch, lab, p, {})
    key[top.offset] = CU_LABEL; nodes.append((CU_LABEL, '', top))
    for lab, _, c in kids:
        key[c.offset] = lab; nodes.append((lab, '', c))
        if c.has_children and c.tag not in CODE_TAGS: walk(c, lab, '', {})
    out = {}
    for lab, p, d in nodes:
        local = d.tag in ('DW_TAG_variable', 'DW_TAG_formal_parameter'); row = []
        for k, a in d.attributes.items():
            if not isinstance(k, str) or k in ATTR_SKIP: continue
            if k == 'DW_AT_const_value' and local: continue          # (the value the optimiser found for a variable; an enumerator, a member keep theirs)
            v = a.value
            if a.form in _REF: v = '<%s>' % key.get(v if a.form == 'DW_FORM_ref_addr' else v + base, 'another unit' if a.form == 'DW_FORM_ref_addr' else 'an entry of the code')
            elif k == 'DW_AT_decl_file': v = files.get(v, v)
            elif isinstance(v, bytes): v = _str(v)
            elif isinstance(v, (list, tuple)): v = ' '.join('%02x' % x if isinstance(x, int) else str(x) for x in v)
            row.append((k.replace('DW_AT_', ''), a.form.replace('DW_FORM_', '') if isinstance(a.form, str) else str(a.form), v))
        out.setdefault(lab, {})[p] = tuple(row)
    return out

def _detail(path, want):
    """The attribute rows (_attr_rows) of some entries of a file: want = {index of the unit in the file: labels} -> {index: {label: rows}}."""
    from elftools.elf.elffile import ELFFile
    out = {}
    with open(path, 'rb') as f:
        dw = ELFFile(f).get_dwarf_info()
        for i, cu in enumerate(dw.iter_CUs()):
            if i not in want: continue
            top = cu.get_top_DIE(); rows = _attr_rows(dw, cu, top, _labelled(top)); out[i] = {l: rows[l] for l in want[i] if l in rows}
    return out

def _val(v):
    """An attribute value (form, value) as text: `3`, `<base_type:int>` (the entry a reference names), `"name"`."""
    if v is None: return None
    return str(v[1]) if (not isinstance(v[1], str) or v[0].startswith('ref')) else '"%s"' % v[1]

def _rows_diff(lab, A, B):
    """The rows by which the attributes of one paired entry differ: A / B = {path: ((attribute, form, value), ...)} of the
    original / the rebuild -> [[entry path, attribute, original | None, rebuild | None]]; an entry below it that one side
    alone has is one row (attribute '(entry)'), whatever stands below that one is not counted again."""
    out = []; gone = []
    for p in list(A) + [q for q in B if q not in A]:
        a, b = A.get(p), B.get(p); where = lab + ('/' + p if p else '')
        if a is None or b is None:
            if any(p.startswith(g + '/') for g in gone): continue
            gone.append(p); out.append([where, '(entry)', 'there' if a is not None else None, 'there' if b is not None else None]); continue
        if a == b: continue
        da = {k: (f, v) for k, f, v in a}; db = {k: (f, v) for k, f, v in b}; n0 = len(out)
        for k in list(da) + [k for k in db if k not in da]:
            x, y = da.get(k), db.get(k)
            if x == y: continue
            if x is not None and y is not None and x[1] == y[1]: out.append([where, 'DW_AT_%s (form)' % k, x[0], y[0]])
            else: out.append([where, 'DW_AT_' + k, _val(x), _val(y)])
        if len(out) == n0: out.append([where, '(order of the attributes)', ' '.join(k for k, _, _ in a), ' '.join(k for k, _, _ in b)])
    return out

def attr_diff(orig, rebuilt):
    """The attributes of the entries the two files pair, unit by unit (see the module text) -> {unit (as compare() names it):
    [[entry path, attribute, value in the original | None, value in the rebuild | None]]} for the units where any differs;
    None when a file has no debug information that can be read (or its attributes cannot be)."""
    O = units(orig); R = units(rebuilt)
    if not O or not R: return None
    io = {id(u): i for i, u in enumerate(O)}; ir = {id(u): i for i, u in enumerate(R)}; seen = {}; todo = []
    for u, o in _pairs(O, R):
        if o is None: continue
        key = u['base']; seen[key] = seen.get(key, 0) + 1
        if seen[key] > 1: key = '%s#%d' % (key, seen[key])
        if u.get('sigs') is None or o.get('sigs') is None: return None
        labs = [l for l, h in o['sigs'].items() if l in u['sigs'] and u['sigs'][l] != h]
        if labs: todo.append((key, io[id(o)], ir[id(u)], labs))
    if not todo: return {}
    wo = {}; wr = {}
    for key, i, j, labs in todo: wo.setdefault(i, set()).update(labs); wr.setdefault(j, set()).update(labs)
    DO = _detail(orig, wo); DR = _detail(rebuilt, wr); out = {}
    for key, i, j, labs in todo:
        rows = [x for l in labs for x in _rows_diff(l, DO.get(i, {}).get(l, {}), DR.get(j, {}).get(l, {}))]
        if rows: out[key] = rows
    return out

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
    try: AD = attr_diff(orig, rebuilt)                               # (the attributes of the paired entries; None: not read)
    except Exception: AD = None
    out = dict(cus=0, dies=0, dist=0, abs=0, differ={}, state={}, unpaired=[], attrs=None if AD is None else 0, adiff=AD or {}); seen = {}
    for u, o in _pairs(O, R):
        if o is None: out['unpaired'].append(u['base']); continue
        key = u['base']; seen[key] = seen.get(key, 0) + 1
        if seen[key] > 1: key = '%s#%d' % (key, seen[key])
        d = seq_diff(o['dies'], u['dies'], dict(o['kinds'], **u['kinds']))
        d['abs'] = seq_diff(_abstract(o), _abstract(u))['dist'] if d['dist'] else 0          # (the abstract instances among themselves)
        out['cus'] += 1; out['dies'] += len(u['dies']); out['dist'] += d['dist']; out['abs'] += d['abs']
        out['state'][key] = [d['dist'], hashlib.sha1('\n'.join(u['dies']).encode('utf-8', 'replace')).hexdigest()[:12], d['abs']]
        if AD is not None:                                           # ... [3] the attribute rows that differ, [4] a digest of them (the same count of other rows is another state)
            rows = AD.get(key) or []; out['attrs'] += len(rows)
            out['state'][key] += [len(rows), hashlib.sha1(repr(rows).encode('utf-8', 'replace')).hexdigest()[:8] if rows else '']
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
    """What a build result keeps of compare(): dict(v, cus, dist, abs, state = {unit: [dist, digest of its order, abs, attribute
    rows that differ, digest of them]}, differ = {unit: [moved, original only, rebuild only]}, first = [[unit, label, by, kind]]
    the first entries out of place - the abstract instances in front -, attrs = the attribute rows of paired entries that differ
    from the original (attr_diff; the key is not there when the attributes could not be read), attrs_first = [[unit, entry path,
    attribute, original, rebuild]] the first of them, arows = {unit: {entry: rows}}, solo = {unit: [entries the rebuild lacks]} -
    what delta() reads to tell an entry with more rows from one that is compared for the first time) - None when there is
    nothing to compare. only: the units to keep (by file
    name, with or without its ending) - the others are left out."""
    try: c = compare(orig, rebuilt)
    except Exception: c = None
    if c is None or not c['cus']: return None
    keep = None
    if only is not None:
        want = set(only) | {os.path.splitext(x)[0] for x in only}
        keep = {k for k in c['state'] if k in want or os.path.splitext(k.split('#')[0])[0] in want}
        c['state'] = {k: v for k, v in c['state'].items() if k in keep}; c['differ'] = {k: v for k, v in c['differ'].items() if k in keep}
        c['cus'] = len(c['state']); c['dist'] = sum(v[0] for v in c['state'].values()); c['abs'] = sum(v[2] for v in c['state'].values())
        c['adiff'] = {k: v for k, v in c['adiff'].items() if k in keep}
        if c['attrs'] is not None: c['attrs'] = sum(len(v) for v in c['adiff'].values())
    out = dict(v=VERSION, cus=c['cus'], dist=c['dist'], abs=c['abs'], state=c['state'], first=_first(c),
               differ={k: [len(d['moved']), len(d['only_orig']), len(d['only_rebuilt'])] for k, d in c['differ'].items()})
    if c['attrs'] is not None:                                       # (the attributes of the entries: the count, and the first rows by name)
        out['attrs'] = c['attrs']; out['attrs_first'] = [[cu] + r for cu, rows in c['adiff'].items() for r in rows][:8]
        out['arows'] = {cu: _by_entry(rows) for cu, rows in c['adiff'].items()}        # {unit: {entry directly below the unit: rows}} - which entries carry them
        out['solo'] = {cu: d['only_orig'][:SOLO_MAX] + (['...'] if len(d['only_orig']) > SOLO_MAX else []) for cu, d in c['differ'].items() if d['only_orig']}      # the entries the rebuild lacks: paired later, their attributes are compared for the first time
    return out

SOLO_MAX = 400
def _by_entry(rows):
    """Attribute rows ([entry path, ...]) counted per entry directly below the unit (the first part of the path)."""
    out = {}
    for r in rows: k = r[0].split('/')[0]; out[k] = out.get(k, 0) + 1
    return out

def _attr_moves(b, a, cu):
    """The attribute rows of one unit between two states, entry by entry -> (rows more than before, rows fewer than before).
    An entry the rebuild did not have before (solo of the state before: it stands in the original alone) is not counted as
    more - its attributes are compared for the first time, and having it is the step towards the original; when the state
    before does not say which entries it lacked (a list cut short) no entry that is new in the rows counts as more."""
    rb = (b.get('arows') or {}).get(cu, {}); ra = (a.get('arows') or {}).get(cu, {}); solo = (b.get('solo') or {}).get(cu, ()); cut = '...' in solo
    more = sum(n - rb.get(l, 0) for l, n in ra.items() if n > rb.get(l, 0) and l not in solo and not (cut and l not in rb))
    less = sum(n - ra.get(l, 0) for l, n in rb.items() if n > ra.get(l, 0))
    return more, less

def _abs(v):
    """The abstract-instance figure of a unit of a state (a state kept before it was counted: every entry)."""
    return v[2] if len(v) > 2 else v[0]

def delta(b, a):
    """Two states (state(): before b, after a) -> dict(away = [units whose abstract instances end further from the order of
    the original's - what an edit is held to], closer = [units where they, or the entries as a whole, end closer], changed =
    [units whose order is another one], before, after = the sums over every entry, abs = [before, after] the sums over the
    abstract instances) - None when either is missing.
    The attributes of the entries: attrs = [before, after] the rows that differ from the original (None when a state does not
    carry them - one kept before they were compared), attrs_away = [units where an entry has more such rows than before - what
    an edit is held to as well; an entry the rebuild lacked before does not count: _attr_moves], attrs_closer = [units where
    entries have fewer and none has more], attrs_changed = [units with other rows]."""
    if not b or not a or 'state' not in b or 'state' not in a: return None
    away = []; closer = []; changed = []; aaway = []; acloser = []; achg = []
    for cu, v in a['state'].items():
        p = b['state'].get(cu)
        if p is None: continue
        if p[1] != v[1]: changed.append(cu)
        if _abs(v) > _abs(p): away.append(cu)
        elif _abs(v) < _abs(p) or v[0] < p[0]: closer.append(cu)
        if len(v) > 4 and len(p) > 4:
            more, less = _attr_moves(b, a, cu)
            if more: aaway.append(cu)
            elif less: acloser.append(cu)
            if v[3:5] != p[3:5]: achg.append(cu)
    S = lambda s_: sum(_abs(v) for v in s_['state'].values())
    return dict(away=away, closer=closer, changed=changed, before=b.get('dist', 0), after=a.get('dist', 0), abs=[S(b), S(a)],
                attrs=[b['attrs'], a['attrs']] if (b.get('attrs') is not None and a.get('attrs') is not None) else None, attrs_away=aaway, attrs_closer=acloser, attrs_changed=achg)

def _by(x): return ('%+d' % x) if isinstance(x, int) else x

def first_text(first, n=5, cu=True):
    return ', '.join('%s%s %s%s' % ('%s: ' % f[0] if cu else '', f[1][:40], _by(f[2]), ' (abstract instance)' if f[3] == 'abstract' else '') for f in first[:n])

def text(s, show=5):
    """One line for a state: `in the order of the original (N entries of M units)` or the entries out of place by name."""
    if not s: return ''
    if not s['dist']: return 'the entries of .debug_info stand in the order of the original (%d unit(s) compared)' % s['cus']
    return '%d entr%s of .debug_info not at the place of the original in %d of %d unit(s): %s%s' % (s['dist'], 'y' if s['dist'] == 1 else 'ies', len(s['differ']), s['cus'],
                                                                                       first_text(s['first'], show), ' ...' if s['dist'] > min(show, len(s['first'])) else '')

def attr_row(r, cu=True):
    """One attribute row ([unit,] entry path, attribute, original, rebuild) as text: `ring.c: f DW_AT_inline 1 → 3`."""
    r = list(r); u = r.pop(0) if len(r) > 4 else None; w, k, x, y = r
    if k == '(entry)': t = '%s only in the %s' % (w, 'original' if x is not None else 'rebuild')
    else: t = '%s %s %s → %s' % (w, k, '(none)' if x is None else x, '(none)' if y is None else y)
    return ('%s: ' % u if (cu and u) else '') + t

def attrs_text(s, show=4):
    """One clause for the attributes of a state: '' when they were not compared or none differs, else `2 attribute(s) of the
    entries of .debug_info differ from the original (original → rebuild): ring.c: f DW_AT_inline 1 → 3, ...`."""
    if not s or not s.get('attrs'): return ''
    return '%d attribute(s) of the entries of .debug_info differ from the original (original → rebuild): %s%s' % (s['attrs'], ', '.join(attr_row(r)[:120] for r in (s.get('attrs_first') or [])[:show]), ' ...' if s['attrs'] > min(show, len(s.get('attrs_first') or [])) else '')

def attrs_away_text(b, a, dl=None):
    """What moved away in the attributes between two states, for a rejection: `ring.c 0 -> 2 attribute(s) ... (f DW_AT_inline 1 → 3)`."""
    dl = dl or delta(b, a)
    if not dl or not dl.get('attrs_away'): return ''
    rb = lambda cu: (b.get('arows') or {}).get(cu, {}); ra = lambda cu: (a.get('arows') or {}).get(cu, {})
    grew = lambda cu: [l for l, n in ra(cu).items() if n > rb(cu).get(l, 0)]
    mine = lambda cu: [r for r in a.get('attrs_first') or () if r[0] == cu and r[1].split('/')[0] in grew(cu)] or [r for r in a.get('attrs_first') or () if r[0] == cu]
    return ', '.join('%s %d -> %d attribute(s) of entries of .debug_info that differ from the original%s' % (cu, b['state'][cu][3], a['state'][cu][3],
                     (' (%s)' % ', '.join(attr_row(r, cu=False)[:100] for r in mine(cu)[:3])) if mine(cu) else '') for cu in dl['attrs_away'])

def attr_lines(ad, show=40):
    """attr_diff() as text lines: per unit the rows, `entry path  attribute  original → rebuild`."""
    L = []
    for cu, rows in ad.items():
        L.append('%s: %d attribute(s) of paired entries differ (original → rebuild)' % (cu, len(rows)))
        L += ['    ' + attr_row(r, cu=False) for r in rows[:show]]
        if len(rows) > show: L.append('    ... %d more' % (len(rows) - show))
    return L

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

# ---------------------------------------------------------------- who points at an entry
def _files(dw, cu):
    """The file names of the line program of a unit, by the number DW_AT_decl_file / DW_AT_call_file give."""
    try:
        lp = dw.line_program_for_CU(cu)
        if lp is None: return {}
        fe = lp.header['file_entry']; v5 = lp.header['version'] >= 5
        return {(i if v5 else i + 1): os.path.basename(_str(f.name)) for i, f in enumerate(fe)}
    except Exception: return {}

def _at(d, files, what):
    """`file:line` of the declaration (what = 'decl') or of the call (what = 'call') of an entry; '' when it carries none."""
    a = d.attributes; ln = a.get('DW_AT_%s_line' % what); fl = a.get('DW_AT_%s_file' % what)
    if ln is None: return ''
    return '%s:%d' % (files.get(fl.value, '?') if fl is not None else '?', ln.value)

def origins(path, unit, names=None):
    """One compilation unit of a file (by the file name of the unit, with or without its ending, or its DW_AT_name): for each
    entry directly below it that something points at with DW_AT_abstract_origin - the abstract instance of an inlined function,
    labelled as units() labels it (`name`, `name#2` for the second entry of that name) - who does:
    -> {label: dict(kind, at = place among the entries of the unit, decl = 'file:line' of its declaration, inline = the value of
    DW_AT_inline, params = its formal parameters by name, uses = [dict(owner = label of the entry directly below the unit that
    holds the pointer - the function the call was inlined into, or `@name` for the out-of-line code of the function itself -,
    how = 'inlined' (DW_TAG_inlined_subroutine) | 'code' (the concrete instance: DW_TAG_subprogram), call = 'file:line' of the
    call, depth = how many inlined calls it stands inside)])}; names: only the entries of these names (every numbered copy of
    each). None when the file has no such unit or no debug information.
    Two entries of one name are two declarations the compiler took for different functions (another prototype, another
    declaration line, a `static` and an `extern` one): which callers point at which says where the second one comes from."""
    from elftools.elf.elffile import ELFFile
    want = None if not names else set(names)
    with open(path, 'rb') as f:
        e = ELFFile(f)
        if not e.has_dwarf_info(): return None
        dw = e.get_dwarf_info()
        for cu in dw.iter_CUs():
            top = cu.get_top_DIE(); name = _str(top.attributes['DW_AT_name'].value) if 'DW_AT_name' in top.attributes else '?'; base = os.path.basename(name)
            if unit not in (base, os.path.splitext(base)[0], name): continue
            files = _files(dw, cu); seen = {}; lab = {}; out = {}; kids = list(top.iter_children())
            for i, c in enumerate(kids):                              # the labels, as _read gives them
                k = _kind(c); n = _name(c); l = n if k in ('abstract', 'concrete', 'decl', 'subprogram') else '%s:%s' % (k, n)
                seen[l] = seen.get(l, 0) + 1
                if seen[l] > 1: l = '%s#%d' % (l, seen[l])
                lab[c.offset] = l
                if k == 'abstract' and (want is None or n in want):
                    out[l] = dict(kind=k, at=i, decl=_at(c, files, 'decl'), inline=c.attributes['DW_AT_inline'].value if 'DW_AT_inline' in c.attributes else None,
                                  params=[_name(p) for p in c.iter_children() if p.tag == 'DW_TAG_formal_parameter'], uses=[])
            def walk(d, owner, depth):
                for ch in d.iter_children():
                    dd = depth
                    if ch.tag == 'DW_TAG_inlined_subroutine' and 'DW_AT_abstract_origin' in ch.attributes:
                        try: o = ch.get_DIE_from_attribute('DW_AT_abstract_origin').offset
                        except Exception: o = None
                        l = lab.get(o)
                        if l in out: out[l]['uses'].append(dict(owner=owner, how='inlined', call=_at(ch, files, 'call'), depth=depth))
                        dd = depth + 1
                    if ch.has_children: walk(ch, owner, dd)
            for c in kids:
                if c.tag != 'DW_TAG_subprogram': continue
                if 'DW_AT_abstract_origin' in c.attributes:
                    try: l = lab.get(c.get_DIE_from_attribute('DW_AT_abstract_origin').offset)
                    except Exception: l = None
                    if l in out: out[l]['uses'].append(dict(owner=lab[c.offset], how='code', call='', depth=0))
                if c.has_children: walk(c, lab[c.offset], 0)
            return out
    return None

def inlined_into(path, names):
    """The functions the code of inlined functions stands in, by the debug information of a file -> {name: [the functions
    with code - by their symbol where the symbol table names the address, else by name - that hold an inlined call of it
    (DW_TAG_inlined_subroutine, at any depth)]} for the names given (source names: `f`, `Class::method` - the last part
    counts); a `.part` / `.cold` piece is named by its function. {} when the file has no debug information."""
    import re
    from elftools.elf.elffile import ELFFile
    want = {}
    for n in names: want.setdefault(n.split('::')[-1], []).append(n)
    out = {n: [] for n in names}
    with open(path, 'rb') as f:
        e = ELFFile(f)
        if not e.has_dwarf_info(): return {}
        sym = {}
        st = e.get_section_by_name('.symtab')
        for s in (st.iter_symbols() if st is not None else ()):
            if s['st_info']['type'] == 'STT_FUNC' and s['st_size'] and s.name: sym.setdefault(s['st_value'] & ~1, s.name)
        bare = lambda d: _name(d).lstrip('@^')
        for cu in e.get_dwarf_info().iter_CUs():
            def walk(d, owner):
                for ch in d.iter_children():
                    if ch.tag == 'DW_TAG_inlined_subroutine' and 'DW_AT_abstract_origin' in ch.attributes:
                        try: n = bare(ch.get_DIE_from_attribute('DW_AT_abstract_origin'))
                        except Exception: n = None
                        for full in want.get(n, ()):
                            if owner not in out[full]: out[full].append(owner)
                    if ch.has_children: walk(ch, owner)
            for c in cu.get_top_DIE().iter_children():
                if c.tag != 'DW_TAG_subprogram' or not c.has_children: continue
                lo = c.attributes.get('DW_AT_low_pc')
                if lo is None or not lo.value: continue                 # (an abstract instance, or a function the linker dropped: no code)
                owner = re.sub(r'\.(part|cold)(\.\d+)?$', '', sym.get(lo.value & ~1) or bare(c))
                walk(c, owner)
    return {n: v for n, v in out.items() if v}

def origin_names(c, unit):
    """The names `recoder dies --origins` shows for a unit that differs (c = compare(...)) when none is asked for: the abstract
    instances that stand at another place or that one side only has - without the number of a second entry (`f#2` -> `f`)."""
    d = c['differ'].get(unit)
    if not d: return []
    base = lambda x: x.rsplit('#', 1)[0] if ('#' in x and x.rsplit('#', 1)[1].isdigit()) else x
    out = []
    for x in [m['die'] for m in d['moved'] if m['kind'] == 'abstract'] + [x for x in d['only_orig'] + d['only_rebuilt'] if d['kinds'].get(x) == 'abstract']:
        if base(x) not in out: out.append(base(x))
    return out

def origin_lines(orig, rebuilt, unit, names=None, show=12):
    """`recoder dies --origins`: per name the entries of the two files with what points at each -> (text lines, {name:
    dict(original = {label: ...}, rebuilt = {label: ...})}); None when the unit is not in both files."""
    A = origins(orig, unit, names); B = origins(rebuilt, unit, names)
    if A is None or B is None: return None
    base = lambda x: x.rsplit('#', 1)[0] if ('#' in x and x.rsplit('#', 1)[1].isdigit()) else x
    order = []
    for x in list(A) + list(B):
        if base(x) not in order: order.append(base(x))
    if names: order = [n for n in names if n in order] + [n for n in order if n not in names]
    L = []; res = {}
    def use(u):
        s = u['owner'] if u['how'] == 'inlined' else '%s (its own code)' % u['owner']
        return s + (' at %s' % u['call'] if u['call'] else '') + (' [inside %d inlined call(s)]' % u['depth'] if u['depth'] else '')
    for n in order:
        ea = {l: v for l, v in A.items() if base(l) == n}; eb = {l: v for l, v in B.items() if base(l) == n}; res[n] = dict(original=ea, rebuilt=eb)
        L.append('%s: %d entr%s in the original, %d in the rebuild%s' % (n, len(ea), 'y' if len(ea) == 1 else 'ies', len(eb),
                                                                  '' if len(ea) == len(eb) else ' - the compiler took %s for %d different functions (two declarations: compare the lines they are declared at and their parameters)' % ('the rebuild\'s' if len(eb) > len(ea) else 'the original\'s', max(len(ea), len(eb)))))
        for side_, E in (('original', ea), ('rebuild', eb)):
            for l, v in E.items():
                L.append('  %-8s %-30s entry %d, declared %s%s%s: %d pointer(s)' % (side_, l[:30], v['at'], v['decl'] or '?', '' if v['inline'] is None else ', DW_AT_inline %s' % v['inline'],
                                                                              ', parameters (%s%s)' % (', '.join(v['params'][:6]), ' ...' if len(v['params']) > 6 else '') if v['params'] else '', len(v['uses'])))
                for u in v['uses'][:show]: L.append('             <- %s' % use(u))
                if len(v['uses']) > show: L.append('             ... %d more' % (len(v['uses']) - show))
    return L, res
