"""ext:rtlv through the loop, and the macOS run-dir deny it needed ($0, offline).

* ``make_dataset("ext:rtlv")`` loads the four in-repo tasks with no clone, and a per-adapter
  config value resolves for it;
* on macOS the bare runner denies the run dir and the work root to every caged turn (the $0
  oracle check seeds reference solutions into ``<run>/oracle/``, next to the workspaces), and
  the Seatbelt profile re-allows the turn's own workspace AFTER that deny; on Linux the list
  is the adapter's own;
* a fake-model screen runs end to end with the real grader (needs iverilog).
"""
from __future__ import annotations

import dataclasses
import json
import shutil
import types
from pathlib import Path

import pytest

from pdrl_bench.ext_common import isolation as iso
from pdrl_loop.adapters import ext, make_dataset

REPO = Path(__file__).resolve().parents[1]


def test_dataset_loads_without_a_clone():
    ds = make_dataset("ext:rtlv", REPO)
    assert sorted(ds.all_ids()) == ["rtl_crc16_uart_tx", "rtl_uart_rx", "tb_async_fifo", "tb_spi_master"]
    assert ds.license() and ds.default_exclude == []
    assert {ds.category(r) for r in ds.all_ids()} == {"rtl", "tb"}
    cfg = json.loads((REPO / "src/pdrl_loop/configs/screen_claude.json").read_text())
    assert cfg["est_run_usd"]["ext:rtlv"] > 0 and "ext:rtlv" in cfg["est_run_usd_range"]
    terms = ds.leak_terms()
    assert terms is ds.leak_terms()  # cached; built from prompts, starter, reference, grader files


def _runner(tmp_path, platform, monkeypatch):
    monkeypatch.setattr(ext.sys, "platform", platform)
    ad = types.SimpleNamespace(protected_paths=lambda: [Path("/x/tasks")])
    return types.SimpleNamespace(
        ds=types.SimpleNamespace(ad=ad), out=tmp_path / "run", cfg={"work_root": str(tmp_path / "run" / "work")})


def test_macos_denies_run_dir_and_work_root(tmp_path, monkeypatch):
    r = _runner(tmp_path, "darwin", monkeypatch)
    prot = ext.BareExtRunner._protected(r)
    assert prot == ["/x/tasks", str(tmp_path / "run"), str(tmp_path / "run" / "work")]
    r = _runner(tmp_path, "linux", monkeypatch)
    assert ext.BareExtRunner._protected(r) == ["/x/tasks"]


def test_profile_reallows_own_workspace_after_the_run_dir_deny(tmp_path, monkeypatch):
    monkeypatch.setenv("EXT_BENCH_ROOT", str(tmp_path / "ext"))
    run = tmp_path / "run"
    ws = run / "work" / "workspaces" / "w1"
    ws.mkdir(parents=True)
    spec = iso.build_spec(task_dir=run / "work" / "tasks" / "t1", protected=[str(run)], read_only=[])
    spec = dataclasses.replace(spec, workspace=str(ws))
    prof = iso.render_profile(spec)
    deny = prof.index(f'(subpath "{iso.real(run)}")')
    allow = prof.rindex(f'(subpath "{iso.real(ws)}")')
    last_allow = prof.rindex("(allow file-read* file-write*")
    assert prof.index("(deny file-read* file-write*") < deny < last_allow < allow
    # the turn's private CLI dir (config, transcripts, TMPDIR), also under the run dir, too
    assert prof.rindex(f'(subpath "{iso.real(spec.cli_dir)}")') > last_allow


@pytest.mark.skipif(shutil.which("iverilog") is None, reason="iverilog missing")
def test_fake_screen_end_to_end(tmp_path, monkeypatch):
    from pdrl_loop import cli

    monkeypatch.setenv("EXT_BENCH_ROOT", str(tmp_path / "ext"))
    out = tmp_path / "runs"
    rc = cli.main([
        "run", "--adapter", "ext:rtlv", "--config", "screen_claude", "--cap-usd", "0", "--fake-model",
        "--runs-root", str(out), "--repo", str(REPO), "--no-index"])
    assert rc in (0, None)
    (run,) = [p for p in out.iterdir() if p.name.startswith("rtlv-")]
    split = json.loads((run / "split.json").read_text())
    assert split["dataset"] == "ext:rtlv"
    assert (run / "oracle_checks.json").is_file()
    oc = json.loads((run / "oracle_checks.json").read_text())
    assert "rtl_uart_rx" in json.dumps(oc)
