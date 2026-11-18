# crc16_uart_tx specification

A byte-stream CRC-16/CCITT-FALSE engine feeding a UART transmitter. Data bytes
are transmitted as they are accepted; on `flush` the two CRC bytes of the
message are transmitted (high byte first) and the CRC restarts for the next
message.

## Interface (fixed: see the skeleton `rtl/crc16_uart_tx.sv`)

| signal   | dir | width | description |
|----------|-----|-------|-------------|
| clk      | in  | 1     | clock |
| rst_n    | in  | 1     | asynchronous active-low reset |
| in_valid | in  | 1     | input byte valid |
| in_ready | out | 1     | high when a new byte can be accepted (idle) |
| in_data  | in  | 8     | input byte |
| flush    | in  | 1     | end of message: transmit the 2 CRC bytes |
| tx       | out | 1     | UART line (idle high) |
| busy     | out | 1     | any activity (accepting, serializing or flushing) |

## Parameters

- `CLK_PER_BIT` (default 8): UART bit cell width in clocks.

## Behaviour

- A byte is accepted when `in_valid && in_ready` at a clock edge. It is folded
  into the CRC (polynomial 0x1021, initial value 0xFFFF, MSB first, no final
  XOR) and serialized on `tx`: one start bit (low), 8 data bits LSB first, one
  stop bit (high), each `CLK_PER_BIT` clocks wide. `in_ready` drops while the
  byte is being sent and returns when the next byte can be taken.
- `flush` may be pulsed at any time. If it arrives while a byte is being sent
  it takes effect when that byte finishes. It transmits `crc[15:8]`, then
  `crc[7:0]`, with the same framing, then resets the CRC to 0xFFFF for the next
  message.
- `tx` is high and `busy` is low whenever nothing is being sent, including
  right after reset.
- Check value: CRC-16/CCITT-FALSE of the ASCII string "123456789" is 0x29B1.
- The internal structure is free. Extra source files, if any, go under `rtl/`.
