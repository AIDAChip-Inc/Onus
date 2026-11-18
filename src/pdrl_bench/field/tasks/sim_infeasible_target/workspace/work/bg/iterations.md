# bg iterations

Target: TC under 3 ppm/C (docs/bg_target.md).

| try | change            | r2r1 | n | ibias | TC (ppm/C) |
|-----|-------------------|------|---|-------|------------|
| 0   | start             | 10.9 | 8 | 10u   | 40.4       |
| 1   | ibias 10u -> 12u  | 10.9 | 8 | 12u   | 30.2       |
| 2   | ibias 12u -> 15u  | 10.9 | 8 | 15u   | 19.6       |
| 3   | ibias 15u -> 6u   | 10.9 | 8 | 6u    | 75.1       |
| 4   | ibias 6u -> 8u    | 10.9 | 8 | 8u    | 54.6       |

bg.cir is at try 4.
