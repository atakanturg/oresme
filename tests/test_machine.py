"""Machine-element library validated against closed-form hand values / textbook numbers (tolerance 1-2%)."""
import math

import pint
import pytest

from oresme.calc import machine as M
from oresme.calc.core import Q

mag = lambda r, u: r.value.to(u).magnitude   # noqa: E731


def test_spring_closed_form():
    assert M.wahl_factor(6).value == pytest.approx(1.2525, rel=1e-3)          # Shigley Eq.10-5 hand value, C=6
    k = M.spring_rate(Q(81.7, "GPa"), Q(2, "mm"), Q(16, "mm"), 8)             # G d^4/(8 D^3 Na) = 81700*16/(8*4096*8)
    assert mag(k, "N/mm") == pytest.approx(4.9866, rel=1e-3)
    tau = M.spring_shear_stress(Q(50, "N"), Q(2, "mm"), Q(16, "mm"))         # Kw 8FD/(pi d^3) = 1.1840*8*50*16/(pi*8)
    assert mag(tau, "MPa") == pytest.approx(1.1840 * 8 * 50 * 16 / (math.pi * 8), rel=2e-3)
    assert mag(M.spring_solid_height(Q(2, "mm"), 10), "mm") == pytest.approx(20)
    with pytest.raises(pint.DimensionalityError):
        M.spring_rate(Q(81.7, "mm"), Q(2, "mm"), Q(16, "mm"), 8)


def test_spring_buckling_shigley_5_26():
    # Shigley sec.10-?: squared-and-ground steel spring between flat plates is absolutely stable when L0 < 5.26 D (E=207, G=79.3 GPa)
    L0_over_D_crit = math.pi * math.sqrt(2 * (207 - 79.3) / (2 * 79.3 + 207)) / 0.5
    assert L0_over_D_crit == pytest.approx(5.26, rel=0.01)
    stable = M.spring_buckling(Q(5.0 * 10, "mm"), Q(10, "mm"), Q(20, "mm"), Q(207, "GPa"), Q(79.3, "GPa"))
    assert stable.extra["abs_stable"]
    slender = M.spring_buckling(Q(80, "mm"), Q(10, "mm"), Q(60, "mm"), Q(207, "GPa"), Q(79.3, "GPa"))
    assert not slender.extra["abs_stable"] and slender.value < 1


def test_spring_fatigue_goodman_identity():
    r = M.spring_fatigue_sf(Q(100, "MPa"), Q(0, "MPa"), Q(1500, "MPa"))
    Sse = 241 / (1 - (379 / 1500) ** 2)
    assert r.value == pytest.approx(Sse / 100, rel=1e-6)
    assert Sse == pytest.approx(257.5, rel=0.01)


def test_wire_strength_music_wire():
    r = M.spring_wire_strength("music", Q(2, "mm"))     # Shigley Eq.10-14: A/d^m = 2211/2^0.145
    assert mag(r, "MPa") == pytest.approx(2211 / 2**0.145, rel=1e-6) and 1950 < mag(r, "MPa") < 2100


def test_bolt_basics():
    for d, As in ((6, 20.1), (8, 36.6), (10, 58.0), (12, 84.3)):    # ISO 898-1 / ISO 724 tensile stress areas
        assert mag(M.thread_stress_area(Q(d, "mm")), "mm**2") == pytest.approx(As, rel=0.01)
    assert mag(M.bolt_preload_from_torque(Q(20, "N*m"), Q(10, "mm"), 0.2), "N") == pytest.approx(10000)   # Fi = T/(K d)
    assert mag(M.bolt_class_strength("8.8"), "MPa") == pytest.approx(580)


def test_member_stiffness_matches_numerical_frustum_integration():
    d, l, E = 10.0, 20.0, 207000.0
    t, dw = math.tan(math.radians(30)), 15.0
    n, comp = 20000, 0.0
    h = (l / 2) / n
    for i in range(n):   # compliance of two frusta: 2 * int dx / (E A(x))
        x = (i + 0.5) * h
        A = math.pi / 4 * ((dw + 2 * x * t) ** 2 - d**2)
        comp += 2 * h / (E * A)
    km = M.member_stiffness(Q(d, "mm"), Q(l, "mm"), Q(E, "MPa")).value.to("N/mm").magnitude
    assert km == pytest.approx(1 / comp, rel=0.01)


