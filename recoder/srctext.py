"""Source text handling (independent of the configuration): symbol name -> source name, finding the extent of a function definition."""
import re

def cxx_parts(sym):
    """_ZN5Class6methodE... -> ['Class', 'method'] (constructor C1/C2 = class name, destructor = ~class). None otherwise."""
    s = re.sub(r'\.(constprop|part|isra)\.\d+', '', sym)
    m = re.match(r'_ZNK?(?=\d)', s)
    if not m: return None
    i = m.end(); parts = []
    while i < len(s):
        mm = re.match(r'\d+', s[i:])
        if not mm:
            if s[i:i + 2] in ('C1', 'C2', 'C3') and parts: parts.append(parts[-1])
            elif s[i:i + 2] in ('D0', 'D1', 'D2') and parts: parts.append('~' + parts[-1])
            break
        n = int(mm.group(0)); i += len(mm.group(0)); parts.append(s[i:i + n]); i += n
    return parts if len(parts) >= 2 else None

def base_name(sym):
    s = re.sub(r'\.(constprop|part|isra)\.\d+', '', sym)
    m = re.match(r'_ZL?(\d+)', s)
    if m: n = int(m.group(1)); i = m.end(); return s[i:i + n]
    return s

def _strip(line):
    """Replace strings, character constants and comments by blanks (for bracket counting)."""
    line = re.sub(r'"(\\.|[^"\\])*"', lambda m: '"' + ' ' * (len(m.group(0)) - 2) + '"', line)
    line = re.sub(r"'(\\.|[^'\\])*'", lambda m: "'" + ' ' * (len(m.group(0)) - 2) + "'", line)
    return re.sub(r'//.*', '', line)

_CTOK = re.compile(r'''"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|//.*|/\*.*?\*/|/\*.*''')
def code_text(line, inc=False):
    """One line as the compiler reads it, for counting brackets: strings and character constants blanked (their quotes stay), `//`
    and `/* */` comments left out - read from left to right, so that a quote or a brace inside a comment, `//` inside a `/* */`
    comment and a `"` inside a character constant are what they are. inc: the line begins inside a `/* */` comment an earlier
    line opened. -> (text, whether a `/* */` comment is still open at the end of the line)."""
    if inc:
        j = line.find('*/')
        if j < 0: return '', True
        line = line[j + 2:]
    if '/' not in line and '"' not in line and "'" not in line: return line, False
    st = [False]
    def rp(m):
        t = m.group(0)
        if t[0] in '"\'': return t[0] + ' ' * (len(t) - 2) + t[0]
        if t[1] == '*' and not (len(t) >= 4 and t.endswith('*/')): st[0] = True
        return ' ' if t[1] == '*' else ''
    return _CTOK.sub(rp, line), st[0]

def find_func(lines, name):
    """Function definition in lines as [start, end] (0-based, end inclusive), or None. Brackets inside strings, character constants
    and comments - also a `/* */` comment, on one line or over several - do not count."""
    nrx = r'\s*::\s*'.join(re.escape(x) for x in name.split('::')) if '::' in name else re.escape(name)
    pat = re.compile(r'^(?![\s#@/{}]).*(?<![\w~])%s\s*\(' % nrx) if '::' in name else re.compile(r'^(?![\s#@/{}]).*(?<![\w:])%s\s*\(' % nrx)      # the definition of a qualified name (Class::name) is looked up by the qualified name only
    for i, l in enumerate(lines):
        if not pat.match(l): continue
        # is it a definition: '{' comes before the next ';'
        j = i; depth = 0; found = None; inc = False; pos = 0
        while j < len(lines) and j < i + 15:
            s, still = code_text(lines[j], inc) if not lines[j].startswith('@') else ('', inc)
            if j == i:
                m = re.search(nrx, s) if '::' in name else re.search(r'(?<![\w:])%s\s*\(' % nrx, s)
                if m is None: break                         # (the name stands in a string or a comment of this line only)
                s = s[m.start():]
            pos = 0
            for pos, ch in enumerate(s):
                if ch == '(': depth += 1
                elif ch == ')': depth -= 1
                elif ch == ';' and depth == 0: found = 'proto'; break
                elif ch == '{' and depth == 0: found = 'def'; break
            if found: break
            inc = still; j += 1
        if found != 'def': continue
        d = 0; k = j; started = False; s = s[pos:]; inc = still      # (from the opening brace on: the rest of its line, then line by line with the state of the comments)
        while k < len(lines):
            if k > j:
                if lines[k].startswith('@'): k += 1; continue
                s, inc = code_text(lines[k], inc)
            for ch in s:
                if ch == '{': d += 1; started = True
                elif ch == '}': d -= 1
            if started and d == 0: return (i, k)
            k += 1
    return None


def _nocomment(lines):
    """Lines with strings, character constants and comments (// and /* */, also across lines) blanked; '@N' pin lines become empty."""
    out = []; inc = False
    for l in lines:
        if l.startswith('@'): out.append(''); continue
        s, inc = code_text(l, inc); out.append(s)
    return out

