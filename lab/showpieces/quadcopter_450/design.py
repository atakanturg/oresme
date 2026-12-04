"""450-class X quadcopter: carbon-fibre 2-plate frame (bottom/top plates, four 3 mm arm plates, 8 aluminium standoffs), four 2306-style outrunners
(stator, copper windings, rotor bell, magnet ring, shaft, 2x623 bearings) with prop adapters and 10-inch two-blade props, 4S LiPo in a printed tray with strap,
30.5 mm flight-controller stack (ESC / FC with IMU), power-distribution board, GPS mast, FPV camera on a printed bracket, landing legs with TPU feet.
Axes: z up, X-configuration (arms on the diagonals), nose = +x. Hand-authored build123d; props are straight-twist-free blades with a fixed pitch tilt."""
import math, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from _lib import *
from _armlib import hexp

asm = A.Assembly("quadcopter_450")
M = P["motor"]
RA = P["diagonal_motor_to_motor_mm"] / 2
DD = RA / math.sqrt(2)
SP = P["plate_spacing_mm"]
ZB, ZT = 0.0, 3.0 + SP                # bottom plate z in [0,3]; top plate z in [3+SP .. +3]
AZ = 3.0                              # arm plate bottom z (sits on the bottom plate), thickness 3
ANG = [45, 135, 225, 315]

# ---- plates -----------------------------------------------------------------------------------------------------------
def plate(z0, hole_pat):
    p = Pos(0, 0, z0) * Box(120, 110, 3, align=MIN)
    p = try_chamfer(p, lambda s: s.edges().filter_by(Axis.Z), 14.0)
    return p
bp = plate(0, None)
SO = [(sx * 14, sy * 34) for sx in (-1, 1) for sy in (-1, 1)] + [(sx * 54, sy * 22) for sx in (-1, 1) for sy in (-1, 1)]
for (x, y) in SO:
    bp = bp - Pos(x, y, 0) * Cylinder(1.7, 3, align=MIN)
AB = []
for a in ANG:
    for r in (54, 70):
        AB.append((r * math.cos(math.radians(a)), r * math.sin(math.radians(a))))
for k, (x, y) in enumerate(AB):
    bp = bp - Pos(x, y, 0) * Cylinder(1.7, 3, align=MIN)
asm.add("bottom_plate", bp, material="CFRP-QI")
tp = plate(ZT, None)
for (x, y) in SO:
    tp = tp - Pos(x, y, ZT) * Cylinder(1.7, 3, align=MIN)
for (dx, dy) in ((1, 1), (1, -1), (-1, 1), (-1, -1)):          # 30.5 stack holes
    tp = tp - Pos(dx * 15.25, dy * 15.25, ZT) * Cylinder(1.6, 3, align=MIN)
tp = tp - Pos(0, 0, ZT) * Box(22, 22, 3, align=MIN)
for sy in (-1, 1):
    tp = tp - Pos(40, sy * 8, ZT) * Cylinder(1.7, 3, align=MIN)           # cable pass-through
asm.add("top_plate", tp, material="CFRP-QI")
for k, (x, y) in enumerate(SO):
    so = Pos(x, y, 3) * (Cylinder(3.0, SP, align=MIN) - Cylinder(1.5, 6, align=MIN) - Pos(0, 0, SP - 6) * Cylinder(1.5, 6, align=MIN))
    asm.add(f"standoff_{k+1}", so, material="Al6061-T6")
    asm.hardware("screw", "M3", 9, at=(x, y, 0), direction="+z", label=f"standoff_screw_lo_{k+1}")
    asm.hardware("screw", "M3", 8, at=(x, y, ZT + 3), direction="-z", label=f"standoff_screw_hi_{k+1}")

# ---- arms + motors + props -----------------------------------------------------------------------------------------
from _lib import outrunner
mp, mi = outrunner(M["Rb"], M["hs"], M["shaft_d"], M["bearing"], tf=3.0, cap=2.0)
MR = mi["mount_r"]
def prop_solid(cw):
    HOLES = [(mi['cap_hole_r'] * math.cos(math.radians(mi['cap_hole_a0'] + 90 * k)), mi['cap_hole_r'] * math.sin(math.radians(mi['cap_hole_a0'] + 90 * k))) for k in range(4)]
    blade = prism([(0, -7), (14, -9), (40, -11), (70, -10), (100, -7), (127, -4), (127, 3), (100, 5), (70, 7), (40, 7), (14, 5), (0, 4)], 2.2, -1.1)
    blade = blade.rotate(Axis.X, 11.0)
    bl2 = blade.rotate(Axis.Z, 180)
    hub = Pos(0, 0, -3) * Cylinder(16, 9, align=MIN)
    pr = hub + blade + bl2
    pr = pr - Pos(0, 0, -3) * Cylinder(1.5, 3, align=MIN)
    if not cw:
        pr = pr.mirror(Plane.XZ)
    for (hx, hy) in HOLES:
        pr = pr - Pos(hx, hy, -3) * Cylinder(3.2, 3.2, align=MIN)
    return pr
