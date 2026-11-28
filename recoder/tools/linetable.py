"""Reader for comparing .debug_line rows per function: row = (address, file, line, discriminator, is_stmt).

rows(elf) / funcs(elf) parse the output of binutils readelf and nm. A .o with several .text-like sections (.text.startup of C++ and
so on) has overlapping line-table addresses, so it is looked at through a temporary link that ignores unresolved symbols (linked).
defsym is a list of `name=value` passed to that temporary link (for hidden symbols that would make it fail)."""
import os, re, sys, bisect, subprocess

LD = 'arm-linux-gnueabi-ld'; READELF = 'readelf'; NM = 'nm'
_NOLD = False

def _run(argv): return subprocess.run(argv, capture_output=True, text=True, errors='replace').stdout

def linked(o, defsym=()):
    if not o.endswith('.o'): return o
    out = o[:-2] + ('.ltd.elf' if defsym else '.lt.elf')
    if not os.path.exists(out) or os.path.getmtime(out) < os.path.getmtime(o):
        try: subprocess.run([LD, '--unresolved-symbols=ignore-all', '--noinhibit-exec'] + ['--defsym=' + d for d in defsym] + ['-e', '0', '-o', out, o], capture_output=True)
        except FileNotFoundError:           # no cross linker on this host: read the .o as it is (exact when its code is in one section; see _NOLD)
            global _NOLD
            if not _NOLD: _NOLD = True; sys.stderr.write('linetable: linker %r not found ([tools] ld of the configuration) - line tables are read from the .o directly; objects with several code sections (-ffunction-sections, C++ start-up code) need the linker\n' % LD)
            return o
    if not os.path.exists(out):
        if defsym: sys.stderr.write('linetable: temporary link failed %s\n' % o)
        return o
    return out

def rows(elf, defsym=()):
    elf = linked(elf, defsym)
    t = subprocess.run('%s --debug-dump=rawline %s 2>/dev/null' % (READELF, elf), shell=True, capture_output=True, text=True, errors='replace').stdout
    out = []; files = {}; cu = None; st = None
    for l in t.split('\n'):
        if l.strip().startswith('The File Name Table'): files = {}; cu = 1; continue
        m = re.match(r'\s*\d+\s+\d+\s+\d+\s+\d+\s+(\S+)$', l)
        if m and cu is not None and st is None: files[len(files) + 1] = m.group(1); continue
        if 'Line Number Statements' in l: st = dict(a=0, l=1, f=1, d=0, s=1); continue
        if l.strip().startswith('Offset:'): st = None; cu = None; continue
        if st is None: continue
        def emit():
            out.append((st['a'], files.get(st['f'], '?'), st['l'], st['d'], st['s'])); st['d'] = 0
        m = re.search(r'advance Address by \d+ to (0x[0-9a-f]+)', l)
        if m: st['a'] = int(m.group(1), 16)
        m = re.search(r'Special opcode.*Line by -?\d+ to (\d+)', l)
        if m: st['l'] = int(m.group(1)); emit(); continue
        m = re.search(r'Advance Line by -?\d+ to (\d+)', l)
        if m: st['l'] = int(m.group(1)); continue
        m = re.search(r'Advance PC by.* to (0x[0-9a-f]+)', l)
        if m: st['a'] = int(m.group(1), 16); continue
        m = re.search(r'set Address to (0x[0-9a-f]+)', l)
        if m: st['a'] = int(m.group(1), 16); continue
        if re.search(r'\]\s+Copy', l): emit(); continue
        m = re.search(r'Set File Name to entry (\d+)', l)
        if m: st['f'] = int(m.group(1)); continue
        m = re.search(r'set Discriminator to (\d+)', l)
        if m: st['d'] = int(m.group(1)); continue
        m = re.search(r'Set is_stmt to (\d+)', l)
        if m: st['s'] = int(m.group(1)); continue
        if 'End of Sequence' in l: st = dict(a=0, l=1, f=1, d=0, s=1)
    return out

def funcs(elf, defsym=()):
    elf = linked(elf, defsym)
    t = subprocess.run('%s -S %s' % (NM, elf), shell=True, capture_output=True, text=True, errors='replace').stdout
    F = {}
    for l in t.split('\n'):
        p = l.split()
        if len(p) == 4 and p[2] in 'tTwW': F.setdefault(p[3], (int(p[0], 16), int(p[1], 16)))
    return F

def fmt(R, K, a, s, main=()):
    """Row notation of function [a, a+s): offset:[file:]line[/d<discriminator>][!] - the name of a file listed in main (the CU's own file) is omitted."""
    o = []; i = bisect.bisect_left(K, a)
    while i < len(R) and R[i][0] < a + s:
        ad, f, ln, dd, st = R[i]; i += 1
        x = '%d:%s%d' % (ad - a, '' if f in main else f + ':', ln)
        if dd: x += '/d%d' % dd
        if not st: x += '!'
        o.append(x)
    return o
