"""Calibration regression: tool outputs vs hand-derived closed forms and published datasheet numbers (see docs/CALIBRATION.md, lab/calibration/).
Only cases whose reference I am confident about. These guard against regressions in constants; they do not prove real-world behaviour."""
import math
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lab" / "calibration"))
import cal_actuators  # noqa: E402
import cal_formulas  # noqa: E402
import cal_materials  # noqa: E402
from oresme.calc import machine as M  # noqa: E402
from oresme.calc.core import Q  # noqa: E402
from oresme.calc.materials import get_material  # noqa: E402
from oresme.tools import actuators as A  # noqa: E402


def test_all_formula_rows_within_their_tolerance():
    bad = [r["item"] for r in cal_formulas.rows() if r["verdict"] != "OK" and "OUTSIDE its D/t" not in r["item"]]
    assert not bad, bad


def test_thin_wall_is_optimistic_outside_its_range():
    r = [x for x in cal_formulas.rows() if "OUTSIDE its D/t" in x["item"]][0]
    assert r["verdict"] == "OPTIMISTIC" and r["err_pct"] == pytest.approx(-10.0)


def test_exact_textbook_numbers():
    assert M.thread_stress_area(Q(10, "mm")).value.to("mm**2").magnitude == pytest.approx(58.0, rel=0.005)
    assert M.thread_stress_area(Q(16, "mm")).value.to("mm**2").magnitude == pytest.approx(157.0, rel=0.005)
    assert M.thin_wall_pressure(Q(1, "MPa"), Q(100, "mm"), Q(2, "mm")).value.to("MPa").magnitude == pytest.approx(25.0)
    assert M.lame_stress(Q(100, "MPa"), Q(0, "MPa"), Q(50, "mm"), Q(100, "mm"), Q(50, "mm")).value.to("MPa").magnitude == pytest.approx(500 / 3)
    assert M.gear_undercut_min_teeth().value == pytest.approx(17.097, abs=1e-3)
    ps = M.power_screw(Q(6400, "N"), Q(30, "mm"), Q(8, "mm"), 0.08, 0.08, Q(40, "mm"))   # Shigley Ex.8-1 inputs, hand arithmetic
    assert ps.value.to("N*m").magnitude == pytest.approx(26.18, abs=0.01)
    assert ps.extra["efficiency"] == pytest.approx(0.311, abs=0.001)
    assert M.bearing_life(Q(2000, "N"), Q(1000, "N"), 1000).value.to("hour").magnitude == pytest.approx(133.33, rel=1e-4)


def test_printed_material_values_inside_published_ranges():
    bad = [r["item"] for r in cal_materials.rows() if r["verdict"] == "OPTIMISTIC" and "Z-strength" not in r["item"]]
    assert not bad, bad


def test_printed_pla_not_stiffer_than_published_printed_data():
    assert get_material("PLA").E_mpa <= 3368 and get_material("PETG").E_mpa <= 1600 and get_material("ABS").yield_mpa <= 31


def test_actuator_db_matches_datasheets():
    bad = [r["item"] for r in cal_actuators.rows() if r["verdict"] == "OPTIMISTIC"]
    assert not bad, bad


def test_mg996r_speed_and_stepper_winding_rise():
    assert A.get_motor("MG996R")["no_load_rpm"] == pytest.approx(60 / 0.14 / 6, rel=0.02)
    m = A.get_motor("17HS4401")
    th = A.motor_thermal_check(m, m["holding_torque_nm"], 25.0)
    assert th["winding_c"] - 25 == pytest.approx(80.0, rel=0.05)     # vendor listings: 80 K rise at rated current, both phases on


def test_lm317_and_rc_spice(tmp_path):
    import cal_spice  # noqa: F401
    from oresme.tools.spice import run_exprs
    P = cal_spice.P
    parts = [P("U1", "Regulator_Linear:LM317_TO-220"), P("VIN", cal_spice.V_, "12"), P("R1", "Device:R", "240"), P("R2", "Device:R", "720"), P("RL", "Device:R", "50")]
    nets = {"VIN": ["U1.3", "VIN.1"], "OUT": ["U1.2", "R1.1", "RL.1"], "ADJ": ["U1.1", "R1.2", "R2.1"], "GND": ["VIN.2", "R2.2", "RL.2"]}
    _, v = run_exprs(cal_spice._net(parts, nets, [".op"]), ["v(out)"], tmp_path)
    assert v["v(out)"][0] == pytest.approx(1.25 * 4 + 50e-6 * 720, abs=0.05)     # TI datasheet formula


def test_thermal_closed_forms():
    import cal_thermal
    hc, hr = cal_thermal.churchill_chu_h()
    assert 3 < hc < 8 and 4 < hr < 8       # Incropera: free convection of gases 2-25 W/m2K
    from oresme.tools.parts import REGS
    assert REGS["L7805"]["theta"] == 50 and REGS["AMS1117-3.3"]["theta"] == 90
