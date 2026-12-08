"""typesweep - the type variants of `recoder variants --types`: one declaration at a time gets another integer type of the same width.

Why: for the compiler `int`, `long`, `unsigned int` and `unsigned long` of a 32-bit target are four types of one size, and which
of them a variable (a return value, a parameter, a cast) has shows in the code although the values are the same - other
promotions, other folding, another choice of registers. The original source wrote one of them; a rebuilt source guesses. This module
makes, for the functions asked for, one variant per declaration site and alternative type:

  ret     the return type of the definition, together with its prototypes (the same file, headers, other sources that do not define
          a function of the name themselves; for Class::method the declaration inside that class)
  param   an integer parameter of the definition and of its prototypes - C only: in C++ the parameter types are part of the symbol
          name, the original's name says them
  local   a local declaration (static, const, register too) and the declaration of a for statement. A line that declares several
          variables gets the variants of the whole line (`all`) and, variable by variable, the variants that split it on its line
          (`int a, b, c;` -> `int a; long b; int c;` - the lines keep their numbers)
  cast    a cast `(int)x`, `static_cast<int>(x)` and the type of a `va_arg(ap, int)`

Pointers, references, function declarators and declarations that run over several lines are left alone (another pointee type is
another program, or none); `short`, `char`, `long double` are no partners. Which types are partners follows from the data model of
the target (the class of its original ELF): ILP32 - int = long, long long alone; LP64 - int alone, long = long long.
`to`: width = the other spelling of the same signedness (int <-> long), sign = the other signedness (int <-> unsigned int),
both (default) = the two, all = every other type of the width.
A variant that changes the signedness is marked (flip): the sign column of the table (signs.py) says whether the code still
compares, shifts and converts as the original does.

A function is named as in the source (f, Class::method), by its symbol, or as `file.c:f` when several files define the name.
Names: <function>.ret.<type>, <function>.arg.<name>.<type>, <function>.L<line>.<variable | all>.<type>, <function>.L<line>.cast_c<column>.<type>
- the line is the line of the source file (1 = the first), the type one of int uint long ulong llong ullong.
The edits are whole lines with as many neighbours as make the text unique in its file, taken byte for byte from the sources
(`raw`: no encoding or line-end translation) - a specification written by `--emit` loads as it is."""
import os, re
from . import core, srctext

TEXT = dict(i='int', u='unsigned int', l='long', ul='unsigned long', ll='long long', ull='unsigned long long')
LABEL = dict(i='int', u='uint', l='long', ul='ulong', ll='llong', ull='ullong')
SIGNED = ('i', 'l', 'll')
FLIP = dict(i='u', u='i', l='ul', ul='l', ll='ull', ull='ll')
WIDTH = dict(ilp32=dict(i=32, u=32, l=32, ul=32, ll=64, ull=64), lp64=dict(i=32, u=32, l=64, ul=64, ll=64, ull=64))
ALIAS = dict(ilp32=dict(size_t='u', ssize_t='i', uint32_t='u', int32_t='i', u_int32_t='u', uint64_t='ull', int64_t='ll'),
             lp64=dict(size_t='ul', ssize_t='l', uint32_t='u', int32_t='i', u_int32_t='u', uint64_t='ul', int64_t='l'))
KINDS = ('ret', 'param', 'local', 'cast')
TO = ('width', 'sign', 'both', 'all')
_KW = r'(?:unsigned|signed|long|int|short|char)'
_QUAL = r'(?:static|const|register|volatile)'
_PROTO_QUAL = r'(?:static|extern|inline|__inline__|__inline|virtual|const|explicit)'
NEAR = 3              # changed lines of one file that lie this close go into one edit

class SweepError(Exception): pass

def model(t):
    """Data model of target t by the class of its original: 'ilp32' (a 32-bit ELF) or 'lp64'."""
    try:
        with open(core.orig(t), 'rb') as h: head = h.read(5)
        return 'lp64' if head[:4] == b'\x7fELF' and head[4] == 2 else 'ilp32'
    except Exception: return 'ilp32'

