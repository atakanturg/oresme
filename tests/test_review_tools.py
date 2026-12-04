"""Netlist per-edit diff, derating policy engine, deterministic TEST_PLAN."""
import copy
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lab"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import power_defs as D  # noqa: E402

from oresme.harness.requirements import Evidence, Requirement  # noqa: E402
from oresme.harness.rules import ELEC, gate_requirements  # noqa: E402
from oresme.harness.testplan import plan_items, render  # noqa: E402
from oresme.harness.validation import Measurement  # noqa: E402
from oresme.tools import derating, netlist_diff  # noqa: E402
from oresme.tools.parts import Stress  # noqa: E402

from test_parts import _box  # noqa: E402

P = D.P
RC = {"parts": [P("R1", "Device:R", "1k"), P("R2", "Device:R", "2k"), P("C1", "Device:C", "100n")],
      "nets": {"IN": ["R1.1"], "MID": ["R1.2", "R2.1", "C1.1"], "GND": ["R2.2", "C1.2"]}, "power_flags": ["IN", "GND"]}


def test_unchanged_has_empty_diff():
    assert netlist_diff.diff(RC, copy.deepcopy(RC))["lines"] == []


def test_dropped_renamed_changed_and_moved():
    n = copy.deepcopy(RC)
    n["parts"] = [p for p in n["parts"] if p["ref"] != "C1"]
    n["nets"]["MID"] = ["R1.2", "R2.1"]
    n["nets"]["GND"] = ["R2.2"]
    t = "\n".join(netlist_diff.diff(RC, n)["lines"])
    assert "DROPPED part C1" in t
    n2 = copy.deepcopy(RC)
    n2["parts"][1]["ref"] = "R9"
    n2["nets"]["MID"] = ["R1.2", "R9.1", "C1.1"]
    n2["nets"]["GND"] = ["R9.2", "C1.2"]
    t2 = "\n".join(netlist_diff.diff(RC, n2)["lines"])
    assert "RENAMED part R2 -> R9" in t2 and "DROPPED" not in t2 and "RECONNECTED" not in t2
    n3 = copy.deepcopy(RC)
    n3["nets"]["MID"], n3["nets"]["GND"] = ["R1.2", "R2.1"], ["R2.2", "C1.2", "C1.1"]      # C1.1 moved MID -> GND
    d3 = netlist_diff.diff(RC, n3)
    assert any("RECONNECTED pin C1.1: MID -> GND" in x for x in d3["lines"])
    n4 = copy.deepcopy(RC)
    n4["parts"][0]["value"] = "10k"
    assert netlist_diff.diff(RC, n4)["lines"] == ["CHANGED part R1: value '1k' -> '10k'"]


def test_merge_split_net_rename_and_undeclared():
    n = copy.deepcopy(RC)
    n["nets"] = {"IN": ["R1.1"], "X": ["R1.2", "R2.1", "C1.1"], "GND": ["R2.2", "C1.2"]}
    assert netlist_diff.diff(RC, n)["lines"] == ["RENAMED net MID -> X (same pins)"]
    m = copy.deepcopy(RC)
    m["nets"] = {"IN": ["R1.1", "R2.2", "C1.2"], "MID": ["R1.2", "R2.1", "C1.1"]}          # GND merged into IN
    d = netlist_diff.diff(RC, m, declared=["R1"])
    assert any(x.startswith("MERGED nets ['GND', 'IN']") for x in d["lines"]) and d["undeclared"]


def test_floating_and_unconnected_pins():
    c = copy.deepcopy(RC)
    c["nets"]["FLT"] = ["R1.1"] and ["C1.1"]
    c["nets"]["MID"] = ["R1.2", "R2.1"]
    out = netlist_diff.intrinsic_checks(c, {"R1": ["1", "2"], "R2": ["1", "2"], "C1": ["1", "2"]})
    assert any("FLOATING net FLT" in x for x in out)
    c2 = copy.deepcopy(RC)
    c2["nets"]["MID"] = ["R1.2", "R2.1"]
    assert any("UNCONNECTED" in x and "C1.1" in x for x in netlist_diff.intrinsic_checks(c2, {"C1": ["1", "2"]}))
    assert netlist_diff.intrinsic_checks(RC, {"R1": ["1", "2"], "R2": ["1", "2"], "C1": ["1", "2"]}) == []


def test_set_circuit_reports_diff_and_leaves_ledger_alone(tmp_path):
    fix = {"fixture": {"parts": [P("V1", D.V_, "5")], "nets": {"A": ["V1.1"], "GND": ["V1.2"]}, "power_flags": ["A", "GND"]}, "analysis": [".op"], "probes": {}}
    base = {"parts": [P("R1", "Device:R", "1k"), P("R2", "Device:R", "1k")], "nets": {"A": ["R1.1"], "M": ["R1.2", "R2.1"], "GND": ["R2.2"]}}
    st, b = _box(tmp_path, base, fix)
    out = b.t_set_circuit(base)
    assert "no structural change" in out
    edited = copy.deepcopy(base)
    edited["parts"] = [P("R1", "Device:R", "1k")]
    edited["nets"] = {"A": ["R1.1"], "M": ["R1.2"]}
    out = b.t_set_circuit(edited, declare=["R1"])
    assert "DROPPED part R2" in out and "UNDECLARED" in out and "FLOATING net M" in out
    assert not st.ledger                       # advice only


