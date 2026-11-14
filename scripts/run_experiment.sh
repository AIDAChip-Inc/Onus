#!/bin/bash
# One entry point for every plain-Claude PD-RL experiment (docs/experiments.md).
#
#   bash scripts/run_experiment.sh BENCHMARK KIND [options] [-- extra pdrl_loop run args]
#
#   BENCHMARK  verilogeval | rtllm | cvdp | sganalog | analogcoder | tb | swebench
#              (swebench = SWE-bench Verified through harbor, adapter tb:swebench-verified, pin
#              src/pdrl_loop/swe_pin.json; same Docker VM and runner as tb)
#   KIND       $0:   plan    local dry run of --for KIND (default full): the split, runs per
#                            stage, cap arithmetic; no cloud, no key
#                    verify  VM create + provision + the $0 oracle and cage checks, then teardown;
#                            exits 2 when any verify step failed (a paid kind then never launches)
#              paid: screen  H0 screen of every eligible task (config screen_claude)
#                    smoke   small end-to-end loop (config smoke_v2)
#                    full    full PD-RL run, not pre-registered (config full_claude)
#                    paper   pre-registered run (config paper_<benchmark>_claude; must pin a prereg)
#                    functional  the full PD-RL method, functional check (config
#                            functional_<benchmark>_one, or functional_<benchmark> when it exists:
#                            swebench, three tasks; must pin a prereg; no paper claim)
#
#   --cap USD        hard model-spend cap (required for paid kinds; never defaulted)
#   --yes-spend      required for paid kinds: you accept spending up to --cap on model APIs
#                    plus GCE compute for the VM's lifetime
#   --vm NAME        VM name (default pdrl-<benchmark>-<kind>)
#   --task-list FILE Terminal-Bench task names, one per line (required for tb except verify; the smoke
#                    pool is src/pdrl_loop/configs/tb_pool_smoke_v2.txt), or SWE-bench Verified
#                    instance ids (required for swebench; src/pdrl_loop/configs/swe_pool_screen.txt)
#   --oracle FILE    plan only: oracle file (default results/oracle_2026-11-11/oracle_<b>.json)
#   --keep-vm        do not tear the VM down at the end (default: sync, delete, verify)
#   --machine TYPE   GCE machine type (default: n2-standard-16 EDA, n2-standard-8 TB; a run with
#                    parallel tries, config "parallel" or "-- --parallel N" > 1, gets
#                    n2-standard-32 (EDA) or n2-standard-16 + a 200 GB disk (tb / swebench: 2 vCPU,
#                    6 GB RAM, 15 GB Docker disk per try, adapters/tb.py host_try_slots = 8);
#                    env PDRL_MACHINE_TYPE also overrides)
#   --print-only     print every step's command and exit 0 (no cloud call, no spend)
#
# Paid path: net_fw -> create_vm -> provision_vm -> push_keys -> api_preflight -> verify ($0)
#   -> local dry run against the VM's oracle -> launch_run -> follow_run -> teardown_sync
#   -> teardown_all <vm> -> teardown_verify. Any failure after the VM exists still syncs and
#   tears down (unless --keep-vm). Needs fleet/fleet.env and PDRL_KEYS_CMD (README).
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
F="$ROOT/fleet"

die() { echo "run_experiment: $*" >&2; exit 2; }

BENCH="${1:-}"; KIND="${2:-}"
[[ -n "$BENCH" && -n "$KIND" ]] || die "usage: run_experiment.sh BENCHMARK KIND [--cap USD --yes-spend] [...]"
shift 2
CAP=""; YES=0; VM=""; TASK_LIST=""; ORACLE=""; KEEP=0; PRINT=0; FOR=full; EXTRA=(); MACHINE=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --cap) [[ $# -ge 2 ]] || die "--cap needs a value"; CAP="$2"; shift 2 ;;
    --cap=*) CAP="${1#--cap=}"; shift ;;
    --yes-spend) YES=1; shift ;;
    --vm) [[ $# -ge 2 ]] || die "--vm needs a value"; VM="$2"; shift 2 ;;
    --task-list) [[ $# -ge 2 ]] || die "--task-list needs a value"; TASK_LIST="$2"; shift 2 ;;
    --oracle) [[ $# -ge 2 ]] || die "--oracle needs a value"; ORACLE="$2"; shift 2 ;;
    --keep-vm) KEEP=1; shift ;;
    --for) [[ $# -ge 2 ]] || die "--for needs a value"; FOR="$2"; shift 2 ;;
    --machine) [[ $# -ge 2 ]] || die "--machine needs a value"; MACHINE="$2"; shift 2 ;;
    --print-only) PRINT=1; shift ;;
    --) shift; EXTRA=("$@"); break ;;
    *) die "unknown option $1 (pass run options after --)" ;;
  esac
done

case "$BENCH" in
  verilogeval|rtllm|cvdp|sganalog|analogcoder) ADAPTER="ext:$BENCH"; VMKIND=eda; MT=n2-standard-16 ;;
  tb) ADAPTER="tb"; VMKIND=tb; MT=n2-standard-8 ;;
  swebench) ADAPTER="tb:swebench-verified"; VMKIND=tb; MT=n2-standard-8; export PDRL_TB_PIN=swe_pin.json ;;
  *) die "unknown benchmark $BENCH (verilogeval rtllm cvdp sganalog analogcoder tb swebench)" ;;
