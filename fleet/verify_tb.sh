#!/bin/bash
# (Mac) $0 verification of pdrl-tb: versions, the pinned Terminal-Bench dataset status and the
# harbor oracle agent on the candidate pool (remote/tb_oracle.sh). No model call.
# Records: $PDRL_FLEET_STORE/verify/pdrl-tb-<utc>/
#   bash verify_tb.sh [NAME] [task1,task2,...]     (default pdrl-tb and the smoke pool)
#   PDRL_TB_PIN=swe_pin.json bash verify_tb.sh NAME ids   (another harbor dataset's pin: SWE-bench Verified)
#   PDRL_ORACLE_PARALLEL=N: also N concurrent oracle tries of the first oracle-passing task, each its
#   own harbor process (as the loop's parallel tries run); fails unless all N pass
# Exit 0 only when every step passed; otherwise 1, after a closing "verify_tb: FAILED ..." line.
# The oracle step passes only when oracle.jsonl has one row per pool task and every row ran on
# the pinned dataset (pin_ok: the digest / git commit harbor recorded equals the pin). A task
# whose reference solution fails is listed (oracle_failed) but is no verify failure: the loop's
# split keeps only oracle-passing tasks.
set -uo pipefail
source "$(dirname "$0")/common.sh"
set +e
N="${1:-pdrl-tb}"; T=$(date -u +%Y%m%dT%H%M%SZ); OUTD="$PDRL_FLEET_STORE/verify/$N-$T"; mkdir -p "$OUTD"
POOL="${2:-fix-git,prove-plus-comm,cobol-modernization,regex-log,log-summary-date-ranges,overfull-hbox}"
FAILED=()
# step NAME RC: record a failed step (non-zero RC) for the closing summary
step() { [[ "$2" -eq 0 ]] || FAILED+=("$1 rc=$2"); }
vssh "$N" 'bash ~/pdrl/fleet/remote/versions.sh' > "$OUTD/versions.json"; rc=$?; echo "versions rc=$rc"; step versions $rc
vssh "$N" 'cat ~/pdrl/tb_pin_status.json; tail -5 ~/pdrl/tb_download.log' > "$OUTD/tb_pin_status.txt"; rc=$?; echo "pin rc=$rc"; step pin $rc
R="$PDRL_REMOTE_RUNS/_oracle_tb/$T"
vssh "$N" "PDRL_ORACLE_PARALLEL=${PDRL_ORACLE_PARALLEL:-1} PDRL_TB_PIN=${PDRL_TB_PIN:-tb_pin.json} bash ~/pdrl/fleet/remote/tb_oracle.sh $R $POOL" > "$OUTD/tb_oracle.log" 2>&1; rc=$?; echo "tb_oracle rc=$rc"; step tb_oracle $rc
mkdir -p "$OUTD/oracle"; rsync -a -e "$RSYNC_E" "$(remote "$N"):$R/" "$OUTD/oracle/"; step "sync oracle" $?
cat "$OUTD/oracle/oracle.jsonl"; step "oracle.jsonl" $?
NT=$(printf '%s' "$POOL" | tr ',' '\n' | grep -c .)
NR=$(jq -c . "$OUTD/oracle/oracle.jsonl" 2>/dev/null | grep -c .)
BAD=$(jq -r 'select(.pin_ok != true) | .task' "$OUTD/oracle/oracle.jsonl" 2>/dev/null | paste -sd, -)
OFAIL=$(jq -r 'select(.pin_ok == true and ((.reward // 0) < 1)) | .task' "$OUTD/oracle/oracle.jsonl" 2>/dev/null | paste -sd, -)
echo "oracle rows $NR of $NT tasks; off-pin: ${BAD:-none}; oracle_failed: ${OFAIL:-none}"
# PDRL_ORACLE_PARALLEL=N > 1: N concurrent oracle tries of one task (the parallel-tries check)
if [[ "${PDRL_ORACLE_PARALLEL:-1}" -gt 1 ]]; then
  PL="$(grep '^tb_parallel ' "$OUTD/tb_oracle.log" | tail -1)"
  echo "${PL:-tb_parallel n=$PDRL_ORACLE_PARALLEL all_passed=false (no result line)}"
  [[ "$PL" == "tb_parallel n=$PDRL_ORACLE_PARALLEL all_passed=true "* ]] || FAILED+=("tb_parallel: ${PL:-no result}")
fi
[[ "$NR" -eq "$NT" ]] || FAILED+=("oracle rows $NR != $NT tasks")
[[ -z "$BAD" ]] || FAILED+=("pin_ok false: $BAD")
echo "OUTD=$OUTD"
if [[ ${#FAILED[@]} -gt 0 ]]; then
  echo "verify_tb: FAILED ${#FAILED[@]} step(s): $(IFS=';'; echo "${FAILED[*]}") (logs: $OUTD)"
  exit 1
fi
echo "verify_tb: all steps passed"
