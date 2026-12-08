# Example project: restoring `demo.elf`

A complete, small ReCoder project. `orig/demo.elf` is the "original" - a 5 kB statically linked ARM image
of three C files. `src/demo/` holds an unfinished restoration of its sources: some functions are right,
some are written differently on purpose. The walk-through below takes it to a rebuild that is
**byte-identical** with the original, using each part of the tool once.

Everything here was written for this example (MIT, like the rest of the repository). The binary contains
no third-party code and no trace of the machine it was built on: the compile path inside it is `/src/demo`.

```
recoder.toml          project configuration (nearly all values come from `recoder env detect`)
Dockerfile            draft toolchain image, written by `recoder env dockerfile orig/demo.elf`
orig/demo.elf         the original
src/demo/             the target directory
  src/                  editable sources: util.c  main.c  demo.h  codec.c.src   <- edit here (through recoder)
  gen.sh                src/ -> lib/ ('@N' line pins of *.src files are resolved by recoder.tools.linepad)
  build.sh              gen.sh, then compile and link inside the container at /src/demo
variants_example.py   a few hand-written variants for `recoder variants` (step 5)
patches/              the two manual edits of the walk-through
original_src/         the sources demo.elf was really built from - the answer key; a real project has no such directory
regen.sh              rebuilds orig/demo.elf and the package test fixtures from original_src/ and src/demo/
```

## What is wrong in the restoration

| Function (`codec.c`) | Planted difference | What reports it | Fixed by |
|---|---|---|---|
| `find_slot` | three `return`s instead of one exit | `status`: diff; `lint`: no behaviour difference | pattern `single_return` (step 5) |
| `pick_entry` | `a && b` instead of nested `if`s | diff; lint: nothing certain | pattern `cond_split` (step 5) |
| `gain_of` | nothing - but it starts 4 bytes off, so its literal pool is padded differently | **align** (counts as a match) | goes away with the functions before it |
| `kind_label` | wrong string (`"overrun"`) | diff; lint **A** string | `patches/01` (step 6) |
| `store_rec` | calls `clamp_to` instead of `fold16` | diff; lint **A** call target | `patches/01` |
| `rate_limit` | `NOTE_LIMIT` is 25000 instead of 250000 (in `demo.h`) | diff; lint **B** integer constant | `patches/01` |
| `reset_all`, `wipe` | not restored yet | **missing** | `patches/02` (step 7) |
| `slot_free` | not `static`, so it is emitted as a function | **extra** | `patches/02` |
| `scale` | right, but its clone is numbered `.constprop.0` instead of `.2` | **renum** | follows from `patches/02` |

`util.c` and `main.c` are complete (all functions match).

## Requirements

- Python 3.11+ with `capstone` and `pyelftools`, GNU `readelf` / `nm`, `patch`, Docker.
- The compiler of the original: `arm-linux-gnueabi-gcc-4.9` **4.9.3-13ubuntu2** (Ubuntu 16.04). Build the image from the draft:

  ```sh
  docker build -t recoder-demo .
  ```

  The draft pins the package revision and checks the compiler banner while building. Any other image that
  holds this compiler works too: `export RECODER_VAR_IMAGE=<image>` (it overrides `IMAGE` of `[vars]`).
- Optional: an ARM cross `ld` on the host (`binutils-arm-linux-gnueabi`; `RECODER_VAR_LD=<path>` if it has
  another name). Without it line tables are read from the `.o` files directly, which is exact for this example.

Run the commands in this directory. With a checkout instead of an installation, use
`PYTHONPATH=/path/to/ReCoder python3 -m recoder` wherever `recoder` is written. Work on a copy if you
want to keep the example pristine (`cp -r examples/demo /tmp/demo && cd /tmp/demo`).

## Walk-through

**1. How was the original built?** (no configuration needed)

```sh
recoder env detect orig/demo.elf
```

Reads GCC 4.9.3 / package 4.9.3-13ubuntu2 / Ubuntu 16.04, the recorded options
(`-g1 -O2 -std=c11 -mfloat-abi=softfp -mfpu=vfp ...`), the build path `/src/demo/lib`, ARM mode, and the
CU order `util.c codec.c main.c`. These values are what `recoder.toml` contains.
`recoder env dockerfile orig/demo.elf` prints the `Dockerfile` of this directory.

**2. Does the configured toolchain reproduce it?**

```sh
recoder env verify demo
```

Compiles one CU and compares `.comment`, `DW_AT_producer` and the ARM build attributes with the original:
`result: toolchain reproduces .comment / producer / attributes`.

**3. Where do we stand?**

```sh
recoder init
recoder status --all -v
```

```
target     state SHA   match  align  diff missing  renum foreign  extra
demo.elf   wip   DIFF      5      1     5       2      1       0      1
```

`-v` lists every function that is not a match, with the reason (`@+0x38 sym`: the word at offset 0x38
points to another string; `alignment only ... cause: size difference of preceding functions`).

**4. Which differences are behaviour, which are shape?**

```sh
recoder scan demo          # fills the per-function table
recoder todo demo
recoder lint demo
```

```
codec  [A] kind_label    A string       original only: 'overflow' | rebuilt only: 'overrun'
codec  [A] store_rec     A call target  original only: fold16 | rebuilt only: clamp_to
codec  [B] rate_limit    B integer constant original only: 250000(0x3d090) | rebuilt only: 25000(0x61a8)
```

