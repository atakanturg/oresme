from oresme.harness.history import ProjectHistory
from oresme.harness.loop import run
from oresme.harness.requirements import Evidence, Requirement
from oresme.harness.validation import Measurement, validate
from oresme.providers import get_provider, provider_names

REQ = Requirement("R1", "mass under 100 g", "mass_g", "<=", 100, "g")


def test_pass_fail_unmeasured():
    ok = validate([REQ], [Measurement("mass_g", 90, Evidence.CALCULATED, "volume*density")])
    assert ok.all_pass
    bad = validate([REQ], [Measurement("mass_g", 120, Evidence.CALCULATED, "x")])
    assert bad.failures()[0].status == "fail"
    assert validate([REQ], []).failures()[0].status == "unmeasured"


def test_assumption_cannot_satisfy():
    r = validate([REQ], [Measurement("mass_g", 1, Evidence.ASSUMED, "guess")])
    assert not r.all_pass


def test_loop_improves_from_feedback():
    class B:
        def design(self, reqs, feedback):
            return 120 if feedback is None else 80
        def measure(self, d):
            return [Measurement("mass_g", d, Evidence.CALCULATED, "stub")]
    res = run([REQ], B())
    assert res.delivered and res.iterations == 2


def test_history(tmp_path):
    h = ProjectHistory(tmp_path)
    h.record("assumption", text="PLA density 1.24 g/cm3")
    assert h.entries()[0]["kind"] == "assumption"


def test_registry():
    assert {"claude-code", "codex", "ollama"} <= set(provider_names())
    get_provider("ollama", model="x")
