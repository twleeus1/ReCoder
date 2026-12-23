"""recoder - verification and search tooling for byte-matching rebuilds (pattern DB + automatic variant search + comparer and semantic check). Command list: `recoder -h`; contracts: docs/commands.md."""
import os, re, sys, argparse, json, shutil
from . import config

HERE = os.path.dirname(os.path.realpath(__file__))

class _Core:
    """core reads the project configuration (recoder.toml), so it is imported when a command that needs the configuration first uses it."""
    def __getattr__(self, k):
        from . import core as c
        return getattr(c, k)
core = _Core()
def db(): return core.db()

def p_fn(a):
    con = db(); fn = resolve(a.target, a.func)
    r = con.execute('select cu, func, state, osize, rsize, diff, note from functions where target=? and func=?', (a.target, fn)).fetchone()
    if not r: print('not found: %s %s' % (a.target, a.func)); return
    cu, fn, st, o, x, d, note = r
    print('%s %s [%s] %s  %s/%s B  diff %s' % (a.target, fn, cu, st, o, x, d))
    if note: print('note:', note)
    rows = con.execute('select pattern, result, fdiff_after, cu_after-cu_before from attempts where target=? and func=? order by id', (a.target, fn)).fetchall()
    if rows:
        agg = {}
        for p, res, fd, dc in rows:
            k = p.split('@')[0] if '+' not in p else 'combo'
            g = agg.setdefault(k, [0, {}, None]); g[0] += 1; g[1][res.split(':')[0]] = g[1].get(res.split(':')[0], 0) + 1
            if fd is not None and (g[2] is None or fd < g[2]): g[2] = fd
        res = {}
        for p, r_, fd, dc in rows: res[r_.split(':')[0]] = res.get(r_.split(':')[0], 0) + 1
        print('%d attempts (%s), %d patterns: %s' % (len(rows), ' '.join('%s %d' % kv for kv in sorted(res.items())), len(agg), ' '.join(sorted(agg))))
        best = [x for x in rows if x[1] in ('better', 'mixed')]
        for p, res, fd, dc in best[:5]: print('  candidate %s %s diff %s CU %+d' % (p, res, fd, dc or 0))
    base = core.src_name(a.target, fn)
    for n, c, ev in con.execute('select name, cause, evidence from patterns where evidence like ? or cause like ?', ('%' + base + '%', '%' + base + '%')):
        print('knowledge %s: %s' % (n, c[:110]))
    hits = []; fr = core.C.review_doc                     # tagged lines for this function in the review document (record of unsolved problems)
    if fr and os.path.exists(fr):
        k = '[%s:%s:%s]' % (core.C.review_tag, a.target, base)
        hits = [i + 1 for i, l in enumerate(open(fr).read().split('\n')) if k in l or (base in l and '[%s:%s' % (core.C.review_tag, a.target) in l)]
        print('%s %s: lines %s' % (os.path.splitext(os.path.basename(fr))[0], k, ','.join(map(str, hits[:12])) or 'none'))
    return dict(target=a.target, func=fn, cu=cu, state=st, osize=o, rsize=x, diff=d, note=note, attempts=len(rows), review_lines=hits[:12])

def resolve(t, f): from . import search; return search.resolve(t, f)

def p_todo(a):
    con = db()
    rows = con.execute("select f.func, f.cu, f.state, f.osize, f.rsize, f.diff, (select count(*) from attempts t where t.target=f.target and t.func=f.func) "
                       "from functions f where target=? and state in ('diff','missing','guess','\ucd94\uc815','align','renum') order by cu, diff", (a.target,)).fetchall()
    tot = con.execute('select state, count(*) from functions where target=? group by state', (a.target,)).fetchall()
    print('%s: %s' % (a.target, ' '.join('%s %d' % r for r in tot)))
    for fn, cu, st, o, x, d, n in rows:
        print('  %-14s %-40s %-7s %5s/%-5s d%-4s tries %d' % (cu, core.src_name(a.target, fn)[:40], st, o, x, d, n))
    return dict(target=a.target, counts=dict(tot), rows=[list(r) for r in rows])

def pat_search(words, limit=20):
    """Search the pattern knowledge (packaged knowledge/*.toml + [knowledge] files of the configuration; no DB needed) for words.
    -> [dict(name, kind, cause, evidence, gcc, arch, score)] best first; every word must occur in name / cause / evidence (case-insensitive). No words = all."""
    from . import seed
    ws = [w.lower() for w in words if w.strip()]; out = []
    for r in seed.PATTERN_INFO:
        name, cause, ev = r[0], r[1], r[2]; hay = (name + ' ' + cause + ' ' + ev).lower()
        if not all(w in hay for w in ws): continue
        ap = seed.APPLIES.get(name, {})
        out.append(dict(name=name, kind='code' if len(r) == 4 else 'knowledge', cause=cause, evidence=ev, gcc=ap.get('gcc', []), arch=ap.get('arch', []),
                        score=sum(3 * name.lower().count(w) + hay.count(w) for w in ws)))
    out.sort(key=lambda x: (-x['score'], x['kind'] != 'code', x['name']))
    return out[:limit] if limit else out

def p_pat(a):
    if a.op == 'search':
        rows = pat_search(([a.name] if a.name else []) + list(a.words), a.limit)
        for x in rows: print('%-22s %-9s %s' % (x['name'], x['kind'], x['cause'][:150]))
        print('%d pattern(s)%s' % (len(rows), '' if rows else ' - try fewer or other words (every word must occur)'))
        return dict(query=([a.name] if a.name else []) + list(a.words), patterns=rows)
    con = db()
    if a.op == 'list':
        rows = con.execute('select name, kind, cause from patterns order by kind, name').fetchall()
        for n, k, c in rows:
            print('%-22s %-9s %s' % (n, k, c[:80]))
        return dict(patterns=[dict(name=n, kind=k, cause=c) for n, k, c in rows])
    elif a.op == 'show':
        r = con.execute('select * from patterns where name=?', (a.name,)).fetchone()
        if not r: print('not found'); return
        for k, v in zip(('name', 'cause', 'evidence', 'variant', 'source', 'kind'), r): print('%s: %s' % (k, v))
        n = con.execute("select count(*), sum(result='better') from attempts where pattern like ?", (a.name + '@%',)).fetchone()
        print('%s attempts, %s better' % n)
        return dict(patterns=[dict(zip(('name', 'cause', 'evidence', 'variant', 'source', 'kind'), r))], attempts=n[0], better=n[1] or 0)
    elif a.op == 'add':
        con.execute('insert or replace into patterns values(?,?,?,?,?,?)', (a.name, a.cause or '', a.evidence or '', a.variant, a.source or '', 'code' if a.variant else 'knowledge'))
        con.commit(); print('registered', a.name)

def p_log(a):
    """`log <target> <function> <name> [--result R] [--note TEXT] [--hash H]` adds a record, `log <target> <function>` lists the records.
    The options of a record without the name of what was tried are an error: the command would list the records, write nothing and
    end with 0 - a note that was meant to be kept is lost without a word."""
    if not a.pattern:
        opts = [o for o, v in (('--result', a.result), ('--note', a.note), ('--hash', a.hash)) if v is not None]
        if opts:
            raise SystemExit('log: nothing recorded - %s belong%s to a record, and a record needs the name of what was tried:\n'
                             '  recoder log %s %s <name> %s\n(without those options the command lists the records of the function)' % (
                                 ' / '.join(opts), 's' if len(opts) == 1 else '', a.target, a.func, ' '.join('%s ...' % o for o in opts)))
    con = db(); fn = resolve(a.target, a.func)
    if a.pattern:
        con.execute('insert into attempts(target,func,pattern,src_hash,result,at) values(?,?,?,?,?,?)',
                    (a.target, fn, a.pattern, a.hash or '', (a.result or 'manual') + (':' + a.note if a.note else ''), core.now()))
        con.commit(); print('recorded')
    else:
        for r in con.execute('select at, pattern, result, cu_before, cu_after, fdiff_before, fdiff_after from attempts where target=? and func=? order by id desc limit ?',
                             (a.target, fn, a.n)):
            print('%s %-50s %-7s CU %s→%s diff %s→%s' % r)

def p_note(a):
    con = db(); fn = resolve(a.target, a.func)
    if a.state: con.execute('update functions set state=? where target=? and func=?', (a.state, a.target, fn))
    if a.text: con.execute('update functions set note=? where target=? and func=?', (' '.join(a.text), a.target, fn))
    con.commit(); print('updated')

def p_scan(a):
    from . import search
    res = {}
    for t in a.targets:
        r = search.baseline(t, J=a.j); search.fill_diff_lines(t, J=a.j)
        print('%s: ' % t + ' '.join('%s %d/%d' % (cu, v['match'], v['total']) for cu, v in r.items()))
        res[t] = {cu: [v['match'], v['total']] for cu, v in r.items()}
    return dict(targets=list(a.targets), cu=res)

def p_run(a):
    from . import search
    good, stats, dt, nj = search.run(a.target, a.funcs or None, J=a.j, beam=a.beam, pats=a.pat.split(',') if a.pat else None, combos=not a.no_combo)
    return dict(target=a.target, stats=stats, jobs=nj, sec=round(dt, 1),
                candidates=[dict(func=fn, variant=v.name, judge=c, cu=r.get('match'), diff=search.key(r, fn)[1]) for fn, L in good.items() for k, v, r, c in L[:5]])

def p_show(a):
    """Generate a variant and show only the changed lines (nothing is applied)."""
    import difflib; from . import search
    F0 = search.read_src(a.target); fn = resolve(a.target, a.func)
    F = search.combine(a.target, F0, fn, a.variant.split('+'))
    if F is None: print('could not regenerate the variant'); return
    for f in F:
        if F[f] != F0[f]:
            for l in difflib.unified_diff(F0[f].split('\n'), F[f].split('\n'), f, f, n=1, lineterm=''): print(l)
    return dict(target=a.target, func=fn, variant=a.variant, changed=[f for f in F if F[f] != F0[f]])

def p_verify(a):
    from . import search, layout
    kl = getattr(a, 'keep_linked', None)
    if kl:
        from . import variants as V
        r = search.verify_copy(a.target, keep=V.linked_path(a.target, os.path.abspath(kl), V.BASE_DIR))
    else: r = search.verify_copy(a.target)
    p = dict(r)
    if 'layout' in p: p['layout'] = dict(layout.measures(p['layout']), sha=p['layout'].get('sha'))     # (printed: the figures; the result keeps the sections too)
    print(json.dumps(p, ensure_ascii=False))
    if 'layout' in r:
        try: print(_layout_line(a.target, None, r))
        except Exception as e: print('link layout: not read (%r)' % (e,))
    if kl: print('linked file kept: %s   (recoder exec %s --rebuilt %s <function...>)' % (r['kept'], _exec_unit(a.target) or '<build unit>', r['kept']) if r.get('kept') else 'linked file not kept: %s' % (r.get('keep_error') or r.get('error') or 'no product')[-200:])
    return dict(r)

def _exec_unit(t):
    """The build unit `recoder exec` knows the original of target t by (its drivers, hooks and prototypes), or None."""
    try:
        from . import status, execcmp
        return execcmp.unit_of(status, core.orig(t))
    except Exception: return None

def _exec_linked(t, path, funcs, worlds=None, J=None, tlimit=None):
    """The behaviour comparison of `recoder exec` on a linked file of target t that a full build in a copy left (fullbuild keep):
    the functions (symbols or source names) run in the emulator, the original against the file, as `recoder exec <original>
    --rebuilt <path> <function...>` does - with the drivers registered for the unit of the original.
    -> dict(file, worlds, asked (the worlds asked for per function), funcs = [dict(name, verdict (DIFFERS | no difference | not
    compared | not run), worlds, asked, limit = dict(kind = 'time', sec, worlds, asked) when the run of the function ended before
    its worlds - the time limit per function is the one bound that does -, same, differ, cut, weak)], differ / not_compared /
    not_run = numbers of functions, text = the lines of the run, error (it could not run)). tlimit: seconds per function
    (--exec-time; None = `time` of [exec], 0 = no limit)."""
    from . import execcmp
    L = []
    try:
        a = build_parser().parse_args(['exec', core.orig(t)] + list(funcs) + ['--rebuilt', path] + (['-n', str(worlds)] if worlds else []) + (['-j', str(J)] if J else []) + (['--time', str(tlimit)] if tlimit is not None else []))
        r = execcmp.main(a, out=L.append)
    except SystemExit as e: return dict(file=path, funcs=[], differ=0, not_compared=0, not_run=len(funcs), text=L, error=str(e.code) if e.code not in (None, 0) else 'exec ended')
    except Exception as e: return dict(file=path, funcs=[], differ=0, not_compared=0, not_run=len(funcs), text=L, error=repr(e)[:200])
    V_ = lambda x: 'not run' if x.get('error') else ('DIFFERS' if x.get('differ') else ('no difference' if x.get('same') else 'not compared'))
    rows = [dict(name=x.get('name') or x.get('func') or '?', sym=x.get('func'), verdict=V_(x), worlds=x.get('worlds') or 0, asked=x.get('asked'), limit=x.get('limit'), same=x.get('same') or 0, differ=x.get('differ') or 0, cut=x.get('cut') or 0, weak=bool(x.get('weak')),
                 cov=x.get('cov'), unreached=(x.get('unreached') or {}).get('rebuilt')) for x in r['funcs']]      # (cov: instructions reached / all, of the original and of the file; unreached: the ranges of the file no world reached - _edit_cover)
    rows += [dict(name=n, sym=n, verdict='not run', worlds=0, same=0, differ=0, cut=0, weak=False, missing=True) for n in r.get('missing') or ()]      # (missing: no function of that name in the two files)
    return dict(file=path, worlds=max([x['worlds'] for x in rows] + [0]), asked=max([x.get('asked') or 0 for x in rows] + [0]) or None, funcs=rows, differ=r['differ'], not_compared=r['not_compared'], not_run=r['not_run'], text=L, error=None)

def _edit_cover(before, after, rows):
    """Were the instructions an edit changes run by the worlds of `--exec`? before / after = the linked files of the current
    sources and of the edit (a variant), rows = the functions of _exec_linked run on `after` (each with `unreached`: the ranges
    of its code no world reached). Per function the instructions of `after` that are not those of `before` (fcmp.changed_in:
    aligned as the comparer aligns two bodies; where a branch goes does not count) are held against those ranges.
    Each row gets edit = dict(changed (instructions the edit changes or adds), reached (of them, run by some world), missed
    [offsets not reached], gone (places where it only takes instructions away), size[before, after]) - None when the function
    cannot be read from both files; unchanged code: changed 0. The ranges are dropped from the row."""
    from . import fcmp
    for f in rows:
        ur = f.pop('unreached', None); f['edit'] = None
        if not before or not after or not f.get('sym') or f['verdict'] == 'not run': continue
        try: c = fcmp.changed_in(before, after, f['sym'])
        except Exception: c = None
        if c is None or ur is None: continue
        hit = lambda o: not any(lo <= o <= hi for lo, hi in ur)
        miss = [o for o in c['changed'] if not hit(o)]
        f['edit'] = dict(changed=len(c['changed']), reached=len(c['changed']) - len(miss), missed=['+0x%x' % o for o in miss[:12]], gone=len(c['gone']), size=c['size'])
    return rows

EXEC_CALLERS = 6       # how many functions `apply-patch --exec` runs for an edited function that has no code of its own

def _exec_callers(t, path, x, worlds=None, J=None, tlimit=None):
    """`apply-patch --exec`: the functions of the run x (of _exec_linked on the linked file `path`) that could not be run by
    themselves because the linked file has no code under their name - a function that is inlined wherever it is called -, and
    those of which only a piece stands alone (`f.part.N`: the head is inlined into the callers): the functions their code
    stands in are read from the debug information of the file (dies.inlined_into) and run as well; their rows are added to
    x['funcs'] with via = the edited function, the row of a function without code is taken out. -> {edited function:
    [functions run for it]} ({} when there is none, or the file has no debug information to say)."""
    from . import dies
    solo = [f for f in x.get('funcs') or () if f['verdict'] == 'not run' and f.get('missing')]
    part = [f for f in x.get('funcs') or () if f.get('sym') and re.search(r'\.(part|cold)\.\d+', f['sym']) and not any(g is not f and g.get('name') == f.get('name') and not re.search(r'\.(part|cold)\.\d+', g.get('sym') or '') for g in x['funcs'])]
    want = list(dict.fromkeys([f['name'] for f in solo] + [re.sub(r'\.(part|cold)(\.\d+)?', '', f['name']) for f in part]))
    if not want: return {}
    try: cal = dies.inlined_into(path, want)
    except Exception: cal = {}
    have = {f.get('sym') for f in x['funcs']} | {f.get('name') for f in x['funcs']}; out = {}; extra = []
    for n in want:
        cs = [c for c in cal.get(n) or () if c not in have]
        if cal.get(n): out[n] = list(cal[n])
        extra += [c for c in cs if c not in extra]
    if not extra: return out
    if len(extra) > EXEC_CALLERS: out['(not run)'] = extra[EXEC_CALLERS:]; extra = extra[:EXEC_CALLERS]      # (a function that is inlined in many places: the first ones - the rest are named, to be run by name)
    y = _exec_linked(t, path, extra, worlds, J, tlimit)
    if y.get('error'): return out
    via = {c: n for n in out for c in out[n]}
    for f in y['funcs']: f['via'] = via.get(f.get('sym')) or via.get(f.get('name')) or want[0]
    x['funcs'] = [f for f in x['funcs'] if not (f in solo and out.get(f['name']))] + y['funcs']
    x['differ'] = sum(1 for f in x['funcs'] if f['verdict'] == 'DIFFERS'); x['not_run'] = sum(1 for f in x['funcs'] if f['verdict'] == 'not run'); x['not_compared'] = sum(1 for f in x['funcs'] if f['verdict'] == 'not compared')
    x['worlds'] = max([f['worlds'] for f in x['funcs']] + [0]); x['text'] = list(x.get('text') or ()) + list(y.get('text') or ())
    return out

def _exec_new(base, x):
    """The functions that differ in the run x and do not in the run base (the same functions on the linked file of the current
    sources) -> names; None when base did not run (nothing to hold x against)."""
    if base is None or base.get('error') or x.get('error'): return None
    bd = {f['sym'] for f in base['funcs'] if f['verdict'] == 'DIFFERS'}
    return [f['name'] for f in x['funcs'] if f['verdict'] == 'DIFFERS' and f['sym'] not in bd]

def _edit_exec(t, F0, mods, func, b, v, worlds=None, J=None, tlimit=None):
    """`recoder apply-patch --exec`: the behaviour comparison on the linked file of the edit (v['kept'] of its full build in a
    copy) - the function named on the command line, else the functions the edit writes - and, when one of them differs, the
    same run on the linked file of the current sources (b['kept']) to tell what the edit brings from what was there before.
    -> dict(funcs = the names run, worlds, edit = the run on the edit (_exec_linked without its text), base = the run on the
    current sources | None (no function differs in the edit: not needed), new = the functions that differ in the edit only,
    text = the lines of the functions that differ, error). Each function of edit['funcs'] carries cov = {orig: [instructions
    reached, all], rebuilt: [...]} and edit = what the edit changes in its code and how much of that the worlds ran (_edit_cover)."""
    from . import guards
    if func: names = [resolve(t, func)]
    else: ed, _scope = guards.edited_funcs(F0, dict(F0, **mods), linkage=True); names = sorted(ed)
    out = dict(funcs=names, worlds=0, edit=None, base=None, new=[], text=[], error=None)
    if not names: out['error'] = 'the edit writes no function body - name the function to run on the command line (recoder apply-patch <target> <patch> <function> --exec)'; return out
    if not v.get('kept'): out['error'] = 'the linked file of the edit was not kept (%s)' % (v.get('keep_error') or 'no product'); return out
    slim = lambda x: {k: q for k, q in x.items() if k != 'text'}
    x = _exec_linked(t, v['kept'], names, worlds, J, tlimit)
    if not x.get('error') and not func: out['callers'] = _exec_callers(t, v['kept'], x, worlds, J, tlimit)      # (an edited function that has no code of its own - inlined, or only a `.part` piece of it stands alone - is run through the functions its code stands in)
    _edit_cover(b.get('kept'), v['kept'], x.get('funcs') or [])     # (per function: the instructions the edit changes, and how many of them a world ran)
    out.update(edit=slim(x), worlds=x.get('worlds') or 0, error=x.get('error'))
    if x.get('error'): return out
    if x['differ']:
        out['text'] = [l[:300] for l in x['text'] if l.strip()][:14]
        base = _exec_linked(t, b['kept'], names, worlds, J, tlimit) if b.get('kept') else None
        for f in (base or {}).get('funcs') or (): f.pop('unreached', None)
        nw = _exec_new(base, x); out['base'] = slim(base) if base is not None else None
        out['new'] = [f['name'] for f in x['funcs'] if f['verdict'] == 'DIFFERS'] if nw is None else nw      # (the current sources could not be run: every difference counts)
    return out

def _edit_exec_say(EX):
    """Print what _edit_exec found -> what keeps a real apply back ('' when nothing does): functions that differ in the linked
    file of the edit and not in that of the current sources, or runs that were asked for and could not be made."""
    from . import variants as V
    if EX.get('error'):
        print('exec: not run - %s' % EX['error']); return 'the behaviour comparison --exec asks for could not be run (%s)' % ' '.join(str(EX['error']).split())[:160]
    x = EX['edit']; nd = [f for f in x['funcs'] if f['verdict'] == 'DIFFERS']
    print('%s   [the linked file of the edit against the original; functions: %s]' % (V._fmt_exec(dict(x, new=EX['new'] if nd else None)), ', '.join(EX['funcs'])[:200]))
    for n, cs in (EX.get('callers') or {}).items():
        if n == '(not run)': print('  exec: %d more function(s) hold the inlined code and were not run (name them on the command line to run them): %s' % (len(cs), ', '.join(cs[:8]) + (' ...' if len(cs) > 8 else ''))); continue
        print('  exec: %s has no code of its own in the linked file (it is inlined, or only a piece of it stands alone) - run through the function(s) its code stands in: %s' % (n, ', '.join(cs[:8]) + (' ...' if len(cs) > 8 else '')))
    for l in EX.get('text') or (): print('    ' + l)
    if nd and not EX['new']: print('  (the same function(s) differ with the current sources too: not brought by the edit)')
    if EX['new']: return 'the edit brings a difference in behaviour: %s differ%s from the original in the linked file of the edit and not in that of the current sources' % (', '.join(EX['new'][:6]), 's' if len(EX['new']) == 1 else '')
    return ''

_ORIG_LAYOUT = {}
def _orig_layout(t):
    from . import layout
    if t not in _ORIG_LAYOUT: _ORIG_LAYOUT[t] = layout.full(core.orig(t))       # (with its parts: per function, per section)
    return _ORIG_LAYOUT[t]

def _layout_line(t, b, v, label=None):
    """One line for the linked file of a full build v (against the build before, b, when there is one): the figures of
    layout.compare (`=` behind a figure: the original's) and its SHA-256 next to the original's."""
    from . import layout
    O = _orig_layout(t); c = layout.compare(O, b.get('layout') if b else None, v['layout'])
    sha = lambda L: (L.get('sha') or '?')[:16]
    return 'link layout%s: %s   sha256 %s%s (original %s%s)' % (' ' + (label or 'of the edit') if b else '', layout.text(c), ('%s -> ' % sha(b['layout'])) if b and b.get('layout') else '', sha(v['layout']), sha(O),
                                                                 ' - IDENTICAL' if v['layout'].get('sha') == O.get('sha') else '')

BLIND_NOTE = ('the build script reads its sources from outside the directory it is run in - a path of the project written into it or into a script it calls, '
              'or a variable for the source directory that the build of the target does not set: give it the copy, `build = { cmd = [...], env = { ..., <VARIABLE> = "{root}" } }` '
              'in [target.<name>] of recoder.toml ({root} is the directory the build runs in)')

def _seen_check(t, mods, b, v, what='edit'):
    """Apply path, before any figure is read: did the full build in the copy compile the edited sources (search.build_seen)?
    A build that did not is BUILD BLIND - its figures are those of the current sources, whatever the edit does - and nothing
    is judged by it: the apply path stops there (no --force). A CU whose object did not change while the two ways of
    compiling do not agree on the current sources either is a warning (`suspect`). An edit that leaves the code as it is
    (it moves line rows) is judged by the whole object the same way. And when the edit writes files and NO CU could be
    judged - none could be compiled alone, the edit changes none of the CUs that were, the builds carry no digests, the
    check failed - that is said in a line of its own (`warning: BUILD NOT CHECKED: ...`): the figures are then judged as
    they are, and nothing shows that they are the edit's.
    -> the result of build_seen, with text (what to say in a rejection), warning (the line of a check that judged nothing,
    else '') and error (the check itself failed)."""
    from . import search
    try: S = search.build_seen(t, mods, b, v)
    except Exception as e: S = dict(known=False, cus={}, blind=[], suspect=[], seen=[], via={}, errors={}, tried=0, left=0, unjudged='error', error=repr(e)[:200])
    S['text'] = ''; S['warning'] = ''; via = S.get('via') or {}
    dbg = lambda cus: bool(cus) and all(via.get(c) == 'debug' for c in cus)      # (judged by the whole object: the code is the same)
    if S['blind']:
        S['text'] = 'the full build in the copy did not compile the %s - CU %s: compiled alone (the toolchain of the configuration) the %s changes %s, and the object the build script made in the copy is %s of the current sources, byte for byte' % (
            what, ', '.join(S['blind']), what, 'what its object carries besides the code (line rows, debug sections, the symbol table)' if dbg(S['blind']) else 'its code', 'that' if dbg(S['blind']) else 'the code')
        print('! BUILD BLIND: %s. Every figure of this build - match, line, num, the link layout, IDENTICAL - would be that of the current sources: nothing is judged. %s' % (S['text'], BLIND_NOTE[0].upper() + BLIND_NOTE[1:]))
    elif S['suspect']:
        k = 'the object - its line rows, its debug sections; the code stays -' if dbg(S['suspect']) else 'the code'
        print('warning: the object(s) of CU %s did not change in the full build of the %s although the %s changes %s when the CU is compiled alone - and the two ways of compiling do not make the same %s from the current sources either, so this is not shown to be the build: check that the build script compiles the sources of the directory it is run in (%s)' % (
            ', '.join(S['suspect']), what, what, k, 'object' if dbg(S['suspect']) else 'code', BLIND_NOTE))
    elif mods and not S.get('known') and S.get('unjudged'):
        cus = sorted(S.get('cus') or ()); er = S.get('errors') or {}
        why = {'no-digests': 'the full builds carry no digests of their objects',
               'unknown': 'CU %s could not be compiled alone (%s)' % (', '.join(sorted(er) or [c for c in cus if S['cus'][c] == 'unknown']), '; '.join('%s - %s' % (c, er[c]) for c in sorted(er)[:2]) or 'no digest'),
               'limit': 'compiled alone the %s changes nothing of the objects of the %d CU(s) tried (%s); %d more CU(s) were not compiled' % (what, S.get('tried') or 0, ', '.join(cus[:6]) + (' ...' if len(cus) > 6 else ''), S.get('left') or 0),
               'unchanged': 'compiled alone the %s changes nothing of the object(s) of CU %s - not the code, not the line rows' % (what, ', '.join(cus[:6]) + (' ...' if len(cus) > 6 else '')),
               'error': 'the check failed (%s)' % S.get('error')}.get(S['unjudged'], str(S['unjudged']))
        S['warning'] = 'BUILD NOT CHECKED: whether the full build in the copy compiled the %s is not shown - %s. The figures of this build are judged as they are; were the build script to read its sources from outside the directory it is run in, they would be those of the current sources' % (what, why)
        print('warning: ' + S['warning'])
    return S

def _layout_check(t, b, v, what='edit'):
    """Apply path: what the edit does to the linked file - the size of `.text`, the sizes of the LOAD segments and where the later
    ones begin, the size of the file - against the original and against the build before (layout.compare; both are full builds in
    a copy). Printed in one line, and below it what the figures are made of (layout.breakdown): the parts the edit alters - per
    function its code, its unwind entry, its line program; per section what the functions leave of it - and what it is held to.
    The edit is held to the parts it alters, not to the sums: a function that reaches the original can move a sum away from
    the original because other functions, which the edit does not touch, still differ the other way - that is named
    (`further only by parts the edit does not alter`) and is no regression. A part the edit moves away from the original is:
    LINK REGRESSION. The function comparer does not see it (a function 4 bytes closer to the original's size can push `.text`
    8 bytes away from it when the padding in front of an aligned function behind it grows), and it is what keeps the linked
    file from being the original.
    Counted apart (layout.decompose): the veneers of the linker (function symbols without a name, e.g. the Cortex-A8 erratum
    veneers - their code in `.text`, their symbols in `.symtab`): they follow the addresses and never hold an edit; the shares
    the functions have of `.debug_ranges` and `.debug_frame` (own parts like the code); and the alignment between the sections
    that are not loaded (it follows their sizes; not held).
    -> dict(known, rows, away[figures that end further from the original], held[what the edit is held to - the gate],
    explained[sections / figures further only by parts the edit does not alter], breakdown[lines], closer[names], equal,
    text (what it is held to), by_section (layout.sections_text: per section how far and whose share), held_kind ('own' |
    'follows' | None), held_where ('loaded' | 'not loaded' | None), veneers[original, before, after] | None,
    sha[before, after, original], num{CU: [before, after]})."""
    from . import layout
    if 'layout' not in b or 'layout' not in v or not v['layout'].get('elf') or not b['layout'].get('elf'):
        print('link layout: not compared (%s)' % (b.get('layout_error') or v.get('layout_error') or 'the product is no ELF file')); return dict(known=False, rows=[], away=[], held=[], explained=[], breakdown=[], closer=[], equal=None, text='')
    O = _orig_layout(t); c = layout.compare(O, b['layout'], v['layout']); bd = layout.breakdown(c, what)
    print(_layout_line(t, b, v, 'of the %s' % what))
    for l in bd: print('  ' + l)
    by = layout.sections_text(c)                                  # (section by section: how far, and whose share - a function's part, padding, veneers of the linker, what the edit does not alter)
    if c['held']:
        print('  ! LINK REGRESSION: the %s moves %s away from the original - %s' % (what, ', '.join(c['held']), layout.held_text(c)))
        if by: print('    by section: %s' % by)
        if c.get('held_kind'): print('    kind: %s' % layout.kind_text(c, what))
    nb, nv = b.get('num') or {}, v.get('num') or {}
    num = {cu: [nb.get(cu), nv.get(cu)] for cu in nv if nb.get(cu) or nv.get(cu)}
    return dict(known=True, rows=c['rows'], away=c['away'], held=c['held'], explained=c['explained'], breakdown=bd, closer=c['closer'], equal=c['equal'], text=layout.held_text(c), sections=c['sections'][:12],
                by_section=by, held_kind=c.get('held_kind'), held_where=c.get('held_where'), veneers=[len(x) for x in (c.get('parts') or {}).get('veneers') or ()] or None,
                sha=[b['layout'].get('sha'), v['layout'].get('sha'), O.get('sha')], num=num)

