"""3-DOF waist / spine: yaw on a ball slewing ring (outer race, inner race, 24 balls; 62 mm cable bore), then pitch (pin d8 in a fork) and roll (pin d8) cross hinges.
World: z up, x forward; pelvis top face at z=0.  Servo bays hold MG996R envelopes (horn / pushrod coupling NOT modelled).
Cable pass-through: 62 mm slewing-ring bore -> 30 mm tower bore -> side exit windows in the cradle and torso mount (service loop across the roll hinge, not modelled)."""
import math, os, sys, json
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from cxlib import *
from cxlib import SPH
from build123d import Torus

asm = A.Assembly("complex_waist")
MG = dict(w=19.7, l=40.7, h=36.5, ear_l=54.0, ear_t=2.6, ear_y=26.8, boss_d=14.0, boss_h=3.0, shaft_d=5.8, shaft_h=4.0, shaft_dz=10.3)


def boxr(x0, x1, y0, y1, z0, z1):
    return Pos((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2) * Box(x1 - x0, y1 - y0, z1 - z0)


# ---------------------------------------------------------------- pelvis base (hollow organic shell, top plate z=0)
pel = O.loft([(-40, 0, 0, 52, 78), (-22, 0, 0, 56, 84), (-6, 0, 0, 54, 82), (0, 0, 0, 52, 80)], "z", 3.0, 44)
pel = pel & boxr(-80, 80, -120, 120, -40, 0)
cavp = O.loft([(-37.4, 0, 0, 49, 75), (-22, 0, 0, 53, 81), (-6, 0, 0, 51, 79), (-3.0, 0, 0, 50, 78)], "z", 3.0, 44)
pel = pel - cavp
pel = pel - Cylinder(36.0, 10.0)                                      # bearing bore through the top plate (cable pass)
for k in range(6):
    a = math.radians(60 * k + 30)
    pel = pel - Pos(53 * math.cos(a), 53 * math.sin(a), -3) * Cylinder(1.7, 6.0)
# yaw servo bay in the plate (beyond the ring) : shaft up
MGW = dict(MG, l=40.7, ear_l=40.7, shaft_h=4.0)
pel = pel - pocket_for(MGW).moved(FR((0, 69.0, -36.4), (0, 1, 0), (1, 0, 0)))
pel = single(pel)
asm.add("pelvis_base", pel, material="PLA")
asm.add("waist_servo_yaw", servo_env(MG["w"], 40.7, MG["h"], 40.7, MG["ear_t"], MG["ear_y"], MG["boss_d"], MG["boss_h"], MG["shaft_d"], 4.0, MG["shaft_dz"]).moved(FR((0, 69.0, -36.4), (0, 1, 0), (1, 0, 0))), material="PA12")

# ---------------------------------------------------------------- slewing ring: outer race, inner race, 24 balls
RB, RG = 44.0, 3.15
outer_r = Pos(0, 0, 7.0) * (Cylinder(59.0, 14.0) - Cylinder(47.0, 14.0))
outer_r = outer_r - Pos(0, 0, 7.0) * Torus(RB, RG)
for k in range(6):
    a = math.radians(60 * k + 30)
    outer_r = outer_r - Pos(53 * math.cos(a), 53 * math.sin(a), 7.0) * Cylinder(1.7, 14.0)
outer_r = single(outer_r)
inner_r = Pos(0, 0, 7.0) * (Cylinder(41.0, 14.0) - Cylinder(31.0, 14.0))
inner_r = inner_r - Pos(0, 0, 7.0) * Torus(RB, RG)
for k in range(8):
    a = math.radians(45 * k + 22.5)
    inner_r = inner_r - Pos(36 * math.cos(a), 36 * math.sin(a), 7.0) * Cylinder(1.5, 14.0)
inner_r = single(inner_r)
asm.add("waist_outer_race", outer_r, material="Steel-4140")
asm.add("waist_inner_race", inner_r, material="Steel-4140")
for k in range(24):
    a = 2 * math.pi * k / 24
    asm.add(f"waist_ball_{k + 1}", Pos(RB * math.cos(a), RB * math.sin(a), 7.0) * SPH(3.0), material="Steel-4140")

# ---------------------------------------------------------------- yaw turntable + tower with pitch fork
ZP_ = 66.0
REP, RNP = 24.0, 16.0
sP = REP + 0.6
cdP = clevis_dims(84.0, d=8.0)
rhoP = math.hypot(sP, RNP)
FRp = FR((0, 0, ZP_), (0, 1, 0), (0, 0, 1))                  # local x = Y, y = -X
disc = Pos(0, 0, 17.4) * Cylinder(52.0, 6.0)
tower = O.loft([(19.0, 0, 0, 24.0, 44.0), (34.0, 0, 0, 23.0, 40.0), (ZP_ - 12, 0, 0, 24.0, 42.0), (ZP_ + REP + 1, 0, 0, 24.0, 42.0)], "z", 3.6, 44)
tw = disc.fuse(tower)
tw = fork_apply(tw, FRp, REP, cdP, rhoP, keep_hx=80.0)
tw = tw - Pos(0, 0, 18.0) * Cylinder(31.0, 12.0)                                     # bearing bore continues
tw = tw - Pos(0, 0, (14.0 + ZP_ - rhoP - 2.0) / 2) * Cylinder(15.0, ZP_ - rhoP - 2.0 - 14.0)    # 30 mm cable bore through the tower base
for k in range(8):
    a = math.radians(45 * k + 22.5)
    tw = tw - Pos(36 * math.cos(a), 36 * math.sin(a), 17.4) * Cylinder(1.7, 6.0)
tw = tw - pocket_for(MGW).moved(FR((0, 28.0, 20.6), (0, 1, 0), (1, 0, 0)))
tw = single(tw)
asm.add("yaw_turntable", tw, material="PLA")
asm.add("waist_servo_pitch", servo_env(MG["w"], 40.7, MG["h"], 40.7, MG["ear_t"], MG["ear_y"], MG["boss_d"], MG["boss_h"], MG["shaft_d"], 4.0, MG["shaft_dz"]).moved(FR((0, 28.0, 20.6), (0, 1, 0), (1, 0, 0))), material="PA12")
asm.add("waist_pin_pitch", pin_solid(FRp, cdP, length=cdP["W"] - 0.6), material="Steel-4140")

# ---------------------------------------------------------------- pitch cradle with roll fork
RER, RNR = 24.0, 15.0
sR = RER + 0.6
cdR = clevis_dims(76.0, d=8.0)
rhoR = math.hypot(sR, RNR)
z0c = ZP_ + sP - 0.4
ZR = z0c + 0.4 + 30.0 + 26.0
FRr = FR((0, 0, ZR), (1, 0, 0), (0, 0, 1))
cr = O.loft([(z0c, 0, 0, 38.0, 24.0), (z0c + 22, 0, 0, 34.0, 22.2), (ZR - 10, 0, 0, 38.0, 24.0), (ZR + RER + 1, 0, 0, 38.0, 24.0)], "z", 3.4, 44)
cr = cr.fuse(tongue(None, RNP, cdP, sP).moved(FRp))
cr = fork_apply(cr, FRr, RER, cdR, rhoR)
cr = cr - cylx(cdP["bore_r"], -cdP["tt"] / 2 - 1, cdP["tt"] / 2 + 1).moved(FRp)
cr = cr - pocket_for(MGW).moved(FR((-23.0, 0, z0c + 4.0), (-1, 0, 0), (0, 1, 0)))
cr = cr - boxr(30, 40, -9, 9, z0c + 10, z0c + 28)                                    # cable exit window (front)
cr = cr - (Pos(10.0, 0, z0c + 38.0) * (Rot(X=90) * Cylinder(6.0, 60.0)))           # round lightening port through the cradle (y)
cr = single(cr)
asm.add("pitch_cradle", cr, material="PLA")
asm.add("waist_servo_roll", servo_env(MG["w"], 40.7, MG["h"], 40.7, MG["ear_t"], MG["ear_y"], MG["boss_d"], MG["boss_h"], MG["shaft_d"], 4.0, MG["shaft_dz"]).moved(FR((-23.0, 0, z0c + 4.0), (-1, 0, 0), (0, 1, 0))), material="PA12")
asm.add("waist_pin_roll", pin_solid(FRr, cdR, length=cdR["W"] - 0.6), material="Steel-4140")

# ---------------------------------------------------------------- torso mount plate on the roll tongue
tm = boxr(-48, 48, -65, 65, ZR + sR + 2.0, ZR + sR + 8.0)
tm = try_fillet(tm, lambda s: s.edges().filter_by(Axis.Z), 14.0)
neck = tongue(None, RNR, cdR, sR + 3.0).moved(FRr)
tm = tm.fuse(neck)
tm = tm.fuse(boxr(-8, 8, -30, 30, ZR + sR - 6, ZR + sR + 4) & boxr(-20, 20, -40, 40, ZR + 5, ZR + sR + 6))     # gusset
tm = tm - cylx(cdR["bore_r"], -cdR["tt"] / 2 - 1, cdR["tt"] / 2 + 1).moved(FRr)
for sx in (-36, 0, 36):
    for sy in (-52, 52):
        tm = tm - Pos(sx, sy, ZR + sR + 5) * Cylinder(2.2, 8.0)
for sy in (-34, 34):                                                                 # lightening slots
    sl_ = Pos(-14, sy, ZR + sR + 5) * Box(40, 14, 8.0)
    sl_ = try_fillet(sl_, lambda q: q.edges().filter_by(Axis.Z), 6.9)
    tm = tm - sl_
for sy in (-1, 1):                                                                   # under-plate ribs
    tm = tm.fuse(boxr(-30, 30, sy * 44 - 1.5, sy * 44 + 1.5, ZR + sR - 7, ZR + sR + 2.0))
tm = tm - boxr(20, 44, -9, 9, ZR + sR + 1, ZR + sR + 9)                          # cable window into the torso
tm = single(tm)
asm.add("torso_mount", tm, material="PLA")

# ---------------------------------------------------------------- MECH
J = [{"name": "waist_yaw", "type": "revolute", "parent": "waist_outer_race", "child": "waist_inner_race", "axis": [0, 0, 1], "origin": [0, 0, 0], "range": [-60, 60]},
     {"name": "waist_pitch", "type": "revolute", "parent": "yaw_turntable", "child": "pitch_cradle", "axis": [0, 1, 0], "origin": [0, 0, ZP_], "range": [-25, 40]},
     {"name": "waist_roll", "type": "revolute", "parent": "pitch_cradle", "child": "torso_mount", "axis": [1, 0, 0], "origin": [0, 0, ZR], "range": [-22, 22]}]
RIG = {"yaw_turntable": "waist_inner_race", "waist_servo_pitch": "yaw_turntable", "waist_pin_pitch": "pitch_cradle", "waist_servo_roll": "pitch_cradle",
       "waist_pin_roll": "torso_mount", "waist_outer_race": "pelvis_base", "waist_servo_yaw": "pelvis_base"}
for k in range(24):
    RIG[f"waist_ball_{k + 1}"] = "waist_inner_race"
MECH = {"joints": J, "drive": {"joint": "waist_pitch"}, "rigid": RIG}
POSES = {"neutral": {}, "bow_30": {"waist_pitch": 30}, "lean_back_20": {"waist_pitch": -20}, "twist_50": {"waist_yaw": 50}, "side_bend_20": {"waist_roll": 20},
         "combined": {"waist_yaw": 40, "waist_pitch": 25, "waist_roll": -15}}
FIXED_MASS_G = {"waist_servo_yaw": 55.0, "waist_servo_pitch": 55.0, "waist_servo_roll": 55.0}
result = asm.compound()
OUT = {"constants": dict(ZP=ZP_, ZR=ZR, ring_od=118, ring_bore=62, balls=24, ball_d=6.0, cable_bore_mm=[62, 30])}
