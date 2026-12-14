"""isolate - one function compiled and compared by itself, with probabilities for marked branches only (`recoder isolate`).

A probability diagnosis sets `--param builtin-expect-probability=N` (or runs a diagnostic copy of the compiler proper) for one
compile: every __builtin_expect of the CU moves with it - the ones of other functions, and the ones the function under test
carries itself (macros, header functions it inlines). And every compile is scored as a whole CU. This module looks at one
function only and makes sure that only the branches it marks change their probability:

  1. Reference: the CU compiled from the current sources as it is; the bytes of the function there are what the full build has
     (checked against the object of the status build copy when there is one).
  2. Pruning (speed): in a copy the bodies of the functions the function under test cannot need are taken out - line for line, so
     that every line keeps its number: a plain function becomes a declaration, a member function is removed. What is kept:
     the function, and every function whose name its text (or the text of a kept function) mentions.  Levels:
       closure   only those                data   also every function that touches static data of the unit (their order of use
       lays out the anchored data, which shows in the offsets of the code)      unit   nothing is taken out
     A level is accepted only when the function comes out with the very bytes of the reference (the comparer, object against
     object: relocation targets by name and content). The first level that does is used; the reason a level fails is reported
     (calls that differ = another inlining decision; else what `recoder why` sees between the two bodies).
  3. Marked branches only: the copy is compiled with `-D'__builtin_expect(e,c)=(e)'` - every __builtin_expect of the sources and
     headers is gone - and a marker is written as `(__builtin_expect)(!!(cond), 1)`, which the macro does not touch. When the
     function still has the bytes of the reference (its own expectations do nothing at the compiler's setting), a hit rate N
     gives the marked branch the probability N % and nothing else: mode `neutral`.
     Else, where the compiler proper is at hand (caps.expect_patch) and has the shape tools/expectpatch.find_split reads: mode
     `split` - a copy of the compiler proper predicts a condition that is expected to be true with a table entry of its own (at
     N %), and one that is expected to be false as it always did. The copy is compiled with `-D'__builtin_expect(e,c)=((c)?(e):
     __builtin_expect((e),0))'`: the unlikely-expectations of the headers (`__builtin_expect(x, 0)` - the usual kind) keep
     their probability, the likely ones are taken away, the marker `(__builtin_expect)(!!(cond), 1)` gets N %. The unchanged
     copy is compiled that way at every hit rate (the control): it must be the reference.
     Else the expectations stay and the unchanged copy is compiled at every hit rate with the ordinary option: mode `control`.
     In `split` and `control` the hit rates at which the control already differs say nothing and are left out; with none left
     the function is not isolable for probabilities (`none`), and why is said.
  4. The grid (--grid): every branch of the function (probe.branches: if / while / for conditions and their && / || operands;
     inlined: also those of the functions of the sources it takes in) marked alone, compiled at probabilities of the list and
     compared with the original for this function alone: at which probabilities it matches, else where the distance
     d + bt + pool is smallest. The list is compiled in passes (Grid.sweep): the ends and the middle of the list first,
     the rest of the coarse list for the branches whose function is not the same at all three, the whole list for the
     branches whose function is not the same at every coarse point (full: everything at once). In `split` and `control` the
     unchanged copy is compiled at a hit rate before it is used (Session.control).
  5. Is the marker neutral (judge)? A marker is an expression: it puts temporaries into the function - the numbers of the
     temporaries behind it change, and with them what a register allocation that was decided by a tie may do far from the
     branch - and on an operand of && / || it keeps the compiler from putting the operands together (one range test, one
     combined branch). So a row is read as a probability only when the marked function is the reference at some probability.
     Where no probability of the list gives the reference back, the marker is compiled at the probability the compiler gives
     the branch anyway (Session.natural: the profile dump of one compile; natural_of): still not the reference = `marker
     changes the code` - what the cells show is marker and probability together, it is reported apart and counts neither as a
     match nor as closer. For such a row a marker without temporaries is tried where the compiler knows it (mark_label: a
     label with the attribute hot / cold at the head of the guarded block, GCC 4.8 and later): two probabilities only.
     (Other spellings of the expectation - without `!!`, an expectation of zero on the negation, a cast, `!= 0` behind it -
     were measured to give the very code of the usual one: they are the same statements to the compiler.)
  6. --pairs: two branches at once (the second at N or at 100 - N), in the same passes: the named branches (--branch) whatever
     each does alone, else the branches that move the function with each other and the one that gets closest with every other.
Nothing is written to the sources; the copies live in the search work directory and are removed at the end. Results are cached
(the DB table `cache`) one by one as they are compiled: a run that was cut short goes on from there. A probability found here
is a measurement: the sources have to reach it with a natural form."""
import os, re, sys, json, time, bisect, shutil, hashlib, subprocess, collections
from . import core, search, fcmp, srctext
from .core import SP

VERSION = 6
PROBS = (1, 3, 5, 7, 9, 12, 14, 17, 20, 25, 30, 35, 39, 44, 50, 56, 61, 65, 70, 75, 80, 83, 86, 88, 91, 93, 95, 97, 99)      # (both sides of the thresholds 12.5 / 37.5 / 62.5 / 87.5 % and of 20 %)
COARSE = (5, 17, 30, 50, 70, 83, 95)                                      # the first passes: one value in each stretch between those thresholds, 17 and 30 on the two sides of 20 % (coarse_of adds the two ends of the list)
PROGRESS_EVERY = 10                                                       # seconds between two progress lines
HEARTBEAT = 60                                                            # seconds without a progress line after which the run says that it is alive, and what it is at
NEUTRAL = "'-D__builtin_expect(e,c)=(e)'"
SPLIT = "'-D__builtin_expect(e,c)=((c)?(e):__builtin_expect((e),0))'"     # an expectation of zero stays, any other is taken away (see `split` below)
MARKED_OPT = '--recoder-marked-probability=%d'                           # (toolchain.base.MARKED_OPT: the hit rate of the non-zero expectation alone)
MARK = '(__builtin_expect)'
USED = '__attribute__((used)) '
LEVELS = ('closure', 'data', 'unit')
EXPECT_OPT = '--param builtin-expect-probability=%d'
PREDICT_OPT = '--recoder-predict=%s:%d'                                   # (toolchain.base.PREDICT_OPT: a predictor of the table a first match with a hit rate in 1/10000 - the statement marker)
BASE = 10000                                                              # probabilities of the compiler are counted in 1/10000

# ---------------------------------------------------------------- function definitions of a text, with the place of the opening brace
def spans(lines):
    """Every function definition at file scope (inside `extern "C" { }` / `namespace { }` too) -> [(first line of the header, line
    of the opening brace, its column, last line, name)]. As srctext.func_spans, with the column."""
    S = srctext._nocomment(lines); out = []; depth = 0; head = None; open_at = None; cont = False; wraps = 0
    for k, s in enumerate(S):
        if cont or s.lstrip().startswith('#'):
            cont = s.rstrip().endswith('\\'); continue
        if depth == 0 and head is None and s.strip(): head = k
        for n, ch in enumerate(s):
            if ch == '{':
                if depth == 0 and srctext._LINKAGE.match(' '.join(S[(head if head is not None else k):k] + [s[:n]])):
                    wraps += 1; head = None; continue
                if depth == 0: open_at = (k, n)
                depth += 1
            elif ch == '}':
                if depth == 0 and wraps: wraps -= 1; head = None; continue
                depth -= 1
                if depth == 0 and open_at is not None:
                    hk, hn = open_at; h0 = head if head is not None else hk
                    text = ' '.join(S[h0:hk] + [S[hk][:hn]]); name = srctext._head_name(re.sub(r'\)\s*:[^{}]*$', ')', text)) if '=' not in text else None
                    if name: out.append((h0, hk, hn, k, name, text))
                    open_at = None; head = None
            elif ch == ';' and depth == 0: head = None
    return out

def _keepline(l):
    """A line that stays when a body is taken out: preprocessor lines (the conditionals must stay balanced, a macro defined there
    may be used later) and '@N' pin lines."""
    return l.startswith('@') or l.lstrip().startswith('#')

def strip_body(L, sp):
    """Take the function of span sp out of the lines L (in place): a plain function becomes a declaration (`{ ... }` -> `;`), a
    definition that cannot be declared again outside its class (`Class::method`, a constructor with initialisers) is removed. The
    number of lines stays; preprocessor lines (with their continuation lines) and pins stay as they are."""
    h0, hk, hn, k, name, text = sp
    whole = '::' in name or bool(re.search(r'\)\s*:[^:{}]*$', text))
    keep = set(); cont = False
    for i in range(h0, k + 1):
        if cont or _keepline(L[i]):
            keep.add(i); cont = L[i].rstrip().endswith('\\') and (cont or L[i].lstrip().startswith('#'))
    if whole:
        for i in range(h0, hk + 1):
            if i not in keep: L[i] = ''
    elif hk not in keep: L[hk] = L[hk][:hn] + ';'
    for i in range(hk + 1, k + 1):
        if i not in keep: L[i] = ''

def _uses(lines):
    p, m = srctext.uses(lines)
    return p | m

def prune(F, fname, a, b, level='closure'):
    """F = {file: text}; the function under test stands in file fname, lines a..b (0-based, inclusive).
    -> (mods {file: new text} of the files that change, info dict(level, functions, kept, stripped, kept_names))."""
    if level == 'unit': return {}, dict(level=level, functions=None, kept=None, stripped=0, kept_names=[])
    SPN = {}; byname = collections.defaultdict(list); LN = {}
    for f, s in F.items():
        L = s.split('\n'); LN[f] = L
        try: sp = spans(L)
        except Exception: sp = []
        SPN[f] = sp
        for x in sp: byname[x[4].split('::')[-1]].append((f, x))
    keep = set(); todo = []
    own = next((x for x in SPN.get(fname, ()) if x[0] <= b and x[3] >= a), None)
    def add(f, x):
        if (f, x[0]) in keep: return
        keep.add((f, x[0])); todo.append((f, x))
    if own is not None: add(fname, own)
    names = set(_uses(LN[fname][a:b + 1]))
    if level == 'data':                                               # every function that touches static data of the unit: a function-local static, or a variable defined at file scope
        gv = set()
        for f, L in LN.items():
            try:
                d = srctext.scope(L); gv |= set(d['top']) - set(d['sigs']) - set(d['macros']) - set(d['types']) - set(d['alias'])      # what the file declares at file scope that is no function, macro or type: its variables (and enumerators)
            except Exception: pass
        gv -= set(byname)
        for f, sp in SPN.items():
            for x in sp:
                body = LN[f][x[1]:x[3] + 1]
                if any(re.match(r'\s*static\b', l) for l in srctext._nocomment(body)) or (_uses(body) & gv): add(f, x)
    seen = set()
    while True:
        while todo:
            f, x = todo.pop(); names |= _uses(LN[f][x[0]:x[3] + 1])
        new = names - seen; seen |= new
        for n in new:
            for f, x in byname.get(n, ()): add(f, x)
        if not todo: break
    mods = {}; stripped = 0; total = 0
    for f, sp in SPN.items():
        L = None
        for x in sp:
            total += 1
            if (f, x[0]) in keep or (f == fname and x[0] <= b and x[3] >= a): continue
            if L is None: L = list(LN[f])
            strip_body(L, x); stripped += 1
        if L is not None: mods[f] = '\n'.join(L)
    return mods, dict(level=level, functions=total, kept=total - stripped, stripped=stripped, kept_names=sorted({x[4] for f, sp in SPN.items() for x in sp if (f, x[0]) in keep})[:200])

# ---------------------------------------------------------------- markers
def mark(L, sets):
    """Put the marker on branches: sets = [(branch dict of probe.branches (i, a, b[, i2]), direction 1 | 0)] -> new lines, or None when two
    of them overlap (a whole condition and one of its operands). Direction 0 marks the negation (its probability is 100 - N)."""
    from . import probe
    return probe.wrap(L, sets, lambda d: ('%s(!!(' % MARK if d else '!%s(!(' % MARK, '), 1)'))

LABEL = '__recoder_l%d'
_KEYWORD = re.compile(r'(if|for|while|do|switch|else|case|default|goto|return|break|continue)\b')
_LEAVES = re.compile(r'(goto|return|break|continue)\b')
def mark_label(L, br, hot, cpp=False, n=0):
    """A marker without temporaries: a label with the attribute hot / cold at the head of what the condition of branch br guards
    (`if (c) { L: __attribute__((cold)); ...`) - the compiler predicts the way into a block that begins with such a label as
    (almost) always / never taken (GCC 4.8 and later; first match), and no statement of the function changes. Two probabilities
    only, and whole conditions only (an operand guards no block of its own). -> new lines | None when there is no place for it:
    an operand, a `do ... while (c);`, a body that begins by leaving (return, goto, break, continue: the label would stand at the
    head of the block such exits share), in C++ (where the attribute must end with `;`) a body that is one statement beginning
    with a keyword. br = a branch of probe.branches with positions in L."""
    from . import srctext
    if br.get('sub'): return None
    M = srctext.code_mask(L); i, c = br.get('i2', br['i']), br['b']
    def nxt(i, c):
        while i < len(M):
            while c < len(M[i]) and M[i][c].isspace(): c += 1
            if c < len(M[i]): return i, c
            i += 1; c = 0
        return None
    if br['kind'] == 'for':                                             # behind the condition: `; step )`
        d = 0
        while True:
            p = nxt(i, c)
            if p is None: return None
            i, c = p; ch = M[i][c]
            if ch in '([': d += 1
            elif ch in ')]':
                if d == 0: break
                d -= 1
            c += 1
    p = nxt(i, c)
    if p is None or M[p[0]][p[1]] != ')': return None
    p = nxt(p[0], p[1] + 1)
    if p is None: return None
    i, c = p; lab = '%s: __attribute__((%s))' % (LABEL % n, 'hot' if hot else 'cold'); N = list(L); ch = M[i][c]
    q = nxt(i, c + 1) if ch == '{' else (i, c)                          # the first statement of the body: one that only leaves (return, goto, break, continue) makes no block of its own -
    if q is None or _LEAVES.match(M[q[0]], q[1]) or M[q[0]][q[1]] == '}': return None      # the label would end up at the head of the block all such exits share, and predict every way into it
    if ch == '{': N[i] = N[i][:c + 1] + ' %s;' % lab + N[i][c + 1:]; return N
    if ch == ';': return None                                           # (`do ... while (c);`, an empty body)
    if not cpp: N[i] = N[i][:c] + lab + ' ' + N[i][c:]; return N
    if _KEYWORD.match(M[i], c): return None
    j, e = i, c; d = 0
    while True:                                                         # the end of the one statement: its `;` outside every bracket
        if e >= len(M[j]):
            j += 1; e = 0
            if j >= len(M) or j > i + 12: return None
            continue
        ch = M[j][e]
        if ch in '([{': d += 1
        elif ch in ')]}':
            d -= 1
            if d < 0: return None
        elif ch == ';' and d == 0: break
        e += 1
    N[j] = N[j][:e + 1] + ' }' + N[j][e + 1:]; N[i] = N[i][:c] + '{ %s; ' % lab + N[i][c:]
    return N

