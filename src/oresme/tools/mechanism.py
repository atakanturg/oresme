"""Mechanism model + harness-run motion sweeps (rigid bodies, geometric interference, no friction/backlash).

MECH (declared by the design script, labels = labelled solids of the result Compound):
  {"joints":[{"name","type": revolute|prismatic|gear|belt,"parent": label|"world","child": label,"axis":[x,y,z],"origin":[x,y,z],
              "range":[lo,hi] (deg | mm), "ratio"?: |child speed / driver speed|, "teeth"?: [z_driver, z_driven], "of"?: driver joint name}],
   "drive": {"joint": name}, "loops": [{"a": label, "b": label, "point": [x,y,z]}]  (closure pin between two links, neutral pose),
   "rigid": {label: link label it follows (bolted-on hardware)}}
Neutral pose = the pose the CAD is modelled in (all joint values 0, loops closed). Joint axes/origins are world coordinates at neutral.
Run:  python -m oresme.tools.mechanism STEP MECH.json CASE.json OUT.json [DENSITIES.json]   (isolated subprocess)."""
from __future__ import annotations

import json
import math
import subprocess
import sys
from pathlib import Path

import numpy as np

TYPES = ("revolute", "prismatic", "gear", "belt", "rack", "coupled")
DEP = ("gear", "belt", "rack", "coupled")     # joints whose value is derived from other joints (rack: mm per deg of its driver; coupled: a `law`, see mech_library)


class MechError(ValueError):
    pass


def _v3(x, what):
    try:
        v = [float(t) for t in x]
    except (TypeError, ValueError):
        raise MechError(f"{what} must be [x,y,z]")
    if len(v) != 3:
        raise MechError(f"{what} must be [x,y,z]")
    return v


def validate_mech(m, labels) -> dict:
    """Normalised copy of MECH or MechError. `labels` = labels of the solids in the result Compound."""
    if not isinstance(m, dict) or not m.get("joints"):
        raise MechError("MECH needs a non-empty 'joints' list")
    labels, names, out = set(labels), set(), []
    for j in m["joints"]:
        n, t = j.get("name"), j.get("type")
        if not n or n in names:
            raise MechError(f"joint name missing or duplicated: {n!r}")
        names.add(n)
        if t not in TYPES:
            raise MechError(f"joint {n}: type must be one of {TYPES}")
        par = j.get("parent") or "world"
        if par != "world" and par not in labels:
            raise MechError(f"joint {n}: parent {par!r} is not a solid label (have {sorted(labels)})")
        if j.get("child") not in labels:
            raise MechError(f"joint {n}: child {j.get('child')!r} is not a solid label (have {sorted(labels)})")
        ax = np.array(_v3(j.get("axis", [0, 0, 1]), f"joint {n} axis"))
        if np.linalg.norm(ax) < 1e-9:
            raise MechError(f"joint {n}: zero axis")
        d = dict(name=n, type=t, parent=par, child=j["child"], axis=list(ax / np.linalg.norm(ax)), origin=_v3(j.get("origin", [0, 0, 0]), f"joint {n} origin"))
        if t in ("revolute", "prismatic"):
            r = j.get("range", [-3600, 3600] if t == "revolute" else [-1000, 1000])
            if len(r) != 2 or float(r[0]) > float(r[1]):
                raise MechError(f"joint {n}: range must be [lo, hi]")
            d["range"] = [float(r[0]), float(r[1])]
        else:
            if t == "coupled":
                from . import mech_library as ml
                try:
                    d["motion"] = ml.check_law(j.get("law"), n)
                except ValueError as e:
                    raise MechError(str(e))
                d["law"] = dict(j["law"])
                d["of"] = j.get("of") or (j["law"].get("of") if j["law"]["kind"] != "linear" else next(iter(j["law"]["terms"])))
                d["law"].setdefault("of", d["of"])
                out.append(d)
                continue
            if t == "rack":
                d["motion"] = "prismatic"
                if j.get("pitch_radius_mm"):
                    d["ratio"] = float(j["pitch_radius_mm"]) * math.pi / 180.0       # mm of rack travel per deg of pinion
                elif j.get("ratio"):
                    d["ratio"] = float(j["ratio"])
                else:
                    raise MechError(f"joint {n}: rack joint needs pitch_radius_mm (or ratio = mm per deg)")
                d["of"] = j.get("of")
                out.append(d)
                continue
            if j.get("teeth"):
                z = [float(k) for k in j["teeth"]]
                if len(z) != 2 or min(z) <= 0:
                    raise MechError(f"joint {n}: teeth must be [z_driver, z_driven]")
                d["ratio"] = z[0] / z[1]; d["teeth"] = z
            elif j.get("ratio"):
                d["ratio"] = float(j["ratio"])
            else:
                raise MechError(f"joint {n}: {t} joint needs ratio or teeth")
            d["of"] = j.get("of")
        out.append(d)
    byname = {j["name"]: j for j in out}
    kids = [j["child"] for j in out]
    if len(set(kids)) != len(kids):
        raise MechError("a solid may be the child of only one joint")
    drive = (m.get("drive") or {}).get("joint") or next((j["name"] for j in out if j["type"] in ("revolute", "prismatic")), None)
    if drive not in byname or byname[drive]["type"] in DEP:
        raise MechError(f"drive joint {drive!r} must be a revolute/prismatic joint")
    for j in out:
        if j["type"] in DEP:
            j["of"] = j["of"] or drive
            if j["of"] not in byname:
                raise MechError(f"joint {j['name']}: 'of' joint {j['of']!r} unknown")
    for k, v in (m.get("rigid") or {}).items():
        if k not in labels or v not in labels:
            raise MechError(f"rigid: {k!r} -> {v!r} must be solid labels")
    loops = []
    for lp in m.get("loops") or []:
        if lp.get("a") not in labels or lp.get("b") not in labels:
            raise MechError("loop a/b must be solid labels")
        loops.append(dict(a=lp["a"], b=lp["b"], point=_v3(lp.get("point"), "loop point")))
    res = dict(joints=out, drive={**(m.get("drive") or {}), "joint": drive}, loops=loops, rigid=dict(m.get("rigid") or {}))
    _order(res)      # raises on cycles
    return res


