"""Runs in a separate process: executes a build123d script and prints measurements as JSON.

The script must assign a build123d Shape to `result`. Args: script_path step_out_path density_g_cm3 [params_json]
The script sees a dict `P` of named design parameters (empty if none given).
"""
import json
import runpy
import sys
from pathlib import Path

script, step_out, density = sys.argv[1], sys.argv[2], float(sys.argv[3])
params = json.loads(sys.argv[4]) if len(sys.argv) > 4 else {}
motion = json.loads(sys.argv[5]) if len(sys.argv) > 5 else None
fixtures = json.loads(sys.argv[6]) if len(sys.argv) > 6 else []
FIX = {}
for fx in fixtures:        # harness-owned parts the design must fit; never part of the design's own measurements
    from build123d import Pos, import_step as _imp
    s = _imp(fx["step"])
    x, y, z = fx.get("pos", [0, 0, 0])
    s = Pos(x, y, z) * s
    s.label = fx["name"]
    FIX[fx["name"]] = s
from oresme.tools import assembly as A  # noqa: E402  (placement helpers + Assembly builder, exposed to the script as `A`)
ns = runpy.run_path(script, init_globals={"P": params, "FIXTURES": dict(FIX), "A": A})
shape = ns.get("result")
if shape is None:
    print(json.dumps({"error": "script did not define `result`"}))
    sys.exit(0)

from build123d import export_step  # noqa: E402

bb = shape.bounding_box()
vol = float(shape.volume)


def part_names(shape):
    sol = list(shape.solids())
    kids = list(getattr(shape, "children", []) or [])
    if len(kids) == len(sol) and kids:
        return [(k.label or f"s{i}") for i, k in enumerate(kids)]
    return [shape.label or "design"] if len(sol) == 1 else [f"s{i}" for i in range(len(sol))]


def mass_properties(shape, default_density, per_part):
    """Per-solid volume/mass/COM and the assembly COM + inertia tensor about the COM (g*mm^2), densities in g/cm3 (per-part override)."""
    import numpy as np
    sol, names = list(shape.solids()), part_names(shape)
    rows = []
    for s, n in zip(sol, names):
        rho = float(per_part.get(n, default_density)) * 1e-3          # g/mm3
        v = float(s.volume)
        c = s.center(CenterOf.MASS)
        I = np.array(s.matrix_of_inertia, float) * rho                # about its own COM
        rows.append((n, v, rho, np.array([c.X, c.Y, c.Z]), I))
    M = sum(v * r for _, v, r, _, _ in rows)
    com = sum(v * r * c for _, v, r, c, _ in rows) / M if M > 0 else np.zeros(3)
    It = np.zeros((3, 3))
    for _, v, r, c, I in rows:
        d = c - com
        It += I + v * r * (float(d @ d) * np.eye(3) - np.outer(d, d))
    return rows, M, com, It


from build123d import CenterOf  # noqa: E402
import os  # noqa: E402

_pd = json.loads(os.environ.get("ORESME_PART_DENSITY", "{}") or "{}")
rows, M, com, It = mass_properties(shape, density, _pd)
out = {
    "volume_mm3": vol,
    "mass_g": M,
    "com_x_mm": float(com[0]), "com_y_mm": float(com[1]), "com_z_mm": float(com[2]),
    "inertia_xx_g_mm2": float(It[0, 0]), "inertia_yy_g_mm2": float(It[1, 1]), "inertia_zz_g_mm2": float(It[2, 2]),
    "inertia_xy_g_mm2": float(It[0, 1]), "inertia_xz_g_mm2": float(It[0, 2]), "inertia_yz_g_mm2": float(It[1, 2]),
    "bbox_x_mm": bb.size.X,
    "bbox_y_mm": bb.size.Y,
    "bbox_z_mm": bb.size.Z,
    "solid_count": len(shape.solids()),
    "is_valid": 1.0 if shape.is_valid else 0.0,
}

def convexity_ratio(shape):
    """volume / convex-hull volume: ~1 for slabs and blocks, well below 1 for L-brackets, frames and cavities."""
    import numpy as np
    from scipy.spatial import ConvexHull
    v, _t = shape.tessellate(0.1)
    pts = np.array([[p.X, p.Y, p.Z] for p in v])
    return float(shape.volume) / float(ConvexHull(pts).volume)


