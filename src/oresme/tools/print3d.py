"""3D-printability analysis of a built part (tessellated mesh): overhangs, bridges, bed contact, mesh health, thin
features, hole compensation, orientation search, and a time/filament ESTIMATOR.

Evidence: geometric measurements are CALCULATED (tessellation-limited); warp risk, hole compensation and time/filament
estimates are heuristics and are labelled ASSUMED. Real slicer numbers come from tools/slicer.py (SIMULATED).
Build direction `d` = the part-frame vector that points UP in the printer (layers stack along d)."""
from __future__ import annotations

import numpy as np

from oresme.harness.requirements import Evidence
from oresme.harness.validation import Measurement

NOZZLE = 0.4
WARP_COEF = {"PLA": 1.0, "PETG": 1.4, "ABS": 3.0, "ASA": 2.8, "TPU": 0.5, "PA12": 3.0, "PC": 3.5, "PA6-CF": 1.5, "PEEK": 4.0}   # relative shrink/warp tendency (assumed)
SHRINK = {"PLA": 0.003, "PETG": 0.004, "ABS": 0.008, "ASA": 0.007, "TPU": 0.004, "PA12": 0.015, "PC": 0.007, "PA6-CF": 0.003, "PEEK": 0.012}   # linear, typical (assumed)


def oriented(mesh, d):
    """Copy of mesh rotated so build direction d points +Z, resting on z=0 (xy centred)."""
    import trimesh
    d = np.asarray(d, float); d /= np.linalg.norm(d)
    m = mesh.copy()
    m.apply_transform(trimesh.geometry.align_vectors(d, [0, 0, 1]))
    lo, hi = m.bounds
    m.apply_translation([-(lo[0] + hi[0]) / 2, -(lo[1] + hi[1]) / 2, -lo[2]])
    return m


def _union(polys):
    from shapely.ops import unary_union
    return unary_union([p for p in polys if p is not None and not p.is_empty])


def _section_xy(mesh, z):
    """Cross-section of the mesh at height z as a shapely geometry (x,y)."""
    from shapely.geometry import Polygon
    sec = mesh.section(plane_origin=[0, 0, z], plane_normal=[0, 0, 1])
    if sec is None:
        return Polygon()
    T = np.eye(4); T[2, 3] = -z
    planar, _ = sec.to_planar(to_2D=T, check=False)
    try:
        return _union(list(planar.polygons_full))
    except ValueError:      # touching / coincident solids of an assembly can make nested loops unrecoverable: fall back to the filled outlines
        return _union([Polygon(c).buffer(0) for c in planar.polygons_closed if c is not None])


def mesh_health(mesh) -> list[Measurement]:
    ar = mesh.area_faces
    degenerate = int((ar < 1e-8).sum())
    u, cnt = np.unique(mesh.edges_sorted, axis=0, return_counts=True)
    nonmanifold = int((cnt > 2).sum())
    open_edges = int((cnt == 1).sum())
    ok = bool(mesh.is_watertight and mesh.is_winding_consistent and nonmanifold == 0 and mesh.volume > 0)
    s = "mesh topology (trimesh)"
    C = Evidence.CALCULATED
    return [Measurement("mesh_watertight", 1.0 if ok else 0.0, C, s), Measurement("degenerate_faces", float(degenerate), C, s),
            Measurement("nonmanifold_edges", float(nonmanifold), C, s), Measurement("open_edges", float(open_edges), C, s),
            Measurement("body_count", float(len(mesh.split(only_watertight=False))), C, s)]


def overhang_analysis(mesh, d, angle_deg: float = 45.0, max_rays: int = 1500) -> dict:
    """Overhang for build direction d. Faces whose normal points down steeper than angle_deg from vertical need support
    (the bed contact plane excluded). support_volume = projected area x free column below (ray cast to part/bed)."""
    m = oriented(mesh, d)
    nz = m.face_normals[:, 2]
    zc = m.triangles_center[:, 2]
    down = nz < -np.sin(np.radians(angle_deg))
    on_bed = (m.triangles[:, :, 2].max(axis=1) < 1e-3)
    sel = np.where(down & ~on_bed)[0]
    area = float(m.area_faces[sel].sum())
    vol = 0.0
    if len(sel):
        pick = sel if len(sel) <= max_rays else np.random.default_rng(0).choice(sel, max_rays, replace=False)
        org = m.triangles_center[pick] - m.face_normals[pick] * 1e-3
        org[:, 2] = np.minimum(org[:, 2], zc[pick] - 1e-3)
        dirs = np.tile([0, 0, -1.0], (len(pick), 1))
        loc, ri, _ = m.ray.intersects_location(org, dirs, multiple_hits=False)
        free = org[:, 2].copy()                  # distance to bed if nothing hit
        if len(ri):
            free[ri] = org[ri, 2] - loc[:, 2]
        proj = m.area_faces[pick] * np.abs(nz[pick])
        vol = float((proj * np.maximum(free, 0)).sum() * (m.area_faces[sel] * np.abs(nz[sel])).sum() / max(proj.sum(), 1e-12))
    return {"area": area, "fraction": float(area / max(m.area, 1e-9)), "support_volume": vol, "height": float(m.bounds[1][2]), "mesh": m}


