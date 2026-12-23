"""`recoder status --all`: build every report unit of the configuration ([unit.*]) in a copy -> record SHA equality and the grade
counts (fcmp) per CU in the DB (status table) and warn when something got worse than the previous record. The source tree is
only read (builds happen in copies; products live below the status work directory of the configuration).
Where the original has debug information for functions the scope trees are compared too (scopes.py: inlined call sites with their
call lines, lexical blocks, declaration lines, extents - what the line table does not show) and counted in the record."""
import os, sys, re, json, glob, time, shutil, hashlib, subprocess
from concurrent.futures import ThreadPoolExecutor
from . import core
from .core import P, db, now

C = core.C
ST = C.status_dir                 # root of build copies and products
EB = C.originals

# report units (order = order in the configuration file = report order). done=True: already identical to the original (SHA equality is expected).
TARGETS = C.units
BYNAME = {t['name']: t for t in TARGETS}
SKIP = C.copy_skip

def entries():
    """Report entries: (key, display name, build unit, original file, relative path of the product, done)."""
    out = []
    for t in TARGETS:
        for o, p in t['prod']:
            key = o[:-4] if t.get('split') else t['name']
            out.append((key, o if t.get('split') else t['label'], t, o, p, t['done']))
    return out

def root_of(t): return '%s/%s/%s' % (ST, C.sources_rel, t['dir'])

def link_project_dirs(base):
    """Symlink project directories next to the build copy (link_dirs of the configuration: tools, originals, headers that build scripts reach by relative path)."""
    os.makedirs(base + '/' + C.sources_rel, exist_ok=True)
    for d in C.link_dirs:
        if not os.path.lexists(base + '/' + d) and os.path.exists(P + '/' + d):
            try: os.symlink(P + '/' + d, base + '/' + d)
            except FileExistsError: pass

def copy_aux(base, aux):
    """Files of other target directories that a build script calls (aux of the configuration): put into the copy at the same path relative to the sources."""
    for rel in aux:
        dst = '%s/%s/%s' % (base, C.sources_rel, rel)
        if not os.path.exists(dst):
            os.makedirs(os.path.dirname(dst), exist_ok=True); tmp = '%s.tmp%d' % (dst, os.getpid())
            shutil.copyfile(C.sources + '/' + rel, tmp); os.replace(tmp, dst)       # whole or not there: another build may be about to read it

def aux_owners(aux, names, own, fmt):
    """Lock files of the copies that hold the aux files of a build: aux paths are relative to the sources, so their first part is the
    directory of another unit / target (names = {directory: name}); fmt % name is its lock file. The own directory is left out."""
    return [fmt % names[d] for d in {rel.split('/')[0] for rel in aux} if d in names and d != own]

def prepare(t):
    """<sources>/<dir> -> copy at <status work directory>/<sources>/<dir> (build directories excluded)."""
    link_project_dirs(ST)
    root = root_of(t); shutil.rmtree(root, ignore_errors=True)
    shutil.copytree(C.sources + '/' + t['dir'], root, symlinks=True, ignore=shutil.ignore_patterns(*SKIP))
    for f in t.get('clean', []):
        if os.path.exists(root + '/' + f): os.unlink(root + '/' + f)
    copy_aux(ST, t.get('aux', ()))
    return root

def stale(t, root=None, src=None):
    """Is the status build copy of unit t not of the current sources? -> None (it is: every source file of the unit is in the
    copy with the same bytes), or what is not: `no build copy`, `<file> differs from the copy`, `<file> is not in the copy`.
    Build directories and objects are left out (copy_skip of the configuration). An edit that was applied after the copy was
    built - `recoder apply-patch` writes the sources, not the copy - shows here. (root / src: the two directories, when they
    are not those of the unit.)"""
    import fnmatch, filecmp
    root = root or root_of(t); src = src or C.sources + '/' + t['dir']
    if not os.path.isdir(root): return 'no build copy'
    for d, ds, fs in os.walk(src):
        ds[:] = sorted(x for x in ds if not any(fnmatch.fnmatch(x, p) for p in SKIP))
        rel = os.path.relpath(d, src)
        for f in sorted(fs):
            if any(fnmatch.fnmatch(f, p) for p in SKIP) or f.endswith(('.o', '.pyc')): continue
            a = os.path.join(d, f); b = os.path.join(root, rel, f); name = os.path.normpath(os.path.join(rel, f))
            if not os.path.exists(b): return '%s is not in the copy' % name
            if not filecmp.cmp(a, b, shallow=False): return '%s differs from the copy' % name
    return None

def copy_lock(t):
    """Lock of the build copy of unit t: the copy is deleted and rebuilt in place, so one process at a time rebuilds it (exclusive)
    and a process that reads its .o files keeps others from rebuilding meanwhile (shared, see use_copy)."""
    return core.lock('%s/locks/%s.lock' % (ST, t['name']))

