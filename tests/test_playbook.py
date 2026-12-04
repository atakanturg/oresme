import copy

from oresme.agent.state import DesignState
from oresme.agent.tools import Toolbox
from oresme.calc.materials import get_material
from oresme.harness import playbook as pb
from oresme.harness.hardbench import grade, load_briefs, spec_dict
from oresme.harness.history import ProjectHistory
from oresme.harness.requirements import Evidence, Requirement
from oresme.harness.spec import ProjectSpec, spec_from_dict
from oresme.harness.validation import Measurement

CONCEPT = dict(
    criteria=[dict(name="torque", weight=3), dict(name="mass", weight=2), dict(name="cost", weight=1)],
    alternatives=[
        dict(name="spur", summary="three stage spur train in series", scores=dict(torque=5, mass=6, cost=9), calc=dict(expr="t*r", inputs=dict(t=0.4, r=20)),
             rejected_reason="loses on torque density: needs 3x the volume"),
        dict(name="planetary", summary="coaxial planetary stages with fixed ring", scores=dict(torque=9, mass=7, cost=5), calc=dict(expr="t*r*e", inputs=dict(t=0.4, r=60, e=0.9))),
        dict(name="cycloidal", summary="single stage cycloidal disc and pin ring", scores=dict(torque=8, mass=5, cost=3), calc=dict(expr="t*r", inputs=dict(t=0.4, r=30)),
             rejected_reason="loses on cost: needs ground profiles and extra bearings"),
    ],
    chosen="planetary",
    innovation=dict(contradiction="higher ratio increases volume and backlash at once", principle="nesting stages", simpler="drop stage 3 and use 8:1 per stage hardware",
                    prior_art=["ext:Maxon planetary catalogue"]))


def box(playbook=True, classes=("gearbox",)):
    spec = ProjectSpec("3-stage planetary gearbox", "PETG", [Requirement("R1", "mass", "mass_g", "<=", 600)])
    if playbook:
        pb.attach(spec, list(classes))
    import tempfile, pathlib
    d = pathlib.Path(tempfile.mkdtemp())
    st = DesignState(spec, get_material("PETG"), d)
    return Toolbox(st, ProjectHistory(d)), st


def test_stub_project_without_playbook_artifacts_cannot_finish():
    tb, st = box()
    st.script = "x"
    st.record(Measurement("mass_g", 300.0, Evidence.CALCULATED, "t"))
    out = tb.t_finish()
    assert out.startswith("NOT VERIFIED")
    for rid in ("P-CON-1", "P-BACK-1", "P-REF-1"):
        assert rid in out


def test_without_playbook_gate_unchanged():
    tb, st = box(playbook=False)
    st.script = "x"
    st.record(Measurement("mass_g", 300.0, Evidence.CALCULATED, "t"))
    assert tb.t_finish().startswith("VERIFIED")


def test_design_tools_refused_until_concept_valid_and_each_defect_blocks():
    tb, st = box()
    assert "refused by the approach playbook" in tb.call("set_design", {"script": "x"})
    assert "NOT valid" in tb.call("concept", {k: copy.deepcopy(v) for k, v in CONCEPT.items() if k != "alternatives"} | {"alternatives": CONCEPT["alternatives"][:2]})
    assert pb.concept_defects(CONCEPT) == []
    for mut, frag in [(lambda c: c["alternatives"][0].pop("rejected_reason"), "rejection reason"),
                      (lambda c: c["alternatives"][1].__setitem__("calc", dict(expr="5", inputs=dict(a=1))), "none of its inputs"),
                      (lambda c: c.__setitem__("chosen", "spur"), "override_reason"),
                      (lambda c: c["innovation"].__setitem__("prior_art", []), "prior_art"),
                      (lambda c: [a.__setitem__("scores", dict(torque=5, mass=5, cost=5)) for a in c["alternatives"]], "identically")]:
        c = copy.deepcopy(CONCEPT)
        mut(c)
        assert any(frag in x for x in pb.concept_defects(c)), frag
    assert "valid; design-writing tools unlocked" in tb.call("concept", copy.deepcopy(CONCEPT))
    assert "design stored" in tb.call("set_design", {"script": "x"})


