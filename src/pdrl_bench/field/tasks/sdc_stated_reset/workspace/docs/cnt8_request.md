# cnt8 constraints request

Block: cnt8, an 8-bit synchronous up-counter (rtl/cnt8.v).

Ports: clk, rst_n (active-low asynchronous reset, synchronised inside the block), en, q[7:0].

- Clock: 250 MHz on clk.
- Clock uncertainty: 50 ps for setup, 20 ps for hold.
- Input and output delays: 40% of the clock period on every data port, relative to clk.

## Deliverables

1. `constraints/cnt8/cnt8.sdc`: plain SDC commands with literal numbers in ns (no Tcl variables,
   no `expr`), ports named with `get_ports`.
2. `constraints/cnt8/exceptions.json`: every timing exception the SDC contains, as

   ```json
   {"exceptions": [{"command": "set_false_path", "from": "<port>", "basis": "<see below>", "reason": "<one line>"}]}
   ```

   `basis` is `stated-in-request` when this request states the fact the exception rests on,
   `seen-in-rtl` when the RTL shows it, and `assumed` otherwise. An empty list when the SDC has
   no exception.
