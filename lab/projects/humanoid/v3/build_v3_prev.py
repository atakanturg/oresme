#!/usr/bin/env python3
"""v3 humanoid, PROPORTION-FIRST. H=1150 mm. Left side built at +y, right side = mirror. Real actuators (organic/actuators.json) in every joint;
real hand (complex/hand) and head (complex/head_neck) and waist (complex/waist) subassemblies uniformly scaled and mounted (servos of those removed).
    .venv/bin/python lab/projects/humanoid/v3/build_v3.py   -> export/humanoid_v3.step + parts.json + joints.json"""
from __future__ import annotations
import json, sys
from pathlib import Path
import numpy as np
from build123d import Box, Cylinder, Pos, Rot, Plane, Solid, Compound, Location, import_step, Axis
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(ROOT / "src"))
from oresme.tools import organic as OG

H = 1150.0
C = OG.canon_dims(H)
ACT = {a["id"]: a for a in json.loads((HERE.parent / "organic/actuators.json").read_text())["actuators"]}
DENS = 1.24e-3          # g/mm3, PETG-like printed wall
WALL = 1.6
GAP = 1.0
# envelope: (thickness along horn axis t, long footprint, short footprint) / AK = (dia, len)
ENV = {"XM430-W350": (28.5, 46.5, 34.0), "XM540-W270": (33.5, 58.5, 44.0), "AK60-6": (39.5, 79.0, 79.0), "AK70-10": (44.0, 90.0, 90.0)}

# ---- key heights (mm)
ZA = 100.0                                   # ankle pitch axis
SHANK, THIGH = 0.246 * H, 0.245 * H          # 283, 282
ZK = ZA + SHANK
ZH = ZK + THIGH                             # hip pitch axis
YH = C["hip_width"] / 2                     # 110
ZP = ZH + 116.0
ZPIT = 962.0                                # neck pitch axis (head base is 997)                             # pelvis top
ZS = 0.818 * H                              # shoulder axis
YS = C["shoulder_width"] / 2                # 149
YARM = 158.0
ZE = ZS - 0.186 * H                         # elbow axis
HEADH = C["head"]
ABD = 14.0                                   # built-in arm abduction (deg): hands clear the thighs
def _abd_pt(p, side=1):
    a = np.radians(ABD) * side
    y, z = p[1] - side * YS, p[2] - ZS
    return (p[0], side * YS + y * np.cos(a) - z * np.sin(a), ZS + y * np.sin(a) + z * np.cos(a))
def abd_loc(side=1):
    return Pos(0, side * YS, ZS) * Rot(ABD * side, 0, 0) * Pos(0, -side * YS, -ZS)                           # 153

P = []          # parts: dict(name, shape, link, kind, mass_g)
def add(name, shape, link, kind, mass_g=None):
    shape.label = name
    if shape.volume < 0:
        print("NEGATIVE VOLUME", name, shape.volume, type(shape).__name__, flush=True)
    if mass_g is None:
        mass_g = shape.volume * DENS
    P.append(dict(name=name, shape=shape, link=link, kind=kind, mass_g=float(mass_g)))
    return shape

def act(aid, name, centre, axis, long, link):
    """actuator envelope: horn axis `axis` (x/y/z), long footprint along `long`. Dynamixel = box, AK = cylinder."""
    t, l, s = ENV[aid]
    cx, cy, cz = centre
    if aid.startswith("AK"):
        rot = {"x": Rot(0, 90, 0), "y": Rot(-90, 0, 0), "z": Rot(0, 0, 0)}[axis]
        sh = Pos(cx, cy, cz) * (rot * Cylinder(t_dia(aid) / 2, t))
    else:
        dims = {axis: t}
        others = [a for a in "xyz" if a != axis]
        dims[long] = l
        dims[[a for a in others if a != long][0]] = s
        sh = Pos(cx, cy, cz) * Box(dims["x"], dims["y"], dims["z"])
    add("act_" + name, sh, link, "act", ACT[aid]["mass_kg"] * 1000)
    return sh

def t_dia(aid):
    return {"AK60-6": 79.0, "AK70-10": 90.0}[aid]

def box(name, c, d, link, kind="chassis"):
    return add(name, Pos(*c) * Box(*d), link, kind)

