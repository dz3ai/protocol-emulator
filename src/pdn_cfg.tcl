# SPDX-License-Identifier: Apache-2.0
# Custom PDN configuration for the two RM_IHPSG13_1P_1024x32 SRAM macros.
#
# Why this file exists (O4, TinyTapeout IHP27a / ihp-sg13cmos5l):
#
#  * TinyTapeout allows a project to use Metal1..Metal4 only; TopMetal1 is
#    reserved for the chip-level grid (tt-support-tools tech.py, and the
#    precheck rejects TopMetal1 shapes).
#  * The SRAM's power pins are full-height Metal4 stripes. With no usable
#    layer above Metal4 they can only be connected by overlapping Metal4 of
#    the same net.
#  * pdngen (OpenROAD 26.4) never lets a generated strap overlap a macro
#    pin: the pins are obstructions for the core grid, and straps of a
#    macro ("instance") grid are discarded as floating unless a via joins
#    them to another layer. LibreLane's default macro grid only adds a
#    Metal4-TopMetal1 via rule, which has nothing to connect to when
#    PDN_MULTILAYER=0 -> "does not contain any shapes or vias" (PDN-0233).
#
# So the macro pins are stitched to the core grid with pre-existing
# special-net shapes, which pdngen does connect to:
#
#   pass 1   the stock core grid, generated and then ripped up again just to
#            obtain a dbWireShapeType value (the Tcl binding cannot build one)
#   stitch   for every SRAM instance, one Metal4 rectangle per power pin
#            (VDD, VDDARRAY, VSS), copied from that pin's LEF rectangle and
#            extended straight out of the macro past the rows that were cut
#            around it
#   pass 2   pdn.tcl's own pdngen call: core grid + vias between the stitches
#            and the stdcell rails they cross -> every pin is on the grid
#
# The rectangles stay exactly on pin metal inside the macro (same layer, same
# net, so they merge with it and add no geometry), and only extend into free
# core area outside it. VDDARRAY is a separate pin of the macro and needs its
# own stitch; its rectangles stop short of the macro's bottom edge, where the
# LEF has an obstruction, so they are only extended at the other edge.
#
# The file also blocks signal routing on Metal4 over each SRAM. The abstract
# LEF leaves the gaps between the Metal4 power stripes open, so the routers
# treat them as free tracks and the detailed router ends up with thousands of
# shorts against the stripes. A routing blockage (invisible to the power grid
# checker, unlike an LEF obstruction) closes them.
#
# Floorplan rule that goes with it: all signal pins of the SRAM are on one
# edge (the LEF's bottom edge), so the macros are flipped (FS) and kept at the
# bottom of the tile with that edge facing the open core; facing the 26 um
# strip along the tile edge they cannot escape.
#
# Derived from librelane's scripts/openroad/common/pdn_cfg.tcl (Apache-2.0),
# for the PDN_MULTILAYER=0 / no-core-ring configuration TinyTapeout uses.

source $::env(SCRIPTS_DIR)/openroad/common/io.tcl
source $::env(SCRIPTS_DIR)/openroad/common/set_global_connections.tcl

if { $::env(PDN_MULTILAYER) == 1 || $::env(PDN_CORE_RING) == 1 } {
    error "pdn_cfg.tcl supports PDN_MULTILAYER=0 and PDN_CORE_RING=0 only"
}

# ---------------------------------------------------------------------------
# Voltage domain and core grid: as in librelane's default configuration.
# ---------------------------------------------------------------------------
set_global_connections

set secondary []
foreach vdd $::env(VDD_NETS) gnd $::env(GND_NETS) {
    if { $vdd != $::env(VDD_NET)} {
        lappend secondary $vdd
        set db_net [[ord::get_db_block] findNet $vdd]
        if {$db_net == "NULL"} {
            set net [odb::dbNet_create [ord::get_db_block] $vdd]
            $net setSpecial
            $net setSigType "POWER"
        }
    }
    if { $gnd != $::env(GND_NET)} {
        lappend secondary $gnd
        set db_net [[ord::get_db_block] findNet $gnd]
        if {$db_net == "NULL"} {
            set net [odb::dbNet_create [ord::get_db_block] $gnd]
            $net setSpecial
            $net setSigType "GROUND"
        }
    }
}
set_voltage_domain -name CORE -power $::env(VDD_NET) -ground $::env(GND_NET) \
    -secondary_power $secondary

set arg_list [list]
if { $::env(PDN_ENABLE_PINS) } {
    lappend arg_list -pins "$::env(PDN_VERTICAL_LAYER)"
}
define_pdn_grid \
    -name stdcell_grid \
    -starts_with POWER \
    -voltage_domain CORE \
    {*}$arg_list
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

if { $::env(PDN_ENABLE_RAILS) == 1 } {
    add_pdn_stripe \
        -grid stdcell_grid \
        -layer $::env(PDN_RAIL_LAYER) \
        -width $::env(PDN_RAIL_WIDTH) \
        -followpins
    add_pdn_connect \
        -grid stdcell_grid \
        -layers "$::env(PDN_RAIL_LAYER) $::env(PDN_VERTICAL_LAYER)"
}

