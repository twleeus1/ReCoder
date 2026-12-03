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
    RL = dict(rows_lost=_rows_warn(b, v))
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

def _manual_files(t, spec):
    """A patch file (unified diff of files in src; any path prefix) or an edited .src file / directory -> {src file name: new text}."""
    import subprocess, tempfile; from . import search
    F0 = search.read_src(t)
    if os.path.isdir(spec):
        return {f: open(spec + '/' + f).read() for f in F0 if os.path.exists(spec + '/' + f) and open(spec + '/' + f).read() != F0[f]}
    txt = open(spec).read()
    if os.path.basename(spec) in F0 and not txt.startswith(('--- ', 'diff ', 'Index:')):
        return {os.path.basename(spec): txt} if txt != F0[os.path.basename(spec)] else {}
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
    t = a.target; mods = _manual_files(t, a.patch)
    if mods is None: return dict(applied=False, reason='patch-failed')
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
    RL['rows_lost'] = _rows_warn(b, v)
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
            for cu, fn, g, why in cur.get('bad', []): print('  %-20s %-14s %-48s %-7s %s' % (label, cu, fn[:48], g, why[:110]))
    ok = sum(1 for r in rows if r[3]['sha_ok'])
    print('SHA identical %d / %d' % (ok, len(rows)))
    res = dict(rows=[dict(key=k, label=l, done=d, built=c['built'], sha_ok=c['sha_ok'], total=c['total'], unver=c.get('unver'), prev=(p_ or {}).get('total') if p_ else None, note=n_) for k, l, d, c, p_, n_ in rows],
               sha_ok=ok, n=len(rows), warns=[list(w) for w in warns], unver=sum(r[3].get('unver') or 0 for r in rows), no_build=bool(a.no_build))
    if warns:
        print('%d warning(s) (worse than the previous record, or not as expected):' % len(warns))
        for l, w in warns: print('  ! %-22s %s' % (l, w))
        res['_exit'] = 2; return res
    print('no warnings'); return res

def _cmp_row(x, cu=None):
    d = dict(name=x['name'], grade='foreign' if x.get('foreign') else ('renum' if x.get('renum') else x['grade']), osize=x.get('osize'), rsize=x.get('rsize'),
             why=x.get('note') or (('@+0x%x %s' % (x['at'], x['why'])) if x.get('at') is not None else ''))
    if cu is not None: d['cu'] = cu
    return d

