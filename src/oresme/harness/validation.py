from __future__ import annotations

from dataclasses import dataclass, field

from .requirements import Evidence, Requirement


@dataclass
class Measurement:
    metric: str
    value: float
    evidence: Evidence
    source: str  # tool / solver / calculation that produced it


@dataclass
class Finding:
    requirement: Requirement
    status: str  # "pass" | "fail" | "unmeasured"
    measurement: Measurement | None = None


@dataclass
class ValidationReport:
    findings: list[Finding] = field(default_factory=list)

    @property
    def all_pass(self) -> bool:
        return bool(self.findings) and all(f.status == "pass" for f in self.findings)

    def failures(self) -> list[Finding]:
        return [f for f in self.findings if f.status != "pass"]

    def render(self) -> str:
        lines = []
        for f in self.findings:
            m = f.measurement
            detail = f"{m.value}{f.requirement.unit} [{m.evidence.value} via {m.source}]" if m else "no measurement"
            r = f.requirement
            lines.append(f"{f.status.upper():9} {r.id}: {r.text} -> {detail}  (needs {r.comparator} {r.target:g}{r.unit})")
        lines.append(
            "Note: passing these checks is not proof of safety or regulatory compliance; "
            "items marked assumed / needs_physical_test / needs_certification remain open."
        )
        return "\n".join(lines)


def validate(requirements: list[Requirement], measurements: list[Measurement]) -> ValidationReport:
    by_metric = {m.metric: m for m in measurements}
    report = ValidationReport()
    for r in requirements:
        m = by_metric.get(r.metric)
        if m is None:
            report.findings.append(Finding(r, "unmeasured"))
        elif m.evidence in (Evidence.ASSUMED, Evidence.NEEDS_PHYSICAL_TEST, Evidence.NEEDS_CERTIFICATION):
            # An assumption can never satisfy a requirement by itself.
            report.findings.append(Finding(r, "unmeasured", m))
        else:
            report.findings.append(Finding(r, "pass" if r.satisfied_by(m.value) else "fail", m))
    return report
