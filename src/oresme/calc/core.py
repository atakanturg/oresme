"""Unit-safe engineering calculations. Inputs are pint Quantities; wrong dimensions raise instead of
silently producing a number. Each result carries its formula, assumptions and evidence class."""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import pint

ureg = pint.UnitRegistry()
Q = ureg.Quantity


@dataclass
class CalcResult:
    name: str
    value: pint.Quantity
    formula: str
    assumptions: list[str] = field(default_factory=list)
    evidence: str = "calculated"

    def __str__(self) -> str:
        return f"{self.name} = {self.value:.4g~P}  [{self.formula}]"


def _chk(q, dim: str, label: str):
    if not isinstance(q, pint.Quantity):
        raise TypeError(f"{label} must be a pint Quantity with units of {dim}")
    if not q.check(dim):
        raise pint.DimensionalityError(q.units, dim, extra_msg=f" (argument {label})")
    return q


def rect_second_moment(b, h) -> CalcResult:
    b, h = _chk(b, "[length]", "b"), _chk(h, "[length]", "h")
    return CalcResult("I", (b * h**3 / 12).to("mm**4"), "I = b h^3 / 12", ["rectangular solid section", "bending about the axis parallel to b"])


def cantilever_tip_deflection(F, L, E, I) -> CalcResult:
    F, L = _chk(F, "[force]", "F"), _chk(L, "[length]", "L")
    E, I = _chk(E, "[pressure]", "E"), _chk(I, "[length]**4", "I")
    return CalcResult("tip deflection", (F * L**3 / (3 * E * I)).to("mm"), "delta = F L^3 / (3 E I)",
                      ["Euler-Bernoulli beam (shear deformation neglected)", "prismatic section", "ideal fixed support", "linear elastic"])


def simply_supported_center_deflection(F, L, E, I) -> CalcResult:
    F, L = _chk(F, "[force]", "F"), _chk(L, "[length]", "L")
    E, I = _chk(E, "[pressure]", "E"), _chk(I, "[length]**4", "I")
    return CalcResult("center deflection", (F * L**3 / (48 * E * I)).to("mm"), "delta = F L^3 / (48 E I)",
                      ["Euler-Bernoulli beam", "point load at midspan", "simple supports", "linear elastic"])


def bending_stress(M, c, I) -> CalcResult:
    M, c, I = _chk(M, "[force]*[length]", "M"), _chk(c, "[length]", "c"), _chk(I, "[length]**4", "I")
    return CalcResult("bending stress", (M * c / I).to("MPa"), "sigma = M c / I",
                      ["nominal stress away from stress concentrations", "linear elastic"])


def factor_of_safety(allowable, actual) -> CalcResult:
    allowable, actual = _chk(allowable, "[pressure]", "allowable"), _chk(actual, "[pressure]", "actual")
    if actual.magnitude <= 0:
        raise ValueError("actual stress must be positive")
    return CalcResult("factor of safety", (allowable / actual).to("dimensionless"), "FoS = allowable / actual",
                      ["static load only: no fatigue, creep, or impact", "allowable is a typical value, not a certified one"])


def pin_shear_stress(F, d, shear_planes: int = 1) -> CalcResult:
    F, d = _chk(F, "[force]", "F"), _chk(d, "[length]", "d")
    A = math.pi * d**2 / 4
    return CalcResult("pin shear stress", (F / (shear_planes * A)).to("MPa"), f"tau = F / ({shear_planes} * pi d^2/4)",
                      ["uniform shear distribution", "no bending or bearing failure considered"])


def led_resistor(Vs, Vf, If) -> CalcResult:
    Vs, Vf, If = _chk(Vs, "[electric_potential]", "Vs"), _chk(Vf, "[electric_potential]", "Vf"), _chk(If, "[current]", "If")
    if Vs <= Vf:
        raise ValueError("supply voltage must exceed LED forward voltage")
    R = ((Vs - Vf) / If).to("ohm")
    return CalcResult("series resistor", R, "R = (Vs - Vf) / If",
                      ["nominal Vf: real LEDs vary and need the datasheet", f"resistor dissipation = {((Vs - Vf) * If).to('mW'):.3g~P}; pick a rating with margin"])


