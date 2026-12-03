"""Pattern library: generators of variants that rewrite the text of a function (list of .src lines) by regex / line.
New pattern: register a gen(ctx) function with the @pattern('name') decorator and add cause and evidence to knowledge/patterns.toml.
gen(ctx) yields Variant objects. Variant.site is a stable tag for the position of the variant (a combination re-applies it by the same tag)."""
import re
from .srctext import find_func, _strip, _nocomment, local_names

# The docstrings describe the mechanism with neutral examples; confirmed-case counts and toolchains are in knowledge/patterns.toml.
PATTERNS = {}
OPTIONS = {}        # per-pattern project options ([patterns.<name>] of recoder.toml - filled in by core)
MAXSITE = 10

def pattern(name):
    def deco(f): PATTERNS[name] = f; return f
    return deco

class Variant:
    def __init__(self, pat, site, lines=None, other=None, gsubs=None, risky=False):
        self.pat = pat; self.site = site; self.lines = lines      # new lines of the function (None = unchanged)
        self.other = other or []    # [(file, function name, new lines)]  replace another function (e.g. an inline helper)
        self.gsubs = gsubs or []    # [(regex, replacement)] applied to the text 'outside this function' of every src file (prototypes and the like)
        self.risky = risky          # a variant that may change the meaning (a human checks before adoption)
    @property
    def name(self): return '%s@%s' % (self.pat, self.site)

class Ctx:
    def __init__(self, t, fn, name, fname, lines, a, b, files, is_cpp):
        self.t, self.fn, self.name, self.fname = t, fn, name, fname
        self.all = lines; self.a, self.b = a, b
        self.L = lines[a:b + 1]; self.files = files; self.is_cpp = is_cpp
        self.ob = next(i for i, l in enumerate(self.L) if '{' in _strip(l) and not l.startswith('@'))
        self.header = ' '.join(l.strip() for l in self.L[:self.ob + 1] if not l.startswith('@'))

def site(l, k=0):
    s = re.sub(r'\s+', ' ', l.strip())[:32]
    return re.sub(r'[^\w<>=!&|+*/()\[\]-]', '_', s) + ('#%d' % k if k else '')

def code_lines(ctx):
    """(index, line) of the body (after the opening { up to before the closing }) - @ lines skipped."""
    return [(i, l) for i, l in enumerate(ctx.L) if ctx.ob < i < len(ctx.L) - 1 and not l.startswith('@')]

def sites(gen):
    """Maximum number of sites per pattern."""
    def w(ctx):
        n = 0
        for v in gen(ctx):
            yield v; n += 1
            if n >= MAXSITE: return
    return w

def balanced(s, i):
    """Position of the matching ')' for s[i]=='('."""
    d = 0
    for j in range(i, len(s)):
        if s[j] == '(': d += 1
        elif s[j] == ')':
            d -= 1
            if d == 0: return j
    return -1

def if_cond(l):
    """Condition text and (start, end) of 'if (' - only when it closes on the same line."""
    m = re.search(r'\b(if|while)\s*\(', l)
    if not m: return None
    i = m.end() - 1; j = balanced(l, i)
    if j < 0: return None
    return l[i + 1:j], i + 1, j

def split_top(c, op):
    """Split at top-level op (&&, ||)."""
    parts = []; d = 0; cur = ''; i = 0
    while i < len(c):
        ch = c[i]
        if ch in '([': d += 1
        elif ch in ')]': d -= 1
        if d == 0 and c.startswith(op, i):
            parts.append(cur); cur = ''; i += len(op); continue
        cur += ch; i += 1
    parts.append(cur)
    return [p.strip() for p in parts]

TYPE = r'(?:const\s+)?(?:unsigned\s+int|unsigned\s+long|unsigned\s+char|unsigned\s+short|unsigned|signed\s+int|int|long|short|char|size_t|ssize_t|bool|_Bool|u?int\d+_t|double|float|E_\w+|struct\s+\w+|\w+_t)'

def params(header):
    m = re.search(r'\((.*)\)', header)
    if not m: return []
    r = []
    for p in m.group(1).split(','):
        p = p.strip()
        mm = re.match(r'(.*?)(\w+)\s*(\[\s*\w*\s*\])?$', p)
        if not mm or p in ('void', ''): continue
        ty, nm = mm.group(1).strip(), mm.group(2)
        r.append((ty, nm, '*' in ty or bool(mm.group(3))))
    return r

def rettype(header, name):
    m = re.match(r'^((?:static\s+|inline\s+|extern\s+)*)(.*?)\s*(\**)\s*\b%s\s*\(' % re.escape(name), header)
    return (m.group(1), m.group(2).strip(), m.group(3)) if m else None

def insert_top(ctx, L, text):
    """Insert one line right after the opening { (into a blank line when there is one)."""
    L = list(L); i = ctx.ob + 1
    if i < len(L) - 1 and L[i].strip() == '' : L[i] = '\t' + text
    else: L.insert(i, '\t' + text)
    return L

def neg(c):
    c = c.strip()
    if not split_top(c, '&&')[1:] and not split_top(c, '||')[1:]:
        for a, b in (('==', '!='), ('!=', '=='), ('<=', '>'), ('>=', '<'), ('<', '>='), ('>', '<=')):
            m = re.match(r'^([^<>=!]+?)\s*%s\s*([^<>=]+)$' % re.escape(a), c)
            if m: return '%s %s %s' % (m.group(1).strip(), b, m.group(2).strip())
        if c.startswith('!') and re.match(r'^!\w+(\(.*\))?$', c): return c[1:]
    return '!(%s)' % c

# ======================================================================== patterns
@pattern('ret_type')
def p_ret_type(ctx):
    r = rettype(ctx.header, ctx.name)
    if not r or r[2]: return
    pre, ty, _ = r
    alts = {'int': ['unsigned int', 'bool', 'long', 'void'], 'unsigned int': ['int', 'bool'], 'bool': ['int', 'unsigned int'],
            '_Bool': ['int', 'unsigned int'], 'long': ['int'], 'void': ['int'], 'char': ['int', 'bool']}.get(ty, [])
    for alt in alts:
        a2 = '_Bool' if (alt == 'bool' and not ctx.is_cpp and not any('stdbool.h' in x for x in ctx.files.values())) else alt
        L = list(ctx.L)
        for i in range(ctx.ob + 1):
            L[i] = re.sub(r'\b%s(\s+\**\s*%s\s*\()' % (re.escape(ty), re.escape(ctx.name)), a2 + r'\1', L[i], 1)
        if alt == 'void':
            L = [re.sub(r'\breturn\s+[^;]+;', 'return;', l) if not l.startswith('@') else l for l in L]
        if alt == 'int' and ty == 'void':
            L[-1] = L[-1].replace('}', 'return 0; }', 1) if L[-2].strip() else L[-1]
        g = [(r'(?m)^(\s*(?:extern\s+)?(?:static\s+)?(?:inline\s+)?)%s(\s+\**\s*%s\s*\([^;{]*\)\s*;)' % (re.escape(ty), re.escape(ctx.name)), r'\g<1>%s\2' % a2)]
        yield Variant('ret_type', alt.replace(' ', '_'), L, gsubs=g, risky=alt == 'void')

@pattern('cmp_zero')
@sites
def p_cmp_zero(ctx):
    swaps = [(r'!=\s*0\b(?![.\dx])', ['< 0']), (r'(?<![<>=!])<\s*0\b(?![.\dx])', ['!= 0', '== -1']), (r'==\s*-1\b', ['< 0']),
             (r'!=\s*-1\b', ['>= 0']), (r'>=\s*0\b(?![.\dx])', ['!= -1']), (r'<=\s*0\b(?![.\dx])', ['< 0', '== 0'])]
    for i, l in code_lines(ctx):
        if not re.search(r'\b(if|while)\b|\?|return', l): continue
        for rx, alts in swaps:
            for k, m in enumerate(re.finditer(rx, l)):
                for alt in alts:
                    L = list(ctx.L); L[i] = l[:m.start()] + alt + l[m.end():]
                    yield Variant('cmp_zero', site(l, k) + ':' + m.group(0).replace(' ', '') + '>' + alt.replace(' ', ''), L, risky=True)

