// SPDX-License-Identifier: Apache-2.0
// sequencer_top: TB-only toplevel - sequencer (production widths) with a
// behavioral schedule SRAM (1-cycle registered read = macro semantics) and
// a preload port.
module sequencer_top (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        start,
    input  wire [9:0]  count,
    output wire        running,
    output wire        done,
    output wire [15:0] out,
    output wire [7:0]  oe,
    // test-only preload
    input  wire        pre_we,
    input  wire [9:0]  pre_addr,
    input  wire [31:0] pre_wdata
);

    wire        cs, re;
    wire [9:0]  addr;
    reg  [31:0] rdata;
    reg  [31:0] mem [0:1023];

    // macro semantics: registered read one cycle after the request
    always @(posedge clk) begin
        if (cs && re) rdata <= mem[addr];
        if (pre_we)   mem[pre_addr] <= pre_wdata;
    end

    sequencer #(.TW(32), .OW(16), .OEW(8), .IW(9)) dut (
        .clk(clk), .rst_n(rst_n), .start(start), .count(count),
        .running(running), .done(done),
        .cs(cs), .re(re), .addr(addr), .rdata(rdata),
        .out(out), .oe(oe)
    );

endmodule
