"""Modal, linear-buckling and steady thermal analyses on the same scikit-fem P2 tet pipeline as fea.py.

Units: mm, N, MPa, tonne (density g/cm3 * 1e-9), W, K. All results are SIMULATED evidence under idealised
assumptions (rigid supports, linear elasticity, constant h, no radiation) that callers must report.
"""
from __future__ import annotations

import re
from pathlib import Path

import numpy as np

from oresme.harness.requirements import Evidence
from oresme.harness.validation import Measurement

from .fea import check_bonded, FeaError, Load, MAX_ELEMENTS, Region, FeaResult, _mesh_step, _mesh_step_parts, element_fields, elastic_form

# thermal conductivity W/(m K) now lives in the sourced library (oresme.calc.materials); kept as a name->k view for older callers
from oresme.calc.materials import MATERIALS as _LIB  # noqa: E402

THERMAL_K = {n: m.k_w_mk for n, m in _LIB.items()}

MODAL_ASSUMPTIONS = ["isotropic linear-elastic material", "supports are perfectly rigid (ideal clamp)", "undamped free vibration, no preload",
                     "mass is the consistent mass of the modelled solid only (no attached parts)"]
BUCKLE_ASSUMPTIONS = ["linear (bifurcation) buckling: factor multiplies the load case; imperfections, plasticity and post-buckling ignored",
                      "supports are perfectly rigid", "factor is an upper bound for real parts (knock-down for imperfections is not applied)"]
THERMAL_ASSUMPTIONS = ["steady state, constant conductivity", "convection with a constant heat-transfer coefficient h (a correlation, +/-30% in reality)",
                       "no radiation unless stated", "perfect thermal contact at fixed-temperature faces and heat-source footprints"]


def _setup(step, mesh_size, max_elements, parts=None):
    from skfem import MeshTet
    lab = None
    if parts:
        p, t, lab = _mesh_step_parts(Path(step), mesh_size, parts)
    else:
        p, t = _mesh_step(Path(step), mesh_size)
    if t.shape[1] > max_elements:
        suggest = mesh_size * (t.shape[1] / max_elements) ** (1 / 3) * 1.15
        raise FeaError(f"mesh too large: {t.shape[1]} elements at mesh_size={mesh_size:g} (limit {max_elements}); retry with mesh_size >= {suggest:.2f}")
    return (p, t, MeshTet(p, t)) if parts is None else (p, t, MeshTet(p, t), lab)


def _facets(mesh, p, r: Region):
    lo, hi = p.min(axis=1), p.max(axis=1)
    ax = {"x": 0, "y": 1, "z": 2}
    a = ax[r.axis]
    if r.kind == "hole":
        i, j = [k for k in range(3) if k != a]
        cx, cy = lo[i] + r.x, lo[j] + r.y
        f = mesh.facets_satisfying(lambda x: (x[i] - cx) ** 2 + (x[j] - cy) ** 2 <= (r.r + r.tol) ** 2, boundaries_only=True)
    else:
        target = lo[a] if r.side == "min" else hi[a] if r.side == "max" else r.value
        f = mesh.facets_satisfying(lambda x: np.abs(x[a] - target) <= r.tol, boundaries_only=True)
    if len(f) == 0:
        raise FeaError(f"region {r} selects no boundary facets")
    return f


def _run_auto(fn, step, mesh_size, *a, **kw):
    h = mesh_size
    for _ in range(4):
        try:
            return fn(step, *a, h, **kw), h
        except FeaError as e:
            m = re.search(r"mesh_size >= ([0-9.]+)", str(e))
            if not m:
                raise
            h = float(m.group(1))
    raise FeaError("could not fit mesh within element limit")


def _fixed_dofs(basis, mesh, p, fixed):
    if not fixed:
        raise FeaError("no fixed support: the problem is unconstrained")
    return np.unique(np.concatenate([basis.get_dofs(_facets(mesh, p, r)).all() for r in fixed]))


