"""Joint-space trajectories (trapezoid / S-curve, point-to-point and via-point) that respect velocity, acceleration (and jerk) limits, and a
collision check of the swept path with the same OCC boolean machinery the motion sweeps use (mechanism._pair_stats).
Joint values are in the harness units (deg | mm); times in s.

Profiles (rest-to-rest, exact):
  trapezoid: T = D/v + v/a  (v reached) or T = 2 sqrt(D/a) (triangular)
  scurve  : 7-segment jerk-limited; peak velocity found by bisection so the distance matches exactly
Multi-joint moves are synchronised: ONE normalised profile on unit distance whose limits are the tightest of |D_j|-scaled limits, so every joint
respects its own limits and all arrive together.
Via points: mode 'stop' = rest at every via (concatenated PTP); mode 'blend' = clamped cubic spline through the vias traversed with an S-curve
time law whose limits are chosen conservatively so |qd|<=vmax, |qdd|<=amax hold along the whole path (the path passes through every via exactly)."""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np


class TrajError(ValueError):
    pass


# ------------------------------------------------------------------ 1-D rest-to-rest profiles
@dataclass
class Profile1D:
    """Piecewise-constant-jerk profile: segment durations `dt` with jerks `jk`; evaluate analytically."""
    dt: list
    jk: list
    D: float
    kind: str
    a0: list | None = None          # optional acceleration at the start of each segment (trapezoid: acceleration steps)
    T: float = field(init=False)

    def __post_init__(self):
        self.T = float(sum(self.dt))
        self._knots = []
        s = v = a = 0.0
        t = 0.0
        for i, (d, j) in enumerate(zip(self.dt, self.jk)):
            if self.a0 is not None:
                a = self.a0[i]
            self._knots.append((t, s, v, a, j))
            s += v * d + a * d * d / 2 + j * d ** 3 / 6
            v += a * d + j * d * d / 2
            a += j * d
            t += d
        self.end = (s, v, a)

    def at(self, t):
        """(s, v, a) at time t (clamped to [0, T])."""
        t = min(max(t, 0.0), self.T)
        for (t0, s, v, a, j), d in zip(reversed(self._knots), reversed(self.dt)):
            if t >= t0 - 1e-15:
                x = t - t0
                return s + v * x + a * x * x / 2 + j * x ** 3 / 6, v + a * x + j * x * x / 2, a + j * x
        return 0.0, 0.0, 0.0


def trapezoid(D, vmax, amax):
    """Rest-to-rest trapezoidal velocity profile for distance D > 0."""
    if D <= 0:
        return Profile1D([0.0], [0.0], 0.0, "trapezoid", [0.0])
    if vmax * vmax / amax >= D:          # triangular
        ta = math.sqrt(D / amax)
        return Profile1D([ta, ta], [0.0, 0.0], D, "trapezoid", [amax, -amax])
    ta = vmax / amax
    tc = (D - vmax * ta) / vmax
    return Profile1D([ta, tc, ta], [0.0, 0.0, 0.0], D, "trapezoid", [amax, 0.0, -amax])


def _scurve_shape(vpk, amax, jmax):
    """(Tj, Ta_flat, Tacc) of the accel phase reaching peak velocity vpk (rest start) under amax/jmax."""
    if vpk * jmax >= amax * amax:
        Tj = amax / jmax
        Tflat = vpk / amax - Tj
    else:
        Tj = math.sqrt(vpk / jmax)
        Tflat = 0.0
    return Tj, Tflat


