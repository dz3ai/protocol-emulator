`default_nettype none
// SPDX-License-Identifier: Apache-2.0
// tangnano20k_top: board demo top for the Sipeed Tang Nano 20K (GW2AR-18C).
//
// Same structure as tangnano9k_top; board differences:
//   clk   4   27 MHz oscillator  (9K: 52)
//   btn_n 88  button S1 — ACTIVE HIGH on 20K (inverted here for active-low reset)
//   rx    70  FPGA_RX <- BL616 USB-UART  (9K: 18)
//   tx    69  FPGA_TX -> BL616 USB-UART  (9K: 17)
//   led0  15  LED0, active low           (9K: 10)
//
// BAUD_DIV = 27e6 / 115200 = 234 (115384 baud, +0.16%) — same as 9K.
module tangnano20k_top (
    input  wire       clk,
    input  wire       btn_n,   // S1, active high on this board -> invert below
    input  wire       rx,
    output wire       tx,
    output wire       led0
);
    reg [1:0] btn_sync = 2'b00;
    reg [1:0] rst_sync = 2'b00;

    always @(posedge clk) begin
        btn_sync <= {btn_sync[0], ~btn_n};   // board button is active high
        rst_sync <= {rst_sync[0], btn_sync[1] & ~btn_n};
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
    assign led0 = ~out[0];

    wire _unused = &{1'b0, out[15:1], oe, loader_done, seq_running,
                     seq_done, rst_sync[0]};

endmodule
`default_nettype wire