def bridge_analysis(m, max_levels: int = 6) -> dict:
    """Longest unsupported horizontal span on an ALREADY ORIENTED mesh: for each flat downward ceiling, the part of the
    ceiling not backed by the cross-section 0.3 mm below it; span = short side of the minimum rotated rectangle of each
    unsupported region (the printer bridges along the short side). Cantilever arms are counted too (conservative)."""
    from shapely.geometry import Polygon
    flat = (m.face_normals[:, 2] < -0.985) & (m.triangles[:, :, 2].max(axis=1) > 0.2)
    idx = np.where(flat)[0]
    if not len(idx):
        return {"longest": 0.0, "regions": []}
    zs = np.round(m.triangles_center[idx, 2], 2)
    levels = {}
    for z in np.unique(zs):
        a = float(m.area_faces[idx[zs == z]].sum())
        levels[z] = a
    out, longest = [], 0.0
    for z in sorted(levels, key=levels.get, reverse=True)[:max_levels]:
        tri = m.triangles[idx[zs == z]][:, :, :2]
        ceil = _union([Polygon(t) for t in tri if Polygon(t).area > 1e-9]).buffer(1e-4)
        sup = _section_xy(m, z - 0.3).buffer(0.01)
        U = ceil.difference(sup)
        parts = [U] if U.geom_type == "Polygon" else list(getattr(U, "geoms", []))
        for p in parts:
            if p.area < 1.0:
                continue
            r = p.minimum_rotated_rectangle
            xs = list(r.exterior.coords)
            e = sorted(np.hypot(xs[i + 1][0] - xs[i][0], xs[i + 1][1] - xs[i][1]) for i in range(2))
            span = float(e[0])
            if span < 0.5:
                continue
            out.append({"z": float(z), "span": span, "length": float(e[1]), "area": float(p.area)})
            longest = max(longest, span)
    return {"longest": longest, "regions": out}


def bed_contact(m, tol: float = 0.05) -> dict:
    """First-layer footprint on an oriented mesh: area of faces lying on the bed and their convex-hull footprint."""
    from shapely.geometry import MultiPoint
    on = np.where((m.triangles[:, :, 2].max(axis=1) < tol) & (m.face_normals[:, 2] < -0.99))[0]
    area = float(m.area_faces[on].sum())
    hull = 0.0; longest = 0.0
    if len(on):
        pts = m.triangles[on][:, :, :2].reshape(-1, 2)
        h = MultiPoint([tuple(p) for p in pts]).convex_hull
        hull = float(h.area)
        if h.geom_type == "Polygon":
            c = np.array(h.exterior.coords)
            longest = float(max(np.linalg.norm(a - b) for a in c for b in c))
    return {"area": area, "hull_area": hull, "longest": longest}


def warp_risk(m, material: str = "PLA", bed: dict | None = None) -> dict:
    """ASSUMED heuristic 0..1: big flat first layers with tall thin bodies and shrink-prone materials warp/lift.
    risk = coef * (contact longest dim / 100 mm) * (1 + height/contact_dim/2) clipped, plus 0.15 if bed contact < 30 % of hull."""
    bc = bed_contact(m)
    coef = WARP_COEF.get(material, 1.0)
    L = max(bc["longest"], 1e-6)
    r = coef * (L / 100.0) * (1 + min(m.bounds[1][2] / L, 3) / 2) * 0.5
    if bc["area"] < 0.3 * max(bc["hull_area"], 1e-9):
        r += 0.15
    r = float(min(r, 1.0))
    lvl = "low" if r < 0.25 else "medium" if r < 0.55 else "high"
    return {"score": r, "level": lvl, "note": f"{material} coef {coef}; first layer longest dim {L:.0f} mm. Mitigate: brim, enclosure/heated bed, round corners, mouse ears"}


def _ray_dist(mesh, inward: bool, samples: int = 4000, seed: int = 0):
    """Distances to the opposite wall (inward) or the nearest facing wall across a gap (outward), anti-parallel hits only."""
    pts, fi = mesh.sample(samples, return_index=True, seed=seed)
    n = mesh.face_normals[fi]
    sgn = -1.0 if inward else 1.0
    org = pts + sgn * n * 1e-4
    loc, ri, ti = mesh.ray.intersects_location(org, sgn * n, multiple_hits=False)
    if not len(ri):
        return np.array([])
    d = np.linalg.norm(loc - org[ri], axis=1)
    ok = ((mesh.face_normals[ti] * n[ri]).sum(axis=1) < -0.9) & (d > 1e-3)
    return d[ok]


def thin_features(mesh, nozzle: float = NOZZLE, axes=("x", "y", "z")) -> dict:
    """min wall (p05 of anti-parallel inward ray hits), min gap between facing walls, smallest circular hole over the axes."""
    from oresme.tools.dfm import slice_holes
    w = _ray_dist(mesh, True)
    g = _ray_dist(mesh, False)
    holes = []
    for ax in axes:
        try:
            holes += [(ax, h[2]) for h in slice_holes(mesh, ax)]
        except Exception:
            pass
    return {"min_wall": float(np.percentile(w, 1)) if len(w) else float("nan"), "wall_p05": float(np.percentile(w, 5)) if len(w) else float("nan"),
            "min_gap": float(g.min()) if len(g) else float("nan"), "holes": holes,
            "min_hole": min((h[1] for h in holes), default=float("nan")),
            "min_feature": float(np.percentile(w, 1)) if len(w) else float("nan")}


def hole_compensation(d_cad: float, vertical: bool = True) -> float:
    """ASSUMED guidance: printed holes come out undersized ~2-4 % (grabcad guideline), floor 0.1 mm; horizontal holes sag ~0.1 mm more."""
    return round(float(np.clip(0.03 * d_cad, 0.1, 0.4)) + (0.0 if vertical else 0.1), 2)


def hole_guidance(holes, d) -> list[dict]:
    """holes: [(axis, diameter)] in part frame; d: build direction. Vertical = hole axis parallel to build direction."""
    d = np.asarray(d, float) / np.linalg.norm(d)
    out = []
    for ax, dia in holes:
        v = np.zeros(3); v["xyz".index(ax)] = 1
        vert = abs(float(v @ d)) > 0.95
        c = hole_compensation(dia, vert)
        out.append({"axis": ax, "d_cad": round(dia, 2), "vertical": vert, "print_as": round(dia + c, 2),
                    "note": "" if vert or dia <= 6 else "horizontal hole > 6 mm: teardrop/diamond top or it needs support"})
    return out


