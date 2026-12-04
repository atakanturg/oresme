import json

import pytest

from oresme.agent.runner import parse_call, run_agent
from oresme.harness.requirements import Requirement
from oresme.harness.spec import LoadCase, ProjectSpec
from oresme.providers.base import Completion

CUP = 'from build123d import *\nt = P["wall"]\nresult = Cylinder(20, 50) - Pos(0, 0, t) * Cylinder(20 - t, 50)\n'
BEAM = 'from build123d import *\nresult = Pos(50,0,0)*Box(100,10,P["h"])\n'


def tool(name, **args):
    return "```tool\n" + json.dumps({"tool": name, "args": args}) + "\n```"


class Script:
    name = "script"
    def __init__(self, replies): self.replies = list(replies)
    def available(self): return True
    def complete(self, messages):
        return Completion(self.replies.pop(0), "script")


def test_parse_call_variants():
    assert parse_call(tool("build")) == ("build", {})
    assert parse_call('sure!\n{"tool": "status", "args": {}}') == ("status", {})
    assert parse_call("no call here") is None


def test_tune_then_verify_mass(tmp_path):
    spec = ProjectSpec("cup 20 g", "PLA", [
        Requirement("R1", "mass 20 g +/- 1", "mass_g", "==", 20, "g", 1.0),
        Requirement("R2", "valid", "is_valid", "==", 1, "", 0)])
    p = Script([tool("set_design", script=CUP, params={"wall": 2.0}),
                tool("tune", param="wall", lo=0.5, hi=8, metric="mass_g", target=20, tol=0.05),
                tool("build"), tool("finish")])
    res = run_agent(spec, p, tmp_path)
    assert res.delivered and res.steps == 4
    assert (tmp_path / "deliverable" / "design.step").exists()
    assert "VERIFIED" in (tmp_path / "deliverable" / "REPORT.md").read_text()


def test_stale_measurement_cannot_pass(tmp_path):
    spec = ProjectSpec("x", "PLA", [Requirement("R1", "mass <= 100 g", "mass_g", "<=", 100, "g", 0)])
    heavy = CUP.replace("20, 50", "40, 200")
    p = Script([tool("set_design", script=CUP, params={"wall": 2.0}), tool("build"),
                tool("set_design", script=heavy, params={"wall": 2.0}),   # design changes after the passing build
                tool("finish"), tool("finish")])
    res = run_agent(spec, p, tmp_path, max_steps=5)
    assert not res.delivered
    assert "no current measurement" in (tmp_path / ".oresme" / "history.jsonl").read_text()


def test_model_cannot_self_certify(tmp_path):
    spec = ProjectSpec("x", "PLA", [Requirement("R1", "mass <= 1 g", "mass_g", "<=", 1, "g", 0)])
    p = Script(["All requirements are met, the part weighs 0.5 g.", tool("finish"), tool("finish")])
    res = run_agent(spec, p, tmp_path, max_steps=3)
    assert not res.delivered


def test_fea_load_case_is_harness_owned(tmp_path):
    lc = LoadCase("LC1", [{"axis": "x", "side": "min"}], [{"axis": "x", "side": "max", "force": [0, 0, -10]}], "tip load")
    spec = ProjectSpec("beam", "Al6061-T6", [
        Requirement("R1", "deflection < 1 mm", "deflection_mm@LC1", "<=", 1.0, "mm", 0),
        Requirement("R2", "SF >= 2", "safety_factor@LC1", ">=", 2.0, "", 0)], [lc])
    p = Script([tool("set_design", script=BEAM, params={"h": 5.0}), tool("build"),
                tool("fea", load_case="LC1", mesh_size=2.5),
                tool("fea", load_case="MY_EASY_CASE"),            # inventing a load case is refused
                tool("finish")])
    res = run_agent(spec, p, tmp_path, max_steps=5)
    assert res.delivered
    log = (tmp_path / ".oresme" / "history.jsonl").read_text()
    assert "unknown load case" in log


def test_tune_on_fea_metric_hits_stiffness_window(tmp_path):
    lc = LoadCase("LC1", [{"axis": "x", "side": "min"}], [{"axis": "x", "side": "max", "force": [0, 0, -10]}], "tip")
    spec = ProjectSpec("spring", "Al6061-T6", [
        Requirement("R1", "deflection >= 0.50", "deflection_mm@LC1", ">=", 0.50, "mm", 0),
        Requirement("R2", "deflection <= 0.55", "deflection_mm@LC1", "<=", 0.55, "mm", 0)], [lc])
    p = Script([tool("set_design", script=BEAM, params={"h": 8.0}),
                tool("tune", param="h", lo=2, hi=10, metric="deflection_mm@LC1", target=0.525, tol=0.005, mesh_size=2.5),
                tool("build"), tool("fea", load_case="LC1", mesh_size=2.5), tool("finish")])
    res = run_agent(spec, p, tmp_path)
    assert res.delivered
    assert 4.3 < res.state.params["h"] < 4.8   # analytic: h ~ 4.5 mm for 10 N, 100 mm, Al


def test_hard_floor_blocks_unprintable_wall_and_unconverged_fea(tmp_path):
    # a 0.5 mm wall satisfies the user's own requirements but violates the FDM hard floor
    thin = 'from build123d import *\nresult = Box(40,40,20) - Pos(0,0,0.5)*Box(39,39,20)\n'
    spec = ProjectSpec("thin box", "PLA", [Requirement("R1", "valid", "is_valid", "==", 1, "", 0)])
    p = Script([tool("set_design", script=thin, params={}), tool("build"), tool("finish")])
    res = run_agent(spec, p, tmp_path, max_steps=3)
    assert not res.delivered
    assert "P-FDM-1" in (tmp_path / ".oresme" / "history.jsonl").read_text()