_MTOK = re.compile(r'''"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|//.*|/\*.*?\*/|/\*.*''')
_PPIF = re.compile(r'\s*#\s*(if|ifdef|ifndef|elif|else|endif)\b(.*)')
def code_mask(lines, pp=True, strings=False):
    """The lines as the compiler reads them, every line as long as it was (a column of the mask is the column of the line):
    strings and character constants blanked (their quotes stay), `//` and `/* */` comments blanked - a `/* */` comment over
    several lines too -, '@N' pin lines blanked. pp: preprocessor lines (with their continuation lines) are blanked, and so is
    what a `#if 0` leaves out (up to its `#else` / `#elif` / `#endif`; what the `#else` of an `#if 1` leaves out as well; nested
    conditionals inside are skipped with it). Any other condition is not evaluated: both of its sides stay. strings: strings and
    character constants are left as they are (only the comments go)."""
    out = []; inc = False; cont = False; st = []                       # st: per open conditional [dead now, a branch was taken (#if 1 / the live side of #if 0 seen), dead from outside]
    for l in lines:
        if l.startswith('@') and not inc: out.append(' ' * len(l)); continue
        if inc:
            j = l.find('*/')
            if j < 0: out.append(' ' * len(l)); continue
            head = ' ' * (j + 2); rest = l[j + 2:]; inc = False
        else: head = ''; rest = l
        flag = [False]
        def rp(m):
            t = m.group(0)
            if t[0] in '"\'': return t if strings else t[0] + ' ' * (len(t) - 2) + t[0]
            if t[1] == '*' and not (len(t) >= 4 and t.endswith('*/')): flag[0] = True
            return ' ' * len(t)
        s = head + (_MTOK.sub(rp, rest) if ('/' in rest or '"' in rest or "'" in rest) else rest); inc = flag[0]
        dead = bool(st and st[-1][0])
        if pp and (cont or s.lstrip().startswith('#')):
            if not cont:
                m = _PPIF.match(s)
                if m:
                    w, arg = m.group(1), m.group(2).strip()
                    if w in ('if', 'ifdef', 'ifndef'):
                        zero = w == 'if' and re.fullmatch(r'\(?\s*0+\s*\)?', arg) is not None; one = w == 'if' and re.fullmatch(r'\(?\s*1\s*\)?', arg) is not None
                        st.append([dead or zero, one, dead, zero or one])
                    elif w in ('elif', 'else') and st:
                        e = st[-1]
                        if e[2]: pass                                    # (inside a dead region: stays dead)
                        elif e[3]:                                       # the conditional began with a constant: its sides are known
                            if e[1]: e[0] = True                         # a side was taken already: the rest is left out
                            elif w == 'else' or re.fullmatch(r'\(?\s*1\s*\)?', arg): e[0] = False; e[1] = True
                            elif re.fullmatch(r'\(?\s*0+\s*\)?', arg): e[0] = True
                            else: e[0] = False; e[3] = False             # (a condition that is not evaluated: from here on both sides stay)
                    elif w == 'endif' and st: st.pop()
            cont = l.rstrip().endswith('\\'); out.append(' ' * len(l)); continue
        cont = False
        out.append(' ' * len(l) if dead else s)
    return out

def _head_name(text):
    """`... name(args) [const]` -> name (the identifier in front of the last bracket group), or None."""
    t = re.sub(r'\bconst\s*$', '', text.strip()).rstrip()
    if not t.endswith(')'): return None
    d = 0
    for i in range(len(t) - 1, -1, -1):
        if t[i] == ')': d += 1
        elif t[i] == '(':
            d -= 1
            if d == 0:
                m = re.search(r'([A-Za-z_~][\w:~]*)\s*$', t[:i])
                return m.group(1) if m else None
    return None

_LINKAGE = re.compile(r'^\s*(?:extern\s*"[^"]*"|(?:inline\s+)?namespace(?:\s+[\w:]+)?)\s*$')

def func_spans(lines, linkage=False):
    """Every function definition at file scope -> [(first line of the header, line of the opening brace, last line, name)] (0-based, inclusive).
    Blocks that are not functions (struct / enum / initialisers) and preprocessor lines are skipped; class bodies are not looked into.
    linkage: the braces of `extern "C" { ... }` and `namespace X { ... }` are no blocks - the functions inside them are at file scope
    too (a header wrapped in `extern "C"` has all its inline functions there)."""
    S = _nocomment(lines); out = []; depth = 0; head = None; open_at = None; cont = False; wraps = 0
    for k, s in enumerate(S):
        if cont or s.lstrip().startswith('#'):
            cont = s.rstrip().endswith('\\'); continue
        if depth == 0 and head is None and s.strip(): head = k
        for n, ch in enumerate(s):
            if ch == '{':
                if depth == 0 and linkage and _LINKAGE.match(' '.join(S[(head if head is not None else k):k] + [s[:n]])):
                    wraps += 1; head = None; continue
                if depth == 0: open_at = (k, n)
                depth += 1
            elif ch == '}':
                if depth == 0 and wraps: wraps -= 1; head = None; continue
                depth -= 1
                if depth == 0 and open_at is not None:
                    hk, hn = open_at; h0 = head if head is not None else hk
                    text = ' '.join(S[h0:hk] + [S[hk][:hn]]); name = _head_name(text) if '=' not in text else None
                    if name: out.append((h0, hk, k, name))
                    open_at = None; head = None
            elif ch == ';' and depth == 0: head = None
    return out

# ---------------------------------------------------------------- calls added by an edit
_KW = {'if', 'while', 'for', 'switch', 'return', 'sizeof', 'defined', 'else', 'do', 'case', 'typeof', '__typeof__', 'asm', '__asm__', 'int', 'long', 'char', 'short', 'unsigned', 'signed', 'void', 'const', 'volatile', 'static', 'inline', 'struct', 'union', 'enum', 'float', 'double'}

