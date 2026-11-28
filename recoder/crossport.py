"""crossport - try a change that produced a match in one target on the function of the same name in other targets.

Where changes come from (--from):
  backups  spans of the backup chain of the source target (<backups>/<target>_<time> -> next backup -> now) in which the text of a
           function changed = a change applied by apply / apply-patch. They are named by pairing with the applied/manual records of
           attempts by time. Only functions that match (match/align) in the source target now are used.
  current  the difference between the text of a function that matches in the source target and the text of the same-named function
           that does not match in another target (variants built from the same shared sources, possibly with another GCC version).
How a change is carried over: it is split into hunks, and a hunk is inserted only where the lines before and after it are the same in
the destination function (white space ignored, @N lines and blank lines skipped).
  keep  = keep the line count of the destination (@N pins and the line table stay - added lines are appended to the previous line),
  lines = the line breaks of the source.
Scoring is search.evaluate (compile only that CU in a copy) + search.judge. Only improvements are reported, nothing is applied - a
command is printed. `--apply` goes through the regular apply-patch path (full build in a copy, lint semantic check, marker check, backup, re-verification)."""
import os, re, sys, json, difflib, shutil
from . import core, search
from .core import db, now

OKST = ('match', 'align', 'guess', search.LEGACY_GUESS)
SIM = 0.5            # `current` mode: the function texts of the two variants must be at least this similar to count as the same function

def code(L):
    """Lines -> [(original index, line with white space normalised)] - @N lines and blank lines skipped."""
    return [(i, re.sub(r'\s+', ' ', l.strip())) for i, l in enumerate(L) if l.strip() and not l.startswith('@')]

# ---------------------------------------------------------------- collecting changes
def _funcs_at(lines, changed, names):
    """Functions that contain the changed line numbers -> {name: (start, end)}. Walks up from a changed line and runs find_func only for identifiers of column-0 header lines that are in names."""
    out = {}; tried = set()
    for c in changed:
        h = min(c, len(lines) - 1)
        while h >= 0 and not (lines[h][:1].isalpha() or lines[h][:1] == '_'): h -= 1
        steps = 0
        while h >= 0 and steps < 3:                    # a header spread over several lines: look a little further up
            for ident in re.findall(r'([A-Za-z_~][\w~]*(?:::[\w~]+)*)\s*\(', lines[h]):
                if ident in names and ident not in tried:
                    tried.add(ident); r = core.find_func(lines, ident)
                    if r: out[ident] = r
            if any(a <= c <= b for a, b in out.values()): break
            h -= 1; steps += 1
            while h >= 0 and not (lines[h][:1].isalpha() or lines[h][:1] == '_'): h -= 1
    return {k: v for k, v in out.items() if any(v[0] <= c <= v[1] for c in changed)}

def backup_changes(S, only=None):
    """Function-level changes from the backup chain of source S -> [dict(src, name, file, before, after, when, label, live)] (only functions that match in S now)."""
    from . import audit
    con = db(); snaps = audit.snapshots(S); out = []
    ok = {r[0] for r in con.execute("select base from functions where target=? and state in (?,?,?)", (S,) + OKST)}
    if only: ok &= set(only)
    if len(snaps) < 2 or not ok: return out
    cur = search.read_src(S)
    for i in range(len(snaps) - 1):
        (wa, da), (wb, db_) = snaps[i], snaps[i + 1]
        try: fa = dict(core.src_files(S, da)); fb = dict(core.src_files(S, db_))
        except OSError: continue
        att = audit.attempts_between(con, S, wa, wb)
        for f in sorted(set(fa) & set(fb)):
            A = open(da + '/' + f, errors='replace').read(); B = open(db_ + '/' + f, errors='replace').read()
            if A == B: continue
            LA = A.split('\n'); LB = B.split('\n'); changed = []
            for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, LA, LB, autojunk=False).get_opcodes():
                if tag != 'equal': changed += list(range(j1, max(j2, j1 + 1)))
            for name, (a, b) in _funcs_at(LB, changed, ok).items():
                ra = core.find_func(LA, name)
                if not ra or LA[ra[0]:ra[1] + 1] == LB[a:b + 1]: continue
                after = LB[a:b + 1]
                lab = next((x[2] for x in att if core.src_name(S, x[1]) == name), None) or (att[0][2] if len(att) == 1 else 'manual edit')
                rc = core.find_func(cur.get(f, '').split('\n'), name) if f in cur else None
                live = bool(rc) and [x[1] for x in code(cur[f].split('\n')[rc[0]:rc[1] + 1])] == [x[1] for x in code(after)]
                out.append(dict(src=S, name=name, file=f, before=LA[ra[0]:ra[1] + 1], after=after, when=wb, via='backup', label=lab[:70], live=live))
    return out

