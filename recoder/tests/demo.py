"""Shared helpers of the public tests: the fixtures (tests/fixtures/demo), the example project (examples/demo of a checkout), scratch
copies of it, and running the command line / the MCP server on such a copy in child processes (so the tests do not depend on the
configuration the selftest itself runs under).

Toolchain: the tests that compile need a Docker image with the compiler of the example (arm-linux-gnueabi-gcc-4.9, package revision
4.9.3-13ubuntu2). image() looks, in this order, at the environment variable RECODER_VAR_IMAGE, the image named in the example
configuration, and the Docker images of the configuration the selftest runs under; the first one whose compiler prints the banner
recorded in the original is used. Without one those tests are reported as skipped."""
import os, sys, json, shutil, tempfile, subprocess, tomllib

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))                  # the checkout (or site-packages)
FIX = HERE + '/fixtures/demo'
EXAMPLE = ROOT + '/examples/demo'
BANNER = '(Ubuntu/Linaro 4.9.3-13ubuntu2) 4.9.3'               # .comment of fixtures/demo/demo.elf
ENV_DROP = ('RECODER_CONFIG', 'RECODER_DB', 'RECODER_SCRATCH', 'RECODER_SEARCH', 'RECODER_STATUS', 'RECODER_STAGE', 'RECODER_AUDIT', 'RECODER_BACKUPS', 'RECODER_TESTTMP', 'RECODER_NO_EVIDENCE')

def fix(name): return FIX + '/' + name
def have_fixtures(): return os.path.isfile(fix('demo.elf'))
def example_dir(): return EXAMPLE if os.path.isfile(EXAMPLE + '/recoder.toml') else None

def _cfg():
    try:
        from .. import config
        return config.get(required=False)
    except BaseException: return None

