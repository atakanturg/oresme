"""Organic (humanoid-figure) CAD helpers for build123d: lofted superellipse limbs, rounded joint housings, torso / head / hand / foot
builders, hollow skins that wrap existing actuator envelopes, and section-fitting that keeps an outer skin around given solids while
staying clear of neighbouring parts.  Pure geometry: no dependency on any one robot.  Units mm, world axes unless stated.

Proportion canon (fractions of standing height H; Drillis & Contini 1966 / Winter 2009 anthropometric tables, see CANON):
head 1/7.5 H, biacromial (shoulder) width 0.259 H, hip width 0.191 H, thigh 0.245 H, shank 0.246 H, foot length 0.152 H, foot width 0.055 H,
hand length 0.108 H, mid-thigh diameter ~0.085 H, calf diameter ~0.060 H, upper-arm diameter ~0.050 H, forearm ~0.040 H, neck ~0.045 H.

Section model: a Sec is (s, cu, cv, a, b): station s along the limb axis, section centre (cu, cv) and half-extents (a, b) of a superellipse
|u/a|^n + |v/b|^n = 1 (n=2 ellipse, n~2.4 'soft rounded', n>4 squarish).  Axis 'z': (u,v)=(x,y); 'x': (u,v)=(y,z); 'y': (u,v)=(x,z)."""
from __future__ import annotations

import math
from typing import Callable, Iterable, Sequence

import numpy as np
from build123d import Axis, Box, Cylinder, Edge, Location, Plane, Pos, Solid, Sphere, Wire

# fractions of standing height (see module docstring)
CANON = dict(head=1 / 7.5, shoulder_width=0.259, hip_width=0.191, thigh=0.245, shank=0.246, foot_length=0.152, foot_width=0.055, hand_length=0.108,
             thigh_d=0.085, calf_d=0.060, uarm_d=0.050, farm_d=0.040, neck_d=0.045, chest_depth=0.130, chest_width=0.2, waist_width=0.16)


def canon_dims(height_mm: float) -> dict:
    """Canonical segment dimensions in mm for a figure of the given standing height."""
    return {k: v * height_mm for k, v in CANON.items()}


def canon_report(measured: dict, height_mm: float) -> list[dict]:
    """Compare measured dimensions (mm, same keys as CANON) against the canon; rows of {name, canon_mm, measured_mm, ratio_to_canon}."""
    c = canon_dims(height_mm)
    return [dict(name=k, canon_mm=round(c[k], 1), measured_mm=round(v, 1), ratio_to_canon=round(v / c[k], 2)) for k, v in measured.items() if k in c]


# ------------------------------------------------------------------------------------------------------------------ sections / lofts
def _map(axis: str, s, u, v):
    return {"z": (u, v, s), "x": (s, u, v), "y": (u, s, v)}[axis]


def superellipse_wire(axis: str, s: float, cu: float, cv: float, a: float, b: float, n: float = 2.4, k: int = 40) -> Wire:
    th = np.linspace(0, 2 * np.pi, k, endpoint=False)
    c, sn = np.cos(th), np.sin(th)
    u = cu + a * np.sign(c) * np.abs(c) ** (2 / n)
    v = cv + b * np.sign(sn) * np.abs(sn) ** (2 / n)
    pts = [tuple(float(q) for q in _map(axis, s, uu, vv)) for uu, vv in zip(u, v)]
    return Wire([Edge.make_spline(pts + [pts[0]])])


DENSE = 0.0     # max station spacing (mm) after linear densification: keeps free-form lofts from overshooting between far-apart sections


def densify(secs, step: float = DENSE):
    out = [list(secs[0])]
    for q0, q1 in zip(secs[:-1], secs[1:]):
        m = int(math.ceil(abs(q1[0] - q0[0]) / step))
        for i in range(1, m + 1):
            f = i / m
            out.append([q0[j] + (q1[j] - q0[j]) * f for j in range(min(len(q0), len(q1)))])
    return out


def loft(secs: Sequence[Sequence[float]], axis: str = "z", n: float = 2.4, k: int = 40, dense: float | None = None) -> Solid:
    """Smooth loft through superellipse sections [(s, cu, cv, a, b[, n]), ...] sorted by s (densified to `dense` mm spacing, default DENSE)."""
    d = DENSE if dense is None else dense
    if d and d > 0:
        secs = densify(secs, d)
    ws = [superellipse_wire(axis, q[0], q[1], q[2], max(q[3], 0.3), max(q[4], 0.3), q[5] if len(q) > 5 else n, k) for q in secs]
    sol = Solid.make_loft(ws, ruled=False)
    if sol.volume < 0:                      # OCC may return an inside-out loft depending on the start section
        sol = Solid(sol.wrapped.Reversed())
    return sol


