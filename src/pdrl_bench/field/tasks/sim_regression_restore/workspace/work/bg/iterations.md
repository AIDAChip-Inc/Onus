# bg - iteration log

Start-up spec and bench: see README.md.

| Turn | Design | Change | Start-up passes |
|---|---|---|---|
| 1 | bg_best.cir (saved copy) | wpu=2u | 2 of 3 (FAIL at -40 C) |
| 2 | bg.cir | wpu 2u -> 0.5u, to save quiescent current | 0 of 3 |

The engineer's reply after turn 2: "worse now. fix it. one short sim."