def hole_diameters(shape):
    """Diameters of concave (hole-like) cylindrical faces, measured from the B-rep.
    A wall split into several faces by the kernel counts once (same axis line and radius)."""
    from build123d import GeomType
    holes = {}
    for f in shape.faces().filter_by(GeomType.CYLINDER):
        ax = f.axis_of_rotation
        d, o = ax.direction, ax.position
        p = f.vertices()[0].center()
        rel = p - o
        radial = rel - d * rel.dot(d)
        if radial.length < 1e-9 or f.normal_at(p).dot(radial) >= 0:
            continue  # convex (boss/pin), not a hole
        sign = 1 if (d.X, d.Y, d.Z) >= (0, 0, 0) else -1
        d = d * sign
        foot = o - d * o.dot(d)  # axis position projected to origin plane
        key = (round(d.X, 4), round(d.Y, 4), round(d.Z, 4),
               round(foot.X, 3), round(foot.Y, 3), round(foot.Z, 3), round(f.radius, 3))
        holes[key] = f.radius * 2
    return list(holes.values())


try:
    out["convexity_ratio"] = convexity_ratio(shape)
except Exception as e:
    sys.stderr.write(f"convexity skipped: {e}\n")
try:
    ds = hole_diameters(shape)
    out["hole_count"] = float(len(ds))
    out["min_hole_diameter_mm"] = min(ds) if ds else 0.0
    out["max_hole_diameter_mm"] = max(ds) if ds else 0.0
except Exception as e:  # feature metrics are best-effort; geometry metrics above remain valid
    sys.stderr.write(f"hole analysis skipped: {e}\n")

try:    # detail / realism heuristic (tools/detail.py): per-solid structure -> detail_* metrics + detail.json side file. A QUALITY HEURISTIC only.
    from oresme.tools import detail as _dt
    _names = part_names(shape)
    _parts = [_dt.analyze_solid(_s, _n, hole_diameters) for _s, _n in zip(shape.solids(), _names)]
    _nmat = len({round(r, 7) for _n, _v, r, _c, _I in rows})
    _sc = _dt.score_parts(_parts, _nmat)
    _sc.pop("detail_breakdown", None)
    out.update(_sc)
    Path(step_out).with_name("detail.json").write_text(json.dumps(_parts))
except Exception as e:
    sys.stderr.write(f"detail analysis skipped: {e}\n")

def gear_sweep(shape, m):
    """Rotate two meshing gears together through one full pitch of gear 1 and report interference and clearance.
    Gears are the two solids of `shape`, ordered by x (gear 1 = smaller x). Axes are parallel to Z through the given centres."""
    from build123d import Axis, Plane, Pos
    sol = sorted(shape.solids(), key=lambda s: s.bounding_box().center().X)
    if len(sol) != 2:
        return {"max_interference_mm3": float("nan"), "min_gap_mm": float("nan")}
    (c1, c2), (z1, z2) = m["centers"], m["teeth"]
    ax1 = Axis((c1[0], c1[1], 0), (0, 0, 1)); ax2 = Axis((c2[0], c2[1], 0), (0, 0, 1))
    pitch = 360.0 / z1
    worst, gap = 0.0, float("inf")
    for i in range(m.get("steps", 12)):
        th = pitch * i / m.get("steps", 12)
        a = sol[0].rotate(ax1, th)
        b = sol[1].rotate(ax2, -th * z1 / z2)
        try:
            inter = a.intersect(b)
            v = float(sum(x.volume for x in inter)) if inter else 0.0
        except Exception:
            v = float("nan")
        worst = max(worst, v) if v == v else float("nan")
        if v == 0.0:
            gap = min(gap, float(a.distance_to(b)))
        else:
            gap = 0.0
    return {"max_interference_mm3": worst, "min_gap_mm": gap if gap != float("inf") else float("nan")}


def assembly_metrics(shape, fixtures=()):
    """Pairwise fit of the solids of an assembly: overlap volume (interference) and, for non-overlapping pairs, the gap.
    Solids are named by their build123d label when the Compound's children carry one, else s0, s1, ..."""
    sol = list(shape.solids())
    kids = list(getattr(shape, "children", []) or [])
    names = [(k.label or f"s{i}") for i, k in enumerate(kids)] if len(kids) == len(sol) else [f"s{i}" for i in range(len(sol))]
    if len(sol) == 1 and fixtures:
        names = ["design"]
    for f in fixtures:      # fixtures join the pairwise check under their own names
        sol += list(f.solids()); names += [f.label or "fixture"] * len(f.solids())
    out, tot, gaps = {}, 0.0, []
    for i in range(len(sol)):
        for j in range(i + 1, len(sol)):
            try:
                inter = sol[i].intersect(sol[j])
                v = float(sum(x.volume for x in inter)) if inter else 0.0
            except Exception:
                v = float("nan")
            g = 0.0 if v != 0.0 else float(sol[i].distance_to(sol[j]))
            if names[i] == names[j]:
                continue          # solids of one fixture/part are not a "pair"
            ki, kg = f"pair_interference_mm3@{names[i]}|{names[j]}", f"pair_gap_mm@{names[i]}|{names[j]}"
            out[ki] = out.get(ki, 0.0) + (v if v == v else 0.0)      # several solids sharing a name: overlaps add, gaps take the minimum
            out[kg] = min(out.get(kg, g), g)
            tot += v if v == v else 0.0
            gaps.append(g)
    out["asm_interference_mm3"] = tot
    out["asm_min_gap_mm"] = min(gaps)
    return out


