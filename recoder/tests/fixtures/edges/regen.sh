#!/bin/sh
# Rebuild the fixtures of this folder:  IMAGE=<image with arm-linux-gnueabi-gcc-4.9> sh regen.sh   (default image: recoder-demo, see examples/demo/Dockerfile)
# (the container is named: NAME=<container name>, default recoder_regen_<pid>; objects are assembled in a scratch directory under plain names, so that no path of this
# machine gets into the symbol tables; the directory goes with the container)
set -e
H=$(cd "$(dirname "$0")" && pwd); IMAGE=${IMAGE:-recoder-demo}
docker run --rm --pull=never --name "${NAME:-recoder_regen_$$}" -u "$(id -u):$(id -g)" -v "$H":/src/edges -w /src/edges "$IMAGE" sh -c \
  'T=$(mktemp -d) && cd $T && A="arm-linux-gnueabi-gcc-4.9 -c /src/edges/edges.S" && $A -o edges_orig.o && $A -DSTUBS -o stubs.o && $A -DWIP -o edges_wip.o &&
   arm-linux-gnueabi-ld -n -Ttext=0x10000 -Tbss=0x30000 -e it_told stubs.o edges_orig.o -o edges.elf &&
   cp edges.elf edges_orig.o edges_wip.o /src/edges/'
chmod 644 "$H"/edges.elf "$H"/edges_orig.o "$H"/edges_wip.o; ( cd "$H" && sha256sum edges.elf edges_orig.o edges_wip.o )
