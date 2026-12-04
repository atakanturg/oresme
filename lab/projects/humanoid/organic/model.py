"""Unified humanoid (torso + head + 2 arms + pelvis + 2 legs) assembled with the Oresme mate solver.

Convention: world-neutral zero pose, x forward, y left, z up, mm.  Every part is MODELLED with the origin at its own proximal joint
point (actuator front-face centre) and in its zero-pose orientation; the assembly mate solver (tools/assembly.py) finds every
translation.  Nothing below places a part by absolute coordinates: the only numbers are intra-part dimensions (a link length is the
distance from its own plate to its own pocket) and mate offsets.

Per joint:   actuator back face  <-> parent pocket floor   (coincident)
             actuator side faces <-> parent pocket walls   (2x coincident)   => actuator fixed to the parent link
             child plate hole    <-> actuator horn         (concentric)
             child plate face    <-> actuator front face   (coincident)      => one spin DOF left = the revolute joint
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from build123d import Box, Cylinder, Location, Plane, Pos

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "src"))
from oresme.tools import assembly as A  # noqa: E402

HERE = Path(__file__).resolve().parent
X, Y, Z = np.array([1., 0, 0]), np.array([0., 1, 0]), np.array([0., 0, 1])
HORN_R, HORN_H, HOLE_R, TP, BW, WALL, FLOOR = 6.0, 3.0, 6.2, 4.0, 14.0, 3.0, 4.0

# envelope dimensions (fx short footprint, fy long footprint, t thickness along the horn axis) of the candidate actuators, mm.
# XL/XM430 28.5 x 34 x 46.5 and XM540 33.5 x 44 x 58.5 from the ROBOTIS e-manual drawings (not re-fetched: the e-manual TLS cert was
# expired on 2026-10-30; dimensions UNVERIFIED), STS3215 45.2 x 24.7 x 35 and AK60-6 79 dia x 39.5 from retailer listings.
ENVELOPE = {
    "XL430-W250": (34.0, 46.5, 28.5), "XM430-W350": (34.0, 46.5, 28.5), "XM540-W270": (44.0, 58.5, 33.5),
    "STS3215": (35.0, 45.2, 24.7), "LX-16A": (36.0, 50.0, 26.0), "AK60-6": (79.0, 79.0, 39.5),
}
DEFAULT_ACT = "XM430-W350"

DEFAULT_PARAMS = dict(HY=65.0, L_THIGH=160.0, L_SHANK=160.0, ANKLE_DROP=55.0, SOLE_BELOW=30.0, SOLE_L=130.0, SOLE_W=70.0,
                      SOLE_T=6.0, SOLE_DX=8.0, TORSO_H=110.0, TORSO_W=150.0, TORSO_D=76.0, SH_Z=85.0, UARM=110.0, FARM=100.0,
                      PEL_W=170.0, PEL_D=70.0, PEL_H=36.0, SHELL=2.5, HEAD_H=80.0)


def unit(v):
    v = np.asarray(v, float)
    return v / np.linalg.norm(v)


def box(c, s):
    return Pos(*[float(x) for x in c]) * Box(*[float(x) for x in s])


def frame_loc(origin, a, l):
    """Location of a frame with z = horn axis a, y = long footprint direction l, at `origin`."""
    a, l = unit(a), unit(l)
    ex = np.cross(l, a)
    return Location(Plane(origin=tuple(float(x) for x in origin), x_dir=tuple(float(x) for x in ex), z_dir=tuple(float(x) for x in a)))


def actuator_part(act_id, a, l):
    fx, fy, t = ENVELOPE[act_id]
    body = box((0, 0, -t / 2), (fx, fy, t))
    horn = Pos(0, 0, HORN_H / 2) * Cylinder(HORN_R, HORN_H)
    return frame_loc((0, 0, 0), a, l) * body.fuse(horn)


def beam(p0, p1, w=BW):
    p0, p1 = np.asarray(p0, float), np.asarray(p1, float)
    d = p1 - p0
    size = np.abs(d) + w
    size[np.abs(d) < 1e-9] = w
    return box((p0 + p1) / 2, size)


def path_beams(p0, p1, via):
    """Axis-aligned beam path from p0 towards p1 visiting only the axes listed in `via` (e.g. 'zy')."""
    pts, cur, out = [np.asarray(p0, float)], np.asarray(p0, float).copy(), []
    for ax in via:
        i = "xyz".index(ax)
        nxt = cur.copy()
        nxt[i] = p1[i]
        if abs(nxt[i] - cur[i]) > 1e-9:
            out.append(beam(cur, nxt))
        cur = nxt
    return out


class Joint:
    def __init__(self, name, parent, child, a, l, d, via="", floor=FLOOR, kind="revolute", lower=-90, upper=90, role=""):
        self.name, self.parent, self.child = name, parent, child
        self.a, self.l, self.d = unit(a), unit(l), np.asarray(d, float)
        self.via, self.floor, self.kind, self.lower, self.upper, self.role = via, floor, kind, lower, upper, role
        self.act = DEFAULT_ACT


def build_spec(P, acts=None):
    """Joint list (tree).  acts: {joint_name: actuator id}.  Offsets that depend on an actuator's size use THAT joint's envelope, so a larger
    actuator moves the next joint outward instead of colliding with it (symmetric left/right choice expected)."""
    acts = acts or {}
    J = []
    HY, L1, L2 = P["HY"], P["L_THIGH"], P["L_SHANK"]
    for s, sn in ((1, "left"), (-1, "right")):
        n = lambda j: f"{sn}_{j}"
        env = lambda j: ENVELOPE[acts.get(n(j), DEFAULT_ACT)]     # (fx, fy, t)
        t = lambda j: env(j)[2]
        fwd = TP + WALL + env("hip_pitch")[0] / 2 + 3.0
        # ---- leg (yaw z, roll x, pitch y; knee y; ankle pitch y, roll x)
        J += [
            Joint(n("hip_yaw"), "base", n("hipyaw_link"), -Z, X, (0, s * HY, 8.0 - t("hip_yaw")), "", lower=-45, upper=45, role="hip_yaw"),
            Joint(n("hip_roll"), n("hipyaw_link"), n("hiproll_link"), X, Z, (-fwd, 0, -(env("hip_roll")[1] / 2 + 28.75)), "xz", lower=-30, upper=30, role="hip_roll"),
            Joint(n("hip_pitch"), n("hiproll_link"), n("thigh"), s * Y, Z, (fwd, s * t("hip_pitch") / 2, 0), "x", lower=-100, upper=60, role="hip_pitch"),
            Joint(n("knee_pitch"), n("thigh"), n("shank"), -s * Y, Z, (0, -s * t("knee_pitch"), -L1), "z", lower=0, upper=125, role="knee"),
            Joint(n("ankle_pitch"), n("shank"), n("ankle_link"), s * Y, Z, (0, s * t("ankle_pitch"), -L2), "z", lower=-45, upper=50, role="ankle_pitch"),
            Joint(n("ankle_roll"), n("ankle_link"), n("foot"), X, Z,
                  (t("ankle_roll") / 2, -s * 14.25, -(env("ankle_pitch")[1] / 2 + env("ankle_roll")[1] / 2 + 2 * WALL + 2.5)), "zy", lower=-25, upper=25, role="ankle_roll"),
        ]
        # ---- arm
        J += [
            Joint(n("shoulder_pitch"), "base", n("shoulder_link"), s * Y, Z, (0, s * (P["TORSO_W"] / 2 + t("shoulder_pitch")), 0), "", floor=0, lower=-170, upper=60, role="shoulder_pitch"),
            Joint(n("shoulder_roll"), n("shoulder_link"), n("uarm"), X, Z,
                  (t("shoulder_roll") / 2, s * (env("shoulder_roll")[0] / 2 + WALL), -(env("shoulder_pitch")[1] / 2 + env("shoulder_roll")[1] / 2 + 2 * WALL + 2.5)), "z",
                  lower=(0 if s > 0 else -150), upper=(150 if s > 0 else 0), role="shoulder_roll"),
            Joint(n("elbow_pitch"), n("uarm"), n("farm"), s * Y, Z, (14, s * t("elbow_pitch") / 2, -P["UARM"]), "zx", lower=-140, upper=0, role="elbow"),
        ]
    J.append(Joint("neck_yaw", "base", "head", Z, Y, (0, 0, 0), "", floor=0, lower=-80, upper=80, role="neck_yaw"))
    for j in J:
        j.act = acts.get(j.name, DEFAULT_ACT)
    return J


def build(P=None, acts=None, verbose=True):
    P = {**DEFAULT_PARAMS, **(P or {})}
    J = build_spec(P, acts)
    TH, TW, TD, SH = P["TORSO_H"], P["TORSO_W"], P["TORSO_D"], P["SHELL"]
    # fill torso-relative joint offsets (torso frame = base/pelvis frame + torso bottom on the pelvis slab; the torso's own frame is used for the
    # shoulder / neck pockets, so these d's are in the TORSO part frame)
    for j in J:
        if j.name.endswith("shoulder_pitch"):
            j.d = np.array([0, j.d[1], P["SH_Z"]], float)
        if j.name == "neck_yaw":
            j.d = np.array([0, 0, TH + ENVELOPE[j.act][2]], float)
    byparent = {}
    for j in J:
        byparent.setdefault(j.parent, []).append(j)

    # ------------------------------------------------------------------ part geometry (own frames)
    shapes, plate_a = {}, {}
    for j in J:
        plate_a[j.child] = j.a

    def cradle(j):
        fx, fy, t = ENVELOPE[j.act]
        loc = frame_loc(j.d, j.a, j.l)
        add = loc * box((0, 0, (-t - j.floor) / 2), (fx + 2 * WALL, fy + 2 * WALL, t + j.floor))
        cut = loc * box((0, 0, (-t + 40) / 2), (fx, fy, t + 40))
        return add, cut

    def body_centre(j):
        return j.d - j.a * ENVELOPE[j.act][2] / 2

    def link_shape(name, extras_add=(), extras_cut=(), plate_sz=40.0):
        adds, cuts = list(extras_add), list(extras_cut)
        a = plate_a.get(name)
        p0 = np.zeros(3)
        if a is not None:
            dims = [plate_sz] * 3
            dims[int(np.argmax(np.abs(a)))] = TP
            adds.append(box(a * TP / 2, dims))
            cuts.append(frame_loc((0, 0, 0), a, X if abs(a[0]) < .9 else Y) * Pos(0, 0, TP / 2 - .02) * Cylinder(HOLE_R, TP))
            p0 = a * 7.0
        for j in byparent.get(name, []):
            add, cut = cradle(j)
            adds.append(add)
            cuts.append(cut)
            if j.via:
                adds += path_beams(p0, body_centre(j), j.via)
        s = adds[0]
        s = s.fuse(*adds[1:]) if len(adds) > 1 else s
        for c in cuts:
            s = s - c
        s.label = name
        return s

    inner = lambda W, D, H, z0: box((0, 0, z0 + H / 2), (D - 2 * SH, W - 2 * SH, H - 2 * SH))
    # base = pelvis (ground) + torso, battery, controller as separate rigid parts of the same kinematic link
    pel_w, pel_d, pel_h = P["PEL_W"], P["PEL_D"], P["PEL_H"]
    pel_outer = box((0, 0, 6), (pel_d, pel_w, pel_h))
    pel = pel_outer - box((0, 0, 6), (pel_d - 2 * SH, pel_w - 2 * SH, pel_h - 2 * SH))
    for j in byparent["base"]:
        if j.name.endswith("hip_yaw"):
            add, cut = cradle(j)
            pel = pel.fuse(add)
    for j in byparent["base"]:
        if j.name.endswith("hip_yaw"):
            pel = pel - cradle(j)[1]
    pel.label = "pelvis"
    shapes["pelvis"] = pel

    torso = box((0, 0, TH / 2), (TD, TW, TH)) - box((0, 0, TH / 2), (TD - 2 * SH, TW - 2 * SH, TH - 2 * SH))
    torso = torso - box((-TD / 2, 0, TH / 2 + 5), (2 * SH + 2, 80, TH - 30))              # rear service window (battery / controller access)
    for j in byparent["base"]:
        if not j.name.endswith("hip_yaw"):
            torso = torso.fuse(cradle(j)[0])
    for j in byparent["base"]:
        if not j.name.endswith("hip_yaw"):
            torso = torso - cradle(j)[1]
    torso.label = "torso"
    shapes["torso"] = torso

    # per-link extras
    SOLE = (P["SOLE_L"], P["SOLE_W"], P["SOLE_T"])
    for j in J:
        nm = j.child
        ea, ec = [], []
        if nm.endswith("foot"):
            _ra = ENVELOPE[next(q.act for q in J if q.child == nm)]
            sole_below = max(P["SOLE_BELOW"], _ra[1] / 2 + WALL + 4.0)       # sole must clear the ankle-roll cradle
            sole_c = (P["SOLE_DX"] - _ra[2] / 2, 0, -sole_below - SOLE[2] / 2)
            ea.append(box(sole_c, SOLE))
            ea.append(beam((7, 0, 0), (7, 0, sole_c[2]), w=BW))
        if nm.endswith("farm"):
            s_ = np.sign(j.a[1])
            ea.append(beam((0, s_ * 7, -7), (0, s_ * 7, -P["FARM"])))
            ea.append(box((0, s_ * 7, -P["FARM"] - 28), (34, 24, 56)))        # hand block
        if nm == "head":
            hh = P["HEAD_H"]
            ea.append(box((0, 0, TP + hh / 2), (80, 90, hh)))
            ec.append(box((0, 0, TP + hh / 2), (80 - 2 * SH, 90 - 2 * SH, hh - 2 * SH)))
        shapes[nm] = link_shape(nm, ea, ec, plate_sz=(44 if nm == "head" else 40))
        if nm == "head":      # the cavity cut above also removed nothing of the plate; keep it closed otherwise
            pass

    # battery / controller / head electronics (mass items with density set from their rated mass)
    ITEMS = {"battery": ((24, 34, 105), 190.0, "3S 2200 mAh LiPo (typical, UNVERIFIED mass)"),
             "controller": ((20, 60, 85), 120.0, "OpenCR + SBC lumped (assumed)"),
             "head_electronics": ((40, 60, 20), 70.0, "camera + board lumped (assumed)")}
    for k, (dims, m, _) in ITEMS.items():
        s = box((0, 0, 0), dims)
        s.label = k
        shapes[k] = s
    # actuator parts
    actuator_of = {}
    for j in J:
        s = actuator_part(j.act, j.a, j.l)
        s.label = f"act_{j.name}"
        shapes[s.label] = s
        actuator_of[j.name] = s.label

    # ------------------------------------------------------------------ mate assembly
    asm = A.Assembly("humanoid_unified")
    # parts get their own free frames; labels
    link_of = {}
    for k, s in shapes.items():
        asm.add(k, s)
    asm.ground("pelvis")
    parent_part = lambda j: "pelvis" if (j.parent == "base" and j.name.endswith("hip_yaw")) else ("torso" if j.parent == "base" else j.parent)
    for j in J:
        pp, al = parent_part(j), actuator_of[j.name]
        fx, fy, t = ENVELOPE[j.act]
        ex = unit(np.cross(j.l, j.a))
        ey = j.l
        c_back = j.d - j.a * t           # a point on the parent's floor plane (parent frame)
        # back face <-> floor
        asm.coincident(asm.plane(al, tuple(-j.a), near=(0, 0, 0) + (-j.a * t)), asm.plane(pp, tuple(j.a), near=tuple(c_back)))
        # +ex face <-> wall with outward normal -ex ; +ey face <-> wall with outward normal -ey (walls at the pocket edges)
        asm.coincident(asm.plane(al, tuple(ex), near=tuple(ex * fx / 2 - j.a * t / 2)), asm.plane(pp, tuple(-ex), near=tuple(j.d - j.a * t / 2 + ex * fx / 2)))
        asm.coincident(asm.plane(al, tuple(ey), near=tuple(ey * fy / 2 - j.a * t / 2)), asm.plane(pp, tuple(-ey), near=tuple(j.d - j.a * t / 2 + ey * fy / 2)))
        # child hole <-> horn, child plate <-> actuator front
        asm.concentric(asm.cyl(j.child, r=HOLE_R, hole=True, near=(0, 0, 0)), asm.cyl(al, r=HORN_R))
        asm.coincident(asm.plane(j.child, tuple(-j.a), near=(0, 0, 0)), asm.plane(al, tuple(j.a), near=(0, 0, 0)))
    # torso on pelvis: bottom face on slab top; front and left faces flush (offsets from the two parts' own dimensions)
    asm.coincident(asm.plane("torso", (0, 0, -1), near=(0, 0, 0)), asm.plane("pelvis", (0, 0, 1), near=(0, 0, 6 + pel_h / 2)))
    asm.flush(asm.plane("torso", (1, 0, 0), near=(TD / 2, 0, TH / 2)), asm.plane("pelvis", (1, 0, 0), near=(pel_d / 2, 0, 6)), offset=TD / 2 - pel_d / 2)
    asm.flush(asm.plane("torso", (0, 1, 0), near=(0, TW / 2, TH / 2)), asm.plane("pelvis", (0, 1, 0), near=(0, pel_w / 2, 6)), offset=TW / 2 - pel_w / 2)
    # battery (front-left corner) and controller (front-right corner) wedged on the torso cavity floor against its front wall
    ci = TD / 2 - SH
    for k, sy in (("battery", 1), ("controller", -1)):
        asm.coincident(asm.plane(k, (0, 0, -1), near=(0, 0, 0)), asm.plane("torso", (0, 0, 1), near=(0, 0, SH)))
        asm.coincident(asm.plane(k, (1, 0, 0), near=(0, 0, 0)), asm.plane("torso", (-1, 0, 0), near=(ci, 0, TH / 2)))
        asm.coincident(asm.plane(k, (0, sy, 0), near=(0, 0, 0)), asm.plane("torso", (0, -sy, 0), near=(0, sy * (TW / 2 - SH), TH / 2)))
    hh = P["HEAD_H"]
    asm.coincident(asm.plane("head_electronics", (0, 0, -1), near=(0, 0, 0)), asm.plane("head", (0, 0, 1), near=(0, 0, TP + SH)))
    asm.coincident(asm.plane("head_electronics", (1, 0, 0), near=(0, 0, 0)), asm.plane("head", (-1, 0, 0), near=(40 - SH, 0, TP + hh / 2)))
    asm.coincident(asm.plane("head_electronics", (0, 1, 0), near=(0, 0, 0)), asm.plane("head", (0, -1, 0), near=(0, 45 - SH, TP + hh / 2)))

    _rf = ENVELOPE[next(q.act for q in J if q.child == "left_foot")]
    meta = dict(sole=dict(centre=(P["SOLE_DX"] - _rf[2] / 2, 0.0, -max(P["SOLE_BELOW"], _rf[1] / 2 + WALL + 4.0) - P["SOLE_T"] / 2), size=(P["SOLE_L"], P["SOLE_W"], P["SOLE_T"])), P=P, joints=J, items={k: dict(dims=v[0], mass_g=v[1], note=v[2]) for k, v in ITEMS.items()}, actuator_of=actuator_of,
                parent_part=parent_part)
    return asm, meta


def link_of_part(J):
    """kinematic link each part moves with: link bodies -> themselves; an actuator moves with its PARENT link."""
    m = {"pelvis": "base", "torso": "base", "battery": "base", "controller": "base", "head_electronics": "head"}
    for j in J:
        m[j.child] = j.child
        m[f"act_{j.name}"] = j.parent
    return m


if __name__ == "__main__":
    import time
    t0 = time.time()
    asm, meta = build()
    print("parts", len(asm.items), "mates", len(asm.mates), "build", round(time.time() - t0, 1), "s")
    rep = asm.solve()
    print(rep.render()[:3000], "solve", round(time.time() - t0, 1))