def p_cmp(a):
    """The comparer (fcmp): original (target name or ELF path) against a .o - or, for a configured build unit and no .o, against every .o of
    its status build copy (rebuilt only when the copy is stale): `recoder cmp <unit> [function...]`."""
    from . import fcmp
    cfg = config.get(required=False)
    if cfg is not None and (a.obj is None or not os.path.isfile(a.obj)):
        from . import status, lint
        if a.orig in status.BYNAME:
            names = ([a.obj] if a.obj else []) + list(a.funcs)
            orig, objs, t = lint.target_objs(a.orig, build=True if a.build else None)
            if not objs: print('%s: no .o files in the build copy (build failed, or the unit has no objs)' % a.orig); return dict(count={}, funcs=[], _orig=orig, _exit=1)
            cnt = {g: 0 for g in fcmp.GRADES}; rows = []; unver = 0; seen = set()
            for o in objs:
                r = fcmp.compare_obj(orig, o, names or None, diff=a.d); cu = os.path.basename(o)[:-2]
                if names and not r['funcs']: continue
                print('== %s' % cu); print(fcmp.fmt(r, v=a.v, only_bad=a.q))
                for k in cnt: cnt[k] += r['count'][k]
                unver += r['unver']; seen |= {fcmp.nclone(x['name']) for x in r['funcs']}
                rows += [_cmp_row(x, cu) for x in r['funcs'] if not a.q or x['grade'] != 'match' or x.get('renum')]
            O = fcmp.load(orig)
            for n in names:                                   # asked for by name but in no .o: missing when the original has it
                if fcmp.nclone(n) in seen: continue
                have = bool(O.funcs.get(n) or O.nfuncs.get(fcmp.nclone(n)))
                print('%-56s %s' % (n, '(not in the rebuild)' if have else '(not in the original either)'))
                if have: cnt['missing'] += 1; rows.append(dict(name=n, grade='missing', osize=max((O.syms[i][3] for i in (O.funcs.get(n) or O.nfuncs.get(fcmp.nclone(n)))), default=None), rsize=None, why='not in the rebuild', cu=None))
                else: rows.append(dict(name=n, grade=None, osize=None, rsize=None, why='no such function in the original or the rebuild', cu=None))
            return dict(count=cnt, unver=unver, _orig=orig, _obj=None, unit=a.orig, objects=[os.path.basename(o) for o in objs], funcs=rows)
    if a.obj is None: raise SystemExit('usage: recoder cmp <original ELF|target> <.o> [function...]   or   recoder cmp <build unit> [function...]')
    orig = core.orig(a.orig) if (cfg is not None and a.orig in core.TARGETS) else a.orig
    r = fcmp.compare_obj(orig, a.obj, a.funcs or None, diff=a.d)
    print(fcmp.fmt(r, v=a.v, only_bad=a.q))
    return dict(count=r['count'], unver=r['unver'], _orig=orig, _obj=a.obj, funcs=[_cmp_row(x) for x in r['funcs'] if not a.q or x['grade'] != 'match' or x.get('renum')])

