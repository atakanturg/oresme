"""Execute a joint-reference plan in MuJoCo with torque-limited servos; log contact forces / ZMP / torque saturation."""
from __future__ import annotations

import numpy as np

from oresme.tools import balance as BL


def run_plan(H, plan, settle_s=0.5, frame_cb=None, log_every=1, ext_force=None, ext_window=None, stop_on_fall=True, delay_steps=0):
    dt_plan = plan["dt"]
    t_plan = plan["t"]
    Q = plan["q"]
    n_sim = int(round((t_plan[-1] + settle_s) / H.ts))
    H.reset(plan["q"][0], z=plan["base"][0][2])
    H.d.qpos[0:2] = plan["base"][0][:2]
    import mujoco
    mujoco.mj_forward(H.m, H.d)
    n = len(H.names)
    log = dict(t=[], tau=[], avail=[], cmd=[], q=[], qref=[], com=[], zmp=[], zmp_margin=[], ssm=[], fz=[], base=[], tilt=[], contact=[], nsup=[], lipm_zmp=[], ftr=[], yaw=[], qd=[], cop_l=[], cop_r=[])
    com_prev, vel_prev = H.com(), np.zeros(3)
    fell, t_fall = False, None
    qbuf = [plan['q'][0]] * delay_steps
    for k in range(n_sim):
        t = k * H.ts
        i = min(int(t / dt_plan), len(t_plan) - 1)
        j = min(i + 1, len(t_plan) - 1)
        u = (t - t_plan[i]) / dt_plan if j > i else 0.0
        qref = Q[i] * (1 - u) + Q[j] * u if t <= t_plan[-1] else Q[-1]
        ext = None
        if ext_force is not None:
            on = ext_window is not None and ext_window[0] <= t < ext_window[1]
            F = np.asarray(ext_force, float) if on else np.zeros(3)
            r = H.com() - H.d.xipos[1]          # apply the push at the whole-body COM: extra torque about the base body's own COM
            ext = np.concatenate([F, np.cross(r, F)])
        if delay_steps:
            qbuf.append(qref)
            qref = qbuf.pop(0)
        tau, cmd, avail = H.step(qref, ext=ext)
        if k % log_every == 0:
            zmp, c = H.zmp()
            sup = [s for s in ("left", "right") if c[s]["Fz"] > 1.0]
            pts = np.vstack([H.sole_corners(s) for s in sup]) if sup else None
            com = H.com()
            com_xy = com[:2]
            ssm = BL.static_stability_margin(com_xy, pts) if pts is not None else float("nan")
            zm = BL.zmp_margin(zmp, pts) if (zmp is not None and pts is not None) else float("nan")
            quat = H.d.qpos[3:7]
            w, x, y, z = quat
            up = np.array([2 * (x * z + w * y), 2 * (y * z - w * x), 1 - 2 * (x * x + y * y)])
            tilt = float(np.degrees(np.arccos(np.clip(up[2], -1, 1))))
            log["t"].append(H.d.time); log["tau"].append(tau); log["avail"].append(avail); log["cmd"].append(cmd)
            log["q"].append(H.q()); log["qref"].append(qref); log["com"].append(com); log["zmp"].append(zmp if zmp is not None else np.array([np.nan, np.nan]))
            log["zmp_margin"].append(zm); log["ssm"].append(ssm); log["fz"].append((c["left"]["Fz"], c["right"]["Fz"]))
            log["ftr"].append([np.hypot(c[s]["Fx"], c[s]["Fy"]) / c[s]["Fz"] if c[s]["Fz"] > 1.0 else 0.0 for s in ("left", "right")])
            log["qd"].append(H.qd())
            log["yaw"].append(float(np.arctan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z))))
            log["cop_l"].append(c["left"]["cop"] or (np.nan, np.nan)); log["cop_r"].append(c["right"]["cop"] or (np.nan, np.nan))
            log["base"].append(H.d.qpos[:3].copy()); log["tilt"].append(tilt); log["nsup"].append(len(sup))
            if frame_cb is not None:
                frame_cb(H, k, t)
            if stop_on_fall and (H.d.qpos[2] < 0.6 * plan["base_ready"][2] or tilt > 45.0):
                fell, t_fall = True, H.d.time
                break
    out = {k: np.array(v) for k, v in log.items()}
    out["fell"], out["t_fall"] = fell, t_fall
    return out