# ---------------------------------------------------------------------------
# SRAM stitches
#
# pdn.tcl sources this file inside read_pdn_cfg, so shared values live in the
# global (::) namespace rather than in that procedure's local frame.
# ---------------------------------------------------------------------------
set ::O4_MACRO_PATTERN "RM_IHPSG13_*"      ;# macro masters that get stitches
set ::O4_PINS {VDD VDDARRAY VSS}           ;# power pins (LEF names, see macros/)
set ::O4_EXT_UM 20.0                       ;# how far a stitch leaves the macro
set ::O4_MIN_EXT_UM 8.0                    ;# ... but only if this much still fits inside the core
set ::O4_EDGE_DB 1                         ;# dbu tolerance for "touches the edge"
set ::O4_BLOCK_LAYERS {Metal4}             ;# no signal routing over the macro on these layers

# {x1 y1 x2 y2} of a pin's rectangles on $layer, in master coordinates
proc o4_pin_boxes {iterm layer} {
    set boxes {}
    foreach mpin [[$iterm getMTerm] getMPins] {
        foreach box [$mpin getGeometry] {
            if {[$box getTechLayer] == $layer} {
                lappend boxes [list [$box xMin] [$box yMin] [$box xMax] [$box yMax]]
            }
        }
    }
    return $boxes
}

# Full-height rectangle nearest the centre; else rectangle nearest the centre
proc o4_pick {boxes height center} {
    set best ""
    foreach b $boxes {
        lassign $b x1 y1 x2 y2
        set full [expr {($y2 - $y1) >= $height - 1}]
        set d [expr {abs(($x1 + $x2) / 2 - $center)}]
        if { $best eq "" || ($full && !$best_full) || ($full == $best_full && $d < $best_d)} {
            set best $b
            set best_full $full
            set best_d $d
        }
    }
    return $best
}

# Rectangle nearest to $anchor on that side of it (left: x2 <= anchor,
# right: x1 >= anchor); the centre pick when there is none
proc o4_side {boxes side anchor height center} {
    set best ""
    foreach b $boxes {
        lassign $b x1 y1 x2 y2
        if { $side eq "left" } {
            set ok [expr {$x2 <= $anchor}]
            set d [expr {$anchor - $x2}]
        } else {
            set ok [expr {$x1 >= $anchor}]
            set d [expr {$x1 - $anchor}]
        }
        if { $ok && ($best eq "" || $d < $best_d)} {
            set best $b
            set best_d $d
        }
    }
    if { $best eq "" } { return [o4_pick $boxes $height $center] }
    return $best
}

# one special wire per power net, created on demand
proc o4_swire {net} {
    set name [$net getName]
    if { ![info exists ::o4_sWires($name)] } {
        set ::o4_sWires($name) [odb::dbSWire_create $net [odb::dbNet_getWireType $net]]
    }
    return $::o4_sWires($name)
}

# Rectangle in master coordinates -> placed rectangle. $ox,$oy is the lower
# left corner of the placed instance (ODB's bounding box, so mirrored
# orientations need no offset handling). The four orientations that keep the
# axes are supported; the quarter turns are refused.
proc o4_place {orient ox oy width height rect} {
    lassign $rect x1 y1 x2 y2
    switch -- $orient {
        N  { return [list [expr {$ox + $x1}] [expr {$oy + $y1}] [expr {$ox + $x2}] [expr {$oy + $y2}]] }
        FS { return [list [expr {$ox + $x1}] [expr {$oy + $height - $y2}] [expr {$ox + $x2}] [expr {$oy + $height - $y1}]] }
        FN { return [list [expr {$ox + $width - $x2}] [expr {$oy + $y1}] [expr {$ox + $width - $x1}] [expr {$oy + $y2}]] }
        S  { return [list [expr {$ox + $width - $x2}] [expr {$oy + $height - $y2}] [expr {$ox + $width - $x1}] [expr {$oy + $height - $y1}]] }
    }
    error "pdn_cfg.tcl: stitches support N, S, FN and FS macros, not $orient"
}

# No signal routing over the SRAMs on ::O4_BLOCK_LAYERS (see the header)
proc o4_block_routing {block} {
    set tech [ord::get_db_tech]
    set blocked 0
    foreach inst [$block getInsts] {
        if { ![string match $::O4_MACRO_PATTERN [[$inst getMaster] getName]] } { continue }
        set bb [$inst getBBox]
        foreach layer_name $::O4_BLOCK_LAYERS {
            set obs [odb::dbObstruction_create $block [$tech findLayer $layer_name] \
                [$bb xMin] [$bb yMin] [$bb xMax] [$bb yMax]]
            # the macro's own power stripes and the stitches are power nets
            odb::dbObstruction_setExceptPGNetsObstruction $obs
            incr blocked
        }
        puts "\[INFO\] pdn_cfg.tcl: signal routing over [$inst getName] blocked on [join $::O4_BLOCK_LAYERS {, }]"
    }
    if { $blocked == 0 } { error "pdn_cfg.tcl: no instance matching $::O4_MACRO_PATTERN to block" }
}

