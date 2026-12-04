"""Machine-element formula library: the textbook calculations a mechanical engineer reaches for.
Unit-safe (pint, like calc/core.py): every function takes Quantities and returns an MResult (value + formula + assumptions + source).
Sources are named textbooks / standards (Shigley's MED 10th ed., Roark 8th ed., Machinery's Handbook, ISO 281/898/286, AGMA 2001). Any constant
that is a recalled typical value rather than a quoted table value is tagged 'assumed typical' in the assumptions. These are CALCULATED, not
simulated, and valid only inside the stated assumptions: they are screening checks, not certification (use FEA/test for anything critical).
The `check()` entry point at the bottom runs a whole case (loads fixed by the harness spec, design from the agent) in plain mm/N/MPa."""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import pint

from .core import CalcResult, Q, _chk

G0 = 9.80665
SH, RK, MH = "Shigley's MED 10th ed.", "Roark's Formulas for Stress and Strain 8th ed.", "Machinery's Handbook"


@dataclass
class MResult(CalcResult):
    source: str = ""
    extra: dict = field(default_factory=dict)

    def __str__(self) -> str:
        v = self.value
        vs = f"{v:.4g~P}" if isinstance(v, pint.Quantity) else (v if isinstance(v, str) else f"{v:.4g}")
        return f"{self.name} = {vs}  [{self.formula}]  source: {self.source}"


def _r(name, value, formula, assumptions, source, **extra) -> MResult:
    return MResult(name, value, formula, list(assumptions), "calculated", source, extra)


def _v(q, unit: str, dim: str, label: str) -> float:
    """Dimension-checked magnitude in `unit`."""
    return float(_chk(q, dim, label).to(unit).magnitude)


def _f(x) -> float:
    """Plain number or dimensionless Quantity -> float."""
    if isinstance(x, pint.Quantity):
        return float(x.to("dimensionless").magnitude)
    return float(x)


def _u(x, unit):  # float in unit -> Quantity
    return Q(x, unit)


# ============================================================ springs (Shigley ch.10)
SPRING_WIRE = {   # Shigley Table 10-4 (Sut = A / d^m, d in mm, MPa) and Table 10-5 (E, G, GPa); Ssy fraction from Table 10-6
    "music": dict(A=2211, m=0.145, E=196.5, G=81.7, ssy=0.45, name="ASTM A228 music wire"),
    "hard_drawn": dict(A=1783, m=0.190, E=198.6, G=79.3, ssy=0.45, name="ASTM A227 hard-drawn"),
    "oil_tempered": dict(A=1855, m=0.187, E=196.5, G=77.2, ssy=0.50, name="ASTM A229 oil-tempered"),
    "chrome_vanadium": dict(A=2005, m=0.168, E=203.4, G=77.2, ssy=0.50, name="ASTM A232 chrome-vanadium"),
    "stainless_302": dict(A=1867, m=0.146, E=193, G=69.0, ssy=0.35, name="ASTM A313 type 302 stainless"),
}


def wahl_factor(C) -> MResult:
    C = _f(C)
    return _r("Wahl factor", (4 * C - 1) / (4 * C - 4) + 0.615 / C, "Kw = (4C-1)/(4C-4) + 0.615/C", ["C = D/d spring index, valid 4 <= C <= 12"], f"{SH} Eq.10-5")


def spring_rate(G, d, D, Na) -> MResult:
    G, d, D = _v(G, "MPa", "[pressure]", "G"), _v(d, "mm", "[length]", "d"), _v(D, "mm", "[length]", "D")
    return _r("spring rate", _u(G * d**4 / (8 * D**3 * _f(Na)), "N/mm"), "k = G d^4 / (8 D^3 Na)",
              ["Na = ACTIVE coils (squared-and-ground: Nt - 2)", "linear range only: coils not in contact, no set", "D = mean coil diameter"], f"{SH} Eq.10-9")


def spring_shear_stress(F, d, D, wahl: bool = True) -> MResult:
    F, d, D = _v(F, "N", "[force]", "F"), _v(d, "mm", "[length]", "d"), _v(D, "mm", "[length]", "D")
    C = D / d
    k = wahl_factor(C).value if wahl else 1 + 0.5 / C
    return _r("spring shear stress", _u(k * 8 * F * D / (math.pi * d**3), "MPa"), "tau = K 8 F D / (pi d^3)" + (", K = Kw" if wahl else ", K = Ks = 1+0.5/C"),
              ["torsion + direct shear + curvature; peak stress at the inner coil surface", "Kw for fatigue/most checks; Ks (wahl=False) for static yield checks"], f"{SH} Eq.10-2,10-5")


def spring_solid_height(d, Nt) -> MResult:
    d = _v(d, "mm", "[length]", "d")
    return _r("solid height", _u(d * _f(Nt), "mm"), "Ls = d Nt", ["squared-and-ground ends: Nt = Na + 2", "plain ends: Nt = Na (Ls = d (Nt+1))"], f"{SH} Table 10-1")


def spring_wire_strength(wire: str, d) -> MResult:
    w = SPRING_WIRE[wire]
    d = _v(d, "mm", "[length]", "d")
    Sut = w["A"] / d ** w["m"]
    return _r("wire Sut", _u(Sut, "MPa"), "Sut = A / d^m", [f"{w['name']}: A={w['A']} MPa*mm^m, m={w['m']}", "Ssy = %.2f Sut (before set removal), Ssu = 0.67 Sut" % w["ssy"],
                                                         "valid in the tabulated wire-diameter range only (music wire 0.1-6.5 mm)"], f"{SH} Eq.10-14, Tables 10-4/10-6",
              Ssy=_u(w["ssy"] * Sut, "MPa"), Ssu=_u(0.67 * Sut, "MPa"), G=_u(w["G"], "GPa"), E=_u(w["E"], "GPa"))


def spring_buckling(L0, D, defl, E=None, G=None, ends: str = "fixed_fixed") -> MResult:
    """Critical deflection ratio. ends: fixed_fixed (squared-ground between flat plates) | fixed_hinged | hinged_hinged | fixed_free."""
    E = _v(E if E is not None else Q(196.5, "GPa"), "GPa", "[pressure]", "E")
    G = _v(G if G is not None else Q(81.7, "GPa"), "GPa", "[pressure]", "G")
    L0, D, y = _v(L0, "mm", "[length]", "L0"), _v(D, "mm", "[length]", "D"), _v(defl, "mm", "[length]", "defl")
    alpha = {"fixed_fixed": 0.5, "fixed_hinged": 0.707, "hinged_hinged": 1.0, "fixed_free": 2.0}[ends]
    lam = alpha * L0 / D
    C1, C2 = E / (2 * (E - G)), 2 * math.pi**2 * (E - G) / (2 * G + E)
    abs_stable = lam < math.pi * math.sqrt(2 * (E - G) / (2 * G + E))
    ycr = math.inf if abs_stable else (L0 * C1 * (1 - math.sqrt(1 - C2 / lam**2)) if lam**2 > C2 else 0.0)
    return _r("spring buckling margin", ycr / y if y > 0 else math.inf, "ycr = L0 C1' [1 - sqrt(1 - C2'/lam_eff^2)]; margin = ycr / y  (>1 stable)",
              [f"end condition {ends} (alpha={alpha})", "absolutely stable (never buckles) when alpha L0/D < pi sqrt(2(E-G)/(2G+E)); otherwise guide it on a rod or in a bore"],
              f"{SH} Eq.10-10..10-13", abs_stable=abs_stable, slenderness=lam, ycr=_u(ycr, "mm") if math.isfinite(ycr) else None)


def spring_surge_frequency(d, D, Na, G, rho, ends: str = "fixed_fixed") -> MResult:
    d, D, G, rho = _v(d, "mm", "[length]", "d"), _v(D, "mm", "[length]", "D"), _v(G, "Pa", "[pressure]", "G"), _v(rho, "kg/m**3", "[mass]/[length]**3", "rho")
    f1 = (d / 1000) / (2 * math.pi * (D / 1000) ** 2 * _f(Na)) * math.sqrt(G / (2 * rho))
    f1 *= 1.0 if ends == "fixed_fixed" else 0.5
    return _r("spring fundamental surge frequency", _u(f1, "Hz"), "fn = d/(2 pi D^2 Na) sqrt(G/(2 rho))  (x0.5 for one end free)",
              ["keep the highest forcing frequency below fn/13 (rule of thumb)"], f"{SH} Eq.10-25")


def spring_fatigue_sf(tau_a, tau_m, Ssu, Ssa=241.0, Ssm=379.0) -> MResult:
    """Modified-Goodman safety factor on the constant-ratio load line. Sse from the Zimmerli (unpeened) point corrected with the Gerber relation."""
    ta, tm, Su = _v(tau_a, "MPa", "[pressure]", "tau_a"), _v(tau_m, "MPa", "[pressure]", "tau_m"), _v(Ssu, "MPa", "[pressure]", "Ssu")
    Sse = Ssa / (1 - (Ssm / Su) ** 2)
    n = 1 / (ta / Sse + tm / Su) if (ta or tm) else math.inf
    return _r("spring fatigue safety factor (Goodman)", n, "Sse = Ssa/(1-(Ssm/Ssu)^2);  nf = 1/(tau_a/Sse + tau_m/Ssu)",
              ["Zimmerli unpeened torsional endurance Ssa=241 MPa at Ssm=379 MPa (10^7 cycles) for steel wire; peening raises it", "Wahl-corrected tau_a, tau_m", "load ratio constant"],
              f"{SH} Eq.10-30 + Zimmerli data (Table 10-7), Goodman line", Sse=_u(Sse, "MPa"))


# ============================================================ bolted joints (Shigley ch.8, VDI 2230-lite)
_PITCH = {3: 0.5, 4: 0.7, 5: 0.8, 6: 1.0, 8: 1.25, 10: 1.5, 12: 1.75, 14: 2.0, 16: 2.0, 20: 2.5, 24: 3.0, 30: 3.5}   # ISO 261 coarse
# ISO 898-1 property classes: (proof Sp MPa, Sut MPa); d<=16 mm values; Se = Shigley Table 8-17 fully corrected (rolled threads)
BOLT_CLASS = {"4.6": (225, 400, 129), "5.8": (380, 500, 140), "8.8": (580, 800, 129), "9.8": (650, 900, 140), "10.9": (830, 1040, 162), "12.9": (970, 1220, 190)}


def parse_metric(size: str) -> tuple[float, float]:
    s = str(size).upper().replace("M", "").split("X")
    d = float(s[0])
    return d, float(s[1]) if len(s) > 1 else _PITCH[int(d)]


def thread_stress_area(d, pitch=None) -> MResult:
    dd = _v(d, "mm", "[length]", "d")
    P = _v(pitch, "mm", "[length]", "pitch") if pitch is not None else _PITCH[int(round(dd))]
    return _r("tensile stress area", _u(math.pi / 4 * (dd - 0.9382 * P) ** 2, "mm**2"), "At = pi/4 (d - 0.9382 P)^2", ["ISO metric thread; M6 -> 20.1, M8 -> 36.6, M10 -> 58.0 mm2 (ISO 898-1 table)"], f"{SH} Eq.8-1; ISO 898-1/ISO 724")