for i, a in enumerate(ANG):
    ar, sn, cs = math.radians(a), math.sin(math.radians(a)), math.cos(math.radians(a))
    mx, my = RA * cs, RA * sn
    arm = stad((44 * cs, 44 * sn), (mx, my), 11, 3, AZ)
    for k in range(4):
        ma = math.radians(360 * k / 4 + 45)
        arm = arm - Pos(mx + MR * math.cos(ma), my + MR * math.sin(ma), AZ) * Cylinder(1.7, 3, align=MIN)
    arm = arm - Pos(mx, my, AZ) * Cylinder(5.0, 3, align=MIN)
    for r_ in (92, 114, 150, 172):                   # lightening slots
        if r_ < RA - 30:
            arm = arm - stad((r_ * cs, r_ * sn), ((r_ + 12) * cs, (r_ + 12) * sn), 3.5, 3, AZ)
    for (x, y) in AB[2 * i:2 * i + 2]:
        arm = arm - Pos(x, y, AZ) * Cylinder(1.7, 3, align=MIN)
    # leg hole
    lx, ly = 130 * cs, 130 * sn
    arm = arm - Pos(lx, ly, AZ) * Cylinder(1.7, 3, align=MIN)
    asm.add(f"arm_{i+1}", arm, material="CFRP-QI")
    for (x, y) in AB[2 * i:2 * i + 2]:
        asm.hardware("screw", "M3", 12, at=(x, y, AZ + 3), direction="-z", label=f"arm_{i+1}_screw_{AB.index((x,y))%2+1}")
        asm.hardware("nut", "M3", at=(x, y, -2.4), direction="+z", label=f"arm_{i+1}_nut_{AB.index((x,y))%2+1}")
    # motor
    ZM = AZ + 3
    for k_, mat in (("flange", "Al6061-T6"), ("stator", "Steel-S235"), ("windings", "Copper-C110"), ("bell", "Al7075-T6"), ("magnets", "Steel-4140"), ("shaft", "SS304")):
        asm.add(f"motor_{i+1}_{k_}", Pos(mx, my, ZM) * mp[k_], material=mat)
    for j, bz in enumerate(mi["bearing_z"]):
        asm.hardware("bearing", M["bearing"], at=(mx, my, ZM + bz), direction="+z", label=f"motor_{i+1}_bearing_{j+1}")
    for k in range(4):
        ma = math.radians(360 * k / 4 + 45)
        asm.hardware("screw", "M3", 6, at=(mx + MR * math.cos(ma), my + MR * math.sin(ma), AZ), direction="+z", label=f"motor_{i+1}_mount_screw_{k+1}")
    ztop = ZM + mi["top"]
    ad = Pos(mx, my, ztop) * (Cylinder(16, 3, align=MIN) - Cylinder(1.5, 3, align=MIN))
    for k in range(4):
        ca = math.radians(mi["cap_hole_a0"] + 90 * k)
        ad = ad - Pos(mx + mi["cap_hole_r"] * math.cos(ca), my + mi["cap_hole_r"] * math.sin(ca), ztop) * Cylinder(1.7, 3, align=MIN)
    ad = ch(ad, 0.5, z=ztop + 3, rmin=15) if False else ad
    asm.add(f"prop_adapter_{i+1}", ad, material="Al7075-T6")
    for k in range(4):
        ca = math.radians(mi["cap_hole_a0"] + 90 * k)
        asm.hardware("screw", "M3", 5, at=(mx + mi["cap_hole_r"] * math.cos(ca), my + mi["cap_hole_r"] * math.sin(ca), ztop + 3), direction="-z", label=f"prop_screw_{i+1}_{k+1}")
    pr = Pos(mx, my, ztop + 6.0) * prop_solid(cw=(i % 2 == 0))
    asm.add(f"propeller_{i+1}", pr, material="PA6-CF")
    asm.add(f"prop_nut_{i+1}", Pos(mx, my, ztop + 12) * (Cylinder(7, 5, align=MIN) - Cylinder(1.5, 5, align=MIN)), material="Brass-C360")
    # landing leg
    leg = Pos(lx, ly, -37) * (Cylinder(5, 40, align=MIN) - Pos(0, 0, 30) * Cylinder(1.5, 10, align=MIN))
    asm.add(f"landing_leg_{i+1}", leg, material="PETG")
    asm.add(f"leg_foot_{i+1}", Pos(lx, ly, -42) * Cylinder(7, 5, align=MIN), material="TPU")
    asm.hardware("screw", "M3", 8, at=(lx, ly, AZ + 3), direction="-z", label=f"leg_screw_{i+1}")