@pattern('dead_arg_check')
def p_dead_arg_check(ctx):
    """Put an argument check that vanishes after inlining into a blank line of a static (inline) helper called from the body (only frequencies change)."""
    body = '\n'.join(l for i, l in code_lines(ctx))
    callees = []
    for m in re.finditer(r'\b([A-Za-z_]\w*)\s*\(', body):
        n = m.group(1)
        if n in callees or n in ('if', 'while', 'for', 'switch', 'return', 'sizeof', ctx.name): continue
        callees.append(n)
    n_out = 0
    for cal in callees:
        for f, txt in ctx.files.items():
            if f.startswith('_'): continue
            L2 = txt.split('\n'); r = find_func(L2, cal)
            if not r: continue
            hdr = ' '.join(L2[r[0]:r[0] + 3])
            if not re.match(r'^\s*static\b', L2[r[0]]): break
            ps = params(hdr[:hdr.find('{')] if '{' in hdr else hdr)
            rt = rettype(' '.join(x.strip() for x in L2[r[0]:r[0] + 2]), cal)
            ret = 'return;' if rt and rt[1].endswith('void') and not rt[2] else ('return NULL;' if rt and rt[2] else 'return -1;')
            F = L2[r[0]:r[1] + 1]
            ob = next(i for i, l in enumerate(F) if '{' in _strip(l))
            blanks = [i for i in range(ob + 1, len(F) - 1) if F[i].strip() == '']
            ptrs = [p[1] for p in ps if p[2]]; ints = [p[1] for p in ps if not p[2] and re.search(r'\b(int|E_\w+|unsigned)\b', p[0])]
            checks = [('%s==NULL' % p, '%s == NULL' % p) for p in ptrs] + [('%s<0' % p, '%s < 0' % p) for p in ints]
            if len(checks) > 1: checks.append(('all', ' || '.join(c[1] for c in checks)))
            pos = blanks[:2] if blanks else [None]
            for c, expr in checks:
                for bi in pos:
                    G = list(F)
                    if bi is None:
                        j = ob + 1
                        while j < len(G) - 1 and (G[j].startswith('@') or re.match(r'\s*' + TYPE + r'\b[^(]*;', G[j])): j += 1
                        G.insert(j, '\tif (%s) %s' % (expr, ret))
                    else: G[bi] = '\tif (%s) %s' % (expr, ret)
                    yield Variant('dead_arg_check', '%s:%s:%s' % (cal, c, bi), None, other=[(f, cal, G)], risky=True)
                    n_out += 1
                    if n_out >= MAXSITE: return
            break

@pattern('uninit_local')
@sites
def p_uninit_local(ctx):
    for i, l in code_lines(ctx):
        m = re.match(r'^(\s*%s\s+\**\s*\w+)\s*=\s*(-?\d+|NULL|0x[0-9a-fA-F]+|-?\d+\.\d*)\s*([,;].*)$' % TYPE, l)
        if m:
            L = list(ctx.L); L[i] = m.group(1) + m.group(3)
            yield Variant('uninit_local', site(l), L, risky=True)

@pattern('buf_2d')
@sites
def p_buf_2d(ctx):
    for i, l in code_lines(ctx):
        for m in re.finditer(r'\bchar\s+(\w+)\s*\[\s*(\w+)\s*\](?!\s*\[)', l):
            nm = m.group(1); L = list(ctx.L)
            L[i] = l[:m.start()] + 'char %s[1][%s]' % (nm, m.group(2)) + l[m.end():]
            for j in range(i + 1, len(L) - 1):
                if L[j].startswith('@'): continue
                L[j] = re.sub(r'\b%s\b(?!\s*\[)' % nm, nm + '[0]', L[j])
                L[j] = re.sub(r'\b%s\s*\[' % nm, nm + '[0][', L[j])
            # use later on the same line
            yield Variant('buf_2d', nm, L)
        for m in re.finditer(r'\bchar\s+(\w+)\s*\[\s*1\s*\]\s*\[\s*(\w+)\s*\]', l):
            nm = m.group(1); L = list(ctx.L)
            L[i] = l[:m.start()] + 'char %s[%s]' % (nm, m.group(2)) + l[m.end():]
            for j in range(i + 1, len(L) - 1):
                if not L[j].startswith('@'): L[j] = re.sub(r'\b%s\s*\[\s*0\s*\]' % nm, nm, L[j])
            yield Variant('buf_2d', nm + ':to1d', L)

@pattern('copy_var')
@sites
def p_copy_var(ctx):
    """Copy variables: (1) the loop bound in a local copy (`n = cnt; for (..; i < n; ..)`) (2) a copy of a scalar parameter (`int y = y1;`)."""
    for i, l in code_lines(ctx):
        m = re.search(r'\bfor\s*\(([^;]*);\s*(\w+)\s*(<=?|!=)\s*([\w>.-]+(?:->\w+)?)\s*;', l)
        if m and not re.match(r'^-?\d+$|^[A-Z_0-9]+$', m.group(4)):
            for ty in ('unsigned int', 'int'):
                L = list(ctx.L)
                L[i] = l[:m.start()] + 'n_cp = %s; ' % m.group(4) + l[m.start():m.start(4)] + 'n_cp' + l[m.end(4):]
                L = insert_top(ctx, L, '%s n_cp;' % ty)
                yield Variant('copy_var', 'bound:' + site(l) + ':' + ty.split()[0], L)
    for ty, nm, ptr in params(ctx.header):
        if ptr or 'struct' in ty: continue
        uses = [i for i, l in code_lines(ctx) if re.search(r'\b%s\b' % nm, l)]
        if not uses: continue
        L = list(ctx.L)
        for i in uses: L[i] = re.sub(r'\b%s\b' % nm, nm + '_c', L[i])
        L = insert_top(ctx, L, '%s %s_c = %s;' % (ty, nm, nm))
        yield Variant('copy_var', 'param:' + nm, L)

def switches(ctx):
    """switch block: (switch line, variable, [(first line of the label, last line of the group, label text)], closing line)"""
    L = ctx.L; out = []
    for i, l in code_lines(ctx):
        m = re.search(r'\bswitch\s*\(\s*([\w>.\[\]-]+)\s*\)', l)
        if not m: continue
        d = 0; start = None; groups = []; j = i
        while j < len(L):
            s = _strip(L[j]) if not L[j].startswith('@') else ''
            if j == i: s = s[m.end():]
            if start is not None and d == 1 and re.match(r'^\s*(case\b.*?:|default\s*:)', s):
                groups.append([j, None, re.match(r'^\s*(case\b.*?:|default\s*:)', s).group(1)])
            for ch in s:
                if ch == '{':
                    d += 1
                    if start is None: start = j
                elif ch == '}': d -= 1
            if start is not None and d == 0: break
            j += 1
        if start is None or j >= len(L): continue
        for k, g in enumerate(groups): g[1] = (groups[k + 1][0] - 1) if k + 1 < len(groups) else j - 1
        if groups and L[j].strip() == '}': out.append((i, m.group(1), groups, j))
    return out

_LABEL = re.compile(r"\s*(?:case\b\s*((?:'(?:\\.|[^'\\])+'|::|[^:?'])+?)\s*:(?!:)|default\s*:)")
_JUMP = re.compile(r'(?:break|continue|return\b[^;]*|goto\s+\w+)\s*;$', re.S)
_GOTO_LABEL = re.compile(r'(?:^|[;{}])\s*(?!(?:case|default)\b)[A-Za-z_]\w*\s*:(?!:)')

def _stmts(s):
    """Statements of a statement list at its top level (s = code without comments and string contents): cut behind each `;` and
    behind each `}` that closes a block of the list -> list, or None when the brackets do not pair up or text is left over."""
    out = []; d = p = 0; cur = ''
    for ch in s:
        cur += ch
        if ch in '([': p += 1
        elif ch in ')]': p -= 1
        elif ch == '{': d += 1
        elif ch == '}':
            d -= 1
            if d == 0 and p == 0: out.append(cur.strip()); cur = ''
        elif ch == ';' and d == 0 and p == 0: out.append(cur.strip()); cur = ''
        if d < 0 or p < 0: return None
    return None if (cur.strip() or d or p) else out

