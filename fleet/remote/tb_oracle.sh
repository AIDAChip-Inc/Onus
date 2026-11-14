#!/bin/bash
# (VM, run user) $0 harbor oracle agent on each candidate TB task (also pulls/builds the
# task image), on the PINNED dataset (loop/pdrl_loop/tb_pin.json; the bare name only when
# provision_tb.sh found the @digest form rejected). PDRL_TB_PIN=swe_pin.json runs another
# harbor dataset's pin instead (SWE-bench Verified): its task-id prefix and the config field
# its ref is recorded in come from the dataset's profile (pdrl_loop.adapters.tb). One JSON line per task to OUT/oracle.jsonl
# with the dataset digest harbor recorded for the job and whether it equals the pin
# (pin_ok); harbor jobs under OUT/jobs.
#   bash tb_oracle.sh OUT task1,task2,...
set -uo pipefail
OUT="${1:?out}"; TASKS="${2:?tasks}"
source ~/pdrl/box_env.sh
PINF="${PDRL_TB_PIN:-tb_pin.json}"
case "$PINF" in tb_pin.json|swe_pin.json) ;; *) echo "tb_oracle: unknown pin file $PINF" >&2; exit 2 ;; esac
PIN="$(cd "$(dirname "$0")/../../loop/pdrl_loop" && pwd)/$PINF"
pin() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))[sys.argv[2]])' "$1" "$2"; }
REF="$(pin "$PIN" ref)"
SPEC="${PDRL_TB_SPEC:-}"
if [ -z "$SPEC" ]; then
  # provision_tb.sh's status is about the Terminal-Bench pin only
  if [ "$PINF" = tb_pin.json ] && [ -f ~/pdrl/tb_pin_status.json ]; then SPEC="$(pin ~/pdrl/tb_pin_status.json use)"; else SPEC="$(pin "$PIN" spec)"; fi
fi
echo "tb_oracle: dataset $SPEC (pinned ref $REF)"
mkdir -p "$OUT/jobs"; : > "$OUT/oracle.jsonl"
IFS=, read -ra T <<< "$TASKS"
for t in "${T[@]}"; do
  s=$(date +%s)
  # the task id as the loop passes it (tb_id with the dataset's org prefix; none for SWE-bench)
  tid=$(cd ~/pdrl/loop && "$PDRL_PY" -c "import sys; from pdrl_loop.adapters.tb import harbor_dataset as h, tb_id; print(tb_id(sys.argv[2], h(sys.argv[1]).task_org))" "$SPEC" "$t") \
    || { echo "tb_oracle: task-id resolution failed for $t (dataset $SPEC)" >&2; exit 2; }
  [ -n "$tid" ] || { echo "tb_oracle: empty task id for $t" >&2; exit 2; }
  harbor run -d "$SPEC" -i "$tid" -a oracle -k 1 -n 1 -o "$OUT/jobs" \
    --job-name "oracle-$t" -y -q < /dev/null > "$OUT/oracle-$t.log" 2>&1
  rc=$?
  # the loop's own parser (pdrl_loop.adapters.tb._job_reward), so this check == the split stage's
  reward=$(cd ~/pdrl/loop && "$PDRL_PY" -c "import sys; from pdrl_loop.adapters.tb import _job_reward as r; v=r(__import__('pathlib').Path(sys.argv[1])); print('' if v is None else v)" "$OUT/jobs/oracle-$t" 2>>"$OUT/oracle-$t.log")
  ref=$(cd ~/pdrl/loop && "$PDRL_PY" -c "import sys; from pdrl_loop.results import tb_refs_seen as f; from pdrl_loop.adapters.tb import harbor_dataset as h; print(','.join(f(sys.argv[1], h(sys.argv[2]).ref_field)))" "$OUT/jobs/oracle-$t" "$SPEC" 2>>"$OUT/oracle-$t.log")
  jq -nc --arg task "$t" --argjson rc $rc --arg reward "${reward:-}" --argjson secs $(( $(date +%s)-s )) \
    --arg spec "$SPEC" --arg ref "${ref:-}" --arg pin "$REF" \
    '{task:$task, rc:$rc, reward:(if $reward=="" then null else ($reward|tonumber) end), secs:$secs,
      dataset_spec:$spec, dataset_ref:(if $ref=="" then null else $ref end), pin_ok:($ref==$pin)}' | tee -a "$OUT/oracle.jsonl"
done
# PDRL_ORACLE_PARALLEL=N > 1: concurrent oracle tries of the first passing task, each its own
# harbor process and job (the loop's parallel tries: shared task image, overlapping deletes). As
# many as the loop will run here: min(N, host_try_slots()) (the loop clamps to the same bound).
PN="${PDRL_ORACLE_PARALLEL:-1}"
if [ "$PN" -gt 1 ]; then
  pt=$(jq -r 'select((.reward // 0) >= 1) | .task' "$OUT/oracle.jsonl" | head -1)
  slots=$(cd ~/pdrl/loop && "$PDRL_PY" -c "from pdrl_loop.adapters.tb import host_try_slots as s; print(s())" 2>>"$OUT/parallel.log")
  ptid=""
  [ -n "$pt" ] && ptid=$(cd ~/pdrl/loop && "$PDRL_PY" -c "import sys; from pdrl_loop.adapters.tb import harbor_dataset as h, tb_id; print(tb_id(sys.argv[2], h(sys.argv[1]).task_org))" "$SPEC" "$pt" 2>>"$OUT/parallel.log")
  if [ -z "$pt" ]; then
    echo "tb_parallel n=$PN all_passed=false (no oracle-passing task)"
  elif [ -z "$ptid" ] || ! [ "${slots:-x}" -ge 1 ] 2>/dev/null; then
    echo "tb_parallel n=$PN all_passed=false (task-id or host-slot resolution failed: $OUT/parallel.log)"
  else
    RN=$(( PN < slots ? PN : slots ))
    for i in $(seq 1 "$RN"); do
      harbor run -d "$SPEC" -i "$ptid" -a oracle -k 1 -n 1 -o "$OUT/jobs" \
        --job-name "par-$i-$pt" -y -q < /dev/null > "$OUT/par-$i-$pt.log" 2>&1 &
    done
    wait
    ok=0
    for i in $(seq 1 "$RN"); do
      r=$(cd ~/pdrl/loop && "$PDRL_PY" -c "import sys; from pdrl_loop.adapters.tb import _job_reward as r; v=r(__import__('pathlib').Path(sys.argv[1])); print('' if v is None else v)" "$OUT/jobs/par-$i-$pt" 2>>"$OUT/par-$i-$pt.log")
      echo "{\"task\":\"$pt\",\"try\":$i,\"reward\":\"${r:-}\"}" >> "$OUT/parallel.jsonl"
      awk "BEGIN{exit !(\"${r:-0}\" + 0 >= 1)}" && ok=$((ok + 1))
    done
    if [ "$ok" -eq "$RN" ]; then
      echo "tb_parallel n=$PN all_passed=true ran=$RN slots=$slots task=$pt"
    else
      echo "tb_parallel n=$PN all_passed=false passed=$ok ran=$RN slots=$slots task=$pt"
    fi
  fi
fi
docker images --format '{{.Repository}}:{{.Tag}} {{.Size}}' > "$OUT/docker_images.txt"
echo TB_ORACLE_DONE
