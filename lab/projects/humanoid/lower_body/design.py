"""Humanoid biped lower-body concept, dimensions in mm (Z up, +X forward).

Each named solid is one kinematic link. Axis housings are visual envelopes,
not selected actuators. Geometry is kept in the zero-angle pose for animation.
"""
from build123d import *

P = globals().get("P", {})
pelvis = Pos(0, 0, 0) * Box(180, 120, 55)
for hip_side in (-1, 1):
    # Lower-corner relief clears the thigh sweep close to the hip pivot.
    pelvis -= Pos(0, hip_side * 55, -28) * Box(80, 60, 22)
pelvis.label = "pelvis"
parts = [pelvis]
links = [{"name": "pelvis", "mass_g": 900, "length_mm": 0}]
joints = []
for side_name, sy in (("left", 1), ("right", -1)):
    hip_y = sy * 55
    names = [f"{side_name}_{s}" for s in ("hip_yaw", "hip_roll", "thigh", "shin", "ankle_pitch", "foot")]
    # Joint center positions are consistent with the robot.json chain.
    solids = [
        Pos(0, hip_y, -15) * Rot(X=90) * Cylinder(17, 30) + Pos(0, hip_y, -15) * Box(36, 38, 26),
        Pos(0, hip_y, -15) * Box(46, 34, 20),
        Pos(0, hip_y, -110) * Box(58, 54, 150),
        Pos(0, hip_y, -282.5) * Box(48, 46, 145),
        Pos(0, hip_y, -380) * Box(52, 44, 30),
        Pos(22, hip_y, -414) * Box(155, 78, 26),
    ]
    # Hollow the main printed link envelopes without compromising the joint bosses.
    solids[2] -= Pos(0, hip_y, -111) * Box(42, 38, 132)
    solids[3] -= Pos(0, hip_y, -283) * Box(34, 30, 127)
    for name, shape in zip(names, solids):
        shape.label = name
        parts.append(shape)
    parent = "pelvis"
    origins = [[0, hip_y, -15], [0, 0, 0], [0, 0, 0], [0, 0, -190], [0, 0, -185], [0, 0, 0]]
    axes = [[0, 0, 1], [1, 0, 0], [0, 1, 0], [0, 1, 0], [0, 1, 0], [1, 0, 0]]
    ranges = [[-45, 45], [-30, 30], [-60, 100], [0, 125], [-50, 45], [-25, 25]]
    for i, name in enumerate(names):
        joints.append({"name": f"{side_name}_{('hip_yaw','hip_roll','hip_pitch','knee_pitch','ankle_pitch','ankle_roll')[i]}",
                       "type": "revolute", "parent": parent, "child": name, "axis": axes[i],
                       "origin_xyz_mm": origins[i], "lower": ranges[i][0], "upper": ranges[i][1],
                       "velocity": 40 if i < 4 else 35, "motor": {"id": "assumed_25kgcm_servo"}})
        parent = name

result = Compound(children=parts)
MECH = {"joints": [{"name": j["name"], "type": j["type"], "parent": j["parent"], "child": j["child"],
                    "axis": j["axis"], "origin": j["origin_xyz_mm"],
                    "range": [j["lower"], j["upper"]]} for j in joints]}
