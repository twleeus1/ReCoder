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
        self.stderr = []                              # --json: the lines the command wrote to standard error (progress, notes) - part of the document, not of the stream
        self.stray = []                               # --json: lines a process below the command wrote to standard output itself (a worker, a tool)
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
        d = dict(schema=SCHEMA, command=self.command, argv=self.argv, target=self.target, ok=self.ok, exit=self.exit,
                 result=dict(self.result, text=self.text), evidence=self.evidence, limitations=self.limitations, versions=versions())
        if self.stderr: d['stderr'] = list(self.stderr)
        if self.stray: d['stray'] = list(self.stray)
        return d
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

def brief():
    """Short text output was asked for: --brief on the command line (the command sets the variable) or RECODER_BRIEF=1 (not
    0 / empty) in the environment - no Evidence / Limitations lines, no legends below tables."""
    return os.environ.get('RECODER_BRIEF', '') not in ('', '0')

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
def capture(err=None):
    """Collect standard output (with --json the text output goes into result.text). err: a list that takes, line by line,
    what is written to standard error meanwhile (progress lines, notes): with --json the command prints one JSON document and
    nothing else - a caller that reads the two streams as one (`2>&1`, a harness that merges them) still gets one document."""
    buf = io.StringIO(); old = sys.stdout; sys.stdout = buf; olde = sys.stderr; ebuf = None
    if err is not None: ebuf = io.StringIO(); sys.stderr = ebuf
    try: yield buf
    finally:
        sys.stdout = old
        if ebuf is not None:
            sys.stderr = olde; err += [l for l in ebuf.getvalue().split('\n') if l.strip()]

FD_LINES = 2000        # lines of each stream of the processes below a --json command that the document keeps (the last ones)

class FdCapture:
    """--json: the file descriptors of standard output and standard error point at temporary files while the command runs.
    The text output of the command itself is collected in Python (capture); this is for the processes below it - a worker
    process that prints, a tool that complains, a client of a container - which write to the descriptors they inherit, at any
    time, also after the command is through (a helper process that outlives it). stop() puts the descriptors back and gives
    what was written: (lines to standard output, lines to standard error). The document then is all that reaches the stream.
    Where the descriptors cannot be redirected nothing is captured and stop() gives two empty lists."""
    def __init__(self):
        import tempfile
        self.saved = {}; self.tmp = {}
        for fd, stream in ((1, sys.__stdout__), (2, sys.__stderr__)):
            try:
                if stream is not None: stream.flush()
                t = tempfile.TemporaryFile(); old = os.dup(fd); os.dup2(t.fileno(), fd); self.saved[fd] = old; self.tmp[fd] = t
            except (OSError, ValueError, AttributeError): pass
    def stop(self):
        out = {1: [], 2: []}
        for fd, stream in ((1, sys.__stdout__), (2, sys.__stderr__)):
            old = self.saved.pop(fd, None); t = self.tmp.pop(fd, None)
            if old is None: continue
            try:
                if stream is not None: stream.flush()             # (what this process wrote through the stream object itself: into the file, not out behind the document)
            except (OSError, ValueError): pass
            try: os.dup2(old, fd); os.close(old)
            except OSError: pass
            try:
                t.seek(0); out[fd] = [l for l in t.read().decode('utf-8', 'replace').split('\n') if l.strip()][-FD_LINES:]; t.close()
            except (OSError, ValueError): pass
        return out[1], out[2]

class _Null:
    """Where standard error goes once the JSON document is out: nothing may follow it (a message of an exit handler, of a
    finaliser)."""
    def write(self, s): return len(s)
    def flush(self): pass
    def isatty(self): return False

