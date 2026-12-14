"""`recoder mcp` - a thin MCP server over the recoder commands (stdio transport: one JSON-RPC 2.0 message per line; standard library only).

Every tool runs the corresponding command in a child process, `python -m recoder <command> ... --json`, and returns that JSON document
unchanged: {schema, command, argv, target, ok, exit, result{..., text[]}, evidence[], limitations[], versions} - the same document
the command line prints, so a verdict always arrives with what it rests on and what it could not see.

  status           recoder status            last recorded SHA / grade table, or build and record (build = true)
  fcmp             recoder cmp               the function comparer: a build unit (its status build copy), or an original against a .o
  lint             recoder lint              semantic comparison of functions whose bytes differ
  search_patterns  recoder pat search        the pattern knowledge (cause, evidence, where confirmed)
  env_detect       recoder env detect        build environment of an original
  probe            recoder probe             branch-probability diagnosis of one function (in scratch copies)
  submit_patch     recoder apply-patch --strict     the only tool that changes sources

submit_patch has no write path of its own. The edit is handed to `apply-patch --strict`, which rejects diagnostic markers, checks the
edit with full builds of a copy before and after, runs the semantic check (lint), rejects illusory gains and calls added to code that
does not match, and only then backs up, writes, rebuilds in place and reverts when the match count dropped. There is no force option here.

Tool calls run one at a time (they share the scratch copies of the project) on a worker thread, so `ping` is answered while a build
runs. `notifications/cancelled` stops a running read-only tool (its child process is killed); submit_patch is never interrupted."""
import os, sys, json, shutil, tempfile, threading, subprocess

NAME = 'recoder'
PROTOCOLS = ('2025-06-18', '2025-03-26', '2024-11-05')          # protocol revisions this server speaks (newest first)
STRUCTURED_FROM = '2025-06-18'                                    # structuredContent exists from this revision on

INSTRUCTIONS = (
    'ReCoder verifies byte-matching rebuilds: sources restored from an original ARM ELF are compiled with the original compiler and compared '
    'function by function. Typical loop: status (where do we stand) -> fcmp / lint on a function that differs (lint tells whether it '
    'behaves differently: strings, call targets, constants) -> search_patterns / probe for source forms that move the compiler output -> '
    'submit_patch. Sources change only through submit_patch; it is checked with full builds, the semantic check and the strict rules, and '
    'is reverted automatically when the match count drops. Never put __builtin_expect or --param probes into a patch: they are diagnosis '
    'only and are rejected. Every result carries evidence[] and limitations[]: quote them when reporting a verdict.')

def _s(desc, **kw): return dict(dict(type='string', description=desc), **kw)
def _b(desc): return dict(type='boolean', description=desc)
def _a(desc, items='string'): return dict(type='array', items=dict(type=items), description=desc)
TEXT = _b('include result.text, the lines the command line would print (default true)')

def _schema(props, required=()):
    return dict(type='object', properties=dict(props, include_text=TEXT), required=list(required), additionalProperties=False)

