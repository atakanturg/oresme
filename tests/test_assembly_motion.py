import csv
import json
import math

import pytest

from oresme.tools import mechanism as mc
from oresme.tools.cad import run_cad_script

HINGE = '''from build123d import *
base = Pos(30, 20, 10) * Box(60, 40, 20) - Pos(30, 20, 12) * Box(56, 36, 20)
base.label = "base"
lid = Pos(30, 20, 21.05) * Box(60, 40, 2)
lid.label = "lid"
result = Compound(children=[base, lid])
MECH = {"joints": [{"name": "hinge", "type": "revolute", "parent": "base", "child": "lid", "axis": [-1, 0, 0], "origin": [30, %s, 21.0], "range": [0, 120]}],
        "drive": {"joint": "hinge"}}
'''


def _sweep(tmp_path, hy, rng=(0, 100)):
    r = run_cad_script(HINGE % hy, tmp_path, 1.27)
    mech = json.loads((tmp_path / "mech.json").read_text())
    return {k: v for k, v, *_ in mc.run_isolated(r.step_path, mech, {"joint": "hinge", "range": list(rng), "steps": 8}, {}, 1.27)}


def test_hinge_sweep_clean_and_colliding(tmp_path):
    ok = _sweep(tmp_path / "a", 44.0)           # axis behind the box at lid mid-height: opens freely
    assert ok["motion_max_interference_mm3"] == 0 and ok["achieved_range"] == pytest.approx(100, abs=0.01)
    bad = _sweep(tmp_path / "b", 34.0)      # axis over the box wall: the lid rear edge swings into the base
    assert bad["motion_max_interference_mm3"] > 10 and bad["achieved_range"] < 60


def test_declared_limit_clamps_range(tmp_path):
    r = run_cad_script(HINGE % 44.0, tmp_path, 1.27)
    mech = json.loads((tmp_path / "mech.json").read_text()); mech["joints"][0]["range"] = [0, 70]
    m = {k: v for k, v, *_ in mc.run_isolated(r.step_path, mech, {"joint": "hinge", "range": [0, 100], "steps": 8}, {}, 1.27)}
    assert m["achieved_range"] == pytest.approx(70, abs=0.05)


def fourbar(r0, r1, r2, r3, th=70):
    t = math.radians(th)
    B = (r1 * math.cos(t), r1 * math.sin(t)); D = (r0, 0.0)
    dx, dy = D[0] - B[0], D[1] - B[1]; d = math.hypot(dx, dy)
    a = (r2**2 - r3**2 + d**2) / (2 * d); h = math.sqrt(r2**2 - a**2)
    C = (B[0] + a * dx / d - h * dy / d, B[1] + a * dy / d + h * dx / d)
    L = ["ground", "crank", "coupler", "rocker"]
    return mc.validate_mech({"joints": [
        {"name": "crank", "type": "revolute", "parent": "ground", "child": "crank", "axis": [0, 0, 1], "origin": [0, 0, 0]},
        {"name": "coupler", "type": "revolute", "parent": "crank", "child": "coupler", "axis": [0, 0, 1], "origin": [*B, 0]},
        {"name": "rocker", "type": "revolute", "parent": "ground", "child": "rocker", "axis": [0, 0, 1], "origin": [r0, 0, 0]}],
        "drive": {"joint": "crank"}, "loops": [{"a": "coupler", "b": "rocker", "point": [*C, 0]}]}, L)


def test_four_bar_matches_closed_form():
    r0, r1, r2, r3 = 100, 35, 90, 80          # Grashof crank-rocker (35 + 100 <= 90 + 80)
    k = mc.kinematics(fourbar(r0, r1, r2, r3), list(range(0, 361, 2)), "rocker")
    f = lambda d: math.degrees(math.acos((r3**2 + r0**2 - d**2) / (2 * r3 * r0)))
    assert k["output_angle_range_deg"] == pytest.approx(abs(f(r2 - r1) - f(r2 + r1)), abs=0.05)
    mu = math.degrees(math.acos((r2**2 + r3**2 - (r0 - r1)**2) / (2 * r2 * r3)))
    assert k["min_transmission_angle_deg"] == pytest.approx(mu, abs=0.1)
    assert k["closure_feasible_fraction"] == 1 and k["singularity_flag"] == 0


def test_non_grashof_cannot_turn_fully():
    k = mc.kinematics(fourbar(100, 70, 60, 50), list(range(0, 361, 5)), "rocker")      # 70 + 100 > 60 + 50: crank locks
    assert k["closure_feasible_fraction"] < 1 and k["singularity_flag"] == 1


