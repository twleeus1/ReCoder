"""Names for the Docker containers that are started below a recoder command, so that none is left behind without a name.

`docker run --rm` removes a container when it ends - not when it could not be started (a mount that fails, a name that is taken, the
daemon cut off): what is left then has a random name and nothing tells whose it is. So every container gets a name

    <prefix><session>_<pid>[_<n>]        e.g.  recoder_s48213t9f3a1_48377_2

  prefix    the environment variable RECODER_CONTAINER_PREFIX (default `recoder_`): give each job its own, e.g. `r41_unitname_`
  session   one per top-level recoder process (`s<its pid>t<start time>`), handed to everything it starts through
            RECODER_CONTAINER_SESSION - child processes, build scripts and worker processes use the session of their parent
  pid, n    the process that starts the container and its count there (n is left out by the shim below)

and is removed by that name: at once when its start fails or the wait for it is interrupted (run), and for everything of the session
when the process that owns the session ends - normally, by an error, by Ctrl-C or by SIGTERM (ensure; nothing can be done about
SIGKILL: `recoder containers rm` removes what such a process left, by prefix).

Containers that a build script starts itself (`docker run` in a build.sh, a wrapper script of a toolchain) are named through a
shim: ensure() writes a small `docker` script into a private directory and puts that directory first on PATH for everything this
process starts. The shim hands every call on to the real docker program (RECODER_DOCKER); to `docker run` / `docker create` without
a --name it adds one. A call that names its container itself is passed on as it is.

Nothing here talks to a registry, and nothing is removed that this scheme did not name: listing and removing go by the full
form of the name (the prefix, then `s<digits>t<hex>_<digits>`), never by the prefix alone."""
import os, re, sys, time, stat, atexit, shutil, signal, tempfile, threading, subprocess

ENV_PREFIX, ENV_SESSION, ENV_DOCKER, ENV_MARK = 'RECODER_CONTAINER_PREFIX', 'RECODER_CONTAINER_SESSION', 'RECODER_DOCKER', 'RECODER_CONTAINER_MARK'
DEFAULT_PREFIX = 'recoder_'
_PREFIX_OK = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]{2,47}$')
_SESSION = re.compile(r'^s(\d+)t[0-9a-f]+$')
_TAIL = r's\d+t[0-9a-f]+_\d+(?:_\d+)?'

SHIM = r'''#!/bin/sh
# Written by recoder (toolchain/containers.py) - rewritten whenever it differs. Gives a container that is started without a name the
# name <prefix><session>_<pid>, so that what a failed start or an interrupted run leaves behind is found and removed by its name.
real=${RECODER_DOCKER:-}
if [ -z "$real" ] || [ ! -x "$real" ]; then echo "recoder docker shim: RECODER_DOCKER does not name the docker program" >&2; exit 127; fi
case "$1" in run|create) ;; *) exec "$real" "$@" ;; esac
for a in "$@"; do case "$a" in --name|--name=*) exec "$real" "$@" ;; esac; done
sub=$1; shift
if [ -n "${RECODER_CONTAINER_MARK:-}" ]; then : > "$RECODER_CONTAINER_MARK" 2>/dev/null; fi
exec "$real" "$sub" --name "${RECODER_CONTAINER_PREFIX:-recoder_}${RECODER_CONTAINER_SESSION:-s0t0}_$$" "$@"
'''

class PrefixError(ValueError): pass

def check_prefix(p):
    """A prefix is 3 to 48 characters a container name may hold ([A-Za-z0-9_.-], not starting with a sign) -> p, or PrefixError."""
    if not isinstance(p, str) or not _PREFIX_OK.match(p):
        raise PrefixError('container prefix %r: 3 to 48 characters of [A-Za-z0-9_.-] that start with a letter or a digit (%s)' % (p, ENV_PREFIX))
    return p

def prefix():
    return check_prefix(os.environ.get(ENV_PREFIX) or DEFAULT_PREFIX)

def name_re(pfx=None, session=None):
    """Pattern of the names this scheme gives with a prefix (of one session, or of any)."""
    return re.compile('^' + re.escape(prefix() if pfx is None else pfx) + (re.escape(session) + r'_\d+(?:_\d+)?' if session else _TAIL) + '$')

def _shim_dir():
    """The private directory of the shim and of the session marks: below the per-user runtime directory when there is one
    (XDG_RUNTIME_DIR), else below the temporary directory. It is used only when it belongs to this user and nobody else can write
    to it (_private) - a `docker` put first on PATH must not be a file somebody else can replace."""
    base = os.environ.get('XDG_RUNTIME_DIR')
    if not (base and os.path.isdir(base) and os.access(base, os.W_OK)): base = tempfile.gettempdir()
    return os.path.join(base, 'recoder-shim-%d' % os.getuid())

