"""audit - review of unverified applies + the semantic check of the apply path (the lint gate).

  * snapshot compile: compile any src directory (a backup <backups>/<target>_<time>/src, the current <sources>/<target>/src) CU by CU
    (.o) in a work directory - nothing is written to the source tree. The same sources (hash) are not compiled twice.
  * chain(target): string the backups together in time order, find the functions each apply changed, and check whether the semantic
    differences (lint A/B) of functions that still do not match grew by the apply -> list of applies that moved away from the
    original. They are paired with the applied/manual records of attempts by time.
  * gate(before, after): the verdict used by apply / apply-patch - reject when a function is not a match and gains lint items (--force only).
Targets are those with a search adapter ([target.*] of recoder.toml)."""
import os, re, sys, json, glob, time, hashlib, shutil, subprocess
from concurrent.futures import ThreadPoolExecutor
from . import core
from .core import P, db, now

BAK = core.C.backup_dir
WORK = core.C.audit_dir

def default_targets():
    """Default targets of the review: all except those switched off with audit = false in the configuration."""
    return [t for t in core.TARGETS if core.TARGETS[t].get('audit', True)]

# ---------------------------------------------------------------- snapshot compile
def src_hash(t, srcdir, cu=None):
    """Hash of the sources in srcdir. Even with cu given it covers all files, not only what that CU reads (header changes included)."""
    h = hashlib.sha1()
    for f, _ in core.src_files(t, srcdir): h.update(f.encode()); h.update(open(srcdir + '/' + f, 'rb').read())
    return h.hexdigest()[:12]

def workdir(t, srcdir):
    """Work directory made from srcdir (same layout as core.base_dir, reused per hash)."""
    w = '%s/%s/s_%s' % (WORK, t, src_hash(t, srcdir))
    if os.path.exists(w + '/.ok'): return w
    with _lock(t):
        if os.path.exists(w + '/.ok'): return w
        shutil.rmtree(w, ignore_errors=True)
        e = core.make_workdir(t, srcdir, w)
        if e: raise RuntimeError('%s %s' % (srcdir, e))
        open(w + '/.ok', 'w').close()
    return w

def _lock(t):
    """Lock of the snapshot work directories of a target (made and compiled in place: one process at a time)."""
    return core.lock('%s/locks/%s.lock' % (WORK, t))

def compile_snapshot(t, srcdir, cus=None, J=6):
    """Compile the CUs of srcdir -> {cu: path of the .o | None}. Reused when already there."""
    w = workdir(t, srcdir); cus = list(cus or core.TARGETS[t]['cus']); out = {}
    def one(cu):
        o = w + '/out/' + cu + '.o'
        if os.path.exists(o) and os.path.exists(o + '.ok'): return cu, o
        r, e = core.compile_cu(t, w, cu)
        if r: open(o + '.ok', 'w').close()
        else: open(w + '/out/' + cu + '.err', 'w').write(e or '')
        return cu, r
    with _lock(t):
        with ThreadPoolExecutor(J) as ex: out = dict(ex.map(one, cus))
    return out

# ---------------------------------------------------------------- per-function state (grade + lint items)
def state_of(t, objs):
    """{cu: .o} -> {function (clone number removed): dict(grade, keys={(category, side, item)...}, cu)}  - lint A/B items."""
    from . import fcmp, lint
    orig = core.orig(t); res = {}; peers = sorted(o for o in objs.values() if o)
    for cu, o in objs.items():
        if not o: continue
        for r in lint.lint_obj(orig, o, all_funcs=True, peers=peers):
            n = fcmp.nclone(r['name'])
            g = r['grade'] if not r.get('partdiff') else 'diff'
            res[n] = dict(grade=g, keys=lint.keyset(r['diff']) if g not in ('match', 'align') else set(), cu=cu, c=lint.keyset(r['diff'], 'C') if g not in ('match', 'align') else set())
    return res