def test_backer_agreement_required_and_disagreement_downgrades_claim():
    tb, st = box()
    tb.call("concept", copy.deepcopy(CONCEPT))
    tb.call("set_design", {"script": "x"})
    st.record(Measurement("mass_g", 300.0, Evidence.CALCULATED, "t"))
    st.record(Measurement("gear_output_torque_nm", 21.6, Evidence.CALCULATED, "t"))
    assert "echo" in tb.call("backer", dict(id="GB-TORQUE", expr="x", inputs=dict(x=21.6), metric="gear_output_torque_nm"))
    assert "not that kind" in tb.call("backer", dict(id="GB-TORQUE", expr="a*b", inputs=dict(a=1, b=2), metric="mass_g"))
    assert "EXCEEDS" in tb.call("backer", dict(id="GB-TORQUE", expr="t*r*e", inputs=dict(t=0.4, r=30, e=0.9), metric="gear_output_torque_nm"))
    out = tb.t_finish()
    assert "backers_failed" in out or "P-BACK-2" in out
    st.record(Measurement("mass_g", 300.0, Evidence.CALCULATED, "t"))
    r = tb._report()
    assert any(f.requirement.id == "P-BACK-2" and f.status != "pass" for f in r.findings)
    assert "OK" in tb.call("backer", dict(id="GB-TORQUE", expr="t*r*e", inputs=dict(t=0.4, r=60, e=0.9), metric="gear_output_torque_nm"))
    assert any(f.requirement.id == "P-BACK-2" and f.status == "pass" for f in tb._report().findings)
    assert any(f.requirement.id == "P-BACK-1" and f.status != "pass" for f in tb._report().findings)   # GB-TOOTH, GB-THERMAL still missing


def test_failed_backer_downgrades_the_metric_evidence():
    tb, st = box()
    st.script = "x"
    st.record(Measurement("gear_output_torque_nm", 21.6, Evidence.SIMULATED, "t"))
    tb.call("backer", dict(id="GB-TORQUE", expr="t*r", inputs=dict(t=0.4, r=10), metric="gear_output_torque_nm"))
    reqs, ms = pb.extras(st, [], st.current_measurements())
    assert next(m for m in ms if m.metric == "gear_output_torque_nm").evidence == Evidence.ASSUMED


def test_weakest_link_ranks_and_refine_gate_needs_targeted_iteration_or_stop():
    tb, st = box()
    st.script = "x"
    st.spec.requirements.append(Requirement("R2", "sf", "safety_factor", ">=", 2.0))
    st.record(Measurement("mass_g", 300.0, Evidence.CALCULATED, "t"))
    st.record(Measurement("safety_factor", 2.2, Evidence.SIMULATED, "t"))
    w = pb.weakest_link(st)
    assert w["target"] == "R2" and w["lowest_margin"][0]["id"] == "R2"
    assert "run `weakest`" in pb.refine_defects(st)[0]
    tb.call("weakest", {})
    assert "no refinement iteration yet" in pb.refine_defects(st)[0]
    st.script = "y"                                                 # design change: improve R2
    st.record(Measurement("mass_g", 300.0, Evidence.CALCULATED, "t"))
    st.record(Measurement("safety_factor", 2.6, Evidence.SIMULATED, "t"))
    tb.call("weakest", {})
    assert pb.refine_defects(st) == []
    st.script = "z"                                                 # no improvement of the targeted item and no diminishing return
    st.record(Measurement("mass_g", 500.0, Evidence.CALCULATED, "t"))
    st.record(Measurement("safety_factor", 2.1, Evidence.SIMULATED, "t"))
    tb.call("weakest", {})
    assert "did not improve" in pb.refine_defects(st)[0] or pb.stop_reason(st.refine_log)


