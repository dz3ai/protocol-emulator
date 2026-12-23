# SPDX-License-Identifier: Apache-2.0
# Custom PDN configuration for the two RM_IHPSG13_1P_1024x32 SRAM macros.
#
# Constraints this file resolves (O4, TinyTapeout IHP27a / ihp-sg13cmos5l):
#
#  * TinyTapeout allows a project to use Metal1..Metal4 only; TopMetal1 is
#    reserved for the chip-level grid (tt-support-tools tech.py, and the
#    precheck rejects TopMetal1 shapes).
#  * The chip-level grid taps a project's VPWR/VGND at the top and bottom
#    edge of the tile, so the precheck requires every VPWR/VGND port
#    rectangle in the design LEF to run from the bottom edge to the top edge.
#  * The SRAM power pins are vertical Metal4 stripes spanning the full macro
#    height (VDD, VDDARRAY, VSS), and an SRAM blocks Metal4 over its area.
#
# A hard macro therefore cuts every vertical strap that crosses it, which
# breaks the second rule, and leaves nothing above Metal4 to reach the
# macro's pins with. Both are solved the same way: a strap that crosses a
# macro is placed exactly on one of the macro's own full-height stripes of
# the same net. The strap and the stripe are the same layer and the same
# net, so they form one conductor from the bottom edge of the tile to the
# top, and the macro is powered through its own stripe.
#
# The file runs pdngen once with the stock core grid to learn the strap
# positions, throws that result away, then draws the final straps and the
# VDDARRAY stitches as pre-existing shapes (pdngen leaves existing shapes
# alone and connects its rails to them), creates the VPWR/VGND pins on the
# straps, and leaves the grid to pdn.tcl's pdngen call (rails + vias).
#
# Layout facts used (from the macro LEF, verified against the ODB at run
# time, never hard-coded):
#   * VSS has 36 full-height stripes; VDD has exactly 4 (the rest of the VDD
#     columns stop where VDDARRAY starts, separated by a Metal4 obstruction).
#   * VDDARRAY is a separate pin of the macro; it is connected by a stitch
#     that leaves the macro on the side where its stripes reach the edge.
#   * All 190 signal pins are on one edge, so the macros are flipped (FS)
#     and kept at the bottom of the tile with that edge facing the open core.
#   * Signal routing on Metal4 over the macros is blocked: the abstract LEF
#     leaves the gaps between the power stripes open and the detailed router
#     shorted against them.
#
# Derived from librelane's scripts/openroad/common/pdn_cfg.tcl (Apache-2.0),
# for the PDN_MULTILAYER=0 / no-core-ring configuration TinyTapeout uses.

source $::env(SCRIPTS_DIR)/openroad/common/io.tcl
source $::env(SCRIPTS_DIR)/openroad/common/set_global_connections.tcl

if { $::env(PDN_MULTILAYER) == 1 || $::env(PDN_CORE_RING) == 1 } {
    error "pdn_cfg.tcl supports PDN_MULTILAYER=0 and PDN_CORE_RING=0 only"
}

# ---------------------------------------------------------------------------
# Voltage domain, global connections and the core grid: as in librelane's
# default configuration. ::o4_with_straps adds the vertical straps, which
# only the first (throw-away) pass needs.
# ---------------------------------------------------------------------------
set_global_connections

set ::o4_block [ord::get_db_block]
set ::o4_strap_layer [[ord::get_db_tech] findLayer $::env(PDN_VERTICAL_LAYER)]
set ::o4_dbu [ord::microns_to_dbu 1.0]

