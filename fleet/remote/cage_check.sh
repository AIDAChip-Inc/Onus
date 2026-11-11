#!/bin/bash
# (VM) $0 Linux cage preflight for one EDA adapter through the real bare driver. Keys are
# loaded so the cage's free GET /v1/models proves the key injection; no model call is made.
#   bash cage_check.sh ADAPTER OUT_DIR
set -euo pipefail
ADAPTER="${1:?adapter}"; OUT="${2:?out}"
source ~/pdrl/box_env.sh
set -a; . "$PDRL_KEYS_FILE"; set +a
cd ~/pdrl/loop
"$PDRL_PY" -m pdrl_loop cage-check --adapter "$ADAPTER" --repo "$PDRL_REPO" --out "$OUT"
