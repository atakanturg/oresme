import pytest

from oresme.harness.tune import tune
from oresme.tools.cad import run_cad_script

CUP = """from build123d import *
t = P["wall"]
outer = Cylinder(20, 50)
inner = Pos(0, 0, t) * Cylinder(20 - t, 50)
result = outer - inner
"""


def test_tune_wall_to_hit_mass(tmp_path):
    def mass(wall):
        r = run_cad_script(CUP, tmp_path / f"w{wall:.4f}", params={"wall": wall})
        return {m.metric: m.value for m in r.measurements}["mass_g"]
    res = tune(mass, 0.5, 8.0, target=20.0, metric_tol=0.05)
    assert res.ok and res.metric_at_value == pytest.approx(20.0, abs=0.05)
    assert len(res.evaluations) < 15


def test_unreachable_target_reports_bounds():
    res = tune(lambda p: p * 2, 1, 5, target=100, metric_tol=0.1)
    assert not res.ok and "not reachable" in res.message and "10" in res.message


def test_evaluation_failure_is_reported():
    def boom(p):
        raise ValueError("bad geometry")
    res = tune(boom, 0, 1, 0.5, 0.1)
    assert not res.ok and "bad geometry" in res.message


def test_tune_stops_when_target_met_despite_noise():
    from oresme.harness.tune import tune
    f = lambda p: 100.0 - 10 * p + (1.5 if int(p * 1e4) % 2 else -1.5)    # sawtooth noise a bracketing solver chases forever
    r = tune(f, 0.0, 10.0, 50.0, metric_tol=2.0)
    assert r.ok and abs(r.metric_at_value - 50.0) <= 2.0
