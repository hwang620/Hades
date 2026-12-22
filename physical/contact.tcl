# Cover the narrow M1 contact edge at an or3_4 output when a Via1_HV
# lands on this pin access point (GF180 CO.6a). Offsets are in DBU.
proc cover_or3_contact {} {
    set block [ord::get_db_block]
    if {[$block getDbUnitsPerMicron] != 2000} {error "Unexpected GF180 resolution"}
    set m1 [[ord::get_db_tech] findLayer Metal1]
    foreach inst [$block getInsts] {
        if {[[$inst getMaster] getName] ne "gf180mcu_fd_sc_mcu7t5v0__or3_4" ||
            [$inst getOrient] ne "R0"} continue
        lassign [$inst getLocation] x y
        set access [list [expr {$x + 21280}] [expr {$y + 5600}]]
        set net [[$inst findITerm Z] getNet]
        set wire [$net getWire]
        set dec [odb::dbWireDecoder]
        $dec begin $wire
        set point {}
        set cover 0
        while {[set op [$dec next]] != $::odb::dbWireDecoder_END_DECODE} {
            if {$op == $::odb::dbWireDecoder_POINT} {
                set point [$dec getPoint]
            } elseif {$op == $::odb::dbWireDecoder_TECH_VIA && $point eq $access &&
                      [[$dec getTechVia] getName] eq "Via1_HV"} {
                set cover 1
                break
            }
        }
        if {!$cover} continue
        puts "CO.6a M1 extension on [$net getName] at $access"
        set enc [odb::dbWireEncoder]
        $enc append $wire
        $enc newPath $m1 ROUTED
        $enc addPoint {*}$access
        $enc addRect -510 -260 100 260
        $enc end
    }
}
cover_or3_contact