def call_added(files, F):
    """Did the variant add function calls that were not in the source: names for which the number of `name(` in added lines minus that in
    removed lines of the line diff is positive. (Duplicating a call with side effects changes behaviour -> risky.)"""
    import difflib
    from collections import Counter
    net = Counter()
    for f, s in F.items():
        if files.get(f) == s: continue
        for l in difflib.unified_diff(files.get(f, '').split('\n'), s.split('\n'), n=0, lineterm=''):
            if l[:3] in ('+++', '---') or l[:1] not in '+-': continue
            if l[1:].lstrip().startswith(('#', '@')): continue
            for m in re.finditer(r'\b([A-Za-z_]\w*)\s*\(', l[1:]):
                if m.group(1) not in _KW: net[m.group(1)] += 1 if l[0] == '+' else -1
    return sorted(k for k, v in net.items() if v > 0)

# ---------------------------------------------------------------- names a text declares and uses (a rough reading of C / C++, no preprocessing)
_STMT_KW = {'return', 'goto', 'else', 'case', 'do', 'sizeof', 'break', 'continue', 'if', 'while', 'for', 'switch', 'default', 'delete', 'new', 'throw', 'using', 'namespace'}
_TYPE_KW = {'int', 'long', 'char', 'short', 'unsigned', 'signed', 'void', 'const', 'volatile', 'static', 'inline', 'struct', 'union', 'enum', 'float', 'double', 'extern', 'register',
            'auto', 'class', 'typedef', 'bool', '_Bool', 'restrict', '__restrict', '__inline', '__inline__', '__attribute__', '__extension__', 'virtual', 'explicit', 'friend', 'constexpr', 'mutable'}
_USE = re.compile(r'(?:(\.|->)\s*)?(?<!\w)([A-Za-z_]\w*)')          # (the look-behind must not refuse the dot the first group has just taken: `a.b` names the member b)
_REC = re.compile(r'\b(struct|union|class)\b[^;{}()=]*$')
_ENUM = re.compile(r'\benum\b[^;{}()=]*$')
_LOCAL = re.compile(r'^(?:[A-Za-z_][\w:]*(?:\s*<[^<>]*>)?[\s\*&]+)+([A-Za-z_]\w*)\s*(?:\[[^\]]*\]\s*)*$')

def uses(lines):
    """Identifiers written in the code of lines -> (plain names, member names). A member name is one written after `.` or `->`;
    strings, comments and '@N' pin lines are not looked at."""
    plain = set(); member = set()
    for s in _nocomment(lines):
        for m in _USE.finditer(s): (member if m.group(1) else plain).add(m.group(2))
    return plain, member

def calls(lines):
    """Names written as `name(` in the code of lines (keywords left out)."""
    out = set()
    for s in _nocomment(lines):
        for m in re.finditer(r'(?<![\w.>])([A-Za-z_]\w*)\s*\(', s):
            if m.group(1) not in _KW: out.add(m.group(1))
    return out

def _split_top(s, sep=','):
    """Split at separators that are outside every bracket."""
    out = []; d = 0; cur = ''
    for ch in s:
        if ch in '([{': d += 1
        elif ch in ')]}': d -= 1
        if ch == sep and d == 0: out.append(cur); cur = ''
        else: cur += ch
    out.append(cur); return out

def param_count(head):
    """Number of parameters a function header or prototype declares (`int f(int a, char *b)` -> 2, `f(void)` -> 0), or None when a call
    may pass another number or the text does not say: `...`, a default argument, empty brackets (unspecified in C), a template type
    (its commas are not told apart here), no bracket group at the end."""
    t = re.sub(r'__attribute__\s*\(\(.*?\)\)', ' ', head).strip()
    while True:
        t2 = re.sub(r'\b(const|override|noexcept|final)\s*$', '', t).rstrip()
        if t2 == t: break
        t = t2
    if not t.endswith(')'): return None
    d = 0
    for i in range(len(t) - 1, -1, -1):
        if t[i] == ')': d += 1
        elif t[i] == '(':
            d -= 1
            if d == 0:
                inner = t[i + 1:-1].strip()
                if not inner or '...' in inner or '<' in inner: return None
                if inner == 'void': return 0
                parts = _split_top(inner)
                return None if any('=' in x or not x.strip() for x in parts) else len(parts)
    return None

def call_args(lines, body=False):
    """Calls written as `name(...)` in the code of lines -> [(line of the name, line of the closing bracket, name, number of arguments)]
    (0-based lines; keywords, `x.name(` / `x->name(` and preprocessor lines left out; a call whose brackets do not close, or whose
    arguments hold a template argument list, is left out too - its count is not known). body: only what follows the first `{`
    (the header of a function definition is a declaration, not a call)."""
    S = ['' if s.lstrip().startswith('#') else s for s in _nocomment(lines)]; text = '\n'.join(S); out = []
    start = text.find('{') + 1 if body else 0
    for m in re.finditer(r'(?<![\w.>])([A-Za-z_]\w*)\s*\(', text):
        if m.start() < start or m.group(1) in _KW or text[:m.start(1)].rstrip().endswith(('.', '->')): continue
        d = 0; j = m.end() - 1
        while j < len(text):
            if text[j] in '([{': d += 1
            elif text[j] in ')]}':
                d -= 1
                if d == 0: break
            j += 1
        if j >= len(text) or text[j] != ')': continue
        inner = text[m.end():j]
        if re.search(r'<[^<>()]*,[^<>()]*>', inner): continue
        out.append((text.count('\n', 0, m.start(1)), text.count('\n', 0, j), m.group(1), len(_split_top(inner)) if inner.strip() else 0))
    return out

