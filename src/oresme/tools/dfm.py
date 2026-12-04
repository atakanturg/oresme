"""Manufacturability metrics measured from the geometry (tessellated mesh).

min_wall_thickness_mm is an APPROXIMATION (inward ray sampling on a tessellated surface): it can miss
the thinnest spot between samples, so it is reported as an upper bound on the true minimum.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

from oresme.harness.requirements import Evidence
from oresme.harness.validation import Measurement


def _mesh_from_step(step: Path, tol: float = 0.05):
    import tempfile

    import trimesh
    from build123d import export_stl, import_step
    shape = import_step(str(step))
    with tempfile.TemporaryDirectory() as d:
        stl = Path(d) / "m.stl"
        export_stl(shape, str(stl), tolerance=tol, angular_tolerance=0.2)
        mesh = trimesh.load_mesh(stl)
        sol = list(shape.solids())
        if len(sol) > 1:       # assembly: also keep each solid's own mesh so the print analysis can treat the parts one by one
            kids = list(getattr(shape, "children", []) or [])
            names = [(k.label or f"s{i}") for i, k in enumerate(kids)] if len(kids) == len(sol) else [f"s{i}" for i in range(len(sol))]
            parts = []
            for i, (nm, so) in enumerate(zip(names, sol)):
                f = Path(d) / f"p{i}.stl"
                export_stl(so, str(f), tolerance=tol, angular_tolerance=0.2)
                parts.append((nm if nm not in [q[0] for q in parts] else f"{nm}_{i}", trimesh.load_mesh(f)))
            mesh.metadata["parts"] = parts
        return mesh


def dfm_measurements(step: Path, overhang_deg: float = 45.0, samples: int = 4000, seed: int = 0, features: list | None = None) -> list[Measurement]:
    return metrics_from_mesh(_mesh_from_step(step), overhang_deg, samples, seed, features)


def metrics_from_mesh(mesh, overhang_deg: float = 45.0, samples: int = 4000, seed: int = 0, features: list | None = None) -> list[Measurement]:
    """Same analysis for our own parts (tessellated from B-rep) and professional STL references."""
    np.random.seed(seed)

    pts, fidx = mesh.sample(samples, return_index=True, seed=seed)
    normals = mesh.face_normals[fidx]
    origins = pts - normals * 1e-4
    hits_loc, ray_idx, _ = mesh.ray.intersects_location(origins, -normals, multiple_hits=False)
    if len(ray_idx):
        d = np.linalg.norm(hits_loc - origins[ray_idx], axis=1)
        d = d[d > 1e-3]
        min_wall = float(d.min()) if d.size else float("nan")
        p05_wall = float(np.percentile(d, 5)) if d.size else float("nan")   # robust to chamfer/fillet ray artefacts
    else:
        min_wall = p05_wall = float("nan")

    # FDM overhang: faces looking downward more steeply than the threshold, excluding the bed contact plane
    zmin = mesh.bounds[0][2]
    nz = mesh.face_normals[:, 2]
    down = nz < -np.cos(np.radians(overhang_deg))
    on_bed = np.isclose(mesh.triangles_center[:, 2], zmin, atol=1e-3)
    overhang = float(mesh.area_faces[down & ~on_bed].sum())

    src = "tessellated-mesh analysis"
    feats = feature_measurements(mesh, features) if features else []
    return feats + [
        Measurement("min_wall_thickness_mm", min_wall, Evidence.CALCULATED, src + " (approx, ray sampling; noisy at chamfers)"),
        Measurement("wall_thickness_p05_mm", p05_wall, Evidence.CALCULATED, src + " (5th percentile of inward-ray distances)"),
        Measurement("overhang_area_mm2", overhang, Evidence.CALCULATED, f"{src} (>{overhang_deg:g} deg, bed excluded)"),
        Measurement("surface_area_mm2", float(mesh.area), Evidence.CALCULATED, src),
    ]


def slice_holes(mesh, axis: str = "z", levels=(0.25, 0.5, 0.75), min_circularity: float = 0.88):
    """Through-holes along `axis`, measured on the mesh: circular interior loops that persist at several slice heights.
    Returns [(x, y, diameter)] with x/y relative to the bbox minimum corner of the two other axes, so a builder's
    placement offset does not matter. Identical code runs on professional STL meshes and on our own tessellated parts."""
    import numpy as np
    k = {"x": 0, "y": 1, "z": 2}[axis]
    other = [i for i in range(3) if i != k]
    lo, hi = mesh.bounds
    found = []
    for lev in levels:
        z0 = lo[k] + lev * (hi[k] - lo[k])
        origin = np.zeros(3); origin[k] = z0
        normal = np.zeros(3); normal[k] = 1
        sec = mesh.section(plane_origin=origin, plane_normal=normal)
        if sec is None:
            return []
        # world -> (u, v, w) with u,v the two other axes in order
        T = np.eye(4); T[:3, :3] = np.eye(3)[[other[0], other[1], k]]
        T[:3, 3] = -np.array([0, 0, z0])
        planar, _ = sec.to_planar(to_2D=T, check=False)
        holes = []
        for poly in planar.polygons_full:
            for ring in poly.interiors:
                from shapely.geometry import Polygon
                p = Polygon(ring)
                if p.length <= 0:
                    continue
                circ = 4 * np.pi * p.area / p.length ** 2
                if circ >= min_circularity:
                    c = p.centroid
                    holes.append((c.x - lo[other[0]], c.y - lo[other[1]], 2 * np.sqrt(p.area / np.pi)))
        found.append(holes)
    out = []
    for h in found[0]:
        if all(any(abs(h[0] - g[0]) < 0.3 and abs(h[1] - g[1]) < 0.3 and abs(h[2] - g[2]) < 0.3 for g in lvl) for lvl in found[1:]):
            out.append(tuple(round(float(v), 3) for v in h))
    return sorted(out)


def feature_measurements(mesh, features: list[dict]) -> list[Measurement]:
    """features: [{"id","x","y","d","tol","axis"?}] positions relative to the bbox minimum corner (see slice_holes).
    feature_<id> = 1 when a through-hole of that diameter sits at that position within tol, else 0."""
    out = []
    by_axis: dict[str, list] = {}
    for f in features:
        ax = f.get("axis", "z")
        if ax not in by_axis:
            by_axis[ax] = slice_holes(mesh, ax)
        tol = float(f.get("tol", 0.3))
        ok = any(abs(h[0] - f["x"]) <= tol and abs(h[1] - f["y"]) <= tol and abs(h[2] - f["d"]) <= max(tol, 0.2) for h in by_axis[ax])
        out.append(Measurement(f"feature_{f['id']}", 1.0 if ok else 0.0, Evidence.CALCULATED, "mesh slicing (through-hole at position)"))
    out.append(Measurement("through_holes_z", float(len(by_axis.get("z", slice_holes(mesh, "z")))), Evidence.CALCULATED, "mesh slicing"))
    return out
