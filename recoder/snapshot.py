"""export / import - snapshot of per-target state, attempt history and patterns (for reproducibility).

Snapshot = one JSON (.json or .json.gz) document:
  format='recoder-snapshot', version, at, versions{fcmp, lint}, toolchains{name: description}, patterns[...],
  targets{key: {functions[...], attempts[...], status[...], probes[...], provmeta, src{file: sha256}, orig{path, sha256}}}
Not included: the compile cache (cache table), build products, backup directories. Import merges (default) or, with --replace,
deletes the rows of that target first. On import a warning is given when the source hashes of the snapshot differ from the
current sources (the state belongs to the sources of the snapshot)."""
import os, json, gzip, hashlib, time
from . import core
from .core import db, now

FORMAT = 'recoder-snapshot'; VERSION = 1
TABLES = dict(functions=('target', ['target', 'cu', 'func', 'base', 'state', 'osize', 'rsize', 'diff', 'note', 'updated', 'prov', 'provnote']),
              attempts=('target', ['target', 'func', 'pattern', 'src_hash', 'cu_before', 'cu_after', 'fdiff_before', 'fdiff_after', 'numgap_d', 'line_d', 'result', 'at', 'newmatch', 'touched', 'lint']),
              status=('key', ['key', 'label', 'at', 'built', 'sha_ok', 'osize', 'rsize', 'sha', 'total', 'cu', 'sec', 'note']),
              probes=('target', ['target', 'func', 'at', 'base', 'result']))
DEDUP = dict(attempts=['target', 'func', 'pattern', 'src_hash', 'result', 'at'], status=['key', 'at'], probes=['target', 'func', 'at'])

def _sha(p):
    h = hashlib.sha256(); h.update(open(p, 'rb').read()); return h.hexdigest()

def _has(con, tab): return con.execute("select 1 from sqlite_master where type='table' and name=?", (tab,)).fetchone() is not None

def all_keys(con):
    ks = list(core.TARGETS)
    for tab, col in (('functions', 'target'), ('status', 'key')):
        if _has(con, tab):
            for (k,) in con.execute('select distinct %s from %s' % (col, tab)):
                if k not in ks: ks.append(k)
    return ks

def src_hashes(t):
    """Hashes of the current source files of a search target ({} when it is not one)."""
    if t not in core.TARGETS: return {}
    try: return {f: _sha(core.srcroot(t) + '/' + f) for f, _ in core.src_files(t)}
    except OSError: return {}

def export(keys=None, path=None, attempts=True, status_n=5):
    """-> (path, summary dict of the document). All targets when keys is empty."""
    from . import toolchain, report
    con = db(); keys = keys or all_keys(con)
    doc = dict(format=FORMAT, version=VERSION, at=now(), versions=report.versions(), toolchains={n: tc.describe() for n, tc in toolchain.REG.items()},
               patterns=[dict(zip(('name', 'cause', 'evidence', 'variant', 'source', 'kind'), r)) for r in con.execute('select name, cause, evidence, variant, source, kind from patterns order by name')],
               targets={})
    n = dict(functions=0, attempts=0, status=0, probes=0)
    for k in keys:
        T = {}
        for tab, (col, cols) in TABLES.items():
            if not _has(con, tab) or (tab == 'attempts' and not attempts): T[tab] = []; continue
            have = [r[1] for r in con.execute('pragma table_info(%s)' % tab)]; cs = [c for c in cols if c in have]
            q = 'select %s from %s where %s=? order by %s' % (','.join(cs), tab, col, 'id' if 'id' in have else cs[1])
            rows = [dict(zip(cs, r)) for r in con.execute(q, (k,))]
            if tab == 'status': rows = rows[-status_n:]
            T[tab] = rows; n[tab] += len(rows)
        if _has(con, 'provmeta'):
            m = con.execute('select at, notes from provmeta where target=?', (k,)).fetchone()
            T['provmeta'] = dict(at=m[0], notes=m[1]) if m else None
        T['src'] = src_hashes(k)
        if k in core.TARGETS and os.path.exists(core.orig(k)): T['orig'] = dict(path=os.path.relpath(core.orig(k), core.P), sha256=_sha(core.orig(k)), toolchain=core.tc_name(k))
        doc['targets'][k] = T
    path = path or '%s/export/snapshot_%s.json.gz' % (core.C.stage_dir, time.strftime('%Y%m%d_%H%M%S'))
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    data = json.dumps(doc, ensure_ascii=False, sort_keys=True).encode()
    if path.endswith('.gz'):
        with gzip.GzipFile(path, 'wb', mtime=0) as f: f.write(data)
    else: open(path, 'wb').write(data)
    return path, dict(file=path, sha256=_sha(path), targets=len(doc['targets']), patterns=len(doc['patterns']), rows=n, bytes=os.path.getsize(path))

