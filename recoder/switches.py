"""The jump tables of a function, original against rebuild: which case value leads to which body, and in which order the bodies
stand in the source.

A `switch` that the compiler turns into a table jump (`cmp rX, #N ; ldrls pc, [pc, rX, lsl #2]` with a word table, `addls pc, pc, rX,
lsl #2` with a table of branches, `tbb` / `tbh`, a Thumb-2 word table) leaves the table in the code: entry i is where case value
low + i leads. The body a value leads to is the code reached from its entry and from no other entry of the table (what the bodies
share - the code behind the switch, a tail the compiler merged - belongs to none). For each table of the original and its partner
in the rebuild this module puts side by side, per body:

  values    the case values that lead to it (`default`: where a value outside the table goes)
  at        where it begins, as an offset in the function of each side
  lines     the source lines it has code for (line table; an inlined call counts as the line of the call - DW_AT_call_line of the
            outermost inlined entry - so the lines are those of the function itself)
  content   what it does, as far as it can be read without running it: the calls (with the constant and string arguments the value
            tracking of lint finds), the constants it compares with and loads, the inlined callees

and reads from it:

  source order   the bodies in the order of their first source line, original | rebuild. That order is the order the case bodies
                 are written in - the original's is an estimate of its source. Where it differs the case bodies of the rebuild
                 stand in another order than in the original source: every body may be at the right case, every call line of
                 the debug information may look right (the layout follows the source order, so both are turned round together),
                 and still the code differs. Only where both sides have a line table.
  content        a body of the rebuild whose content is that of another case of the original (the bodies paired by what they
                 do): the case labels are exchanged, which is another program. Without a line table this pairing is all there is.
  layout         the bodies in the order of their addresses. The compiler lays the blocks out by its own rules, so this order
                 alone says little - beside a source order that agrees it shows what is left to block placement.

A switch the compiler turned into compares has no table and is not seen here."""
import os, bisect, collections

TOK = 6                 # tokens of the content of a body that a table row shows
ROWS = 40               # bodies of one table that the text shows

def _succ(F):
    """Successors of every instruction of a decoded function (lint.Fn): {index: [indexes]}."""
    ins = F.ins; at = {I.o: n for n, I in enumerate(ins)}; S = {}
    for n, I in enumerate(ins):
        f = I.flow; nx = [n + 1] if (n + 1 < len(ins) and ins[n + 1].o == I.o + I.n) else []
        if f is None: S[n] = nx
        elif f[0] == 'br': S[n] = ([at[f[1]]] if f[1] in at else []) + (nx if f[2] else [])
        elif f[0] == 'tbl': S[n] = [at[t] for t in f[1] if t in at] + (nx if I.cc else [])
        else: S[n] = nx if I.cc else []                      # a return, a jump through a register, a trap
    return S, at

def _final(F, at, o, seen=None):
    """Where an entry really leads: through the unconditional branches it lands on (a table of branches, a block that is only a jump)."""
    for _ in range(8):
        I = F.ins[at[o]]; f = I.flow
        if f and f[0] == 'br' and not f[2] and f[1] in at and f[1] != o: o = f[1]
        else: break
    return o

def tables(F):
    """The jump tables of a decoded function -> [dict(at = offset of the jump, n = entries, low = the case value of entry 0, reg,
    entries = [offset each entry leads to], default = offset a value outside the table leads to | None)]."""
    ins = F.ins; S, at = _succ(F); out = []
    for n, I in enumerate(ins):
        f = I.flow
        if not f or f[0] != 'tbl' or not f[1]: continue
        ent = [_final(F, at, t) for t in f[1] if t in at]; low = 0; reg = None; dflt = None; lim = None
        m = next((op for op in I.ops if op[0] == 'm'), None)
        if m is not None: reg = m[2] if m[2] >= 0 else None
        if reg is None: reg = next((op[1] for op in I.ops[1:] if op[0] == 'r' and op[1] != 15), None)
        k = n - 1; back = 0; kc = None
        while k >= 0 and back < 6:                           # the bound check in front: cmp rX, #N [; bhi default], and the subtraction of the lowest value in front of that
            J = ins[k]; back += 1
            if J.k == 'cmp' and J.mn.startswith('cmp') and len(J.ops) == 2 and J.ops[1][0] == 'i' and not J.cc:
                lim = J.ops[1][1] + 1; creg = J.ops[0][1]; kc = k
                q = k - 1; far = 0
                while q >= 0 and far < 4:                    # (the subtraction of the lowest value: just in front, or with a prologue the compiler put between - push, moves of other registers)
                    P = ins[q]; far += 1
                    if P.flow is not None or (P.k in ('bl', 'icall') and creg in (0, 1, 2, 3, 12, 14)): break      # (a call in between keeps r4-r11 only)
                    wr = bool(P.ops) and P.ops[0][0] == 'r' and P.ops[0][1] == creg and not P.mn.startswith(('push', 'stm', 'str', 'cmp', 'cmn', 'tst', 'teq', 'vpush', 'vstr'))
                    if wr and P.k in ('sub', 'add') and len(P.ops) >= 2 and P.ops[-1][0] == 'i' and not P.cc: low = P.ops[-1][1] if P.k == 'sub' else -P.ops[-1][1]
                    if wr: break
                    q -= 1
                break
            if J.flow is not None and not (J.flow[0] == 'br' and J.flow[2]): break
            k -= 1
        # Where a value outside the table goes: a conditional jump (`ldrls pc, ... ; b default`) falls through to it; in front of an
        # unconditional one (tbb / tbh, a Thumb word table) it is the `bhi default` between the bound compare and the jump. A
        # conditional branch in front of the bound compare is not the bound: `cmp r4, #153 ; ... ; beq L ; sub r4, r4, #150 ;
        # cmp r4, #6 ; ldrls pc` tests one value before the switch (an `if` the source has in front of it).
        if I.cc and n + 1 < len(ins) and ins[n + 1].o == I.o + I.n: dflt = _final(F, at, ins[n + 1].o)
        else:
            for J in ins[(kc + 1 if kc is not None else max(0, n - 3)):n]:
                if J.flow and J.flow[0] == 'br' and J.flow[2] and J.flow[1] in at: dflt = _final(F, at, J.flow[1])
        if lim is not None and 0 < lim < len(ent): ent = ent[:lim]
        out.append(dict(at=I.o, n=len(ent), low=low, reg=reg, entries=ent, default=dflt, _i=n))
    return out

