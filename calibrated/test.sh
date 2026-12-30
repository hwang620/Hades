#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
out=../build/calibrated
mkdir -p "$out"
for n in 2 4 6; do
    iverilog -g2012 -DAMS_MATCH -s pipe_tb -Ppipe_tb.B="$n" -o "$out/match$n" \
        rtl/intake_{fast,pipe}.sv tests/pipeline_match_tb.sv
    vvp "$out/match$n"
done
iverilog -g2012 -DAMS_MATCH -s match_tb -o "$out/order" rtl/intake_pipe.sv tests/pipe_order_tb.sv
vvp "$out/order"
for tb in cal admission sustained_post pipe_churn edge384; do
    flags=()
    case "$tb" in cal|admission) flags+=(-DROOT_PARK);; esac
    iverilog -g2012 -DBANK_WINDOW -DAMS_MATCH -DPIPE_MATCH "${flags[@]}" -s substrate_tb \
        -o "$out/$tb" rtl/{intake_fast,intake_pipe,intake,dispatch,substrate,tap_valid}.sv \
        physical/{cells.v,icg.sv,routed.v} "tests/${tb}_tb.sv"
    if [[ "$tb" != admission ]]; then vvp "$out/$tb"; fi
done