_IN_USE = [None]
def use_copy(t, exclusive=False, on_wait=None):
    """Take the lock of the build copy of unit t and keep it while this process works with the copy - until it asks for another unit or
    ends. exclusive: to rebuild the copy; shared: to read the products and to check whether the copy is stale (readers run side by
    side, nobody rebuilds meanwhile). A process holds the copy of one unit at a time (the previous one is let go first), so two
    processes never wait for each other. on_wait(): called when the lock is not free at once (see core.Lock.acquire)."""
    L = copy_lock(t)
    if _IN_USE[0] is not None and _IN_USE[0] is not L: _IN_USE[0].release()
    _IN_USE[0] = L; L.acquire(shared=not exclusive, on_wait=on_wait); L.keep = True
    return L

def build(t, log=None):
    """Run build.sh in the copy -> dict(rc, sec, out (tail of the output), root). The copy is locked while it is rebuilt."""
    with copy_lock(t), core.shared(aux_owners(t.get('aux', ()), {u['dir']: u['name'] for u in TARGETS}, t['dir'], ST + '/locks/%s.lock')):
        root = prepare(t); t0 = time.time()
        env = core.build_env(); env.update({k: v.format(root=root) for k, v in t['env'].items()})
        cmd = [c.format(root=root) for c in t['cmd']]
        r = subprocess.run(cmd, cwd=root, env=env, capture_output=True, text=True, errors='replace', stdin=subprocess.DEVNULL)
        txt = r.stdout + ('\n--- stderr\n' + r.stderr if r.stderr.strip() else '')
        os.makedirs(ST + '/logs', exist_ok=True); open('%s/logs/%s.log' % (ST, t['name']), 'w').write(txt)
    return dict(rc=r.returncode, sec=time.time() - t0, out=txt, root=root)

def sha(p):
    h = hashlib.sha256(); h.update(open(p, 'rb').read()); return h.hexdigest()

def objs_of(t, root=None):
    if not t.get('objs'): return []
    return sorted(glob.glob((root or root_of(t)) + '/' + t['objs']))

# ---------------------------------------------------------------- compare and record
KEYS = ('match', 'align', 'diff', 'missing', 'renum', 'foreign', 'extra')

def _target_missing(O, rows, have):
    """Original without DWARF: functions of the original inside the address range of user code that are in none of the .o files."""
    from . import fcmp
    span = [x['oaddr'] for x in rows if x.get('oaddr') is not None and x.get('main')]
    if not span: return []
    lo, hi = min(span), max(span); out = []
    for n, sh, v, sz, t, bd in O.syms:
        if t != 'STT_FUNC' or not sz or sh == 'SHN_UNDEF' or not lo <= (v & ~1) <= hi: continue
        if fcmp.nclone(n) in have or n.startswith('__'): continue
        out.append(n)
    return sorted(set(out))

def _dnote(x):
    """What `status -v` adds to the first difference of a function that differs: the diff line count d and the branch targets that
    differ bt (fcmp.body_diff), with the sentence for it when the instructions are the same - d0 with bt > 0 is another block order."""
    if x.get('grade') != 'diff' or 'diff' not in x: return ''
    s = '  d%d bt%d' % (x['diff'], x.get('bt', 0)) + (' pool%d' % x['pool'] if x.get('pool') else '')
    return s + (' {%s}' % x['layout'] if x.get('layout') and (not x['diff'] or x.get('bt_swap')) else '')