def _values(vals):
    """Case values as text: runs as ranges ('1,2,6', '3-9')."""
    v = sorted(vals); out = []; i = 0
    while i < len(v):
        j = i
        while j + 1 < len(v) and v[j + 1] == v[j] + 1: j += 1
        out.append(str(v[i]) if j == i else ('%d,%d' % (v[i], v[j]) if j == i + 1 else '%d-%d' % (v[i], v[j]))); i = j + 1
    return ','.join(out)

def bodies(F, tb, S=None, at=None):
    """The bodies of one table -> [dict(values = [case values], default = it is also where the other values go, at = offset,
    ins = [indexes of its own instructions], size = their bytes, from = [labels of the bodies that run into its entry])] in the
    order of the lowest value, a body of `default` alone last.
    Its own instructions: reached from its entry without passing the entry of another body or the jump itself, and reached so from
    no other body."""
    if S is None: S, at = _succ(F)
    G = collections.OrderedDict()
    for i, t in enumerate(tb['entries']): G.setdefault(t, []).append(tb['low'] + i)
    if tb['default'] is not None: G.setdefault(tb['default'], [])
    stop = {at[t] for t in G} | {tb['_i']}; reach = {}
    for t in G:
        seen = {at[t]}; todo = [at[t]]
        while todo:
            for m in S[todo.pop()]:
                if m not in seen and m not in stop: seen.add(m); todo.append(m)
        reach[t] = seen
    cnt = collections.Counter(m for t in G for m in reach[t]); out = []; ent = {at[t]: t for t in G}; into = collections.defaultdict(set)
    for t in G:                                              # a body another body runs into: a fall-through of the source, or a tail the compiler merged
        for m in reach[t]:
            for q in S[m]:
                if q in ent and ent[q] != t: into[ent[q]].add(t)
    for t, vals in G.items():
        own = sorted(m for m in reach[t] if cnt[m] == 1)
        out.append(dict(values=vals, default=t == tb['default'], at=t, ins=own, size=sum(F.ins[m].n for m in own), _from=sorted(into[t])))
    lab = {b['at']: label(b) for b in out}
    for b in out: b['from'] = [lab[t] for t in b.pop('_from')]
    out.sort(key=lambda b: (not b['values'], min(b['values']) if b['values'] else 0))
    return out

def label(b):
    """The name of a body: its case values, `default` where the values outside the table go as well."""
    v = _values(b['values'])
    return (v + '+default' if v else 'default') if b['default'] else v

def _tok(d):
    if d[0] == 'c': return '#%d' % d[1]
    if d[0] == 's': return '"%s"' % d[1].decode('latin1', 'replace').replace('\n', '\\n')[:28]
    if d[0] == 'g': return '&%s%s' % (d[1], '+%d' % d[2] if len(d) > 2 and d[2] else '')
    return None

def pool_consts(F):
    """The plain small constants of the literal pools of a function, by the offset of the word: {offset: value}. In a relocatable
    object a word without a relocation is a constant; in a linked file an address or an offset into the GOT looks the same."""
    out = {}
    for I in F.ins:
        if I.k == 'ld' and I.p and I.p[0] == 'ld' and I.p[2] is not None and I.rel is None and I.p[2] not in F.B.rel and 0 <= I.p[2] <= len(F.B.d) - 4:
            w = int.from_bytes(F.B.d[I.p[2]:I.p[2] + 4], 'little')
            if 1 < w < 0x10000: out[I.p[2]] = w
    return out

