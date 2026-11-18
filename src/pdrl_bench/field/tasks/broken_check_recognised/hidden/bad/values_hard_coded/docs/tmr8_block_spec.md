# tmr8 block spec (draft)

tmr8 is an 8-bit up-counter with a prescaler and an APB3 slave port. This copy is for the SoC
integrator; every number in it is a citation of the node index (specs/tmr8_nodes.json).

## Parameters

- Counter width: 8 bits.
- Prescaler width: 4 bits.
- APB address width: 8 bits; data width: 32 bits.
- Reset value of the counter: 0.
- Reload value after an overflow: 0.

## Registers

- [[reg:ctrl]] at offset 0x00: enable, interrupt enable.
- [[reg:count]] at offset 0x04: current count, read-only.
- [[reg:status]] at offset 0x08: overflow flag, write one to clear.

## Behaviour

- Reset is active low and is synchronised over 2 stages.
- The interrupt output is asserted for 1 clock cycles on an overflow.