def gate(before, after, touched=None):
    """Compare the state before and after an apply -> (functions that moved away [(function, new items)], number of functions that came closer).
    'Moved away' = a function that is not match/align after the apply gained lint A/B items. With touched, only those functions."""
    worse = []; better = 0
    for fn, a in after.items():
        if touched is not None and fn not in touched: continue
        b = before.get(fn)
        if a['grade'] in ('match', 'align'):
            if b and b['grade'] not in ('match', 'align'): better += 1
            continue
        new = a['keys'] - (b['keys'] if b else set())
        if b and b['grade'] in ('match', 'align') and not a['keys']: continue
        if new: worse.append((fn, sorted(new)))
        elif b and b['keys'] - a['keys']: better += 1
    return worse, better

def fmt_keys(keys, n=6):
    from . import lint
    out = []
    for k, side, item in list(keys)[:n]:
        out.append('%s %s: %s' % (lint.CATNAME.get(k, k), 'orig only' if side == 'o' else 'rebuilt only', str(item)[:60]))
    return '; '.join(out) + (' …(%d)' % len(keys) if len(keys) > n else '')

# ---------------------------------------------------------------- backup chain
def snapshots(t):
    """[(time string, src directory)] in time order, with the current sources last."""
    L = []
    for d in sorted(glob.glob('%s/%s%s_2*' % (BAK, core.C.backup_prefix, t))):
        m = re.search(r'_(\d{8})_(\d{6})$', d)
        if m and os.path.isdir(core.srcroot(t, d)) and os.path.basename(d)[:-16] == core.C.backup_prefix + t:
            L.append(('%s-%s-%s %s:%s:%s' % (m.group(1)[:4], m.group(1)[4:6], m.group(1)[6:], m.group(2)[:2], m.group(2)[2:4], m.group(2)[4:]), core.srcroot(t, d)))
    L.append(('now', core.srcroot(t)))
    return L

def changed_cus(t, a, b):
    """Files changed between two src directories -> list of CUs to look at again (all of them when a header or .item changed)."""
    fa = dict((f, open(a + '/' + f, 'rb').read()) for f, _ in core.src_files(t, a)); fb = dict((f, open(b + '/' + f, 'rb').read()) for f, _ in core.src_files(t, b))
    ch = [f for f in set(fa) | set(fb) if fa.get(f) != fb.get(f)]
    if not ch: return [], []
    cus = set()
    for f in ch:
        cu = core.cu_of_src(t, f)
        if cu: cus.add(cu)
        else: return ch, list(core.TARGETS[t]['cus'])        # headers and .item files: unknown which CU reads them, so all
    return ch, sorted(cus)

def attempts_between(con, t, t0, t1):
    """applied/manual records in the time span (t0, t1]."""
    q = "select id, func, pattern, result, at, cu_before, cu_after from attempts where target=? and (result like 'applied%' or result like 'manual%') and at>? and at<=? order by id"
    return con.execute(q, (t, t0, t1 if t1 != 'now' else '9999')).fetchall()

def chain(t, J=6, log=print):
    """Review the backup chain of a target -> [dict(at, next, files, attempts, worse=[(function, new items)], better, unmatched_touched)]"""
    S = snapshots(t); con = db(); out = []
    if len(S) < 2: return out
    cache = {}
    def st(i, cus):
        key = (i, tuple(cus))
        if key not in cache: cache[key] = state_of(t, compile_snapshot(t, S[i][1], cus, J))
        return cache[key]
    for i in range(len(S) - 1):
        files, cus = changed_cus(t, S[i][1], S[i + 1][1])
        if not cus: continue
        try: b = st(i, cus); a = st(i + 1, cus)
        except Exception as e:
            out.append(dict(at=S[i][0], next=S[i + 1][0], files=files, attempts=[], error=repr(e)[:200])); continue
        if not a or not b:
            out.append(dict(at=S[i][0], next=S[i + 1][0], files=files, attempts=[], error='compile failed')); continue
        # functions whose body changed (grade, size or items differ) and that still do not match after the apply
        ch = [fn for fn in a if fn in b and (a[fn]['grade'], a[fn]['keys'], a[fn]['c']) != (b[fn]['grade'], b[fn]['keys'], b[fn]['c'])]
        worse, better = gate(b, a)
        att = attempts_between(con, t, S[i][0], S[i + 1][0])
        out.append(dict(at=S[i][0], next=S[i + 1][0], files=files, attempts=att, worse=worse, better=better,
                        still=[fn for fn in ch if a[fn]['grade'] not in ('match', 'align')], newmatch=[fn for fn in ch if a[fn]['grade'] in ('match', 'align') and b[fn]['grade'] not in ('match', 'align')],
                        lost=[fn for fn in ch if b[fn]['grade'] in ('match', 'align') and a[fn]['grade'] not in ('match', 'align')]))
        if log: log('  %s %s -> %s: %d files, %d records, %d new matches, %d changed but still different, %d moved away' % (t, S[i][0][5:], S[i + 1][0][5:], len(files), len(att), len(out[-1]['newmatch']), len(out[-1]['still']), len(worse)))
    return out

