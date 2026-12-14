"""probe - branch-probability diagnosis (the __builtin_expect sweep one would otherwise do by hand).

  1. Find the conditional branches of the function (if / while / for conditions, operands of && and ||).
  2. In a diagnostic copy put `__builtin_expect(!!(cond), 0|1)` on one branch and sweep `--param builtin-expect-probability=N`; only
     that CU is compiled and the fcmp verdict / diff line count of the wanted function compared with the baseline -> at what
     percentage for which branch does the function match (or the diff become smallest).
     The sweep is a list of hit rates N from 50 up (default 50,55,65,75,85,90,95,99): a marker with direction 1 is true N % of the time,
     one with direction 0 is true 100 - N %, so each N stands for two true-probabilities - and 50 for one (both directions are the same
     compile: it is run once). A value below 50 given with --probs / [probe] probs is the hit rate 100 - p of the other direction.
     A compiler without that option (GCC before 4.9 rejects it: "invalid parameter") knows one probability for __builtin_expect, the
     hit rate 99.96 % of its predictor table. Toolchain.expect_mode says what is possible there:
       patch  [toolchain.<name>.caps] expect_patch names the compiler proper (cc1 / cc1plus): the same sweep is run with a diagnostic
              copy of it in the work directory whose hit rate is N (tools/expectpatch) - plus the compiler's own setting, shown as
              0 % / 100 % (the hit rate read from the compiler proper is printed with it).
       fixed  nothing of the kind: only the two settings of the compiler itself (shown as 1 % / 99 %), no window, no hints - said so
              in the output together with what to configure.
     The control: one hit rate is all a compile has, so a __builtin_expect the function carries by itself (a macro, header code it
     inlines: the stdio inlines of the C library, the string class of the C++ library) moves with the sweep as well. The unchanged
     source is therefore compiled at every hit rate of the sweep - always in patch mode, with the option itself (param) when the
     preprocessed CU holds a __builtin_expect at all. Where the function changes without any marker, that hit rate says nothing about
     the marked branch: its columns are printed in brackets and left out of the best, the fine sweep, the combinations, the verdict
     and the hints (the compiler's own setting, and with the option its default, stay valid - the baseline is compiled with them),
     and the files of the CU that hold a __builtin_expect are named. With no valid hit rate left the verdict is control-unstable.
  3. Without a match, two branches are set together. One compile has one hit rate N for every __builtin_expect in it, so each of the two
     is true N % or 100 - N % of the time: the direction is chosen per branch and N runs over the whole sweep (true 60 % for one and
     40 % for the other is `1` + `0` at N = 60; at N = 50 both are true 50 %, one setting per pair). The single-branch results rank
     the settings (pair_plan), the number of compiles is limited ([probe] max_combo, --combos), the search stops at a match, and the
     best combination is swept finely for its window. What one compile cannot do: one branch at 50 % and the other elsewhere.
  4. Natural source forms that give that probability (the guard / return / comparison / switch family of patterns plus the nested
     duplicate guard and dead negated guard defined here) are scored without diagnostic markers, and the natural form that matches
     or gets as close is offered.
  --dump: summarise the part of the fnsplit / ipa-inline / IRA / profile_estimate dumps that concerns this function.
Line numbers: every line named in the output (the branch list `#k L<n>`, the combination, the natural forms `...#L<n>`, the bb lines
of --dump) is the line as the compiler counts it - the line of the generated file with its #line directives applied, which is the
number in the dumps, in __LINE__ and in the line table of the original. Where the edited file has another number for that line (a
.src with '@N' pins) it is given behind it as `(src N)`. core.line_map makes the map with the line generator of the target itself;
the prediction of a branch is read from the dump through it (locate / predicted).
Diagnostic markers are written to copies in the work directory only. The source tree is read only, and guards.check rejects the markers in the apply path."""
import os, re, sys, json, glob, time, bisect, shutil, subprocess
from . import core, search, config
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
    The if / while / for conditions of the code - what stands in a comment (`//`, `/* */` on one line or over several), in a string,
    on a preprocessor line or between `#if 0` and its `#else` / `#endif` is no branch - and their top-level && / || operands. A
    condition (or an operand) that ends on a later line carries i2, the index of that line: b is then a column of line i2; pin and
    preprocessor lines in between stay where they are. The ternary operator and switch are not covered.
    i is a position in the text, not a line number anybody else uses: locate gives the branches their line numbers.
    (The numbers k count these entries in the order of the text. Until version 2 of the list a condition inside a `/* */` comment
    was counted and a condition over several lines was not: numbers written down before that may name another branch now.)"""
    from . import srctext
    M = srctext.code_mask(L); MS = srctext.code_mask(L, strings=True)
    for i in range(min(ob, len(M))): M[i] = ' ' * len(M[i])
    T = '\n'.join(M); st = [0]
    for m_ in M: st.append(st[-1] + len(m_) + 1)
    def pos(o):
        i = bisect.bisect_right(st, o) - 1
        return i, o - st[i]
    def text(a, b):
        (i, ca), (i2, cb) = pos(a), pos(b)
        if i == i2: return L[i][ca:cb]
        return ' '.join(x for x in (MS[q][(ca if q == i else 0):(cb if q == i2 else len(MS[q]))].strip() for q in range(i, i2 + 1)) if x)      # (over several lines: without the comments and the pins in between)
    def entry(a, b, kind, sub):
        (i, ca), (i2, cb) = pos(a), pos(b)
        e = dict(i=i, a=ca, b=cb, kind=kind, cond=text(a, b).strip() if sub is None else text(a, b), sub=sub)
        if i2 != i: e['i2'] = i2
        return e
    out = []
    for m in re.finditer(r'\b(if|while|for)\s*\(', T):
        o = m.end() - 1; j = PT.balanced(T, o)
        if j < 0: continue
        a, b = o + 1, j; kind = m.group(1)
        if '{' in T[a:b] or '}' in T[a:b]: continue                 # (brackets that do not belong together: a macro opens or closes one)
        if kind == 'for':
            parts = []; d = 0; s0 = a
            for x in range(a, b):
                if T[x] in '([': d += 1
                elif T[x] in ')]': d -= 1
                elif T[x] == ';' and d == 0: parts.append((s0, x)); s0 = x + 1
            parts.append((s0, b))
            if len(parts) != 3: continue
            a, b = parts[1]
        elif ';' in T[a:b]: continue
        while a < b and T[a].isspace(): a += 1
        while b > a and T[b - 1].isspace(): b -= 1
        cond = text(a, b)
        if _const_cond(T[a:b]) or MARK in cond: continue
        if re.match(r'^\s*(?:const\s+)?(?:unsigned\s+|struct\s+)?\w+[\s\*]+\w+\s*=[^=]', cond): continue          # declaration inside the condition
        out.append(entry(a, b, kind, None))
        for x, y, op in _top_split(T[a:b]):
            while x < y and T[a + x].isspace(): x += 1
            while y > x and T[a + y - 1].isspace(): y -= 1
            if y > x: out.append(entry(a + x, a + y, kind + op, op))
    for k, br in enumerate(out): br['k'] = k
    return out[:limit] if limit else out

def _end(br): return (br.get('i2', br['i']), br['b'])

def wrap(L, sets, text):
    """Put text around branches: sets = [(branch, direction)], text(direction) -> (what goes in front, what goes behind) -> a copy
    of L, or None when two of the ranges overlap (a whole condition and one of its operands). A range may end on a later line."""
    N = list(L); ins = []
    for n, (br, d) in enumerate(sets):
        for br2, _ in sets[:n]:
            if not ((br2['i'], br2['a']) >= _end(br) or _end(br2) <= (br['i'], br['a'])): return None
        o, c = text(d); ins.append((br['i'], br['a'], 0, o)); ins.append(_end(br) + (1, c))
    for i, col, close, t in sorted(ins, key=lambda x: (-x[0], -x[1], x[2])):
        N[i] = N[i][:col] + t + N[i][col:]
    return N

def locate(ctx, brs, lm=None):
    """Give the branches their line numbers (lm = core.line_map of the file of ctx) -> brs. Per branch:
      line, file  the line as the compiler counts it and the name it has for the file (the generated file, or what a #line says)
      src         the line in the edited file ctx.fname (1-based)
      at          the label used in the output: 'L<line>', with ' (src <src>)' behind it where the two numbers differ"""
    lm = lm or core.line_map(ctx.t, ctx.fname, ctx.all)
    for b in brs:
        i = ctx.a + b['i']; c = lm.cc[i] or (lm.name, i + 1)
        b['file'], b['line'] = c; b['src'] = i + 1; b['at'] = lm.where(i)
    return brs

def inject(L, sets):
    """Apply sets = [(branch, direction 0|1)] to a copy of L. None when they cannot be combined (a whole condition and one of its operands)."""
    return wrap(L, sets, lambda d: ('%s(!!(' % MARK, '), %d)' % d))

# ---------------------------------------------------------------- natural-form candidates (source forms without diagnostic markers)
def nat_dup_nested(ctx, br):
    """Nested duplicate guard: `if (C) {...}` -> `if (C) { if (C) {...} }`, `if (C) S;` -> `if (C) if (C) S;` (pure expressions only - behaviour unchanged)."""
    if br['kind'] != 'if' or br['sub'] or 'i2' in br or not PT.pure_expr(br['cond']): return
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
    if br['kind'] != 'if' or br['sub'] or 'i2' in br or not PT.pure_expr(br['cond']): return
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
    """List of (name, Variant, kind='pattern'|'probe'): all existing patterns (NAT_PATTERNS) + the probe-only natural forms at the branch sites.
    A probe-only form is named after the line of its branch as the compiler counts it (`...#L<line>`, the L of the branch list)."""
    out = []
    if any('line' not in b for b in brs): locate(ctx, brs)
    for v in search.gen_variants(ctx, [p for p in (pats or NAT_PATTERNS) if p in PT.PATTERNS]): out.append((v.name, v, 'pattern'))
    seen = set()
    for br in brs:
        for nm, g in NATURAL.items():
            try:
                for v in g(ctx, br) or ():
                    name = '%s#L%d' % (v.name, br['line'])
                    if name in seen: continue
                    seen.add(name); v.site = '%s#L%d' % (v.site, br['line']); out.append((v.name, v, 'probe'))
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

def _ptrue(d, N, own):
    """True-probability (%) of a branch marked with direction d at hit rate N (None = the compiler's own setting, own = (p for 1, p for 0))."""
    return (N if d else 100 - N) if N is not None else own[0 if d else 1]

PAIR_MIN = 64        # compiles the two-branch stage may always use (beyond it: as many as the single-branch stage took, up to [probe] max_combo)

def pair_plan(brs, tab, probs, m0, lead=()):
    """The two-branch settings worth compiling, most promising first -> [(tier, (k1, d1), (k2, d2), N)].
    A setting is two branches, a direction for each (its condition is then true N % or 100 - N % of the time) and the hit rate N of the
    compile: 4 settings per pair of branches and N - one at N = 50, where the direction says nothing (written with direction 1). The single-branch results tab[(k, d, N)] = (match, diff, CU matches) | None
    rank them:
      tier  -1     one half is a setting of lead = [(k, d, N)] (the best setting of the single branches that helped most): any other branch
                   layered onto it at its N
            0      both branches move the function when set alone (somewhere in the sweep) and neither half makes it worse than the baseline
            1, 2   one / both halves alone make it worse
            3 ...  a branch that changes nothing alone at any probability (3 for each such branch, plus the worse halves)
      then the sum of the diff lines of the two halves alone, then the distance of the two branches in source lines.
    Left out: a setting one half of which does not compile alone, and a pair whose ranges overlap (a whole condition and one of its operands)."""
    base = (m0[0], m0[1]); by = {b['k']: b for b in brs}
    live = {b['k']: any(tab.get((b['k'], d, N)) is not None and tab[(b['k'], d, N)][:2] != base for d in (1, 0) for N in probs) for b in brs}
    apart = lambda b1, b2: (b2['i'], b2['a']) >= _end(b1) or _end(b2) <= (b1['i'], b1['a'])
    out = {}
    def add(key, tier, b1, d1, b2, d2, N):
        if b1['k'] > b2['k']: b1, d1, b2, d2 = b2, d2, b1, d1
        s_ = ((b1['k'], d1), (b2['k'], d2), N)
        if s_ not in out: out[s_] = (key, (tier,) + s_)
    for k, d, N in lead:                                   # (its N may come from the fine sweep: the other half was not compiled alone at it)
        m1 = tab.get((k, d, N))
        if k not in by or m1 is None: continue
        for b2 in brs:
            if b2['k'] == k or not apart(by[k], b2): continue
            for d2 in (1, 0):
                if N == 50 and d2 == 0: continue
                m2 = tab.get((b2['k'], d2, N), base if N not in probs else None)
                if m2 is not None: add((-1, m1[1] + m2[1], abs(by[k]['i'] - b2['i']), k, b2['k'], d == d2, 0), -1, by[k], d, b2, d2, N)
    for x, b1 in enumerate(brs):
        for b2 in brs[x + 1:]:
            if not apart(b1, b2): continue
            dead = (not live[b1['k']]) + (not live[b2['k']])
            for n, N in enumerate(probs):
                for d1 in (1, 0):
                    m1 = tab.get((b1['k'], d1, N))
                    if m1 is None or (N == 50 and d1 == 0): continue
                    for d2 in (1, 0):
                        m2 = tab.get((b2['k'], d2, N))
                        if m2 is None or (N == 50 and d2 == 0): continue
                        worse = (not m1[0] and m1[1] > m0[1]) + (not m2[0] and m2[1] > m0[1])
                        add((3 * dead + worse, m1[1] + m2[1], abs(b1['i'] - b2['i']), b1['k'], b2['k'], d1 == d2, n), 3 * dead + worse, b1, d1, b2, d2, N)
    return [s_ for _, s_ in sorted(out.values(), key=lambda x: x[0])]

def _prange(ps):
    """List of true-probabilities (%) -> short notation."""
    ps = sorted(set(ps))
    if not ps: return '-'
    if len(ps) == 1: return '%d%%' % ps[0]
    return '%d~%d%%' % (ps[0], ps[-1]) if len(ps) > 2 else '%d%%, %d%%' % tuple(ps)

def fold(ps):
    """The hit rates of a sweep, from 50 up, each once. A probability below 50 is no hit rate of its own: a marker with direction 0 at
    hit rate N is true 100 - N % of the time, so p < 50 is what the hit rate 100 - p gives with the other direction (5,30,70,95 ->
    70,95: the same four true-probabilities, each compiled once)."""
    return sorted({p if p >= 50 else 100 - p for p in ps})

def _ckey(c): return (not c['ok'], c['diff'], -c['cu'])

PROGRESS_EVERY = 30     # seconds between two progress lines of a long sweep (none while it is faster than that)
def _progress(jobs, J, what, note=None, every=None, hint=''):
    """search.pool in pieces, with a line on standard error when the sweep takes long (every PROGRESS_EVERY seconds at most): how
    many compiles are done and about how long the rest will take - a sweep of some hundred compiles of a large CU runs for a
    quarter of an hour, and nothing else says that it is alive. hint: what the first line adds (how to narrow the sweep)."""
    step = max(4 * J, 24); every = PROGRESS_EVERY if every is None else every
    if len(jobs) <= 2 * step: return search.pool(jobs, J)
    say = note or (lambda s: print(s, file=sys.stderr, flush=True)); R = []; t0 = last = time.time(); fresh = 0
    for a in range(0, len(jobs), step):
        part = search.pool(jobs[a:a + step], J); R += part; fresh += sum(1 for h, r in part if not r.get('cached'))
        n = len(R); now_ = time.time(); dt = now_ - t0
        if n < len(jobs) and now_ - last >= every:
            say('  ... %s: %d of %d compiles (%d from the cache), %.0f s so far, about %.0f s left%s' % (what, n, len(jobs), n - fresh, dt, dt / n * (len(jobs) - n), hint)); last = now_; hint = ''
    return R

def bisect_sweep(lines, run, same, known=None, alias=None):
    """A sweep by bisection. lines = {key: [setting, ...]}: for every key (a branch with a direction) the settings of its sweep in
    order (hit rates from 50 up); run(jobs) compiles a list of (key, setting) and returns their results in that order; same(a, b)
    says whether two results are the same function; known = results there are already {(key, setting): result}; alias(key, setting)
    names the compile a setting really is (the two directions of one branch at 50 % are one compile).
    The two ends and the middle of every line are compiled, then the middle of every stretch whose ends differ, round by round
    (each round one call of run), until every stretch has equal ends or nothing inside. What lies between two settings that give
    the same function is not compiled: it is taken to be that function - the code is mostly a step function of the probability.
    Not always: a compiler treats a branch it takes for practically never taken in its own way, so the strongest hit rate can
    give the function of 50 % again with another one in between (hence the middle, whatever the ends say), and a change that
    comes and goes again inside one stretch is not seen.
    -> (results {(key, setting): result} for every setting of every line, assumed = the (key, setting) that were not compiled, number of compiles)"""
    al = alias or (lambda k, s_: (k, s_)); res = {al(*c): r for c, r in (known or {}).items()}; assumed = set(); n = 0
    def need(jobs):
        todo = []
        for j in jobs:
            c = al(*j)
            if c not in res and c not in todo: todo.append(c)
        if todo:
            for c, r in zip(todo, run(todo)): res[c] = r
        return len(todo)
    get = lambda k, s_: res[al(k, s_)]
    n += need([(k, s_) for k, L in lines.items() if L for s_ in (L[0], L[-1])])
    todo = [(k, 0, len(L) - 1) for k, L in lines.items()]; first = True
    while todo:
        mids = []; nxt = []
        for k, a, b in todo:
            L = lines[k]
            if b - a < 2: continue
            if not first and same(get(k, L[a]), get(k, L[b])):
                for i in range(a + 1, b):
                    c = al(k, L[i])
                    if c not in res: res[c] = get(k, L[a]); assumed.add(c)
                continue
            m = (a + b) // 2; mids.append((k, L[m])); nxt += [(k, a, m), (k, m, b)]
        n += need(mids); todo = nxt; first = False
    out = {(k, s_): get(k, s_) for k, L in lines.items() for s_ in L}
    return out, {(k, s_) for k, L in lines.items() for s_ in L if al(k, s_) in assumed}, n

def _sig(r, fn):
    """What a compile result says about the code of function fn, for telling 'the same code as before' (the comparer's numbers of
    the function and the CU match count - not the bytes)."""
    if 'error' in r: return None
    return (tuple(r.get('fdiff', {}).get(fn) or ()), r.get('match'), tuple(r.get('funcs', {}).get(fn) or ()))

def statement_check(t, fn, k, J=12, cu=None):
    """One branch measured again by `recoder isolate`: the function alone, the statement marker (no temporaries; a copy of the
    compiler proper gives the way into the guarded block its probability). -> dict(how, marker, match, best_dbt, best_at, text)
    | None when that cannot be done here (no compiler proper at hand, the function is not isolable, the branch has no place
    for the marker)."""
    try:
        from . import isolate
        if cu is not None and not core.tc(t).predict_mode(core.TARGETS[t], cu)[0]: return None      # (no compiler proper at hand: nothing to add to what the sweep said)
        r = isolate.run(t, fn, J=J, grid=True, only=[k], marker='stmt', out=lambda s: None)
        e = next((x for x in r.get('branches') or () if x['k'] == k), None)
        if e is None or e.get('how') != 'stmt': return None
        lines = [l for l in isolate.table(r) if l.lstrip().startswith('#%d ' % k)]
        return dict(how='stmt', marker=e['marker'], match=e['match'], best_dbt=e.get('best_dbt'), best_at=e['best_at'], now=r.get('now'), text=(' '.join(lines[0].split()) if lines else e['marker']) + '   (now %s)' % r.get('now'))
    except BaseException: return None

def run(t, fn, J=12, probs=None, depth=2, natural=True, only=None, top=8, out=print, save=True, refine=True, combos=None, quick=False, bisect=False, verify=False):
    """-> dict(target, func, cu, base (diff/CU), branches[...], best, combo, natural[...], verdict). The diagnosis happens in copies only.
    quick: a screen first - every branch in both directions at the strongest hit rate only; the branches whose two extremes leave the
    function as the comparer saw it (_sig) are taken as inert and get no sweep and no place in the two-branch stage (res['inert']).
    A branch that would move only between the extremes is missed: the full sweep is the default.
    bisect: the single-branch sweep by bisection (bisect_sweep) instead of the whole grid - 50 %, the strongest hit rate and the
    middle of each direction, then the middle of every stretch whose two ends give another function. What lies between two hit
    rates that give the same function is not compiled and stands in the table with that result (cells with assumed = True,
    printed with a `~`; res['sweep'] = dict(mode='bisect', compiled, grid, rounds)). For a function most of whose branches move -
    where the screen of quick leaves nearly everything to sweep - this saves a quarter to a half of the compiles; a change that
    comes and goes again between two swept hit rates is missed (a few cells in a hundred on such a function).
    Each branch carries `reference`: does the baseline (its verdict and diff count) come back at some setting that counts with the
    marker in place - where it does not, the marker may change the code by itself (res['marker_changes'], a `!` line). verify: the
    best branch is measured again by `recoder isolate` with the statement marker (statement_check: res['best']['statement'])."""
    con = db(); con.executescript(SCHEMA)
    fn = search.resolve(t, fn)
    row = con.execute('select cu, state from functions where target=? and func=?', (t, fn)).fetchone()
    base = core.base_dir(t); files = search.read_src(t, base + '/src'); ctx = search.make_ctx(t, fn, files)
    if not row or not ctx: raise SystemExit('%s %s: no CU / source position (run `recoder scan %s` first)' % (t, fn, t))
    cu = row[0]; mode, why_fixed = core.tc(t).expect_mode(core.TARGETS[t], cu)          # 'param' | 'patch' | 'fixed' (how a probability reaches this compiler)
    probs_from_config = not probs and 'probs' in core.C.raw.get('probe', {})
    given = list(probs or core.C.probe_probs) if mode != 'fixed' else []; sweep = fold(given)
    if mode == 'patch': sweep = [p for p in sweep if 0 < p < 100]
    probs = sweep + ([None] if mode != 'param' else [])        # None = the compiler's own __builtin_expect setting (the only one in fixed mode, one more in patch mode)
    own = {'patch': (100, 0), 'fixed': (99, 1)}.get(mode)       # how that setting is written as a true-probability (99.96 % rounds to 100 next to a swept 99)
    ownp = (core.tc(t).expect_own(core.TARGETS[t], cu) if mode == 'patch' else None) or 99.96
    lm = core.line_map(t, ctx.fname, ctx.all)                # line numbers: edited file -> generated file -> as the compiler counts
    brs = locate(ctx, branches(ctx.L, ctx.ob, core.C.probe_max_branch), lm)
    if only: brs = [b for b in brs if b['k'] in only]
    brmap = {b['k']: b for b in brs}
    def extra(N): return ('--param builtin-expect-probability=%d' % N) if N is not None else ''         # (patch mode: the plug-in carries the option out with the patched copy)
    b0 = search.evaluate((t, cu, {}, (fn,), '', base))[1]; m0 = _metric(b0, fn)
    if m0 is None: raise SystemExit('baseline compile failed: %s' % b0.get('error'))
    res = dict(target=t, func=fn, name=core.src_name(t, fn), cu=cu, file=ctx.fname, gen_file=lm.name, lines='exact' if lm.exact else 'approximate: %s' % lm.why, base=dict(ok=m0[0], diff=m0[1], cu_match=m0[2], cu_total=b0['total']),
               probs=probs, expect=mode, toolchain=core.tc_name(t), nbranch=len(brs), branches=[], jobs=0)
    out('%s %s [%s] baseline: %s, diff %d lines, CU matches %d/%d · %d branches · probabilities %s' % (t, res['name'], cu, 'match' if m0[0] else 'differs', m0[1], m0[2], b0['total'], len(brs),
        {'param': ','.join(map(str, sweep)), 'patch': ','.join(map(str, sweep)) + ' + the compiler\'s own setting (patched copy of the compiler proper: no --param in this GCC)',
         'fixed': 'fixed (no --param in this GCC)'}[mode]))
    if m0[0]: out('  the function already matches - nothing to diagnose'); res['verdict'] = 'already-match'; return res
    if any(p < 50 for p in given): out('  (a probability below 50 is the hit rate 100 - p of a marker with the other direction: the sweep is %s - true-probabilities %s)' % (
        ','.join(map(str, sweep)), ','.join(map(str, sorted({q for p in sweep for q in (p, 100 - p)})))))
    if mode == 'fixed':
        res['expect_why'] = why_fixed
        out('  ! only the compiler\'s own __builtin_expect setting is tried (written as true-probability 1 %% / 99 %%; its real hit rate is fixed in the compiler, 99.96 %% in GCC 4.6): %s.' % why_fixed)
        out('    Intermediate probabilities need [toolchain.%s.caps] expect_patch = ["<host path of cc1>", "<host path of cc1plus>"] - probe then compiles with a diagnostic'
            ' copy of the compiler proper whose __builtin_expect hit rate is N (the toolchain itself is not written to). Without it: no probability window, so no prediction-combination hints;'
            ' read the predictions of the current source with --dump and try the natural forms below.' % core.tc_name(t))
    bad = {}                                                # hit rates at which the unchanged source is another function already: nothing is read from them
    seen = foreign_expect(t, cu) if (mode == 'param' and sweep) else None         # (param: the control costs a compile per hit rate - run when the CU holds a __builtin_expect at all)
    if mode == 'patch' or (mode == 'param' and seen):       # control: the unchanged source at every hit rate - does the function carry a __builtin_expect of its own?
        R = search.pool([(t, cu, {}, (fn,), extra(N), base) for N in sweep], J); res['jobs'] += len(sweep)
        ctl = {N: _metric(r, fn) for N, (h, r) in zip(sweep, R)}; bad = {N: m for N, m in ctl.items() if m is None or (m[0], m[1]) != (m0[0], m0[1])}
        res['control'] = {str(N): (None if m is None else dict(ok=m[0], diff=m[1])) for N, m in ctl.items()}
        err = next((r.get('error') for h, r in R if 'error' in r), None)
        if err and all(m is None for m in ctl.values()):
            if mode == 'patch': raise SystemExit('the diagnostic copy of the compiler proper does not compile this CU: %s' % err)
            raise SystemExit('the CU does not compile with --param builtin-expect-probability: %s' % err)
        if bad:
            out('  ! control: without any marker the function changes with the hit rate (%s) - it carries a __builtin_expect of its own (macro, inlined header code) that the sweep moves too' % (
                ' '.join('%d:%s' % (N, 'error' if m is None else ('M' if m[0] else m[1])) for N, m in sorted(bad.items()))))
            okN = [N for N in sweep if N not in bad]
            valid = ([', '.join(map(str, okN))] if okN else []) + (["the compiler's own setting (p = 0 / 100)"] if mode == 'patch' else [])
            out('    one compile has one hit rate for every __builtin_expect in it, so at these hit rates the marked branch is not alone in moving: their columns are in brackets below and are'
                ' left out of the best, the combinations, the verdict and the hints. Hit rates that count: %s' % (' and '.join(valid) or 'none - nothing can be read from this sweep'))
            if seen is None: seen = foreign_expect(t, cu)
            if seen: out('    __builtin_expect in what this CU compiles: %s%s - what of it the function inlines, the inline dump tells (--dump)' % (
                ', '.join('%s x%d' % (f, n) for f, n in sorted(seen.items(), key=lambda x: (-x[1], x[0]))[:6]), ' ... (+%d files)' % (len(seen) - 6) if len(seen) > 6 else ''))
            res['unstable'] = sorted(bad); res['foreign_expect'] = seen
    live = [N for N in probs if N not in bad]              # the hit rates that are read (None = the compiler's own setting: the baseline itself is compiled with it)
    if not lm.exact: out('  ! the line generator rejects %s (%s): the line numbers below are read from the pins alone and may be off behind a stretch that overflows' % (ctx.fname, lm.why))
    try: pred = predicted(t, fn, cu, ctx, lm)             # the prediction the compiler gives each branch of the current source (profile_estimate dump)
    except Exception as e: pred = {}; out('  (baseline prediction probabilities unavailable: %r)' % (e,))
    # ---- 0) quick: the screen - both directions of every branch at the strongest setting; what does not move there is left out
    res['inert'] = []
    if quick and len(brs) > 2:
        strong = [N for N in ([max(x for x in live if x is not None)] if any(x is not None for x in live) else []) + ([None] if None in live else [])]
        jobs = []; meta = []; s0 = _sig(b0, fn)
        for br in brs:
            for d in (1, 0):
                mods = search.diff_files(files, _files_with(files, ctx, inject(ctx.L, [(br, d)])))
                for N in strong: jobs.append((t, cu, mods, (fn,), extra(N), base)); meta.append(br['k'])
        R = _progress(jobs, J, 'screen'); res['jobs'] += len(jobs); moved_ = set()
        for k, (h, r) in zip(meta, R):
            if _sig(r, fn) != s0: moved_.add(k)                 # (a compile error counts as moved: the sweep shows it)
        res['inert'] = [b['k'] for b in brs if b['k'] not in moved_]
        out('  quick: %d of %d branches move the function at the strongest setting (%s, both directions: %d compiles) - only they are swept; inert: %s' % (
            len(moved_), len(brs), ' and '.join('the compiler\'s own' if N is None else '%d %%' % N for N in strong), len(jobs), ' '.join('#%d' % k for k in res['inert']) or '-'))
        if not moved_: out('    no branch moves the function: the full sweep (without --quick) is the only way to see a branch that moves between the extremes')
        brs = [b for b in brs if b['k'] in moved_] or brs; brmap = {b['k']: b for b in brs}
    # ---- 1) one branch at a time
    grid = [N for N in probs if N is not None]; assumed = set(); tab = {}
    mods_of = {(br['k'], d): search.diff_files(files, _files_with(files, ctx, inject(ctx.L, [(br, d)]))) for br in brs for d in (1, 0)}
    full = sum(1 for br in brs for d in (1, 0) for N in probs if not (N == 50 and d == 0))
    if bisect and len(grid) > 3:                             # --bisect: what lies between two hit rates that give the same function is not compiled
        job = lambda c: (t, cu, mods_of[c[0]], (fn,), extra(c[1]), base)
        own_jobs = [((br['k'], d), None) for br in brs for d in (1, 0)] if None in probs else []
        Ro = _progress([job(c) for c in own_jobs], J, 'the compiler\'s own setting') if own_jobs else []       # (the screen compiled these: from the cache)
        for c, (h, r) in zip(own_jobs, Ro): tab[(c[0][0], c[0][1], None)] = _metric(r, fn)
        ran = [0]
        def run_(todo):
            ran[0] += 1
            return [r for h, r in _progress([job(c) for c in todo], J, '%s %s single-branch sweep by bisection, round %d' % (t, res['name'], ran[0]))]
        R_, asm, nb = bisect_sweep({(br['k'], d): list(grid) for br in brs for d in (1, 0)}, run_, lambda x, y: _sig(x, fn) == _sig(y, fn),
                                   alias=lambda k, N: ((k[0], 1), N) if N == 50 else (k, N))
        for (k_, N), r in R_.items(): tab[(k_[0], k_[1], N)] = _metric(r, fn)
        assumed = {(k_[0], k_[1], N) for k_, N in asm}; nsingle = nb + len(own_jobs); res['jobs'] += nsingle
        res['sweep'] = dict(mode='bisect', compiled=nsingle, grid=full, rounds=ran[0])
        out('  bisect: single-branch sweep by bisection - %d compiles instead of the %d of the grid (%d branches x 2 directions x %d settings); what lies between two hit rates that give the same function is not compiled (marked ~)' % (
            nsingle, full, len(brs), len(probs)))
    else:
        jobs = []; meta = []
        for br in brs:
            for d in (1, 0):
                for N in probs:
                    if N == 50 and d == 0: continue                    # 50 %: the direction says nothing - one compile
                    jobs.append((t, cu, mods_of[(br['k'], d)], (fn,), extra(N), base)); meta.append((br['k'], d, N))
        R = _progress(jobs, J, '%s %s single-branch sweep (%d branches x 2 directions x %d settings)' % (t, res['name'], len(brs), len(probs)),
                      hint=' - `--bisect` sweeps by bisection' + ('' if quick else ', `--quick` screens the branches first') + ', `--branch` / `--depth 1` narrow the sweep')
        res['jobs'] += len(jobs); nsingle = len(jobs); res['sweep'] = dict(mode='grid', compiled=nsingle, grid=full)
        for (k, d, N), (h, r) in zip(meta, R): tab[(k, d, N)] = _metric(r, fn)
    if 50 in probs:
        for br in brs: tab[(br['k'], 0, 50)] = tab[(br['k'], 1, 50)]
    best_all = None; best_key = None
    for br in brs:
        k = br['k']; cells = {}; bb = None; bk = None; nerr = 0
        for d in (1, 0):
            for N in probs:
                if N == 50 and d == 0: continue
                m = tab[(k, d, N)]
                if m is None: nerr += 1; continue
                p = (N if d else 100 - N) if N is not None else own[0 if d else 1]
                c = dict(ok=m[0], diff=m[1], cu=m[2], dir=d, N=N)
                if N in bad: c['unstable'] = True                                   # (the control moved at this hit rate: shown, not read)
                if (k, d, N) in assumed or (N == 50 and (k, 1, 50) in assumed): c['assumed'] = True      # (--bisect: not compiled - it lies between two hit rates that give the same function)
                if p not in cells or _ckey(c) < _ckey(cells[p]): cells[p] = c      # (two settings for one true-probability: the better one stands for it - the row and the best never disagree)
                if N not in bad and _better(m, bb): bb = (not m[0], m[1], -m[2]); bk = (d, N)
        ps = [p for p, c in cells.items() if bb and _ckey(c) == bb and not c.get('unstable')]
        e = dict(k=k, line=br['line'], file=br['file'], src_line=br['src'], at=br['at'], kind=br['kind'], cond=br['cond'][:80], cells={str(p): cells[p] for p in sorted(cells)}, err=nerr, pred=pred.get(br['i']),
                 best=dict(ok=not bb[0], diff=bb[1], cu=-bb[2], dir=bk[0], N=bk[1], p=sorted(ps)) if bb else None)
        # does the baseline come back with the marker in place? Where it does at no setting that counts, the marker itself changes the code
        # (it is an expression: temporaries, another way to put && / || together) and what the row shows is marker and probability together
        e['reference'] = any(tab.get((k, d, N)) is not None and tab[(k, d, N)][:2] == m0[:2] for d in (1, 0) for N in probs if N not in bad)
        res['branches'].append(e)
        if bb and (best_all is None or bb < best_all): best_all = bb; best_key = (k, bk[0], bk[1])
    rank = sorted([e for e in res['branches'] if e['best']], key=lambda e: (not e['best']['ok'], e['best']['diff'], -e['best']['cu']))
    # ---- 1b) fine sweep: for the two most improved branches sweep again around the best probability in steps of 1-2 %
    if refine and sweep and not bad:                         # (with an unstable control the hit rates between the swept ones are not known to be stable: none is added)
        jobs = []; meta = []
        for e in [x for x in rank if x['best']['diff'] < m0[1] or x['best']['ok']][:2]:
            d = e['best']['dir']; kb_ = _ckey(e['best']); ps = sorted(sweep)
            Ns = sorted(c['N'] for c in e['cells'].values() if c['N'] is not None and (c['dir'] == d or c['N'] == 50) and _ckey(c) == kb_)
            if not Ns: continue                                    # best only with the compiler's own setting: nothing between 99 and it
            lo = max([x for x in ps if x < Ns[0]] or [50]); hi = min([x for x in ps if x > Ns[-1]] or [100])
            sides = [(d, [n for n in range(lo + 1, hi) if n not in ps and 50 < n < 100])]
            if Ns[0] == 50:                                        # the best stretch reaches 50 %: it may go on beyond it - the other direction, up to its first hit rate that was worse
                No = [c['N'] for c in e['cells'].values() if c['N'] not in (None, 50) and c['dir'] != d and _ckey(c) == kb_]
                h2 = min([x for x in ps if x > max(No + [50])] or [100]); sides.append((1 - d, [n for n in range(51, h2) if n not in ps and n < 100]))
            for dd, fine in sides:
                fine = fine[::max(1, -(-len(fine) // 14))]
                mods = search.diff_files(files, _files_with(files, ctx, inject(ctx.L, [(brmap[e['k']], dd)])))
                for N in fine: jobs.append((t, cu, mods, (fn,), extra(N), base)); meta.append((e, dd, N))
        R = search.pool(jobs, J); res['jobs'] += len(jobs)
        for (e, d, N), (h, r) in zip(meta, R):
            m = _metric(r, fn); tab[(e['k'], d, N)] = m
            if m is None: continue
            pp = N if d else 100 - N; e['cells'][str(pp)] = dict(ok=m[0], diff=m[1], cu=m[2], dir=d, N=N)
            k_ = (not m[0], m[1], -m[2]); kb = _ckey(e['best'])
            if k_ < kb: e['best'] = dict(ok=m[0], diff=m[1], cu=m[2], dir=d, N=N, p=[pp])
            elif k_ == kb and pp not in e['best']['p']: e['best']['p'] = sorted(e['best']['p'] + [pp])
            if best_all is None or k_ < best_all: best_all = k_; best_key = (e['k'], d, N)
        rank = sorted([e for e in res['branches'] if e['best']], key=lambda e: (not e['best']['ok'], e['best']['diff'], -e['best']['cu']))
        if jobs: out('  fine sweep: %d settings (around the best probability of the top branches)' % len(jobs))
    out('  best per branch (p = probability that the condition is true; %s; baseline diff %d%s):' % (lm.legend(), m0[1], "; 0 / 100 = the compiler's own __builtin_expect, %g / %g %%" % (round(100 - ownp, 2), ownp) if mode == 'patch' else ''))
    wat = max([len(e['at']) for e in rank[:top]] or [0])
    for e in rank[:top]:
        b_ = e['best']; mark = 'match' if b_['ok'] else ('better' if b_['diff'] < m0[1] else ('same' if b_['diff'] == m0[1] else 'worse'))
        row_ = ' '.join(('(%s:%s)' if c.get('unstable') else '%s:%s') % (p, ('M' if c['ok'] else str(c['diff'])) + ('~' if c.get('assumed') else '')) for p, c in sorted(e['cells'].items(), key=lambda x: int(x[0])))
        out('   #%-2d %-*s %-6s %-44s → %s diff %d (p=%s)   [p:diff %s]%s' % (e['k'], wat, e['at'], e['kind'], e['cond'][:44], mark, b_['diff'], _prange(b_['p']), row_, '' if e.get('reference', True) else '   ! marker: the baseline comes back at no setting'))
        if e.get('pred') and (b_['diff'] < m0[1] or b_['ok']):
            for q in e['pred']: out('        prediction for the current source (bb %d%s): true %g%%  <- %s' % (q['bb'], ', line +-1 approximation' if q.get('approx') else '', q['comb'], pred_text(q)))
    if len(rank) > top: out('   ... %d more (--top)' % (len(rank) - top))
    res['best'] = None
    if best_key:
        e = next(x for x in res['branches'] if x['k'] == best_key[0])
        res['best'] = dict(k=e['k'], line=e['line'], file=e['file'], src_line=e['src_line'], at=e['at'], cond=e['cond'], kind=e['kind'], pred=e.get('pred'), reference=e.get('reference', True), **e['best'])
    nomark = [e['k'] for e in res['branches'] if not e.get('reference', True)]; res['marker_changes'] = nomark
    if nomark:
        out('  ! marker: with the marker on %s the function is the baseline at no setting of the sweep - the marker itself may change the code there (an expression: temporaries, operands of && / || put together another way; or the probability the compiler gives the branch lies between two settings): what these rows show can be marker and probability together.' % (
            ', '.join('#%d' % k for k in nomark[:16]) + (' ...' if len(nomark) > 16 else '')))
        out('    `recoder isolate %s %s --grid` measures a branch with a statement marker that leaves the function as it is (where the compiler proper is at hand: caps.expect_patch), and says for every row whether it can be read as a probability' % (t, res['name']))
    if verify and res['best'] and (res['best']['ok'] or res['best']['diff'] < m0[1]):
        res['best']['statement'] = st_ = statement_check(t, fn, res['best']['k'], J, cu)
        if st_: out('  the best branch #%d again, by itself and with the statement marker (no temporaries - `recoder isolate`): %s' % (res['best']['k'], st_['text']))
    # ---- 2) two branches together: direction and probability per branch (one hit rate N per compile: each is true N % or 100 - N %)
    res['combo'] = None; res['pairs'] = None
    if depth >= 2 and res['best'] and not res['best']['ok'] and len(brs) > 1:
        lead = [(e['k'], e['best']['dir'], e['best']['N']) for e in rank[:3] if e['best']['diff'] < m0[1]]       # as before: the best settings of the single branches, any other branch layered on
        plan = pair_plan(brs, tab, live, m0, [x for x in lead if x[2] not in bad]); bk_ = brmap
        limit = combos if combos is not None else min(core.C.probe_max_combo, max(PAIR_MIN, nsingle))
        def pjobs(sets):
            return [(t, cu, search.diff_files(files, _files_with(files, ctx, inject(ctx.L, [(bk_[a[0]], a[1]), (bk_[b[0]], b[1])]))), (fn,), extra(N), base) for a, b, N in sets]
        done = {}; order = []; pos = 0; stop = 'all'; step = max(2 * J, 16)
        while pos < len(plan):
            if pos >= limit: stop = 'limit'; break
            end = min(pos + step, limit, len(plan))
            cut = next((q for q in range(pos + J, end) if plan[q][0] != plan[q - 1][0]), end)        # a batch ends where the next tier begins (once it keeps every worker busy)
            part = [x[1:] for x in plan[pos:cut]]; pos += len(part)
            R = search.pool(pjobs(part), J); res['jobs'] += len(part)
            for st_, (h, r) in zip(part, R): done[st_] = _metric(r, fn); order.append(st_)
            if any(done[st_] is not None and done[st_][0] for st_ in part): stop = 'match'; break
        res['pairs'] = dict(tried=len(order), of=len(plan), limit=limit, stop=stop, tier=plan[len(order) - 1][0] if order else None)
        cb = None; ck = None
        for st_ in order:
            m = done[st_]
            if _better(m, cb): cb = (not m[0], m[1], -m[2]); ck = st_
        out('  two-branch combinations: %d of %d settings compiled (two branches, a direction for each, one hit rate N per compile; ranked by the single-branch results%s)' % (
            len(order), len(plan), {'match': '; stopped at a match', 'limit': '; limit %d - [probe] max_combo / --combos' % limit, 'all': ''}[stop]))
        if cb and cb < best_all:
            (k1, d1), (k2, d2), N1 = ck; row = {s_[2]: m for s_, m in done.items() if s_[:2] == ck[:2]}
            kb = lambda m: None if m is None else (not m[0], m[1], -m[2])
            def more(Ns):                                          # the same two directions at other hit rates
                Ns = [N for N in Ns if N not in row]
                if not Ns: return
                R = search.pool(pjobs([((k1, d1), (k2, d2), N) for N in Ns]), J); res['jobs'] += len(Ns)
                for N, (h, r) in zip(Ns, R): row[N] = _metric(r, fn)
            more([N for N in live if tab.get((k1, d1, N)) is not None and tab.get((k2, d2, N)) is not None])       # the rest of the sweep: the window of the combination
            if refine and sweep and not bad:                       # and finely around it, as for a single branch
                Ns = sorted(N for N, m in row.items() if N is not None and kb(m) == min(x for x in map(kb, row.values()) if x is not None))
                if Ns:
                    ps = sorted(sweep); lo = max([x for x in ps if x < Ns[0]] or [50]); hi = min([x for x in ps if x > Ns[-1]] or [100])
                    fine = [n for n in range(lo + 1, hi) if n not in ps and 50 < n < 100]; more(fine[::max(1, -(-len(fine) // 14))])
            cb = min(x for x in map(kb, row.values()) if x is not None)
            win = sorted((N for N, m in row.items() if kb(m) == cb), key=lambda N: (N is None, N or 0))
            if N1 not in win: N1 = win[0]
            sets = []
            for k, d in ((k1, d1), (k2, d2)):
                sets.append(dict(k=k, dir=d, p=_ptrue(d, N1, own), ps=sorted(_ptrue(d, N, own) for N in win), tried=sorted(_ptrue(d, N, own) for N, m in row.items() if m is not None),
                                 line=bk_[k]['line'], file=bk_[k]['file'], src_line=bk_[k]['src'], at=bk_[k]['at'], cond=bk_[k]['cond'][:80], pred=pred.get(bk_[k]['i'])))
            res['combo'] = dict(ok=not cb[0], diff=cb[1], cu=-cb[2], N=N1, window=win, sets=sets,
                                cells={('own' if N is None else str(N)): (None if m is None else dict(ok=m[0], diff=m[1], cu=m[2])) for N, m in row.items()})
            nw = [N for N in win if N is not None]
            out('  two-branch combination: %s -> %s, diff %d' % (' + '.join('#%d %s `%s` true %s' % (x['k'], x['at'], x['cond'][:32], _prange(x['ps'])) for x in sets), 'match' if not cb[0] else 'differs', cb[1]))
            out('      markers %s at hit rate %s   [N:diff %s]' % (', '.join('#%d=%d' % (x['k'], x['dir']) for x in sets),
                ' and '.join(([('N=%d' % nw[0]) if len(nw) == 1 else 'N=%d~%d' % (nw[0], nw[-1])] if nw else []) + (["the compiler's own setting"] if None in win else [])),
                ' '.join('%s:%s' % ('own' if N is None else N, 'error' if m is None else ('M' if m[0] else m[1])) for N, m in sorted(row.items(), key=lambda x: (x[0] is None, x[0] or 0)))))
        else: out('  two-branch combinations: none better than the best single branch')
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
            if save and not con.execute('select 1 from attempts where target=? and func=? and src_hash=? and (pattern=? or (? and pattern like ?))',
                                        (t, fn, h, pn, kind == 'probe', 'probe:%s@%%' % v.pat)).fetchone():      # (a probe-only form carries a line number in its name: the same source under an older numbering is the same attempt)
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
    if bst is None: v = 'control-unstable' if (bad and brs) else 'no-branch'
    elif bst['ok']: v = 'probability-cause' + ('+natural' if nat_ok else '')
    elif bst['diff'] < m0[1]: v = 'probability-partial' + ('+natural' if nat_ok else '')
    else: v = 'not-probability' + ('+natural' if nat_ok else '')
    res['verdict'] = v
    msg = {'no-branch': 'no branch to diagnose', 'control-unstable': 'undecided - the function changes with the hit rate without any marker at every hit rate of the sweep (a __builtin_expect of its own), so no column says anything about a marked branch',
           'probability-cause': 'branch probability is the cause (matches with diagnostic markers)', 'probability-partial': 'branch probability reduces the diff but does not give a match (another cause is involved)',
           'not-probability': 'changing branch probabilities does not help - the cause is elsewhere (expression structure, types, inlining, register allocation)'}[v.split('+')[0]]
    if bst is not None and bst is res['combo']:
        msg += ': %s, diff %d->%d' % (' + '.join('#%d %s `%s` at true-probability %s' % (x['k'], x['at'], x['cond'][:40], _prange(x['ps'])) for x in bst['sets']), m0[1], bst['diff'])
    elif res['best'] and res['best']['diff'] < m0[1] or (res['best'] and res['best']['ok']):
        b_ = res['best']; msg += ': #%d %s `%s` at true-probability %s, diff %d->%d' % (b_['k'], b_['at'], b_['cond'][:40], _prange(b_['p']), m0[1], b_['diff'])
        if b_.get('pred') and len(b_['pred']) == 1: msg += ' (prediction for the current source %g%%)' % b_['pred'][0]['comb']
    if bad and bst is not None:
        msg += ' · read from the hit rates %s only: the control is unstable at %s%s' % (', '.join(['own' if N is None else str(N) for N in live]) or '-', ', '.join(map(str, sorted(bad))),
                                                                                      '' if bst['ok'] else ' - a window that lies there is not seen')
    out('  verdict: %s%s' % (msg, ' · a natural form matches' if nat_ok else ''))
    res['hints'] = None
    def hint(pr, ps, allp, who='', ends=(0, 100)):
        """Hints for one branch: its prediction pr of the current source, the true-probabilities ps that gave the best result, allp all that were
        tried (the window ends at the nearest one that was worse, or at ends where nothing beyond was tried)."""
        if not ps:                                             # (no true-probability stands for the best result: no window to aim at)
            out('  prediction-combination hints%s: none - no probability of the sweep stands for the best result, so there is no window to aim at' % who); return None
        lo = max([x for x in allp if x < min(ps)] or [ends[0]]); hi = min([x for x in allp if x > max(ps)] or [ends[1]])
        kinds = KINDS.get((t, cu)); hs = hints(pr['heur'], POOL.get((t, cu), []), lo, hi, kinds=kinds)
        if hs:
            out('  prediction-combination hints%s (window %d-%d%%, only heuristics observed in the dumps of this CU - now %g%% = %s):' % (who, lo, hi, pr['comb'], pred_text(pr, ' + ') if pr['heur'] else 'no heuristic'))
            for v, how, combo in hs: out('     %5.1f%%  %s  → %s' % (v, how, combo_text(combo, kinds) or 'no heuristic left (50%)'))
            if any(how.startswith(('remove opcode', 'replace opcode')) for v, how, combo in hs): out('        ' + OPCODE_HOW)
        else: out('  prediction-combination hints%s: no one-step change (remove / add / replace) of the observed heuristics lands in the window %d-%d%%' % (who, lo, hi))
        return dict(window=[lo, hi], current=pr, found=[dict(p=v, how=how, combo=[list(x) for x in combo]) for v, how, combo in hs])
    if probs_from_config and sweep and 50 not in sweep and not (bst is not None and bst['ok']):
        out('  note: the sweep of [probe] probs has no 50 - a window that lies between the swept %d and %d %% is not tried (the default sweep is %s; --probs 50,... for one run)' % (100 - min(sweep), min(sweep), ','.join(map(str, config.DEFAULT_PROBS))))
    b_ = res['best']
    if b_ and (b_['ok'] or b_['diff'] < m0[1]) and not sweep:
        out('  prediction-combination hints: not available - with the two fixed settings there is no probability window to aim at (see the note at the top)')
    elif b_ and (b_['ok'] or b_['diff'] < m0[1]) and not (b_.get('pred') and len(b_['pred']) == 1) and mode == 'patch':
        out('  prediction-combination hints: none - %s' % ('the compiler predicts several branches on that source line (%d), so the one to change cannot be told' % len(b_['pred']) if b_.get('pred') else 'no prediction of the current source was read for that branch line (--dump shows the profile dump)'))
    if b_ and b_.get('pred') and len(b_['pred']) == 1 and (b_['ok'] or b_['diff'] < m0[1]) and sweep and bad and not [N for N in sweep if N not in bad]:
        out("  prediction-combination hints: none - the control is unstable at every swept hit rate; the compiler's own setting alone gives no window to aim at")
    elif b_ and b_.get('pred') and len(b_['pred']) == 1 and (b_['ok'] or b_['diff'] < m0[1]) and sweep:
        e = next(x for x in res['branches'] if x['k'] == b_['k'])
        res['hints'] = hint(b_['pred'][0], b_['p'], sorted(int(x) for x, c in e['cells'].items() if not c.get('unstable')))
    if bst is not None and bst is res['combo'] and sweep:              # the combination is the best setting: each of its branches has a window of its own -
        for x in bst['sets']:                                           # both moved with the one hit rate, so the two windows hold together (a marker keeps its side of 50 %)
            if x.get('pred') and len(x['pred']) == 1 and x['ps']:
                x['hints'] = hint(x['pred'][0], x['ps'], x['tried'], ' for #%d of the combination (both branches at once)' % x['k'], (50, 100) if x['dir'] else (0, 50))
            else: x['hints'] = None; out('  prediction-combination hints for #%d of the combination: none - %s' % (x['k'], 'the compiler predicts several branches on that source line' if x.get('pred') else 'no prediction of the current source was read for that branch line (--dump shows the profile dump)'))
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

def profile_info(txt, fn, short):
    """profile_estimate dump -> {bb: dict(comb=predicted probability in % that the condition is true, heur=[(name, %)], line=line number of the conditional, file)} (this function only).
    The compiler combines the predictions of a branch in one of two ways and says in the dump which: all of them together (DS theory), or
    - when the strongest is of the kind that decides alone (a loop exit, a loop branch, __builtin_expect ...) - that one only (first
    match), the others marked `(ignored)`. A bb combined by first match carries how='first match' and ignored=[(name, %)], the
    predictions that are in heur and do not count; any other bb has neither key."""
    bbs = {}
    secs = [(h, b) for h, b in _sections(txt) if _mine(h, fn, short)]
    for h, b in secs:
        cur = None
        for l in b:
            m = re.match(r'Predictions for bb (\d+)', l)
            if m: cur = bbs.setdefault(int(m.group(1)), dict(comb=None, heur=[], line=None, file=None)); cur['heur'] = []; cur.pop('how', None); cur.pop('ignored', None); continue
            if cur is None: continue
            m = re.match(r'\s+(.*?) heuristics( \(ignored\))?: ([\d.]+)%', l)
            if not m: cur = None; continue
            if m.group(1) == 'combined': cur['comb'] = float(m.group(3))
            elif m.group(1) == 'first match':
                if not m.group(2): cur['how'] = 'first match'; cur.setdefault('ignored', [])
            elif m.group(1) != 'DS theory':
                x = (m.group(1).replace(' (on trees)', ''), float(m.group(3))); cur['heur'].append(x)
                if m.group(2): cur.setdefault('ignored', []).append(x)
    for d in bbs.values():
        if d.get('how') != 'first match': d.pop('ignored', None)       # (only a first match leaves predictions out)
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

def by_line(info, lm):
    """profile_info -> {(file, line) as the compiler counts: [dict(bb, comb, heur)]} (lm.name stands for a bb without a file name)."""
    out = {}
    for bb, d in sorted(info.items()):
        if d['line'] is not None and d['comb'] is not None:
            out.setdefault((d['file'] or lm.name, d['line']), []).append(dict(dict(bb=bb, comb=d['comb'], heur=d['heur']), **({'how': d['how'], 'ignored': d.get('ignored', [])} if d.get('how') else {})))
    return out

def attach(ctx, lm, byline):
    """The predictions of the dump at the lines of the function -> {index into ctx.L: [dict(bb, comb, heur)]}. A line of the edited file
    is looked up by the (file, line) the compiler counts for it (lm.cc) - never by its position in the edited file, which '@N' pins and
    #line directives make another number. Lines the generator joined share a line and get the same list."""
    at = lambda i: lm.cc[ctx.a + i]
    out = {i: byline[at(i)] for i in range(len(ctx.L)) if at(i) in byline}
    # the conditional may sit one line off the if line (expression starts on the previous line): attached as 'approximate' only when the branch line has no prediction and the neighbouring line's prediction does not belong to another branch line
    brl = {b['i'] for b in branches(ctx.L, ctx.ob)}; used = {at(i) for i in brl if at(i)}
    for i in sorted(brl - set(out)):
        g = at(i); c = [x for x in ((g[0], g[1] - 1), (g[0], g[1] + 1)) if x in byline and x not in used] if g else []
        if len(c) == 1: out[i] = [dict(q, approx=True) for q in byline[c[0]]]; used.add(c[0])
    return out

def predicted(t, fn, cu, ctx, lm=None):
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
        KINDS[(t, cu)] = kinds_of(txt)
    finally: shutil.rmtree(w, ignore_errors=True)
    lm = lm or core.line_map(t, ctx.fname, ctx.all)
    return attach(ctx, lm, by_line(info, lm))

POOL = {}        # (target, CU) -> heuristics (name, probability in % that the condition is true) observed in the profile_estimate dump of that CU
KINDS = {}       # (target, CU) -> kinds_of the same dump: which heuristics decide alone (first match)

def kinds_of(txt):
    """profile_estimate dump -> dict(first = names of the heuristics that were seen deciding a branch alone (first match), ds = names
    seen counting in a branch combined by DS theory, over = {(a, b)}: a first-match heuristic a that was used while b, another
    first-match heuristic of the same branch, was ignored). Read from what the compiler printed, like the probabilities: a heuristic
    that was only ever ignored is in neither set, and what it would do is not known."""
    first = set(); dsn = set(); bbs = []; cur = None
    for l in txt.split('\n'):
        if l.startswith('Predictions for bb '): cur = dict(fm=False, used=[], ign=[]); bbs.append(cur); continue
        if cur is None: continue
        m = re.match(r'\s+(.*?) heuristics( \(ignored\))?: ([\d.]+)%', l)
        if not m: cur = None; continue
        n = m.group(1).replace(' (on trees)', '')
        if n == 'first match': cur['fm'] = not m.group(2)
        elif n not in ('DS theory', 'combined'): cur['ign' if m.group(2) else 'used'].append(n)
    for b in bbs: (first if b['fm'] else dsn).update(b['used'])
    over = {(a, x) for b in bbs if b['fm'] for a in b['used'] for x in b['ign'] if x in first and x != a}
    return dict(first=first, ds=dsn - first, over=over)

def combine(combo, kinds=None):
    """The probability (%) the compiler gives a branch with the predictions combo = [(name, %)] -> (value, the predictions that count)
    or (None, None) when the dumps do not tell: no prediction is 50 %; when one of them decides alone (kinds['first']) it is that
    one - of several the one seen winning over the others (kinds['over']); otherwise all of them by DS theory. Without kinds: DS theory."""
    if not combo: return 50.0, []
    if len(combo) == 1: return combo[0][1], list(combo)                  # (alone it is the prediction, whatever its kind)
    K = kinds or dict(first=set(), ds=set(), over=set()); f = [h for h in combo if h[0] in K['first']]
    if kinds is not None and any(h[0] not in K['first'] and h[0] not in K['ds'] for h in combo): return None, None       # a heuristic only ever seen ignored
    if not f: return ds([p for _, p in combo]), list(combo)
    names = {h[0] for h in f}
    top = [h for h in f if all(n == h[0] or (h[0], n) in K['over'] for n in names)]
    if len({h[0] for h in top}) != 1 or len({h for h in top}) != 1: return None, None        # which of two deciding heuristics comes first is not in the dumps
    return top[0][1], [top[0]]

def pred_text(q, sep=', '):
    """A prediction of the current source (by_line entry) as text: the heuristics that count, and behind `first match:` the one that
    decides alone with the ones the compiler left out for it."""
    h = [tuple(x) for x in q.get('heur') or ()]
    if q.get('how') != 'first match': return sep.join('%s %g%%' % x for x in h) or '-'
    ign = [tuple(x) for x in q.get('ignored') or ()]; used = list(h)
    for x in ign:
        if x in used: used.remove(x)
    return 'first match: %s%s' % (sep.join('%s %g%%' % x for x in used) or '-', ' (not used: %s)' % ', '.join('%s %g%%' % x for x in ign) if ign else '')

def combo_text(combo, kinds=None):
    """A combination of a hint as text: the predictions joined by +, or the one that decides alone and what it leaves out."""
    v, used = combine(combo, kinds)
    if used is None or len(used) == len(combo): return ' + '.join('%s %g%%' % h for h in combo)
    rest = list(combo)
    for x in used: rest.remove(x)
    return 'first match: %s (not used: %s)' % (' + '.join('%s %g%%' % h for h in used), ', '.join('%s %g%%' % h for h in rest))

def foreign_expect(t, cu):
    """Where the CU, as the compiler reads it, holds a __builtin_expect: {file: how often} from the preprocessed text of the current
    sources (the #-lines name the files). The diagnostic markers are not in the sources, so whatever is found belongs to the code
    itself - macros, header functions the CU may inline - and moves with the hit rate of a sweep. None when the CU cannot be
    preprocessed (then nothing is known), {} when there is none."""
    w = None
    try:
        base = core.base_dir(t); w = '%s/probe/%s/pp_%s_%d' % (core.C.stage_dir, t, re.sub(r'\W+', '_', cu)[:30], os.getpid()); shutil.rmtree(w, ignore_errors=True)
        os.makedirs(os.path.dirname(w), exist_ok=True); subprocess.run(['cp', '-al', base, w], check=True, capture_output=True)
        if os.path.lexists(w + '/out'): shutil.rmtree(w + '/out')
        o, e = core.compile_cu(t, w, cu, '-E')
        if e or not o: return None
        out = {}; cur = '?'
        with open(o, errors='replace') as f:
            for l in f:
                m = re.match(r'#(?:line)? ?\d+ "(.*)"', l)
                if m: cur = os.path.basename(m.group(1).replace('\\', '/')); continue
                n = len(re.findall(r'\b__builtin_expect\s*\(', l))
                if n: out[cur] = out.get(cur, 0) + n
        return out
    except Exception: return None
    finally:
        if w: shutil.rmtree(w, ignore_errors=True)

def ds(ps):
    """Dempster-Shafer combination of GCC (predict.c combine_predictions_for_bb): list of probabilities (%) -> combined probability (%)."""
    c = None
    for p in ps:
        p = p / 100.0
        if c is None: c = p; continue
        d = c * p + (1 - c) * (1 - p)
        c = c * p / d if d else c
    return None if c is None else c * 100

OPCODE_HOW = ('an opcode prediction is taken off without touching the others by joining the comparison with a non-short-circuit `&` to a pure comparison that is '
              'already true there - `if ((a == b) & (n >= 0))`: the branch then tests a 0 / 1 value against 0, which the opcode heuristic does not predict '
              '(a branch no heuristic predicts is 50 %); the bytes stay the same only where the compiler can prove the added comparison and drops it - check them')

def hints(cur, pool, lo, hi, n=6, kinds=None):
    """Combinations that remove / add / replace one heuristic of the current branch, cur=[(name, %)], so that the combined probability lands in the window (lo, hi).
    pool = the (name, %) observed in this CU - no memorised table, only values that really occur in the dumps. -> [(combined %, description, combination)]
    A branch that no heuristic predicts is 50 %: removing the only heuristic gives that (an empty combination).
    kinds (kinds_of the dump): the heuristics that decide alone - a combination that holds one has its probability, whatever else is
    in it (combine); one whose outcome the dumps do not tell is left out. Without kinds everything is combined by DS theory."""
    out = []; seen = set()
    def add(combo, how):
        v = combine(combo, kinds)[0]; k = tuple(sorted(combo))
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

def _src_lines(t, fn):
    """(line map of the file that holds the function, {(file, line) as the compiler counts: [indices into that file]}) - (None, {}) when the function is not found."""
    try:
        ctx = search.make_ctx(t, fn, search.read_src(t, core.base_dir(t) + '/src'))
        if ctx is None: return None, {}
        lm = core.line_map(t, ctx.fname, ctx.all); return lm, lm.back()
    except (OSError, KeyError): return None, {}

def _dump_line(d, lm, back):
    """The line of a bb in the --dump summary: the compiler's number (with the file when it is not the file of the function) and, where
    the edited file numbers that line differently, `(src N)` - the same two numbers as in the branch list."""
    if d['line'] is None: return '?'
    if lm is None: return str(d['line'])
    f = d['file'] or lm.name; src = back.get((f, d['line']), [])
    return ('' if f == lm.name else f + ':') + str(d['line']) + (' (src %s)' % '/'.join(str(i + 1) for i in src) if src and (f != lm.name or src != [d['line'] - 1]) else '')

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
        txt = open(p, errors='replace').read(); res['files'][kind] = os.path.basename(p); L = []; note = ''
        if kind == 'inline':
            for l in txt.split('\n'):
                if (short in l or fn in l) and re.search(r'Inlin|inline|not inlinable|Considering|will not|Deciding|growth|Accounting size', l) and 'function body not available' not in l:
                    x = l.strip()[:200]
                    if x not in L: L.append(x)
            L = L[:40]
        elif kind == 'profile':
            info = profile_info(txt, fn, short); lm, back = _src_lines(t, fn)
            for bb, d in sorted(info.items()):
                L.append('bb %-3d line %-5s predicted true %5s%%  <- %s' % (bb, _dump_line(d, lm, back), d['comb'], pred_text(d)))
            if lm is not None and not lm.same and L: note = ' (%s)' % lm.legend('line'); res['line_note'] = note[2:-1]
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
        out('  [%s] %s - %d lines%s' % (kind, os.path.basename(p), len(L), note))
        for l in L[:40]: out('    ' + l)
    if not keep: shutil.rmtree(w, ignore_errors=True)
    else: res['workdir'] = w
    return res
