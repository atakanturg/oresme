"""Simulation studies: standing, weight shift, marching, walking, pushes, parameter sensitivity.  Verdict logic lives here so the claims are
mechanical (no walking claim unless N steps complete upright)."""
from __future__ import annotations

import numpy as np

from oresme.tools import balance as BL

import gait as GT
import runner as RN
import sim as S

TILT_OK_DEG = 12.0


def summarize(H, plan, log, label=""):
    t, dt = log["t"], plan["dt"]
    names = H.names
    out = dict(label=label, fell=bool(log["fell"]), t_fall=(None if log["t_fall"] is None else float(log["t_fall"])), duration_s=float(t[-1]) if len(t) else 0.0)
    out["max_tilt_deg"] = float(log["tilt"].max()) if len(t) else float("nan")
    # --- steps: a swing phase counts only if its foot is loaded again 0.2 s after the phase, the robot is upright and not fallen
    steps = []
    for kind, stance, swing, i0, i1 in plan["phase"]:
        if kind != "ss" or swing is None:
            continue
        t0, t1 = i0 * dt, i1 * dt
        k_sw = 0 if swing == "left" else 1
        sel = (t >= t0 + 0.1) & (t <= t1 - 0.1)
        if t[-1] < t1 + 0.4:
            steps.append(dict(swing=swing, t0=t0, t1=t1, ok=False, reason="run ended (fell) before touchdown"))
            continue
        # touchdown: the swing foot is loaded (> 2 N) for >= 0.1 s consecutively within [t1 - 0.15, t1 + 0.4]
        win = (t >= t1 - 0.15) & (t <= t1 + 0.4)
        ld = (log["fz"][:, k_sw] > 2.0) & win
        n_need = int(round(0.1 / (t[1] - t[0])))
        run = np.convolve(ld.astype(int), np.ones(n_need, int), "valid") >= n_need if ld.sum() >= n_need else np.array([False])
        loaded = bool(run.any())
        up = bool(log["tilt"][(t >= t0) & (t <= t1 + 0.4)].max() < TILT_OK_DEG)
        lifted = bool((log["fz"][sel, k_sw] < 1.0).any()) if sel.any() else False
        # zmp margin on the stance foot during the steady part of single support
        zm = log["zmp_margin"][sel]
        steps.append(dict(swing=swing, t0=t0, t1=t1, ok=bool(loaded and up and lifted), loaded=loaded, upright=up, foot_lifted=lifted,
                          min_zmp_margin_mm=float(np.nanmin(zm) * 1000) if sel.any() and np.isfinite(zm).any() else None,
                          min_com_margin_mm=float(np.nanmin(log["ssm"][sel]) * 1000) if sel.any() and np.isfinite(log["ssm"][sel]).any() else None))
    out["steps"] = steps
    n_ok = 0
    for s in steps:
        if s["ok"]:
            n_ok += 1
        else:
            break
    out["stable_steps"], out["planned_steps"] = n_ok, len(steps)
    bx = log["base"][:, 0]
    out["forward_m"] = float(bx[-1] - bx[0]) if len(bx) else 0.0
    out["lateral_drift_m"] = float(log["base"][-1, 1] - log["base"][0, 1]) if len(bx) else 0.0
    out["yaw_drift_deg"] = float(np.degrees(log["yaw"][-1])) if len(log["yaw"]) else 0.0
    out["planned_forward_m"] = float(plan["com_ref"][-1, 0] - plan["com_ref"][0, 0])
    # --- torque saturation: applied torque vs the actuator limit (stall) and commanded-vs-available
    sat = BL.torque_saturation_ratio(log["tau"], H.lim_t)
    cmd_over = (np.abs(log["cmd"]) > np.abs(log["avail"]) * 1.0001)
    out["torque_saturation"] = {n: dict(peak_ratio=float(sat["peak_ratio"][i]), fraction_at_limit=float(sat["fraction_saturated"][i]),
                                        cmd_exceeds_available_fraction=float(cmd_over[:, i].mean()), peak_nm=float(np.abs(log["tau"][:, i]).max()),
                                        limit_nm=float(H.lim_t[i]), actuator=H.U["robot"]["joints"][i]["motor"]) for i, n in enumerate(names)}
    out["worst_peak_ratio"] = float(sat["worst"])
    out["worst_joint"] = names[int(np.argmax(sat["peak_ratio"]))]
    # --- foot-ground forces
    W = H.total_mass * S.G
    fz = log["fz"]
    out["foot_force"] = dict(weight_n=float(W), peak_fz_n=[float(fz[:, 0].max()), float(fz[:, 1].max())], peak_fz_over_weight=float(fz.max() / W),
                             max_friction_utilisation=float(log["ftr"].max()), mu=0.8)
    # --- ZMP / COM margins over the whole run, and over single-support windows only
    zm, ssm = log["zmp_margin"], log["ssm"]
    out["zmp_margin_min_mm"] = float(np.nanmin(zm) * 1000) if np.isfinite(zm).any() else None
    out["com_margin_min_mm"] = float(np.nanmin(ssm) * 1000) if np.isfinite(ssm).any() else None
    ss_mask = np.zeros(len(t), bool)
    for kind, stance, swing, i0, i1 in plan["phase"]:
        if kind == "ss":
            ss_mask |= (t >= i0 * dt + 0.1) & (t <= i1 * dt - 0.1)
    out["zmp_margin_min_single_support_mm"] = float(np.nanmin(zm[ss_mask]) * 1000) if ss_mask.any() and np.isfinite(zm[ss_mask]).any() else None
    out["zmp_margin_p05_single_support_mm"] = float(np.nanpercentile(zm[ss_mask], 5) * 1000) if ss_mask.any() and np.isfinite(zm[ss_mask]).any() else None
    out["com_margin_min_single_support_mm"] = float(np.nanmin(ssm[ss_mask]) * 1000) if ss_mask.any() and np.isfinite(ssm[ss_mask]).any() else None
    return out


