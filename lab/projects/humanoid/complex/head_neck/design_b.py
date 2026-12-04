# ---- part B of head_neck/design.py: shelf chassis, neck, servos, MECH
def fr_servo(o, wdir, ldir):
    return FR(o, wdir, ldir)            # local x = width dir, z = long dir, y = ldir x wdir = up (output shaft)


MG = dict(w=19.7, l=40.7, h=36.5, ear_l=54.0, ear_t=2.6, ear_y=26.8, boss_d=14.0, boss_h=3.0, shaft_d=5.8, shaft_h=4.0, shaft_dz=10.3)
SG = dict(w=12.4, l=22.8, h=22.7, ear_l=32.5, ear_t=2.5, ear_y=16.0, boss_d=11.0, boss_h=3.0, shaft_d=4.9, shaft_h=5.0, shaft_dz=5.9)
mg_env, sg_env = servo_env(**MG), servo_env(**SG)
ZPT, ZR = -12.0, 80.0                    # pitch axis z, roll axis z
cdP = clevis_dims(64.0, d=8.0)
cdR = clevis_dims(50.0, d=8.0)
REP, RNP = 22.0, 14.0
RER, RNR = 20.0, 13.0
sP, sR = REP + 0.6, RER + 0.6
rhoP, rhoR = math.hypot(sP, RNP), math.hypot(sR, RNR)
FRp = FR((XN, 0, ZPT), (0, 1, 0), (0, 0, 1))        # local x = Y, y = -X
FRr = FR((XN, 0, ZR), (1, 0, 0), (0, 0, 1))         # local x = X, y = +Y

# ------------------------------------------------------------------ base drum (yaw)
BZ0, BZ1 = -100.0, -54.0
base = Pos(XN, 0, (BZ0 + BZ1) / 2) * Cylinder(48.0, BZ1 - BZ0)
base = base.fuse(Pos(XN, 0, BZ0 + 1.5) * Cylinder(60.0, 3.0))
base = base - Pos(XN, 0, (BZ0 - 1 + BZ1 - 4) / 2) * Cylinder(43.0, (BZ1 - 4) - (BZ0 - 1))        # hollow, 4 mm top plate
for k in range(6):                                                                                 # base flange bolt holes
    a = math.radians(60 * k + 30)
    base = base - Pos(XN + 54 * math.cos(a), 54 * math.sin(a), BZ0 + 1.5) * Cylinder(2.7, 4.0)
base = base - Pos(XN, 0, BZ1 - 6.5) * Cylinder(9.5, 13.0)                                         # bearing-cartridge seat (OD 19)
# cable kidney slot (r 19..33, +-100 deg about the rear) through the top plate
slot = (Pos(XN, 0, BZ1 - 2) * Cylinder(33.0, 6.0)) - (Pos(XN, 0, BZ1 - 2) * Cylinder(19.0, 6.0))
slot = slot & (Pos(XN - 40, 0, BZ1 - 2) * Box(80, 90, 6))
base = base - slot
# yaw servo (MG996R) hung from the top plate by 4 posts; shaft passes through a hole
fr_y = FR((XN + 24.0, 10.3, BZ1 - 4.5 - MG["h"]), (1, 0, 0), (0, -1, 0))    # local y = z x x = (0,-1,0)x(1,0,0) = +Z  (shaft up)
yaw_servo = servo_env(**dict(MG, shaft_h=4.3)).moved(fr_y)
base = base - pocket_for(dict(MG, ear_l=54.0)).moved(fr_y)
base = base - Pos(XN + 24.0, 0, BZ1 - 2) * Cylinder(8.0, 4.5)
for sx in (-1, 1):
    for sy in (-1, 1):
        post = Pos(XN + 24.0 + sx * 7.0 * 1.0, 10.3 + sy * 24.0, (BZ1 - 4 + (BZ1 - 4.5 - MG["h"] + MG["ear_y"] + MG["ear_t"]) + 0.3) / 2) * Cylinder(3.2, (BZ1 - 4) - (BZ1 - 4.5 - MG["h"] + MG["ear_y"] + MG["ear_t"]) - 0.3)
        base = base.fuse(post)
base = single(base)
asm.add("neck_base", base, material="PLA")
cart = Pos(XN, 0, BZ1 - 6.25) * (Cylinder(9.5, 12.5) - Cylinder(3.0, 12.5))
asm.add("neck_yaw_cartridge", cart, material="Steel-4140")
asm.add("neck_servo_yaw", yaw_servo, material="PA12")

