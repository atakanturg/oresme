"""pantilt-v1: pan-tilt camera mount. Three labelled printed parts ('base', 'pan_bracket', 'tilt_cradle') around harness-owned fixtures
(pan servo, tilt servo, camera body; SG90-class servo dimensions, a generic camera block with lens). MECH declares the tilt joint only (the pan axis is a
manual check). MECHANISM (tilt +-45 deg, no interference) + FIT (servo seats, camera seat) + MODAL (first_mode_hz, bonded multi-material mesh) + MASS.
Reference is hand-authored by us (NOT a professional design). Run from the repo root: python lab/author_pantilt.py"""
import json, shutil, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from oresme.harness.rules import gate_requirements
from oresme.harness.spec import spec_from_dict
from oresme.harness.validation import validate
from oresme.lab.pipeline import load_task, measure_all
from oresme.tools.cad import run_cad_script
from _tighten import tighten

LAB = Path("lab"); TID = "pantilt-v1"; TD = LAB / "tasks" / TID; RD = LAB / "references" / "pantilt"
TD.mkdir(parents=True, exist_ok=True); RD.mkdir(parents=True, exist_ok=True)
ZC, X0 = 58.0, 49.7
SERVO = "def servo_local():\n    return Pos(-5.6, 0, 11.35) * Box(22.5, 12.0, 22.7) + Pos(-5.6, 0, 17.25) * Box(32.5, 12.0, 2.5) + Pos(0, 0, 24.2) * Cylinder(3.0, 3.0)\n"
def fixture(name, body):       # built in the CAD subprocess (importing build123d in this process would clash with gmsh's OCC in the FEA stage)
    r = run_cad_script("from build123d import *\n" + SERVO + body, Path("/tmp/pt_fx") / name, 1.27)
    shutil.copy(r.step_path, TD / f"{name}.step")
fixture("pan_servo", f"result = servo_local()\n")                                              # shaft up along the world Z axis at the origin, body bottom z=0
fixture("tilt_servo", f"result = Pos({X0}, 0, {ZC}) * Rot(Y=-90) * servo_local()\n")           # shaft along -X at (y=0, z=58); horn tip at x=24
fixture("camera", f"result = Pos(0, 0, {ZC}) * Box(35, 26, 22) + Pos(0, 18, {ZC}) * Rot(X=-90) * Cylinder(8, 10)\n")   # body x+-17.5, y+-13, z 47..69; lens to y=23
FX = [{"name": "pan_servo", "step": "pan_servo.step", "pos": [0, 0, 0]}, {"name": "tilt_servo", "step": "tilt_servo.step", "pos": [0, 0, 0]},
      {"name": "camera", "step": "camera.step", "pos": [0, 0, 0]}]
fxabs = [{**f, "step": str((TD / f["step"]).resolve())} for f in FX]

REF = f"""from build123d import *
ZC = {ZC}
# base: block with a pocket for the pan servo body (flange rests on the top face z=16)
base = Pos(0, 0, 5.5) * Box(64, 64, 21) - Pos(-5.6, 0, 8) * Box(23.0, 12.8, 16.01)
base.label = "base"
# pan bracket: turntable disc + plate, collar resting 0.1 mm into the base top, left arm with a press-fit pivot stub, right wall with the tilt servo pocket
collar = Pos(0, 0, 20.35) * (Cylinder(28, 10.7) - Cylinder(24, 10.7))
plate = Pos(0, 0, 27.7) * Cylinder(30, 4.0) + Pos(6.35, 0, 27.7) * Box(62.7, 36, 4.0)
larm = Pos(-23, 0, 54.85) * Box(4, 36, 50.3)
stub = Pos(-19.5, 0, ZC) * Rot(Y=90) * Cylinder(3.0, 3.0)                        # x -21 .. -18
rwall = Pos(35.7, 0, 54.85) * Box(4, 36, 50.3) - Pos(35.7, 0, ZC - 5.6) * Box(4.2, 12.8, 23.2)
brk = collar + plate + larm + stub + rwall
brk.label = "pan_bracket"
# tilt cradle: U channel around the camera body (35 x 26 x 22) with a bore for the stub and a boss touching the servo horn
side_l = Pos(-19.15, 0, ZC) * Box(3.3, 28, 28) - Pos(-19.15, 0, ZC) * Rot(Y=90) * Cylinder(2.5, 3.3)
side_r = Pos(19.15, 0, ZC) * Box(3.3, 28, 28)
saddle = Pos(0, 0, ZC - 12.5) * Box(41.6, 28, 3.0)
boss = Pos(22.4, 0, ZC) * Rot(Y=90) * Cylinder(4.0, 3.2)
cradle = side_l + side_r + saddle + boss
cradle.label = "tilt_cradle"
result = Compound(children=[base, brk, cradle])
MECH = {{"joints": [{{"name": "tilt", "type": "revolute", "parent": "pan_bracket", "child": "tilt_cradle", "axis": [1, 0, 0], "origin": [0, 0, ZC], "range": [-60, 60]}}],
        "drive": {{"joint": "tilt"}}}}
"""
mats = {"base": "PETG", "pan_bracket": "PETG", "tilt_cradle": "PLA"}
ref = run_cad_script(REF, Path("/tmp/pt_ref"), 1.27, fixtures=fxabs, part_density={"base": 1.27, "pan_bracket": 1.27, "tilt_cradle": 1.24})
REFSTEP = RD / "ref_pantilt.step"
shutil.copy(ref.step_path, REFSTEP); shutil.copy(ref.step_path.with_name("mech.json"), RD / "mech.json")
(RD / "SOURCE.txt").write_text("Hand-authored by the Oresme authors (build123d). Not a professional design.\n")