def estimate_print(mesh, d, layer_h: float = 0.2, infill: float = 0.15, walls: int = 3, density: float = 1.24, support_vol: float = 0.0,
                   flow_mm3_s: float = 3.0, line_w: float = 0.45) -> dict:
    """ASSUMED estimate (no slicer): shells + sparse infill + 4 top/bottom layers + 15 % dense support, at an effective
    volumetric rate (default 3.0 mm3/s after accel/travel) plus 1.5 s per layer. Typically within +-30 % of a real slicer."""
    m = oriented(mesh, d)
    V = float(abs(m.volume)); H = float(m.bounds[1][2])
    bc = bed_contact(m)
    foot = max(bc["hull_area"], float(m.area / 6))
    shell = min(V, m.area * walls * line_w * 0.5 + 2 * 4 * layer_h * foot * 0.8)
    mat = shell + infill * (V - shell) + 0.15 * support_vol
    layers = int(np.ceil(H / layer_h))
    t = mat / flow_mm3_s + layers * 1.5
    return {"layers": layers, "filament_mm3": float(mat), "filament_g": float(mat * density / 1000.0), "time_min": float(t / 60.0),
            "note": "ESTIMATE (assumed effective flow 3.0 mm3/s + 1.5 s/layer, calibrated on PrusaSlicer 0.2 mm runs); use `slice` for real numbers"}


def candidate_directions(mesh, n_flat: int = 6) -> list[tuple[str, np.ndarray]]:
    """6 axis-aligned build directions + the largest convex-hull flat faces (face down => build dir = -face normal)."""
    cands = [(f"{s}{a} up", np.eye(3)[i] * (1 if s == "+" else -1)) for i, a in enumerate("xyz") for s in "+-"]
    try:
        h = mesh.convex_hull
        fac = sorted(zip(h.facets_area, h.facets_normal), key=lambda t: -t[0])
        for a, nrm in fac:
            v = -np.asarray(nrm, float)
            if all(np.dot(v, c) < 0.9995 for _, c in cands) and len(cands) < 6 + n_flat:
                cands.append((f"flat face ({a:.0f} mm2) down", v))
    except Exception:
        pass
    return cands


def load_axes_from_lc(lc) -> list[tuple[np.ndarray, float]]:
    """Principal stress axes of a load case as (unit vector, weight): the span axis (fixed region -> loaded region, drives
    bending/tension along layers) weight 2, and the force direction weight 0.5. lc: object with .fixed/.loads dicts."""
    def cen(r):
        c = np.full(3, 0.5)
        c["xyz".index(r["axis"])] = 0.0 if r.get("side", "min") == "min" else 1.0
        return c
    out = []
    if lc.fixed and lc.loads:
        s = np.mean([cen(r) for r in lc.loads], axis=0) - np.mean([cen(r) for r in lc.fixed], axis=0)
        if np.linalg.norm(s) > 1e-6:
            out.append((s / np.linalg.norm(s), 2.0))
    f = np.sum([np.array(r["force"], float) for r in lc.loads], axis=0) if lc.loads else np.zeros(3)
    if np.linalg.norm(f) > 1e-9:
        out.append((f / np.linalg.norm(f), 0.5))
    return out


def evaluate_orientation(mesh, d, angle: float = 45.0, load_axes=None) -> dict:
    o = overhang_analysis(mesh, d, angle)
    m = o.pop("mesh")
    br = bridge_analysis(m)
    bc = bed_contact(m)
    align = float(sum(w * abs(float(np.dot(a, d / np.linalg.norm(d)))) for a, w in (load_axes or [])))
    V = float(abs(m.volume))
    return {"dir": [round(float(x), 5) for x in np.asarray(d) / np.linalg.norm(d)], "support_area_mm2": o["area"], "support_fraction": o["fraction"],
            "support_volume_mm3": o["support_volume"], "support_vol_ratio": o["support_volume"] / max(V, 1e-9), "height_mm": o["height"],
            "bed_contact_mm2": bc["area"], "bed_hull_mm2": bc["hull_area"], "longest_bridge_mm": br["longest"], "layer_load_alignment": align}


def score_orientation(e: dict, h_min: float, bridge_ok: float = 10.0) -> float:
    """Lower is better. Support volume dominates (post-processing, surface scars), then print time (height), then
    first-layer adhesion and layer-line alignment with the load (interlayer strength is the weakest direction)."""
    s = 3.0 * e["support_vol_ratio"] + 1.0 * e["support_fraction"] + 0.6 * (e["height_mm"] / max(h_min, 1e-6) - 1)
    s += 0.5 * max(0.0, 1 - e["bed_contact_mm2"] / max(e["bed_hull_mm2"] or 1.0, 25.0)) if e["bed_contact_mm2"] < 25 else 0.0
    s += 1.0 if e["bed_contact_mm2"] < 5 else 0.0
    s += 0.1 * max(0.0, e["longest_bridge_mm"] - bridge_ok) + 2.0 * e["layer_load_alignment"]
    return float(s)


def orientation_search(mesh, angle: float = 45.0, load_axes=None, n_flat: int = 6) -> dict:
    """Rank axis-aligned + hull-flat-face build directions. Returns {"ranked": [...best first], "best": {...}} where each entry has
    the metrics of evaluate_orientation plus label and score; best["transform"] is the 4x4 mesh transform for printing."""
    import trimesh
    cands = candidate_directions(mesh, n_flat)
    rows = []
    for label, d in cands:
        e = evaluate_orientation(mesh, d, angle, load_axes)
        e["label"] = label
        rows.append(e)
    h_min = min(r["height_mm"] for r in rows)
    for r in rows:
        r["score"] = score_orientation(r, h_min)
    rows.sort(key=lambda r: r["score"])
    best = rows[0]
    d = np.array(best["dir"])
    T = trimesh.geometry.align_vectors(d, [0, 0, 1])
    m = mesh.copy(); m.apply_transform(T)
    lo, hi = m.bounds
    T2 = np.eye(4); T2[:3, 3] = [-(lo[0] + hi[0]) / 2, -(lo[1] + hi[1]) / 2, -lo[2]]
    best["transform"] = (T2 @ T).tolist()
    return {"ranked": rows, "best": best}


