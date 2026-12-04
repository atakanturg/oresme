"""Shared helpers for the calibration suite. Every script exposes rows(); each row compares a TOOL prediction with an
INDEPENDENT reference (closed form derived by hand, or a published datasheet/paper number with its URL).
Verdict rules: |err| <= tol -> OK; tool value on the unsafe side of the reference beyond tol -> OPTIMISTIC; safe side beyond tol -> CONSERVATIVE;
reference unverifiable -> UNVERIFIED (never counted as a pass)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))


def row(area, item, tool, ref, source, unit="", tol=0.05, unsafe="high", note=""):
    """unsafe: 'high' if a tool value ABOVE the reference is the optimistic direction (strength, life, margin),
    'low' if a tool value BELOW the reference is optimistic (stress, temperature rise, deflection)."""
    err = (tool - ref) / ref * 100 if ref else float("nan")
    if abs(err) <= tol * 100:
        verdict = "OK"
    else:
        optimistic = (err > 0) == (unsafe == "high")
        verdict = "OPTIMISTIC" if optimistic else "CONSERVATIVE"
    return dict(area=area, item=item, tool=tool, ref=ref, unit=unit, err_pct=err, verdict=verdict, source=source, note=note)
