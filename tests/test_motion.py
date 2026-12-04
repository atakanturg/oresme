import pytest

from oresme.tools.cad import run_cad_script

M = {"centers": [[0, 0], [60, 0]], "teeth": [20, 40], "steps": 6}
TMPL = """from build123d import *
from bd_warehouse.gear import SpurGear
g1 = SpurGear(module=2, tooth_count=20, pressure_angle=20, thickness=8)
g2 = Pos(60, 0, 0) * Rot(0, 0, {phase}) * SpurGear(module=2, tooth_count=40, pressure_angle=20, thickness=8)
result = Compound([g1, g2])
"""


def _m(tmp_path, phase):
    return {x.metric: x.value for x in run_cad_script(TMPL.format(phase=phase), tmp_path, 1.24, motion=M).measurements}


def test_wrong_tooth_phase_interferes(tmp_path):
    assert _m(tmp_path, 0)["max_interference_mm3"] > 50


def test_correct_phase_meshes_through_a_full_pitch(tmp_path):
    m = _m(tmp_path, 4.5)
    assert m["max_interference_mm3"] < 1.0 and m["solid_count"] == 2