TOOLS = [
    dict(name='status', title='Build status',
         description='SHA equality and per-function grade counts (match / align / diff / missing / renum / foreign / extra) of the build units. '
                     'Without build: the last recorded table. With build = true: build the units (all, or `targets`) in scratch copies, compare with the '
                     'originals, record the result and warn when something got worse than the previous record (exit 2).',
         inputSchema=_schema(dict(build=_b('build and record now instead of showing the last record (default false)'),
                                  targets=_a('build units to build (default: all); only with build = true'),
                                  verbose=_b('also list every function that is not a match, with the reason'))),
         annotations=dict(readOnlyHint=False, destructiveHint=False, openWorldHint=False)),
    dict(name='fcmp', title='Function comparer',
         description='Compare functions byte by byte, relocation aware. Give `target` (a build unit: every .o of its status build copy is compared, '
                     'rebuilt only when the sources changed) or `original` + `object` (paths of an original ELF and a rebuilt .o). `functions` limits the '
                     'comparison to those symbols. Grades: match, align (only padding differs), diff (with the offset and kind of the first difference), '
                     'missing, extra, renum (only a clone number differs), foreign. Where the original has debug information for functions each function also says how its scope tree '
                     'differs (`scopes`: inlined call sites - call line DW_AT_call_line, order, nesting -, lexical blocks, declaration lines, extents): a matching function can differ there.',
         inputSchema=_schema(dict(target=_s('build unit / target name of the project configuration'), functions=_a('function symbols to compare (default: all)'),
                                  original=_s('path of an original ELF (instead of target)'), object=_s('path of a rebuilt .o (with original, or with target to compare one file)'),
                                  only_bad=_b('leave out matching functions'), verbose=_b('show notes (cause of align, unverified masks)'),
                                  diff_lines=_b('add per function the number of differing lines of the normalised listing (d), of branch targets that differ (bt: d 0 with bt > 0 is the same instructions in another block order - not alignment) and of literal loads in another pool slot (pool)'), rebuild=_b('target form: rebuild the copy first'),
                                  calls=_b('list below each function the entries of its scope tree in the debug information that differ: the call line of an inlined call (original | rebuilt; paired by the offset its code begins at where the bytes of the function are the same), call order, lexical blocks, declaration lines'),
                                  sites=_b('as calls, without a cut, and with the whole table of the inlined call sites and lexical blocks of both sides (funcs[].sites)'),
                                  cases=_b('the jump tables (switch) of each function: which case value leads to which body (offset, source lines, content) and the order of the case bodies in the source, original against rebuild (funcs[].cases, cases)'),
                                  frames=_b('the stack frame of each function that differs: the bytes its prologue takes from sp for locals, original / rebuild, and the sp offsets of the original that the aligned instructions pair with another offset of the rebuild (funcs[].frame)'))),
         annotations=dict(readOnlyHint=True, openWorldHint=False)),
    dict(name='lint', title='Semantic comparison',
         description='For functions whose bytes differ: do they still do the same thing as the original? Compares strings, call targets, float and integer '
                     'constants, globals, call arguments, and where the arguments of a call and the returned value come from - a constant, a call result, an argument, '
                     'a load, nothing set - (grade A = certain, B = likely, C = for reference). Give `target` (a build unit, or "all" for '
                     'every unit that is not done) or `original` + `object` paths.',
         inputSchema=_schema(dict(target=_s('build unit name, or "all"'), functions=_a('function symbols (default: every function that differs)'),
                                  original=_s('path of an original ELF (instead of target)'), object=_s('path of a rebuilt .o (with original)'),
                                  all_functions=_b('matching functions too'), min_grade=_s('lowest grade shown in result.text: A, B or C (default C)', enum=['A', 'B', 'C']),
                                  rebuild=_b('target form: rebuild the copy first'))),
         annotations=dict(readOnlyHint=True, openWorldHint=False)),
    dict(name='search_patterns', title='Pattern knowledge',
         description='Search the pattern library: source-level rewrites that are known to change GCC output without changing behaviour (kind = code: '
                     '`recoder run` generates variants) and recorded knowledge (kind = knowledge). Every word of `query` must occur in the name, cause or '
                     'evidence. Returns name, kind, cause, evidence and the GCC versions / architectures where the effect was confirmed.',
         inputSchema=_schema(dict(query=_s('words to look for, e.g. "return register" or "branch probability"; empty = list all'),
                                  limit=dict(type='integer', minimum=0, description='maximum number of patterns (default 20, 0 = all)'))),
         annotations=dict(readOnlyHint=True, openWorldHint=False)),
    dict(name='env_detect', title='Build environment of an original',
         description='Read the build environment out of an original ELF: compiler and package revision, recorded options, build paths, architecture / '
                     'FPU / float ABI, link options, build timestamps, statically linked libraries, CU list and link order. Every item is marked certain, '
                     'inferred or unknown, with its evidence.',
         inputSchema=_schema(dict(path=_s('path of the ELF file'), fast=_b('skip the DIE walk (no --gc-sections / optimisation-shape evidence)')), ['path']),
         annotations=dict(readOnlyHint=True, openWorldHint=False)),
    dict(name='probe', title='Branch-probability diagnosis',
         description='Find out which branch probabilities would give the block layout of the original: in scratch copies `__builtin_expect` is put on each '
                     'conditional branch of `function` and --param builtin-expect-probability swept, then natural source forms with that effect are tried. '
                     'Diagnosis only - the markers never reach the sources; a natural form that matches can be sent with submit_patch. Compiles many variants.',
         inputSchema=_schema(dict(target=_s('target name'), function=_s('function name'), probs=_a('hit rates to sweep, percent (default 50,55,65,75,85,90,95,99; a value below 50 is the hit rate 100 - p of the other direction)', 'integer'),
                                  branches=_a('only these branch numbers', 'integer'), depth=dict(type='integer', enum=[1, 2], description='2 = also combinations of two branches (default)'),
                                  natural=_b('try natural source forms (default true)'), dump=_b('also summarise the compiler dumps (fnsplit, inline, IRA, profile_estimate)')),
                             ['target', 'function']),
         annotations=dict(readOnlyHint=False, destructiveHint=False, openWorldHint=False)),
    dict(name='submit_patch', title='Apply a source edit through the gate',
         description='Change the restored sources of `target`. Give `patch` (a unified diff; file names as in the editable source directory, -p0 or -p1) or '
                     '`files` ({file name: complete new text}). The edit goes through `recoder apply-patch --strict`: diagnostic markers are rejected; the edit '
                     'is built in a copy and compared with a build of the current sources; it is rejected when the match count drops (match-decreased), when a '
                     'function that does not match gains semantic differences (lint-rejected), when the gain is illusory - the count rises but no edited '
                     'function newly matches (illusory) - or when calls were added to a function that does not match (call-added). Only then: backup, write, '
                     'rebuild in place, and automatic revert when the match count dropped (reverted). There is no force. result.applied and result.reason '
                     'tell the outcome; result.gates lists what each check saw. dry_run = true runs the checks without writing.',
         inputSchema=_schema(dict(target=_s('target name'), patch=_s('unified diff of the edit'),
                                  files=dict(type='object', additionalProperties=dict(type='string'), description='alternative to patch: {source file name: complete new text}'),
                                  function=_s('the function the edit is about (for the attempt log)'), note=_s('short note for the attempt log'),
                                  dry_run=_b('check only, do not write (default false)')), ['target']),
         annotations=dict(readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)),
]
BYNAME = {t['name']: t for t in TOOLS}
UNINTERRUPTIBLE = ('submit_patch',)