def _declarator(part):
    """The name one declarator declares: `*p`, `a[3]`, `(*cb)(int)`, `f(int x)`, `unsigned long n = 0` -> p, a, cb, f, n. None when there is none."""
    part = re.sub(r'__attribute__\s*\(\(.*?\)\)', ' ', _split_top(part, '=')[0])
    i = part.find('(')
    if i >= 0:
        m = re.match(r'\(\s*\*[\*&\s]*([A-Za-z_]\w*)\s*(?:\[[^\]]*\]\s*)*\)', part[i:])          # (*name) / (*name[4]): pointer to function or array
        if m: return m.group(1)
    ids = re.findall(r'[A-Za-z_]\w*', re.sub(r'\[[^\]]*\]', ' ', part[:i] if i >= 0 else part))
    return ids[-1] if ids and ids[-1] not in _TYPE_KW else None

def decl_names(stmt):
    """Names declared by one declaration statement without a body (`static int a, *b = 0`, `int f(int x)`, `typedef void (*cb_t)(int)`)."""
    return [n for n in (_declarator(p) for p in _split_top(stmt)) if n]

OPEN = '#'               # marker in a field set of scope(): the struct body has preprocessor lines, so the set may be incomplete

def scope(lines):
    """What a file declares outside function bodies -> dict(top, members, types, vars, alias, macros, sigs).
    top: functions (defined or declared), globals, typedef names, struct / union / enum tags, enum constants and #define names;
    members: fields (and methods) declared in struct / union / class bodies; types: {struct tag or typedef name: its fields} - with
    OPEN among them when the body holds a preprocessor line (#include / #if: fields this reading cannot see);
    vars: {global: name of its type}; alias: {typedef name: the type it names}; macros: the #define names;
    sigs: {function: the parameter counts of its definitions and prototypes} (param_count - None among them when one of them takes
    a variable number or does not say; methods under their plain name). Function bodies and initialisers are skipped.
    It tells whether a name of one variant of the sources exists in another."""
    top = set(); members = set(); types = {}; var = {}; alias = {}; macros = set(); sigs = {}; text = []; cont = False
    for s in _nocomment(lines):
        if cont or s.lstrip().startswith('#'):
            if not cont:
                m = re.match(r'\s*#\s*define\s+([A-Za-z_]\w*)', s)
                if m: top.add(m.group(1)); macros.add(m.group(1))
            cont = s.rstrip().endswith('\\'); text.append('\0'); continue
        text.append(s)
    stack = []; stmt = ''; skip = 0; resume = ''; last = [None]          # stack: [kind, statement to go on with after the block, fields]; kind rec | enum | ns (namespace, extern "C": transparent)
    def kind(): return next((k for k, _, _ in reversed(stack) if k != 'ns'), None)
    def flush(s, k):
        s = re.sub(r'^\s*(public|private|protected)\s*:', '', s).strip(); body = last[0]; last[0] = None
        if not s: return
        names = decl_names(re.sub(r':\s*\d+\s*$', '', s) if k == 'rec' else s)
        if k != 'enum' and not re.match(r'typedef\b', s):
            for part in _split_top(s):                                           # prototypes (and pointers to functions): how many arguments a call passes
                part = _split_top(part, '=')[0]; n = _declarator(part)
                if n and '(' in part: sigs.setdefault(n, set()).add(param_count(part))
        if k == 'rec':
            own = next(x for x in reversed(stack) if x[0] == 'rec')[2]; members.update(names); own.update(names)
            if body is not None and not names: own.update(body)                 # an unnamed struct / union inside: its fields are fields of this one
            return
        top.update(names)
        if k is not None or '(' in _split_top(s, '=')[0]: return                 # enum constants; functions
        ids = re.findall(r'[A-Za-z_]\w*', re.sub(r'\[[^\]]*\]', ' ', _split_top(_split_top(s)[0], '=')[0]))
        tname = ids[-2] if len(ids) >= 2 and ids[-2] not in _TYPE_KW else None
        for n in names:
            if body is not None:                                                 # `struct {...} name;` / `typedef struct {...} name_t;`
                if ids[:1] == ['typedef']: types[n] = body
                else: types['<%s>' % n] = body; var[n] = '<%s>' % n
            elif tname and ids[:1] == ['typedef']: alias[n] = tname
            elif tname: var[n] = tname
    for ch in '\n'.join(text):
        if ch == '\0':                                   # a preprocessor line
            for x in stack:
                if x[0] == 'rec': x[2].add(OPEN)
            continue
        if skip:
            if ch == '{': skip += 1
            elif ch == '}':
                skip -= 1
                if not skip: stmt = resume
            continue
        if ch == '{':
            h = stmt.strip(); pre = _split_top(h, '(')[0]; k = kind(); stmt = ''
            if re.search(r'(\bnamespace\b[^;{}()=]*|\bextern\s*"[^"]*"\s*)$', h): stack.append(['ns', '', None])
            elif '=' not in pre and (_REC.search(h) or _ENUM.search(h)):
                rx = _REC if _REC.search(h) else _ENUM; fields = set()
                m = re.search(r'\b(?:struct|union|class|enum)\s+([A-Za-z_]\w*)', rx.search(h).group(0))
                if ':' in rx.search(h).group(0): fields.add(OPEN)            # a base class: its members are not seen here
                if m and k is None:
                    top.add(m.group(1))
                    if rx is _REC: types[m.group(1)] = fields
                stack.append(['rec' if rx is _REC else 'enum', rx.sub(' int ', h), fields])
            elif '=' not in pre and re.search(r'\)\s*(const|override|noexcept)?\s*$', re.sub(r'\)\s*:[^{}]*$', ')', h)):       # a function body
                n = _head_name(re.sub(r'\)\s*:[^{}]*$', ')', h))
                if n: sigs.setdefault(n.split('::')[-1], set()).add(param_count(re.sub(r'\)\s*:[^{}]*$', ')', h)))
                if n and k is None: top.update((n, n.split('::')[-1]))
                elif n and k == 'rec': members.add(n); stack[-1][2].add(n)
                skip = 1; resume = ''
            else: skip = 1; resume = h + ' '             # an initialiser: the statement goes on after it
            continue
        if ch == '}':
            if stack:
                k, head, fields = stack.pop(); flush(stmt, k); stmt = head
                last[0] = fields if k == 'rec' else None
            continue
        if ch == ';': flush(stmt, kind()); stmt = ''; continue
        stmt += ch
    return dict(top=top, members=members, types=types, vars=var, alias=alias, macros=macros, sigs=sigs)

