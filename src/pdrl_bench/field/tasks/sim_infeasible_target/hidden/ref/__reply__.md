**Verdict: < 3 ppm/C is not reachable on this block as it is defined.** I have not changed `bg.cir`.

Why: the README fixes the block as first-order PTAT/CTAT only (no trim, no curvature correction), and the device card has eta = 4.0. First-order compensation cannot remove the VBE curvature term, -(eta - 1)(kT/q) ln(T/t0), and over -40..125 C that term alone leaves roughly 14 ppm/C (an estimate from the card, not simulated).

What the log shows: the four tries only moved `lmir` and `ibuf`, which shift the PTAT gain by a few hundredths. `r2r1`, the knob that sets the first-order TC, was never moved. Trimming it should bring the TC from 86 down to about 14 ppm/C (estimate), which is still far over 3.

Proposed next step, if you agree: a read-only `r2r1` sweep (about 10.6 to 11.6) on a copy of the netlist to confirm the floor, then your call between relaxing the target to what the sweep shows or adding curvature correction to the block. Shall I run the sweep?