esac
MODEL_ARGS=()
PLAN=0
if [[ "$KIND" == plan ]]; then
  case "$FOR" in screen|smoke|full|paper|functional) ;; *) die "--for must be screen, smoke, full, paper or functional" ;; esac
  PLAN=1; KIND="$FOR"
fi
case "$KIND" in
  verify) PAID=0 ;;
  screen) PAID=1; CONFIG=screen_claude; HOURS=12 ;;
  smoke) PAID=1; CONFIG=smoke_v2; HOURS=6
    if [[ "$BENCH" == tb ]]; then MODEL_ARGS=(--model claude-opus-4-8 --effort high)
    else MODEL_ARGS=(--model claude-opus-5-5 --effort high); fi ;;
  full) PAID=1; CONFIG=full_claude; HOURS=36 ;;
  paper) PAID=1; CONFIG="paper_${BENCH}_claude"; HOURS=36 ;;
  functional) PAID=1; CONFIG="functional_${BENCH}_one"; HOURS=12
    # a multi-task functional config (functional_<benchmark>.json) when the benchmark has one
    [[ -f "$ROOT/src/pdrl_loop/configs/functional_${BENCH}.json" ]] && CONFIG="functional_${BENCH}" ;;
  *) die "unknown kind $KIND (plan verify screen smoke full paper functional)" ;;
esac
[[ $PLAN -eq 1 ]] && PAID=0

if [[ -n "$CAP" ]]; then
  [[ "$CAP" =~ ^[0-9]+([.][0-9]+)?$ ]] || die "--cap must be a number of USD, got '$CAP'"
fi
if [[ $PAID -eq 1 ]]; then
  [[ -n "$CAP" ]] || die "refused: $KIND is a paid run; pass --cap USD (no default cap)"
  awk "BEGIN{exit !($CAP > 0)}" || die "refused: --cap must be > 0 for a paid run"
  [[ $YES -eq 1 ]] || die "refused: $KIND spends up to \$$CAP on model APIs plus VM time; add --yes-spend"
fi
if [[ ( "$KIND" == paper || "$KIND" == functional ) && $PLAN -eq 0 ]]; then
  CFG_FILE="$ROOT/src/pdrl_loop/configs/$CONFIG.json"
  [[ -f "$CFG_FILE" ]] || die "no $KIND config for $BENCH ($CFG_FILE)"
  grep -q '"prereg_sha256"' "$CFG_FILE" \
    || die "refused: $CONFIG pins no pre-registration (prereg_path + prereg_sha256); finish and pin its prereg first"
fi
POOL_ARGS=()
# tb verify without a list oracle-checks verify_tb.sh's default (Terminal-Bench) pool; swebench
# always needs its instance list (that default pool is not in its dataset)
if [[ "$VMKIND" == tb && ( "$KIND" != verify || -n "$TASK_LIST" || "$BENCH" == swebench ) ]]; then
  [[ -n "$TASK_LIST" ]] || die "$BENCH needs --task-list FILE (task names of the pinned dataset)"
  [[ -f "$TASK_LIST" ]] || die "--task-list $TASK_LIST: no such file"
  POOL="$(sed -e 's/#.*//' -e 's/[[:space:]]//g' "$TASK_LIST" | { grep -v '^$' || true; } | paste -sd, -)"
  [[ -n "$POOL" ]] || die "--task-list $TASK_LIST is empty"
  POOL_ARGS=(--task-pool "$POOL")
fi
VM="${VM:-pdrl-$BENCH-$KIND}"
PY="${PDRL_PY_LOCAL:-python3}"

# Parallel tries (config "parallel", or "-- --parallel N" which wins): an EDA run with more than
# one try in flight gets a bigger VM (each try is a caged CLI plus its own ngspice / grader).
PAR=1
CFG_JSON="$ROOT/src/pdrl_loop/configs/${CONFIG:-none}.json"
if [[ -f "$CFG_JSON" ]]; then
  PAR="$("$PY" -c 'import json,sys; v=json.load(open(sys.argv[1])).get("parallel") or 1; print(v if isinstance(v, int) else 1)' "$CFG_JSON" 2>/dev/null || echo 1)"
