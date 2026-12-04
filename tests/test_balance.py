"""Closed-form / independent checks of tools/balance.py (support polygon, ZMP, LIPM, preview control, torque saturation)."""
import math

import numpy as np
import pytest

from oresme.tools import balance as B

G = B.G


def test_convex_hull_drops_interior_and_collinear_points():
    pts = [(0, 0), (1, 0), (1, 1), (0, 1), (0.5, 0.5), (0.5, 0), (0.2, 0.9)]
    h = B.convex_hull(pts)
    assert sorted(map(tuple, h)) == [(0, 0), (0, 1), (1, 0), (1, 1)]


def test_signed_margin_unit_square():
    sq = B.convex_hull([(0, 0), (1, 0), (1, 1), (0, 1)])
    assert B.signed_margin((0.5, 0.5), sq) == pytest.approx(0.5)
    assert B.signed_margin((0.9, 0.5), sq) == pytest.approx(0.1)
    assert B.signed_margin((1.2, 0.5), sq) == pytest.approx(-0.2)
    assert B.signed_margin((1.3, 1.4), sq) == pytest.approx(-math.hypot(0.3, 0.4))     # nearest feature is the corner
    assert B.signed_margin((1.0, 0.5), sq) == pytest.approx(0.0, abs=1e-12)


def test_static_stability_margin_two_feet():
    # two 0.13 x 0.07 m soles with centres 0.13 m apart in y: support polygon is the hull of both
    pts = [(x, y) for y in (-0.065 - 0.035, -0.065 + 0.035, 0.065 - 0.035, 0.065 + 0.035) for x in (-0.05, 0.08)]
    assert B.static_stability_margin((0.015, 0.0), pts) == pytest.approx(0.065)     # nearest edge: x = -0.05 (0.065 away) vs x=0.08 (0.065)
    assert B.static_stability_margin((0.08 + 0.01, 0.0), pts) == pytest.approx(-0.01)
    assert B.static_stability_margin((0.0, 0.0), pts) > 0


def test_tipping_condition_rigid_body_on_foot():
    """A rigid body of mass m resting on a flat foot of half-length a, COM offset d: the ZMP equals the COM projection and the body is stable iff d < a."""
    a, d = 0.06, 0.045
    zmp = B.center_of_pressure([10.0, 20.0], [[-a, 0], [a, 0]])        # forces 10 N at the heel, 20 N at the toe
    assert zmp == pytest.approx([a / 3, 0])
    assert B.zmp_margin(zmp, [(-a, -0.03), (a, -0.03), (a, 0.03), (-a, 0.03)]) == pytest.approx(0.03)      # nearest edge is the y-edge (0.03) not the x-edge (a - a/3 = 0.04)
    assert B.static_stability_margin((d, 0), [(-a, -.03), (a, -.03), (a, .03), (-a, .03)]) == pytest.approx(a - d)


def test_lipm_step_matches_closed_form_and_zmp_identity():
    zc, x0, v0, p, T = 0.4, 0.01, 0.05, 0.0, 0.35
    w = math.sqrt(G / zc)
    x, v = B.lipm_step(x0, v0, p, zc, T)
    assert x == pytest.approx(x0 * math.cosh(w * T) + v0 / w * math.sinh(w * T))
    assert v == pytest.approx(x0 * w * math.sinh(w * T) + v0 * math.cosh(w * T))
    # independent: tiny-step explicit integration of x'' = w^2 (x - p)
    xs, vs, n = x0, v0, 200000
    for _ in range(n):
        vs += w * w * (xs - p) * (T / n)
        xs += vs * (T / n)
    assert xs == pytest.approx(x, rel=1e-4)
    assert B.lipm_zmp(x0, w * w * (x0 - p), zc) == pytest.approx(p)


def test_torque_saturation_ratio():
    tau = np.array([[1.0, 0.1], [2.0, 0.1], [4.0, -0.2], [4.1, 0.1]])
    r = B.torque_saturation_ratio(tau, [4.1, 0.2])
    assert r["peak_ratio"] == pytest.approx([1.0, 1.0])
    assert r["fraction_saturated"] == pytest.approx([0.25, 0.25])      # 4.0 >= .98*4.1 and 4.1; 0.2 only
    assert r["worst"] == pytest.approx(1.0)


