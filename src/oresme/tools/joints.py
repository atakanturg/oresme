"""Joint / articulation checks for printed assemblies (hands, arms, hinges, print-in-place gadgets). Deterministic, harness-owned.

HONESTY: these are GEOMETRIC SCREENS on the B-rep, not proof a mechanism works or prints.
 - pin engagement: a convex cylinder (pin / axle / integral stub) must sit coaxially in concave cylindrical bores of BOTH joined parts with
   radial clearance 0.15-0.6 mm (FDM print-in-place / pin-joint range, knowledge/printing.md) and engage >= 2 diameters in each. A pin pressed into
   one leaf (interference) is therefore reported as not engaged: the rule is deliberately strict.
 - joints are the declared MECH revolute joints when a MECH exists; otherwise INFERRED from labels (articulated-part keywords) + proximity < 1 mm.
 - connectivity: solids are linked when within 0.7 mm (touch / clearance fit); floating islands show up as extra components.
 - fused joint: a joined pair whose gap is < 0.05 mm or that overlap (they weld in the print).
 - proportions (finger slenderness, palm:finger length) use solid LABELS and oriented bounding boxes; the human-like ranges are a labelled HEURISTIC.
 - sweep: mechanism.py kinematics on the declared joints (revolute ranges clipped to +-180 deg), rigid links; tendon / elastic paths are NOT modelled.
Pure functions; `joint_metrics(shape, names, mech)` runs inside the CAD worker."""
from __future__ import annotations

import math
import re

import numpy as np

CLR_LO, CLR_HI = 0.15, 0.6            # radial clearance window for a printed pin joint [mm]
MIN_ENGAGE_DIAMETERS = 2.0
LINK_DIST = 0.7                       # solids closer than this are "connected"
FUSE_DIST = 0.05                      # joined parts closer than this weld together
INFER_DIST = 1.0                      # inferred joint partners must be within this
SLENDER_MIN = 1.8
PALM_RATIO = (0.7, 1.6)               # palm length / (3 x median phalanx length): human palm ~ 0.8-1.3 (heuristic)
MAX_SOLIDS = 60
SWEEP_MAX_SOLIDS = 30

ARTIC = re.compile(r"phalan|finger|digit|thumb|knuckle|proximal|middle|distal|palm|hand|forearm|wrist|link|arm|segment|hinge|leaf|joint|flap", re.I)
PINLIKE = re.compile(r"pin|axle|shaft|rod|screw|bolt|spring|tendon|string|elastic|servo|bay|cap|washer|nut", re.I)
PHALANX = re.compile(r"phalan|proximal|middle|distal|finger|digit", re.I)
PALM = re.compile(r"palm|metacarp|hand_body|hand_base", re.I)
ROLE = re.compile(r"proximal|middle|distal|palm|forearm|thumb", re.I)


# ---------------------------------------------------------------- geometry
def cylinder_faces(solid, min_cover: float = 0.4) -> list[dict]:
    """Cylindrical faces of one solid: axis point/dir, radius, t-range along the axis, convex (pin-like) vs concave (bore)."""
    from build123d import GeomType
    out = []
    for f in solid.faces():
        if f.geom_type != GeomType.CYLINDER:
            continue
        try:
            ax = f.axis_of_rotation
            d = np.array([ax.direction.X, ax.direction.Y, ax.direction.Z], float)
            d /= np.linalg.norm(d)
            p0 = np.array([ax.position.X, ax.position.Y, ax.position.Z], float)
            r = float(f.radius)
            vs = [np.array([v.X, v.Y, v.Z], float) for v in (x.center() for x in f.vertices())]
            ts = [float((v - p0) @ d) for v in vs]
            h = max(ts) - min(ts)
            if h < 1e-6 or f.area / (2 * math.pi * r * h) < min_cover:
                continue
            v0 = vs[0]
            radial = (v0 - p0) - ((v0 - p0) @ d) * d
            n = f.normal_at(f.vertices()[0].center())
            concave = float(np.array([n.X, n.Y, n.Z]) @ radial) < 0
            out.append({"p": p0, "d": d, "r": r, "t0": min(ts), "t1": max(ts), "concave": concave})
        except Exception:
            continue
    return out


def _coaxial(a: dict, b: dict, tol: float = 0.1) -> bool:
    if abs(float(a["d"] @ b["d"])) < 0.9995:
        return False
    w = b["p"] - a["p"]
    perp = w - (w @ a["d"]) * a["d"]
    return float(np.linalg.norm(perp)) <= tol


