// SPDX-License-Identifier: Apache-2.0
// serv_bus: multiplexes SERV's ibus/dbus onto the single sram_sp_wrapper port
// (macro 1 = unified program+data, 4KB = 1024 x 32b words).
//
// Protocol facts this module relies on (verified against serv f200eb2 source):
//   * SERV never raises ibus_cyc and dbus_cyc simultaneously (serial core);
//     servile_arbiter.v documents the same invariant. We still give ibus
//     static priority and gate dbus we/ack defensively.
//   * dbus_cyc is combinational and HELD HIGH until the ack is consumed ->
//     a naive "ack_r <= grant" would double-ack (serv_state would re-pulse
//     rf_rreq). Acks here are self-suppressing registers: one pulse per
//     request, never asserted two cycles in a row.
//   * Cost: a held-cyc back-to-back ibus fetch waits out one suppressed
//     cycle (~1 bubble per fetch; negligible next to SERV's ~30-cycle
//     serial instructions at W=4).
//   * SERV addresses are byte addresses -> word index = adr[11:2].
//     Requires word-aligned access base (COMPRESSED=0; serv_aligner handles
//     misalignment when enabled).
//   * Request held in cycle k is sampled at the cycle-k posedge; ack + rdt
//     are valid in cycle k+1 (1-cycle sync SRAM).
module serv_bus (
    input  wire        clk,
    // instruction bus
    input  wire [31:0] ibus_adr,
    input  wire        ibus_cyc,
    output wire [31:0] ibus_rdt,
    output wire        ibus_ack,
    // data bus
    input  wire [31:0] dbus_adr,
    input  wire [31:0] dbus_dat,
    input  wire [3:0]  dbus_sel,
    input  wire        dbus_we,
    input  wire        dbus_cyc,
    output wire [31:0] dbus_rdt,
    output wire        dbus_ack,
    // sram_sp_wrapper simple port
    output wire        cs,
    output wire        we,
    output wire        re,
    output wire [9:0]  addr,
    output wire [31:0] wdata,
    output wire [3:0]  wbe,
    input  wire [31:0] rdata
);

    wire ibus_prio  = ibus_cyc;                    // static ibus priority
    wire dbus_grant = dbus_cyc & !ibus_prio;

    assign cs    = ibus_prio | dbus_grant;
    assign we    = dbus_grant & dbus_we;
    assign re    = cs & !we;                       // fetches and loads read
    assign addr  = ibus_prio ? ibus_adr[11:2] : dbus_adr[11:2];
    assign wdata = dbus_dat;
    assign wbe   = dbus_grant ? dbus_sel : 4'h0;

    // Self-suppressing single-pulse acks.
    reg ibus_ack_r, dbus_ack_r;
    always @(posedge clk) begin
        ibus_ack_r <= ibus_prio  & !ibus_ack_r;
        dbus_ack_r <= dbus_grant & !dbus_ack_r;
    end

    assign ibus_ack = ibus_ack_r;
    assign dbus_ack = dbus_ack_r;
    assign ibus_rdt = rdata;
    assign dbus_rdt = rdata;

endmodule
