"""python lab/projects/humanoid/complex/check.py <hand|head_neck|waist> [--no-interf] [--poses]
Builds <name>/design.py, writes parts.json / materials.json / params.json / mech.json / tendon.json, and runs the harness checks:
detail_score, joints.joint_metrics (solid-count caps raised for these large assemblies), pairwise interference at the rest pose,
joint-limit sweeps + named poses through mechanism.eval_pose, mass and COM, print3d bed-fit/orientation. Results -> <name>/checks.json"""
import itertools, json, runpy, sys, time
from pathlib import Path
import numpy as np
from build123d import export_step, CenterOf
from oresme.tools import assembly as A, joints as JT, detail as DT, mechanism as MC
from oresme.calc.materials import get_material

HERE = Path(__file__).parent
name = sys.argv[1]
d = HERE / name
P = json.loads((d / "params.json").read_text()) if (d / "params.json").exists() else {}
t0 = time.time()
ns = runpy.run_path(str(d / "design.py"), init_globals={"P": P, "A": A})
shape = ns["result"]
kids = list(shape.children)
sol = list(shape.solids())
names = [k.label for k in kids]
assert len(kids) == len(sol), "multi-solid part: " + str([k.label for k in kids if len(list(k.solids())) != 1])
asm = ns["asm"]
pm = {it["label"]: (it["material"] or "PLA") if not (it["material"] or "").startswith("steel (") else "Steel-4140" for it in asm.items}
(d / "materials.json").write_text(json.dumps({"default": "PLA", "parts": pm}, indent=1))
(d / "params.json").write_text(json.dumps(ns.get("PARAMS", P), indent=1))
MECH = MC.validate_mech(ns["MECH"], names)
(d / "mech.json").write_text(json.dumps(MECH, indent=1))
rows, M, mcom = [], 0.0, np.zeros(3)
FIXED_G = ns.get("FIXED_MASS_G", {})        # purchased parts: datasheet mass instead of density x volume
for k in kids:
    rho = get_material(pm[k.label]).density_g_cm3
    v = float(k.volume); c = k.center(CenterOf.MASS)
    m = FIXED_G.get(k.label, v * rho * 1e-3)
    if k.label in FIXED_G:
        rho = m / v * 1e3
    bb_ = k.bounding_box()
    rows.append(dict(label=k.label, volume_mm3=v, density_g_cm3=rho, mass_g=m, com=[c.X, c.Y, c.Z], bbox_mm=[round(bb_.size.X, 1), round(bb_.size.Y, 1), round(bb_.size.Z, 1)]))
    M += m; mcom += m * np.array([c.X, c.Y, c.Z])
(d / "parts.json").write_text(json.dumps(rows, indent=1))
R = dict(name=name, parts=len(kids), valid=bool(shape.is_valid), mass_g=round(M, 1), com_mm=[round(x, 1) for x in (mcom / M)],
         bbox_mm=[round(x, 1) for x in (shape.bounding_box().size.X, shape.bounding_box().size.Y, shape.bounding_box().size.Z)], build_s=round(time.time() - t0, 1))
R["largest_parts_bbox"] = sorted([(r["label"], r["bbox_mm"], round(r["volume_mm3"] / 1000, 1)) for r in rows], key=lambda t: -max(t[1]))[:6]
R["printed_pla_solid_g"] = round(sum(r["mass_g"] for r in rows if pm[r["label"]] in ("PLA", "PETG")), 1)
# ---- detail score
try:
    from oresme.tools._cad_worker import hole_diameters  # noqa
except Exception:
    hole_diameters = None
try:
    import trimesh  # noqa
    pr = [DT.analyze_solid(s, n, None) for s, n in zip(sol, names)]
    sc = DT.score_parts(pr, len({round(get_material(v).density_g_cm3, 7) for v in pm.values()}))
    sc.pop("detail_breakdown", None)
    R["detail"] = {k: v for k, v in sc.items() if k.startswith("detail_")}