PREDICT = 'do { continue; } while (0);'
_STMT_KEY = re.compile(r'(if|for|while|switch|do|else)\b')
def _stmt_end(T, i):
    """The end of the statement that begins at T[i] (T = the code of a function as one string, comments and strings blanked)
    -> the index behind its last character, or -1 when it cannot be told (a macro that opens a bracket, a label)."""
    n = len(T)
    def ws(i):
        while i < n and T[i].isspace(): i += 1
        return i
    def close(i, a, b):
        d = 0
        while i < n:
            if T[i] == a: d += 1
            elif T[i] == b:
                d -= 1
                if d == 0: return i + 1
            i += 1
        return -1
    def stmt(i, depth=0):
        i = ws(i)
        if i >= n or depth > 40: return -1
        if T[i] == '{': return close(i, '{', '}')
        m = _STMT_KEY.match(T, i)
        if m:
            k = m.group(1); j = ws(m.end())
            if k == 'else': return -1
            if k == 'do':
                e = stmt(j, depth + 1)
                if e < 0: return -1
                e = ws(e)
                if not T.startswith('while', e): return -1
                e = ws(e + 5)
                if e >= n or T[e] != '(': return -1
                e = ws(close(e, '(', ')'))
                return e + 1 if 0 < e < n and T[e] == ';' else -1
            if j >= n or T[j] != '(': return -1
            j = close(j, '(', ')')
            if j < 0: return -1
            e = stmt(j, depth + 1)
            if e < 0 or k != 'if': return e
            j = ws(e)
            return stmt(ws(j + 4), depth + 1) if re.match(r'else\b', T[j:j + 5]) else e
        d = 0
        while i < n:                                                 # an expression statement, return, goto, break, continue: its `;` outside every bracket
            ch = T[i]
            if ch in '([{': d += 1
            elif ch in ')]}':
                d -= 1
                if d < 0: return -1
            elif ch == ';' and d == 0: return i + 1
            i += 1
        return -1
    return stmt(i)

CONT_LABEL = '__recoder_c%d'
def plain_continues(L):
    """The lines of a function with every `continue` written as a jump to a label at the end of the body of its loop
    (`goto <label>;` ... `<label>: ; }`): the same control flow without the note the front end leaves for a `continue`
    statement (the predictor "continue" - 50 % and combined: it says nothing, so nothing is lost). A function whose own
    `continue` statements would move with the copy of the compiler proper that the statement marker needs can then be measured
    with it. No line is added. -> (new lines, number of statements rewritten); (L, 0) when there is none or a loop cannot be read."""
    from . import srctext
    M = srctext.code_mask(L); T = '\n'.join(M); raw = '\n'.join(L)
    if len(T) != len(raw): return L, 0
    def ws(i):
        while i < len(T) and T[i].isspace(): i += 1
        return i
    def close(i):
        d = 0
        while i < len(T):
            if T[i] == '(': d += 1
            elif T[i] == ')':
                d -= 1
                if d == 0: return i + 1
            i += 1
        return -1
    loops = []; tails = set()
    for m in re.finditer(r'\b(for|while|do)\b', T):
        if m.start() in tails: continue
        if m.group(1) == 'do': bs = ws(m.end())
        else:
            o = ws(m.end())
            if o >= len(T) or T[o] != '(': continue
            c = close(o)
            if c < 0: return L, 0
            bs = ws(c)
        be = _stmt_end(T, bs)
        if be < 0: return L, 0
        if m.group(1) == 'do':
            w = ws(be)
            if T.startswith('while', w): tails.add(w)                    # (the `while` that ends this loop is no loop of its own)
        loops.append((bs, be))
    edits = []; lab = {}; n = 0
    for m in re.finditer(r'\bcontinue\b(?=\s*;)', T):
        inside = [x for x in loops if x[0] <= m.start() < x[1]]
        if not inside: return L, 0
        lp = min(inside, key=lambda x: x[1] - x[0])
        if lp not in lab: lab[lp] = CONT_LABEL % len(lab)
        edits.append((m.start(), m.end(), 'goto ' + lab[lp])); n += 1
    for (bs, be), name in lab.items():
        if T[bs] == '{': edits.append((be - 1, be - 1, ' %s: ; ' % name))
        else: edits.append((be, be, ' %s: ; }' % name)); edits.append((bs, bs, '{ '))
    for a, b, t in sorted(edits, reverse=True): raw = raw[:a] + t + raw[b:]
    return (raw.split('\n'), n) if n else (L, 0)

STMT_LABEL = '__recoder_p%d'
_NEXT_LABEL = re.compile(r'(case\b|default\s*:|[A-Za-z_]\w*\s*:(?!:))')
def mark_stmt(L, br, kind, n=0):
    """A marker that is no expression: a statement from which the compiler takes a prediction of its own and nothing else. No
    temporary is made and the condition is not touched (the expression marker puts temporaries into the function: the numbers
    of the temporaries behind it change, and with them what a register allocation decided by a tie does far from the branch).
      kind 'continue'  `do { continue; } while (0);` at the head of what the condition guards: the front end notes the predictor
                       "continue" for the way into the block (a GIMPLE_PREDICT statement, taken out again after the estimate);
                       the jump goes to the end of a loop that runs once and leaves no code
      kind 'label'     `<label>: __attribute__((hot));` at the head of what the condition guards - the way into a block that
                       begins with such a label is predicted by "hot label". A body that only leaves (return, goto, break,
                       continue) makes no block of its own (the label would end up at the head of the block such exits share):
                       there the label goes behind the if statement - the way past the body, which then has the probability
                       100 - N - when a plain statement follows (no else, no label, not the end of the enclosing block)
    A body that is one statement gets braces around it. As the compiler stands neither statement changes anything ("continue"
    is 50 %, combined with the other predictions; "hot label" is not there without the attribute); a copy of the compiler
    proper whose table entry is a first match with a hit rate of its own (tools/expectpatch.patched_predict) gives the way into
    the block that probability. -> (new lines, 'body' | 'after') | None when there is no place for it: an operand (it guards no
    block of its own), a `do ... while (c);`, a body whose end cannot be told. br = a branch of probe.branches, positions in L."""
    from . import srctext
    if br.get('sub'): return None
    M = srctext.code_mask(L); st = [0]
    for m_ in M: st.append(st[-1] + len(m_) + 1)
    T = '\n'.join(M)
    def pos(o):
        i = bisect.bisect_right(st, o) - 1
        return i, o - st[i]
    def ws(i):
        while i < len(T) and T[i].isspace(): i += 1
        return i
    o = st[br.get('i2', br['i'])] + br['b']
    if br['kind'] == 'for':                                             # behind the condition: `; step )`
        d = 0
        while o < len(T):
            if T[o] in '([': d += 1
            elif T[o] in ')]':
                if d == 0: break
                d -= 1
            o += 1
    o = ws(o)
    if o >= len(T) or T[o] != ')': return None
    o = ws(o + 1)
    if o >= len(T) or T[o] == ';': return None                          # (`do ... while (c);`, an empty body)
    e = _stmt_end(T, o)
    if e < 0: return None
    N = list(L)
    def put(o, t):
        i, c = pos(o); N[i] = N[i][:c] + t + N[i][c:]
    def head(text):                                                     # (the later place first: the earlier one keeps its column)
        if T[o] == '{': put(o + 1, ' ' + text)
        else: put(e, ' }'); put(o, '{ %s ' % text)
    if kind == 'continue': head(PREDICT); return N, 'body'
    lab = '%s: __attribute__((hot));' % (STMT_LABEL % n); first = ws(o + 1) if T[o] == '{' else o
    if not (_LEAVES.match(T, first) or T[first] == '}'): head(lab); return N, 'body'
    j = ws(e)
    if br['kind'] != 'if' or j >= len(T) or T[j] == '}' or re.match(r'else\b', T[j:j + 5]) or _NEXT_LABEL.match(T, j): return None
    put(e, ' ' + lab); return N, 'after'

# ---------------------------------------------------------------- one compile (worker process)
_WD = {}; _DIRTY = {}
def _workdir(t, root):
    """The work copy of this process for the copy `root` (hard links, made once per process)."""
    k = (t, root); w = _WD.get(k)
    if w and os.path.isdir(w): return w
    w = '%s/work/%s/isow_%s_%d' % (SP, t, os.path.basename(root)[-10:], os.getpid())
    shutil.rmtree(w, ignore_errors=True); subprocess.run(['cp', '-al', root, w], check=True)
    _WD[k] = w; _DIRTY[w] = set()
    import atexit; atexit.register(shutil.rmtree, w, True)
    return w

def _put(t, w, f, s):
    from . import variants as V
    p = w + '/src/' + f
    if os.path.lexists(p): os.unlink(p)
    V.write_text(p, s)
    dst = dict(core.src_files(t, w + '/src')).get(f)
    return core.gen_one(t, p, w + '/' + dst, f) if dst else None

def _restore(t, root, w, f):
    dst = dict(core.src_files(t, root + '/src')).get(f)
    for rel in ['src/' + f] + ([dst] if dst else []):
        if os.path.lexists(w + '/' + rel): os.unlink(w + '/' + rel)
        if os.path.exists(root + '/' + rel): os.link(root + '/' + rel, w + '/' + rel)

def _fn_row(orig, o, sym, forget=True):
    """The row of the comparer for function sym of object o against orig (clone numbers aside), with the counts of -d.
    forget: o is read anew and let go afterwards (a path that is written again and again); False: the caller does that."""
    if forget: fcmp.forget(o)
    r = fcmp.compare_obj(orig, o, list({sym, fcmp.nclone(sym)}), diff=True)
    x = next((x for x in r['funcs'] if fcmp.nclone(x['name']) == fcmp.nclone(sym) and x['grade'] in ('match', 'align', 'diff')), None)
    if forget: fcmp.forget(o)
    return x

def signature(o, sym, forget=True):
    """What tells the function sym of object o from another compile of it: a hash of its bytes with the relocated items read
    by what they name - a symbol and an offset inside it, a string by its text - not by where that stands in its section (a
    compile that changes other functions of the unit moves them, and the addends in this one with them)."""
    try:
        R = fcmp.load(o); si = next(i for n, i in R.func_syms() if fcmp.nclone(n) == fcmp.nclone(sym)); B = R.body(si)
        d = bytearray(B.d); notes = []
        for off in sorted(B.rel):
            t_, s_, ad = B.rel[off]; i = B.item_at(off)
            if i is None: notes.append((off, t_, 'no item')); continue
            io, n, kind, _ = B.items[i]; W = bytes(d[io:io + n]); k = ad if ad is not None else 0; keep = b''
            if t_ in fcmp.MOVS:
                mk = fcmp.movkey(B, i); keep = repr(mk).encode()
                if ad is None: k = fcmp.imm16(B, i, True)
            elif t_ in fcmp.BRANCH_A or t_ in fcmp.BRANCH_T:
                pc = B.pc.get(i); keep = repr(pc[:2] if pc else None).encode() + (W[3:4] if t_ in fcmp.BRANCH_A else b'')
                if pc and pc[2] is not None: k = pc[2] - io
            elif n == 4 and ad is None: k = fcmp.sx(fcmp.u32(W, 0), 32)
            try: ds = fcmp.Pair.desc(None, B, s_, k)
            except Exception: ds = ('?', R.syms[s_][0], k)
            d[io:io + n] = b'\0' * n; notes.append((off, t_, keep, repr(ds)))
        for i, pc in sorted(B.pc.items()):                              # a branch out of the function that needs no relocation (a function of the same section): by the name it leads to
            io, n, kind, _ = B.items[i]
            if pc[0] == 'br' and io not in B.rel and pc[2] is not None and not 0 <= pc[2] < B.size:
                notes.append((io, 'out', repr(pc[:2]), repr(fcmp._skey(B, i, None)))); d[io:io + n] = b'\0' * n
        h = hashlib.sha1(bytes(d)); h.update(repr(notes).encode())
        return h.hexdigest()[:12]
    except Exception: return None
    finally:
        if forget: fcmp.forget(o)

