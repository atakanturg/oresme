import math

import pytest

from oresme.tools import mech_demos as md
from oresme.tools import mechanism as mc
from oresme.tools import mech_library as ml


def test_cam_demo_motion_case_matches_closed_form(tmp_path):
    info = md.build("cam_follower", tmp_path, gif=False)
    d = info["demo"]
    out = {k: v for k, v, *_ in mc.run_isolated(info["step"], info["mech"], {"joint": "cam", "range": [0, 360], "steps": 8, "tol_mm3": 5.0,
                                                                          "extra": {"cam": d["cam"]}}, {}, 1.24)}
    ref = ml.cam_metrics(d["cam"]["lift"], d["cam"]["base_radius_mm"], d["cam"]["roller_radius_mm"], 0.0, motion="cycloidal")
    assert out["cam_max_pressure_angle_deg"] == pytest.approx(ref["cam_max_pressure_angle_deg"])
    assert out["follower_stroke_mm"] == pytest.approx(16.0, abs=1e-6)


def test_geneva_and_planetary_demo_ratios(tmp_path):
    g = md.build("geneva_drive", tmp_path, gif=False)
    assert mc.joint_values(g["mech"], {"driver": 360})["wheel"] == pytest.approx(60.0)
    p = md.build("planetary_gear", tmp_path, gif=False)
    v = mc.joint_values(p["mech"], {"sun": 100.0})
    assert 100.0 * 24 / 96 == pytest.approx(v["carrier"])                      # ring fixed: w_c = w_s Zs/(Zs+Zr)
    assert v["carrier"] + v["planet"] == pytest.approx(ml.planetary_speeds(24, 72, sun=100.0, ring=0.0)["planet"])