def run_modal(step, E, nu, density_g_cm3, fixed, n_modes, mesh_size, max_elements=MAX_ELEMENTS, parts=None, part_mats=None) -> FeaResult:
    """Lowest n_modes natural frequencies (Hz) of K x = w^2 M x, shift-invert eigsh."""
    from scipy.sparse.linalg import eigsh
    from skfem import Basis, BilinearForm, ElementTetP2, ElementVector
    from skfem.models.elasticity import lame_parameters, linear_elasticity
    multi = bool(parts and part_mats)
    if multi:
        p, t, mesh, lab = _setup(step, mesh_size, max_elements, parts)
    else:
        p, t, mesh = _setup(step, mesh_size, max_elements)
    basis = Basis(mesh, ElementVector(ElementTetP2()))
    if multi:
        Ee, ne = element_fields(lab, parts, part_mats, lambda m: m.E_mpa), element_fields(lab, parts, part_mats, lambda m: m.nu)
        K = elastic_form(basis, Ee * ne / ((1 + ne) * (1 - 2 * ne)), Ee / (2 * (1 + ne)))
        rho = np.repeat(element_fields(lab, parts, part_mats, lambda m: m.density_g_cm3)[:, None] * 1e-9, basis.X.shape[1], 1)
    else:
        lam, mu = lame_parameters(E, nu)
        K = linear_elasticity(lam, mu).assemble(basis)
        rho = density_g_cm3 * 1e-9

    @BilinearForm
    def mass(u, v, w):
        return w["rho"] * (u.value[0] * v.value[0] + u.value[1] * v.value[1] + u.value[2] * v.value[2])
    M = mass.assemble(basis, rho=rho)
    D = _fixed_dofs(basis, mesh, p, fixed)
    check_bonded(p, t, np.isin(basis.nodal_dofs[0], D))
    I = np.setdiff1d(np.arange(basis.N), D)
    w, _ = eigsh(K[I][:, I].tocsc(), k=n_modes, M=M[I][:, I].tocsc(), sigma=0, which="LM")
    f = np.sqrt(np.maximum(np.sort(w), 0)) / (2 * np.pi)
    src = f"scikit-fem P2 tets, h={mesh_size:g} mm, shift-invert eigsh"
    ms = [Measurement(f"modal_freq_hz:{i + 1}", float(x), Evidence.SIMULATED, src) for i, x in enumerate(f)]
    ms.append(Measurement("first_mode_hz", float(f[0]), Evidence.SIMULATED, src))
    return FeaResult(ms, int(p.shape[1]), int(t.shape[1]), MODAL_ASSUMPTIONS + (["per-part materials, perfectly bonded interfaces"] if multi else []))


def run_buckling(step, E, nu, fixed, loads, mesh_size, n_modes=1, max_elements=MAX_ELEMENTS) -> FeaResult:
    """Critical load factor: (K + lambda Kg) phi = 0, Kg from the prestress of the given (compressive) loads."""
    from scipy.sparse.linalg import eigsh
    from skfem import Basis, BilinearForm, ElementTetP2, ElementVector, FacetBasis, LinearForm, condense, solve
    from skfem.models.elasticity import lame_parameters, linear_elasticity
    p, t, mesh = _setup(step, mesh_size, max_elements)
    elem = ElementVector(ElementTetP2())
    basis = Basis(mesh, elem)
    lam, mu = lame_parameters(E, nu)
    K = linear_elasticity(lam, mu).assemble(basis)
    D = _fixed_dofs(basis, mesh, p, fixed)
    f = np.zeros(basis.N)
    for L in loads:
        fb = FacetBasis(mesh, elem, facets=_facets(mesh, p, L.region))
        tr = np.array(L.force, float) / float(np.sum(fb.dx))

        @LinearForm
        def trac(v, w, tr=tr):
            return tr[0] * v.value[0] + tr[1] * v.value[1] + tr[2] * v.value[2]
        f += trac.assemble(fb)
    if not np.any(f):
        raise FeaError("buckling needs a non-zero load")
    u = solve(*condense(K, f, D=D))
    g = basis.interpolate(u).grad
    eps = 0.5 * (g + g.transpose(1, 0, 2, 3))
    tr_e = eps[0, 0] + eps[1, 1] + eps[2, 2]
    sig = 2 * mu * eps
    for i in range(3):
        sig[i, i] += lam * tr_e

    @BilinearForm
    def geo(u, v, w):
        s = w["sig"]
        return sum(s[i, j] * u.grad[k][i] * v.grad[k][j] for i in range(3) for j in range(3) for k in range(3))
    Kg = geo.assemble(basis, sig=sig)
    I = np.setdiff1d(np.arange(basis.N), D)
    Ki, Kgi = K[I][:, I].tocsc(), Kg[I][:, I].tocsc()
    # Kg x = theta K x with theta = -1/lambda; the most negative theta is the lowest positive factor
    th = eigsh(Kgi, k=max(n_modes, 1) + 2, M=Ki, which="SA", return_eigenvectors=False)
    lam_c = np.sort([-1 / x for x in th if x < -1e-12])
    if len(lam_c) == 0:
        raise FeaError("no positive buckling factor: the load case is not compressive")
    src = f"scikit-fem P2 tets, h={mesh_size:g} mm, geometric-stiffness eigenproblem"
    ms = [Measurement("buckling_factor", float(lam_c[0]), Evidence.SIMULATED, src)]
    return FeaResult(ms, int(p.shape[1]), int(t.shape[1]), BUCKLE_ASSUMPTIONS)


