#!/bin/sh
# Rebuild the fixtures of this folder:  IMAGE=<image with arm-linux-gnueabi-gcc-4.9 and g++-4.9> sh regen.sh   (default image: recoder-demo, see examples/demo/Dockerfile)
# (the container is named: NAME=<container name>, default recoder_regen_<pid>; the objects are compiled at /src/frames, the only path their debug information names)
set -e
H=$(cd "$(dirname "$0")" && pwd); IMAGE=${IMAGE:-recoder-demo}; NAME=${NAME:-recoder_regen_$$}
docker run --rm --pull=never --name "$NAME" -u "$(id -u):$(id -g)" -v "$H":/src/frames -w /src/frames "$IMAGE" sh -c \
  'T=$(mktemp -d) && C="arm-linux-gnueabi-gcc-4.9 -O2 -g1 -fno-stack-protector -w -c frames.c" && $C -o frames_orig.o && $C -DWIP -o frames_wip.o &&
   $C -march=armv7-a -mthumb -o frames_t_orig.o && $C -march=armv7-a -mthumb -DWIP -o frames_t_wip.o &&
   arm-linux-gnueabi-gcc-4.9 -O2 -c frames.c -DSTUBS -o $T/stubs.o &&
   arm-linux-gnueabi-ld -n -Ttext=0x10000 -e steady $T/stubs.o frames_orig.o -o frames.elf &&
   arm-linux-gnueabi-g++-4.9 -O2 -g -fno-exceptions -fno-rtti -w -c boolret.cpp -o boolret.o' || { rc=$?; docker rm -f "$NAME" >/dev/null 2>&1; exit $rc; }
chmod 644 "$H"/frames.elf "$H"/frames_orig.o "$H"/frames_wip.o "$H"/frames_t_orig.o "$H"/frames_t_wip.o "$H"/boolret.o
( cd "$H" && sha256sum frames.elf frames_orig.o frames_wip.o frames_t_orig.o frames_t_wip.o boolret.o )
