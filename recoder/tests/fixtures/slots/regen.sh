#!/bin/sh
# Rebuild the fixtures of this folder:  IMAGE=<image with arm-linux-gnueabi-gcc-4.9> sh regen.sh   (default image: recoder-demo, see examples/demo/Dockerfile)
# (the container is named: NAME=<container name>, default recoder_regen_<pid>)   slots.c, bits.c: ARM and Thumb-2 objects of the "original" and of the restoration (-DWIP); spill.S: hand-written ARM code, both ways
set -e
H=$(cd "$(dirname "$0")" && pwd); IMAGE=${IMAGE:-recoder-demo}
docker run --rm --pull=never --name "${NAME:-recoder_regen_$$}" -u "$(id -u):$(id -g)" -v "$H":/src/slots -w /src/slots "$IMAGE" sh -c \
  'G=arm-linux-gnueabi-gcc-4.9; T="-march=armv7-a -mthumb";
   for s in slots bits; do
     $G -O2 -w -c $s.c -o ${s}_orig.o && $G -O2 -w -DWIP -c $s.c -o ${s}_wip.o && $G -O2 -w $T -c $s.c -o ${s}_t2_orig.o && $G -O2 -w $T -DWIP -c $s.c -o ${s}_t2_wip.o || exit 1
   done
   $G -c spill.S -o spill_orig.o && $G -DWIP -c spill.S -o spill_wip.o'
chmod 644 "$H"/*.o; ( cd "$H" && sha256sum *.o )
