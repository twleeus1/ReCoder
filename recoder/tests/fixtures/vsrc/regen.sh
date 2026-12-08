#!/bin/sh
# Rebuild the fixtures of this folder:  IMAGE=<image with arm-linux-gnueabi-gcc-4.9> sh regen.sh   (default image: recoder-demo, see examples/demo/Dockerfile)
# (the container is named: NAME=<container name>, default recoder_regen_<pid>)   vsrc.c: ARM soft-float and Thumb-2 hard-float objects of the "original" and of the restoration (-DWIP); paths.S: hand-written ARM code, both ways
set -e
H=$(cd "$(dirname "$0")" && pwd); IMAGE=${IMAGE:-recoder-demo}
docker run --rm --pull=never --name "${NAME:-recoder_regen_$$}" -u "$(id -u):$(id -g)" -v "$H":/src/vsrc -w /src/vsrc "$IMAGE" sh -c \
  'C="arm-linux-gnueabi-gcc-4.9 -O2 -w -c vsrc.c"; T="-march=armv7-a -mthumb -mfloat-abi=hard -mfpu=vfpv3-d16";
   $C -o vsrc_orig.o && $C -DWIP -o vsrc_wip.o && $C $T -o vsrc_t2_orig.o && $C $T -DWIP -o vsrc_t2_wip.o &&
   arm-linux-gnueabi-gcc-4.9 -c paths.S -o paths_orig.o && arm-linux-gnueabi-gcc-4.9 -DWIP -c paths.S -o paths_wip.o'
chmod 644 "$H"/*.o; ( cd "$H" && sha256sum *.o )
