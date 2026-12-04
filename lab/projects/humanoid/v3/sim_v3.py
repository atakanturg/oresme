#!/usr/bin/env python3
"""MuJoCo stand + weight shift + single-support hold for v3. Masses/COM from export/parts.json (box-approx inertia), actuators torque-limited to the DB stall torque.
    .venv/bin/python lab/projects/humanoid/v3/sim_v3.py   -> sim_results.json"""
import json, sys
from pathlib import Path
import numpy as np
import mujoco
HERE = Path(__file__).resolve().parent
ACT = {a["id"]: a for a in json.loads((HERE.parent / "organic/actuators.json").read_text())["actuators"]}
pj = json.loads((HERE / "export/parts.json").read_text())
J = json.loads((HERE / "export/joints.json").read_text())
G = 9.81
SOLE = dict(cx=42.5, z=4.0, L=175.0, W=63.0, T=8.0)

def link_props(link):
    ps = [p for p in pj if p["link"] == link and p["mass_g"] > 0]
    m = sum(p["mass_g"] for p in ps) / 1000
    if m == 0:
        return 1e-6, np.zeros(3), np.eye(3) * 1e-9
    com = sum(np.array(p["com"]) * p["mass_g"] for p in ps) / (m * 1000) / 1000
    I = np.zeros((3, 3))
    for p in ps:
        mi = p["mass_g"] / 1000
        b = p["bbox"]; d = np.array([b[1] - b[0], b[3] - b[2], b[5] - b[4]]) / 1000
        Ic = mi / 12 * np.diag([d[1] ** 2 + d[2] ** 2, d[0] ** 2 + d[2] ** 2, d[0] ** 2 + d[1] ** 2])
        r = np.array(p["com"]) / 1000 - com
        I += Ic + mi * (r @ r * np.eye(3) - np.outer(r, r))
    return m, com, I

def axis_of(j):
    a = np.array(j["axis"], float)
    if j.get("mirrored"):
        a = np.array([-a[0], a[1], -a[2]])
    return a

def build_xml(contacts=True):
    links = {"pelvis": dict(origin=np.zeros(3), joint=None)}
    jd = {j["child"]: j for j in J}
    kids = {"pelvis": [dict(child="torso", name=None, origin=(0, 0, 761.0), fixed=True)]}
    for j in J:
        kids.setdefault(j["parent"], []).append(j)
    out = []
    def body(link, parent_origin, ind):
        origin = np.zeros(3) if link == "pelvis" else np.array(jd[link]["origin"] if link in jd else (0, 0, 761.0), float) / 1000
        m, com, I = link_props(link)
        pos = origin - parent_origin
        s = "  " * ind
        out.append(f'{s}<body name="{link}" pos="{pos[0]:.6f} {pos[1]:.6f} {pos[2]:.6f}">')
        if link == "pelvis":
            out.append(f'{s}  <freejoint name="root"/>')
        elif link in jd:
            j = jd[link]; a = axis_of(j)
            out.append(f'{s}  <joint name="{j["name"]}" type="hinge" axis="{a[0]:.6f} {a[1]:.6f} {a[2]:.6f}" range="{j["lo"]} {j["hi"]}" damping="0.3" armature="0.01" frictionloss="0.05"/>')
        c = com - origin
        out.append(f'{s}  <inertial pos="{c[0]:.6f} {c[1]:.6f} {c[2]:.6f}" mass="{m:.6f}" fullinertia="{I[0,0]:.3e} {I[1,1]:.3e} {I[2,2]:.3e} {I[0,1]:.3e} {I[0,2]:.3e} {I[1,2]:.3e}"/>')
        if link.endswith("foot"):
            y = 1 if link.startswith("left") else -1
            r = np.array([SOLE["cx"], 0, SOLE["z"] - 30.0]) / 1000
            out.append(f'{s}  <geom name="{link}_sole" type="box" size="{SOLE["L"]/2000} {SOLE["W"]/2000} {SOLE["T"]/2000}" pos="{r[0]} {r[1]} {r[2]}" friction="0.9 0.005 0.0001" condim="3" mass="0"/>')
        for j in kids.get(link, []):
            body(j["child"], origin, ind + 1)
        out.append(f"{s}</body>")
    body("pelvis", np.zeros(3), 1)
    act = []
    for j in J:
        mo = ACT[j["motor"]]
        leg = any(k in j["name"] for k in ("hip", "knee", "ankle"))
        kp, kv = (400.0, 12.0) if leg else (60.0, 2.0)
        act.append(f'<position name="{j["name"]}" joint="{j["name"]}" kp="{kp}" kv="{kv}" forcerange="{-mo["stall_torque_nm"]} {mo["stall_torque_nm"]}"/>')
    return f"""<mujoco model="v3"><option timestep="0.001" gravity="0 0 -9.81"/>
<default><geom contype="1" conaffinity="1"/></default>
<worldbody><geom name="floor" type="plane" size="5 5 0.1" friction="0.9 0.005 0.0001"/>
{chr(10).join(out)}
</worldbody><actuator>{chr(10).join(act)}</actuator></mujoco>"""

