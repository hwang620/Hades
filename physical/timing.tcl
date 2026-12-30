# Post-route timing of the digital controller at the TT 3.3 V, 25 C corner.
read_liberty build/deps/gf180.lib
read_verilog physical/controller.v
link_design serial
read_spef build/physical/controller.spef
report_parasitic_annotation -report_unannotated
set_input_transition 0.1 [all_inputs]
set_load 0.02 [all_outputs]
create_clock -name root -period 125 [get_ports clk]
set_input_delay 5 -clock root [all_inputs -no_clock]
set_output_delay 2 -clock root [all_outputs]
set_clock_uncertainty 0.05 [all_clocks]
set_propagated_clock [all_clocks]
report_checks -path_delay min_max -digits 4
report_checks -from [all_registers -clock_pins] -rise_to [get_ports grant] \
    -path_delay max -format full_clock_expanded -digits 4
report_worst_slack -max -digits 4
report_worst_slack -min -digits 4
report_check_types -max_slew -max_capacitance -digits 6