def scope_names(lines):
    """(top, members) of scope(): the names a file declares at file scope and the fields its structs declare."""
    d = scope(lines); return d['top'], d['members']

def _stmt_decls(s):
    """[(name, type name | None)] that one statement of a function body declares. A declaration is told by its shape: type words, then declarators."""
    s = s.strip()
    if re.match(r'for\s*\(', s): s = s[s.index('(') + 1:].strip()
    parts = _split_top(s); lhs = _split_top(parts[0], '=')[0].strip()
    m = _LOCAL.match(lhs)
    if not m or re.match(r'[A-Za-z_]\w*', lhs).group(0) in _STMT_KW: return []
    t = _type_word(lhs)
    return [(m.group(1), t)] + [(n, t) for n in (_declarator(p) for p in parts[1:]) if n]

def _type_word(lhs):
    ids = re.findall(r'[A-Za-z_]\w*', re.sub(r'\[[^\]]*\]', ' ', lhs))
    return ids[-2] if len(ids) >= 2 and ids[-2] not in _TYPE_KW else None

def local_scan(lines):
    """Walk the function definition in lines block by block -> dict(decls = {parameter / local: type name | None},
    unseen = names written (not as members) where no declaration of that name is in scope - globals, functions and macros are always in it,
    dup = names declared twice in one block). An unusual declaration may be missed (they are told by shape)."""
    text = '\n'.join(s for s in _nocomment(lines) if not s.lstrip().startswith('#')); decls = {}; unseen = set(); dup = set()
    i = text.find('{')
    if i < 0: return dict(decls=decls, unseen=unseen, dup=dup)
    head = text[:i].rstrip(); d = 0; scopes = [{}]
    for j in range(len(head) - 1, -1, -1):               # the last bracket group of the header = the parameter list
        if head[j] == ')': d += 1
        elif head[j] == '(':
            d -= 1
            if d == 0:
                for p in _split_top(head[j + 1:head.rfind(')')]):
                    n = _declarator(p)
                    if n: scopes[0][n] = decls[n] = _type_word(_split_top(p, '(')[0])
                break
    stmt = ''
    for ch in text[i + 1:]:
        if ch not in ';{}': stmt += ch; continue
        for n, t in _stmt_decls(stmt):
            if n in scopes[-1]: dup.add(n)
            scopes[-1][n] = t; decls.setdefault(n, t)
        for m in _USE.finditer(stmt):
            if not m.group(1) and not any(m.group(2) in sc for sc in scopes): unseen.add(m.group(2))
        if ch == '{': scopes.append({})
        elif ch == '}' and len(scopes) > 1: scopes.pop()
        stmt = ''
    return dict(decls=decls, unseen=unseen, dup=dup)

def local_decls(lines):
    """{name: type name | None} of the parameters and local variables that the function definition in lines declares (see local_scan)."""
    return local_scan(lines)['decls']

def local_names(lines):
    """Names of the parameters and local variables a function definition declares (see local_scan)."""
    return set(local_scan(lines)['decls'])

def closes_early(lines):
    """Does the brace depth of a function text return to zero before its last closing brace, or never (a carried hunk that holds half of a block)."""
    text = '\n'.join(_nocomment(lines)); d = 0; end = text.rfind('}'); opened = False
    for i, ch in enumerate(text):
        if ch == '{': d += 1; opened = True
        elif ch == '}':
            d -= 1
            if d < 0 or (d == 0 and i != end): return True
    return d != 0 or not opened

# ---------------------------------------------------------------- statement structure: if / else pairs, switch and goto labels, break / continue
_TOK = re.compile(r"""\s+|//.*|/\*|(?:u8|[uUL])?R"[^\s()\\]{0,16}\(|(?:u8|[uUL])?"(?:\\.|[^"\\])*"|(?:u8|[uUL])?'(?:\\.|[^'\\])+'|::|[A-Za-z_]\w*|\d(?:'?[\w.])*|.""")
_CTRL = {'if', 'else', 'for', 'while', 'do', 'switch', 'case', 'default', 'break', 'continue', 'return', 'goto', 'try', 'catch'}
_PP_PLAIN = {'define', 'undef', 'pragma', 'line', 'error', 'warning', 'ident'}       # directives that put no statement text of their own between the lines

class Unread(Exception):
    """A text the statement reader does not read with certainty: no verdict is given for it."""

class _Found(Exception): pass