def scurve(D, vmax, amax, jmax):
    """Rest-to-rest 7-segment S-curve for distance D > 0 under velocity/accel/jerk limits (limits that cannot be reached are not used)."""
    if D <= 0:
        return Profile1D([0.0], [0.0], 0.0, "scurve")
    dist = lambda vp: vp * (2 * _scurve_shape(vp, amax, jmax)[0] + _scurve_shape(vp, amax, jmax)[1])   # noqa: E731  accel+decel distance
    if dist(vmax) <= D:
        vp, tv = vmax, (D - dist(vmax)) / vmax
    else:
        lo, hi = 0.0, vmax
        for _ in range(200):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if dist(mid) < D else (lo, mid)
        vp, tv = (lo + hi) / 2, 0.0
    Tj, Tf = _scurve_shape(vp, amax, jmax)
    j = jmax
    return Profile1D([Tj, Tf, Tj, tv, Tj, Tf, Tj], [j, 0, -j, 0, -j, 0, j], D, "scurve")


# ------------------------------------------------------------------ multi-joint trajectories
@dataclass
class Trajectory:
    t: np.ndarray
    q: np.ndarray            # (N, n) deg | mm
    qd: np.ndarray
    qdd: np.ndarray
    names: list
    via_t: list              # time at each waypoint
    info: dict = field(default_factory=dict)

    def peaks(self):
        return {"qd": np.abs(self.qd).max(0), "qdd": np.abs(self.qdd).max(0)}

    def at(self, t):
        return {n: float(np.interp(t, self.t, self.q[:, i])) for i, n in enumerate(self.names)}


def _limit_vec(lim, names, key, default):
    if isinstance(lim, dict):
        return np.array([float((lim.get(n) or {}).get(key, default) if isinstance(lim.get(n), dict) else lim.get(key, default)) for n in names])
    return np.full(len(names), float(default))


def _norm_profile(D_vec, vmax, amax, jmax, profile):
    """Unit-distance profile whose limits are the tightest over joints (D_vec = |q1 - q0| per joint)."""
    big = np.abs(D_vec) > 1e-12
    if not big.any():
        return None
    vn = float(np.min(vmax[big] / np.abs(D_vec[big])))
    an = float(np.min(amax[big] / np.abs(D_vec[big])))
    if profile == "scurve":
        jn = float(np.min(jmax[big] / np.abs(D_vec[big])))
        return scurve(1.0, vn, an, jn)
    return trapezoid(1.0, vn, an)


def ptp(q0, q1, vmax, amax, jmax=None, profile="trapezoid", dt=0.002, names=None):
    """Synchronised point-to-point move. q0/q1 dict or array (deg|mm); vmax/amax/jmax: scalar, array or {joint: scalar} in deg/s, deg/s2, deg/s3."""
    names = names or (list(q0) if isinstance(q0, dict) else [f"q{i}" for i in range(len(q0))])
    a0 = np.array([q0[n] for n in names], float) if isinstance(q0, dict) else np.asarray(q0, float)
    a1 = np.array([q1[n] for n in names], float) if isinstance(q1, dict) else np.asarray(q1, float)
    vm, am = (_vec(vmax, names), _vec(amax, names))
    jm = _vec(jmax, names) if jmax is not None else am * 10.0      # default jerk limit = 10 x amax per second
    if profile == "scurve" and jm is None:
        raise TrajError("scurve needs jmax")
    D = a1 - a0
    P = _norm_profile(D, vm, am, jm, profile)
    if P is None:
        return Trajectory(np.array([0.0]), a0[None], np.zeros((1, len(names))), np.zeros((1, len(names))), names, [0.0, 0.0])
    n = max(2, int(math.ceil(P.T / dt)) + 1)
    t = np.linspace(0, P.T, n)
    sva = np.array([P.at(x) for x in t])
    return Trajectory(t, a0 + np.outer(sva[:, 0], D), np.outer(sva[:, 1], D), np.outer(sva[:, 2], D), names, [0.0, P.T], {"profile": profile, "duration": P.T})


def _vec(x, names):
    if isinstance(x, dict):
        return np.array([float(x[n]) for n in names])
    if np.isscalar(x):
        return np.full(len(names), float(x))
    return np.asarray(x, float)


