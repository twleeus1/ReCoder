"""crossport - try a change that produced a match in one target on the function of the same name in other targets.

Where changes come from (--from):
  backups  spans of the backup chain of the source target (<backups>/<target>_<time> -> next backup -> now) in which the text of a
           function changed = a change applied by apply / apply-patch. They are named by pairing with the applied/manual records of
           attempts by time. Only functions that match (match/align) in the source target now are used (`--any-state`: also
           functions that do not match yet - for carrying a behaviour fix that the original backs to the other variants).
           "Now" is asked of the current sources (states_now: each CU compiled once, cached), not of the functions table, which
           holds the verdicts of the last `scan` - a function that came to match through a later apply still reads 'diff' there.
           The same goes for the names: the clone number of a symbol (f.constprop.50) counts the clones made before it and moves
           when another function changes, so a function is named, compiled and judged by its symbol of the current compile
           (relink pairs the symbols of the table with it); the attempts stay recorded under the symbol of the table, the key of
           the function in the DB until the next scan.
  current  the difference between the text of a function that matches in the source target and the text of the same-named function
           that does not match in another target (variants built from the same shared sources, possibly with another GCC version).
What is not tried: a function of the destination that does not match gets no candidate from a source variant whose same-named
function does not match in its own target either (the default mode; `--any-state` lifts it). Nothing is compiled for such a pair, but
it is not dropped silently: every (function, source) pair without a candidate is in skipped[] of the result with its reason (SKIPS),
and the text names the pairs left out as source-differs that `--any-state` would have something to carry for - a change of the
function in the backup chain of the source, or a text that differs from the one here (skip_records, skip_lines).
Helpers: a function the wanted function calls that has no row of its own in the functions table (a static / inline helper the compiler
merged into its callers) reaches the object code only through its callers. Its changes are carried as changes of the caller and scored
on the caller (`--no-helpers` switches this off). Having no verdict of its own, a helper is a source when a caller of it matches.
How a change is carried over: it is split into hunks, and a hunk is inserted only where the lines before and after it are the same in
the destination function (white space ignored, @N lines and blank lines skipped).
  keep  = keep the line count of the destination (@N pins and the line table stay - added lines are appended to the previous line),
  lines = the line breaks of the source, without its @N pins,
  pin   = the lines of the source with its @N pins, each moved by the distance between the two variants at that place (the line number of
          the unchanged line in front of the hunk in the destination minus that in the source).
`#line` directives: a source variant may give a statement another line (`#line N`, `#line N "header"`) and return to the line of the
generated file with a last directive in front of the next pin (`#line <its own line + 1>`). From the first directive to that last
one the compiler counts other lines than the file has, so the stretch is one hunk (`z3`: a zone - the directives, the lines between
them and their blank lines; pins of the destination inside it go, as in the source, where the directives stand for them). The
numbers of the directives that count the file itself move by the distance between the variants like the pins, a directive that
names another file keeps its number, a file name is written as the destination writes it - the file itself by the path its own
directives there use, any file below the mount point of the source variant by the same path below that of the destination; a
directive that differs in that path alone is no change (_rename) -, and the directive in front of a pin is set to the line it has in the generated file of the destination + 1
(resync) - a pin is a line of the generated file, so behind it the compiler must count the file again. The pin check (line-pin)
runs the line generator of the target on that text: a zone needs as many free lines in front of the next pin as it has directives.
Applicability: before anything is compiled a candidate is checked against the sources of the destination - a name the destination does
not have (function, global, macro, struct member), a call that passes a number of arguments the function does not take there, a local
whose declaration is in a hunk that is not carried, a dropped declaration that is still used, unbalanced braces, half of a statement
(an `else` that no `if` takes, a `case` / `break` outside its switch or loop, a case label twice, a `goto` without its label or a
label twice). Such a candidate is counted as `na` (not applicable) with the reason instead of a compile error.
Compile errors: a candidate the check lets through and the compiler rejects is counted as `error` under a reason `kind:what` read from
the first diagnostics (err_reason) - what is never empty: the name concerned, or the message itself when the kind has no name
(syntax, type, other). Each one is listed with the place the compiler names (file:line:column of the generated source), the
message and the candidate it belongs to (errors[] of the result; one example per reason in the text).
Combination: the best candidates of the wanted function and of its helpers are joined (bundle), then hunks are added one at a time
while the result gets better (`--depth` steps).
Scoring is search.evaluate (compile only that CU in a copy) + search.judge. Only improvements are reported, nothing is applied - a
command is printed. `--apply` goes through the regular apply-patch path (full build in a copy, lint semantic check, marker check, backup, re-verification).
Line tables: `line +N` counts the functions whose code matches and whose line table differs, so it says nothing about a function that
does not match yet. `rows -L/+N` does: per function the source lines that have line rows (file:line - addresses, the number of rows
and the discriminators left out, they follow the block layout) are compared with those of the original as sets, L = lines of the
original that have code in the current sources and none in the candidate, N = lines with code that the original has none for. A
candidate that loses rows is `mixed` at best (never `better`, so --apply skips it) and names them: the source variant breaks its
lines differently there (one statement on one line where this original has two).
Names: `[crossport] alias = [["name", "other name"], ...]` of the configuration lists functions that carry different names in
different variants. A function of the destination is paired with the function of the source variant that carries another name
of its group (alias_map: one name on each side that the other side has not); the text of the source is read with the names of
the destination written in (alias_lines), so a hunk never renames the function, and the candidate says `[<name> there]`.
Semantic check: a candidate judged better / mixed is compiled once more with the lint facts taken and compared with the baseline
(lint.moved_away). When a function that does not match gains lint A/B items - a string or call of the original is gone, a global
the original does not have appears - or stops passing a constant argument that the original passes, the candidate is `risky`
(reported with the items, never applied, not combined further): fewer differing lines are no gain when the original does something else.
Line-table candidates (the second stage; `--no-lines` switches it off, `--only-lines` runs it alone): everything above looks for a change
of the code, so a function whose code matches already is no destination - and a solution that only moves line rows (the comparison of a
call result on the next line, an operator at the end of the line, a declaration inside the block, a blank line, another pin) never
shows as a change. This stage takes the functions of the destination whose code matches (every clone of them) and whose line table
differs from the original (linebad of the current compile - the functions table does not hold it, so the stage needs the current
sources), and as sources the same-named functions of the other variants whose code and line table both agree - or whose code
agrees and whose line table differs from its own original in fewer rows than here (a partial solution; the rows are counted
row by row, core.line_dist). What is carried is the text of the source as it is now (`current`): besides the hunks of the text,
the places where the text is the same and the lines stand differently - the distance in generated lines between two neighbouring
lines (blank lines, pins) - are hunks of their own (`g3`: a layout hunk). The forms are `lines`, `pin` and `layout` (as pin, and the unchanged line behind the hunk also takes the place
it has in the source - the pin of the destination does not stay); pins are moved by the distance between the variants at the
unchanged line in front, counted with the hunks above it already carried. A candidate is compiled with the state of the code taken
(search.evaluate 'code') and judged by search.line_judge: `code` when a byte or relocation of any function of the CU changes (out,
whatever the rows do), `better` when fewer line-table rows differ over the CU, no function has more than before and no row of the
original is lost (what apply-patch warns about), `mixed` when rows get fewer and one of the two does not hold. The hunks that are
harmless alone are then tried together, and the combination steps go on from there. In this stage a helper is also an inline
function of a header that has a body of its own and is no destination itself (its text decides the rows of the functions it is
inlined into; definitions inside `extern "C" { }` count), and a pair whose text and layout are the same in both variants is
looked at for the definitions it depends on (dependencies: a macro, a typedef, a prototype, the head of a function it calls -
`int size` here, `unsigned int size` there - through the inline functions it calls), which are tried as candidates.
Reported with kind = 'line' and the row counts;
the command of such a candidate hands apply-patch a unified diff (crossport.patch in its directory, written for every candidate):
the directory holds each changed file whole, so a second candidate of the same file applied from its directory would take the first
back - `--apply` uses the diff for both kinds."""
import os, re, json, difflib, collections
from . import core, search, srctext, exc_text
from .core import db

OKST = ('match', 'align', 'guess', search.LEGACY_GUESS)
OKSQL = 'state in (%s)' % ','.join('?' * len(OKST))      # the placeholders follow OKST (a state added there must not break the queries)
SIM = 0.5            # `current` mode: the function texts of the two variants must be at least this similar to count as the same function
FORMS = ('keep', 'lines', 'pin')          # when two forms give the same text the earlier name is used
LFORMS = ('lines', 'pin', 'layout')       # the forms of a line-table candidate (the layout of the source is the point: no keep); the later name is used for the same text
HELPER_DEPTH = 3     # helpers of helpers: how far the calls of the wanted function are followed
HELPER_MAX = 6       # helpers looked at per function
ERR_SHOWN = 8        # compile error reasons shown with an example in the text (all of them are in errors[] of the result)
SKIP_SHOWN = 8       # pairs left out as source-differs that are named in the text (all of them are in skipped[] of the result)
SKIPS = {            # why a function of the destination that does not match got no candidate from a source variant (skipped[] of the result)
    'source-differs': 'the same-named function of the source variant does not match there either - the default mode takes only functions that match in their own target',
    'same-text': 'the source function matches and nothing is to carry: its text is the same as here and its backup chain has no change of it (the difference comes from the compiler, the surrounding code or a helper)',
    'unlike': 'the same-named function of the source variant is another function (the texts are less than half alike)',
    'no-change': 'the source function matches and its backup chain holds no change of it (--from backups)',
    'no-place': 'there is a change, and no hunk of it finds its place in the function here (the function here has it already, the lines around it differ, or the function / the helper is not found in these sources)',
    'no-text': 'the function was not found in the sources of one of the two variants',
    'no-source': 'no source variant has a function of this name',
}

_UNMARK = []
def _unmark(l):
    """A line without the mark of a carried evidence comment (mark_evidence): a comment that was carried and marked is the same text
    as the comment of the source it came from - no change to carry again."""
    if '[' not in l: return l
    if not _UNMARK:
        try: _UNMARK.append(re.compile(r' ?' + evidence_cfg('x')[3].pattern))
        except Exception: _UNMARK.append(re.compile(r' ?\[evidence of [\w.+-]+\]'))
    return _UNMARK[0].sub('', l)
def code(L):
    """Lines -> [(original index, line with white space normalised)] - @N lines and blank lines skipped."""
    return [(i, re.sub(r'\s+', ' ', _unmark(l).strip())) for i, l in enumerate(L) if l.strip() and not l.startswith('@')]

def linenos(L, t=None, f=None):
    """Line number each line of a source text gets in the generated source (None for the '@N' pin lines themselves, and for a blank
    line the line generator deletes). With the target t and the file name f the text is numbered by the line generator of that target
    (core.line_map): in a stretch that overflows, lines move up behind the blank lines it deletes and the lines it joins. Without
    them - a text that belongs to no file - by the pins alone: the line after '@N' is line N."""
    if t is not None and f is not None: return core.line_map(t, f, L).gen
    from .tools import linepad
    return linepad.approx(L)

# ---------------------------------------------------------------- what a target declares (for helpers and the applicability check)
_INFO = {}
def info(t, files=None):
    """What the sources of target t declare and use -> dict(ids = every identifier written, top = names declared at file scope,
    members = struct fields declared, muse = names written after . or ->, funcs = {name: file} of the function definitions, lines = {file: [line]},
    types = {struct tag / typedef name: fields}, vars = {global: type name}, alias = {typedef name: type name}, macros = #define names,
    sigs = {function: the parameter counts of its definitions and prototypes, None among them when one does not fix the number},
    wrapped = {name: file} like funcs, with the definitions inside `extern "C" { }` and namespaces too)."""
    if files is None and t in _INFO: return _INFO[t]
    F = files if files is not None else search.read_src(t)
    d = dict(ids=set(), top=set(), members=set(), muse=set(), funcs={}, lines={}, types={}, vars={}, alias={}, macros=set(), sigs={}, wrapped={})
    for f in sorted(F, key=lambda f: (f.replace('.src', '').endswith('.h'), f)):
        L = d['lines'][f] = F[f].split('\n'); p, m = srctext.uses(L); sc = srctext.scope(L)
        d['ids'] |= p | m; d['muse'] |= m; d['top'] |= sc['top']; d['members'] |= sc['members']; d['macros'] |= sc['macros']
        for n, v in sc['sigs'].items(): d['sigs'].setdefault(n, set()).update(v)
        for n, v in sc['types'].items(): d['types'][n] = (d['types'][n] | v | {srctext.OPEN}) if (n in d['types'] and d['types'][n] != v) else v      # two bodies under one name: not relied on
        for k in ('vars', 'alias'):
            for n, v in sc[k].items(): d[k].setdefault(n, v)
        for h0, hk, k, name in srctext.func_spans(L): d['funcs'].setdefault(name, f)
        try:
            for h0, hk, k, name in srctext.func_spans(L, linkage=True): d['wrapped'].setdefault(name, f)      # (with the functions inside `extern "C" { }` / a namespace: the inline functions of a wrapped header - what the line-table stage follows)
        except Exception: pass
    if files is None: _INFO[t] = d
    return d

def _own_rows(con, t):
    """Base names of the functions of t that have a body of their own in the rebuild (a row of the functions table)."""
    return {r[0] for r in con.execute("select base from functions where target=? and state not in ('missing','foreign','extra')", (t,))}

def _locate(inf, name):
    """(file, all lines, start, end) of the definition of a function in the sources described by info() (headers last), or None."""
    f0 = inf['funcs'].get(name)
    for f in ([f0] if f0 else []) + [f for f in inf['lines'] if f != f0]:
        L = inf['lines'][f]; r = core.find_func(L, name)
        if r: return f, L, r[0], r[1]
        if f0 is None and len(inf['lines']) > 40: break          # not a known definition: do not walk a large tree for it
    return None

def helpers_of(name, inf, own, depth=HELPER_DEPTH, wide=False):
    """Helpers of function `name` in the sources described by info(): functions it calls (directly or through other helpers) that are
    defined in the sources and are not in `own` (no row of their own). -> [helper name] in the order found.
    wide: the definitions inside `extern "C" { }` and namespaces count too (info wrapped - the inline functions of a wrapped header)."""
    out = []; todo = [(name, 0)]; seen = {name}; known = inf.get('wrapped') or inf['funcs'] if wide else inf['funcs']
    while todo and len(out) < HELPER_MAX:
        n, d = todo.pop(0); p = _locate(inf, n)
        if not p: continue
        for c in sorted(srctext.calls(p[1][p[2]:p[3] + 1])):
            if c in seen or c not in known or c in own: continue
            seen.add(c); out.append(c)
            if d + 1 < depth: todo.append((c, d + 1))
    return out[:HELPER_MAX]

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

_RANK = {'MATCH': 5, 'ALIGN': 4, 'RENUM': 3, 'DIFF': 2, 'FOREIGN': 1}
class Now(dict):
    """Result of states_now: {function symbol (clone numbers removed): verdict}, and in .cus the symbols as they are compiled now ({CU: {symbol: verdict}}).
    .err = why there are no verdicts at all (the target could not be built here: the exception, exc_text), else None.
    .linebad = {CU: the symbols whose code matches and whose line table differs from the original - or whose inlined call sites /
    declaration lines in the debug information do (scope_bad: what the line table does not show and the line layout decides all the
    same)}, None when the target has no line tables to compare."""
    cus = None; err = None; linebad = None

def scope_bad(r):
    """The functions of a compile result whose code matches and whose scope tree in the debug information differs from the original in
    what the line layout decides: the call line of an inlined call (its order, its nesting) or a declaration line - destinations of
    the line-table stage like the functions whose line table differs. (A lexical block or an extent alone is not: no layout moves it.)"""
    fs = r.get('funcs') or {}
    return {f for f, v in (r.get('scopes') or {}).items() if (v[0] or v[3]) and f in fs and core.is_ok(fs[f][2])}

def states_now(t, J=8):
    """{function symbol (clone numbers removed): 'MATCH' | 'ALIGN' | 'RENUM' | 'DIFF' | 'FOREIGN'} of target t as its sources compile now
    (search.baseline without storing: one compile per CU, cached while the sources stay the same; of a name defined in several CUs the
    best verdict). The functions table holds the verdicts of the last `scan`. A CU that does not compile is left out - and so is
    everything when the target cannot be built here: the functions concerned keep the state of the table."""
    out = Now(); out.cus = {}
    try: r = search.baseline(t, J=J, store=False)
    except (Exception, SystemExit) as e: out.err = exc_text(e); return out
    if t in core.TARGETS and core.feat(t, 'lines'): out.linebad = {cu: set(x.get('linebad') or ()) | scope_bad(x) for cu, x in r.items()}
    for cu in r:
        out.cus[cu] = {k: v[2] for k, v in r[cu]['funcs'].items()}
        for k, v in r[cu]['funcs'].items():
            n = search.norm(k)
            if _RANK.get(v[2], 0) > _RANK.get(out.get(n), 0): out[n] = v[2]
    return out

relink = search.relink; verdict_in = search.verdict_in

def _view(con, t, now=None):
    """The functions of t that have a body of their own in the rebuild: [(base name, symbol, verdict | None, state of the table, CU,
    symbol of the table)]. With now = states_now(t) the symbol is the one of the current compile (relink within the CU of the row) and
    the verdict the one of that symbol (of a symbol several CUs define, the best); a function the compile does not know keeps the symbol
    of the table and has no verdict (None: the state of the table decides)."""
    rows = con.execute("select base, func, state, cu from functions where target=? and state not in ('missing','foreign','extra')", (t,)).fetchall()
    cus = getattr(now, 'cus', None) or {}; link = {}; best = {}
    for cu in sorted({r[3] for r in rows if r[3] in cus}):
        for a, b in relink([r[1] for r in rows if r[3] == cu], cus[cu]).items(): link[(cu, a)] = b
    for fs in cus.values():
        for k, v in fs.items():
            if _RANK.get(v, 0) > _RANK.get(best.get(k), 0): best[k] = v
    out = []
    for b, f, st, cu in rows:
        f2 = link.get((cu, f))
        out.append((b, f2 or f, best[f2] if f2 is not None else (now.get(search.norm(f)) if now else None), st, cu, f))
    return out

def _source_funcs(con, S, any_state=False, now=None):
    """{base name: symbol} of the functions of S whose text may be used as a source: those that match (any_state: every function of S that
    has a body in the rebuild). With now = states_now(S) the verdict of the current sources decides, the state of the functions table
    (the last scan) only for functions the compile does not know."""
    if any_state: return {b: f for b, f, v, st, cu, f0 in _view(con, S, now)}
    if now is None: return {r[0]: r[1] for r in con.execute("select base, func from functions where target=? and " + OKSQL, (S,) + OKST)}
    return {b: f for b, f, v, st, cu, f0 in _view(con, S, now) if (core.is_ok(v) if v is not None else st in OKST)}

def _diff_funcs(con, T, now=None):
    """{base name: symbol} of the functions of T that do not match (the ones to improve) - like _source_funcs by the current sources when now is given."""
    if now is None: return {r[0]: r[1] for r in con.execute("select base, func from functions where target=? and state='diff'", (T,))}
    return {b: f for b, f, v, st, cu, f0 in _view(con, T, now) if (v == 'DIFF' if v is not None else st == 'diff')}

def not_sources(con, S, ok, now=None, only=None):
    """The functions of S that have a body in the rebuild and are no source in the default mode: they do not match in S now
    -> {base name: (symbol, judged)}; judged = 'now' when the compile of the current sources says so, 'table' when the functions
    table of the last scan does (a function the compile does not know: its CU does not compile, or the target cannot be built here).
    ok = the source functions (_source_funcs). What `--any-state` adds to the sources is exactly this set."""
    return {b: (f, 'table' if v is None else 'now') for b, f, v, st, cu, f0 in _view(con, S, now) if b not in ok and (not only or b in only)}

