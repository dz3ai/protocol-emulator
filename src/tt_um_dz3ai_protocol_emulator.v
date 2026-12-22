// SPDX-License-Identifier: Apache-2.0
// TinyTapeout top: protocol emulator (O4, Jane Street protocol emulator
// competition). Wraps protocol_emulator (UART loader -> SERV -> sequencer).
//
// Pins:
//   ui[0]    UART RX, 115200 8N1 from the board (load program + schedule)
//   uo[7:0]  sequencer out[7:0]   (uo_out)
//   uio[7:0] sequencer out[15:8]  (uio_out), direction from uio_oe
//   ui[7:1], uio_in[7:0], ena     unused in v1 (ui are inputs only)
//
// Power-up: the loader owns both SRAMs until the end magic arrives, then
// SERV starts; the program starts the sequencer through MMIO.
module tt_um_dz3ai_protocol_emulator (
    input  wire [7:0] ui_in,
    output wire [7:0] uo_out,
    input  wire [7:0] uio_in,
    output wire [7:0] uio_out,
    output wire [7:0] uio_oe,
    input  wire       ena,
    input  wire       clk,
    input  wire       rst_n
);
    wire [15:0] out;

    protocol_emulator #(
        .BAUD_DIV(16'd434)          // 50 MHz / 115200
    ) u_core (
        .clk         (clk),
        .rst_n       (rst_n),
        .rxd         (ui_in[0]),
        .out         (out),
        .oe          (uio_oe),
        .loader_done (),
        .seq_running (),
        .seq_done    ()
    );

    assign uo_out  = out[7:0];
    assign uio_out = out[15:8];

    // List all unused inputs to prevent lint warnings
    wire _unused = &{ena, ui_in[7:1], uio_in[7:0], 1'b0};

endmodule
