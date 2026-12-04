"""Linear-elastic static FEA on STEP geometry (gmsh meshing + scikit-fem, quadratic tetrahedra).

Units are mm, N, MPa (N/mm^2). Assumptions baked in and always reported: isotropic linear-elastic material,
small deformation, ideal rigid supports, uniform traction loads. Results are SIMULATED evidence, not proof.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from oresme.harness.requirements import Evidence
from oresme.harness.validation import Measurement


MAX_ELEMENTS = 40_000  # quadratic tets: bounds memory so a direct solve cannot take the process down


class FeaError(RuntimeError):
    pass


@dataclass(frozen=True)
class Region:
    """A planar boundary region: all boundary facets whose centre has coordinate `axis` at the bbox
    `side` ("min"/"max") within `tol`, or at an explicit `value`."""
    axis: str            # "x" | "y" | "z"  (for kind="hole": the hole axis)
    side: str = "min"    # "min" | "max" | "value"
    value: float = 0.0
    tol: float = 1e-3
    kind: str = "plane"  # "plane" | "hole": boundary facets within r+tol of a hole axis at (x, y) from the bbox min corner
    x: float = 0.0
    y: float = 0.0
    r: float = 0.0


@dataclass(frozen=True)
class Load:
    region: Region
    force: tuple[float, float, float]  # total force in N, spread uniformly over the region


@dataclass
class FeaResult:
    measurements: list[Measurement]
    n_nodes: int
    n_elements: int
    assumptions: list[str]
    extra: dict = field(default_factory=dict)   # per-element arrays for multi-material / anisotropy post-processing


def _mesh_stl(stl: Path, mesh_size: float):
    """Cached by (file hash, size): fTetWild is not deterministic, and a reference must be measured on the SAME mesh every time."""
    import hashlib
    cache = Path(__file__).resolve().parents[3] / "lab" / ".cache" / "meshes"
    key = hashlib.sha256(Path(stl).read_bytes()).hexdigest()[:16] + f"_{mesh_size:g}.npz"
    f = cache / key
    if f.exists():
        z = np.load(f)
        return z["p"], z["t"]
    p, t = _mesh_stl_uncached(stl, mesh_size)
    cache.mkdir(parents=True, exist_ok=True)
    np.savez(f, p=p, t=t)
    return p, t


def _mesh_stl_uncached(stl: Path, mesh_size: float):
    """Robust tetrahedralisation of a (possibly dirty) professional STL with fTetWild. The result must
    reproduce the surface mesh's volume, otherwise the reference is rejected rather than silently mis-analysed."""
    import pytetwild
    import trimesh
    m = trimesh.load_mesh(stl)
    if not m.is_watertight:
        raise FeaError("STL is not watertight; cannot build a solid for FEA")
    diag = float(np.linalg.norm(m.extents))
    v, t = pytetwild.tetrahedralize(m.vertices, m.faces, edge_length_fac=mesh_size / diag, optimize=True, coarsen=True)
    a, b, c, d = (v[t[:, i]] for i in range(4))
    vol = float(np.abs(np.einsum("ij,ij->i", b - a, np.cross(c - a, d - a))).sum() / 6)
    if abs(vol - abs(m.volume)) / max(abs(m.volume), 1e-9) > 0.03:
        raise FeaError(f"STL volume mesh inconsistent: tets {vol:.1f} vs surface {abs(m.volume):.1f} mm3")
    return np.asarray(v).T.copy(), np.asarray(t, dtype=np.int64).T.copy()


def _mesh_step_inproc(step: Path, mesh_size: float):
    if Path(step).suffix.lower() == ".stl":
        return _mesh_stl(step, mesh_size)
    import gmsh
    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("part")
        vols = [v for v in gmsh.model.occ.importShapes(str(step)) if v[0] == 3]
        if len(vols) > 1:       # assembly of several solids: fragment into ONE conformal (bonded) mesh, whatever the materials
            gmsh.model.occ.fragment(vols[:1], vols[1:])
        gmsh.model.occ.synchronize()
        gmsh.option.setNumber("Mesh.MeshSizeMax", mesh_size)
        gmsh.option.setNumber("Mesh.MeshSizeMin", mesh_size * 0.25)
        gmsh.model.mesh.generate(3)
        tags, xyz, _ = gmsh.model.mesh.getNodes()
        types, _, ntags = gmsh.model.mesh.getElements(3)
        if 4 not in list(types):
            raise FeaError("gmsh produced no tetrahedra")
        tets = np.array(ntags[list(types).index(4)], dtype=np.int64).reshape(-1, 4)
        idx = {int(t): i for i, t in enumerate(tags)}
        t = np.vectorize(idx.__getitem__)(tets)
        pts = np.asarray(xyz).reshape(-1, 3)
        return pts.T.copy(), t.T.copy()
    finally:
        gmsh.finalize()


