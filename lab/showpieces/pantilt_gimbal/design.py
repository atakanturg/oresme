"""Brushless pan-tilt camera gimbal: pan outrunner (stator/windings/bell/magnets/shaft + 2x608) under a U yaw bracket; tilt outrunner on the right wall,
bearing-supported pivot pin on the left wall; machined cradle; camera with lens, heatsink, IMU. M3 hardware (ISO 4762), 624/608 bearings (ISO 15).
Axes: pan = z at origin, tilt = x at height ZT, camera looks +y."""
import math, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from _lib import *

PM, TM, CM = P["pan_motor"], P["tilt_motor"], P["camera"]
asm = A.Assembly("pantilt_gimbal")
HW = "Steel-4140"
BASE_T = 5.0

# ---- pan motor on base plate ------------------------------------------------------------------------------------------------
pp, pi = outrunner(PM["Rb"], PM["hs"], PM["shaft_d"], PM["bearing"], tf=3.0, cap=3.0, shaft_out=0.0)
Z0 = BASE_T
def at_z(s, z): return Pos(0, 0, z) * s
for k, mat in (("flange", "Al6061-T6"), ("stator", "Steel-S235"), ("windings", "Copper-C110"), ("bell", "Al7075-T6"), ("magnets", "Steel-4140"), ("shaft", "SS304")):
    asm.add("pan_" + k, at_z(pp[k], Z0), material=mat)
for j, bz in enumerate(pi["bearing_z"]):
    asm.hardware("bearing", PM["bearing"], at=(0, 0, Z0 + bz), direction="+z", label=f"pan_bearing_{j+1}")
for i in range(4):
    a = math.radians(360 * i / 4 + 45)
    asm.hardware("screw", "M3", 8, at=(pi["mount_r"] * math.cos(a), pi["mount_r"] * math.sin(a), 0), direction="+z", label=f"pan_mount_screw_{i+1}")

# ---- base plate ---------------------------------------------------------------------------------------------------------------
BX, BY = 66.0, 44.0
base = Pos(0, 0, 0) * Box(2 * BX, 2 * BY, BASE_T, align=MIN)
base = try_fillet(base, lambda s: s.edges().filter_by(Axis.Z), 8.0)
base = base - Cylinder(PM["shaft_d"] / 2 + 3, BASE_T, align=MIN)          # (hidden shaft clearance)
base = base - Cylinder(pi["flange_r"] - 1, BASE_T, align=MIN) if False else base
for i in range(4):
    a = math.radians(360 * i / 4 + 45)
    base = base - Pos(pi["mount_r"] * math.cos(a), pi["mount_r"] * math.sin(a), 0) * Cylinder(1.7, BASE_T, align=MIN)
for sx in (-1, 1):
    for sy in (-1, 1):
        base = base - Pos(sx * (BX - 8), sy * (BY - 8), 0) * Cylinder(1.7, BASE_T, align=MIN)         # M3 clearance feet holes
        base = base - Pos(sx * (BX - 8), sy * (BY - 8), BASE_T - 3.1) * Cylinder(3.0, 3.1, align=MIN)      # counterbore
base = base - Pos(0, -BY + 10, 0) * Box(30, 6, BASE_T, align=MIN)           # cable slot
base = ch(base, .6, z=BASE_T, rmin=0, rmax=3.0) if False else base
asm.add("base_plate", base, material="Al6061-T6")
asm.add("base_pan_collar", Pos(0, 0, 0) * Cylinder(0.0001, 0.0001) if False else Pos(0, 0, BASE_T) * Cylinder(pi["flange_r"] + 0.0, 0.0001) if False else Pos(0, 0, 0) * Box(0.001, 0.001, 0.001), material="Al6061-T6") if False else None

