"""prov - provenance label per function. Columns prov / provnote of the functions table.

  confirmed   same bytes as the original (match, align) and no record of guessing - the source form is settled by evidence from the original
  bytes-only  same bytes, but part of the form is a guess: placeholder declarations, guess markers in source comments, forms found by
              search (apply) or by hand (apply-patch) such as dead guards, guess records in project documents and build-script headers
  unverified  does not match yet (diff, missing, renum)
Which text is read as a record of guessing. A note (provnote) is 'kind: text' joined by ' | '; the kinds are of two weights:
  marks (MARKS) - they make a matching function bytes-only. A mark is written at the function itself or is the record of an act on it:
    placeholder   a placeholder declaration inside the function (or at file scope right in front of it)
    comment       a keyword in a comment inside the function
    search / manual / dead-guard   an apply / apply-patch record of the attempts table for the function
    doc           a keyword line of a [provenance] document that carries the tag of the function, `[<tag>:<target>:<function>]`,
                  for this very target - the writer has addressed the record to the function
  mention       - never changes the label: the name of the function stands near a keyword (90 characters) in the prose of a document
                  or in the header comment of build.sh. Prose reports trials that were not applied, causes that are guessed at and
                  the state of other functions; a word in it is not a statement about the form of the function. Mentions are kept in
                  the note and counted in the summary so that a person can look at them.
  (grade        - a remark about the grade, no record of guessing)
Hence the label of a function changes only when its source, the build result, the apply records or a document line tagged with it change.
What is counted is the function of the source: the clones the compiler splits off (`f`, `f.part.0`, `f.constprop.3`, ...) are symbols
with a label each in the DB but one function in the counts and lists (unverified if any of them is, else bytes-only if any is).
Data: the .o files of the status build copy (grades), the sources (read only), the attempts table, the [provenance] docs of the
configuration and the header comment of each target's build.sh.
Keywords, documents and the placeholder prefix come from [provenance] of recoder.toml (defaults: config.DEFAULT_PROV)."""
import os, re, sys, glob, json, fnmatch
from . import core, status
from .core import P, db, now

C = core.C; PV = C.prov
RS = C.sources
KW = re.compile('|'.join(PV['keywords']))
_TMPNOISE = re.compile(PV['noise']) if PV.get('noise') else None       # expressions that overlap with the keywords but are not form guesses (compiler temporaries, temporary files, ...)
DEAD = re.compile(PV['dead'])
PAD = PV['placeholder']                                                  # name prefix of placeholder declarations
SRCEXT = tuple(PV['src_ext'])
TAG = re.escape(C.review_tag)                                            # document tag [<tag>:<target>:<function>]
MARKS = ('placeholder', 'comment', 'dead-guard', 'search', 'manual', 'doc')      # note kinds that make a matching function bytes-only
OTHER = ('mention', 'grade')                                             # note kinds that never change the label
NEAR = 90                                                                # a mention: keyword within this many characters of the function name
RANK = {None: -1, 'confirmed': 0, 'bytes-only': 1, 'unverified': 2}      # label of a function with clones = the highest of its symbols

def has_kw(line):
    if not KW.search(line): return False
    rest = _TMPNOISE.sub('', line) if _TMPNOISE is not None else line
    return bool(KW.search(rest))

def symparts(sym):
    """Mangled function symbol -> name parts ([class..., function])."""
    from . import lint
    s = lint.cbase(sym)
    if not s.startswith('_Z'): return [s]
    i = 2
    if s[i:i + 1] == 'L': i += 1
    parts = []
    if s[i:i + 1] == 'N':
        i += 1
        while i < len(s) and s[i] in 'KVrO': i += 1
        while i < len(s) and s[i] != 'E':
            m = re.match(r'\d+', s[i:])
            if not m:
                if parts and s[i:i + 2] in ('C1', 'C2', 'C3'): parts.append(parts[-1])
                elif parts and s[i:i + 2] in ('D0', 'D1', 'D2'): parts.append('~' + parts[-1])
                break
            n = int(m.group(0)); i += len(m.group(0)); parts.append(s[i:i + n]); i += n
    else:
        m = re.match(r'\d+', s[i:])
        if m: n = int(m.group(0)); i += len(m.group(0)); parts.append(s[i:i + n])
    return parts or [s]

