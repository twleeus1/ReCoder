#!/bin/sh
# Rebuild the fixtures of tests/test_exec.py from the sources in this directory (written for these tests; no C library is linked into
# the objects). Needs ARM cross compilers: CC_EL (soft float, e.g. arm-linux-gnueabi-gcc) and CC_HF (hard float, e.g.
# arm-linux-gnueabihf-gcc), and for cx.cpp a C++ compiler whose std::string has the counted representation (GCC before 5): CXX_EL.
# ops.json (the result every t_* function of ops.c must give) was taken from a run of the statically linked ops.c under qemu-arm:
#   $CC_EL -O2 -marm -march=armv5t -fno-builtin -fno-math-errno -fomit-frame-pointer -static -nostdlib -o ops ops.c -lgcc && qemu-arm ./ops
# Each output line is: test number, a, b, c, result (hex).
set -e
CC_EL=${CC_EL:-arm-linux-gnueabi-gcc}; CC_HF=${CC_HF:-arm-linux-gnueabihf-gcc}; CXX_EL=${CXX_EL:-arm-linux-gnueabi-g++-4.9}
F="-fno-builtin -fno-math-errno -fomit-frame-pointer -w"
$CC_EL -O2 -marm -march=armv5t $F -c ops.c -o ops_arm.o
$CC_HF -O2 -mthumb $F -c ops.c -o ops_thumb.o
$CC_HF -O2 -marm -march=armv6 -mfpu=vfp $F -c ops.c -o ops_vfp.o
$CC_EL -O2 -marm -march=armv5t $F -c beh.c -o beh_o_arm.o
$CC_EL -O2 -marm -march=armv5t $F -DREBUILT -c beh.c -o beh_r_arm.o
$CC_HF -O2 -mthumb $F -c beh.c -o beh_o_thumb.o
$CC_HF -O2 -mthumb $F -DREBUILT -c beh.c -o beh_r_thumb.o
$CC_HF -O2 -mthumb $F -fPIC -shared -nostdlib -Wl,-z,max-page-size=4096 -Wl,--hash-style=gnu -o beh_o.so beh.c
$CC_HF -O2 -mthumb $F -fPIC -shared -nostdlib -Wl,-z,max-page-size=4096 -Wl,--hash-style=gnu -DREBUILT -o beh_r.so beh.c
$CC_EL -O0 -marm -march=armv5t $F -c un.c -o un_o_arm.o
$CC_EL -O2 -marm -march=armv5t $F -c un.c -o un_r_arm.o
# drivers (kv.c) and C++ member functions (cx.cpp; cx_o.elf is the original linked - without start files, against the shared C++
# library only - so that it names a library object with a symbol version)
$CC_EL -O2 -marm -march=armv5t $F -c kv.c -o kv_o_arm.o
$CC_EL -O2 -marm -march=armv5t $F -DREBUILT -c kv.c -o kv_r_arm.o
$CC_HF -O2 -mthumb $F -c kv.c -o kv_o_thumb.o
$CC_HF -O2 -mthumb $F -DREBUILT -c kv.c -o kv_r_thumb.o
$CXX_EL -O2 -marm -march=armv5t -fomit-frame-pointer -w -c cx.cpp -o cx_o_arm.o
$CXX_EL -O2 -marm -march=armv5t -fomit-frame-pointer -w -DREBUILT -c cx.cpp -o cx_r_arm.o
$CXX_EL -O2 -marm -march=armv5t -fomit-frame-pointer -w -nostdlib -e main -Wl,--defsym=__dso_handle=0 -Wl,--unresolved-symbols=ignore-all -Wl,--hash-style=gnu -Wl,-z,max-page-size=4096 -o cx_o.elf cx.cpp -lstdc++
${STRIP:-arm-linux-gnueabi-strip} --strip-debug cx_o.elf
# tw.c / tv.cpp (e12 - e14: an event with junk in front of a difference, a large .bss between the code and the outside slots, the page
# of a callback, a range test, the width of an argument, the arguments a hook chose, a class passed by value)
$CC_EL -O0 -marm -march=armv5t $F -c tw.c -o tw_o0_arm.o
$CC_EL -O2 -marm -march=armv5t $F -DREBUILT -c tw.c -o tw_r_arm.o
$CC_EL -O2 -marm -march=armv5t $F -c tw.c -o tw_o_arm.o
$CC_HF -O2 -mthumb $F -c tw.c -o tw_o_thumb.o
$CC_HF -O2 -mthumb $F -DREBUILT -c tw.c -o tw_r_thumb.o
$CXX_EL -O2 -marm -march=armv5t -fomit-frame-pointer -w -c tv.cpp -o tv_o_arm.o
# ta.c (e16: a number that is an address inside one of the two files only - the original has a large zero-filled array)
$CC_EL -O2 -marm -march=armv5t $F -c ta.c -o ta_o_arm.o
$CC_EL -O2 -marm -march=armv5t $F -DREBUILT -c ta.c -o ta_r_arm.o
# ts.c (e19, e20: the mode word of open() without O_CREAT; runs that both builds end early inside the same call)
$CC_EL -O2 -marm -march=armv5t $F -c ts.c -o ts_o_arm.o
$CC_EL -O2 -marm -march=armv5t $F -DREBUILT -c ts.c -o ts_r_arm.o
$CC_HF -O2 -mthumb $F -c ts.c -o ts_o_thumb.o
$CC_HF -O2 -mthumb $F -DREBUILT -c ts.c -o ts_r_thumb.o
# bo.cpp (e22: a callee declared to return bool - the original tests the whole word, the restoration the low byte)
$CXX_EL -O2 -marm -march=armv5t -fomit-frame-pointer -fno-exceptions -w -c bo.cpp -o bo_o_arm.o
$CXX_EL -O2 -marm -march=armv5t -fomit-frame-pointer -fno-exceptions -w -DREBUILT -c bo.cpp -o bo_r_arm.o