def _private(d):
    """Make directory d (mode 0700) -> d; OSError when it is a link, belongs to somebody else or is writable by others."""
    os.makedirs(d, mode=0o700, exist_ok=True); st = os.lstat(d)
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or (st.st_mode & 0o022): raise OSError('%s is not a private directory of this user' % d)
    return d

def real_docker():
    """The docker program itself (never the shim), or None."""
    d = os.environ.get(ENV_DOCKER); sd = os.path.realpath(_shim_dir())
    if d and os.access(d, os.X_OK) and os.path.dirname(os.path.realpath(d)) != sd: return d
    path = os.pathsep.join(x for x in os.environ.get('PATH', os.defpath).split(os.pathsep) if x and os.path.realpath(x) != sd)
    return shutil.which('docker', path=path)

def _write_shim():
    d = _private(_shim_dir()); p = d + '/docker'
    try:
        with open(p) as f: same = f.read() == SHIM
    except OSError: same = False
    if not same or not os.access(p, os.X_OK):
        tmp = '%s.%d' % (p, os.getpid())
        with open(tmp, 'w') as f: f.write(SHIM)
        os.chmod(tmp, 0o755); os.replace(tmp, p)
    return d

_state = dict(done=False, n=0, lock=threading.Lock())

def owner_pid(session=None):
    m = _SESSION.match(session if session is not None else os.environ.get(ENV_SESSION, ''))
    return int(m.group(1)) if m else None

def ensure(signals=True):
    """Set up the naming for this process and everything it starts (idempotent): the prefix is checked, a session is made when the
    environment carries none (this process then owns it and removes what is left of it when it ends), and - when docker is there -
    the shim is put first on PATH. signals: also handle SIGTERM, so that the removal runs before the process ends by the signal
    (main thread, and only when nothing else handles the signal)."""
    if _state['done']: return
    _state['done'] = True
    check_prefix(os.environ.get(ENV_PREFIX) or DEFAULT_PREFIX)
    own = False
    if not _SESSION.match(os.environ.get(ENV_SESSION, '')):
        os.environ[ENV_SESSION] = 's%dt%x' % (os.getpid(), int(time.time() * 1000) & 0xfffffff); own = True
        m = _mark_path(os.environ[ENV_SESSION])
        if m: os.environ[ENV_MARK] = m
        else: os.environ.pop(ENV_MARK, None)             # (no private directory: the owner asks docker when it ends, whether or not anything was started)
    real = real_docker()
    if real:
        os.environ[ENV_DOCKER] = real
        try:
            d = _write_shim(); parts = os.environ.get('PATH', os.defpath).split(os.pathsep)
            if not parts or os.path.realpath(parts[0]) != os.path.realpath(d): os.environ['PATH'] = os.pathsep.join([d] + [x for x in parts if x and os.path.realpath(x) != os.path.realpath(d)])
        except OSError: pass                              # (no shim: the containers recoder starts itself are named all the same)
    if own:
        atexit.register(_at_exit, os.getpid())
        if signals and threading.current_thread() is threading.main_thread():
            try:
                if signal.getsignal(signal.SIGTERM) == signal.SIG_DFL: signal.signal(signal.SIGTERM, _on_term)
            except (ValueError, OSError): pass

def _mark_path(session):
    """File whose existence says 'a container was started in this session' (inside the private directory), or None."""
    try: return os.path.join(_private(_shim_dir()), 'ct-' + session)
    except OSError: return None

def _on_term(signum, frame):
    """SIGTERM: the process that owns the session stops its worker processes and removes the containers of the session, then the
    signal takes its usual course (the process ends by it, at once - it does not wait for work that is queued)."""
    if owner_pid() == os.getpid():
        try:
            import multiprocessing
            for p in multiprocessing.active_children(): p.terminate()
        except Exception: pass
        try: sweep()
        except Exception: pass
    _sweep_subs()
    try: signal.signal(signum, signal.SIG_DFL)
    except (ValueError, OSError): os._exit(128 + signum)
    os.kill(os.getpid(), signum)

def _at_exit(pid):
    if os.getpid() != pid: return                         # (a forked child that ends through the interpreter: the session is its parent's)
    try: sweep()
    except Exception: pass
    _sweep_subs()

def _sweep_subs():
    """Remove what is left of the sessions this process made for commands it runs (sub_session: `recoder containers run`)."""
    for s in list(_state.get('subs', ())):
        if owner_pid(s) != os.getpid(): continue
        try: sweep(session=s)
        except Exception: pass