def print_measurements(mesh, material: str = "PLA", density: float = 1.24, angle: float = 45.0, nozzle: float = NOZZLE,
                       layer_h: float = 0.2, infill: float = 0.15, load_axes=None, allow_supports: bool = True) -> tuple[list[Measurement], dict]:
    """Full printability pass. Returns (ledger measurements, details dict incl. chosen orientation, ranked list, guidance).
    A mesh carrying per-solid meshes in mesh.metadata["parts"] ([(name, mesh)], set by dfm._mesh_from_step for assemblies) is analysed PER
    SOLID (parts are printed separately; a merged mesh of touching solids is not watertight and its supports are meaningless) and aggregated."""
    parts = (getattr(mesh, "metadata", None) or {}).get("parts")
    if parts and len(parts) > 1:
        return _print_measurements_parts(parts, material, density, angle, nozzle, layer_h, infill, load_axes, allow_supports)
    return _print_measurements_one(mesh, material, density, angle, nozzle, layer_h, infill, load_axes, allow_supports)


def _print_measurements_one(mesh, material: str = "PLA", density: float = 1.24, angle: float = 45.0, nozzle: float = NOZZLE,
                            layer_h: float = 0.2, infill: float = 0.15, load_axes=None, allow_supports: bool = True) -> tuple[list[Measurement], dict]:
    search = orientation_search(mesh, angle, load_axes)
    best = search["best"]
    d = np.array(best["dir"])
    m = oriented(mesh, d)
    health = mesh_health(mesh)
    thin = thin_features(m, nozzle)
    bc = bed_contact(m)
    warp = warp_risk(m, material)
    est = estimate_print(mesh, d, layer_h, infill, density=density, support_vol=best["support_volume_mm3"])
    C, A = Evidence.CALCULATED, Evidence.ASSUMED
    src = f"print3d mesh analysis, build dir {best['label']}"
    feat = thin["min_feature"]
    asm = evaluate_orientation(mesh, [0, 0, 1], angle, load_axes)
    ms = health + [
        Measurement("asmodeled_support_fraction", asm["support_fraction"], C, "print3d, part printed in its modeled Z-up pose"),
        Measurement("asmodeled_bed_contact_mm2", asm["bed_contact_mm2"], C, "print3d, part printed in its modeled Z-up pose"),
        Measurement("asmodeled_longest_bridge_mm", asm["longest_bridge_mm"], C, "print3d, part printed in its modeled Z-up pose"),
        Measurement("layer_load_alignment", best["layer_load_alignment"], C, src + " (0 = layers parallel to the load axes, 1 = across)"),
        Measurement("support_fraction", best["support_fraction"], C, src + f" (>{angle:g} deg from vertical, share of surface area)"),
        Measurement("support_area_mm2", best["support_area_mm2"], C, src),
        Measurement("support_volume_mm3", best["support_volume_mm3"], A, src + " (column ray-cast estimate)"),
        Measurement("longest_bridge_mm", best["longest_bridge_mm"], C, src + " (unsupported flat-ceiling span, short side)"),
        Measurement("bed_contact_area_mm2", bc["area"], C, src),
        Measurement("print_height_mm", best["height_mm"], C, src),
        Measurement("min_feature_mm", feat, C, "1st percentile of inward ray distances to the opposite wall (approx; upper bound)"),
        Measurement("min_gap_between_walls_mm", thin["min_gap"], C, "outward ray sampling (approx)"),
        Measurement("warp_risk", warp["score"], A, "heuristic (material coefficient x first-layer size x height); not simulated"),
        Measurement("printable_orientation_ok", 1.0 if (best["support_fraction"] < 0.02 and best["bed_contact_mm2"] > 5 and best["longest_bridge_mm"] <= 10.0) else 0.0,
                    C, src + " (support_fraction<2%, bed contact>5 mm2, bridge<=10 mm)"),
        Measurement("print_time_min_est", float(est["time_min"]), A, est["note"]),
        Measurement("filament_g_est", float(est["filament_g"]), A, est["note"]),
    ]
    ms = [x for x in ms if not (isinstance(x.value, float) and x.value != x.value)]
    details = {"orientation": best, "ranked": search["ranked"], "thin": thin, "warp": warp, "estimate": est, "bed": bc,
               "hole_guidance": hole_guidance(thin["holes"], d), "shrinkage": SHRINK.get(material, 0.005),
               "warnings": warnings_for(best, thin, warp, health, nozzle, allow_supports)}
    return ms, details


def pair_gaps(parts, near: float = 1.0, samples: int = 6000) -> list[dict]:
    """Smallest surface-to-surface distance (mm) for every pair of assembled solids that come within `near` mm. Sampled (error ~0.05-0.1 mm),
    so it is a screen, not a proof. Used for print-in-place / moving-joint clearance: 0 = touching (bolted/mated or FUSED), 0.02-0.28 = fuses
    in a print, >= 0.3 = free to move."""
    from scipy.spatial import cKDTree
    out = []
    for i in range(len(parts)):
        for j in range(i + 1, len(parts)):
            (na, a), (nb, b) = parts[i], parts[j]
            lo = np.maximum(a.bounds[0], b.bounds[0]); hi = np.minimum(a.bounds[1], b.bounds[1])
            if np.any(hi - lo < -near):
                continue
            try:
                pa = a.sample(samples); pb = b.sample(samples)
                d = float(min(cKDTree(pb).query(pa)[0].min(), cKDTree(pa).query(pb)[0].min()))
            except Exception:
                continue
            if d <= near:
                out.append({"a": na, "b": nb, "gap_mm": round(d, 3)})
    return sorted(out, key=lambda r: r["gap_mm"])


