"""Native (Docker-free) execution of a CVDP datapoint's own test harness.

Upstream (``NVlabs/cvdp_benchmark`` ``src/repository.py``) restores the input
context, the model's output files and the harness files into one issue
directory, then for every service in the harness ``docker-compose.yml`` runs
``docker compose run`` in the ``nvidia/cvdp-sim`` image with these mounts::

    <issue>/{docs,rundir,rtl,verif,src} -> /code/{...}     (docker_cmd)
    <issue>/src                         -> /src  (ro)      (compose volume)
    working dir                         -> /code/rundir

and sums the services' exit codes: the datapoint **passes iff every service
exits 0** (``obj_harness``: ``error += result['result']``).

This module reproduces that natively (execution-level divergences -- host OS,
scrubbed env, no directory-size quota, timeout scope -- are listed in README.md):
the same issue-dir layout, the
same per-service command and ``env_file`` variables, the container paths
``/code/``, ``/src`` and ``/rundir/`` rewritten to the issue directory (path
relocation only -- no test logic is touched), and the same pass rule. The
simulator stack matches the upstream image pins: Icarus Verilog 13, cocotb
2.0.1 and pytest 8.3.2 in ``$EXT_BENCH_ROOT/venv_cvdp``.

Only services that run in the stock simulator image are supported natively
(``image: __OSS_SIM_IMAGE__``, or ``build:`` of a Dockerfile that is just
``FROM __OSS_SIM_IMAGE__``). Anything else -- extra packages installed at
container build/run time, extra volumes, commercial EDA images -- is reported
by :func:`native_support` and excluded from the slice rather than approximated.

Stdlib + PyYAML only; never imports ``app.*``; never calls a model.
"""
from __future__ import annotations

import contextlib
import os
import re
import shutil
import signal
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from pdrl_bench.ext_common.env import assert_outside_repo, ext_bench_root

OSS_IMAGE = "__OSS_SIM_IMAGE__"
#: Upstream DOCKER_TIMEOUT default (config_manager.py): 600 s per service.
SERVICE_TIMEOUT_S = 600
_ISSUE_DIRS = ("docs", "rundir", "rtl", "verif", "src")


def cvdp_python() -> Path:
    """Interpreter of the CVDP-pinned grader venv (cocotb 2.0.1, pytest 8.3.2)."""
    return Path(os.environ.get("CVDP_PYTHON", str(ext_bench_root() / "venv_cvdp" / "bin" / "python")))


@dataclass
class ServiceResult:
    name: str
    returncode: int
    seconds: float
    log_tail: str
    summary: str = ""


@dataclass
class HarnessResult:
    passed: bool
    services: list[ServiceResult] = field(default_factory=list)
    error: str | None = None  # infrastructure error (not a design failure)

    def detail(self) -> dict:
        return {
            "services": [
                {"name": s.name, "rc": s.returncode, "seconds": round(s.seconds, 1),
                 "summary": s.summary, "log_tail": s.log_tail}
                for s in self.services
            ],
        }


def _compose(harness: dict[str, str]) -> dict:
    raw = harness.get("docker-compose.yml")
    if raw is None:
        raise ValueError("harness has no docker-compose.yml (LLM-judged datapoint; not supported)")
    data = yaml.safe_load(raw)
    if not isinstance(data, dict) or not isinstance(data.get("services"), dict):
        raise ValueError("docker-compose.yml has no services")
    return data


def _dockerfile_is_stock(text: str) -> bool:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip() and not ln.strip().startswith("#")]
    return lines == [f"FROM {OSS_IMAGE}"]


def native_support(harness: dict[str, str]) -> tuple[bool, str]:
    """Whether every service can run natively with the stock simulator stack."""
    try:
        data = _compose(harness)
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)
    for name, svc in data["services"].items():
        svc = svc or {}
        if "build" in svc:
            ctx = svc["build"] if isinstance(svc["build"], str) else (svc["build"] or {}).get("context", ".")
            dfile = "Dockerfile" if isinstance(svc["build"], str) else (svc["build"] or {}).get("dockerfile", "Dockerfile")
            rel = os.path.normpath(os.path.join(ctx or ".", dfile or "Dockerfile"))
            text = harness.get(rel)
            if text is None or not _dockerfile_is_stock(text):
                return False, f"service {name}: custom image build ({rel})"
        elif svc.get("image") != OSS_IMAGE:
            return False, f"service {name}: image {svc.get('image')!r} is not the stock simulator"
        for vol in svc.get("volumes") or []:
            if not str(vol).replace(" ", "").startswith("./src/:/src/"):
                return False, f"service {name}: extra volume {vol!r}"
        cmd = svc.get("command")
        cmd_s = " ".join(cmd) if isinstance(cmd, list) else str(cmd or "")
        if not cmd_s.strip():
            return False, f"service {name}: no command"
        if re.search(r"\bpip\s+install\b|\bapt(-get)?\b|\bcurl\b|\bwget\b", cmd_s):
            return False, f"service {name}: installs packages at run time"
    return True, "ok"