class Sim:
    def __init__(self):
        self.m = mujoco.MjModel.from_xml_string(build_xml())
        self.d = mujoco.MjData(self.m)
        self.names = [j["name"] for j in J]
        self.jid = {n: self.m.joint(n).qposadr[0] for n in self.names}
        self.aid = {n: i for i, n in enumerate(self.names)}
        self.rated = {j["name"]: ACT[j["motor"]]["rated_torque_nm"] for j in J}
        self.stall = {j["name"]: ACT[j["motor"]]["stall_torque_nm"] for j in J}
        self.mass = float(sum(self.m.body_mass))
        self.tgt = {n: 0.0 for n in self.names}
        self.max_tau = {n: 0.0 for n in self.names}
    def set_pose(self, q):
        for n, v in q.items():
            self.d.qpos[self.jid[n]] = np.radians(v); self.tgt[n] = np.radians(v)
    def lift_to_ground(self):
        mujoco.mj_forward(self.m, self.d)
        zs = []
        for g in ("left_foot_sole", "right_foot_sole"):
            gi = self.m.geom(g).id
            R = self.d.geom_xmat[gi].reshape(3, 3); half = self.m.geom_size[gi]
            ext = np.abs(R) @ half
            zs.append(self.d.geom_xpos[gi][2] - ext[2])
        self.d.qpos[2] -= min(zs) - 0.0005
        mujoco.mj_forward(self.m, self.d)
    def com(self):
        mujoco.mj_forward(self.m, self.d)
        return self.d.subtree_com[1].copy()
    def run(self, T, ramp_to=None, rec=False):
        n = int(T / self.m.opt.timestep)
        start = dict(self.tgt)
        log = []
        for i in range(n):
            if ramp_to is not None:
                f = min(1.0, (i + 1) / n); f = f * f * (3 - 2 * f)
                for k, v in ramp_to.items():
                    self.tgt[k] = start[k] + (np.radians(v) - start[k]) * f
            for k, v in self.tgt.items():
                self.d.ctrl[self.aid[k]] = v
            mujoco.mj_step(self.m, self.d)
            if i > n // 2:
                for k in self.names:
                    self.max_tau[k] = max(self.max_tau[k], abs(self.d.actuator_force[self.aid[k]]))
        return self.state()
    def state(self):
        c = self.com()
        fz = {}
        for s in ("left_foot", "right_foot"):
            f = 0.0
            for i in range(self.d.ncon):
                con = self.d.contact[i]
                if self.m.geom(con.geom1).name == s + "_sole" or self.m.geom(con.geom2).name == s + "_sole":
                    fr = np.zeros(6); mujoco.mj_contactForce(self.m, self.d, i, fr); f += fr[0]
            fz[s] = round(f, 2)
        R = self.d.xmat[self.m.body("torso").id].reshape(3, 3)
        tilt = float(np.degrees(np.arccos(np.clip(R[2, 2], -1, 1))))
        return dict(com=[round(float(x), 4) for x in c], pelvis_z=round(float(self.d.qpos[2]), 4), torso_tilt_deg=round(tilt, 2), foot_normal_N=fz)

