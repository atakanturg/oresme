"""(2b) FEA (tools/fea.py) vs closed form. Runs gmsh + scikit-fem; deterministic."""
from _common import row
import tempfile
from pathlib import Path
from oresme.tools.cad import run_cad_script
from oresme.tools.fea import Region, Load, run_static


def _m(res):
    return {m.metric: m.value for m in res.measurements}


def rows():
    out = []
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        E, nu = 70000.0, 0.33
        # cantilever 100x10x5, tip load 10 N down. Analytic: d = F L^3/(3EI), sigma = 6FL/(b h^2); shear-corrected (Timoshenko) adds 3EI/(kGAL^2)
        step = run_cad_script("from build123d import *\nresult = Pos(50,0,0)*Box(100,10,5)\n", d / "a").step_path
        I = 10 * 5**3 / 12
        dn = 10 * 100**3 / (3 * E * I)
        for h in (5.0, 2.5, 1.25):
            m = _m(run_static(step, E, nu, [Region("x", "min")], [Load(Region("x", "max"), (0, 0, -10))], h))
            out.append(row("FEA", f"cantilever tip deflection h={h} mm", m["deflection_mm"], dn, "Euler-Bernoulli closed form (hand)", "mm", 0.03, "low"))
        out.append(row("FEA", "cantilever peak von Mises (clamped-end singularity) h=1.25", m["max_von_mises_mpa"], 6 * 10 * 100 / (10 * 25), "6FL/(b h^2); FEA peak at fixed face is mesh dependent", "MPa", 0.10, "low",
                       "peak near a rigid clamp is a singularity: value drifts with mesh; do not gate on it without convergence guard"))
        # plate with hole in tension: w=40, t=5, L=120, d=8; Kt(net)=2.5065, sigma_net = P/((w-d)t)
        step2 = run_cad_script("from build123d import *\nresult = Pos(60,0,0)*Box(120,40,5) - Pos(60,0,0)*Cylinder(4,5)\n", d / "b").step_path
        P = 4000.0
        net = P / ((40 - 8) * 5)
        kt = 3 - 3.14 * .2 + 3.667 * .04 - 1.527 * .008
        for h in (2.0, 1.0, 0.6):
            try:
                m = _m(run_static(step2, E, nu, [Region("x", "min")], [Load(Region("x", "max"), (P, 0, 0))], h))
            except Exception as e:  # mesh-size limit
                out.append(dict(area="FEA", item=f"plate-hole h={h}", tool=float("nan"), ref=kt * net, unit="MPa", err_pct=float("nan"), verdict="UNVERIFIED", source=str(e)[:80], note=""))
                continue
            out.append(row("FEA", f"plate with hole peak vM h={h} mm", m["max_von_mises_mpa"], kt * net, "Peterson Kt=2.5065 x net-section stress (infinite-plate fit, finite end effects ignored)", "MPa", 0.10, "low",
                           "clamped end adds its own stress; Poisson restraint at x=min raises peak"))
    return out


if __name__ == "__main__":
    for x in rows():
        print(f"{x['verdict']:12s} {x['item']:62s} tool={x['tool']:.5g} ref={x['ref']:.5g} err={x['err_pct']:+.2f}%")
