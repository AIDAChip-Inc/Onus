"""Fleet fixes found while preparing the vlm040 functional run ($0, no gcloud, no real ssh).

* verify_eda.sh exits non-zero, with a closing summary of the failed steps, when any step fails
  (it used to print "rc=1" and exit 0, so a broken VM still looked verified);
* the remote cage probes run without model keys (verify runs before push_keys.sh; sourcing the
  missing ~/.pdrl/model_keys.env under set -e killed them with rc=1 before the probe ran);
* create_vm.sh drops a stale known_hosts pin for a reused ephemeral IP;
* provision_vm.sh's first ssh also retries a banner-exchange timeout (slow pd-standard boot).
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
from test_fleet_scripts import _env, _git_repo

FLEET = Path(__file__).resolve().parents[1] / "fleet"

# ssh stub: logs each remote command; a command matching $FAIL_PAT exits 5; the grade-parallel
# oracle prints its comparison line ($IDENT, default true).
_SSH = r"""#!/bin/bash
cmd="${@: -1}"
printf '%s\0' "$cmd" >> "$STUB_DIR/ssh.log"
case "$cmd" in *"cat >"*) cat > /dev/null ;; esac
if [[ -n "${FAIL_PAT:-}" && "$cmd" == *"$FAIL_PAT"* ]]; then echo "stub failure" >&2; exit 5; fi
case "$cmd" in *grade_parallel*) echo "{\"verdicts_identical\": ${IDENT:-true}}" ;; esac
exit 0
"""


def _verify(tmp: Path, **extra) -> subprocess.CompletedProcess:
    stub = tmp / "stub"
    (stub / "bin").mkdir(parents=True)
    for name, text in (("ssh", _SSH), ("rsync", "#!/bin/bash\nexit 0\n")):
        p = stub / "bin" / name
        p.write_text(text)
        p.chmod(0o755)
    env = _env(tmp)
    env.update(
        STUB_DIR=str(stub),
        PATH=f"{stub / 'bin'}:{env['PATH']}",
        PDRL_REPO_LOCAL=str(_git_repo(tmp / "repo")),
        **extra,
    )
    vms = tmp / "store" / "_fleet_state" / "vms"
    vms.mkdir(parents=True)
    (vms / "pdrl-eda.ip").write_text("10.0.0.9\n")
    (vms / "pdrl-eda.json").write_text('{"name":"pdrl-eda","zone":"us-west1-b"}\n')
    return subprocess.run(
        ["bash", str(FLEET / "verify_eda.sh"), "pdrl-eda"],
        capture_output=True, text=True, env=env, timeout=120,
    )


def test_verify_eda_passes_when_every_step_passes(tmp_path):
    p = _verify(tmp_path)
    assert p.returncode == 0, p.stdout + p.stderr
    assert "verify_eda: all steps passed" in p.stdout and "FAILED" not in p.stdout
    assert "PDRL_ORACLE_DIR=" in p.stdout


@pytest.mark.parametrize(
    "knobs, want",
    [
        ({"FAIL_PAT": "cage_tools_probe.sh ext:sganalog"}, "cage_tools sganalog rc=5"),
        ({"FAIL_PAT": "remote/cage_check.sh ext:cvdp"}, "cage_check cvdp rc=5"),
        ({"FAIL_PAT": "oracle_all.py ext:rtllm /"}, "oracle rtllm rc=5"),
        ({"IDENT": "false"}, "grade_parallel sganalog verdicts_identical=false"),
    ],
)
def test_verify_eda_exits_nonzero_and_names_each_failed_step(tmp_path, knobs, want):
    p = _verify(tmp_path, **knobs)
    assert p.returncode == 1, p.stdout + p.stderr
    last = [ln for ln in p.stdout.splitlines() if ln.startswith("verify_eda: FAILED")]
    assert len(last) == 1 and want in last[0], p.stdout
    assert "all steps passed" not in p.stdout
    # every step still ran (the records of the others are kept) and the oracle hint still prints
    assert "ac_diag rc=0" in p.stdout and "PDRL_ORACLE_DIR=" in p.stdout


def test_run_experiment_refuses_to_launch_after_a_failed_verify():
    s = (FLEET.parent / "scripts" / "run_experiment.sh").read_text()
    assert '| tee "$VERIFY_LOG" \\\n      || die "verify failed on $VM' in s
    assert '| tee "$VERIFY_LOG" || die "verify failed on $VM; not launching"' in s


def _remote_probe(tmp: Path, script: str, keys: str | None) -> tuple[subprocess.CompletedProcess, str]:
    home = tmp / "home"
    (home / "pdrl" / "loop").mkdir(parents=True)
    out = tmp / "py_env"
    py = tmp / "py"
    py.write_text(f'#!/bin/bash\necho "key=${{ANTHROPIC_API_KEY:-none}}" > {out}\n')
    py.chmod(0o755)
    keyfile = home / ".pdrl" / "model_keys.env"
    if keys is not None:
        keyfile.parent.mkdir(parents=True)
        keyfile.write_text(keys)
    (home / "pdrl" / "box_env.sh").write_text(
        f"export PDRL_PY={py} PDRL_REPO=$HOME/pdrl PDRL_KEYS_FILE={keyfile}\n"
    )
    env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
    env["HOME"] = str(home)
    p = subprocess.run(
        ["bash", str(FLEET / "remote" / script), "ext:sganalog", str(tmp / "out")],
        capture_output=True, text=True, env=env, timeout=30,
    )
    return p, out.read_text() if out.exists() else ""


@pytest.mark.parametrize("script", ["cage_check.sh", "cage_tools_probe.sh"])
def test_remote_probe_runs_without_keys_and_says_so(tmp_path, script):
    p, seen = _remote_probe(tmp_path, script, None)
    assert p.returncode == 0, p.stderr
    assert "no model keys on this VM" in p.stderr and "skipping the key-injection check" in p.stderr
    assert seen.strip() == "key=none"


@pytest.mark.parametrize("script", ["cage_check.sh", "cage_tools_probe.sh"])
def test_remote_probe_loads_keys_when_present(tmp_path, script):
    p, seen = _remote_probe(tmp_path, script, "export ANTHROPIC_API_KEY=sk-test-not-real\n")
    assert p.returncode == 0, p.stderr
    assert "no model keys" not in p.stderr and seen.strip() == "key=sk-test-not-real"


def test_paid_run_still_requires_keys():
    """run_detached.sh (the paid job) keeps the hard key load: a run without keys must not start."""
    s = (FLEET / "remote" / "run_detached.sh").read_text()
    assert 'set -a; . "$PDRL_KEYS_FILE"; set +a' in s


def test_create_vm_forgets_a_reused_ip_and_first_ssh_retries_timeouts():
    cv = (FLEET / "create_vm.sh").read_text()
    i_ip, i_rm = cv.index('echo "$IP" > "$PDRL_VMS/$NAME.ip"'), cv.index('ssh-keygen -R "$IP" -f "$KNOWN"')
    assert i_ip < i_rm
    pv = (FLEET / "provision_vm.sh").read_text()
    assert "grep -q -E 'Permission denied \\(publickey|timed out'" in pv
