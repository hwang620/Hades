set o build/route
if {[info exists ::env(ROUTE_DIR)]} {set o $::env(ROUTE_DIR)}
read_liberty build/deps/gf180.lib
read_verilog $o/substrate.v
link_design substrate
create_clock -name system -period 125 [get_ports clk]
set_clock_uncertainty 1 [get_clocks system]
set_input_transition 0.5 [all_inputs]
set_input_delay 5 -clock system [all_inputs -no_clocks]
set_output_delay 5 -clock system [all_outputs]
set_load 0.02 [all_outputs]
set_propagated_clock [all_clocks]
read_spef $o/substrate.spef
if {[info exists ::env(BANK_PORTS)]} {
    check_setup -verbose > $o/coverage.rpt
    report_parasitic_annotation -report_unannotated >> $o/coverage.rpt
    report_worst_slack -max -digits 4 >> $o/coverage.rpt
    report_worst_slack -min -digits 4 >> $o/coverage.rpt
}
set activity $o/activity.vcd
if {[info exists ::env(RECURRING_VCD)]} {set activity $::env(RECURRING_VCD)}
read_vcd -scope substrate_tb/dut $activity
report_power -digits 6
