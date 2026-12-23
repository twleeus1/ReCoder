#!/bin/sh
# Rebuild the fixtures of this folder:  IMAGE=<image with arm-linux-gnueabi-gcc-4.9> sh regen.sh   (default image: recoder-demo, see examples/demo/Dockerfile)
# (the container is named: NAME=<container name>, default ${RECODER_CONTAINER_PREFIX:-recoder_}regen_<pid>; the objects are compiled at /src/dies, the only path their debug information names)
#   dies_orig.o / dies_wip.o   dies.c compiled as it is and with -DWIP (-O2 -g1): the same code, the abstract instances in another order
#   dies_ord.o                 with -fno-toplevel-reorder: the object emits its functions in the order of the source - another one
#   dies.elf / dies_wip.elf    each linked (with stubs for what the functions call)
#   attrs_orig.o / attrs_wip.o attrs.c compiled as it is and with -DWIP (-O2 -g): the same code, the same order of the entries, the same sizes -
#                              three attribute values of .debug_info differ (DW_AT_inline of two abstract instances, the type of a parameter)
#   early.visibility.gz / early.einline.gz   of the plain compile: the `Symbol table:` of -fdump-ipa-visibility and the
#                              function headers and `Inlining` lines of -fdump-tree-einline (what `recoder early` reads; the addresses of the
#                              compiler's own nodes are zeroed - they differ from run to run), gzip -n
set -e
H=$(cd "$(dirname "$0")" && pwd); IMAGE=${IMAGE:-recoder-demo}; NAME=${NAME:-${RECODER_CONTAINER_PREFIX:-recoder_}regen_$$}
docker run --rm --pull=never --name "$NAME" -u "$(id -u):$(id -g)" -v "$H":/src/dies -w /src/dies "$IMAGE" sh -c \
  'T=$(mktemp -d) && C="arm-linux-gnueabi-gcc-4.9 -O2 -g1 -fno-stack-protector -w -c dies.c" &&
   $C -o dies_orig.o -fdump-ipa-visibility -fdump-tree-einline && $C -DWIP -o dies_wip.o -dumpbase wip.c && $C -fno-toplevel-reorder -o dies_ord.o -dumpbase ord.c &&
   awk "/^Symbol table:/{f=1} f" dies.c.*i.visibility | sed -e "s/ @0x[0-9a-f]*/ @0x0/" | gzip -n > early.visibility.gz &&
   grep -E "^;; Function |^ *Inlining .* into " dies.c.*t.einline | gzip -n > early.einline.gz && rm -f dies.c.*i.visibility dies.c.*t.einline wip.c.* ord.c.* &&
   printf "int table[4]; int sink(int a) { return a; }\n" > $T/stubs.c && arm-linux-gnueabi-gcc-4.9 -O2 -c $T/stubs.c -o $T/stubs.o &&
   arm-linux-gnueabi-ld -n -Ttext=0x10000 -e top $T/stubs.o dies_orig.o -o dies.elf && arm-linux-gnueabi-ld -n -Ttext=0x10000 -e top $T/stubs.o dies_wip.o -o dies_wip.elf &&
   A="arm-linux-gnueabi-gcc-4.9 -O2 -g -fno-stack-protector -w -c attrs.c" && $A -o attrs_orig.o && $A -DWIP -o attrs_wip.o' || { rc=$?; docker rm -f "$NAME" >/dev/null 2>&1; exit $rc; }
chmod 644 "$H"/dies.elf "$H"/dies_wip.elf "$H"/dies_orig.o "$H"/dies_wip.o "$H"/dies_ord.o "$H"/early.visibility.gz "$H"/early.einline.gz "$H"/attrs_orig.o "$H"/attrs_wip.o
( cd "$H" && sha256sum dies.elf dies_wip.elf dies_orig.o dies_wip.o dies_ord.o early.visibility.gz early.einline.gz attrs_orig.o attrs_wip.o )
