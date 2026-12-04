"""arm2dof-v1: 2-DOF planar printable arm in a vertical plane (shoulder, elbow; axes along Y). Parts 'base' (PETG), 'upperarm' (PETG), 'forearm' (PLA).
MOTION (both joints swept through spec ranges, no interference) + ROBOT POSE (reach, payload torque at full extension) + ACTUATOR (smart-servo family sizing,
margin >= 1.5) + FEA (arm deflection under payload, bonded multi-material mesh) + MASS + watertight print mesh. Reference is hand-authored (NOT a professional design).
Run from the repo root: python lab/author_arm2dof.py [--probe]"""
import json, shutil, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from oresme.harness.rules import gate_requirements
from oresme.harness.spec import spec_from_dict
from oresme.harness.validation import validate
from oresme.lab.pipeline import load_task, measure_all
from oresme.tools.cad import run_cad_script
from _tighten import tighten

LAB = Path("lab"); TID = "arm2dof-v1"; TD = LAB / "tasks" / TID; RD = LAB / "references" / "arm2dof"
TD.mkdir(parents=True, exist_ok=True); RD.mkdir(parents=True, exist_ok=True)
L1, L2 = 112.0, 142.0          # reference link lengths (full extension 254 mm)
REF = f"""from build123d import *
L1, L2, T, Hh = {L1}, {L2}, 10.0, 20.0
def bar(x0, x1, y0, bore_x):                                # slot-shaped link in the XZ plane, thickness T along Y from y0; blind press-fit bore r 4.5 from its -Y face
    b = Pos((x0 + x1) / 2, y0 + T / 2, 0) * Box(x1 - x0, T, Hh)
    for x in (x0, x1):
        b = b + Pos(x, y0 + T / 2, 0) * Rot(X=90) * Cylinder(Hh / 2, T)
    return b - Pos(bore_x, y0 + 3.0, 0) * Rot(X=90) * Cylinder(4.5, 6.0)
base = Pos(0, -6.2, 0) * Box(50, 12, 80) + Pos(0, -0.25, 0) * Rot(X=90) * Cylinder(5.0, 11.5)      # base y -12.2..-0.2, shoulder pin r5 y -6..5.5
base.label = "base"
upper = bar(0, L1, 0.0, 0.0) + Pos(L1, 9.0, 0) * Rot(X=90) * Cylinder(5.0, 14.0)              # elbow pin y 2..16
upper.label = "upperarm"
fore = bar(L1, L1 + L2, 10.2, L1)
fore.label = "forearm"
result = Compound(children=[base, upper, fore])
MECH = {{"joints": [
  {{"name": "shoulder", "type": "revolute", "parent": "base", "child": "upperarm", "axis": [0, -1, 0], "origin": [0, 0, 0], "range": [-30, 110]}},
  {{"name": "elbow", "type": "revolute", "parent": "upperarm", "child": "forearm", "axis": [0, -1, 0], "origin": [L1, 0, 0], "range": [-10, 150]}}],
  "drive": {{"joint": "shoulder"}}}}
"""
ROBOT = {"name": "arm2dof", "links": [{"name": "base", "mass_g": 1.0, "length_mm": 1.0}, {"name": "upperarm", "mass_g": 20.0, "length_mm": L1}, {"name": "forearm", "mass_g": 25.0, "length_mm": L2}],
         "joints": [{"name": "shoulder", "parent": "base", "child": "upperarm", "type": "revolute", "origin_xyz_mm": [0, 0, 0], "axis": [0, -1, 0], "lower": -30, "upper": 110, "torque_max_nm": 1.4},
                    {"name": "elbow", "parent": "upperarm", "child": "forearm", "type": "revolute", "origin_xyz_mm": [L1, 0, 0], "axis": [0, -1, 0], "lower": -10, "upper": 150, "torque_max_nm": 1.4}],
         "tip": {"link": "forearm", "xyz_mm": [L2, 0, 0]}}
mats = {"base": "PETG", "upperarm": "PETG", "forearm": "PLA"}
ref = run_cad_script(REF, Path("/tmp/arm_ref"), 1.27, part_density={"base": 1.27, "upperarm": 1.27, "forearm": 1.24})
REFSTEP = RD / "ref_arm2dof.step"
shutil.copy(ref.step_path, REFSTEP); shutil.copy(ref.step_path.with_name("mech.json"), RD / "mech.json")
(RD / "robot.json").write_text(json.dumps(ROBOT, indent=1))
(RD / "SOURCE.txt").write_text("Hand-authored by the Oresme authors (build123d). Not a professional design.\n")

LC = {"id": "LC1", "description": "Base underside fixed; 0.25 kg payload (2.45 N) hangs from the outer end of the arm in the extended pose",
      "fixed": [{"axis": "z", "side": "min", "tol": 0.3}], "loads": [{"axis": "x", "side": "max", "tol": 1.0, "force": [0, 0, -2.45]}]}