def pair_gap_warnings(gaps, lo: float = 0.02, hi: float = 0.28) -> list[str]:
    return [f"{g['a']} | {g['b']}: gap {g['gap_mm']:.2f} mm is in the fuse zone ({lo}-{hi} mm): it will weld in print; open to >= 0.3 mm if it must move, or make it a deliberate contact"
            for g in gaps if lo < g["gap_mm"] < hi]


def _print_measurements_parts(parts, material, density, angle, nozzle, layer_h, infill, load_axes, allow_supports):
    """Per-solid print analysis + conservative aggregation (documented in each row's source):
    mesh_watertight/min_feature/min_gap/bed_contact (min over parts), longest_bridge/print_height/warp_risk (max), support_fraction (area-weighted mean;
    printable_orientation_ok still requires EVERY part ok), areas/volumes/time/filament (sum), layer_load_alignment (volume-weighted mean)."""
    rows = []
    for name, pm in parts:
        ms, det = _print_measurements_one(pm, material, density, angle, nozzle, layer_h, infill, load_axes, allow_supports)
        rows.append((name, pm, {m.metric: m for m in ms}, det))
    n = len(rows)
    V = np.array([max(abs(float(pm.volume)), 1e-9) for _, pm, _, _ in rows]); A = np.array([float(pm.area) for _, pm, _, _ in rows])

    def vals(k):
        return np.array([r[2][k].value if k in r[2] else np.nan for r in rows], float)
    agg_fn = {"min": np.nanmin, "max": np.nanmax, "sum": np.nansum}
    spec = {"mesh_watertight": "min", "degenerate_faces": "sum", "nonmanifold_edges": "sum", "open_edges": "sum", "body_count": "sum",
            "asmodeled_bed_contact_mm2": "min", "asmodeled_longest_bridge_mm": "max", "support_area_mm2": "sum", "support_volume_mm3": "sum",
            "longest_bridge_mm": "max", "bed_contact_area_mm2": "min", "print_height_mm": "max", "min_feature_mm": "min",
            "min_gap_between_walls_mm": "min", "warp_risk": "max", "printable_orientation_ok": "min", "print_time_min_est": "sum", "filament_g_est": "sum"}
    out = []
    first = rows[0][2]
    for k, m in first.items():
        v = vals(k)
        if np.isnan(v).all():
            continue
        if k in spec:
            how = spec[k]; val = float(agg_fn[how](v))
        elif k in ("support_fraction", "asmodeled_support_fraction"):
            how, val = "area-weighted mean", float(np.nansum(np.nan_to_num(v) * A) / A.sum())
        elif k == "layer_load_alignment":
            how, val = "volume-weighted mean", float(np.nansum(np.nan_to_num(v) * V) / V.sum())
        else:
            how, val = "worst", float(np.nanmax(v))
        out.append(Measurement(k, val, m.evidence, f"{m.source}; ASSEMBLY of {n} solids analysed one by one, each in its own best orientation; aggregate = {how} over parts"))
    best_i = int(np.argmax(V))
    dets = [r[3] for r in rows]
    w = [f"{r[0]}: {x}" for r in rows for x in r[3]["warnings"] if not x.endswith("separate bodies")]
    gaps = pair_gaps([(r[0], r[1]) for r in rows]) if n <= 120 else []
    w += pair_gap_warnings(gaps)
    if 2 < n <= 120:
        linked = {g["a"] for g in gaps} | {g["b"] for g in gaps}
        loose = [r[0] for r in rows if r[0] not in linked]
        if loose:
            w.append(f"{len(loose)} part(s) float more than 1 mm from every other part ({', '.join(loose[:6])}): the assembly is not connected there (missing joint/pin/mount)")
    bests = [d["orientation"] for d in dets]
    sf = {k: v.value for k, v in {m.metric: m for m in out}.items()}
    orient = {"label": f"per-part ({n} solids)", "dir": bests[best_i]["dir"], "support_area_mm2": sf["support_area_mm2"], "support_fraction": sf["support_fraction"],
              "support_volume_mm3": sf["support_volume_mm3"], "support_vol_ratio": sf["support_volume_mm3"] / float(V.sum()), "height_mm": sf["print_height_mm"],
              "bed_contact_mm2": sf["bed_contact_area_mm2"], "bed_hull_mm2": min(b["bed_hull_mm2"] for b in bests), "longest_bridge_mm": sf["longest_bridge_mm"],
              "layer_load_alignment": sf.get("layer_load_alignment", 0.0), "score": float(np.mean([b.get("score", 0.0) for b in bests]))}
    thin = {"min_wall": float(np.nanmin([d["thin"]["min_wall"] for d in dets])), "wall_p05": float(np.nanmin([d["thin"]["wall_p05"] for d in dets])),
            "min_gap": float(np.nanmin([d["thin"]["min_gap"] for d in dets])) if not np.isnan([d["thin"]["min_gap"] for d in dets]).all() else float("nan"),
            "holes": [h for d in dets for h in d["thin"]["holes"]], "min_hole": float(np.nanmin([d["thin"]["min_hole"] for d in dets])) if not np.isnan([d["thin"]["min_hole"] for d in dets]).all() else float("nan"),
            "min_feature": sf.get("min_feature_mm", float("nan"))}
    pw = max((d["warp"] for d in dets), key=lambda x: x["score"])
    est = {"layers": sum(d["estimate"]["layers"] for d in dets), "filament_mm3": sum(d["estimate"]["filament_mm3"] for d in dets),
           "filament_g": sf["filament_g_est"], "time_min": sf["print_time_min_est"], "note": dets[0]["estimate"]["note"] + f" (sum over {n} parts)"}
    det = {"orientation": orient, "ranked": dets[best_i]["ranked"], "thin": thin, "warp": pw, "estimate": est, "bed": dets[best_i]["bed"],
           "hole_guidance": [g for d in dets for g in d["hole_guidance"]], "shrinkage": dets[0]["shrinkage"], "warnings": w, "pair_gaps": gaps,
           "parts": [{"name": r[0], "orientation": r[3]["orientation"], "volume_mm3": float(V[i]), "warnings": r[3]["warnings"],
                      "watertight": r[2]["mesh_watertight"].value, "printable_ok": r[2]["printable_orientation_ok"].value, "time_min": r[3]["estimate"]["time_min"]}
                     for i, r in enumerate(rows)]}
    return out, det


