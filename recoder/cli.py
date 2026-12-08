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
    from . import search
    r = search.verify_copy(a.target); print(json.dumps(r, ensure_ascii=False)); return dict(r)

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
    S_ = lambda x: {k: x.get(k) for k in ('match', 'line', 'numgap', 'size', 'identical')}
    print('now match %d line %d num %d size %d -> variant match %d line %d num %d size %d%s' % (
        b['match'], b['line'], b['numgap'], b['size'], v['match'], v['line'], v['numgap'], v['size'], ' IDENTICAL' if v['identical'] else ''))
    RL = dict(rows_lost=_rows_warn(b, v), rows_changed=_rows_changed(t, F0, mods, b, v), scopes=_scopes_changed(t, b, v), line_drift=_drift_warn(t, F0, mods, v))
    lw, lb, lj = search.lint_gate(b, v)
    if not _lint_ok(t, fn, a.variant, b, v, lw, lb, lj, a.force): return dict(applied=False, reason='lint-rejected', before=S_(b), after=S_(v), **RL)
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
    count and the semantic check are the gates), the ones that come closer in one line.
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
    if st['closer']: print('debug scopes closer to the original in %d function(s): %s%s' % (len(st['closer']), ', '.join('%s %d -> %d' % (nm(x), x['before'], x['after']) for x in st['closer'][:show]), ' ...' if len(st['closer']) > show else ''))
    if st['moved']: print('debug scopes changed, as far from the original as before, in %d function(s): %s%s' % (len(st['moved']), ', '.join(nm(x) for x in st['moved'][:show]), ' ...' if len(st['moved']) > show else ''))
    K = lambda x: dict(cu=x['cu'], func=x['func'], before=x['before'], after=x['after'], kinds=x['kinds'], detail=x['detail'][:12])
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

