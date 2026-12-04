import sys
from pathlib import Path
import json

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lab"))
from functional_circuits import HB_DUT, TASKS, score
from oresme.tools.circuit import CircuitError
from oresme.agent.etools import ElecBox
from oresme.agent.state import DesignState
from oresme.calc.materials import get_material
from oresme.harness.history import ProjectHistory
from oresme.harness.spec import spec_from_dict


def test_drv8871_like_forward_reverse_brake_truth_table(tmp_path):
    assert not any(p["ref"] in {"RM", "LM"} for p in HB_DUT["parts"])
    assert any(p["ref"] == "RM" and p["value"] == "12" for p in
               TASKS["drv8871-state-functional-v2"]["spec"]["sim"]["fixture"]["parts"])
    assert next(p for p in HB_DUT["parts"] if p["ref"] == "RILIM")["value"] == "33k"
    report, metrics, _ = score("drv8871-state-functional-v2", HB_DUT, tmp_path / "reference")
    assert report.all_pass
    assert metrics["sim:fwd1"] > 10 and metrics["sim:fwd2"] < 1
    assert metrics["sim:rev1"] < 1 and metrics["sim:rev2"] > 10
    assert metrics["sim:brake1"] < 1 and metrics["sim:brake2"] < 1

    wrong = {**HB_DUT, "parts": [dict(p) for p in HB_DUT["parts"]],
             "nets": {n: list(pins) for n, pins in HB_DUT["nets"].items()}}
    wrong["nets"]["IN1"], wrong["nets"]["IN2"] = wrong["nets"]["IN2"], wrong["nets"]["IN1"]
    negative, _, _ = score("drv8871-state-functional-v2", wrong, tmp_path / "swapped-inputs")
    assert not negative.all_pass


def test_fixture_rating_exemption_does_not_exempt_dut_parts(tmp_path):
    report, metrics, _ = score("drv8871-state-functional-v2", HB_DUT, tmp_path / "fixture-load")
    assert report.all_pass
    assert metrics["rate:res"] < 1  # only the DUT's 33 kOhm ILIM resistor is rated

    overloaded = {**HB_DUT, "parts": [dict(p) for p in HB_DUT["parts"]],
                  "nets": {n: list(pins) for n, pins in HB_DUT["nets"].items()}}
    overloaded["parts"].append({"ref": "RBAD", "lib": "Device:R", "value": "100", "pkg": "0805"})
    overloaded["nets"]["VM"].append("RBAD.1")
    overloaded["nets"]["GND"].append("RBAD.2")
    bad_report, bad_metrics, _ = score("drv8871-state-functional-v2", overloaded, tmp_path / "overloaded-dut")
    assert bad_metrics["rate:res"] > 1
    assert not bad_report.all_pass

    spoof = {**HB_DUT, "parts": [dict(p) for p in HB_DUT["parts"]] +
             [{"ref": "RM", "lib": "Device:R", "value": "100", "pkg": "0805"}],
             "nets": {n: list(pins) for n, pins in HB_DUT["nets"].items()}}
    spec = spec_from_dict(TASKS["drv8871-state-functional-v2"]["spec"])
    state = DesignState(spec, get_material("PLA"), tmp_path / "spoof")
    box = ElecBox(state, ProjectHistory(tmp_path / "spoof"))
    state.script = json.dumps({"circuit": spoof, "analysis": [], "probes": {}})
    try:
        box.t_simulate()
    except CircuitError as exc:
        assert "reserved by the test fixture" in str(exc)
    else:
        raise AssertionError("candidate reused a fixture ref to evade DUT-only ratings")