def fname(sym):
    """Symbol -> the function it belongs to: clone suffixes (.part.N, .constprop.N, .isra.N, ...) dropped."""
    from . import lint
    return lint.cbase(sym)

def _clean(txt):
    """Text of a note: the separator of notes must not occur inside it (a table row of a document would read as several notes)."""
    return re.sub(r'\s*\|\s*', ' / ', txt)

# ---------------------------------------------------------------- grades (function list)
def grade_rows(key):
    """Report unit key -> [(CU, function, grade, original size, rebuilt size)] (from the products of the status build copy)."""
    for k, label, t, origf, prodrel, done in status.entries():
        if k == key:
            g = status.grade(t, origf, prodrel)
            return g.get('funcs', [])
    raise KeyError(key)

# ---------------------------------------------------------------- collecting guess records
def source_files(t):
    """Source files of the target directory (read only). A generated X.cpp/X.c is skipped when X.src exists."""
    d = RS + '/' + t['dir']; out = []
    sub_ = set(t.get('subdirs', ())) | set(PV['subdirs'])                 # units whose sources are spread over subdirectories (subdirs of the configuration)
    roots = [d + '/src'] if os.path.isdir(d + '/src') else [d] + [x for x in glob.glob(d + '/*') if os.path.isdir(x) and os.path.basename(x) in sub_]
    for r in roots:
        names = set(os.listdir(r))
        for f in sorted(names):
            if not f.endswith(SRCEXT) or any(fnmatch.fnmatch(f, p) for p in PV['skip']): continue
            if not f.endswith('.src') and (f + '.src') in names: continue
            if any(f.endswith(e) and (f[:-len(e)] + '.src') in names for e in ('.cpp', '.c')): continue
            out.append(r + '/' + f)
    return out

_HDR = re.compile(r'^(?![\s#/*{}@])(?!typedef\b|struct\b.*;|extern\b|using\b|namespace\b|class\b|enum\b|union\b)[^;=]*?([A-Za-z_~][\w]*(?:::[~\w]+)*)\s*\([^;]*$')
def scan_source(path):
    """One source -> [(function name parts | None, line number, kind, text)].  Extent of a function = header line .. '}' in column 0."""
    out = []; cur = None; pend = []
    try: L = open(path, encoding='utf-8', errors='replace').read().split('\n')
    except OSError: return out
    for i, l in enumerate(L):
        if l.startswith('@'): continue                       # line pin of a .src
        if cur is None:
            m = _HDR.match(l)
            if m and not l.rstrip().endswith(';') and m.group(1).split('::')[-1] not in ('if', 'while', 'for', 'switch', 'return', 'sizeof', 'defined'):
                cur = m.group(1).split('::')
                for n, kind, txt in pend: out.append((cur, n, kind, txt))
                pend = []
        hit = None
        if PAD and PAD in l: hit = ('placeholder', re.sub(r'\s+', ' ', l.strip())[:110])
        elif has_kw(l) and ('//' in l or '/*' in l or l.lstrip().startswith('*')):
            c = l[l.find('//'):] if '//' in l else l.strip()
            hit = ('comment', re.sub(r'\s+', ' ', c)[:130])
        if hit:
            if cur is not None: out.append((cur, i + 1, hit[0], hit[1]))
            elif hit[0] == 'placeholder': pend.append((i + 1, 'placeholder', '(declaration before the function) ' + hit[1]))      # file-scope placeholder -> the function right after it
            else: out.append((None, i + 1, hit[0], hit[1]))
        if cur is not None and l.startswith('}'): cur = None
    for n, kind, txt in pend: out.append((None, n, kind, txt))
    return out

def _aliases(t):
    a = {t['name'], t['dir'], t['label'], t['label'].replace(' ', '_')}
    for o, p in t['prod']: a.add(o)
    return {x for x in a if len(x) >= 3}