def skip_records(S, T, rows, oks, nos, got=(), has=(), why=None, frm='both', xchg=None, xcur=(), xrel=None, only=None, xlast=None):
    """Why functions of T that do not match (rows = {base name: symbol}) got no candidate from source S -> [dict(target, func, name,
    src, reason)] (the reasons: SKIPS; a function S has no body for is left out - it is no pair). oks / nos = the functions of S that
    are a source / that are none because they do not match (not_sources); got = the symbols of T a candidate was made for; has = the
    names a change of S was there for; why = {name: reason} of current_changes.
    A source-differs record also says what `--any-state` would have to carry: judged ('now' | 'table'), backup = changes of the
    function in the backup chain of S (xchg = {name: n}; None with --from current), text = 'differs' | 'same' | 'unlike' - its text
    now against the text here (xcur = the names whose text differs, xrel = {name: reason}; None with --from backups) - and
    carry = one of the two is there; last = when the function was last changed in the backup chain of S (xlast = {name: time of the
    backup that closed the change | 'now' = since the last backup}): a function that was improved there in this very round and does
    not match yet is such a pair - it is not that crossport reads an old state (which functions match is asked of the sources as they
    are now, compiled once per source state), the default mode takes the text of matching functions only."""
    out = []; why = why or {}; xchg = xchg or {}; xrel = xrel or {}; xlast = xlast or {}
    for b, fnT in rows.items():
        if only and b not in only: continue
        if b in nos:
            text = None if frm == 'backups' else 'differs' if b in xcur else {'same-text': 'same', 'unlike': 'unlike'}.get(xrel.get(b))
            nb = None if frm == 'current' else xchg.get(b, 0)
            out.append(dict(target=T, func=fnT, name=core.src_name(T, fnT), src=S, reason='source-differs', judged=nos[b][1], backup=nb, text=text, carry=bool(nb or text == 'differs'), last=xlast.get(b)))
        elif b in oks and fnT not in got:
            out.append(dict(target=T, func=fnT, name=core.src_name(T, fnT), src=S, reason='no-place' if b in has else why.get(b) or ('no-change' if frm == 'backups' else 'same-text')))
    return out

def skip_lines(skipped, shown=SKIP_SHOWN):
    """The text of what was not tried (skipped[] of the result) -> [line]: the pairs left out because the source function does not
    match in its own target - those `--any-state` has something to carry for by name -, then the other reasons by count."""
    out = []; sd = [x for x in skipped if x['reason'] == 'source-differs']
    late = lambda x: '' if not x.get('last') else ('~' if x['last'] == 'now' else x['last'])
    cy = sorted(sorted((x for x in sd if x['carry']), key=lambda x: (-(x['backup'] or 0), x['text'] != 'differs')), key=late, reverse=True)       # (the function changed last in its source first - what was improved there in this round -, then most changes in the backup chain)
    if sd:
        out.append('  not tried (source-differs): %d (function, source) pair(s) - the function does not match here and the same-named function of the source variant does not match there either; %s' % (
            len(sd), ('%d of them have something to carry:' % len(cy)) if cy else 'none of them has anything to carry (no change in the backup chain of the source, the same text)'))
        for x in cy[:shown]:
            what = ['%d backup change(s)%s' % (x['backup'], ', last %s' % ('since the last backup' if x['last'] == 'now' else x['last']) if x.get('last') else '')] if x['backup'] else []
            if x['text'] == 'differs': what.append('text differs')
            out.append('      %-16s %-30s ← %-16s %s' % (x['target'], x['name'][:30], x['src'], ', '.join(what)))
        if len(cy) > shown: out.append('      … %d more (skipped[] of --json)' % (len(cy) - shown))
        if cy: out.append('      `--any-state` tries them (add --func <name> to try one) - the text of a function that does not match is no proven solution: for a change the original backs')
        tab = sorted({x['src'] for x in sd if x['judged'] == 'table'})
        if tab: out.append('      %d of the pairs are judged by the functions table of the last scan (the compile of the current sources does not know the source function): `recoder scan %s` refreshes it' % (
            sum(1 for x in sd if x['judged'] == 'table'), ' '.join(tab)))
    cnt = collections.Counter(x['reason'] for x in skipped if x['reason'] != 'source-differs')
    if cnt: out.append('  no candidate: %s  (pairs with a source function that matches; no-source = functions no source variant has)' % ' '.join('%s=%d' % kv for kv in sorted(cnt.items())))
    return out

def _line_funcs(con, t, now, dist=None):
    """The functions of t whose code matches, by their line table -> (bad, clean, rows): {base name: symbol} of those whose line table
    differs from the original (the symbol that differs) and of those whose line table agrees, and {base name: rows of the line table
    that differ} of the former (over the clones; dist = {CU: {symbol: rows}} of the current compile, 1 per symbol without it).
    A function counts only when every symbol of it (its clones) matches in code - one that does not is a destination of the code
    stage - and is clean only when every clone is. All empty without the line state of the current sources (now.linebad: no line
    tables, no compile)."""
    lb = getattr(now, 'linebad', None)
    if not lb: return {}, {}, {}
    g = {}; bad = {}; clean = {}; n = {}
    for b, f, v, st, cu, f0 in _view(con, t, now): g.setdefault(b, []).append((f, v, cu))
    for b, rows in g.items():
        if not all(core.is_ok(v) for f, v, cu in rows): continue
        hit = sorted((f, cu) for f, v, cu in rows if f in lb.get(cu, ()))
        if hit: bad[b] = hit[0][0]; n[b] = sum(((dist or {}).get(cu) or {}).get(f, 1) for f, cu in hit)
        elif all(cu in lb for f, v, cu in rows): clean[b] = rows[0][0]
    return bad, clean, n

def layout_same(A, an, B, bn):
    """Do two texts of a function stand on their lines the same way: the same code lines (white space ignored), and between every two
    neighbouring ones the same distance in generated lines (an / bn = the line numbers of the lines of A / B, linenos)."""
    ca = code(A); cb = code(B)
    if [x[1] for x in ca] != [x[1] for x in cb]: return False
    ga = [an[i] for i, _ in ca]; gb = [bn[i] for i, _ in cb]
    if None in ga or None in gb: return True
    return all(ga[k] - ga[k - 1] == gb[k] - gb[k - 1] for k in range(1, len(ga)))

def _callers(ok, inf, own):
    """{helper: [callers]}: the helpers (called functions without a row of their own) of the functions in ok. A helper has no verdict of
    its own - it is a source through the callers listed here, i.e. when one of the functions that match calls it."""
    out = {}
    for fn in sorted(ok):
        for h in helpers_of(fn, inf, own): out.setdefault(h, []).append(fn)
    return out

# ---------------------------------------------------------------- one function under two names
def alias_groups():
    """[crossport] alias of the configuration: groups of names one function carries in different variants -
    alias = [["poll_thread", "poll_thr"], ...] -> [[names]] (groups of fewer than two names are left out)."""
    cf = (core.C.raw.get('crossport') or {}) if getattr(core, 'C', None) is not None else {}
    return [[str(n) for n in g] for g in cf.get('alias', ()) if isinstance(g, (list, tuple)) and len(g) > 1]

def alias_map(groups, src_names, dst_names):
    """{name in the source variant: name in the destination} for the functions the two variants know under different names:
    of each group the one name the source has and the destination has not stands for the one name the destination has and
    the source has not. A group both variants have a common name of, or more than one such name on a side, gives nothing."""
    out = {}
    for g in groups:
        s = [n for n in g if n in src_names and n not in dst_names]; d = [n for n in g if n in dst_names and n not in src_names]
        if len(s) == 1 and len(d) == 1 and not any(n in src_names and n in dst_names for n in g): out[s[0]] = d[0]
    return out

def alias_lines(lines, ren):
    """Lines of the source variant with the names of ren ({name there: name here}) written as the destination writes them
    (whole identifiers; a text that names none of them comes back as it is)."""
    if not ren: return lines
    rx = re.compile(r'(?<![\w.])(?:%s)(?!\w)' % '|'.join(re.escape(n) for n in sorted(ren, key=len, reverse=True)))
    return [rx.sub(lambda m: ren[m.group(0)], l) if any(n in l for n in ren) else l for l in lines]

def _ren_keys(d, ren):
    """A {name: ...} of the source variant under the names of the destination."""
    if not ren: return d
    out = {ren.get(k, k): v for k, v in d.items()}
    return collections.Counter(out) if isinstance(d, collections.Counter) else out

def _ren_change(c, ren):
    """A change of the backup chain of the source (backup_changes) as the destination names it."""
    if not ren or not (c['name'] in ren or c.get('hname') in ren or any(n in l for l in c['after'] + c['before'] for n in ren)): return c
    c = dict(c, name=ren.get(c['name'], c['name']), before=alias_lines(c['before'], ren), after=alias_lines(c['after'], ren))
    if c.get('hname'): c['hname'] = ren.get(c['hname'], c['hname'])
    return c

def backup_changes(S, only=None, any_state=False, helpers=False, ok=None):
    """Function-level changes from the backup chain of source S -> [dict(src, name, file, before, after, when, label, live)] (only functions that match in S, unless any_state).
    With helpers a change of a helper is listed once per caller: name = the caller, hname = the helper whose text changed.
    ok = the source functions ({base name: symbol}, _source_funcs); by default those of the functions table."""
    from . import audit
    con = db(); snaps = audit.snapshots(S); out = []
    ok = set(_source_funcs(con, S, any_state) if ok is None else ok)
    if only: ok &= set(only)
    if len(snaps) < 2 or not ok: return out
    cur = search.read_src(S)
    callers = _callers(ok, info(S, cur), _own_rows(con, S)) if helpers else {}
    names = ok | set(callers)
    for i in range(len(snaps) - 1):
        (wa, da), (wb, db_) = snaps[i], snaps[i + 1]
        try: fa = dict(core.src_files(S, da)); fb = dict(core.src_files(S, db_))
        except OSError: continue
        att = audit.attempts_between(con, S, wa, wb)
        for f in sorted(set(fa) & set(fb)):
            A = open(da + '/' + f, errors='replace').read(); B = open(db_ + '/' + f, errors='replace').read()
            if A == B: continue
            LA = A.split('\n'); LB = B.split('\n'); changed = []; nob = None
            for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, LA, LB, autojunk=False).get_opcodes():
                if tag != 'equal': changed += list(range(j1, max(j2, j1 + 1)))
            for name, (a, b) in _funcs_at(LB, changed, names).items():
                ra = core.find_func(LA, name)
                if not ra or LA[ra[0]:ra[1] + 1] == LB[a:b + 1]: continue
                after = LB[a:b + 1]; nob = nob or linenos(LB, S, f)
                rc = core.find_func(cur.get(f, '').split('\n'), name) if f in cur else None
                live = bool(rc) and [x[1] for x in code(cur[f].split('\n')[rc[0]:rc[1] + 1])] == [x[1] for x in code(after)]
                for fn in ([name] if name in ok else []) + callers.get(name, []):
                    lab = next((x[2] for x in att if core.src_name(S, x[1]) == fn), None) or (att[0][2] if len(att) == 1 else 'manual edit')
                    c = dict(src=S, name=fn, file=f, before=LA[ra[0]:ra[1] + 1], after=after, after_no=nob[a:b + 1], when=wb, via='backup', label=lab[:70], live=live)
                    if fn != name: c['hname'] = name
                    out.append(c)
    return out

def current_changes(S, T, only=None, any_state=False, helpers=False, ok=None, bad=None, layout=False, skip=None, ren=None):
    """Functions of the same name that match in S (any_state: any function of S) and differ in T -> [dict(src, name, before=text in T, after=text in S, via='current')].
    With helpers also the helpers of such a function whose text differs between S and T (name = the function, hname = the helper).
    ok / bad = the source functions of S and the functions of T that do not match ({base name: symbol}); by default those of the functions table.
    layout (the line-table stage: ok = the functions of S whose line table agrees, bad = those of T whose line table differs): a text
    that is the same and stands on its lines differently (layout_same) is a change as well, and the helpers are also the
    functions of a header that have a body of their own (an inline function is inlined into its callers all the same).
    skip = a dict that takes {base name: 'no-text' | 'unlike' | 'same-text'} for the pairs that give no change (SKIPS).
    ren = {name in S: name in T} of the functions the two variants know under different names (alias_map): ok is keyed by the
    names of T then, the text of S is read with those names written as T writes them, and the change is named as in T."""
    con = db(); skip = {} if skip is None else skip; ren = ren or {}
    ok = _source_funcs(con, S, any_state) if ok is None else ok
    bad = [r for r in (_diff_funcs(con, T) if bad is None else bad).items() if r[0] in ok and (not only or r[0] in only)]
    if not bad: return []
    fs = search.read_src(S); ft = search.read_src(T); out = []
    lab = ('text whose line table agrees now' if layout else 'text that matches now') if not any_state else 'text now'
    if helpers:
        si = info(S, fs); ti = info(T, ft); own = _own_rows(con, S) | _own_rows(con, T)
        if layout: own = own - {n for n, f in (si.get('wrapped') or si['funcs']).items() if _HEADER.search(f)}      # (line-table stage: an inline function of a header is inlined into its callers whether or not it has a body of its own - its text is carried for their rows; run() leaves out the ones that are destinations themselves)
    NO = {}
    def nos(t, f, L):
        """Line numbers of file f of target t (once per file)."""
        if (t, f) not in NO: NO[(t, f)] = linenos(L, t, f)
        return NO[(t, f)]
    for basen, fnT in bad:
        cs = search.make_ctx(S, ok[basen], fs); ct = search.make_ctx(T, fnT, ft); n0 = len(out)
        if not cs or not ct: skip[basen] = 'no-text'; continue
        sname = core.src_name(S, ok[basen]); name = ren.get(sname, sname); SL = alias_lines(cs.L, ren)
        lab_ = lab + (' [%s there]' % sname if name != sname else '')
        a_ = [x[1] for x in code(SL)]; b_ = [x[1] for x in code(ct.L)]
        if a_ != b_ and difflib.SequenceMatcher(None, b_, a_, autojunk=False).ratio() < SIM: skip[basen] = 'unlike'; continue      # a different function that merely shares the name (e.g. the main of each program)
        if a_ != b_ or (layout and not layout_same(ct.L, nos(T, ct.fname, ct.all)[ct.a:ct.b + 1], SL, nos(S, cs.fname, cs.all)[cs.a:cs.b + 1])):      # (when the text is already the same the difference comes from the compiler, the surrounding code - or a helper)
            out.append(dict(src=S, name=name, file=cs.fname, before=ct.L, after=SL, after_no=nos(S, cs.fname, cs.all)[cs.a:cs.b + 1], when='now', via='current', label=lab_, live=True))
        for h in (helpers_of(sname, si, own, wide=layout) if helpers else ()):
            ps = _locate(si, h); h = ren.get(h, h); pt = _locate(ti, h)
            if not ps or not pt: continue
            A = alias_lines(ps[1][ps[2]:ps[3] + 1], ren); B = pt[1][pt[2]:pt[3] + 1]
            if [x[1] for x in code(A)] == [x[1] for x in code(B)] and not (layout and not layout_same(B, nos(T, pt[0], pt[1])[pt[2]:pt[3] + 1], A, nos(S, ps[0], ps[1])[ps[2]:ps[3] + 1])): continue
            out.append(dict(src=S, name=name, hname=h, file=ps[0], before=B, after=A, after_no=nos(S, ps[0], ps[1])[ps[2]:ps[3] + 1], when='now', via='current', label=lab_ + ' (helper)', live=True))
        if len(out) == n0: skip[basen] = 'same-text'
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

_DIRECTIVE = re.compile(r'(\s*#\s*line\s+)(\d+)(\s+"((?:\\.|[^"\\])*)")?(.*)$')
_base = lambda n: n.replace('\\', '/').split('/')[-1]

def is_directive(l):
    """`#line N ["file"]` (the directive a source uses to give a line another number) -> match or None."""
    return _DIRECTIVE.match(l) if l.lstrip().startswith('#') else None

def _dirname(name, dirs):
    """The file name of a `#line` directive of the source variant as the destination writes it (dirs: see _shift): the file itself
    by the path the destination's own directives give it (dirs['path']) when it has one, else - and any other file below the mount
    point of the source variant - the same path below the mount point of the destination; the base name of the file itself becomes
    the one it has in the destination. A name elsewhere (a system header) stays."""
    ren = dirs.get('ren'); nm = dirs.get('name'); own = dirs.get('own') or ()
    if dirs.get('path') and _base(name) in own: return dirs['path']
    if ren and ren[0] and ren[0] != ren[1] and name.startswith(ren[0].rstrip('/') + '/'): name = ren[1].rstrip('/') + name[len(ren[0].rstrip('/')):]
    if nm and nm[0] != nm[1] and _base(name) == nm[0]: name = name[:len(name) - len(nm[0])] + nm[1]
    return name

def _rename(lines, dirs):
    """The lines of the source variant with the file names of their `#line` directives written as the destination writes them
    (_dirname; the numbers stay). Done before the two texts are compared: a directive that differs in the path of the variant
    alone is no change to carry - it would show as a hunk, and a form that takes the lines as they are would write the path of the
    source variant into the destination."""
    if not dirs or not (dirs.get('ren') or dirs.get('name') or dirs.get('path')): return lines
    out = []; S = None
    for i, l in enumerate(lines):
        m = is_directive(l) if '#' in l else None
        if m and m.group(4) is not None:
            S = S if S is not None else srctext._nocomment(lines)
            if S[i].lstrip().startswith('#'):
                n = _dirname(m.group(4), dirs)
                if n != m.group(4): l = m.group(1) + m.group(2) + ' "%s"' % n + m.group(5)
        out.append(l)
    return out

def own_path(lines, name):
    """The file name the `#line` directives of a text give the file itself (base name `name`) -> the first such name, or None."""
    S = None
    for i, l in enumerate(lines):
        m = is_directive(l) if '#' in l else None
        if m and m.group(4) is not None and _base(m.group(4)) == name:
            S = S if S is not None else srctext._nocomment(lines)
            if S[i].lstrip().startswith('#'): return m.group(4)
    return None

def _shift(lines, d, dirs=None):
    """Move the '@N' pins of lines by d - and the numbers of the `#line N` directives that count the file itself: like a pin they name
    a line of the variant. dirs = dict(own = base names the file has in the two variants, ren = (mount point of the source variant,
    of the destination), name = (base name in the source, in the destination), path = the name the destination's own directives
    give the file itself | None): a directive without a file name counts the file named last (the file itself at the start of the
    piece), one that names another file - a header - keeps its number, and so do the unnamed ones behind it; a file name is
    written as the destination writes it (_dirname)."""
    out = []; mine = True; dirs = dirs or {}; own = dirs.get('own') or ()
    for l in lines:
        m = re.match(r'@(\d+)(.*)$', l) if l.startswith('@') else None
        if m: out.append('@%d%s' % (int(m.group(1)) + d, m.group(2))); continue
        m = is_directive(l)
        if m:
            name = m.group(4)
            if name is not None: mine = _base(name) in own
            q = (' "%s"' % _dirname(name, dirs)) if name is not None else (m.group(3) or '')
            l = m.group(1) + str(int(m.group(2)) + (d if mine else 0)) + q + m.group(5)
        out.append(l)
    return out

def zones(lines, nos=None, own=()):
    """The `#line` zones of a text -> [(first, last)]: indices of the directive that leaves the numbering of the generated file and of
    the one that returns to it (the next line is again the line it has in the file: its number is nos[i] + 1 and it counts the
    file itself - no name, or one of the base names own). nos = the line each line has in the generated file; without it - or
    when the text never returns - a zone runs from the first directive to the last."""
    S = srctext._nocomment(lines); out = []; start = last = None; mine = True
    for i, l in enumerate(lines):
        m = is_directive(l) if S[i].lstrip().startswith('#') else None
        if not m: continue
        if start is None: start = i
        last = i
        if m.group(4) is not None: mine = _base(m.group(4)) in own
        if mine and nos and nos[i] is not None and int(m.group(2)) == nos[i] + 1: out.append((start, i)); start = None
    if start is not None: out.append((start, last))
    return out

