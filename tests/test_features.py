import pytest

from oresme.agent.analysis import fea_measurements
from oresme.calc.materials import get_material
from oresme.harness.spec import LoadCase
from oresme.tools.cad import run_cad_script
from oresme.tools.dfm import _mesh_from_step, feature_measurements, slice_holes

PLATE = ("from build123d import *\nr = Box(60,40,5)\n"
         "for x in (-25,25):\n    for y in (-15,15):\n        r = r - Pos(x,y,0)*Cylinder(2,5)\nresult = Pos(30,20,2.5)*r\n")


def test_holes_found_relative_to_corner(tmp_path):
    m = _mesh_from_step(run_cad_script(PLATE, tmp_path).step_path)
    h = slice_holes(m)
    assert len(h) == 4 and {(round(a), round(b)) for a, b, _ in h} == {(5, 5), (5, 35), (55, 5), (55, 35)}
    assert all(abs(d - 4.0) < 0.1 for *_, d in h)


def test_feature_present_and_absent(tmp_path):
    m = _mesh_from_step(run_cad_script(PLATE, tmp_path).step_path)
    ms = {x.metric: x.value for x in feature_measurements(m, [{"id": "H1", "x": 5, "y": 5, "d": 4.0}, {"id": "H2", "x": 30, "y": 20, "d": 4.0}])}
    assert ms["feature_H1"] == 1 and ms["feature_H2"] == 0 and ms["through_holes_z"] == 4


def test_hole_clamped_plate_fea(tmp_path):
    step = run_cad_script(PLATE, tmp_path).step_path
    lc = LoadCase("LC1", [{"kind": "hole", "axis": "z", "x": x, "y": y, "r": 2.0, "tol": 1.0} for x, y in ((5, 5), (5, 35), (55, 5), (55, 35))],
                  [{"axis": "z", "side": "max", "tol": 0.3, "force": [0, 0, -10]}], "board weight")
    ms, notes, n = fea_measurements(step, get_material("ABS"), lc, 2.5)
    assert 0 < ms["deflection_mm@LC1"].value < 5 and ms["fea_deflection_change_pct@LC1"].value < 10
