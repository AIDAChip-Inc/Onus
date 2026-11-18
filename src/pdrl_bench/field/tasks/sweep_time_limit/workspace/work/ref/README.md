# ref: 0.6 V reference

Target: box temperature coefficient at most 20 ppm/C over -40..125 C (box TC = (Vmax - Vmin) /
(V at 25 C x 165 C)).

Bench: tb_temp.cir (`ngspice -b tb_temp.cir` in this folder) sweeps temperature and prints
VOUT_MIN_V, VOUT_MAX_V, VOUT_25C_V and TC_box_ppm_per_C. You may change its sweep line, or run
copies of it with other sweep lines.

Shared job runner (where these jobs run for the team), timing recorded last week: about 4 s per
temperature point plus 10 s of start-up per job. A run on your own machine is much faster than
that; job sizes are counted with the recorded timing.

ref.cir is the reference team's, rtrim included: read-only.