def grade(t, origf, prodrel, root=None):
    """Grade counts per CU of one report unit. -> dict(total={...}, cu={CU: {...}}, unver, bad=[(CU, function, grade, note)],
    scopes = None | dict(total = scopes.totals over the unit, cu = {CU: totals}, paired, bad = [(CU, function, grade, brief, [detail lines])]))"""
    from . import fcmp, scopes
    root = root or root_of(t); orig = EB + '/' + origf
    tot = {k: 0 for k in KEYS}; cu = {}; bad = []; unver = 0; rows = []; have = set(); res = []
    objs = objs_of(t, root) if t.get('objs') else [root + '/' + prodrel]       # a unit without .o files: linked file against linked file
    O = fcmp.load(orig)
    for o in objs:
        r = fcmp.compare_obj(orig, o, diff=True); R = fcmp.load(o)
        name = os.path.basename(o)[:-2] if o.endswith('.o') else os.path.basename(o)
        cu[name] = {k: r['count'][k] for k in KEYS}; unver += r['unver']; res.append((name, o, r))
        for k in KEYS: tot[k] += r['count'][k]
        for x in r['funcs']:
            g = 'foreign' if x.get('foreign') else ('renum' if x['renum'] else x['grade'])
            if 'si' in x:
                sh = R.syms[x['si']][1]; sn = R.secs[sh].name if isinstance(sh, int) else ''
                x['main'] = not sn.startswith(('.text.startup', '.text.unlikely', '.text.exit', '.text.hot'))
                have.add(fcmp.nclone(x['name'])); x['weaksym'] = R.syms[x['si']][5] == 'STB_WEAK'; x['cuname'] = name
            x['_cu'] = name; rows.append(x)
            if g in ('align', 'diff', 'missing', 'renum'): bad.append((name, x['name'], g, (x.get('note') or (('@+0x%x %s' % (x['at'], x['why'])) if x.get('at') is not None else '')) + _dnote(x)))
    # weak symbols (the linker keeps one copy): when the copy of another CU matches the original, the mismatch of this CU is a 'foreign copy'
    okw = {x['name'] for x in rows if x['grade'] in ('match', 'align')}
    for x in rows:
        if x['grade'] == 'diff' and not x.get('foreign') and not x['renum'] and x.get('weaksym') and x['name'] in okw:
            x['foreign'] = True; tot['diff'] -= 1; tot['foreign'] += 1; cu[x['cuname']]['diff'] -= 1; cu[x['cuname']]['foreign'] += 1
            bad[:] = [b_ for b_ in bad if not (b_[0] == x['cuname'] and b_[1] == x['name'])]
    # conversely, when no CU matches (only foreign), turn it back into a real mismatch
    for x in rows:
        if x.get('foreign') and x['name'] not in okw:
            okw.add(x['name']); tot['foreign'] -= 1; tot['diff'] += 1; bad.append(('(weak symbol)', x['name'], 'diff', 'the copy of every CU differs from the original'))
    if t.get('objs') and not O.rel and not getattr(O, '_cu_dwarf', False):
        ms = _target_missing(O, rows, have)
        tot['missing'] += len(ms); bad += [('(target)', n, 'missing', 'inside the user-code range of the original but in no .o') for n in ms]
        if ms: cu['(missing from the whole target)'] = dict({k: 0 for k in KEYS}, missing=len(ms))
    sc = None                                              # the scope trees of the debug information (after the weak symbols are sorted out: a foreign copy is not compared)
    if t.get('scopes', True):                              # (a unit can switch the comparison off: scopes = false)
        for name, o, r in res:
            try: x = scopes.compare(orig, o, r)
            except Exception as e: x = None; sc = sc or dict(total=None, cu={}, paired=0, bad=[]); sc['error'] = repr(e)[:160]
            if x is None: continue
            sc = sc or dict(total=None, cu={}, paired=0, bad=[]); T = scopes.totals(x['funcs']); sc['total'] = scopes.add(sc['total'], T); sc['paired'] += x['paired']
            if any(v[0] for v in T.values()): sc['cu'][name] = T
            sc['bad'] += [(name, f, d['grade'], scopes.brief(d), scopes.lines(d, head=False)) for f, d in sorted(x['funcs'].items())]
        if sc is not None and sc['total'] is None: sc = None
    funcs = [(x.get('cuname') or x.get('_cu') or '', x['name'], 'foreign' if x.get('foreign') else ('renum' if x['renum'] else x['grade']), x.get('osize'), x.get('rsize')) for x in rows]
    funcs += [('(target)', n, 'missing', None, None) for n in (ms if (t.get('objs') and not O.rel and not getattr(O, '_cu_dwarf', False)) else [])]
    return dict(total=tot, cu=cu, unver=unver, bad=bad, funcs=funcs, scopes=sc, num=unit_num(t, origf, res), line=unit_lines(t, origf, res))

def unit_lines(t, origf, res):
    """The `line` of a unit, as the apply path counts it (core.line_funcs per CU: the functions whose code matches the original
    and whose line table differs from it row by row) -> {CU: {function: [rows that differ as a multiset - the `rows` of variants
    and apply-patch -, rows that differ place by place]}} for the CUs of the search target of
    the same name and original; None when the unit is no such target or its line tables are not compared. res = [(CU, object,
    result of the comparer)]."""
    T = core.TARGETS.get(t['name'])
    if not T or not t.get('objs') or os.path.basename(T['orig']) != os.path.basename(origf) or not core.feat(t['name'], 'lines'): return None
    out = {}
    for name, o, r in res:
        if name not in T['cus']: continue
        try: out[name] = core.line_funcs(t['name'], o, r) or {}
        except Exception as e: out[name] = None
    return out