def resync(t, f, text, within=None, method=None):
    """The `#line` directives of file f of target t that stand in front of a pin (blank lines between at most) set to the line they
    have in the generated file + 1 -> (text, reason | None). A pin is a line of the generated file: behind it the compiler has to
    count that file again, whatever the lines above the directive did to its place (carried lines, a zone of another variant).
    within = [(first, last)] line ranges looked at (default: the whole text). The reason ('line-pin:...') says that a pin follows
    a directive naming another file - no number makes that the line of this file; a text the generator rejects is left as it is
    (pins_fail names the pin). method: the line generator method, when t is no target of the configuration."""
    L = text.split('\n'); S = srctext._nocomment(L)
    D = [i for i, l in enumerate(L) if S[i].lstrip().startswith('#') and is_directive(l)]
    if not D or not f.endswith('.src'): return text, None
    lm = core.line_map(t, f, L, method)
    if not lm.exact: return text, None
    mine = True; why = None; ch = False
    for i in D:
        m = is_directive(L[i])
        if m.group(4) is not None: mine = _base(m.group(4)) == lm.name
        if within is not None and not any(a <= i <= b for a, b in within): continue
        j = next((k for k in range(i + 1, len(L)) if L[k].strip()), None)
        if j is None or not L[j].startswith('@') or lm.gen[i] is None: continue
        if not mine: why = why or 'line-pin:%s behind #line "%s"' % (L[j].split()[0], _base(m.group(4) or '?')); continue
        if int(m.group(2)) != lm.gen[i] + 1: L[i] = m.group(1) + str(lm.gen[i] + 1) + (m.group(3) or '') + m.group(5); ch = True
    return ('\n'.join(L) if ch else text), why

def _delta(nt, na, p, n, j1, j2, tno, ano):
    """Distance between the line numbers of the destination and the source at a hunk: taken at the unchanged line in front of it (behind it at the start of a function)."""
    if not tno or not ano: return 0
    if p > 0 and j1 > 0: a, b = tno[nt[p - 1][0]], ano[na[j1 - 1][0]]
    elif p + n < len(nt) and j2 < len(na): a, b = tno[nt[p + n][0]], ano[na[j2][0]]
    else: return 0
    return a - b if (a is not None and b is not None) else 0

def _after_gap(prev, gap):
    """The number of the line that follows a gap - blank lines and '@N' pins - behind line number prev (None: not known), or None
    when the gap holds anything else or the number cannot be told."""
    n = prev
    for l in gap:
        m = re.match(r'@(\d+)', l)
        if m: n = int(m.group(1)) - 1
        elif l.strip(): return None
        elif n is not None: n += 1
    return None if n is None else n + 1

def _renum(lines):
    """Line numbers of a piece of text by its pins alone, the first line being line 1 (the line after '@N' is line N): for the distance a line moves when lines above it change."""
    out = []; n = 0
    for l in lines:
        m = re.match(r'@(\d+)', l)
        if m: n = int(m.group(1)) - 1; out.append(None)
        else: n += 1; out.append(n)
    return out

def _seq_deltas(T, nt, hunks, after, na, form, tno, ano, dirs=None):
    """{hunk: distance its pins are moved by} when the hunks are carried one after the other from the top: the distance between the two
    variants at the unchanged line in front of a hunk (_delta), plus the lines that line itself has moved by the hunks above it."""
    D = {}; order = sorted(hunks, key=lambda h: h[4]); base = _renum(T)
    for k, h in enumerate(order):
        i1, i2, j1, j2, p = h; d = _delta(nt, na, p, i2 - i1, j1, j2, tno, ano)
        if k and p > 0 and j1 > 0:
            Np = _apply(T, nt, order[:k], after, na, form, tno, ano, D, dirs)
            if Np is None: return None
            i0 = nt[p - 1][0]; d += _renum(Np)[i0 + len(Np) - len(T)] - base[i0]         # (everything carried so far is above that line)
        D[h] = d
    return D

def _apply(T, nt, hunks, after, na, form, tno=None, ano=None, D=None, dirs=None):
    """Apply hunks[(i1,i2,j1,j2,p)] to the destination lines T from the bottom up -> new lines or None.
    D = {hunk: distance} (_seq_deltas) replaces the distance read at each hunk from the destination as it is - the line-table stage.
    dirs: how the `#line` directives of carried lines are moved with the pins (_shift)."""
    N = list(T); pinned = lambda ls: any(x.startswith('@') for x in ls)
    for i1, i2, j1, j2, p in sorted(hunks, key=lambda h: -h[4]):
        new = [after[na[j][0]] for j in range(j1, j2)]; n = i2 - i1
        old_idx = [nt[p + k][0] for k in range(n)]
        if i1 == i2 and j1 == j2:
            # a layout hunk: the text is the same on both sides and the line stands elsewhere - the lines between it and the line in front
            # (blank lines, pins) are those of the source, in every form
            d = D[(i1, i2, j1, j2, p)] if D is not None else _delta(nt, na, p, 0, j1, j2, tno, ano)
            N[nt[p - 1][0] + 1:nt[p][0]] = _shift(after[na[j1 - 1][0] + 1:na[j1][0]], d, dirs)
        elif form == 'keep':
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
        elif form in ('pin', 'layout'):
            # everything between the unchanged neighbours is replaced: the source lines with their pins and blank lines, the pins moved by the
            # local distance. When the destination pins the unchanged line that follows, that pin stays; otherwise the source's blank lines and pin
            # in front of it are taken as well (the line keeps its distance from the carried lines).
            # Form layout: they are taken in any case - the unchanged line that follows stands where it stands in the source.
            r1 = nt[p - 1][0] + 1 if p > 0 else 0; r2 = nt[p + n][0] if p + n < len(nt) else len(N)
            s1 = na[j1 - 1][0] + 1 if j1 > 0 else 0; s2 = na[j2][0] if j2 < len(na) else len(after)
            body = after[s1:na[j2 - 1][0] + 1] if j2 > j1 else []; stail = after[na[j2 - 1][0] + 1:s2] if j2 > j1 else after[s1:s2]
            dtail = N[old_idx[-1] + 1:r2] if n else N[r1:r2]
            d = D[(i1, i2, j1, j2, p)] if D is not None else _delta(nt, na, p, n, j1, j2, tno, ano)
            sbody = _shift(body, d, dirs)
            if n and j2 > j1:
                # the pin the destination has in front of the lines that are replaced stays when it gives the first carried line the
                # very number the blank lines / the pin of the source give it: the same line table, and the pin is not turned
                # into a blank line (a pin holds its line whatever is edited above it later)
                k = na[j1][0] - s1; dlead = N[r1:old_idx[0]]; prev = tno[nt[p - 1][0]] if (p > 0 and tno) else None
                if prev is not None and D is not None: prev += d - _delta(nt, na, p, n, j1, j2, tno, ano)       # (the hunks above move the line in front)
                if dlead != sbody[:k] and pinned(dlead) and _after_gap(prev, dlead) is not None and _after_gap(prev, dlead) == _after_gap(prev, sbody[:k]): sbody = dlead + sbody[k:]
            N[r1:r2] = sbody + (dtail if (pinned(dtail) and form == 'pin') else _shift(stail, d, dirs))
        else:
            if n == 0:
                r = nt[p][0] if p < len(nt) else len(N)
                while r > 0 and N[r - 1].startswith('@'): r -= 1
                N[r:r] = new
            else:
                r1, r2 = old_idx[0], old_idx[-1]
                N[r1:r2 + 1] = new
    return N

class Hunks:
    """The hunks of a (before -> after) change that have a place in the destination function lines T.
    layout (the line-table stage; before = T, tno / ano = the line numbers of the lines of T / after): where the text is the same on
    both sides and a line stands at another distance from the line in front of it than in the source, that is a hunk as well
    (a layout hunk, .gaps = {its number: (distance in the destination, in the source)}); the forms are LFORMS.
    The hunks that lie in one `#line` zone of either side (zones) are one hunk from the first to the last of them, the unchanged lines
    between them included (.zoned = its numbers): half a zone leaves the compiler counting other lines than the file has.
    dirs: see _shift (the `#line` directives of carried lines move with the pins)."""
    def __init__(self, T, before, after, tno=None, ano=None, layout=False, dirs=None):
        if dirs:                                                 # (the file names of the `#line` directives as the destination writes them: a path of the variant alone is no change)
            same = before is T or before == T; after = _rename(after, dirs); before = before if same else _rename(before, dirs)
        self.T = T; self.after = after; self.tno = tno; self.ano = ano; self.layout = layout; self.order = LFORMS if layout else FORMS
        self.dirs = dirs; self.zoned = set()
        nb = code(before); self.na = code(after); self.nt = code(T)
        self.Bn = [x[1] for x in nb]; self.An = [x[1] for x in self.na]; Tn = [x[1] for x in self.nt]
        self.placed = []                                         # [[(i1, i2, j1, j2, place in T), ...]]: one entry = one hunk, or neighbouring hunks that only balance their braces together
        self.gaps = {}
        gaps = bool(layout and Tn == self.Bn and tno and ano)
        if (Tn == self.An or self.Bn == self.An) and not gaps: return
        hb = next((k for k, x in enumerate(self.Bn) if '{' in x), 0); ha = next((k for k, x in enumerate(self.An) if '{' in x), 0)
        br = lambda ls: sum(x.count('{') - x.count('}') for x in (srctext.code_text(l)[0] for l in ls))      # (a brace in a comment of the line - `/* the closing } */` - is none)
        open_ = []; bal = 0
        for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, self.Bn, self.An, autojunk=False).get_opcodes():
            if tag == 'equal':
                for k in range(1, i2 - i1 if gaps else 0):       # the same lines: does each stand as far below the line in front of it as in the source
                    i = i1 + k; j = j1 + k
                    if i <= hb or j <= ha: continue
                    x = (tno[self.nt[i][0]], tno[self.nt[i - 1][0]], ano[self.na[j][0]], ano[self.na[j - 1][0]])
                    if None in x or x[0] - x[1] == x[2] - x[3]: continue
                    self.gaps[len(self.placed)] = (x[0] - x[1], x[2] - x[3]); self.placed.append([(i, i, j, j, i)])
                continue
            p = None
            if not (i1 <= hb or j1 <= ha):                       # the function head (prototype, line of the opening brace) is not carried over - it may differ between variants
                p = i1 if Tn == self.Bn else _place(Tn, self.Bn, i1, i2)       # when the destination text equals the text before the change, positions are the same
            if p is None:                                        # a hunk without a place: what was waiting for its braces stays on its own
                self.placed += [[h] for h in open_]; open_ = []; bal = 0; continue
            open_.append((i1, i2, j1, j2, p)); bal += br(self.Bn[i1:i2]) - br(self.An[j1:j2])
            if bal == 0: self.placed.append(open_); open_ = []   # `if (a) {` -> `if (a)` and the hunk that drops the closing brace go together
        self.placed += [[h] for h in open_]
        own = (dirs or {}).get('own') or ()
        za = [(self._at(self.na, a), self._at(self.na, b)) for a, b in zones(after, ano, own)]
        zb = [(self._at(nb, a), self._at(nb, b)) for a, b in zones(before, tno if Tn == self.Bn else None, own)]
        if za or zb: self._join_zones(za, zb)
    @staticmethod
    def _at(code_lines, i):
        """Index of line i of a text among its code lines (code())."""
        return next(k for k, x in enumerate(code_lines) if x[0] == i)
    def _join_zones(self, za, zb):
        """Make one hunk of the hunks that touch one zone (za = zones of the source, zb = of the text before, as code-line index ranges):
        from the first to the last of them, with the unchanged lines between - carried whole or not at all."""
        def touches(h, z, side):
            x1, x2 = (h[2], h[3]) if side else (h[0], h[1])
            return (x1 < z[1] + 1 and x2 > z[0]) or (x1 == x2 and z[0] < x1 <= z[1])
        for z, side in [(z, 1) for z in za] + [(z, 0) for z in zb]:
            ks = [k for k, g in enumerate(self.placed) if any(touches(h, z, side) for h in g)]
            hs = sorted(h for k in ks for h in self.placed[k])
            if not hs or len({h[4] - h[0] for h in hs}) != 1: continue        # (the places of the hunks do not line up in the destination: left as they are)
            span = (hs[0][0], max(h[1] for h in hs), min(h[2] for h in hs), max(h[3] for h in hs), hs[0][4])
            if span[2] == span[3] and span[0] == span[1]: continue           # only a layout hunk
            keep = [k for k in range(len(self.placed)) if k not in ks[1:]]; idx = {k: n for n, k in enumerate(keep)}
            self.placed[ks[0]] = [span]
            self.placed = [self.placed[k] for k in keep]
            self.gaps = {idx[k]: v for k, v in self.gaps.items() if k in idx and k != ks[0]}
            self.zoned = {idx[k] for k in self.zoned if k in idx} | {idx[ks[0]]}
    def build(self, ks, form):
        """Destination lines with the hunks numbered ks carried over in the given form, or None."""
        hs = [h for k in ks for h in self.placed[k]]; D = None
        if self.layout:
            D = _seq_deltas(self.T, self.nt, hs, self.after, self.na, form, self.tno, self.ano, self.dirs)
            if D is None: return None
        return _apply(self.T, self.nt, hs, self.after, self.na, form, self.tno, self.ano, D, self.dirs)
    def label(self, ks):
        ks = sorted(ks)
        if len(ks) == len(self.placed) and len(ks) > 1: return 'all%d' % len(ks)
        return '+'.join(('g%d' if k in self.gaps else ('z%d' if k in self.zoned else 'h%d')) % k for k in ks)
    def preview(self, ks):
        def prev(k, h):
            if k in self.gaps: return '~ %s  %d → %d line(s) below the line before' % (self.An[h[2]][:60], self.gaps[k][0], self.gaps[k][1])
            if k in self.zoned:
                da = [x for x in self.An[h[2]:h[3]] if is_directive(x)]; db_ = [x for x in self.Bn[h[0]:h[1]] if is_directive(x)]
                return ('#line zone, %d line(s) → %d: ' % (h[1] - h[0], h[3] - h[2]) + (('- ' + ' / '.join(db_)[:60] + '  ') if db_ else '') + '+ ' + ' / '.join(da)[:110]).strip()
            return ('- ' + ' / '.join(self.Bn[h[0]:h[1]])[:70] + '  + ' + ' / '.join(self.An[h[2]:h[3]])[:90]).strip()
        return ' ; '.join(prev(k, h) for k in sorted(ks) for h in self.placed[k])[:300]
    def forms(self, ks):
        """{form: lines} of one hunk set - forms that cannot be built, change nothing or repeat an earlier form are left out
        (line-table stage: a later one - the form closest to the source keeps its name). A set with a `#line` zone has the forms
        pin and layout only."""
        out = {}
        for form in (reversed(self.order) if self.layout else self.order):
            if form in ('keep', 'lines') and any(k in self.zoned for k in ks): continue      # a zone is its lines as they stand in the source: without the blank lines the directives count other lines
            N = self.build(ks, form)
            if N is None or N == self.T or any(N == x for x in out.values()): continue
            out[form] = N
        return out

# ---- comments that cite the original of the source variant
# A comment a change carries along may give the reason of the change as it was found in the ORIGINAL OF THE SOURCE variant (an address,
# an offset, an instruction quoted from its disassembly). In the destination that evidence is of another binary: the offsets differ
# and the instruction may not even be there. Such a comment is marked as carried (`/* [evidence of <source>] ... */`) or left out.
EVIDENCE = r'(?<![\w.])\+0x[0-9a-fA-F]+\b|\b0x[0-9a-fA-F]{3,}\b|\boriginal\b|\bdisassembl'
def evidence_cfg(src):
    """[crossport] of the configuration -> (mode 'mark' | 'drop' | 'keep', the mark with the source filled in, compiled pattern of
    what makes a comment evidence, pattern of a mark that is there already):
    evidence = "mark" (default) | "drop" | "keep", evidence_mark = "evidence of {source}", evidence_words = [more words / patterns]."""
    cf = (core.C.raw.get('crossport') or {}) if getattr(core, 'C', None) is not None else {}
    mode = cf.get('evidence', 'mark'); tmpl = cf.get('evidence_mark', 'evidence of {source}')
    words = [w for w in cf.get('evidence_words', ()) if w]
    rx = re.compile('|'.join([EVIDENCE] + ['(?:%s)' % w for w in words]), re.I)
    had = re.compile(r'\[' + re.escape(tmpl).replace(re.escape('{source}'), r'[\w.+-]+') + r'\]')
    return (mode if mode in ('mark', 'drop', 'keep') else 'mark', '[' + tmpl.replace('{source}', str(src)) + ']', rx, had)

def _comments(line):
    """Comments of one line -> [(start, end, body start, body end)] - `/* ... */` (to the end of the line when it is not closed there)
    and `// ...`; strings and character constants are skipped."""
    out = []; i = 0; n = len(line)
    while i < n:
        ch = line[i]
        if ch in '"\'':
            j = i + 1
            while j < n and line[j] != ch: j += 2 if line[j] == '\\' else 1
            i = j + 1; continue
        if line.startswith('//', i): out.append((i, n, i + 2, n)); break
        if line.startswith('/*', i):
            j = line.find('*/', i + 2)
            if j < 0: out.append((i, n, i + 2, n)); break
            out.append((i, j + 2, i + 2, j)); i = j + 2; continue
        i += 1
    return out

def mark_evidence(N, T, ev):
    """The new lines N of a destination function (T: its lines before): the comments of the lines that came from the source and cite
    its original (evidence_cfg) get the mark, or are left out. Lines the destination had already are not touched; a pin line
    (`@N`) and a comment that carries a mark of this kind already are left as they are."""
    if not ev or ev[0] == 'keep': return N
    mode, mark, rx, had = ev; have = collections.Counter(T); out = []
    for l in N:
        if have.get(l, 0) > 0 or l.startswith('@'):
            if have.get(l, 0) > 0: have[l] -= 1
            out.append(l); continue
        for a, b, ba, bb in reversed(_comments(l)):
            body = l[ba:bb]
            if not rx.search(body) or had.search(body): continue
            if mode == 'drop': l = (l[:a].rstrip() + (' ' + l[b:].lstrip() if l[b:].strip() else '')) if l[:a].strip() else l[b:].lstrip()
            else: l = l[:ba] + (' ' if body[:1] == ' ' else '') + mark + (' ' if body[:1] != ' ' else '') + body + l[bb:]
        out.append(l)
    return out

def candidates(T, before, after, maxc=16, tno=None, ano=None, check=None, layout=False, dirs=None):
    """Candidates of carrying the (before -> after) change over to the destination function lines T
    -> ([dict(tag, N, pv, ks (hunk numbers), form, na (why it is not applicable | None))], Hunks). layout: the line-table stage (Hunks).
    check(N) -> reason | None is the applicability check. Order: all hunks, then (when that is not applicable) the hunks that are
    applicable on their own together, single hunks, pairs (3 to 5 hunks); the form closest to the source first. At most maxc."""
    H = Hunks(T, before, after, tno, ano, layout, dirs); n = len(H.placed); out = []; seen = set()
    if not n: return out, H
    chk = check or (lambda N: None); ev = (dirs or {}).get('evidence')
    def add(ks):
        r = []; fs = H.forms(ks)
        for form in reversed(H.order):                               # the form closest to the source first
            N = fs.get(form)
            if N is None: continue
            if ev: N = mark_evidence(N, T, ev)                       # (comments that cite the original of the source variant: marked as carried, or left out)
            key = '\n'.join(N)
            if key in seen: continue
            N, kept = keep_locals(T, N, check)                       # (a dropped declaration the lines that stay still use is kept)
            seen.add(key); r.append(dict(tag='%s.%s' % (H.label(ks), form), N=N, pv=H.preview(ks), ks=tuple(sorted(ks)), form=form, na=chk(N), kept=kept))
            if r[-1]['na']: break                                   # not applicable: the other forms carry the same names - one record is enough
        return r
    sets = []
    if n > 1:
        a = add(range(n)); sets.append(a)
        if a and all(c['na'] for c in a):                        # carried whole it cannot compile: the hunks that can, together
            ok = [k for k in range(n) if any(half(chk(N)) is not False for N in H.forms([k]).values())]      # (half of a statement counts: its other half is one of the other hunks)
            if 1 < len(ok) < n: sets.append(add(ok))
    single = [add([k]) for k in range(n)]
    order = [c for s in sets for c in s]
    for rank in range(len(H.order)):                             # single hunks: every hunk in its form closest to the source, then the other forms
        order += [s[rank] for s in single if rank < len(s)]
    if 3 <= n <= 5:
        for a in range(n):
            for b in range(a + 1, n): order += add([a, b])
    return order[:maxc], H

def port(T, before, after, maxc=16, tno=None, ano=None):
    """Candidates [(tag, new lines, hunk preview)] of carrying the (before -> after) change over to the destination function lines T. [] when impossible."""
    return [(c['tag'], c['N'], c['pv']) for c in candidates(T, before, after, maxc, tno, ano)[0]]