def via(points, vmax, amax, jmax=None, mode="stop", profile="scurve", dt=0.002, names=None):
    """Trajectory through waypoints (list of dict/array, deg|mm). mode 'stop': rest at each via; 'blend': smooth pass-through (see module doc)."""
    names = names or (list(points[0]) if isinstance(points[0], dict) else [f"q{i}" for i in range(len(points[0]))])
    P = np.array([[p[n] for n in names] for p in points], float) if isinstance(points[0], dict) else np.asarray(points, float)
    vm, am = _vec(vmax, names), _vec(amax, names)
    jm = _vec(jmax, names) if jmax is not None else None
    if mode == "stop":
        segs, t_off, via_t = [], 0.0, [0.0]
        for a, b in zip(P, P[1:]):
            s = ptp(a, b, vm, am, jm if jm is not None else am * 10, profile, dt, names)
            segs.append((s, t_off)); t_off += s.t[-1]; via_t.append(t_off)
        t = np.concatenate([s.t[(1 if k else 0):] + o for k, (s, o) in enumerate(segs)]) if segs else np.array([0.0])
        cat = lambda f: np.vstack([f(s)[(1 if k else 0):] for k, (s, _) in enumerate(segs)])   # noqa: E731
        return Trajectory(t, cat(lambda s: s.q), cat(lambda s: s.qd), cat(lambda s: s.qdd), names, via_t, {"mode": "stop", "profile": profile, "duration": t_off})
    if mode != "blend":
        raise TrajError("mode must be 'stop' or 'blend'")
    from scipy.interpolate import CubicSpline
    if len(P) < 3:
        return via(points, vmax, amax, jmax, "stop", profile, dt, names)
    sc = 1.0 / vm          # chord-length parameter in limit-scaled joint space, normalised to [0, 1]
    u = np.concatenate([[0], np.cumsum(np.linalg.norm((P[1:] - P[:-1]) * sc, axis=1))])
    u = u / u[-1]
    cs = CubicSpline(u, P, bc_type="clamped")
    N = 4000
    uu = np.linspace(0, 1, N + 1)
    d1, d2 = cs(uu, 1), cs(uu, 2)
    amx = 0.98 * am
    # time-optimal scaling z(u) = (du/dt)^2 under |qd| <= vmax, |qdd| <= amax (forward/backward integration; acceleration-limited, NOT jerk-limited)
    zmax = np.min((vm / np.maximum(np.abs(d1), 1e-12)) ** 2, axis=1)
    zmax = np.minimum(zmax, 0.5 * np.min(amx / np.maximum(np.abs(d2), 1e-12), axis=1) ** 1)       # keeps the acceleration interval non-empty
    def zrange(z, i):
        lo, hi = -np.inf, np.inf
        for j in range(len(vm)):
            c1, c2 = d1[i, j], d2[i, j]
            if abs(c1) < 1e-12:
                continue
            a_, b_ = 2 * (-amx[j] - c2 * z) / c1, 2 * (amx[j] - c2 * z) / c1
            lo, hi = max(lo, min(a_, b_)), min(hi, max(a_, b_))
        return lo, hi
    du = 1.0 / N
    zf = np.zeros(N + 1)
    for i in range(N):
        lo, hi = zrange(zf[i], i)
        zf[i + 1] = min(zmax[i + 1], max(zf[i] + max(hi, lo) * du, 0.0))
    zb = np.zeros(N + 1)
    zb[N] = 0.0
    for i in range(N, 0, -1):
        lo, hi = zrange(zb[i], i)
        zb[i - 1] = min(zf[i - 1], zmax[i - 1], max(zb[i] - min(lo, hi) * du, 0.0))
    z = np.minimum(zf, zb)
    zm = np.maximum(0.5 * (z[:-1] + z[1:]), 1e-12)
    dtau = du / np.sqrt(zm)
    tt = np.concatenate([[0], np.cumsum(dtau)])
    Tt = float(tt[-1])
    n = max(2, int(math.ceil(Tt / dt)) + 1)
    t = np.linspace(0, Tt, n)
    s_ = np.interp(t, tt, uu)
    zs = np.interp(s_, uu, z)
    zp = np.gradient(z, uu)
    zps = np.interp(s_, uu, zp)
    sd = np.sqrt(np.maximum(zs, 0))
    q = cs(s_)
    qd = cs(s_, 1) * sd[:, None]
    qdd = cs(s_, 2) * zs[:, None] + cs(s_, 1) * (0.5 * zps)[:, None]
    via_t = [float(np.interp(uk, s_, t)) for uk in u]
    prof = type("P", (), {"T": Tt})()
    return Trajectory(t, q, qd, qdd, names, via_t, {"mode": "blend", "profile": "topp-accel-limited", "duration": Tt, "u_via": u.tolist()})