def alternatives(cls, mdl='ilp32', to='both'):
    """The classes a declaration of class cls is varied to: [same signedness and width in another spelling, other signedness in the
    same spelling, other signedness in the other spelling], cut to what `to` asks for."""
    W = WIDTH[mdl]; s = cls in SIGNED
    partner = next((c for c in TEXT if c != cls and W[c] == W[cls] and (c in SIGNED) == s), None)
    flip = FLIP[cls]
    third = next((c for c in TEXT if c not in (cls, partner, flip) and W[c] == W[cls]), None)
    pick = dict(width=[partner], sign=[flip], both=[partner, flip], all=[partner, flip, third])[to]
    return [c for c in pick if c]

def type_rx(alias):
    names = '|'.join(sorted((re.escape(a) for a in alias), key=len, reverse=True))
    return re.compile(r'(?<![\w.>])(?:(?:%s\b\s*)+%s' % (_KW, (r'|(?<!:)(?:%s)\b' % names) if names else '') + ')')

def classify(text, alias):
    """Class of a type as written ('unsigned  int', 'long', 'size_t') or None when it is none of the integer types that have a partner."""
    w = text.split()
    if len(w) == 1 and w[0] in alias: return alias[w[0]]
    if not w or any(x in ('short', 'char') for x in w) or any(x not in ('unsigned', 'signed', 'long', 'int') for x in w): return None
    n = w.count('long')
    if n > 2 or w.count('int') > 1 or ('unsigned' in w and 'signed' in w): return None
    return (('u', 'ul', 'ull') if 'unsigned' in w else ('i', 'l', 'll'))[n]

_TOK = re.compile(r'''"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|//.*|/\*.*?\*/|/\*.*''')
def blank(lines):
    """The lines with comments, the contents of strings and character constants, pins (`@N`) and preprocessor lines turned into
    blanks - every character stays in its column, so a place found here is the place in the line itself."""
    out = []; inc = False; cont = False
    for l in lines:
        body = l.rstrip('\r'); tail = l[len(body):]
        if cont or (not inc and (body.startswith('@') or body.lstrip().startswith('#'))):
            cont = body.endswith('\\'); out.append(' ' * len(body) + tail); continue
        pre = ''
        if inc:
            j = body.find('*/')
            if j < 0: out.append(' ' * len(body) + tail); continue
            pre = ' ' * (j + 2); body = body[j + 2:]; inc = False
        st = [False]
        def rp(m):
            t = m.group(0)
            if t[0] in '"\'': return t[0] + ' ' * (len(t) - 2) + t[0] if len(t) >= 2 else t
            if t.startswith('/*') and not (len(t) >= 4 and t.endswith('*/')): st[0] = True
            return ' ' * len(t)
        out.append(pre + _TOK.sub(rp, body) + tail); inc = st[0]
    return out

def _close(s, i):
    """Index of the bracket that closes the one at s[i], or -1."""
    d = 0
    for k in range(i, len(s)):
        if s[k] in '([{': d += 1
        elif s[k] in ')]}':
            d -= 1
            if d == 0: return k
    return -1

def _top_split(s, sep=','):
    """[(start, end)] of the pieces of s between separators that are outside every bracket."""
    out = []; d = 0; a = 0
    for k, ch in enumerate(s):
        if ch in '([{': d += 1
        elif ch in ')]}': d -= 1
        if ch == sep and d == 0: out.append((a, k)); a = k + 1
    out.append((a, len(s))); return out

_PLAIN = re.compile(r'^\s*([A-Za-z_]\w*)\s*(?:\[[^\]]*\]\s*)*(?:=(?!=)[\s\S]*)?$')

class _File:
    def __init__(self, name, text):
        self.name = name; self.text = text; self.lines = text.split('\n'); self._b = None
    @property
    def code(self):
        if self._b is None: self._b = blank(self.lines)
        return self._b

def _name_rx(name):
    return r'\s*::\s*'.join(re.escape(x) for x in name.split('::'))