def bolt_class_strength(grade: str, d=None) -> MResult:
    Sp, Su, Se = BOLT_CLASS[str(grade)]
    if d is not None and _v(d, "mm", "[length]", "d") > 16 and grade in ("8.8", "9.8"):
        Sp, Su = {"8.8": (600, 830), "9.8": (650, 900)}[grade]
    return _r("bolt proof strength", _u(Sp, "MPa"), "Sp (ISO 898-1 property class)", ["d<=16 mm values unless d>16 given; 4.6/5.8/9.8/12.9 recalled: verify against the standard", "Se = Shigley Table 8-17 (rolled threads, fully corrected)"],
              "ISO 898-1; Shigley Tables 8-11, 8-17", Sp=_u(Sp, "MPa"), Sut=_u(Su, "MPa"), Se=_u(Se, "MPa"))


def bolt_preload_from_torque(T, d, K: float = 0.2) -> MResult:
    T, d = _v(T, "N*m", "[force]*[length]", "T"), _v(d, "m", "[length]", "d")
    return _r("preload", _u(T / (_f(K) * d), "N"), "Fi = T / (K d)", [f"nut factor K={_f(K):g} (0.2 dry/plain steel; 0.15 lightly oiled; assumed typical, +/-25% scatter)", "torque scatter makes preload uncertain by +/-25..50%: use torque-angle or a tension tool for critical joints"],
              f"{SH} Eq.8-27; Machinery's Handbook (bolt torque)")


def bolt_stiffness(d, L_grip, Lb=None, E=None, pitch=None) -> MResult:
    """Bolt stiffness from shank + threaded length in grip. Lb = bolt length under the head (default grip + 1.8 d)."""
    dd, l = _v(d, "mm", "[length]", "d"), _v(L_grip, "mm", "[length]", "l")
    E = _v(E if E is not None else Q(207, "GPa"), "MPa", "[pressure]", "E")
    At = thread_stress_area(Q(dd, "mm"), pitch).value.magnitude
    Ad = math.pi / 4 * dd**2
    L = _v(Lb, "mm", "[length]", "Lb") if Lb is not None else l + 1.8 * dd
    lt_total = 2 * dd + 6 if L <= 125 else 2 * dd + 12
    ld = min(max(L - lt_total, 0.0), l)
    lt = l - ld
    return _r("bolt stiffness", _u(Ad * At * E / (Ad * lt + At * ld), "N/mm"), "kb = Ad At E / (Ad lt + At ld)",
              [f"unthreaded {ld:.1f} mm and threaded {lt:.1f} mm in grip (thread length 2d+6 / 2d+12)", "bolt length defaults to grip + 1.8 d (assumed typical nut + thread run-out)"], f"{SH} Eq.8-17")


def member_stiffness(d, L_grip, E, d_w=None, alpha_deg: float = 30.0) -> MResult:
    """Two-frustum pressure-cone member stiffness (clamped members of one material)."""
    dd, l = _v(d, "mm", "[length]", "d"), _v(L_grip, "mm", "[length]", "l")
    E = _v(E, "MPa", "[pressure]", "E")
    dw = _v(d_w, "mm", "[length]", "d_w") if d_w is not None else 1.5 * dd
    t = math.tan(math.radians(alpha_deg))
    km = math.pi * E * dd * t / (2 * math.log((l * t + dw - dd) * (dw + dd) / ((l * t + dw + dd) * (dw - dd))))
    return _r("member stiffness", _u(km, "N/mm"), "km = pi E d tan(a) / (2 ln[(l tan a + dw - d)(dw + d) / ((l tan a + dw + d)(dw - d))])",
              [f"cone half-angle {alpha_deg:g} deg, washer-face diameter dw={dw:.2f} mm (default 1.5 d)", "all clamped members the same material; hole = bolt diameter"], f"{SH} Eq.8-20 (Rotscher/Ito)")


def bolt_joint(P_max, P_min, Fi, kb, km, At, Sp, Sut, Se, Q_shear=0.0, mu=0.15, alpha_A: float = 1.6, fz_um: float = 8.0) -> MResult:
    """VDI-2230-lite: separation, yield, fatigue (Goodman) and slip safety factors. Fi = nominal (target) preload; Fi_min = Fi / alpha_A - embedding loss."""
    Pm, Pn = _v(P_max, "N", "[force]", "P_max"), _v(P_min, "N", "[force]", "P_min")
    Fi = _v(Fi, "N", "[force]", "Fi")
    kb, km = _v(kb, "N/mm", "[force]/[length]", "kb"), _v(km, "N/mm", "[force]/[length]", "km")
    At, Sp, Su, Se = _v(At, "mm**2", "[length]**2", "At"), _v(Sp, "MPa", "[pressure]", "Sp"), _v(Sut, "MPa", "[pressure]", "Sut"), _v(Se, "MPa", "[pressure]", "Se")
    C = kb / (kb + km)
    embed = fz_um / 1000 * kb * km / (kb + km)
    Fmin = Fi / alpha_A - embed
    Fmax = Fi
    n0 = Fmin / ((1 - C) * Pm) if Pm > 0 else math.inf
    np_ = Sp * At / (Fmax + C * Pm)
    sa = C * (Pm - Pn) / (2 * At)
    si = Fmax / At
    sm = sa + si
    nf = Se * (Su - si) / (Su * sa + Se * (sm - si)) if sa > 0 else math.inf
    Q_ = _v(Q_shear, "N", "[force]", "Q") if not isinstance(Q_shear, (int, float)) else float(Q_shear)
    nslip = mu * (Fmin - (1 - C) * Pm) / Q_ if Q_ > 0 else math.inf
    return _r("bolted joint safety factors", n0, "C = kb/(kb+km); n_sep = Fi_min/((1-C)P); n_yield = Sp At/(Fi_max + C P); n_f = Se(Sut-si)/(Sut sa + Se(sm-si)); n_slip = mu (Fi_min-(1-C)P)/Q",
              [f"joint constant C={C:.3f}", f"Fi_min = Fi/alpha_A - embedding loss ({fz_um:g} um) with alpha_A={alpha_A:g} (tightening scatter: 1.6 torque wrench, 2.5+ impact; assumed typical)",
               "axial load applied at the bolt head (VDI load introduction factor n=1: conservative for stiffness share, check eccentric loading separately)", "Se is the fully corrected Table 8-17 value for rolled threads (no extra Marin factors)", f"slip friction mu={mu:g} (dry steel 0.1-0.2; assumed typical)"],
              f"{SH} Eqs.8-24..8-38; VDI 2230 (lite)", C=C, n_sep=n0, n_yield=np_, n_fatigue=nf, n_slip=nslip, Fi_min=_u(Fmin, "N"), Fi_max=_u(Fmax, "N"), sigma_a=_u(sa, "MPa"))


def thread_strip_sf(F, d, Le, S_ut_internal, S_ut_external, pitch=None) -> MResult:
    F, dd, Le = _v(F, "N", "[force]", "F"), _v(d, "mm", "[length]", "d"), _v(Le, "mm", "[length]", "Le")
    Si, Se_ = _v(S_ut_internal, "MPa", "[pressure]", "Sut_int"), _v(S_ut_external, "MPa", "[pressure]", "Sut_ext")
    P = _v(pitch, "mm", "[length]", "pitch") if pitch is not None else _PITCH[int(round(dd))]
    dp = dd - 0.6495 * P
    A = math.pi * dp * Le / 2
    cap = 0.6 * min(Si, Se_) * A
    return _r("thread strip safety factor", cap / F, "A = pi d_p Le / 2;  F_strip = 0.6 Sut_weaker A;  n = F_strip / F",
              ["thread width at the pitch line = P/2 (assumed typical simplification); shear strength = 0.6 Sut", "uniform load over engaged threads (real: first thread carries ~30%): use Le >= 1.0 d in steel, >= 1.5-2 d in aluminium/plastic"],
              f"{MH} (thread shear area, simplified); {SH} sec.8-2", F_strip=_u(cap, "N"))


# ============================================================ bearings (ISO 281)
_DG_E = [(0.172, 0.19, 2.30), (0.345, 0.22, 1.99), (0.689, 0.26, 1.71), (1.03, 0.28, 1.55), (1.38, 0.30, 1.45), (2.07, 0.34, 1.31), (3.45, 0.38, 1.15), (5.17, 0.42, 1.04), (6.89, 0.44, 1.00)]
BEARING_DB = {  # deep-groove ball bearings, dynamic C / static C0 [N] (catalogue values as recalled; assumed typical: verify in the maker's datasheet)
    "608": (3450, 1370), "6200": (5070, 2360), "6201": (6890, 3100), "6202": (7800, 3550), "6203": (9950, 4750), "6204": (13500, 6550), "6205": (14800, 7800), "6206": (20300, 11200)}
RELIABILITY_A1 = {90: 1.0, 95: 0.64, 96: 0.55, 97: 0.47, 98: 0.37, 99: 0.25}   # ISO 281 Table 1


def bearing_equivalent_load(Fr, Fa, C0=None, V: float = 1.0, f0: float = 13.0) -> MResult:
    """Deep-groove ball bearing P = X V Fr + Y Fa (X,Y,e interpolated on f0 Fa/C0)."""
    Fr, Fa = _v(Fr, "N", "[force]", "Fr"), _v(Fa, "N", "[force]", "Fa")
    if Fa <= 0:
        return _r("equivalent dynamic load", _u(V * Fr, "N"), "P = V Fr", ["pure radial load"], "ISO 281 / SKF general catalogue")
    C0 = _v(C0, "N", "[force]", "C0") if C0 is not None else None
    if C0 is None:
        raise ValueError("C0 (static load rating) is needed to combine radial and axial load")
    x = f0 * Fa / C0
    pts = _DG_E
    if x <= pts[0][0]:
        e, Y = pts[0][1:]
    elif x >= pts[-1][0]:
        e, Y = pts[-1][1:]
    else:
        for a, b in zip(pts, pts[1:]):
            if a[0] <= x <= b[0]:
                t = (x - a[0]) / (b[0] - a[0])
                e, Y = a[1] + t * (b[1] - a[1]), a[2] + t * (b[2] - a[2])
    P = V * Fr if Fa / (V * Fr) <= e else 0.56 * V * Fr + Y * Fa
    return _r("equivalent dynamic load", _u(P, "N"), "P = V Fr if Fa/(V Fr) <= e else 0.56 V Fr + Y Fa", [f"e={e:.3f}, Y={Y:.3f} interpolated at f0 Fa/C0={x:.3f} (f0={f0:g} typical deep groove; table recalled: assumed typical)", "V=1 inner ring rotates"],
              "ISO 281:2007 / SKF general catalogue (deep-groove ball bearings)")


