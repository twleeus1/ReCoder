#!/bin/sh
# Rebuild demo.elf from the restored sources (ReCoder example project).
#   OUT    product directory (default: _build next to this script)
#   IMAGE  Docker image that holds the compiler (default: recoder-demo, see ../../Dockerfile); it must exist locally - it is never pulled
#   GEN=0  skip gen.sh (lib/ is already there)
# The sources are compiled at /src/demo, the path recorded in the debug information of the original.
set -e
cd "$(dirname "$0")"
OUT=${OUT:-_build}; IMAGE=${IMAGE:-recoder-demo}
case "$OUT" in /*) ;; *) OUT=$PWD/$OUT ;; esac
[ "${GEN:-1}" = 0 ] || sh ./gen.sh
mkdir -p "$OUT"
docker run --rm --pull=never -u "$(id -u):$(id -g)" -v "$PWD:/src/demo" -v "$OUT:/out" -w /src/demo "$IMAGE" sh -c '
set -e
CC="arm-linux-gnueabi-gcc-4.9 -std=c11"
FLAGS="-g1 -O2 -mfloat-abi=softfp -mfpu=vfp"
for cu in util codec main; do
  $CC $FLAGS -c /src/demo/lib/$cu.c -o /out/$cu.o
done
$CC -nostdlib -static -Wl,-e,demo_entry -o /out/demo.elf /out/util.o /out/codec.o /out/main.o
'