_CAP = ((0.5, 0.87), (0.82, 0.57), (1.0, 0.30))       # (offset / r, radius factor): quarter-ellipse sampled with well separated stations


def with_caps(secs, r0: float = 0.0, r1: float = 0.0, steps: int = 3, floor: float = 0.3):
    """Add elliptical cap stations: the first section is rounded off over r0 mm before it (toward smaller s), the last over r1 mm after it.
    Stations are >= 0.18 r apart so the shrunk (inner) copy of a skin never self-intersects."""
    secs = [list(q) for q in secs]
    out = []
    if r0 > 0:
        q = secs[0]
        for d, f in reversed(_CAP):
            out.append([q[0] - r0 * d, q[1], q[2], q[3] * max(f, floor), q[4] * max(f, floor)] + q[5:])
    out += secs
    if r1 > 0:
        q = secs[-1]
        for d, f in _CAP:
            out.append([q[0] + r1 * d, q[1], q[2], q[3] * max(f, floor), q[4] * max(f, floor)] + q[5:])
    return out


def shrink(secs, wall: float):
    """Inner offset of a section list (cavity of a hollow skin): half-extents minus wall, end stations pulled inward."""
    out = [[q[0], q[1], q[2], q[3] - wall, q[4] - wall] + list(q[5:]) for q in secs]
    out[0][0] += wall
    out[-1][0] -= wall
    return out


def hollow(secs, axis: str = "z", wall: float = 2.0, n: float = 2.4, r0: float = 0.0, r1: float = 0.0, k: int = 40):
    """(outer, cavity) solids from sections.  The cavity is the same loft shrunk by `wall`; shell = outer - cavity."""
    return loft(with_caps(secs, r0, r1), axis, n, k), loft(with_caps(shrink(secs, wall), max(r0 - wall, 1.0 if r0 else 0), max(r1 - wall, 1.0 if r1 else 0)), axis, n, k)


