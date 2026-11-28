#!/bin/sh
# Regenerate the binaries of this example and of the package test fixtures from the sources kept here.
#
#   IMAGE=<image> sh regen.sh        IMAGE: a Docker image with arm-linux-gnueabi-gcc-4.9 4.9.3-13ubuntu2 (default: recoder-demo, see Dockerfile)
#
#   1. original_src/                      -> orig/demo.elf                         the "original" (a real project starts from this file alone)
#   2. src/demo/ (restoration as shipped) -> ../../recoder/tests/fixtures/demo/    util.o codec.o main.o of the unfinished restoration, plus
#                                                                                  copies of demo.elf and codec.c.src (tests that need no compiler)
# Both builds use src/demo/build.sh, i.e. the same commands and the same path inside the container (/src/demo), so that a finished
# restoration reproduces orig/demo.elf byte for byte. Run it on the pristine example (before applying anything to src/demo).
set -e
HERE=$(cd "$(dirname "$0")" && pwd); ROOT=$(cd "$HERE/../.." && pwd)
IMAGE=${IMAGE:-recoder-demo}; export IMAGE
PY=${RECODER_PYTHON:-python3}; export RECODER_PYTHON="$PY" PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}"
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT

mkdir -p "$T/orig/lib"; cp "$HERE"/original_src/* "$T/orig/lib/"; cp "$HERE/src/demo/build.sh" "$T/orig/"
GEN=0 OUT="$T/orig/_build" sh "$T/orig/build.sh"
cp "$T/orig/_build/demo.elf" "$HERE/orig/demo.elf"; chmod 644 "$HERE/orig/demo.elf"

mkdir -p "$T/wip"; cp -r "$HERE/src/demo/build.sh" "$HERE/src/demo/gen.sh" "$HERE/src/demo/src" "$T/wip/"
OUT="$T/wip/_build" sh "$T/wip/build.sh"
F="$ROOT/recoder/tests/fixtures/demo"; mkdir -p "$F"
cp "$T/wip/_build/util.o" "$T/wip/_build/codec.o" "$T/wip/_build/main.o" "$HERE/orig/demo.elf" "$HERE/src/demo/src/codec.c.src" "$F/"
chmod 644 "$F"/*
( cd "$HERE" && sha256sum orig/demo.elf ) ; ( cd "$ROOT" && sha256sum recoder/tests/fixtures/demo/* )