def session():
    ensure(); return os.environ[ENV_SESSION]

def new_name():
    """A name for one more container of this process."""
    ensure()
    with _state['lock']: _state['n'] += 1; n = _state['n']
    return '%s%s_%d_%d' % (prefix(), os.environ[ENV_SESSION], os.getpid(), n)

def _mark():
    m = os.environ.get(ENV_MARK)
    if m:
        try: open(m, 'w').close()
        except OSError: pass

def named(argv, name=None):
    """A `docker run ...` argument list with `--name <name>` behind `run` (unchanged when it names its container) -> (list, name)."""
    a = list(argv); i = next((k for k, x in enumerate(a) if x in ('run', 'create')), None)
    if i is None: return a, None
    for k, x in enumerate(a[i + 1:], i + 1):
        if x == '--name' and k + 1 < len(a): return a, a[k + 1]
        if x.startswith('--name='): return a, x[7:]
    name = name or new_name()
    return a[:i + 1] + ['--name', name] + a[i + 1:], name

def remove(names):
    """Remove containers by name (running or not). Names nothing is known under are skipped by docker. -> True when docker was called."""
    names = [n for n in names if n]
    real = real_docker()
    if not names or not real: return False
    try: subprocess.run([real, 'rm', '-f'] + names, capture_output=True, stdin=subprocess.DEVNULL, timeout=120)
    except (OSError, subprocess.TimeoutExpired): return False
    return True

def run(argv, **kw):
    """subprocess.run of a `docker run ...` command, with a name: the container is removed by it when docker could not start it (exit
    code 125 and above: `--rm` does not cover that) and when the wait ends by an exception (a timeout, an interrupt)."""
    a, name = named(argv); _mark()
    try: r = subprocess.run(a, **kw)
    except BaseException:
        remove([name]); raise
    if r.returncode >= 125 or r.returncode < 0: remove([name])
    return r

# ---------------------------------------------------------------- a container that stays: many commands, one start
KEEP_ENV = 'RECODER_KEEP_CONTAINERS'       # a directory: set by a command that compiles many times; a container that stays is noted there by its name
KEEP_IDLE = 60                             # seconds: a container that stays ends by itself when nothing was run in it for one to two of these
_STAY = 'wineserver -p 2>/dev/null; while :; do sleep %d; [ -e /tmp/.recoder-used ] || exit 0; rm -f /tmp/.recoder-used; done'
_kept = {}                                 # (process, options, image) -> name

def keep_dir():
    """The directory of KEEP_ENV when containers are to stay (and docker is there), else None."""
    d = os.environ.get(KEEP_ENV)
    return d if d and os.path.isdir(d) and real_docker() else None

def _start_kept(opts, image, wine):
    a, name = named([real_docker(), 'run', '-d', '--rm'] + list(opts) + [image, 'sh', '-c', (_STAY if wine else _STAY.split('; ', 1)[1]) % KEEP_IDLE]); _mark()
    try: r = subprocess.run(a, capture_output=True, text=True, errors='replace', stdin=subprocess.DEVNULL, timeout=120)
    except BaseException:
        remove([name]); raise
    if r.returncode: remove([name]); return None, r
    d = keep_dir()
    if d:
        try:
            with open(os.path.join(d, '%d.%s' % (os.getpid(), name)), 'w') as f: f.write(name)
        except OSError: pass
    return name, r

def run_kept(opts, image, argv, user=None, workdir=None, env=(), wine=False, **kw):
    """Run a command in a container of this process that stays (started on first use with `docker run -d --rm <opts> <image>`,
    named like every other container): `docker exec` instead of `docker run` - no container is made per command (a start
    costs a quarter of a second alone and three times that when a dozen are started at once; an exec costs a twentieth).
    opts = the options of the run (mounts, user, working directory, environment); the exec gets user / workdir / env again.
    The container ends by itself when it stays unused (KEEP_IDLE), is removed with the session like any other, and by name
    by remove_kept(). wine: a wine server is left running in it. -> what subprocess.run gives (kw as there)."""
    key = (os.getpid(), tuple(opts), image); real = real_docker(); r = None
    for attempt in (0, 1):
        name = _kept.get(key)
        if name is None:
            name, r0 = _start_kept(opts, image, wine)
            if name is None: return r0
            _kept[key] = name
        a = [real, 'exec'] + (['-u', user] if user else []) + (['-w', workdir] if workdir else [])
        for e in env: a += ['-e', e]
        a += [name, 'sh', '-c', ': > /tmp/.recoder-used; exec "$@"', 'sh'] + list(argv)
        r = subprocess.run(a, **kw)
        err = r.stderr if isinstance(r.stderr, str) else (r.stderr or b'').decode('latin-1', 'replace')
        if attempt == 0 and r.returncode in (1, 125, 126, 137) and ('is not running' in err or 'No such container' in err): _kept.pop(key, None); continue      # it ended in the meantime: once more with a new one
        return r
    return r

