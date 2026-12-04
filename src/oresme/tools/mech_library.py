"""Closed-form kinematics of classic mechanism types (pure math, no CAD) + MECH builders for mechanism.py.
Angles in deg, lengths mm unless a name says otherwise. Every function here has an independent closed-form check in tests/test_mech_library.py.

Coupled-joint laws (used by mechanism.py joint type "coupled": {"law": {"kind": ..., "of": driver joint}}):
  geneva {n}          output angle of an n-slot external Geneva wheel (indexing, dwell between); driver = 0 is mid-index, value is relative to that pose
  scotch {crank_mm}   x = e sin(theta)   (scotch yoke / sine mechanism)
  cam    {program, lift, motion}   translating follower displacement s(theta)
  linear {terms:{joint: coef}, const}   Willis / differential relations (planet = sum coef_i q_i)
  rack   (joint type "rack": x_mm = pitch_radius * theta_rad)
Assumed (not modelled): rigid bodies, zero backlash/clearance, ideal involute/pin contact."""
from __future__ import annotations

import math

import numpy as np

# ------------------------------------------------------------------ cam-follower
RISE_LAWS = {
    "harmonic": (lambda u: (1 - math.cos(math.pi * u)) / 2, lambda u: math.pi / 2 * math.sin(math.pi * u), lambda u: math.pi ** 2 / 2 * math.cos(math.pi * u)),
    "cycloidal": (lambda u: u - math.sin(2 * math.pi * u) / (2 * math.pi), lambda u: 1 - math.cos(2 * math.pi * u), lambda u: 2 * math.pi * math.sin(2 * math.pi * u)),
    "poly345": (lambda u: 10 * u ** 3 - 15 * u ** 4 + 6 * u ** 5, lambda u: 30 * u ** 2 - 60 * u ** 3 + 30 * u ** 4, lambda u: 60 * u - 180 * u ** 2 + 120 * u ** 3),
}
DEFAULT_PROGRAM = [("rise", 120.0), ("dwell", 60.0), ("fall", 120.0), ("dwell", 60.0)]


def _program(program):
    prog = [(str(k), float(b)) for k, b in (program or DEFAULT_PROGRAM)]
    if abs(sum(b for _, b in prog) - 360.0) > 1e-6 or any(k not in ("rise", "fall", "dwell") or b <= 0 for k, b in prog):
        raise ValueError("cam program: segments (rise|fall|dwell, deg) > 0 summing to 360")
    return prog


def cam_follower(theta_deg, lift, program=None, motion="cycloidal"):
    """(s mm, ds/dtheta mm/rad, d2s/dtheta2 mm/rad2) of the follower at cam angle theta. Dwell after a rise sits at `lift`, after a fall at 0."""
    if motion not in RISE_LAWS:
        raise ValueError(f"cam motion must be one of {sorted(RISE_LAWS)}")
    S, D, DD = RISE_LAWS[motion]
    th = float(theta_deg) % 360.0
    lvl, a = 0.0, 0.0
    for kind, beta in _program(program):
        if th < a + beta or (a + beta >= 360.0 - 1e-12):
            u, bb = (th - a) / beta, math.radians(beta)
            if kind == "dwell":
                return lvl, 0.0, 0.0
            sg = 1.0 if kind == "rise" else -1.0
            base = 0.0 if kind == "rise" else lift
            return base + sg * lift * S(u), sg * lift * D(u) / bb, sg * lift * DD(u) / bb ** 2
        lvl = lift if kind == "rise" else 0.0 if kind == "fall" else lvl
        a += beta
    return 0.0, 0.0, 0.0


