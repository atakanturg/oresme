import importlib.util
import json
from pathlib import Path

import pytest

from oresme.app import plan as planner
from oresme.app import project as P
from oresme.harness.intent import Brief, brief_to_objective, compile_intent, needs_plan, number_in_prompt, render_brief, resolve_questions
from oresme.harness.review import review_project
from oresme.providers.base import Completion, ProviderError

SPEC = json.dumps({"material": "PLA", "frame_note": "Z up", "load_cases": [], "requirements": [
    {"id": "R1", "text": "valid", "metric": "is_valid", "comparator": "==", "target": 1},
    {"id": "R2", "text": "single solid", "metric": "solid_count", "comparator": "==", "target": 1}]})
CUP = 'from build123d import *\nresult = Cylinder(20, 50)\n'


class Script:
    name = "script"
    def __init__(self, r): self.r = list(r); self.seen = []
    def available(self): return True
    def complete(self, m):
        self.seen.append(m)
        return Completion(self.r.pop(0), "script")


def tool(name, **a):
    return "```tool\n" + json.dumps({"tool": name, "args": a}) + "\n```"


def brief_json(**over):
    d = {"goal": "A desk lamp", "disciplines": ["mechanical", "electronics"],
         "subsystems": [{"name": "Body", "discipline": "mechanical", "role": "base and arm", "depends_on": ["Driver"]},
                        {"name": "Driver", "discipline": "electronics", "role": "LED driver board", "depends_on": []},
                        {"name": "body", "discipline": "mechanical", "role": "dup", "depends_on": []}],
         "interfaces": [{"a": "Body", "b": "Driver", "kind": "fit", "detail": "board in base"}, {"a": "Body", "b": "Ghost", "kind": "fit"}],
         "requirements": [
             {"text": "lamp is 400 mm tall", "provenance": "user_stated", "metric": "bbox_z_mm", "comparator": "<=", "target": 400},
             {"text": "lamp is 400 mm tall", "provenance": "user_stated", "metric": "bbox_z_mm", "comparator": "<=", "target": 400},
             {"text": "base is 777 mm", "provenance": "user_stated", "metric": "bbox_x_mm", "comparator": "<=", "target": 777},
             {"text": "light the desk", "provenance": "inferred", "rationale": "it is a lamp", "metric": "mass_g", "comparator": "<=", "target": 123},
             {"text": "base about 150 mm", "provenance": "domain_default", "source": "desk_lamp.base_diameter_mm", "metric": "bbox_y_mm", "comparator": "<=", "target": 9999},
             {"text": "weird", "provenance": "domain_default", "source": "nope.nothing", "metric": "mass_g", "comparator": "<=", "target": 5},
             {"text": "looks nice"}],
         "assumptions": ["mains adapter used"],
         "open_questions": [{"question": f"q{i}", "default": f"d{i}", "why": "w"} for i in range(5)] + [{"question": "nodefault"}],
         "constraints": {"size": "desk"}, "success_criteria": ["stands"], "risks": ["heat"], "work_plan": ["a", "b"]}
    d.update(over)
    return json.dumps(d)


PROMPT = "a desk lamp 400 mm tall"


def compiled(**over):
    return compile_intent(PROMPT, Script([brief_json(**over)]))


def test_schema_dedupe_and_unknown_refs():
    b = compiled()
    assert [s["name"] for s in b.subsystems] == ["Body", "Driver"]
    assert len(b.interfaces) == 1 and any("unknown subsystem" in w for w in b.warnings)
    assert len([r for r in b.requirements if r["text"] == "lamp is 400 mm tall"]) == 1
    assert "mechatronic" in b.disciplines
    assert b.needs_physical_test