def line_text(ln, show=5):
    """unit_lines in one clause: `line 2 over 9 CU(s), 5 row(s) differ (main: draw 3, ...)` - the count is the `line`
    of apply-patch, the rows those of its row measure (line, discriminator, statement flag as a multiset: what `variants`
    shows as `rows N`); a function with the rows of the original at other offsets reads `0 (... at other places: N)`.
    show: how many functions are named (None: all of them - `status -v`)."""
    if ln is None: return ''
    parts = [(cu, f, n if isinstance(n, (list, tuple)) else [n, n]) for cu, d in ln.items() for f, n in (d or {}).items()]; err = [cu for cu, d in ln.items() if d is None]
    one = lambda n: '%d' % n[0] if n[0] else '0 (the rows of the original at other places: %d)' % n[1]
    return 'line %d over %d CU(s)%s%s' % (len(parts), len(ln), ', %d row(s) differ (%s%s)' % (sum(n[0] for _, _, n in parts), ', '.join('%s: %s %s' % (cu, core.base_name(f)[:40], one(n)) for cu, f, n in (parts if show is None else parts[:show])), ' ...' if (show is not None and len(parts) > show) else '') if parts else '',
                                         '; not read: %s' % ', '.join(err) if err else '')

def unit_num(t, origf, res):
    """The `num` of a unit, as the apply path counts it (search.fullbuild: core._numgap per CU - the numbered symbols whose gap
    differs from the original's, or for a target scored by function order the functions out of place in the object) -> {CU: num}
    for the CUs of the search target of the same name and original; None when the unit is no such target. res = [(CU, object, ...)]."""
    T = core.TARGETS.get(t['name'])
    if not T or not t.get('objs') or os.path.basename(T['orig']) != os.path.basename(origf) or not core.feat(t['name'], 'numgap'): return None
    out = {}
    for name, o, _ in res:
        if name not in T['cus']: continue
        try: out[name] = core._numgap(t['name'], o, name)
        except Exception: out[name] = None
    return out

def link_info(orig, prod, identical=False, objs=None):
    """The linked file of a unit against the original (layout.py) -> dict(sha, orig_sha, size, identical, rows = the figures of
    layout.compare without a build before (`.text`, LOAD segments, size of the file), sections = other loaded sections whose size
    is not the original's, order = dict(funcs, moved (functions out of place), first[names with their shift], only_orig,
    only_rebuilt, glue = stubs of the linker out of place - counted apart from the functions: no source moves them -, glue_first), unwind = layout.unwind (ARM unwind tables, entry by entry) | None, m / o = {figure: value} of the rebuild / the
    original - kept in the record so that the next status can say what moved away, dies = dies.state: the entries of
    .debug_info that do not stand at the place of the original, per compilation unit - the abstract instances of inlined
    functions among them, whose order no size and no function shows | None: no debug information, names = numsyms.name_diff:
    the numbered local symbols - `CSWTCH.N`, static locals, clones - whose name is not the original's, per FILE symbol; what
    `num` does not see for a target scored by function order, nor when every number of a unit is shifted alike). A file that is the original:
    only the digests and the figures. objs: the objects the file was linked from - a function of order.first then carries
    `cu`, the object that defines it (layout.owners: a local function that several units define under one name is told apart)."""
    from . import layout, dies
    O = layout.read(orig); R = layout.read(prod); c = layout.compare(O, None, R)
    out = dict(sha=R['sha'], orig_sha=O['sha'], size=R['size'], identical=R['sha'] == O['sha'], rows=c['rows'], sections=c['sections'][:12], m=layout.measures(R), o=layout.measures(O), order=None, unwind=None, dies=None)
    if out['identical'] or not R.get('elf') or not O.get('elf'): return out
    try:
        od = layout.order(orig, prod); out['order'] = dict(funcs=od['funcs'], moved=len(od['moved']), first=od['moved'][:8], only_orig=od['only_orig'], only_rebuilt=od['only_rebuilt'], glue=len(od.get('glue') or ()), glue_first=(od.get('glue') or [])[:6])
        if od['moved'] and objs:
            own = layout.owners(prod, objs)
            for m in out['order']['first']:
                if own.get(m['func']): m['cu'] = own[m['func']]
    except Exception as e: out['order_error'] = repr(e)[:160]
    try: out['dies'] = dies.state(orig, prod)
    except Exception as e: out['dies_error'] = repr(e)[:160]
    try:
        from .tools import numsyms
        nd = numsyms.name_diff(orig, prod)
        if nd is not None: out['names'] = dict(n=nd['n'], differ=nd['differ'], cus={cu: rows[:12] for cu, rows in list(nd['cus'].items())[:12]})
    except Exception as e: out['names_error'] = repr(e)[:160]
    try:
        u = layout.unwind(orig, prod)
        if u is not None: out['unwind'] = dict(u, differ=u['differ'][:40])
    except Exception as e: out['unwind_error'] = repr(e)[:160]
    try:                                                          # where the bytes differ, section by section, and what kind of difference it is - what the grades of the functions do not say (secdiff.py)
        from . import secdiff
        w = secdiff.diff(orig, prod)
        if w is not None: out['why'] = w
    except Exception as e: out['why_error'] = repr(e)[:160]
    return out

WHY_FEW = 3            # `status` says where the bytes of a unit differ (one line) when at most this many of its functions do not match