def _place_check(t, b, v, what='edit'):
    """Apply path: where things stand in the linked file, beyond its sizes - against the original and against the build before
    (both full builds in a copy; search.fullbuild: res['order'], res['dies']).
    order: the functions that stand at another place among the others than in the original (layout.order) - said every time
    (_order_line), with the stubs of the linker apart.
    dies: the entries directly below the compilation units of .debug_info that stand at another place (dies.py) - types,
    variables, functions, and the abstract instance of every function that was inlined somewhere. The compiler writes an
    abstract instance when it first inlines the function, so their order is the order the early passes took the functions in:
    an edit that gives a function one call more, or makes one a leaf, can change that order while every function, every line
    row and every size stays as it is - and the linked file is no longer the original. The edit is held to it: a unit whose
    abstract instances - compared among themselves - end further from the original's order than before is a DEBUG-INFO
    REGRESSION (the gate, as for the link layout). The other entries are counted and said (`A -> B out of place`), not held
    against the edit: where a function with code stands, and whether it is there, is what the function comparer, the order of
    the functions and the link layout judge.
    names: the numbered local symbols of the symbol table whose name is not the original's (search.link_names) - said when there
    are any; the edit is not held to them.
    -> dict(known (the debug information of both builds was read), order = [before, after] | None, glue = [before, after] (stubs of
    the linker out of place), names = [before, after], dies = [before, after] | None
    (every entry out of place), abs = [before, after] (the abstract instances among themselves),
    held = [units whose abstract instances end further from the original: what the edit is held to], closer = [...], changed = [units with another order],
    first = [[unit, entry, by, kind]] of the edit, text (what it is held to)).
    attrs: the attributes of the entries the two files pair (dies.attr_diff: DW_AT_inline, a type, a declaration line - what
    an entry at the place of the original can still differ by; nothing that follows from the code). The edit is held to them
    in the same way: a unit with more attribute rows that differ from the original than before is a DEBUG-INFO REGRESSION.
    -> attrs = [before, after] | None (not compared), attrs_held = [units], attrs_closer = [units], attrs_first = the rows of
    the edit, attrs_text (what it is held to). `held` stays the units of the order; held_all = held + attrs_held."""
    from . import dies
    out = dict(known=False, order=None, glue=None, dies=None, abs=None, held=[], closer=[], changed=[], first=[], text='', attrs=None, attrs_held=[], attrs_closer=[], attrs_first=[], attrs_text='', held_all=[])
    ob, ov = b.get('order'), v.get('order')
    if ob is not None and ov is not None:
        out['order'] = [ob['moved'], ov['moved']]; out['glue'] = [ob.get('glue') or 0, ov.get('glue') or 0]
        print(_order_line(ob, ov, what))
    nb, nv = b.get('names'), v.get('names')                      # the numbered local symbols whose name is not the original's (search.link_names): said when there are any, before or after
    if nb is not None and nv is not None:
        out['names'] = [nb['differ'], nv['differ']]
        if nb['differ'] or nv['differ']:
            print('numbered symbol names of the linked file that are not the original\'s (`CSWTCH.N`, static locals, clones; `num` does not see a name): %d -> %d%s%s' % (
                nb['differ'], nv['differ'], ' (%s%s)' % (', '.join(nv['first'][:4]), ' ...' if nv['differ'] > 4 else '') if nv['differ'] else ' - every numbered name is the original\'s now',
                ' - NAMES AWAY: more names differ than before' if nv['differ'] > nb['differ'] else ''))
    db_, dv = b.get('dies'), v.get('dies'); dl = dies.delta(db_, dv)
    if dl is None: return out
    out.update(known=True, dies=[dl['before'], dl['after']], abs=dl['abs'], held=dl['away'], closer=dl['closer'], changed=dl['changed'], first=dv.get('first') or [], text=dies.away_text(db_, dv, dl))
    print('debug info of the %s (.debug_info, entries below each compilation unit against the original): %d -> %d out of place%s%s%s' % (
        what, dl['before'], dl['after'], ' (abstract instances among themselves: %d -> %d)' % tuple(dl['abs']) if (dl['abs'][0] != dl['before'] or dl['abs'][1] != dl['after']) else '',
        ': ' + dies.first_text(dv.get('first') or (), 5) + (' ...' if dl['after'] > 5 else '') if dl['after'] else '',
        ' - the same number in another order in %s' % ', '.join(dl['changed'][:4]) if (dl['changed'] and dl['before'] == dl['after'] and not dl['away']) else ''))
    if dl['away'] and not v.get('identical'):
        print('  ! DEBUG-INFO REGRESSION: the %s moves the abstract instances of .debug_info away from the order of the original - %s. No function and no size shows it (an abstract instance is written when the compiler first inlines the function: the order the early passes take the functions in changed, or a function is inlined that was not); the linked file differs by it' % (what, out['text']))
    if dl.get('attrs') is not None:                               # the attributes of the paired entries: said when any differs before or after, held like the order
        out.update(attrs=dl['attrs'], attrs_held=dl['attrs_away'], attrs_closer=dl['attrs_closer'], attrs_first=dv.get('attrs_first') or [], attrs_text=dies.attrs_away_text(db_, dv, dl))
        if dl['attrs'][0] or dl['attrs'][1]:
            print('debug info attrs of the %s (attributes of the entries of .debug_info the two files pair - DW_AT_inline, types, declaration lines; not what follows from the code): %d -> %d differ from the original%s%s' % (
                what, dl['attrs'][0], dl['attrs'][1], ': ' + ', '.join(dies.attr_row(r)[:110] for r in (dv.get('attrs_first') or [])[:4]) + (' ...' if dl['attrs'][1] > 4 else '') if dl['attrs'][1] else ' - every attribute is the original\'s now',
                ' - other rows than before in %s' % ', '.join(dl['attrs_changed'][:4]) if (dl['attrs_changed'] and dl['attrs'][0] == dl['attrs'][1]) else ''))
        if dl['attrs_away'] and not v.get('identical'):
            print('  ! DEBUG-INFO REGRESSION: the %s moves attributes of entries of .debug_info away from the original - %s. The section keeps its size and no function shows it (a function declared `inline` that the original does not declare so, a parameter or a local of another type, a declaration on another line); the linked file differs by it' % (what, out['attrs_text']))
    out['held_all'] = list(out['held']) + [u for u in out['attrs_held'] if u not in out['held']]
    return out

def _dies_what(PL):
    """What _place_check holds an edit to, as one clause: the order of the abstract instances and / or the attributes of the entries."""
    return ' and '.join(x for x in ('the abstract instances of .debug_info move away from the order of the original (%s)' % PL['text'] if PL['held'] else '',
                                    'attributes of entries of .debug_info move away from the original (%s)' % PL['attrs_text'] if PL['attrs_held'] else '') if x)

def _order_line(ob, ov, what='edit'):
    """Apply path: the line for the order of the functions of the linked file, before and after (search.link_order of the two
    builds) - printed every time, also when nothing changes (`0 -> 0: in the order of the original`), so that no `status -v` is
    needed to know it. The stubs of the linker that are out of place (interworking stubs, veneers) are counted apart behind it:
    they are no functions of a source."""
    from . import layout
    names = lambda o: ' (%s%s)' % (', '.join('%s %+d' % (m['func'][:40], m['by']) for m in (o.get('first') or [])[:4]), ' ...' if o['moved'] > 4 else '') if o['moved'] else ''
    if ob['moved'] == ov['moved'] and ob.get('first') == ov.get('first'):
        s = 'function order of the linked file: %d -> %d, %s' % (ob['moved'], ov['moved'], 'in the order of the original (%d functions)' % ov['funcs'] if not ov['moved'] else
                                                              'the %s does not change it - functions at another place among the others than in the original%s' % (what, names(ov)))
    else:
        s = 'function order of the linked file (functions at another place among the others than in the original): %d -> %d%s%s' % (ob['moved'], ov['moved'], names(ov),
            ' - the functions of the linked file stand in the order of the original now' if not ov['moved'] else (' - ORDER AWAY: more functions out of place than before' if ov['moved'] > ob['moved'] else ''))
    gb, gv = ob.get('glue') or 0, ov.get('glue') or 0
    if gb or gv: s += '; ' + (layout.glue_text(ov.get('glue_first') or [], gv) if gv else 'stubs of the linker out of place: %d -> 0' % gb) + (' (before: %d)' % gb if gv and gb != gv else '')
    return s

def _num_note(t, b, v):
    """Apply path: what the `num` of the line above is made of - the sum over every CU of the target of the numbered symbols whose
    gap differs from the original's (or, for a target scored by function order, of the functions out of place), per CU where it
    is not 0. `recoder status -v` prints the same sum for the unit; `recoder variants` the part of the CUs it compiles; the
    column `renum` of status is another thing (functions whose code matches under another clone number)."""
    nb, nv = b.get('num') or {}, v.get('num') or {}
    if not nv: return
    kind = 'functions out of place in the order of the object' if core.feat(t, 'numgap') == 'order' else 'numbered symbols whose gap differs'
    parts = ['%s %s' % (cu, nv[cu] if nb.get(cu) == nv[cu] else '%s -> %s' % (nb.get(cu), nv[cu])) for cu in nv if nb.get(cu) or nv[cu]]
    print('  (num = %s, against the original, summed over all %d CU(s) of the target%s; `status -v` prints this sum, `variants` that of the CUs it compiles; `renum` of status counts clone numbers)' % (
        kind, len(nv), ': ' + ', '.join(parts[:10]) + (' ...' if len(parts) > 10 else '') if parts else ''))

def _line_funcs(t, b, v, show=8):
    """Apply path: which functions the `line` of the line above counts otherwise than before - `line` is the number of functions
    whose code matches the original and whose line table differs from it row by row, so `line 4 -> 5` alone does not say whose
    rows moved. b / v = the full builds before and after (search.fullbuild(lint=True): rows[CU] with linebad, linedist, funcs).
    Printed when the set changes, or when a function stays in it with other rows:
      + a function that is counted now: its line table differed before too and its code matches only now (`code matches now`),
        or its code matched and its rows were the original's (`rows changed`), or it is new
      - a function that is counted no more: its rows are the original's now (`rows fixed`), or its code does not match any more
        (`code differs now` - the count fell, the rows did not get better), or it is gone
      ~ a function counted before and after whose number of differing rows changed
    -> dict(known, before, after, new[{cu, func, rows, why}], gone[{cu, func, rows, why}], changed[{cu, func, before, after}])."""
    from . import search
    rb, rv = b.get('rows') or {}, v.get('rows') or {}
    out = dict(known=False, before=b.get('line'), after=v.get('line'), new=[], gone=[], changed=[])
    if not any('linebad' in y for y in rv.values()) or not any('linebad' in x for x in rb.values()): return out
    out['known'] = True
    for cu, y in rv.items():
        x = rb.get(cu)
        if not x or 'linebad' not in x or 'linebad' not in y: continue
        fx, fy = x.get('funcs') or {}, y.get('funcs') or {}; link = search.relink(fx, fy); back = {q: p for p, q in link.items()}
        lb, lv = set(x['linebad']), set(y['linebad']); dx, dy = x.get('linedist') or {}, y.get('linedist') or {}
        ok = lambda F, f: f in F and core.is_ok(F[f][2])
        for f in y['linebad']:
            p = back.get(f, f)
            if p in lb:
                if dx.get(p) != dy.get(f): out['changed'].append(dict(cu=cu, func=f, before=dx.get(p), after=dy.get(f)))
                continue
            out['new'].append(dict(cu=cu, func=f, rows=dy.get(f), why='new function' if p not in fx else ('rows changed' if ok(fx, p) else 'code matches now')))
        for p in x['linebad']:
            f = link.get(p, p)
            if f in lv: continue
            out['gone'].append(dict(cu=cu, func=p, rows=dx.get(p), why='gone' if f not in fy else ('rows fixed' if ok(fy, f) else 'code differs now')))
    if out['new'] or out['gone'] or out['changed']:
        nm = lambda d: '%s (%s%s)' % (core.base_name(d['func'])[:40], d['cu'], '' if d.get('rows') is None else ', %d row(s) differ' % d['rows'])
        parts = ['+ %s: %s' % (nm(d), d['why']) for d in out['new'][:show]] + ['- %s: %s' % (nm(d), d['why']) for d in out['gone'][:show]] + \
                ['~ %s (%s): %s -> %s row(s) differ' % (core.base_name(d['func'])[:40], d['cu'], d['before'], d['after']) for d in out['changed'][:show]]
        more = len(out['new']) + len(out['gone']) + len(out['changed']) - len(parts)
        print('  line %s -> %s (functions whose code matches and whose line table differs from the original): %s%s' % (b.get('line'), v.get('line'), '; '.join(parts), ' ... (+%d)' % more if more > 0 else ''))
    return out

def _one_at_a_time(f):
    """A command that writes the sources of a.target (apply, apply-patch): several started at once on one target run one after the other,
    each on the sources the previous one left (lock of the target's apply path); other targets are not held up."""
    import functools
    @functools.wraps(f)
    def g(a):
        with core.target_lock(a.target): return f(a)
    return g

@_one_at_a_time
def p_apply(a):
    """Check against the current state with a full build in a copy -> when better or equal: back up, write src -> re-verify with the real build.sh (reverted when matches drop)."""
    import shutil, subprocess; from . import search
    t = a.target; fn = resolve(t, a.func); F0 = search.read_src(t)
    F = search.combine(t, F0, fn, a.variant.split('+'))
    if F is None: print('could not regenerate the variant'); return
    mods = search.diff_files(F0, F)
    from . import guards
    if not guards.check(F0, mods): _log_diag(t, fn, a.variant); return dict(applied=False, reason='diag-marker')
    b = search.verify_copy(t, lint=True); v = search.verify_copy(t, mods, lint=True)
    if 'error' in v or 'error' in b: print('build error', v.get('error') or b.get('error')); return dict(applied=False, reason='build-error')
    SEEN = _seen_check(t, mods, b, v, 'variant')
    if SEEN['blind']: print('not applied: %s' % SEEN['text']); return dict(applied=False, reason='build-blind', build_seen=SEEN, _exit=7)
    S_ = lambda x: {k: x.get(k) for k in ('match', 'line', 'numgap', 'size', 'identical')}
    print('now match %d line %d num %d size %d -> variant match %d line %d num %d size %d%s' % (
        b['match'], b['line'], b['numgap'], b['size'], v['match'], v['line'], v['numgap'], v['size'], ' IDENTICAL' if v['identical'] else ''))
    _num_note(t, b, v)
    RL = dict(line_funcs=_line_funcs(t, b, v), rows_lost=_rows_warn(b, v), rows_changed=_rows_changed(t, F0, mods, b, v), scopes=_scopes_changed(t, b, v), line_drift=_drift_warn(t, F0, mods, v), layout=_layout_check(t, b, v, 'variant'))
    RL['place'] = _place_check(t, b, v, 'variant')
    lw, lb, lj = search.lint_gate(b, v)
    if not _lint_ok(t, fn, a.variant, b, v, lw, lb, lj, a.force): return dict(applied=False, reason='lint-rejected', before=S_(b), after=S_(v), **RL)
    if RL['layout']['held'] and not v['identical']:
        if not a.force:
            print('not applied: the link layout moves away from the original (%s). --force when the original backs the change' % RL['layout']['text'])
            if RL['layout'].get('by_section'): print('  by section: %s' % RL['layout']['by_section'])
            return dict(applied=False, reason='layout-regressed', before=S_(b), after=S_(v), **RL)
        print('  --force: applied although the link layout moves away from the original')
    if RL['place']['held_all'] and not v['identical']:
        if not a.force:
            print('not applied: %s. --force when the original backs the change' % _dies_what(RL['place']))
            return dict(applied=False, reason='dies-regressed', before=S_(b), after=S_(v), **RL)
        print('  --force: applied although the abstract instances of .debug_info move away from the order of the original')
    osz = os.path.getsize(core.orig(t))
    better = v['identical'] or v['match'] > b['match'] or (v['match'] == b['match'] and (
        (v['line'] <= b['line'] and v['numgap'] <= b['numgap'] and (v['line'], v['numgap']) != (b['line'], b['numgap'])) or
        ((v['line'], v['numgap']) == (b['line'], b['numgap']) and abs(v['size'] - osz) < abs(b['size'] - osz))))
    ca = search.call_added(F0, F)
    if ca and not a.force: print('not applied: function calls were added (%s) - behaviour may change (risky). Check, then --force' % ','.join(ca)); return dict(applied=False, reason='call-added', before=S_(b), after=S_(v), **RL)
    if v['match'] < b['match'] or not (better or a.force):
        print('not applied (no improvement)'); return dict(applied=False, reason='no-improvement', before=S_(b), after=S_(v), **RL)
    bak = search.backup(t); print('backup', bak)
    for f, s in mods.items(): open(core.srcroot(t) + '/' + f, 'w').write(s)
    r = search.fullbuild(t, core.tdir(t))
    if 'error' in r or r['match'] < b['match']:
        _revert(t, bak, mods)
        print('reverted', r.get('error', r.get('match'))); return dict(applied=False, reason='reverted', before=S_(b), after=S_(v), **RL)
    db().execute('insert into attempts(target,func,pattern,src_hash,cu_before,cu_after,result,at,lint) values(?,?,?,?,?,?,?,?,?)',
                 (t, fn, a.variant, '', b['match'], r['match'], 'applied' + (':lint-forced' if lw else ''), core.now(), lj)); db().commit()
    print('applied: total match %d->%d, line %d->%d, num %d->%d, size %d' % (b['match'], r['match'], b['line'], r['line'], b['numgap'], r['numgap'], r['size']))
    return dict(applied=True, reason='applied', backup=bak, before=S_(b), after=S_(r), **RL)

def _rows_warn(b, v):
    """Apply path: say so when the edit loses line rows the original has (also in functions that do not match, which `line` does not count). A warning, not a rejection."""
    from . import search
    n, txt = search.rows_lost(b, v)
    if n: print('warning: %d line row(s) of the original lost - %s (the edit is not rejected for it: check the line breaks against the line table of the original)' % (n, txt))
    return n

def _rows_changed(t, F0, mods, b, v, show=8):
    """Apply path: what the edit does to the line rows, function by function (search.rows_state) - the functions it edits (a summary)
    and, as a warning, the functions it does not touch whose rows change all the same: with their code unchanged this is a line number
    that moved (a `#line` that does not come back, a pin passed, lines joined above the function) and nothing else shows it - `line`
    counts functions whose code matches, rows_lost the source lines that lose their code. A warning, not a rejection: rows of a
    function nobody edited also move for good reasons (a helper it inlines was edited), the match count and the semantic check are
    the gates, and --force is one switch for all of them.
    -> dict(known, edited[{func, before, after}], other[{func, cu, before, after, code_same, lost[], new[]}], worse (functions the edit
    does not touch that end farther from the original), closer, same, unpaired[function symbols outside the edit that one side only has])"""
    from . import search, guards
    st = search.rows_state(b, v)
    if st is None: return dict(known=False, edited=[], other=[], worse=0, closer=0, same=0, unpaired=[])
    ed, _scope = guards.edited_funcs(F0, dict(F0, **mods), linkage=True); nm = guards.src_namer(t)
    E = [x for x in st if nm(x['func']) in ed or (x['was'] and nm(x['was']) in ed)]
    O = [x for x in st if x['changed'] and x not in E and x['before'] is not None and x['after'] is not None]
    d = lambda x: '%s -> %s' % ('-' if x['before'] is None else x['before'], '-' if x['after'] is None else x['after'])
    far = lambda x: ' (farther)' if (x['before'] is not None and x['after'] is not None and x['after'] > x['before']) else ''
    if E:
        ch = [x for x in E if x['changed']]
        print('line rows of the edited function(s) (rows away from the original, before -> after): %s%s' % (
            ', '.join('%s %s%s' % (core.base_name(x['func'])[:40], d(x), far(x)) for x in (ch or E)[:show]), ' ...' if len(ch or E) > show else ('' if ch else '  (rows unchanged)')))
    worse = [x for x in O if x['after'] > x['before']]; closer = [x for x in O if x['after'] < x['before']]; same = [x for x in O if x['after'] == x['before']]
    if O:
        quiet = [x for x in O if x['code_same']]
        print('warning: line rows changed in %d function(s) the edit does not touch - %d farther from the original, %d closer, %d as far as before (%d of them with their code unchanged: rows only)' % (
            len(O), len(worse), len(closer), len(same), len(quiet)))
        for x in sorted(O, key=lambda x: (x['before'] - x['after'], not x['code_same'], x['func']))[:show]:
            mv = ''
            if x['lost'] or x['new']: mv = '   ' + ', '.join(x['lost'][:3]) + (' ...' if len(x['lost']) > 3 else '') + ' -> ' + (', '.join(x['new'][:3]) or '-') + (' ...' if len(x['new']) > 3 else '')
            print('  %-40s %s rows away from the original%s%s' % (core.base_name(x['func'])[:40], d(x), '' if x['code_same'] else '  (its code changed too)', mv))
        if len(O) > show: print('  ... %d more' % (len(O) - show))
        print('  (the edit is not rejected for it: check the line numbers behind the edit - a `#line` that is not ended, a pin, lines added or joined above these functions%s)' % (
            '' if worse else '; none of them ends farther from the original'))
    U = [x for x in st if x not in E and (x['before'] is None or x['after'] is None)]      # a piece (.part, .constprop) of a function the edit does not touch that is there on one side only
    if U: print('note: %d function symbol(s) outside the edit are there before or after only (pieces the compiler splits off or numbers anew): %s%s' % (
        len(U), ', '.join('%s%s' % ('+' if x['before'] is None else '-', core.base_name(x['func'])[:32]) for x in U[:6]), ' ...' if len(U) > 6 else ''))
    K = lambda x: dict(func=x['func'], cu=x['cu'], before=x['before'], after=x['after'], code_same=x['code_same'], lost=x['lost'][:12], new=x['new'][:12])
    return dict(known=True, edited=[dict(func=x['func'], before=x['before'], after=x['after'], changed=x['changed']) for x in E], other=[K(x) for x in O],
                worse=len(worse), closer=len(closer), same=len(same), unpaired=[x['func'] for x in U])

def _scopes_changed(t, b, v, show=8):
    """Apply path: what the edit does to the scope trees of the debug information (search.scopes_state) - the inlined call sites with
    the line of each call (DW_AT_call_line: for a C++ compiler such as g++ 4.9 the line the call ends on, for the C compiler the line
    of the function name), their order and nesting, the lexical blocks, the declaration lines. The line table shows none of it, so
    an edit that moves a closing parenthesis, joins two statements or adds a scope keeps every row and still changes .debug_info:
    the functions that end farther from the original are named as a warning (not a rejection - as with the line rows, the match
    count and the semantic check are the gates), the ones that come closer in one line. Farther / closer is read from the tree
    first and from the extents only between trees with as many entries there (search.scopes_delta): a function can be
    closer with more entries (`2 -> 4`: its call sites agree now and its extents are compared for the first time - said).
    -> dict(known, before / after = [functions, entries that differ], worse[{cu, func, before, after, kinds, detail}], closer[{...}], moved[{cu, func, n}])"""
    from . import search
    st = search.scopes_state(b, v)
    if st is None: return dict(known=False, before=None, after=None, worse=[], closer=[], moved=[])
    nm = lambda x: core.base_name(x['func'])[:40]
    if st['before'] != st['after'] or st['worse'] or st['closer'] or st['moved']:
        print('debug scopes (inlined call sites, lexical blocks, declaration lines; functions / entries that differ from the original): %d / %d -> %d / %d' % (
            st['before'][0], st['before'][1], st['after'][0], st['after'][1]))
    if st['worse']:
        print('warning: the debug scopes of %d function(s) end farther from the original (the line table does not show it):' % len(st['worse']))
        for x in st['worse'][:show]:
            print('  %-40s %d -> %d entr%s that differ%s' % (nm(x), x['before'], x['after'], 'y' if x['after'] == 1 else 'ies', '  (%s)' % ', '.join(x['kinds']) if x['kinds'] else ''))
            for l in x['detail'][:3]: print('      ' + l)
            if len(x['detail']) > 3: print('      ... (%d more)' % (len(x['detail']) - 3))
        if len(st['worse']) > show: print('  ... %d more' % (len(st['worse']) - show))
        print('  (the edit is not rejected for it: check where each inlined call ends - a closing parenthesis or a statement moved to another line, statements joined or split, a new `{ }` scope with a declaration; `recoder cmp %s <function> --calls` names the entries)' % t)
    if st['closer']: print('debug scopes closer to the original in %d function(s): %s%s' % (len(st['closer']), ', '.join('%s %d -> %d%s' % (nm(x), x['before'], x['after'], ' (its call sites / blocks agree now: %d extent(s) are compared that were not)' % x['shown'] if x.get('shown') else '') for x in st['closer'][:show]), ' ...' if len(st['closer']) > show else ''))
    if st['moved']: print('debug scopes changed, as far from the original as before, in %d function(s): %s%s' % (len(st['moved']), ', '.join(nm(x) for x in st['moved'][:show]), ' ...' if len(st['moved']) > show else ''))
    K = lambda x: dict(dict(cu=x['cu'], func=x['func'], before=x['before'], after=x['after'], kinds=x['kinds'], detail=x['detail'][:12]), **({'shown': x['shown']} if x.get('shown') else {}))
    return dict(known=True, before=st['before'], after=st['after'], worse=[K(x) for x in st['worse']], closer=[K(x) for x in st['closer']], moved=st['moved'])

def _drift(t, F):
    """{file: text} of sources of target t -> {file: [srctext.line_drift entries]} (files with pins only)."""
    from . import srctext
    out = {}
    for f, s_ in F.items():
        if not f.endswith('.src') or '\n@' not in '\n' + s_ or '#' not in s_: continue
        L = s_.split('\n'); d = srctext.line_drift(L, core.line_map(t, f, L))
        if d: out[f] = d
    return out

def _drift_text(f, x):
    """One sentence for a `#line` directive that is still in force at a pin (a srctext.line_drift entry). Without a verdict (the
    source alone was read) it says what follows if the pins are the numbers meant; with one (_drift_verdict: the line table of a
    build was asked) it says what the line table shows - 'intended' / 'consistent': the rows behind the directive are those of the
    original, the pins there are lines of the generated file; 'differs': they are not, with the rows; 'unverified': no function can say."""
    off = x['off']; over = ', over %d pins' % x['pins'] if x['pins'] > 1 else ''; v = x.get('verdict'); ev = x.get('rows') or {}
    head = "%s:%d `%s` is still in force at the pin @%d (line %d): the compiler counts %s there" % (
        f, x['line'], x['text'][:60], x['pin'], x['at'], ('line %d' % x['counted'][1]) if off is not None else '%s:%d' % x['counted'])
    fix = 'end the renumbered stretch with `#line %d` in front of the pin' % x['pin']
    if v is None: return head + ((', so every row behind it is %d line(s) %s%s' % (abs(off), 'low' if off < 0 else 'high', over)) if off else '') + ' - ' + fix
    how = (', %d line(s) %s than the pin says%s' % (abs(off), 'lower' if off < 0 else 'higher', over)) if off else (', another file than the pin stands in%s' % over)
    fns = lambda rows: ', '.join(core.base_name(r[1]) for r in rows[:4]) + (' +%d' % (len(rows) - 4) if len(rows) > 4 else '')
    tail = ' The pins behind it are lines of the generated file, not the compiler\'s count (nothing to do)'
    if v == 'intended':
        return head + how + ' - and so does the original: the line rows of %d function(s) with code behind the directive are the original\'s (%s; %d row(s)).' % (len(ev['same']), fns(ev['same']), sum(r[2] for r in ev['same'])) + tail
    if v == 'consistent':
        S = ev['same'] + ev['shared']; W = ev['weak']
        why = ('the rows with these line numbers are the original\'s in %d function(s) whose code matches (%s; %d row(s))' % (len(S), fns(S), sum(r[2] for r in S))) if S else \
              ('the lines with code there are the original\'s in %d function(s) (%s; their code differs, so the rows themselves cannot be compared)' % (len(W), fns(W)))
        return head + how + ' - and no row of the line table says otherwise: %s%s.' % (why, ' - numbers that a renumbered copy outside the stretch has too, so the two cannot be told apart' if S and not ev['same'] else '') + tail
    if v == 'differs' and ev['differ']:
        d = ev['differ'][0]; cut = lambda L: ' '.join(L[:6]) + (' ...' if len(L) > 6 else ''); np = sum(1 for r in ev['differ'] if r[4])
        return head + how + ' - and the line rows behind it differ from the original in %d function(s) whose code matches (%s; %s: the rebuild alone has %s, the original alone %s)%s: %s%s' % (
            len(ev['differ']), fns(ev['differ']), core.base_name(d[1]), cut(d[2]) or '-', cut(d[3]) or '-',
            '; counted as the pins say the rows of %s are the original\'s' % ('all of them' if np == len(ev['differ']) else '%d of them' % np) if np else '', fix, '' if np == len(ev['differ']) else ', or move the lines to the rows the original has')
    if v == 'differs':
        S = ev['shifted']
        return head + how + ' - and counted as the pins say the lines that have code behind it are exactly the original\'s in %d function(s) (%s; their code differs now, and counted as the compiler does their lines differ too): %s' % (len(S), fns(S), fix)
    return head + how + ' - the line table cannot say which count is meant (%s). If the pins behind it are not written for the compiler\'s count every row behind it is off: %s' % (
        ('no function has code on the lines behind the directive' if not ev.get('unjudged') else 'the %d function(s) with code behind the directive differ in code and in the lines that have code: %s' % (len(ev['unjudged']), fns(ev['unjudged']))) if ev.get('known') else 'no line rows of a build at hand', fix)