def check_limits(tr, vmax, amax, jmax=None, q_lo=None, q_hi=None, tol=1e-6):
    """Largest violation ratios (peak / limit) per quantity; ok if all <= 1 + tol."""
    vm, am = _vec(vmax, tr.names), _vec(amax, tr.names)
    out = {"v": float((np.abs(tr.qd).max(0) / vm).max()), "a": float((np.abs(tr.qdd).max(0) / am).max())}
    if jmax is not None and len(tr.t) > 2:
        jerk = np.diff(tr.qdd, axis=0) / np.diff(tr.t)[:, None]
        out["j"] = float((np.abs(jerk).max(0) / _vec(jmax, tr.names)).max())
    if q_lo is not None:
        out["q"] = float(max(0.0, (np.asarray(q_lo) - tr.q).max(), (tr.q - np.asarray(q_hi)).max()))
    out["ok"] = all(out[k] <= 1 + tol for k in ("v", "a", "j") if k in out) and out.get("q", 0.0) <= tol
    return out


# ------------------------------------------------------------------ collision-checked path
class PathChecker:
    """Interference / clearance of CAD solids moved along joint-space paths.
    links: {label: [OCC solids]} in the NEUTRAL (modelled) pose; pose_fn(q dict) -> {label: 4x4 world transform of that label's body at q relative
    to the neutral pose (mm)}; body_of: {label: body name} (labels with the same body never collide with each other; bodies listed in
    `fixed` never move). Interference is compared with the neutral-pose interference of the same pair (static overlaps such as pin-in-bore are
    not collisions): a pair collides when vol > baseline + tol_mm3."""

    def __init__(self, links, pose_fn, body_of=None, fixed=(), tol_mm3=0.5, ignore_pairs=(), q_ref=None):
        self.links, self.pose_fn, self.tol = links, pose_fn, tol_mm3
        self.body = body_of or {l: l for l in links}
        self.fixed = set(fixed)
        self.ignore = {frozenset(p) for p in ignore_pairs}
        self.q_ref = q_ref or {}
        self.pairs = [(a, b) for i, a in enumerate(sorted(links)) for b in sorted(links)[i + 1:]
                      if self.body[a] != self.body[b] and not (self.body[a] in self.fixed and self.body[b] in self.fixed) and frozenset((a, b)) not in self.ignore]
        self.base = {p: v for p, (v, _g) in self._stats(self.q_ref, gaps=False).items()}

    def _moved(self, q):
        from .mechanism import _loc
        T = self.pose_fn(q)
        return {l: [s.moved(_loc(T[l])) for s in ss] for l, ss in self.links.items()}

    def _stats(self, q, gaps=True, cap=None):
        from .mechanism import _pair_stats
        mv = self._moved(q)
        out = {}
        for a, b in self.pairs:
            if not gaps and cap is None:
                v, g = _pair_stats_fast(mv[a], mv[b])
            else:
                if cap is not None and _bbox_gap(mv[a], mv[b]) > cap:
                    out[(a, b)] = (0.0, float("inf")); continue
                v, g = _pair_stats(mv[a], mv[b])
            out[(a, b)] = (v, g)
        return out

    def collisions(self, q):
        """[(pair, interference mm3, excess over baseline)] of pairs above tolerance at q."""
        res = []
        for p, (v, _g) in self._stats(q, gaps=False).items():
            if v > self.base.get(p, 0.0) + self.tol:
                res.append((p, v, v - self.base.get(p, 0.0)))
        return res

    def min_clearance(self, q, cap=1e9):
        """Smallest gap (mm) over pairs involving a fixed body (0 if touching/interfering); inf if none within `cap`."""
        best, who = float("inf"), None
        for p, (v, g) in self._stats(q, gaps=True, cap=cap).items():
            if not (self.body[p[0]] in self.fixed or self.body[p[1]] in self.fixed):
                continue
            g = 0.0 if v > self.base.get(p, 0.0) + self.tol else g
            if g < best:
                best, who = g, p
        return best, who


