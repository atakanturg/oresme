"""Specify -> Design -> Execute -> Simulate -> Validate -> Improve -> Deliver.

The loop is deliberately thin: model calls and engineering tools are injected, so the same loop
runs against any provider and any discipline backend.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Protocol

from .requirements import Requirement
from .validation import Measurement, ValidationReport, validate


class Backend(Protocol):
    def design(self, requirements: list[Requirement], feedback: str | None) -> object: ...
    def measure(self, design: object) -> list[Measurement]: ...


@dataclass
class RunResult:
    design: object
    report: ValidationReport
    iterations: int
    delivered: bool


def run(requirements: list[Requirement], backend: Backend, max_iters: int = 5,
        on_event: Callable[[str, object], None] = lambda *_: None) -> RunResult:
    feedback: str | None = None
    for i in range(1, max_iters + 1):
        design = backend.design(requirements, feedback)
        on_event("design", design)
        report = validate(requirements, backend.measure(design))
        on_event("validate", report)
        if report.all_pass:
            return RunResult(design, report, i, True)
        feedback = report.render()
    return RunResult(design, report, max_iters, False)
