"""Expressive head + 3-DOF neck.  World: +X face, +Y left, +Z up; neck yaw axis at x=XN.
Head: cranium shell (rear), face plate (brow, nose, eye housings), jaw shell on 2 hinge pins, shelf chassis (head_mount) that carries the servos and the
roll tongue.  Eyes (x2): eyeball (front + camera cap), TPU iris, gimbal ring, pitch pin, 2 yaw pins, upper/lower eyelid on lid pins -> 2-DOF eyes + lids.
Neck: base drum (yaw servo bay + bearing cartridge), turret (integral axle in 2x626 cartridge), pitch yoke (pin d8), roll stage (pin d8) with servo bays.
Servo->joint coupling (horns / pushrods / eye linkages) is NOT modelled: servos are enveloped in their bays."""
import math, os, sys, json
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from cxlib import *
from cxlib import SPH

asm = A.Assembly("complex_head_neck")
XN = -10.0
# ---------------------------------------------------------------- head skin
ZC, HH, WD, DP, XO = 12.0, 215.0, 150.0, 190.0, -8.0
WALL = 2.6
secs = O.head_sections(ZC, HH, WD, DP, XO)
outer = O.loft(secs, "z", 2.4, 44)
cav = O.loft(O.shrink(secs, WALL), "z", 2.4, 44)
cav2 = O.loft(O.shrink(secs, WALL + 0.6), "z", 2.4, 44)
shell = outer - cav
Z_LIP, X_SPLIT, X_J0 = 64.0, 30.0, -6.0
BIG = 400.0