def bearing_life(C, P, rpm, kind: str = "ball", a1: float = 1.0, a_iso: float = 1.0) -> MResult:
    """Basic/adjusted rating life in hours: Lnm = a1 a_iso (C/P)^p 1e6 / (60 n)."""
    C, P = _v(C, "N", "[force]", "C"), _v(P, "N", "[force]", "P")
    n = _v(rpm, "1/min", "1/[time]", "rpm") if isinstance(rpm, pint.Quantity) else float(rpm)
    p = 3.0 if kind == "ball" else 10 / 3
    L10 = (C / P) ** p
    h = a1 * a_iso * L10 * 1e6 / (60 * n)
    return _r("rating life", _u(h, "hour"), "L10 = (C/P)^p [Mrev];  Lh = a1 a_iso L10 1e6 / (60 n)", [f"p = {p:.3g} ({kind}); a1={a1}, a_iso={a_iso}", "constant load and speed; adequate lubrication (a_iso=1 is conservative for clean lubricant, up to ~3 achievable)", "P > 0.5 C or P < 0.01 C: results unreliable"],
              "ISO 281:2007 (Eq.1,3); Shigley Ch.11", L10_Mrev=L10)


def bearing_reliability_factor(reliability_pct: float) -> float:
    return RELIABILITY_A1[int(reliability_pct)]


def shaft_fit_advice(bore_mm: float, load: str = "normal", inner_ring: str = "rotating") -> MResult:
    """Starting-point shaft/housing tolerances for radial ball bearings. inner_ring rotating (rotating load) or stationary (point load)."""
    d = float(bore_mm)
    if inner_ring == "stationary":
        shaft = "g6 (or h6 if axial float is not needed)"
    elif load == "light":
        shaft = "j6" if d <= 100 else "k6"
    elif load == "heavy":
        shaft = "m5/m6" if d <= 100 else "n6"
    else:
        shaft = "k5" if d <= 100 else "m5"
    return _r("shaft fit advice", f"shaft {shaft}, housing H7 (outer ring stationary)", "tolerance class from load direction and magnitude",
              ["rotating inner-ring load needs an interference fit on the shaft to stop creep; stationary outer ring in H7 housing", "light P<=0.05C, normal 0.05-0.1C, heavy >0.1C", "assumed typical starting values: verify with the bearing maker's fit tables"],
              "SKF General Catalogue (fits) / ISO 286 / ISO 492 (summary)")


# ============================================================ fatigue and stress concentration (Shigley ch.6/7)
_SURF = {"ground": (1.58, -0.085), "machined": (4.51, -0.265), "cold_drawn": (4.51, -0.265), "hot_rolled": (57.7, -0.718), "as_forged": (272.0, -0.995)}
_REL = {50: 1.0, 90: 0.897, 95: 0.868, 99: 0.814, 99.9: 0.753}


def endurance_limit(Sut, d=None, surface: str = "machined", load: str = "bending", reliability: float = 50, temp_factor: float = 1.0, misc: float = 1.0) -> MResult:
    Su = _v(Sut, "MPa", "[pressure]", "Sut")
    Sep = 0.5 * Su if Su <= 1400 else 700.0
    a, b = _SURF[surface]
    ka = a * Su**b
    dd = _v(d, "mm", "[length]", "d") if d is not None else 10.0
    kb = 1.0 if load == "axial" else (1.24 * dd**-0.107 if dd <= 51 else 1.51 * dd**-0.157)
    if dd < 2.79 and load != "axial":
        kb = 1.0
    kc = {"bending": 1.0, "axial": 0.85, "torsion": 0.59}[load]
    ke = _REL[reliability]
    Se = ka * kb * kc * temp_factor * ke * misc * Sep
    return _r("endurance limit Se", _u(Se, "MPa"), "Se = ka kb kc kd ke kf Se', Se' = 0.5 Sut (Sut<=1400 MPa)",
              [f"ka={ka:.3f} ({surface}), kb={kb:.3f} (d={dd:g} mm rotating), kc={kc} ({load}), kd={temp_factor:g}, ke={ke} ({reliability}% reliability)", "steels only: aluminium has no true endurance limit (use ~0.4 Sut at 5e8 cycles); polymers invalid",
               "mean-stress and notch effects are NOT in Se: apply Kf and a Goodman/Gerber line separately"], f"{SH} Eqs.6-8..6-20 (Marin factors)", ka=ka, kb=kb, kc=kc, ke=ke)


def notch_sensitivity(r, Sut, mode: str = "bending") -> MResult:
    r, Su = _v(r, "mm", "[length]", "r") / 25.4, _v(Sut, "MPa", "[pressure]", "Sut") / 6.895   # in, kpsi
    sa = (0.246 - 3.08e-3 * Su + 1.51e-5 * Su**2 - 2.67e-8 * Su**3) if mode == "bending" else (0.190 - 2.51e-3 * Su + 1.35e-5 * Su**2 - 2.67e-8 * Su**3)
    return _r("notch sensitivity q", 1 / (1 + sa / math.sqrt(r)), "q = 1/(1 + sqrt(a)/sqrt(r)) (Neuber), Kf = 1 + q (Kt-1)", [f"Neuber constant sqrt(a) = {sa:.4f} sqrt(in) from Sut {Su:.0f} kpsi; steels, Sut 50-250 kpsi"], f"{SH} Eqs.6-34..6-36")


def fatigue_kf(Kt, r, Sut, mode: str = "bending") -> MResult:
    q = notch_sensitivity(r, Sut, mode).value
    return _r("fatigue stress concentration Kf", 1 + q * (_f(Kt) - 1), "Kf = 1 + q (Kt - 1)", [f"q = {q:.3f}"], f"{SH} Eq.6-32", q=q)


def kt_plate_hole(d, w) -> MResult:
    r = _v(d, "mm", "[length]", "d") / _v(w, "mm", "[length]", "w")
    return _r("Kt hole in plate (tension)", 3.00 - 3.14 * r + 3.667 * r**2 - 1.527 * r**3, "Kt = 3.00 - 3.14(d/w) + 3.667(d/w)^2 - 1.527(d/w)^3", ["centred hole in finite-width plate, stress based on NET section (w-d) t", "d/w < 0.65"], f"{SH} Fig.A-15-1 (Peterson), {RK} Table 17.1")


def kt_shaft_feature(feature: str, mode: str = "bending", r_over_d: float = 0.05) -> MResult:
    """First-iteration Kt (bending, torsion) for shaft features. Shigley Table 7-1: keyseat 2.14/3.0, sharp fillet (r/d=0.02) 2.7/2.2, well-rounded (r/d=0.1) 1.7/1.5, retaining ring groove 5.0/3.0."""
    i = 0 if mode == "bending" else 1
    tab = {"keyseat": (2.14, 3.0), "retaining_ring": (5.0, 3.0), "none": (1.0, 1.0)}
    if feature in tab:
        Kt = tab[feature][i]
    else:
        sharp, round_ = (2.7, 2.2)[i], (1.7, 1.5)[i]
        t = (math.log(max(min(r_over_d, 0.1), 0.02)) - math.log(0.02)) / (math.log(0.1) - math.log(0.02))
        Kt = sharp + t * (round_ - sharp)
    return _r(f"Kt shaft {feature} ({mode})", Kt, "table lookup / log interpolation in r/d for fillets", ["first-iteration estimates; refine with Peterson charts once r/d is known", "end-milled keyseat; fillet Kt for D/d ~ 1.5"], f"{SH} Table 7-1 (Peterson)")


def sn_strength(Sut, Se, N) -> MResult:
    """Fully reversed fatigue strength at N cycles (10^3 <= N <= 10^6): Sf = a N^b."""
    Su, Se_ = _v(Sut, "MPa", "[pressure]", "Sut"), _v(Se, "MPa", "[pressure]", "Se")
    f = max(0.77, min(0.9, 0.9 - (Su - 490) * (0.13 / 910))) if Su > 490 else 0.9
    a = (f * Su) ** 2 / Se_
    b = -math.log10(f * Su / Se_) / 3
    return _r("fatigue strength at N", _u(a * float(N) ** b, "MPa"), "Sf = a N^b, a=(f Sut)^2/Se, b=-(1/3)log10(f Sut/Se)", [f"f={f:.3f} (interpolated from Shigley Fig.6-18; assumed typical)", "valid 1e3..1e6 cycles; below 1e3 use static, beyond 1e6 Sf = Se for steel"], f"{SH} Eqs.6-13..6-16", a=a, b=b)


def cycles_to_failure(sigma_rev, Sut, Se) -> MResult:
    s = _v(sigma_rev, "MPa", "[pressure]", "sigma")
    r = sn_strength(Sut, Se, 1000)
    a, b = r.extra["a"], r.extra["b"]
    return _r("cycles to failure", (s / a) ** (1 / b), "N = (sigma_rev / a)^(1/b)", ["fully reversed equivalent stress (apply Goodman first for mean stress)"], f"{SH} Eq.6-16")


# ============================================================ shafts (Shigley ch.7)
def shaft_diameter(Ma, Mm, Ta, Tm, Se, Sut, n, Kf=1.0, Kfs=1.0, criterion: str = "goodman") -> MResult:
    """DE-Goodman / DE-Gerber minimum diameter."""
    g = lambda q, dim, u, l: _v(q, u, dim, l)   # noqa: E731
    Ma, Mm = g(Ma, "[force]*[length]", "N*mm", "Ma"), g(Mm, "[force]*[length]", "N*mm", "Mm")
    Ta, Tm = g(Ta, "[force]*[length]", "N*mm", "Ta"), g(Tm, "[force]*[length]", "N*mm", "Tm")
    Se, Su = _v(Se, "MPa", "[pressure]", "Se"), _v(Sut, "MPa", "[pressure]", "Sut")
    A = math.sqrt(4 * (Kf * Ma) ** 2 + 3 * (Kfs * Ta) ** 2)
    B = math.sqrt(4 * (Kf * Mm) ** 2 + 3 * (Kfs * Tm) ** 2)
    if criterion == "goodman":
        d3 = 16 * n / math.pi * (A / Se + B / Su)
    else:
        d3 = 8 * n * A / (math.pi * Se) * (1 + math.sqrt(1 + (2 * B * Se / (A * Su)) ** 2)) if A > 0 else 16 * n * B / (math.pi * Su)
    return _r("minimum shaft diameter", _u(d3 ** (1 / 3), "mm"), "DE-Goodman: d=(16n/pi (A/Se + B/Sut))^(1/3); DE-Gerber: d=(8nA/(pi Se)(1+sqrt(1+(2B Se/(A Sut))^2)))^(1/3)",
              ["A=sqrt(4(Kf Ma)^2+3(Kfs Ta)^2), B=sqrt(4(Kf Mm)^2+3(Kfs Tm)^2)", "solid round shaft, bending alternating + torque steady typical; distortion-energy equivalent stress", "ignores shear from transverse load and axial load (small for L/d > 10)", "Goodman is conservative; Gerber fits ductile data better"],
              f"{SH} Eqs.7-8, 7-10 ({criterion})")


