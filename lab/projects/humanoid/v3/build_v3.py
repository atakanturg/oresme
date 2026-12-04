#!/usr/bin/env python3
"""v3 humanoid, PROPORTION-FIRST, continuous assembly. H=1150 mm. Left side built at +y, right side = mirror.
Every revolute joint is built the same way (see the JOINT PATTERN notes): the parent link carries a coaxial BARREL housing around the actuator,
the child link WRAPS that barrel with a concave cylindrical cut at +0.3 mm radial clearance, and the child is carried by a STUB that passes
through a bore (+0.3 mm) in the barrel end wall and starts 0.3 mm off the actuator output face, ending in an outer plate.  Shells are
modelled as SOLID envelopes (robust booleans); their mass is the 1.6 mm printed-wall mass (outer - shrunk-cavity volume), not the solid mass.
Real actuators (organic/actuators.json); real hand/head/waist subassemblies scaled and mounted (their servos removed).
    .venv/bin/python lab/projects/humanoid/v3/build_v3.py   -> export/humanoid_v3.step + parts.json + joints.json"""
from __future__ import annotations
import json, sys, time
from pathlib import Path
import numpy as np
from build123d import Box, Cylinder, Pos, Rot, Plane, Solid, Compound, Location, import_step, CenterOf, export_step
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(ROOT / "src"))
from oresme.tools import organic as OG

H = 1150.0
C = OG.canon_dims(H)
ACT = {a["id"]: a for a in json.loads((HERE.parent / "organic/actuators.json").read_text())["actuators"]}
DENS = 1.24e-3          # g/mm3 printed wall
WALL = 1.6
CLR = 0.3               # radial / axial running clearance at every joint (mm)
# envelope: (thickness along horn axis, long footprint, short footprint); AK: (len, dia, dia)
ENV = {"XM430-W350": (28.5, 46.5, 34.0), "XM540-W270": (33.5, 58.5, 44.0), "AK60-6": (39.5, 79.0, 79.0), "AK70-10": (44.0, 90.0, 90.0)}
AKD = {"AK60-6": 79.0, "AK70-10": 90.0}

ZA = 100.0                                   # ankle pitch axis
SHANK, THIGH = 0.246 * H, 0.245 * H
ZK = ZA + SHANK
ZH = ZK + THIGH
ZP = ZH + 116.0                              # pelvis top
ZS = 0.818 * H                               # shoulder axis
YH = C["hip_width"] / 2                      # 110
YS = C["shoulder_width"] / 2                 # 149
YARM = 158.0
ZE = ZS - 0.186 * H
HEADH = C["head"]
RB_N = 31.0                                  # barrel radius around an XM430 (corner radius 28.8)
ZPIT = H - HEADH - CLR - RB_N                # neck pitch axis: barrel top touches the head base with 0.3 mm
ABD = 14.0                                   # built-in arm abduction (deg)

P = []
def bb(s):
    b = s.bounding_box()
    return np.array([b.min.X, b.max.X, b.min.Y, b.max.Y, b.min.Z, b.max.Z])

def add(name, shape, link, kind, mass_g=None, keep=None):
    shape.label = name
    if mass_g is None:
        mass_g = abs(shape.volume) * DENS
    P.append(dict(name=name, shape=shape, link=link, kind=kind, mass_g=float(mass_g), keep=keep))
    return shape

def box(name, c, d, link, kind="chassis", clr=True):
    s = Pos(*c) * Box(*d)
    k = Pos(*c) * Box(*[x + 2 * CLR for x in d]) if clr else None
    return add(name, s, link, kind, keep=k)

def cyl(name, axis, c, r, length, link, kind="chassis"):
    rot = {"x": Rot(0, 90, 0), "y": Rot(-90, 0, 0), "z": Rot(0, 0, 0)}[axis]
    s = Pos(*c) * (rot * Cylinder(r, length))
    k = Pos(*c) * (rot * Cylinder(r + CLR, length + 2 * CLR))
    return add(name, s, link, kind, keep=k)

