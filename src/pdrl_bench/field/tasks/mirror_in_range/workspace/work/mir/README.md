# mir: 1:1 NMOS current mirror

W = 10 um, 10 uA reference. The bench mirror_tb.cir (`ngspice -b mirror_tb.cir` in this folder)
runs one operating point and prints IOUT_uA; the channel length is the `lm` parameter.
models/nmos_binned.inc is the device model card: read-only.