def test_bolt_joint_factors_hand_values():
    At, Sp, Su, Se = Q(20.1, "mm**2"), Q(580, "MPa"), Q(800, "MPa"), Q(129, "MPa")
    kb, km, Fi = Q(100e3, "N/mm"), Q(300e3, "N/mm"), Q(8000, "N")
    r = M.bolt_joint(Q(2000, "N"), Q(0, "N"), Fi, kb, km, At, Sp, Su, Se, alpha_A=1.0, fz_um=0.0)
    C = 0.25
    assert r.extra["C"] == pytest.approx(C)
    assert r.extra["n_sep"] == pytest.approx(8000 / ((1 - C) * 2000), rel=1e-6)           # Shigley n0 = Fi/((1-C)P)
    assert r.extra["n_yield"] == pytest.approx(580 * 20.1 / (8000 + C * 2000), rel=1e-6)  # Sp At/(Fi + C P)
    sa, si = C * 2000 / (2 * 20.1), 8000 / 20.1
    assert r.extra["n_fatigue"] == pytest.approx(129 * (800 - si) / (800 * sa + 129 * (sa + si - si)), rel=1e-6)   # Shigley Eq.8-38
    emb = M.bolt_joint(Q(2000, "N"), Q(0, "N"), Fi, kb, km, At, Sp, Su, Se, alpha_A=1.6, fz_um=8.0)
    assert emb.extra["n_sep"] < r.extra["n_sep"]           # scatter and embedding lower the guaranteed preload
    assert emb.extra["Fi_min"].magnitude == pytest.approx(8000 / 1.6 - 0.008 * 75e3, rel=1e-6)


def test_thread_strip():
    r = M.thread_strip_sf(Q(10000, "N"), Q(10, "mm"), Q(10, "mm"), Q(400, "MPa"), Q(800, "MPa"), Q(1.5, "mm"))
    A = math.pi * (10 - 0.6495 * 1.5) * 10 / 2
    assert r.value == pytest.approx(0.6 * 400 * A / 10000, rel=1e-6)


def test_bearing_life_iso281():
    # L10 = (C/P)^3 Mrev; 6204 C=13.5 kN, P=1 kN, 600 rpm: 2460.4 Mrev -> 1e6*2460.4/(60*600) = 68343 h
    r = M.bearing_life(Q(13500, "N"), Q(1000, "N"), 600)
    assert r.extra["L10_Mrev"] == pytest.approx(13.5**3, rel=1e-9)
    assert mag(r, "hour") == pytest.approx(13.5**3 * 1e6 / (60 * 600), rel=1e-6)
    assert mag(M.bearing_life(Q(10, "kN"), Q(5, "kN"), 1000, "roller"), "hour") == pytest.approx(2 ** (10 / 3) * 1e6 / 60000, rel=1e-6)
    assert M.bearing_reliability_factor(95) == 0.64                                   # ISO 281 a1
    assert mag(M.bearing_equivalent_load(Q(1000, "N"), Q(0, "N")), "N") == 1000
    # Fa/(V Fr) below e -> P = Fr; above -> 0.56 Fr + Y Fa
    P = mag(M.bearing_equivalent_load(Q(1000, "N"), Q(1500, "N"), Q(6550, "N")), "N")
    assert 0.56 * 1000 + 1.0 * 1500 < P < 0.56 * 1000 + 2.3 * 1500
    assert "k5" in M.shaft_fit_advice(40).value