def run_thermal(step, k_w_mk, fixed_t, sources, conv, mesh_size, max_elements=MAX_ELEMENTS, parts=None, part_k=None) -> FeaResult:
    """Steady conduction -div(k grad T) = q with Dirichlet faces, face/volume heat sources and convection.
    fixed_t: [(Region, T_c)]; sources: [(Region|None, W)] (None = uniform volumetric); conv: [(Region|None, h W/m2K, T_amb_c)] (None = every free boundary facet).
    Returns max_temp_c, thermal_resistance_k_per_w, min_temp_c, heat_out_w."""
    from skfem import Basis, BilinearForm, ElementTetP2, FacetBasis, LinearForm, condense, solve
    multi = bool(parts and part_k)
    lab = None
    if multi:
        p, t, mesh, lab = _setup(step, mesh_size, max_elements, parts)
    else:
        p, t, mesh = _setup(step, mesh_size, max_elements)
    basis = Basis(mesh, ElementTetP2())
    if multi:   # per-part conductivity (W/(m K) -> W/(mm K)), perfect contact between parts
        k = np.repeat(np.array([part_k[q["label"]] for q in parts], float)[lab][:, None] * 1e-3, basis.X.shape[1], 1)
    else:
        k = k_w_mk * 1e-3  # W/(mm K)

    @BilinearForm
    def cond(u, v, w):
        return w["k"] * (u.grad[0] * v.grad[0] + u.grad[1] * v.grad[1] + u.grad[2] * v.grad[2])
    A = cond.assemble(basis, k=k)
    f = np.zeros(basis.N)
    dfac = [_facets(mesh, p, r) for r, _ in fixed_t]
    D = np.unique(np.concatenate([basis.get_dofs(x).all() for x in dfac])) if fixed_t else np.array([], int)
    T0 = np.zeros(basis.N)
    for (r, tc), fa in zip(fixed_t, dfac):
        T0[basis.get_dofs(fa).all()] = tc
    P = 0.0
    for r, W in sources:
        if r is None:
            @LinearForm
            def vol(v, w, q=W / float(np.sum(basis.dx))):
                return q * v.value
            f += vol.assemble(basis)
        else:
            fb = FacetBasis(mesh, ElementTetP2(), facets=_facets(mesh, p, r))
            @LinearForm
            def flux(v, w, q=W / float(np.sum(fb.dx))):
                return q * v.value
            f += flux.assemble(fb)
        P += W
    if not conv and not fixed_t:
        raise FeaError("thermal case has no fixed temperature and no convection: the problem is unconstrained")
    amb = []
    dfa = set(np.concatenate(dfac).tolist()) if dfac else set()
    for r, h, Ta in conv:
        fa = mesh.boundary_facets() if r is None else _facets(mesh, p, r)
        fa = np.array([x for x in fa if x not in dfa])
        if len(fa) == 0:
            continue
        fb = FacetBasis(mesh, ElementTetP2(), facets=fa)
        hh = h * 1e-6  # W/(mm2 K)

        @BilinearForm
        def hb(u, v, w, hh=hh):
            return hh * u.value * v.value
        A = A + hb.assemble(fb)

        @LinearForm
        def hf(v, w, q=hh * Ta):
            return q * v.value
        f += hf.assemble(fb)
        amb.append(Ta)
    if not conv and D.size:      # no convection anywhere: a body cut off from the fixed temperature has no heat path
        check_bonded(p, t, np.isin(basis.nodal_dofs[0], D), "fixed-temperature region")
    T = solve(*condense(A, f, x=T0, D=D)) if D.size else solve(A, f)
    Tn = T[basis.nodal_dofs[0]] if hasattr(basis, "nodal_dofs") else T
    ref = float(np.mean(amb)) if amb else min(tc for _, tc in fixed_t)
    Q = P if P > 0 else abs(float((A @ T - f)[D].sum())) if D.size else 0.0
    rth = (Tn.max() - ref) / Q if Q > 1e-12 else float("nan")
    src = f"scikit-fem P2 tets, h={mesh_size:g} mm"
    ms = [Measurement("max_temp_c", float(Tn.max()), Evidence.SIMULATED, src),
          Measurement("min_temp_c", float(Tn.min()), Evidence.SIMULATED, src),
          Measurement("heat_flow_w", Q, Evidence.SIMULATED, src),
          Measurement("thermal_resistance_k_per_w", float(rth), Evidence.SIMULATED, src)]
    extra = {}
    if multi:    # hottest node of each part (nodal P2 values at the part's tet vertices)
        extra["part_max_temp"] = {q["label"]: float(Tn[np.unique(t[:, lab == i])].max()) for i, q in enumerate(parts) if (lab == i).any()}
    return FeaResult(ms, int(p.shape[1]), int(t.shape[1]), THERMAL_ASSUMPTIONS + (["per-part conductivity, perfect thermal contact between parts"] if multi else []), extra)
