"""(5) Thermal: conduction/convection FEA vs closed form, default natural-convection h vs Churchill-Chu + radiation, regulator theta_JA vs datasheet."""
from _common import row
import math
import tempfile
from pathlib import Path
from oresme.tools.cad import run_cad_script
from oresme.tools.fea import Region
from oresme.tools.modal_thermal import run_thermal
from oresme.calc.core import Q, fin_heat_dissipation, temperature_rise
from oresme.tools.parts import REGS, CONVERTERS


def _m(res):
    return {m.metric: m.value for m in res.measurements}


def churchill_chu_h(L=0.1, dT=30.0, Tamb=25.0, eps=0.9):
    """Vertical plate, air at film temperature (properties at ~40 C: nu 1.70e-5, alpha 2.40e-5, k 0.0265, Pr 0.71): Churchill-Chu (Incropera Eq.9.27) + linearised radiation."""
    Tf = Tamb + dT / 2 + 273.15
    Ra = 9.81 * (1 / Tf) * dT * L**3 / (1.70e-5 * 2.40e-5)
    Pr = 0.71
    Nu = (0.825 + 0.387 * Ra ** (1 / 6) / (1 + (0.492 / Pr) ** (9 / 16)) ** (8 / 27)) ** 2
    hc = Nu * 0.0265 / L
    Ts = Tamb + dT + 273.15; Ta = Tamb + 273.15
    hr = eps * 5.670e-8 * (Ts**2 + Ta**2) * (Ts + Ta)
    return hc, hr


def rows():
    o = []
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        step = run_cad_script("from build123d import *\nresult = Pos(50,0,0)*Box(100,10,10)\n", d / "a").step_path
        k = 167.0
        r = run_thermal(step, k, [(Region("x", "min"), 25.0)], [(Region("x", "max"), 10.0)], [], 5.0)
        o.append(row("thermal", "FEA bar conduction Rth = L/(kA) (Al6061 100x10x10, 10 W)", _m(r)["thermal_resistance_k_per_w"], 0.1 / (k * 1e-4), "Fourier closed form (hand)", "K/W", 0.02, "low"))
        # lumped convection: small Biot block 20x20x10 volumetric heat 2 W, h=10 on all faces
        step2 = run_cad_script("from build123d import *\nresult = Box(20,20,10)\n", d / "b").step_path
        A = 2 * (20 * 20 + 2 * 20 * 10) * 1e-6
        r = run_thermal(step2, k, [], [(None, 2.0)], [(None, 10.0, 25.0)], 5.0)
        o.append(row("thermal", "FEA block with convection: Tmax-Tamb = Q/(hA) (Bi<<1)", _m(r)["max_temp_c"] - 25, 2.0 / (10 * A), "lumped closed form (hand)", "K", 0.03, "low"))
    # fin (long fin limit): Q = sqrt(h P k A) theta
    h, kk, w, t, Lf, th = 20.0, 200.0, 0.02, 0.002, 0.5, 50.0
    Pm, Ac = 2 * (w + t), w * t
    q = fin_heat_dissipation(Q(kk, "W/m/K"), Q(h, "W/m**2/K"), Q(Pm, "m"), Q(Ac, "m**2"), Q(Lf, "m"), Q(75, "degC"), Q(25, "degC")).value.to("W").magnitude
    o.append(row("thermal", "long straight fin Q = sqrt(hPkA) theta", q, math.sqrt(h * Pm * kk * Ac) * th, "Incropera Eq.3.80 (hand)", "W", 0.01, "low"))
    hc, hr = churchill_chu_h()
    _, hr_al = churchill_chu_h(eps=0.1)
    for item, ref, src in [("default natural-convection h=10 (defaults.json range 5-15) vs Churchill-Chu + radiation, painted/plastic eps 0.9, 10 cm plate, dT 30 K", hc + hr,
                            "Incropera Eq.9.27 + linearised radiation (hand-evaluated in cal_thermal.py), air props at 40 C; gases 2-25 W/m2K (Incropera Table 1.1)"),
                           ("same default vs BARE/shiny metal (eps 0.1): radiation nearly absent", hc + hr_al,
                            "same correlation; the DB cannot distinguish surface finish, so bare aluminium parts run hotter than predicted")]:
        o.append(row("thermal", item, 10.0, ref, src, "W/m2K", 0.30, "high", f"h_conv={hc:.2f} W/m2K; real enclosures, shading, orientation vary +-50%"))
    # regulator theta_JA vs datasheet
    st = "ST L78xx datasheet mirror https://html.alldatasheet.com/html-pdf/555057/STMICROELECTRONICS/L7805/13630/7/L7805.html"
    o.append(row("thermal", "L7805 TO-220 theta_JA", REGS["L7805"]["theta"], 50.0, st, "K/W", 0.05, "low"))
    o.append(row("thermal", "AMS1117 SOT-223 theta_JA", REGS["AMS1117-3.3"]["theta"], 90.0, "AMS1117 datasheet (spec 90; 45 with good copper; 60-150 in other listings) https://html.alldatasheet.net/html-pdf/205691/ADMOS/AMS1117-3.3/794/5/AMS1117-3.3.html", "K/W", 0.05, "low",
                 "strongly layout dependent: DB value is a mid-conservative single number"))
    for name in ("LM317", "MIC5219-3.3", "LP2985-3.3"):
        o.append(dict(area="thermal", item=f"{name} theta_JA = {REGS[name]['theta']} K/W", tool=float(REGS[name]["theta"]), ref=float("nan"), unit="K/W", err_pct=float("nan"), verdict="UNVERIFIED",
                      source="no datasheet value verified (TI LM317 TO-220 lists a much lower RthJA than 50 in some revisions; not confirmed)", note=""))
    o.append(row("thermal", "Tj = Ta + P theta: 7805, 12->5 V @0.5 A, 25 C, no heatsink", 25 + temperature_rise(Q(3.5, "W"), Q(50, "K/W")).value.to("delta_degC").magnitude, 25 + 3.5 * 50, "hand; exceeds Tjmax 125 C => needs heatsink", "C", 0.01, "low"))
    return o


if __name__ == "__main__":
    for x in rows():
        print(f"{x['verdict']:12s} {x['item'][:70]:70s} tool={x['tool']:.5g} ref={x['ref']:.5g} err={x['err_pct']:+.1f}%")