# ------------------------------------------------------------------ turret (rotates about Z): disc + axle + column with pitch fork
turret = Pos(XN, 0, -41.0) * Cylinder(36.0, 24.0)
turret = turret.fuse(Pos(XN, 0, (-51.0 + -66.0) / 2) * Cylinder(2.8, 15.0))                     # integral axle d=5.6 into the cartridge
col = Pos(XN, 0, (-41 + ZPT + REP + 1) / 2) * Box(2 * REP, 64.0, (ZPT + REP + 1) - (-41.0))
col = try_fillet(col, lambda s: s.edges().filter_by(Axis.Z), 9.0)
turret = turret.fuse(col)
turret = fork_apply(turret, FRp, REP, cdP, rhoP, keep_hx=60.0)
relief = Pos(XN, 0, -53.2 + 3.5) * (Cylinder(29.0, 7.0) - Cylinder(11.0, 7.0))
relief = relief & (Pos(XN + 40, 0, -50) * Box(80, 100, 20))
turret = turret - relief
# pitch servo pocket: shaft toward +X, long axis Y, width along Z
frp_s = FR((XN - 18.5, 0, -37.0), (0, 0, 1), (0, 1, 0))
turret = turret - pocket_for(MG, ear_l=54.0).moved(frp_s)
turret = single(turret)
asm.add("neck_turret", turret, material="PLA")
asm.add("neck_servo_pitch", mg_env.moved(frp_s), material="PA12")

# ------------------------------------------------------------------ pitch stage (child of pitch, fork about X for roll)
stage_z0 = ZPT + sP - 0.4
stage = Pos(XN, 0, (stage_z0 + ZR + RER + 1) / 2) * Box(50.0, 2 * RER, (ZR + RER + 1) - stage_z0)
stage = try_fillet(stage, lambda s: s.edges().filter_by(Axis.Z), 8.0)
stage = stage.fuse(tongue(None, RNP, cdP, sP).moved(FRp))
stage = fork_apply(stage, FRr, RER, cdR, rhoR)
stage = stage - cylx(cdP["bore_r"], -cdP["tt"] / 2 - 1, cdP["tt"] / 2 + 1).moved(FRp)
frs = FR((XN, 0, 11.0), (0, 1, 0), (1, 0, 0))          # roll servo upright: local x = Y (w), z = X (long) -> y = X x Y? => +Z
MGR = dict(MG, ear_l=MG["l"], shaft_h=3.0)
stage = stage - pocket_for(MGR).moved(FR((XN, 0, 11.0), (0, 1, 0), (1, 0, 0)))
stage = single(stage)
asm.add("neck_pitch_stage", stage, material="PLA")
asm.add("neck_servo_roll", servo_env(MG["w"], MG["l"], MG["h"], MG["l"], MG["ear_t"], MG["ear_y"], MG["boss_d"], MG["boss_h"], MG["shaft_d"], 3.0, MG["shaft_dz"]).moved(FR((XN, 0, 11.0), (0, 1, 0), (1, 0, 0))), material="PA12")
asm.add("neck_pin_pitch", pin_solid(FRp, cdP, length=cdP["W"] - 0.6), material="Steel-4140")
asm.add("neck_pin_roll", pin_solid(FRr, cdR, length=cdR["W"] - 0.6), material="Steel-4140")

# ------------------------------------------------------------------ head mount shelf (child of roll) + small servos on it
ZS0, ZS1 = 100.4, 104.4
shelf = (boxr(-54, 16, -64, 64, ZS0, ZS1)) & cav2
shelf = shelf.fuse(tongue(None, RNR, cdR, sR).moved(FRr))
shelf = shelf - cylx(cdR["bore_r"], -cdR["tt"] / 2 - 1, cdR["tt"] / 2 + 1).moved(FRr)
SG_POS = {"jaw": (-30.0, -54.0), "eye_yaw": (-30.0, -18.0), "eye_pitch": (-30.0, 18.0), "lid": (-30.0, 54.0)}
for nm_, (sx_, sy_) in SG_POS.items():
    frs_ = FR((sx_, sy_, ZS1 - 1.0), (-1, 0, 0), (0, 1, 0))      # local x = X (w), z = Y (long), y = z x x = +Z
    shelf = shelf - Pos(0, 0, 0) * (Pos(0, 0, 0) * servo_pocket(SG["w"], SG["l"], 1.2, SG["ear_l"], SG["ear_t"], 0.0, pad=0.3)).moved(frs_)
    asm.add(f"servo_{nm_}", servo_env(**dict(SG, shaft_h=SG["shaft_h"] + 0.1 * list(SG_POS).index(nm_))).moved(frs_), material="PA12")   # distinct shaft lengths keep STEP instances unique