proc o4_define_grid {with_straps} {
    set ::secondary []
    foreach vdd $::env(VDD_NETS) gnd $::env(GND_NETS) {
        if { $vdd != $::env(VDD_NET)} {
            lappend ::secondary $vdd
            if {[[ord::get_db_block] findNet $vdd] eq "NULL"} {
                set net [odb::dbNet_create [ord::get_db_block] $vdd]
                $net setSpecial
                $net setSigType "POWER"
            }
        }
        if { $gnd != $::env(GND_NET)} {
            lappend ::secondary $gnd
            if {[[ord::get_db_block] findNet $gnd] eq "NULL"} {
                set net [odb::dbNet_create [ord::get_db_block] $gnd]
                $net setSpecial
                $net setSigType "GROUND"
            }
        }
    }
    set_voltage_domain -name CORE -power $::env(VDD_NET) -ground $::env(GND_NET) \
        -secondary_power $::secondary

    set arg_list [list]
    if { $with_straps && $::env(PDN_ENABLE_PINS) } {
        lappend arg_list -pins "$::env(PDN_VERTICAL_LAYER)"
    }
    define_pdn_grid \
        -name stdcell_grid \
        -starts_with POWER \
        -voltage_domain CORE \
        {*}$arg_list
    if { $with_straps } {
        set arg_list [list]
        append_if_equals arg_list PDN_EXTEND_TO "core_ring" -extend_to_core_ring
        append_if_equals arg_list PDN_EXTEND_TO "boundary" -extend_to_boundary
        add_pdn_stripe \
            -grid stdcell_grid \
            -layer $::env(PDN_VERTICAL_LAYER) \
            -width $::env(PDN_VWIDTH) \
            -pitch $::env(PDN_VPITCH) \
            -offset $::env(PDN_VOFFSET) \
            -spacing $::env(PDN_VSPACING) \
            -starts_with POWER \
            {*}$arg_list
    }
    if { $::env(PDN_ENABLE_RAILS) == 1 } {
        add_pdn_stripe \
            -grid stdcell_grid \
            -layer $::env(PDN_RAIL_LAYER) \
            -width $::env(PDN_RAIL_WIDTH) \
            -followpins
        # vias wherever a rail crosses a strap of the same net, the straps
        # included (they exist before this grid is built)
        add_pdn_connect \
            -grid stdcell_grid \
            -layers "$::env(PDN_RAIL_LAYER) $::env(PDN_VERTICAL_LAYER)"
    }
}

# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------
set ::O4_MACRO_PATTERN "RM_IHPSG13_*"      ;# macro masters that straps must dodge
set ::O4_VDDARRAY_PIN "VDDARRAY"           ;# the macro's array supply (own pin)
set ::O4_NET_PINS(VPWR) {VDD}               ;# full-height pin names per net (LEF names)
set ::O4_NET_PINS(VGND) {VSS}
set ::O4_EXT_UM 20.0                       ;# how far a stitch leaves the macro
set ::O4_MIN_EXT_UM 8.0                    ;# ... but only if this much still fits inside the core
set ::O4_EDGE_DB 1                         ;# dbu tolerance for "touches the edge"
set ::O4_BLOCK_LAYERS {Metal4}             ;# no signal routing over the macro on these layers

# pdn.tcl sources this file inside read_pdn_cfg, so shared values live in the
# global (::) namespace rather than in that procedure's local frame.

# ---------------------------------------------------------------------------
# Geometry helpers (master frame -> placed frame for the axis-preserving
# orientations; ODB reports R0/MX/MY/R180, LEF calls them N/FS/FN/S)
# ---------------------------------------------------------------------------
proc o4_orient {inst} {
    switch -- [$inst getOrient] {
        R0   { return N }
        MX   { return FS }
        MY   { return FN }
        R180 { return S }
        default { error "pdn_cfg.tcl: straps support N, S, FN and FS macros, [$inst getName] is [$inst getOrient]" }
    }
}

