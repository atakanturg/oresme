#!/usr/bin/env python3
"""Rebuild everything in lab/projects/humanoid/unified:  .venv/bin/python lab/projects/humanoid/unified/build_unified.py [--quick]

Stages: (1) mate-solved assembly + checks, (2) CAD mass properties, (3) joint load cases + actuator sizing/selection (iterated with the mass),
(4) MuJoCo contact simulation studies, (5) design/parameter sensitivity, (6) exports, plots, GIFs, results.json.  All numbers written to
sim/results.json are produced here; FINDINGS.md quotes them."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[3] / "src"))

import export as EX  # noqa: E402
import gait as GT  # noqa: E402
import model as M  # noqa: E402
import props as PR  # noqa: E402
import runner as RN  # noqa: E402
import sim as S  # noqa: E402
import sizing as SZ  # noqa: E402
import studies as ST  # noqa: E402
from oresme.tools import balance as BL  # noqa: E402
from oresme.tools import motion_metrics as MM  # noqa: E402

QUICK = "--quick" in sys.argv
OUT, SIMD, EXP, WORK = HERE / "sim", HERE / "sim", HERE / "export", HERE / "build"
for d in (SIMD, EXP, WORK):
    d.mkdir(exist_ok=True)

FINAL_GEOM = dict(SOLE_W=110.0, HY=75.0)       # chosen by the foot-width / hip-spacing studies below
GAIT = dict(n_steps=6, step_len=0.04)            # reported walking gait
R = {"started": time.strftime("%Y-%m-%d %H:%M:%S")}
T0 = time.time()


def log(*a):
    print(f"[{time.time() - T0:6.1f}s]", *a, flush=True)


def jsonable(o):
    if isinstance(o, dict):
        return {str(k): jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [jsonable(v) for v in o]
    if isinstance(o, (np.floating, np.integer)):
        return o.item()
    if isinstance(o, np.ndarray):
        return jsonable(o.tolist())
    if isinstance(o, (bool, int, float, str)) or o is None:
        return o
    return str(o)


def save():
    (SIMD / "results.json").write_text(json.dumps(jsonable(R), indent=1))


# ============================================================================================ 1-2. assembly, mass properties
def stage_assembly():
    U = PR.assemble(P=FINAL_GEOM)
    rep = U["rep"]
    R["assembly"] = dict(parts=len(U["asm"].items), mates=len(U["asm"].mates), converged=bool(rep.converged), residual_max=float(rep.residual_max),
                         dof_total=int(rep.dof_total), dof_pure_spin_equals_joints=int(rep.dof_total) == len(U["robot"]["joints"]),
                         joints=len(U["robot"]["joints"]), solve_status=rep.status, clashes_over_0p5mm3=U["clash"],
                         note="free DOF 19 = the 19 revolute joints (each child keeps one spin about its horn axis); 'other than pure spin' count in the raw report is "
                              "the inherited motion of children of a spinning parent")
    # restart robustness: scramble every part (random translation, flips, spin) and re-solve from there
    rs = []
    for seed in (1, 2, 3):
        asm, meta = M.build(FINAL_GEOM)
        asm.unplace(seed=seed, spread=100.0)
        r2 = asm.solve()
        rs.append(dict(seed=seed, converged=bool(r2.converged), residual_max=float(r2.residual_max), dof_total=int(r2.dof_total)))
    R["assembly"]["scramble_restarts"] = rs
    R["mass"] = dict(total_kg=U["mass"], com_pelvis_frame_m=U["com"], by_group_g={}, links_g={k: v["mass"] * 1000 for k, v in U["links"].items()})
    g = {}
    for k, p in U["parts"].items():
        key = "actuators" if k.startswith("act_") else ("electronics (assumed lumps)" if k in U["meta"]["items"] else "printed structure (PETG, solid walls)")
        g[key] = g.get(key, 0) + p["mass"] * 1000
    R["mass"]["by_group_g"] = g
    # independent check of the property pipeline: whole-assembly volume/COM straight from the compound vs the sum over parts
    from build123d import CenterOf, Compound
    comp = Compound(children=list(U["shapes"].values()))
    vol_sum = sum(p["vol_mm3"] for p in U["parts"].values())
    R["mass"]["check_volume_sum_vs_compound"] = [float(vol_sum), float(comp.volume)]
    log("assembly", R["assembly"]["solve_status"], "mass", round(U["mass"], 3))
    return U


# ============================================================================================ 3. sizing
def stage_sizing():
    acts, at_least, hist = None, None, []
    for it in range(1):      # single pass on the reference (all-XM430) model: loads of a walking gait are not stable under actuator swaps, see FINDINGS
        U = PR.assemble(P=FINAL_GEOM, acts=acts)
        names = [j["name"] for j in U["robot"]["joints"]]
        arm, xcheck = SZ.arm_neck_cases(U)
        leg, runs = SZ.leg_cases(U, WORK / "w", GAIT)
        req = {}
        for src in (arm, leg):
            for k, v in src.items():
                if v["peak"] <= 0:
                    continue
                if k not in req:
                    req[k] = dict(v, tau=list(v["tau"]), w=list(v["w"]))
                else:
                    r_ = req[k]
                    r_["tau"] += v["tau"]; r_["w"] += v["w"]; r_["rms"] = max(r_["rms"], v["rms"])
                    if v["peak"] > r_["peak"]:
                        r_["peak"], r_["case"] = v["peak"], v["case"]
        table, choice, unmet = SZ.select(req, at_least=at_least)
        hist.append(dict(iteration=it, mass_kg=U["mass"], choice=choice, unmet=list(unmet), runs=runs))
        log("sizing iter", it, "mass", round(U["mass"], 3), "unmet", list(unmet))
        new = SZ.expand(choice, names)
        at_least = choice
        if new == acts:
            break
        acts = new
    U = PR.assemble(P=FINAL_GEOM, acts=acts)
    # requirement summary per joint
    reqs = {}
    for k, v in req.items():
        w_at_peak = 0.0
        for tau, w in zip(v["tau"], v["w"]):
            if len(tau) and tau.max() >= v["peak"] - 1e-12:
                w_at_peak = float(w[int(np.argmax(tau))])
        reqs[k] = dict(peak_nm=v["peak"], rms_nm=v["rms"], governing_case=v["case"], speed_at_peak_rpm=w_at_peak * 60 / (2 * np.pi),
                       peak_speed_rpm=float(max(np.max(w) for w in v["w"]) * 60 / (2 * np.pi)), required_with_sf_nm=v["peak"] * SZ.SAFETY)
    roles = SZ.merge_by_role(req)
    mat = {role: {a: table[role][a] for a in table[role]} for role in table}
    R["sizing"] = dict(safety_factor=SZ.SAFETY, payload_kg=SZ.PAYLOAD_KG, selection_policy="lightest actuator on the 12 V bus (XL430/XM430/XM540/STS3215) with peak "
                       "(torque-speed envelope) and RMS (assumed rated continuous) margin >= 1; left/right share an actuator; ratchet (never downgrade) across iterations",
                       history=hist, per_joint_requirement=reqs, margin_matrix_by_role=mat, choice_by_role=choice, unmet=unmet,
                       arm_id_vs_mujoco_inverse_max_diff_nm=xcheck, leg_runs=runs,
                       role_governing={r: dict(peak_nm=v["peak"], rms_nm=v["rms"], case=v["case"]) for r, v in roles.items()})
    log("sizing done: ", choice)
    return U, acts, choice


# ============================================================================================ 4. simulation studies
def study_runs(U, acts):
    res = {}
    H = S.Humanoid(U, WORK / "w")
    P = GT.Planner(H, knee_deg=30)
    # --- standing: straight legs (zero pose) and bent-knee ready pose
    def hold(q, base, seconds=5.0):
        n = int(seconds / 0.01)
        plan = dict(dt=0.01, t=np.arange(n) * 0.01, q=np.tile(q, (n, 1)), base=np.tile(base, (n, 1)), q_ready=q, base_ready=base, com_ref=np.zeros((n, 2)),
                    phase=[])
        log_ = RN.run_plan(H, plan, settle_s=0.0)
        return plan, log_
    q0 = np.zeros(len(H.names))
    p0, l0 = hold(q0, np.array([0, 0, H.z0]))
    qr, br, comr, _ = P.ready_pose()
    pr, lr = hold(qr, br)
    for key, lg in (("stand_straight", l0), ("stand_ready_knee30", lr)):
        end = lg["t"] > lg["t"][-1] - 1.0
        s = ST.summarize(H, p0 if key == "stand_straight" else pr, lg, key)
        s.update(stands=bool((not lg["fell"]) and lg["tilt"].max() < 5 and (lg["fz"][end] > 5).all()),
                 com_xy_mm=[float(x) for x in lg["com"][-1][:2] * 1000], cop_xy_mm=[float(x) for x in lg["zmp"][-1] * 1000],
                 com_margin_mm=float(lg["ssm"][-1] * 1000), fz_n=[float(x) for x in lg["fz"][-1]], weight_n=float(H.total_mass * S.G),
                 height_com_m=float(lg["com"][-1][2]))
        res[key] = s
    log("standing:", {k: res[k]["stands"] for k in ("stand_straight", "stand_ready_knee30")})
    # --- weight shift (quasi-static): ZMP to each stance foot, hold, return; and the march (lift the other foot and put it down in place)
    for lbl, first in (("weight_shift_onto_left", "right"), ("weight_shift_onto_right", "left")):
        plan = P.plan_walk(n_steps=0, first_leg=first, t_shift=2.5)
        lg = RN.run_plan(H, plan)
        s = ST.summarize(H, plan, lg, lbl)
        st_side = "left" if first == "right" else "right"
        k_st, k_sw = (0, 1) if st_side == "left" else (1, 0)
        tot = lg["fz"].sum(1)
        frac = np.where(tot > 10, lg["fz"][:, k_st] / np.maximum(tot, 1e-9), 0.0)
        s.update(stance_foot=st_side, max_weight_fraction_on_stance_foot=float(frac.max()), com_y_max_toward_stance_mm=float(np.max(np.abs(lg["com"][:, 1])) * 1000),
                 swing_foot_unloaded_below_1N=bool((lg["fz"][:, k_sw] < 1.0).any()), com_margin_min_mm=float(np.nanmin(lg["ssm"][lg["t"] > 1.8]) * 1000),
                 ok=bool((not lg["fell"]) and np.max(np.abs(lg["com"][:, 1])) >= 0.9 * abs(U["origin"]["left_foot"][1])))   # COM reaches >= 90 % of the stance-foot offset; the planted swing foot is not lifted so it keeps part of the load
        res[lbl] = s
    plan = P.plan_walk(n_steps=4, step_len=0.0)
    lg = RN.run_plan(H, plan)
    res["march_in_place_4"] = ST.summarize(H, plan, lg, "march_in_place_4")
    log("shift/march:", res["weight_shift_onto_left"]["ok"], res["weight_shift_onto_right"]["ok"], ST.verdict_walk(res["march_in_place_4"], 4))
    # --- the gait
    s, Hw, plan, lg = ST.run_walk(U, WORK / "w", GAIT, return_all=True)
    s["verdict"] = ST.verdict_walk(s, GAIT["n_steps"])
    res["walk"] = s
    res["_walk_objs"] = (Hw, plan, lg)
    log("walk:", s["verdict"])
    # longer run: 10 steps
    s10 = ST.run_walk(U, WORK / "w", dict(GAIT, n_steps=10))
    s10["verdict"] = ST.verdict_walk(s10, 10)
    res["walk_10_steps"] = s10
    # step-length envelope
    env = {}
    for sl in ([0.02, 0.08, 0.12] if not QUICK else [0.08]):
        e = ST.run_walk(U, WORK / "w", dict(GAIT, step_len=sl))
        env[f"{sl:.2f}"] = dict(stable_steps=e["stable_steps"], fell=e["fell"], zmp_margin_min_single_support_mm=e["zmp_margin_min_single_support_mm"], worst_peak_ratio=e["worst_peak_ratio"],
                                worst_joint=e["worst_joint"], forward_m=e["forward_m"], max_tilt_deg=e["max_tilt_deg"])
    env[f"{GAIT['step_len']:.2f}"] = dict(stable_steps=s["stable_steps"], fell=s["fell"], zmp_margin_min_single_support_mm=s["zmp_margin_min_single_support_mm"],
                                          worst_peak_ratio=s["worst_peak_ratio"], worst_joint=s["worst_joint"], forward_m=s["forward_m"], max_tilt_deg=s["max_tilt_deg"])
    res["step_length_envelope_m"] = dict(sorted(env.items()))
    log("step envelope", {k: (v["stable_steps"], v["fell"]) for k, v in res["step_length_envelope_m"].items()})
    # --- pushes on the standing robot (no balance feedback)
    pushes = {}
    for nm, d in (("+x", (1, 0, 0)), ("-x", (-1, 0, 0)), ("+y", (0, 1, 0)), ("-y", (0, -1, 0))):
        if QUICK and nm not in ("+x", "+y"):
            continue
        pushes[nm] = ST.push_limit(U, WORK / "w", d)
    m_tot = float(H.total_mass)
    sole = U["meta"]["sole"]
    h = pushes["+x"]["com_height_m"]
    a_toe = (sole["size"][0] / 2 + sole["centre"][0]) / 1000 - 0.008
    a_y = (np.abs(U["origin"]["left_foot"][1]) + sole["size"][1] / 2) / 1000    # COM on the midline -> outer sole edge
    pushes["closed_form_rigid_tipping_impulse_ns"] = dict(forward=ST.rigid_tipping_impulse(m_tot, h, a_toe), lateral=ST.rigid_tipping_impulse(m_tot, h, a_y),
                                                         note="rigid-body (locked joints, point-mass) tipping impulse about the toe / outer-edge; the simulated robot has compliant servos and "
                                                              "2 feet so it only roughly matches; pushes are 0.1 s at the whole-body COM")
    res["push_limits"] = pushes
    log("pushes", {k: round(v["max_push_n"], 1) for k, v in pushes.items() if isinstance(v, dict) and "max_push_n" in v})
    return res, H


def study_robustness(U):
    out = {}
    cases = {
        "nominal": ({}, {}),
        "friction_0.4": (dict(friction=0.4), {}),
        "mass_x1.15 (payload / heavier prints)": (dict(mass_scale=1.15), {}),
        "mass_x0.85": (dict(mass_scale=0.85), {}),
        "torque_limit_x0.7 (sagging battery)": (dict(torque_scale=0.7), {}),
        "servo_kp_60 (soft)": (dict(kp={n: 60.0 for n in [j["name"] for j in U["robot"]["joints"]]}), {}),
        "servo_latency_8ms": ({}, dict(delay_steps=8)),
        "top_heavy (+30 % base mass, COM +30 mm up)": (dict(link_mass_scale={"base": 1.3}, com_shift_mm={"base": (0, 0, 30)}), {}),
        "COM_forward_20mm (battery forward)": (dict(com_shift_mm={"base": (20, 0, 0)}), {}),
        "COM_back_20mm": (dict(com_shift_mm={"base": (-20, 0, 0)}), {}),
    }
    for k, (hk, rk) in cases.items():
        s = ST.run_walk(U, WORK / "w", GAIT, H_kw=hk, run_kw=rk)
        out[k] = dict(stable_steps=s["stable_steps"], fell=s["fell"], zmp_margin_min_single_support_mm=s["zmp_margin_min_single_support_mm"], worst_peak_ratio=s["worst_peak_ratio"],
                      worst_joint=s["worst_joint"], max_tilt_deg=s["max_tilt_deg"])
    return out


def study_design_iteration(acts, final_choice):
    """History + sensitivity.  v0: first model (all XM430, 70 mm sole, soft servos) ... v2: final geometry.  Each variant is rebuilt from the mates."""
    names = [j["name"] for j in PR.assemble()["robot"]["joints"]]
    sized = SZ.expand(final_choice, names)
    hist = []

    def run(tag, P, acts_, gkw=GAIT, hk=None, rk=None):
        U = PR.assemble(P=P, acts=acts_)
        s = ST.run_walk(U, WORK / "w", gkw, H_kw=hk, run_kw=rk)
        hist.append(dict(tag=tag, geometry=P, mass_kg=U["mass"], stable_steps=s["stable_steps"], fell=s["fell"], t_fall=s["t_fall"], zmp_margin_min_single_support_mm=s["zmp_margin_min_single_support_mm"],
                         zmp_margin_p05_single_support_mm=s["zmp_margin_p05_single_support_mm"], worst_peak_ratio=s["worst_peak_ratio"], worst_joint=s["worst_joint"],
                         max_tilt_deg=s["max_tilt_deg"], verdict=ST.verdict_walk(s, gkw["n_steps"])))
        log("  ", tag, hist[-1]["verdict"], "zmp-min", hist[-1]["zmp_margin_min_single_support_mm"])

    kp60 = {n: 60.0 for n in names}
    kd25 = {n: 2.5 for n in names}
    run("v0a: all XM430, sole 70x130, servo kp=60", {}, None, hk=dict(kp=kp60, kd=kd25))
    run("v0b: all XM430, sole 70x130, servo kp=150", {}, None)
    run("v1: sized actuators, sole 70x130", {}, sized)
    sens = []
    hist_sens = hist
    run("v2: sized actuators, sole 110x130 (FINAL)", FINAL_GEOM, sized)
    R["design_history"] = list(hist)
    hist.clear()
    # sensitivity around the final design (actuators fixed)
    for tag, P in [("sole_w=90", dict(SOLE_W=90)), ("sole_w=110 (final)", dict(SOLE_W=110)),                    ("sole_l=100", dict(SOLE_W=110, SOLE_L=100)),
                   ("hip spacing HY=50 (feet 110 wide -> overlap)", dict(SOLE_W=110, HY=50)), ("hip spacing HY=75", dict(SOLE_W=110, HY=75)),
                   ("leg 130/190 (short thigh)", dict(SOLE_W=110, L_THIGH=130, L_SHANK=190)), ("leg 190/130 (short shank)", dict(SOLE_W=110, L_THIGH=190, L_SHANK=130)),
                   ("legs 140/140 (low)", dict(SOLE_W=110, L_THIGH=140, L_SHANK=140)), ("legs 190/190 (tall)", dict(SOLE_W=110, L_THIGH=190, L_SHANK=190))]:
        if QUICK and not tag.startswith(("sole_w=90", "leg 130")):
            continue
        run(tag, P, sized)
    R["sensitivity"] = list(hist)
    return None


# ============================================================================================ 5. rendering / plots
def render_gif(H, plan, path, fps=20, size=(480, 360), cam_az=125, cam_dist=1.5, stop_on_fall=False, **run_kw):
    import mujoco
    from PIL import Image
    rend = mujoco.Renderer(H.m, size[1], size[0])
    cam = mujoco.MjvCamera()
    cam.azimuth, cam.elevation, cam.distance = cam_az, -12, cam_dist
    frames = []
    every = int(round(1.0 / (fps * H.ts)))

    def cb(H_, k, t):
        if k % every == 0:
            cam.lookat[:] = [H_.d.qpos[0], H_.d.qpos[1], 0.28]
            rend.update_scene(H_.d, cam)
            frames.append(Image.fromarray(rend.render()))
    lg = RN.run_plan(H, plan, frame_cb=cb, stop_on_fall=stop_on_fall, **run_kw)
    pal = [f.convert("P", palette=Image.ADAPTIVE, colors=96) for f in frames]
    pal[0].save(path, save_all=True, append_images=pal[1:], duration=int(1000 / fps), loop=0, optimize=True)
    return lg, len(frames)


def make_plots(H, plan, lg, res, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    t = lg["t"]
    fig, ax = plt.subplots(3, 2, figsize=(13, 9))
    ax[0, 0].plot(t, lg["com"][:, 0] * 1000, label="COM x (sim)"); ax[0, 0].plot(plan["t"], plan["com_ref"][:, 0] * 1000, "--", label="COM x (plan)")
    ax[0, 0].plot(t, lg["zmp"][:, 0] * 1000, lw=0.7, label="CoP x (contact forces)"); ax[0, 0].plot(plan["t"], plan["zmp_ref"][:, 0] * 1000, ":", label="ZMP ref x")
    ax[0, 0].set_ylabel("x [mm]"); ax[0, 0].legend(fontsize=7); ax[0, 0].set_title("forward direction")
    ax[0, 1].plot(t, lg["com"][:, 1] * 1000, label="COM y (sim)"); ax[0, 1].plot(plan["t"], plan["com_ref"][:, 1] * 1000, "--", label="COM y (plan)")
    ax[0, 1].plot(t, lg["zmp"][:, 1] * 1000, lw=0.7, label="CoP y"); ax[0, 1].plot(plan["t"], plan["zmp_ref"][:, 1] * 1000, ":", label="ZMP ref y")
    sole = H.U["meta"]["sole"]; yf = abs(H.U["origin"]["left_foot"][1]); hw = sole["size"][1] / 2
    for y in (yf - hw, yf + hw, -yf - hw, -yf + hw):
        ax[0, 1].axhline(y, color="k", lw=0.4)
    ax[0, 1].set_title("lateral (thin lines: sole edges)"); ax[0, 1].legend(fontsize=7)
    ax[1, 0].plot(t, lg["fz"][:, 0], label="left Fz"); ax[1, 0].plot(t, lg["fz"][:, 1], label="right Fz"); ax[1, 0].axhline(H.total_mass * S.G, color="k", lw=0.5)
    ax[1, 0].set_ylabel("N"); ax[1, 0].set_title("vertical foot-ground force (line = weight)"); ax[1, 0].legend(fontsize=7)
    ax[1, 1].plot(t, lg["zmp_margin"] * 1000); ax[1, 1].axhline(0, color="r", lw=0.6); ax[1, 1].set_title("CoP distance to support-polygon edge [mm]")
    names = H.names
    ratios = np.abs(lg["tau"]) / H.lim_t
    order = np.argsort(-ratios.max(0))[:10]
    for i in order:
        ax[2, 0].plot(t, ratios[:, i], lw=0.8, label=names[i])
    ax[2, 0].axhline(1.0, color="r", lw=0.8); ax[2, 0].legend(fontsize=6, ncol=2); ax[2, 0].set_title("|torque| / actuator stall torque (top 10 joints)")
    ax[2, 1].plot(t, lg["tilt"]); ax[2, 1].set_title("base tilt [deg]")
    for a in ax.ravel():
        a.set_xlabel("t [s]"); a.grid(alpha=0.3)
    fig.tight_layout(); fig.savefig(path, dpi=110); plt.close(fig)


def balance_metric_crosscheck(U, H):
    """Evaluate the harness metrics (PoseCase.extra['balance']) on the CAD props at the ready pose and compare with MuJoCo's COM."""
    P = GT.Planner(H, knee_deg=30)
    q, base, com, _ = P.ready_pose()
    sole = U["meta"]["sole"]
    cx, cy, cz = sole["centre"]; hx, hy, hz = sole["size"][0] / 2, sole["size"][1] / 2, sole["size"][2] / 2
    pts = [[cx + sx * hx, cy + sy * hy, cz - hz] for sx in (-1, 1) for sy in (-1, 1)]
    r = dict(U["robot"]); r["tip"] = dict(link="left_foot", xyz_mm=[0, 0, 0])
    jq = {n: float(np.degrees(v)) for n, v in zip(H.names, q)}
    extra = {"balance": {"feet": [dict(link="left_foot", points_mm=pts), dict(link="right_foot", points_mm=pts)], "joints": jq}, "gravity_hold": False}
    Mx, lines = MM.pose_extras(r, U["props"], extra)
    # MuJoCo reference: world COM (m) vs support polygon of both soles in the same pose
    H.reset(q, z=base[2]); H.d.qpos[0:2] = base[:2]
    import mujoco
    mujoco.mj_forward(H.m, H.d)
    corners = np.vstack([H.sole_corners("left"), H.sole_corners("right")])
    ssm_mj = BL.static_stability_margin(H.com()[:2], corners)
    return dict(harness_static_stability_margin_mm=Mx["static_stability_margin"][0] * 1000, mujoco_static_stability_margin_mm=ssm_mj * 1000,
                harness_torque_saturation_ratio_static=Mx.get("torque_saturation_ratio", (None,))[0], lines=lines)


