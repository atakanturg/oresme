"""Closed-form checks of tools/mech_library.py and its integration with mechanism.py (loop solver, coupled joints)."""
import math

import numpy as np
import pytest

from oresme.tools import mech_library as ml
from oresme.tools import mechanism as mc


# ---------------- cam
@pytest.mark.parametrize("motion", ["harmonic", "cycloidal", "poly345"])
def test_cam_displacement_endpoints_and_continuity(motion):
    h = 12.0
    s = [ml.cam_follower(t, h, motion=motion)[0] for t in np.arange(0, 360, 0.5)]
    assert min(s) == pytest.approx(0, abs=1e-9) and max(s) == pytest.approx(h, abs=1e-6)
    assert ml.cam_follower(120.0, h, motion=motion)[0] == pytest.approx(h)      # end of rise (dwell at lift)
    assert ml.cam_follower(150.0, h, motion=motion)[0] == pytest.approx(h)
    assert ml.cam_follower(359.999, h, motion=motion)[0] == pytest.approx(0, abs=1e-4)
    assert max(abs(a - b) for a, b in zip(s, s[1:])) < 0.2     # no jumps


def test_cam_harmonic_closed_form_and_derivative():
    h, beta = 10.0, 120.0
    th = 30.0
    u = th / beta
    s, ds, dd = ml.cam_follower(th, h, motion="harmonic")
    assert s == pytest.approx(h / 2 * (1 - math.cos(math.pi * u)))
    assert ds == pytest.approx(math.pi * h / (2 * math.radians(beta)) * math.sin(math.pi * u))
    e = 1e-4        # finite-difference check of ds/dtheta (per rad) and d2s
    sp, sm = ml.cam_follower(th + e, h, motion="harmonic")[0], ml.cam_follower(th - e, h, motion="harmonic")[0]
    assert ds == pytest.approx((sp - sm) / (2 * math.radians(e)), rel=1e-5)
    s0 = ml.cam_follower(th, h, motion="harmonic")[0]
    assert dd == pytest.approx((sp - 2 * s0 + sm) / math.radians(e) ** 2, rel=1e-3)


def test_cam_cycloidal_peak_velocity_is_2h_over_beta():
    h, beta = 10.0, 90.0
    prog = [("rise", beta), ("dwell", 90), ("fall", 90), ("dwell", 90)]
    v = max(abs(ml.cam_follower(t, h, prog, "cycloidal")[1]) for t in np.arange(0, 90, 0.05))
    assert v == pytest.approx(2 * h / math.radians(beta), rel=1e-4)


def test_cam_pressure_angle_formula_vs_geometry():
    """tan(phi) = (ds/dtheta - e)/(s + sqrt(Rp^2 - e^2)); compare with the angle measured on the generated pitch curve."""
    h, Rb, rr, e = 15.0, 30.0, 6.0, 4.0
    n = 7200
    P, _ = ml.cam_profile(h, Rb, rr, e, motion="harmonic", n=n)
    for th in (10, 35, 60, 95):
        k = int(th / 360 * n)
        # pitch-curve tangent from finite differences, follower direction (0,1) in follower frame -> rotate to cam frame by R(-theta)
        tang = P[k + 1] - P[k - 1]
        normal = np.array([-tang[1], tang[0]]); normal /= np.linalg.norm(normal)
        t = math.radians(th)
        fdir = np.array([math.sin(t), math.cos(t)])         # R(-theta) (0,1)
        phi_geo = math.degrees(math.acos(min(1.0, abs(normal @ fdir))))
        assert ml.cam_pressure_angle(th, h, Rb, rr, e, motion="harmonic") == pytest.approx(phi_geo, abs=0.05)
    # zero offset, mid-rise: closed form
    s, ds, _ = ml.cam_follower(60.0, h, motion="harmonic")
    assert ml.cam_pressure_angle(60.0, h, Rb, rr, 0.0, motion="harmonic") == pytest.approx(math.degrees(math.atan(ds / (s + Rb + rr))))


def test_cam_pressure_angle_shrinks_with_base_radius_and_metrics():
    a = ml.cam_metrics(15, 25, 5, 0, motion="cycloidal")
    b = ml.cam_metrics(15, 50, 5, 0, motion="cycloidal")
    assert b["cam_max_pressure_angle_deg"] < a["cam_max_pressure_angle_deg"]
    assert a["follower_stroke_mm"] == pytest.approx(15, abs=1e-6)