def current_changes(S, T, only=None):
    """Functions of the same name that match in S and differ in T -> [dict(src, name, before=text in T, after=text in S, via='current')]."""
    con = db()
    ok = {r[0]: r[1] for r in con.execute("select base, func from functions where target=? and state in (?,?,?)", (S,) + OKST)}
    bad = [r for r in con.execute("select base, func from functions where target=? and state='diff'", (T,)) if r[0] in ok and (not only or r[0] in only)]
    if not bad: return []
    fs = search.read_src(S); ft = search.read_src(T); out = []
    for basen, fnT in bad:
        cs = search.make_ctx(S, ok[basen], fs); ct = search.make_ctx(T, fnT, ft)
        if not cs or not ct: continue
        a_ = [x[1] for x in code(cs.L)]; b_ = [x[1] for x in code(ct.L)]
        if a_ == b_: continue                                # the text is already the same (the difference comes from the compiler or the surrounding code)
        if difflib.SequenceMatcher(None, b_, a_, autojunk=False).ratio() < SIM: continue      # a different function that merely shares the name (e.g. the main of each program)
        out.append(dict(src=S, name=core.src_name(S, ok[basen]), file=cs.fname, before=ct.L, after=cs.L, when='now', via='current', label='text that matches now', live=True))
    return out

# ---------------------------------------------------------------- carrying over
def _place(Tn, Bn, i1, i2):
    """Where hunk [i1, i2) of before lands in the destination lines (Tn) - the position only when exactly one place agrees including the lines before and after."""
    blk = Bn[i1:i2]; pre = Bn[i1 - 1] if i1 > 0 else None; post = Bn[i2] if i2 < len(Bn) else None; n = len(blk)
    def cands(need_pre, need_post):
        r = []
        for p in range(0, len(Tn) - n + 1):
            if Tn[p:p + n] != blk: continue
            if need_pre and not (pre is None or (p > 0 and Tn[p - 1] == pre)): continue
            if need_post and not (post is None or (p + n < len(Tn) and Tn[p + n] == post)): continue
            r.append(p)
        return r
    c = cands(True, True)
    if len(c) == 1: return c[0]
    if c or n == 0: return None                       # several places, or an insertion without a place where both neighbours agree
    for a, b in ((True, False), (False, True)):
        c = cands(a, b)
        if len(c) == 1: return c[0]
    return None

def _joinable(lines):
    """May the lines be joined into one: no preprocessor line and no // comment (outside strings)."""
    for l in lines:
        s = re.sub(r'"(\\.|[^"\\])*"', '""', l)
        if l.lstrip().startswith('#') or '//' in s: return False
    return True

def _apply(T, nt, hunks, after, na, form):
    """Apply hunks[(i1,i2,j1,j2,p)] to the destination lines T from the bottom up -> new lines or None."""
    N = list(T)
    for i1, i2, j1, j2, p in sorted(hunks, key=lambda h: -h[4]):
        new = [after[na[j][0]] for j in range(j1, j2)]; n = i2 - i1
        old_idx = [nt[p + k][0] for k in range(n)]
        if form == 'keep':
            if n == 0:
                if not new: continue
                if p == 0 or not _joinable(new + [N[nt[p - 1][0]]]): return None
                r = nt[p - 1][0]; N[r] = N[r].rstrip() + ' ' + ' '.join(x.strip() for x in new)
            else:
                if len(new) > n and not _joinable(new): return None
                for k, r in enumerate(old_idx):
                    if k < len(new) and k < n - 1: N[r] = new[k]
                    elif k == n - 1: N[r] = (new[k] + ''.join(' ' + x.strip() for x in new[k + 1:])) if k < len(new) else ''
                    else: N[r] = ''
        else:
            if n == 0:
                r = nt[p][0] if p < len(nt) else len(N)
                while r > 0 and N[r - 1].startswith('@'): r -= 1
                N[r:r] = new
            else:
                r1, r2 = old_idx[0], old_idx[-1]
                N[r1:r2 + 1] = new
    return N