def link_of(m, label):
    """Link a solid follows: itself if it is a joint child (or has none -> 'world'), through `rigid` attachments."""
    kids = {j["child"] for j in m["joints"]}
    for _ in range(8):
        label = m["rigid"].get(label, label)
    return label if label in kids else "world"


def _order(m):
    """Joints in an evaluation order (parents first); gear/belt after the driver's parent link is placed."""
    byname = {j["name"]: j for j in m["joints"]}
    placed, order, left = {"world"}, [], list(m["joints"])
    while left:
        prog = False
        for j in list(left):
            pl = link_of(m, j["parent"]) if j["parent"] != "world" else "world"
            need = pl
            if j["type"] in DEP and j["type"] != "coupled":      # gear/belt/rack sit on the driver's frame; a coupled joint uses its true parent
                d = byname[j["of"]]
                need = link_of(m, d["parent"]) if d["parent"] != "world" else "world"
            if need in placed:
                order.append(j); placed.add(j["child"]); left.remove(j); prog = True
        if not prog:
            raise MechError("joint tree has a cycle or an unreachable parent (use 'loops' for closed chains, not parent cycles)")
    return order


def _M(j, v):
    """4x4 motion of joint j by value v (deg | mm) about/along its neutral axis through its origin."""
    a, o = np.array(j["axis"]), np.array(j["origin"])
    T = np.eye(4)
    if j.get("motion", j["type"]) == "prismatic":
        T[:3, 3] = a * v
        return T
    t = math.radians(v)
    K = np.array([[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]])
    R = np.eye(3) + math.sin(t) * K + (1 - math.cos(t)) * K @ K
    T[:3, :3] = R; T[:3, 3] = o - R @ o
    return T


def joint_values(m, q):
    """Full joint-value dict: independent joints from q (default 0), gear/belt joints derived from their driver."""
    v = {j["name"]: float(q.get(j["name"], 0.0)) for j in m["joints"] if j["type"] not in DEP}
    byn = {j["name"]: j for j in m["joints"]}

    def val(n):
        if n in v:
            return v[n]
        j = byn[n]
        if j["type"] == "coupled":
            from . import mech_library as ml
            x = ml.law_value(j["law"], val)
        else:
            x = (-1 if j["type"] == "gear" else 1) * j["ratio"] * val(j["of"])
        v[n] = x
        return x
    for j in m["joints"]:
        if j["type"] in DEP:
            val(j["name"])
    return v


def poses(m, q):
    """{link: 4x4 world transform} at joint values q (gear/belt derived)."""
    v = joint_values(m, q)
    byname = {j["name"]: j for j in m["joints"]}
    T = {"world": np.eye(4)}
    for j in _order(m):
        if j["type"] in DEP and j["type"] != "coupled":
            d = byname[j["of"]]
            Tp = T[link_of(m, d["parent"]) if d["parent"] != "world" else "world"]
        else:
            Tp = T[link_of(m, j["parent"]) if j["parent"] != "world" else "world"]
        T[j["child"]] = Tp @ _M(j, v[j["name"]])
    return T


def _pt(T, p):
    return (T @ np.array([*p, 1.0]))[:3]


def loop_residual(m, q):
    T = poses(m, q)
    r = []
    for lp in m["loops"]:
        r += list(_pt(T[link_of(m, lp["a"])], lp["point"]) - _pt(T[link_of(m, lp["b"])], lp["point"]))
    return np.array(r)


def unknowns(m):
    drive = m["drive"]["joint"]
    return [j["name"] for j in m["joints"] if j["type"] not in DEP and j["name"] != drive] if m["loops"] else []


def solve(m, qd, guess=None, tol=1e-6):
    """Joint values with the drive joint at qd and every loop closed; (q, ok). Continuation from `guess`."""
    from scipy.optimize import least_squares
    drive, U = m["drive"]["joint"], unknowns(m)
    base = dict(guess or {}); base[drive] = qd
    if not U:
        return base, True
    f = lambda x: loop_residual(m, {**base, **dict(zip(U, x))})   # noqa: E731
    r = least_squares(f, [base.get(u, 0.0) for u in U], method="lm", xtol=1e-12, ftol=1e-12, gtol=1e-12)
    ok = bool(np.linalg.norm(r.fun) < tol)
    return {**base, **dict(zip(U, r.x))}, ok


def lim(m, name):
    return next(j for j in m["joints"] if j["name"] == name).get("range")


