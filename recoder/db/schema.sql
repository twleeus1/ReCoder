-- Empty schema of the ReCoder state DB (SQLite). core.db() runs it on first open (existing tables are left alone).
-- patterns  : variant patterns and knowledge (cause, evidence, source)   functions : verdict and provenance per target function
-- attempts  : history of variant / manual-edit attempts                   cache     : cache of single-CU compile + score results (hash -> JSON)
-- status    : records per full-build report unit (SHA, grade counts)      probes    : branch-probability diagnoses     provmeta : target-level provenance notes
create table if not exists patterns(name text primary key, cause text, evidence text, variant text, source text, kind text);
create table if not exists functions(target text, cu text, func text, base text, state text, osize int, rsize int,
  diff int, note text, updated text, prov text, provnote text, primary key(target, func));
create table if not exists attempts(id integer primary key, target text, func text, pattern text, src_hash text,
  cu_before int, cu_after int, fdiff_before int, fdiff_after int, numgap_d int, line_d int, result text, at text,
  newmatch text, touched text, lint text);
create index if not exists att_tf on attempts(target, func);
create table if not exists cache(hash text primary key, result text);
create table if not exists status(id integer primary key, key text, label text, at text, built int, sha_ok int,
  osize int, rsize int, sha text, total text, cu text, sec real, note text);
create index if not exists status_key on status(key, id);
create table if not exists probes(id integer primary key, target text, func text, at text, base text, result text);
create index if not exists probes_tf on probes(target, func);
create table if not exists provmeta(target text primary key, at text, notes text);
