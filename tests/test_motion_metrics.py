"""Closed-form / independent-implementation checks of tools/motion_metrics.py and tools/trajectory.py."""
import math

import numpy as np
import pytest

from oresme.tools import motion_metrics as mm
from oresme.tools import robot as rb
from oresme.tools import trajectory as tj

G = rb.G


def planar2(axis, m1=0.4, m2=0.2, l1=200, l2=150, rad=5):
    return {"name": "p2", "links": [{"name": "base", "mass_g": 1, "length_mm": 1}, {"name": "l1", "mass_g": m1 * 1000, "length_mm": l1, "radius_mm": rad},
                                    {"name": "l2", "mass_g": m2 * 1000, "length_mm": l2, "radius_mm": rad}],
            "joints": [{"name": "j1", "parent": "base", "child": "l1", "axis": axis, "torque_max_nm": 3},
                       {"name": "j2", "parent": "l1", "child": "l2", "axis": axis, "origin_xyz_mm": [l1, 0, 0], "torque_max_nm": 2}],
            "tip": {"link": "l2", "xyz_mm": [l2, 0, 0]}}


ARM6 = {"name": "a6", "links": [{"name": f"l{i}", "mass_g": 150 + 40 * i, "length_mm": 120 + 10 * i, "radius_mm": 8} for i in range(7)],
        "joints": [
            {"name": "q1", "parent": "l0", "child": "l1", "axis": [0, 0, 1], "origin_xyz_mm": [0, 0, 80]},
            {"name": "q2", "parent": "l1", "child": "l2", "axis": [0, 1, 0], "origin_xyz_mm": [0, 0, 50], "origin_rpy_deg": [0, 0, 20]},
            {"name": "q3", "parent": "l2", "child": "l3", "axis": [0, 1, 0], "origin_xyz_mm": [180, 0, 0], "origin_rpy_deg": [10, 0, 0]},
            {"name": "q4", "parent": "l3", "child": "l4", "axis": [1, 0, 0], "origin_xyz_mm": [150, 0, 0], "origin_rpy_deg": [0, 15, 0]},
            {"name": "q5", "parent": "l4", "child": "l5", "axis": [0, 1, 0], "origin_xyz_mm": [60, 0, 0]},
            {"name": "q6", "parent": "l5", "child": "l6", "axis": [1, 0, 0], "origin_xyz_mm": [50, 10, 0]}],
        "tip": {"link": "l6", "xyz_mm": [40, 0, 5]}}


def planar_J(l1, l2, q1, q2):
    a, b = math.radians(q1), math.radians(q1 + q2)
    return np.array([[-l1 * math.sin(a) - l2 * math.sin(b), -l2 * math.sin(b)], [l1 * math.cos(a) + l2 * math.cos(b), l2 * math.cos(b)]])


# ---------------- Jacobian
def test_jacobian_matches_finite_difference_and_planar_closed_form():
    q = {"q1": 25, "q2": -40, "q3": 55, "q4": 30, "q5": -35, "q6": 70}
    assert mm.jacobian(ARM6, q)[:3] == pytest.approx(mm.jacobian_fd(ARM6, q), abs=1e-5)
    P = planar2([0, 1, 0])
    J = mm.jacobian(P, {"j1": 30.0, "j2": 50.0})[:3]
    Jp = planar_J(0.2, 0.15, 30, 50)
    assert np.linalg.svd(J, compute_uv=False)[:2] == pytest.approx(np.linalg.svd(Jp, compute_uv=False), abs=1e-9)


def test_manipulability_and_singularity_two_link():
    P = planar2([0, 1, 0])
    qs = [{"j1": 20.0, "j2": q2} for q2 in (0.0, 10.0, 45.0, 90.0, 135.0)]
    out = mm.jacobian_metrics(P, qs)
    for w, q in zip(out["manipulability"], qs):
        assert w == pytest.approx(0.2 * 0.15 * abs(math.sin(math.radians(q["j2"]))), abs=1e-9)      # w = l1 l2 |sin q2|
    assert out["cond"][0] > 1e6        # stretched arm: singular
    assert out["cond"][3] < 10
    assert out["summary"]["near_singular_fraction"] >= 0.2


