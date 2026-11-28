"""scrub - forbidden-word check (before publishing). Runs without a project configuration.

`recoder scrub-list <ELF|directory...> -o list`  collects distinctive names from original binaries into a forbidden-word list:
    sym    names of defined symbols (functions, objects, FILE), C++ mangled names and their name parts, with clone / number suffixes
           (.part.N, name.1234) removed
    dwarf  CU names and build directories of DWARF (paths and path components), names of functions, variables, types, members
    str    identifier-like words from strings of 4+ characters in read-only / data sections, and long strings of three or more words (phrases)
  Common words are dropped: the built-in list (C/C++ keywords, common libc names) + the words of the reference texts given with
  `--common <file|directory>` (system headers, dictionaries, ...).
`recoder scrub-check <directory|file...> --words list`  looks for forbidden words in text files and in the printable strings of binaries
    (ELF files, objects, archives: symbol names, DWARF names and paths, strings); compressed containers are reported as not looked into.

List file (text, one entry per line, tab separated: kind, word, origin):
    w  identifier word - equal, case included, to a word delimited by identifier boundaries (characters other than [A-Za-z0-9_])
    p  phrase - contained verbatim (case sensitive) in the text
    i  substring - case insensitive (entries added by hand: user names, paths, e-mail addresses, product names)
The list itself is never put into the package (it is derived from private material).

Allow list: names that a list built from binaries inevitably contains although they are public (toolchain and C-library internals,
distribution package tokens, public product names) are listed with a reason in knowledge/scrub_allow.toml. Their hits are reported
separately as "allowed" and not counted. A project can add its own with [scrub] allow or --allow."""
import os, re, sys, fnmatch, tomllib

HERE = os.path.dirname(os.path.abspath(__file__))
ALLOW_FILE = HERE + '/knowledge/scrub_allow.toml'

