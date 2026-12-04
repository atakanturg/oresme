import math

import pytest

from oresme.tools.cad import run_cad_script
from oresme.tools.fea import Load, Region
from oresme.tools.modal_thermal import _run_auto, run_buckling, run_modal, run_thermal

BEAM = "from build123d import *\nresult = Pos(50,0,0)*Box(100,10,5)\n"


@pytest.fixture(scope="module")
def beam(tmp_path_factory):
    return run_cad_script(BEAM, tmp_path_factory.mktemp("b")).step_path


def test_cantilever_f1_and_convergence(beam):
    E, rho, I, A, L = 70000, 2.7, 10 * 5**3 / 12, 50.0, 100.0
    f_an = (1.8751**2 / (2 * math.pi)) * math.sqrt(E * I / (rho * 1e-9 * A * L**4))
    f = {}
    for h in (4.0, 2.8):
        r = run_modal(beam, E, 0.33, rho, [Region("x", "min")], 3, h)
        f[h] = {m.metric: m.value for m in r.measurements}
    print("modal FEA", f[2.8]["first_mode_hz"], "analytic", f_an)
    assert f[2.8]["first_mode_hz"] == pytest.approx(f_an, rel=0.04)
    assert abs(f[4.0]["first_mode_hz"] - f[2.8]["first_mode_hz"]) / f[2.8]["first_mode_hz"] < 0.03
    assert f[2.8]["modal_freq_hz:2"] > f[2.8]["first_mode_hz"]


def test_euler_buckling_cantilever(beam):
    E, I, L = 70000, 10 * 5**3 / 12, 100.0
    p_cr = math.pi**2 * E * I / (4 * L**2)
    P = 1000.0
    r = run_buckling(beam, E, 0.33, [Region("x", "min")], [Load(Region("x", "max"), (-P, 0, 0))], 2.8)
    lam = r.measurements[0].value
    print("buckling FEA", lam * P, "Euler", p_cr)
    assert lam * P == pytest.approx(p_cr, rel=0.06)


def test_thermal_1d_series(beam):
    # heat P into x=0 face, convection h on x=max face, lateral faces insulated
    k, h, P, Ta = 167.0, 100.0, 2.0, 25.0
    A = 50e-6; L = 0.1
    t_an = Ta + P / (h * A) + P * L / (k * A)
    r = run_thermal(beam, k, [], [(Region("x", "min"), P)], [(Region("x", "max"), h, Ta)], 3.0)
    m = {x.metric: x.value for x in r.measurements}
    print("thermal FEA", m["max_temp_c"], "analytic", t_an)
    assert m["max_temp_c"] == pytest.approx(t_an, rel=0.01)
    assert m["thermal_resistance_k_per_w"] == pytest.approx((t_an - Ta) / P, rel=0.01)


def test_thermal_fin_closed_form(tmp_path):
    step = run_cad_script("from build123d import *\nresult = Pos(25,0,0)*Box(50,5,5)\n", tmp_path).step_path
    k, h, Tb, Ta = 167.0, 50.0, 85.0, 25.0
    L, Pm, Ac = 0.05, 0.02, 25e-6
    m = math.sqrt(h * Pm / (k * Ac))
    Q_an = math.sqrt(h * Pm * k * Ac) * (Tb - Ta) * (math.sinh(m * L) + h / (m * k) * math.cosh(m * L)) / (math.cosh(m * L) + h / (m * k) * math.sinh(m * L))
    r, _ = _run_auto(lambda s, *a: run_thermal(s, k, [(Region("x", "min"), Tb)], [], [(None, h, Ta)], a[-1]), step, 2.5)
    q = {x.metric: x.value for x in r.measurements}["heat_flow_w"]
    print("fin FEA", q, "analytic", Q_an)
    assert q == pytest.approx(Q_an, rel=0.03)


def test_spec_and_toolbox_roundtrip(tmp_path):
    from oresme.agent.state import DesignState
    from oresme.agent.tools import Toolbox
    from oresme.harness.history import ProjectHistory
    from oresme.harness.spec import spec_from_dict
    spec = spec_from_dict({"objective": "x", "material": "Al6061-T6", "fea_mesh_size": 4.0,
        "load_cases": [{"id": "LC1", "fixed": [{"axis": "x", "side": "min"}], "loads": [{"axis": "x", "side": "max", "force": [-100, 0, 0]}]}],
        "buckling_cases": ["LC1"], "modal_cases": [{"id": "M1", "fixed": [{"axis": "x", "side": "min"}], "n_modes": 2}],
        "thermal_cases": [{"id": "T1", "heat": [{"axis": "x", "side": "min", "power_w": 2}], "convection": [{"all": True, "h": 100, "ambient_c": 25}]}],
        "requirements": [{"id": "R1", "text": "f1", "metric": "first_mode_hz@M1", "comparator": ">=", "target": 100},
                         {"id": "R2", "text": "buckle", "metric": "buckling_factor@LC1", "comparator": ">=", "target": 1},
                         {"id": "R3", "text": "T", "metric": "max_temp_c@T1", "comparator": "<=", "target": 85}]})
    assert spec.modal_cases[0].n_modes == 2 and spec.buckling_cases == ["LC1"]
    from oresme.calc.materials import get_material
    st = DesignState(spec, get_material('Al6061-T6'), tmp_path)
    tb = Toolbox(st, ProjectHistory(tmp_path))
    tb.call("set_design", {"script": BEAM, "params": {}})
    assert "built" in tb.call("build", {})
    assert "error: unknown modal" in tb.call("modal", {"case": "M9"})
    for tool, case, key in (("modal", "M1", "first_mode_hz@M1"), ("buckle", "LC1", "buckling_factor@LC1"), ("thermal", "T1", "max_temp_c@T1")):
        out = tb.call(tool, {"case": case})
        assert key in out, out
    assert {m.metric for m in st.current_measurements()} >= {"first_mode_hz@M1", "buckling_factor@LC1", "max_temp_c@T1"}