def find(F, name, t=None):
    """The definition of function `name` in the sources F = {file: text} -> (file, first line, last line) (0-based) or None; a
    source that is no header first."""
    for f in sorted(F, key=lambda f: (core.gen_name(t, f).endswith(('.h', '.hpp')) if t else f.replace('.src', '').endswith('.h'), f)):
        r = srctext.find_func(F[f].split('\n'), name)
        if r: return f, r[0], r[1]
    return None

def _is_cpp(t, f):
    cu = core.cu_of_src(t, f)
    return cu is None or core.TARGETS[t]['cus'].get(cu, '').endswith(('.cpp', '.cc', '.cxx'))

def _class_at(code, i):
    """Name of the class / struct whose body line i of a file lies in (by the nearest opening `class X {` / `struct X {` above that
    is not closed again), or None."""
    depth = 0
    for k in range(i, -1, -1):
        s = code[k]; depth += s.count('}') - s.count('{')
        if depth < 0:
            for q in range(k, max(-1, k - 3), -1):
                m = re.search(r'\b(?:class|struct)\s+([A-Za-z_]\w*)\b[^;]*$', code[q])
                if m: return m.group(1)
            depth = 0
    return None

def _prototypes(t, Fs, name, deffile, static):
    """The declarations `type name(parameters);` of a function -> [(file object, line, column of the bracket that opens the
    parameters, column of the one that closes them)]: the file of the definition, headers and the sources that do not define a
    function of the name themselves (a static function: its own file only). For Class::method the declaration inside that class."""
    parts = name.split('::'); base = parts[-1]; cls = parts[-2] if len(parts) > 1 else None; out = []
    rx = re.compile(r'(?<![\w~.>])%s\s*\(' % re.escape(base))
    for f, X in Fs.items():
        if f != deffile:
            if static: continue
            if core.cu_of_src(t, f) is not None and srctext.find_func(X.lines, name): continue
        C = X.code
        for i, s in enumerate(C):
            if base not in s: continue
            for m in rx.finditer(s):
                a = m.end() - 1; b = _close(s, a); pre = s[:m.start()].rstrip()
                if b < 0 or not re.match(r'\s*(?:const\s*)?(?:=\s*0\s*)?(?:__attribute__\s*\(\(.*\)\)\s*)?;', s[b + 1:]): continue      # one line, closed by a semicolon: a declaration
                q = re.search(r'([A-Za-z_]\w*)\s*::$', pre)
                if q: pre = pre[:q.start()].rstrip()
                if (q.group(1) if q else None) != cls and not (cls and not q and _class_at(C, i) == cls): continue                      # the method of another class / a free function of the name
                w = re.search(r'([A-Za-z_]\w*)$', pre)
                if not pre or pre[-1] in '=(,;{}!&|+-/?:<' or (w and w.group(1) in ('return', 'else', 'case', 'do', 'sizeof', 'new', 'delete', 'throw')): continue    # a call, not a declaration: no type stands in front of the name
                out.append((X, i, a, b))
    return out

def _ret_span(s, name_start, TY, alias):
    """The return type in front of the function name at s[name_start:] -> (start, end, class) or None (a pointer, a reference, no
    integer type with a partner)."""
    head = s[:name_start]; best = None
    for m in TY.finditer(head):
        if not head[m.end():].strip(): best = m
    if best is None: return None
    e = best.start() + len(best.group(0).rstrip()); c = classify(best.group(0), alias)
    if c is None or not re.match(r'^(?:\s*%s\b)*\s*$' % _PROTO_QUAL, head[:best.start()].split(';')[-1].split('}')[-1].split('{')[-1]): return None
    return best.start(), e, c