`find_slot` and `pick_entry` differ in bytes but have no A / B finding: they do the same thing and only
the way they are written differs. That is a job for the pattern search.

**5. Let the pattern library find the shape**

```sh
recoder run demo find_slot pick_entry
```

```
find_slot    single_return@goto                               CU 2→3  diff 14→0  better
pick_entry   cond_split@and:if_(idx_>=_0_&&_idx_<_n)_return_  CU 2→3  diff 6→0   better
```

```sh
recoder show  demo find_slot  'single_return@goto'           # the edit, as a diff
recoder apply demo find_slot  'single_return@goto'
recoder apply demo pick_entry 'cond_split@and:if_(idx_>=_0_&&_idx_<_n)_return_'
```

`apply` goes through the gate: full build of a copy before and after, semantic check, backup, write,
rebuild in place, revert if the match count dropped. `recoder probe demo find_slot` reaches the same
answer from the other side: no branch probability helps, a natural source form (`single_return`) matches.
After this step `gain_of` is no longer `align` - nothing was changed in it.

The `diff` of a function is its distance from the original: instructions that differ plus branches that lead to another place
(`recoder cmp demo find_slot -d` shows them apart: `d12 bt2`).

Variants of your own are tried the same way, many at once - `variants_example.py` lists a few as text replacements:

```sh
recoder variants demo variants_example.py            # nothing is written to the sources
```

```
variants of demo: 6 - CU codec - watched: kind_label rate_limit
  (base)              cu 2/8   kind_label DIFF d1 bt0 60/60 | rate_limit DIFF d1 bt0 52/52
  overflow  match     cu 3/8 (+1)   kind_label MATCH | rate_limit DIFF d1 bt0 52/52
  no-clip   worse     cu 2/8   kind_label DIFF d1 bt0 60/60 | rate_limit DIFF d11 bt0 52/24 rows 4 (+10)   rows +4 line +0   (2 more with other bytes, the same grade and size)
  remark    no-change the code and the line rows are those of the baseline
  free0     no-change = remark
  free1     worse     cu 2/8   kind_label DIFF d2 bt0 60/64 (+1) | rate_limit DIFF d1 bt0 52/52   (2 more with other bytes, the same grade and size)
  free-kind no-change = remark
match 1 / worse 2 / no-change 3  (7 job(s))
```

`overflow` is the edit to keep; `free-kind` compiles to the code of the baseline (on that path `r->kind` is known to be 0).
`--keep DIR` leaves each variant as a directory that `recoder apply-patch demo DIR/<name>` takes - with the compiled `codec.o`, the
dump files of any dump options (`--dump -fdump-tree-optimized`) and, in `DIR/_base/`, the current sources compiled the same way.
`rows N` counts line rows the way `apply-patch` does (line, discriminator, statement flag - each row as often as it is there);
`--rows` names them.

**6. Fix what lint found** - a manual edit, through the same gate

```sh
recoder apply-patch demo patches/01-lint-findings.patch --dry-run
recoder apply-patch demo patches/01-lint-findings.patch
```

`now match 8 ... -> edit match 11`, `semantic check: no function moved away from the original (3 came closer)`.

**7. Add the missing functions**

```sh
recoder apply-patch demo patches/02-missing-functions.patch
recoder status --all
```

```
now match 11 line 0 num 0 size 4764 -> edit match 14 line 0 num 0 size 4980 IDENTICAL
demo.elf   wip   same     14      0     0       0      0       0      0
SHA identical 1 / 1
```

Adding `wipe` also fixes the clone number of `scale` (the renum grade), and `static` removes the extra
`slot_free`. Compare `src/demo/lib/codec.c` with `original_src/codec.c`: apart from the names the pattern
chose (`ret_`, `out_`) and the comment in the first line, they are the same text.

## What the gate refuses

Try these on the unfinished state (each leaves the sources untouched and is recorded: `recoder log demo '(manual)'`):

| Edit | Result |
|---|---|
| change a function that matches (e.g. `<` to `<=` in `clamp_to`) | `not applied (the match count drops)`; with `--force` it is written, rebuilt, found worse and **reverted** from the backup |
| `note("clipped", v)` -> `note("cut", v)` in `rate_limit` | rejected by the semantic check: a function that does not match moves further away from the original |
| `if (__builtin_expect(!!(...), 1))` anywhere | rejected: diagnostic markers stay in scratch copies (no override) |
| with `--strict`: add `wipe` / `reset_all` with wrong bodies | `illusory`: the match count rises (the clone number of `scale` comes right) but no edited function newly matches |
| with `--strict`: add a function that calls `note(...)` and is not in the original | `call-added`: calls were added to code that does not match |

`--strict` is what the MCP tool `submit_patch` always uses (see the top-level README).

## Regenerating the binaries

```sh
IMAGE=recoder-demo sh regen.sh
```

rebuilds `orig/demo.elf` from `original_src/` and the test fixtures in `recoder/tests/fixtures/demo/`
from the pristine `src/demo/`. The build is reproducible: the same compiler gives the same bytes
(SHA-256 of `demo.elf`: `9fddae5f1936aedbce5404b594fc499d86533bd2f927c2ce99981764d9123610`).
