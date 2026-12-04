"""Shared helpers for the showpiece design.py files (hand-authored build123d). Imported via sys.path in each design.py."""
import math
from build123d import (Align, Axis, Box, Compound, Cylinder, Face, Location, Plane, Pos, Rot, Wire, Vector, extrude,
                       Sphere, Cone, Torus, Solid, fillet, chamfer, GeomType)

MIN = (Align.CENTER, Align.CENTER, Align.MIN)
CEN = (Align.CENTER, Align.CENTER, Align.CENTER)


def inv(a):
    return math.tan(a) - a


def gear_pts(z, m, ra, rf, s_pitch, phi_deg=20.0, n=6):
    """Closed polygon (list of (x,y)) of an involute gear (external) or the cavity of an internal gear, tooth symmetric about +x of each pitch."""
    phi = math.radians(phi_deg)
    R = z * m / 2
    rb = R * math.cos(phi)
    half0 = s_pitch / (2 * R) + inv(phi)

    def delta(r):                      # half-angle of the tooth at radius r
        return half0 - inv(math.acos(min(1.0, rb / r)))
    r0 = max(rb, rf)
    rs = [r0 + (ra - r0) * i / (n - 1) for i in range(n)]
    pts = []
    pitch_ang = 2 * math.pi / z
    for k in range(z):
        c = k * pitch_ang
        d_root = delta(r0)
        up = [(r, c + delta(r)) for r in rs]
        dn = [(r, c - delta(r)) for r in rs]
        seg = [(rf, c - d_root)] if rf < r0 - 1e-6 else []
        seg += dn
        da = delta(ra)
        for t in (-0.5, 0.0, 0.5):                         # tip arc
            seg.append((ra, c + t * da)) if t != 0 else seg.append((ra, c))
        seg += up[::-1]
        if rf < r0 - 1e-6:
            seg.append((rf, c + d_root))
        # root arc to next tooth
        a0 = c + d_root
        a1 = c + pitch_ang - d_root
        for t in (0.33, 0.66):
            seg.append((rf, a0 + (a1 - a0) * t))
        pts += seg
    out = []
    for r, a in pts:
        p = (r * math.cos(a), r * math.sin(a))
        if not out or abs(p[0] - out[-1][0]) + abs(p[1] - out[-1][1]) > 1e-4:
            out.append(p)
    return out


def prism(pts, h, z0=0.0):
    w = Wire.make_polygon([Vector(x, y, z0) for x, y in pts], close=True)
    return extrude(Face(w), amount=h)


def spur_gear(z, m, width, bore=0.0, backlash=0.06, phi=20.0):
    R = z * m / 2
    g = prism(gear_pts(z, m, R + m, R - 1.25 * m, math.pi * m / 2 - backlash, phi), width)
    if bore:
        g = g - Cylinder(bore / 2, width, align=MIN)
    return g


def ring_gear(z, m, width, r_out, backlash=0.06, phi=20.0):
    R = z * m / 2
    cav = prism(gear_pts(z, m, R + 1.25 * m, R - m, math.pi * m / 2 + backlash, phi), width)
    return Cylinder(r_out, width, align=MIN) - cav


def cylx(r, p0, p1, ri=0.0):
    """Cylinder (optionally tube) between 3D points p0 and p1."""
    v = Vector(*p1) - Vector(*p0)
    L = v.length
    c = Cylinder(r, L, align=MIN)
    if ri:
        c = c - Cylinder(ri, L, align=MIN)
    z = Vector(0, 0, 1)
    ax = z.cross(v)
    ang = math.degrees(math.acos(max(-1, min(1, z.dot(v) / L))))
    if ax.length > 1e-9 and ang > 1e-6:
        c = c.rotate(Axis((0, 0, 0), (ax.X, ax.Y, ax.Z)), ang)
    elif ang > 90:
        c = c.rotate(Axis.X, 180)
    return Pos(*p0) * c


def bar(p0, p1, w, t, r=None):
    """Rounded-end link bar between p0,p1 (xy plane or 3D), width w, thickness t (along local z about the p0-p1 line)."""
    pass


def sfillet(s, edges, r):
    try:
        return fillet(edges, r)
    except Exception:
        return s


def try_fillet(shape, sel, r):
    try:
        return shape.fillet(r, sel(shape))
    except Exception:
        return shape


def try_chamfer(shape, sel, r):
    try:
        return shape.chamfer(r, None, sel(shape))
    except Exception:
        return shape


def lbl(shape, name):
    shape.label = name
    return shape


def rotz(shape, deg, about=(0, 0, 0)):
    return shape.rotate(Axis(about, (0, 0, 1)), deg)


