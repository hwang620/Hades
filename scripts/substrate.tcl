read_liberty build/deps/gf180.lib
read_verilog build/substrate.v
link_design substrate
create_clock -name system -period 125 [get_ports clk]
set_clock_uncertainty 1 [get_clocks system]
set_input_transition 0.5 [all_inputs]
set_input_delay 5 -clock system [all_inputs -no_clocks]
set_output_delay 5 -clock system [all_outputs]
set_load 0.02 [all_outputs]
check_setup
report_checks -path_delay max -digits 3
report_worst_slack -max
report_worst_slack -min
