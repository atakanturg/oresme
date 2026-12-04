"""Assembly toolkit, available inside design scripts as `A` (or `from oresme.tools import assembly as A`).
Placement helpers return MOVED COPIES (labels are kept). Axis args: "x" | "y" | "z". Units mm."""
from __future__ import annotations

import csv
import math

REGISTRY: list = []     # Assembly objects created while a design script runs (read by the CAD / export workers)
_I = {"x": 0, "y": 1, "z": 2}


def _mv(part, d):
    from build123d import Location
    return part.moved(Location((float(d[0]), float(d[1]), float(d[2]))))


def _bb(s):
    b = s.bounding_box()
    return (b.min.X, b.min.Y, b.min.Z), (b.max.X, b.max.Y, b.max.Z)


def _c(s):
    lo, hi = _bb(s)
    return [(a + b) / 2 for a, b in zip(lo, hi)]


def mate_flush(part, ref, axis="z", side="+", gap=0.0):
    """Slide `part` along `axis` until its near face touches `ref`'s +/- face (gap = air gap in between)."""
    i = _I[axis]; (plo, phi), (rlo, rhi) = _bb(part), _bb(ref)
    d = [0, 0, 0]
    d[i] = (rhi[i] - plo[i] + gap) if side == "+" else (rlo[i] - phi[i] - gap)
    return _mv(part, d)


def mate_concentric(part, ref, axis="z"):
    """Centre `part` on `ref` in the two directions perpendicular to `axis` (bounding-box centres)."""
    cp, cr = _c(part), _c(ref)
    return _mv(part, [0 if k == _I[axis] else cr[k] - cp[k] for k in range(3)])


def mate_distance(part, ref, axis="x", dist=0.0):
    """Place `part`'s centre `dist` from `ref`'s centre along `axis` (other directions unchanged)."""
    i = _I[axis]; d = [0, 0, 0]
    d[i] = _c(ref)[i] + dist - _c(part)[i]
    return _mv(part, d)


def align_axes(part, from_dir=(0, 0, 1), to_dir=(1, 0, 0), about=(0, 0, 0)):
    """Rotate `part` about the point `about` so direction `from_dir` points along `to_dir`."""
    import numpy as np
    from build123d import Axis
    a, b = np.asarray(from_dir, float), np.asarray(to_dir, float)
    a, b = a / np.linalg.norm(a), b / np.linalg.norm(b)
    k = np.cross(a, b)
    if np.linalg.norm(k) < 1e-9:
        if a @ b > 0:
            return part
        k = np.cross(a, [1, 0, 0] if abs(a[0]) < .9 else [0, 1, 0])
    ang = math.degrees(math.atan2(np.linalg.norm(np.cross(a, b)), a @ b))
    return part.rotate(Axis(tuple(about), tuple(k / np.linalg.norm(k))), ang)


def pattern_linear(part, n, step=(10, 0, 0)):
    """n copies spaced by vector `step`; labels <label>_0.. ."""
    out = []
    for i in range(int(n)):
        p = _mv(part, [s * i for s in step]); p.label = f"{part.label or 'part'}_{i}"
        out.append(p)
    return out


def pattern_circular(part, n, axis="z", center=(0, 0, 0), angle=360.0):
    """n copies rotated about the axis through `center` (full circle by default); labels <label>_0.. ."""
    from build123d import Axis
    d = [0, 0, 0]; d[_I[axis]] = 1
    step = angle / n if abs(angle) >= 360 else angle / max(n - 1, 1)
    out = []
    for i in range(int(n)):
        p = part.rotate(Axis(tuple(center), tuple(d)), step * i); p.label = f"{part.label or 'part'}_{i}"
        out.append(p)
    return out


def place_on_face(part, host, face="+z", at=(0.0, 0.0), offset=0.0):
    """Seat `part` on the `face` (+x,-x,+y,-y,+z,-z) of `host`'s bounding box: touching, centred on the face then shifted by
    `at` = (u, v) along the two remaining axes (in x,y,z order), `offset` = air gap."""
    ax, sd = face[1], face[0]
    p = mate_flush(part, host, ax, sd, offset)
    cp, ch = _c(p), _c(host)
    rest = [k for k in range(3) if k != _I[ax]]
    d = [0, 0, 0]
    for (k, u) in zip(rest, at):
        d[k] = ch[k] + u - cp[k]
    return _mv(p, d)


class Assembly:
    """Collects labelled parts + standard hardware; `.compound()` is the labelled build123d Compound to assign to `result`."""

    def __init__(self, name="assembly"):
        self.name, self.items = name, []
        self.mates, self._feats, self.ground_label = [], [], None     # mate layer (see "MATES" below)
        self.explode_vectors = None                                    # {label: (dx, dy, dz)} set by plan_assembly()/auto_explode()
        self.plan = None                                               # AssemblyPlan, set by plan_assembly()
        REGISTRY.append(self)

    def add(self, label, shape, qty=1, material=None, standard=None):
        shape = _mv(shape, (0, 0, 0))     # copy; never relabel the caller's object
        shape.label = label
        self.items.append(dict(label=label, shape=shape, qty=qty, material=material, standard=standard))
        return shape

    def hardware(self, kind, size, length=None, at=(0, 0, 0), direction="-z", label=None, material="steel (assumed)"):
        """Screw / nut / bearing from tools/standard_parts.py at position `at`. direction: axis the screw points to ("-z" = shank
        down, head up; also "+z","+x","-x","+y","-y")."""
        from . import standard_parts as sp
        if kind == "screw":
            s, std = sp.screw(size, length), f"ISO 4762 {sp._msize(size)}x{length:g}"
        elif kind == "nut":
            s, std = sp.nut(size), f"ISO 4032 {sp._msize(size)}"
        elif kind == "washer":
            s, std = sp.washer(size), f"ISO 7089 {sp._msize(size)}"
        elif kind == "bearing":
            s, std = sp.bearing(size), f"ISO 15 {size}"
        else:
            raise ValueError("kind: screw | nut | washer | bearing")
        vec = _dirvec(direction)
        s = align_axes(s, (0, 0, -1), vec) if kind == "screw" else align_axes(s, (0, 0, 1), vec)
        n = sum(1 for it in self.items if it["standard"] == std) + 1
        return self.add(label or f"{kind}_{sp._msize(size) if kind != 'bearing' else size}_{n}", _mv(s, at), 1, material, std)

    def compound(self):
        from build123d import Compound
        return Compound(children=[it["shape"] for it in self.items], label=self.name)

    def exploded(self, factor=1.0, vectors=None):
        """Compound with parts pushed away from the assembly centre by `factor` x their offset (or by explicit per-label vectors)."""
        from build123d import Compound
        if vectors is None and self.explode_vectors:
            vectors = {k: [factor * c for c in v] for k, v in self.explode_vectors.items()}
        cs = [_c(it["shape"]) for it in self.items]
        mid = [sum(c[k] for c in cs) / len(cs) for k in range(3)]
        kids = []
        for it, c in zip(self.items, cs):
            v = (vectors or {}).get(it["label"]) or [factor * (c[k] - mid[k]) for k in range(3)]
            kids.append(_mv(it["shape"], v))
        return Compound(children=kids, label=self.name + "_exploded")

    def bom(self):
        """Rows {part, qty, material, standard}; identical standard hardware is merged and counted."""
        rows = {}
        for it in self.items:
            key = it["standard"] or it["label"]
            r = rows.setdefault(key, dict(part=it["standard"] or it["label"], qty=0, material=it["material"] or "project default", standard=it["standard"] or "-"))
            r["qty"] += it["qty"]
        return list(rows.values())


def _unit(c):
    return {"x": (1, 0, 0), "y": (0, 1, 0), "z": (0, 0, 1)}[c]


def _dirvec(direction):
    """"-z" style string or any 3-vector -> unit tuple."""
    if isinstance(direction, str):
        return tuple({"+": 1, "-": -1}[direction[0]] * c for c in _unit(direction[1]))
    v = [float(x) for x in direction]
    n = math.sqrt(sum(x * x for x in v))
    return tuple(x / n for x in v)


def write_bom(rows, path):
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, ["part", "qty", "material", "standard"])
        w.writeheader()
        w.writerows(rows)
    return str(path)


def bom_from_parts(labels, default_material, materials=None):
    """BOM for a plain labelled Compound (no Assembly object): one row per label."""
    return [dict(part=n, qty=1, material=(materials or {}).get(n, default_material), standard="-") for n in labels]


# =====================================================================================================================
# MATES: features, constraints, solver (place parts from mates, report DOF / over-constraint), auto-detected candidates
# =====================================================================================================================
# Model: every part is a rigid body with pose x = (w, t): p' = R(w) p + t (rotation vector about the world origin, then translation),
# applied to the shape as modelled. Features (cylinder axes, planes) are extracted from the part's own B-rep. A mate contributes
# residual equations on the posed features; a damped Gauss-Newton solve places parts, and the SVD of the final Jacobian gives the
# remaining degrees of freedom (null space), redundant constraints (over-constrained) and unsatisfiable ones (conflicting).
# Parts are never given coordinates by hand. Units mm, angles in residuals are radians scaled by _LS.
_LS = 25.0      # length scale that puts angular residuals (rad) on the same footing as mm


def _np():
    import numpy as np
    return np


def _rotm(w):
    np = _np()
    w = np.asarray(w, float)
    th = float(np.linalg.norm(w))
    K = np.array([[0, -w[2], w[1]], [w[2], 0, -w[0]], [-w[1], w[0], 0]])
    if th < 1e-12:
        return np.eye(3) + K
    return np.eye(3) + (math.sin(th) / th) * K + ((1 - math.cos(th)) / th ** 2) * (K @ K)


def _cross(a, b):
    np = _np()
    return np.array((a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]))


def _perp(v, d):
    return v - (v @ d) * d


class Feature:
    """A mating feature of one part: a cylindrical surface ("cyl": axis point/direction, radius, hole or shaft, axial extent s0..s1
    along dir) or a planar face group ("plane": point, OUTWARD unit normal, area, world bbox). Lives in the frame of the shape as modelled."""

    def __init__(self, part, kind, point, direction, radius=0.0, hole=False, s0=0.0, s1=0.0, area=0.0, bb=None):
        np = _np()
        self.part, self.kind = part, kind
        self.point, self.dir = np.asarray(point, float), np.asarray(direction, float)
        self.radius, self.hole, self.s0, self.s1, self.area = float(radius), bool(hole), float(s0), float(s1), float(area)
        self.bb = None if bb is None else (np.asarray(bb[0], float), np.asarray(bb[1], float))

    def transform(self, R, t):
        self.point = R @ self.point + t
        self.dir = R @ self.dir
        if self.bb is not None:     # keep a conservative axis-aligned box
            np = _np()
            c = [R @ np.array([x, y, z]) + t for x in (self.bb[0][0], self.bb[1][0]) for y in (self.bb[0][1], self.bb[1][1]) for z in (self.bb[0][2], self.bb[1][2])]
            self.bb = (np.min(c, 0), np.max(c, 0))

    def span(self):
        """(lo, hi) world-axis coordinates of the extent along dir, as points on the axis (cyl only)."""
        return self.point + self.dir * (self.s0 - 0.5 * (self.s0 + self.s1)), self.point + self.dir * (self.s1 - 0.5 * (self.s0 + self.s1))

    def __repr__(self):
        if self.kind == "cyl":
            return f"<cyl {self.part} {'hole' if self.hole else 'shaft'} d={2 * self.radius:g} at {tuple(round(float(x), 3) for x in self.point)} dir {tuple(round(float(x), 3) for x in self.dir)}>"
        return f"<plane {self.part} n={tuple(round(float(x), 3) for x in self.dir)} at {tuple(round(float(x), 3) for x in self.point)} A={self.area:.1f}>"