def remove_kept(d):
    """Remove the containers that were noted in directory d (and the notes). -> names"""
    names = []
    try: fs = os.listdir(d)
    except OSError: return names
    for f in fs:
        try:
            with open(os.path.join(d, f)) as h: names.append(h.read().strip())
            os.unlink(os.path.join(d, f))
        except OSError: pass
    names = [n for n in names if name_re().match(n)]
    remove(names)
    return names

def listing(pfx=None, session=None):
    """Containers this scheme named with a prefix -> [dict(name, state, status, image, session, owner (pid), alive (is the owner still
    running), mounts)], or None when docker is not there / does not answer."""
    real = real_docker()
    if not real: return None
    pfx = check_prefix(prefix() if pfx is None else pfx); rx = name_re(pfx, session)
    try: r = subprocess.run([real, 'ps', '-a', '--no-trunc', '--filter', 'name=^' + re.escape(pfx), '--format', '{{.Names}}\t{{.State}}\t{{.Status}}\t{{.Image}}\t{{.Mounts}}'],
                            capture_output=True, text=True, errors='replace', stdin=subprocess.DEVNULL, timeout=120)
    except (OSError, subprocess.TimeoutExpired): return None
    if r.returncode: return None
    out = []
    for l in r.stdout.splitlines():
        f = (l.split('\t') + [''] * 5)[:5]
        if not rx.match(f[0]): continue
        s = f[0][len(pfx):].split('_')[0]; pid = owner_pid(s)
        out.append(dict(name=f[0], state=f[1], status=f[2], image=f[3], mounts=f[4], session=s, owner=pid, alive=_alive(pid)))
    return out

def _alive(pid):
    if not pid: return False
    try: os.kill(pid, 0)
    except ProcessLookupError: return False
    except OSError: return True
    return True

def sweep(session=None, force=False):
    """Remove what is left of a session (default: the one of this process - when a container was started in it at all). -> names removed"""
    s = session or os.environ.get(ENV_SESSION)
    if not s: return []
    m = os.environ.get(ENV_MARK) if session is None else None
    if m is not None and not force and not os.path.exists(m): return []
    L = listing(session=s) or []; names = [x['name'] for x in L]
    remove(names)
    if session and session in _state.get('subs', ()): _state['subs'].remove(session)
    for f in ([m] if m else []) + ([x for x in [_mark_path(s)] if x] if session else []):
        try: os.unlink(f)
        except OSError: pass
    return names

def clean_marks():
    """Remove the session marks of recoder processes that are gone (a process that was killed leaves its mark behind). -> number removed"""
    try: d = _private(_shim_dir())
    except OSError: return 0
    n = 0
    for f in os.listdir(d):
        if f.startswith('ct-') and _SESSION.match(f[3:]) and not _alive(owner_pid(f[3:])):
            try: os.unlink(os.path.join(d, f)); n += 1
            except OSError: pass
    return n

def sub_session(env=None):
    """Environment for a command that gets a session of its own (owned by this process, so that what the command leaves behind can
    be removed without touching the containers of this process's own session) -> (environment, session)."""
    e = child_env(env); s = e.get(ENV_SESSION)
    while s == e.get(ENV_SESSION) or s == os.environ.get(ENV_SESSION):
        with _state['lock']: _state['n'] += 1; n = _state['n']
        s = 's%dt%x' % (os.getpid(), ((int(time.time() * 1000) & 0xfffffff) << 8) | (n & 0xff))
    _state.setdefault('subs', []).append(s)             # (removed with this process when it ends before the command does - _sweep_subs)
    e[ENV_SESSION] = s; m = _mark_path(s)
    if m: e[ENV_MARK] = m
    else: e.pop(ENV_MARK, None)
    return e, s

def child_env(env=None):
    """Environment for a child process (ensure() and a copy of this process's environment over env's own entries of the naming)."""
    ensure(); e = dict(os.environ if env is None else env)
    for k in (ENV_PREFIX, ENV_SESSION, ENV_DOCKER, ENV_MARK, 'PATH'):
        if k in os.environ and (env is None or k != ENV_PREFIX or k not in env): e[k] = os.environ[k]
    return e