def test_preview_control_tracks_step_zmp():
    dt, zc = 0.01, 0.35
    ref = np.concatenate([np.zeros(150), np.full(300, 0.05)])
    out = B.preview_com(ref, dt, zc, preview_s=1.2)
    assert out["zmp"][-1] == pytest.approx(0.05, abs=1e-3)           # settles on the reference
    assert out["x"][-1] == pytest.approx(0.05, abs=2e-3)
    # the achieved ZMP is the LIPM ZMP of the returned CoM trajectory
    assert np.allclose(out["zmp"], out["x"] - zc / G * out["a"], atol=1e-6)
    # preview: CoM starts moving BEFORE the ZMP step (anticipation)
    assert out["x"][140] > 1e-4
    assert np.abs(out["zmp"] - ref[:len(out["zmp"])]).mean() < 3e-3


def test_cop_from_mujoco_contacts_matches_com_projection():
    mujoco = pytest.importorskip("mujoco")
    xml = """<mujoco><option timestep="0.002"/><worldbody><geom type="plane" size="1 1 .1"/>
      <body pos="0 0 0.05"><freejoint/><geom type="box" size=".1 .05 .05" mass="0.001" friction="1"/>
      <geom type="sphere" size=".01" pos="0.06 0.01 0.0" mass="2.0" contype="0" conaffinity="0"/></body></worldbody></mujoco>"""
    m = mujoco.MjModel.from_xml_string(xml)
    d = mujoco.MjData(m)
    for _ in range(1500):
        mujoco.mj_step(m, d)
    fl = np.zeros(6)
    F, P = [], []
    for i in range(d.ncon):
        c = d.contact[i]
        mujoco.mj_contactForce(m, d, i, fl)
        Fw = c.frame.reshape(3, 3).T @ fl[:3]
        F.append(abs(Fw[2])); P.append(c.pos[:2])
    cop = B.center_of_pressure(F, P)
    com = d.subtree_com[1][:2]
    assert sum(F) == pytest.approx(m.body_mass.sum() * G, rel=1e-2)
    assert cop == pytest.approx(com, abs=2e-3)


def test_pose_extras_balance_closed_form():
    """PoseCase.extra['balance'] on a base + 0.5 kg arm rod: COM, support-polygon margin, LIPM ZMP margin and torque ratio by hand."""
    from oresme.tools import motion_metrics as mm
    from oresme.tools import robot as rb
    r = {"name": "t", "links": [{"name": "base", "mass_g": 1000, "length_mm": 0}, {"name": "arm", "mass_g": 500, "length_mm": 200, "radius_mm": 5}],
         "joints": [{"name": "j", "parent": "base", "child": "arm", "axis": [0, 1, 0], "torque_max_nm": 1.0}], "tip": {"link": "arm", "xyz_mm": [200, 0, 0]}}
    props = rb.all_props(r)
    feet = [{"link": "base", "points_mm": [[-50, -30, -100], [50, -30, -100], [50, 30, -100], [-50, 30, -100]]}]
    M, lines = mm.pose_extras(r, props, {"balance": {"feet": feet, "joints": {"j": 0.0}, "com_accel_m_s2": [-3.0, 0.0]}, "gravity_hold": False})
    xcom = 0.5 * 0.1 / 1.5
    assert M["static_stability_margin"][0] == pytest.approx(0.05 - xcom)
    zmp = xcom + 0.1 / G * 3.0                                  # COM height above the soles is 0.1 m
    assert M["zmp_margin"][0] == pytest.approx(0.05 - zmp)
    assert M["torque_saturation_ratio"][0] == pytest.approx(0.5 * G * 0.1 / 1.0)
    from oresme.harness import spec
    for k in ("static_stability_margin", "zmp_margin", "torque_saturation_ratio"):
        assert k in spec.METRICS and k in spec.PER_POSE