def extract_features(shape, label, min_plane_area=1.0):
    """All cylindrical-surface and planar-face features of a build123d shape (cylinders merged by axis+radius+hole/shaft)."""
    np = _np()
    from build123d import GeomType
    cyl, pl = {}, {}
    for f in shape.faces():
        gt = f.geom_type
        if gt == GeomType.CYLINDER:
            ax = f.axis_of_rotation
            p0, d = np.array([ax.position.X, ax.position.Y, ax.position.Z]), np.array([ax.direction.X, ax.direction.Y, ax.direction.Z])
            d = d / np.linalg.norm(d)
            if d[np.nonzero(np.abs(d) > 1e-9)[0][0]] < 0:
                d = -d
            p0 = p0 - (p0 @ d) * d                                     # canonical point: closest to the origin
            vs = f.vertices()
            vp = vs[0].center() if len(vs) else f.center()
            vp = np.array([vp.X, vp.Y, vp.Z])
            nrm = f.normal_at(vs[0].center() if len(vs) else f.center())
            nrm = np.array([nrm.X, nrm.Y, nrm.Z])
            radial = vp - (p0 + ((vp - p0) @ d) * d)
            hole = bool(nrm @ radial < 0)
            ss = [float((np.array([v.center().X, v.center().Y, v.center().Z]) - p0) @ d) for v in vs] or [0.0]
            key = (tuple(np.round(p0, 3)), tuple(np.round(d, 4)), round(float(f.radius), 3), hole)
            e = cyl.setdefault(key, [p0, d, float(f.radius), hole, min(ss), max(ss)])
            e[4], e[5] = min(e[4], min(ss)), max(e[5], max(ss))
        elif gt == GeomType.PLANE:
            a = float(f.area)
            if a < min_plane_area:
                continue
            n = f.normal_at()
            n = np.array([n.X, n.Y, n.Z])
            n = n / np.linalg.norm(n)
            c = f.center()
            c = np.array([c.X, c.Y, c.Z])
            bb = f.bounding_box()
            key = (tuple(np.round(n, 4)), round(float(n @ c), 3))
            e = pl.setdefault(key, [0.0, np.zeros(3), n, [np.array([bb.min.X, bb.min.Y, bb.min.Z]), np.array([bb.max.X, bb.max.Y, bb.max.Z])]])
            e[0] += a
            e[1] = e[1] + a * c
            e[3] = [np.minimum(e[3][0], [bb.min.X, bb.min.Y, bb.min.Z]), np.maximum(e[3][1], [bb.max.X, bb.max.Y, bb.max.Z])]
    out = []
    for p0, d, r, hole, s0, s1 in cyl.values():
        m = 0.5 * (s0 + s1)
        out.append(Feature(label, "cyl", p0 + d * m, d, r, hole, s0 - m, s1 - m))
    for a, wc, n, bb in pl.values():
        out.append(Feature(label, "plane", wc / a, n, area=a, bb=bb))
    return out


def _dir_from(spec):
    np = _np()
    if isinstance(spec, str):
        return np.array(_dirvec(spec if spec[0] in "+-" else "+" + spec), float)
    v = np.asarray(spec, float)
    return v / np.linalg.norm(v)


class Mate:
    """kind: concentric | coincident | flush | parallel | distance | gear. Residual layout is fixed per kind; see residual()."""

    def __init__(self, kind, a, b, **kw):
        self.kind, self.a, self.b, self.kw = kind, a, b, kw
        self.name = kw.get("name") or f"{kind}({a.part}|{b.part})"

    def residual(self, P, RT=None):
        np = _np()
        if RT is None:
            RT = {}
        for l in (self.a.part, self.b.part):
            if l not in RT:
                RT[l] = (_rotm(P[l][:3]), P[l][3:])
        (Ra, ta), (Rb, tb) = RT[self.a.part], RT[self.b.part]
        pa, da = Ra @ self.a.point + ta, Ra @ self.a.dir
        pb, db = Rb @ self.b.point + tb, Rb @ self.b.dir
        k, o = self.kind, float(self.kw.get("offset", 0.0))
        if k == "concentric":
            return np.concatenate([_LS * _cross(da, db), _cross(pa - pb, db)])
        if k == "coincident":                      # opposing outward normals, a lies on the outside of b at distance `offset`
            return np.concatenate([_LS * (da + db), [db @ (pa - pb) - o]])
        if k == "flush":                           # same outward normals (faces facing the same way, e.g. both tops), signed offset along b's normal
            return np.concatenate([_LS * (da - db), [db @ (pa - pb) - o]])
        if k == "parallel":
            return _LS * ((da - db) if self.kw.get("same_dir") else (da + db)) if self.a.kind == "plane" else _LS * _cross(da, db)
        if k == "distance":
            if self.a.kind == "plane":
                return np.concatenate([_LS * _cross(da, db), [db @ (pa - pb) - float(self.kw["d"])]])
            return np.concatenate([_LS * _cross(da, db), [np.linalg.norm(_perp(pa - pb, db)) - float(self.kw["d"])]])
        if k == "gear":
            c = float(self.kw["center_distance"])
            v = _perp(pa - pb, db)
            if self.kw.get("direction") is not None:
                u = self.kw["direction"]
                u = _perp(u, db)
                return np.concatenate([_LS * _cross(da, db), v - c * u / np.linalg.norm(u)])
            return np.concatenate([_LS * _cross(da, db), [np.linalg.norm(v) - c]])
        raise ValueError(k)


def _dir_residual(self, P, RT=None):
    """Direction (rotation-only) part of the residual: independent of the translations."""
    if RT is None:
        RT = {}
    for l in (self.a.part, self.b.part):
        if l not in RT:
            RT[l] = (_rotm(P[l][:3]), P[l][3:])
    da, db = RT[self.a.part][0] @ self.a.dir, RT[self.b.part][0] @ self.b.dir
    k = self.kind
    if k == "coincident":
        return _LS * (da + db)
    if k == "flush":
        return _LS * (da - db)
    if k == "parallel" and self.a.kind == "plane":
        return _LS * ((da - db) if self.kw.get("same_dir") else (da + db))
    return _LS * _cross(da, db)


Mate.dir_residual = _dir_residual


class SolveReport:
    def __init__(self):
        self.converged = False
        self.residual_max = float("nan")
        self.dof_total = 0
        self.dof_nonspin = 0
        self.redundant = 0
        self.per_part = {}
        self.conflicting = []
        self.unmated = []
        self.poses = {}
        self.mate_ranks = {}

    @property
    def status(self):
        if self.conflicting:
            return "over-constrained, CONFLICTING (mates cannot all be satisfied)"
        s = []
        if self.dof_total:
            s.append("under-constrained")
        if self.redundant:
            s.append("over-constrained (redundant but consistent)")
        return " + ".join(s) if s else "fully constrained"

    def metrics(self):
        return {"mate_dof_unconstrained": float(self.dof_total), "mate_dof_nonspin": float(self.dof_nonspin),
                "mates_redundant": float(self.redundant), "mates_conflicting": float(len(self.conflicting))}

    def render(self):
        L = [f"mate solve: {self.status}; max residual {self.residual_max:.2e}; free DOF {self.dof_total} ({self.dof_nonspin} other than pure spins); redundant constraints {self.redundant}"]
        for n, m in self.conflicting:
            L.append(f"  CONFLICT {n}: residual {m:.4g}")
        for p, d in self.per_part.items():
            if d["dof"]:
                L.append(f"  {p}: {d['dof']} DOF - {d['kind']}")
        if self.unmated:
            L.append("  not connected to the grounded part by any mate: " + ", ".join(self.unmated))
        return "\n".join(L)


def _gn(P, free, mates, by_part, iters=60, lam0=1e-6, tol=1e-22, ks=(0, 1, 2, 3, 4, 5), rot_only=False):
    """Damped Gauss-Newton on the poses P (dict label -> 6-vector) for the free labels, optimising only the pose components `ks`
    (0-2 rotation vector, 3-5 translation); rot_only uses the direction residuals alone. Returns the final cost 0.5|r|^2."""
    np = _np()
    if not mates:
        return 0.0
    ks = tuple(ks)
    kn = len(ks)
    rf = (lambda m, Ps, RT: m.dir_residual(Ps, RT)) if rot_only else (lambda m, Ps, RT: m.residual(Ps, RT))
    sizes = [len(rf(m, P, {})) for m in mates]
    off = np.concatenate([[0], np.cumsum(sizes)]).astype(int)
    col = {l: kn * i for i, l in enumerate(free)}

    def full(Ps):
        RT = {}
        return np.concatenate([rf(m, Ps, RT) for m in mates])
    r = full(P)
    cost, lam = 0.5 * r @ r, lam0
    for _ in range(iters):
        if cost < tol:
            break
        J = np.zeros((len(r), kn * len(free)))
        h = 1e-6
        RT0 = {q: (_rotm(P[q][:3]), P[q][3:]) for q in P}
        for l in free:
            for j, k in enumerate(ks):
                P[l][k] += h
                RT1 = dict(RT0)
                RT1[l] = (_rotm(P[l][:3]), P[l][3:])
                rp = [rf(mates[i], P, RT1) for i in by_part.get(l, [])]
                P[l][k] -= 2 * h
                RT1[l] = (_rotm(P[l][:3]), P[l][3:])
                rm = [rf(mates[i], P, RT1) for i in by_part.get(l, [])]
                P[l][k] += h
                for i, a_, b_ in zip(by_part.get(l, []), rp, rm):
                    J[off[i]:off[i + 1], col[l] + j] = (a_ - b_) / (2 * h)
        g = J.T @ r
        improved = False
        for _try in range(12):
            A_ = np.vstack([J, math.sqrt(lam) * np.eye(J.shape[1])])
            dx = np.linalg.lstsq(A_, np.concatenate([-r, np.zeros(J.shape[1])]), rcond=None)[0]
            P2 = {l: v.copy() for l, v in P.items()}
            for l in free:
                for j, k in enumerate(ks):
                    P2[l][k] += dx[col[l] + j]
            r2 = full(P2)
            c2 = 0.5 * r2 @ r2
            if c2 < cost:
                for l in free:
                    P[l][:] = P2[l]
                r, improved = r2, True
                if cost - c2 < 1e-16 * max(cost, 1e-30):
                    return c2
                cost, lam = c2, max(lam / 10, 1e-12)
                break
            lam *= 10
        if not improved or np.linalg.norm(g) < 1e-14:
            break
    return cost


_INITS = None
_DEBUG = False


