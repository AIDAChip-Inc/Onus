#!/bin/bash
# (run user) harbor (version pinned in loop/pdrl_loop/tb_pin.json) in its own venv, then the
# PINNED Terminal-Bench 2.1 dataset (tb_pin.json "spec" = <dataset>@<digest>) into harbor's
# cache. Task images are pulled/built by the $0 oracle runs on the candidate tasks
# (tb_oracle.sh). If this harbor does not accept the @<digest> form, the bare dataset is
# downloaded instead and ~/pdrl/tb_pin_status.json says so: the loop then runs the bare name
# and every run's recorded dataset digest is checked against the pin (results stage,
# tb_oracle.sh), so an unpinned dataset can never produce a verified result.
set -euxo pipefail
PIN="$(cd "$(dirname "$0")/../../loop/pdrl_loop" && pwd)/tb_pin.json"
pin() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))[sys.argv[2]])' "$PIN" "$1"; }
HV="$(pin harbor_version)"; SPEC="$(pin spec)"; DS="$(pin dataset)"; REF="$(pin ref)"
H=$HOME/pdrl/venv_harbor/bin/harbor
[ -x $H ] || python3 -m venv $HOME/pdrl/venv_harbor
$HOME/pdrl/venv_harbor/bin/pip install -q "harbor==$HV"
[ "$($H --version | awk '{print $NF}')" = "$HV" ]
cd $HOME
if $H download "$SPEC" --cache > $HOME/pdrl/tb_download.log 2>&1; then
  accepted=true
else
  accepted=false
  echo "WARN: harbor $HV rejected the pinned spec $SPEC; downloading $DS and checking digests per run" >&2
  $H download "$DS" --cache >> $HOME/pdrl/tb_download.log 2>&1
fi
tail -5 $HOME/pdrl/tb_download.log
python3 - "$accepted" "$SPEC" "$DS" "$REF" "$HV" > $HOME/pdrl/tb_pin_status.json <<'PY'
import json, sys, time
acc, spec, ds, ref, hv = sys.argv[1:]
print(json.dumps({"spec_accepted": acc == "true", "spec": spec, "dataset": ds, "ref": ref, "harbor_version": hv,
                  "use": spec if acc == "true" else ds, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}))
PY
cat $HOME/pdrl/tb_pin_status.json
du -sh $HOME/.cache/harbor 2>/dev/null || true
echo TB_PROVISION_DONE
