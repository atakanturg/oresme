"""6-axis desktop robot arm (yaw, shoulder, elbow, wrist pitch, wrist roll + servo-driven 2-finger gripper) hand-authored in build123d.
Servos are MG996R-class (base/shoulder/elbow) and SG90-class (wrist/gripper) solids with ears, bulge and spline boss. Every joint output runs in a deep-groove
ball bearing (ISO 15) seated in the parent housing; a hex-flange hub on the servo spline is captured in a hex pocket of the child housing. Links are
two-piece M3-screwed clamshell housings with servo pockets and cable relief. Neutral pose: upper arm vertical, forearm along +x, gripper along +x."""
import math, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from _armlib import *

asm = A.Assembly("robot_arm_6axis")
ZS, L2, L3 = P["shoulder_axis_z_mm"], P["upper_arm_len_mm"], P["forearm_len_mm"]
ZE = ZS + L2
BIGH = BIG["H"]

# ======================================================== BASE ====================================================================
base = Pos(0, 0, 0) * Box(120, 100, 5, align=MIN)
base = try_fillet(base, lambda s: s.edges().filter_by(Axis.Z), 8.0)
S1O = (0, 0, 5 + BIGH)                          # servo S1 top face
FR1 = FR(S1O, (0, 0, 1), (1, 0, 0))
eh = [(x, y, z + S1O[2]) for (x, y, z) in ear_holes(BIG)]
for (x, y, z) in eh:
    base = base - Pos(x, y, 0) * Cylinder(1.7, 5, align=MIN)
BOSS = [(sx * 50, sy * 40) for sx in (-1, 1) for sy in (-1, 1)]
for (x, y) in BOSS:
    base = base - Pos(x, y, 0) * Cylinder(1.7, 5, align=MIN)
FEET = [(sx * 57, sy * 47) for sx in (-1, 1) for sy in (-1, 1)]
for (x, y) in FEET:
    base = base - Pos(x, y, 0) * Cylinder(1.7, 5, align=MIN) - Pos(x, y, 5 - 3.1) * Cylinder(3.0, 3.1, align=MIN)
asm.add("base_plate", base, material="Al5052-H32")
for i, (x, y) in enumerate(FEET):
    asm.add(f"rubber_foot_{i+1}", Pos(x, y, -5) * (Cylinder(5, 5, align=MIN) - Cylinder(1.5, 5, align=MIN)), material="TPU")
    asm.hardware("screw", "M3", 6, at=(x, y, 1.9), direction="-z", label=f"foot_screw_{i+1}")

shell = Pos(0, 0, 5) * Box(120, 100, 40, align=MIN)
shell = try_fillet(shell, lambda s: s.edges().filter_by(Axis.Z), 8.0)
inner = Pos(0, 0, 5) * Box(114, 94, 40, align=MIN)
inner = try_fillet(inner, lambda s: s.edges().filter_by(Axis.Z), 5.0)
shell = shell - inner
for (x, y) in BOSS:
    shell = shell + Pos(x, y, 5) * Cylinder(4.5, 40, align=MIN) + Pos(x + (1 if x > 0 else -1) * 4.5, y, 5) * Box(9, 9, 40, align=MIN) + Pos(x, y + (1 if y > 0 else -1) * 4.5, 5) * Box(9, 9, 40, align=MIN)
    shell = shell - Pos(x, y, 5) * Cylinder(1.5, 8, align=MIN) - Pos(x, y, 45 - 8) * Cylinder(1.5, 8, align=MIN)
shell = shell - Pos(0, -50, 12) * Box(16, 8, 9, align=MIN)                            # cable gland slot
for k in range(5):                                                                  # ventilation louvres
    shell = shell - Pos(60, -18 + k * 9, 14) * Box(8, 4, 24, align=MIN)
    shell = shell - Pos(-60, -18 + k * 9, 14) * Box(8, 4, 24, align=MIN)
asm.add("base_shell", shell, material="ABS")
for i, (x, y) in enumerate(BOSS):
    asm.hardware("screw", "M3", 10, at=(x, y, 0), direction="+z", label=f"shell_screw_{i+1}")
    asm.hardware("screw", "M3", 10, at=(x, y, 47.9), direction="-z", label=f"top_plate_screw_{i+1}")