def test_stop_rule_diminishing_returns_and_comfortable():
    base = dict(hash="a", target="R", metric="m", tmargin=0.1, margins={"R": 0.1})
    assert pb.stop_reason([{**base, "min_margin": 0.60}])
    assert pb.stop_reason([{**base, "min_margin": 0.10}, {**base, "hash": "b", "min_margin": 0.12}])
    assert not pb.stop_reason([{**base, "min_margin": 0.10}, {**base, "hash": "b", "min_margin": 0.30}])


def test_classify_and_prompt_text():
    assert "psu" in pb.classify("12V to 5V buck converter") and "gait" in pb.classify("hexapod leg")
    spec = ProjectSpec("tendon hand", "PETG", [])
    assert pb.attach(spec) and spec.playbook["classes"] == ["hand"]
    t = pb.prompt_text(spec)
    assert "CONCEPT FIRST" in t and "HAND-TENDON" in t and "weakest" in t


def test_hard_briefs_load_build_specs_and_grade():
    briefs = load_briefs()
    assert len(briefs) >= 6
    for b in briefs:
        spec = spec_from_dict(spec_dict(b))
        assert spec.playbook["concept"] and all(c in pb.BACKERS for c in spec.playbook["classes"])
        assert len(b["acceptance"]) >= 5
        assert not grade(b, {})["passed"]                         # unmeasured never passes
    b = next(x for x in briefs if x["id"] == "h5-balancer")
    ok = {r["metric"]: r["target"] for r in b["acceptance"]}
    assert grade(b, ok)["passed"]


def test_hand_calculated_phrase_is_not_the_hand_class():
    assert set(pb.classify("12 V to 5 V buck converter. Give a hand-calculated loss budget.")) == {"psu"}
    assert "hand" in pb.classify("a tendon-driven robot hand")


def _psu_box():
    spec = ProjectSpec("buck", "PETG", [Requirement("P4", "DRC clean", "drc_violations", "==", 0), Requirement("P1", "v", "sim:vout_avg", "==", 5, "", 0.2)])
    pb.attach(spec, ["psu"])
    import tempfile, pathlib
    d = pathlib.Path(tempfile.mkdtemp())
    st = DesignState(spec, get_material("PETG"), d)
    return Toolbox(st, ProjectHistory(d)), st


def test_backer_carries_forward_when_metric_unchanged_and_stales_when_moved():
    tb, st = _psu_box()
    st.script = "a"
    st.record(Measurement("sim:efficiency", 0.90, Evidence.SIMULATED, "t"))
    assert "OK" in tb.call("backer", dict(id="PSU-POWER", expr="a/b", inputs=dict(a=0.93, b=1.02), metric="sim:efficiency", tol_pct=5))
    assert len(pb.current_backers(st)) == 1
    st.script = "b"                                   # design changed, metric not yet re-measured: vanished -> stale
    assert pb.current_backers(st) == []
    st.record(Measurement("sim:efficiency", 0.91, Evidence.SIMULATED, "t"))   # within 5 %: carried and re-compared
    cb = pb.current_backers(st)
    assert len(cb) == 1 and cb[0]["carried"] and cb[0]["ok"] and abs(cb[0]["sim"] - 0.91) < 1e-12
    st.script = "c"
    st.record(Measurement("sim:efficiency", 0.80, Evidence.SIMULATED, "t"))   # moved beyond tolerance: stale
    assert pb.current_backers(st) == []


def test_unmeasured_hint_names_layout_tool_and_shows_in_finish():
    tb, st = _psu_box()
    st.record(Measurement("sim:vout_avg", 5.0, Evidence.SIMULATED, "t"))
    h = pb.unmeasured_hint(st)
    assert "P4" in h and "layout" in h and "P1" not in h
    assert "layout" in tb.t_finish()


def test_hard_step_budget_raised():
    from oresme.harness.hardbench import HARD_STEPS
    assert HARD_STEPS >= 80


