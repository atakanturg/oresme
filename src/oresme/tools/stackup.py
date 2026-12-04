"""1-D tolerance stack-up: worst case, RSS (statistical) and seeded Monte-Carlo. Pure numpy.
A dim is {"name", "nominal", "tol" (symmetric) or "plus"/"minus", "sign": +1|-1}. Gap = sum(sign * dim).
Statistical model (assumed): each dimension is normal, centred mid-tolerance, with its tolerance band = +/-3 sigma (Cp = 1)."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class Stack:
    wc_min: float
    wc_max: float
    mean: float
    sigma: float            # RSS sigma of the stack
    rss_lo: float           # mean - 3 sigma
    rss_hi: float
    mc_min: float
    mc_max: float
    mc_mean: float
    mc_sigma: float
    pct_out: float | None   # Monte-Carlo % outside [limit_lo, limit_hi]
    wc_ok: bool | None      # worst case entirely inside the limits

    def render(self) -> str:
        s = (f"worst case [{self.wc_min:.4f}, {self.wc_max:.4f}] mm; RSS mean {self.mean:.4f}, sigma {self.sigma:.4f}, "
             f"+/-3 sigma [{self.rss_lo:.4f}, {self.rss_hi:.4f}]; Monte-Carlo mean {self.mc_mean:.4f} sigma {self.mc_sigma:.4f} "
             f"range [{self.mc_min:.4f}, {self.mc_max:.4f}]")
        if self.pct_out is not None:
            s += f"; {self.pct_out:.3f} % out of limits (MC); worst case {'inside' if self.wc_ok else 'NOT inside'} limits"
        return s + " (statistical part assumes normal dims, tolerance = +/-3 sigma)"


def _norm(d: dict) -> tuple[float, float, float, int]:
    nom = float(d["nominal"])
    plus = float(d.get("plus", d.get("tol", 0)))
    minus = float(d.get("minus", d.get("tol", 0)))
    sign = int(d.get("sign", 1))
    if sign not in (1, -1) or plus < 0 or minus < 0:
        raise ValueError(f"bad dimension {d!r}")
    return nom, plus, minus, sign


def stackup(dims: list[dict], limit_lo: float | None = None, limit_hi: float | None = None, n: int = 100000, seed: int = 0) -> Stack:
    if not dims:
        raise ValueError("no dimensions")
    mean = wc_lo = wc_hi = var = 0.0
    mc_mu, mc_sd = [], []
    for d in dims:
        nom, plus, minus, sign = _norm(d)
        lo, hi = nom - minus, nom + plus
        mid, half = (lo + hi) / 2, (hi - lo) / 2
        sd = half / 3
        if sign > 0:
            wc_lo, wc_hi = wc_lo + lo, wc_hi + hi
        else:
            wc_lo, wc_hi = wc_lo - hi, wc_hi - lo
        mean += sign * mid
        var += sd * sd
        mc_mu.append(sign * mid)
        mc_sd.append(sd)
    sigma = var ** 0.5
    rng = np.random.default_rng(seed)
    g = rng.normal(np.array(mc_mu), np.array(mc_sd), size=(n, len(dims))).sum(axis=1)
    pct = wc_ok = None
    if limit_lo is not None or limit_hi is not None:
        lo_l = -np.inf if limit_lo is None else limit_lo
        hi_l = np.inf if limit_hi is None else limit_hi
        pct = float(((g < lo_l) | (g > hi_l)).mean() * 100)
        wc_ok = bool(wc_lo >= lo_l and wc_hi <= hi_l)
    return Stack(wc_lo, wc_hi, mean, sigma, mean - 3 * sigma, mean + 3 * sigma, float(g.min()), float(g.max()),
                 float(g.mean()), float(g.std()), pct, wc_ok)