def cam_pressure_angle(theta_deg, lift, base_radius, roller_radius=0.0, offset=0.0, program=None, motion="cycloidal"):
    """Pressure angle (deg, >= 0) of a translating roller/knife-edge follower: tan(phi) = |ds/dtheta - e| / (s + sqrt(Rp^2 - e^2)),
    Rp = base_radius + roller_radius (prime circle). Valid at rise/fall AND dwell (ds/dtheta = 0 -> phi = atan(|e|/(s+s0)))."""
    s, ds, _ = cam_follower(theta_deg, lift, program, motion)
    Rp = base_radius + roller_radius
    if abs(offset) >= Rp:
        raise ValueError("offset must be smaller than the prime circle radius")
    s0 = math.sqrt(Rp ** 2 - offset ** 2)
    return math.degrees(math.atan2(abs(ds - offset), s + s0))


def cam_profile(lift, base_radius, roller_radius=0.0, offset=0.0, program=None, motion="cycloidal", n=720):
    """(pitch_curve (n,2), cam_surface (n,2)) in the CAM frame (cam rotates CCW; follower on +y at x=offset). Surface = pitch curve offset
    inward by the roller radius along the pitch-curve normal."""
    Rp = base_radius + roller_radius
    s0 = math.sqrt(Rp ** 2 - offset ** 2)
    P, C = [], []
    for k in range(n):
        th = 360.0 * k / n
        s, ds, _ = cam_follower(th, lift, program, motion)
        p = np.array([offset, s0 + s])
        nrm = np.array([-(ds - offset), s0 + s]); nrm /= np.linalg.norm(nrm)
        R = np.array([[math.cos(math.radians(th)), math.sin(math.radians(th))], [-math.sin(math.radians(th)), math.cos(math.radians(th))]])   # R(-theta)
        P.append(R @ p); C.append(R @ (p - roller_radius * nrm))
    return np.array(P), np.array(C)


def cam_min_curvature_radius(lift, base_radius, roller_radius=0.0, offset=0.0, program=None, motion="cycloidal", n=3600):
    """Smallest radius of curvature (mm) of the physical cam surface where it is convex (undercut/pointing if <= 0). Numerical curvature of the
    dense pitch curve; surface radius = pitch radius - roller radius."""
    P, _ = cam_profile(lift, base_radius, roller_radius, offset, program, motion, n)
    h = 2 * math.pi / n
    d1 = (np.roll(P, -1, 0) - np.roll(P, 1, 0)) / (2 * h)
    d2 = (np.roll(P, -1, 0) - 2 * P + np.roll(P, 1, 0)) / h ** 2
    k = (d1[:, 0] * d2[:, 1] - d1[:, 1] * d2[:, 0]) / np.maximum((d1 ** 2).sum(1), 1e-12) ** 1.5
    k = k * (1.0 if np.median(k) >= 0 else -1.0)       # orient so the convex side is positive
    cv = k > 1e-9
    return float(np.min(1 / k[cv]) - roller_radius) if cv.any() else float("inf")


def cam_metrics(lift, base_radius, roller_radius=0.0, offset=0.0, program=None, motion="cycloidal", n=720):
    ang = [360.0 * i / n for i in range(n)]
    pa = [cam_pressure_angle(t, lift, base_radius, roller_radius, offset, program, motion) for t in ang]
    sv = [cam_follower(t, lift, program, motion) for t in ang]
    return {"cam_max_pressure_angle_deg": max(pa), "follower_stroke_mm": max(s for s, _, _ in sv) - min(s for s, _, _ in sv),
            "cam_min_curvature_radius_mm": cam_min_curvature_radius(lift, base_radius, roller_radius, offset, program, motion),
            "follower_max_velocity_mm_per_rad": max(abs(v) for _, v, _ in sv), "follower_max_accel_mm_per_rad2": max(abs(a) for _, _, a in sv)}


# ------------------------------------------------------------------ rack & pinion, belt / chain, scotch yoke
def rack_travel(pitch_radius_mm, angle_deg):
    return pitch_radius_mm * math.radians(angle_deg)


def module_pitch_radius(module, teeth):
    return module * teeth / 2