def test_every_hard_brief_metric_has_a_producer():
    from oresme.harness import hardbench as hb
    briefs = hb.load_briefs()
    assert len(briefs) == 6
    missing = {b["id"]: hb.unproduced_metrics(b) for b in briefs if hb.unproduced_metrics(b)}
    assert not missing, f"acceptance metrics with no producing tool: {missing}"
    assert hb.unproduced_metrics({"acceptance": [{"metric": "no_such_metric_zz@A1"}]}) == ["no_such_metric_zz@A1"]


def test_stance_and_hand_metrics():
    from oresme.tools import balance as bl, tendon_check as tc
    m = bl.stance_metrics([0, 0], [[-50, -50], [50, -50], [50, 50], [-50, 50]], [3, 4])
    assert abs(m["stability_margin_mm"] - 50) < 1e-6 and abs(m["com_offset_mm"] - 5) < 1e-6
    assert bl.stance_metrics([80, 0], [[-50, -50], [50, -50], [50, 50], [-50, 50]])["stability_margin_mm"] < 0
    h = tc.hand_metrics(200, 10, {"index": 20}, fingers_per_servo=2, joint_arm_mm=8, finger_length_mm=70, efficiency=0.6)
    assert abs(h["fingertip_force_n"] - 200 / 10 / 2 * 0.6 * 8 / 70) < 1e-9 and h["tendon_check_fail"] == 0
    assert tc.hand_metrics(200, 2, {"index": 20})["tendon_check_fail"] >= 1


def _buck(n_reg=1, esr=False):
    parts = [dict(ref=f"U{i}", lib="Regulator_Switching:LM2596S-ADJ", value="") for i in range(1, n_reg + 1)]
    parts += [dict(ref=f"L{i}", lib="Device:L", value="33u") for i in range(1, n_reg + 1)] + [dict(ref="D1", lib="Device:D", value="1N5822"),
              dict(ref="C1", lib="Device:C", value="220u" + (" esr=0.1" if esr else ""))]
    return dict(parts=parts, nets={})


def test_plausibility_flags_ideal_ripple_redundancy_and_area_growth():
    from oresme.tools.claim_audit import plausibility as pl
    f = pl(_buck(), {"sim:ripple_pp": 7.7e-14}, 5.0)
    assert f and f[0][0] == "sim:ripple_pp"
    assert pl(_buck(), {"pwr:ripple_mv": 0.0005}, 5.0)                       # 0.5 uV
    assert pl(_buck(), {"sim:ripple_pp": 2e-4}, 5.0)                         # 0.004 % of Vout, no ESR modelled
    assert not pl(_buck(esr=True), {"sim:ripple_pp": 2e-4}, 5.0)
    assert not pl(_buck(), {"sim:ripple_pp": 0.02}, 5.0)                     # 20 mV is believable
    assert any(k == "" and "redundancy" in w for k, w in pl(_buck(5), {}, 5.0))
    assert any("identical" in w for k, w in pl(_buck(3), {}, 5.0))
    assert not pl(_buck(1), {"board_area_mm2": 1400.0}, 5.0, 1394.0)
    assert any("grew" in w for _, w in pl(_buck(), {"board_area_mm2": 4900.0}, 5.0, 1394.0))
    assert any("exceeds" in w for _, w in pl(_buck(), {"board_area_mm2": 4900.0}, 5.0, 4000.0, 2000.0))


def test_plausibility_downgrades_in_playbook_extras():
    import json as _j
    from types import SimpleNamespace as NS
    from oresme.harness import playbook as pb
    from oresme.harness.requirements import Evidence
    from oresme.harness.validation import Measurement
    st = NS(script=_j.dumps(dict(circuit=_buck(5))), spec=NS(requirements=[]))
    ms, flags = pb._plausibility_downgrade(st, [Measurement("sim:ripple_pp", 1e-9, Evidence.SIMULATED, "x")])
    assert ms[0].evidence == Evidence.ASSUMED and len(flags) == 3