def track(m, targets, step=1.0):
    """Drive values `targets` visited in order by continuation from neutral (0): -> list of (q dict or None). Once closure is lost the
    rest are None (the mechanism cannot reach them without a branch jump). Also respects declared joint limits."""
    drive = m["drive"]["joint"]
    cur, ok, out, g = 0.0, True, [], {}
    g, ok0 = solve(m, 0.0, {})
    if not ok0:
        raise MechError(f"neutral pose does not close the loop (residual {np.linalg.norm(loop_residual(m, g)):.3g} mm): fix MECH loop points / joint origins")
    for t in targets:
        if not ok:
            out.append(None); continue
        n = max(1, int(math.ceil(abs(t - cur) / step)))
        for k in range(1, n + 1):
            q, good = solve(m, cur + (t - cur) * k / n, g)
            if not good:
                ok = False; break
            g = q
        cur = t
        out.append(dict(g) if ok else None)
        if ok:
            for jn, val in g.items():
                r = lim(m, jn)
                if r and not (r[0] - 1e-6 <= val <= r[1] + 1e-6):
                    ok = False; out[-1] = None; break
    return out


# ------------------------------------------------------------------ geometry sweeps
def _loc(T):
    from OCP.gp import gp_Trsf
    from build123d import Location
    t = gp_Trsf()
    t.SetValues(*[float(T[i, k]) for i in range(3) for k in range(4)])
    return Location(t)


def load_links(step, labels=None):
    """{label: [solids]} from the STEP (children carry the labels written by the CAD worker)."""
    from build123d import import_step
    s = import_step(str(step))
    kids = list(getattr(s, "children", []) or [])
    if not kids or sum(len(k.solids()) for k in kids) != len(s.solids()):
        raise MechError("STEP has no labelled parts")
    return {(k.label or f"s{i}"): list(k.solids()) for i, k in enumerate(kids)}


def _pair_stats(a_list, b_list):
    inter, gap = 0.0, float("inf")
    for a in a_list:
        for b in b_list:
            ba, bb = a.bounding_box(), b.bounding_box()
            if (ba.max.X < bb.min.X or bb.max.X < ba.min.X or ba.max.Y < bb.min.Y or bb.max.Y < ba.min.Y or ba.max.Z < bb.min.Z or bb.max.Z < ba.min.Z):
                gap = min(gap, float(a.distance_to(b))); continue
            try:
                v = float(sum(x.volume for x in a.intersect(b)))
            except Exception:
                v = 0.0
            if v > 0:
                inter += v; gap = 0.0
            else:
                gap = min(gap, float(a.distance_to(b)))
    return inter, gap


def eval_pose(m, links, q):
    """(max pair interference mm3, min gap mm, bbox min, bbox max) of the moved solids at joint values q."""
    T = poses(m, q)
    moved = {l: [s.moved(_loc(T[link_of(m, l)])) for s in ss] for l, ss in links.items()}
    names = sorted(moved)
    worst, gap = 0.0, float("inf")
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            if link_of(m, a) == link_of(m, b):
                continue         # one rigid body: its overlaps are static, not a motion property
            v, g = _pair_stats(moved[a], moved[b])
            worst, gap = max(worst, v), min(gap, g)
    lo, hi = np.full(3, np.inf), np.full(3, -np.inf)
    for l, ss in moved.items():
        if link_of(m, l) == "world":
            continue
        for s in ss:
            bb = s.bounding_box()
            lo = np.minimum(lo, [bb.min.X, bb.min.Y, bb.min.Z]); hi = np.maximum(hi, [bb.max.X, bb.max.Y, bb.max.Z])
    return worst, (gap if gap != float("inf") else float("nan")), lo, hi


def _bbox_centre(links, label):
    c = []
    for s in links[label]:
        bb = s.bounding_box(); c.append([(bb.min.X + bb.max.X) / 2, (bb.min.Y + bb.max.Y) / 2, (bb.min.Z + bb.max.Z) / 2])
    return np.mean(c, axis=0)


def transmission(m, T, q):
    """Transmission angle (deg, folded to <= 90) at the first loop; None without a loop."""
    if not m["loops"]:
        return None
    lp = m["loops"][0]
    byc = {j["child"]: j for j in m["joints"]}
    la, lb = link_of(m, lp["a"]), link_of(m, lp["b"])
    C = _pt(T[la], lp["point"])
    ja, jb = byc.get(la), byc.get(lb)
    if ja is None or ja["type"] != "revolute":
        return None
    u = C - _pt(T[la], ja["origin"])
    if jb is not None and jb["type"] == "revolute":
        w = C - _pt(T[lb], jb["origin"])
        ang = math.degrees(math.acos(np.clip(u @ w / (np.linalg.norm(u) * np.linalg.norm(w) + 1e-12), -1, 1)))
        return min(ang, 180 - ang)
    if jb is not None and jb["type"] == "prismatic":
        w = T[lb][:3, :3] @ np.array(jb["axis"])
        ph = math.degrees(math.acos(np.clip(abs(u @ w) / (np.linalg.norm(u) + 1e-12), 0, 1)))
        return 90 - ph
    return None


