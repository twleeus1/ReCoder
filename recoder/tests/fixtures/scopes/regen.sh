#!/bin/sh
# Rebuild the fixtures of this folder:  IMAGE=<image with arm-linux-gnueabi-gcc-4.9> sh regen.sh   (default image: recoder-demo, see examples/demo/Dockerfile)
# (the container is named: NAME=<container name>, default recoder_regen_<pid>; the objects are compiled at /src/scopes, the only path their debug information names)
set -e
H=$(cd "$(dirname "$0")" && pwd); IMAGE=${IMAGE:-recoder-demo}; NAME=${NAME:-recoder_regen_$$}
docker run --rm --pull=never --name "$NAME" -u "$(id -u):$(id -g)" -v "$H":/src/scopes -w /src/scopes "$IMAGE" sh -c \
  'T=$(mktemp -d) && C="arm-linux-gnueabi-gcc-4.9 -O2 -g1 -fno-stack-protector -w -c scopes.c" && $C -o scopes_orig.o && $C -DWIP -o scopes_wip.o &&
   arm-linux-gnueabi-gcc-4.9 -O2 -c scopes.c -DSTUBS -o $T/stubs.o &&
   arm-linux-gnueabi-ld -n -Ttext=0x10000 -e same $T/stubs.o scopes_orig.o -o scopes.elf' || { rc=$?; docker rm -f "$NAME" >/dev/null 2>&1; exit $rc; }
chmod 644 "$H"/scopes.elf "$H"/scopes_orig.o "$H"/scopes_wip.o; ( cd "$H" && sha256sum scopes.elf scopes_orig.o scopes_wip.o )
