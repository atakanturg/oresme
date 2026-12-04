"""Solve the grasp pose set (open, power grip around a 60 mm cylinder, pinch) with least squares on the rigid kinematics of mech.json,
then write poses.json (read back by design_b.py).  python lab/projects/humanoid/complex/hand/poses.py"""
import json, math, runpy, sys
from pathlib import Path
import numpy as np
from scipy.optimize import least_squares
from oresme.tools import assembly as A, mechanism as MC

d = Path(__file__).parent
ns = runpy.run_path(str(d / "design.py"), init_globals={"P": {}, "A": A})
names = [k.label for k in ns["result"].children]
M = MC.validate_mech(ns["MECH"], names)
FD, TH, FING, bh = ns["FD"], ns["TH"], ns["FING"], ns["bh"]
Jn = [j["name"] for j in M["joints"]]
rng = {j["name"]: j["range"] for j in M["joints"]}
RC = 30.0   # 60 mm cylinder


def seg_pt(res, j, ylocal, zlocal, nxt_axis):
    x = np.asarray(nxt_axis, float); z = np.asarray(res["frames"][j]["dir"], float)
    x = x / np.linalg.norm(x); z = z / np.linalg.norm(z)
    y = np.cross(z, x)
    return np.asarray(res["pts"][j], float) + y * ylocal + z * zlocal


def chain_pts(k, res, w, L, tip_pad=True):
    """palmar surface points per segment (neutral world coords) and the link each rides on"""
    out = []
    n = len(L)
    for j in range(n):
        nxt = res["frames"][j + 1]["axis"] if j < n - 1 else res["frames"][j]["axis"]
        wj = (w[j] + w[j + 1]) / 2
        b = bh(wj)
        last = j == n - 1
        zs = [0.3 * L[j], 0.62 * L[j]] if not last else [0.4 * L[j], 0.72 * L[j], L[j] - 6.0]
        for z in zs:
            yl = -(b + (2.0 if (last and z > 0.5 * L[j]) else 0.0))
            out.append((j, seg_pt(res, j, yl, z, nxt)))
    return out


def links_for(prefix, n):
    return [f"{prefix}_{nm}_phalanx" for nm in ("proximal", "middle", "distal")]


def fk_pt(q, link, p0):
    T = MC.poses(M, q)[MC.link_of(M, link)]
    return T[:3, :3] @ p0 + T[:3, 3]


FN = ["index", "middle", "ring", "pinky"]
TN = ns["TN"]; TJ = ns["TJ"]
fpts = {k: chain_pts(k, FD[k], FING[k]["w"], FING[k]["L"]) for k in FN}
tpts = chain_pts("thumb", TH, ns["TW"], ns["TL"])
flink = {k: links_for(k, 3) for k in FN}


def qvec(x, tag):
    q = {}
    for i, k in enumerate(FN):
        for j, jn in enumerate(("mcp", "pip", "dip")):
            q[f"{k}_{jn}"] = float(x[3 * i + j])
    for j, jn in enumerate(TJ):
        q[f"thumb_{jn}"] = float(x[12 + j])
    return q


def grip_res(x):
    yc, zc = x[16], x[17]
    q = qvec(x, "g")
    r = []
    for k in FN:
        for j, p0 in fpts[k]:
            p = fk_pt(q, flink[k][j], p0)
            dd = math.hypot(p[1] - yc, p[2] - zc) - RC
            r.append(dd if dd > 0 else 4.0 * dd)
    # palm must not penetrate the cylinder: palmar surface samples (dish bottom ~ y=-11) must stay outside
    for z in (22, 40, 60, 80):
        for xx in (-30, 0, 30):
            d_ = math.hypot(-10.0 - yc, z - zc) - RC
            r.append(min(0.0, d_ - 0.5) * 3.0)
    # keep poses natural: PIP >= MCP*0.9
    for i, k in enumerate(FN):
        r.append(max(0.0, x[3 * i] * 0.9 - x[3 * i + 1]) * 0.1)
    return r


lo = [rng[f"{k}_{jn}"][0] for k in FN for jn in ("mcp", "pip", "dip")] + [0, 0, 0, 0] + [-120, 20]
hi = [rng[f"{k}_{jn}"][1] for k in FN for jn in ("mcp", "pip", "dip")] + [1e-6] * 4 + [-20, 140]
best = None
for yc0 in (-40.0, -50.0):
    x0 = [45, 60, 35] * 4 + [0, 0, 0, 0] + [yc0, 60]
    r = least_squares(grip_res, x0, bounds=(lo, hi), xtol=1e-6)
    if best is None or r.cost < best.cost:
        best = r
x = best.x

import itertools
kids = list(ns["result"].children)
links = {n: list(k.solids()) for n, k in zip(names, kids)}


def occ_bad(q, only=None, tol=0.5):
    T = MC.poses(M, q)
    moved = {l: [s.moved(MC._loc(T[MC.link_of(M, l)])) for s in ss] for l, ss in links.items() if not l.startswith("forearm")}
    bb = {l: moved[l][0].bounding_box() for l in moved}
    out = []
    for a, b in itertools.combinations(sorted(moved), 2):
        if MC.link_of(M, a) == MC.link_of(M, b) or (only and not (only(a) or only(b))):
            continue
        A_, B_ = bb[a], bb[b]
        if A_.max.X < B_.min.X or B_.max.X < A_.min.X or A_.max.Y < B_.min.Y or B_.max.Y < A_.min.Y or A_.max.Z < B_.min.Z or B_.max.Z < A_.min.Z:
            continue
        r = moved[a][0].intersect(moved[b][0])
        v = 0.0 if r is None else float(sum(x.volume for x in r.solids()))
        if v > tol:
            out.append((a, b, round(v, 1)))
    return out