def anchor_error(m, links):
    """Largest distance (mm) from a declared joint axis (origin slid along the axis to the link's mid-height) / loop point to the CAD solids of
    the link it belongs to: catches a MECH whose pivots are not where the geometry has them (0 = inside the solid; a pin bore adds its radius)."""
    from build123d import Vertex
    def d(link, p, axis):
        best, ax = float("inf"), np.asarray(axis, float)
        for l, ss in links.items():
            if link_of(m, l) == link:
                for s_ in ss:
                    bb = s_.bounding_box()
                    c = np.array([(bb.min.X + bb.max.X) / 2, (bb.min.Y + bb.max.Y) / 2, (bb.min.Z + bb.max.Z) / 2])
                    q = tuple(np.asarray(p, float) + ax * float((c - np.asarray(p, float)) @ ax))
                    best = min(best, 0.0 if s_.is_inside(q) else float(s_.distance_to(Vertex(*q))))
        return best
    byc = {j["child"]: j for j in m["joints"]}
    errs = [d(link_of(m, j["child"]), j["origin"], j["axis"]) for j in m["joints"] if j["type"] in ("revolute", "prismatic")]
    errs += [d(link_of(m, lp[k]), lp["point"], byc[link_of(m, lp[k])]["axis"]) for lp in m["loops"] for k in ("a", "b") if link_of(m, lp[k]) in byc]
    errs = [e for e in errs if e != float("inf")]
    return max(errs) if errs else 0.0


def kinematics(m, targets, out_joint=None):
    """Fine-grid kinematic metrics (no booleans) over drive values `targets`."""
    qs = track(m, targets, step=1.0)
    ok = [q is not None for q in qs]
    res = {"closure_feasible_fraction": sum(ok) / len(ok) if ok else 0.0}
    if out_joint and any(ok):
        ov = [joint_values(m, q)[out_joint] for q in qs if q]
        res["output_angle_range_deg"] = float(max(ov) - min(ov))
    mu = [transmission(m, poses(m, q), q) for q in qs if q]
    mu = [x for x in mu if x is not None]
    if mu:
        res["min_transmission_angle_deg"] = float(min(mu))
    if m["loops"]:
        res["singularity_flag"] = 1.0 if (not all(ok) or (mu and min(mu) < 5.0)) else 0.0
    if out_joint and m["loops"]:
        dr = m["drive"]["joint"]
        byn = {j["name"]: j for j in m["joints"]}
        fi = math.pi / 180 if byn[dr]["type"] == "revolute" else 1e-3
        fo = math.pi / 180 if byn[out_joint].get("motion", byn[out_joint]["type"]) == "revolute" else 1e-3
        ma = []
        pts = [q for q in qs if q]
        for a, b in zip(pts, pts[1:]):
            do = (joint_values(m, b)[out_joint] - joint_values(m, a)[out_joint]) * fo
            if abs(do) > 1e-9:
                ma.append(abs((b[dr] - a[dr]) * fi / do))
        if ma:
            res["mechanical_advantage_min"] = float(min(ma))
    return res


def gear_chain(m, out_joint):
    """|output speed / drive speed| through gear/belt joints from the drive joint to `out_joint` (None if not a gear chain)."""
    byn = {j["name"]: j for j in m["joints"]}
    dr = m["drive"]["joint"]
    j = byn.get(out_joint)
    if j is None or j["type"] not in DEP:
        return None
    r = 1.0
    while j["type"] in DEP:
        if j["type"] == "coupled":
            return None         # non-constant ratio (Geneva/cam/scotch/linear law): no single gear_ratio
        r *= j["ratio"]
        if j["of"] == dr:
            return r
        j = byn[j["of"]]
    return None