def _manual_files(t, spec, as_=None, why=None):
    """A patch file (unified diff of files in src; any path prefix) or an edited .src file / directory -> {src file name: new text},
    None when the input cannot be used (why, a dict, takes the reason and what belongs to it - patch-failed by default).
    An edited copy is known by its name: the path ends in the name of the source file it replaces (a directory: the files that are named
    like source files). as_ (--as) names that file for a copy kept under another name. An input that is neither a diff nor named like
    a source file is reported as such (name-mismatch, with the source file it is most like) instead of being handed to patch(1)."""
    import subprocess, tempfile; from . import search
    F0 = search.read_src(t); why = {} if why is None else why
    if os.path.isdir(spec):
        if as_: raise SystemExit('apply-patch: --as names the source file that one edited copy replaces - %s is a directory (its files are taken by their names)' % spec)
        if not any(os.path.exists(spec + '/' + f) for f in F0):          # nothing in it is named like a source file: not "no change"
            fs = sorted(f for f in os.listdir(spec) if os.path.isfile(spec + '/' + f) and not f.endswith(('.patch', '.diff', '.orig', '.rej')))
            if not fs: print('patch failed: the directory %s holds no file' % spec); why.update(reason='name-mismatch', input=os.path.basename(spec.rstrip('/')), closest=[]); return None
            return _name_mismatch(t, spec + '/' + fs[0], open(spec + '/' + fs[0], errors='replace').read(), F0, why,
                                  'no file of the directory %s is named like a source file of %s (%d file(s): %s%s)' % (spec, t, len(fs), ', '.join(fs[:4]), ' …' if len(fs) > 4 else ''))
        return {f: open(spec + '/' + f).read() for f in F0 if os.path.exists(spec + '/' + f) and open(spec + '/' + f).read() != F0[f]}
    txt = open(spec).read(); isd = _is_diff(txt)
    if as_:
        if isd: raise SystemExit('apply-patch: --as names the source file that an edited copy replaces - %s is a diff (its headers name the files)' % spec)
        n = _src_named(F0, as_)
        if not n:
            import difflib
            near = difflib.get_close_matches(os.path.basename(as_), list(F0), 3, 0.5); why.update(reason='name-mismatch', input=os.path.basename(spec), closest=[dict(file=f, likeness=None) for f in near])
            print('patch failed: --as %s: %s has no source file of that name (the names are those of %s%s)' % (as_, t, core.srcroot(t), ('; close names: ' + ', '.join(near)) if near else '')); return None
        return {n: txt} if txt != F0[n] else {}
    n = _src_named(F0, os.path.abspath(spec))
    if n and not txt.startswith(('--- ', 'diff ', 'Index:')):
        return {n: txt} if txt != F0[n] else {}
    if not isd: return _name_mismatch(t, spec, txt, F0, why)
    ptxt, bad = _patch_names(txt, list(F0))
    if bad: print('patch failed: not a source file of %s: %s  (the files of a patch are found by name in %s; adding or removing files is not supported)' % (t, ', '.join(bad[:8]), core.srcroot(t))); return None
    os.makedirs(search.SP, exist_ok=True); w = tempfile.mkdtemp(prefix='applypatch_', dir=search.SP)       # a directory of its own: several apply-patch runs may be under way
    try:
        for f, s_ in F0.items():
            os.makedirs(os.path.dirname(w + '/' + f), exist_ok=True); open(w + '/' + f, 'w').write(s_)
        open(w + '/.patch', 'w').write(ptxt)
        r = subprocess.run(['patch', '-p0', '--batch', '--forward', '--no-backup-if-mismatch', '-d', w, '-i', w + '/.patch'], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        if r.returncode: print('patch failed', r.stdout[-600:], r.stderr[-300:]); return None
        return {f: open(w + '/' + f).read() for f in F0 if open(w + '/' + f).read() != F0[f]}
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
    print('changed files:', ' '.join(sorted(mods)))
    from . import guards
    F0 = search.read_src(t)
    if not guards.check(F0, mods):
        _log_diag(t, resolve(t, a.func) if a.func else '(manual)', 'manual:' + (a.note or os.path.basename(a.patch))); return dict(applied=False, reason='diag-marker', files=sorted(mods))
    b = search.verify_copy(t, lint=True); v = search.verify_copy(t, mods, lint=True)
    if 'error' in v or 'error' in b:
        print('build error', v.get('error') or b.get('error')); return dict(applied=False, reason='build-error', files=sorted(mods), error=(v.get('error') or b.get('error'))[-400:], broken='edit' if 'error' not in b else 'current sources')
    S_ = lambda x: {k: x.get(k) for k in ('match', 'line', 'numgap', 'size', 'identical')}; G = {}
    RL = {}
    R_ = lambda ok, why, aft=None, **kw: dict(dict(applied=ok, reason=why, files=sorted(mods), before=S_(b), after=S_(aft or v), **RL, **kw), **({'gates': G} if strict else {}))
    print('now match %d line %d num %d size %d -> edit match %d line %d num %d size %d%s' % (
        b['match'], b['line'], b['numgap'], b['size'], v['match'], v['line'], v['numgap'], v['size'], ' IDENTICAL' if v['identical'] else ''))
    RL['rows_lost'] = _rows_warn(b, v); RL['rows_changed'] = _rows_changed(t, F0, mods, b, v); RL['scopes'] = _scopes_changed(t, b, v); RL['line_drift'] = _drift_warn(t, F0, mods, v)
    fn = resolve(t, a.func) if a.func else '(manual)'
    lw, lb, lj = search.lint_gate(b, v)
    def log(res):
        db().execute('insert into attempts(target,func,pattern,src_hash,cu_before,cu_after,result,at,lint) values(?,?,?,?,?,?,?,?,?)',
                     (t, fn, 'manual:' + (a.note or os.path.basename(a.patch)), '', b['match'], v['match'], res, core.now(), lj)); db().commit()
    if strict:
        g = guards.strict(t, F0, dict(F0, **mods), b, v)
        G.update(match_decreased=v['match'] < b['match'], lint_state=g['state'], lint_worse=[[core.base_name(f_), [list(k) for k in ks]] for f_, ks in (lw or [])],
                 illusory=g['illusory'], call_added=g['call_added'], new_match=g['new_match'], edited=g['edited'], scope_change=g['scope_change'])
    if v['match'] < b['match'] and not a.force: print('not applied (the match count drops)'); log('manual-rejected'); return R_(False, 'match-decreased')
    if a.dry_run:
        if lw:
            from . import audit
            print('semantic check: %d function(s) do not match and move away from the original semantically (a real apply would be rejected)' % len(lw))
            for f_, ks in lw[:8]: print('  %-44s %s' % (core.base_name(f_)[:44], audit.fmt_keys(ks)))
        elif lw is not None: print('semantic check: no function moved away from the original')
        if strict: print('strict checks: semantic state %s, illusory %s, calls added to unverified functions: %s' % ('available' if G['lint_state'] else 'UNAVAILABLE (would be rejected)', 'YES (would be rejected)' if G['illusory'] else 'no', ', '.join(G['call_added']) + ' (would be rejected)' if G['call_added'] else '-'))
        print('dry-run: not applied'); return dict(R_(False, 'dry-run'), lint_worse=len(lw) if lw else 0)
    if strict and not G['lint_state']:
        print('not applied (--strict): the semantic state is unavailable (%s), so the edit cannot be checked' % lj[:120]); log('manual-rejected:no-lint'); return R_(False, 'lint-unavailable')
    if not _lint_ok(t, fn, 'manual:' + (a.note or os.path.basename(a.patch)), b, v, lw, lb, lj, a.force): return R_(False, 'lint-rejected')
    if strict and G['illusory']:
        print('not applied (--strict): illusory gain - the match count rises (%d -> %d) but no edited function newly matches (newly matching: %s; edited: %s)' % (
            b['match'], v['match'], ', '.join(G['new_match']) or '-', ', '.join(G['edited']) or '-')); log('manual-rejected:illusory'); return R_(False, 'illusory')
    if strict and G['call_added']:
        print('not applied (--strict): function calls were added (%s) to code that does not match the original - behaviour may change (risky); a person checks it and applies without --strict' % ', '.join(G['call_added']))
        log('manual-rejected:call-added'); return R_(False, 'call-added')
    bak = search.backup(t); print('backup', bak)
    for f, s_ in mods.items(): open(core.srcroot(t) + '/' + f, 'w').write(s_)
    r = search.fullbuild(t, core.tdir(t))
    if 'error' in r or r['match'] < b['match']:
        _revert(t, bak, mods)
        print('reverted', r.get('error', r.get('match'))); log('manual-reverted')
        return R_(False, 'reverted', backup=bak, rebuilt=dict(error=r['error'][-400:]) if 'error' in r else S_(r))
    log('manual' + (':lint-forced' if lw else '')); print('applied: total match %d->%d, line %d->%d, num %d->%d, size %d' % (b['match'], r['match'], b['line'], r['line'], b['numgap'], r['numgap'], r['size']))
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
    from . import status
    if not a.all and not a.targets:
        rows = status.show_last()
        print(status.table(rows, a.v) if rows else 'no record - create the baseline with `recoder status --all`')
        return dict(rows=[dict(key=k, label=l, done=d, built=c['built'], sha_ok=c['sha_ok'], total=c['total'], prev=None) for k, l, d, c, p_, n_ in rows], recorded=True, no_build=True,
                    sha_ok=sum(1 for r in rows if r[3]['sha_ok']), n=len(rows), warns=[])
    rows, warns = status.run_all(a.targets or None, J=a.j, do_build=not a.no_build, record=not a.no_record)
    if not a.no_record:                               # refresh the provenance labels (prov) with the grades just computed
        try:
            from . import prov; prov.update([r[0] for r in rows], {r[0]: r[3]['funcs'] for r in rows if r[3].get('funcs')})
        except Exception as e: print('provenance update failed: %r' % (e,))
    print(status.table(rows, a.v))
    if a.v:
        for key, label, done, cur, prev, note in rows:
            for cu, fn, g, why in cur.get('bad', []): print('  %-20s %-14s %-48s %-7s %s' % (label, cu, fn[:48], g, why if g == 'align' else why[:220]))      # (the cause of an align grade is shown whole: where the shift is taken up, what it comes from)
        sl = status.scope_lines(rows)
        if sl: print('debug scopes that differ from the original (inlined call sites, lexical blocks, declaration lines, extents):'); print('\n'.join(sl))
    ok = sum(1 for r in rows if r[3]['sha_ok'])
    print('SHA identical %d / %d' % (ok, len(rows)))
    res = dict(rows=[dict(key=k, label=l, done=d, built=c['built'], sha_ok=c['sha_ok'], total=c['total'], unver=c.get('unver'), prev=(p_ or {}).get('total') if p_ else None, note=n_,
                          scopes=[dict(cu=cu, func=fn, grade=g, brief=b_, detail=det[:8]) for cu, fn, g, b_, det in (c.get('scopes') or {}).get('bad', ())]) for k, l, d, c, p_, n_ in rows],
               sha_ok=ok, n=len(rows), warns=[list(w) for w in warns], unver=sum(r[3].get('unver') or 0 for r in rows), no_build=bool(a.no_build))
    if warns:
        print('%d warning(s) (worse than the previous record, or not as expected):' % len(warns))
        for l, w in warns: print('  ! %-22s %s' % (l, w))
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
    return d

def _cmp_shown(a, x):
    """Is a function of a comparison among the rows of the result (-q leaves out the ones that match and whose debug scopes agree)?"""
    return not a.q or x['grade'] != 'match' or x.get('renum') or bool(x.get('scopes'))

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

def _cmp_names(t, syms, names):
    """The names asked for -> the function symbols they stand for among syms: the symbol itself (clone numbers aside), or its name in
    the source - `f` for `_Z1fi`, `Class::method` or `method` for a member - when the symbol itself is not there."""
    from . import fcmp, srctext
    out = []
    for n in names:
        if any(s == n or fcmp.nclone(s) == n for s in syms): out.append(n); continue
        short = lambda s: {core.base_name(s), '::'.join(srctext.cxx_parts(s) or ()), (srctext.cxx_parts(s) or [''])[-1]} - {''}
        out += [s for s in syms if n in short(s)] or [n]
    return out

def p_cmp(a):
    """The comparer (fcmp): original (target name or ELF path) against a .o - or, for a configured build unit and no .o, against every .o of
    its status build copy (rebuilt only when the copy is stale): `recoder cmp <unit> [--cu <CU>] [function...]`. The unit is given by
    its name, its label or the file name of its original; a CU name that one unit alone has stands for that unit and CU. A function
    is given by its symbol or by its name in the source."""
    from . import fcmp, scopes
    cfg = config.get(required=False); calls = a.d or a.calls or a.sites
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
                print('== %s' % cu); print(fcmp.fmt(r, v=a.v, only_bad=a.q, calls=calls, sites=a.sites))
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
            return dict(count=cnt, unver=unver, _orig=orig, _obj=None, unit=unit, objects=[os.path.basename(o) for o in objs], funcs=rows, scopes=dict(total=sct, paired=scn) if sct is not None else None)
    if a.obj is None: raise SystemExit('usage: recoder cmp <original ELF|target> <file.o> [function...]   or   recoder cmp <build unit> [--cu <CU>] [function...]')
    if a.cu: raise SystemExit('cmp: --cu belongs to the unit form (recoder cmp <build unit> --cu <CU> [function...]); with a .o the object is the CU')
    if not os.path.isfile(a.obj): raise SystemExit('cmp: no file %s - the second argument is the rebuilt .o (recoder cmp <target | original ELF> <file.o> [function...]); the .o files of a build unit are compared with recoder cmp <unit> [--cu <CU>] [function...]' % a.obj)
    orig = core.orig(a.orig) if (cfg is not None and a.orig in core.TARGETS) else a.orig
    names = _cmp_names(None, sorted({n for n, _ in fcmp.load(a.obj).func_syms()} | set(fcmp.load(orig).funcs)), a.funcs) if a.funcs else None      # (a name of the source stands for its symbol here too)
    r = fcmp.compare_obj(orig, a.obj, names, diff=a.d)
    scopes.attach(orig, a.obj, r, cache=cfg is not None, tables=_cmp_tables(a, a.funcs))
    print(fcmp.fmt(r, v=a.v, only_bad=a.q, calls=calls, sites=a.sites))
    return dict(count=r['count'], unver=r['unver'], _orig=orig, _obj=a.obj, funcs=[_cmp_row(x, full=a.sites) for x in r['funcs'] if _cmp_shown(a, x)], scopes=r.get('scopes'))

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
                        only=[int(x) for x in a.branch.split(',')] if a.branch else None, top=a.top, combos=a.combos, quick=a.quick, bisect=a.bisect)
    if a.dump or a.dump_only: res['dump'] = probe.dump(a.target, a.func, keep=a.keep)
    return res