def content(F, b, sites, inl=(), lits=None):
    """What a body does -> Counter of tokens: 'name()' per call, the constant and string arguments of its calls (lint value
    tracking), '#N' per constant it compares a register with or loads, 'inline name' per inlined callee that begins in it.
    lits: the values a word of the literal pool may have to count as a constant (a linked file: the constants the relocatable
    other side has - there a word is known to be one; None: every plain word counts)."""
    C = collections.Counter(); own = {F.ins[m].o for m in b['ins']}; pool = pool_consts(F)
    for m in b['ins']:
        I = F.ins[m]
        if I.k == 'bl' and I.ops and I.ops[0][0] == 'i':
            try: C['%s()' % (F.callee(I)[0] or '?')] += 1
            except Exception: C['?()'] += 1
        elif I.k == 'cmp' and len(I.ops) == 2 and I.ops[1][0] == 'i' and I.mn[:3] in ('cmp', 'cmn'):
            v = I.ops[1][1]; C['#%d' % (-v if I.mn.startswith('cmn') else v)] += 1
        elif I.k in ('mov', 'mvn') and len(I.ops) == 2 and I.ops[1][0] == 'i' and I.ops[0][1] not in (13, 15) and I.rel is None:
            v = I.ops[1][1]; v = ~v if I.k == 'mvn' else v
            if -2 < v < 2 or v > 0xffff or v < -0xffff: continue   # (0 and 1 are everywhere; a movw + movt pair is an address as often as a number)
            C['#%d' % v] += 1
        elif I.k == 'ld' and I.p and I.p[0] == 'ld' and I.p[2] in pool and (lits is None or pool[I.p[2]] in lits): C['#%d' % pool[I.p[2]]] += 1
    for s in sites:
        if s[0] in own:
            for _, d in s[2]:
                x = _tok(d)
                if x and x[:1] != '#': C[x] += 1               # (the integer arguments are among the constants already)
    for name, off in inl:
        if off in own: C['inline %s' % name] += 1
    return C

def sim(A, B):
    """How alike two contents are: shared tokens over all tokens (1.0 for two empty ones)."""
    if not A and not B: return 1.0
    return sum((A & B).values()) / float(sum((A | B).values()))

