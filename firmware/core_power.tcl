read_liberty build/deps/gf180.lib
read_verilog build/power/core.v
link_design mapped_core
create_clock -name core -period 125 [get_ports dco_clk]
set_input_transition 0.1 [all_inputs]
set_load 0.02 [all_outputs]
read_vcd -scope $::env(SCOPE) $::env(PROBE_DIR)/core.vcd
report_power -digits 9
report_power -instances [get_cells *] -digits 9 > $::env(PROBE_DIR)/cells.rpt
exit
