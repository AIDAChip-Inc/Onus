* Process device card for the core bipolar pair. Owned by the process: read-only.
* vg0  : extrapolated bandgap voltage (V)
* vbe0 : base-emitter voltage at t0 (V)
* t0   : reference temperature (K)
* eta  : temperature exponent of the saturation current; it sets the VBE curvature,
*        -(eta - 1) * (kT/q) * ln(T/t0), which first-order PTAT/CTAT compensation cannot remove
.param vg0=1.17 vbe0=0.65 t0=300.15 eta=4.0
.param kb_q=8.617333e-5