def run_case(step, m, case, densities=None, default_density=1.24):
    """Run one motion case. Returns [(metric, value, evidence, source)]."""
    links = load_links(step)
    drive = m["drive"]["joint"]
    byn = {j["name"]: j for j in m["joints"]}
    if case.get("joint") and case["joint"] not in byn:
        raise MechError(f"case joint {case['joint']!r} is not a joint of MECH (have {sorted(byn)})")
    jd = byn.get(case.get("joint") or drive)
    if jd["type"] in DEP:
        raise MechError("case joint must be a revolute/prismatic joint")
    m = {**m, "drive": {**m["drive"], "joint": jd["name"]}}
    out_joint = case.get("output")
    if out_joint and out_joint not in byn:
        raise MechError(f"case output {out_joint!r} is not a joint of MECH")
    rng = case.get("range") or case.get("drive_range") or jd["range"]
    lo, hi = float(rng[0]), float(rng[1])
    n = max(2, min(int(case.get("steps", 12)), 60))
    vals = [lo + (hi - lo) * i / n for i in range(n + 1)]
    tol = float(case.get("tol_mm3", 0.5))
    src = "mechanism sweep (rigid bodies, geometric booleans)"
    M = []
    qs = track(m, vals, step=2.0 if jd["type"] == "revolute" else 2.0)
    worst, gap = 0.0, float("inf")
    env_lo, env_hi = np.full(3, np.inf), np.full(3, -np.inf)
    ok_idx, blocked, last_q = [], False, None
    for i, (v, q) in enumerate(zip(vals, qs)):
        if q is None:
            blocked = True; continue
        w, g, l_, h_ = eval_pose(m, links, q)
        worst = max(worst, w) if w == w else worst
        gap = min(gap, g) if (g == g and i >= 1) else gap      # start pose = the modelled rest pose (static gaps are the pair_gap metrics)
        if not blocked and w <= tol and not any(not (r[0] - 1e-6 <= q[k] <= r[1] + 1e-6) for k in q for r in [lim(m, k)] if r):
            ok_idx.append(i); last_q = (v, q)
            env_lo, env_hi = np.minimum(env_lo, l_), np.maximum(env_hi, h_)
        else:
            blocked = True
    kfine = max(2, int(abs(hi - lo)))      # ~1 deg / 1 mm kinematic grid
    ach = 0.0
    if ok_idx and ok_idx == list(range(len(ok_idx))):
        ach = abs(vals[ok_idx[-1]] - lo)
        if ok_idx[-1] < n:      # refine the first failing interval by bisection (deterministic, 6 halvings)
            a, b = vals[ok_idx[-1]], vals[ok_idx[-1] + 1]
            qa = last_q[1]
            for _ in range(10):
                mid = (a + b) / 2
                qt = track(m, [mid], step=2.0) if m["loops"] else [{**qa, drive: mid}]
                good = False
                if qt[0] is not None:
                    w, g, l_, h_ = eval_pose(m, links, qt[0])
                    good = w <= tol and all((not lim(m, k)) or lim(m, k)[0] - 1e-6 <= qt[0][k] <= lim(m, k)[1] + 1e-6 for k in qt[0])
                if good:
                    a = mid
                else:
                    b = mid
            ach = abs(a - lo)
    elif ok_idx:
        ach = abs(vals[ok_idx[-1]] - lo)
    elif qs and qs[0] is not None:
        ach = 0.0
    M += [("motion_max_interference_mm3", worst, "calculated", src), ("motion_min_gap_mm", gap if gap != float("inf") else float("nan"), "calculated", src),
          ("achieved_range", ach, "calculated", src + f"; contiguous from {lo:g}, interference <= {tol:g} mm3, within declared joint limits")]
    if ok_idx:
        for k, a in zip("xyz", env_hi - env_lo):
            M.append((f"motion_envelope_{k}_mm", float(a), "calculated", src))
    tr = case.get("track") or {}
    lab = tr.get("label") or byn[jd["name"]]["child"]
    if lab in links and ok_idx:
        p = np.array(tr.get("point") or _bbox_centre(links, lab), float)
        path = [_pt(poses(m, qs[i])[link_of(m, lab)], p) for i in ok_idx]
        M.append(("tip_travel_mm", float(sum(np.linalg.norm(b - a) for a, b in zip(path, path[1:]))), "calculated", src + f"; path length of {lab} point"))
    M.append(("mech_anchor_error_mm", anchor_error(m, links), "calculated", "distance from each declared joint origin / loop point to its link's CAD solids"))
    if case.get("pivots"):
        e = [float(np.linalg.norm(np.array(byn[k]["origin"]) - np.array(v, float))) if k in byn else float("inf") for k, v in case["pivots"].items()]
        M.append(("mech_pivot_error_mm", max(e) if max(e) != float("inf") else 1e6, "calculated", "declared joint origins vs the spec's fixed pivot positions"))
    ksrc = "loop-closure solve (scipy least squares, continuation) on the declared joints"
    kin = kinematics(m, [lo + (hi - lo) * i / kfine for i in range(kfine + 1)], out_joint)
    for k, v in kin.items():
        M.append((k, v, "calculated", ksrc))
    gr = gear_chain(m, out_joint) if out_joint else None
    if gr is None and not out_joint:
        deps = [j for j in m["joints"] if j["type"] in DEP]
        gr = gear_chain(m, deps[-1]["name"]) if deps else None
    if gr is not None:
        M.append(("gear_ratio", gr, "calculated", "product of declared tooth/ratio values along the driver chain (ideal, no backlash/efficiency loss)"))
        if case.get("drive_speed_rpm"):
            M.append(("output_speed_rpm", float(case["drive_speed_rpm"]) * gr, "calculated", "drive speed x gear_ratio"))
        if case.get("drive_torque_nm"):
            M.append(("output_torque_nm", float(case["drive_torque_nm"]) / gr * float(case.get("efficiency", 1.0)), "calculated",
                      f"drive torque / ratio x efficiency {case.get('efficiency', 1.0)} (ideal unless the spec states an efficiency)"))
    if case.get("extra"):
        try:
            M += motion_extras(m, links, byn, jd, case, lo, ach, 1.0 if hi >= lo else -1.0)
        except Exception as e:
            sys.stderr.write(f"motion extras failed: {type(e).__name__}: {e}\n")
    if case.get("dynamic"):
        try:
            d = dynamic(m, links, case, densities or {}, default_density, lo, hi)
            M += [("sim_motion_peak_torque_nm", d["peak"], "simulated", "MuJoCo rigid bodies from CAD masses, drive servo, gravity, no friction"),
                  ("sim_time_to_move_s", d["time"], "simulated", "MuJoCo: time until the drive joint is within 2 % of its target")]
        except Exception as e:
            sys.stderr.write(f"dynamic check failed: {type(e).__name__}: {e}\n")
    return M


# ------------------------------------------------------------------ extras: swept volume, clearance, cam, trajectory (case["extra"])
def _link_meshes(m, links, labels, tol=0.1):
    from .motion_metrics import _tessellate
    out = {}
    for l in labels:
        parts = [_tessellate(s_, tol) for s_ in links[l]]
        V = np.vstack([p[0] for p in parts]); off = np.cumsum([0] + [len(p[0]) for p in parts[:-1]])
        out[l] = (V, np.vstack([p[1] + o for p, o in zip(parts, off)]))
    return out