class ToolError(Exception):
    pass

def _check(name, args):
    """Arguments against the input schema of the tool (types of the listed properties, required, no unknown names)."""
    sch = BYNAME[name]['inputSchema']; P = sch['properties']
    if not isinstance(args, dict): raise ToolError('arguments must be an object')
    for k in sch['required']:
        if k not in args: raise ToolError('missing argument: %s' % k)
    T = dict(string=str, boolean=bool, integer=int, array=list, object=dict)
    for k, v in args.items():
        if k not in P: raise ToolError('unknown argument: %s (known: %s)' % (k, ', '.join(P)))
        ty = P[k]['type']
        if not isinstance(v, T[ty]) or (ty == 'integer' and isinstance(v, bool)): raise ToolError('argument %s must be of type %s' % (k, ty))
        if 'enum' in P[k] and v not in P[k]['enum']: raise ToolError('argument %s must be one of %s' % (k, P[k]['enum']))
        if ty == 'array':
            it = T[P[k]['items']['type']]
            if any(not isinstance(x, it) or isinstance(x, bool) for x in v): raise ToolError('argument %s must be a list of %s' % (k, P[k]['items']['type']))
        if ty == 'string' and v.startswith('-') and k not in ('patch', 'note', 'query'): raise ToolError('argument %s must not start with "-"' % k)
    return args

def _names(v, what):
    for x in v:
        if x.startswith('-'): raise ToolError('%s must not start with "-": %r' % (what, x))
    return list(v)