def _params(s, a, b, TY, alias):
    """The parameters between the brackets s[a] ... s[b] -> [(start, end, class | None, name | None)], one per parameter."""
    out = []; inner = s[a + 1:b]
    if not inner.strip() or inner.strip() == 'void': return out
    for x, y in _top_split(inner):
        p = inner[x:y]; m = TY.search(p); rec = (None, None, None, None)
        if m and re.match(r'^\s*(?:%s\s+)*$' % _QUAL, p[:m.start()]):
            rest = p[m.end():]; mm = re.match(r'^\s*([A-Za-z_]\w*)?\s*$', rest)
            if mm: rec = (a + 1 + x + m.start(), a + 1 + x + m.start() + len(m.group(0).rstrip()), classify(m.group(0), alias), mm.group(1))
        out.append(rec)
    return out

def _sites(X, a, b, TY, alias, kinds, fixed=None):
    """The declaration and cast sites in the body of a function (lines a .. b of file object X, the body from the line of its opening
    brace) -> [dict(kind, line, s, e (columns of the type), cls, what, split = None | dict(qs, end, parts[(text, kind, name)], quals))].
    fixed: a list (C++) that takes the names of the variables left alone because their address is taken (`&x` handed to something
    that wants a pointer to that very type: another type does not compile there)."""
    C = X.code; out = []; j = next((k for k in range(a, b + 1) if '{' in C[k]), a)
    taken = set(re.findall(r'(?<!&)&\s*([A-Za-z_]\w*)\b(?!\s*[\[(])', '\n'.join(C[j:b + 1]))) if fixed is not None else set()
    for i in range(j, b + 1):
        s = C[i].rstrip('\r')
        start = s.index('{') + 1 if i == j else 0
        for m in TY.finditer(s, start):
            ty = m.group(0); e = m.start() + len(ty.rstrip()); cls = classify(ty, alias)
            if cls is None: continue
            nxt = re.match(r'\s*([A-Za-z_]\w*)', s[e:])
            if nxt and nxt.group(1) in ('double', 'float'): continue
            before = s[:m.start()]; after = s[e:]
            # ---- a cast: (type) / xxx_cast<type> / va_arg(ap, type)
            bs = before.rstrip()
            if bs.endswith('(') and after.lstrip().startswith(')'):
                pw = re.search(r'([A-Za-z_]\w*)\s*$', bs[:-1]); pc = bs[:-1].rstrip()[-1:] if bs[:-1].rstrip() else ''
                if (pw and pw.group(1) not in ('return', 'case', 'else', 'do')) or pc in (')', ']'): continue          # sizeof(int), a macro argument, a declarator
                if 'cast' in kinds: out.append(dict(kind='cast', line=i, s=m.start(), e=e, cls=cls, what='cast_c%d' % (m.start() + 1), split=None))
                continue
            if re.search(r'_cast\s*<\s*$', before) and after.lstrip().startswith('>'):
                if 'cast' in kinds: out.append(dict(kind='cast', line=i, s=m.start(), e=e, cls=cls, what='cast_c%d' % (m.start() + 1), split=None))
                continue
            if re.search(r'\bva_arg\s*\([^()]*,\s*$', before) and after.lstrip().startswith(')'):
                if 'cast' in kinds: out.append(dict(kind='cast', line=i, s=m.start(), e=e, cls=cls, what='va_arg_c%d' % (m.start() + 1), split=None))
                continue
            # ---- a declaration: at the start of a statement, or the first part of a for statement
            q = re.search(r'((?:\b%s\s+)*)$' % _QUAL, before); qs = q.start(1) if q else m.start(); lead = before[:qs].rstrip()
            isfor = bool(re.search(r'\bfor\s*\($', lead))
            if not (lead == '' or lead[-1] in ';{}' or isfor) or 'local' not in kinds: continue
            if 'extern' in before[qs:].split(): continue
            d = 0; end = None
            for k in range(e, len(s)):
                ch = s[k]
                if ch in '([{': d += 1
                elif ch in ')]}':
                    d -= 1
                    if d < 0: break
                elif d == 0 and (ch == ';' or (isfor and ch == ':')): end = k; break
            if end is None: continue                              # the declaration goes on in the next line
            decl = s[e:end]; parts = []
            for x, y in _top_split(decl):
                p = decl[x:y]; pm = _PLAIN.match(p)
                kd = 'plain' if pm else ('ptr' if p.strip()[:1] in ('*', '&') else 'other')
                if kd == 'plain' and pm.group(1) in taken: kd = 'ptr'; fixed.append(pm.group(1))
                parts.append((p.strip(), kd, pm.group(1) if pm else None))
            if not parts or any(k == 'other' for _, k, _ in parts) or not any(k == 'plain' for _, k, _ in parts): continue
            kind = 'for' if isfor else ('static' if 'static' in before[qs:].split() else 'local')
            names = [n for _, k, n in parts if k == 'plain']
            if all(k == 'plain' for _, k, _ in parts):
                out.append(dict(kind=kind, line=i, s=m.start(), e=e, cls=cls, what=names[0] if len(parts) == 1 else 'all', split=None))
            if len(parts) > 1 and not isfor and s[end] == ';':
                for n, (p, k, nm) in enumerate(parts):
                    if k != 'plain': continue
                    out.append(dict(kind=kind, line=i, s=m.start(), e=e, cls=cls, what=nm, split=dict(qs=qs, end=end, parts=parts, n=n, quals=before[qs:m.start()], ty=s[m.start():e])))
    return out