proc o4_place_rect {inst x1 y1 x2 y2} {
    # rectangle given in master coordinates
    set bb [$inst getBBox]
    set master [$inst getMaster]
    set width [$master getWidth]
    set height [$master getHeight]
    switch -- [o4_orient $inst] {
        N  { set nx1 $x1; set nx2 $x2; set ny1 $y1; set ny2 $y2 }
        FS { set nx1 $x1; set nx2 $x2; set ny1 [expr {$height - $y2}]; set ny2 [expr {$height - $y1}] }
        FN { set nx1 [expr {$width - $x2}]; set nx2 [expr {$width - $x1}]; set ny1 $y1; set ny2 $y2 }
        S  { set nx1 [expr {$width - $x2}]; set nx2 [expr {$width - $x1}]; set ny1 [expr {$height - $y2}]; set ny2 [expr {$height - $y1}] }
    }
    return [list [expr {[$bb xMin] + $nx1}] [expr {[$bb yMin] + $ny1}] \
                 [expr {[$bb xMin] + $nx2}] [expr {[$bb yMin] + $ny2}]]
}

# {x1 y1 x2 y2 iterm} for the pin's rectangles on the strap layer, placed frame
proc o4_pin_rects {iterm} {
    set out {}
    foreach mpin [[$iterm getMTerm] getMPins] {
        foreach box [$mpin getGeometry] {
            if {[$box getTechLayer] == $::o4_strap_layer} {
                set inst [$iterm getInst]
                lappend out {*}[o4_place_rect $inst [$box xMin] [$box yMin] [$box xMax] [$box yMax]] $iterm
            }
        }
    }
    return $out
}

# ---------------------------------------------------------------------------
# Straps
# ---------------------------------------------------------------------------
proc o4_macros {} {
    set out {}
    foreach inst [$::o4_block getInsts] {
        if { [string match $::O4_MACRO_PATTERN [[$inst getMaster] getName]] } {
            lappend out $inst
        }
    }
    return $out
}

# Strap x-ranges of the stock grid (net -> list of {x1 x2}) and its y extent
proc o4_harvest_straps {} {
    set ::o4_ymin 1e18
    set ::o4_ymax -1e18
    foreach net_name {VPWR VGND} {
        set bterm [$::o4_block findBTerm $net_name]
        if { $bterm eq "NULL" } { error "pdn_cfg.tcl: pass 1 created no $net_name pin" }
        set xs {}
        foreach bpin [$bterm getBPins] {
            foreach box [$bpin getBoxes] {
                lappend xs [list [$box xMin] [$box xMax]]
                if {[$box yMin] < $::o4_ymin} { set ::o4_ymin [$box yMin] }
                if {[$box yMax] > $::o4_ymax} { set ::o4_ymax [$box yMax] }
            }
        }
        set ::o4_stock($net_name) [lsort -unique $xs]
    }
}

# Stripes of $pin that span the macro from bottom to top: list of {x1 x2}
proc o4_full_columns {inst pin} {
    set bb [$inst getBBox]
    set out {}
    foreach iterm [$inst getITerms] {
        if { [[$iterm getMTerm] getConstName] ne $pin } { continue }
        foreach {x1 y1 x2 y2 it} [o4_pin_rects $iterm] {
            if { $y1 <= [$bb yMin] + 2 && $y2 >= [$bb yMax] - 2 } {
                lappend out [list $x1 $x2]
            }
        }
    }
    return $out
}

# Move a strap that crosses a macro onto the same-net stripe nearest to it
proc o4_snap {net_name x1 x2 inst} {
    set center [expr {($x1 + $x2) / 2}]
    set width [expr {$x2 - $x1}]
    set best ""; set best_d -1
    foreach pin $::O4_NET_PINS($net_name) {
        foreach col [o4_full_columns $inst $pin] {
            lassign $col cx1 cx2
            if { $cx2 - $cx1 < $width } { continue }
            set nx1 [expr {$cx1 + (($cx2 - $cx1) - $width) / 2}]
            set d [expr {abs(($cx1 + $cx2) / 2 - $center)}]
            if { $best_d < 0 || $d < $best_d } { set best $nx1; set best_d $d }
        }
    }
    if { $best eq "" } {
        error "pdn_cfg.tcl: [$inst getName] has no full-height $::O4_NET_PINS($net_name) stripe for a $net_name strap"
    }
    return [list $best [expr {$best + $width}]]
}

