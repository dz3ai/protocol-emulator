`timescale 1ns/1ps
// SPDX-License-Identifier: Apache-2.0
// loader: boot-time UART -> SRAM loader (O4 W2 item 3).
//
// Protocol (o4-rtl-plan.md §4, v1.2): several frames per power-up,
//   [start16 = 0xC0DE][addr32][len16][data x len]  (repeat per block)
//   [end16 = 0xD0F0]                               (last -> done)
// bytes arrive LSB-byte-first over uart_rx (115200). The start magic lets
// the FSM resync on any garbage (phantom bytes after a framing error are
// simply skipped); the distinct end magic gates done so one load can carry
// both the SERV program (m1 @0x0000) and the schedule (m2 @0x1000) before
// the memory ports switch over.
//
// Every data byte is written to SRAM immediately as a single-lane write
// (wbe = 1<<lane): bandwidth is a non-issue at 115200 (one byte per ~7500
// clk @60MHz) and this avoids word-assembly/alignment constraints.
//
// Address map (frame addr32, byte-addressed):
//   bit 12     = macro select (0 -> m1 program SRAM, 1 -> m2 schedule SRAM)
//   bits 11:2  = word index inside the macro
//   bits 1:0   = byte lane
//   bits 31:13 ignored (v1)
// One frame carries both the SERV program (m1 @0x0000) and the sequencer
// schedule (m2 @0x1000) - the W2 "loader vs MMIO" decision.
//
// Bus ownership: loader holds the memory port until the end magic verifies
// (done=1); SERV reset is released by the top level on done.
//
// Write timing: m*_cs/we/addr/wdata/wbe are registered and pulse for
// exactly one clk, coinciding with (rx_done + 2 cycles).
module loader (
    input  wire        clk,
    input  wire        rst_n,
    // uart_rx interface
    input  wire [7:0]  rx_data,
    input  wire        rx_done,     // 1-clk pulse, valid byte
    input  wire        rx_err,      // 1-clk pulse, framing error
    // memory write channel
    output reg         m1_cs,       // program SRAM chip select
    output reg         m2_cs,       // schedule SRAM chip select
    output reg         we,
    output reg  [9:0]  addr,        // word index inside the selected macro
    output reg  [31:0] wdata,
    output reg  [3:0]  wbe,
    // status
    output reg         done,        // frame verified -> release SERV reset
    output reg         active       // loader owns the memory port
);

    localparam [2:0] S_SYNC  = 3'd0,
                     S_ADDR  = 3'd1,
                     S_LEN   = 3'd2,
                     S_DATA  = 3'd3,
                     S_END   = 3'd4;

    localparam [7:0] MAGIC0 = 8'hC0,     // start
                     MAGIC1 = 8'hDE,
                     END0   = 8'hD0,     // end of load
                     END1   = 8'hF0;

    reg [2:0]  st;
    reg [1:0]  hcnt;        // header bytes consumed (0-3)
    reg [31:0] addr_reg;    // frame start byte address
    reg [15:0] len_reg;
    reg [15:0] byte_cnt;    // data bytes received so far
    reg [12:0] ba;          // current byte address (bit12=macro, 11:0=byte)
    reg [1:0]  mcnt;        // magic bytes matched in the current scan

    wire [1:0] lane = ba[1:0];

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            st <= S_SYNC; hcnt <= 0; mcnt <= 0;
            addr_reg <= 0; len_reg <= 0; byte_cnt <= 0; ba <= 0;
            done <= 0;
            m1_cs <= 0; m2_cs <= 0; we <= 0;
            addr <= 0; wdata <= 0; wbe <= 0;
        end else begin
            m1_cs <= 0; m2_cs <= 0; we <= 0;      // write pulses are 1 clk
            if (rx_err) begin
                // framing error: drop everything, resync on the start magic
                st <= (st == S_SYNC) ? S_SYNC : S_SYNC;
                hcnt <= 0; mcnt <= 0; byte_cnt <= 0;
            end else if (rx_done) begin
                case (st)
                    S_SYNC: begin                 // scan for the start magic
                        if (rx_data == MAGIC0)
                            mcnt <= 2'd1;
                        else if (mcnt == 2'd1 && rx_data == MAGIC1) begin
                            st   <= S_ADDR;
                            hcnt <= 2'd0;
                            mcnt <= 2'd0;         // don't leak into S_END
                        end else if (rx_data == MAGIC0) begin
                            mcnt <= 2'd1;         // C0 C0 ... stays armed
                        end else
                            mcnt <= 2'd0;
                    end
                    S_ADDR: begin
                        addr_reg[hcnt*8 +: 8] <= rx_data;
                        if (hcnt == 2'd3) begin
                            st   <= S_LEN;
                            hcnt <= 2'd0;
                            ba   <= addr_reg[12:0];
                        end else
                            hcnt <= hcnt + 1;
                    end
                    S_LEN: begin
                        len_reg[hcnt*8 +: 8] <= rx_data;
                        if (hcnt == 2'd1) begin
                            hcnt     <= 2'd0;
                            byte_cnt <= 16'd0;
                            st       <= (len_reg == 16'h0) ? S_END : S_DATA;
                        end else
                            hcnt <= hcnt + 1;
                    end
                    S_DATA: begin
                        m1_cs <= ~ba[12];
                        m2_cs <=  ba[12];
                        we    <= 1'b1;
                        addr  <= ba[11:2];
                        wbe   <= 1'b1 << lane;
                        wdata <= {4{rx_data}};
                        byte_cnt <= byte_cnt + 1;
                        ba       <= ba + 1;
                        if (byte_cnt + 1 == len_reg)
                            st <= S_END;
                    end
                    S_END: begin
                        // after a block: D0 F0 ends the load, C0 DE starts
                        // another block, anything else is skipped
                        if (mcnt == 2'd0) begin
                            if (rx_data == END0)
                                mcnt <= 2'd1;
                            else begin
                                st   <= S_SYNC;
                                mcnt <= (rx_data == MAGIC0);
                            end
                        end else begin
                            if (rx_data == END1)
                                done <= 1'b1;
                            st   <= S_SYNC;
                            hcnt <= 2'd0;
                            mcnt <= (rx_data == MAGIC0);
                        end
                    end
                    default: st <= S_SYNC;
                endcase
            end
        end
    end

    // loader owns the port from the start magic until done
    assign active = !done & (st != S_SYNC);

`ifdef LOADER_DBG
    always @(posedge clk)
        if (rx_done | rx_err)
            $display("LDG t=%0t rx_done=%b rx_err=%b data=%h st=%0d mcnt=%0d byte_cnt=%0d",
                     $time, rx_done, rx_err, rx_data, st, mcnt, byte_cnt);
`endif

endmodule
