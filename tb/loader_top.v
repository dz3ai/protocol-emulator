`timescale 1ns/1ps
// SPDX-License-Identifier: Apache-2.0
// loader_top: TB-only toplevel - uart_rx + loader with the memory port
// exposed for the cocotb testbench.
module loader_top (
    input  wire        clk,
    input  wire        rst_n,
    input  wire [15:0] baud_div,
    input  wire        rxd,
    output wire [7:0]  rx_data_dbg,
    output wire        rx_err_dbg,
    output wire        m1_cs,
    output wire        m2_cs,
    output wire        we,
    output wire [9:0]  addr,
    output wire [31:0] wdata,
    output wire [3:0]  wbe,
    output wire        done,
    output wire        active
);

    wire rx_done;

    uart_rx #(.BDW(16)) u_rx (
        .clk      (clk),
        .rst_n    (rst_n),
        .baud_div (baud_div),
        .rxd      (rxd),
        .rx_data  (rx_data_dbg),
        .rx_done  (rx_done),
        .rx_err   (rx_err_dbg),
        .busy     ()
    );

    loader u_loader (
        .clk     (clk),
        .rst_n   (rst_n),
        .rx_data (rx_data_dbg),
        .rx_done (rx_done),
        .rx_err  (rx_err_dbg),
        .m1_cs   (m1_cs),
        .m2_cs   (m2_cs),
        .we      (we),
        .addr    (addr),
        .wdata   (wdata),
        .wbe     (wbe),
        .done    (done),
        .active  (active)
    );

`ifdef LOADER_DBG
    initial $monitor("MON t=%0t rxd=%b rx_done=%b rx_err=%b rx_data=%h st=%0d done=%b active=%b mcnt=%0d",
                     $time, rxd, rx_done, rx_err_dbg, rx_data_dbg, u_loader.st, done, active, u_loader.mcnt);
    initial begin
        $dumpfile("loader_dbg.vcd");
        $dumpvars(0, loader_top);
    end
`endif

endmodule
