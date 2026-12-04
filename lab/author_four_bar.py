"""four-bar-v1: planar crank-rocker with spec-fixed ground pivots A=(0,0), D=(100,0). Reference (hand-authored, analytic: ground 100, crank 35,
coupler 90, rocker 80) swings the rocker 53.94 deg with minimum transmission angle 44.48 deg (cosine-law closed forms). Run: python lab/author_four_bar.py"""
import json, math, shutil
from pathlib import Path
from oresme.harness.rules import gate_requirements
from oresme.harness.validation import validate
from oresme.lab.pipeline import load_task, measure_all
from oresme.tools.cad import run_cad_script

LAB = Path("lab"); TID = "four-bar-v1"
REF = 'from build123d import *\nimport math\nr0, r1, r2, r3 = 100.0, 35.0, 90.0, 80.0      # ground (A-D), crank (A-B), coupler (B-C), rocker (D-C)\nth0 = math.radians(70)\nAx, Ay, Dx, Dy = 0.0, 0.0, r0, 0.0\nBx, By = r1 * math.cos(th0), r1 * math.sin(th0)\n# C: intersection of circle(B, r2) and circle(D, r3), upper branch\ndx, dy = Dx - Bx, Dy - By\nd = math.hypot(dx, dy)\na = (r2**2 - r3**2 + d**2) / (2 * d); h = math.sqrt(r2**2 - a**2)\nCx = Bx + a * dx / d - h * dy / d; Cy = By + a * dy / d + h * dx / d\ndef bar(p, q, z0, t=4.0, w=10.0, hole=2.2):\n    L = math.hypot(q[0]-p[0], q[1]-p[1]); ang = math.degrees(math.atan2(q[1]-p[1], q[0]-p[0]))\n    body = Box(L, w, t) + Pos(-L/2, 0, 0) * Cylinder(w/2, t) + Pos(L/2, 0, 0) * Cylinder(w/2, t)\n    body = body - Pos(-L/2, 0, 0) * Cylinder(hole, t + 1) - Pos(L/2, 0, 0) * Cylinder(hole, t + 1)\n    return Pos((p[0]+q[0])/2, (p[1]+q[1])/2, z0 + t/2) * Rot(0, 0, ang) * body\nA_, B_, C_, D_ = (Ax, Ay), (Bx, By), (Cx, Cy), (Dx, Dy)\nground = Pos(r0/2, 0, -2) * Box(r0 + 40, 60, 4)\nfor (x, y) in ((Ax, Ay), (Dx, Dy)):\n    ground = ground - Pos(x, y, -2) * Cylinder(2.1, 4)\ncrank = bar(A_, B_, 0.5); rocker = bar(D_, C_, 0.5); coupler = bar(B_, C_, 5.0)\npins = [Pos(A_[0], A_[1], 0.75) * Cylinder(2.0, 7.5), Pos(B_[0], B_[1], 4.75) * Cylinder(2.0, 8.5), Pos(C_[0], C_[1], 4.75) * Cylinder(2.0, 8.5), Pos(D_[0], D_[1], 0.75) * Cylinder(2.0, 7.5)]\nasm = A.Assembly("fourbar")\nasm.add("ground", ground, material="PETG"); asm.add("crank", crank, material="PETG"); asm.add("coupler", coupler, material="PETG"); asm.add("rocker", rocker, material="PETG")\nfor n, p in zip("ABCD", pins):\n    asm.add(f"pin_{n}", p, material="steel (assumed)", standard="pin 4 mm (assumed)")\nresult = asm.compound()\nMECH = {"joints": [\n    {"name": "crank", "type": "revolute", "parent": "ground", "child": "crank", "axis": [0, 0, 1], "origin": [Ax, Ay, 0]},\n    {"name": "coupler", "type": "revolute", "parent": "crank", "child": "coupler", "axis": [0, 0, 1], "origin": [Bx, By, 0]},\n    {"name": "rocker", "type": "revolute", "parent": "ground", "child": "rocker", "axis": [0, 0, 1], "origin": [Dx, Dy, 0]}],\n    "drive": {"joint": "crank"}, "loops": [{"a": "coupler", "b": "rocker", "point": [Cx, Cy, 0]}],\n    "rigid": {"pin_A": "ground", "pin_D": "ground", "pin_B": "crank", "pin_C": "rocker"}}\n'
r0, r1, r2, r3 = 100.0, 35.0, 90.0, 80.0
f = lambda d: math.degrees(math.acos((r3**2 + r0**2 - d**2) / (2 * r3 * r0)))
swing = f(r2 - r1) - f(r2 + r1)
mu_min = math.degrees(math.acos((r2**2 + r3**2 - (r0 - r1)**2) / (2 * r2 * r3)))
print("analytic swing %.3f min transmission %.3f" % (swing, mu_min))
ref = run_cad_script(REF, Path("/tmp/fbar_ref"), 1.27)
(LAB / "references" / "four_bar").mkdir(parents=True, exist_ok=True)
shutil.copy(ref.step_path, LAB / "references" / "four_bar" / "ref_four_bar.step")
shutil.copy(ref.step_path.with_name("mech.json"), LAB / "references" / "four_bar" / "mech.json")
(LAB / "references" / "four_bar" / "SOURCE.txt").write_text("Hand-authored by the Oresme authors (build123d). Not a professional design.\n")
m = {x.metric: x.value for x in ref.measurements}
R = lambda i, t, k, c, v, tol=0: {"id": i, "text": t, "metric": k, "comparator": c, "target": float(f"{v:.6g}"), "tolerance": tol}
reqs = [R("R1", "valid solids", "is_valid", "==", 1),
        R("R2", "no static overlap between parts", "asm_interference_mm3", "<=", 0.5),
        R("R3", "rocker swings at least 50 degrees while the crank turns 360", "output_angle_range_deg@M1", ">=", 50.0),
        R("R4", "transmission angle stays above 40 degrees", "min_transmission_angle_deg@M1", ">=", 40.0),
        R("R5", "crank turns fully: the loop closes at every crank angle", "closure_feasible_fraction@M1", "==", 1.0, 1e-6),
        R("R6", "no singular / locking pose", "singularity_flag@M1", "==", 0.0, 1e-6),
        R("R7", "links never interfere during the sweep", "motion_max_interference_mm3@M1", "<=", 0.5),
        R("R8", "ground pivots at the specified positions", "mech_pivot_error_mm@M1", "<=", 0.05),
        R("R9", "joint axes sit on the link geometry", "mech_anchor_error_mm@M1", "<=", 4.0),
        R("R10", "swept envelope width <= 170 mm", "motion_envelope_x_mm@M1", "<=", 170.0),
        R("R11", "swept envelope depth <= 150 mm", "motion_envelope_y_mm@M1", "<=", 150.0),
        R("R12", "mass no more than 1.5x the reference", "mass_g", "<=", m["mass_g"] * 1.5)]