def belt_ratio(d_driver, d_driven):
    """|omega_driven / omega_driver| for a non-slipping belt: d_driver/d_driven (teeth counts work too for synchronous belts/chains)."""
    return d_driver / d_driven


def belt_open_length(centre, D, d):
    """Exact open-belt length: 2 C cos(a) + (pi + 2a) D/2 + (pi - 2a) d/2 with sin(a) = (D - d)/(2C)."""
    a = math.asin((D - d) / (2 * centre))
    return 2 * centre * math.cos(a) + (math.pi + 2 * a) * D / 2 + (math.pi - 2 * a) * d / 2


def belt_wrap_angle_deg(centre, D, d):
    """Wrap on the smaller pulley: 180 - 2 asin((D - d)/(2C))."""
    return 180.0 - 2 * math.degrees(math.asin((D - d) / (2 * centre)))


def chain_pitches(z1, z2, centre_pitches):
    """Standard chain length in pitches: L = 2C + (z1+z2)/2 + ((z2-z1)/(2 pi))^2 / C   (C in pitches; round up to an even number in practice)."""
    return 2 * centre_pitches + (z1 + z2) / 2 + ((z2 - z1) / (2 * math.pi)) ** 2 / centre_pitches


def scotch_yoke(crank_mm, theta_deg, omega_rad_s=1.0):
    th = math.radians(theta_deg)
    return {"x": crank_mm * math.sin(th), "v": crank_mm * omega_rad_s * math.cos(th), "a": -crank_mm * omega_rad_s ** 2 * math.sin(th)}


# ------------------------------------------------------------------ Geneva drive
def geneva_geometry(n, centre=1.0):
    """External n-slot Geneva (driver with one pin): crank radius r = a sin(pi/n); motion fraction (n-2)/(2n); engagement half-window 90 - 180/n deg."""
    if n < 3:
        raise ValueError("Geneva needs n >= 3 slots")
    r = centre * math.sin(math.pi / n)
    lam = r / centre
    return {"crank_radius": r, "motion_fraction": (n - 2) / (2 * n), "window_half_deg": 90 - 180 / n, "index_deg": 360 / n,
            "peak_speed_ratio": lam / (1 - lam)}


def geneva_angle(n, theta_deg):
    """Wheel angle (deg, monotonic, 360/n per driver turn) for driver angle theta; theta = 0: roller on the line of centres (mid-index); engaged for |theta| <= 90-180/n, dwell outside."""
    a = 1.0
    r = a * math.sin(math.pi / n)
    k = math.floor((theta_deg + 180.0) / 360.0)
    t = theta_deg - 360.0 * k - 0.0          # in [-180, 180): 0 = roller on the line of centres, nearest the wheel
    win = 90 - 180 / n
    # theta measured so that the roller is closest to the wheel at t = 0 -> engaged around t = 0
    if t < -win:
        phi = 0.0
    elif t > win:
        phi = 360.0 / n
    else:
        tt = math.radians(t)
        phi = math.degrees(math.atan2(r * math.sin(tt), a - r * math.cos(tt))) + 180.0 / n
    return k * 360.0 / n + phi


def geneva_alpha_ratio(n, t_deg):
    """alpha_wheel / omega_driver^2 while engaged: - lam (1 - lam^2) sin t / (1 + lam^2 - 2 lam cos t)^2, lam = r/a (textbook closed form)."""
    lam = math.sin(math.pi / n)
    t = math.radians(t_deg)
    return -lam * (1 - lam ** 2) * math.sin(t) / (1 + lam ** 2 - 2 * lam * math.cos(t)) ** 2


# ------------------------------------------------------------------ gear trains (reuses calc/machine.py)
def train_ratio(stages):
    """omega_out/omega_in of a compound train. stages = [(z_driver, z_driven, 'ext'|'int'), ...] (tuple of 2 = external); a shaft carrying two gears is
    expressed by consecutive stages. External mesh reverses sense (-), internal keeps it (+)."""
    r = 1.0
    for s in stages:
        zd, zn = float(s[0]), float(s[1])
        r *= (zd / zn) * (1.0 if (len(s) > 2 and s[2] == "int") else -1.0)
    return r


