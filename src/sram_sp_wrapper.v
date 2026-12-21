// SPDX-License-Identifier: Apache-2.0
// sram_sp_wrapper: design-side adapter for the IHP sg13cmos5l single-port SRAM
// macro RM_IHPSG13_1P_1024x32_c2_bm_bist (1024 x 32b, byte-maskable).
//
// Raw macro quirks handled here:
//   * MEN/WEN/REN active-high; BM is a 32-bit bit-level write mask (wbe[3:0]
//     expanded to byte lanes here)
//   * A_DLY must be tied 1'b1 (enforced by the macro's simulation checks)
//   * BIST port group tied off (A_BIST_EN=0 keeps the functional port active)
//
// Timing contract (from RM_IHPSG13_1P_core_behavioral_bm_bist.v, verified in
// tb/test_sram_sp_wrapper.py):
//   * read latency exactly 1 cycle (A_DOUT is registered inside the macro)
//   * rdata holds its last value while idle
//   * cs&we&re in the same cycle -> write-through: rdata next cycle = the
//     masked merged data (not the pre-write value)
//
// NOTE: not yet in info.yaml source list - W3 integration wires this up.
module sram_sp_wrapper (
    input  wire        clk,
    input  wire        cs,     // chip select (memory enable)
    input  wire        we,     // write enable
    input  wire        re,     // read enable
    input  wire [9:0]  addr,
    input  wire [31:0] wdata,
    input  wire [3:0]  wbe,    // byte write enables
    output wire [31:0] rdata
);

    wire [31:0] bm = {
        {8{wbe[3]}}, {8{wbe[2]}}, {8{wbe[1]}}, {8{wbe[0]}}
    };

    RM_IHPSG13_1P_1024x32_c2_bm_bist u_macro (
        .A_CLK      (clk),
        .A_MEN      (cs),
        .A_WEN      (we),
        .A_REN      (re),
        .A_ADDR     (addr),
        .A_DIN      (wdata),
        .A_DLY      (1'b1),
        .A_DOUT     (rdata),
        .A_BM       (bm),
        .A_BIST_CLK (1'b0),
        .A_BIST_EN  (1'b0),
        .A_BIST_MEN (1'b0),
        .A_BIST_WEN (1'b0),
        .A_BIST_REN (1'b0),
        .A_BIST_ADDR(10'h0),
        .A_BIST_DIN (32'h0),
        .A_BIST_BM  (32'h0)
    );

endmodule