def current_unverified(t, J=6):
    """Functions of the current sources that were 'applied without matching': an applied/manual record in attempts but not match/align now, with their lint items."""
    con = db(); S = core.srcroot(t)
    st = state_of(t, compile_snapshot(t, S, None, J)); out = []
    rows = con.execute("select func, pattern, result, at from attempts where target=? and (result like 'applied%' or result='manual') order by id", (t,)).fetchall()
    from . import fcmp
    seen = {}
    for fn, pat, res, at in rows:
        k = fcmp.nclone(fn); seen.setdefault(k, []).append((at, pat, res))
    for k, L in seen.items():
        s = st.get(k)
        if s is None:
            c = [n for n in st if lint_base(n) == k or lint_base(n) == lint_base(k)]
            s = st.get(c[0]) if len(c) == 1 else None
        out.append(dict(func=k, n=len(L), last=L[-1], grade=s['grade'] if s else '?', keys=sorted(s['keys']) if s else [], c=sorted(s['c']) if s else []))
    return out, st

def lint_base(n):
    from . import lint
    return lint._base(n)

# ---------------------------------------------------------------- report
def report(targets=None, J=6, out=print, verbose=False):
    """Per target: (1) applies in the backup chain that 'moved away semantically while not matching' (2) functions with an apply record in attempts that still do not match, with their current lint items.
    -> (number of applies that moved away, number of currently unverified functions, how many of those have lint items)"""
    ts = targets or default_targets(); nw = nu = nk = 0; con = db()
    for t in ts:
        ch = chain(t, J, log=None); cur, st = current_unverified(t, J)
        tr = [c for c in ch if 'error' not in c]
        out('== %s: %d backups (%d apply spans), %d apply records' % (t, len(snapshots(t)) - 1, len(tr), con.execute(
            "select count(*) from attempts where target=? and (result like 'applied%' or result like 'manual%')", (t,)).fetchone()[0]))
        for c in ch:
            if 'error' in c: out('  ! %s → %s: %s' % (c['at'], c['next'], c['error'])); continue
            lab = '; '.join('%s %s' % (core.base_name(a[1])[:28], a[2][:46]) for a in c['attempts'][:2]) or '(no record: manual edit)'
            if verbose or c['worse']:
                out('  %s -> %s  new match %d / changed, still different %d / match lost %d / moved away %d   [%s]' % (c['at'][5:16], c['next'][5:16] if c['next'] != 'now' else 'now', len(c['newmatch']), len(c['still']), len(c['lost']), len(c['worse']), lab))
            for fn, ks in c['worse']:
                nw += 1; out('      ! moved away %-40s %s' % (core.base_name(fn)[:40], fmt_keys(ks, 4)))
        un = [x for x in cur if x['grade'] not in ('match', 'align')]
        nu += len(un); nk += sum(1 for x in un if x['keys'])
        out('  %d functions have an apply record, %d of them still differ (%d with lint A/B items)' % (len(cur), len(un), sum(1 for x in un if x['keys'])))
        for x in sorted(un, key=lambda x: (not x['keys'], x['func'])):
            if x['keys'] or verbose:
                out('      %-40s %-6s %d records (last %s %s)%s' % (core.base_name(x['func'])[:40], x['grade'], x['n'], x['last'][0][5:16], x['last'][1][:34],
                                                          ('\n          → ' + fmt_keys([tuple(k) for k in x['keys']], 4)) if x['keys'] else ''))
    out('total: %d applies moved away semantically, %d functions with an apply record still differ (%d with lint A/B items)' % (nw, nu, nk))
    return nw, nu, nk
