# The ORFS split-cut pitch of 0.128 um is smaller than one 0.26 um cut.
# Use the technology via rules for the Metal1-to-Metal4 crossings.
add_global_connection -net VDD -inst_pattern .* -pin_pattern {^(VDD|VNW)$} -power
add_global_connection -net VSS -inst_pattern .* -pin_pattern {^(VSS|VPW)$} -ground
set_voltage_domain -name CORE -power VDD -ground VSS
define_pdn_grid -name block -voltage_domains CORE -pins Metal5
add_pdn_stripe -grid block -layer Metal1 -width 0.600 -pitch 3.92 -offset 0 -followpins
add_pdn_stripe -grid block -layer Metal4 -width 4.480 -spacing 0.56 -pitch 44.8 -offset 22.4
add_pdn_stripe -grid block -layer Metal5 -width 4.480 -pitch 89.6 -offset 44.8
add_pdn_connect -grid block -layers {Metal1 Metal4} -max_columns 4
add_pdn_connect -grid block -layers {Metal4 Metal5}
