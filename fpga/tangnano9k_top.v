`default_nettype none
// SPDX-License-Identifier: Apache-2.0
// tangnano9k_top: board demo top for the Sipeed Tang Nano 9K (GW1NR-9).
//
// Runs protocol_emulator (-D FPGA selects sram_sp_fpga instead of the IHP
// macro wrapper) directly off the 27 MHz board oscillator, so BAUD_DIV is
// 27e6 / 115200 = 234 (115384 baud, +0.16% -> inside UART tolerance).
//
// Pins (Tang Nano 9K, GW1NR-LV9QN88PC6/I5):
//   clk   52  27 MHz oscillator
//   btn_n  4  button S1, active low reset
//   rx     18  FPGA_RX <- BL702 UART1 TX  (host -> chip: load frames)
//   tx     17  FPGA_TX -> BL702 UART1 RX  (chip -> host: sequencer out[0])
//   led0  10  LED0, active low: mirror of out[0] (flickers at 115200)
//
// out[0] is the demo pin (uart_hello drives uo_out[0]); out[15:8] and oe are
// unused on this board (no header wired in v1).
module tangnano9k_top (
    input  wire       clk,
    input  wire       btn_n,
    input  wire       rx,
    output wire       tx,
    output wire       led0
);
    // Reset: synchronise the active-low button into clk, release with a
    // 2-FF reset synchroniser.
    reg [1:0] btn_sync = 2'b00;
    reg [1:0] rst_sync = 2'b00;

    always @(posedge clk) begin
        btn_sync <= {btn_sync[0], btn_n};
        rst_sync <= {rst_sync[0], btn_sync[1] & btn_n};
    end

    wire rst_n = rst_sync[1];

    wire [15:0] out;
    wire [7:0]  oe;
    wire        loader_done, seq_running, seq_done;

    protocol_emulator #(.BAUD_DIV(16'd234)) u_core (
        .clk(clk), .rst_n(rst_n), .rxd(rx),
        .out(out), .oe(oe),
        .loader_done(loader_done), .seq_running(seq_running),
        .seq_done(seq_done)
    );

    assign tx = out[0];

    // LED0 mirrors out[0] (LED is active low).
    assign led0 = ~out[0];

    wire _unused = &{1'b0, out[15:1], oe, loader_done, seq_running,
                     seq_done, rst_sync[0]};

endmodule
`default_nettype wire
