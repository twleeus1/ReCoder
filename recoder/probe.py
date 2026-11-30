"""probe - branch-probability diagnosis (the __builtin_expect sweep one would otherwise do by hand).

  1. Find the conditional branches of the function (if / while / for conditions, operands of && and ||).
  2. In a diagnostic copy put `__builtin_expect(!!(cond), 0|1)` on one branch and sweep `--param builtin-expect-probability=N`; only
     that CU is compiled and the fcmp verdict / diff line count of the wanted function compared with the baseline -> at what
     percentage for which branch does the function match (or the diff become smallest).
     A compiler without that option (GCC before 4.9 rejects it: "invalid parameter") knows one probability for __builtin_expect, the
     hit rate 99.96 % of its predictor table. Toolchain.expect_mode says what is possible there:
       patch  [toolchain.<name>.caps] expect_patch names the compiler proper (cc1 / cc1plus): the same sweep is run with a diagnostic
              copy of it in the work directory whose hit rate is N (tools/expectpatch) - plus the compiler's own setting, shown as
              0 % / 100 % (the hit rate read from the compiler proper is printed with it). A control compile without any marker tells whether the function carries a __builtin_expect of its own
              (macros, inlined header code), which the hit rate moves as well.
       fixed  nothing of the kind: only the two settings of the compiler itself (shown as 1 % / 99 %), no window, no hints - said so
              in the output together with what to configure.
  3. Without a match, a second branch is layered onto the three best settings (same N).
  4. Natural source forms that give that probability (the guard / return / comparison / switch family of patterns plus the nested
     duplicate guard and dead negated guard defined here) are scored without diagnostic markers, and the natural form that matches
     or gets as close is offered.
  --dump: summarise the part of the fnsplit / ipa-inline / IRA / profile_estimate dumps that concerns this function.
Diagnostic markers are written to copies in the work directory only. The source tree is read only, and guards.check rejects the markers in the apply path."""
import os, re, sys, json, glob, shutil, subprocess
from . import core, search
from . import patterns as PT
from .core import db, now, _strip

MARK = '__builtin_expect'
NAT_PATTERNS = ['dup_guard', 'dup_guard_ret', 'delete_guard', 'cond_split', 'if_else_swap', 'single_return', 'final_return', 'null_return',
                'cmp_zero', 'elseif_to_if', 'switch_default', 'case_merge', 'check_hoist', 'assign_in_cond', 'mask_test', 'operand_order']
SCHEMA = '''create table if not exists probes(id integer primary key, target text, func text, at text, base text, result text);
create index if not exists probes_tf on probes(target, func);'''

# ---------------------------------------------------------------- finding branches
def _top_split(c):
    """Top-level || (else &&) operands of condition c: [(start, end, operator)] - only when there are two or more."""
    for op in ('||', '&&'):
        d = 0; i = 0; cut = [0]
        while i < len(c):
            ch = c[i]
            if ch in '([': d += 1
            elif ch in ')]': d -= 1
            elif d == 0 and c.startswith(op, i): cut.append(i); cut.append(i + 2); i += 2; continue
            i += 1
        cut.append(len(c))
        if len(cut) > 2: return [(cut[k], cut[k + 1], op) for k in range(0, len(cut), 2)]
    return []

def _const_cond(c):
    return bool(re.match(r'^\s*(\d+|true|false|TRUE|FALSE)\s*$', c)) or not c.strip()

def branches(L, ob=0, limit=None):
    """Function lines L (@N lines included) -> [dict(k, i=index into L, a, b=column range of the condition, kind, cond, sub)].
    Only if/while/for conditions that close on the same line (multi-line conditions, the ternary operator and switch are not covered)."""
    out = []
    for i in range(ob, len(L)):
        l = L[i]
        if l.startswith('@') or l.lstrip().startswith('#'): continue
        s = _strip(l); s = s + ' ' * (len(l) - len(s))
        for m in re.finditer(r'\b(if|while|for)\s*\(', s):
            o = m.end() - 1; j = PT.balanced(s, o)
            if j < 0: continue
            a, b = o + 1, j; kind = m.group(1)
            if kind == 'for':
                parts = []; d = 0; st = a
                for x in range(a, b):
                    if s[x] in '([': d += 1
                    elif s[x] in ')]': d -= 1
                    elif s[x] == ';' and d == 0: parts.append((st, x)); st = x + 1
                parts.append((st, b))
                if len(parts) != 3: continue
                a, b = parts[1]
                while a < b and s[a].isspace(): a += 1
                while b > a and s[b - 1].isspace(): b -= 1
            cond = l[a:b]
            if _const_cond(s[a:b]) or MARK in cond: continue
            if re.match(r'^\s*(?:const\s+)?(?:unsigned\s+|struct\s+)?\w+[\s\*]+\w+\s*=[^=]', cond): continue          # declaration inside the condition
            out.append(dict(i=i, a=a, b=b, kind=kind, cond=cond.strip(), sub=None))
            for x, y, op in _top_split(s[a:b]):
                while x < y and s[a + x].isspace(): x += 1
                while y > x and s[a + y - 1].isspace(): y -= 1
                if y > x: out.append(dict(i=i, a=a + x, b=a + y, kind=kind + op, cond=l[a + x:a + y], sub=op))
    for k, br in enumerate(out): br['k'] = k
    return out[:limit] if limit else out