_REFS = {}
def measure(orig, o, sym, ref=None):
    """-> dict(grade, d, bt, pool, dist = d + bt + pool (0: match / align), osize, rsize, sig: signature of the function's bytes,
    same: the bytes are those of the function in object ref) | dict(error). The object o is read once (and let go: its path is
    written again by the next compile); the reference object stays read while it is the same file."""
    fcmp.forget(o)
    try:
        x = _fn_row(orig, o, sym, False)
        if x is None: return dict(error='the function is not in the object (%s)' % sym)
        d = dict(grade=x['grade'], d=x.get('diff', 0) or 0, bt=x.get('bt', 0) or 0, pool=x.get('pool') or 0, osize=x['osize'], rsize=x['rsize'], name=x['name'])
        d['dist'] = 0 if x['grade'] in ('match', 'align') else max(1, d['d'] + d['bt'] + d['pool'])
        d['sig'] = signature(o, sym, False)
        if ref:
            try: st = os.stat(ref); k = (st.st_mtime_ns, st.st_size)
            except OSError: k = None
            if _REFS.get(ref) != k: fcmp.forget(ref); _REFS[ref] = k
            y = _fn_row(ref, o, sym, False)
            d['same'] = bool(y is not None and y['grade'] == 'match')
            if y is not None and not d['same']: d['ref_at'] = y.get('at'); d['ref_d'] = (y.get('diff') or 0) + (y.get('bt') or 0)
        return d
    finally: fcmp.forget(o)

def evaluate(job):
    """job = dict(t, cu, root, mods {file: text}, extra, sym, ref (object to compare the bytes with | None), keep (file to copy the
    object to | None)) -> (key, result dict). Cached under the key (DB table cache)."""
    t, cu, root, mods, extra, sym = job['t'], job['cu'], job['root'], job.get('mods') or {}, job.get('extra') or '', job['sym']
    from .tools import expectpatch
    h = hashlib.sha1(('iso%d|%s|%s|%s|%s|%s|fcmp%d|%s%s' % (VERSION, t, cu, job.get('rootkey') or os.path.basename(root), extra, sym, fcmp.VERSION, job.get('refkey') or '', '|xp%d' % expectpatch.VERSION if '--recoder-' in extra else '')).encode())
    for f in sorted(mods): h.update(f.encode()); h.update(mods[f].encode('utf-8', 'surrogateescape'))
    key = 'iso' + h.hexdigest()[:16]; keep = job.get('keep')
    con = core.db(); c = con.execute('select result from cache where hash=?', (key,)).fetchone()
    if c and not keep and not job.get('fresh'):
        r = json.loads(c[0]); r['cached'] = True; return key, r
    t0 = time.time(); w = _workdir(t, root); t1 = time.time()
    for f in list(_DIRTY[w]):
        if f not in mods: _restore(t, root, w, f); _DIRTY[w].discard(f)
    err = None
    for f, s in mods.items():
        err = err or _put(t, w, f, s); _DIRTY[w].add(f)
    t2 = time.time(); t3 = t4 = t2
    if err: r = dict(error='gen: ' + err)
    else:
        o, e = core.compile_cu(t, w, cu, extra); t3 = t4 = time.time()
        if e or not o: r = dict(error='cc: ' + (e or 'no object'))
        else:
            try: r = measure(core.orig(t), o, sym, job.get('ref'))
            except Exception as ex: r = dict(error='compare: %s: %s' % (type(ex).__name__, str(ex)[:200]))
            t4 = time.time()
            if keep:
                os.makedirs(os.path.dirname(keep), exist_ok=True); shutil.copyfile(o, keep)
    r['sec'] = round(time.time() - t0, 2)
    r['t'] = [round(x, 3) for x in (t1 - t0, t2 - t1, t3 - t2, t4 - t3)]          # seconds: the work copy of this process (made once), the sources of the setting, the compile, the comparison
    for _ in range(5):
        try: con.execute('insert or replace into cache values(?,?)', (key, json.dumps(r))); con.commit(); break
        except Exception:
            try: con.rollback()
            except Exception: pass
            time.sleep(0.5)
    return key, r

def sweep(t):
    """Remove the work copies of worker processes that are gone (a worker of a process pool does not run its exit handlers)."""
    import glob
    for d in glob.glob('%s/work/%s/isow_*_*' % (SP, t)):
        m = re.search(r'_(\d+)$', d)
        if not m: continue
        try: os.kill(int(m.group(1)), 0)
        except ProcessLookupError: shutil.rmtree(d, ignore_errors=True)
        except OSError: pass

# ---------------------------------------------------------------- the session of one function
class NotIsolable(Exception): pass

def _calls_of(o, sym):
    """{callee: times} of function sym in object o (for the reason of a failed level)."""
    from . import why
    try:
        R = fcmp.load(o); si = next(i for n, i in R.func_syms() if fcmp.nclone(n) == fcmp.nclone(sym)); c = why.calls(why.decode(R.body(si)))
        fcmp.forget(o); return c
    except Exception: return None

def _why_differs(ref, o, sym):
    """Why the function in object o is not the function of the reference object -> one line."""
    from . import why
    a, b = _calls_of(ref, sym), _calls_of(o, sym)
    if a is not None and b is not None and a != b:                      # a callee that is called on one side only: inlined on the other (calls that only differ in number are left to `why`: tails put together, code moved)
        less = sorted(k for k in a if a[k] and not b.get(k, 0)); more = sorted(k for k in b if b[k] and not a.get(k, 0))
        if less or more:
            return 'another inlining decision: %s' % '; '.join(x for x in ('calls gone (inlined here, called in the full build): ' + ', '.join(less[:6]) if less else '', 'calls new (called here, inlined in the full build): ' + ', '.join(more[:6]) if more else '') if x)
    try:
        rows = why.explain(ref, o, list({sym, fcmp.nclone(sym)})); fcmp.forget(ref); fcmp.forget(o)
        r = next((x for x in rows if x.get('kind')), None)
        if r is None: return 'the function is not in the object'
        if r['kind'] == 'match': return 'the same bytes'
        t = 'the code differs (%s)' % why.brief(r)
        if r['kind'] == 'const' or any(k == 'const' for k, s, n in r.get('kinds') or ()):
            t += ' - offsets of static data: the data of the unit is laid out by the functions that use it'
        f = r.get('first')
        if f and f.get('at') is not None:                               # (reference | this level; an instruction that only stands elsewhere is the same text on both sides: said so, and what stands in its place)
            t += '; first at +0x%x `%s`' % (f['at'], f['original'])
            pair = bool(f.get('rebuilt')) and f['rebuilt'] != f['original']
            if pair: t += ' | `%s`' % f['rebuilt']
            if f.get('what'): t += ' - %s' % f['what'].replace('the rebuild', 'this level').replace('the original', 'the reference')
            if f.get('here') and not pair: t += '; this level has `%s` at that place' % f['here']['text']
        sp = next((z for z in r.get('spans') or () if z['hard']), None)
        if sp and (not f or sp['at'] != f.get('at')): t += '; largest stretch ' + why.span_text(sp).replace('the rebuild', 'this level').replace('the original', 'the reference')
        return t
    except Exception as e: return 'the code differs (%s)' % type(e).__name__

