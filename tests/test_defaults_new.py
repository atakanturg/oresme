"""The 12 object classes added for the prompt ladder: bounds/sources, buildable cases, deterministic (no model) compile of all 24 ladder prompts."""
import json
import sys
from pathlib import Path

import pytest

from oresme.harness.cases import synthesize, validate_entries
from oresme.harness.intent import compile_intent, load_defaults, matched_objects

NEW = ["sheet_metal_bracket", "extrusion_frame", "bench_psu", "snap_fit", "balancing_robot", "sheet_metal_enclosure", "pet_feeder", "planetary_gearbox",
       "print_in_place_hinge", "motion_plan", "cnc_housing", "pump_system"]
MECH_DETAIL = ["sheet_metal_bracket", "extrusion_frame", "bench_psu", "snap_fit", "balancing_robot", "sheet_metal_enclosure", "pet_feeder", "planetary_gearbox",
               "print_in_place_hinge", "cnc_housing", "pump_system"]
MULTI = ["bench_psu", "balancing_robot", "sheet_metal_enclosure", "pet_feeder", "planetary_gearbox", "cnc_housing", "pump_system", "motion_plan"]
LADDER = Path(__file__).resolve().parents[1] / "lab" / "prompts" / "ladder.json"


def test_new_classes_params_bounds_sources_and_cases_build():
    d = load_defaults()
    for o in NEW:
        od = d["objects"][o]
        assert od["aliases"] and od["cases"] and 1 <= len(od["questions"]) <= 3, o
        assert all(q["question"] and q["default"] and q["why"] for q in od["questions"]), o
        for k, v in od["params"].items():
            assert v["min"] <= v["value"] <= v["max"] and v["source"], (o, k)
        res = synthesize(od["aliases"][0] + " in steel with a 256 mm bed", [o], d, [])
        ents, manual, w2 = validate_entries(res["entries"], res["spec_fields"])
        assert ents and not w2 and not manual and len(ents) == len(res["entries"]), (o, w2, manual)
        for m in od.get("manual", []):
            assert f"{o}" and m["src"] in od["params"], (o, m)


def test_detail_checklists_and_subsystems():
    d = load_defaults()
    for o in MECH_DETAIL:
        ds = d["objects"][o]["detail"]
        assert ds["min_parts"] >= 3 and 0 < ds["min_score"] <= 100 and len(ds["must_include"]) >= 4, o
        assert all(c["name"] and c["any"] and c["hint"] for c in ds["must_include"]), o
    for o in MULTI:
        names = {s["name"] for s in d["objects"][o]["subsystems"]}
        assert len(names) >= 3, o
        assert all(x in names for s in d["objects"][o]["subsystems"] for x in s["depends_on"]), o


def test_alias_and_pattern_matching():
    m = lambda p: matched_objects(p)   # noqa: E731
    assert "sheet_metal_enclosure" in m("enclosure for a sensor made from folded 1.5 mm sheet aluminium with a gasketed lid")
    assert "cnc_housing" in m("production-ready CNC milled aluminium housing for a handheld device")
    assert "print_in_place_hinge" in m("a large print-in-place articulated desk lamp")
    assert "planetary_gearbox" in m("compact two-stage planetary or spur gearbox")
    assert "snap_fit" in m("printed in parts that snap together")
    assert {"pet_feeder", "motor_driver"} <= set(m("smart pet feeder with an auger"))
    assert "pump_system" not in m("a phone stand")


def test_user_numbers_override_and_derived_values():
    b = compile_intent("a planetary gearbox 25:1 for a 400 W brushless motor, steel gears", None)
    case = next(c for c in b.cases if c["id"] == "pg_ratio")
    assert case["params"]["ratio_target"] == 25 and case["params"]["motor_power_w"] == 400
    b = compile_intent("folded 1.5 mm sheet aluminium enclosure", None)
    assert b.spec_fields["sheet_thickness_mm"] == 1.5 and b.spec_fields["process"] == "sheet_metal"
    b = compile_intent("a pump that waters 3 L per day", None)
    assert any("pump runs 120 s/day" in m["text"] or "120 s/day" in m["text"] for m in b.requirements)


def test_offline_compile_is_deterministic_and_has_no_provider():
    a = compile_intent("self-balancing robot on 2S lipo", None)
    b = compile_intent("self-balancing robot on 2S lipo", None)
    assert a.to_dict() == b.to_dict()
    assert a.subsystems and a.open_questions and {"bal_drive", "bal_fall"} <= {c["id"] for c in a.cases}
    assert len(a.open_questions) <= 3


def test_ladder_all_24_prompts_match_expected_new_classes():
    prompts = json.loads(LADDER.read_text())["prompts"]
    assert len(prompts) == 24
    new_seen = set()
    for p in prompts:
        b = compile_intent(p["prompt"], None)
        got = matched_objects(p["prompt"])
        for e in p["expected_object_classes"]:
            if e.startswith("NEW:"):
                assert e[4:] in got, (p["id"], got)
                new_seen.add(e[4:])
        if any(e.startswith("NEW:") for e in p["expected_object_classes"]):
            assert b.cases, p["id"]
        assert not [w for w in b.warnings if "dropped" in w], (p["id"], b.warnings)
    assert new_seen == set(NEW)


def test_compile_ladder_script_runs():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lab"))
    import compile_ladder
    rows = compile_ladder.run()
    assert len(rows) == 24 and all("brief" in r for r in rows)