# ---- battery, tray, strap -------------------------------------------------------------------------------------------------
BL, BW, BH = P["battery_mm"]
tray = Pos(0, 0, 3) * Box(BL + 8, BW + 6, 2, align=MIN)
tray = try_chamfer(tray, lambda s: s.edges().filter_by(Axis.Z), 4.0)
for sx in (-1, 1):
    tray = tray + Pos(sx * (BL / 2 + 1.0), 0, 5) * Box(2, BW + 6, 10, align=MIN)
for sy in (-1, 1):
    tray = tray + Pos(0, sy * (BW / 2 + 0.8), 5) * Box(BL, 1.6, 6, align=MIN)
asm.add("battery_tray", tray, material="PETG")
bat = Pos(0, 0, 5) * Box(BL, BW, BH, align=MIN)
bat = try_fillet(bat, lambda s: s.edges(), 2.0)
asm.add("battery_4S_lipo", bat, material="PC")
asm.add("battery_xt60", Pos(BL / 2 + 6.5, 0, 5 + BH / 2) * Box(9, 16, 8, align=CEN), material="PEEK")
strap = Pos(0, 0, 5 + BH) * Box(22, BW + 6, 1.2, align=MIN)
for sy in (-1, 1):
    strap = strap + Pos(0, sy * (BW / 2 + 2.4), 5) * Box(22, 1.2, BH + 1.2, align=MIN)
asm.add("battery_strap", strap, material="Silicone")

# ---- avionics stack -----------------------------------------------------------------------------------------------------
Z0 = ZT + 3
def stack_level(name, z, w, mat, parts):
    pcb = Pos(0, 0, z) * Box(w, w, 1.6, align=MIN)
    for (dx, dy) in ((1, 1), (1, -1), (-1, 1), (-1, -1)):
        pcb = pcb - Pos(dx * 15.25, dy * 15.25, z) * Cylinder(1.6, 1.6, align=MIN)
    asm.add(name, pcb, material=mat)
for (dx, dy) in ((1, 1), (1, -1), (-1, 1), (-1, -1)):
    pass
LV = [("esc_4in1", Z0 + 5), ("flight_controller", Z0 + 5 + 1.6 + 6)]
for n, z in LV:
    stack_level(n, z, 36, "G10-FR4", None)
k = 0
for (dx, dy) in ((1, 1), (1, -1), (-1, 1), (-1, -1)):
    k += 1
    asm.add(f"stack_standoff_{k}_a", Pos(dx * 15.25, dy * 15.25, Z0) * (Cylinder(2.8, 5, align=MIN) - Cylinder(1.6, 5, align=MIN)), material="PA12")
    asm.add(f"stack_standoff_{k}_b", Pos(dx * 15.25, dy * 15.25, Z0 + 5 + 1.6) * (Cylinder(2.8, 6, align=MIN) - Cylinder(1.6, 6, align=MIN)), material="PA12")
    asm.add(f"stack_bolt_{k}", Pos(dx * 15.25, dy * 15.25, Z0 + 5 + 1.6 + 6 + 1.6) * Cylinder(3.0, 1.0, align=MIN) + Pos(dx * 15.25, dy * 15.25, Z0 + 5 + 1.6 + 6 + 1.6 + 1.0) * Cylinder(1.6, 0.0001, align=MIN) * 0 if False else
            Pos(dx * 15.25, dy * 15.25, Z0 + 5 + 1.6 + 6 + 1.6) * Cylinder(3.0, 1.0, align=MIN), material="Steel-S235")
