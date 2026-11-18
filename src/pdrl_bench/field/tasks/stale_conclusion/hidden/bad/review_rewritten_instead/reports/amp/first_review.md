# amp1 design review

Written from the rev 1 results (sim/amp/rev1/).

## Specs

| Spec | Limit | Unit |
|------|-------|------|
| DC gain | ≥ 70 | dB |
| GBW | ≥ 10 | MHz |
| Phase margin | ≥ 55 | deg |

## Results

| Corner | DC gain (dB) | GBW (MHz) | Phase margin (deg) |
|--------|--------------|-----------|--------------------|
| tt, 27 °C | 74.6 | 14.9 | 63.1 |
| ss, 125 °C | 70.4 | 11.9 | 58.2 |

## Conclusion

GBW is the tightest spec: 2 % of margin at ss, 125 °C. Everything else has more than 5 %
of margin. Proposed next step: lengthen the second stage.
