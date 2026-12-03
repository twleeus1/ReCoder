"""Attach structured evidence and limitations to verdicts and reports, and produce the `--json` output.

  rep = Report('cmp', argv)            one Report per command
  rep.ev(kind, what, **details)        evidence: which byte / instruction / symbol / build / record comparison the verdict rests on
  rep.lim(kind, what, **details)       limitation: masked, approx(imate), coverage, toolchain
  rep.result[...]                      structured result (per command - see the contracts of `recoder contracts`)
  rep.emit(as_json)                    'Evidence:' / 'Limitations:' lines after the text output, or one JSON document

kind (evidence): bytes (byte / item comparison), insn (decoded-instruction comparison), symbol (symbols and relocation targets),
            build (build and SHA), semantic (lint), record (DB record), source (source text comparison), diag (experiment in a diagnostic copy).
attach() builds the evidence and limitations of each command from the actual result values (comparer version, number of unverified
masks, feature table of the target, toolchain description)."""
import os, sys, io, json, hashlib, contextlib

EV_KINDS = ('bytes', 'insn', 'symbol', 'build', 'semantic', 'record', 'source', 'diag')
LIM_KINDS = ('masked', 'approx', 'coverage', 'toolchain')
SCHEMA = 1

class Report:
    def __init__(self, command, argv=None, target=None):
        self.command, self.argv, self.target = command, list(argv or []), target
        self.result = {}; self.evidence = []; self.limitations = []; self.text = []; self.ok = True; self.exit = 0
    def ev(self, kind, what, **kw):
        assert kind in EV_KINDS, kind
        d = dict(kind=kind, what=what); d.update(kw)
        if d not in self.evidence: self.evidence.append(d)
        return self
    def lim(self, kind, what, **kw):
        assert kind in LIM_KINDS, kind
        d = dict(kind=kind, what=what); d.update(kw)
        if d not in self.limitations: self.limitations.append(d)
        return self
    def doc(self):
        return dict(schema=SCHEMA, command=self.command, argv=self.argv, target=self.target, ok=self.ok, exit=self.exit,
                    result=dict(self.result, text=self.text), evidence=self.evidence, limitations=self.limitations, versions=versions())
    def trailer(self):
        L = []
        if self.evidence: L.append('Evidence: ' + ' | '.join('[%s] %s' % (e['kind'], e['what']) for e in self.evidence))
        if self.limitations: L.append('Limitations: ' + ' | '.join('[%s] %s' % (e['kind'], e['what']) for e in self.limitations))
        return L
    def emit(self, as_json=False, out=None, quiet=False):
        out = out or sys.stdout
        if as_json: out.write(json.dumps(self.doc(), ensure_ascii=False, default=_js) + '\n')
        elif not quiet:
            for l in self.trailer(): out.write(l + '\n')

def _js(o):
    if isinstance(o, (set, frozenset, tuple)): return sorted(o, key=str) if isinstance(o, (set, frozenset)) else list(o)
    return str(o)

def versions():
    v = {}
    try:
        from . import fcmp, lint; v.update(fcmp=fcmp.VERSION, lint=lint.VERSION)
    except Exception: pass
    return v

@contextlib.contextmanager
def capture():
    """Collect standard output (with --json the text output goes into result.text)."""
    buf = io.StringIO(); old = sys.stdout; sys.stdout = buf
    try: yield buf
    finally: sys.stdout = old

def sha(path, n=16):
    try:
        h = hashlib.sha256(); h.update(open(path, 'rb').read()); return h.hexdigest()[:n]
    except Exception: return None

# ---------------------------------------------------------------- shared texts (they belong to the judging method - not project values)
def ev_fcmp(rep, orig=None, obj=None, **kw):
    from . import fcmp
    rep.ev('bytes', 'fcmp v%d: each function of the original is compared with the same-named function of the rebuilt .o item by item (instructions, data words, jump tables)' % fcmp.VERSION,
           orig=orig, orig_sha256=sha(orig) if orig else None, obj=obj, obj_sha256=sha(obj) if obj else None, **kw)
    rep.ev('symbol', 'a relocated place counts as equal when it points to the same target (symbol+offset, string content, GOT slot); pc-relative branches and literals are compared by the item they point to')

