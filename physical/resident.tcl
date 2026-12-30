read_liberty build/deps/gf180.lib
read_verilog build/physical/resident.v
link_design resident
set_input_transition 0.1 [all_inputs]
set_load 0.02 [all_outputs]
create_clock -name root -period 125 [get_ports clk]
set_input_delay 5 -clock root [all_inputs -no_clock]
set_output_delay 2 -clock root [all_outputs]
read_vcd -scope activity/dut build/physical/activity.vcd
report_worst_slack -max -digits 4
report_checks -from [all_registers -clock_pins] -rise_to [get_ports run] -path_delay max -digits 4
report_power -digits 9
