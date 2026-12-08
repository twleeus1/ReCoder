"""Attach structured evidence and limitations to verdicts and reports, and produce the `--json` output.

  rep = Report('cmp', argv)            one Report per command
  rep.ev(kind, what, **details)        evidence: which byte / instruction / symbol / build / record comparison the verdict rests on
  rep.lim(kind, what, **details)       limitation: masked, approx(imate), coverage, toolchain
  rep.result[...]                      structured result (per command - see the contracts of `recoder contracts`)
  rep.emit(as_json)                    'Evidence:' / 'Limitations:' lines after the text output, or one JSON document

kind (evidence): bytes (byte / item comparison), insn (decoded-instruction comparison), symbol (symbols and relocation targets),
            build (build and SHA), semantic (lint), record (DB record), source (source text comparison), diag (experiment in a diagnostic copy),
            run (the code was executed in the emulator).
attach() builds the evidence and limitations of each command from the actual result values (comparer version, number of unverified
masks, feature table of the target, toolchain description)."""
import os, sys, io, json, hashlib, contextlib

EV_KINDS = ('bytes', 'insn', 'symbol', 'build', 'semantic', 'record', 'source', 'diag', 'run')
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
def ev_fcmp(rep, orig=None, obj=None, counts=False, **kw):
    from . import fcmp
    rep.ev('bytes', 'fcmp v%d: each function of the original is compared with the same-named function of the rebuilt .o item by item (instructions, data words, jump tables)' % fcmp.VERSION,
           orig=orig, orig_sha256=sha(orig) if orig else None, obj=obj, obj_sha256=sha(obj) if obj else None, **kw)
    rep.ev('symbol', 'a relocated place counts as equal when it points to the same target (symbol+offset, string content, GOT slot); pc-relative branches and literals are compared by the item they point to')
    if counts: rep.ev('insn', 'diff line counts: the two bodies are aligned instruction by instruction (a branch inside the function by kind and condition only) - d = instructions that differ, bt = equal branches / table entries that lead to another place through that alignment, pool = with equal instructions, literal loads that use another pool slot; d0 with bt > 0 is the same instructions in another block order, not alignment')

def lim_fcmp(rep, unver=None):
    if unver: rep.lim('masked', '%d unverified masked place(s) (TLS, unnamed .data/.bss positions - masked without confirming the target)' % unver, count=unver)
    elif unver == 0: rep.lim('masked', '0 unverified masked places (every masked place had its target confirmed)', count=0)
    rep.lim('approx', 'grade align (only alignment nops / literal-pool padding differ) counts as a match. Line tables and symbol numbers are looked at outside the comparer (tools.linetable / numsyms, function order)')

