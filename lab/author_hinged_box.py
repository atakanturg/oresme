"""hinged-box-v1: a box whose lid opens on a hinge (revolute joint 'hinge', pin = standard M3 screw + nut). Reference is hand-authored by us
(NOT a professional design). Run: python lab/author_hinged_box.py"""
import json, shutil
from pathlib import Path
from oresme.harness.rules import gate_requirements
from oresme.harness.validation import validate
from oresme.lab.pipeline import load_task, measure_all
from oresme.tools.cad import run_cad_script

LAB = Path("lab"); TID = "hinged-box-v1"
REF = """from build123d import *
W, D, H, t = 60.0, 40.0, 20.0, 2.0
base = Pos(W/2, D/2, H/2) * Box(W, D, H) - Pos(W/2, D/2, H/2 + t) * Box(W - 2*t, D - 2*t, H)
hy, hz = D + 4.0, H + 1.0                       # hinge axis: behind the back wall, at mid lid thickness (parallel to X)
ax = lambda x, r, L: Pos(x, hy, hz) * (Rot(0, 90, 0) * Cylinder(r, L))
for x0, x1 in ((10, 19.5), (40.5, 50)):         # two ears on the base
    base = base + ax((x0 + x1) / 2, 3.5, x1 - x0) + Pos((x0 + x1) / 2, D + 2.0, H - 2.5) * Box(x1 - x0, 4.0, 5.0)
lid = Pos(W/2, D/2, H + 1.05) * Box(W, D, t) + ax(30, 4.0, 20) + Pos(30, D + 2.0, H + 1.05) * Box(20, 4.0, t)   # knuckle between the ears
for x in (30,):
    base = base - ax(x, 1.7, 80)                # M3 clearance (ISO 273 medium 3.4 mm) through ears and knuckle
    lid = lid - ax(x, 1.7, 80)
asm = A.Assembly("hinged_box")
asm.add("base", base, material="PETG"); asm.add("lid", lid, material="PETG")
asm.hardware("screw", "M3", 44, at=(50.3, hy, hz), direction="-x", label="hinge_screw")       # head against the right ear, shank to x = 6
asm.hardware("nut", "M3", at=(7.3, hy, hz), direction="+x", label="hinge_nut")                # nut against the left ear
result = asm.compound()
MECH = {"joints": [{"name": "hinge", "type": "revolute", "parent": "base", "child": "lid", "axis": [-1, 0, 0], "origin": [30, hy, hz], "range": [0, 120]}],
        "drive": {"joint": "hinge"}, "rigid": {"hinge_screw": "base", "hinge_nut": "base"}}
"""
ref = run_cad_script(REF, Path("/tmp/hbox_ref"), 1.27)
(LAB / "references" / "hinged_box").mkdir(parents=True, exist_ok=True)
shutil.copy(ref.step_path, LAB / "references" / "hinged_box" / "ref_hinged_box.step")
shutil.copy(ref.step_path.with_name("mech.json"), LAB / "references" / "hinged_box" / "mech.json")
(LAB / "references" / "hinged_box" / "SOURCE.txt").write_text("Hand-authored by the Oresme authors (build123d). Not a professional design.\n")
m = {x.metric: x.value for x in ref.measurements}
R = lambda i, t, k, c, v, tol=0: {"id": i, "text": t, "metric": k, "comparator": c, "target": float(f"{v:.6g}"), "tolerance": tol}
reqs = [R("R1", "valid solids", "is_valid", "==", 1),
        R("R2", "at least base, lid and the hinge hardware (3+ solids)", "solid_count", ">=", 3),
        R("R3", "closed box: no overlap between any parts", "asm_interference_mm3", "<=", 0.5),
        R("R4", "lid seated on the base when closed", "pair_gap_mm@base|lid", "<=", 0.1),
        R("R5", "lid opens 100 degrees (joint value 0 -> 100)", "achieved_range@M1", ">=", 100.0),
        R("R6", "no interference at any step of the opening sweep", "motion_max_interference_mm3@M1", "<=", 0.5),
        R("R7", "at least 0.05 mm clearance between moving and fixed parts while opening", "motion_min_gap_mm@M1", ">=", 0.05),
        R("R8", "hinge axis really sits on the lid/base geometry", "mech_anchor_error_mm@M1", "<=", 4.0),
        R("R9", "open-lid envelope height <= 70 mm", "motion_envelope_z_mm@M1", "<=", 70.0),
        R("R10", "overall closed length <= 70 mm", "bbox_x_mm", "<=", 70.0), R("R11", "overall closed width <= 55 mm", "bbox_y_mm", "<=", 55.0),
        R("R12", "overall closed height <= 30 mm", "bbox_z_mm", "<=", 30.0),
        R("R13", "mass no more than 1.4x the reference", "mass_g", "<=", m["mass_g"] * 1.4)]
spec = {"objective": ("Design a small PETG storage box with a hinged lid, as ONE build123d Compound whose solids are labelled: 'base' (open-top box, internal cavity at least 50x30x15 mm), "
                      "'lid' (seated on top of the base, covering it) and the hinge hardware (use standard parts: `from oresme.tools.standard_parts import screw, nut`, or A.Assembly().hardware(...) "
                      "with an M3 screw and nut as the hinge pin, clearance holes per ISO 273). Declare the mechanism in the script: MECH = {'joints':[{'name':'hinge','type':'revolute','parent':'base','child':'lid',"
                      "'axis':[...],'origin':[x,y,z] (a point on the hinge axis),'range':[0,120]}],'drive':{'joint':'hinge'},'rigid':{...hardware label: link it is bolted to...}}. "
                      "The lid must open 100 degrees (hinge joint value 0 -> 100 deg; choose the axis sign so it opens upward) without any part touching or overlapping another, "
                      "keeping a measurable clearance. Use mechanism_check M1 to verify the sweep."),
        "material": "PETG", "frame_note": "Z up. Box footprint in the XY plane, lid on top; the hinge axis is horizontal along one of the box edges.",
        "motion_cases": [{"id": "M1", "joint": "hinge", "range": [0, 100], "steps": 12, "tol_mm3": 0.5}], "requirements": reqs}
(LAB / "tasks" / TID).mkdir(parents=True, exist_ok=True)
task = {"id": TID, "discipline": "mechanical", "version": 1, "contamination_risk": "low",
        "fairness_note": "Reference is hand-authored by us; it shows feasibility, not professional quality. Motion metrics are rigid-body geometric sweeps.",
        "derivation": {"reference_metrics": {k: round(v, 4) for k, v in m.items() if "@" not in k}},
        "reference": {"id": "hinged-box-ref", "name": "hand-authored hinged box", "urls": [], "files": ["hinged_box/ref_hinged_box.step"]},
        "spec": spec}
(LAB / "tasks" / TID / "task.json").write_text(json.dumps(task, indent=1))
t = load_task(TID)
ms = measure_all(LAB / "references" / "hinged_box" / "ref_hinged_box.step", t.spec, Path("/tmp/hbox_score"))
rep = validate(t.spec.requirements + gate_requirements(t.spec), ms)
print("reference passes:", rep.all_pass, [(f.requirement.id, f.status, None if not f.measurement else round(f.measurement.value, 3)) for f in rep.failures()])
print({x.metric: round(x.value, 3) for x in ms if x.metric.endswith("@M1")})