def boxr(x0, x1, y0, y1, z0, z1):
    return Pos((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2) * Box(x1 - x0, y1 - y0, z1 - z0)


def front_x(z, y):
    zs = np.array([q[0] for q in secs]); cx = np.array([q[1] for q in secs]); a = np.array([q[3] for q in secs]); b = np.array([q[4] for q in secs])
    cxz, az, bz = np.interp(z, zs, cx), np.interp(z, zs, a), np.interp(z, zs, b)
    return float(cxz + az * (1 - min(abs(y) / bz, 0.999) ** 2.4) ** (1 / 2.4))


# eye placement
ZE, YE = 122.0, 36.0
XE = front_x(ZE, YE) - 21.0
R_EYE = 14.0
HOUS_R, CAV_R = 33.0, 28.0
PIN_D, LPIN_D = 2.4, 2.4
YD = 2.2                      # yaw pins (ring lug is 5.8 mm: 2d <= 4.6)
face_region = boxr(X_SPLIT + 0.3, BIG, -BIG, BIG, Z_LIP + 0.3, 2 * BIG)
jaw_region = boxr(X_J0, BIG, -BIG, BIG, -50, Z_LIP - 0.3)
# ---- jaw hinge geometry
XJ, ZJ, YJ_IN, YJ_OUT = 4.0, 84.0, 50.4, 60.0           # hinge axis at (XJ,*,ZJ), arm y-span, cranium boss from YJ_OUT.. wall
JD = 3.2
JBORE = JD / 2 + CLR
# ---------------------------------------------------------------- face plate
face = shell & face_region
nose = O.capsule((86.0, 0, 116.0), (97.0, 0, 90.0), 7.5, 9.5)
BY = [-68.0, -52.0, -36.0, -18.0, 0.0, 18.0, 36.0, 52.0, 68.0]
brow = None
for k in range(len(BY) - 1):
    y0_, y1_ = BY[k], BY[k + 1]
    zb = lambda y_: 153.0 - 0.06 * abs(y_)
    c_ = O.capsule((front_x(zb(y0_), y0_) - 2.5, y0_, zb(y0_)), (front_x(zb(y1_), y1_) - 2.5, y1_, zb(y1_)), 5.5 - 0.02 * abs(y0_), 5.5 - 0.02 * abs(y1_))
    brow = c_ if brow is None else brow.fuse(c_)
cheek = lambda sg: O.capsule((front_x(96, 38) - 4.0, sg * 38.0, 96.0), (front_x(104, 62) - 3.0, sg * 62.0, 104.0), 7.0, 4.5)
face = face.fuse((nose.fuse(brow).fuse(cheek(1)).fuse(cheek(-1))) & face_region)
cutters = []
for sg in (1, -1):
    C = np.array([XE, sg * YE, ZE])
    hous = Pos(*C) * SPH(HOUS_R)
    hous = hous.fuse(Pos(C[0], C[1], C[2] + 31.5) * Cylinder(5.0, 9.0)).fuse(Pos(C[0], C[1], C[2] - 31.5) * Cylinder(5.0, 9.0))
    hous = hous.fuse(Pos(C[0], C[1] + sg * 30.8, C[2]) * (Rot(X=90) * Cylinder(5.0, 6.4)))          # lid-pin boss on the outer side
    hous = hous.fuse(Pos(C[0], C[1] - sg * 30.8, C[2]) * (Rot(X=90) * Cylinder(5.0, 6.4)))          # inner side
    hous = hous & boxr(X_SPLIT + 0.3, BIG, -BIG, BIG, Z_LIP + 0.3, 2 * BIG)
    face = face.fuse(hous & outer)
    cc = Pos(*C) * SPH(CAV_R)
    cc = cc.fuse(Pos(C[0] + 35, C[1], C[2]) * (Rot(Y=90) * Cylinder(25.0, 70.0)))                 # front opening
    for zz in (1, -1):                                                                              # yaw pin bores (blind from the cavity)
        cc = cc.fuse(Pos(C[0], C[1], C[2] + zz * 31.5) * Cylinder(YD / 2 + CLR, 9.0))
    for yy in (1, -1):
        cc = cc.fuse(Pos(C[0], C[1] + yy * 30.8, C[2]) * (Rot(X=90) * Cylinder(LPIN_D / 2 + CLR, 6.4)))
    cutters.append(cc)
face = face - cutters[0] - cutters[1]
for sg in (1, -1):                                                  # fixed lower lid (shell sector + 2 stays to the housing wall)
    C = np.array([XE, sg * YE, ZE])
    ll = (SPH(24.0) - SPH(22.2)) & boxr(-6, 40, -40, 40, -40, -0.3)
    ll = Rot(Y=14.0) * ll
    for yy in (-12.0, 12.0):
        ll = ll.fuse(boxr(8, 14, yy - 2.5, yy + 2.5, -30.0, -21.5))
    face = face.fuse(Pos(*C) * ll)
face = single(face)
asm.add("face_plate", face, material="PLA")

def skin_y(x, z):
    ln = Pos(x, 0, z) * Box(0.5, 300, 0.5)
    return (cav & ln).bounding_box().max.Y, (outer & ln).bounding_box().max.Y


Y_IN_J, Y_OUT_J = skin_y(XJ, ZJ)
Y_IN_M, Y_OUT_M = skin_y(-14.0, 104.0)
print("skin at hinge", Y_IN_J, Y_OUT_J, "at mic", Y_IN_M, Y_OUT_M)
# ---------------------------------------------------------------- jaw
jaw_outer = outer & jaw_region
jaw = shell & jaw_region
for sg in (1, -1):                       # hinge arms rising inside the cheeks
    y0, y1 = (YJ_IN, YJ_OUT - 1.5) if sg > 0 else (-(YJ_OUT - 1.5), -YJ_IN)
    arm = boxr(XJ - 9, XJ + 9, y0, y1, Z_LIP - 4, ZJ + 9)
    arm = arm.fuse(Pos(XJ, (y0 + y1) / 2, ZJ) * (Rot(X=90) * Cylinder(9.0, y1 - y0)))
    base = boxr(XJ - 11, XJ + 14, min(y0, -66.0) if sg < 0 else y0, 66.0 if sg > 0 else y1, Z_LIP - 22, Z_LIP - 3) & outer   # reaches the skin so the arm is attached
    jaw = jaw.fuse(arm).fuse(base)
    jaw = jaw - Pos(XJ, (y0 + y1) / 2, ZJ) * (Rot(X=90) * Cylinder(JBORE, y1 - y0 + 2))
# teeth/lip ridge (small organic details)
jaw = jaw.fuse(O.capsule((70, -30, Z_LIP - 2.0), (74, 0, Z_LIP - 2.0), 2.2, 2.4)).fuse(O.capsule((74, 0, Z_LIP - 2.0), (70, 30, Z_LIP - 2.0), 2.4, 2.2))
jaw = jaw - boxr(-20, 28, -44, 44, -20, 62)
jaw = single(jaw)
asm.add("jaw", jaw, material="PLA")
for sg in (1, -1):
    y0, y1 = (YJ_IN + 0.2, Y_OUT_J - 2.0) if sg > 0 else (-(Y_OUT_J - 2.0), -(YJ_IN + 0.2))
    asm.add(f"jaw_pin_{'L' if sg > 0 else 'R'}", Pos(XJ, (y0 + y1) / 2, ZJ) * (Rot(X=90) * Cylinder(JD / 2, y1 - y0)), material="Steel-4140")

# ---------------------------------------------------------------- cranium (rear): everything else + hinge bosses, mic pockets, neck opening
cran = shell - boxr(X_SPLIT - 0.3, BIG, -BIG, BIG, Z_LIP - 0.3, 2 * BIG) - boxr(X_J0 - 0.3, BIG, -BIG, BIG, -50, Z_LIP + 0.3)
for sg in (1, -1):
    y0, y1 = (YJ_OUT, Y_OUT_J + 2.0) if sg > 0 else (-(Y_OUT_J + 2.0), -YJ_OUT)
    cran = cran.fuse(Pos(XJ, (y0 + y1) / 2, ZJ) * (Rot(X=90) * Cylinder(8.0, y1 - y0)) & outer)
for sg in (1, -1):                       # hinge-pin bore from the inside (blind, leaves 1.5 mm skin)
    y0, y1 = (YJ_OUT - 6.0, Y_OUT_J - 1.4) if sg > 0 else (-(Y_OUT_J - 1.4), -(YJ_OUT - 6.0))
    cran = cran - Pos(XJ, (y0 + y1) / 2, ZJ) * (Rot(X=90) * Cylinder(JBORE, y1 - y0))
# neck opening in the lower rear skull
cran = cran - boxr(-50, 28, -46, 46, -10, Z_LIP + 2)
# jaw swept volume removed from the cranium (jaw open 0..28 deg about the hinge axis)
JAW_OPEN = 28.0
swept = None
outer_big = O.loft([(q[0], q[1], q[2], q[3] + 0.9, q[4] + 0.9) for q in secs], "z", 2.4, 44)
jfill = (outer_big & jaw_region).fuse(boxr(XJ - 11, XJ + 14, -YJ_OUT, YJ_OUT, Z_LIP - 22, Z_LIP - 3))
for k in range(0, 13):
    ang = (JAW_OPEN + 4.0) * k / 12.0
    rotj = Pos(XJ, 0, ZJ) * (Rot(Y=ang) * (Pos(-XJ, 0, -ZJ) * jfill))
    swept = rotj if swept is None else swept.fuse(rotj)
cran = cran - swept
# mic pockets + sound ports (ear positions) and MEMS mics
for sg in (1, -1):
    ym = Y_OUT_M - 1.0 - 1.6                                           # pocket floor 1 mm below the outer skin, 3.2 deep into the wall
    cran = cran - Pos(-14.0, sg * ym, 104.0) * (Rot(X=90) * Cylinder(5.2, 3.2))
    cran = cran - Pos(-14.0, sg * (Y_OUT_M - 0.5), 104.0) * (Rot(X=90) * Cylinder(0.9, 2.0))
cran = single(cran)
asm.add("cranium_rear", cran, material="PLA")
for sg in (1, -1):
    asm.add(f"mic_{'L' if sg > 0 else 'R'}", Pos(-14.0, sg * (Y_OUT_M - 2.6 - 0.5), 104.0) * (Rot(X=90) * Cylinder(5.0, 2.6)), material="PA12")

# ---------------------------------------------------------------- eyes
def make_eye(sg):
    nm = "L" if sg > 0 else "R"
    C = np.array([XE, sg * YE, ZE])
    at = lambda s: Pos(*C) * s
    # eyeball front half (x > -4) + camera cap (x < -4)
    ball = SPH(R_EYE)
    front = ball & boxr(-4, 30, -30, 30, -30, 30)
    back = ball & boxr(-30, -4.0, -30, 30, -30, 30)
    front = front - (Rot(X=90) * Cylinder(PIN_D / 2 + CLR, 40))
    front = front - (Pos(R_EYE - 0.6, 0, 0) * (Rot(Y=90) * Cylinder(7.0, 2.2)))                      # iris seat
    front = front - (Pos(4.0, 0, 0) * (Rot(Y=90) * Cylinder(3.0, 24)))                              # aperture
    back = back - (Rot(X=90) * Cylinder(PIN_D / 2 + CLR, 40))
    back = back - Pos(-8.2, 0, 0) * Box(8.4, 9.4, 9.4)                                                  # camera pocket, open to the cut plane
    iris = (Pos(R_EYE - 0.3, 0, 0) * (Rot(Y=90) * Cylinder(6.8, 1.9))) & SPH(R_EYE + 0.4)
    iris = iris - (Pos(R_EYE - 0.3, 0, 0) * (Rot(Y=90) * Cylinder(2.0, 4)))
    cam = Pos(-8.2, 0, 0) * Box(7.0, 8.4, 8.4)
    cam = cam.fuse(Pos(-3.7, 0, 0) * (Rot(Y=90) * Cylinder(2.2, 2.0)))
    # gimbal ring in the YZ plane
    ring = (Rot(Y=90) * Cylinder(21.0, 6.0)) - (Rot(Y=90) * Cylinder(15.2, 6.0))
    ring = ring - (Rot(X=90) * Cylinder(PIN_D / 2 + CLR, 60)) - Cylinder(YD / 2 + CLR, 60)
    ring = try_fillet(ring, lambda s: s.edges(), 0.6)
    ring = single(ring)
    ppin = Rot(X=90) * Cylinder(PIN_D / 2, 42.0)
    yaw_t = Pos(0, 0, 25.0) * Cylinder(YD / 2, 21.2)
    yaw_b = Pos(0, 0, -25.0) * Cylinder(YD / 2, 21.2)
    # eyelids: spherical shell sectors about the eye centre; pole grooves for the yaw pins; ears on opposite sides
    sh = SPH(24.0) - SPH(22.2)
    side_u = -sg                                                       # upper lid pivots on the inner side (outer skin is too thin there)
    L_ = sh & boxr(-6, 40, -40, 40, 0.3, 40)
    L_ = L_ - boxr(-30, 30, -2.4, 2.4, 10, 40)                         # pole groove for the top yaw pin
    ear = (Pos(0, side_u * 23.7, 0) * (Rot(X=90) * Cylinder(5.0, 5.4))) & boxr(-8, 8, -40, 40, -1.9, 8)
    arm = Pos(0, side_u * 23.2, 2.0) * Box(8.0, 4.4, 4.0)
    L_ = L_.fuse(ear).fuse(arm)
    L_ = L_ - Pos(0, side_u * 23.7, 0) * (Rot(X=90) * Cylinder(LPIN_D / 2 + CLR, 6.0))
    up = Rot(Y=-40.0) * L_
    lpin_u = Pos(0, side_u * 27.5, 0) * (Rot(X=90) * Cylinder(LPIN_D / 2, 12.6))
    parts = dict(eyeball=front, eyeball_cap=back, iris=iris, camera=cam, ring=ring, pitch_pin=ppin, yaw_pin_top=yaw_t, yaw_pin_bot=yaw_b,
                 upper_lid=single(up), lid_pin_up=lpin_u)
    return nm, C, {k: single(at(v)) if not isinstance(v, type(None)) else v for k, v in parts.items()}


EYES = {}
MAT = dict(eyeball="PLA", eyeball_cap="PLA", iris="TPU", camera="PA12", ring="PETG", pitch_pin="Steel-4140", yaw_pin_top="Steel-4140", yaw_pin_bot="Steel-4140",
           upper_lid="PLA", lid_pin_up="Steel-4140")
for sg in (1, -1):
    nm, C, ps = make_eye(sg)
    EYES[nm] = (C, ps)
    for k, v in ps.items():
        asm.add(f"eye_{nm}_{k}", v, material=MAT[k])

exec(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "design_b.py")).read())