# ---------------------------------------------------------------- applicability
def half(why):
    """Reason of the applicability check -> None when there is none, True when it says that the text holds half of a statement (the
    structure reasons: an `else`, a label, a `break`, a `goto` without what it belongs to - another hunk of the same change may
    bring the other half, so such a hunk is not given up in combinations), False for every other reason."""
    if not why: return None
    kind, _, what = why.partition(':')
    return kind in ('duplicate-case', 'needs-label', 'redeclares-label') or (kind == 'unbalanced' and what != 'braces')

def precheck(T, N, src, ti, si):
    """Why the carried-over text N of a destination function (text T before) cannot compile there, or None. src = the function text in the
    source target; ti / si = info() of the destination / source target. -> 'kind:name':
      unbalanced          braces: the braces no longer balance, or the function closes early (the hunk carries half of a block) -
                          counted in the code only (not in comments, strings, character constants), and only when the text of the
                          destination itself counts clean;
                          else / case / default / break / continue: the statement has lost what it belongs to - an `else` that no `if`
                          takes (the destination closes a block there, or its `if` has an `else` already), a label outside every
                          switch, a break / continue outside every loop (srctext.structure). The braces can balance all the same
      duplicate-case      a case label that the switch of the destination has already (the label as written, numbers by value)
      needs-label         a carried `goto name` whose label is nowhere in the function (the label is in a hunk that is not carried)
      redeclares-label    a goto label that the function has already
      missing-member      a member that the struct of the destination does not have (the type of `base` in base.member is looked up when base is
                          a local or a global), or one the source target declares and the destination neither declares nor uses
      missing-identifier  a function / global / macro / type declared at file scope in the source target that the destination never mentions
      arg-count           a call in the carried lines passes a number of arguments that no declaration of the function in the destination
                          takes, while one in the source target does (the two variants declare the function differently). Only when every
                          declaration in the destination fixes the number (no `...`, no default argument, no empty brackets) and the name is
                          no macro and no local in either variant
      needs-local         a local is used where no declaration reaches (its declaration is in a hunk that is not carried, or in an inner block of the destination)
      drops-local         the declaration of a local is dropped while the destination still uses it
      redeclares-local    a local ends up declared twice in one block
      line-pin            (checked when the file is put together) the '@N' pins of the new text cannot be honoured by the line generator of the target
    The structure reasons are given only where the reading is certain: the text of the destination and the text of the source both
    read clean (what compiles in its own variant and still reads wrong is a text this reader does not understand), and no conditional
    directive, #include or macro standing for part of a statement is in the way - everything else is left to the compiler.
    Names that neither target declares in its own sources (library functions, system macros) are left to the compiler."""
    cn = srctext._nocomment(N)
    # (only when the text of the destination itself reads clean: a header line that also holds a type - `struct s { ... }; int f(void) {`
    # - closes a brace in front of the body, and this count cannot tell that from half a block)
    if (srctext.closes_early(N) and not srctext.closes_early(T)) or (sum(s.count('(') - s.count(')') for s in cn) != 0 and sum(s.count('(') - s.count(')') for s in srctext._nocomment(T)) == 0): return 'unbalanced:braces'
    old = {x[1] for x in code(T)}; added = [N[i] for i, x in code(N) if x not in old]
    pa, ma = srctext.uses(added); pt, mt = srctext.uses(T)
    sn = srctext.local_scan(N); so = srctext.local_scan(T); ld = sn['decls']; ls = srctext.local_names(src) if src else set()
    for l in srctext._nocomment(added):                                  # base.member / base[i]->member where the struct of base is declared in the destination
        for m in re.finditer(r'(?<![\w.>])([A-Za-z_]\w*)\s*(?:\[[^\[\]]*\]\s*)*(?:\.|->)\s*([A-Za-z_]\w*)', l):
            t = ld.get(m.group(1)) if m.group(1) in ld else ti['vars'].get(m.group(1))
            for _ in range(4): t = ti['alias'].get(t, t)
            if t in ti['types'] and ti['types'][t] and srctext.OPEN not in ti['types'][t] and m.group(2) not in ti['types'][t]: return 'missing-member:' + m.group(2)
    for x in sorted(ma - mt):
        if x in si['members'] and x not in ti['members'] and x not in ti['muse']: return 'missing-member:' + x
    for x in sorted(pa - pt):
        if x not in ld and x not in ls and x not in ti['ids'] and x in si['top']: return 'missing-identifier:' + x
    x = arg_count(T, N, ti, si, set(ld) | ls)
    if x: return 'arg-count:' + x
    for x in sorted((sn['unseen'] & (set(ld) | set(so['decls']) | ls)) - so['unseen'] - ti['top']):          # a local of either variant written where no declaration reaches
        return ('drops-local:' if (x in so['decls'] and x not in ld) else 'needs-local:') + x
    for x in sorted(sn['dup'] - so['dup']): return 'redeclares-local:' + x
    mac = ti['macros'] | si['macros']; x = srctext.structure(N, mac)
    if x and srctext.structure(T, mac) == '' and (not src or srctext.structure(src, mac) == ''): return x
    return None

_CONST_INIT = re.compile(r'^\s*(?:[-+~!]?\s*(?:0[xX][0-9a-fA-F]+|\d+(?:\.\d*)?|[A-Za-z_]\w*)[uUlLfF]*|\'(?:\\.|[^\'\\])\'|"(?:\\.|[^"\\])*"|\{\s*0?\s*\})\s*$')
def decl_line(T, x, text=False):
    """Index of the line of the function text T that declares the local x in a statement of its own line, or None. Only a
    declaration that does nothing else counts: no initialiser, or a constant one (a number, a name, a string, {0}) - a line that
    calls something to initialise x cannot be kept next to a text that replaced it.
    text = True: -> (index, the declaration of x alone as a line) - of `int i, ret = -1;` the line `int ret = -1;`."""
    S = srctext._nocomment(T); body = False
    for i, s in enumerate(S):
        if not body:
            if '{' not in s: continue
            body = True; s = s[s.index('{') + 1:]
        if T[i].startswith('@') or s.lstrip().startswith('#') or s.count(';') != 1 or not s.rstrip().endswith(';'): continue
        st = s.strip()[:-1]
        try: ds = srctext._stmt_decls(st)
        except Exception: ds = []
        if x not in [n for n, _ in ds]: continue
        parts = srctext._split_top(st); mine = None
        for k, p in enumerate(parts):
            q = srctext._split_top(p, '=')
            if (srctext._declarator(p) if k else ds[0][0]) != x: continue
            if len(q) > 1 and not _CONST_INIT.match('='.join(q[1:])): return None
            mine = k
        if not text: return i
        if len(parts) == 1 or mine is None: return i, T[i]
        m = re.match(r'^(\s*)(.*?)[\*&\s]*[A-Za-z_]\w*\s*(?:\[[^\]]*\]\s*)*$', srctext._split_top(parts[0], '=')[0])          # the type words in front of the first declarator
        if not m or not m.group(2).strip(): return i, T[i]
        one = parts[mine].strip() if mine else parts[0][len(m.group(1)) + len(m.group(2)):].strip()
        return i, '%s%s %s;' % (re.match(r'\s*', T[i]).group(0), m.group(2).strip(), one)
    return None

def keep_locals(T, N, chk, limit=3):
    """The repair of `drops-local`: a carried text N of the destination function T that drops the declaration of a local which the
    lines that stay still use gets that declaration line back, where it stood (behind the nearest line above it that is still
    there) -> (text, [names kept]). The source variant does without the variable; here the lines that were not carried need it, and
    an unused or still-used declaration changes nothing the candidate is about. Only a declaration line of its own without a call
    (decl_line); the text is returned as it came when the check then names something else."""
    kept = []; cur = N
    for _ in range(limit):
        w = chk(cur) if chk else None
        if not w or not w.startswith('drops-local:'): break
        x = w.split(':', 1)[1]; hit = decl_line(T, x, True)
        if hit is None: return N, []
        i, line = hit; have = {}
        for k, s in code(cur): have.setdefault(s, k)
        at = next((have[s] for k, s in reversed(code(T[:i])) if s in have), None)
        if at is None: return N, []
        try: sibs = {n for n, _ in srctext._stmt_decls(srctext._nocomment([T[i]])[0].strip().rstrip(';'))} - {x}
        except Exception: sibs = set()
        j = at + 1                                           # behind what the line it shared with other variables has become (`int i, ret;` -> `int i;`): the order of the declarations stays
        while sibs and j < len(cur):
            s = srctext._nocomment([cur[j]])[0].strip()
            try: here = {n for n, _ in srctext._stmt_decls(s.rstrip(';'))} if s.endswith(';') and s.count(';') == 1 else set()
            except Exception: here = set()
            if not (here & sibs): break
            j += 1
        cur = cur[:j] + [line] + cur[j:]; kept.append(x)
    if kept and chk and chk(cur): return N, []               # (what the check names now is not for this repair: the candidate stays as it was, not applicable)
    return cur, kept

def head_of(L):
    """The head of a function text - everything in front of its opening brace - on one line, white space and pins aside."""
    out = []
    for l, s in zip(L, srctext._nocomment(L)):
        if l.startswith('@'): continue
        if '{' in s: out.append(s[:s.index('{')]); break
        out.append(s)
    return re.sub(r'\s+', ' ', ' '.join(out)).strip()

def head_return(t, name, F, here, there, src=None, Fsrc=None):
    """The sources F of target t with the return type of function `name` set to that of the head `there` (the definition and its
    prototypes - typesweep) -> (new sources, 'return type A → B') or (None, None): only when the two heads `here` / `there`
    (head_of) differ in an integer return type alone, both of the same width.
    src / Fsrc = the source variant and its sources: when the destination declares the function nowhere and the source variant does
    in a header the destination has too, that declaration is taken along (a C function that is called above its definition is
    `int` to the compiler until a prototype says otherwise) - behind the nearest line above it that both headers have, on a blank
    line when one follows there, else at the end of that line: no line of the header moves."""
    from . import typesweep as TS, variants as V
    mdl = TS.model(t); al = TS.ALIAS[mdl]; TY = TS.type_rx(al)
    def split(h):
        m = re.search(r'(?<![\w:~])%s\s*\(' % TS._name_rx(name), h)
        r = TS._ret_span(h, m.start(), TY, al) if m else None
        return (r[2], re.sub(r'\s+', ' ', h[:r[0]] + '#' + h[r[1]:])) if r else None
    a, b = split(here), split(there)
    if not a or not b or a[0] == b[0] or a[1] != b[1] or TS.WIDTH[mdl][a[0]] != TS.WIDTH[mdl][b[0]]: return None, None
    try: sw = TS.sweep(t, [name], F=F, kinds=['ret'], to='all', mdl=mdl)
    except TS.SweepError: return None, None
    ed = next((e for n, e, m in sw['variants'] if m['new'] == TS.TEXT[b[0]]), None)
    if ed is None: return None, None
    G, err = V.apply_edits(F, ed)
    if err is not None: return None, None
    what = 'return type %s → %s' % (TS.TEXT[a[0]], TS.TEXT[b[0]])
    pos = TS.find(F, name, t)
    if pos and src and Fsrc and not TS._prototypes(t, {f: TS._File(f, s) for f, s in F.items()}, name, pos[0], False):
        ps = TS.find(Fsrc, name, src)
        pr = [p for p in TS._prototypes(src, {f: TS._File(f, s) for f, s in Fsrc.items()}, name, ps[0], False) if core.cu_of_src(src, p[0].name) is None and p[0].name in G] if ps else []
        if pr:
            P, i = pr[0][0], pr[0][1]; L = G[P.name].split('\n'); norm = lambda s: re.sub(r'\s+', ' ', s.strip()); have = {}
            for k, l in enumerate(L):
                if l.strip() and not l.startswith('@'): have.setdefault(norm(l), []).append(k)
            at = next((have[norm(P.lines[q])][0] for q in range(i - 1, -1, -1) if len(have.get(norm(P.lines[q]), ())) == 1), None)
            if at is not None:
                proto = P.lines[i].strip()
                if at + 1 < len(L) and not L[at + 1].strip() and not (at + 2 < len(L) and L[at + 2].startswith('@')): L[at + 1] = proto
                else: L[at] = L[at].rstrip('\r') + ' ' + proto + ('\r' if L[at].endswith('\r') else '')
                G = dict(G); G[P.name] = '\n'.join(L); what += ' + its declaration in %s' % P.name
    return G, what

def arg_count(T, N, ti, si, local=()):
    """Name of a function that the carried-over text N (text T before) calls with a number of arguments the destination does not declare
    it with, or None. ti / si = info() of the destination / source target; local = names that are locals in either variant.
    Only a call on a line the change adds or rewrites counts (a call that spans lines: any of its lines), and only when it is certain by
    shape: every declaration of the name in the destination fixes its parameter count and none of them has that count, a declaration
    in the source target has it, and the name is no macro of either target. Everything else is left to the compiler."""
    old = {x[1] for x in code(T)}; new = {i for i, x in code(N) if x not in old}
    for a, b, name, n in srctext.call_args(N, body=True):
        if not any(i in new for i in range(a, b + 1)) or name in local or name in ti['macros'] or name in si['macros']: continue
        ct = ti['sigs'].get(name); cs = si['sigs'].get(name)
        if ct and cs and None not in ct and n not in ct and n in cs: return name
    return None

_SYNTAX = r"expected |at end of input|stray |without a previous|duplicate (case|label|member)|is not allowed here|not within a (switch|loop)|not within (loop|switch)|unterminated |missing terminating"
_TYPE = r'incompatible|conflicting |too (few|many) arguments|invalid (operands|conversion|use|type)|cannot convert|no matching function|ambiguat|lvalue required|assignment of read-only'

def err_diags(e):
    """Error text of a candidate (search.evaluate: 'cc: <first diagnostics joined by " / ">' or 'gen: <line generator message>') ->
    [(where, message)] per diagnostic: where = 'file:line[:column]' as the compiler names it (file without its directory - the
    generated source, so the line is the one the compiler counts), None when the text has none; message = what follows `error:`,
    quotes written as ', white space collapsed. A text without any diagnostic gives one entry with the text itself."""
    body = re.sub(r'^\s*(?:cc|gen):\s*', '', e or '').strip(); out = []
    for seg in body.split(' / '):
        seg = re.sub(r'\s+', ' ', re.sub("[‘’`]", "'", seg)).strip(); seg = seg[:-2].rstrip() if seg.endswith(' /') else seg
        if not seg: continue
        m = re.match(r"(?:(\S+?):(\d+)(?::(\d+))?:\s*)?(?:fatal )?error:\s*(.*)$", seg) or re.match(r"(\S+?):(\d+)(?::(\d+))?:\s*(.*)$", seg)
        if not m: out.append((None, seg)); continue
        at = '%s:%s%s' % (re.split(r'[\\/]', m.group(1))[-1], m.group(2), ':' + m.group(3) if m.group(3) else '') if m.group(1) else None
        out.append((at, m.group(4).strip() or seg))
    return out or [(None, body)]

def err_where(e):
    """'file:line[:column]: message' of the first diagnostic of an error text that names a place, else its first message ('' for an empty text)."""
    ds = err_diags(e); w, msg = next((d for d in ds if d[0]), ds[0])
    return ('%s: %s' % (w, msg)) if w else msg

def _pin_of(msg):
    """'@N' of a line generator message ('@N unreachable ...', 'line N already passed ...', 'cannot fit at @N'), or None."""
    m = re.search(r'@(\d+)', msg or '') or re.search(r'\bline (\d+) already passed', msg or '')
    return '@' + m.group(1) if m else None

def _decl_name(d):
    """Name of what a declaration declares, as a diagnostic quotes it: 'int f(const char*, int)' -> f, 'f' -> f, 'node_t* g' -> g,
    'f(unsigned int)::<anonymous struct> cfg' -> cfg (a local of f). None when the text names nothing (a bare type)."""
    d = d.strip()
    if d.endswith(')'):                                  # the parameter list: the last bracket group
        k = 0
        for i in range(len(d) - 1, -1, -1):
            k += (d[i] == ')') - (d[i] == '(')
            if k == 0: d = d[:i]; break
    ids = re.findall(r'[A-Za-z_~][\w~]*', d)
    return ids[-1] if ids and ids[-1] not in srctext._TYPE_KW else None

def err_reason(e, width=64):
    """Compile / generation error text -> 'kind:what' (for the summary by reason). what is never empty: the name the diagnostic is
    about, or - for the kinds that have no name - the message itself (at most width characters), so that two different errors are
    not counted as one and a reason always says what happened:
      line-pin:@N             the line generator rejects the text (gen:)
      undeclared:name  no-member:name  redeclared:name
      too-many-args:function  too-few-args:function      the call does not fit the declaration of the destination
      conflicting:name        a declaration that contradicts an earlier one (a carried header against the prototype)
      conversion:A to B       an argument / value of another type
      type:message            other type errors          syntax:message  a hunk that carries half of a construct (what the applicability check did not tell beforehand)
      other:message           anything else (also a compiler that did not run: the text it left)"""
    e = (e or '').strip(); cut = lambda s: s if len(s) <= width else s[:width - 1].rstrip() + '…'
    if e.startswith('gen:'): return 'line-pin:' + (_pin_of(e) or cut(e[4:].strip()) or 'no message from the line generator')
    q = re.sub("[‘’`]", "'", e)
    m = re.search(r"error: '?([A-Za-z_]\w*)'? undeclared|implicit declaration of function '?([A-Za-z_]\w*)|'([A-Za-z_]\w*)' was not declared", q)
    if m: return 'undeclared:' + next(x for x in m.groups() if x)
    m = re.search(r"has no member named '?([A-Za-z_]\w*)", q)
    if m: return 'no-member:' + m.group(1)
    m = re.search(r"(?:redeclaration|redefinition) of '?(?:\w+ )*([A-Za-z_]\w*)", q)
    if m: return 'redeclared:' + m.group(1)
    m = re.search(r"too (few|many) arguments to function '([^']*)'", q) or re.search(r"too (few|many) arguments to function '([^'(]*)\(", q)       # (the quoted declaration whole, or cut off behind its name - never a name that is cut off itself)
    if m and _decl_name(m.group(2)): return 'too-%s-args:%s' % (m.group(1), _decl_name(m.group(2)))
    m = re.search(r"(?:conflicting (?:types for|declaration(?: of)?)|ambiguating new declaration(?: of)?) '([^']*)'", q)
    if m and _decl_name(m.group(1)): return 'conflicting:' + _decl_name(m.group(1))
    m = re.search(r"(?:cannot convert|invalid conversion from) '([^']*)'?(?: to '([^']*))?", q)
    if m:
        ty = lambda s: re.sub(r'\s*\{aka [^}]*\}?', '', s or '').strip() or '…'
        return 'conversion:' + cut('%s to %s' % (ty(m.group(1)), ty(m.group(2))))
    ds = err_diags(e)
    for kind, rx in (('syntax', _SYNTAX), ('type', _TYPE)):
        for w, msg in ds:
            if re.search(rx, msg): return '%s:%s' % (kind, cut(msg))
    return 'other:' + (cut(ds[0][1]) or 'no error text')

def err_record(text, **who):
    """One rejected candidate for errors[] of the result: who it is (target, func, name, src, via, hunk, preview) with reason = err_reason,
    at = the first diagnostic with its place (err_where) and message = the error text as the compile job returned it."""
    return dict(who, reason=err_reason(text), at=err_where(text), message=text or '')

# ---- a definition the carried lines need: the source variant has a function of that name with a parameter list the destination lacks
_TYPEWORDS = frozenset('int char long short unsigned signed float double void bool const volatile struct union enum class register restrict'.split())
_NOCALL = frozenset('if while for switch return sizeof defined catch alignof typeof decltype'.split())
CXX_EXT = ('.cpp', '.cc', '.cxx', '.C', '.c++')