MC = {"id": "M1", "n_modes": 3, "fixed": [{"axis": "z", "side": "min", "tol": 0.3}], "description": "base underside fixed"}
MO = {"id": "MT", "joint": "tilt", "range": [-45, 45], "steps": 12, "tol_mm3": 30.0, "pivots": {"tilt": [0, 0, ZC]}}
probe = {"objective": "x", "material": "PETG", "materials": mats, "fixtures": FX, "modal_cases": [MC], "motion_cases": [MO], "supports_allowed": True,
         "requirements": [{"id": "R0", "text": "t", "metric": "mass_g", "comparator": "<=", "target": 1}]}
def load_task_dict(spec):
    s = json.loads(json.dumps(spec)); [f.__setitem__("step", str((TD / f["step"]).resolve())) for f in s["fixtures"]]
    return spec_from_dict(s)
ms = {m.metric: m.value for m in measure_all(REFSTEP, load_task_dict(probe), Path("/tmp/pt_probe"))}
keys = ["is_valid", "solid_count", "mass_g", "bbox_x_mm", "bbox_y_mm", "bbox_z_mm", "asm_interference_mm3", "mesh_watertight", "support_fraction", "min_feature_mm", "first_mode_hz@M1", "modal_change_pct@M1",
        "achieved_range@MT", "motion_max_interference_mm3@MT", "motion_min_gap_mm@MT", "mech_anchor_error_mm@MT", "mech_pivot_error_mm@MT", "motion_envelope_z_mm@MT"] + \
       sorted(k for k in ms if k.startswith("pair_") and ("servo" in k or "camera" in k))
print({k: (None if ms.get(k) is None else round(ms[k], 3)) for k in keys})
if "--probe" in sys.argv: sys.exit()

R = lambda i, t, k, c, v, tol=0: {"id": i, "text": t, "metric": k, "comparator": c, "target": float(f"{v:.6g}"), "tolerance": tol}
reqs = [R("R1", "valid solids", "is_valid", "==", 1),
        R("R2", "exactly three printed solids labelled base, pan_bracket, tilt_cradle", "solid_count", "==", 3),
        R("R3", "no overlap with the pan servo", "pair_interference_mm3@base|pan_servo", "<=", 1.0),
        R("R4", "no overlap of the bracket with the pan servo", "pair_interference_mm3@pan_bracket|pan_servo", "<=", 1.0),
        R("R5", "pan servo seated: base carries its flange (contact)", "pair_gap_mm@base|pan_servo", "<=", 0.1),
        R("R6", "pan bracket rests on the pan servo horn (contact)", "pair_gap_mm@pan_bracket|pan_servo", "<=", 0.1),
        R("R7", "no overlap with the tilt servo (bracket)", "pair_interference_mm3@pan_bracket|tilt_servo", "<=", 1.0),
        R("R8", "tilt servo seated: bracket carries its flange (contact)", "pair_gap_mm@pan_bracket|tilt_servo", "<=", 0.1),
        R("R9", "tilt cradle rests on the tilt servo horn (contact)", "pair_gap_mm@tilt_cradle|tilt_servo", "<=", 0.1),
        R("R10", "no overlap of the cradle with the tilt servo", "pair_interference_mm3@tilt_cradle|tilt_servo", "<=", 1.0),
        R("R11", "camera seated in the cradle (contact, no gap)", "pair_gap_mm@tilt_cradle|camera", "<=", 0.1),
        R("R12", "no overlap of the cradle with the camera", "pair_interference_mm3@tilt_cradle|camera", "<=", 1.0),
        R("R13", "tilt joint turns -45..+45 deg (90 deg of travel from -45) with no part interference (<= 30 mm3 press-fit allowance)", "achieved_range@MT", ">=", 90.0),
        R("R14", "no interference at any step of the tilt sweep", "motion_max_interference_mm3@MT", "<=", 30.0),
        R("R15", "tilt pivot axis through the specified point (0,0,58)", "mech_pivot_error_mm@MT", "<=", 0.5),
        R("R16", "joint axis passes near the cradle geometry", "mech_anchor_error_mm@MT", "<=", 12.0),
        R("R17", "first natural frequency with the base fixed at least (Hz)", "first_mode_hz@M1", ">=", ms["first_mode_hz@M1"] * 0.7),
        R("R18", "modal solution converged between meshes: change <= 5 %", "modal_change_pct@M1", "<=", 5.0),
        R("R19", "watertight printable mesh", "mesh_watertight", "==", 1),
        R("R20", "overall footprint X <= 90 mm", "bbox_x_mm", "<=", 90.0), R("R21", "overall footprint Y <= 70 mm", "bbox_y_mm", "<=", 70.0),
        R("R22", "overall height <= 95 mm", "bbox_z_mm", "<=", 95.0),
        R("R23", "total printed mass at most (g)", "mass_g", "<=", ms["mass_g"] * 1.25)]
