"""Deterministic parameter tuning: solve for a design parameter instead of asking the model to guess it."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from scipy.optimize import brentq


@dataclass
class TuneResult:
    ok: bool
    value: float | None            # parameter value found (None if infeasible)
    metric_at_value: float | None
    evaluations: list[tuple[float, float | None]] = field(default_factory=list)
    message: str = ""


def tune(evaluate: Callable[[float], float], lo: float, hi: float, target: float,
         metric_tol: float, max_evals: int = 30) -> TuneResult:
    """Find p in [lo, hi] with |evaluate(p) - target| <= metric_tol. `evaluate` must be continuous and monotonic.

    `evaluate` may raise (e.g. invalid geometry at an extreme); such points are reported, not hidden.
    If the target is not bracketed, the result says what the metric is at each bound so the caller can
    revise the design instead of guessing."""
    log: list[tuple[float, float | None]] = []

    def f(p: float) -> float:
        try:
            v = float(evaluate(p))
        except Exception:
            log.append((p, None))
            raise
        log.append((p, v))
        return v - target

    try:
        flo, fhi = f(lo), f(hi)
    except Exception as e:
        return TuneResult(False, None, None, log, f"evaluation failed at a bound: {e}")
    if abs(flo) <= metric_tol:
        return TuneResult(True, lo, flo + target, log, "target met at lower bound")
    if abs(fhi) <= metric_tol:
        return TuneResult(True, hi, fhi + target, log, "target met at upper bound")
    if flo * fhi > 0:
        return TuneResult(False, None, None, log,
                          f"target {target} not reachable: metric is {flo + target:.4g} at {lo} and "
                          f"{fhi + target:.4g} at {hi}")
    state = {"n": 2}

    class Hit(Exception):
        pass

    def g(p: float) -> float:
        state["n"] += 1
        if state["n"] > max_evals:
            raise RuntimeError("max evaluations exceeded")
        r = f(p)
        if abs(r) <= metric_tol:       # stop as soon as the target is met: FEA noise can keep a root-finder from ever "converging"
            raise Hit(p, r + target)
        return r

    try:
        root = brentq(g, lo, hi, xtol=1e-9, rtol=1e-9, maxiter=max_evals,
                      full_output=False)
    except Hit as h:
        return TuneResult(True, h.args[0], h.args[1], log, "target met")
    except Exception as e:
        return TuneResult(False, None, None, log, f"solver failed: {e}")
    val = log[-1][1] if log and log[-1][0] == root else None
    if val is None:
        val = float(evaluate(root))
        log.append((root, val))
    return TuneResult(abs(val - target) <= metric_tol, root, val, log, "converged")
