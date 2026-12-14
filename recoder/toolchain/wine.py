"""Two plug-ins that run a Windows-hosted cross compiler under Wine.

WineDocker  runs `wine <exe> <args...>` in a Docker image that contains Wine. The work directory is mounted at the container's
            mount path and compiled there with relative paths. exe is a Windows path template with a {tool} placeholder
            (e.g. 'c:\\tc\\bin\\arm-linux-gnueabihf-{tool}.exe').
WineScript  calls an existing wrapper script as is: `<script> <tool> <args...>`, current directory = work directory.
The containers are named (containers.py): WineDocker names its own, a container the wrapper script of WineScript starts is named by the shim on PATH."""
import os, shlex, subprocess
from .base import Toolchain
from . import containers

class _Flat(Toolchain):
    """All paths are relative to the work directory; the options are the single `flags` line of the target."""
    def flags(self, T, cu, extra=''):
        f = T['cus'][cu]
        c = '%s %s' % (self.cxx if self.is_cxx(f) else self.cc, T.get('flags', self.cxx_flags if self.is_cxx(f) else self.c_flags))
        return c + ((' ' + extra) if extra else '')

class WineDocker(_Flat):
    kind = 'wine'
    def __init__(self, name, image, exe, cc='gcc', cxx='g++', mount='/work', volumes=(), env=None, **kw):
        kw['caps'] = dict(dict(expect_prob=False), **(kw.get('caps') or {}))
        Toolchain.__init__(self, name, cc, cxx, **kw)
        self.image, self.exe, self.mount, self.volumes, self.env = image, exe, mount, list(volumes), dict(env or {})
    def argv(self, T, w, cmd):
        a = shlex.split(cmd); tool, rest = a[0], a[1:]
        d = ['docker', 'run', '--rm', '--user', '%d:%d' % (os.getuid(), os.getgid())]
        for k, v in self.env.items(): d += ['-e', '%s=%s' % (k, v)]
        for v in self.volumes: d += ['-v', v]
        return d + ['-v', '%s:%s' % (w, self.mount), '-w', self.mount, self.image, 'wine', self.exe.replace('{tool}', tool)] + rest
    def run(self, T, w, cmd):
        if containers.keep_dir():                                      # a command that compiles many times: the container of this process and work directory stays, and a wine server in it (docker exec)
            a = shlex.split(cmd); user = '%d:%d' % (os.getuid(), os.getgid()); env = ['%s=%s' % kv for kv in self.env.items()]; opts = ['--user', user]
            for e in env: opts += ['-e', e]
            for v in self.volumes: opts += ['-v', v]
            return containers.run_kept(opts + ['-v', '%s:%s' % (w, self.mount), '-w', self.mount], self.image, ['wine', self.exe.replace('{tool}', a[0])] + a[1:], user=user, workdir=self.mount, env=env, wine=True,
                                       cwd=w, capture_output=True, text=True, errors='replace', stdin=subprocess.DEVNULL)
        return containers.run(self.argv(T, w, cmd), cwd=w, capture_output=True, text=True, errors='replace', stdin=subprocess.DEVNULL)      # (a named container - containers.py)
    def describe(self):
        d = Toolchain.describe(self); d['image'] = self.image; d['exe'] = self.exe; return d

class WineScript(_Flat):
    kind = 'wine'
    def __init__(self, name, script, cc='gcc', cxx='g++', env=None, **kw):
        kw['caps'] = dict(dict(expect_prob=False), **(kw.get('caps') or {}))
        Toolchain.__init__(self, name, cc, cxx, **kw); self.script = script; self.env = env or {}
    def run(self, T, w, cmd):
        env = containers.child_env(); env.update(self.env)             # (a `docker run` of the wrapper script gets a name through the shim on PATH - containers.py)
        return subprocess.run([self.script] + shlex.split(cmd), cwd=w, env=env, capture_output=True, text=True, errors='replace', stdin=subprocess.DEVNULL)
    def describe(self):
        d = Toolchain.describe(self); d['script'] = self.script; return d