def read_doc(name, text, aliases=()):
    """Keyword lines of one document -> [(reference 'name:line', set of target names | None, line text, {(target, function)} of its tags)].
    aliases = [(target name, [names it goes by])]. The targets of a line are the ones it names (by an alias or in a tag), else the
    ones of the heading / bold lead it stands under."""
    out = []; ctx = set()
    for i, l in enumerate(text.split('\n')):
        here = {n for n, A in aliases if any(re.search(r'(?<![\w.])' + re.escape(x) + r'(?![\w])', l) for x in A)}
        here |= set(re.findall(r'\[' + TAG + r':([\w.]+)[:\]]', l))
        if l.startswith(('#', '**', '- **')) and here: ctx = set(here)
        elif l.startswith('#'): ctx = set()
        if has_kw(l): out.append(('%s:%d' % (name, i + 1), (here or ctx) or None, re.sub(r'\s+', ' ', l.strip()), set(re.findall(r'\[' + TAG + r':([\w.]+):([\w~]+)\]', l))))
    return out

def doc_lines():
    """Keyword lines of the documents ([provenance] docs of the configuration, build.sh header comments) -> read_doc() rows."""
    out = []; T = status.TARGETS
    al = [(t['name'], sorted(_aliases(t), key=len, reverse=True)) for t in T]
    for p in PV['docs']:
        if not os.path.exists(p): continue
        out += read_doc(os.path.basename(p), open(p, encoding='utf-8', errors='replace').read(), al)
    for t in T:
        p = RS + '/' + t['dir'] + '/build.sh'
        if not os.path.exists(p): continue
        for i, l in enumerate(open(p, encoding='utf-8', errors='replace').read().split('\n')):
            if l.startswith('#') and has_kw(l): out.append(('%s/build.sh:%d' % (t['dir'], i + 1), {t['name']}, re.sub(r'\s+', ' ', l.lstrip('# ').strip()), set()))
    return out

def doc_notes(tname, key, names, docs, stop=None):
    """Notes the document lines give the functions of one target. names = the function names (last name part) of the target,
    docs = read_doc() rows. -> ({name: [(kind, text)]}, [lines about the target that name no function]).
      doc      the line carries `[<tag>:<target>:<function>]` with this target and this function: a record addressed to the function
      mention  the name stands within NEAR characters of a keyword in a line about this target - prose, it does not change the label"""
    stop = _STOP if stop is None else stop; me = {tname, key}; notes = {}; loose = []
    cand = sorted((n for n in names if len(n) >= 6 and n not in stop), key=len, reverse=True)
    rx = re.compile(r'(?<![\w~])(' + '|'.join(map(re.escape, cand)) + r')(?![\w])') if cand else None
    for ref, tg, line, tags in docs:
        txt = '%s %s' % (ref, line[:140])
        own = {f for tt, f in tags if tt in me and f in names}
        for n in own: notes.setdefault(n, []).append(('doc', txt))
        if tg is None or not (tg & me): continue
        near = set()
        if rx is not None:
            for m in rx.finditer(line):
                if m.group(1) not in own and has_kw(line[max(0, m.start() - NEAR):m.end() + NEAR]): near.add(m.group(1))
        for n in near: notes.setdefault(n, []).append(('mention', txt))
        if not own and not near and 'build.sh:' in ref: loose.append('doc: ' + txt)
    return notes, loose

_STOP = set(PV['stop_names'])          # common words that are not taken as function names in documents
def guesses(key, t, funcs, docs=None):
    """-> ({function symbol: [(kind, text)]}, [target-level notes])"""
    notes = {}; tnotes = []
    byname = {}
    for fn in funcs:
        ps = symparts(fn); byname.setdefault(ps[-1], []).append((fn, ps))
    def attach(parts, kind, txt):
        c = byname.get(parts[-1], [])
        if len(parts) > 1: c = [x for x in c if len(x[1]) > 1 and x[1][-2] == parts[-2]] or c
        for fn, _ in c: notes.setdefault(fn, []).append((kind, txt))
        return bool(c)
    # (1) source markers
    for p in source_files(t):
        if t.get('split') and os.path.basename(os.path.dirname(p)) != key: continue
        for parts, n, kind, txt in scan_source(p):
            ref = '%s:%d %s' % (os.path.basename(p), n, txt)
            if parts is None or not attach(parts, kind, ref): tnotes.append('%s: %s' % (kind, ref))
    # (2) apply records (attempts)
    from . import fcmp
    idx = {}
    for fn in funcs: idx.setdefault(fcmp.nclone(fn), []).append(fn); idx.setdefault(core.base_name(fn), []).append(fn)
    for fn, pat, res, at in db().execute("select func, pattern, result, at from attempts where target=? and (result like 'applied%' or result='manual' or result like 'manual:%') order by id", (key,)):
        c = idx.get(fcmp.nclone(fn)) or idx.get(fn) or []
        kind = 'dead-guard' if DEAD.search(pat) else ('manual' if pat.startswith('manual:') or res.startswith('manual') else 'search')
        txt = '%s %s' % (at[:10], (pat[7:] if pat.startswith('manual:') else pat)[:120])
        if c:
            for f_ in set(c): notes.setdefault(f_, []).append((kind, txt))
        else: tnotes.append('%s: (%s) %s' % (kind, fn, txt))
    # (3) documents: a tagged keyword line is a record (doc), a name near a keyword in prose is a mention
    dn, loose = doc_notes(t['name'], key, set(byname), docs if docs is not None else doc_lines())
    for n, ns in dn.items():
        for fn, _ in byname.get(n, []): notes.setdefault(fn, []).extend(ns)
    return notes, tnotes + loose