TOKEN = re.compile(r'[A-Za-z_][A-Za-z0-9_]*')
BUILTIN_COMMON = set('''
auto break case char const continue default do double else enum extern float for goto if inline int long register restrict return short signed sizeof
static struct switch typedef union unsigned void volatile while bool true false class namespace template this throw try catch public private protected
virtual operator new delete using explicit friend mutable typename nullptr main printf fprintf sprintf snprintf vsnprintf puts putchar scanf sscanf malloc
calloc realloc free memcpy memmove memset memcmp strlen strcpy strncpy strcat strncat strcmp strncmp strchr strrchr strstr strtol strtoul atoi atof open
close read write ioctl fopen fclose fread fwrite fgets fputs fflush lseek mmap munmap socket bind listen accept connect send recv select poll usleep sleep
exit abort assert errno stdin stdout stderr NULL size_t ssize_t uint8_t uint16_t uint32_t uint64_t int8_t int16_t int32_t int64_t pthread_create
pthread_join pthread_mutex_lock pthread_mutex_unlock init exit start stop error warning info debug none name type value data size count index
length offset buffer string file path line func function test sample example home tmp usr var opt src lib include bin work build project projects
linux trunk user users root local share common system
'''.split())
PATTERNS = (('(e-mail)', re.compile(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}')),
            ('(home path)', re.compile(r'(?:/home/|/Users/|[A-Za-z]:\\Users\\)[A-Za-z0-9._-]+')))
MAIL_OK = ('@example.com', '@example.org', '@users.noreply.github.com')      # example addresses are not reported
SKIP_DIRS = ('.git', '__pycache__', '.mypy_cache', '.pytest_cache', 'node_modules')
STR_SECTIONS = ('.rodata', '.data', '.modinfo', '__ksymtab_strings')


# ---------------------------------------------------------------- building the list
def _elf_files(inputs):
    out = []
    for p in inputs:
        if os.path.isdir(p):
            for d, ds, fs in os.walk(p):
                ds[:] = sorted(x for x in ds if x not in SKIP_DIRS)
                out += [os.path.join(d, f) for f in sorted(fs)]
        else: out.append(p)
    r = []
    for p in out:
        try:
            with open(p, 'rb') as f:
                if f.read(4) == b'\x7fELF': r.append(p)
        except OSError: pass
    return r

_CLONE = re.compile(r'\.(constprop|part|isra|clone|lto_priv|cold)(\.\d+)*')
def _sym_names(n):
    """Symbol name -> names to put into the list (name without suffixes, parts of a mangled name)."""
    out = set(); n = n.split('@')[0]; b = re.sub(r'\.\d+$', '', _CLONE.sub('', n))
    for x in (n, b):
        if TOKEN.fullmatch(x): out.add(x)
    if b.startswith('_Z'):
        i = 2
        while i < len(b):                                # length-prefixed name parts (<length><name>) one after another
            m = re.match(r'\d+', b[i:])
            if not m: i += 1; continue
            k = int(m.group(0)); j = i + len(m.group(0)); part = b[j:j + k]
            if k and len(part) == k and TOKEN.fullmatch(part): out.add(part); i = j + k
            else: i = j
    return out

def _strings(data, minlen):
    for m in re.finditer(rb'[\x20-\x7e\t]{%d,}' % minlen, data): yield m.group(0).decode('ascii')

def _distinct(tok):
    """An identifier-like word that 'looks distinctive': it has an underscore or digit, or mixed case (not a plain English word)."""
    return '_' in tok.strip('_') or any(c.isdigit() for c in tok) or (tok != tok.lower() and tok != tok.upper() and not (tok[0].isupper() and tok[1:].islower()))

def load_common(paths):
    """Set of identifier words in the reference texts (files / directories) - the 'common words' to drop from the list."""
    S = set()
    for p in paths or ():
        fs = [p]
        if os.path.isdir(p):
            fs = []
            for d, ds, ns in os.walk(p):
                ds[:] = [x for x in ds if x not in SKIP_DIRS]
                fs += [os.path.join(d, n) for n in ns]
        for f in fs:
            try: b = open(f, 'rb').read(8 << 20)
            except OSError: continue
            if b'\0' in b[:4096]: continue
            S.update(TOKEN.findall(b.decode('utf-8', 'replace')))
    return S

def scan_elf(path, minlen=4):
    """One ELF -> {(kind, word): {origins}} (kind w = word, p = phrase). Common words are filtered by build_list."""
    from elftools.elf.elffile import ELFFile
    from elftools.elf.sections import SymbolTableSection
    out = {}
    def add(kind, w, src):
        if w: out.setdefault((kind, w), set()).add(src)
    with open(path, 'rb') as f:
        e = ELFFile(f)
        for sec in e.iter_sections():
            if isinstance(sec, SymbolTableSection):
                for s in sec.iter_symbols():
                    if not s.name or s['st_shndx'] == 'SHN_UNDEF': continue
                    t = s['st_info']['type']
                    if t == 'STT_FILE':
                        add('w', s.name if TOKEN.fullmatch(s.name) else '', 'sym'); add('p', s.name, 'sym')
                        for x in TOKEN.findall(os.path.splitext(s.name)[0]): add('w', x, 'sym')
                    elif t in ('STT_FUNC', 'STT_OBJECT', 'STT_NOTYPE', 'STT_TLS', 'STT_GNU_IFUNC'):
                        if s.name.startswith(('$', '.L')): continue
                        for x in _sym_names(s.name): add('w', x, 'sym')
            elif sec.name.startswith(STR_SECTIONS) and sec['sh_type'] != 'SHT_NOBITS':
                for st in _strings(sec.data(), minlen):
                    toks = TOKEN.findall(st)
                    for x in toks: add('w', x, 'str')
                    st2 = st.strip()
                    if len(st2) >= 16 and len([x for x in toks if len(x) >= 2]) >= 3: add('p', st2, 'str')
                    if '/' in st2 and re.fullmatch(r'[\w./\\:~+-]{6,}', st2) and st2.count('/') >= 2: add('p', st2, 'str')
        if e.has_dwarf_info():
            try:
                dw = e.get_dwarf_info()
                for cu in dw.iter_CUs():
                    for d in cu.iter_DIEs():
                        for an in ('DW_AT_name', 'DW_AT_comp_dir', 'DW_AT_linkage_name', 'DW_AT_MIPS_linkage_name'):
                            a = d.attributes.get(an)
                            if a is None or not isinstance(a.value, bytes): continue
                            v = a.value.decode('utf-8', 'replace')
                            if an == 'DW_AT_comp_dir' or (d.tag == 'DW_TAG_compile_unit' and an == 'DW_AT_name'):
                                v2 = v.replace('\\', '/'); add('p', v, 'dwarf')
                                for part in v2.split('/'):
                                    if len(part) >= minlen and part not in ('.', '..'):
                                        add('p' if not TOKEN.fullmatch(part) else 'w', part, 'dwarf')
                                        for x in TOKEN.findall(os.path.splitext(part)[0]): add('w', x, 'dwarf')
                            elif d.tag == 'DW_TAG_compile_unit': continue          # DW_AT_producer and the like
                            else:
                                for x in (_sym_names(v) if an != 'DW_AT_name' else TOKEN.findall(v)): add('w', x, 'dwarf')
            except Exception as x: sys.stderr.write('scrub: %s: could not read DWARF (%r) - symbols and strings only\n' % (path, x))
    return out

def build_list(inputs, minlen=4, extra=(), keep_common=False, common=None, out=None):
    """-> ([(kind, word, origin)], {origin: count}). extra = words added by hand ('i:text' 'w:word' 'p:phrase', no prefix = i)."""
    C = set() if keep_common else (BUILTIN_COMMON | set(common or ()))
    W = {}
    for p in _elf_files(inputs):
        try: d = scan_elf(p, minlen)
        except Exception as x: sys.stderr.write('scrub: %s: could not be read %r\n' % (p, x)); continue
        for k, v in d.items(): W.setdefault(k, set()).update(v)
        if out: out('  %s: %d candidates' % (os.path.basename(p), len(d)))
    rows = []
    for (kind, w), src in W.items():
        if kind == 'w':
            if len(w) < minlen or w in C or w.lower() in C: continue
            if src == {'str'} and not _distinct(w) and (not common or len(w) < 5): continue       # plain words inside strings: judged distinctive only with a reference text (5+ characters)
        else:
            toks = [x for x in TOKEN.findall(w) if len(x) >= 3]
            if not toks: continue
            if common and all((x in C or x.lower() in C) for x in toks): continue          # a phrase made only of words from the reference texts (a common phrase)
        rows.append((kind, w, ','.join(sorted(src))))
    for x in extra:
        x = x.strip()
        if not x or x.startswith('#'): continue
        k, _, w = x.partition(':') if x[:2] in ('i:', 'w:', 'p:') else ('i', ':', x)
        if w: rows.append((k, w, 'manual'))
    rows.sort(key=lambda r: (r[0], r[1].lower(), r[1]))
    cnt = {}
    for k, w, s in rows:
        for x in s.split(','): cnt[x] = cnt.get(x, 0) + 1
    return rows, cnt

def write_list(rows, path):
    L = ['# forbidden-word list made by recoder scrub-list - kind (w word / p phrase / i case-insensitive substring) <tab> word <tab> origin', '# This list is derived from private material: do not put it into a public repository.']
    L += ['%s\t%s\t%s' % (k, w.replace('\t', ' ').replace('\n', ' '), s) for k, w, s in rows]
    s = '\n'.join(L) + '\n'
    if path == '-': sys.stdout.write(s)
    else:
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True); open(path, 'w', encoding='utf-8').write(s)

