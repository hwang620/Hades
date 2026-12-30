#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
: "${OSDI_INCLUDE:?Set OSDI_INCLUDE to the directory containing osdi_0_3.h}"
test -r "$OSDI_INCLUDE/osdi_0_3.h"
out=build/calibrated
core=build/public/build/firmware/core
test -r "$core/openMSP430.v" || { echo "Run make inputs first" >&2; exit 1; }
mkdir -p "$out"
obj="$out/obj"
verilator --cc -DPIPE_MATCH -DBANK_WINDOW -DAMS_MATCH -DROOT_PARK \
  -I"$core" -Icalibrated --top-module live --Mdir "$obj" --no-timing -Wno-fatal -Wno-PINMISSING \
  calibrated/ams/live.sv firmware/mcu.sv calibrated/rtl/{substrate,dispatch,intake_pipe,intake_fast,intake}.sv \
  "$core"/omsp*.v "$core/openMSP430.v"
make -C "$obj" -f Vlive.mk Vlive__ALL.a verilated.o verilated_threads.o -j4
inc="${VERILATOR_INCLUDE:-/usr/share/verilator/include}"
g++ -O3 -std=c++17 -I"$OSDI_INCLUDE" -I"$obj" -I"$inc" -I"$inc/vltstd" \
  calibrated/ams/window.cpp "$obj"/{verilated.o,verilated_threads.o,Vlive__ALL.a} \
  -lpthread -ldl -o "$out/window"