def marks(notes):
    """The notes that are records of guessing (MARKS) - mentions in prose and grade remarks are not."""
    return [x for x in (notes or ()) if x[0] in MARKS]

def classify(grade, notes):
    if grade in ('match', 'align'): return 'bytes-only' if marks(notes) else 'confirmed'
    if grade in ('diff', 'missing', 'renum'): return 'unverified'
    return None                                             # foreign (copy of another CU) and extra (not in the original) are left out of the counts

def note_text(ns, limit=1500, mentions=3):
    """[(kind, text)] -> provnote: marks first (a long note is cut at the end), at most `mentions` mentions spelled out."""
    ns = sorted(set((k, _clean(x)) for k, x in ns), key=lambda x: (x[0] not in MARKS, x[0] == 'mention', x))
    men = [x for x in ns if x[0] == 'mention']; ns = [x for x in ns if x[0] != 'mention'] + men[:mentions]
    if len(men) > mentions: ns.append(('mention', '(+%d more lines)' % (len(men) - mentions)))
    return ' | '.join('%s: %s' % x for x in ns)[:limit] or None

def tally(rows):
    """[(CU, symbol, label)] -> {(CU, function): (label, [symbols])}: the clones of one function are one entry with the highest label."""
    out = {}
    for cu, fn, pv in rows:
        if pv is None: continue
        k = (cu, fname(fn)); o = out.get(k)
        out[k] = (pv if o is None or RANK[pv] > RANK[o[0]] else o[0], (o[1] if o else []) + [fn])
    return out

# ---------------------------------------------------------------- DB update and summary
def update(keys=None, rows_by_key=None, out=None):
    """Fill prov / provnote of the functions table (rows are created for units that are not search targets). -> {key: {prov: count}}"""
    con = db(); docs = doc_lines(); res = {}
    for key, label, t, origf, prodrel, done in status.entries():
        if keys and key not in keys and t['name'] not in keys: continue
        rows = (rows_by_key or {}).get(key)
        if rows is None:
            try: rows = grade_rows(key)
            except Exception as e:
                if out: out('  ! %s: grades not available (%r) - build the copy first with `recoder status %s`' % (key, e, t['name']))
                continue
        if not rows:
            if out: out('  ! %s: no function list (no build copy?)' % key)
            continue
        funcs = [r[1] for r in rows]; notes, tnotes = guesses(key, t, funcs, docs); cnt = {}
        seen = set()
        for cu, fn, g, osz, rsz in rows:
            if fn in seen and g in ('foreign', 'extra'): continue
            pv = classify(g, notes.get(fn))
            if fn in seen:                                   # the same name in several CUs (weak symbol): keep the best verdict
                old = con.execute('select prov from functions where target=? and func=?', (key, fn)).fetchone()
                if old and old[0] in ('confirmed', 'bytes-only'): continue
            seen.add(fn)
            ns = notes.get(fn) or []
            if g == 'renum': ns = ns + [('grade', 'same code, only the clone number differs')]
            note = note_text(ns)
            if con.execute('select 1 from functions where target=? and func=?', (key, fn)).fetchone():
                con.execute('update functions set prov=?, provnote=? where target=? and func=?', (pv, note, key, fn))
            elif pv is not None and (key not in core.TARGETS or not core.feat(key, 'dwarf')):        # no rows are created for search targets (scan manages them), nor for foreign copies and functions absent from the original
                con.execute('insert into functions(target,cu,func,base,state,osize,rsize,updated,prov,provnote) values(?,?,?,?,?,?,?,?,?,?)',
                            (key, cu, fn, core.base_name(fn), g if g != 'foreign' else 'foreign', osz, rsz, now(), pv, note))
        # clear prov of old rows that are not in this list (changed symbol numbers)
        for (fn,) in con.execute('select func from functions where target=? and prov is not null', (key,)).fetchall():
            if fn not in seen: con.execute('update functions set prov=null, provnote=null where target=? and func=?', (key, fn))
        con.execute('create table if not exists provmeta(target text primary key, at text, notes text)')
        con.execute('insert or replace into provmeta values(?,?,?)', (key, now(), json.dumps(tnotes[:400], ensure_ascii=False)))
        con.commit(); res[key] = counts(key)
        if out: out('  %-22s %s' % (label, fmt_counts(res[key])))
    return res