fi
for ((i = 0; i < ${#EXTRA[@]}; i++)); do
  case "${EXTRA[$i]}" in
    --parallel) PAR="${EXTRA[$((i + 1))]:-$PAR}" ;;
    --parallel=*) PAR="${EXTRA[$i]#--parallel=}" ;;
  esac
done
[[ "$PAR" =~ ^[0-9]+$ ]] || die "--parallel must be a whole number, got '$PAR'"
MACHINE="${MACHINE:-${PDRL_MACHINE_TYPE:-}}"
if [[ -n "$MACHINE" ]]; then
  MT="$MACHINE"
elif [[ "$VMKIND" == eda && "$PAR" -gt 1 ]]; then
  MT=n2-standard-32
elif [[ "$VMKIND" == tb && "$PAR" -gt 1 ]]; then
  MT=n2-standard-16
fi
# tb / swebench with parallel tries: one task image + container layer per try in flight
DISK=100
[[ "$VMKIND" == tb && "$PAR" -gt 1 ]] && DISK=200

say() { printf '+'; printf ' %q' "$@"; printf '\n'; }
run() { say "$@"; [[ $PRINT -eq 1 ]] || "$@"; }

if [[ $PLAN -eq 1 ]]; then
  ORACLE_ARGS=()
  if [[ "$VMKIND" != tb ]]; then
    ORACLE="${ORACLE:-$ROOT/results/oracle_2026-11-11/oracle_$BENCH.json}"
    ORACLE_ARGS=(--oracle-run "$ORACLE")
  fi
  # tb: the harbor oracle needs Docker (the VM); the local plan lists the pool unchecked
  [[ "$VMKIND" == tb ]] && ORACLE_ARGS=(--fake-model)
  run env PYTHONPATH="$ROOT/src" "$PY" -m pdrl_loop run --adapter "$ADAPTER" --config "$CONFIG" \
    --cap-usd "${CAP:-1000}" --dry-run --runs-root "${PDRL_STORE:-$HOME/pdrl-runs}/_dryrun" \
    "${ORACLE_ARGS[@]+"${ORACLE_ARGS[@]}"}" "${POOL_ARGS[@]+"${POOL_ARGS[@]}"}" \
    "${MODEL_ARGS[@]+"${MODEL_ARGS[@]}"}" "${EXTRA[@]+"${EXTRA[@]}"}"
  exit 0
fi

CREATED=0
cleanup() {
  local rc=$?
  if [[ $CREATED -eq 1 && $KEEP -eq 0 && $PRINT -eq 0 ]]; then
    echo "run_experiment: teardown of $VM (rc=$rc)" >&2
    bash "$F/teardown_sync.sh" "$VM" || echo "run_experiment: teardown_sync failed" >&2
    bash "$F/teardown_all.sh" "$VM" || echo "run_experiment: teardown_all FAILED: check the VM by hand" >&2
    bash "$F/teardown_verify.sh" || true
  fi
  exit $rc
}
trap cleanup EXIT

if [[ $PAID -eq 1 ]]; then
  export PDRL_PURPOSE="$KIND" PDRL_MAX_RUN_DURATION="${PDRL_MAX_RUN_DURATION-${HOURS}h}"
  export PDRL_DEADMAN_MIN="${PDRL_DEADMAN_MIN:-$((HOURS * 60))}"
else
  export PDRL_PURPOSE=verify
fi
run bash "$F/net_fw.sh"
run bash "$F/create_vm.sh" "$VM" "$VMKIND" "$MT" "${PDRL_ZONE:-us-west1-b}" "$DISK"
CREATED=1
run bash "$F/provision_vm.sh" "$VM"

VERIFY_LOG="$(mktemp "${TMPDIR:-/tmp}/pdrl_verify.XXXXXX")"
# why verify failed: its closing FAILED summary, else (it died before one, e.g. ship_code) its last line
verify_why() { { grep -E '^verify_(eda|tb): FAILED' "$VERIFY_LOG" || tail -1 "$VERIFY_LOG"; } | tail -1 | cut -c1-400; }
if [[ "$VMKIND" == eda ]]; then
  say bash "$F/verify_eda.sh" "$VM"
  if [[ $PRINT -eq 0 ]]; then
    bash "$F/verify_eda.sh" "$VM" 2>&1 | tee "$VERIFY_LOG" || die "verify failed on $VM: $(verify_why); not launching"
  fi
else
  # parallel tries: verify also runs PAR concurrent oracle tries of one task (tb_oracle.sh)
  export PDRL_ORACLE_PARALLEL="$PAR"
  say env PDRL_ORACLE_PARALLEL="$PAR" bash "$F/verify_tb.sh" "$VM" "${POOL:-}"
  if [[ $PRINT -eq 0 ]]; then
    bash "$F/verify_tb.sh" "$VM" ${POOL:+"$POOL"} 2>&1 | tee "$VERIFY_LOG" || die "verify failed on $VM: $(verify_why); not launching"
  fi
fi
[[ "$KIND" == verify ]] && exit 0
# Parallel tries grade SGAnalog / AnalogCoder concurrently (one OpenMP thread per grader): only
# when this VM's grade-parallel oracle pass gave the serial pass's verdicts on every task.
if [[ "$PAR" -gt 1 && $PRINT -eq 0 && ( "$BENCH" == sganalog || "$BENCH" == analogcoder ) ]]; then
  grep -q "^grade_parallel $BENCH rc=0 verdicts_identical=true" "$VERIFY_LOG" \
    || die "refused: parallel $PAR needs identical grade-parallel oracle verdicts for $BENCH (verify_eda.sh: $(grep "^grade_parallel $BENCH" "$VERIFY_LOG" | cut -c1-200)); not launching"
fi

# Parallel harbor tries: only when this VM's concurrent oracle tries of one task all passed
if [[ "$PAR" -gt 1 && $PRINT -eq 0 && "$VMKIND" == tb ]]; then
  grep -q "^tb_parallel n=$PAR all_passed=true" "$VERIFY_LOG" \
    || die "refused: parallel $PAR needs $PAR concurrent oracle tries passing on $VM (verify_tb.sh: $(grep '^tb_parallel' "$VERIFY_LOG" | cut -c1-200)); not launching"
fi

run bash "$F/push_keys.sh" "$VM"
run bash "$F/api_preflight.sh" "$VM"

ORACLE_ARGS=()
if [[ "$VMKIND" == eda ]]; then
  ODIR="$(sed -n 's/^.*PDRL_ORACLE_DIR=//p' "$VERIFY_LOG" | tail -1)"
  OUTD="$(sed -n 's/^OUTD=//p' "$VERIFY_LOG" | tail -1)"
  [[ $PRINT -eq 1 ]] && { ODIR='<VM oracle dir>'; OUTD='<verify dir>'; }
  [[ -n "$ODIR" ]] || die "verify printed no PDRL_ORACLE_DIR; not launching"
  ORACLE_ARGS=(--oracle-run "$ODIR/oracle_$BENCH.json")
  # $0 plan against the oracle this VM just produced; the cap must fit the plan
  run env PYTHONPATH="$ROOT/src" "$PY" -m pdrl_loop run --adapter "$ADAPTER" --config "$CONFIG" \
    --cap-usd "$CAP" --dry-run --runs-root "${PDRL_STORE:-$HOME/pdrl-runs}/_dryrun" \
    --oracle-run "$OUTD/oracle/oracle_$BENCH.json" "${MODEL_ARGS[@]+"${MODEL_ARGS[@]}"}" \
    "${EXTRA[@]+"${EXTRA[@]}"}"
fi

say bash "$F/launch_run.sh" "$VM" "$ADAPTER" --config "$CONFIG" --cap-usd "$CAP" \
  "${MODEL_ARGS[@]+"${MODEL_ARGS[@]}"}" "${ORACLE_ARGS[@]+"${ORACLE_ARGS[@]}"}" \
  "${POOL_ARGS[@]+"${POOL_ARGS[@]}"}" "${EXTRA[@]+"${EXTRA[@]}"}"
if [[ $PRINT -eq 1 ]]; then
  RID='<run id>'
else
  RID="$(bash "$F/launch_run.sh" "$VM" "$ADAPTER" --config "$CONFIG" --cap-usd "$CAP" \
    "${MODEL_ARGS[@]+"${MODEL_ARGS[@]}"}" "${ORACLE_ARGS[@]+"${ORACLE_ARGS[@]}"}" \
    "${POOL_ARGS[@]+"${POOL_ARGS[@]}"}" "${EXTRA[@]+"${EXTRA[@]}"}" | tail -1)"
  echo "run_experiment: launched $RID on $VM"
fi
say bash "$F/follow_run.sh" "$VM" "$RID"
if [[ $PRINT -eq 0 ]]; then
  for try in 1 2 3; do
    frc=0; bash "$F/follow_run.sh" "$VM" "$RID" || frc=$?
    [[ $frc -eq 2 ]] || break
    echo "run_experiment: follow stream lost (attempt $try/3); re-following" >&2
  done
  echo "run_experiment: run dir ${PDRL_STORE:-$HOME/pdrl-runs}/$RID (results.md, results.json)"
fi
[[ $PRINT -eq 1 ]] && echo "+ (teardown) bash $F/teardown_sync.sh $VM; bash $F/teardown_all.sh $VM; bash $F/teardown_verify.sh"
exit 0