shelf = single(shelf)
asm.add("head_mount", shelf, material="PLA")

# ------------------------------------------------------------------ MECH
MJ, RIG = [], {}
def J_(name, parent, child, axis, origin, rng):
    MJ.append({"name": name, "type": "revolute", "parent": parent, "child": child, "axis": [float(x) for x in axis], "origin": [float(x) for x in origin], "range": list(rng)})
J_("neck_yaw", "neck_yaw_cartridge", "neck_turret", (0, 0, 1), (XN, 0, 0), (-80, 80))
J_("neck_pitch", "neck_turret", "neck_pitch_stage", (0, 1, 0), (XN, 0, ZPT), (-30, 30))
J_("neck_roll", "neck_pitch_stage", "head_mount", (1, 0, 0), (XN, 0, ZR), (-6, 6))
RIG.update({"neck_yaw_cartridge": "neck_base", "neck_servo_yaw": "neck_base", "neck_servo_pitch": "neck_turret", "neck_servo_roll": "neck_pitch_stage",
            "neck_pin_pitch": "neck_pitch_stage", "neck_pin_roll": "head_mount"})
for k in ("cranium_rear", "face_plate", "mic_L", "mic_R", "servo_jaw", "servo_eye_yaw", "servo_eye_pitch", "servo_lid"):
    RIG[k] = "head_mount"
J_("jaw", "cranium_rear", "jaw", (0, 1, 0), (XJ, 0, ZJ), (0, 8))
RIG["jaw_pin_L"] = "jaw"; RIG["jaw_pin_R"] = "jaw"
for nm, (C, ps) in EYES.items():
    sg = 1 if nm == "L" else -1
    p = lambda k: f"eye_{nm}_{k}"
    J_(f"eye_{nm}_yaw", "face_plate", p("ring"), (0, 0, 1), C, (-35, 35))
    J_(f"eye_{nm}_pitch", p("ring"), p("eyeball"), (0, 1, 0), C, (-30, 30))
    J_(f"eye_{nm}_upper_lid", "face_plate", p("upper_lid"), (0, 1, 0), C, (-8, 40))
    RIG.update({p("yaw_pin_top"): p("ring"), p("yaw_pin_bot"): p("ring"), p("pitch_pin"): p("eyeball"), p("eyeball_cap"): p("eyeball"),
                p("iris"): p("eyeball"), p("camera"): p("eyeball"), p("lid_pin_up"): p("upper_lid")})
MECH = {"joints": MJ, "drive": {"joint": "neck_yaw"}, "rigid": RIG}
POSES = {"neutral": {}, "look_left_up": {"neck_yaw": 45, "neck_pitch": -15, "eye_L_yaw": 20, "eye_R_yaw": 20, "eye_L_pitch": -15, "eye_R_pitch": -15},
         "head_tilt": {"neck_roll": 6, "neck_pitch": 15}, "jaw_open": {"jaw": 8}, "blink": {"eye_L_upper_lid": 40, "eye_R_upper_lid": 40},
         "wide_eyes": {"eye_L_upper_lid": -8, "eye_R_upper_lid": -8}, "extremes": {"neck_yaw": 80, "neck_pitch": 30, "neck_roll": 6, "jaw": 8}}
FIXED_MASS_G = {"neck_servo_yaw": 55.0, "neck_servo_pitch": 55.0, "neck_servo_roll": 55.0, "servo_jaw": 9.0, "servo_eye_yaw": 9.0, "servo_eye_pitch": 9.0, "servo_lid": 9.0,
                "neck_yaw_cartridge": 14.0}
result = asm.compound()
OUT = {"constants": dict(XN=XN, ZPT=ZPT, ZR=ZR, XJ=XJ, ZJ=ZJ, XE=XE, YE=YE, ZE=ZE, eye_radius=R_EYE)}