# ---------------- inverse dynamics
def test_pendulum_energy_closed_form():
    r = {"name": "pend", "links": [{"name": "base", "mass_g": 1, "length_mm": 1}, {"name": "rod", "mass_g": 500, "length_mm": 300, "radius_mm": 10}],
         "joints": [{"name": "j", "parent": "base", "child": "rod", "axis": [0, 1, 0]}], "tip": {"link": "rod", "xyz_mm": [300, 0, 0]}}
    pr = rb.all_props(r)
    m, l = 0.5, 0.15
    Ic = m * (0.3 ** 2 / 12 + 0.01 ** 2 / 4)
    for th, acc in ((0.0, 2.0), (40.0, -3.0), (-70.0, 1.0)):
        tau = mm.inverse_dynamics(r, pr, {"j": th}, {"j": 1.5}, {"j": acc})["j"]
        # rotation about +y turns +x toward -z: COM height z = -l sin(th) -> U = -m g l sin(th); tau = (Ic + m l^2) acc + dU/dth
        assert tau == pytest.approx((Ic + m * l * l) * acc - m * G * l * math.cos(math.radians(th)), rel=1e-9)


def test_two_link_horizontal_lagrange_with_coriolis():
    r = planar2([0, 0, 1])           # vertical axes: no gravity torque, pure inertial / Coriolis terms
    pr = rb.all_props(r)
    m1, m2, l1, lc1, lc2 = 0.4, 0.2, 0.2, 0.1, 0.075
    I1 = pr["l1"]["I"][2, 2]; I2 = pr["l2"]["I"][2, 2]
    q2 = math.radians(35)
    d1, d2, a1, a2 = 1.2, -0.7, 3.0, -2.0
    c2, s2 = math.cos(q2), math.sin(q2)
    t1 = (m1 * lc1 ** 2 + m2 * (l1 ** 2 + lc2 ** 2 + 2 * l1 * lc2 * c2) + I1 + I2) * a1 + (m2 * (lc2 ** 2 + l1 * lc2 * c2) + I2) * a2 - m2 * l1 * lc2 * s2 * (2 * d1 * d2 + d2 ** 2)
    t2 = (m2 * (lc2 ** 2 + l1 * lc2 * c2) + I2) * a1 + (m2 * lc2 ** 2 + I2) * a2 + m2 * l1 * lc2 * s2 * d1 ** 2
    tau = mm.inverse_dynamics(r, pr, {"j1": 20.0, "j2": 35.0}, {"j1": d1, "j2": d2}, {"j1": a1, "j2": a2})
    assert tau["j1"] == pytest.approx(t1, rel=1e-9) and tau["j2"] == pytest.approx(t2, rel=1e-9)


def test_static_limit_matches_robot_static_torques():
    pr = rb.all_props(ARM6)
    q = {"q1": 10, "q2": -30, "q3": 45, "q4": 20, "q5": -25, "q6": 40}
    tau = mm.inverse_dynamics(ARM6, pr, q, {}, {})
    st = rb.static_torques(ARM6, pr, q)
    for k in st:
        assert tau[k] == pytest.approx(st[k], rel=1e-9, abs=1e-12)


def test_prismatic_joint_dynamics():
    r = {"name": "sl", "links": [{"name": "base", "mass_g": 1, "length_mm": 1}, {"name": "car", "mass_g": 800, "length_mm": 100, "radius_mm": 10}],
         "joints": [{"name": "s", "type": "prismatic", "parent": "base", "child": "car", "axis": [0, 0, 1], "lower": -100, "upper": 100}], "tip": {"link": "car"}}
    pr = rb.all_props(r)
    tau = mm.inverse_dynamics(r, pr, {"s": 10.0}, {"s": 0.2}, {"s": 1.5})["s"]
    assert tau == pytest.approx(0.8 * (1.5 + G))


def test_newton_euler_vs_mujoco_inverse_dynamics():
    """Independent implementation: MuJoCo mj_inverse on the same 6-DOF chain (random pose, velocity, acceleration, gravity on)."""
    assert rb.mujoco is not None, "mujoco must be installed for this test"
    pr = rb.all_props(ARM6)
    rng = np.random.default_rng(3)
    for _ in range(4):
        q = {n: float(v) for n, v in zip(["q1", "q2", "q3", "q4", "q5", "q6"], rng.uniform(-80, 80, 6))}
        qd = {n: float(v) for n, v in zip(q, rng.uniform(-2, 2, 6))}
        qdd = {n: float(v) for n, v in zip(q, rng.uniform(-6, 6, 6))}
        a = mm.inverse_dynamics(ARM6, pr, q, qd, qdd)
        b = mm.mujoco_inverse(ARM6, pr, q, qd, qdd)
        for k in a:
            assert a[k] == pytest.approx(b[k], rel=1e-6, abs=1e-8), (k, a[k], b[k])