import itertools as _it
def thumb_search(base, ycz, rest_ok):
    yc, zc = ycz
    pt = [p for p in tpts if p[0] == 3][-1][1]
    cands = []
    for c, m_, p_, d_ in _it.product((0, 15, 30, 45, 60), (0, 15, 30, 45), (0, 20, 40, 60, 80), (0, 20, 40, 58)):
        q = dict(base); q.update({"thumb_cmc": c, "thumb_mcp": m_, "thumb_pip": p_, "thumb_dip": d_})
        p = fk_pt(q, TN[3], pt)
        cands.append((abs(math.hypot(p[1] - yc, p[2] - zc) - RC - 1.0), q))
    cands.sort(key=lambda t: t[0])
    for score, q in cands[:60]:
        bad = [b for b in occ_bad(q, only=lambda n: n.startswith("thumb")) if b[:2] not in rest_ok]
        if not bad:
            return q, score
    return cands[0][1], cands[0][0]


REST = {tuple(b[:2]) for b in occ_bad({})}
print("rest overlaps (ignored):", REST)

gq, gscore = thumb_search({k: round(v, 1) for k, v in qvec(x, 'g').items() if not k.startswith('thumb')}, (float(x[16]), float(x[17])), REST)
print('thumb grip pad-to-cylinder gap', round(gscore, 2))
grip = {k: round(float(v), 1) for k, v in gq.items()}
print("grip cost", round(best.cost, 2), "cyl centre (y,z)", x[16:])
# pinch: thumb pad <-> index pad; others relaxed (curl 25/35/20)
def pinch_res(x):
    q = {}
    for j, jn in enumerate(("mcp", "pip", "dip")):
        q[f"index_{jn}"] = float(x[j])
    for j, jn in enumerate(TJ):
        q[f"thumb_{jn}"] = float(x[3 + j])
    pi_ = [p for p in fpts["index"] if p[0] == 2][-1]
    pt_ = [p for p in tpts if p[0] == 3][-1]
    a = fk_pt(q, flink["index"][2], pi_[1]); b = fk_pt(q, TN[3], pt_[1])
    r = list(a - b)
    r.append(max(0.0, 20 - x[1]) * 0.05)
    return r
lo2 = [0, 0, 0] + [rng[f"thumb_{jn}"][0] for jn in TJ]; hi2 = [90, 100, 80] + [rng[f"thumb_{jn}"][1] for jn in TJ]
bp = None
for x0 in ([40, 40, 25, 50, 30, 30, 30], [30, 50, 20, 55, 15, 20, 20], [55, 35, 30, 45, 40, 40, 30]):
    r = least_squares(pinch_res, x0, bounds=(lo2, hi2))
    if bp is None or r.cost < bp.cost:
        bp = r
x2 = bp.x
pinch = {f"index_{jn}": round(float(x2[j]), 1) for j, jn in enumerate(("mcp", "pip", "dip"))}
pinch.update({f"thumb_{jn}": round(float(x2[3 + j]), 1) for j, jn in enumerate(TJ)})
for k, (a, b, c) in {"middle": (30, 40, 25), "ring": (35, 45, 28), "pinky": (40, 50, 30)}.items():
    pinch.update({f"{k}_mcp": a, f"{k}_pip": b, f"{k}_dip": c})
for _ in range(20):
    bad = [b for b in occ_bad(pinch, only=lambda n: "thumb" in n or n.startswith("index")) if b[:2] not in REST]
    if not bad:
        break
    pinch["thumb_dip"] = round(max(0.0, pinch["thumb_dip"] - 2.0), 1); pinch["index_dip"] = round(max(0.0, pinch["index_dip"] - 1.5), 1)
    pinch["thumb_cmc"] = round(max(0.0, pinch["thumb_cmc"] - 1.5), 1); pinch["index_pip"] = round(max(0.0, pinch["index_pip"] - 1.0), 1)
print("pinch residual", round(bp.cost, 4), pinch)
# hook / fist-ish "relaxed" pose for the animation
relaxed = {f"{k}_{jn}": v for k in FN for jn, v in zip(("mcp", "pip", "dip"), (18, 22, 12))}
relaxed.update({"thumb_cmc": 20, "thumb_mcp": 10, "thumb_pip": 10, "thumb_dip": 8})
POSES = {"open": {}, "power_grip_60mm": grip, "pinch_thumb_index": pinch, "relaxed": relaxed,
         "wrist_flex_30": {"wrist_flex": 30}, "wrist_dev_20": {"wrist_dev": 20}}
POSES["power_grip_60mm"].update({"wrist_flex": 0.0})
(d / "poses.json").write_text(json.dumps(POSES, indent=1))
json.dump({"cylinder_axis": "X", "radius_mm": RC, "centre_yz": [float(x[16]), float(x[17])], "grip_fit_cost": float(best.cost),
           "pinch_fit_cost": float(bp.cost)}, open(d / "poses_fit.json", "w"), indent=1)