# servo S1 and its standoffs
asm.add("servo_S1_base_yaw", FR1 * servo_body(BIG), material="PA12")
for i, (x, y, z) in enumerate(eh):
    asm.add(f"standoff_S1_{i+1}", Pos(x, y, 5) * (Cylinder(3.0, z - 5, align=MIN) - Cylinder(1.5, 6, align=MIN) - Pos(0, 0, z - 5 - 6) * Cylinder(1.5, 6, align=MIN)), material="Al6061-T6")
    asm.hardware("screw", "M3", 10, at=(x, y, 0), direction="+z", label=f"standoff_screw_lo_{i+1}")
    asm.hardware("screw", "M3", 8, at=(x, y, z + BIG["ear_t"]), direction="-z", label=f"standoff_screw_hi_{i+1}")

ttop = Pos(0, 0, 45) * Box(120, 100, 6, align=MIN)
ttop = try_fillet(ttop, lambda s: s.edges().filter_by(Axis.Z), 8.0)
ttop = ttop + Pos(0, 0, 51) * (Cylinder(30, 12, align=MIN))
ttop = ttop - Pos(0, 0, 51) * Cylinder(23.5, 12, align=MIN)
slot = Pos(10.5, 0, 45) * Box(41.5, 20.5, 6, align=MIN)
ttop = ttop - slot
for (x, y) in BOSS:
    ttop = ttop - Pos(x, y, 45) * Cylinder(1.7, 6, align=MIN) - Pos(x, y, 47.9) * Cylinder(3.0, 3.1, align=MIN)
ttop = ch(ttop, 0.8, z=63, rmin=29)
asm.add("base_top_plate", ttop, material="Al6061-T6")
asm.hardware("bearing", "6005", at=(0, 0, 51), direction="+z", label="turntable_bearing_6005")
horn1 = Pos(0, 0, 51) * (Cylinder(12, 3, align=MIN) - Cylinder(3.0, 3, align=MIN))
for i in range(4):
    a = math.radians(45 + 90 * i)
    horn1 = horn1 - Pos(8 * math.cos(a), 8 * math.sin(a), 51) * Cylinder(1.5, 3, align=MIN)
asm.add("servo_S1_horn", horn1, material="Al7075-T6")
ZT = 68.5
tt = Pos(0, 0, 54) * Cylinder(12.5, 9.5, align=MIN) + Pos(0, 0, 63.5) * Cylinder(44, 5, align=MIN)
for i in range(4):
    a = math.radians(45 + 90 * i)
    tt = tt - Pos(8 * math.cos(a), 8 * math.sin(a), 54) * Cylinder(1.7, 14.5, align=MIN) - Pos(8 * math.cos(a), 8 * math.sin(a), ZT - 3.1) * Cylinder(3.0, 3.1, align=MIN)
FL = [(sx * 26, sy * 26) for sx in (-1, 1) for sy in (-1, 1)]
for (x, y) in FL:
    tt = tt - Pos(x, y, 63.5) * Cylinder(2.15, 5, align=MIN)
tt = ch(tt, 1.0, z=ZT, rmin=43); tt = ch(tt, 0.5, z=63.5, rmin=43)
asm.add("turntable", tt, material="Al6061-T6")
for i in range(4):
    a = math.radians(45 + 90 * i)
    asm.hardware("screw", "M3", 14, at=(8 * math.cos(a), 8 * math.sin(a), ZT - 3.1), direction="-z", label=f"horn_screw_{i+1}")
for i, (x, y) in enumerate(FL):
    asm.hardware("screw", "M4", 12, at=(x, y, 63.5), direction="+z", label=f"block_screw_{i+1}")

# ======================================================== SHOULDER BLOCK + S2 =====================================================
def jbearing(label, sp, frame):
    asm.add(label, frame * bearing_local(sp), material="Steel-4140", standard=f"ISO 15 {sp['bearing']}")

def jhub(label, sp, frame, mat="Al7075-T6"):
    asm.add(label, frame * hub_part(sp), material=mat)

