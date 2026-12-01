"""ReCoder - verification and search tooling for byte-matching rebuilds (recovering source that compiles to the same bytes as an original binary).

Scope: ARM 32-bit ELF (ARM / Thumb-2), GCC 4.6 - 5. Commands: `recoder --help`, reference in docs/commands.md."""
__version__ = '0.1.0'

def exc_text(e, limit=240):
    """An exception as a text that always identifies it: its class with the repr of its arguments, and where it was raised
    (file:line (function) of the innermost frame). str(e) alone is empty for an exception raised without arguments and a bare
    value for a KeyError, so a message built from it can come out as nothing at all."""
    import os, traceback
    tb = traceback.extract_tb(e.__traceback__) if getattr(e, '__traceback__', None) is not None else []
    return repr(e)[:limit] + (' at %s:%d (%s)' % (os.path.basename(tb[-1].filename), tb[-1].lineno, tb[-1].name) if tb else '')
