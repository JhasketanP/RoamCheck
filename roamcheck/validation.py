"""Automated pass/fail validation of measured metrics against thresholds."""

from __future__ import annotations

import math
from dataclasses import dataclass

from .config import Threshold


@dataclass(frozen=True)
class Check:
    metric: str
    op: str  # "<=" or ">="
    limit: float
    value: float | None
    passed: bool

    @property
    def message(self) -> str:
        if self.value is None:
            return f"{self.metric}: not measured (required {self.op} {self.limit:g})"
        return f"{self.metric} = {self.value:.2f} (required {self.op} {self.limit:g})"


def validate(metrics: dict[str, float], thresholds: dict[str, Threshold]) -> list[Check]:
    """Evaluate every threshold; a missing/NaN metric fails (never silently passes)."""
    checks = []
    for metric, th in thresholds.items():
        value = metrics.get(metric)
        measured = value is not None and not math.isnan(value)
        for op, limit in (("<=", th.max), (">=", th.min)):
            if limit is None:
                continue
            if not measured:
                passed = False
            else:
                passed = bool(value <= limit if op == "<=" else value >= limit)
            checks.append(Check(metric, op, limit, float(value) if measured else None, passed))
    return checks