def test_provenance_numbers_and_bounds():
    b = compiled()
    by = {r["text"]: r for r in b.requirements}
    assert by["lamp is 400 mm tall"]["target"] == 400 and by["lamp is 400 mm tall"]["metric"] == "bbox_z_mm"
    bad = by["base is 777 mm"]
    assert "target" not in bad and bad["provenance"] == "inferred"          # not in prompt -> number refused
    inf = by["light the desk"]
    assert "target" not in inf and inf["rationale"]                          # invented number removed
    dd = by["base about 150 mm"]
    assert dd["provenance"] == "domain_default" and dd["target"] == 150 and "defaults.json:desk_lamp.base_diameter_mm" in dd["source"]
    assert by["weird"]["provenance"] == "inferred" and "target" not in by["weird"]
    assert all(r["provenance"] in ("user_stated", "inferred", "domain_default") for r in b.requirements)
    mt = [m["text"] for m in b.manual_checks]
    assert "base is 777 mm" in mt and "looks nice" in mt and "lamp is 400 mm tall" not in mt


def test_sanity_bounds_demote_to_manual():
    b = compile_intent("a plate 9000 mm wide", Script([json.dumps({"goal": "plate", "requirements": [
        {"text": "9000 mm wide", "provenance": "user_stated", "metric": "bbox_x_mm", "comparator": "<=", "target": 9000}]})]))
    assert "metric" not in b.requirements[0] and "sanity bound" in b.manual_checks[0]["reason"]


def test_question_cap_and_defaults_required():
    b = compiled()
    assert len(b.open_questions) == 3 and all(q["default"] for q in b.open_questions)
    assert "nodefault" not in [q["question"] for q in b.open_questions]
    assert any("q3" in a and "unasked default" in a for a in b.assumptions)


def test_default_injection_from_table():
    b = compile_intent("a phone stand", Script([json.dumps({"goal": "stand", "requirements": []})]))
    inj = [r for r in b.requirements if r["provenance"] == "domain_default"]
    assert inj and inj[0]["metric"] == "mass_g" and inj[0]["target"] == 80 and "phone_stand.total_mass_g" in inj[0]["source"]
    assert "default injected" in " ".join(b.warnings)


def test_number_in_prompt_units():
    assert number_in_prompt(400, {40.0}) and number_in_prompt(2000, {2.0}) and not number_in_prompt(123, {40.0})
    assert needs_plan("a cup") and needs_plan("x " * 40) and not needs_plan("a cup 40 mm wide " + "word " * 25)


def test_auto_mode_reports_assumptions_and_ask_mode_accepts_or_overrides():
    out = []
    b = resolve_questions(compiled(), "auto", None, out.append)
    assert not b.open_questions and len(b.answers) == 3 and all(a["source"] == "default" for a in b.answers)
    assert any("ASSUMPTIONS" in o for o in out) and any("q0 -> d0" in o for o in out)
    answers = iter(["", "my answer", "y"])
    b2 = resolve_questions(compiled(), "ask", lambda q: next(answers), lambda m: None)
    assert [a["source"] for a in b2.answers] == ["default", "user", "default"] and b2.answers[1]["answer"] == "my answer"
    assert "my answer" in brief_to_objective(b2) and "[user]" in brief_to_objective(b2)
    assert "Assumptions made on your behalf" in render_brief(b)


def test_plan_wiring_create_writes_report_section(tmp_path, monkeypatch):
    monkeypatch.setattr(P, "freecad_convert", lambda step, out: out.write_bytes(b"x") or True)
    bj = json.dumps({"goal": "a cup", "disciplines": ["mechanical"], "requirements": [], "open_questions": [{"question": "Wall?", "default": "2 mm", "why": "w"}]})
    p = Script([bj, SPEC, tool("set_design", script=CUP, params={}), tool("build"), tool("finish")])
    o = P.create("a cup", p, tmp_path, max_steps=5, no_open=True, plan="auto", on_event=lambda m: None)   # no classify call: brief gave discipline
    rep = (o.project / "REPORT.md").read_text()
    assert "## Assumptions made on your behalf" in rep and "Wall? -> 2 mm" in rep
    assert "ASSUMPTIONS made on your behalf" in o.summary
    assert (o.project / "BRIEF.md").exists() and (o.project / ".oresme" / "brief.json").exists()
    assert P.load_state(o.project)["request"] == "a cup"
    # review checklist on the delivered project
    r = review_project(o.project)
    areas = {c["area"] for c in r.checklist}
    assert {"Delivery", "Assumed on your behalf"} <= areas
    assert any("Wall?" in c["text"] for c in r.checklist)
    crit = Script([json.dumps({"followups": [{"tool": "modal", "prompt": "run a modal check on the cup", "why": "resonance unchecked"},
                                             {"tool": "magic", "prompt": "do magic", "why": ""},
                                             {"tool": "fea", "prompt": "the part passes at 12 MPa", "why": "x"}]})])
    r2 = review_project(o.project, crit)
    srcs = [f["source"] for f in r2.followups]
    assert "critique" in srcs and len(r2.rejected) == 2
    assert "oresme edit" in r2.markdown()


