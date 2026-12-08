# Third-party notices

ReCoder itself is MIT-licensed (see `LICENSE`). It does not bundle third-party code; it uses the
components below at run time. License names were taken from each project's own metadata —
check the upstream license text of the version you install.

## Python packages (installed as dependencies)

| Package | Used for | License | Upstream |
|---|---|---|---|
| capstone (>= 5.0) | ARM/Thumb-2 disassembly in `lint` (value tracking) and in the emulator of `exec` (instruction decoding) | BSD-3-Clause | https://github.com/capstone-engine/capstone |
| pyelftools (>= 0.30) | ELF / relocation / DWARF reading (`fcmp`, `search`, `prov`, `scrub`, `env`, and the loader of `exec`) | Public domain (Unlicense) | https://github.com/eliben/pyelftools |

Python standard library modules (`sqlite3`, `tomllib`, `argparse`, …) are covered by the PSF License.

## External programs called as subprocesses (not distributed with ReCoder)

| Program | Used for | License |
|---|---|---|
| GNU binutils (`readelf`, `nm`, a cross `ld`) | line-table rows, symbol lists, temporary link of a single `.o` | GPL-3.0-or-later |
| GNU `patch`, `cp`, `sh` | applying unified diffs, hard-link work copies, running build scripts | GPL-3.0-or-later / per distribution |
| Docker (optional) | `docker` and `wine` toolchain plug-ins | Apache-2.0 (Docker Engine) |
| Wine (optional, inside your image) | running Windows-hosted cross compilers | LGPL-2.1-or-later |
| The compilers you configure (GCC builds) | compiling your sources | GPL-3.0-or-later with the GCC Runtime Library Exception |

ReCoder only invokes these programs; you provide them (and any toolchain images) yourself.

## Data

`recoder/knowledge/*.toml` contains notes written for this project (compiler-behaviour observations).
No third-party text is included.

## Binary files in this repository

`examples/demo/orig/demo.elf` and the files in `recoder/tests/fixtures/demo/` are compiled from the sources in
`examples/demo/` (written for this project, MIT) with GCC 4.9.3 and linked with `-nostdlib`: they contain no start-up
objects, C-library or compiler-runtime code - only the code of those sources, the compiler's identification strings
and debug information. `examples/demo/regen.sh` rebuilds them.

The object files in `recoder/tests/fixtures/paths/`, `recoder/tests/fixtures/regs/`, `recoder/tests/fixtures/cand/`,
`recoder/tests/fixtures/wide/`, `recoder/tests/fixtures/vsrc/`, `recoder/tests/fixtures/edges/`, `recoder/tests/fixtures/argw/` and
`recoder/tests/fixtures/slots/`
(and the linked `regs.elf`, `edges.elf` and `argw.elf`) are compiled or assembled from the source files kept next to them (`paths.c`,
`regs.S`, `cand.c`, `wide.c`, `vsrc.c`, `paths.S`, `edges.S`, `argw.S`, `slots.c`, `bits.c` and `spill.S` - written for this project, MIT)
with the same compiler, without any library; `regen.sh` in each folder rebuilds them.

The files in `recoder/tests/fixtures/scopes/` (`scopes_orig.o`, `scopes_wip.o` and the linked `scopes.elf`) are compiled from
`scopes.c` kept next to them (written for this project, MIT) with the same compiler and `-g1`, without any library: they hold the
code of that source, the compiler's identification strings and its debug information (the only path in it is the directory the
file was compiled in, `/src/scopes`); `regen.sh` rebuilds them.

The files in `recoder/tests/fixtures/exec/` (object files `ops_*.o`, `beh_*.o`, `un_*.o` and the two shared objects `beh_o.so` /
`beh_r.so`, linked with `-nostdlib`) are compiled from `ops.c`, `beh.c` and `un.c` kept next to them (written for this project, MIT)
with GCC 4.9.3 (soft float) and GCC 5.4.0 (hard float) of Ubuntu; they contain no C-library or compiler-runtime code - calls to such
functions are left as undefined symbols. `ops.json` holds numbers only: the result words the functions of `ops.c` gave when the
statically linked program ran under QEMU user-mode emulation (`qemu-arm`, GPL-2.0-or-later - used to produce the numbers, not
distributed). `kv_*.o` are compiled the same way from `kv.c` (`kv_hook.py` is a hook written for the tests). `cx_*.o` and
`cx_o.elf` are compiled from `cx.cpp` (written for this project, MIT) with G++ 4.9.3 of Ubuntu: they hold the code the compiler
instantiates from the libstdc++ headers it includes (`<string>`, `<iostream>` - GPL-3.0-or-later with the GCC Runtime Library
Exception, which permits distributing such compiled code under other terms); `cx_o.elf` is linked without start files and
dynamically against the shared libstdc++ only, so no code of a library or of the compiler runtime is in it. `build.sh` rebuilds
the files.

The emulator of `recoder exec` (`recoder/emu.py`, `recoder/emulib.py`) is written for this project; the semantics of the ARM
instructions and of the C library functions it models follow their public specifications (Arm Architecture Reference Manual, the
Procedure Call Standard for the Arm Architecture, ISO C / POSIX), no third-party implementation is included.