def p_crossport(a):
    """Try a change that produced a match in one target on the same-named function of other targets (crossport.py). Applied only with --apply (the apply-patch path)."""
    import argparse; from . import crossport
    if getattr(a, 'no_lines', False) and getattr(a, 'only_lines', False): raise SystemExit('crossport: --no-lines and --only-lines exclude each other')
    res = crossport.run(a.sources or None, to=a.to.split(',') if a.to else None, funcs=a.func.split(',') if a.func else None, frm=a.frm, all_=a.all, J=a.j, maxc=a.max, limit=a.limit, any_state=getattr(a, 'any_state', False),
                        helpers=not getattr(a, 'no_helpers', False), check=not getattr(a, 'no_check', False), depth=getattr(a, 'depth', 3),
                        lines=not getattr(a, 'no_lines', False), code_stage=not getattr(a, 'only_lines', False))
    res['applied'] = []
    if a.apply:
        for x in res['found']:
            if x['judge'] != 'better': print('  skipped (%s): %s %s' % (x['judge'], x['target'], x['name'])); continue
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
    for k in ('kinds', 'to', 'alias', 'emit'):
        if getattr(a, k) and not tf: raise SystemExit('variants: --%s belongs to --types FUNCTION' % k)
    try:
        spec = V.load_spec(a.spec, need_variants=not tf) if a.spec else V.empty_spec()
        if tf or take:
            alias = {}
            for x in a.alias or ():
                if '=' not in x: raise V.SpecError('--alias NAME=TYPE (e.g. --alias u32="unsigned int"): %r' % x)
                alias[x.split('=', 1)[0].strip()] = x.split('=', 1)[1].strip()
            sw = V.with_types(t, spec, tf, kinds=[x for x in a.kinds.split(',') if x] if a.kinds else None, to=a.to or 'both', alias=alias, take=take)
            if a.emit:
                from . import typesweep
                typesweep.emit(a.emit, t, spec, sw); print('specification written: %s (%d variant(s))' % (a.emit, len(spec['variants'])), file=sys.stderr)
        if a.list:
            for n in spec.get('notes') or (): print('note: %s' % n)
            F0 = V.read_sources(t); B0, err = V.apply_edits(F0, spec['base'], spec.get('encoding')); rows = []; meta = spec.get('meta') or {}
            if err: raise V.SpecError('BASE: ' + err)
            wn = max([len(v[0]) for v in spec['variants']] + [24])
            for name, edits, extra in spec['variants']:
                G, err = V.apply_edits(B0, edits, spec.get('encoding')); rows.append(dict(name=name, ok=err is None, why=err, files=sorted(search_diff(F0, G)) if G else []))
                if name in meta: rows[-1]['types'] = meta[name]
                what = '%s   %s  →  %s' % (V._fmt_types(meta[name]), meta[name]['was'][:60], meta[name]['now'][:60]) if name in meta else '%d edit(s) in %s%s' % (len(edits), ', '.join(rows[-1]['files']) or '(nothing changes)', '  extra: ' + extra if extra else '')
                print('  %-*s %s' % (wn, name, what if err is None else 'bad: ' + err))
            print('%d variant(s), %d that do not fit%s%s' % (len(rows), sum(1 for r in rows if not r['ok']), '  (DUMP: %s)' % (a.dump if a.dump is not None else spec['dump']) if (a.dump or spec.get('dump')) else '',
                                                             '  (BASE: %d edit(s))' % len(spec['base']) if spec['base'] else ''))
            return dict(target=t, spec=a.spec, listed=rows, notes=spec.get('notes') or [], _exit=1 if any(not r['ok'] for r in rows) else 0)
        if (a.dump or spec.get('dump')) and not a.keep: print('note: dump options without --keep DIR: the dump files are made in the work copies and removed with them', file=sys.stderr)
        res = V.run(t, spec, funcs=a.fn or (), cus=a.cu or (), J=a.j, keep=a.keep, only=[x for x in a.only.split(',') if x] if a.only else None, full=a.full, dump=a.dump, taken=take)
    except V.SpecError as e: raise SystemExit('variants: %s' % e)
    for l in V.table(res, sort=a.sort, quiet=a.q, rows=a.rows): print(l)
    res['spec'] = a.spec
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
            out.append(dict(pid=int(n), ppid=int(rest[1]), cmd=next((x for x in args if not x.startswith('-')), ''), args=args, since=os.stat('%s/%s' % (root, n)).st_mtime, worker=False))
        except (OSError, ValueError, IndexError): continue
    pids = {x['pid'] for x in out}
    for x in out: x['worker'] = x['ppid'] in pids
    return sorted(out, key=lambda x: x['pid'])

