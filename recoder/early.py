"""early - the order in which GCC takes the functions of a translation unit through its early passes, simulated from a dump
of the call graph, and asked `what if a function had its address taken / a call less`.

The early passes (early inlining among them) run function by function in the order `ipa_reverse_postorder` gives the call
graph (ipa-utils.c of GCC 4.9): callees before their callers, the trees of the depth-first search in the order of the
symbol table. The order shows in no function's code - but the compiler writes the abstract instance of an inline function
into the debug information when it FIRST inlines it, so the order of those entries below the compilation unit (`recoder
dies`) follows it, and so can what later passes decide between equals. An edit that gives a function one call more, makes
one a leaf, or takes the address of one changes the order for functions it does not touch.

What the simulator reads: the `Symbol table:` of `-fdump-ipa-visibility` (<source>.NNNi.visibility) - the nodes in the order
the compiler walks them, of each its visibility, `Address is taken.`, its callers in the order of its caller list, the
aliases that refer to it. What it does with it is the function of the compiler: pass 0 starts a search at every function
that is externally visible, whose address is not taken and that is no alias, pass 1 at every function left; a search goes
from a function to its CALLERS (and to its aliases) depth first; an edge from an always-inline caller to a callee that is
not always-inline is not followed; the functions are processed in the reverse of the order the search leaves them in.
The dump does not print the always_inline attribute: a function with a body that is `external` and not externally visible -
an `extern inline` function with a body, as the checked wrappers of the C library (memcpy, sprintf ... with
_FORTIFY_SOURCE) are - counts as always-inline; others can be named (always=).

  load(dump)                          the functions of the symbol table of a dump -> [dict(name, uid, key, callers, aliases,
                                      addr, vis, flags, alias, body)]
  order(nodes, addr=(), drop=(), always=())   the early order -> (names in processing order, {name: (the function the search
                                      came from, the root of its tree, pass)}); addr: functions to treat as address-taken,
                                      drop: (callee, caller) edges to leave out - a what-if without compiling
  dump_order(einline)                 the functions of a `-fdump-tree-einline` dump in the order the pass took them
  first_inlined(einline)              per function of that dump the callees that are inlined there for the first time in the
                                      unit - the order the abstract instances are written in by this pass
  check(dump, einline)                is the simulated order the order of the einline dump?

Verified: GCC 4.9.3 (arm-linux-gnueabi, -O3, C++ with the checked C library wrappers): the simulated order was the order of
the einline dump for all 177 functions of a unit, for the base and for a variant that moves three abstract instances; the
packaged fixture (tests/fixtures/dies) is checked by selftest. GCC 5.4 (arm-linux-gnueabihf, -O2): the source of the
fixture, 10 of 10 functions, plain and -DWIP - a small unit, no more. Another version of the compiler may walk the graph
another way: check() says whether the simulation holds for a dump before it is used.

Command: recoder early <visibility dump> [--einline DUMP] [--first] [--range LO,HI] [--tree] [--callers NAME] [--addr NAME]
[--drop CALLEE:CALLER] [--always NAME]"""
import re, os

class DumpError(Exception): pass

_NODE = re.compile(r'^(\S+)/(\d+) \((.*)\) @0x')
DUMP = '-fdump-ipa-visibility'; EINLINE = '-fdump-tree-einline'

def load(dump):
    """The function nodes of the `Symbol table:` of an IPA dump (the first one of the file), in the order of the dump."""
    with open(dump, errors='replace') as f: L = f.read().split('\n')
    if 'Symbol table:' not in L: raise DumpError('%s: no `Symbol table:` in it - the order is read from a dump of %s (<source>.NNNi.visibility)' % (os.path.basename(dump), DUMP))
    nodes = []; cur = None; i0 = L.index('Symbol table:')
    for l in L[i0 + 1:]:
        m = _NODE.match(l)
        if m:
            cur = dict(name=m.group(1), uid=m.group(2), key=m.group(1) + '/' + m.group(2), pretty=m.group(3), fn=False, callers=[], aliases=[], addr=False, vis='', flags='', alias=False); nodes.append(cur); continue
        if cur is None: continue
        if l and not l.startswith(' ') and not _NODE.match(l) and nodes and l.endswith(':'): break        # (the next part of the dump)
        if l.startswith('  Type: function'): cur['fn'] = True; cur['alias'] = ' alias' in l
        elif l.startswith('  Type: variable'): cur['fn'] = False
        elif l.startswith('  Visibility:'): cur['vis'] = l
        elif l.strip() == 'Address is taken.': cur['addr'] = True
        elif l.startswith('  Function flags:'): cur['flags'] = l
        elif l.startswith('  Referring:'): cur['aliases'] = ['%s/%s' % x for x in re.findall(r'(\S+?)/(\d+) \(alias\)', l[len('  Referring:'):])]
        elif l.startswith('  Called by:'): cur['callers'] = ['%s/%s' % x for x in re.findall(r'(\S+)/(\d+) \(', l[len('  Called by:'):])]
    fns = [n for n in nodes if n['fn']]
    for n in fns: n['body'] = 'body' in n['flags']
    if not fns: raise DumpError('%s: the symbol table names no function' % os.path.basename(dump))
    return fns