def _inits():
    global _INITS
    if _INITS is None:
        np = _np()
        L = [np.zeros(3)]
        for ax in ((1, 0, 0), (0, 1, 0), (0, 0, 1)):
            L.append(np.array(ax) * math.pi)
        for ax in ((1, 1, 0), (1, -1, 0), (1, 0, 1), (1, 0, -1), (0, 1, 1), (0, 1, -1)):
            L.append(np.array(ax) / math.sqrt(2) * math.pi)
        for ax in ((1, 0, 0), (0, 1, 0), (0, 0, 1)):
            L += [np.array(ax) * math.pi / 2, -np.array(ax) * math.pi / 2]
        _INITS = L
    return _INITS


def _solve(asm, tol=1e-6):
    np = _np()
    rep = SolveReport()
    labels = [it["label"] for it in asm.items]
    if not labels:
        return rep
    g = asm.ground_label or labels[0]
    P = {l: np.zeros(6) for l in labels}
    mates = asm.mates
    for m in mates:
        for f in (m.a, m.b):
            if f.part not in P:
                raise KeyError(f"mate {m.name} refers to unknown part {f.part!r}")
    adj = {l: set() for l in labels}
    for m in mates:
        adj[m.a.part].add(m.b.part)
        adj[m.b.part].add(m.a.part)
    order, seen, q = [], {g}, [g]
    while q:
        u = q.pop(0)
        for v in labels:                     # deterministic: item order
            if v in adj[u] and v not in seen:
                seen.add(v)
                order.append(v)
                q.append(v)
    rep.unmated = [l for l in labels if l not in seen]
    by_part = {}
    for i, m in enumerate(mates):
        for l in {m.a.part, m.b.part}:
            by_part.setdefault(l, []).append(i)
    wt = {"concentric": 4, "coincident": 3, "flush": 3, "parallel": 2, "distance": 3, "gear": 3}
    # greedy order: next the part most strongly tied (by constraint rank) to the parts already placed
    placed, rest, order = {g}, [l for l in labels if l in seen and l != g], []
    while rest:
        def tie(l):     # plane mates fix the sense of an axisymmetric part, axis-only mates do not: place the former first
            return sum((100 if mates[i].a.kind == "plane" else 1) * wt[mates[i].kind] for i in by_part.get(l, [])
                       if (mates[i].a.part in placed and mates[i].b.part == l) or (mates[i].b.part in placed and mates[i].a.part == l))
        l = max(rest, key=tie)
        order.append(l)
        rest.remove(l)
        placed.add(l)
    from scipy.spatial.transform import Rotation as Rot

    def aligned_rotations(l, ms, spins=1):
        out = []
        for i in sorted(ms, key=lambda i: -wt[mates[i].kind])[:2]:
            m = mates[i]
            mine, other = (m.a, m.b) if m.a.part == l else (m.b, m.a)
            tgt = _rotm(P[other.part][:3]) @ other.dir
            signs = (-1.0,) if m.kind == "coincident" and mine.kind == "plane" else (1.0,) if m.kind == "flush" else (1.0, -1.0)
            for sg in signs:
                a_, b_ = mine.dir, sg * tgt
                v = _cross(a_, b_)
                c = float(a_ @ b_)
                if np.linalg.norm(v) < 1e-9:
                    perp = _cross(a_, [1.0, 0, 0] if abs(a_[0]) < 0.9 else [0, 1.0, 0])
                    Rm = np.eye(3) if c > 0 else Rot.from_rotvec(math.pi * perp / np.linalg.norm(perp)).as_matrix()
                else:
                    Rm = Rot.from_rotvec(v / np.linalg.norm(v) * math.atan2(np.linalg.norm(v), c)).as_matrix()
                for k in range(spins):
                    Rs = Rot.from_rotvec(b_ / np.linalg.norm(b_) * (2 * math.pi * k / spins)).as_matrix()
                    out.append(Rot.from_matrix(Rs @ Rm).as_rotvec())
        return out

    # ---- phase R: rotations only (direction residuals; discrete flips are decided here, translations cannot mislead them) ----
    placed = {g}
    for l in order:
        ms = [i for i in by_part.get(l, []) if (mates[i].a.part == l and mates[i].b.part in placed) or (mates[i].b.part == l and mates[i].a.part in placed)]
        sub = [mates[i] for i in ms]
        by = {l: list(range(len(sub)))}
        best = None
        for w in [np.zeros(3)] + aligned_rotations(l, ms) + _inits():
            P[l][:] = 0.0
            P[l][:3] = w
            c = _gn(P, [l], sub, by, iters=30, ks=(0, 1, 2), rot_only=True)
            sc = (c > 1e-16, c if c > 1e-16 else 0.0, float(np.linalg.norm(w)))
            if best is None or sc < best[0]:
                best = (sc, P[l][:3].copy())
            if c < 1e-16:
                break
        P[l][:] = 0.0
        P[l][:3] = best[1]
        placed.add(l)
    free = list(order)
    c_r = _gn(P, free, mates, by_part, iters=60, ks=(0, 1, 2), rot_only=True)
    # ---- phase T: translations with the rotations fixed, then everything together ----
    c_t = _gn(P, free, mates, by_part, iters=60, ks=(3, 4, 5))
    c_j = _gn(P, free, mates, by_part, iters=100)
    if _DEBUG:
        print(f"phase R cost {c_r:.3g}, T {c_t:.3g}, J {c_j:.3g}")
        for m in mates:
            r_ = m.dir_residual(P)
            if abs(r_).max() > 1e-6:
                print("  dir residual", m.name, float(abs(r_).max()))
    # ---- phase S: spins about a mate axis are invisible to the direction residuals; try them for the parts that still disagree ----
    for _sweep in range(5):
        rs0 = [m.residual(P) for m in mates]
        bad = {}
        for m, r in zip(mates, rs0):
            e = float(np.abs(r).max())
            if e > 1e-4:
                for l in (m.a.part, m.b.part):
                    if l != g:
                        bad[l] = bad.get(l, 0.0) + e
        if _DEBUG:
            print(f"sweep {_sweep}: bad parts {len(bad)}")
        if not bad:
            break
        improved_any = False
        for l in sorted(bad, key=lambda x: -bad[x]):
            ids = by_part.get(l, [])
            sub = [mates[i] for i in ids]
            by = {l: list(range(len(sub)))}
            c0 = _gn(P, [l], sub, by, iters=1, lam0=1e30)
            best, base = (c0, P[l].copy()), P[l].copy()
            axes = {}
            for m in sub:
                f = m.a if m.a.part == l else m.b
                if f.kind == "cyl":
                    axes[tuple(np.round(f.dir, 4))] = f
            R0, t0 = _rotm(base[:3]), base[3:]
            for f in axes.values():
                u, c = R0 @ f.dir, R0 @ f.point + t0
                for k in range(1, 24):
                    Rs = Rot.from_rotvec(u * (2 * math.pi * k / 24)).as_matrix()
                    Rn = Rs @ R0
                    P[l][:3] = Rot.from_matrix(Rn).as_rotvec()
                    P[l][3:] = Rs @ (t0 - c) + c
                    cc = _gn(P, [l], sub, by, iters=25)
                    if cc < best[0] - 1e-12:
                        best = (cc, P[l].copy())
                    P[l][:] = base
            if best[0] < c0 - 1e-12:
                P[l][:] = best[1]
                improved_any = True
        _gn(P, free, mates, by_part, iters=100)
        if not improved_any:
            break
    rs = [m.residual(P) for m in mates]
    rep.residual_max = float(max((np.abs(r).max() for r in rs), default=0.0))
    rep.converged = rep.residual_max < 1e-4
    rep.conflicting = [(m.name, float(np.abs(r).max())) for m, r in zip(mates, rs) if np.abs(r).max() > 1e-4]
    rep.poses = {l: P[l].copy() for l in labels}
    # ---- rank / null-space analysis at the solution (central differences) ----
    if free and mates:
        col = {l: 6 * i for i, l in enumerate(free)}
        sizes = [len(r) for r in rs]
        off = np.concatenate([[0], np.cumsum(sizes)]).astype(int)
        J = np.zeros((off[-1], 6 * len(free)))
        h = 1e-6
        for l in free:
            for k in range(6):
                P[l][k] += h
                a = {i: mates[i].residual(P) for i in by_part.get(l, [])}
                P[l][k] -= 2 * h
                for i in by_part.get(l, []):
                    J[off[i]:off[i + 1], col[l] + k] = (a[i] - mates[i].residual(P)) / (2 * h)
                P[l][k] += h
        s = np.linalg.svd(J, compute_uv=False)
        thr = 1e-5 * (s[0] if len(s) else 1.0)
        rank = int((s > thr).sum())
        sum_mate = 0
        for i, m in enumerate(mates):
            sm = np.linalg.svd(J[off[i]:off[i + 1]], compute_uv=False)
            rk = int((sm > thr).sum()) if len(sm) else 0
            rep.mate_ranks[m.name] = rk
            sum_mate += rk
        rep.redundant = max(sum_mate - rank, 0)
        U, S, Vt = np.linalg.svd(J)
        Nsp = Vt[rank:].T if J.shape[1] > rank else np.zeros((J.shape[1], 0))
        rep.dof_total = Nsp.shape[1]
        feats = {}
        for m in mates:
            for f in (m.a, m.b):
                if f.kind == "cyl":
                    feats.setdefault(f.part, []).append(f)
        spin_vecs = []
        for l in free:
            blk = Nsp[col[l]:col[l] + 6]
            if blk.shape[1] == 0:
                rep.per_part[l] = dict(dof=0, kind="fixed")
                continue
            Ub, Sb, _ = np.linalg.svd(blk, full_matrices=False)
            rk = int((Sb > 1e-6).sum())
            if rk == 0:
                rep.per_part[l] = dict(dof=0, kind="fixed")
                continue
            kind = f"free motion ({rk} DOF)"
            for f in feats.get(l, []):
                def pose_at(x):
                    return _rotm(x[:3]), x[3:]
                R0, t0 = pose_at(P[l])
                c0, u0 = R0 @ f.point + t0, R0 @ f.dir
                v0 = np.cross(u0, [1.0, 0, 0] if abs(u0[0]) < 0.9 else [0, 1.0, 0])
                v0 = v0 / np.linalg.norm(v0)
                probes = [f.point, f.point + f.dir * 10.0, f.point + np.cross(f.dir, [1.0, 0, 0] if abs(f.dir[0]) < 0.9 else [0, 1.0, 0]) / np.linalg.norm(np.cross(f.dir, [1.0, 0, 0] if abs(f.dir[0]) < 0.9 else [0, 1.0, 0])) * 10.0]
                eps = 1e-5
                cls = []
                for j in range(rk):
                    dx = Ub[:, j] * eps
                    R1, t1 = pose_at(P[l] + dx)
                    disp = [(R1 @ q + t1 - (R0 @ q + t0)) / eps for q in probes]
                    ddir = (R1 @ f.dir - u0) / eps
                    keeps_axis = np.linalg.norm(ddir) < 1e-4 and np.linalg.norm(_perp(disp[0], u0)) < 1e-4
                    rigid_axial = np.linalg.norm(disp[1] - disp[0]) < 1e-4
                    spin = keeps_axis and np.linalg.norm(disp[0]) < 1e-4 and np.linalg.norm(disp[2] - disp[0]) > 1e-3
                    slide = keeps_axis and np.linalg.norm(disp[2] - disp[0]) < 1e-4 and np.linalg.norm(disp[0]) > 1e-6
                    cls.append((keeps_axis, spin, slide))
                if rk == 1 and cls[0][1]:
                    kind = f"pure spin about its axis (d={2 * f.radius:g})"
                    break
                if rk == 1 and cls[0][2]:
                    kind = f"pure slide along its axis (d={2 * f.radius:g})"
                    break
                if rk == 2 and all(c[0] for c in cls):
                    kind = f"spin + slide along its axis (d={2 * f.radius:g}, cylindrical joint)"
                    break
            rep.per_part[l] = dict(dof=rk, kind=kind)
            if kind.startswith("pure spin"):
                vec = np.zeros(Nsp.shape[0])
                vec[col[l]:col[l] + 6] = Ub[:, 0]
                spin_vecs.append(vec)
        rank_spin = np.linalg.matrix_rank(np.array(spin_vecs), tol=1e-6) if spin_vecs else 0
        rep.dof_nonspin = max(rep.dof_total - rank_spin, 0)
    for l in rep.unmated:
        rep.per_part[l] = dict(dof=6, kind="no mates")
    return rep