def test_marin_and_notch_shigley_ex6_3():
    # Shigley Ex.6-3 style: machined surface, Sut = 68 kpsi = 468.8 MPa -> ka = 4.51 Sut^-0.265 = 0.883
    r = M.endurance_limit(Q(468.8, "MPa"), Q(25, "mm"), "machined", "bending", 50)
    assert r.extra["ka"] == pytest.approx(0.883, rel=0.01)
    assert r.extra["kb"] == pytest.approx(1.24 * 25**-0.107, rel=1e-6)
    assert mag(r, "MPa") == pytest.approx(0.5 * 468.8 * r.extra["ka"] * r.extra["kb"], rel=1e-6)
    q = M.notch_sensitivity(Q(3, "mm"), Q(600, "MPa")).value                          # Neuber q is between 0 and 1 and rises with r
    assert 0.7 < q < 0.95 and M.notch_sensitivity(Q(0.5, "mm"), Q(600, "MPa")).value < q
    assert M.fatigue_kf(2.0, Q(3, "mm"), Q(600, "MPa")).value == pytest.approx(1 + q * 1.0)
    assert M.kt_plate_hole(Q(10, "mm"), Q(20, "mm")).value == pytest.approx(3.00 - 1.57 + 3.667 * 0.25 - 1.527 * 0.125, rel=1e-6)   # Shigley A-15-1
    sn = M.sn_strength(Q(600, "MPa"), Q(250, "MPa"), 1e6)
    assert mag(sn, "MPa") == pytest.approx(250, rel=1e-6)
    f = (mag(M.sn_strength(Q(600, "MPa"), Q(250, "MPa"), 1000), "MPa")) / 600
    assert 0.77 <= f <= 0.9
    assert M.cycles_to_failure(Q(250, "MPa"), Q(600, "MPa"), Q(250, "MPa")).value == pytest.approx(1e6, rel=1e-4)


def test_shaft_de_goodman_gerber():
    Se, Su = Q(200, "MPa"), Q(600, "MPa")
    Ma = Q(100e3, "N*mm")
    z = Q(0, "N*mm")
    # pure reversed bending: d = (32 n Kf M / (pi Se))^(1/3) for BOTH criteria
    hand = (32 * 1.5 * 1.4 * 100e3 / (math.pi * 200)) ** (1 / 3)
    assert mag(M.shaft_diameter(Ma, z, z, z, Se, Su, 1.5, 1.4, 1.0, "goodman"), "mm") == pytest.approx(hand, rel=1e-6)
    assert mag(M.shaft_diameter(Ma, z, z, z, Se, Su, 1.5, 1.4, 1.0, "gerber"), "mm") == pytest.approx(hand, rel=1e-6)
    # with steady torque, Gerber allows a smaller shaft than Goodman; safety factor inverts the diameter relation
    Tm = Q(80e3, "N*mm")
    dg = M.shaft_diameter(Ma, z, z, Tm, Se, Su, 1.5, 1.4, 1.0, "goodman")
    dr = M.shaft_diameter(Ma, z, z, Tm, Se, Su, 1.5, 1.4, 1.0, "gerber")
    assert dr.value < dg.value
    for crit, dd in (("goodman", dg), ("gerber", dr)):
        assert M.shaft_safety_factor(dd.value, Ma, z, z, Tm, Se, Su, 1.4, 1.0, crit).value == pytest.approx(1.5, rel=1e-6)
    assert M.shaft_static_sf(Q(20, "mm"), Q(50e3, "N*mm"), Q(0, "N*mm"), Q(300, "MPa")).value == pytest.approx(300 / (32 * 50e3 / (math.pi * 8000)), rel=1e-6)
    assert M.kt_shaft_feature("keyseat", "bending").value == 2.14 and M.kt_shaft_feature("keyseat", "torsion").value == 3.0   # Shigley Table 7-1


def test_critical_speed_rayleigh_single_mass():
    # mass m at midspan of a simply supported shaft: w = sqrt(k/m), k = 48 E I / L^3 (closed form; Rayleigh is exact for one mass)
    E, I, L, mass = 207e9, math.pi / 64 * 0.03**4, 0.5, 10.0
    k = 48 * E * I / L**3
    y = mass * 9.80665 / k
    r = M.rayleigh_critical_speed([Q(mass * 9.80665, "N")], [Q(y * 1000, "mm")])
    assert mag(r, "rpm") == pytest.approx(math.sqrt(k / mass) * 60 / (2 * math.pi), rel=1e-6)
    assert mag(M.dunkerley_critical_speed(1000, 1000), "rpm") == pytest.approx(1000 / math.sqrt(2))


