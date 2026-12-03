# Third-party notices

ReCoder itself is MIT-licensed (see `LICENSE`). It does not bundle third-party code; it uses the
components below at run time. License names were taken from each project's own metadata —
check the upstream license text of the version you install.

## Python packages (installed as dependencies)

| Package | Used for | License | Upstream |
|---|---|---|---|
| capstone (>= 5.0) | ARM/Thumb-2 disassembly in `lint` (value tracking) | BSD-3-Clause | https://github.com/capstone-engine/capstone |
| pyelftools (>= 0.30) | ELF / relocation / DWARF reading (`fcmp`, `search`, `prov`, `scrub`, `env`) | Public domain (Unlicense) | https://github.com/eliben/pyelftools |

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
`recoder/tests/fixtures/wide/` and `recoder/tests/fixtures/vsrc/` (and the linked `regs.elf`) are compiled or assembled from the
source files kept next to them (`paths.c`, `regs.S`, `cand.c`, `wide.c`, `vsrc.c` and `paths.S` - written for this project, MIT)
with the same compiler, without any library; `regen.sh` in each folder rebuilds them.