FR2 = FR((0, 15, ZS), (0, 1, 0), (0, 0, -1))
pk2, wc2 = servo_cuts(BIG)
blk = Pos(0, -4, (ZT + ZS + 17) / 2) * Box(36, 58, ZS + 17 - ZT)
blk = try_fillet(blk, lambda s: s.edges(), 3.0)
fl2 = Pos(0, 0, ZT + 3.75) * Box(76, 76, 7.5)
fl2 = try_fillet(fl2, lambda s: s.edges().filter_by(Axis.Z), 6.0)
blk = blk + fl2
blk = blk - FR2 * pk2 - FR2 * wc2
for (x, y) in FL:
    blk = blk - Pos(x, y, ZT) * Cylinder(2.0, 7.5, align=MIN)
asm.add("servo_S2_shoulder", FR2 * servo_body(BIG), material="PA12")
jbearing("shoulder_bearing_6001", BIG, FR2)
jhub("shoulder_hub", BIG, FR2)
for sx in (-1, 1):
    blk = blk - Pos(sx * 17.5, -4, ZT + 36) * Box(2.4, 44, 22) - Pos(sx * 17.5, -4, ZT + 36) * Box(2.4, 44, 22) * 0 if False else blk
for sx in (-1, 1):
    for (yy, ww) in ((-18, 13), (4, 13)):
        blk = blk - Pos(sx * 17.5, yy, ZT + 18) * Box(3.0, ww, 22)
clamshell(asm, "shoulder_block", blk, "x", 0.0, ((-33, 25), (ZT + 1, ZS + 16)), "PA6-CF")

# ======================================================== UPPER ARM + S3 ==========================================================
FR3 = FR((0, 35.5, ZE), (0, -1, 0), (0, 0, -1))
ua = Pos(0, (25.5 + 81.4) / 2, (ZS - 18 + ZE + 18) / 2) * Box(36, 81.4 - 25.5, ZE - ZS + 36)
ua = try_fillet(ua, lambda s: s.edges(), 3.0)
pk3, wc3 = servo_cuts(BIG)
ua = ua - FR3 * pk3 - FR3 * wc3 - FR2 * hex_pocket(BIG)
asm.add("servo_S3_elbow", FR3 * servo_body(BIG), material="PA12")
jbearing("elbow_bearing_6001", BIG, FR3)
jhub("elbow_hub", BIG, FR3)
for sx in (-1, 1):
    for (yy, ww) in ((38, 11), (60, 11)):
        ua = ua - Pos(sx * 17.5, yy, (ZS + 14 + ZE - 36) / 2) * Box(3.0, ww, ZE - 36 - ZS - 14)
ua = ua - Pos(0, 81.4, (ZS + ZE) / 2) * Box(7, 3.0, ZE - ZS - 10)          # cable channel groove on the back face
clamshell(asm, "upper_arm", ua, "x", 0.0, ((25.5, 81.4), (ZS - 18, ZE + 18)), "PETG")

# ======================================================== FOREARM + S4 (wrist pitch) ===============================================
X4 = L3
FR4 = FR((X4, 1.5, ZE), (0, -1, 0), (-1, 0, 0))
fa = Pos(0, 9.25, ZE) * Box(36, 31.5, 36) + Pos((X4 + 12) / 2, 9.25, ZE) * Box(X4 + 12, 31.5, 24)
fa = try_fillet(fa, lambda s: s.edges(), 3.0)
pk4, wc4 = servo_cuts(SMALL)
fa = fa - FR4 * pk4 - FR4 * wc4 - FR3 * hex_pocket(BIG)
asm.add("servo_S4_wrist_pitch", FR4 * servo_body(SMALL), material="PA12")
jbearing("wrist_pitch_bearing_626", SMALL, FR4)
jhub("wrist_pitch_hub", SMALL, FR4)
for sz in (-1, 1):
    for xx in (40, 66, 92):
        fa = fa - Pos(xx, 9.25, ZE + sz * 12) * Box(18, 20, 3.0)