def ev_scopes(rep):
    """The scope trees of the debug information were compared (scopes.py)."""
    from . import scopes
    rep.ev('bytes', 'scopes v%d: below each function of .debug_info the inlined call sites (DW_TAG_inlined_subroutine: callee, DW_AT_call_file / DW_AT_call_line, nesting, order), the lexical blocks, the declaration lines and - where the bytes of the function are the same - the extents are compared with those of the original; the functions are paired by the comparer and found by address (in a .o by the section and offset of the relocation). Where the bytes of a function are the same its call sites are also paired by the offset their code begins at: the `call line <callee> +0x<offset>` lines name the call line the original has at that very call (the counts stay those of the reading by order)' % scopes.VERSION)
    rep.lim('coverage', 'debug scopes: only what sits below a function with code is compared (not types, variables, parameters or the unit entries), and only functions that have an entry in the debug information of both files; a foreign copy of a weak symbol is left out. Entries that differ in a function whose code differs also follow that code')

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
        ev_fcmp(rep, ret.get('_orig'), ret.get('_obj'), counts=bool(getattr(a, 'd', False))); lim_fcmp(rep, ret.get('unver'))
        rep.lim('coverage', 'linked file against linked file (no .o) has no relocation information, so address words are masked by guess; Thumb PIC (REL32) base tracking and TLS are only masked')
        if ret.get('scopes'): ev_scopes(rep)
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
            rep.ev('diag', 'per variant only that CU is compiled from the copied sources; CU match count, diff lines of the wanted function (instructions that differ + branch targets that differ) and the number / line-table metrics are compared with the baseline')
            rep.lim('approx', "when only the CU match count rises and no edited function newly matches, the variant is set aside as 'illusory'. Variants marked risky may change the meaning and need a human check")
        if cmd == 'show': rep.ev('source', 'line diff of the pattern variant applied to the current source text (no compile, no verdict)')
        if cmd == 'verify': rep.ev('build', 'full build.sh run in a copy of the target directory -> product compared with the original byte by byte (identical), match counts per CU')
        if cmd == 'verify' and ret.get('scopes'): ev_scopes(rep)
        for x in ([t] if t else []) + list(ret.get('targets', [])): target_feats(rep, x)
    elif cmd in ('apply', 'apply-patch'):
        ev_fcmp(rep); ev_lint(rep)
        rep.ev('build', 'before and after are each compared by a full build (build.sh) in a copy -> backup -> apply -> rebuild in the real directory (reverted when the match count drops)')
        if (ret.get('scopes') or {}).get('known'): ev_scopes(rep)
        rep.ev('source', 'diagnostic-marker check: a change that introduces %s is rejected (no override)' % '·'.join(cfg.diag_markers[:2]))
        rc = (ret.get('rows_changed') or {}) if isinstance(ret, dict) else {}
        if rc.get('known'):
            rep.ev('bytes', 'line rows: for every function the rows of its line table (line and discriminator, each row as often as it is there) were compared with the original before and after the edit - %d function(s) the edit does not touch changed, %d of them farther from the original (a warning, not a rejection); `#line` directives of the edit still in force at a pin: %d (%d of them with the rows of the original behind them, as the line rows of the build say - a note; the others a warning)' % (
                len(rc.get('other') or ()), rc.get('worse') or 0, len(ret.get('line_drift') or ()), sum(1 for x in ret.get('line_drift') or () if x.get('verdict') in ('intended', 'consistent'))), other=len(rc.get('other') or ()), worse=rc.get('worse') or 0)
            rep.lim('approx', 'rows away from the original is a count over the rows without their offsets: for a function whose code does not match it also holds rows that follow the other block layout, so only its change between before and after says something; the functions an edit touches are found by text (function spans by brace matching)')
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
        if any((r.get('total') or {}).get('scopes') for r in ret.get('rows') or ()): ev_scopes(rep)
        if ret.get('no_build'): rep.lim('coverage', '--no-build: only the existing products of the copy were compared (they may differ from the current sources)')
    elif cmd == 'lint':
        ev_lint(rep); lim_lint(rep)
        rep.ev('bytes', 'the functions looked at are those fcmp grades as different (all with -a); the .o files are those of the status build copy (only a stale target is rebuilt)')
        rep.lim('coverage', 'paths that lose the GOT base register in PIC originals leave false field-offset (C) items. Targets without .o files are not covered')
        if isinstance(ret, dict) and (ret.get('source') or ret.get('source_ok')):
            rep.ev('bytes', 'source check: a `#line` directive still in force at a pin is judged by the line rows of the build copy - the rows on the lines behind it (to the next directive), as the compiler counts them and as the pins number them, against the original: %d shown (the rows differ, or no function can say), %d not shown without -v (the rows are the original\'s: the pins there are lines of the generated file)' % (len(ret.get('source') or ()), len(ret.get('source_ok') or ())))
            rep.lim('approx', 'source check: rows are compared as multisets per function (line, discriminator, how often) for functions whose code matches, as the set of lines with code for the others; line numbers that a renumbered copy outside the stretch has too cannot be told from it (verdict consistent, not intended)')
    elif cmd == 'exec':
        fs = ret.get('funcs') or []; ran = [f for f in fs if not f.get('error')]
        rep.ev('run', 'each function was executed in an emulator (ARM / Thumb-2, VFP) from the original and from the rebuild in the same worlds - arguments, the globals the function refers to (planted by symbol name), what every call out returns and writes - and the observations compared in order: calls out with their arguments (strings and formatted text by content), text written to streams, memory outside the stack changed between two calls, the returned value',
               original=ret.get('original'), original_sha256=sha(ret.get('original')) if ret.get('original') else None, rebuilt=ret.get('rebuilt'), worlds=sum(f.get('worlds', 0) for f in ran), functions=len(ran))
        rep.ev('run', 'worlds are drawn at random and bred by coverage (a world that reaches new code of either build is kept and varied; strings seen by comparisons become argument words; a constant a block of the world is compared with is put there; a word of the world a run faulted on as a pointer becomes one in the next world); a difference is reported only when it is there with either junk pattern for uninitialised registers, stack and heap')
        dv = ret.get('drivers') or {}
        if dv.get('registered') or dv.get('hooks'):
            rep.ev('run', 'drivers: %s%s' % (
                ('the [[exec.func]] entries of the configuration are off (--no-registered)' if dv.get('off') else
                 'the drivers registered for %s ([[exec.func]]) were used for %d of %d function(s)' % (dv.get('target'), dv.get('used') or 0, dv.get('functions') or 0) if dv.get('by') else
                 'no build unit is known for the original, so the [[exec.func]] entries registered for a unit were not used') if dv.get('registered') else 'no registered drivers',
                ''.join('; --hook %s for %s' % (os.path.basename(h['file']), ', '.join(h['funcs'][:6]) or 'no function') for h in dv.get('hooks') or ())),
                registered=dv.get('registered'), used=dv.get('used'), by=dv.get('by'))
            if dv.get('registered') and not dv.get('off') and not dv.get('by'):
                rep.lim('coverage', 'the original is not that of a build unit of the configuration: the drivers registered per unit ([[exec.func]]) were not used - name the unit with --target')
        rep.ev('symbol', 'argument words of a call out: prototype tables (library models, prototypes of the project sources, lint tables), then the format string, then the code of the callee in the linked original where it is conclusive, then a mangled C++ name - the order of lint; values are compared normalised (symbol+offset, string content, heap block number) so that other addresses are no difference')
        cov = [f['cov'] for f in ran if f.get('cov')]
        if cov:
            low = [f['name'] for f in ran if f.get('cov') and f['cov']['orig'][1] and f['cov']['orig'][0] * 2 < f['cov']['orig'][1]]
            rep.lim('coverage', 'no difference found is not equality: only the instructions the worlds reached were compared - %d of %d instructions of the originals (%d function(s) below half: %s)' % (
                sum(c['orig'][0] for c in cov), sum(c['orig'][1] for c in cov), len(low), ', '.join(low[:6]) or '-'), covered=sum(c['orig'][0] for c in cov), total=sum(c['orig'][1] for c in cov))
        wk = [f['name'] for f in ran if f.get('weak')]
        if wk: rep.lim('coverage', '%d function(s) are weak: under %d%% of their instructions were reached, so no difference found says little (%s) - see their cut reasons (cuts[] / -v) and give a better driver' % (len(wk), ran[0].get('weak_below') or 30, ', '.join(wk[:8])), count=len(wk))
        cut = sum(f.get('cut', 0) for f in ran); un = sum(f.get('uninit', 0) for f in ran); ar = sum(f.get('arity', 0) for f in ran)
        both = sum((f.get('both_stopped') or {}).get('worlds', 0) for f in ran); oth = sum((f.get('both_stopped') or {}).get('other', 0) for f in ran)
        if cut: rep.lim('coverage', '%d world(s) were cut (step limit, fault such as a null pointer of the world, an instruction that is not modelled): compared only up to the cut, where they agree%s' % (
            cut, (' - in %d of them both builds stopped (%s): the stores after the last call out are not compared there' % (both, ('%d with another kind of stop' % oth) if oth else 'the same kind of stop in each')) if both else ''), count=cut)
        if un: rep.lim('approx', '%d world(s) depend on uninitialised data (the observations of one build change with the junk pattern): set aside as uninit, not counted as a difference' % un, count=un)
        if ar: rep.lim('approx', '%d world(s) differ only in the argument registers of a call whose argument count is not known: set aside as arity - name the count ([exec] nargs / protos, --nargs)' % ar, count=ar)
        rep.lim('approx', 'calls out are not executed: a model answers the core of the C library (strings, memory, formatting, strtod / strtol, malloc / new, libm, compiler runtime helpers), every other call returns what the world plans - a world can be one the real callees never produce. Stores between two calls are compared by their net effect, not their order; buffers on the stack are compared only as strings or where --dump names them')
        rep.lim('coverage', 'one thread, no signals, no real files, devices or time; NEON and saturating instructions are not modelled (a run that meets one is cut); a callee that only one build has inlined needs --follow')
        if any(f.get('error') for f in fs) or ret.get('missing'): rep.lim('coverage', '%d function(s) were not run: %s' % (sum(1 for f in fs if f.get('error')) + len(ret.get('missing') or ()), '; '.join(['%s (%s)' % (f['name'], f['error'][:60]) for f in fs if f.get('error')][:4] + list(ret.get('missing') or ())[:4])))
        if t: target_feats(rep, t)
    elif cmd == 'audit':
        ev_lint(rep); lim_lint(rep)
        rep.ev('record', 'the backup chain (<backups>/<target>_<time>) is strung together in time order, the CUs changed in each span compiled and paired with the applied/manual records of attempts by time')
        rep.lim('coverage', 'edits that did not go through apply / apply-patch have no backup and are not split into spans (lumped into a manual-edit span)')
    elif cmd == 'prov':
        rep.ev('record', 'classified as confirmed / bytes-only / unverified from the grade (fcmp on the status build copy) + guess records: placeholders and guess comments inside the function, apply records of attempts, keyword lines of documents that carry the tag of the function for the target. The clones of a function (.part.N, .constprop.N, ...) are counted with it')
        rep.lim('approx', "a function name near a guess word in the prose of a document or of a build script is a 'mention': listed, never a reason for bytes-only - a guess recorded in prose only is not seen. A tagged document line is a word match as well (an old line stays until it is edited). In targets without variable DWARF the names of all locals and parameters are guesses")
    elif cmd == 'probe':
        ev_fcmp(rep); lim_fcmp(rep)
        if ret.get('inert'): rep.lim('coverage', '--quick: %d branch(es) (%s) were not swept and took no part in the two-branch stage - both directions at the strongest setting left the function as the comparer saw it; a branch that moves only between the extremes is missed (run without --quick, or with --branch)' % (
            len(ret['inert']), ' '.join('#%d' % k for k in ret['inert'][:12]) + (' ...' if len(ret['inert']) > 12 else '')))
        rep.ev('diag', 'in a diagnostic copy __builtin_expect(!!(cond), 0|1) is put on each conditional branch and --param builtin-expect-probability=N swept; only that CU is compiled and the diff lines of the wanted function and the CU match count compared',
               probs=ret.get('probs'), jobs=ret.get('jobs'))
        if ret.get('expect') == 'patch': rep.ev('diag', 'this compiler has no --param builtin-expect-probability: the option is carried out by a copy of the compiler proper in the work directory whose __builtin_expect hit rate (one number of its predictor table) is N per cent, put first with -B; the compiler\'s own setting is tried as well and shown as 0 / 100. The toolchain is not written to',
                                                control=ret.get('control'))
        if ret.get('expect') == 'fixed': rep.lim('toolchain', 'only the compiler\'s own __builtin_expect setting (shown as 1 / 99) was tried: %s' % ret.get('expect_why'))
        if ret.get('control') is not None and ret.get('expect') == 'param': rep.ev('diag', 'control: the preprocessed CU holds a __builtin_expect, so the unchanged source was compiled at every hit rate of the sweep and compared with the baseline', control=ret.get('control'))
        if ret.get('unstable'): rep.lim('coverage', 'the function changes with the hit rate without any marker at %s (a __builtin_expect of its own: %s) - one compile has one hit rate for all of them, so these hit rates were not read: a probability window that lies there is not seen' % (
            ', '.join(map(str, ret['unstable'])), ', '.join('%s x%d' % kv for kv in sorted((ret.get('foreign_expect') or {}).items(), key=lambda x: (-x[1], x[0]))[:4]) or 'where is not known'))
        if ret.get('natural') is not None: rep.ev('diag', 'natural-form candidates are scored the same way without diagnostic markers (default options) - a match can go straight to apply / apply-patch')
        rep.lim('approx', 'the hit rate N is one per compile: in a two-branch combination each branch is true N %% or 100 - N %% of the time (its direction is chosen per branch, N runs over the whole sweep; at N = 50 both are true 50 %%) - two branches at different distances from 50 %% (one at 50 %% and the other elsewhere) are not seen, nor three branches together. The CU match count may move with the hit rate through a __builtin_expect of another function. The combinations are compiled in the order the single-branch results suggest, up to a limit%s. __builtin_expect distributes over && and ||, so operand branches are tried separately' % (
            (' (%d of %d settings compiled%s)' % (ret['pairs']['tried'], ret['pairs']['of'], ', stopped at a match' if ret['pairs']['stop'] == 'match' else '')) if ret.get('pairs') else ''))
        rep.lim('coverage', 'branches whose condition spans several lines or sits in a macro, the ternary operator and switch are not diagnosed. Diagnostic markers exist only in the copy and are rejected by the apply path')
        if t: target_feats(rep, t)
    elif cmd == 'crossport':
        ev_fcmp(rep); lim_fcmp(rep)
        if ret.get('review') or any(u.get('heads') for u in ret.get('unported') or ()): rep.lim('coverage', 'a function head is not carried over (only an integer return type of the same width is tried, with the whole change), and a candidate that a local variable keeps from compiling is written out for review, not repaired beyond keeping a plain declaration: %d function(s) with another head, %d candidate(s) to review' % (
            sum(1 for u in ret.get('unported') or () if u.get('heads')), len(ret.get('review') or ())))
        rep.ev('source', 'changes of the source target (function text before / after along the backup chain with the apply records of attempts, or the text that matches now) are split into hunks and carried to the same lines of the same-named function; changes of helpers (called functions without a row of their own) are carried with their caller, and \'@N\' pins move by the line distance between the two variants; `#line` directives are carried as the zone they form (first directive to the one that returns to the generated line), their numbers moved like the pins, the file name of the variant rewritten to that of the destination, the directive in front of a pin set to its line in the generated file + 1')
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
            rep.lim('approx', 'a carried `#line` directive names the line the distance between the variants gives it and, for a header, the path of the source variant: where the original of the destination gives that instruction another line (or no row) the candidate is same / worse and the number is set by hand')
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
    elif cmd == 'variants':
        ev_fcmp(rep, counts=True); lim_fcmp(rep, ret.get('unver'))
        rep.ev('source', 'each variant is the text replacements of the specification file applied to a copy of the current sources: an old text has to occur exactly as often as the edit says, else the variant is reported as bad and not built')
        rep.ev('diag', 'per variant only the CUs concerned are compiled from the copy; grade, diff lines (d), branch targets (bt) and line rows of the watched functions, the CU match count and the code digests of all functions are compared with a compile of the unchanged sources')
        rep.ev('bytes', 'line rows: the rows of each function without their offsets, as a multiset of (file, line, discriminator, statement start or not), against those of the original - `rows` is the number by which the two differ, the measure of the row check of apply-patch; variants are the same only with the same code and the same row list in every function')
        rep.ev('diag', 'sign column: the sign-sensitive instructions of each watched function (signed / unsigned conditions by class, asr / lsr, sxt / uxt, narrow loads, divisions, int / float conversions, the signed / unsigned run-time helpers) are counted as a multiset and compared with those of the original; a variant that is closer in differing lines and further in this count is `suspect`, one whose size moves away from the original is `mixed`')
        if 'scopedist' in (ret.get('base') or {}): ev_scopes(rep)
        if any(v.get('types') for v in ret.get('variants') or ()): rep.ev('source', '--types: one variant per declaration site of an integer type in the named functions (return type with its prototypes, parameters in C, locals, for-declarations, casts) and other type of the same width; the edits are whole lines of the current sources (with BASE applied)')
        rep.lim('approx', 'the verdict (match / better / mixed / suspect / same / worse) reads the watched functions and the CU match count only: a higher CU match count can be the alignment of the functions behind the edit (compare `also changed`), and the behaviour is not checked - the sign count is a multiset of instructions, not a proof: block duplication moves it too, and a change of signedness that leaves every count alone is not seen. `recoder apply-patch` (the gate: full build, semantic check) decides what is applied')
        rep.lim('coverage', 'CU compiles only (--full adds the full build): link-level effects - function order, sizes, the product - are not seen; an edit in a header compiles the CUs found by their include lines')
        if t: target_feats(rep, t)
    elif cmd == 'wait':
        rep.ev('record', 'processes are read from /proc: a recoder command is a process whose own argument vector runs the package (python -m recoder ...), given processes are followed by their pid; this command, other waits, pool workers and the processes above it are left out')
        rep.lim('coverage', 'Linux /proc only (elsewhere --pid alone works); a pid can be given to another process after the first one ended - wait for commands you started yourself')
    elif cmd == 'containers':
        rep.ev('record', 'docker ps -a, filtered to the names this scheme gives: <prefix>s<pid>t<time>_<pid>[_<n>]; a container counts as left behind when the recoder process its session names is gone')
        rep.lim('coverage', 'only containers started below a recoder command (or `recoder containers run`) carry such a name: a `docker run` started elsewhere is neither listed nor removed')
    return rep
