#!/bin/sh
# Rebuild the fixtures of this folder:  IMAGE=<image with arm-linux-gnueabi-gcc-4.9> sh regen.sh   (default image: recoder-demo, see examples/demo/Dockerfile)
# (the container is named: NAME=<container name>, default recoder_regen_<pid>; the objects are compiled at /src/cases, the only path their debug information names)
set -e
H=$(cd "$(dirname "$0")" && pwd); IMAGE=${IMAGE:-recoder-demo}; NAME=${NAME:-recoder_regen_$$}
docker run --rm --pull=never --name "$NAME" -u "$(id -u):$(id -g)" -v "$H":/src/cases -w /src/cases "$IMAGE" sh -c \
  'T=$(mktemp -d) && C="arm-linux-gnueabi-gcc-4.9 -O2 -g1 -fno-stack-protector -w -c cases.c" && $C -o cases_orig.o && $C -DWIP -o cases_wip.o &&
   arm-linux-gnueabi-gcc-4.9 -O2 -c cases.c -DSTUBS -o $T/stubs.o &&
   arm-linux-gnueabi-ld -n -Ttext=0x10000 -e same $T/stubs.o cases_orig.o -o cases.elf' || { rc=$?; docker rm -f "$NAME" >/dev/null 2>&1; exit $rc; }
chmod 644 "$H"/cases.elf "$H"/cases_orig.o "$H"/cases_wip.o; ( cd "$H" && sha256sum cases.elf cases_orig.o cases_wip.o )