def test_plan_off_does_not_call_provider_extra(tmp_path, monkeypatch):
    monkeypatch.setattr(P, "freecad_convert", lambda step, out: out.write_bytes(b"x") or True)
    p = Script(["mechanical", SPEC, tool("set_design", script=CUP, params={}), tool("build"), tool("finish")])
    o = P.create("a cup", p, tmp_path, max_steps=5, no_open=True)
    assert "Assumptions made" not in (o.project / "REPORT.md").read_text()


def test_plan_only_writes_brief(tmp_path):
    out = planner.plan_only(PROMPT, Script([brief_json()]), tmp_path, "auto", None, lambda m: None)
    assert out.name == "BRIEF.md" and "[domain_default]" in out.read_text() and (out.parent / "brief.json").exists()


def test_decompose_dependency_order_and_integration(tmp_path):
    b = compiled()
    calls = []

    class O:
        def __init__(self, p): self.project = p

    def fake_create(request, provider, parent, dis, on_event=None, plan="off", fit_projects=None, **kw):
        d = parent / f"proj{len(calls)}"
        d.mkdir(parents=True)
        (d / "design.step").write_text("")     # a real subsystem leaves geometry behind; one without it is skipped as a fixture
        calls.append((request, dis, [x.name for x in fit_projects or []]))
        return O(d)

    made = planner.decompose(b, None, tmp_path, lambda m: None, create=fake_create)
    assert [c[1] for c in calls] == ["electronics", "mechanical"]              # Driver first (Body depends on it)
    assert calls[1][2] == ["proj0"] and len(made) == 2
    g = next(tmp_path.glob("*/INTEGRATION.json"))
    spec = json.loads(g.read_text())
    assert spec["requirements"][0]["metric"] == "asm_interference_mm3"


def test_variants_table_recommends_only_with_numbers():
    rows = [{"name": "A", "approach": "x", "status": "VERIFIED", "values": {"mass (g)": "40"}},
            {"name": "B", "approach": "y", "status": "VERIFIED", "values": {"mass (g)": "55"}}]
    assert "A has the lowest measured mass" in planner.compare_table(rows)
    rows[1]["values"] = {}
    assert "Recommendation: none" in planner.compare_table(rows)
    c = planner.propose_concepts(compiled(), Script([json.dumps([{"name": "a", "approach": "one"}, {"name": "b", "approach": "one"}, {"name": "c", "approach": "two"}])]), 3)
    assert len(c) == 2