def argv_for(name, a, tmp):
    """Tool call -> argument list of the recoder command (without --json). `tmp()` gives a scratch directory that is removed after the call."""
    if name == 'status':
        if not a.get('build'):
            if a.get('targets'): raise ToolError('targets is only used with build = true (without build the last record of every unit is shown)')
            return ['status'] + (['-v'] if a.get('verbose') else [])
        return ['status'] + (_names(a['targets'], 'target') if a.get('targets') else ['--all']) + (['-v'] if a.get('verbose') else [])
    if name in ('fcmp', 'lint'):
        fl = []
        if name == 'fcmp': fl = [f for k, f in (('only_bad', '-q'), ('verbose', '-v'), ('diff_lines', '-d'), ('rebuild', '--build'), ('calls', '--calls'), ('sites', '--sites'), ('cases', '--cases'), ('frames', '--frames')) if a.get(k)]
        else: fl = [f for k, f in (('all_functions', '-a'), ('rebuild', '--build')) if a.get(k)] + (['-g', a['min_grade']] if a.get('min_grade') else [])
        fns = _names(a.get('functions') or [], 'function')
        if a.get('original'):
            if a.get('target'): raise ToolError('give either target or original + object')
            if not a.get('object'): raise ToolError('original needs object (the rebuilt .o)')
            return ['cmp' if name == 'fcmp' else 'lint', a['original'], a['object']] + fns + fl
        if not a.get('target'): raise ToolError('give target, or original + object')
        if a.get('object'):
            if name == 'lint': raise ToolError('object goes with original (for a target, lint uses its build copy)')
            return ['cmp', a['target'], a['object']] + fns + fl
        return ['cmp' if name == 'fcmp' else 'lint', a['target']] + fns + fl
    if name == 'search_patterns':
        return ['pat', 'search'] + [w for w in (a.get('query') or '').split() if not w.startswith('-')] + ['--limit', str(a.get('limit', 20))]
    if name == 'env_detect':
        return ['env', 'detect', a['path']] + (['--fast'] if a.get('fast') else [])
    if name == 'probe':
        r = ['probe', a['target'], a['function']]
        if a.get('probs'): r += ['--probs', ','.join(str(int(x)) for x in a['probs'])]
        if a.get('branches'): r += ['--branch', ','.join(str(int(x)) for x in a['branches'])]
        if a.get('depth'): r += ['--depth', str(a['depth'])]
        if a.get('natural') is False: r += ['--no-natural']
        if a.get('dump'): r += ['--dump']
        return r
    if name == 'submit_patch':
        if bool(a.get('patch')) == bool(a.get('files')): raise ToolError('give exactly one of patch (unified diff) and files ({name: new text})')
        d = tmp()
        if a.get('patch'):
            spec = os.path.join(d, 'submit.patch')
            with open(spec, 'w') as f: f.write(a['patch'] if a['patch'].endswith('\n') else a['patch'] + '\n')
        else:
            spec = os.path.join(d, 'files'); os.mkdir(spec)
            for n, s in a['files'].items():
                if not n or os.path.basename(n) != n or n in ('.', '..'): raise ToolError('files: %r is not a plain file name of the source directory' % n)
                with open(os.path.join(spec, n), 'w') as f: f.write(s)
        r = ['apply-patch', a['target'], spec] + ([a['function']] if a.get('function') else [])
        r += ['--strict', '--note', 'mcp' + (':' + a['note'] if a.get('note') else '')]             # --strict: never --force
        if a.get('dry_run'): r += ['--dry-run']
        return r
    raise ToolError('unknown tool: %s' % name)

