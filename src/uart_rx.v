`timescale 1ns/1ps
// UART RX for openchips Phase 2B (cocotb DUT). Plain Verilog-2001.
// 2-FF synchronizer + mid-bit sampling: half-bit after start edge, then
// one full baud_div per sample. 8 data bits LSB first + stop check.
module uart_rx #(parameter BDW = 16) (
    input  wire           clk,
    input  wire           rst_n,
    input  wire [BDW-1:0] baud_div,  // clk cycles per bit
    input  wire           rxd,       // idle high
    output reg  [7:0]     rx_data,
    output reg            rx_done,   // 1-clk pulse, valid data
    output reg            rx_err,    // 1-clk pulse, stop bit not high
    output wire           busy
);
    reg rxd_m, rxd_s;
    always @(posedge clk) begin
        rxd_m <= rxd;
        rxd_s <= rxd_m;
    end

    // st: 0=idle, 1=to mid-start, 2=data samples, 3=to mid-stop
    reg  [1:0]     st;
    reg  [BDW-1:0] cnt;
    reg  [3:0]     n;   // data bit index 0..7
    reg  [7:0]     sh;

    assign busy = (st != 2'd0);
    wire [BDW-1:0] half = baud_div >> 1;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            st      <= 2'd0;
            cnt     <= {BDW{1'b0}};
            n       <= 4'd0;
            sh      <= 8'd0;
            rx_data <= 8'd0;
            rx_done <= 1'b0;
            rx_err  <= 1'b0;
        end else begin
            rx_done <= 1'b0;
            rx_err  <= 1'b0;
            case (st)
                2'd0: begin  // idle: wait for falling edge
                    cnt <= {BDW{1'b0}};
                    if (!rxd_s) st <= 2'd1;
                end
                2'd1: begin  // run to mid-start bit, verify still low
                    if (cnt == half - 1) begin
                        cnt <= {BDW{1'b0}};
                        if (!rxd_s) begin
                            st <= 2'd2;
                            n  <= 4'd0;
                            sh <= 8'd0;
                        end else begin
                            st <= 2'd0;   // glitch, abort
                        end
                    end else begin
                        cnt <= cnt + 1'b1;
                    end
                end
                2'd2: begin  // sample 8 data bits, one per baud_div
                    if (cnt == baud_div - 1) begin
                        cnt <= {BDW{1'b0}};
                        sh  <= {rxd_s, sh[7:1]};   // LSB-first assembly
                        if (n == 4'd7) st <= 2'd3;
                        n   <= n + 4'd1;
                    end else begin
                        cnt <= cnt + 1'b1;
                    end
                end
                2'd3: begin  // run one full bit from mid-bit7 -> mid-stop
                    if (cnt == baud_div - 1) begin
                        cnt <= {BDW{1'b0}};
                        st  <= 2'd0;
                        if (rxd_s) begin
                            rx_data <= sh;
                            rx_done <= 1'b1;
                        end else begin
                            rx_err <= 1'b1;   // framing error
                        end
                    end else begin
                        cnt <= cnt + 1'b1;
                    end
                end
                default: st <= 2'd0;
            endcase
        end
    end
endmodule