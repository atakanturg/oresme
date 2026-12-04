"""Detail / realism layer. The detail_score is a QUALITY HEURISTIC; these tests check it is deterministic and does what it says, not that it measures realism."""
import json

import pytest

from oresme.agent.runner import detail_rules_text, run_agent
from oresme.harness import cases as C
from oresme.harness.intent import brief_to_objective, load_defaults, render_brief, validate
from oresme.harness.requirements import Requirement
from oresme.harness.rules import advisories, detail_rules, gate_requirements
from oresme.harness.spec import METRICS, ProjectSpec
from oresme.harness.validation import Measurement
from oresme.harness.requirements import Evidence
from oresme.providers.base import Completion
from oresme.tools import detail as D
from oresme.tools.cad import run_cad_script

BARS = '''
from build123d import *
a = Box(200, 30, 30); a.label = "link1"
b = Pos(200, 0, 0) * Box(150, 25, 25); b.label = "link2"
result = Compound(children=[a, b])
'''
RICH = '''
from build123d import *
parts = []
base = Cylinder(60, 30) - Cylinder(20, 30); base.label = "base_housing"; parts.append(base)
for i, x in enumerate([0, 100]):
    l = fillet(Box(100, 30, 20).edges().filter_by(Axis.Z), 5) - Cylinder(6, 20) - Pos(30, 0, 0) * Box(40, 16, 30)
    l = Pos(x + 80, 0, 40 + i * 30) * l; l.label = f"link{i}_ribbed"; parts.append(l)
for k in range(4):
    s = Pos(40 * (k % 2) - 20, 40 * (k // 2) - 20, 32) * Cylinder(3, 8); s.label = f"screw_m3_{k}"; parts.append(s)
br = Pos(0, 0, -25) * Cylinder(25, 10); br.label = "turntable_bearing"; parts.append(br)
result = Compound(children=parts)
'''
CLASSES = {"robot_arm", "desk_lamp", "gripper", "pan_tilt", "gearbox", "rover_chassis", "drone_frame", "enclosure", "rpi_case", "hinged_box",
           "bearing_block", "camera_mount", "motor_mount", "servo_mount", "weather_station", "clamp", "phone_stand"}


def tool(name, **args):
    return "```tool\n" + json.dumps({"tool": name, "args": args}) + "\n```"


class Script:
    name = "script"
    def __init__(self, r): self.r = list(r)
    def available(self): return True
    def complete(self, m): return Completion(self.r.pop(0), "script")


def build(script, tmp_path, name):
    r = run_cad_script(script, tmp_path / name)
    return {m.metric: m.value for m in r.measurements}, json.loads((tmp_path / name / "detail.json").read_text())


def test_defaults_cover_at_least_12_classes_with_checklists():
    d = load_defaults()
    have = set(D.classes_with_detail(d))
    assert len(have) >= 12 and CLASSES <= have
    for o in have:
        ds = d["objects"][o]["detail"]
        assert ds["min_parts"] >= 3 and 0 < ds["min_score"] <= 100 and len(ds["must_include"]) >= 4
        assert all(c["name"] and c["any"] and c["hint"] for c in ds["must_include"]), o
    arm = [c["name"] for c in d["objects"]["robot_arm"]["detail"]["must_include"]]
    for need in ("base", "turntable bearing", "shoulder joint", "elbow joint", "wrist joint", "link with ribs", "gripper"):
        assert need in arm


def test_metrics_registered():
    for k in ("detail_score", "detail_slab_count", "detail_slab_fraction", "detail_components_missing", "detail_distinct_parts"):
        assert k in METRICS


def test_bars_are_slabs_and_score_low_rich_scores_higher(tmp_path):
    mb, pb = build(BARS, tmp_path, "bars")
    mr, pr = build(RICH, tmp_path, "rich")
    assert mb["detail_slab_count"] == 2 and mb["detail_slab_fraction"] == 1.0 and all(p["slab"] for p in pb)
    assert mr["detail_slab_count"] == 0 and mr["detail_hole_count"] >= 2 and mr["detail_round_chamfer_faces"] >= 4
    assert mb["detail_score"] < 15 < 50 < mr["detail_score"]
    mb2, _ = build(BARS, tmp_path, "bars2")
    assert mb2["detail_score"] == mb["detail_score"]          # deterministic


def test_materials_raise_score():
    p = [{"label": "a", "faces": 20, "planar": 14, "cyl": 6, "fillets": 2, "chamfers": 1, "holes": 2, "fill": 0.5, "slab": False, "near_slab": False, "sig": [1, 20, [1, 2, 3]]}]
    assert D.score_parts(p, 3)["detail_score"] > D.score_parts(p, 1)["detail_score"]


def test_component_matching_by_label_and_slab_rejection(tmp_path):
    d = load_defaults()
    _, pr = build(RICH, tmp_path, "rich")
    m = D.match_components(d, ["robot_arm"], pr)
    names_missing = {c["name"] for c in m["missing"]}
    assert "turntable bearing" in m["found"] and "base" in m["found"] and "link with ribs" in m["found"]
    assert {"gripper", "shoulder joint", "elbow joint", "wrist joint"} <= names_missing
    assert all(c["hint"] for c in m["missing"])
    # a plain box merely LABELLED 'gripper' does not count (not flat_ok)
    _, pb = build(BARS.replace("link1", "gripper"), tmp_path, "bars_g")
    mm = D.match_components(d, ["robot_arm"], pb)
    assert "gripper" not in mm["found"] and any(c["name"] == "gripper" and "slab" in c["why"] for c in mm["missing"])
    cm = D.component_metrics(m)
    assert cm["detail_components_missing"] == len(m["missing"]) and 0 < cm["detail_components_found_fraction"] < 1