def _overlap(pin: dict, bore: dict) -> tuple[float, float]:
    """(t0, t1) of the bore's extent expressed on the pin's axis, clipped to the pin."""
    shift = float((bore["p"] - pin["p"]) @ pin["d"])
    s = 1.0 if float(pin["d"] @ bore["d"]) > 0 else -1.0
    b0, b1 = sorted((shift + s * bore["t0"], shift + s * bore["t1"]))
    return max(pin["t0"], b0), min(pin["t1"], b1)


def pin_matches(faces_by_solid: list[list[dict]]) -> list[dict]:
    """All (pin face in solid i) inside (bore in solid j != i) candidates: clearance (bore r - pin r) and union engagement length along the pin."""
    res = []
    for i, fi in enumerate(faces_by_solid):
        for pin in (f for f in fi if not f["concave"]):
            for j, fj in enumerate(faces_by_solid):
                if i == j:
                    continue
                iv, clr = [], []
                for b in (f for f in fj if f["concave"]):
                    if not _coaxial(pin, b) or not (-0.05 < b["r"] - pin["r"] < 1.5):
                        continue
                    lo, hi = _overlap(pin, b)
                    if hi > lo:
                        iv.append((lo, hi)); clr.append(b["r"] - pin["r"])
                if not iv:
                    continue
                iv.sort(); tot, cur = 0.0, iv[0]
                for lo, hi in iv[1:]:
                    if lo <= cur[1]:
                        cur = (cur[0], max(cur[1], hi))
                    else:
                        tot += cur[1] - cur[0]; cur = (lo, hi)
                tot += cur[1] - cur[0]
                res.append({"pin": i, "bore": j, "clearance": min(clr), "engage": tot, "diameter": 2 * pin["r"]})
    return res


def _valid(m: dict) -> bool:
    return CLR_LO <= m["clearance"] <= CLR_HI and m["engage"] >= MIN_ENGAGE_DIAMETERS * m["diameter"]


def joint_pin_ok(a: int, b: int, matches: list[dict]) -> bool:
    """Joint a-b has a valid pin: some pin solid P engages valid bores in both (P may be a or b itself: integral stub in the other's bore)."""
    ok = {(m["pin"], m["bore"]) for m in matches if _valid(m)}
    if (a, b) in ok or (b, a) in ok:
        return True
    return any((p, a) in ok and (p, b) in ok for p in {m["pin"] for m in matches} if p not in (a, b))


def _dist(sa, sb) -> float:
    ba, bb = sa.bounding_box(), sb.bounding_box()
    if (ba.max.X < bb.min.X - 5 or bb.max.X < ba.min.X - 5 or ba.max.Y < bb.min.Y - 5 or bb.max.Y < ba.min.Y - 5
            or ba.max.Z < bb.min.Z - 5 or bb.max.Z < ba.min.Z - 5):
        return 99.0           # far apart by bounding box: no need for the exact distance
    try:
        return float(sa.distance_to(sb))
    except Exception:
        return 99.0


def components(n: int, edges) -> int:
    parent = list(range(n))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]; x = parent[x]
        return x
    for a, b in edges:
        parent[find(a)] = find(b)
    return len({find(i) for i in range(n)})


def obb_extents(solid) -> list[float]:
    """Sorted (desc) extents of the oriented bounding box of one solid (tessellation)."""
    import trimesh
    v, t = solid.tessellate(0.2, 0.3)
    m = trimesh.Trimesh(np.array([[p.X, p.Y, p.Z] for p in v]), np.array(t), process=False)
    return sorted((float(x) for x in m.bounding_box_oriented.primitive.extents), reverse=True)


# ---------------------------------------------------------------- joints
def declared_joints(mech, names: list[str]) -> list[tuple[int, int]]:
    """Revolute MECH joints -> index pairs (parent, child); a 'world' parent is -1."""
    idx = {n: i for i, n in enumerate(names)}
    out = []
    for j in (mech or {}).get("joints", []):
        if j.get("type") == "revolute" and j.get("child") in idx:
            out.append((idx.get(j.get("parent"), -1), idx[j["child"]]))
    return out