def resolve(nodes, name):
    """A function as the command line names it -> its name in the symbol table: the name itself (the symbol), or the name the
    source has for it (`f` for `_Z1fi`) when one function alone has it. DumpError when none or several do."""
    if any(n['name'] == name for n in nodes): return name
    c = sorted({n['name'] for n in nodes if _callee(n['pretty']) == name})
    if len(c) == 1: return c[0]
    if c: raise DumpError('%s names several functions of the symbol table: %s - give the symbol' % (name, ', '.join(c[:6])))
    import difflib
    near = difflib.get_close_matches(name, [n['name'] for n in nodes] + [_callee(n['pretty']) for n in nodes], 4, 0.6)
    raise DumpError('no function %s in the symbol table%s' % (name, ' (close: %s)' % ', '.join(dict.fromkeys(near)) if near else ''))

def _always(n, more=()):
    """Does the node count as always-inline (see the module text)?"""
    return n['name'] in more or (n['body'] and 'external public' in n['vis'] and 'externally_visible' not in n['vis'] and 'comdat' not in n['vis'])

def order(nodes, addr=(), drop=(), always=()):
    """ipa_reverse_postorder of GCC 4.9 over the nodes of load() -> (the functions with a body in the order the early passes
    take them, {name: (the function the search came from, the root of its tree, pass 0 | 1)}).
    addr: names to treat as address-taken; drop: (callee, caller) pairs whose call edges are left out; always: names to treat
    as always-inline besides the ones the dump shows to be."""
    by = {n['key']: n for n in nodes}; addr = set(addr); drop = set(drop)
    callers = {n['key']: [c for c in n['callers'] if (n['name'], c.rsplit('/', 1)[0]) not in drop] for n in nodes}
    taken = {n['key'] for n in nodes if n['addr'] or n['name'] in addr}
    post = []; seen = set(); parent = {}
    for p in range(2):
        for n in nodes:
            k = n['key']
            if k in seen: continue
            if not p and (k in taken or n['alias'] or 'externally_visible' not in n['vis']): continue
            stack = [[k, list(callers[k]), list(n['aliases'])]]; seen.add(k)
            while stack:
                while True:
                    top = stack[-1]; n2 = None
                    while top[1] and n2 is None:
                        n2 = top[1].pop(0)
                        if n2 in by and _always(by[n2], always) and not _always(by[top[0]], always): n2 = None      # (an edge from an always-inline caller to a callee that is not: not followed)
                    while top[2] and n2 is None: n2 = top[2].pop(0)
                    if n2 is None: break
                    if n2 not in seen and n2 in by:
                        seen.add(n2); parent[by[n2]['name']] = (by[top[0]]['name'], n['name'], p)
                        stack.append([n2, list(callers[n2]), list(by[n2]['aliases'])])
                post.append(stack.pop()[0])
    return [by[k]['name'] for k in reversed(post) if by[k]['body']], parent

_FN = re.compile(r'^;; Function (.*) \((\S+), funcdef_no')
_INL = re.compile(r'^\s*Inlining (.*) into (.*?)( \(always_inline\))?\.$')

def dump_order(einline):
    """The functions (symbols) of a `-fdump-tree-einline` dump in the order of its `;; Function` headers."""
    with open(einline, errors='replace') as f: out = [m.group(2) for m in map(_FN.match, f) if m]
    if not out: raise DumpError('%s: no `;; Function ... (symbol, funcdef_no=...)` header in it - the processing order is read from a dump of %s (<source>.NNNt.einline)' % (os.path.basename(einline), EINLINE))
    return out

def _callee(s):
    """`Inlining <callee> into <caller>`: the name of the callee without its parameters and template arguments."""
    s = re.sub(r'\[with .*$', '', s).strip(); depth = 0
    for i, ch in enumerate(s):
        if ch == '<': depth += 1
        elif ch == '>': depth -= 1
        elif ch == '(' and depth == 0: s = s[:i]; break
    for _ in range(3): s = re.sub(r'<[^<>]*>', '', s)
    return (s.split() or ['?'])[-1].split('::')[-1].lstrip('*&')

