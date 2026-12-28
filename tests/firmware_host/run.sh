#!/usr/bin/env bash
# Host-side tests for the ESP8266 flash engine (no hardware needed).
# Simulated K-line ECU + LittleFS mock. Builds with ASan/UBSan.
#   ./run.sh            -> test against current firmware headers
#   ./run.sh --orig REF -> test against headers from git revision REF (e.g. HEAD~0 original)
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
INC="$REPO/ecu_src/ESP8266_Firmware/include"
OUT="$(mktemp -d)"
if [[ "${1:-}" == "--orig" ]]; then
  REF="${2:?git revision}"
  mkdir -p "$OUT/inc"
  for f in checksum.h config.h ecu_flash.h kline.h livemap.h; do
    git -C "$REPO" show "$REF:ecu_src/ESP8266_Firmware/include/$f" > "$OUT/inc/$f"
  done
  INC="$OUT/inc"; DEFS=""; SCEN="A B C D E F"  # G-I test the resume/abort API that the original headers lack
else
  DEFS="-DHAS_H2 -DHAS_RESUME"; SCEN="A B C D E F G H I J"
fi
g++ -std=c++17 -g -O1 -fsanitize=address,undefined -fno-sanitize-recover=undefined -Wall \
  -Wno-unused-function -I"$HERE/mock" -I"$INC" $DEFS -DMOTORBOY_VERSION='"test"' \
  "$HERE/test.cpp" -o "$OUT/t"
fail=0
for s in $SCEN; do "$OUT/t" "$s" || fail=1; done
rm -rf "$OUT"
exit $fail