def test_wants_detail_vague_showpiece_vs_simple_vs_specific():
    d = load_defaults()
    arm = ["robot_arm"]
    assert D.wants_detail("make me a robot arm", arm, d)[0]
    assert D.wants_detail("an impressive desk lamp for my portfolio, 5 kg base weight and many other things that are said in a longer sentence here ok", ["desk_lamp"], d)[0]
    assert not D.wants_detail("make me a simple robot arm", arm, d)[0]
    assert not D.wants_detail("a robot arm with 300 mm reach carrying 0.5 kg, six joints, aluminium links, nema17 motors, lightweight and stiff enough please", arm, d)[0]
    assert not D.wants_detail("make me something", [], d)[0]


def test_intent_compiler_enables_gate_and_advice(tmp_path):
    d = load_defaults()
    b = validate({"goal": "arm"}, "make me an impressive robot arm", d)
    assert b.spec_fields["detail_min"] == d["objects"]["robot_arm"]["detail"]["min_score"]
    assert b.spec_fields["detail_min_parts"] == d["objects"]["robot_arm"]["detail"]["min_parts"] and "robot_arm" in b.spec_fields["detail_objects"]
    assert any("detail gate enabled" in w for w in b.warnings) and "Detail / realism checklist" in render_brief(b)
    assert "turntable bearing" in brief_to_objective(b)
    s = validate({"goal": "arm"}, "make me a simple robot arm", d)
    assert "detail_min" not in s.spec_fields and s.spec_fields["detail_objects"] == ["robot_arm"]
    assert any("advice only" in w for w in s.warnings)
    # applying to a spec with a solid_count == 1 requirement drops that contradiction visibly
    spec = ProjectSpec("arm", "PLA", [Requirement("R2", "single solid", "solid_count", "==", 1, "", 0)])
    C.apply_to_spec(spec, b.cases, b.spec_fields)
    assert spec.detail_min == b.spec_fields["detail_min"] and not any(r.metric == "solid_count" for r in spec.requirements)
    assert spec.manual_checks and spec.detail_objects == ["robot_arm"]


def test_rules_gate_only_when_enabled():
    plain = ProjectSpec("x", "PLA", [])
    assert not [r for r in detail_rules(plain) if r.tier == "gate"] and not [r for r in gate_requirements(plain) if r.id.startswith("D-DET")]
    gated = ProjectSpec("x", "PLA", [], detail_min=55.0, detail_min_parts=10, detail_objects=["robot_arm"])
    ids = {r.id for r in gate_requirements(gated)}
    assert {"D-DET-1", "D-DET-2", "D-DET-3"} <= ids
    ms = [Measurement(k, v, Evidence.CALCULATED, "t") for k, v in {"detail_score": 10.0, "detail_slab_fraction": 1.0, "detail_components_missing": 5.0, "solid_count": 2.0}.items()]
    adv = advisories(gated, ms)
    assert any("D-DET-A1" in a for a in adv) and any("D-DET-A2" in a for a in adv) and any("D-DET-A3" in a for a in adv)
    # a single simple part with no object class gets no detail nagging
    assert not [a for a in advisories(plain, [Measurement("detail_score", 5.0, Evidence.CALCULATED, "t"), Measurement("solid_count", 1.0, Evidence.CALCULATED, "t")]) if "D-DET" in a]


def test_agent_guidance_text():
    spec = ProjectSpec("arm", "PLA", [], detail_min=55.0, detail_min_parts=10, detail_objects=["robot_arm"])
    t = detail_rules_text(spec)
    assert "housings" in t and "fasteners" in t and "cable routes" in t and "turntable bearing" in t and "DETAIL GATE ON" in t
    assert "heuristic" in t.lower()
    assert "DETAIL GATE" not in detail_rules_text(ProjectSpec("x", "PLA", [], detail_objects=["gripper"]))


def test_agent_gate_blocks_bars_and_detail_check_names_missing(tmp_path):
    spec = ProjectSpec("robot arm", "PLA", [Requirement("R1", "valid", "is_valid", "==", 1, "", 0)],
                       detail_min=40.0, detail_min_parts=4, detail_objects=["robot_arm"])
    seen = []
    class P(Script):
        def complete(self, m):
            seen.append(m)
            return super().complete(m)
    p = P([tool("set_design", script=BARS, params={}), tool("build"), tool("detail_check"), tool("finish"),
           tool("set_design", script=RICH, params={}), tool("build"), tool("finish")])
    res = run_agent(spec, p, tmp_path, max_steps=7)
    hist = "\n".join(x.content for x in seen[-1])
    assert "SLABS" in hist and "MISSING expected components" in hist and "gripper" in hist
    assert "NOT VERIFIED" in hist and "D-DET-1" in hist