def counts(key):
    """Functions per label (clones counted with their function, see tally)."""
    c = {}
    for pv, _ in tally(db().execute("select cu, func, prov from functions where target=? and prov is not null", (key,)).fetchall()).values(): c[pv] = c.get(pv, 0) + 1
    return dict(confirmed=c.get('confirmed', 0), bytes=c.get('bytes-only', 0), unverified=c.get('unverified', 0))

def fmt_counts(c): return 'confirmed %d / bytes-only %d / unverified %d' % (c['confirmed'], c['bytes'], c['unverified'])

def short(key):
    """Short label for the status table ('' without a record)."""
    try: c = counts(key)
    except Exception: return ''
    return '%d/%d/%d' % (c['confirmed'], c['bytes'], c['unverified']) if sum(c.values()) else ''

LEGACY_KINDS = {'\uc790\ub9ac\ud45c\uc2dc': 'placeholder', '\uc18c\uc2a4\uc8fc\uc11d': 'comment', '\uc8fd\uc740\uac00\ub4dc': 'dead-guard', '\ud0d0\uc0c9': 'search', '\uc218\ub3d9': 'manual', '\ubb38\uc11c': 'doc', '\ub4f1\uae09': 'grade'}   # kind labels of early versions

def kinds(note):
    """Note kinds of a provnote (text that is no known kind - a cut note, a separator inside old text - is not one)."""
    ks = {LEGACY_KINDS.get(k, k) for k in (x.split(':', 1)[0].strip() for x in (note or '').split(' | ') if ':' in x)}
    return sorted(k for k in ks if k in MARKS or k in OTHER)

def dwarf_kind(origf, stems=None):
    """Debug information of the original: none / line table only (-g1 - no variable or parameter names) / with variables."""
    from . import fcmp
    try:
        O = fcmp.load(status.EB + '/' + origf)
        if not O.e.has_dwarf_info() or O.e.get_section_by_name('.debug_info') is None: return 'none'
        dw = O.e.get_dwarf_info(); n = 0
        for cu in dw.iter_CUs():
            nm = cu.get_top_DIE().attributes.get('DW_AT_name')
            if stems and (nm is None or os.path.splitext(os.path.basename(nm.value.decode(errors='replace').replace('\\', '/')))[0] not in stems): continue
            for d in cu.iter_DIEs():
                if d.tag in ('DW_TAG_formal_parameter', 'DW_TAG_variable') and 'DW_AT_name' in d.attributes and d.get_parent() is not None and d.get_parent().tag == 'DW_TAG_subprogram': return 'with variables'
                n += 1
                if n > 4000: break
            if n > 4000: break
        return 'line table and function names only (-g1)'
    except Exception as e: return 'could not be read'

def _merge_notes(notes):
    """provnote texts of the symbols of one function -> one text (each note once, in the order of note_text)."""
    seen = []
    for n in notes:
        for x in (n or '').split(' | '):
            if x and x not in seen: seen.append(x)
    return ' | '.join(seen)