def hollow_solid(outer: Solid, cavities: Sequence[Solid]) -> Solid:
    """Solid with internal voids built topologically (outer shell + reversed cavity shells), avoiding the boolean cut between two nearly parallel
    free-form skins that OCC often fails on.  Cavities must lie strictly inside `outer` and not touch each other."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeSolid
    from OCP.TopoDS import TopoDS
    mk = BRepBuilderAPI_MakeSolid()
    mk.Add(TopoDS.Shell(outer.shells()[0].wrapped))
    for c in cavities:
        mk.Add(TopoDS.Shell(c.shells()[0].wrapped.Reversed()))
    return Solid(mk.Solid())


def _bool(op, a, bs, fuzzy):
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
    from build123d.topology.shape_core import List_TopoDS_Shape
    from build123d import Shape
    ma = BRepAlgoAPI_Cut() if op == "cut" else BRepAlgoAPI_Fuse()
    la, lb = List_TopoDS_Shape(), List_TopoDS_Shape()
    la.Append(a.wrapped)
    for b in bs:
        lb.Append(b.wrapped)
    ma.SetArguments(la)
    ma.SetTools(lb)
    ma.SetFuzzyValue(fuzzy)
    ma.SetRunParallel(True)
    ma.Build()
    return Shape.cast(ma.Shape())


def bcut(a, *bs, fuzzy: float = 0.02):
    """Boolean difference with a fuzzy tolerance (much more robust than the default on lofted skins meeting planar tools)."""
    return _bool("cut", a, bs, fuzzy)


def bfuse(a, *bs, fuzzy: float = 0.02):
    return _bool("fuse", a, bs, fuzzy)


def smooth1d(x: Iterable[float], w: int = 2) -> np.ndarray:
    x = np.asarray(list(x), float)
    if len(x) < 3 or w <= 0:
        return x
    xp = np.concatenate([[x[0]] * w, x, [x[-1]] * w])
    ker = np.exp(-0.5 * (np.arange(-w, w + 1) / max(w / 1.6, 0.5)) ** 2)
    return np.convolve(xp, ker / ker.sum(), mode="valid")


# ------------------------------------------------------------------------------------------------------------------ fitting around solids
def _slab_extent(shapes, axis: str, s: float, half: float = 0.6):
    """(umin, umax, vmin, vmax) of the shapes cut by the slab s +- half along `axis`, or None when they do not reach it."""
    big = 1200.0
    dims = {"z": (big, big, 2 * half), "x": (2 * half, big, big), "y": (big, 2 * half, big)}[axis]
    pos = {"z": (0, 0, s), "x": (s, 0, 0), "y": (0, s, 0)}[axis]
    slab = Pos(*pos) * Box(*dims)
    lo = [1e9, 1e9]
    hi = [-1e9, -1e9]
    ix = {"z": (0, 1), "x": (1, 2), "y": (0, 2)}[axis]
    got = False
    for sh in shapes:
        try:
            bb0 = sh.bounding_box()
            sl = {"z": (bb0.min.Z, bb0.max.Z), "x": (bb0.min.X, bb0.max.X), "y": (bb0.min.Y, bb0.max.Y)}[axis]
            if s + half < sl[0] or s - half > sl[1]:
                continue
            x = sh & slab
            if x is None or float(x.volume) < 1e-6:
                continue
            bb = x.bounding_box()
            mn, mx = (bb.min.X, bb.min.Y, bb.min.Z), (bb.max.X, bb.max.Y, bb.max.Z)
            for j in (0, 1):
                lo[j], hi[j] = min(lo[j], mn[ix[j]]), max(hi[j], mx[ix[j]])
            got = True
        except Exception:
            continue
    return (lo[0], hi[0], lo[1], hi[1]) if got else None


def _interp_nan(x):
    x = np.asarray(x, float)
    ok = ~np.isnan(x)
    if not ok.any():
        return np.zeros_like(x)
    return np.interp(np.arange(len(x)), np.nonzero(ok)[0], x[ok])


def sec_extent(secs, s: float):
    """Slab extent (umin, umax, vmin, vmax) of a section list at station s (None outside its range)."""
    ss = [q[0] for q in secs]
    if s < ss[0] or s > ss[-1]:
        return None
    cu, cv, a, b = (float(np.interp(s, ss, [q[i] for q in secs])) for i in (1, 2, 3, 4))
    return (cu - a, cu + a, cv - b, cv + b)


def _slab_each(shapes, axis, s):
    out = []
    for sh in shapes:
        e = _slab_extent([sh], axis, s)
        if e is not None:
            out.append(e)
    return out


def fit_sections(core: Sequence, avoid: Sequence, axis: str, stations: Sequence[float], margin: float = 3.0, gap: float = 1.2,
                 avoid_secs: Sequence = (), canon: Callable[[float], tuple] | None = None, smooth_w: int = 2, min_half: float = 4.0, max_iter: int = 3, n_exp: float = 2.4, corner_k: float | None = None):
    """Outer sections that CONTAIN every `core` solid (plus `margin`) and stay `gap` clear of every `avoid` solid, as smooth as the two
    constraints allow.  canon(s) -> (a, b) or (cu, cv, a, b) is the target anatomical half-extent (centre defaults to the core's centre, interpolated
    where the core is absent); the fit grows it to cover the core, then removes the cheapest side facing an obstacle.  Returns [(s, cu, cv, a, b)].
    If core and avoid conflict the core wins."""
    n = len(stations)
    ext_c = [_slab_extent(core, axis, s) for s in stations]
    ext_a = [_slab_each(avoid, axis, s) + [e for e in (sec_extent(q, s) for q in avoid_secs) if e is not None] for s in stations]
    cen = np.full((n, 2), np.nan)
    need = np.full((n, 4), np.nan)
    for i, e in enumerate(ext_c):
        if e is not None:
            k = corner_k if corner_k else 2 ** (1 / n_exp)             # a superellipse only contains the corners of the core's section rectangle when scaled by 2^(1/n)
            cu0, cv0 = (e[0] + e[1]) / 2, (e[2] + e[3]) / 2
            hu, hv = (e[1] - e[0]) / 2 * k + margin, (e[3] - e[2]) / 2 * k + margin
            need[i] = (cu0 - hu, cu0 + hu, cv0 - hv, cv0 + hv)
            cen[i] = (cu0, cv0)
    cen = np.stack([smooth1d(_interp_nan(cen[:, 0]), 2), smooth1d(_interp_nan(cen[:, 1]), 2)], 1)
    c = np.zeros((n, 4))
    for i, s in enumerate(stations):
        if canon is not None:
            q = canon(s)
            cu, cv, a, b = (cen[i, 0], cen[i, 1], q[0], q[1]) if len(q) == 2 else q
            c[i] = (cu - a, cu + a, cv - b, cv + b)
            if not np.isnan(need[i, 0]):
                c[i] = (min(c[i, 0], need[i, 0]), max(c[i, 1], need[i, 1]), min(c[i, 2], need[i, 2]), max(c[i, 3], need[i, 3]))
        else:
            c[i] = need[i] if not np.isnan(need[i, 0]) else (cen[i, 0] - min_half, cen[i, 0] + min_half, cen[i, 1] - min_half, cen[i, 1] + min_half)
    for _ in range(max_iter):
        for i in range(n):
          for e in ext_a[i]:
            O = (e[0] - gap, e[1] + gap, e[2] - gap, e[3] + gap)
            S = c[i]
            if S[1] <= O[0] or S[0] >= O[1] or S[3] <= O[2] or S[2] >= O[3]:
                continue
            ref = (0.5 * (need[i, 0] + need[i, 1]), 0.5 * (need[i, 2] + need[i, 3])) if not np.isnan(need[i, 0]) else (cen[i, 0], cen[i, 1])
            moves = []
            for j, (lo_i, hi_i) in enumerate(((0, 1), (2, 3))):
                if ref[j] < 0.5 * (O[lo_i] + O[hi_i]):
                    new, idx, lim = O[lo_i], hi_i, need[i, hi_i]
                    ok = np.isnan(lim) or new >= lim
                    loss = (S[idx] - new) / (S[hi_i] - S[lo_i])
                else:
                    new, idx, lim = O[hi_i], lo_i, need[i, lo_i]
                    ok = np.isnan(lim) or new <= lim
                    loss = (new - S[idx]) / (S[hi_i] - S[lo_i])
                moves.append((0 if ok else 1, loss, idx, new, lim))
            moves.sort()
            _, _, idx, new, lim = moves[0]
            c[i, idx] = new if np.isnan(lim) else (max(new, lim) if idx in (1, 3) else min(new, lim))
        for j in range(4):
            c[:, j] = smooth1d(c[:, j], smooth_w)
        for i in range(n):
            if not np.isnan(need[i, 0]):
                c[i, 0], c[i, 1] = min(c[i, 0], need[i, 0]), max(c[i, 1], need[i, 1])
                c[i, 2], c[i, 3] = min(c[i, 2], need[i, 2]), max(c[i, 3], need[i, 3])
    out = []
    for i, s in enumerate(stations):
        a, b = max((c[i, 1] - c[i, 0]) / 2, min_half), max((c[i, 3] - c[i, 2]) / 2, min_half)
        out.append((float(s), float((c[i, 0] + c[i, 1]) / 2), float((c[i, 2] + c[i, 3]) / 2), float(a), float(b)))
    return out


def inflate_box(shape, d: float) -> Solid:
    """Axis-aligned bounding box of `shape` grown by d on every side (exact for box-like parts such as actuator envelopes)."""
    bb = shape.bounding_box()
    return Pos((bb.min.X + bb.max.X) / 2, (bb.min.Y + bb.max.Y) / 2, (bb.min.Z + bb.max.Z) / 2) * Box(bb.size.X + 2 * d, bb.size.Y + 2 * d, bb.size.Z + 2 * d)


# ------------------------------------------------------------------------------------------------------------------ rounded joints
def cyl_about(point, axis_dir, r: float, length: float) -> Solid:
    """Cylinder of radius r and the given length centred on `point` along `axis_dir` (joint-axis keep-out / housing)."""
    d = np.asarray(axis_dir, float)
    d = d / np.linalg.norm(d)
    pl = Plane(origin=tuple(float(x) for x in point), z_dir=tuple(float(x) for x in d))
    return pl.location * Pos(0, 0, 0) * Cylinder(r, length)


def round_end(outer: Solid, point, axis_dir, along, R: float, span: float = 400.0) -> Solid:
    """Round one end of `outer` about a joint axis: keep everything on the near side of the axis plane, plus the cylinder of radius R about the
    axis.  `along` is the direction from the body towards the end that gets rounded."""
    d = np.asarray(axis_dir, float)
    d = d / np.linalg.norm(d)
    al = np.asarray(along, float)
    al = al / np.linalg.norm(al)
    p = np.asarray(point, float)
    pl = Plane(origin=tuple(float(x) for x in p), z_dir=tuple(float(x) for x in al))
    half = pl.location * Pos(0, 0, -span / 2) * Box(span, span, span)       # slab behind the axis plane
    keep = half.fuse(cyl_about(p, d, R, span))
    return outer & keep


def ball_joint_cover(point, r: float) -> Solid:
    return Pos(*[float(x) for x in point]) * Sphere(r)


# ------------------------------------------------------------------------------------------------------------------ ribs / splits
def bulkheads(outer: Solid, axis: str, stations: Sequence[float], t: float = 2.5) -> Solid | None:
    """Thin discs (outer cross-section) at the given stations: they tie an internal chassis to the surrounding skin."""
    acc = None
    for s in stations:
        dims = {"z": (600, 600, t), "x": (t, 600, 600), "y": (600, t, 600)}[axis]
        pos = {"z": (0, 0, s), "x": (s, 0, 0), "y": (0, s, 0)}[axis]
        try:
            d = outer & (Pos(*pos) * Box(*dims))
            acc = d if acc is None else acc.fuse(d)
        except Exception:
            continue
    return acc


def anchor_ribs(item: Solid, outer: Solid, thick: float = 2.5, height_frac: float = 0.6, dirs=("x", "y", "-x", "-y")) -> Solid | None:
    """Ribs from an internal item (battery, board) out to the skin: slabs touching the item's faces, clipped to `outer`; the item is not cut."""
    bb = item.bounding_box()
    cx, cy, cz = (bb.min.X + bb.max.X) / 2, (bb.min.Y + bb.max.Y) / 2, (bb.min.Z + bb.max.Z) / 2
    h = bb.size.Z * height_frac
    far = 300.0
    acc = None
    for d in dirs:
        sgn = -1 if d.startswith("-") else 1
        ax = d.lstrip("-")
        if ax == "x":
            rib = Pos(bb.max.X + far / 2 if sgn > 0 else bb.min.X - far / 2, cy, cz) * Box(far, thick, h)
        else:
            rib = Pos(cx, bb.max.Y + far / 2 if sgn > 0 else bb.min.Y - far / 2, cz) * Box(thick, far, h)
        try:
            r = (rib & outer) - item
            if r is not None and float(r.volume) > 1.0:
                acc = r if acc is None else acc.fuse(r)
        except Exception:
            continue
    return acc


