"""Shared helpers for the complex humanoid subassemblies: hinge frames, clevis (fork + tongue + pin) builders, rods, skins.
Canonical hinge frame: axis = local X through the origin, the PARENT body lies behind (-Z), the CHILD ahead (+Z), palmar/front = local -Y."""
import math
import numpy as np
from build123d import (Align, Axis, Box, Compound, Cylinder, Location, Plane, Pos, Rot, Solid, Sphere, Vector, Cone, Wire, Edge)
from oresme.tools import organic as O

CLR = 0.2          # radial pin/bore clearance [mm] (window 0.15-0.6)


def unit(v):
    v = np.asarray(v, float)
    return v / np.linalg.norm(v)


def FR(o, x, z):
    """Location mapping the canonical frame (x,z given in world) at origin o into the world."""
    return Location(Plane(origin=tuple(float(q) for q in o), x_dir=tuple(float(q) for q in unit(x)), z_dir=tuple(float(q) for q in unit(z))))


def cylx(r, x0, x1, y=0.0, z=0.0):
    return Pos((x0 + x1) / 2, y, z) * (Rot(Y=90) * Cylinder(r, x1 - x0))


def cylz(r, z0, z1, x=0.0, y=0.0):
    return Pos(x, y, (z0 + z1) / 2) * Cylinder(r, z1 - z0)


def rod(p0, p1, r, ext=0.0):
    p0, p1 = np.asarray(p0, float), np.asarray(p1, float)
    d = p1 - p0
    L = float(np.linalg.norm(d))
    u = d / L
    c = (p0 + p1) / 2
    return Location(Plane(origin=tuple(c), z_dir=tuple(u))) * Cylinder(r, L + 2 * ext)


def fuse_all(shapes):
    shapes = [s for s in shapes if s is not None]
    acc = shapes[0]
    for s in shapes[1:]:
        acc = acc.fuse(s)
    return acc


def single(shape):
    """Largest solid of a boolean result (drops dust)."""
    ss = list(shape.solids())
    if len(ss) == 1:
        return ss[0]
    return max(ss, key=lambda s: s.volume)


def try_fillet(shape, sel, r):
    try:
        return shape.fillet(r, sel(shape))
    except Exception:
        return shape


# ------------------------------------------------------------------------------------------------ clevis
def clevis_dims(W, d=None, e_min=None):
    """pin diameter d, tongue width tt, slot gap g, ear thickness e for a parent end of width W."""
    d = d or min(3.2, max(2.0, round(0.19 * W, 1)))
    tt = 2.3 * d
    g = tt + 0.5
    return dict(d=d, tt=tt, g=g, e=(W - g) / 2, bore_r=d / 2 + CLR, W=W)


def fork_apply(body, fr, R_e, cd, rho, ear_extra=0.0, keep_hx=None):
    """Parent end: round `body` about the hinge axis (radius R_e), cut the slot (gap g, swept radius rho) and the pin bores through the ears."""
    hx = cd["W"] / 2 + 1.0 + ear_extra
    kx = keep_hx or hx
    keep = Pos(0, 0, -150) * Box(2 * kx, 600, 300)
    keep = keep.fuse(cylx(R_e, -kx, kx))
    b = body & keep.moved(fr)
    g, Rs = cd["g"], rho + 0.3
    slot = cylx(Rs, -g / 2, g / 2).fuse(Pos(0, 0, Rs / 2 + 2) * Box(g, 2 * Rs, Rs + 4))
    b = b - slot.moved(fr)
    b = b - cylx(cd["bore_r"], -hx, hx).moved(fr)
    return b


def tongue(fr, R_n, cd, s):
    """Child proximal lug + neck (z in [0, s]) in hinge frame."""
    tt = cd["tt"]
    t = cylx(R_n, -tt / 2, tt / 2).fuse(Pos(0, 0, s / 2) * Box(tt, 2 * R_n, s))
    return t


def tongue_bore(fr, cd):
    return cylx(cd["bore_r"], -cd["tt"] / 2 - 1, cd["tt"] / 2 + 1).moved(fr)


def pin_solid(fr, cd, length=None):
    L = length or (cd["W"] - 0.4)
    p = cylx(cd["d"] / 2, -L / 2, L / 2)
    try:
        p = p.chamfer(0.3, None, p.edges())
    except Exception:
        pass
    return p.moved(fr)


def chord(a1, y1, a2, y2, th_deg):
    """Closed-form straight tendon span between a point on the parent (y1, z=-a1) and one on the child (y2, z=+a2) of a hinge flexed by th (+Z toward -Y)."""
    t = math.radians(th_deg)
    py, pz = y2 * math.cos(t) - a2 * math.sin(t), y2 * math.sin(t) + a2 * math.cos(t)
    return math.hypot(py - y1, pz + a1)


def loft_z(secs, n=2.4, k=36):
    return O.loft(secs, "z", n, k)


# ------------------------------------------------------------------------------------------------ servo envelope / pocket
def servo_env(w, l, h, ear_l, ear_t, ear_y, boss_d=11.0, boss_h=3.0, shaft_d=4.9, shaft_h=5.0, shaft_dz=0.0):
    """Hobby-servo envelope, local frame: body centred on the origin in x (w, across ears) and z (l); y from 0 (bottom) to h (top); output shaft up (+y)
    at z = shaft_dz. Ear plate (length ear_l along z) at height ear_y. Returns one Solid."""
    b = Pos(0, h / 2, 0) * Box(w, h, l)
    ear = Pos(0, ear_y + ear_t / 2, 0) * Box(w, ear_t, ear_l)
    boss = Pos(0, h + boss_h / 2, shaft_dz) * (Rot(X=90) * Cylinder(boss_d / 2, boss_h))
    shaft = Pos(0, h + boss_h + shaft_h / 2, shaft_dz) * (Rot(X=90) * Cylinder(shaft_d / 2, shaft_h))
    s = b.fuse(ear).fuse(boss).fuse(shaft)
    return single(try_fillet(s, lambda q: q.edges().filter_by(Axis.Y), 0.8))


def servo_pocket(w, l, h, ear_l, ear_t, ear_y, pad=0.3):
    b = Pos(0, h / 2, 0) * Box(w + 2 * pad, h + 2 * pad, l + 2 * pad)
    ear = Pos(0, ear_y + ear_t / 2, 0) * Box(w + 2 * pad, ear_t + 2 * pad, ear_l + 2 * pad)
    return b.fuse(ear)


def SPH(r):
    """Sphere with its poles on X (avoids invalid booleans seen with the default pole axis on grazing cuts)."""
    return Rot(Y=90) * Sphere(r)


def pocket_for(S, pad=0.3, ear_l=None):
    """Padded servo envelope (body + ear plate + boss + shaft), recentred so it encloses servo_env(**S) with `pad` clearance; S = servo_env kwargs."""
    p = pad
    env = servo_env(S["w"] + 2 * p, S["l"] + 2 * p, S["h"] + 2 * p, (ear_l or S["ear_l"]) + 2 * p, S["ear_t"] + 2 * p, S["ear_y"] - p,
                    S["boss_d"] + 2 * p, S["boss_h"] + p, S["shaft_d"] + 2 * p, S["shaft_h"] + 2 * p, S["shaft_dz"])
    return Pos(0, -p, 0) * env