def shaft_safety_factor(d, Ma, Mm, Ta, Tm, Se, Sut, Kf=1.0, Kfs=1.0, criterion: str = "goodman") -> MResult:
    d = _v(d, "mm", "[length]", "d")
    Ma, Mm = _v(Ma, "N*mm", "[force]*[length]", "Ma"), _v(Mm, "N*mm", "[force]*[length]", "Mm")
    Ta, Tm = _v(Ta, "N*mm", "[force]*[length]", "Ta"), _v(Tm, "N*mm", "[force]*[length]", "Tm")
    Se, Su = _v(Se, "MPa", "[pressure]", "Se"), _v(Sut, "MPa", "[pressure]", "Sut")
    A = math.sqrt(4 * (Kf * Ma) ** 2 + 3 * (Kfs * Ta) ** 2)
    B = math.sqrt(4 * (Kf * Mm) ** 2 + 3 * (Kfs * Tm) ** 2)
    if criterion == "goodman":
        inv = 16 / (math.pi * d**3) * (A / Se + B / Su)
    else:
        inv = 8 * A / (math.pi * d**3 * Se) * (1 + math.sqrt(1 + (2 * B * Se / (A * Su)) ** 2)) if A > 0 else 16 * B / (math.pi * d**3 * Su)
    return _r(f"shaft fatigue safety factor ({criterion})", 1 / inv if inv else math.inf, "inverse of the diameter relation solved for n", ["same assumptions as shaft_diameter"], f"{SH} Eqs.7-7..7-10")


def shaft_static_sf(d, M, T, Sy) -> MResult:
    d, M, T, Sy = _v(d, "mm", "[length]", "d"), _v(M, "N*mm", "[force]*[length]", "M"), _v(T, "N*mm", "[force]*[length]", "T"), _v(Sy, "MPa", "[pressure]", "Sy")
    s = 16 / (math.pi * d**3) * math.sqrt(4 * M**2 + 3 * T**2)
    return _r("shaft static safety factor", Sy / s, "sigma' = 16/(pi d^3) sqrt(4M^2+3T^2); n = Sy/sigma'", ["distortion energy at the peak combined load; no stress concentration (apply Kt for brittle only)"], f"{SH} Eq.7-4")


def rayleigh_critical_speed(weights, deflections) -> MResult:
    """First critical speed: w = sqrt(g sum(W y) / sum(W y^2)) for lumped weights (N) and static deflections (mm) at their locations."""
    W = [_v(w, "N", "[force]", "W") for w in weights]
    y = [_v(d, "m", "[length]", "y") for d in deflections]
    w = math.sqrt(G0 * sum(a * b for a, b in zip(W, y)) / sum(a * b * b for a, b in zip(W, y)))
    return _r("first critical speed (Rayleigh)", _u(w * 60 / (2 * math.pi), "rpm"), "w1 = sqrt(g sum(W y) / sum(W y^2))",
              ["rigid supports (bearing compliance lowers it); upper bound of the true first critical speed (error ~ few %)", "deflections from the actual static load incl. shaft self weight; run at < 0.7 wcr or > 1.4 wcr"],
              f"{SH} Eq.7-23 (Rayleigh)", omega=_u(w, "rad/s"))


def dunkerley_critical_speed(*speeds) -> MResult:
    w = [_v(s, "rpm", "1/[time]", "n") if isinstance(s, pint.Quantity) else float(s) for s in speeds]
    return _r("critical speed (Dunkerley)", _u(1 / math.sqrt(sum(1 / x**2 for x in w)), "rpm"), "1/w1^2 = sum 1/wi^2", ["lower bound; wi = critical speed with only element i present"], f"{SH} Eq.7-26")


# ============================================================ gears (Shigley ch.13/14, AGMA 2001)
_LEWIS_Y = [(12, .245), (13, .261), (14, .276), (15, .289), (16, .295), (17, .302), (18, .308), (19, .314), (20, .322), (21, .328), (22, .331), (24, .337), (26, .346), (28, .353),
            (30, .359), (34, .371), (38, .384), (43, .397), (50, .409), (60, .422), (75, .435), (100, .447), (150, .460), (300, .472), (1e9, .485)]


def lewis_form_factor(z: int) -> float:
    for (a, ya), (b, yb) in zip(_LEWIS_Y, _LEWIS_Y[1:]):
        if a <= z <= b:
            return ya + (yb - ya) * (z - a) / (b - a) if b < 1e8 else yb
    return 0.245


def gear_geometry(m, z1: int, z2: int, phi_deg: float = 20.0) -> MResult:
    m = _v(m, "mm", "[length]", "m")
    ph = math.radians(phi_deg)
    r1, r2 = m * z1 / 2, m * z2 / 2
    rb1, rb2 = r1 * math.cos(ph), r2 * math.cos(ph)
    C = r1 + r2
    mc = (math.sqrt((r1 + m) ** 2 - rb1**2) + math.sqrt((r2 + m) ** 2 - rb2**2) - C * math.sin(ph)) / (math.pi * m * math.cos(ph))
    nmin = 2 / math.sin(ph) ** 2
    return _r("spur gear geometry", mc, "mc = [sqrt(ra1^2-rb1^2)+sqrt(ra2^2-rb2^2) - C sin(phi)] / (pi m cos(phi)); Nmin = 2/sin^2(phi)",
              ["standard full-depth, addendum = m, no profile shift", "mc >= 1.2 minimum, >= 1.4 preferred (smooth/quiet)", "undercut-free if z >= Nmin (17.1 at 20 deg: use 18)"], f"{SH} Eqs.13-12, 13-11; {MH} (gear geometry)",
              contact_ratio=mc, d1=_u(2 * r1, "mm"), d2=_u(2 * r2, "mm"), center_distance=_u(C, "mm"), n_min_undercut=nmin, ratio=z2 / z1)


def gear_undercut_min_teeth(phi_deg: float = 20.0, k: float = 1.0) -> MResult:
    return _r("minimum teeth without undercut", 2 * k / math.sin(math.radians(phi_deg)) ** 2, "N_min = 2 k / sin^2(phi)", ["k = addendum/module (1 full depth); with profile shift x >= (17 - z)/17 avoids undercut at 20 deg"], f"{SH} Eq.13-11; {MH}")


def gear_center_distance_backlash(m, z1: int, z2: int, delta_c=0.0, phi_deg: float = 20.0) -> MResult:
    m, dc = _v(m, "mm", "[length]", "m"), _v(delta_c, "mm", "[length]", "dC")
    C = m * (z1 + z2) / 2
    jt = 2 * dc * math.tan(math.radians(phi_deg))
    return _r("circumferential backlash", _u(jt, "mm"), "jt = 2 dC tan(phi)  (added to the zero-backlash value)", [f"nominal centre distance {C:.3f} mm; zero-backlash tooth thickness assumed (real gears carry thickness tolerance: add 0.03-0.1 m typical)", "extra centre distance only"], f"{SH} sec.13-?; {MH} (backlash)", center_distance=_u(C, "mm"))


def lewis_bending_stress(Wt, b, m, z: int) -> MResult:
    Wt, b, m = _v(Wt, "N", "[force]", "Wt"), _v(b, "mm", "[length]", "b"), _v(m, "mm", "[length]", "m")
    Y = lewis_form_factor(int(z))
    return _r("Lewis bending stress", _u(Wt / (b * m * Y), "MPa"), "sigma = Wt / (b m Y)", [f"Y={Y:.3f} for z={z} (20 deg full depth, Shigley Table 14-2)", "load at the tooth tip, no dynamic or stress-concentration factors: lower bound, use agma_bending_stress for design"], f"{SH} Eq.14-3 (Lewis)")


def gear_dynamic_factor(V, Qv: int = 6) -> MResult:
    V = _v(V, "m/s", "[length]/[time]", "V")
    B = 0.25 * (12 - Qv) ** (2 / 3)
    A = 50 + 56 * (1 - B)
    return _r("dynamic factor Kv", ((A + math.sqrt(200 * V)) / A) ** B, "Kv = ((A + sqrt(200 V))/A)^B, B=0.25(12-Qv)^(2/3), A=50+56(1-B)", [f"quality number Qv={Qv} (6-7 commercial, 8-11 precision; cut gears ~5-7)", "V in m/s; valid up to the V_max of that Qv"], f"{SH} Eq.14-27 (AGMA 2001)")


def agma_bending_stress(Wt, b, m, z: int, V, Ko: float = 1.25, Qv: int = 6, Ks: float = 1.0, Km: float = 1.3, J=None) -> MResult:
    Wt, b, m = _v(Wt, "N", "[force]", "Wt"), _v(b, "mm", "[length]", "b"), _v(m, "mm", "[length]", "m")
    Kv = gear_dynamic_factor(V, Qv).value
    J = J if J is not None else lewis_form_factor(int(z))
    return _r("AGMA bending stress", _u(Wt * Ko * Kv * Ks * Km / (b * m * J), "MPa"), "sigma = Wt Ko Kv Ks Km Kb / (b m J), Kb=1",
              [f"Ko={Ko} (1.0 uniform, 1.25 light shock, 1.75 heavy), Kv={Kv:.3f}, Ks={Ks}, Km={Km} (b<50 mm accurate mounting; assumed typical)", "J approximated by the Lewis Y when not given (J of AGMA charts is within ~10% for 20 deg full depth: assumed typical)", "spur gears, single-pair tooth contact at the tip is NOT assumed (HPSTC)"],
              f"{SH} Eq.14-15 (AGMA 2001-D04)")


def gear_elastic_coefficient(E1, nu1, E2, nu2) -> MResult:
    E1, E2 = _v(E1, "MPa", "[pressure]", "E1"), _v(E2, "MPa", "[pressure]", "E2")
    return _r("elastic coefficient Cp", math.sqrt(1 / (math.pi * ((1 - nu1**2) / E1 + (1 - nu2**2) / E2))), "Cp = sqrt(1 / (pi ((1-nu1^2)/E1 + (1-nu2^2)/E2)))  [sqrt(MPa)]", ["steel-steel: 191 sqrt(MPa) (Shigley Table 14-8, rounded)"], f"{SH} Eq.14-13")


def agma_contact_stress(Wt, b, m, z1: int, z2: int, V, Cp=191.0, Ko: float = 1.25, Qv: int = 6, Ks: float = 1.0, Km: float = 1.3, Cf: float = 1.0, phi_deg: float = 20.0) -> MResult:
    Wt, b, m = _v(Wt, "N", "[force]", "Wt"), _v(b, "mm", "[length]", "b"), _v(m, "mm", "[length]", "m")
    Kv = gear_dynamic_factor(V, Qv).value
    ph = math.radians(phi_deg)
    mg = z2 / z1
    I = math.cos(ph) * math.sin(ph) / 2 * mg / (mg + 1)
    dp = m * z1
    return _r("AGMA contact stress", _u(_f(Cp) * math.sqrt(Wt * Ko * Kv * Ks * Km * Cf / (b * dp * I)), "MPa"), "sigma_c = Cp sqrt(Wt Ko Kv Ks Km Cf / (b d_p I)), I = cos(phi) sin(phi)/2 * mG/(mG+1)",
              [f"external spur pair, mG={mg:.3f}, I={I:.4f}, Kv={Kv:.3f}", "Cp default 191 sqrt(MPa) steel on steel; Cf=1 smooth finish", "pitting is a stress-ratio check: load margin = (Sc/sigma_c)^2"], f"{SH} Eqs.14-16, 14-23")


def gear_allowable_stress(HB) -> MResult:
    hb = _f(HB)
    return _r("gear allowable (grade 1 steel)", _u(0.533 * hb + 88.3, "MPa"), "St = 0.533 HB + 88.3 (bending, 1e7 cycles, R=0.99); Sc = 2.22 HB + 200 (contact)",
              ["through-hardened Grade 1 steel; life factors ZN=YN=1, reliability 99%", "Sc given in extra['Sc']"], f"{SH} Eqs.14-?; AGMA 2001 Fig.14-2/14-5 fits", Sc=_u(2.22 * hb + 200, "MPa"))


