"""RTLLM v2 external benchmark (ARtl). See README.md."""
from pdrl_bench.rtllm.adapter import PINNED_COMMIT, READING_SLICE, WEAK_TESTBENCHES, RTLLMAdapter


def make_adapter(**kw) -> RTLLMAdapter:
    return RTLLMAdapter(**kw)


__all__ = ["PINNED_COMMIT", "READING_SLICE", "WEAK_TESTBENCHES", "RTLLMAdapter", "make_adapter"]
