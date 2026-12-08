#!/bin/sh
# Rebuild the fixtures of this folder:  IMAGE=<image with arm-linux-gnueabi-gcc-4.9> sh regen.sh   (default image: recoder-demo, see examples/demo/Dockerfile)
set -e
H=$(cd "$(dirname "$0")" && pwd); IMAGE=${IMAGE:-recoder-demo}
docker run --rm --pull=never --name "${NAME:-recoder_regen_$$}" -u "$(id -u):$(id -g)" -v "$H":/src/cand -w /src/cand "$IMAGE" sh -c \
  'C="arm-linux-gnueabi-gcc-4.9 -O2 -c cand.c"; $C -o cand_orig.o && $C -DWIP -o cand_base.o && $C -DWIP -DCUT -o cand_cut.o && $C -DWIP -DPTR -o cand_ptr.o &&
   $C -DWIP -DSTATIC -o cand_static.o && $C -DWIP -DGOOD -o cand_good.o'
chmod 644 "$H"/*.o; ( cd "$H" && sha256sum *.o )
