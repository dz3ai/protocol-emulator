// SPDX-License-Identifier: Apache-2.0
// serv_bus_top: TB-only toplevel for the serv_bus unit tests - wires the bus
// to the wrapper + PDK behavioral SRAM so rdata is real, and exposes the
// memory-side routing outputs for cycle-exact TB checks.
module serv_bus_top (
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
    // exposed routing (for TB routing checks)
    output wire        cs,
    output wire        we,
    output wire        re,
    output wire [9:0]  addr,
    output wire [31:0] wdata,
    output wire [3:0]  wbe
);

    wire [31:0] rdata;
    wire        mmio_stb, mmio_we;
    wire [31:0] mmio_adr, mmio_dat;
    wire [3:0]  mmio_sel;
    wire        mmio_rding;

    serv_bus u_bus (
        .clk      (clk),
        .ibus_adr (ibus_adr),
        .ibus_cyc (ibus_cyc),
        .ibus_rdt (ibus_rdt),
        .ibus_ack (ibus_ack),
        .dbus_adr (dbus_adr),
        .dbus_dat (dbus_dat),
        .dbus_sel (dbus_sel),
        .dbus_we  (dbus_we),
        .dbus_cyc (dbus_cyc),
        .dbus_rdt (dbus_rdt),
        .dbus_ack (dbus_ack),
        .cs       (cs),
        .we       (we),
        .re       (re),
        .addr     (addr),
        .wdata    (wdata),
        .wbe      (wbe),
        .rdata    (rdata),
        .mmio_stb   (mmio_stb),
        .mmio_we    (mmio_we),
        .mmio_adr   (mmio_adr),
        .mmio_dat   (mmio_dat),
        .mmio_sel   (mmio_sel),
        .mmio_rding (mmio_rding),
        .mmio_rdata (32'h0)
    );

    sram_sp_wrapper u_wrapper (
        .clk  (clk),
        .cs   (cs),
        .we   (we),
        .re   (re),
        .addr (addr),
        .wdata(wdata),
        .wbe  (wbe),
        .rdata(rdata)
    );

endmodule