# ---------------------------------------------------------------------------------------------------------------------
# candidate mates from geometry (hole/shaft pairs, touching faces) with ISO 286 fit classification
# ---------------------------------------------------------------------------------------------------------------------
_FIT_CODES = ["H7/p6", "H7/n6", "H7/m6", "H7/k6", "H7/h6", "H7/g6", "H8/f7", "H8/e8"]
_ROLE_SUGGEST = {"bearing bore on shaft": "H7/k6", "bearing OD in housing": "H7/h6", "pin in hole": "H7/p6", "shaft in bore": "H7/g6"}


def classify_fit(d_nominal, clearance_diametral, role=None):
    """Map a modelled diametral clearance (hole - shaft, mm) to an ISO 286 fit. Equal diameters carry no fit information: the
    role's typical class is suggested (evidence assumed); otherwise the tightest listed class whose limits contain the clearance."""
    from . import fits
    out = dict(d_mm=round(d_nominal, 4), diametral_clearance_mm=round(clearance_diametral, 4))
    if not (1.0 <= d_nominal <= 500.0):
        return dict(out, code=None, kind="clearance" if clearance_diametral > 0 else "interference", note="outside ISO 286 table range (1-500 mm)", evidence="calculated")
    if abs(clearance_diametral) < 1e-3:
        code = _ROLE_SUGGEST.get(role, "H7/h6")
        f = fits.fit(d_nominal, code)
        return dict(out, code=code, kind=f.kind, min_clearance_mm=f.min_clearance_mm, max_clearance_mm=f.max_clearance_mm, suggested=True,
                    note="modelled diameters are equal (no fit encoded); typical class for this role suggested", evidence="assumed")
    for code in _FIT_CODES:
        f = fits.fit(d_nominal, code)
        if f.min_clearance_mm - 1e-9 <= clearance_diametral <= f.max_clearance_mm + 1e-9:
            return dict(out, code=code, kind=f.kind, min_clearance_mm=f.min_clearance_mm, max_clearance_mm=f.max_clearance_mm, suggested=False,
                        note="modelled clearance lies inside this class", evidence="calculated")
    return dict(out, code=None, kind="clearance" if clearance_diametral > 0 else "interference", suggested=False,
                note=f"{'looser than H8/e8' if clearance_diametral > 0 else 'tighter than H7/p6'}: free clearance / heavy interference", evidence="calculated")


class Candidate:
    def __init__(self, kind, a, b, role="", fit=None, note=""):
        self.kind, self.a, self.b, self.role, self.fit, self.note = kind, a, b, role, fit, note

    def __repr__(self):
        f = f" fit {self.fit['code']} ({self.fit['kind']})" if self.fit and self.fit.get("code") else ""
        return f"<Candidate {self.kind} {self.a.part}|{self.b.part} {self.role}{f}>"


def _is_bearing(it):
    return bool(it and ((it.get("standard") or "").startswith("ISO 15") or "bearing" in it["label"]))


def _is_screw(it):
    return bool(it and ((it.get("standard") or "").startswith("ISO 4762") or "screw" in it["label"] or "bolt" in it["label"]))


def _detect(asm, axis_tol=0.05, max_clearance=1.0, touch_tol=0.02, min_overlap=0.5, planes=True):
    np = _np()
    out = []
    items = {it["label"]: it for it in asm.items}
    feats = {}
    for f in asm._feats:
        feats.setdefault(f.part, []).append(f)
    labels = [it["label"] for it in asm.items]
    for i, la in enumerate(labels):
        for lb in labels[i + 1:]:
            fa, fb = feats.get(la, []), feats.get(lb, [])
            seen = {}
            for h_part, s_part in ((fa, fb), (fb, fa)):
                for h in h_part:
                    if h.kind != "cyl" or not h.hole:
                        continue
                    for s in s_part:
                        if s.kind != "cyl" or s.hole or abs(np.cross(h.dir, s.dir)).max() > 1e-3:
                            continue
                        if np.linalg.norm(_perp(h.point - s.point, s.dir)) > axis_tol:
                            continue
                        dr = h.radius - s.radius
                        if dr < -1e-3 or dr > max_clearance:
                            continue
                        a0, a1 = (h.point + h.dir * h.s0) @ s.dir, (h.point + h.dir * h.s1) @ s.dir
                        a0, a1 = min(a0, a1), max(a0, a1)
                        b0, b1 = s.point @ s.dir + s.s0, s.point @ s.dir + s.s1
                        ov = min(a1, b1) - max(a0, b0)
                        if ov < min_overlap:
                            continue
                        key = (tuple(np.round(s.point - (s.point @ s.dir) * s.dir, 1)), round(s.radius, 2), h.part)
                        if key not in seen or ov > seen[key][0]:
                            seen[key] = (ov, h, s)
            for ov, h, s in seen.values():
                hi, si = items[h.part], items[s.part]
                d2 = 2 * s.radius
                dr = h.radius - s.radius
                if _is_bearing(si) and not _is_bearing(hi):
                    role = "bearing OD in housing"
                elif _is_bearing(hi) and not _is_bearing(si):
                    role = "bearing bore on shaft"
                elif _is_screw(si):
                    role = "bolt in hole"
                elif d2 < 8 and ov > 2 * d2 * 0.5:
                    role = "pin in hole"
                else:
                    role = "shaft in bore"
                if role == "bolt in hole":
                    from . import standard_parts as sp
                    nom = None
                    std = si.get("standard") or ""
                    try:
                        nom = std.split()[2].split("x")[0]
                        if d2 > float(nom[1:]) + 0.2:
                            role = "screw head in counterbore"
                            raise KeyError("head")
                        lk = sp.lookup("clearance", nom)
                        dh = 2 * h.radius
                        cls = next((n for n in ("fine", "medium", "coarse") if abs(dh - lk[n + "_mm"]) < 0.06), None)
                        tap = sp.lookup("tap_drill", nom)["tap_drill_mm"]
                        fit = dict(code=None, kind="clearance" if cls else ("tapped/nominal" if dh <= float(nom[1:]) + 0.01 and dh >= tap - 0.05 else "check"),
                                   iso273_series=cls, hole_d_mm=dh, shank_d_mm=d2, tap_drill_mm=tap, evidence="calculated",
                                   note=f"{nom}: clearance series {cls or 'none'}" if cls else f"{nom}: hole {dh:g} mm is not an ISO 273 clearance (tap drill {tap:g})")
                    except Exception:
                        fit = classify_fit(d2, 2 * dr, role)
                else:
                    fit = classify_fit(d2, 2 * dr, role)
                out.append(Candidate("concentric", h, s, role, fit, f"axial overlap {ov:.2f} mm"))
            if planes:
                for p in fa:
                    if p.kind != "plane":
                        continue
                    for q in fb:
                        if q.kind != "plane" or np.linalg.norm(p.dir + q.dir) > 1e-3:
                            continue
                        if abs(q.dir @ (p.point - q.point)) > touch_tol:
                            continue
                        lo, hi = np.maximum(p.bb[0], q.bb[0]), np.minimum(p.bb[1], q.bb[1])
                        ext = hi - lo
                        k = int(np.argmax(np.abs(p.dir)))
                        others = [e for j, e in enumerate(ext) if j != k] if abs(p.dir[k]) > 0.99 else [e for e in ext]
                        if min(others) < min_overlap if abs(p.dir[k]) > 0.99 else (ext < -touch_tol).any():
                            continue
                        out.append(Candidate("coincident", p, q, "faces in contact", None, f"overlap box {tuple(round(float(e), 2) for e in ext)}"))
    return out