def _window(X, changes):
    """changes = {line: new text} of one file -> the edits [dict(file, old, new, count=1, raw=True)]: each a run of whole lines around
    the changed ones, grown until its text occurs once in the file. Changed lines that lie close together share an edit."""
    L = X.lines; idx = sorted(changes); groups = []
    for i in idx:
        if groups and i - groups[-1][-1] <= NEAR: groups[-1].append(i)
        else: groups.append([i])
    spans = []
    for g in groups:
        lo, hi = g[0], g[-1]
        while True:
            old = '\n'.join(L[lo:hi + 1])
            if X.text.count(old) == 1 or (lo == 0 and hi == len(L) - 1): break
            if lo > 0: lo -= 1
            if hi < len(L) - 1: hi += 1
        spans.append([lo, hi])
    spans.sort(); merged = []
    for sp in spans:                                         # windows that grew into each other become one
        if merged and sp[0] <= merged[-1][1]: merged[-1][1] = max(merged[-1][1], sp[1])
        else: merged.append(sp)
    out = []
    for lo, hi in merged:
        old = '\n'.join(L[lo:hi + 1]); new = '\n'.join(changes.get(k, L[k]) for k in range(lo, hi + 1))
        if X.text.count(old) != 1: return None
        out.append(dict(file=X.name, old=old, new=new, count=1, raw=True))
    return out

def _sub(line, s, e, text):
    return line[:s] + text + line[e:]

def _label(name):
    return re.sub(r'[^A-Za-z0-9_.+=,@-]', '_', name.replace('::', '.')).lstrip('.+=,@-') or 'f'