def test_vague_prompt_rubrics():
    spec = importlib.util.spec_from_file_location("avp", Path(__file__).parent.parent / "lab" / "author_vague_prompts.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    assert len(m.PROMPTS) == 12 and len({p[0] for p in m.PROMPTS}) == 12
    rub = m.rubrics()["desk-lamp"]
    b = compile_intent("a desk lamp", Script([brief_json(goal="lamp")]))
    res = m.score_brief(b, rub)
    assert all(res.values()), res
    thin = compile_intent("a desk lamp", Script([json.dumps({"goal": "lamp"})]))
    assert not m.score_brief(thin, rub)["subsystems_surfaced"]


# ---------------------------------------------------------------- case synthesis, auto-decompose, SYSTEM.md, outcome score
ARM_RAW = json.dumps({
    "goal": "powered robot arm", "disciplines": ["mechanical", "electronics"],
    "subsystems": [{"name": "Arm structure", "discipline": "mechanical", "role": "links and base", "depends_on": []},
                   {"name": "Controller", "discipline": "electronics", "role": "motor drivers", "depends_on": ["Arm structure"]}],
    "interfaces": [{"a": "Arm structure", "b": "Controller", "kind": "fit", "detail": "board in the base"}],
    "requirements": [
        {"text": "Provide a nominal reach of 300 mm.", "provenance": "domain_default", "source": "robot_arm.reach_mm", "metric": "reach_mm", "comparator": ">=", "target": 300},
        {"text": "Structure has safety factor 2", "provenance": "domain_default", "source": "robot_arm.safety_factor", "metric": "safety_factor", "comparator": ">=", "target": 2},
        {"text": "Provide a powered robot arm.", "provenance": "user_stated"},
        {"text": "Enforce joint limits.", "provenance": "inferred", "rationale": "collisions"}]})


@pytest.fixture(scope="module")
def lab_avp():
    spec = importlib.util.spec_from_file_location("lab_avp", Path(__file__).parent.parent / "lab" / "author_vague_prompts.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_robot_arm_defaults_synthesize_pose_and_actuator_cases(lab_avp):
    from oresme.harness.cases import apply_to_spec
    from oresme.harness.intent import assumptions_section, load_defaults, validate
    from oresme.harness.spec import specify_project
    b = compile_intent("make me a robot arm", Script([ARM_RAW]))
    kinds = {c["kind"] for c in b.cases}
    assert {"pose_cases", "actuator_cases", "load_cases", "modal_cases"} <= kinds
    metrics = {r["metric"] for r in b.requirements if "metric" in r}
    assert {"payload_ok@arm_pose", "reach_mm@arm_pose", "motor_torque_margin@arm_shoulder", "safety_factor@arm_link", "first_mode_hz@arm_modal"} <= metrics
    assert all(r["provenance"] == "domain_default" and "defaults.json:robot_arm" in r["source"] for r in b.requirements if r.get("case"))
    assert "Harness-owned cases" in render_brief(b) and "harness case pose_cases arm_pose" in assumptions_section(b)
    assert "Harness-owned checks already defined" in brief_to_objective(b) and "payload_ok" not in brief_to_objective(b)
    # the bare 'reach_mm' requirement the model proposed was upgraded in place, not duplicated
    assert [r["metric"] for r in b.requirements if r["text"] == "Provide a nominal reach of 300 mm."] == ["reach_mm@arm_pose"]
    # before (no case templates) vs after
    d0 = load_defaults()
    for o in d0["objects"].values():
        o.pop("cases", None)
    before = validate(json.loads(ARM_RAW), "make me a robot arm", d0)
    sb, sa = lab_avp.score_outcome(before), lab_avp.score_outcome(b)
    assert sb["cases"] == 0 and sa["cases"] >= 4 and sa["gated"] > sb["gated"] + 4 and sa["manual_ratio"] < sb["manual_ratio"]
    # the harness-owned cases land in a real spec and are gated
    sp = specify_project("x", Script([SPEC]), repair=True)
    n = apply_to_spec(sp, b.cases, b.spec_fields)
    assert n >= 5 and sp.pose_cases[0].payload_kg == 0.25 and sp.actuator_cases[0].load["drive"]["pulley_radius_mm"] == 300
    assert {"payload_ok@arm_pose", "motor_torque_margin@arm_shoulder"} <= {r.metric for r in sp.requirements}


def test_user_stated_numbers_override_defaults_and_bounds_are_enforced():
    b = compile_intent("a robot arm that carries 0.5 kg and reaches 400 mm", Script([json.dumps({"goal": "arm"})]))
    pose = next(c for c in b.cases if c["id"] == "arm_pose")
    assert pose["case"]["payload_kg"] == 0.5 and pose["case"]["reach_mm"] == 400 and pose["provenance"] == "user_stated"
    b2 = compile_intent("a robot arm that carries 90 kg", Script([json.dumps({"goal": "arm"})]))   # outside payload bounds -> default, warned
    assert next(c for c in b2.cases if c["id"] == "arm_pose")["case"]["payload_kg"] == 0.25 and any("outside the sanity bounds" in w for w in b2.warnings)


def test_other_case_families_and_process_words():
    mk = lambda p: compile_intent(p, Script([json.dumps({"goal": "x"})]))   # noqa: E731
    assert {c["kind"] for c in mk("a gearbox in steel at 0.8 N.m 200 rpm").cases} >= {"machine_cases", "fits"}
    assert "machine_cases" not in {c["kind"] for c in mk("a plastic gearbox").cases}    # AGMA steel model: not synthesized for polymers
    b = mk("an M6 bolt joint with a 2 kN load, H7/g6 fit on 8 mm, spring 50 N 10 mm travel, bearing at 600 rpm 300 N")
    assert {"p_bolt", "p_spring", "p_bearing", "p_fit1"} <= {c["id"] for c in b.cases}
    assert mk("a bracket machined on a 3-axis mill that holds 3 kg").spec_fields == {"process": "cnc"}
    assert mk("a heatsink dissipating 10 W below 70 C").cases[0]["kind"] == "thermal_cases"
    assert mk("keep first resonance above 200 Hz").cases[0]["case"]["id"] == "trig_modal"
    assert any(c["kind"] == "load_cases" and c["case"]["loads"][0]["force"][2] == pytest.approx(-9.81 * 20) for c in mk("a wall thing that holds 20 kg").cases)


def test_defaults_table_has_40_objects_with_bounds_sources_and_buildable_cases():
    from oresme.harness.cases import synthesize, validate_entries
    from oresme.harness.intent import load_defaults
    d = load_defaults()
    assert len(d["objects"]) >= 40
    for o, od in d["objects"].items():
        for k, v in od["params"].items():
            assert v["min"] <= v["value"] <= v["max"] and v["source"], (o, k)
        res = synthesize(od["aliases"][0] + " in steel", [o], d, [])
        ents, manual, w2 = validate_entries(res["entries"], res["spec_fields"])
        assert not w2 and not manual, (o, w2, manual)
        assert len(ents) == len(res["entries"])
    assert len([o for o, od in d["objects"].items() if od.get("cases")]) >= 30


def test_should_decompose_rules():
    assert planner.should_decompose(compiled())                              # mechanical + electronics
    one = compile_intent("x", Script([json.dumps({"goal": "x", "subsystems": [{"name": "A", "discipline": "mechanical", "role": "r"}]})]))
    assert not planner.should_decompose(one)
    mm = compile_intent("x", Script([json.dumps({"goal": "x", "subsystems": [{"name": "A", "discipline": "mechanical", "role": "r"}, {"name": "B", "discipline": "mechanical", "role": "r"}]})]))
    assert not planner.should_decompose(mm)
    mm.interfaces.append({"a": "A", "b": "B", "kind": "mount", "detail": ""})
    assert planner.should_decompose(mm)


def test_auto_decompose_writes_system_report_with_board_fixture(tmp_path, monkeypatch):
    step = tmp_path / "board.step"
    step.write_text("x")
    monkeypatch.setattr(P, "_board_fixture", lambda src, project: [{"name": "board", "step": str(step), "pos": [0, 0, 0]}])
    monkeypatch.setattr(P, "step_bbox", lambda s: ([0, 0, 0], [30, 20, 5]))
    monkeypatch.setattr(planner, "measure_pair", lambda a, b, pos=(0, 0, 0): {"interference_mm3": 0.0, "gap_mm": 1.5})
    b = compile_intent("make me a robot arm", Script([ARM_RAW]))
    b.subsystems[0]["depends_on"] = ["Controller"]          # the arm structure is built around the controller board
    b.subsystems[1]["depends_on"] = []
    seen = []

    class O:
        def __init__(self, p): self.project = p

    def fake_create(request, provider, parent, dis, on_event=None, plan="off", fit_projects=None, fit_interfaces=None, synth=None, **kw):
        d = parent / f"proj{len(seen)}"
        d.mkdir(parents=True)
        fx = []
        for k, dep in enumerate(fit_projects or []):
            fx += P._dep_fixture(dep, d, len(fx), fit_interfaces[k] if fit_interfaces else None)
        (d / ".oresme").mkdir()
        (d / ".oresme" / "state.json").write_text(json.dumps({"fixtures": fx}))
        (d / "design.step").write_text("x")
        if dis == "electronics":
            (d / "board.kicad_pcb").write_text("x")
        (d / "REPORT.md").write_text("**Status: VERIFIED against the stated requirements**\n\n```\nPASS R3: mass 40 g <= 90 -> 40\nUNMEASURED R4: x -> no measurement\n```\n\n## Manual checks (not measured)\n\n- tipping of the base\n")
        seen.append((dis, [c["id"] for c in synth or []], [x.name for x in fit_projects or []]))
        return O(d)

    made = planner.decompose(b, None, tmp_path / "out", lambda m: None, create=fake_create)
    assert [s[0] for s in seen] == ["electronics", "mechanical"]
    assert set(seen[1][1]) >= {"arm_pose", "arm_shoulder"} and seen[1][2] == ["proj0"] and not seen[0][1]     # cases only go to the mechanical child
    fx = json.loads((made[1] / ".oresme" / "state.json").read_text())["fixtures"][0]
    assert fx["name"] == "board" and fx["pos"] == [4.0, 4.0, 4.0] and "fit interface" in fx["placement"]   # inset from the interface, not the shared origin
    sysmd = next((tmp_path / "out").glob("*/SYSTEM.md")).read_text()
    assert "# System report" in sysmd and "PASS Arm structure vs Controller" in sysmd
    assert "Bill of materials roll-up" in sysmd and "80 g" in sysmd and "tipping of the base" in sysmd and "## NOT verified" in sysmd
    res = json.loads(next((tmp_path / "out").glob("*/INTEGRATION.json")).read_text())["results"]
    assert res[0]["status"] == "PASS" and res[0]["pos"] == [4.0, 4.0, 4.0]


def test_placement_prefers_declared_frame():
    p, why = P.placement(Path("x.step"), {"kind": "fit", "frame": {"pos": [1, 2, 3]}})
    assert p == [1.0, 2.0, 3.0] and "declared" in why
    assert P.placement(Path("x.step"), None)[0] == [0.0, 0.0, 0.0]


def test_eval_script_per_id_results_and_scoring(tmp_path, lab_avp):
    (tmp_path / "results").mkdir()
    for rid in ("desk-lamp", "robot-arm"):
        (tmp_path / "results" / f"{rid}.json").write_text(json.dumps({"id": rid}))
    rows = lab_avp.merge_results(tmp_path)
    assert [r["id"] for r in rows] == ["robot-arm", "desk-lamp"] and (tmp_path / "results.json").exists()
    assert lab_avp.discipline_hint(lab_avp.rubrics()["led-driver"]) == "electronics" and lab_avp.discipline_hint(lab_avp.rubrics()["robot-arm"]) == "mechanical"
    s = lab_avp.score_outcome(None, "PASS R1: v -> 1\nPASS R2: s -> 1\nFAIL R3: reach -> 1\n\n## Manual checks\n\n- a\n- b\n\n## Assumptions made on your behalf\n\n- x\n")
    assert s["gated"] == 1 and s["manual"] == 2 and s["assumptions"] == 1 and s["manual_ratio"] == pytest.approx(0.667, abs=1e-3)


def test_malformed_model_brief_falls_back_to_offline_compile():
    from oresme.harness.intent import compile_intent
    from oresme.providers.base import Completion

    class Bad:
        def complete(self, messages):
            return Completion(text='{"title": "x", "requirements": [ {"id": "R1" "text": "broken"} ]}', provider="fake")
    b = compile_intent("make me a robot arm", Bad())
    assert any("compiled offline" in w for w in b.warnings)
    assert b.subsystems or b.requirements


def test_decompose_skips_dependency_without_geometry(tmp_path):
    b = compiled()
    calls = []

    class O:
        def __init__(self, p): self.project = p

    def fake_create(request, provider, parent, dis, on_event=None, plan="off", fit_projects=None, **kw):
        d = parent / f"proj{len(calls)}"
        d.mkdir(parents=True)                  # no design.step / PCB: the dependency produced nothing to fit around
        calls.append(list(fit_projects or []))
        return O(d)

    planner.decompose(b, None, tmp_path, lambda m: None, create=fake_create)
    assert calls[1] == []                      # dependent still gets built, unfitted


# ---------------------------------------------------------------- camp6 guards: defaults, cap, estimate, checkpoint
def _many(n_mech=3, n_elec=4):
    subs = [{"name": f"M{i}", "discipline": "mechanical", "role": f"mech {i}", "depends_on": []} for i in range(n_mech)]
    subs += [{"name": f"E{i}", "discipline": "electronics", "role": f"elec {i}", "depends_on": ["M0"] if i == 0 else []} for i in range(n_elec)]
    return Brief(prompt="make me a robot arm", goal="robot arm", subsystems=subs,
                 interfaces=[{"a": "E0", "b": "E1", "kind": "electrical", "detail": "bus"}, {"a": "M1", "b": "E2", "kind": "mount", "detail": "x"}],
                 requirements=[{"id": "R1", "text": "t", "provenance": "inferred", "subsystem": "E3"}])


def test_apply_coach_defaults_records_assumptions_only_without_ask():
    b = _many()
    msgs = []
    assert planner.apply_coach_defaults(b, "make me a robot arm", ask=input, on_event=msgs.append) == []   # interactive: nothing applied
    got = planner.apply_coach_defaults(b, "make me a robot arm", None, msgs.append)
    assert got and len(b.assumptions) == len(got) and all(a["source"] == "default" for a in b.answers)
    assert all(r["provenance"] != "user_stated" for r in b.requirements[1:]) and msgs
    good = "robot arm 5 kg payload 12 V 400 mm reach, PETG printed, indoor, M4 screws, 4 DOF servos"
    assert planner.apply_coach_defaults(_many(), good, None, msgs.append) == []


def test_cap_subsystems_merges_electronics_and_warns():
    b = _many(3, 4)
    notes = planner.cap_subsystems(b, 5)
    assert len(b.subsystems) == 4 and [s["name"] for s in b.subsystems].count("Electronics") == 1
    assert "E1" in notes[0] and b.warnings == notes
    assert b.requirements[0]["subsystem"] == "Electronics"
    assert len(b.interfaces) == 1
    b2 = _many(6, 1)
    n2 = planner.cap_subsystems(b2, 3)
    assert len(b2.subsystems) == 3 and "capped at 3" in n2[-1]
    assert all(d in {s["name"] for s in b2.subsystems} for s in b2.subsystems for d in s["depends_on"])


def _fake(calls, fail_on=None):
    class O:
        def __init__(self, p): self.project = p

    def create(request, provider, parent, dis, on_event=None, plan="off", fit_projects=None, **kw):
        if fail_on is not None and len(calls) == fail_on:
            calls.append("fail")
            raise ProviderError("rate limit")
        d = parent / f"proj{len(calls)}"
        d.mkdir(parents=True, exist_ok=True)
        (d / "design.step").write_text("")
        calls.append(request)
        return O(d)
    return create


def test_decompose_estimate_and_resume_after_provider_failure(tmp_path):
    msgs, calls = [], []
    with pytest.raises(P.AppError, match="resume"):
        planner.decompose(_many(2, 2), None, tmp_path, msgs.append, create=_fake(calls, fail_on=2), max_subsystems=5)
    assert any(m.startswith("estimate: 3 subsystem(s)") and "51 calls" in m for m in msgs) and any("merged" in m for m in msgs)
    assert len(calls) == 3                       # 2 built, 3rd failed
    msgs2, calls2 = [], []
    made = planner.decompose(_many(2, 2), None, tmp_path, msgs2.append, create=_fake(calls2), max_subsystems=5)
    assert any(m.startswith("estimate: 1 subsystem(s)") and "resuming" in m for m in msgs2)
    assert len(calls2) == 1 and len(made) == 3 and len(list(tmp_path.glob("robot-arm*"))) == 1
    cp = json.loads(next(tmp_path.glob("*/.oresme/decompose.json")).read_text())
    assert cp["complete"] is True