proc o4_stitch {block} {
    set layer [[ord::get_db_tech] findLayer $::env(PDN_VERTICAL_LAYER)]
    set u [ord::microns_to_dbu 1.0]
    set ext [expr {int($::O4_EXT_UM * $u)}]
    set min_ext [expr {int($::O4_MIN_EXT_UM * $u)}]
    set core [$block getCoreArea]
    set stitched 0
    foreach inst [$block getInsts] {
        set master [$inst getMaster]
        if { ![string match $::O4_MACRO_PATTERN [$master getName]] } { continue }
        # ODB reports the geometry names; LEF names are used below
        switch -- [$inst getOrient] {
            R0   { set orient N }
            MX   { set orient FS }
            MY   { set orient FN }
            R180 { set orient S }
            default { error "pdn_cfg.tcl: stitches support N, S, FN and FS macros, [$inst getName] is [$inst getOrient]" }
        }
        set bb [$inst getBBox]
        set ox [$bb xMin]
        set oy [$bb yMin]
        set width [$master getWidth]
        set height [$master getHeight]
        set center [expr {$width / 2}]

        # pin name -> {iterm, rectangles on the strap layer}
        array unset pin
        foreach iterm [$inst getITerms] {
            set name [[$iterm getMTerm] getConstName]
            if { [lsearch -exact $::O4_PINS $name] >= 0 } {
                set pin($name) [list $iterm [o4_pin_boxes $iterm $layer]]
            }
        }
        foreach name {VDD VSS} {
            if { ![info exists pin($name)] || [llength [lindex $pin($name) 1]] == 0 } {
                error "pdn_cfg.tcl: [$inst getName] has no $name rectangle on $::env(PDN_VERTICAL_LAYER)"
            }
        }

        # VDD anchors the group; VDDARRAY takes the column left of it and VSS
        # the column right of it, so the three stitches stay close together
        lassign [o4_pick [lindex $pin(VDD) 1] $height $center] vx1 vy1 vx2 vy2
        set rel(VDD) [list $vx1 $vy1 $vx2 $vy2]
        set rel(VSS) [o4_side [lindex $pin(VSS) 1] right $vx2 $height $center]
        if { [info exists pin(VDDARRAY)] && [llength [lindex $pin(VDDARRAY) 1]] } {
            set rel(VDDARRAY) [o4_side [lindex $pin(VDDARRAY) 1] left $vx1 $height $center]
        }

        foreach name [lsort [array names rel]] {
            lassign $pin($name) iterm
            lassign [o4_place $orient $ox $oy $width $height $rel($name)] x1 y1 x2 y2
            # leave the macro where the rectangle reaches its edge, as far as
            # the core allows (rails to connect to exist only inside the core)
            set grow [expr {min($ext, $y1 - [$core yMin])}]
            if { $y1 <= $oy + $::O4_EDGE_DB && $grow >= $min_ext } { set y1 [expr {$y1 - $grow}] }
            set grow [expr {min($ext, [$core yMax] - $y2)}]
            if { $y2 >= $oy + $height - $::O4_EDGE_DB && $grow >= $min_ext } { set y2 [expr {$y2 + $grow}] }
            set net [$iterm getNet]
            if { $net eq "NULL" } {
                error "pdn_cfg.tcl: [$inst getName]/$name is not connected to a power net"
            }
            odb::dbSBox_create [o4_swire $net] $layer $x1 $y1 $x2 $y2 $::o4_stripe_type
            puts "\[INFO\] pdn_cfg.tcl: stitched [$inst getName]/$name -> [$net getName] \
                    ([format %.2f [expr {$x1 / double($u)}]], [format %.2f [expr {$y1 / double($u)}]]) - ([format %.2f [expr {$x2 / double($u)}]], [format %.2f [expr {$y2 / double($u)}]]) um"
            incr stitched
        }
    }
    if { $stitched == 0 } { error "pdn_cfg.tcl: no instance matching $::O4_MACRO_PATTERN found" }
}

# ---- pass 1: only to harvest a dbWireShapeType from the generated straps --
pdngen
set ::o4_stripe_type ""
foreach net_name [list $::env(VDD_NET) $::env(GND_NET)] {
    foreach sw [[[ord::get_db_block] findNet $net_name] getSWires] {
        foreach sb [$sw getWires] {
            if { $::o4_stripe_type eq "" } { set ::o4_stripe_type [$sb getWireShapeType] }
        }
    }
}
if { $::o4_stripe_type eq "" } { error "pdn_cfg.tcl: pass 1 produced no strap shape type" }
pdngen -ripup

# ---- no signal routing over the SRAMs, then the stitches; pdn.tcl's own
# ---- pdngen call builds the grid around them ----
o4_block_routing [ord::get_db_block]
o4_stitch [ord::get_db_block]