def falls_through(s):
    """Can control run off the end of the statement list s (the body of a case: code without comments and string contents)?
    False only when that is certain - the last statement of the list is an unconditional break / continue / return / goto, by itself
    or as the last statement of a bare block. `if (c) break;`, `else return;`, a loop, a call that never returns, a body with a
    preprocessor line or one that is not read: True."""
    if re.search(r'^\s*#', s, re.M): return True
    st = _stmts(s)
    if st is None: return True
    st = [x for x in st if x != ';']
    if not st: return True
    last = st[-1]
    if last.startswith('{') and last.endswith('}'): return falls_through(last[1:-1])
    return not _JUMP.match(last)

def _no_switch(s):
    """s with the blocks of the switch statements in it cut out (their labels belong to them)."""
    while True:
        m = re.search(r'\bswitch\s*\(', s)
        if not m: return s
        j = balanced(s, m.end() - 1); k = s.find('{', j) if j >= 0 else -1
        if k < 0 or s[j + 1:k].strip(): return s[:m.start()] + s[m.end():]
        d = 0; e = len(s)
        for i in range(k, len(s)):
            if s[i] == '{': d += 1
            elif s[i] == '}':
                d -= 1
                if d == 0: e = i + 1; break
        s = s[:m.start()] + ' ' + s[e:]

def case_entries(ctx, sw):
    """How control reaches the body of each label group of a switch (sw = one row of switches()). Per group a dict:
      gs, ge   first / last line of the group          labs   its own labels, in order (the value text; None = default)
      col      end of the leading labels in line gs    text   its statements (comments and string contents blanked)
      empty    labels only                             falls  can control run on into the next group (falls_through)
      opaque   a label of this switch stands in the middle of the statements (not read)
      entry    the labels the body can be entered with: its own and, where the group above falls through, the entry labels of that
               group (`case 1: case 2:` stacked, or a body without a break in front) - None when they are not known (a goto label on
               the way in, an unread group above)
      before   the statements of the groups above that run before control falls into this body ([] when only labels lie on the way)"""
    si, var, groups, end = sw; L = ctx.L; out = []; prev = None
    gotos = bool(re.search(r'\bgoto\b', '\n'.join(_nocomment(L))))
    for gs, ge, lab in groups:
        l = L[gs]; pos = 0; labs = []
        while True:
            m = _LABEL.match(l, pos)
            if not m: break
            labs.append(m.group(1).strip() if m.group(1) is not None else None); pos = m.end()
        text = '\n'.join(_nocomment([' ' + l[pos:]] + list(L[gs + 1:ge + 1])))
        g = dict(gs=gs, ge=ge, col=pos, labs=labs, text=text, empty=not text.strip(), falls=falls_through(text),
                 opaque=not labs or bool(re.search(r'\b(case|default)\b', _no_switch(text))))
        if prev is not None and prev['falls']:
            known = prev['entry'] is not None and not prev['opaque'] and not (gotos and _GOTO_LABEL.search(prev['text']))
            g['entry'] = prev['entry'] + labs if known else None
            g['before'] = prev['before'] + ([] if prev['empty'] else [prev['text']])
        else: g['entry'] = list(labs); g['before'] = []
        out.append(g); prev = g
    return out

_CALL_KW = {'if', 'while', 'for', 'switch', 'return', 'sizeof', 'defined', 'case'}

def may_change(ctx, var, texts):
    """Can the statements in texts change the value of the expression var (the operand of a switch)? Yes when one of its names is
    assigned to, incremented or has its address taken there. Yes as well when there is a call or any assignment at all while var can
    be reached from elsewhere: it is anything but a parameter or local variable of the function, a reference parameter, or its
    address is taken somewhere in the function (a call or a store through a pointer cannot reach a plain local)."""
    T = '\n'.join(texts); sel = r'\s*(?:\[[^\]]*\]|\.\s*\w+|->\s*\w+)*\s*'; asg = r'(?:<<|>>|[-+*/%&|^])?=(?!=)'
    for n in set(re.findall(r'[A-Za-z_]\w*', var)):
        e = re.escape(n)
        if re.search(r'(?<![\w.>])%s\b%s%s' % (e, sel, asg), T): return True
        if re.search(r'(?:\+\+|--)\s*\(*\s*%s\b|(?<![\w.>])%s\b%s(?:\+\+|--)' % (e, e, sel), T): return True
        if re.search(r'(?<!&)&\s*\(*\s*%s\b' % e, T): return True
    plain = bool(re.match(r'[A-Za-z_]\w*$', var)) and var in local_names(ctx.L) and not any(nm == var and '&' in ty for ty, nm, _ in params(ctx.header)) \
        and not re.search(r'(?<!&)&\s*\(*\s*%s\b' % re.escape(var), '\n'.join(_nocomment(ctx.L)))
    if plain: return False
    return any(m.group(1) not in _CALL_KW for m in re.finditer(r'\b([A-Za-z_]\w*)\s*\(', T)) or bool(re.search(r'(?<![=!<>])' + asg, T)) or '++' in T or '--' in T

@pattern('dup_guard')
@sites
def p_dup_guard(ctx):
    """Duplicate guard that leaves no code: wrap the body of case K in `if (v == K) { ... }`, or a statement using argv[k] in `if (argc > k)`.
    The guard of a case body names every label the body can be entered with - `case 1: case 2: case 6: if (v == 1 || v == 2 || v == 6) {`
    for stacked labels, and the labels of the body above as well when that body runs on into this one (no break) - so it is true on
    every way in and the behaviour is unchanged. No variant where that cannot be said: `default` on the way in, a goto label on the
    way in, a label in the middle of the statements. risky when statements that run before a fall-through may change v.
    (A label without statements gets the empty guard `case 1: if (v == 1) { }` of its own label: nothing is guarded, any way in is fine.
    Whether the compiler folds a guard of several labels away as it does one label is for the comparison to show; the behaviour is the same.)"""
    for sw in switches(ctx):
        var = sw[1]
        for g in case_entries(ctx, sw):
            ent = g['labs'] if g['empty'] else g['entry']
            if g['opaque'] or ent is None or None in ent or any('...' in x for x in ent): continue
            vals = [x for k, x in enumerate(ent) if x not in ent[:k]]
            cond = ' || '.join('%s == %s' % (var, x if re.match(r"(-?\w+(::\w+)*|'(\\.|[^'\\])+')$", x) else '(%s)' % x) for x in vals)
            L = list(ctx.L); gs = g['gs']
            last = max(k for k in range(gs, g['ge'] + 1) if L[k].strip() and not L[k].startswith('@'))
            L[gs] = L[gs][:g['col']] + ' if (%s) {' % cond + L[gs][g['col']:]
            code = _strip(L[last]).rstrip()                      # the closing brace goes in front of a trailing // comment
            L[last] = L[last] + ' }' if len(code) >= len(L[last].rstrip()) else L[last][:len(code)] + ' }' + L[last][len(code):]
            yield Variant('dup_guard', 'case:' + re.sub(r'[^\w:.-]', '_', g['labs'][-1]), L, risky=bool(g['before']) and may_change(ctx, var, g['before']))
    if re.search(r'\bargc\b', ctx.header):
        for i, l in code_lines(ctx):
            m = re.search(r'\bargv\[(\d+)\]', l)
            if not m or re.match(r'\s*(if|for|while|switch|return|\}|else)\b', l) or not l.rstrip().endswith(';'): continue
            L = list(ctx.L); ind = re.match(r'\s*', l).group(0)
            L[i] = ind + 'if (argc > %s) ' % m.group(1) + l.strip()
            yield Variant('dup_guard', 'argc:' + site(l), L)

@pattern('switch_default')
@sites
def p_switch_default(ctx):
    for si, var, groups, end in switches(ctx):
        L = ctx.L
        closed = all(not e['falls'] for e in case_entries(ctx, (si, var, groups, end)))       # no group runs on into the next one (falls_through: certain only)
        dk = [k for k, g in enumerate(groups) if g[2].startswith('default')]
        if dk:
            k = dk[0]; g = groups[k]; blk = L[g[0]:g[1] + 1]
            body = [x for x in blk if x.strip() and not x.startswith('@')]
            if len(body) == 1 and re.match(r'\s*default\s*:\s*(break;)?\s*$', body[0]):
                N = list(L); N[g[0]:g[1] + 1] = [''] * (g[1] - g[0] + 1)
                yield Variant('switch_default', 'drop_empty@%d' % si, N, risky=True)
            if closed:
                rest = [x for j, x in enumerate(groups) if j != k]
                for where, order in (('first', [g] + rest), ('last', rest + [g])):
                    if order == groups: continue
                    N = list(L[:groups[0][0]])
                    for x in order: N += L[x[0]:x[1] + 1]
                    N += L[groups[-1][1] + 1:]
                    yield Variant('switch_default', '%s@%d' % (where, si), N)
        else:
            N = list(L); ind = re.match(r'\s*', L[groups[-1][0]]).group(0)
            N.insert(end, ind + 'default: break;')
            yield Variant('switch_default', 'add_empty@%d' % si, N)

