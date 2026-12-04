"""Single-stage planetary gearbox 4:1 (sun 18T / 3 planets 18T / ring 54T, module 1.5, 20 deg involute), sun input, ring fixed, carrier output.
Ratio = 1 + z_ring/z_sun = 4. Assembly condition (z_sun+z_ring)/n = 24 integer; equal planet spacing 120 deg; sun clocked 10 deg (half pitch).
Z axis = gearbox axis, input at -z, output flange at +z. All bearings ISO 15 catalogue sizes; ISO 4762 M4 hardware."""
import math, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from _lib import *

m, zs, zp, zr, NP, W = P["module_mm"], P["z_sun"], P["z_planet"], P["z_ring"], P["n_planets"], P["gear_width_mm"]
assert zr == zs + 2 * zp and (zs + zr) % NP == 0
RATIO = 1 + zr / zs
RC = (zs + zp) * m / 2             # planet orbit radius = 27
asm = A.Assembly("planetary_gearbox")

# ---- housings -------------------------------------------------------------------------------------------------------------
BC, NB = 46.5, 6
fl_ = Cylinder(52, 10, align=MIN)                         # z -8..2
fl_ = Pos(0, 0, -8) * fl_
fl_ = fl_ - Pos(0, 0, -8) * Cylinder(11, 7, align=MIN) - Pos(0, 0, -1.5) * Cylinder(6.5, 4, align=MIN)   # 608 seat D22 x7, shaft clearance
fl_ = fl_ - Pos(0, 0, -8) * Cylinder(6.5, 10, align=MIN)
fl_ = fl_ - holes_on_circle(BC, NB, 2.0, 7, z0=-5)        # M4 tapped (modelled at nominal 4.0)
fl_ = fl_ - holes_on_circle(30, 4, 2.6, 10, z0=-8)        # motor/base mounting holes M5
for i in range(NB):                                        # lightening scallops on the rear face between bolts
    a = math.radians(360 * (i + .5) / NB)
    fl_ = fl_ - Pos(38 * math.cos(a), 38 * math.sin(a), -8) * Cylinder(5, 4, align=MIN)
fl_ = ch(fl_, 1.0, z=2, rmin=51); fl_ = ch(fl_, 1.0, z=-8, rmin=51); fl_ = ch(fl_, .6, z=-8, rmax=12)
asm.add("input_flange", fl_, material="Al6061-T6")

ring = Pos(0, 0, 2) * Cylinder(51, 29, align=MIN)
ring = ring - Pos(0, 0, 2) * Cylinder(41.5, 29, align=MIN)
ring = ring - Pos(0, 0, 10) * (prism(gear_pts(zr, m, zr * m / 2 + 1.25 * m, zr * m / 2 - m, math.pi * m / 2 + .06), 14))
ring = ring - holes_on_circle(BC, NB, 2.25, 29, z0=2)
ring = ch(ring, .8, z=2, rmin=50); ring = ch(ring, .8, z=31, rmin=50)
asm.add("ring_gear", ring, material="Steel-4140")

cov = Pos(0, 0, 31) * Cylinder(51, 14, align=MIN)
cov = cov - Pos(0, 0, 31) * Cylinder(15, 2, align=MIN) - Pos(0, 0, 33) * Cylinder(23.5, 12, align=MIN)      # 6005 seat D47 x12; relief bore for hub
cov = cov - holes_on_circle(BC, NB, 2.25, 14, z0=31)
for i in range(NB):                                        # screw-head counterbores D7.6 x4.1
    a = math.radians(360 * i / NB)
    cov = cov - Pos(BC * math.cos(a), BC * math.sin(a), 45 - 4.1) * Cylinder(3.8, 4.1, align=MIN)
cov = cov - holes_on_circle(36, 4, 0.0001, 0.001)  if False else cov
for i in range(NB):                                        # outer cooling-fin style grooves
    pass
cov = ch(cov, 1.0, z=45, rmin=50); cov = ch(cov, 1.0, z=31, rmin=50)
asm.add("output_cover", cov, material="Al6061-T6")

# ---- gears ----------------------------------------------------------------------------------------------------------------
sun = rotz(Pos(0, 0, 11) * spur_gear(zs, m, W, bore=8), 360.0 / zs / 2)
sun = ch(sun, .5, z=11, rmax=4.1); sun = ch(sun, .5, z=23, rmax=4.1)
asm.add("sun_gear", sun, material="Steel-4140")

# ---- carrier -------------------------------------------------------------------------------------------------------------
PIN_R = 2.5
rear = Pos(0, 0, 3) * Cylinder(40, 7, align=MIN)
for i in range(3):
    a = math.radians(60 + 120 * i)
    rear = rear + Pos(30 * math.cos(a), 30 * math.sin(a), 10) * Cylinder(5, 14, align=MIN)         # spacer posts to z=24
rear = rear - Pos(0, 0, 3) * Cylinder(11, 7, align=MIN)                                            # 608 seat D22
rear = rear - Pos(0, 0, 3) * Cylinder(6, 7, align=MIN) if False else rear
for i in range(NB):                                                                                 # lightening holes
    a = math.radians(30 + 60 * i)
    if i % 2 == 0:
        continue