def read_list(path):
    """-> (set of words, {anchor word: [phrases]}, [case-insensitive substrings (lower case)])"""
    W = set(); P = {}; I = []
    for l in open(path, encoding='utf-8', errors='replace').read().split('\n'):
        if not l or l.startswith('#'): continue
        f = l.split('\t')
        if len(f) == 1: k, w = 'i', f[0]
        else: k, w = f[0], f[1]
        if k == 'w': W.add(w)
        elif k == 'p':
            toks = TOKEN.findall(w); a = max(toks, key=len) if toks else None            # a phrase is only searched for when its longest word is in the file
            P.setdefault(a, []).append(w)
        else: I.append(w.lower())
    return W, P, I


# ---------------------------------------------------------------- checking
PACKED = ((b'\x1f\x8b', 'gzip'), (b'PK\x03\x04', 'zip'), (b'\xfd7zXZ\x00', 'xz'), (b'BZh', 'bzip2'), (b'\x28\xb5\x2f\xfd', 'zstd'), (b'7z\xbc\xaf\x27\x1c', '7z'))
_ASCII = re.compile(rb'[\x20-\x7e\t]{4,}')
_WIDE = re.compile(rb'(?:[\x20-\x7e]\x00){4,}')

def packed_kind(b):
    """Name of the compressed container a file starts with (its inside is not readable as strings), or None."""
    for magic, name in PACKED:
        if b.startswith(magic): return name
    return None

