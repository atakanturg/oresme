import json

from oresme.agent.runner import run_agent
from oresme.harness.requirements import Requirement
from oresme.harness.spec import ProjectSpec
from oresme.providers.base import Completion


def call(name, **args):
    return json.dumps({"tool": name, "args": args})


class Script:
    name = "script"

    def __init__(self, responses):
        self.responses = iter(responses)

    def complete(self, messages):
        return Completion(next(self.responses), self.name)


def spec():
    return ProjectSpec(
        "Fixed-fixture 1 kHz low-pass, including component tolerances", "PLA",
        [Requirement("LO", "corner >=900 Hz", "wc:ac:OUT:f3db_hz:min", ">=", 900),
         Requirement("HI", "corner <=1100 Hz", "wc:ac:OUT:f3db_hz:max", "<=", 1100)],
        discipline="electronics", sim={
            "fixture": {"parts": [{"ref": "VIN", "lib": "Simulation_SPICE:VDC", "value": "AC 1"}],
                        "nets": {"IN": ["VIN.1"], "GND": ["VIN.2"]}, "power_flags": ["GND", "IN"]},
            "analysis": [".ac dec 100 10 1meg"], "probes": {"ac": ["OUT"], "ac_in": "IN"},
            "tolerances": {"R": 0.01, "C": 0.05}, "e_series": "E24"})


def circuit(r="1.6k"):
    return {"parts": [{"ref": "R1", "lib": "Device:R", "value": r},
                      {"ref": "C1", "lib": "Device:C", "value": "100n"}],
            "nets": {"IN": ["R1.1"], "OUT": ["R1.2", "C1.1"], "GND": ["C1.2"]}}


def test_auto_verify_runs_real_corner_checks_but_does_not_deliver(tmp_path):
    responses = [call("set_circuit", circuit=circuit()), call("verify")]
    result = run_agent(spec(), Script(responses), tmp_path, max_steps=2)
    assert not result.delivered
    assert "wc:ac:OUT:f3db_hz:min" in result.state.ledger
    result = run_agent(spec(), Script(responses + [call("finish")]), tmp_path / "finished", max_steps=3)
    assert result.delivered


def test_changed_bad_circuit_cannot_reuse_verified_corner_results(tmp_path):
    responses = [call("set_circuit", circuit=circuit()), call("verify"),
                 call("set_circuit", circuit=circuit("16k")), call("verify"), call("finish")]
    result = run_agent(spec(), Script(responses), tmp_path, max_steps=5)
    assert not result.delivered
    measured = {m.metric: m.value for m in result.state.current_measurements()}
    assert measured["wc:ac:OUT:f3db_hz:max"] < 200


def test_failed_build_does_not_analyze_previous_shape(tmp_path):
    from oresme.harness.spec import LoadCase
    s = ProjectSpec("beam", "Al6061-T6", [Requirement("VALID", "valid", "is_valid", "==", 1)],
                    [LoadCase("LC", [{"axis": "x", "side": "min"}],
                              [{"axis": "x", "side": "max", "force": [0, 0, -5]}])])
    p = Script([call("set_design", script="raise ValueError('broken design')"), call("verify"), call("finish")])
    result = run_agent(s, p, tmp_path, max_steps=3)
    assert not result.delivered
    assert not result.state.current_measurements()
    history = (tmp_path / ".oresme/history.jsonl").read_text()
    assert '"name": "fea"' not in history