# ---- yaw bracket ------------------------------------------------------------------------------------------------------------
TT = tm_top = None
tp, ti = outrunner(TM["Rb"], TM["hs"], TM["shaft_d"], TM["bearing"], tf=3.0, cap=3.0)
CX = CM["x"] / 2                      # camera half width
PL = 3.0                              # cradle side plate thickness
XC = CX + 3.0                         # cradle plate inner face (screw heads fill the 3 mm gap)
XW = XC + PL + ti["top"]              # wall inner face (bell cap touches the cradle plate)
WT = 5.0
Z_SLAB = Z0 + pi["top"]               # bell top
SLAB_T = 4.0
ZT = Z_SLAB + SLAB_T + 36.0           # tilt axis height
WALL_TOP = ZT + ti["flange_r"] + 5
yb = Pos(0, 0, Z_SLAB) * Box(2 * (XW + WT), 56, SLAB_T, align=MIN)
yb = try_fillet(yb, lambda s: s.edges().filter_by(Axis.Z), 6.0)
for sx in (-1, 1):
    wall = Pos(sx * (XW + WT / 2), 0, Z_SLAB) * Box(WT, 56, WALL_TOP - Z_SLAB, align=(Align.CENTER, Align.CENTER, Align.MIN))
    wall = try_fillet(wall, lambda s: s.edges().filter_by(Axis.X).filter_by(lambda e: e.center().Z > WALL_TOP - 1), 12.0)
    yb = yb + wall
    for sy in (-1, 1):       # triangular gussets
        g = Pos(sx * (XW - 7), sy * 24, Z_SLAB + SLAB_T) * Box(14, 4, 26, align=MIN) if False else None
rib = None
for sx in (-1, 1):
    for sy in (-1, 1):
        tri = Wire.make_polygon([Vector(0, 0, 0), Vector(-sx * 14, 0, 0), Vector(0, 0, 24)], close=True)
        gus = extrude(Face(tri), amount=4).moved(Location((sx * XW, sy * 24 - 2, Z_SLAB + SLAB_T)))
        yb = yb + gus
# pan bell screws (M3x6 from above) + clearance
for i in range(4):
    a = math.radians(pi["cap_hole_a0"] + 90 * i)
    yb = yb - Pos(pi["cap_hole_r"] * math.cos(a), pi["cap_hole_r"] * math.sin(a), Z_SLAB) * Cylinder(1.7, SLAB_T, align=MIN)
yb = yb - Pos(0, 0, Z_SLAB) * Cylinder(6, SLAB_T, align=MIN)                 # cable pass-through
# tilt motor stator mounting holes (3.4 clearance) + camera shaft clearance in right wall
mrt = ti["mount_r"]
for i in range(4):
    a = math.radians(360 * i / 4 + 45)
    yb = yb - Pos(XW, mrt * math.cos(a), ZT + mrt * math.sin(a)) * Rot(Y=90) * Cylinder(1.7, WT, align=MIN)
yb = yb - Pos(XW, 0, ZT) * Rot(Y=90) * Cylinder(TM["shaft_d"] / 2 + 3, WT, align=MIN)
# left wall bearing pocket (624: D13 x5)
yb = yb - Pos(-XW - WT, 0, ZT) * Rot(Y=90) * Cylinder(5.0, WT, align=MIN)
yb = ch(yb, .5, circles=False) if False else yb
asm.add("yaw_bracket", yb, material="Al7075-T6")
for i in range(4):
    a = math.radians(pi["cap_hole_a0"] + 90 * i)
    asm.hardware("screw", "M3", 6, at=(pi["cap_hole_r"] * math.cos(a), pi["cap_hole_r"] * math.sin(a), Z_SLAB + SLAB_T), direction="-z", label=f"yaw_screw_{i+1}")

# ---- tilt motor (rotated: axis -x, flange on the wall inner face) -----------------------------------------------------------
LOC = Pos(XW, 0, ZT) * Rot(Y=-90)
for k, mat in (("flange", "Al6061-T6"), ("stator", "Steel-S235"), ("windings", "Copper-C110"), ("bell", "Al7075-T6"), ("magnets", "Steel-4140"), ("shaft", "SS304")):
    asm.add("tilt_" + k, LOC * tp[k], material=mat)
for j, bz in enumerate(ti["bearing_z"]):
    asm.hardware("bearing", TM["bearing"], at=(XW - bz, 0, ZT), direction="-x", label=f"tilt_bearing_{j+1}")
for i in range(4):
    a = math.radians(360 * i / 4 + 45)
    asm.hardware("screw", "M3", 8, at=(XW + WT, mrt * math.cos(a), ZT + mrt * math.sin(a)), direction="-x", label=f"tilt_mount_screw_{i+1}")

