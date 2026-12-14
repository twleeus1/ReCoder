#!/bin/sh
# Rebuild the fixtures of this folder:  sh regen.sh [IMAGE49 [IMAGE5]]
#   IMAGE49: an image with arm-linux-gnueabi-gcc-4.9 (default: recoder-demo, see examples/demo/Dockerfile) -> base49 / var49 (ARM code)
#   IMAGE5:  an image with arm-linux-gnueabihf-gcc-5 (none: these two are left as they are)                -> base5 / var5 (Thumb-2 code)
# bbro.c compiled as it is and with -DVAR (some branches marked likely / rare), -O3 -fdump-rtl-bbro-details-blocks; of each dump
# only what `recoder bbro` reads is kept (the register sets of the blocks and the insn listing behind the second
# `Reordered sequence:` are cut), then gzip -n.  The containers are named ${RECODER_CONTAINER_PREFIX:-recoder_}regen_<pid>_<n>.
set -e
H=$(cd "$(dirname "$0")" && pwd); I49=${1:-recoder-demo}; I5=${2:-}; P=${RECODER_CONTAINER_PREFIX:-recoder_}regen_$$
CUT='/^;; Function /{n=0} /^Reordered sequence:/{n++} n<2 && !/^;; (lr|live|bb [0-9]+ artificial)/ && !/^(rescanning|deleting insn|scanning new|changing bb|  unscanned|verify found)/'
one() {  # one <container name> <image> <compiler> <tag>
  docker run --rm --pull=never --name "$1" -u "$(id -u):$(id -g)" -v "$H":/src/bbro -w /src/bbro "$2" sh -c \
    "T=\$(mktemp -d) && cp bbro.c \$T && cd \$T && C='$3 -O3 -fno-stack-protector -w -c bbro.c -fdump-rtl-bbro-details-blocks' &&
     \$C -o a.o && awk '$CUT' bbro.c.*r.bbro | gzip -n > /src/bbro/base$4.bbro.gz && rm -f bbro.c.*r.bbro &&
     \$C -DVAR -o b.o && awk '$CUT' bbro.c.*r.bbro | gzip -n > /src/bbro/var$4.bbro.gz" || { rc=$?; docker rm -f "$1" >/dev/null 2>&1; exit $rc; }
}
one "${P}_1" "$I49" arm-linux-gnueabi-gcc-4.9 49
if [ -n "$I5" ]; then one "${P}_2" "$I5" arm-linux-gnueabihf-gcc-5 5; fi
chmod 644 "$H"/*.bbro.gz; ( cd "$H" && sha256sum *.bbro.gz )