def inferred_joints(names: list[str], dist) -> list[tuple[int, int]]:
    """No MECH: pairs of articulated-looking, non-pin parts within INFER_DIST whose roles differ (label heuristic)."""
    art = [i for i, n in enumerate(names) if ARTIC.search(n) and not PINLIKE.search(n)]
    out = []
    for x, i in enumerate(art):
        for j in art[x + 1:]:
            ri, rj = ROLE.search(names[i]), ROLE.search(names[j])
            if ri and rj and ri.group(0).lower() == rj.group(0).lower():
                continue          # two proximal phalanges side by side are neighbours, not a joint
            if dist(i, j) <= INFER_DIST:
                out.append((i, j))
    return out


def sweep_interference(mech: dict, shape, names: list[str], steps: int = 3) -> float:
    """Max extra pair interference (mm3) over a sweep of every independent revolute/prismatic joint to each limit (and all together)
    versus the rest pose. Reuses mechanism.eval_pose (rigid links, declared joints only)."""
    from oresme.tools.mechanism import DEP, eval_pose
    kids = list(getattr(shape, "children", []) or [])
    links = {n: list(k.solids()) for n, k in zip(names, kids)} if kids else {}
    if not links:
        return float("nan")
    ind = [j for j in mech["joints"] if j["type"] not in DEP and j["type"] in ("revolute", "prismatic")]
    if not ind:
        return float("nan")

    def lim(j):
        lo, hi = j.get("range") or (-180.0, 180.0)
        if j["type"] == "revolute":
            lo, hi = max(lo, -180.0), min(hi, 180.0)
        return float(lo), float(hi)
    base = eval_pose(mech, links, {})[0]
    worst = base
    for j in ind:
        lo, hi = lim(j)
        for lim_v in (lo, hi):
            for k in range(1, steps + 1):
                worst = max(worst, eval_pose(mech, links, {j["name"]: lim_v * k / steps})[0])
    for side in (0, 1):
        for k in range(1, steps + 1):
            q = {j["name"]: lim(j)[side] * k / steps for j in ind}
            worst = max(worst, eval_pose(mech, links, q)[0])
    return max(0.0, float(worst - base))