class Session:
    """One function of a target: its source position, CU, the reference object, and the copy it is isolated in."""
    def __init__(self, t, fn, J=8, out=print, keep=None, level=None, refs=None, fresh=False, progress=None, stay=True):
        from . import variants as V
        self.fresh = fresh; self.progress = progress; self._nat = None; self.ex = None; self.stay = stay; self.kept = None; self.base_mods = {}       # base_mods: what the copy has in place of the sources even without a marker (plain_continues)
        self.t0 = time.time(); self.ndone = 0; self.nhit = 0; self.csec = None; self.phase = 'starting'; self.cur = None; self.last_said = self.last_result = self.t0; self._beat = None; self._beat_stop = None      # (what the progress lines count over the whole run)
        if t not in core.TARGETS: raise SystemExit('no target %s (targets: %s)' % (t, ' '.join(core.TARGETS)))
        self.t = t; self.J = J; self.out = out; self.keep = keep; self.want_level = level; self.refs = refs       # refs: {CU: reference object} shared by the functions of one run (survey)
        self.fn = search.resolve(t, fn); self.base = core.base_dir(t)
        self.F = V.read_sources(t, self.base + '/src'); self.ctx = search.make_ctx(t, self.fn, self.F)
        row = core.db().execute('select cu from functions where target=? and func=?', (t, self.fn)).fetchone()
        if not self.ctx: raise SystemExit('%s %s: the definition was not found in the sources' % (t, fn))
        self.cu = row[0] if row else None
        if self.cu is None:
            cus = V.cus_for(t, self.F, {self.ctx.fname: ''})
            if len(cus) != 1: raise SystemExit('%s %s: the CU is not known (run `recoder scan %s`)' % (t, fn, t))
            self.cu = cus[0]
        self.mode, self.why_fixed = core.tc(t).expect_mode(core.TARGETS[t], self.cu)
        self.tag = hashlib.sha1(('%s|%s|%s' % (os.path.basename(self.base), self.cu, self.fn)).encode()).hexdigest()[:10]
        self.dir = '%s/work/%s/iso_%s' % (SP, t, self.tag); self.roots = []
        self.res = dict(target=t, func=self.fn, name=core.src_name(t, self.fn), cu=self.cu, file=self.ctx.fname, expect=self.mode, jobs=0, levels=[])

    def job(self, root, mods=None, extra='', ref=None, keep=None, rootkey=None, fresh=False):
        return dict(t=self.t, cu=self.cu, root=root, mods=mods or {}, extra=extra, sym=self.fn, ref=ref, keep=keep, rootkey='%s|%s' % (os.path.basename(self.base), rootkey or ''), refkey='ref' if ref else '', fresh=fresh or self.fresh)

    def say(self, line):
        """A progress line (to where the caller wants them; nowhere without one)."""
        self.last_said = time.time()
        if self.progress:
            try: self.progress(line)
            except Exception: pass

    def at(self, what):
        """Name what the run is at between two stretches of compiles (the heartbeat line says it), and start the heartbeat: a line
        every HEARTBEAT seconds in which nothing else was said - done / total of the stretch, time elapsed and left, how long ago
        the last result came - so that a run that waits (a compile that hangs, a container that does not start, a long stretch
        of preparation) is told from one that works."""
        self.phase = what
        if self.progress and self._beat is None:
            import threading
            self._beat_stop = threading.Event(); self._beat = threading.Thread(target=self._heartbeat, daemon=True); self._beat.start()

    def _heartbeat(self):
        while not self._beat_stop.wait(min(5.0, HEARTBEAT / 4.0)):
            now = time.time()
            if now - self.last_said < HEARTBEAT: continue
            try: self.say(self.beat_line(now))
            except Exception: pass

    def beat_line(self, now=None):
        """The heartbeat line: what the run is at, done / total of the stretch, elapsed, time left, the last result."""
        now = now or time.time(); c = self.cur
        if c and c['N']:
            n, N = c['n'], c['N']
            rest = ((now - c['t0']) / n * (N - n)) if n else (N * self.csec / max(1, self.J) if self.csec else None)
            what = '%s: %d/%d compile(s)%s' % (c['label'], n, N, '' if rest is None else ', about %s left' % _hms(rest))
        else: what = self.phase
        return '  [isolate %s] still running - %s; %d compile(s) done in all, %s elapsed, the last result %s ago%s' % (
            self.res['name'], what, self.ndone, _hms(now - self.t0), _hms(now - self.last_result), ' (a compile takes about %.1f s here, -j %d)' % (self.csec, self.J) if self.csec else '')

    def eta(self, n):
        """Seconds n compiles take at the pace of this run (None before a compile was timed)."""
        return None if not self.csec else n * self.csec / max(1, self.J)

    def run(self, jobs, label=None, groups=None):
        """Run compile jobs -> their results. label: what the progress line calls this stretch; groups: for each job the branch it
        belongs to (the progress line counts the branches that are through). A stretch that will take a while says so when it
        begins (how many compiles, about how long); every PROGRESS_EVERY seconds a line gives done / total of the stretch, the
        time elapsed and left, and the count and time of the whole run."""
        self.res['jobs'] += len(jobs)
        if not jobs: return []
        t0 = time.time(); st = dict(n=0, last=t0, said=False); left = collections.Counter(groups or ()); ng = len(left); gdone = [0]
        if getattr(self, 't0', None) is None:                # (a session that was not set up by __init__: the counters of the run start here)
            self.t0 = t0; self.ndone = 0; self.nhit = 0; self.csec = None; self.last_said = self.last_result = t0
        say = lambda line: Session.say(self, line)
        self.cur = cur = dict(label=label or getattr(self, 'phase', ''), n=0, N=len(jobs), t0=t0)
        if self.progress and label:
            est = Session.eta(self, len(jobs))               # (said when the pace is known and the stretch takes a while: a stretch out of the cache is over before the line is read)
            if len(jobs) > 1 and est is not None and est >= PROGRESS_EVERY:
                say('  [isolate %s] %s: %d compile(s) to do%s, about %s at %.1f s a compile with -j %d (less for what the cache holds) - so far %d compile(s), %s elapsed' % (
                    self.res['name'], label, len(jobs), ' for %d branch(es)' % ng if groups else '', _hms(est), self.csec, self.J, self.ndone, _hms(t0 - self.t0)))
        def tick(i, r):
            now = time.time(); st['n'] += 1; cur['n'] = st['n']; self.ndone += 1; self.last_result = now
            if r is not None and r[1].get('cached'): st['hit'] = st.get('hit', 0) + 1; self.nhit += 1
            elif r is not None and 'error' not in r[1] and r[1].get('sec'): self.csec = r[1]['sec'] if self.csec is None else 0.8 * self.csec + 0.2 * r[1]['sec']      # (the pace: seconds of a compile that was made, smoothed)
            if groups:
                left[groups[i]] -= 1
                if not left[groups[i]]: gdone[0] += 1
            n = st['n']; end = n == len(jobs)
            if not (self.progress and label) or not (now - st['last'] >= PROGRESS_EVERY or (end and st['said'])): return
            st['last'] = now; st['said'] = True; el = now - t0; rest = el / n * (len(jobs) - n)
            say('  [isolate %s] %s: %d/%d compile(s)%s%s, %s elapsed%s; run: %d compile(s), %s' % (self.res['name'], label, n, len(jobs), ', branch %d/%d' % (gdone[0], ng) if groups else '',
                     ' (%d from the cache)' % st['hit'] if st.get('hit') else '', _hms(el), '' if end else ', about %s left' % _hms(rest), self.ndone, _hms(now - self.t0)))
        try: return [r for k, r in self._pool(jobs, tick)]
        finally: self.cur = None

    def _pool(self, jobs, tick=None):
        """The jobs in the worker processes of this session -> [(key, result)]. stay: the processes are started once and stay
        for the whole session - and with them the work copy of each and its container (toolchain/containers.run_kept: a compile
        is a `docker exec`, no container is made for it) - instead of a new set for every stretch of the grid. When a worker
        dies the stretch is finished the other way (search.pool: new processes, fewer at a time)."""
        if not self.stay: return search.pool(jobs, self.J, fn=evaluate, tick=tick)
        from concurrent.futures import ProcessPoolExecutor, as_completed
        from concurrent.futures.process import BrokenProcessPool
        from .toolchain import containers
        if self.ex is None:
            containers.ensure(); self.kept = self.dir + '_kept'; os.makedirs(self.kept, exist_ok=True)
            self._env = os.environ.get(containers.KEEP_ENV); os.environ[containers.KEEP_ENV] = self.kept        # (the workers are forked with it)
            self.ex = ProcessPoolExecutor(max(1, self.J))
        res = [None] * len(jobs)
        try:
            futs = {self.ex.submit(evaluate, j): i for i, j in enumerate(jobs)}
            for f in as_completed(futs):
                i = futs[f]; res[i] = f.result()
                if tick:
                    try: tick(i, res[i])
                    except Exception: pass
        except BrokenProcessPool:
            self._stop(); left = [i for i, r in enumerate(res) if r is None]
            for i, r in zip(left, search.pool([jobs[i] for i in left], self.J, fn=evaluate, tick=(lambda q, r_: tick(left[q], r_)) if tick else None)): res[i] = r
        return res

    def _stop(self):
        """End the worker processes of the session and remove the containers that stayed with them."""
        from .toolchain import containers
        if self.ex is not None:
            try: self.ex.shutdown(wait=True, cancel_futures=True)
            except Exception: pass
            self.ex = None
        if self.kept:
            try: containers.remove_kept(self.kept); shutil.rmtree(self.kept, ignore_errors=True)
            except Exception: pass
            if getattr(self, '_env', None) is None: os.environ.pop(containers.KEEP_ENV, None)
            else: os.environ[containers.KEEP_ENV] = self._env
            self.kept = None

    def make_root(self, name, mods):
        """A copy of the base with the files of mods replaced (the pruned sources) -> its path."""
        root = '%s_%s' % (self.dir, name); shutil.rmtree(root, ignore_errors=True)
        os.makedirs(os.path.dirname(root), exist_ok=True); subprocess.run(['cp', '-al', self.base, root], check=True)
        for f, s in mods.items():
            e = _put(self.t, root, f, s)
            if e: shutil.rmtree(root, ignore_errors=True); raise NotIsolable('the line generator rejects the pruned %s: %s' % (f, e))
        if os.path.lexists(root + '/out'): shutil.rmtree(root + '/out')
        self.roots.append(root); return root

    def reference(self):
        """Compile the CU as it is: the reference object, and what the comparer says of the function against the original."""
        os.makedirs(self.dir, exist_ok=True); self.ref = self.dir + '/ref.o'
        shared = (self.refs or {}).get(self.cu)
        if shared and os.path.isfile(shared):                          # the CU was compiled for another function of this run: the same object
            shutil.copyfile(shared, self.ref); r = measure(core.orig(self.t), self.ref, self.fn); r.setdefault('sec', 0)
        else:
            r = self.run([self.job(self.base, keep=self.ref, rootkey='base')])[0]
            if self.refs is not None and 'error' not in r:
                keepo = '%s/work/%s/isoref_%s_%s_%d.o' % (SP, self.t, os.path.basename(self.base)[-10:], re.sub(r'\W+', '_', self.cu), os.getpid()); shutil.copyfile(self.ref, keepo); self.refs[self.cu] = keepo
        if 'error' in r: raise SystemExit('%s %s: the CU %s does not compile as it is: %s' % (self.t, self.fn, self.cu, r['error']))
        self.base_m = r; self.res['base'] = {k: r.get(k) for k in ('grade', 'd', 'bt', 'pool', 'dist', 'osize', 'rsize', 'sec')}
        full = None
        try:                                                           # the object of the full build (status copy), when there is one: the function must be the same there
            from . import status
            u = status.BYNAME.get(self.t)
            o = next((x for x in (status.objs_of(u) if u else ()) if os.path.basename(x)[:-2] == self.cu), None)
            if o and os.path.getmtime(o) >= max(os.path.getmtime(core.srcroot(self.t) + '/' + f) for f, _ in core.src_files(self.t)):
                y = _fn_row(o, self.ref, self.fn); fcmp.forget(o); full = bool(y is not None and y['grade'] == 'match')
        except Exception: full = None
        self.res['full_build'] = full                                 # True: the same bytes as in the full build's object; None: no fresh full build to compare with
        return r

    def isolate(self):
        """Find the first level whose function has the bytes of the reference -> the level; self.root is its copy."""
        levels = [self.want_level] if self.want_level else list(LEVELS)
        for lv in levels:
            try: mods, info = prune(self.F, self.ctx.fname, self.ctx.a, self.ctx.b, lv)
            except Exception as e: self.res['levels'].append(dict(level=lv, ok=False, why='pruning failed: %s: %s' % (type(e).__name__, str(e)[:120]))); continue
            if lv != 'unit' and not mods: self.res['levels'].append(dict(level=lv, ok=False, why='nothing to take out')); continue
            if lv == 'unit': self.root = self.base; self.rootkey = 'base'; self.res['levels'].append(dict(level=lv, ok=True, sec=self.base_m.get('sec'))); self.level = lv; self.info = info; self.pruned = {}; self.prefix = ''; return lv
            ko = '%s/%s.o' % (self.dir, lv); r = None; self.prefix = ''
            for prefix in ('', USED):                                  # a static function nothing kept refers to is not emitted: then it is marked `used` (on its own line: no line moves)
                m2 = dict(mods)
                if prefix:
                    L = (m2.get(self.ctx.fname) or self.F[self.ctx.fname]).split('\n'); L[self.ctx.a] = prefix + L[self.ctx.a]; m2[self.ctx.fname] = '\n'.join(L)
                try: root = self.make_root(lv + ('u' if prefix else ''), m2)
                except NotIsolable as e: r = dict(error=str(e)); break
                rk = lv + hashlib.sha1(json.dumps(sorted((f, hashlib.sha1(s.encode('utf-8', 'surrogateescape')).hexdigest()) for f, s in m2.items())).encode()).hexdigest()[:10]
                r = self.run([self.job(root, ref=self.ref, keep=ko, rootkey=rk)])[0]
                if 'not in the object' not in (r.get('error') or ''): self.prefix = prefix; mods = m2; break
            e = dict(level=lv, ok=bool(r.get('same')), kept=info['kept'], functions=info['functions'], sec=r.get('sec'))
            if self.prefix: e['used'] = True
            if 'error' in r: e['why'] = 'does not compile: %s' % r['error'][:200]
            elif not r.get('same'): e['why'] = _why_differs(self.ref, ko, self.fn)
            self.res['levels'].append(e)
            if e['ok']: self.root = root; self.rootkey = rk; self.level = lv; self.info = info; self.pruned = mods; return lv
        raise NotIsolable('; '.join('%s: %s' % (x['level'], x.get('why')) for x in self.res['levels']))

    def cpp(self, f):
        """Is source file f compiled as C++ (it is the source of a C++ CU, or is taken into the CU of the function, which is one)?"""
        c = core.cu_of_src(self.t, f); T = core.TARGETS[self.t]['cus']
        return core.tc(self.t).is_cxx(T.get(c if c in T else self.cu, ''))

    def control(self, Ns):
        """The hit rates of Ns at which the unchanged copy is the reference (modes split / control: compiled once each; mode
        neutral: all of them). Below 50 in mode split when the coarse points there already differed: none (not compiled)."""
        if self.cmode == 'neutral': return list(Ns)
        new = [N for N in Ns if N not in self.ctl and not (self.lowcut and N < 50)]
        if new:
            R = self.run([self.job(self.root, mods=self.base_mods, extra=(self.extra0 + ' ' + self.opt % N).strip(), ref=self.ref, rootkey=self.rootkey) for N in new], label='control (the unchanged function at each hit rate)')
            for N, x in zip(new, R):
                self.ctl[N] = bool(x.get('same'))
                if not self.ctl[N]: self.bad[N] = x.get('error') or 'differs'
        for N in Ns:
            if self.lowcut and N < 50 and N not in self.ctl: self.bad.setdefault(N, 'below 50 (left out with the coarse points there)')
        return [N for N in Ns if self.ctl.get(N)]

    def expectations(self, probs, coarse=None):
        """How a probability reaches the marked branches only -> 'neutral' | 'split' | 'control' | 'none'. The unchanged copy is
        compiled at the hit rates of coarse (default: all of probs) to decide; control() compiles further ones when they are
        needed. self.bad = the hit rates at which the unchanged copy already differs."""
        self.bad = {}; self.ctl = {}; self.lowcut = False; self.extra0 = ''; self.opt = EXPECT_OPT; self.cmode = 'none'
        C = list(coarse or probs)
        if self.mode == 'fixed': self.res['marked'] = dict(mode='none', why=self.why_fixed); return 'none'
        r = self.run([self.job(self.root, extra=NEUTRAL, ref=self.ref, rootkey=self.rootkey)])[0]
        if r.get('same'):
            self.extra0 = NEUTRAL; self.cmode = 'neutral'; self.res['marked'] = dict(mode='neutral'); return 'neutral'
        why_n = ('does not compile with the neutral macro: %s' % r['error'][:160]) if 'error' in r else 'the function changes when its own __builtin_expect are taken away (d%s against the reference): macros or header code it inlines predict branches of it' % r.get('ref_d')
        why_s = None
        if self.mode == 'patch':                                       # the compiler proper is at hand: a hit rate for the condition expected to be true alone
            ok_s, why_s = core.tc(self.t).marked_mode(core.TARGETS[self.t], self.cu)
            if ok_s:
                self.extra0 = SPLIT; self.opt = MARKED_OPT; self.cmode = 'split'
                ok = self.control(C); hi = [N for N in C if N >= 50] or C; okh = [N for N in hi if N in ok]
                if okh and len(okh) * 2 >= len(hi):
                    self.lowcut = hi is not C and any(N < 50 and N not in ok for N in C)        # (an unlikely-expectation whose condition is turned round: everything below 50 moves it)
                    self.res['marked'] = dict(mode='split', neutral=why_n, unstable=sorted(self.bad), valid=ok, low=not self.lowcut); return 'split'
                why_s = 'with the non-zero expectation apart the unchanged function still differs at %d of %d hit rates (an expectation of its own is of that kind, or taking the likely ones away changes it)' % (len(C) - len(ok), len(C))
                self.bad = {}; self.ctl = {}
        self.extra0 = ''; self.opt = EXPECT_OPT; self.cmode = 'control'
        ok = self.control(C)
        self.res['marked'] = dict(mode='control' if ok else 'none', neutral=why_n, unstable=sorted(self.bad), valid=ok)
        if why_s: self.res['marked']['split'] = why_s
        if not ok:
            self.cmode = 'none'; self.res['marked']['why'] = 'at every hit rate tried (%s) the unchanged function already differs from the reference: its own __builtin_expect move with the hit rate and cannot be told from a marked branch' % ', '.join(str(N) for N in C)
        return 'control' if ok else 'none'

    def predict(self):
        """Which statement marker the compiler of this CU can be given a probability for -> 'continue' | 'label' | None
        (self.pwhy says why not); self.ptab = {predictor: (index in its table, first match)}."""
        if not hasattr(self, 'pkind'):
            tc = core.tc(self.t); self.pkind, self.pwhy = tc.predict_mode(core.TARGETS[self.t], self.cu)
            self.ptab = tc.predictors(core.TARGETS[self.t], self.cu) if self.pkind else {}; self.pctl = {}; self.pbad = {}
            self.pindex = (self.ptab.get('continue' if self.pkind == 'continue' else 'hot label') or (None,))[0]
            self.res['statement'] = dict(kind=self.pkind, why=self.pwhy)
        return self.pkind

    def praw(self, side, u):
        """The hit rate the table entry must have so that the branch is taken u / 10000 of the time: "continue" is noted as not
        taken (the way into its block gets 10000 - hit rate), "hot label" as taken; a label behind the statement marks the way
        past the body."""
        return (BASE - u) if (self.pkind == 'continue') != (side == 'after') else u

    def popt(self, raw):
        return PREDICT_OPT % ('continue' if self.pkind == 'continue' else 'hot_label', raw)

    def pcontrol(self, raws):
        """The hit rates of raws at which the unchanged copy, compiled with the copy of the compiler proper, is the reference
        (compiled once each): a `continue` statement of the function - or of a function it takes in - is predicted by the same
        table entry and moves with it; no source has a label with the attribute hot."""
        new = [r for r in raws if r not in self.pctl]
        if new:
            R = self.run([self.job(self.root, mods=self.base_mods, extra=self.popt(r), ref=self.ref, rootkey=self.rootkey) for r in new], label='control (the unchanged function with the copy of the compiler proper)')
            for r, x in zip(new, R):
                self.pctl[r] = bool(x.get('same'))
                if not self.pctl[r]: self.pbad[r] = x.get('error') or 'differs'
        return [r for r in raws if self.pctl.get(r)]

    def plain_copy(self, own=False):
        """A copy of the copy in which the `continue` statements of every function are plain jumps (plain_continues: the same
        control flow without the note for the predictor "continue") -> (root, rootkey, pruned {file: text}, the lines of the
        function under test, number of statements rewritten) | None when there is none. The statement marker of kind
        `continue` needs it for a function that has such statements itself or takes in a function that has. own: only the
        function under test is rewritten."""
        mods = {}; n = 0; L2 = None
        for f, text in self.F.items():
            cur = self.pruned.get(f) or text
            if 'continue' not in cur or (own and f != self.ctx.fname): continue
            L = cur.split('\n'); ch = 0
            try: sp = spans(L)
            except Exception: continue
            for h0, hk, hn, k, name, _ in sp:
                if own and not (h0 <= self.ctx.b and k >= self.ctx.a): continue
                N, c = plain_continues(L[hk:k + 1])
                if c: L[hk:k + 1] = N; ch += c
            if ch: mods[f] = '\n'.join(L); n += ch
        if not n: return None
        m2 = dict(self.pruned); m2.update(mods)
        try: root = self.make_root((getattr(self, 'level', None) or 'x') + ('c1' if own else 'c'), m2)
        except NotIsolable: return None
        own = (m2.get(self.ctx.fname) or self.F[self.ctx.fname]).split('\n')[self.ctx.a:self.ctx.b + 1]
        if self.prefix and own and own[0].startswith(self.prefix): own[0] = own[0][len(self.prefix):]
        rk = (self.rootkey or '') + ('c1' if own else 'c') + hashlib.sha1(json.dumps(sorted((f, hashlib.sha1(t_.encode('utf-8', 'surrogateescape')).hexdigest()) for f, t_ in mods.items())).encode()).hexdigest()[:10]
        return root, rk, m2, own, n

    def natural(self):
        """The probabilities the compiler itself gives the branches of the function as it is (the profile dump of one compile of
        the CU with the dump option of the toolchain) -> {line index into ctx.L: [dict(bb, comb, heur)]}; {} when there is no dump."""
        if self._nat is None:
            from . import probe
            try: self._nat = probe.predicted(self.t, self.fn, self.cu, self.ctx, core.line_map(self.t, self.ctx.fname, self.ctx.all)) or {}
            except BaseException: self._nat = {}
            self.res['jobs'] += 1
        return self._nat

    def inlined(self):
        """The functions of the sources that the function under test takes in (inlined): what its text - and the text of such a
        function - names, is defined in the sources and is not called by the function in the reference object
        -> [(name, file, first line, last line, index of the line with the opening brace)] (0-based lines of the file)."""
        calls = _calls_of(self.ref, self.fn) or {}
        def called(n): return any(c == n or fcmp.nclone(c) == n or re.search(r'(?<!\d)%d%s' % (len(n), re.escape(n)), c) for c in calls)      # (a C++ symbol holds the name behind its length)
        defs = collections.defaultdict(list)
        for f, text in self.F.items():
            L = (self.pruned.get(f) or text).split('\n')
            try: sp = spans(L)
            except Exception: sp = []
            for h0, hk, hn, k, name, _ in sp:
                if not (f == self.ctx.fname and h0 <= self.ctx.b and k >= self.ctx.a): defs[name.split('::')[-1]].append((name, f, h0, k, hk, L))
        out = []; seen = set(); todo = [self.ctx.L]
        while todo:
            names = _uses(todo.pop())
            for n in sorted(names):
                if n in seen or n not in defs or called(n): continue
                seen.add(n)
                for name, f, h0, k, hk, L in defs[n]: out.append((name, f, h0, k, hk)); todo.append(L[h0:k + 1])
        return out

    def close(self):
        if self._beat_stop is not None: self._beat_stop.set()
        self._stop()
        for r in self.roots: shutil.rmtree(r, ignore_errors=True)
        sweep(self.t)
        if not self.keep: shutil.rmtree(self.dir, ignore_errors=True)
        else:
            os.makedirs(self.keep, exist_ok=True)
            for f in os.listdir(self.dir) if os.path.isdir(self.dir) else ():
                shutil.copyfile(self.dir + '/' + f, self.keep + '/' + f)
            shutil.rmtree(self.dir, ignore_errors=True)

