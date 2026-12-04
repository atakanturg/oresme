"""Rebuild the planetary gearbox from MATES and compare with the hand-placed design.py.
    PYTHONPATH=src .venv/bin/python lab/showpieces/planetary_gearbox/from_mates.py

1. design.py is executed unchanged -> `hand` (every part placed by explicit coordinates).
2. The same solids go into a new Assembly; mates are DETECTED from the hand-placed geometry (coaxial hole/shaft pairs, touching faces).
3. The detected mates + a few explicit axial mates are kept, every part except the housing flange is thrown to a random pose
   (Assembly.unplace) and the solver puts the parts back from the mates alone.
4. Placements are compared with the hand-placed model (volume IoU per part, centre of mass, cylinder-axis deviation).
Spin freedoms (a bearing, shaft or gear can rotate about its own axis) are real degrees of freedom of the mechanism: those parts
are compared on position and axis, not on tooth phase."""
import json, os, runpy, sys, time
from pathlib import Path
import numpy as np
from oresme.tools import assembly as A

HERE = Path(__file__).parent


def build_hand():
    P = json.loads((HERE / "params.json").read_text())
    return runpy.run_path(str(HERE / "design.py"), init_globals={"P": P, "A": A})["asm"]


def mated_assembly(hand, seed=3):
    m = A.Assembly("planetary_from_mates")
    for it in hand.items:
        m.add(it["label"], it["shape"], it["qty"], it["material"], it["standard"])
    m.ground("input_flange")
    cands = m.detect_mates()
    m.accept_mates(cands)
    n_detected = len(m.mates)
    pl, cy = m.plane, m.cyl
    rep0 = m.solve()
    # axial locations that no pair of touching faces defines: stated as mates, still no coordinates
    m.flush(pl("input_shaft", "-z"), pl("input_flange", "-z"), offset=20.0)                    # shaft end 20 mm behind the flange back face
    m.flush(pl("carrier_bearing_608", "-z"), pl("carrier_rear", "-z"))
    for i in (1, 2, 3):
        m.flush(pl(f"planet_pin_{i}", "-z"), pl("carrier_rear", "-z"), offset=-2.0)
        m.flush(pl(f"planet_{i}_bearing_a", "-z"), pl(f"planet_{i}", "-z"))
        m.flush(pl(f"planet_{i}_bearing_b", "+z"), pl(f"planet_{i}", "+z"))
        m.flush(pl(f"planet_{i}", "-z"), pl("sun_gear", "-z"))                                  # gears share one tooth plane
    # a real gear mesh (module 1.5, 18/18 external; 18/54 internal) between sun/planet_1 and planet_1/ring, redundant with the pin positions
    m.gear(cy("planet_1", r=8, hole=True), cy("sun_gear", r=4, hole=True), 1.5, 18, 18, direction=(1, 0, 0))   # also fixes the carrier clocking
    m.gear(cy("planet_1", r=8, hole=True), cy("ring_gear", r=51, hole=False), 1.5, 18, 54, internal=True)
    return m, n_detected, rep0


def compare(hand, m, rep):
    from build123d import CenterOf
    rows = []
    hs = {it["label"]: it["shape"] for it in hand.items}
    for it in m.items:
        a, b = hs[it["label"]], it["shape"]
        com = float(np.linalg.norm(np.array(list(a.center(CenterOf.MASS))) - np.array(list(b.center(CenterOf.MASS)))))
        inter = a.intersect(b)
        iou = 0.0 if inter is None else float(sum(x.volume for x in inter) if isinstance(inter, list) else inter.volume) / float(a.volume)
        spin = rep.per_part.get(it["label"], {}).get("kind", "").startswith("pure spin")
        rows.append((it["label"], com, iou, spin))
    # every cylinder axis of every part must coincide with the same axis in the hand-placed model (spin does not move an axis)
    hf = {}
    for f in hand._feats:
        hf.setdefault(f.part, []).append(f)
    worst = 0.0
    for f in m._feats:
        if f.kind != "cyl":
            continue
        best = min((np.linalg.norm(np.cross(f.dir, x.dir)) + np.linalg.norm((x.point - f.point) - ((x.point - f.point) @ f.dir) * f.dir)
                    for x in hf.get(f.part, []) if x.kind == "cyl" and abs(x.radius - f.radius) < 1e-9 and x.hole == f.hole), default=1e9)
        worst = max(worst, best)
    return rows, worst


if __name__ == "__main__":
    t0 = time.time()
    hand = build_hand()
    for it in hand.items:
        hand._features(it["label"])
    m, n_det, rep0 = mated_assembly(hand)
    print(f"detected mates: {n_det}; before axial closure: {rep0.dof_total} DOF ({rep0.dof_nonspin} not pure spin), "
          f"redundant {rep0.redundant}, status {rep0.status}")
    m.unplace(seed=3)
    t1 = time.time()
    rep = m.solve()
    print(f"solve from scrambled poses: {time.time() - t1:.2f} s")
    print(rep.render())
    m.apply(rep)
    rows, worst_axis = compare(hand, m, rep)
    print(f"{'part':28s}{'COM err mm':>12s}{'volume IoU':>12s}  (spin = free rotation about own axis, so tooth/hex phase may differ)")
    for n, c, i, sp in rows:
        print(f"{n:28s}{c:12.4f}{i:12.4f}  {'spin' if sp else ''}")
    print(f"max cylinder-axis deviation vs hand-placed (mm+rad): {worst_axis:.2e}; max COM error {max(r[1] for r in rows):.2e} mm")
    print(f"total {time.time() - t0:.1f} s")
