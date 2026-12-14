"""Toolchain plug-ins - one interface for local / Docker / Wine compilers.

Nothing project specific lives here (image names, compilers and options come from [toolchain.<name>] in recoder.toml).
Keys read from the target dict (T): mount (absolute path inside the container), cus{CU: relative path}, inc, cxxinc, cxxpost, datecu, date, vols, image, flags.

  tc = toolchain.get(name)
  tc.compile(T, w, cu, extra='')  -> (w/out/<cu>.o | None, error text | None)      work directory w = copy of the target root
  tc.caps                         -> dict(expect_prob = --param builtin-expect-probability is supported, dumps = table of dump option names,
                                          expect_patch = [host paths of the compiler proper cc1 / cc1plus]: for a compiler without that option
                                          it is carried out with a diagnostic copy whose __builtin_expect hit rate is patched; for any compiler
                                          the statement marker of `recoder isolate` gets its probability from a copy whose predictor
                                          "continue" / "hot label" is a first match (predict_marker = "continue" | "label" overrides which))
  tc.predict_mode(T, cu)          -> ('continue' | 'label' | None, why not) - the statement marker this compiler can be given a probability for
  tc.expect_mode(T, cu)           -> ('param' | 'patch' | 'fixed', why not) - how probe can set a branch probability with this compiler
  tc.describe()                   -> dict(name, kind, cc, cxx, image ...)  - attached verbatim to the evidence of a verdict
New toolchain: derive from Toolchain, fill in command()/run() and add it to KINDS (or register an instance with register())."""
from .base import Toolchain, REG, register, get, DUMPS_DEFAULT
from .local import LocalGcc
from .docker import DockerGcc
from .wine import WineDocker, WineScript
from . import containers

KINDS = {'local': LocalGcc, 'docker': DockerGcc, 'wine': WineDocker, 'script': WineScript}

def from_config(name, d):
    """[toolchain.<name>] table of recoder.toml -> plug-in instance."""
    d = dict(d); kind = d.pop('kind', 'local')
    if kind not in KINDS: raise KeyError('unknown toolchain kind %r (available: %s)' % (kind, ' '.join(sorted(KINDS))))
    caps = d.pop('caps', None)
    if caps is not None and 'dumps' in caps: caps = dict(caps, dumps=dict(DUMPS_DEFAULT, **caps['dumps']))
    return KINDS[kind](name, caps=caps, **d)

def load(cfg):
    """Register every toolchain of the configuration (an already registered name is replaced)."""
    for n, d in cfg.toolchains.items(): register(from_config(n, d))
    return REG
