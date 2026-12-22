// SPDX-License-Identifier: Apache-2.0
// sequencer: hardware pin-timing engine (O4 Direction B core).
//
// Plays a schedule table from the schedule SRAM (macro 2): entry i =
//   word 2i   : T_i[TW-1:0]                     absolute cycle timestamp
//   word 2i+1 : {flags, oe[OEW-1:0], out[OW-1:0]}   out = {uio_out, uo_out}
//
// Semantics (o4-rtl-plan.md §3, frozen 2026-12-19):
//   * during cycle T_i (cycle register == T_i) the pins carry entry i
//   * COUNT termination (count input); after the last entry the pins HOLD
//     and done asserts. flags reserved (v1 plays once, no LOOP/END)
//   * comparator is >= : a late fetch still drives at the first chance
//   * prefetch pipeline: while entry i is driven, entry i+1 is fetched
//     (2 single-port reads + 1-cycle SRAM latency = 4 cycles), so a legal
//     schedule needs T_0 >= 4 and T_{i+1} >= T_i + 4
//   * ui[8] are inputs only (CPU GPIO); the sequencer never reads them
//   * the schedule port is owned exclusively while running (top level keeps
//     the loader/CPU off macro 2 until done)
//
// Widths are parameters so the formal proof can run the same RTL on a tiny
// configuration (TW=8, OW=4, OEW=2, IW=2); production = 32/16/8/9.
//
// SRAM read port contract = sram_sp_wrapper (cs/re/addr combinational here,
// rdata registered, valid one cycle after the request cycle).
module sequencer #(
    parameter TW  = 32,          // timestamp / cycle counter width
    parameter OW  = 16,          // out pins
    parameter OEW = 8,           // oe pins
    parameter IW  = 9            // entry index width (addr = {fidx, word})
) (
    input  wire          clk,
    input  wire          rst_n,
    // control (MMIO regs live in the top level)
    input  wire          start,    // 1-clk pulse: begin playback
    input  wire [9:0]    count,    // number of entries, >= 1, stable while running
    output reg           running,
    output reg           done,
    // schedule SRAM read port (macro 2)
    output wire          cs,
    output wire          re,
    output wire [IW:0]   addr,     // 2*fidx + word
    input  wire [31:0]   rdata,
    // pins
    output reg  [OW-1:0] out,
    output reg  [OEW-1:0] oe
`ifdef FORMAL
    ,// formal-only visibility of the fetch pipeline (no logic)
    output wire [IW-1:0]  dbg_fidx,
    output wire           dbg_have_next,
    output wire [1:0]     dbg_st,
    output wire [TW-1:0]  dbg_cycle,
    output wire [TW-1:0]  dbg_nxt_T,
    output wire [31:0]    dbg_nxt_data
`endif
);

    localparam [1:0] S_IDLE = 2'd0,   // waiting for cycle >= nxt_T
                     S_FT   = 2'd1,   // fetching T   (addr = 2*fidx)
                     S_FD   = 2'd2,   // fetching data (addr = 2*fidx+1)
                     S_HOLD = 2'd3;   // data arrives this cycle

    reg [1:0]       st;
    reg [TW-1:0]    cycle;
    reg [IW-1:0]    fidx;         // index of the entry being fetched / driven next
    reg [TW-1:0]    nxt_T;
    reg [31:0]      nxt_data;
    reg             have_next;

`ifdef FORMAL
    assign dbg_fidx      = fidx;
    assign dbg_have_next = have_next;
    assign dbg_st        = st;
    assign dbg_cycle     = cycle;
    assign dbg_nxt_T     = nxt_T;
    assign dbg_nxt_data  = nxt_data;
`endif

    assign cs   = (st == S_FT) || (st == S_FD);
    assign re   = cs;
    assign addr = {fidx, (st == S_FD)};

    // cycle being entered, one bit wider than the timestamp
    wire [TW:0] entering = {1'b0, cycle} + 1'b1;
    wire [TW:0] nxt_Tx  = {1'b0, nxt_T};

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            st <= S_IDLE; cycle <= 0; fidx <= 0; have_next <= 0;
            running <= 0; done <= 0; out <= 0; oe <= 0;
            nxt_T <= 0; nxt_data <= 0;
        end else if (start && !running) begin
            st <= S_FT; cycle <= 0; fidx <= 0; have_next <= 0;
            running <= 1; done <= 0; out <= 0; oe <= 0;
        end else if (running) begin
            cycle <= cycle + 1;
            case (st)
                S_FT:   st <= S_FD;
                S_FD:   begin nxt_T <= rdata[TW-1:0]; st <= S_HOLD; end
                S_HOLD: begin nxt_data <= rdata; have_next <= 1; st <= S_IDLE; end
                default: ;                      // S_IDLE: waiting for T
            endcase
            if (have_next && (entering >= nxt_Tx)) begin
                out <= nxt_data[OW-1:0];
                oe  <= nxt_data[OW+OEW-1:OW];
                have_next <= 0;
                if ({1'b0, fidx} + 1 == {1'b0, count[IW:0]}) begin
                    running <= 0; done <= 1; st <= S_IDLE;
                end else begin
                    fidx <= fidx + 1; st <= S_FT;   // prefetch next entry
                end
            end
        end
    end

endmodule