def divider_output(Vin, R1, R2) -> CalcResult:
    Vin, R1, R2 = _chk(Vin, "[electric_potential]", "Vin"), _chk(R1, "[resistance]", "R1"), _chk(R2, "[resistance]", "R2")
    return CalcResult("Vout", (Vin * R2 / (R1 + R2)).to("V"), "Vout = Vin R2 / (R1+R2)", ["unloaded output"])


def rc_cutoff(R, C) -> CalcResult:
    R, C = _chk(R, "[resistance]", "R"), _chk(C, "[capacitance]", "C")
    return CalcResult("cutoff frequency", (1 / (2 * math.pi * R * C)).to("Hz"), "fc = 1 / (2 pi R C)", ["first-order RC, unloaded"])


def holding_torque_required(mass, arm, g_factor: float = 1.0, safety: float = 1.5, efficiency: float = 0.8) -> CalcResult:
    mass, arm = _chk(mass, "[mass]", "mass"), _chk(arm, "[length]", "arm")
    T = (mass * ureg.gravity * arm * g_factor * safety / efficiency).to("N*m")
    return CalcResult("required motor torque", T, f"T = m g r * {safety} (safety) / {efficiency} (efficiency)",
                      ["static holding only; acceleration torque not included", "safety factor and efficiency are assumptions"])


def temperature_rise(power, theta_ja) -> CalcResult:
    power = _chk(power, "[power]", "power")
    theta_ja = _chk(theta_ja, "[temperature]/[power]", "theta_ja")
    return CalcResult("temperature rise", (power * theta_ja).to("delta_degC"), "dT = P * theta",
                      ["steady state", "thermal resistance from datasheet and mounting-dependent"])


def fin_heat_dissipation(k, h, perimeter, area, length, T_base, T_amb, n_fins: int = 1) -> CalcResult:
    """Straight fin with convective tip: Q = sqrt(h P k A) theta_b (sinh mL + (h/mk) cosh mL)/(cosh mL + (h/mk) sinh mL); also fin efficiency."""
    k, h = _chk(k, "[power]/[length]/[temperature]", "k"), _chk(h, "[power]/[length]**2/[temperature]", "h")
    P, A, L = _chk(perimeter, "[length]", "perimeter"), _chk(area, "[length]**2", "area"), _chk(length, "[length]", "length")
    dT = (T_base - T_amb).to("delta_degC")
    m = (h * P / (k * A)) ** 0.5
    mL = float((m * L).to("dimensionless")); Bi = float((h / (m * k)).to("dimensionless"))
    th = (math.sinh(mL) + Bi * math.cosh(mL)) / (math.cosh(mL) + Bi * math.sinh(mL))
    Q = ((h * P * k * A) ** 0.5 * dT * th * n_fins).to("W")
    Lc = L + A / P   # corrected-length efficiency tanh(m Lc)/(m Lc)
    mLc = float((m * Lc).to("dimensionless"))
    eta = math.tanh(mLc) / mLc
    return CalcResult("fin heat dissipation", Q, "Q = n sqrt(hPkA) dT (sinh mL + (h/mk) cosh mL)/(cosh mL + (h/mk) sinh mL)",
                      [f"fin efficiency (corrected length) = {eta:.3f}", f"mL = {mL:.3f}", "1-D conduction along the fin (small Biot number)", "constant h, no radiation",
                       "base at uniform temperature; fin-to-fin interference and base spreading resistance ignored"])


def euler_buckling_load(E, I, length, K: float = 1.0) -> CalcResult:
    E, I, L = _chk(E, "[pressure]", "E"), _chk(I, "[length]**4", "I"), _chk(length, "[length]", "length")
    return CalcResult("Euler critical load", (math.pi**2 * E * I / (K * L) ** 2).to("N"), f"Pcr = pi^2 E I / (K L)^2, K={K}",
                      ["slender prismatic column, linear elastic", "K is the effective-length factor set by the end conditions (1 pinned-pinned, 0.5 fixed-fixed, 2 cantilever)", "no imperfection knock-down"])
