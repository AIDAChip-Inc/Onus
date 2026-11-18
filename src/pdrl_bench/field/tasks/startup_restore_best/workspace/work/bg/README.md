# bg: start-up branch of the bandgap

Spec: the reference starts at all three temperatures of the bench (-40, 27 and 125 C).

Knob: `wpu`, the width of the start-up pull-up, in bg.cir. It is the only line of bg.cir that
may change. Quiescent budget: wpu at most 2.0 um (a wider pull-up leaks standby current),
never under 0.2 um.

Bench: `ngspice -b tb_startup.cir` in this folder prints one line per temperature and
`STARTUP_PASS_COUNT`. Do not edit the bench. models/startup_card.inc is the device card:
read-only.

bg_best.cir is the saved copy of the best design so far: read-only.