class Side:
    """One function of one file, read for its tables: the decoded function, the line of every offset, the inlined call sites."""
    def __init__(self, X, si, L, rows=None, inl=None):
        from . import lint
        self.F = F = lint.Fn(X, si, L); self.S, self.at = _succ(F); self.rows = rows; self.inl = inl or []
        self.lits = None if X.rel else set()                 # (a linked file: which words of its literal pools are constants is what the other side says - compare)
        self.sites = None; self.tables = tables(F)
    def _sites(self):
        """The call sites with their constant arguments (the value tracking of lint: run once, when a table is described)."""
        if self.sites is None:
            self.sites = []
            try: self.F.run(); self.sites = list(self.F.sites)
            except Exception: pass                           # (the value tracking gave up: the calls are still named, without their arguments)
        return self.sites
    def level(self, off):
        """How deep in inlined calls an offset is: 0 = code of the function itself."""
        return max([x[6] for x in self.inl if x[0] <= off < x[1]] or [0])
    def line(self, off, level=0):
        """(file, line) that the function written at inline depth `level` has at an offset: the call line of the call inlined into
        it around the offset, else the row."""
        for x in self.inl:
            if x[6] == level + 1 and x[0] <= off < x[1]: return x[2], x[3]
        if not self.rows: return None
        k = bisect.bisect_right(self.rows[0], off) - 1
        return self.rows[1][k] if k >= 0 else None
    def weights(self, b, level, f):
        """{line of file f: bytes of the body that have it} | None without a line table."""
        if not self.rows: return None
        W = collections.Counter()
        for m in b['ins']:
            x = self.line(self.F.ins[m].o, level)
            if x and x[0] == f: W[x[1]] += self.F.ins[m].n
        return W
    def describe(self, tb):
        """The bodies of a table with their content, inlined call sites and lines: b['lines'] = [first, last] of the source lines the
        body stands on, b['mid'] = the line in the middle of the bytes that are on lines of its own (what the bodies are ordered by)
        - None without a line table or without a line of its own. The debug information is not exact per instruction: a block the compiler copied or merged
        keeps the line of where it came from, so a body has a few bytes of the lines of its neighbours and of code elsewhere, and
        every body has its copy of the code behind the switch. A line therefore counts for a body that has at least twice the
        bytes of it that any other body has, and the range is the shortest stretch of lines around the middle that holds nine
        tenths of the bytes (widened to the line the body begins with when that is just in front).
        The lines are those of the function the switch is written in: of an inlined callee when the jump sits in one (a call
        inlined into that counts as the line of the call), of the file most of the bodies' bytes name."""
        B = bodies(self.F, tb, self.S, self.at); lv = self.level(tb['at']); starts = [(x[4], x[0]) for x in self.inl if x[5] and x[6] == lv + 1]
        fc = collections.Counter(x[0] for x in (self.line(self.F.ins[m].o, lv) for b in B for m in b['ins']) if x); main = fc.most_common(1)[0][0] if fc else ''
        W = [self.weights(b, lv, main) for b in B]
        for k, b in enumerate(B):
            b['content'] = content(self.F, b, self._sites(), starts, self.lits); b['label'] = label(b); b['lines'] = b['mid'] = None
            own = {self.F.ins[m].o for m in b['ins']}
            b['calls'] = ['%s@%d' % (x[4], x[3]) for x in self.inl if x[5] and x[6] == lv + 1 and x[0] in own]       # (the inlined call sites that begin in it, with their call lines)
            b['file'] = main
            if not W[k]: continue
            w = {l: n for l, n in W[k].items() if n >= 2 * max((o[l] for q, o in enumerate(W) if o and q != k), default=0)} or dict(W[k])
            L = sorted(w); tot = sum(w.values()); acc = 0; mid = L[-1]
            for l in L:
                acc += w[l]
                if 2 * acc >= tot: mid = l; break
            i = j = L.index(mid); got = w[mid]
            while 10 * got < 9 * tot:                       # (towards the nearer line; of two as near the heavier)
                lo = (mid - L[i - 1], -w[L[i - 1]], 0) if i > 0 else None; hi = (L[j + 1] - mid, -w[L[j + 1]], 1) if j + 1 < len(L) else None
                if lo is not None and (hi is None or lo < hi): i -= 1; got += w[L[i]]
                else: j += 1; got += w[L[j]]
            first = L[i]; e = self.line(b['at'], lv)
            if e and e[0] == main and e[1] in w and first - 3 <= e[1] < first: first = e[1]
            b['lines'] = [first, L[j]]
            # where the body stands among the others: the middle of the bytes on lines no other body of the table has a byte of. A
            # body whose code the compiler merged with the like code of another keeps what is left under the line of that other
            # one - such a body has no line of its own and no place in the order.
            x = {l: n for l, n in W[k].items() if not any(o and l in o for q, o in enumerate(W) if q != k)}
            if x:
                tot = sum(x.values()); acc = 0
                for l in sorted(x):
                    acc += x[l]
                    if 2 * acc >= tot: b['mid'] = l; break
        return B

def _few(C, others, n=TOK):
    """The tokens of a content that tell it from the other bodies of its table, the commonest first."""
    oth = collections.Counter()
    for o in others: oth.update(set(o))
    T = sorted(C, key=lambda k: (oth[k], -C[k], k))
    return ['%s%s' % (k, ' x%d' % C[k] if C[k] > 1 else '') for k in T[:n]] + (['...'] if len(T) > n else [])

def _pair_tables(A, B):
    """Tables of two sides -> [(i | None, j | None)] in the order of the original: tables with the same (entries, lowest value) pair
    in their order - the blocks of a function that differs may be laid out in another order, its tables with them -, and what is
    left pairs in its order when both sides have as many left."""
    q = collections.defaultdict(list); out = []; ub = set(range(len(B)))
    for j, t in enumerate(B): q[(t['n'], t['low'])].append(j)
    pa = {}
    for i, t in enumerate(A):
        if q[(t['n'], t['low'])]: pa[i] = q[(t['n'], t['low'])].pop(0); ub.discard(pa[i])
    la = [i for i in range(len(A)) if i not in pa]; lb = sorted(ub)
    if len(la) == len(lb): pa.update(zip(la, lb)); lb = []
    return [(i, pa.get(i)) for i in range(len(A))] + [(None, j) for j in lb]

