from __future__ import annotations

import operator
from dataclasses import dataclass
from enum import Enum


class Evidence(str, Enum):
    """How a result is known. Ordered weakest to strongest in practice, but never 'proven safe'."""
    ASSUMED = "assumed"                      # untested assumption
    CALCULATED = "calculated"                # deterministic calculation / measured from geometry
    SIMULATED = "simulated"                  # solver result; model fidelity limits apply
    NEEDS_PHYSICAL_TEST = "needs_physical_test"  # cannot be settled in software
    NEEDS_CERTIFICATION = "needs_certification"  # requires professional / regulatory sign-off


_OPS = {"<=": operator.le, ">=": operator.ge, "<": operator.lt, ">": operator.gt, "==": operator.eq}


@dataclass(frozen=True)
class Requirement:
    id: str
    text: str
    metric: str
    comparator: str
    target: float
    unit: str = ""
    tolerance: float = 0.0  # absolute slack applied to the target

    def __post_init__(self):
        if self.comparator not in _OPS:
            raise ValueError(f"bad comparator {self.comparator!r}")

    def satisfied_by(self, value: float) -> bool:
        t = self.target
        if self.comparator == "==":
            return abs(value - t) <= self.tolerance
        if self.comparator in ("<=", "<"):
            return _OPS[self.comparator](value, t + self.tolerance)
        return _OPS[self.comparator](value, t - self.tolerance)