class Server:
    def __init__(self, config=None, cwd=None, timeout=3600, python=None, env=None):
        self.cwd = cwd; self.timeout = timeout; self.python = python or sys.executable
        self.env = dict(os.environ if env is None else env)
        if config: self.env['RECODER_CONFIG'] = os.path.abspath(config)
        root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))        # so that the child finds this package without an install
        pp = [x for x in self.env.get('PYTHONPATH', '').split(os.pathsep) if x]
        if root not in pp: self.env['PYTHONPATH'] = os.pathsep.join([root] + pp)
        self.protocol = PROTOCOLS[0]
        self.wlock = threading.Lock(); self.runlock = threading.Lock(); self.jobs = {}; self.jlock = threading.Lock(); self.threads = []
        self.out = None

    # ---------------------------------------------------------------- running a command
    def run_cli(self, argv, job=None):
        """-> (the JSON document of the command | None, error text | None)."""
        cmd = [self.python, '-m', 'recoder'] + argv + ['--json']
        try: p = subprocess.Popen(cmd, cwd=self.cwd, env=self.env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors='replace', start_new_session=True)
        except OSError as e: return None, 'could not start %s: %s' % (cmd[0], e)
        if job is not None: job['proc'] = p
        try: so, se = p.communicate(timeout=self.timeout)
        except subprocess.TimeoutExpired:
            self._kill(p); so, se = p.communicate(); return None, 'timed out after %d s: recoder %s' % (self.timeout, ' '.join(argv[:3]))
        if job is not None and job.get('cancelled'): return None, 'cancelled'
        for l in reversed(so.splitlines()):
            l = l.strip()
            if l.startswith('{'):
                try: return json.loads(l), None
                except ValueError: break
        return None, 'recoder %s gave no JSON document (exit %s): %s' % (' '.join(argv[:2]), p.returncode, (se or so).strip()[-800:] or '-')

    @staticmethod
    def _kill(p):
        try: os.killpg(p.pid, 15)
        except OSError:
            try: p.kill()
            except OSError: pass

    def call(self, name, args, job=None):
        """One tool call -> the `result` object of tools/call."""
        tmps = []
        def tmp():
            d = tempfile.mkdtemp(prefix='recoder-mcp-'); tmps.append(d); return d
        try:
            args = _check(name, dict(args or {})); text = args.pop('include_text', True)
            argv = argv_for(name, args, tmp)
            with self.runlock:
                if job is not None and job.get('cancelled'): return self._err('cancelled')
                doc, err = self.run_cli(argv, job)
        except ToolError as e: return self._err(str(e))
        finally:
            for d in tmps: shutil.rmtree(d, ignore_errors=True)
        if doc is None: return self._err(err)
        if not text and isinstance(doc.get('result'), dict): doc['result'].pop('text', None)
        res = dict(content=[dict(type='text', text=json.dumps(doc, ensure_ascii=False))], isError=False)
        if self.protocol >= STRUCTURED_FROM: res['structuredContent'] = doc
        return res

    @staticmethod
    def _err(text): return dict(content=[dict(type='text', text=text)], isError=True)

    # ---------------------------------------------------------------- JSON-RPC
    def send(self, msg):
        with self.wlock:
            self.out.write((json.dumps(msg, ensure_ascii=False) + '\n').encode('utf-8')); self.out.flush()

    def handle(self, m):
        """One incoming message -> a response dict, or None (notification, or a tool call answered later by its worker thread)."""
        if not isinstance(m, dict) or m.get('jsonrpc') != '2.0': return dict(jsonrpc='2.0', id=None, error=dict(code=-32600, message='invalid request'))
        mid = m.get('id'); meth = m.get('method'); p = m.get('params') or {}
        if meth is None: return None                                    # a response to a request of ours - we send none
        ok = lambda r: dict(jsonrpc='2.0', id=mid, result=r)
        bad = lambda code, msg: dict(jsonrpc='2.0', id=mid, error=dict(code=code, message=msg))
        if 'id' not in m:                                               # notification
            if meth == 'notifications/cancelled': self.cancel(p.get('requestId'))
            return None
        if meth == 'initialize':
            want = p.get('protocolVersion'); self.protocol = want if want in PROTOCOLS else PROTOCOLS[0]
            from .. import __version__
            return ok(dict(protocolVersion=self.protocol, capabilities=dict(tools=dict(listChanged=False)),
                           serverInfo=dict(name=NAME, title='ReCoder', version=__version__), instructions=INSTRUCTIONS))
        if meth == 'ping': return ok({})
        if meth == 'tools/list': return ok(dict(tools=TOOLS))
        if meth == 'tools/call':
            name = p.get('name')
            if name not in BYNAME: return bad(-32602, 'unknown tool: %s' % name)
            job = dict(name=name, cancelled=False, proc=None)
            with self.jlock: self.jobs[mid] = job
            def work():
                try: r = ok(self.call(name, p.get('arguments'), job))
                except Exception as e: r = bad(-32603, 'internal error: %r' % (e,))
                with self.jlock: self.jobs.pop(mid, None)
                if not job['cancelled']: self.send(r)                   # a cancelled request gets no response
            t = threading.Thread(target=work, daemon=True); self.threads.append(t); t.start()
            return None
        if meth in ('resources/list', 'prompts/list'): return ok({meth.split('/')[0]: []})
        return bad(-32601, 'method not found: %s' % meth)

    def cancel(self, rid):
        with self.jlock: job = self.jobs.get(rid)
        if job is None or job['name'] in UNINTERRUPTIBLE: return
        job['cancelled'] = True
        if job.get('proc') is not None: self._kill(job['proc'])

    def serve(self, rin=None, wout=None):
        rin = rin or sys.stdin.buffer; self.out = wout or sys.stdout.buffer
        for line in iter(rin.readline, b''):
            line = line.strip()
            if not line: continue
            try: m = json.loads(line.decode('utf-8'))
            except ValueError:
                self.send(dict(jsonrpc='2.0', id=None, error=dict(code=-32700, message='parse error'))); continue
            if isinstance(m, list):                                     # JSON-RPC batch (protocol 2025-03-26)
                rs = [r for r in (self.handle(x) for x in m) if r is not None]
                if rs: self.send(rs)
                continue
            r = self.handle(m)
            if r is not None: self.send(r)
        for t in self.threads: t.join()                                 # input closed: let running calls finish (their answers are still written)

def serve(config=None, cwd=None, timeout=3600):
    Server(config=config, cwd=cwd, timeout=timeout).serve()

def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog='recoder mcp', description='MCP server over stdio (see `recoder mcp --tools` for the tool list)')
    ap.add_argument('--config', help='project configuration (default: RECODER_CONFIG, or recoder.toml found from the current directory upwards)')
    ap.add_argument('--timeout', type=int, default=3600, help='seconds one tool call may run (default 3600)')
    ap.add_argument('--tools', action='store_true', help='print the tool definitions as JSON and exit')
    a = ap.parse_args(argv)
    if a.tools: print(json.dumps(TOOLS, indent=1, ensure_ascii=False)); return
    serve(config=a.config, timeout=a.timeout)
