import pytest

from oresme.tools.cad import run_cad_script
from oresme.tools.dfm import dfm_measurements

BOX = """from build123d import *
outer = Box(50, 30, 20)
result = outer - Pos(0, 0, 2) * Box(46, 26, 20)   # open top, 2 mm walls and floor
"""


def _m(script, tmp_path):
    step = run_cad_script(script, tmp_path).step_path
    return {m.metric: m.value for m in dfm_measurements(step)}


def test_wall_thickness_of_open_box(tmp_path):
    m = _m(BOX, tmp_path)
    assert m["min_wall_thickness_mm"] == pytest.approx(2.0, abs=0.2)
    assert m["overhang_area_mm2"] == pytest.approx(0, abs=1e-6)  # nothing hangs over the bed


def test_overhang_detected(tmp_path):
    t_shape = "from build123d import *\nresult = Box(10,10,10) + Pos(0,0,5)*Box(40,10,4)\n"
    m = _m(t_shape, tmp_path)
    assert m["overhang_area_mm2"] > 100   # underside of the cantilevered arms


def test_wall_metric_is_deterministic(tmp_path):
    step = run_cad_script(BOX, tmp_path).step_path
    a = {m.metric: m.value for m in dfm_measurements(step)}
    b = {m.metric: m.value for m in dfm_measurements(step)}
    assert a == b