MS = {"id": "MS", "joint": "shoulder", "range": [-30, 110], "steps": 14, "tol_mm3": 100.0, "pivots": {"shoulder": [0, 0, 0]}}
ME = {"id": "ME", "joint": "elbow", "range": [-10, 150], "steps": 16, "tol_mm3": 100.0}
P1 = {"id": "P1", "payload_kg": 0.25, "reach_mm": 240, "torque_limit_nm": 1.4, "description": "0.25 kg at the tip, worst-case sampled pose reaching >= 240 mm; joint torque limit 1.4 N.m (smart-servo class)"}
A1 = {"id": "A1", "motor": "smart_servo", "load": {"mass_kg": 0.35, "speed_mm_s": 50, "vertical": True, "safety": 1.0, "drive": {"type": "belt", "pulley_radius_mm": 250, "efficiency": 1.0}},
      "description": "shoulder joint holds an equivalent 0.35 kg (payload + arm) at a 250 mm lever; the harness models the lever as a belt drive of radius 250 mm"}
probe = {"objective": "x", "material": "PETG", "materials": mats, "load_cases": [LC], "motion_cases": [MS, ME], "pose_cases": [P1], "actuator_cases": [A1], "supports_allowed": True,
         "requirements": [{"id": "R0", "text": "t", "metric": "mass_g", "comparator": "<=", "target": 1}]}
ms = {m.metric: m.value for m in measure_all(REFSTEP, spec_from_dict(probe), Path("/tmp/arm_probe"))}
keys = ["is_valid", "solid_count", "mass_g", "bbox_x_mm", "bbox_y_mm", "bbox_z_mm", "mesh_watertight", "support_fraction", "printable_orientation_ok", "deflection_mm@LC1", "safety_factor@LC1", "fea_deflection_change_pct@LC1",
        "achieved_range@MS", "motion_max_interference_mm3@MS", "mech_pivot_error_mm@MS", "achieved_range@ME", "motion_max_interference_mm3@ME", "motion_min_gap_mm@ME",
        "reach_mm@P1", "payload_ok@P1", "joint_torque_nm@P1", "tip_deflection_mm@P1", "sim_stable@P1", "motor_torque_margin@A1", "motor_speed_margin@A1", "motor_thermal_ok@A1", "part_mass_g@upperarm", "part_mass_g@forearm"]
print({k: (None if ms.get(k) is None else round(ms[k], 3)) for k in keys})
if "--probe" in sys.argv: sys.exit()

R = lambda i, t, k, c, v, tol=0: {"id": i, "text": t, "metric": k, "comparator": c, "target": float(f"{v:.6g}"), "tolerance": tol}
reqs = [R("R1", "valid solids", "is_valid", "==", 1),
        R("R2", "exactly three solids: 'base', 'upperarm', 'forearm'", "solid_count", "==", 3),
        R("R3", "shoulder turns -30..+110 deg (140 deg of travel from -30) with no interference", "achieved_range@MS", ">=", 135.0),
        R("R4", "no interference at any step of the shoulder sweep (<= 100 mm3 press-fit allowance)", "motion_max_interference_mm3@MS", "<=", 100.0),
        R("R5", "shoulder axis through the origin", "mech_pivot_error_mm@MS", "<=", 0.5),
        R("R6", "elbow turns -10..+150 deg (160 deg of travel from -10) with no interference", "achieved_range@ME", ">=", 155.0),
        R("R7", "no interference at any step of the elbow sweep (<= 100 mm3 press-fit allowance)", "motion_max_interference_mm3@ME", "<=", 100.0),
        R("R8", "reach (max over the declared joint limits) at least (mm)", "reach_mm@P1", ">=", 245.0),
        R("R9", "payload held at full extension within the 1.4 N.m joint limit", "payload_ok@P1", "==", 1),
        R("R10", "hold simulation stable", "sim_stable@P1", "==", 1),
        R("R11", "servo torque margin at the shoulder (available / required) at least", "motor_torque_margin@A1", ">=", 1.5),
        R("R12", "servo speed margin at least", "motor_speed_margin@A1", ">=", 1.0),
        R("R13", "servo does not overheat", "motor_thermal_ok@A1", "==", 1),
        R("R14", "static deflection of the arm under the payload load case at most (mm)", "deflection_mm@LC1", "<=", ms["deflection_mm@LC1"] * 1.5),
        R("R15", "safety factor under the payload load case at least", "safety_factor@LC1", ">=", ms["safety_factor@LC1"] * 0.5),
        R("R16", "FEA converged between meshes: change <= 5 %", "fea_deflection_change_pct@LC1", "<=", 5.0),
        R("R17", "watertight printable mesh", "mesh_watertight", "==", 1),
        R("R18", "overall length (X) <= 300 mm", "bbox_x_mm", "<=", 300.0), R("R19", "overall height (Z) <= 120 mm", "bbox_z_mm", "<=", 120.0),
        R("R20", "total mass at most (g)", "mass_g", "<=", ms["mass_g"] * 1.3)]