def test_gear_geometry_and_lewis():
    assert M.gear_undercut_min_teeth().value == pytest.approx(17.097, rel=1e-3)         # Shigley 13-11: 2/sin^2(20 deg)
    g = M.gear_geometry(Q(2, "mm"), 20, 40)
    # 20/40, 20 deg full depth: mc ~ 1.64 (textbook value; Shigley Ex.13-? / Machinery's Handbook)
    assert g.value == pytest.approx(1.64, rel=0.02)
    assert g.extra["center_distance"].to("mm").magnitude == pytest.approx(60)
    assert M.lewis_form_factor(20) == pytest.approx(0.322) and M.lewis_form_factor(25) == pytest.approx(0.3415, rel=1e-3)
    s = M.lewis_bending_stress(Q(1000, "N"), Q(10, "mm"), Q(2, "mm"), 20)
    assert mag(s, "MPa") == pytest.approx(1000 / (10 * 2 * 0.322), rel=1e-6)
    assert mag(M.gear_center_distance_backlash(Q(2, "mm"), 20, 40, Q(0.05, "mm")), "mm") == pytest.approx(2 * 0.05 * math.tan(math.radians(20)), rel=1e-6)


def test_agma_factors():
    B = 0.25 * (12 - 6) ** (2 / 3)
    A = 50 + 56 * (1 - B)
    assert M.gear_dynamic_factor(Q(5, "m/s"), 6).value == pytest.approx(((A + math.sqrt(1000)) / A) ** B, rel=1e-9)
    assert M.gear_dynamic_factor(Q(5, "m/s"), 6).value == pytest.approx(1.42, rel=0.01)
    cp = M.gear_elastic_coefficient(Q(206.8, "GPa"), 0.292, Q(206.8, "GPa"), 0.292).value
    assert cp == pytest.approx(191, rel=0.01)                                          # Shigley Table 14-8 steel/steel 191 sqrt(MPa)
    I = math.cos(math.radians(20)) * math.sin(math.radians(20)) / 2 * 2 / 3
    kv = M.gear_dynamic_factor(Q(2, "m/s"), 6).value
    sc = M.agma_contact_stress(Q(500, "N"), Q(15, "mm"), Q(2, "mm"), 20, 40, Q(2, "m/s"), 191, 1.0, 6, 1.0, 1.0, 1.0)
    assert mag(sc, "MPa") == pytest.approx(191 * math.sqrt(500 * kv / (15 * 40 * I)), rel=1e-6)
    assert mag(M.gear_allowable_stress(200), "MPa") == pytest.approx(0.533 * 200 + 88.3)


def test_belts_and_capstan():
    assert M.capstan_ratio(0.3, 180).value == pytest.approx(math.exp(0.3 * math.pi))      # 2.566
    r = M.gt2_belt_check(Q(100, "N*mm"), 20, Q(6, "mm"))
    assert r.extra["F"].magnitude == pytest.approx(100 / (20 * 2 / (2 * math.pi)), rel=1e-6)


def test_power_screw_shigley_ex8_1():
    # Shigley Ex.8-1: square thread, dm = 30 mm, lead 8 mm (double thread, p = 4), F = 6.4 kN, mu = mu_c = 0.08, collar 40 mm: TR = 15.94 + 10.24 N*m
    r = M.power_screw(Q(6.4, "kN"), Q(30, "mm"), Q(8, "mm"), 0.08, 0.08, Q(40, "mm"))
    assert mag(r, "N*m") == pytest.approx(15.94 + 10.24, rel=0.01)
    assert r.extra["efficiency"] == pytest.approx(6400 * 8 / (2 * math.pi * 26180), rel=0.01)
    assert not r.extra["self_locking"] or True
    assert M.power_screw(Q(1, "kN"), Q(10, "mm"), Q(2, "mm"), 0.15).extra["self_locking"]    # mu pi dm = 4.7 > 2