class _MateAPI:
    """Mate layer methods, attached to Assembly. Typical use:
        asm = A.Assembly("g"); asm.add("base", ...); asm.add("shaft", ...)
        asm.ground("base")
        asm.concentric(asm.cyl("shaft", r=4), asm.cyl("base", r=4, hole=True))
        asm.coincident(asm.plane("shaft", "-z"), asm.plane("base", "+z"))
        rep = asm.solve()        # SolveReport: status, DOF, redundancy, conflicts
        asm.apply(rep)           # shapes are moved to the solved poses (no manual coordinates anywhere)"""

    def _features(self, label):
        if not any(f.part == label for f in self._feats) and label not in getattr(self, "_extracted", set()):
            self._extracted = getattr(self, "_extracted", set()) | {label}
            shape = next(it["shape"] for it in self.items if it["label"] == label)
            self._feats += extract_features(shape, label)
        return [f for f in self._feats if f.part == label]

    def ground(self, label):
        """The part that stays where it was modelled (everything else is placed relative to it)."""
        if label not in [it["label"] for it in self.items]:
            raise KeyError(label)
        self.ground_label = label

    def cyl(self, label, r=None, hole=None, near=None, nth=0, tol=0.05, long=False):
        """Select a cylindrical feature of a part by radius `r` (+-tol), hole/shaft, closeness of its axis to the point `near`
        (in the part's modelled frame), else by axial length (longest first) then radius (largest first). `nth` picks among the matches."""
        np = _np()
        c = [f for f in self._features(label) if f.kind == "cyl" and (r is None or abs(f.radius - r) <= tol) and (hole is None or f.hole == hole)]
        if not c:
            have = sorted({(round(f.radius, 3), f.hole) for f in self._features(label) if f.kind == "cyl"})
            raise ValueError(f"no cylinder on {label!r} with r={r} hole={hole}; available (radius, hole): {have}")
        if near is not None:
            nr = np.asarray(near, float)
            c.sort(key=lambda f: (round(float(np.linalg.norm(_perp(nr - f.point, f.dir))), 3), -f.radius))
        else:
            c.sort(key=lambda f: (-(f.s1 - f.s0) if long else 0, -f.radius, tuple(np.round(f.point, 3))))
        if nth >= len(c):
            raise ValueError(f"only {len(c)} matching cylinders on {label!r}")
        return c[nth]

    def plane(self, label, normal="+z", near=None, nth=0, tol=0.02, min_area=1.0):
        """Select a planar face group by OUTWARD normal ("+z", "-x" or a vector): the one furthest out along the normal, ties by area;
        or the one closest to the point `near`."""
        np = _np()
        n = _dir_from(normal)
        c = [f for f in self._features(label) if f.kind == "plane" and f.dir @ n > 0.999 and f.area >= min_area]
        if not c:
            raise ValueError(f"no planar face with normal {normal} on {label!r}")
        if near is not None:
            nr = np.asarray(near, float)
            c.sort(key=lambda f: (round(abs(float(n @ (f.point - nr))), 2), -f.area))
        else:
            c.sort(key=lambda f: (-round(float(n @ f.point) / tol), -f.area))
        return c[nth]

    def _mate(self, kind, a, b, **kw):
        if a.part == b.part:
            raise ValueError("a mate needs two different parts")
        self._feats = self._feats if a in self._feats and b in self._feats else self._feats + [f for f in (a, b) if f not in self._feats]
        m = Mate(kind, a, b, **kw)
        self.mates.append(m)
        return m

    def concentric(self, a, b, **kw):
        """Align the axes of two cylindrical features (collinear)."""
        return self._mate("concentric", a, b, **kw)

    def coincident(self, a, b, offset=0.0, **kw):
        """Two planar faces touching, facing each other; `offset` = air gap (a on the outside of b)."""
        return self._mate("coincident", a, b, offset=offset, **kw)

    def flush(self, a, b, offset=0.0, **kw):
        """Two planar faces facing the same way, `a` displaced `offset` along b's outward normal (0 = same plane)."""
        return self._mate("flush", a, b, offset=offset, **kw)

    def parallel(self, a, b, same_dir=False, **kw):
        return self._mate("parallel", a, b, same_dir=same_dir, **kw)

    def distance(self, a, b, d, **kw):
        """Parallel planes at signed distance d along b's normal, or two parallel axes d apart."""
        return self._mate("distance", a, b, d=d, **kw)

    def gear(self, a, b, module, z_a, z_b, internal=False, direction=None, **kw):
        """Gear mesh: parallel axes at the pitch centre distance m*(za+zb)/2 (internal: m*|za-zb|/2). `a`/`b` are the gears' bore
        (or shaft) cylinders. `direction` (world vector) fixes the direction from b's axis to a's axis, else it is left free."""
        c = module * abs(z_a - z_b) / 2 if internal else module * (z_a + z_b) / 2
        return self._mate("gear", a, b, center_distance=c, direction=None if direction is None else _np().asarray(direction, float), **kw)

    def solve(self, tol=1e-6):
        """Place parts from the mates (nothing moves yet). Returns SolveReport; use apply() to move the shapes."""
        for it in self.items:
            self._features(it["label"])
        return _solve(self, tol)

    def apply(self, rep=None):
        """Move every part to its solved pose. Features and mates follow, so solve() afterwards reports the same assembly again."""
        np = _np()
        rep = rep or self.solve()
        for it in self.items:
            self._transform_part(it["label"], _rotm(rep.poses[it["label"]][:3]), rep.poses[it["label"]][3:], rep.poses[it["label"]][:3])
        return rep

    def _transform_part(self, label, R, t, w):
        from build123d import Axis
        it = next(i for i in self.items if i["label"] == label)
        np = _np()
        th = float(np.linalg.norm(w))
        s = it["shape"]
        if th > 1e-12:
            s = s.rotate(Axis((0, 0, 0), tuple(float(x) for x in np.asarray(w) / th)), math.degrees(th))
        s = _mv(s, t)
        s.label = label
        it["shape"] = s
        for f in self._feats:
            if f.part == label:
                f.transform(R, np.asarray(t, float))

    def unplace(self, seed=0, spread=60.0, mode="local"):
        """Forget the modelled placement: rigidly scramble every non-ground part (its features and mates follow). Used to prove that a mate
        set reproduces a placement. mode "local": random translation (+-spread mm), random 180-degree flips about x/y and an arbitrary spin
        about z (parts modelled in their own frames); "random": arbitrary 3-D rotation."""
        np = _np()
        rng = np.random.default_rng(seed)
        for it in self.items:
            if it["label"] == (self.ground_label or self.items[0]["label"]):
                continue
            self._features(it["label"])
            if mode == "random":
                w = rng.normal(size=3)
                w = w / np.linalg.norm(w) * rng.uniform(0.3, 3.0)
                R = _rotm(w)
            else:
                from scipy.spatial.transform import Rotation as Rot
                R = Rot.from_rotvec([0, 0, rng.uniform(-math.pi, math.pi)]).as_matrix()
                fl = rng.integers(0, 3)
                if fl:
                    R = Rot.from_rotvec([math.pi, 0, 0] if fl == 1 else [0, math.pi, 0]).as_matrix() @ R
                w = Rot.from_matrix(R).as_rotvec()
            self._transform_part(it["label"], R, rng.uniform(-spread, spread, 3), w)

    def detect_mates(self, **kw):
        """Candidate mates from the CURRENT placement: coaxial hole/shaft pairs (with role - bolt in hole, bearing on shaft, pin in hole ... -
        and an ISO 286 fit class from fits.py) and touching opposed planar faces."""
        for it in self.items:
            self._features(it["label"])
        return _detect(self, **kw)

    def accept_mates(self, cands, roles=None):
        ms = []
        for c in cands:
            if roles and c.role not in roles and c.kind == "concentric":
                continue
            ms.append(self.concentric(c.a, c.b) if c.kind == "concentric" else self.coincident(c.a, c.b))
        return ms

    def fit_report(self, cands=None):
        """Markdown table of detected hole/shaft pairs with fit classes."""
        cands = self.detect_mates(planes=False) if cands is None else cands
        L = ["| hole part | shaft part | d (mm) | role | fit | kind | basis |", "|---|---|---|---|---|---|---|"]
        for c in cands:
            if c.kind != "concentric":
                continue
            f = c.fit or {}
            L.append(f"| {c.a.part} | {c.b.part} | {2 * c.b.radius:g} | {c.role} | {f.get('code') or f.get('iso273_series') or '-'} | {f.get('kind', '-')} | {f.get('evidence', '-')}{' (suggested)' if f.get('suggested') else ''} |")
        return "\n".join(L)


for _k, _v in vars(_MateAPI).items():
    if not _k.startswith("__"):
        setattr(Assembly, _k, _v)


# =====================================================================================================================
# FASTENER AUTO-SELECTION
# =====================================================================================================================
_ENGAGE = {"steel": 1.0, "aluminium": 1.5, "plastic": 2.0}      # minimum thread engagement in thread diameters (common rule of thumb: ASSUMED guidance)


def _std_length(need, lengths):
    return next((L for L in lengths if L >= need - 1e-9), None)


def select_fastener(clamp_mm, hole_d=None, size=None, tapped_depth=None, tapped_hole_d=None, tapped_material="steel", washer=None,
                    head_recess=0.0, nut=None, protrusion_pitches=1.0):
    """Pick screw (ISO 4762) + washer (ISO 7089) + nut (ISO 4032) for a joint.
    clamp_mm      total thickness of the clamped (clearance-hole) parts measured from the head seat to the far face / tapped part.
    hole_d        clearance hole diameter in those parts (picks the size when `size` is None).
    tapped_depth  depth of the tapped hole in the last part (None -> through joint with a nut); tapped_hole_d: its drilled diameter.
    washer        None = auto (a washer under the head when the clamped top part is not steel is NOT known here: default off);
                  True adds ISO 7089 under the head (and under the nut).  head_recess: counterbore depth that sinks the head (the seat is the floor).
    Returns dict(size, length_mm, washer, nut, engagement_mm, ..., warnings, evidence)."""
    from . import standard_parts as sp
    warns = []
    if size is None:
        if hole_d is None:
            raise ValueError("give size or hole_d")
        cands = []
        for m in sp._M:
            lk = sp.lookup("clearance", m)
            if min(abs(hole_d - lk[k]) for k in ("fine_mm", "medium_mm", "coarse_mm")) < 0.06 or lk["fine_mm"] - 0.06 <= hole_d <= lk["coarse_mm"] + 0.06:
                cands.append(m)
        if not cands:
            adv = sp.hole_advice(hole_d)
            raise ValueError(adv or f"hole {hole_d} mm matches no ISO 273 clearance series")
        size = max(cands, key=lambda m: float(m[1:]))
    m = sp._msize(size)
    d, pitch = float(m[1:]), sp.lookup("screw", m)["pitch_mm"]
    lk, tap = sp.lookup("clearance", m), sp.lookup("tap_drill", m)
    if hole_d is not None and hole_d < lk["fine_mm"] - 0.06:
        warns.append(sp.hole_advice(hole_d) or f"hole {hole_d:g} mm below ISO 273 fine clearance {lk['fine_mm']} mm for {m}")
    wsh = sp.lookup("washer", m)["thickness_mm"] if washer else 0.0
    out = dict(size=m, clearance_fine_mm=lk["fine_mm"], clearance_medium_mm=lk["medium_mm"], clearance_coarse_mm=lk["coarse_mm"],
               tap_drill_mm=tap["tap_drill_mm"], pitch_mm=pitch, washer=bool(washer), clamp_mm=clamp_mm, evidence="calculated")
    if tapped_depth is not None:
        eng = _ENGAGE.get(tapped_material, 1.5) * d
        need = clamp_mm + wsh + eng
        L = _std_length(need, sp.SCREW_LENGTHS)
        limit = clamp_mm + wsh + tapped_depth - pitch                # keep one pitch clear of the blind-hole bottom
        if L is None:
            warns.append(f"no standard length >= {need:.1f} mm")
        elif L > limit + 1e-9:
            short = [x for x in sp.SCREW_LENGTHS if x <= limit + 1e-9]
            if short and short[-1] - clamp_mm - wsh >= 0.8 * d:
                warns.append(f"standard length {L:g} would bottom in the {tapped_depth:g} mm tapped hole; shortened to {short[-1]:g} (engagement {short[-1] - clamp_mm - wsh:.1f} mm < recommended {eng:.1f} mm)")
                L = short[-1]
            else:
                warns.append(f"tapped hole too shallow: need {eng:.1f} mm engagement + 1 pitch run-out, have {tapped_depth:g} mm")
                L = short[-1] if short else L
        engagement = (L - clamp_mm - wsh) if L else 0.0
        out.update(length_mm=L, engagement_mm=round(engagement, 2), required_engagement_mm=round(eng, 2), nut=False, tapped_material=tapped_material)
        if tapped_hole_d is not None:
            if tapped_hole_d > d + 0.01:
                warns.append(f"tapped hole {tapped_hole_d:g} mm is larger than the thread major diameter {d:g} mm")
            elif abs(tapped_hole_d - tap["tap_drill_mm"]) > 0.08 and abs(tapped_hole_d - d) > 0.05:
                warns.append(f"tapped hole drilled {tapped_hole_d:g} mm; recommended tap drill {tap['tap_drill_mm']:g} mm (modelled at nominal {d:g} is also accepted)")
    else:
        nt = sp.lookup("nut", m)["height_mm"]
        nut = True if nut is None else nut
        need = clamp_mm + wsh * (2 if washer else 0) + (nt if nut else 0) + protrusion_pitches * pitch
        L = _std_length(need, sp.SCREW_LENGTHS)
        if L is None:
            warns.append(f"no standard length >= {need:.1f} mm")
        out.update(length_mm=L, engagement_mm=round((nt if nut else 0), 2), nut=bool(nut), nut_height_mm=nt,
                   thread_protrusion_mm=round((L or 0) - (need - protrusion_pitches * pitch), 2))
    out["head_recess_mm"] = head_recess
    out["standard"] = dict(screw=f"ISO 4762 {m}x{out['length_mm']:g}" if out.get("length_mm") else None, washer=f"ISO 7089 {m}" if washer else None,
                           nut=f"ISO 4032 {m}" if out.get("nut") else None)
    out["warnings"] = warns
    return out


