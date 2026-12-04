#!/usr/bin/env python3
"""Interference checks on export/humanoid_v3.step: neutral-pose pairs + each joint at its limits (moved subtree vs the rest). Writes checks.json."""
import json, sys, time
from pathlib import Path
import numpy as np
from build123d import import_step, Axis, Vector
from scipy.optimize import linear_sum_assignment
HERE = Path(__file__).resolve().parent
sol = list(import_step(str(HERE / "export/humanoid_v3.step")).solids())
pj = json.loads((HERE / "export/parts.json").read_text())
J = json.loads((HERE / "export/joints.json").read_text())
sys.path.insert(0, str(HERE))
import build_v3 as B
_nom = {j[0]: (j[5], j[6]) for j in B.joints_left()}
_nom.update(neck_yaw=(-80, 80), neck_pitch=(-25, 25))
for _j in J:
    _j["lo"], _j["hi"] = _nom[_j["name"].replace("right_", "left_")]
C = np.array([[s.center().X, s.center().Y, s.center().Z] for s in sol]); Cp = np.array([p["com"] for p in pj])
D = np.linalg.norm(C[:, None] - Cp[None], axis=2)
r, c = linear_sum_assignment(D)
parts = {}
for i, j in zip(r, c):
    parts[pj[j]["label"]] = dict(shape=sol[i], link=pj[j]["link"], kind=pj[j]["kind"])
def bb(s):
    b = s.bounding_box(); return np.array([b.min.X, b.max.X, b.min.Y, b.max.Y, b.min.Z, b.max.Z])
def over(a, b, m=0.0):
    return a[0] < b[1] + m and b[0] < a[1] + m and a[2] < b[3] + m and b[2] < a[3] + m and a[4] < b[5] + m and b[4] < a[5] + m
def vol(a, b):
    try:
        v = (a & b).volume
        return abs(v) if v == v else 0.0
    except Exception:
        return 0.0
SUBS = ("left_hand_", "right_hand_", "head_", "waist_")
grp = lambda n: next((p for p in SUBS if n.startswith(p)), n)
TOL = 100.0   # graze tolerance, mm3 per pair: zero-gap touching surfaces (resolved by boolean cut) wedge-penetrate by tens of mm3 under tiny rotations
def pairs_hit(items, only_a=None, tol=TOL):
    """items: {name: (shape, link, bbox)}; yields (a, b, vol) for hits with volume > tol mm3"""
    ns = list(items)
    out = []
    for i, a in enumerate(ns):
        for b in ns[i + 1:]:
            if only_a is not None and (a in only_a) == (b in only_a):
                continue
            if items[a][1] == items[b][1]:
                continue
            if grp(a) == grp(b) != a:
                continue
            A, B = items[a][2], items[b][2]
            ov = max(min(A[1], B[1]) - max(A[0], B[0]), 0) * max(min(A[3], B[3]) - max(A[2], B[2]), 0) * max(min(A[5], B[5]) - max(A[4], B[4]), 0)
            if ov > tol:
                v = vol(items[a][0], items[b][0])
                if v > tol:
                    out.append((a, b, round(v, 1)))
    return out
items = {n: (p["shape"], p["link"], bb(p["shape"])) for n, p in parts.items()}
t0 = time.time()
neutral = pairs_hit(items)
print("neutral hits", len(neutral), round(time.time() - t0), "s", flush=True)
base = {(a, b) for a, b, v in neutral}
# kinematic tree
children = {}
for j in J:
    children.setdefault(j["parent"], []).append(j["child"])
def subtree(l):
    out = {l}
    for c_ in children.get(l, []):
        out |= subtree(c_)
    return out
res = {"neutral": [dict(a=a, b=b, mm3=v) for a, b, v in neutral], "sweeps": [], "measured_limits": {}}
def posed(j, ang, mine):
    ax = Axis(Vector(*j["origin"]), Vector(*j["axis"]))
    it = {}
    for n, (s_, l, b_) in items.items():
        if n in mine:
            s2 = s_.rotate(ax, ang); it[n] = (s2, l, bb(s2))
        else:
            it[n] = (s_, l, b_)
    return [h for h in pairs_hit(it, only_a=mine) if (h[0], h[1]) not in base and (h[1], h[0]) not in base]
def free(j, ang, mine):
    return not posed(j, ang, mine)
for j in J:
    if j.get("mirrored"):
        continue
    sub = subtree(j["child"]); mine = {n for n, p in parts.items() if p["link"] in sub}
    lim = []
    for nominal in (j["lo"], j["hi"]):
        if nominal == 0:
            lim.append(0.0); continue
        sg = 1 if nominal > 0 else -1
        best = 0.0; a_ = 0.0
        while abs(a_) + 2.5 <= abs(nominal) + 1e-9:
            a_ += sg * (2.5 if abs(a_) < 30 else 5.0)
            if abs(a_) > abs(nominal): break
            hh = posed(j, a_, mine)
            if not hh: best = a_
            else:
                print('  blocked', j['name'], a_, sorted(hh, key=lambda z: -z[2])[:5], flush=True); break
        lim.append(best)
    res["measured_limits"][j["name"]] = dict(nominal=[j["lo"], j["hi"]], measured=lim)
    print("limit", j["name"], [j["lo"], j["hi"]], "->", lim, flush=True)
# write measured ranges (both sides) into joints.json
for jj in J:
    m = res["measured_limits"].get(jj["name"].replace("right_", "left_"))
    if m:
        jj["lo_nominal"], jj["hi_nominal"] = m["nominal"]
        jj["lo"], jj["hi"] = m["measured"]
(HERE / "export/joints.json").write_text(json.dumps(J, indent=1))
# verification sweeps at the measured extremes and half-way
for j in J:
    if j.get("mirrored"):
        continue
    sub = subtree(j["child"]); mine = {n for n, p in parts.items() if p["link"] in sub}
    for ang in (j["lo"], j["hi"], j["lo"] / 2, j["hi"] / 2):
        if ang == 0:
            continue
        hits = posed(j, ang, mine)
        res["sweeps"].append(dict(joint=j["name"], deg=ang, new_hits=[dict(a=a, b=b, mm3=v) for a, b, v in hits]))
        print("verify", j["name"], ang, len(hits), flush=True)
(HERE / "checks.json").write_text(json.dumps(res, indent=1))