def motion_extras(m, links, byn, jd, case, lo, ach, sgn=1.0):
    """Optional harness-owned extras (case['extra']): swept_volume_mm3, sweep_min_clearance_mm, cam_*, traj_*. See spec.MotionCase.extra."""
    from . import trajectory as tj
    ex, M = case["extra"], []
    drive = m["drive"]["joint"]
    sweep_vals = [lo + sgn * ach * i / 40 for i in range(41)]
    sweep_q = [q for q in track(m, sweep_vals, step=2.0) if q is not None]
    src = "motion_extras (rigid bodies)"
    if ex.get("swept_volume") and sweep_q:
        cfg = ex["swept_volume"] if isinstance(ex["swept_volume"], dict) else {}
        moving = [l for l in links if link_of(m, l) != "world" and (not cfg.get("labels") or l in cfg["labels"])]
        meshes = _link_meshes(m, links, moving)
        allv = np.vstack([v for v, _ in meshes.values()])
        pitch = max(float(cfg.get("pitch_mm", 1.0)), float(np.linalg.norm(allv.max(0) - allv.min(0))) / 400)
        from .motion_metrics import swept_volume
        tf = [{l: poses(m, q)[link_of(m, l)] for l in moving} for q in sweep_q]
        M.append(("swept_volume_mm3", swept_volume(meshes, tf, pitch), "calculated", f"{src}; union of {len(tf)} poses, column integration pitch {pitch:.3g} mm (under-estimates a continuous sweep by the gap between poses)"))
    if ex.get("clearance") and sweep_q:
        ck = tj.mech_checker(m, links, tol_mm3=float(case.get("tol_mm3", 0.5)))
        best = min(ck.min_clearance(q, cap=1e6)[0] for q in sweep_q[1:] or sweep_q)
        if best != float("inf"):
            M.append(("sweep_min_clearance_mm", best, "calculated", f"{src}; min distance moving solids to fixed (world) solids over {len(sweep_q)} poses (start pose excluded from static contacts via baseline)"))
    cam = dict(ex.get("cam") or {})
    if cam:
        from . import mech_library as ml
        law = next((j["law"] for j in m["joints"] if j["type"] == "coupled" and j["law"]["kind"] == "cam"), {})
        cm = ml.cam_metrics(float(cam.get("lift", law.get("lift", 0))), float(cam["base_radius_mm"]), float(cam.get("roller_radius_mm", 0)), float(cam.get("offset_mm", 0)),
                            cam.get("program", law.get("program")), cam.get("motion", law.get("motion", "cycloidal")))
        for k in ("cam_max_pressure_angle_deg", "cam_min_curvature_radius_mm", "follower_stroke_mm"):
            M.append((k, cm[k], "calculated", "closed-form translating-follower cam: tan(phi) = |s' - e|/(s + sqrt(Rp^2 - e^2)); curvature from the dense pitch curve"))
    t = ex.get("trajectory")
    if t:
        names = list(t["waypoints"][0])
        lim = lambda k, d: t.get(k, d)   # noqa: E731
        if len(t["waypoints"]) == 2:
            tr = tj.ptp(t["waypoints"][0], t["waypoints"][1], lim("vmax", 90), lim("amax", 360), lim("jmax", None), lim("profile", "trapezoid"), names=names)
        else:
            tr = tj.via(t["waypoints"], lim("vmax", 90), lim("amax", 360), lim("jmax", None), lim("mode", "stop"), lim("profile", "scurve"), names=names)
        ck = tj.mech_checker(m, links, tol_mm3=float(case.get("tol_mm3", 0.5)))
        res = tj.check_trajectory(ck, tr, {k: lim_ for k in names for lim_ in [byn[k].get("range")] if lim_})
        M.append(("traj_duration_s", float(tr.t[-1]), "calculated", "trapezoid / S-curve / time-optimal blend under the stated limits"))
        M.append(("traj_peak_speed", float(np.abs(tr.qd).max()), "calculated", "peak joint speed of the generated trajectory (deg/s | mm/s)"))
        M.append(("traj_collision_free", 1.0 if res["verdict"] == "clear" else 0.0, "calculated", f"{src}; verdict {res['verdict']}, pair-interference above neutral baseline + tol along the joint-space path"))
        if "t_s" in res:
            M.append(("traj_first_collision_t_s", res["t_s"], "calculated", f"first colliding pose {res['first_pose']} pair {res['pair']}"))
    return M


# ------------------------------------------------------------------ MuJoCo path
def link_mass(solids_by_label, m, link, dens, default):
    """mass kg, COM m, inertia about COM kg m2 of a link (its solid + rigid attachments), densities g/cm3."""
    mass, com, rows = 0.0, np.zeros(3), []
    for l, ss in solids_by_label.items():
        if link_of(m, l) != link:
            continue
        rho = float(dens.get(l, default)) * 1e-6          # kg/mm3
        for s in ss:
            from build123d import CenterOf
            c = s.center(CenterOf.MASS)
            mk = float(s.volume) * rho
            rows.append((mk, np.array([c.X, c.Y, c.Z]), np.array(s.matrix_of_inertia, float) * rho))
            mass += mk
    if mass <= 0:
        return 0.0, np.zeros(3), np.zeros((3, 3))
    com = sum(mk * c for mk, c, _ in rows) / mass
    I = np.zeros((3, 3))
    for mk, c, Ic in rows:
        d = c - com
        I += Ic + mk * (float(d @ d) * np.eye(3) - np.outer(d, d))
    return mass, com / 1000, I * 1e-6