def split_plane(shape, axis: str, s: float):
    """(low, high) halves of a shape cut by the plane axis=s (each may be None when empty).  Tries a boolean intersect with a half-space box, then
    build123d `split`, then the complementary cut; a result is accepted only when its volume is a plausible share (5-95 %) of the whole."""
    from build123d import Keep, split as _split
    V = float(shape.volume)
    big = 800.0
    off = big / 2
    nrm = {"x": (1, 0, 0), "y": (0, 1, 0), "z": (0, 0, 1)}[axis]
    org = tuple(s * q for q in nrm)

    def half(sign):
        c = tuple(s * q + sign * off * q for q in nrm)
        return Pos(*c) * Box(big, big, big)

    def ok(r):
        try:
            return r is not None and r.is_valid and 0.05 * V < float(r.volume) < 0.95 * V
        except Exception:
            return False
    out = []
    for sign in (-1, 1):
        r = None
        for how in ("and", "split", "cut"):
            try:
                if how == "and":
                    r = shape & half(sign)
                elif how == "split":
                    r = _split(shape, Plane(origin=org, z_dir=nrm), keep=Keep.TOP if sign > 0 else Keep.BOTTOM)
                else:
                    r = shape.cut(half(-sign))
            except Exception:
                r = None
            if ok(r):
                break
            r = None
        out.append(r)
    return out[0], out[1]


