#!/bin/sh
# Rebuild the fixtures of this folder:  IMAGE=<image with arm-linux-gnueabi-gcc-4.9> sh regen.sh   (default image: recoder-demo, see examples/demo/Dockerfile)
# (objects are assembled in a scratch directory under plain names, so that no path of this machine gets into the symbol tables; the stubs are
# linked first, so that the .bss of regs.S - the objects behind its section anchor - is the end of the image)
set -e
H=$(cd "$(dirname "$0")" && pwd); IMAGE=${IMAGE:-recoder-demo}
docker run --rm --pull=never --name "${NAME:-recoder_regen_$$}" -u "$(id -u):$(id -g)" -v "$H":/src/regs -w /src/regs "$IMAGE" sh -c \
  'T=$(mktemp -d) && cd $T && arm-linux-gnueabi-gcc-4.9 -c /src/regs/regs.S -o regs.o && arm-linux-gnueabi-gcc-4.9 -DSTUBS -c /src/regs/regs.S -o stubs.o &&
   arm-linux-gnueabi-ld -n -Ttext=0x10000 -Tbss=0x30000 -e lr_compare stubs.o regs.o -o regs.elf && arm-linux-gnueabi-gcc-4.9 -DWIP -c /src/regs/regs.S -o regs_wip.o &&
   cp regs.elf regs_wip.o /src/regs/; cd /; rm -rf $T'
chmod 644 "$H"/regs.elf "$H"/regs_wip.o; ( cd "$H" && sha256sum regs.elf regs_wip.o )
