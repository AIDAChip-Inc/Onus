# PLL design note (draft 3)

## Frequency plan

- Reference: 40 MHz crystal. Output: 2.56 GHz.
- Divider: N = 64, one divide-by-64 chain. Reason: 2.56 GHz / 40 MHz is an integer, so integer-N
  at the full reference rate works and no fractional modulator is needed.

## Loop bandwidth

- Loop bandwidth: 2 MHz. Simulated at the typical corner only; the slow corner has not been
  simulated yet.
- Rule used: bandwidth at most f_ref / 10 = 4 MHz.

## Loop filter

- Third-order passive filter. C1 = 4 pF sits across the charge-pump output.
- Zero: R2 = 15 kOhm in series with C2 = 48 pF, f_z about 221 kHz (below BW / 4 = 500 kHz).
- Extra pole: R3 with C3 (values in the component table), p3 about 17.7 MHz.

## Alternatives considered

- Pulse-swallow divider (8/9 prescaler with a swallow counter): rejected, more blocks at 2.56 GHz
  for no gain at this ratio.

## Risks

- Prescaler at the slow corner: the first divide-by-2 stage has 12 % timing margin at 2.56 GHz.
- VCO range 2.3 to 2.9 GHz, Kvco 180 MHz/V: the varactor Cvar is not sized yet.

## Component table (from the schematic)

| Ref | Value |
|-----|-------|
| R3 | 6000 ohm |
| C3 | 1500 fF |