def _alive(pid, root='/proc'):
    """Does process pid still run (a process that ended and waits to be collected does not)?"""
    try:
        st = open('%s/%d/stat' % (root, pid)).read(); return st[st.rindex(')') + 2:].split()[0] != 'Z'
    except (OSError, ValueError, IndexError):
        if os.path.isdir(root): return False
    try: os.kill(pid, 0); return True
    except ProcessLookupError: return False
    except OSError: return True

def p_wait(a):
    """Wait until processes have ended: the ones given by --pid, and the other recoder commands whose arguments contain every WORD
    (`recoder wait status` - a running `recoder status ...`; `recoder wait probe demo`), or every other recoder command (--any).
    recoder commands are found by their own argument vector (recoder_procs), never by a pattern over command lines; this command,
    other waits and the processes above it are left out. Without anything to wait for it lists the recoder commands that run.
    Exit 0 when they have ended (or nothing matched), 3 when --timeout seconds have passed (default 3600; 0 = no limit)."""
    import time
    me = os.getpid(); up = set(); p = me
    for _ in range(64):                                          # the processes above this one (the shell that started it)
        try: st = open('/proc/%d/stat' % p).read(); p = int(st[st.rindex(')') + 2:].split()[1])
        except (OSError, ValueError, IndexError): break
        if p <= 1: break
        up.add(p)
    words = list(a.words or ()); pids = list(a.pid or ())
    def others():
        return [x for x in recoder_procs() if x['pid'] != me and x['pid'] not in up and x['cmd'] != 'wait' and not x['worker']]
    show = lambda x: '%d  recoder %s  (%d s)' % (x['pid'], ' '.join(x['args'])[:150], max(0, time.time() - x['since']))
    if not words and not pids and not a.any:
        P = others()
        for x in P: print(show(x))
        print('%d recoder command(s) running%s' % (len(P), '' if P else ' (besides this one)'))
        if P: print('wait for them: recoder wait --pid <pid> [--pid ...] | recoder wait <word of the command line>... | recoder wait --any')
        return dict(waited=0, running=[dict(pid=x['pid'], cmd=x['cmd'], args=x['args']) for x in P], ended=[], left=[], timeout=False)
    match = lambda x: all(w in ' '.join(x['args']) for w in words)
    t0 = time.time(); first = None; seen = {}
    while True:
        cur = {x['pid']: 'recoder ' + ' '.join(x['args'])[:150] for x in (others() if (words or a.any) else []) if match(x)}
        cur.update({p: 'pid %d' % p for p in pids if p not in cur and _alive(p)})
        if first is None:
            first = dict(cur)
            for p, what in sorted(cur.items()): print('waiting for %d  %s' % (p, what))
            gone = [p for p in pids if p not in cur]
            if gone: print('not running (ended already, or no such process): %s' % ' '.join(map(str, gone)))
            sys.stdout.flush()
        seen.update(cur)
        if not cur: break
        if a.timeout and time.time() - t0 >= a.timeout:
            print('timeout after %d s - still running: %s' % (time.time() - t0, '; '.join('%d %s' % kv for kv in sorted(cur.items()))))
            return dict(waited=round(time.time() - t0, 1), ended=sorted(set(seen) - set(cur)), left=sorted(cur), timeout=True, _exit=3)
        time.sleep(max(0.2, a.interval))
    print('nothing to wait for' if not seen else 'ended after %d s: %s' % (time.time() - t0, ' '.join(map(str, sorted(seen)))))
    return dict(waited=round(time.time() - t0, 1), ended=sorted(seen), left=[], timeout=False)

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
        try: rc = subprocess.run(a.args, env=env, stdout=sys.stderr if a.json else None).returncode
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