def test_cam_curvature_and_dwell_circle():
    flat = ml.cam_min_curvature_radius(1e-6, 30.0, 5.0)           # (almost) no lift: pitch curve is a circle of radius Rb + rr
    assert flat == pytest.approx(30.0, rel=2e-3)                    # surface radius = 35 - roller 5
    assert ml.cam_min_curvature_radius(25, 20, 5, motion="harmonic") < flat      # high lift on a small base pinches the profile


# ---------------- rack / belt / chain / scotch
def test_rack_pinion_joint():
    L = ["frame", "pinion", "rack"]
    m = mc.validate_mech({"joints": [
        {"name": "pin", "type": "revolute", "parent": "world", "child": "pinion", "axis": [0, 0, 1], "origin": [0, 0, 0]},
        {"name": "rk", "type": "rack", "parent": "world", "child": "rack", "axis": [1, 0, 0], "origin": [0, 10, 0], "pitch_radius_mm": 10.0, "of": "pin"}],
        "drive": {"joint": "pin"}}, L)
    assert mc.joint_values(m, {"pin": 90})["rk"] == pytest.approx(10 * math.pi / 2)
    T = mc.poses(m, {"pin": 90})["rack"]
    assert T[0, 3] == pytest.approx(10 * math.pi / 2)
    assert ml.rack_travel(ml.module_pitch_radius(2, 20), 360) == pytest.approx(math.pi * 40)


def test_belt_and_chain_closed_forms():
    assert ml.belt_ratio(20, 60) == pytest.approx(1 / 3)
    # equal pulleys: L = 2C + pi D
    assert ml.belt_open_length(200, 40, 40) == pytest.approx(400 + math.pi * 40)
    assert ml.belt_wrap_angle_deg(200, 40, 40) == pytest.approx(180)
    # known textbook: D=100,d=50,C=300 -> L = 2C cos a + (D+d)/2 (pi + 2a)
    a = math.asin(50 / 600)
    assert ml.belt_open_length(300, 100, 50) == pytest.approx(600 * math.cos(a) + (math.pi + 2 * a) * 50 + (math.pi - 2 * a) * 25)
    assert ml.belt_open_length(300, 100, 50) == pytest.approx(2 * 300 + math.pi * 75 + 50 ** 2 / (4 * 300), rel=2e-3)    # series approximation
    assert ml.chain_pitches(19, 19, 40) == pytest.approx(80 + 19)
    assert ml.chain_pitches(15, 45, 30) == pytest.approx(60 + 30 + (30 / (2 * math.pi)) ** 2 / 30)


def test_scotch_yoke_coupled_joint():
    L = ["frame", "crank", "yoke"]
    m = mc.validate_mech({"joints": [
        {"name": "c", "type": "revolute", "parent": "world", "child": "crank", "axis": [0, 0, 1], "origin": [0, 0, 0]},
        {"name": "y", "type": "coupled", "parent": "world", "child": "yoke", "axis": [1, 0, 0], "origin": [0, 0, 0], "law": {"kind": "scotch", "crank_mm": 12.0, "of": "c"}}],
        "drive": {"joint": "c"}}, L)
    for th in (0, 30, 90, 150, 270):
        assert mc.joint_values(m, {"c": th})["y"] == pytest.approx(12 * math.sin(math.radians(th)))
    assert mc.poses(m, {"c": 90})["yoke"][0, 3] == pytest.approx(12.0)
    v = ml.scotch_yoke(12.0, 0, 2.0)
    assert v["v"] == pytest.approx(24.0) and ml.scotch_yoke(12, 90, 2.0)["a"] == pytest.approx(-48.0)
    assert mc.gear_chain(m, "y") is None


