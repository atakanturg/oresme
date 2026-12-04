"""motor-mount-v1: PETG L-bracket for a harness-owned NEMA17 stepper (STEP fixture). FIT + LOAD + MODAL + PRINTABILITY in one part.
Reference is hand-authored by us (NOT a professional design); it shows feasibility. Run from the repo root."""
import json, shutil
from pathlib import Path
from build123d import Box, Cylinder, Pos, Rot, Axis, export_step
from oresme.harness.rules import gate_requirements
from oresme.harness.spec import spec_from_dict
from oresme.harness.validation import validate
from oresme.lab.pipeline import load_task, measure_all
from oresme.tools.cad import run_cad_script

LAB = Path("lab"); TID = "motor-mount-v1"; TD = LAB / "tasks" / TID
TD.mkdir(parents=True, exist_ok=True); (LAB / "references" / "motor_mount").mkdir(parents=True, exist_ok=True)
CZ = 32.0                                    # motor axis height above the bed (z), axis along Y, mounting face at y=5
# ---- harness fixture: NEMA17 body 42.3x42.3x40, 22x2 pilot boss, 5x24 shaft, 4 M3 shanks on a 31 mm pattern ----
cy = lambda r, h, y0, x=0.0, z=CZ: Pos(x, y0 + h / 2, z) * Rot(X=90) * Cylinder(r, h)
motor = Pos(0, 5 + 20, CZ) * Box(42.3, 40, 42.3)
motor += cy(11, 2, 3.0)                      # pilot boss y 3..5
motor += cy(2.5, 24, -21.0)                  # shaft y -21..3
for sx in (-15.5, 15.5):
    for sz in (-15.5, 15.5):
        motor += cy(1.5, 9, -1.0, sx, CZ + sz)   # M3 shanks y -1..8 (poke 1 mm out of the plate, anchored in the body)
export_step(motor, str(TD / "motor.step"))
FX = [{"name": "motor", "step": "motor.step", "pos": [0, 0, 0]}]
fxabs = [{**f, "step": str((TD / f["step"]).resolve())} for f in FX]

REF = f"""from build123d import *
CZ = {CZ}
plate = Pos(0, 2.5, 28) * Box(60, 5, 56)                 # vertical motor plate, y 0..5, z 0..56
base = Pos(0, 22.5, 2.5) * Box(60, 45, 5)                # base plate, y 0..45, z 0..5
part = plate + base
for sx in (-28, 28):                                      # triangular gussets beside the motor
    prof = Pos(sx, 0, 0) * (Rot(Z=90) * Rot(X=90) * extrude(Polygon((5, 5), (40, 5), (5, 32), align=None), 4))
    part += prof
pilot = Pos(0, 2.5, CZ) * Rot(X=90) * Cylinder(11.4, 8)
part -= pilot
for sx in (-15.5, 15.5):
    for sz in (-15.5, 15.5):
        part -= Pos(sx, 2.5, CZ + sz) * Rot(X=90) * Cylinder(1.7, 8)
for sx in (-22, 22):
    part -= Pos(sx, 30, 2.5) * Cylinder(2.25, 8)
result = part
"""
ref = run_cad_script(REF, Path("/tmp/mm_ref"), 1.27, fixtures=fxabs)
REFSTEP = LAB / "references" / "motor_mount" / "ref_motor_mount.step"
shutil.copy(ref.step_path, REFSTEP)
(LAB / "references" / "motor_mount" / "SOURCE.txt").write_text("Hand-authored by the Oresme authors (build123d). Not a professional design.\n")

LC = {"id": "LC1", "description": "Base underside fixed to the mounting surface; motor load applied on the motor plate (60 N down, 20 N sideways +X)",
      "fixed": [{"axis": "z", "side": "min", "tol": 0.3}],
      "loads": [{"axis": "y", "side": "min", "tol": 0.3, "force": [20, 0, -60]}]}
MC = {"id": "M1", "n_modes": 3, "fixed": [{"axis": "z", "side": "min", "tol": 0.3}], "description": "Base underside fixed"}
probe = {"objective": "x", "material": "PETG", "fixtures": FX, "load_cases": [LC], "modal_cases": [MC], "supports_allowed": False,
         "requirements": [{"id": "R0", "text": "t", "metric": "mass_g", "comparator": "<=", "target": 1}]}
from oresme.agent.analysis import modal_measurements
from oresme.calc.materials import get_material
from oresme.harness.validation import Measurement
def measure_full(step, sp, wd):
    """pipeline.measure_all + modal + print metrics. NOTE: pipeline.measure_all does not yet compute modal/print metrics (see report)."""
    ms = measure_all(step, sp, wd)
    mat = get_material(sp.material)
    for mc in sp.modal_cases:
        out, _n, _e = modal_measurements(step, mat, mc, sp.fea_mesh_size)
        ms += [Measurement(k, m.value, m.evidence, m.source) for k, m in out.items()]
    from oresme.tools.print3d import full_analysis
    det = full_analysis(step, None, sp.material, mat.density_g_cm3, slice_it=False, supports=sp.supports_allowed)
    return ms + list(det["measurements"])
def load_task_dict(spec):
    s = json.loads(json.dumps(spec)); [f.__setitem__("step", str((TD / f["step"]).resolve())) for f in s["fixtures"]]
    return spec_from_dict(s)