def build_parser():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument('--json', action='store_true', help='print one JSON document only (result, evidence, limitations)')
    common.add_argument('--no-evidence', action='store_true', help="omit the 'Evidence:' / 'Limitations:' lines after the text output")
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
    x = sp.add_parser('apply', help='adopt a variant (after a full-build check)'); x.add_argument('target'); x.add_argument('func'); x.add_argument('variant')
    x.add_argument('--force', action='store_true', help='apply when match is equal even without a size / line-table gain; override the added-call and semantic (lint) rejections (the diagnostic-marker rejection cannot be overridden)')
    x = sp.add_parser('apply-patch', help='apply a manual edit (patch / .src / directory): check in a copy -> back up -> apply -> re-verify'); x.add_argument('target'); x.add_argument('patch', help='a unified diff, an edited copy of a source file (named like the file it replaces, or with --as) or a directory of such copies')
    x.add_argument('--as', dest='as_file', metavar='FILE', help='the source file that the edited copy replaces, for a copy kept under another name (not for a diff or a directory)')
    x.add_argument('func', nargs='?'); x.add_argument('--note'); x.add_argument('--dry-run', action='store_true'); x.add_argument('--force', action='store_true', help='override the match-drop and semantic (lint) rejections (never the diagnostic-marker rejection or the final revert)')
    x.add_argument('--strict', action='store_true', help='no --force; also reject when the semantic state is unavailable, when the gain is illusory (no edited function newly matches) and when calls were added to a function that does not match (what the MCP tool submit_patch uses)')
    x = sp.add_parser('rescore', help='score one variant again with illusory-match detection'); x.add_argument('target'); x.add_argument('func'); x.add_argument('variant')
    x = sp.add_parser('status', help='build all units, record SHA and grades (--all); without arguments show the last record'); x.add_argument('targets', nargs='*')
    x.add_argument('--all', action='store_true'); x.add_argument('-j', type=int, default=8); x.add_argument('-v', action='store_true')
    x.add_argument('--no-build', action='store_true', help='only compare the existing products of the copy'); x.add_argument('--no-record', action='store_true')
    x = sp.add_parser('cmp', help='the comparer fcmp: <target|original ELF> <file.o> [function...], or <build unit> [--cu <CU>] [function...] (the .o files of its status build copy; the unit by its name, its label or the file name of its original - a CU name that one unit alone has stands for both)'); x.add_argument('orig', help='a build unit (unit form), or a target / the path of the original ELF (with a .o)'); x.add_argument('obj', nargs='?', help='the rebuilt .o (in the unit form: the first function)'); x.add_argument('funcs', nargs='*', help='functions: the symbol, or the name in the source (f, Class::method)')
    x.add_argument('--cu', action='append', help='unit form: only this CU of the unit (repeatable)')
    x.add_argument('-v', action='store_true'); x.add_argument('-q', action='store_true', help='omit matches (a matching function whose debug scopes differ is kept)'); x.add_argument('-d', action='store_true', help='diff line counts: dN instructions that differ, btN branch targets that differ (the same instructions in another block order: d0 with bt > 0 is not alignment), poolN literal loads in another pool slot; also what --calls shows'); x.add_argument('--build', action='store_true', help='unit form: rebuild the copy first')
    x.add_argument('--calls', action='store_true', help='below each function whose scope tree in the debug information differs (the <calls N ...> behind its grade): the inlined call sites whose call line (DW_AT_call_line), order or nesting differs - original against rebuild, with the callee -, lexical blocks, declaration lines and extents. Where the bytes of the function are the same the sites are paired by the offset their code begins at (`call line <callee> +0x<offset> original L | rebuilt L`: the call line the original has at that very call), else by their order')
    x.add_argument('--sites', action='store_true', help='--calls without a cut, and below it the whole table of the entries of each function that differs (of every function asked for by name): each inlined call site and lexical block of both sides - place in the order of each side (o# / r#), offset, nesting, callee, call line of the original | of the rebuild - paired by offset where the bytes are the same, else by order')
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
    x.add_argument('--with', dest='with_', metavar='NAMES', help='make these variants (comma separated; of the specification or of --types) part of BASE and try the others on top of them: the next step after a variant that helped')
    x.add_argument('--emit', metavar='FILE', help='--types: also write the variants as a specification file (Python) to edit and combine by hand')
    x.add_argument('--fn', action='append', help='function to watch (repeatable; default: FUNCS of the specification, else the functions the edits touch)'); x.add_argument('--cu', action='append', help='CU to compile (repeatable; default: CU of the specification, else the CUs of the edited files)')
    x.add_argument('-j', type=int, default=8); x.add_argument('--only', help='only these variants (comma separated). A variant that --with made part of BASE is answered by the line (BASE): `--with X --only X` shows what X alone does, `--with X --only Y` tries Y on top of X'); x.add_argument('--keep', metavar='DIR', help='leave every variant in DIR/<name>/: the edited source files (a directory `apply-patch` takes), the compiled <CU>.o, the dump files of its compiler options and the output of the compiler (<CU>.log) - and the current sources compiled the same way in DIR/_base/')
    x.add_argument('--dump', metavar='OPTIONS', help="compiler options for every compile, the baseline too (instead of DUMP of the specification) - dump options such as '-fdump-tree-optimized -fdump-rtl-expand': with --keep the dump files are left next to each <CU>.o"); x.add_argument('--rows', action='store_true', help='name the line rows of the watched functions below each variant: what the original has more of / fewer of, and what the variant lost or gained against the baseline')
    x.add_argument('--full', choices=['none', 'best', 'all'], default='none', help='also run the full build in a copy for the variants judged match / better (best) or for all that compile (all): total matches, line, num, size, IDENTICAL')
    x.add_argument('--sort', action='store_true', help='best first instead of the order of the specification'); x.add_argument('-q', action='store_true', help='leave out the variants that change nothing')
    x.add_argument('--list', action='store_true', help='only check that the edits fit the sources and list the variants (nothing is compiled)')
    x = sp.add_parser('containers', help='Docker containers started below recoder commands are named <prefix><session>_<pid>[_<n>] (prefix: RECODER_CONTAINER_PREFIX, default recoder_): list them / rm those a recoder process that is gone left behind / run -- <command...> with the naming in force for every `docker run` below it')
    x.add_argument('op', nargs='?', default='list', choices=['list', 'rm', 'run']); x.add_argument('args', nargs='*', help='run: the command and its arguments (behind `--`)')
    x.add_argument('--prefix', help='the prefix to list / remove / name with (default: RECODER_CONTAINER_PREFIX, else recoder_)'); x.add_argument('--force', action='store_true', help='rm: also the containers of recoder processes that are still running')
    x = sp.add_parser('wait', help='wait until processes have ended: --pid PID..., and / or the other recoder commands whose arguments contain every WORD (`recoder wait status`), or every other recoder command (--any). recoder commands are found by their own argument vector, not by a pattern over command lines (a `pgrep -f` loop also finds the shell that runs it and never ends). Without arguments: list the recoder commands that run')
    x.add_argument('words', nargs='*', metavar='WORD', help='wait for the recoder commands whose arguments contain every WORD (e.g. `status`, `probe demo`)'); x.add_argument('--pid', type=int, action='append', help='wait for this process (repeatable; any process)')
    x.add_argument('--any', action='store_true', help='wait for every other recoder command'); x.add_argument('--timeout', type=float, default=3600, help='give up after this many seconds with exit code 3 (default 3600; 0 = no limit)'); x.add_argument('--interval', type=float, default=2, help='seconds between two looks (default 2)')
    x = sp.add_parser('selftest', help='self-test: pattern registration, example variants, package tests (fixtures, example project, MCP), project regression tests; without a project configuration it runs on a scratch copy of the example project'); x.add_argument('-v', action='store_true')
    x.add_argument('--no-toolchain', action='store_true', help='skip the tests that compile (they need the Docker image of the example project)')
    x = sp.add_parser('mcp', help='MCP server over stdio: the tools status, fcmp, lint, search_patterns, env_detect, probe, submit_patch (each returns the --json document of its command)')
    x.add_argument('--config', help='project configuration for the tool calls (default: RECODER_CONFIG / recoder.toml found from the current directory)'); x.add_argument('--timeout', type=int, default=3600, help='seconds one tool call may run')
    x.add_argument('--tools', action='store_true', help='print the tool definitions as JSON and exit')
    return ap

