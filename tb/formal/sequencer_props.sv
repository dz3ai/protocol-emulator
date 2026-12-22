// SPDX-License-Identifier: Apache-2.0
// sequencer_props: formal wrapper - THE flagship proof of O4.
//
// Theorem: for every legal schedule table (T_0 >= 4, T_{i+1} >= T_i + 4,
// no wrap) and every count in [1, MAXN], the pins carry entry i during
// every cycle c with T_i <= c < T_{i+1} (and hold the last entry after).
// Stated as an equivalence against an independent spec model:
//   spec_idx = #{ i < run_count : T_i <= spec_cycle },  pins = entry[spec_idx-1]
//
// Harness constraints (yosys 0.71 / slang frontend, from verif-template):
//   - no SVA temporal operators -> shadow registers + clocked immediate
//     assert/assume/cover; no hierarchical refs -> ports only (the spec
//     model lives beside the DUT in this wrapper).
//
// The DUT is parameterized down to a tiny configuration (TW=8, OW=4, OEW=2,
// IW=2) so abc pdr can close the proof; the control structure is identical
// to the production 32/16/8/9 configuration.
//
// Memory: symbolic and CONSTANT (anyconst per word) - the loader wrote the
// table before start; the top level keeps other masters off macro 2 while
// running (asserted below as "no reads when not running").
module sequencer_props #(
    parameter TW   = 8,       // timestamp / cycle width
    parameter OW   = 4,       // out pins
    parameter OEW  = 2,       // oe pins
    parameter IW   = 2,       // entry index width
    parameter MAXN = 4        // max entries in the proof
) (
    input logic        clk,
    input logic        rst_n,
    input logic        start,
    input logic [9:0]  count
);

    // ---- symbolic, constant schedule memory
    wire [TW-1:0] mem [0:2*MAXN-1];
    genvar gi;
    generate
        for (gi = 0; gi < 2*MAXN; gi = gi + 1) begin : g_mem
            (* anyconst *) reg [TW-1:0] c;
            assign mem[gi] = c;
        end
    endgenerate

    // ---- SRAM read port model (sram_sp_wrapper / macro semantics: 1-cycle)
    logic         cs, re;
    logic [IW:0]  addr;
    logic [31:0]  rdata, rdata_r;
    logic         running, done;
    logic [OW-1:0]  out;
    logic [OEW-1:0] oe;
    // formal-only pipeline visibility
    logic [IW-1:0]  dbg_fidx;
    logic           dbg_have_next;
    logic [1:0]     dbg_st;
    logic [TW-1:0]  dbg_cycle;
    logic [TW-1:0]  dbg_nxt_T;
    logic [31:0]    dbg_nxt_data;

    always @(posedge clk)
        if (cs && re) rdata_r <= (addr < 2*MAXN) ? {24'd0, mem[addr]} : 32'h0;
    assign rdata = rdata_r;

    sequencer #(.TW(TW), .OW(OW), .OEW(OEW), .IW(IW)) dut (
        .clk(clk), .rst_n(rst_n), .start(start), .count(count),
        .running(running), .done(done),
        .cs(cs), .re(re), .addr(addr), .rdata(rdata),
        .out(out), .oe(oe),
        .dbg_fidx(dbg_fidx), .dbg_have_next(dbg_have_next), .dbg_st(dbg_st),
        .dbg_cycle(dbg_cycle), .dbg_nxt_T(dbg_nxt_T), .dbg_nxt_data(dbg_nxt_data)
    );

    // ---- spec model: time base mirrors "cycles since start"
    logic [TW-1:0] spec_cycle;
    logic [OW-1:0] spec_out;
    logic [OEW-1:0] spec_oe;
    logic [9:0]   spec_idx;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)                 spec_cycle <= 0;
        else if (start && !running) spec_cycle <= 0;
        else if (running)           spec_cycle <= spec_cycle + 1;
    end

    // the count the current/last run was started with
    logic [9:0] run_count;
    always @(posedge clk or negedge rst_n)
        if (!rst_n)                 run_count <= 0;
        else if (start && !running) run_count <= count;

    always @(*) begin
        spec_idx = 0;
        for (int i = 0; i < MAXN; i = i + 1)
            if (i < run_count && spec_cycle >= mem[2*i])
                spec_idx = i + 1;
        if (spec_idx == 0) begin
            spec_out = '0;
            spec_oe  = '0;
        end else begin
            spec_out = mem[2*spec_idx-1][OW-1:0];
            spec_oe  = mem[2*spec_idx-1][OW+OEW-1:OW];
        end
    end

    // ---- environment assumptions
    // time 0 is a reset cycle (otherwise the free initial state makes any
    // output assertion vacuously violable)
    initial assume(!rst_n);

    logic [9:0] count_r;
    always @(posedge clk or negedge rst_n)
        if (!rst_n) count_r <= 0;
        else        count_r <= count;

    logic [TW:0] t_cur, t_nxt;      // wide helpers for the spacing law
    always @(*) begin
        if (start && !running) assume(count >= 1 && count <= MAXN);
        if (rst_n && running)  assume(count == count_r);  // stable while running
        assume(mem[0] >= 4);                              // reachable first entry
        for (int j = 0; j < MAXN; j = j + 1) begin
            if (j + 1 < run_count) begin
                t_cur = {1'b0, mem[2*j]};
                t_nxt = {1'b0, mem[2*(j+1)]};
                assume(t_nxt >= t_cur + 4);               // min spacing, no wrap
            end
        end
    end

    // ---- the theorem + structural safety
    always @(posedge clk) begin
        if (rst_n) begin
            assert(out == spec_out);
            assert(oe  == spec_oe);
            if (done) assert(spec_idx == run_count);      // all entries played
            assert(!(running && done));
            if (!running) assert(!cs);                    // port released when idle
            assert(run_count <= MAXN);                   // latched count is legal
        end
    end

    // ---- strengthening lemmas (inductive): tie the pipeline to the table
    //  L0: while running, DUT time == spec time
    //  L1: the fetched entry is exactly table[fidx] (T once latched in S_HOLD,
    //      data once have_next)
    //  L2: while running, the fetched/due index is the spec's next index
    //  L3: while running a fetch is always either done or in flight
    always @(posedge clk) begin
        if (rst_n) begin
            if (running) begin
                assert(dbg_cycle == spec_cycle);
                assert({(10-IW)'d0, dbg_fidx} == spec_idx);
                // exact phase/data relation: ready iff idle-waiting
                assert(dbg_have_next == (dbg_st == 2'd0));
                assert(count == run_count);            // the run's count, held
                assert(run_count >= 1);                 // a run has >= 1 entry
                assert({(10-IW)'d0, dbg_fidx} + 1 <= count);  // fetch stays in table
            end
            if (running && (dbg_st == 2'd3 || dbg_st == 2'd0))
                assert(dbg_nxt_T == mem[2*dbg_fidx]);
            if (dbg_have_next)
                assert(dbg_nxt_data == {24'd0, mem[2*dbg_fidx+1]});
        end
    end

    //  L4: pipeline lead time - the fetch phase is always far enough ahead
    //      of the due timestamp (FT:+4 FD:+3 HOLD:+2 ready-waiting:+1);
    //      this is what excludes "fetch in flight but T already due"
    always @(posedge clk) begin
        if (rst_n && running) begin
            case (dbg_st)
                2'd1: assert({1'b0, mem[2*dbg_fidx]} >= {1'b0, dbg_cycle} + 4);
                2'd2: assert({1'b0, mem[2*dbg_fidx]} >= {1'b0, dbg_cycle} + 3);
                2'd3: assert({1'b0, dbg_nxt_T}      >= {1'b0, dbg_cycle} + 2);
                default: if (dbg_have_next)
                    assert({1'b0, dbg_nxt_T} >= {1'b0, dbg_cycle} + 1);
            endcase
        end
    end

    //  L6: read-model coherence - the model's data register mirrors the word
    //      the pipeline phase just read (makes L1 inductive from mid-fetch)
    always @(posedge clk) begin
        if (rst_n && running) begin
            if (dbg_st == 2'd2) assert(rdata_r == {24'd0, mem[2*dbg_fidx]});
            if (dbg_st == 2'd3) assert(rdata_r == {24'd0, mem[2*dbg_fidx+1]});
        end
    end

    //  L8: idle consistency - the only reachable idle states are "fresh"
    //      (after reset: everything zero) or "finished" (done, time held)
    always @(posedge clk) begin
        if (rst_n && !running) begin
            if (done) begin
                assert(dbg_cycle == spec_cycle);
            end else begin
                assert(dbg_cycle == 0 && spec_cycle == 0);
                assert(out == '0 && oe == '0);
                assert(run_count == 0);
            end
        end
    end

    // ---- covers (anti-vacuity)
    always @(posedge clk) begin
        if (rst_n) begin
            cover(done);
            cover(running && spec_idx == 2);              // multi-entry mid-run
            cover(done && run_count == MAXN);             // full-size schedule
        end
    end

endmodule