fa = fa - Pos((X4 + 12) / 2, -6.5, ZE) * Box(X4 - 10, 3.0, 8)               # cable channel groove
clamshell(asm, "forearm", fa, "z", ZE, ((-18, X4 + 12), (-6.5, 25)), "PA12-SLS")

# ======================================================== WRIST + S5 (wrist roll) ==================================================
X5, Y5 = 134.0, -24.0
FR5 = FR((X5, Y5, ZE), (1, 0, 0), (0, -1, 0))
wr = Pos((X4 - 16 + X5 + 8) / 2, -26.5, ZE) * Box(X5 + 8 - (X4 - 16), 39, 32)
wr = try_fillet(wr, lambda s: s.edges(), 3.0)
pk5, wc5 = servo_cuts(SMALL)
wr = wr - FR5 * pk5 - FR5 * wc5 - FR4 * hex_pocket(SMALL)
asm.add("servo_S5_wrist_roll", FR5 * servo_body(SMALL), material="PA12")
jbearing("wrist_roll_bearing_626", SMALL, FR5)
jhub("wrist_roll_hub", SMALL, FR5)
clamshell(asm, "wrist", wr, "z", ZE, ((X4 - 16, X5 + 8), (-46, -7)), "PC")

# ======================================================== GRIPPER ==================================================================
XG0 = X5 + 8.5                                  # proximal face of gripper housing
FR7 = FR((160.0, Y5, ZE + 10), (0, 0, 1), (1, 0, 0))
gh = Pos((XG0 + 194) / 2, Y5, ZE - 1) * Box(194 - XG0, 30, 26)
gh = try_fillet(gh, lambda s: s.edges(), 3.0)
pk7, _w = servo_cuts(SMALL)
gh = gh - FR7 * pk7 - FR7 * Cylinder(SMALL["bulge_d"] / 2 + 0.25, 2.0, align=MIN) - FR5 * hex_pocket(SMALL)
XP = 180.0
PIVL, PIVR = (XP, Y5 + 7.5), (XP, Y5 - 7.5)
for (px, py) in (PIVL, PIVR):
    gh = gh - Pos(px, py, ZE + 12 - 8) * Cylinder(1.5, 8, align=MIN)
asm.add("servo_S7_gripper", FR7 * servo_body(SMALL), material="PA12")
clamshell(asm, "gripper_body", gh, "y", Y5, ((XG0, 194), (ZE - 14, ZE + 12)), "ASA", n=4)

ZG = ZE + 12.5
# horn + coupler + fingers (planes: horn/gear z 12.5.., coupler z 16.8..)
A0 = 300.0
HP = (160.0 + 10.0 * math.cos(math.radians(A0)), Y5 + 10.0 * math.sin(math.radians(A0)))
horn = Pos(160.0, Y5, ZG) * Cylinder(6, 3, align=MIN) + stad((160.0, Y5), HP, 3.5, 3, ZG, 1.25)
horn = horn - Pos(160.0, Y5, ZG) * Cylinder(2.0, 3, align=MIN)
asm.add("gripper_horn", horn, material="Al7075-T6")
PLv = (PIVL[0] + 9.5 * math.cos(math.radians(200)), PIVL[1] + 9.5 * math.sin(math.radians(200)))
asm.add("gripper_coupler", stad(HP, PLv, 3.0, 3.0, ZE + 16.8, 1.25), material="Al6061-T6")
asm.add("coupler_pin_horn", Pos(HP[0], HP[1], ZG) * Cylinder(1.25, 7.3, align=MIN), material="SS316")
asm.add("coupler_pin_lever", Pos(PLv[0], PLv[1], ZG) * Cylinder(1.25, 7.3, align=MIN), material="SS316")