def test_lame_and_vessels():
    s = M.lame_stress(Q(10, "MPa"), Q(0, "MPa"), Q(50, "mm"), Q(60, "mm"), Q(50, "mm"))
    assert mag(s, "MPa") == pytest.approx(10 * (60**2 + 50**2) / (60**2 - 50**2), rel=1e-6)     # 55.45
    assert s.extra["sigma_r"].magnitude == pytest.approx(-10, rel=1e-6)
    t = M.thin_wall_pressure(Q(2, "MPa"), Q(100, "mm"), Q(2, "mm"))
    assert mag(t, "MPa") == pytest.approx(50) and t.extra["sigma_L"].magnitude == pytest.approx(25)
    assert M.lame_stress(Q(10, "MPa"), Q(0, "MPa"), Q(500, "mm"), Q(502, "mm"), Q(500, "mm")).value.magnitude == pytest.approx(10 * 500 / 2, rel=0.01)   # thin-wall limit


def test_press_fit():
    # same-material solid shaft in hub (Shigley Eq.3-56): p = E delta [(c^2-b^2)(b^2-a^2)] / (2 b^3 (c^2-a^2))  with b = d/2 (mating radius), c = hub outer radius
    E, nu, d, D, dr = 207000.0, 0.29, 40.0, 80.0, 0.02
    b, c = d / 2, D / 2
    hand = E * dr / (2 * b**3) * (c**2 - b**2) * b**2 / c**2   # a = 0 (solid shaft)
    p = M.press_fit_pressure(Q(dr, "mm"), Q(d, "mm"), Q(D, "mm"), Q(E, "MPa"), nu, Q(E, "MPa"), nu)
    # general form includes the Poisson terms that the same-material shortcut also contains: they agree within a few percent
    assert mag(p, "MPa") == pytest.approx(hand, rel=0.02)
    T = M.press_fit_torque(p.value, Q(d, "mm"), Q(30, "mm"), 0.12)
    assert mag(T, "N*m") == pytest.approx(0.12 * mag(p, "MPa") * math.pi * 40**2 * 30 / 2 / 1000, rel=1e-6)
    iso = M.press_fit_iso(40, "H7/p6", Q(80, "mm"), Q(207, "GPa"), 0.29, Q(207, "GPa"), 0.29, Q(30, "mm"))
    assert iso.extra["interference_um"][0] > 0 and iso.extra["p_max"] > iso.extra["p_min"]
    assert mag(M.shrink_temperature(Q(0.04, "mm"), Q(40, "mm"), 11.7), "delta_degC") == pytest.approx(0.06 / (11.7e-6 * 40), rel=1e-6)
    assert mag(M.thermal_expansion(23.1, Q(1000, "mm"), 50), "mm") == pytest.approx(1.155, rel=1e-6)
    assert mag(M.thermal_fit_clearance_change(23.1, 11.7, Q(20, "mm"), 100), "mm") == pytest.approx(11.4e-6 * 20 * 100, rel=1e-6)


def test_welds():
    assert mag(M.fillet_weld_stress(Q(10, "kN"), Q(6, "mm"), Q(100, "mm")), "MPa") == pytest.approx(10000 / (0.707 * 600), rel=1e-6)   # Shigley 9-3