# ---------------------------------------------------------------- the grid: what is compiled, and what a row of cells says
def _hms(s):
    s = int(round(s)); return '%d:%02d' % (s // 60, s % 60) if s < 3600 else '%d:%02d:%02d' % (s // 3600, s // 60 % 60, s % 60)

def plan_lines(name, nkeys, nfirst, ncoarse, nall, whole, csec, J, both=False):
    """What a grid is going to cost, said before it starts -> progress lines. nkeys branches with a marker; nfirst / ncoarse /
    nall = the probabilities of the first pass, of the coarse list, of the whole list; whole: every branch at the whole list at
    once (--full, or a short list); csec = seconds of one compile (None: not known yet); both: the branches are measured with the
    second marker too. The first pass is certain; how much of the rest is compiled depends on how many branches move - the line
    gives the most there can be, and how to make the run smaller when that is hours."""
    t = lambda n: '' if not csec else ', about %s' % _hms(n * csec / max(1, J))
    k = 2 if both else 1; n1 = nkeys * (nall if whole else nfirst) * k; nmax = nkeys * nall * k
    if whole: L = ['  [isolate %s] grid plan: %d branch(es) x %d probabilities = %d compile(s)%s%s' % (name, nkeys, nall, n1, t(n1), ' at %.1f s a compile with -j %d' % (csec, J) if csec else '')]
    else:
        L = ['  [isolate %s] grid plan: %d branch(es); pass 1: %d compile(s) (%d probabilities each)%s; passes 2 and 3 only for the branches that move the function: up to %d more (%d probabilities of the coarse list, %d of the whole list)%s%s' % (
            name, nkeys, n1, nfirst, t(n1), nmax - n1, ncoarse, nall, (', at most' + t(nmax - n1)[1:]) if csec else '', ' - at %.1f s a compile with -j %d; what the cache holds costs nothing' % (csec, J) if csec else '')]
    if csec and nmax * csec / max(1, J) >= 3600: L.append('  [isolate %s] (hours at the most: `--branch LIST` takes some of the branches, `--probs 1,50,99` a short list - a run that is cut short goes on from the cache)' % name)
    return L

def _ranges(ps, allp):
    """[3, 5, 7, 20] within the list allp -> '3..7, 20' (neighbours of the list are joined; a value outside the list stands alone)."""
    out = []; idx = {p: i for i, p in enumerate(allp)}; run = []
    for p in sorted(ps):
        if run and p in idx and run[-1] in idx and idx[p] == idx[run[-1]] + 1: run.append(p)
        else:
            if run: out.append(run)
            run = [p]
    if run: out.append(run)
    return ', '.join('%g' % r[0] if len(r) == 1 else '%g..%g' % (r[0], r[-1]) for r in out)

def coarse_of(P):
    """The probabilities of the first passes: of a long list its two ends and the values nearest to COARSE (one in each stretch
    between the thresholds, both sides of 20 %); a list of up to 9 values is taken whole."""
    P = sorted(P)
    if len(P) <= 9: return list(P)
    out = [P[0], P[-1]]
    for c in COARSE:
        p = min(P, key=lambda x: (abs(x - c), x))
        if p not in out: out.append(p)
    return sorted(out)

def first_of(C):
    """The probabilities a branch is tried at before anything else: the two ends and the middle of the coarse list (a list of
    fewer than 5 values: all of it). A branch whose function is the same at all of them is not looked at any further - the ends
    of the list are among them because a branch that moves the function only when it is (almost) never or always taken is
    common (the compiler treats a branch below 2 % / above 98 % as predictable)."""
    C = sorted(C)
    return sorted({C[0], C[len(C) // 2], C[-1]}) if len(C) >= 5 else list(C)

def _dbt(r):
    """`d24 bt1` of one cell (pool when there is one): the figures of `recoder cmp -d` and of the status table."""
    if r is None: return 'd?'
    if r.get('dist') == 0: return 'match'
    return 'd%s bt%s' % (r.get('d'), r.get('bt')) + (' pool%s' % r['pool'] if r.get('pool') else '')

def natural_rows(brs, nat):
    """The predictions of the dump that belong to each branch: brs = the branches of the function (probe.branches), nat =
    Session.natural() -> {k: [dict(comb, heur, how, ignored), ...]}. The dump names a prediction by its line: with as many
    predictions on a line as it has conditions (or operands of its one condition) each gets its own, else every prediction
    of the line is a candidate (at most 4)."""
    by = collections.defaultdict(list); out = {}
    for b in brs:
        if not b.get('fn'): by[b['i']].append(b)
    for i, bs in by.items():
        wh = [b for b in bs if b['sub'] is None]; ops = [b for b in bs if b['sub'] is not None]
        for b in bs:
            ps = [x for q in range(b['i'], b.get('i2', b['i']) + 1) for x in nat.get(q, ()) if x.get('comb') is not None]
            if not ps: continue
            if 'i2' not in b:
                if b['sub'] is None and not ops and len(ps) == len(wh): ps = [ps[wh.index(b)]]
                elif b['sub'] is not None and len(wh) == 1 and len(ps) == len(ops): ps = [ps[ops.index(b)]]
            out[b['k']] = ps[:4]
    return out

def natural_of(brs, nat):
    """The probabilities, in whole per cent, at which an expression marker stands for what the compiler predicts anyway
    -> {k: [per cent, ...]} (at most 4 each, the likeliest first). A prediction that is no whole per cent is tried on both
    sides; when none gives the reference back the caller tries 100 - N (a condition the compiler turned round)."""
    out = {}
    for k, rows in natural_rows(brs, nat).items():
        ns = []
        for c in (x['comb'] for x in rows):
            for n in ([int(round(c))] if abs(c - round(c)) < 0.05 else [int(c), int(c) + 1]):
                n = min(99, max(1, n))
                if n not in ns: ns.append(n)
        out[k] = ns[:4]
    return out

def exact_units(row):
    """The probability of one prediction of the dump in 1/10000. The dump prints one decimal of a per cent; a first match is
    the hit rate of its predictor (a round figure of the table), anything else is put together from the predictors the dump
    lists the way the compiler does it (predict.c, combine_predictions_for_bb) - kept when it agrees with what was printed."""
    comb = row.get('comb'); heur = row.get('heur') or (); u = int(round(comb * 100))
    if row.get('how') == 'first match':
        w = [p for n, p in heur if (n, p) not in (row.get('ignored') or ())]
        return int(round(w[0] * 100)) if len(w) == 1 and abs(w[0] - comb) < 0.06 else u
    c = BASE // 2
    for n, p in heur:
        pr = int(round(p * 100)); d = c * pr + (BASE - c) * (BASE - pr)
        c = BASE // 2 if d == 0 else int(float(c) * pr * BASE / d + 0.5)
    return c if abs(c / 100.0 - comb) < 0.06 else u

def _n(x):
    """A probability in per cent as a number: whole where it is whole."""
    return int(round(x)) if abs(x - round(x)) < 1e-9 else round(float(x), 2)

def _num(s):
    try: return _n(float(s))
    except (TypeError, ValueError): return None

def judge(cells, valid, dist_now, natural=()):
    """What the cells of one branch say. cells = {probability: result of measure | dict(error)}, valid = the probabilities
    that count (the unchanged function is the reference there), natural = the probabilities at which the natural probability
    of the branch was tried (they are cells too). ->
      marker   neutral     at some probability the marked function has the bytes of the reference: the marker by itself changes
                           nothing, what the cells show is the probability
               changes     it never has: the marker changes the code whatever the probability (the operands of && / || are put
                           together another way, temporaries are numbered another way) - const says whether the probability
                           does anything on top of that
               unverified  it never has, the cells differ from each other and the natural probability could not be tried
               error       no cell compiled
      const    every cell is the same function                   same     the probabilities at which it is the reference
      match / best / best_at / moved   over the valid cells; for a marker that is not neutral they are what was measured with
               the marker (`with` carries them - and from_ref, how far the marked function is from the reference at the natural
               probability -, match / moved are empty: nothing of it is read as a probability)."""
    ok = [N for N in sorted(cells) if N in valid and 'error' not in cells[N]]
    if not ok: return dict(marker='error', const=False, same=[], match=[], best=None, best_at=[], moved=[], points=len(cells))
    sigs = {cells[N].get('sig') or (cells[N]['dist'], cells[N]['rsize'], cells[N].get('ref_d')) for N in ok}
    same = [N for N in ok if cells[N].get('same')]; best = min(cells[N]['dist'] for N in ok); at = [N for N in ok if cells[N]['dist'] == best]
    match = [N for N in ok if cells[N]['dist'] == 0]; moved = [N for N in ok if not cells[N].get('same')]
    e = dict(const=len(sigs) == 1, same=same, best=best, best_at=at, best_dbt=_dbt(cells[at[0]]), points=len(ok))
    if same: e.update(marker='neutral', match=match, moved=moved)
    else:
        tried = [N for N in natural if N in ok]
        e.update(marker='changes' if (e['const'] or tried) else 'unverified', match=[], moved=[], natural=tried,
                 **{'with': dict(match=match, best=best, best_at=at, best_dbt=e['best_dbt'], at_natural=_dbt(cells[tried[0]]) if tried else None, closer=best < dist_now,
                                 from_ref=min((cells[N].get('ref_d') or 0) for N in (tried or ok)) or None)})      # from_ref: instructions (d + bt) between the marked function and the reference, at the natural probability (else the least over the cells)
    return e

def pair_plan(rows, mode, named=False):
    """The pairs of branches to set together -> [(k1, k2, why)]. rows = the single results (dicts with k, marker, moved, best).
      named    the branches were named (--branch): every pair of them, whatever each does alone
      moving   the branches that move the function alone (it is not the same at every probability - also where the marker changes
               the code by itself: the row of such a pair says so), with each other
      lead     the branch that gets closest alone (the first of them) with every other branch - one that does nothing alone too
      auto     moving, then lead"""
    ks = [r['k'] for r in rows]
    if named: return [(a, b, 'named') for i, a in enumerate(ks) for b in ks[i + 1:]]
    out = []; seen = set()
    mv = [r for r in rows if (r.get('moved') if r.get('marker', 'neutral') == 'neutral' else (r.get('marker') in ('changes', 'unverified') and not r.get('const')))]      # the function is not the same at every probability
    if mode in ('auto', 'moving'):
        for i, x in enumerate(sorted(mv, key=lambda r: (r['best'], r['k']))):
            for y in sorted(mv, key=lambda r: (r['best'], r['k']))[i + 1:]:
                p = (min(x['k'], y['k']), max(x['k'], y['k'])); seen.add(p); out.append(p + ('moving',))
    if mode in ('auto', 'lead') and mv:
        lead = min(mv, key=lambda r: (r['best'], r['k']))
        for r in rows:
            if r['k'] == lead['k'] or r.get('marker') == 'error': continue
            p = (min(lead['k'], r['k']), max(lead['k'], r['k']))
            if p not in seen: seen.add(p); out.append(p + ('lead',))
    return out

class Grid:
    """The cells of one run: a setting at a probability, compiled once. A setting = ((branch number, marker), ...) with the
    marker 1 / 0 (the expression marker on the condition / on its negation), 'p' (the statement marker), 'cold' / 'hot' (a
    label at the two ends of the scale, compiled without a hit rate: probability None)."""
    def __init__(self, S, brs, P, C, full=False, P0=None, C0=None):
        self.S = S; self.brs = brs; self.by = {b['k']: b for b in brs}; self.P = P; self.C = C; self.full = full; self.R = collections.defaultdict(dict); self.text = {}; self.side = {}
        self.P0 = P0 or P; self.C0 = C0 or C                              # (the lists of a setting of statement markers only: the hit rates an expression marker cannot have do not bind it)
        self.place = {}                                                   # branch number -> the branch at whose body its statement marker stands (the last operand of a condition: the condition)
        own = {}
        def lines(f):
            if f not in own:
                L = (S.pruned.get(f) or S.F[f]).split('\n')
                if f == S.ctx.fname and S.prefix and L[S.ctx.a].startswith(S.prefix): L[S.ctx.a] = L[S.ctx.a][len(S.prefix):]
                own[f] = L
            return own[f]
        self.lines = lines

    def mods(self, key):
        """The files of a setting -> {file: text} | None (two of the conditions overlap, or a marker has no place)."""
        if key not in self.text:
            from . import probe
            S = self.S; byf = collections.defaultdict(list); m = {}
            def absolute(b):
                off = b.get('_a', S.ctx.a); a = dict(b, i=b['i'] + off)
                if 'i2' in b: a['i2'] = b['i2'] + off
                return a
            for k, d in key:
                b = self.by[k]; byf[b.get('file_src') or S.ctx.fname].append((absolute(b), d, absolute(self.place.get(k, b))))
            for f, sets in byf.items():
                L = self.lines(f)
                for n, (x, d, pl) in enumerate(sets):
                    for y, _, _ in sets[:n]:
                        if not ((y['i'], y['a']) >= probe._end(x) or probe._end(y) <= (x['i'], x['a'])): L = None
                # the last place of the text first, so that the places in front of it stay where they are: an expression marker stands at its condition, a statement marker behind the condition it belongs to
                for x, d, pl in sorted(sets, key=lambda z: probe._end(z[2]) if z[1] == 'p' else (z[0]['i'], z[0]['a']), reverse=True) if L is not None else ():
                    if d == 'p':
                        r = mark_stmt(L, pl, S.pkind, x['k'])
                        if r is None: L = None; break
                        L, self.side[x['k']] = r
                    elif d in ('hot', 'cold'): L = mark_label(L, x, d == 'hot', cpp=S.cpp(f))
                    else: L = mark(L, [(x, d)])
                    if L is None: break
                if L is None: m = None; break
                if f == S.ctx.fname and S.prefix: L[S.ctx.a] = S.prefix + L[S.ctx.a]
                m[f] = '\n'.join(L)
            self.text[key] = m
        return self.text[key]

    def opts(self, key, N):
        """The options of a setting at the probability N (per cent) -> text | None (two statement markers that need another hit
        rate of the one table entry, an expression marker at a probability that is no whole per cent)."""
        S = self.S; parts = []
        if self.mods(key) is None: return None
        if any(d in (1, 0) for k, d in key):
            if N != int(N): return None
            parts += [S.extra0, S.opt % int(N)]
        elif any(d in ('hot', 'cold') for k, d in key): parts.append(S.extra0)
        st = [k for k, d in key if d == 'p']
        if st:
            raws = {S.praw(self.side[k], int(round(N * 100))) for k in st}
            if len(raws) != 1 or not 0 < min(raws) < BASE: return None
            parts.append(S.popt(raws.pop()))
        return ' '.join(x for x in parts if x)

    def ok(self, key, Ns):
        """The probabilities of Ns a setting can be read at: the unchanged function is the reference with the hit rate an
        expression marker needs, and with the copy of the compiler proper a statement marker needs."""
        S = self.S
        if self.mods(key) is None: return []
        Ns = [N for N in Ns if self.opts(key, N) is not None]
        if any(d in (1, 0) for k, d in key): good = set(S.control([int(N) for N in Ns])); Ns = [N for N in Ns if int(N) in good]
        st = [k for k, d in key if d == 'p']
        if st:
            raw = {N: S.praw(self.side[st[0]], int(round(N * 100))) for N in Ns}; good = set(S.pcontrol(sorted(set(raw.values())))); Ns = [N for N in Ns if raw[N] in good]
        return Ns

    def lists(self, key):
        """(the coarse list, the whole list) of a setting."""
        return (self.C, self.P) if any(d in (1, 0) for k, d in key) else (self.C0, self.P0)

    def compile(self, todo, label):
        """todo = [(key, probability)] -> the cells are in self.R[key] (what is there already is not compiled again). Probability
        None: no hit rate is given (a label marker: the compiler's own setting)."""
        S = self.S; jobs = []; meta = []
        for key, N in todo:
            if N in self.R[key]: continue
            m = self.mods(key); x = self.opts(key, N) if (m is not None and N is not None) else (S.extra0 if N is None else None)
            if m is None or x is None: continue
            jobs.append(S.job(S.root, mods=m, extra=x.strip(), ref=S.ref, rootkey=S.rootkey)); meta.append((key, N))
        for (key, N), r in zip(meta, S.run(jobs, label=label, groups=[k for k, N in meta])): self.R[key][N] = r if r is not None else dict(error='no result')
        return len(jobs)

    def varies(self, key):
        c = [r for r in self.R[key].values() if 'error' not in r]
        return len({r.get('sig') or (r['dist'], r['rsize'], r.get('ref_d')) for r in c}) > 1 or (not c and bool(self.R[key]))

    def sweep(self, keys, label, budget=None):
        """The passes for the settings keys: the ends and the middle of the coarse list, the rest of it where the function is
        not the same at all three, the whole list where it is not the same at all coarse points. (full: the whole list at once.)
        -> compiles made; with a budget the passes stop when it is used up (the settings in the order given)."""
        n = 0
        def cut(todo):
            return todo if budget is None else todo[:max(0, budget - n)]
        if self.full: return self.compile(cut([(k, N) for k in keys for N in self.ok(k, self.lists(k)[1])]), label)
        Cv = {k: self.ok(k, self.lists(k)[0]) for k in keys}; F = sorted({N for k in keys for N in first_of(Cv[k])}) if any(Cv.values()) else []
        n += self.compile(cut([(k, N) for k in keys for N in first_of(Cv[k])]), '%s, pass 1 of 3 (%s %%)' % (label, ', '.join(map(str, F))))
        n += self.compile(cut([(k, N) for k in keys if self.varies(k) for N in Cv[k]]), '%s, pass 2 of 3 (the coarse list)' % label)
        mv = [k for k in keys if self.varies(k)]
        if mv: n += self.compile(cut([(k, N) for k in mv for N in self.ok(k, self.lists(k)[1])]), '%s, pass 3 of 3 (the whole list, %d of %d that move)' % (label, len(mv), len(keys)))
        return n

# ---------------------------------------------------------------- the commands
MARKERS = ('auto', 'stmt', 'expr', 'both')
def _cell(r):
    return dict(error=r['error'][:120]) if 'error' in r else dict(grade=r['grade'], d=r['d'], bt=r['bt'], pool=r['pool'], dist=r['dist'], rsize=r['rsize'], same=bool(r.get('same')), ref_d=r.get('ref_d') or 0, sig=r.get('sig'))

def run(t, fn, J=8, grid=False, probs=None, only=None, pairs=False, level=None, keep=None, out=print, max_pairs=4000, refs=None, full=False, inlined=False, fresh=False, progress=None, marker='auto', stay=True):
    """Isolate one function; with grid, sweep the probabilities of its branches. -> result dict.
    pairs: False | 'auto' | 'moving' | 'lead' (True = auto); full: every branch at every probability (no coarse pass first);
    inlined: the branches of the functions it inlines too; fresh: compile again what the cache holds; progress: where the
    progress lines go (a function of one string), None = nowhere; marker: 'auto' (the statement marker where the compiler
    proper is at hand and the branch has a place for it, else the expression marker), 'stmt' / 'expr' (the one only), 'both'
    (a branch that takes the statement marker is measured with the expression marker too, and what differs is said);
    stay: the worker processes and their containers stay for the whole run (False: a new set, and a container per compile)."""
    from . import probe
    S = Session(t, fn, J=J, out=out, keep=keep, level=level, refs=refs, fresh=fresh, progress=progress, stay=stay); res = S.res
    try:
        S.at('the reference compile of CU %s' % S.cu)
        b = S.reference(); S.at('the levels of pruning (closure, data, unit: one compile each)')
        out('%s %s [%s]  %s  orig=%s rec=%s%s   (%.1f s the CU)' % (t, res['name'], S.cu, b['grade'].upper(), b['osize'], b['rsize'], '  d%d bt%d' % (b['d'], b['bt']) if b['grade'] == 'diff' else '', b.get('sec') or 0))
        if res['full_build'] is False: out('  ! the function in the object of the full build (status copy) is not the function of this compile - the status copy is stale, or the build script compiles the CU another way')
        try: lv = S.isolate()
        except NotIsolable as e:
            res['isolated'] = False; res['why'] = str(e); out('  not isolable: %s' % e); return res
        res['isolated'] = True; res['level'] = lv
        for x in res['levels']:
            if x['ok']: out('  isolated at level %s: the function has the bytes of the reference%s' % (x['level'], ' - %d of %d function bodies kept, %.1f s a compile' % (x['kept'], x['functions'], x.get('sec') or 0) if x.get('functions') else ' (the whole CU, %.1f s a compile)' % (x.get('sec') or 0)))
            else: out('  level %s: no - %s' % (x['level'], x.get('why')))
        P0 = sorted(set(int(p) for p in (probs or PROBS) if 0 < int(p) < 100)); C0 = list(P0) if full else coarse_of(P0); P, C = P0, C0
        lsec = next((x.get('sec') for x in res['levels'] if x.get('ok') and x.get('sec')), None)
        if lsec and not S.csec: S.csec = lsec                             # (the pace before the first stretch: what the compile of the level took)
        S.at('the unchanged function at the hit rates (can a probability reach the marked branches only?)')
        m = S.expectations(P, C); mk = res['marked']; pk = S.predict() if marker != 'expr' else None
        if m == 'split' and S.lowcut and not probs: P = [p for p in P if p >= 50]; C = [p for p in C if p >= 50]       # (the default list: only where the unchanged function is the reference)
        if m == 'neutral': out('  marked branches only: yes - without its own __builtin_expect (%s) the function has the bytes of the reference; a hit rate moves the marked branch alone' % NEUTRAL)
        elif m == 'split': out('  marked branches only: yes, with a copy of the compiler proper that predicts a condition expected to be true apart (%s; the unlikely-expectations of the function keep their probability) - the unchanged function is the reference at %d of the %d hit rates tried first%s' % (
            SPLIT, len(mk['valid']), len(mk['valid']) + len(mk['unstable']), '' if not mk['unstable'] else '; left out: %s%s' % (_ranges(mk['unstable'], C0), ' and with them everything below 50' if S.lowcut else '')))
        elif m == 'control': out('  marked branches only: at %d of the %d hit rates tried first - %s. Unchanged at: %s; already different (left out, nothing is read from them): %s%s' % (len(mk['valid']), len(mk['valid']) + len(mk['unstable']), mk['neutral'], _ranges(mk['valid'], C0), _ranges(mk['unstable'], C0),
                                                                                                                                                                  ' [%s]' % mk['split'] if mk.get('split') else ''))
        else: out('  marked branches only: no - %s' % (mk.get('why') or '') + ('; ' + mk['neutral'] if mk.get('neutral') else '') + ('; ' + mk['split'] if mk.get('split') else ''))
        if marker != 'expr':
            if pk: out('  statement marker: yes - %s; a copy of the compiler proper predicts the way into its block with a table entry of its own (no temporaries, the condition is not touched)' % (
                '`%s` at the head of what a condition guards' % PREDICT if pk == 'continue' else 'a label with the attribute hot at the head of what a condition guards (behind the statement where the body only leaves)'))
            else: out('  statement marker: no - %s' % S.pwhy)
        res['probs'] = P; res['coarse'] = C
        if not grid or (m == 'none' and not pk) or b['grade'] in ('match', 'align'):
            if grid and b['grade'] in ('match', 'align'): out('  the function already matches - nothing to sweep')
            return res
        ctx = S.ctx
        if pk == 'continue':                                            # the `continue` statements the function has itself (or takes in) are predicted by the same table entry: does the unchanged function stay the reference with the copy?
            raws = [S.praw('body', N * 100) for N in C0]; okc = S.pcontrol(raws)
            if len(okc) < len(C0):                                      # they are written as plain jumps in a copy of the copy (the note they leave says nothing as the compiler stands): is the function the reference there, with and without the copy of the compiler proper?
                for own_ in (True, False):                               # the function's own first; then, when it still moves, those of every function of the copy (it may take them in)
                    if len(okc) == len(C0): break
                    nc = S.plain_copy(own_)
                    if not nc: continue
                    keep_ = (S.root, S.rootkey, S.pruned, dict(S.pctl), dict(S.pbad), ctx.L); S.root, S.rootkey, S.pruned, L2 = nc[0], nc[1], nc[2], nc[3]; S.pctl.clear(); S.pbad.clear()
                    r0 = S.run([S.job(S.root, ref=S.ref, rootkey=S.rootkey)])[0]; ok2 = S.pcontrol(raws) if r0.get('same') else []
                    if len(ok2) > len(okc):
                        ctx.L = L2; okc = ok2; res['statement'].update(continues=nc[4])
                        out('  statement marker: %d `continue` statement(s) of %s are written as plain jumps in the copy (they would move with the table entry the marker uses; the function stays the reference - with the compiler as it is, and with the copy of the compiler proper at %d of %d hit rates)' % (
                            nc[4], 'the function' if own_ else 'the functions of the copy', len(ok2), len(C0)))
                    else: S.root, S.rootkey, S.pruned, S.pctl, S.pbad, ctx.L = keep_
            if len(okc) < len(C0):
                if 'hot label' in S.ptab:
                    S.pkind = pk = 'label'; S.pindex = S.ptab['hot label'][0]; S.pctl.clear(); S.pbad.clear(); res['statement'].update(kind='label', swapped=True)
                    out('  statement marker: with the copy of the compiler proper the unchanged function is the reference at %d of %d hit rates only - `continue` statements of a function it takes in move with the table entry; a label with the attribute hot is used instead (its predictor is read by no source)' % (len(okc), len(C0)))
                elif m == 'none' and len(okc) * 2 >= len(C0): out('  statement marker: with the copy of the compiler proper the unchanged function is the reference at %d of %d hit rates only (`continue` statements of a function it takes in move with the table entry) - the statement marker is read at those, nothing at the others' % (len(okc), len(C0)))      # (no expression marker to fall back on: better some hit rates than none)
                else:
                    S.pkind = pk = None; S.pwhy = 'with the copy of the compiler proper the unchanged function is the reference at %d of the %d hit rates tried: `continue` statements of its own, or of a function it takes in, move with the table entry' % (len(okc), len(C0))
                    res['statement'].update(kind=None, why=S.pwhy); out('  statement marker: not here - %s' % S.pwhy)
        if not pk and m == 'none': return res
        # ---- the branches: the function's own, and (inlined) those of the functions it takes in
        lm = core.line_map(t, ctx.fname, ctx.all)
        brs = probe.locate(ctx, probe.branches(ctx.L, ctx.ob), lm)
        if inlined:
            cal = S.inlined(); res['inlined'] = [dict(name=n, file=f, branches=0) for n, f, a_, b_, ob in cal]
            for q, (n, f, a_, b_, ob) in enumerate(cal):
                FL = (S.pruned.get(f) or S.F[f]).split('\n'); c2 = type('Fn', (), dict(t=t, fname=f, a=a_, b=b_, all=FL, L=FL[a_:b_ + 1]))
                try: more = probe.locate(c2, probe.branches(c2.L, ob - a_), core.line_map(t, f, FL))
                except Exception: more = []
                for x in more: x.update(k=len(brs), fn=n, file_src=f, _a=a_); brs.append(x)
                res['inlined'][q]['branches'] = len(more)
            out('  inlined: %s' % (', '.join('%s (%d branch(es))' % (x['name'], x['branches']) for x in res['inlined']) or 'the function takes in no function of the sources (what it names is called, or not defined there)'))
        if only: brs = [x for x in brs if x['k'] in only]
        G = Grid(S, brs, P, C, full, P0=P0, C0=C0); bd = b['dist']; t0 = time.time()
        # ---- which marker a branch gets: the statement marker where it has a place and the compiler's own first match for the branch does not stand in front of its predictor
        S.at('the profile dump of the CU (the probabilities the compiler gives the %d branch(es) itself: one compile)' % len(brs))
        nat = S.natural() if (pk or m != 'none') else {}; nrows = natural_rows(brs, nat); natp = natural_of(brs, nat); how = {}; note = {}; byk = {x['k']: x for x in brs}
        S.at('placing the markers of %d branch(es)' % len(brs))
        whole_of = {}; ops_of = collections.defaultdict(list)             # an operand -> the condition it stands in
        for x in brs:
            if x.get('sub'):
                w = next((y['k'] for y in reversed(brs) if y['k'] < x['k'] and not y.get('sub') and y.get('fn') == x.get('fn') and (y['i'], y['a']) <= (x['i'], x['a']) and probe._end(x) <= probe._end(y)), None)
                if w is not None: whole_of[x['k']] = w; ops_of[w].append(x)
        def one_test(w):
            """Does the compiler make one test of the condition w (the dump has no more predictions on its lines than conditions stand there)?"""
            n = sum(len(nat.get(q, ())) for q in range(w['i'], w.get('i2', w['i']) + 1)); c = sum(1 for y in brs if not y.get('sub') and not y.get('fn') and w['i'] <= y['i'] <= w.get('i2', w['i']))
            return bool(n) and n <= c
        def side_of(k, at):
            G.place[k] = at; G.text.pop(((k, 'p'),), None)
            return G.side.get(k) if G.mods(((k, 'p'),)) is not None else None
        def all_ways(op, side):
            """Does a statement marker on that side stand for every operand of a condition with the operator op? `a || b`: every
            operand leads into the body; `a && b`: every operand leads past it."""
            return (op == '||' and side == 'body') or (op == '&&' and side == 'after')
        for x in brs:
            k = x['k']; d = None
            if pk and not x.get('sub'):
                side = side_of(k, x); ops = ops_of.get(k)
                if side is None: note[k] = 'no place for a statement marker (a do-while, a body that only leaves in front of a label / an else / the end of its block, or a body whose end cannot be told)'
                elif ops and not x.get('fn') and not one_test(x) and not all_ways(ops[0]['sub'], side):
                    note[k] = 'a statement marker here stands for the last operand alone (#%d) - the expression marker gives every operand the probability' % ops[-1]['k']
                else: d = 'p'
            elif pk:
                w = byk.get(whole_of.get(k)); last = w is not None and probe._end(x) == probe._end(w)
                side = side_of(k, w) if (last and not one_test(w)) else None
                if side is not None and not all_ways(x['sub'], side): d = 'p'           # the last operand: the way into the body (&&) / past it (||) is its own
                else: note[k] = 'no place for a statement marker (an operand guards no block of its own)'
            if d == 'p':
                front = sorted({n for r in nrows.get(k, ()) if r.get('how') == 'first match' for n, p_ in r['heur'] if (n, p_) not in (r.get('ignored') or ()) and S.ptab.get(n, (999,))[0] < S.pindex})
                if front: d = None; note[k] = "the compiler's own first match for the branch (%s) stands in front of the statement marker's predictor" % ', '.join(front)
            if d is None and marker != 'stmt' and m != 'none': d = 1
            how[k] = d
        def cands(key):
            """The natural probabilities of the branch of a one-branch setting, as probabilities of the marker."""
            k, d = key[0]
            return [_n(exact_units(r) / 100.0) for r in nrows.get(k, ())] if d == 'p' else list(natp.get(k, ()))
        def measure(keys, label):
            """The passes, then the marker by itself: where no cell is the reference the marker is tried at the probability the
            compiler gives the branch anyway. -> {k: [the natural probabilities tried]}"""
            G.sweep(keys, label); tried = collections.defaultdict(list)
            need = [key for key in keys if not any(r.get('same') for r in G.R[key].values())]
            for rnd in (0, 1):
                todo = []
                for key in need:
                    if any(r.get('same') for r in G.R[key].values()): continue
                    for N in G.ok(key, [N if rnd == 0 else _n(100 - N) for N in cands(key)]):
                        if rnd == 0 and N not in tried[key[0][0]]: tried[key[0][0]].append(N)       # (the prediction itself; 100 - N is one more cell - a condition the compiler turned round - and proves nothing when it is not the reference either)
                        todo.append((key, N))
                G.compile(todo, '%s, the marker at the natural probability' % label + (' (the other direction)' if rnd else ''))
            mv = [key for key in need if G.varies(key)]
            if mv and not full: G.compile([(key, N) for key in mv for N in G.ok(key, G.lists(key)[1])], '%s, the whole list for %d more that move' % (label, len(mv)))
            return tried
        keys = [((x['k'], how[x['k']]),) for x in brs if how[x['k']] is not None]; ns = sum(1 for k in keys if k[0][1] == 'p')
        out('  grid: %d branch(es)%s, %s' % (len(brs), ' - %d with the statement marker, %d with the expression marker%s' % (ns, len(keys) - ns, ', %d with none' % (len(brs) - len(keys)) if len(keys) < len(brs) else '') if pk else '',
                                           '%d probabilities each ...' % len(P0) if full or C0 == P0 else
                                           'first at %s %% (of %d: %s), then at the whole list of %d where the function is not the same at all of them ...' % (', '.join(map(str, first_of(C0))), len(C0), ', '.join(map(str, C0)), len(P0))))
        for l in plan_lines(res['name'], len(keys), len(first_of(C0)), len(C0), len(P0), full or C0 == P0, S.csec, J, marker == 'both' and m != 'none'): S.say(l)      # (to the progress lines: with --json the line above is seen only at the end)
        S.at('the grid of %d branch(es)' % len(keys))
        tried = measure(keys, 'grid'); tried2 = {}
        if marker == 'both' and m != 'none':
            k2 = [((k[0][0], 1),) for k in keys if k[0][1] == 'p']
            if k2: tried2 = measure(k2, 'grid (the expression marker, to compare)')
        # ---- no copy of the compiler proper: a marker without temporaries at the two ends of the scale - a hot / cold label in the body (a compiler that takes --param builtin-expect-probability knows the attribute)
        lab = [x for x in brs if not pk and how[x['k']] == 1 and not x.get('sub') and S.mode == 'param' and not any(r.get('same') for r in G.R[((x['k'], 1),)].values())]
        if lab: G.compile([(((x['k'], w),), None) for x in lab for w in ('cold', 'hot')], 'label markers (never / always taken) where the marker changes the code')
        res['grid_sec'] = round(time.time() - t0, 1); res['branches'] = []; res['dist_now'] = bd; res['now'] = _dbt(b)
        for br in brs:
            k = br['k']; d = how[k]; key = ((k, d),); c = G.R[key] if d is not None else {}; e = dict(k=k, at=br['at'], line=br['line'], kind=br['kind'], cond=br['cond'], how={'p': 'stmt', 1: 'expr'}.get(d))
            if br.get('fn'): e['fn'] = br['fn']
            if k in note: e['note'] = note[k]
            if d == 'p': e['side'] = G.side.get(k)
            if k in whole_of: e['whole'] = whole_of[k]                  # an operand: the row of the condition it stands in
            if d is None: e.update(marker='none', const=False, same=[], match=[], best=None, best_at=[], moved=[], points=0)
            else: e.update(judge(c, set(c), bd, tried.get(k, ())))
            if nrows.get(k): e['natural_p'] = [_n(exact_units(r) / 100.0) for r in nrows[k]] if d == 'p' else natp.get(k)
            if d == 'p' and ((k, 1),) in G.R and G.R[((k, 1),)]:        # both markers: what the expression marker says of the same branch
                c2 = G.R[((k, 1),)]; x = judge(c2, set(c2), bd, tried2.get(k, ()))
                e['expr'] = dict(marker=x['marker'], const=x['const'], match=x['match'] or (x.get('with') or {}).get('match') or [], best=x['best'], best_dbt=x.get('best_dbt'), best_at=x['best_at'], cells={str(N): _cell(c2[N]) for N in sorted(c2)})
                e['expr']['agrees'] = bool(x['marker'] == e['marker'] == 'neutral' and x['match'] == e['match'] and x['best'] == e['best'])
            lb = {w: G.R[((k, w),)].get(None) for w in ('cold', 'hot') if None in G.R[((k, w),)]}
            if lb: e['label'] = {('never' if w == 'cold' else 'always'): (dict(error=r['error'][:120]) if 'error' in r else dict(grade=r['grade'], d=r['d'], bt=r['bt'], pool=r['pool'], dist=r['dist'], rsize=r['rsize'], same=bool(r.get('same')))) for w, r in lb.items()}
            e['errors'] = sorted(N for N in c if 'error' in c[N])
            e['cells'] = {str(N): _cell(c[N]) for N in sorted(c)}
            res['branches'].append(e)
        res['allprobs'] = sorted(set(P0) | {N for e in res['branches'] for N in map(_num, e['cells']) if N is not None})
        mk['unstable'] = sorted(S.bad); mk['valid'] = sorted(N for N in P0 if N not in S.bad)
        if pk: res['statement'].update(unstable=sorted(_n((BASE - r if pk == 'continue' else r) / 100.0) for r in S.pbad))
        tr = [e for e in res['branches'] if e['marker'] == 'neutral']
        res['summary'] = dict(branches=len(brs), trusted=len(tr), statement=sum(1 for e in res['branches'] if e['how'] == 'stmt'), changes=[e['k'] for e in res['branches'] if e['marker'] == 'changes'], unverified=[e['k'] for e in res['branches'] if e['marker'] == 'unverified'],
                              none=[e['k'] for e in res['branches'] if e['marker'] == 'none'],
                              match=[dict(k=e['k'], at=e['match'], how=e['how']) for e in tr if e['match']], closer=[dict(k=e['k'], best=e['best'], dbt=e['best_dbt'], at=e['best_at'], how=e['how']) for e in tr if not e['match'] and e['best'] < bd],
                              with_marker_match=[dict(k=e['k'], at=e['with']['match']) for e in res['branches'] if e['marker'] in ('changes', 'unverified') and e['with']['match']],
                              label_match=[dict(k=e['k'], at=[w for w, r in e['label'].items() if r.get('dist') == 0]) for e in res['branches'] if any(r.get('dist') == 0 for r in (e.get('label') or {}).values())],
                              disagree=[e['k'] for e in res['branches'] if e.get('expr') and not e['expr']['agrees']], compiles=res['jobs'])
        # ---- two branches at once
        if pairs:
            mode = 'auto' if pairs is True else pairs
            plan = pair_plan(res['branches'], mode, named=bool(only)); keys = []; why = {}
            for a_, b_, w in plan:
                da, db = how[a_], how[b_]
                if da is None or db is None: continue
                # the first at N, the second at N or - an expression marker only: the hit rate of a compile is one, and so is the entry of the table - at 100 - N (split: an expression marker of the other direction would keep the compiler's own hit rate)
                var = [((a_, da), (b_, db))] + ([((a_, da), (b_, 0))] if (db == 1 and m != 'split') else []) + ([((a_, 0), (b_, db))] if (da == 1 and db == 'p' and m != 'split') else [])
                for key in var:
                    if G.mods(key) is not None and G.ok(key, G.lists(key)[0]): keys.append(key); why[key] = w
            pairof = lambda key: (key[0][0], key[1][0])
            nall = len({pairof(k) for k in keys}); room = max(1, max_pairs // max(1, len(P0)))      # (a setting can take the whole list: so many settings fit for sure)
            dropped = len(keys) > room; keys = keys[:room]; npair = len({pairof(k) for k in keys})
            out('  pairs (%s): %d pair(s) of branches%s ...' % ('the named branches' if only else mode, npair, '' if not dropped else ' of %d - what %d compile(s) (--max-pairs) can take for sure, the closest first' % (nall, max_pairs)))
            S.say('  [isolate %s] pairs: %d setting(s) of %d pair(s) of branches, at most %d compile(s) (--max-pairs)%s - so far %d compile(s), %s elapsed' % (
                res['name'], len(keys), npair, max_pairs, '' if S.eta(1) is None else ', at most about %s' % _hms(S.eta(min(max_pairs, len(keys) * len(P0)))), S.ndone, _hms(time.time() - S.t0)))
            S.at('the pairs of branches')
            t0 = time.time(); n2 = G.sweep(keys, 'pairs', budget=max_pairs); rows = []
            for key in keys:
                c = {N: r for N, r in G.R[key].items() if 'error' not in r}
                if not c: continue
                best = min(r['dist'] for r in c.values()); at = [N for N in sorted(c) if c[N]['dist'] == best]
                alone = min([r['dist'] for k, d in key for r in G.R[((k, how[k]),)].values() if 'error' not in r] or [bd])
                rows.append(dict(a=key[0][0], b=key[1][0], opposite=0 in (key[0][1], key[1][1]), how='+'.join('stmt' if d == 'p' else 'expr' for k, d in key), why=why[key], match=[N for N in sorted(c) if c[N]['dist'] == 0], best=best, best_dbt=_dbt(c[at[0]]), best_at=at, points=len(c), alone=alone,
                                 trusted=all(next(e for e in res['branches'] if e['k'] == k)['marker'] == 'neutral' for k, d in key)))
            rows.sort(key=lambda r: (r['best'], r['a'], r['b'])); res['pairs'] = dict(rows=rows[:200], sec=round(time.time() - t0, 1), jobs=n2, mode='named' if only else mode, pairs=npair)
            if dropped: res['pairs']['cut'] = True; res['pairs']['of'] = nall
            res['summary']['pair_match'] = [dict(a=r['a'], b=r['b'], opposite=r['opposite'], how=r['how'], at=r['match'], trusted=r['trusted']) for r in rows if r['match']]
        return res
    finally:
        S.close()

def table(res):
    """The grid of a result as text lines."""
    L = []; P = res.get('allprobs') or res.get('probs') or []; bad = set((res.get('marked') or {}).get('unstable') or ())
    if 'branches' not in res: return L
    bd = res.get('dist_now'); now = res.get('now') or 'd%s' % bd
    L.append('  branch                                             probability (%% true) at which the function matches | else the smallest distance (now %s; d = instructions that differ, bt = branch targets, as `recoder cmp -d` and the status table count them)' % now)
    PA = P; anyst = any(e.get('how') == 'stmt' for e in res['branches'])
    if anyst: L.append('  (s = statement marker: no temporaries, the probability of the way into the guarded block - a copy of the compiler proper;  e = expression marker: __builtin_expect on the condition)')
    for e in res['branches']:
        w = '#%-2d %-7s %-9s %s%s' % (e['k'], e['at'], e['kind'], '[%s] ' % e['fn'] if e.get('fn') else '', e['cond'][:28]); mkr = e.get('marker', 'neutral'); dbt = e.get('best_dbt') or 'd%s' % e.get('best')
        P = sorted(N for N in map(_num, e.get('cells') or ()) if N is not None) or PA          # (neighbours are the probabilities this branch was compiled at)
        tag = {'stmt': 's', 'expr': 'e'}.get(e.get('how'), ' ') if anyst else ''
        if mkr == 'error': t = 'does not compile with the marker'
        elif mkr == 'none': t = 'no marker: %s' % (e.get('note') or 'no probability can be given to this branch here')
        elif mkr == 'neutral':
            if e['match']: t = 'MATCH at %s' % _ranges(e['match'], P)
            elif not e['moved']: t = 'does nothing (the function is the reference at every probability%s)' % (' tried: %d' % e['points'] if e.get('points') and e['points'] < len(PA) else '')
            elif e['best'] is not None and e['best'] < bd: t = 'closer: %s at %s' % (dbt, _ranges(e['best_at'], P))
            else: t = 'moves the function, never closer (best %s at %s)' % (dbt, _ranges(e['best_at'], P)[:40])
            if e['moved'] and not e['match']: t += '   changes at %s' % _ranges(e['moved'], P)[:60]
        else:
            wm = e.get('with') or {}; nat = e.get('natural') or []; fr = ', %d instruction(s) from the reference' % wm['from_ref'] if wm.get('from_ref') else ''
            if mkr == 'changes' and e.get('const'):
                t = 'marker changes the code (structure, not probability): %s at every probability tried (%d%s)%s - the probability of this branch does nothing' % (dbt, e.get('points') or 0, ', the natural %s %% among them' % '/'.join(map(str, nat)) if nat else '', fr)
            elif mkr == 'changes':
                t = 'marker changes the code (structure, not probability): the reference comes back at no probability, the natural %s %% (%s%s) included; with the marker: best %s at %s' % ('/'.join(map(str, nat)), wm.get('at_natural'), fr, dbt, _ranges(e['best_at'], P)[:40])
            else: t = 'not verified (marker or probability): the reference comes back at no probability tried and the natural probability of the branch %s; with the marker: best %s at %s' % (
                'is not known' if not e.get('natural_p') else '(%s %%) is none of the hit rates that can be given here' % '/'.join(map(str, e['natural_p'])), dbt, _ranges(e['best_at'], P)[:40])
            if wm.get('match'): t += '; MATCH with the marker at %s (marker and probability together - not counted)' % _ranges(wm['match'], P)
            if e.get('whole') is not None:
                pw = next((x for x in res['branches'] if x['k'] == e['whole']), None)
                t += '; the whole condition is #%d%s' % (e['whole'], '' if pw is None else (' (read as probability)' if pw.get('marker') == 'neutral' else ' (its marker changes the code too)'))
            lb = e.get('label')
            if lb:
                def lt(r): return 'does not compile' if 'error' in r else ('MATCH' if r['dist'] == 0 else ('the reference' if r.get('same') else ('d%s bt%s' % (r['d'], r['bt']) + (' - closer' if r['dist'] < bd else ''))))
                t += '; without temporaries (a cold / hot label in the body): never taken = %s, always taken = %s' % (lt(lb['never']) if 'never' in lb else '-', lt(lb['always']) if 'always' in lb else '-')
        if e.get('note') and mkr != 'none' and e.get('how') == 'expr': t += '   [expression marker: %s]' % e['note']
        x = e.get('expr')
        if x and not x.get('agrees'):                                   # both markers were compiled and do not say the same: the statement marker is the one without temporaries
            xt = ('MATCH at %s' % _ranges(x['match'], PA)) if (x['match'] and x['marker'] == 'neutral') else ('marker changes the code' + ('; MATCH with it at %s' % _ranges(x['match'], PA) if x['match'] else '; best %s at %s' % (x.get('best_dbt'), _ranges(x['best_at'], PA)[:30])) if x['marker'] != 'neutral' else
                  ('best %s at %s' % (x.get('best_dbt'), _ranges(x['best_at'], PA)[:30])))
            t += '   [the expression marker differs: %s]' % xt
        if e['errors']: t += '   (%d compile error(s))' % len(e['errors'])
        L.append(('  %-52s %s %s' % (w, tag, t)) if anyst else ('  %-52s %s' % (w, t)))
    P = PA
    if bad: L.append('  (hit rates %s are left out%s: the unchanged function already differs there)' % (_ranges(sorted(bad), sorted(set(P) | bad)), ' for the expression marker' if anyst else ''))
    sb = (res.get('statement') or {}).get('unstable')
    if sb: L.append('  (the statement marker is not read at %s: the unchanged function differs there with the copy of the compiler proper)' % _ranges(sb, sorted(set(P) | set(sb))))
    sm = res.get('summary')
    if sm:
        L.append('  read as probability: %d of %d branch(es) (the marked function is the reference at some probability)%s%s' % (sm['trusted'], sm['branches'],
                 '; marker changes the code: %d (%s)' % (len(sm['changes']), ', '.join('#%d' % k for k in sm['changes'][:24]) + (' ...' if len(sm['changes']) > 24 else '')) if sm['changes'] else '',
                 '; not verified: %d (%s)' % (len(sm['unverified']), ', '.join('#%d' % k for k in sm['unverified'][:24])) if sm['unverified'] else '') + ('; no marker: %d' % len(sm['none']) if sm.get('none') else '') + ('; with the statement marker: %d' % sm['statement'] if sm.get('statement') else ''))
        if sm.get('disagree'): L.append('  the two markers differ at: %s - the statement marker is the one that leaves the function as it is' % ', '.join('#%d' % k for k in sm['disagree']))
        own = {e['k']: sorted(N for N in map(_num, e.get('cells') or ()) if N is not None) or P for e in res['branches']}
        if sm['match']: L.append('  MATCH: ' + '; '.join('#%d at %s' % (x['k'], _ranges(x['at'], own.get(x['k'], P))) for x in sm['match']))
        if sm.get('label_match'): L.append('  MATCH with a label marker: ' + '; '.join('#%d %s taken' % (x['k'], ' / '.join(x['at'])) for x in sm['label_match']))
    pr = res.get('pairs')
    if pr and pr.get('rows') is not None:
        L.append('  two branches at once (the first at N %, the second at N % or - opposite - at 100 - N %)' + (': no pair could be made' if not pr['rows'] else ':') + (' [%d of %d pairs: --max-pairs]' % (pr.get('pairs') or 0, pr.get('of') or 0) if pr.get('cut') else ''))
        for r in pr['rows'][:12]:
            L.append('    #%d + #%d%s%s  %s%s' % (r['a'], r['b'], ' (opposite)' if r['opposite'] else '', ' [%s]' % r['how'] if r.get('how') and 'stmt' in r['how'] else '', ('MATCH at N = %s' % _ranges(r['match'], P)) if r['match'] else 'best %s at N = %s' % (r.get('best_dbt') or 'd%d' % r['best'], _ranges(r['best_at'], P)[:40]),
                                             ('' if r.get('trusted', True) else '   (a marker of the two changes the code by itself)') + ('   [alone: best d+bt %s]' % r['alone'] if r.get('alone') is not None and not r['match'] else '')))
    return L

def survey(t, funcs, J=8, out=print, probs=None, progress=None):
    """For each function: is it isolable, at which level, and can its marked branches be moved alone -> [dict]."""
    rows = []; refs = {}; t0 = time.time()
    for k, fn in enumerate(funcs):
        lines = []
        if progress and len(funcs) > 1:                              # one line a function: done / total, elapsed, time left at the pace so far
            el = time.time() - t0
            progress('  [isolate %s] function %d/%d: %s - %s elapsed%s' % (t, k + 1, len(funcs), fn[:60], _hms(el), ', about %s left' % _hms(el / k * (len(funcs) - k)) if k else ''))
        try: r = run(t, fn, J=J, grid=False, probs=probs, out=lines.append, refs=refs, progress=progress)
        except SystemExit as e: r = dict(target=t, func=fn, isolated=None, why=str(e))
        except Exception as e: r = dict(target=t, func=fn, isolated=None, why='%s: %s' % (type(e).__name__, str(e)[:160]))
        mk = (r.get('marked') or {})
        out('  %-44s %-14s %-9s %-8s %s' % (fn[:44], r.get('cu') or '', 'no' if not r.get('isolated') else r.get('level'), mk.get('mode') or '-',
                                           (r.get('why') or '')[:110] if not r.get('isolated') else ('; '.join('%s: %s' % (x['level'], (x.get('why') or '')[:70]) for x in r['levels'] if not x['ok']) + ((' | ' + (mk.get('neutral') or mk.get('why') or '')[:90]) if mk.get('mode') != 'neutral' else ''))))
        rows.append(r)
    for o in refs.values():
        try: os.unlink(o)
        except OSError: pass
    return rows
