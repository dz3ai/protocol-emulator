// SPDX-License-Identifier: Apache-2.0
// serv_smoke_top: TB-ONLY toplevel wiring the real SERV core + serv_bus +
// sram_sp_wrapper (+ PDK behavioral model in simulation). Never synthesized
// (not in info.yaml sources).
//
// The 'preload' mux lets the cocotb testbench own the SRAM port while SERV is
// held in reset (serv_state gates o_ibus_cyc with !i_rst, so the real bus is
// idle then): program load before reset release, and result readback after
// the program reaches its self-loop.
module serv_smoke_top (
    input  wire        clk,
    input  wire        rst,
    // test-only direct SRAM access (mux selects these when preload=1)
    input  wire        preload,
    input  wire        pre_cs,
    input  wire        pre_we,
    input  wire        pre_re,
    input  wire [9:0]  pre_addr,
    input  wire [31:0] pre_wdata,
    input  wire [3:0]  pre_wbe,
    output wire [31:0] pre_rdata,
    // observation
    output wire [31:0] o_ibus_adr,
    output wire        o_ibus_cyc
);

    wire        b_cs, b_we, b_re;
    wire [9:0]  b_addr;
    wire [31:0] b_wdata;
    wire [3:0]  b_wbe;
    wire [31:0] b_rdata;

    // muxed SRAM port (explicitly declared - implicit scalars would truncate
    // the 32-bit lanes to their LSBs)
    wire        cs, we, re;
    wire [9:0]  addr;
    wire [31:0] wdata;
    wire [3:0]  wbe;

    wire [31:0] cpu_ibus_adr, cpu_ibus_rdt;
    wire        cpu_ibus_cyc, cpu_ibus_ack;
    wire [31:0] cpu_dbus_adr, cpu_dbus_dat, cpu_dbus_rdt;
    wire [3:0]  cpu_dbus_sel;
    wire        cpu_dbus_we, cpu_dbus_cyc, cpu_dbus_ack;

    serv_rf_top #(
        .W(4),
        .COMPRESSED(0),
        .RESET_STRATEGY("MINI"),
        .RESET_PC(32'h0),
        .WITH_CSR(0)
    ) u_cpu (
        .clk         (clk),
        .i_rst       (rst),
        .i_timer_irq (1'b0),
        .o_ibus_adr  (cpu_ibus_adr),
        .o_ibus_cyc  (cpu_ibus_cyc),
        .i_ibus_rdt  (cpu_ibus_rdt),
        .i_ibus_ack  (cpu_ibus_ack),
        .o_dbus_adr  (cpu_dbus_adr),
        .o_dbus_dat  (cpu_dbus_dat),
        .o_dbus_sel  (cpu_dbus_sel),
        .o_dbus_we   (cpu_dbus_we),
        .o_dbus_cyc  (cpu_dbus_cyc),
        .i_dbus_rdt  (cpu_dbus_rdt),
        .i_dbus_ack  (cpu_dbus_ack),
        .o_ext_rs1   (),
        .o_ext_rs2   (),
        .o_ext_funct3(),
        .i_ext_rd    (32'h0),
        .i_ext_ready (1'b1),
        .o_mdu_valid ()
    );

    serv_bus u_bus (
        .clk      (clk),
        .ibus_adr (cpu_ibus_adr),
        .ibus_cyc (cpu_ibus_cyc),
        .ibus_rdt (cpu_ibus_rdt),
        .ibus_ack (cpu_ibus_ack),
        .dbus_adr (cpu_dbus_adr),
        .dbus_dat (cpu_dbus_dat),
        .dbus_sel (cpu_dbus_sel),
        .dbus_we  (cpu_dbus_we),
        .dbus_cyc (cpu_dbus_cyc),
        .dbus_rdt (cpu_dbus_rdt),
        .dbus_ack (cpu_dbus_ack),
        .cs       (b_cs),
        .we       (b_we),
        .re       (b_re),
        .addr     (b_addr),
        .wdata    (b_wdata),
        .wbe      (b_wbe),
        .rdata    (b_rdata),
        .mmio_stb   (),
        .mmio_we    (),
        .mmio_adr   (),
        .mmio_dat   (),
        .mmio_sel   (),
        .mmio_rding (),
        .mmio_rdata (32'h0)
    );

    // test-only mux: TB owns the SRAM port while SERV is reset/idle
    assign cs    = preload ? pre_cs   : b_cs;
    assign we    = preload ? pre_we   : b_we;
    assign re    = preload ? pre_re   : b_re;
    assign addr  = preload ? pre_addr : b_addr;
    assign wdata = preload ? pre_wdata: b_wdata;
    assign wbe   = preload ? pre_wbe  : b_wbe;

    sram_sp_wrapper u_wrapper (
        .clk  (clk),
        .cs   (cs),
        .we   (we),
        .re   (re),
        .addr (addr),
        .wdata(wdata),
        .wbe  (wbe),
        .rdata(b_rdata)
    );

    assign pre_rdata  = b_rdata;
    assign o_ibus_adr = cpu_ibus_adr;
    assign o_ibus_cyc = cpu_ibus_cyc;

endmodule
