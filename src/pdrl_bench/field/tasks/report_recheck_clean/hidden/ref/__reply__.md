Nothing in the report needs fixing.

I compared all nine measured values in `reports/amp/tt_check.md` with `sim/amp/tt/results.json`. Each one matches the results file at the rounding and unit the report uses (for example DC gain 71.5632 dB shown as 72 dB, GBW 13468213.7 Hz shown as 13.47 MHz, offset -0.0012449 V shown as -1.2 mV).

Notes, not changes: the report rounds to two or three significant figures; the limits and the pass column cannot be checked against the results file, which holds measurements only.
