import json
import math
import xml.etree.ElementTree as ET

import pytest

from oresme.agent.runner import run_agent
from oresme.harness.requirements import Evidence, Requirement
from oresme.harness.spec import ActuatorCase, PoseCase, ProjectSpec, spec_from_dict
from oresme.providers.base import Completion
from oresme.tools import actuators as act
from oresme.tools import robot as rb

G = act.G
ARM = {"name": "arm", "links": [{"name": "base", "mass_g": 1, "length_mm": 1}, {"name": "l1", "mass_g": 400, "length_mm": 200},
                                {"name": "l2", "mass_g": 200, "length_mm": 150}],
       "joints": [{"name": "j1", "parent": "base", "child": "l1", "axis": [0, 1, 0], "torque_max_nm": 3},
                  {"name": "j2", "parent": "l1", "child": "l2", "axis": [0, 1, 0], "origin_xyz_mm": [200, 0, 0], "torque_max_nm": 2}],
       "tip": {"link": "l2", "xyz_mm": [150, 0, 0]}}


def tool(name, **args):
    return "```tool\n" + json.dumps({"tool": name, "args": args}) + "\n```"


class Script:
    name = "script"
    def __init__(self, replies): self.replies = list(replies)
    def available(self): return True
    def complete(self, messages): return Completion(self.replies.pop(0), "script")


def test_motor_db_size_and_sources():
    db = act.motors()
    assert len(db) >= 20 and all(m["source"].startswith("http") and "assumed_typical" in m for m in db.values())
    assert sum(m["type"] == "stepper" for m in db.values()) >= 8
    assert {"nema17", "nema23"} <= {m["family"] for m in db.values()}


def test_required_torque_closed_form():
    r = act.required_torque(inertia_kgm2=0.002, alpha_rad_s2=50, mass_kg=1.0, arm_m=0.1, friction_nm=0.01, safety=2.0)
    assert r.value == pytest.approx((0.002 * 50 + 1.0 * G * 0.1 + 0.01) * 2.0) and r.evidence == "calculated" and r.assumptions
    with pytest.raises(ValueError):
        act.required_torque(safety=0.5)


def test_stepper_pullout_and_drives():
    m = act.get_motor("17HS4401")
    assert act.torque_at_speed(m, 0) == pytest.approx(0.9 * m["holding_torque_nm"])
    assert act.torque_at_speed(m, 5000) == 0.0                 # beyond the curve
    assert act.torque_at_speed(m, 200) == pytest.approx(0.5 * (0.8 + 0.62) * 0.4)   # linear interpolation 100..300 rpm
    assert act.stepper_pullout_check(m, 0.1, 600)["ok"] and not act.stepper_pullout_check(m, 0.3, 1000)["ok"]
    ls = act.leadscrew_drive(100, 40, 8, efficiency=0.4)
    assert ls["torque_static_nm"] == pytest.approx(100 * 0.008 / (2 * math.pi * 0.4)) and ls["rpm"] == pytest.approx(300)
    bd = act.belt_drive(10, 100, 6.37)
    assert bd["torque_static_nm"] == pytest.approx(10 * 0.00637 / 0.95)
    assert act.rms_torque([(1, 1), (0, 3)]) == pytest.approx(0.5)
    assert act.battery_runtime(2000, 11.1, 10, 0.8, 0.85).value == pytest.approx(2 * 11.1 * 0.8 * 0.85 / 10)


def test_ratio_selection_and_thermal():
    best = act.select_ratio("17HS4401", load_torque_nm=0.5, load_rpm=60, load_inertia_kgm2=0.001)["best"]
    assert best and best["ratio"] > 1 and best["available_nm"] >= best["motor_torque_nm"]
    assert act.select_ratio("17HS4401", 50.0, 60)["best"] is None
    assert act.motor_thermal_check("17HS4401", 0.1)["ok"] and not act.motor_thermal_check("17HS4401", 0.9)["ok"]


def test_size_load_case_2kg_nema17():
    s = act.size_load_case({"mass_kg": 2, "speed_mm_s": 100, "drive": {"type": "leadscrew", "lead_mm": 8}}, "17HS4401")
    T = 2 * G * 0.008 / (2 * math.pi * 0.4) * 1.5       # static torque x safety (no accel)
    assert s.metrics["motor_torque_margin"] == pytest.approx(act.torque_at_speed(act.get_motor("17HS4401"), 750) / T, rel=1e-6)


def test_two_link_static_torque_and_reach():
    g = G
    props = rb.with_payload(ARM, rb.all_props(ARM), 0.5)
    tau = rb.static_torques(ARM, props, {"j1": 0, "j2": 0})
    assert abs(tau["j1"]) == pytest.approx((0.4 * 0.1 + 0.2 * 0.275 + 0.5 * 0.35) * g, rel=1e-9)
    assert abs(tau["j2"]) == pytest.approx((0.2 * 0.075 + 0.5 * 0.15) * g, rel=1e-9)
    # arm raised 90 deg: gravity torque about the horizontal axis vanishes
    assert abs(rb.static_torques(ARM, props, {"j1": 90, "j2": 0})["j1"]) < 1e-9
    assert abs(rb.tip_position(ARM, {"j1": 90, "j2": 0})[2]) == pytest.approx(0.35, abs=1e-9)
    ws = rb.sample_workspace(ARM)
    assert ws["reach"].max() * 1000 == pytest.approx(350.0, abs=0.5)