proc o4_straps {} {
    array set final {}
    foreach net_name {VPWR VGND} {
        set straps {}
        foreach xr $::o4_stock($net_name) {
            lassign $xr x1 x2
            foreach inst [o4_macros] {
                set bx [$inst getBBox]
                if { $x2 > [$bx xMin] && $x1 < [$bx xMax] } {
                    lassign [o4_snap $net_name $x1 $x2 $inst] x1 x2
                }
            }
            lappend straps [list $x1 $x2]
        }
        set final($net_name) [lsort -unique $straps]
    }
    # every macro must be crossed by at least one strap of each net
    foreach inst [o4_macros] {
        set bx [$inst getBBox]
        foreach net_name {VPWR VGND} {
            set crossed 0
            foreach xr $final($net_name) {
                if { [lindex $xr 1] > [$bx xMin] && [lindex $xr 0] < [$bx xMax] } { set crossed 1 }
            }
            if { !$crossed } {
                set center [expr {([$bx xMin] + [$bx xMax]) / 2}]
                set width [expr {[lindex [lindex $::o4_stock($net_name) 0] 1] - [lindex [lindex $::o4_stock($net_name) 0] 0]}]
                lappend final($net_name) [o4_snap $net_name [expr {$center - $width / 2}] [expr {$center + $width / 2}] $inst]
            }
        }
    }
    foreach net_name {VPWR VGND} {
        set net [$::o4_block findNet $net_name]
        set bterm [$::o4_block findBTerm $net_name]
        if { $bterm eq "NULL" } { set bterm [odb::dbBTerm_create $net $net_name] }
        # NOTE: the object form ([$net getSigType]) segfaults in OpenROAD 26.4;
        # the string form is fine (verified on the same database).
        odb::dbBTerm_setSigType $bterm [expr {$net_name eq $::env(VDD_NET) ? "POWER" : "GROUND"}]
        set swire [o4_swire $net]
        foreach xr [lsort -unique $final($net_name)] {
            lassign $xr x1 x2
            odb::dbSBox_create $swire $::o4_strap_layer $x1 $::o4_ymin $x2 $::o4_ymax $::o4_stripe_type
            # the pin is the strap: one rectangle from the bottom edge to the top
            set bpin [odb::dbBPin_create $bterm]
            odb::dbBox_create $bpin $::o4_strap_layer $x1 $::o4_ymin $x2 $::o4_ymax
            odb::dbBPin_setPlacementStatus $bpin FIRM
        }
        puts "\[INFO\] pdn_cfg.tcl: $net_name: [llength [lsort -unique $final($net_name)]] straps, y $::o4_ymin..$::o4_ymax dbu"
    }
}

# one special wire per power net, created on demand
proc o4_swire {net} {
    set name [$net getName]
    if { ![info exists ::o4_sWires($name)] } {
        set ::o4_sWires($name) [odb::dbSWire_create $net [odb::dbNet_getWireType $net]]
    }
    return $::o4_sWires($name)
}