def act(aid, name, centre, axis, long, link):
    t, l, s_ = ENV[aid]
    cx, cy, cz = centre
    if aid.startswith("AK"):
        rot = {"x": Rot(0, 90, 0), "y": Rot(-90, 0, 0), "z": Rot(0, 0, 0)}[axis]
        sh = Pos(cx, cy, cz) * (rot * Cylinder(AKD[aid] / 2, t))
        kp = Pos(cx, cy, cz) * (rot * Cylinder(AKD[aid] / 2 + CLR, t))
    else:
        dims = {axis: t}
        dims[long] = l
        dims[[a for a in "xyz" if a != axis and a != long][0]] = s_
        sh = Pos(cx, cy, cz) * Box(dims["x"], dims["y"], dims["z"])
        kp = Pos(cx, cy, cz) * Box(dims["x"] + 2 * CLR, dims["y"] + 2 * CLR, dims["z"] + 2 * CLR)
    return add("act_" + name, sh, link, "act", ACT[aid]["mass_kg"] * 1000, keep=kp)

def shell(name, secs, axis, link, cuts=(), r0=0.0, r1=0.0, n=2.4, post=None):
    """SOLID envelope loft; mass = 1.6 mm wall equivalent. cuts: solids subtracted at build time (wrap sockets). post: Location applied before the cuts."""
    outer = OG.loft(OG.with_caps(secs, r0, r1) if (r0 or r1) else [list(q) for q in secs], axis, n, 40)
    cav = OG.loft(OG.with_caps(OG.shrink(secs, WALL), max(r0 - WALL, 1.0 if r0 else 0), max(r1 - WALL, 1.0 if r1 else 0)) if (r0 or r1) else OG.shrink(secs, WALL), axis, n, 40)
    wall_vol = abs(outer.volume) - abs(cav.volume)
    frac_wall = wall_vol / abs(outer.volume)
    if post is not None:
        outer = post * outer
    for c_ in cuts:
        outer = OG.bcut(outer, c_)
    sol = [x for x in outer.solids() if x.volume > 5.0]
    sol.sort(key=lambda z: -z.volume)
    s = sol[0]
    add(name, s, link, "shell", abs(s.volume) * frac_wall * DENS)
    return s

def cyl_cut(axis, c, r, length=400.0):
    rot = {"x": Rot(0, 90, 0), "y": Rot(-90, 0, 0), "z": Rot(0, 0, 0)}[axis]
    return Pos(*c) * (rot * Cylinder(r, length))

def scale0(shp, f):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.gp import gp_Trsf, gp_Pnt
    from build123d import Shape
    t = gp_Trsf(); t.SetScale(gp_Pnt(0, 0, 0), f)
    return Shape.cast(BRepBuilderAPI_Transform(shp.wrapped, t, True).Shape())

def abd_loc(side=1):
    return Pos(0, side * YS, ZS) * Rot(ABD * side, 0, 0) * Pos(0, -side * YS, -ZS)

def _abd_pt(p, side=1):
    a = np.radians(ABD) * side
    y, z = p[1] - side * YS, p[2] - ZS
    return (p[0], side * YS + y * np.cos(a) - z * np.sin(a), ZS + y * np.sin(a) + z * np.cos(a))

def barrel(name, axis, c, R, half_neg, half_pos, link, end_round=2.5, clip_z=None):
    """coaxial housing: exact filleted cylinder along `axis`, centred at c, spanning -half_neg..+half_pos about the centre; printed-wall mass."""
    L_ = half_neg + half_pos
    mid = [c[0], c[1], c[2]]
    ai = {"x": 0, "y": 1, "z": 2}[axis]
    mid[ai] += (half_pos - half_neg) / 2
    rot = {"x": Rot(0, 90, 0), "y": Rot(-90, 0, 0), "z": Rot(0, 0, 0)}[axis]
    cy = Cylinder(R, L_)
    try:
        cy = cy.fillet(end_round, list(cy.edges().filter_by(lambda e: e.geom_type.name == "CIRCLE")))
    except Exception:
        pass
    s_ = Pos(*mid) * (rot * cy)
    if clip_z is not None:
        s_ = OG.bcut(s_, Pos(0, 0, clip_z - 200) * Box(400, 400, 400))
    mass = (2 * np.pi * R * L_ + 2 * np.pi * R * R) * WALL * DENS
    add(name, s_, link, "shell", mass)
    return s_

