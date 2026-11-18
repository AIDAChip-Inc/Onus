"""RTLV: in-repo synthetic RTL-design and verification tasks. See README.md."""
from pdrl_bench.rtlv.adapter import TASKS_DIR, RTLVAdapter


def make_adapter(**kw) -> RTLVAdapter:
    return RTLVAdapter(**kw)


__all__ = ["TASKS_DIR", "RTLVAdapter", "make_adapter"]
