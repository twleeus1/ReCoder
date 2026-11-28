"""Initial content of the patterns table: variant patterns (with variant code) and knowledge that is hard to turn into code (no variant).
The data is kept apart from the code in knowledge/*.toml ([[pattern]] name, kind = code | knowledge, cause, evidence, gcc, arch, source) plus [knowledge] files of the configuration."""
import os, glob, tomllib

HERE = os.path.dirname(os.path.abspath(__file__))

def files():
    fs = sorted(glob.glob(HERE + '/knowledge/*.toml'))
    try:
        from . import config
        c = config.get(required=False)
        if c is not None: fs += [f for f in c.knowledge if f not in fs]
    except Exception: pass
    return fs

APPLIES = {}            # pattern name -> dict(gcc=[versions], arch=[...]) from the knowledge files

def load():
    """-> [(name, cause, evidence, source)] (has variant code) or [(name, cause, evidence, source, None)] (knowledge) - a later file overrides the same name."""
    rows = {}
    for f in files():
        with open(f, 'rb') as fh: d = tomllib.load(fh)
        for x in d.get('pattern', []):
            ev = x.get('evidence', '')
            if x.get('gcc') or x.get('arch'):                 # applicability: where the effect was confirmed (information only - the search tries every pattern)
                APPLIES[x['name']] = dict(gcc=list(x.get('gcc', [])), arch=list(x.get('arch', [])))
                ev = (ev + ' | ' if ev else '') + 'confirmed for GCC %s (%s)' % (', '.join(x.get('gcc', [])) or '?', ', '.join(x.get('arch', [])) or '?')
            else: APPLIES.pop(x['name'], None)
            r = (x['name'], x.get('cause', ''), ev, x.get('source', ''))
            rows[x['name']] = r if x.get('kind', 'knowledge') == 'code' else r + (None,)
    return list(rows.values())

PATTERN_INFO = load()

def seed(con):
    for row in PATTERN_INFO:
        if len(row) == 4: name, cause, ev, src = row; var = name; kind = 'code'
        else: name, cause, ev, src, var = row; kind = 'knowledge'
        con.execute('insert into patterns(name,cause,evidence,variant,source,kind) values(?,?,?,?,?,?) on conflict(name) do update set '
                    'cause=excluded.cause, evidence=excluded.evidence, variant=excluded.variant, source=excluded.source, kind=excluded.kind',
                    (name, cause, ev, var, src, kind))
    con.commit()
