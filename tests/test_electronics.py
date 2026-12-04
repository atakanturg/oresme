import json

import pytest

from oresme.agent.runner import run_agent
from oresme.harness.requirements import Requirement
from oresme.harness.spec import ProjectSpec
from oresme.providers.base import Completion
from oresme.tools.spice import ac_metrics, run_op


def tool(name, **a):
    return "```tool\n" + json.dumps({"tool": name, "args": a}) + "\n```"


class Script:
    name = "script"
    def __init__(self, r): self.r = list(r)
    def available(self): return True
    def complete(self, m): return Completion(self.r.pop(0), "script")


RC = {"parts": [{"ref": "V1", "lib": "Simulation_SPICE:VDC", "value": "AC 1"}, {"ref": "R1", "lib": "Device:R", "value": "1k"},
                {"ref": "C1", "lib": "Device:C", "value": "159.155n"}],
      "nets": {"IN": ["V1.1", "R1.1"], "OUT": ["R1.2", "C1.1"], "GND": ["V1.2", "C1.2"]}, "power_flags": ["GND", "IN"]}
PROBES = {"ac": ["OUT"], "gains_at_hz": [10000]}
SPEC = ProjectSpec("1 kHz RC low-pass", "PLA", [
    Requirement("R1", "cutoff 1 kHz +/-5%", "ac:OUT:f3db_hz", "==", 1000, "Hz", 50),
    Requirement("R2", "attenuates >= 18 dB at 10 kHz", "ac:OUT:gain_db@10000", "<=", -18, "dB", 0)], discipline="electronics")


def test_rc_filter_verified(tmp_path):
    p = Script([tool("set_circuit", circuit=RC, analysis=[".ac dec 100 10 1meg"], probes=PROBES),
                tool("erc"), tool("simulate"), tool("finish")])
    res = run_agent(SPEC, p, tmp_path, max_steps=4)
    assert res.delivered
    assert (tmp_path / "deliverable" / "design.kicad_sch").exists()
    assert "Material" not in (tmp_path / "deliverable" / "REPORT.md").read_text()


def test_erc_gate_blocks_dangling_pin(tmp_path):
    bad = json.loads(json.dumps(RC))
    bad["nets"]["OUT"] = ["R1.2"]          # C1.1 left unconnected: ERC error + wrong circuit
    p = Script([tool("set_circuit", circuit=bad, analysis=[".ac dec 100 10 1meg"], probes=PROBES),
                tool("erc"), tool("simulate"), tool("finish")])
    res = run_agent(SPEC, p, tmp_path, max_steps=4)
    assert not res.delivered


def test_cannot_deliver_without_erc(tmp_path):
    p = Script([tool("set_circuit", circuit=RC, analysis=[".ac dec 100 10 1meg"], probes=PROBES),
                tool("simulate"), tool("finish")])
    assert not run_agent(SPEC, p, tmp_path, max_steps=3).delivered   # sim passes, ERC never ran


def test_led_operating_point(tmp_path):
    led = {"parts": [{"ref": "V1", "lib": "Simulation_SPICE:VDC", "value": "5"}, {"ref": "R1", "lib": "Device:R", "value": "150"},
                     {"ref": "D1", "lib": "Device:LED", "value": "LED"}],
           "nets": {"VCC": ["V1.1", "R1.1"], "N1": ["R1.2", "D1.2"], "GND": ["V1.2", "D1.1"]}, "power_flags": ["VCC", "GND"]}
    spec = ProjectSpec("LED 15-25 mA", "PLA", [Requirement("R1", "LED current", "op:isrc(V1)", ">=", 0.015, "A"),
                                               Requirement("R2", "LED current max", "op:isrc(V1)", "<=", 0.025, "A")], discipline="electronics")
    p = Script([tool("set_circuit", circuit=led, probes={"op_currents": ["V1"]}), tool("erc"), tool("simulate"), tool("finish")])
    res = run_agent(spec, p, tmp_path, max_steps=4)
    assert res.delivered
    assert 0.015 < res.state.ledger["op:isrc(V1)"][0].value < 0.025   # (5-1.9)/150 ~ 20 mA


def test_ac_metrics_single_pole():
    import numpy as np
    f = np.logspace(1, 6, 600)
    h = 1 / (1 + 1j * f / 1000)
    m = ac_metrics(f, h, [10000])
    assert m["f3db_hz"] == pytest.approx(1000, rel=0.01) and m["gain_db@10000"] == pytest.approx(-20.04, abs=0.1)


FIX_SPEC = ProjectSpec("1 kHz RC low-pass between IN and OUT", "PLA", [
    Requirement("R1", "cutoff 1 kHz +/-5%", "ac:OUT:f3db_hz", "==", 1000, "Hz", 50)], discipline="electronics",
    sim={"fixture": {"parts": [{"ref": "VIN", "lib": "Simulation_SPICE:VDC", "value": "AC 7"}],
                     "nets": {"IN": ["VIN.1"], "GND": ["VIN.2"]}, "power_flags": ["GND", "IN"]},
         "analysis": [".ac dec 100 10 1meg"], "probes": {"ac": ["OUT"], "ac_in": "IN"}})
