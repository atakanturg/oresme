import pytest

from oresme.tools.cad import run_cad_script

SCRIPT = '''from build123d import *
base = Box(40, 40, 10); base.label = "base"
pin = Pos(0, 0, 8) * Cylinder(4, 10); pin.label = "pin"
far = Pos(0, 0, 40) * Box(5, 5, 5); far.label = "far"
result = Compound(children=[base, pin, far])
'''


def test_assembly_pair_metrics(tmp_path):
    ms = {m.metric: m.value for m in run_cad_script(SCRIPT, tmp_path).measurements}
    assert ms["pair_interference_mm3@base|pin"] == pytest.approx(3.14159265 * 16 * 2, rel=1e-3)   # 2 mm of the pin sinks into the base
    assert ms["pair_interference_mm3@base|far"] == 0 and ms["pair_gap_mm@base|far"] == pytest.approx(32.5, abs=1e-6)
    assert ms["asm_interference_mm3"] > 0 and ms["asm_min_gap_mm"] == 0


def test_fixture_fit_and_convexity(tmp_path):
    from build123d import Box, Pos, export_step
    board = tmp_path / "board.step"
    export_step(Pos(0, 0, 3) * Box(20, 20, 4), str(board))
    fx = [{"name": "board", "step": str(board), "pos": [0, 0, 0]}]
    lid = "from build123d import *\nresult = Pos(0, 0, 10) * Box(30, 30, 4)\n"        # sits 3 mm above the board top (z 5 -> 8)
    ms = {m.metric: m.value for m in run_cad_script(lid, tmp_path / "a", fixtures=fx).measurements}
    assert ms["pair_gap_mm@design|board"] == pytest.approx(3.0, abs=1e-6) and ms["pair_interference_mm3@design|board"] == 0
    assert ms["volume_mm3"] == pytest.approx(30 * 30 * 4)           # the fixture is not part of the design's own volume
    hit = "from build123d import *\nresult = Pos(0, 0, 6) * Box(30, 30, 4)\n"
    ms = {m.metric: m.value for m in run_cad_script(hit, tmp_path / "b", fixtures=fx).measurements}
    assert ms["pair_interference_mm3@design|board"] > 0
    ell = "from build123d import *\nresult = Box(40, 10, 5) + Pos(-17.5, 0, 17.5) * Box(5, 10, 30)\n"
    assert {m.metric: m.value for m in run_cad_script(ell, tmp_path / "c").measurements}["convexity_ratio"] < 0.6
    assert {m.metric: m.value for m in run_cad_script(lid, tmp_path / "d").measurements}["convexity_ratio"] > 0.99


def test_relative_workdir_works(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    ms = run_cad_script("from build123d import *\nresult = Box(5, 5, 5)\n", __import__("pathlib").Path("rel/run1"))
    assert abs({m.metric: m.value for m in ms.measurements}["volume_mm3"] - 125) < 1e-6