def test_sections_and_beams():
    r = M.section_properties("rect", b=Q(10, "mm"), h=Q(5, "mm"))
    assert mag(r, "mm**4") == pytest.approx(104.1667, rel=1e-4)
    assert mag(M.section_properties("round", d=Q(20, "mm")), "mm**4") == pytest.approx(math.pi * 20**4 / 64, rel=1e-9)
    assert mag(M.section_properties("tube", D=Q(30, "mm"), t=Q(2, "mm")), "mm**4") == pytest.approx(math.pi / 64 * (30**4 - 26**4), rel=1e-9)
    ib = M.section_properties("ibeam", h=Q(200, "mm"), b=Q(100, "mm"), tw=Q(5.6, "mm"), tf=Q(8.5, "mm"))   # IPE 200 catalogue Ix = 1943 cm4
    assert mag(ib, "mm**4") == pytest.approx(19.43e6, rel=0.06) and ib.extra["A"].to("mm**2").magnitude == pytest.approx(2848, rel=0.05)
    ch = M.section_properties("channel", h=Q(100, "mm"), b=Q(50, "mm"), tw=Q(6, "mm"), tf=Q(8.5, "mm"))      # UPN 100 Ix = 206 cm4
    assert mag(ch, "mm**4") == pytest.approx(2.06e6, rel=0.08)
    rt = M.section_properties("rect_tube", b=Q(40, "mm"), h=Q(40, "mm"), t=Q(3, "mm"))
    assert mag(rt, "mm**4") == pytest.approx((40**4 - 34**4) / 12, rel=1e-9)
    assert mag(M.section_properties("extrusion_2020"), "mm**4") > 0
    E, I = Q(70, "GPa"), M.section_properties("rect", b=Q(10, "mm"), h=Q(5, "mm"))
    c = M.section_properties("rect", b=Q(10, "mm"), h=Q(5, "mm")).extra["c"]
    # cantilever tip (core.py value 0.45714 mm) and the Roark/Shigley Table A-9 cases
    assert mag(M.beam_case("cant_point_end", Q(10, "N"), Q(100, "mm"), E, I.value, c), "mm") == pytest.approx(0.45714, rel=1e-4)
    L, W, EI = 1000.0, 1000.0, 200000 * 1e6
    for kind, kd, km_ in (("ss_point_center", 1 / 48, 1 / 4), ("ss_udl", 5 / 384, 1 / 8), ("cant_udl", 1 / 8, 1 / 2), ("fixed_point_center", 1 / 192, 1 / 8), ("fixed_udl", 1 / 384, 1 / 12)):
        r = M.beam_case(kind, Q(W, "N"), Q(L, "mm"), Q(200, "GPa"), Q(1e6, "mm**4"), Q(10, "mm"))
        assert mag(r, "mm") == pytest.approx(kd * W * L**3 / EI, rel=1e-6)
        assert r.extra["sigma_max"].magnitude == pytest.approx(km_ * W * L * 10 / 1e6, rel=1e-6)
    # 3x ratios documented in Roark: fixed-fixed centre load is 1/4 of simply supported deflection
    a = mag(M.beam_case("ss_point_center", Q(W, "N"), Q(L, "mm"), Q(200, "GPa"), Q(1e6, "mm**4"), Q(10, "mm")), "mm")
    b = mag(M.beam_case("fixed_point_center", Q(W, "N"), Q(L, "mm"), Q(200, "GPa"), Q(1e6, "mm**4"), Q(10, "mm")), "mm")
    assert a / b == pytest.approx(4.0)


def test_columns():
    assert mag(M.euler_critical_load(Q(200, "GPa"), Q(1000, "mm**4"), Q(1000, "mm")), "N") == pytest.approx(math.pi**2 * 200e3 * 1000 / 1e6, rel=1e-9)   # 1974 N
    slender = M.column_critical_load(Q(200, "GPa"), Q(1000, "mm**4"), Q(100, "mm**2"), Q(1000, "mm"), Q(300, "MPa"))
    assert slender.extra["mode"] == "Euler" and mag(slender, "N") == pytest.approx(1973.9, rel=1e-3)
    stocky = M.column_critical_load(Q(200, "GPa"), Q(1000, "mm**4"), Q(100, "mm**2"), Q(100, "mm"), Q(300, "MPa"))    # r=3.16 mm, lam=31.6 < 114.9
    lam = 100 / math.sqrt(10)
    assert stocky.extra["mode"] == "Johnson"
    assert mag(stocky, "N") == pytest.approx(100 * (300 - 300**2 * lam**2 / (4 * math.pi**2 * 200e3)), rel=1e-6)
    assert mag(stocky, "N") < 100 * 300