@pattern('for_init_split')
@sites
def p_for_init_split(ctx):
    for i, l in code_lines(ctx):
        m = re.search(r'\bfor\s*\(\s*([\w>.-]+\s*=\s*[^;,]+);', l)
        if m and not re.match(r'\s*' + TYPE + r'\s', m.group(1)):
            L = list(ctx.L); L[i] = l[:m.start()] + m.group(1).strip() + '; for (;' + l[m.end():]
            yield Variant('for_init_split', 'split:' + site(l), L)
        m = re.search(r'\bfor\s*\(\s*;', l)
        if m:
            mm = re.search(r'([\w>.-]+\s*=\s*[^;]+);\s*$', l[:m.start()])
            if mm:
                L = list(ctx.L); L[i] = l[:mm.start()] + 'for (' + mm.group(1) + ';' + l[m.end():]
                yield Variant('for_init_split', 'join:' + site(l), L)
            else:
                # `x = e;` on the previous line
                j = i - 1
                while j > ctx.ob and (not ctx.L[j].strip() or ctx.L[j].startswith('@')): j -= 1
                mm = re.match(r'^\s*([\w>.-]+\s*=\s*[^;]+);\s*$', ctx.L[j])
                if mm:
                    L = list(ctx.L); L[i] = l[:m.start()] + 'for (' + mm.group(1) + ';' + l[m.end():]; L[j] = ''
                    yield Variant('for_init_split', 'joinprev:' + site(l), L)

@pattern('single_return')
def p_single_return(ctx):
    r = rettype(ctx.header, ctx.name)
    if not r: return
    ty = (r[1] + ' ' + r[2]).strip()
    rets = [(i, l) for i, l in code_lines(ctx) if re.search(r'\breturn\s+[^;]+;', l)]
    if ty.endswith('void') or len(rets) < 2 or 'goto out_' in '\n'.join(ctx.L): return
    for init in ('', ' = 0'):
        L = list(ctx.L)
        for i, l in rets: L[i] = re.sub(r'\breturn\s+([^;]+);', r'{ ret_ = \1; goto out_; }', l)
        # let the final return fall through unchanged
        li = rets[-1][0]
        if all(not x.strip() or x.startswith('@') for x in L[li + 1:-1]):
            L[li] = re.sub(r'\{ ret_ = ([^;]+); goto out_; \}', r'ret_ = \1;', L[li])
        L.insert(len(L) - 1, 'out_:\n\treturn ret_;'.replace('\n', ' '))
        L = insert_top(ctx, L, '%s ret_%s;' % (ty.replace('static ', ''), init))
        yield Variant('single_return', 'goto' + ('_init0' if init else ''), L)

@pattern('var_sign')
@sites
def p_var_sign(ctx):
    for i, l in code_lines(ctx):
        m = re.match(r'^(\s*(?:register\s+)?)(unsigned\s+int|unsigned\s+long|unsigned|int|long|size_t|ssize_t)(\s+)(?!\*)(\w+\b[^(]*;)', l)
        if not m or '*' in m.group(4).split('=')[0]: continue
        alt = {'int': ['unsigned int'], 'unsigned int': ['int'], 'unsigned': ['int'], 'long': ['unsigned long', 'int'],
               'unsigned long': ['long'], 'size_t': ['int', 'unsigned int'], 'ssize_t': ['int']}[re.sub(r'\s+', ' ', m.group(2))]
        for a in alt:
            L = list(ctx.L); L[i] = m.group(1) + a + m.group(3) + m.group(4) + l[m.end():]
            yield Variant('var_sign', site(l) + ':' + a.replace(' ', '_'), L)
    for i, l in code_lines(ctx):   # for (int i ...) declaration
        m = re.search(r'\bfor\s*\(\s*(unsigned\s+int|int)\s+', l)
        if m:
            a = 'int' if m.group(1).startswith('unsigned') else 'unsigned int'
            L = list(ctx.L); L[i] = l[:m.start(1)] + a + l[m.end(1):]
            yield Variant('var_sign', 'for:' + site(l) + ':' + a.replace(' ', '_'), L)

@pattern('zero_init')
@sites
def p_zero_init(ctx):
    for i, l in code_lines(ctx):
        m = re.match(r'^(\s*(?:%s|struct\s+\w+|\w+)\s+\w+(?:\s*\[\s*\w+\s*\])+)\s*;\s*$' % TYPE, l) or \
            re.match(r'^(\s*struct\s+\w+\s+\w+)\s*;\s*$', l)
        if m:
            L = list(ctx.L); L[i] = m.group(1) + ' = {0,};'
            yield Variant('zero_init', 'add:' + site(l), L)
            nm = re.search(r'(\w+)\s*(?:\[[^\]]*\]\s*)*$', m.group(1)).group(1)
            for j in range(i + 1, len(ctx.L) - 1):
                if re.match(r'^\s*memset\s*\(\s*&?%s\s*,\s*0\s*,\s*sizeof\s*\(?\s*%s\s*\)?\s*\)\s*;\s*$' % (nm, nm), ctx.L[j]):
                    L2 = list(L); L2[j] = ''
                    yield Variant('zero_init', 'memset2init:' + nm, L2)
                    break
        m = re.match(r'^(.*?)\s*=\s*\{\s*0\s*,?\s*\}\s*;(.*)$', l)
        if m:
            L = list(ctx.L); L[i] = m.group(1) + ';' + m.group(2)
            yield Variant('zero_init', 'drop:' + site(l), L, risky=True)
            nm = re.search(r'(\w+)\s*(?:\[[^\]]*\]\s*)*$', m.group(1)).group(1)
            ind = re.match(r'\s*', l).group(0)
            L2 = list(L); L2[i] = L2[i] + ' memset(%s, 0, sizeof(%s));' % (nm, nm)
            yield Variant('zero_init', 'init2memset:' + nm, L2)
        if re.search(r'=\s*\{\s*0\s*\}', l) or re.search(r'=\s*\{\s*0\s*,\s*\}', l):
            L = list(ctx.L)
            L[i] = re.sub(r'=\s*\{\s*0\s*\}', '= {0,}', l) if re.search(r'=\s*\{\s*0\s*\}', l) else re.sub(r'=\s*\{\s*0\s*,\s*\}', '= {0}', l)
            if L[i] != l: yield Variant('zero_init', 'form:' + site(l), L)

def blocks_if_else(ctx):
    """List of K&R `if (C) {` ... `} else {` ... `}` (each line of exactly that shape)."""
    L = ctx.L; out = []
    for i, l in code_lines(ctx):
        m = re.match(r'^(\s*)(\}\s*else\s+)?if\s*\((.*)\)\s*\{\s*$', l)
        if not m or balanced(l, l.index('(', l.index('if'))) != l.rstrip().rindex(')'): continue
        d = 0; j = i; mid = None
        while j < len(L):
            s = _strip(L[j]) if not L[j].startswith('@') else ''
            for ch in s:
                if ch == '{': d += 1
                elif ch == '}': d -= 1
            if j > i and d == 1 and re.match(r'^\s*\}\s*else\s*\{\s*$', L[j]) and mid is None: mid = j
            if d == 0 and j > i: break
            if mid is not None and d == 0: break
            j += 1
        if mid is not None and j < len(L) and L[j].strip() == '}': out.append((i, mid, j, m.group(1), m.group(2) or '', m.group(3)))
    return out

@pattern('if_else_swap')
@sites
def p_if_else_swap(ctx):
    for i, mid, end, ind, pre, cond in blocks_if_else(ctx):
        L = ctx.L
        N = L[:i] + [ind + pre + 'if (%s) {' % neg(cond)] + L[mid + 1:end] + [ind + '} else {'] + L[i + 1:mid] + L[end:]
        yield Variant('if_else_swap', site(L[i]), N)