# ============================================================================================ main
def main():
    U = stage_assembly()
    save()
    U, acts, choice = stage_sizing()
    R["mass_final"] = dict(total_kg=U["mass"], com_pelvis_frame_m=U["com"], links_g={k: v["mass"] * 1000 for k, v in U["links"].items()},
                           by_group_g={k: sum(p["mass"] * 1000 for kk, p in U["parts"].items() if (("actuators" if kk.startswith("act_") else ("electronics (assumed lumps)" if kk in U["meta"]["items"] else "printed structure (PETG, solid walls)")) == k)) for k in
                                       ("actuators", "electronics (assumed lumps)", "printed structure (PETG, solid walls)")},
                           clashes=U["clash"], actuators={j["name"]: j["motor"] for j in U["robot"]["joints"]})
    R["assembly"]["final_clashes"] = U["clash"]
    R["assembly"]["final_solve"] = U["rep"].render()
    save()
    # exports
    H = S.Humanoid(U, WORK / "w")
    EX.write_cad(U, EXP); EX.write_urdf(U, H, EXP); EX.write_mjcf(H, EXP); EX.write_bom_and_mass(U, EXP)
    (EXP / "mate_report.txt").write_text(U["rep"].render() + "\n\nmates:\n" + "\n".join(m.name for m in U["asm"].mates) + "\n")
    (SIMD / "actuators_used.json").write_text(json.dumps({j["name"]: dict(actuator=j["motor"], **PR.ACT_DB[j["motor"]]) for j in U["robot"]["joints"]}, indent=1))
    log("exports written")
    res, Hs = study_runs(U, acts)
    objs = res.pop("_walk_objs")
    R["simulation"] = res
    R["balance_metric_crosscheck"] = balance_metric_crosscheck(U, Hs)
    save()
    R["robustness"] = study_robustness(U)
    log("robustness", {k: (v["stable_steps"], v["fell"]) for k, v in R["robustness"].items()})
    save()
    study_design_iteration(acts, choice)
    save()
    # plots + GIFs
    Hw, plan, lg = objs
    make_plots(Hw, plan, lg, res, SIMD / "walk_signals.png")
    with (SIMD / "walk_log_100hz.csv").open("w") as f:
        f.write("t_s,com_x,com_y,com_z,cop_x,cop_y,fz_left,fz_right,tilt_deg,zmp_margin_m," + ",".join(f"tau_{n}" for n in Hw.names) + "\n")
        for i in range(0, len(lg["t"]), 10):
            f.write(f"{lg['t'][i]:.3f},{lg['com'][i,0]:.5f},{lg['com'][i,1]:.5f},{lg['com'][i,2]:.5f},{lg['zmp'][i,0]:.5f},{lg['zmp'][i,1]:.5f},{lg['fz'][i,0]:.2f},{lg['fz'][i,1]:.2f},"
                    f"{lg['tilt'][i]:.3f},{lg['zmp_margin'][i]:.5f}," + ",".join(f"{x:.4f}" for x in lg["tau"][i]) + "\n")
    Hg = S.Humanoid(U, WORK / "w")
    Pg = GT.Planner(Hg, knee_deg=30)
    render_gif(Hg, Pg.plan_walk(**GAIT), SIMD / "walk_6_steps.gif")
    render_gif(Hg, Pg.plan_walk(n_steps=0, first_leg="right"), SIMD / "weight_shift.gif")
    # failure documentation: the first model (soft servos) falling
    Hf = S.Humanoid(PR.assemble(), WORK / "w", kp={n: 60.0 for n in Hg.names}, kd={n: 2.5 for n in Hg.names})
    Pf = GT.Planner(Hf, knee_deg=30)
    render_gif(Hf, Pf.plan_walk(n_steps=4, step_len=0.0), SIMD / "v0_soft_servo_falls.gif", stop_on_fall=True)
    R["finished"] = time.strftime("%Y-%m-%d %H:%M:%S")
    R["runtime_s"] = time.time() - T0
    save()
    log("done")


if __name__ == "__main__":
    main()