def test_gear_ratio_and_poses():
    L = ["g1", "g2", "g3"]
    m = mc.validate_mech({"joints": [
        {"name": "a", "type": "revolute", "parent": "world", "child": "g1", "axis": [0, 0, 1], "origin": [0, 0, 0]},
        {"name": "b", "type": "gear", "parent": "g1", "child": "g2", "axis": [0, 0, 1], "origin": [60, 0, 0], "teeth": [20, 40]},
        {"name": "c", "type": "gear", "parent": "g2", "child": "g3", "axis": [0, 0, 1], "origin": [110, 0, 0], "teeth": [40, 10], "of": "b"}],
        "drive": {"joint": "a"}}, L)
    assert mc.gear_chain(m, "c") == pytest.approx(0.5 * 4)
    T = mc.poses(m, {"a": 90})
    assert T["g2"][:3, :3] @ [1, 0, 0] == pytest.approx([math.cos(math.radians(-45)), math.sin(math.radians(-45)), 0], abs=1e-9)
    assert mc.joint_values(m, {"a": 90})["b"] == pytest.approx(-45)


def test_mech_validation_errors():
    with pytest.raises(mc.MechError):
        mc.validate_mech({"joints": [{"name": "h", "type": "revolute", "parent": "base", "child": "nope"}]}, ["base", "lid"])


def test_exploded_bom_and_hardware(tmp_path):
    s = '''from build123d import *
asm = A.Assembly("demo")
plate = Pos(0, 0, -2) * Box(40, 40, 4); top = Pos(0, 0, 4) * Box(40, 40, 4)
asm.add("plate", plate, material="PETG"); asm.add("top", top, material="PETG")
for x in (-10, 10):
    asm.hardware("screw", "M3", 10, at=(x, 0, 8), direction="-z")
asm.hardware("bearing", "608", at=(0, 0, 8))
result = asm.compound()
'''
    r = run_cad_script(s, tmp_path, 1.24)
    rows = json.loads((tmp_path / "bom.json").read_text())
    screw = next(x for x in rows if x["standard"] == "ISO 4762 M3x10")
    assert screw["qty"] == 2 and {x["part"] for x in rows} >= {"plate", "top", "ISO 15 608"}
    assert {m.metric: m.value for m in r.measurements}["solid_count"] == 5
    import subprocess, sys
    out = tmp_path / "ex"
    p = subprocess.run([sys.executable, "-c", "import sys; from oresme.export import export_mechanical; from pathlib import Path; "
                        "p=Path(sys.argv[1]); print(export_mechanical(p, p/'ex').get('BOM.csv'), export_mechanical(p, p/'ex').get('exploded.step'))", str(tmp_path)],
                       capture_output=True, text=True)
    bom = list(csv.DictReader(open(out / "BOM.csv")))
    assert {"part", "qty", "material", "standard"} == set(bom[0]) and (out / "exploded.step").exists(), p.stderr[-300:]


def test_mechanism_check_ledger_and_staleness(tmp_path):
    from oresme.agent.state import DesignState
    from oresme.agent.tools import Toolbox
    from oresme.calc.materials import get_material
    from oresme.harness.history import ProjectHistory
    from oresme.harness.requirements import Requirement
    from oresme.harness.spec import ProjectSpec, motion_case_from_dict
    spec = ProjectSpec("hinge", "PETG", [Requirement("R1", "opens", "achieved_range@M1", ">=", 100, "")],
                       motion_cases=[motion_case_from_dict({"id": "M1", "joint": "hinge", "range": [0, 100], "steps": 6})])
    st = DesignState(spec, get_material("PETG"), tmp_path)
    tb = Toolbox(st, ProjectHistory(tmp_path))
    assert "error" in tb.call("mechanism_check", {"case": "M1"})            # nothing built
    tb.call("set_design", {"script": HINGE % 44.0}); tb.call("build", {})
    out = tb.call("mechanism_check", {"case": "M1"})
    assert "achieved_range@M1 = 100" in out and "PASS" in tb.call("status", {})
    assert "unknown motion case" in tb.call("mechanism_check", {"case": "X"})
    tb.call("set_design", {"script": HINGE % 34.0})                          # design changed: old result must not count
    assert "stale" in tb.call("status", {}) and "PASS" not in tb.call("status", {}).split("R1")[1][:12]
    tb.call("build", {})
    assert "no current measurement" in tb.call("finish", {})