def p_lint(a):
    """Semantic comparison: strings, constants, calls, globals and log lines of functions whose bytes differ, against the original (lint.py)."""
    from . import lint
    g = a.g.upper(); status = None
    if config.get(required=False) is not None: from . import status
    if status is not None and a.target in status.BYNAME:
        names = [a.target]
    elif status is not None and a.target == 'all': names = [t['name'] for t in status.TARGETS if not t['done']]
    else:                                              # <original ELF> <.o> [function...]
        if not a.funcs: print('usage: recoder lint <target|all> [function...]   or   recoder lint <original ELF> <.o> [function...]'); return
        rows = lint.lint_obj(a.target, a.funcs[0], a.funcs[1:] or None, all_funcs=a.a)
        print(lint.fmt_target(os.path.basename(a.funcs[0]), [('', r) for r in rows], a.v, g))
        return dict(targets={os.path.basename(a.funcs[0]): lint.summary([('', r) for r in rows])}, findings=[dict(target='', cu='', func=r['name'], grade=r['grade'], top=lint.top_grade(r['diff'])) for r in rows])
    tot = []; fnd = []
    for n in names:
        rows = lint.lint_target(n, a.funcs or None, all_funcs=a.a, build=True if a.build else (False if a.no_build else None))
        if a.d:
            O = lint.fcmp.load(status.EB + '/' + status.BYNAME[n]['prod'][0][0])
            for cu, r in rows:
                o = [x for x in status.objs_of(status.BYNAME[n]) if os.path.basename(x)[:-2] == cu][0]; R = lint.fcmp.load(o)
                print('== %s %s\n original' % (cu, r['name'])); print(lint.dump(O, [i for i in O.funcs.get(r['oname'], ())][0]))
                print(' rebuilt'); print(lint.dump(R, [i for nm, i in R.func_syms() if nm == r['name']][0], O))
        print(lint.fmt_target(status.BYNAME[n]['label'], rows, a.v, g)); tot.append((n, lint.summary(rows)))
        fnd += [dict(target=n, cu=cu, func=r['name'], grade=r['grade'], top=lint.top_grade(r['diff'])) for cu, r in rows]
    if len(tot) > 1:
        print('\n%-18s %6s %4s %4s %4s %6s' % ('target', 'differ', 'A', 'B', 'C', 'clean'))
        for n, s_ in tot: print('%-18s %6d %4d %4d %4d %6d' % (n, s_['n'], s_['A'], s_['B'], s_['C'], s_['none']))
    return dict(targets=dict(tot), findings=fnd)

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
                        only=[int(x) for x in a.branch.split(',')] if a.branch else None, top=a.top, combos=a.combos)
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
    x = sp.add_parser('log', help='attempt log (adds a record when a pattern is given, lists otherwise)'); x.add_argument('target'); x.add_argument('func'); x.add_argument('pattern', nargs='?')
    x.add_argument('--result'); x.add_argument('--note'); x.add_argument('--hash'); x.add_argument('-n', type=int, default=15)
    x = sp.add_parser('note', help='note / state of a function'); x.add_argument('target'); x.add_argument('func'); x.add_argument('text', nargs='*'); x.add_argument('--state')
    x = sp.add_parser('run', help='run the variant search'); x.add_argument('target'); x.add_argument('funcs', nargs='*'); x.add_argument('-j', type=int, default=12)
    x.add_argument('--beam', type=int, default=3); x.add_argument('--pat'); x.add_argument('--no-combo', action='store_true')
    x = sp.add_parser('show', help='show the diff of a variant'); x.add_argument('target'); x.add_argument('func'); x.add_argument('variant')
    x = sp.add_parser('verify', help='full build of the current sources (in a copy)'); x.add_argument('target')
    x = sp.add_parser('apply', help='adopt a variant (after a full-build check)'); x.add_argument('target'); x.add_argument('func'); x.add_argument('variant')
    x.add_argument('--force', action='store_true', help='apply when match is equal even without a size / line-table gain; override the added-call and semantic (lint) rejections (the diagnostic-marker rejection cannot be overridden)')
    x = sp.add_parser('apply-patch', help='apply a manual edit (patch / .src / directory): check in a copy -> back up -> apply -> re-verify'); x.add_argument('target'); x.add_argument('patch')
    x.add_argument('func', nargs='?'); x.add_argument('--note'); x.add_argument('--dry-run', action='store_true'); x.add_argument('--force', action='store_true', help='override the match-drop and semantic (lint) rejections (never the diagnostic-marker rejection or the final revert)')
    x.add_argument('--strict', action='store_true', help='no --force; also reject when the semantic state is unavailable, when the gain is illusory (no edited function newly matches) and when calls were added to a function that does not match (what the MCP tool submit_patch uses)')
    x = sp.add_parser('rescore', help='score one variant again with illusory-match detection'); x.add_argument('target'); x.add_argument('func'); x.add_argument('variant')
    x = sp.add_parser('status', help='build all units, record SHA and grades (--all); without arguments show the last record'); x.add_argument('targets', nargs='*')
    x.add_argument('--all', action='store_true'); x.add_argument('-j', type=int, default=8); x.add_argument('-v', action='store_true')
    x.add_argument('--no-build', action='store_true', help='only compare the existing products of the copy'); x.add_argument('--no-record', action='store_true')
    x = sp.add_parser('cmp', help='the comparer fcmp: <target|original ELF> <.o> [function...], or <build unit> [function...] (the .o files of its status build copy)'); x.add_argument('orig'); x.add_argument('obj', nargs='?'); x.add_argument('funcs', nargs='*')
    x.add_argument('-v', action='store_true'); x.add_argument('-q', action='store_true', help='omit matches'); x.add_argument('-d', action='store_true', help='diff line counts'); x.add_argument('--build', action='store_true', help='unit form: rebuild the copy first')
    x = sp.add_parser('lint', help='semantic comparison (candidate behaviour differences): <target|all> [function...] or <original ELF> <.o> [function...]'); x.add_argument('target'); x.add_argument('funcs', nargs='*')
    x.add_argument('-a', action='store_true', help='matching functions too'); x.add_argument('-v', action='store_true', help='also show functions without differences'); x.add_argument('-d', action='store_true', help='print the fact sets')
    x.add_argument('-g', default='C', help='lowest grade to show, A|B|C (default C)'); x.add_argument('--build', action='store_true', help='rebuild the copy'); x.add_argument('--no-build', action='store_true', help='use the copy even when it is stale')
    x = sp.add_parser('audit', help='review unverified applies (backup chain and attempts re-checked with lint)'); x.add_argument('targets', nargs='*'); x.add_argument('-j', type=int, default=6); x.add_argument('-v', action='store_true')
    x = sp.add_parser('prov', help='provenance (confirmed / bytes-only / unverified) and guess notes: [target...] [--refresh]'); x.add_argument('targets', nargs='*')
    x.add_argument('--refresh', action='store_true', help='recompute from the status copy, the sources and the records'); x.add_argument('-v', action='store_true'); x.add_argument('--limit', type=int, default=40)
    x = sp.add_parser('probe', help='branch-probability diagnosis: sweep __builtin_expect + --param probabilities in copies and try natural forms'); x.add_argument('target'); x.add_argument('func')
    x.add_argument('-j', type=int, default=12); x.add_argument('--probs', help='probabilities (comma separated, default 55,65,75,85,90,95,99)'); x.add_argument('--depth', type=int, default=2, help='2 = up to combinations of two branches (default)')
    x.add_argument('--combos', type=int, help='compiles of the two-branch stage (default: as many as the single-branch stage, at least 64, at most [probe] max_combo = 240)')
    x.add_argument('--branch', help='only these branch numbers (comma separated)'); x.add_argument('--top', type=int, default=8); x.add_argument('--no-natural', action='store_true', help='skip the natural-form candidates')
    x.add_argument('--dump', action='store_true', help='also summarise the fnsplit / ipa-inline / IRA / profile_estimate dumps'); x.add_argument('--dump-only', action='store_true', help='dump summary only')
    x.add_argument('--keep', action='store_true', help='keep the dump work directory')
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
    x = sp.add_parser('selftest', help='self-test: pattern registration, example variants, package tests (fixtures, example project, MCP), project regression tests; without a project configuration it runs on a scratch copy of the example project'); x.add_argument('-v', action='store_true')
    x.add_argument('--no-toolchain', action='store_true', help='skip the tests that compile (they need the Docker image of the example project)')
    x = sp.add_parser('mcp', help='MCP server over stdio: the tools status, fcmp, lint, search_patterns, env_detect, probe, submit_patch (each returns the --json document of its command)')
    x.add_argument('--config', help='project configuration for the tool calls (default: RECODER_CONFIG / recoder.toml found from the current directory)'); x.add_argument('--timeout', type=int, default=3600, help='seconds one tool call may run')
    x.add_argument('--tools', action='store_true', help='print the tool definitions as JSON and exit')
    return ap

def p_init(a):
    from . import seed; seed.seed(db()); n = db().execute('select count(*) from patterns').fetchone()[0]; print('patterns %d' % n); return dict(patterns=n)

NOCFG = ('cmp', 'lint', 'contracts', 'scrub-list', 'scrub-check', 'env', 'selftest', 'mcp')          # commands that run without a project configuration (+ `pat search`)

def main(argv=None):
    from . import report
    ap = build_parser(); a = ap.parse_args(argv)
    if a.cmd is None: ap.print_help(); return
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
    quiet = a.no_evidence or bool(os.environ.get('RECODER_NO_EVIDENCE')) or a.cmd in ('pat', 'log', 'note', 'init', 'contracts', 'scrub-list', 'scrub-check') or (a.cmd == 'env' and a.op == 'dockerfile')
    sys.stdout.flush()
    rep.emit(a.json, out=sys.stderr if (a.cmd == 'verify' and not a.json) else None, quiet=quiet)
    sys.exit(code)

if __name__ == '__main__': main()
