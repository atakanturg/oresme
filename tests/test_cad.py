import pytest

from oresme.harness.cad_backend import CadBackend
from oresme.harness.loop import run
from oresme.harness.requirements import Requirement
from oresme.harness.spec import specify
from oresme.providers.base import Completion
from oresme.tools.cad import CadError, run_cad_script

BOX = "from build123d import *\nresult = Box(20,10,5) - Cylinder(2,5)\n"


def test_measures_real_geometry(tmp_path):
    r = run_cad_script(BOX, tmp_path)
    m = {x.metric: x.value for x in r.measurements}
    assert m["bbox_x_mm"] == pytest.approx(20) and m["solid_count"] == 1 and m["is_valid"] == 1
    assert 937 < m["volume_mm3"] < 938
    assert r.step_path.exists()


def test_errors_surface(tmp_path):
    with pytest.raises(CadError):
        run_cad_script("raise ValueError('boom')", tmp_path)
    with pytest.raises(CadError):
        run_cad_script("x = 1", tmp_path)


class Fake:
    name = "fake"
    def __init__(self, replies): self.replies = list(replies)
    def available(self): return True
    def complete(self, messages): return Completion(self.replies.pop(0), "fake")


def test_specify_parses_and_rejects_unknown_metric():
    ok = '[{"id":"R1","text":"x","metric":"bbox_x_mm","comparator":"==","target":20,"tolerance":0.1}]'
    assert specify("box", Fake([ok]))[0].unit == "mm"
    with pytest.raises(Exception):
        specify("box", Fake(['[{"id":"R1","text":"x","metric":"strength","comparator":">=","target":1}]']))


def test_loop_recovers_from_crash_and_wrong_size(tmp_path):
    bad = "```python\nraise RuntimeError('x')\n```"
    small = "```python\nfrom build123d import *\nresult = Box(10,10,5)\n```"
    good = f"```python\n{BOX}```"
    reqs = [Requirement("R1", "20mm long", "bbox_x_mm", "==", 20, "mm", 0.1)]
    be = CadBackend(Fake([bad, small, good]), "plate", tmp_path)
    res = run(reqs, be, max_iters=4)
    assert res.delivered and res.iterations == 3


def test_hole_metrics(tmp_path):
    s = ("from build123d import *\nresult = Box(60,40,5)\n"
         "for x in (-20,20):\n    for y in (-10,10):\n        result = result - Pos(x,y,0)*Cylinder(2,5)\n"
         "result = result + Pos(0,0,5)*Cylinder(3,5)\n")  # boss must not count as a hole
    m = {x.metric: x.value for x in run_cad_script(s, tmp_path).measurements}
    assert m["hole_count"] == 4 and m["min_hole_diameter_mm"] == pytest.approx(4)