# ============================================================ belts, chains, power screws
def capstan_ratio(mu: float, wrap_deg) -> MResult:
    th = math.radians(_f(wrap_deg)) if not isinstance(wrap_deg, pint.Quantity) else _v(wrap_deg, "rad", "[]", "wrap")
    return _r("capstan tension ratio", math.exp(_f(mu) * th), "T1/T2 = exp(mu theta)", ["flat belt/rope on a drum, friction fully developed (slipping imminent)", "centrifugal force neglected"], f"{SH} Eq.17-?; {MH}")


def gt2_belt_check(torque, pulley_teeth: int, width, teeth_in_mesh=None, force_per_tooth_mm: float = 2.0, pitch=None) -> MResult:
    """Tooth shear capacity of a 2 mm GT2 belt: tangential force F = T/r vs capacity = teeth_in_mesh * width * q (q N per tooth per mm width)."""
    T, w = _v(torque, "N*mm", "[force]*[length]", "T"), _v(width, "mm", "[length]", "w")
    p = 2.0 if pitch is None else _v(pitch, "mm", "[length]", "pitch")
    r = pulley_teeth * p / (2 * math.pi)
    F = T / r
    zm = teeth_in_mesh if teeth_in_mesh is not None else max(pulley_teeth / 2, 1)
    cap = zm * w * force_per_tooth_mm
    return _r("GT2 tooth shear safety factor", cap / F, "F = T/r_pitch; capacity = z_mesh * width * q;  n = capacity / F",
              [f"q = {force_per_tooth_mm:g} N per tooth per mm width: assumed typical, NOT a manufacturer rating (use Gates/ContiTech tables)", "teeth in mesh default = half the pulley teeth (wrap 180 deg); fewer than 6 engaged teeth risks tooth jump", "small-pulley (< 16 teeth) belts also lose life from bending"],
              f"{MH} (synchronous belts); Gates PowerGrip GT2 design manual (qualitative)", F=_u(F, "N"), capacity=_u(cap, "N"))


def power_screw(F, dm, lead, mu=0.15, mu_c=0.0, d_collar=0.0, alpha_deg: float = 0.0) -> MResult:
    """Raise/lower torque, efficiency, self-locking. alpha_deg = thread half-angle (0 square, 14.5 Acme, 30 ISO metric trapezoid... use 15)."""
    F, dm, l = _v(F, "N", "[force]", "F"), _v(dm, "mm", "[length]", "dm"), _v(lead, "mm", "[length]", "lead")
    dc = _v(d_collar, "mm", "[length]", "dc") if d_collar else 0.0
    mu, muc = _f(mu), _f(mu_c)
    sec = 1 / math.cos(math.radians(alpha_deg))
    Tr = F * dm / 2 * (l + math.pi * mu * dm * sec) / (math.pi * dm - mu * l * sec) + F * muc * dc / 2
    Tl = F * dm / 2 * (math.pi * mu * dm * sec - l) / (math.pi * dm + mu * l * sec) + F * muc * dc / 2
    e = F * l / (2 * math.pi * Tr)
    sl = math.pi * mu * dm * sec > l   # thread self-locking (collar friction helps further)
    return _r("power screw raise torque", _u(Tr / 1000, "N*m"), "TR = F dm/2 (l + pi mu dm sec a)/(pi dm - mu l sec a) + F mu_c dc/2;  TL likewise;  e = F l/(2 pi TR)",
              [f"lower torque TL = {Tl / 1000:.3f} N*m (negative = back-driving)", "self-locking when pi mu dm sec(a) > l (needs mu > l/(pi dm)); vibration can still back-drive: use a brake on critical loads", f"mu={mu:g} (thread), mu_c={muc:g} (collar); friction values are assumed typical (steel/bronze lubricated 0.1-0.15)", "efficiency is for the thread plus collar"],
              f"{SH} Eqs.8-1..8-6 (power screws)", T_lower=_u(Tl / 1000, "N*m"), efficiency=e, self_locking=sl)


# ============================================================ press/shrink fits, thick walls, vessels
def lame_stress(p_i, p_o, a, b, r) -> MResult:
    pi_, po = _v(p_i, "MPa", "[pressure]", "p_i"), _v(p_o, "MPa", "[pressure]", "p_o")
    a, b, r = _v(a, "mm", "[length]", "a"), _v(b, "mm", "[length]", "b"), _v(r, "mm", "[length]", "r")
    c1 = (pi_ * a**2 - po * b**2) / (b**2 - a**2)
    c2 = (pi_ - po) * a**2 * b**2 / ((b**2 - a**2) * r**2)
    st, sr = c1 + c2, c1 - c2
    return _r("Lame hoop stress", _u(st, "MPa"), "sigma_t = (pi a^2 - po b^2)/(b^2-a^2) + (pi-po) a^2 b^2 /((b^2-a^2) r^2); sigma_r = same with minus", ["thick-walled cylinder, plane stress in the radial plane (open ends)", "elastic; peak hoop stress at the inner radius"], f"{SH} Eq.3-50; {RK} Table 13.5", sigma_r=_u(sr, "MPa"))


def thin_wall_pressure(p, D, t) -> MResult:
    p, D, t = _v(p, "MPa", "[pressure]", "p"), _v(D, "mm", "[length]", "D"), _v(t, "mm", "[length]", "t")
    return _r("thin-wall hoop stress", _u(p * D / (2 * t), "MPa"), "sigma_t = p D/(2t), sigma_L = p D/(4t)", ["valid for D/t > 20 (error <5%): use Lame below", "D = mean diameter; static; no weld efficiency or corrosion allowance (ASME: divide by E_joint, add CA)"], f"{SH} Eqs.3-52, 3-53; ASME VIII-1 UG-27 (summary)", sigma_L=_u(p * D / (4 * t), "MPa"))


def press_fit_pressure(delta_radial, d, d_outer_hub, E_hub, nu_hub, E_shaft, nu_shaft, d_inner_shaft=0.0) -> MResult:
    dl, d = _v(delta_radial, "mm", "[length]", "delta"), _v(d, "mm", "[length]", "d")
    do = _v(d_outer_hub, "mm", "[length]", "do")
    di = _v(d_inner_shaft, "mm", "[length]", "di") if d_inner_shaft else 0.0
    Eo, Ei = _v(E_hub, "MPa", "[pressure]", "E_hub"), _v(E_shaft, "MPa", "[pressure]", "E_shaft")
    p = dl / ((d / 2) * ((1 / Eo) * ((do**2 + d**2) / (do**2 - d**2) + nu_hub) + (1 / Ei) * ((d**2 + di**2) / (d**2 - di**2) - nu_shaft)))
    ho = p * (do**2 + d**2) / (do**2 - d**2)
    return _r("interface pressure", _u(p, "MPa"), "p = delta / (r [ (1/Eo)((do^2+d^2)/(do^2-d^2) + nu_o) + (1/Ei)((d^2+di^2)/(d^2-di^2) - nu_i) ])",
              ["delta is the RADIAL interference (half the diametral), r = d/2 mating radius", "elastic, long hub, no surface-roughness flattening (real interference drops ~ 2*(Rz_shaft+Rz_hub)*0.4: assumed typical)", f"hub bore hoop stress = {ho:.1f} MPa (extra['hub_hoop'])"], f"{SH} Eq.3-57 (Lame)", hub_hoop=_u(ho, "MPa"))


def press_fit_torque(p, d, L, mu=0.12) -> MResult:
    p, d, L = _v(p, "MPa", "[pressure]", "p"), _v(d, "mm", "[length]", "d"), _v(L, "mm", "[length]", "L")
    F = _f(mu) * p * math.pi * d * L
    return _r("press-fit torque capacity", _u(F * d / 2 / 1000, "N*m"), "T = mu p pi d^2 L / 2;  axial force F = mu p pi d L", [f"mu = {_f(mu):g} (steel-steel dry 0.12-0.2, assumed typical)", "no stress concentration at hub edges (fretting fatigue: derate in alternating torque)"], f"{SH} Eq.3-? / {MH} (shrink fits)", axial_force=_u(F, "N"))


def press_fit_iso(nominal_mm: float, code: str, D_hub, E_hub, nu_hub, E_shaft, nu_shaft, L, mu=0.12, d_inner_shaft=0.0) -> MResult:
    """ISO 286 hole-basis fit (tools/fits.py) -> min/max pressure and torque. Uses the guaranteed MIN interference for capacity and the MAX for hub stress."""
    from oresme.tools.fits import fit
    f = fit(nominal_mm, code)
    imin, imax = max(-f.max_clearance_mm, 0.0), max(-f.min_clearance_mm, 0.0)
    kw = dict(d=Q(nominal_mm, "mm"), d_outer_hub=D_hub, E_hub=E_hub, nu_hub=nu_hub, E_shaft=E_shaft, nu_shaft=nu_shaft, d_inner_shaft=d_inner_shaft)
    pmin = press_fit_pressure(Q(imin / 2, "mm"), **kw)
    pmax = press_fit_pressure(Q(imax / 2, "mm"), **kw)
    T = press_fit_torque(pmin.value, Q(nominal_mm, "mm"), L, mu)
    return _r("ISO fit torque capacity (min)", T.value, "ISO 286 limits -> Lame pressure -> T = mu p pi d^2 L/2", [f"{f.code}: interference {imin * 1000:.0f}..{imax * 1000:.0f} um diametral ({f.kind})", "capacity from guaranteed minimum interference, hub stress from maximum"] + pmin.assumptions[:2],
              "ISO 286-1/-2 via tools/fits.py + " + SH + " Eq.3-57", p_min=pmin.value, p_max=pmax.value, hub_hoop_max=pmax.extra["hub_hoop"], interference_um=(imin * 1000, imax * 1000))


def shrink_temperature(interference_diametral, d, alpha_um_mk, clearance=None) -> MResult:
    i, d, c = _v(interference_diametral, "mm", "[length]", "i"), _v(d, "mm", "[length]", "d"), _v(clearance if clearance is not None else Q(0.02, "mm"), "mm", "[length]", "c")
    a = _f(alpha_um_mk) * 1e-6
    return _r("shrink-fit heating", _u((i + c) / (a * d), "delta_degC"), "dT = (i + c_assembly) / (alpha d)", ["heat the hub only; assembly clearance default 0.02 mm", "keep below tempering/ degradation temperature of the material"], f"{SH} sec.3-? ; {MH} (shrink fits)")


def thermal_expansion(alpha_um_mk, L, dT) -> MResult:
    L, dT = _v(L, "mm", "[length]", "L"), float(dT.to("delta_degC").magnitude) if isinstance(dT, pint.Quantity) else float(dT)
    return _r("thermal expansion", _u(_f(alpha_um_mk) * 1e-6 * L * dT, "mm"), "dL = alpha L dT", ["uniform temperature, free expansion; constant alpha (typical handbook value)"], f"{SH} Table A-5; {MH}")