def oriented_for(mesh, det, bed: float = 220.0, gap: float = 6.0):
    """The print-ready mesh for an analysis `det`: single solid -> oriented(mesh, best dir); assembly -> every solid in its own best orientation,
    laid out on the bed (shelf packing, `gap` mm apart, rows wrapped at `bed` mm)."""
    import trimesh
    parts = (getattr(mesh, "metadata", None) or {}).get("parts")
    if not (parts and det.get("parts")):
        return oriented(mesh, det["orientation"]["dir"])
    by = {p["name"]: p["orientation"]["dir"] for p in det["parts"]}
    placed, x, y, rowh = [], 0.0, 0.0, 0.0
    for name, pm in parts:
        om = oriented(pm, by[name])
        w, d = om.extents[0], om.extents[1]
        if x > 0 and x + w > bed:
            x, y, rowh = 0.0, y + rowh + gap, 0.0
        om.apply_translation([x + w / 2, y + d / 2, 0.0])
        placed.append(om); x += w + gap; rowh = max(rowh, d)
    return trimesh.util.concatenate(placed)


def warnings_for(best, thin, warp, health, nozzle: float, allow_supports: bool = True) -> list[str]:
    w = []
    h = {m.metric: m.value for m in health}
    if not h["mesh_watertight"]:
        w.append(f"mesh not watertight/manifold ({int(h['open_edges'])} open, {int(h['nonmanifold_edges'])} non-manifold edges): slicers may fail")
    if h["body_count"] > 1:
        w.append(f"{int(h['body_count'])} separate bodies")
    if best["longest_bridge_mm"] > 10:
        w.append(f"longest bridge {best['longest_bridge_mm']:.1f} mm > 10 mm: needs supports or a redesign (chamfer/arch/step the span)")
    if best["support_fraction"] > 0.02:
        w.append(f"{best['support_fraction']*100:.1f}% of surface needs support in the best orientation" + ("" if allow_supports else " (supports disallowed!)"))
    if thin["min_feature"] == thin["min_feature"] and thin["min_feature"] < nozzle:
        w.append(f"thinnest feature {thin['min_feature']:.2f} mm < nozzle {nozzle} mm: will not print")
    elif thin["min_feature"] == thin["min_feature"] and thin["min_feature"] < 2 * nozzle:
        w.append(f"thinnest feature {thin['min_feature']:.2f} mm < 2x nozzle: single-bead walls, weak")
    if thin["min_gap"] == thin["min_gap"] and thin["min_gap"] < 0.3:
        w.append(f"gap between walls {thin['min_gap']:.2f} mm < 0.3 mm: will fuse unless intended contact (print-in-place needs >= 0.3-0.5 mm)")
    if thin["min_hole"] == thin["min_hole"] and thin["min_hole"] < 2.0:
        w.append(f"smallest hole {thin['min_hole']:.2f} mm < 2 mm: will close up or need drilling")
    if warp["level"] != "low":
        w.append(f"warp risk {warp['level']} (assumed heuristic): {warp['note']}")
    return w


def sla_notes(mesh, d) -> list[str]:
    """Resin/SLA flags (rules of thumb, assumed): hollow parts need drain holes, suction cups, min wall 0.8-1 mm, tilt 15-45 deg."""
    n = []
    try:
        if mesh.is_watertight and abs(mesh.volume) > 2000:
            n.append("SLA: large solid volume - hollow it (2 mm wall) and add >= 2 drain holes of 3.5-4 mm, else resin is wasted and suction forces crack it")
        n.append("SLA: min wall 0.8-1 mm supported (assumed); tilt flat faces 15-45 deg to cut peel force; avoid closed cups facing the vat")
    except Exception:
        pass
    return n


# ---- pipeline + report (shared by the agent tools, `oresme print` and export) ----
RECOMMEND = {"PLA": "190-215 C nozzle / 60 C bed, part fan 100 %", "PETG": "230-245 C / 75-85 C, fan 30-50 %",
             "ABS": "240-255 C / 100 C, enclosure, no fan", "ASA": "240-260 C / 100 C, enclosure", "TPU": "220-235 C / 40 C, slow (20-30 mm/s), direct drive"}


def recommend_settings(details: dict, load_case: bool, material: str = "PLA") -> dict:
    """Assumed slicer settings advice: walls/infill rise with a load case; layer height 50-75 % of nozzle."""
    walls, infill, lh = (4, 0.4, 0.2) if load_case else (3, 0.15, 0.2)
    if details["thin"]["min_feature"] == details["thin"]["min_feature"] and details["thin"]["min_feature"] < 1.2:
        lh = 0.12
    return {"layer_height": lh, "walls": walls, "infill": infill, "temps": RECOMMEND.get(material, ""),
            "basis": "assumed rules of thumb (knowledge/printing.md): load-bearing parts get more perimeters than infill"}