def load(path):
    raw = open(path, 'rb').read()
    if raw[:2] == b'\x1f\x8b': raw = gzip.decompress(raw)
    doc = json.loads(raw.decode())
    if doc.get('format') != FORMAT and doc.get('format') not in core.C.snapshot_formats: raise SystemExit('not a snapshot: %s' % path)
    if doc.get('version', 0) > VERSION: raise SystemExit('snapshot of a newer format (version %s) - upgrade the tool to read it' % doc.get('version'))
    return doc

def import_(path, keys=None, replace=False, dry=False, out=print):
    """Merge a snapshot into the DB -> summary dict(added{table: n}, skipped{table: n}, drift[(target, number of differing files)], versions)."""
    from . import report, probe
    doc = load(path); con = db(); con.executescript(probe.SCHEMA)
    add = dict(patterns=0, functions=0, attempts=0, status=0, probes=0); skip = dict(attempts=0, status=0, probes=0); drift = []
    try:
        from . import status as _st; con.executescript(_st.SCHEMA)
    except Exception: pass
    cur_v = report.versions(); vdiff = {k: (doc.get('versions', {}).get(k), cur_v.get(k)) for k in cur_v if doc.get('versions', {}).get(k) != cur_v.get(k)}
    if vdiff: out('  ! tool versions differ (snapshot -> now): %s - the judging rules changed, numbers may differ' % ', '.join('%s %s→%s' % (k, a, b) for k, (a, b) in vdiff.items()))
    for p in doc.get('patterns', []):
        old = con.execute('select cause, evidence, variant, source, kind from patterns where name=?', (p['name'],)).fetchone()
        if old is None or (replace and tuple(old) != (p['cause'], p['evidence'], p['variant'], p['source'], p['kind'])):
            add['patterns'] += 1
            if not dry: con.execute('insert or replace into patterns values(?,?,?,?,?,?)', (p['name'], p['cause'], p['evidence'], p['variant'], p['source'], p['kind']))
    for k, T in doc['targets'].items():
        if keys and k not in keys: continue
        cur = src_hashes(k)
        if T.get('src') and cur:
            nd = sum(1 for f in set(T['src']) | set(cur) if T['src'].get(f) != cur.get(f))
            if nd: drift.append((k, nd)); out('  ! %s: %d source file(s) differ between the snapshot and now - the imported state is that of the snapshot (refresh with `recoder scan %s`)' % (k, nd, k))
        for tab, (col, cols) in TABLES.items():
            rows = T.get(tab) or []
            if not rows: continue
            have = [r[1] for r in con.execute('pragma table_info(%s)' % tab)]
            if replace and not dry: con.execute('delete from %s where %s=?' % (tab, col), (k,))
            for r in rows:
                cs = [c for c in cols if c in r and c in have]
                if tab == 'functions':
                    old = con.execute('select updated from functions where target=? and func=?', (r['target'], r['func'])).fetchone()
                    if old and not replace and (old[0] or '') >= (r.get('updated') or ''): continue      # keep the current record when it is newer
                    add[tab] += 1
                    if not dry: con.execute('insert or replace into functions(%s) values(%s)' % (','.join(cs), ','.join('?' * len(cs))), [r[c] for c in cs])
                    continue
                if not replace:
                    dk = DEDUP[tab]; w = ' and '.join('%s is ?' % c for c in dk)
                    if con.execute('select 1 from %s where %s' % (tab, w), [r.get(c) for c in dk]).fetchone(): skip[tab] += 1; continue
                add[tab] += 1
                if not dry: con.execute('insert into %s(%s) values(%s)' % (tab, ','.join(cs), ','.join('?' * len(cs))), [r[c] for c in cs])
        if T.get('provmeta') and not dry:
            con.execute('create table if not exists provmeta(target text primary key, at text, notes text)')
            con.execute('insert or replace into provmeta values(?,?,?)', (k, T['provmeta']['at'], T['provmeta']['notes']))
    if not dry: con.commit()
    return dict(file=path, sha256=_sha(path), snapshot_at=doc.get('at'), added=add, skipped=skip, drift=drift, version_diff=vdiff, dry_run=dry, replace=replace)