def _bbox_gap(A, B):
    lo = np.full(3, np.inf); hi = np.full(3, -np.inf)
    la, ha, lb, hb = lo.copy(), hi.copy(), lo.copy(), hi.copy()
    for s in A:
        b = s.bounding_box(); la = np.minimum(la, [b.min.X, b.min.Y, b.min.Z]); ha = np.maximum(ha, [b.max.X, b.max.Y, b.max.Z])
    for s in B:
        b = s.bounding_box(); lb = np.minimum(lb, [b.min.X, b.min.Y, b.min.Z]); hb = np.maximum(hb, [b.max.X, b.max.Y, b.max.Z])
    d = np.maximum(np.maximum(la - hb, lb - ha), 0)
    return float(np.linalg.norm(d))


def _pair_stats_fast(A, B):
    """Interference volume only (bbox-rejected pairs skip OCC)."""
    inter = 0.0
    for a in A:
        for b in B:
            ba, bb = a.bounding_box(), b.bounding_box()
            if (ba.max.X < bb.min.X or bb.max.X < ba.min.X or ba.max.Y < bb.min.Y or bb.max.Y < ba.min.Y or ba.max.Z < bb.min.Z or bb.max.Z < ba.min.Z):
                continue
            try:
                inter += float(sum(x.volume for x in a.intersect(b)))
            except Exception:
                pass
    return inter, float("nan")


def check_path(checker, waypoints, names, max_step=2.0, limits=None, refine=10):
    """Collision/limit verdict of the straight joint-space segments through `waypoints` (list of dict). Samples each segment so no joint moves more than
    max_step (deg|mm) between checks. Returns {'verdict': 'clear'|'collision'|'limit', 'first_pose': q dict, 'path_s': fraction of the full path,
    'pair': (a, b), 'interference_mm3', 'samples'}. The first colliding pose is bisected to ~max_step / 2**refine."""
    P = np.array([[w[n] for n in names] for w in waypoints], float)
    seglen = [np.abs(b - a).max() for a, b in zip(P, P[1:])]
    total = sum(seglen) or 1.0
    done, prev, count = 0.0, None, 0
    for si, (a, b) in enumerate(zip(P, P[1:])):
        n = max(1, int(math.ceil(seglen[si] / max_step)))
        for k in range(0 if si == 0 else 1, n + 1):
            f = k / n
            x = a + (b - a) * f
            q = dict(zip(names, x.tolist()))
            count += 1
            if limits:
                for nm, v in q.items():
                    lo, hi = limits.get(nm, (-1e18, 1e18))
                    if v < lo - 1e-9 or v > hi + 1e-9:
                        return {"verdict": "limit", "first_pose": q, "path_s": (done + f * seglen[si]) / total, "pair": None, "interference_mm3": 0.0, "samples": count, "joint": nm}
            col = checker.collisions(q)
            if col:
                lo_x = prev if prev is not None else a
                hi_x = x
                if prev is not None:
                    l, h = 0.0, 1.0
                    for _ in range(refine):
                        mid = (l + h) / 2
                        xm = lo_x + (hi_x - lo_x) * mid
                        if checker.collisions(dict(zip(names, xm.tolist()))):
                            h = mid
                        else:
                            l = mid
                    x = lo_x + (hi_x - lo_x) * h
                    q = dict(zip(names, x.tolist()))
                    col = checker.collisions(q) or col
                pr, v, _ex = max(col, key=lambda c: c[2])
                frac = (done + (np.abs(x - a).max() if si >= 0 else 0.0)) / total
                return {"verdict": "collision", "first_pose": q, "path_s": float(min(frac, 1.0)), "pair": pr, "interference_mm3": float(v), "samples": count}
            prev = x
        done += seglen[si]
    return {"verdict": "clear", "first_pose": None, "path_s": 1.0, "pair": None, "interference_mm3": 0.0, "samples": count}


