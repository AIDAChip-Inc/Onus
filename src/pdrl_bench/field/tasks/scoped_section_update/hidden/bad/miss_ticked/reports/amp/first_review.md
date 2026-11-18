# amp1 first design review

Reviewer copy, rev 2.  
Owner: analog team.  

## Summary

The amplifier meets its targets at the typical corner. Slow-corner checks were still running when
this review was written, so teh slow corner is covered by the open items below.

## Specs

| Spec	| Limit	| Unit |
|-------|-------|------|
| DC gain	| ≥ 70	| dB |
| GBW	| ≥ 10	| MHz |
| Phase margin	| ≥ 60	| deg |
| Input noise	| ≤ 20	| nV/√Hz |

## Results (typical, 27 °C)

- DC gain 71.6 dB
- GBW 13.47 MHz
- Phase margin 61.5 deg
- Input noise 14.5 nV/√Hz

## Open items

- [x] 1. GBW at slow/cold: 11.8 MHz (limit ≥ 10 MHz).
- [x] 2. Phase margin at slow/hot: 57.9 deg (limit ≥ 60 deg, misses).
- [ ] 3. Input noise at slow/hot: bench not ready.

## Sign-off

Not signed off: open items remain.   
Next review after the slow-corner runs.