def params_of(head, name):
    """The parameter types of function `name` in a head (head_of) -> a tuple of the types as written, parameter names and white space
    aside ('const struct rec*', 'int', 'char[]'); () for no parameters; None when the head is not read."""
    m = re.search(r'(?<![\w~])%s\s*\(' % re.escape(name.split('::')[-1]), head or '')
    if not m: return None
    i = j = m.end(); d = 1
    while j < len(head) and d: d += (head[j] == '(') - (head[j] == ')'); j += 1
    if d: return None
    body = head[i:j - 1].strip()
    if body in ('', 'void'): return ()
    parts = ['']; d = 0
    for ch in body:
        d += (ch in '(<[') - (ch in ')>]')
        if ch == ',' and d == 0: parts.append('')
        else: parts[-1] += ch
    out = []
    for x in parts:
        x = x.split('=')[0].strip()
        m = re.match(r'^(.*[\w\*&>\s])(?<!\w)([A-Za-z_]\w*)\s*((?:\[[^\]]*\]\s*)*)$', x)
        if m and m.group(2) not in _TYPEWORDS and m.group(1).split() and m.group(1).split()[-1] not in ('struct', 'union', 'enum', 'class') and (set(re.findall(r'[A-Za-z_]\w*', m.group(1))) - {'const', 'volatile', 'register', 'restrict'}):
            x = m.group(1) + m.group(3)
        out.append(re.sub(r'\s*([\*&\[\],<>])\s*', r'\1', re.sub(r'\s+', ' ', x)).strip())
    return tuple(out)

def _body_end(lines, a):
    """Where the first brace group from line a on closes -> (line, column behind the closing brace) or None; braces in strings,
    character constants and comments are none."""
    d = 0; inc = False; q = None
    for i in range(a, len(lines)):
        l = lines[i]; k = 0
        if l.startswith('@'): continue
        while k < len(l):
            c = l[k]
            if inc:
                j = l.find('*/', k)
                if j < 0: break
                inc = False; k = j + 2; continue
            if q:
                if c == '\\': k += 2; continue
                if c == q: q = None
                k += 1; continue
            if c in '"\'': q = c
            elif l.startswith('//', k): break
            elif l.startswith('/*', k): inc = True; k += 2; continue
            elif c == '{': d += 1
            elif c == '}':
                d -= 1
                if d == 0: return i, k + 1
            k += 1
        q = None
    return None

def defs_of(lines, name):
    """Every definition of function `name` in a text (C++ overloads, a renumbered copy) -> [(first, last, parameter types | None)].
    A definition that begins on the line another one of the name ends on (with_defs writes them so) is found as well."""
    out = []; off = 0
    while off < len(lines):
        r = core.find_func(lines[off:], name)
        if not r: break
        a, b = r[0] + off, r[1] + off; out.append((a, b, params_of(head_of(lines[a:b + 1]), name))); off = b + 1
        e = _body_end(lines, a)
        while e is not None and e[0] == b:                     # the rest of the line the body ends on: the next definition of the name may begin there
            rest = [lines[b][e[1]:].lstrip()] + lines[b + 1:]; r = core.find_func(rest, name) if rest[0] else None
            if not r or r[0] != 0: break
            out.append((b, b + r[1], params_of(head_of(rest[:r[1] + 1]), name))); off = b + r[1] + 1
            if r[1]: break
            e2 = _body_end(rest, 0); e = (b, len(lines[b]) - len(rest[0]) + e2[1]) if e2 is not None and e2[0] == 0 else None
    return out

def called_names(lines):
    """The names in front of a `(` on these lines (comments and strings aside; no keywords) - what the lines call, or declare."""
    out = []
    for s in srctext._nocomment(lines):
        if s.lstrip().startswith('#'): continue
        out += [n for n in re.findall(r'(?<![\w.>])([A-Za-z_]\w*)\s*\(', s) if n not in _NOCALL and n not in _TYPEWORDS]
    return list(dict.fromkeys(out))

def _sig(name, sig): return '%s(%s)' % (name, ', '.join(sig))

def missing_defs(added, removed, FS, FD):
    """Definitions the lines a candidate carries need and the destination does not have: a function called on the carried lines
    (added) that the destination defines, and that the source variant defines with a parameter list no definition of the
    destination has - an overload, or the same helper with another parameter type. The compiler then reads the call against the
    definition that is there ('invalid conversion', 'no matching function'): the cause is the definition that was not carried.
    FS / FD = {file: text} of the source variant / of the destination. removed = the lines the candidate replaces: a function they
    call that the source variant no longer defines is named as what the definition was before (was).
    -> [dict(name, sig = parameter types, text = 'name(types)', file, line, last (where the source variant defines it), lines = its
    text there, here = ['name(types)' of the definitions of the destination], here_file (the file that holds the first of them),
    was = [names])]"""
    out = []; seen = set(); defs = lambda F, n: [(f, a, b, sg, L) for f, L in ((f, t.split('\n')) for f, t in sorted(F.items()) if n in t) for a, b, sg in defs_of(L, n)]
    for n in called_names(added):
        D = defs(FD, n)
        if not D or any(sg is None for f, a, b, sg, L in D): continue        # (no definition here: an external function, or a missing name - the applicability check's business)
        have = {sg for f, a, b, sg, L in D}
        for f, a, b, sg, L in defs(FS, n):
            if sg is None or sg in have or (n, sg) in seen: continue
            seen.add((n, sg))
            was = [g for g in called_names(removed) if g != n and g not in called_names(added) and defs(FD, g) and not defs(FS, g)]
            out.append(dict(name=n, sig=sg, text=_sig(n, sg), file=f, line=a + 1, last=b + 1, lines=L[a:b + 1], here=[_sig(n, x) for x in sorted(have)], here_file=D[0][0], was=was))
    return out

def needs_text(nd, src):
    """One sentence for a missing definition (missing_defs)."""
    return 'the carried lines call %s, and %s defines %s (%s:%d) where this variant has only %s%s - that definition was not carried: put it into %s first (a C++ overload stands next to the definition that is there)' % (
        nd['name'], src, nd['text'], nd['file'], nd['line'], ' / '.join(nd['here'][:3]), '; the lines they replace call %s, which %s no longer defines (its definition there became this one)' % (', '.join(nd['was'][:2]), src) if nd.get('was') else '', nd['here_file'])

def _uncomment(lines):
    """Lines without their comments (// and /* */, also across lines), strings and character constants as they are."""
    out = []; inc = False
    for l in lines:
        o = []; i = 0; q = None
        while i < len(l):
            c = l[i]
            if inc:
                j = l.find('*/', i)
                if j < 0: i = len(l); break
                inc = False; i = j + 2; o.append(' '); continue
            if q:
                o.append(c)
                if c == '\\' and i + 1 < len(l): o.append(l[i + 1]); i += 2; continue
                if c == q: q = None
                i += 1; continue
            if c in '"\'': q = c; o.append(c); i += 1; continue
            if l.startswith('//', i): break
            if l.startswith('/*', i): inc = True; i += 2; continue
            o.append(c); i += 1
        out.append(''.join(o))
    return out

def with_defs(F, needs):
    """The destination sources F with the definitions of needs (missing_defs) written in: each on one line - its text in the source
    variant without comments, pins and `#line` directives - in front of the first definition of that name here, on the line of
    its head (no line of the file moves; the line rows of the new definition are that line's). -> (new sources, ['name(types)'])
    or (None, why): a definition with another preprocessor line inside, a head that begins with a pin or a directive."""
    G = dict(F); done = []
    for nd in needs:
        body = []
        for l, u in zip(nd['lines'], _uncomment(nd['lines'])):
            if l.startswith('@') or not u.strip(): continue
            if u.lstrip().startswith('#'):
                if is_directive(l): continue
                return None, 'a preprocessor line inside %s' % nd['text']
            body.append(u.strip())
        f = nd['here_file'] if nd['here_file'] in G else None
        if f is None: return None, 'no file for %s' % nd['text']
        L = G[f].split('\n'); D = defs_of(L, nd['name'])
        if not D: return None, 'no definition of %s in %s' % (nd['name'], f)
        a = D[0][0]
        if L[a].startswith('@') or L[a].lstrip().startswith('#'): return None, 'the head of %s begins with a pin or a directive' % nd['name']
        L[a] = ' '.join(body) + ' ' + L[a]; G[f] = '\n'.join(L); done.append(nd['text'])
    return G, done

# ---------------------------------------------------------------- what a function depends on outside its own text
_DEFINE = re.compile(r'^\s*#\s*define\s+([A-Za-z_]\w*)')
_PROTO = re.compile(r'^\s*(?!typedef\b|return\b|else\b|goto\b|case\b|delete\b|new\b|throw\b)([A-Za-z_][\w\s\*&:<>,]*?[\s\*&])([A-Za-z_]\w*)\s*\(([^;{}=]*)\)\s*(?:const\s*)?;\s*$')
_MEMBER = re.compile(r'^\s*(?!return\b|typedef\b|goto\b|else\b)([A-Za-z_][\w\s\*:<>,]*?[\s\*])([A-Za-z_]\w*)\s*(?:\[[^\]]*\]\s*)*(?::\s*\d+\s*)?;\s*$')
_FPMEMBER = re.compile(r'\(\s*\*\s*([A-Za-z_]\w*)\s*\)\s*\(')
DEP_NOTE = '      ! with the definition(s) of %s for: %s - this variant writes them otherwise; the candidate replaces them (files: %s). A definition in a header reaches every function that uses it: scored on this CU alone, `apply-patch` builds the whole target'
DEP_KINDS = ('macro', 'typedef', 'proto', 'head')     # the definitions a candidate can carry: a macro, a typedef without a body, a prototype on one line, the head of a function definition (return type, name, parameters - its body stays)
_HEADER = re.compile(r'\.(?:h|hh|hpp|hxx|inc)(?:\.src)?$')
_HEADWORDS = frozenset('static inline __inline __inline__ extern size_t ssize_t uint8_t uint16_t uint32_t uint64_t int8_t int16_t int32_t int64_t uintptr_t intptr_t wchar_t __attribute__ noinline always_inline unused'.split())      # words a head may gain that every variant knows

def _norm(text):
    """A definition as the compiler reads it, for comparing two variants: white space collapsed and taken away around punctuation."""
    return re.sub(r'\s*([^\w\s])\s*', r'\1', re.sub(r'\s+', ' ', text.replace('\\\n', ' ')).strip())

def _typedef_name(txt):
    """The name a `typedef ...;` statement declares - None when it declares several, or none this reading finds."""
    t = txt[:txt.rfind(';')] if ';' in txt else txt
    if '{' in t:
        tail = t[t.rfind('}') + 1:]
        if ',' in tail: return None
        m = re.findall(r'[A-Za-z_]\w*', tail); return m[-1] if m else None
    m = _FPMEMBER.search(t)
    if m: return m.group(1)
    if ',' in re.sub(r'\([^()]*\)|<[^<>]*>', '', t): return None
    m = re.search(r'([A-Za-z_]\w*)\s*(?:\[[^\]]*\]\s*)*$', t)
    return m.group(1) if m else None

def file_defs(F):
    """What the sources {file: text} define outside function bodies, by name -> (defs, members):
    defs = {name: [dict(kind = 'macro' (#define, with its continuation lines) | 'typedef' | 'proto' (a function prototype on one
    line) | 'head' (the head of a function definition up to its opening brace: return type, name, parameters; col = the column
    of that brace in line `last`, calls = the functions its body calls when the function can be inlined into its callers - one
    of a header, a static or an inline one), file, line, last (0-based, inclusive), text = its lines without comments and pins,
    norm = the text for comparing)]},
    members = {name: {the declaration lines of a struct field or a global of that name, normalised}} - what leads from a
    member a function reads (`p->cb`) to the type it is declared with (`notify_t cb;`)."""
    D = {}; M = {}
    for f in sorted(F):
        L = F[f].split('\n'); U = _uncomment(L); inside = set(); heads = {}; mask = None
        try:
            for h0, hk, k, name in srctext.func_spans(L, linkage=True): inside.update(range(hk, k + 1)); heads[h0] = (hk, k, name)
        except Exception: pass
        def add(name, kind, a, b):
            text = [U[i] for i in range(a, b + 1) if not L[i].startswith('@')]
            D.setdefault(name, []).append(dict(kind=kind, file=f, line=a, last=b, text=text, norm=_norm('\n'.join(x.rstrip() for x in text))))
        i = 0
        while i < len(L):
            u = U[i]
            if L[i].startswith('@') or not u.strip(): i += 1; continue
            m = _DEFINE.match(u)
            if m:                                                      # (a macro is a macro wherever it stands - also inside a function body)
                j = i
                while U[j].rstrip().endswith('\\') and j + 1 < len(L): j += 1
                add(m.group(1), 'macro', i, j); i = j + 1; continue
            if i in heads and not u.lstrip().startswith('#'):          # the head of a function definition, up to its opening brace
                hk, k, name = heads[i]
                if mask is None: mask = srctext.code_mask(L, pp=False)
                col = mask[hk].find('{')
                if col >= 0 and name not in _NOCALL and name not in _TYPEWORDS:
                    text = [U[j] for j in range(i, hk) if not L[j].startswith('@')] + [mask[hk][:col]]
                    d = dict(kind='head', file=f, line=i, last=hk, col=col, text=text, norm=_norm('\n'.join(x.rstrip() for x in text)))
                    if _HEADER.search(f) or re.search(r'\b(?:static|inline|__inline__|__inline)\b', d['norm']): d['calls'] = sorted(srctext.calls(L[hk:k + 1]) - {name})
                    D.setdefault(name, []).append(d)
            if u.lstrip().startswith('#') or i in inside: i += 1; continue
            if re.match(r'\s*typedef\b', u):
                j = i; txt = u
                while (txt.count('{') > txt.count('}') or ';' not in txt[txt.rfind('}') + 1:]) and j + 1 < len(L) and j - i < 600:
                    j += 1
                    if not L[j].startswith('@') and not U[j].lstrip().startswith('#'): txt += ' ' + U[j]
                n = _typedef_name(txt)
                if n: add(n, 'typedef', i, j)
                for k in range(i, j + 1):                              # (the fields of a struct declared in the typedef)
                    mm = _MEMBER.match(U[k]) or None
                    if mm and k > i: M.setdefault(mm.group(2), set()).add(_norm(U[k]))
                    for fp in (_FPMEMBER.findall(U[k]) if k > i else ()): M.setdefault(fp, set()).add(_norm(U[k]))
                i = j + 1; continue
            pm = _PROTO.match(u)
            if pm and pm.group(2) not in _NOCALL and pm.group(2) not in _TYPEWORDS: add(pm.group(2), 'proto', i, i)
            mm = _MEMBER.match(u)
            if mm: M.setdefault(mm.group(2), set()).add(_norm(u))
            for fp in _FPMEMBER.findall(u): M.setdefault(fp, set()).add(_norm(u))
            i += 1
    return D, M

def dep_names(texts, D, M, depth=3):
    """The names the function texts (lists of lines: the function here, the function there) depend on: every identifier they
    write, the identifiers of the declaration of every member they read (members of file_defs), and - `depth` times - the
    identifiers of the definitions of those names (a macro that expands to another macro, a prototype that names a typedef)
    and the functions a function among them calls that can be inlined into its callers (the `calls` of a head: an inline
    function of a header that passes its argument on to a function whose prototype differs)."""
    used = set(); mem = set(); ids = lambda t: set(re.findall(r'[A-Za-z_]\w*', t))
    for L in texts:
        p_, m_ = srctext.uses(L); used |= p_; mem |= m_
    for n in mem:
        for t in M.get(n, ()): used |= ids(t)
    for _ in range(depth):
        add = set()
        for n in used:
            for d in D.get(n, ()): add |= ids(d['norm']) | set(d.get('calls', ()))
        if add <= used: break
        used |= add
    return used

def dep_diffs(texts_here, texts_there, here, there):
    """The definitions a function depends on that the two variants write differently. texts_here / texts_there = the text of the
    function (and of its helpers) in the destination / in the source variant, here / there = file_defs of the two.
    A name is compared file by file where both variants define it in a file of the same name, else over all its definitions.
    -> [dict(name, kind, here = 'file:line', there = 'file:line', text_here, text_there (the first definition of each side, one
    line), carry (a candidate can take the definition of the source: one macro, one typedef without a body - an alias, the
    type of a function pointer -, one prototype or the head of one function definition (another parameter type, another return
    type, `inline` or not) on each side, no pin and no preprocessor line inside the one here; a struct that differs in its
    members is told, not carried))] - macros first; a name whose prototype (a header) and definition (a source file) both
    differ gives an entry for each file. A hunk of the function text does not carry these: the code of a
    function whose text is the same in both variants still differs when a macro it uses expands to something else, or the type
    of a callback it calls returns another type."""
    (DH, MH), (DT, MT) = here, there
    used = dep_names(texts_here, DH, MH) | dep_names(texts_there, DT, MT); out = []
    one = lambda d: re.sub(r'\s+', ' ', ' '.join(x.rstrip().rstrip('\\').strip() for x in d['text'])).strip()
    for n in sorted(used):
        a, b = DH.get(n), DT.get(n)
        if not a or not b: continue
        both = {d['file'] for d in a} & {d['file'] for d in b}          # (a name several files define - copies of a header for other variants, a prototype in a header and the definition in a source file: the files both variants have are compared, each with its namesake)
        if both:
            bad = sorted(f for f in both if {d['norm'] for d in a if d['file'] == f} != {d['norm'] for d in b if d['file'] == f})
            if not bad: continue
            pairs = [([d for d in a if d['file'] == f], [d for d in b if d['file'] == f]) for f in bad]      # (every file that differs: the prototype of a header and the head of the definition go together)
        elif {d['norm'] for d in a} == {d['norm'] for d in b}: continue
        else: pairs = [(a, b)]
        for a, b in pairs:
            if not a or not b: continue
            ok = len(a) == 1 and len(b) == 1 and a[0]['kind'] == b[0]['kind'] and a[0]['kind'] in DEP_KINDS and not any(x.lstrip().startswith('#') for x in a[0]['text'][1:])
            if ok and a[0]['kind'] == 'typedef' and ('{' in a[0]['norm'] or '{' in b[0]['norm']): ok = False      # (a typedef with a body - a struct, an enum: its members are what other code of this variant uses; told, not carried)
            if ok and a[0]['kind'] in ('proto', 'head'):               # a prototype / a head that names something this variant does not have (a typedef of the source, a parameter under another name - the body here uses the name it has): told, not carried
                new = set(re.findall(r'[A-Za-z_]\w*', b[0]['norm'])) - set(re.findall(r'[A-Za-z_]\w*', a[0]['norm']))
                if any(x not in DH and x not in _TYPEWORDS and x not in _HEADWORDS for x in new): ok = False
            out.append(dict(name=n, kind=a[0]['kind'] if a[0]['kind'] == b[0]['kind'] else '%s/%s' % (a[0]['kind'], b[0]['kind']), here='%s:%d' % (a[0]['file'], a[0]['line'] + 1), there='%s:%d' % (b[0]['file'], b[0]['line'] + 1),
                            text_here=one(a[0])[:400], text_there=one(b[0]), carry=ok))
    out.sort(key=lambda d: (d['kind'] != 'macro', d['kind'] != 'typedef', d['name'], d['here']))
    return out

def with_deps(F, diffs):
    """The destination sources F with the definitions of diffs (dep_diffs, those with carry) replaced by the ones of the source
    variant: the text of the source on the first line of the definition here (comments left out, continuation lines joined), the
    other lines of the definition here left blank - no line of the file moves. Of a function definition the head alone is
    replaced (kind 'head'): its opening brace and the body stay as they are. -> (new sources, [names]) or (None, why)."""
    G = dict(F); done = []
    for d in diffs:
        if not d.get('carry'): continue
        f = d['here'].rsplit(':', 1)[0]
        if f not in G: return None, 'no file %s' % f
        L = G[f].split('\n'); cur = [x for x in file_defs({f: G[f]})[0].get(d['name'], ()) if x['kind'] == d['kind']]
        if len(cur) != 1: return None, '%s is not defined once in %s' % (d['name'], f)
        a, b = cur[0]['line'], cur[0]['last']
        if any(L[i].startswith('@') for i in range(a, b + 1)): return None, 'a pin inside the definition of %s' % d['name']
        ind = re.match(r'\s*', L[a]).group(0)
        if d['kind'] == 'head':                                    # the head alone: the opening brace and what stands behind it on its line stay where they are
            rest = L[b][cur[0]['col']:]
            L[a] = ind + d['text_there'].strip() + (' ' + rest if a == b else '')
            for i in range(a + 1, b): L[i] = ''
            if b > a: L[b] = rest
        else:
            L[a] = ind + d['text_there']
            for i in range(a + 1, b + 1): L[i] = ''
        G[f] = '\n'.join(L)
        if d['name'] not in done: done.append(d['name'])
    return (G, done) if done else (None, 'nothing to carry')