# ------------------------------------------------------------------------------------------------------------------ left side
def build_left():
    L = "left_"
    yc, ys = YH, YS
    # ===================== LEG =====================
    # --- hip roll (pelvis carries the AK70 roll motor in a coaxial cap; hiproll_link hangs on a plate 0.3 mm off the motor face)
    XR = -53.0
    act("AK70-10", L + "hip_roll", (XR, yc, ZH + 64), "x", "z", "pelvis")
    shell(L + "hiprollcap", [(-76, yc, ZH + 64, 40, 40), (-68, yc, ZH + 64, 47, 47), (-34, yc, ZH + 64, 47, 47), (-31, yc, ZH + 64, 47, 47)], "x", "pelvis", n=2.0)
    shell(L + "pelvis_arm", [(50, XR, ZH + 64, 22, 30), (yc - 30, XR, ZH + 64, 22, 30)], "y", "pelvis", n=2.0)
    box(L + "hiproll_plate", (-31 + CLR + 0.8, yc, ZH + 64), (1.6, 60, 60), L + "hiproll_link")
    box(L + "hiproll_bar", (-4.35 + 0.3, yc, ZH + 47), (52.4, 40, 14), L + "hiproll_link")
    # --- hip pitch
    XP = 20.0
    act("AK70-10", L + "hip_pitch", (XP, yc, ZH), "y", "z", L + "hiproll_link")
    barrel(L + "hipcap", "y", (XP, yc, ZH), 48.0, 24, 25, L + "hiproll_link")
    cyl(L + "hip_stub", "y", (XP, yc + 24.8, ZH), 12.0, 5.0, L + "thigh")
    box(L + "hip_horn_plate", (XP, yc + 28.4, ZH - 30), (80, 1.6, 80), L + "thigh")
    t_sec = [(ZK + 36, 0, yc, 46, 42), (ZK + 140, 0, yc, 49, 49), (ZH - 110, 0, yc, 50, 48), (ZH - 55, 0, yc, 48, 46), (ZH - 12, 0, yc, 46, 44)]
    shell(L + "thigh", t_sec, "z", L + "thigh", cuts=[cyl_cut("y", (XP, yc, ZH), 48.0 + CLR)])
    # --- knee
    act("AK70-10", L + "knee", (0, yc, ZK), "y", "z", L + "thigh")
    barrel(L + "thigh_knee", "y", (0, yc, ZK), 48.0, 24, 25, L + "thigh")
    cyl(L + "knee_stub", "y", (0, yc + 24.8, ZK), 12.0, 5.0, L + "shank")
    box(L + "knee_horn_plate", (0, yc + 28.4, ZK - 40), (42, 1.6, 88), L + "shank")
    s_sec = [(ZA - 20, 0, yc, 24, 22), (ZA + 30, 0, yc, 25, 22), (ZA + 60, 0, yc, 31, 27), (ZA + 130, 0, yc, 35, 33), (ZA + 190, 0, yc, 36, 33), (ZK - 8, 0, yc, 38, 34)]
    shell(L + "shank", s_sec, "z", L + "shank", cuts=[cyl_cut("y", (0, yc, ZK), 48.0 + CLR)])
    # --- ankle pitch (shank carries the XM540 in a barrel; ankle_link on stub + outer plate; foot wraps the barrel)
    act("XM540-W270", L + "ankle_pitch", (0, yc, ZA), "y", "z", L + "shank")
    barrel(L + "ankle_cap", "y", (0, yc, ZA), 38.5, 19, 19, L + "shank")
    cyl(L + "ankle_stub", "y", (0, yc + 26.2, ZA), 10.0, 18.3, L + "ankle_link")
    box(L + "ankle_link", (0, yc + 34.5, 71.0), (44, 1.6, 82), L + "ankle_link")
    box(L + "ankle_front_plate", (14.25 + CLR + 0.8, yc + 9.15, 45.25), (1.6, 52.3, 30.5), L + "ankle_link")
    # --- ankle roll (motor in the foot)
    act("XM430-W350", L + "ankle_roll", (0, yc, 30.0), "x", "z", L + "foot")
    add(L + "foot_sole", Pos(42.5, yc, 4.0) * Box(175.0, 63.0, 8.0), L + "foot", "chassis", keep=Pos(42.5, yc, 4.0) * Box(175.6, 63.6, 8.6))
    slot = Pos(15.35, yc, 85) * Box(2.2 + 0.0, 120, 110)       # x 14.25..16.45: clears the front plate at every roll angle
    fsecs = [(-44, yc, 22, 22, 14), (-28, yc, 27, 27, 19), (0, yc, 30, 31, 23), (55, yc, 22, 30.5, 15), (105, yc, 16, 26, 9), (128, yc, 13, 18, 6)]
    shell(L + "foot", fsecs, "x", L + "foot", cuts=[slot], n=2.6)
    f_cuff = [(46, 0, yc, 38, 21), (100, 0, yc, 38, 21)]
    shell(L + "foot_cuff", f_cuff, "z", L + "foot", cuts=[cyl_cut("y", (0, yc, ZA), 38.5 + 5.0), slot], n=2.4)

    # ===================== ARM =====================
    XRS = -52.5
    act("XM430-W350", L + "shoulder_roll", (XRS, ys, ZS), "x", "z", "torso")
    shell(L + "shoulder_mount", [(-72, ys, ZS, 26, 26), (-68, ys, ZS, 31, 31), (-38.25, ys, ZS, 31, 31)], "x", "torso", n=2.0)
    shell(L + "shoulder_bridge", [(80, XRS, ZS, 15.9, 30), (ys - 5, XRS, ZS, 15.9, 30)], "y", "torso", n=2.0)
    box(L + "shoulder_plate", (-38.25 + CLR + 3.95, ys, ZS), (7.9, 34, 46), L + "shoulder_link")
    XSP = 2.25
    act("XM540-W270", L + "shoulder_pitch", (XSP, ys, ZS), "y", "z", L + "shoulder_link")
    barrel(L + "deltoid", "y", (XSP, ys, ZS), 38.5, 20, 19, L + "shoulder_link")
    cyl(L + "shoulder_stub", "y", (XSP, ys + 20.5, ZS), 10.0, 7.0, L + "uarm")
    box(L + "shoulder_disc", (XSP, ys + 25.1, ZS - 25), (50, 1.6, 100), L + "uarm")
    # upper arm: built unrotated, ABD about x, then wrapped around the (world-y) pitch barrel
    u_sec = [(ZE + 31.5, XSP, YARM, 26.5, 26.5), (ZE + 60, XSP, YARM, 27.0, 27.0), (ZE + 120, XSP, YARM, 28.5, 28.5), (ZS - 5, XSP, YARM, 30, 30)]
    shell(L + "uarm", u_sec, "z", L + "uarm", cuts=[cyl_cut("y", (XSP, ys, ZS), 38.5 + CLR)], post=abd_loc(1))
    # elbow (in the arm frame; rotated with the arm below)
    act("XM430-W350", L + "elbow", (XSP, YARM, ZE), "y", "x", L + "uarm")
    barrel(L + "elbowcap", "y", (XSP, YARM, ZE), RB_N, 19, 18, L + "uarm")
    cyl(L + "elbow_stub", "y", (XSP, YARM + 22.0, ZE), 9.0, 14.95, L + "farm")
    box(L + "elbow_plate", (XSP, YARM + 30.6, ZE - 22), (46, 1.6, 56), L + "farm")
    f_sec = [(ZE - 182, XSP, YARM, 19, 19), (ZE - 120, XSP, YARM, 22, 22), (ZE - 60, XSP, YARM, 26, 28), (ZE - 5, XSP, YARM, 30, 32)]
    shell(L + "farm", f_sec, "z", L + "farm", cuts=[cyl_cut("y", (XSP, YARM, ZE), RB_N + CLR)])