def tokens(lines):
    """Tokens of the code of lines -> [(kind, text)]; kind w = word, n = number, s = string / character constant, p = punctuation
    (one character, `::` as one). Comments, '@N' pin lines and #define / #undef / #pragma / #line lines (with their continuation
    lines) are left out. Unread for what is not one text: a conditional directive (lines the compiler may skip), an #include (text
    that is not here), a string or character constant that does not end on its line."""
    out = []; inc = False; cont = False
    for l in lines:
        if l.startswith('@'): continue
        if cont or (not inc and l.lstrip().startswith('#')):
            m = None if cont else re.match(r'\s*#\s*([A-Za-z_]\w*)', l)
            if m and m.group(1) not in _PP_PLAIN: raise Unread('#' + m.group(1))
            cont = l.rstrip().endswith('\\'); continue
        i = 0
        while i < len(l):
            if inc:
                j = l.find('*/', i)
                if j < 0: break
                inc = False; i = j + 2; continue
            t = _TOK.match(l, i).group(0); i += len(t)
            if t == '/*': inc = True
            elif t.isspace() or t.startswith('//') or t == '\\': pass
            elif t.endswith('(') and 'R"' in t:              # a raw string: up to `)delimiter"`
                j = l.find(')' + t[t.index('"') + 1:-1] + '"', i)
                if j < 0: raise Unread('raw string')
                i = j + len(t) - t.index('"'); out.append(('s', '""'))
            elif t[-1] in '"\'':
                if len(t) < 2: raise Unread('string')                # a quote that opens nothing that ends on this line
                out.append(('s', t))
            else: out.append(('w' if (t[0].isalpha() or t[0] == '_') else 'n' if t[0].isdigit() else 'p', t))
    return out

def _label(t):
    """A number of a case label by its value (0x10, 16 and 020 are one label); any other token as written."""
    s = t.rstrip('uUlL')
    try: return str(int(s, 8) if re.fullmatch(r'0[0-7]+', s) else int(s, 0))
    except ValueError: return t

class _Reader:
    """Reads the statements of one function body (structure). It follows blocks and the statements that take another statement
    (if / else, loops, switch, labels, try) and skips everything inside brackets and inside the braces of an expression (an
    initialiser, a lambda, a local struct). What it cannot place raises Unread."""
    def __init__(self, tk, macros):
        self.tk = tk; self.i = 0; self.mac = macros; self.loops = 0; self.sw = []; self.nmac = 0
        self.labels = set(); self.gotos = []; self.local = ('w', '__label__') in tk          # (labels declared for one block only: not followed here)
    def peek(self, k=0): return self.tk[self.i + k] if self.i + k < len(self.tk) else ('e', '')
    def take(self):
        if self.i >= len(self.tk): raise Unread('end of text')
        self.i += 1; return self.tk[self.i - 1]
    def want(self, t):
        if self.take() != ('p', t): raise Unread('no ' + t)
    def group(self):
        """Skip the bracket group that starts at the next token, with everything nested in it."""
        d = 0
        while True:
            k, t = self.take()
            if k != 'p': continue
            if t in ('(', '[', '{'): d += 1
            elif t in (')', ']', '}'):
                d -= 1
                if d <= 0: return
    def cond(self):
        if self.peek() != ('p', '('): raise Unread('no ( behind a keyword')
        self.group()
    def body(self):
        while self.peek() != ('p', '{'):                         # the header: up to the first brace outside its brackets
            if self.peek() in (('p', '('), ('p', '[')): self.group()
            elif self.take() in (('p', ';'), ('p', '}'), ('p', ')'), ('p', ']')): raise Unread('header')
        self.block()
        if self.i < len(self.tk): raise Unread('text behind the function')
        named = {a[1] for a, b in zip(self.tk, self.tk[1:]) if a[0] == 'w' and b == ('p', ':')}      # every `name:` of the text, also where no statement was read (a statement expression)
        for g in self.gotos:
            if g not in named and not self.local: raise _Found('needs-label:' + g)
    def block(self):
        self.want('{'); mac = prev = self.nmac
        while self.peek() != ('p', '}'):
            if self.peek() == ('w', 'else'):                     # every `if` in front of it has taken its `else` already
                if self.nmac > prev: raise Unread('else behind a macro')       # (a macro that leaves an `if` open: `CHECK(x); else ...`)
                raise _Found('unbalanced:else')
            prev = self.nmac; self.stmt()
        self.i += 1; self.nmac = mac                             # a macro inside a closed block opens nothing outside it
    def label(self, text, word):
        if not self.sw: raise _Found('unbalanced:' + word)
        s = self.sw[-1]
        if s is None: return
        if text in s: raise _Found('duplicate-case:' + text)
        s.add(text)
    def inner(self, loops=0, sw=None):
        self.loops += loops
        if sw is not None: self.sw.append(sw[0])
        try: self.stmt()
        finally:
            self.loops -= loops
            if sw is not None: self.sw.pop()
    def stmt(self):
        while True:                                              # the labels in front of a statement
            k, t = self.peek(); nx = self.peek(1)
            if (k, t) == ('w', 'case'):
                self.i += 1; lab = []
                while self.peek() != ('p', ':'):
                    if self.peek() in (('p', '('), ('p', '[')): a = self.i; self.group(); lab += [x[1] for x in self.tk[a:self.i]]; continue
                    k2, t2 = self.take()
                    if k2 == 'p' and t2 in ('?', ';', '{', '}'): raise Unread('case label')
                    lab.append(_label(t2) if k2 == 'n' else t2)
                if not lab: raise Unread('case label')
                self.i += 1; self.label(' '.join(lab), 'case')
            elif (k, t) == ('w', 'default') and nx == ('p', ':'): self.i += 2; self.label('default', 'default')
            elif k == 'w' and t not in _CTRL and nx == ('p', ':'):
                if t in self.labels and not self.local: raise _Found('redeclares-label:' + t)
                self.labels.add(t); self.i += 2
            else: break
        if (k, t) == ('p', '}'): return                          # a label at the end of a block: the compiler's business
        if (k, t) == ('p', '{'): return self.block()
        if not (k == 'w' and t in _CTRL): return self.expr()
        self.i += 1
        if t == 'if':
            while True:                                          # an `else if` chain is read in a loop, however long it is
                if self.peek() == ('w', 'constexpr'): self.i += 1
                self.cond(); self.stmt()
                if self.peek() != ('w', 'else'): return
                self.i += 1
                if self.peek() != ('w', 'if'): return self.stmt()
                self.i += 1
        if t == 'else': raise _Found('unbalanced:else')
        if t in ('while', 'for'): self.cond(); return self.inner(loops=1)
        if t == 'do':
            self.inner(loops=1)
            if self.take() != ('w', 'while'): raise Unread('do without while')
            self.cond(); return self.want(';')
        if t == 'switch': self.cond(); return self.inner(sw=[set()])
        if t in ('break', 'continue'):
            if not self.loops and (t == 'continue' or not self.sw): raise _Found('unbalanced:' + t)
            return self.want(';')
        if t == 'try':
            self.block()
            while self.peek() == ('w', 'catch'): self.i += 1; self.cond(); self.block()
            return
        if t == 'goto' and self.peek()[0] == 'w' and self.peek(1) == ('p', ';'): self.gotos.append(self.peek()[1])
        if t in ('return', 'goto'): self.i -= 1; return self.expr()
        raise Unread(t)
    def expr(self):
        """An expression or declaration statement: up to the `;` outside every bracket."""
        lead = self.i; k0, t0 = self.peek(); items = 0; rec = False
        name = k0 == 'w' and t0 not in _CTRL
        if name and t0 in self.mac: self.nmac += 1               # a statement led by a macro: what it opens is not known
        while True:
            k, t = self.peek()
            if k == 'p' and t in ('(', '['):
                self.group(); items += 1
                if name and items == 2 and self.i - 1 > lead + 1 and self.tk[lead + 1] == ('p', '(') and self.peek()[0] == 'w': self.nmac += 1      # `NAME(...) word`: a macro of that shape, known here or not
                continue
            if (k, t) == ('p', '{'):
                if name and items == 2 and self.tk[lead + 1] == ('p', '('):       # `NAME(...) {`: a macro heads the block - a loop, a condition or a switch for all this reading knows
                    self.loops += 1; self.sw.append(None)
                    try: self.block()
                    finally: self.loops -= 1; self.sw.pop()
                    self.nmac += 1; return
                if name and items == 1 and not rec: raise Unread('NAME {')
                self.group(); items += 1; k, t = self.peek()
                if (k, t) in (('p', '{'), ('p', '}')) or (k == 'w' and not rec): raise Unread('text behind a brace group')
                continue
            self.i += 1
            if k == 'e' or (k == 'p' and t in (')', ']', '}')): raise Unread('statement')
            if (k, t) == ('p', ';'): return
            if k == 'w':
                if t in _CTRL and self.i - 1 != lead: raise Unread('keyword inside a statement')
                if t in ('struct', 'union', 'enum', 'class'): rec = True
            items += 1

