#!/bin/sh
# src/ -> lib/ : a *.src file holds '@N' line pins (the text after a pin lands on line N) and is turned into the real source by
# recoder.tools.linepad; every other file is copied as it is. Edit src/, never lib/.
set -e
cd "$(dirname "$0")"
PY=${RECODER_PYTHON:-python3}
mkdir -p lib
for s in src/*; do
  n=$(basename "$s")
  case "$n" in
    *.src) "$PY" -m recoder.tools.linepad pad "$s" "lib/${n%.src}" ;;
    *)     cp "$s" "lib/$n" ;;
  esac
done