def binary_text(b, path=None):
    """The printable strings of a binary (runs of 4+ ASCII characters, also UTF-16LE), one per line - symbol tables, DWARF names and
    paths, read-only strings and section names of an ELF / archive are all stored that way. Compressed ELF sections are decompressed."""
    parts = [m.group(0).decode('ascii') for m in _ASCII.finditer(b)]
    parts += [m.group(0).decode('utf-16-le') for m in _WIDE.finditer(b)]
    if b[:4] == b'\x7fELF' and path:
        try:
            from elftools.elf.elffile import ELFFile
            with open(path, 'rb') as f:
                for sec in ELFFile(f).iter_sections():
                    if sec.name.startswith('.zdebug') or (sec['sh_flags'] & 0x800):          # SHF_COMPRESSED / legacy .zdebug_*
                        parts += [m.group(0).decode('ascii') for m in _ASCII.finditer(sec.data())]
        except Exception: pass
    return '\n'.join(parts)

def _text_files(paths, exclude=()):
    for p in paths:
        if os.path.isfile(p): yield p, os.path.basename(p); continue
        for d, ds, fs in os.walk(p):
            ds[:] = sorted(x for x in ds if x not in SKIP_DIRS)
            for f in sorted(fs):
                full = os.path.join(d, f); rel = os.path.relpath(full, p)
                if any(fnmatch.fnmatch(rel, e) or fnmatch.fnmatch(f, e) for e in exclude): continue
                yield full, rel

class Allow:
    """Allow rules: exact words, case-insensitive substrings and regexes (full match on a word), each with the reason it is public."""
    def __init__(self):
        self.words = {}; self.ci = {}; self.rx = []
    def add(self, words=(), substrings=(), patterns=(), reason=''):
        for w in words: self.words[w] = reason
        for w in substrings: self.ci[w.lower()] = reason
        for r in patterns: self.rx.append((re.compile(r), reason))
        return self
    def load(self, path):
        with open(path, 'rb') as f: d = tomllib.load(f)
        for x in d.get('allow', []): self.add(x.get('words', ()), x.get('substrings', ()), x.get('patterns', ()), x.get('reason', ''))
        return self
    def reason(self, word):
        """Reason why a hit is allowed, or None. `word` is a list word, a phrase, or a lower-cased substring entry."""
        if word in self.words: return self.words[word]
        if word.lower() in self.ci: return self.ci[word.lower()]
        for r, why in self.rx:
            if r.fullmatch(word): return why
        return None

def default_allow(extra=(), packaged=True):
    """The packaged allow list (knowledge/scrub_allow.toml) plus words given by the project / command line."""
    a = Allow()
    if packaged and os.path.isfile(ALLOW_FILE): a.load(ALLOW_FILE)
    if extra: a.add(words=extra, substrings=extra, reason='allowed by the project configuration or --allow')
    return a

