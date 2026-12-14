#!/bin/sh
# Rebuild the fixtures of this folder:  IMAGE=<image with arm-linux-gnueabi-gcc-4.9> sh regen.sh   (default image: recoder-demo, see examples/demo/Dockerfile)
# (the container is named: NAME=<container name>, default recoder_regen_<pid>; objects are assembled in a scratch directory under plain names, so that no path of this
# machine gets into the symbol tables; the directory goes with the container)
set -e
H=$(cd "$(dirname "$0")" && pwd); IMAGE=${IMAGE:-recoder-demo}; NAME=${NAME:-recoder_regen_$$}
docker run --rm --pull=never --name "$NAME" -u "$(id -u):$(id -g)" -v "$H":/src/why -w /src/why "$IMAGE" sh -c \
  'T=$(mktemp -d) && cd $T && A="arm-linux-gnueabi-gcc-4.9 -mfpu=vfpv3-d16 -c /src/why/why.S" && $A -o why_orig.o && $A -DSTUBS -o stubs.o && $A -DWIP -o why_wip.o &&
   arm-linux-gnueabi-ld -N -Ttext=0x10000 -e k_regs stubs.o why_orig.o -o why.elf &&
   cp why.elf why_orig.o why_wip.o /src/why/' || { rc=$?; docker rm -f "$NAME" >/dev/null 2>&1; exit $rc; }
chmod 644 "$H"/why.elf "$H"/why_orig.o "$H"/why_wip.o; ( cd "$H" && sha256sum why.elf why_orig.o why_wip.o )