def mjcf(m, links, dens, default, payload=None):
    import xml.etree.ElementTree as ET
    root = ET.Element("mujoco")
    ET.SubElement(root, "option", timestep="0.001", gravity=f"0 0 {-9.80665}")
    wb, act, eq = ET.SubElement(root, "worldbody"), ET.SubElement(root, "actuator"), ET.SubElement(root, "equality")
    byc = {j["child"]: j for j in m["joints"]}
    f = lambda a: " ".join(f"{float(x):.9g}" for x in a)   # noqa: E731
    org = {"world": np.zeros(3)}
    for j in m["joints"]:
        org[j["child"]] = np.array(j["origin"]) / 1000

    def add(parent_el, link, parent_org):
        j = byc[link]
        mine = org[link]
        b = ET.SubElement(parent_el, "body", name=link, pos=f(mine - parent_org))
        if j["type"] in ("revolute", "prismatic"):
            ET.SubElement(b, "joint", name=j["name"], type="hinge" if j["type"] == "revolute" else "slide", axis=f(j["axis"]), damping="0", armature="1e-6")
        mass, com, I = link_mass(links, m, link, dens, default)
        if payload and payload[0] == link:
            pm, pp = payload[1], np.array(payload[2]) / 1000
            com = (com * mass + pp * pm) / (mass + pm); mass += pm
        ET.SubElement(b, "inertial", pos=f(com - mine), mass=f"{max(mass, 1e-6):.9g}",
                      fullinertia=f((I[0, 0] + 1e-12, I[1, 1] + 1e-12, I[2, 2] + 1e-12, I[0, 1], I[0, 2], I[1, 2])))
        for c in [x["child"] for x in m["joints"] if x["type"] not in DEP and link_of(m, x["parent"]) == link]:
            add(b, c, mine)
    for j in m["joints"]:
        if j["type"] not in DEP and (j["parent"] == "world" or link_of(m, j["parent"]) == "world"):
            add(wb, j["child"], np.zeros(3))
    for j in m["joints"]:
        if j["type"] == "coupled":
            raise MechError("MuJoCo path does not support coupled-law joints (Geneva/cam/scotch/linear): use the kinematic metrics")
        if j["type"] in DEP:       # q_child = -/+ ratio * q_driver
            c = (-1 if j["type"] == "gear" else 1) * j["ratio"] * (1e-3 * 180 / math.pi if j["type"] == "rack" else 1.0)   # rack: mm/deg -> m/rad
            ET.SubElement(eq, "joint", joint1=j["name"], joint2=j["of"], polycoef=f([0, c, 0, 0, 0]))
    for lp in m["loops"]:
        la, lb = link_of(m, lp["a"]), link_of(m, lp["b"])
        ET.SubElement(eq, "connect", body1=la, body2=lb, anchor=f(np.array(lp["point"]) / 1000 - org[la]))
    return ET.tostring(root, encoding="unicode")


def dynamic(m, links, case, dens, default, lo, hi):
    import mujoco
    drive = m["drive"]["joint"]
    jd = next(j for j in m["joints"] if j["name"] == drive)
    pay = None
    if case.get("payload_kg"):
        oj = case.get("output") or drive
        ch = next(j["child"] for j in m["joints"] if j["name"] == oj)
        tr = case.get("track") or {}
        pay = (link_of(m, tr.get("label") or ch), float(case["payload_kg"]), tr.get("point") or list(_bbox_centre(links, tr.get("label") or ch)))
    model = mujoco.MjModel.from_xml_string(mjcf(m, links, dens, default, pay))
    f = math.pi / 180 if jd["type"] == "revolute" else 1e-3
    d = mujoco.MjData(model)
    mujoco.mj_forward(model, d)
    jid = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, drive)
    adr = model.jnt_dofadr[jid]
    Mf = np.zeros((model.nv, model.nv)); mujoco.mj_fullM(model, Mf, d.qM)
    Ieff = max(float(Mf[adr, adr]), 1e-9)
    w = 2 * math.pi * 6.0                        # 6 Hz servo, critically damped (harness-fixed)
    kp, kv = Ieff * w * w, 2 * Ieff * w
    import xml.etree.ElementTree as ET
    root = ET.fromstring(mjcf(m, links, dens, default, pay))
    a = ET.SubElement(root.find("actuator"), "position", joint=drive, kp=f"{kp:.9g}", kv=f"{kv:.9g}")
    if case.get("torque_limit_nm"):
        a.set("forcelimited", "true"); a.set("forcerange", f"{-float(case['torque_limit_nm'])} {float(case['torque_limit_nm'])}")
    model = mujoco.MjModel.from_xml_string(ET.tostring(root, encoding="unicode"))
    d = mujoco.MjData(model)
    T = float(case.get("time_s", 1.0))
    q0, q1 = lo * f, hi * f
    d.qpos[model.jnt_qposadr[mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, drive)]] = q0
    mujoco.mj_forward(model, d)
    peak, t_done, n = 0.0, float("nan"), int(3 * T / model.opt.timestep)
    for i in range(n):
        s = min(1.0, i * model.opt.timestep / T)
        d.ctrl[0] = q0 + (q1 - q0) * (3 * s * s - 2 * s ** 3)
        mujoco.mj_step(model, d)
        peak = max(peak, abs(float(d.actuator_force[0])))
        q = d.qpos[model.jnt_qposadr[mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, drive)]]
        if t_done != t_done and abs(q - q1) <= 0.02 * abs(q1 - q0):
            t_done = (i + 1) * model.opt.timestep
        elif t_done == t_done and abs(q - q1) > 0.02 * abs(q1 - q0):
            t_done = float("nan")
    return {"peak": peak, "time": t_done}