def slice_parts(mesh, det, out_dir, material: str, layer_h: float, infill: float, supports: bool, bed=(220.0, 220.0, 250.0)) -> dict:
    """Assembly -> each solid oriented in its own best direction, bed-size checked, and sliced alone into parts/<name>.{3mf,gcode,_oriented.stl}.
    A part larger than the bed is reported (not silently dropped). Stats are summed over the parts that sliced. ok = every part sliced."""
    from pathlib import Path
    from oresme.tools import slicer
    out_dir = Path(out_dir) / "parts"
    by = {p["name"]: p["orientation"]["dir"] for p in det["parts"]}
    files, errs, tot, per = {}, [], {}, {}
    for name, pm in mesh.metadata["parts"]:
        om = oriented(pm, by[name]); ex = om.extents
        if ex[0] > bed[0] or ex[1] > bed[1] or ex[2] > bed[2]:
            errs.append(f"{name}: {ex[0]:.0f}x{ex[1]:.0f}x{ex[2]:.0f} mm exceeds the {bed[0]:.0f}x{bed[1]:.0f}x{bed[2]:.0f} mm bed in its best orientation: split it or scale down"); continue
        r = slicer.slice_mesh(om, out_dir, material, layer_h, infill, supports, name=name)
        if not r.get("ok"):
            errs.append(f"{name}: {r.get('error', 'slice failed')}"[:300]); continue
        per[name] = r["stats"]
        for k, v in r["stats"].items():
            if isinstance(v, (int, float)):
                tot[k] = tot.get(k, 0.0) + v
        for k, v in r["files"].items():
            files[f"{name}.{k}"] = f"parts/{v}"
    if tot:
        tot["support_fraction"] = tot.get("support_g", 0.0) / tot["filament_g"] if tot.get("filament_g") else 0.0
    return {"ok": bool(per) and not errs, "partial": bool(per), "stats": tot, "per_part": per, "files": files, "errors": errs,
            "error": "; ".join(errs) if errs else None, "slicer": "PrusaSlicer"}


def full_analysis(step, out_dir=None, material: str = "PLA", density: float = 1.24, load_axes=None, layer_h: float = 0.2, infill: float = 0.15,
                  slice_it: bool = True, supports: bool = True, mesh=None, name: str = "print") -> dict:
    """STEP/mesh -> measurements, chosen orientation, optional real slice. out_dir gets oriented STL, 3MF, gcode when a slicer exists."""
    from pathlib import Path
    from oresme.tools import slicer
    if mesh is None:
        from oresme.tools.dfm import _mesh_from_step
        mesh = _mesh_from_step(Path(step))
    ms, det = print_measurements(mesh, material, density, load_axes=load_axes, layer_h=layer_h, infill=infill, allow_supports=supports)
    best = det["orientation"]
    om = oriented_for(mesh, det)
    det.update(measurements=ms, oriented_mesh=om, recommended=recommend_settings(det, bool(load_axes), material), slice=None, sla=sla_notes(om, best["dir"]) if material == "Resin" else [])
    if out_dir is not None and slice_it and det.get("parts") and (getattr(mesh, "metadata", None) or {}).get("parts"):
        det["slice"] = slice_parts(mesh, det, Path(out_dir), material, layer_h, infill, supports)   # one real slice + 3MF per printable part
        if det["slice"].get("partial"):
            det["measurements"] = ms + slicer.slice_measurements(det["slice"]["stats"])
    elif out_dir is not None and slice_it:
        det["slice"] = slicer.slice_mesh(om, Path(out_dir), material, layer_h, infill, supports, name=name)
        if det["slice"].get("ok"):
            det["measurements"] = ms + slicer.slice_measurements(det["slice"]["stats"])
    return det