# ---- camera cradle --------------------------------------------------------------------------------------------------------
CZ = CM["z"] / 2; CY = CM["y"] / 2
cr_bot = Pos(0, 0, ZT - CZ - PL) * Box(2 * (XC + PL), CM["y"] + 8, PL, align=MIN)
cr = cr_bot
for sx in (-1, 1):
    pl = Pos(sx * (XC + PL / 2), 0, ZT) * Box(PL, CM["y"] + 8, CM["z"] + 2 * PL + 10, align=CEN)
    pl = try_fillet(pl, lambda s: s.edges().filter_by(Axis.X), 8.0)
    cr = cr + pl
cr = try_chamfer(cr, lambda s: s.edges().filter_by(Axis.Y).filter_by(lambda e: abs(abs(e.center().X) - (XC + PL)) < 0.01), 0.8)
# bell screw holes in right plate; pivot-pin bore in left plate; camera screws holes in bottom
for i in range(4):
    a = math.radians(ti["cap_hole_a0"] + 90 * i)
    cr = cr - Pos(XC, ti["cap_hole_r"] * math.sin(a), ZT + ti["cap_hole_r"] * math.cos(a)) * Rot(Y=90) * Cylinder(1.7, PL, align=MIN)
cr = cr - Pos(XC, 0, ZT) * Rot(Y=90) * Cylinder(TM["shaft_d"] / 2 + 0.0, PL, align=MIN)  # bell shaft passes (shaft ends in cap) -> keep clear
cr = cr - Pos(-XC - PL, 0, ZT) * Rot(Y=90) * Cylinder(1.5, PL, align=MIN)                 # pivot pin press-fit d4
CSX, CSY = CM["x"] / 2 - 8, CM["y"] / 2 - 7
for sx in (-1, 1):
    for sy in (-1, 1):
        cr = cr - Pos(sx * CSX, sy * CSY, ZT - CZ - PL) * Cylinder(1.7, PL, align=MIN)
asm.add("camera_cradle", cr, material="Al6061-T6")
for i in range(4):
    a = math.radians(ti["cap_hole_a0"] + 90 * i)
    asm.hardware("screw", "M3", 6, at=(XC, ti["cap_hole_r"] * math.sin(a), ZT + ti["cap_hole_r"] * math.cos(a)), direction="+x", label=f"cradle_screw_{i+1}")
n = 0
for sx in (-1, 1):
    for sy in (-1, 1):
        n += 1
        asm.hardware("screw", "M3", 8, at=(sx * CSX, sy * CSY, ZT - CZ - PL), direction="+z", label=f"camera_screw_{n}")
# pivot pin (left): from cradle plate through the 624 in the left wall
PIN = Pos(-XC - PL, 0, ZT) * Rot(Y=-90) * Cylinder(2.0, 12.0 + 0, align=MIN)
asm.add("pivot_pin", Pos(-(XC + 0.0), 0, ZT) * Rot(Y=-90) * Cylinder(1.5, PL + (XW - XC - PL) + WT, align=MIN), material="SS316")
asm.hardware("bearing", "623", at=(-XW, 0, ZT), direction="-x", label="pivot_bearing_623")

# ---- camera ---------------------------------------------------------------------------------------------------------------------
cam = Pos(0, 0, ZT) * Box(CM["x"], CM["y"], CM["z"], align=CEN)
cam = try_fillet(cam, lambda s: s.edges(), 2.5)
for sx in (-1, 1):
    for sy in (-1, 1):
        cam = cam - Pos(sx * CSX, sy * CSY, ZT - CZ) * Cylinder(1.5, 5, align=MIN)
cam = cam - Pos(0, CY, ZT) * Rot(X=-90) * Cylinder(CM["lens_d"] / 2 - 3, 3, align=MIN)       # lens mount recess (lens screws in)
asm.add("camera_body", cam, material="Al6063-T5")
barrel = Pos(0, CY, ZT) * Rot(X=-90) * (Cylinder(CM["lens_d"] / 2, CM["lens_len"], align=MIN) - Cylinder(CM["lens_d"] / 2 - 2.5, CM["lens_len"], align=MIN))
barrel = barrel + Pos(0, CY, ZT) * Rot(X=-90) * (Cylinder(CM["lens_d"] / 2 - 3, 3 - 3, align=MIN) if False else Cylinder(0.01, 0.01))  if False else barrel
barrel = barrel + Pos(0, CY - 3 + 3, ZT) * Rot(X=-90) * Cylinder(CM["lens_d"] / 2 - 3, 0.0001) if False else barrel
for i in range(3):          # focus ring ribs (cut grooves)
    barrel = barrel - Pos(0, CY + 6 + i * 4, ZT) * Rot(X=-90) * (Cylinder(CM["lens_d"] / 2 + 1, 1.0, align=MIN) - Cylinder(CM["lens_d"] / 2 - 0.6, 1.0, align=MIN))