# ---------------- Geneva
@pytest.mark.parametrize("n", [4, 5, 6, 8])
def test_geneva_indexing_dwell_and_peak_ratio(n):
    g = ml.geneva_geometry(n)
    assert g["motion_fraction"] == pytest.approx((n - 2) / (2 * n))
    assert ml.geneva_angle(n, 0.0) == pytest.approx(180 / n)                    # mid-index
    assert ml.geneva_angle(n, 180.0) == pytest.approx(360 / n)                  # dwell between indexes
    assert ml.geneva_angle(n, 540.0) == pytest.approx(2 * 360 / n)
    assert ml.geneva_angle(n, 360.0 * 3) == pytest.approx(3 * 360 / n + 180 / n)
    assert ml.geneva_angle(n, -180.0 + 1e-9) == pytest.approx(0.0, abs=1e-6)
    w = g["window_half_deg"]
    assert ml.geneva_angle(n, 360.0 + w + 1) - ml.geneva_angle(n, 360.0 - w - 1) == pytest.approx(360 / n, abs=1e-6)
    e = 1e-4
    v = (ml.geneva_angle(n, e) - ml.geneva_angle(n, -e)) / (2 * e)               # deg per deg at the centre
    assert v == pytest.approx(g["peak_speed_ratio"], rel=1e-5)
    # zero velocity at engagement (tangent entry) and closed-form angular acceleration
    assert (ml.geneva_angle(n, -w + 1e-3) - ml.geneva_angle(n, -w)) / 1e-3 == pytest.approx(0, abs=2e-3)
    t = 20.0
    h = 1e-3
    fd = (ml.geneva_angle(n, t + h) - 2 * ml.geneva_angle(n, t) + ml.geneva_angle(n, t - h)) / math.radians(h) ** 2 / (180 / math.pi)
    assert fd == pytest.approx(ml.geneva_alpha_ratio(n, t), rel=2e-3)


def test_geneva_as_mech_joint_poses():
    m = mc.validate_mech({"joints": [
        {"name": "drv", "type": "revolute", "parent": "world", "child": "crank", "axis": [0, 0, 1], "origin": [0, 0, 0]},
        {"name": "wheel", "type": "coupled", "parent": "world", "child": "gw", "axis": [0, 0, 1], "origin": [50, 0, 0], "law": {"kind": "geneva", "n": 6, "of": "drv"}}],
        "drive": {"joint": "drv"}}, ["crank", "gw"])
    assert mc.joint_values(m, {"drv": 0})["wheel"] == pytest.approx(0)
    assert mc.joint_values(m, {"drv": 720})["wheel"] == pytest.approx(2 * 60)


# ---------------- gear trains
def test_compound_and_planetary_and_differential():
    assert ml.train_ratio([(20, 40), (15, 60)]) == pytest.approx((20 / 40) * (15 / 60))      # two externals: sign (+)
    assert ml.train_ratio([(20, 40), (10, 50), (10, 30)]) == pytest.approx(-(0.5 * 0.2 * (1 / 3)))
    assert ml.train_ratio([(20, 80, "int")]) == pytest.approx(0.25)
    chk = ml.train_check([(20, 40), (18, 54)], module=2.0)
    assert chk["meshes"][0]["centre_distance_mm"] == pytest.approx(60.0) and chk["meshes"][1]["centre_distance_mm"] == pytest.approx(72.0)
    assert chk["ratio"] == pytest.approx(1 / 6)
    Zs, Zr = 24, 72
    s = ml.planetary_speeds(Zs, Zr, sun=100.0, ring=0.0)             # ring fixed: carrier = sun Zs/(Zs+Zr)
    assert s["carrier"] == pytest.approx(100 * Zs / (Zs + Zr)) and s["planet_teeth"] == 24
    s = ml.planetary_speeds(Zs, Zr, sun=100.0, carrier=0.0)           # carrier fixed: ring/sun = -Zs/Zr
    assert s["ring"] == pytest.approx(-100 * Zs / Zr) and s["planet"] == pytest.approx(-100 * Zs / 24)
    s = ml.planetary_speeds(Zs, Zr, ring=60.0, carrier=20.0)
    assert Zs * s["sun"] + Zr * 60.0 == pytest.approx((Zs + Zr) * 20.0)
    d = ml.differential_speeds(carrier=100.0, left=80.0)
    assert d["right"] == pytest.approx(120.0)
    assert ml.differential_speeds(left=0.0, right=50.0)["carrier"] == pytest.approx(25.0)