def _selfcrash(*_a):   # test hook: simulates a native segfault in the child
    import os
    os._exit(139)


def _mesh_worker(conn, fn: str, args: tuple):
    try:
        conn.send(("ok", globals()[fn](*args)))
    except BaseException as e:  # noqa: BLE001
        conn.send(("err", f"{type(e).__name__}: {e}"))


def _isolated(fn: str, *args, timeout: float = 600.0):
    """Run a gmsh/OCC meshing function in a child process: a native crash (segfault in OCC booleans on a bad assembly) must become a
    FeaError for that analysis, never take the whole run down."""
    import multiprocessing as mp
    ctx = mp.get_context("spawn")
    a, b = ctx.Pipe(duplex=False)
    proc = ctx.Process(target=_mesh_worker, args=(b, fn, args), daemon=True)
    proc.start(); b.close()
    try:
        got = a.recv() if a.poll(timeout) else None
    except EOFError:
        got = None
    proc.join(5)
    if proc.is_alive():
        proc.kill()
    if got is None:
        raise FeaError(f"meshing crashed or timed out (exit code {proc.exitcode}): the assembly geometry is not meshable by the boolean kernel; simplify or separate overlapping solids")
    if got[0] == "err":
        if got[1].startswith("FeaError: "):
            raise FeaError(got[1][len("FeaError: "):])
        raise FeaError(f"meshing failed: {got[1]}")
    return got[1]


def _mesh_step(step: Path, mesh_size: float):
    return _isolated("_mesh_step_inproc", Path(step), mesh_size)


def _mesh_step_parts(step: Path, mesh_size: float, parts: list[dict]):
    return _isolated("_mesh_step_parts_inproc", Path(step), mesh_size, parts)


