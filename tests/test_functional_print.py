import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
import sys
sys.path.insert(0, str(ROOT / "lab"))
from functional_print import FingerLoad, analytic_load, evaluate


def test_independent_finger_load_screen_matches_beam_equations():
    r = analytic_load()
    assert r["root_moment_nmm"] == pytest.approx(275)
    assert r["bending_stress_mpa"] == pytest.approx(2.1484375)
    assert r["tip_deflection_mm"] == pytest.approx(0.2707926432, rel=1e-8)
    assert r["screening_safety_factor"] == pytest.approx(45 / 2.1484375)


def test_load_screen_rejects_nonphysical_parameters():
    with pytest.raises(ValueError):
        analytic_load(FingerLoad(span_mm=0))


def test_locked_real_joint_geometry_fails_motion_check(tmp_path):
    import json as _json
    from oresme.tools.cad import run_cad_script
    from oresme.tools.mechanism import run_isolated

    source = (ROOT / "lab/projects/print/finger_gripper_reference.py").read_text()
    locked = source.replace('"range": [0, 70]', '"range": [0, 0]')
    built = run_cad_script(locked, tmp_path / "locked")
    mech = _json.loads(built.step_path.with_name("mech.json").read_text())
    rows = run_isolated(built.step_path, mech, {"id": "FLEX", "joint": "flex", "range": [0, 70], "steps": 14,
                                                "tol_mm3": 1.0, "pivots": {"flex": [28, 0, 10]}})
    values = {name: value for name, value, *_ in rows}
    assert values["achieved_range"] < 65


def test_short_stub_real_geometry_fails_finger_length_gate(tmp_path):
    from oresme.tools.cad import run_cad_script

    source = (ROOT / "lab/projects/print/finger_gripper_reference.py").read_text()
    stub = source.replace("Pos(56, 0, 10) * Box(56, 8, 10)", "Pos(36, 0, 10) * Box(16, 8, 10)")
    stub = stub.replace("Pos(84, 0, 10)", "Pos(44, 0, 10)")
    result = run_cad_script(stub, tmp_path)
    metrics = {m.metric: m.value for m in result.measurements}
    assert metrics["part_bbox_x_mm@finger"] < 60


def test_task_has_frozen_motion_load_and_per_part_print_acceptance():
    task = json.loads((ROOT / "lab/projects/print/finger_gripper_task.json").read_text())
    spec = task["spec"]
    assert spec["motion_cases"][0]["range"] == [0, 70]
    assert spec["motion_cases"][0]["pivots"]["flex"] == [28, 0, 10]
    assert spec["load_cases"][0]["loads"][0]["force"] == [0, 0, -5]
    assert spec["load_cases"][0]["part"] == "finger"
    reqs = {r["metric"] for r in spec["requirements"]}
    assert {"support_fraction", "mesh_watertight", "safety_factor@LC1",
            "deflection_mm@LC1", "achieved_range@FLEX", "part_bbox_x_mm@finger",
            "part_bbox_y_mm@finger", "max_hole_diameter_mm"} <= reqs
    assert spec["supports_allowed"] is True
    from oresme.harness.spec import spec_from_dict
    assert spec_from_dict(spec).load_cases[0].part == "finger"


def test_selected_part_fea_matches_standalone_and_full_assembly_fails_floating(tmp_path):
    from oresme.agent.analysis import fea_measurements
    from oresme.calc.materials import get_material
    from oresme.harness.spec import LoadCase
    from oresme.tools.cad import run_cad_script
    from oresme.tools.fea import FeaError, load_parts

    assembled = """from build123d import *
a = Pos(50, 0, 5) * Box(100, 10, 10); a.label = 'beam'
b = Pos(150, 0, 5) * Box(10, 10, 10); b.label = 'floating'
result = Compound(children=[a,b])
"""
    standalone = """from build123d import *
result = Pos(50, 0, 5) * Box(100, 10, 10)
"""
    lc = LoadCase("LC1", [{"axis": "x", "side": "min", "tol": 0.3}],
                  [{"axis": "x", "side": "max", "tol": 0.3, "force": [0, 0, -5]}],
                  "beam payload screen", part="beam")
    asm_step = run_cad_script(assembled, tmp_path / "assembly").step_path
    solo_step = run_cad_script(standalone, tmp_path / "solo").step_path
    mat = get_material("PETG")
    parts = load_parts(asm_step)
    selected, _notes, _n = fea_measurements(asm_step, mat, lc, 5.0, parts=parts,
                                            part_mats={"beam": mat, "floating": mat})
    solo, _notes, _n = fea_measurements(solo_step, mat, LoadCase("LC1", lc.fixed, lc.loads), 5.0)
    assert selected["deflection_mm@LC1"].value == pytest.approx(solo["deflection_mm@LC1"].value, rel=1e-8)
    assert selected["safety_factor@LC1"].value == pytest.approx(solo["safety_factor@LC1"].value, rel=1e-8)
    with pytest.raises(FeaError, match="FLOATING"):
        fea_measurements(asm_step, mat, LoadCase("LC1", lc.fixed, lc.loads), 5.0)


def test_thin_real_beam_geometry_fails_payload_limit(tmp_path):
    from oresme.agent.analysis import fea_measurements
    from oresme.calc.materials import get_material
    from oresme.harness.spec import LoadCase
    from oresme.tools.cad import run_cad_script

    thin = "from build123d import *\nresult = Pos(50,0,0.5) * Box(100,10,1)\n"
    step = run_cad_script(thin, tmp_path).step_path
    lc = LoadCase("LC1", [{"axis":"x","side":"min","tol":0.3}],
                  [{"axis":"x","side":"max","tol":0.3,"force":[0,0,-5]}])
    out, _notes, _n = fea_measurements(step, get_material("PETG"), lc, 4.0)
    assert out["safety_factor@LC1"].value < 2.0 or out["deflection_mm@LC1"].value > 1.0