def first_inlined(einline):
    """-> [(index, function symbol, [callees inlined there for the first time in the unit])] for the functions of an einline
    dump, in its order: the order in which this pass writes the abstract instances of inline functions."""
    out = []; seen = set()
    with open(einline, errors='replace') as f:
        for l in f:
            m = _FN.match(l)
            if m: out.append([len(out), m.group(2), []]); continue
            m = _INL.match(l)
            if m and out:
                c = _callee(m.group(1))
                if c not in seen: seen.add(c); out[-1][2].append(c)
    if not out: raise DumpError('%s: no function header in it (a dump of %s)' % (os.path.basename(einline), EINLINE))
    return [tuple(x) for x in out]

def check(dump, einline, **kw):
    """The simulated order against the order of an einline dump of the same compile -> dict(sim, dump = numbers of functions,
    same, differ = places where they differ, first = [(place, simulated, dump)])."""
    proc, _ = order(load(dump), **kw); E = dump_order(einline); se = set(E); P = [x for x in proc if x in se]
    d = [i for i in range(min(len(E), len(P))) if E[i] != P[i]]
    return dict(sim=len(P), dump=len(E), same=not d and len(P) == len(E), differ=len(d) + abs(len(E) - len(P)), first=[(i, P[i], E[i]) for i in d[:8]])

def run(dump, einline=None, first=False, rng=None, tree=False, callers=None, addr=(), drop=(), always=(), out=print):
    """The command -> dict(dump, funcs = the order, check = check() | None, ok)."""
    nodes = load(dump); addr = [resolve(nodes, x) for x in addr]; always = [resolve(nodes, x) for x in always]; drop = [(resolve(nodes, a), resolve(nodes, b)) for a, b in drop]
    callers = resolve(nodes, callers) if callers else None
    proc, parent = order(nodes, addr=addr, drop=drop, always=always); res = dict(dump=dump, funcs=proc, check=None, ok=True, what_if=bool(addr or drop or always))
    pos = {n: i for i, n in enumerate(proc)}; lo, hi = rng if rng else (0, len(proc) - 1)
    if addr or drop or always:
        base, _ = order(nodes); moved = [n for n in proc if n in base and base.index(n) != pos[n]]; bpos = {n: i for i, n in enumerate(base)}
        res['moved'] = [dict(func=n, before=bpos[n], after=pos[n]) for n in moved]
        out('what-if (%s): %d of %d functions are taken at another place than in the dump%s' % (
            ', '.join(['address of %s taken' % x for x in addr] + ['call %s <- %s left out' % p for p in drop] + ['%s always-inline' % x for x in always]), len(moved), len(proc),
            ': ' + ', '.join('%s %d -> %d' % (n, bpos[n], pos[n]) for n in moved[:12]) + (' ...' if len(moved) > 12 else '') if moved else ''))
    if einline and not (addr or drop or always):
        c = check(dump, einline); res['check'] = c; res['ok'] = c['same']
        out('early order: %d functions simulated, %d in the einline dump - %s' % (c['sim'], c['dump'], 'the simulated order is the compiler\'s' if c['same'] else
            'NOT the compiler\'s at %d place(s), first: %s' % (c['differ'], ', '.join('%d simulated %s | dump %s' % x for x in c['first'][:4]))))
    if callers:
        cs = []
        for n in nodes:
            if n['name'] == callers:
                for c in n['callers']:
                    c = c.rsplit('/', 1)[0]
                    if c not in cs: cs.append(c)
        res['callers'] = sorted((pos[c], c) for c in cs if c in pos)
        out('callers of %s by their place in the early order: %s' % (callers, ', '.join('%d %s' % x for x in res['callers']) or '-'))
    elif first:
        if not einline: raise DumpError('--first reads the einline dump: give it with --einline (a dump of %s)' % EINLINE)
        F = first_inlined(einline); res['first'] = [dict(index=i, func=f, callees=cs) for i, f, cs in F if cs]
        out('functions first inlined, in the order of the einline dump (place, function: callees inlined there for the first time in the unit):')
        for i, f, cs in F:
            if cs and lo <= i <= hi: out('  %4d %-44s %s' % (i, f[:44], ' '.join(cs)))
    elif rng or tree or not (einline or addr or drop or always):          # (the order itself: when asked for a stretch of it, or for nothing else)
        out('early order of %s: %d functions with a body (place, function%s)' % (os.path.basename(dump), len(proc), ' <- the function the search came from, the root of its tree, pass' if tree else ''))
        for i in range(max(0, lo), min(hi, len(proc) - 1) + 1):
            p = parent.get(proc[i])
            out('  %4d %s%s' % (i, proc[i], ('   <- %s, root %s, pass %d' % p if p else '   (root)') if tree else ''))
    return res