def check_trajectory(checker, tr, limits=None, max_step=2.0):
    """check_path along a Trajectory (its via waypoints define the straight joint-space segments; a blended spline is sampled at its own points).
    Adds 't_s' of the first colliding pose."""
    if tr.info.get("mode") == "blend":
        idx = np.unique(np.linspace(0, len(tr.t) - 1, max(2, int(np.abs(np.diff(tr.q, axis=0)).sum(0).max() / max_step) + 2)).astype(int))
        wps = [dict(zip(tr.names, tr.q[i].tolist())) for i in idx]
    else:
        wps = [tr.at(t) for t in tr.via_t]
    res = check_path(checker, wps, tr.names, max_step, limits)
    if res["first_pose"] is not None:
        d = np.abs(tr.q - np.array([res["first_pose"][n] for n in tr.names])).max(1)
        res["t_s"] = float(tr.t[int(np.argmin(d))])
    return res


# ------------------------------------------------------------------ adaptors
def mech_checker(m, links, tol_mm3=0.5, ignore_pairs=()):
    """PathChecker for a validated MECH (mechanism.py) and its labelled STEP solids (`mechanism.load_links`). Closed loops are re-solved along the
    path by continuation from the previous pose. q = {independent joint: deg|mm}; the world body is fixed."""
    from . import mechanism as mc
    last = {"g": {}}

    def pose_fn(q):
        qq = dict(q)
        if m["loops"]:
            drive = m["drive"]["joint"]
            sol, ok = mc.solve(m, qq[drive], {**last["g"], **qq})
            if not ok:
                raise TrajError("loop does not close at this pose")
            last["g"] = sol; qq = sol
        T = mc.poses(m, qq)
        return {l: T[mc.link_of(m, l)] for l in links}
    return PathChecker(links, pose_fn, {l: mc.link_of(m, l) for l in links}, ("world",), tol_mm3, ignore_pairs, q_ref={})


def robot_checker(r, step, tol_mm3=0.5, ignore_pairs=()):
    """PathChecker for a robot description whose links carry {'solid': index} (STEP solids at the neutral pose) and optional r['fixtures'] =
    [{'name', 'solid'}] (static obstacles). Adjacent links usually overlap at the joint: that baseline overlap is not a collision."""
    from build123d import import_step
    from . import robot as rb
    solids = import_step(str(step)).solids()
    links = {l["name"]: [solids[int(l["solid"])]] for l in r["links"] if "solid" in l}
    for f in r.get("fixtures", []):
        links[f["name"]] = [solids[int(f["solid"])]]
    fixed = {f["name"] for f in r.get("fixtures", [])} | {rb._root(r)}
    T0 = rb.fk(r, {})["link"]
    inv0 = {k: np.linalg.inv(v) for k, v in T0.items()}

    def pose_fn(q):
        Tq = rb.fk(r, q)["link"]
        out = {}
        for l in links:
            if l in Tq:
                M = Tq[l] @ inv0[l]; M = M.copy(); M[:3, 3] *= 1000.0
            else:
                M = np.eye(4)
            out[l] = M
        return out
    return PathChecker(links, pose_fn, {l: l for l in links}, fixed, tol_mm3, ignore_pairs, q_ref={})