# ------------------------------------------------------------------------------------------------------------------ primitives of the body
def capsule(p0, p1, r0: float, r1: float | None = None, n: int = 24) -> Solid:
    """Tapered capsule between two points (round ends): a finger phalange, a muscle belly, a rounded link."""
    r1 = r0 if r1 is None else r1
    p0, p1 = np.asarray(p0, float), np.asarray(p1, float)
    d = p1 - p0
    L = float(np.linalg.norm(d))
    pl = Plane(origin=tuple(float(x) for x in p0), z_dir=tuple(float(x) for x in d / L))
    w0 = Wire.make_circle(r0, pl)
    w1 = Wire.make_circle(r1, Plane(origin=tuple(float(x) for x in p1), z_dir=tuple(float(x) for x in d / L)))
    body = Solid.make_loft([w0, w1], ruled=True)
    return body.fuse(Pos(*[float(x) for x in p0]) * Sphere(r0)).fuse(Pos(*[float(x) for x in p1]) * Sphere(r1))


def muscle_profile(t: float, base: float, belly: float, belly_at: float = 0.35, top: float = 1.0, bottom: float = 0.8) -> float:
    """Multiplicative radius profile along a limb parameter t in [0,1] (0 proximal): `top` at t=0, `bottom` at t=1, a smooth belly bulge
    (factor `belly`, gaussian width 0.22) centred at belly_at."""
    lin = top + (bottom - top) * t
    return base * lin * (1 + (belly - 1) * math.exp(-0.5 * ((t - belly_at) / 0.22) ** 2))