except Exception as e:
    R["detail"] = {"error": repr(e)[:200]}
# ---- joint metrics (raise solid-count caps)
JT.MAX_SOLIDS, JT.SWEEP_MAX_SOLIDS = 400, 400
t1 = time.time()
R["joint_metrics"] = JT.joint_metrics(shape, names, MECH, sweep=False)
R["joint_metrics_s"] = round(time.time() - t1, 1)
# ---- rest-pose interference + poses
links = {n: list(k.solids()) for n, k in zip(names, kids)}
bbs = {n: s[0].bounding_box() for n, s in links.items()}
def pairs_interference(T, tol=0.5, same_link_skip=True):
    moved = {l: [s.moved(MC._loc(T[MC.link_of(MECH, l)])) for s in ss] for l, ss in links.items()}
    ns_ = sorted(moved)
    mb = {l: moved[l][0].bounding_box() for l in ns_}
    bad = []
    for a, b in itertools.combinations(ns_, 2):
        if same_link_skip and MC.link_of(MECH, a) == MC.link_of(MECH, b):
            continue
        A_, B_ = mb[a], mb[b]
        if (A_.max.X < B_.min.X or B_.max.X < A_.min.X or A_.max.Y < B_.min.Y or B_.max.Y < A_.min.Y or A_.max.Z < B_.min.Z or B_.max.Z < A_.min.Z):
            continue
        try:
            r_ = moved[a][0].intersect(moved[b][0])
            v = 0.0 if r_ is None else float(sum(x.volume for x in r_.solids()))
        except Exception:
            v = float("nan")
        if v != v or v > tol:
            bad.append((a, b, round(v, 2)))
    return bad
if "--no-interf" not in sys.argv:
    t2 = time.time()
    T0 = MC.poses(MECH, {})
    R["rest_interference_pairs"] = pairs_interference(T0, same_link_skip=False)
    R["rest_interference_s"] = round(time.time() - t2, 1)
    POSES = ns.get("POSES", {})
    R["poses"] = {}
    for pn, q in POSES.items():
        T = MC.poses(MECH, q)
        bad = pairs_interference(T)
        R["poses"][pn] = dict(q=q, interference=bad)
    if "--sweep" in sys.argv:
        R["sweeps"] = {}
        for j in MECH["joints"]:
            if j["type"] != "revolute":
                continue
            lo, hi = j["range"]
            worst = []
            for v in (lo, hi):
                for f in (0.5, 1.0):
                    if v * f == 0:
                        continue
                    bad = pairs_interference(MC.poses(MECH, {j["name"]: v * f}))
                    worst += [(j["name"], v * f) + b for b in bad]
            R["sweeps"][j["name"]] = worst
# ---- print check: bed fit (largest oriented extent) per printed part
try:
    import trimesh
    from oresme.tools import print3d as P3
    bed = ns.get("BED", (220, 220, 250))
    over = []
    for k, n in zip(kids, names):
        if pm[n] not in ("PLA", "PETG", "TPU", "PA12"):
            continue
        bb = k.bounding_box(); ext = sorted([bb.size.X, bb.size.Y, bb.size.Z])
        if ext[2] > max(bed) or ext[1] > sorted(bed)[1] or ext[0] > min(bed[2], bed[0]):
            over.append((n, [round(x) for x in ext]))
    R["bed_oversize_parts"] = over
except Exception as e:
    R["bed_oversize_parts"] = repr(e)[:100]
R["extra"] = ns.get("OUT", {}) and {k: v for k, v in ns["OUT"].items() if k != "tendon"}
if ns.get("OUT", {}).get("tendon"):
    (d / "tendon.json").write_text(json.dumps(ns["OUT"]["tendon"], indent=1))
(d / "checks.json").write_text(json.dumps(R, indent=1, default=str))
print(json.dumps({k: v for k, v in R.items() if k not in ("extra",)}, indent=1, default=str)[:6000])
