"""Early humanoid 4-axis arm concept geometry (mm; Z up; right arm +X).

Optional pose parameters (degrees): shoulder_yaw_deg, shoulder_pitch_deg,
elbow_pitch_deg, wrist_pitch_deg. This is not a production design.
"""
from build123d import *

P = globals().get("P", {})
def pval(name): return float(P.get(name, 0.0))

# Joint centers: yaw at (78,-16,345), pitch offset +30 mm, elbow +150 mm,
# wrist +128 mm. Small clearance-fit journals are geometric placeholders for
# bearings/pins; no hardware tolerances or strength are asserted.
YAW = Vector(78, -16, 345)
QY = pval("shoulder_yaw_deg")
QP = pval("shoulder_pitch_deg")
QE = pval("elbow_pitch_deg")
QW = pval("wrist_pitch_deg")
RZ, RSP, REL, RWP = Rot(Z=QY), Rot(Y=QP), Rot(Y=QE), Rot(Y=QW)

def y_cylinder(radius, length):
    return Rot(X=90) * Cylinder(radius, length)

def z_annulus(outer, inner, thickness):
    return Cylinder(outer, thickness) - Cylinder(inner, thickness + 1.0)

def yoke(back_web=True):
    """Fork cheeks at y=±12 with 8.8 mm bores and a rear web; local pivot 0."""
    s = Pos(-14, 0, 0) * Box(12, 32, 34) if back_web else None
    for side in (-1, 1):
        cheek = Pos(0, side*12, 0) * Box(24, 4, 32)
        cheek -= Pos(0, side*12, 0) * y_cylinder(4.4, 6)
        s = cheek if s is None else s.fuse(cheek)
    return s

def rotor_link(length, beam_width=16, beam_height=20):
    """A 8 mm journal through the fork plus a narrow neck and arm beam."""
    journal = y_cylinder(4.0, 34)
    neck = Pos(9, 0, 0) * Box(16, 8, 8)               # x=1..17; overlaps journal and beam
    beam_len = max(1.0, length-16)
    beam = Pos(16 + beam_len/2, 0, 0) * Box(beam_len, beam_width, beam_height)
    return journal.fuse(neck, beam)

# Humanoid torso mounting plate with a two-ear yaw bearing fork. Ears are
# separated along Z and have 10.8 mm clearance bores for a 10 mm yaw journal.
plate = Pos(0, 0, 230) * Box(170, 4, 280)
# Lower-right relief lets the folded arm pass the torso plate on the fixed
# coordinated path. It is a nominal envelope cut, not a strength-checked feature.
plate -= Pos(63, 0, 140) * Box(46, 10, 100)
fork = None
for zoff in (-12, 12):
    ear = Pos(0, 0, zoff) * z_annulus(18, 5.4, 4)
    ear = Pos(YAW) * ear
    fork = ear if fork is None else fork.fuse(ear)
# Two short webs tie the ears into the plate at the outside edge, away from the
# rotating journal. They are fused into the torso mount itself.
webs = [Pos(69, -4, 333) * Box(8, 8, 4), Pos(69, -4, 357) * Box(8, 8, 4)]
torso_mount = plate.fuse(fork, *webs)
torso_mount.label = "torso_mount"

# Yaw rotor and 30 mm offset fork for shoulder pitch. The axle passes through
# the torso ear holes with 0.4 mm radial clearance.
yaw_local = Cylinder(5.0, 30).fuse(
    Pos(12.5, 0, 0) * Box(27, 14, 14),
    Pos(45, 0, 0) * yoke())
shoulder_yaw = Pos(YAW) * RZ * yaw_local
shoulder_yaw.label = "shoulder_yaw"

# Shoulder pitch child: journal, 150 mm upper-arm beam, elbow-pitch stator fork.
upper_local = rotor_link(134).fuse(Pos(150, 0, 0) * yoke())
upper_arm = Pos(YAW) * RZ * Pos(45, 0, 0) * RSP * upper_local
upper_arm.label = "upper_arm"

# Elbow child forearm: 128 mm pivot spacing. The outer end includes the wrist
# rotor journal; its housing/fork is a separate rigid component below.
forearm_local = rotor_link(112, beam_width=12, beam_height=16)
forearm = Pos(YAW) * RZ * Pos(45, 0, 0) * RSP * Pos(150, 0, 0) * REL * forearm_local
forearm.label = "forearm"

# Wrist actuator fork is bolted to the forearm. The end web touches the beam at
# x=112; cheek bores clear the hand's journal. It follows forearm rigidly.
wrist_yoke = yoke(back_web=False)
wrist_webs = [Pos(-13, 0, z) * Box(6, 24, 4) for z in (-12, 12)]
wrist_local = wrist_yoke.fuse(*wrist_webs)
wrist = Pos(YAW) * RZ * Pos(45, 0, 0) * RSP * Pos(150, 0, 0) * REL * Pos(128, 0, 0) * wrist_local
wrist.label = "wrist"

# Wrist output link carries a tool flange. Flange starts beyond the fork cheeks.
hand_local = y_cylinder(4.0, 34).fuse(
    Pos(9, 0, 0) * Box(16, 8, 8),
    Pos(16, 0, 0) * Box(14, 16, 16),
    Pos(30, 0, 0) * Box(20, 16, 16),
    Pos(42, 0, 0) * Box(8, 52, 40))
for y in (-12, 12):
    for z in (-12, 12):
        hand_local -= Pos(42, y, z) * Rot(Y=90) * Cylinder(2.1, 10)
hand = Pos(YAW) * RZ * Pos(45, 0, 0) * RSP * Pos(150, 0, 0) * REL * Pos(128, 0, 0) * RWP * hand_local
hand.label = "hand"

result = Compound(children=[torso_mount, shoulder_yaw, upper_arm, forearm, wrist, hand])

MECH = {
    "joints": [
        {"name":"shoulder_yaw", "type":"revolute", "parent":"torso_mount", "child":"shoulder_yaw", "axis":[0,0,1], "origin":list(YAW), "range":[-55,55]},
        {"name":"shoulder_pitch", "type":"revolute", "parent":"shoulder_yaw", "child":"upper_arm", "axis":[0,1,0], "origin":[123,-16,345], "range":[-45,90]},
        {"name":"elbow_pitch", "type":"revolute", "parent":"upper_arm", "child":"forearm", "axis":[0,1,0], "origin":[273,-16,345], "range":[0,135]},
        {"name":"wrist_pitch", "type":"revolute", "parent":"forearm", "child":"hand", "axis":[0,1,0], "origin":[401,-16,345], "range":[-70,70]},
    ],
    "rigid": {"wrist":"forearm"},
    "drive": {"joint":"shoulder_yaw", "speed_rpm":6},
}
