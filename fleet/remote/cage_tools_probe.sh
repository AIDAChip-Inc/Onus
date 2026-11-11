#!/bin/bash
# (VM) $0 stage-0 analog cage tool probe through the REAL bare driver preflight: inside a
# throwaway task cage, ngspice simulates a sky130 netlist via /foss/pdks and the agent's
# python imports PySpice and solves a divider (pdrl_loop/sandbox/analog_tools.py). Keys are
# loaded only so the cage's free GET /v1/models proves the key injection; no model call.
#   bash cage_tools_probe.sh ext:sganalog|ext:analogcoder OUT_DIR
# Exit 0 = every check passed; 5 = a check failed (record: OUT_DIR/cage_tools_probe.json).
set -euo pipefail
ADAPTER="${1:?adapter (ext:sganalog | ext:analogcoder)}"; OUT="${2:?out dir}"
source ~/pdrl/box_env.sh
set -a; . "$PDRL_KEYS_FILE"; set +a
cd ~/pdrl/loop
"$PDRL_PY" -m pdrl_loop.sandbox.analog_tools probe --adapter "$ADAPTER" --repo "$PDRL_REPO" --out "$OUT"
