"""Tendon-driven hand checklist (lessons from the hand reference review, docs/HAND-REFERENCE.md).
Pure arithmetic over numbers a design already computes; no CAD. EVIDENCE: first-principles (take-up = spool radius x sweep angle); the 1.25 margin is a
rule of thumb (line creep, knot slack, servo end-stop trim), UNVERIFIED on hardware."""
from __future__ import annotations

import math

MARGIN = 1.25


def spool_takeup_mm(spool_core_radius_mm: float, sweep_deg: float = 180.0) -> float:
    return spool_core_radius_mm * math.radians(sweep_deg)


def check_tendon_hand(spool_core_radius_mm: float, grasp_need_mm: dict, sweep_deg: float = 180.0, margin: float = MARGIN,
                      has_return: bool = True, has_forearm_servo_bay: bool = True, has_palm_pad: bool = True) -> dict:
    """grasp_need_mm: {finger: tendon shortening (mm, magnitude) at the power-grip pose}. Returns {ok, travel_mm, margins, issues}."""
    travel = spool_takeup_mm(spool_core_radius_mm, sweep_deg)
    margins = {k: round(travel / abs(v), 2) for k, v in grasp_need_mm.items() if v}
    issues = [f"spool take-up {travel:.1f} mm < {margin}x grasp need for {k} ({m}x)" for k, m in margins.items() if m < margin]
    if not has_return:
        issues.append("no antagonist/elastic return on the dorsal side")
    if not has_forearm_servo_bay:
        issues.append("actuators not housed in a forearm bay")
    if not has_palm_pad:
        issues.append("no compliant palm/fingertip pad")
    return dict(ok=not issues, travel_mm=round(travel, 1), margins=margins, issues=issues)


def hand_metrics(servo_torque_nmm: float, spool_core_radius_mm: float, grasp_need_mm: dict, fingers_per_servo: int = 2, joint_arm_mm: float = 8.0,
                 finger_length_mm: float = 70.0, efficiency: float = 0.6, sweep_deg: float = 180.0, **flags) -> dict:
    """Hard-brief metrics: fingertip_force_n = servo torque / spool radius, shared across fingers_per_servo, x efficiency x (joint moment arm / finger
    length) (quasi-static, one dominant joint; friction folded into `efficiency`, ASSUMED) and tendon_check_fail = number of check_tendon_hand issues."""
    chk = check_tendon_hand(spool_core_radius_mm, grasp_need_mm, sweep_deg, **flags)
    f = servo_torque_nmm / spool_core_radius_mm / max(1, fingers_per_servo) * efficiency * joint_arm_mm / finger_length_mm
    return dict(fingertip_force_n=float(f), tendon_check_fail=float(len(chk["issues"])), issues=chk["issues"], travel_mm=chk["travel_mm"])