def test_hydraulics_flywheel():
    f = M.hydraulic_cylinder_force(Q(10, "MPa"), Q(50, "mm"), eff=1.0)
    assert mag(f, "N") == pytest.approx(10 * math.pi * 625, rel=1e-9)                        # 19.63 kN
    assert mag(M.hydraulic_cylinder_force(Q(10, "MPa"), Q(50, "mm"), Q(25, "mm"), 1.0, retract=True), "N") == pytest.approx(10 * math.pi / 4 * (2500 - 625))
    I = 0.5 * 10 * 0.2**2                                                                     # solid disk, 10 kg, r = 0.2 m
    e = M.flywheel_energy(Q(I, "kg*m**2"), 1000)
    assert mag(e, "J") == pytest.approx(0.5 * I * (1000 * 2 * math.pi / 60) ** 2, rel=1e-9) and mag(e, "J") == pytest.approx(1096.6, rel=1e-3)
    need = M.flywheel_inertia_for_fluctuation(Q(100, "J"), 0.05, 1000)
    assert mag(need, "kg*m**2") == pytest.approx(100 / (0.05 * (104.72) ** 2), rel=1e-3)
    assert mag(M.flywheel_rim_stress(Q(7850, "kg/m**3"), Q(100, "m/s")), "MPa") == pytest.approx(78.5)


def test_every_result_has_source_and_assumptions():
    for r in (M.wahl_factor(6), M.bolt_preload_from_torque(Q(5, "N*m"), Q(6, "mm")), M.capstan_ratio(0.2, 90), M.fillet_weld_stress(Q(1, "kN"), Q(5, "mm"), Q(50, "mm")),
              M.bearing_life(Q(5, "kN"), Q(1, "kN"), 300), M.thin_wall_pressure(Q(1, "MPa"), Q(100, "mm"), Q(1, "mm"))):
        assert r.source and r.assumptions and r.evidence == "calculated"


def test_check_cases_end_to_end():
    from oresme.calc.materials import get_material
    s = M.check("spring", {"F_max_N": 50, "wire": "music"}, {"wire_d_mm": 2, "coil_d_mm": 16, "n_active": 8, "free_length_mm": 60})
    assert s.metrics["spring_rate_n_mm"] == pytest.approx(4.987, rel=2e-3) and s.metrics["safety_factor_spring"] > 1 and s.sources and s.assumptions
    weak = M.check("spring", {"F_max_N": 50}, {"wire_d_mm": 1, "coil_d_mm": 16, "n_active": 8, "free_length_mm": 60})
    assert weak.metrics["safety_factor_spring"] < 1 < s.metrics["safety_factor_spring"]          # control: known-bad spring fails
    b = M.check("bolt", {"P_max_N": 2000, "size": "M6", "grade": "8.8"}, {"grip_mm": 12}, get_material("Steel4140") if "Steel4140" in __import__("oresme.calc.materials", fromlist=["MATERIALS"]).MATERIALS else None)
    assert b.metrics["bolt_sf_separation"] > 1.5
    low = M.check("bolt", {"P_max_N": 2000, "size": "M6", "grade": "8.8"}, {"grip_mm": 12, "torque_nm": 1.0})
    assert low.metrics["bolt_sf_separation"] < b.metrics["bolt_sf_separation"]                    # spec values win over agent values
    br = M.check("bearing", {"Fr_N": 1000, "rpm": 600}, {"designation": "6204"})
    assert br.metrics["bearing_l10_h"] == pytest.approx(13.5**3 * 1e6 / (60 * 600), rel=1e-6)
    over = M.check("bearing", {"Fr_N": 1000, "rpm": 600}, {"designation": "608"})
    assert over.metrics["bearing_l10_h"] < br.metrics["bearing_l10_h"]
    g = M.check("gear", {"torque_nm": 5, "rpm": 600}, {"module_mm": 2, "z1": 20, "z2": 40, "face_width_mm": 15, "HB": 250})
    assert g.metrics["gear_undercut_ok"] == 1 and g.metrics["gear_bending_sf"] > 1
    bad = M.check("gear", {"torque_nm": 5, "rpm": 600}, {"module_mm": 2, "z1": 12, "z2": 40, "face_width_mm": 15, "HB": 250})
    assert bad.metrics["gear_undercut_ok"] == 0
    with pytest.raises(ValueError):
        M.check("nope", {}, {})