def train_check(stages, module=1.0, phi_deg=20.0):
    """Per-mesh geometry from calc.machine.gear_geometry (centre distance, contact ratio, undercut limit) + overall ratio."""
    from oresme.calc import machine as mach
    from oresme.calc.core import Q
    out = []
    for s in stages:
        res = mach.gear_geometry(Q(float(module), "mm"), int(s[0]), int(s[1]), phi_deg)
        cd = res.extra["center_distance"]
        out.append({"z": (int(s[0]), int(s[1])), "centre_distance_mm": float(getattr(cd, "magnitude", cd)), "contact_ratio": float(res.value),
                    "undercut_free": min(int(s[0]), int(s[1])) >= res.extra["n_min_undercut"] - 0.5})
    return {"ratio": train_ratio(stages), "meshes": out}


def planetary_speeds(Zs, Zr, sun=None, ring=None, carrier=None):
    """Willis: Zs w_s + Zr w_r = (Zs + Zr) w_c. Give any two of sun/ring/carrier (rad/s or rpm); returns all three and the planet speed (absolute)."""
    given = {k: v for k, v in (("sun", sun), ("ring", ring), ("carrier", carrier)) if v is not None}
    if len(given) != 2:
        raise ValueError("give exactly two of sun/ring/carrier")
    ws, wr, wc = sun, ring, carrier
    if wc is None:
        wc = (Zs * ws + Zr * wr) / (Zs + Zr)
    elif ws is None:
        ws = ((Zs + Zr) * wc - Zr * wr) / Zs
    else:
        wr = ((Zs + Zr) * wc - Zs * ws) / Zr
    Zp = (Zr - Zs) / 2
    return {"sun": ws, "ring": wr, "carrier": wc, "planet": wc - (ws - wc) * Zs / Zp, "planet_teeth": Zp}


def differential_speeds(left=None, right=None, carrier=None):
    """Open bevel differential: w_L + w_R = 2 w_carrier (equal torque split T_L = T_R = T_carrier/2). Give two, get the third."""
    g = [x is not None for x in (left, right, carrier)]
    if sum(g) != 2:
        raise ValueError("give exactly two of left/right/carrier")
    if carrier is None:
        carrier = (left + right) / 2
    elif left is None:
        left = 2 * carrier - right
    else:
        right = 2 * carrier - left
    return {"left": left, "right": right, "carrier": carrier}


# ------------------------------------------------------------------ coupled-joint law evaluation (used by mechanism.joint_values)
def check_law(law, n=""):
    k = (law or {}).get("kind")
    if k == "geneva":
        if int(law.get("n", 0)) < 3:
            raise ValueError(f"joint {n}: geneva law needs n >= 3")
    elif k == "scotch":
        if float(law.get("crank_mm", 0)) <= 0:
            raise ValueError(f"joint {n}: scotch law needs crank_mm > 0")
    elif k == "cam":
        if float(law.get("lift", 0)) <= 0:
            raise ValueError(f"joint {n}: cam law needs lift > 0")
        _program(law.get("program"))
        if law.get("motion", "cycloidal") not in RISE_LAWS:
            raise ValueError(f"joint {n}: cam motion must be one of {sorted(RISE_LAWS)}")
    elif k == "linear":
        if not law.get("terms"):
            raise ValueError(f"joint {n}: linear law needs terms")
    else:
        raise ValueError(f"joint {n}: law kind must be geneva|scotch|cam|linear")
    return {"geneva": "revolute", "scotch": "prismatic", "cam": "prismatic", "linear": law.get("out", "revolute")}[k]


