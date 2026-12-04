#!/usr/bin/env python3
"""Connectivity gate on export/humanoid_v3.step: (1) every joint's two links must have a mating pair of parts with gap in [0.15, 0.6] mm
(pin/bore or concentric housing clearance); (2) fixed attachments (pelvis-torso) within 0.6 mm; (3) no floating parts: inside each link all
parts form one cluster at <= 0.6 mm (subassembly internals hand/head/waist are exempt but each subassembly must touch its link);
(4) one connected component through the joint graph. Writes connectivity.json."""
import json, sys, time
from pathlib import Path
import numpy as np
from build123d import import_step
from scipy.optimize import linear_sum_assignment
HERE = Path(__file__).resolve().parent
LO, HI = 0.15, 0.6
sys.path.insert(0, str(HERE))
import step_parts
def load():
    return step_parts.load()
def bb(s):
    b = s.bounding_box(); return np.array([b.min.X, b.max.X, b.min.Y, b.max.Y, b.min.Z, b.max.Z])
def near(a, b, m):
    return a[0] < b[1] + m and b[0] < a[1] + m and a[2] < b[3] + m and b[2] < a[3] + m and a[4] < b[5] + m and b[4] < a[5] + m
def dist(a, b):
    try:
        return float(a.distance_to(b))
    except Exception:
        return 1e9
SUBS = ("left_hand_", "right_hand_", "head_", "waist_")
grp = lambda n: next((p for p in SUBS if n.startswith(p)), None)
def run():
    parts = load()
    J = json.loads((HERE / "export/joints.json").read_text())
    B = {n: bb(p["shape"]) for n, p in parts.items()}
    links = {}
    for n, p in parts.items():
        links.setdefault(p["link"], []).append(n)
    edges = [(j["parent"], j["child"], j["name"]) for j in J] + [("pelvis", "torso", "waist_fixed")]
    res = {"joints": [], "floating": [], "pass": True}
    adj = {}
    for pa, ch, nm in edges:
        best = (1e9, None, None)
        for a in links.get(pa, []):
            for b in links.get(ch, []):
                if near(B[a], B[b], HI + 0.5):
                    d = dist(parts[a]["shape"], parts[b]["shape"])
                    if d < best[0]:
                        best = (d, a, b)
        d = best[0]
        fixed = nm == "waist_fixed"
        ok = (d <= HI) if fixed else (LO <= d <= HI)
        res["joints"].append(dict(joint=nm, parent=pa, child=ch, min_gap_mm=round(d, 3) if d < 1e8 else None, pair=[best[1], best[2]], ok=bool(ok)))
        print("joint", nm, round(d, 3) if d < 1e8 else None, best[1], best[2], "OK" if ok else "FAIL", flush=True)
        res["pass"] &= bool(ok)
        if d <= HI:
            adj.setdefault(pa, set()).add(ch); adj.setdefault(ch, set()).add(pa)
    # one component
    seen, stack = set(), ["pelvis"]
    while stack:
        x = stack.pop()
        if x in seen: continue
        seen.add(x); stack.extend(adj.get(x, []))
    res["components_unreached"] = sorted(set(links) - seen)
    res["pass"] &= not res["components_unreached"]
    # floating parts inside each link
    for l, names in links.items():
        main = [n for n in names if not grp(n)]
        if not main:
            continue
        cl = {main[0]}; todo = list(main[1:]); changed = True
        while changed:
            changed = False
            for n in list(todo):
                if any(near(B[n], B[m], HI + 0.5) and dist(parts[n]["shape"], parts[m]["shape"]) <= HI for m in cl):
                    cl.add(n); todo.remove(n); changed = True
        for n in todo:
            res["floating"].append(dict(link=l, part=n))
        for g in {grp(n) for n in names if grp(n)}:
            gm = [n for n in names if grp(n) == g]
            if not any(near(B[n], B[m], HI + 0.5) and dist(parts[n]["shape"], parts[m]["shape"]) <= HI for n in gm for m in cl if m in cl):
                res["floating"].append(dict(link=l, part=g + "*(subassembly)"))
    res["pass"] &= not res["floating"]
    (HERE / "connectivity.json").write_text(json.dumps(res, indent=1))
    print("CONNECTIVITY", "PASS" if res["pass"] else "FAIL", "unreached", res["components_unreached"], "floating", len(res["floating"]))
    return res
if __name__ == "__main__":
    run()
