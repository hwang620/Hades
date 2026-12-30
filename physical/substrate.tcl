# GF180 7-track, five routing layers. Run at repository root.
set p build/pdk
if {[info exists ::env(GF180_PLATFORM)]} {set p $::env(GF180_PLATFORM)}
set o build/route
set netlist build/substrate.v
set side 450
if {[info exists ::env(FAST_ROUTE)]} {
    set o build/fast
    set netlist build/fast/mapped.v
    set side 364
}
set eco [info exists ::env(PULSE_ROUTE)]
set wide [expr {[info exists ::env(BANK_PORTS)] && $::env(BANK_PORTS) == 8}]
if {$eco} {
    set o $::env(ROUTE_DIR)
    set netlist $o/mapped.v
    set side 312
    set density 0.71
    if {[info exists ::env(BANK_PORTS)]} {
        switch $::env(BANK_PORTS) {
            4 {set side 344}
            8 {set side 540; set density 0.48}
            default {error "unsupported bank floorplan"}
        }
    }
}
file mkdir $o
set ::env(METAL_OPTION) 5LM_1TM
set ::env(CORNER) TC
set sc gf180mcu_fd_sc_mcu7t5v0__
read_lef $p/lef/gf180mcu_5LM_1TM_9K_7t_tech.lef
read_lef $p/lef/gf180mcu_5LM_1TM_9K_7t_sc.lef
read_liberty build/deps/gf180.lib
read_verilog $netlist
link_design substrate
repair_tie_fanout gf180mcu_fd_sc_mcu7t5v0__tieh/Z
repair_tie_fanout gf180mcu_fd_sc_mcu7t5v0__tiel/ZN
create_clock -name system -period 125 [get_ports clk]
set_clock_uncertainty 1 [get_clocks system]
set_input_transition 0.5 [all_inputs]
set_input_delay 5 -clock system [all_inputs -no_clocks]
set_output_delay 5 -clock system [all_outputs]
set_load 0.02 [all_outputs]
set hi [expr {$side-12}]
initialize_floorplan -die_area [list 0 0 $side $side] -core_area [list 12 12 $hi $hi] -site GF018hv5v_mcu_sc7
make_tracks
source $p/setRC.tcl
set_routing_layers -signal Metal2-Metal5 -clock Metal3-Metal5
if {$eco} {
    set_io_pin_constraint -pin_names ready -region bottom:119-122
    set_io_pin_constraint -pin_names backup_ok -region bottom:211-214
}
place_pins -hor_layers Metal3 -ver_layers Metal4
tapcell -distance 24 -tapcell_master ${sc}filltie -endcap_master ${sc}endcap
source physical/pdn.tcl
global_connect
pdngen
write_def $o/grid.def
set_global_routing_layer_adjustment Metal2-Metal5 0.20
if {$eco} {
    global_placement -density $density -pad_left 0 -pad_right 0
} else {global_placement -density 0.56 -pad_left 1 -pad_right 1}
estimate_parasitics -placement
if {$eco} {
    # Preserve small internal drivers during bulk sizing. Hold/setup repair
    # is unrestricted and RCX electrical checks cover every routed net.
    set protected {}
    foreach net [[ord::get_db_block] getNets] {
        if {[$net getSigType] != "SIGNAL" || [llength [$net getITerms]]>6 || [llength [$net getBTerms]]>0} continue
        foreach it [$net getITerms] {
            if {[$it getIoType]=="OUTPUT"} {
                set inst [$it getInst]
                if {[string match "*__dff*" [[$inst getMaster] getName]]} continue
                set obj [get_cells [list [$inst getName]]]
                set_dont_touch $obj
                lappend protected $obj
            }
        }
    }
    repair_design -slew_margin 15 -cap_margin 15
    foreach obj $protected {unset_dont_touch $obj}
} else {repair_design}
detailed_placement
if {$eco} {
    clock_tree_synthesis -root_buf ${sc}clkbuf_2 -buf_list [list ${sc}clkbuf_1 ${sc}clkbuf_2 ${sc}clkbuf_3] -dont_use_dummy_load -delay_buffer_derate 0.0
} else {
clock_tree_synthesis -root_buf ${sc}clkbuf_8 -buf_list [list ${sc}clkbuf_4 ${sc}clkbuf_8 ${sc}clkbuf_16]
}
set_propagated_clock [all_clocks]
detailed_placement
estimate_parasitics -placement
# Reserve headroom for the deeper eight-bank arbitration network.
if {$wide} {
    repair_timing -setup -setup_margin 29 -repair_tns 100 -skip_gate_cloning
} else {repair_timing -setup}
repair_timing -hold -hold_margin [expr {$eco ? 0.45 : 0.25}]
detailed_placement
check_placement -verbose
global_connect
write_db $o/placed.odb
if {$wide} {
    estimate_parasitics -placement
    report_worst_slack -max
    report_worst_slack -min
}
global_route -congestion_iterations 50 -congestion_report_file $o/congestion.rpt
estimate_parasitics -global_routing
if {$wide} {
    global_route -start_incremental
    repair_timing -setup -setup_margin 12 -repair_tns 100 -skip_gate_cloning
    repair_timing -hold -hold_margin 0.45
    detailed_placement
    global_route -end_incremental
    estimate_parasitics -global_routing
    check_placement -verbose
    global_connect
}
write_db $o/global.odb
if {$wide} {
    report_worst_slack -max
    report_worst_slack -min
    report_checks -path_delay max > $o/predicted.rpt
}
detailed_route -output_drc $o/route.drc -droute_end_iter 64 -disable_via_gen -drc_report_iter_step 5
if {![design_is_routed]} {error "Incomplete routing"}
if {$wide} {source physical/contact.tcl}
write_db $o/routed.odb
write_verilog $o/substrate.v
filler_placement [list ${sc}fillcap_32 ${sc}fillcap_16 ${sc}fillcap_8 ${sc}fillcap_4 ${sc}fill_2 ${sc}fill_1]
global_connect
write_def $o/filled.def
extract_parasitics -ext_model_file $p/openROAD/rcx/gf180mcu_1p5m_1tm_9k_sp_smim_OPTB_typ.rules
write_spef $o/substrate.spef
read_spef $o/substrate.spef
report_checks -path_delay max -digits 3 > $o/max.rpt
report_checks -path_delay min -digits 3 > $o/min.rpt
report_worst_slack -max
report_worst_slack -min
report_design_area
if {$eco} {
    report_check_types -max_slew -max_capacitance -max_fanout -min_pulse_width -violators -digits 4 > $o/electrical.rpt
    set ep {}
    foreach gate [get_cells -filter "ref_name =~ *icgtp*" *] {
        lappend ep [get_pins [get_full_name $gate]/E]
    }
    if {![llength $ep]} {error "no integrated gates"}
    report_checks -to $ep -path_delay min_max -digits 4 -group_count 200 -endpoint_count 1 > $o/enable.rpt
}
