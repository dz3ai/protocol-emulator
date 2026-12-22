// SPDX-License-Identifier: Apache-2.0
// pe_top: TB toplevel for the end-to-end test - the real protocol_emulator
// core (both SRAM macros behind sram_sp_wrapper) with a fast baud for sim.
module pe_top #(
    parameter [15:0] BAUD_DIV = 32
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

    protocol_emulator #(.BAUD_DIV(BAUD_DIV)) dut (
        .clk(clk), .rst_n(rst_n), .rxd(rxd),
        .out(out), .oe(oe),
        .loader_done(loader_done),
        .seq_running(seq_running), .seq_done(seq_done)
    );

endmodule