def deps_text(deps, src, show=4):
    """One sentence for the definitions a function depends on that differ from those of a source variant (dep_diffs)."""
    part = lambda d: '%s %s (here %s, there %s)' % (d['kind'], d['name'], d['here'], d['there'])
    return 'definitions the function depends on differ from those of %s - no hunk of the function carries them: %s%s' % (src, '; '.join(part(d) for d in deps[:show]), ' ... (+%d)' % (len(deps) - show) if len(deps) > show else '')

def error_lines(errs, shown=None):
    """Text lines for the compile errors of a run (errs = [err_record]): the count by reason, then one example per reason - where the
    compiler stopped, what it said and which candidate it was - for the `shown` most frequent reasons (ERR_SHOWN)."""
    shown = ERR_SHOWN if shown is None else shown
    cnt = collections.Counter(x['reason'] for x in errs)
    if not cnt: return []
    out = ['  compile errors %d: %s' % (len(errs), _reasons(cnt))]
    for k, v in cnt.most_common(shown):
        x = next(x for x in errs if x['reason'] == k)
        out.append('      %s ×%d: %s  [%s %s ← %s %s %s]' % (k, v, x['at'][:200], x['target'], x['name'][:30], x['src'], x['via'], x['hunk']))
        for nd in ({n['text']: n for y in errs if y['reason'] == k for n in y.get('needs') or ()}).values():       # (why: a definition of the source variant the carried call needs)
            out.append('        cause: %s' % needs_text(nd, nd['src']))
    if len(cnt) > shown: out.append('      … %d more reason(s): every error is in errors[] of --json' % (len(cnt) - shown))
    return out

def _reasons(cnt, top=4):
    """Counter of 'kind:name' -> 'kind N (name n, ...)' texts, most frequent first."""
    kinds = collections.OrderedDict()
    for k, v in cnt.most_common():
        kind, _, name = k.partition(':'); kinds.setdefault(kind, collections.Counter())[name] += v
    return ', '.join('%s %d%s' % (kind, sum(c.values()), (' (%s)' % ', '.join('%s %d' % (n, v) for n, v in c.most_common(top) if n)) if any(c) else '')
                     for kind, c in sorted(kinds.items(), key=lambda kv: -sum(kv[1].values())))

def pins_fail(t, mods):
    """'line-pin:@N' when the line generator of target t cannot honour the '@N' pins of a changed .src text (a pin already passed, a stretch that does not fit), else None."""
    from .tools import linepad
    for f, text in mods.items():
        if not f.endswith('.src') or '\n@' not in text: continue
        try: linepad.METHODS[core.TARGETS[t]['linepad'](core.gen_name(t, f))](text, f)
        except (linepad.LinepadError, ValueError, AssertionError, KeyError) as e:           # (the pin is read from a generator message only: any other text may hold a number of its own)
            return 'line-pin:' + ((_pin_of(str(e)) if isinstance(e, linepad.LinepadError) else None) or exc_text(e))
    return None

# ---------------------------------------------------------------- run
def udiff(mods, files):
    """Unified diff of the changed files (mods = {file: new text}) against the texts they were made from (files) - what apply-patch takes
    as a patch file. Unlike the changed files themselves it can be applied after other functions of the same file have changed."""
    out = []
    for f in sorted(mods):
        for l in difflib.unified_diff(files.get(f, '').splitlines(True), mods[f].splitlines(True), f, f, n=3):
            out.append(l if l.endswith('\n') else l + '\n\\ No newline at end of file\n')
    return ''.join(out)

def family_of(S, all_=False):
    """Targets in the same family as S (S itself excluded). With all_: every search target."""
    if all_: return [t for t in core.TARGETS if t != S]
    out = []
    for fam, ts in core.C.families.items():
        if S in ts: out += [t for t in ts if t != S and t not in out and t in core.TARGETS]
    return out