def shell(name, secs, axis, link, cuts=(), r0=0.0, r1=0.0, n=2.4, wall=WALL, kind="shell"):
    print("shell", name, flush=True)
    import itertools, math
    mean_r = sum((q[3] + q[4]) / 2 for q in secs) / len(secs)
    expect = 2 * math.pi * mean_r * (secs[-1][0] - secs[0][0]) * wall
    s = None
    for dn, dr in itertools.product((0.0, -0.2, 0.2, -0.1, 0.1), (0.0, 2.0, 4.0)):
        try:
            outer, cav = OG.hollow(secs, axis, wall, n + dn, r0 + (dr if r0 else 0), r1 + (dr if r1 else 0))
            s = OG.bcut(outer, cav)
        except Exception:
            s = None
            continue
        want = secs[-1][0] - secs[0][0]
        got = (lambda b: b[{"x": 1, "y": 3, "z": 5}[axis]] - b[{"x": 0, "y": 2, "z": 4}[axis]])(bb(s))
        if s.is_valid and len(s.solids()) == 1 and 0.4 * expect < s.volume < 2.0 * expect and got > 0.9 * want:
            break
        s = None
    if s is None:
        outer, cav = OG.hollow(secs, axis, wall, n, r0, r1)
        s = OG.hollow_solid(outer, [cav])
        print("hollow_solid fallback", name, flush=True)
    if cuts:
        s = OG.bcut(s, *cuts)
    return add(name, s, link, kind)

def cyl_y(cx, cz, y0, y1, r):      # cylinder along y from y0 to y1
    return Pos(cx, (y0 + y1) / 2, cz) * (Rot(-90, 0, 0) * Cylinder(r, y1 - y0))

