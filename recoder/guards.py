"""Source checks of the apply path (the gate). Diagnostic markers belong in scratch copies only - the final apply
(apply, apply-patch, crossport --apply) rejects them. The marker list is [diag] markers of the configuration (default
config.DEFAULT_DIAG). There is no override (--force does not get past it)."""
from . import config

def _markers():
    c = config.get(required=False)
    return c.diag_markers if c is not None else config.DEFAULT_DIAG

def diag_hits(old, new, markers=None):
    """old/new = {file: text}. Lines of the new text that hold a diagnostic marker and were not in the old text -> [(file, marker, line number, line)]."""
    markers = markers or _markers(); out = []
    for f, s in new.items():
        o = old.get(f, '')
        if o == s: continue
        have = {}
        for l in o.split('\n'):
            if any(m in l for m in markers): have[l.strip()] = have.get(l.strip(), 0) + 1
        for i, l in enumerate(s.split('\n')):
            ms = [m for m in markers if m in l]
            if not ms: continue
            k = l.strip()
            if have.get(k, 0) > 0: have[k] -= 1; continue
            out.append((f, ms[0], i + 1, l.strip()[:160]))
    return out

def check(old, new, out=print):
    """True when the change may be applied. Prints the reason and returns False when it introduces a diagnostic marker."""
    h = diag_hits(old, new)
    if not h: return True
    out('not applied: the change contains diagnostic markers (%d lines) - diagnose in a copy only and apply the natural source form instead (--force does not override this)' % len(h))
    for f, m, n, l in h[:6]: out('  %s:%d [%s] %s' % (f, n, m, l))
    return False

# ---------------------------------------------------------------- strict checks of manual edits (apply-patch --strict, the MCP submit_patch tool)
# `run` / `apply` judge generated variants (risky = calls were added, illusory = only functions the variant did not edit newly match).
# A manual edit can do the same things, so the strict mode applies the same two rules to it, attributed per function:
#   call-added  a function gained calls and is not byte-verified (match / align) after the edit - calls of a function that matches the
#               original are proven by its bytes and pass
#   illusory    the match count rose, but none of the newly matching functions was edited (and nothing outside functions was changed):
#               the gain is a side effect (alignment, literal-pool position, clone numbering) of code that is still wrong
def _ok(s): return s['grade'] in ('match', 'align')

def _bodies(lines, drop):
    """Text of the function bodies only (line structure kept): everything at file scope, comments, strings and the functions named in `drop` are blanked."""
    from . import srctext
    S = srctext._nocomment(lines); out = [''] * len(S); gone = set()
    for h0, hk, k, name in srctext.func_spans(lines):
        if name in drop: gone.update(range(h0, k + 1))
    depth = 0; cont = False
    for i, s in enumerate(S):
        if cont or s.lstrip().startswith('#'):
            cont = s.rstrip().endswith('\\'); continue
        r = ''
        for ch in s:
            if ch == '{': depth += 1; r += ' '; continue
            if ch == '}': depth -= 1
            r += ch if depth > 0 else ' '
        if i not in gone: out[i] = r
    return out

def src_namer(t):
    """Symbol -> the name of its function in the source of target t (clone suffixes dropped; `Class::method` where the target has them)."""
    import re; from . import core
    return lambda sym: core.src_name(t, re.sub(r'\.(constprop|part|isra|clone|lto_priv)(\.\d+)?', '', sym))

def edited_funcs(F0, F, linkage=False):
    """F0 / F = {file: text} before / after -> (names of the functions whose text the edit changes - written, added or removed; blank
    lines and pins aside -, does it change anything outside the functions (file scope: a declaration, a macro, a `#line`)).
    linkage: functions inside `extern "C" { }` / `namespace { }` are functions too (srctext.func_spans)."""
    import difflib
    from . import srctext
    ed = set(); scope = False
    for f, s in F.items():
        o = F0.get(f, '')
        if o == s: continue
        A = o.split('\n'); B = s.split('\n'); SA = srctext.func_spans(A, linkage); SB = srctext.func_spans(B, linkage)
        ta = {n: A[h:k + 1] for h, hk, k, n in SA}; tb = {n: B[h:k + 1] for h, hk, k, n in SB}
        code = lambda L: [x for x in srctext._nocomment(L)]
        raw = lambda L: [x.split() for x in L if x.strip() and not x.startswith('@')]            # the text as written (strings included), blank lines and pins aside
        ed |= {n for n in set(ta) | set(tb) if raw(ta.get(n, [])) != raw(tb.get(n, []))}
        ina = {i for h, hk, k, n in SA for i in range(h, k + 1)}; inb = {i for h, hk, k, n in SB for i in range(h, k + 1)}
        CA = code(A); CB = code(B)
        for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, A, B, autojunk=False).get_opcodes():
            if tag == 'equal': continue
            if any(i not in ina and CA[i].strip() for i in range(i1, i2)) or any(j not in inb and CB[j].strip() for j in range(j1, j2)): scope = True
    return ed, scope

def strict(t, F0, F, b, v, name_of=None):
    """F0 / F = {file: text} before / after, b / v = full-build results with the per-function state (res['lint'] of search.fullbuild).
    -> dict(state (False = no per-function state: nothing can be judged), new_match, edited, scope_change, illusory, call_added)."""
    from . import srctext
    if name_of is None: name_of = src_namer(t)          # (state keys carry clone suffixes without their number)
    sb, sv = b.get('lint'), v.get('lint')
    if sb is None or sv is None: return dict(state=False, new_match=[], edited=[], scope_change=False, illusory=False, call_added=[])
    bad = {name_of(n) for n, s in sv.items() if not _ok(s)}                      # a source function is verified only when all its symbols (body, clones, pieces) are
    okn = {name_of(n) for n, s in sv.items() if _ok(s)} - bad
    newm = sorted({name_of(n) for n, s in sv.items() if _ok(s) and not (n in sb and _ok(sb[n]))})
    edited, scope = edited_funcs(F0, F)
    calls = srctext.call_added({f: '\n'.join(_bodies(s.split('\n'), okn)) for f, s in F0.items() if F.get(f, s) != s},
                              {f: '\n'.join(_bodies(s.split('\n'), okn)) for f, s in F.items() if F0.get(f) != s})
    ill = bool(v.get('match', 0) > b.get('match', 0) and not (set(newm) & edited) and not scope)
    return dict(state=True, new_match=newm, edited=sorted(edited), scope_change=scope, illusory=ill, call_added=calls)
