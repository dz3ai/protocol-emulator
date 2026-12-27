// SPDX-License-Identifier: Apache-2.0
// sram_sp_fpga: FPGA stand-in for sram_sp_wrapper (same ports, same cycle
// contract), used by the Tang Nano 9K board demo (protocol_emulator with
// `ifdef FPGA). Not part of the ASIC flow (info.yaml sources are unchanged).
//
// Contract (identical to the IHP macro adapter, see tb/test_sram_sp_wrapper.py):
//   * cs&we        : byte-masked write (wbe = 4 byte lanes)
//   * cs&!we&re    : read, result valid one cycle later (registered)
//   * cs&we&re     : write-through - dout next cycle = masked merged data
//   * otherwise    : dout holds its last value
//
// Shape: 1024 x 32b as four 1024 x 8b lane arrays so yosys infers block RAM
// (Gowin BSRAM) with per-lane write enable; each lane is 8 Kbit, 4 lanes =
// 32 Kbit per macro, two macros = 64 Kbit.
module sram_sp_fpga (
    input  wire        clk,
    input  wire        cs,
    input  wire        we,
    input  wire        re,
    input  wire [9:0]  addr,
    input  wire [31:0] wdata,
    input  wire [3:0]  wbe,
    output wire [31:0] rdata
);

    genvar g;
    generate
        for (g = 0; g < 4; g = g + 1) begin : g_lane
            reg [7:0] mem [0:1023];
            reg [7:0] rd;

            always @(posedge clk) begin
                if (cs && we && wbe[g])
                    mem[addr] <= wdata[8*g +: 8];
                if (cs && re) begin
                    if (we && wbe[g])
                        rd <= wdata[8*g +: 8];   // write-through lane
                    else
                        rd <= mem[addr];
                end
            end

            assign rdata[8*g +: 8] = rd;
        end
    endgenerate

endmodule
