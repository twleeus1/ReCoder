"""gcc inside a Docker image. The work directory is mounted at the original absolute path (T['mount']) and compiled there, so the paths in the debug information are reproduced.
The container of each compile is named (containers.py: <prefix><session>_<pid>_<n>) and removed by that name when it could not be started."""
import os, subprocess
from .base import Toolchain
from . import containers

class DockerGcc(Toolchain):
    kind = 'docker'
    def __init__(self, name, image, cc, cxx, **kw):
        Toolchain.__init__(self, name, cc, cxx, **kw); self.image = image
    def src_path(self, T, cu): return '%s/%s' % (T['mount'], T['cus'][cu])
    def out_path(self, T, cu): return '%s/out/%s.o' % (T['mount'], cu)
    def argv(self, T, w, cmd):
        U = T['mount']
        return (['docker', 'run', '--rm', '-u', '%d:%d' % (os.getuid(), os.getgid()), '-v', w + ':' + U] + list(T.get('vols', [])) +
                ['-w', U, T.get('image', self.image), 'sh', '-c', cmd])
    def run(self, T, w, cmd):
        if containers.keep_dir():                                      # a command that compiles many times: the container of this process and work directory stays (docker exec)
            U = T['mount']; user = '%d:%d' % (os.getuid(), os.getgid())
            return containers.run_kept(['-u', user, '-v', w + ':' + U] + list(T.get('vols', [])) + ['-w', U], T.get('image', self.image), ['sh', '-c', cmd], user=user, workdir=U,
                                       capture_output=True, text=True, errors='replace', stdin=subprocess.DEVNULL)
        return containers.run(self.argv(T, w, cmd), capture_output=True, text=True, errors='replace')
    def describe(self):
        d = Toolchain.describe(self); d['image'] = self.image; return d