class FastenerSite:
    def __init__(self, point, direction, spec, parts, hole_d, tool=""):
        self.point, self.direction, self.spec, self.parts, self.hole_d = point, direction, spec, parts, hole_d
        self.placed = False


def _plan_fasteners(asm, material_of=None, washer=None, min_d=1.5, max_d=13.0, axis_tol=0.1, existing_tol=0.5):
    """Find coaxial hole stacks across >= 2 parts (hole patterns joining parts) and select hardware for each; see Assembly.auto_fasteners."""
    np = _np()
    for it in asm.items:
        asm._features(it["label"])
    holes = [f for f in asm._feats if f.kind == "cyl" and f.hole and min_d <= 2 * f.radius <= max_d + 8]
    items = {it["label"]: it for it in asm.items}
    holes = [h for h in holes if not _is_bearing(items[h.part]) and not _is_screw(items[h.part])]
    groups = []
    for h in holes:
        for g in groups:
            r = g[0]
            if abs(np.cross(r.dir, h.dir)).max() < 1e-3 and np.linalg.norm(_perp(h.point - r.point, r.dir)) < axis_tol:
                g.append(h)
                break
        else:
            groups.append([h])
    sites = []
    from . import standard_parts as sp
    for g in groups:
        parts = sorted({h.part for h in g})
        if len(parts) < 2:
            continue
        u = g[0].dir
        o = g[0].point

        def t_of(f, s):
            return float((f.point + f.dir * s - o) @ u)
        per = {}
        for p in parts:
            hs = [h for h in g if h.part == p]
            hs.sort(key=lambda h: h.radius)
            thru = hs[0]
            a, b = sorted((t_of(thru, thru.s0 if thru.dir @ u > 0 else -thru.s0), t_of(thru, thru.s1 if thru.dir @ u > 0 else -thru.s1)))
            cb = None
            if len(hs) > 1 and hs[-1].radius > thru.radius + 0.3:
                c = hs[-1]
                ca, cb_ = sorted((t_of(c, c.s0 if c.dir @ u > 0 else -c.s0), t_of(c, c.s1 if c.dir @ u > 0 else -c.s1)))
                cb = (ca, cb_, c.radius)
            per[p] = dict(a=a, b=b, d=2 * thru.radius, cb=cb)
        order_all = sorted(parts, key=lambda p: per[p]["a"])
        runs, cur = [], [order_all[0]]
        for p_ in order_all[1:]:                           # contiguous stacks along the axis (an unrelated coaxial hole elsewhere splits the group)
            if per[p_]["a"] - per[cur[-1]]["b"] > 0.6:
                runs.append(cur)
                cur = []
            cur.append(p_)
        runs.append(cur)
        for order in [r for r in runs if len(r) >= 2]:
            _site_from_run(asm, items, sp, order, per, u, o, sites, material_of, washer)
    # sites that already carry a screw (a coaxial shaft feature of an ISO 4762 item) are marked, not duplicated
    for s_ in sites:
        s_.existing = None
        for f in asm._feats:
            if f.kind == "cyl" and not f.hole and _is_screw(items[f.part]) and abs(_cross(f.dir, s_.direction)).max() < 1e-3 \
                    and np.linalg.norm(_perp(f.point - s_.point, s_.direction)) < 0.3:
                s_.existing = f.part
                break
    return sites


def _site_from_run(asm, items, sp, order, per0, u, o, sites, material_of, washer):
    np = _np()
    per = {p: dict(v) for p, v in per0.items() if p in order}
    parts = list(order)
    if True:
        # which end is the head? the end part with a counterbore; else the end whose hole is a clearance hole (the other being tapped)
        def clearance_like(d):
            return any(abs(d - sp.lookup("clearance", m)[k]) < 0.06 for m in sp._M for k in ("fine_mm", "medium_mm", "coarse_mm"))
        first, last = order[0], order[-1]
        flip = False
        if per[last]["cb"] and not per[first]["cb"]:
            flip = True
        elif not per[first]["cb"] and not per[last]["cb"] and not clearance_like(per[first]["d"]) and clearance_like(per[last]["d"]):
            flip = True
        elif not per[first]["cb"] and not per[last]["cb"] and clearance_like(per[first]["d"]) == clearance_like(per[last]["d"]) and u[2] > 1e-6:
            flip = True                                   # nothing decides: head on top (shank pointing down)
        if flip:
            u = -u
            order = order[::-1]
            for p in parts:
                a, b = per[p]["a"], per[p]["b"]
                per[p]["a"], per[p]["b"] = -b, -a
                if per[p]["cb"]:
                    ca, cb2, r = per[p]["cb"]
                    per[p]["cb"] = (-cb2, -ca, r)
        first, last = order[0], order[-1]
        t_seat = per[first]["cb"][1] if per[first]["cb"] else per[first]["a"]
        recess = (per[first]["cb"][1] - per[first]["cb"][0]) if per[first]["cb"] else 0.0
        d_last = per[last]["d"]
        nom_guess = [m for m in sp._M if abs(float(m[1:]) - d_last) < 0.06 or abs(sp.lookup("tap_drill", m)["tap_drill_mm"] - d_last) < 0.06]
        tapped = bool(nom_guess) and not clearance_like(d_last) or (len(order) >= 2 and per[last]["d"] < per[first]["d"] - 0.25)
        thru_parts = order[:-1] if tapped else order
        hole_d = per[thru_parts[0]]["d"] if thru_parts else per[first]["d"]
        if tapped:
            t_end = per[last]["a"]
            tdepth = per[last]["b"] - per[last]["a"]
            clamp = t_end - t_seat
        else:
            t_end = per[last]["b"]
            tdepth = None
            clamp = t_end - t_seat
        mat = (material_of or {}).get(last) or (items[last].get("material") or "")
        fam = "aluminium" if mat.lower().startswith("al") else "plastic" if any(k in mat.lower() for k in ("pla", "petg", "abs", "nylon", "pa12", "asa", "tpu")) else "steel"
        size = None
        try:
            if tapped and nom_guess:
                size = nom_guess[0]
            spec = select_fastener(clamp, hole_d=hole_d, size=size, tapped_depth=tdepth, tapped_hole_d=d_last if tapped else None,
                                   tapped_material=fam, washer=washer, head_recess=recess)
        except ValueError as e:
            spec = dict(error=str(e), warnings=[str(e)])
        point = o + u * t_seat
        site = FastenerSite(point, u, spec, order, hole_d)
        site.t = (t_seat, t_end)
        sites.append(site)


# =====================================================================================================================
# ASSEMBLY SEQUENCE / DFA: disassembly path planning on boolean interference, assembly order, trapped parts
# =====================================================================================================================
# Assembly-by-disassembly: a part (or a small rigid group) can be removed if some straight translation takes it to infinity without
# its swept volume overlapping any part still present. Collision is a boolean intersection volume sampled along the path (step
# <= half the thinnest extent along the motion, so thin obstacles are not tunnelled). Removal in reverse is the assembly order.
# Straight-line translations only: screwing, snap-fits, rotations or multi-segment paths are NOT searched (those parts may be reported as
# trapped although a skilled assembler could insert them).


def _ovl(a, b):
    try:
        r = a.intersect(b)
    except Exception:
        return float("nan")
    if r is None:
        return 0.0
    if isinstance(r, list):
        return float(sum(x.volume for x in r))
    return float(r.volume)


def _bbox(s):
    b = s.bounding_box()
    np = _np()
    return np.array([b.min.X, b.min.Y, b.min.Z]), np.array([b.max.X, b.max.Y, b.max.Z])


def _slab(bp, bq, d, eps=1e-6):
    """Interval of translation s along unit d where box p+s*d overlaps box q (None if never)."""
    lo, hi = -1e18, 1e18
    for k in range(3):
        a0, a1, b0, b1 = bp[0][k], bp[1][k], bq[0][k], bq[1][k]
        if abs(d[k]) < 1e-9:
            if a1 < b0 - eps or a0 > b1 + eps:
                return None
            continue
        s0, s1 = (b0 - a1) / d[k], (b1 - a0) / d[k]
        if s0 > s1:
            s0, s1 = s1, s0
        lo, hi = max(lo, s0), min(hi, s1)
    return (lo, hi) if lo <= hi + eps else None