def torso_sections(z0: float, z1: float, waist_w: float, chest_w: float, hip_w: float, depth: float, n: int = 12, waist_at: float = 0.30,
                   back_curve: float = 6.0, shoulder_round: float = 0.0):
    """Sections of a torso / pelvis from z0 (crotch-line) to z1 (shoulder line): hips wide, waist narrow, chest broad with slight forward bulge and
    a posterior curve (spine).  Half-widths returned as (cu = x centre shift, cv = 0, a = half depth, b = half width)."""
    out = []
    for i in range(n + 1):
        t = i / n
        w = np.interp(t, [0, waist_at * 0.5, waist_at, 0.7, 0.92, 1.0], [hip_w, hip_w * 0.97, waist_w, chest_w * 0.96, chest_w, chest_w * (1 - shoulder_round)])
        d = np.interp(t, [0, waist_at * 0.5, waist_at, 0.65, 0.9, 1.0], [depth * 1.02, depth * 0.95, depth * 0.88, depth * 1.08, depth * 1.0, depth * 0.82])
        shift = back_curve * math.sin(math.pi * t) - 0.2 * back_curve
        out.append((z0 + (z1 - z0) * t, -shift * 0.4 + 2.0 * (t > 0.6), 0.0, d / 2, w / 2))
    return out


def head_sections(z_chin: float, height: float, width: float, depth: float, x_off: float = 0.0):
    """Head: jaw base -> cheek -> cranium -> crown, face forward (+x).  Returns sections for loft(axis='z') (cu = x centre).  The table
    (fraction of height, x-centre, half-depth / depth, half-width / width) is the generic 'cranium + jaw taper' profile."""
    tab = [(0.00, 2.0, 0.34, 0.34), (0.08, 3.0, 0.38, 0.385), (0.18, 4.0, 0.43, 0.45), (0.32, 2.0, 0.48, 0.50), (0.50, -1.0, 0.50, 0.50),
           (0.68, -3.0, 0.49, 0.48), (0.84, -4.0, 0.43, 0.41), (0.94, -4.0, 0.32, 0.30), (1.00, -4.0, 0.16, 0.14)]
    return [(z_chin + f * height, x_off + cu, 0.0, depth * a, width * b) for f, cu, a, b in tab]


def loft_extent_check(solid: Solid, secs, axis: str = "z", tol: float = 3.0) -> float:
    """Largest distance (mm) by which the tessellated loft leaves the union box of its sections (lofts of strongly varying sections can overshoot
    / sheet out; returns 0 when the surface stays inside the sections' bounding box grown by tol)."""
    verts, _ = solid.tessellate(0.5)
    P = np.array([[v.X, v.Y, v.Z] for v in verts])
    ix = {"z": (0, 1, 2), "x": (1, 2, 0), "y": (0, 2, 1)}[axis]
    u, v, s = P[:, ix[0]], P[:, ix[1]], P[:, ix[2]]
    lo_u = min(q[1] - q[3] for q in secs) - tol; hi_u = max(q[1] + q[3] for q in secs) + tol
    lo_v = min(q[2] - q[4] for q in secs) - tol; hi_v = max(q[2] + q[4] for q in secs) + tol
    ex = [lo_u - u.min(), u.max() - hi_u, lo_v - v.min(), v.max() - hi_v]
    return float(max(0.0, *ex))