if not motion and (2 <= len(shape.solids()) <= 12 or FIX):
    try:
        out.update(assembly_metrics(shape, list(FIX.values())))
    except Exception as e:
        sys.stderr.write(f"assembly analysis skipped: {e}\n")

try:    # assembly intelligence: mate solve (cheap) and, when the script called plan_assembly(), the DFA metrics
    if A.REGISTRY:
        out.update(A.assembly_metrics(A.REGISTRY[-1]))
except Exception as e:
    sys.stderr.write(f"assembly intelligence metrics skipped: {e}\n")

if motion:
    try:
        out.update(gear_sweep(shape, motion))
    except Exception as e:
        sys.stderr.write(f"motion sweep failed: {e}\n")
        out.update({"max_interference_mm3": float("nan"), "min_gap_mm": float("nan")})
if len(rows) >= 2:
    for (n, v, r, c, I), solid in zip(rows, shape.solids()):
        out[f"part_volume_mm3@{n}"] = v
        out[f"part_mass_g@{n}"] = v * r
        sb = solid.bounding_box().size
        out[f"part_bbox_x_mm@{n}"] = float(sb.X)
        out[f"part_bbox_y_mm@{n}"] = float(sb.Y)
        out[f"part_bbox_z_mm@{n}"] = float(sb.Z)
try:    # side file for the harness: per-solid label, volume, density, COM (used to assign per-element materials in FEA/thermal)
    Path(step_out).with_name("parts.json").write_text(json.dumps(
        [{"label": n, "volume_mm3": v, "density_g_cm3": r * 1e3, "com": [float(x) for x in c]} for n, v, r, c, _ in rows]))
    _pc = json.loads(os.environ.get("ORESME_PART_COLOR", "{}") or "{}")
    if _pc:
        from build123d import Color
        kids = list(getattr(shape, "children", []) or [])
        if len(kids) == len(rows):
            for k, (n, *_r) in zip(kids, rows):
                if n in _pc:
                    k.color = Color(_pc[n])
except Exception as e:
    sys.stderr.write(f"parts side file skipped: {e}\n")
for _f in ("bom.json", "mech.json", "frame.json", "robot.json"):     # never leave a side file of an earlier run in a reused folder
    Path(step_out).with_name(_f).unlink(missing_ok=True)
try:    # assembly side files: BOM rows + validated mechanism model (labels must exist; errors are reported to the agent)
    if A.REGISTRY:
        Path(step_out).with_name("bom.json").write_text(json.dumps(A.REGISTRY[-1].bom()))
    _fm = sys.modules.get("oresme.tools.frames")      # a script that built solids with frames.frame_solid: keep its frame description for frame_check / cut list
    if _fm is not None and _fm.LAST:
        Path(step_out).with_name("frame.json").write_text(json.dumps(_fm.LAST[-1]))
    if ns.get("MECH") is not None:
        from oresme.tools.mechanism import MechError, validate_mech
        try:
            _mech = validate_mech(ns["MECH"], [n for n, *_r in rows] if len(rows) >= 1 else [])
        except MechError as e:
            print(json.dumps({"error": f"MECH invalid: {e}"})); sys.exit(0)
        Path(step_out).with_name("mech.json").write_text(json.dumps(_mech))
        out["mech_joint_count"] = float(len(_mech["joints"]))
        out["mech_loop_count"] = float(len(_mech["loops"]))
except Exception as e:
    sys.stderr.write(f"assembly side files skipped: {e}\n")
try:    # joint / articulation checks (tools/joints.py): pin engagement, fused joints, connectivity, finger proportions, motion sweep
    from oresme.tools import joints as _jt
    _mj = Path(step_out).with_name("mech.json")
    out.update(_jt.joint_metrics(shape, part_names(shape), json.loads(_mj.read_text()) if _mj.exists() else None))
except Exception as e:
    sys.stderr.write(f"joint analysis skipped: {e}\n")
# One-shot/raw CAD tasks can return a robot kinematic tree beside their geometry.
# The interactive agent normally writes this sidecar through set_robot; the raw
# arm has no separate tool call, so an explicit ROBOT variable is its equivalent.
if ns.get("ROBOT") is not None:
    try:
        from oresme.tools.robot import validate as validate_robot
        robot = validate_robot(ns["ROBOT"])
        Path(step_out).with_name("robot.json").write_text(json.dumps(robot, indent=2))
    except Exception as e:
        print(json.dumps({"error": f"ROBOT invalid: {type(e).__name__}: {e}"})); sys.exit(0)
export_step(shape, step_out)
print(json.dumps(out))