spec = {"objective": ("Design a pan-tilt camera mount as ONE build123d Compound of exactly three printed solids labelled 'base', 'pan_bracket' and 'tilt_cradle'. The harness supplies three fixtures in your script "
        "(FIXTURES['pan_servo'], FIXTURES['tilt_servo'], FIXTURES['camera'], already positioned; do not include them in your result): two hobby servos (22.5 x 12 x 22.7 mm body, 32.5 mm mounting flange at 16-18.5 mm from the body bottom, "
        "3 mm radius horn boss on the shaft, 3 mm high) and a camera block (35 x 26 x 22 mm, lens toward +Y). The pan servo stands upright at the origin (shaft up the world Z axis, body bottom z=0, flange z 16..18.5, horn boss top z=25.7). "
        "The tilt servo's shaft points along -X at y=0, z=58 and its horn boss tip is at x=24; the camera block is centred on the tilt axis (the line y=0, z=58 along X), x within +-17.5. "
        "'base' carries the pan servo (its flange must rest on the base, the servo body in a pocket); 'pan_bracket' sits on the pan servo horn, rests on the base, and carries the tilt servo (flange resting on the bracket, body through a pocket) and a second pivot on the other side; "
        "'tilt_cradle' holds the camera (seated against it) and is driven by the tilt servo horn (rest the cradle on the horn boss tip). Declare MECH with ONE revolute joint 'tilt' (parent pan_bracket, child tilt_cradle, axis along X through (0,0,58)); "
        "the pan axis is not declared (it is a manual check). The cradle must tilt -45..+45 deg (sweep the joint with mechanism_check MT over [-45,45]) without hitting the bracket or base; because the harness bonds touching solids into one mesh for the modal analysis, "
        "the printed parts that carry each other must touch or overlap slightly (a press-fit pivot stub of up to 30 mm3 overlap is within the sweep tolerance), while the print mesh must stay watertight. "
        "Materials are fixed by the spec: base and pan_bracket PETG, tilt_cradle PLA. With the base underside fixed, the first natural frequency must exceed the limit. Keep the footprint, height and mass within the limits."),
        "material": "PETG", "materials": mats, "supports_allowed": True,
        "frame_note": "Z up. The servos and camera are fixed in space; your parts are built around them. The base underside is the lowest face (fixed in modal case M1).",
        "fixtures": FX, "modal_cases": [MC], "motion_cases": [MO], "requirements": reqs}
task = {"id": TID, "discipline": "mechanical", "version": 1, "contamination_risk": "low",
        "fairness_note": ("Reference hand-authored by us around the same fixtures (feasibility only). CAVEATS: (1) the harness cannot analyse a multi-solid single-material assembly (separate bodies float), so per-part materials "
                          "(PETG/PETG/PLA) are spec-fixed to get a bonded conformal mesh; (2) bonded modal needs touching/overlapping solids, which conflicts with a clearance-free moving joint, hence the spec-owned 30 mm3 "
                          "interference allowance for a press-fit pivot; (3) fixtures (servos, camera) are NOT in the motion sweep or the modal mesh, so camera swing and servo/camera mass are unmodelled; "
                          "(4) support-free print is not gated: the assembled compound is analysed as one mesh and closed pockets/overhangs make that unsatisfiable; only watertightness is gated; "
                          "(5) pan axis is not swept (undeclared)."),
        "derivation": {"reference_metrics": {k: round(v, 4) for k, v in ms.items() if "@" not in k or k.endswith(("M1", "MT")) or "servo" in k or "camera" in k}, "slack": "first mode x0.7, mass x1.25"},
        "reference": {"id": "pantilt-ref", "name": "hand-authored pan-tilt mount", "urls": [], "files": ["pantilt/ref_pantilt.step"]}, "spec": spec}
(TD / "task.json").write_text(json.dumps(task, indent=1))
t = load_task(TID)
ms2 = measure_all(REFSTEP, t.spec, Path("/tmp/pt_score"))
rep = validate(t.spec.requirements + gate_requirements(t.spec), ms2)
print("reference passes:", rep.all_pass, [(f.requirement.id, f.status, None if not f.measurement else round(f.measurement.value, 3)) for f in rep.failures()])
if rep.all_pass:
    tighten(LAB, TID, REFSTEP, {"R17": float(f"{ms['first_mode_hz@M1'] * 0.9:.6g}"), "R23": float(f"{ms['mass_g'] * 1.08:.6g}"), "R22": 85.0}, Path("/tmp/pt_t"))