spec = {"objective": ("Design a planar four-bar crank-rocker linkage in PETG as ONE build123d Compound of labelled solids: 'ground' (a base plate), 'crank', 'coupler', 'rocker' and any pin "
                      "hardware (pins labelled pin_*). Ground pivots are fixed: crank axis through (0,0) and rocker axis through (100,0), both along Z. Declare MECH with three revolute joints named "
                      "'crank' (parent ground, child crank, origin (0,0,0)), 'coupler' (parent crank, child coupler, origin at the crank-coupler pin) and 'rocker' (parent ground, child rocker, origin (100,0,0)), "
                      "drive {'joint':'crank'}, and ONE loop {'a':'coupler','b':'rocker','point':[x,y,z]} at the coupler-rocker pin, with the CAD modelled in a closed pose. Stack the links in Z "
                      "so they never collide (e.g. coupler above crank and rocker). The crank must turn a full 360 degrees; the output rocker must swing at least 50 degrees with transmission angle above 40 degrees. "
                      "Use mechanism_check M1."),
        "material": "PETG", "frame_note": "Z up, mechanism in the XY plane, ground plate below the links.",
        "motion_cases": [{"id": "M1", "joint": "crank", "output": "rocker", "range": [0, 360], "steps": 12, "tol_mm3": 0.5,
                          "pivots": {"crank": [0, 0, 0], "rocker": [100, 0, 0]}}], "requirements": reqs}
(LAB / "tasks" / TID).mkdir(parents=True, exist_ok=True)
task = {"id": TID, "discipline": "mechanical", "version": 1, "contamination_risk": "low",
        "fairness_note": "Reference is hand-authored; linkage figures are closed-form (cosine law) and cross-checked against the numeric loop solve.",
        "derivation": {"analytic_swing_deg": round(swing, 3), "analytic_min_transmission_deg": round(mu_min, 3), "reference_metrics": {k: round(v, 4) for k, v in m.items() if "@" not in k}},
        "reference": {"id": "four-bar-ref", "name": "hand-authored crank-rocker", "urls": [], "files": ["four_bar/ref_four_bar.step"]},
        "spec": spec}
(LAB / "tasks" / TID / "task.json").write_text(json.dumps(task, indent=1))
t = load_task(TID)
ms = measure_all(LAB / "references" / "four_bar" / "ref_four_bar.step", t.spec, Path("/tmp/fbar_score"))
rep = validate(t.spec.requirements + gate_requirements(t.spec), ms)
print("reference passes:", rep.all_pass, [(f.requirement.id, f.status, None if not f.measurement else round(f.measurement.value, 3)) for f in rep.failures()])
print({x.metric: round(x.value, 3) for x in ms if x.metric.endswith("@M1")})