# ---------------------------------------------------------------------------
# VDDARRAY stitch: its stripes stop short of one macro edge (the LEF has a
# Metal4 obstruction there), so they are stitched at the other edge into the
# rail area outside the macro.
# ---------------------------------------------------------------------------
proc o4_stitch_vddarray {} {
    set min_ext [expr {int($::O4_MIN_EXT_UM * $::o4_dbu)}]
    set ext [expr {int($::O4_EXT_UM * $::o4_dbu)}]
    set core [$::o4_block getCoreArea]
    set stitched 0
    foreach inst [o4_macros] {
        set bb [$inst getBBox]
        set best ""; set best_d -1
        foreach iterm [$inst getITerms] {
            if { [[$iterm getMTerm] getConstName] ne $::O4_VDDARRAY_PIN } { continue }
            foreach {x1 y1 x2 y2 it} [o4_pin_rects $iterm] {
                # only stripes that reach a macro edge can leave it
                if { $y1 > [$bb yMin] + $::O4_EDGE_DB && $y2 < [$bb yMax] - $::O4_EDGE_DB } { continue }
                set mid [expr {([$bb xMin] + [$bb xMax]) / 2}]
                set d [expr {abs(($x1 + $x2) / 2 - $mid)}]
                if { $best_d < 0 || $d < $best_d } { set best [list $x1 $y1 $x2 $y2 $it]; set best_d $d }
            }
        }
        if { $best eq "" } { error "pdn_cfg.tcl: [$inst getName] has no $::O4_VDDARRAY_PIN stripe at an edge" }
        lassign $best x1 y1 x2 y2 iterm
        set grow [expr {min($ext, $y1 - [$core yMin])}]
        if { $y1 <= [$bb yMin] + $::O4_EDGE_DB && $grow >= $min_ext } { set y1 [expr {$y1 - $grow}] }
        set grow [expr {min($ext, [$core yMax] - $y2)}]
        if { $y2 >= [$bb yMax] - $::O4_EDGE_DB && $grow >= $min_ext } { set y2 [expr {$y2 + $grow}] }
        set net [$iterm getNet]
        if { $net eq "NULL" } { error "pdn_cfg.tcl: [$inst getName]/$::O4_VDDARRAY_PIN is not connected to a power net" }
        odb::dbSBox_create [o4_swire $net] $::o4_strap_layer $x1 $y1 $x2 $y2 $::o4_stripe_type
        puts "\[INFO\] pdn_cfg.tcl: stitched [$inst getName]/$::O4_VDDARRAY_PIN -> [$net getName] \
                ([format %.2f [expr {$x1 / double($::o4_dbu)}]], [format %.2f [expr {$y1 / double($::o4_dbu)}]]) - \
                ([format %.2f [expr {$x2 / double($::o4_dbu)}]], [format %.2f [expr {$y2 / double($::o4_dbu)}]]) um"
        incr stitched
    }
    if { $stitched == 0 } { error "pdn_cfg.tcl: no instance matching $::O4_MACRO_PATTERN found" }
}

# ---------------------------------------------------------------------------
# No signal routing over the SRAMs on ::O4_BLOCK_LAYERS (see the header)
# ---------------------------------------------------------------------------
proc o4_block_routing {} {
    set tech [ord::get_db_tech]
    set blocked 0
    foreach inst [o4_macros] {
        set bb [$inst getBBox]
        foreach layer_name $::O4_BLOCK_LAYERS {
            set obs [odb::dbObstruction_create $::o4_block [$tech findLayer $layer_name] \
                [$bb xMin] [$bb yMin] [$bb xMax] [$bb yMax]]
            # the macro's own power stripes and the straps are power nets
            odb::dbObstruction_setExceptPGNetsObstruction $obs
            incr blocked
        }
        puts "\[INFO\] pdn_cfg.tcl: signal routing over [$inst getName] blocked on [join $::O4_BLOCK_LAYERS {, }]"
    }
    if { $blocked == 0 } { error "pdn_cfg.tcl: no instance matching $::O4_MACRO_PATTERN to block" }
}

# ---------------------------------------------------------------------------
# Pass 1: the stock grid, only to learn the strap positions and to obtain a
# dbWireShapeType value (the Tcl binding cannot build one).
# ---------------------------------------------------------------------------
o4_define_grid 1
pdngen
set ::o4_stripe_type ""
foreach net_name {VPWR VGND} {
    foreach sw [[[ord::get_db_block] findNet $net_name] getSWires] {
        foreach sb [$sw getWires] {
            if { $::o4_stripe_type eq "" } { set ::o4_stripe_type [$sb getWireShapeType] }
        }
    }
}
if { $::o4_stripe_type eq "" } { error "pdn_cfg.tcl: pass 1 produced no strap shape type" }
o4_harvest_straps
pdngen -ripup
array unset ::o4_sWires

# ---------------------------------------------------------------------------
# Final grid (no straps: they are drawn below) and the straps, pins, stitches
# and routing blockages; pdn.tcl's own pdngen call then builds the rails and
# the vias onto the straps.
# ---------------------------------------------------------------------------
o4_define_grid 0
o4_straps
o4_stitch_vddarray
o4_block_routing
