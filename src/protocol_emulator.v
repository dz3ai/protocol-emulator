// SPDX-License-Identifier: Apache-2.0
// protocol_emulator: O4 top level (Direction B).
//
//   uart_rx -> loader -> [m1: SERV program+data | m2: sequencer schedule]
//   loader done releases SERV reset; SERV runs from m1 through serv_bus;
//   SERV programs COUNT and pulses START through the MMIO window; the
//   sequencer plays m2 onto the pins with cycle-accurate timing.
//
// Memory port ownership (power-cycle reloads - competition rules accept
// volatile designs):
//   m1: loader until done, then serv_bus (CPU)
//   m2: loader until done, then sequencer (reads only)
//
// Pins follow the TinyTapeout convention at the wrapper level:
//   out = {uio_out[7:0], uo_out[7:0]}, oe = uio_oe[7:0]
// ui[8] are inputs only (CPU GPIO) and are not touched here (v1).
//
// Clock: TinyTapeout default 50MHz (CLOCK_PERIOD 20ns) -> 115200 baud is
// 434 cycles/bit. BAUD_DIV is a parameter so simulation can run fast.
module protocol_emulator #(
    parameter [15:0] BAUD_DIV = 16'd434   // 50e6 / 115200
) (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        rxd,
    output wire [15:0] out,
    output wire [7:0]  oe,
    output wire        loader_done,
    output wire        seq_running,
    output wire        seq_done
);

    // ---------------------------------------------------------------- UART
    wire [7:0]  rx_data;
    wire        rx_done, rx_err;

    uart_rx #(.BDW(16)) u_rx (
        .clk(clk), .rst_n(rst_n), .baud_div(BAUD_DIV), .rxd(rxd),
        .rx_data(rx_data), .rx_done(rx_done), .rx_err(rx_err), .busy()
    );

    // --------------------------------------------------------------- loader
    wire        ld_m1_cs, ld_m2_cs, ld_we, ld_active;
    wire [9:0]  ld_addr;
    wire [31:0] ld_wdata;
    wire [3:0]  ld_wbe;

    loader u_loader (
        .clk(clk), .rst_n(rst_n),
        .rx_data(rx_data), .rx_done(rx_done), .rx_err(rx_err),
        .m1_cs(ld_m1_cs), .m2_cs(ld_m2_cs), .we(ld_we),
        .addr(ld_addr), .wdata(ld_wdata), .wbe(ld_wbe),
        .done(loader_done), .active(ld_active)
    );

    // ----------------------------------------------------------------- SERV
    wire serv_rst_n = rst_n & loader_done;

    wire [31:0] cpu_ibus_adr, cpu_ibus_rdt;
    wire        cpu_ibus_cyc, cpu_ibus_ack;
    wire [31:0] cpu_dbus_adr, cpu_dbus_dat, cpu_dbus_rdt;
    wire [3:0]  cpu_dbus_sel;
    wire        cpu_dbus_we, cpu_dbus_cyc, cpu_dbus_ack;

    serv_rf_top #(
        .W(4), .COMPRESSED(0), .RESET_STRATEGY("MINI"), .RESET_PC(32'h0),
        .WITH_CSR(0)
    ) u_cpu (
        .clk(clk), .i_rst(~serv_rst_n), .i_timer_irq(1'b0),
        .o_ibus_adr(cpu_ibus_adr), .o_ibus_cyc(cpu_ibus_cyc),
        .i_ibus_rdt(cpu_ibus_rdt), .i_ibus_ack(cpu_ibus_ack),
        .o_dbus_adr(cpu_dbus_adr), .o_dbus_dat(cpu_dbus_dat),
        .o_dbus_sel(cpu_dbus_sel), .o_dbus_we(cpu_dbus_we),
        .o_dbus_cyc(cpu_dbus_cyc),
        .i_dbus_rdt(cpu_dbus_rdt), .i_dbus_ack(cpu_dbus_ack),
        .o_ext_rs1(), .o_ext_rs2(), .o_ext_funct3(),
        .i_ext_rd(32'h0), .i_ext_ready(1'b1), .o_mdu_valid()
    );

    // -------------------------------------------------------------- serv_bus
    wire        bus_cs, bus_we, bus_re;
    wire [9:0]  bus_addr;
    wire [31:0] bus_wdata, m1_rdata;
    wire [3:0]  bus_wbe;
    wire        mmio_stb, mmio_we, mmio_rding;
    wire [31:0] mmio_adr, mmio_dat, mmio_rdata;
    wire [3:0]  mmio_sel;

    serv_bus u_bus (
        .clk(clk),
        .ibus_adr(cpu_ibus_adr), .ibus_cyc(cpu_ibus_cyc),
        .ibus_rdt(cpu_ibus_rdt), .ibus_ack(cpu_ibus_ack),
        .dbus_adr(cpu_dbus_adr), .dbus_dat(cpu_dbus_dat),
        .dbus_sel(cpu_dbus_sel), .dbus_we(cpu_dbus_we),
        .dbus_cyc(cpu_dbus_cyc),
        .dbus_rdt(cpu_dbus_rdt), .dbus_ack(cpu_dbus_ack),
        .cs(bus_cs), .we(bus_we), .re(bus_re), .addr(bus_addr),
        .wdata(bus_wdata), .wbe(bus_wbe), .rdata(m1_rdata),
        .mmio_stb(mmio_stb), .mmio_we(mmio_we), .mmio_adr(mmio_adr),
        .mmio_dat(mmio_dat), .mmio_sel(mmio_sel), .mmio_rding(mmio_rding),
        .mmio_rdata(mmio_rdata)
    );

    // ----------------------------------------------------------------- MMIO
    wire [9:0]  seq_count;
    wire        seq_start;

    seq_mmio u_mmio (
        .clk(clk), .rst_n(rst_n),
        .stb(mmio_stb), .we(mmio_we), .adr(mmio_adr), .dat(mmio_dat),
        .rdata(mmio_rdata), .count(seq_count), .start(seq_start),
        .running(seq_running), .done(seq_done)
    );

    // ------------------------------------------------------------ sequencer
    wire        seq_cs, seq_re;
    wire [9:0]  seq_addr;
    wire [31:0] m2_rdata;

    sequencer #(.TW(32), .OW(16), .OEW(8), .IW(9)) u_seq (
        .clk(clk), .rst_n(rst_n), .start(seq_start), .count(seq_count),
        .running(seq_running), .done(seq_done),
        .cs(seq_cs), .re(seq_re), .addr(seq_addr), .rdata(m2_rdata),
        .out(out), .oe(oe)
    );

    // ------------------------------------------------------- SRAM port muxes
    wire m1_cs   = loader_done ? bus_cs  : ld_m1_cs;
    wire m1_we   = loader_done ? bus_we  : ld_we;
    wire m1_re   = loader_done ? bus_re  : 1'b0;
    wire [9:0]  m1_addr   = loader_done ? bus_addr  : ld_addr;
    wire [31:0] m1_wdata  = loader_done ? bus_wdata : ld_wdata;
    wire [3:0]  m1_wbe    = loader_done ? bus_wbe   : ld_wbe;

    wire m2_cs   = loader_done ? seq_cs  : ld_m2_cs;
    wire m2_we   = loader_done ? 1'b0    : ld_we;
    wire m2_re   = loader_done ? seq_re  : 1'b0;
    wire [9:0]  m2_addr   = loader_done ? seq_addr  : ld_addr;
    wire [31:0] m2_wdata  = ld_wdata;
    wire [3:0]  m2_wbe    = ld_wbe;

`ifdef FPGA
    // Board demo (Tang Nano 9K): inferred block RAM, same cycle contract.
    sram_sp_fpga u_m1 (
        .clk(clk), .cs(m1_cs), .we(m1_we), .re(m1_re), .addr(m1_addr),
        .wdata(m1_wdata), .wbe(m1_wbe), .rdata(m1_rdata)
    );

    sram_sp_fpga u_m2 (
        .clk(clk), .cs(m2_cs), .we(m2_we), .re(m2_re), .addr(m2_addr),
        .wdata(m2_wdata), .wbe(m2_wbe), .rdata(m2_rdata)
    );
`else
    sram_sp_wrapper u_m1 (
        .clk(clk), .cs(m1_cs), .we(m1_we), .re(m1_re), .addr(m1_addr),
        .wdata(m1_wdata), .wbe(m1_wbe), .rdata(m1_rdata)
    );

    sram_sp_wrapper u_m2 (
        .clk(clk), .cs(m2_cs), .we(m2_we), .re(m2_re), .addr(m2_addr),
        .wdata(m2_wdata), .wbe(m2_wbe), .rdata(m2_rdata)
    );
`endif

endmodule