def law_value(law, get):
    """Joint value (deg | mm) of a coupled joint; `get(name)` returns the value of another joint."""
    k = law["kind"]
    if k == "linear":
        return float(law.get("const", 0.0)) + sum(float(c) * get(j) for j, c in law["terms"].items())
    x = get(law["of"])
    ph = float(law.get("phase_deg", 0.0))
    if k == "geneva":       # relative to the neutral (driver = 0) pose, so joint value 0 = the pose the CAD is modelled in
        return geneva_angle(int(law["n"]), x + ph) - geneva_angle(int(law["n"]), ph)
    if k == "scotch":
        e = float(law["crank_mm"])
        return e * (math.sin(math.radians(x + ph)) - math.sin(math.radians(ph)))
    if k == "cam":
        L = float(law["lift"])
        return cam_follower(x + ph, L, law.get("program"), law.get("motion", "cycloidal"))[0] - cam_follower(ph, L, law.get("program"), law.get("motion", "cycloidal"))[0]
    raise ValueError(k)


# ------------------------------------------------------------------ planar linkages: closed forms
def circle_intersect(p0, r0, p1, r1, sign=+1):
    """Intersection of two circles; sign picks the side (+1: left of p0->p1). None if they do not meet."""
    p0, p1 = np.asarray(p0, float), np.asarray(p1, float)
    d = np.linalg.norm(p1 - p0)
    if d < 1e-12 or d > r0 + r1 + 1e-12 or d < abs(r0 - r1) - 1e-12:
        return None
    a = (r0 ** 2 - r1 ** 2 + d ** 2) / (2 * d)
    h = math.sqrt(max(r0 ** 2 - a ** 2, 0.0))
    u = (p1 - p0) / d
    return p0 + a * u + sign * h * np.array([-u[1], u[0]])


def _frame_pt(origin, toward, local):
    u = np.asarray(toward, float) - np.asarray(origin, float)
    u = u / np.linalg.norm(u)
    return np.asarray(origin, float) + local[0] * u + local[1] * np.array([-u[1], u[0]])


SIX_BAR_DEFAULT = {"O2": (0.0, 0.0), "O4": (60.0, 0.0), "O6": (30.0, 70.0), "a": 20.0, "b": 70.0, "c": 50.0, "E": (35.0, 12.0), "F": (25.0, -12.0),
                   "l5": 45.0, "l6": 40.0, "s_B": +1, "s_G": +1}


def six_bar_solve(kind, theta_deg, p=None):
    """Closed-form pins of a Watt (extra dyad from rocker point F to ground O6) or Stephenson (from coupler point E to O6) six-bar, crank angle
    theta. Returns dict of points and absolute link angles (deg), or None if the assembly branch does not close."""
    p = {**SIX_BAR_DEFAULT, **(p or {})}
    th = math.radians(theta_deg)
    O2, O4, O6 = (np.array(p[k], float) for k in ("O2", "O4", "O6"))
    A = O2 + p["a"] * np.array([math.cos(th), math.sin(th)])
    B = circle_intersect(A, p["b"], O4, p["c"], p["s_B"])
    if B is None:
        return None
    E = _frame_pt(A, B, p["E"])          # coupler (A->B frame)
    F = _frame_pt(O4, B, p["F"])         # rocker (O4->B frame)
    piv = F if kind == "watt" else E
    G = circle_intersect(piv, p["l5"], O6, p["l6"], p["s_G"])
    if G is None:
        return None
    ang = lambda a_, b_: math.degrees(math.atan2(*(np.asarray(b_) - np.asarray(a_))[::-1]))   # noqa: E731
    return {"A": A, "B": B, "E": E, "F": F, "G": G, "angles": {"crank": theta_deg, "coupler": ang(A, B), "rocker": ang(O4, B), "link5": ang(piv, G), "link6": ang(O6, G)}}


