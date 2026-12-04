import json

import pytest

from oresme.lab import pipeline, report
from oresme.lab.registry import Registry
from oresme.providers.base import Completion
from oresme.tools.cad import run_cad_script

REF = "from build123d import *\nresult = Pos(50,0,0)*Box(100,10,6)\n"          # the stand-in "professional" arm: 6 mm thick
BUILT = 'from build123d import *\nresult = Pos(50,0,0)*Box(100,10,P["t"])\n'


def tool(name, **a):
    return "```tool\n" + json.dumps({"tool": name, "args": a}) + "\n```"


class Script:
    name, model, isolated = "script", "scripted", True
    def __init__(self, r): self.r = list(r)
    def available(self): return True
    def complete(self, m): return Completion(self.r.pop(0), "script")


def make_lab(tmp_path, leak=False):
    lab = tmp_path / "lab"
    (lab / "tasks" / "arm").mkdir(parents=True)
    step = run_cad_script(REF, tmp_path / "refbuild").step_path
    (lab / "references" / "REF1").mkdir(parents=True)
    (lab / "references" / "REF1" / "secret-arm-v3.step").write_bytes(step.read_bytes())
    spec = {"objective": "Cantilever arm 100 mm long, 10 mm wide, Al6061, 10 N tip load, deflection no worse than the benchmark."
            + (" See secret-arm-v3.step." if leak else ""),
            "material": "Al6061-T6", "frame_note": "x-min clamped, x-max loaded in -Z",
            "requirements": [{"id": "R1", "text": "length", "metric": "bbox_x_mm", "comparator": "==", "target": 100, "tolerance": 0.1},
                             {"id": "R2", "text": "deflection", "metric": "deflection_mm@LC1", "comparator": "<=", "target": 0.5},
                             {"id": "R3", "text": "mass", "metric": "mass_g", "comparator": "<=", "target": 20}],
            "load_cases": [{"id": "LC1", "fixed": [{"axis": "x", "side": "min"}],
                            "loads": [{"axis": "x", "side": "max", "force": [0, 0, -10]}]}]}
    (lab / "tasks" / "arm" / "task.json").write_text(json.dumps({
        "id": "arm", "spec": spec,
        "reference": {"id": "REF1", "name": "Secret Arm", "urls": ["https://example.org/secret-arm-v3"], "files": ["REF1/secret-arm-v3.step"]}}))
    return lab


def test_blind_build_compare_report(tmp_path):
    lab = make_lab(tmp_path)
    task = pipeline.load_task("arm", lab)
    prov = Script([tool("set_design", script=BUILT, params={"t": 5.5}), tool("build"),
                   tool("fea", load_case="LC1", mesh_size=2.5), tool("finish")])
    rec = pipeline.blind_build(task, prov, "scripted", lab, max_steps=6)
    assert rec["delivered"] and not rec["contaminated"] and rec["isolated"]
    cmp = pipeline.compare_run(task, rec["run_id"], lab)["comparison"]
    assert cmp["metrics"]["mass_g"]["winner"] == "built"       # 5.5 mm arm is lighter than the 6 mm reference
    text = report.render(lab)
    assert "Registry integrity: OK" in text and "arm" in text
    assert Registry(lab / "runs" / "registry.jsonl").verify()[0]


def test_leaky_spec_is_refused(tmp_path):
    lab = make_lab(tmp_path, leak=True)
    with pytest.raises(RuntimeError, match="leaks"):
        pipeline.blind_build(pipeline.load_task("arm", lab), Script([]), "x", lab)


def test_builder_leak_is_flagged(tmp_path):
    lab = make_lab(tmp_path)
    task = pipeline.load_task("arm", lab)
    sneaky = BUILT + "# imitating secret-arm-v3.step\n"
    prov = Script([tool("set_design", script=sneaky, params={"t": 5.5}), tool("build"), tool("finish")])
    rec = pipeline.blind_build(task, prov, "sneaky", lab, max_steps=3)
    assert rec["contaminated"]


def test_unscorable_builder_output_is_a_failure_not_a_crash(tmp_path):
    lab = make_lab(tmp_path)
    task = pipeline.load_task("arm", lab)
    rid = "arm-garbage-1"
    out = lab / "runs" / rid / "deliverable"
    out.mkdir(parents=True)
    (out / "design.step").write_text("this is not a STEP file")
    cmp = pipeline.compare_run(task, rid, lab)["comparison"]
    assert cmp["verdict"].startswith("built output UNSCORABLE")