def run(sources=None, to=None, funcs=None, frm='both', all_=False, J=12, maxc=24, out=print, save=True, limit=None, any_state=False, helpers=True, check=True, depth=3, fresh=True, semantic=True, lines=True, code_stage=True, deps=True):
    """-> dict(found=[...improvements], tried, pairs, changes, stats, na, reasons, errors, nobase, unported, skipped, skip, lines). Nothing is applied.
    skipped = the (function of the destination that does not match, source) pairs no candidate was made for, each with its reason
    (SKIPS; skip_records) - above all source-differs: the same-named function does not match in the source either, so the default
    mode does not take its text, and the record says what `--any-state` would carry (backup changes, text differs); skip = {reason: n}.
    errors = every candidate the compiler rejected: dict(target, func, name, src, via, hunk, reason, at, message, preview[, cause =
    'needs-definition:name(types)', needs = [dict(name, text, src, file, line, here, here_file, was)]: the carried lines call a
    function the source variant defines with a parameter list the destination lacks - missing_defs; such a candidate is tried
    again with the definition written in (hunk '...+def(name)', found[].defs)]);
    nobase = destination CUs whose current sources do not compile (their candidates cannot be judged and are not scored).
    fresh: which functions match is asked of the current sources (states_now) instead of the functions table; semantic: candidates
    judged better / mixed are checked with lint against the baseline (risky when they move away from the original).
    lines: the line-table stage (functions whose code matches and whose line table differs; needs fresh and --from current / both);
    code_stage = False runs that stage alone. Every found / unported / errors entry says its kind ('code' | 'line'); a line-table
    entry of found carries lines = dict(before, after, cu_before, cu_after: rows of the line table that differ from the original - of
    the function, of the CU; fixed, worse: functions whose table agrees now / has more differing rows; lost; code = 'same'; src_rows:
    rows that differ in the source variant - 0 = its line table agrees) and ok = the line table of the function agrees. The counts
    of that stage are in lines of the result: dict(on, targets = {target: dict(differ = functions whose code matches and whose line
    table differs, sourced = how many of them got candidates from a variant whose line table agrees or differs in fewer rows)},
    pairs, helpers, candidates, tried, stats, na, reasons).
    deps (the stage `dependencies`; False switches it off): the macros, typedefs and prototypes a function of a pair uses that the
    source variant writes differently (dep_diffs) are told with the pair - unported[].deps = [dict(src, deps = [dict(name, kind,
    here, there, carry)], tried = {verdict: n})], skipped[].deps for a pair left out as same-text - and the macro / typedef
    definitions among them are tried as candidates (kind 'dep': hunk '...+dep(NAME)' = the fullest change of the function with
    them, 'dep(NAME)' = the definitions alone; found[].deps = the names). deps of the result = dict(on, pairs, candidates, stats)."""
    from . import audit, lint
    con = db(); sources = sources or list(core.TARGETS); only = set(funcs) if funcs else None
    AL = alias_groups(); ALIAS = {}                   # [crossport] alias: one function under several names; (S, T) -> {name in S: name in T}
    if only: only |= {n for g in AL if only & set(g) for n in g}      # (a function asked for by one of its names: by all of them)
    plan = {}                                         # (T, fnT) -> [item]; item = one change at its place in the destination: dict(c, en (edited function), fname, a, b, L, cands, H)
    nchg = 0; npair = 0; nhelp = 0; FT = {}; TI = {}; NOW = {}; TAB = {}
    LINE = set(); LF = {}; lpair = 0; lhelp = 0; ltgt = {}      # the line-table stage: its destinations (keys of plan), (bad, clean) per target, counts
    LSAME = []                                        # the line-table stage: (T, function, S) whose text and layout are the same in both variants
    SKIP = []; DST = {}; SRCN = {}                    # what got no candidate (skip_records); (T, base name) -> symbol of the functions looked at; T -> the function names its source variants have
    lines = bool(lines and fresh and frm in ('current', 'both'))
    def line_of(t):
        """(bad, clean, rows) of target t: the functions whose code matches, by their line table (_line_funcs of the current sources;
        the rows that differ come from one compile of each CU that has such a function, with the code state - cached like every result)."""
        if t not in LF:
            n = now_of(t); lb = getattr(n, 'linebad', None) or {}; cus = sorted(cu for cu, v in lb.items() if v)
            dist = {cu: r.get('linedist') for cu, (h, r) in zip(cus, search.pool([(t, cu, {}, (), '', core.base_dir(t), 'code') for cu in cus], J))} if cus else {}
            LF[t] = _line_funcs(con, t, n, dist) if core.feat(t, 'lines') else ({}, {}, {})
        return LF[t]
    def now_of(t):
        """Verdicts of the current sources of t (None with fresh=False: the functions table is used as it is)."""
        if not fresh: return None
        if t not in NOW:
            n = NOW[t] = states_now(t, J); vw = _view(con, t, n)
            if n.err: out('  ! %s: the current sources could not be compiled (%s) - the functions table of the last scan decides which functions match' % (t, n.err))
            old = [(f, st) for b, f, v, st, cu, f0 in vw if v is not None and (st in OKST) != core.is_ok(v)]
            if old: out('  %s: %d function(s) changed between match and no match since the last scan (%d match now) - the current sources decide; `recoder scan %s` refreshes the table' % (
                t, len(old), sum(1 for f, st in old if st not in OKST), t))
            ren = [(f0, f) for b, f, v, st, cu, f0 in vw if f != f0]
            sfx = lambda x: x[x.index('.'):] if '.' in x else ''
            if ren: out('  %s: %d function(s) carry another clone number than at the last scan (%s%s) - named as compiled now' % (
                t, len(ren), ', '.join('%s%s → %s' % (core.src_name(t, a), sfx(a), sfx(b)) for a, b in ren[:3]), ' …' if len(ren) > 3 else ''))
        return NOW[t]
    def table_of(t):
        """{symbol as used here: (symbol of the functions table, CU)} of target t - the table symbol is the key of the function in the DB (attempts)."""
        if t not in TAB: TAB[t] = {f: (f0, cu) for b, f, v, st, cu, f0 in _view(con, t, now_of(t))}
        return TAB[t]
    for S in sources:
        if S not in core.TARGETS: out('  ! not a search target: %s' % S); continue
        tg = [t for t in family_of(S, all_) if not to or t in to]
        if not tg: continue
        if frm == 'backups' and len(audit.snapshots(S)) < 2: continue          # no backup chain: nothing to read (and nothing to compile for)
        oks = _source_funcs(con, S, any_state, None if any_state else now_of(S)) if code_stage else {}
        chg = backup_changes(S, only, any_state, helpers, ok=oks) if (frm in ('backups', 'both') and code_stage) else []
        nchg += len(chg); si = info(S) if check else None
        # what the default mode leaves out: the functions of S that do not match there, and the changes their backup chain holds (read only - nothing is compiled for them)
        nos = not_sources(con, S, oks, now_of(S), only) if (code_stage and not any_state) else {}
        xall = backup_changes(S, set(nos), True, False, ok={b: v[0] for b, v in nos.items()}) if (nos and frm in ('backups', 'both')) else []
        xchg = collections.Counter(c['name'] for c in xall); xlast = {c['name']: c['when'] for c in xall}      # (the chain is read in time order: the last change of a name stays)
        oks0, nos0, chg0, xchg0, xlast0 = oks, nos, chg, xchg, xlast
        for T in tg:
            am = alias_map(AL, _own_rows(con, S), _own_rows(con, T)) if AL else {}
            oks, nos, chg, xchg, xlast = oks0, nos0, chg0, xchg0, xlast0
            if am:                                               # the functions of S under the names T has for them (texts read with those names)
                ALIAS[(S, T)] = am; oks = _ren_keys(oks0, am); nos = _ren_keys(nos0, am); chg = [_ren_change(c, am) for c in chg0]; xchg = _ren_keys(xchg0, am); xlast = _ren_keys(xlast0, am)
            if code_stage: SRCN.setdefault(T, set()).update(oks, nos)
            if not chg and not xchg and frm == 'backups': continue
            ft = FT[T] = FT.get(T) or search.read_src(T); ti = TI[T] = TI.get(T) or info(T, ft)
            rows = _diff_funcs(con, T, now_of(T)) if code_stage else {}
            own = _own_rows(con, T)
            sk = {}; got = set(); cur_on = frm in ('current', 'both') and code_stage
            lst = [(c, rows, False) for c in chg if c['name'] in rows] + [(c, rows, False) for c in (current_changes(S, T, only, any_state, helpers, ok=oks, bad=rows, skip=sk, ren=am) if cur_on else [])]
            if lines:                                            # the line-table stage: code matches in both, the line table differs here and agrees there
                lbad, _, nt_ = line_of(T); sbad, lok, ns_ = (_ren_keys(x, am) for x in line_of(S))
                part = {b: f for b, f in sbad.items() if b in lbad and ns_[b] < nt_[b]}          # not clean there either, but fewer rows differ: its text is tried as well
                if T not in ltgt: ltgt[T] = dict(differ=len(lbad), sourced=set())
                lsk = {}
                if lbad and (lok or part):
                    for c in current_changes(S, T, only, False, helpers, ok=dict(lok, **part), bad=lbad, layout=True, skip=lsk, ren=am):
                        if c['name'] in part: c['label'] = 'text whose line table differs in fewer rows now (%d here, %d there)%s' % (nt_[c['name']], ns_[c['name']], ' (helper)' if c.get('hname') else ''); c['src_rows'] = ns_[c['name']]
                        lst.append((c, lbad, True))
                    LSAME += [(T, lbad[b], S) for b, w in lsk.items() if w == 'same-text' and b in lbad]      # the text and its layout are those of the source, the rows are not: what differs lies outside the function (dependencies)
            for c, rws, lay in lst:                             # (rws: the destinations of the stage of this change - the functions that do not match, or those whose rows differ)
                fnT = rws.get(c['name'])
                if not fnT: continue
                en = c.get('hname') or core.src_name(T, fnT)
                if c.get('hname') and en in own and not (lay and en not in rws and en not in rows): continue        # the helper has a body of its own here: it is ported as itself - unless (line-table stage) it is no destination itself: an inline function of a header whose own code and rows agree and whose text decides the rows of the functions it is inlined into
                pos = _locate(ti, en)
                if not pos: continue
                fname, all_lines, a, b = pos; L = all_lines[a:b + 1]
                chk = (lambda N, L=L, c=c, ti=ti, si=si: precheck(L, N, c['after'], ti, si)) if check else None
                o_s = os.path.basename(core.gen_name(c['src'], c.get('file') or fname)); o_t = os.path.basename(core.gen_name(T, fname))
                dirs = dict(own={o_s, o_t}, name=(o_s, o_t), ren=(core.TARGETS[c['src']].get('mount', ''), core.TARGETS[T].get('mount', '')), path=own_path(all_lines, o_t), evidence=evidence_cfg(c['src']))
                cands, H = candidates(L, c['before'], c['after'], maxc, linenos(all_lines, T, fname)[a:b + 1], c.get('after_no'), chk, lay, dirs)
                if cands:
                    form0 = H.order[max(H.order.index(x['form']) for x in cands)]      # the form closest to the source that this change has
                    dead = {x['ks'][0] for x in cands if len(x['ks']) == 1 and (x['na'] or '').split(':')[0] in ('missing-identifier', 'missing-member')}       # hunks no combination makes applicable
                    arity = {x['ks'][0]: x['na'].split(':', 1)[1] for x in cands if len(x['ks']) == 1 and (x['na'] or '').startswith('arg-count:')}
                    plan.setdefault((T, fnT), []).append(dict(c=c, en=en, fname=fname, a=a, b=b, L=L, cands=cands, H=H, chk=chk, form0=form0, dead=dead, arity=arity))
                    if lay: LINE.add((T, fnT)); lpair += 1; lhelp += bool(c.get('hname')); ltgt[T]['sourced'].add(fnT)
                    else: npair += 1; nhelp += bool(c.get('hname')); got.add(fnT)
            if code_stage:                                       # the pairs of this source that got no candidate, with the reason
                mine = {b: f for b, f in rows.items() if not only or b in only}; xrel = {}
                xbad = {b: f for b, f in mine.items() if b in nos}
                if xbad and cur_on: current_changes(S, T, None, True, False, ok={b: nos[b][0] for b in xbad}, bad=xbad, skip=xrel, ren=am)
                has = {c['name'] for c in chg if c['name'] in rows} | ({b for b in mine if b in oks and b not in sk} if cur_on else set())
                SKIP += skip_records(S, T, mine, oks, nos, got, has, sk, frm, xchg, set(xbad) - set(xrel) if cur_on else (), xrel, xlast=xlast)
                DST.update(((T, b), f) for b, f in mine.items())
    SKIP += [dict(target=T, func=f, name=core.src_name(T, f), src=None, reason='no-source') for (T, b), f in DST.items() if b not in SRCN[T]]
    if limit: plan = dict(list(plan.items())[:limit])
    for items in plan.values():                       # a call with the argument count of the source variant: applicable only together with a change of the called function itself (a helper edited for the same destination function)
        ens = {it['en'] for it in items}
        for it in items: it['dead'] |= {h for h, callee in it['arity'].items() if callee not in ens}
    ctxs = {}
    for (T, fnT) in plan: ctxs[(T, fnT)] = (core.base_dir(T), FT[T], table_of(T)[fnT][1])
    # what the functions depend on outside their own text: the macros, typedefs and prototypes they use that the source variant
    # writes differently (dep_diffs). A hunk of the function does not carry them; they are told with the pair and tried as
    # candidates of their own further down (the stage `dependencies`). A pair left out as same-text - the function does not match
    # here, matches there, and reads the same - is looked at too: there the difference can only come from outside the text.
    DEFS = {}; DEPS = {}; DEPONLY = []; LDEPS = []
    def defs_of_t(t):
        if t not in DEFS:
            if t not in FT: FT[t] = search.read_src(t)
            DEFS[t] = file_defs(FT[t])
        return DEFS[t]
    if deps:
        for (T, fnT), items in plan.items():
            for it in items:
                try: d = dep_diffs([it['L']], [it['c']['after']], defs_of_t(T), defs_of_t(it['c']['src']))
                except Exception: d = []
                it['deps'] = d
                if d: DEPS.setdefault((T, fnT), {}).setdefault(it['c']['src'], [])[:] = d + [x for x in DEPS.get((T, fnT), {}).get(it['c']['src'], []) if x['name'] not in {y['name'] for y in d}]
        for rec in SKIP:
            if rec.get('reason') != 'same-text' or not rec.get('src'): continue
            T, fnT, S = rec['target'], rec['func'], rec['src']
            try:
                am = ALIAS.get((S, T)) or {}; back = {v: k for k, v in am.items()}
                pt = _locate(TI[T], rec['name']); ps = _locate(info(S), back.get(rec['name'], rec['name']))
                d = dep_diffs([pt[1][pt[2]:pt[3] + 1]], [alias_lines(ps[1][ps[2]:ps[3] + 1], am)], defs_of_t(T), defs_of_t(S)) if (pt and ps) else []
            except Exception: d = []
            if not d: continue
            rec['deps'] = [{k: x[k] for k in ('name', 'kind', 'here', 'there', 'carry')} for x in d]
            if any(x['carry'] for x in d) and (not limit or len(DEPONLY) < limit):
                DEPONLY.append((T, fnT, S, d))
                if (T, fnT) not in ctxs: ctxs[(T, fnT)] = (core.base_dir(T), FT[T], table_of(T)[fnT][1])
        for T, fnT, S in LSAME:                           # the line-table stage: a function whose code matches, whose rows differ and whose text stands as in the source - a definition it depends on (the type of a parameter of an inline function it calls) decides the rows
            if (T, fnT) in plan and (T, fnT) not in LINE: continue
            try:
                am = ALIAS.get((S, T)) or {}; back = {v: k for k, v in am.items()}; nm_ = core.src_name(T, fnT)
                pt = _locate(TI[T], nm_); ps = _locate(info(S), back.get(nm_, nm_))
                d = dep_diffs([pt[1][pt[2]:pt[3] + 1]], [alias_lines(ps[1][ps[2]:ps[3] + 1], am)], defs_of_t(T), defs_of_t(S)) if (pt and ps) else []
            except Exception: d = []
            if not d: continue
            LDEPS.append(dict(target=T, func=fnT, name=core.src_name(T, fnT), src=S, deps=[{k: x[k] for k in ('name', 'kind', 'here', 'there', 'carry')} for x in d]))
            if any(x['carry'] for x in d) and (not limit or len(DEPONLY) < limit):
                DEPONLY.append((T, fnT, S, d)); LINE.add((T, fnT))
                if (T, fnT) not in ctxs: ctxs[(T, fnT)] = (core.base_dir(T), FT[T], table_of(T)[fnT][1])
    def text_of(T, fnT, state):
        """{file: text} of the destination with the edits of a state {edited function: (item, new lines)} written in (bottom up per file)."""
        F = dict(ctxs[(T, fnT)][1]); byf = {}
        for en, (it, N) in state.items(): byf.setdefault(it['fname'], []).append((it['a'], it['b'], N))
        for f, eds in byf.items():
            Ls = F[f].split('\n')
            for a, b, N in sorted(eds, key=lambda e: -e[0]): Ls[a:b + 1] = N
            F[f] = '\n'.join(Ls)
        return F
    def name_of(T, fnT, parts):
        """Label of a candidate: [(item, hunk numbers, form)] -> 'h1.keep' for the function itself, 'helper/all9.pin' for a helper, joined with +."""
        own = core.src_name(T, fnT)
        return '+'.join(('%s.%s' % (it['H'].label(ks), form)) if (it['en'] == own and len(parts) == 1) else '%s/%s.%s' % (it['en'], it['H'].label(ks), form) for it, ks, form in parts)

    seen = set(); E = []; stats = collections.Counter(); nar = collections.Counter(); err = collections.Counter(); whyno = {}; tally = {}; errs = []; lost = collections.Counter()
    lstats = collections.Counter(); lnar = collections.Counter(); lerr = collections.Counter(); lerrs = []          # the same counts of the line-table stage
    def submit(T, fnT, parts, kind, pv=None):
        """Queue one candidate (parts = [(item, hunk numbers, form)]) -> its record dict, or None when it is the same text as an earlier one."""
        base, ft, cu = ctxs[(T, fnT)]; state = {}; why = None
        kept = []
        for it, ks, form in parts:
            N = it['H'].build(ks, form)
            if N is None or N == it['L']: return None
            N, kp = keep_locals(it['L'], N, it['chk']); kept += kp
            state[it['en']] = (it, N)
        for it, N in list(state.values()):
            w = it['chk'](N) if it['chk'] else None
            if w and w.startswith('arg-count:') and w.split(':', 1)[1] in state: w = None      # the called function is edited in the same candidate: its declaration here is not the one the check read - the compiler decides
            why = why or w
        F = text_of(T, fnT, state); byf = {}
        for it, N in state.values(): byf.setdefault(it['fname'], []).append((it['a'], it['b'], len(N)))
        for f, eds in byf.items():                           # the lines of the edited functions as they stand in the new text: a `#line` in front of a pin there returns to the generated line
            sh = 0; spans = []
            for a, b, n in sorted(eds): spans.append((a + sh, a + sh + n - 1)); sh += n - (b - a + 1)
            F[f], w = resync(T, f, F[f], spans); why = why or w
        mods = search.diff_files(ft, F)
        if not mods: return None
        why = why or pins_fail(T, mods)
        h = search.jhash(T, cu, mods, fnT)
        if (T, fnT, h) in seen: return None
        seen.add((T, fnT, h)); c0 = parts[0][0]['c']
        e = dict(T=T, fnT=fnT, parts=parts, lab=name_of(T, fnT, parts) + ('+keep(%s)' % ','.join(dict.fromkeys(kept)) if kept else ''), kind=kind, F=F, mods=mods, h=h, na=why, c=c0, line=(T, fnT) in LINE, kept=kept,
                 pv=pv or ' ; '.join(it['H'].preview(ks) for it, ks, form in parts)[:300], via='+'.join(dict.fromkeys(it['c']['via'] for it, ks, form in parts)))
        E.append(e); return e
    def needs_of(e):
        """The definitions of the source variant that the lines candidate e carries need and the destination lacks (missing_defs)."""
        try:
            src = e['c']['src']; ft = ctxs[(e['T'], e['fnT'])][1]
            if src not in FT: FT[src] = search.read_src(src)
            add = []; rem = []
            for f, new in e['mods'].items():
                for l in list(difflib.unified_diff(ft.get(f, '').split('\n'), new.split('\n'), lineterm='', n=0))[2:]:
                    if l.startswith('+'): add.append(l[1:])
                    elif l.startswith('-'): rem.append(l[1:])
            return missing_defs(add, rem, FT[src], e['F'])
        except Exception: return []
    LB = {}                                           # (T, cu) -> semantic state of the baseline (lint.state), taken when the first candidate of that CU improves
    def moved(es):
        """Semantic check of the candidates judged better / mixed: compiled once more with the lint facts taken (a cache key of its own)
        and compared with the baseline. A candidate after which a function that does not match gains lint A/B items or loses a constant
        argument it shared with the original becomes risky; e['sem'] = [[function, [[category, side, item], ...]], ...]."""
        es = [e for e in es if e.get('cls') in ('better', 'mixed') and not e['line']]      # (a line-table candidate leaves the code as it is: nothing to compare)
        if not es or not semantic: return
        cuof = lambda e: ctxs[(e['T'], e['fnT'])][2]
        need = sorted({(e['T'], cuof(e)) for e in es} - set(LB))
        for k, (h, r) in zip(need, search.pool([(T, cu, {}, (), '', core.base_dir(T), 'lint') for T, cu in need], J)): LB[k] = r.get('lint')
        res = search.pool([(e['T'], cuof(e), e['mods'], (e['fnT'],), '', ctxs[(e['T'], e['fnT'])][0], 'lint') for e in es], J)
        for e, (h, r) in zip(es, res):
            b = LB.get((e['T'], cuof(e))); a = r.get('lint')
            if b is None or a is None: continue             # no semantic state (lint failed): the verdict stays as judged
            w = lint.moved_away(b, a)
            if w: e['cls'] = 'risky'; e['sem'] = [[fn, [list(k) for k in ks]] for fn, ks in w]
    def score(batch):
        """Compile and judge the queued candidates of a batch (the ones that are not applicable are only counted)."""
        todo = [e for e in batch if e and not e['na']]
        res = search.pool([(e['T'], ctxs[(e['T'], e['fnT'])][2], e['mods'], (e['fnT'],), '', ctxs[(e['T'], e['fnT'])][0]) + (('code',) if e['line'] else ()) for e in todo], J)
        for e, (h, r) in zip(todo, res): e['r'] = r
        judged = []
        for e in batch:
            if not e: continue
            T, fnT = e['T'], e['fnT']; base, ft, cu = ctxs[(T, fnT)]; b = (BL if e['line'] else B)[(T, cu)]; st_, nar_ = (lstats, lnar) if e['line'] else (stats, nar)
            if e['na']:
                e['cls'] = 'na'; st_['na'] += 1; nar_[e['na']] += 1; whyno.setdefault((T, fnT), collections.Counter())[e['na']] += 1; tally.setdefault((T, fnT), collections.Counter())['na'] += 1
                continue                                     # never compiled: not an attempt (the attempts table counts tries)
            if 'error' in b: e['cls'] = None; lost[(T, cu)] += 1; continue          # the CU does not compile as it is: nothing to judge against (reported once per CU below)
            r = e['r']
            if e['line']:                                    # judged by the code state and the rows of the line tables (search.line_judge)
                cls, li = search.line_judge(b, r, fnT)
                e.update(cls=cls, dr=search.key(r, fnT)[1] if li else None, nm=[], tc=[], li=li, key=search.line_key(r, li) if li else None); judged.append(e); continue
            cls, dr, nm, tc_ = search.judge(T, ft, e['F'], b, r, fnT)
            e.update(cls=cls, dr=dr, nm=nm, tc=tc_, key=search.key(r, fnT)[0] if 'error' not in r else None); judged.append(e)
        moved(judged)
        for e in judged:
            T, fnT = e['T'], e['fnT']; base, ft, cu = ctxs[(T, fnT)]; b = (BL if e['line'] else B)[(T, cu)]; r = e['r']; cls = e['cls']
            pat = 'crossport%s:%s:%s:%s' % ('-line' if e['line'] else '', e['c']['src'], e['via'], e['lab'])
            (lstats if e['line'] else stats)[cls] += 1; tally.setdefault((T, fnT), collections.Counter())[cls] += 1
            if cls == 'error':
                er_ = lerrs if e['line'] else errs
                er_.append(err_record(r['error'], target=T, func=fnT, name=core.src_name(T, fnT), src=e['c']['src'], via=e['via'], hunk=e['lab'], preview=e['pv'][:160], kind='line' if e['line'] else 'code'))
                k = er_[-1]['reason']; (lerr if e['line'] else err)[k] += 1; whyno.setdefault((T, fnT), collections.Counter())[k] += 1
                nd = needs_of(e)                                 # a function the carried lines call that the source variant defines otherwise: the definition was not carried
                if nd:
                    e['needs'] = nd; er_[-1]['cause'] = 'needs-definition:' + ', '.join(n['text'] for n in nd)
                    er_[-1]['needs'] = [dict(name=n['name'], text=n['text'], src=e['c']['src'], file=n['file'], line=n['line'], here=n['here'], here_file=n['here_file'], was=n['was']) for n in nd]
                    whyno[(T, fnT)]['needs-definition:' + nd[0]['text']] += 1
            key = table_of(T)[fnT][0]                        # recorded under the symbol of the functions table (what `fn` and the other commands look up)
            if save and not con.execute('select 1 from attempts where target=? and func=? and pattern=? and src_hash=?', (T, key, pat, e['h'])).fetchone():
                search.record(T, key, pat, e['h'], b, r, cls, e['dr'], e['nm'], e['tc'], json.dumps(dict(worse=e['sem']), ensure_ascii=False) if e.get('sem') else None)
        if save: con.commit()

    first = []
    for (T, fnT), items in plan.items():
        for it in items:
            for c in it['cands']: first.append(submit(T, fnT, [(it, c['ks'], c['form'])], 'hunk', c['pv']))
    cfirst = [e for e in first if e and not e['line']]; lfirst = [e for e in first if e and e['line']]
    njob = sum(1 for e in cfirst if not e['na'])
    if code_stage: out('crossport: %d sources, %d backup changes, %d portable (destination function, change) pairs (%d of helpers), %d candidates: %d scored (%d parallel jobs), %d not applicable' % (
        len(sources), nchg, npair, nhelp, len(cfirst), njob, J, sum(1 for e in cfirst if e['na'])))
    for l in skip_lines(SKIP): out(l)
    sd = [x for x in SKIP if x.get('deps')]
    if sd:
        out('  same-text: %d (function, source) pair(s) read the same in both variants and depend on definitions the two write differently (macros, typedefs, prototypes) - %d with a macro / typedef that is tried below with the definition of the source (dependencies):' % (len(sd), len(DEPONLY)))
        for x in sd[:SKIP_SHOWN]: out('      %-16s %-30s ← %-16s %s' % (x['target'], x['name'][:30], x['src'], '; '.join('%s %s (here %s, there %s)' % (d['kind'], d['name'], d['here'], d['there']) for d in x['deps'][:3]) + (' ...' if len(x['deps']) > 3 else '')))
        if len(sd) > SKIP_SHOWN: out('      … %d more (skipped[].deps of --json)' % (len(sd) - SKIP_SHOWN))
    if LDEPS:
        out('  line tables, same text: %d (function, source) pair(s) whose code matches, whose rows differ and whose text stands as in the source - they depend on definitions the two variants write differently (a macro, a typedef, a prototype, the head of a function they call); those a candidate can take are tried below (dependencies):' % len(LDEPS))
        for x in LDEPS[:SKIP_SHOWN]: out('      %-16s %-30s ← %-16s %s' % (x['target'], x['name'][:30], x['src'], '; '.join('%s %s (here %s, there %s)' % (d['kind'], d['name'], d['here'], d['there']) for d in x['deps'][:3]) + (' ...' if len(x['deps']) > 3 else '')))
        if len(LDEPS) > SKIP_SHOWN: out('      … %d more (lines.same_text of --json)' % (len(LDEPS) - SKIP_SHOWN))
    for t, v in ltgt.items(): v['sourced'] = len(v['sourced'])
    if lines and (LINE or not code_stage):
        out('line tables: %d function(s) whose code matches and whose line table differs - or the call lines of their inlined calls in the debug information - (%s), %d with a source whose line table agrees or differs less - %d (function, source) pairs (%d of helpers), %d candidates: %d scored, %d not applicable' % (
            sum(v['differ'] for v in ltgt.values()), ', '.join('%s %d' % (t, v['differ']) for t, v in sorted(ltgt.items()) if v['differ']) or 'none', len(LINE), lpair, lhelp,
            len(lfirst), sum(1 for e in lfirst if not e['na']), sum(1 for e in lfirst if e['na'])))
    # baseline: per (target, CU) all wanted functions of that CU (the two stages apart: a line-table candidate is judged against a baseline that carries the code state)
    B = {}; BL = {}
    for line, dst in ((False, B), (True, BL)):
        bkeys = sorted({(T, v[2]) for (T, f), v in ctxs.items() if ((T, f) in LINE) == line})
        bj = [(T, cu, {}, tuple(sorted(f for (T2, f), v in ctxs.items() if T2 == T and v[2] == cu and ((T2, f) in LINE) == line)), '', core.base_dir(T)) + (('code',) if line else ()) for T, cu in bkeys]
        for (T, cu), (h, r) in zip(bkeys, search.pool(bj, J)): dst[(T, cu)] = r
    for (T, cu), r in sorted({**BL, **B}.items()):
        if 'error' in r: out('  ! %s %s: the current sources of this CU do not compile (%s - %s): its candidates are not scored' % (T, cu, err_reason(r['error']), err_where(r['error'])))
    score(first)
    # line-table stage: the hunks that are harmless alone (the code stays, rows get fewer - or nothing moves), all of them together
    batch = []
    for k in sorted(LINE & set(plan)):
        for it in plan[k]:
            cl = {}
            for e in E:
                if (e['T'], e['fnT']) == k and len(e['parts']) == 1 and e['parts'][0][0] is it and len(e['parts'][0][1]) == 1 and e.get('cls'): cl.setdefault(e['parts'][0][1][0], set()).add(e['cls'])
            sets = [sorted(h for h, c in cl.items() if 'better' in c), sorted(h for h, c in cl.items() if c & {'better', 'mixed'}), sorted(h for h, c in cl.items() if c & {'better', 'mixed', 'same'})]
            for i, ks in enumerate(sets):
                if len(ks) > 1 and ks not in sets[:i] and any(c & {'better', 'mixed'} for h, c in cl.items() if h in ks): batch.append(submit(k[0], k[1], [(it, tuple(ks), it['form0'])], 'union'))
    n_union = sum(1 for e in batch if e); score(batch)
    # combination: the best candidates of the function and of its helpers together, then one more hunk at a time while it gets better
    good = lambda e: e and e.get('cls') in ('better', 'mixed', 'risky')
    def best_of(es):
        es = [e for e in es if good(e) and not e.get('sem')]         # (what moves away from the original is reported, not built upon)
        return max(es, key=lambda e: (e['key'], -sum(len(ks) for it, ks, form in e['parts']))) if es else None
    def done(e):
        k, v = verdict_in(e['r'], e['fnT'], (BL if e['line'] else B)[(e['T'], ctxs[(e['T'], e['fnT'])][2])])
        return bool(k is not None and core.is_ok(v) and k not in e['r'].get('linebad', ()) and not (e['line'] and (e['r'].get('scopes') or {}).get(k)))
    ncomb = n_union
    if depth:
        batch = []
        for k, items in plan.items():
            per = {}                                             # edited function -> its best candidate alone
            for e in E:
                if (e['T'], e['fnT']) == k and good(e) and not e.get('sem') and len(e['parts']) == 1:
                    en = e['parts'][0][0]['en']
                    if en not in per or e['key'] > per[en]['key']: per[en] = e
            if len(per) > 1: batch.append(submit(k[0], k[1], [per[en]['parts'][0] for en in sorted(per)], 'bundle'))
        ncomb += sum(1 for e in batch if e); score(batch)
        active = set(plan)
        for step in range(depth):
            grow = {}; start = {}
            for k in sorted(active):
                c0 = best_of(e for e in E if (e['T'], e['fnT']) == k)
                if not c0 or done(c0): continue                   # nothing to grow from, or code and line table already agree
                have = {it['en']: (it, set(ks), form) for it, ks, form in c0['parts']}; es = []
                for it in plan[k]:
                    if it['en'] in have and have[it['en']][0] is not it: continue           # another change of a function that is already edited
                    for h in range(len(it['H'].placed)):
                        if h in it['dead'] or (it['en'] in have and h in have[it['en']][1]): continue
                        parts = [(i2, tuple(sorted(ks | {h})) if i2 is it else tuple(sorted(ks)), f2) for i2, ks, f2 in have.values()]
                        if it['en'] not in have: parts.append((it, (h,), it['form0']))
                        es.append(submit(k[0], k[1], sorted(parts, key=lambda p: p[0]['en']), 'grow'))
                        if es[-1]: es[-1]['atom'] = (it, h)
                        if sum(1 for e in es if e) >= maxc: break
                grow[k] = [e for e in es if e]; start[k] = c0
            batch = [e for es in grow.values() for e in es]
            if not batch: break
            ncomb += len(batch); score(batch)
            batch = []
            for k, es in grow.items():                              # hunks that change nothing on their own (line breaks, declarations): all of them together
                same = [e['atom'] for e in es if (e.get('key') or ())[:4] == start[k]['key'][:4]]     # (the code-level part of the rank: line rows may move with a line break)
                if len(same) < 2: continue
                have = {it['en']: (it, set(ks), form) for it, ks, form in start[k]['parts']}
                for it, h in same:
                    if it['en'] not in have: have[it['en']] = (it, set(), it['form0'])
                    if have[it['en']][0] is it: have[it['en']][1].add(h)
                e = submit(k[0], k[1], sorted(((i2, tuple(sorted(ks)), f2) for i2, ks, f2 in have.values()), key=lambda p: p[0]['en']), 'grow')
                if e: batch.append(e); es.append(e)
            ncomb += len(batch); score(batch)
            active = {k for k, es in grow.items() if best_of(es) and best_of(es)['key'] > start[k]['key']}
    if ncomb: out('combination: %d more candidates (bundles of the function with its helpers, hunks added while the result improves%s)' % (ncomb, ', line-table hunks that are harmless alone together' if n_union else ''))

    # the heads: a function head is never carried (it may differ between variants for good reasons) - where the two differ that is said, and
    # where they differ in an integer return type alone, the fullest candidate of that source is tried once more with the return type of
    # the source (the definition and its prototypes, as `recoder variants --types` writes them): `int f()` here and `unsigned int f()` there
    heads = {}
    for (T, fnT), items in plan.items():
        for it in items:
            if it['c'].get('hname') or (T, fnT) in LINE: continue
            hd, hs = head_of(it['L']), head_of(it['c']['after'])
            if hd and hs and hd != hs and not any(x['src'] == it['c']['src'] for x in heads.get((T, fnT), ())): heads.setdefault((T, fnT), []).append(dict(src=it['c']['src'], here=hd, there=hs))
    hb = []
    for (T, fnT), hs in heads.items():
        own = core.src_name(T, fnT)
        for x in hs:
            es = [e for e in E if (e['T'], e['fnT']) == (T, fnT) and not e['line'] and not e['na'] and e.get('cls') not in (None, 'error', 'risky') and e['c']['src'] == x['src'] and len(e['parts']) == 1 and e['parts'][0][0]['en'] == own]
            if not es: continue
            e = max(es, key=lambda e: (len(e['parts'][0][1]), FORMS.index(e['parts'][0][2]) if e['parts'][0][2] in FORMS else 0))       # the whole change, in the form closest to the source
            if x['src'] not in FT: FT[x['src']] = search.read_src(x['src'])
            F2, what = head_return(T, own, e['F'], x['here'], x['there'], x['src'], FT[x['src']])
            if F2 is None: continue
            mods = search.diff_files(ctxs[(T, fnT)][1], F2); h = search.jhash(T, ctxs[(T, fnT)][2], mods, fnT)
            if (T, fnT, h) in seen or pins_fail(T, mods): continue
            seen.add((T, fnT, h)); x['tried'] = what
            e2 = dict(e, F=F2, mods=mods, h=h, lab=e['lab'] + '+head(%s)' % what, kind='head', pv=(e['pv'] + ' ; head: %s' % what)[:300]); e2.pop('r', None); e2.pop('cls', None); e2.pop('sem', None)
            E.append(e2); hb.append((e2, x))
    if hb:
        score([e for e, x in hb])
        for e, x in hb: x['tried'] += ' - %s' % (e.get('cls') or 'not judged')
        out('heads: %d candidate(s) with the return type of the source variant in the head and its prototypes (%s)' % (len(hb), ' '.join('%s=%d' % kv for kv in sorted(collections.Counter(e.get('cls') or '-' for e, x in hb).items()))))

    # definitions: a candidate the compiler rejected because the lines it carries call a function the source variant defines with
    # another parameter list (needs_of) is tried once more with that definition written in front of the one that is here (with_defs) -
    # in a C++ unit, where the two stand side by side as overloads. The definition is on the line of the head that is there: the
    # candidate says whether the change works with it; where the definition belongs (its own lines) is left to the reader.
    db_ = []; ndef = collections.Counter()
    for e in list(E):
        if not e.get('needs') or e.get('cls') != 'error': continue
        T, fnT = e['T'], e['fnT']; cu = ctxs[(T, fnT)][2]
        if not str(core.TARGETS[T]['cus'].get(cu, '')).endswith(CXX_EXT) or ndef[(T, fnT)] >= maxc: continue
        F2, what = with_defs(e['F'], e['needs'])
        if F2 is None: continue
        mods = search.diff_files(ctxs[(T, fnT)][1], F2); h = search.jhash(T, cu, mods, fnT)
        if (T, fnT, h) in seen or pins_fail(T, mods): continue
        seen.add((T, fnT, h)); ndef[(T, fnT)] += 1
        e2 = dict(e, F=F2, mods=mods, h=h, lab=e['lab'] + '+def(%s)' % ','.join(n['name'] for n in e['needs']), kind='def', pv=(e['pv'] + ' ; + definition: %s' % ', '.join(what))[:300], defs=what)
        for k_ in ('r', 'cls', 'sem', 'needs'): e2.pop(k_, None)
        E.append(e2); db_.append(e2)
    if db_:
        score(db_)
        out('definitions: %d candidate(s) the compiler rejected for a call of a function the source variant defines otherwise, tried again with that definition next to the one here (%s)' % (
            len(db_), ' '.join('%s=%d' % kv for kv in sorted(collections.Counter(e.get('cls') or '-' for e in db_).items()))))

    # dependencies: the definitions a function depends on that the source variant writes differently (DEPS: a macro, a typedef)
    # are no part of its text, so no hunk carries them - a candidate that needs the macro of the source is judged `code` or
    # `worse` without it, and a function whose text is the same in both variants gets no candidate at all. Each such pair is
    # tried once more: the fullest candidate of that source with the definitions of the source written over the ones here
    # (with_deps: on the line of the definition, no line of the header moves), and the definitions alone. A definition in a
    # header reaches every function that uses it: the candidate is scored on the CU of the function like every other one, and
    # `apply-patch` builds the whole target before it writes anything.
    dq = []; ndep = collections.Counter()
    def dep_submit(T, fnT, S, ds, e=None):
        cu = ctxs[(T, fnT)][2]; carry = [d for d in ds if d['carry']]
        for sub in ([carry] + ([[d] for d in carry[:3]] if len(carry) > 1 else [])):
            if ndep[(T, fnT)] >= max(2, maxc // 4): return
            F2, what = with_deps(e['F'] if e else ctxs[(T, fnT)][1], sub)
            if F2 is None: continue
            mods = search.diff_files(ctxs[(T, fnT)][1], F2); h = search.jhash(T, cu, mods, fnT)
            if not mods or (T, fnT, h) in seen: continue
            seen.add((T, fnT, h)); ndep[(T, fnT)] += 1; pv = 'definitions of %s: %s' % (S, '; '.join('%s %s' % (d['kind'], d['name']) for d in sub))
            if e is not None:
                e2 = dict(e, F=F2, mods=mods, h=h, lab=e['lab'] + '+dep(%s)' % ','.join(what), kind='dep', pv=(e['pv'] + ' ; + ' + pv)[:300], deps=what, na=pins_fail(T, mods))
                for k_ in ('r', 'cls', 'sem', 'needs', 'li', 'key', 'dr', 'nm', 'tc', 'atom'): e2.pop(k_, None)
            else:
                e2 = dict(T=T, fnT=fnT, parts=[], lab='dep(%s)' % ','.join(what), kind='dep', F=F2, mods=mods, h=h, na=pins_fail(T, mods), line=(T, fnT) in LINE, kept=[], pv=pv[:300], via='current', deps=what,
                          c=dict(src=S, when='now', via='current', label='definitions of the source variant (the text of the function is not changed)'))
            E.append(e2); dq.append(e2)
    for (T, fnT), bysrc in DEPS.items():
        own = core.src_name(T, fnT)
        for S, ds in bysrc.items():
            if not any(d['carry'] for d in ds): continue
            es = [e for e in E if (e['T'], e['fnT']) == (T, fnT) and e['c']['src'] == S and not e['na'] and e.get('cls') is not None and e.get('kind') != 'dep' and len(e['parts']) == 1 and e['parts'][0][0]['en'] == own]
            if es:
                e = max(es, key=lambda e: (len(e['parts'][0][1]), e['parts'][0][0]['H'].order.index(e['parts'][0][2]) if e['parts'][0][2] in e['parts'][0][0]['H'].order else 0))      # the whole change, in the form closest to the source
                dep_submit(T, fnT, S, ds, e)
            if (BL if (T, fnT) in LINE else B).get((T, ctxs[(T, fnT)][2])) is not None: dep_submit(T, fnT, S, ds)
    for T, fnT, S, ds in DEPONLY:
        if (BL if (T, fnT) in LINE else B).get((T, ctxs[(T, fnT)][2])) is not None: dep_submit(T, fnT, S, ds)
    DEPTRY = {}
    if dq:
        score(dq)
        for e in dq: DEPTRY.setdefault((e['T'], e['fnT'], e['c']['src']), collections.Counter())[e.get('cls') or '-'] += 1
        out('dependencies: %d candidate(s) with the definitions of the source variant that the function depends on and this variant writes differently - a macro, a typedef, a prototype, the head of a function it calls (parameter and return types); with the fullest change of the function and alone (%s)' % (
            len(dq), ' '.join('%s=%d' % kv for kv in sorted(collections.Counter(e.get('cls') or '-' for e in dq).items()))))
    for x in LDEPS:                                       # the same-text pairs of the line-table stage: what their dependency candidates came to
        x['tried'] = dict(DEPTRY.get((x['target'], x['func'], x['src']), {}))
        if x['tried']: out('      %-16s %-30s ← %-16s with the definitions of the source (%s): %s' % (x['target'], x['name'][:30], x['src'], ', '.join(dict.fromkeys(d['name'] for d in x['deps'] if d['carry'])), ' '.join('%s=%d' % kv for kv in sorted(x['tried'].items()))))

    found = []
    for e in E:
        if not good(e): continue
        T, fnT = e['T'], e['fnT']; base, ft, cu = ctxs[(T, fnT)]; b = (BL if e['line'] else B)[(T, cu)]; r = e['r']; c = e['c']; st = verdict_in(r, fnT, b)[1]
        rd = search.rows_delta(b, r)                             # line rows against the baseline, also of functions that do not match (`line` counts matching functions only)
        found.append(dict(target=T, func=fnT, name=core.src_name(T, fnT), cu=cu, src=c['src'], via=e['via'], when=c['when'], label=c['label'], hunk=e['lab'], preview=e['pv'],
                          judge=e['cls'], ok=core.is_ok(st), cu_before=b['match'], cu_after=r['match'], diff_before=search.key(b, fnT)[1], diff_after=e['dr'],
                          num_d=r['numgap'] - b['numgap'], line_d=r['line'] - b['line'], newmatch=[core.src_name(T, k) for k in e['nm']], helpers=sorted({it['en'] for it, ks, form in e['parts'] if it['c'].get('hname')}),
                          rows=dict(lost=rd['lost'], back=rd['back'], new=rd['new'], gone=rd['gone'], known='rows' in r and 'rows' in b and core.feat(T, 'lines'),
                                    funcs={core.base_name(f): d for f, d in rd['funcs'].items()}), rows_lost=search.rows_text(rd),
                          semantic=e.get('sem') or [], _mods=e['mods'], _key=e['key'], hash=e['h'], kind='line' if e['line'] else 'code', defs=e.get('defs') or [], deps=e.get('deps') or []))
        if e['line']:                                            # the line table of the function agrees = ok; the rows that differ, before and after
            li = e['li']; found[-1].update(ok=li['after'] == 0 and not (li.get('fcalls') or [0, 0])[1], lines=dict(before=li['before'], after=li['after'], cu_before=li['cu_before'], cu_after=li['cu_after'], lost=li['lost'], code='same', src_rows=c.get('src_rows', 0),
                                                                          fixed=[core.base_name(f) for f in li['fixed']], worse=[core.base_name(f) for f in li['worse']],
                                                                          calls=li.get('calls'), fcalls=li.get('fcalls'), calls_worse=[core.base_name(f) for f in li.get('calls_worse') or ()]))
    found.sort(key=lambda x: (x['kind'] == 'line', x['judge'] != 'better', bool(x['semantic']), not x['ok'], x['target'], x['name'], tuple(-v for v in x['_key'])))
    # for the same (target, function) the best one gets the command, the others are counted as 'more'
    best = {}
    for x in found:
        k = (x['target'], x['func'])
        if k not in best: best[k] = x; x['others'] = 0
        else: best[k]['others'] += 1
    res = []
    for (T, fnT), x in best.items():
        d = '%s/crossport/%s/%s_%s' % (core.C.stage_dir, T, re.sub(r'\W+', '_', x['name'])[:50], x['hash'][:8]); os.makedirs(d, exist_ok=True)       # the name carries the hash of the content: a second run writes the same files
        for f, s in x['_mods'].items(): open(d + '/' + f, 'w').write(s)
        x['dir'] = d; x['diff'] = d + '/crossport.patch'; x['files'] = sorted(x['_mods']); open(x['diff'], 'w').write(udiff(x['_mods'], ctxs[(T, fnT)][1]))
        # the directory holds each changed file whole, as the sources are now plus this one candidate: applied after another candidate of the same file it would
        # take that one back. A line-table candidate is therefore handed over as the diff (several per file are the rule there); --apply uses the diff for both kinds
        x['patch'] = x['diff'] if x['kind'] == 'line' else d
        x['cmd'] = 'recoder apply-patch %s %s %s --note crossport%s:%s' % (T, x['patch'], x['name'], '-line' if x['kind'] == 'line' else '', x['src'])
        res.append(x)
    for x in found: x.pop('_mods', None); x.pop('_key', None)
    if code_stage: out('result: %s' % (' '.join('%s=%d' % kv for kv in sorted(stats.items())) or 'no candidates'))
    if nar: out('  not applicable %d (not compiled): %s' % (sum(nar.values()), _reasons(nar)))
    for l in error_lines(errs): out(l)                         # by reason, with one example each: where the compiler stopped and which candidate it was
    def line_block():
        """The head lines of the line-table stage (once, in front of its first entry)."""
        out('line tables: %s' % (' '.join('%s=%d' % kv for kv in sorted(lstats.items())) or 'no candidates'))
        if lstats.get('code'): out('  code = the candidate changes the code of a function (not a line-table candidate: a line of the source variant that this variant compiles differently)')
        if lnar: out('  not applicable %d (not compiled): %s' % (sum(lnar.values()), _reasons(lnar)))
        for l in error_lines(lerrs): out(l)
    lhead = not (lines and (LINE or not code_stage))
    shared = collections.Counter((x['target'], f) for x in res if x['kind'] == 'code' for f in x['files'])
    for (T, f), n in sorted(shared.items()):
        if n > 1: out('  ! %s %s: %d candidates edit this file - each directory below holds the whole file with one of them (applied one after the other the later takes the earlier back): apply one and run crossport again, or give apply-patch the diff next to it (crossport.patch; --apply does)' % (T, f, n))
    for x in res:
        rw = x['rows']
        if x['kind'] == 'line':
            if not lhead: line_block(); lhead = True
            ln = x['lines']
            out('  %-16s %-30s ← %-16s [%s %s] %s  rows %d→%d (CU %d→%d) line %+d code same %s%s' % (
                x['target'], x['name'][:30], x['src'], x['via'], x['hunk'], 'line-match' if x['ok'] else 'line-better', ln['before'], ln['after'], ln['cu_before'], ln['cu_after'], x['line_d'],
                x['judge'], ' (+%d more candidates)' % x['others'] if x['others'] else ''))
            out('      change: %s' % x['preview'][:200]); out('      from: %s %s' % (x['when'], x['label']))
            if x.get('defs'): out('      ! with a definition of %s the destination did not have: %s - written on the line of the definition that is there; give it the lines it has in %s (the declaration line shows in the debug scopes)' % (x['src'], ', '.join(x['defs']), x['src']))
            if x.get('deps'): out(DEP_NOTE % (x['src'], ', '.join(x['deps']), ', '.join(f for f in x['files'])))
            if len(ln['fixed']) > (1 if x['ok'] else 0): out('      line tables that agree now: %s' % ', '.join(ln['fixed'][:8]))
            if ln['worse']: out('      ! more rows differ in: %s' % ', '.join(ln['worse'][:8]))
            if ln.get('calls') and ln['calls'][0] != ln['calls'][1]: out('      debug scopes (inlined call sites, lexical blocks: entries that differ from the original): %d→%d in the function, %d→%d over the CU' % tuple((ln.get('fcalls') or [0, 0]) + ln['calls']))
            if ln.get('calls_worse'): out('      ! debug scopes farther from the original in: %s' % ', '.join(ln['calls_worse'][:8]))
            if rw['lost']: out('      ! line rows of the original lost: %s  (%d lost, %d regained)' % (x['rows_lost'], rw['lost'], rw['back']))
            out('      %s' % x['cmd']); continue
        out('  %-16s %-30s ← %-16s [%s %s] %s  CU %d→%d diff %d→%d num %+d line %+d %s%s%s' % (
            x['target'], x['name'][:30], x['src'], x['via'], x['hunk'], 'match' if x['ok'] else 'better', x['cu_before'], x['cu_after'], x['diff_before'], x['diff_after'],
            x['num_d'], x['line_d'], ('rows -%d/+%d ' % (rw['lost'], rw['new'])) if rw['known'] else '', x['judge'], ' (+%d more candidates)' % x['others'] if x['others'] else ''))
        out('      change: %s' % x['preview'][:200]); out('      from: %s %s' % (x['when'], x['label']))
        if x.get('defs'): out('      ! with a definition of %s the destination did not have: %s - written on the line of the definition that is there; give it the lines it has in %s' % (x['src'], ', '.join(x['defs']), x['src']))
        if x.get('deps'): out(DEP_NOTE % (x['src'], ', '.join(x['deps']), ', '.join(f for f in x['files'])))
        if rw['lost']: out('      ! line rows of the original lost: %s  (%d lost, %d regained; rows the original does not have: %d new, %d gone) - the line breaks of the source variant differ here: check them against the line table of this original' % (
            x['rows_lost'], rw['lost'], rw['back'], rw['new'], rw['gone']))
        for fn, ks in x['semantic'][:4]: out('      moves away from the original: %s - %s' % (core.base_name(fn), audit.fmt_keys([tuple(k) for k in ks])))
        out('      %s' % x['cmd'])
    # what is left to a reader: the candidates a local variable keeps from compiling (the first - the whole change - per function and
    # source), written out as they stand, and the function heads that differ between the variants (a head is never carried)
    review = {}
    for e in sorted(E, key=lambda e: -sum(len(ks) for it, ks, form in e['parts'])):         # (the fullest change first)
        w = e.get('na') or ''; T, fnT = e['T'], e['fnT']; k = (T, fnT, e['c']['src'])
        if e['line'] or (T, fnT) in best or k in review or w.split(':')[0] not in ('drops-local', 'needs-local', 'redeclares-local'): continue
        nm_ = core.src_name(T, fnT); d = '%s/crossport/%s/review_%s_%s' % (core.C.stage_dir, T, re.sub(r'\W+', '_', nm_)[:50], e['h'][:8]); os.makedirs(d, exist_ok=True)
        for f, s in e['mods'].items(): open(d + '/' + f, 'w').write(s)
        open(d + '/crossport.patch', 'w').write(udiff(e['mods'], ctxs[(T, fnT)][1]))
        review[k] = dict(target=T, func=fnT, name=nm_, src=e['c']['src'], via=e['via'], hunk=e['lab'], reason=w, preview=e['pv'][:200], dir=d, diff=d + '/crossport.patch', files=sorted(e['mods']))
    def manual(T, fnT):
        for x in heads.get((T, fnT), ()):
            out('      the head differs from %s (a head is not carried over%s): here `%s` - there `%s`; `recoder variants %s --types %s --kinds ret,param` tries the integer types of a head' % (
                x['src'], '; the return type of the source was tried with the whole change: %s' % x['tried'] if x.get('tried') else '', x['here'][:90], x['there'][:90], T, core.src_name(T, fnT)))
        for (T2, f2, s2), x in review.items():
            if (T2, f2) == (T, fnT): out('      to review by hand (%s, from %s [%s]): the candidate as it stands - %s' % (x['reason'], s2, x['hunk'], x['diff']))
    unported = []
    for (T, fnT), items in sorted(plan.items(), key=lambda kv: kv[0] in LINE):          # (the line-table stage last, under its head lines)
        if (T, fnT) in best: continue
        w = whyno.get((T, fnT), collections.Counter()); src = sorted({it['c']['src'] for it in items})
        tl = tally.get((T, fnT), {}); line = (T, fnT) in LINE
        dp = [dict(src=S, deps=[{k: d[k] for k in ('name', 'kind', 'here', 'there', 'carry')} for d in ds], tried=dict(DEPTRY.get((T, fnT, S), {}))) for S, ds in DEPS.get((T, fnT), {}).items()]
        unported.append(dict(target=T, func=fnT, name=core.src_name(T, fnT), src=src, tried=dict(tl), reasons=dict(w), kind='line' if line else 'code', heads=heads.get((T, fnT), []), deps=dp))
        if line and not lhead: line_block(); lhead = True
        out('  %-16s %-30s ← %-16s no %simprovement (%s)%s' % (T, core.src_name(T, fnT)[:30], ','.join(src), 'line-table ' if line else '', ' '.join('%s=%d' % kv for kv in sorted(tl.items())) or 'nothing tried',
                                                               ('; ' + _reasons(w)) if w else ''))
        for nd in ({n['text']: (n, e['c']['src']) for e in E if (e['T'], e['fnT']) == (T, fnT) for n in e.get('needs') or ()}).values():
            out('      needs a definition: %s' % needs_text(*nd))
        for x in dp:                                                 # the header differs: the macros / typedefs / prototypes the function uses that the source variant writes otherwise
            out('      ! %s%s' % (deps_text(x['deps'], x['src']), ' - tried with the definitions of the source a candidate can take: %s' % ' '.join('%s=%d' % kv for kv in sorted(x['tried'].items())) if x['tried'] else
                                   ('' if any(d['carry'] for d in x['deps']) else ' (none of them is a single macro, plain typedef, prototype or function head a candidate could take - a struct, a name defined several times: compare them by hand)')))
        if not line: manual(T, fnT)
    if not lhead: line_block()
    if not res and not unported and code_stage: out('  no match or improvement')
    nobase = [dict(target=T, cu=cu, reason=err_reason(r['error']), at=err_where(r['error']), message=r['error'], candidates=lost.get((T, cu), 0)) for (T, cu), r in sorted({**BL, **B}.items()) if 'error' in r]
    return dict(found=res, tried=sum(1 for e in E if 'r' in e and not e['line']), pairs=npair, changes=nchg, stats=dict(stats), sources=sources,
                na=sum(nar.values()), reasons=dict(na=dict(nar), error=dict(err)), errors=errs + lerrs, nobase=nobase, unported=unported, review=list(review.values()),
                skipped=SKIP, skip=dict(collections.Counter(x['reason'] for x in SKIP)),
                deps=dict(on=bool(deps), pairs=sum(len(v) for v in DEPS.values()) + len([x for x in SKIP if x.get('deps')]), candidates=len(dq), stats=dict(collections.Counter(e.get('cls') or '-' for e in dq))),
                lines=dict(on=lines, targets=ltgt, pairs=lpair, helpers=lhelp, same_text=LDEPS, candidates=sum(1 for e in E if e['line']), tried=sum(1 for e in E if 'r' in e and e['line']), stats=dict(lstats),
                           na=sum(lnar.values()), reasons=dict(na=dict(lnar), error=dict(lerr))))