def _drift_verdict(t, f, x, text, cus):
    """Is the number the compiler counts behind a `#line` directive that is still in force at a pin (x: a srctext.line_drift entry of
    file f, whose text is given) the number the original has? The source cannot say - the stretch may be renumbered on purpose,
    with pins that name lines of the generated file - but the line table can: cus = {CU: dict(funcs = {function: (size in the
    original, size, state)}, sig = {function: dict(bag, obag = its line rows / those of the original as multisets - core._linestate)})}
    of a build of these sources (search.fullbuild(lint=True)['rows'], or _drift_sigs for the objects of a build copy; None: no build).
    Looked at: the functions that have a row on a line of the stretch (from the pinned text to the next directive, as the compiler
    counts). Their rows on the lines of the stretch, under either numbering, are compared with the original's: of a function whose
    code matches every row (line, discriminator, how often), of one whose code differs the lines that have code. A number that
    lines outside the stretch are counted as too (a copy renumbered to the same lines) cannot be told from them: a function with
    rows on such numbers alone is weaker evidence.
    -> x with verdict =
         'differs'     a function whose code matches has other rows there than the original, or one whose code differs has the lines
                       of the original exactly when they are counted as the pins say
         'intended'    a function whose code matches has rows on lines of the stretch alone, and all such rows are the original's
         'consistent'  no row says otherwise, by weaker evidence: rows on shared numbers, or functions whose code differs
         'unverified'  no function can say (or no build)
       rows = dict(known, same = [(CU, function, rows)] code matches, rows on lines of the stretch alone; shared = [...] code
       matches, rows on shared numbers only; weak = [(CU, function, lines)] code differs, the lines with code are the original's;
       differ = [(CU, function, [rows the rebuild alone has], [rows the original alone has], the rows are the original's when
       counted as the pins say)]; shifted = [(CU, function, lines)] code differs, the lines with code are the original's when counted
       as the pins say; unjudged = [(CU, function)] code differs and the lines fit neither way)."""
    L = text.split('\n'); lm = core.line_map(t, f, L); main = core._line_main(t); end = min((x.get('until') or len(L) + 1) - 1, len(L)); a0 = x['at'] - 1
    key = lambda c: '%s%d' % ('' if c[0] in main else c[0] + ':', c[1]); cnt = set(); pin = set(); asp = {}
    for k in range(a0, end):
        if lm.cc[k] is not None and lm.gen[k] is not None: cnt.add(key(lm.cc[k])); pin.add(key((lm.name, lm.gen[k]))); asp[key(lm.cc[k])] = key((lm.name, lm.gen[k]))
    U = cnt | pin; own = cnt - {key(lm.cc[k]) for k in range(len(L)) if not a0 <= k < end and lm.cc[k] is not None and lm.gen[k] is not None}
    ln = lambda k: k.split('/')[0].rstrip('!'); ev = dict(known=False, same=[], shared=[], weak=[], differ=[], shifted=[], unjudged=[])
    def pinned(A):                                           # the rows of the stretch under the numbers the pins give them
        out = {}
        for k, n in A.items(): b = ln(k); k2 = asp[b] + k[len(b):] if b in asp else k; out[k2] = out.get(k2, 0) + n
        return out
    for cu, r in sorted((cus or {}).items()):
        if 'sig' not in r: continue
        ev['known'] = True
        for fn, v in sorted(r['sig'].items()):
            bag = v.get('bag') or {}; ob = v.get('obag') or {}
            if not any(ln(k) in cnt for k in bag): continue
            st = (r.get('funcs') or {}).get(fn); A = {k: n for k, n in bag.items() if ln(k) in U}; B = {k: n for k, n in ob.items() if ln(k) in U}
            if not st or not core.is_ok(st[2]):
                la = {ln(k) for k in A}; lb = {ln(k) for k in B}
                if la == lb: ev['weak'].append((cu, fn, len(la)))
                elif {ln(k) for k in pinned(A)} == lb: ev['shifted'].append((cu, fn, len(la)))
                else: ev['unjudged'].append((cu, fn))
            elif A != B: ev['differ'].append((cu, fn, core.bag_less(A, B), core.bag_less(B, A), pinned(A) == B))
            else: ev['same' if any(ln(k) in own for k in A) else 'shared'].append((cu, fn, sum(A.values())))
    v = 'differs' if ev['differ'] or ev['shifted'] else ('intended' if ev['same'] else ('consistent' if ev['shared'] or (ev['weak'] and not ev['unjudged']) else 'unverified'))
    return dict(x, verdict=v, rows=ev)

def _drift_sigs(n):
    """The line rows of every function of the objects in the status build copy of unit n, in the form _drift_verdict reads
    ({CU: dict(funcs, sig)}); {} for a unit without objects or line tables."""
    from . import status
    out = {}
    if n not in core.TARGETS or n not in status.BYNAME or not core.feat(n, 'lines'): return out
    for o in status.objs_of(status.BYNAME[n]):
        cu = os.path.basename(o)[:-2]
        if cu not in core.TARGETS[n]['cus']: continue
        tmp = [o[:-2] + x for x in ('.lt.elf', '.ltd.elf') if not os.path.exists(o[:-2] + x)]      # (the temporary link the line table is read from: not left in the build copy)
        try: s = core.score(n, o, cu, rowsig=True)
        finally:
            for x in tmp:
                try: os.unlink(x)
                except OSError: pass
        if 'rowsig' in s: out[cu] = dict(funcs=s['funcs'], sig=s['rowsig'])
    return out

def _drift_json(f, x):
    d = dict(file=f, line=x['line'], text=x['text'], pin=x['pin'], counted=list(x['counted']), off=x['off'], pins=x['pins'])
    if x.get('verdict'):
        ev = x['rows']; d.update(verdict=x['verdict'], same=[list(r) for r in ev['same'][:12]], shared=[list(r) for r in ev['shared'][:12]], weak=[list(r) for r in ev['weak'][:12]], differ=[dict(cu=r[0], func=r[1], rebuilt_only=r[2][:12], original_only=r[3][:12], as_pinned=r[4]) for r in ev['differ'][:12]], shifted=[list(r) for r in ev['shifted'][:12]], unjudged=len(ev['unjudged']))
    return d

def _drift_warn(t, F0, mods, v=None):
    """Apply path: `#line` directives of the edited files that are still in force at a pin (srctext.line_drift) and were not so before
    the edit. A warning, not a rejection. v = the full build of the edited sources (search.fullbuild(lint=True)): its line rows
    say whether the compiler's count behind the directive is the one of the original (_drift_verdict) - then it is a note, and
    the entry carries verdict = 'intended' / 'consistent'. -> [dict(file, line, text, pin, counted, off, pins[, verdict, same, differ, unjudged])]"""
    try: now = _drift(t, mods); was = _drift(t, {f: F0[f] for f in mods if f in F0})
    except Exception as e: print('line directive check skipped (%r)' % (e,)); return []
    out = []; cus = (v or {}).get('rows') if isinstance(v, dict) else None
    for f, ds in now.items():
        old = {(x['text'], x['pin']) for x in was.get(f, ())}
        for x in ds:
            if (x['text'], x['pin']) in old: continue
            if cus:
                try: x = _drift_verdict(t, f, x, mods[f], cus)
                except Exception: pass
            print(('note: ' if x.get('verdict') in ('intended', 'consistent') else 'warning: ') + _drift_text(f, x)); out.append(_drift_json(f, x))
    return out

def _log_diag(t, fn, what):
    """Record an apply that was rejected for diagnostic markers in attempts as 'diag-rejected'."""
    db().execute('insert into attempts(target,func,pattern,src_hash,result,at) values(?,?,?,?,?,?)', (t, fn, what, '', 'diag-rejected', core.now())); db().commit()

def _revert(t, bak, mods):
    """Revert an apply: copy the files back from the backup and regenerate the generated sources (gen.sh; linepad in the flat layout)."""
    import subprocess
    for f in mods: shutil.copyfile(core.srcroot(t, bak) + '/' + f, core.srcroot(t) + '/' + f)
    subprocess.run(['sh', core.tdir(t) + '/gen.sh'] if os.path.exists(core.tdir(t) + '/gen.sh') else ['true'], env=core.build_env())
    if core.is_flat(t):
        for f in mods:
            if f.endswith('.src'): core.gen_one(t, core.srcroot(t) + '/' + f, core.tdir(t) + '/' + core.gen_name(t, f), f)

def _lint_ok(t, fn, what, b, v, lw, lb, lj, force):
    """Semantic check (lint gate): reject when the semantic set of a non-matching function moves away from the original (--force only). A rejection is recorded in attempts as 'lint-rejected'."""
    from . import audit
    if lw is None: print('semantic check skipped (%s)' % lj[:120]); return True
    if not lw:
        print('semantic check: no function moved away from the original' + (' (%d came closer)' % lb if lb else '')); return True
    print('semantic check: %d function(s) do not match and move away from the original semantically' % len(lw))
    for f_, ks in lw[:8]: print('  %-44s %s' % (core.base_name(f_)[:44], audit.fmt_keys(ks)))
    if force: print('  --force: applied anyway (recorded in attempts as lint-forced)'); return True
    db().execute('insert into attempts(target,func,pattern,src_hash,cu_before,cu_after,result,at,lint) values(?,?,?,?,?,?,?,?,?)',
                 (t, fn, what, '', b['match'], v['match'], 'lint-rejected', core.now(), lj)); db().commit()
    print('not applied: the semantics move away from the original - the difference `recoder lint %s %s` would show after applying. Use --force when the original backs it' % (t, core.base_name(lw[0][0])))
    return False

def _patch_names(txt, names):
    """Rewrite the file headers of a unified diff to the bare names of the source files, whatever prefix the paths carry (`a/src/x.c.src`,
    `src/x.c.src`, `<target>/src/x.c.src`, an absolute path): each file is found by the longest name that ends its path, so one patch may mix
    prefixes and no strip level has to be guessed. -> (rewritten text, [paths that are no source file of the target])"""
    L = txt.split('\n'); out = []; bad = []; i = 0; old = new = 0          # old / new: lines of the current hunk still to come (inside a hunk nothing is a header)
    def name(h):
        q = h[4:].split('\t')[0].strip()
        if q == '/dev/null': return None
        c = [n for n in names if q == n or q.endswith('/' + n)]
        return max(c, key=len) if c else ''
    while i < len(L):
        l = L[i]
        if old > 0 or new > 0:
            if l[:1] in ' -': old -= 1
            if l[:1] in ' +': new -= 1
            if l == '': old -= 1; new -= 1                                   # an empty context line whose single space was stripped
            out.append(l); i += 1; continue
        m = re.match(r'@@ -\d+(?:,(\d+))? \+\d+(?:,(\d+))? @@', l)
        if m: old = int(m.group(1) or 1); new = int(m.group(2) or 1); out.append(l); i += 1; continue
        if l.startswith('--- ') and i + 2 < len(L) and L[i + 1].startswith('+++ ') and L[i + 2].startswith('@@'):
            n = name(L[i + 1]) or name(l)
            if not n: bad.append((L[i + 1][4:].split('\t')[0].strip() + ' ' + l[4:].split('\t')[0].strip()).replace('/dev/null', '').strip() or '/dev/null'); out += [l, L[i + 1]]
            else: out += ['--- ' + n, '+++ ' + n]
            i += 2; continue
        if l.startswith(('diff ', 'Index: ', 'index ', '=====', 'new file mode', 'deleted file mode', 'old mode', 'new mode', 'similarity index', 'rename ')): i += 1; continue      # git / svn lines between files
        out.append(l); i += 1
    return '\n'.join(out), bad

def _is_diff(txt):
    """Does a text carry what patch(1) can place: the two file headers and a hunk of a unified diff, or those of a context diff."""
    L = txt.split('\n')
    for i in range(len(L) - 2):
        if L[i].startswith('--- ') and L[i + 1].startswith('+++ ') and L[i + 2].startswith('@@ -'): return True
        if L[i].startswith('*** ') and L[i + 1].startswith('--- ') and L[i + 2].startswith('***************'): return True
    return False

def _src_named(names, path):
    """The source file a path names: the longest of names that ends the path (as the files of a patch are found), or None."""
    q = path.replace('\\', '/'); c = [n for n in names if q == n or q.endswith('/' + n)]
    return max(c, key=len) if c else None

CLOSE = 0.5          # an input counts as a copy of a source file when at least this share of the lines of the two is common

def _closest_src(txt, F0, top=3):
    """The source files most like a text -> [(file name, likeness 0..1)] best first. Likeness = the lines the two have in common
    (white space at the ends ignored, each line as often as both have it) x 2 / the lines of both - what difflib's quick_ratio counts."""
    import collections
    cnt = lambda s: collections.Counter(l.strip() for l in s.split('\n') if l.strip())
    A = cnt(txt); na = sum(A.values()); out = []
    for f, s_ in F0.items():
        B = cnt(s_); nb = sum(B.values())
        if na and nb: out.append((2.0 * sum((A & B).values()) / (na + nb), f))
    return [(f, round(r, 3)) for r, f in sorted(out, key=lambda x: (-x[0], x[1]))[:top]]

def _name_mismatch(t, spec, txt, F0, why, what=None):
    """Report an input that is no diff and is not named like a source file of the target (reason name-mismatch): what is wrong, and the
    source file it is most like - the file an edited copy under another name most likely stands for. -> None (the failure of _manual_files)."""
    near = _closest_src(txt, F0); hit = [x for x in near if x[1] >= CLOSE]; base = os.path.basename(spec)
    why.update(reason='name-mismatch', input=base, closest=[dict(file=f, likeness=r) for f, r in near])
    hint = ''
    if re.match(r'\d+(,\d+)?[acd]\d+(,\d+)?\s*$', txt.lstrip().split('\n')[0]): hint = ' - this looks like the output of a plain `diff`: make the patch with `diff -u`'
    print('patch failed: %s' % (what or '%s is neither a diff nor named like a source file of %s (no source file %s)' % (spec, t, base)))
    print('  an edited copy must carry the name of the source file it replaces (the names are those of %s); a patch must be a unified diff (`--- file` / `+++ file` / `@@` lines)%s' % (core.srcroot(t), hint))
    if hit:
        print('  closest by content: %s' % ', '.join('%s (%d%% of the lines in common)' % (f, int(r * 100)) for f, r in hit))
        print('  if it is the edited copy of %s: rename it, or name the file with --as:  recoder apply-patch %s %s --as %s' % (hit[0][0], t, spec, hit[0][0]))
    else: print('  no source file of %s is like it%s' % (t, (' (the closest: %s, %d%% of the lines in common)' % (near[0][0], int(near[0][1] * 100))) if near and near[0][1] >= 0.05 else ''))
    return None

BUILD = '(build) '    # what marks a file outside the sources (a build file of the target: `build_files`) among the files of an edit

def build_files(t):
    """The files of target t outside its sources that `apply-patch` may write (`build_files` of the target: paths below the
    target directory) -> {path: text} of those that exist."""
    out = {}
    for f in core.TARGETS[t].get('build_files') or ():
        p = core.tdir(t) + '/' + f
        if os.path.isfile(p): out[f] = open(p, errors='surrogateescape').read()
    return out

def _build_script_names(t):
    """File names the build command of target t runs that lie in the target directory (`build.sh` of `sh {root}/build.sh`):
    what an input is most likely meant for when it carries such a name and the configuration does not allow it."""
    out = set()
    for c in core.TARGETS[t]['build']['cmd']:
        b = os.path.basename(c.replace('{root}', '').replace('{out}', ''))
        if b and os.path.isfile(core.tdir(t) + '/' + b): out.add(b)
    return out

def _not_allowed(t, name, why):
    """An input named like the build script of the target while `build_files` does not name it: say so (reason
    build-file-not-allowed) -> None (the failure of _manual_files)."""
    why.update(reason='build-file-not-allowed', input=name)
    print('patch failed: %s is the build script of %s, outside its sources - apply-patch writes such a file only when the configuration allows it: build_files = ["%s"] in [target.%s] of recoder.toml (then the edit goes through the same gate: full build in a copy before and after, link layout and SHA-256 against the original, backup, rebuild, revert)' % (name, t, name, t))
    return None

def _split_build(mods):
    """The files of an edit -> ({source file: text}, {build file (path below the target directory): text})."""
    return {f: s for f, s in mods.items() if not f.startswith(BUILD)}, {f[len(BUILD):]: s for f, s in mods.items() if f.startswith(BUILD)}