def sweep(t, funcs, F=None, kinds=KINDS, to='both', alias=None, mdl=None):
    """The type variants of the functions `funcs` (names as in the source, or symbols) of target t in the sources F (default: the
    current ones, read byte for byte) -> dict(variants = [(name, edits, meta)], notes = [text], funcs = {name asked for: dict(name,
    file, first, last (1-based lines), sites, variants)}, model).
    meta = dict(func, file, line, kind, what, old, new (the types as text), flip (the signedness changes), was, now (the changed
    line before / after, stripped)). Raises SweepError when a function is not found or an option is not one of KINDS / TO."""
    from . import variants as V
    kinds = tuple(kinds or KINDS)
    bad = [k for k in kinds if k not in KINDS]
    if bad: raise SweepError('--kinds: %s is none of %s' % (', '.join(bad), ', '.join(KINDS)))
    if to not in TO: raise SweepError('--to: %s is none of %s' % (to, ', '.join(TO)))
    mdl = mdl or model(t); al = dict(ALIAS[mdl])
    for k, v in (alias or {}).items():
        c = v if v in TEXT else classify(v, {})
        if c is None: raise SweepError('--alias %s=%s: the type is none of %s' % (k, v, ', '.join(TEXT.values())))
        al[k] = c
    F = F if F is not None else V.read_sources(t)
    Fs = {f: _File(f, s) for f, s in F.items()}; TY = type_rx(al)
    out = []; notes = []; info = {}; seen = set()
    def add(fn, what, alt, changes, meta):
        """changes = {file object: {line: new text}}."""
        name = '%s.%s.%s' % (_label(fn), what, LABEL[alt])
        if name in seen: return
        edits = []
        for X, ch in changes.items():
            ch = {i: s for i, s in ch.items() if s != X.lines[i]}
            if not ch: continue
            w = _window(X, ch)
            if w is None: notes.append('%s: no unique place for the edit in %s - left out' % (name, X.name)); return
            edits += w
        if not edits: return
        seen.add(name); out.append((name, edits, meta))
    for asked in funcs:
        fm = re.match(r'^([\w./+-]+\.\w+):(?!:)(.+)$', asked); only = V.file_name(F, fm.group(1)) if fm else None        # `file.c:function` - a name that several files define
        want = fm.group(2) if only else asked; Fq = {only: F[only]} if only else F
        name = core.src_name(t, want) if (want.startswith('_Z') or '.' in want) else want
        pos = find(Fq, name, t)
        if not pos and name != want: pos = find(Fq, want, t); name = want if pos else name
        if not pos: raise SweepError('no definition of %s in %s' % (want, only or 'the sources of %s' % t))
        f, a, b = pos; X = Fs[f]; C = X.code; cpp = _is_cpp(t, f); n0 = len(out); nsite = 0
        j = next((k for k in range(a, b + 1) if '{' in C[k]), a)
        head = C[a].rstrip('\r'); hm = re.search(r'(?<![\w~])%s\s*\(' % _name_rx(name), head) if '::' in name else re.search(r'(?<![\w:~])%s\s*\(' % re.escape(name), head)
        static = bool(hm and re.search(r'\bstatic\b', head[:hm.start()]))
        protos = _prototypes(t, Fs, name, f, static) if (hm and ('ret' in kinds or 'param' in kinds)) else []
        mk = lambda kind, line, what, cls, alt, X_, was, now: dict(func=name, file=X_.name, line=line + 1, kind=kind, what=what, old=TEXT[cls], new=TEXT[alt], flip=(cls in SIGNED) != (alt in SIGNED),
                                                                 was=was.strip(), now=now.strip())
        if hm and 'ret' in kinds:
            r = _ret_span(head, hm.start(), TY, al)
            if r:
                nsite += 1
                for alt in alternatives(r[2], mdl, to):
                    ch = {X: {a: _sub(X.lines[a], r[0], r[1], TEXT[alt])}}
                    for P, i, pa, pb in protos:
                        ps = P.code[i].rstrip('\r'); pm = re.search(r'(?:[A-Za-z_]\w*\s*::\s*)?%s\s*$' % re.escape(name.split('::')[-1]), ps[:pa])
                        pr = _ret_span(ps, pm.start(), TY, al) if pm else None
                        if pr and pr[2] == r[2]: ch.setdefault(P, {})[i] = _sub(ch.get(P, {}).get(i, P.lines[i]), pr[0], pr[1], TEXT[alt])
                    add(name, 'ret', alt, ch, mk('ret', a, 'ret', r[2], alt, X, X.lines[a], ch[X][a]))
        if hm and 'param' in kinds:
            pa = hm.end() - 1; pb = _close(head, pa)
            if cpp:
                if pb > 0 and any(c for _, _, c, _ in _params(head, pa, pb, TY, al)): notes.append('%s: the parameter types are part of the symbol name in C++ (the name of the original says them) - not varied' % name)
            elif pb > 0:
                ps = _params(head, pa, pb, TY, al)
                for k, (s_, e_, cls, pn) in enumerate(ps):
                    if cls is None: continue
                    nsite += 1
                    for alt in alternatives(cls, mdl, to):
                        ch = {X: {a: _sub(X.lines[a], s_, e_, TEXT[alt])}}
                        for P, i, qa, qb in protos:
                            pp = _params(P.code[i].rstrip('\r'), qa, qb, TY, al)
                            if len(pp) == len(ps) and pp[k][2] == cls: ch.setdefault(P, {})[i] = _sub(ch.get(P, {}).get(i, P.lines[i]), pp[k][0], pp[k][1], TEXT[alt])
                        add(name, 'arg.%s' % (pn or k + 1), alt, ch, mk('param', a, pn or 'parameter %d' % (k + 1), cls, alt, X, X.lines[a], ch[X][a]))
            else: notes.append('%s: the parameters of the definition run over several lines - not varied' % name)
        fixed = [] if cpp else None
        for st in _sites(X, a, b, TY, al, kinds, fixed):
            nsite += 1; i = st['line']; line = X.lines[i]
            for alt in alternatives(st['cls'], mdl, to):
                sp = st['split']
                if sp is None: new = _sub(line, st['s'], st['e'], TEXT[alt])
                else:                                        # `Q T a, b, c;` -> `Q T a; Q ALT b; Q T c;` on the same line
                    P = sp['parts']; n = sp['n']; Q = sp['quals']; segs = []
                    if n: segs.append('%s%s %s;' % (Q, sp['ty'], ', '.join(p for p, _, _ in P[:n])))
                    segs.append('%s%s %s;' % (Q, TEXT[alt], P[n][0]))
                    if n + 1 < len(P): segs.append('%s%s %s;' % (Q, sp['ty'], ', '.join(p for p, _, _ in P[n + 1:])))
                    new = line[:sp['qs']] + ' '.join(segs) + line[sp['end'] + 1:]
                add(name, 'L%d.%s' % (i + 1, st['what']), alt, {X: {i: new}}, mk(st['kind'], i, st['what'], st['cls'], alt, X, line, new))
        if fixed: notes.append('%s: %s left alone - the address is taken (&x), in C++ the type is fixed by what takes the pointer' % (name, ', '.join(dict.fromkeys(fixed))))
        info[asked] = dict(name=name, file=f, first=a + 1, last=b + 1, sites=nsite, variants=len(out) - n0)
        if len(out) == n0: notes.append('%s (%s:%d-%d): no declaration of an integer type that has a partner (%s)' % (name, f, a + 1, b + 1, ', '.join(kinds)))
    return dict(variants=out, notes=notes, funcs=info, model=mdl)

