"""MuJoCo model of the mate-assembled humanoid + torque-limited servo model + IK / COM / ZMP helpers."""
from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path

import mujoco
import numpy as np

import model as M
import props as PR

G = 9.80665
KP_LEG, KD_LEG, KP_UPPER, KD_UPPER = 150.0, 5.0, 30.0, 1.0   # simulated servo position-loop gains (N.m/rad, N.m.s/rad): chosen for the sim, not vendor values
SERVO_ROTOR_J = {"servo": 1.0e-7, "bldc": 4.0e-5}   # ASSUMED rotor inertia kg m2 (not published by the vendors): armature = J * N^2


def f(v, n=9):
    return " ".join(f"{float(x):.{n}g}" for x in v)


class Humanoid:
    def __init__(self, U, workdir, friction=0.8, ideal=False, kp=None, kd=None, torque_scale=1.0, armature=None, damping=0.02, frictionloss=0.03,
                 mass_scale=1.0, timestep=0.001, link_mass_scale=None, com_shift_mm=None):
        self.U, self.J = U, U["robot"]["joints"]
        self.work = Path(workdir)
        self.work.mkdir(parents=True, exist_ok=True)
        self.ideal, self.ts = ideal, timestep
        self.names = [j["name"] for j in self.J]
        self.lim_t = np.array([ (1e6 if ideal else j["torque_max_nm"] * torque_scale) for j in self.J])
        self.stall = np.array([PR.ACT_DB[j["motor"]]["stall_torque_nm"] for j in self.J])
        self.w_nl = np.array([PR.ACT_DB[j["motor"]]["no_load_rpm"] * 2 * np.pi / 60 for j in self.J])
        arm = {}
        for j in self.J:
            a = PR.ACT_DB[j["motor"]]
            kind = "bldc" if a["id"].startswith("AK") else "servo"
            N = a.get("gear_ratio") or 300.0
            arm[j["name"]] = SERVO_ROTOR_J[kind] * N * N
        self.armature = armature or arm
        leg = lambda n: any(k in n for k in ("hip", "knee", "ankle"))
        self.kp = kp or {n: (KP_LEG if leg(n) else KP_UPPER) for n in self.names}
        self.kd = kd or {n: (KD_LEG if leg(n) else KD_UPPER) for n in self.names}
        self.sole_bottom_z = U["meta"]["sole"]["centre"][2] - U["meta"]["sole"]["size"][2] / 2   # in foot frame (mm)
        self.link_mass_scale, self.com_shift = link_mass_scale or {}, com_shift_mm or {}
        self.xml = self._mjcf(friction, damping, frictionloss, mass_scale)
        self.m = mujoco.MjModel.from_xml_string(self.xml)
        self.m.opt.timestep = timestep
        self.d = mujoco.MjData(self.m)
        self.jadr = [self.m.jnt_qposadr[mujoco.mj_name2id(self.m, mujoco.mjtObj.mjOBJ_JOINT, n)] for n in self.names]
        self.vadr = [self.m.jnt_dofadr[mujoco.mj_name2id(self.m, mujoco.mjtObj.mjOBJ_JOINT, n)] for n in self.names]
        self.lo = np.radians([j["lower"] for j in self.J])
        self.hi = np.radians([j["upper"] for j in self.J])
        self.leg = {s: [i for i, n in enumerate(self.names) if n.startswith(s) and any(k in n for k in ("hip", "knee", "ankle"))] for s in ("left", "right")}
        self.total_mass = sum(self.m.body_mass)

    # ------------------------------------------------------------------ MJCF
    def _mesh_dir(self):
        d = self.work / "meshes"
        d.mkdir(exist_ok=True)
        from build123d import Compound, Pos, export_stl
        U = self.U
        for ln, L in U["links"].items():
            ps = [U["shapes"][p] for p in L["parts"]]
            comp = Compound(children=ps)
            o = L["origin"]
            comp = Pos(-o[0], -o[1], -o[2]) * comp
            export_stl(comp, str(d / f"{ln}.stl"), tolerance=0.3, angular_tolerance=0.5)
        return d

    def _mjcf(self, friction, damping, frictionloss, mass_scale):
        U = self.U
        md = self._mesh_dir()
        root = ET.Element("mujoco", model="oresme_humanoid_unified")
        ET.SubElement(root, "compiler", angle="radian", meshdir=str(md), balanceinertia="true", inertiafromgeom="false")
        ET.SubElement(root, "option", timestep=str(self.ts), gravity=f"0 0 {-G}", integrator="implicitfast", cone="elliptic", impratio="10")
        ET.SubElement(root, "size", memory="64M")
        asset = ET.SubElement(root, "asset")
        ET.SubElement(asset, "texture", type="skybox", builtin="gradient", rgb1="0.75 0.85 0.95", rgb2="0.2 0.25 0.35", width="256", height="256")
        ET.SubElement(asset, "texture", name="grid", type="2d", builtin="checker", rgb1="0.78 0.78 0.78", rgb2="0.68 0.68 0.68", width="256", height="256")
        ET.SubElement(asset, "material", name="floor", texture="grid", texrepeat="12 12", reflectance="0.0")
        ET.SubElement(asset, "material", name="body", rgba="0.85 0.86 0.9 1")
        ET.SubElement(asset, "material", name="skin", rgba="0.25 0.5 0.8 1")
        for ln in U["links"]:
            ET.SubElement(asset, "mesh", name=ln, file=f"{ln}.stl", scale="0.001 0.001 0.001")
        wb = ET.SubElement(root, "worldbody")
        ET.SubElement(wb, "light", pos="0 0 3", dir="0 0 -1", diffuse="0.9 0.9 0.9")
        ET.SubElement(wb, "light", pos="1.5 -1.5 2", dir="-0.5 0.5 -1", diffuse="0.4 0.4 0.4")
        ET.SubElement(wb, "geom", name="floor", type="plane", size="0 0 0.05", material="floor", friction=f"{friction} 0.005 0.0001", condim="3")
        # base height so the soles sit on the floor in the zero pose (foot frame z + sole bottom)
        fo = U["origin"]["left_foot"][2]
        self.z0 = (-(fo + self.sole_bottom_z)) / 1000.0
        sole = U["meta"]["sole"]
        J = {j["child"]: j for j in self.J}
        kids = {}
        for j in self.J:
            kids.setdefault(j["parent"], []).append(j)
        act = ET.SubElement(root, "actuator")

        def add(parent_el, ln):
            L = U["links"][ln]
            j = J.get(ln)
            if j is None:
                b = ET.SubElement(parent_el, "body", name=ln, pos=f"0 0 {self.z0}")
                ET.SubElement(b, "freejoint", name="root")
            else:
                b = ET.SubElement(parent_el, "body", name=ln, pos=f(np.array(j["origin_xyz_mm"]) / 1000))
                a = self.armature[j["name"]]
                ET.SubElement(b, "joint", name=j["name"], type="hinge", axis=f(j["axis"]), damping=str(damping), armature=f"{a:.6g}",
                              frictionloss=str(frictionloss), range=f"{np.radians(j['lower']):.6g} {np.radians(j['upper']):.6g}", limited="true")
                ET.SubElement(act, "motor", name=j["name"], joint=j["name"], ctrllimited="true", ctrlrange=f"{-self.lim_t[self.names.index(j['name'])]:.6g} {self.lim_t[self.names.index(j['name'])]:.6g}")
            ms = mass_scale * self.link_mass_scale.get(ln, 1.0)
            I = L["I"] * ms
            cpos = np.asarray(L["com"], float) + np.asarray(self.com_shift.get(ln, (0, 0, 0)), float) / 1000.0
            ET.SubElement(b, "inertial", pos=f(cpos), mass=f"{L['mass'] * ms:.9g}", fullinertia=f((I[0, 0], I[1, 1], I[2, 2], I[0, 1], I[0, 2], I[1, 2])))
            ET.SubElement(b, "geom", type="mesh", mesh=ln, material="body" if "foot" not in ln else "skin", contype="0", conaffinity="0", group="1")
            if ln.endswith("foot"):
                c = np.array(sole["centre"]) / 1000
                ET.SubElement(b, "geom", name=f"{ln}_sole", type="box", pos=f(c), size=f(np.array(sole["size"]) / 2000), contype="1", conaffinity="1",
                              friction=f"{friction} 0.005 0.0001", condim="3", group="3", rgba="0 0 0 0.2", solref="0.004 1", solimp="0.95 0.99 0.001")
                ET.SubElement(b, "site", name=f"{ln}_site", pos=f((c[0], c[1], c[2] - sole["size"][2] / 2000)), size="0.003")
            for c in kids.get(ln, []):
                add(b, c["child"])

        add(wb, "base")
        return ET.tostring(root, encoding="unicode")

    # ------------------------------------------------------------------ state helpers
    def reset(self, q=None, z=None):
        mujoco.mj_resetData(self.m, self.d)
        self.d.qpos[0:3] = [0, 0, self.z0 if z is None else z]
        self.d.qpos[3:7] = [1, 0, 0, 0]
        if q is not None:
            for a, v in zip(self.jadr, q):
                self.d.qpos[a] = v
        mujoco.mj_forward(self.m, self.d)

    def q(self):
        return np.array([self.d.qpos[a] for a in self.jadr])

    def qd(self):
        return np.array([self.d.qvel[a] for a in self.vadr])

    def com(self):
        return self.d.subtree_com[1].copy()

    def servo_torque(self, q_ref, qd_ref=None):
        q, qd = self.q(), self.qd()
        qd_ref = np.zeros_like(q) if qd_ref is None else qd_ref
        kp = np.array([self.kp[n] for n in self.names])
        kd = np.array([self.kd[n] for n in self.names])
        tau_cmd = kp * (q_ref - q) + kd * (qd_ref - qd)
        # speed-torque line of the selected actuator: torque falls linearly to zero at no-load speed (motoring quadrant only)
        avail = self.stall * np.clip(1.0 - np.maximum(0.0, np.sign(tau_cmd) * qd) / self.w_nl, 0.0, 1.0) * (1.0 if not self.ideal else 1e6)
        avail = np.minimum(avail, self.lim_t)
        tau = np.clip(tau_cmd, -avail, avail)
        return tau, tau_cmd, avail

    def step(self, q_ref, qd_ref=None, ext=None):
        tau, tau_cmd, avail = self.servo_torque(q_ref, qd_ref)
        self.d.ctrl[:] = tau
        if ext is not None:
            self.d.xfrc_applied[1, :len(ext)] = ext
        mujoco.mj_step(self.m, self.d)
        return tau, tau_cmd, avail

    # ------------------------------------------------------------------ contact analysis
    def foot_contacts(self):
        """Per foot: net vertical force and centre of pressure (world xy) from MuJoCo contacts with the floor."""
        out = {}
        fl = mujoco.mj_name2id(self.m, mujoco.mjtObj.mjOBJ_GEOM, "floor")
        buf = np.zeros(6)
        for s in ("left", "right"):
            gid = mujoco.mj_name2id(self.m, mujoco.mjtObj.mjOBJ_GEOM, f"{s}_foot_sole")
            Fz, Mx, My, Fx, Fy = 0.0, 0.0, 0.0, 0.0, 0.0
            n = 0
            for i in range(self.d.ncon):
                c = self.d.contact[i]
                if {c.geom1, c.geom2} != {fl, gid}:
                    continue
                mujoco.mj_contactForce(self.m, self.d, i, buf)
                frame = c.frame.reshape(3, 3)
                Fw = frame.T @ buf[:3]                     # contact frame -> world (normal = row 0 of frame)
                if c.geom1 != fl:                          # force acts on geom2 by convention; sign so that the floor pushes the foot up
                    pass
                Fw = Fw if Fw[2] > 0 else -Fw
                p = c.pos
                Fz += Fw[2]; Fx += Fw[0]; Fy += Fw[1]
                Mx += p[1] * Fw[2]; My += p[0] * Fw[2]
                n += 1
            out[s] = dict(Fz=Fz, Fx=Fx, Fy=Fy, cop=(My / Fz, Mx / Fz) if Fz > 1e-6 else None, n=n)
        return out

    def zmp(self):
        c = self.foot_contacts()
        Fz = c["left"]["Fz"] + c["right"]["Fz"]
        if Fz < 1e-6:
            return None, c
        x = sum(c[s]["cop"][0] * c[s]["Fz"] for s in c if c[s]["cop"] is not None) / Fz
        y = sum(c[s]["cop"][1] * c[s]["Fz"] for s in c if c[s]["cop"] is not None) / Fz
        return np.array([x, y]), c

    def sole_corners(self, side):
        """World xy of the 4 sole corners of one foot at the current state."""
        sole = self.U["meta"]["sole"]
        bid = mujoco.mj_name2id(self.m, mujoco.mjtObj.mjOBJ_BODY, f"{side}_foot")
        R = self.d.xmat[bid].reshape(3, 3)
        p = self.d.xpos[bid]
        c = np.array(sole["centre"]) / 1000
        hx, hy = sole["size"][0] / 2000, sole["size"][1] / 2000
        pts = []
        for sx in (-1, 1):
            for sy in (-1, 1):
                pts.append((p + R @ (c + np.array([sx * hx, sy * hy, -sole["size"][2] / 2000])))[:2])
        return np.array(pts)

    # ------------------------------------------------------------------ IK (damped least squares, sole centre site + flat orientation)
    def ik_leg(self, side, target_pos, q0, base_pos=None, iters=60, tol=1e-6, yaw=0.0):
        """Joint angles of one leg that put the sole site at world target_pos with flat orientation, base fixed at base_pos (upright)."""
        m, d = self.m, mujoco.MjData(self.m)
        d.qpos[:] = self.d.qpos
        if base_pos is not None:
            d.qpos[0:3] = base_pos
            d.qpos[3:7] = [1, 0, 0, 0]
        idx = self.leg[side]
        sid = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_SITE, f"{side}_foot_site")
        bid = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, f"{side}_foot")
        for k, i in enumerate(idx):
            d.qpos[self.jadr[i]] = q0[k]
        jp, jr = np.zeros((3, m.nv)), np.zeros((3, m.nv))
        cols = [self.vadr[i] for i in idx]
        for _ in range(iters):
            mujoco.mj_kinematics(m, d)
            mujoco.mj_comPos(m, d)
            pe = target_pos - d.site_xpos[sid]
            R = d.xmat[bid].reshape(3, 3)
            Rd = np.array([[np.cos(yaw), -np.sin(yaw), 0], [np.sin(yaw), np.cos(yaw), 0], [0, 0, 1]])
            Re = Rd @ R.T
            re = 0.5 * np.array([Re[2, 1] - Re[1, 2], Re[0, 2] - Re[2, 0], Re[1, 0] - Re[0, 1]])
            e = np.concatenate([pe, re])
            if np.linalg.norm(e) < tol:
                break
            mujoco.mj_jacSite(m, d, jp, jr, sid)
            Jm = np.vstack([jp[:, cols], jr[:, cols]])
            dq = Jm.T @ np.linalg.solve(Jm @ Jm.T + 1e-6 * np.eye(6), e)
            for k, i in enumerate(idx):
                v = d.qpos[self.jadr[i]] + np.clip(dq[k], -0.2, 0.2)
                d.qpos[self.jadr[i]] = np.clip(v, self.lo[i], self.hi[i])
        q = np.array([d.qpos[self.jadr[i]] for i in idx])
        mujoco.mj_kinematics(m, d)
        err = np.linalg.norm(target_pos - d.site_xpos[sid])
        return q, err

    def kin_com(self, qfull, base_pos):
        d = mujoco.MjData(self.m)
        d.qpos[0:3] = base_pos
        d.qpos[3:7] = [1, 0, 0, 0]
        for a, v in zip(self.jadr, qfull):
            d.qpos[a] = v
        mujoco.mj_kinematics(self.m, d)
        mujoco.mj_comPos(self.m, d)
        return d.subtree_com[1].copy()

    def write(self, path):
        Path(path).write_text(self.xml)


# ------------------------------------------------------------------ polygon helpers (closed-form checks live in tools/balance.py)
def hull(points):
    pts = sorted(map(tuple, points))
    cross = lambda o, a, b: (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lo, up = [], []
    for p in pts:
        while len(lo) >= 2 and cross(lo[-2], lo[-1], p) <= 0:
            lo.pop()
        lo.append(p)
    for p in reversed(pts):
        while len(up) >= 2 and cross(up[-2], up[-1], p) <= 0:
            up.pop()
        up.append(p)
    return np.array(lo[:-1] + up[:-1])
