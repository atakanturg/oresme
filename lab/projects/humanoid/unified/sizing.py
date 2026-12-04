"""Joint load cases (inverse dynamics / ideal-actuator simulation) and actuator sizing with tools/actuators.py."""
from __future__ import annotations

import copy
import math

import numpy as np

from oresme.tools import actuators as AC
from oresme.tools import motion_metrics as MM
from oresme.tools import robot as RB
from oresme.tools import trajectory as TJ

import gait as GT
import props as PR
import runner as RN
import sim as S

SAFETY = 1.5        # torque safety factor on the peak and on the RMS (actuators.required_torque convention)
PAYLOAD_KG = 0.25   # carried at each hand in the arm load cases (assumed task)


def motor_dict(a):
    return dict(stall_torque_nm=a["stall_torque_nm"], rated_torque_nm=a["rated_torque_nm"], no_load_rpm=a["no_load_rpm"], mass_kg=a["mass_kg"])


# --------------------------------------------------------------------------------------------- arms / neck: fixed-base inverse dynamics
def arm_neck_cases(U):
    r0, props0 = U["robot"], U["props"]
    names = [j["name"] for j in r0["joints"]]
    dp = U["meta"]["P"]
    out = {n: dict(tau=[], w=[], rms=0.0, peak=0.0, case="") for n in names}
    xcheck = []
    vmax, amax, jmax = 90.0, 400.0, 4000.0   # deg/s, deg/s2, deg/s3: arm task speed (a servo with 46 rpm no-load cannot move faster under load)
    for side in ("left", "right"):
        r = copy.deepcopy(r0)
        r["tip"] = dict(link=f"{side}_farm", xyz_mm=[0.0, 7.0 * (1 if side == "left" else -1), -(dp["FARM"] + 56.0)])
        props = RB.with_payload(r, props0, PAYLOAD_KG)
        z = {n: 0.0 for n in names}
        sgn_sp = -1.0   # front raise: negative rotation about +y
        sr = (1.0 if side == "left" else -1.0)
        cases = {
            "arm_raise_90_with_payload": [dict(z), {**z, f"{side}_shoulder_pitch": -90.0 * 1.0}, {**z, f"{side}_shoulder_pitch": -90.0}],
            "elbow_flex_at_horizontal": [{**z, f"{side}_shoulder_pitch": -90.0}, {**z, f"{side}_shoulder_pitch": -90.0, f"{side}_elbow_pitch": -120.0}],
            "arm_abduct_90_with_payload": [dict(z), {**z, f"{side}_shoulder_roll": 90.0 * sr}],
            "arm_raise_overhead": [dict(z), {**z, f"{side}_shoulder_pitch": -150.0}],
        }
        for cname, wps in cases.items():
            tr = TJ.via(wps, vmax, amax, jmax, "stop", "scurve", dt=0.005, names=names)
            # hold at the end for 0.5 s so continuous (hold) torque is part of the RMS
            n_hold = 100
            q = np.vstack([tr.q, np.repeat(tr.q[-1:], n_hold, 0)])
            qd = np.vstack([tr.qd, np.zeros((n_hold, len(names)))])
            qdd = np.vstack([tr.qdd, np.zeros((n_hold, len(names)))])
            t = np.arange(len(q)) * 0.005
            d = MM.trajectory_dynamics(r, props, t, q, qd, qdd, names)
            sc = math.pi / 180
            for k, n in enumerate(names):
                if not n.startswith(side):
                    continue
                tau = np.abs(d["tau"][:, k])
                o = out[n]
                o["tau"].append(tau); o["w"].append(np.abs(qd[:, k]) * sc)
                if tau.max() > o["peak"]:
                    o["peak"], o["case"] = float(tau.max()), cname
                o["rms"] = max(o["rms"], float(np.sqrt((tau ** 2).mean())))
            # independent MuJoCo mj_inverse cross-check on a subset of samples
            idx = np.linspace(0, len(t) - 1, 12).astype(int)
            for i in idx:
                qq = dict(zip(names, q[i]))
                a = MM.inverse_dynamics(r, props, qq, dict(zip(names, qd[i] * sc)), dict(zip(names, qdd[i] * sc)))
                b = MM.mujoco_inverse(r, props, qq, dict(zip(names, qd[i] * sc)), dict(zip(names, qdd[i] * sc)))
                xcheck.append(max(abs(a[n] - b[n]) for n in names if n.startswith(side)))
    # neck: yaw sweep
    z = {n: 0.0 for n in names}
    r = copy.deepcopy(r0)
    props = props0
    tr = TJ.via([dict(z), {**z, "neck_yaw": 80.0}, {**z, "neck_yaw": -80.0}, dict(z)], 300.0, 1500.0, 20000.0, "stop", "scurve", dt=0.005, names=names)
    d = MM.trajectory_dynamics(r, props, tr.t, tr.q, tr.qd, tr.qdd, names)
    k = names.index("neck_yaw")
    tau = np.abs(d["tau"][:, k])
    out["neck_yaw"].update(tau=[tau], w=[np.abs(tr.qd[:, k]) * math.pi / 180], peak=float(tau.max()), rms=float(np.sqrt((tau ** 2).mean())), case="neck yaw sweep +-80 deg")
    return out, float(max(xcheck))