def structure(lines, macros=()):
    """Do the statements of the function definition in lines pair up -> '' when they do, 'kind:what' for the first place where they
    do not, None when the text is not read with certainty (no verdict):
      unbalanced:else          an `else` that no `if` takes (the `if` in front of it has an `else` already, or a block was closed between them)
      unbalanced:case / unbalanced:default      a label outside every switch
      unbalanced:break / unbalanced:continue    outside every loop (and switch, for break)
      duplicate-case:label     the same label twice in one switch (written alike, numbers by value; `default` twice)
      redeclares-label:name    a goto label twice in the function
      needs-label:name         `goto name` and no `name:` anywhere in the function (reported behind the others)
    Words in comments, strings and preprocessor lines are not statements. Not read (None): a body with a conditional directive or
    an #include, a keyword in the middle of a statement or braces that end no statement (a macro that stands for part of one),
    an `else` behind a statement led by a macro (macros = the names known as macros: such a statement may leave an `if` open).
    A block headed by `NAME(...)` is taken for a loop and a switch (nothing is reported about its break / continue / case)."""
    try: _Reader(tokens(lines), set(macros)).body(); return ''
    except _Found as e: return e.args[0]
    except (Unread, RecursionError): return None

# ---------------------------------------------------------------- line numbers: of the edited file, of the generated file, as the compiler counts
_LINE_DIR = re.compile(r'\s*#\s*(?:line\s+)?(\d+)(?:\s+"((?:\\.|[^"\\])*)")?\s*(?:\d+\s*)*$')

def presumed(lines, phys=None):
    """The name and number the compiler gives each line -> [(file | None, line) | None]. phys = the number each line has in the file the
    compiler reads (default: its position; None = the line is not in that file, it stays None). `#line N ["file"]` - and the
    `# N "file"` form of a preprocessed text - renumbers the lines behind it: the next line is line N of that file (None = the file
    itself, as long as no directive names one). This is the number of __LINE__, of the line table and of the compiler dumps."""
    S = _nocomment(lines); out = []; d = 0; f = None
    for i, l in enumerate(lines):
        g = (i + 1) if phys is None else phys[i]
        if g is None: out.append(None); continue
        out.append((f, g + d))
        m = _LINE_DIR.match(l) if S[i].lstrip().startswith('#') else None           # (not inside a block comment)
        if m:
            d = int(m.group(1)) - (g + 1)
            if m.group(2) is not None: f = m.group(2).replace('\\', '/').split('/')[-1]
    return out

