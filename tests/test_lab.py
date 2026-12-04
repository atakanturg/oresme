import pytest

from oresme.harness.requirements import Evidence, Requirement
from oresme.harness.validation import Measurement
from oresme.lab.contamination import audit, reference_tokens
from oresme.lab.registry import Registry
from oresme.lab.scorecard import compare, measure_step_file, scorecard
from oresme.tools.cad import run_cad_script


def test_registry_detects_tampering(tmp_path):
    r = Registry(tmp_path / "runs.jsonl")
    r.append("run", score=1)
    r.append("run", score=2)
    assert r.verify()[0]
    lines = (tmp_path / "runs.jsonl").read_text().replace('"score": 1', '"score": 9').replace('"score":1', '"score":9')
    (tmp_path / "runs.jsonl").write_text(lines)
    assert not r.verify()[0]


def test_contamination_audit_flags_leaks():
    toks = reference_tokens("ref-bracket-07", "Prusa MK3 X-end", ["https://github.com/prusa3d/Original-Prusa-i3/blob/MK3/x-end.step"],
                            ["ab12cd34ef56aabb"], ["x-end.step"])
    assert audit({"brief": "A bracket 40 mm wide holding a 8 mm rod."}, toks) == []
    leaks = audit({"script": "# copied from x-end.step"}, toks)
    assert leaks and leaks[0].where == "script"


def test_reference_vs_built_same_metrics(tmp_path):
    ref_step = run_cad_script("from build123d import *\nresult = Box(60,40,5)-Cylinder(2,5)\n", tmp_path / "ref").step_path
    reqs = [Requirement("R1", "mass <= 15 g", "mass_g", "<=", 15, "g", 0), Requirement("R2", "bbox x = 60", "bbox_x_mm", "==", 60, "mm", 0.1)]
    ref = scorecard("reference:r1", measure_step_file(ref_step, 1.24, tmp_path / "m"), reqs)
    built_m = run_cad_script("from build123d import *\nresult = Box(60,40,5)-Pos(0,0,0)*Box(40,20,5)\n", tmp_path / "b").measurements
    built = scorecard("built:1", built_m, reqs)
    cmp = compare(built, ref)
    assert ref.all_pass and built.all_pass
    assert cmp["metrics"]["mass_g"]["winner"] == "built"       # pocketed plate is lighter
    assert cmp["verdict"].startswith("both meet")


def test_unmeasured_reference_is_invalid_task_not_a_verdict():
    from oresme.lab.scorecard import Scorecard
    ref = Scorecard("reference:x", {}, {"R1": False}, False, ["unmeasured: R1 (is_valid)"])
    built = Scorecard("built:y", {}, {"R1": True}, True)
    assert compare(built, ref)["verdict"].startswith("INVALID TASK")