def finger(piv, side):
    g = spur_gear(10, 1.5, 4.0, bore=3.0)
    if side < 0:
        g = g.rotate(Axis.Z, 18)
    g = Pos(piv[0], piv[1], ZG) * g
    ang = 12.0 * side
    bar = Pos(piv[0], piv[1], ZG) * Rot(Z=ang) * Pos(21, 0, 0) * Box(42, 6, 4, align=(Align.CENTER, Align.CENTER, Align.MIN))
    hook = Pos(piv[0], piv[1], ZG) * Rot(Z=ang) * Pos(40, -side * 3.0, 0) * Box(7, 8, 4, align=(Align.CENTER, Align.CENTER, Align.MIN))
    f = g + bar + hook
    if side > 0:
        f = f + stad(piv, PLv, 3.0, 4.0, ZG, 1.25)
    f = f - Pos(piv[0], piv[1], ZG) * Cylinder(1.5, 4, align=MIN)
    return try_fillet(f, lambda s: s.edges().filter_by(Axis.Z), 0.8) if False else f

fL, fR = finger(PIVL, +1), finger(PIVR, -1)
asm.add("finger_L", fL, material="Resin-Tough")
asm.add("finger_R", fR, material="Resin-Tough")
for nm, piv in (("L", PIVL), ("R", PIVR)):
    asm.add(f"finger_pin_{nm}", Pos(piv[0], piv[1], ZE + 4) * Cylinder(1.5, 16.0, align=MIN), material="SS316")
for nm, piv, side in (("L", PIVL, 1), ("R", PIVR, -1)):
    pad = Pos(piv[0], piv[1], ZG) * Rot(Z=12.0 * side) * Pos(40, -side * (3.0 + 4.0 + 1.0), 0) * Box(9, 2.0, 4, align=(Align.CENTER, Align.CENTER, Align.MIN)) if False else \
          Pos(piv[0], piv[1], ZG) * Rot(Z=12.0 * side) * Pos(40, -side * 8.0, 0) * Box(7.0, 2.0, 4, align=(Align.CENTER, Align.CENTER, Align.MIN))
    asm.add(f"finger_pad_{nm}", pad, material="Silicone")

result = asm.compound()

def _grp(*prefixes, extra=()):
    return [it["label"] for it in asm.items if any(it["label"].startswith(p) for p in prefixes)] + list(extra)

LINK = {
    "turntable": _grp("servo_S1_horn", "horn_screw_", "block_screw_", "shoulder_block_", "servo_S2_shoulder", "shoulder_bearing"),
    "upper_arm_a": _grp("upper_arm_b", "upper_arm_screw_", "shoulder_hub", "servo_S3_elbow", "elbow_bearing"),
    "forearm_a": _grp("forearm_b", "forearm_screw_", "elbow_hub", "servo_S4_wrist_pitch", "wrist_pitch_bearing"),
    "wrist_a": _grp("wrist_b", "wrist_screw_", "wrist_pitch_hub", "servo_S5_wrist_roll", "wrist_roll_bearing"),
    "gripper_body_a": _grp("gripper_body_b", "gripper_body_screw_", "wrist_roll_hub", "servo_S7_gripper", "finger_pin_"),
    "gripper_horn": ["coupler_pin_horn"], "finger_L": ["finger_pad_L", "coupler_pin_lever"], "finger_R": ["finger_pad_R"],
}
LINK["turntable"] = [l for l in LINK["turntable"] if l != "shoulder_block_a" or True]
RIG = {c: p for p, kids in LINK.items() for c in kids if c != p}
RIG = {k: v for k, v in RIG.items() if k not in ("shoulder_block_a",)} | {"shoulder_block_a": "turntable"}

def _loop_ratio():
    """Finger-L angle per horn angle (deg/deg) of the horn-coupler-lever loop, linearised at neutral by solving the planar 4-bar numerically."""
    C = (160.0, Y5); Lc = math.hypot(PLv[0] - HP[0], PLv[1] - HP[1])
    def phi_of(th):
        ph = (C[0] + 10 * math.cos(math.radians(A0 + th)), C[1] + 10 * math.sin(math.radians(A0 + th)))
        f = lambda p: math.hypot(PIVL[0] + 9.5 * math.cos(math.radians(200 + p)) - ph[0], PIVL[1] + 9.5 * math.sin(math.radians(200 + p)) - ph[1]) - Lc
        p_ = 0.0
        for _ in range(40):
            h = 1e-4
            p_ -= f(p_) / ((f(p_ + h) - f(p_ - h)) / (2 * h))
        return p_
    return (phi_of(1.0) - phi_of(-1.0)) / 2.0