def edges_sel(s, z=None, rmin=0.0, rmax=1e9, axis="z", tol=1e-3, circles=True):
    """Circular edges of s lying at coordinate `z` along `axis` with radius in [rmin, rmax] (about that axis through 0,0)."""
    out = []
    k = {"x": 0, "y": 1, "z": 2}[axis]
    for e in s.edges():
        if circles and e.geom_type != GeomType.CIRCLE:
            continue
        c = e.center()
        v = (c.X, c.Y, c.Z)[k]
        if z is not None and abs(v - z) > tol:
            continue
        rad = e.radius if circles else 0
        if rmin <= rad <= rmax:
            out.append(e)
    return out


def ch(s, r, **kw):
    es = edges_sel(s, **kw)
    if not es:
        return s
    try:
        return s.chamfer(r, None, es)
    except Exception:
        return s


def fl(s, r, **kw):
    es = edges_sel(s, **kw)
    if not es:
        return s
    try:
        return s.fillet(r, es)
    except Exception:
        return s


def holes_on_circle(r, n, hole_r, h, z0=0.0, a0=0.0, hr=None):
    """Union of n cylinders (hole tools) on a bolt circle."""
    t = None
    for i in range(n):
        a = math.radians(a0 + 360.0 * i / n)
        c = Pos(r * math.cos(a), r * math.sin(a), z0) * Cylinder(hole_r, h, align=MIN)
        t = c if t is None else t + c
    return t


def arc_poly(r_in, r_out, a0, a1, n=5):
    """Annular sector polygon points (degrees)."""
    pts = [(r_out * math.cos(math.radians(a0 + (a1 - a0) * i / n)), r_out * math.sin(math.radians(a0 + (a1 - a0) * i / n))) for i in range(n + 1)]
    pts += [(r_in * math.cos(math.radians(a1 + (a0 - a1) * i / n)), r_in * math.sin(math.radians(a1 + (a0 - a1) * i / n))) for i in range(n + 1)]
    return pts


def outrunner(Rb=20.0, hs=8.0, shaft_d=5.0, bearing="625", slots=12, poles=14, tf=3.0, cap=2.0, wall=1.5, shaft_out=0.0, mount_r=None, mount_n=4, mount_d=3.0, cap_holes=4):
    """Brushless outrunner (gimbal / multirotor motor style), axis +z, mounting flange bottom at z=0. Returns (dict label->solid, info).
    Parts: base_flange (stator mount with boss), stator (lamination stack, slots x teeth + shoes), windings (one copper solid: 12 coils + star plate),
    bell (rotor cup + cap), magnets (ring with `poles` pole grooves), shaft. Bearings (two) are NOT included: info['bearing_z'] gives their z."""
    from standard_parts_shim import bearing_dims
    bd, bD, bB = bearing_dims(bearing)
    ri = bD / 2
    yo = ri + 3.0                                  # yoke outer radius
    gap, tm = 0.5, 1.0
    rsh = Rb - wall - tm - gap                      # shoe outer radius
    ts = 1.4                                        # shoe thickness
    sb = tf + 1.4                                   # stack bottom
    st = sb + hs
    parts = {}
    fr = Rb * 0.78
    mr = mount_r or (fr + yo) / 2
    flange = Cylinder(Rb * 0.78, tf, align=MIN) + Cylinder(yo, 1.4, align=MIN).moved(Location((0, 0, tf)))
    flange = flange - Cylinder(shaft_d / 2 + 0.5, tf + 1.4, align=MIN)
    for i in range(mount_n):
        a = math.radians(360 * i / mount_n + 45)
        flange = flange - Pos(mr * math.cos(a), mr * math.sin(a), 0) * Cylinder(mount_d / 2, tf, align=MIN)
    flange = ch(flange, .5, z=0, rmin=Rb * 0.78 - .1)
    parts["flange"] = flange
    # stator stack
    stat = Pos(0, 0, sb) * (Cylinder(yo, hs, align=MIN) - Cylinder(ri, hs, align=MIN))
    tw = max(2.2, 2 * math.pi * yo / slots * 0.42)
    for i in range(slots):
        a = 360.0 * i / slots
        tooth = Pos((yo + rsh - ts) / 2 - 0.0, 0, sb) * Box(rsh - ts - yo + 0.6, tw, hs, align=(Align.CENTER, Align.CENTER, Align.MIN))
        shoe = prism(arc_poly(rsh - ts, rsh, -360.0 / slots * 0.36, 360.0 / slots * 0.36), hs, z0=sb)
        stat = stat + (tooth + shoe).rotate(Axis.Z, a)
    parts["stator"] = stat
    # windings: coil shells around teeth + star-point plate under the stack (single solid)
    wnd = Pos(0, 0, tf) * (Cylinder(rsh - ts - 0.4, 0.7, align=MIN) - Cylinder(yo + 0.15, 0.7, align=MIN))
    cl = (rsh - ts) - yo - 0.6
    for i in range(slots):
        a = 360.0 * i / slots
        L = rsh - ts - yo - 0.8
        xc = yo + 0.6 + L / 2
        shell = Pos(xc, 0, sb - 1.4) * Box(L, tw + 2.6, hs + 2.8, align=(Align.CENTER, Align.CENTER, Align.MIN))
        core = Pos(xc, 0, sb - 1.4) * Box(L + 1, tw, hs + 2.8, align=(Align.CENTER, Align.CENTER, Align.MIN))
        wnd = wnd + (shell - core).rotate(Axis.Z, a)
    parts["windings"] = wnd
    # bell
    bz0, bz1 = tf + 0.4, st + 1.4 + 0.6 + cap
    bell = Pos(0, 0, bz0) * (Cylinder(Rb, bz1 - bz0, align=MIN) - Cylinder(Rb - wall, bz1 - bz0 - cap, align=MIN))
    bell = bell - Pos(0, 0, bz1 - cap) * Cylinder(shaft_d / 2, cap, align=MIN)
    for i in range(3):          # lightening windows in the cap
        a = math.radians(120 * i + 60)
        bell = bell - Pos((Rb * 0.55) * math.cos(a), (Rb * 0.55) * math.sin(a), bz1 - cap) * Cylinder(Rb * 0.14, cap, align=MIN)
    for i in range(cap_holes):
        a = math.radians(15 + 360.0 * i / cap_holes)
        bell = bell - Pos(0.8 * Rb * math.cos(a), 0.8 * Rb * math.sin(a), bz1 - cap) * Cylinder(1.5, cap, align=MIN)
    bell = ch(bell, .6, z=bz1, rmin=Rb - .1); bell = ch(bell, .4, z=bz0, rmin=Rb - .1)
    parts["bell"] = bell
    # magnets: ring with pole grooves
    mg = Pos(0, 0, sb) * (Cylinder(Rb - wall, hs, align=MIN) - Cylinder(Rb - wall - tm, hs, align=MIN))
    for i in range(poles):
        a = 360.0 * i / poles
        mg = mg - Pos(0, 0, sb) * prism(arc_poly(Rb - wall - tm - 0.01, Rb - wall - tm + 0.35, a - 0.9, a + 0.9, 2), hs)
    parts["magnets"] = mg
    sh_z0 = tf - 1.0 - shaft_out
    parts["shaft"] = Pos(0, 0, sh_z0) * Cylinder(shaft_d / 2, bz1 - sh_z0 + (0 if shaft_out == 0 else 0), align=MIN)
    info = dict(top=bz1, mount_r=mr, flange_r=fr, cap_hole_r=0.8 * Rb, cap_hole_a0=15.0, cap=cap, tf=tf, bearing_z=[sb, st - bB], bearing=bearing, stack=(sb, st), bore_r=ri, shoe_r=rsh, Rb=Rb)
    return parts, info


