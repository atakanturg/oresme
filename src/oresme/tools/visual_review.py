"""Objective visual / proportion review of a built model (STEP or GLB). Z is up. No GPU needed for the metrics: surfaces are
area-sampled and splatted into orthographic ID buffers (numpy). Renders for the contact sheet reuse tools/preview.py in a subprocess.

This is a human-likeness / APPEARANCE check driven by an object-class canon table. It is NOT a safety, strength or function check.

    python -m oresme.tools.visual_review model.step [out_dir]   -> prints JSON, writes out_dir/visual_review.json (+ contact sheet)
Report: {"class", "metrics", "findings":[{id, severity ok|info|warn|fail, metric, value, expected, dev, msg}], "gate", ...}"""
from __future__ import annotations

import fnmatch
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

RES = 480
WARN_DEV, FAIL_DEV = 0.25, 0.50     # default relative deviation from canon


# ------------------------------------------------------------------------------------------------------------------ loading
def load_parts(path: str | Path) -> list[dict]:
    """[{name, verts(Nx3), tris(Mx3)}] from STEP (per solid) or GLB/STL (per geometry)."""
    p = Path(path)
    if p.suffix.lower() in (".step", ".stp"):
        from oresme.tools.multimat import solid_meshes
        return [{"name": n, "verts": np.array(v, float).reshape(-1, 3), "tris": np.array(t, int).reshape(-1, 3)} for n, v, t in solid_meshes(p)]
    import trimesh
    sc = trimesh.load(str(p), force="scene")
    out = []
    for n, g in sc.geometry.items():
        if hasattr(g, "faces") and len(g.faces):
            out.append({"name": str(n), "verts": np.asarray(g.vertices, float), "tris": np.asarray(g.faces, int)})
    return out


def _sample(part: dict, n: int, rng) -> np.ndarray:
    v, t = part["verts"], part["tris"]
    a, b, c = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
    area = np.linalg.norm(np.cross(b - a, c - a), axis=1)
    if area.sum() <= 0:
        return v
    idx = rng.choice(len(t), size=n, p=area / area.sum())
    r1, r2 = rng.random(n), rng.random(n)
    s = np.sqrt(r1)[:, None]
    return a[idx] * (1 - s) + b[idx] * (s * (1 - r2)[:, None]) + c[idx] * (s * r2[:, None])


def sample_cloud(parts: list[dict], total: int = 700_000, seed: int = 0) -> list[np.ndarray]:
    rng = np.random.default_rng(seed)
    areas = []
    for p in parts:
        v, t = p["verts"], p["tris"]
        areas.append(0.5 * np.linalg.norm(np.cross(v[t[:, 1]] - v[t[:, 0]], v[t[:, 2]] - v[t[:, 0]]), axis=1).sum() if len(t) else 0.0)
    tot = sum(areas) or 1.0
    return [_sample(p, max(200, int(total * a / tot)), rng) if len(p["tris"]) else p["verts"] for p, a in zip(parts, areas)]


# ------------------------------------------------------------------------------------------------------------------ ID buffers
_DIRS = {"front": (0, 2, 1), "side": (1, 2, 0), "top": (0, 1, 2)}      # (u axis, v axis, depth axis) over (fwd/lat resolved later)


def id_buffer(clouds: list[np.ndarray], right: np.ndarray, up: np.ndarray, fwd: np.ndarray, res: int = RES, lo=None, hi=None):
    """Orthographic z-buffer with point splatting; looking along -fwd (camera at +fwd). Returns (ids HxW int, px_mm)."""
    pts = np.vstack(clouds)
    pid = np.concatenate([np.full(len(c), i) for i, c in enumerate(clouds)])
    u, v, d = pts @ right, pts @ up, pts @ fwd
    u0, v0 = (u.min(), v.min()) if lo is None else lo
    span = max(u.max() - u0, v.max() - v0, 1e-6) if hi is None else hi
    s = (res - 4) / span
    iu, iv = ((u - u0) * s + 2).astype(int), ((v - v0) * s + 2).astype(int)
    from scipy.ndimage import maximum_filter
    depth = np.full((res, res), -np.inf)
    for du in (0, 1):
        for dv in (0, 1):
            np.maximum.at(depth, (np.clip(iv + dv, 0, res - 1), np.clip(iu + du, 0, res - 1)), d)
    front = maximum_filter(depth, size=3)          # closes sampling holes so hidden parts cannot leak through the nearest surface
    eps = 0.01 * float(np.linalg.norm(pts.max(0) - pts.min(0)))
    ids = np.full((res, res), -1, int)
    order = np.argsort(d)               # far -> near; later writes win
    for du in (0, 1):
        for dv in (0, 1):
            y, x = np.clip(iv[order] + dv, 0, res - 1), np.clip(iu[order] + du, 0, res - 1)
            keep = d[order] >= front[y, x] - eps
            ids[y[keep], x[keep]] = pid[order][keep]
    return ids[::-1], 1.0 / s           # row 0 = top


