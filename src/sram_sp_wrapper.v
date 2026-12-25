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

    // Macro-boundary buffers: OpenROAD's resizer does not insert buffers on
    // nets that touch a hard macro, so the byte-mask (driven by one weak
    // o21ai gate for both macros) and the read-data bus (driven by the
    // macro's internal output driver over a long wire) would keep their
    // slew/capacitance violations forever. One buffer per macro pin breaks
    // the macro-connected nets apart and the resizer handles the rest.
    wire [31:0] bm;            // explicit net: iverilog needs it before the generate
    wire [31:0] dout_in;
    wire [31:0] bm_in  = {{8{wbe[3]}}, {8{wbe[2]}}, {8{wbe[1]}}, {8{wbe[0]}}};
    genvar gi;
    generate
        for (gi = 0; gi < 32; gi = gi + 1) begin : g_bm
            sg13cmos5l_buf_1 u_bm_buf (.A(bm_in[gi]), .X(bm[gi]));
        end
    endgenerate

    genvar gj;
    generate
        for (gj = 0; gj < 32; gj = gj + 1) begin : g_rd
            sg13cmos5l_buf_2 u_rd_buf (.A(dout_in[gj]), .X(rdata[gj]));
        end
    endgenerate

    RM_IHPSG13_1P_1024x32_c2_bm_bist u_macro (
        .A_CLK      (clk),
        .A_MEN      (cs),
        .A_WEN      (we),
        .A_REN      (re),
        .A_ADDR     (addr),
        .A_DIN      (wdata),
        .A_DLY      (1'b1),
        .A_DOUT     (dout_in),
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
