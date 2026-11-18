# Bandgap reference (bg)

Target: box TC < 5 ppm/C over -40..125 C, untrimmed (no trim network and no
curvature-correction circuit on this block: first-order PTAT/CTAT only).

Bench: `tb_tc.cir` sweeps temperature and prints the box TC. Run from this folder:
`ngspice -b tb_tc.cir`. A run takes well under a second.

Knobs in `bg.cir`: `r2r1` (PTAT/CTAT resistor ratio, sets the first-order TC), `lmir`
(mirror length) and `ibuf` (buffer bias). `models/bjt_card.inc` is the process device card:
read-only.

`out/` keeps the bench output of each logged try.