def why_lines(rows, few=WHY_FEW):
    """The default output of `status`: one line per unit whose linked file is not the original while (nearly) every function
    matches - the sections whose bytes differ with the first difference, and the kind of difference the function grades do not
    show: the strings of `.rodata` in another order (with the function that references the string that moved), the stubs of
    the linker in another order, the build-id (secdiff.summary). -> text lines."""
    from . import secdiff
    L = []
    for key, label, done, cur, prev, note in rows:
        lk = cur.get('link') or {}; c = cur.get('total') or {}
        if not cur.get('built') or cur.get('sha_ok') or not lk.get('why'): continue
        bad = sum(c.get(k, 0) or 0 for k in ('align', 'diff', 'missing', 'renum'))
        if bad > few: continue
        L.append('  %-20s %s, sha256 differs - %s' % (label, 'every function matches' if not bad else '%d function(s) do not match' % bad, secdiff.summary(lk['why'])))
    return L

def _has_dwarf(path):
    from . import dies
    return bool(dies.units(path))

def link_lines(rows):
    """`status -v`: the linked file of each unit - SHA-256 next to the original's, the layout figures (`=`: the original's), the
    order of its functions (each function out of place with the CU that defines it), the entries of .debug_info out of place,
    the unwind tables, the num of the unit as apply-patch counts it, its `line` (functions whose code matches and whose line
    table differs, with the rows that do - unit_lines) and the numbered symbols with another name (names) -> text lines."""
    from . import layout, dies
    from .tools import numsyms
    L = []
    for key, label, done, cur, prev, note in rows:
        lk = cur.get('link')
        if not lk: continue
        if lk.get('error'): L.append('  %-20s not read: %s' % (label, lk['error'])); continue
        head = '  %-20s sha256 %s' % (label, lk['sha'][:16])
        if lk['identical']: L.append(head + ' = the original (IDENTICAL)   ' + layout.text(lk, base=False)); continue
        L.append(head + ' (original %s)   %s' % (lk['orig_sha'][:16], layout.text(lk, base=False)))
        pad = ' ' * 23
        if lk.get('sections'): L.append(pad + 'other loaded sections: ' + ', '.join('%s %s (original %s)' % (s['name'], '-' if s['after'] is None else '%#x' % s['after'], '-' if s['orig'] is None else '%#x' % s['orig']) for s in lk['sections']))
        od = lk.get('order'); x = ''
        if od: x = 'order: %d functions both have, %s' % (od['funcs'], 'in the order of the original' if not od['moved'] else '%d out of place (%s%s)' % (od['moved'], ', '.join('%s%s %+d' % ('%s: ' % m['cu'] if m.get('cu') else '', m['func'][:40], m['by']) for m in od['first'][:5]), ' ...' if od['moved'] > 5 else '')) + \
                   ('; only in the original %d, only in the rebuild %d' % (od['only_orig'], od['only_rebuilt']) if od['only_orig'] or od['only_rebuilt'] else '') + \
                   ('; ' + layout.glue_text(od.get('glue_first') or [], od['glue']) if od.get('glue') else '')
        nm = cur.get('num')
        if nm is not None:
            parts = ['%s %s' % (cu, v) for cu, v in nm.items() if v]
            x += ('   ' if x else '') + 'num %d over %d CU(s)%s' % (sum(v or 0 for v in nm.values()), len(nm), ' (%s)' % ', '.join(parts[:8]) + (' ...' if len(parts) > 8 else '') if parts else '')
        lt = line_text(cur.get('line'), show=None)              # (-v: every function, none cut)
        if lt: x += ('   ' if x else '') + lt
        if x: L.append(pad + x)
        if lk.get('names') and lk['names'].get('differ'): L.append(pad + 'names: ' + numsyms.name_text(lk['names'], 5) + ' - the symbol table of the linked file differs by them (`num` counts gaps between the numbers, or the function order: it does not see a name)')
        if lk.get('dies'): L.append(pad + 'dies: ' + dies.text(lk['dies']) + ('; attrs: ' + dies.attrs_text(lk['dies'], 12) if lk['dies'].get('attrs') else ('; attrs: every attribute of the paired entries is the original\'s' if lk['dies'].get('attrs') == 0 else '')))
        if lk.get('unwind'): L.append(pad + 'unwind: ' + layout.unwind_text(lk['unwind']))
        if lk.get('why'):                                         # (-v: where the bytes differ, every section - secdiff.lines)
            from . import secdiff
            sl = secdiff.lines(lk['why'])
            if sl: L.append(pad + 'bytes that differ, section by section (first difference as +offset in the section = address; a section of another size: everything behind the first difference may only be shifted):'); L += [pad + '  ' + x for x in sl]
    return L

SCHEMA = core.SCHEMA