def run():
    S = Sim()
    k = 20.0
    stand = {"left_hip_pitch": -k / 2, "right_hip_pitch": -k / 2, "left_knee": k, "right_knee": k, "left_ankle_pitch": -k / 2, "right_ankle_pitch": -k / 2,
             "left_elbow": 10.0, "right_elbow": 10.0}
    S.set_pose(stand); S.lift_to_ground()
    res = dict(total_mass_kg=round(S.mass, 3), stand_pose_deg=stand)
    st0 = S.run(2.5); res["stand"] = st0; res["stand_max_tau"] = {n: round(S.max_tau[n], 2) for n in S.names}
    z0 = st0["pelvis_z"]
    # shift: both legs lean the same physical way, ankles compensate, pelvis moves toward -y (right foot)
    def shift(a):
        return {"left_hip_roll": a, "right_hip_roll": -a, "left_ankle_roll": -a, "right_ankle_roll": a}
    S.max_tau = {n: 0.0 for n in S.names}
    # kinematic search: shift angle a (deg) that puts the COM y over the right-foot sole centre
    q_save = S.d.qpos.copy()
    best = None
    for a in np.arange(0, 16, 0.5):
        S.d.qpos[:] = q_save
        for n, v in shift(a).items():
            S.d.qpos[S.jid[n]] = S.d.qpos[S.jid[n]] + np.radians(v)
        mujoco.mj_forward(S.m, S.d)
        yR = S.d.geom_xpos[S.m.geom("right_foot_sole").id][1]
        e = abs(S.com()[1] - yR)
        if best is None or e < best[1]:
            best = (float(a), e)
    S.d.qpos[:] = q_save; mujoco.mj_forward(S.m, S.d)
    a = best[0]
    S.max_tau = {n: 0.0 for n in S.names}
    st1 = S.run(5.0, ramp_to=shift(a)); st1 = S.run(1.5)
    res["weight_shift"] = dict(angle_deg=a, **st1)
    res["weight_shift_max_tau"] = {n: round(S.max_tau[n], 2) for n in S.names}
    S.max_tau = {n: 0.0 for n in S.names}
    lift = {**shift(a), "left_hip_pitch": stand["left_hip_pitch"] - 25, "left_knee": k + 50, "left_ankle_pitch": stand["left_ankle_pitch"] - 25}
    st2 = S.run(3.0, ramp_to=lift); st2 = S.run(2.5)
    res["single_support"] = st2
    res["single_support_max_tau"] = {n: round(S.max_tau[n], 2) for n in S.names}
    res["verdict"] = dict(stands=bool(st0["pelvis_z"] > -0.03 and st0["torso_tilt_deg"] < 8), weight_shift_ok=bool(st1["torso_tilt_deg"] < 10 and st1["pelvis_z"] > z0 - 0.03),
                          single_support_ok=bool(st2["torso_tilt_deg"] < 12 and st2["pelvis_z"] > z0 - 0.05 and st2["foot_normal_N"]["left_foot"] < 1.0))
    res["margins"] = {}
    for ph, key in (("stand", "stand_max_tau"), ("shift", "weight_shift_max_tau"), ("single_support", "single_support_max_tau")):
        for n, v in res[key].items():
            if n.startswith("left_") or not n.startswith("right_") or True:
                res["margins"].setdefault(n, {})[ph] = dict(tau=v, vs_rated=round(S.rated[n] / max(v, 1e-6), 2), vs_stall=round(S.stall[n] / max(v, 1e-6), 2))
    (HERE / "sim_results.json").write_text(json.dumps(res, indent=1))
    print(json.dumps({k_: res[k_] for k_ in ("total_mass_kg", "stand", "weight_shift", "single_support", "verdict")}, indent=0))
    return res
if __name__ == "__main__":
    run()