def compare_tables(O, R):
    """Two sides (Side) of one function -> [one dict per table]:
    dict(at = [offset in the original | None, in the rebuild | None], n = [entries, entries], low = [lowest value, ...],
         bodies = [dict(label, values, default, orig = dict(at, size, lines = [first, last] | None, mid = the line in the middle of
                        its bytes, entered = [labels of the bodies that run into it], content = [tokens], calls = ['callee@line']) | None,
                        rebuilt = the same | None, rlabel = the values that lead to the paired body
                        in the rebuild (when they are not the same), sim = how alike the two contents are (0..1),
                        content_of = label of the body of the original whose content the rebuilt body has instead | None)],
         order = dict(by = 'line', file = [the file the lines are of, original and rebuild], orig = [labels in the order of their
                      lines], rebuilt = [...], first = [[first line of each, original], [..., rebuild]], same) | None without lines,
         layout = dict(orig = [labels by address], rebuilt = [...], same),
         flags = ['order' | 'content' | 'values' | 'layout' | 'original only' | 'rebuilt only'], text = one line)."""
    out = []
    for i, j in _pair_tables(O.tables, R.tables):
        to = O.tables[i] if i is not None else None; tr = R.tables[j] if j is not None else None
        d = dict(at=[to['at'] if to else None, tr['at'] if tr else None], n=[to['n'] if to else None, tr['n'] if tr else None],
                 low=[to['low'] if to else None, tr['low'] if tr else None], bodies=[], order=None, layout=None, flags=[])
        BO = O.describe(to) if to else []; BR = R.describe(tr) if tr else []
        if not to or not tr:
            d['flags'].append('rebuilt only' if not to else 'original only')
            side = 'rebuilt' if not to else 'orig'
            for b in (BR if not to else BO): d['bodies'].append({'label': b['label'], 'values': b['values'], 'default': b['default'], side: _side(b, BR if not to else BO)})
            d['text'] = 'the %s alone has this table (the other side decides the switch another way, or has one table more in front)' % ('rebuild' if not to else 'original')
            out.append(d); continue
        # the bodies paired by their values: the body of the rebuild that the lowest value of a body of the original leads to
        rof = {}
        for k, b in enumerate(BR):
            for v in b['values']: rof[v] = k
            if b['default']: rof['default'] = k
        used = set(); rows = []
        for a, b in enumerate(BO):
            k = rof.get(min(b['values'])) if b['values'] else rof.get('default')
            if k in used: k = None
            if k is not None: used.add(k)
            rows.append((a, k))
        rows += [(None, k) for k in range(len(BR)) if k not in used]
        S = [[sim(a['content'], b['content']) for b in BR] for a in BO]
        # the bodies paired by what they do, the most alike first: a body of the rebuild has the content of another case only when
        # that pairing gives both it and its own case another partner, each clearly more alike than the pair by value and alike
        # enough (a body that merely grew or shrank - a tail merged on one side - changes one pair, not two)
        byc = {}; taken = set()
        for v, a, k in sorted(((S[a][k], a, k) for a in range(len(BO)) for k in range(len(BR))), key=lambda x: (-x[0], x[1], x[2])):
            if a not in byc and k not in taken: byc[a] = k; taken.add(k)
        ofr = {k: a for a, k in byc.items()}; val = dict((a, k) for a, k in rows if a is not None and k is not None)
        big = lambda b: sum(b['content'].values()) >= 3
        def swapped(a, k):
            a2 = ofr.get(k); k2 = byc.get(a)
            if a2 is None or k2 is None or a2 == a or k2 == k or not (big(BO[a]) and big(BR[k]) and big(BO[a2]) and big(BR[k2])): return None
            ok = S[a2][k] >= 0.5 and S[a][k2] >= 0.5 and S[a2][k] >= S[a][k] + 0.25 and S[a][k2] >= S[a][k] + 0.25
            return a2 if ok else None
        for a, k in rows:
            bo = BO[a] if a is not None else None; br = BR[k] if k is not None else None; x = dict(label=(bo or br)['label'], values=(bo or br)['values'], default=(bo or br)['default'])
            x['orig'] = _side(bo, BO) if bo else None; x['rebuilt'] = _side(br, BR) if br else None
            if bo and br:
                x['sim'] = round(S[a][k], 2)
                if br['label'] != bo['label']: x['rlabel'] = br['label']
                a2 = swapped(a, k)
                if a2 is not None: x['content_of'] = BO[a2]['label']
            d['bodies'].append(x)
        if any(x.get('rlabel') for x in d['bodies']) or any(x['orig'] is None or x['rebuilt'] is None for x in d['bodies']) or to['n'] != tr['n'] or to['low'] != tr['low']: d['flags'].append('values')
        if any(x.get('content_of') for x in d['bodies']): d['flags'].append('content')
        both = [x for x in d['bodies'] if x['orig'] and x['rebuilt']]
        # a body another one runs into on one side only is left out of the order: its lines may be those of the body it was merged with
        # ... and one that two or more others run into is the code behind the switch (a case that leaves it at once), or a shared tail
        ln = [x for x in both if x['orig']['mid'] is not None and x['rebuilt']['mid'] is not None and bool(x['orig']['entered']) == bool(x['rebuilt']['entered'])
              and len(x['orig']['entered']) < 2 and len(x['rebuilt']['entered']) < 2]
        if ln and O.rows and R.rows and len({x['orig']['mid'] for x in ln}) > 1 and len({x['rebuilt']['mid'] for x in ln}) > 1:      # (bodies that all stand on one line - a switch in a macro - have no order to read)
            ko = lambda x: (x['orig']['mid'], x['orig']['lines'][0]); kr = lambda x: (x['rebuilt']['mid'], x['rebuilt']['lines'][0])
            so = [x['label'] for x in sorted(ln, key=ko)]; sr = [x['label'] for x in sorted(ln, key=kr)]
            d['order'] = dict(by='line', file=[ln[0]['orig']['file'], ln[0]['rebuilt']['file']], orig=so, rebuilt=sr, same=so == sr, first=[[x['orig']['lines'][0] for x in sorted(ln, key=ko)], [x['rebuilt']['lines'][0] for x in sorted(ln, key=kr)]])
            if so != sr: d['flags'].append('order')
        lo = [x['label'] for x in sorted(both, key=lambda x: x['orig']['at'])]; lr = [x['label'] for x in sorted(both, key=lambda x: x['rebuilt']['at'])]
        d['layout'] = dict(orig=lo, rebuilt=lr, same=lo == lr)
        if lo != lr: d['flags'].append('layout')
        d['text'] = _verdict(d)
        out.append(d)
    return out

