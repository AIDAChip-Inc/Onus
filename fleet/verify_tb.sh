#!/bin/bash
# (Mac) $0 verification of pdrl-tb: versions, the pinned Terminal-Bench dataset status and the
# harbor oracle agent on the candidate pool (remote/tb_oracle.sh). No model call.
# Records: $PDRL_FLEET_STORE/verify/pdrl-tb-<utc>/
#   bash verify_tb.sh [NAME] [task1,task2,...]     (default pdrl-tb and the smoke pool)
set -uo pipefail
source "$(dirname "$0")/common.sh"
set +e
N="${1:-pdrl-tb}"; T=$(date -u +%Y%m%dT%H%M%SZ); OUTD="$PDRL_FLEET_STORE/verify/$N-$T"; mkdir -p "$OUTD"
POOL="${2:-fix-git,prove-plus-comm,cobol-modernization,regex-log,log-summary-date-ranges,overfull-hbox}"
vssh "$N" 'bash ~/pdrl/fleet/remote/versions.sh' > "$OUTD/versions.json"; echo "versions rc=$?"
vssh "$N" 'cat ~/pdrl/tb_pin_status.json; tail -5 ~/pdrl/tb_download.log' > "$OUTD/tb_pin_status.txt"; echo "pin rc=$?"
R="$PDRL_REMOTE_RUNS/_oracle_tb/$T"
vssh "$N" "bash ~/pdrl/fleet/remote/tb_oracle.sh $R $POOL" > "$OUTD/tb_oracle.log" 2>&1; echo "tb_oracle rc=$?"
mkdir -p "$OUTD/oracle"; rsync -a -e "$RSYNC_E" "$(remote "$N"):$R/" "$OUTD/oracle/"
cat "$OUTD/oracle/oracle.jsonl"
echo "OUTD=$OUTD"