@pattern('cast_sizeof')
@sites
def p_cast_sizeof(ctx):
    for i, l in code_lines(ctx):
        for k, m in enumerate(re.finditer(r'\b([\w>.-]+(?:\s*\*\s*[\w>.-]+)*)\s*\*\s*4\b', l)):
            L = list(ctx.L); L[i] = l[:m.start()] + 'sizeof(unsigned int) * ' + m.group(1) + l[m.end():]
            yield Variant('cast_sizeof', 'mul4:' + site(l, k), L)
        for k, m in enumerate(re.finditer(r'\((unsigned\s+long|long|unsigned\s+int|unsigned|int)\)\s*(?=[\w(])', l)):
            alts = {'long': ['unsigned long', None], 'unsigned long': ['long', None], 'int': [None, 'unsigned int'],
                    'unsigned int': ['int', None], 'unsigned': ['int', None]}[re.sub(r'\s+', ' ', m.group(1))]
            for a in alts:
                L = list(ctx.L); L[i] = l[:m.start()] + ('(%s)' % a if a else '') + l[m.end():]
                yield Variant('cast_sizeof', 'cast:' + site(l, k) + ':' + str(a).replace(' ', '_'), L)
        for k, m in enumerate(re.finditer(r'(?<![\w)])(sizeof\s*\([^()]*\))', l)):
            if re.search(r'[<>]=?\s*$', l[:m.start()]) or re.match(r'\s*[<>]', l[m.end():]):
                L = list(ctx.L); L[i] = l[:m.start()] + '(int)' + m.group(1) + l[m.end():]
                yield Variant('cast_sizeof', 'intsizeof:' + site(l, k), L)

@pattern('cond_split')
@sites
def p_cond_split(ctx):
    """`if (A || B) S;` -> `if (A) S; if (B) S;`,  `if (A && B) S` -> `if (A) if (B) S` (without else)."""
    L = ctx.L
    for i, l in code_lines(ctx):
        c = if_cond(l)
        if not c or not l.lstrip().startswith('if'): continue
        cond, s, e = c; rest = l[e + 1:].strip()
        if rest and not rest.endswith(';'): continue
        stmt = rest if rest else None; j = i
        if not stmt:
            j = i + 1
            if j >= len(L) - 1 or not L[j].rstrip().endswith(';') or L[j].lstrip().startswith(('if', 'for', 'while', '{')): continue
            stmt = L[j].strip()
        nx = next((x for x in L[j + 1:] if x.strip() and not x.startswith('@')), '')
        if nx.lstrip().startswith('else'): continue
        ors = split_top(cond, '||'); ands = split_top(cond, '&&')
        if len(ors) > 1:
            N = list(L); pre = ''.join('if (%s) %s ' % (p, stmt) for p in ors[:-1])
            N[i] = l[:l.index('if')] + pre + 'if (%s)' % ors[-1] + (' ' + rest if rest else '')
            yield Variant('cond_split', 'or:' + site(l), N)
        elif len(ands) > 1:
            N = list(L)
            N[i] = l[:l.index('if')] + ' '.join('if (%s)' % p for p in ands) + (' ' + rest if rest else '')
            yield Variant('cond_split', 'and:' + site(l), N)

@pattern('operand_order')
@sites
def p_operand_order(ctx):
    """Operand order of a condition: `a || b` -> `b || a`, `x == y` -> `y == x`."""
    for i, l in code_lines(ctx):
        c = if_cond(l)
        if not c: continue
        cond, s, e = c
        for op in ('||', '&&'):
            ps = split_top(cond, op)
            if len(ps) > 1:
                N = list(ctx.L); N[i] = l[:s] + (' %s ' % op).join(reversed(ps)) + l[e:]
                yield Variant('operand_order', op + ':' + site(l), N, risky=True)
                break
        if len(split_top(cond, '||')) == 1 and len(split_top(cond, '&&')) == 1:
            m = re.match(r'^\s*([\w>.\[\]-]+)\s*(==|!=|<=|>=|<|>)\s*([\w>.\[\]-]+)\s*$', cond)
            if m:
                fl = {'==': '==', '!=': '!=', '<': '>', '>': '<', '<=': '>=', '>=': '<='}[m.group(2)]
                N = list(ctx.L); N[i] = l[:s] + '%s %s %s' % (m.group(3), fl, m.group(1)) + l[e:]
                yield Variant('operand_order', 'cmp:' + site(l), N)

@pattern('elseif_to_if')
@sites
def p_elseif_to_if(ctx):
    L = ctx.L
    for i, l in code_lines(ctx):
        m = re.search(r'\belse\s+if\b', l)
        if not m: continue
        prev = '\n'.join(x for x in L[max(ctx.ob, i - 4):i + 1] if not x.startswith('@'))
        if not re.search(r'\b(return|break|continue|goto)\b[^;]*;\s*\}?\s*(\}\s*)?else\s+if', prev): continue
        N = list(L); N[i] = l[:m.start()] + 'if' + l[m.end():]
        yield Variant('elseif_to_if', site(l), N, risky=True)

@pattern('delete_guard')
@sites
def p_delete_guard(ctx):
    for i, l in code_lines(ctx):
        m = re.search(r'\bif\s*\(\s*(\w+)\s*(?:!=\s*NULL\s*)?\)\s*((?:delete\s*(?:\[\])?|free\s*\()\s*\(?\s*\1\s*\)?\s*;)', l)
        if m:
            N = list(ctx.L); N[i] = l[:m.start()] + m.group(2) + l[m.end():]
            yield Variant('delete_guard', 'drop:' + site(l), N)
            continue
        m = re.match(r'^(\s*)((?:delete\s*(?:\[\])?\s*(\w+)|free\s*\(\s*(\w+)\s*\))\s*;)(.*)$', l)
        if m:
            v = m.group(3) or m.group(4)
            N = list(ctx.L); N[i] = m.group(1) + 'if (%s) ' % v + m.group(2) + m.group(5)
            yield Variant('delete_guard', 'add:' + site(l), N)

@pattern('assign_in_cond')
@sites
def p_assign_in_cond(ctx):
    L = ctx.L
    for i, l in code_lines(ctx):
        m = re.search(r'\bif\s*\(\s*\(\s*(\w+)\s*=\s*', l)
        if m:
            j = balanced(l, m.end() - len(m.group(0)) + m.group(0).index('(', 3))
            k = l.index('(', m.start() + 2) + 1
            inner_close = balanced(l, l.index('(', k))
            asg = l[l.index('(', k) + 1:inner_close]
            N = list(L); N[i] = l[:m.start()] + asg.strip() + '; if (' + m.group(1) + l[inner_close + 1:]
            yield Variant('assign_in_cond', 'split:' + site(l), N)
            continue
        m = re.match(r'^(\s*)(\w+)\s*=\s*(\w+\s*\(.*\))\s*;\s*$', l)
        if m:
            j = i + 1
            while j < len(L) - 1 and (not L[j].strip() or L[j].startswith('@')): j += 1
            mm = re.match(r'^(\s*(?:\}\s*else\s+)?if\s*\(\s*)%s\b' % m.group(2), L[j])
            if mm:
                N = list(L); N[j] = mm.group(1) + '(%s = %s)' % (m.group(2), m.group(3)) + L[j][mm.end():]; N[i] = ''
                yield Variant('assign_in_cond', 'join:' + site(l), N)
            # same line `x = f(); if (x ...)`
        m = re.match(r'^(\s*)(\w+)\s*=\s*(\w+\s*\(.*?\))\s*;\s*if\s*\(\s*\2\b(.*)$', l)
        if m:
            N = list(L); N[i] = m.group(1) + 'if ((%s = %s)' % (m.group(2), m.group(3)) + m.group(4)
            yield Variant('assign_in_cond', 'join1:' + site(l), N)

@pattern('final_return')
def p_final_return(ctx):
    L = ctx.L; r = rettype(ctx.header, ctx.name)
    if not r or r[1].endswith('void') and not r[2]: return
    k = len(L) - 2
    while k > ctx.ob and (not L[k].strip() or L[k].startswith('@')): k -= 1
    if re.match(r'^\s*return\s+(0|0\.0|-1)\s*;\s*$', L[k]):
        N = list(L); N[k] = ''
        yield Variant('final_return', 'drop', N, risky=True)
    elif not re.match(r'^\s*(return\b|\})', L[k]):
        N = list(L); N.insert(len(N) - 1, '\treturn 0;')
        yield Variant('final_return', 'add0', N, risky=True)