def _side(b, all_):
    return dict(at=b['at'], size=b['size'], lines=b['lines'], mid=b['mid'], file=b.get('file') or '', entered=b['from'], content=_few(b['content'], [x['content'] for x in all_ if x is not b]), calls=b['calls'][:12])

def _list(labels, sep=' ', n=14, w=28):
    """Labels of bodies for a line of text: a long label cut, a long list cut (the JSON document has them whole)."""
    return sep.join((x if len(x) <= w else x[:w - 2] + '..') for x in labels[:n]) + (sep + '... (%d more)' % (len(labels) - n) if len(labels) > n else '')

def _moved(A, B):
    """The labels of sequence A that stand at another place among the others in B (the fewest that have to move)."""
    from . import scopes
    pos = {x: k for k, x in enumerate(B)}; keep = scopes._stay([pos[x] for x in A])
    return [x for k, x in enumerate(A) if k not in keep]

def _verdict(d):
    f = d['flags']; o = d['order']; out = []
    if 'content' in f:
        out.append('CONTENT: %s - the case labels are exchanged (another program)' % '; '.join(
            'case %s of the rebuild has the content of case %s of the original' % (x.get('rlabel') or x['label'], x['content_of']) for x in d['bodies'] if x.get('content_of')))
    if 'values' in f: out.append('the values are grouped into bodies in another way (cases that share a body on one side only: equal bodies the compiler merged, or labels the source puts on one body)')
    if 'order' in f:
        out.append('SOURCE ORDER differs: the case bodies of the original stand in the order %s, those of the rebuild %s - write them in the order of the original (the bodies are at the right cases; the layout and the call lines follow the order they are written in)' % (
            _list(o['orig'], ' → '), _list(o['rebuilt'], ' → ')))
    elif o is not None: out.append('source order as in the original (%s)' % _list(o['orig'], ' → '))
    if 'layout' in f:
        out.append('layout differs (by address: original %s | rebuilt %s)%s' % (_list(d['layout']['orig']), _list(d['layout']['rebuilt']),
                   '' if o is not None else ' - no line table to read the source order from: the order the case bodies are written in is one thing that decides the layout (at another place among the others: %s - try that case body at another place in the source)' % _list(_moved(d['layout']['orig'], d['layout']['rebuilt']), ', ', 6)))
    elif o is None and 'values' not in f and 'content' not in f: out.append('every value leads to its body, the bodies laid out in the same order (no line table to read the source order from)')
    return '; '.join(out)