def test_trajectory_dynamics_peak():
    r = planar2([0, 1, 0])
    pr = rb.all_props(r)
    tr = tj.ptp({"j1": 0, "j2": 0}, {"j1": 60, "j2": -40}, 90, 400, profile="trapezoid", dt=0.01)
    d = mm.trajectory_dynamics(r, pr, tr.t, tr.q, tr.qd, tr.qdd)
    assert d["tau"].shape == (len(tr.t), 2) and (d["peak"] > 0).all()
    a0 = tr.qdd[0] * math.pi / 180
    first = mm.inverse_dynamics(r, pr, {"j1": 0, "j2": 0}, {"j1": 0, "j2": 0}, {"j1": a0[0], "j2": a0[1]})
    assert d["tau"][0] == pytest.approx([first["j1"], first["j2"]], rel=1e-9)


# ---------------- workspace
def test_workspace_hollow_sphere_volume():
    """yaw 360, pitch -90..90, prismatic extension a..b along the arm: reach envelope = spherical shell, V = 4/3 pi (b^3 - a^3)."""
    a_, b_ = 300.0, 600.0
    r = {"name": "sph", "links": [{"name": "base", "mass_g": 1, "length_mm": 1}, {"name": "turn", "mass_g": 1, "length_mm": 1}, {"name": "arm", "mass_g": 1, "length_mm": 1},
                                  {"name": "ext", "mass_g": 1, "length_mm": 1}],
         "joints": [{"name": "yaw", "parent": "base", "child": "turn", "axis": [0, 0, 1], "lower": -180, "upper": 180},
                    {"name": "pitch", "parent": "turn", "child": "arm", "axis": [0, 1, 0], "lower": -90, "upper": 90},
                    {"name": "ext", "type": "prismatic", "parent": "arm", "child": "ext", "axis": [1, 0, 0], "origin_xyz_mm": [a_, 0, 0], "lower": 0, "upper": b_ - a_}],
         "tip": {"link": "ext", "xyz_mm": [0, 0, 0]}}
    ws = mm.workspace(r, n=1_500_000, voxel_m=0.025)
    exact = 4 / 3 * math.pi * ((b_ / 1000) ** 3 - (a_ / 1000) ** 3)
    assert ws["workspace_volume_m3"] == pytest.approx(exact, rel=0.04)
    assert ws["reach_max_mm"] == pytest.approx(b_, abs=0.5) and ws["reach_min_mm"] == pytest.approx(a_, abs=1.5)
    assert ws["workspace_hull_volume_m3"] == pytest.approx(4 / 3 * math.pi * (b_ / 1000) ** 3, rel=0.01)      # hull ignores the inner hole
    assert ws["convergence"] < 0.05


def test_tip_batch_matches_scalar_fk():
    names = [j["name"] for j in rb._movable(ARM6)]
    rng = np.random.default_rng(1)
    Q = rng.uniform(-90, 90, (5, 6))
    P = mm.tip_batch(ARM6, Q)
    for row, p in zip(Q, P):
        assert p == pytest.approx(rb.tip_position(ARM6, dict(zip(names, row))), abs=1e-12)


# ---------------- gravity hold
def test_gravity_hold_margin_closed_form():
    r = {"name": "h", "links": [{"name": "base", "mass_g": 1, "length_mm": 1}, {"name": "arm", "mass_g": 600, "length_mm": 400, "radius_mm": 10}],
         "joints": [{"name": "sh", "parent": "base", "child": "arm", "axis": [0, 1, 0], "lower": -90, "upper": 90, "torque_max_nm": 1.5}], "tip": {"link": "arm", "xyz_mm": [400, 0, 0]}}
    pr = rb.all_props(r)
    gh = mm.gravity_hold(r, pr, poses=[{"sh": 0.0}, {"sh": 45.0}, {"sh": -90.0}])
    assert gh["torque"]["sh"] == pytest.approx(0.6 * G * 0.2)              # horizontal: m g L/2
    assert gh["margin"]["sh"] == pytest.approx(1.5 / (0.6 * G * 0.2))
    gh2 = mm.gravity_hold(r, pr)                                                # sampled worst case reaches the horizontal pose within 1 %
    assert gh2["torque"]["sh"] == pytest.approx(0.6 * G * 0.2, rel=0.01)
    r["joints"][0].pop("torque_max_nm"); r["joints"][0]["motor"] = {"id": "17HS4401", "gear_ratio": 10, "efficiency": 0.8}
    from oresme.tools import actuators as act
    rated = act.get_motor("17HS4401")["rated_torque_nm"] * 8
    assert mm.joint_rating(r["joints"][0]) == pytest.approx(rated)


