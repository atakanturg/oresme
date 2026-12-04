"""Balance / contact metrics for legged robots: support polygon, static stability margin, ZMP (centre of pressure) and its margin,
actuator torque saturation, linear-inverted-pendulum (LIPM) helpers and Kajita preview control.  Pure numpy; SI units (m, N, N.m).
Everything here is CALCULATED from the given geometry/forces; whether a simulation is a faithful model of a real robot is not decided here."""
from __future__ import annotations

import numpy as np

G = 9.80665


def convex_hull(points) -> np.ndarray:
    """Counter-clockwise convex hull (Andrew monotone chain) of 2-D points, collinear points dropped."""
    pts = sorted({(float(p[0]), float(p[1])) for p in points})
    if len(pts) <= 2:
        return np.array(pts)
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


def signed_margin(point, polygon) -> float:
    """Signed distance from `point` to the boundary of a CONVEX polygon (vertices counter-clockwise): positive inside (distance to the nearest edge),
    negative outside (minus the distance to the polygon)."""
    P = np.asarray(polygon, float)
    p = np.asarray(point, float)
    if len(P) == 0:
        return float("-inf")
    if len(P) == 1:
        return -float(np.linalg.norm(p - P[0]))
    d_edge, inside = [], True
    for a, b in zip(P, np.roll(P, -1, axis=0)):
        e = b - a
        L = np.linalg.norm(e)
        if L < 1e-15:
            continue
        t = np.clip(np.dot(p - a, e) / L**2, 0.0, 1.0)
        d_edge.append(float(np.linalg.norm(p - (a + t * e))))
        if len(P) > 2 and e[0] * (p[1] - a[1]) - e[1] * (p[0] - a[0]) < 0:
            inside = False
    dmin = min(d_edge)
    return dmin if inside and len(P) > 2 else -dmin


def static_stability_margin(com_xy, foot_points) -> float:
    """Distance (m) from the COM's ground projection to the edge of the support polygon (convex hull of all ground-contact points); negative = the
    COM projection lies outside, i.e. the pose is not statically stable.  (Also named 'tip-over margin' in the literature.)"""
    return signed_margin(com_xy, convex_hull(foot_points))


def center_of_pressure(forces_z, points_xy):
    """Centre of pressure / ZMP on flat ground from vertical contact forces at contact points: sum(Fz p)/sum(Fz).  None if no load."""
    F = np.asarray(forces_z, float)
    s = F.sum()
    if s <= 1e-9:
        return None
    return (F[:, None] * np.asarray(points_xy, float)).sum(0) / s


def zmp_margin(zmp_xy, foot_points) -> float:
    """Signed distance (m) of the ZMP to the edge of the support polygon (positive inside).  < 0 means the ZMP left the polygon: no consistent
    contact wrench exists and the foot rotates (the ZMP computed from real contact forces is always inside; use the dynamics-implied ZMP then)."""
    return signed_margin(zmp_xy, convex_hull(foot_points))


def lipm_zmp(x, xdd, zc, g=G):
    """ZMP of a linear inverted pendulum at constant height zc: p = x - zc/g * xdd."""
    return np.asarray(x) - zc / g * np.asarray(xdd)


def lipm_step(x, v, p, zc, dt, g=G):
    """Exact one-step propagation of x'' = (g/zc)(x - p) with constant ZMP p over dt."""
    w = np.sqrt(g / zc)
    c, s = np.cosh(w * dt), np.sinh(w * dt)
    return (x - p) * c + v / w * s + p, (x - p) * w * s + v * c


