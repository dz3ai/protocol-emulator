// SPDX-License-Identifier: Apache-2.0
// seq_mmio: sequencer control registers behind the serv_bus MMIO window.
//
//   0x8000_0000  SEQ_CTRL   W: bits [9:0] = COUNT (entries, >= 1)
//                           R: {done[11], running[10], count[9:0]}
//   0x8000_0004  SEQ_START  W: any write -> 1-clk start pulse
//
// The write strobe (mmio_stb) is combinational in the request cycle, i.e.
// the same posedge the SRAM would sample - consistent with the ack the CPU
// sees one cycle later. count must stay stable while running (the CPU
// contract in o4-rtl-plan.md §3.6; the sequencer is proven under it).
module seq_mmio (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        stb,
    input  wire        we,
    input  wire [31:0] adr,
    input  wire [31:0] dat,
    output wire [31:0] rdata,
    output reg  [9:0]  count,
    output reg         start,      // 1-clk pulse
    input  wire        running,
    input  wire        done
);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            count <= 10'd0;
            start <= 1'b0;
        end else begin
            start <= 1'b0;
            if (stb && we) begin
                if (adr[7:2] == 6'h00)      count <= dat[9:0];
                else if (adr[7:2] == 6'h01) start  <= 1'b1;
            end
        end
    end

    assign rdata = {20'd0, done, running, count};

endmodule