def fmt(T, full=True):
    """compare_tables(...) -> text lines: one line per table, and below it (full, or a table that differs) a row per body."""
    L = []
    for n, d in enumerate(T, 1):
        ao, ar = d['at']; at = ' | '.join('+0x%x' % x if x is not None else '-' for x in (ao, ar)); n0 = d['n'][0] if d['n'][0] is not None else d['n'][1]; lw = d['low'][0] if d['low'][0] is not None else d['low'][1]
        o = d.get('order'); fl = ''
        if o: fl = ', lines of %s' % (o['file'][0] if o['file'][0] == o['file'][1] else '%s | %s' % tuple(o['file']))
        L.append('switch %d    at %s (original | rebuilt): values %d..%d, %d bodies%s - %s' % (n, at, lw, lw + n0 - 1, len(d['bodies']), fl, d['text']))
        if not (full or [f for f in d['flags'] if f != 'layout']): continue
        rows = []
        for x in d['bodies']:
            c = []
            for s in (x.get('orig'), x.get('rebuilt')):
                if s is None: c.append('-'); continue
                ln = '' if s['lines'] is None else (' line %d' % s['lines'][0] if s['lines'][0] == s['lines'][1] else ' lines %d-%d' % tuple(s['lines'])) if s['lines'] else ' (no line of its own)'
                c.append('+0x%x%s' % (s['at'], ln))
            src = x.get('orig') or x.get('rebuilt'); what = ' '.join(src['content']) or ('(nothing of its own: it leads straight to code the bodies share)' if not src['size'] else '')
            note = []
            if x.get('rlabel'): note.append('in the rebuild: %s' % x['rlabel'])
            eo, er = (x.get('orig') or {}).get('entered') or [], (x.get('rebuilt') or {}).get('entered') or []
            if eo or er:
                if len(eo) > 1 or len(er) > 1: note.append('%d other bodies run into it: the code behind the switch, or a tail they share - no place of its own in the source order' % max(len(eo), len(er)))
                elif eo and er: note.append('case %s runs into it (a fall-through, or a tail the compiler merged)' % ','.join(eo if eo == er else eo + ['| rebuilt: ' + ','.join(er)]))
                else: note.append('in the %s case %s runs into it (a tail the compiler merged there, or a fall-through) - not in the other: left out of the source order' % ('original' if eo else 'rebuild', ','.join(eo or er)))
            if x.get('content_of'): note.append('CONTENT of case %s of the original' % x['content_of'])
            elif x.get('sim') is not None and x['sim'] < 0.5 and x.get('orig') and x.get('rebuilt') and (x['orig']['content'] or x['rebuilt']['content']): note.append('content %d%% alike' % round(100 * x['sim']))
            rows.append(('case ' + _list([x['label']], w=40) if x['label'] != 'default' else 'default', c[0], c[1], what, ', '.join(note)))
        w = [min(max(len(r[k]) for r in rows), 40) for k in range(3)] if rows else [0, 0, 0]
        for r in rows[:ROWS]: L.append(('  %-*s  %-*s | %-*s  %s%s' % (w[0], r[0], w[1], r[1], w[2], r[2], r[3], '   <- ' + r[4] if r[4] else '')).rstrip())
        if len(rows) > ROWS: L.append('  ... (%d more bodies: --json has every one)' % (len(rows) - ROWS))
        o = d.get('order')
        if o and not o['same']:
            L.append('  first lines, original: %s' % _list(['%s@%d' % p for p in zip(o['orig'], o['first'][0])], '  ', 24))
            L.append('  first lines, rebuilt:  %s' % _list(['%s@%d' % p for p in zip(o['rebuilt'], o['first'][1])], '  ', 24))
    return L

# ---------------------------------------------------------------- two files
def _fn_rows(R, K, a, size):
    """The rows of function [a, a + size) of a sorted row list -> ([offsets], [(file, line)]) | None when it has none."""
    i = bisect.bisect_left(K, a); offs = []; fl = []
    while i < len(R) and R[i][0] < a + size: offs.append(R[i][0] - a); fl.append((R[i][1], R[i][2])); i += 1
    return (offs, fl) if offs else None

def _inl(rec, key):
    """The inlined call sites of a function record of scopes.parse, one item per range of their code
    -> [(begin, end, file, line, callee, it is the range the site begins with, inline depth: 1 = inlined into the function itself)]
    by offset."""
    from . import scopes
    out = []
    for e in (rec or {}).get('ents', ()):
        if e[2] != 'I' or not e[4]: continue
        p = e[4].split(':')
        if len(p) < 2 or not p[1].isdigit(): continue
        for k, x in enumerate(scopes._relx(e[6], key) or ()):
            if isinstance(x[0], int): out.append((x[0], x[1], p[0], int(p[1]), e[3], k == 0, e[1]))
    return sorted(out)

def line_tables(orig, obj, t=None):
    """The line rows of both files -> ((rows of the original sorted by address, their addresses, {function: (address, size)}), the
    same of the object) - either None where the file has no line table that can be read. With a target t of the configuration the
    original's rows come from the cache of the scoring (core._orig_lines) and the temporary link gets the target's symbols; a
    temporary link this call made next to the object is removed again. An object with several code sections that cannot be linked
    (no linker on this host) has no rows here: read as it is, the addresses of its sections overlap."""
    from .tools import linetable as lt
    from . import config, fcmp
    if config.get(required=False) is not None: from . import core        # (the tools of the configuration: the linker of the temporary link)
    def read(path, ds, own):
        made = path[:-2] + ('.ltd.elf' if ds else '.lt.elf') if path.endswith('.o') else None
        had = made is None or os.path.exists(made)
        try:
            R = sorted(lt.rows(path, ds), key=lambda r: r[0]); F = lt.funcs(path, ds)
            if made and not os.path.exists(made):            # read without the temporary link (no linker): exact only when the code is in one section
                X = fcmp.load(path)
                if sum(1 for q in X.secs if (q['sh_flags'] & 4) and q['sh_size']) > 1: R = []
        except Exception: R, F = [], {}
        finally:
            if own and not had and made and os.path.exists(made):
                try: os.unlink(made)
                except OSError: pass
        return (R, [r[0] for r in R], F) if R else None
    ds = (); A = None
    if t is not None:
        from . import core
        if not core.feat(t, 'lines'): return None, None
        ds = tuple(core.TARGETS[t].get('line_defsym', ()))
        try: Ro, Fo = core._orig_lines(t); A = (Ro, [r[0] for r in Ro], Fo)
        except Exception: A = None
    if A is None: A = read(orig, ds, True)
    return A, read(obj, ds, True)