def thermal_fit_clearance_change(alpha_hole, alpha_shaft, d, dT) -> MResult:
    d = _v(d, "mm", "[length]", "d")
    dT = float(dT.to("delta_degC").magnitude) if isinstance(dT, pint.Quantity) else float(dT)
    return _r("diametral clearance change", _u((_f(alpha_hole) - _f(alpha_shaft)) * 1e-6 * d * dT, "mm"), "dc = (alpha_hole - alpha_shaft) d dT", ["both parts at the same temperature; positive = clearance grows (e.g. steel pin in aluminium bore when hot)"], f"{MH} (thermal fits)")


# ============================================================ welds (Shigley ch.9, Roark)
WELD_ELECTRODE = {"E60": (427, 345), "E70": (482, 393), "E80": (551, 462)}   # Sut, Sy MPa, Shigley Table 9-3


def fillet_weld_stress(F, h, L) -> MResult:
    F, h, L = _v(F, "N", "[force]", "F"), _v(h, "mm", "[length]", "h"), _v(L, "mm", "[length]", "L")
    t = F / (0.707 * h * L)
    return _r("fillet weld throat shear", _u(t, "MPa"), "tau = F / (0.707 h L)", ["parallel or transverse shear load treated as shear on the throat (conservative for transverse)", "equal-leg fillet, leg h, effective throat 0.707 h; weld metal governs (check base metal separately)", "allowable shear: 0.30 Sut(electrode) static (AISC); E70xx -> 145 MPa; fatigue much lower (AWS detail category)"], f"{SH} Eq.9-3; {RK} sec.? (welds); AWS D1.1 / AISC")


def weld_group_bending_stress(M, h, I_u, c) -> MResult:
    M, h, Iu, c = _v(M, "N*mm", "[force]*[length]", "M"), _v(h, "mm", "[length]", "h"), _v(I_u, "mm**3", "[length]**3", "Iu"), _v(c, "mm", "[length]", "c")
    return _r("weld group bending throat stress", _u(M * c / (0.707 * h * Iu), "MPa"), "tau = M c / (0.707 h Iu), Iu = unit second moment of the weld line (mm^3)", ["Iu from the weld pattern (Shigley Table 9-2), e.g. two vertical welds of length d at distance b: Iu = d^3/6 + b^2 d/2", "combine with direct shear vectorially"], f"{SH} Eq.9-? / Table 9-2")


# ============================================================ beams, sections, columns
def _comp(rects):
    """Composite of rectangles (w, h, xc, yc, sign) -> A, xbar, ybar, Ix, Iy about the centroid."""
    A = sum(s * w * h for w, h, x, y, s in rects)
    xb = sum(s * w * h * x for w, h, x, y, s in rects) / A
    yb = sum(s * w * h * y for w, h, x, y, s in rects) / A
    Ix = sum(s * (w * h**3 / 12 + w * h * (y - yb) ** 2) for w, h, x, y, s in rects)
    Iy = sum(s * (h * w**3 / 12 + w * h * (x - xb) ** 2) for w, h, x, y, s in rects)
    ymax = max(y + h / 2 for w, h, x, y, s in rects if s > 0) - yb
    ymin = yb - min(y - h / 2 for w, h, x, y, s in rects if s > 0)
    return A, Ix, Iy, max(ymax, ymin)


def section_properties(kind: str, **dims) -> MResult:
    """kind: rect(b,h) | round(d) | tube(D,t) | rect_tube(b,h,t) | ibeam(h,b,tw,tf) | channel(h,b,tw,tf) | extrusion_2020(). Dims are Quantities (length). Ix is about the bending axis, c = distance to the extreme fibre."""
    L = {k: _v(v, "mm", "[length]", k) for k, v in dims.items()}
    src, note = RK + " Table A.1; " + SH + " Table A-18", []
    if kind == "rect":
        A, Ix, Iy, c = L["b"] * L["h"], L["b"] * L["h"] ** 3 / 12, L["h"] * L["b"] ** 3 / 12, L["h"] / 2
    elif kind == "round":
        A, Ix, Iy, c = math.pi * L["d"] ** 2 / 4, math.pi * L["d"] ** 4 / 64, math.pi * L["d"] ** 4 / 64, L["d"] / 2
    elif kind == "tube":
        Di = L["D"] - 2 * L["t"]
        A, Ix = math.pi / 4 * (L["D"] ** 2 - Di**2), math.pi / 64 * (L["D"] ** 4 - Di**4)
        Iy, c = Ix, L["D"] / 2
    elif kind == "rect_tube":
        b, h, t = L["b"], L["h"], L["t"]
        A, Ix, Iy, c = _comp([(b, h, 0, 0, 1), (b - 2 * t, h - 2 * t, 0, 0, -1)])
    elif kind in ("ibeam", "channel"):
        h, b, tw, tf = L["h"], L["b"], L["tw"], L["tf"]
        if kind == "ibeam":
            r = [(tw, h - 2 * tf, 0, 0, 1), (b, tf, 0, (h - tf) / 2, 1), (b, tf, 0, -(h - tf) / 2, 1)]
        else:
            r = [(tw, h, tw / 2, 0, 1), (b - tw, tf, tw + (b - tw) / 2, (h - tf) / 2, 1), (b - tw, tf, tw + (b - tw) / 2, -(h - tf) / 2, 1)]
        A, Ix, Iy, c = _comp(r)
        note.append("parallel-flange idealisation, root fillets and flange taper neglected (adds ~2-5% to catalogue values)")
    elif kind == "extrusion_2020":
        A, Ix, Iy, c = 185.0, 7400.0, 7400.0, 10.0
        note.append("2020 T/V-slot profile: A, I are assumed typical (about 0.74 cm4); take the supplier datasheet value for real work")
        src = "supplier datasheets (assumed typical)"
    else:
        raise ValueError("unknown section kind")
    return _r(f"{kind} second moment Ix", _u(Ix, "mm**4"), "I = sum(b h^3/12 + A y^2) over the section", ["bending about the strong (x) axis; elastic, prismatic", "S = I/c"] + note, src,
              A=_u(A, "mm**2"), Iy=_u(Iy, "mm**4"), c=_u(c, "mm"), S=_u(Ix / c, "mm**3"))


BEAM_CASES = {   # kind: (deflection coeff of F L^3/(EI), moment coeff of F L), point load F at midspan or end / UDL total W
    "ss_point_center": (1 / 48, 1 / 4), "ss_udl": (5 / 384, 1 / 8), "cant_point_end": (1 / 3, 1.0), "cant_udl": (1 / 8, 1 / 2),
    "fixed_point_center": (1 / 192, 1 / 8), "fixed_udl": (1 / 384, 1 / 12), "propped_udl": (0.0054, 1 / 8)}


def beam_case(kind: str, W, L, E, I, c) -> MResult:
    k_d, k_m = BEAM_CASES[kind]
    W, L, E, I, c = _v(W, "N", "[force]", "W"), _v(L, "mm", "[length]", "L"), _v(E, "MPa", "[pressure]", "E"), _v(I, "mm**4", "[length]**4", "I"), _v(c, "mm", "[length]", "c")
    d = k_d * W * L**3 / (E * I)
    M = k_m * W * L
    return _r("beam max deflection", _u(d, "mm"), "delta = kd W L^3 / (E I);  M_max = km W L;  sigma = M c / I", [f"case {kind}: W is the point load or the TOTAL distributed load", "Euler-Bernoulli (shear deformation neglected: add for L/h < 8), small deflection, linear elastic", "stress is nominal bending only; add stress concentrations and local contact"], f"{RK} Table 8.1; {SH} Table A-9",
              M_max=_u(M / 1000, "N*m"), sigma_max=_u(M * c / I, "MPa"))


def euler_critical_load(E, I, L, K: float = 1.0) -> MResult:
    E, I, L = _v(E, "MPa", "[pressure]", "E"), _v(I, "mm**4", "[length]**4", "I"), _v(L, "mm", "[length]", "L")
    return _r("Euler critical load", _u(math.pi**2 * E * I / (K * L) ** 2, "N"), "Pcr = pi^2 E I / (K L)^2", ["K: pinned-pinned 1.0, fixed-free 2.0, fixed-pinned 0.7, fixed-fixed 0.5 (use 0.65/0.8/1.2/2.1 for real, imperfect supports)", "valid for slenderness K L/r above the Johnson transition"], f"{SH} Eq.4-42; {RK} Table 15.1")


def column_critical_load(E, I, A, L, Sy, K: float = 1.0) -> MResult:
    E_, I_, A_, L_, S = (_v(E, "MPa", "[pressure]", "E"), _v(I, "mm**4", "[length]**4", "I"), _v(A, "mm**2", "[length]**2", "A"),
                         _v(L, "mm", "[length]", "L"), _v(Sy, "MPa", "[pressure]", "Sy"))
    r = math.sqrt(I_ / A_)
    lam = K * L_ / r
    lam1 = math.sqrt(2 * math.pi**2 * E_ / S)
    if lam >= lam1:
        P, mode = math.pi**2 * E_ * A_ / lam**2, "Euler"
    else:
        P, mode = A_ * (S - S**2 * lam**2 / (4 * math.pi**2 * E_)), "Johnson"
    return _r("column critical load", _u(P, "N"), "Euler if K L/r >= sqrt(2 pi^2 E/Sy); else Johnson Pcr = A (Sy - (Sy K L/(2 pi r))^2 / E)", [f"slenderness {lam:.1f}, transition {lam1:.1f} -> {mode}", "centric load, straight column; use a safety factor >= 2-3 (eccentricity and imperfections: secant formula)"], f"{SH} Eqs.4-42, 4-46", mode=mode, slenderness=lam)


# ============================================================ hydraulics, flywheels
def hydraulic_cylinder_force(p, bore, rod=None, eff: float = 0.9, retract: bool = False) -> MResult:
    p, D = _v(p, "MPa", "[pressure]", "p"), _v(bore, "mm", "[length]", "bore")
    d = _v(rod, "mm", "[length]", "rod") if rod is not None else 0.0
    A = math.pi / 4 * (D**2 - (d**2 if retract else 0.0))
    return _r("cylinder force", _u(p * A * _f(eff), "N"), "F = p A eta, A = pi/4 D^2 (extend) or pi/4 (D^2 - d^2) (retract)", [f"seal/friction efficiency eta={_f(eff):g} (assumed typical 0.85-0.95)", "back-pressure on the other side neglected; rod buckling needs a separate column check"], f"{MH} (hydraulics); ISO 3320 bore series")


def flywheel_energy(I, rpm) -> MResult:
    I = _v(I, "kg*m**2", "[mass]*[length]**2", "I")
    w = (_v(rpm, "1/min", "1/[time]", "rpm") if isinstance(rpm, pint.Quantity) else float(rpm)) * 2 * math.pi / 60
    return _r("flywheel kinetic energy", _u(0.5 * I * w**2, "J"), "E = I w^2 / 2", ["rigid body, no losses"], f"{SH} Eq.5-?; {MH}", omega=_u(w, "rad/s"))


def flywheel_inertia_for_fluctuation(dE, Cs, rpm) -> MResult:
    dE = _v(dE, "J", "[force]*[length]", "dE")
    w = (_v(rpm, "1/min", "1/[time]", "rpm") if isinstance(rpm, pint.Quantity) else float(rpm)) * 2 * math.pi / 60
    return _r("flywheel inertia required", _u(dE / (_f(Cs) * w**2), "kg*m**2"), "I = dE / (Cs w^2)", ["Cs = (w_max - w_min)/w_avg coefficient of fluctuation (0.01-0.05 typical machines)", "dE = energy to be absorbed/supplied per cycle"], f"{SH} Eq.5-64")