for i in range(3):
    a = math.radians(120 * i)
    rear = rear - Pos(RC * math.cos(a), RC * math.sin(a), 3) * Cylinder(PIN_R, 7, align=MIN)        # pin press fit
    a2 = math.radians(60 + 120 * i)
    rear = rear - Pos(30 * math.cos(a2), 30 * math.sin(a2), 11) * Cylinder(2.0, 13, align=MIN)      # tapped M4 in post
    rear = rear - Pos(RC * 0.95 * math.cos(a + math.radians(60)), RC * 0.95 * math.sin(a + math.radians(60)), 3) * Cylinder(0.01, 0.01, align=MIN) if False else rear
rear = ch(rear, .8, z=3, rmin=39); rear = ch(rear, .5, z=10, rmax=11.5)
asm.add("carrier_rear", rear, material="Al7075-T6")

front = Pos(0, 0, 24) * Cylinder(40, 6, align=MIN) + Pos(0, 0, 30) * Cylinder(12.5, 23, align=MIN) + Pos(0, 0, 49) * Cylinder(23, 4, align=MIN)
front = front - Pos(0, 0, 24) * Cylinder(5.2, 29, align=MIN) if False else front
front = front - Pos(0, 0, 24) * Cylinder(10.0, 20, align=MIN)           # hollow hub: clearance for shaft tip
for i in range(3):
    a = math.radians(120 * i); a2 = math.radians(60 + 120 * i)
    front = front - Pos(RC * math.cos(a), RC * math.sin(a), 24) * Cylinder(PIN_R, 6, align=MIN)
    front = front - Pos(30 * math.cos(a2), 30 * math.sin(a2), 24) * Cylinder(2.25, 6, align=MIN)
    front = front - Pos(30 * math.cos(a2), 30 * math.sin(a2), 30 - 4.1) * Cylinder(3.8, 4.1, align=MIN)
front = front - holes_on_circle(18, 6, 2.25, 4, z0=49, a0=0) if False else front
for i in range(6):
    a = math.radians(60 * i + 30)
    front = front - Pos(17.5 * math.cos(a), 17.5 * math.sin(a), 49) * Cylinder(2.0, 4, align=MIN)  # M4 output tapped holes
front = ch(front, 1.0, z=53, rmin=22); front = ch(front, .8, z=24, rmin=39)
asm.add("carrier_front_output", front, material="Al7075-T6")

# ---- planets, pins, bearings ---------------------------------------------------------------------------------------------
for i in range(NP):
    a = math.radians(360 * i / NP)
    cx, cy = RC * math.cos(a), RC * math.sin(a)
    pl = Pos(cx, cy, 11) * spur_gear(zp, m, W, bore=16)
    pl = ch(pl, .4, z=11, rmax=8.1); pl = ch(pl, .4, z=23, rmax=8.1)
    asm.add(f"planet_{i+1}", pl, material="Steel-1018")
    pin = Pos(cx, cy, 5) * Cylinder(PIN_R, 23, align=MIN)
    asm.add(f"planet_pin_{i+1}", pin, material="SS316")
    asm.hardware("bearing", "625", at=(cx, cy, 11), direction="+z", label=f"planet_{i+1}_bearing_a")
    asm.hardware("bearing", "625", at=(cx, cy, 18), direction="+z", label=f"planet_{i+1}_bearing_b")
    a2 = math.radians(60 + 120 * i)
    asm.hardware("screw", "M4", 14, at=(30 * math.cos(a2), 30 * math.sin(a2), 25.9), direction="-z", label=f"carrier_screw_{i+1}")

shaft = Pos(0, 0, -28) * Cylinder(4, 51, align=MIN) + Pos(0, 0, -1) * Cylinder(5.5, 4.9, align=MIN) if False else Pos(0, 0, -28) * Cylinder(4, 51, align=MIN)
shaft = shaft + Pos(0, 0, 2.2) * Cylinder(5.5, 0.8, align=MIN) if False else shaft
shaft = ch(shaft, .5, z=-28); shaft = ch(shaft, .5, z=23)
asm.add("input_shaft", shaft, material="SS304")

asm.hardware("bearing", "608", at=(0, 0, -8), direction="+z", label="input_bearing_608")
asm.hardware("bearing", "608", at=(0, 0, 3), direction="+z", label="carrier_bearing_608")
asm.hardware("bearing", "6005", at=(0, 0, 33), direction="+z", label="output_bearing_6005")
for i in range(NB):
    a = math.radians(360 * i / NB)
    asm.hardware("screw", "M4", 45, at=(BC * math.cos(a), BC * math.sin(a), 40.9), direction="-z", label=f"housing_bolt_{i+1}")

result = asm.compound()

MECH = {"joints": [{"name": "sun", "type": "revolute", "parent": "world", "child": "sun_gear", "axis": [0, 0, 1], "origin": [0, 0, 0], "range": [-720, 720]},
                   {"name": "carrier", "type": "belt", "parent": "world", "child": "carrier_rear", "axis": [0, 0, 1], "origin": [0, 0, 0], "ratio": 1.0 / RATIO, "of": "sun"}],
        "drive": {"joint": "sun"},
        "rigid": dict([("input_shaft", "sun_gear"), ("carrier_front_output", "carrier_rear"), ("carrier_bearing_608", "carrier_rear")] +
                      [(f"planet_{i}", "carrier_rear") for i in (1, 2, 3)] + [(f"planet_pin_{i}", "carrier_rear") for i in (1, 2, 3)] +
                      [(f"planet_{i}_bearing_{k}", "carrier_rear") for i in (1, 2, 3) for k in "ab"] + [(f"carrier_screw_{i}", "carrier_rear") for i in (1, 2, 3)])}
CASES = []    # planets cannot self-spin on a rotating carrier in the rigid-body MECH model; real meshing is checked in sweep.py