def check_bonded(p, t, anchored, what: str = "fixed support") -> int:
    """Refuse (FeaError, never a number) when the tet mesh has a connected component with no anchored vertex: a solid that is a FLOATING body
    (does not touch/overlap the part carrying the constraint) would otherwise give rigid-body-mode garbage. p (3,n), t (4,m), anchored: bool (n,).
    Returns the number of connected bodies."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    n = p.shape[1]
    c = np.concatenate([t[1], t[2], t[3]]); r = np.concatenate([t[0], t[0], t[0]])
    nc, comp = connected_components(coo_matrix((np.ones(len(r)), (r, c)), shape=(n, n)), directed=False)
    used = np.unique(t)
    bad = [k for k in np.unique(comp[used]) if not anchored[comp == k].any()]
    if bad:
        cen = [np.round(p[:, (comp == k)].mean(axis=1), 1).tolist() for k in bad]
        raise FeaError(f"{len(bad)} solid(s) are FLOATING bodies, disconnected from the {what} (they neither touch nor overlap the constrained part), "
                       f"around {cen} mm: the result would be meaningless. Make the solids touch/overlap (bonded contact is meshed automatically) "
                       "or analyse the constrained part alone.")
    return len(np.unique(comp[used]))


def load_parts(step) -> list[dict] | None:
    """Per-solid label/volume/density/COM written by the CAD worker next to the STEP (None for foreign STEP/STL)."""
    import json
    f = Path(step).with_name("parts.json")
    try:
        return json.loads(f.read_text()) if f.exists() and Path(step).suffix.lower() != ".stl" else None
    except (OSError, ValueError):
        return None


def _mesh_step_parts_inproc(step: Path, mesh_size: float, parts: list[dict]):
    """Like _mesh_step, but the solids are fragmented into a CONFORMAL mesh (perfectly bonded interfaces) and every tet gets the index
    of the part (position in `parts`) it belongs to. Solids are matched to parts by centre of mass, so STEP order does not matter.
    Where solids overlap, the first part claims the shared volume."""
    import gmsh
    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("asm")
        vols = gmsh.model.occ.importShapes(str(step))
        gmsh.model.occ.synchronize()
        vols = [v for v in vols if v[0] == 3]
        pc = np.array([p["com"] for p in parts], float)
        owner = []
        for d, tag in vols:
            c = np.array(gmsh.model.occ.getCenterOfMass(d, tag))
            owner.append(int(np.argmin(np.linalg.norm(pc - c, axis=1))))
        if len(vols) > 1:
            _, outmap = gmsh.model.occ.fragment(vols[:1], vols[1:])
            gmsh.model.occ.synchronize()
        else:
            outmap = [vols]
        gmsh.option.setNumber("Mesh.MeshSizeMax", mesh_size)
        gmsh.option.setNumber("Mesh.MeshSizeMin", mesh_size * 0.25)
        gmsh.model.mesh.generate(3)
        tags, xyz, _ = gmsh.model.mesh.getNodes()
        idx = {int(t): i for i, t in enumerate(tags)}
        claimed, tets, lab = set(), [], []
        for (d, tag), om, own in zip(vols, outmap, owner):
            for _, vt in om:
                if vt in claimed:
                    continue
                claimed.add(vt)
                types, _, nt = gmsh.model.mesh.getElements(3, vt)
                if 4 in list(types):
                    a = np.array(nt[list(types).index(4)], dtype=np.int64).reshape(-1, 4)
                    tets.append(np.vectorize(idx.__getitem__)(a)); lab.append(np.full(len(a), own))
        if not tets:
            raise FeaError("gmsh produced no tetrahedra")
        return np.asarray(xyz).reshape(-1, 3).T.copy(), np.vstack(tets).T.copy(), np.concatenate(lab)
    finally:
        gmsh.finalize()


def element_fields(lab: np.ndarray, parts: list[dict], part_mats: dict, attr) -> np.ndarray:
    """Per-element array of attr(material) from the per-element part index; part_mats maps part label -> Material."""
    vals = np.array([attr(part_mats[p["label"]]) for p in parts], float)
    return vals[lab]


def elastic_form(basis, lam_el, mu_el):
    """Linear-elasticity stiffness with per-element Lame parameters (arrays of length n_elements)."""
    from skfem import BilinearForm
    from skfem.helpers import ddot, div, sym_grad
    nq = basis.X.shape[1]
    L, Mu = np.repeat(lam_el[:, None], nq, 1), np.repeat(mu_el[:, None], nq, 1)

    @BilinearForm
    def f(u, v, w):
        return 2 * w["mu"] * ddot(sym_grad(u), sym_grad(v)) + w["lam"] * div(u) * div(v)
    return f.assemble(basis, mu=Mu, lam=L)


def run_static(step: Path, E: float, nu: float, fixed: list[Region], loads: list[Load],
               mesh_size: float, force_dir: tuple[float, float, float] | None = None,
               max_elements: int = MAX_ELEMENTS, parts: list[dict] | None = None, part_mats: dict | None = None,
               build_dir: tuple[float, float, float] | None = None) -> FeaResult:
    """E in MPa. `force_dir` (unit vector) selects the direction in which `deflection_mm` is reported
    (defaults to the direction of the total applied force)."""
    from skfem import Basis, ElementTetP2, ElementVector, FacetBasis, LinearForm, MeshTet, condense, solve
    from skfem.models.elasticity import lame_parameters, linear_elasticity

    lab = None
    if parts and part_mats:     # per-part materials: conformal bonded mesh, per-element E / nu
        p, t, lab = _mesh_step_parts(Path(step), mesh_size, parts)
    else:
        p, t = _mesh_step(Path(step), mesh_size)
    if t.shape[1] > max_elements:
        suggest = mesh_size * (t.shape[1] / max_elements) ** (1 / 3) * 1.15
        raise FeaError(f"mesh too large: {t.shape[1]} elements at mesh_size={mesh_size:g} (limit {max_elements}); "
                       f"retry with mesh_size >= {suggest:.2f}")
    mesh = MeshTet(p, t)
    elem = ElementVector(ElementTetP2())
    basis = Basis(mesh, elem)
    if lab is not None:
        Ee, ne = element_fields(lab, parts, part_mats, lambda m: m.E_mpa), element_fields(lab, parts, part_mats, lambda m: m.nu)
        lam = (Ee * ne / ((1 + ne) * (1 - 2 * ne)))[:, None]
        mu = (Ee / (2 * (1 + ne)))[:, None]
        K = elastic_form(basis, lam[:, 0], mu[:, 0])
    else:
        lam, mu = lame_parameters(E, nu)
        K = linear_elasticity(lam, mu).assemble(basis)

    lo, hi = p.min(axis=1), p.max(axis=1)
    ax = {"x": 0, "y": 1, "z": 2}

    def facets(r: Region):
        a = ax[r.axis]
        if r.kind == "hole":      # bolt-hole wall + washer annulus: a clamped fastener
            i, j = [k for k in range(3) if k != a]
            cx, cy = lo[i] + r.x, lo[j] + r.y
            f = mesh.facets_satisfying(lambda x: (x[i] - cx) ** 2 + (x[j] - cy) ** 2 <= (r.r + r.tol) ** 2, boundaries_only=True)
            if len(f) == 0:
                raise FeaError(f"hole region at ({r.x},{r.y}) r={r.r} selects no boundary facets")
            return f
        target = lo[a] if r.side == "min" else hi[a] if r.side == "max" else r.value
        f = mesh.facets_satisfying(lambda x: np.abs(x[a] - target) <= r.tol, boundaries_only=True)
        if len(f) == 0:
            raise FeaError(f"region {r} selects no boundary facets (bbox {lo}..{hi})")
        return f

    D = np.unique(np.concatenate([basis.get_dofs(facets(r)).all() for r in fixed])) if fixed else np.array([], int)
    if D.size == 0:
        raise FeaError("no fixed support: the problem is unconstrained")
    f = np.zeros(basis.N)
    total = np.zeros(3)
    for L in loads:
        fb = FacetBasis(mesh, elem, facets=facets(L.region))
        area = float(np.sum(fb.dx))
        tr = np.array(L.force, float) / area

        @LinearForm
        def trac(v, w, tr=tr):
            return tr[0] * v.value[0] + tr[1] * v.value[1] + tr[2] * v.value[2]

        f += trac.assemble(fb)
        total += np.array(L.force, float)

    check_bonded(p, t, np.isin(basis.nodal_dofs[0], D))
    u = solve(*condense(K, f, D=D))
    # equilibrium check: reactions at constrained dofs must balance the applied load
    residual = K @ u - f
    comp = np.full(basis.N, -1)
    for c in range(3):
        comp[basis.nodal_dofs[c]] = c
        comp[basis.edge_dofs[c]] = c
    reaction = np.array([residual[D][comp[D] == c].sum() for c in range(3)])
    ftot = np.linalg.norm(total)
    eq_err = float(np.linalg.norm(reaction + total) / ftot) if ftot > 0 else 0.0

    # displacement at vertices (nodal dofs come first in the P2 ordering)
    U = np.vstack([u[basis.nodal_dofs[c]] for c in range(3)])
    mag = np.linalg.norm(U, axis=0)
    d = np.array(force_dir if force_dir is not None else (total / ftot if ftot else (0, 0, 1)), float)
    d = d / np.linalg.norm(d)
    along = d @ U

    # von Mises at quadrature points
    gradu = basis.interpolate(u).grad                      # (3,3,nel,nqp)
    eps = 0.5 * (gradu + gradu.transpose(1, 0, 2, 3))
    tr_e = eps[0, 0] + eps[1, 1] + eps[2, 2]
    sig = 2 * mu * eps
    for i in range(3):
        sig[i, i] += lam * tr_e
    s = sig
    vm = np.sqrt(0.5 * ((s[0, 0] - s[1, 1]) ** 2 + (s[1, 1] - s[2, 2]) ** 2 + (s[2, 2] - s[0, 0]) ** 2)
                 + 3 * (s[0, 1] ** 2 + s[1, 2] ** 2 + s[0, 2] ** 2))

    extra = {"vm_el": vm.max(axis=1), "lab": lab}
    if build_dir is not None:      # interlayer stress: traction on the layer plane (normal n = build direction)
        n = np.array(build_dir, float); n /= np.linalg.norm(n)
        trac = np.einsum("ijeq,j->ieq", s, n)
        snn = np.einsum("ieq,i->eq", trac, n)
        tau2 = np.maximum((trac ** 2).sum(axis=0) - snn ** 2, 0)
        extra["interlayer_el"] = np.sqrt(np.maximum(snn, 0) ** 2 + 3 * tau2).max(axis=1)
    src = f"scikit-fem P2 tets, h={mesh_size:g} mm"
    ms = [
        Measurement("max_displacement_mm", float(mag.max()), Evidence.SIMULATED, src),
        Measurement("deflection_mm", float(np.abs(along).max()), Evidence.SIMULATED, src),
        Measurement("max_von_mises_mpa", float(vm.max()), Evidence.SIMULATED, src),
        Measurement("equilibrium_error", eq_err, Evidence.CALCULATED, "sum of reactions vs applied load"),
    ]
    assumptions = [
        "isotropic linear-elastic material", "small deformation / linear statics",
        "supports are perfectly rigid", "loads are uniform traction over the selected region",
        "peak von Mises near supports and sharp corners is mesh-dependent (stress singularities)",
    ]
    if lab is not None:
        assumptions.append("per-part materials with perfectly bonded (conformal) interfaces; overlapping volume belongs to the first part")
    return FeaResult(ms, int(p.shape[1]), int(t.shape[1]), assumptions, extra)


def run_static_auto(step: Path, E: float, nu: float, fixed, loads, mesh_size: float, **kw) -> tuple[FeaResult, float]:
    """Like run_static, but coarsens the mesh to fit the element limit. Returns (result, mesh_size_used)."""
    import re
    h = mesh_size
    for _ in range(4):
        try:
            return run_static(step, E, nu, fixed, loads, h, **kw), h
        except FeaError as e:
            m = re.search(r"mesh_size >= ([0-9.]+)", str(e))
            if not m:
                raise
            h = float(m.group(1))
    raise FeaError("could not fit mesh within element limit")