def lim_fcmp(rep, unver=None):
    if unver: rep.lim('masked', '%d unverified masked place(s) (TLS, unnamed .data/.bss positions - masked without confirming the target)' % unver, count=unver)
    elif unver == 0: rep.lim('masked', '0 unverified masked places (every masked place had its target confirmed)', count=0)
    rep.lim('approx', 'grade align (only alignment nops / literal-pool padding differ) counts as a match. Line tables and symbol numbers are looked at outside the comparer (tools.linetable / numsyms, function order)')

def lim_lint(rep):
    rep.lim('approx', 'lint value tracking is approximate (per-block fixed point): B and C items also change with optimisation differences, and the structure of arithmetic, type widths and orders other than store order are not seen; the path facts (call always followed by / call condition) see calls and block fills only and react to merged or split branches; the value sources (argument source / return value) name the kind of a source - two computed values are not told apart, floating-point arguments in VFP registers, calls whose argument count is not known and paths that cannot be taken are not looked at')

def ev_lint(rep):
    from . import lint
    rep.ev('semantic', 'lint v%d: instructions are decoded with capstone and register values tracked; the facts at the places where values are used (strings, calls, constants, globals, log lines), the path facts between calls and the sources of call arguments and returned values (constant, call result, argument, load, computed, not set) are compared with the original as sets' % lint.VERSION)

def target_feats(rep, t):
    """Limitations that come from the scoring coverage of the target adapter."""
    from . import config
    if config.get(required=False) is None: return
    from . import core
    if t not in core.TARGETS: return
    d = core.tc(t).describe()
    rep.ev('build', 'toolchain %s (%s): %s' % (d['name'], d['kind'], d.get('note') or d.get('cxx')), toolchain=d)
    if not core.feat(t, 'lines'): rep.lim('coverage', '%s: the original has no debug information, so there is no line-table comparison (the line metric is always 0)' % t)
    if core.feat(t, 'numgap') == 'order': rep.lim('coverage', '%s: the num metric is the function order inside the .o (%s) instead of numbered-symbol gaps' % (t, 'funcorder'))
    if not core.feat(t, 'dwarf'): rep.lim('coverage', '%s: scan cannot see functions missing from a CU - status estimates them from the address range of user code' % t)
    mode, why = core.tc(t).expect_mode()
    if mode == 'fixed': rep.lim('toolchain', '%s: this toolchain (%s) has no --param builtin-expect-probability, so probe cannot sweep probabilities (only the fixed __builtin_expect 0/1; caps.expect_patch would allow the sweep with a patched copy of the compiler proper) - %s' % (t, d['name'], why))
    elif mode == 'patch': rep.lim('toolchain', '%s: this toolchain (%s) has no --param builtin-expect-probability; probe sweeps probabilities with a diagnostic copy of the compiler proper whose __builtin_expect hit rate is patched (caps.expect_patch) - one hit rate per compile, every __builtin_expect of the CU moves with it' % (t, d['name']))