def test_derating_policies_resistor_95_vs_40():
    hi, lo = Stress("R1", "res", "power W", 0.95, 1.0), Stress("R2", "res", "power W", 0.40, 1.0)
    for pol, hi_ok, lo_ok in (("consumer", False, True), ("industrial", False, True), ("conservative", False, False)):
        a = {x.ref: x for x in derating.apply_policy([hi, lo], pol)}
        assert (a["R1"].ok, a["R2"].ok) == (hi_ok, lo_ok), pol
    assert derating.policy_summary([hi, lo], "industrial")[0] == pytest.approx(1.9)
    with pytest.raises(ValueError):
        derating.get_policy("military")


def test_derating_categories_and_tj():
    ss = [Stress("C1", "cap", "voltage V", 9, 10), Stress("U1", "reg", "junction temperature C (Ta=25)", 110, 125),
          Stress("Q1", "bjt", "collector current A", 0.6, 1.0), Stress("C2", "cap", "reverse V", 0.5, 1.0)]
    d = {x.ref: x for x in derating.apply_policy(ss, "industrial")}
    assert not d["C1"].ok and d["C1"].category == "cap_voltage"
    assert d["U1"].category == "tj" and d["U1"].allowed == 100 and not d["U1"].ok
    assert d["Q1"].ok and d["C2"].ok and d["C2"].category == derating.UNDERATED


def test_policy_metric_is_advice_gates_unchanged(tmp_path):
    fix = {"fixture": {"parts": [P("V1", D.V_, "10")], "nets": {"A": ["V1.1"], "GND": ["V1.2"]}, "power_flags": ["A", "GND"]}, "analysis": [".op"], "probes": {"op_voltages": ["A"]}}
    dut = {"parts": [P("R1", "Device:R", "1k", pkg="axial_1W")], "nets": {"A": ["R1.1"], "GND": ["R1.2"]}}
    st, b = _box(tmp_path, dut, fix)
    b.t_erc()
    out = b.t_simulate()
    led = {k: m.value for k, (m, _) in st.ledger.items()}
    assert led["rate:res"] == pytest.approx(0.1, rel=0.02)            # 0.1 W in 1 W: gate passes
    assert led["rate_policy"] == pytest.approx(0.2, rel=0.02)         # industrial allows 0.5 W -> 20 %
    assert "rate_policy" in out
    pol = next(r for r in ELEC if r.id == "E-RATE-POL")
    assert pol.tier == "advice" and pol.id not in {r.id for r in gate_requirements(st.spec)}
    st.spec.sim["derating_policy"] = "conservative"
    b.t_simulate()
    assert {k: m.value for k, (m, _) in st.ledger.items()}["rate_policy"] == pytest.approx(0.1 / 0.35, rel=0.02)


def test_testplan_covers_every_nonpass_item_once():
    reqs = [Requirement("R1", "mass <= 50 g", "mass_g", "<=", 50, "g"), Requirement("R2", "supply ripple", "pwr:ripple_mv", "<=", 20, "mV"),
            Requirement("R3", "load", "safety_factor", ">=", 2), Requirement("R4", "unmeasured thing", "wall_mm", ">=", 1, "mm"),
            Requirement("R5", "fail", "x_mm", "<=", 1, "mm")]
    ms = [Measurement("mass_g", 40, Evidence.CALCULATED, "cad"), Measurement("pwr:ripple_mv", 10, Evidence.ASSUMED, "datasheet"),
          Measurement("safety_factor", 3, Evidence.NEEDS_PHYSICAL_TEST, "fea"), Measurement("x_mm", 5, Evidence.CALCULATED, "cad"),
          Measurement("emc_note", 1, Evidence.NEEDS_CERTIFICATION, "none")]
    items = plan_items(reqs, ms, [{"text": "food safe", "reason": "no tool"}])
    by = {i["source"]: i for i in items}
    assert len(items) == len(set(by)) == 7
    assert [i["kind"] for i in items if i["source"] in ("R1",)] == ["software"]
    assert by["R2"]["kind"] == by["R3"]["kind"] == by["R4"]["kind"] == "bench" and by["R5"]["kind"] == "fix"
    assert "ledger:emc_note" in by and by["manual:1"]["evidence"] == "needs_certification"
    assert by["R2"]["criteria"] == "pwr:ripple_mv <= 20 mV" and "oscilloscope" in by["R2"]["equipment"]
    txt = render(reqs, ms, [{"text": "food safe", "reason": "no tool"}], "demo", "abc")
    assert txt == render(reqs, ms, [{"text": "food safe", "reason": "no tool"}], "demo", "abc")      # deterministic
    for k in by:
        assert txt.count(f". {k}:") == 1


def test_delivery_writes_test_plan(tmp_path):
    from test_electronics import PROBES, RC as RCC, SPEC, Script, tool
    from oresme.agent.runner import run_agent
    p = Script([tool("set_circuit", circuit=RCC, analysis=[".ac dec 100 10 1meg"], probes=PROBES), tool("erc"), tool("simulate"), tool("finish")])
    res = run_agent(SPEC, p, tmp_path, max_steps=4)
    tp = (res.report_path.parent / "TEST_PLAN.md").read_text()
    assert "# Test plan" in tp and "R1" in tp and "TEST_PLAN.md" in res.report_path.read_text()
