# Third-party licences

Upstream licence texts for the benchmarks the vendored adapters in `src/pdrl_bench/` run
against, copied verbatim from each upstream repository at the pinned commit (or dataset
revision) recorded in [`src/pdrl_bench/PROVENANCE.md`](../src/pdrl_bench/PROVENANCE.md). They
apply to the upstream code and text these adapters reproduce or execute. PD-RL itself has no
project licence yet; one is chosen when it is open-sourced.

| File | Upstream | Pin | Licence |
|------|----------|-----|---------|
| `analogcoder.MIT.txt` | https://github.com/laiyao1/AnalogCoder `LICENSE` | `591a865427bc1e271c8b1f3c88d8be13c350df4f` | MIT |
| `sganalog.Apache-2.0.txt` | https://github.com/Li-Yueting/SGAnalog `LICENSE` | `ebd7e694b79cbe8475c42bd41cf4620c5d537a0f` | Apache-2.0 |
| `cvdp_benchmark.Apache-2.0.txt` | https://github.com/NVlabs/cvdp_benchmark `LICENSE` | `8e894cf74414ab1eaea1e2b4e80a02f123df07b6` | Apache-2.0 |
| `cvdp_benchmark.NOTICE.txt` | https://github.com/NVlabs/cvdp_benchmark `NOTICE` | same | NOTICE |
| `cvdp-benchmark-dataset.LICENSE.txt` | https://huggingface.co/datasets/nvidia/cvdp-benchmark-dataset `LICENSE` | revision `5b807d945f6a99aa645f7e43a64a2115e281b4bf` | CC-BY-4.0 (non-code) + Apache-2.0 (code) |
| `cvdp-benchmark-dataset.NOTICE.txt` | same, `NOTICE` | same | per-datapoint attribution |
| `rtllm.MIT.txt` | https://github.com/hkust-zhiyao/RTLLM `LICENSE` | `51ed553d0ffd32797a1a0a13e051656bf302c81f` | MIT |
| `verilog-eval.MIT.txt` | https://github.com/NVlabs/verilog-eval `LICENSE` | `c498220d0a52248f8e3fdffe279075215bde2da6` | MIT (includes the human-eval MIT notice) |
| `harbor.Apache-2.0.txt` | https://github.com/harbor-framework/harbor `LICENSE` | tag `v0.25.0` (`fdba28fc411e47e8765420a1a063b4918fce3def`) | Apache-2.0 |

Not yet here (TODO, see PROVENANCE.md): the Terminal-Bench 2.1 dataset licence text. That
dataset is pinned by a harbor registry digest (`src/pdrl_loop/tb_pin.json`), not by a git
commit, so there is no pinned upstream `LICENSE` file to copy.