def joints_left():
    L = "left_"
    a = np.radians(ABD)
    return [
        (L + "hip_roll", "pelvis", L + "hiproll_link", (1, 0, 0), (-53, YH, ZH + 64), -25, 35, "AK70-10"),
        (L + "hip_pitch", L + "hiproll_link", L + "thigh", (0, 1, 0), (20, YH, ZH), -100, 40, "AK70-10"),
        (L + "knee", L + "thigh", L + "shank", (0, 1, 0), (0, YH, ZK), 0, 100, "AK70-10"),
        (L + "ankle_pitch", L + "shank", L + "ankle_link", (0, 1, 0), (0, YH, ZA), -40, 40, "XM540-W270"),
        (L + "ankle_roll", L + "ankle_link", L + "foot", (1, 0, 0), (0, YH, 30), -20, 20, "XM430-W350"),
        (L + "shoulder_roll", "torso", L + "shoulder_link", (1, 0, 0), (-52.5, YS, ZS), -10, 90, "XM430-W350"),
        (L + "shoulder_pitch", L + "shoulder_link", L + "uarm", (0, 1, 0), (2.25, YS, ZS), -60, 120, "XM540-W270"),
        (L + "elbow", L + "uarm", L + "farm", (0, float(np.cos(a)), float(np.sin(a))), tuple(_abd_pt((2.25, YARM, ZE))), 0, 120, "XM430-W350"),
    ]