asm.add("lens_barrel", barrel, material="Steel-S235")
asm.add("lens_glass", Pos(0, CY + CM["lens_len"] - 5, ZT) * Rot(X=-90) * Cylinder(CM["lens_d"] / 2 - 2.5, 3, align=MIN), material="Glass-SodaLime")
asm.add("lens_mount_ring", Pos(0, CY, ZT) * Rot(X=-90) * (Cylinder(CM["lens_d"] / 2 - 3, 3, align=MIN) - Cylinder(CM["lens_d"] / 2 - 6, 3, align=MIN)), material="Brass-C360") if False else None
fins = Pos(0, 0, ZT + CZ) * Box(CM["x"] - 8, CM["y"] - 10, 2, align=MIN)
for i in range(7):
    fins = fins + Pos(-(CM["x"] - 8) / 2 + 1.0 + i * ((CM["x"] - 10) / 6), 0, ZT + CZ + 2) * Box(1.6, CM["y"] - 10, 6, align=MIN)
asm.add("camera_heatsink", fins, material="Al6063-T5")
imu = Pos(0, -CY - 1.6 / 2, ZT) * Box(26, 1.6, 18, align=CEN)
imu = try_chamfer(imu, lambda s: s.edges().filter_by(Axis.Y), 1.5)
asm.add("imu_pcb", imu, material="G10-FR4")
asm.add("imu_chip", Pos(0, -CY - 1.6 - 0.5, ZT + 1) * Box(5, 1.0, 5, align=CEN), material="PEEK")
asm.add("imu_connector", Pos(-8, -CY - 1.6 - 1.25, ZT - 5) * Box(10, 2.5, 3, align=CEN), material="PA12")
# feet
for sx in (-1, 1):
    for sy in (-1, 1):
        asm.add(f"rubber_foot_{(sx+1)//2*2+(sy+1)//2+1}", Pos(sx * (BX - 8), sy * (BY - 8), -5) * (Cylinder(5, 5, align=MIN) - Cylinder(1.5, 5, align=MIN)), material="TPU")
        asm.hardware("screw", "M3", 6, at=(sx * (BX - 8), sy * (BY - 8), BASE_T - 3.1), direction="-z", label=f"base_screw_{(sx+1)//2*2+(sy+1)//2+1}")

result = asm.compound()

PAN_MOVE = ["pan_bell", "pan_magnets", "pan_shaft", "yaw_bracket"]
rig_yaw = {k: "yaw_bracket" for k in ["pan_bell", "pan_magnets", "pan_shaft", "tilt_stator", "tilt_windings", "tilt_flange"] + [f"yaw_screw_{i}" for i in range(1, 5)] +
           [f"tilt_mount_screw_{i}" for i in range(1, 5)] + ["tilt_bearing_1", "tilt_bearing_2", "pivot_bearing_623"]}
rig_cr = {k: "camera_cradle" for k in ["tilt_bell", "tilt_magnets", "tilt_shaft", "pivot_pin", "camera_body", "lens_barrel", "lens_glass", "camera_heatsink", "imu_pcb", "imu_chip", "imu_connector"] +
          [f"cradle_screw_{i}" for i in range(1, 5)] + [f"camera_screw_{i}" for i in range(1, 5)]}
MECH = {"joints": [{"name": "pan", "type": "revolute", "parent": "world", "child": "yaw_bracket", "axis": [0, 0, 1], "origin": [0, 0, 0], "range": [-170, 170]},
                   {"name": "tilt", "type": "revolute", "parent": "yaw_bracket", "child": "camera_cradle", "axis": [1, 0, 0], "origin": [0, 0, ZT], "range": [-P["tilt_range_deg"], P["tilt_range_deg"]]}],
        "drive": {"joint": "tilt"}, "rigid": {**rig_yaw, **rig_cr}}
CASES = [{"joint": "tilt", "range": [-P["tilt_range_deg"], P["tilt_range_deg"]], "steps": 12, "tol_mm3": 0.5, "pivots": {"tilt": [0, 0, ZT]}},
         {"joint": "pan", "range": [-90, 90], "steps": 6, "tol_mm3": 0.5}]