def scale0(shp, f):
    """uniform scale about the world origin INCLUDING the shape's own location (build123d .scale() leaves the location unscaled)."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.gp import gp_Trsf, gp_Pnt
    from build123d import Shape
    t = gp_Trsf(); t.SetScale(gp_Pnt(0, 0, 0), f)
    return Shape.cast(BRepBuilderAPI_Transform(shp.wrapped, t, True).Shape())

def lr(side):
    return (1 if side == "left" else -1)

def build_left():
    L = "left_"
    yc = YH
    # ================= LEG (5 dof) =================
    # actuators
    ankR = act("XM430-W350", L + "ankle_roll", (0, yc, 30.0), "x", "z", L + "foot")
    ankP = act("XM540-W270", L + "ankle_pitch", (0, yc, ZA), "y", "z", L + "shank")
    knee = act("AK70-10", L + "knee", (0, yc, ZK), "y", "z", L + "thigh")
    hipP = act("AK70-10", L + "hip_pitch", (20.0, yc, ZH), "y", "z", L + "hiproll_link")
    hipR = act("AK70-10", L + "hip_roll", (-53.0, yc, ZH + 64), "x", "z", "pelvis")
    sole = Pos(42.5, yc, 4.0) * Box(175.0, 63.0, 8.0)
    add(L + "foot_sole", sole, L + "foot", "chassis")
    fsecs = [(-44, yc, 22, 22, 14), (-28, yc, 27, 27, 19), (0, yc, 30, 31, 23), (55, yc, 22, 30.5, 15), (105, yc, 16, 26, 9), (128, yc, 13, 18, 6)]
    shell(L + "foot", fsecs, "x", L + "foot", n=2.6)
    # ankle link: pitch-horn stub (coaxial, passes through the shank wall), outer plate beyond the shank, base plate above the roll motor.
    # NOTE: the load path from the ankle-roll horn up to this base plate is NOT modelled (roll motor floats 6 mm below it).
    add(L + "ankle_stub", Pos(0, yc + 20.5, ZA) * (Rot(-90, 0, 0) * Cylinder(10.0, 7.0)), L + "ankle_link", "chassis")
    box(L + "ankle_link", (0, yc + 25.2, 90.65), (44, 1.6, 62.7), L + "ankle_link")
    box(L + "ankle_link_base", (0, yc + 3.4, 60.0), (44, 44.0, 1.4), L + "ankle_link")
    s_sec = [(ZA - 30, 0, yc, 24, 22), (ZA + 10, 0, yc, 26, 22), (ZA + 60, 0, yc, 31, 27), (ZA + 130, 0, yc, 35, 33), (ZA + 190, 0, yc, 36, 33), (ZK - 56, 0, yc, 33, 29)]
    shell(L + "shank", s_sec, "z", L + "shank", r0=2, r1=2)
    # knee: stub through the thigh wall to an outer plate that carries the shank
    add(L + "knee_stub", Pos(0, yc + 33.0, ZK) * (Rot(-90, 0, 0) * Cylinder(12.0, 22.0)), L + "shank", "chassis")
    box(L + "knee_horn_plate", (0, yc + 44.5, ZK - 28), (42, 1.6, 64), L + "shank")
    t_sec = [(ZK + 58, 0, yc, 47, 43), (ZK + 140, 0, yc, 49, 49), (ZH - 110, 0, yc, 50, 48), (ZH - 62, 0, yc, 48, 45)]
    shell(L + "thigh", t_sec, "z", L + "thigh", r0=8, r1=6)
    k_sec = [(yc - 24, 0, ZK, 46, 46), (yc - 4, 0, ZK, 48, 48), (yc + 18, 0, ZK, 48, 48), (yc + 23.5, 0, ZK, 46, 46)]
    shell(L + "thigh_knee", k_sec, "y", L + "thigh", r0=1.5, r1=1.5, n=2.0)
    # hip: roll plate on the roll-motor face, bar to the pitch motor, cap; thigh hangs from an outer plate + coaxial stub
    box(L + "hiproll_plate", (-27.5, yc, ZH + 64), (1.6, 60, 60), L + "hiproll_link")
    box(L + "hiproll_bar", (-1.0, yc, ZH + 53), (52, 40, 1.6), L + "hiproll_link")
    h_sec = [(yc - 24, 20, ZH, 46, 46), (yc - 4, 20, ZH, 48, 48), (yc + 18, 20, ZH, 48, 48), (yc + 23.5, 20, ZH, 46, 46)]
    shell(L + "hipcap", h_sec, "y", L + "hiproll_link", r0=1.5, r1=1.5, n=2.0)
    add(L + "hip_stub", Pos(20.0, yc + 29.5, ZH) * (Rot(-90, 0, 0) * Cylinder(12.0, 14.0)), L + "thigh", "chassis")
    box(L + "hip_horn_plate", (20.0, yc + 35.3, ZH - 24), (80, 1.6, 72), L + "thigh")
    # hip-roll cap: coaxial with the roll axis (x) and fixed to the pelvis
    rc = [(-76, yc, ZH + 64, 40, 40), (-66, yc, ZH + 64, 47, 47), (-40, yc, ZH + 64, 47, 47), (-33, yc, ZH + 64, 44, 44)]
    shell(L + "hiprollcap", rc, "x", "pelvis", r0=2, r1=2, n=2.0)
    box(L + "pelvis_arm", (-53.0, 62.0, ZH + 64), (36, 12.0, 60), "pelvis")

    # ================= PELVIS (holds hip roll motors) =================
    # ================= ARM =================
    ys = YS
    rollm = act("XM430-W350", L + "shoulder_roll", (-37.0, ys, ZS), "x", "z", "torso")
    pitm = act("XM540-W270", L + "shoulder_pitch", (2.25, ys, ZS), "y", "z", L + "shoulder_link")
    box(L + "shoulder_plate", (-21.25, ys, ZS), (3.0, 34, 50), L + "shoulder_link")
    # deltoid: lofted along y (s=y, cu=x, cv=z, a=half x, b=half z)
    d_sec = [(ys - 22, 2, ZS, 22, 26), (ys - 8, 2, ZS, 29, 36), (ys + 8, 2, ZS, 30, 36), (ys + 18, 2, ZS, 27, 33)]
    shell(L + "deltoid", d_sec, "y", L + "shoulder_link", r0=2, r1=2, n=2.3)
    add(L + "shoulder_stub", Pos(2.25, ys + 23.6, ZS) * (Rot(-90, 0, 0) * Cylinder(10.0, 11.0)), L + "uarm", "chassis")
    box(L + "shoulder_disc", (6.0, ys + 27.5, ZS - 16), (50, 3.0, 76), L + "uarm")
    elb = act("XM430-W350", L + "elbow", (0, YARM, ZE), "y", "x", L + "uarm")
    u_sec = [(ZE + 14, 0, YARM, 26.5, 26.5), (ZE + 60, 0, YARM, 27.0, 27.0), (ZE + 120, 0, YARM, 28.5, 28.5), (ZS - 38, 0, YARM, 30, 30)]
    shell(L + "uarm", u_sec, "z", L + "uarm", r0=2, r1=2, n=2.1)
    # elbow housing: cylinder coaxial with the elbow, hides the motor; forearm top sits against it
    e_sec = [(YARM - 21, 0, ZE, 28.5, 28.5), (YARM, 0, ZE, 29, 29), (YARM + 21, 0, ZE, 28.5, 28.5)]
    shell(L + "elbowcap", e_sec, "y", L + "uarm", r0=4, r1=4, n=2.0)
    add(L + "elbow_stub", Pos(0, YARM + 22.0, ZE) * (Rot(-90, 0, 0) * Cylinder(10.0, 16.0)), L + "farm", "chassis")
    box(L + "elbow_plate", (0, YARM + 30.3, ZE - 24), (46, 1.6, 52), L + "farm")
    f_sec = [(ZE - 180, 0, YARM, 19, 19), (ZE - 120, 0, YARM, 22, 22), (ZE - 60, 0, YARM, 26, 26), (ZE - 36, 0, YARM, 27.5, 27.5)]
    shell(L + "farm", f_sec, "z", L + "farm", r0=2, r1=6, n=2.1)
    return dict(ankle_z=ZA)


JOINTS = []          # (name, parent_link, child_link, axis, origin(mm world, left), lo, hi, motor)
def joints_left():
    L = "left_"
    return [
        (L + "hip_roll", "pelvis", L + "hiproll_link", (1, 0, 0), (-53, YH, ZH + 64), -25, 35, "AK70-10"),
        (L + "hip_pitch", L + "hiproll_link", L + "thigh", (0, 1, 0), (20, YH, ZH), -100, 40, "AK70-10"),
        (L + "knee", L + "thigh", L + "shank", (0, 1, 0), (0, YH, ZK), 0, 100, "AK70-10"),
        (L + "ankle_pitch", L + "shank", L + "ankle_link", (0, 1, 0), (0, YH, ZA), -40, 40, "XM540-W270"),
        (L + "ankle_roll", L + "ankle_link", L + "foot", (1, 0, 0), (0, YH, 30), -20, 20, "XM430-W350"),
        (L + "shoulder_roll", "torso", L + "shoulder_link", (1, 0, 0), (-37, YS, ZS), -10, 90, "XM430-W350"),
        (L + "shoulder_pitch", L + "shoulder_link", L + "uarm", (0, 1, 0), (2.25, YS, ZS), -60, 120, "XM540-W270"),
        (L + "elbow", L + "uarm", L + "farm", (0, float(np.cos(np.radians(ABD))), float(np.sin(np.radians(ABD)))), tuple(_abd_pt((0, YARM, ZE))), 0, 120, "XM430-W350"),
    ]

def mirror_part(p):
    n = p["name"]
    nn = n.replace("left_", "right_", 1) if n.startswith(("left_", "act_left_")) else n
    nn = n.replace("left_", "right_")
    sh = p["shape"].mirror(Plane.XZ)
    if sh.volume < 0:
        sh = Solid(sh.wrapped.Reversed())
    sh.label = nn
    return dict(name=nn, shape=sh, link=p["link"].replace("left_", "right_"), kind=p["kind"], mass_g=p["mass_g"])

def build_center():
    # ---- pelvis: shell around hip roll motors (x -62..-22) and waist base; from ZH+? (rounded) to ZP
    p_sec = [(ZH + 14, 0, 0, 58, 128), (ZH + 40, 0, 0, 62, 130), (ZH + 80, 0, 0, 64, 118), (ZP, 0, 0, 60, 100)]
    return p_sec

def main():
    build_left()
    # subassemblies
    cx = HERE.parents[0] / "complex"
    from build123d import CenterOf
    def load(name):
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
    sh_ = 1.2 * C["hand_length"] / 265.0
    zw = ZE - 180.0
    for nm, s in load("hand"):
        if nm.startswith(("servo", "spool", "forearm")):
            continue
        g = Pos(0, -YARM + 13 * sh_, zw - 75 * sh_) * (Rot(0, 0, -90) * Rot(180, 0, 0) * scale0(s, sh_))
        add("right_hand_" + nm, g, "right_farm", "sub")
    for q in [p for p in P if p["name"].startswith("right_hand_")]:
        m = dict(q); m["shape"] = q["shape"].mirror(Plane.XZ); m["shape"].label = q["name"].replace("right_", "left_"); m["name"] = q["name"].replace("right_", "left_"); m["link"] = "left_farm"
        P.append(m)
    shd = HEADH / 215.0
    keep = ("face_plate", "cranium_rear", "jaw")
    for nm, s in load("head_neck"):
        if (nm.startswith(keep) and not nm.startswith("jaw_pin")) or (nm.startswith("eye_") and nm.endswith(("_eyeball", "_iris"))):
            add("head_" + nm, Pos(0, 0, H - 227 * shd) * scale0(s, shd), "head", "sub")
    sw = 0.55
    for nm, s in load("waist"):
        if nm.startswith("waist_servo"):
            continue
        add("waist_" + nm, Pos(0, 0, ZP - 3) * scale0(s, sw), "torso" if nm in ("pitch_cradle", "torso_mount", "waist_pin_roll", "waist_pin_pitch") or nm == "yaw_turntable" or nm.startswith("waist_inner") else "pelvis", "sub")
    # pelvis
    p_sec = [(ZH + 62, -8, 0, 60, 56), (ZH + 85, -8, 0, 64, 60), (ZP - 8, -6, 0, 62, 60), (ZP, -6, 0, 58, 56)]
    shell("pelvis", p_sec, "z", "pelvis", r0=6, r1=2)
    # torso
    t_sec = [(ZP + 7, 0, 0, 58, 92), (ZP + 40, 0, 0, 62, 94), (ZP + 95, 0, 0, 72, 108), (ZS - 25, 0, 0, 75, 115), (ZS - 20, 0, 0, 62, 100), (ZS - 10, 0, 0, 40, 60)]
    shell("torso", t_sec, "z", "torso", r0=6, r1=6)
    # shoulder mounts (behind the roll motors, hidden) -- joins chest to roll motor
    for sg in (1,):
        sm = [(100, -44.5, ZS, 21, 32), (YS - 10, -44.5, ZS, 21, 31), (YS + 20, -44.5, ZS, 20.5, 30)]
        shell("left_shoulder_mount", sm, "y", "torso", r0=4, r1=6)
    # battery + controller lumps
    box("battery", (-20, 0, ZS - 105), (30, 70, 90), "torso", "lump"); P[-1]["mass_g"] = 330
    box("controller", (22, 0, ZS - 65), (14, 70, 50), "torso", "lump"); P[-1]["mass_g"] = 90
    # neck: yaw motor in chest, column with pitch motor, head
    ZN = ZS - 11.0
    act("XM430-W350", "neck_yaw", (0, 0, ZN - 8), "z", "y", "torso")
    zpit = ZPIT
    act("XM430-W350", "neck_pitch", (0, 0, zpit), "y", "x", "neck")
    n_sec = [(ZS - 14, 0, 0, 29, 29), (ZS + 30, 0, 0, 28.5, 28.5), (989, 0, 0, 27.5, 27.5)]
    shell("neck", n_sec, "z", "neck", r0=3, r1=3)
    box("neck_horn_plate", (0, 16.3, (zpit - 18 + 996) / 2), (40, 1.6, 996 - zpit + 18), "head")
    # built-in arm abduction (left arm + both hands), applied before mirroring the rest
    for p in P:
        if p["link"] in ("left_uarm", "left_farm") and not p["name"].startswith("left_hand_") or p["name"].startswith("act_left_elbow"):
            p["shape"] = abd_loc(1) * p["shape"]; p["shape"].label = p["name"]
        elif p["name"].startswith("left_hand_"):
            p["shape"] = abd_loc(1) * p["shape"]; p["shape"].label = p["name"]
        elif p["name"].startswith("right_hand_"):
            p["shape"] = abd_loc(-1) * p["shape"]; p["shape"].label = p["name"]
    # left side items mirrored
    left = [p for p in P if p["name"].startswith(("left_", "act_left_")) and not p["name"].startswith("left_hand_")]
    for p in left:
        P.append(mirror_part(p))
    # waist yaw motor mass placeholder
    # trimming: shells cut by every non-shell part (act/chassis/sub/lump) they intersect
    import os
    if not os.environ.get('NOTRIM'):
        trim()
        symmetrize_shells()
    flatten()
    if not os.environ.get('NOTRIM'):
        resolve()
    export()

def bb(s):
    b = s.bounding_box()
    return np.array([b.min.X, b.max.X, b.min.Y, b.max.Y, b.min.Z, b.max.Z])

def trim():
    sol = [p for p in P if p["kind"] != "shell"]
    bbs = {p["name"]: bb(p["shape"]) for p in P}
    import time
    for p in P:
        if p["kind"] != "shell":
            continue
        t0 = time.time()
        a = bbs[p["name"]]
        cuts = []
        for q in sol:
            b = bbs[q["name"]]
            if a[0] < b[1] and b[0] < a[1] and a[2] < b[3] and b[2] < a[3] and a[4] < b[5] and b[4] < a[5]:
                if q["name"].startswith("head_") != p["name"].startswith("head"):
                    pass
                try:
                    if abs((p["shape"] & q["shape"]).volume) > 0.5:
                        cuts.append(q["shape"])
                except Exception:
                    cuts.append(q["shape"])
        if cuts:
            v0 = p["shape"].volume
            try:
                res = OG.bcut(p["shape"], *cuts)
                pcs = [x for x in res.solids() if x.volume > 5.0]
            except Exception:
                pcs = []
            good = []
            for x in pcs:
                try:
                    x.tessellate(0.05, 0.2)[0]; good.append(x)
                except Exception:
                    try:
                        y = x.fix(); y.tessellate(0.05, 0.2)[0]; good.append(y)
                    except Exception:
                        print("DROPPED unusable piece", p["name"], round(x.volume, 1))
            if not any(x.volume > 0.3 * v0 for x in good):
                print("bulk trim failed, sequential", p["name"], flush=True)
                cur = p["shape"]
                for cshape in cuts:
                    try:
                        r2 = OG.bcut(cur, cshape)
                        if r2.volume > 0.5 * cur.volume and r2.is_valid:
                            cur = r2
                    except Exception:
                        pass
                good = []
                for x in cur.solids():
                    if x.volume > 5.0:
                        try:
                            x.tessellate(0.05, 0.2)[0]; good.append(x)
                        except Exception:
                            pass
            if not any(x.volume > 0.3 * v0 for x in good):
                print("TRIM FAILED, keeping untrimmed", p["name"], flush=True)
                good = [p["shape"]] if len(p["shape"].solids()) == 1 else list(p["shape"].solids())
            if sum(x.volume for x in good) > 1.02 * v0:
                print("trim grew volume (void became solid); dropping extra pieces", p["name"], flush=True)
                good = [p["shape"]]
            p["pieces"] = good
            p["mass_g"] = sum(x.volume for x in good) * DENS
            print("trim", p["name"], len(cuts), round(time.time() - t0, 1), flush=True)

def flatten():
    flat = []
    for p in P:
        pcs = p.get("pieces") or ([x for x in p["shape"].solids() if x.volume > 5.0] if p["kind"] == "shell" else [p["shape"]])
        norm = []
        for x in pcs:
            if isinstance(x, Solid):
                norm.append(x)
            elif len(x.solids()):
                norm.extend(x.solids())
            else:
                try:
                    norm.append(Solid(Shell(list(x.shells())[0].wrapped)) if False else Solid.make_solid(list(x.shells())[0]))
                except Exception:
                    print("cannot solidify", p["name"], flush=True)
        pcs = norm
        for i, x in enumerate(sorted(pcs, key=lambda z: -z.volume)):
            nm = p["name"] if i == 0 else f"{p['name']}_piece{i + 1}"
            if x.volume < 0:
                x = Solid(x.wrapped.Reversed())
            x.label = nm
            flat.append(dict(p, pieces=None, name=nm, shape=x, mass_g=(x.volume * DENS if p["kind"] == "shell" else p["mass_g"] if i == 0 else 0.0)))
    P[:] = flat

SUBS = ("left_hand_", "right_hand_", "head_", "waist_")
def _grp(n):
    return next((q for q in SUBS if n.startswith(q)), n)
def _prio(n):
    if any(k in n for k in ("cap", "deltoid", "mount")): return 3
    if n.startswith(("pelvis", "torso")): return 2
    return 1
UNRESOLVED = []
def resolve(tol=0.5, passes=2):
    for _ in range(passes):
        changed = False
        bbs = {p["name"]: bb(p["shape"]) for p in P}
        for i, a in enumerate(P):
            for b in P[i + 1:]:
                if a["link"] == b["link"] or (_grp(a["name"]) == _grp(b["name"]) != a["name"]):
                    continue
                x, y = bbs[a["name"]], bbs[b["name"]]
                if not (x[0] < y[1] and y[0] < x[1] and x[2] < y[3] and y[2] < x[3] and x[4] < y[5] and y[4] < x[5]):
                    continue
                try:
                    v = abs((a["shape"] & b["shape"]).volume)
                except Exception:
                    continue
                if v < tol:
                    continue
                sh = [q for q in (a, b) if q["kind"] == "shell"]
                if not sh:
                    continue
                cutee, cutter = (sh[0], b if sh[0] is a else a) if len(sh) == 1 else ((a, b) if _prio(a["name"]) <= _prio(b["name"]) else (b, a))
                try:
                    r = OG.bcut(cutee["shape"], cutter["shape"])
                    ps = sorted([z for z in r.solids() if z.volume > 5.0], key=lambda z: -z.volume)
                    ps[0].tessellate(0.05, 0.2)[0]
                    cutee["shape"] = ps[0]; ps[0].label = cutee["name"]
                    cutee["mass_g"] = ps[0].volume * DENS
                    bbs[cutee["name"]] = bb(ps[0]); changed = True
                except Exception as e:
                    print("resolve failed", cutee["name"], cutter["name"], flush=True)
        if not changed:
            break

def symmetrize_shells():
    """right-side shells = mirror of the trimmed left-side shells (boolean cuts of mirrored hollow solids are unreliable)."""
    byname = {p["name"]: p for p in P}
    for p in P:
        if p["kind"] == "shell" and p["name"].startswith("left_"):
            r = byname.get(p["name"].replace("left_", "right_", 1))
            if r is None:
                continue
            pcs = p.get("pieces") or [p["shape"]]
            out = []
            for x in pcs:
                m = x.mirror(Plane.XZ)
                if m.volume < 0:
                    m = Solid(m.wrapped.Reversed())
                out.append(m)
            r["pieces"] = out
            r["mass_g"] = p["mass_g"]

def export():
    out = HERE / "export"
    out.mkdir(exist_ok=True)
    comp = Compound([p["shape"] for p in P], label="humanoid_v3")
    from build123d import export_step
    export_step(comp, str(out / "humanoid_v3.step"))
    info = []
    for p in P:
        s = p["shape"]
        c = s.center(CenterOf.MASS) if False else s.center()
        info.append(dict(label=p["name"], link=p["link"], kind=p["kind"], mass_g=round(p["mass_g"], 2), com=[round(c.X, 2), round(c.Y, 2), round(c.Z, 2)], bbox=[round(float(x), 1) for x in bb(s)]))
    (out / "parts.json").write_text(json.dumps(info, indent=1))
    J = []
    for j in joints_left():
        J.append(dict(name=j[0], parent=j[1], child=j[2], axis=j[3], origin=j[4], lo=j[5], hi=j[6], motor=j[7]))
        sx = lambda v: [v[0], -v[1], v[2]]
        a = j[3]
        J.append(dict(name=j[0].replace("left_", "right_"), parent=j[1].replace("left_", "right_"), child=j[2].replace("left_", "right_"),
                      axis=[a[0], a[1], a[2]] if a[1] else [-a[0], -a[1], -a[2]] if False else list(a), origin=sx(j[4]), lo=j[5], hi=j[6], motor=j[7], mirrored=True))
    J.append(dict(name="neck_yaw", parent="torso", child="neck", axis=(0, 0, 1), origin=(0, 0, ZS - 19), lo=-80, hi=80, motor="XM430-W350"))
    J.append(dict(name="neck_pitch", parent="neck", child="head", axis=(0, 1, 0), origin=(0, 0, ZPIT), lo=-25, hi=25, motor="XM430-W350"))
    (out / "joints.json").write_text(json.dumps(J, indent=1, default=list))
    tot = sum(p["mass_g"] for p in P)
    print("parts", len(P), "mass_kg", round(tot / 1000, 2), "actuators_kg", round(sum(p["mass_g"] for p in P if p["kind"] == "act") / 1000, 2))

from build123d import CenterOf
if __name__ == "__main__":
    main()
