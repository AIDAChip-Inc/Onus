"""CVDP adapter (NVIDIA Comprehensive Verilog Design Problems) for the ext-bench leg.

Code only: no CVDP task text, harness or solution is stored in the repo; everything
is fetched at the pinned revision into ``EXT_BENCH_ROOT/src``. See README.md.
"""
from __future__ import annotations


def make_adapter():
    from pdrl_bench.cvdp.adapter import CvdpAdapter

    return CvdpAdapter()
