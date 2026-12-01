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

def find_func(lines, name):
    """Function definition in lines as [start, end] (0-based, end inclusive), or None."""
    nrx = r'\s*::\s*'.join(re.escape(x) for x in name.split('::')) if '::' in name else re.escape(name)
    pat = re.compile(r'^(?![\s#@/{}]).*(?<![\w~])%s\s*\(' % nrx) if '::' in name else re.compile(r'^(?![\s#@/{}]).*(?<![\w:])%s\s*\(' % nrx)      # the definition of a qualified name (Class::name) is looked up by the qualified name only
    for i, l in enumerate(lines):
        if not pat.match(l): continue
        # is it a definition: '{' comes before the next ';'
        j = i; depth = 0; found = None
        while j < len(lines) and j < i + 15:
            s = _strip(lines[j]) if not lines[j].startswith('@') else ''
            if j == i: s = s[re.search(nrx, s).start():] if '::' in name else s[s.index(name):]
            for ch in s:
                if ch == '(': depth += 1
                elif ch == ')': depth -= 1
                elif ch == ';' and depth == 0: found = 'proto'; break
                elif ch == '{' and depth == 0: found = 'def'; break
            if found: break
            j += 1
        if found != 'def': continue
        d = 0; k = j; started = False
        while k < len(lines):
            if not lines[k].startswith('@'):
                for ch in _strip(lines[k]):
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
        s = _strip(l); r = ''; i = 0
        while i < len(s):
            if inc:
                j = s.find('*/', i)
                if j < 0: i = len(s)
                else: inc = False; i = j + 2
            elif s.startswith('/*', i): inc = True; i += 2
            else: r += s[i]; i += 1
        out.append(r)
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

def func_spans(lines):
    """Every function definition at file scope -> [(first line of the header, line of the opening brace, last line, name)] (0-based, inclusive).
    Blocks that are not functions (struct / enum / initialisers) and preprocessor lines are skipped; class bodies are not looked into."""
    S = _nocomment(lines); out = []; depth = 0; head = None; open_at = None; cont = False
    for k, s in enumerate(S):
        if cont or s.lstrip().startswith('#'):
            cont = s.rstrip().endswith('\\'); continue
        if depth == 0 and head is None and s.strip(): head = k
        for n, ch in enumerate(s):
            if ch == '{':
                if depth == 0: open_at = (k, n)
                depth += 1
            elif ch == '}':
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