def verdict_walk(s, n_required):
    if s["fell"]:
        return f"FELL at t={s['t_fall']:.2f} s after {s['stable_steps']} stable step(s)"
    if s["stable_steps"] >= n_required and s["planned_steps"] >= n_required:
        return f"WALKS in simulation: {s['stable_steps']}/{s['planned_steps']} steps completed upright (max tilt {s['max_tilt_deg']:.1f} deg), forward {s['forward_m']*100:.1f} cm"
    return f"DID NOT WALK: only {s['stable_steps']}/{s['planned_steps']} stable steps"


def make_H(U, work, **kw):
    return S.Humanoid(U, work, **kw)


def run_walk(U, work, gait_kw, knee_deg=30.0, H_kw=None, run_kw=None, return_all=False):
    H = S.Humanoid(U, work, **(H_kw or {}))
    P = GT.Planner(H, knee_deg=knee_deg)
    plan = P.plan_walk(**gait_kw)
    log = RN.run_plan(H, plan, **(run_kw or {}))
    s = summarize(H, plan, log, "walk")
    return (s, H, plan, log) if return_all else s


def push_limit(U, work, direction, H_kw=None, knee_deg=30.0, dur=0.1, f_hi=40.0):
    """Largest horizontal push (N for `dur` s at the whole-body COM) after which the standing robot is still upright and loaded on both feet 3 s later.
    Bisection; the robot has NO balance feedback (position-held servos), so this is the passive/ankle-compliance limit."""
    H = S.Humanoid(U, work, **(H_kw or {}))
    P = GT.Planner(H, knee_deg=knee_deg)
    q, base, com, err = P.ready_pose()
    n = 400
    plan = dict(dt=0.01, t=np.arange(n) * 0.01, q=np.tile(q, (n, 1)), base=np.tile(base, (n, 1)), q_ready=q, base_ready=base)
    d = np.asarray(direction, float)

    def ok(F):
        log = RN.run_plan(H, plan, settle_s=0.0, ext_force=F * d, ext_window=(1.0, 1.0 + dur))
        end = log["t"] > log["t"][-1] - 0.5
        return (not log["fell"]) and log["tilt"][end].max() < 8.0 and (log["fz"][end] > 1.0).all()

    lo, hi = 0.0, f_hi
    if ok(hi):
        return dict(max_push_n=hi, impulse_ns=hi * dur, capped=True, com_height_m=float(com[2]))
    for _ in range(9):
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if ok(mid) else (lo, mid)
    return dict(max_push_n=lo, impulse_ns=lo * dur, capped=False, com_height_m=float(com[2]))


def rigid_tipping_impulse(mass, h, a):
    """Closed-form horizontal impulse (N.s, applied at the COM height) that just tips a RIGID body about a foot edge a metres from the COM
    projection: the body must rotate until its COM is above the edge; the kinetic energy needed is M g (sqrt(a^2+h^2) - h) after the impulse makes the
    COM move with v = J/M (the pivot absorbs the vertical part; for J applied at height h about the edge the angular impulse is J h, kinetic energy
    (J h)^2 / (2 I_edge) with I_edge = M (a^2 + h^2) for a point-mass body)."""
    Iedge = mass * (a * a + h * h)
    E = mass * S.G * (np.sqrt(a * a + h * h) - h)
    return float(np.sqrt(2 * E * Iedge) / h)
