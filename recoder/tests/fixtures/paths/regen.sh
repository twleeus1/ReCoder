#!/bin/sh
# Rebuild the fixtures of this folder:  IMAGE=<image with arm-linux-gnueabi-gcc-4.9> sh regen.sh   (default image: recoder-demo, see examples/demo/Dockerfile)
set -e
H=$(cd "$(dirname "$0")" && pwd); IMAGE=${IMAGE:-recoder-demo}
docker run --rm --pull=never --name "${NAME:-recoder_regen_$$}" -u "$(id -u):$(id -g)" -v "$H":/src/paths -w /src/paths "$IMAGE" sh -c \
  'arm-linux-gnueabi-gcc-4.9 -O2 -c paths.c -o paths_orig.o && arm-linux-gnueabi-gcc-4.9 -O2 -DWIP -c paths.c -o paths_wip.o'
chmod 644 "$H"/*.o; ( cd "$H" && sha256sum *.o )