def inject(L, sets):
    """Apply sets = [(branch, direction 0|1)] to a copy of L (right to left within a line; of overlapping ranges the inner first). None when they cannot be combined."""
    N = list(L); byline = {}
    for br, d in sets: byline.setdefault(br['i'], []).append((br, d))
    for i, items in byline.items():
        items.sort(key=lambda x: (-x[0]['a'], x[0]['b']))
        for n, (br, d) in enumerate(items):
            for br2, _ in items[:n]:
                if not (br2['a'] >= br['b'] or br2['b'] <= br['a']): return None        # overlap (whole condition + one of its operands)
            l = N[i]
            N[i] = l[:br['a']] + '%s(!!(' % MARK + l[br['a']:br['b']] + '), %d)' % d + l[br['b']:]
    return N

# ---------------------------------------------------------------- natural-form candidates (source forms without diagnostic markers)
def nat_dup_nested(ctx, br):
    """Nested duplicate guard: `if (C) {...}` -> `if (C) { if (C) {...} }`, `if (C) S;` -> `if (C) if (C) S;` (pure expressions only - behaviour unchanged)."""
    if br['kind'] != 'if' or br['sub'] or not PT.pure_expr(br['cond']): return
    L = ctx.L; i = br['i']; l = L[i]; rest = l[br['b'] + 1:]
    if rest.strip() == '{':
        j = PT._close_of(L, i)
        if j < 0 or j == i: return
        nx = next((x for x in L[j + 1:] if x.strip() and not x.startswith('@')), '')
        if re.match(r'\s*\}?\s*else\b', L[j][L[j].rindex('}'):] if '}' in L[j] else '') or nx.lstrip().startswith('else') or 'else' in _strip(L[j]): return
        N = list(L); N[i] = l[:br['b'] + 1] + ' { if (%s) {' % br['cond']; N[j] = L[j].rstrip() + ' }'
        yield PT.Variant('nat_dup_nested', PT.site(l), N)
    elif rest.strip().endswith(';') and 'else' not in _strip(rest):
        nx = next((x for x in L[i + 1:] if x.strip() and not x.startswith('@')), '')
        if nx.lstrip().startswith('else'): return
        N = list(L); N[i] = l[:br['b'] + 1] + ' if (%s)' % br['cond'] + rest
        yield PT.Variant('nat_dup_nested', PT.site(l), N)

def nat_dead_neg(ctx, br):
    """Dead negated guard: the statement S right after an early exit `if (C) return/goto/break/continue ...;` becomes `if (!C) S` (pure expression, S a one-line statement)."""
    if br['kind'] != 'if' or br['sub'] or not PT.pure_expr(br['cond']): return
    L = ctx.L; i = br['i']; l = L[i]; rest = l[br['b'] + 1:].strip()
    if not re.match(r'^\{?\s*(return\b[^;]*|goto\s+\w+|break|continue)\s*;\s*\}?\s*$', rest): return
    for j in range(i + 1, len(L) - 1):
        x = L[j]
        if x.startswith('@') or not x.strip(): continue
        if not x.rstrip().endswith(';') or re.match(r'\s*(return|if|else|for|while|do|switch|case|default|goto|break|continue|\}|\{)\b', x) or x.strip() in ('{', '}'): return
        if re.match(r'\s*(?:static\s+|const\s+)*' + PT.TYPE + r'\s*\**\s*\w+(\[[^\]]*\])*\s*(=[^;]*)?;\s*$', x): continue     # declarations are skipped
        ind = re.match(r'\s*', x).group(0); N = list(L); N[j] = ind + 'if (%s) ' % PT.neg(br['cond']) + x.strip()
        yield PT.Variant('nat_dead_neg', PT.site(l), N); return

NATURAL = dict(nat_dup_nested=nat_dup_nested, nat_dead_neg=nat_dead_neg)

def natural_variants(ctx, brs, pats=None):
    """List of (name, Variant, kind='pattern'|'probe'): all existing patterns (NAT_PATTERNS) + the probe-only natural forms at the branch sites."""
    out = []
    for v in search.gen_variants(ctx, [p for p in (pats or NAT_PATTERNS) if p in PT.PATTERNS]): out.append((v.name, v, 'pattern'))
    seen = set()
    for br in brs:
        for nm, g in NATURAL.items():
            try:
                for v in g(ctx, br) or ():
                    name = '%s#L%d' % (v.name, br['i'])
                    if name in seen: continue
                    seen.add(name); v.site = '%s#L%d' % (v.site, br['i']); out.append((v.name, v, 'probe'))
            except Exception as e:
                print('  ! natural %s: %r' % (nm, e), file=sys.stderr)
    return out

# ---------------------------------------------------------------- run
def _files_with(files, ctx, N):
    F = dict(files); F[ctx.fname] = '\n'.join(ctx.all[:ctx.a] + N + ctx.all[ctx.b + 1:]); return F

def _metric(r, fn):
    """Evaluation result -> (match?, diff lines, CU matches) or None (error)."""
    if 'error' in r: return None
    fd = r.get('fdiff', {}).get(fn)
    ok = core.is_ok(search.verdict_in(r, fn)[1])            # (fn is a symbol of the functions table: its clone number may be older than this compile)
    return ok, (fd[2] if fd else (0 if ok else 10 ** 6)), r['match']