def _close_of(L, i):
    """Line number of the '}' matching the last '{' of L[i] (@ lines ignored)."""
    d = 0
    for j in range(i, len(L)):
        if L[j].startswith('@'): continue
        s = _strip(L[j])
        for ch in (s[s.rindex('{'):] if j == i else s):
            if ch == '{': d += 1
            elif ch == '}':
                d -= 1
                if d == 0: return j
    return -1

@pattern('check_hoist')
@sites
def p_check_hoist(ctx):
    """Move the check in the last `else { v = f(); if (check of v) { ... return ...; } }` of an if / else-if chain behind the chain
    (`else v = f();` + check). When the constants assigned in the other arms pass the check the meaning is the same -> VRP threads
    the constant paths past the check block, and the jump threading of a later joiner (block copies per constant path) does not
    happen. Conversely, a check that sits behind the chain is moved into the else."""
    L = ctx.L
    for i, l in code_lines(ctx):
        if not re.match(r'^\s*(\}\s*)?else\s*\{\s*$', _strip(l)): continue
        j = _close_of(L, i)
        if j < 0: continue
        body = [k for k in range(i + 1, j) if L[k].strip() and not L[k].startswith('@')]
        if len(body) < 3: continue
        m = re.match(r'^\s*(\w+)\s*=\s*[^;]+;\s*$', L[body[0]])
        if not m or not re.match(r'^\s*if\s*\(.*\b%s\b.*\{\s*$' % m.group(1), L[body[1]]): continue
        k = _close_of(L, body[1])
        if k != body[-1] or not any(re.search(r'\breturn\b', L[x]) for x in range(body[1], k)): continue
        N = list(L)
        s = N[i]; p = s.rindex('{'); N[i] = s[:p].rstrip() + s[p + 1:]
        N[j] = re.sub(r'\}\s*$', '', N[j], count=1) if _strip(N[j]).strip() == '}' else N[j]
        if N[j] == L[j]: continue
        yield Variant('check_hoist', 'out:' + m.group(1), N, risky=True)

@pattern('narrow_flag')
@sites
def p_narrow_flag(ctx):
    """Declare a flag variable of `int i, level, code = 0;` that only ever receives the constants 0/1 as `char` on its own (same line).
    A char flag ties the 0/1 PHI and a char field store (strb) into one value, which changes IRA priorities and registers
    (e.g. a lock flag that is copied into a char member)."""
    body = '\n'.join(l for _, l in code_lines(ctx))
    for i, l in code_lines(ctx):
        m = re.match(r'^(\s*)int\s+([^;()]+);(.*)$', l)
        if not m: continue
        names = [x.strip() for x in m.group(2).split(',')]
        for nm in names:
            if '=' in nm or '*' in nm or '[' in nm: continue
            if re.search(r'(\+\+|--)\s*%s\b|\b%s\s*(\+\+|--|[-+*/|&^]=)' % (nm, nm), body): continue   # loop variables excluded
            asg = re.findall(r'\b%s\s*=(?!=)\s*([^;]+);' % nm, body)
            if not asg or any(a.strip() not in ('0', '1') for a in asg): continue
            rest = [x for x in names if x != nm]
            for ty in ('char', 'unsigned char'):
                L = list(ctx.L)
                L[i] = m.group(1) + ('int %s; ' % ', '.join(rest) if rest else '') + '%s %s;' % (ty, nm) + m.group(3)
                yield Variant('narrow_flag', '%s:%s' % (nm, ty.replace(' ', '_')), L)

@pattern('blank_line')
@sites
def p_blank_line(ctx):
    """Delete one blank line between @N pins (the following line numbers drop by 1) - for differences in a log __LINE__ constant
    (mov #N vs ldr) and in the line table. The site tag is the next code line. First lines of blank runs (2+ lines) come first,
    then single blank lines from the end (up to MAXSITE)."""
    L = ctx.L
    cl = code_lines(ctx)
    blank = [i for i, l in cl if not l.strip()]
    dbl = [i for i in blank if i + 1 < len(L) and not L[i + 1].strip() and not L[i - 1].strip() == '']
    for i in dbl + [i for i in reversed(blank) if i not in dbl]:
        j = i + 1
        while j < len(L) and (not L[j].strip() or L[j].startswith('@')): j += 1
        if j >= len(L): continue
        N = list(L); del N[i]
        yield Variant('blank_line', 'del:' + site(L[j]), N)

@pattern('mask_test')
@sites
def p_mask_test(ctx):
    """Turn the range check `x > 0x3ffff` (2^k-1) / `x >= 0x40000` (2^k) into the bit test `x & ~0x3ffff`. When x is `y >> 1` just
    before, combine folds (y >> 1) & ~M into a test of the high bits of y (`lsrs r3, y, #k+1`) while the comparison form stays
    `cmp x, #2^k` (e.g. a channel-mask range check). For a signed x the meaning differs for negative values -> risky."""
    for i, l in code_lines(ctx):
        for m in re.finditer(r'\(\s*(\w+)\s*(>=|>)\s*(0x[0-9a-fA-F]+|\d+)\s*\)', l):
            c = int(m.group(3), 0)
            p = c + 1 if m.group(2) == '>' else c
            if p < 2 or p & (p - 1): continue
            N = list(ctx.L)
            N[i] = l[:m.start()] + '(%s & ~0x%x)' % (m.group(1), p - 1) + l[m.end():]
            yield Variant('mask_test', site(l) + ':' + m.group(1), N, risky=True)

@pattern('decl_order')
@sites
def p_decl_order(ctx):
    """The order of the names in a multi-declaration `int i, val, ret = 0;` (the DECL_UID order) changes the SSA default definitions and the IRA order (e.g. `int ret = 0, i, val;`)."""
    import itertools
    for i, l in code_lines(ctx):
        m = re.match(r'^(\s*(?:unsigned\s+|signed\s+)?(?:int|long|short|char|double|float)\s+)([^;()]+);(.*)$', l)
        if not m: continue
        names = [x.strip() for x in m.group(2).split(',')]
        if not 2 <= len(names) <= 4 or any('*' in x or '[' in x for x in names): continue
        for p in list(itertools.permutations(names))[1:]:
            N = list(ctx.L); N[i] = m.group(1) + ', '.join(p) + ';' + m.group(3)
            yield Variant('decl_order', '-'.join(re.match(r'\w+', x).group(0) for x in p), N)

def _arr2struct(L, tag='ioctl_arg2'):
    """When `T x[2];` (or an anonymous `struct { T ch, val; } x;`) of the function is used only as `x[0] =`, `x[1] =`, `ioctl(..., x)`:
    the lines in the form with a named file-scope struct (`struct tag x;`) and the type T; None otherwise."""
    body = '\n'.join(l for l in L if not l.startswith('@'))
    m = re.search(r'^\s*((?:unsigned\s+)?(?:long|int))\s+(\w+)\s*\[\s*2\s*\]\s*;', body, re.M)
    if m:
        ty, x = m.group(1), m.group(2)
        uses = re.findall(r'\b%s\b(\s*\[\s*\d\s*\]\s*=(?!=)|\s*\)|\s*\[\s*2\s*\]\s*;)' % x, body)
        if len(uses) != len(re.findall(r'\b%s\b' % x, body)) or not re.search(r'\bioctl\s*\([^;]*\b%s\s*\)' % x, body): return None
    else:
        m = re.search(r'^\s*struct\s*\{\s*((?:unsigned\s+)?(?:long|int))\s+ch,\s*val;\s*\}\s*(\w+)\s*;', body, re.M)
        if not m: return None
        ty, x = m.group(1), m.group(2)
    N = []
    for l in L:
        if l.startswith('@'): N.append(l); continue
        l = re.sub(r'\b%s\s+%s\s*\[\s*2\s*\]\s*;' % (re.escape(ty), x), 'struct %s %s;' % (tag, x), l)
        l = re.sub(r'\bstruct\s*\{[^}]*\}\s*%s\s*;' % x, 'struct %s %s;' % (tag, x), l)
        l = re.sub(r'\b%s\s*\[\s*0\s*\]\s*=' % x, '%s.ch =' % x, l)
        l = re.sub(r'\b%s\s*\[\s*1\s*\]\s*=' % x, '%s.val =' % x, l)
        l = re.sub(r'(\bioctl\s*\([^;]*,\s*)%s(\s*\))' % x, r'\1&%s\2' % x, l)
        N.append(l)
    return N, ty