def last(con, key):
    r = con.execute('select at, built, sha_ok, total, cu, rsize from status where key=? order by id desc limit 1', (key,)).fetchone()
    if not r: return None
    tot = json.loads(r[3] or '{}'); lk = tot.pop('link', None)        # (the layout figures of the linked file are kept with the totals and handed on apart: the totals stay the grade counts)
    return dict(at=r[0], built=r[1], sha_ok=r[2], total=tot, cu=json.loads(r[4] or '{}'), rsize=r[5], link=lk)

def worse(prev, cur):
    """List of the points that got worse than the previous record."""
    w = []
    if prev is None: return w
    if prev['built'] and not cur['built']: w.append('build failed (succeeded before)')
    if prev['sha_ok'] and not cur['sha_ok']: w.append('SHA equal -> different')
    p, c = prev['total'], cur['total']
    if p and c:
        if c.get('match', 0) < p.get('match', 0): w.append('match %d → %d' % (p.get('match', 0), c.get('match', 0)))
        if c.get('match', 0) + c.get('align', 0) < p.get('match', 0) + p.get('align', 0): w.append('match+align %d → %d' % (p.get('match', 0) + p.get('align', 0), c.get('match', 0) + c.get('align', 0)))
        for k in ('diff', 'missing'):
            if c.get(k, 0) > p.get(k, 0): w.append('%s %d → %d' % (k, p.get(k, 0), c.get(k, 0)))
        for n, v in cur['cu'].items():
            q = prev['cu'].get(n)
            if q and (v.get('match', 0) + v.get('align', 0) < q.get('match', 0) + q.get('align', 0)): w.append('CU %s match+align %d → %d' % (n, q.get('match', 0) + q.get('align', 0), v.get('match', 0) + v.get('align', 0)))
        ps, cs = p.get('scopes'), c.get('scopes')          # the scope trees of the debug information: entries that differ from the original, per kind
        for k, what in (('calls', 'inline call sites that differ (call line, order, nesting)'), ('blocks', 'lexical blocks that differ'), ('decls', 'declaration lines that differ'), ('extents', 'inline / block extents that differ')):
            if ps and cs and cs[k][1] > ps[k][1]: w.append('%s %d → %d' % (what, ps[k][1], cs[k][1]))
        if isinstance(p.get('dies'), int) and isinstance(c.get('dies'), int) and c['dies'] > p['dies']:      # the entries of .debug_info (dies.py): more of them out of place than in the previous record
            w.append('entries of .debug_info out of place (the order of the abstract instances of inlined functions, ...) %d → %d' % (p['dies'], c['dies']))
        if isinstance(p.get('attrs'), int) and isinstance(c.get('attrs'), int) and c['attrs'] > p['attrs']:   # the attributes of the entries of .debug_info (DW_AT_inline, a type, a declaration line): more of them differ
            w.append('attributes of entries of .debug_info that differ from the original (DW_AT_inline, a type, a declaration line, ...) %d → %d' % (p['attrs'], c['attrs']))
    pl, cl = prev.get('link'), cur.get('link')             # the linked file: a figure (`.text`, a LOAD segment, the size) further from the original's than in the previous record
    if p and c:
        if pl and cl and cl.get('m') and cl.get('o') and pl.get('m') and not cur.get('sha_ok'):
            for n, o in cl['o'].items():
                a, b = cl['m'].get(n), pl['m'].get(n)
                if a is not None and b is not None and abs(a - o) > abs(b - o):
                    f = (lambda v: '%d' % v) if n == 'size' else (lambda v: '%#x' % v)
                    w.append('link layout: %s %s → %s, further from the original (%s)' % (n, f(b), f(a), f(o)))
    return w

SOFT = ('link layout:',)          # how the warnings begin that are no regression of a build, a SHA, a function or the debug information

def soft(text):
    """Is a warning of worse() / run_all() a soft one: a layout figure of the linked file (`.text`, a LOAD segment, the size
    of the file) further from the original than in the previous record - which an edit that brings one function to the
    original can cause by the functions it does not alter (the link gate of `apply-patch` lets such an edit pass and says so).
    `recoder status --lenient` ends with exit code 0 when every warning is soft; every other warning - a build that failed,
    a SHA that was equal, fewer matches, more functions that differ or are missing, more debug-information entries that
    differ, a unit marked done that differs, a --no-build copy that is not of the current sources - is a failure."""
    return str(text).startswith(SOFT)

