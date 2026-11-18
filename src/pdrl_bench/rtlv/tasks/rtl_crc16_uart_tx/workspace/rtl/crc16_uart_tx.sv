// crc16_uart_tx: CRC-16/CCITT-FALSE + UART TX streaming. See specs/crc16_uart_tx_spec.md.
// Skeleton: implement the body. Keep this exact module name, parameter and port list.
// Extra source files, if any, go next to this one under rtl/.
module crc16_uart_tx #(
    parameter CLK_PER_BIT = 8
) (
    input  logic       clk,
    input  logic       rst_n,
    input  logic       in_valid,
    output logic       in_ready,
    input  logic [7:0] in_data,
    input  logic       flush,
    output logic       tx,
    output logic       busy
);
    // TODO: implement
endmodule
