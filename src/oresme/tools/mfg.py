"""Design-for-manufacturing analyses for non-print processes: CNC (3-axis), sheet metal, injection mold, casting.

Evidence labels: everything derived from the geometry (ray visibility, radii, ratios, draft angles) is CALCULATED; anything
that needs a process model (machining time/cost, K-factor flat length without a K from the spec) is ASSUMED; thresholds in
harness/rules.py are rules of thumb with a source, not standards. Limits are stated, never hidden:
- visibility is point-wise (tool diameter and holder collisions are not modelled; 3-axis = the six +-X/Y/Z setups);
- the flat pattern unfolds single-sheet parts with CYLINDRICAL bends of constant thickness (L/U/Z/hat brackets, any bend count
  as long as the bends form a tree of flats); cones, beads, hems, lofted or non-constant sheets are reported as unsupported;
- no flow, cooling or shrinkage simulation, no gate/ejector placement; the rib:wall ratio is a heuristic on thin features.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

from oresme.harness.requirements import Evidence
from oresme.harness.validation import Measurement

PROCESSES = ("cnc", "sheet_metal", "injection_mold", "cast")
AX6 = np.array([[1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0], [0, 0, 1], [0, 0, -1]], float)
# minimum inside bend radius as a multiple of thickness (typical handbook / press-brake guides for a 90 deg air bend across the
# grain; ASSUMED, the real value depends on temper, grain direction and tooling; default for unlisted metals is 1.0)
MIN_BEND_T = {"Al5052-H32": 1.0, "Al6061-T6": 3.0, "Al7075-T6": 6.0, "Steel-1018": 0.5, "Steel-4140": 2.0, "SS304": 1.0, "SS316": 1.0,
              "Ti-6Al-4V": 4.0, "Brass-C360": 2.0, "Copper-C110": 0.5, "Mg-AZ31B": 5.0}
STD_SHEET_MM = (0.5, 0.6, 0.8, 1.0, 1.2, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0, 12.0)
# tap drill (ISO 262 coarse, 75 % thread) and medium clearance (ISO 273) by nominal M size
TAP_DRILL = {3: 2.5, 4: 3.3, 5: 4.2, 6: 5.0, 8: 6.8, 10: 8.5, 12: 10.2}
CLEAR_MED = {3: 3.4, 4: 4.5, 5: 5.5, 6: 6.6, 8: 9.0, 10: 11.0, 12: 13.5}
# ASSUMED machining model (material removal rate cm3/min of roughing, hourly rate, setup minutes); order-of-magnitude only
MRR_CM3_MIN = {"Al": 12.0, "Mg": 15.0, "Steel": 4.0, "SS": 2.5, "Ti": 0.8, "Brass": 10.0, "Copper": 6.0}
RATE_USD_H, SETUP_MIN, FINISH_CM2_MIN, STOCK_MARGIN_MM = 60.0, 20.0, 2.0, 2.0


def k_factor_for(r_over_t: float) -> float:
    """Typical air-bend K-factor by r/t (ASSUMED; replace with the supplier's value via spec.k_factor)."""
    return 0.33 if r_over_t < 1 else 0.40 if r_over_t < 3 else 0.50


def min_bend_ratio(material: str) -> float:
    from oresme.calc.materials import ALIASES
    return MIN_BEND_T.get(ALIASES.get(material, material), 1.0)


def _t(v):
    return np.array((v.X, v.Y, v.Z), float)


def _M(name, v, ev=Evidence.CALCULATED, src="mfg: geometry analysis"):
    return Measurement(name, float(v), ev, src)


def mesh_of(step: Path):
    from oresme.tools.dfm import _mesh_from_step
    return _mesh_from_step(Path(step))


def shape_of(step: Path):
    from build123d import import_step
    return import_step(str(step))


# ---------------------------------------------------------------- shared mesh helpers
def _sample(mesh, n, seed=0):
    pts, fi = mesh.sample(n, return_index=True, seed=seed)
    return pts, mesh.face_normals[fi]


def _free(mesh, pts, nrm, d):
    """True where the ray from the surface point along unit d leaves the part without hitting it."""
    o = pts + nrm * 2e-3 + np.asarray(d) * 1e-3
    return ~mesh.ray.intersects_any(o, np.tile(np.asarray(d, float), (len(o), 1)))


def _thickness(mesh, pts, nrm):
    """Inward-ray distances (None-safe): same idea as dfm.py, one value per hit sample."""
    o = pts - nrm * 1e-3
    loc, idx, _ = mesh.ray.intersects_location(o, -nrm, multiple_hits=False)
    if not len(idx):
        return np.array([])
    d = np.linalg.norm(loc - o[idx], axis=1)
    return d[d > 1e-3]


def _clusters(pts, radius):
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    from scipy.spatial import cKDTree
    if len(pts) == 0:
        return np.array([], int), 0
    pairs = cKDTree(pts).query_pairs(radius, output_type="ndarray")
    n = len(pts)
    g = coo_matrix((np.ones(len(pairs)), (pairs[:, 0], pairs[:, 1])), shape=(n, n)) if len(pairs) else coo_matrix((n, n))
    k, lab = connected_components(g, directed=False)
    return lab, k


def _patches(mesh, mask):
    """Connected components (lists of triangle indices) of the triangles in `mask` linked by shared edges."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    adj = mesh.face_adjacency
    keep = mask[adj[:, 0]] & mask[adj[:, 1]]
    a = adj[keep]
    n = len(mesh.faces)
    g = coo_matrix((np.ones(len(a)), (a[:, 0], a[:, 1])), shape=(n, n))
    _, lab = connected_components(g, directed=False)
    out = {}
    for i in np.nonzero(mask)[0]:
        out.setdefault(lab[i], []).append(i)
    return list(out.values())


def _sphere_thickness(mesh, pts, nrm, ray_d, iters=7):
    """Local thickness (diameter of the largest inscribed sphere touching the sample): bisection on the radius, bounded by half the
    inward-ray distance. Underestimates in corner strips, never overestimates; used for the thick end of the wall ratio."""
    lo = np.zeros(len(pts)); hi = ray_d / 2.0
    for _ in range(iters):
        mid = (lo + hi) / 2
        _, dist, _ = mesh.nearest.on_surface(pts - nrm * mid[:, None])
        ok = dist >= mid * 0.98
        lo = np.where(ok, mid, lo); hi = np.where(ok, hi, mid)
    return 2 * lo


def _thick_stats(mesh, n=3000):
    pts, nr = _sample(mesh, n)
    d = _thickness(mesh, pts, nr)
    return d


# ---------------------------------------------------------------- CNC (3-axis)
def _cyl_groups(shape):
    """Cylindrical faces grouped by (radius, axis): [{R, a, c, theta, L, concave, faces}]; coaxial pieces of one hole are merged."""
    from build123d import GeomType
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    rows = []
    for f in shape.faces():
        if f.geom_type != GeomType.CYLINDER:
            continue
        cyl = BRepAdaptor_Surface(f.wrapped).Cylinder()
        R, ax, loc = cyl.Radius(), cyl.Axis().Direction(), cyl.Axis().Location()
        a = np.array([ax.X(), ax.Y(), ax.Z()]); c = np.array([loc.X(), loc.Y(), loc.Z()])
        vs = np.array([(v.X, v.Y, v.Z) for v in f.vertices()])
        pr = (vs - c) @ a
        L = float(pr.max() - pr.min()) if len(pr) else 0.0
        if L < 1e-6:
            continue
        pt = f.position_at(0.5, 0.5)
        nrm = _t(f.normal_at(pt)); p = _t(pt)
        rad = p - c - ((p - c) @ a) * a
        rows.append(dict(R=float(R), a=a, c=c, area=float(f.area), L=L, lo=float(pr.min()), hi=float(pr.max()), concave=bool(nrm @ rad < 0)))
    groups = []
    for r in rows:
        for g in groups:
            d = r["c"] - g["c"]
            if (abs(r["R"] - g["R"]) < 1e-4 and abs(abs(r["a"] @ g["a"]) - 1) < 1e-6 and np.linalg.norm(d - (d @ g["a"]) * g["a"]) < 1e-3
                    and r["concave"] == g["concave"]):
                g["area"] += r["area"]; g["L"] = max(g["L"], r["L"]); g["n"] += 1
                break
        else:
            groups.append({**r, "n": 1})
    for g in groups:
        g["theta"] = g["area"] / (g["R"] * g["L"])
    return groups


def cnc_analysis(shape, mesh, material: str = "Al6061-T6", n_samples: int = 2500):
    """Tool access, internal radii, pocket depth ratio, drill ratio, setups, assumed time/cost. Returns (measurements, details)."""
    from shapely.geometry import MultiPoint, Polygon
    from shapely.ops import unary_union
    pts, nrm = _sample(mesh, n_samples)
    free = np.array([_free(mesh, pts, nrm, d) for d in AX6])
    end = free & ((nrm @ AX6.T).T > 0.02)                   # (6, N): end-cut faces (floor-like, normal toward the tool)
    reach = free & ((nrm @ AX6.T).T > -0.02)               # end-cut or flank-cut (wall parallel to the tool axis)
    unreach = 1 - reach.mean(axis=1)
    coverable = reach.any(axis=0)
    covered = np.zeros(len(pts), bool); setups = []
    while coverable.sum() and (coverable & ~covered).sum() > 0.003 * len(pts) and len(setups) < 6:
        gain = [(end[i] & ~covered).sum() + 0.1 * (reach[i] & ~covered).sum() for i in range(6)]   # prefer setups that end-cut new faces
        i = int(np.argmax(gain))
        if gain[i] == 0:
            break
        setups.append(i); covered |= reach[i]
    names = ["+X", "-X", "+Y", "-Y", "+Z", "-Z"]
    ms = [_M("cnc_unreachable_fraction", unreach.min(), src="mfg: ray visibility along the best of the 6 setup directions (point-wise, tool size ignored)"),
          _M("cnc_unreachable_all_fraction", 1 - coverable.mean(), src="mfg: surface not visible from any of the 6 directions (true undercut for 3-axis)"),
          _M("cnc_setups", len(setups), src="mfg: greedy cover of the surface by the 6 axis directions")]
    notes = []
    if ms[1].value > 0.003:
        notes.append(f"{ms[1].value*100:.1f} % of the surface is not visible from any axis direction (undercut): needs 5-axis, a T-slot/lollipop cutter, EDM or a redesign")
    # internal corners: radius needed by the cutter, only for edges parallel to a setup tool axis and open to that tool direction
    rmin, sharp, fillets = float("inf"), 0, []
    tool_dirs = [AX6[i] for i in setups] or [AX6[4]]
    adj, ang = mesh.face_adjacency, mesh.face_adjacency_angles
    concave = ~mesh.face_adjacency_convex
    for e in np.nonzero(concave & (ang > np.radians(30)))[0]:
        v = mesh.vertices[mesh.face_adjacency_edges[e]]
        ev = v[1] - v[0]; ln = np.linalg.norm(ev)
        if ln < 1.0:
            continue
        ev /= ln
        bis = mesh.face_normals[adj[e, 0]] + mesh.face_normals[adj[e, 1]]
        if np.linalg.norm(bis) < 1e-6:
            continue
        p = v.mean(axis=0) + bis / np.linalg.norm(bis) * 0.05
        for d in tool_dirs:
            if abs(ev @ d) > 0.999 and not mesh.ray.intersects_any(p[None] + d * 1e-3, d[None])[0]:
                sharp += 1; rmin = 0.0
                break
    cyl = _cyl_groups(shape)
    for g in cyl:
        if not g["concave"] or g["theta"] >= 5.2:
            continue
        mid = g["c"] + g["a"] * (g["lo"] + g["hi"]) / 2
        for d in tool_dirs:
            if abs(g["a"] @ d) > 0.999 and not mesh.ray.intersects_any(mid[None] + d * 1e-3, d[None])[0]:
                fillets.append(g["R"]); rmin = min(rmin, g["R"])
                break
    if np.isfinite(rmin):
        ms.append(_M("min_internal_radius_mm", rmin, src="mfg: smallest concave vertical corner (0 = sharp) on edges open to a setup tool axis"))
        if sharp:
            notes.append(f"{sharp} sharp internal corner edge(s) parallel to the tool axis: a round cutter leaves at least its own radius there")
    # holes: drill depth:diameter, thread sanity
    holes = [g for g in cyl if g["concave"] and g["theta"] >= 5.2]
    ratios, tap = [], []
    for g in holes:
        D = 2 * g["R"]
        if D <= 25:
            ratios.append(g["L"] / D)
        for m, td in TAP_DRILL.items():
            if abs(D - td) <= 0.08:
                tap.append((m, D, g["L"]))
                if g["L"] < 1.5 * m:
                    notes.append(f"M{m} tap-drill hole D{D:.2f} is {g['L']:.1f} mm deep: thread engagement < 1.5 x D ({1.5*m:.1f} mm)")
            elif abs(D - CLEAR_MED[m]) <= 0.08:
                break
        else:
            pass
    if ratios:
        ms.append(_M("drill_depth_ratio_max", max(ratios), src="mfg: cylindrical hole length / diameter (holes <= 25 mm)"))
    ms.append(_M("thread_hole_count", len(tap), src="mfg: holes whose diameter equals an ISO tap drill (M3-M12 coarse)"))
    # pockets: flat floors facing a setup direction, depth to the top of the connected walls vs the floor's narrow width
    pr, pocket_ratios = None, []
    n = mesh.face_normals; tc = mesh.triangles_center; ar = mesh.area_faces
    for d in tool_dirs:
        h = tc @ d; top = (mesh.vertices @ d).max()
        for pat in _patches(mesh, (n @ d > 0.9995)):
            idx = np.array(pat)
            if ar[idx].sum() < 4.0 or (h[idx].mean() > top - 1e-3):
                continue
            floor = h[idx].mean()
            u = np.cross(d, [1.0, 0.0, 0.0] if abs(d[0]) < 0.9 else [0.0, 1.0, 0.0]); u /= np.linalg.norm(u); w = np.cross(d, u)
            polys = [Polygon(np.c_[mesh.triangles[i] @ u, mesh.triangles[i] @ w]) for i in idx]
            poly = unary_union([p.buffer(1e-6) for p in polys if p.area > 0])
            rect = poly.minimum_rotated_rectangle
            if rect.geom_type != "Polygon":
                continue
            xy = np.array(rect.exterior.coords)
            width = min(np.linalg.norm(xy[1] - xy[0]), np.linalg.norm(xy[2] - xy[1]))
            if poly.area <= 1.07 * np.pi * (width / 2) ** 2:
                continue    # round floor = blind hole bottom, covered by drill_depth_ratio_max
            wall = _patches(mesh, (n @ d) < 0.7)
            seed = set(mesh.face_adjacency[(np.isin(mesh.face_adjacency[:, 0], idx) ^ np.isin(mesh.face_adjacency[:, 1], idx))].ravel()) - set(idx.tolist())
            depth = 0.0
            for wp in wall:
                if seed & set(wp):
                    depth = max(depth, float((mesh.triangles[wp].reshape(-1, 3) @ d).max() - floor))
            if depth > 0 and width > 0:
                pocket_ratios.append(depth / width)
    if pocket_ratios:
        ms.append(_M("pocket_depth_ratio_max", max(pocket_ratios), src="mfg: pocket depth (to the top of its connected walls) / narrow floor width"))
    # ASSUMED time / cost
    from oresme.calc.materials import get_material
    mat = get_material(material)
    bb = mesh.bounds[1] - mesh.bounds[0] + 2 * STOCK_MARGIN_MM
    stock_cm3 = float(np.prod(bb)) / 1000.0
    removal_cm3 = max(stock_cm3 - mesh.volume / 1000.0, 0.0)
    mrr = next((v for k, v in MRR_CM3_MIN.items() if mat.name.startswith(k)), 4.0)
    t_min = removal_cm3 / mrr + mesh.area / 100.0 / FINISH_CM2_MIN + SETUP_MIN * max(len(setups), 1)
    cost = t_min / 60.0 * RATE_USD_H + stock_cm3 * mat.density_g_cm3 / 1000.0 * mat.cost_usd_kg
    src = f"mfg ASSUMED model: removal {removal_cm3:.0f} cm3 at {mrr:g} cm3/min + finish + {SETUP_MIN:g} min/setup; ${RATE_USD_H:g}/h; stock bbox+{STOCK_MARGIN_MM:g} mm at library price"
    ms += [_M("cnc_time_min_est", t_min, Evidence.ASSUMED, src), _M("cnc_cost_usd_est", cost, Evidence.ASSUMED, src)]
    det = dict(process="cnc", setups=[names[i] for i in setups], unreachable_by_dir=dict(zip(names, np.round(unreach, 4).tolist())), notes=notes,
               holes=[dict(d=round(2 * g["R"], 3), depth=round(g["L"], 3)) for g in holes], tap_holes=[dict(m=m, d=d, depth=L) for m, d, L in tap],
               removal_cm3=removal_cm3, time_min=t_min, cost_usd=cost, assumption=src)
    return ms, det


# ---------------------------------------------------------------- injection mold / cast
def _axes13():
    v = [AX6[0], AX6[2], AX6[4]]
    for a, b in ((0, 2), (0, 4), (2, 4)):
        for s in (1, -1):
            x = AX6[a] + s * AX6[b]; v.append(x / np.linalg.norm(x))
    for sy in (1, -1):
        for sz in (1, -1):
            x = np.array([1.0, sy, sz]); v.append(x / np.linalg.norm(x))
    return v


def _pull_eval(mesh, pts, nrm, d):
    """Per-sample undercut flags for a two-part tool pulled along +-d: a face pulls along the side of d its normal looks at."""
    s = nrm @ d
    sg = np.where(s >= 0, 1.0, -1.0)
    ok = _free(mesh, pts, nrm, d) & (s >= 0) | _free(mesh, pts, nrm, -d) & (s < 0)
    vertical = np.abs(s) < 0.0175
    if vertical.any():
        ok[vertical] = (_free(mesh, pts[vertical], nrm[vertical], d) | _free(mesh, pts[vertical], nrm[vertical], -d))
    return ~ok


def mold_analysis(mesh, process: str = "injection_mold", n_samples: int = 2000):
    pts, nrm = _sample(mesh, n_samples)
    best = None
    for d in _axes13():
        und = _pull_eval(mesh, pts, nrm, d)
        s = np.abs(mesh.face_normals @ d); wall = s < 0.7071
        dr = np.degrees(np.arcsin(np.clip(s[wall], 0, 1)))
        w = mesh.area_faces[wall]
        p01 = float(dr[np.argsort(dr)][np.searchsorted(np.cumsum(w[np.argsort(dr)]) / w.sum(), 0.01)]) if w.sum() > 0 else 90.0
        key = (round(und.mean(), 3), -p01)
        if best is None or key < best[0]:
            best = (key, d, und, dr, w, p01)
    _, d, und, dr, w, p01 = best
    lab, k = _clusters(pts[und], 3.0 * np.sqrt(mesh.area / n_samples))
    count = int(sum(1 for i in range(k) if (lab == i).sum() >= 3)) if und.any() else 0
    under1 = float(w[dr < 1.0].sum() / w.sum()) if w.sum() > 0 else 0.0
    ms = [_M("undercut_count", count, src="mfg: clusters of surface not pullable along +-d for the best of 13 pull directions (side-actions needed)"),
          _M("undercut_fraction", und.mean(), src="mfg: sampled surface fraction that is an undercut at the best pull direction")]
    if w.sum() > 0:
        ms += [_M("min_draft_deg", p01, src="mfg: 1st area-percentile of wall draft = asin(|n.pull|) at the best pull direction (0 = vertical)"),
               _M("draft_under1_fraction", under1, src="mfg: wall area fraction with draft < 1 deg")]
    ni = min(len(pts), 700)
    o = pts - nrm * 1e-3
    loc, idx, _ = mesh.ray.intersects_location(o, -nrm, multiple_hits=False)
    notes = []
    det = dict(process=process, pull=[round(float(x), 3) for x in d], undercut_clusters=count, notes=notes)
    if len(idx) >= 50:
        th = np.linalg.norm(loc - o[idx], axis=1)
        keep = th > 1e-3
        th, ii = th[keep], idx[keep]
        lo, med = float(np.percentile(th, 5)), float(np.percentile(th, 50))
        sph = _sphere_thickness(mesh, pts[ii[:ni]], nrm[ii[:ni]], th[:ni])
        hi = float(np.percentile(sph, 95))
        ms += [_M("wall_ratio", hi / lo, src="mfg: p95 inscribed-sphere thickness / p05 inward-ray thickness (robust max/min wall)"),
               _M("wall_thickness_p95_mm", hi, src="mfg: 95th percentile inscribed-sphere thickness (thick sections / hot spots)")]
        thin = th[th < 0.85 * med]
        if len(thin) >= 8 and process in ("injection_mold", "cast"):
            ms.append(_M("rib_wall_ratio", float(np.percentile(thin, 25)) / med, src="mfg HEURISTIC: thin features (< 0.85 x median wall: ribs or thin local walls) 25th-percentile thickness / median wall"))
        det.update(wall_p05=lo, wall_p95=hi, wall_median=med)
    if count:
        notes.append(f"{count} undercut region(s) at the best pull direction {det['pull']}: a 2-part mold needs side-actions/lifters (or redesign)")
    return ms, det


# ---------------------------------------------------------------- sheet metal
def sheet_detect(mesh, n_samples=3000):
    """(thickness_mm, constant_fraction): the modal inward-ray distance and the share of samples within ~4 % of it."""
    d = _thick_stats(mesh, n_samples)
    if len(d) < 20:
        return 0.0, 0.0
    hi = min(float(np.percentile(d, 85)), 50.0)
    h, e = np.histogram(d, bins=np.arange(0, hi + 0.05, 0.05))
    c = (e[:-1] + e[1:]) / 2
    t = float(np.median(d[np.abs(d - c[int(np.argmax(h))]) < 0.06]))
    return t, float(np.mean(np.abs(d - t) < 0.04 * t + 0.03))


def _faces_index(shape):
    from build123d import GeomType
    faces = list(shape.faces())
    emap: dict = {}
    for i, f in enumerate(faces):
        for e in f.edges():
            emap.setdefault(hash(e), []).append(i)
    return faces, emap


def _rot(axis_pt, axis, ang):
    a = axis / np.linalg.norm(axis); K = np.array([[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]])
    R = np.eye(3) + np.sin(ang) * K + (1 - np.cos(ang)) * K @ K
    M = np.eye(4); M[:3, :3] = R; M[:3, 3] = axis_pt - R @ axis_pt
    return M


def _tr(v):
    M = np.eye(4); M[:3, 3] = v
    return M


def _ap(M, p):
    return (M[:3, :3] @ np.asarray(p).T).T + M[:3, 3]


def _wire_pts(w, step=0.25):
    from build123d import PositionMode
    L = w.length
    n = max(24, int(L / step))
    return np.array([_t(w.position_at(i * L / n, PositionMode.LENGTH)) for i in range(n)])


def sheet_analysis(shape, mesh, material: str, k_factor: float | None = None, spec_t: float | None = None):
    """Constant-thickness sheet detection, bends, hole distances and a flat pattern. Returns (measurements, details); details['flat']
    holds the geometry for write_flat_dxf (or {'ok': False, 'reason'})."""
    from build123d import GeomType
    from shapely.geometry import LineString, Point, Polygon
    from shapely.ops import unary_union
    t, frac = sheet_detect(mesh)
    ms = [_M("sheet_constant_fraction", frac, src="mfg: share of inward-ray thicknesses within ~4 % of the modal thickness"),
          _M("sheet_thickness_mm", t, src="mfg: modal inward-ray distance")]
    det = dict(process="sheet_metal", thickness=t, constant_fraction=frac, notes=[], flat={"ok": False, "reason": "not a constant-thickness sheet"})
    notes = det["notes"]
    if t <= 0 or frac < 0.6:
        notes.append(f"constant-thickness sheet not detected (only {frac*100:.0f} % of the surface has a single wall thickness)")
        return ms, det
    ms.append(_M("sheet_nonstandard", float(min(abs(t - s) for s in STD_SHEET_MM) > 0.05), src="mfg: thickness differs > 0.05 mm from the usual stock sizes"))
    faces, emap = _faces_index(shape)
    cyl = [g for g in _cyl_groups(shape) if g["theta"] < 5.2]
    # bends: coaxial partial cylinders with radii R and R+t
    bends = []
    for g in cyl:
        if not g["concave"]:
            continue
        outer = [o for o in cyl if not o["concave"] and abs(o["R"] - g["R"] - t) < 0.06 * t + 0.02 and abs(abs(o["a"] @ g["a"]) - 1) < 1e-6
                 and np.linalg.norm((o["c"] - g["c"]) - ((o["c"] - g["c"]) @ g["a"]) * g["a"]) < 0.02]
        if outer:
            bends.append(dict(r=g["R"], L=g["L"], theta=g["theta"], a=g["a"], c=g["c"]))
    ms.append(_M("bend_count", len(bends), src="mfg: concave/convex coaxial cylinder pairs R, R+t"))
    if bends:
        ms.append(_M("bend_radius_ratio_min", min(b["r"] for b in bends) / t, src="mfg: min inside bend radius / thickness"))
    K = k_factor if k_factor is not None else None
    # ---- unfold the surface graph (planar faces joined through cylinder tangent edges) ----
    try:
        flat = _unfold(shape, faces, emap, t, bends, K)
    except Exception as e:                                           # honest failure, never a wrong pattern
        flat = {"ok": False, "reason": f"unfolding failed: {type(e).__name__}: {e}"[:200]}
    det["flat"] = flat
    if not flat["ok"]:
        notes.append("flat pattern not produced: " + flat["reason"])
        return ms, det
    ev = Evidence.CALCULATED if k_factor is not None else Evidence.ASSUMED
    ksrc = f"K-factor {flat['k']:.2f} " + ("from the spec" if k_factor is not None else "ASSUMED typical air-bend value (set spec.k_factor to the supplier's)")
    L, W = flat["size"]
    ms += [_M("flat_length_mm", L, ev, f"mfg: developed bounding length, {ksrc}"), _M("flat_width_mm", W, ev, f"mfg: developed bounding width, {ksrc}")]
    if flat["hole_edge_mm"] is not None:
        ms.append(_M("sm_hole_edge_ratio_min", flat["hole_edge_mm"] / t, src="mfg: min distance hole edge -> flat outline / thickness"))
    if flat["hole_bend_mm"] is not None:
        ms.append(_M("sm_hole_bend_ratio_min", flat["hole_bend_mm"] / t, src="mfg: min distance hole edge -> bend tangent line / thickness"))
    if flat["flange_min_mm"] is not None:
        ms.append(_M("sm_flange_min_ratio", flat["flange_min_mm"] / t, src="mfg: shortest end flange (tangent line to far edge) / thickness"))
    det["k"] = flat["k"]
    return ms, det


def _unfold(shape, faces, emap, t, bends, K):
    from build123d import GeomType
    from shapely.geometry import LineString, Point, Polygon
    from shapely.ops import unary_union
    if not bends:
        # a flat plate: nothing to unfold; the pattern is its largest face
        pass
    plan = [i for i, f in enumerate(faces) if f.geom_type == GeomType.PLANE]
    cy = [i for i, f in enumerate(faces) if f.geom_type == GeomType.CYLINDER]
    nrm = {i: _t(faces[i].normal_at(faces[i].position_at(0.5, 0.5))) for i in plan}
    # tangent edges of each cylinder face -> its two planar neighbours
    links = {}      # planar index -> [(cyl index, other planar index, tangent edge points on this face)]
    for ci in cy:
        from OCP.BRepAdaptor import BRepAdaptor_Surface
        cyl = BRepAdaptor_Surface(faces[ci].wrapped).Cylinder()
        ad = cyl.Axis().Direction(); a = np.array([ad.X(), ad.Y(), ad.Z()])
        lc = cyl.Axis().Location(); c = np.array([lc.X(), lc.Y(), lc.Z()])
        R = cyl.Radius()
        match = [b for b in bends if abs(abs(b["a"] @ a) - 1) < 1e-6 and np.linalg.norm((b["c"] - c) - ((b["c"] - c) @ a) * a) < 0.02 and (abs(b["r"] - R) < 1e-4 or abs(b["r"] + t - R) < 0.06 * t + 0.02)]
        if not match:
            continue
        te = []
        for e in faces[ci].edges():
            if e.geom_type == GeomType.LINE:
                p0, p1 = (np.array((v.X, v.Y, v.Z)) for v in e.vertices())
                if abs(((p1 - p0) / np.linalg.norm(p1 - p0)) @ a) > 0.999:
                    te.append((e, p0, p1))
        if len(te) != 2:
            continue
        nb = []
        for e, p0, p1 in te:
            q = [j for j in emap[hash(e)] if j in nrm and j != ci]
            if len(q) != 1:
                raise ValueError("tangent edge without a single planar neighbour")
            nb.append((q[0], p0, p1))
        (P, p0, p1), (Q, q0, q1) = nb
        th = float(np.arccos(np.clip(nrm[P] @ nrm[Q], -1, 1)))
        links.setdefault(P, []).append(dict(cyl=ci, other=Q, tp=(p0, p1), tq=(q0, q1), a=a, c=c, b=match[0], th=th))
        links.setdefault(Q, []).append(dict(cyl=ci, other=P, tp=(q0, q1), tq=(p0, p1), a=a, c=c, b=match[0], th=th))
    root = max((i for i in plan if i in links or not bends), key=lambda i: faces[i].area)
    n0 = nrm[root]; o0 = _t(faces[root].position_at(0.5, 0.5))
    ref = np.array([1.0, 0, 0]) if abs(n0[0]) < 0.9 else np.array([0, 1.0, 0])
    u = np.cross(ref, n0); u /= np.linalg.norm(u); v = np.cross(n0, u)
    M0 = np.eye(4); M0[:3, :3] = np.array([u, v, n0]); M0[:3, 3] = -M0[:3, :3] @ o0
    Mf = {root: M0}; stack = [root]; strips, blines, nbend = [], [], 0
    kused = []
    while stack:
        P = stack.pop()
        for lk in links.get(P, []):
            Q = lk["other"]
            if Q in Mf:
                continue
            b = lk["b"]; r_in = b["r"]
            k = K if K is not None else k_factor_for(r_in / t); kused.append(k)
            BA = lk["th"] * (r_in + k * t)
            a = lk["a"]; tp0, tp1 = lk["tp"]; mid = (tp0 + tp1) / 2
            cP = _t(faces[P].center())
            w = np.cross(a, nrm[P]); w /= np.linalg.norm(w)
            if (cP - mid) @ w > 0:
                w = -w
            for sg in (1, -1):
                R = _rot(lk["c"], a, sg * lk["th"])
                if (R[:3, :3] @ nrm[Q]) @ nrm[P] > 0.999:
                    break
            else:
                raise ValueError("bend normals do not unfold (non-cylindrical or inconsistent sheet)")
            MQ = Mf[P] @ _tr(BA * w) @ R
            Mf[Q] = MQ; stack.append(Q); nbend += 1
            tq0, tq1 = lk["tq"]
            p_a, p_b = _ap(Mf[P], [tp0, tp1]); q_a, q_b = _ap(MQ, [tq0, tq1])
            strips.append(Polygon([p_a[:2], p_b[:2], q_b[:2], q_a[:2]]).buffer(0))
            blines += [(tuple(p_a[:2]), tuple(p_b[:2])), (tuple(q_a[:2]), tuple(q_b[:2]))]
    # which planar faces belong to this surface side: only those reached from the root (the other side is the mirror image)
    polys, circles, ends = [], [], []
    for i, M in Mf.items():
        f = faces[i]
        outer = _ap(M, _wire_pts(f.outer_wire()))[:, :2]
        holes = []
        for iw in f.inner_wires():
            es = list(iw.edges())
            if len(es) == 1 and es[0].geom_type == GeomType.CIRCLE:
                cc = _ap(M, [_t(es[0].arc_center)])[0][:2]
                circles.append((float(cc[0]), float(cc[1]), float(es[0].radius)))
                holes.append(Point(cc).buffer(es[0].radius, 64).exterior.coords[:])
            else:
                holes.append(_ap(M, _wire_pts(iw))[:, :2])
        polys.append(Polygon(outer, holes).buffer(0))
        if len(links.get(i, [])) == 1:
            tp0, tp1 = links[i][0]["tp"]
            la, lb = _ap(M, [tp0, tp1])
            ends.append(float(max(LineString([la[:2], lb[:2]]).distance(Point(p)) for p in outer)))
    g = unary_union(polys + strips).buffer(0.005).buffer(-0.005)
    if g.geom_type != "Polygon":
        raise ValueError("developed shape is not one connected piece")
    g = g.simplify(0.005)
    bl = [LineString(l) for l in blines]
    he = hb = None
    if g.interiors:
        ext = LineString(g.exterior.coords)
        rings = [LineString(r.coords) for r in g.interiors]
        he = min(r.distance(ext) for r in rings)
        if bl:
            hb = min(r.distance(l) for r in rings for l in bl)
    minx, miny, maxx, maxy = g.bounds
    size = sorted((maxx - minx, maxy - miny), reverse=True)
    return dict(ok=True, outline=[tuple(p) for p in g.exterior.coords], holes=[[tuple(p) for p in r.coords] for r in g.interiors], circles=circles,
                bend_lines=blines, size=size, k=float(np.mean(kused)) if kused else 0.0, hole_edge_mm=he, hole_bend_mm=hb,
                flange_min_mm=min(ends) if ends else None, bends=nbend, area=float(g.area), bbox=(minx, miny, maxx, maxy))


def write_flat_dxf(flat: dict, path: Path) -> Path:
    """Flat pattern as DXF (mm): CUT layer = outline + holes (round holes as circles), BEND layer = bend tangent lines."""
    import ezdxf
    if not flat.get("ok"):
        raise ValueError(flat.get("reason", "no flat pattern"))
    doc = ezdxf.new("R2010", setup=True); doc.units = 4
    doc.layers.add("CUT", color=7); doc.layers.add("BEND", color=5)
    msp = doc.modelspace()
    minx, miny = flat["bbox"][:2]
    sh = lambda p: (p[0] - minx, p[1] - miny)
    msp.add_lwpolyline([sh(p) for p in flat["outline"]], close=True, dxfattribs={"layer": "CUT"})
    circ = flat["circles"]
    for cx, cy, r in circ:
        msp.add_circle(sh((cx, cy)), r, dxfattribs={"layer": "CUT"})
    for h in flat["holes"]:
        if not any(abs(np.mean([p[0] for p in h]) - cx) < 0.05 and abs(np.mean([p[1] for p in h]) - cy) < 0.05 for cx, cy, _ in circ):
            msp.add_lwpolyline([sh(p) for p in h], close=True, dxfattribs={"layer": "CUT"})
    for a, b in flat["bend_lines"]:
        msp.add_line(sh(a), sh(b), dxfattribs={"layer": "BEND"})
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    doc.saveas(str(path))
    return path


# ---------------------------------------------------------------- entry points
def analyze(step: Path, process: str, material: str = "Al6061-T6", k_factor: float | None = None, spec_t: float | None = None):
    """Run the analysis of `process` on a STEP file. Returns (measurements, details)."""
    if process not in PROCESSES:
        raise ValueError(f"unknown process {process!r}; have {PROCESSES}")
    mesh = mesh_of(step)
    if process == "cnc":
        return cnc_analysis(shape_of(step), mesh, material)
    if process == "sheet_metal":
        return sheet_analysis(shape_of(step), mesh, material, k_factor, spec_t)
    return mold_analysis(mesh, process)


def render_mfg(det: dict, ms: list[Measurement]) -> list[str]:
    lines = [f"{m.metric} = {m.value:.5g}  [{m.evidence.value}]" for m in ms]
    p = det["process"]
    if p == "cnc":
        lines.append(f"setups (3-axis, flip/index): {', '.join(det['setups']) or 'none'}; unreachable by direction: {det['unreachable_by_dir']}")
        lines.append(f"ASSUMED estimate: {det['time_min']:.0f} min, ${det['cost_usd']:.0f} ({det['assumption']})")
    elif p == "sheet_metal":
        f = det["flat"]
        lines.append(f"flat pattern: {f['size'][0]:.2f} x {f['size'][1]:.2f} mm, {f['bends']} bend(s), K {f['k']:.2f}" if f["ok"] else f"flat pattern: not produced ({f['reason']})")
    else:
        lines.append(f"best pull direction {det['pull']}; undercut regions {det['undercut_clusters']}")
    lines += [f"NOTE: {n}" for n in det["notes"]]
    return lines


def mfg_md(name: str, process: str, det: dict, ms: list[Measurement], advice: list[str], files: dict) -> str:
    out = [f"# Manufacturing report: {name}", "", f"Process: **{process}**. Geometry values are calculated from the STEP; items marked assumed come from a stated model, not a measurement.", ""]
    if process == "cnc":
        out += ["## Setups", f"3-axis setups needed: {len(det['setups'])} ({', '.join(det['setups']) or 'none'}).",
                f"Estimate (**assumed**): {det['time_min']:.0f} min, about ${det['cost_usd']:.0f} per part. Model: {det['assumption']}.", ""]
    if process == "sheet_metal" and det.get("flat", {}).get("ok"):
        f = det["flat"]
        out += ["## Flat pattern", f"{f['size'][0]:.2f} x {f['size'][1]:.2f} mm, thickness {det['thickness']:.2f} mm, {f['bends']} bend(s), K-factor {f['k']:.2f} "
                "(**assumed** unless the spec gave one). Files: " + ", ".join(files) if files else "", ""]
    out += ["## Measurements", "| metric | value | evidence |", "|---|---|---|"] + [f"| {m.metric} | {m.value:.4g} | {m.evidence.value} |" for m in ms]
    out += ["", "## Issues and advice"] + ([f"- {a}" for a in advice] or ["- none flagged by the rules"]) + [f"- {n}" for n in det.get("notes", [])]
    out += ["", "Limits: point-wise visibility (no tool/holder collision), no toolpath, flow or shrinkage simulation; thresholds are rules of thumb (knowledge/manufacturing.md)."]
    return "\n".join(out) + "\n"


def export_mfg(project, out, step=None) -> dict:
    """MFG.md (+ flat_pattern.dxf for sheet metal) for a mechanical project whose process is not a print process. Returns {name: file}."""
    from types import SimpleNamespace
    from oresme.harness.history import installed_spec
    from oresme.harness.rules import advisories, mfg_process
    project, out = Path(project), Path(out)
    sp = installed_spec(project)
    spec = SimpleNamespace(discipline="mechanical", material=sp.get("material", ""), process=sp.get("process", ""), load_cases=[], thermal_cases=[],
                           cutter_dia_mm=sp.get("cutter_dia_mm"), draft_deg=sp.get("draft_deg"), sheet_thickness_mm=sp.get("sheet_thickness_mm"),
                           k_factor=sp.get("k_factor"), supports_allowed=True, service_temp_c=None)
    proc = mfg_process(spec) if sp else None
    if not proc:
        return {}
    step = Path(step or project / "design.step")
    ms, det = analyze(step, proc, spec.material or "Al6061-T6", spec.k_factor, spec.sheet_thickness_mm)
    files = {}
    if proc == "sheet_metal" and det["flat"].get("ok"):
        write_flat_dxf(det["flat"], out / "flat_pattern.dxf")
        files["flat_pattern.dxf"] = "flat_pattern.dxf"
    adv = [a for a in advisories(spec, ms)]
    (out / "MFG.md").write_text(mfg_md(project.name, proc, det, ms, adv, files))
    files["MFG.md"] = "MFG.md"
    return files