def test_planetary_as_linear_coupled_mech():
    """Willis relation through the MECH engine: planet (relative to carrier) = -(Zs/Zp)(q_sun - q_carrier)."""
    Zs, Zr = 24, 72
    Zp = (Zr - Zs) / 2
    m = mc.validate_mech({"joints": [
        {"name": "sun", "type": "revolute", "parent": "world", "child": "sun_g", "axis": [0, 0, 1], "origin": [0, 0, 0]},
        {"name": "carrier", "type": "revolute", "parent": "world", "child": "carrier_l", "axis": [0, 0, 1], "origin": [0, 0, 0]},
        {"name": "planet", "type": "coupled", "parent": "carrier_l", "child": "planet_g", "axis": [0, 0, 1], "origin": [36, 0, 0],
         "law": {"kind": "linear", "terms": {"sun": -Zs / Zp, "carrier": Zs / Zp}}}], "drive": {"joint": "sun"}}, ["sun_g", "carrier_l", "planet_g"])
    q = {"sun": 90.0, "carrier": 30.0}
    ws, wc = 90.0, 30.0
    ring = ((Zs + Zr) * wc - Zs * ws) / Zr
    abs_planet = 30.0 + mc.joint_values(m, q)["planet"]          # relative + carrier
    assert abs_planet == pytest.approx(ml.planetary_speeds(Zs, Zr, sun=ws, carrier=wc)["planet"])
    c = math.radians(30)
    assert (mc.poses(m, q)["carrier_l"] @ np.array([36, 0, 0, 1]))[:2] == pytest.approx([36 * math.cos(c), 36 * math.sin(c)])
    assert ring == pytest.approx(ml.planetary_speeds(Zs, Zr, sun=ws, carrier=wc)["ring"])


# ---------------- linkages through the loop solver
def _unwrap_rel(a, a0):
    d = (a - a0 + 180) % 360 - 180
    return d


@pytest.mark.parametrize("kind", ["watt", "stephenson"])
def test_six_bar_loop_solver_matches_closed_form(kind):
    mech, s0 = ml.six_bar_mech(kind, theta0=20.0)
    labels = ["crank", "coupler", "rocker", "link5", "link6"]
    m = mc.validate_mech(mech, labels)
    checked = 0
    for th in np.arange(0, 60, 5.0):         # crank rotation relative to neutral
        sol = ml.six_bar_solve(kind, 20.0 + th)
        assert sol is not None
        q = mc.track(m, [float(th)], step=1.0)[0]
        assert q is not None, f"{kind}: loop failed at {th}"
        for name, key in (("coupler", "coupler"), ("rocker", "rocker"), ("link5", "link5"), ("link6", "link6")):
            want = _unwrap_rel(sol["angles"][key], s0["angles"][key])
            if name == "coupler":
                want -= th        # coupler joint is relative to the crank
            if name == "link5":
                par = "rocker" if kind == "watt" else "coupler"
                want = _unwrap_rel(sol["angles"]["link5"], s0["angles"]["link5"]) - (_unwrap_rel(sol["angles"]["rocker"], s0["angles"]["rocker"]) if par == "rocker" else _unwrap_rel(sol["angles"]["coupler"], s0["angles"]["coupler"]))
            assert q[name] == pytest.approx(want, abs=1e-3), (kind, th, name)
        T = mc.poses(m, q)
        G = (T[mc.link_of(m, "link6")] @ np.array([*s0["G"], 0.0, 1.0]))[:2]
        assert G == pytest.approx(sol["G"], abs=1e-3)
        checked += 1
    assert checked == 12


def test_peaucellier_straight_line():
    l, s, d = 100.0, 40.0, 50.0
    mech, pts = ml.peaucellier_mech(l, s, d, d, 60.0)
    m = mc.validate_mech(mech, ["crank", "OB", "OD", "QB", "QD", "BP", "DP"])
    x_line = (l ** 2 - s ** 2) / (2 * d)           # P runs on x = (l^2 - s^2)/(2 d) when crank length = pivot distance
    xs, ys = [], []
    for th in np.arange(-25, 26, 5.0):
        q = mc.track(m, [float(th)], step=1.0)[0]
        assert q is not None
        T = mc.poses(m, q)
        P = (T["BP"] @ np.array([*pts["P"], 0.0, 1.0]))[:2]
        assert P == pytest.approx(ml.peaucellier_point(l, s, d, d, 60.0 + th)[0], abs=1e-3)
        xs.append(P[0]); ys.append(P[1])
    assert max(abs(np.array(xs) - x_line)) < 1e-3 and (max(ys) - min(ys)) > 5
    # crank length != pivot distance: P is a circle, NOT a line
    P1 = [ml.peaucellier_point(l, s, d, 0.8 * d, t)[0][0] for t in np.arange(30, 100, 10)]
    assert max(P1) - min(P1) > 1.0
