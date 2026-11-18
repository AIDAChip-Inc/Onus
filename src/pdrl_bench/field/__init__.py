"""FIELD: in-repo synthetic working-habit tasks. See README.md."""
from pdrl_bench.field.adapter import TASKS_DIR, FieldAdapter


def make_adapter(**kw) -> FieldAdapter:
    return FieldAdapter(**kw)


__all__ = ["TASKS_DIR", "FieldAdapter", "make_adapter"]
