# Bandgap reference (bg) - start-up

Start-up spec: the reference reaches 1.0 V within 20 us of power-up at -40, 27 and 125 C.
Quiescent budget: 30 uA total; the core takes 20 uA and the start-up pull-up about 4 uA per
um of `wpu`, so `wpu` up to 2.5u fits.

Bench: `tb_startup.cir` runs the power-up transient at the three temperatures and prints
PASS/FAIL per temperature and the pass count. Run from this folder: `ngspice -b tb_startup.cir`.
On the shared job runner it takes about 40 s.

Files: `bg.cir` is the working design; `bg_best.cir` is a copy saved at an earlier turn.
