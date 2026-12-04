"""Servo-driven rotary-joint helpers (hand-authored). Local joint frame: +z = output axis, servo top face at z=0 (body z in [-H,0]), shaft at x=y=0,
body long direction +x. Parent wall z in [0, 2+B] holds a bearing at z in [2, 2+B]; hub (horn+shaft+hex flange) runs in that bearing; the child housing
captures the hex flange in a hex pocket (z in [wall+0.5, wall+4.5])."""
import math
from _lib import *
from standard_parts_shim import bearing_dims
from oresme.tools import standard_parts as SP

BIG = dict(name="MG996R-class", L=40.7, W=19.7, H=42.9, ear_l=7.0, ear_z=27.0, ear_t=2.5, bulge=2.0, bulge_d=18.5, boss_d=6.0, boss_h=3.5, hole=3.4,
           bearing="6001", F=36.0)
SMALL = dict(name="SG90-class", L=22.8, W=12.2, H=22.7, ear_l=4.85, ear_z=16.0, ear_t=1.5, bulge=2.0, bulge_d=11.0, boss_d=4.0, boss_h=3.0, hole=2.0,
             bearing="626", F=24.0)


def FR(origin, axis, long):
    return Location(Plane(origin=tuple(origin), x_dir=tuple(long), z_dir=tuple(axis)))


def hexp(F, h, z0=0.0):
    R = F / math.sqrt(3)
    return prism([(R * math.cos(math.radians(60 * i)), R * math.sin(math.radians(60 * i))) for i in range(6)], h, z0)


def dims(sp):
    bd, bD, bB = bearing_dims(sp["bearing"])
    return dict(bd=bd, bD=bD, bB=bB, wall=2.0 + bB, s0=sp["W"] / 2)


def servo_body(sp):
    d = dims(sp); L, W, H, s0 = sp["L"], sp["W"], sp["H"], d["s0"]
    xc = L / 2 - s0
    b = Pos(xc, 0, -H / 2) * Box(L, W, H)
    b = try_fillet(b, lambda s: s.edges().filter_by(Axis.Z), 1.0)
    ear = Pos(xc, 0, -H + sp["ear_z"] + sp["ear_t"] / 2) * Box(L + 2 * sp["ear_l"], W, sp["ear_t"])
    for sx in (-1, 1):
        for sy in (-1, 1):
            ear = ear - Pos(xc + sx * (L / 2 + sp["ear_l"] / 2 - 0.2), sy * W / 4, -H + sp["ear_z"]) * Cylinder(sp["hole"] / 2, sp["ear_t"], align=MIN)
    b = b + ear
    b = b + Pos(0, 0, 0) * Cylinder(sp["bulge_d"] / 2, sp["bulge"], align=MIN)
    b = b + Pos(0, 0, sp["bulge"]) * Cylinder(sp["boss_d"] / 2, sp["boss_h"], align=MIN)
    return b


def ear_holes(sp):
    d = dims(sp); L, W, H = sp["L"], sp["W"], sp["H"]; xc = L / 2 - d["s0"]
    return [(xc + sx * (L / 2 + sp["ear_l"] / 2 - 0.2), sy * W / 4, -H + sp["ear_z"]) for sx in (-1, 1) for sy in (-1, 1)]


def servo_cuts(sp):
    """Cut tools (local frame) for the housing that holds this servo: servo pocket (with ear slot and cable relief) + wall holes for bulge and bearing."""
    d = dims(sp); L, W, H = sp["L"], sp["W"], sp["H"]; xc = L / 2 - d["s0"]
    pk = Pos(xc, 0, -H / 2 - 0.15) * Box(L + 0.8, W + 0.8, H + 0.3)
    pk = pk + Pos(xc, 0, -H + sp["ear_z"] + sp["ear_t"] / 2) * Box(L + 2 * sp["ear_l"] + 0.8, W + 0.8, sp["ear_t"] + 0.4)
    pk = pk + Pos(xc, 0, -H - 3.0) * Box(L * 0.35, W - 4, 6.0)                       # cable relief beyond the servo bottom
    wc = Pos(0, 0, 0) * Cylinder(sp["bulge_d"] / 2 + 0.25, d["wall"], align=MIN) - Pos(0, 0, 2.0) * Cylinder(0.01, 0.01)
    wc = Cylinder(sp["bulge_d"] / 2 + 0.25, 2.0, align=MIN) + Pos(0, 0, 2.0) * Cylinder(d["bD"] / 2, d["bB"], align=MIN)
    return pk, wc


def hub_part(sp):
    d = dims(sp)
    h = Pos(0, 0, 2.2) * Cylinder(d["bd"] / 2, d["wall"] + 0.8 - 2.2, align=MIN) + hexp(sp["F"], 4.0, d["wall"] + 0.5)
    h = h - Pos(0, 0, 2.2) * Cylinder(sp["boss_d"] / 2, sp["boss_h"] + 0.8, align=MIN)
    h = ch(h, 0.6, z=d["wall"] + 4.5, circles=False) if False else h
    return h


def hex_pocket(sp):
    d = dims(sp)
    return hexp(sp["F"] + 0.5, 4.3, d["wall"] + 0.5)


