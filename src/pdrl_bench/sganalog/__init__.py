"""SGAnalog external benchmark adapter (ACustom). See README.md in this directory."""
from __future__ import annotations

from pdrl_bench.sganalog.adapter import READING_SLICE, SGAnalogAdapter


def make_adapter(**kw) -> SGAnalogAdapter:
    return SGAnalogAdapter(**kw)


__all__ = ["READING_SLICE", "SGAnalogAdapter", "make_adapter"]
