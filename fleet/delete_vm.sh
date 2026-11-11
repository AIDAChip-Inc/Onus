#!/bin/bash
# Tear down ONE VM: remove the key file on it first (best effort), then delete the
# instance (boot disk auto-deletes), then list anything still labelled project=pdrl-eval.
#   bash delete_vm.sh NAME
set -euo pipefail
source "$(dirname "$0")/common.sh"
NAME="${1:?name}"; ZONE="$(vm_zone "$NAME")"
vssh "$NAME" 'f=$HOME/.pdrl/model_keys.env; if [ -f "$f" ]; then shred -u "$f" && echo keys-file-removed; else echo no-keys-file; fi' \
  || echo "WARN: could not reach $NAME to remove the key file (the VM is deleted next anyway)"
G compute instances delete "$NAME" --zone "$ZONE" --delete-disks=all
jq '. + {deleted_utc: (now|todate)}' "$PDRL_VMS/$NAME.json" > "$PDRL_VMS/$NAME.json.tmp" \
  && mv "$PDRL_VMS/$NAME.json.tmp" "$PDRL_VMS/$NAME.json"
bash "$(dirname "$0")/list.sh"