def _axes(lat: int, fwd: int):
    e = np.eye(3)
    return e[lat], e[2], e[fwd]


def detect_lateral(parts: list[dict]) -> tuple[int, int]:
    """(lateral axis, forward axis): the axis separating left_/right_ named parts, else Y lateral (ROS-style X forward)."""
    best = None
    for ax in (0, 1):
        L = [p["verts"][:, ax].mean() for p in parts if "left" in p["name"].lower() or p["name"].lower().endswith("_l")]
        R = [p["verts"][:, ax].mean() for p in parts if "right" in p["name"].lower() or p["name"].lower().endswith("_r")]
        if L and R:
            gap = abs(np.mean(L) - np.mean(R))
            if best is None or gap > best[0]:
                best = (gap, ax)
    lat = best[1] if best else 1
    return lat, 1 - lat


# ------------------------------------------------------------------------------------------------------------------ metrics
def _row_profile(mask: np.ndarray, px: float) -> np.ndarray:
    return mask.sum(1) * px


def silhouette_metrics(mask: np.ndarray, px: float, sym: bool) -> dict:
    ys, xs = np.nonzero(mask)
    if not len(ys):
        return {}
    h, w = ys.max() - ys.min() + 1, xs.max() - xs.min() + 1
    m = mask[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    out = {"fill_ratio": round(float(m.mean()), 3), "aspect_w_over_h": round(float(w / h), 3), "width_mm": round(float(w * px), 1), "height_mm": round(float(h * px), 1)}
    if sym:
        f = m[:, ::-1]
        out["lr_symmetry_error"] = round(float((m ^ f).sum() / max((m | f).sum(), 1)), 3)
    return out


def pinch_ratio(profile: np.ndarray) -> tuple[float, int]:
    """Thinnest neck/waist: min over interior local minima of width / min(max width above, max width below). 1.0 = no pinch."""
    p = np.convolve(profile, np.ones(5) / 5, mode="same")
    nz = np.nonzero(p > 0)[0]
    if len(nz) < 20:
        return 1.0, -1
    lo, hi = nz[0] + int(0.04 * len(nz)), nz[-1] - int(0.04 * len(nz))
    best, at = 1.0, -1
    for i in range(lo + 3, hi - 3):
        if p[i] <= p[i - 3:i + 4].min() and p[i] > 0:
            r = p[i] / max(min(p[lo:i].max(), p[i:hi].max()), 1e-9)
            if r < best:
                best, at = float(r), i
    return round(best, 3), at


def _bbox(p):
    return p["verts"].min(0), p["verts"].max(0)


def _find(parts, *pats, exclude=()):
    out = []
    for p in parts:
        n = p["name"].lower()
        if any(fnmatch.fnmatch(n, q) for q in pats) and not any(fnmatch.fnmatch(n, q) for q in exclude):
            out.append(p)
    return out


def _ext(ps, ax):
    if not ps:
        return None
    lo = min(p["verts"][:, ax].min() for p in ps)
    hi = max(p["verts"][:, ax].max() for p in ps)
    return float(hi - lo)


def _ctr(ps, ax):
    return float(np.mean([(p["verts"][:, ax].min() + p["verts"][:, ax].max()) / 2 for p in ps])) if ps else None


def _mid_width(ps, band=(0.35, 0.65)):
    """Mean horizontal extent of the middle band of a (roughly vertical) limb, from its vertices."""
    if not ps:
        return None
    v = np.vstack([p["verts"] for p in ps])
    z0, z1 = v[:, 2].min(), v[:, 2].max()
    m = v[(v[:, 2] >= z0 + band[0] * (z1 - z0)) & (v[:, 2] <= z0 + band[1] * (z1 - z0))]
    if len(m) < 3:
        m = v
    return float(np.mean([np.ptp(m[:, 0]), np.ptp(m[:, 1])]))


def _both_sides(parts, pat, lat, fn):
    vals = [fn(_find(parts, f"left_{pat}")), fn(_find(parts, f"right_{pat}"))]
    vals = [x for x in vals if x]
    return float(np.mean(vals)) if vals else None


# ------------------------------------------------------------------------------------------------------------------ canon table
# Each check: id, description, fn(parts, ctx)->measured (mm or ratio), expected(ctx)->canon, optional (warn, fail) tolerance override.
# ctx: H (overall height), lat, fwd, plus per-class helpers.  Humanoid values come from tools/organic.CANON (fractions of height H).
def _humanoid_checks():
    from oresme.tools.organic import CANON as C
    hd = lambda P, c: _find(P, "head", "head_skull*", "head_shell*")
    legC = lambda P, c, n: _both_sides(P, n, c["lat"], lambda ps: _ctr(ps, c["lat"]))
    def sep(P, c, pat):
        a, b = _ctr(_find(P, f"left_{pat}"), c["lat"]), _ctr(_find(P, f"right_{pat}"), c["lat"])
        return abs(a - b) if a is not None and b is not None else None
    torso = lambda P: _find(P, "torso*", "chest*", "trunk*")
    return [
        ("head_height", "head height vs H/7.5", lambda P, c: _ext(hd(P, c), 2), lambda c: C["head"] * c["H"], None),
        ("head_width_over_height", "head width / height", lambda P, c: (_ext(hd(P, c), c["lat"]) / _ext(hd(P, c), 2)) if hd(P, c) else None, lambda c: 0.67, (0.30, 0.55)),
        ("neck_width", "neck width (thinnest horizontal extent)", lambda P, c: _mid_width(_find(P, "neck", "neck_*", exclude=("act_*",))), lambda c: C["neck_d"] * c["H"], (0.35, 0.80)),
        ("shoulder_width", "between shoulder-link centres", lambda P, c: sep(P, c, "shoulder_link*"), lambda c: C["shoulder_width"] * c["H"], None),
        ("hip_width", "between thigh centres", lambda P, c: sep(P, c, "thigh*"), lambda c: C["hip_width"] * c["H"], None),
        ("chest_width", "torso lateral extent", lambda P, c: _ext(torso(P), c["lat"]), lambda c: C["chest_width"] * c["H"], (0.30, 0.60)),
        ("chest_depth", "torso fore-aft extent", lambda P, c: _ext(torso(P), c["fwd"]), lambda c: C["chest_depth"] * c["H"], (0.30, 0.60)),
        ("torso_width_over_depth", "torso slab-ness (human ~1.5)", lambda P, c: (_ext(torso(P), c["lat"]) / _ext(torso(P), c["fwd"])) if torso(P) else None, lambda c: 1.5, (0.30, 0.60)),
        ("thigh_length", "thigh length", lambda P, c: _both_sides(P, "thigh*", c["lat"], lambda ps: _ext(ps, 2)), lambda c: C["thigh"] * c["H"], None),
        ("shank_length", "shank length", lambda P, c: _both_sides(P, "shank*", c["lat"], lambda ps: _ext(ps, 2)), lambda c: C["shank"] * c["H"], None),
        ("thigh_diameter", "mid-thigh diameter", lambda P, c: _both_sides(P, "thigh*", c["lat"], _mid_width), lambda c: C["thigh_d"] * c["H"], (0.35, 0.80)),
        ("calf_diameter", "mid-shank diameter", lambda P, c: _both_sides(P, "shank*", c["lat"], _mid_width), lambda c: C["calf_d"] * c["H"], (0.35, 0.80)),
        ("foot_length", "foot length", lambda P, c: _both_sides(P, "foot", c["lat"], lambda ps: _ext(ps, c["fwd"])) or _both_sides(P, "*_foot", c["lat"], lambda ps: _ext(ps, c["fwd"])), lambda c: C["foot_length"] * c["H"], None),
        ("foot_width", "foot (sole) width: flipper check", lambda P, c: _both_sides(P, "*foot*", c["lat"], lambda ps: _ext(ps, c["lat"])), lambda c: C["foot_width"] * c["H"], (0.60, 1.00)),
        ("stance_over_hip", "foot-centre separation / hip separation", lambda P, c: (sep(P, c, "foot*") or sep(P, c, "*foot")) / sep(P, c, "thigh*") if sep(P, c, "thigh*") and (sep(P, c, "foot*") or sep(P, c, "*foot")) else None, lambda c: 1.0, (0.25, 0.5)),
        ("uarm_over_farm", "upper-arm : forearm length", lambda P, c: (_both_sides(P, "uarm*", c["lat"], lambda ps: _ext(ps, 2)) / _both_sides(P, "farm*", c["lat"], lambda ps: _ext(ps, 2))) if _find(P, "left_uarm*", "left_farm*") else None, lambda c: 0.186 / 0.146, (0.30, 0.60)),
    ]


def _hand_checks():
    def fl(P, f):
        ph = _find(P, f"{f}_*phalanx") or _find(P, f"{f}_*phalanx*")
        if not ph:
            return None
        v = np.vstack([p["verts"] for p in ph])
        return float(np.linalg.norm(v.max(0) - v.min(0)))
    def seg(P, f, k):
        ps = _find(P, f"{f}_{k}_phalanx")
        return _ext(ps, 2) if ps else None
    def seg_frac(f, k):
        def fn(P, c):
            tot = sum(seg(P, f, s) or 0 for s in ("proximal", "middle", "distal"))
            s = seg(P, f, k)
            return s / tot if s and tot else None
        return fn
    rows = [(f"{f}_over_middle", f"{f} finger length / middle finger", (lambda f: lambda P, c: (fl(P, f) / fl(P, "middle")) if fl(P, f) and fl(P, "middle") else None)(f),
             (lambda r: lambda c: r)(r), None) for f, r in (("index", 0.91), ("ring", 0.92), ("pinky", 0.72))]
    rows += [(f"index_{k}_fraction", f"index {k} phalanx share of finger", seg_frac("index", k), (lambda r: lambda c: r)(r), (0.30, 0.55))
             for k, r in (("proximal", 0.45), ("middle", 0.30), ("distal", 0.25))]
    rows += [
        ("finger_over_palm", "middle finger / palm length", lambda P, c: (fl(P, "middle") / _ext(_find(P, "palm"), 2)) if fl(P, "middle") and _find(P, "palm") else None, lambda c: 0.85, (0.25, 0.5)),
        ("finger_width_over_length", "middle finger thickness / length", lambda P, c: (np.mean([_ext(_find(P, "middle_*phalanx"), 0), _ext(_find(P, "middle_*phalanx"), 1)]) / fl(P, "middle")) if fl(P, "middle") else None, lambda c: 0.2, (0.45, 0.8)),
        ("forearm_over_hand", "forearm length / hand length (human ~1.35)", lambda P, c: (_ext(_find(P, "forearm*"), 2) / (max(p["verts"][:, 2].max() for p in P if "phalanx" in p["name"].lower()) - min(p["verts"][:, 2].min() for p in P if "carpus" in p["name"].lower() or p["name"].lower() == "palm")))
         if _find(P, "forearm*") and _find(P, "carpus", "palm") else None, lambda c: 1.35, (0.25, 0.5)),
    ]
    return rows


def _head_checks():
    skull = lambda P: _find(P, "cranium*", "face_plate", "jaw", "head")
    def eye_c(P, ax):
        e = _find(P, "eye_*_eyeball")
        return _ctr(e, ax) if e else None
    return [
        ("head_height_over_width", "head height / width (human ~1.5)", lambda P, c: _ext(skull(P), 2) / _ext(skull(P), c["lat"]) if skull(P) else None, lambda c: 1.5, (0.25, 0.50)),
        ("head_depth_over_width", "head depth / width (human ~1.2)", lambda P, c: _ext(skull(P), c["fwd"]) / _ext(skull(P), c["lat"]) if skull(P) else None, lambda c: 1.2, (0.25, 0.50)),
        ("eye_line_height", "eye line at fraction of head height (human ~0.5)", lambda P, c: ((eye_c(P, 2) - min(p["verts"][:, 2].min() for p in skull(P))) / _ext(skull(P), 2)) if eye_c(P, 2) is not None and skull(P) else None, lambda c: 0.5, (0.25, 0.5)),
        ("eye_separation", "eye separation / head width (human ~0.42)", lambda P, c: (abs(_ctr(_find(P, "eye_l_eyeball"), c["lat"]) - _ctr(_find(P, "eye_r_eyeball"), c["lat"])) / _ext(skull(P), c["lat"])) if _find(P, "eye_l_eyeball") and _find(P, "eye_r_eyeball") else None, lambda c: 0.42, (0.30, 0.6)),
    ]


def _lamp_checks():
    return [
        ("base_over_height", "base footprint / overall height (tip-over look)", lambda P, c: max(_ext(_find(P, "base*"), 0), _ext(_find(P, "base*"), 1)) / c["H"] if _find(P, "base*") else None, lambda c: 0.3, (0.5, 0.9)),
        ("shade_over_height", "shade diameter / height", lambda P, c: max(_ext(_find(P, "shade*", "bulb*"), 0), _ext(_find(P, "shade*", "bulb*"), 1)) / c["H"] if _find(P, "shade*", "bulb*") else None, lambda c: 0.35, (0.6, 1.0)),
    ]


def _arm_checks():
    return [("uarm_over_farm", "upper-arm : forearm length", lambda P, c: (_ext(_find(P, "*uarm*", "*upper_arm*"), 2) / _ext(_find(P, "*farm*", "*forearm*"), 2)) if _find(P, "*uarm*", "*upper_arm*") and _find(P, "*farm*", "*forearm*") else None, lambda c: 0.186 / 0.146, (0.30, 0.60))]


CLASS_TABLE = {   # class -> (detector(names)->bool, checks factory). Order matters: first match wins.
    "humanoid": (lambda n: any("thigh" in x for x in n) and any("shank" in x for x in n) and any(x == "head" or x.startswith("head") for x in n), _humanoid_checks),
    "hand": (lambda n: sum("phalanx" in x for x in n) >= 8, _hand_checks),
    "head": (lambda n: any(x.startswith("eye_") for x in n) and any("cranium" in x or "face_plate" in x for x in n), _head_checks),
    "lamp": (lambda n: any("shade" in x for x in n) and any(x.startswith("base") for x in n), _lamp_checks),
    "arm": (lambda n: any("uarm" in x or "upper_arm" in x for x in n) and any("farm" in x or "forearm" in x for x in n), _arm_checks),
}


SYMMETRIC_CLASSES = ("humanoid", "head")
BLOCKING_CLASSES = ("humanoid", "hand", "head", "lamp")      # 'arm' (upper:fore ratio) is advisory only: industrial arms legitimately differ


def detect_class(parts: list[dict]) -> str | None:
    names = [p["name"].lower() for p in parts]
    for k, (det, _) in CLASS_TABLE.items():
        if det(names):
            return k
    return None


def canon_findings(parts: list[dict], cls: str, ctx: dict) -> list[dict]:
    out = []
    for cid, desc, meas, exp, tol in CLASS_TABLE[cls][1]():
        try:
            m, e = meas(parts, ctx), exp(ctx)
        except Exception:
            m, e = None, None
        if m is None or not e:
            continue
        dev = float(m / e - 1)
        w, f = tol or (WARN_DEV, FAIL_DEV)
        sev = "fail" if abs(dev) > f else "warn" if abs(dev) > w else "ok"
        out.append({"id": cid, "severity": sev, "metric": desc, "value": round(float(m), 3), "expected": round(float(e), 3), "dev": round(dev, 3),
                    "msg": f"{desc}: {m:.3g} vs canon {e:.3g} ({dev:+.0%})"})
    return out


# ------------------------------------------------------------------------------------------------------------------ structure
def contact_components(clouds: list[np.ndarray], tol: float) -> list[list[int]]:
    from scipy.spatial import cKDTree
    n = len(clouds)
    sub = [c[:: max(1, len(c) // 1500)] for c in clouds]
    boxes = [(c.min(0) - tol, c.max(0) + tol) for c in sub]
    trees = [cKDTree(c) for c in sub]
    par = list(range(n))
    def find(x):
        while par[x] != x:
            par[x] = par[par[x]]
            x = par[x]
        return x
    for i in range(n):
        for j in range(i + 1, n):
            if find(i) == find(j) or (boxes[i][0] > boxes[j][1]).any() or (boxes[j][0] > boxes[i][1]).any():
                continue
            if trees[i].query(sub[j], k=1, distance_upper_bound=tol)[0].min() <= tol:
                par[find(i)] = find(j)
    comps: dict[int, list[int]] = {}
    for i in range(n):
        comps.setdefault(find(i), []).append(i)
    return sorted(comps.values(), key=len, reverse=True)


def review(path: str | Path, out_dir: str | Path | None = None, cls: str | None = None, render: bool = False, parts: list[dict] | None = None) -> dict:
    parts = parts if parts is not None else load_parts(path)
    if not parts:
        return {"error": "no geometry", "gate": "pass", "findings": []}
    lat, fwd = detect_lateral(parts)
    allv = np.vstack([p["verts"] for p in parts])
    lo, hi = allv.min(0), allv.max(0)
    diag = float(np.linalg.norm(hi - lo))
    H = float(hi[2] - lo[2])
    cls = cls or detect_class(parts)
    clouds = sample_cloud(parts)
    findings: list[dict] = []
    metrics: dict = {"bbox_mm": [round(float(x), 1) for x in hi - lo], "height_mm": round(H, 1), "n_parts": len(parts), "lateral_axis": "xyz"[lat], "forward_axis": "xyz"[fwd]}

    # silhouettes (shared scale per view) + per-part visibility over 6 ortho + 4 diagonal views
    r, u, f = _axes(lat, fwd)
    views = {"front": (r, u, f), "side": (f, u, -r), "top": (r, f, u)}
    vis = np.zeros(len(parts), int)
    prof = None
    for name, (rr, uu, ff) in views.items():
        ids, px = id_buffer(clouds, rr, uu, ff)
        mask = ids >= 0
        metrics[name] = silhouette_metrics(mask, px, sym=name in ("front", "top"))
        vis += np.bincount(ids[mask], minlength=len(parts))
        if name == "front":
            prof = _row_profile(mask, px)
    for (rr, uu, ff) in [(-r, u, -f), (-f, u, r), (r, -u, -f), (r, f, -u)] + [((r + s * f) / 2 ** .5, u, (f - s * r) / 2 ** .5) for s in (1, -1)]:
        ids, _ = id_buffer(clouds, rr, uu, ff)
        vis += np.bincount(ids[ids >= 0], minlength=len(parts))
    hidden = [parts[i]["name"] for i in range(len(parts)) if vis[i] < 4]
    metrics["hidden_parts"] = hidden
    metrics["visible_part_fraction"] = round(1 - len(hidden) / len(parts), 3)
    if hidden and len(hidden) / len(parts) > 0.5:
        findings.append({"id": "occluded_parts", "severity": "info", "msg": f"{len(hidden)}/{len(parts)} parts never visible from 10 views (internal parts are normal for assemblies)"})

    fr = metrics["front"]
    if fr:
        if fr["fill_ratio"] < 0.3:
            findings.append({"id": "sparse_silhouette", "severity": "info", "value": fr["fill_ratio"], "msg": f"front silhouette fills {fr['fill_ratio']:.0%} of its bounding box (thin/spindly or very articulated)"})
        if fr.get("lr_symmetry_error", 0) > 0.25:
            findings.append({"id": "lr_asymmetry", "severity": "warn" if cls in SYMMETRIC_CLASSES else "info", "value": fr["lr_symmetry_error"], "msg": f"front silhouette left-right mismatch {fr['lr_symmetry_error']:.0%} (pose or design asymmetry)"})
    pr, at = pinch_ratio(prof) if prof is not None else (1.0, -1)
    metrics["pinch_ratio"] = pr
    if pr < 0.3:
        findings.append({"id": "pinch", "severity": "warn" if cls else "info", "value": pr, "msg": f"thinnest neck/waist is {pr:.0%} of the narrower neighbouring mass (front view)"})

    comps = contact_components(clouds, tol=max(1.0, 0.004 * diag))
    metrics["contact_components"] = len(comps)
    if len(comps) > 1:
        fl = [parts[i]["name"] for c in comps[1:] for i in c]
        metrics["floating_parts"] = fl
        findings.append({"id": "floating_parts", "severity": "warn" if len(fl) > 2 else "info", "value": len(fl),
                         "msg": f"{len(fl)} parts not touching the main body within {max(1.0, 0.004 * diag):.1f} mm: {fl[:6]}"})

    if cls:
        findings += canon_findings(parts, cls, {"H": H, "lat": lat, "fwd": fwd})
    nf = sum(f.get("severity") == "fail" for f in findings)
    nw = sum(f.get("severity") == "warn" for f in findings)
    canon = [f for f in findings if "dev" in f]
    worst = max((abs(f["dev"]) for f in canon), default=0.0)
    score = round(float(np.mean([min(abs(f["dev"]), 1.0) for f in canon])), 3) if canon else None
    rep = {"class": cls, "metrics": metrics, "findings": findings, "canon_score": score, "n_fail": nf, "n_warn": nw, "worst_dev": round(worst, 3),
           "scope": "appearance / human-likeness proportion check against an anthropometric or typical-form canon; NOT a safety, strength or function check"}
    rep["gate"] = gate_status(rep)
    if out_dir:
        o = Path(out_dir)
        o.mkdir(parents=True, exist_ok=True)
        (o / "visual_review.json").write_text(json.dumps(rep, indent=1))
        if render:
            rep["contact_sheet"] = contact_sheet(path, o, clouds, views)
    return rep


def gate_status(rep: dict, block_fails: int = 2, block_dev: float = 1.0) -> str:
    """'pass' | 'advisory' | 'block'. Only classes with a canon can block: >= block_fails canon FAILs or any deviation >= block_dev (2x / 0x)."""
    if rep.get("class") not in BLOCKING_CLASSES:
        return "advisory" if rep.get("n_fail") or rep.get("n_warn") else "pass"
    if rep["n_fail"] >= block_fails or rep.get("worst_dev", 0) >= block_dev:
        return "block"
    return "advisory" if rep["n_fail"] or rep["n_warn"] else "pass"


def render_text(rep: dict, limit: int = 8) -> str:
    fs = [f for f in rep["findings"] if f["severity"] in ("fail", "warn")]
    fs.sort(key=lambda f: -abs(f.get("dev", 0.3)))
    head = f"VISUAL REVIEW ({rep.get('class') or 'no canon class'}): gate={rep['gate']}, {rep['n_fail']} fail / {rep['n_warn']} warn. Appearance check only, not safety."
    return "\n".join([head] + [f"- [{f['severity']}] {f['msg']}" for f in fs[:limit]])


# ------------------------------------------------------------------------------------------------------------------ contact sheet
def contact_sheet(path, out_dir: Path, clouds, views, step_for_render: bool = True) -> str | None:
    """PNG montage: studio renders (iso/side/cut/exploded via preview.py subprocess) + grey ortho silhouettes. Best effort."""
    from PIL import Image
    tiles = []
    p = Path(path)
    if p.suffix.lower() in (".step", ".stp") and step_for_render:
        try:
            mats = p.with_name("materials.json")
            subprocess.run([sys.executable, str(Path(__file__).with_name("preview.py")), str(p.with_suffix(".stl")), str(out_dir / "vr"), str(p)]
                           + ([str(mats)] if mats.exists() else []), check=True, timeout=420, capture_output=True)
            tiles += [Image.open(f).convert("RGB") for f in sorted(out_dir.glob("vr_*.png"))]
        except Exception:
            pass
    for name, (rr, uu, ff) in views.items():
        ids, _ = id_buffer(clouds, rr, uu, ff)
        img = np.where(ids[..., None] >= 0, np.array([70, 80, 100], np.uint8), np.array([245, 245, 245], np.uint8)).astype(np.uint8)
        tiles.append(Image.fromarray(np.broadcast_to(img, (*ids.shape, 3)).copy()))
    if not tiles:
        return None
    t = 480
    cols = 3
    rows = -(-len(tiles) // cols)
    sheet = Image.new("RGB", (cols * t, rows * t), (255, 255, 255))
    for i, im in enumerate(tiles):
        im.thumbnail((t, t))
        sheet.paste(im, ((i % cols) * t + (t - im.width) // 2, (i // cols) * t + (t - im.height) // 2))
    out = out_dir / "contact_sheet.png"
    sheet.save(out)
    return str(out)


if __name__ == "__main__":
    a = sys.argv
    rep = review(a[1], a[2] if len(a) > 2 else None, render=len(a) > 2)
    print(json.dumps(rep, indent=1))