def _relocate(text: str, issue: Path) -> str:
    """Rewrite the container's absolute paths to the native issue directory.

    ``/code/X`` -> ``<issue>/X``; ``/src`` -> ``<issue>/src``; ``/rundir/`` ->
    ``<issue>/_rundir/``. Only absolute paths (not preceded by a word char,
    ``.``, ``/`` or ``-``) are rewritten, so relative ``./src/`` is untouched.
    """
    root = str(issue)
    pre = r"(?<![\w./-])"
    text = re.sub(pre + r"/code(?=/|\b)", root, text)
    text = re.sub(pre + r"/src(?=/|\b)", root + "/src", text)
    text = re.sub(pre + r"/rundir(?=/|\b)", root + "/_rundir", text)
    return text


def _parse_env_file(text: str) -> dict[str, str]:
    env: dict[str, str] = {}
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, v = s.split("=", 1)
        v = v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
            v = v[1:-1]
        env[k.strip()] = v
    return env


def _write(base: Path, rel: str, content: str | bytes) -> None:
    p = base / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, bytes):
        p.write_bytes(content)
    else:
        p.write_text(content, encoding="utf-8")


def _summary(log: str) -> str:
    for line in reversed(log.splitlines()):
        if re.search(r"=+ .*(passed|failed|error).* =+", line):
            return line.strip("= ").strip()
    return ""


def run_harness(
    issue: Path,
    *,
    context: dict[str, str],
    candidate: dict[str, str | bytes],
    harness: dict[str, str],
    timeout_s: int = SERVICE_TIMEOUT_S,
) -> HarnessResult:
    """Build ``issue`` like upstream and run every compose service natively.

    Order mirrors upstream: input context, then the candidate (model or gold)
    output files, then the harness files (so a candidate can never replace a
    test file).
    """
    issue = assert_outside_repo(issue)
    if issue.exists():
        shutil.rmtree(issue)
    for d in _ISSUE_DIRS:
        (issue / d).mkdir(parents=True, exist_ok=True)
    (issue / "_rundir" / "harness").mkdir(parents=True, exist_ok=True)
    for rel, txt in context.items():
        _write(issue, rel, txt)
    for rel, txt in candidate.items():
        _write(issue, rel, txt)
    for rel, txt in harness.items():
        _write(issue, rel, _relocate(txt, issue) if rel.startswith("src/") else txt)

    py = cvdp_python()
    if not py.exists():
        return HarnessResult(False, error=f"CVDP grader venv missing: {py}")
    if shutil.which("iverilog") is None:
        return HarnessResult(False, error="iverilog not on PATH")
    ok, why = native_support(harness)
    if not ok:
        return HarnessResult(False, error=f"not natively runnable: {why}")

    data = _compose(harness)
    results: list[ServiceResult] = []
    for name, svc in data["services"].items():
        svc = svc or {}
        env = {k: v for k, v in os.environ.items()
               if k in ("HOME", "USER", "LANG", "LC_ALL", "TMPDIR", "SHELL")}
        env["PATH"] = f"{py.parent}:{os.environ.get('PATH', '/usr/bin:/bin')}"
        env_files = svc.get("env_file") or []
        for ef in [env_files] if isinstance(env_files, str) else env_files:
            p = issue / ef
            if p.is_file():
                env.update({k: _relocate(v, issue) for k, v in _parse_env_file(p.read_text()).items()})
        senv = svc.get("environment") or {}
        if isinstance(senv, list):
            senv = dict(x.split("=", 1) for x in senv if "=" in x)
        env.update({str(k): _relocate(str(v), issue) for k, v in senv.items()})
        cmd = svc.get("command")
        cmd_s = " ".join(cmd) if isinstance(cmd, list) else str(cmd)
        cmd_s = _relocate(cmd_s, issue)
        wd = Path(_relocate(svc.get("working_dir") or "/code/rundir", issue))
        wd.mkdir(parents=True, exist_ok=True)
        t0 = time.monotonic()
        # Own process group so a timeout kills the whole tree (pytest -> vvp), like
        # upstream's kill_process_tree; otherwise a hung simulator outlives the grade.
        proc = subprocess.Popen(["/bin/sh", "-c", cmd_s], cwd=str(wd), env=env, text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                start_new_session=True)
        try:
            out, _ = proc.communicate(timeout=timeout_s)
            rc, log = proc.returncode, out or ""
        except subprocess.TimeoutExpired:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGKILL)
            out, _ = proc.communicate()
            rc = 124
            log = f"TIMEOUT after {timeout_s}s\n" + (out or "")[-4000:]
        (issue / f"_service_{name}.log").write_text(log)
        results.append(ServiceResult(name, rc, time.monotonic() - t0, log[-3000:], _summary(log)))
    passed = all(r.returncode == 0 for r in results) and bool(results)
    return HarnessResult(passed, results)
