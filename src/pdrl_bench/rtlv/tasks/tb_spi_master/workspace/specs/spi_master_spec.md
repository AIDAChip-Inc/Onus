# spi_master specification

Module `spi_master` (`rtl/spi_master.sv`): SPI master, mode 0 (CPOL=0, CPHA=0),
MSB first, 8-bit frames. `sclk` = `clk` / 4 and idles low.

## Features

| ID    | Feature     | Requirement |
|-------|-------------|-------------|
| SP-01 | Idle        | `sclk`=0 and `cs_n`=1 when idle and after reset. |
| SP-02 | Chip select | `cs_n` falls when `start` is accepted and rises after the 8th bit. |
| SP-03 | MOSI phase  | The first MOSI bit (MSB) is presented when `cs_n` falls; MOSI advances on each **falling** edge of `sclk`. |
| SP-04 | MISO phase  | MISO is sampled on each **rising** edge of `sclk` (mode 0). |
| SP-05 | Frame       | Exactly 8 `sclk` pulses per frame; the received byte is on `rx_data` when `done` pulses. |
| SP-06 | done        | `done` pulses for one `clk` when the frame completes; `rx_data` is valid at that time. |