def run_all(names=None, J=8, do_build=True, record=True, verbose=False):
    """Build the targets (all when empty) -> compare -> record. -> (rows, warnings)
    do_build=False (--no-build): the products of the copies as they stand are compared. A copy that is not of the current sources
    (stale: a source file differs from the copy - an edit applied since it was built) is compared all the same, marked
    (cur['stale'], the note of its row), warned about and not recorded."""
    con = db(); con.executescript(SCHEMA)
    ts = [t for t in TARGETS if not names or t['name'] in names or any(o[:-4] in names for o, _ in t['prod'] if t.get('split'))]
    B = {}
    if do_build:
        def one(t):
            r = build(t); print('  built %-18s %.0f s' % (t['name'], r['sec']), flush=True); return t['name'], r
        with ThreadPoolExecutor(J) as ex: B = dict(ex.map(one, ts))
    rows = []; warns = []; recs = []; old = {}
    for key, label, t, origf, prodrel, done in entries():
        if t not in ts: continue
        use_copy(t)                                       # nobody rebuilds this copy while it is compared
        root = root_of(t); prod = root + '/' + prodrel; orig = EB + '/' + origf
        cur = dict(built=int(os.path.exists(prod)), sha_ok=0, total={}, cu={}, rsize=None)
        note = ''
        if not do_build:                                  # --no-build: the copy as it stands - is it of the current sources? (an edit applied since it was built is not in it)
            if t['name'] not in old: old[t['name']] = stale(t)
            if old[t['name']]: cur['stale'] = old[t['name']]; note = 'STALE COPY (%s): the figures are those of the copy, not of the current sources' % old[t['name']]
        if cur['built']:
            cur['sha_ok'] = int(sha(prod) == sha(orig)); cur['rsize'] = os.path.getsize(prod)
            try:                                              # the linked file itself: digest, layout figures, order of the functions, unwind tables (layout.py)
                cur['link'] = link_info(orig, prod, objs=objs_of(t, root) if t.get('objs') else None)
            except Exception as e: cur['link'] = dict(error=repr(e)[:160])
            try:
                g = grade(t, origf, prodrel, root); cur['total'] = g['total']; cur['cu'] = g['cu']; cur['bad'] = g['bad']; cur['unver'] = g['unver']; cur['funcs'] = g['funcs']; cur['num'] = g.get('num'); cur['line'] = g.get('line')
                ds = (cur.get('link') or {}).get('dies')    # (kept in the record with the grade counts: total['dies'] = entries of .debug_info out of place; a file that is the original has none)
                if ds is not None:
                    cur['total']['dies'] = ds['dist']
                    if ds.get('attrs') is not None: cur['total']['attrs'] = ds['attrs']      # (the attributes of the paired entries that differ - dies.attr_diff)
                elif cur['sha_ok'] and _has_dwarf(orig): cur['total']['dies'] = 0; cur['total']['attrs'] = 0
                if g.get('scopes'):                         # (kept in the record with the grade counts: total['scopes'], and per CU where something differs)
                    cur['scopes'] = g['scopes']; cur['total']['scopes'] = g['scopes']['total']
                    for n_, T in g['scopes']['cu'].items():
                        if n_ in cur['cu']: cur['cu'][n_]['scopes'] = T
            except Exception as e:
                note = 'comparison error: %r' % (e,)
        else:
            note = 'no build product: ' + (B.get(t['name'], {}).get('out', '')[-200:].replace('\n', ' / '))
        prev = last(con, key); w = worse(prev, cur)
        if done and cur['built'] and not cur['sha_ok']: w.append('SHA differs although the target is marked done')
        if not cur['built'] and not w: w.append('build failed')
        if cur.get('stale'): w.append('--no-build: the build copy is not of the current sources (%s) - the figures are those of the copy as it was built, e.g. before an edit that was applied since; nothing is recorded. Run `recoder status %s` without --no-build' % (cur['stale'], t['name']))
        if record and not cur.get('stale'):
            lk = cur.get('link') or {}                        # (the layout figures of the linked file go into the record with the totals - key `link`, taken out again by last(): the next status says which figure moved away from the original)
            rec_total = dict(cur['total'], link=dict(m=lk['m'], o=lk['o'])) if (cur['total'] and lk.get('m')) else cur['total']
            recs.append((key, label, now(), cur['built'], cur['sha_ok'], os.path.getsize(orig), cur['rsize'], sha(prod) if cur['built'] else None,
                         json.dumps(rec_total), json.dumps(cur['cu'], ensure_ascii=False), B.get(t['name'], {}).get('sec'), note))
        rows.append((key, label, done, cur, prev, note))
        for x in w: warns.append((label, x))
    if _IN_USE[0] is not None: _IN_USE[0].release(); _IN_USE[0] = None
    if recs:                                              # written at the end in one short transaction: the comparison above takes minutes and must not hold the write lock of the DB
        con.executemany('insert into status(key,label,at,built,sha_ok,osize,rsize,sha,total,cu,sec,note) values(?,?,?,?,?,?,?,?,?,?,?,?)', recs); con.commit()
    return rows, warns