@pattern('ioctl_struct')
def p_ioctl_struct(ctx):
    """Turn the argument `unsigned long arg[2]` of an inlined ioctl helper into a struct without an array. With -fstack-protector-strong
    an array is a phase-2 variable and cannot share a stack slot with phase-0 locals (`char *end` and the like) -> when, as in the
    original, such a local shares the slot of the argument and the 4-byte slot below it is unused, the argument is a struct. All such
    helpers of the file are changed together. The struct is a named file-scope type (on the same line, before the first helper) - an
    anonymous struct inside the function adds a DW_TAG_lexical_block per inlined copy and makes .debug_info / .debug_ranges larger
    than in the original."""
    called = set(re.findall(r'\b(\w+)\s*\(', '\n'.join(l for _, l in code_lines(ctx))))
    other = []; tag = 'ioctl_arg2'
    pre = tuple(OPTIONS.get('ioctl_struct', {}).get('helper_prefixes', ()))       # name prefixes of helpers to change even when they are not called (project setting)
    for f, txt in ctx.files.items():
        L = txt.split('\n'); first = None
        for nm in sorted(set(re.findall(r'^\w[\w\s\*]*?\b(\w+)\s*\([^;]*$', txt, re.M)), key=lambda n: (find_func(L, n) or (0,))[0]):
            if not nm.startswith(pre) and nm not in called: continue
            r = find_func(L, nm)
            if not r: continue
            res = _arr2struct(L[r[0]:r[1] + 1], tag)
            if not res: continue
            N, ty = res
            if first is None and 'struct %s {' % tag not in txt:
                first = nm; N = list(N); N[0] = 'struct %s { %s ch, val; }; ' % (tag, ty) + N[0]
            other.append((f, nm, N))
    if other and any(nm in called for _, nm, _ in other):
        yield Variant('ioctl_struct', 'helpers', None, other=other)

ORDER = list(PATTERNS)

@pattern('null_return')
@sites
def p_null_return(ctx):
    """Turn the return of `if (p == NULL) { ...; return p; }` into `return NULL;` (or the reverse). The value is the same, but the
    argument of the return PHI becomes a variable (the partition / register of p) versus the constant 0 (a register of its own),
    which changes the placement of the error block and the source register of `mov r0` (e.g. an allocation-failure path)."""
    for i, l in code_lines(ctx):
        m = re.search(r'\bif\s*\(\s*(?:(\w+)\s*==\s*NULL|NULL\s*==\s*(\w+)|!\s*(\w+))\s*\)', l)
        if not m: continue
        x = m.group(1) or m.group(2) or m.group(3)
        for j in range(i, min(i + 7, len(ctx.L) - 1)):
            lj = ctx.L[j]
            if lj.startswith('@'): continue
            for a, b in (('return %s;' % x, 'return NULL;'), ('return NULL;', 'return %s;' % x)):
                if a in lj:
                    N = list(ctx.L); N[j] = lj.replace(a, b, 1)
                    yield Variant('null_return', site(l) + ':' + ('NULL' if b == 'return NULL;' else x), N)
            if j > i and '}' in _strip(lj): break

@pattern('calloc_split')
@sites
def p_calloc_split(ctx):
    """`p = (T)calloc(N, 1); if (p == NULL) return ...;` -> `p = (T)malloc(N); if (p == NULL) return ...; memset(p, 0, N);`.
    The strlen pass of GCC 5 folds malloc+memset into calloc, so the call is the same (even with the NULL check in between), but the
    fold happens after ivopts and bb-reorder, so block frequencies and order of the earlier passes differ -> the placement of the
    NULL-return block changes (e.g. the error block right behind the main exit)."""
    L = ctx.L
    for i, l in code_lines(ctx):
        m = re.search(r'(\w+)\s*=\s*(\([^()]*\)\s*)?calloc\s*\(', l)
        if not m: continue
        a = m.end() - 1; b = balanced(l, a)
        if b < 0: continue
        args = split_top(l[a + 1:b], ',')
        if len(args) != 2: continue
        n = args[0] if args[1].strip() in ('1', 'sizeof(char)') else '%s * %s' % (args[0], args[1])
        p = m.group(1)
        for j in range(i + 1, min(i + 5, len(L) - 1)):
            lj = L[j]
            if lj.startswith('@') or not re.search(r'\bif\s*\(\s*(?:%s\s*==\s*NULL|!\s*%s|NULL\s*==\s*%s)\s*\)' % (p, p, p), lj): continue
            # find the last line of the if body: ';' on the same line / ';' on the next code line / brace block
            k = None
            if '{' in _strip(lj):
                for k2 in range(j, len(L) - 1):
                    if not L[k2].startswith('@') and '}' in _strip(L[k2]): k = k2; break
            elif _strip(lj).rstrip().endswith(';'): k = j
            else:
                k = next((k2 for k2 in range(j + 1, len(L) - 1) if not L[k2].startswith('@')), None)
                if k is not None and not _strip(L[k]).rstrip().endswith(';'): k = None
            if k is None: break
            N = list(L)
            N[i] = l[:m.start()] + '%s = %smalloc(%s)' % (p, m.group(2) or '', n) + l[b + 1:]
            N[k] = L[k] + ' memset(%s, 0, %s);' % (p, n)
            yield Variant('calloc_split', site(l), N)
            break

@pattern('mul_int_flip')
@sites
def p_mul_int_flip(ctx):
    """Unsigned `a * b` (plain names) -> `(unsigned int)((int)a * (int)b)`. The value (low 32 bits) is the same and the conversion
    statement creates a new SSA name, which flips the SSA-number ordering of GCC 5 (knowledge G5_ssa_operand_sort) and with it the
    register order of the mul (e.g. `x * y > LIMIT` with unsigned x, y)."""
    for i, l in code_lines(ctx):
        for k, m in enumerate(re.finditer(r'(?<![\w.>)\]])\b([A-Za-z_]\w*)\s*\*\s*([A-Za-z_]\w*)\b(?!\s*[\[(.])', l)):
            pre = l[:m.start()].rstrip()
            if pre.count('"') % 2: continue  # inside a string
            if pre and pre[-1] in '(,=<>+-?:':  # declarations (`T *p`) and the start of a statement are excluded
                N = list(ctx.L)
                N[i] = l[:m.start()] + '(unsigned int)((int)%s * (int)%s)' % (m.group(1), m.group(2)) + l[m.end():]
                yield Variant('mul_int_flip', site(l, k), N, risky=True)

@pattern('ucopy_iv_base')
def p_ucopy_iv_base(ctx):
    """When an int parameter P is used as `(P +- v) * w` (w unsigned), replace it by a copy `unsigned int uP = P;`. The value is the same
    (modulo 2^32); instead of an (unsigned) NOP conversion there is an SSA name, which flips the operand ordering of the IV base
    `P*w` (G5_ssa_operand_sort) -> the register order of the mul ahead of the loop (e.g. `unsigned int ucy = cy;` in a pixel loop)."""
    for ty, nm, ptr in params(ctx.header):
        if ptr or not re.match(r'^(signed\s+)?int$', ty.strip()): continue
        rx = r'\(\s*%s\s*([+-])' % nm
        uses = [i for i, l in code_lines(ctx) if re.search(rx, l)]
        if not uses: continue
        L = list(ctx.L)
        for i in uses: L[i] = re.sub(rx, r'(u%s \1' % nm, L[i])
        L = insert_top(ctx, L, 'unsigned int u%s = %s;' % (nm, nm))
        yield Variant('ucopy_iv_base', 'param:' + nm, L, risky=True)