def check(paths, wordlist, top=40, show=6, exclude=(), allow=(), packaged_allow=True):
    """Text files are checked as they are; a binary (NUL byte near its start) through its printable strings (binary_text); a compressed
    container (gzip, zip, xz ...) cannot be looked into and is listed under `skipped` (its name is still checked).
    -> dict(files, binaries, skipped, hits, nwords, by_file=[{file, hits, words=[(word, count)]}], by_word=[(word, count, files)], names=[files with a forbidden word in their name],
               allowed=[(word, count, reason)])  - hits of allowed words are listed under `allowed` and not counted."""
    W, P, I = read_list(wordlist)
    A = allow if isinstance(allow, Allow) else default_allow(allow, packaged_allow)
    by_file = []; words = {}; nfiles = 0; skipped = []; binaries = []; names = []; allowed = {}
    FN = '(file name) '
    def settle(hit):
        """Move allowed words out of the hit table of one file."""
        for k in list(hit):
            if k.startswith(('(e-mail)', '(home path)')): continue
            why = A.reason(k[len(FN):] if k.startswith(FN) else k)
            if why is not None:
                e = allowed.setdefault(k, [0, why]); e[0] += hit.pop(k)
        return hit
    for full, rel in _text_files(paths, exclude):
        hit = {}
        low = rel.lower()
        for t in set(TOKEN.findall(rel)) & W: hit[FN + t] = 1
        for s in I:
            if s in low: hit[FN + s] = 1
        try: b = open(full, 'rb').read()
        except OSError: continue
        pk = packed_kind(b)
        if pk:                                           # a compressed container: only its name can be checked
            skipped.append(rel); hit = settle(hit)
            if hit: names.append(rel); by_file.append(dict(file=rel, hits=sum(hit.values()), words=sorted(hit.items(), key=lambda kv: (-kv[1], kv[0]))))
            continue
        if b'\0' in b[:8192]: binaries.append(rel); s = binary_text(b, full)          # a binary: its printable strings are checked like a text
        else: nfiles += 1; s = b.decode('utf-8', 'replace')
        toks = {}
        for t in TOKEN.findall(s): toks[t] = toks.get(t, 0) + 1
        for t in set(toks) & W: hit[t] = hit.get(t, 0) + toks[t]
        for a in set(toks) & set(P):
            for ph in P[a]:
                n = s.count(ph)
                if n: hit[ph] = hit.get(ph, 0) + n
        for ph in P.get(None, ()):
            n = s.count(ph)
            if n: hit[ph] = hit.get(ph, 0) + n
        if I:
            sl = s.lower()
            for x in I:
                n = sl.count(x)
                if n: hit[x] = hit.get(x, 0) + n
        for lab, rx in PATTERNS:                        # built-in patterns independent of the list (e-mail addresses, home directory paths)
            for m in rx.finditer(s):
                if lab == '(e-mail)' and m.group(0).lower().endswith(MAIL_OK): continue
                k = '%s %s' % (lab, m.group(0)[:40]); hit[k] = hit.get(k, 0) + 1
        hit = settle(hit)
        if any(k.startswith(FN) for k in hit): names.append(rel)
        if hit:
            by_file.append(dict(file=rel, hits=sum(hit.values()), words=sorted(hit.items(), key=lambda kv: (-kv[1], kv[0]))))
            for w, n in hit.items():
                e = words.setdefault(w, [0, 0]); e[0] += n; e[1] += 1
    by_file.sort(key=lambda x: (-x['hits'], x['file']))
    return dict(files=nfiles, skipped=skipped, binaries=binaries, hits=sum(x['hits'] for x in by_file), nwords=len(words), by_file=by_file,
                by_word=sorted(((w, n, k) for w, (n, k) in words.items()), key=lambda x: (-x[1], x[0])), names=names, list_size=len(W) + sum(len(v) for v in P.values()) + len(I),
                allowed=sorted(((w, n, why) for w, (n, why) in allowed.items()), key=lambda x: (-x[1], x[0])))

def fmt(res, top=40, show=6):
    L = ['forbidden-word list of %d entries · %d text files checked · %d binaries checked through their printable strings · %d files with forbidden words · %d hits · %d distinct words' % (
        res['list_size'], res['files'], len(res.get('binaries', ())), len(res['by_file']), res['hits'], res['nwords'])]
    if res['skipped']: L.append('NOT looked into (compressed containers, name only): %s' % ', '.join(res['skipped'][:12]) + (' ...' if len(res['skipped']) > 12 else ''))
    if res['by_file']:
        L.append('%7s %5s  %-52s %s' % ('hits', 'words', 'file', 'most frequent forbidden words'))
        for x in res['by_file'][:top]:
            L.append('%7d %5d  %-52s %s' % (x['hits'], len(x['words']), x['file'][:52], ', '.join('%s×%d' % (w[:28], n) for w, n in x['words'][:show])))
        if len(res['by_file']) > top: L.append('  ... %d more files (--top)' % (len(res['by_file']) - top))
        L.append('most frequent: ' + ', '.join('%s×%d (%d files)' % (w[:32], n, k) for w, n, k in res['by_word'][:20]))
    else: L.append('no forbidden words')
    al = res.get('allowed') or []
    if al:
        L.append('allowed, not counted: %d hits of %d words (public names - reasons in knowledge/scrub_allow.toml or the project configuration)' % (sum(n for _, n, _ in al), len(al)))
        by = {}
        for w, n, why in al: by.setdefault(why, []).append('%s×%d' % (w[:28], n))
        for why, ws in by.items(): L.append('  [%s] %s%s' % (why, ', '.join(ws[:show * 2]), ' ...' if len(ws) > show * 2 else ''))
    return '\n'.join(L)