class _Vox:
    """Occupancy of one part on a lattice shared by all parts (voxel centres at O + (i+0.5)*h): C = centre inside the tessellated solid
    (parity ray casting along z), I = C eroded by one voxel. Two parts collide when C of one meets I of the other, i.e. when they
    overlap by about a voxel or more: surface contact, coincident bores and tessellation noise (< h/2) never register."""

    def __init__(self, shape, O, h, tol=0.1):
        np = _np()
        from scipy import ndimage
        verts, tris = shape.tessellate(tol, 0.5)
        V = np.array([[v.X, v.Y, v.Z] for v in verts], float)
        T = np.asarray(tris, int)
        self.h = h
        lo_i = np.floor((V.min(0) - O) / h).astype(int) - 1
        hi_i = np.ceil((V.max(0) - O) / h).astype(int) + 1
        self.lo = lo_i
        shp = hi_i - lo_i + 1
        W = (V - O) / h - 0.5 - lo_i + np.array([1.37e-5, 0.91e-5, 0.0])      # lattice coords of the vertices, tiny jitter avoids edge hits
        A, B, Cc = W[T[:, 0]], W[T[:, 1]], W[T[:, 2]]
        area = (B[:, 0] - A[:, 0]) * (Cc[:, 1] - A[:, 1]) - (Cc[:, 0] - A[:, 0]) * (B[:, 1] - A[:, 1])
        ok = np.abs(area) > 1e-12
        A, B, Cc, area = A[ok], B[ok], Cc[ok], area[ok]
        x0 = np.ceil(np.minimum(np.minimum(A[:, 0], B[:, 0]), Cc[:, 0])).astype(int)
        x1 = np.floor(np.maximum(np.maximum(A[:, 0], B[:, 0]), Cc[:, 0])).astype(int)
        y0 = np.ceil(np.minimum(np.minimum(A[:, 1], B[:, 1]), Cc[:, 1])).astype(int)
        y1 = np.floor(np.maximum(np.maximum(A[:, 1], B[:, 1]), Cc[:, 1])).astype(int)
        nx, ny = np.maximum(x1 - x0 + 1, 0), np.maximum(y1 - y0 + 1, 0)
        cnt = nx * ny
        cols_i, cols_z = [], []
        start = 0
        n = len(cnt)
        while start < n:
            csum = np.cumsum(cnt[start:])
            m = int(np.searchsorted(csum, 3_000_000)) + 1
            sl = slice(start, min(start + m, n))
            c = cnt[sl]
            tot = int(c.sum())
            if tot:
                tid = np.repeat(np.arange(sl.start, sl.stop), c)
                first = np.repeat(np.cumsum(c) - c, c)
                k = np.arange(tot) - first
                px = x0[tid] + k % np.maximum(nx[tid], 1)
                py = y0[tid] + k // np.maximum(nx[tid], 1)
                a, b, cc = A[tid], B[tid], Cc[tid]
                w0 = ((b[:, 0] - px) * (cc[:, 1] - py) - (cc[:, 0] - px) * (b[:, 1] - py)) / area[tid]
                w1 = ((cc[:, 0] - px) * (a[:, 1] - py) - (a[:, 0] - px) * (cc[:, 1] - py)) / area[tid]
                w2 = 1.0 - w0 - w1
                ins = (w0 > 0) & (w1 > 0) & (w2 > 0)
                z = w0[ins] * a[ins, 2] + w1[ins] * b[ins, 2] + w2[ins] * cc[ins, 2]
                cols_i.append(px[ins] * shp[1] + py[ins])
                cols_z.append(z)
            start = sl.stop
        C = np.zeros(tuple(shp), bool)
        if cols_i:
            ci, zz = np.concatenate(cols_i), np.concatenate(cols_z)
            o = np.lexsort((zz, ci))
            ci, zz = ci[o], zz[o]
            # pair crossings column by column (parity); drop the unmatched last crossing of odd columns
            uniq, st, ct = np.unique(ci, return_index=True, return_counts=True)
            idx = np.arange(len(ci)) - np.repeat(st, ct)
            keep = np.repeat(ct - (ct % 2), ct) > idx
            ci, zz, idx = ci[keep], zz[keep], idx[keep]
            ent, ext = (idx % 2 == 0), (idx % 2 == 1)
            zi = np.ceil(zz).astype(int)             # first lattice index at/after the crossing
            D = np.zeros((shp[0] * shp[1], shp[2] + 2), np.int32)
            np.add.at(D, (ci[ent], np.clip(zi[ent], 0, shp[2] + 1)), 1)
            np.add.at(D, (ci[ext], np.clip(zi[ext], 0, shp[2] + 1)), -1)
            C = (np.cumsum(D, axis=1)[:, :shp[2]] > 0).reshape(tuple(shp))
        self.C = C
        self.I = ndimage.binary_erosion(C, iterations=1, border_value=0)
        self.empty = not C.any()

    def count(self, other, shift):
        """Number of overlapping voxel pairs (C of self meets I of other and vice versa) with self displaced by integer `shift`."""
        np = _np()
        lo = np.maximum(self.lo + shift, other.lo)
        hi = np.minimum(self.lo + shift + np.array(self.C.shape), other.lo + np.array(other.C.shape))
        if (hi <= lo).any():
            return 0
        a = tuple(slice(int(l - (s + sl)), int(h_ - (s + sl))) for l, h_, s, sl in zip(lo, hi, self.lo, shift))
        b = tuple(slice(int(l - o), int(h_ - o)) for l, h_, o in zip(lo, hi, other.lo))
        return int((self.C[a] & other.I[b]).sum() + (self.I[a] & other.C[b]).sum())


class Step:
    def __init__(self, parts, direction, distance, kind="part", tool="", notes=None):
        self.parts, self.direction, self.distance, self.kind, self.tool, self.notes = parts, direction, distance, kind, tool, notes or []

    def __repr__(self):
        return f"<Step {self.kind} {self.parts} insert along {tuple(round(float(x), 2) for x in self.direction)}>"


class AssemblyPlan:
    def __init__(self):
        self.steps = []              # assembly order (first = placed first)
        self.trapped = {}            # label -> {direction string: [blockers]}
        self.removal_order = []
        self.metrics = {}
        self.explode = {}
        self.fasteners = {}
        self.tools = []
        self.notes = []
        self.press_fits = []

    def assembly_order(self):
        return [p for s in self.steps for p in s.parts]

    def markdown(self, title="Assembly"):
        m = self.metrics
        L = [f"# ASSEMBLY.md - {title}", "",
             "Derived by disassembly path planning (straight-line translations, boolean interference sampled along the path). "
             "Assembly order = reverse of the removal order. Counts are calculated from geometry; time-like quantities are rule-of-thumb estimates.", "",
             "## Summary", "", "| metric | value |", "|---|---|",
             f"| parts | {int(m.get('assembly_parts', 0))} |", f"| trapped parts (no collision-free straight removal) | {int(m.get('trapped_parts', 0))} |",
             f"| assembly steps (insertions + fastener tightenings, estimate) | {int(m.get('assembly_steps', 0))} |",
             f"| orientation changes (insertion direction changes) | {int(m.get('assembly_orientation_changes', 0))} |",
             f"| fastener types / count | {int(m.get('assembly_fastener_types', 0))} / {int(m.get('assembly_fastener_count', 0))} |",
             f"| distinct tools | {int(m.get('assembly_tool_count', 0))} ({', '.join(self.tools) or 'hands only'}) |",
             f"| subassembly (group) moves | {int(m.get('assembly_group_moves', 0))} |",
             f"| insertions against gravity (not -z) | {int(m.get('assembly_nongravity_insertions', 0))} |", ""]
        if self.trapped:
            L += ["## Trapped parts", "", "These cannot leave the assembly by any straight translation even when everything else that is removable has been removed "
                  "(possible causes: captured by a neighbour, a missing split in the design, or a motion that needs rotation/screwing):", ""]
            for p, d in self.trapped.items():
                L.append(f"- **{p}**: " + "; ".join(f"{k} blocked by {', '.join(v) or '?'}" for k, v in list(d.items())[:6]))
            L.append("")
        L += ["## Assembly sequence", "", "| # | part(s) | insert along | travel (mm) | tool | notes |", "|---|---|---|---|---|---|"]
        for i, s in enumerate(self.steps, 1):
            dv = tuple(round(float(x), 2) + 0.0 for x in s.direction)
            L.append(f"| {i} | {', '.join(s.parts)}{' (group)' if s.kind == 'group' else ''} | {dv} | {s.distance:.1f} | {s.tool or '-'} | {'; '.join(s.notes) or '-'} |")
        L.append("")
        if self.fasteners:
            L += ["## Fasteners", "", "| standard | qty | tool |", "|---|---|---|"]
            for k, (q, tool) in self.fasteners.items():
                L.append(f"| {k} | {q} | {tool} |")
            L.append("")
        if self.notes:
            L += ["## Notes", ""] + [f"- {n}" for n in self.notes] + [""]
        return "\n".join(L)

    def metric_values(self):
        return dict(self.metrics)


def _tool_for(standard):
    from . import standard_parts as sp
    if not standard:
        return ""
    t = standard.split()
    try:
        if t[0] == "ISO" and t[1] == "4762":
            return f"hex key {sp.lookup('screw', t[2].split('x')[0])['hex_key_mm']:g} mm"
        if t[0] == "ISO" and t[1] == "4032":
            return f"spanner AF {sp.lookup('nut', t[2])['across_flats_mm']:g} mm"
        if t[0] == "ISO" and t[1] == "7089":
            return ""
        if t[0] == "ISO" and t[1] == "15":
            return "bearing press / arbor"
    except Exception:
        return ""
    return ""