def quiet_stderr():
    """After the JSON document of --json: what Python still writes to standard error while the process ends is dropped."""
    try: sys.stderr.flush()
    except Exception: pass
    sys.stderr = _Null()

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
    rep.ev('bytes', 'scopes v%d: below each function of .debug_info the inlined call sites (DW_TAG_inlined_subroutine: callee, DW_AT_call_file / DW_AT_call_line, nesting, order), the lexical blocks, the declaration lines and - where the bytes of the function are the same - the extents are compared with those of the original; the functions are paired by the comparer and found by address (in a .o by the section and offset of the relocation). Where the bytes of a function are the same its call sites are also paired by the offset their code begins at: the `call line <callee> +0x<offset>` lines name the call line the original has at that very call, and the count of such a function is the count of that pairing (a site with another line, at another place, without a partner); a function whose code differs is read by order' % scopes.VERSION)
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
        if ret.get('cases') is not None:
            rep.ev('bytes', '--cases: the jump tables of each function are read from the code of both files (`ldrls pc, [pc, rX, lsl #2]` with a word table, `addls pc` with a table of branches, tbb / tbh, a Thumb-2 word table; the bound from the `cmp` in front, the lowest value from the subtraction in front of that) - entry i is where case value low + i leads; a body is the code reached from its entry and from no other entry of the table', count=ret['cases'].get('tables'))
            rep.ev('diag', '--cases: the lines of a body are the rows of the line table at its instructions (an inlined call as its call line DW_AT_call_line; a line counts for a body that has at least twice the bytes of it that any other body has); the source order is the order of the middle lines of the bodies, original against rebuild. The content of a body is its calls with the string arguments the value tracking of lint finds, the constants it compares with and loads, the inlined callees')
            rep.lim('coverage', '--cases: a switch the compiler turned into compares has no table and is not seen; a body another body runs into on one side only (a merged tail) and a body two or more others run into are left out of the source order; without line tables on both sides only values, content and layout are compared')
            rep.lim('approx', '--cases: the source order is an estimate from the debug information, which is not exact per instruction (a copied or merged block keeps the line it came from); the content of a body is compared as a multiset of tokens, so `CONTENT` is told only for a mutual exchange of two bodies that are clearly more alike crosswise')
        if any(f.get('frame') for f in ret.get('funcs') or ()):
            rep.ev('bytes', '--frames: per function that differs, the bytes its prologue takes from sp for locals (`sub sp`; pushes and a `sub sp` in front of them apart) are read from the code of both files, and the sp offsets its instructions use (`[sp, #N]`, `add rX, sp, #N`)')
            rep.lim('approx', '--frames: the slots are paired through an alignment of the two instruction sequences by the shape of the instructions (registers and sp offsets left out); a slot counts as differing when most of its pairs name another offset than its own (or its own plus the difference of the frames). Bodies of one shape can pair crosswise and code that differs much aligns badly: a measure to compare by, not a count of variables')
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
        ly = (ret.get('layout') or {}) if isinstance(ret, dict) else {}
        if ly.get('known'):
            rep.ev('bytes', 'link layout: the linked file of the full build before and after (each in a copy) is read with the original - the size of .text, filesz / memsz of every LOAD segment and the file offset of the later ones, the size of the file -, and the figures are taken apart: per function its code, its unwind entry and its line program, per section what the functions leave of it. The change is held to the parts it alters: one that ends further from the original (|after - original| > |before - original|) rejects it without --force (reason layout-regressed), a figure that ends further only by functions the change does not alter does not: %s%s' % (
                'held to: ' + ', '.join(ly.get('held', ly.get('away'))) if ly.get('held', ly.get('away')) else 'nothing it alters moved away', '; further only by parts it does not alter: ' + ', '.join(ly['explained']) if ly.get('explained') else ''), away=list(ly.get('held', ly.get('away')) or ()), explained=list(ly.get('explained') or ()))
            rep.lim('approx', 'link layout: sizes of the linked file and of its parts, not its bytes - equal sizes do not make the file the original (the SHA-256 says that). Padding and alignment follow from the functions around them: where the edit alters a function that is not the original\'s yet and the padding ends further, the edit is held to it; a rejection the original backs: --force')
        pl = (ret.get('place') or {}) if isinstance(ret, dict) else {}
        if pl.get('known'):
            rep.ev('bytes', 'debug-information entries: the entries directly below each compilation unit of .debug_info of the linked file before and after (functions, variables, types, the abstract instances of inlined functions - written in the order the compiler first inlines them) were compared with the original as sequences of names: %d -> %d out of place; %s' % (
                pl['dies'][0], pl['dies'][1], 'held to: ' + ', '.join(pl['held']) if pl.get('held') else 'no unit moved away'), away=list(pl.get('held') or ()))
            if pl.get('attrs') is not None:
                rep.ev('bytes', 'debug-information attributes: the attributes of the entries the two files pair (down to parameters, locals, members; DW_AT_inline, types, declaration lines - without addresses, locations, ranges, call sites and the subtree of an inlined call) were compared with the original before and after: %d -> %d rows differ; %s' % (
                    pl['attrs'][0], pl['attrs'][1], 'held to: ' + ', '.join(pl['attrs_held']) if pl.get('attrs_held') else 'no entry both builds have carries more than before'), away=list(pl.get('attrs_held') or ()))
            rep.lim('coverage', 'debug-information entries: their order and the attributes of the paired entries that the declarations decide - not what follows from the code (locations, extents, the subtree of an inlined call: the scope trees say that) and not the other debug sections; the same number out of place in another order is said and is no regression; an entry the build before lacked is compared for the first time and is not held against the change')
        rc = (ret.get('rows_changed') or {}) if isinstance(ret, dict) else {}
        if rc.get('known'):
            rep.ev('bytes', 'line rows: for every function the rows of its line table (line and discriminator, each row as often as it is there) were compared with the original before and after the edit - %d function(s) the edit does not touch changed, %d of them farther from the original (a warning, not a rejection); `#line` directives of the edit still in force at a pin: %d (%d of them with the rows of the original behind them, as the line rows of the build say - a note; the others a warning)' % (
                len(rc.get('other') or ()), rc.get('worse') or 0, len(ret.get('line_drift') or ()), sum(1 for x in ret.get('line_drift') or () if x.get('verdict') in ('intended', 'consistent'))), other=len(rc.get('other') or ()), worse=rc.get('worse') or 0)
            rep.lim('approx', 'rows away from the original is a count over the rows without their offsets: for a function whose code does not match it also holds rows that follow the other block layout, so only its change between before and after says something; the functions an edit touches are found by text (function spans by brace matching)')
        ex = (ret.get('exec') or {}) if isinstance(ret, dict) else {}
        if ex:
            rep.ev('run', '--exec: the functions %s were run in an emulator in the linked file of the edit (its full build in a copy) and in the original on the same inputs, %s worlds each, and what a caller can observe was compared (recoder exec); a function that differs is run in the linked file of the current sources too, and only a difference the edit brings keeps the apply back (reason exec-differs)%s' % (
                ', '.join(ex.get('funcs') or ()) or '-', ex.get('worlds') or 0, ' - not run: %s' % ex['error'] if ex.get('error') else ''), funcs=list(ex.get('funcs') or ()), new=list(ex.get('new') or ()))
            rep.lim('coverage', '--exec: no difference in the worlds that were run is no proof of the same behaviour - see the coverage of `recoder exec` for the function (worlds cut short, instructions not reached)')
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
        if any(r.get('link') for r in ret.get('rows') or ()):
            rep.ev('bytes', 'linked file (-v): SHA-256 of the product and of the original; layout = size of .text, filesz / memsz of the LOAD segments, file offset of the later ones, size of the file; order = the FUNC symbols of both files by address, the fewest that stand at another place among the others; unwind = the entries of .ARM.exidx / .ARM.extab of the functions both have (kind, opcodes, personality routine, the bytes of the table entry); num = per CU what the apply path counts (numbered symbols whose gap differs, or functions out of place in the object - of a name several units define the copy below the FILE symbol of the object, read from one symbol table); line = per CU the functions whose code matches and whose line table differs row by row; names = the numbered local symbols of the symbol table whose name is not the original\'s, per FILE symbol; the stubs of the linker (interworking stubs, veneers) are left out of order and counted apart')
            rep.lim('approx', 'unwind: the handler data of a C++ function is read (call sites, action records, type table, exception specifications): the words that stand for types are compared by the type the slot they point to names - the same types at another address are the same entry -, every other byte as it is; an entry of another form whose whole words differ while the tables stand at other addresses, or a type no symbol names, is counted apart - not shown to be a difference, not shown to be none; order pairs a name that several units define by its turn among them')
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
        bc = sorted({n for f in ran for n in f.get('bool_calls') or ()})
        if bc: rep.ev('run', 'calls out answered with 0 / 1 only, because the callee is declared to return bool (declarations of the sources of the unit and of [exec] protos, or the debug information of the original): %s%s - the declaration is trusted; --no-bool-returns gives them any value' % (', '.join(bc[:8]), ' ...' if len(bc) > 8 else ''))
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
    elif cmd == 'help':
        rep.ev('record', 'the argparse definitions of this version: the first sentence of each help text (`recoder <command> --help` prints the whole text)')
    elif cmd == 'contracts':
        rep.ev('source', 'generated from the argparse definitions and the contracts.CONTRACTS table')
    elif cmd == 'variants':
        ev_fcmp(rep, counts=True); lim_fcmp(rep, ret.get('unver'))
        rep.ev('source', 'each variant is the text replacements of the specification file applied to a copy of the current sources: an old text has to occur exactly as often as the edit says, else the variant is reported as bad and not built')
        rep.ev('diag', 'per variant only the CUs concerned are compiled from the copy; grade, diff lines (d), branch targets (bt) and line rows of the watched functions, the CU match count and the code digests of all functions are compared with a compile of the unchanged sources')
        rep.ev('bytes', 'line rows: the rows of each function without their offsets, as a multiset of (file, line, discriminator, statement start or not), against those of the original - `rows` is the number by which the two differ, the measure of the row check of apply-patch; variants are the same only with the same code and the same row list in every function')
        rep.ev('diag', 'sign column: the sign-sensitive instructions of each watched function (signed / unsigned conditions by class, asr / lsr, sxt / uxt, narrow loads, divisions, int / float conversions, the signed / unsigned run-time helpers) are counted as a multiset and compared with those of the original; a variant that is closer in differing lines and further in this count is `suspect`, one whose size moves away from the original is `mixed`')
        if any(c and c.get('frame') is not None for c in ((ret.get('base') or {}).get('funcs') or {}).values()):
            rep.ev('diag', 'frame / slots: for each watched function that differs, the bytes its prologue takes from sp for locals (original / rebuild) and the sp offsets of the original that the aligned instructions pair with another offset of the rebuild (frames.py; a slot that only moved with the frame is not counted) - no part of the verdict')
        rep.ev('diag', 'the other functions of the compiled CUs: num is the measure of status and of the apply path for each compiled object (numbered-symbol gaps, or the order of the functions against the original for a target scored by function order); `order` compares the order in which the object of the variant and that of the baseline define their functions (by section, then address) and names the fewest functions that have to move; `LOST MATCH` is every function of the CUs that matches in the baseline compile and not in that of the variant. A variant that is closer, or a new match, with a num further from the original or a lost match is `mixed`')
        if 'scopedist' in (ret.get('base') or {}): ev_scopes(rep)
        if (ret.get('base') or {}).get('exec') or any(v.get('exec') for v in ret.get('variants') or ()):
            rep.ev('run', '--exec: the watched functions were run in an emulator in the linked file of each variant the link check built, and of the current sources, against the original on the same inputs (recoder exec on the file of the full build in a copy); `not in the baseline` = a function that differs in the variant and not in the current sources. No part of the verdict')
            rep.lim('coverage', '--exec: no difference in the worlds that were run is no proof of the same behaviour (worlds cut short, instructions not reached: `recoder exec <unit> --rebuilt <file> <function> -v`)')
        if any(v.get('types') for v in ret.get('variants') or ()): rep.ev('source', '--types: one variant per declaration site of an integer type in the named functions (return type with its prototypes, parameters in C, locals, for-declarations, casts) and other type of the same width; the edits are whole lines of the current sources (with BASE applied)')
        if any((v.get('types') or {}).get('kind') == 'combo' for v in ret.get('variants') or ()): rep.ev('source', '--combine: a combination is built from its sites - the changes of one source line are put into one new line, the variables of one declaration into one new declaration text - and applied like any other variant; `line` = every type combination of the variables one source line declares, a number = every combination of up to that many sites')
        rep.lim('approx', 'the verdict (match / better / mixed / suspect / same / worse) reads the watched functions and the CU match count only: a higher CU match count can be the alignment of the functions behind the edit (compare `also changed`), and the behaviour is not checked - the sign count is a multiset of instructions, not a proof: block duplication moves it too, and a change of signedness that leaves every count alone is not seen. `recoder apply-patch` (the gate: full build, semantic check) decides what is applied')
        lk = [v for v in ret.get('variants') or () if v.get('link')]
        if (ret.get('base') or {}).get('link'):
            rep.ev('build', 'link check: the current sources and %d variant(s) were each built whole in a copy (the build script of the target) and the linked file read - the size of .text, filesz / memsz of every LOAD segment and the file offset of the later ones, the size of the file - against the original and against the build of the current sources, taken apart per function and per section; a variant that moves a part it alters away from the original (LINK AWAY: %d) is `mixed`, not match / better - a figure that ends further only by functions the variant does not alter is not held against it' % (
                len(lk), sum(1 for v in lk if v.get('link_away'))), checked=len(lk), away=sum(1 for v in lk if v.get('link_away')))
            rep.lim('coverage', 'link check: only the variants judged match / better / mixed / suspect are built whole (--link all: every one that compiles; --link none: none) - for the others, and for what the figures do not hold (the bytes of the linked file), `recoder apply-patch` is the gate')
        else: rep.lim('coverage', 'CU compiles only (no variant qualified for the link check, or --link none; --full adds the full build): link-level effects - function order, sizes, the product - are not seen')
        rep.lim('coverage', 'an edit in a header compiles the CUs found by their include lines')
        if t: target_feats(rep, t)
    elif cmd == 'why':
        ev_fcmp(rep, ret.get('_orig'), counts=True)
        rep.ev('insn', 'both bodies are read as instructions (capstone; padding and literal-pool words left out; a literal load carries what it loads, a call its target, a movw / movt pair the address it builds) and compared on a key without register names and sp offsets: the ordered alignment = in place, further rounds over what is left = moved stretches, the rest paired on a looser key (constants, conditions) or one-sided; every pair is then compared exactly (the same / another register / another sp offset)')
        rep.ev('diag', 'the shares are counts of instructions per kind; the primary kind is the largest share, or - with 20 % or more of them - the code only one side has (struct + tail) or the conditional execution only one side has (ifconv)')
        if (ret.get('sizes') or {}).get('room'): rep.ev('bytes', 'link room: the first function behind the code of the unit in the rebuilt linked product and in the original (symbol tables): the padding in front of it, the alignment it stands on, how far it stands from its place in the original')
        rep.lim('approx', 'a classification, not a proof - the comparer alone decides whether a function matches; the pairing follows the place in the code (bodies of one shape can pair crosswise); an address far from any symbol can read as different content on the two sides (const); a difference a branch probability causes shows as its symptom (regs, layout, ifconv)')
        if t: target_feats(rep, t)
    elif cmd == 'isolate':
        ev_fcmp(rep, counts=True)
        rep.ev('build', 'reference: the CU compiled from the current sources as it is; each level of pruning (closure, data, unit) is accepted only when the function in the pruned copy has the bytes of the reference - the comparer, object against object, relocation targets by name and content')
        rep.ev('diag', 'marked branches only: neutral = compiled with the function-like macro that takes every __builtin_expect away, the function still has the bytes of the reference, the marker is written so that the macro leaves it alone; split = a copy of the compiler proper predicts a condition expected to be true with a table entry of its own; control = the unchanged copy compiled at every hit rate - only the hit rates at which it is the reference are read')
        if ret.get('branches') is not None: rep.ev('diag', '--grid: one compile per branch and probability, the function compared with the original alone (grade, d + bt + pool); `same` = the bytes of the reference')
        rep.lim('approx', 'a probability found here is a measurement, not a source form; one compile has one hit rate (two branches cannot have unrelated probabilities); __builtin_expect does nothing on a switch')
        rep.lim('coverage', 'pruning finds function definitions in the text: a definition a macro makes is not seen and stays; the function alone is compared - what an edit does to other functions of the CU is not looked at')
        if t: target_feats(rep, t)
    elif cmd == 'bbro':
        rep.ev('diag', 'the pass bb-reorder (find_traces: rounds with falling thresholds, a Fibonacci heap of start blocks keyed by frequency; connect_traces: chaining, duplication of small blocks) is run on the blocks, edges, probabilities and frequencies read from the dump - GCC 4.6 (-fdump-rtl-bbro) as the round scripts follow it, GCC 4.7 and later (-fdump-rtl-bbro-details-blocks) after bb-reorder.c of 4.9 / 5: the same rounds, heap and choice of successors; a block is copied by its size in bytes against the least length of a jump (2 in ARM and Thumb code) or 8 times that where the edge is hot, `hot` is measured against the frequency of the entry block, a function that is `unlikely executed` is laid out for size. replay = against the `Final order:` of the same dump, --against = the block frequencies and edge probabilities of a really compiled variant in the base graph against that variant\'s `Final order:`')
        rep.lim('approx', 'a simulation - a result here is a prediction until the variant is compiled. Checked against real compiles: GCC 4.6.3 - one large function, 21 of 22 variants reproduced, 20 of 22 functions of its CU replayed; GCC 5.4 (Thumb-2) and 4.9.3 (ARM) - every function with more than one block of 24 compilation units replayed without learning (916 of 916, the log line by line), and of 130 really compiled probability variants with the control flow of the base (their order differs from the base in 96) the order was predicted for all. The frequencies a source change gives the blocks are not known: they come from a dump of the variant, from --freq, or from --prob, whose frequencies are an estimate (the flow through the graph scaled to the dump: with only the changed probabilities given, the order of 71 of 87 real variants came out, 48 of the 64 whose order moved)')
        rep.lim('coverage', 'GCC 4.6: <source>.206r.bbro. GCC 4.7 and later: the dump needs -details-blocks (the plain dump has no blocks and edges); the size of a block the log does not name is estimated from its insn patterns (ARM port, ARM and Thumb-2 code); profile feedback and hot / cold partitioning are not followed. The exceptions of connect_traces are learned from the real order of the base dump, so a what-if is most reliable near the base')
    elif cmd == 'dies':
        rep.ev('bytes', 'the entries directly below each compilation unit of .debug_info (DW_TAG children of the unit: functions, the abstract instances of inlined functions, variables, types) were read from both files with pyelftools and compared as sequences of names, unit by unit (paired by DW_AT_name); out of place = the fewest entries that have to move to turn one order into the other, plus the entries one side only has')
        rep.ev('bytes', 'the attributes of the entries the two files pair were compared too, each entry with what stands below it (parameters, locals, members, enumerators): a reference by the entry it names, a file number by the file of the line table; left out is what follows from the code - addresses, locations, ranges, the frame base, DW_AT_sibling, the call line and the subtree of an inlined call or a call site, the constant value of a variable')
        rep.lim('coverage', 'the order of the entries and the attributes the declarations decide: the scopes of the code (`recoder cmp --calls`) and the other debug sections are not compared here; entries of one name in one unit are paired by their turn, entries below an entry by tag and name in their turn - an entry that moved among others of its name is compared with another one')
    elif cmd == 'early':
        rep.ev('diag', 'ipa_reverse_postorder of GCC 4.9 (ipa-utils.c) run on the symbol table of the dump: nodes in dump order, a depth-first search over the caller lists and the aliases, pass 0 from the externally visible functions whose address is not taken, pass 1 from the rest; edges from an always-inline caller to a callee that is not are not followed' + ('; compared with the `;; Function` order of the einline dump' if isinstance(ret, dict) and ret.get('check') else ''))
        rep.lim('approx', 'a simulation of the function of one compiler version (verified: GCC 4.9.3, 177 of 177 functions of a C++ unit, base and variant, and the packaged fixture; GCC 5.4 on the small source of the fixture only). The dump does not print always_inline: `extern inline` functions with a body count as such, others are named with --always. A what-if (--addr / --drop) changes the graph of the dump, not the source: the edit that does it can change more - compile it and check with --einline')
        rep.lim('coverage', 'the early order decides when the early inliner first inlines a function; an abstract instance that is first written by a later pass (the IPA inliner, function splitting) does not follow it')
    elif cmd == 'wait':
        rep.ev('record', 'processes are read from /proc: a recoder command is a process whose own argument vector runs the package (python -m recoder ...), given processes are followed by their pid; this command, other waits, pool workers and the processes above it are left out')
        if ret.get('mine'): rep.ev('record', '--mine: a WORD / --any matched only the commands whose environment (/proc/<pid>/environ) has the RECODER_CONTAINER_PREFIX of this command; %d matching command(s) of another session were left out' % len(ret.get('skipped') or ()))
        rep.lim('coverage', 'Linux /proc only (elsewhere --pid alone works); a pid can be given to another process after the first one ended - wait for commands you started yourself')
    elif cmd == 'containers':
        rep.ev('record', 'docker ps -a, filtered to the names this scheme gives: <prefix>s<pid>t<time>_<pid>[_<n>]; a container counts as left behind when the recoder process its session names is gone')
        rep.lim('coverage', 'only containers started below a recoder command (or `recoder containers run`) carry such a name: a `docker run` started elsewhere is neither listed nor removed')
    return rep