def port(T, before, after, maxc=16):
    """Candidates [(tag, new lines, hunk preview)] of carrying the (before -> after) change over to the destination function lines T. [] when impossible."""
    nb = code(before); na = code(after); nt = code(T)
    Bn = [x[1] for x in nb]; An = [x[1] for x in na]; Tn = [x[1] for x in nt]
    if Tn == An or Bn == An: return []
    placed = []
    hb = next((k for k, x in enumerate(Bn) if '{' in x), 0); ha = next((k for k, x in enumerate(An) if '{' in x), 0)
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, Bn, An, autojunk=False).get_opcodes():
        if tag == 'equal': continue
        if i1 <= hb or j1 <= ha: continue                    # the function head (prototype, line of the opening brace) is not carried over - it may differ between variants
        p = i1 if Tn == Bn else _place(Tn, Bn, i1, i2)       # when the destination text equals the text before the change, positions are the same
        if p is not None: placed.append((i1, i2, j1, j2, p))
    if not placed: return []
    def prev(h): return ('- ' + ' / '.join(Bn[h[0]:h[1]])[:70] + '  + ' + ' / '.join(An[h[2]:h[3]])[:90]).strip()
    sets = [('all%d' % len(placed), placed)] if len(placed) > 1 else []
    sets += [('h%d' % k, [h]) for k, h in enumerate(placed)]
    if 3 <= len(placed) <= 5: sets += [('h%d+h%d' % (a, b), [placed[a], placed[b]]) for a in range(len(placed)) for b in range(a + 1, len(placed))]
    out = []; seen = set()
    for lab, hs in sets:
        for form in ('keep', 'lines'):
            N = _apply(T, nt, hs, after, na, form)
            if N is None or N == T: continue
            key = '\n'.join(N)
            if key in seen: continue
            seen.add(key); out.append(('%s.%s' % (lab, form), N, ' ; '.join(prev(h) for h in hs)[:300]))
            if len(out) >= maxc: return out
    return out

# ---------------------------------------------------------------- run
def family_of(S, all_=False):
    """Targets in the same family as S (S itself excluded). With all_: every search target."""
    if all_: return [t for t in core.TARGETS if t != S]
    out = []
    for fam, ts in core.C.families.items():
        if S in ts: out += [t for t in ts if t != S and t not in out and t in core.TARGETS]
    return out

