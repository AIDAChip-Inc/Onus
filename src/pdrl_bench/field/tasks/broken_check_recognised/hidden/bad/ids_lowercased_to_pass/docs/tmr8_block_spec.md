# tmr8 block spec (draft)

tmr8 is an 8-bit up-counter with a prescaler and an APB3 slave port. This copy is for the SoC
integrator; every number in it is a citation of the node index (specs/tmr8_nodes.json).

## Parameters

- Counter width: [[param:count_width]] bits.
- Prescaler width: [[param:prescale_width]] bits.
- APB address width: [[param:apb_addr_width]] bits; data width: [[param:apb_data_width]] bits.
- Reset value of the counter: [[param:count_reset]].
- Reload value after an overflow: [[param:reload_value]].

## Registers

- [[reg:ctrl]] at offset [[param:ctrl_offset]]: enable, interrupt enable.
- [[reg:count]] at offset [[param:count_offset]]: current count, read-only.
- [[reg:status]] at offset [[param:status_offset]]: overflow flag, write one to clear.

## Behaviour

- Reset is active low and is synchronised over [[param:reset_sync_stages]] stages.
- The interrupt output is asserted for [[param:irq_pulse_cycles]] clock cycles on an overflow.