# ------------------------------------------------------------------ URDF + CLI
def write_urdf(m, links, out_dir, dens=None, default=1.24):
    """URDF of the open-chain part of MECH (loop closures and gear/belt couplings are not URDF-expressible: listed as comments)."""
    import xml.etree.ElementTree as ET
    from .robot import _fmt
    out = Path(out_dir); (out / "meshes").mkdir(parents=True, exist_ok=True)
    byc = {j["child"]: j for j in m["joints"]}
    org = {"world": np.zeros(3)}
    for j in m["joints"]:
        org[j["child"]] = np.array(j["origin"]) / 1000
    root = ET.Element("robot", name="mechanism")
    names = ["world"] + [j["child"] for j in m["joints"]]
    from build123d import Compound, export_stl
    for ln in names:
        el = ET.SubElement(root, "link", name=ln)
        mass, com, I = link_mass(links, m, ln, dens or {}, default)
        if mass > 0:
            ine = ET.SubElement(el, "inertial"); ET.SubElement(ine, "origin", xyz=_fmt(com - org[ln]), rpy="0 0 0"); ET.SubElement(ine, "mass", value=_fmt(mass))
            ET.SubElement(ine, "inertia", ixx=_fmt(I[0, 0]), iyy=_fmt(I[1, 1]), izz=_fmt(I[2, 2]), ixy=_fmt(I[0, 1]), ixz=_fmt(I[0, 2]), iyz=_fmt(I[1, 2]))
        ss = [s for l, v in links.items() if link_of(m, l) == ln for s in v]
        if ss:
            export_stl(Compound(ss), str(out / "meshes" / f"{ln}.stl"))
            for tag in ("visual", "collision"):
                e = ET.SubElement(el, tag)
                ET.SubElement(e, "origin", xyz=_fmt(-org[ln]), rpy="0 0 0")
                ET.SubElement(ET.SubElement(e, "geometry"), "mesh", filename=f"meshes/{ln}.stl", scale="0.001 0.001 0.001")
    for j in m["joints"]:
        if j["type"] in DEP:
            root.append(ET.Comment(f" {j['type']} coupling {j['name']}: {j['child']} = " + (f"law {j['law']}" if j["type"] == "coupled" else f"{'-' if j['type']=='gear' else ''}{j['ratio']:.6g} x {j['of']}") + " (not expressible in URDF) "))
            continue
        pl = link_of(m, j["parent"]) if j["parent"] != "world" else "world"
        el = ET.SubElement(root, "joint", name=j["name"], type=j["type"])
        ET.SubElement(el, "parent", link=pl); ET.SubElement(el, "child", link=j["child"])
        ET.SubElement(el, "origin", xyz=_fmt(org[j["child"]] - org[pl]), rpy="0 0 0")
        ET.SubElement(el, "axis", xyz=_fmt(j["axis"]))
        f = math.pi / 180 if j["type"] == "revolute" else 1e-3
        ET.SubElement(el, "limit", lower=_fmt(j["range"][0] * f), upper=_fmt(j["range"][1] * f), effort="0", velocity="1")
    for lp in m["loops"]:
        root.append(ET.Comment(f" closed loop between {lp['a']} and {lp['b']} at {lp['point']} mm (not expressible in URDF) "))
    ET.indent(root)
    (out / "mechanism.urdf").write_text('<?xml version="1.0"?>\n' + ET.tostring(root, encoding="unicode") + "\n")
    return str(out / "mechanism.urdf")


def run_isolated(step, mech, case, densities=None, default_density=1.24, timeout=240):
    """Run one case in a subprocess (booleans/OCC cannot take the caller down) -> [(metric, value, evidence, source)]."""
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        (td / "mech.json").write_text(json.dumps(mech)); (td / "case.json").write_text(json.dumps(case))
        (td / "dens.json").write_text(json.dumps({"default": default_density, "parts": densities or {}}))
        try:
            p = subprocess.run([sys.executable, "-m", "oresme.tools.mechanism", str(step), str(td / "mech.json"), str(td / "case.json"),
                                str(td / "out.json"), str(td / "dens.json")], capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            raise MechError(f"motion sweep exceeded {timeout}s")
        if not (td / "out.json").exists():
            raise MechError((p.stderr or p.stdout).strip()[-800:] or "motion worker failed")
        d = json.loads((td / "out.json").read_text())
    if "error" in d:
        raise MechError(d["error"])
    return [tuple(x) for x in d["metrics"]]


if __name__ == "__main__":
    step, mj, cj, oj = sys.argv[1:5]
    dj = json.loads(Path(sys.argv[5]).read_text()) if len(sys.argv) > 5 else {"default": 1.24, "parts": {}}
    try:
        mm = json.loads(Path(mj).read_text())
        Path(oj).write_text(json.dumps({"metrics": run_case(step, mm, json.loads(Path(cj).read_text()), dj["parts"], dj["default"])}))
    except Exception as e:
        Path(oj).write_text(json.dumps({"error": f"{type(e).__name__}: {e}"[:800]}))