def torque_saturation_ratio(tau, limit, threshold=0.98):
    """tau: (T, n) or (T,) applied torques; limit: (n,) or scalar.  Returns dict(peak_ratio=max|tau|/limit per joint, fraction_saturated=fraction of
    samples with |tau| >= threshold*limit per joint, worst=max peak ratio)."""
    t = np.abs(np.atleast_2d(np.asarray(tau, float).reshape(len(tau), -1)))
    lim = np.broadcast_to(np.asarray(limit, float), (t.shape[1],))
    peak = t.max(0) / lim
    frac = (t >= threshold * lim).mean(0)
    return dict(peak_ratio=peak, fraction_saturated=frac, worst=float(peak.max()))


def preview_gains(zc, dt, N, Qe=1.0, R=1e-6, g=G):
    """Kajita 2003 preview controller for the cart-table model with jerk input.  Returns (Ks, Kx, Gp, A, B, C)."""
    from scipy.linalg import solve_discrete_are
    A = np.array([[1, dt, dt**2 / 2], [0, 1, dt], [0, 0, 1.0]])
    B = np.array([[dt**3 / 6], [dt**2 / 2], [dt]])
    C = np.array([[1, 0, -zc / g]])
    Bt = np.vstack([C @ B, B])
    It = np.array([[1.0], [0], [0], [0]])
    Ft = np.vstack([C @ A, A])
    Ahat = np.hstack([It, Ft])
    Bhat = Bt
    Q = np.diag([Qe, 0, 0, 0.0])
    Pm = solve_discrete_are(Ahat, Bhat, Q, np.array([[R]]))
    Gm = np.linalg.solve(R + Bhat.T @ Pm @ Bhat, np.eye(1))
    K = (Gm @ Bhat.T @ Pm @ Ahat).ravel()
    Ks, Kx = K[0], K[1:]
    Ac = Ahat - Bhat @ K.reshape(1, -1)
    X = -Ac.T @ Pm @ It
    Gp = np.zeros(N)
    Gp[0] = -Ks
    for i in range(1, N):
        Gp[i] = -(Gm @ Bhat.T @ X).item()
        X = Ac.T @ X
    return Ks, Kx, Gp, A, B, C


def preview_com(zmp_ref, dt, zc, preview_s=1.6, x0=0.0, v0=0.0, g=G):
    """CoM trajectory x(t) (and velocity, acceleration, achieved ZMP) of a LIPM that tracks the sampled reference ZMP with preview control.
    zmp_ref is padded with its last value for the preview window.  Returns dict(x, v, a, zmp)."""
    N = int(round(preview_s / dt))
    Ks, Kx, Gp, A, B, C = preview_gains(zc, dt, N, g=g)
    ref = np.concatenate([np.asarray(zmp_ref, float), np.full(N, float(zmp_ref[-1]))])
    st = np.array([x0, v0, 0.0])
    e_sum = 0.0
    xs, vs, as_, ps = [], [], [], []
    for k in range(len(zmp_ref)):
        p = (C @ st).item()
        e_sum += p - ref[k]
        u = -Ks * e_sum - Kx @ st + Gp @ ref[k + 1:k + 1 + N]
        st = A @ st + (B * u).ravel()
        xs.append(st[0]); vs.append(st[1]); as_.append(st[2]); ps.append((C @ st).item())
    return dict(x=np.array(xs), v=np.array(vs), a=np.array(as_), zmp=np.array(ps))


def stance_metrics(com_xy_mm, foot_points_mm, axle_xy_mm=None) -> dict:
    """Hard-brief metrics in mm: stability_margin_mm (signed COM-to-support-polygon-edge distance, negative = tips over) and com_offset_mm (horizontal
    distance of the COM from the axle/reference point; default = centroid of the contact points). CALCULATED from the given geometry."""
    feet = np.asarray(foot_points_mm, float).reshape(-1, 2)
    com = np.asarray(com_xy_mm, float).reshape(2)
    ref = np.asarray(axle_xy_mm, float).reshape(2) if axle_xy_mm is not None else feet.mean(0)
    return {"stability_margin_mm": float(static_stability_margin(com, feet)), "com_offset_mm": float(np.linalg.norm(com - ref))}