def functions(key):
    """Functions of a report unit with a label -> [(CU, function, label, [symbols], note)] (clones joined, see tally), by CU and name."""
    rows = db().execute("select cu, func, prov, provnote from functions where target=? and prov is not null order by cu, func", (key,)).fetchall()
    note = {(cu, fn): n for cu, fn, pv, n in rows}
    return [(cu, f, pv, syms, _merge_notes([note[(cu, x)] for x in syms])) for (cu, f), (pv, syms) in sorted(tally([r[:3] for r in rows]).items())]

def summary(name, v=False, limit=40):
    """Summary text of a target (status name or report unit key)."""
    con = db(); L = []
    for key, label, t, origf, prodrel, done in status.entries():
        if name not in (key, t['name']): continue
        c = counts(key)
        if not sum(c.values()): L.append('%s: no provenance record - `recoder prov %s --refresh`' % (label, name)); continue
        rows = functions(key); nsym = sum(len(r[3]) for r in rows)
        dk = dwarf_kind(origf, {os.path.basename(o)[:-2] for o in status.objs_of(t)} if t.get('objs') else None)
        L.append('%s  %s   (debug information of the original: %s%s)' % (label, fmt_counts(c), dk, '' if dk == 'with variables' else ' -> names of locals and parameters are all guesses'))
        if nsym != len(rows): L.append('  %d functions (%d symbols: the clones of a function - .part.N, .constprop.N, ... - are counted with it)' % (len(rows), nsym))
        kc = {}
        for cu, fn, pv, syms, note in rows:
            if pv != 'bytes-only': continue
            ks = [x for x in kinds(note) if x in MARKS]; k = 'tagged document record only' if ks == ['doc'] else ('applied by search / by hand' if set(ks) <= {'search', 'manual', 'dead-guard', 'doc'} else 'source marker (placeholder, comment)')
            kc[k] = kc.get(k, 0) + 1
            for x in ks: kc['· ' + x] = kc.get('· ' + x, 0) + 1
        if kc: L.append('  what bytes-only rests on: ' + ', '.join('%s %d' % (k, kc[k]) for k in ('source marker (placeholder, comment)', 'applied by search / by hand', 'tagged document record only') if k in kc) +
                        '   by note kind: ' + ' '.join('%s %d' % (k[2:], n) for k, n in sorted(kc.items()) if k.startswith('· ')))
        bycu = {}
        for cu, fn, pv, syms, note in rows: bycu.setdefault(cu, {}).setdefault(pv, 0); bycu[cu][pv] += 1
        for cu in sorted(bycu):
            b = bycu[cu]
            if v or b.get('bytes-only') or b.get('unverified'): L.append('    %-26s confirmed %d / bytes-only %d / unverified %d' % (cu, b.get('confirmed', 0), b.get('bytes-only', 0), b.get('unverified', 0)))
        show = lambda cu, fn, syms, note: '  %-12s %-44s %s' % (cu[:12], (core.base_name(fn) + (' (%d symbols)' % len(syms) if len(syms) > 1 else ''))[:44], (note or '')[:(400 if v else 150)])
        shown = 0
        for cu, fn, pv, syms, note in rows:
            if pv != 'bytes-only' or shown >= limit: continue
            shown += 1; L.append(show(cu, fn, syms, note))
        nb = sum(1 for r in rows if r[2] == 'bytes-only')
        if nb > shown: L.append('  ... %d more bytes-only (-v or --limit)' % (nb - shown))
        men = [r for r in rows if r[2] == 'confirmed' and 'mention' in kinds(r[4])]
        if men:
            L.append('  confirmed, but named near a guess word in the prose of a document (mention - the label is not changed by it): %d%s' % (len(men), ':' if v else '  (-v lists them)'))
            if v:
                for cu, fn, pv, syms, note in men[:limit]: L.append(show(cu, fn, syms, note))
                if len(men) > limit: L.append('  ... %d more mentions (--limit)' % (len(men) - limit))
        m = con.execute('select at, notes from provmeta where target=?', (key,)).fetchone() if con.execute("select 1 from sqlite_master where name='provmeta'").fetchone() else None
        if m:
            tn = json.loads(m[1] or '[]')
            L.append('  target-level notes (not attached to a function): %d lines%s  [updated %s]' % (len(tn), ':' if (v and tn) else '', m[0]))
            if v:
                for x in tn[:30]: L.append('    ' + x[:200])
    return '\n'.join(L) if L else 'unknown target: %s' % name