def _manual_files(t, spec, as_=None, why=None):
    """A patch file (unified diff of files in src; any path prefix) or an edited .src file / directory -> {src file name: new text},
    None when the input cannot be used (why, a dict, takes the reason and what belongs to it - patch-failed by default).
    An edited copy is known by its name: the path ends in the name of the source file it replaces (a directory: the files that are named
    like source files). as_ (--as) names that file for a copy kept under another name. An input that is neither a diff nor named like
    a source file is reported as such (name-mismatch, with the source file it is most like) instead of being handed to patch(1).
    Files outside the sources that the configuration allows (`build_files` of the target: the build script) are taken the same
    way - an edited copy by its name, a file of a directory, a file a diff names - and come back under the key BUILD + path
    (_split_build takes them apart); a build script the configuration does not allow is refused with that said."""
    import subprocess, tempfile; from . import search
    F0 = search.read_src(t); why = {} if why is None else why
    B0 = {f: s for f, s in build_files(t).items() if f not in F0}        # (a source file of that name stays a source file)
    if os.path.isdir(spec):
        if as_: raise SystemExit('apply-patch: --as names the source file that one edited copy replaces - %s is a directory (its files are taken by their names)' % spec)
        if not any(os.path.exists(spec + '/' + f) for f in list(F0) + list(B0)):          # nothing in it is named like a source file: not "no change"
            fs = sorted(f for f in os.listdir(spec) if os.path.isfile(spec + '/' + f) and not f.endswith(('.patch', '.diff', '.orig', '.rej')))
            if not fs: print('patch failed: the directory %s holds no file' % spec); why.update(reason='name-mismatch', input=os.path.basename(spec.rstrip('/')), closest=[]); return None
            if len(fs) == 1 and fs[0] in _build_script_names(t): return _not_allowed(t, fs[0], why)
            return _name_mismatch(t, spec + '/' + fs[0], open(spec + '/' + fs[0], errors='replace').read(), F0, why,
                                  'no file of the directory %s is named like a source file of %s (%d file(s): %s%s)' % (spec, t, len(fs), ', '.join(fs[:4]), ' …' if len(fs) > 4 else ''))
        out = {f: open(spec + '/' + f).read() for f in F0 if os.path.exists(spec + '/' + f) and open(spec + '/' + f).read() != F0[f]}
        out.update({BUILD + f: open(spec + '/' + f, errors='surrogateescape').read() for f in B0 if os.path.isfile(spec + '/' + f) and open(spec + '/' + f, errors='surrogateescape').read() != B0[f]})
        return out
    txt = open(spec, errors='surrogateescape').read(); isd = _is_diff(txt)
    if as_:
        if isd: raise SystemExit('apply-patch: --as names the source file that an edited copy replaces - %s is a diff (its headers name the files)' % spec)
        n = _src_named(F0, as_)
        if not n and _src_named(B0, as_): n = _src_named(B0, as_); return {BUILD + n: txt} if txt != B0[n] else {}
        if not n and os.path.basename(as_) in _build_script_names(t): return _not_allowed(t, os.path.basename(as_), why)
        if not n:
            import difflib
            near = difflib.get_close_matches(os.path.basename(as_), list(F0), 3, 0.5); why.update(reason='name-mismatch', input=os.path.basename(spec), closest=[dict(file=f, likeness=None) for f in near])
            print('patch failed: --as %s: %s has no source file of that name (the names are those of %s%s)' % (as_, t, core.srcroot(t), ('; close names: ' + ', '.join(near)) if near else '')); return None
        return {n: txt} if txt != F0[n] else {}
    n = _src_named(F0, os.path.abspath(spec))
    if n and not txt.startswith(('--- ', 'diff ', 'Index:')):
        return {n: txt} if txt != F0[n] else {}
    nb = _src_named(B0, os.path.abspath(spec))
    if nb and not isd: return {BUILD + nb: txt} if txt != B0[nb] else {}             # an edited copy of a build file the configuration allows
    if not isd and not n and os.path.basename(spec) in _build_script_names(t): return _not_allowed(t, os.path.basename(spec), why)
    if not isd: return _name_mismatch(t, spec, txt, F0, why)
    ptxt, bad = _patch_names(txt, list(F0) + list(B0))
    if bad:
        nob = [x for x in bad if any(os.path.basename(p) in _build_script_names(t) for p in x.split())]
        if nob and len(nob) == len(bad): return _not_allowed(t, os.path.basename(nob[0].split()[0]), why)
        print('patch failed: not a source file of %s: %s  (the files of a patch are found by name in %s; adding or removing files is not supported)' % (t, ', '.join(bad[:8]), core.srcroot(t))); return None
    os.makedirs(search.SP, exist_ok=True); w = tempfile.mkdtemp(prefix='applypatch_', dir=search.SP)       # a directory of its own: several apply-patch runs may be under way
    try:
        for f, s_ in list(F0.items()) + list(B0.items()):
            os.makedirs(os.path.dirname(w + '/' + f), exist_ok=True); open(w + '/' + f, 'w', errors='surrogateescape').write(s_)
        open(w + '/.patch', 'w', errors='surrogateescape').write(ptxt)
        r = subprocess.run(['patch', '-p0', '--batch', '--forward', '--no-backup-if-mismatch', '-d', w, '-i', w + '/.patch'], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        if r.returncode: print('patch failed', r.stdout[-600:], r.stderr[-300:]); return None
        out = {f: open(w + '/' + f).read() for f in F0 if open(w + '/' + f).read() != F0[f]}
        out.update({BUILD + f: open(w + '/' + f, errors='surrogateescape').read() for f in B0 if open(w + '/' + f, errors='surrogateescape').read() != B0[f]})
        return out
    finally: shutil.rmtree(w, ignore_errors=True)

@_one_at_a_time
def p_apply_patch(a):
    """Apply a manual edit: check with a full build in a copy -> back up -> write src -> re-verify with the real build.sh (reverted when matches drop) -> attempts 'manual'.
    --strict (used by the MCP tool submit_patch): no --force, and the edit is also rejected when the semantic state is unavailable, when the gain is
    illusory, or when calls were added to a function that does not match (guards.strict)."""
    import subprocess; from . import search
    strict = bool(getattr(a, 'strict', False))
    if strict and a.force: raise SystemExit('apply-patch: --strict and --force exclude each other')
    t = a.target; why = {}; mods = _manual_files(t, a.patch, getattr(a, 'as_file', None), why)
    if mods is None: return dict(dict(applied=False, reason='patch-failed'), **why)
    if not mods: print('no change'); return dict(applied=False, reason='no-change')
    mods, bmods = _split_build(mods)                                # (bmods: files outside the sources the configuration lets an edit write - the build script; they go through the same builds)
    if bmods and strict:
        print('not applied (--strict): the edit writes %s, outside the sources - a build script is not changed unattended; a person applies it without --strict' % ', '.join(sorted(bmods)))
        return dict(applied=False, reason='build-file-strict', files=sorted(mods), build_files=sorted(bmods))
    m2, perr = core.pin_directives(t, mods) if mods else (mods, None)      # (directive pins `@#N` / `@#` of an edited text: written to the sources as the `#line` directives they stand for)
    if perr: print('patch failed: %s' % perr); return dict(applied=False, reason='patch-failed', error=perr, files=sorted(mods))
    if m2 is not mods: print('directive pins (`@#N`, `@#`) of %s are written as `#line` directives' % ', '.join(sorted(f for f in mods if m2[f] != mods[f]))); mods = m2
    if mods: print('changed files:', ' '.join(sorted(mods)))
    from . import guards
    F0 = search.read_src(t); B0 = build_files(t)
    if bmods:
        import difflib
        print('changed build files (outside the sources; `build_files` of [target.%s] allows them): %s - checked by the same full builds in a copy: the functions, the link layout and the SHA-256 of the linked file, before and after' % (t, ' '.join(sorted(bmods))))
        for f in sorted(bmods):
            dl = [l for l in difflib.unified_diff(B0.get(f, '').split('\n'), bmods[f].split('\n'), f, f, lineterm='', n=0) if not l.startswith(('---', '+++'))]
            for l in dl[:12]: print('    %s' % l[:300])
            if len(dl) > 12: print('    ... %d more line(s) of the diff of %s' % (len(dl) - 12, f))
    if not guards.check(dict(F0, **{BUILD + f: s for f, s in B0.items()}), dict(mods, **{BUILD + f: s for f, s in bmods.items()})):
        _log_diag(t, resolve(t, a.func) if a.func else '(manual)', 'manual:' + (a.note or os.path.basename(a.patch))); return dict(applied=False, reason='diag-marker', files=sorted(mods), build_files=sorted(bmods))
    kl = getattr(a, 'keep_linked', None); ex = getattr(a, 'exec_', None); tmpk = None
    if kl or ex is not None:                                           # the linked files of the two builds are wanted: kept where asked, else for the runs of --exec only
        import tempfile; from . import variants as V_
        if kl: kl = os.path.abspath(kl)
        else: os.makedirs(search.SP, exist_ok=True); tmpk = kl = tempfile.mkdtemp(prefix='applypatch_linked_', dir=search.SP)
        pb, pv = V_.linked_path(t, kl, V_.BASE_DIR), '%s/%s' % (kl, os.path.basename(core.product(t)))
        b = search.verify_copy(t, lint=True, keep=pb); v = search.verify_copy(t, mods, lint=True, keep=pv, build=bmods)
    else: b = search.verify_copy(t, lint=True); v = search.verify_copy(t, mods, lint=True, build=bmods)
    EX = None
    try:
        if ex is not None and 'error' not in v and 'error' not in b: EX = _edit_exec(t, F0, mods, a.func, b, v, ex or None, getattr(a, 'j', None), getattr(a, 'exec_time', None))      # (run now, said below: the files go with their directory)
    finally:
        if tmpk: shutil.rmtree(tmpk, ignore_errors=True)
    if 'error' in v or 'error' in b:
        print('build error', v.get('error') or b.get('error')); return dict(applied=False, reason='build-error', files=sorted(mods), error=(v.get('error') or b.get('error'))[-400:], broken='edit' if 'error' not in b else 'current sources')
    S_ = lambda x: {k: x.get(k) for k in ('match', 'line', 'numgap', 'size', 'identical')}; G = {}
    RL = {}
    if kl and not tmpk: RL['linked'] = dict(edit=v.get('kept'), base=b.get('kept'), error=v.get('keep_error') or b.get('keep_error'))
    if EX is not None: RL['exec'] = EX
    if bmods: RL['build_files'] = sorted(bmods)
    RL['build_seen'] = SEEN = _seen_check(t, mods, b, v) if mods else dict(known=False, cus={}, blind=[], suspect=[], seen=[], via={}, errors={}, tried=0, left=0, unjudged=None, text='', warning='')
    if SEEN['blind']:                                              # (the build did not compile the edit: no figure of it says anything - not even for a dry run, and --force does not get past it)
        print('%s: %s' % ('dry-run: not applied, and a real apply would be rejected' if a.dry_run else 'not applied', SEEN['text']))
        if not a.dry_run:
            db().execute('insert into attempts(target,func,pattern,src_hash,cu_before,cu_after,result,at) values(?,?,?,?,?,?,?,?)',
                         (t, resolve(t, a.func) if a.func else '(manual)', 'manual:' + (a.note or os.path.basename(a.patch)), '', b.get('match'), v.get('match'), 'manual-rejected:build-blind', core.now())); db().commit()
        return dict(dict(applied=False, reason='build-blind', files=sorted(mods), _exit=7, **RL), **({'gates': dict(build_blind=list(SEEN['blind']))} if strict else {}))
    R_ = lambda ok, why, aft=None, **kw: dict(dict(applied=ok, reason=why, files=sorted(mods), before=S_(b), after=S_(aft or v), **RL, **kw), **({'gates': G} if strict else {}))
    print('now match %d line %d num %d size %d -> edit match %d line %d num %d size %d%s' % (
        b['match'], b['line'], b['numgap'], b['size'], v['match'], v['line'], v['numgap'], v['size'], ' IDENTICAL' if v['identical'] else ''))
    _num_note(t, b, v)
    RL['line_funcs'] = _line_funcs(t, b, v)
    RL['rows_lost'] = _rows_warn(b, v); RL['rows_changed'] = _rows_changed(t, F0, mods, b, v); RL['scopes'] = _scopes_changed(t, b, v); RL['line_drift'] = _drift_warn(t, F0, mods, v)
    RL['layout'] = LY = _layout_check(t, b, v)
    away = bool(LY['held']) and not v['identical']                 # (what the edit is held to - layout.judge; a build that is the original cannot be away from it)
    RL['place'] = PL = _place_check(t, b, v)
    daway = bool(PL['held_all']) and not v['identical']            # (the abstract instances of .debug_info of a unit end further from the order of the original, or attributes of its entries from the original's - dies.py)
    dwhat = _dies_what(PL)
    if RL.get('linked'):
        lk = RL['linked']
        if lk['edit']: print('linked file of the edit kept: %s%s   (recoder exec %s --rebuilt %s <function...>)' % (lk['edit'], ' - of the current sources: %s' % lk['base'] if lk['base'] else '', _exec_unit(t) or '<build unit>', lk['edit']))
        else: print('linked file of the edit not kept: %s' % (lk['error'] or 'no product'))
    exbad = _edit_exec_say(EX) if EX is not None else None         # (--exec: what keeps the apply back - functions that differ in the edit only, or the runs that could not be made)
    fn = resolve(t, a.func) if a.func else '(manual)'
    lw, lb, lj = search.lint_gate(b, v)
    def log(res):
        db().execute('insert into attempts(target,func,pattern,src_hash,cu_before,cu_after,result,at,lint) values(?,?,?,?,?,?,?,?,?)',
                     (t, fn, 'manual:' + (a.note or os.path.basename(a.patch)), '', b['match'], v['match'], res, core.now(), lj)); db().commit()
    if strict:
        g = guards.strict(t, F0, dict(F0, **mods), b, v)
        G.update(match_decreased=v['match'] < b['match'], lint_state=g['state'], lint_worse=[[core.base_name(f_), [list(k) for k in ks]] for f_, ks in (lw or [])],
                 illusory=g['illusory'], call_added=g['call_added'], new_match=g['new_match'], edited=g['edited'], scope_change=g['scope_change'], layout_away=list(LY['held']) if away else [], dies_away=list(PL['held_all']) if daway else [], attrs_away=list(PL['attrs_held']) if daway else [])
    if v['match'] < b['match'] and not a.force: print('not applied (the match count drops)'); log('manual-rejected'); return R_(False, 'match-decreased')
    if a.dry_run:
        if away: print('link layout: %s move%s away from the original (a real apply would be rejected without --force)%s' % (', '.join(LY['held']), 's' if len(LY['held']) == 1 else '', ' - by section: %s' % LY['by_section'] if LY.get('by_section') else ''))
        elif LY.get('explained'): print('link layout: %s end%s further from the original only by parts the edit does not alter (a real apply would not be rejected for it)' % (', '.join(LY['explained']), 's' if len(LY['explained']) == 1 else ''))
        if daway: print('debug info: %s (a real apply would be rejected without --force)' % dwhat)
        if lw:
            from . import audit
            print('semantic check: %d function(s) do not match and move away from the original semantically (a real apply would be rejected)' % len(lw))
            for f_, ks in lw[:8]: print('  %-44s %s' % (core.base_name(f_)[:44], audit.fmt_keys(ks)))
        elif lw is not None: print('semantic check: no function moved away from the original')
        if strict: print('strict checks: semantic state %s, illusory %s, calls added to unverified functions: %s' % ('available' if G['lint_state'] else 'UNAVAILABLE (would be rejected)', 'YES (would be rejected)' if G['illusory'] else 'no', ', '.join(G['call_added']) + ' (would be rejected)' if G['call_added'] else '-'))
        if exbad: print('exec: %s (a real apply would be rejected without --force)' % exbad)
        print('dry-run: not applied'); return dict(R_(False, 'dry-run'), lint_worse=len(lw) if lw else 0, layout_away=list(LY['held']) if away else [], dies_away=list(PL['held_all']) if daway else [], attrs_away=list(PL['attrs_held']) if daway else [], exec_bad=exbad or '')
    if strict and not G['lint_state']:
        print('not applied (--strict): the semantic state is unavailable (%s), so the edit cannot be checked' % lj[:120]); log('manual-rejected:no-lint'); return R_(False, 'lint-unavailable')
    if not _lint_ok(t, fn, 'manual:' + (a.note or os.path.basename(a.patch)), b, v, lw, lb, lj, a.force): return R_(False, 'lint-rejected')
    if away:
        if not a.force:
            print('not applied: the link layout moves away from the original (%s) - the functions may look closer, the linked file is further from the original in what the edit alters (the lines `link parts` above). Use --force when the original backs the change' % LY['text'])
            if LY.get('by_section'): print('  by section: %s' % LY['by_section'])
            log('manual-rejected:layout'); return R_(False, 'layout-regressed')
        print('  --force: applied although the link layout moves away from the original (recorded in attempts as layout-forced)')
    if daway:
        if not a.force:
            print('not applied: %s - the functions, the line rows and the sizes may be as before or better, the linked file is further from the original in its debug-information entries (the lines `debug info` above; `recoder dies` shows the units side by side and names the attributes). Use --force when the original backs the change' % dwhat)
            log('manual-rejected:dies'); return R_(False, 'dies-regressed', dies_away=list(PL['held_all']), attrs_away=list(PL['attrs_held']))
        print('  --force: applied although %s (recorded in attempts as dies-forced)' % dwhat)
    if exbad:                                                      # (--exec was asked for: a difference the edit brings, or runs that could not be made, keep it back)
        if not a.force:
            print('not applied: %s. Use --force when the original backs the change' % exbad)
            log('manual-rejected:exec'); return R_(False, 'exec-differs' if (EX.get('new') and not EX.get('error')) else 'exec-unavailable')
        print('  --force: applied although %s (recorded in attempts as exec-forced)' % exbad)
    if strict and G['illusory']:
        print('not applied (--strict): illusory gain - the match count rises (%d -> %d) but no edited function newly matches (newly matching: %s; edited: %s)' % (
            b['match'], v['match'], ', '.join(G['new_match']) or '-', ', '.join(G['edited']) or '-')); log('manual-rejected:illusory'); return R_(False, 'illusory')
    if strict and G['call_added']:
        print('not applied (--strict): function calls were added (%s) to code that does not match the original - behaviour may change (risky); a person checks it and applies without --strict' % ', '.join(G['call_added']))
        log('manual-rejected:call-added'); return R_(False, 'call-added')
    bak = search.backup(t); print('backup', bak)
    for f, s_ in mods.items(): open(core.srcroot(t) + '/' + f, 'w').write(s_)
    for f, s_ in bmods.items():                                    # (the build files: written in place - the mode of the file stays)
        with open(core.tdir(t) + '/' + f, 'w', errors='surrogateescape', newline='') as fh: fh.write(s_)
    r = search.fullbuild(t, core.tdir(t))
    if 'error' in r or r['match'] < b['match']:
        _revert(t, bak, mods)
        for f in bmods: shutil.copyfile(bak + '/' + f, core.tdir(t) + '/' + f)
        print('reverted', r.get('error', r.get('match'))); log('manual-reverted')
        return R_(False, 'reverted', backup=bak, rebuilt=dict(error=r['error'][-400:]) if 'error' in r else S_(r))
    log('manual' + (':lint-forced' if lw else '') + (':layout-forced' if away else '') + (':dies-forced' if daway else '') + (':exec-forced' if exbad else '')); print('applied: total match %d->%d, line %d->%d, num %d->%d, size %d' % (b['match'], r['match'], b['line'], r['line'], b['numgap'], r['numgap'], r['size']))
    if 'layout' in r and 'layout' in b:
        try: print(_layout_line(t, b, r, 'after the apply'))
        except Exception: pass
    return R_(True, 'applied', r, backup=bak)

def p_rescore(a):
    """Score one recorded variant again with the current rule (illusory-match detection); cached, nothing is applied."""
    from . import search
    t = a.target; fn = resolve(t, a.func); F0 = search.read_src(t); base = core.base_dir(t)
    F = search.combine(t, F0, fn, a.variant.split('+'))
    if F is None: print('could not regenerate the variant'); return
    cu = db().execute('select cu from functions where target=? and func=?', (t, fn)).fetchone()[0]
    b = search.evaluate((t, cu, {}, (fn,), '', base))[1]
    h, r = search.evaluate((t, cu, search.diff_files(F0, F), (fn,), '', base))
    c, dr, nm, tc = search.judge(t, F0, F, b, r, fn)
    print('%s CU %s->%s diff %s->%s  verdict %s\n  newly matching functions: %s\n  of those, edited by the variant: %s' % (
        a.variant[:50], b['match'], r.get('match'), search.key(b, fn)[1], dr, c, ','.join(core.base_name(k) for k in nm) or '-', ','.join(core.base_name(k) for k in tc) or '-'))
    return dict(variant=a.variant, judge=c, cu_before=b['match'], cu_after=r.get('match'), diff_after=dr, newmatch=nm, touched=tc)

def p_status(a):
    """Full build of every report unit (in copies) -> record SHA and grades per CU; warn when worse than the previous record."""
    from . import status, report
    if not a.all and not a.targets:
        rows = status.show_last()
        print(status.table(rows, a.v) if rows else 'no record - create the baseline with `recoder status --all`')
        return dict(rows=[dict(key=k, label=l, done=d, built=c['built'], sha_ok=c['sha_ok'], total=c['total'], prev=None) for k, l, d, c, p_, n_ in rows], recorded=True, no_build=True,
                    sha_ok=sum(1 for r in rows if r[3]['sha_ok']), n=len(rows), warns=[])
    rows, warns = status.run_all(a.targets or None, J=a.j, do_build=not a.no_build, record=not a.no_record)
    if not a.no_record:                               # refresh the provenance labels (prov) with the grades just computed
        try:
            fresh = [r for r in rows if not r[3].get('stale')]     # (a copy that is not of the current sources says nothing about them: its grades are not taken)
            from . import prov; prov.update([r[0] for r in fresh], {r[0]: r[3]['funcs'] for r in fresh if r[3].get('funcs')})
        except Exception as e: print('provenance update failed: %r' % (e,))
    print(status.table(rows, a.v))
    if a.v:
        for key, label, done, cur, prev, note in rows:
            for cu, fn, g, why in cur.get('bad', []): print('  %-20s %-14s %-48s %-7s %s' % (label, cu, fn[:48], g, why if g == 'align' else why[:220]))      # (the cause of an align grade is shown whole: where the shift is taken up, what it comes from)
        sl = status.scope_lines(rows)
        if sl: print('debug scopes that differ from the original (inlined call sites, lexical blocks, declaration lines, extents):'); print('\n'.join(sl))
        ll = status.link_lines(rows)
        if ll and report.brief(): print('linked files against the original (recoder help status / README: what the figures are):'); print('\n'.join(ll))
        elif ll:
            print('linked files against the original - sha256; layout: size of .text, filesz / memsz of the LOAD segments and the file offset of the later ones, size of the file (`=` behind a figure: the original\'s); '
                  'order: functions that stand at another place among the others (with the CU that defines each; stubs of the linker - `__f_from_thumb`, veneers - are counted apart: no source moves them); num: numbered symbols / function order per CU as `apply-patch` counts them (the column renum above is another thing: clone numbers); '
                  'line: functions whose code matches and whose line table differs row by row, as `apply-patch` counts them, with the rows that differ; names: numbered local symbols (`CSWTCH.N`, static locals, clones) whose name is not the original\'s; '
                  'dies: entries directly below the compilation units of .debug_info that stand at another place - the abstract instances of inlined functions come in the order the compiler first inlines them (`recoder dies <unit>` shows them side by side) -, attrs: attributes of the entries the two files pair that are not the original\'s (DW_AT_inline, a type, a declaration line; without what follows from the code); unwind: .ARM.exidx / .ARM.extab entry by entry:')
            print('\n'.join(ll))
    wl = status.why_lines(rows) if not a.v else []                 # (without -v: one line per unit whose functions (nearly) all match while the linked file is not the original - where its bytes differ; -v has every section above)
    if wl: print('why the sha256 differs (bytes of the linked file against the original; `status -v` has every section, the strings that moved and the stubs):'); print('\n'.join(wl))
    ok = sum(1 for r in rows if r[3]['sha_ok'])
    print('SHA identical %d / %d' % (ok, len(rows)))
    res = dict(rows=[dict(key=k, label=l, done=d, built=c['built'], sha_ok=c['sha_ok'], total=c['total'], unver=c.get('unver'), prev=(p_ or {}).get('total') if p_ else None, note=n_,
                          link=c.get('link'), num=c.get('num'), line=c.get('line'), stale=c.get('stale'), why=status.why_lines([(k, l, d, c, p_, n_)], few=1 << 30),
                          scopes=[dict(cu=cu, func=fn, grade=g, brief=b_, detail=det[:8]) for cu, fn, g, b_, det in (c.get('scopes') or {}).get('bad', ())]) for k, l, d, c, p_, n_ in rows],
               sha_ok=ok, n=len(rows), warns=[list(w) for w in warns], unver=sum(r[3].get('unver') or 0 for r in rows), no_build=bool(a.no_build))
    hard = [w for w in warns if not status.soft(w[1])]; lenient = bool(getattr(a, 'lenient', False)) or os.environ.get('RECODER_STATUS_LENIENT', '') not in ('', '0')
    res['failures'] = len(hard); res['soft'] = len(warns) - len(hard)      # (failures: a build, a SHA, the grades of functions or the debug information got worse; soft: only a size of the linked file further, or a stale copy)
    if warns:
        print('%d warning(s) (worse than the previous record, or not as expected):' % len(warns))
        for l, w in warns: print('  ! %-22s %s' % (l, w))
        if lenient and not hard: print('exit code 0 (--lenient): none of them is a regression of a build, a SHA, a function or the debug information - only a size of the linked file is further from the original than in the previous record'); return res
        res['_exit'] = 2; return res
    print('no warnings'); return res

def _cmp_row(x, cu=None, full=False):
    d = dict(name=x['name'], grade='foreign' if x.get('foreign') else ('renum' if x.get('renum') else x['grade']), osize=x.get('osize'), rsize=x.get('rsize'),
             why=x.get('note') or (('@+0x%x %s' % (x['at'], x['why'])) if x.get('at') is not None else ''))
    if cu is not None: d['cu'] = cu
    for k in ('pads', 'shift', 'shift_after'):                 # (grade align: where the function takes up the shift of the code in front of it)
        if x.get(k) is not None: d[k] = x[k]
    if 'diff' in x:                                            # (-d: diff line count, branch targets that differ, literal loads in another pool slot - fcmp.body_diff)
        d.update(d=x['diff'], bt=x.get('bt', 0), pool=x.get('pool'), bt_swap=bool(x.get('bt_swap')), layout=x.get('layout') or '', bt_sites=x.get('bt_sites') or [])
    if x.get('scopes'):                                        # (the scope tree of the debug information differs: inlined call sites, lexical blocks, declaration lines, extents - scopes.diff)
        from . import scopes
        sc = x['scopes']; d['scopes'] = dict(calls=sc['calls'], blocks=sc['blocks'], decls=sc['decls'], extents=sc['extents'], kinds=sc['kinds'], detail=scopes.lines(sc) if full else scopes.lines(sc)[:24])
        if sc.get('bysite'): d['scopes']['bysite'] = {k: sc['bysite'][k] for k in ('sites', 'paired', 'line', 'moved', 'only')}      # (the same bytes: the call sites paired by where their code begins)
    if full and x.get('sites'): d['sites'] = x['sites']        # (--sites: the whole table of the entries - scopes.sites)
    if x.get('frame'): d['frame'] = x['frame']                 # (--frames: the stack frame against the original's - frames.compare)
    if x.get('cases'):                                         # (--cases: the jump tables - switches.compare_tables)
        from . import switches
        d['cases'] = x['cases']; d['cases_flags'] = switches.flags(x['cases'])
    return d

def _cases_total(found):
    """--cases: the jump tables over the objects compared -> dict(tables, functions, and per flag the functions that have it)."""
    from . import switches
    out = dict(tables=sum(len(T) for T in found.values()), functions=len(found))
    for k in switches.FLAGS: out[k.replace(' ', '_')] = sorted(f for f, T in found.items() if any(k in d['flags'] for d in T))
    return out

def _cmp_shown(a, x):
    """Is a function of a comparison among the rows of the result (-q leaves out the ones that match and whose debug scopes agree)?"""
    if not a.q or x['grade'] != 'match' or x.get('renum') or bool(x.get('scopes')): return True
    if x.get('cases'):
        from . import switches
        return bool(switches.flags(x['cases'], False))
    return False

def _cmp_tables(a, names):
    """--sites: which functions get the whole table of their entries - the ones that differ, or every one asked for by name."""
    return ('all' if names else True) if a.sites else False

def _cmp_unit(name, cus):
    """The first argument of `recoder cmp` as a build unit -> (unit name, CUs to look at) or (None, None): the name of a unit, its
    label or the file name of its original (`<unit>.lib`), or the name of a CU (`<CU>` / `<CU>.o`) that one unit alone has.
    A CU that several units have, or a name that is close to a unit, ends with a message that says what to write."""
    from . import status
    if name in status.BYNAME: return name, cus
    low = name.lower(); hit = [u['name'] for u in status.TARGETS if low in {u['name'].lower(), str(u.get('label', '')).lower()} | {os.path.basename(o).lower() for o, p in u['prod']}]
    if len(hit) == 1: return hit[0], cus
    if len(hit) > 1: raise SystemExit('cmp: %s names several build units (%s): write the unit - recoder cmp <unit> [function...]' % (name, ', '.join(hit)))
    if os.sep in name or os.path.exists(name) or name in core.TARGETS: return None, None
    cu = name[:-2] if name.endswith('.o') else name
    own = [u['name'] for u in status.TARGETS if cu in _unit_cus(u)]
    if len(own) == 1: return own[0], list(cus or []) + [cu]
    if own: raise SystemExit('cmp: %s is a CU of the build units %s - say which one: recoder cmp <unit> --cu %s [function...]' % (cu, ', '.join(own), cu))
    import difflib
    near = difflib.get_close_matches(name, list(status.BYNAME), 4, 0.6)
    raise SystemExit('cmp: %s is no build unit, no CU of one and no file. Forms: recoder cmp <unit> [--cu <CU>] [function...]  (the .o files of the status build copy;'
                     ' e.g. recoder cmp %s -q)   or   recoder cmp <target | original ELF> <file.o> [function...].%s' % (
                         name, (near or list(status.BYNAME))[0] if status.BYNAME else '<unit>', ' Units: %s' % ', '.join(near or list(status.BYNAME)[:12]) + (' ...' if not near and len(status.BYNAME) > 12 else '') if status.BYNAME else ''))

def _unit_cus(u):
    """The CU names of a build unit: those of the target of the same name, and the objects its status build copy holds."""
    from . import status
    out = set(core.TARGETS.get(u['name'], {}).get('cus', ()))
    try: out |= {os.path.basename(o)[:-2] for o in status.objs_of(u)}
    except OSError: pass
    return out

_CLONE_SFX = re.compile(r'(?:\.(?:constprop|part|isra|cold|lto_priv)(?:\.\d+)?)+$')

def _src_forms(s):
    """The names a function symbol can be asked for by, as the source has them: `f` for `_Z1fi`, `Class::method` or `method`
    for a member - and for a clone of the compiler (`_Z1fi.part.14`, `f.constprop.3`, `f.isra.5.cold.7`) also the name with its
    clone suffix, with and without the numbers: `f.part.14`, `f.part` (the clone itself; plain `f` stands for the function
    and its clones alike)."""
    from . import srctext
    m = _CLONE_SFX.search(s); sfx = m.group(0) if m else ''; b = s[:m.start()] if m else s
    forms = {core.base_name(b), '::'.join(srctext.cxx_parts(b) or ()), (srctext.cxx_parts(b) or [''])[-1]} - {''}
    if sfx: forms |= {f + x for f in list(forms) + [b] for x in (sfx, re.sub(r'\.\d+', '', sfx))}
    return forms

def _cmp_names(t, syms, names):
    """The names asked for -> the function symbols they stand for among syms: the symbol itself (clone numbers aside), or its name in
    the source - `f` for `_Z1fi`, `Class::method` or `method` for a member; a clone by the source name with its suffix
    (`f.part.14` / `f.part` for `_Z1fi.part.14`) - when the symbol itself is not there."""
    from . import fcmp
    out = []
    for n in names:
        if any(s == n or fcmp.nclone(s) == n for s in syms): out.append(n); continue
        out += [s for s in syms if n in _src_forms(s)] or [n]
    return out

def p_cmp(a):
    """The comparer (fcmp): original (target name or ELF path) against a .o - or, for a configured build unit and no .o, against every .o of
    its status build copy (rebuilt only when the copy is stale): `recoder cmp <unit> [--cu <CU>] [function...]`. The unit is given by
    its name, its label or the file name of its original; a CU name that one unit alone has stands for that unit and CU. A function
    is given by its symbol or by its name in the source."""
    from . import fcmp, scopes, switches, frames
    cfg = config.get(required=False); calls = a.d or a.calls or a.sites; found = {}
    def cases(orig, o, r, t, named):
        """--cases: the jump tables of the functions compared (the rows of every table when functions were named)."""
        if not a.cases: return False
        try: found.update(switches.attach(orig, o, r, t=t if (cfg is not None and t in core.TARGETS) else None, cache=cfg is not None))
        except Exception as ex: print('cases: the jump tables of %s could not be compared (%s)' % (os.path.basename(o), repr(ex)[:160]), file=sys.stderr)
        return 'all' if named else True
    if cfg is not None and (a.obj is None or not os.path.isfile(a.obj)):
        from . import status, lint
        unit, cus = _cmp_unit(a.orig, a.cu) if not os.path.isfile(a.orig) else (None, None)
        if unit is not None:
            asked = ([a.obj] if a.obj else []) + list(a.funcs)
            orig, objs, t = lint.target_objs(unit, build=True if a.build else None)
            if not objs: print('%s: no .o files in the build copy (build failed, or the unit has no objs)' % unit); return dict(count={}, funcs=[], _orig=orig, _exit=1)
            for n in [n for n in asked if n.endswith('.o')]:              # `<unit> <CU>.o`: an object of the unit by its name; any other .o would be a file, and is not there
                if n[:-2] not in [os.path.basename(o)[:-2] for o in objs]: raise SystemExit('cmp: no file %s, and the build copy of %s has no CU %s (CUs: %s)' % (n, unit, n[:-2], ' '.join(os.path.basename(o)[:-2] for o in objs)))
                cus = list(cus or []) + [n[:-2]]; asked.remove(n)
            if cus:
                have = [os.path.basename(o)[:-2] for o in objs]; bad = [c for c in cus if (c[:-2] if c.endswith('.o') else c) not in have]
                if bad: raise SystemExit('cmp: no CU %s in the build copy of %s (CUs: %s)' % (', '.join(bad), unit, ' '.join(have)))
                objs = [o for o in objs if os.path.basename(o)[:-2] in {c[:-2] if c.endswith('.o') else c for c in cus}]
            cnt = {g: 0 for g in fcmp.GRADES}; rows = []; unver = 0; seen = set(); O = fcmp.load(orig); sct = None; scn = 0
            names = _cmp_names(unit, sorted({n for o in objs for n, _ in fcmp.load(o).func_syms()} | set(O.funcs)), asked) if asked else []
            for o in objs:
                r = fcmp.compare_obj(orig, o, names or None, diff=a.d); cu = os.path.basename(o)[:-2]
                if names and not r['funcs']: continue
                if status.BYNAME[unit].get('scopes', True) and scopes.attach(orig, o, r, tables=_cmp_tables(a, names)) is not None: sct = scopes.add(sct, r['scopes']['total']); scn += r['scopes']['paired']
                cs = cases(orig, o, r, unit, bool(names))
                if a.frames: frames.attach(orig, o, r)
                print('== %s' % cu); print(fcmp.fmt(r, v=a.v, only_bad=a.q, calls=calls, sites=a.sites, cases=cs, frames=a.frames))
                for k in cnt: cnt[k] += r['count'][k]
                unver += r['unver']; seen |= {fcmp.nclone(x['name']) for x in r['funcs']}
                rows += [_cmp_row(x, cu, full=a.sites) for x in r['funcs'] if _cmp_shown(a, x)]
            for n in names:                                   # asked for by name but in no .o: missing when the original has it
                if fcmp.nclone(n) in seen: continue
                have = bool(O.funcs.get(n) or O.nfuncs.get(fcmp.nclone(n)))
                print('%-56s %s' % (n, '(not in the rebuild)' if have else '(not in the original either)'))
                if have: cnt['missing'] += 1; rows.append(dict(name=n, grade='missing', osize=max((O.syms[i][3] for i in (O.funcs.get(n) or O.nfuncs.get(fcmp.nclone(n)))), default=None), rsize=None, why='not in the rebuild', cu=None))
                else: rows.append(dict(name=n, grade=None, osize=None, rsize=None, why='no such function in the original or the rebuild', cu=None))
            if sct is not None and len(objs) > 1: print('== %s: %s' % (unit, scopes.summary(sct, scn)))
            if a.cases: print(switches.summary(found))
            out = dict(count=cnt, unver=unver, _orig=orig, _obj=None, unit=unit, objects=[os.path.basename(o) for o in objs], funcs=rows, scopes=dict(total=sct, paired=scn) if sct is not None else None)
            if a.cases: out['cases'] = _cases_total(found)
            return out
    if a.obj is None: raise SystemExit('usage: recoder cmp <original ELF|target> <file.o> [function...]   or   recoder cmp <build unit> [--cu <CU>] [function...]')
    if a.cu: raise SystemExit('cmp: --cu belongs to the unit form (recoder cmp <build unit> --cu <CU> [function...]); with a .o the object is the CU')
    if not os.path.isfile(a.obj): raise SystemExit('cmp: no file %s - the second argument is the rebuilt .o (recoder cmp <target | original ELF> <file.o> [function...]); the .o files of a build unit are compared with recoder cmp <unit> [--cu <CU>] [function...]' % a.obj)
    orig = core.orig(a.orig) if (cfg is not None and a.orig in core.TARGETS) else a.orig
    names = _cmp_names(None, sorted({n for n, _ in fcmp.load(a.obj).func_syms()} | set(fcmp.load(orig).funcs)), a.funcs) if a.funcs else None      # (a name of the source stands for its symbol here too)
    r = fcmp.compare_obj(orig, a.obj, names, diff=a.d)
    scopes.attach(orig, a.obj, r, cache=cfg is not None, tables=_cmp_tables(a, a.funcs))
    cs = cases(orig, a.obj, r, a.orig, bool(a.funcs))
    if a.frames: frames.attach(orig, a.obj, r)
    print(fcmp.fmt(r, v=a.v, only_bad=a.q, calls=calls, sites=a.sites, cases=cs, frames=a.frames))
    if a.cases: print(switches.summary(found))
    out = dict(count=r['count'], unver=r['unver'], _orig=orig, _obj=a.obj, funcs=[_cmp_row(x, full=a.sites) for x in r['funcs'] if _cmp_shown(a, x)], scopes=r.get('scopes'))
    if a.cases: out['cases'] = _cases_total(found)
    return out

def _why_lines(elf, ds=(), main=(), cached=None, tidy=False):
    """Line rows of a file for `recoder why` -> a function (name, address, size) -> why.Lines | None; None when the file has none.
    For a relocatable object the rows are those of its temporary link (tools.linetable), found by the name of the function.
    tidy: a temporary link this call made next to the object is removed again (an object given by its path: not a build copy)."""
    from . import why
    from .tools import linetable as lt
    cfg = config.get(required=False)
    if cfg is not None: lt.LD, lt.READELF, lt.NM = cfg.ld, cfg.readelf, cfg.nm      # (the tools of the configuration, also when the files are given by path and no target is loaded: else the temporary link looks for a linker of the default name and says it is not there)
    made = elf[:-2] + ('.ltd.elf' if ds else '.lt.elf') if (tidy and elf.endswith('.o')) else None
    had = made is None or os.path.exists(made)
    try:
        R, F = cached if cached is not None else (sorted(lt.rows(elf, ds), key=lambda r: r[0]), lt.funcs(elf, ds) if elf.endswith('.o') else None)
    except Exception: return None
    finally:
        if not had and os.path.exists(made): os.unlink(made)
    if not R: return None
    K = [r[0] for r in R]
    def get(name, addr, size):
        if F is not None:
            if name not in F: return None
            addr = F[name][0] & ~1
        return why.Lines(R, K, addr, size, main)
    return get

def p_why(a):
    """What kind of difference keeps a function from matching (why.py): the functions of a build unit that differ (all of them, or
    the named ones), or `<original ELF> <file.o> [function...]`. Read only: the .o files of the status build copy are compared."""
    from . import fcmp, why
    if not why.HAVE: raise SystemExit('why: capstone is not installed (pip install capstone)')
    cfg = config.get(required=False); H = why.load_hints(); rows = []; S = None; unit = None; orig = None; allrows = []; SC = None
    funcs = list(a.funcs)
    if cfg is not None and not os.path.isfile(a.target):
        from . import status, lint
        unit, cus = _cmp_unit(a.target, a.cu)
        if unit is None: raise SystemExit('why: %s is no build unit (recoder why <unit> [function...] | recoder why <original ELF> <file.o> [function...])' % a.target)
        given = [f for f in funcs if os.path.isfile(f) and (f.endswith('.o') or os.sep in f)]          # `why <unit> <file.o> [function...]`: an object of one's own (a variant kept with --keep) against the original of the unit
        if given:
            if len(given) > 1 or funcs[0] != given[0]: raise SystemExit('why: one object file, behind the unit: recoder why %s <file.o> [function...]' % a.target)
            return _why_file(a, status.EB + '/' + status.BYNAME[unit]['prod'][0][0], given[0], funcs[1:], H, unit)
        orig, objs, t = lint.target_objs(unit, build=True if a.build else None)
        if not objs: print('%s: no .o files in the build copy (build failed, or the unit has no objs)' % unit); return dict(unit=unit, funcs=[], _exit=1)
        if cus:
            have = [os.path.basename(o)[:-2] for o in objs]; bad = [c for c in cus if (c[:-2] if c.endswith('.o') else c) not in have]
            if bad: raise SystemExit('why: no CU %s in the build copy of %s (CUs: %s)' % (', '.join(bad), unit, ' '.join(have)))
        O = fcmp.load(orig); tg = unit if unit in core.TARGETS else None
        names = _cmp_names(unit, sorted({n for o in objs for n, _ in fcmp.load(o).func_syms()} | set(O.funcs)), funcs) if funcs else []
        ol = None; ds = (); main = ()
        if tg is not None and core.feat(tg, 'lines'):
            ds = tuple(core.TARGETS[tg].get('line_defsym', ())); main = core._line_main(tg)
            try: ol = _why_lines(orig, ds, main, cached=(core._orig_lines(tg)[0], None))
            except Exception: ol = None
        elif tg is None and not a.no_lines: ol = _why_lines(orig)
        osz = {}; rsz = {}
        for o in objs:
            cu = os.path.basename(o)[:-2]; R = fcmp.load(o)
            for n, si in R.func_syms(): rsz[n] = R.syms[si][3]
            r0 = fcmp.compare_obj(orig, o)                         # (every function of the unit: the size balance needs them all)
            for x in r0['funcs']:
                if x.get('osize') is not None and x.get('oname') and not x.get('foreign'): osz[x['oname']] = x['osize']
                if x['grade'] in ('diff', 'align') and not x.get('foreign'): allrows.append(dict(name=x['name'], osize=x['osize'], rsize=x['rsize'], cu=cu))
            if cus and cu not in {c[:-2] if c.endswith('.o') else c for c in cus}: continue
            if names and not any(n in names or fcmp.nclone(n) in names for n, _ in R.func_syms()): continue
            rl = _why_lines(o, ds, main) if (ol is not None and not a.no_lines) else None
            for row in why.explain(orig, o, names or None, lines=ol, rlines=rl):
                row['cu'] = cu; rows.append(row)
            if names:                                              # (named functions: their scope trees too - a tree that differs is no row of its own)
                x = _why_scopes(orig, o, names, cu)
                if x is not None: SC = (SC or []) + x
        prod = status.root_of(t) + '/' + t['prod'][0][1] if t.get('prod') else None
        S = why.sizes(allrows, orig, prod, osz, rsz)
        for n in names:
            if not any(r['name'] == n or fcmp.nclone(r['name']) == n for r in rows): rows.append(dict(name=n, kind=None, note='no such function in the objects of %s' % unit))
    else:
        if not funcs and not os.path.isfile(a.target): raise SystemExit('why: no file %s' % a.target)
        if not funcs or not os.path.isfile(funcs[0]): raise SystemExit('usage: recoder why <build unit> [function...]   or   recoder why <build unit | original ELF> <file.o> [function...]')
        return _why_file(a, a.target, funcs[0], funcs[1:], H, None)
    return _why_say(a, rows, funcs, H, S, unit, orig, scopes=SC)

def _why_scopes(orig, obj, names=None, cu=None):
    """`recoder why`: the scope trees of the debug information of one object against the original (scopes.compare) for the
    named functions (None: all) - whether their code matches or not; a function whose bytes are the original's and whose
    inlined call sites carry another call line is no row of `why`, and the linked file differs by it all the same.
    -> [dict(cu, func, grade, brief, detail[lines])] for the functions whose tree differs; None when a file has no debug
    information for functions (or it cannot be read)."""
    from . import fcmp, scopes
    try: sc = scopes.compare(orig, obj)
    except Exception: return None
    if sc is None: return None
    want = None if not names else set(names)
    return [dict(cu=cu, func=f, grade=d['grade'], brief=scopes.brief(d), detail=scopes.lines(d, head=False)) for f, d in sorted(sc['funcs'].items())
            if want is None or f in want or fcmp.nclone(f) in want]

def _why_scopes_say(sc, show=6):
    """The lines of _why_scopes below the rows of `recoder why`."""
    if not sc: return
    print('debug scopes that differ from the original (inlined call sites with their call lines, lexical blocks, declaration lines, extents - whatever the code says):')
    for x in sc:
        print('  %-14s %-48s %-7s %s' % (x['cu'] or '', x['func'][:48], x['grade'], x['brief']))
        for l in x['detail'][:show]: print('      ' + l)
        if len(x['detail']) > show: print('      ... %d more line(s): recoder cmp <unit> %s --calls' % (len(x['detail']) - show, core.base_name(x['func'])))

def _why_file(a, orig, obj, funcs, H, unit):
    """`recoder why <original ELF | build unit> <file.o> [function...]`: one object against the original (of the unit) - the
    object is the one named, not the build copy of the unit."""
    from . import fcmp, why
    tg = unit if (unit is not None and unit in core.TARGETS) else None; ds = (); main = (); ol = None
    names = _cmp_names(unit, sorted({n for n, _ in fcmp.load(obj).func_syms()} | set(fcmp.load(orig).funcs)), funcs) if funcs else None
    if not a.no_lines:
        if tg is not None and core.feat(tg, 'lines'):
            ds = tuple(core.TARGETS[tg].get('line_defsym', ())); main = core._line_main(tg)
            try: ol = _why_lines(orig, ds, main, cached=(core._orig_lines(tg)[0], None))
            except Exception: ol = None
        elif tg is None: ol = _why_lines(orig)
    rl = None if (a.no_lines or ol is None) else (_why_lines(obj, ds, main) if tg is not None else _why_lines(obj, tidy=True))
    rows = why.explain(orig, obj, names, lines=ol, rlines=rl)
    cu = os.path.basename(obj)[:-2] if obj.endswith('.o') else os.path.basename(obj)
    for r in rows: r['cu'] = cu
    for n in names or ():
        if not any(r['name'] == n or fcmp.nclone(r['name']) == n for r in rows): rows.append(dict(name=n, kind=None, note='no such function in %s' % os.path.basename(obj)))
    if unit is not None: print('(%s against the original of %s: %s)' % (obj, unit, os.path.basename(orig)))
    return _why_say(a, rows, funcs, H, None, unit, orig, scopes=_why_scopes(orig, obj, names, cu))

def _why_say(a, rows, funcs, H, S, unit, orig, scopes=None):
    """The rows of `recoder why` as text, and the result of the command. scopes: _why_scopes of the objects looked at - said
    below the rows (result: scopes[]; null where there is no debug information to compare)."""
    from . import why
    one = bool(funcs) and not a.all
    shown = [r for r in rows if r.get('kind') != 'match' or one]
    if one or a.v:
        for r in shown:
            for l in why.fmt(r, H, v=a.v, nhints=a.hints, S=S): print(l)
            print()
    if not one:
        for l in why.table(shown, H, hints=not a.no_hints): print(l)
        by = {}
        for r in shown: by.setdefault(r.get('kind') or 'unclassified', []).append(r['name'])
        print('%s: %d function(s) differ - %s' % (unit or os.path.basename(orig), len(shown), ', '.join('%s %d' % (k, len(by[k])) for k in list(why.KINDS) + ['unclassified'] if k in by)))
        if S is not None:
            print('sizes: the functions of the rebuild are %+d B in sum against the original; larger: %s; smaller: %s' % (S['net'], ', '.join('%s %+d' % (n, v) for n, v in S['larger'][:8]) or '-', ', '.join('%s %+d' % (n, v) for n, v in S['smaller'][:8]) or '-'))
            if S.get('room'): print('link:  ' + why.room_text(S))
    _why_scopes_say(scopes)
    kinds = {}
    for r in shown: kinds.setdefault(r.get('kind') or 'unclassified', []).append(r['name'])
    return dict(unit=unit, _orig=orig, funcs=shown, kinds=kinds, sizes=S, scopes=scopes, hints={k: [dict(ref=h['ref'], text=h['text'], when=h['when']) for h in v['hints']] for k, v in H.items()},
                _exit=1 if (one and any(r.get('kind') is None for r in shown)) else 0)

def p_isolate(a):
    """One function compiled and compared by itself (isolate.py): is it the function of the full build when the other bodies are
    taken out, can a probability be given to marked branches only, and - with --grid - at which probability of which branch it
    matches. Several functions / --all: one line each (how many are isolable). Nothing is written to the sources."""
    from . import isolate as IS
    t = a.target
    if t not in core.TARGETS: raise SystemExit('no target %s (targets: %s)' % (t, ' '.join(core.TARGETS)))
    probs = None
    if a.probs: probs = [int(x) for x in a.probs.split(',') if x]
    elif a.step: probs = list(range(max(1, a.step if a.step > 1 else 1), 100, a.step))
    funcs = list(a.funcs)
    if a.all:
        from . import fcmp, lint, status
        if t not in status.BYNAME: raise SystemExit('isolate --all: %s is no build unit (the functions that differ are read from the status build copy) - name the functions' % t)
        orig, objs, u = lint.target_objs(t, build=None)
        for o in objs:
            if a.cu and os.path.basename(o)[:-2] not in a.cu: continue
            for x in fcmp.compare_obj(orig, o)['funcs']:
                if x['grade'] == 'diff' and not x.get('foreign') and x['name'] not in funcs: funcs.append(x['name'])
    if not funcs: raise SystemExit('isolate: name a function (recoder isolate <target> <function> [--grid]), or --all for every function that differs')
    say = (lambda l: print(l, file=sys.stderr, flush=True)) if not a.no_progress else None
    if len(funcs) == 1 and not a.all:
        res = IS.run(t, funcs[0], J=a.j, grid=a.grid, probs=probs, only=[int(x) for x in a.branch.split(',')] if a.branch else None, pairs=a.pairs or False, level=a.level, keep=a.keep, max_pairs=a.max_pairs,
                     full=a.full or bool(a.step), inlined=a.inlined, fresh=a.fresh, progress=say, marker=a.marker, stay=not a.no_stay)
        for l in IS.table(res): print(l)
        res['_exit'] = 0 if res.get('isolated') else 6
        return res
    print('  %-44s %-14s %-9s %-8s %s' % ('function', 'CU', 'level', 'marked', 'why not / what failed'))
    rows = IS.survey(t, funcs, J=a.j, probs=probs, progress=say)
    if a.grid:
        for r in rows:
            if r.get('isolated') and ((r.get('marked') or {}).get('mode') in ('neutral', 'split', 'control') or (r.get('statement') or {}).get('kind')):
                g = IS.run(t, r['func'], J=a.j, grid=True, probs=probs, pairs=a.pairs or False, level=r.get('level'), max_pairs=a.max_pairs, full=a.full or bool(a.step), inlined=a.inlined, fresh=a.fresh, progress=say, marker=a.marker, stay=not a.no_stay)
                for l in IS.table(g): print(l)
                for k in ('branches', 'pairs', 'dist_now', 'now', 'summary', 'probs', 'coarse', 'allprobs', 'inlined', 'statement'):
                    if k in g: r[k] = g[k]
    n = len(rows); lv = {}; mk = {}
    for r in rows: lv[r.get('level') if r.get('isolated') else 'no'] = lv.get(r.get('level') if r.get('isolated') else 'no', 0) + 1; mk[(r.get('marked') or {}).get('mode') or '-'] = mk.get((r.get('marked') or {}).get('mode') or '-', 0) + 1
    print('%s: %d function(s) - level: %s - marked branches only: %s' % (t, n, ', '.join('%s %d' % (k, lv[k]) for k in list(IS.LEVELS) + ['no'] if k in lv), ', '.join('%s %d' % (k, mk[k]) for k in ('neutral', 'split', 'control', 'none', '-') if k in mk)))
    return dict(target=t, funcs=rows, levels=lv, marked=mk, _exit=0)

def p_lint(a):
    """Semantic comparison: strings, constants, calls, globals and log lines of functions whose bytes differ, against the original (lint.py)."""
    from . import lint
    g = a.g.upper(); status = None
    if config.get(required=False) is not None: from . import status
    if status is not None and a.target in status.BYNAME:
        names = [a.target]
    elif status is not None and a.target == 'all': names = [t['name'] for t in status.TARGETS if not t['done']]
    else:                                              # <original ELF> <.o> [function...]
        usage = 'usage: recoder lint <target|all> [function...]   or   recoder lint <original ELF> <.o> [function...]'
        if not a.funcs: print(usage); return
        known = sorted(status.BYNAME) if status is not None else []
        swapped = [f for f in a.funcs if f in known]
        for what, p in (('original', a.target), ('object', a.funcs[0])):          # two files are expected here: say which argument is none, and what was probably meant
            if os.path.isfile(p): continue
            hint = ''
            if swapped: hint = ' - %s is a target: the target comes first (`recoder lint %s %s`)' % (swapped[0], swapped[0], ' '.join([a.target] + [f for f in a.funcs if f != swapped[0]]))
            elif known and what == 'original': hint = ' - no target of that name either (targets: %s)' % ' '.join(known[:12]) + (' ...' if len(known) > 12 else '')
            raise SystemExit('lint: %r is no file (the %s of `lint <original ELF> <.o>`)%s\n%s' % (p, what, hint, usage))
        rows = lint.lint_obj(a.target, a.funcs[0], a.funcs[1:] or None, all_funcs=a.a)
        print(lint.fmt_target(os.path.basename(a.funcs[0]), [('', r) for r in rows], a.v, g))
        return dict(targets={os.path.basename(a.funcs[0]): lint.summary([('', r) for r in rows])}, findings=[dict(target='', cu='', func=r['name'], grade=r['grade'], top=lint.top_grade(r['diff'])) for r in rows])
    tot = []; fnd = []; src = []; srcok = []
    for n in names:
        rows = lint.lint_target(n, a.funcs or None, all_funcs=a.a, build=True if a.build else (False if a.no_build else None))
        if a.d:
            O = lint.fcmp.load(status.EB + '/' + status.BYNAME[n]['prod'][0][0])
            for cu, r in rows:
                o = [x for x in status.objs_of(status.BYNAME[n]) if os.path.basename(x)[:-2] == cu][0]; R = lint.fcmp.load(o)
                print('== %s %s\n original' % (cu, r['name'])); print(lint.dump(O, [i for i in O.funcs.get(r['oname'], ())][0]))
                print(' rebuilt'); print(lint.dump(R, [i for nm, i in R.func_syms() if nm == r['name']][0], O))
        print(lint.fmt_target(status.BYNAME[n]['label'], rows, a.v, g)); tot.append((n, lint.summary(rows)))
        if not a.funcs:
            for f_, x in _drift_all(n, judge=True):          # (a `#line` still in force at a pin: the line table says whether the compiler's count is the original's)
                if x.get('verdict') in ('intended', 'consistent'):
                    srcok.append(dict(_drift_json(f_, x), target=n, check='line-directive'))
                    if a.v: print('  source (as the original has it): ' + _drift_text(f_, x))
                else: print('  source: ' + _drift_text(f_, x)); src.append(dict(_drift_json(f_, x), target=n, check='line-directive'))
        fnd += [dict(target=n, cu=cu, func=r['name'], grade=r['grade'], top=lint.top_grade(r['diff'])) for cu, r in rows]
    if len(tot) > 1:
        print('\n%-18s %6s %4s %4s %4s %6s' % ('target', 'differ', 'A', 'B', 'C', 'clean'))
        for n, s_ in tot: print('%-18s %6d %4d %4d %4d %6d' % (n, s_['n'], s_['A'], s_['B'], s_['C'], s_['none']))
    return dict(targets=dict(tot), findings=fnd, source=src, source_ok=srcok)

def _drift_all(n, judge=False):
    """`#line` directives of the sources of build unit n that are still in force at a pin -> [(file, srctext.line_drift entry)]; nothing
    for a unit without editable sources of its own. judge: each entry with the verdict of the line table of the status build copy
    (_drift_verdict over _drift_sigs - computed only when there is an entry)."""
    if n not in core.TARGETS: return []
    try:
        from . import search
        F = search.read_src(n); out = [(f, x) for f, ds in sorted(_drift(n, F).items()) for x in ds]
    except Exception: return []
    if not judge or not out: return out
    try: cus = _drift_sigs(n)
    except Exception: cus = {}
    res = []
    for f, x in out:
        try: res.append((f, _drift_verdict(n, f, x, F[f], cus)))
        except Exception: res.append((f, x))
    return res

def p_audit(a):
    """Review of unverified applies: look at the backup chain and the apply records of attempts again with lint (sources are only read)."""
    from . import audit
    bad = [t for t in a.targets if t not in core.TARGETS]
    if bad: print('targets without a search adapter: %s (available: %s)' % (' '.join(bad), ' '.join(core.TARGETS))); return
    nw, nu, nk = audit.report(a.targets or None, J=a.j, verbose=a.v)
    return dict(worse=nw, unverified=nu, with_items=nk, targets=a.targets or audit.default_targets())

def p_prov(a):
    """Provenance: confirmed / bytes-only / unverified per function, with guess notes (prov.py)."""
    from . import prov, status
    names = a.targets or []
    if a.refresh or (names and any(not sum(prov.counts(k).values()) for k, _, t, _, _, _ in status.entries() if t['name'] in names or k in names)):
        prov.update(names or None, out=print if not names else None)
    if not names:
        tot = dict(confirmed=0, bytes=0, unverified=0)
        print('%-24s %6s %8s %7s' % ('target', 'confirmed', 'bytes-only', 'unverified'))
        for key, label, t, origf, prodrel, done in status.entries():
            c = prov.counts(key)
            for k in tot: tot[k] += c[k]
            print('%-24s %6d %8d %7d%s' % (label, c['confirmed'], c['bytes'], c['unverified'], '' if sum(c.values()) else '   (no record: recoder prov --refresh)'))
        print('%-24s %6d %8d %7d' % ('total', tot['confirmed'], tot['bytes'], tot['unverified']))
        return dict(counts={key: prov.counts(key) for key, _, _, _, _, _ in status.entries()}, total=tot)
    for n in names: print(prov.summary(n, a.v, a.limit))
    return dict(counts={key: prov.counts(key) for key, _, t, _, _, _ in status.entries() if key in names or t['name'] in names})

def p_selftest(a):
    from . import selftest
    rc = selftest.main(a.v, toolchain=not a.no_toolchain); return dict(failed=rc, _exit=rc)

def p_mcp(a): raise SystemExit('recoder mcp is handled by main()')

def p_probe(a):
    """Branch-probability diagnosis: sweep __builtin_expect + --param probabilities per branch in copies, then try natural source forms that give that probability (probe.py)."""
    from . import probe
    res = {}
    if not a.dump_only:
        res = probe.run(a.target, a.func, J=a.j, probs=[int(x) for x in a.probs.split(',')] if a.probs else None, depth=a.depth, natural=not a.no_natural,
                        only=[int(x) for x in a.branch.split(',')] if a.branch else None, top=a.top, combos=a.combos, quick=a.quick, bisect=a.bisect, verify=not a.no_verify)
    if a.dump or a.dump_only: res['dump'] = probe.dump(a.target, a.func, keep=a.keep)
    return res

def p_crossport(a):
    """Try a change that produced a match in one target on the same-named function of other targets (crossport.py). Applied only with --apply (the apply-patch path)."""
    import argparse; from . import crossport
    if getattr(a, 'no_lines', False) and getattr(a, 'only_lines', False): raise SystemExit('crossport: --no-lines and --only-lines exclude each other')
    res = crossport.run(a.sources or None, to=a.to.split(',') if a.to else None, funcs=a.func.split(',') if a.func else None, frm=a.frm, all_=a.all, J=a.j, maxc=a.max, limit=a.limit, any_state=getattr(a, 'any_state', False),
                        helpers=not getattr(a, 'no_helpers', False), check=not getattr(a, 'no_check', False), depth=getattr(a, 'depth', 3),
                        lines=not getattr(a, 'no_lines', False), code_stage=not getattr(a, 'only_lines', False), deps=not getattr(a, 'no_deps', False))
    res['applied'] = []
    if a.apply:
        for x in res['found']:
            if x['judge'] != 'better': print('  skipped (%s): %s %s' % (x['judge'], x['target'], x['name'])); continue
            if x.get('deps'): print('  skipped (replaces the definition of %s, which other functions use too - apply it by hand: %s): %s %s' % (', '.join(x['deps']), x['cmd'], x['target'], x['name'])); continue
            print('== applying: %s' % x['cmd'])
            r = p_apply_patch(argparse.Namespace(target=x['target'], patch=x.get('diff') or x['patch'], func=x['name'], note='crossport%s:%s' % ('-line' if x.get('kind') == 'line' else '', x['src']), dry_run=False, force=False))
            res['applied'].append(dict(target=x['target'], func=x['func'], result=r))
    return res

def p_exec(a):
    """Run functions of the original and of the rebuild in the same worlds and compare what a caller could observe (execcmp.py)."""
    from . import execcmp
    return execcmp.main(a)

def p_export(a):
    """Export a snapshot of per-target state, attempt history and patterns (snapshot.py)."""
    from . import snapshot
    path, s = snapshot.export(a.targets or None, a.o, attempts=not a.no_attempts)
    print('exported %s  (%d bytes, sha256 %s...)' % (path, s['bytes'], s['sha256'][:16]))
    print('  %d targets, %d patterns, rows: functions %d, attempts %d, status %d, probes %d' % (s['targets'], s['patterns'], s['rows']['functions'], s['rows']['attempts'], s['rows']['status'], s['rows']['probes']))
    return s

def p_import(a):
    """Import a snapshot (merge; --replace replaces the rows of those targets)."""
    from . import snapshot
    s = snapshot.import_(a.file, a.targets or None, replace=a.replace, dry=a.dry_run)
    print('%s %s (snapshot taken %s)' % ('dry-run:' if a.dry_run else 'imported', a.file, s['snapshot_at']))
    print('  added: ' + ' '.join('%s %d' % kv for kv in s['added'].items()) + '   already present: ' + ' '.join('%s %d' % kv for kv in s['skipped'].items()))
    return s

def p_contracts(a):
    """Generate the command list and I/O contract document (contracts.py) -> docs/commands.md."""
    from . import contracts
    ps = build_parser(); readme = a.file or contracts_doc()
    miss = contracts.missing(ps)
    if a.write: contracts.write(ps, readme); print('%s updated (%d commands)' % (os.path.basename(readme), len(contracts.commands(ps))))
    elif a.check:
        ok = contracts.in_sync(ps, readme) and not miss
        print('command reference: %s%s' % ('up to date' if ok else 'stale - run `recoder contracts --write`', (' / commands missing from the contract table: ' + ', '.join(miss)) if miss else ''))
        return dict(commands=len(contracts.commands(ps)), in_sync=ok, _exit=0 if ok else 1)
    else: print(contracts.markdown(ps))
    return dict(commands=len(contracts.commands(ps)), in_sync=contracts.in_sync(ps, readme) and not miss, missing=miss)

def contracts_doc():
    """The document that holds the generated command and contract reference (docs/commands.md of the repository)."""
    return os.path.dirname(HERE) + '/docs/commands.md'

def p_scrub_list(a):
    """Build a forbidden-word list from the symbol names, strings and DWARF names/paths of original binaries (scrub.py)."""
    from . import scrub
    extra = list(a.add or [])
    for f in a.add_file or []: extra += open(f, encoding='utf-8').read().split('\n')
    words, src = scrub.build_list(a.inputs, minlen=a.min, extra=extra, keep_common=a.keep_common, common=scrub.load_common(a.common) if a.common else None)
    out = a.o or '-'
    scrub.write_list(words, out)
    print('%d forbidden words (%s)%s' % (len(words), ' '.join('%s %d' % kv for kv in sorted(src.items())), '' if out == '-' else ' → ' + out), file=sys.stderr if out == '-' else sys.stdout)
    return dict(words=len(words), sources=src, file=None if out == '-' else out)

def p_scrub_check(a):
    """Forbidden-word check: do the texts of directories / files contain words of the list (scrub.py). The list is not part of the package - --words or [scrub] words of the configuration."""
    from . import scrub
    cfg = config.get(required=False)
    wl = a.words or (cfg.scrub_words if cfg is not None else None)
    if not wl: print('no forbidden-word list: --words <file> or [scrub] words in recoder.toml'); return dict(_exit=1)
    allow = list(a.allow or []) + (list(cfg.scrub.get('allow', [])) if cfg is not None else [])
    res = scrub.check(a.paths, wl, top=a.top, show=a.show, exclude=a.exclude or [], allow=allow, packaged_allow=not a.no_default_allow)
    print(scrub.fmt(res, a.top, a.show))
    return dict(files=res['files'], binaries=len(res['binaries']), not_looked_into=res['skipped'], hits=res['hits'], words=res['nwords'], by_file=res['by_file'][:200], allowed=[dict(word=w, hits=n, reason=why) for w, n, why in res['allowed']],
                _exit=3 if res['hits'] else 0)

def p_env(a):
    """Build-environment detection (env.py): detect <ELF...> | dockerfile <ELF|detect.json> | verify <target>."""
    from . import env
    if a.op == 'verify':
        config.get()
        rows = [env.verify(t, a.cu) for t in a.args]
        for r in rows: print(env.fmt_verify(r))
        bad = [r['target'] for r in rows if r.get('error') or not r.get('ok')]
        return dict(op='verify', results=rows, different=bad, _exit=4 if bad else 0)
    res = []
    for f in a.args:
        if a.op == 'dockerfile' and f.endswith('.json'):
            d = json.load(open(f)); d = d.get('result', d)
            res += d['files'] if 'files' in d else [d]
        else: res.append(env.detect(f, deep=not a.fast))
    if a.op == 'detect':
        for i, r in enumerate(res): print(('\n' if i else '') + env.fmt(r, wide=a.w))
        if a.o:
            with open(a.o, 'w') as f: json.dump(dict(files=res), f, ensure_ascii=False, indent=1, default=str)
            print('wrote %s' % a.o)
        return dict(op='detect', files=res)
    out = []
    for r in res:
        text, notes = env.dockerfile(r); out.append(dict(file=r['file'], dockerfile=text, notes=notes))
    if a.o:
        if len(out) != 1: raise SystemExit('env dockerfile -o needs exactly one input')
        with open(a.o, 'w') as f: f.write(out[0]['dockerfile'])
        print('wrote %s' % a.o)
    else:
        for i, x in enumerate(out): print(('\n' if i else '') + x['dockerfile'], end='')
    for x in out:
        for n in x['notes']: print('note: %s: %s' % (os.path.basename(x['file']), n), file=sys.stderr)
    return dict(op='dockerfile', files=out)

def p_variants(a):
    """Compile a list of hand-written source variants (a specification file: name -> text replacements) and tabulate what each does to
    the watched functions (variants.py). Nothing is written to the sources."""
    from . import variants as V
    t = a.target
    if t not in core.TARGETS: raise SystemExit('no target %s (targets: %s)' % (t, ' '.join(core.TARGETS)))
    tf = [x for v in (a.types or ()) for x in v.split(',') if x]; take = [x for x in (a.with_ or '').split(',') if x]
    if not a.spec and not tf: raise SystemExit('variants: give a specification file, or --types FUNCTION[,FUNCTION] to make the type variants of functions (or both)')
    for k in ('kinds', 'to', 'alias', 'emit', 'combine', 'callees', 'limit'):
        if getattr(a, k) and not tf: raise SystemExit('variants: --%s belongs to --types FUNCTION' % k)
    try:
        spec = V.load_spec(a.spec, need_variants=not tf) if a.spec else V.empty_spec()
        if tf or take:
            alias = {}
            for x in a.alias or ():
                if '=' not in x: raise V.SpecError('--alias NAME=TYPE (e.g. --alias u32="unsigned int"): %r' % x)
                alias[x.split('=', 1)[0].strip()] = x.split('=', 1)[1].strip()
            sw = V.with_types(t, spec, tf, kinds=[x for x in a.kinds.split(',') if x] if a.kinds else None, to=a.to or 'both', alias=alias, take=take,
                              combine=[x for c in (a.combine or ()) for x in c.split(',') if x] or None, callees=a.callees or 0, limit=a.limit)
            if sw and a.callees and not a.fn and not spec.get('funcs'): spec['watch_named'] = [v['name'] for k, v in sw['funcs'].items() if not k.startswith('callee:')]      # (the watched functions stay the ones named: a callee is swept for what it does to them)
            if a.emit:
                from . import typesweep
                typesweep.emit(a.emit, t, spec, sw); print('specification written: %s (%d variant(s))' % (a.emit, len(spec['variants'])), file=sys.stderr)
        only = V.pick_only(a.only, [v[0] for v in spec['variants']], take)      # (--only: several times, comma separated, patterns over the names)
        if a.list:
            for n in spec.get('notes') or (): print('note: %s' % n)
            F0 = V.read_sources(t); B0, err = V.apply_edits(F0, spec['base'], spec.get('encoding')); rows = []; meta = spec.get('meta') or {}
            if err: raise V.SpecError('BASE: ' + err)
            wn = max([len(v[0]) for v in spec['variants']] + [24]); have = [v[0] for v in spec['variants']]
            if only and not any(n in have for n in only): raise V.SpecError('--only %s: no variant of the specification is named so (it has %d: %s%s)' % (', '.join(only), len(have), ', '.join(have[:12]), ' ...' if len(have) > 12 else ''))
            for n in [n for n in (only or ()) if n not in have and n not in take]: print('note: --only %s: no variant of the specification is named so' % n)
            for name, edits, extra in spec['variants']:
                if only and name not in only: continue           # (--list --only: the variants named, as a run would take them)
                G, err = V.apply_edits(B0, edits, spec.get('encoding')); rows.append(dict(name=name, ok=err is None, why=err, files=sorted(search_diff(F0, G)) if G else []))
                if name in meta: rows[-1]['types'] = meta[name]
                what = '%s   %s  →  %s' % (V._fmt_types(meta[name]), meta[name]['was'][:60], meta[name]['now'][:60]) if name in meta else '%d edit(s) in %s%s' % (len(edits), ', '.join(rows[-1]['files']) or '(nothing changes)', '  extra: ' + extra if extra else '')
                print('  %-*s %s' % (wn, name, what if err is None else 'bad: ' + err))
            print('%d variant(s)%s, %d that do not fit%s%s' % (len(rows), ' of %d (--only)' % len(have) if only else '', sum(1 for r in rows if not r['ok']), '  (DUMP: %s)' % (a.dump if a.dump is not None else spec['dump']) if (a.dump or spec.get('dump')) else '',
                                                             '  (BASE: %d edit(s))' % len(spec['base']) if spec['base'] else ''))
            return dict(target=t, spec=a.spec, listed=rows, notes=spec.get('notes') or [], _exit=1 if any(not r['ok'] for r in rows) else 0)
        if (a.dump or spec.get('dump')) and not a.keep: print('note: dump options without --keep DIR: the dump files are made in the work copies and removed with them', file=sys.stderr)
        kl = None; tmpk = None
        if a.keep_linked:
            if not a.keep: raise SystemExit('variants: --keep-linked leaves the linked files in the directory of --keep DIR - give --keep DIR too')
            kl = os.path.abspath(a.keep)
        elif a.exec_ is not None:                             # (--exec alone: the linked files are needed for the runs only)
            import tempfile; from . import search
            os.makedirs(search.SP, exist_ok=True); tmpk = kl = tempfile.mkdtemp(prefix='variants_linked_', dir=search.SP)
        try:
            kw = dict(keep_linked=kl) if kl else {}
            res = V.run(t, spec, funcs=a.fn or (), cus=a.cu or (), J=a.j, keep=a.keep, only=only, full=a.full, dump=a.dump, taken=take,
                        link=a.link, progress=lambda l: print(l, file=sys.stderr, flush=True), **kw)
            if kl: res['exec_unit'] = _exec_unit(t) or '<build unit>'
            if a.exec_ is not None: _variants_exec(t, res, a.exec_ or None, a.j, progress=lambda l: print(l, file=sys.stderr, flush=True), tlimit=getattr(a, 'exec_time', None))
        finally:
            if tmpk:
                shutil.rmtree(tmpk, ignore_errors=True)
                if 'res' in locals():                         # (the files are gone with the directory: not named in the result)
                    res.pop('linked', None)
                    for r in [res.get('base') or {}, res.get('with_base') or {}] + list(res.get('variants') or ()): r.pop('linked', None); (r.get('link') or {}).pop('kept', None)
    except V.SpecError as e: raise SystemExit('variants: %s' % e)
    if getattr(a, 'rows_all', False): res['rows_all'] = True; a.rows = True
    for l in (V.tsv(res) if getattr(a, 'tsv', False) else V.table(res, sort=a.sort, quiet=a.q, rows=a.rows)): print(l)
    res['spec'] = a.spec
    return res

def _variants_exec(t, res, worlds=None, J=None, progress=None, tlimit=None):
    """`recoder variants --exec`: the watched functions run in the linked file of each variant that has one (res['linked'] - the
    link check built it), and of the current sources, against the original (_exec_linked) -> res['base']['exec'] and the `exec`
    of each variant: dict(worlds, funcs[...], differ, not_compared, not_run, error, new = the functions that differ in the
    variant and not in the current sources). Not part of the verdict: the table says it at the end of the line."""
    lk = res.get('linked') or {}; W = list(res.get('watched') or ()); notes = res.setdefault('notes', []); say = progress or (lambda s: None)
    if not lk: notes.append('--exec: no linked file to run (the link check built none)'); return
    if not W: notes.append('--exec: no watched function to run - name some with --fn'); return
    slim = lambda x: {k: v for k, v in x.items() if k != 'text'}
    base = None
    if '(base)' in lk:
        say('  [variants] exec: %d function(s) in the linked file of the current sources ...' % len(W))
        base = _exec_linked(t, lk['(base)'], W, worlds, J, tlimit)
        for f in base.get('funcs') or (): f.pop('unreached', None)
        res['base']['exec'] = slim(base)
    rows = ([res['with_base']] if res.get('with_base') else []) + list(res['variants'])
    todo = [r for r in rows if lk.get(r['name'])]
    for k, r in enumerate(todo, 1):
        say('  [variants] exec: variant %s (%d/%d) ...' % (r['name'], k, len(todo)))
        x = _exec_linked(t, lk[r['name']], W, worlds, J, tlimit); x['new'] = _exec_new(base, x)
        _edit_cover(lk.get('(base)'), lk[r['name']], x.get('funcs') or [])      # (what the variant changes in the watched functions against the current sources, and whether the worlds ran it)
        r['exec'] = slim(x)

def p_bbro(a):
    """The block order of a function as GCC lays it out (4.6; 4.9 / 5), simulated from a bbro dump (bbro.py): replay check, what-if
    with other block frequencies / edge probabilities, check against a really compiled variant. Only reads the dumps."""
    from . import bbro
    freq = {}; prob = {}
    for part in (x for v in (a.freq or ()) for x in v.split(',') if x):
        m = re.match(r'^(?:bb)?(\d+)=(?:(\d+)|[x*](\d+(?:\.\d+)?))$', part.strip())
        if not m: raise SystemExit('bbro: --freq BB=F[,BB=F...] with block number and frequency as whole numbers (e.g. --freq 540=11,541=3), or BB=xK for K times the frequency of the dump (--freq 126=x2.4): %r' % part)
        freq[int(m.group(1))] = int(m.group(2)) if m.group(2) is not None else ('x', float(m.group(3)))
    for part in (x for v in (a.prob or ()) for x in v.split(',') if x):
        m = re.match(r'^(?:bb)?(\d+)-(?:bb)?(\d+)=(\d+(?:\.\d+)?)%?$', part.strip())
        if not m or not 0 <= float(m.group(3)) <= 100: raise SystemExit('bbro: --prob SRC-DST=P[,SRC-DST=P...] with the two block numbers of an edge and its probability in per cent (e.g. --prob 112-113=60): %r' % part)
        prob[(int(m.group(1)), int(m.group(2)))] = int(round(float(m.group(3)) * 100))
    if (freq or prob) and a.against: raise SystemExit('bbro: --freq / --prob and --against exclude each other (the frequencies come from the variant dump, or from you)')
    for p in (a.dump, a.against):
        if p and not os.path.isfile(p): raise SystemExit('bbro: no such dump file: %s' % p)
    try: res = bbro.run(a.dump, a.funcs, freq=freq or None, variant=a.against, show=a.show, prob=prob or None, flowed=not a.no_flow, listing=a.blocks)
    except bbro.DumpError as e: raise SystemExit('bbro: %s' % e)
    res['_exit'] = 0 if (res['ok'] or freq or prob or a.blocks) else 6
    return res

def p_dies(a):
    """The entries directly below the compilation units of .debug_info of a rebuilt file against the original (dies.py): the
    abstract instances of inlined functions - written in the order the compiler first inlines them -, functions, variables, types.
    `<unit>`: the linked product of the status build copy (rebuilt when the copy is stale); `<unit> <file>` / `<original ELF>
    <file>`: a linked file or one object. Read only."""
    from . import dies
    cfg = config.get(required=False); unit = None
    if cfg is not None and not os.path.isfile(a.orig):
        from . import status, lint
        unit, _ = _cmp_unit(a.orig, None)
        if unit is None: raise SystemExit('dies: %s is no build unit and no file (recoder dies <unit> [<rebuilt ELF | file.o>]   or   recoder dies <original ELF> <rebuilt ELF | file.o>)' % a.orig)
        t = status.BYNAME[unit]; orig = status.EB + '/' + t['prod'][0][0]; reb = a.rebuilt
        if not reb:
            lint.target_objs(unit, build=True if a.build else (False if a.no_build else None)); reb = status.root_of(t) + '/' + t['prod'][0][1]
    else:
        if not a.rebuilt: raise SystemExit('usage: recoder dies <build unit> [<rebuilt ELF | file.o>]   or   recoder dies <original ELF> <rebuilt ELF | file.o>')
        orig, reb = a.orig, a.rebuilt
    for p in (orig, reb):
        if not os.path.isfile(p): raise SystemExit('dies: no file %s' % p)
    c = dies.compare(orig, reb)
    if c is None:
        print('%s against %s: no debug information to compare (.debug_info with compilation units in both files)' % (os.path.basename(reb), os.path.basename(orig)))
        return dict(unit=unit, original=orig, rebuilt=reb, compared=False, _exit=1)
    print('%s against %s: %d compilation unit(s) with %d entries compared - %s' % (os.path.basename(reb), os.path.basename(orig), c['cus'], c['dies'],
          'every entry stands at the place of the original' if not c['dist'] else '%d entr%s in %d unit(s) not at the place of the original' % (c['dist'], 'y' if c['dist'] == 1 else 'ies', len(c['differ']))))
    if c['unpaired']: print('  (units of the rebuild the original has not, by name: %s%s)' % (', '.join(c['unpaired'][:8]), ' ...' if len(c['unpaired']) > 8 else ''))
    for l in dies.lines(c, show=a.show): print('  ' + l)
    if c['attrs'] is None: print('attributes of the entries: not compared (they could not be read)')
    else:                                                          # the attributes of the entries the two files pair: what an entry at the right place can still differ by
        print('attributes of the paired entries (DW_AT_inline, types, declaration lines, ... - without what follows from the code: addresses, locations, call sites): %s' % (
              'every one is the original\'s' if not c['attrs'] else '%d differ in %d unit(s) - the bytes of .debug_info differ by them, at the size of the original' % (c['attrs'], len(c['adiff']))))
        for l in dies.attr_lines(c['adiff'], show=max(a.show, 40)): print('  ' + l)
    sides = {}
    for cu in a.cu or ():
        rows = dies.side(orig, reb, cu, around=a.around)
        if rows is None: print('  %s: no such unit in both files (units compared: %s%s)' % (cu, ', '.join(list(c['state'])[:10]), ' ...' if len(c['state']) > 10 else '')); continue
        sides[cu] = [list(r) for r in rows]
        print('  %s, entry by entry where the two orders differ (place in the original, entry | place in the rebuild, entry; * differs):' % cu if rows else '  %s: the entries stand in the order of the original' % cu)
        last = None; f = lambda i: '%4d' % i if i is not None else '    '
        for i, x, j, y, same in rows:
            if same and last is not None and i != last + 1: print('       ...')
            print('    %s %-40s %s %s %s' % (f(i), x[:40], ' ' if same else '*', f(j), y[:40]))
            if i is not None: last = i
    OR = {}
    if a.origins is not None:                                      # --origins [NAME]: who points at the abstract instances (DW_AT_abstract_origin) - which caller took which declaration
        names = [n for n in a.origins if n]; cus = list(a.cu or ())
        if not cus and names:                                      # the named functions: the units that have an entry of that name (in either file)
            lab = lambda x: x.rsplit('#', 1)[0] if ('#' in x and x.rsplit('#', 1)[1].isdigit()) else x
            has = {u['base'] for p_ in (orig, reb) for u in (dies.units(p_) or ()) if any(lab(x) in names for x in u['dies'])}
            cus = [k for k in c['state'] if k.split('#')[0] in has]
        cus = cus or list(c['differ'])
        if not cus: print('  --origins: no unit differs%s - name a function (--origins NAME) or a unit (--cu)' % (' and none has an entry named %s' % ', '.join(names) if names else ''))
        for cu in cus:
            key = cu if cu in c['state'] else next((k for k in c['state'] if os.path.splitext(k)[0] == cu), cu)
            want = names or dies.origin_names(c, key)
            if not want:
                if a.cu or names: print('  %s: no abstract instance out of place - name the functions: --origins NAME' % cu)
                continue
            x = dies.origin_lines(orig, reb, key.split('#')[0], want, show=a.show)
            if x is None: print('  %s: no such unit in both files' % cu); continue
            if not x[0]:
                if a.cu or len(cus) < 4: print('  %s: no abstract instance named %s' % (cu, ', '.join(want)))
                continue
            print('  %s, the abstract instances and what points at each (DW_AT_abstract_origin: `<- function at call line` = a call inlined into that function; `@f (its own code)` = the out-of-line code of f):' % cu)
            for l in x[0]: print('    ' + l)
            OR[cu] = x[1]
    return dict(unit=unit, original=orig, rebuilt=reb, compared=True, cus=c['cus'], dies=c['dies'], dist=c['dist'], state=c['state'], unpaired=c['unpaired'], sides=sides, origins=OR,
                attrs=c['attrs'], attr_rows={cu: [dict(entry=r[0], attribute=r[1], original=r[2], rebuilt=r[3]) for r in rows] for cu, rows in c['adiff'].items()},
                differ={cu: dict(n=d['n'], moved=d['moved'], only_orig=d['only_orig'], only_rebuilt=d['only_rebuilt']) for cu, d in c['differ'].items()}, _exit=0)

def p_early(a):
    """The order in which GCC takes the functions of a unit through its early passes, simulated from the symbol table of a
    -fdump-ipa-visibility dump (early.py): the order, the check against an einline dump, what-if. Only reads the dumps."""
    from . import early
    rng = None; drop = []
    if a.range:
        m = re.match(r'^(\d+)[,:-](\d+)$', a.range)
        if not m: raise SystemExit('early: --range LO,HI with two places of the order (e.g. --range 40,60): %r' % a.range)
        rng = (int(m.group(1)), int(m.group(2)))
    for x in a.drop or ():
        if x.count(':') != 1 or not all(x.split(':')): raise SystemExit('early: --drop CALLEE:CALLER - the call edge to leave out (e.g. --drop memcpy:main): %r' % x)
        drop.append(tuple(x.split(':')))
    for p in (a.dump, a.einline):
        if p and not os.path.isfile(p): raise SystemExit('early: no such dump file: %s' % p)
    try: res = early.run(a.dump, einline=a.einline, first=a.first, rng=rng, tree=a.tree, callers=a.callers, addr=a.addr or (), drop=drop, always=a.always or ())
    except early.DumpError as e: raise SystemExit('early: %s' % e)
    res['_exit'] = 0 if res['ok'] else 6
    return res

def search_diff(F0, G):
    from . import search; return search.diff_files(F0, G)

def recoder_procs(root='/proc'):
    """The recoder commands that run on this machine now -> [dict(pid, ppid, cmd, args, since (seconds since the epoch), worker)],
    read from /proc (Linux; [] elsewhere). A process is a recoder command when its own argument vector runs the package -
    `python -m recoder <command> ...`, what the launcher script executes, or an installed `recoder` script - so a shell whose
    command line merely contains those words is none: `pgrep -f "recoder status"` also finds the shell that waits with it, itself
    included, and a loop built on it never ends. worker: the parent is a recoder command too (a process of its pool)."""
    out = []
    try: names = [n for n in os.listdir(root) if n.isdigit()]
    except OSError: return out
    for n in names:
        try:
            argv = open('%s/%s/cmdline' % (root, n), 'rb').read().split(b'\0'); st = open('%s/%s/stat' % (root, n)).read()
            argv = [x.decode(errors='replace') for x in argv if x]; rest = st[st.rindex(')') + 2:].split()
            if rest[0] == 'Z': continue                          # (ended, not yet collected by its parent)
            i = next((k for k in range(len(argv) - 1) if argv[k] == '-m' and argv[k + 1] in ('recoder', 'recoder.__main__')), None)
            if i is not None: args = argv[i + 2:]
            elif len(argv) > 1 and os.path.basename(argv[1]) == 'recoder' and 'python' in os.path.basename(argv[0]): args = argv[2:]
            else: continue
            out.append(dict(pid=int(n), ppid=int(rest[1]), cmd=next((x for x in args if not x.startswith('-')), ''), args=args, since=os.stat('%s/%s' % (root, n)).st_mtime, worker=False,
                            session=proc_session(int(n), root)))
        except (OSError, ValueError, IndexError): continue
    pids = {x['pid'] for x in out}
    for x in out: x['worker'] = x['ppid'] in pids
    return sorted(out, key=lambda x: x['pid'])

def proc_session(pid, root='/proc'):
    """The session a process belongs to, as `recoder wait --mine` tells sessions apart: the value of RECODER_CONTAINER_PREFIX in its
    environment ('' when it has none; None when the environment cannot be read - another user's process)."""
    try: env = open('%s/%d/environ' % (root, pid), 'rb').read().split(b'\0')
    except OSError: return None
    return next((x[len(b'RECODER_CONTAINER_PREFIX='):].decode(errors='replace') for x in env if x.startswith(b'RECODER_CONTAINER_PREFIX=')), '')

def wait_mine(a):
    """Does `recoder wait` match WORD / --any among the commands of this session only? --all: no; --mine: yes; else RECODER_WAIT_MINE
    (1 / 0), else `[wait] mine` of the configuration, else no."""
    if getattr(a, 'all', False): return False
    if getattr(a, 'mine', False): return True
    v = os.environ.get('RECODER_WAIT_MINE')
    if v is None:
        cfg = config.get(required=False)
        v = (cfg.raw.get('wait') or {}).get('mine') if cfg is not None else None
    return str(v).strip().lower() in ('1', 'true', 'yes', 'on') if v is not None else False

def _alive(pid, root='/proc'):
    """Does process pid still run (a process that ended and waits to be collected does not)?"""
    try:
        st = open('%s/%d/stat' % (root, pid)).read(); return st[st.rindex(')') + 2:].split()[0] != 'Z'
    except (OSError, ValueError, IndexError):
        if os.path.isdir(root): return False
    try: os.kill(pid, 0); return True
    except ProcessLookupError: return False
    except OSError: return True

def wait_limit():
    """Seconds one `recoder wait` may take at most: RECODER_WAIT_LIMIT, else `[wait] limit` of the configuration; 0 = no limit."""
    v = os.environ.get('RECODER_WAIT_LIMIT')
    if v is None:
        cfg = config.get(required=False)
        v = (cfg.raw.get('wait') or {}).get('limit') if cfg is not None else None
    try: return max(0.0, float(v)) if v is not None else 0.0
    except (TypeError, ValueError): return 0.0

WAIT_USAGE = 'usage: recoder wait --pid PID [--pid PID ...] [--timeout S]   (a process by its number: the `$!` of a shell, the PID a background command printed) | recoder wait   (list the recoder commands that run) | recoder wait --any [--mine]'

def wait_words():
    """May `recoder wait` take WORD arguments (the other recoder commands whose arguments contain every word)? RECODER_WAIT_WORDS
    (0 / no / false: no), else `[wait] words` of the configuration, else yes. A project whose callers are to wait by process
    number only switches them off: a word is then an error with the usage, whatever runs."""
    v = os.environ.get('RECODER_WAIT_WORDS')
    if v is not None: return v.strip().lower() not in ('0', '', 'no', 'false')
    c = config.get(required=False)
    return bool((c.raw.get('wait') or {}).get('words', True)) if c is not None else True

def _wait_refuse(words, why):
    """WORD arguments `recoder wait` does not take: the error, the usage in one line -> the result (exit code 2)."""
    msg = 'recoder wait: %s' % why
    print(msg); print(WAIT_USAGE)
    return dict(waited=0, ended=[], left=[], timeout=False, error=msg, words=list(words), _exit=2)

def p_wait(a):
    """Wait until processes have ended: the ones given by --pid, and the other recoder commands whose arguments contain every WORD
    (`recoder wait status` - a running `recoder status ...`; `recoder wait probe demo`), or every other recoder command (--any).
    recoder commands are found by their own argument vector (recoder_procs), never by a pattern over command lines; this command,
    other waits and the processes above it are left out. Without anything to wait for it lists the recoder commands that run.
    Exit 0 when they have ended (or nothing matched), 3 when --timeout seconds have passed (default 3600; 0 = no limit),
    2 when the WORD arguments are refused: they name no recoder command, no target and no build unit of the configuration, and
    no running recoder command carries them (a script, a file - `recoder wait x7.py` would otherwise end at once as if the
    thing had ended; the name of a command or of a target with nothing running stays exit 0), or the project takes no words at all
    (`[wait] words = false`, RECODER_WAIT_WORDS=0: wait_words) - the error and the usage in one line each. A --pid that is not
    running is said at once (`not running (ended already, or no such process)`, `gone[]` of the result) and is not waited for.
    One wait can be limited: `[wait] limit = N` of the configuration, or RECODER_WAIT_LIMIT=N, ends every wait after N seconds at
    the latest (exit 3, like a timeout) - for a caller that moves a foreground command to the background after some time (an agent
    harness): a wait that is cut short there keeps running unseen, a wait that ends in time is simply called again.
    Whose commands: WORD and --any look at every recoder command of this machine - also the ones another session started (another
    agent that works on another target runs `recoder status` too). --mine narrows them to the commands of this session: those whose
    environment has the same RECODER_CONTAINER_PREFIX as this one (proc_session); `[wait] mine = true` of the configuration or
    RECODER_WAIT_MINE=1 makes that the default, --all looks at every one again. --pid is never narrowed. What a wait leaves out, or
    takes in from another session, it says."""
    import time
    limit = wait_limit()
    if limit and (not a.timeout or a.timeout > limit): a.timeout = limit; capped = True
    else: capped = False
    me = os.getpid(); up = set(); p = me
    for _ in range(64):                                          # the processes above this one (the shell that started it)
        try: st = open('/proc/%d/stat' % p).read(); p = int(st[st.rindex(')') + 2:].split()[1])
        except (OSError, ValueError, IndexError): break
        if p <= 1: break
        up.add(p)
    words = list(a.words or ()); pids = list(a.pid or ()); mine = wait_mine(a); ses = os.environ.get('RECODER_CONTAINER_PREFIX', '')
    def others():
        return [x for x in recoder_procs() if x['pid'] != me and x['pid'] not in up and x['cmd'] != 'wait' and not x['worker']]
    if words:
        # A word is no process: it names other recoder commands by a word of their command line. A word that is no recoder
        # command and that no running recoder command carries (`recoder wait x7.py`: a script of one's own; a made-up number
        # without --pid) would end at once with "nothing to wait for" - taken for "it has ended". That is refused, with the
        # usage; and a project can refuse every word (wait_words).
        q = ' '.join(words)
        if not wait_words(): return _wait_refuse(words, 'WORD arguments (`%s`) are switched off here ([wait] words = false of the configuration / RECODER_WAIT_WORDS=0) - wait for a process by its number' % q)
        known = set(next(x for x in build_parser()._actions if isinstance(x, argparse._SubParsersAction)).choices)
        def named(w):                                             # (a target or a build unit of the configuration, by any of its names: `recoder wait <target>` waits for the commands that work on it - none running is "nothing to wait for", as ever)
            try: return config.get(required=False) is not None and (core.target_key(w) is not None or core.unit_key(w) is not None)
            except Exception: return False
        if not any(w in known or named(w) for w in words) and not any(all(w in ' '.join(x['args']) for w in words) for x in others()):
            if all(w.isdigit() for w in words): return _wait_refuse(words, '`%s` is taken as a WORD, not as a process number - a process is named with --pid: recoder wait %s' % (q, ' '.join('--pid ' + w for w in words)))
            return _wait_refuse(words, '`%s` names no recoder command, and no running recoder command has %s in its arguments - a WORD stands for other recoder commands (`recoder wait status`, `recoder wait <target>`: a command, a target or a build unit by its name), not for a script, a file or a process' % (q, 'it' if len(words) == 1 else 'these words'))
    own = lambda x: x.get('session') == ses
    show = lambda x: '%d  recoder %s  (%d s)%s' % (x['pid'], ' '.join(x['args'])[:150], max(0, time.time() - x['since']), '' if own(x) else '  [another session: RECODER_CONTAINER_PREFIX=%s]' % (x.get('session') or '-'))
    if not words and not pids and not a.any:
        P = others()
        for x in P: print(show(x))
        print('%d recoder command(s) running%s' % (len(P), '' if P else ' (besides this one)'))
        if P: print('wait for them: recoder wait --pid <pid> [--pid ...] | recoder wait <word of the command line>... | recoder wait --any')
        return dict(waited=0, running=[dict(pid=x['pid'], cmd=x['cmd'], args=x['args'], session=x.get('session'), mine=own(x)) for x in P], ended=[], left=[], timeout=False)
    match = lambda x: all(w in ' '.join(x['args']) for w in words)
    t0 = time.time(); first = None; seen = {}; skipped = []
    while True:
        P = [x for x in (others() if (words or a.any) else []) if match(x)]
        if mine and first is None: skipped = [x for x in P if not own(x)]
        foreign = {x['pid'] for x in P if not own(x)}
        cur = {x['pid']: 'recoder ' + ' '.join(x['args'])[:150] for x in P if own(x) or not mine}
        cur.update({p: 'pid %d' % p for p in pids if p not in cur and _alive(p)})
        if first is None:
            first = dict(cur)
            for p, what in sorted(cur.items()): print('waiting for %d  %s%s' % (p, what, '  [another session]' if p in foreign else ''))
            if skipped: print('not waited for (--mine: %d matching command(s) of another session - another RECODER_CONTAINER_PREFIX; --all waits for them too): %s' % (len(skipped), '; '.join('%d recoder %s' % (x['pid'], ' '.join(x['args'])[:60]) for x in skipped[:4])))
            elif not mine and any(p in foreign for p in cur):
                print('note: %d of them run in another session (another RECODER_CONTAINER_PREFIX than this one: another agent\'s command) - --mine waits for the commands of this session only; a WORD that names the target narrows it too' % sum(1 for p in cur if p in foreign))
            gone = [p for p in pids if p not in cur]
            if gone: print('not running (ended already, or no such process): %s' % ' '.join(map(str, gone)))
            sys.stdout.flush()
        seen.update(cur)
        if not cur: break
        if a.timeout and time.time() - t0 >= a.timeout:
            print('timeout after %d s - still running: %s' % (time.time() - t0, '; '.join('%d %s' % kv for kv in sorted(cur.items()))))
            print('exit code 3: run the same wait again to go on waiting%s' % (' (one wait is limited to %g s here: [wait] limit of the configuration / RECODER_WAIT_LIMIT)' % limit if capped else ''))
            return dict(waited=round(time.time() - t0, 1), ended=sorted(set(seen) - set(cur)), left=sorted(cur), timeout=True, limit=limit or None, mine=mine, skipped=[x['pid'] for x in skipped], _exit=3)
        time.sleep(max(0.2, a.interval))
    gone = [p for p in pids if p not in seen]                     # (processes named by number that were not running at the start: they have ended - said so, at once)
    print(('nothing to wait for' + (': no running recoder command has `%s` in its arguments (ended already, or never started%s)' % (' '.join(words), '; the commands of other sessions are left out: --all' if (mine and skipped) else '') if words else
                                    (' - ended already: %s' % ' '.join(map(str, gone)) if gone else ''))) if not seen
          else 'ended after %d s: %s' % (time.time() - t0, ' '.join(map(str, sorted(seen)))))
    return dict(waited=round(time.time() - t0, 1), ended=sorted(seen), gone=gone, left=[], timeout=False, mine=mine, skipped=[x['pid'] for x in skipped])

def p_containers(a):
    """The Docker containers started below recoder commands carry a name (toolchain/containers.py: <prefix><session>_<pid>[_<n>], the
    prefix from RECODER_CONTAINER_PREFIX). list: those a prefix names; rm: remove the ones whose recoder process is gone (--force: all
    of the prefix); run: run a command with the naming in force - a `docker run` anywhere below it gets a name - and remove what
    it leaves behind."""
    import subprocess
    from .toolchain import containers as C
    try:
        if a.prefix: os.environ[C.ENV_PREFIX] = C.check_prefix(a.prefix)
        pfx = C.prefix()
    except C.PrefixError as e: raise SystemExit(str(e))
    if a.op == 'run':
        if not a.args: raise SystemExit('usage: recoder containers run -- <command> [argument...]')
        sys.stdout.flush(); rc = 127; env, ses = C.sub_session()            # (a session of its own: what the command leaves behind, and nothing else, is removed)
        try: rc = subprocess.run(a.args, env=env, stdout=sys.__stderr__ if a.json else None).returncode
        except OSError as e: print('containers run: %s' % e, file=sys.stderr)
        finally: left = C.sweep(session=ses)
        if left: print('containers run: removed %d container(s) left behind: %s' % (len(left), ' '.join(left)), file=sys.stderr)
        return dict(op='run', prefix=pfx, session=ses, exit=rc, removed=left, _exit=rc)
    L = C.listing(pfx)
    if L is None: print('docker is not there (or does not answer)'); return dict(op=a.op, prefix=pfx, containers=[], removed=[], _exit=1)
    rm = [x['name'] for x in L if a.force or not x['alive']] if a.op == 'rm' else []
    for x in L: print('%-48s %-9s %-22s %s  %s%s' % (x['name'], x['state'], x['status'][:22], x['image'], 'recoder process %s %s' % (x['owner'], 'running' if x['alive'] else 'gone'), '  -> removed' if x['name'] in rm else ''))
    if rm: C.remove(rm)
    if a.op == 'rm': C.clean_marks()                     # (the marks of sessions whose process was killed)
    keep = len(L) - len(rm)
    print('%d container(s) named %s<session>_<pid>%s%s' % (len(L), pfx, ', %d removed' % len(rm) if a.op == 'rm' else '',
                                                           (' (%d of a recoder process that is still running: --force removes them too)' % keep) if (a.op == 'rm' and keep) else ''))
    return dict(op=a.op, prefix=pfx, containers=L, removed=rm)

class _Joined(argparse.Action):
    """An option that may be given several times and stays one value: the values joined by `const` (--only: names by commas,
    --dump: compiler options by blanks) - whoever reads the parsed value finds the string it always was."""
    def __call__(self, parser, ns, value, option_string=None):
        prev = getattr(ns, self.dest, None); sep = self.const or ' '
        setattr(ns, self.dest, value if prev is None else sep.join(x for x in (prev, value) if x.strip()))

def build_parser():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument('--json', action='store_true', help='print one JSON document only (result, evidence, limitations)')
    common.add_argument('--no-evidence', action='store_true', help="omit the 'Evidence:' / 'Limitations:' lines after the text output")
    common.add_argument('--brief', action='store_true', help="short text output: no 'Evidence:' / 'Limitations:' lines, and the legends that explain the columns of a table (status) are left out - `recoder help <command>` has them. The environment variable RECODER_BRIEF=1 does the same for every command")
    ap = argparse.ArgumentParser(prog='recoder', description=__doc__); sp0 = ap.add_subparsers(dest='cmd')
    class SP:
        @staticmethod
        def add_parser(name, **kw): return sp0.add_parser(name, parents=[common], **kw)
    sp = SP
    x = sp.add_parser('init', help='create the DB and register the patterns')
    x = sp.add_parser('scan', help='baseline of the current sources -> functions table'); x.add_argument('targets', nargs='+'); x.add_argument('-j', type=int, default=8)
    x = sp.add_parser('fn', help='state, attempts and knowledge for a function'); x.add_argument('target'); x.add_argument('func')
    x = sp.add_parser('todo', help='list of mismatching functions'); x.add_argument('target')
    x = sp.add_parser('pat', help='patterns: list / show <name> / add <name> / search <word...> (search reads the knowledge files and needs no project)'); x.add_argument('op', choices=['list', 'show', 'add', 'search']); x.add_argument('name', nargs='?'); x.add_argument('words', nargs='*', help='search: further words (all must occur)')
    x.add_argument('--limit', type=int, default=20, help='search: maximum number of patterns (0 = all)')
    x.add_argument('--cause'); x.add_argument('--evidence'); x.add_argument('--source'); x.add_argument('--variant')
    x = sp.add_parser('log', help='attempt log: `log <target> <function> <name> [--result R] [--note TEXT]` adds a record, `log <target> <function>` lists the records (the options of a record without a name are an error)'); x.add_argument('target'); x.add_argument('func'); x.add_argument('pattern', nargs='?')
    x.add_argument('--result', help='of a record: better | worse | same | partial ... (default manual)'); x.add_argument('--note', help='of a record: what was tried and seen'); x.add_argument('--hash', help='of a record: digest of the source tried'); x.add_argument('-n', type=int, default=15, help='records to list (default 15)')
    x = sp.add_parser('note', help='note / state of a function'); x.add_argument('target'); x.add_argument('func'); x.add_argument('text', nargs='*'); x.add_argument('--state')
    x = sp.add_parser('run', help='run the variant search'); x.add_argument('target'); x.add_argument('funcs', nargs='*'); x.add_argument('-j', type=int, default=12)
    x.add_argument('--beam', type=int, default=3); x.add_argument('--pat'); x.add_argument('--no-combo', action='store_true')
    x = sp.add_parser('show', help='show the diff of a variant'); x.add_argument('target'); x.add_argument('func'); x.add_argument('variant')
    x = sp.add_parser('verify', help='full build of the current sources (in a copy)'); x.add_argument('target')
    x.add_argument('--keep-linked', metavar='DIR', help='leave the linked file of the build in DIR/_base/ (the output directory of the build goes with the copy): the file `recoder exec <unit> --rebuilt <file> <function...>` runs')
    x = sp.add_parser('apply', help='adopt a variant (after a full-build check)'); x.add_argument('target'); x.add_argument('func'); x.add_argument('variant')
    x.add_argument('--force', action='store_true', help='apply when match is equal even without a size / line-table gain; override the added-call, semantic (lint) and link-layout rejections (the diagnostic-marker rejection cannot be overridden)')
    x = sp.add_parser('apply-patch', help='apply a manual edit (patch / .src / directory): check in a copy -> back up -> apply -> re-verify. An edit of a file outside the sources - the build script, e.g. a link line - is taken the same way when `build_files` of the target names the file (recoder.toml); it goes through the same gate and the line `link layout` gives the SHA-256 of the linked file before and after against the original'); x.add_argument('target'); x.add_argument('patch', help='a unified diff, an edited copy of a source file (named like the file it replaces, or with --as) or a directory of such copies; of a build file the configuration allows (`build_files`): the same forms')
    x.add_argument('--as', dest='as_file', metavar='FILE', help='the source file that the edited copy replaces, for a copy kept under another name (not for a diff or a directory)')
    x.add_argument('func', nargs='?'); x.add_argument('--note'); x.add_argument('--dry-run', action='store_true'); x.add_argument('--force', action='store_true', help='override the match-drop, semantic (lint) and link-layout rejections (never the diagnostic-marker rejection or the final revert). Link layout: the edit is built in a copy and the linked file compared with the original and with the build of the current sources - the size of `.text`, filesz / memsz of the LOAD segments and where the later ones begin, the size of the file -, taken apart per function (code, unwind entry, line program) and per section (the lines `link parts`). The edit is held to the parts it alters: one that ends further from the original rejects it (reason layout-regressed) - also the padding of a section that ends further while the function the edit alters is not the original\'s yet; a size that ends further only by functions the edit does not alter is named and is no reason')
    x.add_argument('--strict', action='store_true', help='no --force; also reject when the semantic state is unavailable, when the gain is illusory (no edited function newly matches) and when calls were added to a function that does not match (what the MCP tool submit_patch uses)')
    x.add_argument('--keep-linked', metavar='DIR', help='leave the linked file of the edit (the full build in a copy, also with --dry-run) as DIR/<product> and that of the current sources as DIR/_base/<product> - the output directories of the two builds go with their copies. `recoder exec <unit> --rebuilt DIR/<product> <function...>` runs functions of it against the original before anything is applied')
    x.add_argument('--exec', dest='exec_', nargs='?', type=int, const=0, metavar='WORLDS', help='run the behaviour comparison on the linked file of the edit itself (recoder exec: the functions in the emulator on the same inputs, original against the edit; WORLDS per function, default [exec] worlds): the function named on the command line, else the functions the edit writes. A function that differs in the linked file of the edit and does not in that of the current sources rejects the apply (reason exec-differs; --force overrides; with --dry-run it is said) - one that differs before and after is named and is no reason')
    x.add_argument('--exec-time', dest='exec_time', type=int, metavar='S', help='--exec: seconds per function, 0 = no limit (default `time` of [exec], 60). The time limit is the one bound that ends a run before its worlds - the line then says `W of N worlds (time limit S s: ...)`')
    x.add_argument('-j', type=int, help='--exec: processes of the emulator (default: as recoder exec)')
    x = sp.add_parser('rescore', help='score one variant again with illusory-match detection'); x.add_argument('target'); x.add_argument('func'); x.add_argument('variant')
    x = sp.add_parser('status', help='build all units, record SHA and grades (--all); without arguments show the last record'); x.add_argument('targets', nargs='*')
    x.add_argument('--all', action='store_true', help='every unit of the configuration'); x.add_argument('-j', type=int, default=8, help='builds side by side (default 8)'); x.add_argument('-v', action='store_true', help='also the functions that differ, the debug scopes, and per linked file the layout, the order, num / line / names / dies / unwind and the bytes that differ section by section')
    x.add_argument('--no-build', action='store_true', help='only compare the existing products of the copy - as it was last built: an edit applied since (apply-patch writes the sources, not the copy) is not in it; a copy that is not of the current sources is marked STALE COPY, warned about (exit code 2) and not recorded'); x.add_argument('--no-record', action='store_true', help='do not write the result to the record (the DB): the next status compares with the record before')
    x.add_argument('--lenient', action='store_true', help='exit code 0 when the only warnings are soft ones - a size of the linked file (`.text`, a LOAD segment, the file) further from the original than in the previous record; they are printed all the same, and `failures` / `soft` of --json count the two kinds. Without it every warning ends with exit code 2, as before. RECODER_STATUS_LENIENT=1 does the same')
    x = sp.add_parser('cmp', help='the comparer fcmp: <target|original ELF> <file.o> [function...], or <build unit> [--cu <CU>] [function...] (the .o files of its status build copy; the unit by its name, its label or the file name of its original - a CU name that one unit alone has stands for both)'); x.add_argument('orig', help='a build unit (unit form), or a target / the path of the original ELF (with a .o)'); x.add_argument('obj', nargs='?', help='the rebuilt .o (in the unit form: the first function)'); x.add_argument('funcs', nargs='*', help='functions: the symbol, or the name in the source (f, Class::method)')
    x.add_argument('--cu', action='append', help='unit form: only this CU of the unit (repeatable)')
    x.add_argument('-v', action='store_true'); x.add_argument('-q', action='store_true', help='omit matches (a matching function whose debug scopes differ is kept)'); x.add_argument('-d', action='store_true', help='diff line counts: dN instructions that differ, btN branch targets that differ (the same instructions in another block order: d0 with bt > 0 is not alignment), poolN literal loads in another pool slot; also what --calls shows'); x.add_argument('--build', action='store_true', help='unit form: rebuild the copy first')
    x.add_argument('--calls', action='store_true', help='below each function whose scope tree in the debug information differs (the <calls N ...> behind its grade): the inlined call sites whose call line (DW_AT_call_line), order or nesting differs - original against rebuild, with the callee -, lexical blocks, declaration lines and extents. Where the bytes of the function are the same the sites are paired by the offset their code begins at (`call line <callee> +0x<offset> original L | rebuilt L`: the call line the original has at that very call), else by their order')
    x.add_argument('--sites', action='store_true', help='--calls without a cut, and below it the whole table of the entries of each function that differs (of every function asked for by name): each inlined call site and lexical block of both sides - place in the order of each side (o# / r#), offset, nesting, callee, call line of the original | of the rebuild - paired by offset where the bytes are the same, else by order')
    x.add_argument('--frames', action='store_true', help='the stack frame of each function that differs, original against rebuild: `[frame A/B]` - the bytes the prologue takes from sp for locals (`sub sp`; one figure when both agree), `push A/B` when what is pushed differs - and `slots N/M`: N of the M sp offsets of the original that the alignment of the two instruction sequences pairs with another offset in the rebuild, named below (`sp+32 → sp+56`). `frame` differs: a local or temporary more or fewer; the same frame and many slots: the same locals in another order (declarations, case bodies, branches)')
    x.add_argument('--cases', action='store_true', help='the jump tables (switch) of each function, original against rebuild: per table which case values lead to which body - where it begins on each side, the source lines it stands on, what it does (calls, constants, strings) - and from that the order the case bodies stand in in the source of the original (by their lines; an estimate) against the rebuild: `SOURCE ORDER differs` names both orders - write the case bodies in the order of the original. Call lines that look right say nothing here: the layout follows the source order, so both are turned round together. Without a line table the bodies are paired by content and the layout is compared. A function named on the command line gets the rows of every table, else only tables that differ; -q keeps a matching function whose tables differ')
    x = sp.add_parser('why', help='what kind of difference keeps a function from matching: the bodies are read as instructions and made comparable step by step - registers left out, sp offsets left out, blocks allowed to stand elsewhere - and the kinds that explain the difference are named with their shares (align, pool, regs, slots, layout, order, ifconv, tail, sign, data, const, struct), with the places, the source lines of the original, the stretches that differ by size (the first difference can be a consequence) and hints what to try; calls one side has more of are told apart - merged tails (same calls) or calls missing. <build unit> [function...] (no function: every function that differs, grouped by kind), or <original ELF> <file.o> [function...]')
    x.add_argument('target', help='a build unit (its name, label, the file name of its original, or a CU that one unit alone has), or the path of the original ELF (then the first of the functions is the rebuilt .o)'); x.add_argument('funcs', nargs='*', help='functions: the symbol, or the name in the source (f, Class::method; a clone the compiler split off also by that name with its suffix: f.part.14, f.part); none: every function that differs. Unit form: a first name that is an object file (`why <unit> <file.o> [function...]`) is compared with the original of the unit instead of the build copy')
    x.add_argument('--all', action='store_true', help='the table of every function that differs, grouped by its kind (the default without functions; with functions: the table of the named ones instead of the full text)'); x.add_argument('--cu', action='append', help='unit form: only this CU of the unit (repeatable)')
    x.add_argument('-v', action='store_true', help='the full text of every function (also with --all), what each kind means, every detail line, the size balance of the unit also for a function of the same size'); x.add_argument('--build', action='store_true', help='unit form: rebuild the copy first')
    x.add_argument('--hints', type=int, default=3, metavar='N', help='hints per kind in the text of a function (default 3)'); x.add_argument('--no-hints', action='store_true', help='--all: no hint lines below the groups'); x.add_argument('--no-lines', action='store_true', help='do not read the line tables (the places are given by offset only)')
    x = sp.add_parser('dies', help='the entries directly below the compilation units of .debug_info against the original, unit by unit: which stand at another place among the others (the fewest that have to move), which only one side has. The abstract instance of an inlined function is written when the compiler FIRST inlines it, so the order of these entries follows the order the early passes take the functions in - two builds whose functions, line rows, scope trees and sizes all agree still differ in the bytes of .debug_info when that order is another one (the column dies of `recoder status`, the gate dies-regressed of `apply-patch`, `dies A→B` of `variants`). <unit>: the linked product of the status build copy; <unit> <file> or <original ELF> <file>: a linked file or one object (a variant kept with `variants --keep`)')
    x.add_argument('orig', help='a build unit (its name, label, the file name of its original), or the path of the original ELF'); x.add_argument('rebuilt', nargs='?', help='the rebuilt linked file or object (unit form: default the linked product of the status build copy)')
    x.add_argument('--cu', action='append', metavar='UNIT', help='show this compilation unit entry by entry where the two orders differ, original | rebuild (its file name, with or without the ending; repeatable)'); x.add_argument('--around', type=int, default=3, metavar='N', help='--cu: entries of context around a difference (default 3)')
    x.add_argument('--show', type=int, default=12, metavar='N', help='entries named per unit (default 12)'); x.add_argument('--build', action='store_true', help='unit form: rebuild the copy first'); x.add_argument('--no-build', action='store_true', help='unit form: use the copy even when it is stale')
    x.add_argument('--origins', action='append', nargs='?', const='', metavar='NAME', help='who points at the abstract instances (DW_AT_abstract_origin), original and rebuild side by side: per entry the functions a call of it was inlined into, with the call lines, and its own out-of-line code - where a name has two entries (`f` and `f#2`: `f#2 only in the rebuild`) this says WHICH caller took WHICH declaration (the lines they are declared at, their parameters), i.e. where the second declaration comes from. Without NAME: the abstract instances out of place or on one side only, in the units that differ (or those of --cu); NAME (repeatable): the entries of that function')
    x = sp.add_parser('early', help='the order in which GCC takes the functions of a translation unit through its early passes (ipa_reverse_postorder of GCC 4.9: callees before callers, the trees of the search in the order of the symbol table), simulated from the `Symbol table:` of a -fdump-ipa-visibility dump (<source>.NNNi.visibility; `recoder variants --dump=-fdump-ipa-visibility --keep DIR` leaves one per variant). The order decides when an inline function is FIRST inlined, and with it the order of the abstract instances in .debug_info (`recoder dies`). Without options: the order; --einline DUMP: is the simulated order the order of that -fdump-tree-einline dump (the check to make before the simulation is used - exit code 6 when not); --first: the callees first inlined per function, from the einline dump; --tree / --range: the order with the function the search came from; --callers F: where the callers of F stand; --addr / --drop / --always: what-if - the order when a function had its address taken, a call edge were not there, a function were always_inline')
    x.add_argument('dump', help='the dump of -fdump-ipa-visibility'); x.add_argument('--einline', metavar='DUMP', help='the dump of -fdump-tree-einline of the same compile: compare the simulated order with its `;; Function` order')
    x.add_argument('--first', action='store_true', help='per function of the einline dump the callees inlined there for the first time in the unit (the order the abstract instances are written in by the early inliner)'); x.add_argument('--range', metavar='LO,HI', help='only the places LO..HI of the order')
    x.add_argument('--tree', action='store_true', help='behind each function: the function the search came from, the root of its tree, the pass (0: roots that are externally visible and whose address is not taken; 1: the rest)'); x.add_argument('--callers', metavar='FUNC', help='the callers of FUNC with their places in the order')
    x.add_argument('--addr', action='append', metavar='FUNC', help='what-if: treat FUNC as address-taken (repeatable)'); x.add_argument('--drop', action='append', metavar='CALLEE:CALLER', help='what-if: leave the call edge(s) from CALLER to CALLEE out (repeatable)'); x.add_argument('--always', action='append', metavar='FUNC', help='treat FUNC as always_inline (the dump does not print the attribute: `extern inline` functions with a body count as such by themselves)')
    x = sp.add_parser('isolate', help='one function compiled and compared by itself: the bodies of the functions it cannot need are taken out of a copy (line numbers kept), the function must come out with the bytes it has in the full CU - else the next level (closure, data, unit) is tried and the reason is said -, and its own __builtin_expect are taken away (or the unchanged copy is compiled at the hit rates) so that a probability reaches the marked branches only (where the compiler proper is at hand - caps.expect_patch - a copy of it can give the condition that is expected to be true a hit rate of its own: mode split). --grid: the branches at the probabilities of the list, compared with the original for this function alone: where it matches, else where it is closest - a branch is read as a probability only when the marked function comes out as the reference at some probability; else the marker itself changes the code and that is what the row says. Several functions / --all: one line each')
    x.add_argument('target'); x.add_argument('funcs', nargs='*', help='functions: the symbol, or the name in the source'); x.add_argument('--all', action='store_true', help='every function of the build unit that differs (read from the status build copy)'); x.add_argument('--cu', action='append', help='--all: only the functions of this CU (repeatable)')
    x.add_argument('--grid', action='store_true', help='sweep: each branch of the function (if / while / for conditions and their && / || operands, as `recoder probe` numbers them - not what stands in a comment, a string or under `#if 0`; a condition over several lines counts) marked alone. In passes: first at the ends and the middle of the list (1, 50, 99), then the rest of a coarse list (1, 5, 17, 30, 50, 70, 83, 95, 99) and the whole list for the branches whose function is not the same at all of them; where no probability gives the reference back the marker is tried at the probability the compiler gives the branch anyway (profile dump)')
    x.add_argument('--full', action='store_true', help='--grid: every branch at every probability of the list at once (the grid before the two passes: 29 compiles a branch)'); x.add_argument('--probs', metavar='LIST', help='the probabilities in per cent that the marked condition is true (comma separated, 1..99; default: 29 values that stand on both sides of the if-conversion thresholds 12.5 / 37.5 / 62.5 / 87.5 %% and of 20 %%; in mode split the ones from 50 up when the unchanged function differs below). A list of up to 9 values is compiled whole')
    x.add_argument('--step', type=int, metavar='N', help='instead of --probs: every N-th per cent (N, 2N, ... below 100), all of them (as --full)'); x.add_argument('--branch', metavar='LIST', help='--grid: only these branch numbers (comma separated); with --pairs: every pair of them, whatever each does alone')
    x.add_argument('--pairs', nargs='?', const='auto', choices=['auto', 'moving', 'lead'], help='--grid: also two branches at once - the first true N %% of the time, the second N %% or (opposite) 100 - N %%. moving: the branches that move the function alone, with each other; lead: the branch that gets closest alone with every other branch (one that does nothing alone too); auto (the default): both, within --max-pairs. With --branch: every pair of the named branches'); x.add_argument('--max-pairs', type=int, default=4000, metavar='N', help='the most compiles the pair stage may take (default 4000)')
    x.add_argument('--marker', choices=['auto', 'stmt', 'expr', 'both'], default='auto', help='--grid: how a branch gets its probability. stmt: a statement at the head of what the condition guards from which the compiler takes a prediction and nothing else (`do { continue; } while (0);`, or a label with the attribute hot) - no temporary, the condition is not touched; a copy of the compiler proper (caps.expect_patch) makes that predictor a first match at N. expr: `(__builtin_expect)(!!(cond), 1)` on the condition - it can change the code by itself. auto (the default): the statement marker where the compiler proper is at hand and the branch has a place for it (not an operand of && / ||, not a branch the compiler predicts with a first match that stands in front), else the expression marker. both: such a branch with both markers, and what differs is said')
    x.add_argument('--inlined', action='store_true', help='--grid: also the branches of the functions of the sources that the function takes in (what its text names, is defined in the sources and is not called in the object): they are numbered behind its own and shown as `[callee] condition`; a marker there stands in every copy of the callee')
    x.add_argument('--level', choices=['closure', 'data', 'unit'], help='only this level of pruning (default: the first of closure, data, unit whose function has the bytes of the reference)'); x.add_argument('-j', type=int, default=12)
    x.add_argument('--no-stay', action='store_true', help='a container for every compile and new worker processes for every stretch, as before (default: the worker processes of a run stay, each with its work copy and one container that the compiles are run in with `docker exec`; the containers are removed at the end, by the session when the command is cut short, and end by themselves when unused)')
    x.add_argument('--fresh', action='store_true', help='compile again what the cache holds (a run that was cut short goes on from the cache without this)'); x.add_argument('--no-progress', action='store_true', help='no progress lines on stderr. With them (the default, also with --json): before a grid starts its plan - branches, compiles of the first pass and the most the later passes can take, the time that is at the pace of a compile -; when a long stretch begins how many compiles it has and about how long they take; every 10 s of a stretch the compiles done / to do, branches through, time elapsed and left, and the count and time of the whole run; and after 60 s in which nothing was said a line `still running` with what the run is at and how long ago the last result came (a compile that hangs is told from a run that works). Several functions / --all: a line per function (done / total, elapsed, time left)')
    x.add_argument('--keep', metavar='DIR', help='leave the objects in DIR: ref.o (the CU as it is), <level>.o (the pruned copy) - for `recoder cmp DIR/ref.o DIR/closure.o <function>` and `recoder why`')
    x = sp.add_parser('lint', help='semantic comparison (candidate behaviour differences): <target|all> [function...] or <original ELF> <.o> [function...]'); x.add_argument('target'); x.add_argument('funcs', nargs='*')
    x.add_argument('-a', action='store_true', help='matching functions too'); x.add_argument('-v', action='store_true', help='also show functions without differences'); x.add_argument('-d', action='store_true', help='print the fact sets')
    x.add_argument('-g', default='C', help='lowest grade to show, A|B|C (default C)'); x.add_argument('--build', action='store_true', help='rebuild the copy'); x.add_argument('--no-build', action='store_true', help='use the copy even when it is stale')
    x = sp.add_parser('audit', help='review unverified applies (backup chain and attempts re-checked with lint)'); x.add_argument('targets', nargs='*'); x.add_argument('-j', type=int, default=6); x.add_argument('-v', action='store_true')
    x = sp.add_parser('prov', help='provenance (confirmed / bytes-only / unverified) and guess notes: [target...] [--refresh]'); x.add_argument('targets', nargs='*')
    x.add_argument('--refresh', action='store_true', help='recompute from the status copy, the sources and the records'); x.add_argument('-v', action='store_true'); x.add_argument('--limit', type=int, default=40)
    x = sp.add_parser('probe', help='branch-probability diagnosis: sweep __builtin_expect + --param probabilities in copies and try natural forms'); x.add_argument('target'); x.add_argument('func')
    x.add_argument('-j', type=int, default=12); x.add_argument('--probs', help='hit rates of the sweep (comma separated; default [probe] probs, else 50,55,65,75,85,90,95,99; a value below 50 is the hit rate 100 - p of the other direction)'); x.add_argument('--depth', type=int, default=2, help='2 = up to combinations of two branches (default)')
    x.add_argument('--combos', type=int, help='compiles of the two-branch stage (default: as many as the single-branch stage, at least 64, at most [probe] max_combo = 240)')
    x.add_argument('--branch', help='only these branch numbers (comma separated)'); x.add_argument('--top', type=int, default=8); x.add_argument('--no-natural', action='store_true', help='skip the natural-form candidates')
    x.add_argument('--dump', action='store_true', help='also summarise the fnsplit / ipa-inline / IRA / profile_estimate dumps'); x.add_argument('--dump-only', action='store_true', help='dump summary only')
    x.add_argument('--keep', action='store_true', help='keep the dump work directory')
    x.add_argument('--quick', action='store_true', help='screen first: every branch in both directions at the strongest hit rate only (2 compiles a branch); the branches that leave the function as it is get no sweep and no place in the two-branch stage. For functions with many branches in a large CU - a branch that moves only between the extremes is missed')
    x.add_argument('--no-verify', action='store_true', help='do not measure the best branch again with the statement marker of `recoder isolate` (the function alone, no temporaries; needs the compiler proper - caps.expect_patch). The marker of probe is an expression and can change the code by itself: a branch whose baseline comes back at no setting is named in a `!` line either way')
    x.add_argument('--bisect', action='store_true', help='single-branch sweep by bisection instead of the whole grid: 50 %%, the strongest hit rate and the middle of each direction, then the middle of every stretch whose two ends give another function - what lies between two hit rates that give the same function is not compiled (shown with ~). For a function most of whose branches move, where --quick leaves nearly everything to sweep (the two go together): a quarter to a half fewer compiles; a change that comes and goes again between two swept hit rates is missed')
    x = sp.add_parser('crossport', help='try a change that produced a match in one target on the same-named function of other targets (reports improvements only)'); x.add_argument('sources', nargs='*', help='source targets (all when omitted)')
    x.add_argument('--to', help='targets to try (comma separated, default = the same family)'); x.add_argument('--func', help='only these function names (comma separated)'); x.add_argument('--from', dest='frm', choices=['backups', 'current', 'both'], default='both', help='where changes come from: backup chain / text that matches now / both')
    x.add_argument('--all', action='store_true', help='also between targets outside a family'); x.add_argument('-j', type=int, default=12); x.add_argument('--max', type=int, default=24, help='maximum number of candidates per (function, change)')
    x.add_argument('--limit', type=int, help='maximum number of destination functions to try'); x.add_argument('--apply', action='store_true', help='apply improvements (better) through the apply-patch path (lint and marker checks included)')
    x.add_argument('--any-state', action='store_true', help='also take changes of source functions that do not match yet (default: only functions that match in the source target)')
    x.add_argument('--no-helpers', action='store_true', help='do not carry the changes of helpers (called functions without a row of their own, merged into the function by the compiler)')
    x.add_argument('--no-check', action='store_true', help='compile every candidate (default: a candidate that uses names the destination does not have is counted as na, not compiled)')
    x.add_argument('--depth', type=int, default=3, help='combination steps: join the best candidates of the function and its helpers, then add one hunk per step while it improves (0 = single candidates only)')
    x.add_argument('--no-lines', action='store_true', help='skip the line-table stage (functions whose code matches and whose line table differs, tried with the text of a variant whose line table agrees)')
    x.add_argument('--only-lines', action='store_true', help='run the line-table stage alone')
    x.add_argument('--no-deps', action='store_true', help='skip the stage `dependencies`: the macros, typedefs and prototypes a function of a pair uses that the source variant writes differently are told with the pair (a hunk of the function text does not carry them - a header that differs), and the macro / typedef definitions among them are tried as candidates, with the fullest change of the function and alone - also for a pair whose function text is the same in both variants (same-text). Such a candidate (hunk `...+dep(NAME)` / `dep(NAME)`) replaces a definition other functions use too: it is never applied by --apply')
    x = sp.add_parser('exec', help='run functions of the original and the rebuild in an emulator on the same inputs and compare what they do (calls out, stores, returned value): <build unit> [function...] or <original ELF> <rebuilt ELF | .o> [function...]')
    x.add_argument('target', help='build unit of the configuration, or the original ELF file'); x.add_argument('funcs', nargs='*', help='functions (symbol or source name; the free form takes the rebuilt file first); none: the functions of the unit the comparer does not grade as a match')
    x.add_argument('--rebuilt', help='rebuilt file to run instead of the product of the status build copy (a linked variant, a .o)')
    x.add_argument('--target', dest='unit', metavar='UNIT', help='with files: the build unit whose registered drivers ([[exec.func]]) and prototypes the run uses (default: the unit whose original the first file is)')
    x.add_argument('--no-registered', action='store_true', help='do not use the [[exec.func]] entries of the configuration: only the command line drives the functions')
    x.add_argument('-n', '--worlds', type=int, help='worlds per function (default [exec] worlds, else 500)'); x.add_argument('--steps', type=int, help='instructions a run may execute (default 200000)')
    x.add_argument('--time', type=int, help='seconds per function, 0 = no limit (default 60)'); x.add_argument('--seed', type=int, help='seed of the world generator (default 1)')
    x.add_argument('-j', type=int, help='processes (default: half the CPUs, one per 1.5 GB of free memory, at most 8; never more than 16)'); x.add_argument('--mem', type=int, help='memory limit of one process in MB (default 2048)')
    x.add_argument('--args', help="arguments of the function, separated by blanks or commas: N, ?, s:TEXT, S[:a|b], b:SIZE, B:SIZE, ctx[:SIZE], v[:SIZE], d:X, D, F, Q, f:SYM, g:SYM, a, argc argv[:a|b], cs, null (default: from the prototype / mangled name / code)")
    x.add_argument('--cmd', dest='cmdform', action='store_true', help='the function takes (argc, argv, context): the same as --args "argc argv ctx"')
    x.add_argument('--follow', help='callees to run with the function instead of answering them (comma separated; for a callee one build has inlined)')
    x.add_argument('--init', help='functions to run once before the worlds (static initialisers; comma separated)')
    x.add_argument('--plant', action='append', help='force a value in every world: NAME[+OFFSET][+STRIDE*COUNT][:SIZE]=VALUE[/VALUE...] - NAME a global or arg<k>; VALUE an integer, s:TEXT, &SYMBOL or blob (repeatable)')
    x.add_argument('--no-bool-returns', action='store_true', help='answer a call out whose callee is declared to return bool (in the sources of the unit, the prototypes of [exec] or the debug information of the original) with any value of the world, not with 0 / 1 only (`[exec] bool_returns = false` in the configuration)')
    x.add_argument('--returns', action='append', metavar='NAME=V[/V...]', help='what a call out returns (repeatable)'); x.add_argument('--nargs', action='append', metavar='NAME=N', help='argument words of a call out (repeatable)')
    x.add_argument('--dump', action='append', metavar='NAME:ARG:LEN', help='also compare LEN bytes at pointer argument ARG of the calls to NAME (a buffer on the stack; repeatable)')
    x.add_argument('--stop-at', action='append', metavar='NAME[:N]', help='end the run at the N-th call of NAME (default the first) as if the function returned there - for a function that never returns (a main loop: --stop-at sleep:1; repeatable)')
    x.add_argument('--heap', metavar='SIZE', help='heap of the emulator in bytes, with k / M / G (default [exec] heap, else 8M) - for a function that allocates more')
    x.add_argument('--ret', choices=['auto', 'r0', 'r0r1', 'd0', 's0', 'none'], help='where the function returns its value (default auto: prototype, else what its code sets)')
    x.add_argument('--strict', action='store_true', help='record every call as an event, also the modelled library functions (strlen, memcpy ...)')
    x.add_argument('--hook', action='append', metavar='[NAME[,NAME...]=]FILE', help='Python file with setup(E, world) / args(E, world) / rets(E, world) / observe(E, world), laid over the functions it is for - those named in front of `=` (patterns; `*` = all that run), else those its HOOK_FOR = [...] names, else the functions named on the command line; every other function keeps its registered driver (repeatable)'); x.add_argument('--hook-arg', action='append', metavar='KEY=VALUE', help='an entry of the dict HOOK the hook file sees (repeatable)'); x.add_argument('--model', action='append', help='optional library models: cow-string (repeatable)')
    x.add_argument('--show', type=int, help='differences to print per function (default 2)'); x.add_argument('--trace', action='store_true', help='print the whole event lists of the first difference (or of the first world)')
    x.add_argument('--build', action='store_true', help='rebuild the copy'); x.add_argument('--no-build', action='store_true', help='use the copy even when it is stale'); x.add_argument('-v', action='store_true', help='also the symbols, argument specification and cut reasons')
    x = sp.add_parser('export', help='export a snapshot of per-target state, attempt history and patterns'); x.add_argument('targets', nargs='*'); x.add_argument('-o', help='file (.json or .json.gz)'); x.add_argument('--no-attempts', action='store_true')
    x = sp.add_parser('import', help='import a snapshot (merge)'); x.add_argument('file'); x.add_argument('targets', nargs='*'); x.add_argument('--replace', action='store_true', help='delete the existing rows of those targets first'); x.add_argument('--dry-run', action='store_true')
    x = sp.add_parser('contracts', help='generate the command list and I/O contract document (docs/commands.md)'); x.add_argument('--write', action='store_true', help='update the document'); x.add_argument('--check', action='store_true', help='is the document up to date')
    x.add_argument('--file', help='document to write the reference into (default docs/commands.md)')
    x = sp.add_parser('scrub-list', help='build a forbidden-word list from original binaries (symbols, strings of 4+ characters, DWARF names / paths)'); x.add_argument('inputs', nargs='+', help='ELF files or directories')
    x.add_argument('-o', help='list file (standard output when omitted)'); x.add_argument('--min', type=int, default=4, help='minimum word length (default 4)'); x.add_argument('--add', action='append', help='word to add to the list (repeatable; i:substring w:word p:phrase, no prefix = i)'); x.add_argument('--add-file', action='append', help='file with one word to add per line')
    x.add_argument('--keep-common', action='store_true', help='do not drop common words (C standard names, English words, ...)'); x.add_argument('--common', action='append', help='reference text of common words (files / directories: system headers, dictionaries, ...; repeatable)')
    x = sp.add_parser('scrub-check', help='forbidden-word check: do directories / files contain forbidden words (pre-publication check)'); x.add_argument('paths', nargs='+'); x.add_argument('--words', help='forbidden-word list file (default: [scrub] words of the configuration)')
    x.add_argument('--top', type=int, default=40, help='number of rows in the file table'); x.add_argument('--show', type=int, default=6, help='number of words shown per file'); x.add_argument('--exclude', action='append', help='path pattern to leave out of the check (repeatable)')
    x.add_argument('--allow', action='append', help='word to allow (repeatable; added to [scrub] allow of the configuration and the packaged allow list)'); x.add_argument('--no-default-allow', action='store_true', help='do not use the packaged allow list (knowledge/scrub_allow.toml)')
    x = sp.add_parser('env', help='build environment of an original: detect <ELF...> | dockerfile <ELF|detect.json> | verify <target...>')
    x.add_argument('op', choices=['detect', 'dockerfile', 'verify']); x.add_argument('args', nargs='+', help='ELF files (detect, dockerfile) or configured targets (verify)')
    x.add_argument('--fast', action='store_true', help='detect: skip the DIE walk (no --gc-sections / optimisation-shape evidence)'); x.add_argument('-w', action='store_true', help='detect: do not shorten values and evidence')
    x.add_argument('-o', help='detect: also write the result as JSON; dockerfile: write the draft to this file'); x.add_argument('--cu', help='verify: compile this CU instead of the shortest one')
    x = sp.add_parser('variants', help='compile hand-written source variants (a specification file: name -> text replacements in the sources) in copies and tabulate per variant the grade, diff line count, branch targets and line rows (line, discriminator, statement flag - as `apply-patch` counts them) of the watched functions, what else changed and which variants are the same code with the same rows')
    x.add_argument('target'); x.add_argument('spec', nargs='?', help='specification: a .py file (FILE, BASE, VARIANTS = {name: [(old, new) | (file, old, new)]}, FUNCS, CU, ENCODING, DUMP - read in upper case exactly, every other name of the file is its own; helpers recoder.variants.grid / insert_each / types) or a .json file with the same names (lower case too). Not needed with --types')
    x.add_argument('--types', action='append', metavar='FUNCTION', help='make the type variants of these functions (repeatable, comma separated; names as in the source or symbols, `file.c:name` when several files define the name): every declaration of an integer type - return type with its prototypes, parameters (C), locals, for-declarations, casts - gets the other types of its width (int <-> long <-> unsigned int <-> unsigned long on a 32-bit target), one site per variant. With a specification file: on top of its BASE, next to its VARIANTS')
    x.add_argument('--kinds', metavar='LIST', help='--types: the sites to vary, of ret,param,local,cast (default: all)'); x.add_argument('--to', choices=['width', 'sign', 'both', 'all'], help='--types: the alternatives - width = the other spelling of the same signedness (int <-> long), sign = the other signedness (int <-> unsigned int), both (default), all = every other type of the width')
    x.add_argument('--alias', action='append', metavar='NAME=TYPE', help='--types: a typedef of the project that stands for an integer type (repeatable), e.g. --alias u32="unsigned int"; size_t, ssize_t, int32_t, uint32_t are known')
    x.add_argument('--combine', action='append', metavar='line|K', help='--types: besides one site per variant, combinations of sites - `line`: every combination of the types of the variables one source line declares (`int n; long kind; unsigned int raw;` - two or more of them at once; with --to all the full grid of the line), a number K: every combination of two .. K sites of the whole sweep. Repeatable / comma separated (`--combine line,2`). A combination is named by its parts: f.L10.kind.uint+L10.raw.int')
    x.add_argument('--callees', nargs='?', type=int, const=1, default=0, metavar='N', help='--types: also the return type (with its prototypes) and the parameters of the functions the named ones call, as far as they are defined in the same file or in a header - N levels deep (default 1). The type a callee returns, and the parameter types of an inlined callee, are types of the caller\'s code: `<callee>.ret.<type>`, `<callee>.arg.<name>.<type>`. The watched functions stay the named ones; --with <callee variant> sweeps the caller again on top of it')
    x.add_argument('--limit', type=int, metavar='N', help='--types: the most variants one sweep makes (default 2000): combinations multiply')
    x.add_argument('--with', dest='with_', metavar='NAMES', help='make these variants (comma separated; of the specification or of --types) part of BASE and try the others on top of them: the next step after a variant that helped')
    x.add_argument('--emit', metavar='FILE', help='--types: also write the variants as a specification file (Python) to edit and combine by hand')
    x.add_argument('--fn', action='append', help='function to watch (repeatable; default: FUNCS of the specification, else the functions the edits touch)'); x.add_argument('--cu', action='append', help='CU to compile (repeatable; default: CU of the specification, else the CUs of the edited files)')
    x.add_argument('-j', type=int, default=8); x.add_argument('--only', action=_Joined, const=',', metavar='NAMES', help='only these variants: comma separated, the option may be given several times, and a value that is no name of a variant and holds `*`, `?` or `[` is a pattern over the names (`--only "num_*,g[12]?"`; quote it for the shell). --list takes it too. A variant that --with made part of BASE is answered by the line (BASE): `--with X --only X` shows what X alone does, `--with X --only Y` tries Y on top of X'); x.add_argument('--keep', metavar='DIR', help='leave every variant in DIR/<name>/: the edited source files (a directory `apply-patch` takes), the compiled <CU>.o, the dump files of its compiler options and the output of the compiler (<CU>.log) - and the current sources compiled the same way in DIR/_base/')
    x.add_argument('--dump', metavar='OPTIONS', action=_Joined, const=' ', help="compiler options for every compile, the baseline too (instead of DUMP of the specification) - dump options such as '-fdump-tree-optimized -fdump-rtl-expand': with --keep the dump files are left next to each <CU>.o. The option may be given several times (the options add up). -save-temps / -save-temps=obj: the <CU>.s, .i / .ii of the driver are left there too"); x.add_argument('--rows', action='store_true', help='name the line rows of the watched functions below each variant: what the original has more of / fewer of, and what the variant lost or gained against the baseline. Below a variant only the functions whose rows are not those of the baseline are named (the line of the baseline has the others); --rows-all names every watched function below every variant'); x.add_argument('--rows-all', dest='rows_all', action='store_true', help='--rows, and below every variant every watched function - also those whose rows are the baseline\'s')
    x.add_argument('--full', choices=['none', 'best', 'all'], default='none', help='also run the full build in a copy for the variants judged match / better (best) or for all that compile (all): total matches, line, num, size, IDENTICAL')
    x.add_argument('--link', choices=['auto', 'all', 'none'], default='auto', help='the link check: build the whole target in a copy and compare the linked file with that of the original and of the current sources - the size of `.text`, filesz / memsz of the LOAD segments and where the later ones begin, the size of the file. auto (the default): the variants judged match / better / mixed / suspect; all: every variant that compiles; none: no link check. The figures are taken apart per function (code, unwind entry, line program) and per section, and a variant is held to the parts it alters: one that moves such a part away from the original says LINK AWAY and is `mixed` instead of match / better (the cells of the functions do not show it: 4 bytes closer in one function can be 8 bytes further in `.text` by the padding behind it); a figure that ends further only by functions the variant does not alter is not held against it. One build per variant (what `recoder verify` takes), up to -j at a time, cached per source text; progress on stderr')
    x.add_argument('--keep-linked', action='store_true', help='with --keep DIR: also leave the linked file of every variant the link check (or --full) builds in DIR/<name>/<product>, and that of the current sources in DIR/_base/ - the files `recoder exec <unit> --rebuilt <file> <function...>` runs; the table ends with their paths. The link check builds the variants judged match / better / mixed / suspect (`--link all`: every variant that compiles); a link result of the cache is used only while its file is there')
    x.add_argument('--exec', dest='exec_', nargs='?', type=int, const=0, metavar='WORLDS', help='run the behaviour comparison on the linked file of every variant the link check builds, and of the current sources (recoder exec: the watched functions in the emulator on the same inputs, original against the linked file; WORLDS per function, default [exec] worlds; -j processes): a line ends in `exec: no difference in N function(s), W worlds` or `EXEC DIFFERS: f K of W worlds` with `(not in the baseline: f)` / `(as the baseline)`. Not part of the verdict. The linked files are left in --keep DIR with --keep-linked, else removed')
    x.add_argument('--exec-time', dest='exec_time', type=int, metavar='S', help='--exec: seconds per function, 0 = no limit (default `time` of [exec], 60). The time limit is the one bound that ends a run before its worlds - the line then says `W of N worlds (time limit S s: ...)`')
    x.add_argument('--sort', action='store_true', help='best first instead of the order of the specification'); x.add_argument('-q', action='store_true', help='leave out the variants that change nothing')
    x.add_argument('--list', action='store_true', help='only check that the edits fit the sources and list the variants (nothing is compiled); with --only: the variants it names')
    x.add_argument('--tsv', action='store_true', help='print the result as tab separated lines with the same columns on every line instead of the text table - variant, judge, same_as, cu, dcu, function, grade, d, bt, osize, rsize, rows, scopes, num, drows, dline, dscopes, link, sha256, why; one line per variant and watched function, `-` where a cell does not apply (the text table leaves d / bt / sizes out for a function that matches; --json has everything)')
    x = sp.add_parser('bbro', help='the block order of a function as GCC lays it out (bb-reorder: find_traces + connect_traces), simulated from a bbro dump - GCC 4.6: -fdump-rtl-bbro (<source>.206r.bbro), GCC 4.7 and later (4.9, 5): -fdump-rtl-bbro-details-blocks (<source>.NNNr.bbro; the plain dump of these compilers has no blocks and edges); `recoder variants --dump=<option> --keep DIR` leaves one per variant: without options the replay check - does the simulator give the order the compiler wrote into the dump - for the functions named (none: all of the dump); --blocks: the blocks with their frequencies, sizes, source lines and edges (what the numbers of --freq / --prob name; GCC 4.7+: next to bb N the number #M the block carries in the block listing of the dump, where the pass has renumbered the blocks in the final order - `basic block M` and its pred / succ lines there); --freq: the order with other block frequencies (what a change of a branch probability or a dead guard would do to the layout); --prob: with other edge probabilities, and the block frequencies that follow from them (an edge keeps its source block\'s frequency x the new probability - what --freq alone cannot say: --freq moves every edge of a block alike); --against: the frequencies and edge probabilities of a really compiled variant put into the base graph - is the simulated order the variant\'s real order (the check of the simulator against real compiles)')
    x.add_argument('dump', help='the bbro dump of the base'); x.add_argument('funcs', nargs='*', help='function symbols as the dump names them (`;; Function ... (symbol)` / `(symbol, funcdef_no=...)`); none: every function of the dump')
    x.add_argument('--freq', action='append', metavar='BB=F[,BB=F...]', help='what-if: the frequency F for block BB (block numbers as in `Final order:`; repeatable), or BB=xK for K times its frequency in the dump (126=x2.4) - the frequency of an edge follows its source block (frequency x probability), as in the compiler')
    x.add_argument('--prob', action='append', metavar='SRC-DST=P[,...]', help='what-if: the probability P in per cent of the edge from block SRC to block DST (repeatable; dumps of GCC 4.6 and of 4.7 and later); the other edges of SRC share the rest. The block frequencies that follow from the new probabilities are estimated and put in as well (the flow through the graph, scaled to the frequencies of the dump); a --freq for the same block goes before the estimate')
    x.add_argument('--no-flow', action='store_true', help='--prob: only the probabilities, the block frequencies stay those of the dump (and of --freq)')
    x.add_argument('--blocks', action='store_true', help='list the blocks of the functions in the final order of the dump: frequency, size in bytes (what the log of the pass names, else an estimate from the insn patterns), source lines, successors with their probabilities; GCC 4.6: the insns of each entry are read from the RTL listing as the dump itself pairs it (the second `Reordered sequence:`) - an entry the cleanup merged into another block, a jump or a block of one jump the pass put behind it, an entry the cleanup removed are marked')
    x.add_argument('--against', metavar='DUMP', help='the bbro dump of a variant that was really compiled: its block frequencies and edge probabilities are put into the base graph and the simulated order compared with its real one; blocks of the variant that carry other numbers are paired by the shape of the graph. A miss says what it stands on (is the own dump of the variant replayed?)')
    x.add_argument('--show', type=int, default=8, help='blocks to print around the first place two orders differ (default 8)')
    x = sp.add_parser('containers', help='Docker containers started below recoder commands are named <prefix><session>_<pid>[_<n>] (prefix: RECODER_CONTAINER_PREFIX, default recoder_): list them / rm those a recoder process that is gone left behind / run -- <command...> with the naming in force for every `docker run` below it')
    x.add_argument('op', nargs='?', default='list', choices=['list', 'rm', 'run']); x.add_argument('args', nargs='*', help='run: the command and its arguments (behind `--`)')
    x.add_argument('--prefix', help='the prefix to list / remove / name with (default: RECODER_CONTAINER_PREFIX, else recoder_)'); x.add_argument('--force', action='store_true', help='rm: also the containers of recoder processes that are still running')
    x = sp.add_parser('wait', help='wait until processes have ended: --pid PID..., and / or the other recoder commands whose arguments contain every WORD (`recoder wait status`), or every other recoder command (--any). A WORD is no process: words that name no recoder command, no target and no build unit of the configuration and that no running recoder command carries (`recoder wait x7.py`) are an error with the usage (exit code 2), and `[wait] words = false` of the configuration / RECODER_WAIT_WORDS=0 refuses every WORD; a --pid that is not running is said at once as ended already (`gone[]`). recoder commands are found by their own argument vector, not by a pattern over command lines (a `pgrep -f` loop also finds the shell that runs it and never ends). Without arguments: list the recoder commands that run')
    x.add_argument('words', nargs='*', metavar='WORD', help='wait for the recoder commands whose arguments contain every WORD (e.g. `status`, `probe demo`)'); x.add_argument('--pid', type=int, action='append', help='wait for this process (repeatable; any process)')
    x.add_argument('--any', action='store_true', help='wait for every other recoder command'); x.add_argument('--timeout', type=float, default=3600, help='give up after this many seconds with exit code 3 (default 3600; 0 = no limit) - then run the same wait again. Where a foreground command is moved to the background after some time (an agent harness), keep one wait below that time - e.g. --timeout 150 for a limit of 180 s, one wait per command line - or set `[wait] limit` in the configuration / RECODER_WAIT_LIMIT, which ends every wait after that many seconds at the latest'); x.add_argument('--interval', type=float, default=2, help='seconds between two looks (default 2)')
    x.add_argument('--mine', action='store_true', help='WORD / --any: only the commands of this session - those whose environment has the same RECODER_CONTAINER_PREFIX as this one. Without it a WORD also matches the same command of another session (another agent that runs `recoder status` on another target): name the target in the words, or use --mine. `[wait] mine = true` of the configuration / RECODER_WAIT_MINE=1 makes it the default'); x.add_argument('--all', action='store_true', help='WORD / --any: the commands of every session (when --mine is the default)')
    x = sp.add_parser('help', help='the short help: `recoder help` - one line per command; `recoder help <command>` - what the command does in a sentence, its usage and one line per option (`recoder <command> --help` prints the whole text)'); x.add_argument('command', nargs='?', help='the command to describe'); x.add_argument('--width', type=int, default=110, help='characters of an option description (default 110; 0 = whole)')
    x = sp.add_parser('selftest', help='self-test: pattern registration, example variants, package tests (fixtures, example project, MCP), project regression tests; without a project configuration it runs on a scratch copy of the example project'); x.add_argument('-v', action='store_true')
    x.add_argument('--no-toolchain', action='store_true', help='skip the tests that compile (they need the Docker image of the example project)')
    x = sp.add_parser('mcp', help='MCP server over stdio: the tools status, fcmp, lint, search_patterns, env_detect, probe, submit_patch (each returns the --json document of its command)')
    x.add_argument('--config', help='project configuration for the tool calls (default: RECODER_CONFIG / recoder.toml found from the current directory)'); x.add_argument('--timeout', type=int, default=3600, help='seconds one tool call may run')
    x.add_argument('--tools', action='store_true', help='print the tool definitions as JSON and exit')
    return ap

def _first_sentence(s, n=110):
    """The first sentence of a help text, cut to n characters (0: whole) at a word."""
    s = ' '.join((s or '').split()); t = s
    for m in re.finditer(r'(?<=[a-z0-9\)`\]\'"])(\. |; | - |: )', s):
        if m.start() >= 25 and s[:m.start()].count('(') == s[:m.start()].count(')'): t = s[:m.start()]; break      # (a short head - `WORD / --any:` - is no sentence; a break inside brackets is none either)
    if n and len(t) > n: t = t[:n].rsplit(' ', 1)[0] + ' ...'
    return t

def short_help(command=None, width=110):
    """The lines of `recoder help [command]`: without a command one line per command (its name and the first sentence of
    its help); with one the first sentence, the usage and one line per option (the first sentence of each, cut to width).
    Made from the argparse definitions, like the generated reference. Unknown command: SystemExit."""
    from . import contracts
    cs = contracts.commands(build_parser())
    if not command:
        w = max(len(c[0]) for c in cs)
        return ['recoder commands (recoder help <command>: usage and options in short; recoder <command> --help: the whole text; --brief / RECODER_BRIEF=1: short output)'] + ['  %-*s  %s' % (w, n, _first_sentence(h, width)) for n, h, u, o in cs]
    c = next((x for x in cs if x[0] == command), None)
    if c is None:
        import difflib
        near = difflib.get_close_matches(command, [x[0] for x in cs], 3, 0.5)
        raise SystemExit('recoder help: no command %s%s (recoder help lists them)' % (command, ' - did you mean %s?' % ', '.join(near) if near else ''))
    n, h, u, opts = c
    L = ['recoder %s: %s' % (n, _first_sentence(h, max(width * 2, 220) if width else 0)), 'usage: ' + (u if (not width or len(u) <= 4 * width) else u[:4 * width].rsplit(' ', 1)[0] + ' ...')]
    w = min(max([len(f) for f, _ in opts] + [4]), 28)
    for f, d in opts: L.append('  %-*s  %s' % (w, f, _first_sentence(d.replace('\\|', '|'), width)))
    cx = contracts.CONTRACTS.get(n)
    if cx: L.append('exit codes: %s' % _first_sentence(cx[3], 0))
    L.append('(the whole text: recoder %s --help; the reference with the JSON keys: docs/commands.md)' % n)
    return L

def p_help(a):
    """`recoder help [command]`: the short help (short_help)."""
    L = short_help(a.command, a.width)
    for l in L: print(l)
    return dict(command=a.command, lines=L)

def p_init(a):
    from . import seed; seed.seed(db()); n = db().execute('select count(*) from patterns').fetchone()[0]; print('patterns %d' % n); return dict(patterns=n)

NOCFG = ('cmp', 'why', 'lint', 'exec', 'contracts', 'scrub-list', 'scrub-check', 'env', 'selftest', 'mcp', 'containers', 'wait', 'bbro', 'dies', 'early', 'help')          # commands that run without a project configuration (+ `pat search`)

VARIANT_FLAGS = ('--json', '--no-evidence', '--fn', '--cu', '-j', '--only', '--keep', '--dump', '--rows', '--rows-all', '--full', '--link', '--sort', '-q', '--list', '--tsv', '--brief', '-h', '--help', '--types', '--kinds', '--to', '--alias', '--with', '--emit', '--keep-linked', '--exec', '--exec-time')

TARGET_CMDS = ('fn', 'todo', 'log', 'note', 'scan', 'run', 'show', 'verify', 'apply', 'apply-patch', 'rescore', 'isolate', 'probe', 'variants', 'audit', 'prov', 'export', 'import', 'crossport')      # commands whose targets are search targets
UNIT_CMDS = ('status',)                                           # ... build units (cmp, why, lint, dies, exec read a unit, a CU or a file themselves: _cmp_unit)

def _target_names(a, cfg):
    """One way to name a target for every command: the name of the configuration, the label of its build unit or the file
    name of its original / product (`prog.exe` for `prog`; core.target_key, core.unit_key) - what `why` and `cmp` took
    already. The names of a.target / a.targets / a.to / a.sources that are no names of the configuration and stand for one
    are replaced by it; a name that stands for nothing is left for the command to report."""
    if a.cmd not in TARGET_CMDS and a.cmd not in UNIT_CMDS: return
    key = core.unit_key if a.cmd in UNIT_CMDS else core.target_key
    fix = lambda n: (key(n) or n) if isinstance(n, str) else n
    if isinstance(getattr(a, 'target', None), str) and a.cmd != 'crossport': a.target = fix(a.target)
    for k in ('targets', 'sources'):
        v = getattr(a, k, None)
        if isinstance(v, (list, tuple)) and a.cmd != 'pat': setattr(a, k, [fix(n) for n in v])
    if a.cmd == 'crossport' and isinstance(getattr(a, 'to', None), str): a.to = ','.join(fix(n) for n in a.to.split(','))

def _passes_output(a):
    """A command whose --json form passes the output of a command it runs on to standard error as it comes, instead of
    keeping it in the document: `containers run -- <command>` (the document on standard output stays the only thing there)."""
    return a.cmd == 'containers' and getattr(a, 'op', None) == 'run'

def parse_command(argv=None):
    """The command line -> (parser, arguments). `exec <original> --rebuilt X function ...`: names behind an option are functions too
    (the parser alone takes positional arguments in one run only)."""
    argv = list(sys.argv[1:] if argv is None else argv)
    for i in range(len(argv) - 2, -1, -1):                # `--dump -fdump-...`: a value that starts with a dash is the value all the same (the parser alone wants `--dump=-fdump-...`)
        if argv[i] == '--dump' and 'variants' in argv[:i] and argv[i + 1].startswith('-') and argv[i + 1] not in VARIANT_FLAGS: argv[i:i + 2] = ['--dump=' + argv[i + 1]]
        if argv[i] == '--exec' and ('variants' in argv[:i] or 'apply-patch' in argv[:i]) and not argv[i + 1].isdigit(): argv[i] = '--exec=0'      # (`--exec <something that is no number of worlds>`: the option without a value, the next word is its own)
    ap = build_parser(); a, extra = ap.parse_known_args(argv)
    if extra:
        if getattr(a, 'cmd', None) == 'exec' and not any(x.startswith('-') for x in extra): a.funcs = list(a.funcs) + extra
        elif getattr(a, 'cmd', None) == 'variants' and a.spec is None and len(extra) == 1 and not extra[0].startswith('-'): a.spec = extra[0]      # `variants <target> --keep DIR spec.py`: the specification behind options (it is optional, so the parser alone takes it only next to the target)
        else: ap.error('unrecognized arguments: %s' % ' '.join(extra))
    return ap, a

def main(argv=None):
    from . import report
    ap, a = parse_command(argv)
    if a.cmd is None: ap.print_help(); return
    if getattr(a, 'brief', False): os.environ['RECODER_BRIEF'] = '1'      # (what the modules that print legends look at: report.brief())
    from .toolchain import containers                    # every container started below this command gets a name, and what is left of them is removed when it ends
    try: containers.ensure()
    except containers.PrefixError as e: print(e, file=sys.stderr); sys.exit(2)
    if a.cmd == 'mcp':                                   # a server, not a report: standard output belongs to the protocol
        from .mcp import server
        if a.tools: print(json.dumps(server.TOOLS, indent=1, ensure_ascii=False)); return
        server.serve(config=a.config, timeout=a.timeout); return
    cfg = config.get(required=False) if (a.cmd in NOCFG or (a.cmd == 'pat' and a.op == 'search')) else config.get()
    if cfg is not None: _target_names(a, cfg)
    tgt = getattr(a, 'target', None)
    rep = report.Report(a.cmd, sys.argv[1:] if argv is None else list(argv), target=tgt if (cfg is not None and tgt in cfg.targets) else None)
    fn = globals()['p_' + a.cmd.replace('-', '_')]; ret = None; code = 0
    try:
        if a.json and _passes_output(a):                          # (`containers run`: the output of the command it runs is the point - passed on to standard error as it comes; the document alone on standard output)
            with report.capture() as buf:
                try: ret = fn(a)
                finally: rep.text = buf.getvalue().rstrip('\n').split('\n') if buf.getvalue() else []
        elif a.json:
            fds = report.FdCapture()                              # (the processes below the command write to the descriptors: kept away from the stream too)
            try:
                with report.capture(rep.stderr) as buf:           # (standard error too: the JSON document is all the command prints)
                    try: ret = fn(a)
                    finally: rep.text = buf.getvalue().rstrip('\n').split('\n') if buf.getvalue() else []
            finally:
                so, se = fds.stop(); rep.stray += so; rep.stderr += se
        else: ret = fn(a)
    except SystemExit as e:
        code = e.code if isinstance(e.code, int) else (1 if e.code else 0)
        if e.code and not isinstance(e.code, int): rep.text.append(str(e.code)) if a.json else print(e.code, file=sys.stderr)
        rep.ok = code == 0
    if isinstance(ret, dict) and ret.get('_exit'): code = ret['_exit']
    rep.exit = code; rep.ok = rep.ok and code in (0,)
    try: report.attach(rep, a, ret)
    except Exception as e: rep.lim('coverage', 'could not assemble the evidence: %r' % (e,))
    quiet = a.no_evidence or bool(os.environ.get('RECODER_NO_EVIDENCE')) or report.brief() or a.cmd in ('pat', 'log', 'note', 'init', 'contracts', 'scrub-list', 'scrub-check', 'containers', 'wait', 'help') or (a.cmd == 'env' and a.op == 'dockerfile') or (a.cmd == 'variants' and a.list)
    sys.stdout.flush()
    rep.emit(a.json, out=sys.stderr if (a.cmd == 'verify' and not a.json) else None, quiet=quiet)
    if a.json and not _passes_output(a): sys.stdout.flush(); report.quiet_stderr()          # (nothing follows the document: what an exit handler says is dropped)
    sys.exit(code)

if __name__ == '__main__': main()
