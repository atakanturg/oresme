"""Gait / balance planning for the unified humanoid: LIPM preview-control CoM, swing-foot splines, IK with whole-body COM correction."""
from __future__ import annotations

import numpy as np

from oresme.tools import balance as BL

DT = 0.01


def smooth(u):
    """5th-order smoothstep 0..1."""
    u = np.clip(u, 0.0, 1.0)
    return u**3 * (10 - 15 * u + 6 * u**2)


class Planner:
    def __init__(self, H, knee_deg=30.0, pelvis_drop=None, dt=DT):
        self.H, self.dt = H, dt
        H.reset(np.zeros(len(H.names)))
        self.site0 = {s: H.d.site_xpos[H.m.site(f"{s}_foot_site").id].copy() for s in ("left", "right")}
        self.q_arm = np.zeros(len(H.names))
        self.pelvis_z = None
        self.set_ready(knee_deg, pelvis_drop)

    # --- ready posture: feet planted where they are, pelvis lowered so that the knees bend
    def set_ready(self, knee_deg, pelvis_drop):
        H = self.H
        z0 = H.z0
        if pelvis_drop is None:
            # leg is two links L1, L2 = 160 mm: lowering by dz with knee angle k  => dz = (L1+L2) - (L1 cos(k/2)+L2 cos(k/2)) ... use iteration on IK instead
            pelvis_drop = 0.320 * (1 - np.cos(np.radians(knee_deg) / 2)) * 1.0
        self.pelvis_z = z0 - pelvis_drop
        self.pelvis_drop = pelvis_drop

    def foot_target(self, side, dx=0.0, dy=0.0, dz=0.0):
        p = self.site0[side].copy()
        return p + np.array([dx, dy, dz])

    def solve_pose(self, feet, base_xy, q_prev, base_z=None, base_pitch=0.0):
        """feet: {side: world target of the sole-bottom-centre site}. Returns (q_full, err, base_pos)."""
        H = self.H
        bz = self.pelvis_z if base_z is None else base_z
        base = np.array([base_xy[0], base_xy[1], bz])
        q = q_prev.copy()
        e_max = 0.0
        for s in ("left", "right"):
            idx = H.leg[s]
            qs, err = H.ik_leg(s, feet[s], q[idx], base_pos=base)
            q[idx] = qs
            e_max = max(e_max, err)
        return q, e_max, base

    def ready_pose(self, com_xy_target=None):
        """Pelvis xy so that the whole-body COM sits above the midpoint of the feet (or com_xy_target)."""
        H = self.H
        feet = {s: self.site0[s] for s in ("left", "right")}
        tgt = (0.5 * (feet["left"][:2] + feet["right"][:2])) if com_xy_target is None else np.asarray(com_xy_target)
        q = np.zeros(len(H.names))
        # warm-start knees/hips so IK lands in the 'knee forward' branch
        for s in ("left", "right"):
            for k, i in enumerate(H.leg[s]):
                n = H.names[i]
                if "knee" in n:
                    q[i] = np.radians(40)
                if "hip_pitch" in n:
                    q[i] = -np.radians(20)
                if "ankle_pitch" in n:
                    q[i] = -np.radians(20) * -1
        base_xy = tgt.copy()
        for _ in range(8):
            q, err, base = self.solve_pose(feet, base_xy, q)
            com = H.kin_com(q, base)
            base_xy = base_xy + (tgt - com[:2])
        com = H.kin_com(q, base)
        return q, base, com, err

    # --- reference ZMP, footsteps, preview-control CoM and IK for a walk of n_steps steps
    def plan_walk(self, n_steps=6, step_len=0.03, t_init=1.0, t_shift=1.0, t_ss=0.7, t_ds=0.3, clearance=0.02, plant_depth=0.002, t_end=1.5,
                  first_leg="right", com_gain_iters=3, zmp_x_bias=0.0):
        """Timeline: t_init double support, t_shift (ZMP to the first stance foot), then n_steps x [single support t_ss + double support t_ds], then
        t_end back to the middle.  First step = step_len, middle steps = 2 step_len (the swing foot passes the stance foot), last step closes the stance.
        The ZMP reference sits at the stance sole centre; the CoM follows by LIPM preview control (zc = whole-body COM height of the ready pose); every
        sample is then solved by IK with the pelvis xy corrected so the WHOLE-BODY multibody COM (not the LIPM point) equals the preview CoM."""
        H, dt = self.H, self.dt
        q0, base0, com0, _ = self.ready_pose()
        zc = com0[2]
        feet0 = {s: self.site0[s].copy() for s in ("left", "right")}
        y_st = {s: feet0[s][1] for s in ("left", "right")}
        pos = {s: feet0[s][0] for s in ("left", "right")}
        sched, sw = [], first_leg
        for k in range(n_steps):
            other = "left" if sw == "right" else "right"
            x_to = pos[other] if k == n_steps - 1 else (pos[sw] + step_len if k == 0 else pos[sw] + 2 * step_len)
            sched.append((sw, pos[sw], x_to))
            pos[sw] = x_to
            sw = other
        first_stance = "left" if first_leg == "right" else "right"
        tl = [("ds", t_init, None, None, None), ("shift", t_shift, first_stance, None, None)]
        for k, (swing, xa, xb) in enumerate(sched):
            stance = "left" if swing == "right" else "right"
            tl.append(("ss", t_ss, stance, swing, (xa, xb)))
            tl.append(("ds2", t_ds, stance, ("left" if stance == "right" else "right") if k < len(sched) - 1 else None, None))
        tl.append(("centre", t_end, None, None, None))
        N = int(round(sum(s[1] for s in tl) / dt))
        zmp = np.zeros((N, 2))
        fx = {s: np.full(N, feet0[s][0]) for s in ("left", "right")}
        fz = {s: np.zeros(N) for s in ("left", "right")}
        mid = 0.5 * (feet0["left"][:2] + feet0["right"][:2])
        zmp_pt = lambda s, xf: np.array([xf + zmp_x_bias, y_st[s]])
        cur_x = {s: feet0[s][0] for s in ("left", "right")}      # x of each foot as of the current segment
        z_prev, k0, phase = mid.copy(), 0, []
        for kind, dur, stance, swing, info in tl:
            n = int(round(dur / dt))
            sl = slice(k0, min(N, k0 + n))
            uu = (np.arange(sl.stop - sl.start) + 1) / n
            for s in ("left", "right"):
                fx[s][sl] = cur_x[s]
            if kind == "ds":
                zmp[sl] = mid
            elif kind == "shift":
                zmp[sl] = z_prev + (zmp_pt(stance, cur_x[stance]) - z_prev) * smooth(uu)[:, None]
            elif kind == "ss":
                zmp[sl] = zmp_pt(stance, cur_x[stance])
                xa, xb = info
                fx[swing][sl] = xa + (xb - xa) * smooth(uu)
                fz[swing][sl] = clearance * np.sin(np.pi * uu) ** 2          # zero vertical velocity at lift-off and touchdown
                cur_x[swing] = xb
            elif kind == "ds2":
                a = zmp_pt(stance, cur_x[stance])
                if swing is None:
                    b = 0.5 * np.array([cur_x["left"] + cur_x["right"] + 2 * zmp_x_bias, y_st["left"] + y_st["right"]])
                else:
                    # weight moves to the foot that just landed: that is the NEXT stance foot = the current swing foot, i.e. `swing` here names the next stance
                    b = zmp_pt("left" if stance == "right" else "right", cur_x["left" if stance == "right" else "right"])
                zmp[sl] = a + (b - a) * smooth(uu)[:, None]
            elif kind == "centre":
                b = 0.5 * np.array([cur_x["left"] + cur_x["right"] + 2 * zmp_x_bias, y_st["left"] + y_st["right"]])
                zmp[sl] = z_prev + (b - z_prev) * smooth(uu)[:, None]
            z_prev = zmp[sl.stop - 1] if sl.stop > sl.start else z_prev
            phase.append((kind, stance, swing, sl.start, sl.stop))
            k0 += n
        t = np.arange(N) * dt
        cx = BL.preview_com(zmp[:, 0], dt, zc, x0=com0[0])
        cy = BL.preview_com(zmp[:, 1], dt, zc, x0=com0[1])
        com_ref = np.stack([cx["x"], cy["x"]], 1)
        Q = np.zeros((N, len(H.names)))
        com_act, base_hist = np.zeros((N, 3)), np.zeros((N, 3))
        q, base_xy, maxerr = q0.copy(), base0[:2].copy(), 0.0
        for i in range(N):
            feet = {s: np.array([fx[s][i], feet0[s][1], feet0[s][2] + fz[s][i] - plant_depth * (1.0 - min(1.0, fz[s][i] / 0.004))]) for s in ("left", "right")}
            for _ in range(com_gain_iters):
                q, err, base = self.solve_pose(feet, base_xy, q)
                base_xy = base_xy + (com_ref[i] - H.kin_com(q, base)[:2])
            q, err, base = self.solve_pose(feet, base_xy, q)
            maxerr = max(maxerr, err)
            Q[i], com_act[i], base_hist[i] = q, H.kin_com(q, base), base
        return dict(t=t, q=Q, com_ref=com_ref, zmp_ref=zmp, com_plan=com_act, base=base_hist, fx=fx, fz=fz, feet0=feet0, zc=zc, phase=phase,
                    ik_err_max=maxerr, sched=sched, dt=dt, q_ready=q0, base_ready=base0, com_ready=com0, tl=tl)