# ------------------------------------------------------------------------------------------------------------------ centre + subassemblies
def load_sub(name):
    cx = HERE.parent / "complex"
    sh = import_step(str(cx / name / "export/model.step"))
    pj = json.loads((cx / name / "export/parts.json").read_text())
    out = []
    for s in sh.solids():
        c = s.center(CenterOf.MASS)
        d = [((p["com"][0] - c.X) ** 2 + (p["com"][1] - c.Y) ** 2 + (p["com"][2] - c.Z) ** 2) for p in pj]
        if s.volume < 0:
            s = Solid(s.wrapped.Reversed())
        out.append((pj[int(np.argmin(d))]["label"], s))
    return out

def build_center():
    # pelvis block (flat top at ZP), torso (flat bottom 0.3 above), both solid envelopes
    p_sec = [(ZH + 62, -8, 0, 60, 56), (ZH + 85, -8, 0, 64, 60), (ZP - 8, -6, 0, 62, 60), (ZP, -6, 0, 58, 56)]
    shell("pelvis", p_sec, "z", "pelvis")
    t_sec = [(ZP + CLR, 0, 0, 58, 92), (ZP + 40, 0, 0, 62, 94), (ZP + 95, 0, 0, 72, 108), (ZS - 25, 0, 0, 75, 115), (ZS - 8, 0, 0, 62, 100), (ZS - 4, 0, 0, 40, 60)]
    shell("torso", t_sec, "z", "torso")
    box("battery", (-20, 0, ZS - 105), (30, 70, 90), "torso", "lump", clr=False); P[-1]["mass_g"] = 330
    box("controller", (22, 0, ZS - 65), (14, 70, 50), "torso", "lump", clr=False); P[-1]["mass_g"] = 90
    # neck yaw: XM430 vertical in the torso, collar barrel, stub up into the neck column
    act("XM430-W350", "neck_yaw", (0, 0, ZS - 19), "z", "y", "torso")
    barrel("neck_collar", "z", (0, 0, ZS - 18.5), 31.0, 15.5, 15.35, "torso")             # top at ZS-3.15
    cyl("neck_yaw_stub", "z", (0, 0, ZS - 2.7), 9.0, 3.5, "neck")
    shell("neck", [(ZS - 2.85, 0, 0, 25.6, 25.6), (ZS + 20, 0, 0, 25.0, 25.0), (ZPIT, 0, 0, 25.6, 25.6)], "z", "neck")
    # neck pitch: XM430 in a barrel whose top touches the head base; head carried on stub + outer plate
    act("XM430-W350", "neck_pitch", (0, 0, ZPIT), "y", "x", "neck")
    barrel("neck_cap", "y", (0, 0, ZPIT), RB_N, 19, 18, "neck", clip_z=ZS - 2.85)
    cyl("neck_pitch_stub", "y", (0, 22.0, ZPIT), 9.0, 14.95, "head")
    box("neck_horn_plate", (0, 30.6, (ZPIT - 15 + 1000) / 2), (40, 1.6, 1000 - ZPIT + 15), "head")
    # head, waist: scaled subassemblies
    shd = HEADH / 215.0
    for nm, s in load_sub("head_neck"):
        if (nm in ("face_plate", "cranium_rear", "jaw")) or (nm.startswith("eye_") and nm.endswith(("_eyeball", "_iris", "_eyeball_cap", "_ring"))):
            add("head_" + nm, Pos(0, 0, H - 227 * shd) * scale0(s, shd), "head", "sub")
    sw = 0.55
    for nm, s in load_sub("waist"):
        if nm.startswith("waist_servo"):
            continue
        add("waist_" + nm, Pos(0, 0, ZP + 0.5 + 22) * scale0(s, sw), "torso", "sub")
    # hands (right hand model -> right side, mirrored to left); link = farm
    sh_ = C["hand_length"] / 265.0
    zw = ZE - 180.0
    for nm, s in load_sub("hand"):
        if nm.startswith(("servo", "spool", "forearm")):
            continue
        g = Pos(2.25, -YARM + 13 * sh_, zw - 75 * sh_) * (Rot(0, 0, -90) * Rot(180, 0, 0) * scale0(s, sh_))
        add("right_hand_" + nm, g, "right_farm", "sub")

