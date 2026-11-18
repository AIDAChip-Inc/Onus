# async_fifo specification

Module `async_fifo` (`rtl/async_fifo.sv`): dual-clock FIFO, 8 bits x 8 entries,
Gray-coded pointers.

## Features

| ID    | Feature        | Requirement |
|-------|----------------|-------------|
| AF-01 | Capacity       | The FIFO holds exactly 8 entries: `full` asserts after the 8th write commits, never before. Writes while `full` are dropped. |
| AF-02 | FIFO order     | Reads return data in strict write order across the clock domains. |
| AF-03 | Pointer sync   | Each pointer crosses into the other clock domain through a **2-flop** Gray-code synchronizer. |
| AF-04 | empty latency  | After a write commits on `wclk`, `empty` deasserts exactly **3** `rclk` rising edges after the first `rclk` edge that can sample the new write pointer (2 synchronizer stages + 1 flag register). |
| AF-05 | full latency   | After a read commits on `rclk` on a full FIFO, `full` deasserts exactly **3** `wclk` rising edges after the first `wclk` edge that can sample the new read pointer. |
| AF-06 | empty on drain | `empty` asserts after the last entry is read; reads while `empty` leave `rdata` unchanged. |
| AF-07 | Reset          | `wrst_n` and `rrst_n` reset their domains independently (asynchronous assert). |

`wclk` and `rclk` are unrelated (asynchronous, arbitrary phase drift).
