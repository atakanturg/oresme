"""Derating policy engine. Applies per-class allowance factors to the stresses the ratings check (tools/parts.py rating_stresses) computes.

IMPORTANT: every number below is a conventional rule of thumb in the SPIRIT of published derating guides (MIL/ECSS/NAVSEA-style
"use a part at no more than x % of its rating"). They are NOT copied from, and do not claim conformance to, any standard. Real programs
set their own factors per part family and temperature. The ratings gates (E-RATE-<class>, ratio <= 1.0 against the catalogue limit)
are unchanged; this module adds the ADVISORY metric `rate_policy` (worst stress / allowed stress; <= 1 passes the policy).
The catalogue limits themselves are datasheet-typical and ASSUMED (see parts.py)."""
from __future__ import annotations

from dataclasses import dataclass

DEFAULT_POLICY = "industrial"

# fraction of the catalogue rating a stress may use. `tj_margin_k` is a temperature margin (Tj <= Tjmax - margin), not a fraction.
POLICIES: dict[str, dict[str, float]] = {
    "consumer":     {"cap_voltage": 0.90, "cap_ripple": 0.90, "res_power": 0.70, "res_voltage": 0.80, "ind_current": 0.90,
                     "semi_current": 0.80, "semi_voltage": 0.90, "semi_power": 0.70, "ic_voltage": 0.95, "tj_margin_k": 15.0},
    "industrial":   {"cap_voltage": 0.80, "cap_ripple": 0.80, "res_power": 0.50, "res_voltage": 0.75, "ind_current": 0.80,
                     "semi_current": 0.70, "semi_voltage": 0.80, "semi_power": 0.60, "ic_voltage": 0.90, "tj_margin_k": 25.0},
    "conservative": {"cap_voltage": 0.50, "cap_ripple": 0.60, "res_power": 0.35, "res_voltage": 0.50, "ind_current": 0.60,
                     "semi_current": 0.50, "semi_voltage": 0.60, "semi_power": 0.40, "ic_voltage": 0.80, "tj_margin_k": 40.0},
}
UNDERATED = "none"      # stresses that are already margins or hard limits (reverse bias, dropout shortfall, input over/under-drive, coil voltage)


def get_policy(name: str | None) -> tuple[str, dict[str, float]]:
    n = (name or DEFAULT_POLICY).strip().lower()
    if n not in POLICIES:
        raise ValueError(f"unknown derating policy {name!r}; choose one of {sorted(POLICIES)}")
    return n, POLICIES[n]


def category(cls: str, what: str) -> str:
    w = what.lower()
    if w.startswith("junction temperature"):
        return "tj"
    if w.startswith(("lost regulation", "reverse v", "led reverse", "analog input", "coil voltage", "cell voltage")):
        return UNDERATED
    if cls == "res":
        return "res_power" if "power" in w else "res_voltage"
    if cls == "cap":
        return "cap_ripple" if "ripple" in w else "cap_voltage"
    if cls == "ind":
        return "ind_current"
    if cls == "ic":
        return "res_power" if "power" in w else "semi_current" if "current" in w else "ic_voltage"
    if "power" in w:
        return "semi_power"
    if "current" in w:
        return "semi_current"
    return "semi_voltage"      # diode/bjt/fet/reg voltages incl. Vds, Vgs, input voltage, switch node, in-out differential


@dataclass
class Derated:
    ref: str
    cls: str
    what: str
    category: str
    value: float
    limit: float
    allowed: float          # allowed stress under the policy (same unit as value)
    ratio: float            # |value| / allowed; <= 1 passes the policy
    margin_pct: float       # headroom to the allowance, % of the allowance (negative = violation)

    @property
    def ok(self) -> bool:
        return self.ratio <= 1.0

    def line(self) -> str:
        return (f"{self.ref} {self.what}: {self.value:.4g} vs allowed {self.allowed:.4g} (rating {self.limit:.4g}, {self.category}) "
                f"-> margin {self.margin_pct:+.0f}%")


def apply_policy(stresses, policy: str | None = None) -> list[Derated]:
    _, pol = get_policy(policy)
    out: list[Derated] = []
    for s in stresses:
        cat = category(s.cls, s.what)
        if cat == UNDERATED:
            allowed = s.limit
        elif cat == "tj":
            allowed = s.limit - pol["tj_margin_k"]
        else:
            allowed = s.limit * pol[cat]
        ratio = abs(s.value) / allowed if allowed > 0 else float("inf")
        out.append(Derated(s.ref, s.cls, s.what, cat, s.value, s.limit, allowed, ratio, (1.0 - ratio) * 100.0 if ratio != float("inf") else -999.0))
    return out


def policy_summary(stresses, policy: str | None = None, top: int = 3) -> tuple[float, str]:
    """(worst policy ratio, text naming the policy and the worst offenders). Empty stresses -> (0.0, ...)."""
    name, _ = get_policy(policy)
    d = sorted(apply_policy(stresses, name), key=lambda x: -x.ratio)
    if not d:
        return 0.0, f"policy {name}: no catalogue parts"
    bad = [x for x in d if not x.ok]
    shown = (bad or d)[:top]
    head = f"policy {name}: {len(bad)} of {len(d)} stresses exceed the allowance (rules of thumb, not a standard)"
    return d[0].ratio, head + "; " + "; ".join(x.line() for x in shown)