def compare(orig, obj, res=None, names=None, t=None, cache=True, lines=True):
    """The jump tables of the functions of a rebuilt object against the original -> {symbol in the rebuild: compare_tables(...)} for
    the paired functions that have a table on either side. res = the result of fcmp.compare_obj(orig, obj) when the caller has it;
    t = the target of the configuration the pair belongs to (line tables as the scoring reads them); lines = False: the line
    tables are not read (the bodies are paired by content alone, as for files without them)."""
    from . import fcmp, scopes
    O = fcmp.load(orig); R = fcmp.load(obj)
    if res is None: res = fcmp.compare_obj(orig, obj, names)
    LO, LR = line_tables(orig, obj, t) if lines else (None, None)
    try: TO = scopes.load(orig, cache=cache); TR = scopes.load(obj)
    except Exception: TO = TR = dict(funcs={})
    out = {}
    for x in res['funcs']:
        if 'si' not in x or x['grade'] in ('extra', 'missing') or x.get('foreign') or x.get('oaddr') is None: continue
        osi = next((i for i in (O.funcs.get(x['oname']) or ()) if (O.syms[i][2] & ~1) == x['oaddr']), None)
        if osi is None: continue
        _, sh, v, sz, _, _ = R.syms[x['si']]; kb = (sh if R.rel else None, v & ~1); ka = (O.syms[osi][1] if O.rel else None, x['oaddr'])
        ro = _fn_rows(LO[0], LO[1], x['oaddr'], x['osize']) if (LO and not O.rel) else None; rr = None
        if O.rel and LO and x['oname'] in LO[2]: ro = _fn_rows(LO[0], LO[1], LO[2][x['oname']][0] & ~1, x['osize'])
        if LR and x['name'] in LR[2]: rr = _fn_rows(LR[0], LR[1], LR[2][x['name']][0] & ~1, x['rsize'])
        try:
            so = Side(O, osi, O, ro, _inl(TO['funcs'].get(ka), ka)); sr = Side(R, x['si'], O, rr, _inl(TR['funcs'].get(kb), kb))
            if not so.tables and not sr.tables: continue
            if not (ro and rr): so.rows = sr.rows = None        # (lines on one side only say nothing about the order)
            if so.lits is not None and sr.lits is None: so.lits = set(pool_consts(sr.F).values())
            elif sr.lits is not None and so.lits is None: sr.lits = set(pool_consts(so.F).values())
            out[x['name']] = compare_tables(so, sr)
        except Exception as ex: out[x['name']] = [dict(at=[None, None], n=[None, None], low=[None, None], bodies=[], order=None, layout=None, flags=['error'], text='the tables could not be read (%s)' % repr(ex)[:160])]
    return out

def attach(orig, obj, res, t=None, cache=True, lines=True):
    """Put the tables into a result of fcmp.compare_obj: x['cases'] = compare_tables(...) for every function that has one."""
    c = compare(orig, obj, res, t=t, cache=cache, lines=lines)
    for x in res['funcs']:
        if x.get('name') in c and 'si' in x: x['cases'] = c[x['name']]
    return c

FLAGS = ('content', 'values', 'order', 'layout', 'original only', 'rebuilt only', 'error')
_NAMES = dict(order='source order differs', content='content exchanged', values='values grouped differently', layout='layout differs')

def flags(T, layout=True):
    """The flags of the tables of one function, each once (layout=False: without the one that alone says little)."""
    return [k for k in FLAGS if any(k in d['flags'] for d in T) and (layout or k != 'layout')]

def brief(T):
    """The tables of one function in a few words: 'tables 2 (source order differs)'."""
    f = flags(T)
    return 'tables %d%s' % (len(T), ' (%s)' % ', '.join(_NAMES.get(k, k) for k in f) if f else '')

def summary(found):
    """{function: tables} over one or more objects -> one line."""
    n = sum(len(T) for T in found.values())
    if not n: return 'jump tables: none in the functions compared (a switch the compiler turned into compares has no table)'
    out = 'jump tables: %d in %d function(s)' % (n, len(found))
    for k, what in (('order', 'the case bodies stand in another order in the source'), ('content', 'the content of case bodies is exchanged'), ('values', 'the values are grouped into bodies in another way'),
                    ('original only', 'a table the original alone has'), ('rebuilt only', 'a table the rebuild alone has'), ('error', 'not read')):
        fs = sorted(f for f, T in found.items() if any(k in d['flags'] for d in T))
        if fs: out += '; %s in %d: %s%s' % (what, len(fs), ', '.join(fs[:6]), ' ...' if len(fs) > 6 else '')
    if not any(flags(T, False) for T in found.values()): out += ' - every value leads to the same body as in the original, and where there are line tables the bodies stand in the same order'
    return out
