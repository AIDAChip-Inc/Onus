#!/bin/bash
# Teardown: shred the model-key env files on each VM, delete the project=pdrl-eval instances
# (all zones, disks auto-delete), leftover labelled disks, the fleet firewall rule(s), subnet and VPC.
#   bash teardown_all.sh            every live project=pdrl-eval VM, then the shared network
#   bash teardown_all.sh NAME ...   ONLY those VMs (and their leftover disks); the shared firewall,
#                                   subnet and VPC go only when no project=pdrl-eval VM is left
#                                   (another session's VM keeps its network and SSH rule)
set -euo pipefail
source "$(dirname "$0")/common.sh"
set +e
VMS=("$@")
NAMED=${#VMS[@]}
if [[ $NAMED -eq 0 ]]; then while read -r n; do [[ -n "$n" ]] && VMS+=("$n"); done < <(live_vms); fi
named() { local n; for n in ${VMS[@]+"${VMS[@]}"}; do [[ "$n" == "$1" ]] && return 0; done; return 1; }
for NAME in ${VMS[@]+"${VMS[@]}"}; do
  echo "== keys on $NAME"
  vssh "$NAME" 'f=$HOME/.pdrl/model_keys.env; if [ -f "$f" ]; then shred -u "$f" && echo keys-file-removed; else echo no-keys-file; fi; ls -la $HOME/.pdrl; pkill -u pdrl -f cage_fwd.py; true'
done
echo "== delete instances"
G compute instances list --filter="labels.project=pdrl-eval" --format="value(name,zone.basename())" | while read -r n z; do
  [[ -z "$n" ]] && continue
  if [[ $NAMED -gt 0 ]] && ! named "$n"; then echo "keep $n (not named)"; continue; fi
  G compute instances delete "$n" --zone "$z" --delete-disks=all; echo "delete $n rc=$?"
  [[ -f "$PDRL_VMS/$n.json" ]] && jq '. + {deleted_utc: (now|todate)}' "$PDRL_VMS/$n.json" > "$PDRL_VMS/$n.json.tmp" && mv "$PDRL_VMS/$n.json.tmp" "$PDRL_VMS/$n.json"
done
echo "== delete leftover disks"
G compute disks list --filter="labels.project=pdrl-eval" --format="value(name,zone.basename())" | while read -r n z; do
  [[ -z "$n" ]] && continue
  if [[ $NAMED -gt 0 ]] && ! named "$n"; then echo "keep disk $n (not named)"; continue; fi
  G compute disks delete "$n" --zone "$z"; echo "delete disk $n rc=$?"; done
LEFT=$(G compute instances list --filter="labels.project=pdrl-eval" --format="value(name)" | grep -c .)
if [[ $NAMED -gt 0 && "$LEFT" -gt 0 ]]; then
  echo "== keep firewall rules + network: $LEFT other project=pdrl-eval VM(s) still use them"
  exit 0
fi
echo "== delete firewall rules + network"
for fw in $(G compute firewall-rules list --filter="network~pdrl-eval-net OR description~project=pdrl-eval OR name~^pdrl-eval" --format="value(name)"); do
  G compute firewall-rules delete "$fw"; echo "delete fw $fw rc=$?"; done
G compute networks subnets delete "$PDRL_SUBNET" --region "$PDRL_REGION"; echo "delete subnet rc=$?"
G compute networks delete "$PDRL_NET"; echo "delete network rc=$?"