# ---------------------------------------------------------------- evidence and limitations per command
def attach(rep, a, ret=None):
    """Fill evidence and limitations from the result ret of command a.cmd (the dict returned by the handler; may be missing)."""
    from . import config
    cfg = config.get(required=False)
    if cfg is not None: from . import core
    cmd = rep.command; ret = ret if isinstance(ret, dict) else {}
    rep.result.update({k: v for k, v in ret.items() if not k.startswith('_')})
    t = rep.target
    if cmd == 'cmp':
        ev_fcmp(rep, ret.get('_orig'), ret.get('_obj')); lim_fcmp(rep, ret.get('unver'))
        rep.lim('coverage', 'linked file against linked file (no .o) has no relocation information, so address words are masked by guess; Thumb PIC (REL32) base tracking and TLS are only masked')
    elif cmd in ('scan', 'verify', 'run', 'rescore', 'show', 'todo', 'fn'):
        if cmd in ('scan', 'verify', 'run', 'rescore'):
            ev_fcmp(rep); lim_fcmp(rep, ret.get('unver'))
        if cmd in ('todo', 'fn', 'log'):
            rep.ev('record', 'records of the DB functions / attempts tables (as of the last scan / run) - not recompiled from the current sources', db=core.DB)
            rep.lim('coverage', 'the records date from the last `recoder scan`: scan again when the sources changed since')
        if cmd == 'scan':
            rep.ev('build', 'each CU compiled on its own in a copy of the current sources (work directory) -> .o, original %s' % ', '.join(os.path.basename(core.orig(x)) for x in ret.get('targets', []) if x in core.TARGETS))
            rep.lim('approx', 'CU match count = match + align. Weak symbols of the same name (inline, template) are one row of the functions table (the best verdict)')
        if cmd in ('run', 'rescore'):
            rep.ev('diag', 'per variant only that CU is compiled from the copied sources; CU match count, diff lines of the wanted function and the number / line-table metrics are compared with the baseline')
            rep.lim('approx', "when only the CU match count rises and no edited function newly matches, the variant is set aside as 'illusory'. Variants marked risky may change the meaning and need a human check")
        if cmd == 'show': rep.ev('source', 'line diff of the pattern variant applied to the current source text (no compile, no verdict)')
        if cmd == 'verify': rep.ev('build', 'full build.sh run in a copy of the target directory -> product compared with the original byte by byte (identical), match counts per CU')
        for x in ([t] if t else []) + list(ret.get('targets', [])): target_feats(rep, x)
    elif cmd in ('apply', 'apply-patch'):
        ev_fcmp(rep); ev_lint(rep)
        rep.ev('build', 'before and after are each compared by a full build (build.sh) in a copy -> backup -> apply -> rebuild in the real directory (reverted when the match count drops)')
        rep.ev('source', 'diagnostic-marker check: a change that introduces %s is rejected (no override)' % '·'.join(cfg.diag_markers[:2]))
        lim_fcmp(rep); lim_lint(rep)
        rep.lim('approx', 'the semantic check only looks for new lint A/B items in functions that do not match - guessed forms of matching functions (dead guards and the like) merely show as bytes-only in prov')
        if getattr(a, 'strict', False):
            rep.ev('source', '--strict: no --force; rejected when the semantic state is unavailable, when the match count rises without an edited function newly matching (illusory), or when calls were added to a function that is not match / align after the edit (call-added)')
            rep.lim('approx', 'the strict checks attribute an edit to functions by text (function spans found by brace matching); an edit outside functions (macros, types, globals) is not attributed, so the illusory rule is not applied to it')
        if t: target_feats(rep, t)
    elif cmd == 'status':
        ev_fcmp(rep); lim_fcmp(rep, ret.get('unver'))
        rep.ev('build', 'the target directory is copied to a work directory and the build script run; the SHA-256 of the product is compared with the original (SHA column) and the grade counts per CU with the previous record of the DB status table')
        rep.lim('coverage', 'missing in targets without DWARF is estimated from the address range of user code. Units without .o files are compared linked file against linked file (address words masked by guess)')
        if ret.get('no_build'): rep.lim('coverage', '--no-build: only the existing products of the copy were compared (they may differ from the current sources)')
    elif cmd == 'lint':
        ev_lint(rep); lim_lint(rep)
        rep.ev('bytes', 'the functions looked at are those fcmp grades as different (all with -a); the .o files are those of the status build copy (only a stale target is rebuilt)')
        rep.lim('coverage', 'paths that lose the GOT base register in PIC originals leave false field-offset (C) items. Targets without .o files are not covered')
    elif cmd == 'audit':
        ev_lint(rep); lim_lint(rep)
        rep.ev('record', 'the backup chain (<backups>/<target>_<time>) is strung together in time order, the CUs changed in each span compiled and paired with the applied/manual records of attempts by time')
        rep.lim('coverage', 'edits that did not go through apply / apply-patch have no backup and are not split into spans (lumped into a manual-edit span)')
    elif cmd == 'prov':
        rep.ev('record', 'classified as confirmed / bytes-only / unverified from the grade (fcmp on the status build copy) + guess records: placeholders and guess comments inside the function, apply records of attempts, keyword lines of documents that carry the tag of the function for the target. The clones of a function (.part.N, .constprop.N, ...) are counted with it')
        rep.lim('approx', "a function name near a guess word in the prose of a document or of a build script is a 'mention': listed, never a reason for bytes-only - a guess recorded in prose only is not seen. A tagged document line is a word match as well (an old line stays until it is edited). In targets without variable DWARF the names of all locals and parameters are guesses")
    elif cmd == 'probe':
        ev_fcmp(rep); lim_fcmp(rep)
        rep.ev('diag', 'in a diagnostic copy __builtin_expect(!!(cond), 0|1) is put on each conditional branch and --param builtin-expect-probability=N swept; only that CU is compiled and the diff lines of the wanted function and the CU match count compared',
               probs=ret.get('probs'), jobs=ret.get('jobs'))
        if ret.get('expect') == 'patch': rep.ev('diag', 'this compiler has no --param builtin-expect-probability: the option is carried out by a copy of the compiler proper in the work directory whose __builtin_expect hit rate (one number of its predictor table) is N per cent, put first with -B; the compiler\'s own setting is tried as well and shown as 0 / 100. The toolchain is not written to',
                                                control=ret.get('control'))
        if ret.get('expect') == 'fixed': rep.lim('toolchain', 'only the compiler\'s own __builtin_expect setting (shown as 1 / 99) was tried: %s' % ret.get('expect_why'))
        if ret.get('natural') is not None: rep.ev('diag', 'natural-form candidates are scored the same way without diagnostic markers (default options) - a match can go straight to apply / apply-patch')
        rep.lim('approx', 'the hit rate N is one per compile: in a two-branch combination each branch is true N %% or 100 - N %% of the time (its direction is chosen per branch, N runs over the whole sweep) - two branches at different distances from 50 %% are not seen, nor three branches together. The combinations are compiled in the order the single-branch results suggest, up to a limit%s. __builtin_expect distributes over && and ||, so operand branches are tried separately' % (
            (' (%d of %d settings compiled%s)' % (ret['pairs']['tried'], ret['pairs']['of'], ', stopped at a match' if ret['pairs']['stop'] == 'match' else '')) if ret.get('pairs') else ''))
        rep.lim('coverage', 'branches whose condition spans several lines or sits in a macro, the ternary operator and switch are not diagnosed. Diagnostic markers exist only in the copy and are rejected by the apply path')
        if t: target_feats(rep, t)
    elif cmd == 'crossport':
        ev_fcmp(rep); lim_fcmp(rep)
        rep.ev('source', 'changes of the source target (function text before / after along the backup chain with the apply records of attempts, or the text that matches now) are split into hunks and carried to the same lines of the same-named function; changes of helpers (called functions without a row of their own) are carried with their caller, and \'@N\' pins move by the line distance between the two variants')
        rep.ev('build', 'which functions match is asked of the current sources (every CU of the targets involved compiled once, cached), not of the functions table of the last scan; a helper counts as a source when a caller of it matches')
        rep.ev('source', 'applicability check before compiling: %d candidate(s) counted as na (a name, struct member or local declaration the destination does not have; a call with an argument count the destination does not declare; unbalanced braces; half of a statement - an else without its if, a case / break outside its switch or loop, a goto without its label, a label twice; a pin that cannot be honoured)' % (ret.get('na') or 0), reasons=(ret.get('reasons') or {}).get('na'))
        if ret.get('errors'): rep.ev('build', '%d candidate(s) the compiler rejected are counted as error under a reason that names what it rejected (kind:name, or kind:message for syntax / type / other); errors[] has the place (file:line:column of the generated source), the message and the candidate of each' % len(ret['errors']), reasons=(ret.get('reasons') or {}).get('error'))
        if ret.get('nobase'): rep.lim('coverage', 'the current sources of %d destination CU(s) do not compile (%s): their candidates could not be judged and are not counted' % (len(ret['nobase']), ', '.join('%s %s: %s' % (x['target'], x['cu'], x['reason']) for x in ret['nobase'][:4])))
        rep.ev('diag', 'only that CU is compiled from the carried-over copy and compared with the baseline; improvements (better) only are reported. Applying goes through apply-patch (full build in a copy, lint semantic check, marker check)')
        rep.ev('semantic', 'a candidate judged better / mixed is compared with the baseline by lint: when a function that does not match gains A/B items (a string or call of the original is gone, a new global) or stops passing a constant argument the original passes, it is reported as risky with those items (found[].semantic) and never applied')
        rep.ev('bytes', 'line tables: `line` counts the functions whose code matches and whose line table differs; for every function the source lines that have line rows (file:line - addresses, row counts and discriminators left out) are compared with the original as a set, and a candidate that leaves a line of the original without code which the current sources have code for is mixed at best, with the lines named (found[].rows, found[].rows_lost)')
        ln = ret.get('lines') or {}
        if ln.get('on'):
            rep.ev('bytes', 'line-table stage: a function whose code matches (every clone) and whose line table differs from the original row by row (offset:line/discriminator) is tried with the text and the line layout of the same function of a variant whose line table agrees or differs in fewer rows; a candidate is compiled with the state of the code taken - digests of every loaded section with its relocations, per function - and is out (code) when any function of the CU differs from the baseline, better when fewer rows differ over the CU, no function has more than before and no row of the original is lost (found[].kind = line, found[].lines)', pairs=ln.get('pairs'), tried=ln.get('tried'), stats=ln.get('stats'))
            rep.lim('coverage', 'line-table stage: a function gets no candidate while no variant has its line table right (or less wrong), or when its text and layout are the same in both variants (the cause is elsewhere: an inlined helper, the line layout of that original). A candidate that changes a helper in a header is scored on the CU of the function only; the other CUs are seen by the full build of apply-patch')
        rep.lim('approx', 'in a function whose code differs a line can also lose its code through the code difference itself (a statement folded into another, two exits merged), not only through a line break; rows of other functions of the CU are compared by count and a digest, not by name')
        rep.lim('approx', 'text-level porting: a hunk lands only where the neighbouring lines are the same (white space ignored). The semantic check sees what lint sees in the one compiled CU (strings, calls, constants, globals, constant arguments) - a candidate it lets through is still checked by the lint gate of --apply / apply-patch on the full build')
        rep.lim('approx', 'the applicability check reads declarations by their shape, without preprocessing: it calls a candidate na only for names the source target declares in its own sources, so a candidate it lets through can still fail to compile (counted as error, by reason - a reason is read from the first two diagnostics of the compiler, see errors[] for their text), and --no-check compiles everything')
        rep.lim('coverage', 'only functions of the same (base) name are paired, with the helpers found through their calls (three levels). Differences that come from the compiler version while the function text is already equal are not portable')
    elif cmd in ('export', 'import'):
        rep.ev('record', 'per-target rows of the DB tables (functions, attempts, status, patterns, probes, provmeta) + SHA-256 of the source files + tool and toolchain versions', file=ret.get('file'), sha256=ret.get('sha256'))
        rep.lim('coverage', 'the compile cache (cache table), build products and backup directories are not included. An imported state belongs to the sources of the snapshot (a warning is given when the source hashes differ)')
    elif cmd == 'selftest':
        rep.ev('record', 'regression tests (.o fixtures, example inputs) and registry checks - sources and DB are not changed')
    elif cmd in ('scrub-check', 'scrub-list'):
        rep.ev('source', 'the forbidden-word list (symbols, strings and DWARF names of the original binaries + words added by hand) is matched against the file texts at word boundaries')
        rep.lim('approx', 'word matching: common words (plain English, C identifiers) are dropped when the list is built - a dropped word may still be a real private name. Binaries are checked through their printable strings (4+ characters; compressed ELF sections are decompressed); compressed containers (gzip, zip, xz ...) are not looked into and are listed')
    elif cmd == 'env':
        op = ret.get('op')
        if op == 'verify':
            rep.ev('build', 'one CU compiled with the configured toolchain in a scratch copy; .comment, DW_AT_producer/name/comp_dir and ARM build attributes compared with the original')
            rep.lim('coverage', 'one CU only: other CUs may use other options; options that are never recorded (-I -D -W -w) and link options are not checked')
            rep.lim('approx', 'attributes of a linked original are merged over all objects, so "compatible" means not contradicted, not proven equal')
        else:
            rep.ev('bytes', 'read from the file: .comment, DWARF, .ARM.attributes, program headers, .dynamic, symbol tables, read-only strings; each item carries its own evidence and confidence')
            rep.lim('approx', '"inferred" items rest on indirect traces or built-in tables (package revision -> release, library banners): confirm before relying on them')
            rep.lim('coverage', 'options that do not change code (-I -D -W -w), the linker version and options without a trace in the image cannot be recovered; DW_AT_producer lists options only for GCC 4.8+ debug builds')
            if op == 'dockerfile': rep.lim('toolchain', 'the pinned package revisions may no longer be served by the archive (superseded updates, end-of-life releases); the draft checks the compiler banner at build time')
    elif cmd == 'pat':
        if getattr(a, 'op', None) == 'search':
            rep.ev('record', 'pattern knowledge files (packaged knowledge/patterns.toml + [knowledge] files of the configuration): name, cause, evidence; every query word must occur')
            rep.lim('approx', 'a pattern states where its effect was confirmed (gcc, arch); with other compiler versions the variants can still be tried but nothing is promised. Word search only - no synonyms')
        else: rep.ev('record', 'patterns table of the state DB', db=core.DB if cfg is not None else None)
    elif cmd == 'mcp':
        rep.ev('record', 'each tool call runs the corresponding command in a child process and returns its --json document unchanged; submit_patch is apply-patch --strict')
    elif cmd == 'contracts':
        rep.ev('source', 'generated from the argparse definitions and the contracts.CONTRACTS table')
    return rep
