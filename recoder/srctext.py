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