_IMG = []
def image():
    """Docker image that holds the compiler of the example, or None (see the module text)."""
    if _IMG: return _IMG[0]
    cands = []
    if os.environ.get('RECODER_VAR_IMAGE'): cands.append(os.environ['RECODER_VAR_IMAGE'])
    if example_dir():
        with open(EXAMPLE + '/recoder.toml', 'rb') as f: cands.append(tomllib.load(f).get('vars', {}).get('IMAGE'))
    c = _cfg()
    if c is not None:
        cands += [d.get('image') for d in c.toolchains.values() if d.get('kind') == 'docker'] + [T.get('image') for T in c.targets.values()]
    found = None
    if shutil.which('docker'):
        for im in dict.fromkeys(x for x in cands if x):
            try:                                         # local images only: a name that is not there must never be fetched from a registry
                if subprocess.run(['docker', 'image', 'inspect', im], capture_output=True, timeout=60, stdin=subprocess.DEVNULL).returncode: continue
                from ..toolchain import containers
                r = containers.run(['docker', 'run', '--rm', '--pull=never', im, 'arm-linux-gnueabi-gcc-4.9', '--version'], capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
            except (OSError, subprocess.TimeoutExpired): continue
            if r.returncode == 0 and BANNER in r.stdout: found = im; break
    _IMG.append(found); return found

def why_no_toolchain():
    if not example_dir(): return 'the example project (examples/demo) is not part of this installation - run from a checkout'
    if not shutil.which('docker'): return 'docker is not installed'
    if not shutil.which('patch'): return 'the patch program is not installed'
    if image() is None: return 'no Docker image with arm-linux-gnueabi-gcc-4.9 %s (build examples/demo/Dockerfile, or set RECODER_VAR_IMAGE)' % BANNER
    return None

def child_env(proj=None):
    """Environment of a child process that works on a scratch copy `proj` of the example (None: no project)."""
    e = {k: v for k, v in os.environ.items() if k not in ENV_DROP}
    pp = [x for x in e.get('PYTHONPATH', '').split(os.pathsep) if x]
    if ROOT not in pp: e['PYTHONPATH'] = os.pathsep.join([ROOT] + pp)
    if not proj: e['RECODER_CONFIG'] = '-'                  # no project, wherever the process is started
    if proj:
        e['RECODER_CONFIG'] = proj + '/recoder.toml'
        if image(): e['RECODER_VAR_IMAGE'] = image()
        c = _cfg()
        if not e.get('RECODER_VAR_LD') and c is not None and shutil.which(c.ld): e['RECODER_VAR_LD'] = c.ld
    return e

def tmp_root():
    c = _cfg(); d = c.tests_tmp if c is not None else tempfile.gettempdir()
    os.makedirs(d, exist_ok=True); return d

def project(tag='demo', init=True):
    """A fresh scratch copy of the example project -> its directory (the caller removes it: drop())."""
    d = tempfile.mkdtemp(prefix='recoder_%s_' % tag, dir=tmp_root()); p = d + '/demo'
    shutil.copytree(EXAMPLE, p, ignore=shutil.ignore_patterns('.recoder', '_build', '_rcbuild', 'lib'))
    if init: cli(p, 'init')
    return p

def drop(proj):
    if proj and not os.environ.get('RECODER_KEEP'): shutil.rmtree(os.path.dirname(proj), ignore_errors=True)

def cli(proj, *args, timeout=900):
    """Run `recoder <args> --json` on the scratch project (cwd = the project; None = no project, cwd = a temporary directory) -> the JSON document."""
    r = subprocess.run([sys.executable, '-m', 'recoder'] + list(args) + ['--json'], cwd=proj or tmp_root(), env=child_env(proj), capture_output=True, text=True, errors='replace',
                       timeout=timeout, stdin=subprocess.DEVNULL)
    for l in reversed(r.stdout.splitlines()):
        if l.startswith('{'): return json.loads(l)
    raise AssertionError('recoder %s: no JSON document (exit %s): %s' % (' '.join(args), r.returncode, (r.stderr or r.stdout)[-600:]))

def spawn(proj, *args):
    """Start `recoder <args> --json` on the scratch project without waiting (for commands that run side by side) -> the process; finish() collects it."""
    return subprocess.Popen([sys.executable, '-m', 'recoder'] + list(args) + ['--json'], cwd=proj or tmp_root(), env=child_env(proj), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, errors='replace', stdin=subprocess.DEVNULL)

def finish(p, timeout=900):
    """Wait for a spawn()ed command -> (exit code, its JSON document | None, standard error + any non-JSON output)."""
    try: o, e = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        p.kill(); o, e = p.communicate(); e += '\n(timeout)'
    doc = None
    for l in reversed(o.splitlines()):
        if l.startswith('{'):
            try: doc = json.loads(l); break
            except ValueError: pass
    return p.returncode, doc, e + ('' if doc is not None else o)

def side_by_side(proj, cmds, timeout=900):
    """Run several commands at once on the scratch project -> [(args, exit code, JSON document | None, error text)] in the order given."""
    ps = [(c, spawn(proj, *c)) for c in cmds]
    return [(c,) + finish(p, timeout) for c, p in ps]

def src_state(proj):
    """{file name: text} of the editable sources of the scratch project."""
    d = proj + '/src/demo/src'; return {f: open(d + '/' + f).read() for f in sorted(os.listdir(d))}

def edit_patch(proj, edits, f='codec.c.src'):
    """Unified diff (file names as in the source directory) that applies the (old, new) text replacements to file f of the project."""
    import difflib
    a = src_state(proj)[f]; b = a
    for old, new in edits:
        assert old in b, 'edit_patch: %r not in %s' % (old[:40], f)
        b = b.replace(old, new, 1)
    return ''.join(difflib.unified_diff(a.splitlines(True), b.splitlines(True), f, f))

class Mcp:
    """A `recoder mcp` child process spoken to over its standard input / output (one JSON-RPC message per line)."""
    def __init__(self, proj=None, extra=()):
        self.p = subprocess.Popen([sys.executable, '-m', 'recoder', 'mcp'] + list(extra), cwd=proj or tmp_root(), env=child_env(proj), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True, bufsize=1)
        self.n = 0; self.seen = []
    def send(self, method, params=None, notify=False):
        m = dict(jsonrpc='2.0', method=method)
        if params is not None: m['params'] = params
        if not notify: self.n += 1; m['id'] = self.n
        self.p.stdin.write(json.dumps(m) + '\n'); self.p.stdin.flush()
        return None if notify else self.n
    def recv(self, want=None):
        """The next message (or the one answering request id `want`; others read on the way are kept in self.seen)."""
        while True:
            l = self.p.stdout.readline()
            if not l: raise AssertionError('the MCP server closed its output: %s' % self.p.stderr.read()[-500:])
            m = json.loads(l)
            if want is None or m.get('id') == want: return m
            self.seen.append(m)
    def request(self, method, params=None):
        return self.recv(self.send(method, params))
    def init(self, version='2025-06-18'):
        r = self.request('initialize', dict(protocolVersion=version, capabilities={}, clientInfo=dict(name='recoder-selftest', version='0')))
        self.send('notifications/initialized', notify=True); return r
    def tool(self, name, **args):
        """tools/call -> (the JSON document of the command | None, the raw result object)."""
        r = self.request('tools/call', dict(name=name, arguments=args))
        res = r.get('result')
        if res is None or res.get('isError'): return None, r
        return json.loads(res['content'][0]['text']), res
    def close(self):
        try: self.p.stdin.close(); self.p.wait(timeout=60)
        except Exception: self.p.kill()
        for s in (self.p.stdout, self.p.stderr):
            try: s.close()
            except Exception: pass
        return self.p.returncode

def run_tests(tests, verbose, out, need_toolchain=(), toolchain=True):
    """Run test functions in order -> (passed, failed). Those listed in need_toolchain are skipped (and named) when the toolchain of the
    example is unavailable or toolchain=False."""
    need = set(need_toolchain)
    why = ('switched off with --no-toolchain' if not toolchain else why_no_toolchain()) if need else None
    ok = bad = 0; skipped = []
    for f in tests:
        n = f.__name__; doc = (f.__doc__ or '').strip().split('\n')[0]
        if f in need and why: skipped.append(n); continue
        try: f(); ok += 1
        except Exception as e:
            bad += 1; out('  FAIL %-28s %s\n         %s' % (n, doc[:120], (repr(e) if not isinstance(e, AssertionError) else 'assert ' + str(e))[:600]))
            if verbose:
                import traceback; out(traceback.format_exc())
            continue
        if verbose: out('  ok   %-28s %s' % (n, doc))
    if skipped: out('  --   %d test(s) that compile were skipped (%s): %s' % (len(skipped), why, ' '.join(skipped)))
    return ok, bad
