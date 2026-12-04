"""Beam-equation sanity check and ledger checker for the finger subassembly task.

The fixed 5 N requirement is measured by the harness's selected-part FEA. The
nominal dimensions below only sanity-check closed-form beam equations; they are
not measurements or evidence for a candidate. `evaluate` consumes real harness
measurements and fails closed when a required metric is missing.
"""
from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from typing import Mapping


@dataclass(frozen=True)
class FingerLoad:
    span_mm: float = 55.0
    width_mm: float = 12.0
    bending_depth_mm: float = 8.0
    payload_force_n: float = 5.0
    modulus_mpa: float = 2000.0  # conservative nominal PETG; physical coupon test required
    allowable_mpa: float = 45.0  # assumed design allowable, not a material certification


def analytic_load(case: FingerLoad = FingerLoad()) -> dict[str, float]:
    """Cantilever screening values, independent of candidate CAD geometry."""
    if min(case.span_mm, case.width_mm, case.bending_depth_mm, case.modulus_mpa,
           case.allowable_mpa) <= 0 or case.payload_force_n < 0:
        raise ValueError("dimensions and material values must be positive; force cannot be negative")
    moment_nmm = case.payload_force_n * case.span_mm
    section_modulus_mm3 = case.width_mm * case.bending_depth_mm**2 / 6.0
    stress_mpa = moment_nmm / section_modulus_mm3  # N/mm2
    inertia_mm4 = case.width_mm * case.bending_depth_mm**3 / 12.0
    deflection_mm = case.payload_force_n * case.span_mm**3 / (3 * case.modulus_mpa * inertia_mm4)
    return {
        "payload_force_n": case.payload_force_n,
        "root_moment_nmm": moment_nmm,
        "bending_stress_mpa": stress_mpa,
        "tip_deflection_mm": deflection_mm,
        "screening_safety_factor": case.allowable_mpa / stress_mpa if stress_mpa else float("inf"),
    }


# Frozen harness-owned gates. Requirement ids/metrics are also recorded in task.json.
REQUIRED_LIMITS: tuple[tuple[str, str, float], ...] = (
    ("achieved_range@FLEX", ">=", 65.0),
    ("motion_max_interference_mm3@FLEX", "<=", 1.0),
    ("mech_pivot_error_mm@FLEX", "<=", 0.5),
    ("hole_count", ">=", 2.0),
    ("min_hole_diameter_mm", ">=", 3.8),
    ("max_hole_diameter_mm", "<=", 4.8),
    ("part_bbox_x_mm@finger", ">=", 60.0),
    ("part_bbox_x_mm@finger", "<=", 70.0),
    ("part_bbox_y_mm@finger", ">=", 8.0),
    ("part_bbox_y_mm@finger", "<=", 14.0),
    ("bbox_x_mm", "<=", 105.0),
    ("bbox_y_mm", "<=", 25.0),
    ("bbox_z_mm", "<=", 25.0),
    ("mesh_watertight", "==", 1.0),
    ("support_fraction", "<=", 0.05),
    ("solid_count", "==", 2.0),
    ("is_valid", "==", 1.0),
)


def evaluate(metrics: Mapping[str, float], *, min_load_safety_factor: float = 2.0,
             max_load_deflection_mm: float = 1.0) -> tuple[bool, list[str]]:
    """Check a current-design harness ledger plus its FEA load result.

    Missing metrics fail closed. The harness print analyzer aggregates every solid.
    """
    failures: list[str] = []
    for key, op, limit in REQUIRED_LIMITS:
        value = metrics.get(key)
        if value is None or not isfinite(float(value)):
            failures.append(f"missing/non-finite {key}")
            continue
        passed = {"<=": value <= limit, ">=": value >= limit, "==": abs(value-limit) <= 1e-8}[op]
        if not passed:
            failures.append(f"{key}={value:g} violates {op} {limit:g}")
    for key, op, limit in (("safety_factor@LC1", ">=", min_load_safety_factor),
                           ("deflection_mm@LC1", "<=", max_load_deflection_mm)):
        value = metrics.get(key)
        if value is None or not isfinite(float(value)):
            failures.append(f"missing/non-finite {key}")
        elif not ({">=": value >= limit, "<=": value <= limit}[op]):
            failures.append(f"{key}={value:g} violates {op} {limit:g}")
    return not failures, failures


if __name__ == "__main__":
    print("Analytic 5 N finger load screening:", analytic_load())
