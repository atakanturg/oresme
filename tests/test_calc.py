import pint
import pytest

from oresme.calc.core import Q, cantilever_tip_deflection, divider_output, factor_of_safety, led_resistor, rect_second_moment, rc_cutoff
from oresme.calc.materials import get_material


def test_cantilever_matches_hand_calc():
    I = rect_second_moment(Q(10, "mm"), Q(5, "mm")).value
    d = cantilever_tip_deflection(Q(10, "N"), Q(100, "mm"), Q(70, "GPa"), I)
    assert d.value.to("mm").magnitude == pytest.approx(0.45714, rel=1e-4)
    assert d.assumptions


def test_unit_mixing_is_converted():
    d1 = cantilever_tip_deflection(Q(1, "kgf"), Q(0.1, "m"), Q(70000, "MPa"), Q(104.1667, "mm**4"))
    assert d1.value.magnitude > 0


def test_wrong_dimension_raises():
    with pytest.raises(pint.DimensionalityError):
        cantilever_tip_deflection(Q(10, "mm"), Q(100, "mm"), Q(70, "GPa"), Q(100, "mm**4"))
    with pytest.raises(TypeError):
        led_resistor(5, 2, 0.02)


def test_electrical():
    assert led_resistor(Q(5, "V"), Q(2, "V"), Q(20, "mA")).value.magnitude == pytest.approx(150)
    assert divider_output(Q(10, "V"), Q(1, "kohm"), Q(3, "kohm")).value.magnitude == pytest.approx(7.5)
    assert rc_cutoff(Q(1, "kohm"), Q(159.155, "nF")).value.magnitude == pytest.approx(1000, rel=1e-3)
    with pytest.raises(ValueError):
        led_resistor(Q(1.5, "V"), Q(2, "V"), Q(20, "mA"))


def test_fos_and_materials():
    assert factor_of_safety(Q(276, "MPa"), Q(69, "MPa")).value.magnitude == pytest.approx(4)
    assert get_material("PLA").density_g_cm3 == 1.24
    with pytest.raises(KeyError):
        get_material("unobtainium")