# ---------------- trajectory profiles
def test_trapezoid_closed_form():
    D, v, a = 100.0, 20.0, 40.0
    p = tj.trapezoid(D, v, a)
    assert p.T == pytest.approx(D / v + v / a)
    s, vv, aa = p.at(p.T)
    assert (s, vv) == pytest.approx((D, 0.0), abs=1e-9)
    assert p.at(v / a)[1] == pytest.approx(v)
    tri = tj.trapezoid(5.0, v, a)           # triangular: never reaches v
    assert tri.T == pytest.approx(2 * math.sqrt(5.0 / a)) and tri.at(tri.T / 2)[1] == pytest.approx(math.sqrt(5.0 * a))


@pytest.mark.parametrize("D", [2.0, 30.0, 400.0])
def test_scurve_limits_and_distance(D):
    v, a, j = 50.0, 100.0, 800.0
    p = tj.scurve(D, v, a, j)
    s, vv, aa = p.at(p.T)
    assert s == pytest.approx(D, abs=1e-9) and vv == pytest.approx(0, abs=1e-9) and aa == pytest.approx(0, abs=1e-9)
    ts = np.linspace(0, p.T, 4001)
    sva = np.array([p.at(t) for t in ts])
    assert sva[:, 1].max() <= v + 1e-9 and np.abs(sva[:, 2]).max() <= a + 1e-9
    assert np.all(np.diff(sva[:, 0]) >= -1e-12)           # monotone
    jerk = np.diff(sva[:, 2]) / np.diff(ts)
    assert np.abs(jerk).max() <= j * 1.01
    if D == 400.0:           # all limits reached: T = D/v + v/a + a/j (classic closed form)
        assert p.T == pytest.approx(D / v + v / a + a / j, rel=1e-9)


def test_ptp_synchronised_respects_every_joint_limit():
    q0, q1 = {"a": 0, "b": 10, "c": 0}, {"a": 90, "b": -20, "c": 5}
    vm, am, jm = {"a": 60, "b": 30, "c": 10}, {"a": 200, "b": 150, "c": 50}, {"a": 2000, "b": 1500, "c": 500}
    for prof in ("trapezoid", "scurve"):
        tr = tj.ptp(q0, q1, vm, am, jm, prof, dt=0.002)
        chk = tj.check_limits(tr, vm, am, jm if prof == "scurve" else None)
        assert chk["ok"], chk
        assert tr.q[-1] == pytest.approx([90, -20, 5], abs=1e-6) and tr.qd[-1] == pytest.approx([0, 0, 0], abs=1e-6)
        assert max(chk["v"], chk["a"]) > 0.98            # the binding joint actually uses its limit (profile not needlessly slow)
    tr = tj.ptp(q0, q1, vm, am)
    assert tr.info["duration"] >= max(np.array([90, 30, 5.0]) / np.array([60, 30, 10]))        # can't beat the pure velocity bound