# --------------------------------------------------------------------------------------------- legs: ideal-torque simulation of the load cases
def leg_cases(U, work, gait_kw, crouch_drop=0.045, acts=None):
    names = [j["name"] for j in U["robot"]["joints"]]
    out = {n: dict(tau=[], w=[], rms=0.0, peak=0.0, case="") for n in names}
    runs = {}

    def add(label, log, H, t0=0.15):
        i0 = int(np.searchsorted(log["t"], t0))
        tau = np.abs(log["tau"][i0:])
        w = np.abs(log["qd"][i0:])
        for k, n in enumerate(names):
            o = out[n]
            o["tau"].append(tau[:, k]); o["w"].append(w[:, k])
            if tau[:, k].max() > o["peak"]:
                o["peak"], o["case"] = float(tau[:, k].max()), label
            o["rms"] = max(o["rms"], float(np.sqrt((tau[:, k] ** 2).mean())))

    # uniform reflected armature: the load case must not depend on the actuator being sized
    H = S.Humanoid(U, work, ideal=True, armature={n: 0.01 for n in names})
    P = GT.Planner(H, knee_deg=30)
    plan = P.plan_walk(**gait_kw)
    log = RN.run_plan(H, plan)
    if log['fell']:
        raise RuntimeError('ideal-torque sizing walk fell: loads would be meaningless')
    runs["walk"] = dict(fell=bool(log["fell"]), x_end=float(log["base"][-1, 0]))
    add("walk", log, H)
    # crouch hold (knees ~60 deg), 3 s
    Pc = GT.Planner(H, pelvis_drop=crouch_drop)
    q, base, com, err = Pc.ready_pose()
    plan_c = dict(dt=0.01, t=np.arange(0, 3.0, 0.01), q=np.tile(q, (300, 1)), base=np.tile(base, (300, 1)), q_ready=q, base_ready=base)
    logc = RN.run_plan(H, plan_c)
    runs["crouch"] = dict(fell=bool(logc["fell"]), knee_deg=float(np.degrees(max(q[H.names.index("left_knee_pitch")], 0))))
    add("crouch", logc, H, t0=1.0)
    return out, runs


# --------------------------------------------------------------------------------------------- actuator margins
def margins(req, act, sf=SAFETY):
    """Margins of one actuator against one joint's requirement (cases merged): torque-speed envelope and continuous (rated) torque."""
    m = motor_dict(act)
    mp = float("inf")
    for tau, w in zip(req["tau"], req["w"]):
        sel = tau > 1e-3
        if not sel.any():
            continue
        rpm = w[sel] * 60 / (2 * math.pi)
        avail = np.array([AC.torque_at_speed(m, float(x), peak=True) if x < m["no_load_rpm"] else 0.0 for x in rpm])
        need = np.array([AC.required_torque(friction_nm=float(x), safety=sf).value for x in tau[sel]])
        mp = min(mp, float((avail / need).min()))
    mr = m["rated_torque_nm"] / AC.required_torque(friction_nm=max(req["rms"], 1e-9), safety=sf).value
    return dict(peak=mp, rms=mr, ok=bool(mp >= 1.0 and mr >= 1.0))


ENVELOPE_FITS = {"XL430-W250", "XM430-W350", "XM540-W270", "STS3215", "LX-16A"}   # actuators with a modelled envelope in model.ENVELOPE
BUS_12V = {"XL430-W250", "XM430-W350", "XM540-W270", "STS3215"}              # selection policy: one 12 V supply (LX-16A is 6-8.4 V, AK60/70 24-48 V): the others are reported only


def role_of(name):
    return name.split("_", 1)[1] if name.startswith(("left_", "right_")) else name


def merge_by_role(req_all):
    out = {}
    for jn, r in req_all.items():
        o = out.setdefault(role_of(jn), dict(tau=[], w=[], rms=0.0, peak=0.0, case="", joints=[]))
        o["tau"] += r["tau"]; o["w"] += r["w"]; o["joints"].append(jn)
        o["rms"] = max(o["rms"], r["rms"])
        if r["peak"] > o["peak"]:
            o["peak"], o["case"] = r["peak"], r["case"]
    return out


def select(req_all, candidates=None, sf=SAFETY, at_least=None):
    """Per role (left/right share one actuator): the lightest 12 V actuator that has peak (torque-speed envelope) and RMS (rated) margin >= 1;
    `at_least` {role: actuator id} is a ratchet (never downgrade below that stall torque), which makes the mass<->actuator iteration monotone."""
    cands = candidates or [PR.ACT_DB[k] for k in PR.ACT_DB]
    roles = merge_by_role(req_all)
    table, choice, unmet = {}, {}, {}
    for role, req in roles.items():
        row = {a["id"]: margins(req, a, sf) for a in cands}
        table[role] = row
        floor = PR.ACT_DB[at_least[role]]["stall_torque_nm"] if at_least and role in at_least else 0.0
        ok = [a for a in cands if row[a["id"]]["ok"] and a["id"] in BUS_12V and a["stall_torque_nm"] >= floor]
        if ok:
            choice[role] = min(ok, key=lambda a: (a["mass_kg"], -row[a["id"]]["peak"]))["id"]
        else:
            fit = [a for a in cands if a["id"] in BUS_12V and a["stall_torque_nm"] >= floor]
            best = max(fit, key=lambda a: min(row[a["id"]]["peak"], row[a["id"]]["rms"]))
            choice[role] = best["id"]
            unmet[role] = dict(best_fitting=best["id"], margins=row[best["id"]], joints=req["joints"])
    return table, choice, unmet


def expand(choice_by_role, names):
    return {n: choice_by_role[role_of(n)] for n in names if role_of(n) in choice_by_role}
