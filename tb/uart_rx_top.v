// SPDX-License-Identifier: Apache-2.0
// uart_rx isolation TB.
module uart_rx_top (
    input  wire        clk,
    input  wire        rst_n,
    input  wire [15:0] baud_div,
    input  wire        rxd,
    output wire [7:0]  rx_data,
    output wire        rx_done,
    output wire        rx_err
);
    uart_rx #(.BDW(16)) dut (
        .clk(clk), .rst_n(rst_n), .baud_div(baud_div), .rxd(rxd),
        .rx_data(rx_data), .rx_done(rx_done), .rx_err(rx_err), .busy()
    );
endmodule