def p_init(a):
    from . import seed; seed.seed(db()); n = db().execute('select count(*) from patterns').fetchone()[0]; print('patterns %d' % n); return dict(patterns=n)

NOCFG = ('cmp', 'lint', 'exec', 'contracts', 'scrub-list', 'scrub-check', 'env', 'selftest', 'mcp', 'containers', 'wait')          # commands that run without a project configuration (+ `pat search`)

VARIANT_FLAGS = ('--json', '--no-evidence', '--fn', '--cu', '-j', '--only', '--keep', '--dump', '--rows', '--full', '--sort', '-q', '--list', '-h', '--help', '--types', '--kinds', '--to', '--alias', '--with', '--emit')

def parse_command(argv=None):
    """The command line -> (parser, arguments). `exec <original> --rebuilt X function ...`: names behind an option are functions too
    (the parser alone takes positional arguments in one run only)."""
    argv = list(sys.argv[1:] if argv is None else argv)
    for i in range(len(argv) - 2, -1, -1):                # `--dump -fdump-...`: a value that starts with a dash is the value all the same (the parser alone wants `--dump=-fdump-...`)
        if argv[i] == '--dump' and 'variants' in argv[:i] and argv[i + 1].startswith('-') and argv[i + 1] not in VARIANT_FLAGS: argv[i:i + 2] = ['--dump=' + argv[i + 1]]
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
    from .toolchain import containers                    # every container started below this command gets a name, and what is left of them is removed when it ends
    try: containers.ensure()
    except containers.PrefixError as e: print(e, file=sys.stderr); sys.exit(2)
    if a.cmd == 'mcp':                                   # a server, not a report: standard output belongs to the protocol
        from .mcp import server
        if a.tools: print(json.dumps(server.TOOLS, indent=1, ensure_ascii=False)); return
        server.serve(config=a.config, timeout=a.timeout); return
    cfg = config.get(required=False) if (a.cmd in NOCFG or (a.cmd == 'pat' and a.op == 'search')) else config.get()
    tgt = getattr(a, 'target', None)
    rep = report.Report(a.cmd, sys.argv[1:] if argv is None else list(argv), target=tgt if (cfg is not None and tgt in cfg.targets) else None)
    fn = globals()['p_' + a.cmd.replace('-', '_')]; ret = None; code = 0
    try:
        if a.json:
            with report.capture() as buf:
                try: ret = fn(a)
                finally: rep.text = buf.getvalue().rstrip('\n').split('\n') if buf.getvalue() else []
        else: ret = fn(a)
    except SystemExit as e:
        code = e.code if isinstance(e.code, int) else (1 if e.code else 0)
        if e.code and not isinstance(e.code, int): rep.text.append(str(e.code)) if a.json else print(e.code, file=sys.stderr)
        rep.ok = code == 0
    if isinstance(ret, dict) and ret.get('_exit'): code = ret['_exit']
    rep.exit = code; rep.ok = rep.ok and code in (0,)
    try: report.attach(rep, a, ret)
    except Exception as e: rep.lim('coverage', 'could not assemble the evidence: %r' % (e,))
    quiet = a.no_evidence or bool(os.environ.get('RECODER_NO_EVIDENCE')) or a.cmd in ('pat', 'log', 'note', 'init', 'contracts', 'scrub-list', 'scrub-check', 'containers', 'wait') or (a.cmd == 'env' and a.op == 'dockerfile') or (a.cmd == 'variants' and a.list)
    sys.stdout.flush()
    rep.emit(a.json, out=sys.stderr if (a.cmd == 'verify' and not a.json) else None, quiet=quiet)
    sys.exit(code)

if __name__ == '__main__': main()