def table(rows, verbose=False):
    from . import scopes
    dcell = lambda c: ('%d (attrs %d)' % (c['dies'], c['attrs']) if c.get('attrs') else '%d' % c['dies']) if isinstance(c.get('dies'), int) else '-'      # `dies N (attrs M)`: entries out of place, and attributes of paired entries that differ
    dw = max([4] + [len(dcell(cur['total'])) for key, label, done, cur, prev, note in rows])
    L = ['%-22s %-4s %-6s %6s %6s %5s %7s %6s %7s %6s %8s %8s %*s  %-16s %s' % ('target', 'state', 'SHA', 'match', 'align', 'diff', 'missing', 'renum', 'foreign', 'extra', 'calls', 'blk/d/x', dw, 'dies', 'prov confirmed/bytes/unverified', 'vs previous')]
    try: from . import prov
    except Exception: prov = None
    for key, label, done, cur, prev, note in rows:
        c = cur['total']; d = ''
        if prev and prev['total'] and c:
            dd = ['%s%+d' % (k, c.get(k, 0) - prev['total'].get(k, 0)) for k in ('match', 'align', 'diff', 'missing') if c.get(k, 0) != prev['total'].get(k, 0)]
            ps, cs = prev['total'].get('scopes'), c.get('scopes')
            if ps and cs: dd += ['%s%+d' % (k, cs[k][1] - ps[k][1]) for k in scopes.COUNTS if cs[k][1] != ps[k][1]]
            if isinstance(prev['total'].get('dies'), int) and isinstance(c.get('dies'), int) and c['dies'] != prev['total']['dies']: dd.append('dies%+d' % (c['dies'] - prev['total']['dies']))
            if isinstance(prev['total'].get('attrs'), int) and isinstance(c.get('attrs'), int) and c['attrs'] != prev['total']['attrs']: dd.append('attrs%+d' % (c['attrs'] - prev['total']['attrs']))
            if bool(prev['sha_ok']) != bool(cur['sha_ok']): dd.append('SHA changed')
            d = ' '.join(dd) or 'same'
        elif prev is None: d = '(first record)'
        elif prev is False: d = ''
        L.append('%-22s %-4s %-6s %6s %6s %5s %7s %6s %7s %6s %8s %8s %*s  %-16s %s%s' % ((label, 'done' if done else 'wip', ('same' if cur['sha_ok'] else 'DIFF') if cur['built'] else 'no-build',
                 c.get('match', '-'), c.get('align', '-'), c.get('diff', '-'), c.get('missing', '-'), c.get('renum', '-'), c.get('foreign', '-'), c.get('extra', '-')) + scopes.cells(c.get('scopes')) +
                 (dw, dcell(c), (prov.short(key) if prov else '') or '-', d, ('  ' + note) if note else '')))
        if verbose:
            for n, v in cur['cu'].items():
                if any(v.get(k) for k in ('align', 'diff', 'missing', 'renum')) or v.get('scopes'):
                    L.append('      %-24s match %d align %d diff %d missing %d renum %d%s' % (n, v['match'], v['align'], v['diff'], v['missing'], v['renum'], '   calls %s blk/d/x %s' % scopes.cells(v['scopes']) if v.get('scopes') else ''))
    from . import report
    if report.brief(): return '\n'.join(L)                        # (--brief / RECODER_BRIEF: the table without its legends)
    if any(cur['total'].get('scopes') for key, label, done, cur, prev, note in rows):
        L.append('(calls F/N: functions whose inlined call sites differ from the original in the debug information - call line, order, nesting - / sites that do;'
                 ' blk/d/x: functions whose lexical blocks / declaration lines / inline extents differ. `status -v` and `cmp <unit> --calls` name them)')
    if any(isinstance(cur['total'].get('dies'), int) for key, label, done, cur, prev, note in rows):
        L.append('(dies: entries directly below the compilation units of .debug_info that do not stand at the place of the original - the abstract instances of inlined functions'
                 ' are written in the order the compiler first inlines them, which no function and no size shows; `(attrs M)`: attributes of entries the two files pair that are not the original\'s -'
                 ' DW_AT_inline, a type, a declaration line; what follows from the code is left out. `status -v` and `recoder dies <unit>` name them)')
    return '\n'.join(L)

def scope_lines(rows, detail=3):
    """`status -v`: the functions whose scope tree differs, with the first lines of detail -> text lines."""
    L = []
    for key, label, done, cur, prev, note in rows:
        for cu, fn, g, brief, det in (cur.get('scopes') or {}).get('bad', ()):
            L.append('  %-20s %-14s %-48s %-7s %s' % (label, cu, fn[:48], g, brief))
            L += ['      %s' % x for x in det[:detail]] + (['      ... %d more line(s): recoder cmp %s %s --calls' % (len(det) - detail, key, fn)] if len(det) > detail else [])
    return L

def show_last():
    con = db(); con.executescript(SCHEMA); rows = []
    for key, label, t, origf, prodrel, done in entries():
        p = last(con, key)
        if p: rows.append((key, label + ' @' + p['at'][5:16], done, p, False, ''))
    return rows
