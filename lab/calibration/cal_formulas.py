"""(2) Classical machine-design formulas vs closed-form/textbook values derived by hand arithmetic (Shigley/Roark forms)."""
from _common import row
import math
from oresme.calc import machine as M
from oresme.calc.core import Q

SH = "Shigley MED / Roark (hand-derived)"


def rows():
    r = []
    c = lambda x, u: Q(x, u)
    # beams: steel E=200 GPa, 20x10 mm, L=500 mm, W=1000 N ; I = 20*10^3/12 = 1666.667 mm4
    I = 20 * 10**3 / 12
    for kind, k in [("ss_point_center", 1 / 48), ("cant_point_end", 1 / 3), ("ss_udl", 5 / 384), ("fixed_point_center", 1 / 192)]:
        res = M.beam_case(kind, c(1000, "N"), c(500, "mm"), c(200000, "MPa"), c(I, "mm**4"), c(5, "mm"))
        r.append(row("beam", f"{kind} deflection", res.value.to("mm").magnitude, k * 1000 * 500**3 / (200000 * I), SH, "mm", 1e-6, "low"))
    res = M.beam_case("ss_point_center", c(1000, "N"), c(500, "mm"), c(200000, "MPa"), c(I, "mm**4"), c(5, "mm"))
    r.append(row("beam", "ss_point_center max stress M c/I", res.extra["sigma_max"].to("MPa").magnitude, (1000 * 500 / 4) * 5 / I, SH, "MPa", 1e-6, "low"))
    # Euler column pinned-pinned d=20 steel L=1 m
    Id = math.pi / 64 * 20**4
    r.append(row("column", "Euler Pcr", M.euler_critical_load(c(200000, "MPa"), c(Id, "mm**4"), c(1000, "mm")).value.to("N").magnitude, math.pi**2 * 200000 * Id / 1000**2, SH, "N", 1e-6, "high"))
    # pressure vessels
    r.append(row("vessel", "thin-wall hoop pD/2t (1 MPa, D100, t2)", M.thin_wall_pressure(c(1, "MPa"), c(100, "mm"), c(2, "mm")).value.to("MPa").magnitude, 25.0, SH, "MPa", 1e-6, "low"))
    lam = M.lame_stress(c(100, "MPa"), c(0, "MPa"), c(50, "mm"), c(100, "mm"), c(50, "mm")).value.to("MPa").magnitude
    r.append(row("vessel", "Lame inner hoop (a50,b100,pi100)", lam, 100 * (100**2 + 50**2) / (100**2 - 50**2), SH, "MPa", 1e-6, "low"))
    # thin-wall error vs Lame at D/t=5 (shows when thin-wall is optimistic): mean D=75, t=25
    tw = M.thin_wall_pressure(c(100, "MPa"), c(150, "mm"), c(50, "mm")).value.to("MPa").magnitude   # a=50..b=100 mean D = 150, t=50
    r.append(row("vessel", "thin-wall formula used OUTSIDE its D/t>20 range (D/t=3) vs Lame", tw, lam, "Lame exact; library warns D/t>20", "MPa", 0.05, "low", "library documents this limit; user must switch to Lame"))
    # threads: ISO 898-1 / Shigley Table 8-1 tensile stress areas
    for d, ref in [("M6", 20.1), ("M8", 36.6), ("M10", 58.0), ("M12", 84.3), ("M16", 157.0), ("M20", 245.0)]:
        r.append(row("thread", f"{d} tensile stress area", M.thread_stress_area(c(float(d[1:]), "mm")).value.to("mm**2").magnitude, ref, "ISO 898-1 / ISO 724 / Shigley Table 8-1 (coarse pitch)", "mm2", 0.005, "high"))
    # power screw (Shigley Example 8-1 geometry, re-derived by hand): dm=30, lead 8, F=6400, mu=mu_c=0.08, dc=40
    ps = M.power_screw(c(6400, "N"), c(30, "mm"), c(8, "mm"), 0.08, 0.08, c(40, "mm"))
    TR = 6400 * 15 * (8 + math.pi * .08 * 30) / (math.pi * 30 - .08 * 8) / 1000 + 6400 * .08 * 20 / 1000
    r.append(row("screw", "power screw raise torque (hand 26.18 N m)", ps.value.to("N*m").magnitude, TR, SH + ": Shigley Ex.8-1 inputs", "N m", 1e-4, "low"))
    r.append(row("screw", "power screw efficiency (hand 0.311)", ps.extra["efficiency"], 6400 * 8 / (2 * math.pi * TR * 1000), SH, "", 1e-4, "high"))
    # springs
    r.append(row("spring", "helical spring rate d4 G/(8 D3 N) (d2,D20,N10,G79.3)", M.spring_rate(c(79300, "MPa"), c(2, "mm"), c(20, "mm"), 10).value.to("N/mm").magnitude, 16 * 79300 / (8 * 8000 * 10), SH, "N/mm", 1e-6, "high"))
    r.append(row("spring", "Wahl factor C=10", M.wahl_factor(10).value, (4 * 10 - 1) / (4 * 10 - 4) + 0.615 / 10, "Shigley Eq.10-5", "", 1e-9, "low"))
    # bearings
    r.append(row("bearing", "ball L10 hours C/P=2 @1000 rpm", M.bearing_life(c(2000, "N"), c(1000, "N"), 1000).value.to("hour").magnitude, 8e6 / 60000, "ISO 281 basic rating life (hand)", "h", 1e-6, "high"))
    # fatigue (Shigley Ex.6-2 style): Sut 690 machined -> ka 0.798 ; d=32 -> kb 0.858 (Shigley states 0.858); Se'=345
    se = M.endurance_limit(c(690, "MPa"), c(32, "mm"), "machined", "bending")
    r.append(row("fatigue", "Se = ka kb Se' (Sut690, d32, machined)", se.value.to("MPa").magnitude, 4.51 * 690**-0.265 * 1.24 * 32**-0.107 * 345, "Shigley Eqs.6-8,6-19,6-20 (hand)", "MPa", 0.003, "high"))
    # gears
    g = M.gear_geometry(c(2, "mm"), 20, 40)
    r.append(row("gear", "contact ratio 20/40 m2 20deg (hand 1.635)", g.value, 1.6355, SH, "", 0.005, "high"))
    r.append(row("gear", "Nmin undercut 20deg = 2/sin^2", M.gear_undercut_min_teeth().value, 2 / math.sin(math.radians(20)) ** 2, "Shigley Eq.13-11", "", 1e-6, "high"))
    for z, y in [(17, .303), (20, .322), (30, .359), (50, .409)]:
        r.append(row("gear", f"Lewis Y z={z}", M.lewis_form_factor(z), y, "Shigley Table 14-2", "", 0.005, "high"))
    r.append(row("gear", "Lewis stress Wt/(b m Y)", M.lewis_bending_stress(c(500, "N"), c(20, "mm"), c(2, "mm"), 20).value.to("MPa").magnitude, 500 / (20 * 2 * .322), "Shigley Eq.14-3", "MPa", 0.005, "low"))
    cp = M.gear_elastic_coefficient(c(206800, "MPa"), .292, c(206800, "MPa"), .292).value
    r.append(row("gear", "Cp steel-steel sqrt(MPa)", cp, 191.0, "Shigley Table 14-8 (rounded value 191)", "sqrt(MPa)", 0.01, "low"))
    # stress concentration (Peterson plate with hole d/w=0.2): 3-3.14*.2+3.667*.04-1.527*.008
    r.append(row("Kt", "plate hole Kt d/w=0.2", M.kt_plate_hole(c(8, "mm"), c(40, "mm")).value, 3 - 3.14 * .2 + 3.667 * .04 - 1.527 * .008, "Peterson/Shigley A-15-1 fit", "", 1e-6, "low"))
    # flywheel, bolt torque
    r.append(row("flywheel", "E=1/2 I w^2 (0.5 kg m2, 3000 rpm)", M.flywheel_energy(c(0.5, "kg*m**2"), 3000).value.to("J").magnitude, 0.25 * (3000 * 2 * math.pi / 60) ** 2, "hand", "J", 1e-6, "high"))
    r.append(row("bolt", "preload T/(K d): 40 N m, M10, K=0.2", M.bolt_preload_from_torque(c(40, "N*m"), c(10, "mm")).value.to("N").magnitude, 40 / (0.2 * 0.010), "Shigley Eq.8-27 (hand)", "N", 1e-6, "high"))
    return r


if __name__ == "__main__":
    for x in rows():
        print(f"{x['verdict']:12s} {x['area']:9s} {x['item']:60s} tool={x['tool']:.5g} ref={x['ref']:.5g} err={x['err_pct']:+.3f}%")