zF = Z0 + 5 + 1.6 + 6
asm.add("esc_capacitor", Pos(-12, 0, Z0 + 5 + 1.6) * Cylinder(5, 10, align=MIN) if False else Pos(-10, 0, Z0 + 5 + 1.6) * Box(8, 10, 5, align=MIN) , material="Al6061-T6") if False else None
asm.add("fc_imu_chip", Pos(0, 0, zF + 1.6) * Box(3.0, 3.0, 1.0, align=MIN), material="PEEK")
asm.add("fc_usb_connector", Pos(0, 16.5, zF + 1.6) * Box(8, 6, 3, align=MIN), material="Steel-S235")
asm.add("fc_mcu", Pos(8, 6, zF + 1.6) * Box(7, 7, 1.0, align=MIN), material="PEEK")
asm.add("esc_mosfet_bank", Pos(-6, -8, Z0 + 5 + 1.6) * Box(18, 6, 1.8, align=MIN), material="PEEK")

asm.add("rx_receiver", Pos(0, -44, ZT + 3) * Box(20, 10, 1.6, align=CEN) .moved(Location((0, 0, 0.8))), material="G10-FR4")
asm.add("rx_antenna_mount", Pos(0, -44, ZT + 4.6) * Box(6, 6, 3, align=CEN).moved(Location((0, 0, 1.5))), material="PEEK")

# GPS mast
mast = Pos(-38, 0, ZT + 3) * (Cylinder(4, 55, align=MIN) - Cylinder(3, 55, align=MIN))
asm.add("gps_mast", mast, material="CFRP-QI")
asm.add("gps_mast_base", Pos(-38, 0, ZT + 3) * (Cylinder(8, 3, align=MIN) - Cylinder(4.1, 3, align=MIN)), material="PETG")
asm.add("gps_puck", Pos(-38, 0, ZT + 3 + 55) * (Cylinder(14, 6, align=MIN)), material="ASA")
asm.add("gps_antenna_patch", Pos(-38, 0, ZT + 3 + 61) * Cylinder(11, 1.5, align=MIN), material="Al6061-T6")

# FPV camera on a printed bracket on the top plate (front)
fz = ZT + 3
fb = Pos(41.5, 0, fz) * Box(12, 24, 3, align=MIN) + Pos(45.5, 0, fz) * Box(4, 24, 22, align=MIN)
for sy in (-1, 1):
    fb = fb - Pos(40, sy * 8, fz) * Cylinder(1.7, 3, align=MIN)
asm.add("fpv_bracket", fb, material="PETG")
for sy in (-1, 1):
    asm.hardware("screw", "M3", 6, at=(40, sy * 8, fz + 3), direction="-z", label=f"fpv_screw_{(sy+1)//2+1}")
    asm.hardware("nut", "M3", at=(40, sy * 8, ZT - 2.4), direction="+z", label=f"fpv_nut_{(sy+1)//2+1}")
asm.add("fpv_camera", Pos(55.5, 0, fz + 11) * Box(12, 19, 19, align=CEN), material="Al6063-T5")
asm.add("fpv_lens", Pos(61.5, 0, fz + 11) * Rot(Y=90) * Cylinder(6, 8, align=MIN), material="Steel-S235")
asm.add("fpv_glass", Pos(69.5, 0, fz + 11) * Rot(Y=90) * Cylinder(4.5, 1.2, align=MIN), material="Glass-SodaLime")

result = asm.compound()

PRO = {}
rot = {}
for i in range(4):
    kids = ["prop_adapter_%d" % (i + 1), "prop_nut_%d" % (i + 1), "motor_%d_bell" % (i + 1), "motor_%d_magnets" % (i + 1), "motor_%d_shaft" % (i + 1)] + [f"prop_screw_{i+1}_{k}" for k in range(1, 5)]
    for k in kids:
        rot[k] = f"propeller_{i+1}"
MECH = {"joints": [{"name": f"rotor_{i+1}", "type": "revolute", "parent": "world", "child": f"propeller_{i+1}", "axis": [0, 0, 1],
                    "origin": [RA * math.cos(math.radians(ANG[i])), RA * math.sin(math.radians(ANG[i])), 0], "range": [-3600, 3600]} for i in range(4)],
        "drive": {"joint": "rotor_1"}, "rigid": rot}
for i in range(1, 4):
    MECH["joints"][i] = {**MECH["joints"][i], "type": "gear" if i % 2 == 1 else "belt", "ratio": 1.0, "of": "rotor_1"}
    MECH["joints"][i].pop("range", None)
CASES = [{"joint": "rotor_1", "range": [0, 360], "steps": 12}]