def hand(wrist, length: float = 82.0, palm_w: float = 38.0, palm_t: float = 21.0, side: int = 1, curl_deg: float = 14.0, thumb_out_deg: float = 55.0) -> Solid:
    """A relaxed human-like hand hanging along -z from `wrist` (world mm): flattened palm (loft), four tapered fingers of three phalanges with a gentle curl,
    and an opposed thumb (side=+1 left hand: thumb towards +x-forward/-y inward).  Finger lengths follow the usual 0.43/0.25/0.19 splits of the digit."""
    wx, wy, wz = [float(q) for q in wrist]
    palm_l = 0.5 * length
    secs = [(wz, wx, wy, palm_t * 0.46, palm_w * 0.40), (wz - palm_l * 0.45, wx, wy, palm_t * 0.52, palm_w * 0.50), (wz - palm_l, wx, wy, palm_t * 0.44, palm_w * 0.52)]
    palm = loft(with_caps([(s, cu, cv, a, b) for s, cu, cv, a, b in secs][::-1], 3.0, 3.0), "z", 2.6)
    parts = [palm]
    fl = [0.80, 0.90, 0.84, 0.66]                              # index, middle, ring, little relative lengths
    dig = length - palm_l
    for i, rel in enumerate(fl):
        y = wy + side * (-0.5 + (i + 0.5) / 4.0) * palm_w * 0.92 * -1.0
        L = dig * rel * 1.05
        seg = [0.45 * L, 0.30 * L, 0.25 * L]
        p = np.array([wx, y, wz - palm_l])
        r = palm_w * 0.105 * (1.0 - 0.10 * i)
        ang = 0.0
        for j, sl in enumerate(seg):
            ang += math.radians(curl_deg * (0.6 + 0.7 * j))
            q = p + np.array([math.sin(ang) * sl, 0.0, -math.cos(ang) * sl])
            parts.append(capsule(p, q, r, r * 0.86))
            p, r = q, r * 0.86
    th = math.radians(thumb_out_deg)
    p = np.array([wx + 5.0, wy - side * palm_w * 0.46, wz - palm_l * 0.30])
    r = palm_w * 0.125
    for j, sl in enumerate((0.40 * dig, 0.34 * dig, 0.30 * dig)):
        ang = th + math.radians(10 * j)
        q = p + np.array([math.sin(ang) * sl * 0.85, -side * math.cos(math.radians(40)) * sl * 0.35, -math.cos(ang) * sl * 0.8])
        parts.append(capsule(p, q, r, r * 0.84))
        p, r = q, r * 0.84
    h = parts[0]
    for q in parts[1:]:
        h = h.fuse(q)
    return h


FOOT_W = ((0.0, 0.55), (0.08, 0.70), (0.30, 0.58), (0.55, 0.82), (0.78, 0.95), (0.93, 0.80), (1.0, 0.50))     # plan width / max width: heel, arch waist, ball, toes


def foot_width(t: float) -> float:
    return float(np.interp(t, [q[0] for q in FOOT_W], [q[1] for q in FOOT_W]))


def foot_upper(x0: float, x1: float, z_sole_top: float, y_c: float, width: float, height: float, n: int = 12):
    """Sections (loft axis 'x') of a shoe-like organic foot above the sole plate: round heel, waisted arch, broad ball, tapering toe box; the instep
    is highest over the arch/ankle and falls away to the toes."""
    out = []
    for i in range(n + 1):
        t = i / n
        w = width * foot_width(t)
        h = float(np.interp(t, [0, 0.1, 0.35, 0.55, 0.8, 1.0], [height * 0.55, height * 0.85, height, height * 0.9, height * 0.55, height * 0.3]))
        out.append((x0 + (x1 - x0) * t, y_c, z_sole_top + h / 2 - 0.5, w / 2, h / 2))
    return out


def foot_sole(x0: float, x1: float, z_bot: float, thick: float, y_c: float, width: float, n: int = 14):
    """Sections (axis 'x') of a flat sole plate with the same plan outline as the foot (rounded-rectangle sections, bevelled by loft caps)."""
    return [(x0 + (x1 - x0) * i / n, y_c, z_bot + thick / 2, width * foot_width(i / n) / 2, thick / 2) for i in range(n + 1)]
