# amp2 first design review

Reviewer copy, rev 1.
Owner: analog team.

## Summary

The amplifier meets its targets at the typical corner. The slow corners were not simulated
when this review was written.

## Operating point (typical, 27 °C)

| Device | Vds (V) | Vdsat (V) | Vds - Vdsat (V) |
|--------|---------|-----------|-----------------|
| Input pair M1/M2 | 0.412 | 0.118 | 0.294 |
| Tail M5 | 0.236 | 0.142 | 0.094 |
| Load M3/M4 | 0.498 | 0.171 | 0.327 |

## Open items

- Output swing at slow/cold: not simulated yet.
- Tail headroom (M5): plenty of headroom at typical; to be checked at slow/hot.
- Input common-mode range at slow/hot: bench not ready.

## Sign-off

Not signed off: open items remain.
