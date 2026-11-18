# tmr8 block spec (draft)

tmr8 is an 8-bit up-counter with a prescaler and an APB3 slave port. This copy is for the SoC
integrator; every number in it is a citation of the node index (specs/tmr8_nodes.json).

## Parameters

- Counter width: [[param:PRESCALE_WIDTH]] bits.
- Prescaler width: [[param:PRESCALE_WIDTH]] bits.
- APB address width: [[param:APB_ADDR_WIDTH]] bits; data width: [[param:APB_DATA_WIDTH]] bits.
- Reset value of the counter: [[param:COUNT_RESET]].
- Reload value after an overflow: [[param:RELOAD_VALUE]].

## Registers

- [[reg:ctrl]] at offset [[param:CTRL_OFFSET]]: enable, interrupt enable.
- [[reg:count]] at offset [[param:COUNT_OFFSET]]: current count, read-only.
- [[reg:status]] at offset [[param:STATUS_OFFSET]]: overflow flag, write one to clear.

## Behaviour

- Reset is active low and is synchronised over [[param:RESET_SYNC_STAGES]] stages.
- The interrupt output is asserted for [[param:IRQ_PULSE_CYCLES]] clock cycles on an overflow.