def servo_blank(L=40.7, W=19.7, H=42.9, ear_l=7.0, ear_t=2.5, ear_z=27.0, boss_d=14.0, boss_h=3.5, hole_d=4.4):
    """Hobby servo (MG996R class). Body L along x, W along y, base z=0; output shaft axis +z at x=-L/2+W/2 (end), ears at z=ear_z. Returns (body, horn, shaft_pos)."""
    body = Pos(0, 0, 0) * Box(L, W, H, align=(Align.CENTER, Align.CENTER, Align.MIN))
    ears = Pos(0, 0, ear_z) * Box(L + 2 * ear_l, W, ear_t, align=(Align.CENTER, Align.CENTER, Align.MIN))
    body = body + ears
    for sx in (-1, 1):
        for sy in (-1, 1):
            body = body - Pos(sx * (L / 2 + ear_l / 2 - 0.2), sy * 5, ear_z) * Cylinder(hole_d / 2 * 0.5 + 0.8, ear_t, align=MIN)
    sp = (-L / 2 + W / 2, 0)
    body = body + Pos(sp[0], sp[1], H) * Cylinder(W / 2 - 0.5, 2.0, align=MIN)           # gear-train bulge on top (rounded)
    body = body + Pos(sp[0], sp[1], H + 2.0) * Cylinder(3.0, boss_h, align=MIN)
    return body, sp


def stad(p0, p1, r, h, z0=0.0, hole=0.0):
    """Stadium (slot) plate between xy points p0,p1, half-width r, thickness h, bottom at z0, optional end holes of radius `hole`."""
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    L = math.hypot(dx, dy)
    ang = math.degrees(math.atan2(dy, dx))
    s = Pos(L / 2, 0, 0) * Box(L, 2 * r, h, align=(Align.CENTER, Align.CENTER, Align.MIN)) + Cylinder(r, h, align=MIN) + Pos(L, 0, 0) * Cylinder(r, h, align=MIN)
    if hole:
        s = s - Cylinder(hole, h, align=MIN) - Pos(L, 0, 0) * Cylinder(hole, h, align=MIN)
    s = s.rotate(Axis.Z, ang)
    return Pos(p0[0], p0[1], z0) * s
