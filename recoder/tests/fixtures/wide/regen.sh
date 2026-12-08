#!/bin/sh
# Rebuild the fixtures of this folder:  IMAGE=<image with arm-linux-gnueabi-gcc-4.9> sh regen.sh   (default image: recoder-demo, see examples/demo/Dockerfile)
# (the container is named: NAME=<container name>, default recoder_regen_<pid>)
set -e
H=$(cd "$(dirname "$0")" && pwd); IMAGE=${IMAGE:-recoder-demo}
docker run --rm --pull=never --name "${NAME:-recoder_regen_$$}" -u "$(id -u):$(id -g)" -v "$H":/src/wide -w /src/wide "$IMAGE" sh -c \
  'arm-linux-gnueabi-gcc-4.9 -O2 -c wide.c -o wide_orig.o && arm-linux-gnueabi-gcc-4.9 -O2 -DWIP -c wide.c -o wide_wip.o &&
   arm-linux-gnueabi-gcc-4.9 -O2 -march=armv7-a -mthumb -c wide.c -o wide_t2_orig.o && arm-linux-gnueabi-gcc-4.9 -O2 -march=armv7-a -mthumb -DWIP -c wide.c -o wide_t2_wip.o'
chmod 644 "$H"/*.o; ( cd "$H" && sha256sum *.o )