def mirror_shape(sh):
    m = sh.mirror(Plane.XZ)
    if m.volume < 0:
        m = Solid(m.wrapped.Reversed())
    return m

def apply_abduction_and_mirror():
    # left arm elements except the shoulder-pitch stub/plate (coaxial with the world pitch axis) and the already-posed uarm shell
    for p in P:
        n = p["name"]
        if n.startswith(("left_elbowcap", "act_left_elbow", "left_elbow_stub", "left_elbow_plate", "left_farm")):
            for k in ("shape", "keep"):
                if p.get(k) is not None:
                    p[k] = abd_loc(1) * p[k]
            p["shape"].label = n
    # hands: copy right hand to left by mirroring, then abduct both
    rh = [p for p in P if p["name"].startswith("right_hand_")]
    for q in rh:
        m = dict(q); m["shape"] = mirror_shape(q["shape"]); m["name"] = q["name"].replace("right_", "left_"); m["link"] = "left_farm"; m["shape"].label = m["name"]
        P.append(m)
    for p in P:
        if p["name"].startswith("left_hand_"):
            p["shape"] = abd_loc(1) * p["shape"]; p["shape"].label = p["name"]
        elif p["name"].startswith("right_hand_"):
            p["shape"] = abd_loc(-1) * p["shape"]; p["shape"].label = p["name"]
    # mirror every left_* part (not the hand: already done)
    for p in [q for q in P if q["name"].startswith(("left_", "act_left_")) and not q["name"].startswith("left_hand_")]:
        nn = p["name"].replace("left_", "right_")
        m = dict(p); m["name"] = nn; m["link"] = p["link"].replace("left_", "right_")
        m["shape"] = mirror_shape(p["shape"]); m["shape"].label = nn
        m["keep"] = mirror_shape(p["keep"]) if p.get("keep") is not None else None
        P.append(m)