def bearing_local(sp):
    from oresme.tools import standard_parts as SPn
    return Pos(0, 0, 2.0) * SPn.bearing(sp["bearing"])


def half_boxes(axis, p0):
    """(neg, pos) half-space boxes split at coordinate p0 along axis ('x','y','z')."""
    big = 2000.0
    ix = "xyz".index(axis)
    def bx(sign):
        c = [0, 0, 0]; c[ix] = p0 + sign * big / 2
        return Pos(*c) * Box(big, big, big)
    return bx(-1), bx(+1)


def _vol(r):
    return 0.0 if r is None else (float(r.volume) if hasattr(r, "volume") else float(sum(x.volume for x in r)))


def _axvec(axis, c, lo, hi):
    ix = "xyz".index(axis)
    p0 = list(c); p1 = list(c); p0[ix] = lo; p1[ix] = hi
    return p0, p1


def select_points(solid, axis, lo, hi, region, rad=3.4, n=4, step=3.0, exclude=()):
    """Candidate (u,v) points in the two other axes (x,y,z order) where a cylinder of radius `rad` along `axis` (lo..hi) lies fully inside `solid`;
    greedy farthest-point pick of n. exclude = list of (u,v,r) keep-out circles."""
    ix = "xyz".index(axis); oth = [k for k in range(3) if k != ix]
    (u0, u1), (v0, v1) = region
    cands = []
    u = u0
    while u <= u1 + 1e-9:
        v = v0
        while v <= v1 + 1e-9:
            if all((u - a) ** 2 + (v - b) ** 2 > (r + rad) ** 2 for a, b, r in exclude):
                c = [0, 0, 0]; c[oth[0]] = u; c[oth[1]] = v
                p0, p1 = _axvec(axis, c, lo, hi)
                cyl = cylx(rad, p0, p1)
                try:
                    if _vol(solid.intersect(cyl)) >= cyl.volume * 0.999:
                        cands.append((u, v))
                except Exception:
                    pass
            v += step
        u += step
    chosen = []
    for _ in range(n):
        if not cands:
            break
        if not chosen:
            best = cands[len(cands) // 2]
            cx, cy = (u0 + u1) / 2, (v0 + v1) / 2
            best = max(cands, key=lambda p: abs(p[0] - cx) + abs(p[1] - cy))
        else:
            best = max(cands, key=lambda p: min((p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2 for q in chosen))
        chosen.append(best)
        cands = [p for p in cands if (p[0] - best[0]) ** 2 + (p[1] - best[1]) ** 2 > (2 * rad + 1.5) ** 2]
    return chosen, ix, oth


def clamshell(asm, name, H, axis, p0, region, mat_a, mat_b=None, n=4, exclude=(), cb=3.2, engage=6.0):
    """Split housing solid H at coordinate p0 along `axis` into two printed halves joined by M3 screws; the screw pattern is chosen automatically
    where material is solid. Adds <name>_a / <name>_b and the M3 screws to the Assembly; returns the list of screw (u, v)."""
    ix = "xyz".index(axis)
    bb = H.bounding_box(); lo = (bb.min.X, bb.min.Y, bb.min.Z)[ix]; hi = (bb.max.X, bb.max.Y, bb.max.Z)[ix]
    pts, ix, oth = select_points(H, axis, lo, hi, region, n=n, exclude=exclude)
    La = int(round((p0 - lo - cb) + engage + 1.0))
    La += La % 2
    tmax = hi - p0 - 1.0
    if La - (p0 - lo - cb) > tmax - 0.6:
        La = int(tmax - 0.6 + (p0 - lo - cb)) // 2 * 2
    for k, (u, v) in enumerate(pts):
        c = [0, 0, 0]; c[oth[0]] = u; c[oth[1]] = v
        a0, a1 = _axvec(axis, c, lo, p0)
        H = H - cylx(1.7, a0, a1)
        b0, b1 = _axvec(axis, c, lo, lo + cb)
        H = H - cylx(3.0, b0, b1)
        t0, t1 = _axvec(axis, c, p0, p0 + (La - (p0 - lo - cb)) + 0.6)
        H = H - cylx(1.5, t0, t1)
    neg, posb = half_boxes(axis, p0)
    A_ = H.intersect(neg); B_ = H.intersect(posb)
    for nm, sh, mt in ((name + "_a", A_, mat_a), (name + "_b", B_, mat_b or mat_a)):
        sol = [x for r in (sh if isinstance(sh, list) or not hasattr(sh, "moved") else [sh]) for x in r.solids()]
        if len(sol) != 1:
            print("  warning:", nm, "has", len(sol), "solids; kept the largest")
        asm.add(nm, max(sol, key=lambda s: s.volume), material=mt)
    for k, (u, v) in enumerate(pts):
        c = [0, 0, 0]; c[oth[0]] = u; c[oth[1]] = v
        c[ix] = lo + cb
        d = ["+x", "+y", "+z"][ix]
        asm.hardware("screw", "M3", La, at=tuple(c), direction=d, label=f"{name}_screw_{k+1}")
    return pts