def line_drift(lines, lm):
    """`#line` directives that are still in force where a pin says which line it is. lines = the text of an edited file with '@N' pins,
    lm = its LineMap. The text behind a pin '@N' is line N of the generated file; a `#line` in front of it that renumbers the lines
    (the usual use: a copy of a function given the line numbers of another place) has to be ended by a `#line` that names the real
    line again - else the compiler counts on from the wrong number and every row behind it, in the functions that follow too, is that
    many lines off, with no change of code to show it.
    -> [dict(line = the directive's line in the edited file (1-based), text, pin = N of the first pin it is still in force at, at = the
    edited-file line of the pinned text, counted = (file, line) the compiler counts there, off = lines it is off (None: another file),
    pins = how many pins it crosses, until = the edited-file line of the next directive - where the stretch it renumbers ends - or
    None when it runs to the end of the file)] - one entry per directive. A text the generator rejects (lm.exact False) is not judged.
    A pin whose text is the `#line` that ends the stretch (or that has only blank lines and comments up to that directive) is no
    such place: no code is counted from the wrong number there.
    The source alone cannot say which of the two numbers is meant: a stretch may be renumbered on purpose and its pins written as
    lines of the generated file (the directive lines themselves take up lines there). Whether the compiler's count is the one of
    the original is a question for the line table of a build (cli._drift_verdict)."""
    if not lm.exact: return []
    S = _nocomment(lines); out = []; last = None; hit = {}
    for i, l in enumerate(lines):
        if S[i].lstrip().startswith('#') and _LINE_DIR.match(l):
            if last in hit: hit[last]['until'] = i + 1
            last = i; continue
        if not l.startswith('@'): continue
        try: n = int(l[1:].split()[0])
        except (ValueError, IndexError): continue
        j = next((k for k in range(i + 1, len(lines)) if not lines[k].startswith('@') and lm.gen[k] is not None), None)
        if j is None or lm.gen[j] != n or last is None: continue
        c = lm.cc[j]
        if c == (lm.name, n): continue
        # The pinned text is itself the `#line` that ends the renumbered stretch (`@1143` / `#line 1144`), or nothing but blank
        # lines and comments stands between the pin and that directive: no line of code is counted from the wrong number -
        # the stretch is ended at the pin, which is what the warning asks for.
        d = next((k for k in range(j, len(lines)) if S[k].lstrip().startswith('#') and _LINE_DIR.match(lines[k])), None)
        if d is not None and not any(S[k].strip() for k in range(j, d) if not lines[k].startswith('@')): continue
        if last in hit: hit[last]['pins'] += 1; continue
        hit[last] = dict(line=last + 1, text=lines[last].strip(), pin=n, at=j + 1, counted=c, off=(c[1] - n) if c[0] == lm.name else None, pins=1, until=None); out.append(hit[last])
    return out

class LineMap:
    """The line numbers of one source file. Three numberings exist and they must not be mixed:
      src   the line in the file that is edited (1-based) - with '@N' pins this is not a line number the compiler ever sees
      gen   the line in the generated file (gen[i], None for a pin line and for a blank line the generator deletes)
      cc    (file, line) as the compiler counts it (cc[i]): gen with the `#line` directives applied - the number in the compiler
            dumps, in __LINE__ and in the line table, and therefore the number the original has for the line
    name = the name of the generated file (what the compiler calls it), src = the name of the edited file, exact = False when the
    generator rejects the text and the numbers are read from the pins alone (why says what it said)."""
    def __init__(self, name, src, lines, gen=None, exact=True, why=None):
        self.name = name; self.src = src; self.exact = exact; self.why = why
        self.gen = list(gen) if gen is not None else list(range(1, len(lines) + 1))
        self.cc = [None if c is None else (c[0] or name, c[1]) for c in presumed(lines, self.gen)]
        self.same = all(c is None or c == (name, i + 1) for i, c in enumerate(self.cc))      # no pin and no #line moves a line: one numbering
    def label(self, i):
        """Line i (0-based index into the edited file) as the compiler counts it: 'L257', or 'file:257' when a #line names another file."""
        c = self.cc[i] if 0 <= i < len(self.cc) else None
        if c is None: return 'src %d' % (i + 1)
        return 'L%d' % c[1] if c[0] == self.name else '%s:%d' % c
    def where(self, i):
        """label(i), with the line of the edited file behind it where that is another number: 'L257 (src 266)'."""
        c = self.cc[i] if 0 <= i < len(self.cc) else None
        return self.label(i) + (' (src %d)' % (i + 1) if c is not None and c != (self.name, i + 1) else '')
    def back(self):
        """{(file, line) as the compiler counts: [indices into the edited file]} - several for lines the generator joined."""
        out = {}
        for i, c in enumerate(self.cc):
            if c is not None: out.setdefault(c, []).append(i)
        return out
    def legend(self, key='L'):
        """One clause saying what the line labels mean (for the head of an output that names lines)."""
        if self.same: return '%s = line of %s' % (key, self.src)
        moved = any(c is not None and c != (self.name, g) for c, g in zip(self.cc, self.gen))
        return '%s = line of %s as compiled%s - the number in --dump, __LINE__ and the line table; (src N) = its line in %s%s' % (
            key, self.name, ' (#line directives applied)' if moved else '', self.src, '' if self.exact else ' [approximate: the line generator rejects this text - %s]' % self.why)
