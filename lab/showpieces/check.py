"""python lab/showpieces/check.py <name> [--no-interf] : build design.py, per-part volume/mass, pairwise interference, mechanism sweeps, parts.json."""
import json, runpy, sys, time, itertools
from pathlib import Path
from build123d import export_step, CenterOf
from oresme.tools import assembly as A
from oresme.calc.materials import get_material

name = sys.argv[1]
d = Path(__file__).parent / name
P = json.loads((d / "params.json").read_text()) if (d / "params.json").exists() else {}
t0 = time.time()
ns = runpy.run_path(str(d / "design.py"), init_globals={"P": P, "A": A})
shape = ns["result"]
kids = list(shape.children)
sol = list(shape.solids())
assert len(kids) == len(sol), f"children {len(kids)} != solids {len(sol)} (a part is multi-solid): " + str([k.label for k in kids if len(list(k.solids())) != 1])
if "asm" in ns:      # materials.json is generated from the per-part materials declared in design.py
    pm = {}
    for it in ns["asm"].items:
        m_ = it["material"]
        pm[it["label"]] = m_ if m_ and not m_.startswith("steel (") else "Steel-4140"
    (d / "materials.json").write_text(json.dumps({"default": "Steel-4140", "parts": pm}, indent=1))
    pj = {k: v for k, v in P.items()}
    (d / "params.json").write_text(json.dumps(pj, indent=1))
mats = json.loads((d / "materials.json").read_text())
rows, M = [], 0
for k in kids:
    rho = get_material(mats["parts"].get(k.label) or mats["default"]).density_g_cm3
    v = float(k.volume); c = k.center(CenterOf.MASS)
    rows.append(dict(label=k.label, volume_mm3=v, density_g_cm3=rho, com=[c.X, c.Y, c.Z]))
    M += v * rho * 1e-3
(d / "parts.json").write_text(json.dumps(rows, indent=1))
bb = shape.bounding_box()
print(f"{name}: parts={len(kids)} valid={shape.is_valid} vol={shape.volume:.0f} mm3 mass={M:.1f} g bbox={bb.size.X:.0f}x{bb.size.Y:.0f}x{bb.size.Z:.0f} build={time.time()-t0:.1f}s")
hw = {k.label for k in kids if any(w in k.label for w in ("bearing", "screw", "bolt", "nut", "washer"))}
miss = [k.label for k in kids if k.label not in mats["parts"] and k.label not in hw]
if miss: print("  no material for:", miss)
if "--no-interf" not in sys.argv:
    bad = []; tot = 0.0
    bbs = [s.bounding_box() for s in sol]
    for i, j in itertools.combinations(range(len(sol)), 2):
        a, b = bbs[i], bbs[j]
        if a.max.X < b.min.X or b.max.X < a.min.X or a.max.Y < b.min.Y or b.max.Y < a.min.Y or a.max.Z < b.min.Z or b.max.Z < a.min.Z:
            continue
        try:
            r_ = sol[i].intersect(sol[j])
            v = 0.0 if r_ is None else (float(r_.volume) if hasattr(r_, 'volume') else float(sum(x.volume for x in r_)))
        except Exception:
            v = float("nan")
        if v != v or v > 0.5:
            bad.append((kids[i].label, kids[j].label, round(v, 2))); tot += v if v == v else 0
    print(f"  interference total={tot:.2f} mm3 over {len(bad)} pairs", bad[:25])
MECH = ns.get("MECH")
def vol_of(a, b):
    r = a.intersect(b)
    return 0.0 if r is None else (float(r.volume) if hasattr(r, "volume") else float(sum(x.volume for x in r)))
if MECH and "--no-mech" not in sys.argv:
    import numpy as np
    from oresme.tools import mechanism as mc
    from build123d import Location
    mj0 = mc.validate_mech(MECH, [k.label for k in kids])
    (d / "mech.json").write_text(json.dumps(mj0, indent=1))
    solids = {k.label: k for k in kids}
    for case in ns.get("CASES", []):
        mj = mc.validate_mech(ns[case["mech"]], [k.label for k in kids]) if case.get("mech") else mj0
        jn = case["joint"]; lo, hi = case["range"]; n = case.get("steps", 8)
        vals = [lo + (hi - lo) * i / n for i in range(n + 1)]
        mjc = {**mj, "drive": {**mj["drive"], "joint": jn}}
        qs = mc.track(mjc, vals, step=2.0)
        worst, wp, nok = 0.0, None, 0
        pivots = {}
        for v, q in zip(vals, qs):
            if q is None:
                continue
            nok += 1
            T = mc.poses(mj, q)
            moved = {l: s.moved(mc._loc(T[mc.link_of(mj, l)])) for l, s in solids.items()}
            bbm = {l: s.bounding_box() for l, s in moved.items()}
            names = sorted(moved)
            for i1, a in enumerate(names):
                for b in names[i1 + 1:]:
                    if mc.link_of(mj, a) == mc.link_of(mj, b):
                        continue
                    A_, B_ = bbm[a], bbm[b]
                    if (A_.max.X < B_.min.X or B_.max.X < A_.min.X or A_.max.Y < B_.min.Y or B_.max.Y < A_.min.Y or A_.max.Z < B_.min.Z or B_.max.Z < A_.min.Z):
                        continue
                    try:
                        vv = vol_of(moved[a], moved[b])
                    except Exception:
                        vv = float("nan")
                    if vv == vv and vv > worst:
                        worst, wp = vv, (a, b, round(v, 1))
        print(f"  motion {case.get('mech','MECH')}:{jn} [{lo},{hi}] poses solved {nok}/{n+1}; max pair interference {worst:.2f} mm3 {wp or ''}")