def test_via_stop_and_blend():
    pts = [{"a": 0, "b": 0}, {"a": 40, "b": 20}, {"a": 30, "b": 70}, {"a": 90, "b": 60}]
    vm, am, jm = 50, 120, 1200
    stop = tj.via(pts, vm, am, jm, "stop", "scurve", dt=0.002)
    assert tj.check_limits(stop, vm, am, jm)["ok"]
    for t, p in zip(stop.via_t, pts):
        assert stop.at(t) == pytest.approx(p, abs=1e-6)
    i = int(np.searchsorted(stop.t, stop.via_t[1])); assert np.abs(stop.qd[i]).max() < 1e-6      # rests at the via
    bl = tj.via(pts, vm, am, jm, "blend", "scurve", dt=0.002)
    assert tj.check_limits(bl, vm, am)["ok"]
    for t, p in zip(bl.via_t, pts):
        assert bl.at(t) == pytest.approx(p, abs=0.05)          # passes through the vias (interpolation of the sampled path)
    assert bl.info["duration"] < stop.info["duration"]       # not stopping is faster
    assert np.abs(bl.qd[len(bl.t) // 3]).max() > 1.0          # genuinely moving at an interior point


# ---------------- swept volume + path collision (CAD)
def _cyl(r, h, x, y):
    from build123d import Cylinder, Pos
    return Pos(x, y, h / 2) * Cylinder(r, h)


def test_swept_volume_cylinder_arc_closed_form():
    R, h, d, alpha = 8.0, 10.0, 40.0, 90.0
    V, T = mm._tessellate(_cyl(R, h, d, 0), 0.02)
    poses = []
    for a in np.linspace(0, alpha, 61):
        c, s = math.cos(math.radians(a)), math.sin(math.radians(a))
        M = np.eye(4); M[:2, :2] = [[c, -s], [s, c]]
        poses.append({"c": M})
    vol = mm.swept_volume({"c": (V, T)}, poses, pitch=0.5)
    exact = (2 * math.radians(alpha) * d * R + math.pi * R ** 2) * h
    assert vol == pytest.approx(exact, rel=0.025)
    one = mm.swept_volume({"c": (V, T)}, poses[:1], pitch=0.5)
    assert one == pytest.approx(math.pi * R * R * h, rel=0.02)


def _arm_checker(post_xy, post_r=5.0, arm_r=6.0, d=50.0):
    """Cylinder 'arm' rotating about the z axis at radius d (revolute joint 'j' at the origin) and a fixed post at post_xy."""
    from oresme.tools import mechanism as mc
    links = {"arm": [_cyl(arm_r, 20, d, 0)], "post": [_cyl(post_r, 20, *post_xy)]}
    m = mc.validate_mech({"joints": [{"name": "j", "type": "revolute", "parent": "world", "child": "arm", "axis": [0, 0, 1], "origin": [0, 0, 0], "range": [-180, 180]}],
                          "drive": {"joint": "j"}}, ["arm", "post"])
    return tj.mech_checker(m, links, tol_mm3=0.5)


def test_sweep_clearance_closed_form():
    d, arm_r, post_r = 50.0, 6.0, 5.0
    c = math.cos(math.radians(45)); s = math.sin(math.radians(45))
    ck = _arm_checker(((d + 25) * c, (d + 25) * s), post_r, arm_r, d)
    # post on the 45 deg ray at radius d + 25: closest approach of the arm (at 45 deg) = 25 - arm_r - post_r
    best = min(ck.min_clearance({"j": a})[0] for a in np.arange(0, 91, 3.0))
    assert best == pytest.approx(25 - arm_r - post_r, abs=0.05)


def test_path_collision_first_pose_and_clear_verdict():
    d = 50.0
    ck = _arm_checker((d * math.cos(math.radians(60)), d * math.sin(math.radians(60))), 5.0, 6.0, d)       # post sits ON the path at 60 deg
    res = tj.check_path(ck, [{"j": 0.0}, {"j": 90.0}], ["j"], max_step=3.0)
    assert res["verdict"] == "collision" and res["pair"] == ("arm", "post")
    # first overlap when centre distance = arm_r + post_r = 11 on an arc of radius 50: angle = 60 - 2 asin(11/100) deg
    first = 60 - 2 * math.degrees(math.asin(11 / (2 * d)))
    assert res["first_pose"]["j"] == pytest.approx(first, abs=0.1)
    assert res["path_s"] == pytest.approx(first / 90, abs=0.01)
    clear = tj.check_path(ck, [{"j": 0.0}, {"j": 40.0}], ["j"], max_step=3.0)
    assert clear["verdict"] == "clear" and clear["first_pose"] is None
    lim = tj.check_path(ck, [{"j": 0.0}, {"j": 40.0}], ["j"], 3.0, limits={"j": (0, 30)})
    assert lim["verdict"] == "limit" and lim["first_pose"]["j"] > 30
    tr = tj.ptp({"j": 0.0}, {"j": 90.0}, 60, 200, profile="trapezoid", dt=0.01)
    ct = tj.check_trajectory(ck, tr, max_step=3.0)
    assert ct["verdict"] == "collision" and 0 < ct["t_s"] < tr.t[-1]
    assert tr.at(ct["t_s"])["j"] == pytest.approx(first, abs=1.0)


# ---------------- harness integration (case["extra"] through run_isolated / analyze_pose)
ARMPOST = '''from build123d import *
base = Pos(0, 0, -2) * Cylinder(15, 4)
base.label = "base"
arm = Pos(50, 0, 10) * Cylinder(6, 20)
arm.label = "arm"
post = Pos(%s, %s, 10) * Cylinder(5, 20)
post.label = "post"
result = Compound(children=[base, arm, post])
MECH = {"joints": [{"name": "swing", "type": "revolute", "parent": "base", "child": "arm", "axis": [0, 0, 1], "origin": [0, 0, 0], "range": [0, 120]}],
        "drive": {"joint": "swing"}, "rigid": {"post": "base"}}
'''


def test_run_case_extras_swept_volume_clearance_trajectory(tmp_path):
    import json
    from oresme.tools import mechanism as mc
    from oresme.tools.cad import run_cad_script
    c45 = (75 * math.cos(math.radians(45)), 75 * math.sin(math.radians(45)))
    res = run_cad_script(ARMPOST % c45, tmp_path, 1.24)
    mech = json.loads((tmp_path / "mech.json").read_text())
    case = {"joint": "swing", "range": [0, 90], "steps": 6, "extra": {"swept_volume": {"labels": ["arm"], "pitch_mm": 0.5}, "clearance": True,
            "trajectory": {"waypoints": [{"swing": 0}, {"swing": 80}], "vmax": 60, "amax": 200}}}
    out = {k: v for k, v, *_ in mc.run_isolated(res.step_path, mech, case, {}, 1.24)}
    exact = (2 * math.radians(90) * 50 * 6 + math.pi * 36) * 20
    assert out["swept_volume_mm3"] == pytest.approx(exact, rel=0.02)
    # arm centre at radius 50 passes the post (centre radius 75, 45 deg): clearance 25 - 6 - 5 = 14 (the 45 deg pose lies inside the swept 0..90 range)
    assert out["sweep_min_clearance_mm"] == pytest.approx(14.0, abs=0.7)
    assert out["traj_collision_free"] == 1.0 and out["traj_duration_s"] == pytest.approx(80 / 60 + 60 / 200, rel=0.02)
    hit = ARMPOST % (50 * math.cos(math.radians(40)), 50 * math.sin(math.radians(40)))
    res2 = run_cad_script(hit, tmp_path / "b", 1.24)
    mech2 = json.loads((tmp_path / "b" / "mech.json").read_text())
    out2 = {k: v for k, v, *_ in mc.run_isolated(res2.step_path, mech2, {"joint": "swing", "range": [0, 90], "steps": 6, "extra": {"trajectory": {"waypoints": [{"swing": 0}, {"swing": 80}], "vmax": 60, "amax": 200}}}, {}, 1.24)}
    assert out2["traj_collision_free"] == 0.0 and 0 < out2["traj_first_collision_t_s"] < 80 / 60 + 0.3


def test_analyze_pose_extras_end_to_end():
    r = planar2([0, 1, 0])
    for j in r["joints"]:
        j.update({"lower": -90, "upper": 90, "velocity": 120})
    out = rb.analyze_pose(r, {"id": "P", "joints": {"j1": 10, "j2": 30}, "payload_kg": 0.1, "extra": {
        "workspace": {"n": 100000}, "jacobian": {}, "gravity_hold": True,
        "trajectory": {"waypoints": [{"j1": 0, "j2": 0}, {"j1": 60, "j2": -40}, {"j1": 20, "j2": 50}], "vmax": 120, "amax": 600, "mode": "stop", "profile": "trapezoid"}}}, simulate=False)
    k = out["metrics"]
    for name in ("workspace_volume_m3", "jacobian_cond_max", "manipulability_min", "gravity_hold_margin_min", "gravity_hold_torque_nm", "joint_peak_torque_nm",
                 "joint_peak_speed_deg_s", "path_duration_s", "sim_inverse_torque_peak_nm"):
        assert name in k, name
    assert k["sim_inverse_torque_peak_nm"][1] == "simulated" and k["joint_peak_torque_nm"][1] == "calculated"
    assert k["sim_inverse_torque_peak_nm"][0] == pytest.approx(k["joint_peak_torque_nm"][0], rel=0.05)      # 60 decimated samples vs full-rate peak
    assert k["joint_peak_speed_deg_s"][0] <= 120 + 1e-6
    # metrics are registered with units in the harness spec, and are per-case
    from oresme.harness import spec
    for name in k:
        assert name in spec.METRICS and name in spec.PER_POSE, name
    for name in ("swept_volume_mm3", "sweep_min_clearance_mm", "cam_max_pressure_angle_deg", "traj_collision_free"):
        assert name in spec.METRICS and name in spec.PER_MOTION
