"""Compiler installed on the host. Compiles in the work directory with relative paths."""
import subprocess
from .base import Toolchain

class LocalGcc(Toolchain):
    kind = 'local'
    def run(self, T, w, cmd):
        return subprocess.run(['sh', '-c', cmd], cwd=w, capture_output=True, text=True, errors='replace', stdin=subprocess.DEVNULL)