def joint_metrics(shape, names: list[str], mech: dict | None = None, sweep: bool = True) -> dict:
    """Metrics for one assembly (see module docstring). {} when it is not a multi-part articulated design (so unrelated builds are untouched)."""
    sol = list(shape.solids())
    n = len(sol)
    if n < 2 or n > MAX_SOLIDS or len(names) != n:
        return {}
    if not mech and not any(ARTIC.search(x) for x in names):
        return {}
    cache: dict = {}

    def dist(i, j):
        k = (min(i, j), max(i, j))
        if k not in cache:
            cache[k] = _dist(sol[k[0]], sol[k[1]])
        return cache[k]
    out: dict = {}
    out["assembly_connected_components"] = float(components(n, [(i, j) for i in range(n) for j in range(i + 1, n) if dist(i, j) <= LINK_DIST]))
    faces = [cylinder_faces(s) for s in sol]
    matches = pin_matches(faces)
    joints = declared_joints(mech, names) if mech else inferred_joints(names, dist)
    joints = [(a, b) for a, b in joints if a != -1]       # a joint to 'world' has no second part to check against
    clr = [m["clearance"] for m in matches]
    if joints:
        engaged = sum(1 for a, b in joints if joint_pin_ok(a, b, matches))
        fused = 0
        for a, b in joints:
            if dist(a, b) < FUSE_DIST:
                fused += 1
        out.update(joint_count=float(len(joints)), joint_pin_engaged=float(engaged), joint_pin_missing=float(len(joints) - engaged),
                   fused_joint_count=float(fused))
        parts = {x for j in joints for x in j}
        jc = [m["clearance"] for m in matches if m["bore"] in parts]
        if jc:
            out["joint_clearance_min_mm"], out["joint_clearance_max_mm"] = round(min(jc), 4), round(max(jc), 4)
    if mech and mech.get("joints"):      # part geometry vs the joint it rides on (advisory J-JNT-10)
        try:
            bbs = {}
            for nm, sd in zip(names, sol):
                b = sd.bounding_box()
                bbs[nm] = (b.min.X, b.min.Y, b.min.Z, b.max.X, b.max.Y, b.max.Z)
            out["joint_origin_far_count"] = float(len(joint_origin_far(mech, bbs)))
        except Exception:
            pass
    # proportions of finger-like parts (labelled heuristic)
    fingers = [i for i, x in enumerate(names) if PHALANX.search(x) and not PINLIKE.search(x) and not PALM.search(x)]
    if fingers:
        ext = {i: obb_extents(sol[i]) for i in fingers}
        out["slender_part_ratio_min"] = round(min(e[0] / max(e[1], 1e-6) for e in ext.values()), 3)
        palms = [i for i, x in enumerate(names) if PALM.search(x) and not PINLIKE.search(x)]
        if palms:
            lens = sorted(e[0] for e in ext.values())
            out["palm_finger_length_ratio"] = round(max(obb_extents(sol[i])[0] for i in palms) / (3 * lens[len(lens) // 2]), 3)
    if sweep and mech and n <= SWEEP_MAX_SOLIDS:
        try:
            v = sweep_interference(mech, shape, names)
            if v == v:
                out["finger_sweep_interference_mm3"] = round(v, 3)
        except Exception:
            pass
    return out


def advice_text(stats: dict) -> list[str]:
    """Human-readable fixes for the agent, from the metrics."""
    out = []
    if stats.get("joint_pin_missing", 0) > 0:
        out.append(f"{int(stats['joint_pin_missing'])} of {int(stats['joint_count'])} joints have no pin through bores in BOTH parts (radial clearance {CLR_LO}-{CLR_HI} mm, "
                   f"engagement >= {MIN_ENGAGE_DIAMETERS:g} diameters): add a separate pin solid and matching bores")
    if stats.get("fused_joint_count", 0) > 0:
        out.append(f"{int(stats['fused_joint_count'])} joined part pairs touch or overlap (gap < {FUSE_DIST} mm): they would weld in the print; leave 0.2-0.3 mm between them")
    if stats.get("joint_origin_far_count", 0) > 0:
        out.append(f"{int(stats['joint_origin_far_count'])} parts sit far from the axis of the joint they are bound to in mech.json: the part is modelled at the wrong place or bound to the wrong link")
    if stats.get("assembly_connected_components", 1) > 1:
        out.append(f"assembly has {int(stats['assembly_connected_components'])} disconnected groups (floating parts): every part must touch or be pinned to the rest")
    return out


def joint_origin_far(mech: dict, bboxes: dict[str, tuple], factor: float = 2.0) -> list[str]:
    """Parts whose joint origin lies more than `factor` x the part's size from the part's own bbox centre (size = longest bbox edge; for small fasteners the
    reference size is at least half the largest part of the same link, so screws on a propeller hub are not flagged).
    A part moves with the joint of its link (mech["rigid"][part], else the joint whose child is the part); an origin that far away means the
    part's geometry sits at the wrong place (e.g. motor 4's bell modelled at motor 1's position). bboxes[name] = (x0, y0, z0, x1, y1, z1), same frame as joint origins."""
    origin = {j["child"]: j["origin"] for j in mech.get("joints", [])}
    axis = {j["child"]: j.get("axis") for j in mech.get("joints", [])}
    out, link_of, biggest = [], {}, {}
    for name, bb in bboxes.items():
        link = (mech.get("rigid") or {}).get(name) or (name if name in origin else None)
        if link in origin:
            link_of[name] = link
            biggest[link] = max(biggest.get(link, 0.0), max(bb[i + 3] - bb[i] for i in range(3)))
    for name, link in link_of.items():
        bb = bboxes[name]
        c = [(bb[i] + bb[i + 3]) / 2 for i in range(3)]
        size = max(max(bb[i + 3] - bb[i] for i in range(3)), 0.5 * biggest[link]) or 1e-9
        v = [c[i] - origin[link][i] for i in range(3)]
        a = axis.get(link)
        n = math.sqrt(sum(x * x for x in a)) if a else 0.0
        if n > 1e-9:      # distance to the joint AXIS line (any origin on the axis is equivalent for rotation/sliding)
            t = sum(v[i] * a[i] for i in range(3)) / n
            d = math.sqrt(max(0.0, sum(x * x for x in v) - t * t))
        else:
            d = math.sqrt(sum(x * x for x in v))
        if d > factor * size:
            out.append(f"{name}: joint {link} axis is {d:.0f} mm from the part centre (part size {size:.0f} mm)")
    return out


def glb_part_bboxes(glb) -> dict[str, tuple]:
    """Per-part bbox (x0,y0,z0,x1,y1,z1) from a GLB, in CAD frame (the harness GLB root is rotated -90 deg about X: z-up CAD -> y-up glTF); names with a trimesh
    duplicate suffix (_1, _2 ...) are kept as is, so a GLB that renamed duplicates shows up as parts missing from the part list."""
    import trimesh
    s = trimesh.load(str(glb))
    return {n: tuple(float(v) for v in g.bounds.reshape(-1)) for n, g in s.geometry.items()}