def render_print_md(name: str, det: dict, material: str, layer_h: float, infill: float, files: dict | None = None) -> str:
    b, th, e, sl = det["orientation"], det["thin"], det["estimate"], det.get("slice")
    L = [f"# Print report: {name}", "", f"Material {material}, 0.4 mm nozzle, layer {layer_h} mm, infill {infill*100:.0f}%.",
         "Evidence: geometry rows are CALCULATED from the tessellated mesh; rows marked (assumed) are heuristics; slicer rows are SIMULATED (not a printed part).", "",
         "## Orientation", f"Chosen: **{b['label']}** (build direction {b['dir']}). Support {b['support_fraction']*100:.1f}% of surface ({b['support_area_mm2']:.0f} mm2), "
         f"bed contact {b['bed_contact_mm2']:.0f} mm2, height {b['height_mm']:.1f} mm, longest bridge {b['longest_bridge_mm']:.1f} mm"
         + (f", layer/load alignment {b['layer_load_alignment']:.2f} (0 = layers parallel to load axes)" if b['layer_load_alignment'] else "") + ".",
         "Why: lowest score = support volume + support area + height (print time) + first-layer adhesion + interlayer-vs-load alignment. Ranked:", "",
         "| # | orientation | support % | bed mm2 | height | bridge | score |", "|--|--|--|--|--|--|--|"]
    if det.get("parts"):
        L[-4:] = ["Assembly: each solid is a separate print, analysed alone in its own best orientation and laid out on one bed (print_oriented.*). "
                  "Aggregates: watertight/bed contact/feature = worst part, bridge/height = max, support = area-weighted mean, times/filament = sum.", "",
                  "| part | best orientation | support % | bed mm2 | height | bridge | watertight | ok |", "|--|--|--|--|--|--|--|--|"]
        L += [f"| {q['name']} | {q['orientation']['label']} | {q['orientation']['support_fraction']*100:.1f} | {q['orientation']['bed_contact_mm2']:.0f} | "
              f"{q['orientation']['height_mm']:.1f} | {q['orientation']['longest_bridge_mm']:.1f} | {int(q['watertight'])} | {int(q['printable_ok'])} |" for q in det["parts"]]
    else:
        L += [f"| {i+1} | {r['label']} | {r['support_fraction']*100:.1f} | {r['bed_contact_mm2']:.0f} | {r['height_mm']:.1f} | {r['longest_bridge_mm']:.1f} | {r['score']:.2f} |"
              for i, r in enumerate(det["ranked"][:6])]
    L += ["", "## Time and material", f"- Estimate (assumed, no slicer): {e['time_min']:.0f} min, {e['filament_g']:.1f} g, {e['layers']} layers"]
    if sl and sl.get("ok"):
        s = sl["stats"]
        L.append(f"- PrusaSlicer (simulated): {s['time_min']:.0f} min, {s['filament_g']:.1f} g ({s['filament_mm']/1000:.1f} m), {s['layers']} layers, supports {s['support_fraction']*100:.1f}% of extrusion ({s['support_g']:.1f} g)")
    elif sl and sl.get("partial"):
        s = sl["stats"]
        L.append(f"- PrusaSlicer (simulated), {len(sl['per_part'])} parts sliced one by one: {s['time_min']:.0f} min, {s['filament_g']:.1f} g, {s['layers']:.0f} layers")
        L += [f"- NOT sliced: {e}" for e in sl["errors"]]
    else:
        L.append(f"- No real slice: {sl.get('error', '?')}" if sl else "- No real slice (not run); numbers above are estimates")
    L += ["", "## Warnings"] + ([f"- {w}" for w in det["warnings"]] or ["- none from the automatic checks"])
    g = [x for x in det["hole_guidance"]]
    L += ["", "## Hole and fit compensation (assumed guidance)",
          f"Printed holes come out ~2-4 % small, linear shrinkage ~{det['shrinkage']*100:.1f} % for {material}."]
    L += [f"- {x['axis']}-axis hole {x['d_cad']} mm: model {x['print_as']} mm ({'vertical' if x['vertical'] else 'horizontal'}){(' - ' + x['note']) if x['note'] else ''}" for x in g] or ["- no round holes detected"]
    L += ["- Slip fit: +0.2 to 0.3 mm per side clearance; press fit: 0 to +0.1 mm; print-in-place gaps >= 0.3-0.5 mm. Test a calibration coupon first."]
    r = det["recommended"]
    L += ["", "## Recommended settings (assumed)", f"- layer {r['layer_height']} mm, {r['walls']} walls, infill {r['infill']*100:.0f}% gyroid, {r['temps']}", f"- basis: {r['basis']}"]
    L += ["", "## Post-processing", "- remove supports, deburr first layer (elephant foot), ream critical holes to size, anneal only if tested for warpage.", "- Mechanical strength of printed parts is anisotropic; FEA assumes isotropic material - treat safety factors accordingly."]
    L += [f"- {n}" for n in det.get("sla", [])]
    if files:
        L += ["", "## Files"] + [f"- {k}: {v}" for k, v in files.items()]
    return "\n".join(L) + "\n"


def project_context(project) -> dict:
    """Material, load axes and support policy for the installed design."""
    from types import SimpleNamespace
    from oresme.calc.materials import MATERIALS
    from oresme.harness.history import installed_spec

    spec = installed_spec(project)
    mat = spec.get("material") if spec.get("material") in MATERIALS else "PLA"
    axes = [a for lc in spec.get("load_cases", []) for a in load_axes_from_lc(SimpleNamespace(fixed=lc.get("fixed", []), loads=lc.get("loads", [])))]
    return {"material": mat, "density": MATERIALS[mat].density_g_cm3, "load_axes": axes, "supports_allowed": spec.get("supports_allowed", True),
            "has_spec": bool(spec), "process": spec.get("process", "")}


def export_print(project, out, step=None, layer_h: float = 0.2, infill: float = 0.15) -> dict:
    """Print-ready outputs next to a project export: oriented 3MF + STL, G-code if a slicer exists, PRINT.md. Returns {name: file}
    containing ONLY outputs that were really written (a missing slicer is explained inside PRINT.md, not listed as a format)."""
    from pathlib import Path
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    ctx = project_context(project)
    step = step or Path(project) / "design.step"
    from oresme.harness.rules import process_for
    if ctx["has_spec"] and (process_for(ctx["material"]) is None or ctx.get("process") in ("cnc", "sheet_metal", "injection_mold", "cast")):
        return {"files": {}, "details": None, "context": ctx}   # metal/CNC project: no print outputs
    if ctx["load_axes"] and infill == 0.15:
        infill = 0.4   # load case present: structural infill (matches recommend_settings)
    det = full_analysis(step, out, ctx["material"], ctx["density"], ctx["load_axes"] or None, layer_h, infill, True, ctx["supports_allowed"])
    files = {}
    sl = det.get("slice") or {}
    om = det["oriented_mesh"]
    if det.get("parts") and sl.get("files"):
        files.update(sl["files"])   # per-part 3MF/G-code/STL under parts/
        if om.extents[0] <= 220 and om.extents[1] <= 220:
            om.export(out / "print_oriented.stl"); files["print_oriented.stl"] = "print_oriented.stl"
    elif sl.get("ok"):
        for k, ext in (("gcode", "gcode"), ("3mf", "3mf"), ("stl", "stl")):
            n = sl["files"].get(k)
            if n:
                files[f"print.{ext}" if k != "stl" else "print_oriented.stl"] = n
    else:
        try:
            om.export(out / "print_oriented.stl"); files["print_oriented.stl"] = "print_oriented.stl"
            om.export(out / "print.3mf"); files["print.3mf"] = "print.3mf"
        except Exception:
            pass
    name = Path(project).name
    (out / "PRINT.md").write_text(render_print_md(name, det, ctx["material"], layer_h, infill, files))
    files["PRINT.md"] = "PRINT.md"
    files = {k: v for k, v in files.items() if (out / v).exists() and (out / v).stat().st_size}
    return {"files": files, "details": det, "context": ctx}