KL = _loop_ratio()
ARM_J = [
    {"name": "yaw", "type": "revolute", "parent": "world", "child": "turntable", "axis": [0, 0, 1], "origin": [0, 0, 0], "range": [-150, 150]},
    {"name": "shoulder", "type": "revolute", "parent": "turntable", "child": "upper_arm_a", "axis": [0, 1, 0], "origin": [0, 0, ZS], "range": [-45, 75]},
    {"name": "elbow", "type": "revolute", "parent": "upper_arm_a", "child": "forearm_a", "axis": [0, 1, 0], "origin": [0, 0, ZE], "range": [-60, 60]},
    {"name": "wrist_pitch", "type": "revolute", "parent": "forearm_a", "child": "wrist_a", "axis": [0, 1, 0], "origin": [X4, 0, ZE], "range": [-70, 70]},
    {"name": "wrist_roll", "type": "revolute", "parent": "wrist_a", "child": "gripper_body_a", "axis": [1, 0, 0], "origin": [0, Y5, ZE], "range": [-170, 170]},
    {"name": "grip", "type": "revolute", "parent": "gripper_body_a", "child": "gripper_horn", "axis": [0, 0, 1], "origin": [160.0, Y5, ZG], "range": [-10, 8]}]
FING = [{"name": "finger_L", "type": "gear" if KL < 0 else "belt", "parent": "gripper_body_a", "child": "finger_L", "axis": [0, 0, 1], "origin": [PIVL[0], PIVL[1], ZG], "ratio": abs(KL), "of": "grip"},
        {"name": "finger_R", "type": "gear", "parent": "gripper_body_a", "child": "finger_R", "axis": [0, 0, 1], "origin": [PIVR[0], PIVR[1], ZG], "teeth": [10, 10], "of": "finger_L"}]
# exported mechanism: serial arm + gripper opening with the linkage ratio linearised (coupler follows the horn; the exact closed loop is MECH_GRIP below)
MECH = {"joints": ARM_J + FING, "drive": {"joint": "shoulder"}, "rigid": {**RIG, "gripper_coupler": "gripper_horn"}}
MECH_GRIP = {"joints": [
    {"name": "grip", "type": "revolute", "parent": "world", "child": "gripper_horn", "axis": [0, 0, 1], "origin": [160.0, Y5, ZG], "range": [-10, 8]},
    {"name": "grip_coupler", "type": "revolute", "parent": "gripper_horn", "child": "gripper_coupler", "axis": [0, 0, 1], "origin": [HP[0], HP[1], ZG], "range": [-170, 170]},
    {"name": "finger_L", "type": "revolute", "parent": "world", "child": "finger_L", "axis": [0, 0, 1], "origin": [PIVL[0], PIVL[1], ZG], "range": [-80, 80]},
    {"name": "finger_R", "type": "gear", "parent": "world", "child": "finger_R", "axis": [0, 0, 1], "origin": [PIVR[0], PIVR[1], ZG], "teeth": [10, 10], "of": "finger_L"}],
    "drive": {"joint": "grip"}, "loops": [{"a": "gripper_coupler", "b": "finger_L", "point": [PLv[0], PLv[1], ZG + 1.0]}],
    "rigid": {"coupler_pin_horn": "gripper_horn", "coupler_pin_lever": "finger_L", "finger_pad_L": "finger_L", "finger_pad_R": "finger_R"}}
CASES = [{"joint": "yaw", "range": [-150, 150], "steps": 6}, {"joint": "shoulder", "range": [-45, 75], "steps": 8},
         {"joint": "elbow", "range": [-60, 60], "steps": 8}, {"joint": "wrist_pitch", "range": [-70, 70], "steps": 6},
         {"joint": "wrist_roll", "range": [-170, 170], "steps": 6}, {"mech": "MECH_GRIP", "joint": "grip", "range": [-10, 8], "steps": 9}]
print("finger_L/horn linkage ratio", round(KL, 3)) if os.environ.get("SHOWPIECE_VERBOSE") else None