def variants(t, funcs, **kw):
    """For specification files: {name: edits} of the type variants of the functions (see sweep) - `VARIANTS = types('target', ['f'])`."""
    return {n: e for n, e, _ in sweep(t, [funcs] if isinstance(funcs, str) else list(funcs), **kw)['variants']}

def emit(path, t, spec, sw):
    """Write the generated variants as a specification file (Python) that `recoder variants` loads as it is."""
    with open(path, 'w', encoding='utf-8') as h:
        h.write('# recoder variants %s --types %s   (model %s; generated - edit freely)\n' % (t, ','.join(sw['funcs']), sw['model']))
        if spec.get('cus'): h.write('CU = %r\n' % list(spec['cus']))
        if spec.get('funcs'): h.write('FUNCS = %r\n' % list(spec['funcs']))
        if spec.get('dump'): h.write('DUMP = %r\n' % spec['dump'])
        if spec.get('base'): h.write('BASE = %r\n' % [dict(e) for e in spec['base']])
        h.write('VARIANTS = {\n')
        for name, edits, extra in spec['variants']:
            m = (spec.get('meta') or {}).get(name)
            if m: h.write('    # %s:%d %s %s: %s -> %s%s\n' % (m['file'], m['line'], m['kind'], m['what'], m['old'], m['new'], '   (signedness changes)' if m['flip'] else ''))
            h.write('    %r: %r,\n' % (name, dict(edits=[dict(e) for e in edits], extra=extra) if extra else [dict(e) for e in edits]))
        h.write('}\n')