DUT = {"parts": [{"ref": "R1", "lib": "Device:R", "value": "1k"}, {"ref": "C1", "lib": "Device:C", "value": "159.155n"}],
       "nets": {"IN": ["R1.1"], "OUT": ["R1.2", "C1.1"], "GND": ["C1.2"]}}


def test_fixture_normalises_source_amplitude(tmp_path):
    p = Script([tool("set_circuit", circuit=DUT), tool("erc"), tool("simulate"), tool("finish")])
    res = run_agent(FIX_SPEC, p, tmp_path, max_steps=4)
    assert res.delivered       # AC 7 stimulus does not distort gain/cutoff because H = v(out)/v(in)


def test_builder_cannot_bring_own_source_or_override_analysis(tmp_path):
    cheat = json.loads(json.dumps(DUT))
    cheat["parts"].append({"ref": "V9", "lib": "Simulation_SPICE:VDC", "value": "AC 1"})
    cheat["nets"]["IN"].append("V9.1"); cheat["nets"]["GND"].append("V9.2")
    p = Script([tool("set_circuit", circuit=cheat, analysis=[".ac dec 1 1 2"], probes={"ac": ["IN"]}), tool("finish")])
    res = run_agent(FIX_SPEC, p, tmp_path, max_steps=2)
    assert not res.delivered and res.state.script == ""     # rejected, nothing stored


TOL_SPEC = ProjectSpec("1 kHz RC low-pass, E24 parts, 1% R / 5% C", "PLA", [
    Requirement("R1", "worst-case corner >= 900 Hz", "wc:ac:OUT:f3db_hz:min", ">=", 900, "Hz"),
    Requirement("R2", "worst-case corner <= 1100 Hz", "wc:ac:OUT:f3db_hz:max", "<=", 1100, "Hz")], discipline="electronics",
    sim={**FIX_SPEC.sim, "e_series": "E24", "tolerances": {"R": 0.01, "C": 0.05}})


def test_e24_gate_and_worst_case(tmp_path):
    exact = {"parts": [{"ref": "R1", "lib": "Device:R", "value": "1590"}, {"ref": "C1", "lib": "Device:C", "value": "100n"}],
             "nets": DUT["nets"]}
    p = Script([tool("set_circuit", circuit=exact), tool("erc"), tool("simulate"), tool("worst_case"), tool("finish")])
    assert not run_agent(TOL_SPEC, p, tmp_path / "a", max_steps=5).delivered     # 1590 is not an E24 value
    std = {"parts": [{"ref": "R1", "lib": "Device:R", "value": "1.6k"}, {"ref": "C1", "lib": "Device:C", "value": "100n"}], "nets": DUT["nets"]}
    p = Script([tool("set_circuit", circuit=std), tool("erc"), tool("simulate"), tool("worst_case"), tool("finish")])
    res = run_agent(TOL_SPEC, p, tmp_path / "b", max_steps=5)
    assert res.delivered       # 1.6k/100n -> 994.7 Hz nominal; corners ~ 930..1065 Hz


def test_eseries_helpers():
    from oresme.tools.eseries import is_standard, nearest, parse_value
    assert parse_value("4.7k") == 4700 and parse_value("100nF") == pytest.approx(1e-7) and parse_value("1meg") == 1e6
    assert is_standard(4700) and is_standard(2.2e-8) and not is_standard(1590) and not is_standard(11250)
    assert nearest(1590) == pytest.approx(1600)


def test_freeform_needs_behaviour_claim(tmp_path):
    from oresme.harness.spec import ProjectSpec as PS
    def free():
        return PS("an RC low-pass", "PLA", [], discipline="electronics")
    steps = [tool("set_circuit", circuit=RC, analysis=[".ac dec 100 10 1meg"], probes=PROBES), tool("erc"), tool("simulate")]
    assert not run_agent(free(), Script(steps + [tool("finish")]), tmp_path / "a", max_steps=4).delivered      # ERC alone is not behaviour
    bad = tool("claim", text="cutoff 5 kHz", metric="ac:OUT:f3db_hz", comparator="==", target=5000, tolerance=50)
    assert not run_agent(free(), Script(steps + [bad, tool("finish")]), tmp_path / "b", max_steps=5).delivered  # a failing claim blocks
    ok = tool("claim", text="cutoff 1 kHz", metric="ac:OUT:f3db_hz", comparator="==", target=1000, tolerance=50)
    assert run_agent(free(), Script(steps + [ok, tool("finish")]), tmp_path / "c", max_steps=5).delivered