def flywheel_rim_stress(rho, v) -> MResult:
    rho, v = _v(rho, "kg/m**3", "[mass]/[length]**3", "rho"), _v(v, "m/s", "[length]/[time]", "v")
    return _r("flywheel rim hoop stress", _u(rho * v**2 / 1e6, "MPa"), "sigma = rho v^2 (thin rotating ring)", ["thin ring; solid disk centre stress = (3+nu)/8 rho w^2 r^2 (about 0.41 rho v^2 for steel)", "stay under ~1/3 of yield (cast iron ~ 1/10 UTS); burst speed ~ 1.4-2x"], f"{SH} Eq.3-55; {RK} Table 16.1")


CALC_NAMES = (
    "wahl_factor", "spring_rate", "spring_shear_stress", "spring_solid_height", "spring_wire_strength", "spring_buckling", "spring_surge_frequency", "spring_fatigue_sf",
    "thread_stress_area", "bolt_class_strength", "bolt_preload_from_torque", "bolt_stiffness", "member_stiffness", "bolt_joint", "thread_strip_sf",
    "bearing_equivalent_load", "bearing_life", "shaft_fit_advice", "endurance_limit", "notch_sensitivity", "fatigue_kf", "kt_plate_hole", "kt_shaft_feature", "sn_strength", "cycles_to_failure",
    "shaft_diameter", "shaft_safety_factor", "shaft_static_sf", "rayleigh_critical_speed", "dunkerley_critical_speed",
    "gear_geometry", "gear_undercut_min_teeth", "gear_center_distance_backlash", "lewis_bending_stress", "gear_dynamic_factor", "agma_bending_stress", "gear_elastic_coefficient",
    "agma_contact_stress", "gear_allowable_stress", "capstan_ratio", "gt2_belt_check", "power_screw", "lame_stress", "thin_wall_pressure", "press_fit_pressure", "press_fit_torque",
    "press_fit_iso", "shrink_temperature", "thermal_expansion", "thermal_fit_clearance_change", "fillet_weld_stress", "weld_group_bending_stress", "section_properties", "beam_case",
    "euler_critical_load", "column_critical_load", "hydraulic_cylinder_force", "flywheel_energy", "flywheel_inertia_for_fluctuation", "flywheel_rim_stress")


# ============================================================ harness-facing case checks (plain mm / N / MPa / N*m / rpm)
CHECK_KINDS = {
    "spring": ("safety_factor_spring", "spring_sf_fatigue", "spring_rate_n_mm", "spring_stress_mpa", "spring_solid_ok", "spring_buckling_ok", "spring_surge_hz"),
    "bolt": ("bolt_sf_separation", "bolt_sf_yield", "bolt_sf_fatigue", "bolt_sf_strip", "bolt_sf_slip", "bolt_preload_n"),
    "bearing": ("bearing_l10_h", "bearing_equivalent_load_n", "bearing_p_over_c"),
    "shaft": ("shaft_sf", "shaft_sf_gerber", "shaft_sf_static"),
    "gear": ("gear_bending_sf", "gear_contact_sf", "gear_contact_ratio", "gear_undercut_ok"),
    "beam": ("beam_deflection_mm", "beam_stress_mpa", "beam_safety_factor"),
    "column": ("column_buckling_sf",),
    "pressfit": ("pressfit_torque_sf", "pressfit_hub_sf", "pressfit_pressure_mpa"),
}
# parameters the SPEC may fix (loads, size, grade...) vs those the agent supplies; spec values always win in `check`.
CHECK_PARAMS = {
    "spring": "loads F_max_N, F_min_N (0), travel_mm?, wire (music|hard_drawn|oil_tempered|chrome_vanadium|stainless_302); design: wire_d_mm, coil_d_mm (mean), n_active, free_length_mm, ends (squared_ground|plain), guided (bool)",
    "bolt": "loads P_max_N, P_min_N (0), Q_N (transverse), size (M6), grade (8.8); design: grip_mm, torque_nm (omitted: 75% proof), K (0.2), engagement_mm, mu (0.15), alpha_A (1.6), washer_d_mm",
    "bearing": "loads Fr_N, Fa_N (0), rpm, kind (ball|roller), reliability_pct (90); design: designation (608, 6204...) or C_N [+ C0_N], a_iso",
    "shaft": "loads Ma_Nm, Mm_Nm (0), Ta_Nm (0), Tm_Nm, n_required (1.5); design: d_mm, feature (none|keyseat|fillet|retaining_ring), r_mm, surface (machined|ground|hot_rolled|as_forged), reliability_pct",
    "gear": "loads torque_nm (pinion), rpm, Ko; design: module_mm, z1, z2, face_width_mm, HB (200), Qv (6), Km (1.3)",
    "beam": "loads kind (ss_point_center|ss_udl|cant_point_end|cant_udl|fixed_point_center|fixed_udl), W_N, L_mm; design: section (rect|round|tube|rect_tube|ibeam|channel|extrusion_2020) + dims_mm {b,h,d,D,t,tw,tf}",
    "column": "loads P_N, L_mm, K (1.0); design: section + dims_mm as for beam",
    "pressfit": "loads T_required_nm, L_mm (hub length), nominal_mm, mu (0.12); design: fit (e.g. H7/p6), D_hub_mm, shaft_E_mpa (207000)",
}


@dataclass
class CheckOut:
    metrics: dict
    lines: list
    assumptions: list
    sources: list


def _mat(material):
    return material  # a calc.materials.Material or None


def _need(d: dict, *keys):
    miss = [k for k in keys if d.get(k) is None]
    if miss:
        raise ValueError(f"missing input(s) {miss}; needed: {keys}")
    return [float(d[k]) if not isinstance(d[k], str) else d[k] for k in keys]


def _section_from(d: dict) -> MResult:
    dims = {k: Q(float(v), "mm") for k, v in (d.get("dims_mm") or {}).items()}
    return section_properties(d.get("section", "rect"), **dims)