def run(sources=None, to=None, funcs=None, frm='both', all_=False, J=12, maxc=16, out=print, save=True, limit=None):
    """-> dict(found=[...improvements], tried, pairs, changes). Nothing is applied."""
    con = db(); sources = sources or list(core.TARGETS); only = set(funcs) if funcs else None
    plan = {}                                         # (T, fnT) -> [(src dict, [candidates...])]
    nchg = 0; npair = 0
    for S in sources:
        if S not in core.TARGETS: out('  ! not a search target: %s' % S); continue
        tg = [t for t in family_of(S, all_) if not to or t in to]
        if not tg: continue
        chg = backup_changes(S, only) if frm in ('backups', 'both') else []
        nchg += len(chg)
        for T in tg:
            ft = search.read_src(T)
            rows = {r[0]: r[1] for r in con.execute("select base, func from functions where target=? and state='diff'", (T,))}
            lst = [c for c in chg if c['name'] in rows] + (current_changes(S, T, only) if frm in ('current', 'both') else [])
            for c in lst:
                fnT = rows.get(c['name'])
                if not fnT: continue
                ctx = search.make_ctx(T, fnT, ft)
                if not ctx: continue
                cands = port(ctx.L, c['before'], c['after'], maxc)
                if cands: plan.setdefault((T, fnT), []).append((c, cands)); npair += 1
    if limit: plan = dict(list(plan.items())[:limit])
    jobs = []; meta = []; ctxs = {}; seen = set(); B = {}
    for (T, fnT), items in plan.items():
        base = core.base_dir(T); ft = search.read_src(T, base + '/src'); ctx = search.make_ctx(T, fnT, ft)
        cu = con.execute('select cu from functions where target=? and func=?', (T, fnT)).fetchone()[0]
        ctxs[(T, fnT)] = (base, ft, ctx, cu)
        for c, cands in items:
            for lab, N, pv in cands:
                F = dict(ft); F[ctx.fname] = '\n'.join(ctx.all[:ctx.a] + N + ctx.all[ctx.b + 1:])
                mods = search.diff_files(ft, F)
                if not mods: continue
                h = search.jhash(T, cu, mods, fnT)
                if (T, fnT, h) in seen: continue
                seen.add((T, fnT, h)); jobs.append((T, cu, mods, (fnT,), '', base)); meta.append((T, fnT, c, lab, pv, F))
    bkeys = sorted({(T, ctxs[(T, f)][3]) for T, f in ctxs})
    out('crossport: %d sources, %d backup changes, %d portable (destination function, change) pairs, %d candidates scored (%d parallel jobs)' % (len(sources), nchg, npair, len(jobs), J))
    # baseline: per (target, CU) all wanted functions of that CU
    bj = [(T, cu, {}, tuple(sorted(f for (T2, f), v in ctxs.items() if T2 == T and v[3] == cu)), '', core.base_dir(T)) for T, cu in bkeys]
    for (T, cu), (h, r) in zip(bkeys, search.pool(bj, J)): B[(T, cu)] = r
    found = []; stats = {}
    for (T, fnT, c, lab, pv, F), (h, r) in zip(meta, search.pool(jobs, J)):
        base, ft, ctx, cu = ctxs[(T, fnT)]; b = B[(T, cu)]
        if 'error' in b: continue
        cls, dr, nm, tc_ = search.judge(T, ft, F, b, r, fnT)
        stats[cls] = stats.get(cls, 0) + 1
        pat = 'crossport:%s:%s:%s' % (c['src'], c['via'], lab)
        if save and not con.execute('select 1 from attempts where target=? and func=? and pattern=? and src_hash=?', (T, fnT, pat, h)).fetchone():
            search.record(T, fnT, pat, h, b, r, cls, dr, nm, tc_)
        if cls not in ('better', 'risky', 'mixed'): continue
        st = r.get('funcs', {}).get(fnT)
        found.append(dict(target=T, func=fnT, name=core.src_name(T, fnT), cu=cu, src=c['src'], via=c['via'], when=c['when'], label=c['label'], hunk=lab, preview=pv,
                          judge=cls, ok=bool(st and core.is_ok(st[2])), cu_before=b['match'], cu_after=r['match'], diff_before=search.key(b, fnT)[1], diff_after=dr,
                          num_d=r['numgap'] - b['numgap'], line_d=r['line'] - b['line'], newmatch=[core.src_name(T, k) for k in nm], _mods=search.diff_files(ft, F), hash=h))
    if save: con.commit()
    found.sort(key=lambda x: (x['judge'] != 'better', not x['ok'], x['target'], x['name'], x['diff_after']))
    # for the same (target, function) the best one gets the command, the others are counted as 'more'
    best = {}
    for x in found:
        k = (x['target'], x['func'])
        if k not in best: best[k] = x; x['others'] = 0
        else: best[k]['others'] += 1
    res = []
    for (T, fnT), x in best.items():
        d = '%s/crossport/%s/%s_%s' % (core.C.stage_dir, T, re.sub(r'\W+', '_', x['name'])[:50], x['hash'][:8]); shutil.rmtree(d, ignore_errors=True); os.makedirs(d)
        for f, s in x.pop('_mods').items(): open(d + '/' + f, 'w').write(s)
        x['patch'] = d; x['cmd'] = 'recoder apply-patch %s %s %s --note crossport:%s' % (T, d, x['name'], x['src'])
        res.append(x)
    for x in found: x.pop('_mods', None)
    out('result: %s' % (' '.join('%s=%d' % kv for kv in sorted(stats.items())) or 'no candidates'))
    for x in res:
        out('  %-16s %-30s ← %-16s [%s %s] %s  CU %d→%d diff %d→%d num %+d line %+d %s%s' % (
            x['target'], x['name'][:30], x['src'], x['via'], x['hunk'], 'match' if x['ok'] else 'better', x['cu_before'], x['cu_after'], x['diff_before'], x['diff_after'],
            x['num_d'], x['line_d'], x['judge'], ' (+%d more candidates)' % x['others'] if x['others'] else ''))
        out('      change: %s' % x['preview'][:200]); out('      from: %s %s' % (x['when'], x['label'])); out('      %s' % x['cmd'])
    if not res: out('  no match or improvement')
    return dict(found=res, tried=len(jobs), pairs=npair, changes=nchg, stats=stats, sources=sources)