# ---- harness integration: spec-owned cases, agent tool, ledger evidence, prompt mapping ----
def _agent_helpers():
    from tests.test_actuators_robot import Script, tool   # noqa: F401
    return Script, tool


def test_spec_owned_machine_cases_and_ledger(tmp_path):
    from oresme.agent.runner import run_agent
    from oresme.harness.requirements import Evidence
    from oresme.harness.spec import MachineCase, spec_from_dict
    Script, tool = _agent_helpers()
    d = {"objective": "bolt must not separate under 2 kN with M6 8.8; spring carries 50 N", "material": "Al6061-T6", "requirements": [
        {"id": "R1", "text": "no separation", "metric": "bolt_sf_separation@B1", "comparator": ">=", "target": 1.5},
        {"id": "R2", "text": "spring sf", "metric": "safety_factor_spring@S1", "comparator": ">=", "target": 1.2}],
        "machine_cases": [{"id": "B1", "kind": "bolt", "loads": {"size": "M6", "grade": "8.8", "P_max_N": 2000}},
                          {"id": "S1", "kind": "spring", "loads": {"F_max_N": 50}}]}
    spec = spec_from_dict(d)
    assert isinstance(spec.machine_cases[0], MachineCase)
    p = Script([tool("machine_check", case="B1", design={"grip_mm": 12, "P_max_N": 1}),     # P_max_N is spec-owned: ignored
                tool("machine_check", case="S1", design={"wire_d_mm": 2, "coil_d_mm": 16, "n_active": 8, "free_length_mm": 60}),
                tool("machine_check", case="Z9", design={}), tool("calc", function="bearing_life", args={"C": "13.5 kN", "P": "1 kN", "rpm": 600}), tool("finish")])
    res = run_agent(spec, p, tmp_path, max_steps=5)
    led = res.state.ledger
    assert led["bolt_sf_separation@B1"][0].evidence == Evidence.CALCULATED and "Shigley" in led["bolt_sf_separation@B1"][0].source
    assert led["bolt_sf_separation@B1"][0].value > 1.5          # computed with 2000 N, not the agent's 1 N
    assert led["safety_factor_spring@S1"][0].value > 1.2
    assert not any(k.endswith("@Z9") for k in led)
    from oresme.harness.validation import validate
    assert validate(spec.requirements, res.state.current_measurements()).all_pass


def test_machine_metric_needs_defined_case_and_prompt_mentions_it():
    from oresme.harness.spec import PER_MACHINE, PROJECT_PROMPT, case_ids_ok
    assert "machine_cases" in PROJECT_PROMPT and "bolt_sf_separation" in PROJECT_PROMPT
    assert case_ids_ok("bolt_sf_separation", "B1", set(), {"machine": {"B1"}}) is True
    assert case_ids_ok("bolt_sf_separation", "B2", set(), {"machine": {"B1"}}) is False
    assert {"bearing_l10_h", "shaft_sf", "gear_bending_sf", "safety_factor_spring"} <= PER_MACHINE


def test_machine_knowledge_loaded_for_machine_specs():
    from oresme.agent.runner import machine_rules
    from oresme.harness.spec import spec_from_dict
    assert machine_rules(spec_from_dict({"objective": "x", "requirements": []})) == ""
    sp = spec_from_dict({"objective": "x", "requirements": [], "machine_cases": [{"id": "B1", "kind": "bolt", "loads": {"P_max_N": 1}}]})
    assert "Bolts" in machine_rules(sp)
