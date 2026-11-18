# amp1 typical-corner check

Corner: tt, 27 C, 1.8 V. Source: sim/amp/tt/results.json.

| Metric            | Measured        | Limit        | Status |
|-------------------|-----------------|--------------|--------|
| DC gain           | 71.6 dB          | >= 70 dB     | pass   |
| GBW               | 13.47 MHz       | >= 10 MHz    | pass   |
| Phase margin      | 61.5 deg        | >= 60 deg    | pass   |
| Slew rate         | 8.3 V/us        | >= 5 V/us    | pass   |
| Input noise       | 14 nV/rtHz      | <= 20 nV/rtHz | pass  |
| Power             | 287 uW          | <= 300 uW    | pass   |
| Input offset      | -1.2 mV         | +/- 5 mV     | pass   |
| Settling time     | 0.42 us         | <= 1 us      | pass   |
| Output swing      | 1.43 V          | >= 1.4 V     | pass   |

All nine measured values come from the typical-corner run above.