@pattern('idx_to_ptrarith')
@sites
def p_idx_to_ptrarith(ctx):
    """`p = &a[expr];` -> `p = a + expr;` (same value). The association order of the address expression in GENERIC differs, which
    changes the operand order of the add (e.g. a row pointer `p = fb + (cy+y)*width + (cx-x)`)."""
    for i, l in code_lines(ctx):
        m = re.search(r'=\s*&\s*([A-Za-z_]\w*)\[(.+)\]\s*;', l)
        if not m or '?' in m.group(2) or ']' in m.group(2): continue
        N = list(ctx.L)
        N[i] = l[:m.start()] + '= %s + %s;' % (m.group(1), m.group(2)) + l[m.end():]
        yield Variant('idx_to_ptrarith', site(l), N)

@pattern('shift_mask_tmp')
@sites
def p_shift_mask_tmp(ctx):
    """Split the shift of `((x << N) & M)` into a copy `unsigned int t_sh = x << N;` (ahead of the statement on the same line). This
    stops fold from turning `(x<<8)&0xff00` into an (unsigned short) conversion (uxth) in GENERIC, so the and.w of the original stays
    (e.g. packing a register field). The declaration is put in front of the statement, so the meaning changes when the line is the
    body of an if/else without braces -> risky."""
    for i, l in code_lines(ctx):
        m = re.search(r'\(\s*([A-Za-z_]\w*)\s*<<\s*(\w+)\s*\)\s*&\s*(0x[0-9a-fA-F]+|\d+)', l)
        if not m: continue
        ind = re.match(r'^\s*', l).group(0)
        body = l[len(ind):]
        st = m.start() - len(ind)
        N = list(ctx.L)
        N[i] = ind + 'unsigned int t_sh = %s << %s; ' % (m.group(1), m.group(2)) + body[:st] + '(t_sh) & ' + m.group(3) + body[m.end() - len(ind):]
        yield Variant('shift_mask_tmp', site(l), N, risky=True)

def pure_expr(e):
    """Is it a pure comparison / logical expression: no function call (`name(`, except sizeof / casts), no assignment (=, +=, ... but not comparison operators), no ++/--, no comma."""
    e = re.sub(r'"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\'', '0', e)
    if '++' in e or '--' in e or ',' in e: return False
    if re.search(r'(?<![=!<>])=(?!=)|[-+*/%&|^]=|<<=|>>=', e): return False
    for m in re.finditer(r'\b([A-Za-z_]\w*)\s*\(', e):
        if m.group(1) in ('sizeof', 'defined'): continue
        if re.match(TYPE + r'$', m.group(1)): continue      # cast of the form (int)(x)
        return False
    return True

@pattern('dup_guard_ret')
def p_dup_guard_ret(ctx):
    """Repeat an early-return guard `if (C) return X;` once more after a later statement (a dead guard) - it only changes the estimated
    frequencies and with them the placement of the early-return block (ahead of the epilogue) and the comparison order of ifcombine.
    For an `A || B` guard a variant that repeats only B is produced as well (e.g. an argument check repeated after a formatting call)."""
    CL = code_lines(ctx); G = []
    for k, (i, l) in enumerate(CL):
        c = if_cond(l)
        if not c or not l.lstrip().startswith('if'): continue
        rest = l[c[2] + 1:].strip()
        if not rest and k + 1 < len(CL): rest = CL[k + 1][1].strip()
        m = re.match(r'^\{?\s*return\s+([^;]+);', rest)
        if not m: continue
        if not pure_expr(c[0]) or not pure_expr(m.group(1)): continue    # guards with a call, assignment or increment are not duplicated (the side effect would be repeated)
        G.append((i, c[0].strip(), m.group(1)))
        parts = split_top(c[0], '||')
        for p in parts[1:]: G.append((i, p, m.group(1)))
    n = 0
    for gi, (gpos, cond, rv) in enumerate(G[:3]):
        for i, l in CL:
            if i <= gpos + 1 or not l.rstrip().endswith(';') or re.match(r'\s*(return|if|else|for|while|\}|case|default)\b', l): continue
            if re.match(r'\s*' + TYPE + r'\s*\**\s*\w+(\[[^\]]*\])*\s*(=[^;]*)?;\s*$', l): continue
            wr = re.match(r'\s*\**\(?\s*(\w+)', l.split('=')[0]) if re.search(r'(?<![=!<>])=(?!=)|[-+*/%&|^]=|\+\+|--', l) else None
            kill = bool(wr) and wr.group(1) in re.findall(r'[A-Za-z_]\w*', cond)   # when the statement before changes a variable of the guard it is not a dead guard
            L = list(ctx.L); L[i] = l.rstrip() + ' if (%s) return %s;' % (cond, rv)
            yield Variant('dup_guard_ret', 'g%d:%s' % (gi, site(l)), L, risky=kill)
            n += 1
            if n >= 30: return

@pattern('fmt_nul')
def p_fmt_nul(ctx):
    """Append "\\0" to the format string of sprintf/snprintf - a string with an embedded NUL is not merged (.rodata.str) but placed in
    .rodata, and its address is formed as `add rX, rF, #off` relative to __FUNCTION__ (the "...%s\\0" idiom of some code bases)."""
    for i, l in code_lines(ctx):
        for m in re.finditer(r'\b(s?n?printf)\s*\(([^"]*?)"((?:[^"\\]|\\.)*)"', l):
            if m.group(3).endswith('\\0'): continue
            L = list(ctx.L); j = m.end() - 1
            L[i] = l[:j] + '\\0' + l[j:]
            yield Variant('fmt_nul', site(l), L)

@pattern('case_merge')
@sites
def p_case_merge(ctx):
    """Merge two neighbouring cases with the same body into one `case A: case B:` body (line count kept: removed lines become blank).
    With the cases merged ivopts turns i==0 into (i+1)==1 and keeps one IV as in the original. The meaning is unchanged (same body)."""
    for si, var, groups, end in switches(ctx):
        L = ctx.L; E = case_entries(ctx, (si, var, groups, end))
        for k in range(len(groups) - 1):
            (a0, a1, la), (b0, b1, lb) = groups[k], groups[k + 1]
            if _strip(L[a0]).strip() != la or _strip(L[b0]).strip() != lb: continue
            if E[k]['falls']: continue                           # (`if (c)` + `break;` as the last lines: the body ran twice before the merge, once after)
            body = lambda s, e: [x.strip() for x in L[s:e + 1] if x.strip() and not x.startswith('@')]
            ba, bb = body(a0 + 1, a1), body(b0 + 1, b1)
            if not ba or ba != bb or not re.match(r'(break|return\b.*);$', ba[-1]): continue
            ind = re.match(r'\s*', L[b0]).group(0)
            N = list(L[:a0 + 1]) + [ind + lb] + list(L[a0 + 1:a1 + 1]) + [''] * (b1 - b0) + list(L[b1 + 1:])
            yield Variant('case_merge', '%s+%s@%d' % (la.rstrip(':').replace(' ', ''), lb.rstrip(':').replace(' ', ''), si), N)

@pattern('struct_arr1')
@sites
def p_struct_arr1(ctx):
    """Turn a struct local without an array `struct T v;` into `struct T v[1];` (uses become v[0]) - with -fstack-protector-strong an
    array is a phase-2 variable, cannot share a stack slot with phase-0 locals of other blocks (the struct of an inlined helper and
    the like) and is placed up next to the canary. When the frame of the original is larger than the rebuilt one by the size of such
    a struct, the original declared an array. The meaning is unchanged (same size and accesses, &v -> v, sizeof as before)."""
    CL = code_lines(ctx)
    for i, l in CL:
        m = re.match(r'^(.*?\bstruct\s+\w+\s+)(\w+)\s*;(.*)$', l)
        if not m or '*' in m.group(1) or '(' in m.group(1): continue
        v = m.group(2)
        L = list(ctx.L); L[i] = m.group(1) + v + '[1];' + m.group(3)
        for j, x in CL:
            if j == i: continue
            y = re.sub(r'&\s*%s\b(?!\s*[\[.])' % v, '\x00', x)          # &v -> v (array name) - protected by a placeholder
            y = re.sub(r'(?<![\w.>])%s\b(?!\s*\[)' % v, v + '[0]', y).replace('\x00', v)
            y = re.sub(r'sizeof\s*\(\s*%s\[0\]\s*\)' % v, 'sizeof(%s)' % v, y)
            L[j] = y
        yield Variant('struct_arr1', v, L)


# patterns registered later are part of the default search as well
ORDER = list(PATTERNS)