def _better(m, best):
    """Smaller is better: (mismatch, diff, -CU matches)."""
    if m is None: return False
    k = (not m[0], m[1], -m[2])
    return best is None or k < best

def _prange(ps):
    """List of true-probabilities (%) -> short notation."""
    ps = sorted(set(ps))
    if not ps: return '-'
    if len(ps) == 1: return '%d%%' % ps[0]
    return '%d~%d%%' % (ps[0], ps[-1]) if len(ps) > 2 else '%d%%, %d%%' % tuple(ps)

def run(t, fn, J=12, probs=None, depth=2, natural=True, only=None, top=8, out=print, save=True, refine=True):
    """-> dict(target, func, cu, base (diff/CU), branches[...], best, combo, natural[...], verdict). The diagnosis happens in copies only."""
    con = db(); con.executescript(SCHEMA)
    fn = search.resolve(t, fn)
    row = con.execute('select cu, state from functions where target=? and func=?', (t, fn)).fetchone()
    base = core.base_dir(t); files = search.read_src(t, base + '/src'); ctx = search.make_ctx(t, fn, files)
    if not row or not ctx: raise SystemExit('%s %s: no CU / source position (run `recoder scan %s` first)' % (t, fn, t))
    cu = row[0]; mode, why_fixed = core.tc(t).expect_mode(core.TARGETS[t], cu)          # 'param' | 'patch' | 'fixed' (how a probability reaches this compiler)
    sweep = list(probs or core.C.probe_probs) if mode != 'fixed' else []
    if mode == 'patch': sweep = [p for p in sweep if 0 < p < 100]
    probs = sweep + ([None] if mode != 'param' else [])        # None = the compiler's own __builtin_expect setting (the only one in fixed mode, one more in patch mode)
    own = {'patch': (100, 0), 'fixed': (99, 1)}.get(mode)       # how that setting is written as a true-probability (99.96 % rounds to 100 next to a swept 99)
    ownp = (core.tc(t).expect_own(core.TARGETS[t], cu) if mode == 'patch' else None) or 99.96
    brs = branches(ctx.L, ctx.ob, core.C.probe_max_branch)
    if only: brs = [b for b in brs if b['k'] in only]
    brmap = {b['k']: b for b in brs}
    def extra(N): return ('--param builtin-expect-probability=%d' % N) if N is not None else ''         # (patch mode: the plug-in carries the option out with the patched copy)
    b0 = search.evaluate((t, cu, {}, (fn,), '', base))[1]; m0 = _metric(b0, fn)
    if m0 is None: raise SystemExit('baseline compile failed: %s' % b0.get('error'))
    res = dict(target=t, func=fn, name=core.src_name(t, fn), cu=cu, file=ctx.fname, base=dict(ok=m0[0], diff=m0[1], cu_match=m0[2], cu_total=b0['total']),
               probs=probs, expect=mode, toolchain=core.tc_name(t), nbranch=len(brs), branches=[], jobs=0)
    out('%s %s [%s] baseline: %s, diff %d lines, CU matches %d/%d · %d branches · probabilities %s' % (t, res['name'], cu, 'match' if m0[0] else 'differs', m0[1], m0[2], b0['total'], len(brs),
        {'param': ','.join(map(str, sweep)), 'patch': ','.join(map(str, sweep)) + ' + the compiler\'s own setting (patched copy of the compiler proper: no --param in this GCC)',
         'fixed': 'fixed (no --param in this GCC)'}[mode]))
    if m0[0]: out('  the function already matches - nothing to diagnose'); res['verdict'] = 'already-match'; return res
    if mode == 'fixed':
        res['expect_why'] = why_fixed
        out('  ! only the compiler\'s own __builtin_expect setting is tried (written as true-probability 1 %% / 99 %%; its real hit rate is fixed in the compiler, 99.96 %% in GCC 4.6): %s.' % why_fixed)
        out('    Intermediate probabilities need [toolchain.%s.caps] expect_patch = ["<host path of cc1>", "<host path of cc1plus>"] - probe then compiles with a diagnostic'
            ' copy of the compiler proper whose __builtin_expect hit rate is N (the toolchain itself is not written to). Without it: no probability window, so no prediction-combination hints;'
            ' read the predictions of the current source with --dump and try the natural forms below.' % core.tc_name(t))
    if mode == 'patch':                                     # control: the unchanged source at every hit rate - does the function carry a __builtin_expect of its own?
        R = search.pool([(t, cu, {}, (fn,), extra(N), base) for N in sweep], J); res['jobs'] += len(sweep)
        ctl = {N: _metric(r, fn) for N, (h, r) in zip(sweep, R)}; bad = {N: m for N, m in ctl.items() if m is None or (m[0], m[1]) != (m0[0], m0[1])}
        res['control'] = {str(N): (None if m is None else dict(ok=m[0], diff=m[1])) for N, m in ctl.items()}
        err = next((r.get('error') for h, r in R if 'error' in r), None)
        if err and all(m is None for m in ctl.values()): raise SystemExit('the diagnostic copy of the compiler proper does not compile this CU: %s' % err)
        if bad: out('  ! control: without any marker the function changes with the hit rate (%s) - it carries a __builtin_expect of its own (macro, inlined header code) that the sweep moves too; read the rows below against these' % (
            ' '.join('%d:%s' % (N, 'error' if m is None else ('M' if m[0] else m[1])) for N, m in sorted(bad.items()))))
    try: pred = predicted(t, fn, cu, ctx)                 # the prediction the compiler gives each branch of the current source (profile_estimate dump)
    except Exception as e: pred = {}; out('  (baseline prediction probabilities unavailable: %r)' % (e,))
    # ---- 1) one branch at a time
    jobs = []; meta = []
    for br in brs:
        for d in (1, 0):
            N_ = inject(ctx.L, [(br, d)])
            mods = search.diff_files(files, _files_with(files, ctx, N_))
            for N in probs: jobs.append((t, cu, mods, (fn,), extra(N), base)); meta.append((br['k'], d, N))
    R = search.pool(jobs, J); res['jobs'] += len(jobs)
    tab = {}
    for (k, d, N), (h, r) in zip(meta, R): tab[(k, d, N)] = _metric(r, fn)
    best_all = None; best_key = None
    for br in brs:
        k = br['k']; cells = {}; bb = None; bk = None; nerr = 0
        for d in (1, 0):
            for N in probs:
                m = tab[(k, d, N)]
                if m is None: nerr += 1; continue
                p = (N if d else 100 - N) if N is not None else own[0 if d else 1]
                cells[p] = dict(ok=m[0], diff=m[1], cu=m[2], dir=d, N=N)
                if _better(m, bb): bb = (not m[0], m[1], -m[2]); bk = (d, N)
        ps = [p for p, c in cells.items() if bb and (not c['ok'], c['diff'], -c['cu']) == bb]
        e = dict(k=k, line=br['i'], kind=br['kind'], cond=br['cond'][:80], cells={str(p): cells[p] for p in sorted(cells)}, err=nerr, pred=pred.get(br['i']),
                 best=dict(ok=not bb[0], diff=bb[1], cu=-bb[2], dir=bk[0], N=bk[1], p=sorted(ps)) if bb else None)
        res['branches'].append(e)
        if bb and (best_all is None or bb < best_all): best_all = bb; best_key = (k, bk[0], bk[1])
    rank = sorted([e for e in res['branches'] if e['best']], key=lambda e: (not e['best']['ok'], e['best']['diff'], -e['best']['cu']))
    # ---- 1b) fine sweep: for the two most improved branches sweep again around the best probability in steps of 1-2 %
    if refine and sweep:
        jobs = []; meta = []
        for e in [x for x in rank if x['best']['diff'] < m0[1] or x['best']['ok']][:2]:
            d = e['best']['dir']; Ns = sorted(c['N'] for c in e['cells'].values() if c['N'] is not None and c['dir'] == d and (not c['ok'], c['diff'], -c['cu']) == (not e['best']['ok'], e['best']['diff'], -e['best']['cu']))
            if not Ns: continue                                    # best only with the compiler's own setting: nothing between 99 and it
            ps = sorted(sweep); lo = max([x for x in ps if x < Ns[0]] or [50]); hi = min([x for x in ps if x > Ns[-1]] or [100])
            fine = [n for n in range(lo + 1, hi) if n not in ps and 50 < n < 100]; step = max(1, -(-len(fine) // 14)); fine = fine[::step]
            mods = search.diff_files(files, _files_with(files, ctx, inject(ctx.L, [(brmap[e['k']], d)])))
            for N in fine: jobs.append((t, cu, mods, (fn,), extra(N), base)); meta.append((e, d, N))
        R = search.pool(jobs, J); res['jobs'] += len(jobs)
        for (e, d, N), (h, r) in zip(meta, R):
            m = _metric(r, fn)
            if m is None: continue
            pp = N if d else 100 - N; e['cells'][str(pp)] = dict(ok=m[0], diff=m[1], cu=m[2], dir=d, N=N)
            k_ = (not m[0], m[1], -m[2]); kb = (not e['best']['ok'], e['best']['diff'], -e['best']['cu'])
            if k_ < kb: e['best'] = dict(ok=m[0], diff=m[1], cu=m[2], dir=d, N=N, p=[pp])
            elif k_ == kb and pp not in e['best']['p']: e['best']['p'] = sorted(e['best']['p'] + [pp])
            if best_all is None or k_ < best_all: best_all = k_; best_key = (e['k'], d, N)
        rank = sorted([e for e in res['branches'] if e['best']], key=lambda e: (not e['best']['ok'], e['best']['diff'], -e['best']['cu']))
        if jobs: out('  fine sweep: %d settings (around the best probability of the top branches)' % len(jobs))
    out('  best per branch (p = probability that the condition is true; baseline diff %d%s):' % (m0[1], "; 0 / 100 = the compiler's own __builtin_expect, %g / %g %%" % (round(100 - ownp, 2), ownp) if mode == 'patch' else ''))
    for e in rank[:top]:
        b_ = e['best']; mark = 'match' if b_['ok'] else ('better' if b_['diff'] < m0[1] else ('same' if b_['diff'] == m0[1] else 'worse'))
        row_ = ' '.join('%s:%s' % (p, 'M' if c['ok'] else c['diff']) for p, c in sorted(e['cells'].items(), key=lambda x: int(x[0])))
        out('   #%-2d L%-3d %-6s %-44s → %s diff %d (p=%s)   [p:diff %s]' % (e['k'], e['line'], e['kind'], e['cond'][:44], mark, b_['diff'], _prange(b_['p']), row_))
        if e.get('pred') and (b_['diff'] < m0[1] or b_['ok']):
            for q in e['pred']: out('        prediction for the current source (bb %d%s): true %g%%  <- %s' % (q['bb'], ', line +-1 approximation' if q.get('approx') else '', q['comb'], ', '.join('%s %g%%' % tuple(h) for h in q['heur']) or '-'))
    if len(rank) > top: out('   ... %d more (--top)' % (len(rank) - top))
    res['best'] = None
    if best_key:
        e = next(x for x in res['branches'] if x['k'] == best_key[0])
        res['best'] = dict(k=e['k'], line=e['line'], cond=e['cond'], kind=e['kind'], pred=e.get('pred'), **e['best'])
    # ---- 2) layering a second branch (same N)
    res['combo'] = None
    if depth >= 2 and res['best'] and not res['best']['ok'] and len(brs) > 1:
        firsts = [(e['k'], e['best']['dir'], e['best']['N']) for e in rank[:3] if e['best']['diff'] < m0[1]] or [best_key]
        jobs = []; meta = []; bk_ = brmap
        for k1, d1, N1 in firsts:
            for br in brs:
                if br['k'] == k1: continue
                for d2 in (1, 0):
                    N_ = inject(ctx.L, [(bk_[k1], d1), (br, d2)])
                    if N_ is None: continue
                    jobs.append((t, cu, search.diff_files(files, _files_with(files, ctx, N_)), (fn,), extra(N1), base)); meta.append((k1, d1, br['k'], d2, N1))
        R = search.pool(jobs, J); res['jobs'] += len(jobs); cb = None; ck = None
        for mt, (h, r) in zip(meta, R):
            m = _metric(r, fn)
            if _better(m, cb): cb = (not m[0], m[1], -m[2]); ck = mt
        if cb and cb < best_all:
            k1, d1, k2, d2, N1 = ck
            res['combo'] = dict(ok=not cb[0], diff=cb[1], cu=-cb[2], N=N1, sets=[dict(k=k1, dir=d1, line=bk_[k1]['i'], cond=bk_[k1]['cond'][:80]), dict(k=k2, dir=d2, line=bk_[k2]['i'], cond=bk_[k2]['cond'][:80])])
            out('  two-branch combination (N=%s): #%d=%d + #%d=%d -> %s, diff %d' % ("the compiler's own setting" if N1 is None else N1, k1, d1, k2, d2, 'match' if not cb[0] else 'differs', cb[1]))
        else: out('  %d two-branch combinations: none better than the best single branch' % len(jobs))
    # ---- 3) natural-form candidates
    res['natural'] = None
    if natural:
        focus = [x for x in brs if any(x['k'] == e['k'] for e in rank[:max(top, 8)])] if rank else brs
        cands = natural_variants(ctx, focus); jobs = []; meta = []; seen = set()
        for name, v, kind in cands:
            try: F = search.apply_variant(t, files, ctx, v)
            except Exception: continue
            mods = search.diff_files(files, F)
            if not mods or any(MARK in s for s in mods.values()): continue
            h = search.jhash(t, cu, mods, fn)
            if h in seen: continue
            seen.add(h); jobs.append((t, cu, mods, (fn,), '', base)); meta.append((name, v, kind, F))
        R = search.pool(jobs, J); res['jobs'] += len(jobs); nat = []
        target_diff = min([x for x in (res['best']['diff'] if res['best'] else None, res['combo']['diff'] if res['combo'] else None) if x is not None] or [m0[1]])
        for (name, v, kind, F), (h, r) in zip(meta, R):
            m = _metric(r, fn)
            if m is None: continue
            c, dr, nm, tc_ = search.judge(t, files, F, b0, r, fn)
            pn = ('probe:' if kind == 'probe' else '') + name
            if save and not con.execute('select 1 from attempts where target=? and func=? and pattern=? and src_hash=?', (t, fn, pn, h)).fetchone():
                search.record(t, fn, pn, h, b0, r, c, dr, nm, tc_)        # an attempt already recorded for the same source is not written again (keeps the attempt count honest)
            if m[0] or m[1] < m0[1] or r['match'] > b0['match']:
                nat.append(dict(name=name, kind=kind, ok=m[0], diff=m[1], cu=m[2], judge=c, risky=bool(getattr(v, 'risky', False)) or c == 'risky',
                                reaches_probe=m[0] or m[1] <= target_diff, _F=F))
        if save: con.commit()
        nat.sort(key=lambda x: (not x['ok'], x['judge'] in ('worse', 'illusory'), x['diff'], -x['cu']))
        d_ = '%s/probe/%s/%s' % (core.C.stage_dir, t, re.sub(r'\W+', '_', res['name'])[:60])
        for n, x in enumerate(nat[:top]):
            F = x.pop('_F'); p = '%s/nat%d' % (d_, n); shutil.rmtree(p, ignore_errors=True); os.makedirs(p, exist_ok=True)
            for f, s in search.diff_files(files, F).items(): open(p + '/' + f, 'w').write(s)
            x['patch'] = p
            x['cmd'] = ('recoder apply %s %s %s' % (t, res['name'], _q(x['name']))) if x['kind'] == 'pattern' else ('recoder apply-patch %s %s %s --note %s' % (t, p, res['name'], _q('probe:' + x['name'])))
        for x in nat[top:]: x.pop('_F', None)
        res['natural'] = dict(tried=len(jobs), found=nat[:top], more=max(0, len(nat) - top))
        if nat:
            out('  %d natural-form candidates tried -> %d better (no diagnostic markers):' % (len(jobs), len(nat)))
            for x in nat[:top]:
                out('   %-52s %s diff %d CU %d  [%s%s]%s' % (x['name'][:52], 'match' if x['ok'] else 'better', x['diff'], x['cu'], x['judge'], ', risky' if x['risky'] else '',
                                                           '  <- as good as the best diagnostic setting' if x['reaches_probe'] else ''))
                out('      %s' % x['cmd'])
        else: out('  %d natural-form candidates tried -> none better (no natural source form with that probability found yet)' % len(jobs))
    # ---- verdict
    bst = res['combo'] if (res['combo'] and (res['best'] is None or (not res['combo']['ok'], res['combo']['diff']) < (not res['best']['ok'], res['best']['diff']))) else res['best']
    nat_ok = bool(res['natural'] and any(x['ok'] and x['judge'] not in ('worse', 'illusory') for x in res['natural']['found']))
    if bst is None: v = 'no-branch'
    elif bst['ok']: v = 'probability-cause' + ('+natural' if nat_ok else '')
    elif bst['diff'] < m0[1]: v = 'probability-partial' + ('+natural' if nat_ok else '')
    else: v = 'not-probability' + ('+natural' if nat_ok else '')
    res['verdict'] = v
    msg = {'no-branch': 'no branch to diagnose', 'probability-cause': 'branch probability is the cause (matches with diagnostic markers)', 'probability-partial': 'branch probability reduces the diff but does not give a match (another cause is involved)',
           'not-probability': 'changing branch probabilities does not help - the cause is elsewhere (expression structure, types, inlining, register allocation)'}[v.split('+')[0]]
    if res['best'] and res['best']['diff'] < m0[1] or (res['best'] and res['best']['ok']):
        b_ = res['best']; msg += ': #%d L%d `%s` at true-probability %s, diff %d->%d' % (b_['k'], b_['line'], b_['cond'][:40], _prange(b_['p']), m0[1], b_['diff'])
        if b_.get('pred') and len(b_['pred']) == 1: msg += ' (prediction for the current source %g%%)' % b_['pred'][0]['comb']
    out('  verdict: %s%s' % (msg, ' · a natural form matches' if nat_ok else ''))
    res['hints'] = None
    b_ = res['best']
    if b_ and (b_['ok'] or b_['diff'] < m0[1]) and not sweep:
        out('  prediction-combination hints: not available - with the two fixed settings there is no probability window to aim at (see the note at the top)')
    elif b_ and (b_['ok'] or b_['diff'] < m0[1]) and not (b_.get('pred') and len(b_['pred']) == 1) and mode == 'patch':
        out('  prediction-combination hints: none - %s' % ('the compiler predicts several branches on that source line (%d), so the one to change cannot be told' % len(b_['pred']) if b_.get('pred') else 'no prediction of the current source was read for that branch line (--dump shows the profile dump)'))
    if b_ and b_.get('pred') and len(b_['pred']) == 1 and (b_['ok'] or b_['diff'] < m0[1]) and sweep:
        e = next(x for x in res['branches'] if x['k'] == b_['k']); allp = sorted(int(x) for x in e['cells'])
        lo = max([x for x in allp if x < min(b_['p'])] or [0]); hi = min([x for x in allp if x > max(b_['p'])] or [100])
        hs = hints(b_['pred'][0]['heur'], POOL.get((t, cu), []), lo, hi)
        res['hints'] = dict(window=[lo, hi], current=b_['pred'][0], found=[dict(p=v, how=how, combo=[list(x) for x in combo]) for v, how, combo in hs])
        if hs:
            out('  prediction-combination hints (window %d-%d%%, only heuristics observed in the dumps of this CU - now %g%% = %s):' % (lo, hi, b_['pred'][0]['comb'], ' + '.join('%s %g%%' % tuple(h) for h in b_['pred'][0]['heur'])))
            for v, how, combo in hs: out('     %5.1f%%  %s  → %s' % (v, how, ' + '.join('%s %g%%' % h for h in combo)))
        else: out('  prediction-combination hints: no one-step change (remove / add / replace) of the observed heuristics lands in the window %d-%d%%' % (lo, hi))
    if save:
        con.execute('insert into probes(target,func,at,base,result) values(?,?,?,?,?)', (t, fn, now(), os.path.basename(base), json.dumps(res, ensure_ascii=False, default=str))); con.commit()
    return res

def _q(s): return "'%s'" % s if re.search(r'[^\w@:.,/+=-]', s) else s

# ---------------------------------------------------------------- dump summary (--dump) and baseline prediction probabilities
def _sections(txt):
    """Dump text -> [(header line, body)] (per ';; Function ...')."""
    out = []; cur = None
    for l in txt.split('\n'):
        if l.startswith(';; Function '):
            cur = [l, []]; out.append(cur)
        elif cur is not None: cur[1].append(l)
    return [(h, b) for h, b in out]

def _mine(h, fn, short):
    """Does the ';; Function ...' header line of a dump belong to this function (by word boundary - rejects a name that is a prefix of another function)."""
    return any(re.search(r'(?<![\w.])%s(?![\w])' % re.escape(x), h) for x in {short, fn})

def gen_lineno(lines):
    """src lines (@N lines included) -> {src index: line number in the generated file} (linepad rule: the line after @N is line N). Approximate where overflowing lines are joined."""
    out = {}; n = 0
    for i, l in enumerate(lines):
        if l.startswith('@'):
            m = re.match(r'@(\d+)', l)
            if m: n = max(n, int(m.group(1)) - 1)
            continue
        n += 1; out[i] = n
    return out

def profile_info(txt, fn, short):
    """profile_estimate dump -> {bb: dict(comb=predicted probability in % that the condition is true, heur=[(name, %)], line=line number of the conditional, file)} (this function only)."""
    bbs = {}
    secs = [(h, b) for h, b in _sections(txt) if _mine(h, fn, short)]
    for h, b in secs:
        cur = None
        for l in b:
            m = re.match(r'Predictions for bb (\d+)', l)
            if m: cur = bbs.setdefault(int(m.group(1)), dict(comb=None, heur=[], line=None, file=None)); cur['heur'] = []; continue
            if cur is None: continue
            m = re.match(r'\s+(.*?) heuristics(?: \(ignored\))?: ([\d.]+)%', l)
            if not m: cur = None; continue
            if m.group(1) == 'combined': cur['comb'] = float(m.group(2))
            elif m.group(1) not in ('DS theory', 'first match'): cur['heur'].append((m.group(1).replace(' (on trees)', ''), float(m.group(2))))
    if secs:                                           # line number of the conditional: `[file : line:col] if (` below the bb header (<bb N>: or ;; basic block N,) of the last body
        cur = None
        for l in secs[-1][1]:
            m = re.search(r'<bb (\d+)>\s*:|;;\s+basic block (\d+),|^\s*# BLOCK (\d+)\b', l)          # gcc 4.9 / gcc 5 / gcc 4.6
            if m and not re.search(r'goto <bb', l): cur = int(m.group(1) or m.group(2) or m.group(3)); continue
            m = re.match(r'\s*\[(.+?) ?: ?(\d+)(?::\d+)?\] (?:if|switch) \(', l)        # GCC 4.9 `[file : line:col]`, GCC 5 `[file:line:col]`
            if m and cur in bbs: bbs[cur]['line'] = int(m.group(2)); bbs[cur]['file'] = os.path.basename(m.group(1).replace('\\', '/'))
    return bbs

def _dump_compile(t, cu, flags, tag):
    """Compile the baseline CU once with dump options (in a copy) -> (work directory, {kind: dump file}, error)."""
    base = core.base_dir(t)
    w = '%s/probe/%s/dump_%s_%d' % (core.C.stage_dir, t, tag, os.getpid()); shutil.rmtree(w, ignore_errors=True)
    os.makedirs(os.path.dirname(w), exist_ok=True); subprocess.run(['cp', '-al', base, w], check=True)
    if os.path.lexists(w + '/out'): shutil.rmtree(w + '/out')
    o, e = core.compile_cu(t, w, cu, ' '.join(flags)); found = {}
    for root, ds, fs in os.walk(w):
        for f in fs:
            for kind, ext in (('fnsplit', '.fnsplit'), ('inline', '.inline'), ('ira', '.ira'), ('profile', '.profile_estimate'), ('profile', '.profile')):
                if f.endswith(ext): found[kind] = os.path.join(root, f)
    return w, found, e

def predicted(t, fn, cu, ctx):
    """Prediction probabilities the compiler gives each branch of the baseline source -> {src line index (into ctx.L): [dict(bb, comb, heur)]}. {} on failure."""
    fl = core.tc(t).caps.get('dumps', {}).get('profile')
    if not fl: return {}
    name = core.src_name(t, fn); short = name.split('::')[-1]
    w, found, e = _dump_compile(t, cu, [fl], 'p_' + re.sub(r'\W+', '_', name)[:30])
    try:
        if e or 'profile' not in found: return {}
        txt = open(found['profile'], errors='replace').read(); info = profile_info(txt, fn, short)
        POOL[(t, cu)] = sorted({(m.group(1).replace(' (on trees)', ''), float(m.group(2))) for m in re.finditer(r'^\s+(.*?) heuristics: ([\d.]+)%', txt, re.M)
                                if m.group(1) not in ('DS theory', 'first match', 'combined')})
    finally: shutil.rmtree(w, ignore_errors=True)
    gl = gen_lineno(ctx.all) if ctx.fname.endswith('.src') else {i: i + 1 for i in range(len(ctx.all))}
    want = os.path.basename(core.gen_name(t, ctx.fname)); byline = {}
    for bb, d in sorted(info.items()):
        if d['line'] is None or d['comb'] is None or (d['file'] and d['file'] != want): continue
        byline.setdefault(d['line'], []).append(dict(bb=bb, comb=d['comb'], heur=d['heur']))
    out = {i - ctx.a: byline[gl[i]] for i in range(ctx.a, ctx.b + 1) if i in gl and gl[i] in byline}
    # the conditional may sit one line off the if line (expression starts on the previous line, joined lines): attached as 'approximate' only when the branch line has no prediction and the neighbouring line's prediction does not belong to another branch line
    brl = {b['i'] for b in branches(ctx.L, ctx.ob)}; used = {gl[ctx.a + i] for i in brl if ctx.a + i in gl}
    for i in sorted(brl - set(out)):
        g = gl.get(ctx.a + i); c = [x for x in (g - 1, g + 1) if x in byline and x not in used] if g else []
        if len(c) == 1: out[i] = [dict(q, approx=True) for q in byline[c[0]]]; used.add(c[0])
    return out

POOL = {}        # (target, CU) -> heuristics (name, probability in % that the condition is true) observed in the profile_estimate dump of that CU

def ds(ps):
    """Dempster-Shafer combination of GCC (predict.c combine_predictions_for_bb): list of probabilities (%) -> combined probability (%)."""
    c = None
    for p in ps:
        p = p / 100.0
        if c is None: c = p; continue
        d = c * p + (1 - c) * (1 - p)
        c = c * p / d if d else c
    return None if c is None else c * 100

def hints(cur, pool, lo, hi, n=6):
    """Combinations that remove / add / replace one heuristic of the current branch, cur=[(name, %)], so that the combined probability lands in the window (lo, hi).
    pool = the (name, %) observed in this CU - no memorised table, only values that really occur in the dumps. -> [(combined %, description, combination)]"""
    out = []; seen = set()
    def add(combo, how):
        v = ds([p for _, p in combo]); k = tuple(sorted(combo))
        if v is not None and lo < v < hi and k not in seen: seen.add(k); out.append((round(v, 1), how, combo))
    cur = [tuple(x) for x in cur]
    for i in range(len(cur)):
        add(cur[:i] + cur[i + 1:], 'remove %s %g%%' % cur[i])
        for h in pool:
            if h != cur[i]: add(cur[:i] + [h] + cur[i + 1:], 'replace %s %g%% -> %s %g%%' % (cur[i] + h))
    for h in pool: add(cur + [h], 'add %s %g%%' % h)
    for h in pool: add([h], 'alone %s %g%%' % h)
    mid = (lo + hi) / 2.0
    return sorted(out, key=lambda x: (len(x[2]) != len(cur), abs(x[0] - mid)))[:n]

def dump(t, fn, out=print, keep=False):
    """Compile the baseline CU once with dump options (in a copy) -> summary dict of the function's part (kind -> lines)."""
    fn = search.resolve(t, fn); row = db().execute('select cu from functions where target=? and func=?', (t, fn)).fetchone()
    if not row: raise SystemExit('%s %s: not in the functions table' % (t, fn))
    cu = row[0]; name = core.src_name(t, fn); short = name.split('::')[-1]
    flags = core.tc(t).caps.get('dumps', {})
    w, found, e = _dump_compile(t, cu, list(flags.values()), re.sub(r'\W+', '_', name)[:40])
    res = dict(target=t, func=fn, cu=cu, flags=flags, error=e, files={})
    if e: out('dump compile failed: %s' % e); shutil.rmtree(w, ignore_errors=True); return res
    for kind in ('profile', 'fnsplit', 'inline', 'ira'):
        p = found.get(kind)
        if not p: res[kind] = None; out('  [%s] no dump file (%s)' % (kind, flags.get(kind, '-'))); continue
        txt = open(p, errors='replace').read(); res['files'][kind] = os.path.basename(p); L = []
        if kind == 'inline':
            for l in txt.split('\n'):
                if (short in l or fn in l) and re.search(r'Inlin|inline|not inlinable|Considering|will not|Deciding|growth|Accounting size', l) and 'function body not available' not in l:
                    x = l.strip()[:200]
                    if x not in L: L.append(x)
            L = L[:40]
        elif kind == 'profile':
            info = profile_info(txt, fn, short)
            for bb, d in sorted(info.items()):
                L.append('bb %-3d line %-5s predicted true %5s%%  <- %s' % (bb, d['line'] if d['line'] is not None else '?', d['comb'], ', '.join('%s %g%%' % h for h in d['heur']) or '-'))
        else:
            for h, b in [(h, b) for h, b in _sections(txt) if _mine(h, fn, short)]:
                L.append(h.strip()[:160])
                if kind == 'fnsplit':
                    L += ['  ' + l.strip()[:170] for l in b if re.search(r'[Ss]plit|Refused|accepted|articulation|header size|Evaluating', l)][:30]
                elif kind == 'ira':
                    L += ['  ' + l.strip()[:170] for l in b if re.search(r'^\+\+\+Costs|Spill|spill|\+\+\+Overall after|New iteration|Allocno .* mem', l)][:25]
                    disp = [i for i, l in enumerate(b) if l.startswith('Disposition:')]
                    if disp:
                        cells = re.findall(r'(\d+):r(\d+)\s+(\w+)\s+(-?\d+|mem)', ' '.join(b[disp[-1] + 1:disp[-1] + 400]).split(';;')[0].split('New iteration')[0])
                        mem = [c for c in cells if c[3] == 'mem']
                        L.append('  allocation: %d pseudo registers, %d of them in memory (spill)%s' % (len(cells), len(mem), (' — r' + ',r'.join(c[1] for c in mem[:12])) if mem else ''))
        res[kind] = L
        out('  [%s] %s - %d lines' % (kind, os.path.basename(p), len(L)))
        for l in L[:40]: out('    ' + l)
    if not keep: shutil.rmtree(w, ignore_errors=True)
    else: res['workdir'] = w
    return res