class _SeqAPI:
    def _cand_dirs(self, label, shape):
        np = _np()
        dirs = [np.array(v, float) for v in ((0, 0, 1), (0, 0, -1), (1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0))]
        prim = None
        fs = [f for f in self._features(label) if f.kind == "cyl"]
        if fs:
            fm = max(fs, key=lambda f: (f.s1 - f.s0, f.radius))
            prim = fm.dir
            if not any(abs(np.cross(prim, d)).max() < 1e-6 for d in dirs):
                dirs = [prim, -prim] + dirs
        if prim is not None:
            dirs.sort(key=lambda d: -abs(float(d @ prim)))
        return dirs

    def plan_assembly(self, tol=0.05, max_group=3, gap=None, directions=None, labels=None, explode=True, engine="voxel", pitch=None, vox_tol=0):
        """Disassembly planning -> AssemblyPlan (steps in assembly order, trapped parts, DFA metrics, explode vectors, markdown()).
        Stores self.plan and self.explode_vectors. engine "voxel" (default; axis-aligned removal directions, lattice `pitch` mm, detects overlaps of about
        one voxel or more, so fits tighter than ~pitch are treated as touching) or "exact" (OCC booleans sampled along the path; slow). tol = mm3 tolerated (exact only)."""
        np = _np()
        plan = AssemblyPlan()
        items = {it["label"]: it for it in self.items if labels is None or it["label"] in labels}
        names = list(items)
        shp = {n: items[n]["shape"] for n in names}
        bbs = {n: _bbox(shp[n]) for n in names}
        diag = float(np.linalg.norm(np.max([b[1] for b in bbs.values()], 0) - np.min([b[0] for b in bbs.values()], 0)))
        gap = gap if gap is not None else max(2.0, 0.06 * diag)
        dirs = {n: ([np.asarray(d, float) / np.linalg.norm(d) for d in directions] if directions else self._cand_dirs(n, shp[n])) for n in names}
        cache = {}
        start_ovl = {}
        axis_of = lambda d: next(((k, int(round(d[k]))) for k in range(3) if abs(abs(d[k]) - 1) < 1e-9), None)
        allb = (np.min([b[0] for b in bbs.values()], 0), np.max([b[1] for b in bbs.values()], 0))
        h = pitch if pitch else float(min(1.0, max(0.25, diag / 260.0)))
        O = allb[0] - 2 * h
        vox = {}

        def V(n):
            if n not in vox:
                vox[n] = _Vox(shp[n], O, h)
            return vox[n]

        def blocks(p, d, q):
            """True if translating p along d (to infinity) runs into q (beyond what already overlapped at the start)."""
            key = (p, tuple(np.round(d, 4)), q)
            if key in cache:
                return cache[key]
            iv = _slab(bbs[p], bbs[q], d)
            if iv is None or iv[1] < 0:
                cache[key] = False
                return False
            ax = axis_of(d) if engine == "voxel" else None
            if ax is not None:
                k, sg = ax
                vp, vq = V(p), V(q)
                K = int(math.ceil(iv[1] / h)) + 1
                sh0 = np.zeros(3, int)
                base = vp.count(vq, sh0)
                start_ovl[(p, q)] = base * h ** 3
                res = False
                for i in range(1, K + 1):
                    sh = sh0.copy()
                    sh[k] = sg * i
                    if vp.count(vq, sh) > base + vox_tol:
                        res = True
                        break
                cache[key] = res
                return res
            lo, hi = max(iv[0], 0.0), iv[1]
            ext = min(bbs[p][1][k] - bbs[p][0][k] if abs(d[k]) > 0.5 else 1e9 for k in range(3))
            extq = min(bbs[q][1][k] - bbs[q][0][k] if abs(d[k]) > 0.5 else 1e9 for k in range(3))
            step = min(2.0, max(0.25, 0.5 * min(ext, extq)))
            n_s = min(max(int((hi - lo) / step) + 1, 1), 40)
            ss = [lo + (hi - lo) * i / max(n_s - 1, 1) for i in range(n_s)] if hi > lo else [lo]
            base = start_ovl.get((p, q))
            if base is None:
                base = _ovl(shp[p], shp[q])
                start_ovl[(p, q)] = base
            res = False
            for s in ss:
                v = _ovl(_mv(shp[p], d * s), shp[q]) if s > 0 else base
                if v != v or v > max(tol, base) + tol:
                    res = True
                    break
            cache[key] = res
            return res

        def neighbours_first(p, d, pool):
            c = (bbs[p][0] + bbs[p][1]) / 2
            return sorted(pool, key=lambda q: float(np.linalg.norm((bbs[q][0] + bbs[q][1]) / 2 - c)))

        def free_dir(group, d, remaining):
            for p in group:
                for q in neighbours_first(p, d, [x for x in remaining if x not in group]):
                    if blocks(p, d, q):
                        return False
            return True

        def internal_ok(group):
            left = list(group)
            while left:
                for p in left:
                    if any(free_dir([p], d, left) for d in dirs[p]):
                        left.remove(p)
                        break
                else:
                    return False
            return True

        def clear_dist(group, d, remaining):
            s = 0.0
            for p in group:
                for q in remaining:
                    if q in group:
                        continue
                    iv = _slab(bbs[p], bbs[q], d)
                    if iv and iv[1] > 0:
                        s = max(s, iv[1])
            return s

        # fasteners/hardware first, then by height: removable-order preference only
        def rank(n):
            std = items[n].get("standard") or ""
            return (0 if std.startswith(("ISO 4762", "ISO 4032", "ISO 7089")) else 1, -float(bbs[n][1][2]))
        remaining = sorted(names, key=rank)
        removal, prev = [], None
        contact = {n: [m for m in names if m != n and _slab(bbs[n], bbs[m], np.array([0, 0, 1.0]), eps=0.3) is not None and
                       all(bbs[n][0][k] <= bbs[m][1][k] + 0.3 and bbs[n][1][k] >= bbs[m][0][k] - 0.3 for k in range(3))] for n in names}
        while remaining:
            found = None
            order_dirs = lambda p: ([prev] if prev is not None and any(abs(np.cross(prev, x)).max() < 1e-6 and prev @ x > 0 for x in dirs[p]) else []) + [x for x in dirs[p] if prev is None or not (abs(np.cross(prev, x)).max() < 1e-6 and prev @ x > 0)]
            if prev is not None:                      # prefer continuing in the same direction (fewer orientation changes)
                for p in remaining:
                    if any(abs(np.cross(prev, x)).max() < 1e-6 and prev @ x > 0 for x in dirs[p]) and free_dir([p], prev, remaining):
                        found = ([p], prev)
                        break
            if found is None:
                for p in remaining:
                    for d in dirs[p]:
                        if free_dir([p], d, remaining):
                            found = ([p], d)
                            break
                    if found:
                        break
            if found is None and max_group > 1:       # small rigid groups from the contact graph (e.g. pin + planet + bearings move together)
                import itertools
                cand = []
                rem = set(remaining)
                for p in remaining:
                    nb = [q for q in contact[p] if q in rem]
                    for k in range(1, max_group):
                        for comb in itertools.combinations(nb, k):
                            g = tuple(sorted((p,) + comb))
                            if g not in cand:
                                cand.append(g)
                cand.sort(key=len)
                for g in cand:
                    if not internal_ok(list(g)):
                        continue                  # a group is only a legal subassembly if it can itself be put together
                    for d in dirs[g[0]]:
                        if free_dir(list(g), d, remaining):
                            found = (list(g), d)
                            break
                    if found:
                        break
            if found is None:
                break
            grp, d = found
            dist = clear_dist(grp, d, [x for x in remaining if x not in grp])
            removal.append((grp, d, dist, list(remaining)))
            remaining = [x for x in remaining if x not in grp]
            prev = d
        for p in remaining:                           # trapped: why?
            plan.trapped[p] = {}
            for d in dirs[p]:
                bl = [q for q in names if q != p and q in remaining and blocks(p, d, q)]
                plan.trapped[p][f"{'+' if d.sum() >= 0 else '-'}{'xyz'[int(np.argmax(np.abs(d)))] if abs(d).max() > 0.999 else str(tuple(np.round(d, 2)))}"] = bl
        plan.removal_order = [g for g, *_ in removal]
        for grp, d, dist, rem in reversed(removal):
            tools = sorted({t for t in (_tool_for(items[g].get("standard")) for g in grp) if t})
            notes = []
            if len(grp) > 1:
                notes.append("assemble as a subassembly, then insert as one unit")
            pf = [g for g in grp if any(start_ovl.get((g, q), 0) > tol for q in names if (g, q) in start_ovl)]
            if pf:
                notes.append("interference/press fit at the modelled pose (needs force/press)")
                plan.press_fits += pf
            plan.steps.append(Step(list(grp), tuple(float(x) + 0.0 for x in -d), dist, "group" if len(grp) > 1 else "part", ", ".join(tools), notes))
        # ---- DFA metrics ----
        std = lambda n: items[n].get("standard") or ""
        fast = [n for n in names if std(n).startswith(("ISO 4762", "ISO 4032", "ISO 7089"))]
        ftypes = {std(n) for n in fast}
        tool_set = sorted({t for t in (_tool_for(std(n)) for n in names) if t})
        for n in fast:
            q, t = plan.fasteners.get(std(n), (0, _tool_for(std(n))))
            plan.fasteners[std(n)] = (q + items[n]["qty"], t)
        tight = [n for n in names if std(n).startswith(("ISO 4762", "ISO 4032"))]
        changes, last = 0, None
        for s in plan.steps:
            if last is not None and float(np.dot(last, s.direction)) < 0.99:
                changes += 1
            last = s.direction
        nongrav = sum(len(s.parts) for s in plan.steps if s.direction[2] > -0.5)
        plan.tools = tool_set
        plan.metrics = dict(assembly_parts=len(names), trapped_parts=len(plan.trapped), assembly_steps=len(plan.steps) + len(tight),
                            assembly_orientation_changes=changes, assembly_fastener_types=len(ftypes), assembly_fastener_count=sum(items[n]["qty"] for n in fast),
                            assembly_tool_count=len(tool_set), assembly_group_moves=sum(1 for s in plan.steps if s.kind == "group"),
                            assembly_nongravity_insertions=nongrav)
        if len(ftypes) > 4:
            plan.notes.append(f"{len(ftypes)} different fastener types - consider consolidating sizes/lengths")
        if plan.trapped:
            plan.notes.append("trapped parts mean the assembly as modelled cannot be built by straight-line moves; split the neighbouring part, add a service opening, or confirm that a non-linear motion is intended")
        # ---- exploded view: removal direction, travel to clear the parts present at removal + gap, staggered so exploded parts do not touch ----
        if explode and removal:
            placed, vec = {}, {}

            def ex_ok(g, d, off, placed):
                ax = axis_of(d)
                for q, (dq, offq) in placed.items():
                    rel = d * off - dq * offq
                    if q in contact[g] and float(np.linalg.norm(rel)) < gap * 0.6:
                        return False                      # parts that touch in the model must end up visibly apart
                    if ax is not None and axis_of(dq) is not None:
                        shift = np.round(d * off / h).astype(int) - np.round(dq * offq / h).astype(int)
                        if V(g).count(V(q), shift) > 0:
                            return False
                return True
            for grp, d, dist, rem in reversed(removal):
                off = (dist + gap) if len(rem) > len(grp) else 0.0
                for _ in range(60):
                    if all(ex_ok(g, d, off, placed) for g in grp):
                        break
                    off += gap / 2
                for g in grp:
                    placed[g] = (d, off)
                    vec[g] = tuple(float(x) + 0.0 for x in d * off)
            for n in remaining:
                vec[n] = (0.0, 0.0, 0.0)
            plan.explode = vec
            self.explode_vectors = vec
        self.plan = plan
        return plan

    def auto_explode(self, **kw):
        """Explode vectors from the disassembly paths (runs plan_assembly if needed). `exploded()` and exploded.step then use them."""
        if self.plan is None or not self.explode_vectors:
            self.plan_assembly(**kw)
        return self.explode_vectors

    def write_assembly_md(self, path, **kw):
        plan = self.plan or self.plan_assembly(**kw)
        text = plan.markdown(self.name)
        sol = self.solve() if self.mates else None
        if sol is not None:
            text += "\n## Mates\n\n```\n" + sol.render() + "\n```\n"
        from pathlib import Path
        Path(path).write_text(text)
        return str(path)

    def auto_fasteners(self, place=False, washer=None, material_of=None):
        """Find hole patterns that join parts and choose ISO 4762 screw (length from the stack, engagement from the tapped material),
        ISO 7089 washer and ISO 4032 nut (through joints). place=True adds the hardware at the right pose (skips sites that already have a screw).
        Returns the FastenerSite list; .spec has size, length, engagement, hole sizes, warnings."""
        sites = _plan_fasteners(self, material_of=material_of, washer=washer)
        if place:
            n = 0
            for s in sites:
                sp_ = s.spec
                if sp_.get("error") or s.existing or not sp_.get("length_mm"):
                    continue
                n += 1
                u = tuple(float(x) for x in s.direction)
                size, L = sp_["size"], sp_["length_mm"]
                import numpy as np
                at = np.asarray(s.point)
                import oresme.tools.standard_parts as spm
                if sp_["washer"]:
                    hw = spm.lookup("washer", size)["thickness_mm"]
                    self.hardware("washer", size, at=tuple(at - np.asarray(u) * hw), direction=u, label=f"washer_head_{n}")
                    at = at - np.asarray(u) * hw
                self.hardware("screw", size, L, at=tuple(at), direction=u, label=f"fastener_screw_{n}")
                t_end = s.t[1]
                if sp_.get("nut"):
                    p_end = np.asarray(s.point) + np.asarray(u) * (t_end - s.t[0])
                    if sp_["washer"]:
                        self.hardware("washer", size, at=tuple(p_end), direction=u, label=f"washer_nut_{n}")
                        p_end = p_end + np.asarray(u) * spm.lookup("washer", size)["thickness_mm"]
                    self.hardware("nut", size, at=tuple(p_end), direction=u, label=f"fastener_nut_{n}")
                s.placed = True
        return sites


for _k, _v in vars(_SeqAPI).items():
    if not _k.startswith("__"):
        setattr(Assembly, _k, _v)


def assembly_metrics(asm, plan=None, solve=None):
    """Metric dict for the harness (see harness/spec.py METRICS): trapped_parts, assembly_steps, assembly_orientation_changes,
    assembly_fastener_types/count, assembly_tool_count, mate_dof_unconstrained, mate_dof_nonspin, mates_redundant, mates_conflicting."""
    out = {}
    if asm.mates:
        out.update((solve or asm.solve()).metrics())
    plan = plan or asm.plan
    if plan is not None:
        out.update({k: float(v) for k, v in plan.metrics.items()})
    return out