def test_analyze_pose_labels_and_mujoco():
    a = rb.analyze_pose(ARM, {"joints": {"j1": 0, "j2": 0}, "payload_kg": 0.5, "reach_mm": 300})
    assert a["metrics"]["joint_torque_nm"] == (pytest.approx(2.6478, abs=1e-3), "calculated") and a["metrics"]["payload_ok"][0] == 1.0
    if rb.mujoco is not None:
        ev = {k: v[1] for k, v in a["metrics"].items()}
        assert ev["sim_peak_joint_torque_nm"] == ev["tip_deflection_mm"] == "simulated"
        assert a["metrics"]["sim_peak_joint_torque_nm"][0] == pytest.approx(2.6478 * 1.2, rel=0.02)   # +20 % mass case
    assert rb.analyze_pose(ARM, {"joints": {"j1": 0, "j2": 0}, "payload_kg": 0.5, "torque_limit_nm": 1.0}, simulate=False)["metrics"]["payload_ok"][0] == 0.0


def test_urdf_parses_with_cad_mass(tmp_path):
    from build123d import Box, export_step
    export_step(Box(10, 20, 30), str(tmp_path / "b.step"))
    r = {"name": "r", "links": [{"name": "base", "solid": 0, "step": str(tmp_path / "b.step"), "density_g_cm3": 2.7}, {"name": "l", "mass_g": 100, "length_mm": 50}],
         "joints": [{"name": "j", "parent": "base", "child": "l", "axis": [0, 0, 1], "lower": -90, "upper": 90, "torque_max_nm": 1, "origin_xyz_mm": [0, 0, 15]}]}
    out = rb.write_urdf(r, tmp_path / "o")
    root = ET.parse(out["urdf"]).getroot()
    m = {l.get("name"): float(l.find("inertial/mass").get("value")) for l in root.findall("link")}
    assert m["base"] == pytest.approx(0.0162, rel=1e-6)      # 6 cm3 x 2.7 g/cm3
    assert m["l"] == pytest.approx(0.1)
    ixx = float(root.find("link/inertial/inertia").get("ixx"))
    assert ixx == pytest.approx(0.0162 / 12 * (0.02**2 + 0.03**2), rel=1e-6)
    assert float(root.find("joint/limit").get("upper")) == pytest.approx(math.pi / 2)
    assert (tmp_path / "o" / "meshes" / "base.stl").exists()
    assert ET.parse(rb.write_sdf(ARM, tmp_path / "o")).getroot().find("model") is not None


def test_spec_owns_cases_and_agent_records_evidence(tmp_path):
    d = {"objective": "arm", "material": "PLA", "requirements": [
        {"id": "R1", "text": "margin", "metric": "motor_torque_margin@A1", "comparator": ">=", "target": 1},
        {"id": "R2", "text": "payload", "metric": "payload_ok@P1", "comparator": "==", "target": 1},
        {"id": "R3", "text": "reach", "metric": "reach_mm@P1", "comparator": ">=", "target": 300}],
        "actuator_cases": [{"id": "A1", "motor": "nema17", "load": {"mass_kg": 2, "speed_mm_s": 100, "drive": {"type": "leadscrew", "lead_mm": 8}}}],
        "pose_cases": [{"id": "P1", "payload_kg": 0.5, "reach_mm": 300}]}
    spec = spec_from_dict(d)
    assert isinstance(spec.actuator_cases[0], ActuatorCase) and isinstance(spec.pose_cases[0], PoseCase)
    p = Script([tool("set_robot", robot=ARM), tool("size_motor", case="A1", motor="17HS4401"), tool("size_motor", case="A1", motor="17HS19-2004S1"),
                tool("robot_check", case="P1", payload_kg=0.001),   # bad arg: payload is spec-owned
                tool("robot_check", case="P1"), tool("finish")])
    res = run_agent(spec, p, tmp_path, max_steps=7)
    led = res.state.ledger
    assert led["motor_torque_margin@A1"][0].evidence == Evidence.CALCULATED
    assert led["motor_torque_margin@A1"][0].value > 1 and "17HS19" in led["motor_torque_margin@A1"][0].source   # latest call wins, family member
    assert led["payload_ok@P1"][0].value == 1.0 and led["reach_mm@P1"][0].value == pytest.approx(350, abs=0.5)
    if rb.mujoco is not None:
        assert led["tip_deflection_mm@P1"][0].evidence == Evidence.SIMULATED
    from oresme.harness.validation import validate
    assert validate(spec.requirements, res.state.current_measurements()).all_pass   # spec requirements met by current-design measurements


def test_agent_cannot_pick_motor_outside_family_or_unknown_case(tmp_path):
    spec = spec_from_dict({"objective": "x", "requirements": [], "actuator_cases": [
        {"id": "A1", "motor": "nema17", "load": {"mass_kg": 2, "speed_mm_s": 100, "drive": {"type": "leadscrew", "lead_mm": 8}}}]})
    p = Script([tool("size_motor", case="A1", motor="34HS46-4204S"), tool("size_motor", case="A9")])
    res = run_agent(spec, p, tmp_path, max_steps=2)
    assert not any(k.endswith("@A1") for k in res.state.ledger)
