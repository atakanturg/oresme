import json, shutil
from pathlib import Path
from oresme.harness.rules import gate_requirements
from oresme.harness.spec import spec_from_dict
from oresme.harness.validation import validate
from oresme.lab.pipeline import measure_all
from oresme.tools.cad import run_cad_script

LAB = Path("lab")
REF_SCRIPT = """from build123d import *
from bd_warehouse.gear import SpurGear
g1 = SpurGear(module=2, tooth_count=20, pressure_angle=20, thickness=8) - Cylinder(3, 8)
g2 = Pos(60, 0, 0) * Rot(0, 0, 4.5) * SpurGear(module=2, tooth_count=40, pressure_angle=20, thickness=8)
g2 = g2 - Pos(60, 0, 0) * Cylinder(3, 8)
result = Compound([g1, g2])
"""
M = {"centers": [[0, 0], [60, 0]], "teeth": [20, 40], "steps": 12}
ref = run_cad_script(REF_SCRIPT, Path("/tmp/gearref"), 1.24, motion=M)
(LAB / "references" / "gears").mkdir(parents=True, exist_ok=True)
shutil.copy(ref.step_path, LAB / "references" / "gears" / "ref_pair.step")
(LAB / "references" / "gears" / "SOURCE.txt").write_text("Generated with bd_warehouse.gear.SpurGear (module 2, 20T/40T, 20 deg), MIT-licensed library.\n")
m = {x.metric: x.value for x in ref.measurements}
R = lambda i, t, k, c, v, tol=0: {"id": i, "text": t, "metric": k, "comparator": c, "target": float(f"{v:.6g}"), "tolerance": tol}
bx, by, bz = m["bbox_x_mm"], m["bbox_y_mm"], m["bbox_z_mm"]
feats = [{"id": "B1", "x": 22.0, "y": 42.0, "d": 6.0, "tol": 0.3, "axis": "z"}, {"id": "B2", "x": 82.0, "y": 42.0, "d": 6.0, "tol": 0.3, "axis": "z"}]
reqs = [R("R1", "valid solids", "is_valid", "==", 1), R("R2", "exactly two solids (the two gears)", "solid_count", "==", 2),
        R("R3", "overall length", "bbox_x_mm", "==", bx, 0.4), R("R4", "overall width", "bbox_y_mm", "==", by, 0.4), R("R5", "thickness", "bbox_z_mm", "==", bz, 0.3),
        R("R6", "6 mm bore in gear A at the specified position", "feature_B1", "==", 1), R("R7", "6 mm bore in gear B at the specified position", "feature_B2", "==", 1),
        R("R8", "no interference while meshing through a full pitch (<= 1 mm3 at every step)", "max_interference_mm3", "<=", 1.0),
        R("R9", "mass no more than the reference pair", "mass_g", "<=", m["mass_g"] * 1.01)]
spec = {"objective": ("Design a pair of involute spur gears for 3D printing in PLA: module 2 mm, pressure angle 20 degrees, thickness 8 mm each. "
                      "Gear A has 20 teeth and its axis passes through the origin; gear B has 40 teeth and its axis passes through (60, 0, z). Both axes are parallel to Z and both gears "
                      "have a 6 mm central bore. Return ONE build123d Compound containing exactly two solids (gear A, gear B). The pair must mesh: the harness turns gear A through a "
                      "full tooth pitch with gear B turning at the correct ratio and measures overlap between the gears at every step."),
        "material": "PLA", "frame_note": "Z is the gear axis and the print-bed normal. Gear A at the origin, gear B at x = 60 mm. Bore positions are measured from the min-X/min-Y corner of the whole pair.",
        "motion": M, "features": feats, "requirements": reqs}
probe = spec_from_dict(spec)
ms = measure_all(LAB / "references" / "gears" / "ref_pair.step", probe, Path("/tmp/gearscore"))
rep = validate(probe.requirements + gate_requirements(probe), ms)
print("reference passes spec+gates:", rep.all_pass, [(f.requirement.id, f.status, None if not f.measurement else round(f.measurement.value, 4)) for f in rep.failures()])
print({k: round(v, 3) for k, v in {x.metric: x.value for x in ms}.items() if k in ("mass_g", "max_interference_mm3", "min_gap_mm", "wall_thickness_p05_mm", "bbox_x_mm", "bbox_y_mm", "feature_B1", "feature_B2")})
if rep.all_pass:
    task = {"id": "spur-pair-v1", "discipline": "mechanical", "version": 1, "contamination_risk": "low-medium",
            "fairness_note": "Reference generated with the bd_warehouse gear library at the stated parameters; a model that uses the same library would reproduce it. The sweep checks relative tooth phase and profile, not strength.",
            "derivation": {"reference_metrics": {k: round(v, 4) for k, v in m.items()}},
            "reference": {"id": "gears-ref_pair", "name": "bd_warehouse SpurGear pair", "urls": ["https://github.com/gumyr/bd_warehouse"], "files": ["gears/ref_pair.step"]},
            "spec": spec}
    (LAB / "tasks" / "spur-pair-v1").mkdir(parents=True, exist_ok=True)
    (LAB / "tasks" / "spur-pair-v1" / "task.json").write_text(json.dumps(task, indent=1))
