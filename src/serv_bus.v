// SPDX-License-Identifier: Apache-2.0
// serv_bus: multiplexes SERV's ibus/dbus onto the single sram_sp_wrapper port
// (macro 1 = unified program+data, 4KB = 1024 x 32b words) with an MMIO
// window for the sequencer control registers.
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
//
// MMIO window: adr[31:28] == 4'h8 (0x8000_0000+). A granted dbus access in
// the window is NOT forwarded to the SRAM; the top level performs the write
// on mmio_stb (combinational, same cycle as the request) and supplies
// mmio_rdata, which is routed to the CPU during the ack cycle (mmio_rding).
// The ack timing is identical to the SRAM path.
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
    input  wire [31:0] rdata,
    // MMIO window
    output wire        mmio_stb,     // granted dbus access hits MMIO this cycle
    output wire        mmio_we,
    output wire [31:0] mmio_adr,
    output wire [31:0] mmio_dat,
    output wire [3:0]  mmio_sel,
    output reg         mmio_rding,   // ack cycle of an MMIO read
    input  wire [31:0] mmio_rdata
);

    wire ibus_prio  = ibus_cyc;                    // static ibus priority
    wire dbus_grant = dbus_cyc & !ibus_prio;
    wire mmio_hit   = dbus_grant & (dbus_adr[31:28] == 4'h8);

    assign cs    = ibus_prio | (dbus_grant & !mmio_hit);
    assign we    = dbus_grant & dbus_we & !mmio_hit;
    assign re    = cs & !we;                       // fetches and loads read
    assign addr  = ibus_prio ? ibus_adr[11:2] : dbus_adr[11:2];
    assign wdata = dbus_dat;
    assign wbe   = dbus_grant ? dbus_sel : 4'h0;

    assign mmio_stb = mmio_hit;
    assign mmio_we  = mmio_hit & dbus_we;
    assign mmio_adr = dbus_adr;
    assign mmio_dat = dbus_dat;
    assign mmio_sel = dbus_sel;

    // Self-suppressing single-pulse acks.
    reg ibus_ack_r, dbus_ack_r;
    always @(posedge clk) begin
        ibus_ack_r <= ibus_prio  & !ibus_ack_r;
        dbus_ack_r <= dbus_grant & !dbus_ack_r;
        mmio_rding <= mmio_hit   & !dbus_we;
    end

    assign ibus_ack = ibus_ack_r;
    assign dbus_ack = dbus_ack_r;
    assign ibus_rdt = rdata;
    assign dbus_rdt = mmio_rding ? mmio_rdata : rdata;

endmodule
