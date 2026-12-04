import pytest

from oresme.tools.cad import run_cad_script
from oresme.tools.fea import FeaError, Load, Region, run_static

BEAM = "from build123d import *\nresult = Pos(50,0,0)*Box(100,10,5)\n"


def _metrics(res):
    return {m.metric: m.value for m in res.measurements}


def test_cantilever_matches_beam_theory(tmp_path):
    step = run_cad_script(BEAM, tmp_path).step_path
    m = _metrics(run_static(step, 70000, 0.33, [Region("x", "min")], [Load(Region("x", "max"), (0, 0, -10))], 2.5))
    analytic = 10 * 100**3 / (3 * 70000 * (10 * 5**3 / 12))
    assert m["deflection_mm"] == pytest.approx(analytic, rel=0.03)
    assert m["equilibrium_error"] < 1e-6


def test_unconstrained_is_rejected(tmp_path):
    step = run_cad_script(BEAM, tmp_path).step_path
    with pytest.raises(FeaError):
        run_static(step, 70000, 0.33, [], [Load(Region("x", "max"), (0, 0, -10))], 3)


def test_bad_region_is_rejected(tmp_path):
    step = run_cad_script(BEAM, tmp_path).step_path
    with pytest.raises(FeaError):
        run_static(step, 70000, 0.33, [Region("x", "value", value=999)], [], 3)


def test_oversized_mesh_is_refused_not_crashed(tmp_path):
    step = run_cad_script("from build123d import *\nresult = Box(100,50,40)\n", tmp_path).step_path
    with pytest.raises(FeaError, match="mesh too large"):
        run_static(step, 70000, 0.33, [Region("x", "min")], [Load(Region("x", "max"), (0, 0, -10))], 1.0)


def test_stl_path_matches_beam_theory(tmp_path):
    from build123d import export_stl, import_step
    step = run_cad_script(BEAM, tmp_path).step_path
    stl = tmp_path / "beam.stl"
    export_stl(import_step(str(step)), str(stl), tolerance=0.01)
    m = _metrics(run_static(stl, 70000, 0.33, [Region("x", "min")], [Load(Region("x", "max"), (0, 0, -10))], 2.5))
    assert m["deflection_mm"] == pytest.approx(10 * 100**3 / (3 * 70000 * (10 * 5**3 / 12)), rel=0.04)


def test_touching_same_material_blocks_act_as_one_body(tmp_path):
    mono = run_cad_script("from build123d import *\nresult = Pos(30,0,0)*Box(60,10,10)\n", tmp_path / "a")
    asm = run_cad_script("from build123d import *\nresult = Compound(children=[Pos(15,0,0)*Box(30,10,10), Pos(45,0,0)*Box(30,10,10)])\n", tmp_path / "b")
    fixed, loads = [Region("x", "min")], [Load(Region("x", "max"), (0, 0, -100.0))]
    a = run_static(mono.step_path, 200000.0, 0.3, fixed, loads, 4.0)
    b = run_static(asm.step_path, 200000.0, 0.3, fixed, loads, 4.0)
    da = {m.metric: m.value for m in a.measurements}["deflection_mm"]
    db = {m.metric: m.value for m in b.measurements}["deflection_mm"]
    assert db == pytest.approx(da, rel=0.05)
    assert {m.metric: m.value for m in b.measurements}["equilibrium_error"] < 1e-6


def test_floating_solid_is_refused(tmp_path):
    asm = run_cad_script("from build123d import *\nresult = Compound(children=[Pos(15,0,0)*Box(30,10,10), Pos(60,0,0)*Box(30,10,10)])\n", tmp_path)
    with pytest.raises(FeaError, match="FLOATING"):
        run_static(asm.step_path, 200000.0, 0.3, [Region("x", "min")], [Load(Region("x", "max"), (0, 0, -100.0))], 4.0)


def test_meshing_crash_becomes_fea_error_not_process_death():
    import oresme.tools.fea as fea
    with pytest.raises(FeaError, match="crashed"):
        fea._isolated("_selfcrash", timeout=30)