def check(kind: str, loads: dict, design: dict, material=None) -> CheckOut:
    """Run one machine-element case. `loads` (from the spec) override `design` (from the agent) on any shared key."""
    if kind not in CHECK_KINDS:
        raise ValueError(f"unknown machine-case kind {kind!r}; have {sorted(CHECK_KINDS)}")
    d = {**(design or {}), **(loads or {})}
    m: dict = {}
    lines: list = []
    asm: list = []
    src: list = []

    def add(r: MResult, label=None):
        lines.append(str(r))
        asm.extend(a for a in r.assumptions if a not in asm)
        if r.source not in src:
            src.append(r.source)
        return r

    if kind == "spring":
        wire = d.get("wire", "music")
        wd, D, Na, L0, Fmax = _need(d, "wire_d_mm", "coil_d_mm", "n_active", "free_length_mm", "F_max_N")
        Fmin = float(d.get("F_min_N", 0))
        Nt = Na + (2 if d.get("ends", "squared_ground") == "squared_ground" else 0)
        wq, Dq = Q(wd, "mm"), Q(D, "mm")
        w = add(spring_wire_strength(wire, wq))
        G, E = w.extra["G"], w.extra["E"]
        k = add(spring_rate(G, wq, Dq, Na)).value.to("N/mm").magnitude
        Ls = add(spring_solid_height(wq, Nt)).value.to("mm").magnitude
        if d.get("ends") == "plain":
            Ls = wd * (Nt + 1)
        ts = spring_shear_stress(Q(Fmax, "N"), wq, Dq, wahl=False).value.to("MPa").magnitude
        tw_a = spring_shear_stress(Q((Fmax - Fmin) / 2, "N"), wq, Dq).value
        tw_m = spring_shear_stress(Q((Fmax + Fmin) / 2, "N"), wq, Dq).value
        add(spring_shear_stress(Q(Fmax, "N"), wq, Dq))
        ymax = Fmax / k
        m["spring_rate_n_mm"] = k
        m["spring_stress_mpa"] = ts
        m["safety_factor_spring"] = w.extra["Ssy"].to("MPa").magnitude / ts
        m["spring_solid_ok"] = float(L0 - 1.15 * ymax >= Ls)
        lines.append(f"deflection at Fmax {ymax:.2f} mm, free {L0:g} mm, solid {Ls:.2f} mm (need L0 - 1.15 y >= Ls: {'ok' if m['spring_solid_ok'] else 'FAIL'}; 15% overrun)")
        bk = add(spring_buckling(Q(L0, "mm"), Dq, Q(ymax, "mm"), E, G, "fixed_fixed" if not d.get("guided") else "fixed_fixed"))
        m["spring_buckling_ok"] = float(bk.value > 1.0 or d.get("guided", False))
        m["spring_sf_fatigue"] = add(spring_fatigue_sf(tw_a, tw_m, w.extra["Ssu"])).value
        m["spring_surge_hz"] = spring_surge_frequency(wq, Dq, Na, G, Q(7850, "kg/m**3")).value.to("Hz").magnitude
        if d.get("travel_mm") is not None:
            lines.append(f"stated travel {d['travel_mm']:g} mm at {Fmax:g} N implies a required rate {Fmax / float(d['travel_mm']):.3f} N/mm (design rate {k:.3f})")
        asm.append("static yield uses Ssy per Shigley Table 10-6 with Ks; fatigue uses Wahl Kw; set removal / presetting not modelled")
    elif kind == "bolt":
        size, grade = d.get("size", "M6"), str(d.get("grade", "8.8"))
        dd, P = parse_metric(size)
        grip, Pmax = _need(d, "grip_mm", "P_max_N")
        Pmin = float(d.get("P_min_N", 0))
        At = thread_stress_area(Q(dd, "mm"), Q(P, "mm"))
        add(At)
        cs = add(bolt_class_strength(grade, Q(dd, "mm")))
        E_m = float(d.get("member_E_mpa") or (material.E_mpa if material else 207000))
        kb = add(bolt_stiffness(Q(dd, "mm"), Q(grip, "mm"), pitch=Q(P, "mm"))).value
        km = add(member_stiffness(Q(dd, "mm"), Q(grip, "mm"), Q(E_m, "MPa"), d_w=Q(float(d["washer_d_mm"]), "mm") if d.get("washer_d_mm") else None)).value
        Spm = cs.extra["Sp"].magnitude
        if d.get("torque_nm") is not None:
            Fi = add(bolt_preload_from_torque(Q(float(d["torque_nm"]), "N*m"), Q(dd, "mm"), float(d.get("K", 0.2)))).value
        else:
            Fi = Q(0.75 * Spm * At.value.magnitude, "N")
            asm.append("no tightening torque given: preload = 75% of proof load (Shigley reusable-joint recommendation)")
        r = add(bolt_joint(Q(Pmax, "N"), Q(Pmin, "N"), Fi, kb, km, At.value, cs.extra["Sp"], cs.extra["Sut"], cs.extra["Se"],
                           Q_shear=Q(float(d.get("Q_N", 0)), "N"), mu=float(d.get("mu", 0.15)), alpha_A=float(d.get("alpha_A", 1.6))))
        m["bolt_preload_n"] = Fi.to("N").magnitude
        m["bolt_sf_separation"], m["bolt_sf_yield"], m["bolt_sf_fatigue"] = r.extra["n_sep"], r.extra["n_yield"], r.extra["n_fatigue"]
        if r.extra["n_slip"] != math.inf:
            m["bolt_sf_slip"] = r.extra["n_slip"]
        Le = float(d.get("engagement_mm") or dd)
        sut_int = float(d.get("internal_sut_mpa") or (material.uts_mpa or material.yield_mpa if material else 400))
        F_tot = r.extra["Fi_max"].magnitude + r.extra["C"] * Pmax
        m["bolt_sf_strip"] = add(thread_strip_sf(Q(F_tot, "N"), Q(dd, "mm"), Q(Le, "mm"), Q(sut_int, "MPa"), cs.extra["Sut"], Q(P, "mm"))).value
        lines.append(f"preload {Fi.magnitude:.0f} N, joint constant C={r.extra['C']:.3f}, kb={kb.magnitude:.0f} N/mm, km={km.magnitude:.0f} N/mm")
    elif kind == "bearing":
        Fr, rpm = _need(d, "Fr_N", "rpm")
        Fa = float(d.get("Fa_N", 0))
        C, C0 = d.get("C_N"), d.get("C0_N")
        if d.get("designation"):
            des = str(d["designation"])
            if des not in BEARING_DB:
                raise ValueError(f"bearing {des!r} not in the built-in catalogue {sorted(BEARING_DB)}; give C_N and C0_N from the datasheet")
            C, C0 = C or BEARING_DB[des][0], C0 or BEARING_DB[des][1]
            asm.append(f"C/C0 for {des} from recalled catalogue values (assumed typical): verify in the maker's datasheet")
        if C is None:
            raise ValueError("give designation or C_N")
        if Fa > 0 and C0 is None:
            C0 = 0.5 * float(C)
            asm.append("C0 not given: assumed C/2 for deep-groove balls (assumed typical)")
        P = add(bearing_equivalent_load(Q(Fr, "N"), Q(Fa, "N"), Q(float(C0), "N") if C0 else None)).value
        kind_b = d.get("kind", "ball")
        a1 = RELIABILITY_A1[int(d.get("reliability_pct", 90))]
        L = add(bearing_life(Q(float(C), "N"), P, rpm, kind_b, a1, float(d.get("a_iso", 1.0))))
        m["bearing_l10_h"] = L.value.to("hour").magnitude
        m["bearing_equivalent_load_n"] = P.to("N").magnitude
        m["bearing_p_over_c"] = P.to("N").magnitude / float(C)
        if m["bearing_p_over_c"] > 0.5:
            lines.append("WARNING: P/C > 0.5, outside the validity range of the life formula")
    elif kind == "shaft":
        if material is None:
            raise ValueError("shaft needs the spec material")
        if material.process or material.E_mpa < 60000:
            raise ValueError(f"{material.name}: shaft fatigue (Marin/Goodman) is valid for steels/aluminium, not polymers")
        dd, Ma = _need(d, "d_mm", "Ma_Nm")
        Mm, Ta, Tm = (float(d.get(k, 0)) for k in ("Mm_Nm", "Ta_Nm", "Tm_Nm"))
        Sut = material.uts_mpa or 1.2 * material.yield_mpa
        Sy = material.yield_mpa
        surf = d.get("surface", "machined")
        se = add(endurance_limit(Q(Sut, "MPa"), Q(dd, "mm"), surf, "bending", float(d.get("reliability_pct", 99)) if float(d.get("reliability_pct", 99)) in _REL else 99))
        Se = se.value
        if material.E_mpa < 120000:
            Se = Q(min(0.4 * Sut, 130.0), "MPa") * se.extra["ka"] * se.extra["kb"] * se.extra["ke"]
            asm.append("aluminium: no true endurance limit, Se' = 0.4 Sut capped at 130 MPa (5e8 cycles; assumed typical)")
        feat = d.get("feature", "none")
        r_mm = float(d.get("r_mm") or (0.02 * dd if feat == "keyseat" else 0.05 * dd))
        Kt = kt_shaft_feature(feat, "bending", r_mm / dd).value if feat != "none" else 1.0
        Kts = kt_shaft_feature(feat, "torsion", r_mm / dd).value if feat != "none" else 1.0
        Kf = fatigue_kf(Kt, Q(r_mm, "mm"), Q(Sut, "MPa"), "bending").value if feat != "none" else 1.0
        Kfs = fatigue_kf(Kts, Q(r_mm, "mm"), Q(Sut, "MPa"), "torsion").value if feat != "none" else 1.0
        lines.append(f"feature {feat}: Kt={Kt:.2f}/Kts={Kts:.2f} -> Kf={Kf:.2f}/Kfs={Kfs:.2f}; Se={Se.to('MPa').magnitude:.0f} MPa, Sut={Sut:.0f} MPa")
        mk = lambda x: Q(x * 1000, "N*mm")   # noqa: E731
        a = (Q(dd, "mm"), mk(Ma), mk(Mm), mk(Ta), mk(Tm), Se, Q(Sut, "MPa"), Kf, Kfs)
        g = add(shaft_safety_factor(*a, criterion="goodman"))
        ge = add(shaft_safety_factor(*a, criterion="gerber"))
        m["shaft_sf"], m["shaft_sf_gerber"] = g.value, ge.value
        m["shaft_sf_static"] = add(shaft_static_sf(Q(dd, "mm"), mk(Ma + Mm), mk(Ta + Tm), Q(Sy, "MPa"))).value
        nreq = float(d.get("n_required", 1.5))
        dmin = shaft_diameter(mk(Ma), mk(Mm), mk(Ta), mk(Tm), Se, Q(Sut, "MPa"), nreq, Kf, Kfs, "goodman")
        lines.append(f"for n={nreq:g} DE-Goodman needs d >= {dmin.value.magnitude:.2f} mm (Se uses the current d for kb: iterate)")
    elif kind == "gear":
        m_, z1, z2, b, T, rpm = (float(x) for x in _need(d, "module_mm", "z1", "z2", "face_width_mm", "torque_nm", "rpm"))
        z1, z2 = int(z1), int(z2)
        geo = add(gear_geometry(Q(m_, "mm"), z1, z2))
        dp = m_ * z1
        Wt = 2 * T * 1000 / dp
        V = math.pi * dp * rpm / 60000
        lines.append(f"Wt = {Wt:.1f} N, pitch-line speed {V:.2f} m/s, centre distance {geo.extra['center_distance'].magnitude:.2f} mm")
        Ko, Qv, Km = float(d.get("Ko", 1.25)), int(d.get("Qv", 6)), float(d.get("Km", 1.3))
        HB1, HB2 = float(d.get("HB1", d.get("HB", 200))), float(d.get("HB2", d.get("HB", 200)))
        if material is not None and material.process:
            raise ValueError(f"{material.name}: AGMA steel strength fits do not apply to printed/polymer gears")
        s1 = add(agma_bending_stress(Q(Wt, "N"), Q(b, "mm"), Q(m_, "mm"), z1, Q(V, "m/s"), Ko, Qv, 1.0, Km)).value.magnitude
        s2 = agma_bending_stress(Q(Wt, "N"), Q(b, "mm"), Q(m_, "mm"), z2, Q(V, "m/s"), Ko, Qv, 1.0, Km).value.magnitude
        a1, a2 = gear_allowable_stress(HB1), gear_allowable_stress(HB2)
        add(a1)
        m["gear_bending_sf"] = min(a1.value.magnitude / s1, a2.value.magnitude / s2)
        sc = add(agma_contact_stress(Q(Wt, "N"), Q(b, "mm"), Q(m_, "mm"), z1, z2, Q(V, "m/s"), 191.0, Ko, Qv, 1.0, Km)).value.magnitude
        Sc = min(a1.extra["Sc"].magnitude, a2.extra["Sc"].magnitude)
        m["gear_contact_sf"] = Sc / sc
        m["gear_contact_ratio"] = geo.extra["contact_ratio"]
        m["gear_undercut_ok"] = float(z1 >= math.ceil(geo.extra["n_min_undercut"]))
        lines.append(f"bending SF {m['gear_bending_sf']:.2f} (stress basis), contact SF_H {m['gear_contact_sf']:.2f} (stress basis; load margin = SF_H^2 = {m['gear_contact_sf'] ** 2:.2f})")
        lines.append(f"Lewis lower-bound bending (pinion) {lewis_bending_stress(Q(Wt, 'N'), Q(b, 'mm'), Q(m_, 'mm'), z1).value.magnitude:.1f} MPa")
    elif kind in ("beam", "column"):
        if material is None:
            raise ValueError("beam/column needs the spec material")
        sec = add(_section_from(d))
        E, Sy = Q(material.E_mpa, "MPa"), material.yield_mpa
        if kind == "beam":
            bk, W, L = d.get("kind", "ss_point_center"), *_need(d, "W_N", "L_mm")
            r = add(beam_case(bk, Q(W, "N"), Q(L, "mm"), E, sec.value, sec.extra["c"]))
            m["beam_deflection_mm"] = r.value.to("mm").magnitude
            m["beam_stress_mpa"] = r.extra["sigma_max"].to("MPa").magnitude
            m["beam_safety_factor"] = Sy / m["beam_stress_mpa"]
            asm.append("safety factor = yield / nominal bending stress (static, isotropic); printed polymers: use the FEA safety_factor_printed too")
        else:
            P, L = _need(d, "P_N", "L_mm")
            r = add(column_critical_load(E, sec.value, sec.extra["A"], Q(L, "mm"), Q(Sy, "MPa"), float(d.get("K", 1.0))))
            m["column_buckling_sf"] = r.value.to("N").magnitude / P
    elif kind == "pressfit":
        if material is None:
            raise ValueError("pressfit needs the spec material (hub)")
        fitc, Dh, L, Tn = d.get("fit"), *_need(d, "D_hub_mm", "L_mm", "T_required_nm")
        nom = float(d.get("nominal_mm") or 0) or float(d.get("shaft_d_mm"))
        if not fitc:
            raise ValueError("give fit (ISO 286 hole-basis code, e.g. H7/p6)")
        Es = float(d.get("shaft_E_mpa", 207000))
        r = add(press_fit_iso(nom, fitc, Q(Dh, "mm"), Q(material.E_mpa, "MPa"), material.nu, Q(Es, "MPa"), 0.29, Q(L, "mm"), float(d.get("mu", 0.12))))
        m["pressfit_torque_sf"] = r.value.to("N*m").magnitude / Tn
        m["pressfit_pressure_mpa"] = r.extra["p_max"].to("MPa").magnitude
        p = r.extra["p_max"].to("MPa").magnitude
        st = r.extra["hub_hoop_max"].to("MPa").magnitude
        vm = math.sqrt(st**2 + p**2 + st * p)   # sigma_r = -p
        m["pressfit_hub_sf"] = material.yield_mpa / vm
        lines.append(f"hub von Mises at bore (max interference) {vm:.1f} MPa vs yield {material.yield_mpa:g}")
    return CheckOut({k: float(v) for k, v in m.items()}, lines, asm, src)
