# Provenance of `pdrl_bench`

`pdrl_bench` is vendored from the AIDAChip monorepo (`AIDAChip-Inc/Technical_Architecture`),
commit `9349e8dcd23db9cdd51286ef5b5396f992c66499` (origin/main, 2026-11-11):

| Here | Monorepo source | Changes |
|------|-----------------|---------|
| `contracts.py` | `aida-evaluation/core/contracts.py` | docstring only |
| `ext_common/adapter.py`, `env.py`, `isolation.py`, `bare_driver.py` | `aida-evaluation/benchmarks/ext_common/` | import root renamed; `env.REPO_ROOT` can be set with `PDRL_REPO_ROOT`; the default `EXT_BENCH_ROOT` is `~/pdrl-ext-bench`; the product-only DB guard is removed; site-specific secret files the cage denies come from `PDRL_EXTRA_HOME_DENIES` |
| `ext_common/meter.py` | same | the product price catalog is removed (callers pass a pricer; `pdrl_loop` prices from `prices.json`) |
| `ext_common/workspace_driver.py` | same | slimmed to what the bare driver uses (turn limits, run record, seed / copy, in-flight watcher). The product chat-path driver and every backend import are cut |
| `analogcoder/`, `sganalog/`, `cvdp/`, `rtllm/`, `verilogeval/` | `aida-evaluation/benchmarks/<name>/` | import root renamed; `sganalog/report.py` and the tests that need the ext-bench gate CLI are not carried; READMEs: monorepo paths replaced |
| `ext_common/tests/test_ext_reaper.py` | same | none |

Not carried: the ext-bench gate and runner (`gate.py`, `runner.py`, `audit.py`, `report.py`,
`ecosystem.py`, `smoke_adapter.py`), which drive the product agents. The benchmark READMEs still
describe how the monorepo ran these adapters for its product agents (named there); in this
repository the adapters are graded through `pdrl_loop.adapters.ext` only.

`rtlv/` is not vendored: it was written here. Its four synthetic tasks (task text, RTL,
testbenches, seeded-defect variants) are committed under `rtlv/tasks/`; they are a clean-room
conversion of synthetic cases from an internal evaluation pack, with no third-party source
([adapter README](rtlv/README.md)).

`field/` is not vendored either: its eight working-habit tasks are committed under `field/tasks/`.
The requests are worded as they were typed in internal field tests (names removed); the workspaces
(macro-model netlists, reports, logs), the reference answers and the checkers are synthetic and were
written here; no third-party source ([adapter README](field/README.md)).

## Upstream benchmarks and licences

No upstream benchmark data is committed (`rtlv` and `field` have no upstream). Each other adapter clones its upstream repository at the pinned commit
into `$EXT_BENCH_ROOT/src/<name>` (or downloads the pinned dataset revision) and re-checks the
licence at preflight (`ExtBenchmarkAdapter.preflight`); only commercially usable licences pass.
Where this code reproduces upstream code or text, the upstream notice below applies to that part.

| Adapter | Upstream | Pin | Licence (as read at the pin) | Reproduced here |
|---------|----------|-----|------------------------------|-----------------|
| `analogcoder` | https://github.com/laiyao1/AnalogCoder | `591a865427bc1e271c8b1f3c88d8be13c350df4f` | MIT, "Copyright (c) 2026 Yao Lai" | grader helpers are executed from the clone at runtime (`upstream_grade.py`), not copied; the pass@k estimator follows the paper |
| `sganalog` | https://github.com/Li-Yueting/SGAnalog | `ebd7e694b79cbe8475c42bd41cf4620c5d537a0f` | Apache-2.0 (code and dataset) | `_grader.py`: the per-task sizing score is a line-for-line copy of upstream `sizing_eval.cmd_score` (Apache-2.0) |
| `cvdp` | https://github.com/NVlabs/cvdp_benchmark + dataset `nvidia/cvdp-benchmark-dataset` | harness `8e894cf74414ab1eaea1e2b4e80a02f123df07b6`; dataset revision `5b807d945f6a99aa645f7e43a64a2115e281b4bf` | harness Apache-2.0 (with NOTICE); dataset Apache-2.0 / CC-BY-4.0 per datapoint, rows marked "License not specified" are excluded | `adapter.py`: the per-category guidance sentences are reproduced verbatim from upstream (Apache-2.0) |
| `rtllm` | https://github.com/hkust-zhiyao/RTLLM | `51ed553d0ffd32797a1a0a13e051656bf302c81f` | MIT, "Copyright (c) 2024 Nora Lu" | none (read at runtime) |
| `verilogeval` | https://github.com/NVlabs/verilog-eval | `c498220d0a52248f8e3fdffe279075215bde2da6` | MIT, "Copyright (c) 2023-2024 NVIDIA Research Projects" | none (read at runtime) |
| `tb` (Terminal-Bench 2.1, `pdrl_loop/adapters/tb.py`) | via `harbor` | digest in `pdrl_loop/tb_pin.json` | Apache-2.0; harbor Apache-2.0 | none |

The full licence texts, copied verbatim from each upstream repository at the pin, are in
[`LICENSES/`](../../LICENSES/README.md): AnalogCoder (MIT), SGAnalog (Apache-2.0), the CVDP
harness (Apache-2.0 + NOTICE), the CVDP dataset (LICENSE + NOTICE at the dataset revision),
RTLLM (MIT), VerilogEval (MIT, with the human-eval notice) and harbor (Apache-2.0, tag
`v0.25.0`).

TODO: the Terminal-Bench 2.1 dataset licence text (Apache-2.0 as recorded in `tb_pin.json`).
The dataset is pinned by a harbor registry digest, not a git commit, so no pinned upstream
`LICENSE` file could be fetched; add it once the digest is mapped to a source revision.