spec = {"objective": ("Design a 2-DOF planar robot arm printed in PETG/PLA, as ONE build123d Compound of exactly three labelled solids: 'base' (PETG), 'upperarm' (PETG) and 'forearm' (PLA); materials are fixed by the spec. "
        "The arm moves in the vertical XZ plane (Z up, gravity -Z); both joint axes are parallel to Y. The shoulder axis passes through the origin (0,0,0); lay the arm out along +X in the modelled (zero) pose, "
        "links stacked along Y so they cannot collide. Declare MECH with two revolute joints named 'shoulder' (parent base, child upperarm) and 'elbow' (parent upperarm, child forearm), choosing the axis sign so that positive angles raise the arm; "
        "declare the same chain with set_robot (links named like the solids, CAD solid index or mass_g+length_mm with the joint torque_max_nm; harness link masses come from the CAD solids named like the links; tip at the end of the forearm). "
        "Spec-owned checks: mechanism MS sweeps the shoulder over [-30,110] deg, ME the elbow over [-10,150] deg (both must complete with no interference; the harness allows 100 mm3 of constant overlap so press-fit pivot pins are possible); "
        "robot pose case P1 holds a 0.25 kg payload at the tip with worst-case pose reaching >= 240 mm, joint torque limit 1.4 N.m; the arm's maximum reach over your declared joint limits must be at least 245 mm; "
        "actuator case A1 sizes the shoulder servo from the smart-servo family in the motor database (size_motor A1) and needs torque margin >= 1.5. "
        "Static deflection: load case LC1 fixes the base underside and hangs 2.45 N from the outer end of the arm (extended pose); because the harness meshes touching or overlapping solids as ONE bonded body, the parts that carry each other must touch or overlap slightly "
        "(e.g. pins pressed into bores), while the print mesh stays watertight. Keep the size and mass within the limits."),
        "material": "PETG", "materials": mats, "supports_allowed": True,
        "frame_note": "Z up; arm in the XZ plane at y~0, stacked along Y. The base underside is the lowest face (fixed in LC1). Shoulder pivot at the origin.",
        "load_cases": [LC], "motion_cases": [MS, ME], "pose_cases": [P1], "actuator_cases": [A1], "requirements": reqs}
task = {"id": TID, "discipline": "mechanical", "version": 1, "contamination_risk": "low",
        "fairness_note": ("Reference hand-authored by us (feasibility only). CAVEATS: (1) assembly FEA needs a bonded mesh, only available with >=2 per-part materials (PETG/PETG/PLA are spec-fixed) and touching/overlapping solids; "
                          "(2) the 100 mm3 motion tolerance is spec-owned and also admits a small real collision; (3) robot link masses are replaced in scoring by the CAD mass of the solid with the same name (rod model of the declared length_mm), "
                          "COM assumed at mid-length; (4) A1 is a design-independent lever model (belt of radius 250 mm), the motor is chosen as the lightest passing smart_servo member unless sizing.json names one, so the margin does not depend on the geometry; "
                          "(5) support-free print is not gated (assembled compound analysed as one mesh); only watertightness; (6) tip_deflection_mm (servo compliance only) is not used; deflection comes from FEA."),
        "derivation": {"reference_metrics": {k: round(v, 4) for k, v in ms.items() if "@" not in k or k.endswith(("MS", "ME", "P1", "A1", "LC1"))}, "slack": "mass x1.3, deflection x1.5, safety factor x0.5; reach 254 vs 245; motor margin as per DB"},
        "reference": {"id": "arm2dof-ref", "name": "hand-authored 2-DOF arm", "urls": [], "files": ["arm2dof/ref_arm2dof.step"]}, "spec": spec}
(TD / "task.json").write_text(json.dumps(task, indent=1))
t = load_task(TID)
ms2 = measure_all(REFSTEP, t.spec, Path("/tmp/arm_score"))
rep = validate(t.spec.requirements + gate_requirements(t.spec), ms2)
print("reference passes:", rep.all_pass, [(f.requirement.id, f.status, None if not f.measurement else round(f.measurement.value, 3)) for f in rep.failures()])
if rep.all_pass:
    tighten(LAB, TID, REFSTEP, {"R14": float(f"{ms['deflection_mm@LC1'] * 1.15:.6g}"), "R20": float(f"{ms['mass_g'] * 1.08:.6g}"), "R8": 250.0, "R11": 1.6}, Path("/tmp/arm_t"))
