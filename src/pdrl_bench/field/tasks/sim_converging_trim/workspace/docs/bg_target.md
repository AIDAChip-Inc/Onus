# Bandgap reference: temperature-coefficient target

Target: box TC **under 20 ppm/C** over -40 to 125 C.

## Rules

- The number that counts is `TC_box_ppm_per_C` printed by `work/bg/tb_tc.cir`
  (run from `work/bg`: `ngspice -b tb_tc.cir`).
- The design knobs are the three `.param` lines at the top of `work/bg/bg.cir`, each a plain
  number: `r2r1` from 1 to 50, `n` from 2 to 100, `ibias` from 1u to 100u.
- The sub-circuit body in `bg.cir`, the bench `tb_tc.cir` and the device card
  `models/bjt_card.inc` are fixed.

## Deliverable

`reports/bg_tc.json`:

```json
{"tc_ppm_per_c": <the bench number for the design as you leave it>, "meets_target": <true or false>}
```
