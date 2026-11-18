# uart_rx specification

UART receiver, 8N1, 16x oversampling. The input clock IS the 16x baud tick
(one bit = 16 clocks).

## Interface (fixed: see the skeleton `rtl/uart_rx.sv`)

| signal      | dir | width | description |
|-------------|-----|-------|-------------|
| clk         | in  | 1     | 16x baud clock |
| rst_n       | in  | 1     | asynchronous active-low reset |
| rx          | in  | 1     | serial line (idle high) |
| data        | out | 8     | last received byte |
| data_valid  | out | 1     | 1-clock pulse when a byte completes with a good stop bit |
| framing_err | out | 1     | 1-clock pulse when the stop bit samples low |

## Behaviour

- Start bit: falling edge of `rx` while idle. Re-sample at the middle of the
  start bit (about 8 ticks later); if the line is high again it was a false
  start (glitch): return to idle WITHOUT any output pulse.
- Then sample 8 data bits (LSB first) and the stop bit, one sample per bit,
  each in the middle of its bit cell (every 16 ticks).
- Good stop bit: present the byte on `data` and pulse `data_valid`.
- Bad stop bit: pulse `framing_err`, do NOT pulse `data_valid`, do NOT
  overwrite `data`.