ms = {m.metric: m.value for m in measure_full(REFSTEP, load_task_dict(probe), Path("/tmp/mm_probe"))}
keys = ["is_valid", "solid_count", "mass_g", "convexity_ratio", "bbox_x_mm", "bbox_y_mm", "bbox_z_mm", "hole_count", "min_hole_diameter_mm", "max_hole_diameter_mm",
        "pair_interference_mm3@design|motor", "pair_gap_mm@design|motor", "deflection_mm@LC1", "safety_factor@LC1", "first_mode_hz@M1",
        "support_fraction", "printable_orientation_ok", "mesh_watertight", "longest_bridge_mm"]
print({k: ms.get(k) for k in keys})

R = lambda i, t, k, c, v, tol=0: {"id": i, "text": t, "metric": k, "comparator": c, "target": float(f"{v:.6g}"), "tolerance": tol}
reqs = [R("R1", "valid solid", "is_valid", "==", 1), R("R2", "single solid (the motor is not part of your result)", "solid_count", "==", 1),
        R("R3", "no overlap with the motor", "pair_interference_mm3@design|motor", "<=", 1.0),
        R("R4", "motor face seated flush on the motor plate (contact, no gap)", "pair_gap_mm@design|motor", "<=", 0.1),
        R("R5", "genuine L shape: volume / convex-hull volume <= 0.75", "convexity_ratio", "<=", 0.75),
        R("R6", "overall width (X) <= 64 mm", "bbox_x_mm", "<=", 64.0), R("R7", "overall depth (Y) <= 56 mm", "bbox_y_mm", "<=", 56.0),
        R("R8", "overall height (Z) <= 62 mm", "bbox_z_mm", "<=", 62.0),
        R("R9", "at least 7 holes (pilot hole, four motor-screw holes, two base screw holes)", "hole_count", ">=", 7),
        R("R10", "smallest hole >= 3.3 mm (M3 / M4 clearance)", "min_hole_diameter_mm", ">=", 3.3),
        R("R11", "pilot hole between 22.5 and 23 mm: largest hole <= 23 mm", "max_hole_diameter_mm", "<=", 23.0),
        R("R12", "pilot hole between 22.5 and 23 mm: largest hole >= 22.5 mm", "max_hole_diameter_mm", ">=", 22.5),
        R("R13", "deflection of the loaded motor plate under the load case at most", "deflection_mm@LC1", "<=", ms["deflection_mm@LC1"] * 1.5),
        R("R14", "safety factor under the load case at least", "safety_factor@LC1", ">=", ms["safety_factor@LC1"] * 0.5),
        R("R15", "first natural frequency (base fixed) at least", "first_mode_hz@M1", ">=", ms["first_mode_hz@M1"] * 0.8),
        R("R16", "prints in some orientation without supports", "printable_orientation_ok", "==", 1),
        R("R17", "watertight printable mesh", "mesh_watertight", "==", 1),
        R("R18", "mass no more than 1.15x the reference mount", "mass_g", "<=", ms["mass_g"] * 1.15)]
spec = {"objective": ("Design a single-piece PETG L-shaped mounting bracket (base plate + vertical motor plate, ribs allowed) for a NEMA17 stepper motor supplied by the harness. "
        "The motor is available in your script as FIXTURES['motor'] (a build123d Shape, already positioned; do not include it in your result). Its square mounting face (42.3 mm) "
        "has a 22 mm x 2 mm pilot boss and four M3 screw shanks on a 31 mm square pattern, and the 5 mm shaft points toward -Y; the motor body lies on the +Y side of the mounting face. "
        "Your vertical motor plate must seat flush against that face (touching, no gap, no overlap), with a 22.5-23 mm pilot hole and four M3 clearance holes for the shanks. "
        "The horizontal base plate carries two M4 clearance holes for fixing the bracket down; its underside is the bed/mounting face. Return ONE solid bracket shaped as a real L. "
        "Loads: the base underside is fixed; the motor loads the motor plate with 60 N down (-Z) and 20 N sideways (+X), applied over the plate's outer (min-Y) face. "
        "The bracket should also resist vibration (first resonance with the base fixed) and print in PETG without supports in some orientation."),
        "material": "PETG", "fea_mesh_size": 3.0, "supports_allowed": False,
        "frame_note": "Z up. The motor is fixed in space (its axis is parallel to Y at z=32, its mounting face at y=5); your bracket is built around it. Base underside at min Z.",
        "fixtures": FX, "load_cases": [LC], "modal_cases": [MC], "requirements": reqs}
task = {"id": TID, "discipline": "mechanical", "version": 1, "contamination_risk": "low",
        "fairness_note": ("Reference is hand-authored by us around the same fixture; it shows feasibility, not professional quality. "
                          "Hole checks use hole_count/min/max diameter only (positional `features` slice at 25/50/75% of the axis extent and cannot see plate holes); "
                          "hole positions are forced only by the fixture bolts/boss (interference) and pair_gap, base hole positions are unconstrained."),
        "derivation": {"reference_metrics": {k: round(v, 4) for k, v in ms.items() if "@" not in k or k.endswith(("LC1", "M1", "motor"))},
                       "slack": "mass +15%, deflection x1.5, safety factor x0.5, first mode x0.8"},
        "reference": {"id": "motor-mount-ref", "name": "hand-authored PETG L mount", "urls": [], "files": ["motor_mount/ref_motor_mount.step"]},
        "spec": spec}
(TD / "task.json").write_text(json.dumps(task, indent=1))
t = load_task(TID)
ms2 = measure_full(REFSTEP, t.spec, Path("/tmp/mm_score"))
rep = validate(t.spec.requirements + gate_requirements(t.spec), ms2)
print("reference passes:", rep.all_pass, [(f.requirement.id, f.status, None if not f.measurement else round(f.measurement.value, 3)) for f in rep.failures()])