def trim():
    """shells are cut by the keep-out (part + 0.3 mm) of every non-shell part of a DIFFERENT link they intersect (bores, plate slots, pockets)."""
    bbs = {p["name"]: bb(p["shape"]) for p in P}
    solids = [p for p in P if p["kind"] != "shell"]
    for p in P:
        if p["kind"] != "shell":
            continue
        a = bbs[p["name"]]
        cuts = []
        for q in solids:
            if q["link"] == p["link"]:
                continue
            b = bbs[q["name"]]
            if a[0] < b[1] + 1 and b[0] < a[1] + 1 and a[2] < b[3] + 1 and b[2] < a[3] + 1 and a[4] < b[5] + 1 and b[4] < a[5] + 1:
                k = q.get("keep") or q["shape"]
                try:
                    if abs((p["shape"] & k).volume) > 0.5:
                        cuts.append(k)
                except Exception:
                    cuts.append(k)
        if not cuts:
            continue
        t0 = time.time()
        v0 = p["shape"].volume
        r = OG.bcut(p["shape"], *cuts)
        ps = sorted([x for x in r.solids() if x.volume > 5.0], key=lambda z: -z.volume)
        if not ps or abs(ps[0].volume) < 0.3 * abs(v0):
            print("TRIM FAILED", p["name"], flush=True)
            continue
        if len(ps) > 1:
            print("  pieces", p["name"], [round(x.volume) for x in ps], flush=True)
        keep_pieces = [x for x in ps if x.volume > 100.0]
        p["pieces"] = keep_pieces
        frac = sum(abs(x.volume) for x in keep_pieces) / abs(v0)
        p["mass_g"] *= frac
        print("trim", p["name"], len(cuts), round(time.time() - t0, 1), flush=True)

def flatten():
    flat = []
    for p in P:
        pcs = p.get("pieces") or [p["shape"]]
        norm = []
        for x in pcs:
            if isinstance(x, Solid):
                norm.append(x)
            else:
                norm.extend(x.solids())
        tot = sum(abs(x.volume) for x in norm) or 1.0
        for i, x in enumerate(sorted(norm, key=lambda z: -abs(z.volume))):
            if x.volume < 0:
                x = Solid(x.wrapped.Reversed())
            nm = p["name"] if i == 0 else f"{p['name']}_piece{i + 1}"
            x.label = nm
            flat.append(dict(p, pieces=None, name=nm, shape=x, mass_g=(x.area * WALL * DENS if p["kind"] == "shell" else p["mass_g"] * abs(x.volume) / tot)))
    P[:] = flat

def export():
    out = HERE / "export"
    out.mkdir(exist_ok=True)
    comp = Compound([p["shape"] for p in P], label="humanoid_v3")
    export_step(comp, str(out / "humanoid_v3.step"))
    info = []
    for p in P:
        s = p["shape"]
        c = s.center()
        info.append(dict(label=p["name"], link=p["link"], kind=p["kind"], mass_g=round(p["mass_g"], 2), vol=round(abs(s.volume), 1), com=[round(c.X, 2), round(c.Y, 2), round(c.Z, 2)], bbox=[round(float(x), 1) for x in bb(s)]))
    (out / "parts.json").write_text(json.dumps(info, indent=1))
    J = []
    for j in joints_left():
        J.append(dict(name=j[0], parent=j[1], child=j[2], axis=j[3], origin=j[4], lo=j[5], hi=j[6], motor=j[7]))
        J.append(dict(name=j[0].replace("left_", "right_"), parent=j[1].replace("left_", "right_"), child=j[2].replace("left_", "right_"), axis=list(j[3]),
                      origin=[j[4][0], -j[4][1], j[4][2]], lo=j[5], hi=j[6], motor=j[7], mirrored=True))
    J.append(dict(name="neck_yaw", parent="torso", child="neck", axis=(0, 0, 1), origin=(0, 0, ZS - 19), lo=-80, hi=80, motor="XM430-W350"))
    J.append(dict(name="neck_pitch", parent="neck", child="head", axis=(0, 1, 0), origin=(0, 0, ZPIT), lo=-25, hi=25, motor="XM430-W350"))
    (out / "joints.json").write_text(json.dumps(J, indent=1, default=list))
    tot = sum(p["mass_g"] for p in P)
    print("parts", len(P), "mass_kg", round(tot / 1000, 2), "actuators_kg", round(sum(p["mass_g"] for p in P if p["kind"] == "act") / 1000, 2))

def main():
    build_left()
    build_center()
    apply_abduction_and_mirror()
    trim()
    flatten()
    export()

if __name__ == "__main__":
    main()