def six_bar_mech(kind, p=None, theta0=0.0):
    """MECH dict (validated by mechanism.validate_mech with labels in ['ground', 'crank', ...]) of the same six-bar at neutral crank angle theta0.
    Joint values are rotations relative to the neutral pose, so solved value = closed-form absolute angle - neutral angle."""
    p = {**SIX_BAR_DEFAULT, **(p or {})}
    s0 = six_bar_solve(kind, theta0, p)
    if s0 is None:
        raise ValueError("six-bar does not close at theta0")
    z = lambda pt: [float(pt[0]), float(pt[1]), 0.0]   # noqa: E731
    O2, O4, O6 = p["O2"], p["O4"], p["O6"]
    piv_link = "rocker" if kind == "watt" else "coupler"
    piv_pt = s0["F"] if kind == "watt" else s0["E"]
    joints = [
        {"name": "crank", "type": "revolute", "parent": "world", "child": "crank", "axis": [0, 0, 1], "origin": z(O2)},
        {"name": "coupler", "type": "revolute", "parent": "crank", "child": "coupler", "axis": [0, 0, 1], "origin": z(s0["A"])},
        {"name": "rocker", "type": "revolute", "parent": "world", "child": "rocker", "axis": [0, 0, 1], "origin": z(O4)},
        {"name": "link5", "type": "revolute", "parent": piv_link, "child": "link5", "axis": [0, 0, 1], "origin": z(piv_pt)},
        {"name": "link6", "type": "revolute", "parent": "world", "child": "link6", "axis": [0, 0, 1], "origin": z(O6)}]
    return {"joints": joints, "drive": {"joint": "crank"},
            "loops": [{"a": "coupler", "b": "rocker", "point": z(s0["B"])}, {"a": "link5", "b": "link6", "point": z(s0["G"])}]}, s0


def peaucellier_point(l, s, crank_pivot_dist, crank_len, theta_deg):
    """Peaucellier-Lipkin inversor. O at origin, crank pivot A=(d,0), crank length r, rhombus side s, long links l. Q = A + r e(theta);
    P = (l^2 - s^2) Q / |Q|^2 (inversion in O). With r = d, Q runs on a circle through O and P runs on the straight line x = (l^2 - s^2)/(2 d)."""
    th = math.radians(theta_deg)
    Q = np.array([crank_pivot_dist + crank_len * math.cos(th), crank_len * math.sin(th)])
    return (l ** 2 - s ** 2) * Q / float(Q @ Q), Q


def peaucellier_mech(l=100.0, s=40.0, d=50.0, r=50.0, theta0=60.0):
    """MECH of the Peaucellier-Lipkin linkage (3 loops) at neutral crank angle theta0 (crank = joint 'crank', angle relative to neutral).
    Returns (mech, neutral points {Q,B,D,P}). Labels: ground crank OB OD QB QD BP DP."""
    P, Q = peaucellier_point(l, s, d, r, theta0)
    q = float(np.linalg.norm(Q))
    x = (l ** 2 + q ** 2 - s ** 2) / (2 * q)
    h = math.sqrt(l ** 2 - x ** 2)
    u = Q / q
    nrm = np.array([-u[1], u[0]])
    B, D = x * u + h * nrm, x * u - h * nrm
    z = lambda pt: [float(pt[0]), float(pt[1]), 0.0]   # noqa: E731
    j = lambda n, par, ch, o: {"name": n, "type": "revolute", "parent": par, "child": ch, "axis": [0, 0, 1], "origin": z(o)}   # noqa: E731
    mech = {"joints": [j("crank", "world", "crank", (d, 0)), j("OB", "world", "OB", (0, 0)), j("OD", "world", "OD", (0, 0)),
                       j("QB", "crank", "QB", Q), j("QD", "crank", "QD", Q), j("BP", "OB", "BP", B), j("DP", "OD", "DP", D)],
            "drive": {"joint": "crank"},
            "loops": [{"a": "QB", "b": "OB", "point": z(B)}, {"a": "QD", "b": "OD", "point": z(D)}, {"a": "BP", "b": "DP", "point": z(P)}]}
    return mech, {"Q": Q, "B": B, "D": D, "P": P}
