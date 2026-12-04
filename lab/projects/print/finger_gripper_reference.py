"""Hand-authored feasibility reference for finger-gripper-v1 (not a product design).

Run from repository root after installing Oresme: python lab/projects/print/finger_gripper_reference.py
The companion task stays independent of this geometry; see task.json.
"""
from build123d import *

# Palm is the grounded support; finger flexes about a 4 mm pin axis along Y.
# Finger has 4.2 mm bore clearance, a reinforced 10 mm root and a rounded tip.
palm = Pos(7, 0, 1.7) * Box(30, 20, 3.4)
features = []
for y in (-6.0, 6.0):
    features.append(Pos(28, y, 10) * Rot(X=90) * Cylinder(6.5, 2.0))
    # Side webs join the fork to the low palm while staying outside the finger width.
    features.append(Pos(25, y, 3.5) * Box(8, 2, 1.2))
palm = palm.fuse(*features)
for y in (-6.0, 6.0):
    palm = palm - Pos(28, y, 10) * Rot(X=90) * Cylinder(2.3, 3.0)
palm.label = "palm"

finger = (Pos(56, 0, 10) * Box(56, 8, 10)).fuse(
    Pos(28, 0, 10) * Rot(X=90) * Cylinder(6, 8),
    Pos(84, 0, 10) * Rot(X=90) * Cylinder(5, 8))
finger = finger - Pos(28, 0, 10) * Rot(X=90) * Cylinder(2.1, 10)
finger.label = "finger"

# The hinge pin is intentionally purchased hardware, not a printed CAD solid.
result = Compound(children=[palm, finger])

MECH = {
    "joints": [{"name": "flex", "type": "revolute", "parent": "palm", "child": "finger",
                "axis": [0, -1, 0], "origin": [28, 0, 10], "range": [0, 70]}],
    "drive": {"joint": "flex"},
}
